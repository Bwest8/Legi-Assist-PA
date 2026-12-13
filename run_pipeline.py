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
from pipeline.gemini import Gemini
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
    if chosen and client is not None and not failures:
        source = evidence(bill,doc)
        if isinstance(client, Gemini):
            bill['analysis'] = client.analyze(source, state, args.refresh)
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
                row['ai_agencies'] = [a['code']+' '+str(a['rating'])+'/5' for a in analysis['relevance']]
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
    args = parser.parse_args()
    if args.ai and (args.model or args.model_family):
        parser.error('--ai uses AI_MODEL and DECISION_MODEL instead of provider flags')
    if bool(args.model_family) != bool(args.model):
        parser.error('Provide both --model-family and --model')
    if args.limit is not None and args.limit < 1:
        parser.error('Limit must be positive')
    if (args.ai or args.notes or args.model or args.refresh) and not (args.all or args.limit or args.bill or args.agency or args.briefs):
        parser.error('Choose --bill, --briefs, --agency, --limit or --all for document processing')
    try:
        client = Gemini(ROOT/'.env.local') if args.ai else None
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
    atomic(directory/'errors.json',encode(failures))
    export_frontend_data(directory,args.session,stamp,bills)
    print(directory/'index.html')
    if failures:
        raise SystemExit(f'{len(failures)} records require review. See errors.json')


if __name__ == '__main__':
    main()
