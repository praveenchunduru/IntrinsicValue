"""Deterministic tail cases. No provider traffic or live tickers."""
from itertools import product
import json
import math
import unittest
from unittest.mock import patch

from investmentideas import core, initiation, inputs, owner_returns, owner_scenarios as calc, report_eval
from tests.public_runner import test_initiation


class EconomicStressTests(unittest.TestCase):
    def test_inventory_counts_are_not_cash_and_a_fiscal_year_is_not_a_payment(self):
        from investmentideas.risk_review import _measured
        for thing in ('stores','employees','customers','sites','orders','shares','common shares','chips','wafer starts'):
            self.assertFalse(_measured(f'Funding is due on 2 million {thing} in 2028 [S4].','maturities'))
        self.assertTrue(_measured('In 2028, $40 million comes due for the 15 stores.','maturities'))
        for term in ('supplier loan','store lease','customer note','employee obligation'):
            for amount in ('$100 million', 'EUR 200,000', '50 million USD'):
                self.assertTrue(_measured(f'The {amount} {term} comes due in 2028.', 'maturities'))
                self.assertTrue(_measured(f'An available {amount} {term}.', 'liquidity'))

    def test_numeric_boundaries(self):
        with self.assertRaises(ValueError):
            calc.repurchase_year(3,.35,0,.5)
        self.assertGreater(calc.repurchase_year(3,.35,.00001,.5)['closing'],0)
        with self.assertRaises(ValueError):
            calc.earnings_gap([1e308],[1,.98],1,.1)
        with self.assertRaises(ValueError):
            owner_returns.owner_return(1e308,[0]*10,1e308,hurdle=.1,margin_of_safety=.1)

    def test_late_filing_cannot_support_early_owner_assumptions(self):
        from tests.public_runner.test_owner_evidence import example
        plan,result,proposal = example()
        sources = [dict(id=s,source_tier='regulatory_primary',data={'metadata':{}}) for s in ('S1','S2')]
        data = dict(plan=plan,result=result,policy={},sources=sources)
        def status():
            return initiation._owner(data,dict(owner=proposal),{'S1','S2'})['status']
        self.assertEqual(status(),'incomplete')
        for row in sources:
            row['data']['metadata']['filingDate']=plan['valuation_date']
        self.assertEqual(status(),'computed')
        sources[0]['data']['metadata']['acceptanceDateTime']='2030-01-01T00:00:00Z'
        self.assertEqual(status(),'incomplete')

    def test_boundary_probability_is_not_printed_as_zero(self):
        from tests.public_runner.test_owner_evidence import example
        from investmentideas import owner_evidence
        plan,result,proposal = example()
        proposal.update(hurdle=0,margin_of_safety=0)
        for path,sale in zip(proposal['paths'].values(),(99.99,110,200)):
            basis = path['basis']
            path.clear()
            path.update(basis=basis,dividends=0,exit_price={'5':sale,'10':sale})
        text = owner_evidence.build_owner_evidence(plan,result,proposal)['markdown']
        self.assertIn('requires under 0.01%',text)

    def test_zero_weight_cases_still_reconcile_to_the_visible_table(self):
        from investmentideas import owner_evidence
        from tests.public_runner.test_owner_evidence import example
        inputs = example((0,1,0))
        evidence = owner_evidence.build_owner_evidence(*inputs)
        package = dict(ticker='TEST',owner=evidence['owner'])
        body = evidence['markdown']
        def check(text):
            return owner_evidence.verify_table(text,package,{'S1','S2'})
        self.assertTrue(check(body))
        self.assertFalse(check(body.replace('Direct | €0.00', 'Direct | €999.00')))
        self.assertFalse(check(body.replace('10.00 × 20.00','5.00 × 18.00')))
        for swap in ('Direct','10.00 × 10.00','-20.00 × -20.00'):
            self.assertFalse(check(body.replace('5.00 × 20.00',swap)))
        self.assertFalse(check(body.replace('the return hurdle','the wrong hurdle')))
        package['owner']['5']['scenarios'][0]['exit_price'] = 999
        self.assertFalse(check(body))
        package['owner']['5']['scenarios'][0]['exit_price'] = 0
        package['owner']['ticker'] = 'ELSE'
        self.assertFalse(check(body))
        package['owner']['ticker'] = 'TEST'
        package['owner']['path_basis']['base'] = 'An unrelated attribution [S999].'
        self.assertFalse(check(body))

    def test_pre_funded_exit_and_total_loss(self):
        for payout, sale, expected in [([0]*10, 0, -1.), ([100]+[0]*9, 0, 0.),
                                        ([110]+[0]*9, 0, .1), ([0]*10, 1e26, 10**2.4-1),
                                        ([0]*10, 1e-18, .01-1)]:
            result = owner_returns.owner_return(100, payout, sale, hurdle=.09, margin_of_safety=.15)
            self.assertAlmostEqual(result['irr'], expected, places=10)

    def test_multiple_tax_and_award_grid(self):
        # Independently reconstruct the use of every dollar and end share count.
        # A high cash release can imply retirement of all shares. That is a
        # liquidation, which an ongoing share model must never present as EPS.
        for scale, pe, invest, issue, tax in product((1e-5,1.,1e6), (.25,1,8,16,40,100),
                                                     (-100,0,25,99,100,110), (0,1,5), (0,.01,.2)):
            opening = 20*scale
            income = 100*scale
            extra = issue*4*scale
            budget = (income-invest*scale+extra)/(1+tax)
            def calculate():
                return calc.repurchase_year(opening,income,invest*scale,pe,issue=issue*scale,
                                            noncash_expense=extra/4,proceeds=extra*.75,excise=tax)
            # At zero closing shares, average shares are half of opening.
            capacity = (opening+issue*scale)*pe*income/(opening/2)
            if budget < 0 or budget >= capacity:
                with self.assertRaises(ValueError):
                    calculate()
                continue
            row = calculate()
            self.assertGreater(row['closing'],0)
            self.assertAlmostEqual((opening+issue*scale-row['retired'])/scale,row['closing']/scale)
            self.assertAlmostEqual(row['sale']*(opening+row['closing'])/(2*income),pe)
            self.assertAlmostEqual(row['sale']*row['retired']/scale,budget/scale)

    def test_fade_against_incremental_value_creation(self):
        # Independent residual-income identity. Each investment creates a
        # perpetuity worth investment times (marginal return / cost - 1).
        for g, r, cost, n in product((0,.01,.06,.12),(.02,.05,.10,.30),(.04,.08,.10,.15),(0,1,5,12,50)):
            result = calc.investment_fade(100,g,r,cost,n)
            independent = 100/cost
            for t in range(n):
                earned = cost+(1-t/n)*(r-cost)
                amount = 100*(1+g)**t*g/earned
                independent += amount*(earned/cost-1)/(1+cost)**(t+1)
            self.assertTrue(math.isclose(independent,result['continuing_value'],abs_tol=1e-7,rel_tol=1e-10))
            if n and g>r:
                self.assertLess(result['schedule'][0]['cash'],0)
            if r<cost and g and n:
                self.assertLess(result['continuing_value'],100/cost)

    def test_probability_inversion_and_interim_distributions(self):
        for cash, hurdle, safety, target in product((0,1,20,60), (0,.09,.3), (0,.15,.90), (5,50,150,500)):
            def receipts(dividends,sale):
                return owner_returns.owner_return(target,dividends,sale,hurdle=hurdle,margin_of_safety=safety)
            cases = {'cash':receipts([cash]*5,0), 'sale':receipts([0]*5,200)}
            test = calc.hurdle_bounds(cases)
            small,large = sorted((sum(cash/(1+hurdle)**t for t in range(1,6)),200/(1+hurdle)**5))
            for field, requirement in [('raw',target), ('buffered',target/(1-safety))]:
                w = test[field]
                if w is None:
                    self.assertLess(large,requirement)
                elif w==0:
                    self.assertGreaterEqual(small+1e-10,requirement)
                else:
                    self.assertTrue(0<w<=1)
                    self.assertAlmostEqual((1-w)*small+w*large,requirement)


class UnsupportedCompanyTests(unittest.TestCase):
    setUpClass = classmethod(test_initiation.InitiationTests.setUpClass.__func__)
    setUp = test_initiation.InitiationTests.setUp
    save = test_initiation.InitiationTests.save
    prepare = test_initiation.InitiationTests.prepare

    def test_unused_future_source_cannot_reach_the_writer(self):
        data = self.prepare()
        self.assertFalse(initiation._unavailable_sources(data))
        for stamp in ('2099-12-31','2021-12-31defective'):
            sources = json.loads(self.original['sources.json'])
            sources.append(dict(id='S909',kind='issuer_event',title='Later release',data={},published_at=stamp))
            self.save('sources',sources)
            data = self.prepare()
            self.assertEqual(initiation._unavailable_sources(data),['S909'])
            with patch.object(core,'Router') as router, self.assertRaisesRegex(ValueError,'publication dates'):
                initiation._generate(self.folder,data,1)
            router.assert_not_called()
            self.assertFalse((self.folder/'initiation-stage.json').exists())

    def test_conflicting_codes_do_not_depend_on_order_or_serialization(self):
        def filing(code):
            return dict(source_tier='regulatory_primary',data=dict(metadata=dict(sic=code)))
        for code, expected in (('6021','bank'), ('6331','insurer')):
            for raw in (int(code), ' '+code+' ', code):
                for sources in ([filing('5411'),filing(raw)], [filing(raw),filing('5411')]):
                    self.assertEqual(inputs.operating_company_gate(sources,{})['financial_institution'],expected)
        for code in ('6324','6099','5411'):
            self.assertIsNone(inputs.operating_company_gate([filing(code)],{})['financial_institution'])

    def test_relabeling_an_imported_model_cannot_clear_issuer_or_trigger_charges(self):
        for sic in (6021,' 6331 ','6798'):
            sources = json.loads(self.original['sources.json'])
            source = next(s for s in sources if s.get('source_tier')=='regulatory_primary')
            source['data'].setdefault('metadata',{})['sic'] = sic
            self.save('sources',sources)
            evaluation = report_eval.evaluate(self.folder,'operating')
            self.assertTrue(any(x['id']=='issuer family' for x in evaluation['issues']))
            data = self.prepare()
            with patch.object(core,'Router',side_effect=AssertionError('Must not access the provider')):
                with self.assertRaisesRegex(ValueError,'different valuation model'):
                    initiation._generate(self.folder,data,1)
            self.assertFalse(self.stage.exists())
        self.request.assert_not_called()

    def test_foreign_archive_path_cannot_masquerade_as_issuer_support(self):
        sources = json.loads(self.original['sources.json'])
        sources.append(dict(id='S99999',source_tier='regulatory_primary',kind='filing_supplement',
                            url='https://www.sec.gov/Archives/edgar/data/12345678/document.htm',data={}))
        self.save('sources',sources)
        review = report_eval.evaluate(self.folder,'operating')
        self.assertTrue(any(i['id']=='issuer' and 'archive' in i['reason'] for i in review['issues']))

    def test_all_non_operating_routes_remain_on_hold(self):
        for family in report_eval.FAMILIES.keys()-{'operating'}:
            review = report_eval.evaluate(self.folder,family)
            self.assertTrue(any(i['id']=='scope' for i in review['issues']))
            self.assertEqual(review['decision'],'hold')
