"""Analyst prompts pinned to this print and extracted content, never inferred from a memo."""
from .state import digest

# Each tuple gives a subject, actor, timing, interpretation, follow-up and evidence lines.
REVIEWS = {
    'SB1387': (1829,'6809fed8391e',[
        ('District absence reporting','School districts','Annually',
         'Section 1333(e) would add annual reporting of all unexcused absences to PDE through PIMS.',
         'Compare district coverage and absence definitions with existing attendance submissions. Check for duplicate counts across school transfers.',[66]),
        ('Cyber charter reporting removed','Cyber charter schools and PDE','Annual and monthly language bracketed',
         'The print would remove the annual benchmark submission and publication provision and the monthly provision for students found truant or habitually truant. Annual charter absence reporting remains in the text.',
         'Compare the annual and monthly Student Fact benchmark collections with the proposed deletions. Keep production requirements unchanged pending legal and program review.',[32,33,34])]),
    'SB315': (1310,'d36fec2a1184',[
        ('Cyber charter benchmarks','Cyber charter schools and PDE','Annually and monthly for a defined group',
         'The print calls for annual submission of benchmark completion through PIMS and publication by PDE. The monthly provision covers students found truant or habitually truant.',
         'Compare annual and monthly Student Fact benchmark reporting. Validate eligibility dates and avoid double counting monthly submissions in annual totals.',[454,455,456]),
        ('Reading curriculum inventory','School entities','March 31, 2026',
         'Section 1503-N(c)(1) covers curricula used during 2025–26. This clause does not identify a submission system.',
         'Check historical collection coverage and distinguish curricula in use from curricula formally adopted.',[735]),
        ('Recurring literacy report','School entities','July 31, 2027 and each year thereafter',
         'The recurring report covers the adopted curriculum, the count of trained educators and the type of training. The cited lines do not specify PIMS.',
         'Check collection ownership, reporting year and how to count educators who complete more than one training type.',[736,737,738])]),
    'SB984': (1126,'a3ccc76d3858',[
        ('Charter attendance population','Cyber charter schools','Annual and conditional monthly reporting',
         'The print revises which charter schools are named. It describes annual PIMS reporting and a monthly submission for students found truant or habitually truant.',
         'Compare the affected population with Act 47 and SB 1387. Review each print separately before changing eligibility rules.',[31,32,33])]),
    'HB338': (293,'0117f8a8195e',[
        ('Weekly attendance form','Cyber charter schools','Weekly, beginning in 2024–25 as printed',
         'The new weekly form would go to the district of residence. The annual PIMS reference is in a separate paragraph.',
         'Check the historical start year and recipient. A weekly PIMS submission cannot be inferred from this provision.',[24,25])]),
    'HB2737': (3823,'df7b3a1b3f17',[
        ('CTE waitlist counts','Area career and technical boards','By July 1 each year',
         'The proposal would send program-level waitlist counts to PDE through the Career and Technical Education Information System or its successor. It also adds a waitlist breakdown to the secretary’s annual report.',
         'Confirm the program code, count date and treatment of applicants on multiple lists. Check the named system before considering a PIMS change.',[23,25,29])]),
    'HB2197': (2888,'ccd0f0de0947',[
        ('Charter enrollment changes','Charter, regional charter and cyber charter boards','Each fiscal year',
         'The proposal would require counts of students returning to their district of residence or otherwise removed. The reporting system is unspecified here.',
         'Review school enrollment exit reasons, overlapping outcomes and the fiscal-year cutoff before deriving counts.',[24])]),
    'HB1883': (2344,'0a1a3a300176',[
        ('Chronic absence reporting','Schools and PDE','Daily collection and annual report',
         'The proposal links student attendance to a public dashboard and annual report. Daily collection alone does not establish a daily PIMS upload.',
         'Compare absence reasons and disaggregation with Student Calendar Fact. Check dashboard refresh requirements, suppression and privacy protections.',[23,24,29,30])]),
    'HB1448': (1693,'3c80caa28b1f',[
        ('Funding transparency and privacy','PDE','Ongoing compliance',
         'The proposed funding system includes restricted dashboards, de-identification, small-cell suppression and audit trails.',
         'Review source-system joins, public versus restricted measures and suppression tests. No suppression threshold is inferred.',[23,35,37,38,39,41])]),
    'HB1505': (3764,'86d4767a6f9a',[
        ('School safety grants','School safety grant programs','Fiscal year 2026–27',
         'Section 1306-B references $100 million plus a share of eligible prior-year balances for safety and mental health grants, and $20.7 million for targeted safety grants.',
         'Check the matching fiscal notes and carryover rules before estimating additional funding. Grant amounts alone do not imply new PIMS fields.',[276,277,278])]),
    'SB1014': (1697,'1c6a3e0fd382',[
        ('Mobile device policy','School entity governing bodies','Start of the 2027–28 school year',
         'The cited section addresses adoption of a mobile device policy and alignment of existing policies.',
         'Confirm policy oversight separately from collection design. These paragraphs do not establish a PIMS submission.',[75,98])]),
}


def review_cards(bill,parts):
    key=bill['BillNumber']
    if key not in REVIEWS or not str(bill.get('id','')).startswith('20250'):
        return []
    pn,signature,cards=REVIEWS[key]
    if bill['pn']!=pn or not digest(bill['document']['text']).startswith(signature):
        return []
    result=[]
    for title,actor,timing,reading,question,lines in cards:
        cites=[p for p in parts if p['line'] in lines]
        if set(lines)=={p['line'] for p in cites}:
            result.append(dict(title=title,actor=actor,timing=timing,reading=reading,question=question,evidence=cites))
    return result
