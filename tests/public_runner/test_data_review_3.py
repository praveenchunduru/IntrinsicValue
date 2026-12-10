"""The rules of review-data-3, offline: one test per finding, on small statements built from each filer's shape.

The real filings behind each case are named in the test; tests/public_runner/test_data_panel.py runs trimmed copies of
those filings end to end through the panel's invariant checks.
"""
from decimal import Decimal
import unittest

from investmentideas import history, peers

MILLION = 1_000_000
D, P = '2025-12-31', '2024-12-31'
ASSETS, CURRENT, LIAB, LIABCUR, EQ = ('us-gaap:AssetsAbstract', 'us-gaap:AssetsCurrentAbstract', 'us-gaap:LiabilitiesAbstract',
                                      'us-gaap:LiabilitiesCurrentAbstract', 'us-gaap:StockholdersEquityAbstract')
SEG, CONS, VIE = 'us-gaap:StatementBusinessSegmentsAxis', 'srt:ConsolidationItemsAxis', 'us-gaap:VariableInterestEntitiesByClassificationOfEntityAxis'


def _line(concept, parent, position, label=None, ancestors=None):
    return {'concept': concept, 'label': label, 'parent': parent, 'position': position,
            'ancestors': ancestors if ancestors is not None else ['us-gaap:StatementOfFinancialPositionAbstract', parent]}


def face(lines, facts, kind='balance', members=None, accession='0000000001-26-000001', filed='2026-02-01', extra=None,
         report_date=D):
    """A face record as face_statements returns it: (concept, parent, label[, ancestors]) lines and
    (concept, end, value, dims[, start]) facts; a fact with a start is a duration."""
    rows = [_line(concept, parent, index, label, rest[0] if rest else None) for index, (concept, parent, label, *rest) in enumerate(lines)]
    parsed = []
    for concept, day, value, dims, *start in facts:
        unit = 'shares' if 'Shares' in concept else 'USD/shares' if 'PerShare' in concept else 'USD'
        parsed.append({'concept': concept, 'dims': dict(dims or {}), 'start': start[0] if start else None, 'end': day,
                       'instant': not start, 'value': Decimal(str(value)), 'decimals': -6, 'unit': unit})
    statements = {kind: {'role': 'r', 'title': 'Consolidated Balance Sheet' if kind == 'balance' else kind.title(),
                         'lines': rows, 'members': members or {}}}
    for name, (extra_lines, extra_members) in (extra or {}).items():
        statements[name] = {'role': 'r-' + name, 'title': name.title(), 'members': extra_members or {},
                            'lines': [_line(concept, parent, index, label) for index, (concept, parent, label) in enumerate(extra_lines)]}
    return {'accession': accession, 'form': '10-K', 'filed': filed, 'report_date': report_date, 'status': 'read',
            'statements': statements, '_index': history.FaceIndex(parsed)}


def balance(debt_lines, debt_facts, members=None, extra_lines=(), extra_facts=(), **kwargs):
    """A balance sheet with assets, the given liability lines and equity, so it presents its dates."""
    lines = [('us-gaap:CashAndCashEquivalentsAtCarryingValue', CURRENT, None), ('us-gaap:AssetsCurrent', CURRENT, 'totalLabel'),
             ('us-gaap:Assets', ASSETS, 'totalLabel')] + list(debt_lines) + [
        ('us-gaap:Liabilities', LIAB, 'totalLabel'), ('us-gaap:StockholdersEquity', EQ, 'totalLabel')] + list(extra_lines)
    facts = [(concept, day, value, None) for day in (D, P) for concept, value in (
        ('us-gaap:CashAndCashEquivalentsAtCarryingValue', 5e9), ('us-gaap:AssetsCurrent', 40e9), ('us-gaap:Assets', 100e9),
        ('us-gaap:Liabilities', 60e9), ('us-gaap:StockholdersEquity', 40e9))] + list(debt_facts) + list(extra_facts)
    return face(lines, facts, members=members, **kwargs)


FORD_MEMBERS = {SEG: {'ext:CompanyExcludingFordCreditMember', 'ext:FordCreditMember'}, CONS: {'us-gaap:OperatingSegmentsMember'},
                VIE: {'us-gaap:VariableInterestEntityPrimaryBeneficiaryMember'}}


def ford(member, value, concept='us-gaap:DebtCurrent', day=D):
    return (concept, day, value, {SEG: member, CONS: 'us-gaap:OperatingSegmentsMember'})


class TwoDimensionLines(unittest.TestCase):
    """B1: Ford tags its debt by segment with the consolidation item 'operating segments'."""

    def statement(self):
        return balance([('us-gaap:DebtCurrent', LIABCUR, None), ('us-gaap:LongTermDebtAndCapitalLeaseObligations', LIAB, None)],
                       [ford('ext:CompanyExcludingFordCreditMember', 3175e6), ford('ext:FordCreditMember', 46517e6),
                        ford('ext:CompanyExcludingFordCreditMember', 17200e6, 'us-gaap:LongTermDebtAndCapitalLeaseObligations'),
                        ford('ext:FordCreditMember', 71200e6, 'us-gaap:LongTermDebtAndCapitalLeaseObligations')],
                       members=FORD_MEMBERS)

    def test_a_line_tagged_on_two_axes_is_the_sum_of_its_members(self):
        debt = history.face_debt(self.statement(), D, leases=False)
        self.assertEqual((debt['status'], debt['value']), ('read', 138092 * MILLION))
        current = debt['lines'][0]['members']
        self.assertEqual((current['axis'], current['with']), (SEG, {CONS: 'us-gaap:OperatingSegmentsMember'}))

    def test_the_captive_finance_arm_is_named_in_the_debt(self):
        captive = history.captive_finance_debt(history.face_debt(self.statement(), D, leases=False))
        self.assertEqual(captive['value'], (46517 + 71200) * MILLION)
        self.assertEqual(list(captive['members']), ['ext:FordCreditMember'])

    def test_an_of_which_member_is_never_the_line(self):
        # Ford's FY2017 VIE debt (46,437) beside the segment members of the same line.
        statement = balance([('us-gaap:DebtAndCapitalLeaseObligations', LIAB, None)],
                            [('us-gaap:DebtAndCapitalLeaseObligations', D, 46437e6, {VIE: 'us-gaap:VariableInterestEntityPrimaryBeneficiaryMember'}),
                             ('us-gaap:DebtAndCapitalLeaseObligations', D, 16530e6, {SEG: 'ext:CompanyExcludingFordCreditMember'}),
                             ('us-gaap:DebtAndCapitalLeaseObligations', D, 137757e6, {SEG: 'ext:FordCreditMember'})],
                            members=FORD_MEMBERS)
        self.assertEqual(history.face_debt(statement, D)['value'], (16530 + 137757) * MILLION)
        only_vie = balance([('us-gaap:DebtAndCapitalLeaseObligations', LIAB, None)],
                           [('us-gaap:DebtAndCapitalLeaseObligations', D, 46437e6, {VIE: 'us-gaap:VariableInterestEntityPrimaryBeneficiaryMember'})],
                           members=FORD_MEMBERS)
        self.assertEqual(history.face_debt(only_vie, D)['status'], 'gap')

    def test_a_total_presented_again_counts_once(self):
        # Ford's 'Debt' line by segment repeats debt payable within one year plus long-term debt.
        statement = balance([('us-gaap:DebtCurrent', LIAB, None), ('us-gaap:LongTermDebtAndCapitalLeaseObligations', LIAB, None),
                             ('us-gaap:DebtAndCapitalLeaseObligations', 'us-gaap:StatementLineItems', None)],
                            [('us-gaap:DebtCurrent', D, 51621e6, None), ('us-gaap:LongTermDebtAndCapitalLeaseObligations', D, 102666e6, None),
                             ('us-gaap:DebtAndCapitalLeaseObligations', D, 154287e6, None)])
        self.assertEqual(history.face_debt(statement, D)['value'], 154287 * MILLION)

    def test_an_undimensioned_fact_below_its_members_is_not_the_line(self):
        # Ford's 2019 long-term debt: 470 undimensioned (its 'Other' column) beside 13,233 and 87,658 by segment.
        statement = balance([('us-gaap:LongTermDebtNoncurrent', LIAB, None)],
                            [('us-gaap:LongTermDebtNoncurrent', D, 470e6, None),
                             ford('ext:CompanyExcludingFordCreditMember', 13233e6, 'us-gaap:LongTermDebtNoncurrent'),
                             ford('ext:FordCreditMember', 87658e6, 'us-gaap:LongTermDebtNoncurrent')], members=FORD_MEMBERS)
        debt = history.face_debt(statement, D)
        self.assertEqual(debt['status'], 'gap')
        self.assertIn('not the line\'s total', debt['reason'])

    def test_a_sector_balance_sheet_takes_the_consolidated_line(self):
        # Ford's 2011-2014 sector balance sheet: consolidated debt, then the Automotive sector's own lines.
        sectors = {'ext:StatementBusinessSectorsAxis': {'ext:AutomotiveMember', 'ext:FinancialServicesMember',
                                                         'ext:IntersectorEliminationsMember', 'ext:IntersectorMember'}}
        axis = 'ext:StatementBusinessSectorsAxis'
        statement = balance([('us-gaap:DebtAndCapitalLeaseObligations', LIAB, None), ('us-gaap:DebtCurrent', LIAB, None),
                             ('us-gaap:LongTermDebtAndCapitalLeaseObligations', LIAB, None)],
                            [('us-gaap:DebtAndCapitalLeaseObligations', D, 99488e6, None),
                             ('us-gaap:DebtAndCapitalLeaseObligations', D, 13094e6, {axis: 'ext:AutomotiveMember'}),
                             ('us-gaap:DebtAndCapitalLeaseObligations', D, 86595e6, {axis: 'ext:FinancialServicesMember'}),
                             ('us-gaap:DebtAndCapitalLeaseObligations', D, 99689e6, {axis: 'ext:IntersectorMember'}),
                             ('us-gaap:DebtAndCapitalLeaseObligations', D, -201e6, {axis: 'ext:IntersectorEliminationsMember'}),
                             ('us-gaap:DebtCurrent', D, 1033e6, {axis: 'ext:AutomotiveMember'}),
                             ('us-gaap:LongTermDebtAndCapitalLeaseObligations', D, 12061e6, {axis: 'ext:AutomotiveMember'})],
                            members=sectors)
        debt = history.face_debt(statement, D)
        self.assertEqual(debt['value'], 99488 * MILLION)
        self.assertEqual(debt['segment_details_left_out'], ['us-gaap:DebtCurrent', 'us-gaap:LongTermDebtAndCapitalLeaseObligations'])

    def test_another_entitys_line_is_not_the_consolidated_one(self):
        # Comcast's balance sheet role also holds NBCUniversal's note payable to its parent, tagged on the legal entity.
        statement = balance([('us-gaap:LongTermDebtNoncurrent', LIAB, None), ('ext:NotePayableToParent', LIABCUR, None)],
                            [('us-gaap:LongTermDebtNoncurrent', D, 90e9, None),
                             ('ext:NotePayableToParent', D, 2703e6, {'dei:LegalEntityAxis': 'ext:NBCUniversalMediaLLCMember'})],
                            members={'dei:LegalEntityAxis': {'ext:NBCUniversalMediaLLCMember'}})
        debt = history.face_debt(statement, D)
        self.assertEqual((debt['status'], debt['value']), ('read', 90e9))


class AbsentIsNeverZero(unittest.TestCase):
    def test_no_debt_line_with_debt_tagged_elsewhere_is_a_gap(self):
        statement = balance([], [('us-gaap:LongTermDebt', D, 5e9, None)])
        debt = history.face_debt(statement, D)
        self.assertEqual(debt['status'], 'gap')
        self.assertIn('not read as zero', debt['reason'])

    def test_zero_debt_needs_a_filing_that_tags_none(self):
        debt = history.face_debt(balance([], []), D)
        self.assertEqual((debt['status'], debt['value']), ('read', 0))
        self.assertIn('reports no debt', debt['zero_basis'])

    def test_a_cash_line_with_an_extension_name_is_cash(self):
        # B2: GE presents 'Cash and equivalents' as ext:CashAndEquivalentsExcludingAssetsHeldForSale.
        statement = face([('ext:CashAndEquivalentsExcludingAssetsHeldForSale', ASSETS, None), ('us-gaap:Investments', ASSETS, None),
                          ('us-gaap:Assets', ASSETS, 'totalLabel'), ('us-gaap:Liabilities', LIAB, 'totalLabel'),
                          ('us-gaap:StockholdersEquity', EQ, 'totalLabel')],
                         [(concept, D, value, None) for concept, value in (('ext:CashAndEquivalentsExcludingAssetsHeldForSale', 70483e6),
                                                                           ('us-gaap:Investments', 31973e6), ('us-gaap:Assets', 493071e6),
                                                                           ('us-gaap:Liabilities', 390e9), ('us-gaap:StockholdersEquity', 98e9))])
        cash = history.face_cash(statement, D)
        self.assertEqual(cash['value'], 70483 * MILLION)
        self.assertFalse(cash['classified'])

    def test_a_balance_sheet_with_no_cash_line_is_a_gap_not_zero(self):
        statement = face([('us-gaap:ReceivablesNetCurrent', CURRENT, None), ('us-gaap:AssetsCurrent', CURRENT, 'totalLabel'),
                          ('us-gaap:Assets', ASSETS, 'totalLabel'), ('us-gaap:Liabilities', LIAB, 'totalLabel')],
                         [(concept, D, 1e9, None) for concept in ('us-gaap:ReceivablesNetCurrent', 'us-gaap:AssetsCurrent',
                                                                  'us-gaap:Assets', 'us-gaap:Liabilities')])
        cash = history.face_cash(statement, D)
        self.assertEqual(cash['status'], 'gap')

    def test_a_cash_line_named_otherwise_is_found_by_its_value(self):
        statement = face([('ext:LiquidFunds', CURRENT, None), ('us-gaap:AssetsCurrent', CURRENT, 'totalLabel'),
                          ('us-gaap:Assets', ASSETS, 'totalLabel'), ('us-gaap:Liabilities', LIAB, 'totalLabel')],
                         [('ext:LiquidFunds', D, 7e9, None), ('us-gaap:CashAndCashEquivalentsAtCarryingValue', D, 7e9, None),
                          ('us-gaap:AssetsCurrent', D, 20e9, None), ('us-gaap:Assets', D, 50e9, None), ('us-gaap:Liabilities', D, 30e9, None)])
        cash = history.face_cash(statement, D)
        self.assertEqual(cash['value'], 7e9)
        self.assertIn('equals the cash', cash['cash_line_basis'])

    def test_an_instance_with_no_statement_values_presents_nothing(self):
        # IBM's 10-K primary document carries only the cover; its statements are in the annual report exhibit.
        statement = face([('us-gaap:ShortTermBorrowings', LIABCUR, None), ('us-gaap:Assets', ASSETS, 'totalLabel')], [])
        self.assertEqual(history.face_debt(statement, D)['status'], 'gap')
        self.assertEqual(history.face_cash(statement, D)['status'], 'gap')


class CountedOnce(unittest.TestCase):
    def test_current_maturities_presented_as_convertible_debt_are_not_added_again(self):
        # B3: Salesforce presents 'Debt, current' as ConvertibleDebtCurrent; LongTermDebtCurrent tags the same 4,000.
        statement = balance([('us-gaap:ConvertibleDebtCurrent', LIABCUR, None), ('us-gaap:LongTermDebtNoncurrent', LIAB, None)],
                            [('us-gaap:ConvertibleDebtCurrent', D, 4000e6, None), ('us-gaap:LongTermDebtNoncurrent', D, 10439e6, None),
                             ('us-gaap:LongTermDebtCurrent', D, 4000e6, None)])
        self.assertEqual(history.face_debt(statement, D)['value'], 14439 * MILLION)

    def test_a_note_amount_equal_to_a_presented_line_is_that_line(self):
        statement = balance([('ext:CurrentDebtObligations', LIABCUR, None), ('us-gaap:LongTermDebtNoncurrent', LIAB, None)],
                            [('ext:CurrentDebtObligations', D, 999e6, None), ('us-gaap:LongTermDebtNoncurrent', D, 8427e6, None),
                             ('us-gaap:LongTermDebtCurrent', D, 999e6, None)])
        debt = history.face_debt(statement, D)
        self.assertEqual(debt['value'], 9426 * MILLION)

    def test_current_maturities_inside_a_short_term_debt_line_are_not_added(self):
        # IBM's 'Short-term debt' (5,089) holds its current maturities (5,059, tagged in the notes) and commercial paper.
        statement = balance([('us-gaap:ShortTermBorrowings', LIABCUR, None), ('us-gaap:LongTermDebtNoncurrent', LIAB, None)],
                            [('us-gaap:ShortTermBorrowings', D, 5089e6, None), ('us-gaap:LongTermDebtNoncurrent', D, 49884e6, None),
                             ('us-gaap:LongTermDebtAndCapitalLeaseObligationsCurrent', D, 5059e6, None)])
        debt = history.face_debt(statement, D)
        self.assertEqual(debt['value'], (5089 + 49884) * MILLION)
        self.assertIn('within the presented short-term debt line', debt['not_added'][0])

    def test_note_amounts_inside_the_presented_total_are_not_added(self):
        # McDonald's classes current maturities and commercial paper in long-term debt: the notes' LongTermDebt total
        # (39,973, beside a rounded '$40.0 billion' duplicate) equals the presented line.
        statement = balance([('us-gaap:AccruedLiabilitiesCurrent', LIABCUR, None), ('us-gaap:LongTermDebtNoncurrent', LIAB, None)],
                            [('us-gaap:LongTermDebtNoncurrent', D, 39973e6, None), ('us-gaap:LongTermDebt', D, 40000e6, None),
                             ('us-gaap:LongTermDebtCurrent', D, 725e6, None), ('us-gaap:CommercialPaper', D, 798e6, None)])
        statement['_index'] = history.FaceIndex(
            [dict(fact, decimals=-8) if fact['value'] == Decimal(str(40000e6)) else fact for fact in [
                {'concept': concept, 'dims': {}, 'start': None, 'end': day, 'instant': True, 'value': Decimal(str(value)),
                 'decimals': -6, 'unit': 'USD'} for concept, day, value in (
                    ('us-gaap:LongTermDebt', D, 40000e6), ('us-gaap:LongTermDebt', D, 39973e6),
                    ('us-gaap:LongTermDebtNoncurrent', D, 39973e6), ('us-gaap:LongTermDebtCurrent', D, 725e6),
                    ('us-gaap:CommercialPaper', D, 798e6), ('us-gaap:Assets', D, 59e9), ('us-gaap:Liabilities', D, 61e9),
                    ('us-gaap:CashAndCashEquivalentsAtCarryingValue', D, 774e6), ('us-gaap:StockholdersEquity', D, -2e9))]])
        self.assertEqual(history.face_debt(statement, D)['value'], 39973 * MILLION)

    def test_liabilities_other_than_long_term_debt_are_not_debt(self):
        # Duke and FedEx present 'Total other long-term liabilities' as us-gaap:LiabilitiesOtherThanLongtermDebtNoncurrent.
        statement = balance([('us-gaap:LongTermDebtNoncurrent', LIAB, None), ('us-gaap:LiabilitiesOtherThanLongtermDebtNoncurrent', LIAB, 'totalLabel')],
                            [('us-gaap:LongTermDebtNoncurrent', D, 80108e6, None),
                             ('us-gaap:LiabilitiesOtherThanLongtermDebtNoncurrent', D, 41562e6, None)])
        self.assertEqual(history.face_debt(statement, D)['value'], 80108 * MILLION)

    def test_a_term_loan_from_a_bank_is_debt(self):
        # M5: Salesforce fiscal 2014 presents its term loan as us-gaap:LongTermLoansFromBank.
        statement = balance([('us-gaap:ConvertibleNotesPayableCurrent', LIABCUR, None), ('us-gaap:LoansPayableToBankCurrent', LIABCUR, None),
                             ('us-gaap:ConvertibleLongTermNotesPayable', LIAB, None), ('us-gaap:LongTermLoansFromBank', LIAB, None)],
                            [('us-gaap:ConvertibleNotesPayableCurrent', D, 542.2e6, None), ('us-gaap:LoansPayableToBankCurrent', D, 30e6, None),
                             ('us-gaap:ConvertibleLongTermNotesPayable', D, 1046.9e6, None), ('us-gaap:LongTermLoansFromBank', D, 255e6, None)])
        self.assertAlmostEqual(history.face_debt(statement, D)['value'], 1874.1e6)


class PanelSweep(unittest.TestCase):
    """Shapes the panel's sweep of every face figure that replaced a company-facts reading found after review 3."""

    def test_a_total_presented_after_its_parts_counts_alone(self):
        # Kroger's fiscal 2012 balance sheet: long-term debt (6,141) and a fair-value hedge adjustment (4), then the
        # total 'long-term debt including obligations under capital leases' (6,145). Debt: 2,734 current + 6,145.
        group = 'us-gaap:LongTermDebtAndCapitalLeaseObligationsAbstract'
        statement = balance([('us-gaap:LongTermDebtAndCapitalLeaseObligationsCurrent', LIABCUR, 'terseLabel'),
                             ('us-gaap:LongTermDebtAndCapitalLeaseObligations', group, 'terseLabel'),
                             ('ext:AdjustmentRelatedToFairValueInterestRateHedges', group, 'terseLabel'),
                             ('ext:LongTermDebtIncludingObligationsUnderCapitalLeasesAndFinancingObligations', group, 'totalLabel')],
                            [('us-gaap:LongTermDebtAndCapitalLeaseObligationsCurrent', D, 2734e6, None),
                             ('us-gaap:LongTermDebtAndCapitalLeaseObligations', D, 6141e6, None),
                             ('ext:AdjustmentRelatedToFairValueInterestRateHedges', D, 4e6, None),
                             ('ext:LongTermDebtIncludingObligationsUnderCapitalLeasesAndFinancingObligations', D, 6145e6, None)])
        debt = history.face_debt(statement, D)
        self.assertEqual(debt['value'], (2734 + 6145) * MILLION)
        # Fiscal 2014: the adjustment has no value; the line above the total equals it (9,723) and counts once.
        statement = balance([('us-gaap:LongTermDebtAndCapitalLeaseObligationsCurrent', LIABCUR, 'terseLabel'),
                             ('us-gaap:LongTermDebtAndCapitalLeaseObligations', group, 'terseLabel'),
                             ('ext:AdjustmentRelatedToFairValueInterestRateHedges', group, 'terseLabel'),
                             ('ext:LongTermDebtIncludingObligationsUnderCapitalLeasesAndFinancingObligations', group, 'totalLabel')],
                            [('us-gaap:LongTermDebtAndCapitalLeaseObligationsCurrent', D, 1874e6, None),
                             ('us-gaap:LongTermDebtAndCapitalLeaseObligations', D, 9723e6, None),
                             ('ext:LongTermDebtIncludingObligationsUnderCapitalLeasesAndFinancingObligations', D, 9723e6, None)])
        self.assertEqual(history.face_debt(statement, D)['value'], (1874 + 9723) * MILLION)
        self.assertEqual(sorted(debt['lines_covered_by_a_total']), ['ext:AdjustmentRelatedToFairValueInterestRateHedges',
                                                                    'us-gaap:LongTermDebtAndCapitalLeaseObligations'])

    def test_cash_and_securities_presented_with_their_total_count_once(self):
        # Cummins 2023: cash (2,179), marketable securities (562), then 'cash, cash equivalents and marketable
        # securities' (2,741).
        lines = [('us-gaap:CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents', CURRENT, 'terseLabel'),
                 ('us-gaap:MarketableSecuritiesCurrent', CURRENT, 'terseLabel'),
                 ('us-gaap:CashCashEquivalentsAndShortTermInvestments', CURRENT, 'terseLabel'),
                 ('us-gaap:AssetsCurrent', CURRENT, 'totalLabel'), ('us-gaap:Assets', ASSETS, 'totalLabel'),
                 ('us-gaap:Liabilities', LIAB, 'totalLabel'), ('us-gaap:StockholdersEquity', EQ, 'totalLabel')]
        facts = [(concept, D, value, None) for concept, value in (
            ('us-gaap:CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents', 2179e6),
            ('us-gaap:MarketableSecuritiesCurrent', 562e6), ('us-gaap:CashCashEquivalentsAndShortTermInvestments', 2741e6),
            ('us-gaap:AssetsCurrent', 15e9), ('us-gaap:Assets', 32e9), ('us-gaap:Liabilities', 22e9),
            ('us-gaap:StockholdersEquity', 10e9))]
        self.assertEqual(history.face_cash(face(lines, facts), D)['value'], 2741 * MILLION)

    def test_securities_below_a_cash_total_are_not_inside_it(self):
        # Coca-Cola 2012: cash (8,442) and short-term investments (5,017), their total (13,459), then marketable
        # securities (3,092) that the total does not include: 16,551.
        lines = [('us-gaap:CashAndCashEquivalentsAtCarryingValue', CURRENT, 'terseLabel'), ('us-gaap:OtherShortTermInvestments', CURRENT, 'terseLabel'),
                 ('us-gaap:CashCashEquivalentsAndShortTermInvestments', CURRENT, 'totalLabel'),
                 ('us-gaap:MarketableSecuritiesCurrent', CURRENT, 'terseLabel'), ('us-gaap:AssetsCurrent', CURRENT, 'totalLabel'),
                 ('us-gaap:Assets', ASSETS, 'totalLabel'), ('us-gaap:Liabilities', LIAB, 'totalLabel'), ('us-gaap:StockholdersEquity', EQ, 'totalLabel')]
        facts = [(concept, D, value, None) for concept, value in (
            ('us-gaap:CashAndCashEquivalentsAtCarryingValue', 8442e6), ('us-gaap:OtherShortTermInvestments', 5017e6),
            ('us-gaap:CashCashEquivalentsAndShortTermInvestments', 13459e6), ('us-gaap:MarketableSecuritiesCurrent', 3092e6),
            ('us-gaap:AssetsCurrent', 30328e6), ('us-gaap:Assets', 86174e6), ('us-gaap:Liabilities', 53e9), ('us-gaap:StockholdersEquity', 33e9))]
        cash = history.face_cash(face(lines, facts), D)
        self.assertEqual(cash['value'], (13459 + 3092) * MILLION)
        self.assertNotIn('us-gaap:MarketableSecuritiesCurrent', cash['lines_covered_by_a_total'])

    def test_commercial_paper_inside_a_presented_loans_line_is_not_added(self):
        # Coca-Cola 2012: 'Loans and notes payable' (ext:LoansAndNotesPayable, 16,297) holds commercial paper of 16,204
        # that the notes tag.
        statement = balance([('ext:LoansAndNotesPayable', LIABCUR, None, ['us-gaap:StatementOfFinancialPositionAbstract', LIABCUR]),
                             ('us-gaap:LongTermDebtCurrent', LIABCUR, None), ('us-gaap:LongTermDebtNoncurrent', LIAB, None)],
                            [('ext:LoansAndNotesPayable', D, 16297e6, None), ('us-gaap:LongTermDebtCurrent', D, 1577e6, None),
                             ('us-gaap:LongTermDebtNoncurrent', D, 14736e6, None), ('us-gaap:CommercialPaper', D, 16204e6, None)])
        debt = history.face_debt(statement, D)
        self.assertEqual(debt['value'], (16297 + 1577 + 14736) * MILLION)
        self.assertNotIn('us-gaap:CommercialPaper', [line['concept'] for line in debt['lines']])
        # A current debt line under any other name holds it the same way, where it is at least as large.
        statement = balance([('ext:BankDebtAndOtherNotes', LIABCUR, None), ('us-gaap:LongTermDebtNoncurrent', LIAB, None)],
                            [('ext:BankDebtAndOtherNotes', D, 16297e6, None), ('us-gaap:LongTermDebtNoncurrent', D, 14736e6, None),
                             ('us-gaap:CommercialPaper', D, 16204e6, None)])
        debt = history.face_debt(statement, D)
        self.assertEqual(debt['value'], (16297 + 14736) * MILLION)
        self.assertIn('within a presented current debt line', debt['not_added'][0])

    def test_a_qualifier_naming_what_a_line_leaves_out_keeps_it_debt(self):
        # Deere's fiscal 2015 long-term borrowings: ext:LongTermDebtNoncurrentExcludingDebtIssuanceCosts (23,833).
        statement = balance([('us-gaap:SecuredDebt', LIAB, None), ('ext:LongTermDebtNoncurrentExcludingDebtIssuanceCosts', LIAB, None)],
                            [('us-gaap:SecuredDebt', D, 4590e6, None), ('ext:LongTermDebtNoncurrentExcludingDebtIssuanceCosts', D, 23832.8e6, None)])
        self.assertAlmostEqual(float(history.face_debt(statement, D)['value']), 28422.8e6, places=0)
        self.assertIsNone(history.FACE_DEBT_EXCLUDE.search(history._identity('LongTermDebtNoncurrentExcludingDebtIssuanceCosts')))
        self.assertIsNotNone(history.FACE_DEBT_EXCLUDE.search(history._identity('UnamortizedDebtIssuanceCosts')))

    def test_short_term_investments_with_an_odd_capital_are_read(self):
        # ConocoPhillips 2020: ext:ShorTtermInvestmentsExcludingCenovus (3,609) beside cash of 2,991.
        lines = [('us-gaap:CashAndCashEquivalentsAtCarryingValue', CURRENT, None), ('ext:ShorTtermInvestmentsExcludingCenovus', CURRENT, None),
                 ('us-gaap:AssetsCurrent', CURRENT, 'totalLabel'), ('us-gaap:Assets', ASSETS, 'totalLabel'),
                 ('us-gaap:Liabilities', LIAB, 'totalLabel'), ('us-gaap:StockholdersEquity', EQ, 'totalLabel')]
        facts = [(concept, D, value, None) for concept, value in (
            ('us-gaap:CashAndCashEquivalentsAtCarryingValue', 2991e6), ('ext:ShorTtermInvestmentsExcludingCenovus', 3609e6),
            ('us-gaap:AssetsCurrent', 12e9), ('us-gaap:Assets', 62e9), ('us-gaap:Liabilities', 32e9), ('us-gaap:StockholdersEquity', 30e9))]
        self.assertEqual(history.face_cash(face(lines, facts), D)['value'], 6600 * MILLION)

    def test_securities_in_a_nested_group_above_the_current_total_are_current(self):
        # Visa fiscal 2014: trading (69) and available-for-sale (1,910) investment securities under an
        # 'Investment securities' abstract inside current assets, above the current-assets total.
        root = 'us-gaap:StatementOfFinancialPositionAbstract'
        nested = [root, ASSETS, 'us-gaap:InvestmentsAbstract']
        lines = [('us-gaap:CashAndCashEquivalentsAtCarryingValue', ASSETS, None, [root, ASSETS]),
                 ('us-gaap:TradingSecurities', 'us-gaap:InvestmentsAbstract', None, nested),
                 ('us-gaap:AvailableForSaleSecuritiesCurrent', 'us-gaap:InvestmentsAbstract', None, nested),
                 ('us-gaap:AssetsCurrent', ASSETS, 'totalLabel', [root, ASSETS]),
                 ('us-gaap:AvailableForSaleSecuritiesNoncurrent', ASSETS, None, [root, ASSETS]),
                 ('us-gaap:Assets', ASSETS, 'totalLabel', [root, ASSETS]), ('us-gaap:Liabilities', LIAB, 'totalLabel'),
                 ('us-gaap:StockholdersEquity', EQ, 'totalLabel')]
        facts = [(concept, D, value, None) for concept, value in (
            ('us-gaap:CashAndCashEquivalentsAtCarryingValue', 1971e6), ('us-gaap:TradingSecurities', 69e6),
            ('us-gaap:AvailableForSaleSecuritiesCurrent', 1910e6), ('us-gaap:AssetsCurrent', 9562e6),
            ('us-gaap:AvailableForSaleSecuritiesNoncurrent', 3015e6), ('us-gaap:Assets', 38569e6),
            ('us-gaap:Liabilities', 11e9), ('us-gaap:StockholdersEquity', 27e9))]
        self.assertEqual(history.face_cash(face(lines, facts), D)['value'], (1971 + 69 + 1910) * MILLION)

    def test_an_equity_statement_total_its_columns_contradict_is_not_read(self):
        # Allstate's FY2023 10-K tags its 2020 closing total equity as -298 (the accounting-change adjustment) while
        # its columns on the date add to about 30,208.
        total = 'us-gaap:StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest'
        axis = 'us-gaap:StatementEquityComponentsAxis'
        columns = (('us-gaap:PreferredStockIncludingAdditionalPaidInCapitalMember', 1970e6), ('us-gaap:AdditionalPaidInCapitalMember', 3498e6),
                   ('us-gaap:RetainedEarningsMember', 52767e6), ('us-gaap:TreasuryStockCommonMember', -31331e6),
                   ('us-gaap:AccumulatedOtherComprehensiveIncomeMember', 3304e6), ('us-gaap:NoncontrollingInterestMember', 0))
        statement = face([(total, EQ, 'totalLabel')], [(total, P, -298e6, None)] + [(total, P, value, {axis: member}) for member, value in columns],
                         kind='equity')
        self.assertIsNone(history.equity_statement_parent(statement, P))
        # The same columns under their true total are read.
        statement = face([(total, EQ, 'totalLabel')], [(total, P, 30208e6, None)] + [(total, P, value, {axis: member}) for member, value in columns],
                         kind='equity')
        self.assertEqual(history.equity_statement_parent(statement, P)['value'], 30208e6)

    def test_a_preference_far_above_the_carrying_amount_needs_dividends(self):
        # Bristol-Myers tags a $50m preference for 2,953 shares of $2 convertible preferred carried at zero, with no
        # preferred dividends tagged: the carrying amount stands.
        claims = PreferredClaims()
        statement = claims.preferred_face(0, extra_facts=[('us-gaap:PreferredStockLiquidationPreferenceValue', D, 50e6, None),
                                                          ('us-gaap:PreferredStockSharesOutstanding', D, 2953, None)])
        gaap = {**_rows('Revenues', [(K26[0], K26[1], *Y25, 48e9)])}
        line = record(gaap, faces={K26[0]: statement})['lines']['preferred_stock']
        self.assertEqual(line['values']['2025'], 0)
        self.assertIn('not confirmed', line['sources']['2025']['preference_refused'])
        # With the year's dividends the same preference is the claim (Boeing, GE).
        line = record(claims.gaap(2e6), faces={K26[0]: statement})['lines']['preferred_stock']
        self.assertEqual(line['values']['2025'], 50e6)
        # Peers applies the same rule on its balance sheet.
        lines = {'preferred_stock': {'value': 0, 'basis': 'package_bridge', 'source': {}}}
        peers._face_guard(lines, statement, D, {}, '2026-11-27', 1, {'notes': []})
        self.assertEqual(lines['preferred_stock']['face_check']['status'], 'tied')
        self.assertIn('not confirmed', lines['preferred_stock']['preference_refused'])
        lines = {'preferred_stock': {'value': 0, 'basis': 'package_bridge', 'source': {}}}
        peers._face_guard(lines, statement, D, {}, '2026-11-27', 1, {'notes': []}, preferred_dividends=2e6)
        self.assertEqual(lines['preferred_stock']['value'], 50e6)


def _rows(concept, values, unit='USD'):
    """{concept: {'units': {unit: rows}}} from [(accession, filed, start, end, value, form?)]."""
    rows = []
    for accession, filed, start, end, value, *form in values:
        rows.append(dict({'accn': accession, 'filed': filed, 'form': form[0] if form else '10-K', 'fp': 'FY', 'fy': int(end[:4]),
                          'end': end, 'val': value}, **({'start': start} if start else {})))
    return {concept: {'units': {unit: rows}}}


K25, K26 = ('0000000002-25-000001', '2025-02-20'), ('0000000002-26-000001', '2026-02-20')
Y25, Y24 = ('2025-01-01', '2025-12-31'), ('2024-01-01', '2024-12-31')


def record(gaap, faces=None, **kwargs):
    payload = {'cik': 2, 'facts': {'us-gaap': gaap}}
    calendar, _ = history.fiscal_calendar(gaap)
    return history.annual_record(payload, cik=2, calendar=calendar, faces=faces, **kwargs)


class Restatements(unittest.TestCase):
    def test_a_later_equity_statement_wins_over_the_balance_sheet_that_first_presented_the_date(self):
        # M1: Ford's 2011 equity, 15,028 on the 2012 10-K's balance sheet, restated to 14,778 in the 2014 10-K's
        # equity statement (the parent's column).
        gaap = {**_rows('Revenues', [(K25[0], K25[1], *Y24, 100e9), (K26[0], K26[1], *Y25, 110e9)]),
                **_rows('StockholdersEquity', [(K25[0], K25[1], None, P, 15028e6)])}
        old = balance([], [], accession=K25[0], filed=K25[1], report_date=P)
        old['_index'].plain[('us-gaap:StockholdersEquity', (None, P))] = (Decimal(15028e6), 'USD', -6)
        later = face([('us-gaap:StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest', EQ, None)],
                     [('us-gaap:StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest', P, 14778e6,
                       {'us-gaap:StatementEquityComponentsAxis': 'us-gaap:ParentMember'})],
                     kind='equity', accession='0000000002-27-000001', filed='2027-02-20')
        equity = record(gaap, faces={K25[0]: old, '0000000002-27-000001': later})['lines']['equity']
        self.assertEqual(equity['values']['2024'], 14778e6)
        self.assertEqual(equity['sources']['2024']['statement'], 'Equity')
        self.assertEqual(equity['sources']['2024']['restates_earlier_face']['value'], 15028e6)

    def test_the_guard_keeps_a_later_reading_no_statement_read_presents(self):
        gaap = {**_rows('Revenues', [(K25[0], K25[1], *Y24, 100e9)]),
                **_rows('StockholdersEquity', [(K25[0], K25[1], None, P, 40e9), ('0000000002-27-000001', '2027-02-20', None, P, 38e9)])}
        old = balance([], [], accession=K25[0], filed=K25[1], report_date=P)
        old['_index'].plain[('us-gaap:StockholdersEquity', (None, P))] = (Decimal(40e9), 'USD', -6)
        equity = record(gaap, faces={K25[0]: old})['lines']['equity']
        self.assertEqual(equity['values']['2024'], 38e9)
        self.assertEqual(equity['sources']['2024']['face_check']['status'], 'restated_later')
        self.assertEqual(equity['sources']['2024']['face_check']['earlier_face_reading'], 40e9)

    def test_a_separation_recast_is_a_restatement_where_costs_move_with_revenue(self):
        # GE's 2022 revenue from $76.6bn to $29.1bn after two spin-offs, costs with it.
        gaap = {**_rows('Revenues', [(K25[0], K25[1], *Y24, 76555e6), (K26[0], K26[1], *Y24, 29139e6)]),
                **_rows('CostsAndExpenses', [(K25[0], K25[1], *Y24, 74e9), (K26[0], K26[1], *Y24, 26e9)])}
        line = record(gaap)['lines']['revenue']
        self.assertEqual(line['values']['2024'], 29139e6)


class IssuerKinds(unittest.TestCase):
    def gaap(self, **instants):
        rows = {}
        for concept, value in instants.items():
            rows.update(_rows(concept, [(K26[0], K26[1], None, D, value)]))
        return rows

    def test_a_reserve_book_inside_an_operating_company_is_flagged_not_classed(self):
        # M2: GE's run-off insurance reserves are 32% of liabilities, premiums under a tenth of revenue.
        gaap = {**self.gaap(Liabilities=111e9, LiabilityForFuturePolicyBenefits=36e9, StockholdersEquity=19e9),
                **_rows('Revenues', [(K26[0], K26[1], *Y25, 45e9)]), **_rows('PremiumsEarnedNet', [(K26[0], K26[1], *Y25, 3e9)])}
        kind = history.issuer_kind(gaap, '3600')
        self.assertEqual((kind['kind'], kind['financial'], kind['category']), ('operating', False, 'operating'))
        self.assertIn('insurance book inside an operating company', kind['flags'][0])

    def test_structure_and_revenue_together_make_an_insurer_outside_the_insurance_codes(self):
        gaap = {**self.gaap(Liabilities=100e9, LiabilityForFuturePolicyBenefits=60e9, StockholdersEquity=20e9),
                **_rows('Revenues', [(K26[0], K26[1], *Y25, 30e9)]), **_rows('PremiumsEarnedNet', [(K26[0], K26[1], *Y25, 25e9)])}
        self.assertEqual(history.issuer_kind(gaap, '6411')['kind'], 'insurer')

    def test_utilities_and_reits_by_code(self):
        self.assertEqual(history.issuer_kind({}, '4911')['category'], 'utility')
        self.assertEqual(history.issuer_kind({}, '6798')['category'], 'reit')
        self.assertFalse(history.issuer_kind({}, '6798')['financial'])

    def test_a_captive_finance_arm_on_the_balance_sheet(self):
        statement = balance([('us-gaap:DebtCurrent', LIABCUR, None)],
                            [ford('ext:CompanyExcludingFordCreditMember', 3e9), ford('ext:FordCreditMember', 46e9)], members=FORD_MEMBERS)
        kind = history.issuer_kind({}, '3711', face=statement)
        self.assertEqual(kind['category'], 'captive_finance')
        self.assertEqual(kind['captive_finance']['members'], ['ext:FordCreditMember'])

    def test_financing_receivables_of_a_fifth_of_assets_make_a_captive(self):
        # Deere presents its financing receivables by pledged status: pledged and not pledged add up to the line.
        axis = 'us-gaap:PledgedStatusAxis'
        statement = balance([], [], extra_lines=[('ext:NotesReceivableAndNetInvestmentInLeaseNet', ASSETS, None)],
                            extra_facts=[('ext:NotesReceivableAndNetInvestmentInLeaseNet', D, 44575e6, {axis: 'us-gaap:AssetNotPledgedAsCollateralMember'}),
                                         ('ext:NotesReceivableAndNetInvestmentInLeaseNet', D, 6831e6, {axis: 'us-gaap:AssetPledgedAsCollateralWithRightMember'})],
                            members={axis: {'us-gaap:AssetNotPledgedAsCollateralMember', 'us-gaap:AssetPledgedAsCollateralWithRightMember'}})
        statement['statements']['balance']['lines'][-1]['ancestors'] = ['us-gaap:StatementOfFinancialPositionAbstract', ASSETS]
        statement['statements']['balance']['lines'][-1]['position'] = 0.5
        kind = history.issuer_kind({}, '3523', face=statement)
        self.assertEqual(kind['category'], 'captive_finance')
        self.assertGreater(kind['captive_finance']['receivables_share'], .5)

    def test_the_kind_is_applied_year_by_year(self):
        gaap = {**_rows('Liabilities', [(K26[0], K26[1], None, D, 100e9), (K25[0], K25[1], None, P, 100e9)]),
                **_rows('Deposits', [(K26[0], K26[1], None, D, 60e9), (K25[0], K25[1], None, P, 2e9)]),
                **_rows('Revenues', [(K26[0], K26[1], *Y25, 20e9), (K25[0], K25[1], *Y24, 20e9)]),
                **_rows('InterestAndDividendIncomeOperating', [(K26[0], K26[1], *Y25, 15e9), (K25[0], K25[1], *Y24, 1e9)]),
                **_rows('OperatingIncomeLoss', [(K26[0], K26[1], *Y25, 5e9), (K25[0], K25[1], *Y24, 5e9)])}
        annual = record(gaap, issuer=history.issuer_kind(gaap, '7389'))
        self.assertTrue(annual['issuer_kind_by_year']['2025']['financial'])
        self.assertFalse(annual['issuer_kind_by_year']['2024']['financial'])
        self.assertIn('2024', annual['lines']['operating_income']['values'])
        self.assertNotIn('2025', annual['lines']['operating_income']['values'])


class Utilities(unittest.TestCase):
    def test_utility_operating_revenues_are_revenue(self):
        # M3: NextEra presents 'Operating revenues' as RegulatedAndUnregulatedOperatingRevenue.
        gaap = _rows('RegulatedAndUnregulatedOperatingRevenue', [(K26[0], K26[1], *Y25, 27412e6)])
        income = face([('us-gaap:RegulatedAndUnregulatedOperatingRevenue', 'us-gaap:IncomeStatementAbstract', 'totalLabel')], [],
                      kind='income', accession=K26[0])
        line = record(gaap, faces={K26[0]: income})['lines']['revenue']
        self.assertEqual(line['values']['2025'], 27412e6)
        self.assertEqual(line['sources']['2025']['face_check']['status'], 'on_face')

    def test_a_revenue_line_the_list_does_not_name_is_read_from_the_statement(self):
        gaap = _rows('OperatingIncomeLoss', [(K26[0], K26[1], *Y25, 5e9)])
        income = face([('ext:TotalOperatingRevenues', 'us-gaap:IncomeStatementAbstract', 'totalLabel'),
                       ('us-gaap:OperatingIncomeLoss', 'us-gaap:IncomeStatementAbstract', None)],
                      [('ext:TotalOperatingRevenues', Y25[1], 30e9, None, Y25[0])], kind='income', accession=K26[0])
        line = record(gaap, faces={K26[0]: income})['lines']['revenue']
        self.assertEqual(line['values']['2025'], 30e9)
        self.assertEqual(line['sources']['2025']['face_check']['status'], 'face_only')

    def test_long_term_debt_in_a_capitalization_section_is_debt(self):
        # NextEra's 2018 balance sheet (FY2019 10-K 0000753308-20-000021): long-term debt in the capitalization section
        # beside equity, then its total capitalization (64,663, long-term debt plus equity), which is not debt. The
        # current lines are three: short-term borrowings of 5,465 equal commercial paper plus current maturities
        # (2,749 + 2,716) by chance, and the notes' current debt of 10,930 is all three. Debt: 37,712.
        cap = ['us-gaap:StatementOfFinancialPositionAbstract', 'ext:TotalCapitalizationAbstract']
        statement = face([('us-gaap:Assets', ASSETS, 'totalLabel'), ('us-gaap:StockholdersEquity', 'ext:TotalCapitalizationAbstract', 'totalLabel', cap),
                          ('us-gaap:LongTermDebtNoncurrent', 'ext:TotalCapitalizationAbstract', 'terseLabel', cap),
                          ('us-gaap:CapitalizationLongtermDebtAndEquity', 'ext:TotalCapitalizationAbstract', 'totalLabel', cap),
                          ('us-gaap:CommercialPaper', LIABCUR, 'terseLabel'), ('us-gaap:ShortTermBorrowings', LIABCUR, 'terseLabel'),
                          ('us-gaap:LongTermDebtCurrent', LIABCUR, 'verboseLabel'), ('us-gaap:LiabilitiesCurrent', LIABCUR, 'totalLabel'),
                          ('us-gaap:LiabilitiesAndStockholdersEquity', 'us-gaap:StatementLineItems', 'totalLabel')],
                         [(concept, D, value, None) for concept, value in (
                             ('us-gaap:Assets', 103702e6), ('us-gaap:StockholdersEquity', 34144e6), ('us-gaap:LongTermDebtNoncurrent', 26782e6),
                             ('us-gaap:CapitalizationLongtermDebtAndEquity', 64663e6), ('us-gaap:CommercialPaper', 2749e6),
                             ('us-gaap:ShortTermBorrowings', 5465e6), ('us-gaap:LongTermDebtCurrent', 2716e6),
                             ('us-gaap:LiabilitiesCurrent', 17563e6), ('us-gaap:DebtCurrent', 10930e6),
                             ('us-gaap:LiabilitiesAndStockholdersEquity', 103702e6))])
        debt = history.face_debt(statement, D)
        self.assertEqual(debt['value'], 37712 * MILLION)
        self.assertNotIn('us-gaap:CapitalizationLongtermDebtAndEquity', [line['concept'] for line in debt['lines']])
        self.assertFalse(debt.get('lines_covered_by_a_total'))

    def test_a_line_equal_to_the_others_is_their_total_only_when_laid_out_as_one(self):
        # Gross long-term debt, less its current portion, then the net line: the net line is the total and counts alone.
        statement = balance([('us-gaap:LongTermDebt', LIAB, 'terseLabel'), ('us-gaap:LongTermDebtCurrent', LIAB, 'negatedLabel'),
                             ('us-gaap:LongTermDebtNoncurrent', LIAB, 'totalLabel')],
                            [('us-gaap:LongTermDebt', D, 12e9, None), ('us-gaap:LongTermDebtCurrent', D, 2e9, None),
                             ('us-gaap:LongTermDebtNoncurrent', D, 10e9, None)])
        self.assertEqual(history.face_debt(statement, D)['value'], 10 * 1000 * MILLION)
        # The same amounts with the equal line in the middle and no total label are three lines.
        statement = balance([('us-gaap:CommercialPaper', LIABCUR, 'terseLabel'), ('us-gaap:ShortTermBorrowings', LIABCUR, 'terseLabel'),
                             ('us-gaap:LongTermDebtCurrent', LIABCUR, 'terseLabel')],
                            [('us-gaap:CommercialPaper', D, 2749e6, None), ('us-gaap:ShortTermBorrowings', D, 5465e6, None),
                             ('us-gaap:LongTermDebtCurrent', D, 2716e6, None)])
        self.assertEqual(history.face_debt(statement, D)['value'], 10930 * MILLION)

    def test_a_convertible_notes_equity_component_is_not_debt(self):
        # Tesla 2014-2015 presents the equity component of its currently convertible notes in temporary equity
        # (us-gaap:DebtInstrumentConvertibleCarryingAmountOfTheEquityComponent, 58.2m in 2014).
        statement = balance([('us-gaap:LongTermDebtAndCapitalLeaseObligationsCurrent', LIABCUR, None),
                             ('us-gaap:LongTermDebtAndCapitalLeaseObligations', LIAB, None)],
                            [('us-gaap:LongTermDebtAndCapitalLeaseObligationsCurrent', D, 611.099e6, None),
                             ('us-gaap:LongTermDebtAndCapitalLeaseObligations', D, 1818.785e6, None),
                             ('us-gaap:DebtInstrumentConvertibleCarryingAmountOfTheEquityComponent', D, 58.196e6, None)],
                            extra_lines=[('us-gaap:DebtInstrumentConvertibleCarryingAmountOfTheEquityComponent',
                                          'us-gaap:TemporaryEquityAbstract', None)])
        self.assertAlmostEqual(float(history.face_debt(statement, D)['value']), 2429.884e6, places=0)


class PreferredClaims(unittest.TestCase):
    def preferred_face(self, carrying, accession=K26[0], filed=K26[1], extra_facts=(), report_date=D, day=D):
        return balance([], [], extra_lines=[('us-gaap:PreferredStockValue', EQ, None)],
                       extra_facts=[('us-gaap:PreferredStockValue', day, carrying, None)] + list(extra_facts),
                       accession=accession, filed=filed, report_date=report_date)

    def gaap(self, dividends):
        return {**_rows('Revenues', [(K26[0], K26[1], *Y25, 80e9)]),
                **_rows('PreferredStockDividendsIncomeStatementImpact', [(K26[0], K26[1], *Y25, dividends)])}

    def test_par_value_takes_the_preference_its_own_filing_tags_by_class(self):
        # B4: Boeing's 2024 10-K tags the $5,750m preference only on its convertible preferred class.
        own = self.preferred_face(6e6, extra_facts=[('us-gaap:PreferredStockLiquidationPreferenceValue', D, 5750e6,
                                                     {'us-gaap:StatementClassOfStockAxis': 'us-gaap:ConvertiblePreferredStockMember'})])
        line = record(self.gaap(58e6), faces={K26[0]: own})['lines']['preferred_stock']
        self.assertEqual(line['values']['2025'], 5750e6)
        self.assertEqual(line['sources']['2025']['carrying_value'], 6e6)

    def test_par_value_below_the_dividends_with_no_preference_is_a_gap(self):
        # GE 2015-2019: $6m carried, $447-656m of preferred dividends, no preference tagged.
        line = record(self.gaap(656e6), faces={K26[0]: self.preferred_face(6e6)})
        self.assertNotIn('2025', line['lines']['preferred_stock']['values'])
        reason = next(gap['reason'] for gap in line['gaps'] if gap['line'] == 'preferred_stock')
        self.assertIn('par value, not the claim', reason)

    def test_a_preference_below_the_dividends_is_refused(self):
        # Broadcom's fiscal 2021 10-K tags its 2020 preference as $3,738,000 against $297m of dividends.
        bad = self.preferred_face(0, extra_facts=[('us-gaap:PreferredStockLiquidationPreferenceValue', D, 3738000, None),
                                                  ('us-gaap:PreferredStockSharesOutstanding', D, 3.7e6, None)])
        line = record(self.gaap(297e6), faces={K26[0]: bad})
        self.assertNotIn('2025', line['lines']['preferred_stock']['values'])

    def test_redeemed_preferred_is_zero_although_the_year_paid_dividends(self):
        # Danaher converted its preferred in 2023; dividends were paid during the year.
        statement = balance([], [], extra_lines=[('us-gaap:PreferredStockValue', EQ, None)],
                            extra_facts=[('us-gaap:PreferredStockValue', D, 0, None)], accession=K26[0])
        line = record(self.gaap(21e6), faces={K26[0]: statement})['lines']['preferred_stock']
        self.assertEqual(line['values']['2025'], 0)

    def test_redeemable_preferred_in_temporary_equity_is_preferred(self):
        # Kraft Heinz's 9% preferred ($8,320m) is temporary equity attributable to the parent.
        statement = balance([], [], extra_lines=[('us-gaap:TemporaryEquityCarryingAmountAttributableToParent', LIAB, None)],
                            extra_facts=[('us-gaap:TemporaryEquityCarryingAmountAttributableToParent', D, 8320e6, None),
                                         ('us-gaap:PreferredStockValue', D, 8320e6, {'srt:ScenarioAxis': 'srt:ScenarioPreviouslyReportedMember'})],
                            accession=K26[0])
        gaap = {**self.gaap(900e6), **_rows('PreferredStockValue', [('0000000002-26-000009', '2026-05-01', None, D, 8320e6, '10-Q')])}
        line = record(gaap, faces={K26[0]: statement})['lines']['preferred_stock']
        self.assertEqual(line['values']['2025'], 8320e6)

    def test_peers_states_a_carrying_amount_with_no_preference(self):
        # m8: Danaher's mandatory convertible preferred is carried at $1,600m; its preference is not tagged.
        statement = self.preferred_face(1600e6)
        lines = {'preferred_stock': {'value': 1600e6, 'basis': 'package_bridge', 'source': {}}}
        peers._face_guard(lines, statement, D, {}, '2026-11-27', 1, {'notes': []})
        self.assertIn('may differ', lines['preferred_stock']['claim_note'])


class SharesByClass(unittest.TestCase):
    CLASS = 'us-gaap:StatementClassOfStockAxis'

    def statement(self, eps):
        members = {self.CLASS: {'us-gaap:CommonClassAMember', 'us-gaap:CommonClassBMember'}}
        facts = [('us-gaap:CommonStockSharesOutstanding', D, 3594768252, {self.CLASS: 'us-gaap:CommonClassAMember'}),
                 ('us-gaap:CommonStockSharesOutstanding', D, 9444375, {self.CLASS: 'us-gaap:CommonClassBMember'})]
        facts += [('us-gaap:EarningsPerShareBasic', D, value, {self.CLASS: member}, '2025-01-01') for member, value in eps.items()]
        return face([('us-gaap:CommonStockSharesOutstanding', 'us-gaap:StatementLineItems', None)], facts,
                    kind='balance_parenthetical', members=members)

    def test_classes_that_earn_the_same_per_share_are_added(self):
        # m1: Comcast's class A and class B convert share for share.
        references = {'weighted_basic': {'value': 3.65e9, 'accession': 'x'}}
        counted = history.outstanding_shares({}, D, None, self.statement({}), references)
        self.assertEqual((counted['value'], counted['status']), (3604212627, 'classes'))
        equal = self.statement({'us-gaap:CommonClassAMember': 5.39, 'us-gaap:CommonClassBMember': 5.39})
        self.assertEqual(history.outstanding_shares({}, D, None, equal, references)['value'], 3604212627)

    def test_classes_that_earn_different_amounts_are_not_added(self):
        # Visa's class A, B and C shares convert at different rates.
        statement = self.statement({'us-gaap:CommonClassAMember': 10.20, 'us-gaap:CommonClassBMember': 16.10})
        counted = history.outstanding_shares({}, D, None, statement, {'weighted_basic': {'value': 3.65e9}})
        self.assertEqual(counted['status'], 'gap')
        self.assertIn('different amounts per share', counted['reason'])

    def test_issued_shares_beside_treasury_stock_at_cost_are_not_outstanding(self):
        # FedEx tags issued shares and presents treasury stock at cost, with no treasury share count.
        statement = balance([], [], extra_lines=[('us-gaap:CommonStockSharesIssued', EQ, None), ('us-gaap:TreasuryStockValue', EQ, 'negatedLabel')],
                            extra_facts=[('us-gaap:CommonStockSharesIssued', D, 318e6, None), ('us-gaap:TreasuryStockValue', D, 7342e6, None)])
        counted = history.outstanding_shares({}, D, None, statement, {'weighted_basic': {'value': 265e6}})
        self.assertEqual(counted['status'], 'gap')


class CashLines(unittest.TestCase):
    def test_equity_stakes_and_restricted_cash_are_not_cash(self):
        # m3: GE's retained GE HealthCare shares (EquitySecuritiesFvNi) and restricted cash inside its one cash line.
        statement = face([('us-gaap:CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents', CURRENT, None),
                          ('us-gaap:EquitySecuritiesFvNi', CURRENT, None), ('us-gaap:AssetsCurrent', CURRENT, 'totalLabel'),
                          ('us-gaap:Assets', ASSETS, 'totalLabel')],
                         [(concept, D, value, None) for concept, value in (
                             ('us-gaap:CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents', 16967e6),
                             ('us-gaap:EquitySecuritiesFvNi', 5706e6), ('us-gaap:AssetsCurrent', 59799e6), ('us-gaap:Assets', 163e9),
                             ('us-gaap:RestrictedCash', 447e6))])
        cash = history.face_cash(statement, D)
        self.assertEqual(cash['value'], (16967 - 447) * MILLION)

    def test_the_cash_status_says_replaced_where_the_record_differs(self):
        # m2: the summary counts what each year's source says.
        gaap = {**_rows('Revenues', [(K26[0], K26[1], *Y25, 80e9)]),
                **_rows('CashAndCashEquivalentsAtCarryingValue', [(K26[0], K26[1], None, D, 3398e6)])}
        statement = balance([], [], accession=K26[0])
        statement['_index'].plain[('us-gaap:CashAndCashEquivalentsAtCarryingValue', (None, D))] = (Decimal(3301e6), 'USD', -6)
        annual = record(gaap, faces={K26[0]: statement})
        source = annual['lines']['cash_and_current_investments']['sources']['2025']
        self.assertEqual((source['face_check']['status'], source['face_check']['companyfacts_reading']), ('replaced', 3398e6))
        self.assertEqual(annual['face_checks']['cash_and_current_investments'], {'replaced': 1})


class Segments(unittest.TestCase):
    def test_a_member_named_for_what_it_leaves_out_is_set_aside(self):
        # m4: Ford's 'Company excluding Ford Credit' beside the segments it contains.
        obs = lambda value: {'value': Decimal(str(value)), 'decimals': -6, 'dims': {}, 'unit': 'USD'}
        members = {'f:CompanyExcludingFordCreditMember': {2025: obs(174e9)}, 'f:FordBlueMember': {2025: obs(100e9)},
                   'f:FordProMember': {2025: obs(66e9)}, 'f:FordCreditMember': {2025: obs(13e9)}}
        kept, set_aside = history._set_aside_members('revenue', 'us-gaap:Revenues', members, {})
        self.assertIn('f:CompanyExcludingFordCreditMember', set_aside)
        self.assertEqual(len(kept), 3)


class PeersRules(unittest.TestCase):
    def test_captive_finance_marks_the_ev_multiples(self):
        # M6: Ford's EV carries Ford Credit's $139bn of debt; the EV multiples are marked, the amount named.
        record = {'captive_finance': {'debt': 139393e6, 'reason': 'Not comparable: ...'}}
        multiples = {'ev_to_sales': {'value': .97, 'status': 'ok'}}
        self.assertIn('ev_to_sales', peers.EV_MULTIPLES)
        # The rule as company() applies it.
        for name, item in multiples.items():
            if record.get('captive_finance') and name in peers.EV_MULTIPLES and item['status'] == 'ok':
                multiples[name] = dict(item, status='n.m.', comparable=False, value_including_captive_finance=item['value'], value=None)
        self.assertEqual((multiples['ev_to_sales']['status'], multiples['ev_to_sales']['value_including_captive_finance']), ('n.m.', .97))

    def test_class_counts_on_the_cover_are_added_where_each_earns_the_same(self):
        # m6: Hyatt's 10-Q cover gives class A and class B; companyfacts carries no entity-wide count.
        axis = 'us-gaap:StatementClassOfStockAxis'
        cover = face([('dei:EntityCommonStockSharesOutstanding', 'dei:CoverAbstract', None)],
                     [('dei:EntityCommonStockSharesOutstanding', '2026-10-28', 40754281, {axis: 'us-gaap:CommonClassAMember'}),
                      ('dei:EntityCommonStockSharesOutstanding', '2026-10-28', 52635807, {axis: 'us-gaap:CommonClassBMember'})],
                     kind='cover', report_date='2026-09-30', filed='2026-10-30')
        cover['form'] = '10-Q'
        gaap = {'WeightedAverageNumberOfDilutedSharesOutstanding': {'units': {'shares': [
            {'start': '2026-07-01', 'end': '2026-09-30', 'val': 95.1e6, 'filed': '2026-10-30', 'accn': 'x', 'form': '10-Q'}]}}}
        record = {'notes': []}
        shares = peers._face_class_shares({'q': cover}, gaap, 'latest', '2026-09-30', 1468174, record)
        self.assertEqual((shares[0], shares[2]), (93390088, '2026-10-28'))

    def test_a_count_far_from_the_basic_shares_gives_no_market_value(self):
        # m7: Tesla's cover count is 22% above the quarter's basic weighted shares (unvested award shares).
        gaap = {'WeightedAverageNumberOfSharesOutstandingBasic': {'units': {'shares': [
            {'start': '2026-07-01', 'end': '2026-09-30', 'val': 3.24e9, 'filed': '2026-10-23', 'accn': 'x', 'form': '10-Q'}]}}}
        record = {'notes': []}
        peers._basic_check(3952757946, {}, (3952757946, {}, '2026-10-20', 'cover'), gaap, '2026-11-27', {}, None, record)
        self.assertIn('no market value is given', record['_unexplained_share_gap'])


class DeferredTax(unittest.TestCase):
    """The workbook's tie of the run's median return against Historicals (Apple, 1.484 against 1.531): one deferred tax."""

    def gaap(self):
        rows = {}
        for concept, values in (('Revenues', (391035e6, 416161e6)), ('OperatingIncomeLoss', (123216e6, 133050e6)),
                                ('IncomeTaxExpenseBenefit', (29749e6, 20719e6)),
                                ('IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest',
                                 (123485e6, 132729e6)),
                                ('DeferredFederalIncomeTaxExpenseBenefit', (-3500e6, -1700e6)),
                                ('DeferredStateAndLocalIncomeTaxExpenseBenefit', (-100e6, -39e6)),
                                ('DeferredForeignIncomeTaxExpenseBenefit', (569e6, 400e6))):
            rows.update(_rows(concept, [(K25[0], K25[1], *Y24, values[0]), (K26[0], K26[1], *Y25, values[1])]))
        return rows

    def test_deferred_tax_untagged_as_a_total_is_the_sum_of_its_parts(self):
        # Apple tags no DeferredIncomeTaxExpenseBenefit from fiscal 2023, only federal, state and foreign parts.
        line = record(self.gaap())['lines']['deferred_tax_expense']
        self.assertEqual(line['values']['2024'], -3031e6)
        self.assertEqual(line['values']['2025'], -1339e6)
        self.assertIn('sum of its parts', line['sources']['2025']['basis'])
        self.assertEqual(len(line['sources']['2025']['derived_from']), 3)

    def test_history_and_the_runs_reported_history_give_one_cash_tax_rate(self):
        from investmentideas import evidence_tables, roic
        gaap = self.gaap()
        lines = record(gaap)['lines']
        for year, (start, end) in (('2024', Y24), ('2025', Y25)):
            period = {'start': start, 'end': end, 'currency': 'USD', 'revenue': lines['revenue']['values'][year]}
            run_row = evidence_tables._roic_inputs(gaap, period, None)
            history_row = {name: lines[name]['values'].get(year) for name in ('income_tax_expense', 'pretax_income',
                                                                              'deferred_tax_expense')}
            self.assertEqual(history_row['deferred_tax_expense'], run_row['deferred_tax_expense'])
            self.assertEqual(roic.cash_tax_rate(history_row), roic.cash_tax_rate(run_row))
            self.assertEqual(roic.cash_tax_rate(history_row)[1], 'cash')


class Calendar(unittest.TestCase):
    def test_a_year_starts_the_day_after_the_last_where_a_filing_says_so(self):
        # ConocoPhillips: two older 10-Ks give 2011 as from 2010-12-31, the later ones from 2011-01-01.
        gaap = _rows('Revenues', [('0000000003-11-000001', '2011-02-20', '2010-01-01', '2010-12-31', 1e9),
                                  ('0000000003-12-000001', '2012-02-20', '2010-12-31', '2011-12-31', 2e9),
                                  ('0000000003-13-000001', '2013-02-20', '2010-12-31', '2011-12-31', 2e9),
                                  ('0000000003-14-000001', '2014-02-20', '2011-01-01', '2011-12-31', 2e9)])
        calendar, _ = history.fiscal_calendar(gaap)
        self.assertEqual(calendar[-1]['start'], '2011-01-01')


if __name__ == '__main__':
    unittest.main()
