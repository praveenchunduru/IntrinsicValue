"""Fix 5 of the dossier collector: the general mechanisms behind dossier review 5, one test each, offline."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from investmentideas import dossier as D  # noqa: E402
from investmentideas.research import _heading_lines  # noqa: E402


def lines_of(*rows):
    out, at = [], 0
    for row in rows:
        out.append((at, at + len(row), row))
        at += len(row) + 1
    return out


class ItemLabelTests(unittest.TestCase):
    def test_a_stop_between_number_and_letter(self):
        self.assertEqual(D._item_heading('ITEM 1.A. RISK FACTORS', '10-K')[1], '1A')
        self.assertEqual(D._item_heading('Item 7.A Quantitative and Qualitative Disclosures About Market Risk', '10-K')[1], '7A')
        self.assertEqual(D._item_heading('Item 1. Business', '10-K')[1], '1')
        self.assertIsNone(D._item_heading('Item 1. A brief history of the company', '10-K'))

    def test_mdna_title_in_either_order(self):
        line = 'Item 7. Management’s discussion and analysis of results of operations and financial condition'
        self.assertEqual(D._item_heading(line, '10-K')[1], '7')
        self.assertIsNone(D._item_heading('Item 1A. Risk Factors for a more complete discussion of the risks', '10-K'))

    def test_a_running_footer_over_page_numbers_is_no_contents_entry(self):
        rows = []
        for page in range(40, 46):
            rows += ['Some prose of the page that runs on for a while.', '2025 Annual Report', str(page)]
        rows += ['Item 7A. Quantitative and qualitative disclosures about market risk',
                 'The information called for by this item is incorporated by reference.', '2025 Annual Report', '46',
                 'Item 8. Financial statements and supplementary data']
        lines = lines_of(*rows)
        entries = D._contents_entries(lines)
        self.assertFalse(any(lines[index][2] == '2025 Annual Report' for index in entries))


class SplitHeadingTests(unittest.TestCase):
    def test_two_and_three_line_headings_join(self):
        joined = D.join_split_headings(lines_of('The table below sets out pay.', 'Summary', 'Compensation Table', 'Name'))
        self.assertIn('Summary Compensation Table', [line for _, _, line in joined])
        joined = D.join_split_headings(lines_of('Prose ends here.', 'SECURITY',
                                                'OWNERSHIP OF CERTAIN BENEFICIAL OWNERS AND MANAGEMENT', 'The table'))
        self.assertIn('SECURITY OWNERSHIP OF CERTAIN BENEFICIAL OWNERS AND MANAGEMENT', [line for _, _, line in joined])
        joined = D.join_split_headings(lines_of('Prose ends here.', '11', 'COMPENSATION', 'DISCUSSION AND ANALYSIS', 'Overview'))
        self.assertIn('COMPENSATION DISCUSSION AND ANALYSIS', [line for _, _, line in joined])

    def test_column_stacks_tabs_and_banners_do_not_join(self):
        stack = D.join_split_headings(lines_of('($) (1)', 'Nonqualified', 'Deferred', 'Compensation', 'Plan', '($) (2)'))
        self.assertNotIn('Nonqualified Deferred Compensation', [line for _, _, line in stack])
        tabs = D.join_split_headings(lines_of('4', 'PROPOSALS TO', 'BE VOTED ON DURING', 'THE MEETING', '5', 'INFORMATION',
                                              'ABOUT THE', 'MEETING', 'The following table includes the assumptions used.'))
        self.assertFalse(any('MEETING' in line and len(line.split()) > 2 for _, _, line in tabs))
        banner = D.join_split_headings(lines_of('Prose ends here.', 'Governance', 'Stock Ownership Information', 'The table'))
        self.assertNotIn('Governance Stock Ownership Information', [line for _, _, line in banner])

    def test_split_word_layout_reads_as_prose(self):
        lines = lines_of('Overview', 'of Compensation Program', 'The',
                         'Compensation Committee of the Board has responsibility for the program. It meets often.')
        lines = [(0, 1, 'COMPENSATION DISCUSSION AND ANALYSIS')] + lines
        self.assertTrue(D._prose_follows(lines, 0))


class SafetyCheckTests(unittest.TestCase):
    def test_page_break_run_on(self):
        footer = 'Acme Inc. | 2026 Proxy Statement'
        pages = []
        for page in range(30, 36):
            pages += ['Prose of a page, long enough to read as prose for the layout test here.', str(page), footer]
        text = '\n'.join(pages + ['Summary Compensation Table', '(1) Salary.', '(2) Bonus.', '36', footer,
                                  'Executive Compensation Tables', '(3) Stock awards at grant date fair value.',
                                  'Grants of Plan-Based Awards'])
        end = text.index('36\n' + footer)
        self.assertTrue(D.page_break_run_on(text, end).startswith('(3)'))
        heading_end = text.index('Grants of Plan-Based Awards')
        self.assertIsNone(D.page_break_run_on(text, heading_end))

    def test_an_item_that_holds_the_next_items_heading(self):
        text = 'Item 1. Business\n' + 'We make widgets. ' * 40 + '\nITEM 1.A. RISK FACTORS\n' + 'Risks abound. ' * 40
        problems = D.run_into_problems(text, 'business', 0, len(text), {'form': '10-K', 'role': 'annual_report'})
        self.assertTrue(problems and 'another item' in problems[0])

    def test_a_pay_table_that_holds_the_next_tables_title(self):
        text = ('Summary Compensation Table\n' + 'Name 2025 1,000 2,000 3,000\n' * 10 +
                'Grants of Plan-Based Awards\nName Grant date 100 200 300\n')
        problems = D.run_into_problems(text, 'summary_compensation_table', 0, len(text), {'form': 'DEF 14A', 'role': 'proxy'})
        self.assertTrue(problems and 'next section' in problems[0])

    def test_committee_reports_and_section_16_end_sections(self):
        self.assertTrue(D._CDNA_END.match('P&O Committee Report'))
        self.assertTrue(D._PROXY_BOUNDARY.match('Delinquent Section 16(a) reporting'))
        self.assertTrue(D._PROXY_BOUNDARY.match('Proposals Requiring Your Vote'))


class LeadInTests(unittest.TestCase):
    def test_next_tables_introduction_past_a_footer(self):
        rows = ['Summary Compensation Table', 'Name 2025 1,000 2,000 3,000', 'The following table provides information on '
                'cash-based performance awards granted in fiscal 2026.', '82', 'Grants of Plan-Based Awards']
        text = '\n'.join(rows)
        lines = list(_heading_lines(text))
        stop = text.index('Grants of Plan-Based Awards')
        self.assertEqual(D._section_lead_in(text, lines, 0, stop), text.index('The following table'))


if __name__ == '__main__':
    unittest.main()
