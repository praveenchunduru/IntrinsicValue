"""Offline tests of adverse inputs versus offsets in a combined stress."""
from copy import deepcopy
import unittest

from investmentideas import risk_review, valuation
from tests.public_runner.test_operating import plan as components
from tests.public_runner.test_risk_review import risk
from tests.public_runner.test_valuation import plan


class JointOffsetTests(unittest.TestCase):
    def setUp(self):
        self.plan = plan()
        self.plan.update(valuation_date='2026-10-05', market_price=17,
                         input_dates={'market_price': {'observed_at': '2026-10-05'}},
                         counterfactuals={'qualification': {'ebit_margins': [.20, .1975, .20, .20, .20]}})
        self.sources = [dict(id=sid, source_tier='issuer_primary', published_on='2026-10-05') for sid in ('S4', 'S5')]

    def review(self, expected, name='cancellations'):
        record = risk()
        record['cases'][0]['case'] = 'qualification'
        record['cases'][1]['case'] = record['joint']['case'] = name
        model = valuation.evaluate(self.plan)
        original = deepcopy((self.plan, model))
        result = risk_review.review(self.plan, model, self.sources, record)
        self.assertEqual((self.plan, model), original)
        self.assertEqual(len(result['cases']), 2, result['issues'])
        if expected:
            self.assertEqual(result['issues'], [])
            self.assertIn('Combined stress in ' + name, result['markdown'])
        else:
            self.assertEqual(len(result['issues']), 1, result['issues'])
            self.assertIn('combined stress', result['issues'][0])
            self.assertNotIn('Combined stress in ', result['markdown'])
        return result

    def test_cancellations_release_capital_but_expansion_absorbs_it(self):
        # The accelerator example. On a $10m contraction, 1.6x turnover
        # releases $6.25m instead of $5m. It cushions the lost sales.
        case = {'growth_rates': [-.01, .05, .05, .05, .05],
                'sales_to_capital': [1.6, 2, 2, 2, 2]}
        self.plan['counterfactuals']['cancellations'] = case
        self.review(False)
        # Absorb extra capital in year two, testing the full discounted path.
        case['sales_to_capital'][1] = 1.99
        self.review(False)
        case['sales_to_capital'][1] = 1.6
        self.review(True)
        case['sales_to_capital'] = [2.5, 2, 2, 2, 2]
        self.review(True)  # Only $4m can be released on contraction.

    def test_cheaper_funding_lower_tax_or_higher_margin_do_not_compound_sales_loss(self):
        for change in (dict(wacc=.099), dict(tax_rate=.24), dict(ebit_margins=[.201]*5),
                       dict(terminal_growth=.022), dict(terminal_roic=.16)):
            with self.subTest(change=change):
                self.plan['counterfactuals']['cancellations'] = dict(change, growth_rates=[0]*5)
                self.review(False)
        self.plan['counterfactuals']['cancellations'] = dict(growth_rates=[0]*5, wacc=.101, tax_rate=.24)
        out = self.review(True)
        self.assertIn('discount rate and sales growth each reduce value', out['markdown'])
        self.assertIn('Changes in tax offset part of the loss', out['markdown'])

    def test_two_non_operating_changes_or_a_neutral_input_are_insufficient(self):
        self.plan['counterfactuals']['cancellations'] = dict(tax_rate=.30, wacc=.11)
        self.review(False)
        # Growth adds no value when the return on new capital equals its cost.
        self.plan['scenarios']['base']['terminal_roic_basis'] = 'terminal_rate'
        self.plan['counterfactuals']['cancellations'] = dict(growth_rates=[0]*5, terminal_growth=.01)
        self.review(False)

    def test_component_cost_savings_do_not_count_as_margin_pressure(self):
        self.plan.update(components())
        self.plan['counterfactuals']['qualification'] = {'tax_rate': .21}
        paths = self.plan['operating_model']['scenarios']
        paths['bear'] = deepcopy(paths['base'])
        paths['bear']['components']['products']['growth_rates'] = [0, 0]
        line = 'selling_general_administrative'
        paths['bear']['expenses'][line] = [49, 54]
        self.review(False, 'bear')
        paths['bear']['components']['products']['gross_margins'] = [.39, .39]
        out = self.review(True, 'bear')
        self.assertIn('Changes in operating expenses offset part of the loss', out['markdown'])
        # A higher expense ratio can be costly even when dollars decline.
        changes = dict(components={'products': {'growth_rates': [0, 0]}},
                       expense_shares={line: [.045, .048]})
        self.plan['counterfactuals']['cancellations'] = dict(operating_overrides=changes)
        self.review(True)
        changes['expense_shares'][line] = .043
        self.review(False)
