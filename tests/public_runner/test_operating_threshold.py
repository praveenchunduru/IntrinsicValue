"""A review trigger must separate two forecasts before it can distinguish them."""
import copy
import unittest

from investmentideas import valuation, pipeline, memo_style, research_inputs
from tests.public_runner.test_market_consistency import plan


class OperatingSignal(unittest.TestCase):
    def setUp(self):
        self.p = plan()
        self.p['counterfactuals'] = {'cost': {'ebit_margins': [.2]*2 + [.23]*8}}
        self.spec = dict(year=3, metric='ebit_margin', comparison='ge', value=.22)
        self.row = dict(name='margin', threshold=self.spec, observation='Reported operating margin',
                        source_refs=['S1'], counterfactual='cost', direction='raises_value',
                        review_by='2029-02-20')
        self.p['monitoring'] = [self.row]

    def threshold(self):
        return valuation.evaluate(self.p)['monitoring'][0]['threshold']

    def test_both_predictions_survive_render_and_input_stays_immutable(self):
        original = copy.deepcopy(self.p)
        result = valuation.evaluate(self.p)
        self.assertEqual(self.p, original)
        expected = 'Year ending 2028-12-31 operating margin at least 22.00% (base 20.00%, linked case 23.00%)'
        self.assertEqual(self.threshold(), expected)
        lines, _ = pipeline._monitoring_parts(result, memo_style.Style('USD'))
        self.assertIn(expected, '\n'.join(lines))
        original.pop('monitoring')
        self.assertEqual(result['scenarios'], valuation.evaluate(original)['scenarios'])

    def test_shared_sales_and_premature_margin_do_not_explain_later_disagreement(self):
        for spec in (dict(metric='revenue', value=1000), dict(metric='revenue_growth', value=.04),
                     dict(year=2), dict(value=.18), dict(value=.25), dict(comparison='le')):
            with self.subTest(spec=spec), self.assertRaisesRegex(ValueError, 'distinguish'):
                self.row['threshold'] = dict(self.spec, **spec)
                self.threshold()

    def test_upside_and_downside_inclusive_and_strict(self):
        self.spec.update(value=.23)
        self.assertIn('at least 23.00%', self.threshold())
        self.spec.update(comparison='gt')
        with self.assertRaisesRegex(ValueError, 'distinguish'):
            self.threshold()
        self.p['counterfactuals']['cost']['ebit_margins'] = [.2]*2 + [.16]*8
        self.row.update(direction='lowers_value')
        self.spec.update(comparison='le', value=.16)
        self.assertIn('at most 16.00%', self.threshold())
        self.spec.update(comparison='lt', value=.2)
        self.assertIn('below 20.00%', self.threshold())

    def test_unreadable_boundary_is_rejected(self):
        self.p['counterfactuals']['cost']['ebit_margins'][2] = .22000001
        self.spec.update(comparison='gt')
        with self.assertRaisesRegex(ValueError, 'displayed precision'):
            self.threshold()
        self.spec.update(value=.201234)
        with self.assertRaisesRegex(ValueError, 'displayed precision'):
            self.threshold()

    def test_revenue_growth_and_whole_currency_at_the_correct_horizon(self):
        self.p['counterfactuals']['cost'] = {'growth_rates': [.06, .06] + [.10]*8}
        self.spec.update(metric='revenue', value=1200)
        self.assertIn('$1,200.00', self.threshold())
        self.spec.update(metric='revenue_growth', value=.08)
        self.assertIn('base 6.00%, linked case 10.00%', self.threshold())
        self.row['review_by'] = '2028-12-31'
        with self.assertRaisesRegex(ValueError, 'period closes'):
            self.threshold()
        self.row['review_by'] = '2029-01-01'
        self.p.pop('valuation_timing')
        with self.assertRaisesRegex(ValueError, 'anchored'):
            self.threshold()

    def test_three_year_incremental_return_requires_prior_profit_and_real_investment(self):
        self.spec.update(metric='incremental_return_3y', value=.4)
        with self.assertRaisesRegex(ValueError, 'four forecast'):
            self.threshold()
        self.spec.update(year=4)
        self.row['review_by'] = '2030-03-01'
        sales = 1.06**3
        alt = (sales*.23 - .2)*.8/(.5*(sales-1))
        self.assertIn(f'base 32.00%, linked case {alt:.2%}', self.threshold())
        self.p['scenarios']['base']['growth_rates'] = [0]*4 + [.06]*6
        with self.assertRaisesRegex(ValueError, 'positive cumulative'):
            self.threshold()

    def test_malformed_specs_and_zero_effect_cannot_claim_an_upside(self):
        for change in (dict(value=True), dict(value=float('nan')), dict(year=True), dict(year=0),
                       dict(year=11), dict(year=3.0), dict(metric=[]), dict(comparison={}),
                       dict(forecast=.21), dict(metric='cash'), dict(comparison='>')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.row['threshold'] = dict(self.spec, **change)
                self.threshold()
        self.row['threshold'] = 'Outside evidence on customer orders'
        self.assertEqual(self.threshold(), self.row['threshold'])
        with self.assertRaisesRegex(ValueError, 'linked case'):
            valuation._monitoring(self.p, {'cost': {'per_share_value': 10.}}, 10.)


    def test_53_weeks_and_same_day_annual_anchor(self):
        self.p['forecast_periods'] = [dict(year=1, period_end='2027-01-06', weeks=53)]
        self.p['counterfactuals']['cost']['ebit_margins'] = [.23]*10
        self.spec.update(year=1)
        self.row.update(review_by='2027-01-01')
        with self.assertRaisesRegex(ValueError, 'period closes'):
            self.threshold()
        self.row.update(review_by='2027-03-10')
        self.assertIn('2027-01-06', self.threshold())
        self.row.update(review_by='20270310')
        with self.assertRaises(ValueError):
            self.threshold()
        self.row.update(review_by='2027-04-10')
        self.p.pop('forecast_periods')
        self.p.pop('valuation_timing')
        self.p['input_dates'] = dict(revenue=dict(end_date='2026-03-31'), net_debt=dict(instant='2026-03-31'))
        self.assertIn('2027-03-31', self.threshold())

    def test_cannot_monitor_synthetic_steady_state(self):
        p = plan(3)
        p['counterfactuals'] = {'cost': {'ebit_margins': [.23]*3}}
        self.spec.update(year=4, metric='incremental_return_3y')
        p['monitoring'] = [dict(self.row, review_by='2030-06-30')]
        with self.assertRaisesRegex(ValueError, 'explicit forecast'):
            valuation.evaluate(p)

    def test_report_rounding_preserves_close_sales_thresholds(self):
        self.p['actuals']['revenue'] = 50e9
        self.p['scenarios']['base']['growth_rates'][0] = .02018
        self.p['counterfactuals']['cost'] = {'growth_rates': [.02022] + [.06]*9}
        self.spec.update(year=1, metric='revenue', value=51.01e9)
        text = self.threshold()
        self.assertIn('$51,009,000,000.00', text)
        self.assertIn('$51,011,000,000.00', text)
        self.assertEqual(memo_style.compact(text), text)
        self.assertIn(text, pipeline.computed_summary(self.p, valuation.evaluate(self.p)))

    def test_rounding_and_names_cannot_turn_identical_outcomes_into_evidence(self):
        self.p['counterfactuals']['cost']['ebit_margins'][2] = .22005
        self.spec.update(comparison='gt')
        self.assertIn('linked case 22.01%', self.threshold())
        self.p['monitoring'].append(dict(self.row, threshold='Other test'))
        with self.assertRaisesRegex(ValueError, 'unique name'):
            self.threshold()

    def test_unusable_dates_do_not_break_the_rest_of_the_forecast(self):
        # A malformed top-level register also invalidates market-rate calibration.
        with self.assertRaisesRegex(ValueError, 'input_dates'):
            valuation.evaluate(dict(self.p, input_dates=['bad']))
        quarter = dict(revenue=dict(start_date='2025-10-01', end_date='2025-12-31'))
        for dates in (quarter, dict(revenue='2025-12-31'), dict(net_debt='2025-12-31')):
            with self.subTest(dates=dates):
                result, omitted = pipeline._omit_invalid_optional_sections(
                    dict(self.p, input_dates=dates), valuation.evaluate)
                self.assertIn('monitoring', omitted)
                self.assertIn('cost', result['counterfactuals'])

    def test_date_and_cutoff_are_explained_by_findings_not_claimed_as_filed_facts(self):
        result = valuation.evaluate(self.p)
        trace = research_inputs.trace(self.p, result, [{'id': 'S1'}])
        for field, value in [('year', 3), ('value', .22)]:
            self.assertEqual(trace['inputs']['/monitoring/0/threshold/' + field],
                             dict(value=value, kind='assumption', sources=['S1']))
        self.assertEqual(self.spec['value'], .22)
