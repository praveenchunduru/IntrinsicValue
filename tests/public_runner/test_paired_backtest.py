"""Changing an entry rule cannot change the opportunity set."""
import hashlib
import unittest
from datetime import date, timedelta

from investmentideas.backtest import freeze, compare, wait_for_entry


class PairedTests(unittest.TestCase):
    days = ['2020-01-02', '2020-01-03', '2021-01-01', '2021-01-04']
    tape = {'W': {days[1]: 100, days[2]: 140}, 'L': {days[1]: 100, days[2]: 90},
            'benchmark': {days[1]: 100, days[2]: 110}}

    def study(self, rule, issuers='WL', evidence='original', **changes):
        policy = dict(rule=rule, benchmark='benchmark', years=[1, 3], primary=3,
                      hurdle=.09, cost_bps=10, material_gap=.02)
        policy.update(changes)
        rows = [dict(issuer=i, signal=self.days[0], available=self.days[0], call=rule,
                     evidence_sha256=hashlib.sha256((i+evidence).encode()).hexdigest())
                for i in issuers]
        return freeze(kind='reconstruction', policy=policy, cohort='first', decisions=rows)

    def pair(self, **changes):
        return compare(self.study('pass'), self.study('buy', **changes),
                       sessions=self.days, as_of=self.days[-1], wealth=self.tape)['horizons']

    def test_one_win_and_one_cost_are_both_visible(self):
        paired = self.pair(issuers='LW')
        self.assertEqual([(r['issuer'], r['old_result'], r['new_result'])
                          for r in paired['1']['changes']], [('W', 'FN', 'TP'), ('L', 'TN', 'FP')])
        self.assertEqual(paired['3']['changes'][0]['status'], 'pending')
        self.assertIsNone(paired['3']['changes'][0]['gap'])

    def test_cannot_move_goalposts_or_drop_a_loser(self):
        for changes in (dict(issuers='W'), dict(issuers='WLX'), dict(hurdle=.10),
                        dict(evidence='later restatement'), dict(benchmark='sector')):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.pair(**changes)


class AllocationTests(unittest.TestCase):
    days = ['2021-01-04','2021-01-05','2021-01-06','2021-01-07','2021-01-08',
            '2021-01-11','2022-01-05']

    def trial(self, calls, *, drop=None, cutoff=None, different=False, gap=False):
        rows = [dict(issuer='B' if different and i else 'A', signal=self.days[i*2],
                     available=self.days[i*2], call=call, evidence_sha256='a'*64)
                for i, call in enumerate(calls)]
        b = freeze(kind='reconstruction', cohort='single', decisions=rows,
                   policy=dict(rule='once', benchmark='SPY', years=[1], primary=1,
                               cost_bps=10, material_gap=.02, hurdle=.09))
        tape = {'A': dict(zip(self.days, [50, 100, 110, 120, 60, 70, 240])),
                'SPY': dict(zip(self.days, [90, 100, 105, 110, 130, 150, 170]))}
        if drop:
            del tape[drop[0]][drop[1]]
        # Synthetic issuer and benchmark stay flat between these two test dates.
        days = self.days[:-1]
        day = date(2021, 1, 12)
        while day < date(2022, 1, 5):
            if day.weekday() < 5:
                days.append(day.isoformat())
                tape['A'][days[-1]], tape['SPY'][days[-1]] = 70, 150
            day += timedelta(days=1)
        days = (days + [self.days[-1]])[:cutoff]
        if gap:
            days = days[:3] + days[32:]
        return wait_for_entry(b, sessions=days, wealth=tape, as_of=days[-1])

    def test_single_allocation_ignores_later_pass_and_charges_both_trades(self):
        report = self.trial(['pass','buy','pass'])
        self.assertEqual(report['switch'], '2021-01-07')
        self.assertAlmostEqual(report['final_wealth'], 1.1 * 2 * (.999/1.001) ** 2)
        self.assertAlmostEqual(report['max_drawdown'], -.5)
        self.assertEqual(report, self.trial(['pass','buy','pass'], drop=('SPY','2021-01-11')))

    def test_no_delayed_fill_on_a_broken_exchange_calendar(self):
        report = self.trial(['pass', 'buy'], gap=True)
        self.assertEqual((report['status'], report['missing']), ('missing', ['calendar']))

    def test_extremes_match_static_baselines(self):
        for call,key in [('pass','benchmark'),('buy','immediate_buy')]:
            report = self.trial([call])
            self.assertAlmostEqual(report['annualized'], report[key])

    def test_never_backfills_a_missing_close_or_uses_an_unripe_window(self):
        for drop in [('SPY','2021-01-07'),('A','2021-01-07'),('A','2021-01-11')]:
            report = self.trial(['pass','buy'],drop=drop)
            self.assertEqual((report['status'], report['asset'], report['day']), ('missing', *drop))
        self.assertEqual(self.trial(['pass','buy'],cutoff=-1)['status'], 'pending')
        with self.assertRaises(ValueError):
            self.trial(['pass','buy'], different=True)
        with self.assertRaises(ValueError):
            self.trial(['abstain'])
