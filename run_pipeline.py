"""Pennsylvania adaptation of the Maryland Legi-Assist pipeline."""
import argparse
import base64
import gzip
from html import escape
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile
from pipeline.download import download_session_data, fetch, fetch_note
from pipeline.convert import odt_text, pdf_text
from pipeline.state import PipelineState, atomic, digest, encode
from pipeline.reviews import REVIEWS
from pipeline.impact import AGENCIES, inspect_bill, export_review, score_agencies
from pipeline.gemini import Gemini, THINKING_LEVELS
from pipeline.qa import PROMPT, setup_client, run_qa, evidence, topics

ROOT = Path(__file__).resolve().parent


def document(bill, get=fetch):
    pdf = bill['pdf']
    if not pdf:
        raise ValueError('No published printer number')
    url = pdf.replace('/text/PDF/', '/text/DOC/')
    try:
        text = odt_text(get(url))
        fmt = 'ODT'
    except (ValueError, OSError, BadZipFile, ParseError, KeyError) as exc:
        print(f"{bill['BillNumber']} falling back to PDF ({type(exc).__name__})")
        text, fmt, url = pdf_text(get(pdf)), 'PDF', pdf
    return dict(text=text,format=fmt,url=url,pn=bill['pn'])


def process_bill(bill, state, selected, args, client):
    code = bill['BillNumber']
    key = digest([1,bill['pdf'],bill['last_updated']])
    doc = state.read(code,'bill',key)
    chosen = code in selected
    if chosen and (args.refresh or not doc):
        doc = document(bill)
        state.write(code,'bill',key,doc)
    if not doc:
        return
    bill['document'] = doc
    doc['notes'] = []
    failures = []
    for note in bill['notes']:
        nkey = digest([key,note])
        stage = 'note-'+digest(note['url'])[:16]
        text = state.read(code,stage,nkey)
        if chosen and args.notes and (args.refresh or not text):
            try:
                text = pdf_text(fetch_note(note['url']),note=True)
                state.write(code,stage,nkey,text)
            except Exception as exc:
                failures.append(f"{note['label']} {exc}")
        if text:
            doc['notes'].append(dict(note,text=text))
    if isinstance(client, Gemini) and client.offline:
        if (not selected or chosen) and not failures:
            try:
                source = evidence(bill, doc)
            except ValueError:
                return
            analysis = client.read_cached(
                source, state,
                short_quotes=getattr(args, 'short_quotes', False),
                decisions_only=getattr(args, 'decisions_only', False),
            )
            if analysis is not None:
                bill['analysis'] = analysis
        return
    if chosen and client is not None and not failures:
        source = evidence(bill,doc)
        if isinstance(client, Gemini):
            bill['analysis'] = client.analyze(
                source, state, args.refresh,
                short_quotes=getattr(args, 'short_quotes', False),
                decisions_only=getattr(args, 'decisions_only', False),
            )
            return
        qkey = digest([source,PROMPT,args.model_family,args.model])
        result = state.read(code,'qa',qkey)
        if not result or args.refresh:
            result = run_qa(client,args.model_family,args.model,source)
            state.write(code,'qa',qkey,result)
        bill['analysis'] = result
    if failures:
        raise ValueError(' / '.join(failures))


def pack(data):
    return base64.b64encode(gzip.compress(encode(data),compresslevel=4,mtime=0)).decode()


def export_frontend_data(directory, session, stamp, bills):
    rows, details = [], {}
    for b in bills.values():
        b['topics'] = topics(b)
        b['impact'] = impact = inspect_bill(b)
        row = {k:v for k,v in b.items() if k not in ('actions','sponsors','document','analysis','impact')}
        row['last'] = b['actions'][-1]['fullAction'] if b['actions'] else ''
        row['committees'] = list(dict.fromkeys(a['committee'] for a in b['actions'] if a['committee']))
        row['has_text'] = bool(b.get('document'))
        row['scores'] = {code:v['score'] for code,v in impact['scores'].items()}
        row['signals'] = impact['tags']
        row['coverage'] = impact['coverage']
        row['briefs'] = [card['title'] for card in impact['cards']]
        row['areas'] = sorted({area for f in impact['findings'] for area in f['domains']})
        if analysis := b.get('analysis'):
            row['has_ai'] = True
            if decisions := analysis.get('decisions'):
                row['ai'] = decisions
                row['ai_review'] = any(d['review'] for d in decisions.values())
                row['ai_topic_review'] = bool(decisions.get('topic', {}).get('review'))
                row['ai_reporting_review'] = bool(decisions.get('reporting', {}).get('review'))
                row['ai_agencies'] = [a['code']+' '+str(a['rating'])+'/5' for a in analysis.get('relevance', [])]
        rows.append(row)
        details[b['BillNumber']] = pack({k:b[k] for k in ('actions','sponsors','document','analysis','impact') if k in b})
    export_review(directory,session,bills)
    index = dict(session=session,exported=stamp,bills=rows,agencies={k:v[0] for k,v in AGENCIES.items()})
    atomic(directory/'frontend_data.json',encode(index))
    web = ROOT / 'web'
    template = (web / 'template.html').read_text(encoding='utf-8')
    for token, path in [('__USWDS__', 'vendor/uswds.css'), ('__STYLES__', 'app.css'), ('__SCRIPT__', 'app.js')]:
        template = template.replace(token, (web / path).read_text(encoding='utf-8'))
    licenses = [ROOT / 'LICENSE', web / 'vendor/OFL.txt', web / 'vendor/USWDS-LICENSE.md']
    credits = '\n\n'.join(file.read_text(encoding='utf-8') for file in licenses)
    template = template.replace('__CREDITS__', escape(credits))
    page = template.replace('__PACKED_INDEX__',pack(index)).replace('{"__PACKED_DETAILS__":0}', encode(details).decode())
    atomic(directory/'index.html',page.encode())
    atomic(directory/'legislation.json',encode(list(bills.values())))


def main():
    parser = argparse.ArgumentParser(description='Legi-Assist PA')
    parser.add_argument('--session',default='2025_0')
    parser.add_argument('--archive',type=Path,help='Local ZIP or raw XML')
    parser.add_argument('--out',type=Path,default=ROOT/'data')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--bill',nargs='+',type=str.upper)
    group.add_argument('--all',action='store_true',help='Fetch all current prints')
    group.add_argument('--briefs',action='store_true',help='Fetch available 2025_0 PDE brief prints')
    group.add_argument('--agency',type=str.upper,choices=sorted(AGENCIES),help='Fetch text for metadata candidates')
    parser.add_argument('--min-score',type=int,default=35,help='Metadata threshold for --agency (1 to 60)')
    group.add_argument('--limit',type=int,help='Fetch N most recently updated documents')
    parser.add_argument('--workers',type=int,choices=range(1,11),default=4)
    parser.add_argument('--notes',action='store_true')
    parser.add_argument('--refresh',action='store_true')
    parser.add_argument('--model-family',choices=['gemini','gpt','anthropic','anthropic_bedrock','ollama'])
    parser.add_argument('--model')
    parser.add_argument('--ai', action='store_true', help='Run Gemini analysis and classification on selected bills')
    parser.add_argument('--cached-ai', action='store_true', help='Attach validated cached Gemini analysis offline without calling the API')
    parser.add_argument('--estimate', action='store_true', help='Estimate uncached Gemini tokens and USD cost for selected bills without calling the API')
    parser.add_argument('--thinking-level', choices=list(THINKING_LEVELS), help='Override Gemini Flash thinking level (low, medium, high)')
    parser.add_argument('--short-quotes', action='store_true', help='Request shorter verbatim excerpts from Gemini Flash')
    parser.add_argument('--decisions-only', action='store_true', help='Run or estimate only the Gemini Decisions API without Flash')
    args = parser.parse_args()
    gemini_mode = args.ai or args.cached_ai or args.estimate
    if gemini_mode and (args.model or args.model_family):
        parser.error('Gemini flags use AI_MODEL and DECISION_MODEL instead of --model-family/--model')
    if args.ai and args.cached_ai:
        parser.error('Choose either --ai or --cached-ai')
    if (args.thinking_level or args.short_quotes or args.decisions_only) and not gemini_mode:
        parser.error('--thinking-level, --short-quotes, and --decisions-only require --ai, --cached-ai, or --estimate')
    if bool(args.model_family) != bool(args.model):
        parser.error('Provide both --model-family and --model')
    if args.limit is not None and args.limit < 1:
        parser.error('Limit must be positive')
    if (args.ai or args.estimate or args.notes or args.model or args.refresh) and not (args.all or args.limit or args.bill or args.agency or args.briefs):
        parser.error('Choose --bill, --briefs, --agency, --limit or --all for document processing')
    try:
        client = Gemini(ROOT/'.env.local', offline=(not args.ai or args.estimate),
                        thinking_level=args.thinking_level) if gemini_mode else None
    except ValueError as exc:
        parser.error(str(exc))
    stamp, bills = download_session_data(args.session,args.archive.read_bytes() if args.archive else None)
    selected = set(args.bill or [])
    if args.briefs and args.session=='2025_0':
        selected=set(REVIEWS).intersection(bills)
    if args.agency:
        if not 1 <= args.min_score <= 60:
            parser.error('--min-score must be between 1 and 60')
        selected={k for k,b in bills.items() if score_agencies(b,[]).get(args.agency,{}).get('score',0)>=args.min_score}
    if args.all:
        selected = set(bills)
    if args.limit:
        selected = set(sorted(bills,key=lambda k:bills[k]['last_updated'],reverse=True)[:args.limit])
    if selected - bills.keys():
        parser.error(f'Unknown bills {selected - bills.keys()}')
    directory = args.out/args.session
    state = PipelineState(directory)
    if args.estimate:
        sources, uncached_docs, ineligible = [], 0, 0
        for code in sorted(selected):
            b = bills[code]
            key = digest([1, b['pdf'], b['last_updated']])
            doc = state.read(code, 'bill', key)
            if not doc:
                uncached_docs += 1
                continue
            doc['notes'] = []
            for note in b['notes']:
                nkey = digest([key, note])
                text = state.read(code, 'note-' + digest(note['url'])[:16], nkey)
                if text:
                    doc['notes'].append(dict(note, text=text))
            try:
                sources.append(evidence(b, doc))
            except ValueError:
                ineligible += 1
        est = client.estimate(sources, state, refresh=args.refresh,
                              short_quotes=args.short_quotes, decisions_only=args.decisions_only)
        print(f"Estimate for {len(selected)} selected bills ({est['bills']} eligible cached, "
              f"{uncached_docs} uncached docs, {ineligible} ineligible):")
        print(f"  Models: flash={client.model} (thinking={est['thinking_level']}), decision={client.decision}")
        print(f"  Uncached calls: flash={est['flash_calls']}, decision={est['decision_calls']}")
        print(f"  Estimated tokens: flash_in={est['flash_input_tokens']:,}, "
              f"flash_out={est['flash_output_tokens']:,}, decision_in={est['decision_input_tokens']:,}")
        print(f"  Estimated USD: ${est['estimated_usd']:.4f} current rate "
              f"(${est['standard_rate_usd']:.4f} at Jan 2027 standard Flash rate)")
        if est['oversized_decisions']:
            print(f"  Warning: {est['oversized_decisions']} bill(s) exceed Gemini Decision context limit")
        return
    if args.model:
        client = setup_client(args.model_family)
    failures = {}
    print(f'{len(bills)} records, {len(selected)} selected for text processing')
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = {executor.submit(process_bill,b,state,selected,args,client):k for k,b in bills.items()}
        for future in as_completed(futures):
            code = futures[future]
            try:
                future.result()
            except Exception as exc:
                failures[code] = str(exc)
                print(f'{code} error: {exc}')
    if isinstance(client, Gemini) and not client.offline:
        summary = client.usage_cost()
        if summary['flash_calls'] or summary['decision_calls']:
            print(f"Gemini usage: flash={summary['flash_calls']} calls "
                  f"({summary['flash_input']:,} in / {summary['flash_output']:,} out, "
                  f"{summary['flash_thoughts']:,} thinking), "
                  f"decision={summary['decision_calls']} calls ({summary['decision_input']:,} in), "
                  f"est. ${summary['estimated_usd']:.4f}")
    atomic(directory/'errors.json',encode(failures))
    export_frontend_data(directory,args.session,stamp,bills)
    print(directory/'index.html')
    if failures:
        raise SystemExit(f'{len(failures)} records require review. See errors.json')


if __name__ == '__main__':
    main()
