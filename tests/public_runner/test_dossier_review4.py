"""Dossier fix 4: the filing's own structure first, two signals per boundary, a stated gap when they disagree.

Each test names the mechanism and the filing that showed the class in review 4 (or the hold-out set). No network.
"""
from pathlib import Path
import sys
import unittest

from investmentideas import dossier as D
from investmentideas import filing_structure as F
from investmentideas.research import _heading_lines, html_to_text

REPO = Path(__file__).resolve().parents[2]


def prose(words, seed='the company reports results of operations and liquidity for the year'):
    base = seed.split()
    out = (base * (words // len(base) + 1))[:words]
    out[0] = out[0].capitalize()
    return ' '.join(out) + '.'


def page(number):
    return f'<p>{number}</p><div style="page-break-after: always"></div>'


def ten_k_html(items, contents=True, extra_body=''):
    """A small 10-K: a linked table of contents and the items in the body, each under its anchor."""
    rows = ''.join(f'<tr><td><a href="#i{key}">Item {key}.</a></td><td><a href="#i{key}">{title}</a></td>'
                   f'<td>{number}</td></tr>' for number, (key, title, _) in enumerate(items, 3))
    toc = f'<table>{rows}</table>' if contents else ''
    body = ''.join(f'<div id="i{key}"><p><b>Item {key}. {title}</b></p></div>{text}{page(number)}'
                   for number, (key, title, text) in enumerate(items, 3))
    return f'<html><body><p>FORM 10-K</p><p>TABLE OF CONTENTS</p>{toc}{page(2)}{body}{extra_body}</body></html>'


STANDARD = [('1', 'Business', '<p>' + prose(300, 'we sell products and services to customers in our segments') + '</p>'),
            ('1A', 'Risk Factors', '<p>' + prose(300, 'these risks could adversely affect our business') + '</p>'),
            ('2', 'Properties', '<p>' + prose(60, 'we own plants and offices') + '</p>'),
            ('7', "Management's Discussion and Analysis of Financial Condition and Results of Operations",
             '<p>' + prose(400) + '</p>'),
            ('7A', 'Quantitative and Qualitative Disclosures About Market Risk',
             '<p>' + prose(80, 'we are exposed to interest rate and foreign currency risk') + '</p>'),
            ('8', 'Financial Statements and Supplementary Data', '<p>' + prose(200, 'the statements follow') + '</p>')]


def structured(html):
    text, structure = D.clean_document(html, structure=True)[0::2]
    F.register(text, structure)
    return text, structure


class StructureTests(unittest.TestCase):
    """The structured parser: the same text as html_to_text, and the structure it loses."""

    def test_text_is_exactly_html_to_text(self):
        html = ten_k_html(STANDARD) + '<p>a&nbsp;b ​c <a name="x"></a>d</p>'
        text, structure = F.parse(html)
        self.assertEqual(text, html_to_text(html))
        fixture = REPO / 'tests' / 'public_runner' / 'fixtures' / 'dossier_wmt_10k_2026_trimmed.html'
        raw = fixture.read_text(encoding='utf-8')
        self.assertEqual(F.parse(raw)[0], html_to_text(raw))

    def test_anchors_and_contents_links(self):
        text, structure = F.parse(ten_k_html(STANDARD))
        groups = structure.contents_links()
        self.assertEqual(len(groups), 1)
        target = structure.anchors['i7']
        self.assertTrue(text[target:].startswith("Item 7. Management's Discussion"))

    def test_data_table_cell_is_never_a_heading_but_its_caption_row_is(self):
        """Novartis's column header "Other" / "items4" (footnote 4) is a cell; Lifeway's table title is a caption."""
        html = ('<table><tr><td colspan="3"><b>Summary Compensation Table</b></td></tr>'
                '<tr><td>Name and Principal Position</td><td>Year</td><td>Salary</td></tr>'
                '<tr><td>Jane Roe</td><td>2025</td><td>500,000</td></tr><tr><td>John Doe</td><td>2025</td><td>400,000</td></tr>'
                '</table><table><tr><td>Other</td><td>2025</td></tr><tr><td><div>items4</div></td><td>1,234</td></tr>'
                '<tr><td>Total</td><td>5,678</td></tr></table>')
        text, structure = F.parse(html)
        self.assertFalse(structure.never_heading(text.index('Summary Compensation Table')))
        self.assertTrue(structure.never_heading(text.index('items4')))
        self.assertTrue(structure.never_heading(text.index('Jane Roe')))

    def test_thousands_are_figures_not_page_numbers(self):
        html = ('<table>' + ''.join(f'<tr><td>Officer {n}</td><td>{n},234,567</td></tr>' for n in range(1, 6)) + '</table>')
        text, structure = F.parse(html)
        self.assertEqual(structure.cell_kind(text.index('Officer 1')), 'data')


class ItemLocationTests(unittest.TestCase):
    """Items by their contents anchors and headings; out of order; a false heading never ends an item."""

    def test_anchor_and_heading_agree(self):
        text, _ = structured(ten_k_html(STANDARD))
        found = D.anchored_items(text, '10-K')
        start, _, line, end, verified, _ = found[(None if False else 'II', '7')] if ('II', '7') in found else found[('I', '7')]
        self.assertTrue(line.startswith('Item 7.'))
        self.assertTrue(verified)
        self.assertTrue(text[end:].startswith('Item 7A.'))

    def test_table_header_items4_does_not_cut_the_item(self):
        """Novartis (B1): a reconciliation table's wrapped column header "Other" / "items4" inside Item 5."""
        table = ('<table><tr><td>Other</td><td>2025</td><td>2024</td></tr><tr><td><div>items4</div></td>'
                 '<td>1,234</td><td>1,100</td></tr><tr><td>Total</td><td>5,678</td><td>5,000</td></tr></table>')
        items = [('1', 'Business', STANDARD[0][2]), ('1A', 'Risk Factors', STANDARD[1][2]),
                 ('7', STANDARD[3][1], '<p>' + prose(200) + '</p>' + table + '<p>' + prose(300, 'liquidity and capital resources remained strong') + '</p>'),
                 ('7A', STANDARD[4][1], STANDARD[4][2]), ('8', STANDARD[5][1], STANDARD[5][2])]
        text, _ = structured(ten_k_html(items))
        keyed = D._Collector(None, (), {}, 0, 0).split_annual({'form': '10-K', 'doc_id': 'D1'}, text)
        start, end, _, _ = keyed['mdna']
        self.assertIn('liquidity and capital resources remained strong', text[start:end])
        self.assertTrue(text[end:end + 40].startswith('Item 7A') or 'Item 7A' in text[end:end + 120])

    def test_lower_case_glued_label_is_no_item_heading(self):
        self.assertIsNone(D._item_heading('items4', '20-F', ['Core results']))
        self.assertIsNotNone(D._item_heading('Item 4. Information on the Company', '20-F'))

    def test_prose_that_opens_with_an_item_reference_is_no_heading(self):
        """Adversarial cases 10, 11, 20 and 29."""
        for line in ('Item 1A. Risk Factors describes the principal risks we face in our business today',
                     'Part II, Item 7, “Management’s Discussion and Analysis” of this Form 10-K describes our results',
                     "Item 7. Management's Discussion and Analysis contains forward-looking statements about us"):
            self.assertIsNone(D._item_heading(line, '10-K'), line)

    def test_bare_label_needs_its_title_next(self):
        self.assertIsNone(D._item_heading('Item 1', '10-K', ['Forward-looking statements', prose(30)]))
        self.assertIsNotNone(D._item_heading('ITEM 7.', '10-K', ["MANAGEMENT'S DISCUSSION AND ANALYSIS", prose(30)]))

    def test_label_split_from_its_number(self):
        """George Risk: "Item" / "1 Business"."""
        body = '\n'.join(['Item', '1 Business', prose(300, 'we sell security products'), 'Item', '2 Properties', prose(80),
                          'Item', "7 Management's Discussion and Analysis", prose(300), 'Item', '8 Financial Statements',
                          prose(100)])
        items = {candidate['item'] for candidate in D.item_heading_candidates(body, '10-K')}
        self.assertTrue({'1', '2', '7', '8'} <= items)

    def test_quarterly_mdna_before_item_1(self):
        """Northern Trust and KeyCorp (M2): "Items 2. and 3. Management's Discussion & Analysis ..." before Item 1."""
        body = '\n'.join(['PART I - FINANCIAL INFORMATION',
                          "Items 2. and 3. Management's Discussion & Analysis of Financial Condition & Results of Operations",
                          prose(400), 'Item 1. Financial Statements', prose(2000, 'balance sheet amounts'),
                          'Item 4. Controls and Procedures', prose(60), 'PART II - OTHER INFORMATION',
                          'Item 1. Legal Proceedings', prose(50)])
        collector = D._Collector(None, (), {}, 0, 0)
        doc = {'doc_id': 'D1', 'role': 'quarterly_report', 'ticker': 'AA', 'form': '10-Q', 'sections': [], 'words': 3000}
        collector.documents.append(doc)
        collector.texts['D1'] = body
        collector.quarterly_mdna(doc, body)
        mdna = [section for section in doc['sections'] if section['key'] == 'mdna']
        self.assertEqual(len(mdna), 1, collector.gaps)
        self.assertTrue(mdna[0]['text'].startswith('Items 2. and 3.'))
        self.assertNotIn('balance sheet amounts', mdna[0]['text'])

    def test_disagreeing_anchor_is_a_gap(self):
        """An item whose contents link lands on its heading but whose end no anchor or heading confirms is a gap."""
        reason = D._reconcile_item('Item 7. x\n' + prose(200) + '\nsomething\n' + prose(200), '10-K', '7', None,
                                   (0, 9, 'Item 7. x', 220, False, []))
        self.assertIsInstance(reason, str)


class PointerTests(unittest.TestCase):
    """Cross-references: the opening paragraph, any capitalized title a heading has, nested MD&A titles."""

    def test_capital_phrases_are_loose_titles(self):
        for sentence, title in (('See Market Risk Management on page 75 in the MD&A.', 'Market Risk Management'),
                                ('The information required by this item is incorporated by reference to the section '
                                 'entitled Other Information in the MD&A and Note 9.', 'Other Information'),
                                ('See Management’s Discussion - Energy Marketing and Trading and Market Risk Sensitivity.',
                                 'Energy Marketing and Trading and Market Risk Sensitivity')):
            pointer = D.pointer_reference(sentence)
            self.assertIn([title], pointer['loose_titles'], sentence)

    def test_opening_pointer_before_another_section(self):
        """Southern Company (M1): Item 7A's opening points to Item 7, and the combined MD&A follows under its title."""
        body = '\n'.join(['Item 7A. QUANTITATIVE AND QUALITATIVE DISCLOSURES ABOUT MARKET RISK',
                          'See MANAGEMENT\'S DISCUSSION AND ANALYSIS – FINANCIAL CONDITION AND LIQUIDITY – "Market Price '
                          'Risk" in Item 7 herein.', "COMBINED MANAGEMENT'S DISCUSSION AND ANALYSIS", prose(900)])
        heading_end = body.index('\n')
        found = D.opening_pointer(body, heading_end, len(body))
        self.assertIsNotNone(found)
        pointer, end = found
        self.assertIn(['Market Price Risk'], pointer['titles'])
        self.assertLessEqual(end, body.index('COMBINED'))

    def test_banner_mdna_title(self):
        """American Electric Power: the MD&A title under the registrant's banner; KeyCorp: "&" for "and"."""
        self.assertTrue(D._mdna_title("AMERICAN ELECTRIC POWER COMPANY, INC. AND SUBSIDIARY COMPANIES MANAGEMENT'S "
                                      "DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION AND RESULTS OF OPERATIONS"))
        self.assertTrue(D._mdna_title("Item 2. Management's Discussion & Analysis of Financial Condition & Results of Operations"))
        self.assertFalse(D._mdna_title("See Management's Discussion and Analysis"))


class PageListTests(unittest.TestCase):
    """A cross-reference index's page lists mapped to text through the filing's own page numbers."""

    def test_page_ranges(self):
        self.assertEqual(D._page_ranges('15 - 29,40 - 48'), [(15, 29), (40, 48)])
        self.assertEqual(D._page_ranges('19, Exhibit 8.1'), [(19, 19)])

    def test_page_parts_skip_another_items_topic(self):
        """Honeywell (B2): page 40 opens with the market-risk topic (Item 7A), then Liquidity (Item 7)."""
        pages = []
        for number in range(1, 13):
            if number == 3:
                pages.append("MANAGEMENT'S DISCUSSION AND ANALYSIS\n" + prose(120))
            elif number == 6:
                pages.append('RISK FACTORS\n' + prose(120, 'these risks may harm us'))
            elif number == 9:
                pages.append('MARKET RISKS\n' + prose(60, 'interest rate risk') + '\nLIQUIDITY AND CAPITAL RESOURCES\n' + prose(80))
            elif number == 11:
                pages.append('EXECUTIVE OFFICERS\n' + prose(80, 'our officers are'))
            else:
                pages.append(prose(150))
            pages.append(f'{number} Acme Industrial Corporation')
        text = '\n'.join(pages)
        parts = D.page_parts(text, [(3, 5), (9, 10)], listed=frozenset({D._title_key('LIQUIDITY AND CAPITAL RESOURCES')}),
                             foreign=frozenset({D._title_key('MARKET RISKS')}))
        self.assertEqual([part[3] for part in parts], ["MANAGEMENT'S DISCUSSION AND ANALYSIS", 'LIQUIDITY AND CAPITAL RESOURCES'])
        self.assertTrue(text[parts[1][2]:].lstrip().startswith('10 Acme') or 'EXECUTIVE OFFICERS' in text[parts[1][2]:parts[1][2] + 80])


class NoteTests(unittest.TestCase):
    """Note headings in the filer's own styles; the notes' own index; a loan book is no lease note."""

    def test_lettered_and_section_numbered_notes(self):
        letters = '\n'.join(['NOTES TO FINANCIAL STATEMENTS'] + [f'Note {letter} - {title}\n{prose(200)}' for letter, title in
                                                                 (('A', 'Summary of Significant Accounting Policies'),
                                                                  ('B', 'Regulatory Matters'), ('C', 'Capitalization'))])
        self.assertEqual([note['number'] for note in D.find_notes(letters, 0, len(letters))], ['A', 'B', 'C'])
        sections = '\n'.join(f'({code}) {title}\n{prose(200)}' for code, title in
                             (('A.1', 'Revenue'), ('A.2', 'Segments'), ('B.1', 'Number of Employees')))
        self.assertEqual([note['number'] for note in D.find_notes(sections, 0, len(sections))], ['A.1', 'A.2', 'B.1'])

    def test_a_run_of_bare_note_headings_is_an_index(self):
        """Novartis: its notes listed one per line under the statements, then the notes themselves."""
        index = '\n'.join(f'{n}. {title}' for n, title in enumerate(('Accounting policies', 'Acquisitions', 'Operating segment',
                                                                     'Revenues', 'Income taxes'), 1))
        notes = '\n'.join(f'{n}. {title}\n{prose(200)}' for n, title in enumerate(('Accounting policies', 'Acquisitions',
                                                                                   'Operating segment', 'Revenues',
                                                                                   'Income taxes'), 1))
        body = index + '\n' + prose(100) + '\n' + notes
        found = D.find_notes(body, 0, len(body))
        self.assertTrue(all(note['start_char'] > len(index) for note in found))
        self.assertTrue(all(D._words(body[note['start_char']:note['end_char']]) > 100 for note in found))

    def test_note_titles(self):
        topics = dict(D.NOTE_KEYS)
        self.assertTrue(D._note_matches('debt_note', topics['debt_note'], 'FINANCING'))
        self.assertTrue(D._note_matches('income_tax_note', topics['income_tax_note'], 'Tax Matters'))
        self.assertFalse(D._note_matches('leases_note', topics['leases_note'], 'LOANS AND LEASES'))
        self.assertFalse(D._note_matches('leases_note', topics['leases_note'],
                                         'Outstanding Loans and Leases and Allowance for Credit Losses'))


class ProxyTests(unittest.TestCase):
    """The annual-meeting proxy or Part III; table headings confirmed by their tables; tenure's subject."""

    def test_special_meeting_proxy(self):
        self.assertTrue(D._special_meeting_only('NOTICE OF SPECIAL MEETING OF UNITHOLDERS to approve the plan'))
        self.assertFalse(D._special_meeting_only('NOTICE OF ANNUAL MEETING and of a special meeting'))

    def test_summary_compensation_heading_variants(self):
        """Huntington and NextEra (M3)."""
        for line in ('Summary Compensation 2025', 'Table 1a: 2025 Summary Compensation Table'):
            self.assertTrue(D._SCT_HEAD.match(line), line)
        self.assertTrue(D._sct_columns('Name and Principle Position Year Salary Total'))
        self.assertTrue(D._sct_columns('Name Year Salary ($) Bonus ($) Stock Awards ($) Total ($)'))

    def test_tenure_needs_the_board_as_its_subject(self):
        """Bank of America (M11): a CEO benchmark in a shareholder proposal is no board tenure; NextEra's "averaging"."""
        text = 'Among S&P 500 companies, the average CEO tenure is 7.5 years according to one survey of large companies.'
        self.assertIsNone(D.tenure_statement(text, list(_heading_lines(text))))
        text = 'Balance of new and experienced directors, with tenure of director nominees averaging 7.5 years overall.'
        self.assertIsNotNone(D.tenure_statement(text, list(_heading_lines(text))))

    def test_tenure_figure_stacked_over_its_label(self):
        """3M: figures stacked above their labels, paired by place."""
        text = '\n'.join(['Director nominee age', 'Director nominee tenure', '60.7', '3.7', '0.9', '90%', 'Average years',
                          'Average tenure', 'Average board positions', prose(30)])
        found = D.tenure_statement(text, list(_heading_lines(text)))
        self.assertIsNotNone(found)
        self.assertIn('3.7', text[found[0]:found[1]])

    def test_percent_column_without_signs(self):
        """Con Edison (M10): "Percent of Class (%)" over bare figures."""
        body = ('Stock Ownership\nName Shares Percent of Class (%)\nBlackRock 35,000,000 10.1\nVanguard 42,000,000 12.1\n'
                'State Street 26,000,000 7.6\nAll directors and executive officers as a group 120,000 *\n')
        self.assertEqual(D.section_problems(body, 'beneficial_ownership', 0, len(body)), [])

    def test_group_row_is_no_holder_above_five_percent(self):
        self.assertFalse(D._names_five_percent('All directors and executive officers as a group (15 persons)\n1,234,567\n6.2%'))
        self.assertTrue(D._names_five_percent('The Vanguard Group\n12,345,678\n9.1%'))


class ReadingCopyTests(unittest.TestCase):
    """M13: a cut inside a table keeps its total row, and a cut block says so."""

    def test_cut_inside_a_table_keeps_the_total(self):
        lines = ['Net revenues', 'Product A 1,234 1,100', 'Product B 2,345 2,000', 'Product C 3,456 3,100',
                 'Product D 4,567 4,000', 'Total net revenues 11,602 10,200', 'The increase came from volume growth in all '
                 'four product lines during the year.']
        kept = lines[:3]
        kept_words = sum(len(line.split()) for line in kept)
        new, words, marker = D._reading_cut(list(kept), [0, 1, 2], kept_words, lines, 3, kept_words + 6)
        self.assertIsNotNone(marker)
        self.assertEqual(new[-1], 'Total net revenues 11,602 10,200')
        self.assertLessEqual(words, kept_words + 6)

    def test_cut_block_is_marked(self):
        text = 'Item 7. MD&A\n' + '\n'.join(prose(40) for _ in range(30))
        section = {'key': 'mdna', 'title': 'Item 7. MD&A', 'start_char': 0, 'end_char': len(text), 'full_end_char': len(text),
                   'words': D._words(text), 'full_words': D._words(text), 'text': text, 'located_by': 'test',
                   'bounded': False}
        dossier = {'ticker': 'AA', 'issuer': 'A Corp', 'documents': [
            {'doc_id': 'D1', 'role': 'annual_report', 'form': '10-K', 'ticker': 'AA', 'issuer': 'A Corp', 'filing_date': '2026-01-01', 'period': '2025-12-31',
             'url': 'https://www.sec.gov/x.htm', 'exhibit': None, 'sections': [section]}], 'gaps': [], 'warnings': []}
        copy = D.reading_copy(dossier, 400)
        self.assertRegex(copy['text'], r'=== end \[D1\] mdna \(cut: [\d,]+ more words in the filing\) ===')
        self.assertLessEqual(copy['words'], 400)


if __name__ == '__main__':
    unittest.main()
