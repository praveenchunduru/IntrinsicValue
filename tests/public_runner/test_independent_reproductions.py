"""Adversarial tests from the independent PR 34 review. All issuers and quotes are frozen."""
import copy
import json
from pathlib import Path
import unittest

from investmentideas import (complete_edition, decision_link, funding_scope, initiation, memo_standard,
                             owner_evidence, report_eval, risk_review, strategy, strategy_effects, valuation)
from tests.public_runner import test_initiation as fixture
from tests.public_runner.test_market_consistency import plan


def unresolved(report):
    return {(r['area'],r['id']) for r in report['issues']}


class Attacks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.InitiationTests.setUpClass()

    def setUp(self):
        t = self.t = fixture.InitiationTests()
        t.setUp()
        self.addCleanup(t.doCleanups)
        self.draft = fixture.read(Path(__file__).parent/'fixtures/decision/initiation-ko.json')

    def test_3900_basis_point_return_stays_out_of_the_decision(self):
        path = dict(study='customer', dividends=[10]*10, exit_pe={'5':12,'10':12},
                    exit_price={'5':400,'10':900})
        chapter = dict(id='customer',title='New evidence on customers',
                       text='The revised sale prices of $400.00 and $900.00 each assume 12× earnings '
                            'in the revised customer research. The starting point is in the filing [S2].')
        for draft in (self.t.draft(),dict(self.t.draft(),decision_path=path),dict(self.draft,decision_path=path)):
            directory, report = initiation.build(self.t.folder,self.t.prepare(),draft,studies=[chapter])
            front, evidence = (directory/'memo.md').read_text().split('## Evidence\n')
            self.assertIn(('standard','decision table'),unresolved(report))
            self.assertNotIn(('evidence','reader package'),unresolved(report))
            self.assertIn('Operating scenarios range',front)
            self.assertIn('-2.96%',front)
            self.assertIn('withheld',front)
            self.assertNotIn('39.1%',front)
            self.assertNotIn('$243.33',front)
            self.assertIn('illustrations only',evidence)
            if 'decision_path' in draft:
                self.assertNotIn('$243.33',evidence)
                self.assertIn('Withheld',evidence)
                self.assertIn(f"On hold · {len(report['issues'])} open findings",front)

    def test_derived_exit_passes_then_stale_cash_and_multiples_fail(self):
        data = self.t.prepare()
        directory, report = initiation.build(self.t.folder,data,self.draft)
        self.assertFalse({('standard','decision table'),('evidence','reader package'),
                          ('evidence','reader HTML')} & unresolved(report))
        record = fixture.read(directory/'standard.json')
        calc = record['economic_link']
        self.assertTrue(calc['buyer']['consistent'])
        case = record['cruxes'][0]['case']
        m = calc['horizons']['10']
        proof = dict(years=10,annual_return=m['irr'],entry=m['entry'],
                     base=data['result']['scenarios']['base']['per_share_value'],case=case,
                     case_value=data['result']['counterfactuals'][case]['per_share_value'])
        for key in ('years','annual_return','entry','base','case_value'):
            changed = dict(proof)
            changed[key] += 1
            self.assertFalse(report_eval._independent_numbers({'rebuild':changed},record,data['result']))
        # The exact first-page figures are insufficient without an earlier calculation.
        self.assertFalse(report_eval._independent_numbers({'rebuild':proof},record,data['result']))
        for r in calc['horizons'].values():
            self.assertAlmostEqual(r['sale'],r['pe']*r['eps'])
            self.assertAlmostEqual(r['entry'],.85*r['ceiling'])
            self.assertGreater(r['repriced_return'],.10)
        path = dict(study='customer',dividends=[r['dividend'] for r in calc['years']])
        for key,field in (('eps','eps'),('exit_price','sale'),('exit_pe','pe')):
            path[key] = {k:r[field] for k,r in calc['horizons'].items()}
        def derive():
            return decision_link.render(data['plan'],data['result'],record,{'S4'})[1]
        record['decision_path'] = path
        self.assertEqual(derive(),calc)
        for key in ('eps','exit_price','exit_pe'):
            path[key]['5'] += 1
            self.assertIsNone(derive())
            path[key]['5'] = calc['horizons']['5'][dict(eps='eps',exit_price='sale',exit_pe='pe')[key]]
        del record['decision_path']
        record['owner_model']['exit_pe']['10'] = 40
        self.assertIsNone(derive())
        record['owner_model']['exit_pe']['10'] = 12.5
        record['owner']['paths']['base']['dividends'] = 10
        self.assertIsNone(derive())

    def test_stale_quote_reports_missing_studies(self):
        sources = fixture.read(self.t.folder/'sources.json')
        sources[0]['data']['regularMarketPrice'] += .50
        self.t.save('sources',sources)
        directory, report = initiation.build(self.t.folder,self.t.prepare(),self.t.draft())
        self.assertIn(('evidence','quote and operating inputs'),unresolved(report))
        self.assertIn(('evidence','withheld studies'),unresolved(report))
        body = (directory/'memo.md').read_text()
        for name in ('price hurdle','advantage duration','resale analysis'):
            self.assertIn('Withheld '+name,body)

    def test_reader_and_companions_bound_to_grades(self):
        directory, report = initiation.build(self.t.folder,self.t.prepare(),self.draft)
        for name in ('memo.html','owner.json','input-map.json','analyst.json','forecast-ledger.json'):
            path = directory/name
            old = path.read_bytes()
            path.write_bytes(old+b' ')
            self.assertNotEqual(report['snapshot'],report_eval.snapshot(directory,'operating','memo.md'))
            if name=='memo.html':
                self.assertIn(('evidence','reader HTML'),unresolved(report_eval.evaluate(directory,'operating')))
            path.write_bytes(old)
        md = directory/'memo.md'
        md.write_text(md.read_text().replace('USD 42.86','USD 99.00',1))
        self.assertIn(('standard','decision table'),unresolved(report_eval.evaluate(directory,'operating')))

    def test_recycled_panel_and_thesis_switch(self):
        draft = dict(self.t.draft(),thesis='Coca-Cola remains a high-quality compounder with durable pricing power.',
                     falsifier='The thesis fails if the top 3 customers behave differently.')
        directory, report = initiation.build(self.t.folder,self.t.prepare(),draft)
        lead = (directory/'memo.md').read_text().split('\n## ',1)[0]
        self.assertIn(('standard','thesis'),unresolved(report))
        self.assertIn(self.t.thesis['thesis'],lead)
        self.assertIn(self.t.thesis['falsifier'],lead)
        self.assertIn(draft['thesis'],lead)
        for anchor in ('The effect',self.t.thesis['thesis']):
            grades = [dict(id=r['id'],grade='met',anchor=anchor,note=f'Fine as written {i:02d}')
                      for i,r in enumerate(report_eval.criteria())]
            sheet = dict(author='Writer',reviewer='One',snapshot=report['snapshot'],grades=grades)
            self.assertTrue(any(a=='judge' for a,k in unresolved(report_eval.evaluate(directory,'operating',grade_sheet=sheet))))
            with self.assertRaises(ValueError):
                complete_edition.panel(directory,[sheet,dict(sheet,reviewer='Two')])


    def test_wrong_five_year_multiple_and_growth_shortcuts(self):
        data = self.t.prepare()
        record, _ = initiation._opening(data,self.draft,initiation._owner(
            data,self.draft,{s['id'] for s in data['sources']}))
        self.assertTrue(record['economic_link'])
        for patch in (dict(exit_pe={'5':1000,'10':12.5},governing_years=5),
                      dict(buyer_growth=.0995,exit_pe={'10':756.25},extension_growth=.0995),
                      dict(extension_growth=50,extension_return=10),
                      dict(buyer_growth=-.05,buyer_roe=.0001,exit_pe={'10':3340},extension_growth=-.05)):
            with self.subTest(patch=patch):
                model = dict(self.draft['owner_model'],transition_bridge=self.draft['owner_model']['basis'],**patch)
                body, calc = decision_link.render(data['plan'],data['result'],dict(record,owner_model=model),{'S4'})
                self.assertIsNone(calc)
                self.assertIn('withheld',body)
        for text in ('Buy below $243.33 for a 39.1% annual return.',
                     'Accumulate below $243.33 for a 39.1% yield.',
                     'Fair value is $243.33, implying 39.1% per annum.'):
            draft = copy.deepcopy(self.draft)
            draft['verdicts']['price']=text
            with self.assertRaises(ValueError):
                initiation.compose(data,draft)

    def test_recomputed_reader_with_falsified_history_and_erased_gaps(self):
        from investmentideas.initiation_charts import render
        directory, _ = initiation.build(self.t.folder,self.t.prepare(),self.draft)
        result = fixture.read(directory/'valuation.json')
        trace = fixture.read(directory/'input-map.json')
        record = fixture.read(directory/'standard.json')
        body = (directory/'memo.md').read_text()
        title = '### What remains uncertain\n\n'
        self.assertTrue(record['limits'])
        for target in ('history','limits'):
            edit = copy.deepcopy(trace)
            standard = copy.deepcopy(record)
            text = body
            if target=='history':
                edit['history']['operating_margin']['values']['2025']=.99
            else:
                text = text.replace(title+'\n'.join('- '+x for x in standard['limits']),'')
                standard['limits']=[]
            (directory/'input-map.json').write_text(json.dumps(edit))
            (directory/'standard.json').write_text(json.dumps(standard))
            (directory/'memo.md').write_text(text)
            (directory/'memo.html').write_text(render(text,edit,result,self.draft['sections']))
            issues = unresolved(report_eval.evaluate(directory,'operating'))
            self.assertIn(('evidence','reader package' if target=='history' else 'uncertainties'),issues)

    def test_regenerated_html_cannot_rewrite_argument_or_source_links(self):
        from investmentideas.initiation_charts import render
        directory, report = initiation.build(self.t.folder,self.t.prepare(),self.draft)
        result = fixture.read(directory/'valuation.json')
        trace = fixture.read(directory/'input-map.json')
        record = fixture.read(directory/'standard.json')
        body = (directory/'memo.md').read_text()
        issue = ('evidence','manuscript replay')
        self.assertNotIn(issue, unresolved(report))
        for target in ('argument','sources','findings','insert'):
            data = copy.deepcopy(record)
            text = body
            if target=='argument':
                text = text.replace(self.draft['sections'][0]['paragraphs'][0], 'Enter at $243.33 [S4].', 1)
            elif target=='sources':
                text = text.replace('### Underlying research', '### Fabricated research', 1)
            elif target=='findings':
                data['findings'][0]['confidence'] = 'certain'
            else:
                text = text.replace('## Supporting studies', 'Revised entry $243.33.\n\n## Supporting studies',1)
            with self.subTest(target=target):
                self.assertTrue(text!=body or data!=record)
                (directory/'standard.json').write_text(json.dumps(data))
                (directory/'memo.md').write_text(text)
                (directory/'memo.html').write_text(render(text,trace,result,self.draft['sections']))
                issues = unresolved(report_eval.evaluate(directory,'operating'))
                self.assertNotIn(('evidence','reader HTML'),issues)
                self.assertIn(issue,issues)

    def test_regenerated_html_cannot_substitute_cash_or_forecast_rows(self):
        from investmentideas.initiation_charts import render
        draft = dict(self.draft, forecasts=self.t.draft()['forecasts'])
        directory, report = initiation.build(self.t.folder,self.t.prepare(),draft)
        result = fixture.read(directory/'valuation.json')
        trace = fixture.read(directory/'input-map.json')
        body = (directory/'memo.md').read_text()
        ledger = next(line for line in body.splitlines() if line.startswith('| 2027 |'))
        forecast = next(line for line in body.splitlines() if line.startswith('| Orders on route 0 |'))
        changed = '| 2027 | -900,000,000 | 0 | 45.00 | 600,000,000,000 | 4,000 | 450.00 |'
        for original, replacement, issue in (
                (ledger, changed, 'reader package'),
                (ledger, '', 'reader package'),
                (forecast, forecast.replace('100 cases', '900 cases'), 'forecast ledger'),
                (forecast, '', 'forecast ledger'),
                ('Annual route report |\n\n', 'Annual route report |\n'+forecast+'\n\n', 'forecast ledger')):
            with self.subTest(issue=issue, replacement=replacement):
                self.assertNotIn(('evidence',issue),unresolved(report))
                text = body.replace(original,replacement,1)
                self.assertNotEqual(text,body)
                (directory/'memo.md').write_text(text)
                (directory/'memo.html').write_text(render(text,trace,result,draft['sections']))
                issues = unresolved(report_eval.evaluate(directory,'operating'))
                self.assertNotIn(('evidence','reader HTML'),issues)
                self.assertIn(('evidence',issue),issues)



class Economics(unittest.TestCase):
    def test_financing_needs_and_the_issue_proceeds_identity(self):
        # Review's aggregate cash trough and valuation, in millions. No invented yearly ramp.
        p = dict(market_price=60,valuation_date='2026-12-15',discount_rate={'pretax_cost_of_debt':.06})
        case = dict(equity_value=139.55*400,diluted_shares=400,
                    cashflows=[dict(year=1,fcff=-800,counted_fraction=.5),
                               dict(year=2,fcff=-28000),dict(year=3,fcff=5000)])
        result = funding_scope.requirements(p,{'base':case})['base']
        self.assertEqual(result['trough'],-28400)
        self.assertAlmostEqual(result['issue_schedule'][-1]['per_share_value'],(139.55*400+28400)/(400+28400/60))
        self.assertEqual([r['proceeds'] for r in result['issue_schedule']],[400,28000])
        p['funding_resources'] = dict(as_of='2026-12-14',sources=['S1'],cash=1000,undrawn=4000)
        self.assertEqual(funding_scope.requirements(p,{'base':case})['base']['funding_gap'],23400)
        p['funding_resources']['as_of']='2026-12-16'
        with self.assertRaises(ValueError):
            funding_scope.requirements(p,{'base':case})

    def test_ordinary_valuation_exposes_financing_and_signed_working_capital(self):
        p = plan()
        self.assertNotIn('funding_requirement',valuation.evaluate(p))
        p['scenarios']['base'].update(sales_to_capital=.1)
        out = valuation.evaluate(p)
        self.assertGreater(out['funding_requirement']['base']['funding_gap'],0)
        self.assertIn('Funding review',' '.join(decision_link.model_lines(p,out)))
        p = plan()
        p['scenarios']['base'].update(working_capital_ratio=-.7)
        p['counterfactuals']={'cash_absorption':{'working_capital_ratio':.1}}
        out = valuation.evaluate(p)
        row = out['scenarios']['base']['cashflows'][0]
        self.assertEqual((row['fixed_reinvestment'],row['working_capital_change'],row['net_reinvestment']),(30,-42,-12))
        self.assertEqual(out['counterfactuals']['cash_absorption']['cashflows'][0]['net_reinvestment'],36)
        p['reported_inputs']=[dict(concept='us-gaap:OperatingLeaseLiabilityCurrent',instant='2025-12-31',value=123)]
        self.assertIn('OperatingLeaseLiabilityCurrent',' '.join(decision_link.model_lines(p,out)))

    def test_claims_from_the_dated_register_and_legacy_plan(self):
        from tools.deliver_memos import example
        from investmentideas import cash_record
        from tests.public_runner.test_cash_record import fixture as observations
        p,r,_=example('AAPL')
        self.assertIn('Midyear',' '.join(decision_link.model_lines(p,r)))
        p,sources,payload=observations()
        label='OperatingLeaseLiabilityCurrent'
        tag=dict(concept=label,instant='2026-03-31',value=543,unit='USD')
        sources[0]['data']['reported_facts']=[tag,dict(tag,instant='0000-00-00',value=888),
                                              dict(tag,filing_date='2026-12-10',value=999)]
        self.assertEqual(funding_scope.claims(p,sources),[(label,'2026-03-31','USD',543,'S8')])
        text=cash_record.study(p,{},sources,payload)['text']
        self.assertIn('Sales effect',text)
        self.assertIn('Margin effect',text)
        self.assertIn('2019–2025',text)

    def test_dated_primary_source_and_discriminating_prediction(self):
        cutoff = '2026-03-31'
        source = dict(id='S2',kind='sec_filing',source_tier='issuer_primary')
        for metadata in ({},{'published_at':'2026-04-01'},{'filingDate':'invalid'}):
            self.assertNotIn('S2',risk_review._primary([dict(source,data=dict(metadata=metadata))],cutoff)[0])
        del source['kind']
        self.assertNotIn('S2',risk_review._primary([source],cutoff)[1])
        self.assertIn('S2',risk_review._primary([dict(source,published_on=cutoff)],cutoff)[1])
        self.assertFalse(strategy_effects._threshold('Watch the top 3 customers'))
        self.assertFalse(memo_standard._measured('If top 3 customer terms change [S2]'))
        item = dict(sources=['S2'])
        self.assertFalse(strategy.paired(item,cutoff))
        c = item['comparison'] = dict(metric='retention',observed=85,unit='%',source='S2',
                                    period='2026-12-31',comparator='>',threshold=80,
                                    primary_prediction=90,alternative_prediction=75)
        self.assertTrue(strategy.paired(item,cutoff))
        c['alternative_prediction']=85
        self.assertFalse(strategy.paired(item,cutoff))
