"""Reproducible agency screening and print-level evidence. No provider calls."""
import csv
from io import StringIO
import re
from .state import atomic
from .reviews import review_cards

# Code, name, portfolio terms. A topic is weaker evidence than a named department.
AGENCIES = {
    'PDE': ('Education',r'public school code|schools?|student[s]?|education|teachers?|universit(?:ies|y)|PIMS|pre-?k|literacy|truancy'),
    'DHS': ('Human Services',r'human services|child care|medicaid|public welfare|child protective services|foster care'),
    'DOH': ('Health',r'public health|health care|hospital[s]?|health department|disease surveillance|medical debt'),
    'PENNDOT': ('Transportation',r'PennDOT|vehicle code|motor vehicles?|highways?|transportation|traffic control'),
    'DOR': ('Revenue',r'tax reform code|taxation|income tax|taxpayer[s]?|sales tax|tax credits?'),
    'DEP': ('Environmental Protection',r'environmental protection|clean streams|air pollution|solid waste|water quality'),
    'L&I': ('Labor and Industry',r'labor and industry|workers. compensation|minimum wage|unemployment compensation|labor relations'),
    'PDA': ('Agriculture',r'agriculture|agricultural|farmland|dairy farms?|food safety|farmers?')
}


def rx(pattern):
    return re.compile(r'\b(?:'+pattern+r')\b',re.I)


PROFILES = {code:(rx(r'(?:department|secretary) of '+name.replace(' and ',r' (?:and|&) ')+
                     (r'|PennDOT' if code=='PENNDOT' else '')), rx(terms))
            for code,(name,terms) in AGENCIES.items()}
PIMS = rx('PIMS|Pennsylvania Information Management System')
SYSTEM = rx('Career and Technical Education Information System|CATS')
ACTION = rx(r'shall(?! not)|must(?! not)|is required to|has a duty to|to report|to submit')
REPORT = rx(r'report(?:s|ing)?|submit(?:s|ted)?|collect(?:s|ion)?|transmit|disaggregate[d]?|provide data|publish|post|dashboard|file a report')
TIME = rx(r'(?:no|not) later than|within (?:\w+|\d+) (?:calendar |school |business )?(?:days?|months?|years?)|'
          r'(?:by|before|after|beginning|on or before|prior to|starting|effective) (?:the )?(?:\w+ )?(?:January|February|March|April|May|June|July|August|September|October|November|December|\d{4})|'
          r'annual(?:ly)?|monthly|quarterly|weekly|daily|each (?:fiscal |school )?year|\d{4}[-–]\d{2,4} school year|take effect')
FUND = rx(r'appropriat(?:e[ds]|ions?)|grants?|reimbursements?|subsid(?:y|ies)|funding|allocat(?:e[ds]|ions?)|payments?')
ENTITIES = rx(r'area career and technical boards?|area career and technical schools?|school districts?|school entit(?:y|ies)|'
              r'(?:cyber |regional )?charter schools?|intermediate units?|local education(?:al)? agenc(?:y|ies)|nonpublic schools?|'
              r'private schools?|public schools?|institutions? of higher education|each school|school boards?|board of trustees')
SECTION = re.compile(r'^\s*(?:§\s*|section\s+)(\d+(?:\.\d+)*(?:-[A-Z0-9]+)?)\b',re.I)
DOMAIN = {
    'Cyber charter benchmarks': rx(r'weekly benchmarks?|asynchronous instruction|habitually truant'),
    'Attendance': rx(r'absences?|attendance|truan(?:cy|t)|absenteeism|tardiness'),
    'Enrollment': rx(r'enroll(?:ment|ed)?|district of residence|transfers?|withdrawals?|returned to the school district'),
    'Career and technical education': rx(r'career and technical|instructional program code|wait list'),
    'Literacy': rx(r'reading (?:instruction|deficiency|screening|curricul\w*)|literacy'),
    'Privacy': rx(r'personally identifiable information|student data|student privacy|data breach|suppression'),
    'Safety': rx(r'school safety|school violence|disciplinary incident')
}
MANUAL = 'https://www.pa.gov/agencies/education/data-and-reporting/pennsylvania-information-management-system-pims/manuals-and-calendar'


def clean(s):
    return ' '.join(s.split())


def paragraphs(text):
    """Emit separate readings for live and bracketed language, preserving line references."""
    depth = 0
    section = ''
    if text.count('~~') % 2 or text.count('<ins>') != text.count('</ins>'):
        raise ValueError('Unbalanced run markup')
    active = re.sub(r'~~(.*?)~~',lambda m:'\n'*m[0].count('\n'),text,flags=re.S)
    inserted = False
    for i,raw in enumerate(active.splitlines(),1):
        added, kept, removed = [], [], []
        for segment in re.split(r'(<ins>|</ins>|\[|\])',raw):
            if segment in ('<ins>','</ins>'):
                inserted = segment == '<ins>'
            elif segment == '[':
                depth += 1
                kept.append(' ')
            elif segment == ']':
                if not depth:
                    raise ValueError('Unbalanced brackets')
                depth -= 1
            elif depth:
                removed.append(segment)
            else:
                kept.append(segment)
                if inserted:
                    added.append(segment)
        live = clean(''.join(kept))
        deleted = clean(' '.join(removed))
        match = SECTION.search(live)
        if match:
            section = match[1]
        for value,change in [(live,'Added or revised' if re.search('[a-z]{2}',clean(' '.join(added)),re.I) else 'Context'),
                             (deleted,'Deletion')]:
            if value:
                yield dict(line=i,section=section,change=change,excerpt=value)
    if depth or inserted:
        raise ValueError('Unbalanced amendment markup')


def score_agencies(bill, lines):
    results = {}
    for code,(named,portfolio) in PROFILES.items():
        candidates = []
        for source,field,named_score,topic_score in [
            ('Title',bill['title'],60,35),('Memo subject',bill['subject'],30,20),
            ('Committee',' | '.join(dict.fromkeys(a['committee'] for a in bill['actions'] if a['committee'])),20,15)]:
            match = named.search(field) or portfolio.search(field)
            if match:
                candidates.append((named_score if named.fullmatch(match[0]) else topic_score,source,match[0],0))
        for p in lines:
            t = p['excerpt']
            match = named.search(t)
            if code=='PDE':
                system = PIMS.search(t)
                if system:
                    candidates.append((100 if p['change']!='Context' else 85,'PIMS reference',system[0],p['line']))
            if match:
                change = p['change']!='Context'
                pts = 95 if change and ACTION.search(t) else 85 if change else 75
                candidates.append((pts,'Named in text',match[0],p['line']))
            elif m:=portfolio.search(t):
                candidates.append((55 if p['change']!='Context' else 40,'Topic in text',m[0],p['line']))
        if candidates:
            points,src,term,line = max(candidates,key=lambda x:x[0])
            results[code]=dict(score=points,source=src,term=term,line=line)
    return results


def inspect_bill(bill):
    doc=bill.get('document')
    coverage='Metadata only'
    parts=[]
    if doc and doc['format']=='ODT' and doc['pn']==bill['pn']:
        try:
            parts=list(paragraphs(doc['text']))
            coverage='Native text'
        except ValueError:
            coverage='Check markup'
    elif doc:
        coverage='Manual review'
    scores=score_agencies(bill,parts)
    findings=[]
    tags=set()
    for p in parts:
        t=p['excerpt']
        pims=bool(PIMS.search(t))
        report=bool(REPORT.search(t) and ACTION.search(t))
        timing=bool(TIME.search(t))
        funding=bool(FUND.search(t) or re.search(r'\$\s*\d',t))
        entities=list(dict.fromkeys(clean(m[0]).lower() for m in ENTITIES.finditer(t)))
        domains=[d for d,r in DOMAIN.items() if r.search(t)]
        flags=[]
        if pims:
            flags.append('PIMS')
        if report:
            flags.append('Reporting')
        if timing:
            flags.append('Timing')
        if funding:
            flags.append('Funding')
        if entities:
            flags.append('School entities')
        if not flags or (not p.get('section') and not pims and not re.search(r'\$\s*\d',t)):
            continue
        if p['change']=='Deletion':
            tags.add('Deletions')
        if pims:
            tags.add('PIMS mentioned')
            if p['change']=='Deletion':
                tags.add('PIMS deletion')
            elif p['change']=='Added or revised':
                tags.add('PIMS change')
        if p['change']=='Added or revised' and report:
            tags.add('Reporting changes')
        if p['change']!='Deletion':
            tags.update(flags)
        channel='PIMS' if pims else 'CTE information system' if SYSTEM.search(t) else 'Not specified here'
        findings.append(dict(**p,flags=flags,entities=entities,domains=domains,channel=channel))
    cards=review_cards(bill,parts) if parts else []
    if cards:
        tags.add('PDE briefs')
    for item in scores.values():
        if item['line']:
            item['excerpt']=next(p['excerpt'] for p in parts if p['line']==item['line'] and item['term'] in p['excerpt'])
    return dict(coverage=coverage,scores=scores,tags=sorted(tags),findings=findings,cards=cards)


def safe(value):
    value=str(value if value is not None else '')
    return "'"+value if value.lstrip().startswith(('=','+','-','@')) else value


def export_review(directory,session,bills):
    stream=StringIO(newline='')
    writer=csv.writer(stream)
    writer.writerow(['Session','Bill','PN','Act','PDE score','Section','Extract line','Change','Signals',
                     'School entities mentioned','Data areas to check','System in passage','Evidence','Official PDF'])
    for bill in bills.values():
        impact=bill['impact']
        for f in impact['findings']:
            writer.writerow(map(safe,[session,bill['BillNumber'],bill['pn'],bill['act'],impact['scores'].get('PDE',{}).get('score',0),
                f['section'],f['line'],f['change'],' | '.join(f['flags']),' | '.join(f['entities']),
                ' | '.join(f['domains']),f['channel'],f['excerpt'],bill['pdf']]))
    atomic(directory/'impact.csv',stream.getvalue().encode('utf-8-sig'))
    briefs=StringIO(newline='')
    writer=csv.writer(briefs)
    writer.writerow(['Session','Bill','PN','Act','PDE score','Subject','Affected parties','Timing in print',
                     'Reading of print','Review suggestion','Sections','Extract lines','Official PDF','Official history'])
    for bill in sorted(bills.values(),key=lambda b:-b['impact']['scores'].get('PDE',{}).get('score',0)):
        impact=bill['impact']
        for card in impact['cards']:
            sections=' | '.join(dict.fromkeys(p['section'] for p in card['evidence']))
            lines=' | '.join(str(p['line']) for p in card['evidence'])
            writer.writerow(map(safe,[session,bill['BillNumber'],bill['pn'],bill['act'],impact['scores'].get('PDE',{}).get('score',0),
                card['title'],card['actor'],card['timing'],card['reading'],card['question'],sections,lines,bill['pdf'],bill['url']]))
    atomic(directory/'pde_review.csv',briefs.getvalue().encode('utf-8-sig'))
