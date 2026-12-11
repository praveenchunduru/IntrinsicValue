"""Reported-input shapes observed in live SEC records on 2026-11-14.

Before these rules every one of eleven large issuers stopped at the free
primary-input preflight. Each case below reproduces the fact pattern of one
issuer with synthetic amounts where the pattern is what matters, and with the
issuer's reported amounts where an exact reconciliation is being checked.
"""
import json
import unittest
from unittest.mock import patch

from investmentideas import core, pipeline
from investmentideas.companyfacts import normalize_companyfacts
from investmentideas.inputs import (AFS_POLICY, FINANCING_ABSENCE_SCAN, LEASE_ABSENCE_POLICY, PRINCIPAL_POLICY,
                                    SHORT_TERM_POLICY, canonical_reported_inputs, operating_company_gate)

IDENTITY = {'cik_str': 123456, 'ticker': 'TEST', 'title': 'Test Issuer'}
END = '2026-06-30'


def row(value, end=END, *, start=None, filed='2026-07-29', form='10-K', accn='0001193125-26-123456'):
    result = {'val': value, 'end': end, 'filed': filed, 'form': form, 'accn': accn, 'fy': 2026, 'fp': 'FY'}
    if start is not None:
        result['start'] = start
    return result


LATER_10Q = {'filed': '2026-10-29', 'form': '10-Q', 'accn': '0001193125-26-654321'}


def issuer(balance, *, revenue=None, shares=1000):
    """One annual period. A balance value may be a list of ``(value, row kwargs)`` observations."""
    tags = {}
    def add(tag, value, **kwargs):
        tags.setdefault(tag, {'units': {'USD': []}})['units']['USD'].append(row(value, **kwargs))
    for tag, value in (revenue or {'RevenueFromContractWithCustomerExcludingAssessedTax': 1000}).items():
        add(tag, value, start='2025-07-01')
    for tag, value in {'CashAndCashEquivalentsAtCarryingValue': 10, **balance}.items():
        for amount, kwargs in (value if isinstance(value, list) else [(value, {})]):
            add(tag, amount, **kwargs)
    dei = ({'EntityCommonStockSharesOutstanding': {'units': {'shares': [row(shares, '2026-07-20')]}}}
           if shares else {})
    return {'cik': 123456, 'entityName': 'Test Issuer', 'facts': {'us-gaap': tags, 'dei': dei}}


def report(balance, *, complete_record=True, **kwargs):
    source = normalize_companyfacts(issuer(balance, **kwargs), identity=IDENTITY, as_of='2026-11-06',
                                    entity_record_complete=complete_record)
    return canonical_reported_inputs([source], as_of='2026-11-06')


TERM = {'LongTermDebt': 780, 'LongTermDebtCurrent': 100, 'LongTermDebtNoncurrent': 680}
LEASES = {'FinanceLeaseLiability': 15, 'FinanceLeaseLiabilityCurrent': 7, 'FinanceLeaseLiabilityNoncurrent': 8}


class ShortTermFinancingTests(unittest.TestCase):
    def test_commercial_paper_and_term_debt_pin_with_a_disclosed_assumption_after_an_attested_scan(self):
        # Apple: commercial paper, complete long-term debt, no short-term total.
        result = report({'CommercialPaper': 20, **TERM, **LEASES})
        bridge = result['net_debt_bridge']
        self.assertTrue(result['coverage']['complete'])
        self.assertEqual(result['coverage']['fields']['net_debt'], 'pinned_with_disclosed_assumption')
        self.assertEqual(bridge['debt'], 800)
        self.assertEqual(result['actuals']['net_debt'], 790)
        self.assertEqual(set(bridge['debt_components']), {'commercial_paper', 'term_debt'})
        self.assertEqual(bridge['short_term_financing']['basis'], 'identified_categories_house_assumption')
        self.assertEqual(bridge['short_term_financing']['identified_reported_categories'], ['commercial_paper'])
        self.assertEqual(bridge['short_term_financing']['scanned_concepts'], sorted(FINANCING_ABSENCE_SCAN))
        self.assertIn(SHORT_TERM_POLICY, result['notes'])
        self.assertEqual(result['actuals']['other_equity_claims'], 15)

    def test_no_short_term_concept_at_all_is_an_assumption_never_a_reported_zero(self):
        # Microsoft, Costco, Salesforce: long-term debt only.
        for term in (TERM, {key: TERM[key] for key in ('LongTermDebtCurrent', 'LongTermDebtNoncurrent')}):
            result = report({**term, **LEASES})
            with self.subTest(term=sorted(term)):
                self.assertEqual(result['net_debt_bridge']['debt'], 780)
                self.assertEqual(result['coverage']['fields']['net_debt'], 'pinned_with_disclosed_assumption')
                self.assertEqual(result['net_debt_bridge']['short_term_financing']['identified_reported_categories'], [])

    def test_a_trimmed_or_hand_built_record_cannot_support_the_absence_assumption(self):
        result = report({'CommercialPaper': 20, **TERM, **LEASES}, complete_record=False)
        self.assertEqual(result['coverage']['missing_fields'], ['net_debt'])
        self.assertFalse(result['net_debt_bridge'])
        self.assertTrue(any('no SEC entity-wide record attests' in note for note in result['coverage']['notes']))
        self.assertNotIn(SHORT_TERM_POLICY, result['notes'])

    def test_reported_financing_that_cannot_be_classified_blocks_instead_of_being_added_or_ignored(self):
        for concept in ('LineOfCredit', 'LinesOfCreditCurrent', 'ShortTermBankLoansAndNotesPayable',
                        'ShortTermNonBankLoansAndNotesPayable', 'BankOverdrafts', 'WarehouseAgreementBorrowings'):
            result = report({'CommercialPaper': 20, concept: 5, **TERM, **LEASES})
            with self.subTest(concept=concept):
                self.assertEqual(result['coverage']['missing_fields'], ['net_debt'])
                self.assertTrue(any('us-gaap:' + concept in note for note in result['coverage']['notes']))
        # An explicitly reported zero is not an unclassified borrowing.
        self.assertTrue(report({'CommercialPaper': 20, 'LineOfCredit': 0, **TERM, **LEASES})['coverage']['complete'])

    def test_a_reported_short_term_total_or_complete_debt_total_always_displaces_the_assumption(self):
        total = report({'ShortTermBorrowings': 50, 'CommercialPaper': 20, **TERM, **LEASES})
        self.assertEqual(total['net_debt_bridge']['debt'], 830)
        self.assertEqual(total['coverage']['fields']['net_debt'], 'pinned')
        self.assertEqual(total['net_debt_bridge']['short_term_financing']['basis'], 'reported')
        self.assertNotIn(SHORT_TERM_POLICY, total['notes'])
        whole = report({'DebtLongtermAndShorttermCombinedAmount': 900, 'CommercialPaper': 20, **TERM, **LEASES})
        self.assertEqual(whole['net_debt_bridge']['debt'], 900)
        self.assertEqual(set(whole['net_debt_bridge']['debt_components']), {'financial_debt'})
        self.assertEqual(whole['coverage']['fields']['net_debt'], 'pinned')

    def test_identified_other_short_term_borrowings_are_added_to_commercial_paper(self):
        # Coca-Cola: two identified categories and a combined long-term family.
        result = report({'CommercialPaper': 1495, 'OtherShortTermBorrowings': 56,
                         'LongTermDebtAndCapitalLeaseObligationsCurrent': 1822,
                         'LongTermDebtAndCapitalLeaseObligations': 42119})
        bridge = result['net_debt_bridge']
        self.assertTrue(result['coverage']['complete'])
        self.assertEqual(bridge['debt'], 45492)
        self.assertTrue(bridge['finance_leases_included_in_net_debt'])
        self.assertEqual(result['actuals']['other_equity_claims'], 0)
        self.assertEqual(bridge['short_term_financing']['identified_reported_categories'],
                         ['commercial_paper', 'other_short_term_borrowings'])


class ReportedIdentityTests(unittest.TestCase):
    NVIDIA = {'DebtCurrent': 999, 'LongTermDebt': 8468, 'LongTermDebtCurrent': 999, 'LongTermDebtNoncurrent': 7469}

    def test_current_debt_equal_to_current_long_term_debt_proves_no_short_term_borrowing(self):
        result = report(self.NVIDIA)
        self.assertTrue(result['coverage']['complete'])
        self.assertEqual(result['coverage']['fields']['net_debt'], 'pinned')
        self.assertEqual(result['net_debt_bridge']['debt'], 8468)
        self.assertEqual(result['net_debt_bridge']['short_term_financing']['basis'], 'reported_current_debt_identity')
        self.assertNotIn(SHORT_TERM_POLICY, result['notes'])
        # The identity needs no absence scan.
        self.assertEqual(report(self.NVIDIA, complete_record=False)['coverage']['fields']['net_debt'], 'pinned')

    def test_current_debt_above_the_identified_categories_contradicts_the_assumption(self):
        unexplained = report({**self.NVIDIA, 'DebtCurrent': 1500})
        self.assertIn('net_debt', unexplained['coverage']['missing_fields'])
        explained = report({**self.NVIDIA, 'DebtCurrent': 1500, 'CommercialPaper': 501})
        self.assertEqual(explained['net_debt_bridge']['debt'], 8969)
        self.assertEqual(explained['coverage']['fields']['net_debt'], 'pinned_with_disclosed_assumption')

    def test_absent_finance_lease_concepts_are_a_labelled_assumption_only_after_an_attested_scan(self):
        result = report(self.NVIDIA)
        claims = result['other_claims_bridge']
        self.assertEqual(result['actuals']['other_equity_claims'], 0)
        self.assertIsNone(claims['reported_finance_lease_liabilities'])
        self.assertEqual(claims['finance_lease_amount_basis'], LEASE_ABSENCE_POLICY)
        self.assertIn(LEASE_ABSENCE_POLICY, result['notes'])
        self.assertIn('other_equity_claims', report(self.NVIDIA, complete_record=False)['coverage']['missing_fields'])
        for partial in ({'FinanceLeaseLiabilityCurrent': 5}, {'CapitalLeaseObligationsNoncurrent': 5}):
            with self.subTest(partial=partial):
                self.assertIn('other_equity_claims', report({**self.NVIDIA, **partial})['coverage']['missing_fields'])


class ReconciliationTests(unittest.TestCase):
    ALPHABET = {'CommercialPaper': 0, 'LongTermDebt': 49085, 'LongTermDebtCurrent': 1996,
                'LongTermDebtNoncurrent': 46547, 'DebtInstrumentCarryingAmount': 49085, **LEASES}
    BROADCOM = {'DebtLongtermAndShorttermCombinedAmount': 67120, 'DebtInstrumentCarryingAmount': 67120,
                'DebtInstrumentUnamortizedDiscountPremiumAndDebtIssuanceCostsNet': [(1984, {}), (-1984, LATER_10Q)],
                'DebtCurrent': 3152, 'LongTermDebtCurrent': 3152, 'LongTermDebtNoncurrent': 61984,
                'LongTermDebtAndCapitalLeaseObligationsCurrent': 3152,
                'LongTermDebtAndCapitalLeaseObligations': 61984}

    def test_gross_principal_tagged_as_combined_financial_debt_reconciles_exactly(self):
        result = report(self.BROADCOM)
        bridge = result['net_debt_bridge']
        self.assertTrue(result['coverage']['complete'])
        self.assertEqual(result['coverage']['fields']['net_debt'], 'pinned')
        self.assertEqual(bridge['debt'], 65136)
        reconciliation = bridge['financial_debt_reconciliation']
        self.assertEqual((reconciliation['gross_principal'], reconciliation['unamortized_discount_and_issuance_costs'],
                          reconciliation['carrying_amount']), (67120, 1984, 65136))
        self.assertNotIn(PRINCIPAL_POLICY, result['notes'])

    def test_combined_gross_principal_requires_an_exact_independent_carrying_bridge(self):
        unamortized = 'DebtInstrumentUnamortizedDiscountPremiumAndDebtIssuanceCostsNet'
        cases = {
            'no reported costs': {name: value for name, value in self.BROADCOM.items() if name != unamortized},
            'inexact costs': {**self.BROADCOM, unamortized: 1950},
            'the total does not match gross principal': {**self.BROADCOM, 'DebtInstrumentCarryingAmount': 67000},
            'only a lease-inclusive carrying candidate': {
                name: value for name, value in self.BROADCOM.items() if name != 'LongTermDebtNoncurrent'},
            'distinct short-term borrowings': {**self.BROADCOM, 'DebtCurrent': 4152, 'ShortTermBorrowings': 1000},
        }
        for scenario, balance in cases.items():
            with self.subTest(scenario=scenario):
                result = report(balance)
                self.assertEqual(result['coverage']['status'], 'conflicted')
                self.assertFalse(result['net_debt_bridge'])

    def test_gross_principal_tagged_as_long_term_debt_reconciles_exactly_to_carrying_parts(self):
        # Alphabet reports the unamortized amount with either sign across filings.
        result = report({**self.ALPHABET, 'DebtInstrumentUnamortizedDiscountPremiumAndDebtIssuanceCostsNet':
                         [(-542, {}), (542, LATER_10Q)]})
        bridge = result['net_debt_bridge']
        self.assertTrue(result['coverage']['complete'])
        self.assertEqual(bridge['debt'], 48543)
        self.assertEqual(set(bridge['debt_components']), {'commercial_paper', 'current_term_debt', 'noncurrent_term_debt'})
        self.assertEqual(bridge['long_term_debt_reconciliation']['gross_principal'], 49085)
        self.assertEqual(bridge['long_term_debt_reconciliation']['unamortized_discount_and_issuance_costs'], 542)
        self.assertEqual(bridge['long_term_debt_reconciliation']['carrying_amount'], 48543)

    def test_a_total_within_the_principal_bound_is_read_as_principal_and_disclosed(self):
        # Amazon reports no unamortized amount on the date; its LongTermDebt exceeds
        # the carrying parts by 0.64%. Here the gap is 542 on 48,543 (1.1%).
        cases = {'no unamortized amount': self.ALPHABET,
                 'inexact unamortized amount': {**self.ALPHABET, 'DebtInstrumentUnamortizedDiscountPremiumAndDebtIssuanceCostsNet': 541},
                 'total is not the reported gross principal': {**self.ALPHABET, 'DebtInstrumentCarryingAmount': 49000,
                     'DebtInstrumentUnamortizedDiscountPremiumAndDebtIssuanceCostsNet': 542}}
        for name, balance in cases.items():
            result = report(balance)
            with self.subTest(name):
                bridge = result['net_debt_bridge']
                self.assertTrue(result['coverage']['complete'])
                self.assertEqual(result['coverage']['fields']['net_debt'], 'pinned_with_disclosed_assumption')
                self.assertEqual(bridge['debt'], 48543)
                self.assertEqual(bridge['long_term_debt_reconciliation']['difference'], 542)
                self.assertIn('within the 3% bound', bridge['long_term_debt_reconciliation']['basis'])
                self.assertIn(PRINCIPAL_POLICY, result['notes'])

    def test_a_total_outside_the_principal_bound_stays_a_conflict(self):
        for name, total in {'more than 3% above': 50100, 'below the parts': 48000, 'a rounding-sized gap': 48544}.items():
            result = report({**self.ALPHABET, 'LongTermDebt': total, 'DebtInstrumentCarryingAmount': total})
            with self.subTest(name):
                self.assertEqual(result['coverage']['status'], 'conflicted')
                self.assertFalse(result['net_debt_bridge'])

    def test_a_whole_debt_total_equal_to_the_long_term_subtotal_is_excluded_when_short_term_debt_is_reported(self):
        # Walmart's quarterly filings tag year-end long-term debt with the whole-debt concept.
        balance = {'ShortTermBorrowings': 6596, 'LongTermDebt': 38166, 'LongTermDebtCurrent': 3542,
                   'LongTermDebtNoncurrent': 34624, 'DebtLongtermAndShorttermCombinedAmount': [(38166, LATER_10Q)], **LEASES}
        result = report(balance)
        bridge = result['net_debt_bridge']
        self.assertEqual(bridge['debt'], 44762)
        self.assertEqual(result['coverage']['fields']['net_debt'], 'pinned')
        self.assertEqual(bridge['excluded_scope_inconsistent_totals'][0]['concept'],
                         'us-gaap:DebtLongtermAndShorttermCombinedAmount')
        # Without separately reported short-term debt the total keeps its taxonomy scope.
        balance.pop('ShortTermBorrowings')
        plain = report(balance)
        self.assertEqual(plain['net_debt_bridge']['debt'], 38166)
        self.assertNotIn('excluded_scope_inconsistent_totals', plain['net_debt_bridge'])
        # A different whole-debt total is a real conflict, not a narrower scope.
        self.assertEqual(report({**balance, 'ShortTermBorrowings': 6596,
                                 'DebtLongtermAndShorttermCombinedAmount': 40000})['coverage']['status'], 'conflicted')

    HOME_DEPOT = {'CommercialPaper': 4464, 'DebtAndCapitalLeaseObligations': 51308, 'LongTermDebt': 49397,
                  'LongTermDebtAndCapitalLeaseObligations': 46341,
                  'LongTermDebtAndCapitalLeaseObligationsCurrent': 4967,
                  'FinanceLeaseLiability': 2963, 'FinanceLeaseLiabilityCurrent': 288,
                  'FinanceLeaseLiabilityNoncurrent': 2675}

    def test_principal_above_carrying_debt_net_of_finance_leases_is_set_aside(self):
        # Home Depot: notes principal of 49,397 against 48,345 carrying (combined family
        # 51,308 less finance leases 2,963), a 2.2% gap; its whole-debt tag equals the
        # long-term family while commercial paper is reported separately.
        result = report(self.HOME_DEPOT)
        bridge = result['net_debt_bridge']
        self.assertTrue(result['coverage']['complete'])
        self.assertEqual(bridge['debt'], 4464 + 51308)
        self.assertTrue(bridge['finance_leases_included_in_net_debt'])
        reconciliation = bridge['long_term_debt_reconciliation']
        self.assertEqual((reconciliation['carrying_amount'], reconciliation['difference']), (48345, 1052))
        self.assertEqual(bridge['excluded_scope_inconsistent_totals'][0]['concept'], 'us-gaap:DebtAndCapitalLeaseObligations')

    def test_self_inconsistent_long_term_facts_remain_rejected(self):
        # The same family with principal 4% above carrying debt is not a discount.
        result = report({**self.HOME_DEPOT, 'LongTermDebt': 50300})
        self.assertEqual(result['coverage']['status'], 'conflicted')
        self.assertIn('net_debt', result['coverage']['missing_fields'])

    def test_shares_reported_only_by_class_are_named_as_the_gap(self):
        result = report({**TERM, **LEASES}, shares=None)
        self.assertEqual(result['coverage']['missing_fields'], ['shares_outstanding'])
        self.assertTrue(any('only by share class' in note for note in result['coverage']['notes']))


class RevenueScopeTests(unittest.TestCase):
    def test_total_revenues_are_selected_over_a_smaller_contract_revenue_amount(self):
        # Walmart: total revenues include membership and other income.
        result = report({**TERM, **LEASES}, revenue={'Revenues': 713163,
                                                     'RevenueFromContractWithCustomerExcludingAssessedTax': 706413})
        self.assertEqual(result['actuals']['revenue'], 713163)
        self.assertIn('us-gaap:Revenues', result['input_dates']['revenue']['basis'])
        self.assertTrue(result['coverage']['complete'])

    def test_a_total_below_contract_revenue_or_conflicting_totals_remain_conflicts(self):
        below = report({**TERM, **LEASES}, revenue={'Revenues': 700,
                                                    'RevenueFromContractWithCustomerExcludingAssessedTax': 706})
        self.assertEqual(below['coverage']['status'], 'conflicted')
        self.assertNotIn('revenue', below['actuals'])


class StatedPrecisionTests(unittest.TestCase):
    def inline(self, *facts):
        def fact(concept, value, *, decimals=None, instant=END, start=None, unit='iso4217:USD'):
            return {'concept': concept, 'normalized_value': value, 'normalized_decimal': str(value),
                    'context_ref': 'c', 'instant': instant if start is None else None, 'start_date': start,
                    'end_date': END if start else None, 'unit': unit, 'entity_identifier': '123456',
                    'parse_status': 'parsed', 'is_nil': False, 'dimensions': {},
                    **({'decimals': decimals} if decimals is not None else {})}
        rows = [fact('us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax', 713163000000, start='2025-07-01'),
                fact('us-gaap:ShortTermBorrowings', 6596000000, decimals='-6'),
                fact('us-gaap:LongTermDebt', 38166000000, decimals='-6'),
                fact('us-gaap:FinanceLeaseLiability', 6761000000, decimals='-6'),
                fact('dei:EntityCommonStockSharesOutstanding', 7933746241, instant='2026-07-20', unit='xbrli:shares'),
                *(fact(*args, **kwargs) for args, kwargs in facts)]
        return canonical_reported_inputs([{'id': 'S4', 'kind': 'regulatory_primary', 'data': {
            'metadata': {'cik': 123456, 'form': '10-K', 'filingDate': '2026-07-29'}, 'inline_facts': rows}}],
            as_of='2026-11-06')

    CASH = 'us-gaap:CashAndCashEquivalentsAtCarryingValue'

    def test_a_coarser_prose_repetition_within_its_own_precision_is_not_a_conflict(self):
        # Walmart's 10-K: "10,727" in millions on the balance sheet and "$10.7 billion" in the discussion.
        result = self.inline(((self.CASH, 10727000000), {'decimals': '-6'}),
                             ((self.CASH, 10700000000), {'decimals': '-8'}))
        self.assertTrue(result['coverage']['complete'])
        self.assertEqual(result['net_debt_bridge']['selected_cash_and_nonoperating_investments'], 10727000000)

    def test_values_outside_the_stated_precision_or_without_one_remain_conflicts(self):
        cases = {'beyond half a unit': {'decimals': '-8'}, 'no stated precision': {},
                 'same precision': {'decimals': '-6'}}
        for name, kwargs in cases.items():
            value = 10800000000 if name == 'beyond half a unit' else 10700000000
            result = self.inline(((self.CASH, 10727000000), {'decimals': '-6'}), ((self.CASH, value), kwargs))
            with self.subTest(name):
                self.assertEqual(result['coverage']['status'], 'conflicted')


class PromptSizeTests(unittest.TestCase):
    def source(self):
        return normalize_companyfacts(issuer({'CommercialPaper': 20, **TERM, **LEASES}), identity=IDENTITY,
                                      as_of='2026-11-06', source_id='S2', entity_record_complete=True)

    def test_per_filing_records_are_not_sent_to_models_but_every_selected_value_is(self):
        source = self.source()
        presented = core.prompt_companyfacts(source['data'])
        self.assertNotIn('reported_facts', presented)
        self.assertEqual(presented['reported_fact_records']['count'], len(source['data']['reported_facts']))
        self.assertEqual([(row['concept'], row['value']) for row in presented['financial_context_table']],
                         [(row['concept'], row['value']) for row in source['data']['financial_context_table']])
        self.assertIn('reported_facts', source['data'])  # The saved source is unchanged.
        context = pipeline._evidence_context([source])
        self.assertNotIn('source_record', context)
        self.assertIn('us-gaap:CommercialPaper', context)
        self.assertEqual(core.prompt_companyfacts({'series': [1]}), {'series': [1]})

    def test_quick_mode_prompts_omit_filing_records_and_leave_output_headroom(self):
        catalog = {'data': [{'id': model, 'pricing': {'prompt': '0.000001', 'completion': '0.000002'},
                             'supported_parameters': ['temperature']} for model in core.MODELS['economy']]}
        requests = []
        def transport(url, *, key=None, payload=None, timeout=90):
            if payload is None:
                return catalog
            requests.append(payload)
            return {'model': payload['model'], 'usage': {'cost': 0.001, 'prompt_tokens': 10, 'completion_tokens': 10},
                    'choices': [{'finish_reason': 'stop', 'message': {'content': 'ok [S1]'}}]}
        sources = [{'id': 'S1', 'title': 'quote', 'url': None, 'kind': 'market_snapshot', 'data': {}}, self.source()]
        import tempfile
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(core, 'collect', return_value=(sources, [])), \
                patch.object(core, 'request_json', side_effect=transport):
            core.run('TEST', 'key', profile='economy', budget=2, directory=folder)
        self.assertEqual([request['max_tokens'] for request in requests], [8000, 8000, 6000, 9000])
        for request in requests:
            content = request['messages'][1]['content']
            prompt = ''.join(part['text'] for part in content) if isinstance(content, list) else content
            self.assertNotIn('source_record', prompt)
            self.assertIn('us-gaap:LongTermDebt', prompt)
            self.assertIn('at most', prompt)
        self.assertLess(len(json.dumps(requests[0])), len(json.dumps(self.source())))

    def test_the_wait_for_a_completion_scales_with_its_output_limit(self):
        self.assertEqual(core.completion_timeout(3500), 235)
        self.assertEqual(core.completion_timeout(14000), 760)
        self.assertEqual(core.completion_timeout(500), 180)
        self.assertEqual(core.completion_timeout(10**6), 900)

    def test_search_lanes_reserve_the_headroom_they_request(self):
        self.assertGreaterEqual(pipeline.WEB_RESEARCH_TOKENS, 6000)



class SweepShapeTests(unittest.TestCase):
    """Patterns from the free 13-issuer sweep of 2026-11-15."""

    def test_available_for_sale_debt_securities_are_a_disclosed_fallback(self):
        # NVIDIA tags its marketable securities line with an extension that includes equity securities.
        result = report({**TERM, **LEASES, 'AvailableForSaleSecuritiesDebtSecurities': 395, 'EquitySecuritiesFvNi': 129})
        bridge = result['net_debt_bridge']
        self.assertEqual(bridge['selected_cash_and_nonoperating_investments'], 10 + 395)
        self.assertEqual(result['coverage']['fields']['net_debt'], 'pinned_with_disclosed_assumption')
        fallback = bridge['cash_coverage']['available_for_sale_fallback']
        self.assertEqual(fallback['basis'], AFS_POLICY)
        self.assertEqual(fallback['excluded_reported_equity_securities'][0]['value'], 129)
        self.assertIn(AFS_POLICY, result['notes'])
        # Any reported marketable or short-term category decides instead.
        direct = report({**TERM, **LEASES, 'AvailableForSaleSecuritiesDebtSecurities': 395, 'MarketableSecuritiesCurrent': 300,
                         'MarketableSecuritiesNoncurrent': 80})
        self.assertEqual(direct['net_debt_bridge']['selected_cash_and_nonoperating_investments'], 390)
        self.assertNotIn('available_for_sale_fallback', direct['net_debt_bridge']['cash_coverage'])
        self.assertNotIn(AFS_POLICY, direct['notes'])

    def test_cover_and_balance_sheet_counts_that_agree_within_rounding_are_one_count(self):
        # ExxonMobil Holdings: 4,079,222,444 on the cover, 4,079,000,000 on the balance sheet.
        data = issuer({**TERM, **LEASES}, shares=None)
        data['facts']['dei'] = {'EntityCommonStockSharesOutstanding': {'units': {'shares': [row(4079222444, '2026-07-20')]}}}
        data['facts']['us-gaap']['CommonStockSharesOutstanding'] = {'units': {'shares': [row(4079000000, '2026-07-20')]}}
        def pinned(payload):
            source = normalize_companyfacts(payload, identity=IDENTITY, as_of='2026-11-06', entity_record_complete=True)
            return canonical_reported_inputs([source], as_of='2026-11-06')
        result = pinned(data)
        self.assertEqual(result['actuals']['shares_outstanding'], 4079222444)
        self.assertEqual(result['coverage']['conflicts'], [])
        # A balance-sheet count outside its own rounding stays a conflict.
        data['facts']['us-gaap']['CommonStockSharesOutstanding']['units']['shares'][0]['val'] = 4078000000
        self.assertIn('Conflicting primary values for latest reported outstanding shares; no value was selected',
                      pinned(data)['coverage']['conflicts'])

    def test_class_cover_counts_are_summed_only_without_an_entity_total(self):
        # Meta's 10-K cover, 23 days after its balance sheet: Class A and Class B, no
        # entity-wide count. Shares are counted beside net debt, so a later 10-Q cover is not used.
        def cover(member, value, instant='2026-07-23'):
            return {'concept': 'dei:EntityCommonStockSharesOutstanding', 'instant': instant, 'unit': 'xbrli:shares',
                    'normalized_value': value, 'normalized_decimal': str(value), 'parse_status': 'parsed',
                    'entity_identifier': '123456', 'context_ref': member, 'decimals': 'INF',
                    'dimensions': {'us-gaap:StatementClassOfStockAxis': member},
                    'dimension_filter': 'class_of_stock_cover_shares'}
        filing = {'id': 'S9', 'kind': 'sec_filing', 'source_tier': 'regulatory_primary',
                  'data': {'metadata': {'cik': 123456, 'form': '10-K', 'filingDate': '2026-07-29'},
                           'inline_facts': [cover('us-gaap:CommonClassAMember', 2187177748),
                                            cover('us-gaap:CommonClassBMember', 342377716)]}}
        quarterly = {'id': 'S10', 'kind': 'sec_filing', 'source_tier': 'regulatory_primary',
                     'data': {'metadata': {'cik': 123456, 'form': '10-Q', 'filingDate': '2026-10-22'},
                              'inline_facts': [cover('us-gaap:CommonClassAMember', 2214472367, '2026-10-16'),
                                               cover('us-gaap:CommonClassBMember', 341768886, '2026-10-16')]}}
        source = normalize_companyfacts(issuer({**TERM, **LEASES}, shares=None), identity=IDENTITY, as_of='2026-11-06',
                                        entity_record_complete=True)
        result = canonical_reported_inputs([source, filing, quarterly], as_of='2026-11-06')
        self.assertEqual(result['actuals']['shares_outstanding'], 2529555464)
        self.assertEqual(result['input_dates']['shares_outstanding']['instant'], '2026-07-23')
        self.assertIn('by share class', result['input_dates']['shares_outstanding']['basis'])
        later_only = canonical_reported_inputs([source, quarterly], as_of='2026-11-06')
        self.assertNotIn('shares_outstanding', later_only['actuals'])
        self.assertTrue(any('within 60 days' in note for note in later_only['coverage']['notes']))
        # An entity-wide count, when reported, decides.
        source = normalize_companyfacts(issuer({**TERM, **LEASES}), identity=IDENTITY, as_of='2026-11-06',
                                        entity_record_complete=True)
        self.assertEqual(canonical_reported_inputs([source, filing], as_of='2026-11-06')['actuals']['shares_outstanding'], 1000)

    def test_a_quarterly_only_record_names_the_missing_annual_report_and_successor(self):
        data = issuer({**TERM, **LEASES}, revenue={'RevenueFromContractWithCustomerExcludingAssessedTax': 1000})
        for tag in [*data['facts']['us-gaap'].values(), *data['facts']['dei'].values()]:
            for rows in tag['units'].values():
                for item in rows:
                    item.update(form='10-Q', fp='Q3')
        source = normalize_companyfacts(data, identity=IDENTITY, as_of='2026-11-06', entity_record_complete=True)
        statement = 'EMHC became the successor registrant of EMC common stock pursuant to Rule 12g-3(a).'
        filing = {'id': 'S9', 'kind': 'sec_filing', 'source_tier': 'regulatory_primary',
                  'data': {'metadata': {'cik': 123456, 'form': '10-Q', 'filingDate': '2026-11-02',
                                        'successor_registrant_statement': statement}, 'inline_facts': []}}
        result = canonical_reported_inputs([source, filing], as_of='2026-11-06')
        self.assertIn('revenue', result['coverage']['missing_fields'])
        note = next(note for note in result['coverage']['notes'] if note.startswith('No annual report'))
        self.assertIn(statement, note)
        self.assertIn('different SEC CIK', note)
        # An issuer with an annual report gets no such note.
        self.assertFalse(any(note.startswith('No annual report') for note in report({**TERM, **LEASES})['coverage']['notes']))


class OperatingCompanyGateTests(unittest.TestCase):
    def sources(self, sic, operating_income=True, form='10-K'):
        revenue = {'RevenueFromContractWithCustomerExcludingAssessedTax': 1000}
        if operating_income:
            revenue['OperatingIncomeLoss'] = 300
        data = issuer({**TERM, **LEASES}, revenue=revenue)
        for tag in [*data['facts']['us-gaap'].values(), *data['facts']['dei'].values()]:
            for rows in tag['units'].values():
                for item in rows:
                    item['form'] = form
        source = normalize_companyfacts(data, identity=IDENTITY, as_of='2026-11-06')
        filing = {'id': 'S4', 'kind': 'sec_filing', 'source_tier': 'regulatory_primary',
                  'data': {'metadata': {'cik': 123456, 'form': form, 'sic': sic, 'sicDescription': 'Description'},
                           'inline_facts': []}}
        return [source, filing]

    def gate(self, sources):
        return operating_company_gate(sources, canonical_reported_inputs(sources, as_of='2026-11-06'))

    def test_banks_and_insurers_are_refused_by_industry_code(self):
        # JPMorgan: SIC 6021, national commercial banks, and no operating income line.
        bank = self.gate(self.sources('6021', operating_income=False))
        self.assertTrue(bank['refuse'])
        self.assertEqual((bank['financial_institution'], bank['sic']), ('bank', '6021'))
        self.assertIn('bank by SEC industry code 6021', bank['message'])
        self.assertIn('no operating income line', bank['message'])
        insurer = self.gate(self.sources('6331'))
        self.assertEqual(insurer['financial_institution'], 'insurer')
        self.assertTrue(insurer['refuse'])
        # The canonical inputs are computed when not supplied.
        self.assertTrue(operating_company_gate(self.sources('6021'))['refuse'])

    def test_operating_companies_pass_and_a_missing_operating_income_line_is_named(self):
        operating = self.gate(self.sources('3571'))
        self.assertFalse(operating['refuse'])
        self.assertIsNone(operating['message'])
        # Health plans report operating income and are left to that test.
        self.assertFalse(self.gate(self.sources('6324'))['refuse'])
        missing = self.gate(self.sources('2911', operating_income=False))
        self.assertTrue(missing['refuse'])
        self.assertIsNone(missing['financial_institution'])
        self.assertIn('OperatingIncomeLoss', missing['message'])
        # Without an industry code only the operating-income test applies.
        self.assertFalse(self.gate(self.sources(None))['refuse'])
        # Without an annual revenue anchor the reported-input preflight speaks, not the gate.
        quarterly = self.gate(self.sources('2911', operating_income=False, form='10-Q'))
        self.assertFalse(quarterly['refuse'])
        self.assertIsNone(quarterly['operating_income_reported'])


if __name__ == '__main__':
    unittest.main()
