"""Offline decision replay on a synthetic weekday exchange."""
import hashlib
import json
import math
import unittest
from copy import deepcopy
from datetime import date, timedelta

from investmentideas.backtest import freeze, score


SIGNAL = '2022-01-07'  # Friday
ENTRY = '2022-01-10'
DUE = '2023-01-10'


def sessions(start, end, closed=()):
    day, cutoff = date.fromisoformat(start), date.fromisoformat(end)
    result = []
    while day <= cutoff:
        if day.weekday() < 5 and day.isoformat() not in closed:
            result.append(day.isoformat())
        day += timedelta(days=1)
    return result


def decision(issuer='ABC', call='buy', signal=SIGNAL):
    return dict(issuer=issuer, call=call, signal=signal, available=signal,
                evidence_sha256=hashlib.sha256(issuer.encode()).hexdigest())


def study(*rows, **changes):
    policy = dict(rule='test rule', benchmark='INDEX', years=[1], primary=1,
                  hurdle=.09, cost_bps=0, material_gap=.02)
    policy.update(changes)
    return dict(kind='reconstruction', cohort='test cohort', policy=policy,
                decisions=list(rows) if rows else [decision()])


def replay(frozen, wealth, as_of=DUE):
    return score(frozen, sessions=sessions(SIGNAL, as_of), wealth=wealth, as_of=as_of)


class FreezeTests(unittest.TestCase):
    def test_freeze_commits_to_inputs_and_survives_json_round_trip(self):
        source = study()
        frozen = freeze(**source)
        canonical = json.dumps(source, sort_keys=True, separators=(',', ':')).encode()
        self.assertEqual(frozen['sha256'], hashlib.sha256(canonical).hexdigest())
        source['policy']['years'].append(3)
        source['decisions'][0]['call'] = 'pass'
        self.assertEqual(frozen['book'], study())
        saved = json.loads(json.dumps(frozen))
        result = replay(saved, {})
        self.assertEqual(result['study_sha256'], frozen['sha256'])
        self.assertEqual(result['kind'], 'reconstruction')
        self.assertEqual(result['cohort'], 'test cohort')
        self.assertEqual(result['policy'], frozen['book']['policy'])
        result['policy']['years'].append(5)
        result['horizons']['1']['rows'][0]['call'] = 'pass'
        self.assertEqual(saved, frozen)

    def test_reject_tampering_even_when_changed_inputs_are_valid(self):
        original = freeze(**study())
        for field, value in [('hurdle', .01), ('call', 'pass'), ('evidence_sha256', '0' * 64)]:
            frozen = deepcopy(original)
            book = frozen['book']
            target = book['policy'] if field == 'hurdle' else book['decisions'][0]
            target[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                replay(frozen, {})

    def test_require_point_in_time_explicit_unique_calls(self):
        for change in (dict(available=ENTRY), dict(signal='2022-02-29'), dict(signal='20220107'),
                       dict(issuer='INDEX'), dict(issuer=' ABC'), dict(call='hold'),
                       dict(evidence_sha256='f' * 63), dict(evidence_sha256='x' * 64)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                freeze(**study(dict(decision(), **change)))
        for changes in (dict(decisions=[]), dict(decisions=[decision(), decision(call='pass')]),
                        dict(kind='unknown'), dict(cohort=' ')):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                freeze(**dict(study(), **changes))

    def test_frozen_calls_cannot_carry_results_into_pending_rows(self):
        for extra in (dict(stock=.4), dict(gap=.2), dict(both='TP'), dict(exit=DUE),
                      dict(status='resolved'), dict(issued=SIGNAL)):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                freeze(**study(dict(decision(), **extra)))
        incomplete = decision()
        del incomplete['evidence_sha256']
        with self.assertRaises(ValueError):
            freeze(**study(incomplete))

    def test_recorded_call_must_use_its_actual_issue_session(self):
        source = study(dict(decision(), available='2022-01-06', issued=SIGNAL))
        source['kind'] = 'recorded'
        self.assertEqual(replay(freeze(**source), {})['kind'], 'recorded')
        for day in ('2022-01-06', ENTRY):
            with self.subTest(day=day), self.assertRaises(ValueError):
                source['decisions'][0]['issued'] = day
                freeze(**source)
        del source['decisions'][0]['issued']
        with self.assertRaises(ValueError):
            freeze(**source)

    def test_invalid_policy_and_horizons(self):
        for change in (dict(years=[]), dict(years=[1, 1]), dict(years=[1, 0]),
                       dict(years=[True]), dict(years=[1.0]), dict(primary=True), dict(primary=3),
                       dict(hurdle=-1), dict(hurdle=math.nan), dict(material_gap=0),
                       dict(cost_bps=True), dict(cost_bps=-1), dict(cost_bps=10000),
                       dict(cost_bps=math.inf), dict(rule=''), dict(benchmark=' ')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                freeze(**study(**change))


class CalendarTests(unittest.TestCase):
    def test_reject_bad_order_duplicates_future_and_absent_signal(self):
        frozen = freeze(**study())
        for days in ([], [ENTRY], [ENTRY, SIGNAL], [SIGNAL, SIGNAL, ENTRY],
                     [SIGNAL, ENTRY, '2022-01-11'], [SIGNAL, '20220110']):
            with self.subTest(days=days), self.assertRaises(ValueError):
                score(frozen, sessions=days, wealth={}, as_of=ENTRY)

    def test_explicit_exchange_closures_control_both_endpoints(self):
        days = sessions(SIGNAL, '2023-01-12', closed=[ENTRY, '2023-01-11'])
        series = {SIGNAL: 1, ENTRY: 2, '2022-01-11': 100, '2023-01-10': 125,
                  '2023-01-11': 3, '2023-01-12': 4}
        result = score(freeze(**study()), sessions=days, as_of='2023-01-12',
                       wealth={'ABC': series, 'INDEX': series})
        row = result['horizons']['1']['rows'][0]
        self.assertEqual(row['entry'], '2022-01-11')
        self.assertEqual(row['due'], '2023-01-11')
        self.assertEqual(row['exit'], '2023-01-10')
        self.assertAlmostEqual(row['stock'], .25)
        self.assertAlmostEqual(row['benchmark'], .25)

    def test_leap_entry_clamps_to_february_end(self):
        signal, start, end = '2024-02-28', '2024-02-29', '2025-02-28'
        frozen = freeze(**study(decision(signal=signal)))
        series = {start: 100, end: 125}
        result = score(frozen, sessions=sessions(signal, end), as_of=end,
                       wealth={'ABC': series, 'INDEX': series})
        row = result['horizons']['1']['rows'][0]
        self.assertEqual((row['entry'], row['due'], row['exit']), (start, end, end))
        self.assertEqual(row['status'], 'resolved')

    def test_stale_calendar_endpoints_never_score_even_if_wealth_exists(self):
        cases = [(sessions(SIGNAL, '2023-01-05'), ENTRY, '2023-01-05', DUE),
                 ([SIGNAL] + sessions('2022-01-12', '2023-01-12'),
                  '2022-01-12', '2023-01-12', '2023-01-12')]
        for days, start, end, cutoff in cases:
            with self.subTest(start=start, end=end):
                series = {start: 100, end: 110}
                result = score(freeze(**study()), sessions=days, as_of=cutoff,
                               wealth={'ABC': series, 'INDEX': series})['horizons']['1']
                self.assertEqual(result['summary']['status'], {'missing': 1})
                self.assertNotIn('both', result['rows'][0])

    def test_weekend_anniversary_requires_elapsed_time_even_after_last_close(self):
        frozen = freeze(**study(years=[5], primary=5))
        friday, sunday = '2027-01-08', '2027-01-10'
        series = {ENTRY: 100, friday: 125}
        wealth = {'ABC': series, 'INDEX': series}
        before = replay(frozen, wealth, friday)['horizons']['5']['rows'][0]
        self.assertEqual(before['due'], sunday)
        self.assertEqual(before['status'], 'pending')
        self.assertNotIn('exit', before)
        mature = replay(frozen, wealth, sunday)['horizons']['5']['rows'][0]
        self.assertEqual(mature['status'], 'resolved')
        self.assertEqual(mature['exit'], friday)


class ScoringTests(unittest.TestCase):
    def test_each_horizon_charges_both_sides_once_on_both_instruments(self):
        frozen = freeze(**study(years=[1, 3, 5], primary=5, cost_bps=10))
        # Net growth factors at three years are 1.331 and 1.157625.
        wealth = {'ABC': {ENTRY: 99.9, DUE: 109, '2025-01-10': 133.2331, '2027-01-08': 0},
                  'INDEX': {ENTRY: 199.8, DUE: 205, '2025-01-10': 231.756525}}
        horizons = replay(frozen, wealth, '2025-01-10')['horizons']
        annual = horizons['1']['rows'][0]
        self.assertAlmostEqual(annual['stock'], 109 * .999 / (99.9 * 1.001) - 1)
        self.assertEqual((annual['absolute'], annual['relative'], annual['both']), ('FP', 'TP', 'FP'))
        three = horizons['3']['rows'][0]
        self.assertAlmostEqual(three['stock'], .10)
        self.assertAlmostEqual(three['benchmark'], .05)
        self.assertAlmostEqual(three['gap'], .01)
        self.assertEqual(three['both'], 'TP')
        self.assertEqual(horizons['5']['summary']['status'], {'pending': 1})
        self.assertNotIn('stock', horizons['5']['rows'][0])

    def test_competing_thresholds_ties_abstentions_and_error_denominators(self):
        cases = [
            ('A', 'buy', 116, 'TP'), ('B', 'buy', 110, 'FP'), ('C', 'buy', 112, 'FP'),
            ('D', 'pass', 114, 'FN'), ('E', 'pass', 150, 'FN'), ('F', 'pass', 113, 'FN'),
            ('G', 'pass', 109, 'TN'), ('H', 'pass', 90, 'TN'), ('I', 'pass', 0, 'TN'),
            ('J', 'abstain', 180, 'unrated_winner'), ('K', 'abstain', 80, 'unrated_loser'),
        ]
        calls = [decision(name, call) for name, call, _, _ in cases]
        wealth = {name: {ENTRY: 100, DUE: end} for name, _, end, _ in cases}
        wealth['INDEX'] = {ENTRY: 100, DUE: 112}
        result = replay(freeze(**study(*calls)), wealth)['horizons']['1']
        rows, summary = result['rows'], result['summary']
        self.assertEqual([r['both'] for r in rows], [case[3] for case in cases])
        self.assertEqual(rows[6]['absolute'], 'TN')  # Exactly 9% fails the strict hurdle.
        self.assertEqual(rows[8]['stock'], -1)
        self.assertEqual(summary['classified'], 9)
        self.assertAlmostEqual(summary['coverage'], 9 / 11)
        self.assertEqual(summary['unrated_winners'], 1)
        self.assertEqual(summary['material_errors'], 3)  # B and D are exactly 2 points off.
        self.assertEqual(summary['both'], dict(tp=1, fp=2, tn=3, fn=3, precision=1/3,
                                               recall=1/4, false_negative_rate=3/4,
                                               false_positive_rate=2/5, bad_buy_share=2/3))
        self.assertEqual(summary['relative'], summary['both'])
        self.assertEqual(summary['absolute']['tp'], 3)
        self.assertEqual(summary['absolute']['fp'], 0)

    def test_only_abstentions_means_zero_coverage_and_undefined_success_rates(self):
        frozen = freeze(**study(decision(call='abstain')))
        wealth = {'ABC': {ENTRY: 100, DUE: 101}, 'INDEX': {ENTRY: 100, DUE: 90}}
        result = replay(frozen, wealth)['horizons']['1']
        row, summary = result['rows'][0], result['summary']
        self.assertEqual(row['relative'], 'unrated_winner')
        self.assertEqual(row['both'], 'unrated_loser')
        self.assertEqual(summary['coverage'], 0)
        self.assertEqual(summary['classified'], 0)
        self.assertEqual(summary['unrated_winners'], 0)
        self.assertIsNone(summary['both']['precision'])
        self.assertIsNone(summary['relative']['recall'])

    def test_mixed_maturities_retain_every_call_and_never_fill_missing_levels(self):
        frozen = freeze(**study(decision(), decision('XYZ', 'pass'),
                                 decision('ABC', 'pass', ENTRY), decision('ABC', 'abstain', DUE)))
        wealth = {'ABC': {ENTRY: 100, DUE: 109},
                  'XYZ': {ENTRY: 100, '2023-01-09': 150, '2023-01-11': 160},
                  'INDEX': {ENTRY: 100, DUE: 101}}
        result = replay(frozen, wealth)['horizons']['1']
        rows, summary = result['rows'], result['summary']
        self.assertEqual((summary['total'], summary['issuers']), (4, 2))
        self.assertEqual(summary['calls'], {'buy': 1, 'pass': 2, 'abstain': 1})
        self.assertEqual([r['status'] for r in rows], ['resolved', 'missing', 'pending', 'pending_entry'])
        self.assertEqual(rows[1]['missing'], ['issuer'])
        self.assertNotIn('entry', rows[3])
        for row in rows[1:]:
            self.assertTrue({'stock', 'benchmark', 'gap', 'absolute', 'relative', 'both'}.isdisjoint(row))
        self.assertEqual(summary['classified'], 1)
        self.assertEqual(summary['coverage'], 1)
        self.assertEqual(summary['both']['precision'], 0)
        self.assertIsNone(summary['both']['recall'])
        self.assertIsNone(summary['both']['false_negative_rate'])

    def test_missing_endpoints_and_empty_denominators(self):
        frozen = freeze(**study())
        good = {ENTRY: 100, DUE: 130}
        for wealth, missing in [({}, ['issuer', 'benchmark']),
                                ({'ABC': good, 'INDEX': {ENTRY: 100, DUE: None}}, ['benchmark']),
                                ({'INDEX': good, 'ABC': {SIGNAL: 99, DUE: 110}}, ['issuer'])]:
            with self.subTest(missing=missing):
                result = replay(frozen, wealth)['horizons']['1']
                self.assertEqual(result['rows'][0]['missing'], missing)
                self.assertIsNone(result['summary']['coverage'])
                self.assertEqual(result['summary']['classified'], 0)
                for key in ('precision', 'recall', 'false_positive_rate',
                            'false_negative_rate', 'bad_buy_share'):
                    self.assertIsNone(result['summary']['both'][key])

    def test_invalid_wealth_is_not_a_loss(self):
        frozen = freeze(**study())
        for name in ('ABC', 'INDEX'):
            for day, value in [(ENTRY, 0), (ENTRY, -1), (DUE, -1), (DUE, False),
                               (DUE, '0'), (ENTRY, math.nan), (DUE, math.inf), (ENTRY, 1e-320)]:
                with self.subTest(name=name, day=day, value=value), self.assertRaises(ValueError):
                    wealth = {key: {ENTRY: 100, DUE: 110} for key in ('ABC', 'INDEX')}
                    wealth[name][day] = value
                    replay(frozen, wealth)
