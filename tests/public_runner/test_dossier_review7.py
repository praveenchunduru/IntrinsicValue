"""Fix 7 of the dossier collector: review 6's two blockers, its five silent non-core sections and its false warnings.
Each test names the class of filing the finding came from and uses a small invented fixture. Offline."""
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from investmentideas import dossier as D  # noqa: E402
from investmentideas import filing_structure as F  # noqa: E402
from test_dossier_review6 import PROSE, StubCache, collector, doubts_for  # noqa: E402

LONG_TAB = 'Certain Relationships and Related Person Transactions'
TABS = ['Proxy Summary', 'Corporate Governance and Board Matters', 'Director Compensation', 'Executive Compensation',
        'Audit-Related Matters', 'Items to Be Voted On', 'Information About Voting', LONG_TAB, 'Other Information']


def paged(pages, furniture, body=None):
    """A document of ``pages`` pages: some prose, the page number, then ``furniture`` lines on each page."""
    rows = []
    for number in range(1, pages + 1):
        rows += [body or ' '.join([PROSE] * 4), str(number)] + list(furniture)
    return '\n'.join(rows)


class B1PageBreakTests(unittest.TestCase):
    def test_a_navigation_tab_of_fifty_three_characters_is_a_tab(self):
        self.assertEqual(len(LONG_TAB), 53)
        self.assertTrue(D._nav_line(LONG_TAB))
        self.assertTrue(D._nav_line('Corporate Governance and Board Matters'))
        # Not a tab: a sentence, a line with a figure or a stop, a long line of ten words.
        self.assertFalse(D._nav_line('The committee met four times during the year'))
        self.assertFalse(D._nav_line('Certain Relationships and Related Person Transactions, 2025'))
        self.assertFalse(D._nav_line('Certain Relationships and Related Person Transactions in the Year Under Review'))

    def test_a_long_tab_in_a_navigation_bar_is_page_furniture(self):
        text = paged(8, TABS)
        furniture = D.page_layout(text)[1]
        self.assertIn(LONG_TAB, furniture)
        self.assertIn('Other Information', furniture)
        # A heading that recurs only at two page breaks is no furniture.
        once = paged(8, TABS[:3]) + '\n' + LONG_TAB + '\n' + PROSE
        self.assertNotIn(LONG_TAB, D.page_layout(once)[1])

    def test_the_pay_table_runs_on_past_a_page_whose_tabs_include_a_long_one(self):
        # The page after the table's break opens with the tabs, then the table's own narrative: the run-on is found.
        narrative = 'Salary. The base salary each named officer was paid in the year is shown in the salary column of the table.'
        text = paged(8, TABS) + '\n' + narrative
        end = text.index('\n8\n')
        self.assertEqual(D.page_break_run_on(text, end), narrative)

    def test_a_table_that_ends_at_a_page_break_before_an_unknown_heading_is_warned(self):
        footer = 'Acme Widgets Corporation 2026 Proxy Statement 47'
        table = '\n'.join(['Summary Compensation Table', 'Name Year Salary Total', 'Jane Roe 2025 500,000 900,000', '(1) Salary.'])
        text = '\n'.join([table, footer, 'Audit Committee Matters', PROSE, PROSE])
        end = text.index('Audit Committee Matters')
        found = collector(StubCache(text))
        doc = {'doc_id': 'D1', 'role': 'proxy', 'ticker': 'ZZZ', 'form': 'DEF 14A', 'sections': []}
        found.texts['D1'] = text
        entry = found.section(doc, 'summary_compensation_table', 0, end, 'Summary Compensation Table', 'a heading',
                              check_content=False, check_kind=False)
        self.assertIsNotNone(entry)
        warning = ' '.join(entry.get('warnings', []))
        self.assertIn('ends at a page break', warning)
        self.assertIn('Audit Committee Matters', warning)

    def test_a_table_that_ends_at_a_page_break_before_the_next_table_carries_no_warning(self):
        footer = 'Acme Widgets Corporation 2026 Proxy Statement 47'
        table = '\n'.join(['Summary Compensation Table', 'Name Year Salary Total', 'Jane Roe 2025 500,000 900,000', '(1) Salary.'])
        for after in (['Grants of Plan-Based Awards', PROSE],
                      ['Executive Compensation Tables', 'Fiscal Year 2026 Summary Compensation Table', 'Table of Contents',
                       'Grants of Plan-Based Awards During Fiscal Year 2026', PROSE]):
            text = '\n'.join([table, footer] + after)
            end = text.index(after[0])
            found = collector(StubCache(text))
            doc = {'doc_id': 'D1', 'role': 'proxy', 'ticker': 'ZZZ', 'form': 'DEF 14A', 'sections': []}
            found.texts['D1'] = text
            entry = found.section(doc, 'summary_compensation_table', 0, end, 'Summary Compensation Table', 'a heading',
                                  check_content=False, check_kind=False)
            self.assertIsNotNone(entry)
            self.assertNotIn('warnings', entry, entry.get('warnings'))

    def test_a_table_that_does_not_end_at_a_page_break_is_not_warned_for_it(self):
        text = '\n'.join(['Summary Compensation Table', 'Name Year Salary Total', 'Jane Roe 2025 500,000 900,000', '(1) Salary.',
                          'Audit Committee Matters', PROSE])
        found = collector(StubCache(text))
        doc = {'doc_id': 'D1', 'role': 'proxy', 'ticker': 'ZZZ', 'form': 'DEF 14A', 'sections': []}
        found.texts['D1'] = text
        entry = found.section(doc, 'summary_compensation_table', 0, text.index('Audit Committee'), 'Summary Compensation Table',
                              'a heading', check_content=False, check_kind=False)
        self.assertNotIn('warnings', entry)


class B2CrossReferenceTests(unittest.TestCase):
    def pages(self, count):
        rows = []
        for number in range(1, count + 1):
            rows += [f'Heading of page {number}', ' '.join([PROSE] * 8), str(number)]
        return '\n'.join(rows)

    def test_a_topic_that_runs_past_the_last_page_the_index_names_is_cut_there(self):
        text = self.pages(8)
        spans = D.page_spans(text)
        self.assertIn(4, spans)
        # One range, Item 7 on pages 2 to 4: a part that runs to the end of page 7 is cut at the end of page 4.
        part = ('doc', text, spans[2][0], spans[7][1], 'Heading of page 2', 'topic heading', None, {})
        clipped = D.clip_parts_to_last_page(text, [(2, 4)], [part])
        self.assertEqual(clipped[0][3], spans[4][1])
        self.assertEqual(clipped[0][2], part[2])
        # A part inside the pages stays as it is.
        inside = ('doc', text, spans[2][0], spans[3][1], 'h', 'topic heading', None, {})
        self.assertEqual(D.clip_parts_to_last_page(text, [(2, 4)], [inside]), [inside])

    def test_an_index_that_lists_only_start_pages_clips_nothing(self):
        text = self.pages(8)
        spans = D.page_spans(text)
        part = ('doc', text, spans[2][0], spans[7][1], 'h', 'topic heading', None, {})
        self.assertEqual(D.clip_parts_to_last_page(text, [(2, 2)], [part]), [part])

    def test_a_clip_that_would_leave_fewer_than_a_hundred_words_is_not_made(self):
        text = self.pages(8)
        spans = D.page_spans(text)
        part = ('doc', text, spans[2][0], spans[7][1], 'h', 'topic heading', None, {})
        self.assertEqual(D.clip_parts_to_last_page(text, [(1, 2)], [part])[0][3], spans[2][1])
        tiny = ('doc', text, spans[2][1] - 50, spans[7][1], 'h', 'topic heading', None, {})
        self.assertEqual(D.clip_parts_to_last_page(text, [(1, 2)], [tiny]), [tiny])

    def test_a_stock_performance_graph_topic_ends_the_item_before_it(self):
        for title in ('Stock Performance Graph', 'STOCK PERFORMANCE GRAPH', 'Performance Graph', 'Total Return Performance Graph',
                      'Other Key Information'):
            self.assertTrue(D._ITEM_TOPIC.match(title), title)
        self.assertFalse(D._ITEM_TOPIC.match('Performance Review of the Segments'))


class TrexCdnaEndTests(unittest.TestCase):
    def test_a_committee_report_titled_with_the_registrants_name_ends_the_cdna(self):
        for line in ('Report of the Compensation Committee of the Board of Directors of Acme Widgets, Inc.',
                     'Report of the Compensation Committee of Acme Widgets Corporation',
                     'REPORT OF THE COMPENSATION COMMITTEE OF THE BOARD OF DIRECTORS OF ACME WIDGETS, INC.'):
            self.assertTrue(D._CDNA_END.match(line), line)
            self.assertTrue(D._PROXY_BOUNDARY.match(line), line)
        self.assertTrue(D._CDNA_END.match('Report of the Compensation Committee of the Board of Directors'))
        self.assertFalse(D._CDNA_END.match('Report of the Auditors of the Company was filed on time and no further comment is needed'))

    def test_the_cdna_before_such_a_report_is_confirmed_at_its_end(self):
        title = 'Report of the Compensation Committee of the Board of Directors of Acme Widgets, Inc.'
        self.assertEqual(doubts_for('compensation_discussion', ['Compensation Discussion and Analysis', PROSE, title]), [])


class NotesTests(unittest.TestCase):
    def note(self, number, title, start, end):
        return {'number': number, 'title': title, 'start_char': start, 'end_char': end}

    def test_unaudited_supplemental_schedules_end_the_notes(self):
        for line in ('Supplemental Quarterly Financial Data (Unaudited)', 'Supplemental Oil and Gas Information (Unaudited)',
                     'Supplementary Financial Information', 'Supplemental Information on Oil and Gas Producing Activities',
                     'Supplemental Natural Gas and Crude Oil Reserve Data'):
            self.assertTrue(D._NOTES_END.match(line), line)
        for line in ('Supplemental Cash Flow Information', 'Segment information', 'Supplemental Guarantor Information is shown'):
            self.assertFalse(D._NOTES_END.match(line), line)

    def test_a_contract_balances_note_is_the_revenue_note_and_a_segment_note_is_not_taken_for_it(self):
        text = 'x' * 3000
        notes = [self.note(1, 'Summary of Significant Accounting Policies', 0, 500),
                 self.note(7, 'Contract Balances and Performance Obligations', 500, 900),
                 self.note(15, 'Industry Segment Operations', 900, 2000)]
        topics = D.classify_note_topics(notes, text)
        self.assertEqual([n['number'] for n in topics['revenue_note']], [7])
        self.assertEqual([n['number'] for n in topics['segment_note']], [15])

    def test_a_legal_proceedings_note_is_taken_with_the_commitments_note(self):
        text = 'x' * 3000
        notes = [self.note(1, 'Policies', 0, 100), self.note(8, 'Other Liabilities and Commitments', 100, 400),
                 self.note(13, 'Legal Proceedings', 400, 1200), self.note(14, 'Segment Information', 1200, 2000)]
        topics = D.classify_note_topics(notes, text)
        self.assertEqual(sorted(n['number'] for n in topics['commitments_note']), [8, 13])

    def test_a_litigation_note_is_the_commitments_note_when_the_lease_note_holds_commitments_in_its_title(self):
        text = 'x' * 3000
        notes = [self.note(6, 'Leases and Other Commitments', 0, 500), self.note(14, 'Legal Proceedings and Claims', 500, 1400),
                 self.note(15, 'Litigation and Environmental Matters', 1400, 1800)]
        topics = D.classify_note_topics(notes, text)
        self.assertEqual([n['number'] for n in topics['leases_note']], [6])
        self.assertNotIn(6, [n['number'] for n in topics['commitments_note']])
        self.assertIn(14, [n['number'] for n in topics['commitments_note']])

    def test_a_filing_with_no_commitments_or_legal_note_has_no_commitments_topic_at_all(self):
        # An empty answer would be a section with neither text nor a stated gap.
        notes = [self.note(3, 'Articles of incorporation; bylaws', 0, 100), self.note(10, 'Material contracts', 100, 200)]
        self.assertNotIn('commitments_note', D.classify_note_topics(notes, 'x' * 300))

    def test_a_filing_without_a_legal_note_keeps_its_commitments_note(self):
        text = 'x' * 3000
        notes = [self.note(8, 'Commitments and Contingencies', 0, 500), self.note(9, 'Debt', 500, 900)]
        self.assertEqual([n['number'] for n in D.classify_note_topics(notes, text)['commitments_note']], [8])

    def test_a_shared_note_is_never_said_to_be_the_filings_only_one(self):
        # The old words told the reader the filing "has no separate note on this topic": a locator miss stated as a fact.
        source = Path(D.__file__).read_text(encoding='utf-8')
        self.assertNotIn('has no separate note on this topic', source)
        self.assertIn('note on this topic was matched', source)


class WarningHonestyTests(unittest.TestCase):
    TABLE = ('Name of beneficial owner Shares Percent of Class\nThe Vanguard Group 12,345,678 9.6\n'
             'BlackRock, Inc. 10,111,000 8.0\nJane Roe 1,200 0.1\nAll directors and officers as a group 20,000 0.2\n')

    def test_a_holder_above_five_percent_printed_without_a_percent_sign_is_named(self):
        self.assertTrue(D._names_five_percent(self.TABLE))
        self.assertTrue(D._names_five_percent('Percent of Common Stock(3)\nFounders Family Trust 60,000,000 99.9\n'))

    def test_a_percent_column_headed_by_a_percent_sign_alone_names_its_holders(self):
        table = ('Name of Beneficial Owner\nShares\n%\n5 % Stockholders:\nThe Founders Group(1)\n9,342,230\n7.05\n'
                 'All executive officers and directors as a group (10 individuals)\n7,652,730\n2.77%\n')
        self.assertTrue(D._names_five_percent(table))
        self.assertFalse(D._names_five_percent(table.replace('7.05', '0.05')))

    def test_no_holder_above_five_percent_is_still_none(self):
        small = 'Name Shares Percent of Class\nJane Roe 1,200 0.1\nJohn Doe 900 0.1\nAll directors and officers as a group 2,100 0.2\n'
        self.assertFalse(D._names_five_percent(small))
        # Bare decimals with no percent column at all are no holder's stake.
        self.assertFalse(D._names_five_percent('Jane Roe was paid 9.6 times the median in the year.'))
        # A street number or a page number is no percentage (only a figure with its decimal point is read).
        self.assertFalse(D._names_five_percent('Name Shares Percent of Class\nThe Founders Group\n100 Main Street\nJane Roe 1,200 0.1\n'))
        self.assertFalse(D._names_five_percent('Name Shares Percent of Class\nAll directors and officers as a group 20,000 9.6\n'))
        self.assertTrue(D._names_five_percent('Name Shares 5% Holders\nVanguard 12,345,678 9.6%\n'))

    def test_pay_mix_is_warned_like_the_other_extracted_pay_topics(self):
        self.assertIn('pay_mix', D.BOUNDARY_WARNED_KEYS)
        self.assertEqual(set(D.BOUNDARY_WARNED_KEYS),
                         {'compensation_discussion', 'pay_mix', 'annual_incentive', 'long_term_incentive', 'beneficial_ownership'})
        self.assertIn('summary_compensation_table', D.PAGE_BREAK_WARNED_KEYS)
        # Cut at an officer's name inside the table: the end is not a heading that closes the topic.
        self.assertEqual(doubts_for('pay_mix', ['Target Pay Mix', PROSE, 'Scott R. Ross']), [D.BOUNDARY_END_WARNING])
        self.assertEqual(doubts_for('pay_mix', ['Target Pay Mix', PROSE, 'Annual Incentive Plan']), [])
        self.assertEqual(doubts_for('pay_mix', ['Executive Pay at a Glance', PROSE, 'Annual Incentive Plan']),
                         [D.BOUNDARY_START_WARNING])

    def test_every_key_the_collector_extracts_from_a_proxy_is_warned_or_a_table_or_a_statement(self):
        warned = set(D.BOUNDARY_WARNED_KEYS) | set(D.PAGE_BREAK_WARNED_KEYS)
        # board_tenure is one sentence (its own statement), not a section between two headings.
        self.assertEqual(set(D.PROXY_KEYS) - warned, {'board_tenure'})


class OwnershipGuidelinesTests(unittest.TestCase):
    def test_a_stock_ownership_guidelines_heading_is_no_heading_inside_the_ownership_section(self):
        self.assertIsNone(D._OWNERSHIP_WORDS.match('Officer and Director Stock Ownership Guidelines'))
        self.assertIsNone(D._OWNERSHIP_WORDS.match('Share Ownership Requirements'))
        self.assertTrue(D._OWNERSHIP_WORDS.match('Security Ownership of Certain Beneficial Owners'))
        self.assertTrue(D._OWNERSHIP_WORDS.match('Stock Ownership of Directors and Executive Officers'))

    def test_ownership_that_ends_before_the_guidelines_is_confirmed(self):
        self.assertEqual(doubts_for('beneficial_ownership', ['Security Ownership of Certain Beneficial Owners', PROSE,
                                                             'Officer and Director Stock Ownership Guidelines']), [])


class TableIntroTests(unittest.TestCase):
    def section(self, rows, end_at):
        text = '\n'.join(rows)
        found = collector(StubCache(text))
        doc = {'doc_id': 'D1', 'role': 'proxy', 'ticker': 'ZZZ', 'form': 'DEF 14A', 'sections': []}
        found.texts['D1'] = text
        return found.section(doc, 'summary_compensation_table', 0, text.index(end_at), 'Summary Compensation Table', 'a heading',
                             guard={'family': 'proxy', 'form': 'DEF 14A'}, check_content=False, check_kind=False)

    def test_a_pay_table_that_ends_with_the_sentence_introducing_the_next_table_says_so(self):
        entry = self.section(['Summary Compensation Table', 'Jane Roe 2025 500,000', '(h) Joined in 2023.',
                              'The following table summarizes all awards granted during the year to each of the NEOs:',
                              'GRANTS OF PLAN BASED AWARDS', 'Name Grant Date'], 'GRANTS OF PLAN')
        self.assertIsNotNone(entry)
        self.assertIn(D.TABLE_INTRO_WARNING, entry.get('warnings', []))

    def test_a_pay_table_that_ends_at_its_last_footnote_carries_no_such_warning(self):
        entry = self.section(['Summary Compensation Table', 'Jane Roe 2025 500,000', '(h) Joined in 2023.',
                              'GRANTS OF PLAN BASED AWARDS', 'Name Grant Date'], 'GRANTS OF PLAN')
        self.assertIsNotNone(entry)
        self.assertNotIn(D.TABLE_INTRO_WARNING, entry.get('warnings', []))

    def test_what_counts_as_an_introduction(self):
        for line in ('The following table summarizes all awards granted during the year to each of the NEOs:',
                     'The following table sets forth the outstanding awards:', 'The table below shows the grants made in 2025:'):
            self.assertTrue(D._TABLE_INTRO.match(line), line)
        self.assertFalse(D._TABLE_INTRO.match('The following table is not a heading. It is a long sentence about pay.'))
        self.assertFalse(D._TABLE_INTRO.match('(h) Joined in 2023.'))


class GluedNoteHeadingTests(unittest.TestCase):
    def test_a_note_number_run_into_its_title_is_a_note_heading(self):
        body = ' '.join([PROSE] * 6)
        rows = ['Notes to Consolidated Financial Statements']
        for number, title in enumerate(['Description of the Business', 'Revenues', 'Borrowings', 'Income Taxes'], 1):
            rows += [f'{number}{title}', body]
        text = '\n'.join(rows)
        notes = D.find_notes(text, 0, len(text))
        self.assertEqual([note['number'] for note in notes], [1, 2, 3, 4])
        self.assertEqual(notes[1]['title'], 'Revenues')

    def test_a_note_number_over_its_title_on_the_next_line_is_a_note_heading(self):
        body = ' '.join([PROSE] * 6)
        rows = ['Notes to Consolidated Financial Statements']
        for number, title in enumerate(['NATURE OF OPERATIONS', 'REVENUE', 'DEBT', 'INCOME TAXES'], 1):
            rows += [f'{number}.', title, body]
        text = '\n'.join(rows)
        notes = D.find_notes(text, 0, len(text))
        self.assertEqual([note['number'] for note in notes], [1, 2, 3, 4])
        self.assertEqual(notes[2]['title'], 'DEBT')

    def test_list_items_and_figures_are_no_notes(self):
        body = ' '.join([PROSE] * 6)
        text = '\n'.join(['Notes to Consolidated Financial Statements', '1.', 'First item of a list', body, '2.', 'Second item', body,
                           '3Q results were stronger than the second quarter', body])
        notes = D.find_notes(text, 0, len(text))
        self.assertLess(len(notes), 3)  # a list of two is no run of notes (a section needs three)
        self.assertNotIn(3, [note['number'] for note in notes])


class NextNoteAtPageBreakTests(unittest.TestCase):
    def test_the_next_notes_parenthesised_heading_after_a_page_break_is_no_footnote(self):
        footer = 'Acme Widgets Corporation 2026 Annual Report F-24'
        text = '\n'.join([PROSE, 'Total 1,200 900', footer, '(14) Employee Benefit Plan', PROSE])
        end = text.index(footer) + len(footer) + 1
        self.assertTrue(D.page_break_run_on(text, end).startswith('(14)'))  # read as a footnote without the number
        self.assertIsNone(D.page_break_run_on(text, end, None, None, 14))
        # A footnote with the same number is still the table's own, and so is any other number.
        footnote = '\n'.join([PROSE, 'Total 1,200 900', footer, '(14) Includes amounts accrued in the year.', PROSE])
        self.assertTrue(D.page_break_run_on(footnote, footnote.index(footer) + len(footer) + 1, None, None, 14).startswith('(14)'))
        self.assertTrue(D.page_break_run_on(text, end, None, None, 15).startswith('(14)'))


class LetteredNoteTests(unittest.TestCase):
    def test_notes_lettered_with_no_note_before_the_letter_are_notes(self):
        body = ' '.join([PROSE] * 6)
        rows = ['Notes to Consolidated Financial Statements']
        for letter, title in zip('ABCD', ['Nature of Business', 'Summary of Significant Accounting Policies', 'Leases', 'Income Taxes']):
            rows += [f'{letter}.{title}', body]
        text = '\n'.join(rows)
        notes = D.find_notes(text, 0, len(text))
        self.assertEqual([note['number'] for note in notes], ['A', 'B', 'C', 'D'])


class TenureTests(unittest.TestCase):
    def test_non_employee_directors_are_the_board_not_the_workforce(self):
        self.assertFalse(D._TENURE_OTHER.search('The average tenure of our Board’s non-employee director nominees is 8.9 years'))
        self.assertFalse(D._TENURE_OTHER.search('The average tenure of our non employee directors is 8.9 years'))
        self.assertTrue(D._TENURE_OTHER.search('The average tenure of our employees is 8.9 years'))
        self.assertTrue(D._TENURE_OTHER.search('The average tenure of our executive officers is 8.9 years'))


class LastNoteTests(unittest.TestCase):
    COMPANY = {'cik': 1234, 'ticker': 'ZZZ', 'issuer': 'Zed Co'}
    ROW = {'accessionNumber': '0000001234-26-000001', 'form': '10-K', 'filingDate': '2026-02-01', 'reportDate': '2025-12-31',
           'primaryDocument': 'main.htm'}

    def collect(self, last_words):
        body = ' '.join([PROSE] * 8)
        rows = ['Notes to Consolidated Financial Statements']
        for number, title in enumerate(['Summary of Policies', 'Revenue from Contracts', 'Debt'], 1):
            rows += [f'Note {number}. {title}', body]
        rows += ['Note 4. Segment Information'] + [body] * (last_words // 120) + ['Item 9. Changes in and Disagreements with Accountants']
        text = '\n'.join(rows)
        found = collector(StubCache(text))
        doc = {'doc_id': 'D1', 'role': 'annual_report', 'ticker': 'ZZZ', 'form': '10-K', 'sections': [], 'url': 'u'}
        found.texts['D1'] = text
        found.notes(doc, text, {}, 'annual_report', self.COMPANY, self.ROW, ['segment_note'])
        return [s for s in doc['sections'] if s['key'] == 'segment_note'], found

    def test_a_very_long_last_note_says_it_may_take_in_text_after_the_note(self):
        sections, _ = self.collect(4500)
        self.assertEqual(len(sections), 1)
        self.assertTrue(any('last note of the statements' in w for w in sections[0].get('warnings', [])), sections[0].get('warnings'))

    def test_a_last_note_of_ordinary_length_carries_no_such_warning(self):
        sections, _ = self.collect(900)
        self.assertEqual(len(sections), 1)
        self.assertFalse(any('last note of the statements' in w for w in sections[0].get('warnings', [])))


class CaptionRowTests(unittest.TestCase):
    def test_a_banner_row_under_a_spacer_row_is_the_tables_caption(self):
        spacer = '<tr>' + '<td>&#8203;</td>' * 5 + '</tr>'
        html = ('<table>' + spacer + '<tr><td colspan="5"><b>SUMMARY COMPENSATION TABLE</b></td></tr>'
                '<tr><td>Name and Principal Position</td><td>Year</td><td>Salary</td><td>Awards</td><td>Total</td></tr>'
                '<tr><td>Jane Roe</td><td>2025</td><td>500,000</td><td>1,000</td><td>501,000</td></tr>'
                '<tr><td>John Doe</td><td>2025</td><td>400,000</td><td>2,000</td><td>402,000</td></tr></table>')
        text, structure = F.parse(html)
        self.assertFalse(structure.never_heading(text.index('SUMMARY COMPENSATION TABLE')))
        self.assertTrue(structure.never_heading(text.index('Jane Roe')))

    def test_a_row_of_labels_is_not_a_caption(self):
        html = ('<table><tr><td>Name</td><td>Year</td></tr><tr><td>Jane Roe</td><td>500,000</td></tr>'
                '<tr><td>John Doe</td><td>400,000</td></tr></table>')
        text, structure = F.parse(html)
        self.assertTrue(structure.never_heading(text.index('Name')))


if __name__ == '__main__':
    unittest.main()
