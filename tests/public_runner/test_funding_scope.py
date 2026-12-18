"""Offline checks for the operating funding stress and the tagged-claim screen."""
import copy
import unittest

from investmentideas import funding_scope as funding, valuation
from tools.deliver_memos import example


class FundingStress(unittest.TestCase):
    def setUp(self):
        self.plan = dict(currency='USD', valuation_date='2026-04-01', market_price=30,
                         funding_resources=dict(cash=20, undrawn=10, as_of='2026-03-31', sources=['S8']))
        # Running operating cash is -50, -40, -45, -80, +20. Only years 1 and 4
        # need new shares. The interim recovery pays for the year-three deficit.
        self.case = dict(equity_value=1000, diluted_shares=100, cashflows=[
            dict(year=1, fcff=-100, counted_fraction=.5, discount_factor=.95),
            dict(year=2, fcff=10, discount_factor=.90),
            dict(year=3, fcff=-5, discount_factor=.85),
            dict(year=4, fcff=-35, discount_factor=.80),
            dict(year=5, fcff=100, discount_factor=.75)])

    def review(self):
        return funding.requirements(self.plan, {'base': self.case})['base']

    def test_issue_only_incremental_needs_after_liquidity_and_add_only_discounted_proceeds(self):
        inputs = copy.deepcopy((self.plan, self.case))
        row = self.review()
        self.assertEqual((row['trough'], row['year'], row['funding_gap']), (-80, 4, 50))
        first, second = row['issue_schedule']
        self.assertEqual([(i['year'], i['proceeds'], i['pv_proceeds']) for i in row['issue_schedule']],
                         [(1, 20, 19), (4, 30, 24)])
        self.assertEqual((first['issue_price'], first['new_shares']), (10, 2))
        self.assertAlmostEqual(second['issue_price'], 1019 / 102)
        new = 2 + 30 / (1019 / 102)
        value = 1043 / (100 + new)
        self.assertAlmostEqual(second['per_share_value'], value)
        self.assertAlmostEqual(row['new_share_fraction'], new / (100 + new))
        self.assertLess(row['discounted_issue_schedule'][-1]['per_share_value'], value)
        self.assertEqual(inputs, (self.plan, self.case))
        self.plan['market_price'] = 5
        first, second = self.review()['issue_schedule']
        self.assertEqual((first['issue_price'], second['issue_price']), (5, 5))
        self.assertAlmostEqual(second['per_share_value'], 1043 / 110)

    def test_fully_covered_shortfall_still_requires_verification(self):
        self.plan['funding_resources']['cash'] = 70
        row = self.review()
        self.assertFalse(row['resources_verified'])
        self.assertEqual((row['funding_gap'], row['issue_schedule']), (0, []))
        self.assertNotIn('discounted_issue_schedule', row)
        self.case['cashflows'][0]['fcff'] = 100
        self.assertFalse(funding.requirements(self.plan, {'base': self.case}))

    def test_no_issue_price_without_positive_equity_and_quote(self):
        for equity, quote in ((0, 30), (-100, 30), (1000, None), (1000, 0)):
            with self.subTest(equity=equity, quote=quote):
                self.case['equity_value'] = equity
                self.plan['market_price'] = quote
                row = self.review()
                self.assertEqual(row['funding_gap'], 50)
                self.assertNotIn('issue_price', row['issue_schedule'][0])
                self.assertIn('pricing_gap', row)
                lines = funding.scope_lines(self.plan, {'funding_requirement': {'base': row}})
                self.assertIn('Dilution cannot be priced', ' '.join(lines))

    def test_five_year_build_never_earns_a_gain_from_an_overpriced_quote(self):
        p, _, _ = example('KO')
        for name, shift in (('bear', -.04), ('base', 0), ('bull', .02)):
            sales = [.079 / (.315 * .81)] * 10
            p['scenarios'][name].update(growth_rates=[.15 + shift] * 5 + [.06 + shift] * 5,
                                        sales_to_capital=sales, sales_to_capital_path=sales,
                                        ebit_margins=[.285 if name == 'bear' else .315] * 10)
        result = valuation.evaluate(p)
        row = result['funding_requirement']['base']
        self.assertAlmostEqual(result['scenarios']['base']['per_share_value'], 37.02, places=2)
        self.assertEqual([x['year'] for x in row['issue_schedule']], [1, 2, 3, 4, 5])
        for name, test in result['funding_requirement'].items():
            case = (result['counterfactuals'][name.split('/')[1]] if '/' in name else result['scenarios'][name])
            limit = case['per_share_value']
            for issue in test['issue_schedule']:
                self.assertLessEqual(issue['issue_price'], min(p['market_price'], limit))
                self.assertLessEqual(issue['per_share_value'], limit)
                limit = issue['per_share_value']
        text = ' '.join(funding.scope_lines(p, result))
        for value in ('before interest and dividends', 'Y5', '$35.29', '20%', '$32.91'):
            self.assertIn(value, text)
        self.assertNotIn('Issuing at the quote today', text)
        self.assertNotIn('extra_annual_interest', row)


class TaggedClaims(unittest.TestCase):
    def setUp(self):
        self.tag = dict(concept='us-gaap:UnrecordedUnconditionalPurchaseObligation', value=60,
                        instant='2025-12-31', filing_date='2026-02-20', unit='iso4217:USD')
        self.source = dict(id='S2', kind='sec_facts', source_tier='regulatory_primary',
                           data=dict(selection={'as_of': '2026-04-01'}, reported_facts=[self.tag]))
        self.plan = dict(currency='USD', valuation_date='2026-04-01', actuals=dict(other_equity_claims=60))
        self.result = dict(scenarios={'base': dict(equity_value=1200)})

    def issues(self):
        return funding.claim_issues(self.plan, self.result, [self.source])

    def test_distinct_latest_claims_cross_the_threshold_without_changing_equity(self):
        concepts = ('GuaranteeObligations', 'PurchaseObligation', 'ContingentConsideration')
        facts = [dict(self.tag, concept=name, value=58.8) for name in concepts]
        self.source['data']['reported_facts'] = facts
        self.plan['reported_inputs'] = [dict(row, unit='USD') for row in facts]
        before = copy.deepcopy((self.plan, self.result, self.source))
        issue, = self.issues()
        self.assertIn('USD 176.40', issue)
        self.assertIn('overlap', issue)
        for name in concepts:
            self.assertIn(name, issue)
        self.assertEqual(before, (self.plan, self.result, self.source))

    def test_competing_amounts_aliases_totals_and_bridge_items_are_not_additive(self):
        facts = self.source['data']['reported_facts'] = [
            dict(self.tag, concept='OperatingLeaseLiabilityCurrent', value=10),
            dict(self.tag, concept='OperatingLeaseLiabilityNoncurrent', value=20),
            dict(self.tag, concept='OperatingLeaseLiability', value=30),
            dict(self.tag, concept='GuaranteeObligations', value=29),
            dict(self.tag, concept='GuaranteeObligations', value=28),
            dict(self.tag, concept='MaximumPotentialAmountOfFuturePaymentsUnderGuarantees', value=29),
            dict(self.tag, concept='UnrecognizedTaxBenefits', value=20),
            dict(self.tag, concept='UnrecognizedTaxBenefitsIncreases', value=100,
                 instant=None, start_date='2025-01-01', end_date='2025-12-31')]
        self.plan['actuals']['other_equity_claims'] = 20
        self.plan['other_claims_bridge'] = dict(
            currency='USD', as_of='2025-12-31', other_equity_claims=20,
            components=dict(tax=dict(concept='UnrecognizedTaxBenefits', value=20)))
        self.assertFalse(self.issues())
        del facts[2]
        facts.append(dict(self.tag, concept='LossContingencyEstimateOfPossibleLoss', value=1,
                          instant=None, start_date='2025-01-01', end_date='2025-12-31'))
        issue, = self.issues()
        self.assertIn('USD 60.00', issue)
        self.assertNotIn('UnrecognizedTaxBenefits', issue)

    def test_dated_inline_balances_count_once_and_cannot_exceed_the_filing_date(self):
        row = dict(concept='us-gaap:LitigationAccrual', unit='USD', instant='2025-12-31', normalized_value=60)
        filing = dict(id='S5', kind='sec_filing', source_tier='regulatory_primary',
                      data=dict(metadata=dict(filingDate='2026-02-20'), inline_facts=[
                          row, dict(row, instant='2026-03-04', normalized_value=90)]))
        issue, = funding.claim_issues(self.plan, self.result, [filing])
        self.assertIn('LitigationAccrual on 2025-12-31 (USD 60.00)', issue)
        self.source['data']['reported_facts'] = [dict(row, unit='iso4217:USD')]
        self.assertEqual([issue], funding.claim_issues(self.plan, self.result, [filing, self.source]))
        filing['data']['metadata']['filingDate'] = '2026-04-02'
        self.assertFalse(funding.claim_issues(self.plan, self.result, [filing]))

    def test_latest_amounts_separate_units_overlap_and_publication_cutoff(self):
        self.source['data']['reported_facts'] += [
            dict(self.tag, instant='2024-12-31', value=500),
            dict(self.tag, value=300, filing_date='2026-04-02'),
            dict(self.tag, value=400, instant='2026-04-03'),
            dict(self.tag, unit='USD'), dict(self.tag, concept='SupplierFinance', value=59),
            dict(self.tag, concept='PurchaseObligation', value=59)]
        issue, = self.issues()
        self.assertIn('UnrecordedUnconditionalPurchaseObligation', issue)
        self.assertIn('USD 60.00', issue)
        self.source['data']['reported_facts'].append(
            dict(self.tag, instant='2026-03-15', filing_date='2026-03-25', value=0))
        self.assertFalse(self.issues())
        self.source['data']['reported_facts'].append(dict(self.tag, unit='CAD', value=3))
        self.assertIn('Confirm the units', self.issues()[0])
        self.source['data']['selection']['as_of'] = '2026-04-02'
        self.assertFalse(self.issues())

    def test_requires_itemized_matching_bridge_even_if_totals_coincide(self):
        bridge = self.plan['other_claims_bridge'] = dict(
            currency='USD', as_of='2025-12-31', other_equity_claims=60, source_facts=[self.tag])
        self.assertEqual(len(self.issues()), 1)
        component = dict(concept=self.tag['concept'], value=60)
        bridge['components'] = dict(obligation=component)
        self.assertFalse(self.issues())
        for key, changed in (('as_of', '2024-12-31'), ('currency', 'CAD'), ('other_equity_claims', 61),
                             ('additional_unidentified_claims', 1)):
            self.plan['other_claims_bridge'] = dict(bridge, **{key: changed})
            self.assertTrue(self.issues(), key)
        self.plan['other_claims_bridge'] = bridge
        component['concept'] = 'us-gaap:MinorityInterest'
        self.assertTrue(self.issues())

    def test_synthetic_purchase_obligation_flags_once_without_a_second_deduction(self):
        p, r, _ = example('KO')
        fact = dict(self.tag, source_id='S4', value=60_000_000_000)
        for holder in (p, p['reported_inputs']):
            holder['other_claims_bridge']['source_facts'].append(dict(fact))
        rebuilt = valuation.evaluate(p)
        issue, = funding.claim_issues(p, rebuilt)
        self.assertIn('60,000,000,000', issue)
        self.assertIn('UnrecordedUnconditionalPurchaseObligation', ' '.join(funding.scope_lines(p, rebuilt)))
        self.assertEqual(rebuilt['scenarios'], r['scenarios'])
