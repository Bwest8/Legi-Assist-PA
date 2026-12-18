"""Gemini 4 Neon via Interactions. Never persist web-grounded responses."""
import json

from .gemini import (FIELDS, INSTRUCTIONS, INTERACTIONS_REVISION, PRICING, SHORT_QUOTES,
                     Gemini, ModelStatusError, obj, require, validate_fields)
from .state import digest

MODEL = 'gemini-4-neon'
AGENT_MODEL = 'antigravity-agent'
MAX_OUTPUT = 65536
# USD per million tokens, https://aistudio.google.com/docs/models/gemini-4-neon#pricing
INPUT_RATE, CACHED_RATE, OUTPUT_RATE = 3.0, 0.15, 15.0
PDE_PROMPT = """
Focus on Pennsylvania Department of Education (PDE) impacts. Explain whether
PDE itself, school entities or other parties must act. For reporting, identify
who supplies what data to whom and when, and distinguish explicit PIMS references
from possible indirect impacts. Say when no direct PDE duty is identified.
Use the supplied print as the sole source of statutory evidence. Search is
available but external content cannot establish duties, costs or timelines.
Only use verbatim words inside a single span for every excerpt, retaining
punctuation. For fiscal impacts use only the supplied matching fiscal notes.
"""


class GroundedResponse(ValueError):
    """Search material must stay out of the offline cache and viewer."""


def interaction(source, short_quotes=False):
    return dict(model=MODEL, store=False,
                input=json.dumps(source, ensure_ascii=False),
                system_instruction=INSTRUCTIONS + PDE_PROMPT + (SHORT_QUOTES if short_quotes else ''),
                tools=[dict(type='google_search')],
                generation_config=dict(max_output_tokens=MAX_OUTPUT, thinking_level='low'),
                response_format=dict(type='text', mime_type='application/json', schema=obj(FIELDS)))


def parse_interaction(raw, source):
    if (raw.get('usage') or {}).get('total_tool_use_tokens'):
        raise GroundedResponse('Tool use detected. Response excluded.')
    steps = raw.get('steps') or []
    if any(step.get('type', '').startswith('google_search') for step in steps):
        raise GroundedResponse('Search used. Response excluded.')
    if any(part.get('annotations') for step in steps if step.get('type') == 'model_output'
           for part in step.get('content', [])):
        raise GroundedResponse('Annotated response excluded.')
    if raw.get('status') != 'completed' or not steps or steps[-1].get('type') != 'model_output':
        raise ModelStatusError('Incomplete Neon interaction')
    parts = steps[-1]['content']
    require(all(part.get('type') == 'text' for part in parts))
    data = json.loads(''.join(part['text'] for part in parts))
    return validate_fields(data, source)


def neon_key(body):
    return digest([1, 'interactions', INTERACTIONS_REVISION, body])


def agent_key(source):
    return digest([1, 'agent', source])


class Neon(Gemini):
    """Keep the pre-existing Decision cache independent of Neon and Flash."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, thinking_level='low', **kwargs)
        self.usage.update(neon_calls=0, neon_input=0, neon_output=0, neon_thoughts=0,
                          neon_cached=0, neon_grounded=0)

    def usage_cost(self):
        with self._lock:
            u = dict(self.usage)
        cost = (INPUT_RATE * (u['neon_input'] - u['neon_cached']) + CACHED_RATE * u['neon_cached']
                + OUTPUT_RATE * u['neon_output'] + PRICING['decision'][0] * u['decision_input']) / 1e6
        return dict(u, estimated_usd=round(cost, 5))

    def estimate(self, sources, state, *, refresh=False, short_quotes=False, **kwargs):
        dec = super().estimate(sources, state, refresh=refresh, decisions_only=True)
        requests = [interaction(s, short_quotes) for s in sources
                    if refresh or self._cached_summary(s, state) is None]
        tokens = sum(len(json.dumps(body, ensure_ascii=False)) // 4 for body in requests)
        base = tokens * INPUT_RATE / 1e6 + dec['estimated_usd']
        per_thousand = OUTPUT_RATE * len(requests) / 1000
        return dict(dec, neon_calls=len(requests), neon_input=tokens,
                    low_usd=base + per_thousand, high_usd=base + 3 * per_thousand)

    @staticmethod
    def _cached_summary(source, state):
        for short in (False, True):
            key = neon_key(interaction(source, short))
            summary = state.read(source['bill'], 'neon', key)
            if summary is not None:
                return summary
        return None

    def read_cached(self, source, state, **kwargs):
        summary = self._cached_summary(source, state)
        routing = super().read_cached(source, state, decisions_only=True)
        if summary is not None and routing is not None:
            return dict(summary, **routing, model=MODEL)

    def analyze(self, source, state, refresh=False, *, short_quotes=False, **kwargs):
        code = source['bill']
        summary = None if refresh else self._cached_summary(source, state)
        if summary is None:
            body = interaction(source, short_quotes)
            raw = self.post('interactions', body)
            usage = raw.get('usage') or {}
            with self._lock:
                self.usage['neon_calls'] += 1
                for k in ('input', 'cached'):
                    self.usage['neon_'+k] += usage.get('total_'+k+'_tokens', 0) or 0
                thoughts = usage.get('total_thought_tokens', 0) or 0
                self.usage['neon_thoughts'] += thoughts
                self.usage['neon_output'] += (usage.get('total_output_tokens', 0) or 0) + thoughts
            try:
                summary = parse_interaction(raw, source)
            except GroundedResponse:
                with self._lock:
                    self.usage['neon_grounded'] += 1
                raise
            except (LookupError, AttributeError, TypeError, json.JSONDecodeError):
                raise ValueError('Invalid Neon response') from None
            state.write(code, 'neon', neon_key(body), summary)
        routing = super().analyze(source, state, decisions_only=True)
        return dict(summary, **routing, model=MODEL)


class BestCached(Neon):
    """Offline reader selecting best validated cached summary: neon -> agent -> flash."""
    def __init__(self, *args, **kwargs):
        kwargs['offline'] = True
        super().__init__(*args, **kwargs)

    def _cached_flash(self, source, state, short_quotes=False):
        code = source['bill']
        seen = set()
        original = self.thinking_level
        try:
            for level in (None, 'low', 'medium', 'high'):
                if level in seen:
                    continue
                seen.add(level)
                self.thinking_level = level
                endpoint, payload, alternate, _ = self._requests(source, short_quotes=short_quotes)
                for variant in (payload, alternate):
                    result = state.read(code, 'flash', digest([1, endpoint, variant]))
                    if result is not None:
                        return result
        finally:
            self.thinking_level = original
        return None

    def read_cached(self, source, state, *, short_quotes=False, **kwargs):
        summary, model = self._cached_summary(source, state), MODEL
        if summary is None:
            summary, model = state.read(source['bill'], 'agent', agent_key(source)), AGENT_MODEL
        if summary is None:
            summary, model = self._cached_flash(source, state, short_quotes=short_quotes), self.model
        routing = super(Neon, self).read_cached(source, state, decisions_only=True)
        if summary is not None:
            return dict(summary, **(routing or {}), model=model)
        return routing


def export_pde_analysis(directory, session, bills, selected, failures):
    """One row per selected print, with missing analyses visible to reviewers."""
    import csv
    from io import StringIO
    from .impact import safe
    from .state import atomic

    stream = StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow([
        'Session', 'Measure', 'PN', 'Act', 'Official title', 'Official record', 'Bill PDF',
        'PDE screening score', 'PIMS text match', 'Summary model', 'Analysis status',
        'AI summary', 'AI bill excerpt', 'AI PDE rating (1–5)', 'AI PDE rationale', 'AI PDE excerpt',
        'AI responsible party', 'AI stakeholders', 'AI effective date', 'AI reporting impact',
        'Matching fiscal notes', 'AI fiscal impact', 'AI amount (USD)', 'Decision model',
        'Decision topic', 'Topic confidence', 'Topic review', 'Decision reporting',
        'Reporting confidence', 'Reporting review'
    ])
    for code in sorted(selected, key=lambda k: (k[:2], int(k[2:]))):
        b = bills[code]
        a = b.get('analysis', {})
        pde = next((item for item in a.get('relevance', []) if item['code'] == 'PDE'), {})
        decisions = a.get('decisions', {})
        topic, reporting = decisions.get('topic', {}), decisions.get('reporting', {})
        notes = [n['url'] for n in b.get('document', {}).get('notes', [])
                 if n['pn'] == b['pn'] and 'Fiscal' in n['label']]
        status = 'Validated excerpts' if a else failures.get(code, 'No validated analysis')
        writer.writerow(map(safe, [
            session, code, b['pn'], b['act'], b['title'], b['url'], b['pdf'],
            b['impact']['scores'].get('PDE', {}).get('score'), 'PIMS mentioned' in b['impact']['tags'],
            a.get('model'), status, a.get('summary'), a.get('excerpt'), pde.get('rating'),
            pde.get('reason'), pde.get('excerpt'), a.get('responsible_party'), a.get('stakeholders'),
            a.get('effective_date'), a.get('reporting_impact'), ' | '.join(notes),
            a.get('fiscal_impact'), a.get('funding'), a.get('decision_model'),
            topic.get('label'), topic.get('confidence'), topic.get('review'),
            reporting.get('label'), reporting.get('confidence'), reporting.get('review')
        ]))
    atomic(directory/'pde_neon.csv', stream.getvalue().encode('utf-8-sig'))
