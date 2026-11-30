"""The failure classes of review-data-7, offline: one test or more per finding, on small statements built from each filer's shape.

B1: a note's current portion already inside the presented current debt lines is not added again. B2: restricted, retained or
required-to-hold securities are not cash or current investments. B3: a face line labelled as debt due within a year is debt
whatever its concept. B4/M3: a redeemable minority interest in temporary equity is in the noncontrolling interests, and a
balance identity gap that equals such a line warns on the line it belongs to. M1: a class with no earnings per share is not
inferred to earn like the others, and its holders are counted once. M2: basis_mix fires only where revenue was restated, and
not on share counts or preferred stock. Coverage: a share count from the equity statement or the cover, and pretax income
from a line labelled so that ties to tax and net income. Each invariant has a test that it fires and one that it does not.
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
from test_data_fix_6 import CAG_RESTATEMENTS  # noqa: E402
from test_data_review_3 import K26, Y25, _rows  # noqa: E402
from test_data_review_4 import ASSETS, CURRENT, EQ, INC, LIAB, D, P, balance, face  # noqa: E402

LIABCUR = 'us-gaap:LiabilitiesCurrentAbstract'
CLASS_AXIS = 'us-gaap:StatementClassOfStockAxis'
ACC = '0000000001-26-000001'
ENTRY = {'fiscal_year': 2025, 'end': D, 'start': '2025-01-01'}


def debt_lines(*items):
    return [(concept, parent, None, text) for concept, parent, text in items]


def carvana(note=1638e6):
    """Carvana FY2022: revolving facilities 1,534m and a current portion line 201m (which hold finance leases the note leaves
    out), long-term debt 6,574m; the debt note's current portion, 1,638m, is the same debt."""
    lines = debt_lines(('us-gaap:LinesOfCreditCurrent', LIABCUR, 'Revolving facilities'),
                       ('us-gaap:NotesPayableCurrent', LIABCUR, 'Current portion of long-term debt'),
                       ('us-gaap:LongTermDebtNoncurrent', LIAB, 'Long-term debt, net of current portion'))
    facts = [('us-gaap:LinesOfCreditCurrent', D, 1534e6, None), ('us-gaap:NotesPayableCurrent', D, 201e6, None),
             ('us-gaap:LongTermDebtNoncurrent', D, 6574e6, None), ('us-gaap:LongTermDebtCurrent', D, note, None)]
    return balance(lines, facts)


class CurrentPortionAlreadyOnTheFace(unittest.TestCase):
    """B1: Carvana's note amount, 1,638m, was added to 8,309m of face lines that already hold it: 9,947m."""

    def test_a_note_current_portion_that_fits_inside_the_presented_current_lines_is_not_added(self):
        record = history.face_debt(carvana(), D, leases=False)
        self.assertEqual(record['value'], 8309e6)
        self.assertFalse([item for item in record['lines'] if item.get('within_another_line')])
        self.assertIn('within the presented current debt lines', ' '.join(record['not_added']))

    def test_where_no_presented_line_could_hold_it_the_note_amount_is_still_added(self):
        statement = balance(debt_lines(('us-gaap:LongTermDebtNoncurrent', LIAB, 'Long-term debt')),
                            [('us-gaap:LongTermDebtNoncurrent', D, 6574e6, None), ('us-gaap:LongTermDebtCurrent', D, 1638e6, None)])
        record = history.face_debt(statement, D, leases=False)
        self.assertEqual(record['value'], 6574e6 + 1638e6)
        self.assertTrue([item for item in record['lines'] if item.get('within_another_line')])

    def test_a_note_amount_larger_than_the_presented_current_lines_is_added(self):
        record = history.face_debt(carvana(note=2500e6), D, leases=False)
        self.assertEqual(record['value'], 8309e6 + 2500e6)

    def lines(self, value, face_lines):
        return {'total_debt': {'values': {'2025': value}, 'sources': {'2025': {'filing': ACC, 'face_lines': face_lines}}}}

    def test_the_invariant_flags_a_total_above_the_sum_of_its_parts_by_what_a_presented_current_line_holds(self):
        lines = self.lines(9947e6, [{'concept': 'us-gaap:LinesOfCreditCurrent', 'value': 1534e6},
                                    {'concept': 'us-gaap:NotesPayableCurrent', 'value': 201e6},
                                    {'concept': 'us-gaap:LongTermDebtNoncurrent', 'value': 6574e6},
                                    {'concept': 'us-gaap:LongTermDebtCurrent', 'value': 1638e6, 'within_another_line': True}])
        history._check_debt(lines, [ENTRY], {ACC: carvana()})
        warning = lines['total_debt']['warnings']['2025'][0]
        self.assertEqual(warning['invariant'], 'debt_parts')
        self.assertIn('exceeds the sum of the debt lines', warning['message'])
        self.assertIn('1,638,000,000', warning['message'])

    def test_the_invariant_is_silent_on_the_right_total_and_on_a_note_amount_no_presented_line_holds(self):
        right = self.lines(8309e6, [{'concept': 'us-gaap:LinesOfCreditCurrent', 'value': 1534e6},
                                    {'concept': 'us-gaap:NotesPayableCurrent', 'value': 201e6},
                                    {'concept': 'us-gaap:LongTermDebtNoncurrent', 'value': 6574e6}])
        history._check_debt(right, [ENTRY], {ACC: carvana()})
        self.assertNotIn('warnings', right['total_debt'])
        statement = balance(debt_lines(('us-gaap:LongTermDebtNoncurrent', LIAB, 'Long-term debt')),
                            [('us-gaap:LongTermDebtNoncurrent', D, 6574e6, None)])
        added = self.lines(6574e6 + 3e6, [{'concept': 'us-gaap:LongTermDebtNoncurrent', 'value': 6574e6},
                                           {'concept': 'us-gaap:LongTermDebtCurrent', 'value': 3e6, 'within_another_line': True}])
        history._check_debt(added, [ENTRY], {ACC: statement})
        self.assertNotIn('warnings', added['total_debt'])

    def test_the_panel_flags_the_same_total_unless_the_line_warns(self):
        lines = self.lines(9947e6, [{'concept': 'us-gaap:LinesOfCreditCurrent', 'value': 1534e6}])
        checks = data_panel.Checks('X', 'history')
        data_panel.check_self_consistency(checks, [ENTRY], lines, {ACC: carvana()}, {})
        self.assertIn('debt_parts', [item['invariant'] for item in checks.result()['violations']])
        history._check_debt(lines, [ENTRY], {ACC: carvana()})
        checks = data_panel.Checks('X', 'history')
        data_panel.check_self_consistency(checks, [ENTRY], lines, {ACC: carvana()}, {})
        self.assertNotIn('debt_parts', [item['invariant'] for item in checks.result()['violations']])


def goodyear():
    """Goodyear FY2016: its 'due within one year' line, 436m, is tagged with a maturity-schedule concept."""
    lines = debt_lines(('us-gaap:ShortTermBorrowings', LIABCUR, 'Notes Payable and Overdrafts'),
                       ('us-gaap:LongTermDebtAndCapitalLeaseObligationsRepaymentsOfPrincipalInNextTwelveMonths', LIABCUR,
                        'Long Term Debt and Capital Leases Due Within One Year'),
                       ('us-gaap:LongTermDebtAndCapitalLeaseObligations', LIAB, 'Long Term Debt and Capital Leases'))
    facts = [('us-gaap:ShortTermBorrowings', D, 245e6, None),
             ('us-gaap:LongTermDebtAndCapitalLeaseObligationsRepaymentsOfPrincipalInNextTwelveMonths', D, 436e6, None),
             ('us-gaap:LongTermDebtAndCapitalLeaseObligations', D, 4798e6, None)]
    return balance(lines, facts)


class CurrentDebtByLabel(unittest.TestCase):
    """B3: a face line labelled 'Long Term Debt and Capital Leases Due Within One Year' under a maturity-schedule concept was
    left out of Goodyear's total debt: 5,043m against 5,479m."""

    def test_the_line_is_debt_by_its_label_and_position_not_its_concept(self):
        record = history.face_debt(goodyear(), D, leases=False)
        self.assertEqual(record['value'], 245e6 + 436e6 + 4798e6)
        self.assertIn('RepaymentsOfPrincipalInNextTwelveMonths', ' '.join(item['concept'] for item in record['lines']))

    def test_a_note_current_portion_is_not_added_beside_a_current_line_found_by_label(self):
        statement = goodyear()
        statement['_index'].plain[('us-gaap:LongTermDebtCurrent', (None, D))] = (Decimal(436e6), 'USD', -6)
        self.assertEqual(history.face_debt(statement, D, leases=False)['value'], 5479e6)

    def test_the_noncurrent_part_and_a_schedule_amount_outside_the_statement_are_not_current_debt(self):
        noncurrent = {'concept': 'us-gaap:LongTermDebtNoncurrent', 'text': 'Long-term debt, net of current portion', 'section': 'liabilities'}
        self.assertFalse(history.current_debt_by_label(noncurrent))
        self.assertTrue(history.current_debt_by_label(dict(noncurrent, text='Current portion of long-term debt')))
        self.assertFalse(history.current_debt_by_label(dict(noncurrent, text='Interest payable due within one year')))
        self.assertFalse(history.current_debt_by_label(dict(noncurrent, section='assets', text='Debt due within one year')) and False)

    def test_the_invariant_flags_a_total_that_leaves_out_a_line_naming_debt_due_within_a_year(self):
        lines = {'total_debt': {'values': {'2025': 5043e6}, 'sources': {'2025': {'filing': ACC, 'face_lines': [
            {'concept': 'us-gaap:ShortTermBorrowings', 'value': 245e6},
            {'concept': 'us-gaap:LongTermDebtAndCapitalLeaseObligations', 'value': 4798e6}]}}}}
        history._check_debt(lines, [ENTRY], {ACC: goodyear()})
        warning = lines['total_debt']['warnings']['2025'][0]
        self.assertEqual(warning['invariant'], 'debt_parts')
        self.assertIn('RepaymentsOfPrincipalInNextTwelveMonths', warning['message'])
        self.assertIn('may be short', warning['message'])

    def test_the_invariant_is_silent_where_the_line_is_in_the_figure_or_a_lease_on_its_own_line(self):
        full = history.face_debt(goodyear(), D, leases=False)
        lines = {'total_debt': {'values': {'2025': full['value']}, 'sources': {'2025': {'filing': ACC, 'face_lines': full['lines']}}}}
        history._check_debt(lines, [ENTRY], {ACC: goodyear()})
        self.assertNotIn('warnings', lines['total_debt'])
        lease = balance(debt_lines(('us-gaap:LongTermDebtNoncurrent', LIAB, 'Long-term debt'),
                                   ('us-gaap:FinanceLeaseLiabilityCurrent', LIABCUR, 'Finance lease obligations, current')),
                        [('us-gaap:LongTermDebtNoncurrent', D, 1000e6, None), ('us-gaap:FinanceLeaseLiabilityCurrent', D, 50e6, None)])
        lines = {'total_debt': {'values': {'2025': 1000e6}, 'sources': {'2025': {'filing': ACC, 'face_lines': [
            {'concept': 'us-gaap:LongTermDebtNoncurrent', 'value': 1000e6}]}}}}
        history._check_debt(lines, [ENTRY], {ACC: lease})
        self.assertNotIn('warnings', lines['total_debt'])


def securitized(label='Beneficial interests in securitizations'):
    """Carvana FY2022: cash 434m and retained beneficial interests in securitizations 321m, both current assets."""
    lines = [('us-gaap:CashAndCashEquivalentsAtCarryingValue', CURRENT, None, 'Cash and cash equivalents'),
             ('us-gaap:AvailableForSaleSecuritiesDebtSecurities', CURRENT, None, label),
             ('us-gaap:AssetsCurrent', CURRENT, 'totalLabel', 'Total current assets'), ('us-gaap:Assets', ASSETS, 'totalLabel', 'Total assets'),
             ('us-gaap:Liabilities', LIAB, 'totalLabel', 'Total liabilities')]
    facts = [('us-gaap:CashAndCashEquivalentsAtCarryingValue', D, 434e6, None), ('us-gaap:AvailableForSaleSecuritiesDebtSecurities', D, 321e6, None),
             ('us-gaap:AssetsCurrent', D, 4594e6, None), ('us-gaap:Assets', D, 8698e6, None), ('us-gaap:Liabilities', D, 9751e6, None)]
    return face({'balance': (lines, None, None)}, facts)


class RestrictedHoldingsAreNotCash(unittest.TestCase):
    """B2: 'Beneficial interests in securitizations', Level 3 securities Carvana must hold under the risk retention rules, were
    counted as current investments: cash and investments 755m against 434m of cash."""

    def test_a_security_the_label_says_is_retained_is_left_out_and_named(self):
        record = history.face_cash(securitized(), D)
        self.assertEqual(record['value'], 434e6)
        self.assertEqual(record['restricted_holdings_left_out'], [{'concept': 'us-gaap:AvailableForSaleSecuritiesDebtSecurities',
                                                                  'label': 'Beneficial interests in securitizations', 'value': 321e6}])
        self.assertIn('not cash or short-term investments', record['restricted_holdings_basis'])

    def test_the_same_concept_under_a_marketable_securities_label_is_a_current_investment(self):
        self.assertEqual(history.face_cash(securitized('Marketable securities'), D)['value'], 755e6)

    def test_other_restricted_labels_are_left_out_too(self):
        for label in ('Pledged securities', 'Securities held in escrow', 'Restricted investments', 'Retained interest in securitized receivables',
                      'Securities required to be held under regulation', 'Statutory deposits'):
            self.assertEqual(history.face_cash(securitized(label), D)['value'], 434e6, label)

    def test_the_record_carries_the_cash_only_and_the_face_check_ties_to_the_filing_facts(self):
        gaap = {**_rows('Revenues', [(K26[0], K26[1], *Y25, 20e9)]),
                **_rows('CashAndCashEquivalentsAtCarryingValue', [(K26[0], K26[1], None, D, 434e6)])}
        statement = securitized()
        calendar, _ = history.fiscal_calendar(gaap)
        annual = history.annual_record({'cik': 2, 'facts': {'us-gaap': gaap}}, cik=2, calendar=calendar, faces={K26[0]: dict(statement, accession=K26[0])})
        line = annual['lines']['cash_and_current_investments']
        self.assertEqual(line['values']['2025'], 434e6)
        self.assertEqual(line['sources']['2025']['face_check']['status'], 'tied')
        self.assertTrue(line['sources']['2025']['restricted_holdings_left_out'])

    def test_a_cash_line_whose_own_label_says_restricted_is_carried_with_a_warning(self):
        statement = securitized()
        statement['statements']['balance']['lines'][0]['text'] = 'Cash, cash equivalents and restricted cash'
        statement['statements']['balance']['lines'][1]['text'] = 'Marketable securities'
        record = history.face_cash(statement, D)
        self.assertIn('us-gaap:CashAndCashEquivalentsAtCarryingValue', record['restricted_parts_in_figure'])

    def test_without_a_balance_sheet_the_securities_part_cannot_be_seen_and_the_line_warns(self):
        gaap = {**_rows('Revenues', [(K26[0], K26[1], *Y25, 20e9)]),
                **_rows('CashAndCashEquivalentsAtCarryingValue', [(K26[0], K26[1], None, D, 434e6)]),
                **_rows('AvailableForSaleSecuritiesDebtSecuritiesCurrent', [(K26[0], K26[1], None, D, 321e6)])}
        calendar, _ = history.fiscal_calendar(gaap)
        annual = history.annual_record({'cik': 2, 'facts': {'us-gaap': gaap}}, cik=2, calendar=calendar)
        line = annual['lines']['cash_and_current_investments']
        self.assertEqual(line['values']['2025'], 755e6)
        self.assertEqual([w['invariant'] for w in line['warnings']['2025']], ['restricted_in_cash'])
        self.assertIn('the parts cannot be seen', line['warnings']['2025'][0]['message'])

    def test_the_panel_flags_a_restricted_line_in_the_figure_unless_the_line_warns(self):
        statement = securitized()
        source = {'filing': ACC, 'face_lines': [{'concept': 'us-gaap:CashAndCashEquivalentsAtCarryingValue', 'value': 434e6},
                                                {'concept': 'us-gaap:AvailableForSaleSecuritiesDebtSecurities', 'value': 321e6}]}
        lines = {'cash_and_current_investments': {'values': {'2025': 755e6}, 'sources': {'2025': source}}}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_self_consistency(checks, [ENTRY], lines, {ACC: statement}, {})
        self.assertIn('restricted_holding', [item['invariant'] for item in checks.result()['violations']])
        lines['cash_and_current_investments']['sources']['2025'] = {'filing': ACC, 'face_lines': [source['face_lines'][0]]}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_self_consistency(checks, [ENTRY], lines, {ACC: statement}, {})
        self.assertNotIn('restricted_holding', [item['invariant'] for item in checks.result()['violations']])


def goodyear_minority(label="Minority Shareholders' Equity", concept='us-gaap:TemporaryEquityCarryingAmount'):
    """Goodyear FY2010: nonredeemable minority interest 277m in equity, redeemable minority interest 584m in temporary equity
    (presented after total liabilities and before the equity section)."""
    equity = [(concept, LIAB, None, label), ('us-gaap:MinorityInterest', EQ, None, "Minority Shareholders' Equity - Nonredeemable")]
    facts = [(concept, D, 584e6, None), ('us-gaap:MinorityInterest', D, 277e6, None)]
    return balance([], facts, equity_lines=equity)


class RedeemableMinorityInterest(unittest.TestCase):
    """B4/M3: Goodyear's 584m redeemable minority interest, tagged TemporaryEquityCarryingAmount, was left out of its
    noncontrolling interests, and the face check said 'tied'."""

    def line(self, before=277e6):
        return {'values': {'2025': before}, 'sources': {'2025': {'concept': 'us-gaap:MinorityInterest'}}}

    def test_the_temporary_equity_line_labelled_minority_is_in_the_noncontrolling_interests(self):
        statement = goodyear_minority()
        line = self.line()
        status = history._face_noncontrolling_line(line, '2025', D, statement, {ACC: statement})
        self.assertEqual(status, 'replaced')
        self.assertEqual(line['values']['2025'], 861e6)
        redeemable = line['sources']['2025']['redeemable_included']
        self.assertEqual((redeemable['concepts'], redeemable['value']), (['us-gaap:TemporaryEquityCarryingAmount'], 584e6))

    def test_the_concept_carrying_the_noncontrolling_name_is_taken_whatever_its_label(self):
        statement = goodyear_minority(label='Temporary equity', concept='us-gaap:TemporaryEquityCarryingAmountAttributableToNoncontrollingInterest')
        line = self.line()
        history._face_noncontrolling_line(line, '2025', D, statement, {ACC: statement})
        self.assertEqual(line['values']['2025'], 861e6)

    def test_a_temporary_equity_line_that_is_not_a_minority_interest_is_not_added_and_the_check_ties(self):
        statement = goodyear_minority(label='Convertible notes, equity component')
        line = self.line()
        self.assertEqual(history._face_noncontrolling_line(line, '2025', D, statement, {ACC: statement}), 'tied')
        self.assertEqual(line['values']['2025'], 277e6)

    def test_a_gap_that_is_a_temporary_equity_line_warns_on_the_noncontrolling_line_too(self):
        statement = goodyear_minority()
        lines = {name: {'values': {'2025': value}, 'sources': {'2025': {'accession': 'a'}}} for name, value in (
            ('assets', 10000e6), ('liabilities', 7000e6), ('equity_including_noncontrolling', 2416e6),
            ('noncontrolling_interest', 268e6), ('preferred_stock', 0.0))}
        lines.update({name: {'values': {}, 'sources': {}} for name in (
            'operating_lease_liability', 'operating_lease_current', 'operating_lease_noncurrent', 'finance_lease_liability',
            'finance_lease_current', 'finance_lease_noncurrent', 'cash', 'cash_and_current_investments')})
        history._check_totals(lines, [ENTRY], {ACC: statement})
        self.assertEqual([w['invariant'] for w in lines['equity_including_noncontrolling']['warnings']['2025']], ['balance_identity'])
        self.assertEqual([w['invariant'] for w in lines['noncontrolling_interest']['warnings']['2025']], ['balance_identity'])
        self.assertIn('temporary-equity line of that amount', lines['noncontrolling_interest']['warnings']['2025'][0]['message'])
        self.assertNotIn('warnings', lines['preferred_stock'])

    def test_the_panel_flags_a_carried_figure_that_leaves_the_labelled_line_out(self):
        statement = goodyear_minority()
        lines = {'noncontrolling_interest': {'values': {'2025': 277e6}, 'sources': {'2025': {}}}}
        checks = data_panel.Checks('X', 'history')
        data_panel._check_noncontrolling_complete(checks, '2025', D, lines, {ACC: statement})
        self.assertEqual([item['invariant'] for item in checks.result()['violations']], ['complete'])
        lines['noncontrolling_interest']['values']['2025'] = 861e6
        checks = data_panel.Checks('X', 'history')
        data_panel._check_noncontrolling_complete(checks, '2025', D, lines, {ACC: statement})
        self.assertEqual(checks.result()['violations'], [])


    def test_a_face_figure_rounded_to_the_millions_is_not_a_miss_of_the_precise_carried_figure(self):
        # TransDigm FY2019: the face presents 10 (million), the record carries 9.822m.
        statement = balance([], [('us-gaap:MinorityInterest', D, 10e6, None)], equity_lines=[('us-gaap:MinorityInterest', EQ, None, 'Noncontrolling interests')])
        lines = {'noncontrolling_interest': {'values': {'2025': 9.822e6}, 'sources': {'2025': {}}}}
        checks = data_panel.Checks('X', 'history')
        data_panel._check_noncontrolling_complete(checks, '2025', D, lines, {ACC: statement})
        self.assertEqual(checks.result()['violations'], [])
        lines['noncontrolling_interest']['values']['2025'] = 4e6
        checks = data_panel.Checks('X', 'history')
        data_panel._check_noncontrolling_complete(checks, '2025', D, lines, {ACC: statement})
        self.assertEqual([item['invariant'] for item in checks.result()['violations']], ['complete'])


def up_c(nci=762e6, eps_classes=('A',), classes=(('A', 142230000), ('B', 76109000))):
    """Carvana FY2025: Class A 142.23m and Class B 76.109m shares outstanding by class; earnings per share for Class A only; a
    noncontrolling interest of 762m (the holders of the LLC units paired with Class B)."""
    parenthetical = [('us-gaap:CommonStockSharesOutstanding', EQ, None, 'Common stock, shares outstanding')]
    facts = [('us-gaap:CommonStockSharesOutstanding', D, count, {CLASS_AXIS: f'us-gaap:CommonClass{name}Member'}, None, 'shares', -3)
             for name, count in classes]
    facts += [('us-gaap:EarningsPerShareBasic', D, 10.22, {CLASS_AXIS: f'us-gaap:CommonClass{name}Member'}, '2025-01-01', 'USD/shares', 2)
              for name in eps_classes]
    members = {CLASS_AXIS: {f'us-gaap:CommonClass{name}Member' for name, _ in classes}}
    equity = [('us-gaap:MinorityInterest', EQ, None, 'Noncontrolling interests')]
    facts.append(('us-gaap:MinorityInterest', D, nci, None))
    return balance([], facts, equity_lines=equity if nci else [], extra={'balance_parenthetical': (parenthetical, members, {})})


UP_C_REFERENCES = {'cover': {'value': 218845668, 'date': '2026-02-13'}, 'weighted_basic': {'value': 137634000, 'accession': 'x'}}


class PairedClassWithNoEarnings(unittest.TestCase):
    """M1: Carvana's basis said 'every class earns the same per share (CommonClassAMember 10.22)', inferred from one class's
    EPS. Class B has none; its holders' claim is also carried as a noncontrolling interest of 762m."""

    def count(self, statement, references=UP_C_REFERENCES):
        return history.outstanding_shares({}, D, None, statement, references)

    def test_a_class_with_no_earnings_per_share_is_left_out_and_the_claim_is_counted_once_in_the_noncontrolling_line(self):
        counted = self.count(up_c())
        self.assertEqual(counted['value'], 142230000)
        self.assertEqual(counted['classes_left_out'], {'CommonClassBMember': 76109000})
        self.assertNotIn('every class earns the same', counted['basis'])
        self.assertIn('CommonClassBMember', counted['basis'])
        self.assertIn('noncontrolling interest the balance sheet carries (762,000,000)', counted['basis'])

    def test_without_a_noncontrolling_interest_to_hold_their_claim_no_count_is_carried(self):
        counted = self.count(up_c(nci=0))
        self.assertIsNone(counted['value'])
        self.assertIn('carries no noncontrolling interest', counted['reason'])

    def test_a_negative_noncontrolling_interest_is_a_claim_too(self):
        self.assertEqual(self.count(up_c(nci=-115e6))['value'], 142230000)

    def test_where_every_class_has_the_same_earnings_per_share_they_are_added(self):
        counted = self.count(up_c(eps_classes=('A', 'B')), {'cover': {'value': 218.4e6, 'date': '2026-02-13'},
                                                              'weighted_basic': {'value': 218e6, 'accession': 'x'}})
        self.assertEqual(counted['value'], 218339000)
        self.assertIn('every class earns the same per share', counted['basis'])
        self.assertNotIn('classes_left_out', counted)

    def test_the_record_states_the_pairing_on_both_lines(self):
        lines = {'shares_outstanding': {'values': {'2025': 142230000}, 'sources': {'2025': {'parts': {'left_out': {'CommonClassBMember': 76109000}}}}},
                 'noncontrolling_interest': {'values': {'2025': 762e6}, 'sources': {'2025': {}}}}
        statement = up_c()
        gaap = {**_rows('Revenues', [(K26[0], K26[1], *Y25, 20e9)]),
                **_rows('WeightedAverageNumberOfSharesOutstandingBasic', [(K26[0], K26[1], *Y25, 137634000)], unit='shares')}
        calendar, _ = history.fiscal_calendar(gaap)
        annual = history.annual_record({'cik': 2, 'facts': {'us-gaap': gaap}}, cik=2, calendar=calendar, faces={K26[0]: dict(statement, accession=K26[0])})
        shares, nci = annual['lines']['shares_outstanding'], annual['lines']['noncontrolling_interest']
        self.assertEqual(shares['values']['2025'], 142230000)
        self.assertIn('left out of the count', shares['sources']['2025']['derived'])
        self.assertIn('76109000', str(nci['sources']['2025']['holders_not_in_share_count']))
        self.assertEqual(lines['noncontrolling_interest']['values']['2025'], 762e6)

    def test_the_anchor_message_points_the_way_the_gap_runs(self):
        low = history.share_anchor_check(100e6, {'weighted_basic': {'value': 85e6}})['outcome']
        high = history.share_anchor_check(100e6, {'weighted_basic': {'value': 115e6}})['outcome']
        self.assertIn('may hold a class that is not in the EPS denominator', low)
        self.assertNotIn('may be missing from the count', low)
        self.assertIn('may be missing from the count', high)

    def test_the_panel_flags_a_count_that_includes_the_paired_class_beside_a_carried_noncontrolling_interest(self):
        statement = up_c()
        source = {'filing': ACC, 'parts': {'outstanding_CommonClassAMember': {}, 'outstanding_CommonClassBMember': {}}}
        lines = {'shares_outstanding': {'values': {'2025': 218339000}, 'sources': {'2025': source}},
                 'noncontrolling_interest': {'values': {'2025': 762e6}, 'sources': {}}}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_self_consistency(checks, [ENTRY], lines, {ACC: statement}, {})
        self.assertIn('share_pairing', [item['invariant'] for item in checks.result()['violations']])
        source['parts'].pop('outstanding_CommonClassBMember')
        source['parts']['left_out'] = {'CommonClassBMember': 76109000}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_self_consistency(checks, [ENTRY], lines, {ACC: statement}, {})
        self.assertNotIn('share_pairing', [item['invariant'] for item in checks.result()['violations']])


STATEMENT = ('Carvana Co. and the LLC Unitholders entered into an Exchange Agreement under which each LLC Unitholder may receive '
             'shares of the Company\'s Class A common stock in exchange for their LLC Units on a four-to-five conversion ratio.')


class UpCUnitsCountedAsConverted(unittest.TestCase):
    """Coordinator's M1 correction: where the filing says the units paired with a class that has no EPS can be exchanged for Class
    A stock, the class is counted as converted (as lululemon's exchangeable shares are) and the noncontrolling interest that is
    their claim is marked, so the equity bridge counts the claim once. Where the filing does not say so, the count stays and both
    lines carry a plain warning."""

    def converted(self, statement=STATEMENT):
        return dict(up_c(), exchangeable_units_statement=statement) if statement else up_c()

    def test_the_filings_sentence_is_found_and_a_hypothetical_as_exchanged_phrase_is_not_one(self):
        from investmentideas import research
        self.assertIn('may receive shares of the Company', research.exchangeable_units_statement(
            '<p>Intro. ' + STATEMENT + ' Next sentence.</p>'))
        self.assertIsNone(research.exchangeable_units_statement(
            '<p>Ownership is determined on an as-exchanged basis assuming that all of the LLC Units were exchanged for Class A common stock.</p>'))
        self.assertIsNone(research.exchangeable_units_statement('<p>No units here. Class A common stock is listed.</p>'))

    def test_a_class_whose_units_the_filing_says_are_exchangeable_is_counted_as_converted_and_the_basis_says_so(self):
        counted = history.outstanding_shares({}, D, None, self.converted(), UP_C_REFERENCES)
        self.assertEqual(counted['value'], 218339000)
        self.assertEqual(counted['units_counted_as_converted'], {'CommonClassBMember': 76109000})
        self.assertIn('counting CommonClassBMember', counted['basis'])
        self.assertIn('as if converted', counted['basis'])
        self.assertIn('not deducted again', counted['basis'])
        self.assertIn('not one for one', counted['basis'])       # the sentence names a four-to-five ratio
        self.assertNotIn('classes_left_out', counted)

    def test_the_noncontrolling_line_marks_the_units_claim_and_the_share_line_is_the_as_converted_count(self):
        gaap = {**_rows('Revenues', [(K26[0], K26[1], *Y25, 20e9)]),
                **_rows('WeightedAverageNumberOfSharesOutstandingBasic', [(K26[0], K26[1], *Y25, 137634000)], unit='shares')}
        calendar, _ = history.fiscal_calendar(gaap)
        annual = history.annual_record({'cik': 2, 'facts': {'us-gaap': gaap}}, cik=2, calendar=calendar,
                                       faces={K26[0]: dict(self.converted(), accession=K26[0])})
        shares, nci = annual['lines']['shares_outstanding'], annual['lines']['noncontrolling_interest']
        self.assertEqual(shares['values']['2025'], 218339000)
        mark = nci['sources']['2025']['units_claim_in_share_count']
        self.assertEqual((mark['value'], mark['shares_counted']), (762e6, {'CommonClassBMember': 76109000}))
        self.assertIn('does not subtract it again', mark['basis'])
        self.assertEqual(nci['values']['2025'], 762e6)                      # the reported line itself is unchanged
        self.assertNotIn('warnings', shares)
        self.assertNotIn('warnings', nci)

    def test_without_the_filings_statement_the_count_stays_class_a_and_both_lines_warn(self):
        gaap = {**_rows('Revenues', [(K26[0], K26[1], *Y25, 20e9)]),
                **_rows('WeightedAverageNumberOfSharesOutstandingBasic', [(K26[0], K26[1], *Y25, 137634000)], unit='shares')}
        calendar, _ = history.fiscal_calendar(gaap)
        annual = history.annual_record({'cik': 2, 'facts': {'us-gaap': gaap}}, cik=2, calendar=calendar,
                                       faces={K26[0]: dict(self.converted(None), accession=K26[0])})
        shares, nci = annual['lines']['shares_outstanding'], annual['lines']['noncontrolling_interest']
        self.assertEqual(shares['values']['2025'], 142230000)
        for line in (shares, nci):
            warning = line['warnings']['2025'][0]
            self.assertEqual(warning['invariant'], 'unit_claim')
            # review 8 M1: the warning says what was searched, not that the filing is silent (the text was never read here).
            self.assertIn('text was not available to search for a sentence saying units can be exchanged', warning['message'])
            self.assertIn('may be understated', warning['message'])

    def sources(self, statement):
        from test_live_issuer_shapes import IDENTITY, LEASES, TERM, issuer
        from investmentideas.companyfacts import normalize_companyfacts

        def cover(member, value):
            return {'concept': 'dei:EntityCommonStockSharesOutstanding', 'instant': '2026-07-23', 'unit': 'xbrli:shares',
                    'normalized_value': value, 'normalized_decimal': str(value), 'parse_status': 'parsed',
                    'entity_identifier': '123456', 'context_ref': member, 'decimals': 'INF',
                    'dimensions': {'us-gaap:StatementClassOfStockAxis': member}, 'dimension_filter': 'class_of_stock_cover_shares'}
        metadata = {'cik': 123456, 'form': '10-K', 'filingDate': '2026-07-29'}
        if statement:
            metadata['exchangeable_units_statement'] = statement
        filing = {'id': 'S9', 'kind': 'sec_filing', 'source_tier': 'regulatory_primary',
                  'data': {'metadata': metadata, 'inline_facts': [cover('us-gaap:CommonClassAMember', 100), cover('us-gaap:CommonClassBMember', 50)]}}
        source = normalize_companyfacts(issuer({**TERM, **LEASES, 'MinorityInterest': 60}, shares=None), identity=IDENTITY,
                                        as_of='2026-11-06', entity_record_complete=True)
        return [source, filing]

    def test_the_bridge_counts_the_claim_once_and_the_value_per_share_is_equity_over_class_a_plus_units(self):
        from investmentideas.inputs import canonical_reported_inputs
        result = canonical_reported_inputs(self.sources(STATEMENT), as_of='2026-11-06')
        claims = result['other_claims_bridge']
        nci = claims['components']['noncontrolling_interests']
        self.assertEqual((nci['value'], nci['carrying_value_not_deducted'], nci['units_claim_in_share_count']), (0, 60, True))
        self.assertEqual(result['actuals']['shares_outstanding'], 150)
        self.assertEqual(result['actuals']['other_equity_claims'], 15)             # the finance leases only: not the 60 again
        self.assertNotIn('units_claim_warning', claims)
        enterprise = 2000
        equity = enterprise - result['actuals']['net_debt'] - result['actuals']['other_equity_claims']
        self.assertEqual(equity / result['actuals']['shares_outstanding'], (enterprise - result['actuals']['net_debt'] - 15) / (100 + 50))

    def test_the_dilutive_increment_does_not_count_the_units_a_second_time(self):
        # The diluted weighted shares assume the exchange; the count already holds the units (50 of 150): 190 - 100 = 90, less 50.
        from investmentideas.inputs import canonical_reported_inputs
        for statement, expected in ((STATEMENT, 40), (None, None)):
            sources = self.sources(statement)
            tags = sources[0]['data']['reported_facts'] if 'reported_facts' in sources[0]['data'] else None
            self.assertIsNotNone(tags)
            template = next(item for item in tags if item.get('concept') == 'us-gaap:LongTermDebt')
            for concept, value in (('WeightedAverageNumberOfSharesOutstandingBasic', 100),
                                   ('WeightedAverageNumberOfDilutedSharesOutstanding', 190)):
                tags.append(dict(template, concept='us-gaap:' + concept, value=value, normalized_value=str(value), normalized_decimal=str(value),
                                 original_value=value, original_unit='shares', unit='xbrli:shares', instant=None,
                                 start_date='2025-07-01', end_date='2026-06-30'))
            result = canonical_reported_inputs(sources, as_of='2026-11-06')
            if expected is not None:
                self.assertEqual(result['actuals']['dilutive_shares'], expected)
            else:
                self.assertEqual(result['actuals']['dilutive_shares'], 90)      # the count and the increment both hold the units

    def test_without_the_statement_the_noncontrolling_interest_is_deducted_and_the_bridge_warns(self):
        from investmentideas.inputs import canonical_reported_inputs
        result = canonical_reported_inputs(self.sources(None), as_of='2026-11-06')
        claims = result['other_claims_bridge']
        self.assertEqual(claims['components']['noncontrolling_interests']['value'], 60)
        self.assertEqual(result['actuals']['other_equity_claims'], 75)
        self.assertIn('may be understated', claims['units_claim_warning'])

    def test_the_panel_accepts_a_converted_class_only_where_the_noncontrolling_line_marks_the_claim(self):
        statement = self.converted()
        source = {'filing': ACC, 'parts': {'outstanding_CommonClassAMember': {}, 'outstanding_CommonClassBMember': {},
                                           'units_counted_as_converted': {'CommonClassBMember': 76109000}}}
        lines = {'shares_outstanding': {'values': {'2025': 218339000}, 'sources': {'2025': source}},
                 'noncontrolling_interest': {'values': {'2025': 762e6}, 'sources': {'2025': {}}}}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_self_consistency(checks, [ENTRY], lines, {ACC: statement}, {})
        self.assertIn('share_pairing', [item['invariant'] for item in checks.result()['violations']])
        lines['noncontrolling_interest']['sources']['2025']['units_claim_in_share_count'] = {'value': 762e6}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_self_consistency(checks, [ENTRY], lines, {ACC: statement}, {})
        self.assertNotIn('share_pairing', [item['invariant'] for item in checks.result()['violations']])


class BasisMixOnlyWhereTheBalanceSheetMoved(unittest.TestCase):
    """M2: 415 of 453 warnings were basis_mix, 170 of them where revenue moved under 1% (a reclassification), 38 on shares and
    preferred stock."""

    def lines(self):
        return {name: {'kind': 'instant', 'values': {'2025': 1.0}, 'sources': {'2025': {'accession': 'A', 'filed': '2025-02-01'}}}
                for name in ('goodwill', 'total_debt', 'shares_outstanding', 'preferred_stock', 'shares_diluted')}

    def restatement(self, line, then, now):
        return [{'line': line, 'fiscal_year': 2025, 'kind': 'restatement', 'value_used': now,
                 'latest': {'value': now, 'accession': 'B', 'filed': '2026-02-01'},
                 'versions': [{'value': then, 'accession': 'A', 'filed': '2025-02-01'}, {'value': now, 'accession': 'B', 'filed': '2026-02-01'}]}]

    def test_a_reclassification_of_operating_income_leaves_the_balance_sheet_unwarned(self):
        # SJM FY2017: operating income 1,031.5m to 1,042.6m (the pension-cost standard), revenue unchanged.
        lines = self.lines()
        history._check_basis_mix(lines, [ENTRY], {}, self.restatement('operating_income', 1031.5e6, 1042.6e6))
        self.assertFalse([name for name, line in lines.items() if 'warnings' in line])

    def test_a_pretax_or_net_income_change_alone_is_no_recast_of_the_balance_sheet(self):
        for line, then, now in (('pretax_income', 19.7e6, 19.3e6), ('net_income', 100e6, 90e6), ('pretax_income', 1217e6, 1100e6)):
            lines = self.lines()
            history._check_basis_mix(lines, [ENTRY], {}, self.restatement(line, then, now))
            self.assertFalse([name for name, item in lines.items() if 'warnings' in item], line)

    def test_revenue_restated_by_a_business_sold_warns_the_balance_lines_and_says_what_was_restated(self):
        lines = self.lines()
        history._check_basis_mix(lines, [ENTRY], {}, CAG_RESTATEMENTS)
        warning = lines['goodwill']['warnings']['2025'][0]
        self.assertEqual(warning['invariant'], 'basis_mix')
        self.assertIn('restated the year\'s revenue from 15,843,600,000 to 11,838,200,000 (-25.3%)', warning['message'])
        self.assertIn('business sold, spun off or discontinued', warning['message'])
        self.assertIn('total_debt', lines['total_debt']['warnings']['2025'][0]['message'])

    def test_share_counts_and_preferred_stock_are_not_warned_in_a_restated_year(self):
        lines = self.lines()
        history._check_basis_mix(lines, [ENTRY], {}, CAG_RESTATEMENTS)
        for name in ('shares_outstanding', 'preferred_stock', 'shares_diluted'):
            self.assertNotIn('warnings', lines[name], name)

    def test_the_panel_asks_for_the_warning_only_where_revenue_moved_and_not_on_shares(self):
        entry = ENTRY
        for restated, expect in ((CAG_RESTATEMENTS, ['basis_mix']), (self.restatement('operating_income', 1031.5e6, 1042.6e6), [])):
            lines = self.lines()
            checks = data_panel.Checks('X', 'history')
            data_panel.check_self_consistency(checks, [entry], lines, {}, {}, restated)
            self.assertEqual(sorted({item['invariant'] for item in checks.result()['violations']}), expect)
            self.assertNotIn('shares_outstanding', {item['line'] for item in checks.result()['violations']})


def equity_statement_face(count=480e6, units=-6):
    """Archer-Daniels-Midland FY2025: no share count on the balance sheet; the equity statement's common stock column ends at 480m."""
    equity = [('us-gaap:CommonStockSharesOutstanding', EQ, None, 'Balance, shares')]
    facts = [('us-gaap:CommonStockSharesOutstanding', D, count, {'us-gaap:StatementEquityComponentsAxis': 'us-gaap:CommonStockMember'},
              None, 'shares', units)]
    return balance([], facts, extra={'equity': (equity, {}, {})})


class ShareCountWhereTheBalanceSheetStatesNone(unittest.TestCase):
    """Coverage: ADM's shares were a stated gap in all 15 years although the equity statement tags the count."""

    REFS = {'cover': {'value': 481.2e6, 'date': '2026-02-13'}, 'weighted_basic': {'value': 484e6, 'accession': 'x'}}

    def test_the_equity_statements_count_is_carried_with_its_rounding_stated(self):
        counted = history.outstanding_shares({}, D, None, equity_statement_face(), self.REFS)
        self.assertEqual((counted['value'], counted['status']), (480e6, 'read'))
        self.assertIn('equity statement', counted['basis'])
        self.assertIn('+/-500,000 shares, 0.10% of the count', counted['basis'])

    def test_a_statement_count_the_weighted_shares_do_not_bear_out_is_not_carried(self):
        far = {'cover': {'value': 600e6, 'date': '2026-02-13'}, 'weighted_basic': {'value': 600e6, 'accession': 'x'}}
        counted = history.outstanding_shares({}, D, None, equity_statement_face(), far)
        self.assertEqual(counted['status'], 'cover_count')       # the statement's 480m is not used; the cover agrees with the weighted shares
        self.assertEqual(counted['value'], 600e6)
        self.assertIsNone(history.outstanding_shares({}, D, None, equity_statement_face(), {'weighted_basic': {'value': 600e6}}))

    def test_with_no_statement_count_the_cover_count_is_carried_as_a_later_date_where_the_weighted_shares_agree(self):
        counted = history.outstanding_shares({}, D, None, balance([], []), self.REFS)
        self.assertEqual((counted['value'], counted['status']), (481200000, 'cover_count'))
        self.assertEqual(counted['source_date'], '2026-02-13')
        self.assertIn('a later date than the balance sheet\'s', counted['basis'])

    def test_the_cover_count_is_not_carried_where_the_weighted_shares_are_far_from_it(self):
        far = {'cover': {'value': 481.2e6, 'date': '2026-02-13'}, 'weighted_basic': {'value': 540e6, 'accession': 'x'}}
        self.assertIsNone(history.outstanding_shares({}, D, None, balance([], []), far))


def income_face(pretax=-890e6, tax=0, net=-890e6, label='Net (loss) income before income taxes', discontinued=False):
    """Carvana FY2025: 'Net (loss) income before income taxes' tagged us-gaap:IncomeLossIncludingPortionAttributableToNoncontrollingInterest."""
    lines = [('us-gaap:IncomeLossIncludingPortionAttributableToNoncontrollingInterest', INC, None, label),
             ('us-gaap:IncomeTaxExpenseBenefit', INC, None, 'Income tax provision'), ('us-gaap:ProfitLoss', INC, None, 'Net (loss) income')]
    if discontinued:
        lines.insert(2, ('us-gaap:IncomeLossFromDiscontinuedOperationsNetOfTax', INC, None, 'Discontinued operations'))
    facts = [(concept, D, value, None, '2025-01-01', 'USD', -6) for concept, value in (
        ('us-gaap:IncomeLossIncludingPortionAttributableToNoncontrollingInterest', pretax), ('us-gaap:IncomeTaxExpenseBenefit', tax),
        ('us-gaap:ProfitLoss', net))]
    return face({'income': (lines, None, None)}, facts)


class PretaxFromALabelledFaceLine(unittest.TestCase):
    """Coverage: Carvana's pretax income was blank in all 11 years: the face line is labelled so and tagged with net income
    including noncontrolling interests."""

    def run_pretax(self, statement):
        lines = {'pretax_income': {'values': {}, 'sources': {}}}
        gaps = [{'line': 'pretax_income', 'fiscal_year': 2025, 'reason': 'x'}]
        history._face_pretax(lines, [ENTRY], {ACC: statement}, gaps, 2)
        return lines['pretax_income'], gaps

    def test_a_line_labelled_before_income_taxes_that_ties_to_tax_and_net_income_is_carried_with_its_concept_stated(self):
        line, gaps = self.run_pretax(income_face(pretax=175e6, tax=0, net=175e6))
        self.assertEqual(line['values']['2025'], 175e6)
        self.assertEqual(line['sources']['2025']['concept'], 'us-gaap:IncomeLossIncludingPortionAttributableToNoncontrollingInterest')
        self.assertIn('income before income taxes', line['sources']['2025']['basis'])
        self.assertEqual(gaps, [])

    def test_a_line_that_does_not_tie_to_tax_plus_net_income_is_not_carried(self):
        line, gaps = self.run_pretax(income_face(pretax=175e6, tax=10e6, net=175e6))
        self.assertEqual(line['values'], {})
        self.assertEqual(len(gaps), 1)

    def test_a_statement_with_a_discontinued_operation_or_another_label_is_not_read(self):
        self.assertEqual(self.run_pretax(income_face(discontinued=True))[0]['values'], {})
        self.assertEqual(self.run_pretax(income_face(label='Net (loss) income'))[0]['values'], {})
        self.assertEqual(self.run_pretax(income_face(label='Net income attributable to noncontrolling interests before taxes'))[0]['values'], {})


if __name__ == '__main__':
    unittest.main()
