"""Exercise the memo renderer without an issuer-specific calendar or strategy rule."""
import copy
import unittest

from investmentideas import decision_memo, pipeline, strategy_effects
from tools import deliver_memos


class HeldOutRenderTests(unittest.TestCase):
    def setUp(self):
        self.plan = deliver_memos.load('KO', 'assumptions')
        self.sources = deliver_memos.load('KO', 'sources')
        self.plan['monitoring'][0].update(
            name='strategy_persistence', review_by='2029-02-28',
            observation='Compare the years ending October 2027 and October 2028.',
            threshold='In both years operating charges exceed 3% of sales.')
        self.result = pipeline._evaluate(self.plan)
        strategy_effects.attach(dict(sources=self.sources, strategy_selection={'methods': ['persistence']}),
                                self.result)

    def render(self):
        return decision_memo.render('ABC', self.plan, self.result, self.sources, '')

    def test_measured_test_once_with_its_own_dates(self):
        self.result['monitoring'] = self.result['monitoring'][:1]
        before = copy.deepcopy(self.result)
        text = self.render()
        self.assertIn('October 2027 and October 2028. In both years', text)
        self.assertEqual(text.count('operating charges exceed 3%'), 1)
        self.assertNotIn('No dated operating test', text)
        self.assertNotIn('What would change the conclusion', text)
        self.assertIn('analyst judgments', text)
        self.assertEqual(before, self.result)

    def test_other_and_unresolved_tests_survive(self):
        text = self.render()
        self.assertEqual(text.count('operating charges exceed 3%'), 1)
        self.assertIn('organic revenue growth below 3%', text)
        self.result['strategy_effects'] = [dict(method='persistence', status='unresolved', reason='Check dates.')]
        text = self.render()
        self.assertIn('No quantified conclusion', text)
        self.assertIn('operating charges exceed 3%', text)
        self.assertIn('organic revenue growth below 3%', text)

    def test_rolling_years_are_not_assumed_to_be_fiscal(self):
        self.plan['input_dates']['revenue'] = dict(start_date='2024-11-01', end_date='2025-10-31')
        self.plan['valuation_timing']['anchor_date'] = '2025-10-31'
        self.plan['forecast_periods'] = [
            dict(start_date=f'{y-1}-11-01', end_date=f'{y}-10-31') for y in range(2026, 2029)]
        text = self.render()
        self.assertIn('2028-10-31 base', text)
        self.assertIn('year ending on the date shown', text)
        self.assertNotIn('fiscal calendar', text)
