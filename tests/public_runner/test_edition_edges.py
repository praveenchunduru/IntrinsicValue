"""Offline attempts to clear a hold by changing evidence, attribution or review records."""
import hashlib
import json
import unittest
from copy import deepcopy

from investmentideas import complete_edition as ce, initiation, pipeline, report_eval
from tests.public_runner import rubric_fixture, test_complete_edition, test_research_eval


class EditionEdges(unittest.TestCase):
    def setUp(self):
        self.package = test_research_eval.PackageTests()
        self.addCleanup(self.package.doCleanups)
        self.package.setUp()
        self.folder = self.package.folder
        self.package.memo = rubric_fixture.illustrate(self.package.memo)
        (self.folder/'memo.md').write_text(self.package.memo, encoding='utf-8')

    def sheet(self, reviewer='Lee', reason='Checked the source for '):
        grades = rubric_fixture.grades(self.package.memo, reason)
        return dict(snapshot=report_eval.snapshot(self.folder, 'operating', 'memo.md'),
                    author='Ann Bell', reviewer=reviewer, grades=grades)

    def review(self, reviewer='Lee'):
        return report_eval.evaluate(self.folder, 'operating', grade_sheet=self.sheet(reviewer))

    def test_reviewer_aliases_do_not_create_independence(self):
        self.assertEqual(self.review()['decision'], 'eligible for editorial review')
        for alias in (' Ann   Bell ', 'Ann Bell\u200b'):
            with self.subTest(alias=alias):
                self.assertIn('independence', {issue['id'] for issue in self.review(alias)['issues']})
        with self.assertRaises(ValueError):
            ce.panel(self.folder, [self.sheet(), self.sheet('Lee\u200b', 'Recomputed the input for ')])

    def test_invisible_characters_do_not_supply_a_reason_or_distinguish_copies(self):
        first, second = self.sheet(), self.sheet('Kim')
        second['grades'][0]['note'] += '\u200b'
        with self.subTest('copied review'), self.assertRaises(ValueError):
            ce.panel(self.folder, [first, second])
        first['grades'][0]['note'] = '\u200b'*12
        result = report_eval.evaluate(self.folder, 'operating', grade_sheet=first)
        self.assertEqual(result['decision'], 'hold')

    def test_interrupted_update_cannot_reuse_previous_approval(self):
        clear = dict(complete=True, quality_status='reviewed_draft', review_history=[dict(verdict='pass')])
        self.package.save('state', clear)
        saved = self.sheet()
        self.assertEqual(self.review()['decision'], 'eligible for editorial review')
        for change in [dict(review_invalidated=True), dict(artifact_blocked_observed_hashes=['private']),
                       dict(pending_revision={'notes':'private'}), dict(external_notes_digest='private'),
                       dict(external_notes_reviewed_digest='private')]:
            with self.subTest(change=change):
                self.package.save('state', dict(clear, **change))
                self.assertNotEqual(self.sheet()['snapshot'], saved['snapshot'])
                self.assertNotIn('private', json.dumps(report_eval._run_review(self.folder)))
                self.assertIn('prior findings', {i['id'] for i in self.review()['issues']})

    def test_unfinished_checks_and_incomplete_reviews_cannot_clear_holds(self):
        previous = dict(verdict='revise', findings=[dict(severity='major')])
        for name, record in (
                ('report-checks', dict(status='review', checks=[])),
                ('state', dict(report=dict(status='model_checks_fail'))),
                ('state', dict(quality_status='reviewed_draft', complete=True, review_history=[previous, {}])),
                ('review-status', dict(report_status='computed_text_open')),
                ('review-status', dict(report_final='false')),
                ('review-status', dict(memo=dict(verdict='pass', findings=[dict(severity='MAJOR')]))),
                ('review-status', dict(memo=dict(verdict='REVISE')))):
            with self.subTest(record=record):
                self.package.save(name, record)
                result = self.review()
                (self.folder / (name+'.json')).unlink()
                self.assertIn('prior findings', {issue['id'] for issue in result['issues']})
        self.assertEqual(self.review()['decision'], 'eligible for editorial review')

    def test_source_numbers_are_not_counterfactual_thresholds(self):
        for threshold in ('See the filing [S4]', 'Review https://example.org/2028/12'):
            with self.subTest(threshold=threshold):
                plan = deepcopy(self.package.plan)
                plan['monitoring'][0]['threshold'] = threshold
                self.package.save('assumptions', plan)
                self.package.save('valuation', pipeline._evaluate(plan))
                self.assertIn('strategy', {issue['area'] for issue in self.review()['issues']})

    def test_unsigned_studies_cannot_bypass_the_default_audit(self):
        body, _ = ce.attach(self.package.memo, [test_complete_edition.CompleteEdition.study])
        (self.folder / 'memo.md').write_text(body, encoding='utf-8')
        self.assertIn('supporting studies', {issue['id'] for issue in self.review()['issues']})


class StudyEdges(unittest.TestCase):
    def test_printed_content_controls_citations_length_and_duplicates(self):
        row = test_complete_edition.CompleteEdition.study
        alias = dict(row, id='other', title='Different title', text=row['text'].replace('[ref]', '[alias]'))
        for studies in ([row, alias],
                        [dict(row, text='[S2]\n\n[unused]: https://example.org/'+'x'*80)],
                        [dict(row, text='https://example.org/'+'x'*80)],
                        [dict(row, text='\u200b'*70+'[S2]')],
                        [dict(row, text='The new routes required additional staff and incurred higher costs. https://.')]):
            with self.subTest(studies=studies), self.assertRaises(ValueError):
                ce.attach('Memo', studies)

    def test_rehashing_an_uncited_study_does_not_validate_it(self):
        block = '### Delivery costs\n\nThe new routes required additional staff and incurred higher costs.'
        section = ce.HEADER+'\n\n'+block+'\n'
        receipt = dict(id='routes', title='Delivery costs', characters=len(block),
                       sha256=hashlib.sha256(block.encode()).hexdigest())
        manifest = dict(studies=[receipt], sha256=hashlib.sha256(section.encode()).hexdigest())
        self.assertFalse(ce.verify('Memo\n\n'+section, manifest))


class RevisionEdges(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_complete_edition.CompleteEdition.setUpClass()

    def setUp(self):
        self.fixture = test_complete_edition.CompleteEdition()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()

    def test_prepared_state_cannot_override_parent_hold(self):
        f = self.fixture
        data = f.prepare()
        data['state']['quality_status'] = 'reviewed_draft'
        with self.assertRaisesRegex(ValueError, 'frozen parent'):
            initiation.build(f.folder, data, f.draft())
        self.assertFalse(list(f.folder.glob('initiation-*')))

    def test_later_test_requires_its_attribution_and_shared_evidence(self):
        f = self.fixture
        folder, original = initiation.build(f.folder, f.prepare(), f.draft(), revision=f.revision)
        self.assertNotIn('later test', {issue['id'] for issue in original['issues']})
        record = report_eval.load(folder, 'standard.json', {})
        choice = record['strategy_revision']['choice']
        # S4 is a real primary filing, but the only observation cites S2.
        for change in ('unrelated source', 'deleted receipt'):
            with self.subTest(change=change):
                if change == 'unrelated source':
                    choice['sources'] = ['S4']
                else:
                    choice['sources'] = ['S2']
                    del record['strategy_revision']
                for name, data in (('selection', choice), ('standard', record)):
                    (folder / (name+'.json')).write_text(json.dumps(data), encoding='utf-8')
                result = report_eval.evaluate(folder, 'operating', require_ready=True)
                self.assertIn('later test', {issue['id'] for issue in result['issues']})
