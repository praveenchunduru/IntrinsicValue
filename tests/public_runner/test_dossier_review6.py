"""Fix 6 of the dossier collector, step 1: boundary-unverified warnings on the pay topics. Offline."""
from pathlib import Path
import sys
import unittest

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


if __name__ == '__main__':
    unittest.main()
