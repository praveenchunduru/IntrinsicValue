"""report_html: the Markdown dialect, exhibits in one series, the page, bold accounting, the print layout pass and the PDF printer."""
import re
import stat
import sys
import tempfile
import unittest
from pathlib import Path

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
        self.assertIn('<table class="sr-only"', self.page)          # the chart's data table for screen readers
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


if __name__ == '__main__':
    unittest.main()
