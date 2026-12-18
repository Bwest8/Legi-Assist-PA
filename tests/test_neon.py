import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pipeline.gemini import EvidenceError, Gemini, ModelStatusError
from pipeline.neon import AGENT_MODEL, BestCached, GroundedResponse, Neon, agent_key, interaction, parse_interaction
from pipeline.state import PipelineState
from test_gemini import decisions, flash


def response(**fields):
    data = flash(**fields)['candidates'][0]['content']['parts'][0]['text']
    return dict(status='completed', steps=[
        dict(type='thought'), dict(type='model_output', content=[dict(type='text', text=data)])
    ], usage=dict(total_input_tokens=1000, total_output_tokens=500, total_thought_tokens=200))


class NeonTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {'GEMINI_API_KEY': 'test-only'}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.state = PipelineState(Path(tmp.name))
        self.source = dict(bill='HB1', pn=100, text='Schools 2027', fiscal_notes=[])
        self.client = Neon(Path(tmp.name) / 'no-config')

    def test_search_config_and_print_evidence(self):
        body = interaction(self.source)
        self.assertEqual(body['model'], 'gemini-4-neon')
        self.assertEqual(body['generation_config'], dict(max_output_tokens=65536, thinking_level='low'))
        self.assertEqual(body['tools'], [dict(type='google_search')])
        self.assertEqual(json.loads(body['input']), self.source)
        self.assertFalse(body['store'])
        with self.assertRaises(EvidenceError):
            parse_interaction(response(excerpt='Invented'), self.source)
        with self.assertRaises(ModelStatusError):
            parse_interaction(dict(response(), status='incomplete'), self.source)
        parsed = parse_interaction(response(), self.source)
        self.assertIsNone(parsed['funding'])
        self.assertEqual(parsed['fiscal_impact'], 'Not assessed')

    def test_grounded_output_never_saved(self):
        for kind in ('google_search_call', 'google_search_result', 'annotations', 'usage'):
            with self.subTest(kind=kind):
                raw = response()
                if kind == 'annotations':
                    raw['steps'][-1]['content'][0]['annotations'] = [dict(type='url_citation')]
                elif kind == 'usage':
                    raw['usage']['total_tool_use_tokens'] = 10
                else:
                    raw['steps'].insert(1, dict(type=kind))
                with patch.object(self.client, 'post', return_value=raw) as post:
                    with self.assertRaises(GroundedResponse):
                        self.client.analyze(self.source, self.state)
                    post.assert_called_once()
                self.assertFalse((self.state.path / 'HB1' / 'neon.json').exists())

    def test_flash_cache_stays_separate_and_decision_is_reused(self):
        other = Gemini(Path(self.state.path) / 'no-config')
        with patch.object(other, 'post', side_effect=[flash(), decisions()]):
            original = other.analyze(self.source, self.state)
        est = self.client.estimate([self.source], self.state)
        self.assertEqual((est['neon_calls'], est['decision_calls']), (1, 0))
        with patch.object(self.client, 'post', return_value=response()) as post:
            result = self.client.analyze(self.source, self.state)
            post.assert_called_once_with('interactions', interaction(self.source))
        self.assertEqual(result['model'], 'gemini-4-neon')
        self.assertEqual(self.client.usage_cost()['estimated_usd'], .0135)
        self.assertEqual(self.client.estimate([self.source], self.state)['neon_calls'], 0)
        self.assertEqual(self.client.read_cached(self.source, self.state), result)
        self.assertEqual(other.read_cached(self.source, self.state), original)
        self.assertIsNone(self.client.read_cached(dict(self.source, pn=200), self.state))
        self.assertIsNone(self.client.read_cached(dict(self.source, text='Schools 2028'), self.state))

    def test_short_quote_retry(self):
        with patch.object(self.client, 'post', side_effect=[response(excerpt='Invalid'), response(), decisions()]) as post:
            with self.assertRaises(EvidenceError):
                self.client.analyze(self.source, self.state)
            result = self.client.analyze(self.source, self.state, short_quotes=True)
            self.assertNotEqual(post.call_args_list[0].args[1], post.call_args_list[1].args[1])
            self.assertEqual(self.client.analyze(self.source, self.state), result)
            self.assertEqual(post.call_count, 3)

    def test_revision(self):
        with patch('pipeline.gemini.http.client.HTTPSConnection') as conn:
            reply = conn.return_value.getresponse.return_value
            reply.status = 200
            reply.read.return_value = b'{}'
            self.client.post('interactions', interaction(self.source))
            args = conn.return_value.request.call_args.args
            self.assertEqual(args[1], '/v1beta/interactions')
            self.assertEqual(args[3]['Api-Revision'], '2026-05-20')

    def test_best_cached_precedence_and_optional_decision(self):
        best = BestCached(Path(self.state.path) / 'no-config')
        self.assertIsNone(best.read_cached(self.source, self.state))

        # Flash + Decision -> selects flash
        flash_client = Gemini(Path(self.state.path) / 'no-config', thinking_level='low')
        with patch.object(flash_client, 'post', side_effect=[flash(summary='Flash draft'), decisions()]):
            flash_client.analyze(self.source, self.state)
        picked = best.read_cached(self.source, self.state)
        self.assertEqual(picked['model'], flash_client.model)
        self.assertEqual(picked['summary'], 'Flash draft')
        self.assertIn('decisions', picked)

        # Agent summary overrides Flash and keeps cached Decision
        agent_val = parse_interaction(response(summary='Agent draft'), self.source)
        self.state.write('HB1', 'agent', agent_key(self.source), agent_val)
        picked = best.read_cached(self.source, self.state)
        self.assertEqual(picked['model'], AGENT_MODEL)
        self.assertEqual(picked['summary'], 'Agent draft')
        self.assertIn('decisions', picked)

        # Neon summary overrides Agent and Flash
        with patch.object(self.client, 'post', return_value=response(summary='Neon draft')):
            self.client.analyze(self.source, self.state)
        picked = best.read_cached(self.source, self.state)
        self.assertEqual(picked['model'], 'gemini-4-neon')
        self.assertEqual(picked['summary'], 'Neon draft')

        # Missing Decision still returns validated Agent summary without fabricating decisions
        other_src = dict(self.source, bill='HB2')
        self.state.write('HB2', 'agent', agent_key(other_src), agent_val)
        picked2 = best.read_cached(other_src, self.state)
        self.assertEqual(picked2['model'], AGENT_MODEL)
        self.assertNotIn('decisions', picked2)
        self.assertIsNone(best.read_cached(dict(other_src, text='Schools 2028'), self.state))
