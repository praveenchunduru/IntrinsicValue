"""The failure classes of review-data-6, offline: invariants the collector checks on its own output, one test or more per
finding, and for each invariant a test that it fires.

B1/M1: shares outstanding include the exchangeable shares the filing counts with common, and the share check passes only
against the weighted shares. B2: a total carried beside its own parts equals their sum, or warns. M2: a captive finance
arm's debt is taken from the face lines that name it. M3: any balance figure is read only from a balance sheet that presents
the date. M4: the panel runs the same invariants on the output, so it flags the base code's four findings.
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
from test_data_review_4 import ASSETS, CURRENT, EQ, LIAB, D, P, balance, face  # noqa: E402

COMMON = 'us-gaap:CommonStockSharesOutstanding'
EXCHANGEABLE = 'ext:ExchangeableStockSharesOutstanding'
VOTING = 'ext:SpecialVotingStockSharesOutstanding'


def lululemon(common=111380000, exchangeable=5116000):
    """Lululemon FY2025: common 111,380,000 and 5,116,000 exchangeable shares (the economic equivalent of common shares, in
    the EPS denominator) and 5,116,000 special voting shares (no economic rights) on the parenthetical."""
    parenthetical = [(COMMON, EQ, None, 'Common stock, shares outstanding'), (EXCHANGEABLE, EQ, None, 'Exchangeable stock, shares outstanding'),
                     (VOTING, EQ, None, 'Special voting stock, shares outstanding')]
    facts = [(COMMON, D, common, None, None, 'shares', -3), (EXCHANGEABLE, D, exchangeable, None, None, 'shares', -3),
             (VOTING, D, exchangeable, None, None, 'shares', -3)]
    return balance([], facts, extra={'balance_parenthetical': (parenthetical, {}, {})})


WEIGHTED = {'cover': {'value': 110482671, 'date': '2026-03-11'}, 'weighted_basic': {'value': 118981000, 'accession': 'x'}}


class ExchangeableShares(unittest.TestCase):
    """B1: lululemon's count left out 5,116,000 exchangeable shares, 4.4% of the count, with no warning."""

    def count(self, references=WEIGHTED, **kwargs):
        statement = lululemon(**kwargs)
        counted = history.outstanding_shares({}, D, None, statement, references)
        return history._with_exchangeable(counted, {'a': statement}, D, references)

    def test_exchangeable_shares_the_filing_counts_with_common_are_in_the_count_and_named(self):
        counted = self.count()
        self.assertEqual(counted['value'], 111380000 + 5116000)
        self.assertEqual(counted['exchangeable_included'], [{'concept': EXCHANGEABLE, 'value': 5116000}])
        self.assertIn('ExchangeableStockSharesOutstanding 5,116,000', counted['basis'])
        self.assertIn('earnings per share', counted['basis'])

    def test_the_special_voting_class_has_no_economic_rights_and_is_not_counted(self):
        counted = self.count()
        self.assertNotIn(VOTING, [item['concept'] for item in counted['exchangeable_included']])
        self.assertEqual(counted['value'], 116496000)      # not 121,612,000

    def test_without_a_weighted_count_to_show_the_eps_counts_them_nothing_is_added(self):
        counted = self.count(references={'cover': {'value': 110482671, 'date': '2026-03-11'}})
        self.assertEqual(counted['value'], 111380000)
        self.assertIn('no weighted basic count', counted['exchangeable_not_added'])

    def test_where_the_weighted_count_is_nearer_the_common_alone_nothing_is_added(self):
        counted = self.count(references={'weighted_basic': {'value': 111000000, 'accession': 'x'}})
        self.assertEqual(counted['value'], 111380000)
        self.assertIn('no nearer', counted['exchangeable_not_added'])

    def test_the_record_carries_the_count_with_the_class_and_the_anchor_passes(self):
        gaap = {**_rows('Revenues', [(K26[0], K26[1], *Y25, 90e9)]),
                **_rows('CommonStockSharesOutstanding', [(K26[0], K26[1], None, D, 111380000)], unit='shares'),
                **_rows('WeightedAverageNumberOfSharesOutstandingBasic', [(K26[0], K26[1], *Y25, 118981000)], unit='shares')}
        line = record(gaap, faces={K26[0]: lululemon()})['lines']['shares_outstanding']
        self.assertEqual(line['values']['2025'], 116496000)
        source = line['sources']['2025']
        self.assertEqual(source['face_check']['status'], 'replaced')
        self.assertEqual(source['face_check']['companyfacts_reading'], 111380000)
        self.assertEqual(source['share_checks']['anchor']['outcome'], 'passed')
        self.assertNotIn('warnings', line)


class ShareAnchor(unittest.TestCase):
    """M1: the check says 'passed' only against the year's weighted shares; a count they do not bear out carries a warning."""

    def test_the_anchor_fires_on_a_count_the_weighted_shares_exceed_by_more_than_buybacks_explain(self):
        # Lululemon FY2025 without the class: 111.4 million against 119.0 million weighted, the prior count 116.2 million.
        result = history.share_anchor_check(111380000, WEIGHTED, 116166000)
        self.assertTrue(result['outcome'].startswith('warning'), result)
        self.assertIn('a class of shares that earns in the EPS may be missing', result['outcome'])

    def test_a_count_between_the_prior_count_and_this_one_passes(self):
        self.assertEqual(history.share_anchor_check(111380000, {'weighted_basic': {'value': 113.5e6}}, 116166000)['outcome'], 'passed')

    def test_a_count_with_weighted_shares_just_below_it_passes_for_unvested_restricted_stock(self):
        self.assertEqual(history.share_anchor_check(291584000, {'weighted_basic': {'value': 283349000}}, 288133000)['outcome'], 'passed')

    def test_with_no_prior_count_the_loose_margin_applies(self):
        self.assertEqual(history.share_anchor_check(100e6, {'weighted_basic': {'value': 103e6}})['outcome'], 'passed')
        self.assertTrue(history.share_anchor_check(100e6, {'weighted_basic': {'value': 112e6}})['outcome'].startswith('warning'))

    def test_the_cover_count_is_an_anchor_only_where_no_weighted_shares_are_tagged_and_the_count_is_not_from_it(self):
        refs = {'cover': {'value': 100e6, 'date': '2026-03-01'}}
        self.assertEqual(history.share_anchor_check(100.5e6, refs)['anchor'], 'cover')
        self.assertTrue(history.share_anchor_check(100.5e6, refs, from_cover=True)['outcome'].startswith('not run'))
        self.assertTrue(history.share_anchor_check(100.5e6, {})['outcome'].startswith('not run'))

    def test_weighted_shares_tagged_without_their_scale_are_no_anchor(self):
        # Hershey's 227,740 (thousands) and McDonald's 746 (millions) against counts in units.
        out = history.share_anchor_check(227030232, {'weighted_basic': {'value': 227740}, 'cover': {'value': 226.9e6}})
        self.assertEqual((out['anchor'], out['outcome']), ('cover', 'passed'))

    def test_a_weighted_count_on_another_split_basis_passes_with_the_factor_stated(self):
        out = history.share_anchor_check(123e6, {'weighted_basic': {'value': 254.1e6}}, None, [('2012-01-01', 2.0)])
        self.assertEqual(out['outcome'], 'passed')
        self.assertEqual(out['split_basis_factor'], 2.0)

    def test_the_line_carries_a_warning_and_the_bracket_stops_saying_passed(self):
        line = {'values': {'2024': 116166000, '2025': 111380000},
                'sources': {'2024': {'share_checks': {'bracket': 'passed', 'weighted_basic': {'value': 116e6}}},
                            '2025': {'share_checks': {'bracket': 'passed', 'weighted_basic': {'value': 118981000},
                                                      'cover': {'value': 110482671}}}}}
        history._share_anchors(line, [{'fiscal_year': 2024}, {'fiscal_year': 2025}], ())
        self.assertEqual(line['sources']['2024']['share_checks']['anchor']['outcome'], 'passed')
        self.assertTrue(line['sources']['2025']['share_checks']['bracket'].startswith('range only'))
        self.assertEqual([item['invariant'] for item in line['warnings']['2025']], ['share_anchor'])
        self.assertNotIn('2024', line['warnings'])


def lease_lines(total, parts, total_filing=K25, parts_filing=K26):
    names = ('operating_lease_liability', 'operating_lease_current', 'operating_lease_noncurrent')
    lines = {name: {'values': {}, 'sources': {}} for name in names + ('finance_lease_liability', 'finance_lease_current',
                                                                          'finance_lease_noncurrent', 'cash', 'cash_and_current_investments')}
    lines['operating_lease_liability']['values']['2025'] = total
    lines['operating_lease_liability']['sources']['2025'] = {'concept': 'us-gaap:OperatingLeaseLiability', 'accession': total_filing[0],
                                                             'filed': total_filing[1]}
    for name, concept, value in zip(names[1:], ('us-gaap:OperatingLeaseLiabilityCurrent', 'us-gaap:OperatingLeaseLiabilityNoncurrent'), parts):
        lines[name]['values']['2025'] = value
        lines[name]['sources']['2025'] = {'concept': concept, 'accession': parts_filing[0], 'filed': parts_filing[1]}
    return lines


class TotalsAgainstParts(unittest.TestCase):
    """B2: Dollar Tree's 2024-02-03 lease total, 6,960.6m in its own 10-K, against 899.8m + 3,042.3m in the next."""

    def test_parts_from_a_later_filing_restate_the_total_and_the_replaced_reading_is_named(self):
        lines = lease_lines(6960.6e6, (899.8e6, 3042.3e6))
        history._check_totals(lines, [{'fiscal_year': 2025}])
        line = lines['operating_lease_liability']
        self.assertEqual(line['values']['2025'], 3942.1e6)
        source = line['sources']['2025']
        self.assertEqual(source['restated_basis']['replaced_value'], 6960.6e6)
        self.assertEqual(source['accession'], K26[0])
        self.assertIn('pre-restatement basis', source['basis'])
        self.assertEqual([item['invariant'] for item in line['warnings']['2025']], ['total_vs_parts'])

    def test_parts_from_the_same_or_an_earlier_filing_leave_the_total_and_warn_on_all_three_lines(self):
        lines = lease_lines(6960.6e6, (899.8e6, 3042.3e6), parts_filing=K25)
        history._check_totals(lines, [{'fiscal_year': 2025}])
        self.assertEqual(lines['operating_lease_liability']['values']['2025'], 6960.6e6)
        for name in ('operating_lease_liability', 'operating_lease_current', 'operating_lease_noncurrent'):
            self.assertEqual([item['invariant'] for item in lines[name]['warnings']['2025']], ['total_vs_parts'], name)

    def test_a_total_that_is_the_sum_within_the_rounding_of_its_parts_does_not_warn(self):
        # Royal Caribbean's noncurrent 2,900m is to 0.1bn: 727 + 2,900 against a total of 3,658.
        lines = lease_lines(3658e6, (727e6, 2900e6))
        history._check_totals(lines, [{'fiscal_year': 2025}])
        self.assertEqual(lines['operating_lease_liability']['values']['2025'], 3658e6)
        self.assertNotIn('warnings', lines['operating_lease_liability'])

    def test_parts_of_nil_are_no_disagreement(self):
        # Chipotle 2018, before the lease standard: a total of 10.7m and no current or noncurrent liability.
        lines = lease_lines(10.74e6, (0, 0))
        history._check_totals(lines, [{'fiscal_year': 2025}])
        self.assertEqual(lines['operating_lease_liability']['values']['2025'], 10.74e6)
        self.assertNotIn('warnings', lines['operating_lease_liability'])

    def test_the_record_restates_the_total_from_the_later_filings_parts(self):
        gaap = {**_rows('Revenues', [(K25[0], K25[1], *Y24, 30e9), (K26[0], K26[1], *Y25, 17e9)]),
                **_rows('OperatingLeaseLiability', [(K25[0], K25[1], None, P, 6960.6e6)]),
                **_rows('OperatingLeaseLiabilityCurrent', [(K26[0], K26[1], None, P, 899.8e6)]),
                **_rows('OperatingLeaseLiabilityNoncurrent', [(K26[0], K26[1], None, P, 3042.3e6)])}
        annual = record(gaap)
        self.assertEqual(annual['lines']['operating_lease_liability']['values']['2024'], 3942.1e6)
        self.assertIn(('operating_lease_liability', 2024, 'total_vs_parts'),
                      [(item['line'], item['fiscal_year'], item['invariant']) for item in annual['invariant_warnings']])

    def test_cash_larger_than_cash_and_current_investments_for_the_same_date_warns_on_both_lines(self):
        lines = lease_lines(1, (1, 0))
        lines['cash']['values']['2025'], lines['cash']['sources']['2025'] = 183.1e6, {'accession': 'a'}
        lines['cash_and_current_investments']['values']['2025'] = 164.7e6
        lines['cash_and_current_investments']['sources']['2025'] = {'filing': 'b'}
        history._check_totals(lines, [{'fiscal_year': 2025}])
        for name in ('cash', 'cash_and_current_investments'):
            self.assertEqual([item['invariant'] for item in lines[name]['warnings']['2025']], ['cash_vs_cash_and_investments'])

    def test_the_panel_flags_a_total_that_is_not_its_parts_unless_the_line_warns(self):
        lines = {name: {'values': dict(line['values'])} for name, line in lease_lines(6960.6e6, (899.8e6, 3042.3e6)).items()}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_self_consistency(checks, [{'fiscal_year': 2025, 'end': D}], lines, {}, {})
        self.assertEqual([item['invariant'] for item in checks.result()['violations']], ['total_vs_parts'])
        lines['operating_lease_liability']['warnings'] = {'2025': [{'invariant': 'total_vs_parts', 'message': 'x'}]}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_self_consistency(checks, [{'fiscal_year': 2025, 'end': D}], lines, {}, {})
        self.assertEqual(checks.result()['violations'], [])


def carrier_faces(cash_concept='us-gaap:CashAndCashEquivalentsAtCarryingValue'):
    """Carrier 2022-12-31: the FY2023 10-K's balance sheet presents 2023 and 2022 (cash 3,520m); the FY2024 10-K's presents
    2024 and 2023, and its cash flow statement restates the 2022 closing cash to 3,298m (continuing operations)."""
    q, r, s = '2022-12-31', '2023-12-31', '2024-12-31'

    def facts(day, cash):
        return [(cash_concept, day, cash, None), ('us-gaap:AssetsCurrent', day, 5e9, None), ('us-gaap:Assets', day, 40e9, None),
                ('us-gaap:Liabilities', day, 30e9, None), ('us-gaap:StockholdersEquity', day, 10e9, None),
                ('us-gaap:LiabilitiesAndStockholdersEquity', day, 40e9, None)]
    lines = [(cash_concept, CURRENT, None, 'Cash and cash equivalents'), ('us-gaap:AssetsCurrent', CURRENT, 'totalLabel', 'Total current assets'),
             ('us-gaap:Assets', ASSETS, 'totalLabel', 'Total assets'), ('us-gaap:Liabilities', LIAB, 'totalLabel', 'Total liabilities'),
             ('us-gaap:StockholdersEquity', EQ, 'totalLabel', 'Total equity'),
             ('us-gaap:LiabilitiesAndStockholdersEquity', EQ, 'totalLabel', 'Total liabilities and equity')]
    older = face({'balance': (lines, {}, {})}, facts(q, 3520e6) + facts(r, 9852e6), accession='0000000003-24-000001',
                 filed='2024-02-14', report_date=r)
    newer = face({'balance': (lines, {}, {})}, facts(r, 9852e6) + facts(s, 1e9) + [
        (cash_concept, q, 3298e6, None), ('us-gaap:Assets', q, 40e9, None), ('us-gaap:StockholdersEquity', q, 10e9, None),
        ('us-gaap:LiabilitiesAndStockholdersEquity', q, 40e9, None)], accession='0000000003-25-000001', filed='2025-02-27', report_date=s)
    return older, newer


class BalanceFiguresFromPresentingBalanceSheets(unittest.TestCase):
    """M3: Carrier's plain cash line for FY2022 came from a later filing's cash flow statement, 3,298m against 3,520m."""

    def gaap(self, older=True):
        rows = [('0000000003-25-000001', '2025-02-27', None, '2022-12-31', 3298e6)]
        if older:
            rows.insert(0, ('0000000003-24-000001', '2024-02-14', None, '2022-12-31', 3520e6))
        return {**_rows('Revenues', [('0000000003-24-000001', '2024-02-14', *Y24, 14e9), ('0000000003-25-000001', '2025-02-27', *Y25, 14e9),
                                     ('0000000003-23-000001', '2023-02-15', '2022-01-01', '2022-12-31', 14e9)]),
                **_rows('CashAndCashEquivalentsAtCarryingValue', rows)}

    def test_the_plain_cash_line_is_read_from_the_filing_whose_balance_sheet_presents_the_date(self):
        older, newer = carrier_faces()
        line = record(self.gaap(), faces={older['accession']: older, newer['accession']: newer})['lines']['cash']
        self.assertEqual(line['values']['2022'], 3520e6)
        source = line['sources']['2022']
        self.assertEqual(source['accession'], older['accession'])
        self.assertEqual(source['unpresented_readings_left_out'][0]['value'], 3298e6)
        self.assertIn('does not present the date as a column', source['unpresented_readings_left_out'][0]['reason'])

    def test_where_only_the_unpresenting_filing_reads_the_date_the_line_is_a_stated_gap(self):
        older, newer = carrier_faces()
        annual = record(self.gaap(older=False), faces={older['accession']: older, newer['accession']: newer})
        self.assertNotIn('2022', annual['lines']['cash']['values'])
        reasons = [gap['reason'] for gap in annual['gaps'] if gap['line'] == 'cash' and gap['fiscal_year'] == 2022]
        self.assertTrue(reasons and 'does not present it as a column' in reasons[0], reasons)

    def test_where_no_filing_read_presents_the_date_the_figure_stands_with_a_warning(self):
        older, newer = carrier_faces()
        annual = record(self.gaap(older=False), faces={newer['accession']: newer})
        line = annual['lines']['cash']
        self.assertEqual(line['values']['2022'], 3298e6)
        self.assertTrue(line['sources']['2022']['no_balance_sheet_presents_the_date'])
        self.assertEqual([item['invariant'] for item in line['warnings']['2022']], ['unpresented_balance'])

    def test_a_concept_the_balance_sheet_does_not_present_as_a_line_is_not_filtered(self):
        older, newer = carrier_faces()
        readings, left, nowhere = history._presented_readings(
            [{'concept': 'us-gaap:OperatingLeaseLiability', 'accession': newer['accession'], 'filed': '2025-02-27', 'value': Decimal(1)}],
            {older['accession']: older, newer['accession']: newer}, '2022-12-31')
        self.assertEqual((len(readings), left, nowhere), (1, [], False))

    def test_the_panel_flags_a_figure_read_from_a_balance_sheet_that_does_not_present_the_date(self):
        older, newer = carrier_faces()
        read = {older['accession']: older, newer['accession']: newer}
        entry = {'fiscal_year': 2022, 'end': '2022-12-31', 'start': '2022-01-01'}
        lines = {'cash': {'kind': 'instant', 'values': {'2022': 3298e6},
                          'sources': {'2022': {'concept': 'us-gaap:CashAndCashEquivalentsAtCarryingValue', 'accession': newer['accession']}}}}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_self_consistency(checks, [entry], lines, read, {})
        self.assertEqual([item['invariant'] for item in checks.result()['violations']], ['face_value'])
        lines['cash']['warnings'] = {'2022': [{'invariant': 'unpresented_balance', 'message': 'x'}]}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_self_consistency(checks, [entry], lines, read, {})
        self.assertEqual(checks.result()['violations'], [])
        lines['cash']['values']['2022'], lines['cash']['sources']['2022']['accession'] = 3520e6, older['accession']
        del lines['cash']['warnings']
        checks = data_panel.Checks('X', 'history')
        data_panel.check_self_consistency(checks, [entry], lines, read, {})
        self.assertEqual(checks.result()['violations'], [])


class FinanceArmDebt(unittest.TestCase):
    """M2: CarMax presents its non-recourse notes (CarMax Auto Finance's securitization debt) on their own debt lines."""

    RECORD = {'value': 18022521000, 'lines': [
        {'concept': 'us-gaap:LongTermDebtCurrent', 'value': 217323000}, {'concept': 'ext:NonRecourseDebtCurrent', 'value': 544651000},
        {'concept': 'us-gaap:OtherLongTermDebtNoncurrent', 'value': 2006217000},
        {'concept': 'ext:NonRecourseDebtNonCurrent', 'value': 15254330000}]}

    def test_the_arms_debt_is_taken_from_the_lines_that_name_it_and_the_operating_companys_is_stated(self):
        found = history.captive_finance_debt(self.RECORD)
        self.assertEqual(found['value'], 544651000 + 15254330000)
        self.assertEqual(found['operating_company_debt'], 217323000 + 2006217000)
        self.assertEqual(set(found['lines']), {'ext:NonRecourseDebtCurrent', 'ext:NonRecourseDebtNonCurrent'})
        self.assertIn("the rest, 2,223,540,000, is the operating company's", found['basis'])

    def test_a_filer_with_no_line_naming_the_arm_has_none_and_the_basis_says_what_was_checked(self):
        plain = {'value': 5e9, 'lines': [{'concept': 'us-gaap:LongTermDebtNoncurrent', 'value': 5e9}]}
        self.assertIsNone(history.captive_finance_debt(plain))

    def test_the_panel_flags_a_basis_that_says_the_arm_is_not_separable_where_a_face_line_names_it(self):
        lines_ = [('us-gaap:LongTermDebtCurrent', LIAB, None, 'Current portion of long-term debt'),
                  ('ext:NonRecourseDebtNonCurrent', LIAB, None, 'Non-recourse notes payable, excluding current portion')]
        statement = balance(lines_, [(c, day, v, None) for day in (D, P) for c, v in (
            ('us-gaap:LongTermDebtCurrent', 217e6), ('ext:NonRecourseDebtNonCurrent', 15254e6))], accession='0000000004-26-000001')
        entry = {'fiscal_year': 2025, 'end': D, 'start': '2025-01-01'}
        debt = {'values': {'2025': 15471e6}, 'sources': {'2025': {'filing': statement['accession'],
                                                                  'captive_finance_debt': {'value': None, 'basis': 'not separated'}}}}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_self_consistency(checks, [entry], {'total_debt': debt}, {statement['accession']: statement}, {})
        self.assertEqual([item['invariant'] for item in checks.result()['violations']], ['honest_basis'])
        debt['sources']['2025']['captive_finance_debt']['value'] = 15254e6
        checks = data_panel.Checks('X', 'history')
        data_panel.check_self_consistency(checks, [entry], {'total_debt': debt}, {statement['accession']: statement}, {})
        self.assertEqual(checks.result()['violations'], [])


class PanelShareInvariants(unittest.TestCase):
    """M4: the panel's share invariants, which fire on lululemon's base-code output."""

    def run_panel(self, count, weighted, prior=None, warned=False, reason=None):
        statement = lululemon()
        entry = {'fiscal_year': 2025, 'end': D, 'start': '2025-01-01'}
        shares = {'values': {'2025': count}, 'sources': {'2025': {'exchangeable_not_added': reason} if reason else {}}}
        if prior:
            shares['values']['2024'] = prior
        if warned:
            shares['warnings'] = {'2025': [{'invariant': 'share_anchor', 'message': 'x'}]}
        gaap = _rows('WeightedAverageNumberOfSharesOutstandingBasic', [(K26[0], K26[1], '2025-01-01', D, weighted)], unit='shares')
        checks = data_panel.Checks('X', 'history')
        data_panel.check_self_consistency(checks, [entry], {'shares_outstanding': shares}, {'a': statement}, gaap)
        return sorted(item['invariant'] for item in checks.result()['violations'])

    def test_a_count_that_leaves_out_the_exchangeable_class_is_flagged_by_class_and_by_anchor(self):
        self.assertEqual(self.run_panel(111380000, 118981000, prior=116166000), ['share_anchor', 'share_class'])

    def test_the_count_with_the_class_passes(self):
        self.assertEqual(self.run_panel(116496000, 118981000, prior=121282000), [])

    def test_a_warning_or_a_stated_reason_on_the_line_answers_the_flags(self):
        self.assertEqual(self.run_panel(111380000, 118981000, prior=116166000, warned=True), [])
        self.assertEqual(self.run_panel(111380000, 111e6, reason='the weighted shares are no nearer'), [])


CLASS_AXIS = 'us-gaap:StatementClassOfStockAxis'


def regeneron(treasury=28.2e6, common=136.0e6, class_a=1.8e6):
    """Regeneron 2024-12-31: common stock on the equity-components axis 136.0m (issued: treasury shares are presented once,
    28.2m), class A 1.8m by class; outstanding is 109.6m, the cover count 109.3m."""
    parenthetical = [('us-gaap:CommonStockSharesOutstanding', EQ, None, 'Common stock, shares outstanding'),
                     ('us-gaap:TreasuryStockCommonShares', EQ, None, 'Treasury stock, shares')]
    facts = [('us-gaap:CommonStockSharesOutstanding', D, class_a, {CLASS_AXIS: 'us-gaap:CommonClassAMember'}, None, 'shares', -5),
             ('us-gaap:CommonStockSharesOutstanding', D, common, {'us-gaap:StatementEquityComponentsAxis': 'us-gaap:CommonStockMember'},
              None, 'shares', -5),
             ('us-gaap:TreasuryStockCommonShares', D, treasury, None, None, 'shares', -5)]
    members = {CLASS_AXIS: {'us-gaap:CommonClassAMember'}}
    return balance([], facts, extra={'balance_parenthetical': (parenthetical, members, {})})


class ShareClassesAndTreasury(unittest.TestCase):
    """m2 (REGN): treasury presented once beside classes; m1 (TSN): the stated reason does not claim a conversion ratio."""

    REFERENCES = {'cover': {'value': 109324682, 'date': '2025-01-23'}, 'weighted_basic': {'value': 107.9e6, 'accession': 'x'}}

    def test_the_count_is_the_common_stock_less_treasury_plus_the_class_where_only_that_candidate_ties(self):
        counted = history.outstanding_shares({}, D, None, regeneron(), self.REFERENCES)
        self.assertEqual(counted['value'], 136.0e6 - 28.2e6 + 1.8e6)
        self.assertEqual(counted['status'], 'classes')
        self.assertIn('less 28,200,000 treasury shares', counted['basis'])
        self.assertIn('Of the two candidates only this one', counted['basis'])

    def test_no_independent_reference_means_no_count(self):
        counted = history.outstanding_shares({}, D, None, regeneron(), {})
        self.assertIsNone(counted['value'])

    def test_a_count_where_both_candidates_tie_is_not_carried(self):
        # Treasury of 0.5m: with and without it lie within 3% of the cover count.
        counted = history.outstanding_shares({}, D, None, regeneron(treasury=0.5e6, common=108e6), self.REFERENCES)
        self.assertIsNone(counted['value'])

    def test_classes_that_earn_different_amounts_are_not_added_and_the_reason_claims_no_conversion_ratio(self):
        parenthetical = [('us-gaap:CommonStockSharesOutstanding', EQ, None, 'Common stock, shares outstanding')]
        facts = [('us-gaap:CommonStockSharesOutstanding', D, 285e6, {CLASS_AXIS: 'us-gaap:CommonClassAMember'}, None, 'shares', -6),
                 ('us-gaap:CommonStockSharesOutstanding', D, 70e6, {CLASS_AXIS: 'us-gaap:CommonClassBMember'}, None, 'shares', -6),
                 ('us-gaap:EarningsPerShareBasic', D, 2.04, {CLASS_AXIS: 'us-gaap:CommonClassAMember'}, '2025-01-01', 'USD/shares', 2),
                 ('us-gaap:EarningsPerShareBasic', D, 1.84, {CLASS_AXIS: 'us-gaap:CommonClassBMember'}, '2025-01-01', 'USD/shares', 2)]
        members = {CLASS_AXIS: {'us-gaap:CommonClassAMember', 'us-gaap:CommonClassBMember'}}
        statement = balance([], facts, extra={'balance_parenthetical': (parenthetical, members, {})})
        counted = history.outstanding_shares({}, D, None, statement, self.REFERENCES)
        self.assertEqual(counted['status'], 'gap')
        self.assertNotIn('convert at different rates', counted['reason'])
        self.assertIn('state no conversion ratio', counted['reason'])


class BalanceIdentity(unittest.TestCase):
    """Assets less liabilities is equity including noncontrolling interests: a difference warns (lines from different bases)."""

    def lines(self, assets, liabilities, equity):
        out = {}
        for name, value in (('assets', assets), ('liabilities', liabilities), ('equity_including_noncontrolling', equity)):
            out[name] = {'values': {'2025': value}, 'sources': {'2025': {'accession': 'a-' + name}}}
        out.update(lease_lines(1, (1, 0)))
        return out

    def test_a_difference_beyond_half_a_percent_warns_once_on_the_equity_line(self):
        lines = self.lines(100e9, 60e9, 30e9)      # 10bn: a restated liabilities line against an older assets line
        history._check_totals(lines, [{'fiscal_year': 2025}])
        self.assertEqual([item['invariant'] for item in lines['equity_including_noncontrolling']['warnings']['2025']], ['balance_identity'])
        self.assertNotIn('warnings', lines['assets'])

    def test_a_balance_sheet_that_adds_up_does_not_warn(self):
        lines = self.lines(100e9, 60e9, 40.1e9)
        history._check_totals(lines, [{'fiscal_year': 2025}])
        self.assertNotIn('warnings', lines['equity_including_noncontrolling'])


CAG_RESTATEMENTS = [{'line': 'revenue', 'fiscal_year': 2025, 'kind': 'restatement', 'value_used': 11838.2e6,
                     'latest': {'value': 11838.2e6, 'accession': 'B', 'filed': '2026-02-01'},
                     'versions': [{'value': 15843.6e6, 'accession': 'A', 'filed': '2025-02-01'},
                                  {'value': 11838.2e6, 'accession': 'B', 'filed': '2026-02-01'}]}]


class BasisMix(unittest.TestCase):
    """A balance line read from a filing earlier than the one whose restated income lines the year uses (Conagra FY2014:
    goodwill 7,828.5m as its own 10-K presented it, revenue 15,843.6m then and 11,838.2m after the Private Brands recast)."""

    def lines(self, filed='2025-02-01', accession='A'):
        return {'goodwill': {'kind': 'instant', 'values': {'2025': 7828.5e6}, 'sources': {'2025': {'accession': accession, 'filed': filed}}},
                'revenue': {'kind': 'duration', 'values': {'2025': 11838.2e6}, 'sources': {'2025': {'accession': 'B', 'filed': '2026-02-01'}}}}

    def test_the_balance_line_from_the_earlier_filing_warns_and_names_both_filings(self):
        lines = self.lines()
        history._check_basis_mix(lines, [{'fiscal_year': 2025}], {}, CAG_RESTATEMENTS)
        warning = lines['goodwill']['warnings']['2025'][0]
        self.assertEqual(warning['invariant'], 'basis_mix')
        for text in ('from A', 'filed 2025-02-01', 'earlier than B', '15,843,600,000', '11,838,200,000', 'pre-restatement basis'):
            self.assertIn(text, warning['message'])
        self.assertNotIn('warnings', lines['revenue'])      # an income line is not a balance line

    def test_a_balance_line_from_the_restating_filing_does_not_warn(self):
        lines = self.lines(filed='2026-02-01', accession='B')
        history._check_basis_mix(lines, [{'fiscal_year': 2025}], {}, CAG_RESTATEMENTS)
        self.assertNotIn('warnings', lines['goodwill'])

    def test_a_correction_below_one_percent_or_a_rounding_is_no_recast(self):
        small = [dict(CAG_RESTATEMENTS[0], value_used=15843.6e6 * 1.005, latest={'value': 15843.6e6 * 1.005, 'accession': 'B', 'filed': '2026-02-01'},
                      versions=[CAG_RESTATEMENTS[0]['versions'][0], {'value': 15843.6e6 * 1.005, 'accession': 'B', 'filed': '2026-02-01'}])]
        lines = self.lines()
        history._check_basis_mix(lines, [{'fiscal_year': 2025}], {}, small)
        self.assertNotIn('warnings', lines['goodwill'])
        rounding = [dict(CAG_RESTATEMENTS[0], kind='rounding')]
        history._check_basis_mix(lines, [{'fiscal_year': 2025}], {}, rounding)
        self.assertNotIn('warnings', lines['goodwill'])

    def test_the_filing_date_of_a_face_derived_line_comes_from_its_face(self):
        lines = {'total_debt': {'kind': 'instant', 'values': {'2025': 1}, 'sources': {'2025': {'filing': 'A'}}}}
        history._check_basis_mix(lines, [{'fiscal_year': 2025}], {'A': {'filed': '2025-02-01'}}, CAG_RESTATEMENTS)
        self.assertEqual(lines['total_debt']['warnings']['2025'][0]['invariant'], 'basis_mix')

    def test_the_panel_flags_the_line_unless_it_warns(self):
        lines = self.lines()
        entry = {'fiscal_year': 2025, 'end': D, 'start': '2025-01-01'}
        checks = data_panel.Checks('X', 'history')
        data_panel.check_self_consistency(checks, [entry], lines, {}, {}, CAG_RESTATEMENTS)
        self.assertEqual([item['invariant'] for item in checks.result()['violations']], ['basis_mix'])
        history._check_basis_mix(lines, [{'fiscal_year': 2025}], {}, CAG_RESTATEMENTS)
        checks = data_panel.Checks('X', 'history')
        data_panel.check_self_consistency(checks, [entry], lines, {}, {}, CAG_RESTATEMENTS)
        self.assertEqual(checks.result()['violations'], [])

    def test_the_record_warns_the_balance_lines_of_a_restated_year(self):
        gaap = {**_rows('Revenues', [(K25[0], K25[1], *Y24, 30e9), (K26[0], K26[1], *Y24, 17e9)]),
                **_rows('Assets', [(K25[0], K25[1], None, P, 50e9)])}
        annual = record(gaap)
        self.assertIn(('assets', 2024, 'basis_mix'), [(w['line'], w['fiscal_year'], w['invariant']) for w in annual['invariant_warnings']])


if __name__ == '__main__':
    unittest.main()
