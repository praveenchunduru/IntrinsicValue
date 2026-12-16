"""Reconcile the full first year to filed results without changing the DCF."""
import copy
import json
import unittest

from investmentideas import decision_memo, quality, valuation
from tests.public_runner.test_valuation import plan
from tools import deliver_memos


def interim_plan():
    p = plan()
    annual = {'start_date': '2025-01-01', 'end_date': '2025-12-31'}
    p.update(valuation_date='2026-11-01', input_dates={'revenue': annual},
             valuation_timing={'convention': 'stub_v1', 'anchor_date': annual['end_date']})
    p['reported_inputs'] = {
        'currency': 'USD', 'actuals': {'revenue': p['actuals']['revenue']},
        'input_dates': copy.deepcopy(p['input_dates']),
        'coverage': {'recognized_primary_source_ids': ['S1', 'S2']},
        'operating_reference': {
            'period': annual.copy(), 'currency': 'USD',
            'year_to_date': {'period': {'start_date': '2026-01-01', 'end_date': '2026-09-30'},
                             'revenue': 750e6, 'operating_income': 180e6, 'source_refs': ['S2']}}}
    return p


class RemainingYearTests(unittest.TestCase):
    def test_filed_ko_period_reconciles_all_three_cases_without_repricing(self):
        p = deliver_memos.load('KO', 'assumptions')
        before = copy.deepcopy(p)
        result = valuation.evaluate(p)
        self.assertEqual(p, before)
        check = result['remaining_year']
        self.assertEqual(check['period'], {'start_date': '2026-10-03', 'end_date': '2026-12-31',
                                           'end_basis': 'model_anniversary'})
        self.assertEqual(check['year_to_date']['source_refs'], ['S2', 'S5'])
        for case in ('bear', 'base', 'bull'):
            row = check['scenarios'][case]
            first = result['scenarios'][case]['cashflows'][0]
            self.assertLess(first['counted_fraction'], .1)
            self.assertEqual(row['full_year_revenue'], first['revenue'])
            self.assertEqual(row['full_year_ebit'], first['ebit'])
            self.assertEqual(row['revenue'], first['revenue'] - 39_232_000_000)
            self.assertEqual(row['ebit'], first['ebit'] - 13_496_000_000)
            self.assertAlmostEqual(row['operating_margin'], row['ebit'] / row['revenue'])
        text = '\n'.join(decision_memo.remaining_year(result))
        self.assertIn('| Base | $51.4B | $16.2B | $12.2B | $2.7B | 22.2% |', text)
        self.assertIn('34.4% margin) [S2] [S5]', text)
        self.assertIn('2026-10-03', text)
        self.assertIn('valuation date', text)
        self.assertEqual([], quality.untraced_figures(text, quality.trace_pools([], (result,))))
        del p['reported_inputs']['operating_reference']['year_to_date']
        del result['remaining_year']
        self.assertEqual(result, valuation.evaluate(p))
        self.assertEqual([], decision_memo.remaining_year(result))

    def test_noncalendar_53_week_year_and_whole_year_discounting(self):
        p = interim_plan()
        del p['valuation_timing']
        p['valuation_date'] = '2026-07-15'
        reported = p['reported_inputs']
        reference = reported['operating_reference']
        for period in (p['input_dates']['revenue'], reported['input_dates']['revenue'], reference['period']):
            period.update(start_date='2024-09-29', end_date='2025-09-27')
        reference['year_to_date']['period'] = {'start_date': '2025-09-28', 'end_date': '2026-06-27'}
        p['forecast_periods'] = [{'year': 1, 'period_end': '2026-10-03', 'weeks': 53}]
        result = valuation.evaluate(p)
        self.assertEqual(result['remaining_year']['period'], {'start_date': '2026-06-28',
                         'end_date': '2026-10-03', 'end_basis': 'forecast_periods'})
        self.assertIn('full first year of cash flow', '\n'.join(decision_memo.remaining_year(result)))

    def test_sales_already_met_and_negative_remaining_ebit_are_visible(self):
        p = interim_plan()
        actual = p['reported_inputs']['operating_reference']['year_to_date']
        actual.update(revenue=1_050e6, operating_income=280e6)
        result = valuation.evaluate(p)
        rows = result['remaining_year']['scenarios']
        self.assertEqual(rows['bear']['revenue'], -30e6)
        self.assertEqual(rows['base']['revenue'], 0)
        for case in ('bear', 'base'):
            self.assertIsNone(rows[case]['operating_margin'])
        self.assertEqual(rows['bull']['ebit'], -10e6)
        self.assertAlmostEqual(rows['bull']['operating_margin'], -1 / 3)
        text = '\n'.join(decision_memo.remaining_year(result))
        self.assertEqual(text.count('n/a'), 2)
        self.assertIn('-33.3%', text)
        self.assertIn('meet or exceed', text)
        json.dumps(result, allow_nan=False)

    def test_zero_and_negative_reported_income_are_not_missing(self):
        p = interim_plan()
        for income in (0, -15e6):
            p['reported_inputs']['operating_reference']['year_to_date']['operating_income'] = income
            check = valuation.evaluate(p)['remaining_year']
            self.assertEqual(check['year_to_date']['operating_margin'], income / 750e6)
            self.assertEqual(check['scenarios']['base']['ebit'], 210e6 - income)

    def test_binary_rounding_on_equal_sales_cannot_create_an_implied_margin(self):
        p = interim_plan()
        p['scenarios']['base']['growth_rates'][0] = .07
        p['reported_inputs']['operating_reference']['year_to_date']['revenue'] = 1_070e6
        check = valuation.evaluate(p)['remaining_year']
        self.assertGreater(check['scenarios']['base']['full_year_revenue'], 1_070e6)
        self.assertEqual(check['scenarios']['base']['revenue'], 0)
        self.assertIsNone(check['scenarios']['base']['operating_margin'])

    def test_do_not_mix_periods_units_or_conflicted_evidence(self):
        for path, value in (
                ('input_dates.revenue.end_date', '2025-12-30'),
                ('reported_inputs.input_dates.revenue.start_date', '2025-01-03'),
                ('valuation_timing.anchor_date', '2026-01-01'),
                ('valuation_date', '2026-09-29'),
                ('forecast_periods', [{'year': 2, 'period_end': '2027-12-31'}]),
                ('forecast_periods', [{'period_start': '2026-02-01'}]),
                ('forecast_periods', [{'year': 1, 'period_end': '2026-12-30', 'weeks': 53}]),
                ('forecast_periods', [{'end_date': '2026-09-30'}]),
                ('reported_inputs.currency', 'CAD'),
                ('reported_inputs.actuals.revenue', 999e6),
                ('reference.currency', 'EUR'),
                ('reference.conflicts', ['Conflicting primary values for year-to-date operating income']),
                ('ytd.period.start_date', '2025-12-31'),
                ('ytd.period.start_date', '2026-07-01'),
                ('ytd.period.end_date', '2026-12-31'),
                ('ytd.period.end_date', '2025-08-15'),
                ('ytd.period', None),
                ('ytd.amount_unit', 'millions'),
                ('ytd.unit', 'iso4217:GBP'),
                ('ytd.source_refs', []),
                ('ytd.source_refs', ['S99']),
                ('ytd.operating_margin', .25),
                ('ytd.operating_income', None),
                ('ytd.operating_income', float('nan')),
                ('ytd.revenue', True),
                ('ytd.revenue', 0),
                ('ytd.revenue', -20)):
            with self.subTest(path=path, value=value):
                p = interim_plan()
                reference = p['reported_inputs']['operating_reference']
                roots = {'reference': reference, 'ytd': reference['year_to_date']}
                *parts, key = path.split('.')
                target = p
                for part in parts:
                    target = roots[part] if part in roots else target[part]
                target[key] = value
                self.assertNotIn('remaining_year', valuation.evaluate(p))
