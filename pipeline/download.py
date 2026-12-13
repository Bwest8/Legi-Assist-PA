"""PA General Assembly session index and restricted document downloads."""
from datetime import datetime, timezone
from html import unescape
from io import BytesIO
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from xml.etree import ElementTree as ET
from zipfile import ZipFile
import re
import time

BASE = 'https://www.palegis.us'
HOSTS = {'www.palegis.us', 'palegis.us', 'www.ifo.state.pa.us', 'www.ifo.pa.gov'}
ACT = re.compile(r'\bAct No\.\s*(\d+[A-Z]?)\s+of\s+(\d{4})\b', re.I)
LIMIT = 128 * 1024 * 1024


def official(url):
    if not url:
        return ''
    full = urljoin(BASE, url)
    parts = urlsplit(full)
    if parts.scheme != 'https' or parts.netloc.lower() not in HOSTS:
        raise ValueError(f'Unrecognized source {url}')
    return full


class Redirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, official(newurl))


def fetch(url):
    req = Request(official(url), headers={'User-Agent': 'Legi-Assist-PA/1.0 (legislative research)'})
    for attempt in range(3):
        try:
            with build_opener(Redirect).open(req, timeout=45) as response:
                data = response.read(LIMIT + 1)
                if not data or len(data) > LIMIT:
                    raise ValueError('Empty or oversized response')
                return data
        except (HTTPError, URLError, TimeoutError) as exc:
            if attempt == 2 or getattr(exc, 'code', 500) not in (429, 500, 502, 503, 504):
                raise
            time.sleep(2 ** (attempt + 1))


def fetch_note(url):
    """Follow the IFO viewer only for the same official actuarial PDF."""
    data = fetch(url)
    parts = urlsplit(url)
    if (b'%PDF-' in data[:1024] or parts.hostname not in {'www.ifo.state.pa.us', 'www.ifo.pa.gov'}
            or not re.fullmatch(r'/Resources/Documents/Actuarial/[\w.-]+\.pdf', parts.path, re.I)):
        return data
    viewer = f'getfile.cfm?file={parts.path[1:]}&view=true'
    html = unescape(data.decode('utf-8', errors='replace'))
    if re.search(r"""<iframe\b[^>]*\bsrc=["']""" + re.escape(viewer) + r"""["']""", html, re.I):
        return fetch(official(urljoin(url, '/' + viewer)))
    return data


def stamp(value):
    if not value:
        return ''
    value = re.sub(r' EST$', ' -0500', value)
    value = re.sub(r' EDT$', ' -0400', value)
    return datetime.strptime(value, '%B %d, %Y %I:%M:%S %p %z').astimezone(timezone.utc).isoformat()


def field(node, name):
    return unescape((node.findtext(name) or '').strip())


def supporting(bill, pn, reverted):
    groups = {}
    for group in bill.findall('supportingDocuments/pnSupportingDocuments'):
        num = int(group.get('relatedPN'))
        for item in group.findall('document'):
            label = (item.text or '').strip()
            if label not in ('House Fiscal Note', 'Senate Fiscal Note', 'Actuarial Note'):
                continue
            url = official(item.get('documentUrl'))
            if url:
                kind = 'actuarial' if label == 'Actuarial Note' else 'fiscal'
                groups.setdefault(kind, {}).setdefault(num, {})[url] = label
    notes = []
    for by_pn in groups.values():
        chosen = pn if reverted and pn in by_pn else max(by_pn)
        notes.extend(dict(label=label, pn=chosen, url=url) for url, label in by_pn[chosen].items())
    return notes


def parse_bill(b, year, session):
    key = field(b, 'body') + field(b, 'type')
    number = int(field(b, 'number'))
    if key not in {'HB','SB','HR','SR'} or number <= 0:
        raise ValueError(f'Unexpected identifier {key}{number}')
    code = f'{key}{number}'
    path = f'{year}/{session}' if session else str(year)
    sponsors = [dict(name=unescape((x.text or '').strip()), party=x.get('party',''),
                     chamber=x.get('body',''), sequence=x.get('sequenceNumber',''),
                     district=x.get('districtNumber', x.get('distictNumber','')))
                for x in b.findall('sponsors/sponsor')]
    prime = next((s['name'] for s in sponsors if s['sequence'] == '01'), '')
    memo = b.find('cosponsorshipMemo')
    history, act = [], ''
    for action in b.findall('actionHistory/action'):
        record = {k: field(action,k) for k in ('date','verb','committee','fullAction','rollCallVote','printersNumber')}
        record['chamber'] = action.get('actionChamber','')
        history.append(record)
        match = ACT.search(record['fullAction']) or ACT.search(record['verb'])
        if match:
            act = f'Act {match[1]} of {match[2]}'
    prints = [x for x in b.findall('printersNumberHistory/number') if (x.text or '').strip().isdigit()]
    versions = {int(x.text): x.get('billTextPdfUrl') for x in reversed(prints)}
    highest = max(versions, default=None)
    current = next((int(x.text) for x in prints if x.get('sequence') == '01'), None)
    last = next((int(a['printersNumber']) for a in reversed(history) if a['printersNumber'].isdigit()), None)
    # The chamber can explicitly restore an earlier print. Never merge amendments.
    reverted = current is not None and current != highest and current == last
    pn = current if reverted else highest
    pdf = ''
    if pn is not None:
        pdf = official(versions[pn] or f'/legislation/bills/text/PDF/{year}/{session}/{key}{number:04d}/PN{pn:04d}')
    return dict(id=b.get('id'), BillNumber=code, subtype=field(b,'subType'),
                title=field(b,'shortTitle'), subject=field(b,'cosponsorshipMemo'),
                memo=official(memo.get('memoUrl')) if memo is not None else '',
                prime=prime, sponsors=sponsors, actions=history, act=act,
                last_updated=stamp(b.get('lastUpdate')), pn=pn, highest=highest, reverted=reverted,
                pdf=pdf, url=official(f'/legislation/bills/{path}/{code.lower()}'),
                notes=supporting(b,pn,reverted))


def download_session_data(session, archive=None):
    if not re.fullmatch(r'\d{3}[13579]_\d+', session):
        raise ValueError('Expected an odd start year and session, e.g. 2025_0')
    year, index = map(int, session.split('_'))
    payload = archive if archive is not None else fetch(f'{BASE}/data/file?documentType=BillHistoryData&session={session}')
    if payload.startswith(b'PK'):
        with ZipFile(BytesIO(payload)) as z:
            members = [m for m in z.infolist() if m.filename.lower().endswith('.xml')]
            if len(members) != 1 or members[0].file_size > LIMIT:
                raise ValueError('Expected one session XML file')
            payload = z.read(members[0])
    if len(payload) > LIMIT or b'<!DOCTYPE' in payload:
        raise ValueError('Invalid XML payload')
    bills = {}
    export = count = None
    for event, node in ET.iterparse(BytesIO(payload), events=('start','end')):
        if event == 'start' and node.tag == 'historyExport':
            export, count = node.get('exportDate'), int(node.get('totalDocuments', '-1'))
        if event == 'start' and node.tag == 'session' and 'year' in node.attrib:
            if (int(node.get('year')),int(node.get('session'))) != (year,index):
                raise ValueError('Session mismatch')
        if event == 'end' and node.tag == 'bill':
            item = parse_bill(node, year, index)
            if item['BillNumber'] in bills:
                raise ValueError('Duplicate bill identity')
            bills[item['BillNumber']] = item
            node.clear()
    if not bills or (count not in (None, -1) and len(bills) != count):
        raise ValueError(f'Expected {count} bills, got {len(bills)}')
    return export, bills
