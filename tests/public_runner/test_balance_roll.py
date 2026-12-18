"""Independent purchase-date balance tests. No saved DCF or owner input is edited."""
import copy
import unittest

from investmentideas import balance_roll, valuation
from tools.deliver_memos import example


class BalanceRoll(unittest.TestCase):
    def setUp(self):
        # Half a leap year. Annual net financing cost = (100 × 8% − 40 × 4%) × 75% = 4.8.
        self.plan = dict(currency='USD', valuation_date='2024-07-02',
                         valuation_timing=dict(convention='stub_v1', anchor_date='2024-01-01'),
                         actuals=dict(net_debt=60, other_equity_claims=0),
                         net_debt_bridge=dict(debt=100, selected_cash_and_nonoperating_investments=40,
                                              as_of='2024-01-01'),
                         discount_rate=dict(financial_debt=dict(value=100), finance_lease_debt=dict(value=0),
                                            pretax_cost_of_debt=dict(value=.08), risk_free_rate=dict(value=.04),
                                            marginal_tax_rate=dict(value=.25)))
        self.case = dict(equity_value=1000, per_share_value=10, diluted_shares=100, stub_years=.5,
                         cashflows=[dict(fcff=24.8, counted_fraction=.5)])

    def test_elapsed_surplus_belongs_to_previous_owners_and_retention_is_separate(self):
        before = copy.deepcopy((self.plan, self.case))
        r = balance_roll.estimate(self.plan, self.case)
        self.assertEqual((r['as_of'], r['anchor'], r['stub']), ('2024-01-01', '2024-01-01', .5))
        self.assertEqual((r['cash'], r['debt'], r['elapsed_cash'], r['distributed']), (40, 100, 10, 10))
        self.assertAlmostEqual(r['interest'], 4.8)
        self.assertAlmostEqual(r['retained_interest'], 4.5)
        self.assertAlmostEqual(r['per_share_value'], 10)
        self.assertAlmostEqual(r['retained_per_share_value'], 10.1)
        self.assertFalse(balance_roll.issues(self.plan, self.case))
        self.assertEqual(before, (self.plan, self.case))
        self.case['cashflows'][0]['fcff'] = 104.8
        self.assertIn('surplus', balance_roll.issues(self.plan, self.case)[0])

    def test_deficit_uses_cash_then_borrows_and_charges_interest_on_rolled_amounts(self):
        for flow, cash, debt, interest, value in [(-15.2, 30, 100, 5.1, 9.9), (-95.2, 0, 110, 6.6, 9.5)]:
            self.case['cashflows'][0]['fcff'] = flow
            r = balance_roll.estimate(self.plan, self.case)
            self.assertEqual((r['cash'], r['debt'], r['distributed']), (cash, debt, 0))
            self.assertAlmostEqual(r['interest'], interest)
            self.assertAlmostEqual(r['stressed_interest'], interest + (debt - 100) * .02 * .75)
            self.assertAlmostEqual(r['per_share_value'], value)
            self.assertEqual(r['retained_per_share_value'], r['per_share_value'])
        self.assertIn('exhausts', balance_roll.issues(self.plan, self.case)[0])
        self.assertIn('200 basis points', ' '.join(balance_roll.lines(self.plan, self.case)))

    def test_investment_yield_offsets_burn_without_liquidating_the_stake(self):
        case = dict(self.case, nonoperating_assets=100, cashflows=[dict(fcff=-95.2)])
        r = balance_roll.estimate(self.plan, case)
        self.assertEqual((r['investments'], r['investment_rate'], r['investment_income']), (100, .03, 3))
        self.assertEqual((r['elapsed_cash'], r['cash'], r['incremental_debt']), (-48.5, 0, 8.5))
        self.assertAlmostEqual(r['interest'], 108.5*.06)
        stress = balance_roll.estimate(self.plan, case, zero_yield=True)
        self.assertEqual((stress['investments'], stress['investment_income']), (100, 0))
        self.assertAlmostEqual(stress['incremental_debt'], 10)
        self.assertAlmostEqual(stress['interest'], 110*.06)
        for invalid in (-1, True, float('nan')):
            with self.assertRaises(ValueError):
                balance_roll.estimate(self.plan, dict(case, nonoperating_assets=invalid))

    def test_finance_lease_in_combined_debt_is_charged_only_once(self):
        self.plan['net_debt_bridge']['finance_leases_included_in_net_debt'] = True
        self.plan['discount_rate'].update(financial_debt=dict(value=90), finance_lease_debt=dict(value=10))
        r = balance_roll.estimate(self.plan, self.case)
        self.assertEqual((r['debt'], r['separate_claim_debt']), (100, 0))
        self.assertAlmostEqual(r['interest'], 4.8)
        self.plan['discount_rate']['financial_debt']['value'] = 100
        with self.assertRaises(ValueError):
            balance_roll.estimate(self.plan, self.case)

    def test_real_net_cash_with_a_separate_lease_and_no_stub(self):
        p, result, _ = example('AAPL')
        case = result['scenarios']['base']
        r = balance_roll.estimate(p, case)
        self.assertEqual((r['debt'], r['separate_claim_debt']), (81_567_000_000, 1_456_000_000))
        self.assertAlmostEqual(r['interest'], -1_702_685_475)
        self.assertEqual(r['per_share_value'], case['per_share_value'])
        self.assertEqual(r['elapsed_cash'], 0)
        self.assertIn('full first year', ' '.join(balance_roll.lines(p, case)))

    def test_fiscal_and_balance_sheet_dates_must_reconcile(self):
        for amendment in ({'valuation_date': '2024-07-01'},
                          {'input_dates': {'net_debt': {'instant': '2023-12-31'}}},
                          {'net_debt_bridge': dict(self.plan['net_debt_bridge'], as_of='2024-07-03')}):
            p = dict(self.plan, **amendment)
            with self.assertRaises(ValueError):
                balance_roll.estimate(p, self.case)
            self.assertTrue(balance_roll.issues(p, self.case))
            self.assertIn('unavailable', ' '.join(balance_roll.lines(p, self.case)))

    def test_burner_has_material_stale_balance_without_altering_archived_dcf(self):
        p, _, _ = example('KO')
        for scenario in p['scenarios'].values():
            path = [.2] * 3 + [1.2] * 7
            scenario.update(sales_to_capital=path, sales_to_capital_path=path)
        result = valuation.evaluate(p)
        case = result['scenarios']['base']
        before = copy.deepcopy(result)
        r = balance_roll.estimate(p, case)
        self.assertAlmostEqual(case['per_share_value'], 38.70, places=2)
        self.assertAlmostEqual(r['per_share_value'], 37.69, places=2)
        self.assertAlmostEqual(r['elapsed_cash'], (case['cashflows'][0]['fcff'] - 1_406_942_100 + 847_259_400) * 331 / 365,
                               places=4)
        self.assertIn('deficit', balance_roll.issues(p, case)[0])
        reader = ' '.join(balance_roll.lines(p, case))
        for value in ('$37.69', '$38.70', '$847M', '2025-12-31', '2026-11-27'):
            self.assertIn(value, reader)
        self.assertEqual(before, result)
