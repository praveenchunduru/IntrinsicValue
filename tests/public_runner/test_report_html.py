"""report_html: the Markdown dialect, exhibits in one series, the page, bold accounting, the print layout pass and the PDF printer."""
import re
import stat
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

from investmentideas import report_charts as rc
from investmentideas import report_html as rh

from report_golden import figures

BODY = """# Acme (ACME): the price needs a 9% margin

*Acme Inc. November 28, 2026. Model: [[excel]].*

**The answer**

> **The price requires a 9% margin. We forecast 6%.**

[[tiles]]

Two findings support the answer:

1. **Margins have not risen in ten years (section 1).** The record shows it.
2. **The fee lines are small (section 2).** They are 2% of revenue.

## 1. The record: revenue up, profit flat

**Revenue grew 50% and operating profit 5%.** That is the gap the price has to close (Exhibit {record}).

**Exhibit {record}. Revenue grew ten times as fast as profit**

*Revenue and operating profit, indexed*

[[chart:record]]

Source: Acme's filings. Model sheet: History.

More text after the exhibit, with a [link](https://example.com/filing) and an unsafe [one](javascript:alert(1)).

### Peers

- **Costco kept its margin.** It passes fees to members.
- **Kroger did not.** Its margin fell.

**Exhibit {peers}. Peers disclose more than Acme**

*What each company reports*

| | Fee income | Disclosed |
|---|---|---:|
| **Acme** | Advertising | 1 |
| Costco | Membership | 3 |

Source: each company's filings.

## 2. The fee lines are small

**Fees are 2% of revenue (Exhibits {record} and {grid}).** And they grow.

**Exhibit {grid}. Value reaches the price only at a 9% margin**

*Value per share by margin and rate*

[[table:grid]]

Source: our model, Sensitivity sheet.

[[financial-appendix]]

## Sources

**Company**

- [Annual report](https://www.sec.gov/example), filed March 2026
- Helmer, 7 Powers, 2016
"""


def exhibits():
    return {
        'record': rc.line_chart(['FY%d' % y for y in range(2016, 2027)], [{'name': 'Revenue', 'values': [100 + 5 * i for i in range(11)], 'role': 'subject'},
                                                                         {'name': 'Profit', 'values': [100 + 0.5 * i for i in range(11)], 'role': 'contrast'}],
                                {'fmt': '{:.0f}', 'label': 'Revenue and profit, indexed'}),
        'grid': rc.heat_grid(['6%', '9%'], ['Today', 'Median'], [[40, 80], [90, 140]], {'fmt': '${:.0f}', 'threshold': 132, 'corner': 'Margin'}),
    }


TILES = [('$132', 'Share price', 'November 25, 2026'), ('$36', 'Our value', 'standard method')]
APPENDIX = {'intro': 'Tables drawn from the model.', 'tables': [{'title': 'A1. History', 'head': ['$B', 'FY2025', 'FY2026'], 'rows': [['Revenue', '681.0', '713.2'], ['**Operating profit**', '29.3', '29.8']], 'source': 'Model sheet: History.'}],
            'note': 'Model checks: 71 OK.'}


def render(body=BODY, **kw):
    kw.setdefault('tiles', TILES)
    kw.setdefault('excel', 'Acme-model.xlsx')
    kw.setdefault('appendix', APPENDIX)
    return rh.render_report(body, exhibits(), **kw)


class DialectTests(unittest.TestCase):
    def test_blocks(self):
        b = rh.parse("# T\n\npara one\ncontinues\n\n- a\n- b\n  more\n\n1. x\n2. y\n\n> quote\n\n| a | b |\n|---|--:|\n| 1 | 2 |\n\n[[tiles]]\n")
        kinds = [x[0] for x in b]
        self.assertEqual(kinds, ['h', 'p', 'list', 'list', 'quote', 'table', 'ph'])
        self.assertEqual(b[1][1], 'para one continues')
        self.assertEqual(b[2][3][1][0], 'b more')
        self.assertTrue(b[3][1])
        self.assertEqual(b[5][2], ['', 'r'])

    def test_keyed_exhibits_number_in_one_series_and_resolve_references(self):
        text, mapping = rh.number_exhibits(BODY)
        self.assertEqual(mapping, {'record': 1, 'peers': 2, 'grid': 3})
        self.assertIn('**Exhibit 2. Peers disclose more than Acme**', text)
        self.assertIn('(Exhibits 1 and 3)', text)
        self.assertNotIn('{record}', text)

    def test_numbering_errors(self):
        with self.assertRaises(rh.ReportError):
            rh.number_exhibits('**Exhibit {a}. One**\n\n**Exhibit {a}. Two**\n')
        with self.assertRaises(rh.ReportError):
            rh.number_exhibits('**Exhibit {a}. One**\n\nSee Exhibit {b}.\n')
        with self.assertRaises(rh.ReportError):
            rh.number_exhibits('**Exhibit {a}. One**\n\n**Exhibit 2. Two**\n')

    def test_broken_exhibit_is_reported(self):
        body = '# T\n\n**Exhibit {a}. Title**\n\n*Sub*\n\n[[chart:a]]\n\nNo source line here.\n'
        with self.assertRaises(rh.ReportError):
            rh.render_report(body, {'a': exhibits()['record']})
        rep = rh.render_report(body, {'a': exhibits()['record']}, strict=False)
        self.assertTrue(any('Source' in p for p in rep.problems))
        rep = rh.render_report('# T\n\n**Exhibit {a}. Title**\n\n[[chart:a]]\n\nSource: x.\n', {}, strict=False)
        self.assertTrue(any('nothing was given' in p for p in rep.problems))

    def test_numbered_series_is_checked(self):
        body = '# T\n\n**Exhibit 1. A**\n\n[[chart:a]]\n\nSource: x.\n\n**Exhibit 3. B**\n\n[[chart:a]]\n\nSource: y.\n'
        rep = rh.render_report(body, {'a': exhibits()['record']}, strict=False)
        self.assertTrue(any('one series' in p for p in rep.problems))


class PageTests(unittest.TestCase):
    def setUp(self):
        self.page = render(kicker='Valuation research')

    def test_exhibits(self):
        figs = figures(self.page)
        self.assertEqual([f['number'] for f in figs if f['number']], ['Exhibit 1', 'Exhibit 2', 'Exhibit 3'])
        self.assertEqual(figs[0]['title'], 'Revenue grew ten times as fast as profit')
        self.assertEqual(figs[0]['subtitle'], 'Revenue and operating profit, indexed')
        self.assertEqual(figs[0]['source'], "Source: Acme's filings. Model sheet: History.")
        self.assertIn('chart', figs[0]['classes'])
        self.assertEqual(figs[1]['cells'][1], ['Acme', 'Advertising', '1'])
        self.assertEqual([e['number'] for e in self.page.exhibits], [1, 2, 3])
        self.assertIn('<div class="sr-only"><table class="sr-data"', self.page)   # the chart's data table for screen readers, in a box that clips it
        self.assertNotIn('<table class="sr-only"', self.page)       # a table box does not clip its own content: it would widen the page
        self.assertIn('<strong>$140</strong>', self.page)            # the grid marks the cell that reaches the price

    def test_head_fonts_and_safety(self):
        p = str(self.page)
        self.assertIn('Content-Security-Policy', p)
        self.assertIn('fonts.googleapis.com/css2?family=Spectral', p)
        self.assertIn('Iowan Old Style', p)                            # system fallback so the file reads offline
        self.assertNotIn('<script', p)
        self.assertNotIn('@import', p)
        self.assertIn('<a href="https://example.com/filing">link</a>', p)
        self.assertNotIn('href="javascript', p)
        self.assertIn('[one](javascript:alert(1))', p.replace('&#x27;', "'"))

    def test_front_matter(self):
        p = str(self.page)
        self.assertIn('<header class="mast"><span>Valuation research</span><span>Excel model: <a href="Acme-model.xlsx">Acme-model.xlsx</a></span></header>', p)
        self.assertIn('<p class="meta">Acme Inc. November 28, 2026. Model: <a href="Acme-model.xlsx">Acme-model.xlsx</a>.</p>', p)
        self.assertIn('<p class="label">The answer</p>', p)
        self.assertIn('<blockquote><p><strong>The price requires', p)
        self.assertEqual(p.count('<div class="tile">'), 2)
        self.assertIn('<h2 id="1-the-record-revenue-up-profit-flat"><span class="num">1</span>', p)

    def test_contents_before_first_exhibit_or_section(self):
        p = str(self.page)
        toc = p.index('<nav class="toc"')
        self.assertLess(toc, p.index('<figure class="exhibit'))
        self.assertIn('href="#sources"', p[toc:p.index('</nav>')])
        self.assertIn('Financial appendix', p[toc:p.index('</nav>')])

    def test_appendix_and_sources(self):
        p = str(self.page)
        self.assertIn('<h2 id="financial-appendix" class="plain">Financial appendix</h2>', p)
        self.assertIn('<td><strong>Operating profit</strong></td>', p)
        self.assertIn('<p class="ex-src">Model checks: 71 OK.</p>', p)
        self.assertIn('<a href="https://www.sec.gov/example">Annual report</a>', p)

    def test_sources_appended_when_missing(self):
        body = BODY.split('## Sources')[0]
        page = render(body, sources=[{'group': 'Filings', 'items': [{'text': '10-K', 'url': 'https://www.sec.gov/x'}, {'text': 'Helmer, 7 Powers'}]}])
        self.assertIn('<a href="https://www.sec.gov/x">10-K</a>', page)
        self.assertIn('Helmer, 7 Powers', page)

    def test_one_block_per_line_for_the_layout_pass(self):
        head, lines, tail = rh._split_main(str(self.page))
        self.assertTrue(all(re.match(r'^<(h[1-6]|p|ul|ol|blockquote|figure|div|nav|header|footer)\b', ln) for ln in lines), lines[:3])

    def test_tables(self):
        h = rh.table_html(['', 'FY2025'], [['Revenue', '1.0'], ['**Total**', '2.0']], {'bold_rows': [0]})
        self.assertIn('<td><strong>Revenue</strong></td><td class="r"><strong>1.0</strong></td>', h)
        self.assertIn('<td><strong>Total</strong></td>', h)


class BoldTests(unittest.TestCase):
    def test_share_by_section(self):
        r = rh.bold_share(BODY)
        names = [s['section'] for s in r['sections']]
        self.assertEqual(names[:3], ['Opening', '1. The record: revenue up, profit flat', '2. The fee lines are small'])
        self.assertNotIn('Sources', names)
        sec1 = r['sections'][1]
        # "Revenue grew 50% and operating profit 5%." (7 bold), "Costco kept its margin." (4) and "Kroger did not." (3).
        self.assertEqual(sec1['bold_words'], 7 + 4 + 3)
        self.assertGreater(sec1['words'], sec1['bold_words'])
        self.assertAlmostEqual(r['share'], r['bold_words'] / float(r['words']), places=3)

    def test_exhibit_titles_and_tables_do_not_count(self):
        r = rh.bold_share('## 1. A\n\n**Exhibit {x}. Bold title words**\n\n*Sub*\n\n| **a** | b |\n|---|---|\n| **c** | d |\n\nSource: s.\n\nPlain words only here.\n')
        self.assertEqual(r['sections'][1]['bold_words'], 0)
        self.assertEqual(r['sections'][1]['words'], 4)

    def test_problems(self):
        heavy = '## 1. A\n\n' + ' '.join(['**bold words here**'] * 60) + '\n'
        self.assertTrue(rh.bold_problems(heavy))
        light = '## 1. A\n\n**One claim.** ' + ' '.join(['plain'] * 150) + '\n'
        self.assertTrue(rh.bold_problems(light))
        good = '## 1. A\n\n**A claim of ten words that the section makes here.** ' + ' '.join(['plain'] * 90) + '\n'
        self.assertEqual(rh.bold_problems(good), [])


def block(tag, h, cls='', mt=0.0, mb=11.0, lh=0.0, **kw):
    d = {'tag': tag, 'cls': cls, 'id': kw.pop('id', ''), 'h': float(h), 'mt': mt, 'mb': mb, 'lh': lh}
    d.update(kw)
    return d


def para(lines, lh=20.0):
    return block('p', lines * lh, lh=lh)


def fig(h, **kw):
    return block('figure', h, 'exhibit chart', mt=15, mb=16, **kw)


class LayoutTests(unittest.TestCase):
    PAGE = 1000.0

    def test_paragraph_splits_with_three_lines_each_side(self):
        blocks = [para(45), para(10)]          # 900 px, then 200 px: 4 lines fit (11 px gap), so it splits 4 / 6
        sim = rh.simulate(blocks, self.PAGE)
        self.assertEqual(sim['pages'], 2)
        blocks = [para(48), para(4)]           # only 2 lines would fit: the whole paragraph moves
        sim = rh.simulate(blocks, self.PAGE)
        self.assertEqual(sim['page_of'][1], 2)

    def test_paragraph_split_follows_chrome(self):
        # Measured in Chrome (orphans 3, widows 3): lines left at the foot of the page for n-line paragraphs by room.
        for n, room, first in ((4, 3, 3), (5, 3, 3), (5, 4, 3), (6, 5, 3), (7, 4, 4), (7, 6, 4), (8, 5, 5), (8, 7, 5), (3, 2, 0), (8, 2, 0)):
            lead = 1000.0 - room * 20.0 - 1.0
            sim = rh.simulate([block('div', lead, mb=0.0), para(n)], self.PAGE)
            on_first = (1000.0 - sim['gaps'][0] - lead) / 20.0
            self.assertAlmostEqual(on_first, first, delta=0.06, msg=(n, room))

    def test_heading_stays_with_what_follows(self):
        blocks = [para(46), block('h3', 20, mt=17, mb=7), para(5)]
        sim = rh.simulate(blocks, self.PAGE)
        self.assertEqual(sim['page_of'][1], 2)

    def test_exhibit_moves_whole_and_is_recorded(self):
        blocks = [para(30), fig(500, id='exhibit-1'), para(3)]
        sim = rh.simulate(blocks, self.PAGE)
        self.assertEqual(sim['page_of'][1], 2)
        self.assertEqual(sim['pushed'][0][0], 1)
        self.assertAlmostEqual(sim['gaps'][0], 400.0)

    def test_float_lets_following_text_fill_the_gap(self):
        blocks = [para(30), fig(500, id='exhibit-1'), para(12), para(6), fig(300, id='exhibit-2'), para(5)]
        plan = rh.plan_layout(blocks, self.PAGE)
        self.assertEqual(plan['floats'], [1])
        self.assertTrue(set(plan['clears']) & {3, 4})        # text never runs past the next exhibit
        self.assertLess(sum(plan['after']['gaps'][:-1]), sum(plan['before']['gaps'][:-1]))
        self.assertEqual(sorted(plan['order']), list(range(len(blocks))))

    def test_text_never_passes_a_heading(self):
        blocks = [para(30), fig(500, id='exhibit-1'), block('h2', 40, mt=27, mb=12), para(10)]
        plan = rh.plan_layout(blocks, self.PAGE)
        self.assertEqual(plan['floats'], [])
        self.assertEqual(plan['order'], [0, 1, 2, 3])

    def test_charts_drawn_smaller_to_fit(self):
        blocks = [para(10), fig(300, id='exhibit-1', svg=250.0), fig(300, id='exhibit-2', svg=250.0), fig(300, id='exhibit-3', svg=250.0),
                  block('h2', 40, mt=27, mb=12), para(30)]
        plan = rh.plan_layout(blocks, self.PAGE)
        self.assertTrue(plan['shrink'])
        self.assertTrue(all(px >= 250 * (1 - rh.MAX_SHRINK) - 1e-6 for px in plan['shrink'].values()))
        sim = rh.simulate(blocks, self.PAGE, plan['shrink'], set(plan['floats']), set(plan['clears']), plan['order'], set(plan['compact']))
        self.assertEqual(sim['page_of'][3], 1)

    def test_print_copy_carries_the_plan(self):
        page = str(render())
        head, lines, tail = rh._split_main(page)
        n = len(lines)
        fig_i = next(i for i, ln in enumerate(lines) if ln.startswith('<figure'))
        plan = {'order': list(range(n)), 'floats': [fig_i], 'clears': [fig_i + 2], 'shrink': {fig_i: 150.0}, 'compact': []}
        out = rh.print_copy(page, plan)
        self.assertIn('[data-pb="%d"]{float:left;width:100%%}' % fig_i, out)
        self.assertIn('[data-pb="%d"]{clear:both}' % (fig_i + 2), out)
        self.assertIn('[data-pb="%d"]>svg{max-height:150.0px!important}' % fig_i, out)
        self.assertEqual(len(rh._split_main(out)[1]), n)
        self.assertEqual(re.sub(r' data-pb="\d+"', '', '\n'.join(rh._split_main(out)[1])), '\n'.join(lines))


FAKE_CHROME = r'''#!{python}
import sys
args = sys.argv[1:]
open({log!r}, 'a').write(' '.join(args) + '\n')
if '--dump-dom' in args:
    print('<html><body><main></main><pre id="__measure">[]</pre></body></html>')
for a in args:
    if a.startswith('--print-to-pdf='):
        open(a.split('=', 1)[1], 'wb').write(b'%PDF-1.4\n%fake\n' + b'0' * 200)
'''


class PrinterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.html = self.dir / 'report.html'
        self.html.write_text(str(render()), encoding='utf-8')

    def tearDown(self):
        self.tmp.cleanup()

    def test_skipped_with_a_clear_note_when_no_chrome(self):
        self.assertIsNone(rh.find_chrome(('/nonexistent/chrome', 'no-such-browser-xyz')))
        orig = rh.find_chrome
        rh.find_chrome = lambda candidates=None: None
        try:
            r = rh.print_pdf(self.html)
        finally:
            rh.find_chrome = orig
        self.assertFalse(r.ok)
        self.assertIn('PDF skipped: no Chrome or Chromium found', r.note)

    def test_command_line_and_offline_printing(self):
        log = self.dir / 'calls.log'
        exe = self.dir / 'fake-chrome'
        exe.write_text(FAKE_CHROME.format(python=sys.executable, log=str(log)), encoding='utf-8')
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
        r = rh.print_pdf(self.html, self.dir / 'out.pdf', chrome=str(exe))
        self.assertTrue(r.ok, r.note)
        calls = log.read_text().splitlines()
        self.assertIn('--dump-dom', calls[0])                  # the layout pass measured first
        self.assertIn('--print-to-pdf=', calls[-1])
        self.assertIn('--headless=new', calls[-1])
        self.assertIn('--host-resolver-rules=MAP * ~NOTFOUND', calls[-1])
        self.assertIn('layout pass skipped', r.note)          # the fake measured nothing, so it printed in reading order
        self.assertFalse(list(self.dir.glob('.*.print.html')))
        r2 = rh.print_pdf(self.html, self.dir / 'out2.pdf', chrome=str(exe), offline=False, layout=False)
        self.assertTrue(r2.ok)
        last = log.read_text().splitlines()[-1]
        self.assertNotIn('host-resolver-rules', last)
        self.assertNotIn('--dump-dom', last)

    def test_a_failed_numbering_retry_keeps_the_earlier_unnumbered_pdf(self):
        exe = self.dir / 'fake-chrome'
        exe.write_text(FAKE_CHROME.format(python=sys.executable, log=str(self.dir / 'calls.log')), encoding='utf-8')
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
        first_page = {'contents': ['section'], 'sections': {'section': 1}, 'pages': 1, 'gaps': [0.1],
                      'empty': [], 'emptiest': None}
        run_chrome = rh._run_chrome

        def fail_second_print(command, timeout):
            if any(arg.startswith('--print-to-pdf=') and arg.endswith('print-1.pdf') for arg in command):
                raise OSError('simulated Chrome startup failure')
            return run_chrome(command, timeout)

        with patch.object(rh, '_run_chrome', side_effect=fail_second_print) as chrome, patch.object(rh, 'read_print', return_value=first_page):
            result = rh.print_pdf(self.html, self.dir / 'out.pdf', chrome=str(exe), layout=False)

        self.assertEqual(chrome.call_count, 2)
        self.assertTrue(result.ok, result.note)
        self.assertIn('kept an earlier PDF', result.note)
        self.assertFalse(result.printed['numbered'])
        self.assertTrue(Path(result.pdf).read_bytes().startswith(b'%PDF-1.4\n%fake'))

    def test_real_chrome_when_present(self):
        exe = rh.find_chrome()
        if not exe:
            self.skipTest('no Chrome or Chromium on this machine; print_pdf reports that and skips the PDF')
        r = rh.print_pdf(self.html, self.dir / 'real.pdf', chrome=exe, timeout=120)
        if not r.ok and 'sandbox' in (r.note or '').lower():
            self.skipTest('Chrome cannot start its sandbox here: ' + r.note)
        self.assertTrue(r.ok, r.note)
        data = (self.dir / 'real.pdf').read_bytes()
        self.assertTrue(data.startswith(b'%PDF-'))
        self.assertIsNotNone(r.layout)                          # the page was measured and paginated
        self.assertGreaterEqual(r.layout['after']['pages'], 1)



# ---------------------------------------------------------------- escaping of every field
EVIL = '<script>alert(1)</script><img src=x onerror=alert(2)><svg onload=alert(3)>&lt;b&gt;"\''
ALLOWED_TAGS = {'html', 'head', 'meta', 'title', 'link', 'style', 'body', 'main', 'header', 'span', 'a', 'h1', 'h2', 'h3', 'p', 'strong', 'em',
                'blockquote', 'div', 'ul', 'ol', 'li', 'nav', 'figure', 'table', 'thead', 'tbody', 'tr', 'th', 'td', 'caption', 'svg', 'desc',
                'line', 'polyline', 'polygon', 'circle', 'rect', 'path', 'text', 'g', 'footer'}


class TagAudit(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags, self.handlers, self.hrefs, self.text = [], [], [], []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        for k, v in attrs:
            if k.lower().startswith('on'):
                self.handlers.append((tag, k))
            if k == 'href':
                self.hrefs.append(v)

    def handle_data(self, data):
        self.text.append(data)


def audit(page):
    a = TagAudit()
    a.feed(str(page))
    return a


class EscapingTests(unittest.TestCase):
    def test_every_field_renders_as_text(self):
        e = EVIL
        body = """# Title %(e)s

*Meta %(e)s [[excel]]*

**Answer %(e)s**

> **Claim %(e)s** and *aside %(e)s*

[[tiles]]

## 1. Section %(e)s

Paragraph %(e)s with **bold %(e)s** and *italic %(e)s* (Exhibits {c} and {t}).

### Sub %(e)s

- Item %(e)s
- Item two

| Head %(e)s | B |
|---|---|
| Cell %(e)s | 2 |

**Exhibit {c}. Chart title %(e)s**

*Subtitle %(e)s*

[[chart:c]]

Source: Source %(e)s.

**Exhibit {t}. Table %(e)s**

[[table:t]]

Source: data %(e)s.

## 2. Two

**Exhibit {g}. Grid %(e)s**

[[table:g]]

Source: grid %(e)s.

**Exhibit {m}. Minis %(e)s**

[[chart:m]]

Source: minis %(e)s.

[[financial-appendix]]
""" % {'e': e}
        ex = {'c': rc.column_chart(['Cat %s' % e, 'B'], [{'name': 'Series %s' % e, 'values': [1, 2]}], {'label': 'Chart label %s' % e}),
              't': {'head': ['H %s' % e, 'V'], 'rows': [['Row %s' % e, '1']]},
              'g': rc.heat_grid(['R %s' % e], ['C %s' % e], [[1]], {'corner': 'Corner %s' % e, 'caption': 'Cap %s' % e}),
              'm': rc.small_multiples([{'title': 'Panel %s' % e, 'kind': 'bars', 'rows': [{'label': 'Bar %s' % e, 'value': 3}]}])}
        appendix = {'title': 'Appendix %s' % e, 'intro': 'Intro %s' % e, 'note': 'Note %s' % e,
                    'tables': [{'title': 'T %s' % e, 'head': ['H %s' % e, 'V'], 'rows': [['**Bold %s**' % e, '1']], 'source': 'Src %s' % e}]}
        page = rh.render_report(body, ex, tiles=[('V %s' % e, 'L %s' % e, 'N %s' % e)], excel='Model %s.xlsx' % e, appendix=appendix,
                                kicker='Kicker %s' % e, footer='Footer %s' % e, sources=[{'text': 'Src item %s' % e, 'url': 'https://example.com/x'}])
        a = audit(page)
        self.assertEqual(a.handlers, [])
        self.assertLessEqual(set(a.tags), ALLOWED_TAGS)
        self.assertEqual(a.tags.count('script'), 0)
        text = ''.join(a.text)
        for field in ('Title', 'Meta', 'Answer', 'Claim', 'aside', 'Section', 'Paragraph', 'bold', 'italic', 'Sub', 'Item', 'Head', 'Cell',
                      'Chart title', 'Subtitle', 'Source', 'Cat', 'Series', 'Chart label', 'Table', 'H', 'Row', 'Grid', 'R', 'C', 'Corner', 'Cap',
                      'Minis', 'Panel', 'Bar', 'Appendix', 'Intro', 'Note', 'T', 'Bold', 'Src', 'V', 'L', 'N', 'Kicker', 'Footer', 'Src item'):
            self.assertIn('%s <script>alert(1)</script>' % field, text, field)
        self.assertIn('&lt;b&gt;', text)                                  # an entity in the source stays as typed
        self.assertIn('Excel model: script><img src=x onerror=alert(2)>', text)   # a slash makes it a path: the file name is kept, as text

    def test_link_schemes_and_forms(self):
        inline = rh._Inline()
        for bad in ('javascript:alert(1)', 'JavaScript:alert(1)', ' javascript:alert(1)', 'data:text/html,x', 'vbscript:x', 'file:///etc/passwd',
                    '//evil.example/x', 'mailto:a@b.c', '#section', 'java&#115;cript:x'):
            out = inline('[x](%s)' % bad)
            self.assertNotIn('<a ', out, bad)
        self.assertIn('<a href="https://en.wikipedia.org/wiki/Walmart_(disambiguation)">W</a>', inline('[W](https://en.wikipedia.org/wiki/Walmart_(disambiguation))'))
        self.assertIn('<a href="https://example.com/a">A</a>', inline('[A](https://example.com/a "A title")'))
        self.assertIn('<a href="https://example.com/b">Walmart [WMT] 10-K</a>', inline('[Walmart [WMT] 10-K](https://example.com/b)'))
        self.assertIn('<a href="https://example.com/?a=1&amp;b=2">q</a>', inline('[q](https://example.com/?a=1&b=2)'))
        self.assertNotIn('<a ', inline('[q](https://example.com/?a="x")'))         # a quote in the address is not a link

    def test_excel_link_is_the_file_name(self):
        for given in ('/Users/someone/Research/Walmart-model.xlsx', 'file:///Users/someone/Walmart-model.xlsx', 'C:\\Users\\x\\Walmart-model.xlsx', 'Walmart-model.xlsx'):
            page = str(render(excel=given))
            self.assertIn('<a href="Walmart-model.xlsx">Walmart-model.xlsx</a>', page, given)
            self.assertNotIn('someone', page)
        with self.assertRaises(rh.ReportError):
            render(excel='javascript:alert(1)')

    def test_html_string_exhibits_and_classes_are_checked(self):
        body = '# T\n\n**Exhibit {a}. A**\n\n[[chart:a]]\n\nSource: x.\n'
        with self.assertRaises(rh.ReportError):
            rh.render_report(body, {'a': '<div onclick="x()">x</div>'})
        with self.assertRaises(rh.ReportError):
            rh.render_report(body, {'a': '<svg><script>x</script></svg>'})
        with self.assertRaises(rh.ReportError):
            rh.appendix_html({'tables': [{'title': 't', 'head': ['a'], 'rows': [['1']], 'cls': 'wide" onmouseover="x'}]})
        with self.assertRaises(rh.ReportError):
            rh.table_html(['a'], [['1']], {'align': ['r" onclick="x']})


class DataTableTests(unittest.TestCase):
    def test_cells_from_data_stay_text(self):
        h = rh.table_html(['Name', 'Note'], [['[click](https://phish.example/login) **Kroger**', '*x*'], ['**Total**', '2']])
        self.assertNotIn('<a ', h)
        self.assertIn('[click](https://phish.example/login) **Kroger**', h)
        self.assertIn('<td><strong>Total</strong></td>', h)                  # a cell wrapped whole in ** is bold
        self.assertIn('<a href="https://x.example/a">a</a>', rh.table_html(['h'], [['[a](https://x.example/a)']], {'markdown': True}))

    def test_ragged_rows_are_reported_and_nothing_is_lost(self):
        body = '# T\n\n| a | b |\n|---|---|\n| 1 | 2 | 3 |\n| 4 |\n'
        with self.assertRaises(rh.ReportError):
            rh.render_report(body)
        rep = rh.render_report(body, strict=False)
        self.assertEqual(len([p for p in rep.problems if 'cells under 2 column heads' in p]), 2)
        self.assertIn('<td class="r">3</td>', rep)


class MalformedBodyTests(unittest.TestCase):
    def problems(self, body, exhibits=None):
        with self.assertRaises(rh.ReportError):
            rh.render_report(body, exhibits or {})
        return rh.render_report(body, exhibits or {}, strict=False).problems

    def chart(self):
        return exhibits()['record']

    def test_exhibit_titles_in_the_wrong_form(self):
        for title in ('**Exhibit 1: Title**', '**Exhibit 1 - Title**', '**Exhibit 1.**'):
            ps = self.problems('# T\n\n%s\n\n[[chart:a]]\n\nSource: x.\n' % title, {'a': self.chart()})
            self.assertTrue(any('looks like an exhibit title' in p for p in ps), (title, ps))
        with self.assertRaises(rh.ReportError):
            rh.render_report('# T\n\n**Exhibit {Rev}. Title**\n\n[[chart:rev]]\n\nSource: x.\n', {'rev': self.chart()})
        with self.assertRaises(rh.ReportError):
            rh.number_exhibits('**Exhibit {a}. A**\n\nSee Exhibits {a} and {B}.\n')

    def test_loose_and_unknown_placeholders_and_unbalanced_bold(self):
        ps = self.problems('# T\n\nText.\n\n[[chart:a]]\n', {'a': self.chart()})
        self.assertTrue(any('outside an exhibit' in p for p in ps))
        ps = self.problems('# T\n\n[[Chart:Rev]]\n')
        self.assertTrue(any('unknown placeholder' in p for p in ps))
        ps = self.problems('# T\n\nA **bold claim that never closes.\n')
        self.assertTrue(any('unbalanced **' in p for p in ps))

    def test_keys_resolve_only_in_exhibit_references(self):
        body = ('# T\n\n**Exhibit {a}. A**\n\n[[chart:a]]\n\nSource: x.\n\n**Exhibit {b}. B**\n\n[[chart:b]]\n\nSource: y.\n\n'
                '**Exhibit {c}. C**\n\n[[chart:c]]\n\nSource: z.\n\nSee Exhibits {a} and {b}, Exhibits {a} to {c}, and Exhibits {a}, {b} and {c}.\n')
        ch = self.chart()
        two = rc.line_chart(['A', 'B'], [{'name': 'S', 'values': [1, 2]}])
        three = rc.line_chart(['A', 'B'], [{'name': 'S', 'values': [2, 1]}])
        text, mapping = rh.number_exhibits(body)
        self.assertIn('See Exhibits 1 and 2, Exhibits 1 to 3, and Exhibits 1, 2 and 3.', text)
        ps = self.problems(body.replace('See Exhibits', 'The set {a} and Exhibits'), {'a': ch, 'b': two, 'c': three})
        self.assertTrue(any('not an exhibit reference' in p for p in ps))
        self.assertIn('The set {a}', rh.number_exhibits(body.replace('See Exhibits', 'The set {a} and Exhibits'))[0])

    def test_sections_in_order_and_source_without_a_space(self):
        ps = self.problems('# T\n\n## 1. A\n\nx\n\n## 2. B\n\nx\n\n## 5. C\n\nx\n')
        self.assertTrue(any('not numbered 1 to 3' in p for p in ps))
        ps = self.problems('# T\n\n## 1. A\n\nx\n\n## Interlude\n\nx\n\n## 2. B\n\nx\n')
        self.assertTrue(any('has no number' in p for p in ps))
        rep = rh.render_report('# T\n\n**Exhibit {a}. A**\n\n[[chart:a]]\n\nSource:x.\n', {'a': self.chart()})
        self.assertEqual(rep.problems, [])

    def test_one_chart_in_two_exhibits(self):
        body = '# T\n\n**Exhibit {a}. A**\n\n[[chart:a]]\n\nSource: x.\n\n**Exhibit {b}. B**\n\n[[chart:a]]\n\nSource: y.\n'
        ps = self.problems(body, {'a': self.chart()})
        self.assertTrue(any('same chart' in p for p in ps))
        page = str(rh.render_report(body, {'a': self.chart()}, strict=False))
        ids = re.findall(r' id="([^"]+)"', page)
        self.assertEqual(len(ids), len(set(ids)))


class BoldShareTests(unittest.TestCase):
    def test_labels_and_meta_line_are_not_body_words(self):
        body = '# Title\n\n*Meta line with five words.*\n\n**The answer**\n\n> **One two three.** four five\n\n## 1. A\n\nPlain ** spaced ** text.\n'
        r = rh.bold_share(body)
        opening = r['sections'][0]
        self.assertEqual((opening['words'], opening['bold_words']), (5, 3))
        self.assertEqual(r['sections'][1]['bold_words'], 0)


class PrintCssTests(unittest.TestCase):
    def print_block(self):
        css = rh.page_css()
        return css[css.index('@media print{'):]

    def test_print_rules(self):
        p = self.print_block()
        self.assertIn('.exhibit{break-inside:avoid', p)
        self.assertIn('.exhibit.long{break-inside:auto}', p)
        for tag in ('h2', 'h3'):                                          # neither a section heading nor a sub-heading may split or stand alone
            rule = re.search(r'(?<![a-z0-9-])%s\{[^}]*\}' % tag, p).group(0)
            self.assertIn('break-after:avoid', rule, tag)
            self.assertIn('break-inside:avoid', rule, tag)
        self.assertIn('thead{display:table-header-group', p)
        self.assertIn('@bottom-center{content:counter(page)', p)
        self.assertIn('font-variant-ligatures:none', p)
        self.assertIn('.toc .pg{display:inline', p)

    def test_no_print_type_under_seven_points(self):
        sizes = [float(x) for x in re.findall(r'font-size:([\d.]+)pt', self.print_block())]
        self.assertTrue(sizes)
        self.assertGreaterEqual(min(sizes), rh.MIN_PRINT_PT)

    def test_charts_print_large_enough_and_have_a_phone_copy(self):
        page = str(render())
        self.assertIn('<svg class="dk"', page)
        self.assertIn('<svg class="ph"', page)
        tall = rc.line_chart(['A', 'B', 'C'], [{'name': 'S', 'values': [1, 2, 3]}], {'height': 300})
        style, minh, pt = rh._print_fit(tall)
        self.assertIn('--pmin', style)
        self.assertGreaterEqual(pt, rh.MIN_PRINT_PT)
        small = rc.small_multiples([{'title': 't', 'x_labels': ['a', 'b'], 'series': [{'name': 's', 'values': [1, 2]}], 'spec': {'width': 400}}] * 3)
        html = rh._exhibit_inner(small, rh._Inline())[0]
        self.assertIn('--mini-cols-print:', html)


def table_block(rows, row_h=20.0, head=60.0, tail=20.0, appx=False):
    rs = [[head + k * row_h, row_h] for k in range(rows)]
    return block('figure', head + rows * row_h + tail, 'exhibit tbl' + (' appx wide' if appx else '') + (' long' if rows > 15 else ''),
                 mt=15, mb=16, rows=rs, thead=22.0)


class FlowLayoutTests(unittest.TestCase):
    PAGE = 1000.0

    def test_a_long_table_starts_where_it_falls_and_repeats_its_header(self):
        blocks = [para(20), table_block(60)]                       # 400 px of text, then a 1,280 px table
        sim = rh.simulate(blocks, self.PAGE, flow={1})
        self.assertEqual(sim['page_of'][1], 1)
        self.assertEqual(sim['flow_pages'][1], (1, 2))
        self.assertLess(max(sim['gaps'][:-1]), 0.05 * self.PAGE)
        self.assertEqual(sim['flow_breaks'], [])

    def test_a_flowing_table_needs_room_for_three_rows(self):
        blocks = [para(46), table_block(60)]                       # 920 px of text: only the head and one row would fit
        sim = rh.simulate(blocks, self.PAGE, flow={1})
        self.assertEqual(sim['page_of'][1], 2)
        self.assertEqual(sim['flow_breaks'], [1])

    def test_planner_flows_a_table_only_when_moving_it_leaves_a_fifth_empty(self):
        plan = rh.plan_layout([para(20), table_block(30), para(10)], self.PAGE)   # a 680 px table after 400 px: 60% would be left empty
        self.assertIn(1, plan['flow'])
        self.assertEqual(plan['empty'], [])
        plan = rh.plan_layout([para(42), table_block(28), para(10)], self.PAGE)   # moving it leaves 15% empty: kept whole
        self.assertNotIn(1, plan['flow'])
        plan = rh.plan_layout([para(5), table_block(70)], self.PAGE)              # taller than a page: always flows
        self.assertIn(1, plan['flow'])

    def test_empty_pages_spare_a_sections_last_page(self):
        blocks = [para(30), block('h2', 40, mt=27, mb=12), fig(700), para(30), fig(700)]
        sim = rh.simulate(blocks, self.PAGE)
        empty = [p for p, _ in rh.empty_pages(sim, blocks, self.PAGE)]
        self.assertGreater(sim['gaps'][0], 0.2 * self.PAGE)      # page 1 ends its section: the heading opens page 2
        self.assertNotIn(1, empty)
        self.assertIn(3, empty)                                  # page 3 is left 60% empty inside a section

    def test_a_fixed_break_opens_a_page_and_ends_the_one_before(self):
        """The contents list opens page 2 (nav.toc{break-before:page}, house style v0.10): the plan puts it there, as
        Chrome does, and the front matter's short page 1 is that part's last page, not a gap mid-section."""
        self.assertIn('it.pb=1', rh.MEASURE_JS)
        blocks = [block('h1', 60), para(5), block('nav', 120, 'toc', pb=1), block('h2', 40, mt=27, mb=12), para(10)]
        sim = rh.simulate(blocks, self.PAGE)
        self.assertEqual(sim['page_of'][2], 2)
        self.assertEqual(sim['page_of'][1], 1)
        self.assertGreater(sim['gaps'][0], 0.8 * self.PAGE)
        self.assertEqual(rh.empty_pages(sim, blocks, self.PAGE), [])
        self.assertEqual(rh.simulate([dict(b, pb=0) for b in blocks], self.PAGE)['pages'], 1)

    def test_charts_never_shrink_below_their_type_floor(self):
        blocks = [para(10), fig(300, id='exhibit-1', svg=250.0, minh=240.0), fig(300, id='exhibit-2', svg=250.0, minh=240.0),
                  fig(300, id='exhibit-3', svg=250.0, minh=240.0), block('h2', 40, mt=27, mb=12), para(30)]
        plan = rh.plan_layout(blocks, self.PAGE)
        self.assertTrue(all(px >= 240.0 - 1e-6 for px in plan['shrink'].values()))

    def test_print_copy_carries_flowing_tables_and_contents_pages(self):
        """A table that flows breaks between rows and keeps its first FLOW_MIN_ROWS rows together; where the plan predicts it
        starts a page (flow_breaks), the print copy forces no break: Chrome places it."""
        page = str(render())
        head, lines, tail = rh._split_main(page)
        h2 = [i for i, ln in enumerate(lines) if ln.startswith('<h2 id="')]
        tbl = next(i for i, ln in enumerate(lines) if ln.startswith('<figure class="exhibit tbl'))
        plan = {'order': list(range(len(lines))), 'floats': [], 'clears': [], 'shrink': {}, 'compact': [tbl], 'flow': [tbl], 'flow_breaks': [tbl],
                'page_of': {i: 3 + k for k, i in enumerate(h2)}}
        out = rh.print_copy(page, plan)
        self.assertIn('[data-pb="%d"]{break-inside:auto!important}' % tbl, out)
        self.assertIn('[data-pb="%d"] tbody>tr:nth-child(-n+%d){break-after:avoid}' % (tbl, rh.FLOW_MIN_ROWS - 1), out)
        # No break is forced from the predicted layout; the one fixed break, the contents list opening page 2
        # (house style v0.10's first pages), is a design rule, not a prediction.
        self.assertNotRegex(out, r'\[data-pb="\d+"\]\{break-before:page\}')
        nav = re.search(r'<nav[^>]*class="toc".*?</nav>', out).group(0)
        self.assertNotIn('class="pg"', nav)                    # never the plan's prediction: print_pdf reads the pages from the PDF
        ids = [re.match(r'^<h2 id="([^"]+)"', lines[i]).group(1) for i in h2]
        self.assertEqual(rh.planned_pages(page, plan), {sid: 3 + k for k, sid in enumerate(ids)})
        out = rh.print_copy(page, plan, rh.planned_pages(page, plan))
        nav = re.search(r'<nav[^>]*class="toc".*?</nav>', out).group(0)
        self.assertEqual(re.findall(r'<span class="pg">(\d+)</span>', nav)[:2], ['3', '4'])


class ReviewTwoMinorTests(unittest.TestCase):
    """The second review's minor findings in the page renderer: raw HTML exhibits, newlines, appendix asterisks, images,
    and the measuring copy's content security policy."""
    BODY = '# T\n\n**Exhibit {a}. A**\n\n[[chart:a]]\n\nSource: x.\n'

    def test_raw_html_exhibits_pass_an_allowlist_and_are_rebuilt(self):
        for evil in ('<svg/onload=alert(1)>', '<img/src=x/onerror=alert(1)>', '<a href="java&#115;cript:alert(1)">x</a>',
                     '<div style="background:url(https://x.example/a.png)">x</div>', '<scr<script>ipt>alert(1)</script>',
                     '<svg><use href="https://x.example/s.svg#a"/></svg>', '<!DOCTYPE html><p>x</p>', '<iframe src="https://x.example"></iframe>'):
            with self.assertRaises(rh.ReportError, msg=evil):
                rh.render_report(self.BODY, {'a': evil})
        ok = '<table><tr><td class="r" title="a &quot;q&quot;">1 &amp; 2<!-- note --></td></tr></table>'
        page = str(rh.render_report(self.BODY, {'a': ok}))
        self.assertIn('<table><tr><td class="r" title="a &quot;q&quot;">1 &amp; 2</td></tr></table>', page)
        svg = '<svg viewBox="0 0 10 10"><rect x="1" y="1" width="2" height="2" fill="url(#g)"/></svg>'
        self.assertIn('<rect x="1" y="1" width="2" height="2" fill="url(#g)"/>', str(rh.render_report(self.BODY, {'a': svg})))

    def test_newlines_in_cells_tiles_and_footer_keep_one_block_per_line(self):
        body = '# T\n\n[[tiles]]\n\n## 1. A\n\nText.\n\n**Exhibit {t}. A table**\n\n[[table:t]]\n\nSource: x.\n'
        page = str(rh.render_report(body, {'t': {'head': ['a\nb', 'c'], 'rows': [['line one\nline two', '1\r\n2']]}},
                                    tiles=[('$1\n2', 'a\nb', 'c')], footer='one\ntwo', kicker='k\nk'))
        _, lines, _ = rh._split_main(page)
        self.assertTrue(all(re.match(r'^<(header|h1|div|h2|p|figure|footer|nav|ul|ol|blockquote)\b', ln) for ln in lines), lines)
        self.assertIn('line one line two', page)
        self.assertIn('<footer>one two</footer>', page)

    def test_appendix_first_cells_keep_their_asterisks(self):
        ap = rh.appendix_html({'tables': [{'title': 'T', 'head': ['a', 'b'], 'rows': [['**Revenue**', '1'], ['Adjusted EBITDA*', '2'], ['**Bold row', '3']]}]})
        self.assertEqual(re.findall(r'<tr><td>(.*?)</td>', ap), ['<strong>Revenue</strong>', 'Adjusted EBITDA*', '<strong>Bold row</strong>'])

    def test_image_syntax_prints_its_alt_text(self):
        page = str(rh.render_report('# T\n\n## 1. A\n\nSee ![the chart](https://x.example/a.png) here.\n'))
        self.assertIn('<p>See the chart here.</p>', page)
        self.assertNotIn('x.example', page)

    def test_the_measuring_copy_keeps_the_policy_and_runs_only_its_own_script(self):
        page = str(render())
        probe, _ = rh._measure_page(page)
        meta = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]*)"', probe).group(1)
        policy = rh._html.unescape(meta)
        self.assertIn("default-src 'none'", policy)
        nonce = re.search(r"script-src 'nonce-([0-9a-f]{24})'", policy).group(1)
        self.assertNotIn('unsafe-inline', policy.split('script-src')[1])
        self.assertEqual(re.findall(r'<script\b[^>]*>', probe), ['<script nonce="%s">' % nonce])
        self.assertNotEqual(nonce, re.search(r"nonce-([0-9a-f]{24})", rh._html.unescape(rh._measure_page(page)[0])).group(1))


class PdfLinkTests(unittest.TestCase):
    def test_local_links_become_relative_at_the_same_length(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            uri = (base.resolve().as_uri() + '/Walmart-model.xlsx').encode()
            raw = b'%PDF-1.4\n1 0 obj\n<</A <</S /URI /URI (' + uri + b')>> >>\nendobj\n2 0 obj\n<</A <</S /URI /URI (https://www.sec.gov/x)>> >>\nendobj\n'
            pdf = base / 'x.pdf'
            pdf.write_bytes(raw)
            self.assertEqual(rh._relative_pdf_links(pdf, base), 1)
            out = pdf.read_bytes()
            self.assertEqual(len(out), len(raw))
            self.assertIn(b'/URI (Walmart-model.xlsx)', out)
            self.assertNotIn(b'file:', out)
            self.assertIn(b'/URI (https://www.sec.gov/x)', out)


class ReviewThreeTests(unittest.TestCase):
    """The third review's page-renderer findings, and the rules its surviving mutations showed untested."""
    EX = '# T\n\n## 1. A\n\n**Exhibit {a}. A**\n\n[[chart:a]]\n\nSource: x.\n'

    def inner(self, chart):
        ctx = {'ids': {}, 'warnings': [], 'problems': [], 'label': 'Exhibit 1', 'used': set()}
        return rh._exhibit_inner(chart, rh._Inline(), ctx)[0], ctx

    def test_a_chart_refused_at_phone_width_shows_its_table_on_a_phone(self):          # R3-1, the last step
        chart = rc.hbar_chart([{'label': 'Row', 'value': 5, 'text': 'a value label far too long for a phone, sixty characters!'}])
        with self.assertRaises(rc.ChartError):
            chart.redraw(width=rc.PHONE_WIDTH)
        html, _ = self.inner(chart)
        self.assertIn('<svg class="dk"', html)
        self.assertNotIn('<svg class="ph"', html)
        self.assertIn('<div class="ph-tbl table" aria-hidden="true"><table class="">', html)
        self.assertIn('a value label far too long', html.split('ph-tbl')[1])
        css = rh.page_css()
        self.assertIn('.chart .ph-tbl{display:none}', css[:css.index('@media')])
        self.assertIn('.chart>.ph-tbl{display:block', css[css.index('@media (max-width:520px)'):])
        self.assertIn('.chart .ph-tbl{display:none!important}', css[css.index('@media print'):])

    def test_the_phone_copy_is_hidden_on_a_desktop_and_in_print(self):               # M21
        css = rh.page_css()
        screen, phone, prt = css[:css.index('@media')], css[css.index('@media (max-width:520px)'):], css[css.index('@media print'):]
        self.assertIn('.chart svg.ph{display:none}', screen)
        self.assertNotRegex(screen, r'svg\.ph\{display:block')
        self.assertIn('.chart>svg.dk{display:none}.chart>svg.ph{display:block}', phone)
        self.assertIn('.chart svg.ph,.chart .ph-tbl{display:none!important}.chart svg.dk{display:block!important}', prt)

    def test_type_under_seven_points_is_reported(self):                                # M18
        _, ctx = self.inner(rc.line_chart(['a', 'b'], [{'name': 'S', 'values': [1, 2]}], {'width': 1600}))
        self.assertTrue(any('under 7 pt' in p for p in ctx['problems']), ctx['problems'])
        _, ctx = self.inner(rc.line_chart(['a', 'b'], [{'name': 'S', 'values': [1, 2]}]))
        self.assertEqual(ctx['problems'], [])

    def test_a_chart_taller_than_a_page_is_reported(self):                             # R3-10
        tall = rc.hbar_chart([{'label': 'Row %d' % i, 'value': i + 1} for i in range(70)])
        _, ctx = self.inner(tall)
        self.assertTrue(any('more than a page' in p for p in ctx['problems']), ctx['problems'])
        _, ctx = self.inner(rc.hbar_chart([{'label': 'Row %d' % i, 'value': i + 1} for i in range(12)]))
        self.assertEqual(ctx['problems'], [])

    def test_a_heading_at_the_foot_of_a_page_is_numbered_overleaf(self):              # M15
        bottom = rh.PAGE['bottom_mm'] / 25.4 * 72

        class Fake:
            def __init__(self, path):
                pass

            def pages(self):
                return [1, 2, 3]

            def dests(self):
                return {'foot': (1, bottom + 1.0), 'body': (1, bottom + 200.0), 'last': (3, bottom + 1.0)}

            def lines(self, page):
                return []
        real = rh._PrintedPDF
        rh._PrintedPDF = Fake
        try:
            read = rh.read_print('x.pdf')
        finally:
            rh._PrintedPDF = real
        self.assertEqual(read['sections'], {'foot': 2, 'body': 1, 'last': 3})

    def test_placeholders_inside_text_are_reported(self):                              # R3-7
        r = rh.render_body('# T\n\nSee the [[excel]] model and [[chart:zz]] inline.\n', strict=False)[1]
        self.assertTrue(any('[[chart:zz]]' in p and 'prints as typed' in p for p in r['problems']), r['problems'])
        self.assertTrue(any('no Excel model' in p for p in r['problems']), r['problems'])
        r = rh.render_body('# T\n\nSee the [[excel]] model.\n', excel='M.xlsx', strict=False)[1]
        self.assertEqual(r['problems'], [])
        with self.assertRaises(rh.ReportError):
            rh.render_body('# T\n\nSee [[tiles]] here.\n')

    def test_sources_cannot_add_structure(self):                                       # R3-8
        body = BODY.split('## Sources')[0]
        page = render(body, sources=[{'group': 'Filings\n## 9. Injected heading', 'items': [
            {'text': 'A title\n\n**Exhibit {zz}. Fake**', 'url': 'https://example.com/a b', 'note': 'note\n\n- item'},
            {'text': 'Unbalanced', 'url': 'https://en.wikipedia.org/wiki/A_(b'}, {'text': 'Not a web address', 'url': 'mailto:a@b.c'}]}])
        self.assertNotIn('Injected heading', ' '.join(t for _, _, t in page.sections))
        self.assertEqual(len(page.exhibits), len(render().exhibits))
        self.assertIn('<a href="https://example.com/a%20b">A title <strong>Exhibit {zz}. Fake</strong></a>, note - item', page)
        self.assertIn('<a href="https://en.wikipedia.org/wiki/A_(b">Unbalanced</a>', page)
        self.assertIn('Not a web address (mailto:a@b.c)', page)
        self.assertIn('<p><strong>Filings ## 9. Injected heading</strong></p>', page)

    def test_printed_contents_wrap_long_headings(self):                               # R3-9
        prt = rh.page_css()[rh.page_css().index('@media print'):]
        toc = re.search(r'\.toc li\{[^}]*\}', prt).group(0)
        self.assertNotIn('ellipsis', toc)
        self.assertNotIn('nowrap', toc)

    def test_no_two_elements_share_an_id(self):                                        # R3-14
        page = str(render('# T\n\n## Financial appendix\n\nText.\n\n## Exhibit 1\n\n**Exhibit {a}. A**\n\n[[chart:a]]\n\nSource: x.\n\n[[financial-appendix]]\n',
                          strict=False) if False else rh.render_report(
            '# T\n\n## Financial appendix\n\nText.\n\n## Exhibit 1\n\n**Exhibit {a}. A**\n\n[[chart:a]]\n\nSource: x.\n\n[[financial-appendix]]\n',
            {'a': rc.column_chart(['A', 'B'], [{'name': 'S', 'values': [1, 2]}])}, appendix=APPENDIX))
        ids = re.findall(r'\sid="([^"]+)"', page)
        self.assertEqual(len(ids), len(set(ids)), sorted(i for i in ids if ids.count(i) > 1))
        self.assertIn('<h2 id="financial-appendix-2" class="plain">Financial appendix</h2>', page)
        self.assertIn('href="#financial-appendix-2"', page)
        self.assertIn('id="exhibit-1-section"', page)

    def test_html_exhibits_may_not_cover_the_page_or_take_an_id(self):               # R3-15
        for style in ('position:fixed;top:0', 'position: sticky', 'POSITION:absolute'):
            with self.assertRaises(rh.ReportError):
                rh.render_report(self.EX, {'a': '<div style="%s">x</div>' % style})
        r = rh.render_report(self.EX, {'a': '<table id="1-a"><tr><td>x</td></tr></table>'}, strict=False)
        self.assertTrue(any('"1-a"' in p for p in r.problems), r.problems)
        r = rh.render_report(self.EX, {'a': '<table id="exhibit-3"><tr><td>x</td></tr></table>'}, strict=False)
        self.assertTrue(any('"exhibit-3"' in p for p in r.problems), r.problems)
        self.assertEqual(rh.render_report(self.EX, {'a': '<table id="own"><tr><td>x</td></tr></table>'}, strict=False).problems, [])

    def test_workbook_names_are_encoded_in_their_link(self):                         # R3-16
        name, href = rh._excel_link('Model v3#2 ?final 100%.xlsx')
        self.assertEqual(name, 'Model v3#2 ?final 100%.xlsx')
        self.assertEqual(href, 'Model v3%232 %3Ffinal 100%25.xlsx')

    def test_a_new_delimiter_starts_a_new_list(self):                                 # R3-17
        b = rh.parse('1. a\n2. b\n3. c\n\n5) d\n6) e\n')
        self.assertEqual([(x[0], x[2], len(x[3])) for x in b], [('list', 1, 3), ('list', 5, 2)])
        self.assertIn('<ol start="5">', str(rh.render_report('# T\n\n1. a\n2. b\n\n5) d\n6) e\n')))



class HeadingKeepTests(unittest.TestCase):
    """No heading (a section, appendix or sub-heading) ends a page without at least the first piece of what follows it.
    Pages exist only in print: the desktop and phone copies scroll. The rule is checked in the planner at three page
    heights, in the print copy it writes, in the PDF read-back, and (test_report_print) on real prints."""

    def layouts(self, seed, n=40):
        rnd = __import__('random').Random(seed)
        blocks = []
        for _ in range(n):
            r = rnd.random()
            if r < 0.2:
                blocks.append(block('h2', rnd.choice([30, 56]), mt=20, mb=10, id='s%d' % len(blocks)))
                if rnd.random() < 0.3:
                    blocks.append(block('h3', 22, mt=12, mb=6))
            elif r < 0.55:
                blocks.append(para(rnd.randint(1, 14)))
            elif r < 0.7:
                blocks.append(block('ul', 0, items=[[k * 24.0, 24.0] for k in range(rnd.randint(1, 6))]))
                blocks[-1]['h'] = blocks[-1]['items'][-1][0] + 24.0
            elif r < 0.85:
                blocks.append(fig(rnd.randint(120, 420), svg=200.0))
            else:
                blocks.append(table_block(rnd.randint(2, 40)))
        return blocks

    def check(self, blocks, sim, order=None, floats=()):
        order = list(range(len(blocks))) if order is None else order
        for pos, i in enumerate(order[:-1]):
            if rh._kind(blocks[i]) != 'h':
                continue
            nxt = next((j for j in order[pos + 1:] if j not in floats), None)
            if nxt is not None:
                self.assertEqual(sim['page_of'][nxt], sim['page_of'][i], (i, nxt, sim['page_of'][i]))

    def test_the_planner_never_leaves_a_heading_at_a_page_foot(self):
        checked = 0
        for page_h in (850.0, 1000.0, 1150.0):
            for seed in range(60):
                blocks = self.layouts(seed)
                flow = {i for i, b in enumerate(blocks) if rh._is_table(b) and len(b['rows']) > 15}
                self.check(blocks, rh.simulate(blocks, page_h, flow=flow))
                plan = rh.plan_layout(blocks, page_h)
                sim = rh.simulate(blocks, page_h, plan['shrink'], plan['floats'], plan['clears'], plan['order'], plan['compact'], plan['flow'],
                                  plan['keeps'], plan['keep_next'])
                self.check(blocks, sim, plan['order'], set(plan['floats']))
                self.assertEqual(sorted(sim['head_breaks']), plan['head_breaks'])
                for g in plan['keeps']:                  # a group is short: moving it whole leaves at most KEEP_MAX of a page
                    tall = sum(blocks[j]['h'] for j in g) + sum(max(blocks[a]['mb'], blocks[c]['mt']) for a, c in zip(g, g[1:]))
                    self.assertLessEqual(tall, rh.KEEP_MAX * page_h + 1e-6, g)
                    self.assertEqual(len(set(sim['page_of'][j] for j in g)), 1, g)
                checked += 1
        self.assertEqual(checked, 180)

    def test_a_heading_whose_content_moves_goes_with_it(self):
        blocks = [para(45), block('h2', 30, mt=20, mb=10), block('h3', 20, mt=10, mb=6), para(10)]
        sim = rh.simulate(blocks, 1000.0)
        self.assertEqual([sim['page_of'][i] for i in range(4)], [1, 2, 2, 2])
        self.assertEqual(sim['head_breaks'], [1])
        # an appendix heading above a short table that does not fit
        blocks = [para(44), block('h2', 30, 'plain', mt=20, mb=10), table_block(3, appx=True)]
        sim = rh.simulate(blocks, 1000.0, flow={2})
        self.assertEqual([sim['page_of'][i] for i in range(3)], [1, 2, 2])
        self.assertEqual((sim['head_breaks'], sim['flow_breaks']), ([1], []))   # the page break goes before the heading, not the table

    def test_the_print_copy_forces_no_break_from_the_prediction(self):
        """A heading the plan predicts will open a page (head_breaks) gets no forced break: a forced break placed from a
        prediction leaves a near-blank page when Chrome breaks a block differently. Only a heading the printed PDF showed alone
        at a page's foot (plan['forced']) opens a page; the heading and the short block it introduces are kept together."""
        page = str(render())
        _, lines, _ = rh._split_main(page)
        h = next(i for i, ln in enumerate(lines) if ln.startswith('<h2 id="financial-appendix"'))
        plan = {'order': list(range(len(lines))), 'floats': [], 'clears': [], 'shrink': {}, 'head_breaks': [h], 'flow_breaks': [h + 1]}
        self.assertNotRegex(rh.print_copy(page, plan), r'\[data-pb="\d+"\]\{break-before:page\}')
        self.assertIn('[data-pb="%d"]{break-before:page}' % h, rh.print_copy(page, dict(plan, forced=[h])))
        out = rh.print_copy(page, dict(plan, keeps=[[h, h + 1]], keep_next=[h]))
        self.assertIn('<div class="pb-keep pb-next"><h2 data-pb="%d"' % h, out)
        self.assertIn('.pb-keep{break-inside:avoid}.pb-next{break-after:avoid}', out)
        self.assertEqual(re.sub(r' data-pb="\d+"|<div class="pb-keep[^"]*">|</div>(?=\n|$)', '', '\n'.join(rh._split_main(out)[1])).count('<h2'),
                         page.count('<h2'))

    def test_the_read_back_finds_a_heading_alone_at_a_page_foot(self):
        bottom = rh.PAGE['bottom_mm'] / 25.4 * 72
        text = lambda y, size=10.4, t='Text': {'y': y, 'size': size, 'text': t, 'x': 50.0}
        alone = [text(700), text(686), text(bottom + 40, 13, 'Financial appendix'), text(bottom - 20, 8, '7')]
        below = [text(700), text(bottom + 60, 13, 'Financial appendix'), text(bottom + 40), text(bottom - 20, 8, '7')]
        wrapped = [text(bottom + 60, 13, 'A long section'), text(bottom + 44, 13, 'heading'), text(bottom - 20, 8, '7')]
        self.assertTrue(rh._stranded(alone, bottom + 54, bottom))
        self.assertFalse(rh._stranded(below, bottom + 74, bottom))
        self.assertTrue(rh._stranded(wrapped, bottom + 74, bottom))

        class Fake:
            def __init__(self, path):
                pass

            def pages(self):
                return [1, 2]

            def dests(self):
                return {'financial-appendix': (1, bottom + 54)}

            def lines(self, page):
                return alone if page == 1 else [text(700)]
        real = rh._PrintedPDF
        rh._PrintedPDF = Fake
        try:
            read = rh.read_print('x.pdf')
        finally:
            rh._PrintedPDF = real
        self.assertEqual(read['stranded'], ['financial-appendix'])
        self.assertEqual(rh._print_score(read)[1], 1)                      # a print with a stranded heading scores worse
        self.assertEqual(rh._heading_blocks(str(render()), {'financial-appendix'}),
                         {i for i, ln in enumerate(rh._split_main(str(render()))[1]) if ln.startswith('<h2 id="financial-appendix"')})


class ChromeLaunchTests(unittest.TestCase):
    """Headless Chrome is launched one at a time on a machine (a lock file), and once more when it crashes on its way out."""

    def fake(self, folder, body):
        exe = Path(folder) / 'chrome'
        exe.write_text('#!/bin/sh\n' + body)
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
        return str(exe)

    def test_one_retry_after_a_teardown_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            mark = Path(tmp) / 'ran-once'
            exe = self.fake(tmp, 'if [ -f "%s" ]; then echo "<pre>ok</pre>"; exit 0; fi\ntouch "%s"\necho "Teardown watchdog expired" >&2\nexit 1\n' % (mark, mark))
            real = rh.CHROME_LOCK
            rh.CHROME_LOCK = str(Path(tmp) / 'chrome.lock')               # not the machine's lock, which a real print may hold
            try:
                proc = rh._run_chrome([exe, '--user-data-dir=%s/p' % tmp, '--dump-dom', 'x'], 30)
                self.assertEqual(proc.returncode, 0)
                self.assertIn('ok', proc.stdout)
                other = self.fake(tmp, 'echo "some other failure" >&2\nexit 3\n')
                self.assertEqual(rh._run_chrome([other, '--dump-dom', 'x'], 30).returncode, 3)      # not that crash: no retry
            finally:
                rh.CHROME_LOCK = real

    def test_launches_are_serialised(self):
        import threading
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 'log'
            exe = self.fake(tmp, 'echo start >> "%s"\nsleep 0.4\necho end >> "%s"\necho "<pre>x</pre>"\n' % (log, log))
            real = rh.CHROME_LOCK
            rh.CHROME_LOCK = str(Path(tmp) / 'chrome.lock')
            try:
                ts = [threading.Thread(target=rh._run_chrome, args=([exe, '--dump-dom', 'x'], 30)) for _ in range(3)]
                for t in ts:
                    t.start()
                for t in ts:
                    t.join()
            finally:
                rh.CHROME_LOCK = real
            self.assertEqual(log.read_text().split(), ['start', 'end'] * 3)



class RenderFourTests(unittest.TestCase):
    """Review render-4: no sideways scroll, no forced break from a prediction, the house face in print, and a direct
    test at each boundary whose mutant no test noticed."""
    PAGE = 1000.0

    # MAJOR 3: the reading copy never scrolls sideways
    def test_hidden_tables_sit_in_a_box_that_clips_them(self):
        page = str(render())
        self.assertNotIn('<table class="sr-only"', page)
        self.assertEqual(page.count('<div class="sr-only"><table class="sr-data"'), page.count('class="sr-data"'))
        css = rh.page_css()
        self.assertRegex(css, r'\.sr-only\{position:absolute!important;width:1px;height:1px;[^}]*overflow:hidden')
        self.assertRegex(css, r'h1,h2,h3,p,li,[^{]*\{overflow-wrap:anywhere\}')
        self.assertIn('table:not(.sr-only):not(.sr-data) tbody tr', rh.MEASURE_JS)   # the layout pass measures only visible rows

    # MAJOR 2: keep groups, no forced break from the plan
    def test_a_heading_is_grouped_with_the_short_block_it_introduces(self):
        H = lambda: block('h2', 40, mt=27, mb=12)
        blocks = [para(10), H(), fig(200), para(10), H(), para(2), fig(150), para(10), H(), para(14), H(), fig(500)]
        groups = rh._keep_groups(blocks, self.PAGE)
        self.assertIn([1, 2], groups)                     # heading and exhibit
        self.assertIn([4, 5, 6], groups)                  # heading, a two-line lead-in and the exhibit it introduces
        self.assertFalse([g for g in groups if 8 in g])   # a 14-line paragraph may break: break-after:avoid keeps three lines
        self.assertFalse([g for g in groups if 10 in g])  # a group taller than KEEP_MAX of a page is never formed
        for g in groups:
            tall = sum(blocks[j]['h'] for j in g) + sum(max(blocks[a]['mb'], blocks[c]['mt']) for a, c in zip(g, g[1:]))
            self.assertLessEqual(tall, rh.KEEP_MAX * self.PAGE)
        self.assertEqual(rh._keep_groups(blocks, self.PAGE, floats={2}), [[4, 5, 6]])   # a floated exhibit is never grouped

    def test_a_lead_in_above_a_flowing_table_stays_with_its_first_rows(self):
        blocks = [para(40), block('h2', 40, mt=27, mb=12), para(1), table_block(60, appx=True)]
        groups = rh._keep_groups(blocks, self.PAGE, flow={3})
        self.assertEqual(groups, [[1, 2]])
        self.assertEqual(rh._lead_into_flow(blocks, groups, flow={3}), {1})
        sim = rh.simulate(blocks, self.PAGE, flow={3}, keeps=groups, keep_next={1})
        self.assertEqual({sim['page_of'][i] for i in (1, 2, 3)}, {sim['page_of'][3]})

    def test_a_forced_break_that_leaves_a_near_blank_page_is_dropped(self):
        page = '<html><head></head><body><main>\n<p>a</p>\n<h2 id="s2">B</h2>\n<p>c</p>\n</main></body></html>'
        read = {'sections': {'s2': 3}, 'gaps': [0.05, 0.40, 0.1]}
        self.assertEqual(rh._blank_before(page, [1], read), {1})
        self.assertEqual(rh._blank_before(page, [1], dict(read, gaps=[0.05, 0.30, 0.1])), set())
        near = {'empty': [(2, 0.4)], 'stranded': [], 'pages': 3, 'gaps': [0.05, 0.4, 0.1]}
        strand = {'empty': [(2, 0.25)], 'stranded': ['s2'], 'pages': 3, 'gaps': [0.05, 0.25, 0.1]}
        self.assertLess(rh._print_score(strand), rh._print_score(near))   # a near-blank page scores worse than a stranded heading

    def test_only_long_tables_flow(self):
        """An 11-row table with tall rows is taller than half a page but is never split (review MINOR 7)."""
        tall_rows = table_block(11, row_h=55.0)
        plan = rh.plan_layout([para(30), tall_rows, para(10)], self.PAGE)
        self.assertNotIn(1, plan['flow'])
        plan = rh.plan_layout([para(20), table_block(30), para(10)], self.PAGE)
        self.assertIn(1, plan['flow'])

    # MAJOR 4: the house face in print, the network only for the two font hosts
    def test_the_font_hosts_and_no_other(self):
        cmd = rh._chrome_cmd('chrome', '/tmp/p', True, 1000, fonts=True)
        rule = [a for a in cmd if a.startswith('--host-resolver-rules=')]
        self.assertEqual(rule, ['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE fonts.googleapis.com, EXCLUDE fonts.gstatic.com'])
        self.assertEqual([a for a in rh._chrome_cmd('chrome', '/tmp/p', True, 1000) if a.startswith('--host')], ['--host-resolver-rules=MAP * ~NOTFOUND'])
        self.assertIn("font-src https://fonts.gstatic.com", rh.CSP)

    def test_chrome_keeps_its_sandbox_unless_an_outer_sandbox_is_declared(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('INVESTMENTIDEAS_CHROME_OUTER_SANDBOX', None)
            with mock.patch.object(rh.platform, 'system', return_value='Darwin'):
                self.assertNotIn('--no-sandbox', rh._chrome_cmd('chrome', '/tmp/p', True, 1000))
                os.environ['INVESTMENTIDEAS_CHROME_OUTER_SANDBOX'] = '0'
                self.assertNotIn('--no-sandbox', rh._chrome_cmd('chrome', '/tmp/p', True, 1000))
                os.environ['INVESTMENTIDEAS_CHROME_OUTER_SANDBOX'] = '1'
                self.assertIn('--no-sandbox', rh._chrome_cmd('chrome', '/tmp/p', True, 1000))
        self.assertEqual(rh.HOUSE_SERIF, 'Spectral')
        for face in ('"16px Spectral"', '"600 16px Spectral"', '"italic 16px Spectral"', 'fs.ready'):
            self.assertIn(face, rh.MEASURE_JS)

    def test_the_pdf_font_list_is_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / 'f.pdf'
            pdf.write_bytes(b'%PDF-1.4\n1 0 obj\n<</Type /Font /BaseFont /AAAAAA+Spectral-Regular>>\nendobj\n'
                            b'2 0 obj\n<</Type /FontDescriptor /FontName /BAAAAA+.SFNS-Regular>>\nendobj\n'
                            b'3 0 obj\n<</Type /Font /BaseFont /CAAAAA+Iowan#20Old>>\nendobj\n')
            self.assertEqual(rh._PrintedPDF(pdf).font_names(), ['.SFNS-Regular', 'Iowan Old', 'Spectral-Regular'])

    # MINOR 4: control characters
    def test_bidi_and_control_characters_are_removed(self):
        page = str(render(BODY.replace('And they grow.', 'Revenue\u202e 12.5% and \u2066x\u2069 \x01y.'),
                          tiles=[('$10\u202e', 'Share\u202e', 'Note\u202e')],
                          title='Report\u202e title',
                          kicker='Kicker\u202e',
                          appendix={'title': 'Financial\u202e appendix',
                                    'tables': [{'title': 'Table\u202e 1', 'head': ['Line\u202e', 'FY26'], 'rows': [['Cell\u202e', '1\u202e']]}]}))
        self.assertIn('Revenue 12.5% and x y.', page)
        self.assertNotIn('\u202e', page)
        chart = rc.line_chart(['a', 'b'], [{'name': 'Revenue\u202e\x01', 'values': [1, 2]}])
        import xml.etree.ElementTree as ET
        ET.fromstring(str(chart))                          # well-formed XML
        self.assertNotIn('\u202e', str(chart))

    # MINOR 11: the boundaries the mutants moved
    def test_a_link_needs_a_host(self):
        for bad in ('http:x', 'https:///x', 'http://'):
            self.assertIsNone(rh._safe_href(bad), bad)
        self.assertEqual(rh._safe_href('https://www.sec.gov/x'), 'https://www.sec.gov/x')
        page = str(render(BODY.replace('And they grow.', 'See [this](http:x).')))
        self.assertNotIn('href="http:x"', page)

    def test_attribute_values_escape_quotes(self):
        page = str(render(lang='en" data-x="1'))
        self.assertIn('<html lang="en&quot; data-x=&quot;1">', page)
        page = str(render(excel='Q"uote.xlsx'))
        self.assertNotIn('Q"uote', page)

    def test_a_table_of_sixteen_rows_is_long_and_fifteen_is_not(self):
        def page_with(n):
            body = BODY.replace('[[table:grid]]', '[[table:big]]')
            ex = dict(exhibits(), **{'table:big': {'head': ['Year', 'Value'], 'rows': [['%d' % (2000 + k), '%d' % k] for k in range(n)]}})
            return str(rh.render_report(body, ex, tiles=TILES, excel='Acme-model.xlsx', appendix=APPENDIX))
        self.assertRegex(page_with(16), r'<figure class="exhibit tbl[^"]*\blong\b')
        self.assertNotRegex(page_with(15), r'<figure class="exhibit tbl[^"]*\blong\b')

    def test_a_page_a_quarter_empty_mid_section_is_reported(self):
        blocks = [para(37), fig(300), para(30)]           # the exhibit does not fit after 740 px: page 1 is 26% empty
        sim = rh.simulate(blocks, self.PAGE)
        self.assertEqual([p for p, _ in rh.empty_pages(sim, blocks, self.PAGE)], [1])
        self.assertEqual(rh.MAX_EMPTY, 0.20)              # the house standard: no page but a section's last more than a fifth empty

    def test_hold_markers_in_the_body_are_text(self):
        page = str(render(BODY.replace('And they grow.', 'Held \ue0000\ue001 here and [a link](https://example.com/a).')))
        self.assertEqual(page.count('href="https://example.com/a"'), 1)
        self.assertNotIn('\ue000', page)
        self.assertIn('Held 0 here', page)

    def test_an_http_workbook_shows_its_file_name(self):
        shown, href = rh._excel_link({'name': '/Users/someone/Private Folder/model.xlsx', 'href': 'https://example.com/m.xlsx'})
        self.assertEqual((shown, href), ('model.xlsx', 'https://example.com/m.xlsx'))


class RenderFiveLayoutTests(unittest.TestCase):
    """Review render-5, MAJOR 1: medium tables (8 to LONG_TABLE_ROWS rows) flow with 3 rows on each side when moving them
    whole leaves a page over NEAR_BLANK empty; the print loop tightens near-miss exhibits after a near-blank mid-section page."""
    PAGE = 1000.0

    def test_medium_table_flows_only_when_keeping_it_whole_leaves_over_a_third_empty(self):
        h2 = lambda: block('h2', 40, mt=27, mb=12)
        # 10 rows (530 px) after 580 px of text, followed by a heading (cannot float, compact saves 40 px -> 490 > 420): flows.
        plan = rh.plan_layout([para(29), table_block(10, row_h=45.0), h2(), para(10)], self.PAGE)
        self.assertIn(1, plan['flow'])
        self.assertEqual([g for _, g in plan['empty'] if g > rh.NEAR_BLANK], [])
        # 7 rows (< MEDIUM_TABLE_ROWS = 8) in the same spot: never split.
        plan7 = rh.plan_layout([para(29), table_block(7, row_h=65.0), h2(), para(10)], self.PAGE)
        self.assertNotIn(1, plan7['flow'])
        # 10 rows when compacting alone makes it fit whole (430 px - 40 px = 390 <= 405 px): kept whole, compacted.
        plan_fit = rh.plan_layout([para(29), table_block(10, row_h=35.0), h2(), para(10)], self.PAGE)
        self.assertNotIn(1, plan_fit['flow'])
        self.assertIn(1, plan_fit['compact'])
        # Moving it whole leaves only 28% empty (<= 1/3): kept whole.
        plan_28 = rh.plan_layout([para(36), table_block(10, row_h=35.0), h2(), para(10)], self.PAGE)
        self.assertNotIn(1, plan_28['flow'])

    def test_flowing_table_keeps_three_rows_on_each_side(self):
        # 8 rows (20 px each) starting at y=760: 7 rows would fit (760 + 60 + 140 = 960), leaving 1 row for page 2;
        # put_flow breaks before row 5 instead so rows 5..7 (3 rows) move together to page 2.
        tbl = table_block(8, row_h=20.0, head=60.0, tail=20.0)
        sim = rh.simulate([para(38), tbl], self.PAGE, flow={1})
        self.assertEqual(sim['flow_pages'][1], (1, 2))
        # Page 2 has thead (22) + 3 rows (60) + tail (20) = 102 px -> gap on page 2 is 898 px.
        self.assertAlmostEqual(sim['gaps'][1], self.PAGE - (22.0 + 3 * 20.0 + 20.0), places=3)
        page = str(render())
        tbl_idx = next(i for i, ln in enumerate(rh._split_main(page)[1]) if ln.startswith('<figure class="exhibit tbl'))
        out = rh.print_copy(page, {'order': list(range(len(rh._split_main(page)[1]))), 'floats': [], 'clears': [], 'shrink': {}, 'flow': [tbl_idx]})
        self.assertIn('[data-pb="%d"] tbody>tr:nth-last-child(-n+%d):not(:last-child){break-after:avoid}' % (tbl_idx, rh.FLOW_MIN_ROWS), out)

    def test_print_loop_tightens_near_miss_and_ignores_large_miss(self):
        page_h = rh._page_size()[1]
        page = ('<html><head></head><body><main>\n<p>a</p>\n'
                '<figure class="exhibit chart" id="exhibit-1" data-minh="180.0"><svg></svg></figure>\n'
                '<figure class="exhibit chart" id="exhibit-2" data-minh="200.0"><svg></svg></figure>\n'
                '<p>b</p>\n</main></body></html>')
        blocks = [para(20), fig(260, id='exhibit-1', svg=210.0, minh=180.0),
                  fig(int(0.43 * page_h), id='exhibit-2', svg=300.0, minh=200.0), para(10)]
        plan = rh.plan_layout(blocks, page_h)
        plan = dict(plan, shrink={}, compact=[], flow=[])
        read = {'empty': [(1, 0.40)], 'opens_exhibit': {2: 2}, 'exhibits': {1: 1, 2: 2}, 'first_lines': {2: 'EXHIBIT 2'}}
        tried = set()
        tight = rh._tighten_near_blanks(blocks, plan, page, read, tried)
        self.assertIsNotNone(tight)
        self.assertIn(2, tight['shrink'])
        self.assertGreaterEqual(tight['shrink'][2], max(300.0 * (1 - rh.MAX_SHRINK), 200.0) - 1e-6)
        # Calling again with the same tried set does not repeat the same tighten.
        self.assertIsNone(rh._tighten_near_blanks(blocks, tight, page, read, tried))
        # A chart that missed by 15% of a page (> NEAR_MISS = 8%) is not tightened here.
        far_blocks = [para(20), fig(260, id='exhibit-1', svg=210.0, minh=180.0),
                      fig(int(0.55 * page_h), id='exhibit-2', svg=400.0, minh=200.0), para(10)]
        self.assertIsNone(rh._tighten_near_blanks(far_blocks, plan, page, read, set()))

    def test_appendix_two_line_heading_counts_as_opening_a_section(self):
        bottom = rh.PAGE['bottom_mm'] / 25.4 * 72
        text = lambda y, size=10.4, t='Text': {'y': y, 'size': size, 'text': t, 'x': 50.0}

        class Fake:
            def __init__(self, path):
                pass

            def pages(self):
                return [1, 2]

            def dests(self):
                return {}

            def lines(self, p):
                return [text(500)] if p == 1 else [text(720, 8.6, 'APPENDIX B'), text(704, 13.0, 'Debt and leases'), text(680)]
        real = rh._PrintedPDF
        rh._PrintedPDF = Fake
        try:
            read = rh.read_print('x.pdf')
        finally:
            rh._PrintedPDF = real
        self.assertEqual(read['opens_section'], [False, True])
        self.assertEqual(read['empty'], [])


if __name__ == '__main__':
    unittest.main()
