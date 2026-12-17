"""Direct present-value cross-checks of the anniversary return calculation."""
from datetime import date, timedelta
import math
import random
import unittest

from investmentideas import owner_cash


class OwnerCrossCheck(unittest.TestCase):
    def test_variable_rates_funding_and_purchase_dates(self):
        rng = random.Random(91)
        borrowing = issuance = interim = 0
        for trial in range(250):
            with self.subTest(trial=trial):
                model = self.rebuild(rng)
                borrowing += model['bridge']['incremental_debt'] > 0
                issuance += model['funding'] > 0
                interim += model['interim'] > 0
        for count in (borrowing, issuance, interim):
            self.assertGreater(count, 0)
            self.assertLess(count, 250)

    def rebuild(self, rng):
        length = rng.choice([10, 10, 11, 15])
        days = rng.choice([0, 1, 92, 183, 341, 365])
        start = date(2024, 1, 1)
        stub = days / 366
        rates = [rng.uniform(.05, .14) for _ in range(length)] + [.09]
        cashflow = [rng.uniform(-50, 130) for _ in range(length)] + [105.]
        incomes = [rng.uniform(40, 135) for _ in range(length)]

        def remaining_business(k):
            # Discount each future receipt directly, without any rolled marks.
            if k == length:
                return (105*(1-stub) + 105*1.02/.07) / 1.09**(1-stub)
            def factor(j):
                return math.prod(1+r for r in rates[k+1:j+1])
            remaining = sum(cashflow[j]/factor(j) for j in range(k+1, length))
            tail = 105/.07/factor(length-1)
            return (cashflow[k]*(1-stub) + remaining + tail) / (1+rates[k])**(1-stub)

        cash, debt, quote = rng.uniform(0, 30), rng.uniform(0, 75), rng.uniform(30, 150)
        claims, stakes, shares = 30., 50., 10.
        plan = dict(valuation_date=(start+timedelta(days=days)).isoformat(),
                    valuation_timing=dict(convention='stub_v1', anchor_date=start.isoformat()),
                    market_price=quote, actuals=dict(net_debt=debt-cash, other_equity_claims=claims,
                                                    nonoperating_assets=stakes),
                    net_debt_bridge=dict(as_of=start.isoformat(), debt=debt,
                                         selected_cash_and_nonoperating_investments=cash),
                    discount_rate=dict(financial_debt=debt, finance_lease_debt=15.,
                                       pretax_cost_of_debt=.07, risk_free_rate=.04, marginal_tax_rate=.20))
        case = dict(enterprise_value=remaining_business(0), terminal_nopat=150., terminal_fcff=105.,
                    terminal_reinvestment=45., terminal_enterprise_value=1500.,
                    terminal_growth=.02, terminal_rate=.09, diluted_shares=shares, stub_years=stub,
                    nonoperating_assets=stakes,
                    per_share_value=(remaining_business(0)+cash-debt+stakes-claims)/shares,
                    cashflows=[dict(fcff=cf, nopat=income, net_reinvestment=income-cf, discount_rate=rate)
                               for cf, income, rate in zip(cashflow, incomes, rates)])
        owner = dict(hurdle=rng.uniform(.08, .14), margin_of_safety=.15)
        # The lease principal is already included in other claims.
        burn = max(0., (((debt+15)*.07-(cash+stakes)*.04)*.80-cashflow[0])*stub)
        cash, debt = max(0., cash-burn), debt+max(0., burn-cash)
        interest = ((debt+15)*.07-cash*.04)*.80
        yield_income = stakes*.04*.80
        adjustment = stakes-claims-debt+cash
        mark = (remaining_business(0)+adjustment)/shares
        inputs = owner_cash.assumptions(plan, case)
        self.assertAlmostEqual(inputs['adjustment'], adjustment)
        self.assertAlmostEqual(inputs['bridge']['interest'], interest)
        self.assertAlmostEqual(inputs['bridge']['investment_income'], yield_income)
        model = owner_cash.price(inputs, owner)
        self.check_prices(model, owner, remaining_business, cashflow, stub, adjustment,
                          interest-yield_income, shares, quote)
        if model['funding']:
            stressed = owner_cash.price(inputs, owner, capped_issue=True)
            self.check_prices(stressed, owner, remaining_business, cashflow, stub, adjustment,
                              interest-yield_income, shares, quote, mark)
        return dict(model, bridge=inputs['bridge'])

    def check_prices(self, model, owner, remaining_business, cashflow, stub, adjustment,
                     net_cost, shares, quote, cap=None):
        for horizon in (5, 10):
            row = model['horizons'][str(horizon)]
            self.assertAlmostEqual(row['entry'], .85*row['ceiling'])
            for price, rate in ((quote, row['irr']), (row['ceiling'], owner['hurdle']),
                                (row['entry'], row['repriced_return'])):
                stock, receipts = shares, 0.
                for j in range(horizon):
                    equity = remaining_business(j+1)+adjustment
                    free = cashflow[j] + stub*(cashflow[j+1]-cashflow[j]) - net_cost
                    if free < 0:
                        new_shares = -free*stock/(equity+free)
                        if cap is not None:
                            new_shares = max(-free/price, -free/quote, -free/cap, new_shares)
                        stock += new_shares
                    else:
                        receipts += free/stock/(1+rate)**(j+1)
                    if price == quote:
                        self.assertAlmostEqual(model['years'][j]['sale'], equity/stock)
                        self.assertAlmostEqual(model['years'][j]['closing'], stock)
                self.assertAlmostEqual(price, receipts+equity/stock/(1+rate)**horizon)
