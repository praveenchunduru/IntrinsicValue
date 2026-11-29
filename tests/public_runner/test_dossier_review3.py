"""The dossier collector on the findings of the third review (2026-11-29) and its layout-independent checks.

Each test names the finding or rule it guards and builds the smallest text that carries it; quoted lines are the
filings' own (Emerson, CNH Industrial, AT&T, Verizon, Goldman Sachs, Citigroup, Morgan Stanley, General Electric,
Intel, Microsoft, IBM, Mesabi Trust and the tenure statements of fifteen proxies). The whole-document regression
panel is ``test_dossier_panel.py``. No network, no model calls.
"""
from http.client import IncompleteRead
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from investmentideas import dossier as D
from investmentideas.research import _heading_lines

PROSE = ('The company reviews its operations each year and describes the results, the risks it faces and the plans it '
         'has for the coming periods in this section of the report.')


def prose(words):
    """Plain prose of about ``words`` words, one sentence per line."""
    return '\n'.join([PROSE] * max(1, words // len(PROSE.split())))


def start_of(body, line, nth=1):
    found = [start for start, _, other in _heading_lines(body) if other == line]
    return found[nth - 1]


def statement(rows):
    body = '\n'.join(rows)
    found = D.tenure_statement(body, list(_heading_lines(body)))
    return None if found is None else body[found[0]:found[1]]


class ItemEndTests(unittest.TestCase):
    """B1, M5: an item ends at the next item heading; a report inside it ends it only when nothing of the item follows."""

    ITEM7 = "ITEM 7 - MANAGEMENT'S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION AND RESULTS OF OPERATIONS"
    ITEM7A = 'ITEM 7A - QUANTITATIVE AND QUALITATIVE DISCLOSURES ABOUT MARKET RISK'

    def emerson(self):
        # Emerson's Item 7 opens with its safe harbor, "FINANCIAL REVIEW", "Report of Management" and "Management's
        # Report on Internal Control Over Financial Reporting", then runs on to its results, segments and cash flow.
        return '\n'.join([self.ITEM7, 'Safe Harbor Statement', prose(300), 'FINANCIAL REVIEW', 'Report of Management',
                          prose(200), "Management's Report on Internal Control Over Financial Reporting", prose(150),
                          'Results of Operations', 'Net sales $ 17,492 18,016 18,982', 'OVERVIEW', prose(400),
                          'Business Segments', prose(400), 'Financial Position, Liquidity and Capital Resources', prose(300),
                          'Critical Accounting Policies', prose(200), self.ITEM7A, 'See Item 7 under "Financial Instruments".',
                          'ITEM 8 - FINANCIAL STATEMENTS AND SUPPLEMENTARY DATA', prose(40)])

    def test_report_inside_item_7_does_not_end_it(self):
        body = self.emerson()
        heading = D.item_headings(body, '10-K')[0]
        stop = D.item_stop(body, '10-K', heading, body.index(self.ITEM7A))
        self.assertEqual(stop, body.index(self.ITEM7A))
        failures, evidence = D.boundary_guard(body, 'mdna', 0, stop - 1, stop - 1, {'family': 'item', 'items': ['7']})
        self.assertEqual(failures, [])
        # The old end, the report heading, fails: the item's narrative resumes after it.
        cut = body.index("Management's Report on Internal Control") - 1
        failures, _ = D.boundary_guard(body, 'mdna', 0, cut, cut, {'family': 'item', 'items': ['7']})
        self.assertTrue(any('narrative resumes at "Results of Operations"' in failure for failure in failures), failures)

    def test_reports_after_the_item_text_end_it(self):
        # AT&T sets "REPORT OF MANAGEMENT" and the auditor's reports after Item 7A's text, before "ITEM 8".
        body = '\n'.join(['ITEM 7A. QUANTITATIVE AND QUALITATIVE DISCLOSURES ABOUT MARKET RISK', 'Interest Rate Risk', prose(300),
                          'Foreign Exchange Risk', prose(200), 'AT&T Inc.', 'REPORT OF MANAGEMENT', prose(150),
                          'Assessment of Internal Control', prose(100), 'REPORT OF INDEPENDENT REGISTERED PUBLIC ACCOUNTING FIRM',
                          'Critical Audit Matters', prose(200), 'ITEM 8. FINANCIAL STATEMENTS AND SUPPLEMENTARY DATA',
                          'Consolidated Statements of Income'] + [f'Line item {n} $ {n},000 $ {n + 1},000' for n in range(12)])
        heading = D.item_headings(body, '10-K')[0]
        stop = D.item_stop(body, '10-K', heading, body.index('ITEM 8.'))
        self.assertEqual(body[stop:].strip().split('\n')[0], 'REPORT OF MANAGEMENT')

    def test_titled_mdna_runs_past_supplemental_information(self):
        # CNH: "Supplemental Information" sits inside its MD&A, before "Liquidity and Capital Resources".
        body = '\n'.join(["Management's Discussion and Analysis", prose(400), 'Supplemental Information', prose(200),
                          'Liquidity and Capital Resources', prose(300), 'Critical Accounting Estimates', prose(200),
                          'REPORT OF INDEPENDENT REGISTERED PUBLIC ACCOUNTING FIRM', prose(100)])
        start, _, stop, _ = D.locate_titled_section(body, ["Management's Discussion and Analysis"], mdna=True)
        self.assertTrue(body[stop:].strip().startswith('REPORT OF INDEPENDENT'))
        # Progressive: its ten-year "Supplemental Information" follows the MD&A, and nothing of the MD&A after it.
        body = '\n'.join(["Management's Discussion and Analysis", prose(400), 'Supplemental Information', 'Ten-Year Summary',
                          'Net premiums written 1,234 2,345 3,456', 'Performance Graph', prose(60)])
        start, _, stop, _ = D.locate_titled_section(body, ["Management's Discussion and Analysis"], mdna=True)
        self.assertTrue(body[stop:].strip().startswith('Supplemental Information'))

    def test_narrative_resumes(self):
        lines = list(_heading_lines('\n'.join(['Report of Management', prose(40), 'Results of Operations', prose(40)])))
        self.assertTrue(D._narrative_resumes(lines, 0, 10 ** 6, '\n'.join(line for _, _, line in lines)))
        lines = list(_heading_lines('\n'.join(['Report of Management', prose(40), 'Critical Audit Matters', prose(40)])))
        self.assertFalse(D._narrative_resumes(lines, 0, 10 ** 6, '\n'.join(line for _, _, line in lines)))

    def test_bare_running_label_gives_way_to_the_titled_heading(self):
        # Microsoft: "PART I" / "Item 1" over its forward-looking note, then "PART I" / "ITEM 1. BUSINESS".
        body = '\n'.join(['PART I', 'Item 1', 'Note About Forward-Looking Statements', prose(100), 'PART I', 'ITEM 1. BUSINESS',
                          'GENERAL', prose(300), 'ITEM 1A. RISK FACTORS', prose(200)])
        heading = D.item_headings(body, '10-K')[0]
        self.assertEqual(heading['line'], 'ITEM 1. BUSINESS')


class TopicalLayoutTests(unittest.TestCase):
    """M5 (Citigroup), M10, and the new cross-reference-index filers (Morgan Stanley, General Electric, Intel)."""

    def test_wrapped_contents_and_body_titles(self):
        contents = ['OVERVIEW', '4', 'Non-GAAP Financial Measures', '4', 'MANAGEMENT’S DISCUSSION AND ANALYSIS',
                    'OF FINANCIAL CONDITION AND RESULTS OF OPERATIONS', '8', 'Executive Summary', '8', 'Recent Developments', '11',
                    'Segment Revenues and Income (Loss)', '16', 'CAPITAL RESOURCES', '37', 'RISK FACTORS', '49',
                    'SUSTAINABILITY', '62', 'MANAGING GLOBAL RISK', '64']
        body = '\n'.join(contents + ['OVERVIEW', prose(300), 'Non-GAAP Financial Measures', prose(100),
                                     'MANAGEMENT’S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION', 'AND RESULTS OF OPERATIONS',
                                     'Executive Summary', prose(300), 'Recent Developments', prose(100),
                                     'Segment Revenues and Income (Loss)', prose(300), 'CAPITAL RESOURCES', prose(300),
                                     'RISK FACTORS', prose(400), 'SUSTAINABILITY', prose(100), 'MANAGING GLOBAL RISK', prose(100)])
        found = D.topical_sections(body, ['business', 'risk_factors', 'mdna'])
        self.assertEqual({key: body[value[1]:].strip().split('\n')[0] for key, value in found.items()},
                         {'business': 'MANAGEMENT’S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION',
                          'mdna': 'CAPITAL RESOURCES', 'risk_factors': 'SUSTAINABILITY'})

    def test_contents_table_with_a_part_and_item_column(self):
        # Morgan Stanley: "Business" / "I 1" / "5", "Risk Factors" / "1A" / "13".
        contents = ['Table of Contents Part Item Page', 'Business', 'I 1', '5', 'Overview', '5', 'Business Segments', '5',
                    'Competition', '5', 'Human Capital', '11', 'Information about our Executive Officers', '12', 'Risk Factors', '1A',
                    '13', 'Cybersecurity', '1C', '24', 'Management’s Discussion and Analysis of Financial Condition and Results '
                    'of Operations', 'II 7', '26', 'Introduction', '26', 'Executive Summary', '27',
                    'Quantitative and Qualitative Disclosures about Risk', '7A', '58']
        body = '\n'.join(contents + ['Business', prose(200), 'Overview', prose(100), 'Business Segments', prose(100), 'Competition',
                                     prose(100), 'Human Capital', prose(100), 'Information about our Executive Officers', prose(100),
                                     'Risk Factors', prose(300), 'Cybersecurity', prose(100),
                                     'Management’s Discussion and Analysis of Financial Condition and Results of Operations',
                                     'Introduction', prose(300), 'Executive Summary', prose(300),
                                     'Quantitative and Qualitative Disclosures about Risk', prose(100)])
        found = D.topical_sections(body, ['business', 'risk_factors', 'mdna'])
        # Item 1 keeps its executive officers; it ends at Risk Factors.
        self.assertEqual(body[found['business'][1]:].strip().split('\n')[0], 'Risk Factors')
        self.assertIn('Information about our Executive Officers', body[found['business'][0]:found['business'][1]])
        self.assertEqual(body[found['risk_factors'][1]:].strip().split('\n')[0], 'Cybersecurity')

    def test_run_in_topic_headings(self):
        # General Electric: "About GE Aerospace 4" in its contents; "ABOUT GE AEROSPACE. General Electric ..." in the body.
        contents = ['TABLE OF CONTENTS', 'Page', 'Forward-Looking Statements', '3', 'About GE Aerospace', '4',
                    'Management’s Discussion and Analysis of Financial Condition and Results of Operations (MD&A)', '7',
                    'Consolidated Results', '8', 'Segment Operations', '9', 'Capital Resources and Liquidity', '12',
                    'Cybersecurity', '23', 'Risk Factors', '24', 'Legal Proceedings', '31']
        run_in = lambda title: f'{title}. ' + PROSE + ' ' + PROSE  # noqa: E731
        body = '\n'.join(contents + [run_in('FORWARD-LOOKING STATEMENTS'), prose(60), run_in('ABOUT GE AEROSPACE'), prose(300),
                                     run_in('MANAGEMENT’S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION AND RESULTS OF '
                                            'OPERATIONS (MD&A)'), run_in('CONSOLIDATED RESULTS'), prose(300),
                                     run_in('SEGMENT OPERATIONS'), prose(200), run_in('CAPITAL RESOURCES AND LIQUIDITY'),
                                     prose(200), 'CYBERSECURITY', prose(100), run_in('RISK FACTORS'), prose(300),
                                     run_in('LEGAL PROCEEDINGS'), prose(60)])
        found = D.topical_sections(body, ['business', 'risk_factors', 'mdna'])
        self.assertEqual(found['business'][2], 'ABOUT GE AEROSPACE')
        self.assertTrue(body[found['business'][1]:].strip().startswith('MANAGEMENT’S DISCUSSION'))
        self.assertTrue(body[found['mdna'][1]:].strip().startswith('CYBERSECURITY'))
        self.assertTrue(body[found['risk_factors'][1]:].strip().startswith('LEGAL PROCEEDINGS'))
        failures, _ = D.boundary_guard(body, 'business', found['business'][0], found['business'][1], found['business'][1],
                                       {'family': 'item', 'items': ['1'], 'named': found['business'][2], 'subsection': True,
                                        'next_titles': found['business'][3]})
        self.assertEqual(failures, [])

    def test_index_captions_add_a_part(self):
        # Intel: the cross-reference index gives "Critical accounting estimates" under Item 7; its contents list sets it
        # after Properties (Item 2) and market risk (Item 7A).
        contents = ['Overview', '3', "Management's Discussion and Analysis", 'Operating Segment Results', '21',
                    'Liquidity and Capital Resources', '29', 'Properties', '32',
                    'Quantitative and Qualitative Disclosures About Market Risk', '33', 'Critical Accounting Estimates', '34',
                    'Risk Factors', '37', 'Other Key Information', '52']
        index = ['Form 10-K Cross-Reference Index', "Item 7. Management's Discussion and Analysis of Financial Condition and "
                 'Results of Operations:', 'Liquidity and capital resources', 'Pages 29-32', 'Results of operations', 'Pages 18-29',
                 'Critical accounting estimates', 'Pages 34-36, 65-72',
                 'Item 7A. Quantitative and Qualitative Disclosures About Market Risk', 'Pages 33']
        body = '\n'.join(contents + ['Overview', prose(200), "Management's Discussion and Analysis", prose(100),
                                     'Operating Segment Results', prose(300), 'Liquidity and Capital Resources', prose(200),
                                     'Properties', prose(100), 'Quantitative and Qualitative Disclosures About Market Risk',
                                     prose(100), 'Critical Accounting Estimates', prose(300), 'Risk Factors', prose(300),
                                     'Other Key Information', prose(60)] + index)
        parts = {}
        found = D.topical_sections(body, ['mdna'], parts)
        self.assertTrue(body[found['mdna'][1]:].strip().startswith('Properties'))
        self.assertEqual([(body[start:].split('\n')[0], body[end:].strip().split('\n')[0]) for start, end, _ in parts['mdna']],
                         [('Critical Accounting Estimates', 'Risk Factors')])

    def test_index_row_without_a_topic_is_a_gap(self):
        # Review 3's probe: Item 1A and Item 7 bodies are page references and nothing else names the topics.
        body = '\n'.join(['PART I', 'Item 1. Business', prose(300), 'Item 1A. Risk Factors', 'Pages 37-51',
                          'Item 1B. Unresolved Staff Comments', 'None.', 'Item 2. Properties', prose(100), 'PART II',
                          'Item 7. Management’s Discussion and Analysis of Financial Condition and Results of Operations',
                          'Pages 20-36', 'Item 7A. Quantitative and Qualitative Disclosures About Market Risk',
                          'Interest rate risk and foreign currency risk. ' + prose(100), 'Item 8. Financial Statements and '
                          'Supplementary Data', prose(100), 'Item 9. Changes in and Disagreements with Accountants', 'None.'])

        class Cache:
            network_calls = 0

            def fetch_text(self, url):
                raise D.DossierFetchError('no network in this test')

        collector = D._Collector(Cache(), (5, 10), {'peer': {}, 'earlier': {}}, 4, 3)
        doc = {'doc_id': 'D1', 'role': 'annual_report', 'ticker': 'TEST', 'form': '10-K', 'sections': [], '_profile': None}
        collector.documents.append(doc)
        collector.texts['D1'] = body
        collector.annual_sections(doc, body, 'annual_report', {'ticker': 'TEST', 'cik': 1},
                                  {'accessionNumber': '0000000001-26-000001', 'form': '10-K'}, D.ANNUAL_KEYS)
        gaps = {gap['section']: gap['reason'] for gap in collector.gaps}
        self.assertIn('row of a cross-reference index', gaps['risk_factors'])
        self.assertIn('row of a cross-reference index', gaps['mdna'])


class TitleTests(unittest.TestCase):
    """IBM's and Mesabi Trust's exhibit-13 titles; M6's hyphens."""

    def test_management_discussion_and_wrapped_capitals(self):
        self.assertTrue(D._MDNA_TITLE.match('Management Discussion'))  # IBM's annual report
        body = '\n'.join(['TRUSTEES’ DISCUSSION AND ANALYSIS OF FINANCIAL', 'CONDITION AND RESULTS OF OPERATIONS', prose(300),
                          'TO THE HOLDERS OF', 'CERTIFICATES OF BENEFICIAL INTEREST IN', 'MESABI TRUST', 'THE TRUST ESTATE',
                          prose(100)])
        found = D.locate_titled_section(body, ['Trustees’ Discussion and Analysis of Financial Condition and Results of '
                                               'Operations'], mdna=True)
        self.assertEqual(found[0], 0)

    def test_non_breaking_hyphens_read_as_hyphens(self):
        cleaned, _ = D.clean_document('<html><body><p>2025 Grants of Plan‑Based Awards Table</p><p>Long‐Term</p>'
                                      '</body></html>')
        self.assertEqual(cleaned, '2025 Grants of Plan-Based Awards Table\nLong-Term')
        self.assertTrue(D._GRANTS_HEAD.search(cleaned))


class SummaryCompensationTests(unittest.TestCase):
    """B2: a wrapped column header is no section heading; a table without its rows of figures is no table."""

    def test_wrapped_header_cell_does_not_end_the_table(self):
        header = ['Name', 'and', 'principal position', '(a)', 'Year', '(b)', 'Salary', '($)', '(c)', 'Change', 'in', 'pension',
                  'value and', 'nonqualified deferred compensation earnings3', '($)', '(h)', 'Total', '($)', '(j)']
        rows = ['Daniel Schulman*', 'Chief Executive Officer', '2025', '375,000', '32,774,795', '937,500', '223,721',
                '34,311,016', 'Anthony Skiadas', 'Executive Vice President and Chief Financial Officer', '2025', '875,000',
                '9,000,000', '1,500,000', '11,375,000']
        body = '\n'.join(['Compensation tables', 'Summary compensation', 'The following table provides information about the '
                          'compensation paid to each of our named executive officers in 2025, 2024 and 2023.'] + header + rows +
                         ['Plan-based awards', 'The following table provides information about the awards granted in 2025.'] +
                         ['Grants of plan-based awards'] + rows[:4])
        lines = list(_heading_lines(body))
        index = next(index for index, (_, _, line) in enumerate(lines) if line.startswith('nonqualified deferred'))
        self.assertTrue(D._continuation(lines, index))
        found, _, _, _ = D.proxy_sections(body)
        start, _, _, stop, _, _ = found['summary_compensation_table']
        self.assertIn('34,311,016', body[start:stop])
        self.assertTrue(body[stop:].strip().startswith('Plan-based awards'))

    def test_header_only_table_is_a_gap(self):
        header = 'Summary compensation\nName and principal position Year Salary ($) Bonus ($) Stock awards ($) Total ($)'
        self.assertTrue(D.section_problems(header, 'summary_compensation_table', 0, len(header)))
        full = header + '\nJane Doe 2025 1,000,000 0 9,000,000 10,500,000\nJohn Roe 2025 700,000 0 4,000,000 5,000,000'
        self.assertEqual(D.section_problems(full, 'summary_compensation_table', 0, len(full)), [])


class CdnaTopicTests(unittest.TestCase):
    """M1, M2: topic windows are not cut at table rows, and the topic's own section wins."""

    def proxy(self, rows):
        body = '\n'.join(['Compensation Discussion and Analysis', 'This discussion describes our program for 2025 and the '
                          'compensation of our named executive officers.', prose(400)] + rows +
                         ['Compensation Committee Report', 'The Committee reviewed the CD&A with management.'])
        found, _, reasons, _ = D.proxy_sections(body)
        return body, found, reasons

    def test_table_rows_are_no_parts(self):
        # AT&T's free-cash-flow adjustments: "Severance & Restructure" / "$897"; Airbnb's scorecard row "Business
        # Performance" under its column headers.
        rows = ['2025 Short-Term Incentive Awards – Performance Targets', 'The Committee set targets for the measures of the '
                '2025 short-term incentive awards, weighted as shown below, at the start of the year.', prose(80),
                'Adjustments per Grant Terms:', 'Merger & Acquisition Activity', '$98', 'Natural Disaster', '$305',
                'Severance & Restructure', '$897', 'Legal Matter', '$372',
                'Strategic Metric Results—20% Weighting', 'The strategic metric paid out at 105% of target for 2025, based on '
                'the objectives the Committee set.', prose(80), 'Perquisites', 'We provide limited perquisites to our named '
                'executive officers, as described below.', prose(80)]
        body, found, _ = self.proxy(rows)
        start, _, _, stop, _, _ = found['annual_incentive']
        self.assertIn('Strategic Metric Results', body[start:stop])
        self.assertNotIn('We provide limited perquisites', body[start:stop])

    def test_core_patterns(self):
        core = dict((key, core) for key, core, _, _ in D.CDNA_TOPICS)
        self.assertTrue(D._topic_heading('TOTAL TARGET COMPENSATION MIX', core['pay_mix']))  # Mondelez
        self.assertTrue(D._topic_heading('2025 Short-Term Plan performance measures and weightings', core['annual_incentive']))
        self.assertTrue(D._topic_heading('AIP', core['annual_incentive']))  # Mondelez
        self.assertTrue(D._topic_heading('Equity-Based Long-Term Incentive: Retention RSUs', core['long_term_incentive']))
        self.assertFalse(D._topic_heading('Our Pay for Performance Philosophy and Framework', core['annual_incentive']))

    def test_run_in_heading(self):
        line = ('Annual Cash Incentive. In determining 2025 annual cash incentive awards, the Committee considered the '
                'Company\'s performance against its adjusted EPS and sales goals, weighted 60% and 40%.')
        self.assertEqual(D._run_in_title(line), 'Annual Cash Incentive')
        self.assertIsNone(D._run_in_title('Mr. Karsanbhai led the Company to record results in 2025, and the Committee noted '
                                          'his leadership of the portfolio transformation.'))

    def test_program_section_beats_one_officers_paragraph(self):
        # Allstate: "Annual Cash Incentive Awards" over "Step 1: How Performance Goals Are Established" and its
        # paragraph, against the CEO's 50-word "Annual Incentive (Cash)".
        rows = ['Annual Cash Incentive Awards', 'Step 1: How Performance Goals Are Established',
                'The Committee sets annual performance goals for adjusted net income, the measure that funds the corporate '
                'pool, at threshold, target and maximum levels weighted 100% to the pool.', prose(300),
                'Step 2: Corporate Pool Funded Based on Actual Performance', 'Adjusted net income was 112% of target, and '
                'the pool was funded at 130% of target for 2025.', prose(100), 'Chair and Chief Executive Officer',
                'Annual Incentive (Cash)', 'Mr. Wilson received an annual incentive of $4,800,000, 130% of his target of '
                '$3,692,308, as the corporate pool was funded at 130%.']
        body, found, _ = self.proxy(rows)
        self.assertEqual(found['annual_incentive'][4], 'Annual Cash Incentive Awards')


class TenureTests(unittest.TestCase):
    """M3, M8, MINOR 5: board tenure is a stated average or median with its figure, never an age or one biography."""

    def test_statements(self):
        cases = {
            'Verizon': (['Board tenure and age*', '5.7', 'years', 'average tenure', '63.4', 'years old', 'average age'],
                        '5.7\nyears\naverage tenure'),
            'Allstate': (['•Average tenure of independent director nominees is eight years, and 10 out of 11 director '
                          'nominees are independent'], 'eight years'),
            'Morgan Stanley': (['KEY STATISTICS ON BOARD SUCCESSION', '7 years', '66 years', '5',
                                'Average tenure of Board upon election at annual meeting',
                                'Average age of Board upon election at annual meeting'], '7 years'),
            'Chevron': (['42%', '25%', '7.2 years', '68', 'are women', '(as of May 27, 2026)', 'are people of color',
                         '(as of May 27, 2026)', 'average tenure', '(as of May 27, 2026)', 'average age'], '7.2 years'),
            'IBM': (['We have a deliberate mix of age, tenure and perspectives on the Board, which reflects our ongoing '
                     'refreshment.', '7', 'Average tenure in years of our director nominees as of the date of the Annual '
                     'Meeting', '92%'], '7\nAverage tenure in years'),
            'Deere': (['tenure balance', 'age distribution', 'Avg. Tenure:(1)', '5.9 yrs', 'Avg. Age:(1)', '63.1 yrs'],
                      '5.9 yrs'),
            'Booking': (['<4 Years', 'Tenure', 'Average: 6.9', '3'], 'Average: 6.9'),
            'Realty Income': (['Average Tenure (years): 11'], '11'),
            'Goldman Sachs': (['Nominee Tenure', '∎ Average tenure: ~7 years', '∎ Median tenure: ~7 years'], '~7 years'),
            'UnitedHealth': (['His appointment marks the fourth new independent director added to the Board since 2021 and has '
                              'resulted in an average independent director tenure of 5.6 years, a decline of 61% since 2021.'],
                             '5.6 years'),
            'Microsoft': (['Board tenure. We are committed to board refreshment. To strike a balance, the Board seeks to '
                           'maintain an average tenure of 10 years or less for its independent directors as a group. The '
                           'average tenure for our independent director nominees is 6.7 years.'], '6.7 years'),
            'General Electric': (['Board Nominees', 'TENURE', '5.1 years average tenure', '1 New (<1 year)'], '5.1 years'),
        }
        for name, (rows, held) in cases.items():
            found = statement(rows)
            self.assertIsNotNone(found, name)
            self.assertIn(held, found, name)
            self.assertNotIn('63.4', found, name)
            self.assertNotIn('maintain an average tenure', found, name)
            self.assertTrue(D.stated_tenure(found), name)

    def test_no_statement(self):
        cases = {
            'Allstate biography': ['Director since 2020 (5 years of tenure)', 'Professional Experience',
                                   'CFO of Viridon, a company that owns and operates energy assets.'],
            'Prologis executives': ['Our long-term succession planning produced a leadership team with institutional '
                                    'knowledge. All current executive officers were developed, retained and promoted from '
                                    'within. This group has an average tenure of 19 years, fostering continuity.'],
            'Microsoft target': ['Board tenure policy that seeks to maintain an average tenure of 10 years or less for the '
                                 'Board’s independent directors as a group'],
            'Prologis mix': ['Board tenure mix', '4 directors under 4 yrs', '4 directors 6-12 yrs', '3 directors over 12 yrs'],
            'Verizon age only': ['average age', '63.4', 'years old'],
            'Simon employees': ['o The average tenure of an employee of Simon is 9.4 years, which exceeds the average tenure '
                                'in our industry.'],
        }
        for name, rows in cases.items():
            self.assertIsNone(statement(rows), name)


class OwnershipTests(unittest.TestCase):
    """M4: a 5% heading over prose is no ownership heading; a holder above 5% is a figure, not the phrase."""

    def test_names_a_holder_above_five_percent(self):
        self.assertFalse(D._names_five_percent('5% Shareholders\nFor information on transactions with holders of more than '
                                               '5% of our common stock, see below.'))
        self.assertTrue(D._names_five_percent('BlackRock, Inc.\n23,010,145\n7.80'.replace('7.80', '7.80%')))

    def test_related_party_paragraph_is_no_start_and_leading_footer_is_a_page_break(self):
        footer = '{} Goldman Sachs | Proxy Statement for the 2026 Annual Meeting of Shareholders'
        rows = []
        for page in range(80, 86):
            rows += [prose(200), footer.format(page)]
        rows += ['5% Shareholders', 'For information on transactions involving Goldman Sachs and BlackRock, Inc., State '
                 'Street Corporation and The Vanguard Group, Inc., see the related person transactions above.',
                 footer.format(88), 'BENEFICIAL OWNERSHIP', 'Beneficial Ownership of Directors and Executive Officers',
                 'The following table contains information as of March 2, 2026 regarding beneficial ownership of Common Stock.',
                 'Name', 'Number of Shares', 'David Solomon', '143,146', '*', 'John Waldron', '98,000', '*',
                 'All directors, nominees, NEOs and other executive officers as a group (24 persons)', '1,234,567', '0.4%',
                 footer.format(90), 'BENEFICIAL OWNERSHIP', 'Beneficial Owners of More than Five Percent',
                 'Based on filings made under Section 13(d) and Section 13(g), the only persons known to us to own more than 5% '
                 'are listed below.', 'BlackRock, Inc.', '23,010,145', '7.80%', 'State Street Corporation', '19,616,360', '6.70%',
                 footer.format(91), 'ADDITIONAL INFORMATION', 'How to contact us and other information about the meeting.']
        body = '\n'.join(rows)
        self.assertIn(start_of(body, footer.format(90)), D.page_layout(body)[0])
        start, _, _, stop, title, _ = D._ownership_span(body, list(_heading_lines(body)), set())
        self.assertNotIn('For information on transactions', body[start:stop])
        self.assertIn('23,010,145', body[start:stop])
        self.assertTrue(body[stop:].strip().split('\n')[-0].startswith(footer.format(91)) or
                        'ADDITIONAL INFORMATION' in body[stop:stop + 200])
        self.assertEqual(D.section_problems(body, 'beneficial_ownership', start, stop), [])


class ContentCheckTests(unittest.TestCase):
    """The layout-independent checks every section passes, and a correct section is never refused by them."""

    def test_share_band(self):
        with mock.patch.dict(D.SHARE_BANDS, {('mdna', '10-K'): (0.05, 0.6)}):
            context = {'form': '10-K', 'role': 'annual_report', 'doc_words': 40000}
            short = 'Item 7. MD&A\n' + prose(1300)
            self.assertTrue(D.section_problems(short, 'mdna', 0, len(short), context))
            full = 'Item 7. MD&A\n' + prose(9700)
            self.assertEqual(D.section_problems(full, 'mdna', 0, len(full), context), [])
            self.assertEqual(D.section_problems(short, 'mdna', 0, len(short), dict(context, part=2)), [])

    def test_incentive_sections_hold_measures(self):
        good = ('Annual Incentive Plan\nThe 2025 plan pays on adjusted EPS (weighted 50%), revenue growth (30%) and free cash '
                'flow (20%), each with threshold, target and maximum goals set by the Committee at the start of the year. ' * 2)
        self.assertEqual(D.section_problems(good, 'annual_incentive', 0, len(good)), [])
        bad = 'Annual Incentive (Cash)\nMr. Wilson received an annual incentive for 2025 as described in the table above.'
        self.assertTrue(D.section_problems(bad, 'annual_incentive', 0, len(bad)))
        lti = ('Long-Term Incentive Awards\nPSUs vest after three years based on relative TSR (50%) and ROIC (50%); RSUs vest '
               'ratably over three years. The 2025 grants were made at target values set by the Committee. ' * 2)
        self.assertEqual(D.section_problems(lti, 'long_term_incentive', 0, len(lti)), [])
        cell = 'PSUs**\n$ 12,000,000\n$ 11,500,000'
        self.assertTrue(D.section_problems(cell, 'long_term_incentive', 0, len(cell)))


class ReadingCopyTests(unittest.TestCase):
    """M9: every gap reaches the writer when the budget allows; warnings first; the notes list given once."""

    def dossier(self):
        notes = '(notes found: 1 Summary of Significant Accounting Policies; 2 Revenue; 3 Leases; 4 Debt; 5 Income Taxes)'
        gaps = [{'doc_id': 'D1', 'role': 'annual_report', 'ticker': 'X', 'section': key,
                 'reason': f'no note matches this topic {notes}'} for key in ('segment_note', 'commitments_note')]
        gaps += [{'doc_id': None, 'role': 'peer_annual_report', 'ticker': 'Y', 'section': 'mdna_overview',
                  'reason': 'no MD&A was located'},
                 {'doc_id': 'D1', 'role': 'annual_report', 'ticker': 'X', 'section': 'mdna', 'reason': 'no MD&A heading'}]
        gaps += [{'doc_id': 'D2', 'role': 'quarterly_report', 'ticker': 'X', 'section': 'mdna',
                  'reason': f'no MD&A heading was found in the quarterly report number {n}'} for n in range(20)]
        return {'issuer': 'X', 'ticker': 'X', 'documents': [], 'gaps': gaps,
                'warnings': ['the SEC filing list used was retrieved 2026-11-01']}

    def test_all_gaps_when_the_budget_allows(self):
        copy = D.reading_copy(self.dossier(), 30000)
        self.assertEqual(copy['gaps_omitted'], 0)
        block = copy['text'].split('=== end gaps ===')[0].split('\n')[2:]
        self.assertTrue(block[0].startswith('- warning: the SEC filing list'))
        self.assertTrue(block[1].startswith('- X annual_report mdna'))  # the priority order: the 10-K's MD&A first
        self.assertEqual(sum('Summary of Significant Accounting Policies' in line for line in block), 1)
        self.assertIn('(notes found: as listed above)', copy['text'])

    def test_small_budget_still_counts_what_it_leaves_out(self):
        copy = D.reading_copy(self.dossier(), 400)
        self.assertGreater(copy['gaps_omitted'], 0)
        self.assertLessEqual(copy['words'], 400)


class FetchAndOmissionTests(unittest.TestCase):
    """A cut-short body is a fetch failure (Morgan Stanley's 10-K); M8's omission rule."""

    def test_incomplete_read_is_retried_then_a_fetch_error(self):
        class Response:
            headers = type('H', (), {'get_content_type': staticmethod(lambda: 'text/html')})()

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def geturl(self):
                return 'https://www.sec.gov/Archives/edgar/data/1/x.htm'

            def read(self, limit):
                raise IncompleteRead(b'partial')

        with mock.patch.object(D, 'open_http', return_value=Response()), mock.patch.object(D, 'user_agent', return_value='t'), \
                mock.patch.object(D.time, 'sleep'):
            with self.assertRaises(D.DossierFetchError):
                D.sec_fetch('https://www.sec.gov/Archives/edgar/data/1/x.htm')

    def test_omitted_means_the_part_itself(self):
        overview = ('AT&T Inc. is a holding company whose subsidiaries and affiliates operate worldwide; the names of '
                    'subsidiaries and affiliates generally have been omitted. ' + PROSE * 8)
        self.assertEqual(D.check_section('mdna_overview', 'Overview\n' + overview)[0], 'ok')
        self.assertEqual(D.check_section('letter', 'Letter to Stockholders\nLetter to Stockholders is intentionally omitted '
                                                   'from Exhibit 13. ' + PROSE * 12)[0], 'reject')


class EarningsReleaseTests(unittest.TestCase):
    """M7: a results release filed under Item 7.01 after the last Item 2.02 release is the latest release."""

    def test_release_under_item_7_01(self):
        def columns(rows):
            keys = ('accessionNumber', 'filingDate', 'reportDate', 'form', 'items', 'primaryDocument', 'primaryDocDescription')
            return {key: [row.get(key, '') for row in rows] for key in keys}

        cik = 1567094
        rows = [{'form': '8-K', 'filingDate': '2026-11-09', 'reportDate': '2026-11-07', 'accessionNumber': '0001567094-26-000090',
                 'primaryDocument': 'q3.htm', 'items': '7.01,9.01'},
                {'form': '10-Q', 'filingDate': '2026-10-31', 'reportDate': '2026-09-30', 'accessionNumber': '0001567094-26-000080',
                 'primaryDocument': 'q.htm'},
                {'form': '8-K', 'filingDate': '2026-08-03', 'reportDate': '2026-08-01', 'accessionNumber': '0001567094-26-000050',
                 'primaryDocument': 'q2.htm', 'items': '2.02,9.01'}]
        site = {'https://www.sec.gov/files/company_tickers.json': {'0': {'cik_str': cik, 'ticker': 'CNH', 'title': 'CNH'}},
                f'https://data.sec.gov/submissions/CIK{cik:010d}.json': {'cik': f'{cik:010d}', 'name': 'CNH Industrial N.V.',
                                                                         'sic': '3523', 'filings': {'recent': columns(rows),
                                                                                                    'files': []}}}
        folder = f'https://www.sec.gov/Archives/edgar/data/{cik}/'
        for row, exhibit, opening in ((rows[0], 'ex991q326.htm', 'CNH Reports Third Quarter 2026 Results'),
                                      (rows[2], 'ex991q226.htm', 'CNH Reports Second Quarter 2026 Results')):
            accession = row['accessionNumber']
            site[f"{folder}{accession.replace('-', '')}/{accession}-index.htm"] = (
                '<table><tr><td>1</td><td>Release</td><td><a href="/Archives/edgar/data/%d/%s/%s">%s</a></td><td>EX-99.1</td>'
                '</tr></table>' % (cik, accession.replace('-', ''), exhibit, exhibit))
            site[f"{folder}{accession.replace('-', '')}/{exhibit}"] = (
                f'<html><body><p>{opening}</p><p>{PROSE * 20} Revenues were $4.9 billion in the quarter.</p></body></html>')

        def fetch(address):
            if address not in site:
                raise D.DocumentNotFound('HTTP 404 from www.sec.gov')
            value = site[address]
            return (json.dumps(value) if isinstance(value, dict) else value).encode('utf-8')

        with tempfile.TemporaryDirectory() as directory:
            collector = D._Collector(D.DocumentCache(Path(directory), fetch), (), {'peer': {}, 'earlier': {}}, 4, 3)
            company = collector.company('CNH')
            collector.earnings(company)
        release = next(doc for doc in collector.documents if doc['role'] == 'earnings_release')
        self.assertEqual(release['filing_date'], '2026-11-09')
        self.assertIn('Items 7.01,9.01 (not 2.02)', release['exhibit_located_by'])


if __name__ == '__main__':
    unittest.main()
