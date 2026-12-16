"""Recalculate a saved run with percentage-based expenses and missing rival quotes."""
import json
import statistics
import tempfile
import unittest
from pathlib import Path

from investmentideas import valuation, workbook, workbook_eval
from test_workbook import build, load


class RatioRun(workbook.Run):
    def __init__(self, folder):
        # Edit the temporary copy of the fixture, then price it with the real engine.
        path = Path(folder) / 'assumptions.json'
        plan = json.loads(path.read_text(encoding='utf-8'))
        changes = list(plan['counterfactuals'].values())
        for case, ratio in zip(changes, (.06, {'year1': .06, 'target': .05, 'target_year': 3}, [.055] * 10)):
            case['operating_overrides']['expense_shares'] = {'selling_general_administrative': ratio}
        path.write_text(json.dumps(plan), encoding='utf-8')
        (Path(folder) / 'valuation.json').write_text(json.dumps(valuation.evaluate(plan)), encoding='utf-8')
        super().__init__(folder)


class RatioCaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        peers = load('AAPL', 'peers')
        for company in peers['companies']:
            if company['role'] == 'peer':
                company['figures']['price']['value'] = None
        with tempfile.TemporaryDirectory() as root:
            cls.summary, cls.builder, cls.values, _ = build('AAPL', root, peers=peers, run_class=RatioRun, strict=True)

    def test_share_paths_follow_trial_sales_and_leave_other_costs_in_dollars(self):
        self.assertEqual(self.summary['engine'], 'OK')
        sheet = self.builder.s['Inputs']
        rows = sheet.k
        for case, path in enumerate(([.06] * 10, [.06, .055] + [.05] * 8, [.055] * 10)):
            for column, share in enumerate(path, 7):
                revenue = self.values['Inputs', rows[f'cf{case}_rev'], column]
                self.assertAlmostEqual(self.values['Inputs', rows[f'cf{case}_x1'], column], -share * revenue)
        # The second case overrides services growth. Changing year 1 must flow into year 10 too.
        cell = sheet.ws['G%d' % rows['cf1_g1']]
        initial = cell.value
        try:
            cell.value += .01
            edited, _ = workbook_eval.evaluate(self.builder.wb)
        finally:
            cell.value = initial
        for column, share in ((7, .06), (16, .05)):
            revenue = edited['Inputs', rows['cf1_rev'], column]
            self.assertGreater(revenue, self.values['Inputs', rows['cf1_rev'], column])
            self.assertAlmostEqual(edited['Inputs', rows['cf1_x1'], column], -share * revenue)
            self.assertEqual(edited['Inputs', rows['cf1_x0'], column], self.values['Inputs', rows['cf1_x0'], column])
            self.assertEqual(edited['Inputs', rows['st1'], column], self.values['Inputs', rows['st1'], column])

    def test_no_rival_quote_leaves_multiple_medians_unavailable(self):
        rows = self.builder.s['Peers'].k
        for key in ('mk_pe', 'mk_ee', 'mk_ea', 'mk_es', 'mk_ei'):
            self.assertEqual(self.values['Peers', rows[key], workbook.col(self.builder.peer_median_col)], 'n.a.')
            self.assertGreater(self.values['Peers', rows[key], workbook.col('E')], 0)
        self.assertEqual(self.summary['error_values'], [])

    def test_peer_exclusions_stay_out_of_the_median_and_price_bounds(self):
        peers = load('AAPL', 'peers')
        rival = peers['companies'][1]
        rival['figures']['net_income']['value'] = 1e6
        rival['multiples']['price_to_earnings'] = {'status': 'n.m.', 'value': None, 'reason': 'Above 100x.'}
        with tempfile.TemporaryDirectory() as root:
            _, builder, values, _ = build('AAPL', root, peers=peers, strict=True)
        sheet = builder.s['Peers']
        row = sheet.k['mk_pe']
        self.assertEqual(sheet.ws['F%d' % row].value, 'n.m.')
        others = [values['Peers', row, workbook.col(c)] for c in builder.peer_cols[2:]]
        self.assertAlmostEqual(values['Peers', row, workbook.col(builder.peer_median_col)], statistics.median(others))
