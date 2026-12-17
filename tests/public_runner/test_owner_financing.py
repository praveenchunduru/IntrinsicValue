"""Check issue prices and investment receipts against a flat-rate operating DCF."""
import unittest

from investmentideas import decision_link, owner_cash, valuation


class OwnerFinancing(unittest.TestCase):
    def setUp(self):
        # Debt and financial assets offset exactly, in both principal and
        # after-tax yield. Expansion requires fresh capital in years 6 and 7.
        self.plan = dict(valuation_date='2024-01-01', market_price=12,
                         actuals=dict(revenue=100, shares_outstanding=10, net_debt=10,
                                      other_equity_claims=0, nonoperating_assets=10),
                         net_debt_bridge=dict(as_of='2024-01-01', debt=20,
                                              selected_cash_and_nonoperating_investments=10),
                         discount_rate=dict(financial_debt=20, finance_lease_debt=0,
                                            pretax_cost_of_debt=.05, risk_free_rate=.05, marginal_tax_rate=.2))
        self.forecast = dict(wacc=.1, terminal_growth=.02, terminal_roic=.1, tax_rate=.25,
                             ebit_margins=[.2]*10, growth_rates=[0]*5+[.2]*2+[0]*3, sales_to_capital=.5)
        self.owner = dict(hurdle=.1, margin_of_safety=.15)

    def calculate(self):
        case = valuation._project(self.plan['actuals'], self.forecast)
        inputs = owner_cash.assumptions(self.plan, case)
        reference = owner_cash.price(inputs, self.owner)
        stresses = owner_cash.financing_stresses(self.plan, case, self.owner, inputs, reference)
        return case, reference, stresses

    def test_buyer_and_new_investors_pay_the_same_price_at_each_raise(self):
        case, main, stresses = self.calculate()
        quote = self.plan['market_price']
        funded = [row for row in main['years'] if row['issued']]
        self.assertEqual([r['year'] for r in funded], [2030, 2031])
        for row in funded:
            self.assertAlmostEqual(row['issue_price'], (row['equity']-row['funding'])/row['opening'])
            self.assertAlmostEqual(row['sale'], row['issue_price'])
            self.assertGreater(row['issue_price'], quote)
        # The owner hurdle equals the operating discount rate. Fair issuance
        # therefore gives the same present value on either side of the raises.
        for row in main['horizons'].values():
            self.assertAlmostEqual(row['ceiling'], case['per_share_value'])
            self.assertGreater(row['entry'], quote)
        cap = stresses['capped_issue']
        self.assertEqual(cap['horizons']['5'], main['horizons']['5'])
        self.assertLess(cap['horizons']['10']['entry'], quote)
        self.assertEqual(cap['funding'], main['funding'])
        self.assertGreater(cap['years'][-1]['closing'], main['years'][-1]['closing'])
        self.plan['market_price'] /= 2
        _, cheaper, cheaper_stresses = self.calculate()
        self.assertEqual(cheaper['years'], main['years'])
        self.assertEqual(cheaper['horizons']['10']['entry'], main['horizons']['10']['entry'])
        self.assertLess(cheaper_stresses['capped_issue']['horizons']['10']['entry'],
                        cap['horizons']['10']['entry'])

    def test_reclassifying_an_investment_as_cash_preserves_the_reference_path(self):
        case, main, stresses = self.calculate()
        self.plan['actuals'].update(net_debt=0, nonoperating_assets=0)
        self.plan['net_debt_bridge']['selected_cash_and_nonoperating_investments'] = 20
        other, cash, cash_stresses = self.calculate()
        self.assertEqual(other['per_share_value'], case['per_share_value'])
        self.assertEqual(cash, main)
        self.assertNotIn('zero_yield', cash_stresses)
        zero = stresses['zero_yield']
        self.assertAlmostEqual(main['years'][0]['income']-zero['years'][0]['income'], .4)
        self.assertEqual(main['years'][-1]['equity'], zero['years'][-1]['equity'])
        self.assertAlmostEqual(zero['funding']-main['funding'], .8)
        self.assertLess(zero['horizons']['10']['entry'], main['horizons']['10']['entry'])

    def test_unsolved_capped_price_keeps_both_returns_and_the_unaffected_horizon(self):
        # No cash before a year-six raise of 250. At the cap, even the PV of
        # all subsequent cash at the hurdle cannot cover that undiscounted raise.
        self.plan['market_price'] = 6.
        self.forecast.update(ebit_margins=[0.]*6+[1/3]*4, growth_rates=[0.]*5+[.5]+[0.]*4,
                             sales_to_capital=.2)
        case, main, stresses = self.calculate()
        cap = stresses['capped_issue']
        self.assertEqual(cap['horizons']['5'], main['horizons']['5'])
        self.assertAlmostEqual(cap['horizons']['5']['ceiling'], case['per_share_value'])
        ten = cap['horizons']['10']
        for field in ('ceiling','ceiling_sale','ceiling_dividends','entry','repriced_return'):
            self.assertIsNone(ten[field])
        shares = 10 + 250/6
        self.assertAlmostEqual(cap['years'][5]['closing'], shares)
        self.assertAlmostEqual(ten['sale'], 375/shares)
        def pv(rate):
            return (sum(37.5/(1+rate)**t for t in range(7,11)) + 375/(1+rate)**10)
        self.assertLess(pv(self.owner['hurdle']), 250)
        self.assertAlmostEqual(pv(ten['irr'])/shares, self.plan['market_price'])
        self.assertLess(ten['irr'], self.owner['hurdle'])
        self.assertGreater(main['horizons']['10']['irr'], self.owner['hurdle'])

        def narrative(years):
            calc = dict(governing_years=years, governing=main['horizons'][str(years)],
                        financing_stresses={'capped_issue': cap})
            return next(decision_link._financing_stress_lines(calc))
        self.assertIn('5-year resale return unchanged at 13.62%', narrative(5))
        self.assertNotIn('no supported', narrative(5))
        self.assertIn('10-year resale return from 11.90% to 5.67%', narrative(10))
        self.assertIn('10-year test has no supported hurdle price', narrative(10))

    def test_assets_already_in_net_debt_cannot_also_earn_a_separate_return(self):
        case = valuation._project(self.plan['actuals'], self.forecast)
        self.plan['actuals']['net_debt'] = 0
        self.plan['net_debt_bridge']['selected_cash_and_nonoperating_investments'] = 20
        with self.assertRaisesRegex(ValueError, 'equity bridge'):
            owner_cash.assumptions(self.plan, case)
