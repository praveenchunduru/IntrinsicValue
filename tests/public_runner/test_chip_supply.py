"""Offline AI accelerator example. All disclosures and operating shocks are fictional."""
import unittest

from investmentideas import supply_chain, valuation
from tests.public_runner.test_valuation import plan


class ChipSupplyTests(unittest.TestCase):
    def setUp(self):
        self.plan = plan()
        self.plan.update(
            valuation_date='2026-10-05', market_price=17,
            input_dates={'market_price': {'observed_at': '2026-10-05'}},
            counterfactuals={
                'qualification': {'ebit_margins': [.20, .1975, .20, .20, .20]},
                'small_premium': {'ebit_margins': [.20, .1999, .20, .20, .20]},
                'reservation': {'sales_to_capital': [1.6, 2, 2, 2, 2]},
                'cancellations': {'growth_rates': [-.01, .05, .05, .05, .05],
                                  'sales_to_capital': [1.6, 2, 2, 2, 2]},
            })
        self.result = valuation.evaluate(self.plan)
        self.base = self.result['scenarios']['base']
        self.cases = self.result['counterfactuals']
        self.source = dict(
            id='S1', kind='issuer_event', source_tier='issuer_primary',
            data=dict(published_on='2026-09-30', excerpts=[dict(text=(
                'Both AI accelerator assemblers use the Delta packaging line for HBM bonding. '
                'Qualifying another line takes 15 months. We owe $6.25 million next year to '
                'reserve backup capacity even if cloud customers cancel before acceptance. '
                'We retain unaccepted units.'))]))
        self.record = dict(
            materiality='material', source='S1', anchor='the Delta packaging line for HBM bonding',
            dependency='The Delta line bonds HBM for both AI accelerator assemblers [S1].',
            concentration='A Delta outage stops both assemblers at the same packaging step [S1].',
            substitution='A backup line takes 15 months to qualify and may charge a premium [S1].',
            funding='The designer owes $6.25 million for reserved capacity even after cancellations [S1].',
            demand='Cloud buyers can cancel duplicate orders before acceptance, leaving chips with the designer [S1].',
            indicator='Revisit if reported inventory exceeds 90 days of sales.',
            review_by='2027-03-01', case='reservation', driver='sales_to_capital',
            impact='Treat the $6.25 million reservation as extra capital tied up in year one [S1].')

    def review(self, **changes):
        return supply_chain.review(self.plan, self.result, [self.source], dict(self.record, **changes))

    def check_loss(self, out, name, year, before, after, cash_loss):
        self.assertEqual(out['issues'], [])
        effect = out['effect']
        self.assertEqual((effect['case'], effect['year']), (name, year))
        self.assertEqual((effect['before'], effect['after']), (before, after))
        case = self.cases[name]
        self.assertEqual(effect['fcff_before'], self.base['cashflows'][year - 1]['fcff'])
        self.assertEqual(effect['fcff_after'], case['cashflows'][year - 1]['fcff'])
        self.assertAlmostEqual(effect['fcff_before'] - effect['fcff_after'], cash_loss)
        # Each isolated shock lasts one year. Independently discount the entire loss.
        self.assertEqual(case['pv_terminal_value'], self.base['pv_terminal_value'])
        self.assertEqual(effect['per_share_value'], case['per_share_value'])
        self.assertEqual(effect['delta'], case['per_share_value'] - self.base['per_share_value'])
        self.assertAlmostEqual(effect['delta'], -cash_loss / 1.10**year / 100_000_000)

    def test_qualification_premium_hits_after_tax_margin_only_in_year_two(self):
        for name, premium, margin in [('qualification', .0025, .1975), ('small_premium', .0001, .1999)]:
            with self.subTest(name=name):
                out = self.review(case=name, driver='ebit_margin', impact=(
                    f'After the 15-month delay [S1], assume a backup premium of {premium:.2%} of year-two sales.'))
                self.check_loss(out, name, 2, .20, margin, 1_102_500_000 * premium * (1 - .25))
                self.assertEqual(self.cases[name]['cashflows'][1]['net_reinvestment'],
                                 self.base['cashflows'][1]['net_reinvestment'])
                self.assertIn(f'{margin:.2%}', out['markdown'])
                if name=='small_premium':
                    self.assertIn('less than $0.01 below base',out['markdown'])
                    self.assertIn('falls by $82,',out['markdown'])
                    self.assertNotIn('-$0.00',out['markdown'])

    def test_reservation_increases_reinvestment_once_without_cutting_profit(self):
        self.assertIn(self.record['anchor'], supply_chain.context([self.source], self.plan['valuation_date']))
        out = self.review()
        # $50m incremental sales require $31.25m instead of $25m of new capital.
        self.check_loss(out, 'reservation', 1, 2, 1.6, 6_250_000)
        first = self.cases['reservation']['cashflows'][0]
        self.assertEqual(first['net_reinvestment'], 31_250_000)
        self.assertEqual(first['nopat'], self.base['cashflows'][0]['nopat'])
        for field in ('concentration', 'substitution', 'funding', 'demand'):
            self.assertIn(self.record[field], out['markdown'])

    def test_cancellations_release_capital_so_only_the_sales_shock_qualifies(self):
        impact = 'Assume cancelled orders cut year-one sales by 1% despite the reservation [S1].'
        out = self.review(case='cancellations', driver='revenue_growth', impact=impact)
        self.assertEqual(out['issues'], [])
        self.assertLess(out['effect']['delta'], 0)
        self.assertLess(self.cases['cancellations']['cashflows'][0]['net_reinvestment'], 0)
        self.assertGreater(out['effect']['fcff_after'], out['effect']['fcff_before'])
        excluded = self.review(case='cancellations', impact=impact)
        self.assertTrue(excluded['issues'])
        self.assertIsNone(excluded['effect'])

    def test_low_exposure_requires_a_bound_even_for_an_approved_alternate(self):
        self.source['data']['excerpts'] = [dict(text=(
            'Two independent, approved suppliers can substitute accelerator tray clips immediately. '
            'The maximum switching charge is 0.02% of annual sales. We pay on delivery '
            'and may return unused clips for full credit.'))]
        self.record = dict(self.record, materiality='low',
                           anchor='suppliers can substitute accelerator tray clips immediately',
                           dependency='Two suppliers provide interchangeable accelerator tray clips [S1].',
                           concentration='The two clip suppliers operate independently [S1].',
                           substitution='An approved alternate can supply replacement clips immediately [S1].',
                           funding='The assembler pays for clips on delivery [S1].',
                           demand='Cancelled builds allow unused clips to be returned for credit [S1].',
                           impact='Switching costs at most 0.02% of annual sales [S1].',
                           indicator='Revisit if the published fee cap rises above 0.02% of sales.')
        del self.record['case'], self.record['driver']
        out = self.review()
        self.assertEqual(out['issues'], [])
        self.assertIsNone(out['effect'])
        self.assertIn('0.02%', out['markdown'])
        self.assertTrue(self.review(impact='The switch affects only HBM3E trays [S1].')['issues'])
        self.assertTrue(self.review(case='reservation', driver='sales_to_capital')['issues'])
