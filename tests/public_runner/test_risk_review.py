"""Frozen model, fictional exposures. Nothing in this test is an issuer claim."""
from copy import deepcopy
from datetime import date, timedelta
import math
import unittest

from investmentideas import risk_review, valuation
from tools import deliver_memos


def risk():
    return dict(
        cases=[
            dict(case='recurring_charges_margin', kind='governance',
                 mechanism='Executive targets exclude recurring restructuring charges [S4].',
                 indicator='Restructuring payments exceed 3% of sales in the annual cash flow statement.',
                 review_by='2027-05-01', response='The board can restore cash charges to incentive earnings.',
                 cost='Fewer closures would delay savings in the smallest warehouses.',
                 impairment='recoverable', recovery='Savings would return after the final factory closure.'),
            dict(case='bear', kind='operating',
                 mechanism='Wholesalers can reject price increases on lost volume [S5].',
                 indicator='Domestic cases reported in the next annual release fall more than 4%.',
                 review_by='2027-03-01', response='The company can pay more promotional allowances.',
                 cost='The allowance reduces receipts per unit sold.',
                 impairment='permanent', recovery='Rivals can keep the vacated shelf space under exclusive contracts.')],
        joint=dict(case='bear', mechanism='Lower volume leaves less gross profit to spread over fixed costs [S4].',
                   overlap='Route overhead already depresses operating margins and should be counted only there.'),
        funding=dict(liquidity='The issuer has $3 billion of unrestricted cash [S5].',
                     maturities='Principal of $1 billion comes due in the next twelve months [S4].',
                     refinancing='A new facility would tighten leverage covenants and constrain payouts [S4].'),
        limits='The credit agreement does not disclose supplier collateral calls during a downgrade.')


class FilingCoverageTests(unittest.TestCase):
    cutoff = date(2022, 8, 1)

    def filing(self, sid, form, age, lag=30):
        period = self.cutoff - timedelta(days=age)
        metadata = dict(ticker='KO', form=form, reportDate=period.isoformat(),
                        filingDate=(period + timedelta(days=lag)).isoformat())
        return dict(id=sid, kind='sec_filing', source_tier='regulatory_primary', data=dict(metadata=metadata))

    def issues(self, *sources):
        primary = risk_review._primary(sources, self.cutoff)[1]
        plan = {'ticker': 'KO', 'valuation_date': self.cutoff.isoformat()}
        return [key for key, _ in risk_review.filing_issues(plan, sources, primary)]

    def test_another_registrants_filing_cannot_fill_a_coverage_gap(self):
        import json
        ko = [s for s in json.loads(deliver_memos.public_register('KO')) if s['id'] != 'S5']
        apple = next(s for s in json.loads(deliver_memos.public_register('AAPL')) if s['id']=='S4')
        plan = deliver_memos.load('KO','assumptions')
        records = ko + [dict(apple,id='S999')]
        primary = risk_review._primary(records,plan['valuation_date'])[1]
        self.assertIn('S999',primary)
        self.assertEqual(['interim filing'], [key for key,_ in risk_review.filing_issues(plan,records,primary)])
        annual = self.filing('S1','10-K',90)
        annual['data']['metadata']['cik'] = '0000021344'
        self.assertFalse(self.issues(annual))
        annual['url'] = 'https://www.sec.gov/Archives/edgar/data/320193/example'
        self.assertEqual(['annual filing'],self.issues(annual))
        annual.pop('url')
        annual['data']['metadata'].pop('ticker')
        annual['data']['metadata'].pop('cik')
        self.assertEqual(['annual filing'],self.issues(annual))

    def test_annual_and_interim_windows_use_the_valuation_date(self):
        annual = self.filing('S1', '10-K', 460)
        interim = self.filing('S2', '10-Q', 150)
        self.assertFalse(self.issues(annual, interim))
        self.assertEqual(self.issues(annual, self.filing('S2', '10-Q', 151)), ['interim filing'])
        self.assertEqual(self.issues(annual, self.filing('S2', '8-K', 45)), ['interim filing'])
        self.assertEqual(self.issues(self.filing('S1', '10-K', 461), interim), ['annual filing'])
        self.assertFalse(self.issues(self.filing('S1', '10-K', 150)))
        for form in ('20-F', '40-F'):
            self.assertFalse(self.issues(self.filing('S1', form, 460)))

    def test_old_records_are_usable_for_history_and_cannot_refresh_the_annual_period(self):
        history = self.filing('S1', '10-K', 5000)
        self.assertIn('S1', risk_review._primary([history], self.cutoff)[1])
        self.assertEqual(self.issues(history, self.filing('S2', '10-Q', 60)), ['annual filing'])
        self.assertFalse(self.issues(history, self.filing('S3', '10-K', 90)))
        for bad in [self.filing('S2', '10-K', 5000, 4999), self.filing('S2', '10-K', 40, -1),
                    self.filing('S2', '10-K', 40, 41), dict(self.filing('S2', '10-K', 40), source_tier='secondary')]:
            self.assertEqual(self.issues(history, bad), ['annual filing'])
        self.assertEqual(self.issues(), ['annual filing'])


class RiskReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan, cls.result, _ = deliver_memos.example('KO')
        cls.sources = deliver_memos.load('KO', 'sources')

    def check(self, record, *, plan=None, result=None, sources=None):
        return risk_review.review(plan or self.plan, result or self.result,
                                  self.sources if sources is None else sources, record)

    def test_conditional_losses_are_repriced_and_sorted_without_odds(self):
        record = risk()
        before = deepcopy((record, self.plan, self.result, self.sources))
        out = self.check(record)
        self.assertEqual(out['issues'], [])
        self.assertEqual(before, (record, self.plan, self.result, self.sources))
        self.assertEqual([row['case'] for row in out['cases']], ['bear','recurring_charges_margin'])
        first, second = out['cases']
        base = self.result['scenarios']['base']['per_share_value']
        bear = self.result['scenarios']['bear']['per_share_value']
        self.assertEqual(first['per_share_value'], bear)
        self.assertEqual(first['change_from_base'], bear-base)
        self.assertEqual(first['gap_to_quote'], bear-self.plan['market_price'])
        self.assertAlmostEqual(first['fraction_to_quote'], bear/self.plan['market_price']-1)
        for row in (first, second):
            self.assertAlmostEqual(row['forecast_change'] + row['continuing_change'],row['change_from_base'])
        forecast_change = sum(b['pv_fcff'] - a['pv_fcff'] for a,b in zip(
            self.result['scenarios']['base']['cashflows'],self.result['scenarios']['bear']['cashflows']))
        self.assertAlmostEqual(first['forecast_change'], forecast_change/self.result['scenarios']['base']['diluted_shares'])
        self.assertIn('-70.0%', out['markdown'])
        self.assertIn('margin', first['drivers'])
        self.assertIn('sales growth', first['drivers'])
        self.assertEqual(second['drivers'], ['margin'])
        self.assertIn(record['cases'][1]['response'], out['markdown'])
        self.assertIn(record['joint']['overlap'], out['markdown'])
        self.assertIn(record['funding']['maturities'], out['markdown'])
        self.assertIn(record['limits'], out['markdown'])

    def test_signed_cushion_when_price_is_already_below_stress(self):
        plan = deepcopy(self.plan)
        plan['market_price'] = 20
        plan['discount_rate']['market_equity']['value'] = plan['market_price']*plan['actuals']['shares_outstanding']
        out = self.check(risk(),plan=plan,result=valuation.evaluate(plan))
        self.assertGreater(out['cases'][0]['gap_to_quote'], 0)
        self.assertIn('+$10.9',out['markdown'])

    def test_rejects_unknown_ambiguous_or_favorable_paths_and_hand_pricing(self):
        for name in ('bull','base','bear','made_up'):
            record = risk()
            record['cases'][0]['case'] = name
            with self.subTest(name=name):
                self.assertTrue(self.check(record)['issues'])
        record = risk()
        record['cases'][0]['per_share_value'] = 1
        out = self.check(record)
        self.assertTrue(out['issues'])
        self.assertNotEqual(out['cases'][1]['per_share_value'],1)
        for key in ('bear','alias'):
            plan = deepcopy(self.plan)
            plan['counterfactuals'][key] = plan['counterfactuals']['recurring_charges_margin']
            if key == 'alias':
                record = risk()
                record['cases'].append(dict(record['cases'][0],case=key))
            else:
                record = risk()
            out = self.check(record,plan=plan,result=valuation.evaluate(plan))
            self.assertTrue(out['issues'])
            self.assertLess(len(out['cases']),len(record['cases']))

    def test_stale_valuation_fails_before_printing_any_loss(self):
        for key in ('currency','quote','price','cashflow','date'):
            result = deepcopy(self.result)
            if key == 'currency':
                result['currency'] = 'JPY'
            elif key == 'quote':
                result['market_price'] = 2
            elif key == 'price':
                result['counterfactuals']['recurring_charges_margin']['per_share_value'] -= 1
            elif key == 'cashflow':
                result['scenarios']['bear']['cashflows'][1]['fcff'] /= 2
            else:
                result['effective_valuation_date'] = '2026-10-28'
            with self.subTest(key=key):
                out = self.check(risk(), result=result)
                self.assertTrue(out['issues'])
                self.assertFalse(out['cases'])
                self.assertNotIn('|', out['markdown'])

    def test_joint_needs_distinct_economic_inputs_and_no_double_count(self):
        record = risk()
        record['joint']['case'] = 'recurring_charges_margin'
        self.assertTrue(self.check(record)['issues'])
        record['joint']['case'] = 'slower_volume_growth'
        record['cases'][0]['case'] = 'slower_volume_growth'
        out = self.check(record)
        self.assertTrue(out['issues'])
        self.assertEqual(out['cases'][1]['drivers'], ['sales growth'])
        record = risk()
        record['joint'].pop('overlap')
        self.assertTrue(self.check(record)['issues'])
        record = risk()
        record['joint']['mechanism'] = record['cases'][1]['mechanism']
        self.assertTrue(self.check(record)['issues'])

    def test_no_primary_citations_from_secondary_future_or_unregistered_sources(self):
        for sid in ('S3','S999','S4] and [S999'):
            record = risk()
            record['cases'][0]['mechanism'] = 'Lost availability depresses the gross margin ['+sid+'].'
            self.assertTrue(self.check(record)['issues'])
        sources = deepcopy(self.sources)
        next(s for s in sources if s['id']=='S4')['published_at'] = '2028-02-01'
        self.assertTrue(self.check(risk(),sources=sources)['issues'])
        self.assertTrue(self.check(risk(),sources=self.sources+self.sources)['issues'])

    def test_joint_does_not_count_defaults_or_equivalent_paths_as_another_shock(self):
        record = risk()
        name = 'recurring_charges_margin'
        record['joint']['case'] = name
        plan = deepcopy(self.plan)
        base = plan['scenarios']['base']
        trial = plan['counterfactuals'][name]
        trial.update(terminal_tax_rate=base['tax_rate'],
                     terminal_growth=self.result['scenarios']['base']['terminal_growth'])
        result = valuation.evaluate(plan)
        self.assertEqual(result['counterfactuals'][name]['per_share_value'],
                         self.result['counterfactuals'][name]['per_share_value'])
        out = self.check(record, plan=plan, result=result)
        self.assertEqual(out['cases'][1]['drivers'], ['margin'])
        self.assertTrue(any('combined stress' in issue for issue in out['issues']))
        base.pop('sales_to_capital_path')
        base['sales_to_capital'] = 1.2
        trial['sales_to_capital'] = [1.2] * len(base['growth_rates'])
        out = self.check(record, plan=plan, result=valuation.evaluate(plan))
        self.assertEqual(out['cases'][1]['drivers'], ['margin'])
        trial['terminal_tax_rate'] = .25
        out = self.check(record, plan=plan, result=valuation.evaluate(plan))
        self.assertEqual(out['cases'][1]['drivers'], ['margin','tax'])
        self.assertFalse(out['issues'])

    def test_component_volume_and_its_derived_ebit_margin_are_one_shock(self):
        from tests.public_runner.test_operating import plan as operating_plan
        plan = operating_plan()
        plan.update(assumptions_label='Illustrative figures for an offline test',
                    source_refs={k:'S4' for k in (*plan['actuals'], 'market_price')},
                    valuation_date='2026-11-27',
                    market_price=40, input_dates={'market_price':dict(observed_at='2026-11-27')})
        model = plan['operating_model']['scenarios']
        model['bear'] = deepcopy(model['base'])
        model['bear']['components']['products']['growth_rates'] = [0, 0]
        model['bear']['expenses']['unused'] = [0, 0]
        plan['counterfactuals'] = {'recurring_charges_margin':dict(operating_overrides=dict(
            expenses=dict(selling_general_administrative=[60, 65])))}
        result = valuation.evaluate(plan)
        self.assertNotIn('discount_rate', result['scenarios']['base']['cashflows'][0])
        for name, path in result['operating_forecasts']['scenarios'].items():
            plan['scenarios'][name].update(growth_rates=path['growth_rates'],ebit_margins=path['ebit_margins'])
        out = self.check(risk(), plan=plan, result=valuation.evaluate(plan))
        self.assertEqual({c['case']:c['drivers'] for c in out['cases']},
                         {'bear':['sales growth'], 'recurring_charges_margin':['operating expenses']})
        self.assertTrue(any('combined stress' in issue for issue in out['issues']))
        plan['scenarios']['bear']['wacc'] = .115
        out = self.check(risk(), plan=plan, result=valuation.evaluate(plan))
        self.assertFalse(out['issues'])
        self.assertEqual(out['cases'][0]['drivers'], ['discount rate', 'sales growth'])

        record = risk()
        name = 'recurring_charges_margin'
        record['joint']['case'] = name
        line = 'selling_general_administrative'
        changes = {'components':{'products':{'growth_rates':[0, 0]}},
                   'expense_shares':{line:[50/1130, 55/1166]}}
        plan['counterfactuals'][name]['operating_overrides'] = changes
        out = self.check(record, plan=plan, result=valuation.evaluate(plan))
        self.assertEqual(out['cases'][1]['drivers'], ['sales growth'])
        self.assertTrue(any('combined stress' in issue for issue in out['issues']))
        changes['expense_shares'][line] = .065
        out = self.check(record, plan=plan, result=valuation.evaluate(plan))
        self.assertFalse(out['issues'])
        self.assertEqual(out['cases'][1]['drivers'], ['operating expenses','sales growth'])

    def test_credit_archive_and_top_level_dates_obey_the_same_cutoff(self):
        for place, key in (('source','published_on'), ('source','published_at'),
                           ('data','published_on'), ('data','published_at'), ('metadata','filingDate')):
            sources = deepcopy(self.sources)
            source = next(s for s in sources if s['id'] == 'S4')
            row = {'source':source, 'data':source['data'], 'metadata':source['data']['metadata']}[place]
            row[key] = '2027-01-01'
            with self.subTest(place=place, key=key):
                ids, primary = risk_review._primary(sources, self.plan['valuation_date'])
                self.assertNotIn('S4', ids | primary)
                self.assertIn('S5', primary)
        self.assertTrue(self.check(risk(),sources=sources)['issues'])

    @staticmethod
    def calendar():
        return dict(as_of='2026-09-30',currency='USD',cash=110,blocked=60,
                    undrawn=250,reserved=200,expires='2027-10-31',
                    basis='Issuer cash includes restricted balances. Reserve the paper backstop [S5].',
                    events=[dict(date='2027-03-31',inflow=30,outflow=150,
                                 basis='Stress early payments using the filed supplier balance [S5].'),
                            dict(date='2027-08-31',inflow=180,outflow=15,
                                 basis='Collect receivables after the contractual delay [S4].')])

    def test_interim_gap_can_precede_positive_closing_headroom(self):
        record=risk()
        record['funding']['maturities']='USD 10 due 2027-08-31 [S4]'
        record['cases'][0]['kind']='financing'
        self.assertIn('funding calendar',' '.join(self.check(record)['issues']))
        record['funding']['calendar']=self.calendar()
        before=deepcopy(record)
        report=self.check(record)
        self.assertEqual(record,before)
        self.assertIn('$20 on 2027-03-31',report['issues'][0])
        self.assertIn('$50 on 2027-03-31',report['issues'][1])
        self.assertIn('$145 at the end',report['markdown'])
        self.assertEqual(len(report['cases']),2)
        record['funding']['calendar']['events'][0]['outflow']=120
        report=self.check(record)
        self.assertEqual(len(report['issues']),1)
        self.assertIn('Payments before receipts',report['issues'][0])
        record['funding']['calendar']['blocked']=0
        self.assertEqual(self.check(record)['issues'],[])

    def test_credit_is_reserved_once_and_expires_even_between_events(self):
        record=risk()
        record['funding']['maturities']='USD 10 due 2027-08-31 [S4]'
        cal=record['funding']['calendar']=self.calendar()
        cal['events'][0].update(inflow=10,outflow=80)
        self.assertEqual(self.check(record)['issues'],[])
        cal['expires']='2027-04-15'
        report=self.check(record)
        self.assertEqual(len(report['issues']),2)
        self.assertIn('$20 on 2027-04-15',report['issues'][0])
        self.assertIn('$35 on 2027-08-31',report['issues'][1])
        self.assertIn('Committed line expires',report['markdown'])
        self.assertIn('$145 at the end',report['markdown'])
        cal['expires']='2027-08-31'
        report=self.check(record)
        self.assertIn('gap of $35 on 2027-08-31',report['issues'][0])
        self.assertIn('Payments before receipts',report['issues'][0])

    def test_calendar_rejects_missing_provenance_order_and_impossible_amounts(self):
        record=risk()
        record['funding']['maturities']='USD 10 due 2027-08-31 [S4]'
        original=self.calendar()
        a,b=original['events']
        for delta in (dict(as_of='2027-01-01'),dict(currency='EUR'),dict(blocked=111),
                      dict(undrawn=199),dict(reserved=-50),dict(expires=None),
                      dict(expires='2026-01-01'),dict(events=[a,a]),dict(events=[b,a]),
                      dict(events=[a,dict(b,basis='Maturity paid from reserves [S99].')]),
                      dict(basis='Unconfirmed arrangements with no filing.'),
                      dict(events=[a,dict(b,outflow=True)]),dict(events=[dict(a,inflow=math.inf),b]),
                      dict(events=[a,dict(b,draw=300)]),dict(events=[a]),dict(events=None)):
            with self.subTest(change=delta):
                with self.assertRaises(ValueError):
                    risk_review._calendar(dict(original,**delta),date(2026,11,27),
                                          risk_review.memo_style.Style('USD'),{'S4','S5'},{'S4','S5'})
        record['funding']['calendar']=dict(original,events=[a,dict(b,basis='Unverified promise [S99].')])
        report=self.check(record)
        self.assertIn('funding calendar',' '.join(report['issues']))
        self.assertNotIn('Closing headroom',report['markdown'])
        self.assertEqual(len(report['cases']),2)

    def test_without_credit_due_before_receipts_and_fractional_settlements(self):
        record=risk()
        record['funding']['maturities']='USD 10 due 2027-08-31 [S4]'
        cal=record['funding']['calendar']=self.calendar()
        record['funding']['maturities']='USD 0.30 due 2027-08-31 [S4]'
        cal.update(cash=.1,blocked=0,undrawn=0,reserved=0,expires=None)
        cal['events'][0].update(inflow=.2,outflow=0)
        cal['events'][1].update(inflow=0,outflow=.3)
        self.assertEqual(self.check(record)['issues'],[])
        cal['events'][1]['outflow']=.31
        self.assertIn('$0.01',self.check(record)['issues'][0])

    def test_calendar_must_include_principal_on_its_actual_due_date(self):
        record=risk()
        record['cases'][0]['kind']='financing'
        funding=record['funding']
        cal=funding['calendar']=self.calendar()
        cal['events'][0].update(outflow=100,backed=80)
        funding['maturities']='USD 40 due 2027-03-31 [S4], USD 60 due 2027-03-31 [S5]'
        report=self.check(record)
        self.assertEqual(report['issues'],[])
        self.assertIn('$80 of the previously reserved line',report['markdown'])
        self.assertIn('$275 at the end',report['markdown'])
        for text in ('USD 100 due 2027-09-01 [S5]','USD 101 due 2027-03-31 [S5]',
                     'Principal of $100 million due on 2027-03-31 [S5].','USD 79 due 2027-03-31 [S5]',
                     'USD 0 due 2027-03-31 [S5]','USD 100 due 2027-03-31 [S99]'):
            with self.subTest(text=text),self.assertRaises(ValueError):
                risk_review._calendar(cal,date(2026,11,27),risk_review.memo_style.Style('USD'),
                                      {'S4','S5'},{'S4','S5'},maturities=text)
        funding['maturities']='USD 100 due 2027-09-01 [S5]'
        self.assertIn('dated maturity',' '.join(self.check(record)['issues']))

    def _reserve_record(self):
        base = risk()
        cal = base['funding']['calendar'] = self.calendar()
        cal['events'][1].update(inflow=125, outflow=80, backed=80)
        base['funding']['maturities'] = 'USD 80 due 2027-08-31 [S4]'
        return base

    def test_temporary_use_is_conditional_and_never_erases_a_warning(self):
        record = self._reserve_record()
        cal = record['funding']['calendar']
        cal['events'].insert(1,dict(date='2027-06-30', inflow=120, outflow=0,
                                     basis='Stressed June collections at the parent [S5].'))
        before = deepcopy(record)
        report = self.check(record)
        self.assertEqual(record,before)
        self.assertEqual(len(report['issues']),2)
        self.assertTrue(all('maturity reserve intact' in m for m in report['issues']))
        self.assertIn('$100 of borrowing before receipts and $70 after them',report['markdown'])
        self.assertIn('temporarily use the $80',report['markdown'])
        self.assertIn('capacity that day would reach $130',report['markdown'])
        self.assertIn('smallest cushion would be $30 on 2027-03-31',report['markdown'])
        self.assertIn('original stress remains open',report['markdown'])

    def test_spending_the_reserve_does_not_pay_the_bond_twice(self):
        record = self._reserve_record()
        report = self.check(record)
        # Cash before March receipts is -100. August starts at -70 and pays
        # 80 before collecting 125. A 130 line still leaves 20 unfunded.
        self.assertIn('falls short by $20 on 2027-08-31',report['markdown'])
        self.assertIn('$105 at the end',report['markdown'])
        self.assertIn('Unpaid draw of $25', ' '.join(report['issues']))

    def test_no_early_release_for_undated_credit_or_a_maturity_already_paid(self):
        for first, second in ((0,0),(80,0)):
            record = self._reserve_record()
            cal = record['funding']['calendar']
            cal['events'][0].update(backed=first,outflow=250)
            cal['events'][1].update(backed=second)
            record['funding']['maturities']='USD 80 due 2027-03-31 [S4]'
            report = self.check(record)
            self.assertIn('Closing funding gap',' '.join(report['issues']))
            self.assertNotIn('maturity reserve intact',report['markdown'])
            self.assertNotIn('temporarily use',report['markdown'])

    def test_reserve_test_expires_before_later_receipts(self):
        record = self._reserve_record()
        cal = record['funding']['calendar']
        cal['events'][1]['inflow']=90
        cal['events'].append(dict(date='2027-11-30',inflow=300,outflow=0,
                                  basis='Last customers pay after line expiry [S5].'))
        report = self.check(record)
        self.assertIn('falls short by $60 on 2027-10-31',report['markdown'])
        self.assertNotIn('2027-10-31 with the maturity reserve intact',report['markdown'])

    def test_multiple_maturities_use_only_the_remaining_earmarks(self):
        record = self._reserve_record()
        cal = record['funding']['calendar']
        cal['events'].insert(0,dict(date='2027-01-10',inflow=0,outflow=60,backed=60,
                                     basis='The first loan is paid from reserved credit [S5].'))
        record['funding']['maturities']+=', USD 60 due 2027-01-10 [S5]'
        report = self.check(record)
        self.assertIn('$160 of borrowing before receipts and $130 after them',report['markdown'])
        self.assertIn('temporarily use the $80',report['markdown'])
        self.assertIn('capacity that day would reach $190',report['markdown'])
        self.assertIn('falls short by $20 on 2027-08-31',report['markdown'])

    def test_borrower_can_repay_on_same_day_without_certifying_availability(self):
        record = self._reserve_record()
        cal = record['funding']['calendar']
        cal['events'][0].update(inflow=220,outflow=180)
        report = self.check(record)
        self.assertEqual(len(report['issues']),1)
        self.assertIn('$130 of borrowing before receipts and $0 after them',report['markdown'])
        self.assertIn('smallest cushion would be $0 on 2027-03-31',report['markdown'])
        self.assertIn('maturity reserve intact',report['issues'][0])
        cal['events'][0]['outflow']=180.01
        self.assertIn('falls short by $0.01 on 2027-03-31',self.check(record)['markdown'])

    def test_insufficient_credit_does_not_assume_blocked_cash_or_other_backstops(self):
        record = self._reserve_record()
        cal = record['funding']['calendar']
        cal['events'][0].update(inflow=220,outflow=209)
        report = self.check(record)
        self.assertIn('falls short by $29 on 2027-03-31',report['markdown'])
        self.assertIn('maturity reserve intact',report['issues'][0])
        cal['events'][1]['backed']=200
        self.assertIn('dated maturity',' '.join(self.check(record)['issues']))

    def test_last_day_draw_needs_a_repayment_schedule(self):
        record=risk()
        cal=record['funding']['calendar']=self.calendar()
        record['funding']['maturities']='USD 100 due 2027-08-31 [S5]'
        cal['events'][0].update(inflow=5,outflow=0)
        cal['events'][1].update(inflow=0,outflow=100)
        report=self.check(record)
        self.assertIn('Unpaid draw of $45',report['issues'][0])
        cal['events'].append(dict(date='2027-10-01',inflow=45,outflow=0,
                                   basis='Receivables contractually settle before the line expires [S5].'))
        self.assertEqual(self.check(record)['issues'],[])

    def test_loss_labels_reflect_the_actual_margin(self):
        plan=deepcopy(self.plan)
        entry=plan['counterfactuals'].pop('recurring_charges_margin')
        plan['counterfactuals']['same_margin']=entry
        for monitor in plan['monitoring']:
            if monitor.get('counterfactual')=='recurring_charges_margin':
                monitor['counterfactual']='same_margin'
        record=risk()
        record['cases'][0]['case']='same_margin'
        report=self.check(record,plan=plan,result=valuation.evaluate(plan))
        self.assertEqual(report['issues'],[])
        self.assertNotIn('| same margin |',report['markdown'])
        self.assertEqual(report['markdown'].count('changed operating margin'),2)

    def test_funding_requires_amounts_and_a_maturity_window(self):
        record = risk()
        record['funding']['liquidity'] = 'Cash and bank lines are described in Note 12 [S4].'
        record['funding']['maturities'] = 'See Note 18 for debt due in the next 12 months [S5].'
        record['cases'][0]['indicator'] = 'Check page 43 of the next 10-K for a change.'
        issues = ' '.join(self.check(record)['issues'])
        for field in ('liquidity','maturities','indicator'):
            self.assertIn(field, issues)
        self.assertFalse(risk_review._measured('Debt of $3.5bn is outstanding [S5].', 'maturities'))
        self.assertFalse(risk_review._measured('Debt totals $2027 million [S5].', 'maturities'))
        self.assertFalse(risk_review._measured('Leverage is 2.3x [S4].', 'liquidity'))
        for line in ('€2.1 billion is due by 2028.', 'USD 800m is due within 12 months.',
                     'No debt ($0) falls due next fiscal year.', 'Debt due in FY27 is 500 million.'):
            self.assertTrue(risk_review._measured(line, 'maturities'), line)
        for line in ('A 120 bps spread change.', 'Operating margin under 4.5%.',
                     'More than 3.5× EBITDA.', 'Inventory exceeds 45 days.', 'Lose 2 suppliers.'):
            self.assertTrue(risk_review._measured(line), line)

    def test_missing_funding_terms_and_unobservable_or_dated_alerts_stay_open(self):
        for field in ('liquidity','maturities','refinancing'):
            record = risk()
            record['funding'].pop(field)
            self.assertTrue(self.check(record)['issues'])
        record = risk()
        record['funding']['maturities'] = 'See the balance sheet for FY2025 [S4].'
        self.assertTrue(self.check(record)['issues'])
        for field,value in [('review_by','2026-11-27'), ('review_by','tomorrow'),
                            ('indicator','FY2026 sales reported in Q3 [S4].'), ('impairment','brief'),
                            ('cost',''), ('response',''), ('kind','uncertain'), ('recovery','')]:
            record = risk()
            record['cases'][0][field] = value
            with self.subTest(field=field):
                self.assertTrue(self.check(record)['issues'])

    def test_bad_or_missing_text_never_renders_embedded_content(self):
        for item in (None, {}, 1, {'cases':[3], 'joint':4}, dict(risk(),cases=[])):
            self.assertTrue(self.check(item)['issues'])
        for hidden in ('Debt [S4](https://example.org)', '<script>alert(1)</script>', 'Name\n## Evidence'):
            record = risk()
            record['cases'][1]['cost'] = hidden
            out = self.check(record)
            self.assertTrue(out['issues'])
            self.assertNotIn(hidden, out['markdown'])
