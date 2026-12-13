import unittest
from pipeline.impact import inspect_bill, paragraphs, safe, score_agencies


def measure(text=None, **extra):
    b=dict(BillNumber='HB1',id='20250HB0001',title='Public School Code',subject='',actions=[],pn=3)
    if text:
        b['document']=dict(format='ODT',text=text,pn=3)
    return b | extra


class ImpactTests(unittest.TestCase):
    def test_metadata_no_requirements(self):
        i=inspect_bill(measure(subject='PIMS reporting required annually'))
        self.assertEqual(i['coverage'],'Metadata only')
        self.assertEqual(i['scores']['PDE']['score'],35)
        self.assertEqual(i['findings'],[])
        self.assertEqual(i['tags'],[])

    def test_omit_strikeouts_and_retain_location(self):
        i=inspect_bill(measure('Section 1. ~~Report through PIMS\nmonthly.~~\n<ins>The school district shall submit data annually.</ins>'))
        self.assertNotIn('PIMS mentioned',i['tags'])
        self.assertIn('Reporting changes',i['tags'])
        self.assertEqual(i['findings'][0]['line'],3)

    def test_multiline_deletion(self):
        i=inspect_bill(measure('Section 1327.2. [Cyber charter schools shall report\nmonthly through PIMS.]'))
        self.assertIn('PIMS deletion',i['tags'])
        self.assertNotIn('PIMS change',i['tags'])
        self.assertNotIn('Reporting changes',i['tags'])
        self.assertEqual(i['findings'][-1]['change'],'Deletion')

    def test_renumbering(self):
        i=inspect_bill(measure('Section 1327.2. <ins>(1)</ins> A school district shall report through PIMS.'))
        self.assertNotIn('PIMS change',i['tags'])
        self.assertIn('PIMS mentioned',i['tags'])

    def test_channel_and_deadline(self):
        i=inspect_bill(measure('Section 12. <ins>To report a wait list to the Department of Education through the Career and Technical Education Information System by July 1.</ins>'))
        f=i['findings'][0]
        self.assertEqual(f['channel'],'CTE information system')
        self.assertIn('Timing',f['flags'])
        self.assertNotIn('PIMS mentioned',i['tags'])
        self.assertEqual(i['scores']['PDE']['score'],95)

    def test_exclude_partial_and_unreliable_text(self):
        for text in ('Section 1. [report to PIMS','<ins>submit to PIMS','~~submit to PIMS'):
            self.assertEqual(inspect_bill(measure(text))['coverage'],'Check markup')
        for document in (dict(pn=4,format='ODT'),dict(pn=3,format='PDF')):
            self.assertFalse(inspect_bill(measure(document=document))['findings'])

    def test_other_agency(self):
        b=measure(title='Department of Health',subject='School safety')
        self.assertEqual(score_agencies(b,[])['DOH']['score'],60)
        self.assertEqual(score_agencies(b,[])['PDE']['score'],20)

    def test_pinned_briefs(self):
        for pn in (1829,1830):
            b=measure('Section 1. <ins>Schools shall report through PIMS.</ins>',BillNumber='SB1387',id='20250SB1387',pn=pn)
            b['document']['pn']=pn
            self.assertEqual(inspect_bill(b)['cards'],[])

    def test_spreadsheet_safety(self):
        self.assertTrue(safe('  =1+1').startswith("'"))
        self.assertEqual(safe('SB315'),'SB315')
