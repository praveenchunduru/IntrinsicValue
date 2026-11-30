"""The failure classes of review-data-5, offline: one test or more per finding, on small statements built from each filer's shape.

B1/M1: a share count is never derived from parts the filing rounds more coarsely than the result needs; the equity
statement's ending count is the independent check, and the basis states what the check found. B2: redeemable
noncontrolling interests (temporary equity) are noncontrolling interests. B3/M2: a balance figure is read only from a
balance sheet that presents the date as a column, and a replacement says what it replaced and why. The filings behind each
case are named in the test.
"""
from decimal import Decimal
from pathlib import Path
import sys
import unittest

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / 'tools') not in sys.path:
    sys.path.insert(0, str(ROOT / 'tools'))

import data_panel  # noqa: E402
from investmentideas import history  # noqa: E402
from test_data_review_3 import K25, K26, Y24, Y25, _rows, record  # noqa: E402
from test_data_review_4 import ASSETS, BASE_FACTS, CURRENT, EQ, LIAB, D, P, balance, face  # noqa: E402

AXIS = 'us-gaap:StatementEquityComponentsAxis'
COMMON = 'us-gaap:CommonStockMember'


def disney(issued=1900e6, treasury=47e6, ending=1812e6, issued_decimals=-8, equity_statement=True, concept='us-gaap:CommonStockSharesOutstanding'):
    """Disney 2024: outstanding and issued tagged 1.9 billion (rounded to 0.1 billion), 47 million treasury shares, the
    equity statement's common stock column ending at 1,812 million."""
    parenthetical = [('us-gaap:CommonStockSharesIssued', EQ, None, 'Common stock, shares issued'),
                     ('us-gaap:CommonStockSharesOutstanding', EQ, None, 'Common stock, shares outstanding'),
                     ('us-gaap:TreasuryStockCommonShares', EQ, None, 'Treasury shares')]
    facts = [('us-gaap:CommonStockSharesIssued', D, issued, None, None, 'shares', issued_decimals),
             ('us-gaap:CommonStockSharesOutstanding', D, issued, None, None, 'shares', issued_decimals),
             ('us-gaap:TreasuryStockCommonShares', D, treasury, None, None, 'shares', -6)]
    extra = {'balance_parenthetical': (parenthetical, {}, {})}
    if equity_statement:
        extra['equity'] = ([(concept, EQ, None, 'Ending balance, shares')], {}, {})
        facts.append((concept, D, ending, {AXIS: COMMON}, None, 'shares', -6))
    return balance([], facts, extra=extra)


REFERENCES = {'cover': {'value': 1785288846, 'date': '2026-11-05'}, 'weighted_basic': {'value': 1825e6, 'accession': 'x'}}


class DisneyShares(unittest.TestCase):
    """B1, M1: Disney's issued count is rounded to 0.1 billion; issued less treasury was 1,853 million against 1,812 million."""

    def test_the_equity_statements_ending_count_replaces_a_count_derived_from_a_rounded_issued_count(self):
        counted = history.outstanding_shares({}, D, None, disney(), REFERENCES)
        self.assertEqual(counted['value'], 1812e6)
        self.assertEqual(counted['status'], 'read')
        self.assertEqual(counted['equity_statement']['outcome'], 'passed')
        self.assertEqual(counted['equity_statement']['value'], 1812e6)

    def test_the_basis_reports_the_roundings_and_never_says_agree(self):
        counted = history.outstanding_shares({}, D, None, disney(), REFERENCES)
        self.assertNotIn('agree', counted['basis'])
        self.assertIn('rounded to 100,000,000', counted['basis'])
        self.assertIn('1,853,000,000', counted['basis'])      # what issued less treasury would have been

    def test_without_an_equity_statement_the_cover_count_is_carried_and_stated(self):
        counted = history.outstanding_shares({}, D, None, disney(equity_statement=False), REFERENCES)
        self.assertEqual(counted['status'], 'cover_count')
        self.assertEqual(counted['value'], 1785288846)
        self.assertIn('2026-11-05', counted['basis'])
        self.assertIn('not the balance-sheet-date count', counted['basis'])
        self.assertEqual(counted['source_date'], '2026-11-05')

    def test_without_an_equity_statement_or_a_cover_count_it_is_a_gap_never_issued_less_treasury(self):
        counted = history.outstanding_shares({}, D, None, disney(equity_statement=False), {})
        self.assertEqual(counted['status'], 'gap')
        self.assertIsNone(counted['value'])
        self.assertIn('rounded to 100,000,000', counted['reason'])

    def test_an_equity_statement_count_the_rounding_cannot_explain_fails_the_check(self):
        # Issued 1,900 million rounded to 0.1 billion: issued less treasury, 1,853 million, is within +/-50.5 million of
        # 1,812 million, so the statement stands; an ending count of 1,700 million is not, and no count is carried.
        counted = history.outstanding_shares({}, D, None, disney(ending=1700e6), REFERENCES)
        self.assertEqual(counted['status'], 'gap')
        self.assertEqual(counted['equity_statement']['outcome'], 'failed')
        self.assertNotIn('agree', counted['reason'])

    def test_a_precise_derived_count_the_statement_contradicts_fails_where_the_statement_is_nearer_the_references(self):
        # Issued tagged to the unit: issued less treasury is 1,953 million; the statement's 1,812 million is within 0.2%
        # of the cover count and the weighted shares, the derived count 9% away.
        counted = history.outstanding_shares({}, D, None, disney(issued=2000e6, issued_decimals=0),
                                             {'cover': {'value': 1810939306, 'date': '2026-11-05'},
                                              'weighted_basic': {'value': 1825e6, 'accession': 'x'}})
        self.assertEqual(counted['status'], 'gap')
        self.assertEqual(counted['equity_statement']['outcome'], 'failed')
        self.assertIn('the share check fails', counted['reason'])

    def test_an_equity_column_holding_the_issued_count_is_not_an_outstanding_count(self):
        # AT&T's equity statement shows its 7,621 million issued shares beside 583 million in treasury; Salesforce's 1,009 million.
        face_att = disney(issued=7620748598, treasury=583246242, ending=7621e6, issued_decimals=0)
        face_att['_index'].plain[('us-gaap:CommonStockSharesOutstanding', (None, D))] = (Decimal(7620748598), 'shares', 0)
        counted = history.outstanding_shares({}, D, None, face_att, {'cover': {'value': 7050e6, 'date': '2026-02-01'},
                                                                      'weighted_basic': {'value': 7150e6, 'accession': 'x'}})
        self.assertEqual(counted['value'], 7620748598 - 583246242)
        self.assertTrue(counted['equity_statement']['outcome'].startswith('not_applicable'))

    def test_a_statement_on_another_split_basis_is_no_check(self):
        # Intuitive's equity statement before its 3-for-1 split (38.8 million), the balance sheet after it (116.4 million).
        counted = history.share_count({'outstanding': ('us-gaap:CommonStockSharesOutstanding', Decimal(116400000), 'balance')},
                                      references={'cover': {'value': 116e6}, 'weighted_basic': {'value': 115e6}},
                                      statement={'concept': 'x', 'value': Decimal(38800000), 'half_unit': Decimal(500000)})
        self.assertEqual(counted['value'], 116400000)
        self.assertIn('split', counted['equity_statement']['outcome'])

    def test_a_count_derived_from_precise_parts_says_what_it_compared_not_agree(self):
        found = {'outstanding': ('us-gaap:CommonStockSharesOutstanding', Decimal(1000000000), 'balance'),
                 'issued': ('us-gaap:CommonStockSharesIssued', Decimal(1000000000), 'balance'),
                 'treasury': ('us-gaap:TreasuryStockCommonShares', Decimal(227562887), 'balance')}
        counted = history.share_count(found, references={'cover': {'value': 772e6}, 'weighted_diluted': {'value': 762e6}},
                                      rounding={'issued': Decimal('0.5'), 'treasury': Decimal('0.5')})
        self.assertEqual(counted['value'], 1000000000 - 227562887)
        self.assertNotIn('agree', counted['basis'])
        self.assertIn('cover 772,000,000', counted['basis'])

    def test_the_line_carries_the_statement_count_and_its_check(self):
        gaap = {**_rows('Revenues', [(K26[0], K26[1], *Y25, 90e9)]),
                **_rows('CommonStockSharesOutstanding', [(K26[0], K26[1], None, D, 1900e6)], unit='shares'),
                **_rows('WeightedAverageNumberOfSharesOutstandingBasic', [(K26[0], K26[1], *Y25, 1825e6)], unit='shares')}
        line = record(gaap, faces={K26[0]: disney()})['lines']['shares_outstanding']
        self.assertEqual(line['values']['2025'], 1812e6)
        source = line['sources']['2025']
        self.assertEqual(source['share_checks']['equity_statement']['outcome'], 'passed')
        self.assertEqual(source['face_check']['companyfacts_reading'], 1900e6)
        self.assertNotIn('agree', source['derived'])


def minority(redeemable=9055e6, label='Redeemable noncontrolling interest', concept='us-gaap:RedeemableNoncontrollingInterestEquityCarryingAmount'):
    """Disney 2023: 4,680 of noncontrolling interests in equity and a redeemable noncontrolling interest between liabilities and equity."""
    lines = [(concept, LIAB, None, label)]
    equity = [('us-gaap:MinorityInterest', EQ, None, 'Noncontrolling interests')]
    facts = [(concept, day, redeemable, None) for day in (D, P)] + [('us-gaap:MinorityInterest', day, 4680e6, None) for day in (D, P)]
    return balance(lines, facts, equity_lines=equity)


class RedeemableNoncontrollingInterests(unittest.TestCase):
    """B2: history read MinorityInterest alone; the redeemable claim of the subsidiary's outside holders was left out."""

    def gaap(self):
        return {**_rows('Revenues', [(K26[0], K26[1], *Y25, 90e9)]),
                **_rows('MinorityInterest', [(K26[0], K26[1], None, D, 4680e6)])}

    def test_a_redeemable_noncontrolling_interest_is_added_to_the_noncontrolling_interests(self):
        line = record(self.gaap(), faces={K26[0]: minority()})['lines']['noncontrolling_interest']
        self.assertEqual(line['values']['2025'], 4680e6 + 9055e6)
        source = line['sources']['2025']
        self.assertEqual(source['redeemable_included']['value'], 9055e6)
        self.assertIn('us-gaap:RedeemableNoncontrollingInterestEquityCarryingAmount', source['redeemable_included']['concepts'])
        self.assertIn('temporary equity', source['redeemable_included']['basis'])
        self.assertEqual(source['face_check'], {'status': 'replaced', 'companyfacts_reading': 4680e6, 'companyfacts_basis': 'us-gaap:MinorityInterest'})

    def test_a_temporary_equity_total_that_is_not_a_noncontrolling_interest_is_not_added(self):
        # Salesforce 2012: 'Temporary equity' of 78.7 million tagged IncludingPortionAttributableToNoncontrollingInterests.
        statement = minority(redeemable=78.7e6, label='Temporary equity',
                             concept='us-gaap:TemporaryEquityCarryingAmountIncludingPortionAttributableToNoncontrollingInterests')
        line = record(self.gaap(), faces={K26[0]: statement})['lines']['noncontrolling_interest']
        self.assertEqual(line['values']['2025'], 4680e6)

    def test_the_equity_line_alone_keeps_the_records_precise_figure(self):
        statement = balance([], [('us-gaap:MinorityInterest', day, 92e6, None) for day in (D, P)],
                            equity_lines=[('us-gaap:MinorityInterest', EQ, None, 'Noncontrolling interests')])
        gaap = {**_rows('Revenues', [(K26[0], K26[1], *Y25, 90e9)]), **_rows('MinorityInterest', [(K26[0], K26[1], None, D, 92271000)])}
        line = record(gaap, faces={K26[0]: statement})['lines']['noncontrolling_interest']
        self.assertEqual(line['values']['2025'], 92271000)

    def test_the_panel_flags_a_claim_the_balance_sheet_presents_and_the_line_leaves_out(self):
        statement = minority()
        faces = {K26[0]: statement}
        checks = data_panel.Checks('X', 'history')
        data_panel._check_noncontrolling_complete(checks, '2025', D, {'noncontrolling_interest': {'values': {'2025': 4680e6}}}, faces)
        self.assertEqual([item['invariant'] for item in checks.result()['violations']], ['complete'])
        checks = data_panel.Checks('X', 'history')
        data_panel._check_noncontrolling_complete(checks, '2025', D, {'noncontrolling_interest': {'values': {'2025': 4680e6 + 9055e6}}}, faces)
        self.assertEqual(checks.result()['violations'], [])

    def test_the_panel_counts_a_concept_once_and_leaves_out_the_parts_of_a_total(self):
        # Prologis presents MinorityInterest on two lines; AIG's redeemable total 8,523 covers 8,427 and 96 beside it.
        parts = [('us-gaap:RedeemableNoncontrollingInterestEquityCarryingAmount', LIAB, None, 'Redeemable noncontrolling interest'),
                 ('ext:RedeemableNoncontrollingInterestHeldByDepartmentOfTreasury', LIAB, None, 'Held by Treasury')]
        statement = balance(parts, [(parts[0][0], day, 8523e6, None) for day in (D, P)] + [(parts[1][0], day, 8427e6, None) for day in (D, P)] +
                            [('us-gaap:MinorityInterest', day, 855e6, None) for day in (D, P)],
                            equity_lines=[('us-gaap:MinorityInterest', EQ, None, 'Noncontrolling interests'),
                                          ('us-gaap:MinorityInterest', EQ, None, 'Noncontrolling interests, total')])
        lines = {'noncontrolling_interest': {'values': {'2025': 8523e6 + 855e6},
                                             'sources': {'2025': {'lines_covered_by_a_total': ['ext:RedeemableNoncontrollingInterestHeldByDepartmentOfTreasury']}}}}
        checks = data_panel.Checks('X', 'history')
        data_panel._check_noncontrolling_complete(checks, '2025', D, lines, {K26[0]: statement})
        self.assertEqual(checks.result()['violations'], [])


def csx_faces():
    """CSX 2022: the FY2023 10-K's balance sheet presents 2023 and 2022 (cash 1,958, short-term investments 129); the FY2024
    10-K's presents 2024 and 2023, and its cash flow statement and equity statement reach 2022 with 1,933 of closing cash."""
    cash = 'us-gaap:CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents'
    lines = [(cash, CURRENT, None, 'Cash and cash equivalents'), ('us-gaap:ShortTermInvestments', CURRENT, None, 'Short-term investments'),
             ('us-gaap:AssetsCurrent', CURRENT, 'totalLabel', 'Total current assets'), ('us-gaap:Assets', ASSETS, 'totalLabel', 'Total assets'),
             ('us-gaap:Liabilities', LIAB, 'totalLabel', 'Total liabilities'), ('us-gaap:StockholdersEquity', EQ, 'totalLabel', "Total equity"),
             ('us-gaap:LiabilitiesAndStockholdersEquity', EQ, 'totalLabel', 'Total liabilities and equity')]
    q, r, s = '2022-12-31', '2023-12-31', '2024-12-31'

    def facts(day, cash_value, investments):
        return [(cash, day, cash_value, None), ('us-gaap:ShortTermInvestments', day, investments, None),
                ('us-gaap:AssetsCurrent', day, 5e9, None), ('us-gaap:Assets', day, 40e9, None), ('us-gaap:Liabilities', day, 30e9, None),
                ('us-gaap:StockholdersEquity', day, 10e9, None), ('us-gaap:LiabilitiesAndStockholdersEquity', day, 40e9, None)]
    older = face({'balance': (lines, {}, {})}, facts(q, 1958e6, 129e6) + facts(r, 1436e6, 0), accession='0000000003-24-000001',
                 filed='2024-02-14', report_date=r)
    newer = face({'balance': (lines, {}, {})}, facts(r, 1436e6, 0) + facts(s, 1005e6, 0) + [
        (cash, q, 1933e6, None), ('us-gaap:Assets', q, 40e9, None), ('us-gaap:StockholdersEquity', q, 10e9, None),
        ('us-gaap:LiabilitiesAndStockholdersEquity', q, 40e9, None)], accession='0000000003-25-000001', filed='2025-02-27', report_date=s)
    return older, newer


class BalanceFigureFromABalanceSheetColumn(unittest.TestCase):
    """B3, M2: a later filing's cash flow statement ends 2022 with 1,933 of cash; its balance sheet presents 2023 and 2024."""

    def gaap(self, own_cash=None):
        rows = {**_rows('Revenues', [('0000000003-24-000001', '2024-02-14', *Y24, 14e9), ('0000000003-25-000001', '2025-02-27', *Y25, 14e9),
                                    ('0000000003-23-000001', '2023-02-15', ('2022-01-01', '2022-12-31')[0], '2022-12-31', 14e9)])}
        if own_cash is not None:
            rows.update(_rows('CashAndCashEquivalentsAtCarryingValue', [('0000000003-23-000001', '2023-02-15', None, '2022-12-31', own_cash)]))
        return rows

    def test_a_date_only_the_cash_flow_and_equity_statements_reach_is_not_a_balance_sheet_column(self):
        older, newer = csx_faces()
        self.assertTrue(history.face_has_period(older, '2022-12-31'))
        self.assertFalse(history.face_has_period(newer, '2022-12-31'))
        self.assertTrue(history.face_has_period(newer, '2023-12-31'))

    def test_the_balance_sheet_that_presents_the_year_gives_the_cash(self):
        older, newer = csx_faces()
        cash = record(self.gaap(), faces={older['accession']: older, newer['accession']: newer})['lines']['cash_and_current_investments']
        self.assertEqual(cash['values']['2022'], 1958e6 + 129e6)
        source = cash['sources']['2022']
        self.assertEqual(source['filing'], older['accession'])
        self.assertEqual(source['role'], 'r-balance')
        self.assertEqual(source['statement_kind'], 'balance')

    def test_a_replacement_names_both_readings_the_source_and_why(self):
        older, newer = csx_faces()
        cash = record(self.gaap(own_cash=1000e6), faces={older['accession']: older, newer['accession']: newer})['lines']['cash_and_current_investments']
        check = cash['sources']['2022']['face_check']
        self.assertEqual(check['status'], 'replaced')
        self.assertEqual(check['companyfacts_reading'], 1000e6)
        self.assertEqual(check['companyfacts_basis'], 'us-gaap:CashAndCashEquivalentsAtCarryingValue')
        self.assertIn('presents 2022-12-31 as a column', check['reason'])
        self.assertIn('2,087,000,000', check['reason'])
        self.assertIn('1,000,000,000', check['reason'])
        self.assertIn(older['accession'], check['reason'])

    def test_the_panel_flags_a_figure_cited_to_a_balance_sheet_that_does_not_present_the_date(self):
        older, newer = csx_faces()
        checks = data_panel.Checks('X', 'history')
        data_panel._check_presented_column(checks, 'cash_and_current_investments', '2022', '2022-12-31', {}, newer)
        self.assertEqual([item['invariant'] for item in checks.result()['violations']], ['face_value'])
        checks = data_panel.Checks('X', 'history')
        data_panel._check_presented_column(checks, 'cash_and_current_investments', '2022', '2022-12-31', {}, older)
        self.assertEqual(checks.result()['violations'], [])

    def test_the_panel_flags_a_share_count_the_equity_statement_contradicts(self):
        statement = disney()
        checks = data_panel.Checks('X', 'history')
        data_panel._check_share_equity_statement(checks, '2025', D, 1853000000, {'derived': 'x'}, statement, {'a': statement},
                                                 [1785288846.0, 1825e6], [1810939306.0])
        self.assertEqual([item['invariant'] for item in checks.result()['violations']], ['independent_check'])
        checks = data_panel.Checks('X', 'history')
        data_panel._check_share_equity_statement(checks, '2025', D, 1812e6, {'derived': 'x'}, statement, {'a': statement},
                                                 [1785288846.0, 1825e6], [1810939306.0])
        self.assertEqual(checks.result()['violations'], [])
        checks = data_panel.Checks('X', 'history')
        data_panel._check_share_equity_statement(checks, '2025', D, 1812e6, {'derived': 'the cover count and weighted shares agree'},
                                                 statement, {'a': statement}, [1700e6])
        self.assertIn('honest_basis', [item['invariant'] for item in checks.result()['violations']])


class MinorFindings(unittest.TestCase):
    """m1, m3: a later reading is a rounding only where the earlier rounds to it (or the later truncates it); a concept that names
    debt with an operating liability is a stated mixed line. (m2 was tried and reverted: see fixes-data-5.md.)"""

    def test_m1_a_later_reading_is_a_rounding_only_if_the_earlier_rounds_to_it(self):
        # Nucor FY2022 tax: 2,165,204 thousand in its own 10-K, 2,166 million in the later one.
        kind = history.change_kind({'value': 2165204000, 'filed': 'a'}, {'value': 2166000000, 'filed': 'b'}, 'money', [])
        self.assertEqual(kind, 'restatement')
        kind = history.change_kind({'value': 2165604000, 'filed': 'a'}, {'value': 2166000000, 'filed': 'b'}, 'money', [])
        self.assertEqual(kind, 'rounding')
        # A filer that truncates (Illinois Tool Works' 2,030,634 thousand, 2,030 million later) keeps the precise reading.
        kind = history.change_kind({'value': 2030634000, 'filed': 'a'}, {'value': 2030000000, 'filed': 'b'}, 'money', [])
        self.assertEqual(kind, 'rounding')

    def test_m3_a_concept_naming_debt_with_payables_is_a_stated_mixed_line(self):
        # Applied Materials 2014: ext:AccountsPayableandAccruedLiabilitiesCurrentandDebtCurrent, 1,883 million.
        concept = 'ext:AccountsPayableandAccruedLiabilitiesCurrentandDebtCurrent'
        statement = balance([(concept, LIAB, None, 'Accounts payable and accrued expenses'),
                             ('us-gaap:LongTermDebtNoncurrent', LIAB, None, 'Long-term debt')],
                            [(concept, day, 1883e6, None) for day in (D, P)] + [('us-gaap:LongTermDebtNoncurrent', day, 1947e6, None)
                                                                                 for day in (D, P)])
        self.assertEqual(history.debt_line_kind({'concept': concept, 'text': 'Accounts payable and accrued expenses'}), 'mixed')
        found = history.face_debt(statement, D)
        self.assertEqual(found['value'], 1947e6)
        self.assertEqual([item['concept'] for item in found['mixed_lines_left_out']], [concept])
        # The panel's completeness check takes a stated mixed line as left out on purpose.
        source = {'face_lines': found['lines'], 'mixed_lines_left_out': found['mixed_lines_left_out']}
        checks = data_panel.Checks('X', 'history')
        data_panel._check_complete(checks, 'total_debt', '2025', D, source, statement, data_panel.DEBT_WORDS, data_panel.DEBT_RULES,
                                   ('liabilities', 'current_liabilities'))
        self.assertEqual(checks.result()['violations'], [])


if __name__ == '__main__':
    unittest.main()
