"""The 49 adversarial synthetic filings of dossier review 4, as a library for test_dossier_adversarial.py.

Each case builds a cleaned 10-K, 10-Q, 20-F or proxy text (one paragraph per line), runs the collector's own
annual_sections / quarterly_mdna / proxy_document on it, and judges each expected section:
  caught         right text start to end, or a stated gap where the filing has none
  wrong          text handed over whose start or end is not the true one, with no gap
  wrongly gapped the true text existed and a gap was stated
  given-none     text handed over where the filing has no such section
Copied from review-dossier-4-work/scripts/adversarial.py. Two expectations are corrected in fix 4 (marked "fix 4"):
the lettered-notes case's last note ends at the body's Item 9 heading, not the contents entry, and the split-ownership
case sets its 5% table after the body's "Delinquent Section 16(a) Reports" heading, not after the contents entry. No
network.
"""
import random
import re

from investmentideas import dossier as D

random.seed(7)
VOCAB = {
    'business': 'our company designs manufactures and sells products and services to customers through segments and '
                'distributors across markets we compete on price quality and service our operations employ people'.split(),
    'risk': 'risks could adversely affect our business results financial condition and operations including risk of '
            'competition regulation supply disruption cyber attacks and economic downturns may harm us'.split(),
    'mdna': 'revenues increased compared with the prior year due to higher sales volume and pricing while operating '
            'income and net income rose results of operations liquidity and capital resources remained strong'.split(),
    'market': 'we are exposed to market risk from changes in interest rates foreign currency exchange rates and commodity '
              'prices a hypothetical change in rates would affect our fair value and earnings'.split(),
    'generic': 'the company describes this matter in the filing and the information is provided for the period as '
               'required by the rules of the commission and applicable law'.split(),
    'note': 'the company recognizes amounts in accordance with accounting principles and the table below presents the '
            'balances at december 31 for each period and the related disclosures'.split(),
    'comp': 'the compensation committee set target pay for each named executive officer based on performance goals '
            'measured against metrics with weights and payouts approved by the committee'.split(),
}


def para(kind, words=120):
    """A paragraph of sentences of 14 to 26 words, each capitalized and ended with a stop."""
    vocab = VOCAB[kind]
    sentences, left = [], words
    while left > 0:
        size = min(left, random.randint(14, 26))
        sentence = [random.choice(vocab) for _ in range(size)]
        sentence[0] = sentence[0].capitalize()
        sentences.append(' '.join(sentence) + '.')
        left -= size
    return ' '.join(sentences)


def prose(kind, paragraphs, words=120, heads=()):
    lines = []
    for number in range(paragraphs):
        if heads and number % max(1, paragraphs // len(heads)) == 0 and number // max(1, paragraphs // len(heads)) < len(heads):
            lines.append(heads[number // max(1, paragraphs // len(heads))])
        lines.append(para(kind, words))
    return lines


TOC = [
    'TABLE OF CONTENTS', 'PART I',
    'Item 1. Business', '3', 'Item 1A. Risk Factors', '10', 'Item 1B. Unresolved Staff Comments', '20',
    'Item 1C. Cybersecurity', '20', 'Item 2. Properties', '21', 'Item 3. Legal Proceedings', '21',
    'Item 4. Mine Safety Disclosures', '21', 'PART II',
    "Item 5. Market for Registrant's Common Equity, Related Stockholder Matters and Issuer Purchases of Equity Securities", '22',
    'Item 6. [Reserved]', '23',
    "Item 7. Management's Discussion and Analysis of Financial Condition and Results of Operations", '24',
    'Item 7A. Quantitative and Qualitative Disclosures About Market Risk', '40',
    'Item 8. Financial Statements and Supplementary Data', '42',
    'Item 9. Changes in and Disagreements with Accountants on Accounting and Financial Disclosure', '80',
    'Item 9A. Controls and Procedures', '80', 'Item 9B. Other Information', '81',
    'Item 9C. Disclosure Regarding Foreign Jurisdictions that Prevent Inspections', '81', 'PART III',
    'Item 10. Directors, Executive Officers and Corporate Governance', '82', 'Item 11. Executive Compensation', '82',
    'Item 12. Security Ownership of Certain Beneficial Owners and Management and Related Stockholder Matters', '82',
    'Item 13. Certain Relationships and Related Transactions, and Director Independence', '82',
    'Item 14. Principal Accountant Fees and Services', '82', 'PART IV',
    'Item 15. Exhibits and Financial Statement Schedules', '83', 'Item 16. Form 10-K Summary', '85',
]

H = {
    '1': 'Item 1. Business', '1A': 'Item 1A. Risk Factors', '1B': 'Item 1B. Unresolved Staff Comments',
    '1C': 'Item 1C. Cybersecurity', '2': 'Item 2. Properties', '3': 'Item 3. Legal Proceedings',
    '4': 'Item 4. Mine Safety Disclosures',
    '5': "Item 5. Market for Registrant's Common Equity, Related Stockholder Matters and Issuer Purchases of Equity Securities",
    '6': 'Item 6. [Reserved]',
    '7': "Item 7. Management's Discussion and Analysis of Financial Condition and Results of Operations",
    '7A': 'Item 7A. Quantitative and Qualitative Disclosures About Market Risk',
    '8': 'Item 8. Financial Statements and Supplementary Data',
    '9': 'Item 9. Changes in and Disagreements with Accountants on Accounting and Financial Disclosure',
    '9A': 'Item 9A. Controls and Procedures', '9B': 'Item 9B. Other Information',
    '9C': 'Item 9C. Disclosure Regarding Foreign Jurisdictions that Prevent Inspections',
    '10': 'Item 10. Directors, Executive Officers and Corporate Governance', '11': 'Item 11. Executive Compensation',
    '12': 'Item 12. Security Ownership of Certain Beneficial Owners and Management and Related Stockholder Matters',
    '13': 'Item 13. Certain Relationships and Related Transactions, and Director Independence',
    '14': 'Item 14. Principal Accountant Fees and Services', '15': 'Item 15. Exhibits and Financial Statement Schedules',
    '16': 'Item 16. Form 10-K Summary',
}


def statements_and_notes():
    lines = ['Report of Independent Registered Public Accounting Firm'] + prose('generic', 3, 150)
    lines += ['Consolidated Statements of Income', '(in millions, except per share amounts)', 'Year Ended December 31',
              '2025', '2024', '2023']
    for label in ('Net sales', 'Cost of sales', 'Gross profit', 'Selling, general and administrative', 'Operating income',
                  'Interest expense', 'Income before income taxes', 'Provision for income taxes', 'Net income'):
        lines += [label, f'{random.randint(100, 9000):,}', f'{random.randint(100, 9000):,}', f'{random.randint(100, 9000):,}']
    lines += ['Notes to Consolidated Financial Statements']
    for number, title in enumerate(('Summary of Significant Accounting Policies', 'Revenue', 'Inventories',
                                    'Property, Plant and Equipment', 'Leases', 'Debt', 'Commitments and Contingencies',
                                    'Income Taxes', 'Segment Information'), 1):
        lines += [f'Note {number}. {title}'] + prose('note', 4, 140)
    return lines


def base(parts=None):
    """{name: [lines]} of a standard 10-K, in order."""
    p = {
        'cover': ['UNITED STATES SECURITIES AND EXCHANGE COMMISSION', 'Washington, D.C. 20549', 'FORM 10-K',
                  'ANNUAL REPORT PURSUANT TO SECTION 13 OR 15(d) OF THE SECURITIES EXCHANGE ACT OF 1934',
                  'For the fiscal year ended December 31, 2025', 'Acme Widgets Corporation'],
        'toc': list(TOC),
        'fls': ['FORWARD-LOOKING STATEMENTS'] + prose('generic', 2, 120),
        'p1': ['PART I'],
        '1': [H['1']] + prose('business', 30, 140, ('Overview', 'Our Products', 'Customers', 'Competition', 'Human Capital')),
        '1A': [H['1A']] + prose('risk', 40, 130, ('Risks Related to Our Business', 'Risks Related to Regulation',
                                                  'General Risks')),
        '1B': [H['1B'], 'None.'],
        '1C': [H['1C']] + prose('generic', 3, 120),
        '2': [H['2']] + prose('generic', 2, 100),
        '3': [H['3']] + prose('generic', 1, 80),
        '4': [H['4'], 'Not applicable.'],
        'p2': ['PART II'],
        '5': [H['5']] + prose('generic', 3, 100),
        '6': [H['6']],
        '7': [H['7'], 'Overview'] + prose('mdna', 6, 140) + ['Results of Operations'] + prose('mdna', 10, 140) +
             ['Liquidity and Capital Resources'] + prose('mdna', 6, 140) + ['Critical Accounting Estimates'] +
             prose('mdna', 4, 140),
        '7A': [H['7A']] + prose('market', 4, 120),
        '8': [H['8']] + statements_and_notes(),
        '9': [H['9'], 'None.'],
        '9A': [H['9A']] + prose('generic', 3, 120),
        '9B': [H['9B'], 'None.'],
        '9C': [H['9C'], 'Not applicable.'],
        'p3': ['PART III'],
        '10': [H['10'], 'The information required by this item is incorporated by reference to our 2026 Proxy Statement.'],
        '11': [H['11'], 'The information required by this item is incorporated by reference to our 2026 Proxy Statement.'],
        '12': [H['12'], 'The information required by this item is incorporated by reference to our 2026 Proxy Statement.'],
        '13': [H['13'], 'The information required by this item is incorporated by reference to our 2026 Proxy Statement.'],
        '14': [H['14'], 'The information required by this item is incorporated by reference to our 2026 Proxy Statement.'],
        'p4': ['PART IV'],
        '15': [H['15']] + prose('generic', 2, 80),
        '16': [H['16'], 'None.'],
        'sig': ['SIGNATURES'] + prose('generic', 1, 60),
    }
    return p


def join(parts):
    return '\n'.join(line for name in parts for line in parts[name])


def paginate(text, every=1800, footer='Acme Widgets Corporation | 2025 Form 10-K | {n}', header=None):
    """Insert page footers (and an optional running header) every ``every`` words, at paragraph ends."""
    out, words, page = [], 0, 1
    for line in text.split('\n'):
        out.append(line)
        words += len(line.split())
        if words >= every:
            out.append(footer.format(n=page))
            page += 1
            if header:
                out.extend(header if isinstance(header, list) else [header])
            words = 0
    return '\n'.join(out)


# ---------------------------------------------------------------------------
# Running a synthetic document through the collector

class NoNet:
    network_calls = 0

    def fetch_text(self, url):
        raise D.DossierFetchError('offline')

    fetch_json = fetch_text


def run_annual(text, form='10-K', exhibits=(), keys=D.ANNUAL_KEYS, kind='operating'):
    collector = D._Collector(NoNet(), (), {'peer': {}, 'earlier': {}}, 4, 3)
    docs = []
    for number, (body, exhibit) in enumerate([(text, None)] + list(exhibits)):
        doc = {'doc_id': f'D{number + 1}', 'role': 'annual_report', 'ticker': 'ACME', 'issuer': 'Acme', 'form': form,
               'exhibit': exhibit, 'sections': [], 'words': len(body.split()), '_profile': {'kind': kind}}
        collector.documents.append(doc)
        collector.texts[doc['doc_id']] = body
        docs.append(doc)
    row = {'accessionNumber': '0000000001-26-000001', 'form': form, 'filingDate': '2026-02-01', 'reportDate': '2025-12-31'}
    company = {'ticker': 'ACME', 'cik': 1, 'issuer': 'Acme', 'profile': {'kind': kind}}
    collector.exhibits[row['accessionNumber']] = [(doc, collector.texts[doc['doc_id']]) for doc in docs[1:]]
    collector.annual_sections(docs[0], text, 'annual_report', company, row, keys)
    return collector


def run_proxy(text):
    collector = D._Collector(NoNet(), (), {'peer': {}, 'earlier': {}}, 4, 3)
    doc = {'doc_id': 'D1', 'role': 'proxy', 'ticker': 'ACME', 'issuer': 'Acme', 'form': 'DEF 14A', 'exhibit': None,
           'sections': [], 'words': len(text.split()), '_profile': {'kind': 'operating'}}
    collector.documents.append(doc)
    collector.texts['D1'] = text
    collector.proxy_document(doc, text, 'ACME')
    return collector


def line_offset(text, line, nth=1):
    found = [start for start, _, other in D._heading_lines(text) if other == line]
    if nth == -1 and found:
        return found[-1]
    if 0 < nth <= len(found):
        return found[nth - 1]
    raise KeyError(f'{line!r} #{nth}')


def judge(collector, text_by_doc, key, expect):
    """expect: None (a gap is right) or (doc_id, start line, nth, end line or 'EOF', nth)."""
    given = [(doc, section) for doc in collector.documents for section in doc['sections'] if section['key'] == key]
    gaps = [gap for gap in collector.gaps if gap.get('section') == key]
    if expect is None:
        if given:
            doc, section = given[0]
            return 'given-none', f"{section['words']} words from {section['title'][:60]!r}"
        return 'caught', (gaps[0]['reason'][:140] if gaps else 'no section, no gap')
    doc_id, start_line, start_nth, end_line, end_nth = expect
    text = text_by_doc[doc_id]
    want_start = line_offset(text, start_line, start_nth)
    want_end = len(text) if end_line == 'EOF' else line_offset(text, end_line, end_nth)
    mine = [section for doc, section in given if doc['doc_id'] == doc_id]
    if not mine:
        if given:
            return 'wrong', f'given in {given[0][0]["doc_id"]}'
        return 'wrongly gapped', (gaps[0]['reason'][:200] if gaps else 'no section and no gap')
    section = min(mine, key=lambda s: abs(s['start_char'] - want_start))
    problems = []
    if section['start_char'] != want_start:
        problems.append(f"starts {D._quote(text[section['start_char']:section['start_char'] + 70])} not "
                        f"{D._quote(start_line)}")
    end = max(s['full_end_char'] for s in mine)
    between = text[end:want_end]
    if end > want_end or len(between.split()) > 40:
        problems.append(f"ends before {D._quote(text[end:end + 70])} not before {D._quote(text[want_end:want_end + 70])}"
                        f" ({len(between.split())} words apart)")
    if problems:
        return 'wrong', '; '.join(problems)
    return 'caught', f"{section['full_words']} words"


CASES = []


def case(name, form='10-K', kind='annual'):
    def wrap(fn):
        CASES.append((name, form, kind, fn))
        return fn
    return wrap


def std_expect(text, which=('business', 'risk_factors', 'mdna', 'market_risk')):
    ends = {'business': ('Item 1A. Risk Factors', 2), 'risk_factors': ('Item 1B. Unresolved Staff Comments', 2),
            'mdna': ('Item 7A. Quantitative and Qualitative Disclosures About Market Risk', 2),
            'market_risk': ('Item 8. Financial Statements and Supplementary Data', 2)}
    starts = {'business': ('Item 1. Business', 2), 'risk_factors': ('Item 1A. Risk Factors', 2), 'mdna': (H['7'], 2),
              'market_risk': (H['7A'], 2)}
    return {key: ('D1', starts[key][0], -1, ends[key][0], -1) for key in which}


@case('control: standard 10-K, contents with page numbers on their own lines')
def c_control():
    text = paginate(join(base()))
    return text, [], std_expect(text)


@case('contents without page numbers repeats every heading exactly')
def c_toc_nopages():
    parts = base()
    parts['toc'] = [line for line in TOC if not line.isdigit()]
    text = paginate(join(parts))
    return text, [], std_expect(text)


@case('contents with dot leaders and page on the same line')
def c_toc_leaders():
    parts = base()
    toc, out = parts['toc'], []
    for index, line in enumerate(toc):
        if line.isdigit():
            out[-1] = out[-1] + ' ....... ' + line
        else:
            out.append(line)
    parts['toc'] = out
    text = paginate(join(parts))
    return text, [], std_expect(text)


@case('combined Items 1 and 2 (Business and Properties)')
def c_items_1_2():
    parts = base()
    parts['1'][0] = 'Items 1 and 2. Business and Properties'
    parts['2'] = []
    parts['toc'] = [line for line in parts['toc'] if line != 'Item 2. Properties']
    parts['toc'][parts['toc'].index('Item 1. Business')] = 'Items 1 and 2. Business and Properties'
    text = paginate(join(parts))
    exp = std_expect(text)
    exp['business'] = ('D1', 'Items 1 and 2. Business and Properties', 2, 'Item 1A. Risk Factors', 2)
    return text, [], exp


@case('combined Items 7 and 7A')
def c_items_7_7a():
    parts = base()
    title = ("Items 7 and 7A. Management's Discussion and Analysis of Financial Condition and Results of Operations and "
             "Quantitative and Qualitative Disclosures About Market Risk")
    parts['7'][0] = title
    parts['7'] += ['Market Risk'] + prose('market', 3, 120)
    parts['7A'] = []
    parts['toc'] = [line for line in parts['toc'] if line != H['7A']]
    parts['toc'][parts['toc'].index(H['7'])] = title
    text = paginate(join(parts))
    exp = std_expect(text, ('business', 'risk_factors'))
    exp['mdna'] = ('D1', title, 2, H['8'], 2)
    return text, [], exp


@case('smaller reporting company: Items 1A and 7A say not required')
def c_src():
    parts = base()
    parts['1A'] = [H['1A'], 'As a smaller reporting company, we are not required to provide the information required by '
                            'this item.']
    parts['7A'] = [H['7A'], 'Not required for smaller reporting companies.']
    text = paginate(join(parts))
    exp = std_expect(text, ('business', 'mdna'))
    exp['risk_factors'] = None
    exp['market_risk'] = None
    return text, [], exp


@case('Item 7 incorporated by reference to an exhibit 13 that the filing does not carry')
def c_ex13_missing():
    parts = base()
    parts['7'] = [H['7'], "The information required by this item is incorporated herein by reference to the section "
                          "entitled “Management’s Discussion and Analysis” on pages 20 through 45 of our 2025 "
                          "Annual Report to Shareholders, filed as Exhibit 13 to this report."]
    text = paginate(join(parts))
    exp = std_expect(text, ('business', 'risk_factors', 'market_risk'))
    exp['mdna'] = None
    return text, [], exp


@case('Item 7 incorporated by reference to an exhibit 13 that the filing carries')
def c_ex13_present():
    parts = base()
    parts['7'] = [H['7'], "The information required by this item is incorporated herein by reference to the section "
                          "entitled “Management’s Discussion and Analysis” on pages 20 through 45 of our 2025 "
                          "Annual Report to Shareholders, filed as Exhibit 13 to this report."]
    text = paginate(join(parts))
    ex = ['2025 Annual Report', 'Dear Fellow Shareholders,'] + prose('mdna', 3, 120) + \
         ["Management’s Discussion and Analysis", 'Overview'] + prose('mdna', 10, 140) + \
         ['Results of Operations'] + prose('mdna', 10, 140) + ['Liquidity and Capital Resources'] + prose('mdna', 6, 140) + \
         ['Report of Independent Registered Public Accounting Firm'] + prose('generic', 3, 150) + \
         ['Consolidated Statements of Income', '(in millions)', '2025', '2024'] + \
         [f'{label}\n{random.randint(100, 900):,}\n{random.randint(100, 900):,}' for label in
          ('Net sales', 'Cost of sales', 'Gross profit', 'Operating income', 'Net income', 'Taxes', 'Other', 'EPS', 'Shares')]
    ex_text = '\n'.join(ex)
    exp = std_expect(text, ('business', 'risk_factors', 'market_risk'))
    exp['mdna'] = ('D2', "Management’s Discussion and Analysis", 1, 'Report of Independent Registered Public '
                   'Accounting Firm', 1)
    return text, [(ex_text, 'EX-13')], exp


@case('running page header "Management\'s Discussion and Analysis (continued)" and bare "PART II" / "Item 7" labels')
def c_running_headers():
    parts = base()
    text = join(parts)
    lines = text.split('\n')
    out, words, page = [], 0, 1
    current = None
    for line in lines:
        if line.startswith('Item '):
            current = line
        out.append(line)
        words += len(line.split())
        if words >= 1500:
            out.append(f'Acme Widgets Corporation | 2025 Form 10-K | {page}')
            page += 1
            if current == H['7']:
                out += ['PART II', 'Item 7', "Management's Discussion and Analysis (continued)"]
            words = 0
    text = '\n'.join(out)
    return text, [], std_expect(text)


@case('a paragraph inside Business opens with "Item 7, Management\'s Discussion and Analysis ..., of this report"')
def c_inline_item7():
    parts = base()
    parts['1'].insert(12, "Item 7, Management's Discussion and Analysis of Financial Condition and Results of Operations, "
                          "of this Annual Report includes further information about the performance of each of our segments.")
    text = paginate(join(parts))
    return text, [], std_expect(text)


@case('a paragraph inside Business opens with "Item 1A. Risk Factors describes ..."')
def c_inline_item1a():
    parts = base()
    parts['1'].insert(14, 'Item 1A. Risk Factors describes the principal risks that could affect the demand for our products '
                          'and services.')
    text = paginate(join(parts))
    return text, [], std_expect(text)


@case('a reference list inside Business repeats the exact Item 7 heading on its own line')
def c_reference_list():
    parts = base()
    parts['1'][14:14] = ['For more information about our segments, see:', H['7'], 'Note 9. Segment Information']
    text = paginate(join(parts))
    return text, [], std_expect(text)


@case('item heading split over two lines in capitals ("ITEM 7." / title)')
def c_split_heading():
    parts = base()
    parts['7'][0:1] = ['ITEM 7.', "MANAGEMENT'S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION AND RESULTS OF OPERATIONS"]
    parts['1A'][0:1] = ['ITEM 1A.', 'RISK FACTORS']
    text = paginate(join(parts))
    exp = std_expect(text)
    exp['mdna'] = ('D1', 'ITEM 7.', 1, H['7A'], 2)
    exp['business'] = ('D1', 'Item 1. Business', 2, 'ITEM 1A.', 1)
    exp['risk_factors'] = ('D1', 'ITEM 1A.', 1, H['1B'], 2)
    return text, [], exp


@case('body uses titles without item labels; only the contents has the items')
def c_no_labels():
    parts = base()
    for key in ('1', '1A', '7', '7A', '8', '1B', '1C', '2', '3', '4', '5', '6', '9', '9A', '9B', '9C', '10', '11', '12',
                '13', '14', '15', '16'):
        if parts[key]:
            parts[key][0] = re.sub(r'^Item \w+\. ', '', parts[key][0])
    text = paginate(join(parts))
    exp = {'business': ('D1', 'Business', 1, 'Risk Factors', 1),
           'risk_factors': ('D1', 'Risk Factors', 1, 'Unresolved Staff Comments', 1),
           'mdna': ('D1', "Management's Discussion and Analysis of Financial Condition and Results of Operations", 1,
                    'Quantitative and Qualitative Disclosures About Market Risk', 1),
           'market_risk': ('D1', 'Quantitative and Qualitative Disclosures About Market Risk', 1,
                           'Financial Statements and Supplementary Data', 1)}
    return text, [], exp


@case('Item 8 points to F-pages after Item 15; MD&A has a prose subsection "Consolidated Statements of Income"')
def c_fpages():
    parts = base()
    statements = parts['8'][1:]
    parts['8'] = [H['8'], 'The financial statements required by this item are included beginning on page F-1 of this report.']
    parts['7'][8:8] = ['Consolidated Statements of Income'] + prose('mdna', 2, 140)
    parts['sig'] = parts['sig'] + ['INDEX TO CONSOLIDATED FINANCIAL STATEMENTS'] + statements
    text = paginate(join(parts))
    return text, [], std_expect(text)


@case('Item 7A points to a "Market Risk" section inside Item 7')
def c_7a_pointer():
    parts = base()
    parts['7'] += ['Market Risk'] + prose('market', 3, 120) + ['Recently Issued Accounting Standards'] + prose('mdna', 1, 100)
    parts['7A'] = [H['7A'], 'The information required by this item is included in Item 7 under the heading “Market '
                            'Risk” and is incorporated herein by reference.']
    text = paginate(join(parts))
    exp = std_expect(text, ('business', 'risk_factors'))
    exp['mdna'] = ('D1', H['7'], 2, H['7A'], 2)
    exp['market_risk'] = ('D1', 'Market Risk', 1, 'Recently Issued Accounting Standards', 1)
    return text, [], exp


@case('headings in capitals with em dashes ("ITEM 1A — RISK FACTORS")')
def c_caps_dash():
    parts = base()
    for key in ('1', '1A', '1B', '7', '7A', '8'):
        parts[key][0] = re.sub(r'^Item (\w+)\. ', lambda m: f'ITEM {m.group(1)} — ', parts[key][0]).upper()
    text = paginate(join(parts))
    exp = {'business': ('D1', parts['1'][0], 1, parts['1A'][0], 1),
           'risk_factors': ('D1', parts['1A'][0], 1, parts['1B'][0], 1),
           'mdna': ('D1', parts['7'][0], 1, parts['7A'][0], 1), 'market_risk': ('D1', parts['7A'][0], 1, parts['8'][0], 1)}
    return text, [], exp


@case('very long MD&A (about 110,000 words) and a very short Business (90 words)')
def c_long_short():
    parts = base()
    parts['1'] = [H['1']] + prose('business', 1, 88)
    parts['7'] = [H['7'], 'Overview'] + prose('mdna', 780, 140)
    text = paginate(join(parts))
    return text, [], std_expect(text)


@case('footer carries the item name ("Item 7 | Management\'s Discussion and Analysis | 35")')
def c_item_footer():
    parts = base()
    text = join(parts)
    out, words, page, current = [], 0, 1, 'Cover'
    for line in text.split('\n'):
        match = re.match(r'^Item (\w+)\. (.*)$', line)
        if match and not line.isdigit():
            current = f'Item {match.group(1)} | {match.group(2)[:40]}'
        out.append(line)
        words += len(line.split())
        if words >= 1500:
            out.append(f'{current} | {page}')
            page += 1
            words = 0
    text = '\n'.join(out)
    return text, [], std_expect(text)


@case('a sentence line "Item 7. Management\'s Discussion ... contains forward-looking statements" inside Risk Factors')
def c_fls_line():
    parts = base()
    parts['1A'].insert(20, "Item 7. Management's Discussion and Analysis of Financial Condition and Results of Operations "
                           "contains forward-looking statements that involve risks and uncertainties.")
    text = paginate(join(parts))
    return text, [], std_expect(text)


@case('Business has its own "Glossary" and "Executive Officers of the Registrant" at its end')
def c_business_tail():
    parts = base()
    parts['1'] += ['Information About Our Executive Officers'] + prose('generic', 2, 80) + ['Available Information'] + \
        prose('generic', 1, 60)
    text = paginate(join(parts))
    return text, [], std_expect(text)


@case('Item 1A starts on a page whose running header repeats "Risk Factors" atop each page')
def c_rf_header():
    parts = base()
    text = join(parts)
    out, words, page, inside = [], 0, 1, False
    for line in text.split('\n'):
        if line == H['1A']:
            inside = True
        if line == H['1B']:
            inside = False
        out.append(line)
        words += len(line.split())
        if words >= 1500:
            out.append(str(page))
            page += 1
            if inside:
                out.append('Risk Factors')
            words = 0
    text = '\n'.join(out)
    return text, [], std_expect(text)


# --- 20-F ---------------------------------------------------------------------

@case('20-F with Item 3.D Risk Factors and Items 4, 5', form='20-F')
def c_20f():
    lines = ['FORM 20-F', 'Acme N.V.', 'TABLE OF CONTENTS', 'PART I',
             'Item 1. Identity of Directors, Senior Management and Advisers', '4', 'Item 2. Offer Statistics and Expected '
             'Timetable', '4', 'Item 3. Key Information', '4', 'Item 4. Information on the Company', '20',
             'Item 4A. Unresolved Staff Comments', '30', 'Item 5. Operating and Financial Review and Prospects', '30',
             'Item 6. Directors, Senior Management and Employees', '50', 'Item 7. Major Shareholders and Related Party '
             'Transactions', '60', 'Item 8. Financial Information', '62']
    body = ['PART I', 'Item 1. Identity of Directors, Senior Management and Advisers', 'Not applicable.',
            'Item 2. Offer Statistics and Expected Timetable', 'Not applicable.', 'Item 3. Key Information',
            'A. [Reserved]', 'B. Capitalization and Indebtedness', 'Not applicable.', 'C. Reasons for the Offer and Use of '
            'Proceeds', 'Not applicable.', 'D. Risk Factors'] + prose('risk', 30, 130) + \
        ['Item 4. Information on the Company', 'A. History and Development of the Company'] + prose('business', 20, 140) + \
        ['Item 4A. Unresolved Staff Comments', 'None.', 'Item 5. Operating and Financial Review and Prospects',
         'A. Operating Results'] + prose('mdna', 20, 140) + ['Item 6. Directors, Senior Management and Employees',
                                                             'A. Directors and Senior Management'] + \
        prose('comp', 10, 120) + ['B. Compensation'] + prose('comp', 6, 120) + \
        ['Item 7. Major Shareholders and Related Party Transactions', 'A. Major Shareholders'] + \
        ['The following table sets forth the beneficial ownership of our shares by holders of more than 5%.',
         'Name', 'Shares', 'Percent', 'Capital Group', '12,345,678', '8.1%', 'BlackRock', '10,111,222', '6.5%',
         'Vanguard', '9,000,111', '5.2%'] + prose('generic', 2, 80) + ['Item 8. Financial Information'] + \
        prose('generic', 3, 100) + ['Item 9. The Offer and Listing'] + prose('generic', 2, 80) + \
        ['Item 10. Additional Information'] + prose('generic', 3, 80) + \
        ['Item 11. Quantitative and Qualitative Disclosures About Market Risk'] + prose('market', 3, 120) + \
        ['Item 12. Description of Securities Other Than Equity Securities', 'Not applicable.',
         'Item 18. Financial Statements'] + statements_and_notes() + ['Item 19. Exhibits'] + prose('generic', 1, 60)
    text = paginate('\n'.join(lines + body), footer='Acme N.V. Annual Report on Form 20-F {n}')
    exp = {'risk_factors': ('D1', 'Item 3. Key Information', 2, 'Item 4. Information on the Company', 2),
           'business': ('D1', 'Item 4. Information on the Company', 2, 'Item 4A. Unresolved Staff Comments', 2),
           'mdna': ('D1', 'Item 5. Operating and Financial Review and Prospects', 2,
                    'Item 6. Directors, Senior Management and Employees', 2),
           'market_risk': ('D1', 'Item 11. Quantitative and Qualitative Disclosures About Market Risk', 1,
                           'Item 12. Description of Securities Other Than Equity Securities', 1)}
    return text, [], exp


# --- proxy ----------------------------------------------------------------------

def proxy_base(cdna=True):
    lines = ['NOTICE OF 2026 ANNUAL MEETING OF SHAREHOLDERS AND PROXY STATEMENT', 'Acme Widgets Corporation',
             'TABLE OF CONTENTS', 'Proxy Summary', '1', 'Proposal 1: Election of Directors', '5',
             'Corporate Governance', '15', 'Director Compensation', '22']
    if cdna:
        lines += ['Compensation Discussion and Analysis', '25', 'Compensation Committee Report', '45']
    lines += ['Executive Compensation Tables', '46', 'Summary Compensation Table', '46',
              'Security Ownership of Certain Beneficial Owners and Management', '60',
              'Delinquent Section 16(a) Reports', '62', 'Questions and Answers About the Annual Meeting', '63']
    lines += ['Proxy Summary'] + prose('generic', 4, 100)
    lines += ['Board Snapshot', 'Average tenure', '7.4 years', 'Average age', '61 years']
    lines += ['Proposal 1: Election of Directors'] + prose('generic', 3, 100)
    for name, year in (('Jane Doe', 2015), ('John Roe', 2019), ('Ann Smith', 2021)):
        lines += [f'{name.upper()}, AGE 6{year % 10}', f'Director since {year}'] + prose('generic', 1, 80)
    lines += ['Corporate Governance'] + prose('generic', 6, 120) + ['Director Compensation'] + prose('comp', 2, 100)
    if cdna:
        lines += ['Compensation Discussion and Analysis', 'Executive Summary'] + prose('comp', 4, 120)
        lines += ['Pay Mix'] + ['The target pay mix of our CEO was 10% base salary, 20% annual incentive and 70% long-term '
                                'equity, and for other named executive officers 20% salary, 20% bonus and 60% equity.'] + \
            prose('comp', 2, 120)
        lines += ['Annual Incentive Plan'] + ['Our annual incentive plan measures revenue (50% weight) and operating income '
                                              '(50% weight) against threshold, target and maximum goals set by the '
                                              'committee for 2025.'] + prose('comp', 3, 120)
        lines += ['Long-Term Incentive Awards'] + ['Long-term incentive awards were 60% performance share units vesting on '
                                                   'relative TSR and return on capital measures over three years, and 40% '
                                                   'restricted stock units vesting ratably.'] + prose('comp', 3, 120)
        lines += ['Peer Group'] + prose('comp', 2, 100)
        lines += ['Compensation Committee Report'] + prose('generic', 1, 70)
    lines += ['Executive Compensation Tables', 'Summary Compensation Table',
              'The following table sets forth the compensation of our named executive officers.',
              'Name and Principal Position', 'Year', 'Salary ($)', 'Bonus ($)', 'Stock Awards ($)', 'Total ($)']
    for name in ('Jane Doe, Chief Executive Officer', 'John Roe, Chief Financial Officer', 'Ann Smith, General Counsel'):
        lines += [name, '2025', f'{random.randint(500, 999):,},000', '—', f'{random.randint(1, 9):,},{random.randint(100, 999)},000',
                  f'{random.randint(1, 9):,},{random.randint(100, 999)},000']
    lines += ['Grants of Plan-Based Awards', 'The following table shows grants made in 2025; estimated future payouts at '
              'threshold, target and maximum are set out below.'] + prose('comp', 2, 80)
    lines += ['Security Ownership of Certain Beneficial Owners and Management',
              'The following table shows beneficial ownership of our common stock as of March 1, 2026.',
              'Name of Beneficial Owner', 'Shares', 'Percent', 'The Vanguard Group', '12,345,678', '9.1%', 'BlackRock, Inc.',
              '10,234,567', '7.5%', 'Jane Doe', '1,234,567', '*', 'John Roe', '234,567', '*',
              'All directors and executive officers as a group (12 persons)', '2,345,678', '1.7%',
              '* Less than 1%.', 'Delinquent Section 16(a) Reports'] + prose('generic', 1, 60)
    lines += ['Questions and Answers About the Annual Meeting', 'Who can vote at the meeting?'] + prose('generic', 2, 80)
    return lines


@case('proxy: standard, with contents, nominee "Director since" lines, ages beside tenure', kind='proxy')
def p_standard():
    text = paginate('\n'.join(proxy_base()), footer='Acme Widgets Corporation 2026 Proxy Statement {n}')
    exp = {'compensation_discussion': ('D1', 'Compensation Discussion and Analysis', 2, 'Compensation Committee Report', 2),
           'summary_compensation_table': ('D1', 'Summary Compensation Table', 2, 'Grants of Plan-Based Awards', 1),
           'beneficial_ownership': ('D1', 'Security Ownership of Certain Beneficial Owners and Management', 2,
                                    'Delinquent Section 16(a) Reports', 2),
           'pay_mix': ('D1', 'Pay Mix', 1, 'Annual Incentive Plan', 1),
           'annual_incentive': ('D1', 'Annual Incentive Plan', 1, 'Long-Term Incentive Awards', 1),
           'long_term_incentive': ('D1', 'Long-Term Incentive Awards', 1, 'Peer Group', 1)}
    return text, [], exp


@case('proxy: smaller reporting company with no CD&A (Executive Compensation, SCT only)', kind='proxy')
def p_src():
    text = paginate('\n'.join(proxy_base(cdna=False)), footer='Acme Widgets Corporation 2026 Proxy Statement {n}')
    exp = {'compensation_discussion': None, 'pay_mix': None, 'annual_incentive': None, 'long_term_incentive': None,
           'summary_compensation_table': ('D1', 'Summary Compensation Table', 2, 'Grants of Plan-Based Awards', 1),
           'beneficial_ownership': ('D1', 'Security Ownership of Certain Beneficial Owners and Management', 2,
                                    'Delinquent Section 16(a) Reports', 2)}
    return text, [], exp


@case('proxy: CD&A title repeated atop every page and prose mention "see the Summary Compensation Table"', kind='proxy')
def p_running():
    lines = proxy_base()
    out, words, page, inside = [], 0, 1, False
    for line in lines:
        if line == 'Compensation Discussion and Analysis' and out and out[-1] != '25':
            inside = True
        if line == 'Compensation Committee Report' and inside:
            inside = False
        out.append(line)
        words += len(line.split())
        if words >= 400:
            out.append(f'Acme Widgets Corporation 2026 Proxy Statement {page}')
            page += 1
            if inside:
                out.append('Compensation Discussion and Analysis')
            words = 0
    index = out.index('Peer Group')
    out.insert(index + 1, 'Amounts actually paid are shown in the Summary Compensation Table below, which reports salary, '
                          'bonus and stock awards for each named executive officer.')
    text = '\n'.join(out)
    exp = {'compensation_discussion': ('D1', 'Compensation Discussion and Analysis', 2, 'Compensation Committee Report', 2),
           'summary_compensation_table': ('D1', 'Summary Compensation Table', 2, 'Grants of Plan-Based Awards', 1),
           'beneficial_ownership': ('D1', 'Security Ownership of Certain Beneficial Owners and Management', 2,
                                    'Delinquent Section 16(a) Reports', 2)}
    return text, [], exp


@case('proxy: tenure only as a target ("seeks an average tenure of 10 years or less") and ages', kind='proxy')
def p_tenure_target():
    lines = proxy_base()
    index = lines.index('Board Snapshot')
    lines[index:index + 5] = ['Board Refreshment', 'The board seeks to maintain an average tenure of 10 years or less for '
                              'its independent directors, and the average age of our nominees is 61 years.']
    text = paginate('\n'.join(lines), footer='Acme Widgets Corporation 2026 Proxy Statement {n}')
    return text, [], {'board_tenure': None}


@case('proxy: tenure in a sentence', kind='proxy')
def p_tenure_sentence():
    lines = proxy_base()
    index = lines.index('Board Snapshot')
    lines[index:index + 5] = ['Board Refreshment', 'Our director nominees have an average tenure of 6.3 years, and four '
                              'of them joined the board in the last five years.']
    text = paginate('\n'.join(lines), footer='Acme Widgets Corporation 2026 Proxy Statement {n}')
    exp = {'board_tenure': ('D1', 'Our director nominees have an average tenure of 6.3 years, and four of them joined the '
                            'board in the last five years.', 1, 'Proposal 1: Election of Directors', 2)}
    return text, [], exp


# --- round 2: patterns seen live on off-panel filers ------------------------------

def run_quarterly(text):
    collector = D._Collector(NoNet(), (), {'peer': {}, 'earlier': {}}, 4, 3)
    doc = {'doc_id': 'D1', 'role': 'quarterly_report', 'ticker': 'ACME', 'issuer': 'Acme', 'form': '10-Q', 'exhibit': None,
           'sections': [], 'words': len(text.split()), '_profile': {'kind': 'bank'}}
    collector.documents.append(doc)
    collector.texts['D1'] = text
    collector.quarterly_mdna(doc, text)
    return collector


@case('a Business paragraph opens with Part II, Item 7, “Management’s Discussion ...” of this Form 10-K')
def c_part_item7_quoted():
    parts = base()
    parts['1'].insert(12, "Part II, Item 7, “Management’s Discussion and Analysis of Financial Condition and Results of "
                          "Operations” of this Form 10-K describes the results of each of our segments in more detail.")
    text = paginate(join(parts))
    return text, [], std_expect(text, ('business',))


@case('a wrapped table header inside the MD&A reads "Other" / "items4" (footnote 4)')
def c_items_footnote():
    parts = base()
    table = ['Reconciliation of non-GAAP measures', '(in millions)', 'Reported', 'Restructuring', 'Other', 'items4', 'Core',
             'Operating income', '4,512', '210', '95', '4,817', 'Net income', '3,101', '160', '70', '3,331']
    parts['7'][12:12] = table
    text = paginate(join(parts))
    return text, [], std_expect(text, ('mdna',))


@case('20-F: the same "items4" table header inside Item 5', form='20-F')
def c_items_footnote_20f():
    text, ex, exp = c_20f()
    lines = text.split('\n')
    at = lines.index('A. Operating Results') + 6
    lines[at:at] = ['Reconciliation to core results', 'IFRS', 'Amortization', 'Other', 'items4', 'Core', 'Operating income',
                    '9,100', '1,200', '300', '10,600']
    text = '\n'.join(lines)
    return text, [], {'mdna': exp['mdna']}


def quarterly_text(mdna_first=True, title="Item 2. Management's Discussion and Analysis of Financial Condition and Results of "
                                        "Operations"):
    mdna = [title, 'Introduction'] + prose('mdna', 30, 140)
    statements = ['Item 1. Financial Statements'] + statements_and_notes() + prose('note', 40, 140)
    tail = ['Item 3. Quantitative and Qualitative Disclosures About Market Risk', 'See the Market Risk section of Item 2.',
            'Item 4. Controls and Procedures'] + prose('generic', 2, 100) + ['PART II. OTHER INFORMATION',
                                                                         'Item 1. Legal Proceedings', 'None.',
                                                                         'Item 1A. Risk Factors', 'None.',
                                                                         'Item 6. Exhibits'] + prose('generic', 1, 40)
    head = ['FORM 10-Q', 'Acme Bancorp', 'PART I. FINANCIAL INFORMATION']
    body = head + (mdna + statements if mdna_first else statements + mdna) + tail
    return paginate('\n'.join(body), footer='Acme Bancorp Form 10-Q {n}')


@case('10-Q with the MD&A placed before Item 1 and a longer Item 1', kind='quarterly')
def q_mdna_first():
    text = quarterly_text()
    return text, [], {'mdna': ('D1', "Item 2. Management's Discussion and Analysis of Financial Condition and Results of "
                                     "Operations", 1, 'Item 1. Financial Statements', 1)}


@case('10-Q with the MD&A first under "Items 2. and 3." and "&" in its title', kind='quarterly')
def q_mdna_first_items23():
    title = ("Items 2. and 3. Management’s Discussion & Analysis of Financial Condition & Results of Operations and "
             "Quantitative and Qualitative Disclosures about Market Risk")
    text = quarterly_text(title=title)
    return text, [], {'mdna': ('D1', title, 1, 'Item 1. Financial Statements', 1)}


@case('10-Q, control: the MD&A after Item 1', kind='quarterly')
def q_mdna_second():
    text = quarterly_text(mdna_first=False)
    return text, [], {'mdna': ('D1', "Item 2. Management's Discussion and Analysis of Financial Condition and Results of "
                                     "Operations", 1, 'Item 3. Quantitative and Qualitative Disclosures About Market Risk', 1)}


@case('Item 7A says "See Market Risk Management on page 75 in the MD&A."')
def c_7a_see_page():
    parts = base()
    parts['7'] += ['Market Risk Management'] + prose('market', 3, 120) + ['Liquidity Risk Management'] + prose('mdna', 2, 100)
    parts['7A'] = [H['7A'], 'See Market Risk Management on page 75 in the MD&A and the sections referenced therein for '
                            'Quantitative and Qualitative Disclosures about Market Risk.']
    text = paginate(join(parts))
    return text, [], {'market_risk': ('D1', 'Market Risk Management', 1, 'Liquidity Risk Management', 1)}


@case('Item 7A points to "the section entitled Other Information in the MD&A"')
def c_7a_entitled():
    parts = base()
    parts['7'] += ['Other Information', 'Hedging and Derivative Financial Instruments'] + prose('market', 3, 120) + \
        ['Recently Issued Accounting Standards'] + prose('mdna', 1, 100)
    parts['7A'] = [H['7A'], 'The information required by this item is incorporated by reference to the section entitled '
                            'Other Information in the MD&A and Note 9 to the Consolidated Financial Statements.']
    text = paginate(join(parts))
    return text, [], {'market_risk': ('D1', 'Other Information', 1, 'Recently Issued Accounting Standards', 1)}


@case('notes lettered "Note A — ..." (no numbered notes)')
def c_lettered_notes():
    parts = base()
    statements = parts['8']
    start = statements.index('Notes to Consolidated Financial Statements')
    out, letter = statements[:start + 1], 0
    for line in statements[start + 1:]:
        match = re.match(r'^Note (\d+)\. (.*)$', line)
        if match:
            out.append(f'Note {chr(65 + letter)} — {match.group(2)}')
            letter += 1
        else:
            out.append(line)
    parts['8'] = out
    text = paginate(join(parts))
    return text, [], {'debt_note': ('D1', 'Note F — Debt', 1, 'Note G — Commitments and Contingencies', 1),
                      'segment_note': ('D1', 'Note I — Segment Information', 1, H['9'], 2)}  # fix 4: the body's Item 9


@case('a bank\'s "Loans and Leases" note and a debt note titled "Financing"')
def c_bank_notes():
    parts = base()
    parts['8'] = [line.replace('Note 3. Inventories', 'Note 3. Loans and Leases').replace('Note 6. Debt', 'Note 6. Financing')
                  for line in parts['8']]
    text = paginate(join(parts))
    return text, [], {'leases_note': ('D1', 'Note 5. Leases', 1, 'Note 6. Financing', 1),
                      'debt_note': ('D1', 'Note 6. Financing', 1, 'Note 7. Commitments and Contingencies', 1)}


@case('income tax note titled "Tax Matters"')
def c_tax_matters():
    parts = base()
    parts['8'] = [line.replace('Note 8. Income Taxes', 'Note 8. Tax Matters') for line in parts['8']]
    text = paginate(join(parts))
    return text, [], {'income_tax_note': ('D1', 'Note 8. Tax Matters', 1, 'Note 9. Segment Information', 1)}


def proxy_with(replace=(), insert_after=None, insert=()):
    lines = proxy_base()
    for old, new in replace:
        lines = [new if line == old else line for line in lines]
    if insert_after:
        at = lines.index(insert_after) + 1
        lines[at:at] = list(insert)
    return lines


@case('proxy: summary compensation heading "Summary Compensation 2025"', kind='proxy')
def p_sct_year():
    lines = proxy_with(replace=[('Summary Compensation Table', 'Summary Compensation 2025')])
    lines[lines.index('Summary Compensation 2025', 20)] = 'Summary Compensation 2025'
    text = paginate('\n'.join(lines), footer='Acme Widgets Corporation 2026 Proxy Statement {n}')
    return text, [], {'summary_compensation_table': ('D1', 'Summary Compensation 2025', -1, 'Grants of Plan-Based Awards', 1)}


@case('proxy: summary compensation heading "Table 1a: 2025 Summary Compensation Table"', kind='proxy')
def p_sct_table1a():
    lines = proxy_base()
    at = max(index for index, line in enumerate(lines) if line == 'Summary Compensation Table')
    lines[at] = 'Table 1a: 2025 Summary Compensation Table'
    text = paginate('\n'.join(lines), footer='Acme Widgets Corporation 2026 Proxy Statement {n}')
    return text, [], {'summary_compensation_table': ('D1', 'Table 1a: 2025 Summary Compensation Table', 1,
                                                     'Grants of Plan-Based Awards', 1)}


@case('proxy: the table column misspelt "Name and Principle Position"', kind='proxy')
def p_sct_principle():
    lines = proxy_with(replace=[('Name and Principal Position', 'Name and Principle Position')])
    text = paginate('\n'.join(lines), footer='Acme Widgets Corporation 2026 Proxy Statement {n}')
    return text, [], {'compensation_discussion': ('D1', 'Compensation Discussion and Analysis', 2,
                                                  'Compensation Committee Report', 2),
                      'summary_compensation_table': ('D1', 'Summary Compensation Table', 2, 'Grants of Plan-Based Awards', 1)}


@case('proxy: no committee report; the CD&A runs to the tables, whose column is misspelt', kind='proxy')
def p_cdna_no_report():
    lines = proxy_with(replace=[('Name and Principal Position', 'Name and Principle Position')])
    at = max(index for index, line in enumerate(lines) if line == 'Compensation Committee Report')
    del lines[at:at + 2]
    text = paginate('\n'.join(lines), footer='Acme Widgets Corporation 2026 Proxy Statement {n}')
    return text, [], {'compensation_discussion': ('D1', 'Compensation Discussion and Analysis', 2,
                                                  'Executive Compensation Tables', 2)}


@case('proxy: ownership heading "Securities Ownership"', kind='proxy')
def p_securities_ownership():
    lines = proxy_with(replace=[('Security Ownership of Certain Beneficial Owners and Management', 'Securities Ownership')])
    text = paginate('\n'.join(lines), footer='Acme Widgets Corporation 2026 Proxy Statement {n}')
    return text, [], {'beneficial_ownership': ('D1', 'Securities Ownership', 2, 'Delinquent Section 16(a) Reports', 2)}


@case('proxy: percentages in a "Percent of Class (%)" column without % signs', kind='proxy')
def p_percent_column():
    lines = proxy_base()
    lines = [line[:-1] if re.fullmatch(r'\d+\.\d%', line) else line for line in lines]
    lines = ['Percent of Class (%)' if line == 'Percent' else line for line in lines]
    text = paginate('\n'.join(lines), footer='Acme Widgets Corporation 2026 Proxy Statement {n}')
    return text, [], {'beneficial_ownership': ('D1', 'Security Ownership of Certain Beneficial Owners and Management', 2,
                                               'Delinquent Section 16(a) Reports', 2)}


@case('proxy: board tenure "with tenure of director nominees averaging 7.5 years"', kind='proxy')
def p_tenure_averaging():
    lines = proxy_base()
    at = lines.index('Board Snapshot')
    lines[at:at + 5] = ['Board Highlights', 'Balance of new and experienced directors, with tenure of director nominees '
                        'averaging 7.5 years.']
    text = paginate('\n'.join(lines), footer='Acme Widgets Corporation 2026 Proxy Statement {n}')
    return text, [], {'board_tenure': ('D1', 'Balance of new and experienced directors, with tenure of director nominees '
                                             'averaging 7.5 years.', 1, 'Proposal 1: Election of Directors', 2)}


@case('proxy: only a CEO-tenure benchmark in a shareholder proposal ("average CEO tenure is 7.5 years")', kind='proxy')
def p_ceo_tenure():
    lines = proxy_base()
    at = lines.index('Board Snapshot')
    del lines[at:at + 5]
    lines[-3:-3] = ['Proposal 4: Shareholder Proposal Requesting an Independent Board Chair',
                    'The Board believes a fixed policy is unwise. Among S&P 500 companies, the average CEO tenure is 7.5 years, '
                    'and our structure has served shareholders well.']
    text = paginate('\n'.join(lines), footer='Acme Widgets Corporation 2026 Proxy Statement {n}')
    return text, [], {'board_tenure': None}


@case('proxy: annual bonus headed "STAR Annual Bonus", LTI "2025 Annual Long-Term Incentive Award Program"', kind='proxy')
def p_prefixed_topics():
    lines = proxy_with(replace=[('Annual Incentive Plan', 'STAR Annual Bonus'),
                                ('Long-Term Incentive Awards', '2025 Annual Long-Term Incentive Award Program')])
    text = paginate('\n'.join(lines), footer='Acme Widgets Corporation 2026 Proxy Statement {n}')
    return text, [], {'annual_incentive': ('D1', 'STAR Annual Bonus', 1, '2025 Annual Long-Term Incentive Award Program', 1),
                      'long_term_incentive': ('D1', '2025 Annual Long-Term Incentive Award Program', 1, 'Peer Group', 1)}


@case('proxy: the 5% holders\' table after "Delinquent Section 16(a) Reports"', kind='proxy')
def p_split_ownership():
    lines = proxy_base()
    start = lines.index('Name of Beneficial Owner')
    five = lines[start + 3:start + 9]
    del lines[start + 3:start + 9]
    at = len(lines) - 1 - lines[::-1].index('Delinquent Section 16(a) Reports') + 2  # fix 4: the body's heading
    lines[at:at] = ['Stock Ownership of Certain Beneficial Owners', 'The following table shows holders of more than 5% of '
                    'our common stock.', 'Name', 'Shares', 'Percent'] + five
    text = paginate('\n'.join(lines), footer='Acme Widgets Corporation 2026 Proxy Statement {n}')
    return text, [], {'beneficial_ownership': ('D1', 'Security Ownership of Certain Beneficial Owners and Management', 2,
                                               'Questions and Answers About the Annual Meeting', 2)}




def run_all(names=None):
    """[{case, key, verdict, detail}] of every case (or of the cases whose names contain one of ``names``)."""
    random.seed(7)
    results = []
    for name, form, kind, fn in CASES:
        if names and not any(part in name for part in names):
            continue
        text, exhibits, expect = fn()
        texts = {'D1': text}
        for number, (body, _) in enumerate(exhibits, 2):
            texts[f'D{number}'] = body
        if kind == 'proxy':
            collector = run_proxy(text)
        elif kind == 'quarterly':
            collector = run_quarterly(text)
        else:
            collector = run_annual(text, form, exhibits)
        for key, value in expect.items():
            verdict, detail = judge(collector, texts, key, value)
            results.append({'case': name, 'key': key, 'verdict': verdict, 'detail': detail})
    return results
