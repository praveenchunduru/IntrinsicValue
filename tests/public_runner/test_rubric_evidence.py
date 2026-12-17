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
        self.memo=rubric_fixture.illustrate(package.memo)
        (self.folder/'memo.md').write_text(self.memo,encoding='utf-8')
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

    def test_section_and_subject_must_match_even_for_a_real_quote(self):
        for change in ('heading','subject','reason','missing'):
            with self.subTest(change=change):
                sheet=deepcopy(self.sheet)
                row=sheet['grades'][1]
                if change=='heading':
                    row['section']='Opening'
                elif change=='subject':
                    other=sheet['grades'][2]
                    for field in ('anchor','note','section'):
                        row[field],other[field]=other[field],row[field]
                elif change=='reason':
                    row['note']='Tropical birds nest above the railway tracks.'
                else:
                    del row['section']
                self.rejected(sheet)

    def test_unique_unrelated_notes_and_disjoint_memo_slices_do_not_earn_passes(self):
        sheet=deepcopy(self.sheet)
        for index,row in enumerate(sheet['grades']):
            row['note']=f'Bright paper lanterns drift over orchard{chr(97+index//10)}{chr(97+index%10)}.'
        self.rejected(sheet)
        for row in sheet['grades']:
            row['anchor']=row['anchor'][:40]
        self.rejected(sheet)

    def test_opening_is_not_interchangeable_with_later_evidence(self):
        opening=next(row for row in self.sheet['grades'] if row['id']=='EV05')
        body=self.memo.replace(opening['anchor'],'')+'\n## Later discussion\n'+opening['anchor']
        opening['section']='Later discussion'
        result=report_eval.score(report_eval.criteria(),body,self.sheet,self.sheet['snapshot'],lambda *args:None)
        self.assertEqual(['EV05'],result['missing'])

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
