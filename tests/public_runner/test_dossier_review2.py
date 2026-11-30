"""The dossier collector on the findings of the second review (2026-11-29) and on its boundary guard.

Excerpts are verbatim lines of the cleaned filings of Chevron, Intel, American
Express, Progressive, Duke Energy and Deere (``fixtures/dossier_review2_excerpts.json``,
whole lines selected from each document); the other tests build the smallest text
that carries the rule. Each test names the finding or rule it guards. No network, no
model calls.
"""
import html
import json
from pathlib import Path
import tempfile
import unittest

from investmentideas import dossier as D
from investmentideas.research import _heading_lines

FIXTURES = Path(__file__).with_name('fixtures')
EXCERPTS = json.loads((FIXTURES / 'dossier_review2_excerpts.json').read_text(encoding='utf-8'))
PROSE = ('The company reviews its operations each year and describes the results, the risks it faces and the plans it '
         'has for the coming periods in this section of the report.')


def text(name):
    return '\n'.join(EXCERPTS[name]['lines'])


def prose(words):
    """Plain prose of about ``words`` words, one sentence per line."""
    count = max(1, words // len(PROSE.split()))
    return '\n'.join([PROSE] * count)


def line_start(body, line):
    return next(start for start, _, other in _heading_lines(body) if other == line)


def as_html(rows):
    return '<html><body>' + ''.join(f'<div>{html.escape(row, quote=False)}</div>' for row in rows) + '</body></html>'


def columns(rows):
    keys = ('accessionNumber', 'filingDate', 'reportDate', 'form', 'items', 'primaryDocument', 'primaryDocDescription')
    return {key: [row.get(key, '') for row in rows] for key in keys}


def filing(form, filed, period, accession, document, items=''):
    return {'form': form, 'filingDate': filed, 'reportDate': period, 'accessionNumber': accession,
            'primaryDocument': document, 'items': items}


def world(companies, tickers, pages):
    """fetch(url) over a small sec.gov: {cik: (name, rows)}, {ticker: cik}, {url path after /data/: body}."""
    site = {'https://www.sec.gov/files/company_tickers.json':
            {str(number): {'cik_str': cik, 'ticker': ticker, 'title': companies[cik][0]}
             for number, (ticker, cik) in enumerate(tickers.items())}}
    for cik, (name, rows) in companies.items():
        site[f'https://data.sec.gov/submissions/CIK{cik:010d}.json'] = {
            'cik': f'{cik:010d}', 'name': name, 'sic': '2911', 'filings': {'recent': columns(rows), 'files': []}}
    for path, body in pages.items():
        site['https://www.sec.gov/Archives/edgar/data/' + path] = body

    def fetch(address):
        if address not in site:
            raise D.DocumentNotFound('HTTP 404 from www.sec.gov')
        value = site[address]
        return (json.dumps(value) if isinstance(value, dict) else value).encode('utf-8')
    return fetch


def ten_k(name):
    return as_html(['UNITED STATES SECURITIES AND EXCHANGE COMMISSION', 'FORM 10-K', name, 'PART I', 'Item 1. Business',
                    prose(300), 'Item 1A. Risk Factors', 'Our business faces many risks.', prose(300), 'PART II',
                    'Item 7. Management’s Discussion and Analysis of Financial Condition and Results of Operations',
                    'Overview', 'Results of operations and revenues grew in the year.', prose(900),
                    'Item 7A. Quantitative and Qualitative Disclosures About Market Risk',
                    'We are exposed to interest rate and foreign currency market risk.', prose(80),
                    'Item 8. Financial Statements and Supplementary Data', 'Notes to Consolidated Financial Statements',
                    'Note 1. Segment Information', 'We have one segment and report segment revenue.', prose(80),
                    'Note 2. Long-Term Debt', 'Our debt and notes payable mature over time.', prose(80),
                    'Note 3. Income Taxes', 'Our income tax provision is as follows.', prose(80),
                    'Item 9. Changes in and Disagreements with Accountants on Accounting and Financial Disclosure', 'None.'])


def ten_q(name):
    return as_html(['FORM 10-Q', name, 'PART I. FINANCIAL INFORMATION', 'Item 1. Financial Statements', prose(80),
                    'Item 2. Management’s Discussion and Analysis of Financial Condition and Results of Operations',
                    'Results of operations and revenues for the quarter.', prose(400),
                    'Item 3. Quantitative and Qualitative Disclosures About Market Risk', 'No material change.',
                    'Item 4. Controls and Procedures', prose(40)])


class ChevronMdnaTests(unittest.TestCase):
    """B1: an MD&A whose title repeats atop each page starts at its first heading, not a later page header."""

    TITLE = 'Management’s Discussion and Analysis of Financial Condition and Results of Operations'

    def test_first_title_heading_and_quarterly_results_end(self):
        body = text('cvx_mdna')
        start, _, stop, _ = D.locate_titled_section(body, [self.TITLE], mdna=True)
        self.assertTrue(body[start:].startswith(self.TITLE + '\nFinancial Table of Contents\nKey Financial Results'))
        self.assertIn('Consolidated Statement of Income', body[start:stop])  # its own subsection, not an end
        self.assertNotIn('Quarterly Results', body[start:stop])
        self.assertIn('Quarterly Results', body[stop:stop + 80])

    def test_statement_subsection_is_not_a_statement(self):
        lines = list(_heading_lines(text('cvx_mdna')))
        index = next(index for index, (_, _, line) in enumerate(lines) if line == 'Consolidated Statement of Income' and
                     lines[index + 1][2].startswith('Comparative amounts'))
        self.assertFalse(D._statement_follows(lines, index))
        deere = list(_heading_lines(text('deere_statements')))
        index = next(index for index, (_, _, line) in enumerate(deere) if line == 'STATEMENTS OF CONSOLIDATED INCOME')
        self.assertTrue(D._STATEMENT_HEAD.match('STATEMENTS OF CONSOLIDATED INCOME'))  # Deere's wording
        self.assertTrue(D._statement_follows(deere, index))

    def test_guard_rejects_a_page_header_start(self):
        body = text('cvx_mdna')
        starts = [start for start, _, line in _heading_lines(body) if line == self.TITLE]
        failures, _ = D.boundary_guard(body, 'mdna', starts[3], len(body), len(body),
                                       {'family': 'item', 'items': ['7'], 'named': self.TITLE})
        self.assertTrue(any('running page header' in failure for failure in failures), failures)

    def test_market_risk_pointer_to_an_mdna_subsection(self):
        pointer = D.pointer_reference(EXCERPTS['cvx_mdna']['lines'][1])
        self.assertIn(['Financial and Derivative Instruments'], pointer['titles'])
        self.assertTrue(pointer['mdna'])
        body = text('cvx_mdna')
        found = D.locate_titled_section(body, ['Financial and Derivative Instruments'])
        self.assertEqual(found[3], 'Financial and Derivative Instrument Market Risk')


class CommitmentsTests(unittest.TestCase):
    """B2: commitments resolve to the contingencies note, not the lease note."""

    def notes(self, titles):
        body, notes = '', []
        for number, title in titles:
            start = len(body)
            body += f'Note {number}. {title}\n{prose(60)}\n'
            notes.append({'number': number, 'title': title, 'start_char': start, 'end_char': len(body) - 1})
        return body, notes

    def test_contingencies_preferred_and_lease_note_excluded(self):
        body, notes = self.notes([(5, 'Lease Commitments'), (24, 'Other Contingencies and Commitments')])
        topics = D.classify_note_topics(notes, body)
        self.assertEqual(topics['leases_note'][0]['number'], 5)
        self.assertEqual(topics['commitments_note'][0]['number'], 24)
        self.assertGreater(D._commitments_rank('Commitments and Contingencies'), D._commitments_rank('Lease Commitments'))

    def test_contingencies_alone(self):
        body, notes = self.notes([(7, 'Litigation and Other Contingencies'), (8, 'Equity')])
        self.assertEqual(D.classify_note_topics(notes, body)['commitments_note'][0]['number'], 7)

    def test_lone_lease_commitments_note_is_shared(self):
        body, notes = self.notes([(5, 'Lease Commitments'), (6, 'Income Taxes')])
        topics = D.classify_note_topics(notes, body)
        self.assertIs(topics['commitments_note'][0], topics['leases_note'][0])


class SuccessorTests(unittest.TestCase):
    """B3: a successor registrant is followed to its predecessor through the SEC filing data, or is a gap."""

    NEW, OLD = 2115436, 34088

    def site(self, with_predecessor=True):
        succession = filing('8-K12B', '2026-07-01', '2026-07-01', '0001193125-26-291990', 'd8k12b.htm', '2.01,3.03')
        joint = filing('10-Q', '2026-08-03', '2026-06-30', '0000034088-26-000093', 'q2.htm')
        own = filing('10-Q', '2026-11-02', '2026-09-30', '0002115436-26-000020', 'q3.htm')
        old_10k = filing('10-K', '2026-02-18', '2025-12-31', '0000034088-26-000010', 'k2025.htm')
        old_q1 = filing('10-Q', '2026-05-04', '2026-03-31', '0000034088-26-000050', 'q1.htm')
        old_proxy = filing('DEF 14A', '2026-04-08', '', '0001193125-26-100000', 'proxy.htm')
        companies = {self.NEW: ('ExxonMobil Holdings Corp', [own, joint, succession])}
        if with_predecessor:
            companies[self.OLD] = ('EXXON MOBIL CORP', [old_q1, old_proxy, old_10k])
        folder = lambda cik, row: f"{cik}/{row['accessionNumber'].replace('-', '')}/"  # noqa: E731
        pages = {folder(self.NEW, succession) + 'd8k12b.htm': as_html(
                     ['On July 1, 2026, Exxon Mobil Corporation, a New Jersey corporation and the predecessor registrant, '
                      'completed its redomiciliation; ExxonMobil Holdings Corporation is the successor registrant.']),
                 folder(self.NEW, joint) + '0000034088-26-000093-index.htm':
                     '<html><body>EXXON MOBIL CORP (Filer) CIK: 0000034088 ExxonMobil Holdings Corp (Filer) '
                     'CIK: 0002115436</body></html>' if with_predecessor else '<html><body>none</body></html>',
                 folder(self.NEW, joint) + 'q2.htm': ten_q('EXXON MOBIL'), folder(self.NEW, own) + 'q3.htm': ten_q('EXXON'),
                 folder(self.OLD, old_10k) + 'k2025.htm': ten_k('EXXON MOBIL CORPORATION'),
                 folder(self.OLD, old_q1) + 'q1.htm': ten_q('EXXON MOBIL')}
        return world(companies, {'XOM': self.NEW}, pages)

    def test_predecessor_is_followed(self):
        with tempfile.TemporaryDirectory() as folder:
            dossier = D.collect_dossier('XOM', folder, fetch=self.site(), earlier_years=(5,))
        self.assertEqual(dossier['predecessor']['cik'], self.OLD)
        self.assertTrue(any('successor registrant of EXXON MOBIL CORP' in warning for warning in dossier['warnings']))
        annual = [doc for doc in dossier['documents'] if doc['role'] == 'annual_report']
        self.assertEqual((annual[0]['cik'], annual[0]['ticker']), (self.OLD, 'XOM'))
        self.assertIn('mdna', {section['key'] for section in annual[0]['sections']})
        quarters = sorted(doc['period'] for doc in dossier['documents'] if doc['role'] == 'quarterly_report')
        self.assertEqual(quarters, ['2026-03-31', '2026-06-30', '2026-09-30'])
        self.assertIn(('earlier_annual_report', '5y'), {(gap['role'], gap['section']) for gap in dossier['gaps']})

    def test_no_predecessor_is_a_gap_and_quarters_still_read(self):
        with tempfile.TemporaryDirectory() as folder:
            dossier = D.collect_dossier('XOM', folder, fetch=self.site(with_predecessor=False), earlier_years=(5, 10))
        reasons = {(gap['role'], gap['section']): gap['reason'] for gap in dossier['gaps']}
        self.assertIn('successor issuer of another registrant since 2026-07-01', reasons[('annual_report', None)])
        self.assertEqual(len([doc for doc in dossier['documents'] if doc['role'] == 'quarterly_report']), 2)
        self.assertIn(('earlier_annual_report', '5y'), reasons)
        self.assertIn(('earlier_annual_report', '10y'), reasons)


class ItemOrderTests(unittest.TestCase):
    """M1: an item ends at any later item heading, in or out of order; the guard rejects one that holds another item."""

    def test_american_express_ten_q(self):
        body = text('axp_10q')
        heading = next(heading for heading in D.item_headings(body, '10-Q') if (heading['part'], heading['item']) == ('I', '2'))
        stop = D.item_stop(body, '10-Q', heading, len(body))
        self.assertNotIn('ITEM 1. FINANCIAL STATEMENTS', body[heading['start']:stop])
        whole = next(heading2['start'] for heading2 in D.item_headings(body, '10-Q') if heading2['item'] == '3')
        failures, _ = D.boundary_guard(body, 'mdna', heading['start'], whole, whole, {'family': 'item', 'form': '10-Q',
                                                                                     'items': ['2']})
        self.assertTrue(failures)

    def test_a_glossary_inside_the_item_never_ends_it(self):
        # Review 3: an item ends only at the next item heading (or a report set after its narrative); a glossary at
        # either end of Item 7 is the MD&A's own (Schwab opens with one, American Express closes with one).
        start = 'Item 7. Management’s Discussion and Analysis of Financial Condition and Results of Operations'
        front = '\n'.join([start, 'FORWARD-LOOKING STATEMENTS', prose(60), 'GLOSSARY OF TERMS', 'Accounts: brokerage accounts.',
                           prose(600),
                           'Item 7A. Quantitative and Qualitative Disclosures About Market Risk', 'See above.'])
        back = '\n'.join([start, prose(600), 'GLOSSARY OF SELECTED TERMINOLOGY', 'Accounts: card accounts.',
                          'Item 7A. Quantitative and Qualitative Disclosures About Market Risk', 'See above.'])
        for body in (front, back):
            heading = D.item_headings(body, '10-K')[0]
            stop = D.item_stop(body, '10-K', heading, body.index('Item 7A.'))
            self.assertEqual(stop, body.index('Item 7A.'))
            failures, _ = D.boundary_guard(body, 'mdna', 0, stop - 1, stop - 1, {'family': 'item', 'items': ['7']})
            self.assertEqual(failures, [])


class EndOfDocumentTests(unittest.TestCase):
    """M2: the last note and an annual report's MD&A end at the next structural heading, never the end of the file."""

    def test_last_note_ends_at_key_terms(self):
        body = '\n'.join(['Notes to Consolidated Financial Statements', 'Note 1 : Basis of Presentation', prose(60),
                          'Note 2 : Borrowings', prose(60), 'Note 3 : Commitments and Contingencies', prose(80),
                          'Key Terms', 'Term: a definition.', 'Controls and Procedures', prose(60)])
        notes = D.find_notes(body, 0, len(body))
        self.assertTrue(body[notes[-1]['end_char']:].strip().startswith('Key Terms'))
        failures, _ = D.boundary_guard(body, 'commitments_note', notes[-1]['start_char'], len(body), len(body),
                                       {'family': 'note', 'notes': ['3']})
        self.assertTrue(any('Key Terms' in failure for failure in failures), failures)

    def test_annual_report_sections_after_the_mdna(self):
        for line in ('Supplemental Information', 'Performance Graph', 'Quarterly Results', 'Directors and Corporate Officers',
                     'Key Terms', 'Form 10-K Cross-Reference Index'):
            self.assertTrue(D._TOP_END.match(line), line)
        body = text('pgr_ex13')
        found = D.locate_titled_section(body, ['IV. Results of Operations – Investments'])
        self.assertTrue(body[found[2]:].strip().startswith('V. CRITICAL ACCOUNTING ESTIMATES'))  # the next enumerated part

    def test_section_to_the_end_of_its_document_is_doubted(self):
        body = 'Item 1. Business\n' + prose(200)
        context = {'family': 'item', 'items': ['1']}
        failures, evidence = D.boundary_guard(body, 'business', 0, len(body), len(body), context)
        self.assertFalse(failures)
        self.assertIn('end of the document', evidence['end'])
        self.assertTrue(context['doubts'])


class CdnaTests(unittest.TestCase):
    """M3, MINOR 1, MINOR 2: the CD&A opens at its executive summary; stale grants and the SCT chart."""

    def test_executive_summary_far_before_the_next_head(self):
        body = '\n'.join(['executive compensation', 'compensation discussion and analysis', 'executive summary', PROSE,
                          prose(2400), 'compensation discussion and analysis', 'in detail', prose(900),
                          'summary compensation table', 'Name and Principal Position Year Salary Total'])
        lines = list(_heading_lines(body))
        span = D._cdna_span(body, lines, frozenset())
        self.assertEqual(span[0], line_start(body, 'compensation discussion and analysis'))

    def test_chart_titled_like_the_sct_does_not_end_the_cdna(self):
        body = '\n'.join(['Compensation Discussion and Analysis', prose(800), 'Summary Compensation Table*',
                          'Total Direct Compensation', prose(400), 'Compensation Committee Report', prose(60),
                          'Summary Compensation Table', 'Name and Principal Position Year Salary ($) Stock Awards ($) Total']
                         + ['Grants of Plan-Based Awards'])
        found, _, _, cdna = D.proxy_sections(body)
        self.assertEqual(body[cdna[2]:].split('\n')[0], 'Compensation Committee Report')
        self.assertEqual(body[found['summary_compensation_table'][0]:].split('\n')[0], 'Summary Compensation Table')

    def test_older_grant_heading_loses_to_the_latest_year(self):
        # Without the penalty the denser 2023/2024 heading, far after the 2025 one, would win (MINOR 1, Intel).
        dense = 'The PSUs vest on performance goals, performance metrics and performance measures that vest over 3 years.'
        moderate = 'Performance goals, metrics and vesting terms apply, and the performance measures vest.'
        body = '\n'.join(['Compensation Discussion and Analysis', prose(600), '2025 PSU Awards',
                          'The 2025 PSUs vest on performance over three years.', moderate, moderate, prose(1100),
                          '2023 PSUs and 2024 PSUs', dense, '\n'.join([dense] * 12),
                          'Perquisites', 'We provide limited perquisites to executives under the program.', prose(100),
                          'Compensation Committee Report', prose(40)])
        found, _, _, _ = D.proxy_sections(body)
        self.assertEqual(found['long_term_incentive'][4], '2025 PSU Awards')


class NoteAndPointerTests(unittest.TestCase):
    """M4, MINOR 3 and the pointer wordings of the six-company check."""

    def test_our_annual_report_is_exhibit_13(self):
        pointer = D.pointer_reference('The Consolidated Financial Statements of Progressive, along with the related Notes, '
                                      'are incorporated by reference from our Annual Report.')
        self.assertTrue(pointer['external'])
        self.assertFalse(D._EXHIBIT_13.search('information in this Annual Report on Form 10-K'))

    def test_note_titles(self):
        self.assertTrue(D._note_matches('debt_note', dict(D.NOTE_KEYS)['debt_note'], 'Indebtedness and Derivative Financial Instruments'))
        self.assertFalse(D._note_matches('debt_note', dict(D.NOTE_KEYS)['debt_note'],
                                         'Valuation of debt and equity investments and certain liabilities'))
        self.assertTrue(D._note_matches('revenue_note', dict(D.NOTE_KEYS)['revenue_note'],
                                        'Revenue, Accounts Receivable, Deferred Revenue, and Remaining Performance Obligations'))
        self.assertTrue(D._note_matches('income_tax_note', dict(D.NOTE_KEYS)['income_tax_note'], 'Income and Other Taxes'))

    def test_note_pointing_to_disaggregated_revenue(self):
        body = ('Note 2. Summary of Accounting Policies\nSee Note 18 for disaggregated revenue disclosures. ' + PROSE +
                '\nNote 18. Segment Reporting\n' + PROSE)
        notes = [{'number': 2, 'title': 'Summary of Accounting Policies', 'start_char': 0, 'end_char': body.index('Note 18.')},
                 {'number': 18, 'title': 'Segment Reporting', 'start_char': body.index('Note 18.'), 'end_char': len(body)}]
        self.assertEqual(D.classify_note_topics(notes, body)['revenue_note'][0]['number'], 18)

    def test_pointer_wordings(self):
        progressive = D.pointer_reference('The quantitative and qualitative disclosures about market risk are incorporated by '
                                          'reference from section “IV. Results of Operations – Investments” in our '
                                          'Management’s Discussion and Analysis of Financial Condition and Results of '
                                          'Operations and the Quantitative Market Risk Disclosures section in our Annual Report.')
        self.assertEqual(progressive['titles'][0], ['IV. Results of Operations – Investments'])
        self.assertIn(['Quantitative Market Risk Disclosures'], progressive['titles'])
        self.assertTrue(progressive['external'])
        schwab = D.pointer_reference('For a discussion of the quantitative and qualitative disclosures about market risk, '
                                     'see Risk Management in Part II – Item 7.')
        self.assertIn(['Risk Management'], schwab['titles'])
        deere = D.pointer_reference('We are exposed to a variety of market risks. See the information under “Management’s '
                                    'Discussion and Analysis,” under “Financial Instrument Market Risk Information” and in Note 26.')
        self.assertIn(['Financial Instrument Market Risk Information'], deere['titles'])
        exxon = D.pointer_reference('Reference is made to the section entitled “Management’s\nDiscussion and Analysis of '
                                    'Financial Condition and Results of Operations” in the Financial Section of this report.')
        self.assertTrue(exxon['titles'])

    def test_item_reference_running_into_prose_is_no_heading(self):
        self.assertIsNone(D._item_heading('Item 1A. Risk Factors for a more complete discussion of these and other factors',
                                          '10-K'))
        self.assertIsNone(D._item_heading('Part I, Item 1, Business of this Form 10-K and Note 2 provide more detail.', '10-K'))
        self.assertIsNotNone(D._item_heading('Items 1 and 2. Business and Properties', '10-K'))

    def test_first_qualifying_title_not_the_longest(self):
        title = 'Management’s Discussion and Analysis'
        body = '\n'.join([title, prose(300), 'Item 7A. Quantitative and Qualitative Disclosures About Market Risk', prose(60),
                          title, prose(900), 'Report of Independent Registered Public Accounting Firm', prose(40)])
        self.assertEqual(D.locate_titled_section(body, [title], mdna=True)[0], 0)

    def test_item_heading_needs_its_title(self):
        self.assertIsNone(D._item_heading('Item 7 describes the results for each segment.', '10-K'))
        self.assertIsNotNone(D._item_heading('Item 7. Management’s Discussion and Analysis', '10-K'))

    def test_wrapped_title(self):
        body = '\n'.join(['MANAGEMENT’S DISCUSSION AND ANALYSIS OF', 'FINANCIAL CONDITION AND RESULTS OF OPERATIONS',
                          'OVERVIEW', prose(300), 'Report of Independent Registered Public Accounting Firm', prose(40)])
        found = D.locate_titled_section(body, ['Management’s Discussion and Analysis'], mdna=True)
        self.assertEqual(found[0], 0)


class TopicalLayoutTests(unittest.TestCase):
    """M5: Intel's 10-K is split by its own contents list; its cross-reference index rows are never item headings."""

    def test_annual_sections_use_the_topics(self):
        found = D._Collector(None, (), {}, 0, 0)
        doc = {'doc_id': 'D1', 'role': 'annual_report', 'ticker': 'INTC', 'form': '10-K', 'sections': []}
        found.texts['D1'] = text('intc_layout')
        found.documents.append(doc)
        company = {'ticker': 'INTC', 'cik': 50863}
        row = {'accessionNumber': '0000050863-26-000011'}
        found.annual_sections(doc, found.texts['D1'], 'annual_report', company, row, ('business', 'risk_factors'))
        located = {section['key']: section['located_by'] for section in doc['sections']}
        self.assertEqual(set(located), {'business', 'risk_factors'})
        self.assertTrue(all(value.startswith('topic heading') for value in located.values()))

    def test_topics(self):
        body = text('intc_layout')
        self.assertFalse([candidate for candidate in D.item_heading_candidates(body, '10-K')
                          if candidate['item'] in ('1', '1A', '7', '7A')])
        found = D.topical_sections(body, ['business', 'risk_factors', 'mdna', 'market_risk'])
        heads = {key: body[value[0]:].split('\n')[0] for key, value in found.items()}
        self.assertEqual(heads, {'business': 'Overview', 'risk_factors': 'Risk Factors',
                                 'mdna': "Management's Discussion and Analysis",
                                 'market_risk': 'Quantitative and Qualitative Disclosures About Market Risk'})
        nxt = {key: body[value[1]:].strip().split('\n') for key, value in found.items()}
        self.assertEqual(nxt['mdna'][0], 'Properties')
        self.assertEqual(nxt['market_risk'][0], 'Critical Accounting Estimates')
        self.assertIn('Other Key Information', nxt['risk_factors'][:3])


class PartThreeTests(unittest.TestCase):
    """M6: Part III in a 10-K/A stands in for the proxy; an earlier year on Form 40-F says so."""

    def test_ten_k_amendment_and_forty_f_history(self):
        cik = 1594805
        annual = filing('10-K', '2026-02-11', '2025-12-31', '0001594805-26-000010', 'shop10k.htm')
        amendment = filing('10-K/A', '2026-04-29', '2025-12-31', '0001594805-26-000020', 'shop10ka.htm')
        old = filing('40-F', '2021-02-17', '2020-12-31', '0001594805-21-000010', 'shop40f.htm')
        part_three = as_html(['FORM 10-K/A', 'PART III', 'Item 11. Executive Compensation',
                              'Compensation Discussion and Analysis', 'This discussion describes our compensation program '
                              'and the compensation of our named executive officers.', prose(800),
                              'Compensation Committee Report', prose(40), '2025 Summary Compensation Table',
                              'Name and Principal Position Year Salary ($) Stock Awards ($) Total ($)',
                              'Tobi Lutke 2025 1,000,000 18,500,000 19,500,000', 'Jeff Hoffmeister 2025 650,000 9,250,000 9,900,000',
                              'Grants of Plan-Based Awards', prose(40)])
        folder = lambda row: f"{cik}/{row['accessionNumber'].replace('-', '')}/"  # noqa: E731
        fetch = world({cik: ('SHOPIFY INC.', [amendment, annual, old])}, {'SHOP': cik},
                      {folder(annual) + 'shop10k.htm': ten_k('SHOPIFY'), folder(amendment) + 'shop10ka.htm': part_three})
        with tempfile.TemporaryDirectory() as directory:
            dossier = D.collect_dossier('SHOP', directory, fetch=fetch, earlier_years=(5,))
        proxy = [doc for doc in dossier['documents'] if doc['role'] == 'proxy']
        self.assertEqual(proxy[0]['form'], '10-K/A')
        # The table runs on into the grants table's title in this excerpt: given whole, or a stated gap that says so.
        given = 'summary_compensation_table' in {section['key'] for section in proxy[0]['sections']}
        stated = any(gap.get('section') == 'summary_compensation_table' and 'runs on' in gap['reason'] for gap in dossier['gaps'])
        self.assertTrue(given or stated)
        reasons = {(gap['role'], gap['section']): gap['reason'] for gap in dossier['gaps']}
        self.assertIn('filed on Form 40-F', reasons[('earlier_annual_report', '5y')])


class OwnershipTests(unittest.TestCase):
    """M7 and the six-company check: holders above 5% are part of beneficial ownership."""

    def test_footer_is_no_heading_and_the_principal_holders_join(self):
        pages = []
        for number in range(30, 46):
            pages += [prose(120), f'2026 Proxy Statement {number}', 'Table of Contents', 'Proposal 1: Election of Directors']
        body = '\n'.join(pages[:24] + ['Directors and Executive Officers', 'As of March 16, 2026, the directors beneficially '
                                       'owned the indicated shares.', 'Name Shares Percent',
                                       'All directors and executive officers as a group 1,000 1.0%',
                                       '1. Includes shares held in trust.', '2026 Proxy Statement 46', 'Table of Contents',
                                       'Proposal 1: Election of Directors', '4. As of March 16, 2026, there were three classes of '
                                       'common stock and units outstanding in the operating partnership.',
                                       'Principal Shareholders', 'The following persons beneficially own more than 5% of '
                                       'the common stock.', 'The Vanguard Group 9,000 9.1%',
                                       'Proposal 2: Advisory Vote to Approve Compensation', prose(60)])
        lines = list(_heading_lines(body))
        found = D._ownership_span(body, lines, frozenset())
        self.assertIn('Principal Shareholders', body[found[0]:found[3]])
        self.assertTrue(body[found[3]:].strip().startswith('Proposal 2'))

    def test_a_subheading_about_ownership_does_not_end_it(self):
        body = '\n'.join(['SECURITY OWNERSHIP OF CERTAIN BENEFICIAL OWNERS AND MANAGEMENT', 'The following table indicates '
                          'the shares beneficially owned by the directors and officers.', 'All directors and executive officers '
                          'as a group 59,525', 'Supplemental Table — Including Ownership of Units Representing Common Stock',
                          'The following table shows ownership of both common stock and units by each director in the plan.',
                          'Derrick Burks 7,621', 'The following persons own more than 5% of the common stock of the company.',
                          'BlackRock 41,695,621 8.1%', 'Insider Trading Policy and Prohibition on Hedging and Pledging',
                          'We have adopted an insider trading policy that governs the purchase and sale of our securities.'])
        found = D._ownership_span(body, list(_heading_lines(body)), frozenset())
        self.assertNotIsInstance(found, list)
        self.assertIn('BlackRock', body[found[0]:found[3]])
        self.assertTrue(body[found[3]:].strip().startswith('Insider Trading Policy'))

    def test_holders_above_five_percent_past_another_section(self):
        body = '\n'.join(['Stock Ownership of Directors and Officers', 'The table below reflects the shares beneficially '
                          'owned by our directors and officers.', 'All directors and executive officers as a group 2,000 *',
                          'Insider Trading Policy', 'The Company has adopted an insider trading policy for all employees.',
                          'Hedging and Pledging', 'Our policy prohibits hedging and pledging of our shares by insiders.',
                          'Stock Ownership of Certain Beneficial Owners', 'The table below reflects shares owned by persons '
                          'known to us to own more than 5% of the outstanding shares.', 'BlackRock 200,000,000 8.1%',
                          'Proposal 1 – Election of Directors', prose(60)])
        found = D._ownership_span(body, list(_heading_lines(body)), frozenset())
        self.assertIsInstance(found, list)
        self.assertEqual([body[part[0]:].split('\n')[0] for part in found],
                         ['Stock Ownership of Directors and Officers', 'Stock Ownership of Certain Beneficial Owners'])


class ReadingCopyAndLayoutTests(unittest.TestCase):
    """MINOR 4, MINOR 5, MINOR 6."""

    def test_omitted_gaps_are_counted(self):
        dossier = {'issuer': 'X', 'ticker': 'X', 'documents': [],
                   'gaps': [{'ticker': 'X', 'role': 'proxy', 'section': f's{n}', 'reason': 'no such heading was found in '
                             'the filing at all, so the section is a gap'} for n in range(30)], 'warnings': []}
        copy = D.reading_copy(dossier, 400)
        self.assertGreater(copy['gaps_omitted'], 0)
        self.assertIn(f"{copy['gaps_omitted']} more gaps and warnings are not shown here", copy['text'])
        self.assertLessEqual(copy['words'], 400)

    def test_subheading_beside_a_few_page_breaks_is_not_furniture(self):
        rows = []
        for page in range(1, 41):
            rows += [PROSE] * 8 + [str(page), 'ACME CORP 2025 FORM 10-K'] + \
                (['Commodity Price Risk', prose(30)] if page in (5, 18, 31, 39) else [])
        body = '\n'.join(rows)
        furniture = D.page_layout(body)[1]
        self.assertIn('ACME CORP 2025 FORM 10-K', furniture)
        self.assertNotIn('Commodity Price Risk', furniture)

    def test_tenure_needs_years_in_its_sentence_and_ends_at_a_sentence(self):
        body = '\n'.join(['Dear Shareholders,', 'We maintain the right mix of experience, skills, tenure and fresh perspectives '
                          'on the Board. We added 4 new independent directors in the last 5 years.', prose(40),
                          'NOTICE OF ANNUAL MEETING', 'DATE AND TIME:', 'Tuesday, September 8, 2026,'])
        self.assertIsNone(D._tenure_window(body, list(_heading_lines(body)), frozenset()))
        body = '\n'.join(['Board Composition', 'Our independent directors have an average tenure of 7.5 years.', prose(20),
                          'NOTICE OF ANNUAL MEETING', 'DATE AND TIME:', 'Tuesday, September 8, 2026,'])
        found = D._tenure_window(body, list(_heading_lines(body)), frozenset())
        self.assertNotIn('NOTICE OF ANNUAL MEETING', body[found[0]:found[3]])


class GuardTests(unittest.TestCase):
    """The boundary guard: each section starts at a heading that names it and ends at the next structural heading."""

    ITEM = {'family': 'item', 'items': ['7']}
    MDNA = 'Item 7. Management’s Discussion and Analysis of Financial Condition and Results of Operations'

    def guard(self, body, key, start, end, context):
        return D.boundary_guard(body, key, start, end, end, dict(context))

    def test_correct_item(self):
        body = '\n'.join([self.MDNA, prose(300), 'Item 7A. Quantitative and Qualitative Disclosures About Market Risk',
                          'We have market risk.'])
        failures, evidence = self.guard(body, 'mdna', 0, body.index('Item 7A.') - 1, self.ITEM)
        self.assertFalse(failures)
        self.assertIn('Item 7A.', evidence['end'])

    def test_start_must_name_the_section_and_not_be_contents(self):
        body = '\n'.join(['Contents', self.MDNA, '30', 'Item 7A. Market Risk', '33', 'Item 8. Financial Statements', '34',
                          prose(200), 'Item 9. Changes in Accountants', 'None.'])
        failures, _ = self.guard(body, 'mdna', body.index(self.MDNA), body.index('Item 9.') - 1, self.ITEM)
        self.assertTrue(any('contents entry' in failure for failure in failures), failures)
        body = '\n'.join(['Overview', prose(200), 'Item 7A. Quantitative and Qualitative Disclosures About Market Risk'])
        failures, _ = self.guard(body, 'mdna', 0, body.index('Item 7A.') - 1, self.ITEM)
        self.assertTrue(any('names it' in failure for failure in failures), failures)

    def test_inside_another_item_a_statement_the_notes_a_report(self):
        cases = {'Item 8. Financial Statements and Supplementary Data': 'another item',
                 'Notes to Consolidated Financial Statements': 'notes heading',
                 'Report of Independent Registered Public Accounting Firm': 'Report of Independent'}
        for inner, said in cases.items():
            body = '\n'.join([self.MDNA, prose(300), inner, prose(100),
                              'Item 9. Changes in and Disagreements with Accountants', 'None.'])
            failures, _ = self.guard(body, 'mdna', 0, body.index('Item 9.') - 1, self.ITEM)
            self.assertTrue(any(said in failure for failure in failures), (inner, failures))
        statement = ['CONSOLIDATED STATEMENTS OF INCOME', '(In millions)', 'Year ended December 31 2025 2024'] + \
            [f'Line item {n} $ 1,{n:03d} $ 2,{n:03d}' for n in range(12)]
        body = '\n'.join([self.MDNA, prose(300)] + statement + ['Item 9. Changes in Accountants', 'None.'])
        failures, _ = self.guard(body, 'mdna', 0, body.index('Item 9.') - 1, self.ITEM)
        self.assertTrue(any('financial statement' in failure for failure in failures), failures)

    def test_note_holding_a_later_note_and_one_ending_mid_note(self):
        body = '\n'.join(['Note 4. Debt', prose(100), 'Note 5. Leases', prose(100), 'Note 6. Income Taxes', prose(100)])
        failures, _ = self.guard(body, 'debt_note', 0, body.index('Note 6.') - 1, {'family': 'note', 'notes': ['4']})
        self.assertTrue(any('later note' in failure for failure in failures), failures)
        cut = body.index(PROSE, body.index('Note 5.')) + len(PROSE)
        failures, _ = self.guard(body, 'leases_note', body.index('Note 5.'), cut, {'family': 'note', 'notes': ['5']})
        self.assertTrue(any('not the next heading' in failure for failure in failures), failures)

    def test_running_header_of_its_own_part_is_no_end_but_a_part_over_the_next_item_is(self):
        # A bare label is an item heading only over its title (fix 4): the section opens at its titled heading.
        body = '\n'.join(['Item 7. Management’s Discussion and Analysis', 'Overview', prose(300), 'PART II', 'Item 7', prose(300), 'PART II', 'Item 7A',
                          'Market risk is low.'])
        own = body.index('PART II')
        failures, _ = self.guard(body, 'mdna', 0, own - 1, self.ITEM)
        self.assertTrue(failures)
        nxt = body.rindex('PART II')
        failures, evidence = self.guard(body, 'mdna', 0, nxt - 1, self.ITEM)
        self.assertFalse(failures, failures)

    def test_whole_exhibit_and_cdna_own_contents(self):
        body = 'Exhibit 99.1\nACME Reports Third Quarter Results\n' + prose(200)
        failures, evidence = self.guard(body, 'release', 0, len(body), {'family': 'whole'})
        self.assertFalse(failures)
        self.assertEqual(evidence['end'], 'the end of the exhibit')
        body = '\n'.join(['Compensation Discussion and Analysis', 'Executive Summary 35', 'Pay Elements 39', 'Peer Group 44',
                          'Executive Summary', prose(400), 'Compensation Committee Report', prose(40)])
        failures, _ = self.guard(body, 'compensation_discussion', 0, body.index('Compensation Committee Report') - 1,
                                 {'family': 'proxy'})
        self.assertFalse(failures, failures)

    def test_title_echo_before_the_next_heading(self):
        body = text('duk_echo')
        stop = D._drop_title_echo(body, 0, body.index('ITEM 1B.') - 1, 'ITEM 1B. UNRESOLVED STAFF COMMENTS')
        self.assertTrue(body[:stop].rstrip().endswith('could be negatively affected.'))
        start = body.index('19. REVENUE')
        stop = D._drop_title_echo(body, start, body.index("20. STOCKHOLDERS' EQUITY") - 1, "20. STOCKHOLDERS' EQUITY")
        self.assertTrue(body[:stop].rstrip().endswith('for trade and other receivables.'))
        failures, _ = D.boundary_guard(body, 'revenue_note', start, stop, stop, {'family': 'note', 'notes': ['19']})
        self.assertFalse(failures, failures)

    def test_page_numbers_and_icons(self):
        self.assertTrue(D._PAGE_ONLY.match('App.-A-77'))
        self.assertTrue(D._ICON_LINE.match('÷') and D._ICON_LINE.match('ç'))
        self.assertFalse(D._ICON_LINE.match('%') or D._ICON_LINE.match('7'))
        self.assertEqual(D._edge_strip('• 72 2026 PROXY STATEMENT'), '2026 PROXY STATEMENT')


if __name__ == '__main__':
    unittest.main()
