"""Economic invariants. Run with no provider, credentials or ticker-dependent rules."""
import copy
import json
import unittest

from investmentideas import decision_link, owner_cash, pipeline
from investmentideas.owner_returns import owner_return
from tools import deliver_memos as delivery


class OwnerCash(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p,cls.v,_ = delivery.example('KO')
        cls.draft = json.loads((delivery.FIXTURES/'decision/initiation-ko.json').read_text())
        cls.owner = dict(cls.draft['owner'],quote_date='2026-11-25',hurdle=.10,
                         margin_of_safety=.15,currency='USD')
        cls.model = cls.draft['owner_model']
        cls.control = decision_link.derive(cls.p,cls.v,cls.owner,cls.model)

    def test_debt_and_stakes_change_price_in_expected_directions(self):
        entry = self.control['governing']['entry']
        p = copy.deepcopy(self.p)
        add = p['net_debt_bridge']['debt']
        for holder in (p,p['reported_inputs']):
            holder['actuals']['net_debt'] += add
            holder['net_debt_bridge']['debt'] += add
            holder['net_debt_bridge']['net_debt'] += add
        p['discount_rate']['financial_debt']['value'] += add
        double = decision_link.derive(p,pipeline._evaluate(p),self.owner,self.model)
        self.assertLess(double['governing']['entry'],entry-4)
        self.assertGreater(double['bridge']['interest'],self.control['bridge']['interest'])
        p = copy.deepcopy(self.p)
        p['actuals']['nonoperating_assets'] += 50e9
        rich = decision_link.derive(p,pipeline._evaluate(p),self.owner,self.model)
        # Annual cash yield, plus the original principal exactly once at sale.
        income_pv = sum(self.control['bridge']['cash_rate']/1.1**t for t in range(1,11))
        expected = .85*50e9/self.v['scenarios']['base']['diluted_shares']*(income_pv + 1/1.1**10)
        self.assertAlmostEqual(rich['governing']['entry']-entry, expected)

    def test_net_cash_legacy_constant_discount_rates(self):
        p,v,_ = delivery.example('AAPL')
        b = v['scenarios']['base']
        i = owner_cash.assumptions(p,b)
        self.assertLess(i['bridge']['interest'],0)
        self.assertGreater(owner_cash.price(i,self.owner)['horizons']['10']['entry'],0)
        self.assertAlmostEqual(i['periods'][-1]['enterprise']/b['terminal_enterprise_value'],1)

    def test_decimal_payout_roundoff_does_not_trigger_a_financing_hold(self):
        inputs = dict(periods=[dict(income=7e6, investment=0, equity=70e6)]*10,
                      shares=100e6, initial_income=7e6, bridge=dict(per_share_value=.7), quote=.7)
        paid = owner_cash.alternative(inputs, self.owner, [.07]*10, 'fixed_shares', 0.)
        self.assertEqual(paid['funding'], 0.)
        self.assertEqual(paid['years'][-1]['closing'], 100e6)
        # A real one-cent aggregate deficit still needs financing.
        first = owner_cash._path(inputs, .7, payout=[.0700000001]*10)[0]
        self.assertAlmostEqual(first['funding'], .01)

    def test_zero_operating_tail_can_leave_positive_cash_at_sale(self):
        from investmentideas import valuation
        plan = dict(valuation_date='2024-01-01', market_price=120,
                    actuals=dict(net_debt=-50, other_equity_claims=0),
                    net_debt_bridge=dict(as_of='2024-01-01', debt=0,
                                         selected_cash_and_nonoperating_investments=50),
                    discount_rate=dict(financial_debt=0, finance_lease_debt=0,
                                       pretax_cost_of_debt=.07, risk_free_rate=.04, marginal_tax_rate=.20))
        base = valuation._project(dict(plan['actuals'], revenue=100, shares_outstanding=1),
                                  dict(wacc=.10, terminal_growth=.02, terminal_roic=.02,
                                       ebit_margins=[.2]*10, growth_rates=[0]*10,
                                       sales_to_capital=1, tax_rate=.25))
        self.assertEqual(base['terminal_enterprise_value'], 0.)
        inputs = owner_cash.assumptions(plan, base)
        ten = owner_cash.price(inputs, self.owner)['horizons']['10']
        self.assertAlmostEqual(ten['sale'], 50.)
        receipts = sum(16.60/1.1**n for n in range(1,11)) + 50/1.1**10
        self.assertAlmostEqual(ten['entry'], receipts*.85)

    def test_writer_cannot_set_the_reference_price(self):
        c = self.control
        for change in (dict(mode='fixed_shares'),dict(buyer_roe=.60,exit_pe={'10':(1-.04/.60)/.06}),
                       dict(entry_after_tax_interest=-500e6,after_tax_interest=[-500e6]*10),
                       dict(investment_rate=.25,investment_income=1e9,zero_yield=True,capped_issue=True)):
            self.assertEqual(decision_link.derive(self.p,self.v,self.owner,
                                                 dict(self.model,**change))['horizons'],c['horizons'])
        owner = copy.deepcopy(self.owner)
        owner['paths']['base']['dividends'] = 1.
        fixed = decision_link.derive(self.p,self.v,owner,dict(self.model,mode='fixed_shares'))
        self.assertEqual(fixed['horizons'],c['horizons'])
        rows = fixed['policy_test']['years']
        retained = sum(r['income']-r['investment']-r['opening'] for r in rows)
        self.assertAlmostEqual(rows[-1]['sale']-c['governing']['sale'],retained/rows[-1]['closing'])

    def test_dividend_only_years_still_reprice_the_sale(self):
        # At a $100 purchase price the premium vanishes. Ten dollars each
        # year and a $100 resale earn exactly 10% at either horizon.
        inputs = dict(periods=[dict(income=10, investment=0, equity=100)]*10,
                      shares=1, initial_income=10, bridge=dict(per_share_value=100))
        for quote in (80, 120):
            at_quote = dict(inputs, quote=quote)
            for calc in (owner_cash.price(at_quote, self.owner, mode='repurchase', repurchase_share=0.),
                         owner_cash.alternative(at_quote, self.owner, [10]*10, 'repurchase', 0)):
                self.assertAlmostEqual(calc['horizons']['5']['sale'], (quote+100)/2)
                for horizon in ('5', '10'):
                    row = calc['horizons'][horizon]
                    self.assertAlmostEqual(row['ceiling'], 100.)
                    self.assertAlmostEqual(row['entry'], 85.)

    def test_sale_and_repurchase_settle_together(self):
        c = self.control
        for case in (c,c['policy_test']):
            for h in (5,10):
                table = case['horizons'][str(h)]
                rows = case['years'][:h]
                self.assertEqual(table['sale'],rows[-1]['sale'])
                self.assertEqual(table['pe'],rows[-1]['pe'])
                for r in rows:
                    self.assertAlmostEqual((r['opening']+r['issued']-r['closing'])*r['sale'],
                                           r['spend'],delta=.001)
                m = owner_return(self.p['market_price'],[r['dividend'] for r in rows],
                                 table['sale'],hurdle=.1,margin_of_safety=.15)
                self.assertAlmostEqual(m['irr'],table['irr'])
                price = sum(x/(1.10**i) for i,x in enumerate(table['ceiling_dividends'],1))
                price += table['ceiling_sale']/1.10**h
                self.assertAlmostEqual(price,table['ceiling'])
        five = decision_link.derive(self.p,self.v,self.owner,dict(self.model,governing_years=5))
        self.assertNotEqual(five['governing']['entry'],c['governing']['entry'])

    def test_first_and_last_anniversary(self):
        b = self.v['scenarios']['base']
        elapsed = b['stub_years']
        rows = self.control['years']
        for i, after in [(0,b['cashflows'][1]['fcff']), (9,b['terminal_fcff'])]:
            fcff = b['cashflows'][i]['fcff']*(1-elapsed)+after*elapsed
            bridge = self.control['bridge']
            self.assertAlmostEqual(fcff, rows[i]['income']-rows[i]['investment']+
                                   bridge['interest']-bridge['investment_income'],delta=.01)
        for key,case in self.v['counterfactuals'].items():
            cal = owner_cash.price(owner_cash.assumptions(self.p,case),self.owner)
            self.assertEqual(cal['horizons'],self.control['disputes'][key]['horizons'])

    def test_issues_cannot_charge_new_investors_for_their_own_capital(self):
        x = dict(periods=[dict(income=0,investment=100,equity=7800)],
                 shares=100,quote=99,bridge=dict(per_share_value=95))
        row, = owner_cash._path(x,99)
        self.assertEqual(row['issue_price'],77)
        self.assertAlmostEqual(row['sale'],77)
        x['periods'][0]['equity']=100
        with self.assertRaises(ValueError):
            owner_cash._path(x,99)

    def test_both_builds_reprice_and_funding_cannot_lift_sale(self):
        entries = []
        for ret in (.14,.079):
            p = copy.deepcopy(self.p)
            for name,shift in zip(('bear','base','bull'),(-.04,0,.02)):
                s=p['scenarios'][name]
                s['growth_rates']=[.15+shift]*5+[.06+shift]*5
                s['sales_to_capital']=s['sales_to_capital_path']=[ret/(.315*.81)]*10
                s['ebit_margins']=[.285 if name=='bear' else .315]*10
            c = decision_link.derive(p,pipeline._evaluate(p),self.owner,self.model)
            self.assertGreater(c['policy_test']['funding'],0)
            for r in c['years']:
                if r['issued']:
                    self.assertAlmostEqual(r['issue_price'],r['sale'])
                    self.assertAlmostEqual(r['funding'],r['issued']*r['issue_price'],delta=.01)
                    self.assertLess(r['sale'],r['equity']/r['opening'])
            entries.append(c['governing']['entry'])
        self.assertGreater(c['funding'],0)
        self.assertGreater(entries[0],entries[1])

    def test_later_cash_does_not_fund_an_earlier_deficit(self):
        from investmentideas import balance_roll
        p = copy.deepcopy(self.p)
        for scenario in p['scenarios'].values():
            scenario['sales_to_capital'] = scenario['sales_to_capital_path'] = [.27]+[1.2]*9
        v = pipeline._evaluate(p)
        owner = copy.deepcopy(self.owner)
        owner['paths']['base']['dividends'] = 1
        c = decision_link.derive(p,v,owner,self.model)
        self.assertEqual(c['funding'],0.)
        self.assertGreater(c['interim'],26e6)
        record = dict(economic_link=c,owner=owner,owner_model=self.model)
        self.assertIn('interim funding',dict(decision_link.issues(p,v,record)))
        del p['valuation_timing']
        self.assertTrue(balance_roll.issues(p,pipeline._evaluate(p)['scenarios']['base']))

    def test_dispute_alone_can_require_equity_or_temporary_financing(self):
        owner = copy.deepcopy(self.owner)
        owner['paths']['base']['dividends'] = 1.
        model = {k:v for k,v in self.model.items() if 'interest' not in k and not k.startswith('extension_')}
        record = dict(owner=owner,owner_model=model)
        key = 'recurring_charges_margin'
        for margins, equity, interim in (([.29]*10, None, None),
                                         ([.29,.29,.055]+[.28]*7, None, '$22.1M'),
                                         ([.25,.29]+[.04]*3+[.28]*5, '$1.5B', '$54.8M')):
            with self.subTest(margins=margins):
                p = copy.deepcopy(self.p)
                p['counterfactuals'][key]['ebit_margins'] = margins
                result = pipeline._evaluate(p)
                # Isolate this dispute from the other case's elapsed surplus.
                result['counterfactuals'] = {key: result['counterfactuals'][key]}
                self.assertNotIn('funding_requirement',result)
                text, calc = decision_link.render(p,result,record,{'S4'})
                for path in (calc,calc['policy_test']):
                    self.assertEqual((path['funding'],path['interim']),(0.,0.))
                # Keep the trailing accounts available so the only change is dispute financing.
                findings = dict(decision_link.issues(p,result,dict(record,economic_link=calc),
                                                     sources=delivery.load('KO','sources')))
                expected = {'investment income'}
                if equity:
                    expected.add('financing/'+key)
                    self.assertIn('Recurring charges margin requires '+equity+' in new equity',text)
                if interim:
                    expected.add('interim funding/'+key)
                    self.assertIn('Recurring charges margin needs temporary financing of up to '+interim,text)
                self.assertEqual(set(findings),expected)
                self.assertEqual('**Dispute financing.**' in text,bool(equity or interim))
                self.assertEqual(calc['governing'],self.control['governing'])

    def test_dispute_discloses_elapsed_cash_separately_from_later_funding(self):
        key = 'recurring_charges_margin'
        record = dict(owner=self.owner, owner_model=self.model)
        for margin, impact in ((-.4, '$8.3B of extra debt'), (.4, '$11.6B of net cash flow')):
            with self.subTest(margin=margin):
                plan = copy.deepcopy(self.p)
                plan['counterfactuals'][key]['ebit_margins'] = [margin]+[.28]*9
                result = pipeline._evaluate(plan)
                text, calc = decision_link.render(plan,result,record,{'S4'})
                flags = dict(decision_link.issues(plan,result,dict(record,economic_link=calc)))
                self.assertIn(impact+' before purchase', flags['opening balance/'+key])
                if margin > 0:
                    self.assertIn('equity value in this case', flags['opening balance/'+key])
                self.assertIn(flags['opening balance/'+key], text)
                if margin < 0:
                    self.assertIn('$2.4B', flags['interim funding/'+key])
                self.assertEqual(calc['governing'],self.control['governing'])

    def test_hurdle_change_keeps_a_separately_supported_illustration(self):
        policy = dict(self.owner,hurdle=.08)
        linked = decision_link.derive(self.p,self.v,policy,self.model)
        self.assertAlmostEqual(linked['buyer']['illustrative_hurdle'],.10)
        self.assertGreater(linked['governing']['entry'], self.control['governing']['entry'])
        self.assertEqual(linked['governing']['irr'], self.control['governing']['irr'])

    def test_persistence_comparisons_reach_both_owner_horizons(self):
        comparisons = self.control['return_comparisons']
        fade = self.v['convention_panel']['rows']
        actual = next(c['per_share_value'] for c in fade if c['name']=='competitive_advantage_period_industry_fade')
        self.assertAlmostEqual(comparisons['Industry fade over 20 years']['value'], actual)
        self.assertEqual(comparisons['At the cost of capital']['horizons'], self.control['horizons'])
        for h in ('5','10'):
            self.assertGreater(comparisons['Reported median held at 18.22%']['horizons'][h]['entry'],
                               self.control['horizons'][h]['entry'])

    def test_delivery_catches_one_cent_and_same_id_reason(self):
        pinned=json.loads((delivery.FIXTURES/'decision/initiation-ko-reference.json').read_text())
        evaluation=dict(issues=pinned['issues'],decision='hold',judgment=dict(status='unreviewed'))
        body,c=decision_link.render(self.p,self.v,dict(owner=self.owner,owner_model=self.model),{'S4'})
        self.assertIsNotNone(c)
        from investmentideas import owner_evidence, initiation
        body = initiation._hold_line(len(pinned['issues']))+'\n\n'+owner_evidence.hold_prices(body)
        delivery.check_reference(evaluation,c,body)
        with self.assertRaisesRegex(ValueError,'reader table'):
            delivery.check_reference(evaluation,c,body.replace('Withheld','$30.55'))
        with self.assertRaisesRegex(ValueError,'reader table'):
            delivery.check_reference(evaluation,c,body.replace('On hold','Approved'))
        with self.assertRaisesRegex(ValueError,'trading threshold'):
            delivery.check_reference(evaluation,c,body+'\n## Notes\nBuy below $23.45.')
        c['horizons']['10']['entry']+=.01
        with self.assertRaisesRegex(ValueError,'entry changed'):
            delivery.check_reference(evaluation,c,body)
        evaluation['issues'][0]['reason']+=' changed'
        with self.assertRaisesRegex(ValueError,'findings changed'):
            delivery.check_reference(evaluation,self.control,body)
