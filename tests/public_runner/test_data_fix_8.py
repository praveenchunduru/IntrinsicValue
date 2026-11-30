"""The failure classes of review-data-8, offline: one test or more per finding, on small statements built from each filer's shape.

B1: a combined operating-and-finance lease line is not debt. B2: pretax income is the income statement's line labelled income
before taxes, not a concept that adds equity-method earnings. B3: one year's income lines are on the latest statement that
presents the year (a spun-off business is out of all of them or in all of them). B4: revenue is the statement's total, not
the gross line it takes excise taxes or allowances from. B5: a reverse merger's shell does not fill the successor's years, a
SPAC's redeemable Class A stock is not a noncontrolling interest, and a debt line read by member with a third named lender is
read. B6: a restatement that is no stock split's ratio is not a split, two splits of one ratio stay two, and a count filed before
such a recast warns. B7: treasury shares are not taken off a count the balance sheet labels net of treasury shares. B8 and M1:
paired classes with one earnings per share figure are found by the weighted shares, counted as converted where the filing says
units are exchangeable (its text is searched), and the noncontrolling interest says so. B9: a note's current maturities are not
added beside the short-term line that holds them, to within 1%. M2: exchangeable shares tagged by class are counted. M3: a debt
instrument is not a captive finance arm. M4/M5: a lease total is the sum of its parts where only the parts are presented, and a
recast equity warns on the date's lines. Each invariant has a test that it fires and one that it does not, and the panel's new
invariants fail on the shape the base collector produced.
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
from investmentideas import history, research  # noqa: E402
from test_data_review_3 import K25, K26, Y24, Y25, _rows  # noqa: E402
from test_data_review_4 import ASSETS, CURRENT, EQ, INC, LIAB, D, P, balance, face  # noqa: E402

LIABCUR = 'us-gaap:LiabilitiesCurrentAbstract'
CLASS_AXIS = 'us-gaap:StatementClassOfStockAxis'
ACC = '0000000001-26-000001'
OLD, NEW = '0000000001-25-000001', '0000000001-26-000002'
START = '2025-01-01'
ENTRY = {'fiscal_year': 2025, 'end': D, 'start': START}
PERIOD = (START, D)
INCOME_NAMES = ('revenue', 'operating_income', 'pretax_income', 'income_tax_expense', 'cost_of_revenue', 'selling_general_administrative',
                'research_and_development', 'selling_and_marketing', 'general_and_administrative', 'operating_expenses',
                'total_costs_and_expenses', 'net_income')


def empty_lines(**given):
    lines = {name: {'values': {}, 'sources': {}, 'concepts': []} for name in INCOME_NAMES}
    for name, (value, source) in given.items():
        lines[name] = {'values': {'2025': value}, 'sources': {'2025': source}, 'concepts': ['us-gaap:' + source.get('concept', '').split(':')[-1]]}
    return lines


def income(lines, facts, **kwargs):
    """An income statement face: lines (concept, text), duration facts (concept, value[, dims])."""
    rows = [(concept, INC, None, text) for concept, text in lines]
    parsed = [(concept, D, value, dims, START) for concept, value, *rest in facts for dims in [rest[0] if rest else None]]
    return face({'income': (rows, None, None)}, parsed, **kwargs)


def debt_lines(*items):
    return [(concept, parent, None, text) for concept, parent, text in items]


# ---------------------------------------------------------------------------------------------------------------------------------
# B1

def bros():
    """Dutch Bros FY2025: 'lease liabilities' tagged ext:OperatingAndFinanceLeaseLiability, beside long-term debt."""
    lines = debt_lines(('ext:OperatingAndFinanceLeaseLiabilityCurrent', LIABCUR, 'Current portion of lease liabilities'),
                       ('us-gaap:LongTermDebtCurrent', LIABCUR, 'Current portion of long-term debt'),
                       ('ext:OperatingAndFinanceLeaseLiabilityNoncurrent', LIAB, 'Lease liabilities, net of current portion'),
                       ('us-gaap:LongTermDebtNoncurrent', LIAB, 'Long-term debt, net of current portion'))
    facts = [('ext:OperatingAndFinanceLeaseLiabilityCurrent', D, 36466e3, None), ('us-gaap:LongTermDebtCurrent', D, 3881e3, None),
             ('ext:OperatingAndFinanceLeaseLiabilityNoncurrent', D, 852380e3, None), ('us-gaap:LongTermDebtNoncurrent', D, 196295e3, None)]
    return balance(lines, facts)


class LeaseLinesAreNotDebt(unittest.TestCase):
    """B1: 'Current portion of lease liabilities' (a combined operating and finance lease concept) was added to total debt:
    1,089m against 200m."""

    def test_a_combined_operating_and_finance_lease_line_is_not_debt(self):
        record = history.face_debt(bros(), D, leases=False)
        self.assertEqual(record['value'], 3881e3 + 196295e3)
        self.assertFalse([item for item in record['lines'] if 'Lease' in item['concept']])

    def test_a_finance_lease_line_is_debt_where_leases_are_asked_for(self):
        statement = balance(debt_lines(('us-gaap:FinanceLeaseLiabilityNoncurrent', LIAB, 'Finance lease liabilities'),
                                       ('us-gaap:LongTermDebtNoncurrent', LIAB, 'Long-term debt')),
                            [('us-gaap:FinanceLeaseLiabilityNoncurrent', D, 50e6, None), ('us-gaap:LongTermDebtNoncurrent', D, 200e6, None)])
        self.assertEqual(history.face_debt(statement, D, leases=True)['value'], 250e6)
        self.assertEqual(history.face_debt(statement, D, leases=False)['value'], 200e6)

    def test_a_combined_lease_concept_tagged_in_the_notes_does_not_make_zero_debt_a_gap(self):
        # Shake Shack FY2019: no debt line, ext:OperatingAndFinanceLeaseLiability 340m tagged on the date.
        statement = balance([], [('ext:OperatingAndFinanceLeaseLiability', D, 340e6, None)])
        record = history.face_debt(statement, D, leases=False)
        self.assertEqual((record['status'], record['value']), ('read', 0))

    def test_the_label_naming_both_kinds_of_lease_is_not_debt_either(self):
        self.assertEqual(history.debt_line_kind({'concept': 'ext:LeaseObligationsTotal', 'text': 'Operating and finance lease liabilities'}), None)

    def test_the_panel_fails_the_total_the_base_collector_produced_and_passes_the_right_one(self):
        wrong = {'total_debt': {'values': {'2025': 1089022e3}, 'sources': {'2025': {'face_lines': [
            {'concept': 'ext:OperatingAndFinanceLeaseLiabilityCurrent', 'value': 36466e3}, {'concept': 'us-gaap:LongTermDebtCurrent', 'value': 3881e3}]}}}}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_second_reading(checks, [ENTRY], wrong, {}, {}, {})
        self.assertEqual([item['invariant'] for item in checks.result()['violations']], ['lease_not_debt'])
        right = {'total_debt': {'values': {'2025': 200176e3}, 'sources': {'2025': {'face_lines': [
            {'concept': 'us-gaap:LongTermDebtCurrent', 'value': 3881e3}, {'concept': 'us-gaap:LongTermDebtNoncurrent', 'value': 196295e3}]}}}}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_second_reading(checks, [ENTRY], right, {}, {}, {})
        self.assertEqual(checks.result()['violations'], [])


# ---------------------------------------------------------------------------------------------------------------------------------
# B2

PRETAX = 'us-gaap:IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments'
PRETAX_OLD = 'us-gaap:IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest'


def lamb_weston(filed='2026-02-01', accession=NEW):
    """Lamb Weston FY2026: income before income taxes and equity method earnings 410.6; equity method earnings follow the tax."""
    return income([('us-gaap:Revenues', 'Net sales'), ('us-gaap:OperatingIncomeLoss', 'Income from operations'),
                   (PRETAX, 'Income before income taxes and equity method earnings'),
                   ('us-gaap:IncomeTaxExpenseBenefit', 'Income tax expense'),
                   ('us-gaap:IncomeLossFromEquityMethodInvestments', 'Equity method investment earnings'),
                   ('us-gaap:NetIncomeLoss', 'Net income')],
                  [('us-gaap:Revenues', 6612.3e6), ('us-gaap:OperatingIncomeLoss', 591.1e6), (PRETAX, 410.6e6),
                   ('us-gaap:IncomeTaxExpenseBenefit', 128.1e6), ('us-gaap:IncomeLossFromEquityMethodInvestments', 7.5e6),
                   ('us-gaap:NetIncomeLoss', 290e6)], accession=accession, filed=filed)


class PretaxIsTheFacesOwnLine(unittest.TestCase):
    """B2: pretax income was read from a concept LW tags on the 'Net income' row of its comprehensive-income statement, 418.1, which
    adds the equity-method earnings; its income statement's line before them is 410.6."""

    def lines(self, value=418.1e6):
        return empty_lines(pretax_income=(value, {'concept': PRETAX_OLD, 'accession': OLD, 'filed': '2025-02-01'}))

    def test_the_candidate_is_the_line_labelled_income_before_taxes_that_stops_short_of_equity_method_earnings(self):
        found = history._pretax_candidates(lamb_weston(), PERIOD)
        self.assertEqual([(item['concept'], value) for item, value in found], [(PRETAX, Decimal('410600000.0'))])

    def test_a_label_that_names_equity_method_earnings_first_or_a_per_share_line_is_not_the_pretax_line(self):
        statement = income([('us-gaap:IncomeLossFromEquityMethodInvestments', 'Equity method earnings before income taxes'),
                            ('us-gaap:NetIncomeLoss', 'Net income attributable to the company before income taxes')],
                           [('us-gaap:IncomeLossFromEquityMethodInvestments', 5e6), ('us-gaap:NetIncomeLoss', 9e6)])
        self.assertEqual(history._pretax_candidates(statement, PERIOD), [])

    def test_the_carried_concept_is_replaced_by_the_statement_line_and_the_reading_is_kept_beside_it(self):
        lines = self.lines()
        history._check_income_lines(lines, [ENTRY], {NEW: lamb_weston()}, [], 2)
        self.assertEqual(lines['pretax_income']['values']['2025'], 410.6e6)
        source = lines['pretax_income']['sources']['2025']
        self.assertEqual((source['concept'], source['face_check']['status'], source['face_check']['companyfacts_reading']),
                         (PRETAX, 'replaced', 418.1e6))

    def test_a_figure_that_already_is_the_statements_line_stands(self):
        lines = self.lines(410.6e6)
        history._check_income_lines(lines, [ENTRY], {NEW: lamb_weston()}, [], 2)
        self.assertEqual(lines['pretax_income']['sources']['2025']['concept'], PRETAX_OLD)

    def test_the_panel_fails_the_base_figure_and_passes_the_statements_own(self):
        for value, expected in ((418.1e6, ['pretax_on_face']), (410.6e6, [])):
            lines = self.lines(value)
            checks = data_panel.Checks('X', 'history')
            data_panel.check_second_reading(checks, [ENTRY], lines, {NEW: lamb_weston()}, {}, {})
            self.assertEqual([item['invariant'] for item in checks.result()['violations']], expected)


# ---------------------------------------------------------------------------------------------------------------------------------
# B3

CONTINUING = {'us-gaap:StatementOperatingActivitiesSegmentAxis': 'us-gaap:SegmentContinuingOperationsMember'}


def yum_later():
    """Yum's FY2016 10-K: revenue 6,440 and tax 325 (continuing operations) for fiscal 2015, Yum China a discontinued operation; the
    tax is also tagged without a member, 161, the total with the discontinued part."""
    return income([('us-gaap:Revenues', 'Total revenues'), ('us-gaap:OperatingIncomeLoss', 'Operating Profit'),
                    (PRETAX, 'Income from Continuing Operations Before Income Taxes'),
                    ('us-gaap:IncomeTaxExpenseBenefit', 'Income tax provision'),
                    ('us-gaap:IncomeLossFromDiscontinuedOperationsNetOfTax', 'Income from discontinued operations, net of tax'),
                    ('us-gaap:NetIncomeLoss', 'Net Income')],
                   [('us-gaap:Revenues', 6440e6), ('us-gaap:OperatingIncomeLoss', 1402e6), (PRETAX, 1261e6),
                    ('us-gaap:IncomeTaxExpenseBenefit', 161e6), ('us-gaap:IncomeTaxExpenseBenefit', 325e6, CONTINUING),
                    ('us-gaap:NetIncomeLoss', 1293e6)], accession=NEW, filed='2026-02-01')


def yum_earlier():
    return income([('us-gaap:Revenues', 'Total revenues'), ('us-gaap:OperatingIncomeLoss', 'Operating Profit'),
                   ('us-gaap:IncomeTaxExpenseBenefit', 'Income tax provision'), ('us-gaap:NetIncomeLoss', 'Net Income')],
                  [('us-gaap:Revenues', 13105e6), ('us-gaap:OperatingIncomeLoss', 1402e6), ('us-gaap:IncomeTaxExpenseBenefit', 489e6),
                   ('us-gaap:NetIncomeLoss', 1293e6)], accession=OLD, filed='2025-02-01')


class IncomeLinesOnTheLatestStatement(unittest.TestCase):
    """B3: Yum's FY2015 revenue (13,105) and tax (489) came from the FY2015 10-K, beside operating income and pretax income from
    the FY2016 10-K that recast the spun-off business out: 6,440, 325."""

    def test_the_tax_line_is_the_continuing_operations_cell_where_a_discontinued_operation_is_presented(self):
        self.assertEqual(history._income_value(yum_later(), 'us-gaap:IncomeTaxExpenseBenefit', PERIOD), Decimal('325000000.0'))
        self.assertEqual(history._income_value(yum_earlier(), 'us-gaap:IncomeTaxExpenseBenefit', PERIOD), Decimal('489000000.0'))

    def test_a_tax_line_from_an_earlier_filing_is_replaced_by_the_latest_statements_presentation(self):
        lines = empty_lines(income_tax_expense=(489e6, {'concept': 'us-gaap:IncomeTaxExpenseBenefit', 'accession': OLD, 'filed': '2025-02-01'}))
        history._check_income_lines(lines, [ENTRY], {OLD: yum_earlier(), NEW: yum_later()}, [], 2)
        self.assertEqual(lines['income_tax_expense']['values']['2025'], 325e6)
        self.assertEqual(lines['income_tax_expense']['sources']['2025']['face_check']['companyfacts_reading'], 489e6)

    def test_a_reading_that_is_the_latest_statements_figure_is_not_touched(self):
        lines = empty_lines(income_tax_expense=(325e6, {'concept': 'us-gaap:IncomeTaxExpenseBenefit', 'accession': NEW, 'filed': '2026-02-01'}))
        history._check_income_lines(lines, [ENTRY], {OLD: yum_earlier(), NEW: yum_later()}, [], 2)
        self.assertNotIn('companyfacts_reading', lines['income_tax_expense']['sources']['2025'].get('face_check', {}))

    def test_a_tax_line_no_reading_supplies_is_taken_from_the_statement(self):
        lines = empty_lines()
        lines['income_tax_expense']['concepts'] = ['us-gaap:IncomeTaxExpenseBenefit']
        history._check_income_lines(lines, [ENTRY], {NEW: yum_later()}, [], 2)
        self.assertEqual(lines['income_tax_expense']['values']['2025'], 325e6)
        self.assertEqual(lines['income_tax_expense']['sources']['2025']['face_check']['status'], 'face_only')

    def test_revenue_from_an_earlier_filing_than_the_statement_whose_top_line_differs_is_replaced(self):
        lines = {'revenue': {'values': {'2025': 13105e6}, 'sources': {'2025': {
            'concept': 'us-gaap:Revenues', 'accession': OLD, 'filed': '2025-02-01', 'face_check': {'status': 'on_face'}}}}}
        history._check_revenue(lines, [ENTRY], {OLD: yum_earlier(), NEW: yum_later()}, {}, [], 2)
        self.assertEqual(lines['revenue']['values']['2025'], 6440e6)

    def test_a_filing_that_tags_one_stray_fact_for_another_year_does_not_present_that_year(self):
        # Salesforce's fiscal 2018 10-K tags fiscal 2016 revenue on fiscal 2013's context.
        stray = income([('us-gaap:SalesRevenueServicesNet', 'Total revenues'), ('us-gaap:OperatingIncomeLoss', 'Income from operations'),
                        ('us-gaap:NetIncomeLoss', 'Net income')], [('us-gaap:SalesRevenueServicesNet', 6667e6)], accession=NEW)
        self.assertFalse(history.income_presents(stray, PERIOD))
        self.assertTrue(history.income_presents(yum_later(), PERIOD))
        lines = {'revenue': {'values': {'2025': 3050e6}, 'sources': {'2025': {'concept': 'us-gaap:Revenues', 'accession': OLD, 'filed': '2025-02-01',
                                                                             'face_check': {'status': 'on_face'}}}}}
        history._check_revenue(lines, [ENTRY], {NEW: stray}, {}, [], 2)
        self.assertEqual(lines['revenue']['values']['2025'], 3050e6)

    def test_the_panel_fails_a_line_that_is_not_the_latest_statements_figure_and_warns_pass(self):
        lines = empty_lines(income_tax_expense=(489e6, {'concept': 'us-gaap:IncomeTaxExpenseBenefit', 'accession': OLD, 'filed': '2025-02-01'}))
        checks = data_panel.Checks('X', 'history')
        data_panel.check_second_reading(checks, [ENTRY], lines, {OLD: yum_earlier(), NEW: yum_later()}, {}, {})
        self.assertEqual([item['invariant'] for item in checks.result()['violations']], ['latest_statement'])
        lines['income_tax_expense']['warnings'] = {'2025': [{'invariant': 'latest_statement', 'message': 'x'}]}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_second_reading(checks, [ENTRY], lines, {OLD: yum_earlier(), NEW: yum_later()}, {}, {})
        self.assertEqual(checks.result()['violations'], [])


# ---------------------------------------------------------------------------------------------------------------------------------
# B4

def molson():
    """Molson Coors FY2025: Sales 13,040.3, Excise taxes (1,899.5), Net sales 11,140.8; the gross line is tagged with the
    revenue concept, the net line with another."""
    return income([('us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax', 'Sales'), ('us-gaap:ExciseAndSalesTaxes', 'Excise taxes'),
                   ('us-gaap:RevenueFromContractWithCustomerIncludingAssessedTax', 'Net sales'),
                   ('us-gaap:CostOfGoodsAndServicesSold', 'Cost of goods sold'), ('us-gaap:GrossProfit', 'Gross profit')],
                  [('us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax', 13040.3e6), ('us-gaap:ExciseAndSalesTaxes', 1899.5e6),
                   ('us-gaap:RevenueFromContractWithCustomerIncludingAssessedTax', 11140.8e6), ('us-gaap:CostOfGoodsAndServicesSold', 6866.2e6),
                   ('us-gaap:GrossProfit', 4274.6e6)], accession=NEW, filed='2026-02-01')


def casino(net=254.74e6):
    return income([('us-gaap:CasinoRevenue', 'Casino'), ('us-gaap:Revenues', 'Gross operating revenues'),
                   ('us-gaap:PromotionalAllowances', 'Less: Promotional allowances'), ('us-gaap:SalesRevenueNet', 'Net operating revenues'),
                   ('us-gaap:CostsAndExpenses', 'Total operating expenses')],
                  [('us-gaap:CasinoRevenue', 200.292e6), ('us-gaap:Revenues', 296.27e6), ('us-gaap:PromotionalAllowances', 41.53e6),
                   ('us-gaap:SalesRevenueNet', net), ('us-gaap:CostsAndExpenses', 229.749e6)], accession=NEW, filed='2026-02-01')


class RevenueIsTheStatementsTotal(unittest.TestCase):
    """B4: Molson Coors' revenue was the gross 'Sales' line, 13,040.3, where the statement's revenue is 11,140.8 after excise
    taxes; Caesars' 2012 revenue was 296.3 of gross revenues where its net revenues are 254.7."""

    def test_the_net_line_the_gross_line_less_the_deductions_ties_to_is_the_statements_revenue(self):
        top = history.face_top_line(molson(), PERIOD)
        self.assertEqual(top['value'], 11140.8e6)
        self.assertEqual(top['gross_values'], [13040.3e6])
        self.assertIn("'Sales' (13,040,300,000) less 'Excise taxes'", top['basis'])
        self.assertEqual(history.face_top_line(casino(), PERIOD)['value'], 254.74e6)

    def test_a_layout_whose_figures_do_not_tie_is_not_read_as_a_net_line(self):
        self.assertIsNone(history._net_of_deductions(casino(net=270e6), sorted(casino(net=270e6)['statements']['income']['lines'],
                                                                              key=lambda line: line['position']), PERIOD))

    def test_a_gross_reading_is_replaced_by_the_net_total_even_where_it_is_a_line_the_statement_presents(self):
        lines = {'revenue': {'values': {'2025': 13040.3e6}, 'sources': {'2025': {
            'concept': 'us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax', 'accession': NEW, 'filed': '2026-02-01',
            'face_check': {'status': 'on_face'}}}}}
        history._check_revenue(lines, [ENTRY], {NEW: molson()}, {}, [], 2)
        self.assertEqual(lines['revenue']['values']['2025'], 11140.8e6)
        self.assertEqual(lines['revenue']['sources']['2025']['face_check']['companyfacts_reading'], 13040.3e6)

    def test_a_reading_that_is_the_net_total_stands(self):
        lines = {'revenue': {'values': {'2025': 11140.8e6}, 'sources': {'2025': {
            'concept': 'us-gaap:RevenueFromContractWithCustomerIncludingAssessedTax', 'accession': NEW, 'filed': '2026-02-01'}}}}
        history._check_revenue(lines, [ENTRY], {NEW: molson()}, {}, [], 2)
        self.assertEqual(lines['revenue']['values']['2025'], 11140.8e6)

    def test_the_panel_fails_the_gross_figure_and_passes_the_net(self):
        for value, expected in ((13040.3e6, ['revenue_total']), (11140.8e6, [])):
            lines = {'revenue': {'values': {'2025': value}, 'sources': {'2025': {'accession': NEW}}}}
            checks = data_panel.Checks('X', 'history')
            data_panel.check_second_reading(checks, [ENTRY], lines, {NEW: molson()}, {}, {})
            self.assertEqual([item['invariant'] for item in checks.result()['violations']], expected)

    def test_a_restatement_moving_revenue_by_a_gross_to_net_change_is_confirmed_by_the_statement(self):
        # TAP FY2010: net sales 3,254m in one 10-K, 4,703m (gross) in the next; the statement's net line decides, so the year is carried.
        lines = {'revenue': {'values': {'2025': 4703.1e6}, 'sources': {'2025': {'accession': NEW, 'filed': '2026-02-01',
                                                                               'face_check': {'status': 'replaced'}}}}}
        restatements = [{'line': 'revenue', 'fiscal_year': 2025, 'kind': 'restatement', 'first_reported': {'value': 3254.4e6, 'accession': OLD, 'concept': 'x'},
                         'latest': {'value': 4703.1e6, 'accession': NEW, 'concept': 'x'}}]
        gaps = []
        history._check_restatements(lines, restatements, {}, [], gaps)
        self.assertEqual(gaps, [])
        self.assertIn('2025', lines['revenue']['values'])


# ---------------------------------------------------------------------------------------------------------------------------------
# B5

RELATED = 'us-gaap:RelatedPartyTransactionsByRelatedPartyAxis'


def banzai(third=True):
    """Banzai FY2022: convertible notes by related party, non-related party and a named lender (CP BF): 7,191,868."""
    lines = debt_lines(('us-gaap:ConvertibleDebtCurrent', LIABCUR, 'Convertible notes'), ('us-gaap:NotesPayableCurrent', LIABCUR, 'Notes payable'))
    members = {RELATED: {'us-gaap:RelatedPartyMember', 'us-gaap:NonrelatedPartyMember'} | ({'ext:CPBFLendingLLCMember'} if third else set())}
    facts = [('us-gaap:ConvertibleDebtCurrent', D, 3506508, {RELATED: 'us-gaap:RelatedPartyMember'}),
             ('us-gaap:ConvertibleDebtCurrent', D, 1408826, {RELATED: 'us-gaap:NonrelatedPartyMember'}),
             ('us-gaap:NotesPayableCurrent', D, 6494051, {RELATED: 'us-gaap:NonrelatedPartyMember'}),
             ('us-gaap:NotesPayableCurrent', D, 0, {RELATED: 'us-gaap:RelatedPartyMember'})]
    if third:
        facts.append(('us-gaap:ConvertibleDebtCurrent', D, 2276534, {RELATED: 'ext:CPBFLendingLLCMember'}))
    return balance(lines, facts, members=members)


class ReverseMergerShell(unittest.TestCase):
    """B5: PARA's FY2022 debt came from the SPAC's own filing (1.1m) because the successor's (13.7m) could not be read: a third
    member beside the related and non-related parties; its FY2021 'noncontrolling interest' was the SPAC's redeemable Class A stock."""

    def test_a_status_partition_with_a_third_named_member_is_read_as_the_line(self):
        record = history.face_debt(banzai(), D, leases=False)
        self.assertEqual((record['status'], record['value']), ('read', 3506508 + 1408826 + 2276534 + 6494051))

    def test_the_status_members_alone_are_still_read_and_a_lone_named_member_is_not_the_line(self):
        self.assertEqual(history.face_debt(banzai(third=False), D, leases=False)['value'], 3506508 + 1408826 + 6494051 - 0 + 0 - 0)
        statement = balance(debt_lines(('us-gaap:ConvertibleDebtCurrent', LIABCUR, 'Convertible notes')),
                            [('us-gaap:ConvertibleDebtCurrent', D, 5, {RELATED: 'us-gaap:RelatedPartyMember'}),
                             ('us-gaap:ConvertibleDebtCurrent', D, 7, {RELATED: 'ext:CPBFLendingLLCMember'})],
                            members={RELATED: {'us-gaap:RelatedPartyMember', 'ext:CPBFLendingLLCMember'}})
        self.assertNotEqual(history.face_debt(statement, D, leases=False)['status'], 'read')

    def test_a_balance_sheet_that_replaced_the_dates_figures_is_a_changed_basis(self):
        latest = balance([], [('us-gaap:Assets', D, 50e6, None, None, 'USD', 0)], accession=NEW, filed='2026-02-01')
        shell = balance([], [], accession=OLD, filed='2025-02-01')
        same = balance([], [], accession=OLD, filed='2025-02-01')
        self.assertTrue(history._basis_changed(latest, shell, D))
        self.assertFalse(history._basis_changed(same, shell, D))

    def test_an_earlier_filing_is_not_the_fallback_when_the_later_one_replaced_its_figures(self):
        latest = balance([], [('us-gaap:Assets', D, 50e6, None, None, 'USD', 0)], accession=NEW, filed='2026-02-01')
        shell = balance(debt_lines(('us-gaap:LongTermDebtNoncurrent', LIAB, 'Long-term debt')), [('us-gaap:LongTermDebtNoncurrent', D, 1.1e6, None)],
                        accession=OLD, filed='2025-02-01')
        unreadable = {'status': 'gap', 'value': None, 'filing': NEW, 'reason': 'cannot be read'}
        record = history._earlier_if_unreadable(unreadable, {NEW: latest, OLD: shell}, D, lambda other: history.face_debt(other, D, leases=False))
        self.assertEqual(record['status'], 'gap')
        self.assertEqual(record['reporting_basis_changed'], OLD)
        agreeing = balance(debt_lines(('us-gaap:LongTermDebtNoncurrent', LIAB, 'Long-term debt')), [('us-gaap:LongTermDebtNoncurrent', D, 1.1e6, None)],
                           accession=NEW, filed='2026-02-01')
        record = history._earlier_if_unreadable(unreadable, {NEW: agreeing, OLD: shell}, D, lambda other: history.face_debt(other, D, leases=False))
        self.assertEqual((record['status'], record['value']), ('read', 1.1e6))

    def test_a_spacs_redeemable_class_a_stock_is_not_a_noncontrolling_interest(self):
        statement = balance([], [('us-gaap:RedeemableNoncontrollingInterestEquityCommonCarryingAmount', D, 230e6, None)],
                            equity_lines=[('us-gaap:RedeemableNoncontrollingInterestEquityCommonCarryingAmount', EQ, None,
                                           'Class A common stock subject to possible redemption, 23,000,000 shares at $10.00')])
        self.assertEqual(history.face_noncontrolling(statement, D)['lines'], [])
        statement = balance([], [('us-gaap:RedeemableNoncontrollingInterestEquityCarryingAmount', D, 40e6, None)],
                            equity_lines=[('us-gaap:RedeemableNoncontrollingInterestEquityCarryingAmount', EQ, None, 'Redeemable noncontrolling interest')])
        self.assertEqual(history.face_noncontrolling(statement, D)['value'], 40e6)

    def test_the_panel_fails_a_balance_line_read_from_the_filing_the_later_one_replaced(self):
        latest = balance([], [('us-gaap:Assets', D, 50e6, None, None, 'USD', 0)], accession=NEW, filed='2026-02-01')
        shell = balance([], [], accession=OLD, filed='2025-02-01')
        lines = {'total_debt': {'values': {'2025': 1.1e6}, 'sources': {'2025': {'filing': OLD, 'accession': OLD}}}}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_second_reading(checks, [ENTRY], lines, {NEW: latest, OLD: shell}, {}, {})
        self.assertIn('same_entity', [item['invariant'] for item in checks.result()['violations']])
        lines['total_debt']['warnings'] = {'2025': [{'invariant': 'recast_basis', 'message': 'x'}]}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_second_reading(checks, [ENTRY], lines, {NEW: latest, OLD: shell}, {}, {})
        self.assertNotIn('same_entity', [item['invariant'] for item in checks.result()['violations']])

    def test_years_before_the_change_of_reporting_entity_warn_on_the_balance_lines(self):
        later = balance([], [('us-gaap:Assets', D, 50e6, None, None, 'USD', 0)], accession=NEW, filed='2026-02-01')
        earlier = balance([], [], accession=OLD, filed='2025-02-01')
        calendar = [{'fiscal_year': 2024, 'start': '2024-01-01', 'end': P}, {'fiscal_year': 2025, 'start': START, 'end': D}]
        lines = {name: {'values': {'2024': 1.0}, 'sources': {'2024': {}}} for name in ('equity',) + history.RECAST_BALANCE_LINES}
        history._check_recast_dates(lines, calendar, {NEW: later, OLD: earlier})
        self.assertEqual(sorted(lines['total_debt']['warnings']), ['2024'])
        self.assertEqual(lines['total_debt']['warnings']['2024'][0]['invariant'], 'recast_basis')
        same = {name: {'values': {'2024': 1.0}, 'sources': {'2024': {}}} for name in ('equity',) + history.RECAST_BALANCE_LINES}
        history._check_recast_dates(same, calendar, {NEW: earlier, OLD: earlier})
        self.assertNotIn('warnings', same['total_debt'])


# ---------------------------------------------------------------------------------------------------------------------------------
# B6

def vintages(concept, pairs, unit='shares'):
    """gaap rows of one concept: pairs of (period start, end, [(filed, value), ...])."""
    rows = []
    for start, end, versions in pairs:
        for filed, value in versions:
            rows.append(dict({'accn': 'a' + filed, 'filed': filed, 'form': '10-K', 'fp': 'FY', 'fy': int(end[:4]), 'end': end, 'val': value},
                             **({'start': start} if start else {})))
    return {concept: {'units': {unit: rows}}}


class StockSplitsAreStockSplits(unittest.TestCase):
    """B6: SiriusXM's merger recasts (0.093) and American's reverse-merger recast (1.9922) were applied as stock splits; two
    five-for-four splits of HEICO a few months apart were taken for one."""

    def test_the_ratios_of_a_split_are_exact_and_the_ratios_of_a_recast_are_not(self):
        self.assertEqual(history.exact_split_ratio(2.0), 2.0)
        self.assertEqual(history.exact_split_ratio(1.5625), 1.5625)
        self.assertAlmostEqual(history.exact_split_ratio(0.05), 0.05)
        self.assertIsNone(history.exact_split_ratio(1.9922))
        self.assertIsNone(history.exact_split_ratio(0.0930))
        self.assertIsNone(history.exact_split_ratio(2.853))
        # a rounded count: 79,000 shown for 1,578,814 under a 1-for-20 split
        self.assertAlmostEqual(history.exact_split_ratio(79000 / 1578814, 1578814, 79000), 0.05)

    def test_two_splits_of_one_ratio_months_apart_are_two_events(self):
        gaap = vintages('CommonStockSharesOutstanding', [
            (None, '2016-10-31', [('2016-12-15', 26972e3), ('2017-03-02', 26972e3), ('2017-05-25', 33715e3), ('2017-12-21', 33715e3)]),
            (None, '2017-10-31', [('2017-12-21', 33777e3), ('2018-03-01', 42221e3), ('2018-08-31', 52776e3)]),
            (None, '2018-04-30', [('2018-05-31', 42221e3), ('2018-08-31', 52776e3)])])
        self.assertEqual(history._split_events(gaap), [('2017-05-25', 1.25), ('2018-03-01', 1.25), ('2018-08-31', 1.25)])

    def test_a_period_shown_once_a_year_only_confirms_a_split_an_earlier_date_holds(self):
        gaap = {**vintages('CommonStockSharesOutstanding', [(None, '2016-10-31', [('2017-03-02', 100e6), ('2017-05-25', 125e6)])]),
                **vintages('WeightedAverageNumberOfDilutedSharesOutstanding', [('2015-11-01', '2016-10-31', [('2016-12-15', 100e6), ('2017-12-21', 125e6)])])}
        self.assertEqual(history._split_events(gaap), [('2017-05-25', 1.25)])

    def test_a_restatement_that_is_no_split_ratio_is_a_recast_and_not_a_split(self):
        gaap = vintages('WeightedAverageNumberOfDilutedSharesOutstanding', [
            ('2012-01-01', '2012-12-31', [('2013-03-01', 125231e3), ('2014-04-24', 249490e3)]),     # 1.9922: a reverse merger's exchange ratio
            ('2011-01-01', '2011-12-31', [('2012-03-01', 4143e6), ('2024-10-31', 385e6)])])           # 0.093
        self.assertEqual(history._split_events(gaap), [])
        self.assertEqual([date for date, _ in history.recast_events(gaap)], ['2014-04-24', '2024-10-31'][:1] + ['2024-10-31'])

    def test_a_reading_filed_before_a_recast_warns_and_one_filed_after_does_not(self):
        lines = {name: {'values': {'2021': 4143e6, '2022': 368e6}, 'sources': {'2021': {'filed': '2024-02-01'}, '2022': {'filed': '2025-01-30'}}}
                 for name in ('shares_outstanding', 'diluted_shares', 'diluted_eps')}
        history._check_share_basis(lines, [], [('2024-10-31', 0.0927)])
        self.assertEqual(lines['diluted_shares']['warnings']['2021'][0]['invariant'], 'share_basis')
        self.assertNotIn('2022', lines['diluted_shares']['warnings'])
        self.assertIn('not a stock split\'s ratio', lines['diluted_shares']['warnings']['2021'][0]['message'])

    def test_a_prior_year_quarters_weighted_shares_alone_are_no_recast_of_the_annual_lines(self):
        # Tyson's 10-Qs of 2024 show two prior-year quarters at 0.80 of the first report; its annual counts stand.
        gaap = vintages('WeightedAverageNumberOfDilutedSharesOutstanding', [
            ('2023-01-01', '2023-03-31', [('2023-05-08', 354e6), ('2024-05-06', 284e6)]),
            ('2023-01-01', '2023-06-30', [('2023-08-10', 355e6), ('2024-08-05', 285e6)])])
        self.assertEqual(history.recast_events(gaap), [])
        annual = vintages('WeightedAverageNumberOfDilutedSharesOutstanding', [('2022-01-01', '2022-12-31', [('2023-03-01', 354e6), ('2024-10-31', 284e6)])])
        self.assertEqual([date for date, _ in history.recast_events(annual)], ['2024-10-31'])

    def test_the_panel_fails_a_record_that_misses_a_split_and_passes_one_that_holds_it(self):
        gaap = vintages('CommonStockSharesOutstanding', [(None, '2016-10-31', [('2017-03-02', 100e6), ('2017-05-25', 125e6)])])
        checks = data_panel.Checks('X', 'history')
        data_panel.check_second_reading(checks, [], {}, {}, gaap, {'splits': [{'first_filed_on_new_basis': '2018-03-01', 'factor': 1.5625}]})
        self.assertEqual([item['invariant'] for item in checks.result()['violations']], ['split_missed'])
        checks = data_panel.Checks('X', 'history')
        data_panel.check_second_reading(checks, [], {}, {}, gaap, {'splits': [{'first_filed_on_new_basis': '2017-05-25', 'factor': 1.25}]})
        self.assertEqual(checks.result()['violations'], [])

    def test_the_panel_fails_a_split_that_is_no_split_and_an_unwarned_count_before_a_recast(self):
        checks = data_panel.Checks('X', 'history')
        data_panel.check_second_reading(checks, [], {}, {}, {}, {'splits': [{'first_filed_on_new_basis': '2024-10-31', 'factor': 0.0930}]})
        self.assertEqual([item['invariant'] for item in checks.result()['violations']], ['split_ratio'])
        gaap = vintages('WeightedAverageNumberOfDilutedSharesOutstanding', [('2011-01-01', '2011-12-31', [('2012-03-01', 4143e6), ('2024-10-31', 385e6)])])
        lines = {'diluted_shares': {'values': {'2021': 4143e6}, 'sources': {'2021': {'filed': '2024-02-01'}}}}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_second_reading(checks, [], lines, {}, gaap, {})
        self.assertEqual([item['invariant'] for item in checks.result()['violations']], ['split_ratio'])
        lines['diluted_shares']['warnings'] = {'2021': [{'invariant': 'share_basis', 'message': 'x'}]}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_second_reading(checks, [], lines, {}, gaap, {})
        self.assertEqual(checks.result()['violations'], [])


# ---------------------------------------------------------------------------------------------------------------------------------
# B7

def casino_count(net_label=True):
    """Caesars FY2022: 214,671,754 'issued and outstanding' and 363,016 treasury shares; the label says net of treasury shares."""
    label = ('Common stock, 215,800,650 and 214,671,754 issued and outstanding, net of treasury shares' if net_label else
             'Common stock, 215,800,650 and 214,671,754 shares issued and outstanding')
    parenthetical = [('us-gaap:CommonStockSharesIssued', EQ, None, 'Common stock, shares issued'),
                     ('us-gaap:CommonStockSharesOutstanding', EQ, None, 'Common stock, shares outstanding'),
                     ('us-gaap:TreasuryStockShares', EQ, None, 'Treasury stock, shares')]
    facts = [('us-gaap:CommonStockSharesIssued', D, 214671754, None, None, 'shares', 0),
             ('us-gaap:CommonStockSharesOutstanding', D, 214671754, None, None, 'shares', 0),
             ('us-gaap:TreasuryStockShares', D, 363016, None, None, 'shares', 0)]
    return balance([], facts, equity_lines=[('us-gaap:CommonStockValue', EQ, None, label)],
                   extra={'balance_parenthetical': (parenthetical, None, None)})


CZR_REFERENCES = {'cover': {'value': 215180664, 'date': '2023-02-16'}, 'weighted_basic': {'value': 214000000, 'accession': 'x'}}


class TreasuryNotTakenOffTwice(unittest.TestCase):
    """B7: Caesars' balance sheet says the count is net of treasury shares; the collector took the 363,016 treasury shares off it."""

    def test_a_count_the_label_says_is_net_of_treasury_shares_has_none_taken_off(self):
        counted = history.outstanding_shares({}, D, None, casino_count(), CZR_REFERENCES)
        self.assertEqual((counted['value'], counted['status']), (214671754, 'read'))
        self.assertIn('net of treasury shares', counted['basis'])
        self.assertNotIn('ambiguous_treasury', counted)

    def test_without_the_label_the_references_decide_and_say_when_they_cannot(self):
        counted = history.outstanding_shares({}, D, None, casino_count(False), CZR_REFERENCES)
        self.assertEqual(counted['status'], 'derived')
        self.assertIn('rounding of the nearest reference', counted['ambiguous_treasury'])

    def test_references_that_can_tell_leave_no_ambiguity(self):
        counted = history.outstanding_shares({}, D, None, casino_count(False), {'cover': {'value': 214308738, 'date': '2023-02-16'}})
        self.assertNotIn('ambiguous_treasury', counted)
        self.assertEqual(counted['value'], 214308738)

    def test_the_panel_fails_a_count_the_label_says_is_net_when_treasury_shares_were_taken_off(self):
        lines = {'shares_outstanding': {'values': {'2025': 214308738}, 'sources': {'2025': {
            'filing': ACC, 'derived': 'Issued less treasury shares: the outstanding tag equals the issued shares'}}}}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_second_reading(checks, [ENTRY], lines, {ACC: casino_count()}, {}, {})
        self.assertEqual([item['invariant'] for item in checks.result()['violations']], ['treasury_net'])
        checks = data_panel.Checks('X', 'history')
        data_panel.check_second_reading(checks, [ENTRY], lines, {ACC: casino_count(False)}, {}, {})
        self.assertEqual(checks.result()['violations'], [])


# ---------------------------------------------------------------------------------------------------------------------------------
# B8 and M1

def up_c_by_weighted(nci=28.4e6, classes=(('A', 40254281), ('B', 2434789))):
    """Shake Shack FY2025: Class A and Class B shares by class; one earnings per share figure for Class A, with no class member."""
    parenthetical = [('us-gaap:CommonStockSharesOutstanding', EQ, None, 'Common stock, shares outstanding')]
    facts = [('us-gaap:CommonStockSharesOutstanding', D, count, {CLASS_AXIS: f'us-gaap:CommonClass{name}Member'}, None, 'shares', 0)
             for name, count in classes]
    facts += [('us-gaap:EarningsPerShareBasic', D, 0.5, None, START, 'USD/shares', 2), ('us-gaap:MinorityInterest', D, nci, None)]
    members = {CLASS_AXIS: {f'us-gaap:CommonClass{name}Member' for name, _ in classes}}
    return balance([], facts, equity_lines=[('us-gaap:MinorityInterest', EQ, None, 'Non-controlling interests')],
                   extra={'balance_parenthetical': (parenthetical, members, {})})


SHAK_REFERENCES = {'cover': {'value': 42689070, 'date': '2026-02-20'}, 'weighted_basic': {'value': 40212000, 'accession': 'x'}}
SHAK_SENTENCE = ('The Third Amended and Restated Limited Liability Company Agreement of SSE Holdings provides that holders of LLC Interests may, '
                 'from time to time, require SSE Holdings to redeem all or a portion of their LLC Interests for newly-issued shares of Class A '
                 'common stock on a one-for-one basis.')


class PairedClassesFoundByTheWeightedShares(unittest.TestCase):
    """B8: with one earnings per share figure and no class member, every class counted as one share ('every class earns the same'),
    beside a noncontrolling interest that is the paired units' claim. M1: the sentence saying the units are exchangeable was not
    searched for, and the warning said the filing did not say so."""

    def test_the_classes_the_weighted_shares_count_are_the_earning_ones(self):
        self.assertEqual(history._earning_classes({'A': 40254281, 'B': 2434789}, {'weighted_basic': {'value': 40212000}}), ('classes', {'A'}))
        self.assertEqual(history._earning_classes({'A': 127054000, 'B': 35211000, 'C': 2280000}, {'weighted_basic': {'value': 125329000}}),
                         ('classes', {'A'}))

    def test_classes_that_all_earn_are_not_split(self):
        self.assertIsNone(history._earning_classes({'A': 100e6, 'B': 20e6}, {'weighted_basic': {'value': 119e6}}))

    def test_a_dual_class_company_whose_weighted_shares_are_near_the_sum_of_every_class_is_not_ambiguous(self):
        # Hershey-like voting and non-voting stock that both earn: the weighted average lies 3 to 6% from the year-end sum.
        self.assertIsNone(history._earning_classes({'A': 100e6, 'B': 20e6}, {'weighted_basic': {'value': 125.5e6}}))
        self.assertIsNone(history._earning_classes({'A': 100e6, 'B': 20e6}, {'weighted_basic': {'value': 114e6}}))

    def test_shares_the_filing_counts_with_common_whatever_the_classes_are_added_to_every_combination(self):
        # Molson Coors FY2025: classes A and B 181.0m, exchangeable shares 9.9m, weighted basic 199.1m: nothing is left out.
        self.assertIsNone(history._earning_classes({'A': 2.6e6, 'B': 178.4e6}, {'weighted_basic': {'value': 199.1e6}}, 9.9e6))
        self.assertEqual(history._earning_classes({'A': 2.6e6, 'B': 178.4e6}, {'weighted_basic': {'value': 199.1e6}})[0], 'ambiguous')

    def test_classes_the_weighted_shares_cannot_tell_apart_are_ambiguous(self):
        found = history._earning_classes({'A': 50e6, 'B': 50e6, 'C': 5e6}, {'weighted_basic': {'value': 78e6}})
        self.assertEqual(found[0], 'ambiguous')
        self.assertIn('cannot say which classes earn', found[1])

    def test_a_class_the_weighted_shares_leave_out_is_left_out_with_its_noncontrolling_interest_kept_and_the_search_said(self):
        counted = history.outstanding_shares({}, D, None, up_c_by_weighted(), SHAK_REFERENCES)
        self.assertEqual(counted['value'], 40254281)
        self.assertNotIn('every class earns the same', counted['basis'])
        self.assertIn('the weighted basic shares count (CommonClassAMember', counted['basis'])
        self.assertIn('was not available to search', counted['parts']['units_statement_searched'])
        self.assertTrue(counted['classes_left_out'])

    def test_the_filings_text_is_searched_when_a_class_is_left_out_and_the_class_is_counted_as_converted_on_a_find(self):
        statement = up_c_by_weighted()
        statement['_primary_text'] = lambda: '<p>Intro sentence. ' + SHAK_SENTENCE + ' Next.</p>'
        statement['_primary_document'] = 'shak-20251231.htm'
        counted = history.outstanding_shares({}, D, None, statement, SHAK_REFERENCES)
        self.assertEqual(counted['value'], 40254281 + 2434789)
        self.assertEqual(counted['units_counted_as_converted'], {'CommonClassBMember': 2434789})
        self.assertIn('the weighted basic shares count only CommonClassAMember', counted['basis'])

    def test_classes_presented_only_as_issued_are_not_set_beside_the_weighted_shares(self):
        # Molson Coors presents Class B as issued, 216.1m, with 37.7m of treasury shares still to come off: the classes' sum is not the
        # count the weighted shares can be compared with.
        parenthetical = [('us-gaap:CommonStockSharesIssued', EQ, None, 'Common stock, shares issued'),
                         ('us-gaap:TreasuryStockShares', EQ, None, 'Treasury stock, shares')]
        facts = [('us-gaap:CommonStockSharesIssued', D, 2.6e6, {CLASS_AXIS: 'us-gaap:CommonClassAMember'}, None, 'shares', -5),
                 ('us-gaap:CommonStockSharesIssued', D, 216.1e6, {CLASS_AXIS: 'us-gaap:CommonClassBMember'}, None, 'shares', -5),
                 ('us-gaap:TreasuryStockShares', D, 37.7e6, None, None, 'shares', -5), ('us-gaap:MinorityInterest', D, 360e6, None),
                 ('us-gaap:EarningsPerShareBasic', D, 5.38, None, START, 'USD/shares', 2)]
        members = {CLASS_AXIS: {'us-gaap:CommonClassAMember', 'us-gaap:CommonClassBMember'}}
        statement = balance([], facts, equity_lines=[('us-gaap:MinorityInterest', EQ, None, 'Noncontrolling interests')],
                            extra={'balance_parenthetical': (parenthetical, members, {})})
        counted = history.outstanding_shares({}, D, None, statement, {'weighted_basic': {'value': 199.1e6}, 'cover': {'value': 178.2e6, 'date': '2026-02-17'}})
        self.assertEqual(counted['value'], 2.6e6 + 216.1e6 - 37.7e6)
        self.assertNotIn('classes_ambiguous', counted)

    def test_a_text_without_the_sentence_is_searched_and_the_warning_says_so_instead_of_claiming_the_filing_is_silent(self):
        statement = up_c_by_weighted()
        statement['_primary_text'] = lambda: '<p>No units here. Class A common stock is listed.</p>'
        statement['_primary_document'] = 'shak-20251231.htm'
        counted = history.outstanding_shares({}, D, None, statement, SHAK_REFERENCES)
        self.assertEqual(counted['value'], 40254281)
        self.assertEqual(counted['parts']['units_statement_searched'],
                         'The text of shak-20251231.htm was searched for a sentence saying units can be exchanged for Class A common stock; none was found.')

    def test_the_three_phrasings_of_the_filers_are_found_and_plain_text_is_not(self):
        for sentence in (SHAK_SENTENCE,
                         'the OpCo LLC Agreement provide that each Dutch Bros OpCo Class A common unit may be redeemed or exchanged for one share Class A common stock.',
                         'for so long as the owners hold 22.5% of our Class A common stock (assuming that all outstanding common units in CWGS, LLC are '
                         'redeemed for newly-issued shares of our Class A common stock on a one-for-one basis), approval is required.'):
            self.assertTrue(research.exchangeable_units_statement(f'<p>First. {sentence} Last.</p>'), sentence[:40])
        self.assertIsNone(research.exchangeable_units_statement('<p>We redeem our notes for cash. Class A common stock is listed.</p>'))

    def test_the_noncontrolling_line_marks_the_units_claim_where_the_class_is_counted_as_converted(self):
        statement = up_c_by_weighted()
        statement['_primary_text'] = lambda: '<p>' + SHAK_SENTENCE + '</p>'
        statement['_primary_document'] = 'shak.htm'
        gaap = {**_rows('Revenues', [(K26[0], K26[1], *Y25, 20e9)]),
                **_rows('WeightedAverageNumberOfSharesOutstandingBasic', [(K26[0], K26[1], *Y25, 40212000)], unit='shares')}
        calendar, _ = history.fiscal_calendar(gaap)
        annual = history.annual_record({'cik': 2, 'facts': {'us-gaap': gaap}}, cik=2, calendar=calendar, faces={K26[0]: dict(statement, accession=K26[0])})
        shares, nci = annual['lines']['shares_outstanding'], annual['lines']['noncontrolling_interest']
        self.assertEqual(shares['values']['2025'], 42689070)
        self.assertEqual(nci['sources']['2025']['units_claim_in_share_count']['shares_counted'], {'CommonClassBMember': 2434789})
        self.assertNotIn('unit_claim', [item['invariant'] for item in (shares.get('warnings') or {}).get('2025', [])])

    def test_the_panel_fails_a_count_that_includes_a_paired_class_with_no_marker_and_passes_the_marked_one(self):
        statement = up_c_by_weighted()
        source = {'filing': ACC, 'parts': {'outstanding_CommonClassAMember': {'value': 40254281}, 'outstanding_CommonClassBMember': {'value': 2434789}},
                  'share_checks': {'weighted_basic': {'value': 40212000}}}
        lines = {'shares_outstanding': {'values': {'2025': 42689070}, 'sources': {'2025': source}},
                 'noncontrolling_interest': {'values': {'2025': 28.4e6}, 'sources': {'2025': {}}}}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_second_reading(checks, [ENTRY], lines, {ACC: statement}, {}, {})
        self.assertEqual([item['invariant'] for item in checks.result()['violations']], ['share_pairing'])
        source['parts']['units_counted_as_converted'] = {'CommonClassBMember': 2434789}
        lines['noncontrolling_interest']['sources']['2025'] = {'units_claim_in_share_count': {'value': 28.4e6}}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_second_reading(checks, [ENTRY], lines, {ACC: statement}, {}, {})
        self.assertEqual(checks.result()['violations'], [])


# ---------------------------------------------------------------------------------------------------------------------------------
# B9, M2, M3, M4, M5

def yum_ten_q(note=2146e6):
    """Yum 10-Q 2026-09-30: short-term borrowings 2,141m (net of issuance costs), long-term debt 9,459m; the note's current maturities
    at principal, 2,146m."""
    lines = debt_lines(('us-gaap:ShortTermBorrowings', LIABCUR, 'Short-term borrowings'),
                       ('us-gaap:LongTermDebtAndCapitalLeaseObligations', LIAB, 'Long-term debt'))
    return balance(lines, [('us-gaap:ShortTermBorrowings', D, 2141e6, None), ('us-gaap:LongTermDebtAndCapitalLeaseObligations', D, 9459e6, None),
                           ('us-gaap:LongTermDebtCurrent', D, note, None)])


class CurrentMaturitiesInsideTheShortTermLine(unittest.TestCase):
    """B9: Yum's peers debt added the note's 2,146m of current maturities beside the 2,141m short-term borrowings line that holds
    them (11,600m on the face, 13,746m reported)."""

    def test_a_note_amount_within_one_percent_of_a_presented_short_term_line_is_that_line(self):
        record = history.face_debt(yum_ten_q(), D, leases=True)
        self.assertEqual(record['value'], 11600e6)
        self.assertIn('within the presented short-term debt line', ' '.join(record['not_added']))

    def test_a_note_amount_that_no_presented_line_holds_is_still_added(self):
        record = history.face_debt(yum_ten_q(note=2500e6), D, leases=True)
        self.assertEqual(record['value'], 11600e6 + 2500e6)

    def test_the_panel_fails_the_peers_debt_that_adds_it_and_passes_the_face_figure(self):
        facts = [{'concept': 'us-gaap:ShortTermBorrowings', 'value': 2141e6}, {'concept': 'us-gaap:LongTermDebtAndCapitalLeaseObligations', 'value': 9459e6}]
        checks = data_panel.Checks('X', 'peers')
        added = {'concept': 'us-gaap:LongTermDebtCurrent', 'value': 2146e6, 'within_another_line': True}
        data_panel._check_peer_debt_once(checks, 'YUM', {'source': {'facts': facts + [added]}})
        self.assertEqual([item['invariant'] for item in checks.result()['violations']], ['counted_once'])
        checks = data_panel.Checks('X', 'peers')      # the same concept presented on the balance sheet is a line of its own
        data_panel._check_peer_debt_once(checks, 'SHW', {'source': {'facts': facts + [dict(added, within_another_line=False)]}})
        self.assertEqual(checks.result()['violations'], [])
        checks = data_panel.Checks('X', 'peers')
        data_panel._check_peer_debt_once(checks, 'YUM', {'source': {'facts': facts}})
        self.assertEqual(checks.result()['violations'], [])


class ExchangeableSharesByClass(unittest.TestCase):
    """M2: Molson Coors tags its exchangeable shares outstanding by class of stock (Class A 2.7m, Class B 7.2m), so a reader of
    undimensioned cells saw none."""

    def test_exchangeable_classes_tagged_by_member_are_read(self):
        parenthetical = [('ext:ExchangeableStockSharesOutstanding', EQ, None, 'Exchangeable stock, shares outstanding')]
        facts = [('ext:ExchangeableStockSharesOutstanding', D, 2.7e6, {CLASS_AXIS: 'ext:ClassExchangeableSharesMember'}, None, 'shares', -5),
                 ('ext:ExchangeableStockSharesOutstanding', D, 7.2e6, {CLASS_AXIS: 'ext:ClassBExchangeableSharesMember'}, None, 'shares', -5)]
        statement = balance([], facts, extra={'balance_parenthetical': (parenthetical, {CLASS_AXIS: {'ext:ClassExchangeableSharesMember',
                                                                                                    'ext:ClassBExchangeableSharesMember'}}, {})})
        found = history.exchangeable_shares(statement, D)
        self.assertEqual(sum(value for _, value in found), Decimal('9900000.0'))
        self.assertEqual(len(found), 2)

    def test_the_panel_fails_a_count_that_leaves_them_out_without_a_reason_and_passes_one_that_adds_them(self):
        parenthetical = [('ext:ExchangeableStockSharesOutstanding', EQ, None, 'Exchangeable stock, shares outstanding')]
        facts = [('ext:ExchangeableStockSharesOutstanding', D, 2.7e6, {CLASS_AXIS: 'ext:ClassExchangeableSharesMember'}, None, 'shares', -5)]
        statement = balance([], facts, extra={'balance_parenthetical': (parenthetical, {CLASS_AXIS: {'ext:ClassExchangeableSharesMember'}}, {})})
        lines = {'shares_outstanding': {'values': {'2025': 181.0e6}, 'sources': {'2025': {'filing': ACC, 'parts': {}}}}}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_self_consistency(checks, [ENTRY], lines, {ACC: statement}, {})
        self.assertIn('share_class', [item['invariant'] for item in checks.result()['violations']])
        lines['shares_outstanding']['sources']['2025']['parts'] = {'exchangeable_ExchangeableStockSharesOutstanding': {}}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_self_consistency(checks, [ENTRY], lines, {ACC: statement}, {})
        self.assertNotIn('share_class', [item['invariant'] for item in checks.result()['violations']])

    def test_a_voting_only_special_class_is_not_counted(self):
        parenthetical = [('ext:ExchangeableStockSharesOutstanding', EQ, None, 'Exchangeable stock, shares outstanding')]
        facts = [('ext:ExchangeableStockSharesOutstanding', D, 1, {CLASS_AXIS: 'ext:SpecialVotingStockMember'}, None, 'shares', 0)]
        statement = balance([], facts, extra={'balance_parenthetical': (parenthetical, {CLASS_AXIS: {'ext:SpecialVotingStockMember'}}, {})})
        self.assertEqual(history.exchangeable_shares(statement, D), [])


class InstrumentsAreNotCaptiveArms(unittest.TestCase):
    """M3: American's 'Fuel financing' (a member of the debt-instrument axis) was called the debt of a finance arm."""

    def record(self, axis, member):
        return {'value': 914e6, 'lines': [{'concept': 'us-gaap:ShortTermBankLoansAndNotesPayable', 'value': 914e6,
                                           'members': {'axis': axis, 'members': {member: 914e6}, 'kind': 'single'}}]}

    def test_a_member_of_the_debt_instrument_axis_is_an_instrument(self):
        self.assertIsNone(history.captive_finance_debt(self.record('us-gaap:DebtInstrumentAxis', 'ext:FuelFinancingArrangementMember')))

    def test_a_finance_arm_on_a_segment_axis_still_is_one(self):
        found = history.captive_finance_debt(self.record('us-gaap:StatementBusinessSegmentsAxis', 'ext:FordCreditMember'))
        self.assertEqual(found['value'], 914e6)

    def test_a_member_named_for_an_arrangement_is_not_an_entity_on_any_axis(self):
        self.assertIsNone(history.captive_finance_debt(self.record('us-gaap:ConsolidationItemsAxis', 'ext:CreditAgreementMember')))


class LeaseTotalsFromParts(unittest.TestCase):
    """M4: Wendy's presents the current and noncurrent operating lease liabilities and no total: the total is their sum (7 line-years)."""

    def lines(self):
        part = {'concept': 'us-gaap:OperatingLeaseLiabilityCurrent', 'accession': ACC, 'filed': '2026-02-01', 'form': '10-K', 'filing_url': 'u'}
        return {'operating_lease_liability': {'values': {}, 'sources': {}},
                'operating_lease_current': {'values': {'2025': 51119e3}, 'sources': {'2025': part}},
                'operating_lease_noncurrent': {'values': {'2025': 660257e3}, 'sources': {'2025': dict(part, concept='us-gaap:OperatingLeaseLiabilityNoncurrent')}},
                'finance_lease_liability': {'values': {}, 'sources': {}}, 'finance_lease_current': {'values': {}, 'sources': {}},
                'finance_lease_noncurrent': {'values': {}, 'sources': {}},
                **{name: {'values': {}, 'sources': {}} for name in ('cash', 'cash_and_current_investments', 'cash_and_short_term_investments',
                                                                  'securities_current', 'assets', 'liabilities', 'equity_including_noncontrolling',
                                                                  'noncontrolling_interest')}}

    def test_the_total_is_the_sum_of_the_two_parts_the_balance_sheet_presents(self):
        lines = self.lines()
        history._check_totals(lines, [ENTRY])
        self.assertEqual(lines['operating_lease_liability']['values']['2025'], 711376e3)
        self.assertIn('operating_lease_current + operating_lease_noncurrent', lines['operating_lease_liability']['sources']['2025']['derived'])

    def test_one_part_alone_gives_no_total(self):
        lines = self.lines()
        lines['operating_lease_noncurrent']['values'] = {}
        history._check_totals(lines, [ENTRY])
        self.assertEqual(lines['operating_lease_liability']['values'], {})


class LiabilitiesNestedUnderEquity(unittest.TestCase):
    """m7: Shake Shack's presentation hangs its noncurrent liabilities under the stockholders' equity abstract; a line laid out between
    total assets and total liabilities is a liability, so its long-term debt is read."""

    def test_a_debt_line_between_total_assets_and_total_liabilities_is_a_liability_whatever_it_hangs_from(self):
        lines = [('us-gaap:LiabilitiesCurrent', EQ, 'totalLabel', 'Total current liabilities'), ('us-gaap:LongTermDebt', EQ, None, 'Long-term debt')]
        statement = balance(lines, [('us-gaap:LiabilitiesCurrent', D, 50e6, None), ('us-gaap:LongTermDebt', D, 247731e3, None)])
        record = history.face_debt(statement, D, leases=False)
        self.assertEqual((record['status'], record['value']), ('read', 247731e3))


class RevenueCarriedAsTheNetTotalIsNotARestatement(unittest.TestCase):
    """m5: a later filing's gross revenue line (Molson Coors 2010: 4,703m for 3,254m of net sales) moved no balance sheet: the history
    carries the net total, which the earlier filing gave."""

    def test_no_basis_mix_where_the_carried_revenue_is_the_first_reported_figure(self):
        item = {'line': 'revenue', 'fiscal_year': 2025, 'kind': 'restatement', 'value_used': 4703.1e6,
                'first_reported': {'value': 3254.4e6, 'accession': OLD, 'filed': '2025-02-01'}, 'latest': {'value': 4703.1e6, 'accession': NEW, 'filed': '2026-02-01'},
                'versions': [{'value': 3254.4e6, 'accession': OLD, 'filed': '2025-02-01'}, {'value': 4703.1e6, 'accession': NEW, 'filed': '2026-02-01'}]}
        lines = {'goodwill': {'kind': 'instant', 'values': {'2025': 1e9}, 'sources': {'2025': {'accession': OLD, 'filed': '2025-02-01'}}},
                 'revenue': {'kind': 'duration', 'values': {'2025': 3254.4e6}, 'sources': {'2025': {'accession': NEW, 'filed': '2026-02-01'}}}}
        history._check_basis_mix(lines, [{'fiscal_year': 2025}], {}, [item])
        self.assertNotIn('warnings', lines['goodwill'])
        lines['revenue']['values']['2025'] = 4703.1e6      # a history that did carry the later figure did restate it
        history._check_basis_mix(lines, [{'fiscal_year': 2025}], {}, [item])
        self.assertEqual(lines['goodwill']['warnings']['2025'][0]['invariant'], 'basis_mix')


class RedeemablePreferredInTemporaryEquity(unittest.TestCase):
    """m4: News Corp's FY2013 'Redeemable preferred stock', 20m under us-gaap:TemporaryEquityRedemptionValue, was left out of its
    preferred stock."""

    def test_a_temporary_equity_line_labelled_redeemable_preferred_stock_is_preferred_stock(self):
        statement = balance([('us-gaap:TemporaryEquityRedemptionValue', LIAB, None, 'Redeemable preferred stock')],
                            [('us-gaap:TemporaryEquityRedemptionValue', D, 20e6, None)])
        record = history.face_preferred(statement, D)
        self.assertEqual((record['status'], record['value']), ('read', 20e6))

    def test_a_redeemable_noncontrolling_line_or_a_share_count_is_not(self):
        statement = balance([('us-gaap:TemporaryEquityRedemptionValue', LIAB, None, 'Redeemable noncontrolling interest')],
                            [('us-gaap:TemporaryEquityRedemptionValue', D, 20e6, None)])
        self.assertEqual(history.face_preferred(statement, D)['value'], 0)


class RecastEquityWarnsOnTheDatesLines(unittest.TestCase):
    """M5: SiriusXM's FY2021 equity (9,569m) came from a later 10-K's recast equity statement beside debt, cash and shares from the old
    registrant's own 10-K; the collector's lines carried no warning."""

    def lines(self, value, before):
        names = ('equity', 'assets') + history.RECAST_BALANCE_LINES
        lines = {name: {'values': {'2025': 8e9}, 'sources': {'2025': {}}} for name in names}
        lines['equity'] = {'values': {'2025': value}, 'sources': {'2025': {'filing': NEW, 'restates_earlier_face': {'value': before, 'filing': OLD}}}}
        return lines

    def test_an_equity_far_from_the_balance_sheets_warns_on_equity_and_the_dates_other_lines(self):
        lines = self.lines(9569e6, -2625e6)
        history._check_recast_dates(lines, [ENTRY], None)
        for name in ('equity',) + history.RECAST_BALANCE_LINES:
            self.assertEqual(lines[name]['warnings']['2025'][0]['invariant'], 'recast_basis', name)

    def test_a_restatement_of_a_few_percent_of_assets_is_not_a_recast(self):
        lines = self.lines(-284e6, -300e6)
        history._check_recast_dates(lines, [ENTRY], None)
        self.assertNotIn('warnings', lines['equity'])

    def test_a_retrospective_accounting_change_that_crosses_zero_is_not_a_recast_either(self):
        # American's 2016 equity: 3,785m as first reported, -284m after the revenue standard (8% of 51bn of assets).
        lines = self.lines(-284e6, 3785e6)
        lines['assets']['values']['2025'] = 51.3e9
        history._check_recast_dates(lines, [ENTRY], None)
        self.assertNotIn('warnings', lines['equity'])


SHELL_TRUE = '<ix:nonNumeric contextRef="c0" format="ixt:fixed-true" name="dei:EntityShellCompany">&#9746;</ix:nonNumeric>'
SHELL_BOX = '<ix:nonNumeric name="dei:EntityShellCompany" contextRef="c0" format="ixt-sec:boolballotbox">&#9744;</ix:nonNumeric>'
SHELL_FALSE = '<ix:nonNumeric id="F_1" contextRef="c0" name="dei:EntityShellCompany" format="ixt:fixed-false">false</ix:nonNumeric>'


class ScopeShapes(unittest.TestCase):
    """Owner decision, 30 November 2026: SPAC-born registrants, merger successors and Up-C structures are refused by the scope gate, each from
    what the company files and reports (never SIC or a ticker list), with the signals listed."""

    def gaap(self, **instants):
        rows = {}
        for concept, versions in instants.items():
            rows.update(_rows(concept, [(f'0000000003-25-{i:06d}', filed, None, day, value) for i, (filed, day, value) in enumerate(versions)]))
        rows.update(_rows('Revenues', [(K26[0], K26[1], *Y25, 10e9)]))
        rows.update(_rows('CommonStockSharesOutstanding', [(K26[0], K26[1], None, D, 280e6)], unit='shares'))
        return rows

    def operating(self, **extra):
        return self.gaap(Liabilities=[(K26[1], D, 12e9)], Assets=[(K26[1], D, 60e9)], AssetsCurrent=[(K26[1], D, 5e9)],
                         StockholdersEquity=[(K26[1], D, 48e9)], **extra)

    def scope(self, gaap, **kwargs):
        return history.filer_scope(gaap, forms=['10-K'], **kwargs)

    def test_the_cover_tag_is_read_in_the_three_ways_filers_tag_it(self):
        self.assertTrue(history.shell_company_flag('<p>x</p>' + SHELL_TRUE))
        self.assertFalse(history.shell_company_flag(SHELL_BOX))
        self.assertFalse(history.shell_company_flag(SHELL_FALSE))
        self.assertIsNone(history.shell_company_flag('<p>no cover tag</p>'))
        # IQVIA's cover: the box printed for 'No' is checked, and the format says the value is false.
        self.assertFalse(history.shell_company_flag('<ix:nonNumeric contextRef="c" format="ixt:booleanfalse" name="dei:EntityShellCompany" id="x">&#9746;</ix:nonNumeric>'))
        self.assertTrue(history.shell_company_flag('<ix:nonNumeric name="dei:EntityShellCompany" format="ixt-sec:boolballotbox">\u2612</ix:nonNumeric>'))

    def test_an_ordinary_operating_company_is_supported_with_no_signal(self):
        found = self.scope(self.operating())
        self.assertEqual((found['supported'], found['category']), (True, 'operating'))
        self.assertEqual(self.scope(self.operating(), shapes={'shell_covers': [], 'units_statement': None})['category'], 'operating')

    def test_a_shell_company_cover_refuses_a_spac_born_registrant_and_says_why(self):
        found = self.scope(self.operating(), shapes={'shell_covers': ['2022-03-31']})
        self.assertEqual((found['supported'], found['category']), (False, 'spac_born'))
        self.assertIn('says it is a shell company', found['reasons'][0])
        self.assertEqual(found['evidence']['filings']['shell_covers'], ['2022-03-31'])

    def test_a_trust_account_of_half_the_assets_refuses_it_with_no_filing_read(self):
        found = self.scope(self.gaap(Liabilities=[(K26[1], D, 9e6)], Assets=[(K26[1], D, 232e6)], AssetsHeldInTrustNoncurrent=[(K26[1], D, 230e6)],
                                     StockholdersEquity=[(K26[1], D, -9e6)]))
        self.assertEqual((found['supported'], found['category']), (False, 'spac_born'))
        self.assertEqual(found['evidence']['company_facts']['trust'], [D])

    def test_a_small_trust_balance_is_not_a_blank_check_company(self):
        found = self.scope(self.operating(AssetsHeldInTrustNoncurrent=[(K26[1], D, 1e9)]))
        self.assertEqual(found['category'], 'operating')

    def test_total_assets_and_equity_a_later_10k_gives_far_from_an_earlier_ones_refuse_a_merger_successor(self):
        gaap = self.gaap(Liabilities=[(K26[1], D, 12e9)], Assets=[('2025-02-20', D, 10e9), (K26[1], D, 60e9)], AssetsCurrent=[(K26[1], D, 5e9)],
                         StockholdersEquity=[('2025-02-20', D, -2e9), (K26[1], D, 48e9)])
        found = self.scope(gaap)
        self.assertEqual((found['supported'], found['category']), (False, 'merger_successor'))
        self.assertIn('total assets', found['reasons'][0])
        self.assertIn('its equity', found['reasons'][0])

    def test_total_assets_restated_alone_is_a_presentation_change_not_a_merger(self):
        # Coinbase's 2023 10-K took customer custodial funds off its balance sheet: assets 207bn to 15bn, equity as it was.
        gaap = self.gaap(Liabilities=[(K26[1], D, 12e9)], Assets=[('2025-02-20', D, 60e9), (K26[1], D, 10e9)], AssetsCurrent=[(K26[1], D, 5e9)],
                         StockholdersEquity=[('2025-02-20', D, 5e9), (K26[1], D, 5e9)])
        self.assertEqual(self.scope(gaap)['category'], 'operating')

    def test_a_restatement_of_a_few_percent_is_not_a_change_of_reporting_entity(self):
        gaap = self.gaap(Liabilities=[(K26[1], D, 12e9)], Assets=[('2025-02-20', D, 58e9), (K26[1], D, 60e9)], AssetsCurrent=[(K26[1], D, 5e9)],
                         StockholdersEquity=[(K26[1], D, 48e9)])
        self.assertEqual(self.scope(gaap)['category'], 'operating')

    def test_an_annual_share_recast_at_an_exchange_ratio_or_a_predecessor_registrant_refuses_a_merger_successor(self):
        gaap = {**self.operating(), **vintages('WeightedAverageNumberOfDilutedSharesOutstanding',
                                               [('2012-01-01', '2012-12-31', [('2013-03-01', 125231e3), ('2014-04-24', 249490e3)])])}
        found = self.scope(gaap)
        self.assertEqual(found['category'], 'merger_successor')
        self.assertIn('exchange ratio', found['reasons'][0])
        found = self.scope(self.operating(), shapes={'predecessors': [1288776]})
        self.assertEqual(found['category'], 'merger_successor')
        self.assertIn('CIK 1288776', found['reasons'][0])

    def test_a_stock_split_is_not_a_merger(self):
        gaap = {**self.operating(), **vintages('CommonStockSharesOutstanding', [(None, '2024-12-31', [('2025-03-01', 100e6), ('2025-08-01', 200e6)])])}
        self.assertEqual(self.scope(gaap)['category'], 'operating')

    def test_exchangeable_units_a_paired_class_or_exchangeable_securities_refuse_an_up_c_structure(self):
        for shapes in ({'units_statement': SHAK_SENTENCE}, {'exchangeable_classes': True}, {'paired_class': True}):
            found = self.scope(self.operating(), shapes=shapes)
            self.assertEqual((found['supported'], found['category']), (False, 'up_c'), shapes)
        self.assertIn('exchanged for its Class A common stock', self.scope(self.operating(), shapes={'units_statement': SHAK_SENTENCE})['reasons'][0])

    def test_a_financial_layout_keeps_its_own_category_before_the_new_shapes(self):
        base = dict(Liabilities=[(K26[1], D, 100e9)], Assets=[(K26[1], D, 150e9)], StockholdersEquity=[(K26[1], D, 50e9)])
        found = self.scope(self.gaap(Deposits=[(K26[1], D, 60e9)], **base), shapes={'units_statement': SHAK_SENTENCE})
        self.assertEqual(found['category'], 'bank')

    def test_the_gate_stops_the_run_with_the_reason_and_the_widened_universe(self):
        from investmentideas import report_stage
        found = self.scope(self.operating(), shapes={'units_statement': SHAK_SENTENCE})
        problem = report_stage.scope_problem({'filer_scope': found})
        self.assertIn('its category is up c', problem)
        self.assertIn('SPAC-born registrants, merger successors and Up-C structures', problem)
        self.assertIsNone(report_stage.scope_problem({'filer_scope': self.scope(self.operating())}))

    def test_a_paired_class_alone_is_not_enough_without_facts_naming_the_units(self):
        # Universal Health Services: classes of common stock with no earnings per share each, a noncontrolling interest of partners in its
        # hospitals, and no LLC units or tax receivable agreement anywhere in its facts.
        statement = up_c_by_weighted()
        statement['filed'] = '2026-02-01'
        shapes = history.filing_shapes({ACC: statement}, {'lines': {'shares_outstanding': {'sources': {'2025': {'parts': {'left_out': {'B': 1}}}}}}}, [])
        self.assertFalse(shapes['paired_class'])
        statement['_index'].plain[('ext:PayablePursuantToTaxReceivableAgreement', (None, D))] = (Decimal(5), 'USD', 0)
        shapes = history.filing_shapes({ACC: statement}, {'lines': {'shares_outstanding': {'sources': {'2025': {'parts': {'left_out': {'B': 1}}}}}}}, [])
        self.assertTrue(shapes['paired_class'])
        self.assertEqual(self.scope(self.operating(), shapes=shapes)['category'], 'up_c')

    def test_the_filings_signals_come_from_the_annual_reports(self):
        face = dict(up_c_by_weighted(), filed='2026-02-01')
        face['_primary_text'] = lambda: '<p>' + SHAK_SENTENCE + '</p>' + SHELL_TRUE
        face['_primary_document'] = 'x.htm'
        shapes = history.filing_shapes({ACC: face}, {'lines': {}}, [], predecessor_ciks=[7])
        self.assertEqual(shapes['shell_covers'], ['2026-02-01'])
        self.assertIn('LLC Interests', shapes['units_statement'])
        self.assertEqual(shapes['predecessors'], [7])


if __name__ == '__main__':
    unittest.main()
