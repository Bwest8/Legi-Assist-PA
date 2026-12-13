import importlib.util
import io
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from types import SimpleNamespace
from pipeline.convert import odt_text, NS, pdf_text
from pipeline.download import download_session_data, stamp, official, fetch_note
from pipeline.qa import evidence
from pipeline.state import PipelineState
from run_pipeline import document, process_bill


def archive(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        for key, value in files.items():
            z.writestr(key,value)
    return buffer.getvalue()


XML = b'''<historyExport totalDocuments="1"><session year="2025" session="0">
<bill id="20250HB0001" lastUpdate="November 19, 2026 2:05:02 PM EST">
<body>H</body><type>B</type><subType>A</subType><number>0001</number>
<shortTitle>School &amp;#8211; aid</shortTitle>
<cosponsorshipMemo memoUrl="/memo">Purpose</cosponsorshipMemo>
<sponsors><sponsor sequenceNumber="02">B</sponsor><sponsor sequenceNumber="01" distictNumber="4">A</sponsor></sponsors>
<printersNumberHistory><number sequence="01">1000</number><number sequence="02">999</number></printersNumberHistory>
<actionHistory><action><verb>Act No.</verb><fullAction>Act No. 9A of 2026</fullAction>
<printersNumber>1000</printersNumber></action></actionHistory>
<supportingDocuments>
<pnSupportingDocuments relatedPN="998"><document documentUrl="/one">House Fiscal Note</document></pnSupportingDocuments>
<pnSupportingDocuments relatedPN="999"><document documentUrl="/two">Senate Fiscal Note</document></pnSupportingDocuments>
<pnSupportingDocuments relatedPN="1000"><document documentUrl="/three">Actuarial Note</document></pnSupportingDocuments>
</supportingDocuments></bill></session></historyExport>'''


def bill(xml=XML):
    return download_session_data('2025_0',xml)[1]['HB1']


class PipelineTests(unittest.TestCase):
    def test_metadata(self):
        b=bill()
        self.assertEqual(b,bill(archive({'index.xml': XML})))
        self.assertEqual((b['pn'],b['title'],b['act'],b['prime']),(1000,'School – aid','Act 9A of 2026','A'))
        self.assertEqual(b['sponsors'][1]['district'],'4')
        self.assertTrue(b['url'].endswith('/2025/hb1'))
        self.assertEqual([d['pn'] for d in b['notes']],[999,1000])

    def test_reversion(self):
        b=bill(XML.replace(b'>1000<',b'>0323<'))
        self.assertTrue(b['reverted'])
        self.assertEqual((b['pn'],b['highest']),(323,999))

    def test_special(self):
        xml=XML.replace(b'session="0"',b'session="1"')
        self.assertTrue(download_session_data('2025_1',xml)[1]['HB1']['url'].endswith('2025/1/hb1'))
        with self.assertRaises(ValueError):
            bill(xml)

    def test_dates(self):
        self.assertGreater(stamp('November 19, 2026 2:05:02 PM EST'),stamp('September 8, 2026 2:05:02 PM EDT'))
        self.assertTrue(stamp('September 8, 2026 2:05:02 PM EDT').endswith('18:05:02+00:00'))

    def test_integrity(self):
        with self.assertRaises(ValueError):
            bill(XML.replace(b'totalDocuments="1"', b'totalDocuments="2"'))
        with self.assertRaises(ValueError):
            official('https://www.palegis.us.example.com/')

    def test_odt(self):
        ns=' '.join(f'xmlns:{x}="{v}"' for x,v in NS.items())
        styles=f'''<o:styles {ns}><s:style s:family="paragraph" s:name="base">
        <s:text-properties s:text-underline-style="solid"/></s:style></o:styles>'''
        content=f'''<o:document {ns}><s:style s:family="paragraph" s:name="child" s:parent-style-name="base">
        <s:text-properties f:text-transform="uppercase"/></s:style>
        <s:style s:family="text" s:name="strike"><s:text-properties s:text-line-through-style="solid"/></s:style>
        <o:body><o:text><t:p t:style-name="child">a<t:s t:c="2"/>b<t:span t:style-name="strike">gone</t:span>c<t:soft-page-break/>d</t:p><t:p>[old]<d:frame>arrow</d:frame><t:tab/>end<t:line-break/>line</t:p><a:table><a:table-row><a:table-cell><t:p>1</t:p></a:table-cell><a:table-cell><t:p>2</t:p></a:table-cell></a:table-row></a:table></o:text></o:body></o:document>'''
        text=odt_text(archive({'styles.xml':styles,'content.xml':content}))
        self.assertEqual(text,'<ins>A  B</ins>~~GONE~~<ins>CD</ins>\n[old] end\nline\n1 | 2')

    def test_fallback(self):
        with patch('run_pipeline.pdf_text', return_value='fallback'):
            for data in [b'legacy',archive({'wrong.xml':'x'})]:
                self.assertEqual(document(bill(),lambda url:data)['format'],'PDF')

    @unittest.skipUnless(importlib.util.find_spec('pymupdf'),'Optional PDF module')
    def test_pdf(self):
        import pymupdf
        with pymupdf.open() as d:
            p=d.new_page()
            p.insert_text((100,80),'struck')
            p.insert_text((100,120),'under')
            for x,y,r,b,word,*_ in p.get_text('words'):
                line=y+(.5 if word=='struck' else .83)*(b-y)
                p.draw_line((x,line),(r,line))
            data=d.tobytes()
        self.assertIn('~~struck~~',pdf_text(data))
        self.assertNotIn('~~under~~',pdf_text(data))
        self.assertNotIn('~~',pdf_text(data,note=True))

    def test_ifo_actuarial_viewer(self):
        host = 'https://www.ifo.state.pa.us/'
        path = 'Resources/Documents/Actuarial/ANOTE_HB408_PN984.pdf'
        viewer = f'getfile.cfm?file={path}&view=true'
        page = f'<iframe id="pdfView" src="{viewer}"></iframe>'.encode()
        with patch('pipeline.download.fetch', side_effect=[page, b'%PDF-1.7']) as get:
            self.assertEqual(fetch_note(host + path), b'%PDF-1.7')
            self.assertEqual(get.call_args.args, (host + viewer,))
        for data in (b'%PDF-1.7', page.replace(b'408', b'411'),
                     page.replace(b'getfile', b'https://example.org/getfile')):
            with patch('pipeline.download.fetch', return_value=data) as get:
                self.assertEqual(fetch_note(host + path), data)
                get.assert_called_once_with(host + path)

    def test_grounding(self):
        b=bill()
        doc=dict(format='ODT',pn=1000,text='~~old\nlaw~~new',notes=b['notes'])
        self.assertEqual(evidence(b,doc),dict(text='new',fiscal_notes=[],pn=1000,bill='HB1'))
        with self.assertRaises(ValueError):
            evidence(b,dict(doc,format='PDF'))

    def test_reject_unreliable_ai_evidence(self):
        for pn, text in [(999, 'old'), (None, 'unknown'), (1000, '~~old'),
                         (1000, '[old'), (1000, '~~all struck~~')]:
            with self.subTest(pn=pn, text=text), self.assertRaises(ValueError):
                evidence(bill(), dict(format='ODT', pn=pn, text=text))

    def test_cache(self):
        with TemporaryDirectory() as tmp, patch('run_pipeline.document',return_value={'text':'x','format':'ODT'}) as get:
            state=PipelineState(Path(tmp))
            args=SimpleNamespace(refresh=False,notes=False)
            for b in [bill(),bill(),dict(bill(),last_updated='changed')]:
                process_bill(b,state,{'HB1'},args,None)
            self.assertEqual(get.call_count,2)
