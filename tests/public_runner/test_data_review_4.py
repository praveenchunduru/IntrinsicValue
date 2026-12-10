"""The failure classes of review-data-4, offline: one test or more per class, on small statements built from each filer's shape.

Each class is a mechanism, not a company: industry from what the company reports, debt read from labels as well as
concepts, totals over lines the figure leaves out, share counts checked against independent references, revenue checked
against the income statement's top line, net income from the statement's own noncontrolling-interest lines, segment ties
against the annual record, preferred claims from class shares, and peers' absent-is-never-zero rules. The filings behind
each case are named in the test.
"""
from decimal import Decimal
from pathlib import Path
import sys
import unittest
from unittest import mock

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / 'tools') not in sys.path:
    sys.path.insert(0, str(ROOT / 'tools'))

from investmentideas import history, peers  # noqa: E402
from test_data_review_3 import K25, K26, Y24, Y25, _rows  # noqa: E402

D, P = '2025-12-31', '2024-12-31'
ASSETS, CURRENT, LIAB, LIABCUR, EQ = ('us-gaap:AssetsAbstract', 'us-gaap:AssetsCurrentAbstract', 'us-gaap:LiabilitiesAbstract',
                                      'us-gaap:LiabilitiesCurrentAbstract', 'us-gaap:StockholdersEquityAbstract')
INC = 'us-gaap:IncomeStatementAbstract'
CLASS = 'us-gaap:StatementClassOfStockAxis'


def face(statements, facts, accession='0000000001-26-000001', filed='2026-02-01', report_date=D, form='10-K'):
    """A face record: {kind: ([(concept, parent, label role, label text)], members, member labels)} and facts
    (concept, end, value, dims[, start[, unit[, decimals]]])."""
    out = {}
    for kind, (lines, members, member_labels) in statements.items():
        rows = [{'concept': concept, 'label': role, 'text': text, 'parent': parent, 'position': index,
                 'ancestors': ['us-gaap:StatementOfFinancialPositionAbstract', parent]}
                for index, (concept, parent, role, text) in enumerate(lines)]
        out[kind] = {'role': 'r-' + kind, 'title': kind.title(), 'lines': rows, 'members': members or {},
                     'member_labels': member_labels or {}}
    parsed = []
    for concept, day, value, dims, *rest in facts:
        start = rest[0] if rest else None
        unit = rest[1] if len(rest) > 1 else ('shares' if 'Shares' in concept or 'Units' in concept else 'USD')
        decimals = rest[2] if len(rest) > 2 else -6
        parsed.append({'concept': concept, 'dims': dict(dims or {}), 'start': start, 'end': day, 'instant': start is None,
                       'value': Decimal(str(value)), 'decimals': decimals, 'unit': unit})
    return {'accession': accession, 'form': form, 'filed': filed, 'report_date': report_date, 'status': 'read',
            'labels_status': 'read', 'statements': out, '_index': history.FaceIndex(parsed)}


BASE = [('us-gaap:CashAndCashEquivalentsAtCarryingValue', CURRENT, None, 'Cash and cash equivalents'),
        ('us-gaap:AssetsCurrent', CURRENT, 'totalLabel', 'Total current assets'), ('us-gaap:Assets', ASSETS, 'totalLabel', 'Total assets')]
BASE_FACTS = [(concept, day, value, None) for day in (D, P) for concept, value in (
    ('us-gaap:CashAndCashEquivalentsAtCarryingValue', 5e9), ('us-gaap:AssetsCurrent', 40e9), ('us-gaap:Assets', 100e9),
    ('us-gaap:Liabilities', 60e9), ('us-gaap:StockholdersEquity', 40e9))]


def balance(liability_lines, facts, equity_lines=(), members=None, member_labels=None, extra=None, **kwargs):
    lines = BASE + list(liability_lines) + [('us-gaap:Liabilities', LIAB, 'totalLabel', 'Total liabilities')] + list(equity_lines) + [
        ('us-gaap:StockholdersEquity', EQ, 'totalLabel', "Total stockholders' equity")]
    statements = {'balance': (lines, members, member_labels)}
    statements.update(extra or {})
    return face(statements, BASE_FACTS + list(facts), **kwargs)


class IndustryFromWhatIsReported(unittest.TestCase):
    """M1: industry by SIC alone. Mechanism: the SIC code is a prior; deposits, reserves, leverage, interest income and the
    income statement's own operating-income line decide, year by year."""

    def gaap(self, revenue=10e9, **instants):
        rows = {}
        for concept, value in instants.items():
            rows.update(_rows(concept, [(K26[0], K26[1], None, D, value)]))
        rows.update(_rows('Revenues', [(K26[0], K26[1], *Y25, revenue)]))
        return rows

    def test_a_finance_code_without_deposits_is_operating(self):
        # Strategy: SIC 6199, no deposits, liabilities 0.24 times equity; Euronet and Coinbase have the same shape.
        kind = history.issuer_kind(self.gaap(Liabilities=12e9, StockholdersEquity=50e9), '6199')
        self.assertEqual((kind['kind'], kind['financial']), ('operating', False))
        self.assertIn('not a bank balance sheet', kind['flags'][0])

    def test_a_finance_code_with_deposits_is_a_bank(self):
        # American Express: deposits are 57% of liabilities.
        kind = history.issuer_kind(self.gaap(Liabilities=200e9, Deposits=114e9, StockholdersEquity=30e9), '6199')
        self.assertEqual(kind['kind'], 'bank')

    def test_deposits_by_part_count(self):
        kind = history.issuer_kind(self.gaap(Liabilities=200e9, InterestBearingDepositLiabilities=120e9,
                                             NoninterestBearingDepositLiabilities=40e9, StockholdersEquity=20e9), '6021')
        self.assertEqual(kind['kind'], 'bank')

    def test_managed_care_with_an_operating_income_line_is_operating(self):
        # UnitedHealth: SIC 6324, claim reserves 19% of liabilities, 'Earnings from operations' on its income statement.
        statement = face({'income': ([('us-gaap:Revenues', INC, 'totalLabel', 'Total revenues'),
                                      ('us-gaap:OperatingIncomeLoss', INC, 'totalLabel', 'Earnings from operations')], None, None)}, [])
        gaap = self.gaap(Liabilities=200e9, LiabilityForClaimsAndClaimsAdjustmentExpense=38e9, StockholdersEquity=100e9,
                         revenue=400e9)
        gaap.update(_rows('PremiumsEarnedNet', [(K26[0], K26[1], *Y25, 320e9)]))
        kind = history.issuer_kind(gaap, '6324', face=statement)
        self.assertEqual((kind['kind'], kind['financial']), ('operating', False))
        self.assertTrue(kind['evidence']['face_presents_operating_income'])

    def test_an_insurer_by_reserves(self):
        kind = history.issuer_kind(self.gaap(Liabilities=60e9, LiabilityForUnpaidClaimsAndClaimsAdjustmentExpenseNet=40e9,
                                             StockholdersEquity=20e9), '6331')
        self.assertEqual(kind['kind'], 'insurer')

    def test_the_sic_kind_is_tested_on_each_year(self):
        gaap = {**_rows('Liabilities', [(K26[0], K26[1], None, D, 100e9), (K25[0], K25[1], None, P, 100e9)]),
                **_rows('Deposits', [(K26[0], K26[1], None, D, 60e9), (K25[0], K25[1], None, P, 0)]),
                **_rows('StockholdersEquity', [(K26[0], K26[1], None, D, 50e9), (K25[0], K25[1], None, P, 50e9)]),
                **_rows('Revenues', [(K26[0], K26[1], *Y25, 20e9), (K25[0], K25[1], *Y24, 20e9)])}
        calendar = [{'fiscal_year': 2024, 'start': Y24[0], 'end': Y24[1]}, {'fiscal_year': 2025, 'start': Y25[0], 'end': Y25[1]}]
        by_year = history.issuer_by_year(gaap, history.issuer_kind(gaap, '6199'), calendar)
        self.assertTrue(by_year['2025']['financial'])
        self.assertFalse(by_year['2024']['financial'])


class DebtByLabelAndConcept(unittest.TestCase):
    """B3: debt recognised by concept name only; related-party debt. Mechanism: each liability line's label is read with
    its concept; a line labelled debt is debt, a mixed line is stated, a line labelled repurchase agreements is not debt."""

    def test_debt_to_affiliates_under_a_due_to_concept_is_debt(self):
        # T-Mobile 2012: 'Long-term debt to affiliates', us-gaap:DueToAffiliateNoncurrent 13,655.
        statement = balance([('us-gaap:DueToAffiliateCurrent', LIABCUR, None, 'Current payables and short-term debt to affiliates'),
                             ('us-gaap:DebtCurrent', LIABCUR, None, 'Short-term debt'),
                             ('us-gaap:DueToAffiliateNoncurrent', LIAB, None, 'Long-term debt to affiliates'),
                             ('us-gaap:LongTermDebtNoncurrent', LIAB, None, 'Long-term debt')],
                            [('us-gaap:DueToAffiliateCurrent', D, 1619e6, None), ('us-gaap:DebtCurrent', D, 0, None),
                             ('us-gaap:DueToAffiliateNoncurrent', D, 13655e6, None), ('us-gaap:LongTermDebtNoncurrent', D, 0, None)])
        record = history.face_debt(statement, D, leases=False)
        self.assertEqual(record['value'], 13655e6)
        self.assertEqual(record['read_by_label'][0]['concept'], 'us-gaap:DueToAffiliateNoncurrent')
        self.assertEqual(record['mixed_lines_left_out'][0]['value'], 1619e6)

    def test_a_label_that_says_indebtedness_is_debt(self):
        # Altice USA: 'Collateralized indebtedness' (its concept names collateral, which the concept rule excludes).
        statement = balance([('ext:CollateralizedIndebtedness', LIAB, None, 'Collateralized indebtedness'),
                             ('us-gaap:SeniorNotes', LIAB, None, 'Senior notes and debentures')],
                            [('ext:CollateralizedIndebtedness', D, 1349e6, None), ('us-gaap:SeniorNotes', D, 13062e6, None)])
        self.assertEqual(history.face_debt(statement, D, leases=False)['value'], 14411e6)

    def test_a_line_labelled_repurchase_agreements_is_not_debt_whatever_its_concept(self):
        statement = balance([('us-gaap:ShortTermBorrowings', LIAB, None, 'Federal funds purchased and repurchase agreements'),
                             ('us-gaap:LongTermDebtNoncurrent', LIAB, None, 'Long-term borrowings')],
                            [('us-gaap:ShortTermBorrowings', D, 3e9, None), ('us-gaap:LongTermDebtNoncurrent', D, 20e9, None)])
        self.assertEqual(history.face_debt(statement, D, leases=False)['value'], 20e9)

    def test_related_and_nonrelated_party_members_are_the_whole_line(self):
        # T-Mobile's 2026 10-Q: long-term debt by NonrelatedPartyMember 77,323 and RelatedPartyMember 0.
        axis = 'us-gaap:RelatedPartyTransactionsByRelatedPartyAxis'
        statement = balance([('us-gaap:LongTermDebtNoncurrent', LIAB, None, 'Long-term debt')],
                            [('us-gaap:LongTermDebtNoncurrent', D, 77323e6, {axis: 'us-gaap:NonrelatedPartyMember'}),
                             ('us-gaap:LongTermDebtNoncurrent', D, 0, {axis: 'us-gaap:RelatedPartyMember'})],
                            members={axis: {'us-gaap:NonrelatedPartyMember', 'us-gaap:RelatedPartyMember'}})
        self.assertEqual(history.face_debt(statement, D, leases=False)['value'], 77323e6)


class JevSecondSignal(unittest.TestCase):
    def statement(self, concept='us-gaap:LongTermDebtNoncurrent', label='Long-term debt'):
        return balance([(concept, LIAB, None, label)], [(concept, D, 20e9, None)])

    def map_as(self, statement, standard_line, confidence=1.0):
        # The balance helper prepends three asset rows, so use the row id Jev receives for the debt line.
        with mock.patch('investmentideas.jev.map_statement_rows') as classify:
            classify.side_effect = lambda rows, *, client: [
                {'row_id': row['row_id'], 'standard_line': (standard_line if row['row_label'].lower().startswith('long-term debt')
                 else 'none'), 'role': None, 'confidence': confidence}
                for row in rows]
            history._map_face_rows(statement['statements'], statement['_index'], object())
            classify.assert_called_once()

    def test_agreement_keeps_the_figure_and_notes_two_signals(self):
        statement = self.statement()
        self.map_as(statement, 'long_term_debt')
        found = history.face_debt(statement, D, leases=False)
        self.assertEqual(found['value'], 20e9)
        self.assertEqual(found['jev_check']['status'], 'agree')

    def test_valuation_line_disagreement_is_a_stated_gap(self):
        statement = self.statement('us-gaap:DueToAffiliateNoncurrent', 'Long-term debt to affiliates')
        self.map_as(statement, 'related_party_debt')
        found = history.face_debt(statement, D, leases=False)
        self.assertEqual(found['status'], 'gap')
        self.assertIn('rules: long-term debt; Jev: related-party debt', found['reason'])

    def test_below_threshold_and_no_client_keep_the_rules(self):
        statement = self.statement()
        baseline = history.face_debt(statement, D, leases=False)
        self.map_as(statement, None, .89)
        self.assertEqual(history.face_debt(statement, D, leases=False), baseline)
        untouched = self.statement()
        history._map_face_rows(untouched['statements'], untouched['_index'], None)
        self.assertEqual(history.face_debt(untouched, D, leases=False), baseline)

    def test_scope_disagreement_refuses_with_both_readings(self):
        gaap = IndustryFromWhatIsReported().gaap(Liabilities=12e9, Assets=60e9, AssetsCurrent=5e9,
                                                  StockholdersEquity=48e9, CommonStockSharesOutstanding=280e6)
        with mock.patch('investmentideas.jev.classify_filer', return_value={
                'category': 'utility', 'confidence': .97, 'probabilities': {'utility': .97}}):
            found = history.filer_scope(gaap, forms=['10-K'], business_text='We sell products.', jev_client=object())
        self.assertFalse(found['supported'])
        self.assertIn('rules: operating; Jev: utility', found['reasons'][0])


class TotalsOverLinesLeftOut(unittest.TestCase):
    """B4: double counting beside totals. Mechanism: a line laid out as the total of the lines right above it covers them
    even where some are left out of the figure; the figure takes the parts, never the parts and the total."""

    def test_borrowed_funds_over_repurchase_agreements(self):
        # PNC 2014: 'Borrowed funds' (us-gaap:DebtAndCapitalLeaseObligations, total label) 56,768 over repurchase agreements
        # of 3,510 and five borrowing lines of 53,258.
        group = 'ext:BorrowedFundsAbstract'
        lines = [('us-gaap:FederalFundsPurchasedAndSecuritiesSoldUnderAgreementsToRepurchase', group, None,
                  'Federal funds purchased and repurchase agreements'),
                 ('us-gaap:AdvancesFromFederalHomeLoanBanks', group, None, 'Federal Home Loan Bank borrowings'),
                 ('ext:BankNotesAndSeniorDebt', group, None, 'Bank notes and senior debt'),
                 ('us-gaap:SubordinatedDebt', group, None, 'Subordinated debt'),
                 ('us-gaap:CommercialPaper', group, None, 'Commercial paper'),
                 ('us-gaap:OtherBorrowings', group, None, 'Other'),
                 ('us-gaap:DebtAndCapitalLeaseObligations', group, 'totalLabel', 'Borrowed funds')]
        values = (3510, 20005, 15750, 9151, 4995, 3357, 56768)
        statement = balance(lines, [(concept, D, value * 1e6, None) for (concept, *_), value in zip(lines, values)])
        record = history.face_debt(statement, D, leases=False)
        self.assertEqual(record['value'], 53258e6)
        self.assertEqual(record['totals_over_lines_left_out'][0]['concept'], 'us-gaap:DebtAndCapitalLeaseObligations')


class ShareCounts(unittest.TestCase):
    """B1, B2, M5: zero counts, treasury shares left in, rounded parts, true counts refused. Mechanism: only common classes
    count; an outstanding tag equal to issued is decided by the cover and weighted shares; a count must lie between the
    year's weighted shares and the cover count; a zero is never a count."""

    def test_preferred_series_on_the_class_axis_are_not_common_shares(self):
        # AT&T 2025: CommonStockSharesOutstanding of 0 on its Series A, B and C preferred members.
        equity = [('us-gaap:CommonStockSharesIssued', EQ, None, 'Common stock, issued (in shares)'),
                  ('us-gaap:TreasuryStockCommonShares', EQ, None, 'Treasury stock, held (in shares)'),
                  ('us-gaap:CommonStockSharesOutstanding', EQ, None, 'Balance at end of year (in shares)')]
        series = {'us-gaap:SeriesAPreferredStockMember', 'us-gaap:SeriesBPreferredStockMember'}
        statement = balance([], [('us-gaap:CommonStockSharesIssued', D, 7620748598, None, None, 'shares', 0),
                                 ('us-gaap:TreasuryStockCommonShares', D, 583246242, None, None, 'shares', 0)] +
                            [('us-gaap:CommonStockSharesOutstanding', D, 0, {CLASS: member}) for member in series],
                            equity_lines=equity, members={CLASS: series})
        parts = history.face_share_parts(statement, D)
        self.assertNotIn('_by_class', parts)
        counted = history.outstanding_shares({}, D, None, statement, {})
        self.assertEqual(counted['value'], 7620748598 - 583246242)

    def test_the_record_does_not_fill_a_part_the_face_presents_by_class(self):
        # Altice USA 2025: class A 287,413,647 and class B 183,019,831 on the face; the record carries 287,413,647
        # undimensioned (class A alone) for the date.
        members = {'us-gaap:CommonClassAMember': 287413647, 'us-gaap:CommonClassBMember': 183019831}
        equity = [('us-gaap:CommonStockSharesOutstanding', EQ, None, 'Common stock, shares outstanding')]
        statement = balance([], [('us-gaap:CommonStockSharesOutstanding', D, value, {CLASS: member})
                                 for member, value in members.items()], equity_lines=equity, members={CLASS: set(members)})
        gaap = _rows('CommonStockSharesOutstanding', [(K26[0], K26[1], None, D, 287413647)], unit='shares')
        references = {'cover': {'value': 470460199, 'date': '2026-02-06'}, 'weighted_basic': {'value': 467782000, 'accession': 'x'}}
        counted = history.outstanding_shares(gaap, D, None, statement, references)
        self.assertEqual(counted['value'], 470433478)

    def test_an_outstanding_tag_holding_treasury_shares_with_no_issued_count(self):
        # Occidental 2015: 891,360,091 'outstanding' and 127,681,335 treasury shares tagged, no issued count; the cover of
        # 2016-01-31 is 763,845,316.
        found = {'outstanding': ('us-gaap:CommonStockSharesOutstanding', Decimal(891360091), 'balance_parenthetical'),
                 'treasury': ('us-gaap:TreasuryStockShares', Decimal(127681335), 'balance_parenthetical')}
        references = {'cover': {'value': 763845316, 'date': '2016-01-31'}, 'weighted_basic': {'value': 765600000}}
        counted = history.share_count(found, references=references)
        self.assertEqual(counted['value'], 891360091 - 127681335)
        # Where the references agree with the tag, the tag stands.
        references = {'cover': {'value': 890000000, 'date': '2016-01-31'}}
        self.assertEqual(history.share_count(found, references=references)['value'], 891360091)

    def test_a_record_count_equal_to_one_class_does_not_stand_for_all(self):
        # Constellation 2026-02-28: class A issued 212,699,542 and class 1 (convertible) 25,923 on the face, 39,927,096 class A
        # in treasury; the record carries 172,772,446 outstanding (class A issued less treasury) undimensioned.
        a, one = 'us-gaap:CommonClassAMember', 'us-gaap:ConvertibleCommonStockMember'
        equity = [('us-gaap:CommonStockSharesIssued', EQ, None, 'Common stock, shares issued'),
                  ('us-gaap:TreasuryStockCommonShares', EQ, None, 'Treasury stock, shares')]
        facts = [('us-gaap:CommonStockSharesIssued', D, 212699542, {CLASS: a}), ('us-gaap:CommonStockSharesIssued', D, 25923, {CLASS: one}),
                 ('us-gaap:TreasuryStockCommonShares', D, 39927096, {CLASS: a})]
        statement = balance([], facts, equity_lines=equity, members={CLASS: {a, one}})
        gaap = _rows('CommonStockSharesOutstanding', [(K26[0], K26[1], None, D, 172772446)], unit='shares')
        references = {'cover': {'value': 172810000, 'date': '2026-04-20'}, 'weighted_basic': {'value': 175000000, 'accession': 'x'}}
        counted = history.outstanding_shares(gaap, D, None, statement, references)
        self.assertEqual(counted['value'], 212699542 + 25923 - 39927096)

    def test_a_zero_count_never_ties(self):
        self.assertIn('zero shares', history.share_tie(0, {'cover': {'value': 7e9, 'date': '2026-01-31'}}))

    def test_outstanding_by_class_equal_to_issued_less_treasury(self):
        # Simon 2025: 343,060,687 class A 'outstanding' equals its issued shares; 16,675,701 are in treasury; class B 8,000.
        members = {'us-gaap:CommonClassAMember': 343060687, 'us-gaap:CommonClassBMember': 8000}
        equity = [('us-gaap:CommonStockSharesIssued', EQ, None, 'Common stock, shares issued'),
                  ('us-gaap:CommonStockSharesOutstanding', EQ, None, 'Common stock, shares outstanding'),
                  ('us-gaap:TreasuryStockCommonShares', EQ, None, 'Treasury stock, shares')]
        facts = [(concept, D, value, {CLASS: member}) for member, value in members.items()
                 for concept in ('us-gaap:CommonStockSharesIssued', 'us-gaap:CommonStockSharesOutstanding')]
        facts.append(('us-gaap:TreasuryStockCommonShares', D, 16675701, None, None, 'shares', 0))
        statement = balance([], facts, equity_lines=equity, members={CLASS: set(members)})
        references = {'cover': {'value': 324953274, 'date': '2026-01-31'},
                      'weighted_diluted': {'value': 326400000, 'accession': 'x'}}
        counted = history.outstanding_shares({}, D, None, statement, references)
        self.assertEqual(counted['value'], 343068687 - 16675701)

    def test_a_count_outside_the_weighted_shares_and_the_cover_is_refused(self):
        references = {'cover': {'value': 324953274, 'date': '2026-01-31', 'concept': 'dei'},
                      'weighted_basic': {'value': 326400000, 'concept': 'us-gaap:WeightedAverageNumberOfSharesOutstandingBasic'}}
        self.assertIsNone(history.share_bracket(326392986, references))
        self.assertIn('outside the range', history.share_bracket(343068687, references))
        # After an offering the year-end count lies between the year's average and the next cover (Alnylam 2012).
        self.assertIsNone(history.share_bracket(52489936, {'cover': {'value': 61866821, 'date': '2013-01-31'},
                                                           'weighted_basic': {'value': 50286000, 'concept': 'w'}}))

    def test_a_rounded_treasury_count_is_read_to_the_unit_from_its_label(self):
        # AT&T tags 583 million treasury shares and labels the line '583,246,242 at December 31, 2025 ...'.
        statement = balance([], [('us-gaap:CommonStockSharesIssued', D, 7620748598, None, None, 'shares', 0),
                                 ('us-gaap:TreasuryStockCommonShares', D, 583000000, None, None, 'shares', -6),
                                 ('us-gaap:TreasuryStockValue', D, 18529e6, None)],
                            equity_lines=[('us-gaap:CommonStockSharesIssued', EQ, None, 'Common stock, issued (in shares)'),
                                          ('us-gaap:TreasuryStockCommonShares', EQ, None, 'Treasury stock, held (in shares)'),
                                          ('us-gaap:TreasuryStockValue', EQ, None,
                                           'Treasury stock (583,246,242 at December 31, 2025 and 444,853,148 at December 31, '
                                           '2024, at cost)')])
        counted = history.outstanding_shares({}, D, None, statement, {})
        self.assertEqual(counted['value'], 7037502356)
        self.assertEqual(counted['label_precision']['treasury']['value'], 583246242)

    def test_an_outstanding_tag_rounded_from_issued_is_the_issued_count(self):
        # Occidental 2018: 895,116,000 outstanding (in thousands) beside 895,115,637 issued and 145,726,051 in treasury.
        found = {'outstanding': ('us-gaap:CommonStockSharesOutstanding', Decimal(895116000), 'balance_parenthetical'),
                 'issued': ('us-gaap:CommonStockSharesIssued', Decimal(895115637), 'balance_parenthetical'),
                 'treasury': ('us-gaap:TreasuryStockShares', Decimal(145726051), 'balance_parenthetical')}
        counted = history.share_count(found, references={'cover': {'value': 749546443}})
        self.assertEqual(counted['value'], 749389586)

    def test_basic_and_diluted_weighted_shares_are_diluted_shares(self):
        line = next(item for item in history.ANNUAL_LINES if item[0] == 'diluted_shares')
        self.assertIn('WeightedAverageNumberOfShareOutstandingBasicAndDiluted', line[3])


class RevenueAgainstTheTopLine(unittest.TestCase):
    """B6, M2: revenue that includes gains; a bank's fee revenue taken as revenue. Mechanism: revenue is checked against
    the income statement's own top line; an operating company's total that holds gains is refused; a bank's revenue is
    net interest income plus non-interest income."""

    def apa(self):
        product = 'srt:ProductOrServiceAxis'
        lines = [('us-gaap:Revenues', INC, 'terseLabel', 'Total revenues'),
                 ('us-gaap:GainLossOnDerivativeInstrumentsNetPretax', INC, 'terseLabel', 'Derivative instrument gains (losses), net'),
                 ('us-gaap:GainLossOnSaleOfBusiness', INC, 'terseLabel', 'Gain on divestitures, net'),
                 ('ext:OtherSalesRevenueLossesNet', INC, 'terseLabel', 'Other, net'),
                 ('ext:RevenuesAndOther', INC, 'totalLabel', 'Total revenues and other')]
        facts = [('us-gaap:Revenues', '2022-12-31', 11075e6, {product: 'ext:OilAndGasMember'}, '2022-01-01'),
                 ('us-gaap:GainLossOnDerivativeInstrumentsNetPretax', '2022-12-31', -114e6, None, '2022-01-01'),
                 ('us-gaap:GainLossOnSaleOfBusiness', '2022-12-31', 1180e6, None, '2022-01-01'),
                 ('ext:OtherSalesRevenueLossesNet', '2022-12-31', -9e6, None, '2022-01-01'),
                 ('ext:RevenuesAndOther', '2022-12-31', 12132e6, None, '2022-01-01')]
        return face({'income': (lines, {product: {'ext:OilAndGasMember', 'ext:NaturalGasMember'}}, None)}, facts)

    def test_a_total_with_divestiture_gains_is_not_revenue(self):
        top = history.face_top_line(self.apa(), ('2022-01-01', '2022-12-31'), {'kind': 'operating'})
        self.assertEqual(top['value'], 11075e6)
        self.assertEqual(top['concept'], 'us-gaap:Revenues')

    def test_an_insurer_keeps_its_total_revenues(self):
        lines = [('us-gaap:PremiumsEarnedNet', INC, None, 'Net premiums earned'),
                 ('us-gaap:RealizedInvestmentGainsLosses', INC, None, 'Net realized gains on securities'),
                 ('us-gaap:Revenues', INC, 'totalLabel', 'Total revenues')]
        facts = [('us-gaap:PremiumsEarnedNet', D, 70799e6, None, Y25[0]), ('us-gaap:RealizedInvestmentGainsLosses', D, 264e6, None, Y25[0]),
                 ('us-gaap:Revenues', D, 75372e6, None, Y25[0])]
        top = history.face_top_line(face({'income': (lines, None, None)}, facts), Y25, {'kind': 'insurer'})
        self.assertEqual(top['value'], 75372e6)

    def test_a_bank_is_net_interest_income_plus_non_interest_income(self):
        # Capital One 2025: 42,878 + 10,556; M&T's ASC 606 fee revenue is never its revenue.
        lines = [('us-gaap:InterestAndDividendIncomeOperating', INC, None, 'Total interest income'),
                 ('us-gaap:InterestIncomeExpenseNet', INC, 'totalLabel', 'Net interest income'),
                 ('us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax', INC, None, 'Service charges'),
                 ('us-gaap:NoninterestIncome', INC, 'totalLabel', 'Total non-interest income')]
        facts = [('us-gaap:InterestAndDividendIncomeOperating', D, 60e9, None, Y25[0]),
                 ('us-gaap:InterestIncomeExpenseNet', D, 42878e6, None, Y25[0]),
                 ('us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax', D, 3e9, None, Y25[0]),
                 ('us-gaap:NoninterestIncome', D, 10556e6, None, Y25[0])]
        top = history.face_top_line(face({'income': (lines, None, None)}, facts), Y25, {'kind': 'bank'})
        self.assertEqual(top['value'], 53434e6)


class NetIncomeFromTheStatement(unittest.TestCase):
    """M4: consolidated net income handed on as the parent's. Mechanism: the statement's own noncontrolling-interest lines
    (read by member where tagged by member) are taken out; 'available to common' plus preferred dividends where that is
    the statement's bottom line."""

    def test_profit_less_noncontrolling_lines_by_member(self):
        # APA 2022: 4,082 including noncontrolling interests, 478 (by member) and -70 attributable to them.
        axis = 'srt:ConsolidatedEntitiesAxis'
        lines = [('us-gaap:ProfitLoss', INC, 'totalLabel', 'Net income including noncontrolling interests'),
                 ('us-gaap:NetIncomeLossAttributableToNonredeemableNoncontrollingInterest', INC, None, 'Attributable to Sinopec'),
                 ('us-gaap:NetIncomeLossAttributableToRedeemableNoncontrollingInterest', INC, None, 'Attributable to Altus')]
        facts = [('us-gaap:ProfitLoss', D, 4082e6, None, Y25[0]),
                 ('us-gaap:NetIncomeLossAttributableToNonredeemableNoncontrollingInterest', D, 478e6, {axis: 'ext:EgyptMember'}, Y25[0]),
                 ('us-gaap:NetIncomeLossAttributableToRedeemableNoncontrollingInterest', D, -70e6, None, Y25[0])]
        found = history.face_net_income(face({'income': (lines, {axis: {'ext:EgyptMember'}}, None)}, facts), Y25)
        self.assertEqual(found['value'], 3674e6)

    def test_income_including_noncontrolling_interest_less_its_share(self):
        # PNC 2021: 'Net income (loss)' tagged as income from continuing operations including NCI, 5,725 less 51.
        lines = [('us-gaap:IncomeLossFromContinuingOperationsIncludingPortionAttributableToNoncontrollingInterest', INC,
                  'totalLabel', 'Net income (loss)'),
                 ('us-gaap:NetIncomeLossAttributableToNoncontrollingInterest', INC, None, 'Less: net income attributable to NCI')]
        facts = [(lines[0][0], D, 5725e6, None, Y25[0]), (lines[1][0], D, 51e6, None, Y25[0])]
        self.assertEqual(history.face_net_income(face({'income': (lines, None, None)}, facts), Y25)['value'], 5674e6)

    def test_available_to_common_plus_preferred_dividends(self):
        lines = [('us-gaap:PreferredStockDividendsIncomeStatementImpact', INC, None, 'Preferred dividends'),
                 ('us-gaap:NetIncomeLossAvailableToCommonStockholdersBasic', INC, 'totalLabel', 'Net income attributable to common stock')]
        facts = [(lines[0][0], D, 10e6, None, Y25[0]), (lines[1][0], D, 973e6, None, Y25[0])]
        self.assertEqual(history.face_net_income(face({'income': (lines, None, None)}, facts), Y25)['value'], 983e6)


class SegmentTies(unittest.TestCase):
    """B5, M7: a partial segment tie read as exact; a subtotal member handed on as a segment. Mechanism: the tie is exact
    only where the segments also add up to the annual record's figure; a member named as a total is set aside."""

    def test_a_slice_that_ties_to_its_own_concept_fails_against_the_annual_record(self):
        # Lindsay fiscal 2026: segment revenue from contracts ties to that concept's total, 16,073 short of revenue.
        obs = lambda value: {'value': Decimal(value), 'decimals': -3}
        totals = {'us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax': {2026: (Decimal(619827e3), -3)}}
        args = ('revenue', 'us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax', 'segment', 2026,
                {'irr': obs(541487e3), 'inf': obs(78340e3)}, {}, None, totals, {}, {'values': {'2026': 635900e3}})
        result, _ = history._tie_year(*args, presented={'concepts': {'us-gaap:Revenues'}, 'revenue': {2026: Decimal(635900e3)}})
        self.assertIs(result['ties'], False)
        self.assertEqual(result['ties_to_concept_total'], 'exact')
        # Walmart: the segments' net sales are a line its income statement presents; the tie holds to that line, and the
        # membership income outside the note is stated.
        result, _ = history._tie_year(*args, presented={'concepts': {'us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax'},
                                                        'revenue': {2026: Decimal(635900e3)}})
        self.assertEqual(result['ties'], 'exact')
        self.assertIs(result['ties_to_annual_record'], False)
        self.assertIn('presents', result['annual_record_note'])

    def test_an_option_whose_segments_miss_the_annual_record_does_not_rank_first(self):
        # Walmart fiscal 2026: segment Revenues add up to 713,127 against total revenues of 713,163 (36 short); segment net
        # sales add up exactly to the net sales line the income statement presents (706,000 here). Net sales come first.
        rev, rfc = 'us-gaap:Revenues', 'us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax'
        obs = lambda value: {2026: {'value': Decimal(value), 'decimals': -6, 'dims': {}, 'unit': 'USD'}}
        members = ('wmt:WalmartUSMember', 'wmt:WalmartInternationalMember', 'wmt:SamsClubMember')
        observations = {'revenue': {rev: {('segment', m): obs(v) for m, v in zip(members, (470000e6, 123127e6, 120000e6))},
                                    rfc: {('segment', m): obs(v) for m, v in zip(members, (466000e6, 121000e6, 119000e6))}}}
        roles = {m: 'segment' for m in members}
        totals = {rev: {2026: (Decimal(713163e6), -6)}, rfc: {2026: (Decimal(706000e6), -6)}}
        presented = {'concepts': {rev, rfc}, 'revenue': {2026: Decimal(713163e6)}}
        options = {option['concept']: option for option in history._options('revenue', observations, roles, totals, {},
                                                                              {'values': {'2026': 713163e6}}, presented)}
        self.assertEqual((options[rev]['annual_ties'], options[rev]['tie_count'], options[rev]['annual_totals']), (0, 0, 1))
        self.assertEqual(options[rfc]['tie_count'], 1)
        key = lambda option: (option['annual_ties'], option['tie_count'], option['annual_totals'])
        self.assertEqual(max(options.values(), key=key)['concept'], rfc)

    def test_a_member_named_total_is_set_aside(self):
        # UnitedHealth 2018: 'Total Optum' 101,280 beside OptumHealth, OptumInsight and OptumRx (with Optum eliminations).
        obs = lambda value: {'2018': {'value': Decimal(value), 'decimals': -6}}
        members = {'unh:UnitedhealthcareMember': obs(183476e6), 'unh:OptumhealthMember': obs(24145e6),
                   'unh:OptuminsightMember': obs(9008e6), 'unh:OptumrxMember': obs(69536e6), 'unh:TotalOptumMember': obs(101280e6)}
        kept, aside = history._set_aside_members('revenue', 'us-gaap:Revenues', members, {})
        self.assertIn('unh:TotalOptumMember', aside)
        self.assertNotIn('unh:TotalOptumMember', kept)


    def test_a_segment_near_two_others_is_kept_where_the_eliminations_close_the_tie(self):
        # Intel 2024: CCG 33,346 is within 3% of DCAI 16,125 plus Intel Foundry 17,317; with the intersegment eliminations
        # of 17,288, the four segments add up to revenue of 53,101, so CCG is a segment, not their subtotal.
        obs = lambda value: {2024: {'value': Decimal(value), 'decimals': -6}}
        members = {'intc:ClientComputingGroupMember': obs(33346e6), 'intc:DatacenterAndAIMember': obs(16125e6),
                   'intc:IntelFoundryMember': obs(17317e6), 'us-gaap:AllOtherSegmentsMember': obs(3601e6)}
        totals = {'us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax': {2024: (Decimal(53101e6), -6)}}
        concept = 'us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax'
        kept, aside = history._set_aside_members('revenue', concept, members, totals,
                                                 {'us-gaap:IntersegmentEliminationMember': obs(-17288e6)})
        self.assertIn('intc:ClientComputingGroupMember', kept)
        # Without the eliminations the same member looks like a subtotal: the old reading.
        kept, aside = history._set_aside_members('revenue', concept, members, totals)
        self.assertIn('intc:ClientComputingGroupMember', aside)

    def test_a_segment_broken_down_on_another_axis_is_not_relabelled_by_a_group_axis(self):
        # Intel's FY2020 10-K, 2018: IOTG by product (3,455 and 698) and by market category (4,153, the IoT total with
        # Mobileye). The market category is not a label of IOTG, so its 4,153 is not read as IOTG's revenue.
        seg, iotg = 'us-gaap:StatementBusinessSegmentsAxis', 'intc:InternetOfThingsGroupMember'
        base = {'concept': 'us-gaap:Revenues', 'start': '2018-01-01', 'end': '2018-12-29', 'unit': 'USD', 'decimals': -6,
                'instant': False}
        facts = [dict(base, value=Decimal(3455e6), dims={seg: iotg, 'srt:ProductOrServiceAxis': 'us-gaap:PlatformMember'}),
                 dict(base, value=Decimal(698e6), dims={seg: iotg, 'srt:ProductOrServiceAxis': 'us-gaap:OtherProductOrServiceMember'}),
                 dict(base, value=Decimal(4153e6), dims={seg: iotg, 'srt:MarketCategoryAxis': 'intc:InternetofThingsMember'})]
        out = history._without_group_axis(facts)
        self.assertFalse(any(fact['dims'] == {seg: iotg} for fact in out))
        # Emerson from fiscal 2023: each segment carries its business group on one axis and nothing else: read as the segment's.
        facts = [dict(base, value=Decimal(4056e6), dims={seg: 'emr:SensorsMember', 'srt:ProductOrServiceAxis': 'emr:IntelligentDevicesMember'})]
        self.assertEqual(history._without_group_axis(facts)[0]['dims'], {seg: 'emr:SensorsMember'})

    def test_health_care_revenue_elements_are_segment_revenue(self):
        # HCA's FY2015 10-K tags its groups' revenue under HealthCareOrganizationPatientServiceRevenueLessProvisionForBadDebts.
        self.assertTrue(history._line_concept('us-gaap:HealthCareOrganizationPatientServiceRevenueLessProvisionForBadDebts',
                                              'revenue'))
        self.assertFalse(history._line_concept('us-gaap:HealthCareOrganizationPatientServiceRevenue', 'revenue'))
        for concept in history.REVENUE_LINE:
            self.assertTrue(history._line_concept('us-gaap:' + concept, 'revenue'), concept)


class PreferredClaims(unittest.TestCase):
    """M3: findable preferred claims left as gaps, and par 0 handed on. Mechanism: equity lines labelled preferred are read;
    the preference is shares by class times the preference per share; a class in another currency is not added."""

    def test_capital_surplus_labelled_preferred_is_preferred(self):
        # PNC 2015: 'Capital surplus - preferred stock', us-gaap:AdditionalPaidInCapitalPreferredStock 3,452.
        statement = balance([], [('us-gaap:PreferredStockValue', D, 0, None),
                                 ('us-gaap:AdditionalPaidInCapitalPreferredStock', D, 3452e6, None)],
                            equity_lines=[('us-gaap:PreferredStockValue', EQ, None, 'Preferred stock'),
                                          ('us-gaap:AdditionalPaidInCapitalPreferredStock', EQ, None, 'Capital surplus - preferred stock')])
        for line in statement['statements']['balance']['lines']:
            if line['concept'].startswith('us-gaap:Preferred') or 'PaidInCapital' in line['concept']:
                line['ancestors'] = ['us-gaap:StatementOfFinancialPositionAbstract', 'us-gaap:StockholdersEquityAbstract']
        self.assertEqual(history.face_preferred(statement, D)['value'], 3452e6)

    def test_shares_by_class_times_the_preference_per_share(self):
        # AT&T 2024: 48,000 Series A and 70,000 Series C shares at $25,000; Series B at EUR 100,000 is not added.
        a, b, c = 'us-gaap:SeriesAPreferredStockMember', 'us-gaap:SeriesBPreferredStockMember', 'us-gaap:SeriesCPreferredStockMember'
        facts = [('us-gaap:PreferredStockSharesOutstanding', P, 48000, {CLASS: a}), ('us-gaap:PreferredStockSharesOutstanding', P, 70000, {CLASS: c}),
                 ('us-gaap:PreferredStockLiquidationPreference', P, 25000, {CLASS: a}, None, 'USD/shares'),
                 ('us-gaap:PreferredStockLiquidationPreference', P, 25000, {CLASS: c}, None, 'USD/shares')]
        value, how = history._instance_preference(balance([], facts), P)
        self.assertEqual(value, Decimal(2950e6))
        facts += [('us-gaap:PreferredStockSharesOutstanding', P, 20000, {CLASS: b}),
                  ('us-gaap:PreferredStockLiquidationPreference', P, 100000, {CLASS: b}, None, 'EUR/shares')]
        self.assertEqual(history._instance_preference(balance([], facts), P), (None, None))


class PeersAbsentIsNeverZero(unittest.TestCase):
    """M8, M9, B7, M2 in peers. Mechanism: an untagged lease is a stated gap; lease interest without a disclosed rate is a
    stated gap; a share count dated before the fiscal year end is refused; OP units are valued at the share price; a fiscal
    year with no revenue concept is anchored on net income."""

    def test_untagged_operating_leases_are_a_stated_gap(self):
        line, note = peers._operating_leases({}, D, 'USD', '2026-11-27', 1, 'u')
        self.assertIsNone(line['value'])
        self.assertEqual(line['status'], 'n.a.')
        self.assertIn('not zero', note)

    def test_lease_interest_without_a_disclosed_rate_is_a_stated_gap(self):
        # Apple: OperatingLeaseLiability tagged (12,912m at fiscal 2026), no OperatingLeaseWeightedAverageDiscountRatePercent.
        row = {'operating_lease_interest': 0.0}
        peers._lease_interest(row, {'operating_lease_liability': 12912e6, 'operating_lease_rate': None})
        self.assertIsNone(row['operating_lease_interest'])
        self.assertEqual(row['operating_lease_interest_status'], 'n.a.')
        self.assertIn('OperatingLeaseWeightedAverageDiscountRatePercent', row['operating_lease_interest_reason'])
        # Where the rate is disclosed, roic.history's figure is handed on.
        row = {'operating_lease_interest': 410e6}
        peers._lease_interest(row, {'operating_lease_liability': 10e9, 'operating_lease_rate': .041})
        self.assertEqual(row['operating_lease_interest'], 410e6)
        self.assertNotIn('operating_lease_interest_status', row)

    def test_later_operating_leases_are_read_from_the_quarter(self):
        # Hershey's 10-Q for 2026-09-27: OperatingLeaseLiability 303,612k; the year end's 335,508k is not carried.
        gaap = _rows('OperatingLeaseLiability', [(K26[0], K26[1], None, '2025-12-31', 335508e3),
                                                 ('0000000002-26-000009', '2026-10-30', None, '2026-09-27', 303612e3, '10-Q')])
        line, note = peers._operating_leases(gaap, '2026-09-27', 'USD', '2026-11-27', 1, 'u', quarterly=True)
        self.assertEqual((line['value'], note), (303612e3, None))
        line, note = peers._operating_leases(gaap, '2026-09-27', 'USD', '2026-11-27', 1, 'u')
        self.assertIsNone(line['value'])

    def test_a_stale_share_count_is_replaced_by_the_latest_cover(self):
        # Brown-Forman: 472,669,000 of 2025-04-30 beside a fiscal year ending 2026-04-30; its cover is by class.
        cover = face({'cover': ([], {CLASS: {'us-gaap:CommonClassAMember', 'us-gaap:CommonClassBMember'}}, None)},
                     [('dei:EntityCommonStockSharesOutstanding', '2026-08-31', 169000000, {CLASS: 'us-gaap:CommonClassAMember'}),
                      ('dei:EntityCommonStockSharesOutstanding', '2026-08-31', 289864265, {CLASS: 'us-gaap:CommonClassBMember'})],
                     form='10-Q', report_date='2026-07-31')
        record = {'notes': []}
        shares = (472669000, {}, '2025-04-30', 'latest reported')
        found = peers._dated_share_count(shares, {cover['accession']: cover}, {}, {}, '2026-07-31', '2026-04-30',
                                         '2026-11-27', 1, record)
        self.assertEqual(found[0], 458864265)
        self.assertEqual(found[2], '2026-08-31')
        self.assertTrue(any('not used' in note for note in record['notes']))

    def test_operating_partnership_units_at_the_share_price(self):
        # Simon: 55,755,703 limited partners' units at 2026-09-30, on the operating partnership's legal-entity member.
        entity = 'dei:LegalEntityAxis'
        statement = balance([], [('us-gaap:LimitedPartnersCapitalAccountUnitsOutstanding', D, 55755703, {entity: 'ext:SimonLpMember'})],
                            form='10-Q', report_date=D)
        figures = {'noncontrolling_interests': {'value': 1055e6}, 'price': {'value': 235.27}}
        record = {'issuer_kind': {'category': 'reit'}, 'notes': []}
        peers._operating_partnership_units(figures, {statement['accession']: statement}, {}, D, '2026-11-27', 1, record)
        self.assertAlmostEqual(figures['noncontrolling_interests']['value'], 55755703 * 235.27, places=0)
        self.assertEqual(figures['noncontrolling_interests']['book_value'], 1055e6)

    def test_claims_between_liabilities_and_equity_are_counted(self):
        # Optimum 2026-09-30: 528,248k of redeemable preferred units of a subsidiary, tagged
        # us-gaap:SharesSubjectToMandatoryRedemptionSettlementTermsMaximumAmount, between total liabilities and equity.
        units = 'us-gaap:SharesSubjectToMandatoryRedemptionSettlementTermsMaximumAmount'
        lines = BASE + [('us-gaap:LongTermDebtNoncurrent', LIAB, None, 'Long-term debt'),
                        ('us-gaap:Liabilities', LIAB, 'totalLabel', 'Total liabilities'),
                        ('us-gaap:CommitmentsAndContingencies', LIAB, None, 'Commitments and contingencies'),
                        (units, LIAB, None, 'Financial Instrument, Mandatorily Redeemable, Liability Classified'),
                        ('us-gaap:MinorityInterest', EQ, None, 'Noncontrolling interests'),
                        ('us-gaap:StockholdersEquity', EQ, 'totalLabel', "Total stockholders' equity")]
        statement = face({'balance': (lines, None, None)}, BASE_FACTS + [
            ('us-gaap:LongTermDebtNoncurrent', D, 20e9, None), (units, D, 528248e3, None), ('us-gaap:MinorityInterest', D, 44866e3, None)])
        found = history.face_temporary_claims(statement, D, {'us-gaap:MinorityInterest'})
        self.assertEqual(found['value'], 528248e3)
        self.assertEqual([item['concept'] for item in found['lines']], [units])
        # Already read as noncontrolling interests or debt: not counted twice.
        self.assertEqual(history.face_temporary_claims(statement, D, {units})['value'], 0)

    def test_noncontrolling_interests_tagged_in_a_note_are_read_with_the_basis(self):
        # Cisco 2026-10-24: no noncontrolling-interest line on the balance sheet; 365m tagged in the investments note.
        statement = balance([], [('us-gaap:MinorityInterest', D, 365e6, None)])
        found = history.face_noncontrolling(statement, D)
        self.assertEqual((found['status'], found['value']), ('read', 365e6))
        self.assertIn('notes', found['basis'])
        # Cisco tags it on one member of srt:ConsolidatedEntitiesAxis: that one fact is read, with the member named.
        axis = 'srt:ConsolidatedEntitiesAxis'
        statement = balance([], [('us-gaap:MinorityInterest', D, 365e6, {axis: 'us-gaap:VariableInterestEntityNotPrimaryBeneficiaryMember'})])
        found = history.face_noncontrolling(statement, D)
        self.assertEqual((found['status'], found['value']), ('read', 365e6))
        self.assertIn('VariableInterestEntityNotPrimaryBeneficiaryMember', found['basis'])
        # Two facts on an axis (parts that may overlap), or another entity's: not read, a gap.
        statement = balance([], [('us-gaap:MinorityInterest', D, 365e6, {axis: 'x:FundAMember'}),
                                 ('us-gaap:MinorityInterest', D, 120e6, {axis: 'x:FundBMember'})])
        self.assertEqual(history.face_noncontrolling(statement, D)['status'], 'gap')
        # A co-registrant's figure on the legal-entity axis is not the filer's: not taken as its noncontrolling interest.
        statement = balance([], [('us-gaap:MinorityInterest', D, 365e6, {'dei:LegalEntityAxis': 'x:SubsidiaryMember'})])
        self.assertNotEqual(history.face_noncontrolling(statement, D).get('value'), 365e6)

    def test_fiscal_years_without_a_revenue_concept_are_anchored_on_net_income(self):
        # Truist: net income tagged, no revenue concept.
        gaap = _rows('NetIncomeLoss', [(K26[0], K26[1], *Y25, 5e9), (K25[0], K25[1], *Y24, 4e9)])
        periods = peers.annual_periods(gaap)
        self.assertEqual([period['end'] for period in periods], [Y24[1], Y25[1]])
        self.assertIsNone(periods[-1]['revenue'])


class FilerScope(unittest.TestCase):
    """Owner's v1 scope (2026-11-29): US domestic 10-K filers with an operating company's layout. Mechanism: what the
    company files and reports decides; SIC is a hint. Supporting an out-of-scope filer is the error to avoid."""

    def gaap(self, revenue=10e9, durations=None, **instants):
        rows = {}
        for concept, value in instants.items():
            rows.update(_rows(concept, [(K26[0], K26[1], None, D, value)], unit='shares' if 'Shares' in concept or 'Units' in concept else 'USD'))
        rows.update(_rows('Revenues', [(K26[0], K26[1], *Y25, revenue)]))
        for concept, value in (durations or {}).items():
            rows.update(_rows(concept, [(K26[0], K26[1], *Y25, value)]))
        return rows

    def scope(self, gaap, **kwargs):
        kwargs.setdefault('forms', ['10-K'])
        return history.filer_scope(gaap, **kwargs)

    def test_an_operating_company_is_supported_whatever_its_code(self):
        # Strategy: SIC 6199, no deposits, a classified balance sheet.
        found = self.scope(self.gaap(Liabilities=12e9, Assets=60e9, AssetsCurrent=5e9, StockholdersEquity=48e9,
                                     CommonStockSharesOutstanding=280e6), sic='6199')
        self.assertTrue(found['supported'])
        self.assertIn('SIC 6199 suggests', found['reasons'][1])

    def test_foreign_filers_partnerships_banks_insurers_reits_utilities_are_refused(self):
        base = dict(Liabilities=100e9, Assets=150e9, StockholdersEquity=50e9, CommonStockSharesOutstanding=1e9)
        cases = {
            'foreign': (self.gaap(**base), {'forms': ['20-F']}),
            'partnership_or_trust': (self.gaap(Liabilities=60e9, Assets=100e9, PartnersCapital=40e9), {}),
            'bank': (self.gaap(Deposits=60e9, **base), {}),
            'insurer': (self.gaap(durations={'PremiumsEarnedNet': 8e9}, **base), {}),
            'reit': (self.gaap(RealEstateInvestmentPropertyNet=100e9, **base), {}),
            'utility': (self.gaap(PublicUtilitiesPropertyPlantAndEquipmentNet=90e9, AssetsCurrent=10e9, **base), {}),
            'financial_layout': (self.gaap(durations={'InterestAndDividendIncomeOperating': 8e9}, **base), {}),
        }
        for category, (gaap, kwargs) in cases.items():
            found = self.scope(gaap, **kwargs)
            self.assertEqual((found['supported'], found['category']), (False, category), category)

    def test_managed_care_whose_revenue_is_premiums_is_an_insurer(self):
        found = self.scope(self.gaap(revenue=400e9, durations={'HealthCareOrganizationPremiumRevenue': 320e9}, Liabilities=200e9,
                                     Assets=300e9, AssetsCurrent=80e9, StockholdersEquity=100e9))
        self.assertEqual(found['category'], 'insurer')

    def test_an_insurance_book_inside_a_classified_industrial_is_supported(self):
        # GE: run-off reserves about a third of liabilities, premiums a small part of revenue, a classified balance sheet.
        found = self.scope(self.gaap(revenue=45e9, durations={'PremiumsEarnedNet': 3e9}, Liabilities=110e9, Assets=130e9,
                                     AssetsCurrent=40e9, LiabilityForFuturePolicyBenefits=36e9, StockholdersEquity=19e9), sic='3600')
        self.assertTrue(found['supported'])

    def test_a_captive_finance_manufacturer_is_supported(self):
        # Deere: an unclassified balance sheet with financing receivables, but revenue is mostly net sales.
        found = self.scope(self.gaap(revenue=45e9, durations={'InterestAndFeeIncomeLoansAndLeases': 6e9}, Liabilities=80e9,
                                     Assets=106e9, StockholdersEquity=26e9, NotesReceivableNet=48e9), sic='3523')
        self.assertTrue(found['supported'])


class PanelSeesTheClasses(unittest.TestCase):
    """M10: the panel could not see zero counts or debt under a non-debt concept. Mechanism: independent checks."""

    def test_a_zero_share_count_is_a_violation(self):
        import data_panel
        checks = data_panel.Checks('X', 'history')
        data_panel._check_value(checks, 'shares_outstanding', '2025', D, 0, {'parts': {'outstanding': {'value': 0}}}, {}, {}, {},
                                {'start': Y25[0], 'end': D})
        self.assertTrue(any(item['invariant'] == 'absent_is_not_zero' for item in checks.result()['violations']))

    def test_a_labelled_debt_line_missing_from_the_figure_is_a_violation(self):
        import data_panel
        statement = balance([('us-gaap:DueToAffiliateNoncurrent', LIAB, None, 'Long-term debt to affiliates'),
                             ('us-gaap:LongTermDebtNoncurrent', LIAB, None, 'Long-term debt')],
                            [('us-gaap:DueToAffiliateNoncurrent', D, 5600e6, None), ('us-gaap:LongTermDebtNoncurrent', D, 14345e6, None)])
        checks = data_panel.Checks('X', 'history')
        data_panel._check_label_debt(checks, '2025', D, 14345e6,
                                     {'face_lines': [{'concept': 'us-gaap:LongTermDebtNoncurrent', 'value': 14345e6}]}, statement)
        self.assertTrue(any(item['invariant'] == 'independent_check' for item in checks.result()['violations']))


if __name__ == '__main__':
    unittest.main()
