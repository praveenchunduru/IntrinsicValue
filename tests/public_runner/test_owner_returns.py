import math
import unittest

from investmentideas.owner_returns import expected_owner_return, owner_return


POLICY = dict(hurdle=.09, margin_of_safety=.15)


class OwnerReturnTests(unittest.TestCase):
    def test_cash_timing_and_opportunity_cost(self):
        case = owner_return(100, [10, 10], 100, **POLICY)
        self.assertEqual(case['cashflows'], [-100, 10, 110])
        self.assertAlmostEqual(case['irr'], .10)
        self.assertAlmostEqual(case['idle_cagr'], math.sqrt(1.2)-1)
        self.assertAlmostEqual(case['reinvested_wealth'], 120.90)
        self.assertAlmostEqual(case['alternative_wealth'], 118.81)
        ceiling = 10/1.09 + 110/1.09**2
        self.assertAlmostEqual(case['entry_ceiling'], ceiling)
        self.assertAlmostEqual(case['buffered_entry'], .85*ceiling)
        self.assertAlmostEqual(owner_return(ceiling, [10, 10], 100, **POLICY)['irr'], .09)

    def test_losses_zero_and_large_returns(self):
        for exit_price, rate in [(0, -1), (25, -.5), (100, 0), (900, 2)]:
            result = owner_return(100, [0, 0], exit_price, **POLICY)
            self.assertAlmostEqual(result['irr'], rate)
            self.assertAlmostEqual(result['idle_cagr'], rate)

    def test_exit_year_and_dividend_count(self):
        for years, expected in [(5, .039322), (10, .052069)]:
            dividends = [2.20*1.04**i for i in range(years)]
            sale = 23.5 * 3.80 * 1.04**(years-2)
            case = owner_return(93.43, dividends, sale, **POLICY)
            self.assertAlmostEqual(case['irr'], expected, places=5)
            self.assertAlmostEqual(sum(cf/(1+case['irr'])**t
                                       for t, cf in enumerate(case['cashflows'])), 0)

    def test_joint_outcomes_weight_cash_before_solving(self):
        outcomes = [dict(name='loss', dividends=[0, 0], exit_price=25, probability=.25),
                    dict(name='gain', dividends=[4, 2], exit_price=142, probability=.75)]
        mix = expected_owner_return(100, outcomes, **POLICY)
        expected = mix['expected_cashflow_return']
        self.assertEqual(expected['cashflows'], [-100, 3, 114.25])
        self.assertAlmostEqual(expected['entry_ceiling'],
                               sum(c['probability']*c['entry_ceiling'] for c in mix['cases'].values()))
        self.assertNotAlmostEqual(expected['irr'], mix['mean_irr'])
        self.assertEqual(mix['probability_below_hurdle'], .25)

    def test_reject_invalid_cashflows_and_policy(self):
        inputs = dict(price=100, dividends=[1], exit_price=110, **POLICY)
        for change in (dict(price=0), dict(dividends=[]), dict(dividends=[True]),
                       dict(dividends=[-1]), dict(exit_price=-3), dict(price=math.inf),
                       dict(hurdle=math.nan), dict(margin_of_safety=1), dict(margin_of_safety=-1)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                owner_return(**{**inputs, **change})

    def test_reject_invalid_outcomes(self):
        a = dict(name='a', probability=.5, dividends=[4], exit_price=70)
        b = dict(a, name='b')
        for cases in ([], [a], [a, a], [a, dict(b, dividends=[1, 2])],
                      [a, dict(b, probability=math.nan)], [a, dict(b, name='')],
                      [dict(a, probability=-.1), dict(b, probability=1.1)]):
            with self.subTest(cases=cases), self.assertRaises(ValueError):
                expected_owner_return(100, cases, **POLICY)
