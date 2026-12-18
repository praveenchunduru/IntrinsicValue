"""Check both the claims and the numbers that reach a reader on a held copy."""
import json
import unittest
from unittest.mock import patch

from investmentideas import decision_brief as brief, decision_link, initiation_charts
from tools import deliver_memos as delivery


class DecisionPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan,cls.result,_ = delivery.example('KO')
        draft = json.loads((delivery.FIXTURES/'decision/initiation-ko.json').read_text())
        cls.owner = dict(draft['owner'],quote_date='2026-11-25',hurdle=.10,margin_of_safety=.15,currency='USD')
        cls.model = draft['owner_model']
        cls.link = decision_link.derive(cls.plan,cls.result,cls.owner,draft['owner_model'])

    def test_inclusive_hurdle_allows_irr_solver_noise_only(self):
        self.assertTrue(brief._meets(.08999999999999986,.09))
        self.assertFalse(brief._meets(.08999999,.09))
        self.assertTrue(brief._meets(.09,.09))

    def test_solved_sale_exactly_covers_hurdle_after_actual_distributions(self):
        price = self.plan['market_price']
        for n in (5,10):
            test = brief.exit_test(price,dict(self.link,governing_years=n),.1)
            flows = [row['dividend'] for row in self.link['years'][:n]]
            flows[-1] += test['required_sale']
            self.assertAlmostEqual(sum(c/1.1**t for t,c in enumerate(flows,1)),price)
            self.assertAlmostEqual(test['required_pe']*self.link['years'][n-1]['eps'],test['required_sale'])
            self.assertGreater(test['required_sale'],test['sale'])

    def test_no_negative_required_price_or_multiple_on_losses(self):
        link = dict(governing_years=1,years=[dict(dividend=12)],
                    horizons={'1':dict(sale=1,eps=-1,irr=.3,held_irr=None)})
        info = brief.exit_test(10,link,.10)
        self.assertEqual(info['required_sale'],0)
        self.assertIsNone(info['required_pe'])
        self.assertIn('Distributions alone',brief._exit_text(info,'USD'))

    def test_market_claim_uses_only_solved_like_for_like_shifts(self):
        rows = brief.market_test(self.result)
        self.assertEqual({r['metric'] for r in rows},{'revenue_growth','ebit_margin'})
        self.assertIn('16.6%',brief._market_text(rows))
        self.assertIn('66.8%',brief._market_text(rows))
        raw = self.result['price_requirements']['rows']
        for change in (dict(status='unresolved'),dict(kind='constant'),dict(house_path={}),
                       dict(needed_path=dict(over_forecast=2,years=999,measure='average'))):
            edited = dict(price_requirements=dict(rows=[dict(r,**change) for r in raw]))
            self.assertEqual(brief.market_test(edited),[])

    def test_strategy_to_annual_return_and_distinct_later_price_work(self):
        key='recurring_charges_margin'
        change = self.result['counterfactuals'][key]['per_share_value']-self.result['scenarios']['base']['per_share_value']
        selected = dict(status='measured',method='pricing_power',counterfactual=key,
                        threshold='Charges exceed 3% of sales.',review_by='2029-01-01',source_refs=['S1'],delta=change)
        result = dict(self.result,strategy_effects=[selected])
        record = dict(economic_link=self.link,owner=self.owner)
        facts,lead,appendix = brief.layers(self.plan,result,record,'Supporting cash details.',comparable=True)
        rate = self.link['disputes'][key]['horizons']['10']['irr']
        self.assertLess(rate,self.link['horizons']['10']['irr'])
        self.assertEqual(facts['strategy'][0]['annual_return'],rate)
        self.assertIn(f'{rate:.2%}', '\n'.join(appendix))
        self.assertIn('2029-01-01', '\n'.join(appendix))
        self.assertIn(f'{rate:.1%}', '\n'.join(lead))
        self.assertIn('Supporting cash details.',appendix)
        self.assertNotIn('Supporting cash details.',lead)
        self.assertIn('capital_free',facts)
        trial = dict(self.link,disputes={key:dict(horizons={'10':dict(irr=.11)},funding=50,interim=0)})
        effects,lines,_ = brief._strategy(result,trial,facts['sale'],'USD')
        self.assertTrue(effects[0]['crosses_hurdle'])
        self.assertIn('requires financing',lines[-1])

    def test_stale_bridge_and_unfunded_growth_visible_on_held_opening(self):
        record = dict(owner=self.owner,economic_link=dict(self.link,interim=500))
        with patch('investmentideas.balance_roll.issues',return_value=['stale']):
            facts,lead,_ = brief.layers(self.plan,self.result,record,'',comparable=False)
        self.assertNotIn('market',facts)
        for text in ('historical quote','reconciliation','outside financing'):
            self.assertIn(text,' '.join(lead))

    def test_dispute_chart_replaces_only_exact_four_column_table(self):
        trace=dict(cruxes=[dict(case='entry',delta=-2,base=30,per_share_value=28)])
        title='Orders <fall> & rivals gain'
        table = ('| Dispute | Base | Case | Change per share vs base |\n|---|---:|---:|---:|\n'
                 '| '+title+' | USD 30.00 | USD 28.00 | USD -2.00 |')
        def render(text):
            return initiation_charts.render('# Example\n\n'+text+'\n\n## '+title+'\n\nBody',
                                            trace,dict(currency='USD'),[dict(title=title,case='entry')])
        html = render(table)
        self.assertEqual(html.count('USD -2.00'),1)
        self.assertIn('USD 30.00</td><td class="r">USD 28.00',html)
        self.assertEqual(html.count('Change per share vs base'),1)
        self.assertNotIn('<fall>',html)
        changed = render(table.replace('28.00','29.00'))
        self.assertIn('USD 29.00',changed)
        self.assertNotIn('USD 28.00',changed)

    def test_observation_is_not_a_recommendation_and_does_not_mask_one(self):
        for observation in ('A return on new equity of 15% [S1].','Return on invested capital was 12%.',
                            'The EPS entry of $3.13 comes from the earnings table.'):
            self.assertFalse(decision_link._asserted(observation))
            for claim in ('I would review near $38.', 'Reopen the case at USD 54.', 'Revisit around £28.',
                          'Review if price falls to $42.', 'Buy the shares at $42.', 'Entry around $33.',
                          'Buy price around $33.', 'Add below $33.', 'REVIEW KO AT $27.', 'Reconsider KO under $42.', 'BUY AT $42.', 'BUY BELOW $42.'):
                self.assertTrue(decision_link.entry_claim(observation+' '+claim))
                self.assertTrue(decision_link._asserted(observation+' '+claim))

    def test_hold_covers_entry_synonyms_in_table_headings(self):
        for heading in ('Revisit at','Buy at or below','Reconsider near','Review around'):
            self.assertTrue(decision_link.entry_claim(f'| Horizon | {heading} |\n|---|---|\n| 5y | $25 |'))

    def test_frozen_first_fiscal_year_reconciles_to_quote(self):
        from investmentideas import valuation
        import copy
        untouched = copy.deepcopy(self.plan)
        forward = brief.forward_test(self.plan,self.result)
        self.assertEqual(len(forward),2)
        normal,_,_ = valuation.materialize(copy.deepcopy(self.plan))
        actuals,cases,price = valuation._validated(normal)
        for change in forward:
            self.assertEqual(change['years'],9)
            field = 'ebit_margins' if change['metric']=='ebit_margin' else 'growth_rates'
            v = copy.deepcopy(cases['base'])
            v[field][1:] = [x+change['shift'] for x in v[field][1:]]
            revised = valuation._project(actuals,v)
            self.assertAlmostEqual(revised['per_share_value'],price)
            self.assertEqual(revised['cashflows'][0],self.result['scenarios']['base']['cashflows'][0])
        self.assertEqual(untouched,self.plan)
        with patch('investmentideas.valuation._roots',return_value=[.01,.05]):
            self.assertEqual(brief.forward_test(self.plan,self.result),[])

    def test_same_exit_value_and_different_shares_after_cheap_buybacks(self):
        record = dict(owner=self.owner,owner_model=self.model,economic_link=self.link)
        base = self.result['scenarios']['base']
        timing = brief.buyback_timing(self.plan,base,record)
        self.assertAlmostEqual(timing['even']['irr'],self.link['policy_test']['horizons']['10']['irr'])
        for name in ('early','late'):
            r = timing[name]
            self.assertAlmostEqual(r['sale']*r['closing']/timing['even']['sale']/timing['even']['closing'],1.)
        self.assertLess(timing['early']['closing'],timing['late']['closing'])
        self.assertGreater(timing['early']['irr'],timing['late']['irr'])
        fixed = dict(record,owner_model=dict(self.model,mode='fixed_shares'))
        self.assertIsNone(brief.buyback_timing(self.plan,base,fixed))

    def test_low_interim_marks_can_help_a_continuing_owner_at_the_same_exit_multiple(self):
        record = dict(owner=self.owner,owner_model=self.model,economic_link=self.link)
        trials = brief.multiple_recovery(self.plan,self.result,record)
        base = next(row for row in trials if row['case']=='base')
        self.assertLess(base['middle'],base['opening'])
        constant,reset = base['constant'],base['recovery']
        self.assertLess(reset['shares'],constant['shares'])
        self.assertGreater(reset['irr'],constant['irr'])
        self.assertAlmostEqual(constant['shares']*constant['sale']/(reset['shares']*reset['sale']),1.)
        self.assertLess(reset['buffered_sale'],reset['sale'])
        self.assertLess(reset['buffered_irr'],reset['irr'])
        self.assertEqual(reset['covers_buffer'],reset['buffered_irr']>=self.owner['hurdle'])
        no_discount = dict(record,owner=dict(self.owner,margin_of_safety=0.))
        flat = next(r for r in brief.multiple_recovery(self.plan,self.result,no_discount) if r['case']=='base')
        for key in ('constant','recovery'):
            for field in ('sale','irr'):
                self.assertAlmostEqual(flat[key]['buffered_'+field],base[key][field])
        fixed = dict(record,owner_model=dict(self.model,mode='fixed_shares'))
        self.assertEqual(brief.multiple_recovery(self.plan,self.result,fixed),[])
