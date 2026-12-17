"""Isolate recycled evidence from recycled reasons on a frozen offline package."""
from copy import deepcopy
import unittest

from investmentideas import complete_edition, report_eval
from tests.public_runner import rubric_fixture, test_research_eval


class RubricEvidence(unittest.TestCase):
    def setUp(self):
        package=test_research_eval.PackageTests()
        self.addCleanup(package.doCleanups)
        package.setUp()
        self.folder=package.folder
        self.memo=package.memo
        self.sheet=dict(snapshot=report_eval.snapshot(self.folder,'operating','memo.md'),
                        author='Author',reviewer='First',grades=rubric_fixture.grades(self.memo))
        self.second=dict(self.sheet,reviewer='Second',grades=rubric_fixture.grades(self.memo,'Second reading. '))

    def rejected(self, sheet):
        result=report_eval.evaluate(self.folder,'operating',grade_sheet=sheet)
        self.assertEqual('hold',result['decision'])
        self.assertEqual('partial',result['judgment']['status'])
        self.assertIn('TH02',result['judgment']['missing'])
        self.assertIn('TH02',{i['id'] for i in result['issues'] if i['area']=='judge'})
        with self.assertRaisesRegex(ValueError,'distinct evidence'):
            complete_edition.panel(self.folder,[sheet,self.second])

    def test_distinct_anchors_cannot_rescue_numbered_or_copied_notes(self):
        for field in ('question','pass','trap','anchor',None):
            with self.subTest(field=field):
                sheet=deepcopy(self.sheet)
                for i,(entry,row) in enumerate(zip(sheet['grades'],report_eval.criteria())):
                    entry['note']=f'Fine as written {i:02d} '
                    if field:
                        copied=entry['anchor'] if field=='anchor' else row[field]
                        entry['note']+='for '+copied.upper().rstrip('?.')
                self.rejected(sheet)

    def test_distinct_reasons_cannot_rescue_sliding_or_short_quotes(self):
        for size,step in ((39,100),(70,2)):
            with self.subTest(size=size):
                sheet=deepcopy(self.sheet)
                for i,entry in enumerate(sheet['grades']):
                    entry['anchor']=self.memo[i*step:i*step+size]
                self.rejected(sheet)

    def test_panel_rejects_complete_sheet_with_waived_domain(self):
        # Recorded grades alone do not establish a valid review.
        for entry in self.sheet['grades']:
            if entry['id'].startswith('TH'):
                entry['grade']='na'
        result=report_eval.evaluate(self.folder,'operating',grade_sheet=self.sheet)
        self.assertEqual('recorded',result['judgment']['status'])
        self.assertIn('Decision and investment thesis',{i['id'] for i in result['issues'] if i['area']=='judge'})
        with self.assertRaisesRegex(ValueError,'distinct evidence'):
            complete_edition.panel(self.folder,[self.sheet,self.second])
