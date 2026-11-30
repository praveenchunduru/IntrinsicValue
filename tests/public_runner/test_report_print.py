"""The printed report, read back from the PDF headless Chrome writes (skipped when no Chrome is found).

Two bodies are printed: a long one (the Walmart exhibits, appendix and sections, with ordinary prose between the
exhibits) and a short one (four sections, a 40-row table exhibit, peer panels with a negative value and six rows,
a bridge and a 70-row appendix table). For each: the page count is the one the layout pass planned and every exhibit
prints on its planned page; no page but a section's last is more than a fifth empty; no chart or short table is
split, and a table that flows repeats its header row on each page; no type is under 7 pt; every page is numbered and
the contents list gives each section's page; the text layer reads "profit" as typed; the Excel link is the workbook's
file name, relative, and no local path is left in the PDF.
"""
import re
import tempfile
import unittest
from pathlib import Path

from investmentideas import report_charts as rc
from investmentideas import report_html as rh

import pdf_probe
import report_golden as g

MARGIN_BOTTOM_PT, MARGIN_TOP_PT = 16 / 25.4 * 72, 14 / 25.4 * 72
PROSE = ('Operating profit and cash flows rose in the fiscal year as the firm refitted its stores, and the financial effect '
         'shows in the margin a year later. The figures come from the filings, and the model holds every line of them. ')


def long_body():
    """The Walmart skeleton (exhibits, sections, appendix) with prose in the proportion of the real report: a paragraph
    after each heading and two after each exhibit, about a hundred words an exhibit."""
    fix, expected, skeleton = g.load()
    out, k = [], 0
    for line in skeleton.split('\n'):
        out.append(line)
        if line.startswith('Source:') or line.startswith('## ') or line.startswith('### '):
            k += 1
            out += ['', PROSE * (1 + k % 2)]
            if line.startswith('Source:'):
                out += ['', PROSE * (1 + (k + 1) % 2)]
    return fix, '\n'.join(out)


def contents_columns(pdf, page):
    """The contents list on `page`, read column by column (house style v0.10 sets it in two columns at the top of page 2):
    [left column's lines, right column's lines]. The list is the run of lines below its label in the entries' type size."""
    lines = pdf.lines(page)
    i = next(i for i, ln in enumerate(lines) if ln['text'] == 'CONTENTS')
    size = lines[i + 1]['size']
    toc = []
    for ln in lines[i + 1:]:
        if abs(ln['size'] - size) > 0.25:
            break
        toc.append(ln)
    return pdf.column_lines(page, min(ln['y'] for ln in toc) - 1, lines[i]['y'] - 1, pdf.page_width(page) / 2)


def contents_label(num, title):
    """An entry's text in the contents list, as report_html writes it."""
    return '%s %s' % (num, title) if num.isdigit() else ('%s: %s' % (num, title) if num else title)


SHORT = """# Northwind Retail (NWR): the price needs a 12% return on capital

*Northwind Retail Inc. November 28, 2026. Model: [[excel]].*

**The answer**

> **The price requires a 12% return on invested capital held for ten years. Northwind has earned 4% to 12% and averaged 8%.**

[[tiles]]

## 1. Returns have ranged from 4% to 12%

**Returns rose with the store refits and fell with the 2022 write-down.** The company refitted 300 stores from 2017 to 2020, and the return on invested capital rose from 4% to 12% while it did. Operating profit followed. The record by year is in Exhibit {roic}.

**Exhibit {roic}. Return on invested capital peaked at 12% in 2020**

*Return on invested capital, reported basis*

[[chart:roic]]

Source: Northwind's annual reports; model sheet History.

The return has been above 9.5% in only two years. Both were years of heavy refitting, when the margin rose faster than the capital base.

## 2. The segments

**Two of the four segments earn less than their cost of capital.** Exhibit {segments} sets out each segment's sales, operating profit and margin over fifteen years.

**Exhibit {segments}. Fifteen years by segment**

*Sales and operating profit, $M*

[[table:segments]]

Source: Northwind's annual reports, segment notes; model sheet Segments.

**Exhibit {peers}. Peers' returns over the decade**

*Return on invested capital by company, earliest and latest year*

[[chart:peers]]

Source: each company's filings; model sheet Peers.

## 3. The bridge from our value to the price

**The gap is margin, then multiple.** Exhibit {bridge} walks from our value per share to the price.

**Exhibit {bridge}. From $41 to $88 a share**

*Value per share, $*

[[chart:bridge]]

Source: our model, Bridge sheet.

## 4. What would change our view

**A return above 10% for two years without refits would.** """ + PROSE * 12 + """

[[financial-appendix]]

## Sources

- [Annual report 2026](https://www.sec.gov/example/nwr-10k-2026.htm)
"""


def short_exhibits():
    years = ['FY%d' % y for y in range(2012, 2027)]
    roic = [4.1, 4.6, 5.2, 5.9, 6.4, 7.6, 9.1, 10.8, 12.0, 9.4, 7.0, 7.5, 8.1, 8.6, 9.2]
    ex = {'roic': rc.column_chart(years, [{'name': 'ROIC', 'values': roic}], {'fmt': '{:.0f}%', 'label_fmt': '{:.1f}%', 'highlight': [8]})}
    rows = []
    for i, y in enumerate(years):
        for seg, base in (('Stores', 9000), ('Online', 800)):
            s = base * (1.04 ** i)
            p = s * (0.06 if seg == 'Stores' else -0.03 + 0.004 * i)
            rows.append(['%s %s' % (y, seg), '{:,.0f}'.format(s), '{:,.0f}'.format(p), '{:.1f}%'.format(100 * p / s)])
    ex['table:segments'] = {'head': ['Year and segment', 'Sales', 'Operating profit', 'Margin'], 'rows': rows[:40]}
    peers = (('Northwind', 5.2), ('Costco Wholesale Corporation', 18.0), ('Target', 11.0), ('Kroger', -2.0), ('Dollar General', 15.4), ("BJ's Wholesale", 9.0))
    ex['peers'] = rc.small_multiples([{'title': 'Ten years earlier', 'kind': 'bars', 'rows': [{'label': n, 'value': v} for n, v in peers], 'spec': {'fmt': '{:.0f}%'}},
                                      {'title': 'Latest year', 'kind': 'bars', 'rows': [{'label': n, 'value': v + 3} for n, v in peers], 'spec': {'fmt': '{:.0f}%'}},
                                      {'title': 'Northwind ROIC', 'x_labels': ['FY2012', 'FY2026'], 'series': [{'name': 'Northwind', 'values': roic, 'role': 'subject'}],
                                       'spec': {'value_fmt': '{:.1f}%', 'grid': [0, 5, 10]}}])
    ex['bridge'] = rc.waterfall([{'label': 'Our value', 'value': 41, 'kind': 'total'}, {'label': 'Margin held at 6%', 'value': 29},
                                 {'label': 'Multiple at the peer median', 'value': 12}, {'label': 'Buybacks', 'value': 6},
                                 {'label': 'Share price', 'value': 88, 'kind': 'total'}], {'fmt': {'fmt': '${:.0f}', 'sign': 'parens'}})
    long_rows = [['FY%d Q%d' % (2009 + i // 4, 1 + i % 4), '{:,.0f}'.format(2000 + 37 * i), '{:,.0f}'.format(120 + 3 * i), '{:.1f}%'.format(6 + (i % 7) * 0.3)] for i in range(70)]
    appendix = {'title': 'Financial appendix', 'intro': 'Tables drawn from the model.',
                'tables': [{'title': 'A1. Quarterly history', 'head': ['Quarter', 'Sales $M', 'Operating profit $M', 'Margin'], 'rows': long_rows, 'source': 'Model sheet Quarterly.'}],
                'note': 'Model checks: 40 OK.'}
    return ex, appendix


class Printed:
    """Render, print and read back one body; the checks are shared by the long and the short body."""
    workbook = 'Model.xlsx'

    @classmethod
    def setUpClass(cls):
        cls.exe = rh.find_chrome()
        if not cls.exe:
            raise unittest.SkipTest('no Chrome or Chromium on this machine; print_pdf reports that and skips the PDF')
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.report = cls.render()
        html = d / 'report.html'
        html.write_text(str(cls.report), encoding='utf-8')
        cls.result = rh.print_pdf(html, d / 'report.pdf', chrome=cls.exe, timeout=240)
        if not cls.result.ok and 'sandbox' in (cls.result.note or '').lower():
            raise unittest.SkipTest('Chrome cannot start its sandbox here: ' + cls.result.note)
        assert cls.result.ok, cls.result.note
        assert not list(d.glob('.*.print.html')), 'nothing is written beside the page'
        cls.pdf = pdf_probe.PDF(cls.result.pdf)
        cls.pages = cls.pdf.pages()
        cls.lines = [cls.pdf.lines(p) for p in cls.pages]
        cls.blocks = rh._split_main(str(cls.report))[1]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def body_lines(self, k):
        return [ln for ln in self.lines[k] if ln['y'] > MARGIN_BOTTOM_PT - 2]

    def opens_section(self, k):
        """The page opens a section: its first line is a section heading, an appendix label over its title, or the
        contents list's label (house style v0.10 fixes a page break before the contents list, so the page before it is
        the front matter's last)."""
        top = self.body_lines(k)
        app = len(top) > 1 and bool(re.match(r'^appendix [a-z]$', top[0]['text'], re.I)) and top[1]['size'] >= 12.5
        return bool(top) and (top[0]['size'] >= 12.5 or app or top[0]['text'] == 'CONTENTS')

    def label_pages(self):
        label_page = {}
        for k, lines in enumerate(self.lines, 1):
            for ln in lines:
                m = re.match(r'^EXHIBIT (\d+)$', ln['text'])
                if m:
                    label_page.setdefault(int(m.group(1)), k)
        return label_page

    def test_the_pdf_is_read_back_as_printed(self):
        """What print_pdf reports it printed is what this independent reader finds in the PDF."""
        self.assertIsNotNone(self.result.layout)
        printed = self.result.printed
        self.assertEqual(printed['pages'], len(self.pages))
        self.assertEqual(printed['exhibits'], self.label_pages())
        self.assertEqual(len(printed['exhibits']), len(self.report.exhibits))
        self.assertLessEqual(printed['prints'], rh.MAX_PRINTS)

    def test_no_heading_ends_a_page(self):
        """Read independently from the PDF: the last line of type on a page is never a heading (a section or appendix
        heading, a sub-heading, or an exhibit's label alone), and print_pdf's own read-back finds none either."""
        for k in range(len(self.pages) - 1):
            body = self.body_lines(k)
            if not body:
                continue
            last = min(body, key=lambda ln: ln['y'])
            self.assertLess(last['size'], 10.6, (k + 1, last['text']))
            self.assertNotRegex(last['text'].strip(), r'(?i)^exhibit \d+$', k + 1)
            self.assertNotRegex(last['text'].strip(), r'(?i)^appendix [a-z]$', k + 1)     # a heading is never split from its label
        self.assertEqual(self.result.printed.get('stranded'), [])

    allow_gaps = False

    def test_no_page_but_a_sections_last_is_a_fifth_empty(self):
        """Measured on the PDF: every page more than a fifth empty mid-section is reported, with its measured share, and
        (for these bodies) there is none."""
        content = 792.0 - MARGIN_TOP_PT - MARGIN_BOTTOM_PT
        reported = dict(self.result.layout['empty'])
        for k in range(len(self.pages) - 1):
            body = self.body_lines(k)
            lowest = min(ln['y'] - 0.25 * ln['size'] for ln in body)
            gap = (lowest - MARGIN_BOTTOM_PT) / content
            if gap > rh.MAX_EMPTY + 0.01 and not self.opens_section(k + 1):
                self.assertIn(k + 1, reported, 'page %d is %.0f%% empty and the layout pass did not say so' % (k + 1, 100 * gap))
                self.assertAlmostEqual(reported[k + 1], gap, delta=0.02)
                self.assertIn('%d (%.0f%%)' % (k + 1, 100 * reported[k + 1]), self.result.note)
        if not self.allow_gaps:
            self.assertEqual(self.result.layout['empty'], [])

    def test_exhibits_never_split_and_flowing_tables_repeat_their_header(self):
        flowing = set()
        for i in self.result.layout['flow']:
            m = re.search(r' id="exhibit-(\d+)"', self.blocks[i])
            if m:
                flowing.add(m.group(1))
        open_ex, heads = None, {}
        for k, lines in enumerate(self.lines, 1):
            for ln in lines:
                m = re.match(r'^EXHIBIT (\d+)$', ln['text'])
                if m:
                    open_ex = (m.group(1), k)
                elif open_ex and ln['text'].startswith('Source'):
                    if open_ex[0] not in flowing:
                        self.assertEqual(k, open_ex[1], 'Exhibit %s splits across pages %d and %d' % (open_ex[0], open_ex[1], k))
                    else:
                        heads[open_ex[0]] = (open_ex[1], k)
                    open_ex = None
        for num, (first, last) in heads.items():
            i = next(i for i, ln in enumerate(self.blocks) if ' id="exhibit-%s"' % num in ln)
            th = re.sub(r'<[^>]+>', '', re.search(r'<th[^>]*>(.*?)</th>', self.blocks[i]).group(1))
            for k in range(first, last + 1):
                self.assertTrue(any(ln['text'].startswith(th) for ln in self.lines[k - 1]), 'Exhibit %s: no header row on page %d' % (num, k))

    def test_no_type_under_seven_points(self):
        sizes = [r['size'] for p in self.pages for r in self.pdf.runs(p)]
        self.assertGreaterEqual(min(sizes), rh.MIN_PRINT_PT - 0.05)

    def test_pages_are_numbered_and_the_contents_list_says_where(self):
        for k, lines in enumerate(self.lines, 1):
            self.assertIn(str(k), [ln['text'] for ln in lines if ln['y'] < MARGIN_BOTTOM_PT], 'page %d has no number' % k)
        heads = {}
        for k, lines in enumerate(self.lines, 1):
            for ln in lines:
                if ln['size'] >= 12.5:
                    heads.setdefault(re.sub(r'^\d+\s*', '', ln['text'])[:24], k)
        checked = 0
        toc_pages = [k for k, lines in enumerate(self.lines) if any(ln['text'] == 'CONTENTS' for ln in lines)]
        self.assertTrue(toc_pages)
        # Two columns (house style v0.10): each column read on its own, its lines joined, so that an entry that wraps
        # keeps its page number and no entry runs into the one beside it.
        columns = [' '.join(ln['text'] for ln in col) for col in contents_columns(self.pdf, self.pages[toc_pages[0]])]
        for sid, num, title in self.report.sections:
            want = re.sub(r'^Appendix [A-Z]: ', '', title)[:24]
            found = [m for col in columns for m in re.finditer(r'(?:^| )%s (\d+)(?= |$)' % re.escape(contents_label(num, title)), col)]
            self.assertEqual(len(found), 1, (title, columns))
            printed = int(found[0].group(1))
            self.assertEqual(printed, heads.get(want), title)
            checked += 1
        self.assertGreaterEqual(checked, 3)

    def test_text_layer_and_links(self):
        text = ' '.join(ln['text'] for lines in self.lines for ln in lines)
        self.assertIn('profit', text)
        self.assertIn('refitted', text)
        self.assertIn('financial', text)
        self.assertFalse([c for c in text if 0xE000 <= ord(c) <= 0xF8FF or 0xFB00 <= ord(c) <= 0xFB06])
        uris = self.pdf.uris()
        self.assertFalse([u for u in uris if u.lower().startswith('file:')], uris)
        self.assertIn(self.workbook, uris)
        self.assertTrue([u for u in uris if u.startswith('https://')])


class LongPrintTests(Printed, unittest.TestCase):
    workbook = 'Walmart-model.xlsx'

    @classmethod
    def render(cls):
        fix, body = long_body()
        return rh.render_report(body, g.exhibits(fix), tiles=fix['tiles'], excel=cls.workbook, appendix=g.build_appendix(fix),
                                kicker='Valuation research')


class ShortPrintTests(Printed, unittest.TestCase):
    workbook = 'Northwind-model.xlsx'

    @classmethod
    def render(cls):
        ex, appendix = short_exhibits()
        return rh.render_report(SHORT, ex, tiles=[('$88', 'Share price', 'November 25, 2026'), ('$41', 'Our value', 'standard method')],
                                excel='/Users/someone/Research/' + cls.workbook, appendix=appendix, kicker='Valuation research', footer='Not investment advice.')

    def test_the_long_tables_flow(self):
        self.assertGreaterEqual(len(self.result.layout['flow']), 2)


def _short_charts(real):
    """measure_blocks, with every chart measured 8% shorter than it prints: the plan's pages then drift from Chrome's."""
    def measure(*a, **kw):
        blocks = real(*a, **kw)
        for b in blocks or []:
            if b.get('svg'):
                cut = 0.08 * b['svg']
                b['svg'] -= cut
                b['h'] -= cut
        return blocks
    return measure


class DriftPrintTests(Printed, unittest.TestCase):
    """The long body, its plan made to drift from what Chrome prints: the contents list still gives the page each heading
    prints on, because the numbers are read back from the PDF, never taken from the plan."""
    workbook = 'Walmart-model.xlsx'
    allow_gaps = True

    @classmethod
    def setUpClass(cls):
        real = rh.measure_blocks
        rh.measure_blocks = _short_charts(real)
        try:
            super().setUpClass()
        finally:
            rh.measure_blocks = real

    @classmethod
    def render(cls):
        return LongPrintTests.render()

    def test_the_plan_drifted_and_the_pages_were_read_back(self):
        printed = self.result.printed
        self.assertGreaterEqual(printed['prints'], 2, self.result.note)
        self.assertTrue(printed['numbered'])
        self.assertIn('contents page numbers read from the PDF', self.result.note)

    def test_a_gappy_print_is_planned_again_and_the_better_print_kept(self):
        printed, layout = self.result.printed, self.result.layout
        self.assertIsNotNone(layout['replanned'], self.result.note)
        self.assertTrue(any(a['replanned'] for a in printed['attempts']))
        best = min(a['score'] for a in printed['attempts'] if a['score'])
        self.assertEqual(printed['attempts'][printed['kept']]['score'], best)
        self.assertTrue(printed['attempts'][printed['kept']]['settled'])
        self.assertIn('planned again from where Chrome broke the page', self.result.note)


class UnreadablePrintTests(unittest.TestCase):
    """When the printed PDF cannot be read back, the contents list carries no page numbers rather than predicted ones."""

    def test_no_numbers_without_a_read_back(self):
        exe = rh.find_chrome()
        if not exe:
            self.skipTest('no Chrome or Chromium on this machine')
        ex, appendix = short_exhibits()
        report = rh.render_report(SHORT, ex, tiles=[('$88', 'Share price', 'November 25, 2026')], appendix=appendix, excel='Northwind-model.xlsx')
        real = rh.read_print
        rh.read_print = lambda *a, **kw: None
        try:
            with tempfile.TemporaryDirectory() as tmp:
                html = Path(tmp) / 'report.html'
                html.write_text(str(report), encoding='utf-8')
                res = rh.print_pdf(html, Path(tmp) / 'report.pdf', chrome=exe, timeout=240)
                self.assertTrue(res.ok, res.note)
                pdf = pdf_probe.PDF(res.pdf)
                page = next(p for p in pdf.pages() if any(ln['text'] == 'CONTENTS' for ln in pdf.lines(p)))
                texts = [ln['text'] for col in contents_columns(pdf, page) for ln in col]   # left column, then right
        finally:
            rh.read_print = real
        entries = texts[:6]
        self.assertEqual(len(texts), 6, texts)
        self.assertEqual(entries[0], '1 Returns have ranged from 4% to 12%', texts)
        self.assertEqual(entries[-1], 'Sources', texts)
        self.assertFalse([t for t in entries if re.search(r'\d$', t)], entries)
        self.assertIn('contents page numbers left out', res.note)
        self.assertFalse(res.printed['numbered'])


class PageNumberSourceTests(unittest.TestCase):
    """Without Chrome nothing is printed, and the print copy never writes the plan's predicted page numbers."""

    def test_print_copy_writes_only_the_pages_it_is_given(self):
        ex, appendix = short_exhibits()
        page = str(rh.render_report(SHORT, ex, tiles=[('$88', 'Share price', '')], appendix=appendix, excel='Northwind-model.xlsx'))
        _, lines, _ = rh._split_main(page)
        plan = {'order': list(range(len(lines))), 'floats': [], 'clears': [], 'shrink': {}, 'page_of': {i: 1 for i in range(len(lines))}}
        self.assertNotIn('class="pg"', rh.print_copy(page, plan))
        self.assertEqual(set(rh.planned_pages(page, plan).values()), {1})
        ids = re.findall(r'<a href="#([^"]+)">', re.search(r'<nav\b.*?</nav>', page, re.S).group(0))
        numbered = rh.print_copy(page, plan, {ids[0]: 7, ids[1]: 12})
        self.assertIn('<span class="pg">7</span>', numbered)
        self.assertIn('<span class="pg">12</span>', numbered)
        self.assertEqual(numbered.count('class="pg"'), 2)

    def test_no_chrome_no_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            html = Path(tmp) / 'r.html'
            html.write_text(str(rh.render_report(SHORT, short_exhibits()[0], tiles=[('$88', 'Share price', '')], appendix=short_exhibits()[1],
                                                 excel='Northwind-model.xlsx')), encoding='utf-8')
            real = rh.find_chrome
            rh.find_chrome = lambda *a, **kw: None
            try:
                res = rh.print_pdf(html)
            finally:
                rh.find_chrome = real
            self.assertFalse(res.ok)
            self.assertIsNone(res.pdf)
            self.assertFalse(list(Path(tmp).glob('*.pdf')))

    def test_a_floated_exhibit_keeps_its_top_margin_at_the_head_of_a_page(self):
        """Chrome keeps a float's top margin at the top of a page (the cause of the drift the second review found)."""
        page_h = 1000.0
        P = lambda h: {'tag': 'p', 'cls': '', 'h': h, 'mt': 0.0, 'mb': 10.0, 'lh': 20.0}
        F = {'tag': 'figure', 'cls': 'exhibit chart', 'h': 300.0, 'mt': 14.0, 'mb': 16.0, 'svg': 240.0, 'rows': []}
        sim = rh.simulate([P(800), F, P(60), P(60)], page_h, floats={1})
        self.assertEqual(sim['page_of'][1], 2)
        self.assertAlmostEqual(sim['y_of'][1], 14.0 + 300.0 + 16.0)
        self.assertAlmostEqual(sim['y_of'][2], 800 + 10 + 60)      # the paragraph after the float fills page 1

    def test_a_block_that_printed_a_page_late_is_planned_again(self):
        """The first exhibit or heading Chrome printed later than planned is padded by the room the plan left after it, so
        the plan, planned again, moves it to the next page and fills the gap it leaves."""
        page_h = rh._page_size()[1]
        P = lambda h: {'tag': 'p', 'cls': '', 'h': h, 'mt': 0.0, 'mb': 10.0, 'lh': 20.0}
        F = lambda h: {'tag': 'figure', 'cls': 'exhibit chart', 'id': 'exhibit-1', 'h': h, 'mt': 14.0, 'mb': 16.0, 'svg': h - 60, 'rows': []}
        blocks = [P(page_h - 330), F(300), P(200), P(200)]
        plan = rh.plan_layout(blocks)
        self.assertEqual(plan['page_of'][1], 1)
        page = '<html><head></head><body><main>\n<p>a</p>\n<figure class="exhibit chart" id="exhibit-1"><p>x</p></figure>\n<p>b</p>\n<p>c</p>\n</main></body></html>'
        read = {'sections': {}, 'exhibits': {1: 2}}
        pads = rh._correction(blocks, plan, page, read)
        self.assertEqual(list(pads), [1])
        self.assertAlmostEqual(pads[1], page_h - plan['y_of'][1] + 1, places=3)
        again = rh.plan_layout(rh._padded(blocks, pads, plan['order']))
        self.assertTrue(again['floats'] or again['shrink'] or again['page_of'][1] == 2, again)
        self.assertIsNone(rh._correction(blocks, plan, page, {'sections': {}, 'exhibits': {1: 1}}))



SCROLL_JS = r"""<script>window.addEventListener('load',function(){var d=document.documentElement;
parent.postMessage(JSON.stringify({w:innerWidth,sw:d.scrollWidth,cw:d.clientWidth}),'*');});</script>"""
SCROLL_OUTER = """<!doctype html><html><head><meta charset="utf-8"><style>body{margin:0}iframe{border:0;display:block}</style></head><body>%s
<pre id="__o"></pre><script>var got=[];window.addEventListener('message',function(e){got.push(JSON.parse(e.data));
document.getElementById('__o').textContent=JSON.stringify(got);});</script></body></html>"""


def scroll_widths(page, widths=(375, 768, 1280)):
    """{css width: (document scroll width, client width)} for a page in Chrome. Headless Chrome opens no window under
    500 px, so each width is an iframe of that width: the page's media queries see it as a phone's browser would."""
    import html as _h
    import json
    exe = rh.find_chrome()
    inner = re.sub(r'<meta http-equiv="Content-Security-Policy"[^>]*>', '', page).replace('</body>', SCROLL_JS + '</body>', 1)
    with tempfile.TemporaryDirectory() as tmp:
        frames = []
        for w in widths:
            f = Path(tmp) / ('inner-%d.html' % w)
            f.write_text(inner, encoding='utf-8')
            frames.append('<iframe src="%s" width="%d" height="600"></iframe>' % (f.as_uri(), w))
        outer = Path(tmp) / 'outer.html'
        outer.write_text(SCROLL_OUTER % ''.join(frames), encoding='utf-8')
        proc = rh._run_chrome(rh._chrome_cmd(exe, str(Path(tmp) / 'profile'), True, 5000) + ['--window-size=1400,2000', '--dump-dom', outer.as_uri()], 180)
    m = re.search(r'<pre id="__o">(.*?)</pre>', proc.stdout or '', re.S)
    got = json.loads(_h.unescape(m.group(1))) if m and m.group(1).strip() else []
    return {g['w']: (g['sw'], g['cw']) for g in got}


class ScrollTests(unittest.TestCase):
    """Review render-4, MAJOR 3: no reading copy scrolls sideways at 375, 768 or 1280 px, whatever its hidden data tables
    and long words hold (measured in Chrome; skipped without it)."""

    def test_no_page_scrolls_sideways(self):
        if not rh.find_chrome():
            self.skipTest('no Chrome or Chromium on this machine')
        fix, body = long_body()
        ex = g.exhibits(fix)
        wide = rc.line_chart(['FY%d' % y for y in range(2012, 2027)], [{'name': 'A very long segment name, Europe, Middle East and Africa', 'values': list(range(15))},
                                                                     {'name': 'Another long segment name, Latin America', 'values': list(range(15, 0, -1))}],
                             {'label': 'Operating margin by segment, fifteen fiscal years, with a long caption for the hidden table ' * 3})
        key = next(k for k, v in ex.items() if isinstance(v, rc.Chart) and v.kind == 'svg')
        ex[key] = wide
        long_word = 'https://www.sec.gov/Archives/edgar/data/104169/000010416926000021/wmt-20260131-exhibit-ninety-nine.htm'
        body = body.replace('## ', '## %s ' % long_word, 1) + '\n\n' + long_word + '\n'
        page = str(rh.render_report(body, ex, tiles=fix['tiles'], excel='Walmart-model.xlsx', appendix=g.build_appendix(fix), strict=False))
        got = scroll_widths(page)
        self.assertEqual(sorted(got), [375, 768, 1280], got)
        for w, (sw, cw) in got.items():
            self.assertLessEqual(sw, cw, (w, sw, cw))


class FontPrintTests(unittest.TestCase):
    """Review render-4, MAJOR 4: the print says which face it is set in. Tests never reach the network: a print here is
    offline, or asks for the fonts with the font hosts blocked, and must then say the fallback was used."""

    @classmethod
    def setUpClass(cls):
        cls.exe = rh.find_chrome()
        if not cls.exe:
            raise unittest.SkipTest('no Chrome or Chromium on this machine')

    def print_short(self, **kw):
        ex, appendix = short_exhibits()
        report = rh.render_report(SHORT, ex, tiles=[('$88', 'Share price', '')], appendix=appendix, excel='Northwind-model.xlsx')
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        html = Path(tmp.name) / 'report.html'
        html.write_text(str(report), encoding='utf-8')
        return rh.print_pdf(html, Path(tmp.name) / 'report.pdf', chrome=self.exe, timeout=240, **kw)

    def test_an_offline_print_says_it_is_in_the_fallback_serif(self):
        res = self.print_short()
        self.assertTrue(res.ok, res.note)
        self.assertFalse(res.fonts['requested'])
        self.assertFalse(res.fonts['house_embedded'])
        self.assertTrue(res.fonts['embedded'])
        self.assertIn('printed offline, so the PDF is set in the fallback serif in place of Spectral', res.note)

    def test_fonts_that_cannot_load_are_never_dropped_silently(self):
        real = rh.FONT_HOSTS
        rh.FONT_HOSTS = ()                       # the font hosts blocked too: the fonts cannot load, and nothing leaves the machine
        try:
            res = self.print_short(fonts=True)
        finally:
            rh.FONT_HOSTS = real
        self.assertTrue(res.ok, res.note)
        self.assertTrue(res.fonts['requested'])
        self.assertFalse(res.fonts['house_embedded'])
        self.assertEqual(res.fonts['loaded'], [])
        self.assertIn('Spectral could not be loaded from Google Fonts, so the PDF is set in the fallback serif', res.note)

    def test_the_font_rule_blocks_every_other_host(self):
        """With the font hosts let through, a request to any other host still fails: a local server sees no request."""
        import http.server
        import threading
        hits = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                self.send_response(404)
                self.end_headers()

            def log_message(self, *a):
                pass
        server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                page = Path(tmp) / 'p.html'
                page.write_text('<!doctype html><html><body><p>x</p><img src="http://probe.localhost:%d/probe.png"></body></html>' % port)
                for fonts, want in ((False, 0), (True, 0)):
                    cmd = rh._chrome_cmd(self.exe, str(Path(tmp) / ('profile-%s' % fonts)), True, 3000, fonts) + ['--dump-dom', page.as_uri()]
                    rh._run_chrome(cmd, 120)
                    self.assertEqual(len(hits), want, (fonts, hits))
                # The control: the same rule with the probe's host let through (and every other host still blocked) lets
                # the request arrive, so the zero hits above are the rule's doing.
                cmd = [a + ', EXCLUDE probe.localhost' if a.startswith('--host-resolver-rules=') else a
                       for a in rh._chrome_cmd(self.exe, str(Path(tmp) / 'profile-control'), True, 3000)] + ['--dump-dom', page.as_uri()]
                rh._run_chrome(cmd, 120)
                self.assertEqual(len(hits), 1, hits)
        finally:
            server.shutdown()
            server.server_close()


def _build_catalog_exhibit(prim, args):
    import copy
    fn = getattr(rc, prim)
    a = copy.deepcopy(args)
    if prim in ('line_chart', 'mini_line'):
        return fn(a['x_labels'], a['series'], a.get('spec'))
    if prim == 'column_chart':
        return fn(a['categories'], a['series'], a.get('spec'))
    if prim == 'waterfall':
        return fn(a['items'], a.get('spec'))
    if prim == 'scatter':
        return fn(a['points'], a.get('spec'))
    if prim == 'small_multiples':
        return fn(a['panels'], a.get('spec'))
    if prim == 'heat_grid':
        return fn(a['row_labels'], a['col_labels'], a['values'], a.get('spec'))
    return fn(a['rows'], a.get('spec'))


class CatalogLongPrintTests(unittest.TestCase):
    """Review render-5, MAJOR 1: on the five long reports built with the current exhibit catalog, no page is more than a
    third empty mid-section (a section's last page and the page before a forced section break excluded), contents page
    numbers match, no heading ends a page, type is at least 7 pt, and medium tables / near-miss tightening hold in print."""

    @classmethod
    def setUpClass(cls):
        cls.exe = rh.find_chrome()
        if not cls.exe:
            raise unittest.SkipTest('no Chrome or Chromium on this machine')

    def test_no_page_over_a_third_empty_mid_section_on_the_five_long_reports(self):
        import gzip
        import json
        from investmentideas import exhibits
        fix_dir = Path(__file__).resolve().parent / 'fixtures'
        with gzip.open(fix_dir / 'report_long_bodies.json.gz', 'rt', encoding='utf-8') as fh:
            bundle = json.load(fh)
        tiles = bundle['tiles']
        content_h = 792.0 - MARGIN_TOP_PT - MARGIN_BOTTOM_PT
        with tempfile.TemporaryDirectory() as tmp:
            for ticker in ('WMT', 'MSFT', 'KO', 'GOOGL', 'AAPL'):
                data = json.loads((fix_dir / 'exhibits' / ('%s.json' % ticker)).read_text(encoding='utf-8'))
                cat = exhibits.catalog(exhibits.Inputs(**data), cases=True)
                ex = {}
                for r in cat.available():
                    if r.primitive == 'table':
                        ex['table:' + r.key] = dict(getattr(r, 'table_spec', None) or {}, head=r.args['head'], rows=r.args['rows'])
                        ex[r.key] = ex['table:' + r.key]
                    else:
                        ex[r.key] = _build_catalog_exhibit(r.primitive, r.args)
                spec = bundle['reports'][ticker]
                for k, v in spec['evidence'].items():
                    ex.setdefault(k, v)
                d = Path(tmp) / ticker
                d.mkdir()
                (d / 'model.xlsx').write_bytes(b'PK')
                rep = rh.write_report(d / 'report.html', spec['body'], ex, tiles=tiles, excel='model.xlsx',
                                      appendix=spec['appendix'], title=spec['title'], kicker='%s: valuation research' % ticker, strict=False)
                res = rh.print_pdf(d / 'report.html', d / 'report.pdf', chrome=self.exe, timeout=240)
                if not res.ok and 'sandbox' in (res.note or '').lower():
                    self.skipTest('Chrome cannot start its sandbox here: ' + res.note)
                self.assertTrue(res.ok, (ticker, res.note))
                self.assertLessEqual(res.printed['prints'], rh.MAX_PRINTS, ticker)
                self.assertTrue(res.printed['numbered'], (ticker, res.note))
                self.assertEqual(res.printed['stranded'], [], ticker)
                self.assertEqual([t for t in res.printed['empty'] if t[1] > rh.NEAR_BLANK], [], (ticker, res.printed['empty']))
                pdf = pdf_probe.PDF(res.pdf)
                pages = pdf.pages()
                lines = [pdf.lines(p) for p in pages]
                sizes = [r['size'] for p in pages for r in pdf.runs(p)]
                self.assertGreaterEqual(min(sizes), rh.MIN_PRINT_PT - 0.05, ticker)
                self.assertFalse([u for u in pdf.uris() if u.lower().startswith('file:')], ticker)
                for k in range(len(pages) - 1):
                    body = [ln for ln in lines[k] if ln['y'] > MARGIN_BOTTOM_PT - 2]
                    last = min(body, key=lambda ln: ln['y'])
                    self.assertLess(last['size'], 10.6, (ticker, k + 1, last['text']))
                    nxt = [ln for ln in lines[k + 1] if ln['y'] > MARGIN_BOTTOM_PT - 2]
                    app = len(nxt) > 1 and bool(re.match(r'^appendix [a-z]$', nxt[0]['text'], re.I)) and nxt[1]['size'] >= 12.5
                    opens = bool(nxt) and (nxt[0]['size'] >= 12.5 or app or nxt[0]['text'] == 'CONTENTS')
                    if not opens:
                        lowest = min(ln['y'] - 0.25 * ln['size'] for ln in body)
                        gap = (lowest - MARGIN_BOTTOM_PT) / content_h
                        self.assertLessEqual(gap, rh.NEAR_BLANK, '%s page %d is %.1f%% empty mid-section' % (ticker, k + 1, 100 * gap))

    def test_medium_table_flows_in_print_with_repeated_header_and_three_rows_each_side(self):
        rows = [['FY%d' % (2015 + i), 'Operating division %d: stores, online fulfilment and regional distribution' % (i + 1),
                 '%.1f' % (100 + 5 * i), '%.1f%%' % (12 + 0.3 * i)] for i in range(12)]
        md = ('# Medium Table Co\n\n## 1. Record\n\n' + ('The operating record covers twelve fiscal years in full detail. ' * 34) + '\n\n'
              '**Exhibit {twelve}. Twelve years of sales and margin**\n\n*Sales $B and margin*\n\n[[table:twelve]]\n\nSource: filings.\n\n'
              '## 2. Next section\n\nAfter the table.\n')
        rep = rh.render_report(md, {'table:twelve': {'head': ['Period', 'Division and scope', 'Sales', 'Margin'], 'rows': rows}}, contents=False)
        with tempfile.TemporaryDirectory() as tmp:
            html = Path(tmp) / 'r.html'
            html.write_text(str(rep), encoding='utf-8')
            res = rh.print_pdf(html, Path(tmp) / 'r.pdf', chrome=self.exe, timeout=240)
            self.assertTrue(res.ok, res.note)
            self.assertTrue(res.layout['flow'], res.note)
            self.assertEqual([t for t in res.printed['empty'] if t[1] > rh.NEAR_BLANK], [])
            pdf = pdf_probe.PDF(res.pdf)
            pages = pdf.pages()
            lines = [pdf.lines(p) for p in pages]
            on_page = {k: [i for i in range(12) if any(('FY%d' % (2015 + i)) in ln['text'] for ln in lns)] for k, lns in enumerate(lines, 1)}
            spanned = [k for k, idxs in sorted(on_page.items()) if idxs]
            self.assertEqual(len(spanned), 2, on_page)
            for k in spanned:
                self.assertGreaterEqual(len(on_page[k]), 3, (k, on_page))
                self.assertTrue(any('Period' in ln['text'] and 'Sales' in ln['text'] for ln in lines[k - 1]), (k, lines[k - 1][:4]))
            self.assertEqual(sum(len(on_page[k]) for k in spanned), 12, on_page)   # no row split across pages

    def test_near_miss_chart_is_shrunk_in_the_print_loop_when_measurement_drifts(self):
        ch1 = rc.column_chart(['A', 'B', 'C', 'D'], [{'name': 'S', 'values': [10, 20, 15, 25]}], {'height': 240})
        ch2 = rc.column_chart(['A', 'B', 'C', 'D'], [{'name': 'S', 'values': [12, 18, 22, 28]}], {'height': 310})
        md = ('# Near Miss Co\n\n## 1. Section\n\n' + ('Operating profit and revenue moved together over the period. ' * 16) + '\n\n'
              '**Exhibit {c1}. First chart**\n\n[[chart:c1]]\n\nSource: filings.\n\n'
              '**Exhibit {c2}. Second chart**\n\n[[chart:c2]]\n\nSource: filings.\n\n'
              '## 2. Second section\n\nClosing remarks.\n')
        rep = rh.render_report(md, {'c1': ch1, 'c2': ch2}, contents=False)
        real_measure = rh.measure_blocks

        def optimistic_measure(*a, **kw):
            blocks = real_measure(*a, **kw)
            for b in blocks or []:
                if b.get('id') == 'exhibit-2':
                    b['h'] -= 45.0
                    b['svg'] -= 45.0
            return blocks

        rh.measure_blocks = optimistic_measure
        try:
            with tempfile.TemporaryDirectory() as tmp:
                html = Path(tmp) / 'r.html'
                html.write_text(str(rep), encoding='utf-8')
                res = rh.print_pdf(html, Path(tmp) / 'r.pdf', chrome=self.exe, timeout=240)
        finally:
            rh.measure_blocks = real_measure
        self.assertTrue(res.ok, res.note)
        self.assertEqual([t for t in res.printed['empty'] if t[1] > rh.NEAR_BLANK], [], res.note)
        self.assertGreaterEqual(res.printed['prints'], 2)


if __name__ == '__main__':
    unittest.main()
