"""A synthetic supplier and fictional losses against an unchanged historical model."""
from copy import deepcopy
import unittest

from investmentideas import supply_chain as module
from tools import deliver_memos


def evidence():
    return dict(id='S21', source_tier='issuer_primary', kind='issuer_event',
                data=dict(published_on='2026-10-05', excerpts=[dict(text=(
                    'The Juno facility supplies all boards to the Pacific region. '
                    'Its customer contracts allow a second source at no more than 1% extra cost.'))]))


def hearing():
    return dict(materiality='material',source='S21',anchor='Juno facility supplies all boards',
                dependency='The Pacific assembly plants need Juno control boards [S21].',
                concentration='The region depends on a single packaging facility.',
                substitution='A contract caps second-source premiums but qualification timing is unclear [S21].',
                funding='The buyer could need cash for safety stocks before resuming shipments.',
                demand='Duplicate orders can hide cancelled projects and leave unfinished boards.',
                impact='A lost month could erase 8% of annual production before catch-up [S21].',
                indicator='The quarterly filing shows more than 45 days of inventory.',
                review_by='2027-03-15',case='bear',driver='revenue_growth')


class SupplyChainTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan, cls.result, _ = deliver_memos.example('KO')

    def check(self, record, sources=None, result=None):
        return module.review(self.plan,self.result if result is None else result,
                             [evidence()] if sources is None else sources,record)

    def test_reproduces_saved_changes_and_separates_conditional_loss(self):
        row = hearing()
        old = deepcopy((self.plan,self.result,row))
        base = self.result['scenarios']['base']
        bear = self.result['scenarios']['bear']
        for driver in ('revenue_growth','ebit_margin','sales_to_capital'):
            out = self.check(dict(row,driver=driver))
            self.assertFalse(out['issues'],out['issues'])
            self.assertIn('full case',out['markdown'])
            effect = out['effect']
            self.assertLess(effect['after'],effect['before'])
            self.assertEqual(effect['driver'],driver)
            self.assertEqual(effect['fcff_before'],base['cashflows'][0]['fcff'])
            self.assertEqual(effect['fcff_after'],bear['cashflows'][0]['fcff'])
            self.assertEqual(effect['delta'],bear['per_share_value']-base['per_share_value'])
        self.assertEqual(old,(self.plan,self.result,row))

    def test_reinvestment_can_fall_faster_than_profit(self):
        out = self.check(dict(hearing(),case='slower_volume_growth'))
        self.assertEqual(out['status'],'review')
        self.assertLess(out['effect']['delta'],0)
        self.assertGreater(out['effect']['fcff_after'],out['effect']['fcff_before'])

    def test_rejects_unknown_unrelated_optimistic_and_stale_cases(self):
        for trial in [dict(case='base'),dict(case='upside'),dict(case='bull'),
                      dict(case='recurring_charges_margin'),dict(driver='wacc'),
                      dict(per_share_value=44),dict(probability=.2)]:
            with self.subTest(trial=trial):
                self.assertTrue(self.check(dict(hearing(),**trial))['issues'])
        result = deepcopy(self.result)
        result['scenarios']['bear']['per_share_value'] *= .5
        self.assertIsNone(self.check(hearing(),result=result)['effect'])

    def test_low_materiality_requires_grounded_bound_and_no_invented_case(self):
        item = dict(hearing(),materiality='low',impact=(
            'Locked alternate capacity limits incremental board costs to 1% [S21].'))
        self.assertTrue(self.check(item)['issues'])
        del item['driver'],item['case']
        clean = self.check(item)
        self.assertFalse(clean['issues'],clean['issues'])
        self.assertIsNone(clean['effect'])
        for impact in ('No material risk for FY2027 [S21].','The maximum cost increase is 1%.',
                       'The company has 2 suppliers of ordinary printing paper [S21].',
                       'Both sites rely on the same 100% concentrated source [S21].',
                       'The supplier accounts for at most 90% of all components [S21].',
                       'All matters will be examined in the next 10-Q [S21].',
                       'See page 43 of the annual 10-K [S21].'):
            self.assertTrue(self.check(dict(item,impact=impact))['issues'])
        limited = dict(item,impact='The alternate contract guarantees replacement within 2 days [S21].')
        source = evidence()
        source['data']['excerpts'][0]['text'] += ' The alternate guarantees replacement within 2 days.'
        self.assertFalse(self.check(limited,sources=[source])['issues'])
        invalid = dict(item,indicator='Check the next 10-K for a supply disturbance.')
        self.assertTrue(self.check(invalid)['issues'])

    def test_review_date_is_measured_from_this_edition_and_schedule_is_not_a_trigger(self):
        from investmentideas import risk_package
        from tests.public_runner.test_risk_review import risk
        record = dict(issued_on='2027-03-15',supply_chain=hearing(),risk=risk())
        sources = deliver_memos.load('KO','sources')
        record['supply_chain']['source']='S91'
        for k,v in list(record['supply_chain'].items()):
            record['supply_chain'][k]=v.replace('[S21]','[S91]')
        sources.append(dict(evidence(),id='S91'))
        for issued, stale in (('2027-02-28',False), ('2027-03-15',True)):
            groups = risk_package.analyze(self.plan,self.result,sources,dict(record,issued_on=issued))
            for section in ('supply','impairment'):
                errors = groups[section]['issues']
                self.assertEqual(bool(errors),stale,errors)
                if stale:
                    self.assertTrue(any('future' in e for e in errors), errors)
        for indicator in ('Check the next 2 quarters for updates.', 'Check the release within 2 days.'):
            self.assertTrue(self.check(dict(hearing(),indicator=indicator))['issues'])
        current = self.check(dict(hearing(),indicator='Reported inventory over 45 days of sales.'))
        self.assertFalse(current['issues'],current['issues'])

    def test_receipt_must_match_a_dated_registered_primary_passage(self):
        self.assertIn(hearing()['anchor'], module.context([evidence()],self.plan['valuation_date']))
        # An excerpt alone cannot override a registered archive receipt.
        forged = dict(evidence(),archive='sources_raw/S21.txt',archive_sha256='0'*64)
        self.assertTrue(self.check(hearing(),[forged])['issues'])
        self.assertEqual(module.context([forged],self.plan['valuation_date']),'')
        for sources in ([], [evidence(),evidence()], [dict(evidence(),source_tier='secondary')],
                        [dict(evidence(),published_at='2027-04-15')]):
            self.assertTrue(self.check(hearing(),sources)['issues'])
            self.assertEqual(module.context(sources,self.plan['valuation_date']),'')
        for value in ('','n/a','2027-01-01'):
            source = evidence()
            source['data']['published_on'] = value
            self.assertTrue(self.check(hearing(),[source])['issues'])
            self.assertEqual(module.context([source],self.plan['valuation_date']),'')
        for changes in [dict(anchor='A forged quote about Juno boards'),dict(source='S4'),
                        dict(funding='Deferred invoices have recourse [S22].'),
                        dict(dependency='One supplier owns all four factories.')]:
            self.assertTrue(self.check(dict(hearing(),**changes))['issues'])

    def test_generic_hidden_and_undated_claims_do_not_clear(self):
        for field in ('funding','concentration','substitution','demand','indicator'):
            bad=hearing()
            bad.pop(field)
            self.assertTrue(self.check(bad)['issues'])
        for changes in [dict(demand=hearing()['concentration']),dict(substitution='Not applicable to this company.'),
                        dict(review_by='2025-12-01'),dict(indicator='See the FY2027 filing [S21].'),
                        dict(impact='A written warning in 2025 [S21].'),dict(materiality='unresolved'),
                        dict(funding='Outside financing.\n## Hidden'),dict(demand='[Evidence](https://private.invalid/)')]:
            with self.subTest(changes=changes):
                out = self.check(dict(hearing(),**changes))
                self.assertTrue(out['issues'])
                self.assertFalse(out['effect'])
                self.assertNotIn('Hidden',out['markdown'])
        for bad in (None,{},'not applicable',{'case':[]}):
            self.assertTrue(self.check(bad)['issues'])

    def test_source_overlap_and_unresolved_bottlenecks(self):
        earlier = dict(evidence(),id='S20')
        earlier['data']['published_on']='2026-05-12'
        prompt=module.context([earlier,evidence()],self.plan['valuation_date'])
        self.assertEqual(prompt.count(hearing()['anchor']),1)
        self.assertIn('S21',prompt)
        self.assertNotIn('S20',prompt)
        unresolved = dict(hearing(),materiality='unresolved')
        out = self.check(unresolved)
        self.assertTrue(out['issues'])
        self.assertIn(hearing()['dependency'],out['markdown'])
        self.assertFalse(out['effect'])
        for phrase in ('Demand will weaken for HBM3E next year [S21].',
                       'The agreement is discussed in Note 21 of the filing [S21].'):
            self.assertTrue(self.check(dict(hearing(),impact=phrase))['issues'])
