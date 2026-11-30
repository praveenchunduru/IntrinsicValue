"""Fix 6 of the dossier collector: boundary-unverified warnings on the pay topics, and the silent failures that now leave
a trace. Offline; every failure is forced."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from investmentideas import dossier as D  # noqa: E402


def lines_of(*rows):
    out, at = [], 0
    for row in rows:
        out.append((at, at + len(row), row))
        at += len(row) + 1
    return out


def doubts_for(key, rows, bounded=False, following=None):
    """Warnings for a section that opens at the first row and whose full end is just before row ``following`` (the last)."""
    lines = lines_of(*rows)
    text = '\n'.join(rows)
    at = len(lines) - 1 if following is None else following
    return D.topic_boundary_doubts(text, lines, key, 0, at, bounded, at)


PROSE = 'The committee set the targets for the year after reviewing results with its advisers and management.'


class BoundaryWarningTests(unittest.TestCase):
    def test_a_cdna_between_its_title_and_the_pay_tables_title_carries_no_warning(self):
        self.assertEqual(doubts_for('compensation_discussion', ['Compensation Discussion and Analysis', PROSE, PROSE,
                                                                'Summary Compensation Table']), [])

    def test_a_cdna_before_a_committee_report_carries_no_warning(self):
        self.assertEqual(doubts_for('compensation_discussion', ['COMPENSATION DISCUSSION AND ANALYSIS', PROSE,
                                                                'Compensation Committee Report']), [])

    def test_a_cdna_that_ends_at_an_unrecognised_line_says_so(self):
        found = doubts_for('compensation_discussion', ['Compensation Discussion and Analysis', PROSE, 'Our Approach to Risk'])
        self.assertEqual(found, [D.BOUNDARY_END_WARNING])
        self.assertIn('end of this section could not be confirmed against a following heading', found[0])

    def test_a_cdna_that_holds_the_next_parts_title_in_its_tail_says_so(self):
        found = doubts_for('compensation_discussion', ['Compensation Discussion and Analysis', PROSE, 'EXECUTIVE', 'COMPENSATION',
                                                       'The following table sets out pay.', 'Summary Compensation Table'])
        self.assertEqual(found, [D.BOUNDARY_END_WARNING])

    def test_a_cdna_that_opens_at_a_running_header_or_a_sub_part_says_so(self):
        found = doubts_for('compensation_discussion', ['Executive Pay at a Glance', PROSE, 'Summary Compensation Table'])
        self.assertEqual(found, [D.BOUNDARY_START_WARNING])

    def test_an_incentive_topic_on_its_own_heading_before_another_topic_is_confirmed(self):
        self.assertEqual(doubts_for('annual_incentive', ['2025 Annual Incentive Plan (AIP)', PROSE, 'Long-Term Incentives']), [])
        self.assertEqual(doubts_for('long_term_incentive', ['Long-Term Incentive Program', PROSE,
                                                            'Compensation Governance Features']), [])

    def test_an_incentive_topic_that_opens_or_ends_at_a_sub_part_says_so(self):
        found = doubts_for('annual_incentive', ['Annual Incentive Payout', PROSE, 'Long-Term Incentives'])
        self.assertEqual(found, [D.BOUNDARY_START_WARNING])
        found = doubts_for('long_term_incentive', ['Long-Term Incentives', PROSE, '2025 Performance Unit Awards'])
        self.assertEqual(found, [D.BOUNDARY_END_WARNING])

    def test_a_section_cut_at_its_word_limit_says_so(self):
        found = doubts_for('long_term_incentive', ['Long-Term Incentives', PROSE, 'Compensation Governance Features'], bounded=True)
        self.assertEqual(found, [D.BOUNDARY_CUT_WARNING])

    def test_a_table_row_is_no_heading(self):
        found = doubts_for('annual_incentive', ['Annual Incentive Plan', PROSE, 'Other Compensation', '1,250,000'], following=2)
        self.assertEqual(found, [D.BOUNDARY_END_WARNING])
        self.assertEqual(doubts_for('annual_incentive', ['Annual Incentive Plan', PROSE, 'Other Compensation', PROSE], following=2), [])

    def test_the_guard_hands_the_warning_to_the_section(self):
        text = ('Compensation Discussion and Analysis\n' + ' '.join([PROSE] * 40) + '\nOur Approach to Risk\n' +
                ' '.join([PROSE] * 5))
        context = {'family': 'proxy', 'form': 'DEF 14A'}
        start, end = 0, text.index('Our Approach to Risk')
        failures, _ = D.boundary_guard(text, 'compensation_discussion', start, end, end, context)
        self.assertEqual(failures, [])
        self.assertIn(D.BOUNDARY_END_WARNING, context.get('doubts', []))


class StubCache:
    """A cache whose index pages cannot be fetched and whose document text is given."""

    def __init__(self, raw=None, error=OSError('connection reset by peer')):
        self.raw, self.error, self.asked = raw, error, []

    def fetch_text(self, url):
        self.asked.append(url)
        raise self.error

    def text(self, url):
        return self.raw, {'retrieved_at': None, 'bytes': len(self.raw), 'sha256': 'x'}, 'utf-8'


COMPANY = {'cik': 1234, 'ticker': 'ZZZ', 'issuer': 'Zed Co'}
ROW = {'accessionNumber': '0000001234-26-000001', 'form': '10-K', 'filingDate': '2026-02-01', 'reportDate': '2025-12-31',
       'primaryDocument': 'main.htm'}


def collector(cache):
    return D._Collector(cache, (), {}, 0, 0)


class SilentFailureTests(unittest.TestCase):
    def test_a_structure_parse_error_is_a_warning_naming_the_document_and_the_cause(self):
        html = '<html><body><p>' + ('Revenue grew because of strong demand across every region. ' * 30) + '</p></body></html>'
        found = collector(StubCache(html))
        with mock.patch.object(D.filing_structure, 'parse', side_effect=ValueError('bad table nesting')):
            cleaned, _, _, _, url = found.read(COMPANY, ROW, 'main.htm')
        self.assertIn('Revenue grew', cleaned)  # the text is still read
        self.assertEqual(len(found.warnings), 1)
        self.assertIn(url, found.warnings[0])
        self.assertIn('bad table nesting', found.warnings[0])
        self.assertIn('could not be parsed', found.warnings[0])

    def test_clean_document_reports_the_cause_to_a_caller_that_asks(self):
        problems = []
        with mock.patch.object(D.filing_structure, 'parse', side_effect=IndexError('list index out of range')):
            text, _, found = D.clean_document('<html><body><p>Some text of a filing.</p></body></html>', structure=True,
                                              problems=problems)
        self.assertIsNone(found)
        self.assertIn('Some text', text)
        self.assertEqual(len(problems), 1)
        self.assertIn('IndexError', problems[0])

    def test_a_filing_index_that_cannot_be_fetched_is_a_warning_naming_the_filing_and_the_cause(self):
        found = collector(StubCache())
        self.assertEqual(found.filing_index(COMPANY, ROW), [])
        self.assertEqual(len(found.warnings), 1)
        self.assertIn(ROW['accessionNumber'], found.warnings[0])
        self.assertIn('connection reset by peer', found.warnings[0])
        self.assertIn(ROW['accessionNumber'], found.index_failures)

    def test_a_filing_index_that_is_fetched_and_lists_nothing_is_no_failure(self):
        class Empty(StubCache):
            def fetch_text(self, url):
                return '<html><body>no table here</body></html>'
        found = collector(Empty())
        self.assertEqual(found.filing_index(COMPANY, ROW), [])
        self.assertEqual(found.warnings, [])

    def test_an_exhibit_13_search_that_cannot_list_the_filing_is_a_gap_for_each_role_that_asked(self):
        found = collector(StubCache())
        parent = {'doc_id': 'D1', 'role': 'annual_report', 'ticker': 'ZZZ'}
        self.assertEqual(found.exhibit_13_docs('annual_report', COMPANY, ROW, parent), [])
        self.assertEqual(found.exhibit_13_docs('earlier_annual_report', COMPANY, ROW, parent), [])
        gaps = found.gaps
        self.assertEqual([gap['role'] for gap in gaps], ['annual_report', 'earlier_annual_report'])
        for gap in gaps:
            self.assertIn(ROW['accessionNumber'], gap['reason'])
            self.assertIn('connection reset by peer', gap['reason'])
            self.assertIn('exhibit 13', gap['reason'])
            self.assertEqual(gap['doc_id'], 'D1')

    def test_an_error_that_is_not_a_fetch_error_still_leaves_a_gap(self):
        class Odd(StubCache):
            def fetch_text(self, url):
                raise ValueError('index page is not text')
        found = collector(Odd())
        parent = {'doc_id': 'D1', 'role': 'annual_report', 'ticker': 'ZZZ'}
        self.assertEqual(found.exhibit_13_docs('annual_report', COMPANY, ROW, parent), [])
        self.assertEqual(len(found.gaps), 1)
        self.assertIn('index page is not text', found.gaps[0]['reason'])

    def test_a_cross_reference_with_no_table_structure_is_read_from_the_text(self):
        rows = ['Cross-reference to Form 10-K', 'Form 10-K item', 'Page']
        for item, pages in (('Item 1', '3 - 9'), ('Item 1A', '10 - 19'), ('Item 3', '20'), ('Item 7', '21 - 30,41 - 44'),
                            ('Item 7A', '45'), ('Item 8', '46 - 80')):
            rows += [item, pages]
        text = '\n'.join(rows)
        problems = []
        found = D.cross_reference_pages(text, problems)
        self.assertEqual(problems, [])
        self.assertEqual(found['7'][0][2], [(21, 30), (41, 44)])
        self.assertEqual(found['1A'][0][2], [(10, 19)])
        single = D.cross_reference_pages('Index to Form 10-K\n' + '\n'.join(
            f'Item {number}. Caption words ........ {number * 5} - {number * 5 + 4}' for number in range(1, 8)), problems)
        self.assertEqual(single['2'][0][2], [(10, 14)])

    def test_a_cross_reference_that_cannot_be_read_is_a_stated_problem_not_an_empty_answer(self):
        problems = []
        text = 'Cross-reference to Form 10-K\nThe items of the form are set out in the filing.\nItem 1\nBusiness\n'
        self.assertEqual(D.cross_reference_pages(text, problems), {})
        self.assertEqual(len(problems), 1)
        self.assertIn('cross-reference', problems[0])
        self.assertIn('could be read', problems[0])
        quiet = []
        self.assertEqual(D.cross_reference_pages('No such table in this filing at all.', quiet), {})
        self.assertEqual(quiet, [])


if __name__ == '__main__':
    unittest.main()
