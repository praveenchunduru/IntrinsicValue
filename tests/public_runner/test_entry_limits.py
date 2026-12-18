"""Synthetic close-only execution checks, independent of the return ledger."""
import json
import math
import unittest
from copy import deepcopy

from investmentideas import backtest, entry_limits


FRI, MON, TUE, WED = '2022-01-07', '2022-01-10', '2022-01-11', '2022-01-12'


def decision(issuer='A', signal=FRI, call='buy'):
    return dict(issuer=issuer, signal=signal, available=signal, call=call, evidence_sha256='a' * 64)


def study(*rows, rule='test'):
    policy = dict(rule=rule, benchmark='INDEX', years=[1], primary=1,
                  hurdle=.09, cost_bps=10, material_gap=.02)
    return backtest.freeze(kind='reconstruction', cohort='sample', policy=policy, decisions=list(rows))


def limit(issuer='A', signal=FRI, ceiling=100):
    return dict(issuer=issuer, signal=signal, ceiling=ceiling, evidence_sha256='a' * 64)


class EntryLimits(unittest.TestCase):
    def setUp(self):
        self.study = study(decision())
        self.frozen = entry_limits.freeze(self.study, ceilings=[limit()])

    def test_one_of_three_buys_within_limit_no_retry_or_signal_rewrite(self):
        original = study(decision(), decision('B'), decision(signal=MON),
                         decision('C', call='pass'), decision('D', call='abstain'))
        ceilings = [limit(signal=MON, ceiling=90), limit('B', ceiling=120), limit()]
        frozen = entry_limits.freeze(original, ceilings=ceilings)
        ceilings[0]['ceiling'] = 1000
        saved = json.loads(json.dumps(frozen))
        due = '2023-01-10'
        calendar = dict(sessions=[FRI, MON, TUE, WED, due], as_of=due)
        wealth = {'B': {MON: 10, due: 14}, 'INDEX': {MON: 100, due: 110}}
        before = backtest.score(original, wealth=wealth, **calendar)
        prices = {'A': {FRI: 95, MON: 100, TUE: 91, WED: 80}, 'B': {MON: 120.01, TUE: 110}}
        result = entry_limits.audit(original, saved, closes=prices, **calendar)
        self.assertEqual(result['summary'], dict(buys=3, status={'within_limit': 1, 'unfilled': 2}))
        self.assertEqual([(r['issuer'], r['entry'], r['close'], r['status']) for r in result['rows']],
                         [('A', MON, 100, 'within_limit'), ('B', MON, 120.01, 'unfilled'),
                          ('A', TUE, 91, 'unfilled')])
        self.assertEqual(result['limits_sha256'], frozen['sha256'])
        self.assertEqual(result['study_sha256'], original['sha256'])
        self.assertEqual(before['horizons']['1']['rows'][1]['both'], 'TP')
        self.assertEqual(before, backtest.score(original, wealth=wealth, **calendar))
        self.assertEqual(saved, frozen)

    def test_exact_buy_roster_and_original_evidence_required(self):
        original = study(decision(), decision('B', call='pass'), decision('C', call='abstain'))
        for rows in ([], [limit(), limit()], [limit('B')], [limit('C')], [limit(signal=MON)],
                     [dict(limit(), close=50)], [dict(limit(), evidence_sha256='b' * 64)]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                entry_limits.freeze(original, ceilings=rows)
        no_buys = study(decision(call='pass'))
        plan = entry_limits.freeze(no_buys, ceilings=[])
        result = entry_limits.audit(no_buys, plan, sessions=[FRI], closes={}, as_of=FRI)
        self.assertEqual(result['summary'], dict(buys=0, status={}))

    def test_stale_or_edited_study_and_edited_limits_are_rejected(self):
        edited = deepcopy(self.study)
        edited['book']['decisions'][0]['evidence_sha256'] = 'b' * 64
        changed = deepcopy(self.frozen)
        changed['ceilings'][0]['ceiling'] += 1
        for original, plan in [(edited, self.frozen), (study(decision(), rule='new'), self.frozen),
                               (self.study, changed)]:
            with self.assertRaises(ValueError):
                entry_limits.audit(original, plan, sessions=[FRI], closes={}, as_of=FRI)

    def test_unresolved_reasons_and_calendar_closures(self):
        for days, cutoff, prices, expected in [
                ([FRI], FRI, {MON: 95}, 'pending_entry'),
                ([FRI], WED, {}, 'calendar_gap'),
                ([FRI, WED], WED, {WED: 80}, 'calendar_gap'),
                ([FRI, TUE], TUE, {MON: 101, TUE: 99}, 'within_limit'),
                ([FRI, MON, TUE], TUE, {FRI: 90, TUE: 90}, 'missing_price'),
                ([FRI, MON], MON, {MON: None}, 'missing_price')]:
            with self.subTest(days=days, cutoff=cutoff):
                result = entry_limits.audit(self.study, self.frozen, sessions=days, as_of=cutoff,
                                            closes={'A': prices})
                self.assertEqual(result['summary']['status'], {expected: 1})

    def test_reject_bad_prices_and_calendars(self):
        for price in (0, -1, True, '10', math.inf, math.nan):
            with self.subTest(ceiling=price), self.assertRaises(ValueError):
                entry_limits.freeze(self.study, ceilings=[limit(ceiling=price)])
            with self.subTest(close=price), self.assertRaises(ValueError):
                entry_limits.audit(self.study, self.frozen, sessions=[FRI, MON],
                                   closes={'A': {MON: price}}, as_of=MON)
        for days in ([], [MON], [MON, FRI], [FRI, MON, MON], [FRI, MON, TUE]):
            with self.subTest(days=days), self.assertRaises(ValueError):
                entry_limits.audit(self.study, self.frozen, sessions=days, closes={}, as_of=MON)
