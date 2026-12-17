import json
import math
import unittest

from investmentideas.owner_repricing import justified_sale_pe, reprice_owner
from investmentideas.owner_returns import owner_return


def example(years=10):
    return dict(price=90, entry_year=2026, entry_income=300, opening_shares=100,
                years=years, hurdle=.09, margin_of_safety=.15, excise=.01, exit_pe=14,
                annual=[dict(year=2026+i, income=300*1.04**i, investment=75)
                        for i in range(1, years+1)])


class OwnerRepricingTests(unittest.TestCase):
    def test_each_entry_rebuilds_all_repurchases_and_earns_the_right_return(self):
        inputs = example()
        result = reprice_owner(**inputs)
        json.dumps(result, allow_nan=False)
        self.assertEqual(result['exit_year'], 2036)
        self.assertEqual(result['growth_steps'], 10)
        self.assertAlmostEqual(result['exit_growth'], .04)
        for name in ('market', 'ceiling', 'buffered', 'discounted_sale'):
            path = result[name]
            # Independent solution using the average diluted count.
            opening = 100
            for step, row in enumerate(path['rows'], 1):
                pe = path['price']/3 * (1-step/10) + 14 * step/10
                income = 300*1.04**step
                budget = (income-75)/1.01
                average = opening / (1 + budget/(2*income*pe))
                self.assertAlmostEqual(row['opening'], opening)
                self.assertAlmostEqual(row['pe'], pe)
                self.assertAlmostEqual(row['average'], average)
                self.assertAlmostEqual(row['spend'], budget)
                self.assertAlmostEqual(row['retired'] * row['sale'], budget)
                opening = 2*average - opening
            self.assertAlmostEqual(path['exit_price'], 14 * income / average)
            self.assertAlmostEqual(path['irr'], (path['exit_price']/path['price'])**.1 - 1)
        self.assertLess(result['market']['pv_receipts'], result['entry_ceiling'])
        self.assertAlmostEqual(result['ceiling']['irr'], .09)
        self.assertAlmostEqual(result['entry_ceiling'], result['ceiling']['exit_price']/1.09**10)
        self.assertAlmostEqual(result['buffered_entry'], .85*result['entry_ceiling'])
        self.assertGreater(result['buffered']['irr'], .09)
        self.assertGreater(result['discounted_sale_entry'], result['buffered_entry'])
        self.assertAlmostEqual(result['discounted_sale']['discounted_sale_irr'], .09)
        self.assertAlmostEqual(result['discounted_sale_entry'],
                               .85*result['discounted_sale']['exit_price']/1.09**10)
        # Changing only the market quote must not move either fixed point.
        cheap = reprice_owner(**dict(inputs, price=12))
        self.assertGreater(cheap['market']['exit_price'], result['market']['exit_price'])
        for key in ('entry_ceiling', 'buffered_entry', 'discounted_sale_entry'):
            self.assertAlmostEqual(result[key], cheap[key])

    def test_five_year_anchor_and_genuine_flat_period(self):
        inputs = example()
        last = inputs['annual'][-1]
        last['income'] = inputs['annual'][-2]['income']
        with self.assertRaisesRegex(ValueError, 'flat_reason'):
            reprice_owner(**inputs)
        last['flat_reason'] = 'A pause in expansion keeps earnings level.'
        both = reprice_owner(**inputs, midpoint_pe=18)
        self.assertEqual(both['exit_growth'], 0)
        self.assertEqual(both['growth_steps'], 10)
        self.assertEqual(both['market']['rows'][4]['pe'], 18)
        self.assertEqual(both['market']['rows'][-1]['pe'], 14)
        short = reprice_owner(**dict(example(5), exit_pe=18))
        self.assertEqual(both['market']['rows'][:5], short['market']['rows'])
        direct = reprice_owner(**inputs)
        self.assertNotAlmostEqual(direct['entry_ceiling'], both['entry_ceiling'])

    def test_awards_and_dividends_are_financed_once(self):
        inputs = example()
        for row in inputs['annual']:
            row.update(dividend=.4, issue=2, proceeds=3, noncash_expense=4)
        result = reprice_owner(**inputs)
        for name in ('market', 'ceiling', 'buffered', 'discounted_sale'):
            path = result[name]
            for row in path['rows']:
                self.assertAlmostEqual(row['closing'], row['opening']+2-row['retired'])
                self.assertAlmostEqual(row['spend']*1.01 + 75 + row['opening']*.4,
                                       row['income'] + 3 + 4)
            self.assertEqual(path['cashflows'][1:-1], [.4]*9)
            self.assertAlmostEqual(path['cashflows'][-1], .4+path['exit_price'])
        dividends = sum(.4/1.09**i for i in range(1, 11))
        self.assertAlmostEqual(result['discounted_sale_entry'],
                               dividends + .85*result['discounted_sale']['exit_price']/1.09**10)

    def test_no_buybacks_matches_independent_fixed_sale_and_zero_buffer(self):
        inputs = example(5)
        for row in inputs['annual']:
            row['investment'] = row['income']
        for margin in (0, .15):
            result = reprice_owner(**dict(inputs, margin_of_safety=margin))
            fixed = owner_return(90, [0]*5, inputs['annual'][-1]['income']/100 * 14,
                                 hurdle=.09, margin_of_safety=margin)
            for key in ('entry_ceiling', 'buffered_entry'):
                self.assertAlmostEqual(result[key], fixed[key])
            self.assertAlmostEqual(result['discounted_sale_entry'], fixed['buffered_entry'])
            self.assertAlmostEqual(result['market']['irr'], fixed['irr'])

    def test_reject_missing_reordered_invented_or_unfunded_years(self):
        inputs = example()
        rows = inputs['annual']
        for change in (dict(annual=rows[:-1]), dict(annual=rows[1:]+rows[:1]),
                       dict(annual=rows[:1]+rows[:-1]), dict(entry_year=2025),
                       dict(entry_year=2026.), dict(years=10.), dict(entry_income=0),
                       dict(opening_shares=True), dict(price=0), dict(excise=-.1),
                       dict(midpoint_pe=0), dict(exit_pe=math.inf), dict(exit_pe=.01),
                       dict(hurdle=math.nan), dict(margin_of_safety=1)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                reprice_owner(**dict(inputs, **change))
        for change in (dict(year=2036.), dict(income=0), dict(dividend=100), dict(investment=1e6),
                       dict(proceeds=100), dict(noncash_expense=1), dict(issue=-1), dict(debt=5),
                       dict(income=rows[-2]['income'], flat_reason='  ')):
            bad = rows[:-1] + [dict(rows[-1], **change)]
            with self.subTest(change=change), self.assertRaises(ValueError):
                reprice_owner(**dict(inputs, annual=bad))
        # Market quote is feasible but a 99.9% haircut would retire all shares.
        with self.assertRaises(ValueError):
            reprice_owner(**dict(inputs, margin_of_safety=.999, exit_pe=1))


class BuyerTests(unittest.TestCase):
    def test_multiple_growth_and_history(self):
        data = dict(growth=.04, return_on_equity=.20, hurdle=.09, observed_growth=.04,
                    historical_pe=list(range(14, 24)))
        row = justified_sale_pe(**data)
        self.assertAlmostEqual(row['justified_pe'], 16)
        self.assertEqual(row['historical_range'], [14, 23])
        self.assertTrue(row['consistent'])
        self.assertAlmostEqual(row['retention'], .2)
        self.assertAlmostEqual(row['implied_growth'], .04)
        mismatch = justified_sale_pe(**dict(data, exit_pe=14, observed_growth=.042))
        self.assertFalse(mismatch['consistent'])
        self.assertEqual(len(mismatch['gaps']), 2)
        self.assertAlmostEqual(mismatch['implied_growth'], .26/9)

    def test_degenerate_and_unfunded_perpetuities(self):
        data = dict(growth=.04, return_on_equity=.09, hurdle=.09)
        row = justified_sale_pe(**data)
        self.assertAlmostEqual(row['justified_pe'], 1/.09)
        self.assertIsNone(row['implied_growth'])
        self.assertIsNone(row['historical_range'])
        for change in (dict(growth=.09), dict(return_on_equity=.04), dict(hurdle=0),
                       dict(observed_growth=-1), dict(historical_pe=[17]*9),
                       dict(historical_pe=[math.nan]*10), dict(exit_pe=True)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                justified_sale_pe(**dict(data, **change))
