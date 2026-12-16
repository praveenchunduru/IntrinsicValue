"""Synthetic shareholder receipts. Keep the forecast and probability model fixed."""
import copy
import json
import math
import unittest

from investmentideas.owner_evidence import build_owner_evidence
from investmentideas.owner_risk import analyze
from tests.public_runner.test_owner_evidence import example


def record(weights=(.25, .5, .25), *, dividends=10, sale=100, margin=.15):
    plan, result, inputs = example(weights)
    inputs['margin_of_safety'] = margin
    inputs['paths']['base'] = dict(dividends=dividends, exit_price={'5':sale, '10':sale},
                                   basis='Distributions are annual and the sale is ex-dividend [S1].')
    built = build_owner_evidence(plan, result, inputs, source_ids={'S1','S2'})
    assert built['status']=='computed', built['gaps']
    return plan, result, built['owner']


def path(owner, horizon='5', name='base'):
    return next(row for row in owner[horizon]['scenarios'] if row['name']==name)


class OwnerRiskTests(unittest.TestCase):
    def test_complete_wipeout_included_without_netting_against_winners(self):
        args=record()
        original=copy.deepcopy(args)
        risk=analyze(*args)
        self.assertEqual(args,original)
        self.assertEqual(risk['status'],'computed')
        self.assertEqual(risk['gaps'],[])
        for key in ('5','10'):
            h=risk['horizons'][key]
            self.assertEqual(h['worst_case'],'bear')
            self.assertEqual(h['worst_nominal_loss'],100)
            self.assertEqual(h['probability_of_nominal_loss'],.25)
            self.assertEqual(h['probability_below_hurdle'],.25)
            self.assertEqual(h['weighted_nominal_loss'],25)
            self.assertEqual(h['mean_loss_given_nominal_loss'],100)
            self.assertEqual(h['weighted_hurdle_shortfall_pv'],25)
            self.assertEqual(h['cases']['bear']['joint_cut_to_half_principal'],0)
            self.assertIsNone(h['cases']['bear']['exit_haircut_to_break_even'])
            self.assertEqual(h['cases']['base']['hurdle_shortfall_pv'],0)
        self.assertEqual(risk['horizons']['5']['sale_date'],'2029-02-28')
        self.assertEqual(risk['horizons']['10']['sale_date'],'2034-02-28')
        self.assertIn('€100.00',risk['markdown'])
        self.assertIn('illustrative reverse stress',risk['markdown'])
        json.dumps(risk,allow_nan=False)

    def test_recovering_principal_can_still_miss_the_alternative(self):
        report=analyze(*record(dividends=0, sale=110))
        for n in (5,10):
            h=report['horizons'][str(n)]
            self.assertEqual(h['probability_of_nominal_loss'],.25)
            self.assertEqual(h['probability_below_hurdle'],.75)
            self.assertEqual(h['probability_recovers_but_misses_hurdle'],.50)
            row=h['cases']['base']
            self.assertEqual(row['nominal_loss'],0)
            expected_gap=100-110/(1.10**n)
            self.assertAlmostEqual(row['hurdle_shortfall_pv'],expected_gap)
            self.assertAlmostEqual(h['weighted_hurdle_shortfall_pv'],25+.5*expected_gap)
            self.assertAlmostEqual(row['exit_haircut_to_break_even'],1-100/110)

    def test_payout_timing_changes_opportunity_cost_even_at_identical_nominal_loss(self):
        early=analyze(*record(dividends=[45]+[0]*9,sale=50))['horizons']['5']['cases']['base']
        late=analyze(*record(dividends=[0]*4+[45]+[0]*5,sale=50))['horizons']['5']['cases']['base']
        self.assertEqual(early['nominal_loss'],5)
        self.assertEqual(late['nominal_loss'],5)
        self.assertLess(early['hurdle_shortfall_pv'],late['hurdle_shortfall_pv'])
        self.assertAlmostEqual(early['hurdle_shortfall_pv'],100-45/1.1-50/1.1**5)

    def test_multiple_losing_paths_have_conditional_severity(self):
        h=analyze(*record(dividends=0,sale=80))['horizons']['10']
        self.assertEqual(h['weighted_nominal_loss'],35)
        self.assertAlmostEqual(h['mean_loss_given_nominal_loss'],35/.75)
        self.assertEqual(h['cases']['base']['nominal_loss_fraction'],.2)
        self.assertIsNone(h['cases']['base']['exit_haircut_to_break_even'])

    def test_zero_weight_risk_retained_without_manufacturing_odds(self):
        risk=analyze(*record((0,1,0)))
        for h in risk['horizons'].values():
            self.assertIsNone(h['probability_of_nominal_loss'])
            self.assertIsNone(h['probability_below_hurdle'])
            self.assertIsNone(h['weighted_nominal_loss'])
            self.assertIsNone(h['weighted_hurdle_shortfall_pv'])
            self.assertEqual(h['worst_case'],'bear')
            self.assertIn('unweighted stress',risk['markdown'])
        h=analyze(*record((0,.75,.25)))['horizons']['5']
        self.assertEqual(h['probability_of_nominal_loss'],0)
        self.assertEqual(h['weighted_nominal_loss'],0)
        self.assertIsNone(h['mean_loss_given_nominal_loss'])
        self.assertEqual(h['worst_nominal_loss'],100)

    def test_reverse_stress_recomputes_from_unbuffered_receipts(self):
        original=analyze(*record(margin=0))
        plan,result,owner=record(margin=.75)
        result['scenarios']['base'].update(per_share_value=10000, cashflows=[{'fcff':90000}],
                                           enterprise_value=2_000_000)
        self.assertEqual(analyze(plan,result,owner),original)
        for h in original['horizons'].values():
            for name in ('base','bull'):
                c=h['cases'][name]
                loss_sale=c['exit_price']*(1-c['exit_haircut_to_break_even'])
                self.assertAlmostEqual(loss_sale,c['sale_to_recover_principal'])
                self.assertAlmostEqual(loss_sale+c['dividends'],100)
                self.assertAlmostEqual((c['exit_price']+c['dividends'])*(1-c['joint_cut_to_half_principal']),50)
        h=analyze(*record(dividends=25,sale=0))['horizons']['5']
        self.assertIsNone(h['cases']['base']['exit_haircut_to_break_even'])
        self.assertEqual(h['cases']['base']['sale_to_recover_principal'],0)
        self.assertEqual(h['cases']['base']['nominal_loss'],0)

    def test_nominal_threshold_and_complete_loss_have_no_divide_by_zero(self):
        h=analyze(*record(dividends=10,sale=50))['horizons']['5']
        self.assertEqual(h['cases']['base']['exit_haircut_to_break_even'],0)
        self.assertEqual(h['cases']['base']['nominal_loss'],0)
        self.assertEqual(h['cases']['bear']['nominal_receipts'],0)
        self.assertEqual(h['cases']['bear']['nominal_loss_fraction'],1)
        risk=analyze(*record(dividends=10,sale=49.99999))
        h=risk['horizons']['5']
        self.assertGreater(h['cases']['base']['nominal_loss'],0)
        self.assertIn('under €0.01',risk['markdown'])
        risk=analyze(*record((.000001, .999999, 0)))
        self.assertIn('under 0.01%',risk['markdown'])
        self.assertIn('over 99.99%',risk['markdown'])

    def test_reject_cross_horizon_change_even_if_aggregate_cash_flow_is_identical(self):
        plan,result,owner=record()
        path(owner,'10')['dividends'][0]-=1
        path(owner,'10','bear')['dividends'][0]+=2
        report=analyze(plan,result,owner)
        self.assertEqual(report['status'],'incomplete')
        self.assertIn('first five dividends',report['markdown'])

    def test_reweighting_that_still_sums_to_one_invalidates_the_risk_section(self):
        plan,result,_=record((0,1,0))
        risk=analyze(plan,result,record((0,0,1))[2])
        self.assertEqual(risk['status'],'incomplete')
        self.assertFalse(risk['horizons'])

    def test_missing_or_inconsistent_records_fail_closed(self):
        self.assertEqual(analyze(None,None,None)['status'],'incomplete')
        for mutate in (
            lambda p,r,o: p.update(market_price=0),
            lambda p,r,o: p.update(family='insurance'),
            lambda p,r,o: r.update(currency='USD'),
            lambda p,r,o: r.update(effective_valuation_date='2024-02-28'),
            lambda p,r,o: r.update(effective_valuation_date='2024-04-01'),
            lambda p,r,o: (r.update(ticker='X'),p.update(ticker='Y')),
            lambda p,r,o: r['scenarios']['base'].update(probability=.499),
            lambda p,r,o: o.update(quote_date='2024-01-01'),
            lambda p,r,o: o.update(valuation_date='2024-02-29'),
            lambda p,r,o: o.update(market_price=85),
            lambda p,r,o: o.update(hurdle=True),
            lambda p,r,o: o.update(hurdle=math.inf),
            lambda p,r,o: o.update(margin_of_safety=.1),
            lambda p,r,o: o['path_basis'].pop('bear'),
            lambda p,r,o: o['10'].update(sale_date='2034-03-01'),
            lambda p,r,o: o['5'].update(irr=math.nan),
            lambda p,r,o: o['5'].update(entry_ceiling=70),
            lambda p,r,o: o['10'].update(buffered_entry=20),
            lambda p,r,o: path(o).update(exit_price=1000),
            lambda p,r,o: path(o).update(exit_price=-1),
            lambda p,r,o: path(o).update(exit_price=math.inf),
            lambda p,r,o: path(o).update(buybacks=1000),
            lambda p,r,o: path(o).update(dividends=[10]*10),
            lambda p,r,o: path(o).update(dividends=[1e308]*5),
            lambda p,r,o: path(o).update(probability=True),
            lambda p,r,o: path(o).update(name='bear'),
            lambda p,r,o: o['5']['scenarios'].pop(0)):
            with self.subTest(mutate=mutate):
                args=record()
                mutate(*args)
                report=analyze(*args)
                self.assertEqual(report['status'],'incomplete')
                self.assertTrue(report['gaps'])
                self.assertFalse(report['horizons'])
                json.dumps(report,allow_nan=False)
