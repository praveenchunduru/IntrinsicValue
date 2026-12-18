"""Blind review needs positive controls and negatives that used to look convincing."""
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from investmentideas import (capital_paths as paths, decision_memo, pipeline,
                             report_eval as ev, strategy, strategy_effects as effects)
from tests.public_runner import rubric_fixture
from tools import deliver_memos


class CapitalTests(unittest.TestCase):
    @staticmethod
    def channel(name,share,years,amount,later):
        return dict(name=name,share=share,years=years,intensity=amount,replacement=later)

    def test_cash_flows_by_hand(self):
        f=self.channel
        for d in (0,1,5,25,50):
            for s in (0,.25,.6,1):
                for g in (0,.03,.04):
                    for rate in (.06,.07,.10):
                        c=[f('price',s,d,0,1),f('volume',1-s,8,5,1/rate)]
                        actual=paths.continuing(100,rate,g,c)
                        # Explicitly spend each year and then value at the stable intensity.
                        pv=0
                        for i in range(51):
                            needs=s*(0 if i<d else 1)+(1-s)*(5 if i<8 else 1/rate)
                            pv+=100*(1+g)**i*(1-g*needs)/(1+rate)**(i+1)
                        pv+=100*((1+g)/(1+rate))**51*(1-g*needs)/(rate-g)
                        self.assertAlmostEqual(pv,actual['value'],places=7)

    def test_boundaries_and_states(self):
        f=self.channel
        self.assertAlmostEqual(paths.continuing(10,.08,.04,[f('legacy',1,0,0,12.5)])['value'],125)
        self.assertAlmostEqual(paths.continuing(10,.08,.04,[f('free',1,2,0,0)])['value'],250)
        for invalid in ([f('x',.9,2,4,6)],[f('x',1,-1,3,4)],[f('x',1,3,-1,4)],
                        [f('x',1,0,math.inf,4)],[f('x',.5,3,3,3)]*2):
            with self.assertRaises(ValueError):
                paths.continuing(10,.08,.04,invalid)
        for rate in (.04,.03):
            with self.assertRaises(ValueError):
                paths.continuing(10,rate,.04,[f('legacy',1,0,0,12.5)])
        up=dict(name='refund',weight=.7,claim_pv=4,operating_delta=0)
        down=dict(name='loss',weight=.3,claim_pv=-10,operating_delta=-7)
        v=paths.equity_cases(100,{'claims':-20},2,[up,down])
        self.assertAlmostEqual(v['weighted'],42*.7+31.5*.3)
        for wrong in ([up],[up,up],[dict(down,weight=-.1),dict(up,weight=1.1)]):
            with self.assertRaises(ValueError):
                paths.equity_cases(100,{},2,wrong)


class PackageTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)
        self.plan,self.result,self.memo=deliver_memos.example('KO')
        self.sources=deliver_memos.load('KO','sources')
        # Synthetic positive control for linkage. No investment judgment is asserted.
        self.choice=dict(primary='allocation',alternative='rivalry',methods=['persistence'],
                         question='Will charges recur?',reason='Prior charges reduced margins.',
                         driver='Recurring charges lower margins.',switch='Costs disappear next year.',
                         sources=['S4'])
        self.plan['monitoring'][0]['name']='strategy_persistence'
        self.result=pipeline._evaluate(self.plan)
        self.state=dict(sources=self.sources,strategy_selection=self.choice,valuation=self.result)
        pipeline._attach_consensus(self.state)
        (self.folder/'memo.md').write_text(self.memo,encoding='utf-8')
        for k,v in [('valuation',self.result),('selection',self.choice),('assumptions',self.plan),
                    ('sources',self.sources)]:
            self.save(k,v)

    def save(self,k,v):
        (self.folder/(k+'.json')).write_text(json.dumps(v),encoding='utf-8')

    def test_issuer_checked_against_native_run_and_original_evidence(self):
        self.save('state',dict(ticker='KO'))
        baseline=ev.evaluate(self.folder,'operating')
        self.assertFalse(any(it['id']=='issuer' for it in baseline['issues']))
        self.save('state',dict(ticker='AAPL'))
        switched=ev.evaluate(self.folder,'operating')
        self.assertNotEqual(baseline['snapshot'],switched['snapshot'])
        self.assertTrue(any(it['id']=='issuer' for it in switched['issues']))

    def test_trace_and_visible_change(self):
        row=self.result['strategy_effects'][0]
        self.assertEqual(row['status'],'measured')
        self.assertEqual(row['changes']['ebit_margin'],[.315,.29])
        self.assertAlmostEqual(row['alternative']-row['base'],row['delta'])
        for rendered in [decision_memo.render('KO',self.plan,self.result,self.sources,''),
                         pipeline.computed_summary(self.plan,self.result)]:
            self.assertIn('Porter · persistence',rendered)
            self.assertIn('Cash flow to the firm moves',rendered)
        for rewrite in [dict(threshold='better'),dict(source_refs=['S999']),
                        dict(threshold='Revisit in FY2027'),dict(threshold='Q2 2028'),dict(observation='  '),
                        dict(review_by='2020-06-30'),dict(direction='raises_value')]:
            r=self.result['monitoring'][0]
            result=dict(self.result,monitoring=[dict(r,**rewrite)])
            self.assertEqual(effects.trace(self.choice,result,strategy.source_ids(self.sources))[0]['status'],
                             'unresolved')
        self.result['monitoring']=[]
        pipeline._attach_consensus(self.state)
        self.assertEqual(self.result['strategy_effects'][0]['status'],'unresolved')

    def test_cannot_pass_by_math_or_headings_or_prior_approval(self):
        test=ev.evaluate(self.folder,'operating')
        self.assertEqual([x['area'] for x in test['issues']],['judge'])
        self.assertEqual(test['decision'],'hold')
        self.assertGreater(test['checks']['math'],100)
        for family in set(ev.FAMILIES)-{'operating'}:
            self.assertTrue(any(i['id']=='scope' for i in ev.evaluate(self.folder,family)['issues']))
        self.save('review-status',dict(memo={'verdict':'pass'},report_open=['unresolved']))
        self.assertIn('review',{i['area'] for i in ev.evaluate(self.folder,'operating')['issues']})
        self.save('sources',[s for s in self.sources if s['id']!='S4'])
        self.assertIn('strategy',{i['area'] for i in ev.evaluate(self.folder,'operating')['issues']})

    def test_reviewer_receipts_are_bound(self):
        rows=ev.criteria()
        self.assertGreaterEqual(len(rows),80)
        self.assertGreaterEqual(len({x['domain'] for x in rows}),14)
        self.memo=rubric_fixture.illustrate(self.memo)
        (self.folder/'memo.md').write_text(self.memo,encoding='utf-8')
        test=ev.evaluate(self.folder,'operating')
        answers=rubric_fixture.grades(self.memo)
        sheet=dict(snapshot=test['snapshot'],author='A',reviewer='B',grades=answers)
        self.assertEqual(ev.evaluate(self.folder,'operating',grade_sheet=sheet)['decision'],
                         'eligible for editorial review')
        repeated=[dict(row,anchor=self.memo[:50],note='Synthetic control only.') for row in answers]
        copied=ev.evaluate(self.folder,'operating',grade_sheet=dict(sheet,grades=repeated))
        self.assertEqual(copied['decision'],'hold')
        self.assertIn('passages',{r['id'] for r in copied['issues']})
        self.assertIn(rows[-1]['id'],{r['id'] for r in copied['issues']})
        sheet['reviewer']=' a '
        self.assertEqual(ev.evaluate(self.folder,'operating',grade_sheet=sheet)['decision'],'hold')
        sheet['reviewer']='B'
        answers[0]['grade']='na'
        self.assertEqual(ev.evaluate(self.folder,'operating',grade_sheet=sheet)['decision'],'hold')
        answers[0].update(grade='met',anchor='This supporting passage was invented.')
        self.assertEqual(ev.evaluate(self.folder,'operating',grade_sheet=sheet)['decision'],'hold')
        self.save('assumptions',dict(self.plan,market_price=1))
        with self.assertRaises(ValueError):
            ev.evaluate(self.folder,'operating',grade_sheet=sheet)

    def test_source_used_only_to_set_assumptions(self):
        self.plan.setdefault('source_refs',{})['rate']=['S999','assumption: illustrative only']
        self.save('assumptions',self.plan)
        self.assertIn('assumptions/S999',{i['id'] for i in ev.evaluate(self.folder,'operating')['issues']})

    def test_direction_is_optional_only_for_legacy_monitoring(self):
        plan,result,_=deliver_memos.example('AAPL')
        def failures():
            errors=[]
            ev.arithmetic(result,lambda a,k,ok,msg:None if ok else errors.append(k),plan)
            return errors
        self.assertEqual([],failures())
        row=result['monitoring'][0]
        self.assertNotIn('direction',row)
        row['direction']='lowers_value' if row['value_change']['dollar_delta']>0 else 'raises_value'
        self.assertIn('0/direction',failures())

    def test_seeded_corruptions(self):
        b=self.result['scenarios']['base']
        for row,field in [(b,'net_debt'),(b,'other_equity_claims'),(b,'nonoperating_assets'),
                          (b,'diluted_shares'),(b,'terminal_rate'),(b,'terminal_growth'),
                          (b,'per_share_value'),(b,'pv_terminal_value'),(b,'probability'),
                          (b,'terminal_reinvestment'),(b,'terminal_nopat'),(b,'terminal_roic_applied'),
                          (b['cashflows'][0],'revenue_growth'),(self.result,'weighted_per_share_value'),
                          (self.result,'weighted_value_to_price')]+[
                              (b['cashflows'][2],k) for k in ('ebit_margin','fcff','net_reinvestment',
                                                              'discount_rate','counted_fraction','pv_fcff')]:
            original=row[field]
            row[field]=original*1.2+1
            self.save('valuation',self.result)
            with self.subTest(field=field):
                self.assertIn('math',{r['area'] for r in ev.evaluate(self.folder,'operating')['issues']})
            row[field]=original
        self.result['monitoring'][0]['conditional_per_share_value']*=2
        self.save('valuation',self.result)
        self.assertIn('link',{i['area'] for i in ev.evaluate(self.folder,'operating')['issues']})


    def test_replay_of_currency_dates_and_monitoring(self):
        for row,field,replacement in [(self.result,'currency','EUR'),
                                      (self.result,'valuation_date','2026-12-31'),
                                      (self.result['monitoring'][0],'observation','Other observation'),
                                      (self.result['monitoring'][0],'threshold','Profit below 1%')]:
            original=row[field]
            row[field]=replacement
            self.save('valuation',self.result)
            with self.subTest(field=field):
                self.assertIn('replay',{r['area'] for r in ev.evaluate(self.folder,'operating')['issues']})
            row[field]=original
        self.save('valuation',self.result)
        self.plan['input_dates']['market_price']['observed_at']='2025-02-31'
        self.save('assumptions',self.plan)
        self.assertIn('quote day',{r['id'] for r in ev.evaluate(self.folder,'operating')['issues']})

    def test_constant_rate_model_and_mixed_discount_effect(self):
        for k in ('valuation_timing','discount_rate','calibration_comparisons','rate_history',
                  'beta_cross_checks','country_risk_reference'):
            self.plan.pop(k,None)
        for scenario in self.plan['scenarios'].values():
            scenario.update(wacc=.09,terminal_growth=.025)
            scenario.pop('terminal_roic_basis',None)
        self.save('assumptions',self.plan)
        flat=pipeline._evaluate(self.plan)
        self.save('valuation',flat)
        # A zero-stub forecast is dated at fiscal year-end, before the fixture's quote.
        self.assertEqual([r['id'] for r in ev.evaluate(self.folder,'operating')['issues']],['quote day','complete'])
        self.plan['input_dates']['market_price']['observed_at']=flat['effective_valuation_date']
        self.save('assumptions',self.plan)
        self.save('valuation',pipeline._evaluate(self.plan))
        self.assertEqual([r['area'] for r in ev.evaluate(self.folder,'operating')['issues']],['judge'])
        self.plan['counterfactuals']['recurring_charges_margin']['wacc']=.10
        updated=pipeline._evaluate(self.plan)
        row=effects.trace(self.choice,updated,strategy.source_ids(self.sources))[0]
        self.assertEqual(row['status'],'unresolved')
        self.assertIn('discount',row['reason'])

    def test_duplicate_scenario_under_different_names(self):
        first=self.result['monitoring'][0]
        self.result['monitoring'].append(dict(first,name='strategy_better_off',counterfactual='alias'))
        cases=self.result['counterfactuals']
        cases['alias']=dict(cases[first['counterfactual']])
        choice=dict(self.choice,methods=['persistence','better_off'])
        rows=effects.trace(choice,self.result,strategy.source_ids(self.sources))
        self.assertEqual([r['status'] for r in rows],['measured','unresolved'])

    def test_native_run_decisions_are_frozen_without_session_data(self):
        (self.folder/'selection.json').unlink()
        state=dict(strategy_selection=self.choice,quality_status='reviewed_draft',complete=True)
        self.save('state',state)
        initial=ev.evaluate(self.folder,'operating')
        self.assertEqual([r['area'] for r in initial['issues']],['judge'])
        self.save('state',dict(state,billing='unrelated'))
        self.assertEqual(initial['snapshot'],ev.snapshot(self.folder,'operating','memo.md'))
        self.save('state',dict(state,strategy_selection=dict(self.choice,driver='Different hypothesis.')))
        self.assertNotEqual(initial['snapshot'],ev.snapshot(self.folder,'operating','memo.md'))
        self.save('review-status',dict(memo={'verdict':'pass'}))
        for change in [dict(report={'open_findings':['F1']}),dict(report_final=False),
                       dict(quality_status='needs_review'),dict(report={'final':False})]:
            self.save('state',dict(state,**change))
            report=ev.evaluate(self.folder,'operating')
            self.assertIn('review',{r['area'] for r in report['issues']})

    def test_citations_must_appear_in_a_claim(self):
        (self.folder/'memo.md').write_text('No citation here.\n\n[S4]: https://example.org',encoding='utf-8')
        self.assertIn('references',{r['id'] for r in ev.evaluate(self.folder,'operating')['issues']})
        self.save('report-ledger',[dict(text='Compare Exhibit {margin}.',sources=['D1'])])
        self.save('report-sources',[dict(items=[dict(text='Annual filing (D1)',url='https://example.org')])])
        report=self.folder/'report.md'
        report.write_text('Compare Exhibit 2.\n\n[Annual filing (D1)](https://example.org)',encoding='utf-8')
        test=ev.evaluate(self.folder,'operating','report.md')
        self.assertEqual([i['area'] for i in test['issues']],['judge'])
        self.save('report-ledger',[dict(text='Unrelated text.',sources=['D1'])])
        replaced=ev.evaluate(self.folder,'operating','report.md')
        self.assertNotEqual(test['snapshot'],replaced['snapshot'])
        self.assertIn('evidence',{r['area'] for r in replaced['issues']})
