"""The workbook for a filer whose income statement has no consolidated operating income line (Rockwell Automation).

Fixture: tests/public_runner/fixtures/workbook_rok/, the saved ROK run's plan, valuation, sources, history and peers
(gzip). Its history has an empty ``operating_income`` line (the filing reports segment operating earnings and pretax
income), with revenue, net income, diluted shares and diluted EPS present. A paid run of it stopped on four failed
checks: earnings per share, the peak margin and the median return against History, and every formula on Inputs.

The builder must either show the operating profit the run used, with its basis, or say "not available: <reason>" for a
check that depends on a line the filing does not report; a wrong figure must still fail its check.
"""
import copy
import gzip
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from investmentideas import workbook as W
from investmentideas import workbook_report as R

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, 'fixtures', 'workbook_rok')
PEAK = 'Peak margin the run uses against History'
MEDIAN = 'Median return the run uses against History'
EPS = 'Earnings per share equal net income over diluted shares'


def load(name):
    with gzip.open(os.path.join(FIX, name + '.json.gz'), 'rt', encoding='utf-8') as handle:
        return json.load(handle)


def set_key(node, key, value):
    """Set every ``key`` in a nested JSON value; return how many were set."""
    count = 0
    if isinstance(node, dict):
        for k in list(node):
            if k == key and isinstance(node[k], (int, float)):
                node[k] = value
                count += 1
            else:
                count += set_key(node[k], key, value)
    elif isinstance(node, list):
        for item in node:
            count += set_key(item, key, value)
    return count


def build(root, history=None, assumptions=None, strict=True):
    """Build the workbook; return (summary, builder, values, folder)."""
    folder = os.path.join(root, 'run')
    os.makedirs(folder, exist_ok=True)
    for name in ('assumptions', 'valuation', 'sources', 'run-identity'):
        data = assumptions if (name == 'assumptions' and assumptions is not None) else load(name)
        with open(os.path.join(folder, name + '.json'), 'w', encoding='utf-8') as handle:
            json.dump(data, handle)
    captured = {}
    original = R.summarize

    def capture(b, values):
        captured['b'], captured['v'] = b, values
        return original(b, values)
    with mock.patch.object(R, 'summarize', capture):
        summary = W.build_workbook(folder, history or load('history'), load('peers'), os.path.join(root, 'model.xlsx'),
                                   peers_latest=load('peers-latest'),
                                   built=str(load('valuation').get('valuation_date'))[:10], strict=strict)
    return summary, captured['b'], captured['v'], folder


def check_rows(b, values, label):
    """(status, A, B) of each Checks row with this label."""
    ws = b.s['Checks'].ws
    out = []
    for r in range(1, ws.max_row + 1):
        if ws['B%d' % r].value == label:
            out.append((values.get(('Checks', r, 9)), values.get(('Checks', r, 5)), values.get(('Checks', r, 6))))
    return out


def history_row(b, values, key, column):
    h = b.s[b.hist_sheet_name]
    return values.get((b.hist_sheet_name, h.k[key], column))


class NoOperatingIncomeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp()
        cls.history = load('history')
        cls.summary, cls.b, cls.v, cls.folder = build(cls.root)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def test_fixture_has_no_operating_income_but_the_other_lines(self):
        lines = self.history['annual']['lines']
        self.assertEqual(lines['operating_income']['values'], {})
        for name in ('revenue', 'net_income', 'diluted_shares', 'diluted_eps'):
            self.assertTrue(lines[name]['values'], name)

    def test_the_build_passes_with_no_error_values(self):
        self.assertEqual(self.summary['master'], 'OK')
        self.assertEqual(self.summary['master2'], 'OK')
        self.assertEqual(self.summary['engine'], 'OK')
        self.assertEqual(self.summary['error_values'], [])
        self.assertEqual(self.summary['failing'], [])

    def test_the_four_checks_that_failed_now_pass(self):
        for label in (PEAK, MEDIAN, EPS, 'Every formula on Inputs equals its recomputation'):
            rows = check_rows(self.b, self.v, label)
            self.assertEqual([r[0] for r in rows], ['OK'], label)

    def test_peak_margin_is_the_one_the_run_used_and_its_basis_is_stated(self):
        status, run, hist = check_rows(self.b, self.v, PEAK)[0]
        self.assertAlmostEqual(run, 0.21296091852506072, places=9)
        self.assertAlmostEqual(hist, run, places=9)
        h = self.b.s[self.b.hist_sheet_name]
        note = h.ws['U%d' % h.k['opinc_seg']].value
        self.assertIn('segment', note)
        self.assertIn('no consolidated operating income', note)
        # the consolidated row stays empty: nothing is passed off as the statement's line
        self.assertEqual(h.ws['S%d' % h.k['opinc']].value, 'n.a.')

    def test_earnings_per_share_check_reads_the_gap_not_zero(self):
        h = self.b.s[self.b.hist_sheet_name]
        gaps = [self.v.get((self.b.hist_sheet_name, h.k['eps_gap'], c)) for c in range(5, 20)]
        self.assertGreater(max(abs(g) for g in gaps if g is not None), 0.05)   # the filing's own 5 cents, FY2023
        self.assertEqual(history_row(self.b, self.v, 'eps_gap_max', 19), 0.0)

    def test_inputs_hold_no_error_and_no_division_of_the_empty_line(self):
        inputs = self.b.s['Inputs']
        self.assertNotIn('base_oi', inputs.k)
        self.assertNotIn('base_opm', inputs.k)
        bad = [(r, c, v) for (sheet, r, c), v in self.v.items() if sheet == 'Inputs' and isinstance(v, str) and v.startswith('#')]
        self.assertEqual(bad, [])


class WrongFigureStillFailsTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)

    def failing(self, **kw):
        summary, b, v, _ = build(self.root, strict=False, **kw)
        return summary, b, v

    def test_a_wrong_peak_margin_fails_its_check(self):
        assumptions = load('assumptions')
        self.assertGreaterEqual(set_key(assumptions, 'max_operating_margin', 0.30), 1)
        summary, b, v = self.failing(assumptions=assumptions)
        self.assertEqual(check_rows(b, v, PEAK)[0][0], 'ERROR')
        self.assertTrue(any(f.startswith(PEAK) for f in summary['failing']))
        self.assertEqual(summary['master'], 'ERROR')

    def test_a_wrong_median_return_fails_its_check(self):
        assumptions = load('assumptions')
        self.assertGreaterEqual(set_key(assumptions, 'median_return_on_capital', 0.40), 1)
        summary, b, v = self.failing(assumptions=assumptions)
        self.assertEqual(check_rows(b, v, MEDIAN)[0][0], 'ERROR')
        self.assertEqual(summary['master'], 'ERROR')

    def test_a_wrong_earnings_per_share_fails_its_check(self):
        history = load('history')
        eps = history['annual']['lines']['diluted_eps']['values']
        eps['2024'] = round(eps['2024'] * 1.05, 2)        # five percent, beyond the share the identity allows
        summary, b, v = self.failing(history=history)
        self.assertEqual(check_rows(b, v, EPS)[0][0], 'ERROR')
        self.assertEqual(summary['master'], 'ERROR')

    def test_a_segment_figure_changed_in_history_fails_the_peak_check(self):
        history = load('history')
        carried = history['annual']['lines']['operating_income']['not_carried']
        carried['2023']['value'] = carried['2023']['value'] * 1.2
        summary, b, v = self.failing(history=history)
        self.assertEqual(check_rows(b, v, PEAK)[0][0], 'ERROR')


class NotAvailableTest(unittest.TestCase):
    """No operating profit figure of any kind in History: the checks that need one say so and do not fail the run."""

    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp()
        history = load('history')
        lines = history['annual']['lines']
        lines['operating_income'].pop('not_carried', None)
        lines['operating_income'].pop('face_rejected', None)
        lines['interest_expense']['values'] = {}
        lines['interest_expense']['sources'] = {}
        cls.summary, cls.b, cls.v, _ = build(cls.root, history=history)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def test_each_says_not_available_with_a_reason(self):
        for label in (PEAK, MEDIAN):
            rows = check_rows(self.b, self.v, label)
            self.assertEqual(len(rows), 1, label)
            self.assertTrue(rows[0][0].startswith('not available: '), (label, rows[0][0]))
            self.assertGreater(len(rows[0][0]), len('not available: ') + 20)
            self.assertEqual(rows[0][1:], (0.0, 0.0), 'it compares no figure')

    def test_the_run_is_not_failed_and_nothing_computes_on_the_empty_line(self):
        self.assertEqual(self.summary['master'], 'OK')
        self.assertEqual(self.summary['master2'], 'OK')
        self.assertEqual(self.summary['error_values'], [])
        self.assertEqual(self.summary['failing'], [])
        inputs = self.b.s['Inputs']
        for key in ('base_oi', 'base_opm', 'best', 'hist_peak5', 'hist_med', 'peak_calc'):
            self.assertNotIn(key, inputs.k)

    def test_only_the_two_checks_that_need_an_operating_profit_are_skipped(self):
        self.assertEqual(len(self.b.na_checks), 2)


if __name__ == '__main__':
    unittest.main()
