"""Shared by the report renderer tests: the Walmart v3.6 prototype's recorded chart data, an adapter that draws
each of its exhibits with report_charts, and a parser that reads exhibits back out of a rendered page.

The fixtures were recorded from the hand-built prototype (render35/render36/charts36): an instrumented copy
logged the data each chart passed to its drawing functions and the labels it drew; the expected exhibit list
was read from the prototype's report-v3.6.html. Only the data, labels and exhibit blocks are kept, not the prose.
"""
import json
import re
from html.parser import HTMLParser
from pathlib import Path

from investmentideas import report_charts as rc

FIXTURES = Path(__file__).parent / 'fixtures'


def load():
    charts = json.loads((FIXTURES / 'report_v36_charts.json').read_text(encoding='utf-8'))
    expected = json.loads((FIXTURES / 'report_v36_expected.json').read_text(encoding='utf-8'))
    skeleton = (FIXTURES / 'report_v36_skeleton.md').read_text(encoding='utf-8')
    return charts, expected, skeleton


# ---------------------------------------------------------------- reading exhibits back out of a page
class FigureParser(HTMLParser):
    """Top-level exhibits of a page: number, title, subtitle, source, chart labels, table cells."""

    FIELDS = {'ex-num': 'number', 'ex-title': 'title', 'ex-sub': 'subtitle', 'ex-src': 'source', 'mt': 'mini_titles'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.figures, self.depth, self.cur = [], 0, None
        self.field, self.in_text, self.in_title, self.skip_table = None, False, False, 0
        self.row, self.cell = None, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get('class') or '').split()
        if tag == 'figure':
            self.depth += 1
            if self.depth == 1 and 'exhibit' in cls:
                self.cur = {'classes': cls, 'number': '', 'title': '', 'subtitle': '', 'source': '', 'mini_titles': [], 'texts': [], 'tips': [], 'cells': []}
        if self.cur is None:
            return
        if tag == 'p':
            for c in cls:
                if c in self.FIELDS:
                    self.field = self.FIELDS[c]
                    if self.field == 'mini_titles':
                        self.cur['mini_titles'].append('')
        elif tag == 'text':
            self.in_text = True
            self.cur['texts'].append('')
        elif tag == 'title':
            self.in_title = True
            self.cur['tips'].append('')
        elif tag == 'table' and ('sr-only' in cls):
            self.skip_table += 1
        elif tag == 'tr' and not self.skip_table:
            self.row = []
        elif tag in ('td', 'th') and self.row is not None and not self.skip_table:
            self.cell = ''

    def handle_endtag(self, tag):
        if tag == 'figure':
            if self.depth == 1 and self.cur is not None:
                for k in ('number', 'title', 'subtitle', 'source'):
                    self.cur[k] = ' '.join(self.cur[k].split())
                self.cur['mini_titles'] = [' '.join(t.split()) for t in self.cur['mini_titles']]
                self.figures.append(self.cur)
                self.cur = None
            self.depth -= 1
        if self.cur is None:
            return
        if tag == 'p':
            self.field = None
        elif tag == 'text':
            self.in_text = False
        elif tag == 'title':
            self.in_title = False
        elif tag == 'table' and self.skip_table:
            self.skip_table -= 1
        elif tag in ('td', 'th') and self.cell is not None and self.row is not None:
            self.row.append(' '.join(self.cell.split()))
            self.cell = None
        elif tag == 'tr' and self.row is not None:
            self.cur['cells'].append(self.row)
            self.row = None

    def handle_data(self, data):
        if self.cur is None:
            return
        if self.in_text:
            self.cur['texts'][-1] += data
        elif self.in_title:
            self.cur['tips'][-1] += data
        if self.cell is not None and not self.skip_table:
            self.cell += data
        if self.field == 'mini_titles':
            self.cur['mini_titles'][-1] += data
        elif self.field:
            self.cur[self.field] += data


def figures(page):
    p = FigureParser()
    p.feed(str(page))
    return p.figures


def svg_text_boxes(svg):
    """Boxes of every <text> in an SVG, recomputed from the markup (not from the chart's own record).

    Returns (width, height, [(x0, y0, x1, y1, text)], fills). Handles one level of translate() on groups.
    """
    import xml.etree.ElementTree as ET
    root = ET.fromstring(str(svg))
    vb = [float(v) for v in root.get('viewBox').split()]
    out = []

    def walk(el, dy):
        for ch in el:
            tag = ch.tag.split('}')[-1]
            if tag == 'g':
                m = re.match(r'translate\(([-\d.]+),([-\d.]+)\)', ch.get('transform') or '')
                walk(ch, dy + (float(m.group(2)) if m else 0.0))
            elif tag == 'text':
                box = rc.text_box(float(ch.get('x')), float(ch.get('y')) + dy, ''.join(ch.itertext()), float(ch.get('font-size')),
                                  ch.get('text-anchor', 'start'), ch.get('font-weight'))
                out.append(box + (''.join(ch.itertext()),))
    walk(root, 0.0)
    return vb[2], vb[3], out


def collisions(chart, pad=0.0):
    """Pairs of overlapping labels, labels off the canvas, labels crossing a reference line, and (chart_geometry, read from
    the markup alone) labels on a bar, a dot, a data line, a connector or a divider."""
    import chart_geometry
    problems = [p for p in chart_geometry.chart_collisions(chart) if p[0] in ('on a mark', 'on a line')]
    charts = [chart] if chart.kind == 'svg' else list(chart.__dict__.get('panels', []))
    for c in charts:
        w, h, boxes = svg_text_boxes(c)
        for a in range(len(boxes)):
            x = boxes[a]
            if x[0] < -0.01 or x[1] < -0.01 or x[2] > w + 0.01 or x[3] > h + 0.01:
                problems.append(('off canvas', x[4]))
            for b in range(a + 1, len(boxes)):
                y = boxes[b]
                if x[0] < y[2] + pad and y[0] < x[2] + pad and x[1] < y[3] + pad and y[1] < x[3] + pad:
                    problems.append(('overlap', x[4], y[4]))
            for r in c.__dict__.get('rules', []):
                if x[0] < r[2] and r[0] < x[2] and x[1] < r[3] and r[1] < x[3]:
                    problems.append(('crosses a reference line', x[4]))
    return problems


NUM = re.compile(r'[-+]?\$?\(?\d[\d,]*(?:\.\d+)?')


def numbers(texts):
    """Numeric tokens in a list of labels, signs, $ and parentheses stripped, commas removed."""
    out = []
    for t in texts:
        for m in NUM.findall(t):
            out.append(m.lstrip('+-$(').replace(',', ''))
    return out


# ---------------------------------------------------------------- the adapter: each prototype exhibit drawn with report_charts
def _first(rec, prim):
    return next(c for c in rec['calls'] if c['primitive'] == prim)


FMT = {   # number formats of the prototype, as report_charts specs (checked against the recorded strings)
    'seg_share': ('{:.0f}%', '{:.0f}%', None),
    'nopat_split': ('${:.0f}', '${:.1f}B', None),
    'capex_da': ('${:.0f}', '${:.1f}B', None),
    'categories': ('${:.0f}', lambda q: ('${:.0f}B' if q >= 20 else '${:.1f}B').format(q), None),
    'fee_rev': ('${:.0f}', '${:.1f}B', None),
    'ecom': ('${:.0f}', '${:.0f}B', None),
    'formats': ('{:.0f}%', '{:.0f}%', None),
    'capex_purpose': ('${:.0f}', '${:.1f}B', None),
    'us_comp': ('{:.0f}%', '{:.1f}%', None),
    'us_psf': ('${:.0f}', '${:.0f}', None),
    'rev_build': ('{:.0f}%', '{:.1f} pts', '{:.1f}%'),
    'capex_peers': ('pct1_trim',), 'fee_growth': ('{:.0f}%',), 'seg_margin': ('pct1_trim',),
    'shares': ('{:.1f}%',), 'quintile': ('{:.0f}%',), 'snap': ('{:.0f}%',), 'intl': ('${:.1f}B',),
    'sqft': (lambda v: '$' + format(int(round(v / 10.0) * 10), ','),),
    'bridge_bp': ('bp_signed',), 'bridge_36': ('usdB1_signed',),
    'ev_bridge': ({'fmt': '${:,.1f}B', 'sign': 'neg_parens'},), 'sams': ({'fmt': '${:,.1f}B', 'sign': 'neg_parens'},),
}


def _col(key, rec, **extra):
    c = _first(rec, 'col_chart')
    f = FMT[key]
    kw = c['kw']
    spec = {'y_min': c['lo'], 'y_max': c['hi'], 'y_step': c['step'], 'fmt': f[0], 'label_fmt': f[1], 'height': kw.get('H_', 250),
            'stacked': kw.get('stacked', False), 'label': c['label']}
    if f[2]:
        spec['total_fmt'] = f[2]
    if kw.get('labels') is False:
        spec['labels'] = 'none'
    elif kw.get('label_last'):
        spec['labels'] = 'last'
    if kw.get('legend') is False:
        spec['legend'] = False
    spec.update(extra)
    return rc.column_chart(c['cats'], [{'name': s['name'], 'values': s['values'], 'color': s['color']} for s in c['series']], spec)


def _line(key, rec, **extra):
    c = _first(rec, 'line_chart')
    kw = c['kw']
    spec = {'y_min': c['lo'], 'y_max': c['hi'], 'y_step': c['step'], 'fmt': FMT[key][0], 'height': kw.get('H_', 270), 'label': c['label']}
    spec.update(extra)
    series = [{'name': s['name'], 'values': s['values'], 'color': s['color'], 'width': s['width'], 'dash': s['dash']} for s in c['series']]
    return rc.line_chart(c['xlabels'], series, spec)


def _hbar(key, rec):
    c = _first(rec, 'hbar_chart')
    rows = [{'label': r['name'], 'value': r['value'], 'color': r['color'], 'muted': r['opacity'] < 1, 'bold': r['bold']} for r in c['rows']]
    return rc.hbar_chart(rows, {'fmt': FMT[key][0], 'x_max': c['hi'], 'label': c['label']})


def _wf(key, rec):
    c = _first(rec, 'waterfall')
    items = [{'label': i['name'], 'value': i['value'], 'kind': 'total' if i['kind'] == 't' else 'delta'} for i in c['items']]
    return rc.waterfall(items, {'fmt': FMT[key][0], 'x_min': c['lo'], 'x_max': c['hi'], 'label': c['label']})


BLUE, ORANGE, GREY, DARK, LIGHT = rc.BLUE, rc.ORANGE, rc.GREY, rc.DARK, rc.LIGHT


def build_charts(fix):
    C = fix['charts']
    D = {k: v.get('data') for k, v in C.items()}
    out = {}
    for k in ('seg_share', 'nopat_split', 'capex_da', 'fee_rev', 'ecom', 'formats', 'capex_purpose', 'us_comp', 'us_psf', 'rev_build'):
        out[k] = _col(k, C[k])
    out['categories'] = _col('categories', C['categories'])
    for k in ('capex_peers', 'fee_growth', 'seg_margin'):
        out[k] = _line(k, C[k], value_fmt=FMT[k][0])
    for k in ('shares', 'quintile', 'snap', 'intl', 'sqft'):
        out[k] = _hbar(k, C[k])
    for k in ('bridge_bp', 'bridge_36', 'ev_bridge', 'sams'):
        out[k] = _wf(k, C[k])
    # Charts the prototype drew by hand, from the data they were given.
    d = D['dollar']
    out['dollar'] = rc.stacked_bars([{'label': '', 'parts': [
        {'name': d['parts'][0][0], 'value': d['parts'][0][1], 'color': LIGHT},
        {'name': d['parts'][1][0], 'value': d['parts'][1][1], 'color': GREY},
        {'name': d['parts'][2][0], 'value': d['parts'][2][1], 'color': BLUE, 'bold': True}]}],
        {'fmt': '${:.1f}', 'tip_fmt': '${:.2f} of each $100', 'x_max': 100, 'label': "Where each $100 of Walmart's revenue went in fiscal 2026"})
    d = D['index']
    out['index'] = rc.line_chart(['FY%d' % y for y in d['years']], [
        {'name': d['series'][0][0], 'values': d['series'][0][1], 'color': BLUE},
        {'name': d['series'][1][0], 'values': d['series'][1][1], 'color': ORANGE, 'bold': False}],
        {'y_min': 70, 'y_max': 170, 'y_ticks': [80, 100, 120, 140, 160], 'baseline': 100, 'fmt': '{:.0f}', 'height': 290,
         'label': 'Revenue and operating profit since fiscal 2012, indexed'})
    d = D['scissors']
    out['scissors'] = rc.line_chart(['FY%d' % y for y in d['years']], [
        {'name': d['series'][0][0], 'values': d['series'][0][1], 'color': BLUE, 'bold': False},
        {'name': d['series'][1][0], 'values': d['series'][1][1], 'color': ORANGE}],
        {'y_min': 18, 'y_max': 26, 'y_step': 2, 'fmt': '{:.0f}%', 'value_fmt': '{:.1f}%', 'height': 270,
         'shade': {'between': [d['series'][0][0], d['series'][1][0]], 'gap_fmt': '{:.1f} pts', 'label': 'operating margin'},
         'label': 'Gross margin and operating expenses as a share of revenue since fiscal 2012'})
    d = D['peers']
    labs = ['14 years earlier' if j == 0 else ('7 years earlier' if j == 7 else ('Latest fiscal year' if j == 14 else '')) for j in range(15)]
    ser = []
    for name, vals in d['series']:
        col, w = (BLUE, 2.5) if name == 'Walmart' else ((ORANGE, 2) if name == 'Amazon' else (GREY, 1.5))
        ser.append({'name': name, 'values': vals, 'color': col, 'width': w, 'bold': name == 'Walmart'})
    out['peers'] = rc.line_chart(labs, ser, {'y_min': 0, 'y_max': 12, 'y_step': 2, 'fmt': '{:.0f}%', 'value_fmt': '{:.1f}%', 'height': 300,
                                             'label': 'Operating margin of Walmart and five competitors over fifteen fiscal years'})
    d = D['required']
    yrs = ['FY%d' % y for y in range(2012, 2037)]
    rep = d['reported']
    hist_pad, fc_pad = [None] * 10, [None] * 14
    ser = [{'name': 'Reported', 'values': rep + hist_pad, 'color': BLUE, 'width': 2.5, 'label_at': 1, 'dot': False},
           {'name': 'Our base case', 'values': fc_pad + [rep[-1]] + d['base'], 'color': BLUE, 'width': 2, 'dash': '6 4', 'bold': False},
           {'name': 'Optimistic', 'values': fc_pad + [rep[-1]] + d['optimistic'], 'color': BLUE, 'width': 1.2, 'dash': '2 4', 'bold': False, 'dot': False},
           {'name': 'Pessimistic', 'values': fc_pad + [rep[-1]] + d['pessimistic'], 'color': BLUE, 'width': 1.2, 'dash': '2 4', 'bold': False, 'dot': False}]
    for (name, vals), dash in zip(d['paths'], (None, '2 4')):
        ser.append({'name': name, 'values': [None] * 15 + vals, 'color': ORANGE, 'width': 2, 'dash': dash, 'bold': dash is None})
    out['required'] = rc.line_chart(yrs, ser, {
        'y_min': 3, 'y_max': 10.5, 'y_ticks': [3, 4, 5, 6, 7, 8, 9, 10], 'fmt': '{:.0f}%', 'value_fmt': '{:.1f}%', 'height': 320, 'tick_every': 4,
        'forecast_from': 15, 'forecast_label': 'forecast', 'label_size': 11.5,
        'refs': [{'value': d['best'], 'label': 'Highest since FY2012: %.1f%%' % d['best'], 'at': 6}],
        'label': "Walmart's operating margin since fiscal 2012, our base-case forecast, and the path the share price requires"})
    d = D['value']
    items, run = [], 0.0
    for name, q, kind in d['steps']:
        if kind == 't':
            items.append({'label': name, 'value': q, 'kind': 'total', 'text': '$%d' % round(q)})
            run = q
        else:
            run += q
            items.append({'label': name, 'value': q, 'kind': 'delta' if kind == 'd' else 'gap',
                          'text': ('+$%d, to $%d' % (round(q), round(run))) if kind == 'd' else '$%d' % round(q)})
    out['value'] = rc.waterfall(items, {'fmt': '${:.2f}', 'tip_fmt': '${:.2f}', 'x_min': 0, 'x_max': 140, 'label': 'From our standard value of $36 a share to the $132 share price, one change at a time'})
    d = D['multiples']
    pts = [{'label': name, 'x': x, 'y': y, 'highlight': name == 'Walmart', 'text': '%s %.0fx' % (name, y),
            'tip': '%s: %.0fx operating income, %.0f%% return on invested capital' % (name, y, x)} for name, x, y in d['points']]
    out['multiples'] = rc.scatter(pts, {'x_min': 0, 'x_max': 32, 'x_step': 10, 'x_fmt': '{:.0f}%', 'y_min': 0, 'y_max': 45, 'y_step': 10, 'y_fmt': '{:.0f}x',
                                        'x_title': 'Return on invested capital, five-year average', 'y_title': 'EV / operating income',
                                        'x_name': 'ROIC, five-year average', 'y_name': 'EV / operating income',
                                        'label': 'Enterprise value over operating income against five-year return on invested capital, six retailers'})
    d = D['pe']
    rows = [{'label': n, 'value': v, 'highlight': n == 'Walmart'} for n, v in d['rows']]
    rows += [{'label': n, 'value': v, 'color': BLUE, 'muted': True} for n, v in d['extra']]
    out['pe'] = rc.hbar_chart(rows, {'fmt': '{:.0f}x', 'x_max': 58, 'label': 'Market value over net income of the latest fiscal year, Walmart and four competitors'})
    d = D['rates']
    xv = [p[0] for p in d['points']]
    vals = [p[1] for p in d['points']]
    aug = next(p for p in d['points'] if p[2] == '2021-08')
    out['rates'] = rc.line_chart([p[2] for p in d['points']], [
        {'name': 'Treasury rate plus equity risk premium', 'values': vals, 'color': BLUE, 'end_text': 'Today %.2f%%' % vals[-1], 'bold': True}],
        {'x_values': xv, 'x_ticks': [(y, str(y)) for y in range(2017, 2027, 2)], 'y_min': 4, 'y_max': 10, 'y_step': 1, 'fmt': '{:.0f}%', 'value_fmt': '{:.2f}%',
         'height': 250, 'hover': False, 'refs': [{'value': d['median'], 'label': 'Sum of medians %.1f%%' % d['median']}],
         'annotations': [{'x': aug[0], 'y': aug[1], 'text': 'August 2021: %.1f%%' % aug[1], 'dot': True}], 'x_name': 'Month',
         'label': 'Treasury rate plus equity risk premium by month, December 2016 to November 2026'})
    d = D['buyback']
    out['buyback'] = rc.column_chart(d['labels'], [{'name': 'Average price paid', 'values': d['values'], 'color': BLUE}], {
        'y_min': 0, 'y_max': 140, 'y_ticks': [0, 40, 80, 120], 'fmt': '${:.0f}', 'tip_fmt': '${:.2f}', 'labels': 'all', 'label_bold': True, 'height': 280,
        'refs': [{'value': d['price'], 'label': 'Share price $%d' % round(d['price']), 'bold': True},
                 {'value': d['v66'], 'label': 'Top of our range $%d' % round(d['v66'])}, {'value': d['v36'], 'label': 'Our standard value $%d' % round(d['v36'])}],
        'label': 'Average price Walmart paid for its own shares by year, against our values and the share price'})
    d = D['cash']
    ocf = d['ocf']
    out['cash'] = rc.hbar_chart([{'label': n, 'value': v, 'color': BLUE if i == 0 else GREY, 'bold': False,
                                  'text': '$%dB, %d%%' % (round(v / 1000), round(100 * v / ocf))} for i, (n, v) in enumerate(d['rows'])],
                                {'fmt': '{:,.0f}', 'x_max': 230000, 'label': "Where Walmart's operating cash flow went, fiscal 2012 to 2026"})
    d = D['capex']
    out['capex'] = rc.column_chart(['FY%d' % y for y in d['years']], [{'name': 'Capital expenditure / revenue', 'values': d['values']}], {
        'y_min': 0, 'y_max': 4, 'y_step': 1, 'fmt': '{:.0f}%', 'label_fmt': '{:.1f}%', 'height': 230, 'label_bold': True,
        'highlight': [i for i, y in enumerate(d['years']) if y >= 2023], 'labels': [0, 9, 14], 'legend': False,
        'label': "Walmart's capital expenditure as a share of revenue, fiscal 2012 to 2026"})
    d = D['roic_path']
    (t0, m0), (t1, m1) = d['walmart']
    curves = [{'points': [(t / 10.0, r / (t / 10.0)) for t in range(10, 106) if r / (t / 10.0) <= 12.0], 'label': 'ROIC %d%%' % r, 'label_x': 7.0} for r in (10, 20, 30)]
    pts = [{'label': 'Walmart FY2012', 'x': t0, 'y': m0, 'color': BLUE, 'size': 4, 'tip': 'Walmart FY2012: margin %.1f%%, turnover %.1fx' % (m0, t0)},
           {'label': 'Walmart FY2026', 'x': t1, 'y': m1, 'highlight': True, 'size': 6, 'tip': 'Walmart FY2026: margin %.1f%%, turnover %.1fx' % (m1, t1)}]
    pts += [{'label': n, 'x': t, 'y': m, 'tip': '%s: margin %.1f%%, turnover %.1fx, ROIC %.0f%%' % (n, m, t, r)} for n, t, m, r in d['peers']]
    out['roic_path'] = rc.scatter(pts, {'x_min': 1.0, 'x_max': 10.5, 'x_ticks': [2, 4, 6, 8, 10], 'x_fmt': '{:.0f}x', 'y_min': 0, 'y_max': 12, 'y_step': 2,
                                        'y_fmt': '{:.0f}%', 'height': 350, 'x_title': 'Revenue per $1 of invested capital', 'y_title': 'After-tax operating margin',
                                        'curves': curves, 'paths': [{'points': [(t0, m0), (t1, m1)], 'color': BLUE}], 'x_name': 'Capital turnover', 'y_name': 'After-tax margin',
                                        'label': 'After-tax operating margin against capital turnover for Walmart and five competitors, with lines of equal return on invested capital'})
    d = D['ev_split']
    spv, pvtv, evp = d['spv'], d['pvtv'], d['ev_px']
    out['ev_split'] = rc.stacked_bars([
        {'label': 'Our base case', 'parts': [{'name': 'Ten years of cash flow', 'value': spv, 'color': BLUE, 'text': 'Ten years of cash flow $%dB' % round(spv)},
                                             {'name': 'Terminal value', 'value': pvtv, 'color': GREY, 'text': 'Terminal value $%dB (%d%%)' % (round(pvtv), round(100 * pvtv / (spv + pvtv)))}],
         'total': '$%dB' % round(spv + pvtv)},
        {'label': 'At the share price', 'parts': [{'name': 'Ten years of cash flow', 'value': spv, 'color': BLUE}, {'name': 'Terminal value', 'value': pvtv, 'color': GREY},
                                                  {'name': 'Beyond our forecast', 'value': evp - spv - pvtv, 'color': ORANGE, 'text': 'Beyond our forecast $%dB' % round(evp - spv - pvtv)}],
         'total': '$%dB' % round(evp)}],
        {'fmt': '${:.0f}B', 'label_once': True, 'label': 'Enterprise value in our base case, by period, against the enterprise value at the share price, in billions of dollars'})
    d = D['pe_hist']
    pe = d['values']
    out['pe_hist'] = rc.line_chart(d['labels'], [{'name': 'Price / earnings', 'values': pe, 'color': BLUE, 'end_text': 'November 2026: %dx' % round(pe[-1]), 'bold': True}], {
        'y_min': 0, 'y_max': 52, 'y_ticks': [0, 10, 20, 30, 40, 50], 'fmt': '{:.0f}x', 'height': 280, 'tick_every': 2,
        'refs': [{'value': v, 'label': 'At $%d: %dx' % (p, round(v))} for v, p in d['refs']],
        'annotations': [{'x': 0, 'y': pe[0], 'text': '%dx' % round(pe[0]), 'dot': True, 'r': 4}],
        'label': "Walmart's share price over trailing diluted earnings per share at each fiscal year end, fiscal 2012 to November 2026"})
    d = D['peer_panels']
    panels = []
    for name, vals in d['panels']:
        first = next(v for v in vals if v is not None)
        panels.append({'title': '%s: %.1f%% to %.1f%%' % (name, first, vals[-1]), 'x_labels': ['14 years earlier', 'Latest year'],
                       'series': [{'name': 'Walmart', 'values': d['walmart'], 'color': '#c9caca', 'width': 1.5}, {'name': name, 'values': vals, 'color': DARK, 'width': 2}],
                       'spec': {'grid': [0, 4, 8, 12], 'fmt': '{:.0f}%', 'value_fmt': '{:.1f}%', 'label': '%s and Walmart, operating margin over fifteen fiscal years' % name}})
    out['peer_panels'] = rc.small_multiples(panels, {'columns': 3, 'shared_scale': True, 'y_min': 0, 'y_max': 12,
                                                     'label': 'Operating margin over fifteen fiscal years for five competitors, each with Walmart\'s for comparison'})
    d = D['peer_dots']
    out['peer_dots'] = rc.dot_pair_chart([{'label': n, 'start': a, 'end': b, 'highlight': n.startswith('Walmart')} for n, a, b in d['rows']], {
        'x_min': 0, 'x_max': 12, 'x_step': 2, 'fmt': '{:.0f}%', 'value_fmt': '{:.1f}%', 'change_fmt': '{:+.1f} pts', 'start_name': 'Ten years earlier', 'end_name': 'Latest fiscal year',
        'label': 'Operating margin ten years earlier and in the latest fiscal year, Walmart and five competitors'})
    d = D['opex_change']
    out['opex_change'] = rc.column_chart(['FY%d' % (y % 100) for y in d['years']], [{'name': 'Change in operating expenses / revenue', 'values': d['values']}], {
        'y_min': -80, 'y_max': 120, 'y_step': 40, 'fmt': {'fmt': '{:.0f}', 'sign': 'plus'}, 'labels': 'all', 'legend': False, 'height': 250, 'bar_max': 22,
        'highlight': [i for i, y in enumerate(d['years']) if y in (2016, 2017)],
        'label': "Change in Walmart's operating expenses as a share of revenue, by fiscal year, in basis points"})
    d = D['paymix']
    texts = ['Performance shares, on ROI and sales: 68%', 'Annual cash incentive, on operating income and sales: 14%', 'Restricted stock 12%', 'Salary 6%']
    cols = [BLUE, GREY, LIGHT, '#ececec']
    out['paymix'] = rc.stacked_bars([{'label': '', 'parts': [{'name': n, 'value': v, 'color': c, 'text': t, 'bold': i == 0} for i, ((n, v), c, t) in enumerate(zip(d['parts'], cols, texts))]}],
                                    {'fmt': '{:.0f}%', 'x_max': 100, 'label': "The chief executive's target pay for fiscal 2026 by element"})
    d = D['owner']
    texts = ['Walton Enterprises 44%', 'Other shareholders 56%', 'Directors and officers: under 1%']
    out['owner'] = rc.stacked_bars([{'label': '', 'parts': [{'name': n, 'value': v, 'color': c, 'text': t, 'bold': i == 0} for i, ((n, v), c, t) in enumerate(zip(d['parts'], (BLUE, LIGHT, GREY), texts))]}],
                                   {'fmt': '{:.0f}%', 'x_max': 100, 'label': "Ownership of Walmart's shares in April 2026"})
    out['thesis_grid'] = thesis_grid(fix)
    return out


def thesis_grid(fix):
    calls = {c['label']: c for c in fix['charts']['thesis_grid']['mini_calls']}
    titles = fix['thesis_titles']
    fmts = {'Revenue and operating profit, fiscal 2012 = 100': '{:.0f}', 'Gross margin and operating expenses, share of revenue': '{:.1f}%',
            'Change in operating margin, fiscal 2024 to 2026, basis points': '{:.0f} bp', 'Operating margin: reported, base case and the path the price needs': '{:.1f}%',
            'Value per share by method, against the share price': '${:.0f}', 'Advertising revenue and membership fees, fiscal 2025 and 2026, billions of dollars': '${:.1f}B'}
    order = ['Revenue and operating profit, fiscal 2012 = 100', 'Gross margin and operating expenses, share of revenue',
             'Advertising revenue and membership fees, fiscal 2025 and 2026, billions of dollars', 'Change in operating margin, fiscal 2024 to 2026, basis points',
             'Operating margin: reported, base case and the path the price needs', 'Value per share by method, against the share price']
    panels = []
    for title, lab in zip(titles, order):
        c = calls[lab]
        if c['primitive'] == '_mini_lines':
            panels.append({'title': title, 'kind': 'line', 'x_labels': c['xs'], 'label': lab,
                           'series': [{'name': s['name'], 'values': s['values'], 'color': s['color'], 'dash': s['dash']} for s in c['series']],
                           'spec': {'y_min': c['lo'], 'y_max': c['hi'], 'fmt': fmts[lab]}})
        else:
            panels.append({'title': title, 'kind': 'bars', 'label': lab, 'rows': [{'label': r['name'], 'value': r['value'], 'color': r['color']} for r in c['rows']],
                           'spec': {'x_max': c['hi'], 'fmt': fmts[lab], 'ref': {'value': c['ref'][0], 'label': c['ref'][1]} if c['ref'] else None}})
    return rc.small_multiples(panels, {'columns': 3, 'label': 'The argument in six charts'})


def _num(s):
    return float(re.sub(r'[^\d.\-]', '', s))


def build_tables(fix):
    T = fix['tables']
    price = fix['price']
    out = {}
    for k in ('multiples', 'pe_history', 'st_income', 'st_balance', 'st_cash', 'segment_forecast'):
        c = T[k]['calls'][0]
        out['table:' + k] = {'head': c['head'], 'rows': c['rows'], 'bold_rows': c['bold_rows']}
    for k in ('value_grid', 'growth_grid'):
        c = T[k]['calls'][0]
        out['table:' + k] = rc.heat_grid([r[0] for r in c['rows']], c['head'][1:], [[_num(x) for x in r[1:]] for r in c['rows']],
                              {'fmt': '${:.0f}', 'corner': c['head'][0], 'threshold': price, 'caption': 'Value per share; bold where it reaches the share price of $%.2f' % price})
    adv = T['advantage']['rows']
    out['table:advantage'] = {'head': ['Source of advantage', 'Benefit shown', 'Barrier shown', 'Verdict'], 'rows': [['**%s**' % r[0]] + r[1:] for r in adv], 'align': ['', '', '', '']}
    return out


def build_appendix(fix):
    A = fix['appendix']
    tables = []
    for t in A['tables']:
        if 'from_table' in t:
            c = fix['tables'][t['from_table']]['calls'][0]
            tables.append({'title': t['title'], 'head': c['head'], 'rows': c['rows'], 'bold_rows': c['bold_rows'], 'source': t['source'], 'cls': 'wide'})
        else:
            tables.append({'title': t['title'], 'head': t['head'], 'rows': t['rows'], 'source': t['source'], 'cls': t['cls']})
    return {'title': 'Financial appendix', 'intro': A['intro'], 'tables': tables, 'note': A['note']}


def exhibits(fix):
    out = build_charts(fix)
    out.update(build_tables(fix))
    return out


# Labels the prototype drew that the re-rendered chart does not draw word for word, and why. The numbers in each are
# still on the chart (checked by the test), except where the reason says otherwise.
DIFFERENCES = {
    'index': {'Revenue': 'legend dropped: the end labels "Revenue 160" and "Operating profit 113" name the lines',
              'Operating profit': 'legend dropped: the end labels name the lines'},
    'seg_share': {}, 'paymix': {'Restricted stock 12%, salary 6%': 'two labels in place of one: the placer found room for "Restricted stock 12%" and "Salary 6%" separately'},
    'peer_panels': {'Dark line: the competitor.': 'key replaced by direct end labels on each panel',
                    'Grey line: Walmart, 5.9% to 4.2%.': 'key replaced by a direct "Walmart 4.2%" end label on each panel; the 5.9% start is in the data table',
                    'Fourteen years earlier to the': 'axis now labelled on each panel ("14 years earlier", "Latest year")',
                    'latest fiscal year.': 'axis now labelled on each panel'},
    'rates': {}, 'required': {},
}
TOOLTIP_DIFFERENCES = {
    'opex_change': 'tooltips name the year as on the axis ("FY13") where the prototype wrote "FY2013"; the values are the same',
}
