import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from types import SimpleNamespace

from pipeline.gemini import Gemini, source_excerpt, EvidenceError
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


def decisions(choice='education'):
    return dict(answers=dict(topic=dict(type='choice', choice=choice, confidence=.9),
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
            conn.return_value.getresponse.return_value.status = 403
            with self.assertRaisesRegex(ValueError, 'HTTP 403$') as error:
                self.client.post('decisions', {})
            self.assertNotIn('private-test-marker', str(error.exception))
            args = conn.return_value.request.call_args.args
            self.assertEqual(args[1], '/v1beta/decisions')
            self.assertEqual(args[3]['x-goog-api-key'], 'private-test-marker')

    def test_explorer(self):
        b = bill()
        doc = dict(format='ODT', text='Schools ~~removed~~2027', pn=1000, url=b['pdf'])
        with patch('run_pipeline.document', return_value=doc), patch.object(
                self.client, 'post', side_effect=[flash(), decisions()]) as post:
            process_bill(b, self.state, {'HB1'}, SimpleNamespace(refresh=False, notes=False), self.client)
            self.assertNotIn('removed', str(post.call_args_list))
            self.assertNotIn('Purpose', str(post.call_args_list))
        export_frontend_data(self.root, '2025_0', '', {'HB1': b})
        row = json.loads((self.root/'frontend_data.json').read_bytes())['bills'][0]
        self.assertTrue(row['ai_review'])
        self.assertEqual(row['ai_agencies'], ['PDE 4/5'])
        for path in self.root.rglob('*.json'):
            self.assertNotIn(b'private-test-marker', path.read_bytes())
        import shutil
        import subprocess
        if shutil.which('node'):
            subprocess.run(['node', 'tests/explorer.mjs', self.root/'index.html', 'fixture'], check=True)
