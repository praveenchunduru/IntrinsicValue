"""Every chart in the five exhibit galleries (Walmart, Microsoft, Coca-Cola, Alphabet, Apple), drawn as the page draws it,
checked for collisions at the three widths the report renders: the desktop copy, the printed copy (the desktop SVG,
which the print style shows) and the phone copy (the chart redrawn 360 units wide, or its table when it cannot be).

fixtures/report_galleries.json holds each chart exhibit's primitive and arguments, recorded from the catalogs built
with their recalculated cases from the saved runs and cached inputs of exhibits-proof (the galleries review render-3
measured). The geometry is read back from the markup (chart_geometry), not from the charts' own records.
"""
import json
import re
import unittest
from pathlib import Path

from investmentideas import report_charts as rc
from investmentideas import report_html as rh

import chart_geometry as cg

FIXTURE = Path(__file__).resolve().parent / 'fixtures' / 'report_galleries.json'


def build(item):
    fn, a, p = getattr(rc, item['primitive']), item['args'], item['primitive']
    if p == 'heat_grid':
        return fn(a['row_labels'], a['col_labels'], a['values'], a.get('spec'))
    if p in ('line_chart', 'mini_line'):
        return fn(a['x_labels'], a['series'], a.get('spec'))
    if p == 'column_chart':
        return fn(a['categories'], a['series'], a.get('spec'))
    if p == 'waterfall':
        return fn(a['items'], a.get('spec'))
    if p == 'scatter':
        return fn(a['points'], a.get('spec'))
    if p == 'small_multiples':
        return fn(a['panels'], a.get('spec'))
    return fn(a['rows'], a.get('spec'))


def copies(chart, ctx):
    """{width: [svg, ...]} as the page shows the chart: desktop, print and phone."""
    html = rh._exhibit_inner(chart, rh._Inline(), ctx)[0]
    svgs = cg.svgs(html)
    if chart.kind != 'svg':                       # small multiples: the same panels at every width (they reflow); grids: none
        return {'desktop': svgs, 'print': svgs, 'phone': svgs}, html
    desk = [s for s in svgs if not s.startswith('<svg class="ph"')]
    phone = [s for s in svgs if s.startswith('<svg class="ph"')]
    return {'desktop': desk, 'print': desk, 'phone': phone}, html


class GalleryCollisions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.galleries = json.loads(FIXTURE.read_text(encoding='utf-8'))

    def test_five_galleries(self):
        self.assertEqual(sorted(self.galleries), ['AAPL', 'GOOGL', 'KO', 'MSFT', 'WMT'])
        self.assertGreaterEqual(sum(len(v) for v in self.galleries.values()), 140)

    def test_no_collision_in_any_gallery_chart_at_any_width(self):
        checked, problems, tables = 0, [], 0
        for ticker, items in sorted(self.galleries.items()):
            for item in items:
                chart = build(item)                       # a desktop chart is never refused
                ctx = {'ids': {}, 'warnings': [], 'problems': [], 'label': item['key'], 'used': set()}
                found, html = copies(chart, ctx)
                if chart.kind == 'svg':
                    self.assertEqual(len(found['desktop']), 1, (ticker, item['key']))
                    if not found['phone']:                # refused at phone width: the phone shows the table
                        self.assertIn('class="ph-tbl table"', html, (ticker, item['key']))
                        tables += 1
                for width, svgs in found.items():
                    for svg in svgs:
                        checked += 1
                        for p in cg.check(svg):
                            problems.append((ticker, item['key'], width) + p)
                self.assertEqual([p for p in ctx['problems'] if 'units tall' in p or 'pt' in p], [], (ticker, item['key']))
        self.assertEqual(problems, [], problems[:6])
        self.assertGreaterEqual(checked, 3 * 140)
        self.assertLessEqual(tables, 5)

    def test_end_labels_stay_with_their_lines(self):
        """Every end label of every gallery line chart (desktop and phone) and mini line sits within END_DISTANCE units of its
        own line's end, measured from its first line's ink centre with real glyph heights, or a leader joins the two; and the
        label nearest each line's end is its own, unless a leader joins that end to its own label. Read back from the
        markup: the end's height from the chart's own tick labels (or a panel's end-dot tooltip), never from its records."""
        checked, joined, problems = 0, 0, []
        for ticker, items in sorted(self.galleries.items()):
            for item in items:
                a = item['args']
                if item['primitive'] == 'line_chart':
                    chart = build(item)
                    copies = [(chart, a['series'], a.get('spec'), False), (chart.redraw(width=rc.PHONE_WIDTH), a['series'], a.get('spec'), False)]
                elif item['primitive'] == 'small_multiples':
                    chart = build(item)
                    copies = [(c, p['series'], p.get('spec'), True) for p, c in zip(a['panels'], chart.panels) if p.get('kind', 'line') == 'line']
                else:
                    continue
                for c, series, spec, mini in copies:
                    labs = cg.end_labels(c, series, spec, mini)
                    for lab in labs:
                        checked += 1
                        joined += lab['joined']
                        where = (ticker, item['key'], c.width, lab['text'][:40])
                        if lab['dist'] is None:
                            problems.append(where + ('no end found',))
                        elif lab['dist'] > cg.END_DISTANCE and not lab['joined']:
                            problems.append(where + ('%.1f units from its end, no leader' % lab['dist'],))
                        elif not lab['joined']:
                            near = min(labs, key=lambda m: abs(m['centre'] - lab['end'][1]))
                            if near is not lab and abs(near['centre'] - lab['end'][1]) < lab['dist'] - 0.01:
                                problems.append(where + ('nearer to %r' % near['text'][:30],))
        self.assertEqual(problems, [], problems[:6])
        self.assertGreaterEqual(checked, 200)
        self.assertGreaterEqual(joined, 20)                   # the crowded margin paths and segment charts use leaders
        # No two end-column leaders in any gallery chart cross each other, and all plot-edge leaders share one start x.
        def ccw(ax, ay, bx, by, cx, cy):
            return (cy - ay) * (bx - ax) > (by - ay) * (cx - ax)

        def crosses(a, b):
            return ccw(a[0], a[1], b[0], b[1], b[2], b[3]) != ccw(a[2], a[3], b[0], b[1], b[2], b[3]) and \
                ccw(a[0], a[1], a[2], a[3], b[0], b[1]) != ccw(a[0], a[1], a[2], a[3], b[2], b[3])

        crossings = []
        for ticker, items in sorted(self.galleries.items()):
            for item in items:
                if item['primitive'] != 'line_chart':
                    continue
                chart = build(item)
                for c in (chart, chart.redraw(width=rc.PHONE_WIDTH)):
                    _, lines, _ = cg._attrs(c)
                    xr = max([max(ln[0], ln[2]) for ln in lines if ln[4] in cg.BACKGROUND and abs(ln[1] - ln[3]) < 0.01] or [0.0])
                    leaders = [ln for ln in lines if ln[4] == rc.GREY and ln[5] < 1.0 and ln[0] >= xr - 0.5]
                    for i, a in enumerate(leaders):
                        for b in leaders[i + 1:]:
                            if crosses(a, b):
                                crossings.append((ticker, item['key'], c.width, a, b))
        self.assertEqual(crossings, [])

    def test_the_review_cases_in_the_galleries(self):
        """Exhibit 1 (cost per $100) on a phone, the 16 margin ticks of value_by_terminal_margin, capex and depreciation
        across the forecast divider, and the iso-return curves of margin_turnover: each drawn clear at 360 units."""
        for ticker in ('WMT', 'MSFT', 'KO'):
            items = {i['key']: i for i in self.galleries[ticker]}
            for key in ('cost_per_100', 'capex_depreciation', 'margin_turnover', 'value_by_terminal_margin'):
                if key not in items:
                    continue
                phone = build(items[key]).redraw(width=rc.PHONE_WIDTH)
                self.assertEqual(cg.chart_collisions(phone), [], (ticker, key))
                if key == 'cost_per_100':
                    for row in items[key]['args']['rows']:
                        if row.get('total'):
                            words = ' '.join(t[1] for t in cg.elements(phone)[2])
                            self.assertIn(re.split(r'[;,]', row['total'])[0], words, (ticker, row['total']))


if __name__ == '__main__':
    unittest.main()
