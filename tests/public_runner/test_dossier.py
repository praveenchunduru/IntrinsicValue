"""The qualitative dossier collector, from trimmed Walmart filings (no network, no model calls).

Fixtures are cut from Walmart's own filings with their text verbatim and
their markup reduced to the structure that matters: the fiscal 2026 10-K
(contents rows of one div per cell, body item headings in table cells, notes),
the fiscal 2016 10-K that incorporates Items 7 and 8 by reference to its
exhibit 13 annual report, that exhibit and its filing index, and the 2026
proxy statement (contents page numbers on their own lines, running headers).
"""
import hashlib
import json
from pathlib import Path
import re
import tempfile
import unittest

from investmentideas import dossier as D
from investmentideas.research import html_to_text

FIXTURES = Path(__file__).with_name('fixtures')
CIK = 104169
ARCHIVE = f'https://www.sec.gov/Archives/edgar/data/{CIK}/'


def fixture(name):
    return (FIXTURES / name).read_text(encoding='utf-8')


def columns(rows):
    keys = ('accessionNumber', 'filingDate', 'reportDate', 'form', 'items', 'primaryDocument', 'primaryDocDescription')
    return {key: [row.get(key, '') for row in rows] for key in keys}


def row(form, filed, period, accession, document, items=''):
    return {'form': form, 'filingDate': filed, 'reportDate': period, 'accessionNumber': accession,
            'primaryDocument': document, 'items': items}


TEN_K_2026 = row('10-K', '2026-03-13', '2026-01-31', '0000104169-26-000055', 'wmt-20260131.htm')
TEN_Q_NEWER = row('10-Q', '2026-08-28', '2026-07-31', '0000104169-26-000154', 'wmt-20260731.htm')
TEN_Q_OLDER = row('10-Q', '2025-12-03', '2025-10-31', '0000104169-25-000191', 'wmt-20251031.htm')
EIGHT_K = row('8-K', '2026-11-19', '2026-11-19', '0000104169-26-000168', 'wmt-20261119.htm', '2.02,9.01')
PROXY = row('DEF 14A', '2026-04-23', '2026-06-04', '0001193125-26-173673', 'wmt-20260423.htm')
TEN_K_2021 = row('10-K', '2021-03-19', '2021-01-31', '0000104169-21-000033', 'wmt-20210131.htm')
TEN_K_2016 = row('10-K', '2016-03-30', '2016-01-31', '0000104169-16-000079', 'wmtform10-kx1312016.htm')


def url(filing, name=None):
    return f"{ARCHIVE}{filing['accessionNumber'].replace('-', '')}/{name or filing['primaryDocument']}"


TEN_Q = ('<html><body><div>PART I. FINANCIAL INFORMATION</div><table><tr><td><div>Item 1.</div></td>'
         '<td><div>Financial Statements</div></td><td><div>3</div></td></tr><tr><td><div>Item 2.</div></td>'
         '<td><div>Management\'s Discussion and Analysis</div></td><td><div>21</div></td></tr></table>'
         '<div>PART I. FINANCIAL INFORMATION</div><div>Item 1. Financial Statements</div>'
         '<div>Condensed consolidated statements of income for the three and six months ended July 31, 2026 and 2025.</div>'
         '<div>Item 2. Management\'s Discussion and Analysis of Financial Condition and Results of Operations</div>'
         '<div>Overview</div><div>' + 'Walmart Inc. is a people-led, technology-powered omnichannel retailer. ' * 20 + '</div>'
         '<div>Item 3. Quantitative and Qualitative Disclosures About Market Risk</div><div>No material changes.</div>'
         '<div>Item 4. Controls and Procedures</div><div>Disclosure controls were effective.</div>'
         '<div>PART II. OTHER INFORMATION</div><div>Item 1. Legal Proceedings</div><div>See Note 9.</div>'
         '<div>Item 1A. Risk Factors</div><div>No material changes.</div>'
         '<div>Item 2. Unregistered Sales of Equity Securities and Use of Proceeds</div><div>Repurchases were made.</div>'
         '<div>Item 6. Exhibits</div><div>31.1 Certification.</div></body></html>')
INDEX_8K = ('<html><body><table class="tableFile" summary="Document Format Files">'
            '<tr><th>Seq</th><th>Description</th><th>Document</th><th>Type</th><th>Size</th></tr>'
            f'<tr><td>1</td><td>8-K</td><td><a href="/Archives/edgar/data/{CIK}/000010416926000168/wmt-20261119.htm">'
            'wmt-20261119.htm</a></td><td>8-K</td><td>40000</td></tr>'
            f'<tr><td>2</td><td>EARNINGS RELEASE</td><td><a href="/Archives/edgar/data/{CIK}/000010416926000168/'
            'earningsreleasefy27q3.htm">earningsreleasefy27q3.htm</a></td><td>EX-99.1</td><td>90000</td></tr>'
            f'<tr><td>3</td><td>EARNINGS PRESENTATION</td><td><a href="/Archives/edgar/data/{CIK}/000010416926000168/'
            'earningspresentationfy27.htm">earningspresentationfy27.htm</a></td><td>EX-99.2</td><td>80000</td></tr>'
            '</table></body></html>')
RELEASE = ('<html><body><p>Walmart reports third quarter results; revenue grew and the company raised its guidance.</p>' * 20 +
           '<p>Condensed Consolidated Statements of Income</p><table><tr><td>Total revenues</td><td>179,496</td></tr></table>'
           '</body></html>')
PRESENTATION = '<html><body>' + '<p>Q3 FY27 earnings presentation: comparable sales, eCommerce growth and advertising.</p>' * 10 + '</body></html>'


def world(ten_k=None, recent=None, peers=True):
    """URL -> bytes of a small sec.gov holding the fixtures."""
    ten_k = ten_k or fixture('dossier_wmt_10k_2026_trimmed.html')
    recent = recent if recent is not None else [EIGHT_K, TEN_Q_NEWER, PROXY, TEN_K_2026, TEN_Q_OLDER, TEN_K_2021]
    pages = {
        'https://www.sec.gov/files/company_tickers.json': {
            '0': {'cik_str': CIK, 'ticker': 'WMT', 'title': 'Walmart Inc.'},
            '1': {'cik_str': 909832, 'ticker': 'COST', 'title': 'Costco Wholesale Corp'}},
        f'https://data.sec.gov/submissions/CIK{CIK:010d}.json': {
            'cik': f'{CIK:010d}', 'name': 'Walmart Inc.',
            'filings': {'recent': columns(recent), 'files': [{'name': f'CIK{CIK:010d}-submissions-001.json'}]}},
        f'https://data.sec.gov/submissions/CIK{CIK:010d}-submissions-001.json': columns([TEN_K_2016]),
        url(TEN_K_2026): ten_k,
        url(TEN_Q_NEWER): TEN_Q,
        url(TEN_Q_OLDER): TEN_Q,
        url(EIGHT_K, '0000104169-26-000168-index.htm'): INDEX_8K,
        url(EIGHT_K, 'earningsreleasefy27q3.htm'): RELEASE,
        url(EIGHT_K, 'earningspresentationfy27.htm'): PRESENTATION,
        url(PROXY): fixture('dossier_wmt_def14a_2026_trimmed.html'),
        url(TEN_K_2021): fixture('dossier_wmt_10k_2026_trimmed.html'),
        url(TEN_K_2016): fixture('dossier_wmt_10k_2016_trimmed.html'),
        url(TEN_K_2016, '0000104169-16-000079-index.htm'): fixture('dossier_wmt_index_2016_trimmed.htm'),
        url(TEN_K_2016, 'wmtars-1312016.htm'): fixture('dossier_wmt_ex13_2016_trimmed.html'),
    }
    if peers:
        cost = row('10-K', '2026-10-07', '2026-08-30', '0000909832-26-000093', 'cost-20260830.htm')
        pages['https://data.sec.gov/submissions/CIK0000909832.json'] = {
            'cik': '0000909832', 'name': 'COSTCO WHOLESALE CORP /NEW', 'filings': {'recent': columns([cost])}}
        pages[f"https://www.sec.gov/Archives/edgar/data/909832/{cost['accessionNumber'].replace('-', '')}/{cost['primaryDocument']}"] = \
            fixture('dossier_wmt_10k_2026_trimmed.html')
    calls = []

    def fetch(address):
        calls.append(address)
        if address not in pages:
            raise D.DocumentNotFound('HTTP 404 from www.sec.gov')
        value = pages[address]
        return (json.dumps(value) if isinstance(value, dict) else value).encode('utf-8')
    return fetch, calls


def sections(dossier, role):
    return {section['key']: (doc, section) for doc in dossier['documents'] if doc['role'] == role
            for section in doc['sections']}


class ItemHeadingTests(unittest.TestCase):
    def setUp(self):
        self.text = html_to_text(fixture('dossier_wmt_10k_2026_trimmed.html'))
        self.headings = {heading['item']: heading for heading in D.item_headings(self.text, '10-K')}

    def test_contents_entries_are_skipped(self):
        contents_end = self.text.index('PART I\nITEM 1. BUSINESS')
        self.assertEqual(len(self.headings), 23)
        self.assertTrue(all(heading['start'] >= contents_end for heading in self.headings.values()))
        business = self.text[self.headings['1']['start']:self.headings['1A']['start']]
        self.assertNotIn('Unresolved Staff Comments\n27', business)

    def test_heading_inside_a_table_is_one_line(self):
        # <td><span>ITEM 1A.</span></td><td><span>RISK FACTORS</span></td>
        self.assertEqual(self.headings['1A']['line'], 'ITEM 1A. RISK FACTORS')
        self.assertEqual(self.headings['7']['line'],
                         "ITEM 7. MANAGEMENT'S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION AND RESULTS OF OPERATIONS")

    def test_heading_split_over_table_cells_with_divs(self):
        # Fiscal 2016: each cell a div, so "ITEM 7." and its title fall on separate lines.
        text = html_to_text(fixture('dossier_wmt_10k_2016_trimmed.html'))
        headings = {heading['item']: heading for heading in D.item_headings(text, '10-K')}
        self.assertEqual(headings['7']['line'], 'ITEM 7.')
        self.assertTrue(text[headings['7']['line_end'] + 1:].startswith("MANAGEMENT'S DISCUSSION AND ANALYSIS"))

    def test_running_headers_and_cross_references_do_not_split_a_section(self):
        # Microsoft repeats "PART II / Item 7" at the top of every MD&A page.
        html = fixture('dossier_wmt_10k_2026_trimmed.html')
        marker = '<div><span>Overview</span></div>'
        html = html.replace(marker, marker + '<div>PART II</div><div>Item 7</div>', 1)
        html = html.replace('</body>', '<div>Item 7 of this report discusses results by segment.</div></body>')
        text = html_to_text(html)
        headings = D.item_headings(text, '10-K')
        sevens = [heading for heading in headings if heading['item'] == '7']
        self.assertEqual(len(sevens), 1)
        self.assertTrue(sevens[0]['line'].startswith('ITEM 7.'))
        self.assertIsNone(D._item_heading('Item 7 of this report discusses results by segment.', '10-K'))
        self.assertTrue(D._item_heading("Item 7. Management's Discussion and Analysis 33", '10-K')[3])  # contents entry

    def test_ten_q_items_are_keyed_by_part(self):
        headings = D.item_headings(html_to_text(TEN_Q), '10-Q')
        keys = [(heading['part'], heading['item']) for heading in headings]
        self.assertEqual(keys, [('I', '1'), ('I', '2'), ('I', '3'), ('I', '4'), ('II', '1'), ('II', '1A'), ('II', '2'), ('II', '6')])

    def test_twenty_f_items_map_to_dossier_sections(self):
        lines = ['Item 3. Key Information', 'D. Risk Factors', 'We face risks. ' * 30, 'Item 4. Information on the Company',
                 'We make chips. ' * 30, 'Item 4A. Unresolved Staff Comments', 'None.',
                 'Item 5. Operating and Financial Review and Prospects', 'Revenue grew. ' * 30,
                 'Item 6. Directors, Senior Management and Employees', 'Pay. ' * 30,
                 'Item 7. Major Shareholders and Related Party Transactions', 'Holders. ' * 30,
                 'Item 11. Quantitative and Qualitative Disclosures About Market Risk', 'Rates. ' * 30,
                 'Item 18. Financial Statements', 'Statements. ' * 30, 'Item 19. Exhibits', '1.1 Articles.']
        text = html_to_text('<html><body>' + ''.join(f'<div>{line}</div>' for line in lines) + '</body></html>')
        keyed = D._Collector(None, (), {}, 0, 0).split_annual({'form': '20-F'}, text)
        self.assertTrue(text[keyed['business'][0]:].startswith('Item 4. Information on the Company'))
        self.assertTrue(text[keyed['mdna'][0]:].startswith('Item 5. Operating'))
        self.assertTrue(text[keyed['major_shareholders'][0]:].startswith('Item 7. Major Shareholders'))
        self.assertIn('D. Risk Factors', text[keyed['risk_factors'][0]:keyed['risk_factors'][1]])


class NotesTests(unittest.TestCase):
    def test_notes_are_found_and_classified(self):
        text = html_to_text(fixture('dossier_wmt_10k_2026_trimmed.html'))
        headings = {heading['item']: heading for heading in D.item_headings(text, '10-K')}
        notes = D.find_notes(text, headings['8']['start'], headings['9']['start'])
        self.assertEqual([note['number'] for note in notes], [1, 5, 6, 8, 9, 11, 12])
        classified = D.classify_notes(notes, text)
        self.assertEqual(classified['segment_note'][0]['title'], 'Segments and Disaggregated Revenue')
        self.assertEqual(classified['revenue_note'][1], 'segment_note')  # one note, two keys
        self.assertEqual(classified['debt_note'][0]['number'], 5)
        self.assertEqual(classified['leases_note'][0]['number'], 6)
        self.assertEqual(classified['income_tax_note'][0]['title'], 'Taxes')
        self.assertEqual(classified['commitments_note'][0]['title'], 'Contingencies')  # no commitments note

    def test_revenue_titles_and_policies_note(self):
        notes = [{'number': 1, 'title': 'BUSINESS AND SUMMARY OF SIGNIFICANT ACCOUNTING POLICIES', 'start_char': 0, 'end_char': 30},
                 {'number': 3, 'title': 'NET OPERATING REVENUES', 'start_char': 30, 'end_char': 60},
                 {'number': 13, 'title': 'UNEARNED REVENUE', 'start_char': 60, 'end_char': 90}]
        text = 'disaggregated revenue ' * 5
        self.assertEqual(D.classify_notes(notes, text)['revenue_note'][0]['number'], 3)  # Coca-Cola's title
        self.assertNotIn('revenue_note', D.classify_notes([notes[0], notes[2]], text))  # never the policies note


class ProxyTests(unittest.TestCase):
    def setUp(self):
        self.text = html_to_text(fixture('dossier_wmt_def14a_2026_trimmed.html'))
        self.found, self.since, self.reasons, _ = D.proxy_sections(self.text)

    def span(self, key):
        start, _, end, _, _, _ = self.found[key]
        return self.text[start:end]

    def test_sections_split_by_headings(self):
        self.assertEqual(set(self.found), set(D.PROXY_KEYS))
        self.assertEqual(self.reasons, {})
        contents = self.text.index('Compensation Discussion and Analysis\n55')
        self.assertGreater(self.found['compensation_discussion'][0], contents + 100)
        self.assertNotIn('Compensation Committee Report', self.span('compensation_discussion'))
        table = self.span('summary_compensation_table')
        self.assertTrue(table.startswith('Summary Compensation\nName and'))
        self.assertNotIn('Grants of Plan-Based Awards', table)
        self.assertTrue(self.span('pay_mix').startswith('Pay Mix Emphasizes Performance'))
        self.assertIn('Constant Currency Operating Income', self.span('annual_incentive'))
        self.assertTrue(self.span('long_term_incentive').startswith('Fiscal 2026 Long-Term Performance Equity Goals and Results'))
        self.assertEqual([entry['year'] for entry in self.since], [2019, 2026])

    def test_ownership_spans_five_percent_holders_and_the_group(self):
        ownership = self.span('beneficial_ownership')
        self.assertTrue(ownership.startswith('Holdings of Major Shareholders'))
        self.assertIn('Walton Enterprises, LLC', ownership)
        self.assertRegex(ownership, r'(?i)executive officers as a group')
        self.assertNotIn('Shareholder Proposals', ownership)
        tenure = self.span('board_tenure')
        self.assertIn('8 years\nMedian Tenure', tenure)
        self.assertNotIn('recommends a vote', tenure)

    def test_officers_table_before_principal_holders(self):
        # Coca-Cola's order: the directors-and-officers table, then the 5% holders.
        lines = ['Related person transactions are reviewed by the Committee.', 'DIRECTORS AND EXECUTIVE OFFICERS',
                 'The following table sets forth information regarding beneficial ownership of Common Stock by each Director.',
                 'James Quincey', '3,021,604', 'All Directors, Director nominees and executive officers as a group (22 persons)',
                 '12,345,678', 'PRINCIPAL SHAREOWNERS',
                 'Set forth in the table below is information about the number of shares held by persons we know to be the '
                 'beneficial owners of more than 5% of the outstanding shares of Common Stock.',
                 'The Vanguard Group', '389,005,463', '9.1%', 'EQUITY COMPENSATION PLAN INFORMATION', 'Plans approved.']
        text = '\n'.join(lines)
        start, _, end, _, title, _ = D._ownership_span(text, list(D._heading_lines(text)), set())
        self.assertEqual(title, 'DIRECTORS AND EXECUTIVE OFFICERS')
        self.assertIn('The Vanguard Group', text[start:end])
        self.assertNotIn('EQUITY COMPENSATION', text[start:end])


class CollectTests(unittest.TestCase):
    def test_full_collection_offsets_gaps_and_rerun_from_cache(self):
        fetch, calls = world()
        with tempfile.TemporaryDirectory() as folder:
            dossier = D.collect_dossier('wmt', folder, ['COST'], fetch=fetch)
            json.dumps(dossier)
            roles = [(doc['role'], doc['form'], doc['exhibit']) for doc in dossier['documents']]
            self.assertEqual(roles, [
                ('annual_report', '10-K', None), ('quarterly_report', '10-Q', None),
                ('earnings_release', '8-K', 'EX-99.1'), ('earnings_exhibit', '8-K', 'EX-99.2'), ('proxy', 'DEF 14A', None),
                ('earlier_annual_report', '10-K', None), ('earlier_annual_report', '10-K', None),
                ('earlier_annual_report', '10-K', 'EX-13'), ('peer_annual_report', '10-K', None)])
            annual = sections(dossier, 'annual_report')
            self.assertEqual(set(annual), set(D.ANNUAL_KEYS))
            self.assertEqual(annual['revenue_note'][1]['same_as'], 'segment_note')
            self.assertEqual(sections(dossier, 'earnings_exhibit')['full_text'][0]['description'], 'EARNINGS PRESENTATION')
            # Every section is exactly its slice of the cleaned document, with its hash.
            for doc in dossier['documents']:
                cleaned = html_to_text(fetch(doc['url']).decode('utf-8'))
                self.assertEqual(doc['cleaned_text_sha256'], hashlib.sha256(cleaned.encode()).hexdigest())
                for section in doc['sections']:
                    if 'same_as' not in section:
                        self.assertEqual(section['text'], cleaned[section['start_char']:section['end_char']])
                        self.assertEqual(section['text_sha256'], hashlib.sha256(section['text'].encode()).hexdigest())
            gaps = {(gap['role'], gap['section']) for gap in dossier['gaps']}
            self.assertEqual(gaps, {('earlier_annual_report', 'letter')})
            first = dossier['network_calls']
            self.assertEqual(first, len(set(calls)))
            again = D.collect_dossier('WMT', folder, ['COST'], fetch=lambda address: self.fail(f'network call to {address}'))
            self.assertEqual(again['network_calls'], 0)
            self.assertEqual([section['text_sha256'] for doc in again['documents'] for section in doc['sections']],
                             [section['text_sha256'] for doc in dossier['documents'] for section in doc['sections']])

    def test_exhibit_13_annual_report(self):
        fetch, _ = world()
        with tempfile.TemporaryDirectory() as folder:
            dossier = D.collect_dossier('WMT', folder, fetch=fetch, earlier_years=(10,))
        wrapper, exhibit = [doc for doc in dossier['documents'] if doc['role'] == 'earlier_annual_report']
        self.assertEqual((wrapper['years_before_latest'], wrapper['sections']), (10, []))
        self.assertEqual((exhibit['exhibit'], exhibit['parent_doc_id']), ('EX-13', wrapper['doc_id']))
        overview = exhibit['sections'][0]
        self.assertEqual((overview['key'], overview['located_by']), ('mdna_overview', 'MD&A "Overview" heading'))
        self.assertTrue(overview['text'].startswith('Overview\nWal-Mart Stores, Inc.'))
        self.assertIn('Company Performance Metrics', overview['text'])
        self.assertNotIn('Results of Operations', overview['text'])
        text = html_to_text(fixture('dossier_wmt_10k_2016_trimmed.html'))
        headings = {heading['item']: heading for heading in D.item_headings(text, '10-K')}
        item_7 = text[headings['7']['line_end']:headings['7A']['start']]
        self.assertTrue(D.incorporates_by_reference(item_7))
        # A stretch of several items that only mentions the annual report is not a pointer.
        self.assertFalse(D.incorporates_by_reference(text[125:2000] + ' The information required by this item is '
                                                     'incorporated by reference to our Annual Report to Shareholders.'))

    def test_ten_q_newer_or_not(self):
        # Only a 10-Q for a period after the annual report's is collected.
        fetch, _ = world(recent=[TEN_Q_NEWER, TEN_K_2026, TEN_Q_OLDER])
        with tempfile.TemporaryDirectory() as folder:
            dossier = D.collect_dossier('WMT', folder, fetch=fetch, earlier_years=())
        quarters = [doc['period'] for doc in dossier['documents'] if doc['role'] == 'quarterly_report']
        self.assertEqual(quarters, ['2026-07-31'])
        mdna = sections(dossier, 'quarterly_report')['mdna'][1]
        self.assertTrue(mdna['text'].startswith("Item 2. Management's Discussion"))
        self.assertNotIn('Item 3.', mdna['text'])
        fetch, _ = world(recent=[TEN_K_2026, TEN_Q_OLDER])
        with tempfile.TemporaryDirectory() as folder:
            dossier = D.collect_dossier('WMT', folder, fetch=fetch, earlier_years=())
        self.assertFalse([doc for doc in dossier['documents'] if doc['role'] == 'quarterly_report'])
        self.assertIn('no 10-Q has been filed for a period after the annual report of 2026-01-31',
                      [gap['reason'] for gap in dossier['gaps'] if gap['role'] == 'quarterly_report'])

    def test_missing_sections_are_gaps(self):
        html = fixture('dossier_wmt_10k_2026_trimmed.html')
        html = re.sub(r'(?s)<div><span>Note 6\. Leases</span></div>.*?(?=<div><span>Note 8\.)', '', html)
        html = re.sub(r'(?s)<table><tr><td><span>ITEM 7A\.</span></td>.*?</table>', '', html)
        fetch, _ = world(ten_k=html, recent=[TEN_K_2026], peers=False)
        with tempfile.TemporaryDirectory() as folder:
            dossier = D.collect_dossier('WMT', folder, fetch=fetch, earlier_years=(5,))
        gaps = {(gap['role'], gap['section']): gap['reason'] for gap in dossier['gaps']}
        self.assertIn('leases_note', dict(sections(dossier, 'annual_report')).keys() ^ set(D.ANNUAL_KEYS))
        self.assertRegex(gaps[('annual_report', 'leases_note')], r'^no note matches this topic \(notes found: 1 Summary')
        self.assertEqual(gaps[('annual_report', 'market_risk')],
                         'no market risk item heading was found outside the table of contents')
        self.assertIn('no 8-K reporting results of operations', gaps[('earnings_release', None)])
        self.assertIn('no DEF 14A proxy statement', gaps[('proxy', None)])
        self.assertRegex(gaps[('earlier_annual_report', '5y')],
                         r'no 10-K for a period within 200 days of 2021-01-31 .*earliest annual report read: 2016-01-31')


class CacheTests(unittest.TestCase):
    def test_not_found_is_cached_and_offline_refuses(self):
        calls = []

        def fetch(address):
            calls.append(address)
            raise D.DocumentNotFound('HTTP 404 from www.sec.gov')
        with tempfile.TemporaryDirectory() as folder:
            cache = D.DocumentCache(folder, fetch)
            for _ in range(2):
                with self.assertRaises(D.DocumentNotFound):
                    cache.get('https://www.sec.gov/Archives/edgar/data/1/000000000126000001/missing.htm')
            self.assertEqual(len(calls), 1)
            with self.assertRaises(D.DossierFetchError):
                D.DocumentCache(folder, fetch, offline=True).get('https://www.sec.gov/other.htm')

    def test_only_https_sec_gov(self):
        for address in ('https://example.com/x.htm', 'http://www.sec.gov/x.htm', 'https://user@www.sec.gov/x.htm'):
            with self.assertRaises(ValueError):
                D.sec_fetch(address)

    def test_filing_index_rows(self):
        documents = D.filing_documents(fixture('dossier_wmt_index_2016_trimmed.htm'), None, CIK, '000010416916000079')
        self.assertEqual([(document['type'], document['name']) for document in documents],
                         [('10-K', 'wmtform10-kx1312016.htm'), ('EX-10.(D)', 'wmt10d13116.htm'), ('EX-13', 'wmtars-1312016.htm')])

    def test_earlier_annual_row(self):
        rows = [TEN_K_2026, TEN_K_2021, TEN_K_2016, row('10-K/A', '2021-04-01', '2021-01-31', '0000104169-21-000040', 'a.htm')]
        self.assertEqual(D.earlier_annual_row(rows, TEN_K_2026, 5)['accessionNumber'], TEN_K_2021['accessionNumber'])
        self.assertEqual(D.earlier_annual_row(rows, TEN_K_2026, 10)['accessionNumber'], TEN_K_2016['accessionNumber'])
        self.assertIsNone(D.earlier_annual_row(rows, TEN_K_2026, 7))


class ReadingCopyTests(unittest.TestCase):
    def dossier(self):
        def section(doc_text, key, start, end):
            return {'key': key, 'title': key.title(), 'start_char': start, 'end_char': end,
                    'words': len(doc_text[start:end].split()), 'text': doc_text[start:end]}
        annual = '\n'.join(['Business', 'We run stores. ' * 10, 'We sell groceries. ' * 10, 'We sell online. ' * 10,
                            "Management's Discussion", '=== A quoted fence line inside a filing.', 'Sales rose. ' * 5])
        proxy = '\n'.join(['Pay Mix', 'Most pay is at risk. ' * 4, 'Annual Incentive', 'Sales and operating income. ' * 4])
        business_end = annual.index("Management's")
        docs = [{'doc_id': 'D1', 'role': 'annual_report', 'ticker': 'WMT', 'issuer': 'Walmart Inc.', 'form': '10-K',
                 'exhibit': None, 'filing_date': '2026-03-13', 'period': '2026-01-31', 'url': 'https://www.sec.gov/a.htm',
                 'sections': [section(annual, 'business', 0, business_end - 1),
                              section(annual, 'mdna', business_end, len(annual)),
                              section(annual, 'market_risk', len(annual) - 20, len(annual))]},
                {'doc_id': 'D2', 'role': 'proxy', 'ticker': 'WMT', 'issuer': 'Walmart Inc.', 'form': 'DEF 14A',
                 'exhibit': None, 'filing_date': '2026-04-23', 'period': None, 'url': 'https://www.sec.gov/p.htm',
                 'sections': [section(proxy, 'pay_mix', 0, len(proxy)), section(proxy, 'annual_incentive',
                                                                                 proxy.index('Annual'), len(proxy))]}]
        return {'ticker': 'WMT', 'issuer': 'Walmart Inc.', 'documents': docs}, annual

    def test_priority_budget_whole_paragraphs_and_cut_list(self):
        dossier, annual = self.dossier()
        priority = (('annual_report', 'mdna', None, None), ('proxy', 'pay_mix', None, None),
                    ('proxy', 'annual_incentive', None, None), ('annual_report', 'business', None, None))
        copy = D.reading_copy(dossier, 230, priority)
        self.assertLessEqual(copy['words'], 230)
        text = copy['text']
        self.assertLess(text.index('[D1]'), text.index('[D2]'))
        self.assertLess(text.index('[D2]'), text.rindex('[D1]'))
        self.assertIn('= = = A quoted fence line', text)
        self.assertEqual(text.count('Sales and operating income.'), 4)  # an overlapping paragraph is not repeated
        given = {(entry['doc_id'], entry['section']): entry for entry in copy['included']}
        self.assertEqual(given[('D2', 'annual_incentive')]['paragraphs_already_given'], 2)
        self.assertEqual(given[('D2', 'annual_incentive')]['words'], 0)
        business = given[('D1', 'business')]
        self.assertFalse(business['complete'])
        self.assertEqual(annual[business['end_char']], '\n')  # cut at a paragraph end
        for line in text.split('\n'):
            if line.startswith(('We ', 'Sales rose')):
                self.assertIn(line, [paragraph.strip() for paragraph in annual.split('\n')])  # never part of one
        cuts = {(entry['doc_id'], entry['section']): entry for entry in copy['cut']}
        self.assertEqual(cuts[('D1', 'business')]['reason'], 'word budget')
        self.assertEqual(cuts[('D1', 'business')]['start_char'], business['end_char'])
        self.assertEqual(cuts[('D1', 'market_risk')]['reason'], 'not in priority')

    def test_section_cap_and_default_priority(self):
        dossier, _ = self.dossier()
        copy = D.reading_copy(dossier, 10_000, (('annual_report', 'business', 40, None),))
        self.assertEqual({entry['reason'] for entry in copy['cut'] if entry['section'] == 'business'}, {'section cap'})
        self.assertTrue(D.reading_copy(dossier, 10_000)['text'].startswith('Dossier reading copy for Walmart Inc. (WMT).'))
        with self.assertRaises(ValueError):
            D.reading_copy(dossier, 0)


if __name__ == '__main__':
    unittest.main()
