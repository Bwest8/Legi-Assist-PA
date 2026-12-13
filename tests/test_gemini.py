from datetime import date
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch, MagicMock
from types import SimpleNamespace

from pipeline.gemini import (
    Gemini, source_excerpt, EvidenceError, ModelStatusError, DECISION_MAX_CHARS
)
from pipeline.state import PipelineState
from run_pipeline import export_frontend_data, process_bill
from test_pipeline import bill


def flash(**overrides):
    data = dict(summary='<script>test</script>', responsible_party='PDE', stakeholders='Schools',
                reporting_impact='Unclear', effective_date='2027', start_year=2027, end_year=None,
                funding=500, fiscal_impact='Estimate', excerpt='Schools',
                relevance=[dict(code='PDE', rating=4, reason='Schools', excerpt='Schools')])
    data.update(overrides)
    return dict(candidates=[dict(finishReason='STOP', content=dict(parts=[dict(text=json.dumps(data))]))])


def decisions(choice='education', *, probabilities=None):
    topic = dict(type='choice', choice=choice, confidence=.9)
    if probabilities is not None:
        topic['probabilities'] = probabilities
    return dict(answers=dict(topic=topic,
                             reporting=dict(type='choice', choice='possible', confidence=.6)))


class GeminiTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = PipelineState(self.root)
        env = patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        config = self.root/'.env'
        config.write_text('GEMINI_API_KEY=private-test-marker\n')
        self.client = Gemini(config)
        self.source = dict(bill='HB1', pn=1000, text='Schools 2027', fiscal_notes=[])

    def test_local_config_precedence(self):
        local = self.root/'.env.local'
        local.write_text('GEMINI_API_KEY=local-test-marker\nAI_MODEL=gemini-test\n')
        self.assertEqual(Gemini(local)._key, 'local-test-marker')
        os.environ['AI_MODEL'] = 'gemini-override'
        self.assertEqual(Gemini(local).model, 'gemini-override')
        local.unlink()
        self.assertEqual(Gemini(local)._key, 'private-test-marker')

    def test_missing_key(self):
        with self.assertRaisesRegex(ValueError, 'GEMINI_API_KEY'):
            Gemini(self.root/'missing')

    def test_cache_and_missing_fiscal_evidence(self):
        with patch.object(self.client, 'post', side_effect=[flash(), decisions(), decisions()]) as post:
            result = self.client.analyze(self.source, self.state)
            self.assertIsNone(result['funding'])
            self.assertEqual(result['fiscal_impact'], 'Not assessed')
            self.assertTrue(result['decisions']['reporting']['review'])
            self.assertFalse(result['decisions']['topic']['review'])
            self.assertEqual(post.call_args_list[0].args[0], 'models/gemini-3.8-flash:generateContent')
            self.assertEqual(post.call_args.args[0], 'decisions')
            self.assertEqual(post.call_args.args[1]['model'], 'gemini-decision-1')
            self.assertEqual(self.client.analyze(self.source, self.state), result)
            self.client.decision = 'gemini-decision-test'
            self.client.analyze(self.source, self.state)
            self.assertEqual(post.call_count, 3)

    def test_quotes_retain_original_whitespace(self):
        self.source['text'] = 'Schools\u00a0 in\n2027'
        response = flash(excerpt='Schools in 2027', relevance=[
            dict(code='PDE', rating=4, reason='Schools', excerpt='in 2027')])
        with patch.object(self.client, 'post', side_effect=[response, decisions()]):
            result = self.client.analyze(self.source, self.state)
        self.assertEqual(result['excerpt'], self.source['text'])
        self.assertEqual(result['relevance'][0]['excerpt'], 'in\n2027')
        with patch.object(self.client, 'post', return_value=flash(excerpt='Schools 2027')):
            with self.assertRaisesRegex(ValueError, 'Excerpt'):
                self.client.analyze(self.source, self.state, refresh=True)

    def test_visible_quote_preserves_underlining_and_deletions(self):
        text = '<ins>Earlier</ins> <ins>Schools shall:</ins>\n<ins>(1) report</ins> [annually] monthly'
        self.assertEqual(source_excerpt('Schools shall: (1) report', text),
                         'Schools shall:</ins>\n<ins>(1) report')
        self.assertEqual(source_excerpt('report [annually] monthly', text),
                         'report</ins> [annually] monthly')
        # Partial <ins> tags in quote still match across earlier/later <ins> runs
        text_hb201 = ('All lease agreements, security agreements<ins>, loan agreements, mortgages</ins> '
                      'or any other contracts and [similar] <ins>other</ins> facilities.')
        quote_hb201 = ('All lease agreements, security agreements, loan agreements, mortgages '
                       'or any other contracts and [similar] <ins>other</ins> facilities.')
        self.assertEqual(source_excerpt(quote_hb201, text_hb201), text_hb201)
        with self.assertRaises(EvidenceError):
            source_excerpt('<ins></ins>', text)
        with self.assertRaises(EvidenceError):
            source_excerpt('report monthly', text)
        with self.assertRaises(EvidenceError):
            source_excerpt('Schools report', text)

    def test_reject_bad_evidence_or_score(self):
        for args in [dict(excerpt='fabricated'), dict(start_year=2035), dict(relevance=[
                dict(code='PDE', rating=6, reason='Schools', excerpt='Schools')])]:
            with patch.object(self.client, 'post', return_value=flash(**args)), self.assertRaises(ValueError):
                self.client.analyze(self.source, self.state)

    def test_short_quote_retry_is_explicit_and_reusable(self):
        with patch.object(self.client, 'post', side_effect=[
                flash(excerpt='invented'), flash(), decisions()]) as post:
            with self.assertRaises(EvidenceError):
                self.client.analyze(self.source, self.state)
            self.assertEqual(post.call_count, 1)
            result = self.client.analyze(self.source, self.state, short_quotes=True)
            self.assertNotEqual(post.call_args_list[0].args[1], post.call_args_list[1].args[1])
            self.assertEqual(self.client.analyze(self.source, self.state), result)
            self.assertEqual(post.call_count, 3)

    def test_retry_decision_only(self):
        with patch.object(self.client, 'post', side_effect=[flash(), decisions('invented'), decisions()]) as post:
            with self.assertRaisesRegex(ValueError, 'decision'):
                self.client.analyze(self.source, self.state)
            self.client.analyze(self.source, self.state)
            self.assertEqual(post.call_count, 3)

    def test_transport_redacts_errors(self):
        with patch('pipeline.gemini.http.client.HTTPSConnection') as conn:
            resp = conn.return_value.getresponse.return_value
            resp.status = 403
            resp.getheader.return_value = None
            resp.read.return_value = b'forbidden'
            with self.assertRaisesRegex(ValueError, 'HTTP 403$') as error:
                self.client.post('decisions', {})
            self.assertNotIn('private-test-marker', str(error.exception))
            self.assertEqual(conn.call_count, 1)
            args = conn.return_value.request.call_args.args
            self.assertEqual(args[1], '/v1beta/decisions')
            self.assertEqual(args[3]['x-goog-api-key'], 'private-test-marker')

    def test_transport_retries_transient_status_with_retry_after(self):
        first = MagicMock(status=429)
        first.getheader.return_value = '7'
        first.read.return_value = b'rate limited'
        second = MagicMock(status=503)
        second.getheader.return_value = None
        second.read.return_value = b'unavailable'
        ok = MagicMock(status=200)
        ok.getheader.return_value = None
        ok.read.return_value = b'{"ok":true}'
        with patch('pipeline.gemini.http.client.HTTPSConnection') as conn, \
             patch('pipeline.gemini.time.sleep') as sleep:
            conn.return_value.getresponse.side_effect = [first, second, ok]
            self.assertEqual(self.client.post('decisions', {}), {'ok': True})
            self.assertEqual([c.args[0] for c in sleep.call_args_list], [7.0, 4.0])

    def test_thinking_level_validation_and_cache_invalidation(self):
        with self.assertRaisesRegex(ValueError, 'THINKING_LEVEL'):
            Gemini(self.root/'.env', thinking_level='minimal')
        low = Gemini(self.root/'.env', thinking_level='low')
        self.assertEqual(low.thinking_level, 'low')
        with patch.object(self.client, 'post', side_effect=[flash(), decisions()]):
            self.client.analyze(self.source, self.state)
        with patch.object(low, 'post', side_effect=[flash()]) as post:
            low.analyze(self.source, self.state)
            self.assertEqual(post.call_count, 1)
            body = post.call_args.args[1]
            self.assertEqual(body['generationConfig']['thinkingConfig'], {'thinkingLevel': 'low'})

    def test_model_status_diagnostics(self):
        blocked = dict(promptFeedback=dict(blockReason='SAFETY'))
        with patch.object(self.client, 'post', return_value=blocked):
            with self.assertRaisesRegex(ModelStatusError, r'blocked \(SAFETY\)'):
                self.client.analyze(self.source, self.state)
        truncated = dict(candidates=[dict(finishReason='MAX_TOKENS', content=dict(parts=[]))])
        with patch.object(self.client, 'post', return_value=truncated):
            with self.assertRaisesRegex(ModelStatusError, r'stopped \(MAX_TOKENS\)'):
                self.client.analyze(self.source, self.state)

    def test_decision_probabilities_and_context_guard(self):
        probs = dict(education=0.72, revenue=0.22, other=0.06)
        with patch.object(self.client, 'post', side_effect=[decisions(probabilities=probs)]):
            result = self.client.analyze(self.source, self.state, decisions_only=True)
            self.assertEqual(result['decisions']['topic']['probabilities'], probs)
            self.assertNotIn('summary', result)
        oversized = dict(self.source, text='x' * (DECISION_MAX_CHARS + 1))
        with self.assertRaisesRegex(ValueError, 'context limit'):
            self.client.analyze(oversized, self.state, decisions_only=True)

    def test_offline_cached_ai_and_cost_estimate(self):
        offline = Gemini(self.root/'missing', offline=True)
        self.assertIsNone(offline.read_cached(self.source, self.state))
        with self.assertRaisesRegex(ValueError, 'Offline'):
            offline.post('decisions', {})
        est_before = offline.estimate([self.source], self.state, today=date(2026, 12, 13))
        self.assertEqual((est_before['flash_calls'], est_before['decision_calls']), (1, 1))
        self.assertGreater(est_before['standard_rate_usd'], est_before['estimated_usd'])
        # Populate cache via live client, then read offline and re-estimate (0 uncached calls)
        f_resp = flash()
        f_resp['usageMetadata'] = dict(promptTokenCount=1000, totalTokenCount=1500, thoughtsTokenCount=300)
        d_resp = decisions(probabilities=dict(education=0.9, budget=0.1))
        d_resp['usage'] = dict(total_input_tokens=800)
        with patch.object(self.client, 'post', side_effect=[f_resp, d_resp]):
            live_result = self.client.analyze(self.source, self.state)
        self.assertEqual(self.client.usage['flash_thoughts'], 300)
        self.assertGreater(self.client.usage_cost(today=date(2026, 12, 13))['estimated_usd'], 0)
        self.assertEqual(offline.read_cached(self.source, self.state), live_result)
        est_after = offline.estimate([self.source], self.state, today=date(2026, 12, 13))
        self.assertEqual((est_after['flash_calls'], est_after['decision_calls']), (0, 0))
        est_dec = offline.estimate([self.source], self.state, refresh=True, decisions_only=True)
        self.assertEqual((est_dec['flash_calls'], est_dec['decision_calls']), (0, 1))

    def test_offline_process_bill_attaches_cached_ai(self):
        b = bill()
        doc = dict(format='ODT', text='Schools 2027', pn=1000, url=b['pdf'])
        with patch('run_pipeline.document', return_value=doc), patch.object(
                self.client, 'post', side_effect=[flash(), decisions()]):
            process_bill(b, self.state, {'HB1'}, SimpleNamespace(refresh=False, notes=False), self.client)
        b2 = bill()
        offline = Gemini(self.root/'missing', offline=True)
        process_bill(b2, self.state, set(), SimpleNamespace(refresh=False, notes=False), offline)
        self.assertEqual(b2['analysis'], b['analysis'])

    def test_explorer(self):
        b = bill()
        doc = dict(format='ODT', text='Schools ~~removed~~2027', pn=1000, url=b['pdf'])
        d_resp = decisions(probabilities=dict(education=0.78, budget=0.22))
        with patch('run_pipeline.document', return_value=doc), patch.object(
                self.client, 'post', side_effect=[flash(), d_resp]) as post:
            process_bill(b, self.state, {'HB1'}, SimpleNamespace(refresh=False, notes=False), self.client)
            self.assertNotIn('removed', str(post.call_args_list))
            self.assertNotIn('Purpose', str(post.call_args_list))
        export_frontend_data(self.root, '2025_0', '', {'HB1': b})
        row = json.loads((self.root/'frontend_data.json').read_bytes())['bills'][0]
        self.assertTrue(row['ai_review'])
        self.assertFalse(row['ai_topic_review'])
        self.assertTrue(row['ai_reporting_review'])
        self.assertEqual(row['ai_agencies'], ['PDE 4/5'])
        for path in self.root.rglob('*.json'):
            self.assertNotIn(b'private-test-marker', path.read_bytes())
        import shutil
        import subprocess
        if shutil.which('node'):
            subprocess.run(['node', 'tests/explorer.mjs', self.root/'index.html', 'fixture'], check=True)
