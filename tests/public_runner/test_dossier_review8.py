"""Fix 8 of the dossier collector: review 7's non-core boundary findings (M1-M3), false warnings (M4) and safe gap
recoveries. Each test names the layout class and uses a small invented fixture. Offline."""
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from investmentideas import dossier as D  # noqa: E402
from investmentideas import filing_structure as F  # noqa: E402
from test_dossier_review6 import PROSE, StubCache, collector, doubts_for  # noqa: E402


class SupplierFinanceNoteTests(unittest.TestCase):
    """M1: An ASC 405-50 supplier-finance (trade-payables) note is not a debt note."""

    def test_explicit_supplier_financing_title_is_excluded_from_debt(self):
        body = ' '.join([PROSE] * 6)
        notes = [
            {'number': 4, 'title': 'LONG-TERM DEBT', 'start_char': 0, 'end_char': 100},
            {'number': 5, 'title': 'SUPPLIER FINANCING ARRANGEMENTS', 'start_char': 100, 'end_char': 200},
        ]
        text = body[:100].ljust(100) + body[:100].ljust(100)
        topics = D.classify_note_topics(notes, text)
        self.assertEqual([n['number'] for n in topics['debt_note']], [4])

    def test_generic_financing_arrangements_note_about_supplier_payables_is_excluded_from_debt(self):
        debt_text = ('4. LONG-TERM DEBT\nOur senior notes and revolving credit facility carry fixed and floating rates. '
                     + ' '.join([PROSE] * 4) + '\n')
        sf_text = ('5. FINANCING ARRANGEMENTS\nSupplier Financing Arrangements\n'
                   'Certain suppliers use third-party services to finance invoices under our accounts payable programs. '
                   'We have no direct financial relationship with those institutions. Obligations confirmed under our '
                   'supplier finance program were $250 million at year end.\n')
        text = debt_text + sf_text
        notes = [
            {'number': 4, 'title': 'LONG-TERM DEBT', 'start_char': 0, 'end_char': len(debt_text)},
            {'number': 5, 'title': 'FINANCING ARRANGEMENTS', 'start_char': len(debt_text), 'end_char': len(text)},
        ]
        topics = D.classify_note_topics(notes, text)
        self.assertEqual([n['number'] for n in topics['debt_note']], [4])

    def test_generic_financing_arrangements_note_with_real_debt_facilities_is_kept(self):
        debt_text = ('5. FINANCING ARRANGEMENTS\nOur long-term debt consists of $500 million of senior unsecured notes '
                     'and borrowings under our revolving credit facility. ' + PROSE + '\n')
        notes = [{'number': 5, 'title': 'FINANCING ARRANGEMENTS', 'start_char': 0, 'end_char': len(debt_text)}]
        topics = D.classify_note_topics(notes, debt_text)
        self.assertEqual([n['number'] for n in topics['debt_note']], [5])


class OwnershipMidTableTests(unittest.TestCase):
    """M2: Ownership heading forms and rejecting interior table sub-header cells such as '5% Owners'."""

    def test_information_on_stock_ownership_and_voting_securities_match_ownership_head(self):
        for title in (
            'Information on Stock Ownership',
            'Voting Securities of Directors, Officers, and Greater than 5% Owners',
            'PRINCIPAL SHAREHOLDERS AND STOCK OWNERSHIP BY MANAGEMENT',
        ):
            self.assertTrue(D._OWNERSHIP_HEAD.match(title), title)

    def test_ownership_span_starts_at_section_heading_not_interior_five_percent_row(self):
        html = (
            '<html><body>'
            '<h2>Information on Stock Ownership</h2>'
            '<h3>Voting Securities of Directors, Officers, and Greater than 5% Owners</h3>'
            '<p>The table below shows shares of common stock beneficially owned as of July 1, 2026 by greater than '
            '5% owners, directors, and executive officers.</p>'
            '<table>'
            '<tr><td>Name</td><td>Number of Shares</td><td>Percent of Class</td></tr>'
            '<tr><td></td><td>(#)</td><td>(%)</td></tr>'
            '<tr><td colspan="3"><b>5% Owners</b></td></tr>'
            '<tr><td>Alpha Asset Management, Inc.</td><td>12,450,000</td><td>11.2%</td></tr>'
            '<tr><td>All directors and executive officers as a group (12 persons)</td><td>1,200,000</td><td>1.1%</td></tr>'
            '</table>'
            '<h2>Delinquent Section 16(a) Reports</h2>'
            '<p>' + PROSE + '</p>'
            '</body></html>'
        )
        text, structure = F.parse(html)
        F.register(text, structure)
        lines = list(D._heading_lines(text))
        span = D._ownership_span(text, lines, frozenset(), structure)
        self.assertIsNotNone(span)
        self.assertEqual(span[0], text.index('Information on Stock Ownership'))
        self.assertLess(span[0], text.index('5% Owners'))

    def test_interior_five_percent_row_under_unit_headers_triggers_start_warning_if_passed_to_doubts(self):
        text = '\n'.join([
            'Number of Shares', 'Percent of Class', '(#)', '(%)',
            '5% Owners', 'Alpha Asset Management 12,450,000 11.2%',
            'All directors and executive officers as a group 1,200,000 1.1%',
            'Delinquent Section 16(a) Reports', PROSE,
        ])
        lines = list(D._heading_lines(text))
        first = next(i for i, (_, _, l) in enumerate(lines) if l == '5% Owners')
        after = next(i for i, (_, _, l) in enumerate(lines) if l == 'Delinquent Section 16(a) Reports')
        doubts = D.topic_boundary_doubts(text, lines, 'beneficial_ownership', first, after, False, after)
        self.assertIn(D.BOUNDARY_START_WARNING, doubts)


class ExecutiveSummaryCalloutTests(unittest.TestCase):
    """M3: Executive summary bulleted callout does not beat the body LTI section; LTI spans RSU subheadings."""

    def test_compensation_of_chief_executive_officer_without_article_matches_cdna_other(self):
        self.assertTrue(D._CDNA_OTHER.match('Compensation of Chief Executive Officer'))
        self.assertTrue(D._CDNA_OTHER.match('2025 Compensation of Named Executive Officers'))

    def test_body_lti_section_beats_executive_summary_bulleted_design_callout(self):
        body = ' '.join([PROSE] * 8)
        lti_body = ('The largest component of our program consists of long-term equity incentive awards granted under '
                    'our plan with three-year performance metrics and vesting goals. ' + body)
        rsu_body = ('The restricted stock units vest ratably over a three-year period subject to continued service. '
                    + body)
        html = (
            '<html><body>'
            '<h1>Compensation Discussion and Analysis</h1>'
            '<h2>Executive Summary</h2>'
            '<p>' + body + '</p>'
            '<p>▶</p>'
            '<p><b>Long-Term Incentive Program Design</b></p>'
            '<p>The mix of equity incentive awards consisted of 50% PSUs and 50% RSUs tied to performance goals '
            'and three-year vesting metrics.</p>'
            '<h3>Compensation of Chief Executive Officer</h3>'
            '<p>' + body + '</p>'
            '<h2>Annual Cash Incentives</h2>'
            '<p>Target bonus metrics and performance goals for 2025. ' + body + '</p>'
            '<h2><b>Long-Term Incentives</b></h2>'
            '<p>' + lti_body + '</p>'
            '<h2><b>2025 RSUs</b></h2>'
            '<p>' + rsu_body + '</p>'
            '<h2><b>Special Incentives in Connection with Strategic Initiatives</b></h2>'
            '<p>' + body + '</p>'
            '<h2>Compensation Committee Report</h2>'
            '<p>' + PROSE + '</p>'
            '</body></html>'
        )
        text, structure = F.parse(html)
        F.register(text, structure)
        found, _, _, _ = D.proxy_sections(text)
        self.assertIn('long_term_incentive', found)
        start, _, _, full_end, _, _ = found['long_term_incentive']
        self.assertEqual(start, text.index('Long-Term Incentives'))
        self.assertEqual(full_end, text.index('Special Incentives in Connection with Strategic Initiatives'))

    def test_bulleted_callout_start_is_not_confirmed_in_topic_boundary_doubts(self):
        text = '\n'.join([
            'Executive Summary', '▶', 'Long-Term Incentive Program Design',
            'The mix of equity awards consisted of 50% PSUs and 50% RSUs.',
            'Shareholder Outreach', PROSE,
        ])
        lines = list(D._heading_lines(text))
        first = next(i for i, (_, _, l) in enumerate(lines) if l == 'Long-Term Incentive Program Design')
        after = next(i for i, (_, _, l) in enumerate(lines) if l == 'Shareholder Outreach')
        doubts = D.topic_boundary_doubts(text, lines, 'long_term_incentive', first, after, False, after)
        self.assertIn(D.BOUNDARY_START_WARNING, doubts)


if __name__ == '__main__':
    unittest.main()
