"""The face-statement guard and the rules of review-data-2, offline.

Fixtures: Caterpillar's fiscal 2025 10-K (0000018230-26-000008) recorded 2026-11-29 and trimmed
to its balance sheet and income statement roles (index page, schema, presentation linkbase,
extracted instance), with company facts and submissions extracts. The other cases are small
statements built in the test from the shape each filer's linkbase has (Pfizer's flat assets
group, Kimberly-Clark's liabilities nested under its assets abstract, Boeing's par-value
preferred stock), so each rule has a test of its own.
"""
from collections import defaultdict
from decimal import Decimal
import json
from pathlib import Path
import tempfile
import unittest

from investmentideas import history, peers

FIXTURES = Path(__file__).with_name('fixtures') / 'history'
CAT = 'https://www.sec.gov/Archives/edgar/data/18230/000001823026000008/'
ROUTES = {
    'https://data.sec.gov/submissions/CIK0000018230.json': 'cat_submissions.json',
    CAT + '0000018230-26-000008-index.htm': 'cat_0000018230-26-000008-index.htm',
    CAT + 'cat-20251231.xsd': 'cat_0000018230-26-000008.xsd',
    CAT + 'cat-20251231_pre.xml': 'cat_0000018230-26-000008_pre.xml',
    CAT + 'cat-20251231_htm.xml': 'cat_0000018230-26-000008_htm.xml',
}
MILLION = 1_000_000


class FakeSEC:
    """Recorded documents by URL; anything else is a 404 (the trimmed filings have no primary document)."""

    def __init__(self):
        self.requests = []

    def __call__(self, url):
        self.requests.append(url)
        if url not in ROUTES:
            raise history.HistoryUnavailable('SEC HTTP 404')
        return (FIXTURES / ROUTES[url]).read_bytes()


def cat_facts():
    return json.loads((FIXTURES / 'cat_companyfacts.json').read_text())


def collect_cat(cache, **kwargs):
    return history.collect_history(18230, cache_dir=cache, companyfacts=cat_facts(), fetch=FakeSEC(), years=2,
                                   segments=False, **kwargs)


def cat_face(cache):
    retriever = history._Retriever(cache, fetch=FakeSEC())
    filing = {'accession': '0000018230-26-000008', 'form': '10-K', 'filed': '2026-02-13', 'report_date': '2025-12-31',
              'primary_document': 'cat-20251231.htm', 'is_xbrl': True, 'is_inline': True}
    return history.face_statements(18230, filing, retriever)


class CaterpillarFaceTests(unittest.TestCase):
    """review-data-2 B1: current maturities tagged only by product line."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.face = cat_face(cls.tmp.name)
        cls.result = collect_cat(cls.tmp.name)
        cls.lines = cls.result['annual']['lines']

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_statement_roles_are_read_from_the_schema(self):
        self.assertEqual(self.face['status'], 'read')
        self.assertEqual(self.face['statements']['balance']['title'], 'Consolidated Financial Position at December 31')
        self.assertIn('income', self.face['statements'])
        self.assertEqual(history.face_dates(self.face), {'2024-12-31', '2025-12-31'})

    def test_a_line_tagged_only_by_member_is_the_sum_of_the_members_presented(self):
        debt = history.face_debt(self.face, '2025-12-31')
        self.assertEqual(debt['value'], 43330 * MILLION)
        current = next(line for line in debt['lines']
                       if line['concept'] == 'us-gaap:LongTermDebtAndCapitalLeaseObligationsCurrent')
        self.assertEqual(current['value'], 7120 * MILLION)
        self.assertEqual(current['members']['axis'], 'srt:ProductOrServiceAxis')
        self.assertEqual(sorted(current['members']['members'].values()), [35 * MILLION, 7085 * MILLION])
        self.assertEqual(history.face_debt(self.face, '2024-12-31')['value'], 38409 * MILLION)

    def test_history_takes_total_debt_from_the_face_and_keeps_the_reading(self):
        debt = self.lines['total_debt']
        self.assertEqual(debt['values']['2025'], 43330 * MILLION)
        self.assertEqual(debt['sources']['2025']['face_check']['status'], 'replaced')
        self.assertEqual(debt['sources']['2025']['face_check']['companyfacts_reading'], 36210 * MILLION)
        self.assertEqual(debt['values']['2024'], 38409 * MILLION)   # the 2025 10-K's prior-year column

    def test_income_lines_are_checked_against_the_income_statement(self):
        revenue = self.lines['revenue']['sources']['2025']
        self.assertEqual(revenue['face_check']['status'], 'on_face')
        self.assertEqual(self.lines['revenue']['values']['2025'], 67589 * MILLION)
        self.assertEqual(self.lines['operating_income']['sources']['2025']['face_check']['status'], 'on_face')

    def test_shares_are_issued_less_treasury_and_cash_and_equity_come_from_the_face(self):
        self.assertEqual(self.lines['shares_outstanding']['values']['2025'], 465287332)
        self.assertEqual(self.lines['cash_and_current_investments']['values']['2025'], 9980 * MILLION)
        self.assertEqual(self.lines['equity']['values']['2025'], 21318 * MILLION)
        self.assertEqual(self.lines['preferred_stock']['values']['2025'], 0)
        self.assertEqual(self.result['annual']['face_checks']['total_debt'], {'replaced': 2})

    def test_without_the_face_a_maturity_schedule_refuses_debt_missing_current_maturities(self):
        with tempfile.TemporaryDirectory() as cache:
            result = collect_cat(cache, statements=False)
        debt = result['annual']['lines']['total_debt']
        self.assertNotIn('2025', debt['values'])
        reason = next(gap['reason'] for gap in result['annual']['gaps'] if gap['line'] == 'total_debt' and gap['fiscal_year'] == 2025)
        self.assertIn('7,120,000,000 due within twelve months', reason)

    def test_peers_guard_replaces_the_reading_with_the_face_figure(self):
        lines = {'debt': {'value': 36210e6, 'basis': 'peer_reading', 'source': {}},
                 'cash': {'value': 9980e6, 'basis': 'package_bridge', 'source': {}},
                 'preferred_stock': {'value': 0, 'basis': 'package_bridge', 'source': {}}}
        record = {'notes': []}
        summary = peers._face_guard(lines, self.face, '2025-12-31', {}, '2026-11-27', 18230, record)
        # Noncontrolling interests are read from the face too (review-data-4 M8): no reading was given, so it is the face's.
        self.assertEqual(summary['lines'], {'debt': 'replaced', 'cash': 'tied', 'preferred_stock': 'tied',
                                            'noncontrolling_interests': 'face_only'})
        self.assertEqual(lines['debt']['value'], 43330e6)
        self.assertEqual(lines['debt']['face_check']['previous_reading'], 36210e6)
        self.assertEqual(lines['debt']['basis'], 'face_statement')
        self.assertTrue(any('is replaced' in note for note in record['notes']))


# ------------------------------------------------------------------ small statements built in the test

def _line(concept, parent, position, label=None, ancestors=None):
    return {'concept': concept, 'label': label, 'parent': parent, 'position': position,
            'ancestors': ancestors if ancestors is not None else ['us-gaap:StatementOfFinancialPositionAbstract', parent]}


def face(lines, facts, kind='balance', members=None, accession='0000000001-26-000001', extra=None):
    """A face record as face_statements returns it, from (concept, parent, label) lines and (concept, day, value, dims) facts."""
    rows = [_line(concept, parent, index, label, ancestors) for index, (concept, parent, label, *rest) in enumerate(lines)
            for ancestors in [rest[0] if rest else None]]
    parsed = [{'concept': concept, 'dims': dict(dims or {}), 'start': None, 'end': day, 'instant': True,
               'value': Decimal(str(value)), 'decimals': -6, 'unit': 'shares' if 'Shares' in concept else 'USD'}
              for concept, day, value, dims in facts]
    statements = {kind: {'role': 'r', 'title': 'Balance Sheets', 'lines': rows, 'members': members or {}}}
    statements.update(extra or {})
    return {'accession': accession, 'form': '10-K', 'filed': '2026-02-01', 'status': 'read', 'statements': statements,
            '_index': history.FaceIndex(parsed)}


D = '2025-12-31'
ASSETS, CURRENT, LIAB, LIABCUR, EQ = ('us-gaap:AssetsAbstract', 'us-gaap:AssetsCurrentAbstract', 'us-gaap:LiabilitiesAbstract',
                                      'us-gaap:LiabilitiesCurrentAbstract', 'us-gaap:StockholdersEquityAbstract')


class FaceRuleTests(unittest.TestCase):
    def test_short_term_investments_in_a_flat_assets_group_are_current(self):
        # Pfizer lists every asset under one abstract; the lines above the current-assets total are current (B5).
        statement = face([('us-gaap:CashAndCashEquivalentsAtCarryingValue', ASSETS, None),
                          ('us-gaap:OtherShortTermInvestments', ASSETS, None), ('us-gaap:AssetsCurrent', ASSETS, 'totalLabel'),
                          ('us-gaap:OtherLongTermInvestments', ASSETS, None), ('us-gaap:Assets', ASSETS, 'totalLabel')],
                         [('us-gaap:CashAndCashEquivalentsAtCarryingValue', D, 1142e6, None),
                          ('us-gaap:OtherShortTermInvestments', D, 12454e6, None), ('us-gaap:AssetsCurrent', D, 42898e6, None),
                          ('us-gaap:OtherLongTermInvestments', D, 1621e6, None), ('us-gaap:Assets', D, 200e9, None)])
        cash = history.face_cash(statement, D)
        self.assertEqual(cash['value'], 13596 * MILLION)
        self.assertEqual([line['concept'] for line in cash['lines']],
                         ['us-gaap:CashAndCashEquivalentsAtCarryingValue', 'us-gaap:OtherShortTermInvestments'])

    def test_the_statements_own_cash_total_is_taken_over_its_parts(self):
        group = 'ext:CashGroup'
        statement = face([('us-gaap:CashAndDueFromBanks', group, None), ('us-gaap:InterestBearingDepositsInBanks', group, None),
                          ('us-gaap:ShortTermInvestments', group, None),
                          ('us-gaap:CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents', group, 'totalLabel'),
                          ('us-gaap:Assets', ASSETS, 'totalLabel')],
                         [('us-gaap:CashAndDueFromBanks', D, 3559e6, None), ('us-gaap:InterestBearingDepositsInBanks', D, 43491e6, None),
                          ('us-gaap:ShortTermInvestments', D, 742e6, None),
                          ('us-gaap:CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents', D, 47792e6, None),
                          ('us-gaap:Assets', D, 300e9, None)])
        self.assertEqual(history.face_cash(statement, D)['value'], 47792 * MILLION)

    def test_an_unclassified_balance_sheet_has_no_short_term_investments(self):
        # Aflac's bond portfolio is not cash (M2).
        statement = face([('us-gaap:AvailableForSaleSecuritiesDebtSecurities', ASSETS, None),
                          ('us-gaap:CashAndCashEquivalentsAtCarryingValue', ASSETS, None), ('us-gaap:Assets', ASSETS, 'totalLabel')],
                         [('us-gaap:AvailableForSaleSecuritiesDebtSecurities', D, 60915e6, None),
                          ('us-gaap:CashAndCashEquivalentsAtCarryingValue', D, 5623e6, None), ('us-gaap:Assets', D, 120e9, None)])
        cash = history.face_cash(statement, D)
        self.assertEqual(cash['value'], 5623 * MILLION)
        self.assertFalse(cash['classified'])

    def test_liabilities_nested_under_the_assets_abstract_are_liabilities(self):
        # Kimberly-Clark's linkbase hangs "Liabilities and equity" from its assets abstract.
        nested = ['us-gaap:StatementOfFinancialPositionAbstract', ASSETS, 'us-gaap:LiabilitiesAndStockholdersEquityAbstract']
        statement = face([('us-gaap:Assets', ASSETS, 'totalLabel'), ('us-gaap:DebtCurrent', LIABCUR, None),
                          ('us-gaap:LongTermDebtAndCapitalLeaseObligations', 'us-gaap:LiabilitiesAndStockholdersEquityAbstract',
                           None, nested),
                          ('us-gaap:RetainedEarningsAccumulatedDeficit', 'us-gaap:LiabilitiesAndStockholdersEquityAbstract', None,
                           nested)],
                         [('us-gaap:Assets', D, 17e9, None), ('us-gaap:DebtCurrent', D, 621e6, None),
                          ('us-gaap:LongTermDebtAndCapitalLeaseObligations', D, 5870e6, None),
                          ('us-gaap:RetainedEarningsAccumulatedDeficit', D, 1e9, None)])
        self.assertEqual(history.face_debt(statement, D)['value'], 6491 * MILLION)

    def test_a_debt_line_read_outside_the_liabilities_is_a_gap(self):
        # Inside the assets section (above its total); a line hung from the assets abstract below the total is a
        # liability (Mosaic, test_data_review_3).
        statement = face([('us-gaap:LongTermDebtNoncurrent', ASSETS, None), ('us-gaap:Assets', ASSETS, 'totalLabel')],
                         [('us-gaap:Assets', D, 17e9, None), ('us-gaap:LongTermDebtNoncurrent', D, 5e9, None)])
        debt = history.face_debt(statement, D)
        self.assertEqual(debt['status'], 'gap')
        self.assertIn('outside its liabilities', debt['reason'])

    def test_a_line_tagged_on_two_presented_axes_cannot_be_tied_and_is_a_gap(self):
        members = {'srt:ProductOrServiceAxis': {'ext:AMember'}, 'srt:StatementGeographicalAxis': {'ext:BMember'}}
        statement = face([('us-gaap:LongTermDebtNoncurrent', LIAB, None)],
                         [('us-gaap:LongTermDebtNoncurrent', D, 1e9, {'srt:ProductOrServiceAxis': 'ext:AMember'}),
                          ('us-gaap:LongTermDebtNoncurrent', D, 2e9, {'srt:StatementGeographicalAxis': 'ext:BMember'})],
                         members=members)
        debt = history.face_debt(statement, D)
        self.assertEqual(debt['status'], 'gap')
        lines = {'debt': {'value': 3e9, 'basis': 'package_bridge', 'source': {}}}
        record = {'notes': []}
        peers._face_guard(lines, statement, D, {}, '2026-11-27', 1, record)
        self.assertIsNone(lines['debt']['value'])
        self.assertEqual(lines['debt']['status'], 'n.a.')
        self.assertIn('cannot be read', lines['debt']['reason'])

    def test_a_long_term_debt_group_counts_its_net_line_once(self):
        statement = face([('us-gaap:LongTermDebtCurrent', LIABCUR, None),
                          ('us-gaap:LongTermDebt', 'ext:LongTermDebtGroup', None),
                          ('us-gaap:LongTermDebtCurrent', 'ext:LongTermDebtGroup', 'negatedLabel'),
                          ('us-gaap:LongTermDebtNoncurrent', 'ext:LongTermDebtGroup', 'totalLabel')],
                         [('us-gaap:LongTermDebtCurrent', D, 10e6, None), ('us-gaap:LongTermDebt', D, 100e6, None),
                          ('us-gaap:LongTermDebtNoncurrent', D, 90e6, None)])
        self.assertEqual(history.face_debt(statement, D)['value'], 100 * MILLION)

    def test_debt_inside_broader_lines_is_added_from_the_notes(self):
        # Amazon holds current maturities and short-term borrowings in accrued expenses, finance leases in other
        # liabilities; Costco its finance leases in other liabilities.
        statement = face([('us-gaap:AccruedLiabilitiesCurrent', LIABCUR, None), ('us-gaap:LongTermDebtNoncurrent', LIAB, None)],
                         [('us-gaap:LongTermDebtNoncurrent', D, 65648e6, None), ('us-gaap:LongTermDebtCurrent', D, 2748e6, None),
                          ('us-gaap:ShortTermBorrowings', D, 455e6, None), ('us-gaap:FinanceLeaseLiability', D, 12286e6, None)])
        self.assertEqual(history.face_debt(statement, D)['value'], 81137 * MILLION)
        self.assertEqual(history.face_debt(statement, D, leases=False)['value'], 68851 * MILLION)

    def test_par_value_preferred_is_replaced_by_the_liquidation_preference(self):
        # Boeing: 6.00% mandatory convertible preferred at $6m par, $5,750m liquidation preference (B4).
        statement = face([('us-gaap:PreferredStockValue', EQ, None), ('us-gaap:StockholdersEquity', EQ, 'totalLabel')],
                         [('us-gaap:PreferredStockValue', D, 6e6, None), ('us-gaap:StockholdersEquity', D, 5454e6, None),
                          ('us-gaap:PreferredStockLiquidationPreferenceValue', D, 5750e6, None)],
                         extra={'balance_parenthetical': {'role': 'p', 'title': 'Parenthetical', 'members': {},
                                                          'lines': [_line('us-gaap:PreferredStockLiquidationPreferenceValue',
                                                                          'us-gaap:StatementLineItems', 0)]}})
        preferred = history.face_preferred(statement, D)
        self.assertEqual((preferred['value'], preferred['carrying_value']), (5750 * MILLION, 6 * MILLION))


class GeneralizationTests(unittest.TestCase):
    """Rules the generalization test (companies no review used) added."""

    def test_notes_and_loans_are_debt(self):
        # Oracle: NotesPayableCurrent 7,199 and LongTermNotesAndLoans 122,342 at 2026-05-31.
        statement = face([('us-gaap:NotesPayableCurrent', LIABCUR, None), ('us-gaap:LongTermNotesAndLoans', LIAB, None),
                          ('us-gaap:NotesReceivableNet', ASSETS, None)],
                         [('us-gaap:NotesPayableCurrent', D, 7199e6, None), ('us-gaap:LongTermNotesAndLoans', D, 122342e6, None),
                          ('us-gaap:NotesReceivableNet', D, 5e9, None)])
        self.assertEqual(history.face_debt(statement, D, leases=False)['value'], 129541 * MILLION)

    def test_operating_income_the_face_presents_stands_against_the_identities(self):
        # Starbucks: operating income includes income from equity investees, which no identity has.
        gaap = {**_rows('Revenues', [(K16[0], K16[1], *Y[2015], 37910.6e6)]),
                **_rows('CostsAndExpenses', [(K16[0], K16[1], *Y[2015], 34514.3e6)]),
                **_rows('OperatingIncomeLoss', [(K16[0], K16[1], *Y[2015], 3691.1e6)])}
        statement = face([('us-gaap:Revenues', 'us-gaap:IncomeStatementAbstract', None),
                          ('us-gaap:OperatingIncomeLoss', 'us-gaap:IncomeStatementAbstract', None)], [], kind='income',
                         accession=K16[0])
        line = record(gaap, faces={K16[0]: statement})['lines']['operating_income']
        self.assertEqual(line['values']['2015'], 3691.1e6)
        self.assertEqual((line['checks']['2015']['status'], line['checks']['2015']['identity_status']), ('consistent', 'not_carried'))
        self.assertEqual(record(gaap)['lines']['operating_income']['not_carried']['2015']['status'], 'not_carried')

    def test_a_dates_own_balance_sheet_comes_before_a_later_comparative(self):
        own = dict(face([('us-gaap:Assets', ASSETS, 'totalLabel'), ('us-gaap:Goodwill', ASSETS, None),
                         ('us-gaap:InventoryNet', ASSETS, None)],
                        [(concept, D, 1e9, None) for concept in ('us-gaap:Assets', 'us-gaap:Goodwill', 'us-gaap:InventoryNet')],
                        accession='0000773840-26-000013'), report_date=D, filed='2026-02-17')
        later = dict(own, accession='0000773840-26-000143', report_date='2026-09-30', filed='2026-10-22')
        later = {key: value for key, value in later.items() if key != '_dates'}
        self.assertEqual(peers._face_on({'a': later, 'b': own}, D)['accession'], '0000773840-26-000013')

    def test_a_spin_off_price_factor_is_not_a_split(self):
        chart = {'chart': {'result': [{'meta': {'exchangeTimezoneName': 'America/New_York'}, 'events': {'splits': {
            '1': {'date': 1782740400, 'numerator': 1907.0, 'denominator': 2000.0},
            '3': {'date': 1782740500, 'numerator': 0.9535, 'denominator': 1},
            '2': {'date': 1717479000, 'numerator': 10, 'denominator': 1}}}}]}}
        self.assertEqual([ratio for _, ratio in peers.splits(chart, '2024-01-01', '2026-11-27')], [10.0])


class ShareCountTests(unittest.TestCase):
    """B3 (Boeing), Netflix's opposite case, and M1 (Lilly's trust shares)."""

    def test_issued_shares_tagged_as_outstanding_become_issued_less_treasury(self):
        found = {'outstanding': ('us-gaap:CommonStockSharesOutstanding', Decimal(1012261159), 'x'),
                 'issued': ('us-gaap:CommonStockSharesIssued', Decimal(1012261159), 'x'),
                 'treasury': ('us-gaap:TreasuryStockCommonShares', Decimal(227562887), 'x')}
        references = {'cover': {'value': 785e6, 'date': '2026-01-20'}, 'weighted_diluted': {'value': 762.3e6}}
        counted = history.share_count(found, references=references)
        self.assertEqual((counted['value'], counted['status']), (784698272, 'derived'))

    def test_a_tag_the_references_confirm_is_kept_although_it_equals_issued(self):
        # Netflix's 'issued and outstanding' already leave its treasury shares out.
        found = {'outstanding': ('us-gaap:CommonStockSharesOutstanding', Decimal(4277571000), 'x'),
                 'issued': ('us-gaap:CommonStockSharesIssued', Decimal(4277571000), 'x'),
                 'treasury': ('us-gaap:TreasuryStockCommonShares', Decimal(259534600), 'x')}
        counted = history.share_count(found, references={'weighted_basic': {'value': 4296e6}})
        self.assertEqual((counted['value'], counted['status']), (4277571000, 'read'))
        self.assertEqual(history.share_count(found)['status'], 'gap')

    def test_a_count_far_from_every_reference_is_not_carried(self):
        self.assertIsNone(history.share_tie(785e6, {'cover': {'value': 790e6}}))
        self.assertIn('more than 15%', history.share_tie(1012e6, {'cover': {'value': 785e6}, 'weighted_diluted': {'value': 762e6}}))
        self.assertIsNone(history.share_tie(4250e6, {'cover': {'value': 425e6}}, [('2025-11-17', 10.0)]))   # a split between
        self.assertIsNotNone(history.share_tie(4250e6, {'cover': {'value': 425e6}}))

    def test_shares_presented_only_by_class_are_not_added(self):
        statement = face([('us-gaap:CommonStockSharesOutstanding', 'us-gaap:StatementLineItems', None)],
                         [('us-gaap:CommonStockSharesOutstanding', D, 1.7e9, {'us-gaap:StatementClassOfStockAxis': 'us-gaap:CommonClassAMember'}),
                          ('us-gaap:CommonStockSharesOutstanding', D, 0.24e9, {'us-gaap:StatementClassOfStockAxis': 'ext:ClassBMember'})],
                         kind='balance_parenthetical',
                         members={'us-gaap:StatementClassOfStockAxis': {'us-gaap:CommonClassAMember', 'ext:ClassBMember'}})
        counted = history.outstanding_shares({}, D, None, statement)
        self.assertEqual(counted['status'], 'gap')
        self.assertIn('only by class', counted['reason'])

    def test_peers_takes_employee_trust_shares_out_where_they_explain_basic_shares(self):
        gaap = {'WeightedAverageNumberOfSharesOutstandingBasic': {'units': {'shares': [
                    {'start': '2026-07-01', 'end': '2026-09-30', 'val': 891.9e6, 'filed': '2026-10-29', 'accn': '0000059478-26-000108',
                     'form': '10-Q'}]}},
                'CommonStockSharesHeldInEmployeeTrustShares': {'units': {'shares': [
                    {'end': '2025-12-31', 'val': 50e6, 'filed': '2026-02-12', 'accn': '0000059478-26-000013', 'form': '10-K'}]}}}
        record = {'notes': []}
        count, source = peers._basic_check(940745031, {'kind': 'x'}, (940745031, {}, '2026-10-26', 'cover'), gaap,
                                           '2026-11-27', {}, None, record)
        self.assertEqual(count, 890745031)
        self.assertIn('employee benefit trust', record['notes'][0])

    def test_peers_replaces_a_balance_sheet_tag_that_repeats_issued_shares(self):
        rows = lambda value: {'units': {'shares': [{'end': D, 'val': value, 'filed': '2026-01-30', 'accn': '0000012927-26-000004',
                                                    'form': '10-K'}]}}
        gaap = {'CommonStockSharesOutstanding': rows(1012261159), 'CommonStockSharesIssued': rows(1012261159),
                'TreasuryStockCommonShares': rows(227562887),
                'WeightedAverageNumberOfDilutedSharesOutstanding': {'units': {'shares': [
                    {'start': '2025-01-01', 'end': D, 'val': 762.3e6, 'filed': '2026-01-30', 'accn': '0000012927-26-000004',
                     'form': '10-K'}]}}}
        shares = (1012261159, {'concept': 'us-gaap:CommonStockSharesOutstanding'}, D, 'balance-sheet count')
        record = {'notes': []}
        checked = peers._check_shares(shares, gaap, {'facts': {'us-gaap': gaap}}, '2026-11-27', {}, 12927, record)
        self.assertEqual(checked[0], 784698272)


class PreferredClaimTests(unittest.TestCase):
    def figures(self, value, dividends):
        return {'preferred_stock': peers._figure(value, 'USD', {}), 'preferred_dividends': peers._figure(dividends, 'USD', {})}

    def test_par_value_beside_larger_dividends_takes_the_latest_liquidation_preference(self):
        # MetLife at 2026-09-30: preferred at $0.01 par, $2,905m preference tagged at 2025-12-31 (B4).
        gaap = {'PreferredStockLiquidationPreferenceValue': {'units': {'USD': [
            {'end': D, 'val': 2905e6, 'filed': '2026-02-20', 'accn': '0001099219-26-000013', 'form': '10-K'}]}}}
        figures, record = self.figures(0, 194e6), {'notes': []}
        peers._check_preferred_claim(figures, gaap, '2026-09-30', '2026-11-27', 1099219, record)
        self.assertEqual(figures['preferred_stock']['value'], 2905e6)
        self.assertEqual(figures['preferred_stock']['carried_from'], D)

    def test_par_value_with_no_preference_refuses_the_claim_and_book_multiples(self):
        figures, record = self.figures(0, 194e6), {'notes': []}
        peers._check_preferred_claim(figures, {}, '2026-09-30', '2026-11-27', 1, record)
        self.assertIsNone(figures['preferred_stock']['value'])
        self.assertEqual(figures['preferred_stock']['status'], 'n.a.')
        gaap = {'StockholdersEquity': {'units': {'USD': [{'end': '2026-09-30', 'val': 22226e6, 'filed': '2026-11-06',
                                                           'accn': '0001099219-26-000062', 'form': '10-Q'}]}}}
        peers._equity_figures(figures, gaap, '2026-09-30', D, '2026-11-27', 1, 'u', record)
        self.assertIsNone(figures['common_equity']['value'])


class CashPolicyTests(unittest.TestCase):
    def components(self, *items):
        return {name: {'value': value, 'facts': [{'concept': 'us-gaap:' + concept}]} for name, concept, value in items}

    def test_noncurrent_securities_leave_the_bridge_cash(self):
        # Merck's $1,603m of noncurrent marketable securities (minor 6).
        kept, left_out = peers._short_term_cash(self.components(('cash', 'CashAndCashEquivalentsAtCarryingValue', 14565e6),
                                                                ('noncurrent', 'MarketableSecuritiesNoncurrent', 956e6)),
                                                {'facts': {'us-gaap': {}}}, D, '2026-11-27')
        self.assertEqual(list(kept), ['cash'])
        self.assertIn('us-gaap:MarketableSecuritiesNoncurrent', left_out[0])

    def test_unsplit_securities_stay_only_where_they_fit_in_current_assets(self):
        payload = {'facts': {'us-gaap': {'AssetsCurrent': {'units': {'USD': [
            {'end': D, 'val': 80e9, 'filed': '2026-02-20', 'accn': '0001045810-26-000001', 'form': '10-K'}]}}}}}
        items = self.components(('cash', 'CashAndCashEquivalentsAtCarryingValue', 8e9),
                                ('securities', 'AvailableForSaleSecuritiesDebtSecurities', 34e9))
        kept, left_out = peers._short_term_cash(items, payload, D, '2026-11-27')
        self.assertEqual((sorted(kept), left_out), (['cash', 'securities'], []))
        kept, left_out = peers._short_term_cash(items, {'facts': {'us-gaap': {}}}, D, '2026-11-27')
        self.assertEqual(sorted(kept), ['cash'])
        self.assertIn('unclassified', left_out[0])

    def test_other_short_term_investments_are_read_beside_cash(self):
        self.assertIn('OtherShortTermInvestments', peers.SHORT_INVESTMENTS)


def _rows(concept, values, unit='USD'):
    """{concept: {'units': {unit: rows}}} from [(accession, filed, start, end, value)]."""
    rows = [dict({'accn': accession, 'filed': filed, 'form': '10-K', 'fp': 'FY', 'fy': int(end[:4]), 'end': end, 'val': value},
                 **({'start': start} if start else {})) for accession, filed, start, end, value in values]
    return {concept: {'units': {unit: rows}}}


K15, K16, K17 = ('0000000002-15-000001', '2015-02-20'), ('0000000002-16-000001', '2016-02-20'), ('0000000002-17-000001', '2017-02-20')
Y = {2013: ('2013-01-01', '2013-12-31'), 2014: ('2014-01-01', '2014-12-31'), 2015: ('2015-01-01', '2015-12-31'),
     2016: ('2016-01-01', '2016-12-31')}


def record(gaap, **kwargs):
    payload = {'cik': 2, 'facts': {'us-gaap': gaap}}
    calendar, _ = history.fiscal_calendar(gaap)
    return history.annual_record(payload, cik=2, calendar=calendar, **kwargs)


class AnnualBasisTests(unittest.TestCase):
    def test_a_restated_year_beside_an_unrestated_one_is_a_basis_break(self):
        # MetLife's 2015 revenue restated in the 2017 10-K; its 2014 from the 2016 10-K (M5).
        gaap = _rows('Revenues', [(K16[0], K16[1], *Y[2014], 73316e6), (K16[0], K16[1], *Y[2015], 69951e6),
                                  (K17[0], K17[1], *Y[2015], 61343e6), (K17[0], K17[1], *Y[2016], 60787e6)])
        annual = record(gaap)
        crossing = next(item for item in annual['annual_breaks'] if item['line'] == 'revenue')
        self.assertEqual((crossing['between'], crossing['kind']), ([2014, 2015], 'restatement'))
        self.assertAlmostEqual(crossing['same_basis_growth'], 69951 / 73316 - 1)
        self.assertAlmostEqual(crossing['mixed_basis_growth'], 61343 / 73316 - 1)
        self.assertEqual(annual['lines']['revenue']['basis_breaks'], [2015])

    def test_a_note_level_total_below_net_sales_is_not_revenue(self):
        # Procter & Gamble's fiscal 2014 10-K: us-gaap:Revenues 28,400 beside SalesRevenueNet 82,006 (B2).
        gaap = {**_rows('Revenues', [(K16[0], K16[1], *Y[2014], 28400e6)]),
                **_rows('SalesRevenueNet', [(K16[0], K16[1], *Y[2014], 82006e6), (K16[0], K16[1], *Y[2015], 83062e6)])}
        annual = record(gaap)
        self.assertEqual(annual['lines']['revenue']['values']['2014'], 82006 * MILLION)
        self.assertEqual(annual['lines']['revenue']['sources']['2014']['concept'], 'us-gaap:SalesRevenueNet')

    def test_a_revenue_move_no_other_line_shares_is_not_carried(self):
        gaap = {**_rows('Revenues', [(K15[0], K15[1], *Y[2014], 83680e6), (K16[0], K16[1], *Y[2014], 28400e6),
                                     (K16[0], K16[1], *Y[2015], 29200e6)]),
                **_rows('OperatingIncomeLoss', [(K15[0], K15[1], *Y[2014], 13000e6), (K16[0], K16[1], *Y[2014], 13000e6)])}
        annual = record(gaap)
        self.assertNotIn('2014', annual['lines']['revenue']['values'])
        self.assertEqual(annual['lines']['revenue']['not_carried']['2014']['status'], 'implausible_restatement')

    def test_the_face_income_statement_gates_the_concept(self):
        gaap = {**_rows('Revenues', [(K16[0], K16[1], *Y[2015], 28400e6)]),
                **_rows('OperatingIncomeLoss', [(K16[0], K16[1], *Y[2015], 5e9)])}
        statement = face([('us-gaap:SalesRevenueNet', 'us-gaap:IncomeStatementAbstract', None)], [], kind='income',
                         accession=K16[0])
        annual = record(gaap, faces={K16[0]: statement})
        self.assertNotIn('2015', annual['lines']['revenue']['values'])
        self.assertNotIn('2015', annual['lines']['operating_income']['values'])
        reason = next(gap['reason'] for gap in annual['gaps'] if gap['line'] == 'operating_income')
        self.assertIn('does not present us-gaap:OperatingIncomeLoss', reason)
        kept = annual['lines']['operating_income']['not_carried']['2015']
        self.assertEqual((kept['value'], kept['status'], kept['source']['form']), (5e9, 'not_on_face', '10-K'))
        period = {'start': Y[2015][0], 'end': Y[2015][1]}
        fact = peers._line_source(annual['lines']['operating_income'], '2015', period, 2, 'u', 'USD')
        self.assertEqual((fact['value'], fact['accession']), (5e9, K16[0]))

    def test_equity_tagged_only_with_noncontrolling_interests_is_derived(self):
        # Visa tags only the total including noncontrolling interests and has none (minor 2).
        gaap = {**_rows('Revenues', [(K16[0], K16[1], *Y[2015], 15e9)]),
                **_rows('StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest', [(K16[0], K16[1], None, '2015-12-31', 30e9)])}
        annual = record(gaap)
        self.assertEqual(annual['lines']['equity']['values']['2015'], 30e9)
        self.assertIn('no noncontrolling interest', annual['lines']['equity']['sources']['2015']['derived'])

    def test_share_lines_say_their_basis_and_always_carry_the_adjusted_series(self):
        gaap = {**_rows('Revenues', [(K16[0], K16[1], *Y[2015], 15e9)]),
                **_rows('WeightedAverageNumberOfDilutedSharesOutstanding', [(K16[0], K16[1], *Y[2015], 400e6)], unit='shares')}
        line = record(gaap)['lines']['diluted_shares']
        self.assertIn('as reported', line['values_basis'])
        self.assertEqual(line['values_split_adjusted'], {'2015': 400e6})


def _obs(value, decimals=-6):
    return {'value': Decimal(str(value)), 'decimals': decimals, 'dims': {}, 'unit': 'USD'}


class SegmentRuleTests(unittest.TestCase):
    def test_a_segment_axis_subtotal_is_set_aside(self):
        # Pfizer 2011: 'Reportable segment' is Primary Care + Specialty Care and Oncology + EP&EM (M3).
        members = {'pfe:PrimaryCareMember': {2011: _obs(22670e6)}, 'pfe:SpecialtyCareMember': {2011: _obs(16568e6)},
                   'pfe:EstablishedProductsMember': {2011: _obs(18509e6)}, 'pfe:OtherMember': {2011: _obs(3288e6)},
                   'pfe:ReportableSegmentMember': {2011: _obs(57747e6)},
                   'pfe:CertainSignificantItemsMember': {2011: _obs(0), 2010: _obs(0)}}
        totals = {'us-gaap:Revenues': {2011: (Decimal(str(61035e6)), -6)}}
        kept, set_aside = history._set_aside_members('revenue', 'us-gaap:Revenues', members, totals)
        self.assertEqual(sorted(set_aside), ['pfe:CertainSignificantItemsMember', 'pfe:ReportableSegmentMember'])
        self.assertEqual(sorted(set_aside['pfe:ReportableSegmentMember']['subtotal_of']),
                         ['pfe:EstablishedProductsMember', 'pfe:PrimaryCareMember', 'pfe:SpecialtyCareMember'])
        self.assertEqual(len(kept), 4)

    def test_a_structure_change_inside_one_filing_is_a_reorganization(self):
        # Netflix's fiscal 2013 10-K: fiscal 2011 as Domestic and International, fiscal 2012 split further (M4).
        record_ = {'accession': '0001065280-14-000006', 'filed': '2014-02-03'}
        members = history._Members([])
        line_members = {'nflx:DomesticMember': {'values': {'2011': 1}}, 'nflx:InternationalMember': {'values': {'2011': 1}},
                        'nflx:DomesticStreamingMember': {'values': {'2012': 1}}, 'nflx:DomesticDvdMember': {'values': {'2012': 1}},
                        'nflx:InternationalStreamingMember': {'values': {'2012': 1}}}
        found = history._breaks('revenue', {2011: record_, 2012: record_}, {record_['accession']: {}}, members, line_members, {})
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]['kind'], 'reorganization')
        self.assertTrue(found[0]['within_one_filing'])
        self.assertIn('nflx:DomesticDvdMember', found[0]['segments_added'])


class LinkbaseParsingTests(unittest.TestCase):
    def test_role_definitions_are_classified(self):
        cases = {'9952151 - Statement - Consolidated Results of Operations': 'income',
                 '0000004 - Statement - CONSOLIDATED STATEMENTS OF INCOME AND COMPREHENSIVE INCOME': 'income',
                 '0000002 - Statement - Consolidated Balance Sheets (Parenthetical)': 'balance_parenthetical',
                 '0000003 - Statement - Statement of Financial Condition': 'balance',
                 '0000001 - Document - Cover Page': 'cover',
                 '0000009 - Statement - Condensed Consolidating Balance Sheets': None,
                 '0000020 - Disclosure - Debt': None,
                 '0000006 - Statement - Consolidated Statements of Changes in Shareholders\' Equity': 'equity'}
        for definition, kind in cases.items():
            self.assertEqual(history.classify_role(definition)[0], kind, definition)

    def test_linkbases_with_a_dtd_are_refused(self):
        with self.assertRaises(ValueError):
            history.statement_roles(b'<!DOCTYPE x [<!ENTITY a "b">]><schema/>')

    def test_a_filing_without_a_schema_is_unavailable_not_an_error(self):
        with tempfile.TemporaryDirectory() as cache:
            retriever = history._Retriever(cache, fetch=FakeSEC())
            found = history.face_statements(18230, {'accession': '0000018230-25-000008', 'form': '10-K', 'filed': '2025-02-14'},
                                            retriever)
        self.assertEqual(found['status'], 'unavailable')
        self.assertIn('could not be read', found['reason'])


if __name__ == '__main__':
    unittest.main()
