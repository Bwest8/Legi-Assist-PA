import csv
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from pipeline.gemini import EvidenceError, Gemini, ModelStatusError
from pipeline.neon import (AGENT_MODEL, BestCached, GroundedResponse, Neon,
                           agent_key, export_pde_analysis, interaction, parse_interaction)
from pipeline.qa import evidence
from pipeline.state import PipelineState, digest
from run_pipeline import collect_delta, collect_estimate_inputs, process_bill
from test_gemini import bill, decisions, flash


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

    def test_best_cached_thread_safe_flash_lookup(self):
        # Populate Flash caches at distinct thinking levels and read concurrently without mutating client state.
        sources = []
        for idx, level in enumerate((None, 'low', 'medium', 'high') * 4):
            src = dict(self.source, bill=f'HB{idx + 10}')
            sources.append(src)
            fc = Gemini(Path(self.state.path) / 'no-config', thinking_level=level)
            with patch.object(fc, 'post', side_effect=[flash(summary=f'Flash {level} {idx}'), decisions()]):
                fc.analyze(src, self.state)
        best = BestCached(Path(self.state.path) / 'no-config')
        self.assertEqual(best.thinking_level, 'low')
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda s: best.read_cached(s, self.state), sources))
        self.assertEqual(best.thinking_level, 'low')
        for idx, res in enumerate(results):
            self.assertIsNotNone(res)
            self.assertEqual(res['model'], best.model)
            self.assertIn(f' {idx}', res['summary'])

    def test_agent_key_invalidates_on_model_or_prompt_change(self):
        base = agent_key(self.source)
        self.assertNotEqual(base, agent_key(self.source, model='other-agent'))
        self.assertNotEqual(base, agent_key(self.source, prompt='Different prompt'))
        self.assertNotEqual(base, agent_key(dict(self.source, text='Schools 2028')))

    def test_neon_refresh_refreshes_decision_too(self):
        with patch.object(self.client, 'post', side_effect=[response(), decisions()]) as post:
            self.client.analyze(self.source, self.state)
            self.assertEqual(post.call_count, 2)
        with patch.object(self.client, 'post', side_effect=[response(summary='Updated'), decisions()]) as post:
            refreshed = self.client.analyze(self.source, self.state, refresh=True)
            self.assertEqual(post.call_count, 2)
            self.assertEqual(refreshed['summary'], 'Updated')

    def test_csv_status_distinguishes_decisions_only_from_excerpts(self):
        b_full = dict(bill(), BillNumber='HB1', impact=dict(scores={'PDE': {'score': 40}}, tags=[]),
                      analysis=dict(model='gemini-4-neon', summary='Has summary', excerpt='Schools 2027',
                                    relevance=[], decisions=decisions()['answers']))
        b_dec = dict(bill(), BillNumber='HB2', impact=dict(scores={'PDE': {'score': 40}}, tags=[]),
                     analysis=dict(decision_model='gemini-decision-1',
                                   decisions={'topic': {'label': 'Education', 'confidence': 0.9, 'review': False},
                                              'reporting': {'label': 'None', 'confidence': 0.9, 'review': False}}))
        b_err = dict(bill(), BillNumber='HB3', impact=dict(scores={'PDE': {'score': 40}}, tags=[]))
        bills = {'HB1': b_full, 'HB2': b_dec, 'HB3': b_err}
        out = self.state.path.parent
        export_pde_analysis(out, '2025_0', bills, {'HB1', 'HB2', 'HB3'}, {'HB3': 'Search used'})
        with (out / 'pde_neon.csv').open(encoding='utf-8-sig', newline='') as f:
            rows = {r['Measure']: r for r in csv.DictReader(f)}
        self.assertEqual(rows['HB1']['Analysis status'], 'Validated excerpts')
        self.assertEqual(rows['HB2']['Analysis status'], 'Decisions only (no excerpts)')
        self.assertEqual(rows['HB3']['Analysis status'], 'Search used')

    def test_offline_process_bill_never_downloads_and_live_note_failure_raises(self):
        b = dict(bill(), notes=[dict(label='Fiscal Note', pn=1000, url='https://example.invalid/note.pdf')])
        offline = BestCached(Path(self.state.path) / 'no-config')
        with patch('run_pipeline.document', side_effect=AssertionError('must not download doc')), \
                patch('run_pipeline.fetch_note', side_effect=AssertionError('must not download note')):
            process_bill(b, self.state, {'HB1'}, SimpleNamespace(refresh=True, notes=True), offline)
        self.assertNotIn('document', b)
        # Cached doc with uncached note in offline mode must still avoid fetch_note
        key = digest([1, b['pdf'], b['last_updated']])
        self.state.write('HB1', 'bill', key, dict(format='ODT', text='Schools 2027', pn=1000, url=b['pdf']))
        with patch('run_pipeline.fetch_note', side_effect=AssertionError('must not download note')):
            process_bill(b, self.state, {'HB1'}, SimpleNamespace(refresh=False, notes=True), offline)
        # Non-offline run must raise on note fetch failure rather than suppressing it
        b2 = dict(bill(), notes=[dict(label='Fiscal Note', pn=1000, url='https://example.invalid/note.pdf')])
        with patch('run_pipeline.fetch_note', side_effect=OSError('network error')), \
                patch.object(self.client, 'post', side_effect=AssertionError('must not call model on note failure')):
            with self.assertRaisesRegex(ValueError, 'Fiscal Note network error'):
                process_bill(b2, self.state, {'HB1'}, SimpleNamespace(refresh=False, notes=True), self.client)

    def test_delta_includes_missing_decision_and_estimate_tracks_uncached(self):
        b1 = dict(bill(), BillNumber='HB1',
                  notes=[dict(label='Fiscal Note', pn=1000, url='https://example.invalid/f1.pdf')])
        b2 = dict(bill(), BillNumber='HB2', pdf='https://www.palegis.us/legislation/bills/text/PDF/2025/0/HB0002PN1001.pdf')
        bills = {'HB1': b1, 'HB2': b2}
        # Cache HB1 doc and agent summary, but omit its matching fiscal note and decision
        key1 = digest([1, b1['pdf'], b1['last_updated']])
        doc1 = dict(format='ODT', text='Schools 2027', pn=1000, url=b1['pdf'])
        self.state.write('HB1', 'bill', key1, doc1)
        src1 = evidence(b1, dict(doc1, notes=[]))
        self.state.write('HB1', 'agent', agent_key(src1), parse_interaction(response(), src1))

        # Estimate inputs must flag HB2 as uncached_doc and HB1 as uncached_note + uncached_matching_fiscal
        prep = collect_estimate_inputs(bills, {'HB1', 'HB2'}, self.state)
        self.assertEqual(len(prep['sources']), 1)
        self.assertEqual(prep['uncached_docs'], 1)
        self.assertEqual(prep['uncached_notes'], 1)
        self.assertEqual(prep['uncached_matching_fiscal'], 1)

        # Even when note IS cached, missing Decision on HB1 must remain in dec_delta AND changed
        nkey = digest([key1, b1['notes'][0]])
        self.state.write('HB1', 'note-' + digest(b1['notes'][0]['url'])[:16], nkey, 'No fiscal impact')
        src1_with_note = evidence(b1, dict(doc1, notes=[dict(b1['notes'][0], text='No fiscal impact')]))
        self.state.write('HB1', 'agent', agent_key(src1_with_note),
                         parse_interaction(response(fiscal_impact='No fiscal impact'), src1_with_note))
        delta = collect_delta({'HB1': b1}, {'HB1'}, self.state, BestCached(Path(self.state.path) / 'no-config'))
        self.assertEqual(delta['doc_delta'], [])
        self.assertEqual(delta['note_delta'], [])
        self.assertEqual(delta['ai_delta'], [])
        self.assertEqual(delta['dec_delta'], ['HB1'])
        self.assertEqual(delta['changed'], ['HB1'])
