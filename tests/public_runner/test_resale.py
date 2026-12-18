"""The exit price is a hypothesis. A constant quote multiple cannot promote a stock."""
import copy
import json
import math
import random
import unittest

from investmentideas import decision_link, resale, resale_review, return_attribution as audit
from tools import deliver_memos as delivery


def path(*, growth=2, adjustment=-10, enterprise=110, carry=1, issue_year=None):
    years = []
    for n in range(1,11):
        income = 10*growth-carry
        years.append(dict(opening=2, closing=2, income=income, investment=income-4, dividend=2,
                          sale=(enterprise+adjustment)/2, enterprise=enterprise, spend=0,
                          issued=int(n == issue_year), funding=0, interim=0, retained=0))
    return dict(quote=50, opening_nopat=10, adjustment=adjustment, carrying_cost=carry,
                years=years, horizon=5, hurdle=.09, margin_of_safety=.15)


class ResaleTests(unittest.TestCase):
    def test_required_mark_solves_for_both_the_hurdle_and_one_discount(self):
        for carry, assets in ((1,-10),(-2,12),(0,0)):
            for n in (5,10):
                args = dict(path(carry=carry,adjustment=assets),horizon=n)
                row = resale.compare(**args)
                self.assertAlmostEqual(row['unchanged']['sale'], (2*(100-assets)+assets)/2)
                self.assertAlmostEqual(row['growth_per_share']+row['repricing_per_share'],
                                       row['reference']['sale']-50)
                proceeds = (row['needed']*20+assets)/2
                pv = sum(2/1.09**i for i in range(1,n+1)) + proceeds/1.09**n
                self.assertAlmostEqual(.85*pv,50)
                outside = resale.compare(**args,outside_multiple=row['needed'])['outside']
                self.assertTrue(outside['clears'])
                self.assertAlmostEqual(outside['coverage'],1)

    def test_warning_is_two_sided_and_does_not_replace_the_reference(self):
        weak_sale = resale.compare(**path())
        rich_sale = resale.compare(**path(growth=1,enterprise=250))
        self.assertFalse(weak_sale['reference']['clears'])
        self.assertTrue(rich_sale['reference']['clears'])
        for row in (weak_sale,rich_sale):
            self.assertTrue(row['changes_test'])
            self.assertIn('safety test',resale_review.warning(row))
        neutral = resale.compare(**path(growth=1))
        self.assertFalse(neutral['changes_test'])
        self.assertEqual(neutral['repricing_per_share'],0)

    def test_unsupported_paths_are_never_silently_scaled(self):
        for k in ('issued','funding','spend','interim','retained','closing','opening','dividend','sale'):
            args = path()
            args['years'][3][k] += .02
            with self.subTest(k=k), self.assertRaises(ValueError):
                resale.compare(**args)
        for bad in (dict(quote=True),dict(quote=math.nan),dict(adjustment=100),
                    dict(opening_nopat=-1),dict(horizon=5.),dict(outside_multiple=0),
                    dict(margin_of_safety=1),dict(hurdle=-.1)):
            with self.assertRaises(ValueError):
                resale.compare(**dict(path(),**bad))
        self.assertTrue(resale.compare(**path(issue_year=6)))
        with self.assertRaises(ValueError):
            resale.compare(**dict(path(issue_year=6),horizon=10))

    @classmethod
    def setUpClass(cls):
        cls.plan,cls.result,_ = delivery.example('KO')
        draft = json.loads((delivery.FIXTURES/'decision/initiation-ko.json').read_text())
        owner = dict(draft['owner'],quote_date='2026-11-25',hurdle=.10,margin_of_safety=.15,currency='USD')
        link = decision_link.derive(cls.plan,cls.result,owner,draft['owner_model'])
        cls.record = dict(economic_link=link,owner=owner,owner_model=draft['owner_model'])

    def test_owner_gate_recomputes_even_with_a_forged_empty_report(self):
        plan = copy.deepcopy(self.plan)
        sources = delivery.load('KO','sources')
        plan['cost_path_reference'].pop('latest_run_rate')
        ref = plan['reported_inputs']['operating_reference']
        ref['lines']['operating_income']['value'] *= .5
        self.assertIsNone(resale_review.review(plan,self.result,self.record,sources))
        for history in (sources[1],sources[1]['data']):
            history['historical_baseline']['rows'][-1]['operating_income'] = ref['lines']['operating_income']['value']
        plan['reported_inputs']['operating_reference']['operating_margin'] *= .5
        original = copy.deepcopy(self.record)
        record = dict(self.record,decision_facts={'resale':None})
        issues = list(decision_link.issues(plan,self.result,record,sources))
        self.assertIn('resale dependence',dict(issues))
        self.assertEqual(original, self.record)
        self.assertNotIn('resale dependence', dict(decision_link.issues(self.plan,self.result,record,delivery.load('KO','sources'))))

    def test_missing_sources_cannot_silently_change_the_profit_basis(self):
        sources = delivery.load('KO','sources')
        for history in (sources[1],sources[1]['data']):
            del history['historical_baseline']['quarterly']['trailing_twelve_months']
        for register in (sources, [], sources[1:], sources + [sources[1]]):
            self.assertIsNone(resale_review.review(self.plan,self.result,self.record,register))
            issues = dict(decision_link.issues(self.plan,self.result,self.record,register))
            self.assertIn('resale evidence',issues)
        annual = copy.deepcopy(self.plan)
        annual['cost_path_reference'].pop('latest_run_rate')
        self.assertTrue(resale_review.review(annual,self.result,self.record,sources))
        for action in ('missing','future','scale','repeat','currency','start','filed'):
            altered = copy.deepcopy(sources)
            source = altered[1]
            if action == 'missing':
                source['id'] = 'S9999'
            elif action == 'future':
                source['data']['selection']['as_of'] = '2030-01-01'
            elif action == 'start':
                source['historical_baseline']['rows'][-1]['fiscal_year_start'] = '2025-01-13'
            elif action == 'filed':
                source['historical_baseline']['rows'][-1]['filing_date'] = '2027-02-01'
            elif action == 'scale':
                source['data']['historical_baseline']['rows'][-1]['operating_income'] *= 2
            elif action == 'repeat':
                altered.append(source)
            else:
                source['historical_baseline']['rows'][-1]['currency'] = 'CAD'
            with self.subTest(action=action):
                self.assertIsNone(resale_review.review(annual,self.result,self.record,altered))

    def test_absent_annual_accounts_or_unknown_latest_basis_requires_review(self):
        sources = delivery.load('KO','sources')
        for alt in (None, {}, {'basis':'unavailable'}, {'basis':'year_to_date'}):
            plan = copy.deepcopy(self.plan)
            plan['cost_path_reference']['latest_run_rate'] = alt
            self.assertIn('resale evidence',dict(decision_link.issues(plan,self.result,self.record,sources)))
        plan = copy.deepcopy(self.plan)
        plan['reported_inputs'].pop('operating_reference')
        self.assertIn('resale evidence',dict(decision_link.issues(plan,self.result,self.record,sources)))
        plan = copy.deepcopy(self.plan)
        ytd = plan['reported_inputs']['operating_reference']['year_to_date']
        plan['cost_path_reference']['latest_run_rate'] = dict(basis='year_to_date',period=ytd['period'])
        self.assertEqual('fiscal year',resale_review.review(plan,self.result,self.record,sources)['basis'])

    def test_each_unreconciled_sale_is_visible_even_if_the_other_horizon_works(self):
        for bad_year in (1, 6):
            record = copy.deepcopy(self.record)
            record['economic_link']['years'][bad_year-1]['enterprise'] *= .75
            sources = delivery.load('KO','sources')
            issues = dict(decision_link.issues(self.plan,self.result,record,sources))
            self.assertIn('resale reconciliation/10',issues)
            self.assertEqual('resale reconciliation/5' in issues,bad_year == 1)

    def test_required_operating_profit_reprices_to_the_exact_buffered_hurdle(self):
        for years in (5,10):
            for adjustment in (-10,0,45):
                args = dict(path(adjustment=adjustment), horizon=years)
                row = resale.compare(**args)
                rates = resale_review.profit_test(row)
                self.assertAlmostEqual(10*(1+rates['forecast'])**years,20)
                for key in ('reference','unchanged'):
                    profit = 10*(1+rates[key])**years
                    per_share = (profit*row[key]['multiple']+adjustment)/2
                    self.assertAlmostEqual(per_share,row['required_sale'])
        covered = resale_review.profit_test(dict(row,needed=0.))
        self.assertIsNone(covered['reference'])
        self.assertIsNone(covered['unchanged'])

    def test_conflicts_and_future_selections_cannot_justify_a_resale_mark(self):
        for action in ('future','duplicates','margin'):
            sources = delivery.load('KO','sources')
            get = lambda: resale_review.review(self.plan,self.result,self.record,sources)
            self.assertEqual(get()['basis'],'four quarters')
            source = sources[1]
            ttm = source['historical_baseline']['quarterly']['trailing_twelve_months']
            if action == 'future':
                source['data']['selection']['as_of'] = '2027-01-25'
            elif action == 'duplicates':
                ttm['revenue'] *= .5
            else:
                ttm['operating_margin'] = .14
                source['data']['historical_baseline']['quarterly']['trailing_twelve_months']['operating_margin'] = .14
            self.assertIsNone(get())
            self.assertIn('resale evidence',dict(decision_link.issues(self.plan,self.result,self.record,sources)))

    def test_terminal_research_capitalization_does_not_improve_a_flat_multiple_sale(self):
        sources = delivery.load('KO','sources')
        original = resale_review.review(self.plan,self.result,self.record,sources)['rows']
        record, result = copy.deepcopy(self.record), copy.deepcopy(self.result)
        base = result['scenarios']['base']
        self.assertEqual(len(base['cashflows']),10)
        base['terminal_rnd_net_investment'] = 1e9
        link = record['economic_link']
        stub = link['bridge']['stub']
        self.assertGreater(stub,0)
        for k in ('income','investment'):
            link['years'][9][k] += 1e9*stub
        rows = resale_review.review(self.plan,result,record,sources)['rows']
        self.assertEqual(len(rows),2)
        for a,b in zip(original,rows):
            self.assertAlmostEqual(a['unchanged']['sale'],b['unchanged']['sale'])

    def test_changed_trailing_scale_must_still_reconcile_to_year_to_date(self):
        sources = delivery.load('KO','sources')
        src = sources[1]
        del src['historical_baseline']
        q = src['data']['historical_baseline']['quarterly']
        for row in q['rows'][-4:] + [q['trailing_twelve_months']]:
            for key in ('revenue','operating_income'):
                row[key] *= .5
        self.assertIsNone(resale_review.review(self.plan,self.result,self.record,sources))

    def test_annual_and_trailing_operating_income_cannot_be_swapped_or_annualized(self):
        annual = copy.deepcopy(self.plan)
        annual['cost_path_reference'].pop('latest_run_rate')
        report = resale_review.review(annual,self.result,self.record,delivery.load('KO','sources'))
        self.assertEqual(report['basis'],'fiscal year')
        self.assertEqual([x['years'] for x in report['rows']],[5,10])
        plan = copy.deepcopy(self.plan)
        period = dict(start_date='2025-10-01',end_date='2026-09-30')
        plan['reported_inputs']['operating_reference'].pop('year_to_date',None)
        latest = dict(period=period, basis='trailing_twelve_months', operating_margin=.25,source_refs=['S1'])
        plan['cost_path_reference'] = dict(latest_run_rate=latest)
        dates = [('2025-10-01','2025-12-31'),('2026-01-01','2026-03-31'),
                 ('2026-04-01','2026-06-30'),('2026-07-01','2026-09-30')]
        rows = [dict(period_start=a,period_end=b,operating_income=3e9,revenue=12e9) for a,b in dates]
        ttm = dict(period=period,operating_margin=.25,quarters=4,revenue=48e9,operating_income=12e9)
        history = dict(quarterly=dict(currency='USD',trailing_twelve_months=ttm,rows=rows))
        sources = [dict(id='S1',historical_baseline=history,kind='sec_facts',
                        data=dict(selection=dict(as_of='2026-11-25')))]
        self.assertEqual(resale_review.review(plan,self.result,self.record,sources)['profit'],12e9)
        for k,v in [('period_start','2025-12-30'),('operating_income',0),('revenue',2e9)]:
            row = rows[1].copy()
            rows[1][k] = v
            self.assertIsNone(resale_review.review(plan,self.result,self.record,sources))
            rows[1] = row
        plan['valuation_date'] = '2026-08-01'
        self.assertIsNone(resale_review.review(plan,self.result,self.record,sources))
        plan['reported_inputs']['operating_reference']['currency'] = 'CAD'
        self.assertIsNone(resale_review.review(plan,self.result,self.record))


class AttributionTests(unittest.TestCase):
    def test_reconciles_original_share_and_sale_error(self):
        args = dict(quote=50,entry=51,exit_price=75,net_wealth=83,sales=100,profit=10,shares=2,
                    adjustment=-10,end_sales=150,end_profit=18,end_shares=1.8,end_adjustment=-5)
        row = audit.reconcile(**args,forecast=resale.compare(**path()))
        self.assertEqual(row['gain'],32)
        self.assertEqual(row['sale_miss'],25)
        for k,v in dict(execution=-1, sales=27.5, margin=16.5, share_count=7.5, balance=2.5,
                        multiple=-29, distributions_and_costs=8).items():
            self.assertAlmostEqual(row['terms'][k],v)
        self.assertAlmostEqual(row['sale_effects']['operating_surprise'],-11)
        self.assertAlmostEqual(row['sale_effects']['reverse_forecast_repricing'],55)
        for k in ('end_adjustment','end_shares'):
            partial = audit.reconcile(**dict(args,**{k:None}))['terms']
            self.assertNotIn('multiple',partial)
            self.assertIn('unallocated_residual',partial)
        with self.assertRaises(ValueError):
            audit.reconcile(**dict(args,end_profit=None))
        with self.assertRaises(ValueError):
            audit.reconcile(**dict(args,quote=49),forecast=resale.compare(**path()))

    def test_randomized_reconciliations_and_split_invariance(self):
        rng = random.Random(4711)
        for _ in range(200):
            inputs = dict(quote=50,entry=48,exit_price=rng.uniform(1,200),net_wealth=rng.uniform(1,200),
                          sales=100,profit=10,shares=2,adjustment=rng.uniform(-20,20),
                          end_sales=rng.uniform(1,300),end_profit=rng.uniform(-2,30),
                          end_adjustment=rng.uniform(-10,10),end_shares=rng.uniform(.5,8))
            orig = audit.reconcile(**inputs)['terms']
            for k in ('quote','entry','exit_price','net_wealth'):
                inputs[k] /= 4
            for k in ('shares','end_shares'):
                inputs[k] *= 4
            split = audit.reconcile(**inputs)['terms']
            for k, value in orig.items():
                self.assertAlmostEqual(value,4*split[k])

    def test_expense_ratio_can_improve_with_no_productivity_change(self):
        a = audit.price_threshold(sales_before=100,sales_after=110,expense_before=25,expense_after=25)
        self.assertAlmostEqual(a['current_sales_fraction'],10/110)
        years = ['2023','2024']
        line = dict(dates={k:k+'-12-31' for k in years}, sources=['S1'], basis_breaks=[],
                    unit='fraction',filings={k:dict(revenue='A',gross_profit='A',operating_income='A') for k in years})
        data = dict(gross_margin=dict(line,values=dict.fromkeys(years,.50)),
                    operating_margin=dict(line,values={'2023':.25,'2024':.50-25/110}))
        result = audit.expense_test(data,'2024-12-31')
        self.assertAlmostEqual(result['fraction'],10/110)
        self.assertIn('9.09%',audit.expense_text(result))
        self.assertIsNone(audit.expense_test(data,'2025-12-31'))
        data['operating_margin']['basis_breaks'] = [2024]
        self.assertIsNone(audit.expense_test(data,'2024-12-31'))
        data['operating_margin']['basis_breaks'] = []
        data['gross_margin']['filings']['2023']['gross_profit'] = 'restatement'
        self.assertIsNone(audit.expense_test(data,'2024-12-31'))
