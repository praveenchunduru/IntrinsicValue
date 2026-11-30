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


class FalseWarningTests(unittest.TestCase):
    """M4: Page-break warnings and revenue-note stand-in warnings only fire when factually true."""

    COMPANY = {'cik': 1234, 'ticker': 'ZZZ', 'issuer': 'Zed Co'}
    ROW = {'accessionNumber': '0000001234-26-000001', 'form': '10-K', 'filingDate': '2026-02-01', 'reportDate': '2025-12-31',
           'primaryDocument': 'main.htm'}

    def test_grants_table_after_long_navigation_bar_triggers_no_page_break_warning(self):
        nav = ['Introduction', 'Board of Directors', 'Corporate Governance', 'The Company',
               'Compensation-Related Matters', 'Other Matters']
        pages = []
        for page_no in range(1, 7):
            pages += [' '.join([PROSE] * 3), '2026 Proxy Statement and Notice of Annual Meeting', str(page_no)] + nav
        table = '\n'.join([
            'Summary Compensation Table', 'Name and Principal Position', 'Year Salary Total',
            'Jane Roe 2025 500,000 900,000', '(1) Base salary paid during fiscal 2025.',
        ])
        after_break = '\n'.join(['2026 Proxy Statement and Notice of Annual Meeting', '81'] + nav + [
            '2025 Grants of Plan-Based Awards', PROSE,
        ])
        text = '\n'.join(pages + [table, after_break])
        start = text.index('Summary Compensation Table')
        end = text.index('2026 Proxy Statement and Notice of Annual Meeting\n81')
        found = collector(StubCache(text))
        doc = {'doc_id': 'D1', 'role': 'proxy', 'ticker': 'ZZZ', 'form': 'DEF 14A', 'sections': []}
        found.texts['D1'] = text
        entry = found.section(doc, 'summary_compensation_table', start, end, 'Summary Compensation Table',
                              'a heading', check_content=False, check_kind=False)
        self.assertIsNotNone(entry)
        self.assertNotIn('warnings', entry, entry.get('warnings'))

    def test_recurring_bare_domain_footer_is_furniture_and_skipped_before_grants_table(self):
        url = 'investors.example-corp.com'
        nav = ['CORPORATE', 'GOVERNANCE', 'EXECUTIVE', 'COMPENSATION', 'PROPOSALS', 'APPENDICES', 'TABLE OF CONTENTS']
        pages = []
        for page_no in range(1, 6):
            pages += [' '.join([PROSE] * 3)] + nav + [url, str(page_no)]
        table = '\n'.join([
            'Summary Compensation Table', 'Name and Principal Position', 'Year Salary Total',
            'Jane Roe 2025 500,000 900,000', '(1) Base salary paid during fiscal 2025.',
        ])
        after_break = '\n'.join(nav + [url, '59', '●', 'Grants of Plan-Based Awards Table', PROSE])
        text = '\n'.join(pages + [table, after_break])
        self.assertIn(url, D.page_layout(text)[1])
        start = text.index('Summary Compensation Table')
        end = text.index('\n'.join(nav + [url, '59']))
        found = collector(StubCache(text))
        doc = {'doc_id': 'D1', 'role': 'proxy', 'ticker': 'ZZZ', 'form': 'DEF 14A', 'sections': []}
        found.texts['D1'] = text
        entry = found.section(doc, 'summary_compensation_table', start, end, 'Summary Compensation Table',
                              'a heading', check_content=False, check_kind=False)
        self.assertIsNotNone(entry)
        self.assertNotIn('warnings', entry, entry.get('warnings'))

    def test_combined_segments_and_disaggregated_revenue_note_carries_no_unmatched_revenue_warning(self):
        body = ' '.join([PROSE] * 8)
        rows = [
            'Notes to Consolidated Financial Statements',
            'Note 1. Summary of Significant Accounting Policies', body,
            'Note 2. Leases', body,
            'Note 3. Debt', body,
            'Note 4. Segments and Disaggregated Revenue',
            'Revenue by segment and product category is disaggregated in the table below. ' + body,
            'Item 9. Changes in and Disagreements with Accountants',
        ]
        text = '\n'.join(rows)
        found = collector(StubCache(text))
        doc = {'doc_id': 'D1', 'role': 'annual_report', 'ticker': 'ZZZ', 'form': '10-K', 'sections': [], 'url': 'u'}
        found.texts['D1'] = text
        found.notes(doc, text, {}, 'annual_report', self.COMPANY, self.ROW, ['segment_note', 'revenue_note'])
        rev = next(s for s in doc['sections'] if s['key'] == 'revenue_note')
        self.assertEqual(rev.get('same_as'), 'segment_note')
        self.assertNotIn('warnings', rev, rev.get('warnings'))

    def test_segment_only_stand_in_revenue_note_still_carries_stand_in_warning(self):
        body = ' '.join([PROSE] * 8)
        rows = [
            'Notes to Consolidated Financial Statements',
            'Note 1. Summary of Significant Accounting Policies', body,
            'Note 2. Leases', body,
            'Note 3. Debt', body,
            'Note 4. Segment Reporting',
            'Revenues classified by product line and geographic region are shown below. ' + body,
            'Item 9. Changes in and Disagreements with Accountants',
        ]
        text = '\n'.join(rows)
        found = collector(StubCache(text))
        doc = {'doc_id': 'D1', 'role': 'annual_report', 'ticker': 'ZZZ', 'form': '10-K', 'sections': [], 'url': 'u'}
        found.texts['D1'] = text
        found.notes(doc, text, {}, 'annual_report', self.COMPANY, self.ROW, ['segment_note', 'revenue_note'])
        rev = next(s for s in doc['sections'] if s['key'] == 'revenue_note')
        self.assertEqual(rev.get('same_as'), 'segment_note')
        self.assertTrue(any('no note titled for revenue was matched' in w for w in rev.get('warnings', [])))


class CorePayTableRecoveryTests(unittest.TestCase):
    """m1: Recover SCTs where page-break cell styles or column [h] earnings headers cut or overran the table."""

    def test_case_style_separates_numeric_cells_from_sentence_case_headings(self):
        self.assertEqual(D._case_style('$'), 'numeric')
        self.assertEqual(D._case_style('164,021'), 'numeric')
        self.assertEqual(D._case_style('Grants of plan-based awards for 2025*'), 'other')

    def test_header_row_cell_does_not_reach_across_a_page_break(self):
        text = '\n'.join([
            'Jane Roe', '$', '164,021', '51', 'Table of Contents', 'EXECUTIVE COMPENSATION',
            'Grants of plan-based awards for 2025*', 'Estimated Future Payouts',
        ])
        lines = list(D._heading_lines(text))
        idx = next(i for i, (_, _, l) in enumerate(lines) if l.startswith('Grants of plan-based'))
        self.assertFalse(D._header_row_cell(lines, idx, text))

    def test_nonqualified_deferred_compensation_earnings_column_is_not_a_proxy_boundary(self):
        self.assertFalse(D._PROXY_BOUNDARY.match('Nonqualified Deferred Compensation Earnings($)'))
        self.assertFalse(D._PROXY_BOUNDARY.match('Non-Qualified Deferred Compensation Earnings'))
        # The Item 402(i) table title itself still ends the preceding section.
        self.assertTrue(D._PROXY_BOUNDARY.match('Nonqualified Deferred Compensation'))
        self.assertTrue(D._PROXY_BOUNDARY.match('2025 Nonqualified Deferred Compensation Table'))


class SafeGapRecoveryTests(unittest.TestCase):
    """m2, m3, m5: CD&A bulleted line before committee report, Product Sales note, interior litigation note,
    and Equity-Based Compensation LTI heading."""

    COMPANY = {'cik': 1234, 'ticker': 'ZZZ', 'issuer': 'Zed Co'}
    ROW = {'accessionNumber': '0000001234-26-000001', 'form': '10-K', 'filingDate': '2026-02-01', 'reportDate': '2025-12-31',
           'primaryDocument': 'main.htm'}

    def test_cdna_end_does_not_join_preceding_bullet_onto_committee_report(self):
        text = '\n'.join([
            'Committee oversight', '•', 'Assessment considers program design and payouts',
            'Compensation Committee report',
            'We have reviewed and discussed the Compensation Discussion and Analysis with management.',
        ])
        lines = list(D._heading_lines(text))
        bullet_idx = next(i for i, (_, _, l) in enumerate(lines) if l.startswith('Assessment considers'))
        report_idx = next(i for i, (_, _, l) in enumerate(lines) if l == 'Compensation Committee report')
        self.assertFalse(D._cdna_end(lines, bullet_idx, text))
        self.assertTrue(D._cdna_end(lines, report_idx, text))

    def test_product_sales_title_matches_revenue_note(self):
        pattern = dict(D.NOTE_KEYS)['revenue_note']
        self.assertTrue(D._note_matches('revenue_note', pattern, 'Product Sales'))
        self.assertFalse(D._note_matches('revenue_note', pattern, 'Cost of Product Sales'))

    def test_interior_contiguous_note_over_quarter_of_notes_is_kept(self):
        short_body = ' '.join([PROSE] * 6)
        long_body = ' '.join([PROSE] * 140)
        rows = ['Notes to Consolidated Financial Statements']
        for n in range(1, 9):
            title = 'Legal Matters' if n == 7 else f'Topic {n}'
            rows += [f'Note {n}. {title}', long_body if n == 7 else short_body]
        rows.append('Item 9. Changes in and Disagreements with Accountants')
        text = '\n'.join(rows)
        found = collector(StubCache(text))
        doc = {'doc_id': 'D1', 'role': 'annual_report', 'ticker': 'ZZZ', 'form': '10-K', 'sections': [], 'url': 'u'}
        found.texts['D1'] = text
        found.notes(doc, text, {}, 'annual_report', self.COMPANY, self.ROW, ['commitments_note'])
        secs = [s for s in doc['sections'] if s['key'] == 'commitments_note']
        self.assertEqual(len(secs), 1)
        self.assertIn('Legal Matters', secs[0]['title'])

    def test_equity_based_compensation_matches_long_term_incentive(self):
        lti_core = next(core for key, core, _, _ in D.CDNA_TOPICS if key == 'long_term_incentive')
        self.assertTrue(D._topic_heading('Equity-Based Compensation', lti_core))
        self.assertTrue(D._TOPIC_OWN['long_term_incentive'].match('Equity-Based Compensation'))


class CrossSetWarningHonestyTests(unittest.TestCase):
    """Additional warning-honesty checks found during cross-set audit."""

    COMPANY = {'cik': 1234, 'ticker': 'ZZZ', 'issuer': 'Zed Co'}
    ROW = {'accessionNumber': '0000001234-26-000001', 'form': '10-K', 'filingDate': '2026-02-01', 'reportDate': '2025-12-31',
           'primaryDocument': 'main.htm'}

    def test_option_and_share_based_awards_table_follows_sct_with_no_warning(self):
        self.assertTrue(D._RUN_INTO['summary_compensation_table'].match('Outstanding Option-Based and Share-Based Awards'))

    def test_wrapped_next_section_heading_or_banner_over_grants_after_break_carries_no_warning(self):
        footer = 'Acme Widgets Corporation 2026 Proxy Statement 47'
        table = '\n'.join(['Summary Compensation Table', 'Name Year Salary Total', 'Jane Roe 2025 500,000 900,000'])
        for after in (
            ['Other Executive Compensation Information and Tables', '2025 Grants of Plan-Based Awards', PROSE],
            ['COMPENSATION', 'DISCUSSION AND ANALYSIS', PROSE],
        ):
            text = '\n'.join([table, footer] + after)
            end = text.index(after[0])
            found = collector(StubCache(text))
            doc = {'doc_id': 'D1', 'role': 'proxy', 'ticker': 'ZZZ', 'form': 'DEF 14A', 'sections': []}
            found.texts['D1'] = text
            entry = found.section(doc, 'summary_compensation_table', 0, end, 'Summary Compensation Table',
                                  'a heading', check_content=False, check_kind=False)
            self.assertIsNotNone(entry)
            self.assertNotIn('warnings', entry, entry.get('warnings'))

    def test_segment_and_other_revenue_information_note_carries_no_unmatched_revenue_warning(self):
        body = ' '.join([PROSE] * 8)
        rows = [
            'Notes to Consolidated Financial Statements',
            'Note 1. Summary of Significant Accounting Policies', body,
            'Note 2. Leases', body,
            'Note 3. Debt', body,
            'Note 4. Segment, Geographic and Other Revenue Information', body,
            'Item 9. Changes in and Disagreements with Accountants',
        ]
        text = '\n'.join(rows)
        found = collector(StubCache(text))
        doc = {'doc_id': 'D1', 'role': 'annual_report', 'ticker': 'ZZZ', 'form': '10-K', 'sections': [], 'url': 'u'}
        found.texts['D1'] = text
        found.notes(doc, text, {}, 'annual_report', self.COMPANY, self.ROW, ['segment_note', 'revenue_note'])
        rev = next(s for s in doc['sections'] if s['key'] == 'revenue_note')
        self.assertEqual(rev.get('same_as'), 'segment_note')
        self.assertNotIn('warnings', rev, rev.get('warnings'))


if __name__ == '__main__':
    unittest.main()
