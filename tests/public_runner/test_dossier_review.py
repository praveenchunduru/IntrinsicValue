"""The dossier collector on the filings of the 2026-11-28 review (no network, no model calls).

Excerpts are verbatim lines of the cleaned filings of J.P. Morgan, Wells Fargo,
U.S. Bancorp, Berkshire Hathaway, Home Depot, Costco, Prologis, Realty
Income, Seaboard, Tootsie Roll, TSMC and North European Oil Royalty Trust
(``fixtures/dossier_review_excerpts.json``, built by selecting whole lines of
each document; the ``raw`` entries are byte-exact slices of two NRT filings).
Each test names the review finding it guards.
"""
import html
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from urllib.error import HTTPError

from investmentideas import dossier as D
from investmentideas.research import html_to_text
from investmentideas.sec_http import sec_contact_scope

FIXTURES = Path(__file__).with_name('fixtures')
EXCERPTS = json.loads((FIXTURES / 'dossier_review_excerpts.json').read_text(encoding='utf-8'))


def lines(name):
    return list(EXCERPTS[name]['lines'])


def text(name):
    return '\n'.join(lines(name))


def as_html(rows):
    return '<html><body>' + ''.join(f'<div>{html.escape(row, quote=False)}</div>' for row in rows) + '</body></html>'


def columns(rows):
    keys = ('accessionNumber', 'filingDate', 'reportDate', 'form', 'items', 'primaryDocument', 'primaryDocDescription')
    return {key: [row.get(key, '') for row in rows] for key in keys}


def filing(form, filed, period, accession, document, items=''):
    return {'form': form, 'filingDate': filed, 'reportDate': period, 'accessionNumber': accession,
            'primaryDocument': document, 'items': items}


def make_world(cik, ticker, issuer, rows, pages, sic='', files=()):
    """fetch(url) -> bytes over a small sec.gov: the ticker directory, one submission history and ``pages``."""
    archive = f'https://www.sec.gov/Archives/edgar/data/{cik}/'
    site = {'https://www.sec.gov/files/company_tickers.json': {'0': {'cik_str': cik, 'ticker': ticker, 'title': issuer}},
            f'https://data.sec.gov/submissions/CIK{cik:010d}.json': {
                'cik': f'{cik:010d}', 'name': issuer, 'sic': sic,
                'filings': {'recent': columns(rows), 'files': list(files)}}}
    for (accession, name), value in pages.items():
        site[f"{archive}{accession.replace('-', '')}/{name}"] = value
    calls = []

    def fetch(address):
        calls.append(address)
        if address not in site:
            raise D.DocumentNotFound('HTTP 404 from www.sec.gov')
        value = site[address]
        return (json.dumps(value) if isinstance(value, dict) else value).encode('utf-8')
    return fetch, calls, site


def index_page(cik, row, documents):
    folder = f"/Archives/edgar/data/{cik}/{row['accessionNumber'].replace('-', '')}/"
    cells = ''.join(f'<tr><td>{n}</td><td>{description}</td><td><a href="{folder}{name}">{name}</a></td><td>{kind}</td>'
                    f'<td>1000</td></tr>' for n, (kind, name, description) in enumerate(documents, 1))
    return ('<html><body><table class="tableFile" summary="Document Format Files"><tr><th>Seq</th><th>Description</th>'
            f'<th>Document</th><th>Type</th><th>Size</th></tr>{cells}</table></body></html>')


def sections(dossier, role):
    return {section['key']: (doc, section) for doc in dossier['documents'] if doc['role'] == role
            for section in doc['sections']}


def gaps(dossier):
    return {(gap['role'], gap['section']): gap['reason'] for gap in dossier['gaps']}


def collector(doc_text, role='annual_report', form='10-K', doc_id='D1'):
    """A bare collector holding one cleaned document, for one splitting step."""
    found = D._Collector(None, (), {}, 0, 0)
    doc = {'doc_id': doc_id, 'role': role, 'ticker': 'T', 'form': form, 'sections': []}
    found.texts[doc_id] = doc_text
    found.documents.append(doc)
    return found, doc


# J.P. Morgan's fiscal 2025 10-K, cut to its items, the contents of its annual-report part, the body
# headings that contents names, and the note headings.
JPM_CIK = 19617
JPM_10K = filing('10-K', '2026-02-13', '2025-12-31', '0001628280-26-008131', 'jpm-20251231.htm')
WFC_CIK = 72971
WFC_10K = filing('10-K', '2026-02-24', '2025-12-31', '0000072971-26-000133', 'wfc-20251231_d2.htm')


class PointerTests(unittest.TestCase):
    """B1: an item that only points elsewhere is followed, or is a gap; never passed on as the section."""

    def test_pointer_wordings(self):
        wfc = lines('wfc_10k')
        risk = D.pointer_reference(wfc[wfc.index('ITEM 1A. RISK FACTORS') + 1])
        # The whole quoted title is tried as one heading first, then its nested reading.
        self.assertEqual((risk['titles'][:2], risk['external']),
                         ([['Financial Review – Risk Factors'], ['Financial Review', 'Risk Factors']], True))
        mdna = D.pointer_reference(wfc[wfc.index('ITEM 7. MANAGEMENT’S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION AND '
                                                  'RESULTS OF OPERATIONS') + 1])
        self.assertEqual(mdna['titles'], [['Financial Review']])
        usb = D.pointer_reference('Information in response to this Item 7A can be found in the 2025 Annual Report on pages '
                                  '31 to 52 under the heading “Corporate Risk Profile.” That information is incorporated '
                                  'into this report by reference.')
        self.assertEqual((usb['titles'], usb['external'], usb['pages']), ([['Corporate Risk Profile']], True, ('31', '52')))
        jpm = lines('jpm_10k')
        seven = D.pointer_reference(jpm[jpm.index('Item 7. Management’s Discussion and Analysis of Financial Condition '
                                                  'and Results of Operations.') + 1])
        self.assertEqual((seven['external'], seven['mdna'], seven['pages']), (False, True, ('46', '160')))
        seven_a = D.pointer_reference(jpm[jpm.index('Item 7A. Quantitative and Qualitative Disclosures About Market Risk.') + 1])
        self.assertEqual(seven_a['titles'], [['Market Risk Management']])
        berkshire = D.pointer_reference('See “Market Risk Disclosures” contained in Item 7 “Management’s Discussion and '
                                        'Analysis of Financial Condition and Results of Operations.”')
        self.assertEqual((berkshire['titles'][0], berkshire['item']), (['Market Risk Disclosures'], '7'))
        tootsie = D.pointer_reference('The information required by this item is included under the caption “Market Risk” '
                                      'in Item 7 above.\nSee also Note 1 of the Notes to Consolidated Financial Statements.')
        self.assertEqual((tootsie['titles'], tootsie['item']), ([['Market Risk']], '7'))
        # A short item with its own content is not a pointer (North European Oil Royalty Trust's Item 7A).
        self.assertIsNone(D.pointer_reference('The Trust does not engage in any trading activities with respect to possible '
                                              'foreign exchange fluctuations. The Trust does not use any financial '
                                              'instruments to hedge against possible risks related to foreign exchange '
                                              'fluctuations.'))
        self.assertTrue(D.incorporates_by_reference(wfc[wfc.index('ITEM 1A. RISK FACTORS') + 1]))

    def jpm_world(self, rows):
        return make_world(JPM_CIK, 'JPM', 'JPMorgan Chase & Co', [JPM_10K], {(JPM_10K['accessionNumber'], JPM_10K['primaryDocument']): as_html(rows)},
                          sic='6021')

    def test_same_document_page_pointer_is_followed(self):
        fetch, _, _ = self.jpm_world(lines('jpm_10k'))
        with tempfile.TemporaryDirectory() as folder:
            dossier = D.collect_dossier('JPM', folder, fetch=fetch, earlier_years=())
        annual = sections(dossier, 'annual_report')
        mdna = annual['mdna'][1]
        self.assertTrue(mdna['text'].startswith('Management’s discussion and analysis\nThe following is'))
        self.assertIn('appears on pages 46–160', mdna['cross_reference'])
        self.assertIn('followed to', mdna['located_by'])
        self.assertNotIn('Management’s report on internal control', mdna['text'])
        self.assertNotIn('Introduction\n46', mdna['text'])  # the contents page is not the MD&A
        risk = annual['market_risk'][1]
        self.assertTrue(risk['text'].startswith('MARKET RISK MANAGEMENT'))
        self.assertNotIn('COUNTRY RISK MANAGEMENT', risk['text'])
        self.assertEqual(annual['revenue_note'][1]['title'], 'Note 6. Noninterest revenue and noninterest expense')  # B4
        self.assertTrue(annual['income_tax_note'][1]['title'].startswith('Note 25.'))
        self.assertIn('guarantees, and other commitments', annual['commitments_note'][1]['title'])  # minor 7
        self.assertEqual(dossier['filer']['kind'], 'bank')

    def test_unresolvable_pointer_is_a_gap(self):
        rows = lines('jpm_10k')
        body = rows.index('Management’s discussion and analysis')
        rows = rows[:body] + rows[body + 4:]  # the MD&A heading is gone from the body
        fetch, _, _ = self.jpm_world(rows)
        with tempfile.TemporaryDirectory() as folder:
            dossier = D.collect_dossier('JPM', folder, fetch=fetch, earlier_years=())
        self.assertNotIn('mdna', sections(dossier, 'annual_report'))
        self.assertRegex(gaps(dossier)[('annual_report', 'mdna')], r'^item 7 only points elsewhere \(".*appears on pages 46–160')

    def test_exhibit_13_pointer_is_followed(self):
        index = index_page(WFC_CIK, WFC_10K, [('10-K', 'wfc-20251231_d2.htm', '10-K'),
                                              ('EX-13', 'wfc-20251231.htm', 'Annual Report to Shareholders')])
        accession = WFC_10K['accessionNumber']
        pages = {(accession, WFC_10K['primaryDocument']): as_html(lines('wfc_10k')),
                 (accession, '0000072971-26-000133-index.htm'): index,
                 (accession, 'wfc-20251231.htm'): as_html(lines('wfc_ex13'))}
        fetch, _, _ = make_world(WFC_CIK, 'WFC', 'WELLS FARGO & COMPANY/MN', [WFC_10K], pages, sic='6021')
        with tempfile.TemporaryDirectory() as folder:
            dossier = D.collect_dossier('WFC', folder, fetch=fetch, earlier_years=())
        annual = sections(dossier, 'annual_report')
        self.assertEqual(annual['mdna'][0]['exhibit'], 'EX-13')
        self.assertTrue(annual['mdna'][1]['text'].startswith('Financial Review\nOverview'))
        self.assertNotIn('Report of Independent Registered', annual['mdna'][1]['text'])
        self.assertTrue(annual['risk_factors'][1]['text'].startswith('Risk Factors\nAn investment in the Company'))
        self.assertNotIn('Controls and Procedures', annual['risk_factors'][1]['text'])
        market = annual['market_risk'][1]['text']
        self.assertTrue(market.startswith('Asset/Liability Management'))
        self.assertNotIn('Capital Management', market)
        self.assertTrue(annual['debt_note'][1]['title'].startswith('Note 9. Long-Term Debt'))  # not the debt securities note
        self.assertTrue(annual['revenue_note'][1]['title'].startswith('Note 20. Revenue and Expenses'))
        self.assertTrue(annual['business'][1]['text'].startswith('ITEM 1. BUSINESS'))


class TenQTests(unittest.TestCase):
    """B2: a 10-Q's contents page is never its MD&A."""

    def test_contents_only_ten_q_reads_its_contents(self):
        found, doc = collector(text('jpm_10q'), 'quarterly_report', '10-Q')
        self.assertFalse([heading for heading in D.item_headings(found.texts['D1'], '10-Q') if heading['item'] == '2'])
        found.quarterly_mdna(doc, found.texts['D1'])
        mdna = doc['sections'][0]
        self.assertTrue(mdna['text'].startswith('Consolidated financial highlights (unaudited)'))
        self.assertIn('FORWARD-LOOKING STATEMENTS', mdna['text'])
        self.assertNotIn('Consolidated statements of income', mdna['text'])
        self.assertNotIn('Introduction\n4', mdna['text'])

    def test_ten_q_titled_mdna(self):
        found, doc = collector(text('wfc_10q'), 'quarterly_report', '10-Q')
        found.quarterly_mdna(doc, found.texts['D1'])
        mdna = doc['sections'][0]
        self.assertTrue(mdna['text'].startswith('FINANCIAL REVIEW\nSummary Financial Data'))
        self.assertNotIn('Controls and Procedures', mdna['text'])

    def test_contents_entry_is_rejected_by_the_check(self):
        rows = lines('jpm_10q')
        contents = '\n'.join(rows[:42])
        self.assertTrue(D.toc_like(contents))
        verdict, reasons = D.check_section('mdna', contents)
        self.assertEqual(verdict, 'reject')
        self.assertIn('it reads as a table of contents (titles paired with page numbers)', reasons)
        # A table of ages is not a contents page (J.P. Morgan's board matrix).
        self.assertFalse(D.toc_like('Age/Tenure\nAge 67 70 64 57 70 65\n52\n12\nYears on the Board 22 13 2 4\n3\n9\n1'))


class NotesTests(unittest.TestCase):
    """B3, B4, M6, M7: note boundaries and classification across numbering styles."""

    def notes(self, name):
        body = text(name)
        return body, D.find_notes(body, 0, len(body))

    def topics(self, name):
        body, notes = self.notes(name)
        return {key: [note['number'] for note in found] for key, found in D.classify_note_topics(notes, body).items()}

    def test_notes_index_then_bare_bodies(self):
        body, notes = self.notes('hd_notes')  # Home Depot: "Note 2. ..." / "51" index, then "2.SEGMENT REPORTING ..."
        self.assertEqual([note['number'] for note in notes], [1, 2, 3, 4, 5, 6, 12, 13])
        self.assertTrue(all(body[note['start_char']:].startswith(f"{note['number']}.") for note in notes))
        self.assertNotIn('Item 9.', body[notes[-1]['start_char']:notes[-1]['end_char']])
        self.assertEqual(self.topics('hd_notes'), {'segment_note': [2], 'revenue_note': [2], 'leases_note': [3],
                                                   'debt_note': [5], 'commitments_note': [12], 'income_tax_note': [6]})

    def test_titles_ending_inc_and_lp(self):
        body, notes = self.notes('pld_notes')  # Prologis: "NOTE 8. STOCKHOLDERS’ EQUITY OF PROLOGIS, INC."
        self.assertEqual([note['number'] for note in notes], [6, 7, 8, 9, 10])
        debt = notes[1]
        self.assertNotIn('STOCKHOLDERS’ EQUITY', body[debt['start_char']:debt['end_char']])

    def test_minus_sign_separators(self):
        self.assertEqual([note['number'] for note in self.notes('seb_notes')[1]], [1, 5, 6, 7, 8, 10, 11, 12, 13])
        topics = self.topics('seb_notes')
        self.assertNotIn('revenue_note', topics)  # Seaboard's derivatives note is not its revenue note
        self.assertEqual(topics['debt_note'], [7])

    def test_parenthesized_notes_and_running_headers(self):
        body, notes = self.notes('brk_notes')  # Berkshire: "(1)" / "Significant accounting policies ..."
        self.assertEqual([note['number'] for note in notes], [1, 12, 19, 20, 23, 26, 27])
        self.assertTrue(body[notes[0]['start_char']:].startswith('(1)\nSignificant accounting policies'))
        self.assertNotIn('Item 9.', body[notes[-1]['start_char']:notes[-1]['end_char']])
        self.assertEqual(self.topics('brk_notes'), {'segment_note': [26], 'revenue_note': [23], 'leases_note': [12],
                                                    'debt_note': [19], 'commitments_note': [27], 'income_tax_note': [20]})

    def test_sub_lists_and_auditor_procedures_are_not_notes(self):
        body, notes = self.notes('tsm_notes')  # TSMC: "1)Financial asset at FVTPL" inside Note 5
        self.assertEqual([note['number'] for note in notes], [1, 2, 3, 4, 5, 6, 16, 18, 19, 22, 26, 38])
        self.assertTrue(body[notes[0]['start_char']:].startswith('1. GENERAL'))
        topics = self.topics('tsm_notes')
        self.assertEqual((topics['debt_note'], topics['revenue_note']), ([18, 19], [22]))
        runs = D.note_runs(notes, D.classify_note_topics(notes, body)['debt_note'])
        self.assertEqual([[note['number'] for note in run] for run in runs], [[18, 19]])

    def test_a_topic_over_several_notes(self):
        self.assertEqual(self.topics('o_debt_notes')['debt_note'], [8, 9, 10, 11])  # Realty Income's debt

    def test_bank_titles(self):
        self.assertEqual(self.topics('jpm_10k')['revenue_note'], [6])  # not Note 25 Income taxes ("disaggregation")
        self.assertEqual(self.topics('wfc_ex13')['debt_note'], [9])  # not "Available-for-Sale ... Debt Securities"
        notes = [{'number': 1, 'title': 'Basis of presentation', 'start_char': 0, 'end_char': 100},
                 {'number': 25, 'title': 'Income taxes', 'start_char': 100, 'end_char': 200}]
        body = 'x' * 100 + 'The rate reconciliation is disaggregated by jurisdiction; revenue rose. ' + 'x' * 30
        self.assertNotIn('revenue_note', D.classify_notes(notes, body))

    def test_implausible_notes_are_gaps(self):
        heading = ['Notes to Consolidated Financial Statements']
        filler = 'The Company describes this matter in the paragraphs that follow for the reader. ' * 8
        titles = ['Organization', 'Revenue', 'Inventories', 'Goodwill', 'Debt', 'Equity', 'Leases', 'Income Taxes']
        rows = heading + sum([[f'Note {n}. {title}', filler] for n, title in enumerate(titles, 1)], [])
        rows[rows.index('Note 5. Debt') + 1] = filler * 40  # one note runs over a quarter of all eight
        rows[rows.index('Note 7. Leases') + 1] = 'Leases are described here.'  # under 40 words
        found, doc = collector('\n'.join(rows))
        found.notes(doc, found.texts['D1'], {}, 'annual_report', {'ticker': 'T', 'cik': 1}, {'accessionNumber': 'x'},
                    ['debt_note', 'leases_note'])
        reasons = {gap['section']: gap['reason'] for gap in found.gaps}
        self.assertRegex(reasons['debt_note'], r'over a quarter of all 8 notes')
        self.assertRegex(reasons['leases_note'], r'fewer than the 40 such a section needs')
        self.assertEqual(doc['sections'], [])
        self.assertIn('rejected_span', found.gaps[0])


class ProxyReviewTests(unittest.TestCase):
    """B5, M1-M4: proxy sections end at their true end, survive page headers, and take the right heading."""

    def proxy(self, rows):
        body = '\n'.join(rows)
        found, since, reasons, cdna = D.proxy_sections(body)
        return body, found, reasons, cdna

    def span(self, body, found, key, full=False):
        start, _, end, full_end, _, _ = found[key]
        return body[start:full_end if full else end]

    def test_cdna_survives_running_headers(self):
        body, found, _, cdna = self.proxy(lines('pld_cdna'))
        cdna_text = self.span(body, found, 'compensation_discussion')
        self.assertTrue(cdna_text.startswith('Compensation Discussion and Analysis\n34\nPrologis Business Overview'))
        self.assertIn('Our Peer Group methodology reflects the scale of our enterprise', cdna_text)  # the last page
        self.assertNotIn('We, the members of the Talent and Compensation Committee', cdna_text)

    def test_topic_takes_the_section_not_the_table_row(self):
        body, found, _, _ = self.proxy(lines('o_stip'))  # Realty Income
        self.assertTrue(self.span(body, found, 'annual_incentive').startswith('Short-Term Incentive Program (STIP)\nDuring'))
        self.assertIn('2025 STIP PERFORMANCE GOALS', self.span(body, found, 'annual_incentive'))
        self.assertTrue(self.span(body, found, 'long_term_incentive').startswith('Long-Term Incentive Program (LTIP)\nDuring'))

    def test_topic_cell_and_enumerated_summary_table(self):
        body, found, reasons, _ = self.proxy(lines('jpm_cdna'))  # J.P. Morgan
        self.assertTrue(self.span(body, found, 'long_term_incentive').startswith('Performance Share Unit program'))
        table = self.span(body, found, 'summary_compensation_table', full=True)
        self.assertTrue(table.startswith('I. Summary compensation table (SCT)'))
        self.assertNotIn('II. 2025 Grants', table)
        self.assertIn('table cells', reasons['annual_incentive'])  # its only "Cash Award" is a table cell

    def test_part_naming_the_topic_does_not_end_it(self):
        rows = ['Compensation discussion and analysis'] + lines('usb_annual') + ['Compensation Committee report',
                                                                              'The Committee has reviewed the CD&A.']
        body, found, _, _ = self.proxy(rows)  # U.S. Bancorp: "How we determine our NEOs’ annual cash incentive awards"
        annual = self.span(body, found, 'annual_incentive')
        self.assertTrue(annual.startswith('Annual cash incentive awards\nHow we determine'))
        self.assertIn('Setting the Target Award Amounts', annual)

    def test_ownership_ends_at_the_next_section(self):
        body = text('hd_ownership')  # Home Depot: the table ran on into "ABOUT THE 2026 ANNUAL MEETING"
        start, _, _, stop, title, _ = D._ownership_span(body, list(D._heading_lines(body)), set())
        self.assertEqual(title, 'BENEFICIAL OWNERSHIP OF COMMON STOCK')
        self.assertIn('as a group (23 people)', body[start:stop])
        self.assertNotIn('ABOUT THE 2026 ANNUAL MEETING', body[start:stop])

    def test_summary_compensation_table_heading_variants(self):
        for line in ('I. Summary compensation table (SCT)', 'Summary Compensation Table for Fiscal Years Ended December 31, '
                     '2025, 2024 and 2023', '2025 Summary Compensation Table', 'Summary Compensation Table for Fiscal Year 2025*'):
            self.assertTrue(D._SCT_HEAD.match(line), line)
        body, found, _, _ = self.proxy(lines('tr_sct'))  # Tootsie Roll: no stock-award column
        self.assertTrue(self.span(body, found, 'summary_compensation_table').startswith('Summary Compensation Table for Fiscal'))
        self.assertTrue(D._CDNA_END.match('Report of the Board of Directors on Executive Compensation'))

    def test_board_tenure(self):
        rows = lines('pld_tenure')  # Prologis: the board's mix of tenures, and its executive officers' 19 years
        body = rows[-1]
        self.assertIsNone(D._tenure_window(body, list(D._heading_lines(body)), set()))
        # Review 3: tenure is a stated average or median; Prologis gives only the mix of its directors' tenures.
        body = '\n'.join(rows)
        self.assertIsNone(D._tenure_window(body, list(D._heading_lines(body)), set()))
        body = '\n'.join(['Board composition'] + lines('wfc_tenure'))  # Wells Fargo: the figure sits above its label
        start, _, _, _, line, _ = D._tenure_window(body, list(D._heading_lines(body)), set())
        self.assertTrue(body[start:].startswith('6 Years\naverage tenure of independent director nominees'))


class TwentyFAndFortyFTests(unittest.TestCase):
    """M5: a 20-F's compensation and holders reach the writer; a 40-F is refused without downloading it."""

    def test_twenty_f_end_to_end(self):
        filler = 'We disclose the matters required by this item in the paragraphs of this annual report. ' * 30
        rows = ['ITEM 3. KEY INFORMATION', 'D. Risk Factors', 'Risks related to our business and industry. ' + filler,
                'ITEM 4. INFORMATION ON THE COMPANY', 'Our products and services serve customers. ' + filler,
                'ITEM 5. OPERATING AND FINANCIAL REVIEWS AND PROSPECTS', 'Our results of operations and revenue. ' + filler,
                'ITEM 6. DIRECTORS, SENIOR MANAGEMENT AND EMPLOYEES', 'The compensation of our directors. ' + filler,
                'ITEM 7. MAJOR SHAREHOLDERS AND RELATED PARTY TRANSACTIONS', 'Our major shareholders and holders. ' + filler,
                'ITEM 11. QUANTITATIVE AND QUALITATIVE DISCLOSURES ABOUT MARKET RISKS',
                'We are exposed to foreign currency exchange rate and interest rate risk. ' + filler,
                'ITEM 12. DESCRIPTION OF SECURITIES OTHER THAN EQUITY SECURITIES', 'ITEM 12D. AMERICAN DEPOSITARY SHARES',
                'Fees payable by holders of ADSs. ' + filler, 'ITEM 18. FINANCIAL STATEMENTS'] + lines('tsm_notes') + \
            ['ITEM 19. EXHIBITS', '1.1 Articles of Incorporation.']
        row = filing('20-F', '2026-04-16', '2025-12-31', '0001046179-26-000040', 'tsm-20251231.htm')
        fetch, calls, _ = make_world(1046179, 'TSM', 'TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD', [row],
                                     {(row['accessionNumber'], row['primaryDocument']): as_html(rows)})
        with tempfile.TemporaryDirectory() as folder:
            dossier = D.collect_dossier('TSM', folder, fetch=fetch, earlier_years=())
        annual = sections(dossier, 'annual_report')
        self.assertIn('directors_compensation', annual)
        self.assertIn('major_shareholders', annual)
        self.assertNotIn('ADSs', annual['market_risk'][1]['text'])  # Item 12D ends Item 11
        self.assertEqual(annual['debt_note'][1]['title'][:24], 'Notes 18-19. BONDS PAYAB')
        reasons = gaps(dossier)
        self.assertIn('Form 6-K', reasons[('quarterly_report', None)])
        self.assertIn('Form 6-K', reasons[('earnings_release', None)])
        self.assertIn('20-F (Items 6 and 7', reasons[('proxy', None)])
        copy = D.reading_copy(dossier, 60000)
        given = {entry['section'] for entry in copy['included']}
        self.assertTrue({'directors_compensation', 'major_shareholders'} <= given)

    def test_forty_f_is_not_downloaded(self):
        row = filing('40-F', '2025-12-03', '2025-10-31', '0001193125-25-305927', 'd95203d40f.htm')
        older = filing('40-F', '2020-12-01', '2020-10-31', '0001193125-20-307790', 'd28220d40f.htm')
        fetch, calls, _ = make_world(1000275, 'RY', 'ROYAL BANK OF CANADA', [row, older], {})
        with tempfile.TemporaryDirectory() as folder:
            dossier = D.collect_dossier('RY', folder, fetch=fetch)
        self.assertEqual(dossier['documents'], [])
        self.assertFalse([call for call in calls if '/Archives/' in call])
        reasons = gaps(dossier)
        self.assertIn('was not read', reasons[('annual_report', None)])
        self.assertIn('management information circular', reasons[('proxy', None)])
        self.assertIn('40-F is not split', reasons[('earlier_annual_report', '5y')])


class PlainTextTests(unittest.TestCase):
    """M9: plain-text and hard-wrapped filings are reflowed; a wrapped line is never a heading."""

    def test_plain_text_filing(self):
        raw = EXCERPTS['raw']['nrt_tenk15_txt']['text']
        cleaned, cleaned_by = D.clean_document(raw)
        self.assertEqual(cleaned_by, 'plain_text_reflow')
        paragraph = next(line for line in cleaned.split('\n') if line.startswith('Excluding the effects of differences'))
        self.assertIn('results in an effective royalty rate approximately seven times higher than the royalty rate', paragraph)
        start = cleaned.index('Executive Summary')
        begin, stop, located = D.overview_span(cleaned, cleaned.index('Item 7.'), len(cleaned), 2500)
        self.assertEqual(located, 'MD&A "Executive Summary" heading')
        self.assertGreater(stop, cleaned.index('results in an effective royalty rate'))
        self.assertEqual(begin, start)
        end = D.bounded_end(cleaned, begin, stop, 300)
        self.assertRegex(cleaned[begin:end].rstrip(), r'[.:;)]$')  # a bounded cut ends a sentence

    def test_html_with_hard_wrapped_paragraphs(self):
        raw = EXCERPTS['raw']['nrt_tenk2020_html']['text']
        cleaned, cleaned_by = D.clean_document(raw)
        self.assertEqual(cleaned_by, 'html_to_text+rejoin_wrapped_lines')
        self.assertIn('The Trust is a passive fixed investment trust which holds overriding royalty rights, receives income',
                      cleaned)
        self.assertEqual(D.rejoin_wrapped_lines('16. LEASE ARRANGEMENTS\na.Right-of-use assets'),
                         '16. LEASE ARRANGEMENTS\na.Right-of-use assets')
        self.assertEqual(D.rejoin_wrapped_lines('Results were affected by the rate of\nexchange this year.'),
                         'Results were affected by the rate of exchange this year.')

    def test_wrapped_sentence_is_not_a_results_heading(self):
        body = '\n'.join(["Item 7. Management's Discussion and Analysis", 'Executive Summary'] +
                         ['The Trust receives royalties on gas sold from the concessions and distributes the net funds'] * 30 +
                         ['rates, the combination of royalty rates on gas sold from western Oldenburg',
                          'results in an effective royalty rate approximately seven times higher than',
                          'the royalty rate on gas sold from eastern Oldenburg.'] + ['Results of Operations', 'Sales rose.'])
        _, stop, _ = D.overview_span(body, 0, len(body), 2500)
        self.assertTrue(body[stop:].lstrip('\n').startswith('Results of Operations'))


class ZeroWidthTests(unittest.TestCase):
    """M11: zero-width characters never break a heading or count as words."""

    def test_headings_and_word_counts(self):
        filler = 'The company sells products to customers in many markets and reports its results each year. ' * 40
        for heading in ('<div>Item 7.​</div><div>Management’s Discussion and Analysis</div>',
                        '<div>​Item 7. Management’s Discussion and Analysis</div>',
                        '<div>Item​ 7. Management’s Discussion and Analysis</div>',
                        '<div>﻿Item 7. Management’s Discussion and Analysis</div>',
                        '<div>ffITEM 7. MANAGEMENT’S DISCUSSION AND ANALYSIS</div>'):  # Tootsie Roll 2020's stray "ff"
            document = html_to_text('<html><body><div>Item 1. Business</div><p>' + filler + '</p>' + heading + '<p>' + filler +
                                    '</p><div>Item 8. Financial Statements and Supplementary Data</div><p>' + filler +
                                    '</p></body></html>')
            self.assertIn('7', [found['item'] for found in D.item_headings(document, '10-K')], heading)
        self.assertEqual(html_to_text('<p>Salary​</p><p>​</p><p>Total‍</p>'), 'Salary\nTotal')
        self.assertEqual(D._words(html_to_text('<p>​ ​ Name and​</p>')), 2)


class FetchAndCacheTests(unittest.TestCase):
    """Minor 1, minor 2, M8 and sec_fetch's limits."""

    class Response(io.BytesIO):
        def __init__(self, body, content_type='text/html', url='https://www.sec.gov/x.htm'):
            super().__init__(body)
            self.url = url
            self.headers = mock.Mock()
            self.headers.get_content_type.return_value = content_type

        def geturl(self):
            return self.url

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fetch_with(self, responses, limit=1000):
        replies = iter(responses)

        def opener(request, timeout=90, allowed_hosts=None):
            reply = next(replies)
            if isinstance(reply, Exception):
                raise reply
            return reply
        with sec_contact_scope('dossier-tests@example.com'), mock.patch.object(D, 'open_http', opener), \
                mock.patch.object(D.time, 'sleep'):
            return D.sec_fetch('https://www.sec.gov/x.htm', limit=limit)

    def test_sec_fetch_limits_and_retry(self):
        with self.assertRaisesRegex(D.DocumentUnusable, 'exceeds the 0 MB retrieval limit'):
            self.fetch_with([self.Response(b'x' * 2000)], limit=1000)
        with self.assertRaisesRegex(D.DocumentUnusable, r'not a text document \(image/png\)'):
            self.fetch_with([self.Response(b'png', 'image/png')])
        with self.assertRaisesRegex(D.DossierFetchError, 'redirected outside sec.gov'):
            self.fetch_with([self.Response(b'x', url='https://example.com/x.htm')])
        busy = HTTPError('https://www.sec.gov/x.htm', 503, 'busy', {}, None)
        self.assertEqual(self.fetch_with([busy, self.Response(b'ok')]), b'ok')
        with self.assertRaises(D.DocumentNotFound):
            self.fetch_with([HTTPError('https://www.sec.gov/x.htm', 404, 'gone', {}, None)])

    def test_permanent_refusals_are_cached(self):
        calls = []

        def fetch(address):
            calls.append(address)
            raise D.DocumentUnusable('exceeds the 20 MB retrieval limit')
        with tempfile.TemporaryDirectory() as folder:
            for _ in range(2):
                with self.assertRaises(D.DocumentUnusable):
                    D.DocumentCache(folder, fetch).get('https://www.sec.gov/Archives/edgar/data/1/2/big.htm')
            self.assertEqual(len(calls), 1)

    def test_corrupt_file_is_named(self):
        address = 'https://www.sec.gov/Archives/edgar/data/1/2/a.htm'
        with tempfile.TemporaryDirectory() as folder:
            cache = D.DocumentCache(folder, lambda url: b'good document')
            cache.get(address)
            Path(folder, cache.manifest[address]['file']).write_bytes(b'tampered')
            offline = D.DocumentCache(folder, offline=True)
            with self.assertRaisesRegex(D.DossierFetchError, r'the cached copy \(www.sec.gov/Archives/edgar/data/1/2/a.htm\) '
                                                             r'failed its SHA-256 check and network access is off'):
                offline.get(address)
            online = D.DocumentCache(folder, lambda url: b'good document')
            self.assertEqual(online.get(address)[0], b'good document')
            self.assertEqual(online.problems[0]['problem'], 'failed its SHA-256 check')

    def test_damaged_manifest(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, 'manifest.json').write_text('{not json', encoding='utf-8')
            cache = D.DocumentCache(folder, offline=True)
            self.assertIn('manifest was damaged', cache.warnings[0])
            self.assertTrue(Path(folder, 'manifest.damaged.json').exists())
            with self.assertRaisesRegex(D.DossierFetchError, 'manifest is damaged'):
                cache.get('https://www.sec.gov/files/company_tickers.json')
            Path(folder, 'manifest.json').write_text('{not json', encoding='utf-8')
            dossier = D.collect_dossier('WFC', folder, offline=True)  # reported, not raised
            self.assertEqual(dossier['documents'], [])
            self.assertTrue(any('manifest' in warning for warning in dossier['warnings']))

    def test_filing_list_freshness(self):
        address = 'https://data.sec.gov/submissions/CIK0000000001.json'
        fetched = []
        now = [D._utcnow()]
        with tempfile.TemporaryDirectory() as folder:
            def fetch(url):
                fetched.append(url)
                return b'{"cik": "1"}'
            D.DocumentCache(folder, fetch, clock=lambda: now[0]).get(address)
            later = D._utcnow() + D.timedelta(hours=30) if hasattr(D, 'timedelta') else None
            from datetime import timedelta
            now[0] = now[0] + timedelta(hours=30)
            cache = D.DocumentCache(folder, fetch, clock=lambda: now[0])
            cache.get(address)
            self.assertEqual((len(fetched), cache.refreshed), (2, [address]))
            cache.get('https://data.sec.gov/submissions/CIK0000000001.json')
            self.assertEqual(len(fetched), 2)  # fresh again
            now[0] = now[0] + timedelta(hours=30)
            stale = D.DocumentCache(folder, offline=True, clock=lambda: now[0])
            self.assertEqual(stale.get(address)[0], b'{"cik": "1"}')  # offline uses the cached list
            self.assertGreater(stale.age_hours(address), 24)
            del later


class ReleaseAndHistoryTests(unittest.TestCase):
    """M10, minor 3 and minor 6."""

    def test_press_release_chosen_over_supplement(self):
        cik = 1045609
        eight_k = filing('8-K', '2026-10-15', '2026-10-15', '0001193125-26-422375', 'pld-20261015.htm', '2.02,9.01')
        index = index_page(cik, eight_k, [('8-K', 'pld-20261015.htm', '8-K'), ('EX-99.1', 'pld-ex99_1.htm', 'EX-99.1'),
                                          ('EX-99.2', 'pld-ex99_2.htm', 'EX-99.2')])
        accession = eight_k['accessionNumber']
        pages = {(accession, '0001193125-26-422375-index.htm'): index,
                 (accession, 'pld-ex99_1.htm'): as_html(lines('pld_ex991')),
                 (accession, 'pld-ex99_2.htm'): as_html(lines('pld_ex992'))}
        fetch, _, _ = make_world(cik, 'PLD', 'Prologis, Inc.', [eight_k], pages, sic='6798')
        with tempfile.TemporaryDirectory() as folder:
            dossier = D.collect_dossier('PLD', folder, fetch=fetch, earlier_years=())
        release = sections(dossier, 'earnings_release')['release']
        self.assertEqual(release[0]['exhibit'], 'EX-99.2')
        self.assertTrue(release[1]['text'].startswith('FOR IMMEDIATE RELEASE\nPrologis Reports Third Quarter 2026 Results'))
        self.assertEqual(sections(dossier, 'earnings_exhibit')['full_text'][0]['exhibit'], 'EX-99.1')

    def test_release_edgar_header_is_trimmed(self):
        body = 'EX-99.1\n2\na3q26erfexhibit991narrative.htm\nJPMORGAN CHASE & CO. EARNINGS RELEASE\nExhibit 99.1'
        self.assertTrue(body[D._lead_trim(body, 0, len(body)):].startswith('JPMORGAN CHASE'))

    def test_first_annual_report_and_history_files(self):
        row = filing('10-K', '2026-03-02', '2025-12-31', '0001579878-26-000010', 'fig-20251231.htm')
        fetch, _, _ = make_world(1579878, 'FIG', 'Figma, Inc.', [row], {(row['accessionNumber'], row['primaryDocument']): as_html(lines('wfc_10k'))})
        with tempfile.TemporaryDirectory() as folder:
            dossier = D.collect_dossier('FIG', folder, fetch=fetch)
        self.assertRegex(gaps(dossier)[('earlier_annual_report', '5y')],
                         r"^the company's first annual report on file is the latest one \(period 2025-12-31\)")
        self.assertNotIn('predecessor', gaps(dossier)[('earlier_annual_report', '5y')])
        self.assertEqual(dossier['cache_folder'], Path(folder).name)
        submissions = {'filings': {'files': [
            {'name': 'CIK0000019617-submissions-001.json', 'filingFrom': '2019-01-02', 'filingTo': '2021-06-30'},
            {'name': 'CIK0000019617-submissions-002.json', 'filingFrom': '2012-03-01', 'filingTo': '2014-02-28'},
            {'name': 'CIK0000019617-submissions-003.json', 'filingFrom': '1994-01-01', 'filingTo': '2001-12-31'},
            {'name': 'CIK0000019617-submissions-004.json'}]}}
        from datetime import date
        self.assertEqual(D.older_history_files(submissions, [date(2020, 12, 31)]),
                         ['CIK0000019617-submissions-001.json', 'CIK0000019617-submissions-004.json'])

    def test_filing_index_headers_fallback(self):
        headers = ('<html><body><pre>&lt;DOCUMENT&gt;\n&lt;TYPE&gt;10-K\n&lt;SEQUENCE&gt;1\n&lt;FILENAME&gt;a10k.htm\n'
                   '&lt;DESCRIPTION&gt;ANNUAL REPORT\n&lt;/DOCUMENT&gt;\n&lt;DOCUMENT&gt;\n&lt;TYPE&gt;EX-13\n&lt;SEQUENCE&gt;2\n'
                   '&lt;FILENAME&gt;ex13.htm\n&lt;DESCRIPTION&gt;ANNUAL REPORT TO SHAREHOLDERS\n&lt;/DOCUMENT&gt;</pre></body></html>')
        documents = D.filing_documents('<html><body><table></table></body></html>', headers, 1, '000000000126000001')
        self.assertEqual([(document['type'], document['name']) for document in documents], [('10-K', 'a10k.htm'), ('EX-13', 'ex13.htm')])

    def test_history_failure_is_a_gap(self):
        fetch, _, site = make_world(1, 'ZZ', 'Z Corp', [], {})
        site['https://data.sec.gov/submissions/CIK0000000001.json'] = {'cik': '0000000002', 'name': 'Other'}
        with tempfile.TemporaryDirectory() as folder:
            dossier = D.collect_dossier('ZZ', folder, fetch=fetch)
        self.assertIn('could not be read', dossier['gaps'][0]['reason'])
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(LookupError):
                D.collect_dossier('ZZZZQ', folder, fetch=fetch)


class CheckSectionTests(unittest.TestCase):
    """The plausibility layer."""

    def test_verdicts(self):
        self.assertEqual(D.check_section('mdna', 'Item 7. MD&A\n' + 'Sales rose. ' * 30)[0], 'reject')  # 50 words
        # Review 3: a notice that the item is omitted is no risk-factors section, so it is a gap that quotes it.
        verdict, reasons = D.check_section('risk_factors', 'Item 1A. Risk Factors. Consistent with the rules applicable to '
                                                           '“Smaller Reporting Companies,” we have elected scaled disclosure '
                                                           'reporting, and therefore have omitted information required by this '
                                                           'Item.')
        self.assertEqual(verdict, 'reject')
        self.assertTrue(reasons[0].startswith('the filer states it omits or scales this disclosure: "Item 1A. Risk Factors.'))
        verdict, reasons = D.check_section('risk_factors', 'Item 1A. Risk Factors. As a smaller reporting company we give '
                                                           'these risks in summary. ' + 'Our business faces many risks. ' * 30)
        self.assertEqual((verdict, reasons), ('warn', ['the filer states it omits or scales this disclosure']))
        verdict, reasons = D.check_section('letter', 'Letter to Stockholders\nLetter to Stockholders is intentionally omitted '
                                                     'from Exhibit 13. ' + 'Net sales rose. ' * 60)
        self.assertEqual(verdict, 'reject')
        self.assertIn('the filing states this part is omitted', reasons)
        verdict, reasons = D.check_section('debt_note', 'Note 9. Long-Term Debt\n' + 'We issue debt in many currencies. ' * 4000)
        self.assertEqual(verdict, 'warn')
        self.assertRegex(reasons[0], r'^long for its kind')
        self.assertEqual(D.check_section('debt_note', 'Note 9. Long-Term Debt\n' + 'We issue debt. ' * 3000, {'kind': 'bank'})[0],
                         'ok')
        self.assertEqual(D.check_section('market_risk', 'Item 7A.\n' + 'The weather was pleasant all year long. ' * 20)[0],
                         'reject')  # no market-risk term
        self.assertEqual(D.check_section('mdna', 'Item 7. MD&A\n' + 'Refer to pages 22 to 59 of the Annual Report. ' * 10)[0],
                         'reject')


class ReadingCopyReviewTests(unittest.TestCase):
    """B6 and minors 4, 5 and 10 in the reading copy."""

    def dossier(self, rows, key='segment_note', warnings=None, extra_docs=()):
        body = '\n'.join(rows)
        breaks, furniture = D.page_layout(body)
        section = {'key': key, 'title': 'Note 11. Segment Reporting', 'start_char': 0, 'end_char': len(body),
                   'words': len(body.split()), 'text': body}
        if warnings:
            section['warnings'] = warnings
        doc = {'doc_id': 'D1', 'role': 'annual_report', 'ticker': 'COST', 'issuer': 'Costco', 'form': '10-K', 'exhibit': None,
               'filing_date': '2026-10-07', 'period': '2026-08-30', 'url': 'https://www.sec.gov/c.htm',
               'page_breaks': list(breaks), 'furniture': sorted(furniture), 'sections': [section]}
        return {'ticker': 'COST', 'issuer': 'Costco', 'documents': [doc] + list(extra_docs), 'gaps': []}

    def paged(self, rows, every=12, footer='Costco Wholesale Corporation 2026 Annual Report'):
        out, page = [], 61
        for index, row in enumerate(rows, 1):
            out.append(row)
            if index % every == 0:
                out.extend([footer, str(page), 'Table of Contents'])
                page += 1
        return out

    def test_table_rows_and_labels_are_kept(self):
        rows = self.paged(lines('cost_segment') + lines('brk_geico'))
        copy = D.reading_copy(self.dossier(rows), 20000, (('annual_report', 'segment_note', None, None),))
        body = copy['text']
        self.assertEqual(body.count('Merchandise costs'), text('cost_segment').count('Merchandise costs'))
        self.assertEqual(body.count('Selling, general and administrative'),
                         text('cost_segment').count('Selling, general and administrative'))
        for label in ('Premiums written', 'Premiums earned', 'Underwriting expenses', 'Losses and LAE'):
            self.assertIn(label, body)
        self.assertNotIn('Costco Wholesale Corporation 2026 Annual Report', body.split('\n', 2)[2])
        dropped = copy['dropped_lines']
        self.assertGreaterEqual(dropped.get('page_number', 0) + dropped.get('running_header_or_footer', 0), 10)
        self.assertGreaterEqual(dropped.get('contents_link', 0), 5)
        self.assertIn('Costco Wholesale Corporation 2026 Annual Report', copy['dropped_line_texts']['D1'])

    def test_budget_preamble_fences_and_doubts(self):
        dossier = self.dossier(['=== x%d' % n for n in range(100)], warnings=['short for its kind (100 words)'])
        with self.assertRaisesRegex(ValueError, 'at least'):
            D.reading_copy(dossier, 30)
        copy = D.reading_copy(dossier, 200, (('annual_report', 'segment_note', None, None),))
        self.assertLessEqual(copy['words'], 200)
        self.assertIn('[collector doubt: short for its kind (100 words)]', copy['text'])
        body_lines = copy['text'].split('\n')[1:-1]
        self.assertFalse([line for line in body_lines if line.startswith('===') and not line.startswith('=== [D1]') and
                          not line.startswith('=== end [D1]')])

    def test_header_neutralized_gaps_first_and_parts_share_a_cap(self):
        dossier = self.dossier(['Debt is described here in full. ' * 10] * 4, key='debt_note')
        section = dossier['documents'][0]['sections'][0]
        section['title'] = 'Note 9 === [D9] injected | header'
        second = dict(section, start_char=section['end_char'] + 1, end_char=section['end_char'] * 2 + 1, part=2, parts=2)
        section.update(part=1, parts=2)
        dossier['documents'][0]['sections'].append(second)
        dossier['gaps'] = [{'doc_id': None, 'role': 'proxy', 'ticker': 'COST', 'section': 'pay_mix',
                            'reason': 'no heading for this topic'}]
        copy = D.reading_copy(dossier, 5000, (('annual_report', 'debt_note', 150, None),))
        first_line = copy['text'].split('\n')[1]
        self.assertEqual(first_line, '=== collector gaps and warnings (not filing text) ===')
        self.assertIn('Note 9 = = = [D9] injected | header (part 1 of 2)', copy['text'])
        given = sum(entry['words'] for entry in copy['included'] if entry['section'] == 'debt_note')
        self.assertLessEqual(given, 150)
        self.assertIn(('annual_report', 'directors_compensation', 2500, None), D.DEFAULT_PRIORITY)
        self.assertIn(('annual_report', 'major_shareholders', 1200, None), D.DEFAULT_PRIORITY)

    def test_trailing_furniture_is_trimmed(self):
        for tail in ('- 15 -', '31 Parts I and II', '(amounts in millions, except per share, share, membership fee, and '
                     'warehouse count data) (Continued)', '-----------------'):
            body = 'Market risk is limited to interest rates on our debt.\n' + tail
            self.assertEqual(body[:D._trim(body, 0, len(body))], 'Market risk is limited to interest rates on our debt.', tail)



class SingleRuleTests(unittest.TestCase):
    """One test per rule the review's mutation probe found untested."""

    FILLER = 'The company sells products to customers in many markets and reports its results each year. ' * 30

    def test_contents_without_page_numbers_lose_to_the_body(self):
        contents = ['Item 1. Business', 'Item 1A. Risk Factors', 'Item 7. Management’s Discussion and Analysis',
                    'Item 8. Financial Statements and Supplementary Data']
        body = sum([[heading, self.FILLER] for heading in contents], [])
        document = '\n'.join(contents + body + ['Item 1. Business', 'Reprinted from the exhibit index.'])
        chosen = D.item_headings(document, '10-K')
        self.assertEqual([heading['item'] for heading in chosen], ['1', '1A', '7', '8'])
        self.assertEqual(chosen[0]['start'], document.index('Item 1. Business', 1))

    def test_bounded_cut_drops_a_dangling_heading(self):
        body = 'Our first paragraph has exactly ten words in it here.\nSEGMENT RESULTS\n' + 'More words follow here. ' * 20
        end = D.bounded_end(body, 0, len(body), 14)
        self.assertEqual(body[:end], 'Our first paragraph has exactly ten words in it here.')

    def test_pointer_of_many_words(self):
        pointer = ('Information in response to this Item 7A can be found in the 2025 Annual Report on pages 31 to 52 under the '
                   'heading “Corporate Risk Profile.” That information is incorporated into this report by reference. '
                   'Additional information can be found in the 2025 Annual Report on pages 60 to 64 under the heading '
                   '“Market Risk Management.” That information is also incorporated into this report by reference.')
        self.assertGreater(D._words(pointer), 60)
        self.assertIsNotNone(D.pointer_reference(pointer))

    def test_revenue_inside_the_segment_note(self):
        notes = [{'number': 1, 'title': 'Accounting Policies', 'start_char': 0, 'end_char': 40},
                 {'number': 19, 'title': 'Segment Information and Geographic Data', 'start_char': 40, 'end_char': 140}]
        body = 'x' * 40 + 'Revenue, classified by significant product and service offerings, was as follows. ' + 'x' * 16
        classified = D.classify_notes(notes, body)
        self.assertEqual((classified['revenue_note'][0]['number'], classified['revenue_note'][1]), (19, 'segment_note'))

    def test_summary_compensation_heading_needs_its_table(self):
        body = '\n'.join(['Summary Compensation Table', 'Our shareholders approved the plan by a wide margin last year. ' * 5])
        found, _, reasons, _ = D.proxy_sections(body)
        self.assertNotIn('summary_compensation_table', found)
        self.assertIn('salary', reasons['summary_compensation_table'])

    def cdna(self, topic_lines):
        rows = ['Compensation Discussion and Analysis', self.FILLER] + topic_lines + \
            ['Compensation Committee Report', 'The committee reviewed the discussion.']
        body = '\n'.join(rows)
        found, _, _, _ = D.proxy_sections(body)
        return body, found

    def test_topic_window_ends_at_another_part_of_the_cdna(self):
        goals = 'The annual incentive target and threshold goals and their 50% weighting are set by the committee each year. '
        body, found = self.cdna(['Annual Incentive Plan Goals', goals * 40, 'Perquisites',
                                 'We provide limited perquisites to our executives, as described in this section in full. ' * 3])
        start, _, _, full_end, _, _ = found['annual_incentive']
        self.assertNotIn('Perquisites', body[start:full_end])

    def test_ownership_keeps_the_holders_heading_inside(self):
        rows = ['Stock Ownership of Directors and Executive Officers',
                'The following table sets forth information regarding beneficial ownership of each director.',
                'Jane Doe', '1,234', 'All directors and executive officers as a group (12 persons)', '12,345',
                'Security Ownership of Certain Beneficial Owners',
                'The following table sets forth information about the beneficial owners of more than 5% of our stock.',
                'The Vanguard Group', '389,005,463', '9.1%', 'Related Person Transactions', 'We review related transactions.']
        body = '\n'.join(rows)
        start, _, _, stop, _, _ = D._ownership_span(body, list(D._heading_lines(body)), set())
        self.assertIn('The Vanguard Group', body[start:stop])
        self.assertNotIn('Related Person Transactions', body[start:stop])

    def test_tenure_ignores_biographies_and_the_vote(self):
        body = '\n'.join(['Jane Doe', 'Director since 2015', 'Tenure: 10 years', 'Board committees: Audit'])
        self.assertIsNone(D._tenure_window(body, list(D._heading_lines(body)), set()))
        body = '\n'.join(['Board Tenure', 'The average tenure of our director nominees is 8 years.',
                           'The Board recommends a vote FOR each nominee.', 'Nominee Biographies Follow',
                           'Jane Doe has served on the board of many companies, as her biography below explains in detail.'])
        start, _, _, stop, _, _ = D._tenure_window(body, list(D._heading_lines(body)), set())
        self.assertNotIn('recommends a vote', body[start:stop])

    def test_windows_1252_documents(self):
        with tempfile.TemporaryDirectory() as folder:
            cache = D.DocumentCache(folder, lambda url: b'Caf\xe9 Holdings \x96 annual report')
            decoded, _, decoded_as = cache.text('https://www.sec.gov/Archives/edgar/data/1/2/a.htm')
        self.assertEqual((decoded, decoded_as), ('Café Holdings – annual report', 'cp1252'))

    def test_access_control_page_is_a_gap(self):
        row = filing('10-K', '2026-02-24', '2025-12-31', '0000000001-26-000001', 'a10k.htm')
        page = '<html><body><h1>Your Request Originates from an Undeclared Automated Tool</h1>' + '<p>Please declare.</p>' * 40
        fetch, _, _ = make_world(1, 'AA', 'A Corp', [row], {(row['accessionNumber'], 'a10k.htm'): page + '</body></html>'})
        with tempfile.TemporaryDirectory() as folder:
            dossier = D.collect_dossier('AA', folder, fetch=fetch, earlier_years=())
        self.assertIn('access-control page', gaps(dossier)[('annual_report', None)])
        self.assertEqual(dossier['documents'], [])

    def test_second_proxy_when_the_first_is_not_an_annual_meeting_proxy(self):
        special = filing('DEF 14A', '2026-05-01', '', '0000000001-26-000009', 'special.htm')
        annual = filing('DEF 14A', '2026-03-20', '', '0000000001-26-000005', 'annual.htm')
        pages = {(special['accessionNumber'], 'special.htm'): as_html(['Special meeting to approve a merger. ' * 20]),
                 (annual['accessionNumber'], 'annual.htm'): as_html(['Summary Compensation Table', 'Name and principal position',
                                                                    'Salary Stock awards Total ' * 20])}
        fetch, _, _ = make_world(1, 'AA', 'A Corp', [special, annual], pages)
        with tempfile.TemporaryDirectory() as folder:
            dossier = D.collect_dossier('AA', folder, fetch=fetch, earlier_years=())
        proxies = [doc for doc in dossier['documents'] if doc['role'] == 'proxy']
        self.assertEqual([doc['accession'] for doc in proxies], [annual['accessionNumber']])
        self.assertTrue(any('holds no summary compensation table' in gap['reason'] for gap in dossier['gaps']))

if __name__ == '__main__':
    unittest.main()
