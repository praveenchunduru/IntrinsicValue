"""SVG chart primitives for the research report's reading copy. Standard library only.

Every primitive takes plain lists and dicts and a spec (units, number format, highlight,
annotations; never a title, which the exhibit carries in the HTML around the chart) and
returns a Chart: the SVG markup as a string, with the chart's data table and the box of
every label it drew attached.

The house rules for charts: one value axis and no dual axes, direct labels in place of
legends where a line or bar can carry its own name, thin marks, and a two-color palette
(blue for the subject, orange for contrast or decreases, greys for context).

Labels are sized from their text. Text width is estimated from Helvetica's character
widths with a margin for the system sans-serif faces the page asks for, and each label is
placed where it overlaps no other label and stays on the canvas: end labels are spread
vertically, bar values move inside or are thinned when they crowd, axis labels are
thinned or wrapped, and margins grow to fit the longest label instead of clipping it.

Accessibility: each SVG has role="img", a <title> and a <desc> that reads out its data,
and Chart.data_table() gives the same data as an HTML table for screen readers.
"""
from __future__ import annotations

import hashlib
import html
import math
import re

BLUE = '#2a78d6'
ORANGE = '#eb6834'
INK = '#363737'
MUTED = '#868787'
GRID = '#e6e6e6'
ZERO = '#cfcfcf'
GREY = '#9a9b9b'
DARK = '#5c5d5d'
LIGHT = '#d9dada'
PALE = '#ececec'
SANS = "'SF Pro Display',-apple-system,system-ui,Inter,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"

ROLES = {'subject': BLUE, 'contrast': ORANGE, 'context': GREY, 'dark': DARK, 'light': LIGHT, 'pale': PALE,
         'increase': BLUE, 'decrease': ORANGE, 'total': DARK, 'gap': ORANGE, 'muted': '#c9caca'}

# Helvetica advance widths, characters 32 to 126, in thousandths of an em (parentheses and hyphen widened to SF Pro's).
_W = ([278, 278, 355, 556, 556, 889, 667, 191, 360, 360, 389, 584, 278, 370, 278, 278] + [556] * 10
      + [278, 278, 584, 584, 584, 556, 1015]
      + [667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611]
      + [278, 278, 278, 469, 556, 333]
      + [556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500]
      + [334, 260, 334, 584])
_SPECIAL = {'’': 222, '‘': 222, '“': 333, '”': 333, '–': 556, '—': 1000, '−': 584,
            ' ': 278, '•': 350, '×': 584, '…': 1000, 'é': 556, 'è': 556, '£': 556, '€': 556}
WIDTH_FACTOR = 1.08   # SF Pro, Segoe UI and Roboto set a little wider than Helvetica; checked against Chrome on macOS
BOLD_FACTOR = 1.07
ASCENT, DESCENT = 0.76, 0.24
PAD = 2.0             # clearance kept between any two labels, in canvas units


class ChartError(ValueError):
    """Raised when a chart is given data it cannot draw (empty series, a zero-width domain)."""


class Chart(str):
    """An SVG (or, for small multiples and grids, HTML) string with its data and label boxes attached.

    Attributes: kind ('svg' or 'html'), title, columns and rows (the data table),
    boxes (x0, y0, x1, y1, text) of every label drawn, rules (boxes of reference lines that
    no label may cross), dropped (labels that found no clear place and are left to the
    tooltip and data table), width and height of the canvas.
    """

    def __new__(cls, markup, **attrs):
        obj = str.__new__(cls, markup)
        obj.__dict__.update(attrs)
        return obj

    def data_table(self, cls='sr-only', table_id=None):
        """The chart's data as an HTML table, for screen readers."""
        return data_table_html(self.__dict__.get('title', ''), self.__dict__.get('columns', []), self.__dict__.get('rows', []), cls, table_id)


# ---------------------------------------------------------------- text measure and number formats
def text_width(text, size=12, weight=None):
    """Estimated advance width of a label in canvas units."""
    units = 0
    for ch in str(text):
        o = ord(ch)
        units += _W[o - 32] if 32 <= o <= 126 else _SPECIAL.get(ch, 600)
    w = units / 1000.0 * size * WIDTH_FACTOR
    if weight and int(weight) >= 600:
        w *= BOLD_FACTOR
    return w


def text_box(x, y, text, size=12, anchor='start', weight=None):
    """Box (x0, y0, x1, y1) of one line of text drawn with its baseline at y."""
    w = text_width(text, size, weight)
    x0 = x if anchor == 'start' else (x - w / 2.0 if anchor == 'middle' else x - w)
    return (x0, y - ASCENT * size, x0 + w, y + DESCENT * size)


def wrap(text, max_width, size=12, weight=None):
    """Greedy word wrap; a single word wider than max_width stays whole."""
    words, lines, cur = str(text).split(), [], ''
    for word in words:
        trial = (cur + ' ' + word).strip()
        if cur and text_width(trial, size, weight) > max_width:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur or not lines:
        lines.append(cur)
    return lines


_PRESETS = {
    'int': '{:,.0f}', 'num1': '{:,.1f}', 'num2': '{:,.2f}', 'pct0': '{:.0f}%', 'pct1': '{:.1f}%', 'pct2': '{:.2f}%',
    'usd0': '${:,.0f}', 'usd2': '${:,.2f}', 'usdB0': '${:,.0f}B', 'usdB1': '${:,.1f}B', 'x0': '{:.0f}x', 'x1': '{:.1f}x',
    'bp': '{:.0f} bp', 'pts1': '{:.1f} pts',
    'bp_signed': {'fmt': '{:.0f} bp', 'sign': 'parens'}, 'usdB1_signed': {'fmt': '${:,.1f}B', 'sign': 'parens'},
    'pts1_signed': '{:+.1f} pts', 'pct1_trim': {'fmt': '{:.1f}%', 'trim': True}, 'signed_int': '{:+.0f}',
}


def _decimals(fmt):
    m = re.search(r'\.(\d+)[f%]', fmt)
    return int(m.group(1)) if m else 0


def formatter(spec=None, default='{:,.0f}'):
    """A callable number format from a spec.

    The spec is a callable; a preset name ('pct1', 'usdB1', 'bp_signed', ...); a Python
    format string such as '{:.1f}%' or '${:,.0f}'; or a dict with 'fmt' plus 'sign'
    ('parens' for (12 bp) and +12 bp, 'neg_parens' for (12 bp) and 12 bp, 'plus' for +12
    and -12), 'trim' (a whole number drops its decimals: 4.0% becomes 4%)
    and 'prefix'/'suffix'. Values that round to zero never print as -0.
    """
    if spec is None:
        spec = default
    if callable(spec):
        return spec
    if isinstance(spec, str):
        spec = _PRESETS.get(spec, spec)
    if isinstance(spec, str):
        spec = {'fmt': spec}
    base, sign, trim = spec.get('fmt', default), spec.get('sign'), spec.get('trim')
    prefix, suffix = spec.get('prefix', ''), spec.get('suffix', '')
    dec = _decimals(base)

    def f(v):
        if v is None:
            return ''
        v = float(v)
        if abs(v) < 0.5 * 10 ** -dec:
            v = 0.0
        s = base.format(abs(v) if sign in ('parens', 'plus', 'neg_parens') else v)
        if trim and v == int(v):
            s = re.sub(r'\.0+(?=[^\d]*$)', '', s)
        if sign == 'parens':
            s = ('(%s)' % s) if v < 0 else (('+' + s) if v > 0 else s)
        elif sign == 'plus':
            s = ('-' + s) if v < 0 else (('+' + s) if v > 0 else s)
        elif sign == 'neg_parens':
            s = ('(%s)' % s) if v < 0 else s
        return prefix + s + suffix
    return f


def nice_scale(lo, hi, max_ticks=6, include_zero=True):
    """Round axis limits and a step that covers [lo, hi]."""
    if include_zero:
        lo, hi = min(lo, 0.0), max(hi, 0.0)
    if hi == lo:
        hi = lo + 1.0
    raw = (hi - lo) / float(max(max_ticks - 1, 1))
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw - 1e-12)
    return math.floor(lo / step + 1e-9) * step, math.ceil(hi / step - 1e-9) * step, step


def ticks(lo, hi, step):
    n = int(math.floor((hi - lo) / float(step) + 1e-9))
    return [round(lo + i * step, 10) for i in range(n + 1)]


def color_of(item, default=GREY):
    return item.get('color') or ROLES.get(item.get('role') or '', None) or default


# ---------------------------------------------------------------- canvas: elements, label boxes and placement
def _esc(s):
    return html.escape(str(s), quote=False)


def _att(s):
    return html.escape(str(s), quote=True)


def _n(v):
    return ('%.1f' % v).rstrip('0').rstrip('.') if isinstance(v, float) else str(v)


def _overlap(a, b, pad=PAD):
    return a[0] < b[2] + pad and b[0] < a[2] + pad and a[1] < b[3] + pad and b[1] < a[3] + pad


def _area(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return max(w, 0) * max(h, 0)


class _Canvas:
    def __init__(self, width, height, label):
        self.w, self.h, self.label = float(width), float(height), label
        self.parts, self.boxes, self.obstacles, self.soft, self.rules, self.dropped = [], [], [], [], [], []
        self.bottom = 0.0

    # drawing
    def add(self, markup, bottom=None):
        self.parts.append(markup)
        if bottom is not None:
            self.bottom = max(self.bottom, bottom)

    def line(self, x1, y1, x2, y2, col=GRID, w=1, dash=None):
        self.add('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="%s"%s/>' % (
            x1, y1, x2, y2, col, _n(w), (' stroke-dasharray="%s"' % dash) if dash else ''), max(y1, y2))

    def poly(self, pts, col, w=2, dash=None, opacity=None):
        if len(pts) < 2:
            return
        self.add('<polyline points="%s" fill="none" stroke="%s" stroke-width="%s" stroke-linejoin="round" stroke-linecap="round"%s%s/>' % (
            ' '.join('%.1f,%.1f' % p for p in pts), col, _n(w), (' stroke-dasharray="%s"' % dash) if dash else '',
            (' opacity="%s"' % _n(opacity)) if opacity is not None else ''), max(p[1] for p in pts))

    def dot(self, x, y, col, r=4.5, tip=None, hollow=False, obstacle=True):
        fill, stroke = ('#fff', col) if hollow else (col, '#fff')
        self.add('<circle cx="%.1f" cy="%.1f" r="%s" fill="%s" stroke="%s" stroke-width="2">%s</circle>' % (
            x, y, _n(r), fill, stroke, ('<title>%s</title>' % _esc(tip)) if tip else ''), y + r)
        if obstacle:
            self.obstacles.append((x - r, y - r, x + r, y + r))

    def hover(self, x, y, tip, r=8):
        self.add('<circle cx="%.1f" cy="%.1f" r="%s" fill="transparent"><title>%s</title></circle>' % (x, y, r, _esc(tip)))

    def rect(self, x, y, w, h, col, tip=None, rx=2.5, opacity=None, obstacle=True):
        w, h = max(w, 1.0), max(h, 1.0)
        self.add('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="%s" fill="%s"%s>%s</rect>' % (
            x, y, w, h, _n(rx), col, (' opacity="%s"' % _n(opacity)) if opacity is not None else '',
            ('<title>%s</title>' % _esc(tip)) if tip else ''), y + h)
        if obstacle:
            self.obstacles.append((x, y, x + w, y + h))

    def hbar(self, x0, x1, y, h, col, tip, opacity=None):
        """A horizontal bar rounded at its outer end."""
        a, b = min(x0, x1), max(x0, x1)
        w = max(b - a, 1.0)
        r = min(4.0, w / 2.0, h / 2.0)
        if x1 >= x0:
            d = 'M%.1f,%.1f H%.1f a%.1f,%.1f 0 0 1 %.1f,%.1f V%.1f a%.1f,%.1f 0 0 1 -%.1f,%.1f H%.1f Z' % (a, y, a + w - r, r, r, r, r, y + h - r, r, r, r, r, a)
        else:
            d = 'M%.1f,%.1f H%.1f a%.1f,%.1f 0 0 0 -%.1f,%.1f V%.1f a%.1f,%.1f 0 0 0 %.1f,%.1f H%.1f Z' % (b, y, b - w + r, r, r, r, r, y + h - r, r, r, r, r, b)
        self.add('<path d="%s" fill="%s"%s><title>%s</title></path>' % (d, col, (' opacity="%s"' % _n(opacity)) if opacity is not None else '', _esc(tip)), y + h)
        self.obstacles.append((a, y, a + w, y + h))

    def text(self, x, y, s, size=12, fill=INK, anchor='start', weight=None, register=True):
        self.add('<text x="%.1f" y="%.1f" font-size="%s" fill="%s" text-anchor="%s"%s>%s</text>' % (
            x, y, _n(size), fill, anchor, (' font-weight="%s"' % weight) if weight else '', _esc(s)))
        box = text_box(x, y, s, size, anchor, weight)
        if register:
            self.boxes.append(box + (str(s),))
        self.bottom = max(self.bottom, box[3])
        return box

    def lines(self, x, y, lines, size=12, fill=INK, anchor='start', weight=None, lh=None):
        lh = lh or size * 1.2
        boxes = [self.text(x, y + i * lh, s, size, fill, anchor, weight) for i, s in enumerate(lines)]
        return (min(b[0] for b in boxes), boxes[0][1], max(b[2] for b in boxes), boxes[-1][3])

    # placement
    def score(self, box, avoid_obstacles=True):
        """0 when the box is on the canvas and clear of every label and mark; larger is worse."""
        s = 0.0
        out = max(0, -box[0]) + max(0, box[2] - self.w) + max(0, -box[1]) + max(0, box[3] - self.h)
        s += out * 1000
        for b in self.boxes:
            if _overlap(box, b):
                s += 100 + 10 * _area(box, b)
        if avoid_obstacles:
            for b in self.obstacles:
                if _overlap(box, b, 0.5):
                    s += 20 + _area(box, b)
        for b in self.soft:
            if _overlap(box, b, 0):
                s += 1
        return s

    def place(self, lines, candidates, size=12, fill=INK, weight=None, lh=None, avoid_obstacles=True, required=True):
        """Draw a label at the first candidate (x, y, anchor) where it is clear; else at the least bad one, kept on the canvas.

        With required=False a label with no clear place is not drawn (it stays in the tooltip and the data table) and None is returned.
        """
        if isinstance(lines, str):
            lines = [lines]
        lh = lh or size * 1.2
        best = None
        for x, y, anchor in candidates:
            boxes = [text_box(x, y + i * lh, s, size, anchor, weight) for i, s in enumerate(lines)]
            box = (min(b[0] for b in boxes), boxes[0][1], max(b[2] for b in boxes), boxes[-1][3])
            dx = (-box[0] + 1 if box[0] < 0 else 0) or ((self.w - 1 - box[2]) if box[2] > self.w else 0)
            if dx:
                x += dx
                box = (box[0] + dx, box[1], box[2] + dx, box[3])
            sc = self.score(box, avoid_obstacles)
            if best is None or sc < best[0]:
                best = (sc, x, y, anchor)
            if sc == 0:
                break
        sc, x, y, anchor = best
        if sc > 0 and not required:
            self.dropped.append(' '.join(lines))
            return None
        return self.lines(x, y, lines, size, fill, anchor, weight, lh)

    def finish(self, columns, rows, kind_hint, crop=False, note=None):
        if not self.label:   # every chart needs an accessible name; the spec's 'label' is the better one
            names = [str(c) for c in (columns or [])[1:] if c] or [str(r[0]) for r in rows[:4]]
            self.label = 'Chart of ' + ', '.join(names)
        h = self.h
        if crop:
            h = math.ceil(self.bottom + 4)
            self.h = h
        uid = 'ch-' + hashlib.sha1((self.label + repr(rows)).encode('utf-8')).hexdigest()[:10]
        desc = describe(columns, rows, note)
        head = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %s %s" role="img" aria-labelledby="%s-t" aria-describedby="%s-d" '
                'style="width:100%%;height:auto;font-family:%s"><title id="%s-t">%s</title><desc id="%s-d">%s</desc>') % (
            _n(self.w), _n(float(h)), uid, uid, _att(SANS), uid, _esc(self.label), uid, _esc(desc))
        return Chart(head + ''.join(self.parts) + '</svg>', kind='svg', chart=kind_hint, title=self.label, columns=columns, rows=rows,
                     boxes=list(self.boxes), rules=list(self.rules), dropped=list(self.dropped), width=self.w, height=float(h), uid=uid)


def describe(columns, rows, note=None):
    """The data in words, for the SVG's <desc>."""
    parts = []
    if columns:
        parts.append('Data, ' + ', '.join(str(c) for c in columns if c != '') + '.')
    for r in rows:
        parts.append(': '.join([str(r[0]), ', '.join(str(c) for c in r[1:])]) + '.')
    if note:
        parts.append(note)
    return ' '.join(parts)


def data_table_html(title, columns, rows, cls='sr-only', table_id=None):
    out = ['<table class="%s"%s><caption>%s</caption>' % (_att(cls), (' id="%s"' % _att(table_id)) if table_id else '', _esc(title))]
    if columns:
        out.append('<thead><tr>' + ''.join('<th scope="col">%s</th>' % _esc(c) for c in columns) + '</tr></thead>')
    out.append('<tbody>')
    for r in rows:
        out.append('<tr><th scope="row">%s</th>%s</tr>' % (_esc(r[0]), ''.join('<td>%s</td>' % _esc(c) for c in r[1:])))
    out.append('</tbody></table>')
    return ''.join(out)


def spread(items, top, bottom, gap):
    """Spread label baselines so that none is closer than its predecessor's height; keep them in [top, bottom].

    items: list of [y, height] in any order; returns the new y values in the same order.
    """
    order = sorted(range(len(items)), key=lambda i: items[i][0])
    ys = [items[i][0] for i in order]
    hs = [max(items[i][1], gap) for i in order]
    for k in range(1, len(ys)):
        ys[k] = max(ys[k], ys[k - 1] + hs[k - 1])
    if ys and ys[-1] + hs[-1] - gap > bottom:
        ys[-1] = bottom - hs[-1] + gap
        for k in range(len(ys) - 2, -1, -1):
            ys[k] = min(ys[k], ys[k + 1] - hs[k])
    if ys and ys[0] < top:
        ys[0] = top
        for k in range(1, len(ys)):
            ys[k] = max(ys[k], ys[k - 1] + hs[k - 1])
    out = [0.0] * len(items)
    for k, i in enumerate(order):
        out[i] = ys[k]
    return out


def _bar_value(cv, x_end, x_start, y, text, size, weight, rule_x=None):
    """A value at the end of a horizontal bar; if it would cross a reference line it goes inside the bar's end, in white, or past the line."""
    box = text_box(x_end + 6, y, text, size, 'start', weight)
    if rule_x is None or not (box[0] - 2 <= rule_x <= box[2] + 2):
        return cv.text(x_end + 6, y, text, size, INK, 'start', weight)
    if text_width(text, size, weight) + 12 <= abs(x_end - x_start):
        return cv.text(x_end - 6, y, text, size, '#fff', 'end', weight)
    return cv.text(rule_x + 6, y, text, size, INK, 'start', weight)


def _legend(cv, items, x0, y, max_x, swatch='line'):
    """Legend entries left to right, wrapping to a new row; returns the y below the legend."""
    x, row_y = x0, y
    for name, col in items:
        w = 20 + text_width(name, 12) + 16
        if x > x0 and x + w > max_x:
            x, row_y = x0, row_y + 18
        if swatch == 'line':
            cv.add('<rect x="%.1f" y="%.1f" width="14" height="3" rx="1.5" fill="%s"/>' % (x, row_y - 5, col))
            cv.text(x + 20, row_y, name)
        else:
            cv.add('<rect x="%.1f" y="%.1f" width="10" height="10" rx="2" fill="%s"/>' % (x, row_y - 9, col))
            cv.text(x + 15, row_y, name)
        x += w
    return row_y + 8


def _legend_rows(items, width):
    rows, x = 1, 0.0
    for name, _ in items:
        w = 20 + text_width(name, 12) + 16
        if x and x + w > width:
            rows, x = rows + 1, 0.0
        x += w
    return rows


def _xlabels(cv, positions, labels, y, slot, size=11, min_gap=8, every=None):
    """Category or year labels under an axis: thinned to every k-th when they would touch, kept on the canvas."""
    idx = [i for i, s in enumerate(labels) if s]
    if not idx:
        return

    def placed(i):
        x, anchor = positions[i], 'middle'
        box = text_box(x, y, labels[i], size, 'middle')
        if box[0] < 0:
            x, anchor = max(positions[i] - 4, 0.5), 'start'
        elif box[2] > cv.w:
            x, anchor = min(positions[i] + 4, cv.w - 0.5), 'end'
        return x, anchor, text_box(x, y, labels[i], size, anchor)
    if len(idx) == len(labels):
        # Every position labelled (years): keep every k-th, k the smallest step at which the kept labels clear.
        k = every or 1
        while True:
            keep = [i for i in idx if i % k == 0]
            boxes = [placed(i)[2] for i in keep]
            if k >= len(labels) or all(b[0] >= a[2] + min_gap for a, b in zip(boxes, boxes[1:])):
                break
            k += 1
    else:
        # Sparse labels: keep each one that clears the last kept, and prefer the final label over its neighbour.
        keep = []
        for i in idx:
            if keep and placed(i)[2][0] < placed(keep[-1])[2][2] + min_gap:
                if i == idx[-1]:
                    keep[-1] = i
                continue
            keep.append(i)
    for i in keep:
        x, anchor, _ = placed(i)
        cv.text(x, y, labels[i], size, MUTED, anchor)


# ---------------------------------------------------------------- line chart
def line_chart(x_labels, series, spec=None):
    """Lines over a category or numeric x axis, labelled at their ends.

    series: [{'name', 'values' (None for gaps), 'role' or 'color', 'width', 'dash',
              'label': False to leave unlabelled, 'end_text': label in place of "name value",
              'bold': bool, 'label_at': index for an inline name label instead of an end label}]
    spec: y_min, y_max, y_step (else a nice scale), y_ticks (explicit tick values), fmt (axis), value_fmt (end labels),
          width (640), height (270), x_values (numeric x positions; x_labels then may be
          empty strings), x_ticks [(x, label)], tick_every, baseline (a value drawn darker),
          forecast_from (index where the forecast starts: a divider and 'forecast_label'),
          shade {'between': [name_a, name_b], 'color', 'opacity', 'label', 'gap_fmt'},
          refs [{'value', 'label', 'at' (index: inline label) , 'dash', 'color'}],
          annotations [{'x' (index or x value), 'y', 'text', 'dot', 'color', 'bold'}],
          legend (bool), hover (bool, default True), dots (end dots, default True).
    """
    spec = dict(spec or {})
    if not series or not any(v is not None for s in series for v in s['values']):
        raise ChartError('a line chart needs at least one value')
    W, H = spec.get('width', 640), spec.get('height', 270)
    fmt = formatter(spec.get('fmt'), '{:,.0f}')
    vfmt = formatter(spec.get('value_fmt')) if spec.get('value_fmt') else fmt
    refs = spec.get('refs') or []
    vals = [v for s in series for v in s['values'] if v is not None] + [r['value'] for r in refs]
    if spec.get('y_min') is None or spec.get('y_max') is None:
        lo, hi, step = nice_scale(min(vals), max(vals), 6, spec.get('include_zero', True))
    else:
        lo, hi = spec['y_min'], spec['y_max']
        step = spec.get('y_step') or nice_scale(lo, hi, 6, False)[2]
    if hi <= lo:
        raise ChartError('y_max must be above y_min')
    tks = spec.get('y_ticks') or ticks(lo, hi, step)
    tick_text = [formatter(spec.get('tick_fmt'))(t) if spec.get('tick_fmt') else fmt(t) for t in tks]
    L = spec.get('left') or max(30.0, max(text_width(t, 11) for t in tick_text) + 12)
    n = len(x_labels)
    xs = spec.get('x_values') or list(range(n))
    xlo, xhi = spec.get('x_min', min(xs)), spec.get('x_max', max(xs))
    if xhi == xlo:
        xhi = xlo + 1
    # End labels: series that reach the last x, and refs without an inline position, share the right-hand column.
    end_items, inline_items = [], []
    for s in series:
        last = max((i for i, v in enumerate(s['values']) if v is not None), default=None)
        if last is None or s.get('label') is False:
            continue
        text = s.get('end_text') or ('%s %s' % (s['name'], vfmt(s['values'][last]))).strip()
        bold = s.get('bold', color_of(s) == BLUE)
        entry = {'s': s, 'i': last, 'text': text, 'bold': bold}
        if s.get('label_at') is not None:
            inline_items.append(entry)
        elif xs[last] == xhi or spec.get('end_labels_right'):
            end_items.append(entry)
        else:
            inline_items.append(entry)
    for r in refs:
        if r.get('label') and r.get('at') is None:
            end_items.append({'ref': r, 'text': r['label'], 'bold': r.get('bold', False)})
    size = spec.get('label_size', 12)
    max_r = spec.get('max_right', 0.40 * W)
    widest = max([text_width(e['text'], size, 600 if e['bold'] else None) for e in end_items] or [0])
    R = spec.get('right')
    if R is None:
        R = min(widest + 16, max_r) if end_items else 12
    for e in end_items:
        e['lines'] = wrap(e['text'], R - 14, size, 600 if e['bold'] else None)
    legend_items = [(s['name'], color_of(s)) for s in series] if spec.get('legend') else []
    T = 14 + (18 * _legend_rows(legend_items, W - L) if legend_items else 0) + spec.get('top_extra', 0)
    B = 28
    cv = _Canvas(W, H, spec.get('label', ''))
    X = lambda v: L + (v - xlo) * (W - L - R) / float(xhi - xlo)
    Y = lambda v: T + (hi - v) * (H - T - B) / float(hi - lo)
    for t, s in zip(tks, tick_text):
        base = spec.get('baseline')
        cv.line(L, Y(t), W - R, Y(t), ZERO if (base is not None and abs(t - base) < 1e-9) or (t == 0 and lo < 0) else GRID)
        cv.text(L - 6, Y(t) + 4, s, 11, MUTED, 'end')
    if spec.get('x_ticks'):
        for xv, lab in spec['x_ticks']:
            cv.text(X(xv), H - 8, lab, 11, MUTED, 'middle')
    else:
        slot = (W - L - R) / float(max(n - 1, 1)) if not spec.get('x_values') else 9999
        _xlabels(cv, [X(x) for x in xs], list(x_labels), H - 8, slot, every=spec.get('tick_every'))
    ff = spec.get('forecast_from')
    if ff is not None:
        fx = X((xs[ff - 1] + xs[ff]) / 2.0) if 0 < ff < len(xs) else X(xs[ff])
        cv.line(fx, T, fx, H - B, '#bdbdbd', 1, '3 3')
        cv.place(spec.get('forecast_label', 'Forecast'), [(fx + 5, T + 10, 'start'), (fx - 5, T + 10, 'end')], 11, MUTED)
    sh = spec.get('shade')
    if sh:
        by = {s['name']: s['values'] for s in series}
        a, b = by[sh['between'][0]], by[sh['between'][1]]
        idx = [i for i in range(len(a)) if a[i] is not None and b[i] is not None]
        pts = [(X(xs[i]), Y(a[i])) for i in idx] + [(X(xs[i]), Y(b[i])) for i in reversed(idx)]
        cv.add('<polygon points="%s" fill="%s" opacity="%s"/>' % (' '.join('%.1f,%.1f' % p for p in pts), sh.get('color', BLUE), _n(sh.get('opacity', 0.08))))
    for r in refs:
        cv.line(L, Y(r['value']), W - R, Y(r['value']), r.get('color', DARK), r.get('width', 1), r.get('dash', '5 4'))
    # Lines, drawn context first so the subject sits on top.
    order = sorted(series, key=lambda s: {GREY: 0, LIGHT: 0, DARK: 1}.get(color_of(s), 2))
    for s in order:
        col, w, dash = color_of(s), s.get('width', 2), s.get('dash')
        v = s['values']
        # Each step between two adjacent values takes the series' dash, or the forecast dash past forecast_from.
        segs = []
        for i in range(1, len(v)):
            if v[i] is None or v[i - 1] is None:
                continue
            st = dash or ('6 4' if (ff is not None and s.get('forecast_dash') and i >= ff) else None)
            a, b = (X(xs[i - 1]), Y(v[i - 1])), (X(xs[i]), Y(v[i]))
            if segs and segs[-1][1] == st and segs[-1][0][-1] == a:
                segs[-1][0].append(b)
            else:
                segs.append(([a, b], st))
        for pts, st in segs:
            cv.poly(pts, col, w, st)
        if spec.get('hover', True):
            for i, val in enumerate(v):
                if val is not None:
                    cv.hover(X(xs[i]), Y(val), '%s, %s: %s' % (s['name'], (x_labels[i] if i < len(x_labels) else '') or _n(float(xs[i])), vfmt(val)))
        last = max((i for i, val in enumerate(v) if val is not None), default=None)
        if last is not None and spec.get('dots', True) and s.get('dot', True):
            cv.dot(X(xs[last]), Y(v[last]), col, 4)
        for i in s.get('dots_at', []):
            cv.dot(X(xs[i]), Y(v[i]), col, 4)
    # Tick labels and marks are in; now the shade's labels, then the end column, then inline labels and annotations.
    if sh and (sh.get('gap_fmt') or sh.get('label')):
        by = {s['name']: s['values'] for s in series}
        a, b = by[sh['between'][0]], by[sh['between'][1]]
        idx = [i for i in range(len(a)) if a[i] is not None and b[i] is not None]
        if sh.get('gap_fmt'):
            gf = formatter(sh['gap_fmt'])
            for i, anchor, dx in ((idx[0], 'start', 8), (idx[-1], 'end', -8)):
                cv.place(gf(a[i] - b[i]), [(X(xs[i]) + dx, Y((a[i] + b[i]) / 2.0) + 4, anchor)], 12, INK, 600, avoid_obstacles=False)
        if sh.get('label'):
            m = idx[len(idx) // 2]
            cv.place(sh['label'], [(X(xs[m]), Y((a[m] + b[m]) / 2.0) + 4, 'middle')], 11, MUTED, avoid_obstacles=False)
    if end_items:
        lh = size * 1.2
        want = []
        for e in end_items:
            yv = e['ref']['value'] if 'ref' in e else e['s']['values'][e['i']]
            want.append([Y(yv) + 4, lh * len(e['lines'])])
        ys = spread(want, ASCENT * size + 1, H - DESCENT * size - 1 - lh * 0, lh)
        for e, yy in zip(end_items, ys):
            xx = (X(xs[e['i']]) + 10) if 's' in e else (W - R + 10)
            cv.lines(xx, yy, e['lines'], size, INK, 'start', 600 if e['bold'] else None)
    for e in inline_items:
        s, i = e['s'], e['s'].get('label_at', e['i'])
        if s.get('label_at') is not None:
            text = s.get('inline_text', s['name'])
        else:
            text = e['text']
        px, py = X(xs[i]), Y(s['values'][i])
        cands = [(px + 8, py - 9, 'start'), (px - 8, py - 9, 'end'), (px + 8, py + 16, 'start'), (px - 8, py + 16, 'end'), (px, py - 10, 'middle'), (px, py + 18, 'middle')]
        cv.place(text, cands, size, INK, 600 if e['bold'] else None)
    for r in refs:
        if r.get('label') and r.get('at') is not None:
            px, py = X(xs[r['at']] if r['at'] < len(xs) else r['at']), Y(r['value'])
            cv.place(r['label'], [(px, py - 6, 'start'), (px, py + 14, 'start'), (px, py - 6, 'end')], 11, r.get('color', DARK), avoid_obstacles=False)
    for a in spec.get('annotations') or []:
        xv = a['x'] if spec.get('x_values') else xs[a['x']]
        px, py = X(xv), Y(a['y'])
        if a.get('dot'):
            cv.dot(px, py, a.get('color', BLUE), a.get('r', 4.5))
        cands = [(px + 9, py + 14, 'start'), (px + 9, py - 8, 'start'), (px - 9, py - 8, 'end'), (px - 9, py + 14, 'end'), (px, py - 11, 'middle'), (px, py + 19, 'middle')]
        if a.get('position') == 'above':
            cands = cands[1:2] + cands
        cv.place(a['text'], cands, a.get('size', 11.5), INK, 600 if a.get('bold') else None)
    if legend_items:
        _legend(cv, legend_items, L, 12, W - R)
    columns = [spec.get('x_name', '')] + [s['name'] for s in series]
    rows = []
    for i in range(len(xs)):
        lab = (x_labels[i] if i < len(x_labels) and x_labels[i] else _n(float(xs[i])))
        rows.append([lab] + [vfmt(s['values'][i]) if i < len(s['values']) and s['values'][i] is not None else '' for s in series])
    note = '; '.join('%s: %s' % (r.get('label') or 'Reference', fmt(r['value'])) for r in refs) or None
    return cv.finish(columns, rows, 'line', note=note)


# ---------------------------------------------------------------- column chart (grouped, stacked, 100%)
def column_chart(categories, series, spec=None):
    """Vertical columns, grouped or stacked, positive and negative.

    series: [{'name', 'values', 'role' or 'color', 'colors': per-category colors}]
    spec: y_min, y_max, y_step, y_ticks, fmt (axis), label_fmt (value labels), total_fmt (stack totals),
          stacked, percent (stacked to 100), labels ('auto', 'all', 'none', 'last' or a list of
          category indices), highlight (category indices drawn in the subject color when there
          is one series), refs [{'value', 'label', 'bold'}] (dashed lines labelled at the right),
          legend (default when more than one series), width (640), height (250), bar_max (24),
          tip_fmt (tooltips and the data table, when they need more precision than the labels).
    """
    spec = dict(spec or {})
    if not categories or not series:
        raise ChartError('a column chart needs categories and series')
    W, H = spec.get('width', 640), spec.get('height', 250)
    stacked = spec.get('stacked') or spec.get('percent')
    k, n = len(series), len(categories)
    mat = [[(s['values'][i] if i < len(s['values']) else None) for i in range(n)] for s in series]
    if spec.get('percent'):
        for i in range(n):
            tot = sum(abs(m[i] or 0) for m in mat) or 1.0
            for m in mat:
                if m[i] is not None:
                    m[i] = 100.0 * m[i] / tot
    fmt = formatter(spec.get('fmt'), '{:,.0f}')
    lfmt = formatter(spec.get('label_fmt')) if spec.get('label_fmt') else fmt
    tfmt = formatter(spec.get('total_fmt')) if spec.get('total_fmt') else lfmt
    pfmt = formatter(spec.get('tip_fmt')) if spec.get('tip_fmt') else lfmt
    refs = spec.get('refs') or []
    if stacked:
        pos = [sum(max(m[i] or 0, 0) for m in mat) for i in range(n)]
        neg = [sum(min(m[i] or 0, 0) for m in mat) for i in range(n)]
        dmin, dmax = min(neg + [0]), max(pos + [0])
    else:
        flat = [v for m in mat for v in m if v is not None]
        dmin, dmax = min(flat + [0]), max(flat + [0])
    dmin, dmax = min([dmin] + [r['value'] for r in refs]), max([dmax] + [r['value'] for r in refs])
    if spec.get('y_min') is None or spec.get('y_max') is None:
        lo, hi, step = nice_scale(dmin, dmax, 6, True)
    else:
        lo, hi = spec['y_min'], spec['y_max']
        step = spec.get('y_step') or nice_scale(lo, hi, 6, False)[2]
    legend_items = [(s['name'], color_of(s)) for s in series] if spec.get('legend', k > 1) and k > 1 else []
    ref_w = max([text_width(r['label'], 11.5, 600 if r.get('bold') else None) for r in refs] or [0])
    R = spec.get('right') or ((ref_w + 18) if refs else 10)
    # The axis may gain a step of headroom below; size its labels for the widest it could carry.
    tick_text = [fmt(t) for t in (spec.get('y_ticks') or ticks(lo - 2 * step, hi + 4 * step, step))]
    L = spec.get('left') or max(30.0, max(text_width(t, 11) for t in tick_text) + 12)
    slot = (W - L - R) / float(n)
    cat_lines = [wrap(c, max(slot - 6, 20), 11) for c in categories]
    thin = max(len(c) for c in cat_lines) > 3 or any(text_width(w, 11) > slot - 4 for c in categories for w in str(c).split())
    if thin:
        cat_lines = [[c] for c in categories]
    nl = max(len(c) for c in cat_lines)
    T = 18 + (18 * _legend_rows(legend_items, W - L) if legend_items else 0)
    B = 16 + 13 * nl
    lsize = 10.5
    # Headroom: a value label must sit inside the plot, above the tallest column and below the lowest.
    for _ in range(4):
        Y = lambda v: T + (hi - v) * (H - T - B) / float(hi - lo)
        if Y(dmax) - 5 - ASCENT * lsize < T - 4 and spec.get('labels', 'auto') != 'none' and spec.get('y_max') is None:
            hi += step
            continue
        if dmin < 0 and Y(dmin) + 13 + DESCENT * lsize > H - B and spec.get('y_min') is None:
            lo -= step
            continue
        break
    Y = lambda v: T + (hi - v) * (H - T - B) / float(hi - lo)
    cv = _Canvas(W, H, spec.get('label', ''))
    tks = spec.get('y_ticks') or ticks(lo, hi, step)
    for t in tks:
        cv.line(L, Y(t), W - R, Y(t), ZERO if (t == 0 and lo < 0) else GRID)
        cv.text(L - 6, Y(t) + 4, fmt(t), 11, MUTED, 'end')
    bw = min(spec.get('bar_max', 24), (slot - 8) / (1 if stacked else k) - 2)
    hl = set(spec.get('highlight') or [])
    centers = [L + slot * (i + 0.5) for i in range(n)]
    labels_mode = spec.get('labels', 'auto')
    value_labels = []   # (x, y, text, bold, series index, category index, inside_y)
    for i in range(n):
        base_p, base_n = 0.0, 0.0
        for j, s in enumerate(series):
            v = mat[j][i]
            if v is None:
                continue
            col = (s.get('colors') or [None] * n)[i] or color_of(s)
            if hl and k == 1 and not s.get('colors'):
                col = BLUE if i in hl else GREY
            if stacked:
                if v >= 0:
                    y0, y1 = Y(base_p), Y(base_p + v)
                    base_p += v
                else:
                    y0, y1 = Y(base_n), Y(base_n + v)
                    base_n += v
                x0 = centers[i] - bw / 2.0
            else:
                x0 = centers[i] - (k * (bw + 2) - 2) / 2.0 + j * (bw + 2)
                y0, y1 = Y(0), Y(v)
            top, h = min(y0, y1), abs(y1 - y0)
            cv.rect(x0, top + (1 if stacked else 0), bw, max(h - (2 if stacked else 0), 1), col, '%s, %s: %s' % (categories[i], s['name'], pfmt(v)))
            if not stacked:
                value_labels.append((x0 + bw / 2.0, (y1 - 5) if v >= 0 else (y1 + 13), lfmt(v), i in hl, j, i))
        if stacked:
            value_labels.append((centers[i], Y(base_p) - 5, tfmt(base_p + (base_n if spec.get('net_total') else 0)), True, -1, i))
    chosen = _choose_value_labels(value_labels, labels_mode, k, n, lsize, stacked)
    for x, y, t, bold, j, i in chosen:
        cv.text(x, y, t, lsize, INK, 'middle', 600 if (bold or stacked or spec.get('label_bold')) else None)
    if thin:
        _xlabels(cv, centers, list(categories), H - 8, slot)
    else:
        for i, lines in enumerate(cat_lines):
            for li, s in enumerate(lines):
                cv.text(centers[i], H - B + 16 + 13 * li, s, 11, MUTED, 'middle')
    ref_items = []
    for r in refs:
        cv.line(L, Y(r['value']), W - R, Y(r['value']), r.get('color', DARK), 1, r.get('dash', '5 4'))
        ref_items.append([Y(r['value']) + 4, 11.5 * 1.2])
    for r, yy in zip(refs, spread(ref_items, 10, H - B, 14)):
        cv.text(W - R + 8, yy, r['label'], 11.5, INK, 'start', 600 if r.get('bold') else None)
    if legend_items:
        _legend(cv, legend_items, L, 15, W - R, 'square')
    columns = [spec.get('x_name', '')] + [s['name'] for s in series] + (['Total'] if stacked and k > 1 else [])
    rows = []
    for i in range(n):
        r = [categories[i]] + [pfmt(mat[j][i]) if mat[j][i] is not None else '' for j in range(k)]
        if stacked and k > 1:
            r.append(tfmt(sum(m[i] or 0 for m in mat)))
        rows.append(r)
    return cv.finish(columns, rows, 'column', note='; '.join('%s: %s' % (r['label'], fmt(r['value'])) for r in refs) or None)


def _choose_value_labels(cands, mode, k, n, size, stacked):
    """Value labels to draw: as asked, then thinned until no two touch."""
    if mode == 'none' or mode is False:
        return []
    if isinstance(mode, (list, tuple, set)):
        return [c for c in cands if c[5] in mode]
    if mode == 'last':
        cands = [c for c in cands if c[4] in (k - 1, -1)]
    elif mode == 'auto' and not stacked and k > 2:
        cands = [c for c in cands if c[4] == k - 1]

    def clear(cs):
        boxes = [text_box(x, y, t, size, 'middle', 600) for x, y, t, _, _, _ in cs]
        return not any(_overlap(boxes[a], boxes[b], 1.0) for a in range(len(boxes)) for b in range(a + 1, len(boxes)))
    if clear(cands) or mode == 'all':
        return cands
    if not stacked and k > 1:
        last = [c for c in cands if c[4] == k - 1]
        if clear(last):
            return last
        cands = last
    for step in (2, 3, 4, 5):
        thin = [c for c in cands if c[5] % step == (n - 1) % step or c[3]]
        if clear(thin):
            return thin
    return []


# ---------------------------------------------------------------- horizontal bars
def hbar_chart(rows, spec=None):
    """Horizontal bars, one row per item, with the value at the end of each bar.

    rows: [{'label', 'value', 'highlight', 'muted', 'bold', 'role' or 'color', 'text'}]
    spec: fmt, tip_fmt, sort ('desc', 'asc' or None), x_max, ref {'value', 'label'}, left (label
          column width, else measured), width (640), row_height (28), bar (17).
    """
    spec = dict(spec or {})
    if not rows:
        raise ChartError('a bar chart needs rows')
    rows = list(rows)
    if spec.get('sort') == 'desc':
        rows.sort(key=lambda r: -r['value'])
    elif spec.get('sort') == 'asc':
        rows.sort(key=lambda r: r['value'])
    W, rowh, bar = spec.get('width', 640), spec.get('row_height', 28), spec.get('bar', 17)
    fmt = formatter(spec.get('fmt'), '{:,.0f}')
    pfmt = formatter(spec.get('tip_fmt')) if spec.get('tip_fmt') else fmt
    texts = [r.get('text') or fmt(r['value']) for r in rows]
    tips = [(t if pfmt(r['value']) == t else '%s (%s)' % (t, pfmt(r['value']))) for r, t in zip(rows, texts)]
    bold = [bool(r.get('bold', r.get('highlight'))) for r in rows]
    left = spec.get('left') or min(max(text_width(r['label'], 12, 600 if b else None) for r, b in zip(rows, bold)) + 22, 0.45 * W)
    lab_lines = [wrap(r['label'], left - 16, 12, 600 if b else None) for r, b in zip(rows, bold)]
    heights = [max(rowh, 15 * len(ls) + 8) for ls in lab_lines]
    ref = spec.get('ref')
    T = 6 + (16 if ref and ref.get('label') else 0)
    H = T + sum(heights) + 8
    vmin = min([0.0] + [r['value'] for r in rows])
    vmax = spec.get('x_max') or max([0.0] + [r['value'] for r in rows] + ([ref['value']] if ref else []))
    negw = max([text_width(t, 12, 600) + 10 for r, t in zip(rows, texts) if r['value'] < 0] or [0])
    plot0 = left + negw
    # The plot ends where the widest value label still fits on the canvas.
    P = W - plot0 - 4
    for r, t, b in zip(rows, texts, bold):
        if r['value'] > 0:
            frac = (r['value'] - vmin) / float(vmax - vmin)
            P = min(P, (W - 4 - plot0 - 8 - text_width(t, 12, 600 if b else None)) / max(frac, 1e-9))
    X = lambda v: plot0 + (v - vmin) * P / float(vmax - vmin)
    cv = _Canvas(W, H, spec.get('label', ''))
    if vmin < 0:
        cv.line(X(0), T - 2, X(0), H - 6, ZERO)
    y = T
    for r, t, tip, b, ls, hh in zip(rows, texts, tips, bold, lab_lines, heights):
        yy = y + (hh - bar) / 2.0
        col = r.get('color') or ROLES.get(r.get('role') or '') or (BLUE if r.get('highlight') else GREY)
        cv.hbar(X(0), X(r['value']), yy, bar, col, '%s: %s' % (r['label'], tip), 0.45 if r.get('muted') else None)
        ly = yy + bar / 2.0 + 4 - (len(ls) - 1) * 7.5
        cv.lines(left - 10, ly, ls, 12, INK, 'end', 600 if b else None, 15)
        if r['value'] >= 0:
            _bar_value(cv, X(r['value']) + 2, X(0), yy + bar / 2.0 + 4, t, 12, 600 if b else None, X(ref['value']) if ref else None)
        else:
            cv.text(X(r['value']) - 8, yy + bar / 2.0 + 4, t, 12, INK, 'end', 600 if b else None)
        y += hh
    if ref:
        cv.line(X(ref['value']), T - 10 if ref.get('label') else T - 2, X(ref['value']), H - 6, INK, 1.5)
        cv.rules.append((X(ref['value']) - 0.75, T - 10, X(ref['value']) + 0.75, H - 6))
        if ref.get('label'):
            cv.place(ref['label'], [(X(ref['value']) - 6, T - 6, 'end'), (X(ref['value']) + 6, T - 6, 'start')], 12, INK, 600, avoid_obstacles=False)
    columns = ['', spec.get('value_name', 'Value')]
    return cv.finish(columns, [[r['label'], t] for r, t in zip(rows, tips)], 'hbar',
                     note=('%s: %s' % (ref.get('label') or 'Reference', fmt(ref['value']))) if ref else None)


# ---------------------------------------------------------------- horizontal stacked bars and 100% bars
def stacked_bars(rows, spec=None):
    """Horizontal stacked bars; with spec percent=True each row is scaled to 100.

    rows: [{'label' (may be empty for a single bar), 'parts': [{'name', 'value', 'role' or
            'color', 'text' (label in place of "name value"), 'label': False}], 'total': text}]
    spec: fmt (segment values), tip_fmt, x_max (a shared scale; default the largest row), percent,
          width (640), bar (24), label_once (label a part name only the first time it appears).
    Segment labels go below or above their segment, wherever they are clear.
    """
    spec = dict(spec or {})
    if not rows:
        raise ChartError('stacked bars need rows')
    W, bar = spec.get('width', 640), spec.get('bar', 24)
    fmt = formatter(spec.get('fmt'), '{:,.0f}')
    pfmt = formatter(spec.get('tip_fmt')) if spec.get('tip_fmt') else fmt
    rows = [dict(r, parts=[dict(p) for p in r['parts']]) for r in rows]
    if spec.get('percent'):
        for r in rows:
            tot = sum(p['value'] for p in r['parts']) or 1.0
            for p in r['parts']:
                p['value'] = 100.0 * p['value'] / tot
    has_labels = any(r.get('label') for r in rows)
    left = (min(max(text_width(r.get('label', ''), 12, 600) for r in rows) + 22, 0.4 * W)) if has_labels else 0
    tot_w = max([text_width(r['total'], 12, 600) + 10 for r in rows if r.get('total')] or [0])
    hi = spec.get('x_max') or max(sum(p['value'] for p in r['parts']) for r in rows)
    R = tot_w + 2
    X = lambda v: left + v * (W - left - R) / float(hi)
    lane = 17
    # Lanes above and below each bar hold the segment labels; the canvas is cropped to what is used.
    nl = 2 + max(len(r['parts']) for r in rows) // 4
    rowh = nl * lane + bar + nl * lane + 6
    H = rowh * len(rows) + 6
    cv = _Canvas(W, H, spec.get('label', ''))
    seen = set()
    pending = []
    for i, r in enumerate(rows):
        yy = nl * lane + i * rowh
        if r.get('label'):
            cv.text(left - 10, yy + bar / 2.0 + 4, r['label'], 12, INK, 'end', 600)
        run = 0.0
        for p in r['parts']:
            x0, x1 = X(run), X(run + p['value'])
            col = color_of(p, GREY)
            cv.rect(x0, yy, max(x1 - x0 - 2, 1.5), bar, col, '%s: %s' % (p['name'], pfmt(p['value'])), rx=3)
            show = p.get('label', True) and not (spec.get('label_once') and p['name'] in seen)
            if show:
                pending.append((p.get('text') or ('%s %s' % (p['name'], fmt(p['value']))), x0, x1, yy, p.get('bold', False)))
            seen.add(p['name'])
            run += p['value']
        if r.get('total'):
            cv.text(X(run) + 6, yy + bar / 2.0 + 4, r['total'], 12, INK, 'start', 600)
    # Larger segments are labelled first, so they get the lane next to the bar.
    pending.sort(key=lambda q: -(q[2] - q[1]))
    for text, x0, x1, yy, b in pending:
        mid = (x0 + x1) / 2.0
        cands = []
        for k in range(nl):
            for ly in (yy + bar + 14 + k * lane, yy - 6 - k * lane):
                cands += [(mid, ly, 'middle'), (x0, ly, 'start'), (x1 - 2, ly, 'end')]
        cv.place(text, cands, 12, INK, 600 if b else None, required=False)
    # Crop: shift everything up so the top lanes that hold nothing are dropped.
    top_used = min([b[1] for b in cv.boxes] + [nl * lane])
    shift = max(top_used - 4, 0)
    if shift:
        body = ''.join(cv.parts)
        cv.parts = ['<g transform="translate(0,-%.1f)">' % shift, body, '</g>']
        cv.boxes = [(b[0], b[1] - shift, b[2], b[3] - shift, b[4]) for b in cv.boxes]
        cv.obstacles = [(b[0], b[1] - shift, b[2], b[3] - shift) for b in cv.obstacles]
        cv.bottom -= shift
    columns = [''] + list(dict.fromkeys(p['name'] for r in rows for p in r['parts']))
    data = []
    for r in rows:
        vals = {p['name']: pfmt(p['value']) for p in r['parts']}
        data.append([r.get('label') or 'Total'] + [vals.get(c, '') for c in columns[1:]])
    return cv.finish(columns, data, 'stacked', crop=True)


# ---------------------------------------------------------------- waterfall
def waterfall(items, spec=None):
    """A bridge drawn as horizontal bars: totals from zero, changes from the running total.

    items: [{'label', 'value', 'kind': 'total' | 'delta' | 'gap', 'text': label override}]
    spec: fmt (e.g. 'bp_signed' or 'usdB1_signed'), tip_fmt, x_min, x_max, width (640), colors by
          kind ({'increase', 'decrease', 'total', 'gap'}), row_height (30), bar (18).
    """
    spec = dict(spec or {})
    if not items:
        raise ChartError('a waterfall needs items')
    W, rowh, bar = spec.get('width', 640), spec.get('row_height', 30), spec.get('bar', 18)
    fmt = formatter(spec.get('fmt'), {'fmt': '{:,.1f}', 'sign': 'parens'})
    pfmt = formatter(spec.get('tip_fmt')) if spec.get('tip_fmt') else fmt
    colors = dict(increase=BLUE, decrease=ORANGE, total=DARK, gap=ORANGE)
    colors.update(spec.get('colors') or {})
    spans, run = [], 0.0
    for it in items:
        if it.get('kind', 'delta') == 'total':
            a, b = 0.0, it['value']
            run = it['value']
        else:
            a, b = run, run + it['value']
            run = b
        spans.append((a, b))
    texts = [it.get('text') or fmt(it['value']) for it in items]
    strong = [it.get('kind') in ('total', 'gap') for it in items]
    lo = spec.get('x_min', min([0.0] + [min(s) for s in spans]))
    hi = spec.get('x_max', max([0.0] + [max(s) for s in spans]))
    left = spec.get('left') or min(max(text_width(it['label'], 12, 600 if s else None) for it, s in zip(items, strong)) + 22, 0.45 * W)
    lab_lines = [wrap(it['label'], left - 16, 12, 600 if s else None) for it, s in zip(items, strong)]
    heights = [max(rowh, 15 * len(ls) + 8) for ls in lab_lines]
    P = W - left - 4
    for (a, b), t, s in zip(spans, texts, strong):
        frac = (max(a, b) - lo) / float(hi - lo)
        P = min(P, (W - 4 - left - 7 - text_width(t, 12, 600 if s else None)) / max(frac, 1e-9))
    X = lambda v: left + (v - lo) * P / float(hi - lo)
    T = 8
    H = T + sum(heights) + 8
    cv = _Canvas(W, H, spec.get('label', ''))
    cv.line(X(0), T - 2, X(0), H - 6, ZERO)
    y, prev_end = T, None
    for it, (a, b), t, s, ls, hh in zip(items, spans, texts, strong, lab_lines, heights):
        kind = it.get('kind', 'delta')
        yy = y + (hh - bar) / 2.0
        col = colors['total'] if kind == 'total' else (colors['gap'] if kind == 'gap' else (colors['increase'] if it['value'] >= 0 else colors['decrease']))
        if kind != 'total' and prev_end is not None:
            cv.line(X(a), yy - (hh - bar) / 2.0 - 1, X(a), yy + 1, '#bdbdbd', 1, '2 2')
        tip = '%s: %s' % (it['label'], pfmt(it['value'])) + ('' if kind == 'total' else ', reaching %s' % pfmt(b))
        cv.hbar(X(a), X(b), yy, bar, col, tip)
        cv.lines(left - 10, yy + bar / 2.0 + 4 - (len(ls) - 1) * 7.5, ls, 12, INK, 'end', 600 if s else None, 15)
        cv.text(max(X(a), X(b)) + 7, yy + bar / 2.0 + 4, t, 12, INK, 'start', 600 if s else None)
        prev_end = b
        y += hh
    rows, run = [], None
    for it, (a, b), t in zip(items, spans, texts):
        rows.append([it['label'], pfmt(it['value']), pfmt(b)])
    return cv.finish(['', spec.get('value_name', 'Value'), 'Running total'], rows, 'waterfall')


# ---------------------------------------------------------------- dot pairs: earlier against latest
def dot_pair_chart(rows, spec=None):
    """Two values per row joined by a line: an earlier value (hollow) and the latest (filled).

    rows: [{'label', 'start', 'end', 'highlight'}]
    spec: x_min, x_max, x_step, fmt (axis), value_fmt (tooltips and data), change_fmt (right-hand column, e.g.
          '{:+.1f} pts'; None to omit), start_name, end_name (the key), width (640).
    """
    spec = dict(spec or {})
    if not rows:
        raise ChartError('a dot-pair chart needs rows')
    W, rowh = spec.get('width', 640), spec.get('row_height', 30)
    fmt = formatter(spec.get('fmt'), '{:,.0f}')
    vfmt = formatter(spec['value_fmt']) if spec.get('value_fmt') else fmt
    cfmt = formatter(spec['change_fmt']) if spec.get('change_fmt') else None
    vals = [v for r in rows for v in (r['start'], r['end'])]
    if spec.get('x_min') is None or spec.get('x_max') is None:
        lo, hi, step = nice_scale(min(vals), max(vals), 7, True)
    else:
        lo, hi = spec['x_min'], spec['x_max']
        step = spec.get('x_step') or nice_scale(lo, hi, 7, False)[2]
    bold = [bool(r.get('highlight')) for r in rows]
    left = spec.get('left') or min(max(text_width(r['label'], 12, 600 if b else None) for r, b in zip(rows, bold)) + 24, 0.4 * W)
    ch = [cfmt(r['end'] - r['start']) for r in rows] if cfmt else [''] * len(rows)
    R = max([text_width(c, 12, 600) for c in ch] + [0]) + 26 if cfmt else 16
    T = 26
    nl = max(len(wrap(r['label'], left - 18, 12, 600 if b else None)) for r, b in zip(rows, bold))
    rowh = max(rowh, 13 * nl + 6)
    H = T + rowh * len(rows) + 26
    X = lambda v: left + (v - lo) * (W - left - R) / float(hi - lo)
    cv = _Canvas(W, H, spec.get('label', ''))
    for g in ticks(lo, hi, step):
        cv.line(X(g), T - 6, X(g), H - 22)
        cv.text(X(g), H - 6, fmt(g), 11, MUTED, 'middle')
    sn, en = spec.get('start_name', 'Earlier'), spec.get('end_name', 'Latest')
    kx = left + 6
    cv.add('<circle cx="%.1f" cy="10" r="4.5" fill="#fff" stroke="%s" stroke-width="2"/>' % (kx, DARK))
    cv.text(kx + 10, 14, sn)
    kx2 = kx + 10 + text_width(sn, 12) + 22
    cv.add('<circle cx="%.1f" cy="10" r="5" fill="%s"/>' % (kx2, DARK))
    cv.text(kx2 + 10, 14, en)
    lab_lines = [wrap(r['label'], left - 18, 12, 600 if b else None) for r, b in zip(rows, bold)]
    for i, (r, b, c) in enumerate(zip(rows, bold, ch)):
        yy = T + i * rowh + rowh / 2.0
        col = BLUE if b else DARK
        cv.line(X(r['start']), yy, X(r['end']), yy, col, 2)
        cv.add('<circle cx="%.1f" cy="%.1f" r="4.5" fill="#fff" stroke="%s" stroke-width="2"><title>%s, %s: %s</title></circle>' % (X(r['start']), yy, col, _esc(r['label']), _esc(sn.lower()), _esc(vfmt(r['start']))))
        cv.add('<circle cx="%.1f" cy="%.1f" r="5.5" fill="%s" stroke="#fff" stroke-width="1.5"><title>%s, %s: %s</title></circle>' % (X(r['end']), yy, col, _esc(r['label']), _esc(en.lower()), _esc(vfmt(r['end']))))
        ls = lab_lines[i]
        cv.lines(left - 12, yy + 4 - (len(ls) - 1) * 6.5, ls, 12, INK, 'end', 600 if b else None, 13)
        if cfmt:
            cv.text(W - R + 14, yy + 4, c, 12, INK, 'start', 600 if b else None)
    columns = ['', sn, en] + (['Change'] if cfmt else [])
    return cv.finish(columns, [[r['label'], vfmt(r['start']), vfmt(r['end'])] + ([c] if cfmt else []) for r, c in zip(rows, ch)], 'dotpair')


# ---------------------------------------------------------------- scatter with labelled points
def scatter(points, spec=None):
    """Labelled points on two value axes (one quantity each; never two scales for one quantity).

    points: [{'label', 'x', 'y', 'highlight', 'size', 'color', 'text' (label override), 'tip'}]
    spec: x_min, x_max, x_step, x_ticks, x_fmt, x_title; y_min, y_max, y_step, y_ticks, y_fmt, y_title;
          curves [{'points': [(x, y)], 'label', 'label_x'}] (dashed reference curves),
          paths [{'points': [(x, y)], 'color', 'width'}] (a line joining points, e.g. a
          company's move over time), width (640), height (320).
    """
    spec = dict(spec or {})
    if not points:
        raise ChartError('a scatter needs points')
    W, H = spec.get('width', 640), spec.get('height', 320)
    xf, yf = formatter(spec.get('x_fmt'), '{:,.0f}'), formatter(spec.get('y_fmt'), '{:,.0f}')
    xs, ys = [p['x'] for p in points], [p['y'] for p in points]
    if spec.get('x_min') is None or spec.get('x_max') is None:
        xlo, xhi, xstep = nice_scale(min(xs), max(xs), 6, False)
    else:
        xlo, xhi, xstep = spec['x_min'], spec['x_max'], spec.get('x_step') or nice_scale(spec['x_min'], spec['x_max'], 6, False)[2]
    if spec.get('y_min') is None or spec.get('y_max') is None:
        ylo, yhi, ystep = nice_scale(min(ys), max(ys), 6, True)
    else:
        ylo, yhi, ystep = spec['y_min'], spec['y_max'], spec.get('y_step') or nice_scale(spec['y_min'], spec['y_max'], 6, False)[2]
    ytk = spec.get('y_ticks') or ticks(ylo, yhi, ystep)
    xtk = spec.get('x_ticks') or ticks(xlo, xhi, xstep)
    ytxt = [yf(t) for t in ytk]
    L = spec.get('left') or max(36.0, max(text_width(t, 11) for t in ytxt) + 12)
    R = spec.get('right', 20)
    T = 28 if spec.get('y_title') else 14
    B = 44 if spec.get('x_title') else 28
    X = lambda v: L + (v - xlo) * (W - L - R) / float(xhi - xlo)
    Y = lambda v: T + (yhi - v) * (H - T - B) / float(yhi - ylo)
    cv = _Canvas(W, H, spec.get('label', ''))
    for t, s in zip(ytk, ytxt):
        cv.line(L, Y(t), W - R, Y(t))
        cv.text(L - 6, Y(t) + 4, s, 11, MUTED, 'end')
    for t in xtk:
        if xlo <= t <= xhi:
            cv.text(X(t), H - B + 20, xf(t), 11, MUTED, 'middle')
    if spec.get('x_title'):
        cv.text((L + W - R) / 2.0, H - 6, spec['x_title'], 11, MUTED, 'middle')
    if spec.get('y_title'):
        cv.text(max(L - 36, 2), 12, spec['y_title'], 11, MUTED)
    for c in spec.get('curves') or []:
        pts = [(X(a), Y(b)) for a, b in c['points'] if xlo <= a <= xhi and ylo <= b <= yhi]
        cv.poly(pts, '#c9caca', 1, '4 4')
        for k in range(0, len(pts), 2):
            cv.soft.append((pts[k][0] - 1, pts[k][1] - 1, pts[k][0] + 1, pts[k][1] + 1))
    for pth in spec.get('paths') or []:
        cv.poly([(X(a), Y(b)) for a, b in pth['points']], pth.get('color', BLUE), pth.get('width', 1.5))
    order = sorted(range(len(points)), key=lambda i: not points[i].get('highlight'))
    for i in order:
        p = points[i]
        col = p.get('color') or (BLUE if p.get('highlight') else DARK)
        r = p.get('size', 6.5 if p.get('highlight') else 5.5)
        cv.dot(X(p['x']), Y(p['y']), col, r, p.get('tip') or '%s: %s, %s' % (p['label'], xf(p['x']), yf(p['y'])))
    for c in spec.get('curves') or []:
        if c.get('label'):
            lx = c.get('label_x', (xlo + xhi) / 2.0)
            near = min(c['points'], key=lambda q: abs(q[0] - lx))
            cv.place(c['label'], [(X(near[0]), Y(near[1]) - 5, 'middle'), (X(near[0]), Y(near[1]) + 13, 'middle')], 10.5, MUTED, avoid_obstacles=True)
    for i in order:
        p = points[i]
        if p.get('label') is None or p.get('show_label') is False:
            continue
        px, py = X(p['x']), Y(p['y'])
        r = p.get('size', 6.5 if p.get('highlight') else 5.5)
        text, weight = p.get('text') or p['label'], 600 if p.get('highlight') else None
        placed = None
        # Rings of candidate spots, nearest first; a label set further out gets a hairline back to its point.
        for ring, d in enumerate((r + 4, 2.4 * r + 12, 4 * r + 24)):
            cands = [(px + d, py + 4, 'start'), (px - d, py + 4, 'end'), (px, py - d - 2, 'middle'), (px, py + d + 10, 'middle'),
                     (px + d - 2, py - d, 'start'), (px + d - 2, py + d + 8, 'start'), (px - d + 2, py - d, 'end'), (px - d + 2, py + d + 8, 'end')]
            if ring == 0 and p.get('label_pos'):
                cands = [cands[['right', 'left', 'above', 'below', 'upper-right', 'lower-right', 'upper-left', 'lower-left'].index(p['label_pos'])]] + cands
            for c in cands:
                box = text_box(c[0], c[1], text, 12, c[2], weight)
                if cv.score(box) == 0:
                    placed = (c, ring, box)
                    break
            if placed:
                break
        if placed is None:
            cv.dropped.append(text)
            continue
        (x0, y0, anchor), ring, box = placed
        if ring:
            tx_, ty_ = min(max(px, box[0]), box[2]), (box[3] if box[3] < py else box[1])
            cv.line(px, py, tx_, ty_, '#bdbdbd', 0.75)
        cv.text(x0, y0, text, 12, INK, anchor, weight)
    columns = ['', spec.get('x_name', 'x'), spec.get('y_name', 'y')]
    return cv.finish(columns, [[p['label'], xf(p['x']), yf(p['y'])] for p in points], 'scatter')


# ---------------------------------------------------------------- small multiples
def mini_line(x_labels, series, spec=None):
    """A small line chart (300 x 170): first and last x labels, end labels, optional light gridlines.

    series: [{'name', 'values', 'role' or 'color', 'width', 'dash', 'label': False}]
    spec: y_min, y_max (shared across panels when given), fmt (gridlines), value_fmt (end labels),
          grid (values for gridlines),
          width (300), height (170).
    """
    spec = dict(spec or {})
    W, H = spec.get('width', 300), spec.get('height', 170)
    fmt = formatter(spec.get('fmt'), '{:,.0f}')
    vfmt = formatter(spec['value_fmt']) if spec.get('value_fmt') else fmt
    vals = [v for s in series for v in s['values'] if v is not None]
    if not vals:
        raise ChartError('a mini line chart needs values')
    lo = spec.get('y_min', min(vals))
    hi = spec.get('y_max', max(vals))
    if hi <= lo:
        hi = lo + 1
    grid = spec.get('grid') or []
    gl = max([text_width(fmt(g), 9) for g in grid] or [0])
    L = (gl + 8) if grid else 6
    ends = []
    for s in series:
        idx = [i for i, v in enumerate(s['values']) if v is not None]
        if idx and s.get('label', True) is not False and s.get('name'):
            ends.append((s, idx[-1], s.get('end_text') or '%s %s' % (s['name'], vfmt(s['values'][idx[-1]]))))
    size = 12
    widest = max([text_width(t, size, 600) for _, _, t in ends] or [0])
    R = spec.get('right') or min(widest + 12, 0.45 * W)
    T, B = 10, 22
    npts = max(len(s['values']) for s in series)
    X = lambda i: L + i * (W - L - R) / float(max(npts - 1, 1))
    Y = lambda v: T + (hi - v) * (H - T - B) / float(hi - lo)
    cv = _Canvas(W, H, spec.get('label', ''))
    for g in grid:
        cv.line(L, Y(g), W - R, Y(g))
        cv.text(L - 4, Y(g) + 3, fmt(g), 9, MUTED, 'end')
    cv.line(L, H - B, W - R, H - B, ZERO)
    xl = [x_labels[0] if x_labels else '', x_labels[-1] if x_labels else '']
    if xl[0]:
        cv.text(X(0), H - 4, xl[0], 12, MUTED, 'start')
    if xl[1]:
        # The last label ends at the last point if it can; else it centres on it, reaching into the margin.
        cv.place(xl[1], [(X(npts - 1), H - 4, 'end'), (X(npts - 1), H - 4, 'middle'), (X(npts - 1) - 6, H - 4, 'start')], 12, MUTED, avoid_obstacles=False)
    for s in sorted(series, key=lambda s: {GREY: 0, LIGHT: 0, '#c9caca': 0}.get(color_of(s), 1)):
        col = color_of(s)
        run = []
        for i, v in enumerate(s['values']):
            if v is None:
                cv.poly(run, col, s.get('width', 2.5), s.get('dash'))
                run = []
            else:
                run.append((X(i), Y(v)))
        cv.poly(run, col, s.get('width', 2.5), s.get('dash'))
        idx = [i for i, v in enumerate(s['values']) if v is not None]
        if idx and s.get('dot', True):
            cv.dot(X(idx[-1]), Y(s['values'][idx[-1]]), col, 4, '%s: %s' % (s['name'] or 'Value', vfmt(s['values'][idx[-1]])))
    lines = [wrap(t, R - 9, size, 600) for _, _, t in ends]
    ys = spread([[Y(s['values'][i]) + 4, size * 1.2 * len(ln)] for (s, i, _), ln in zip(ends, lines)], ASCENT * size + 1, H - B - 2, size * 1.2)
    for (s, i, t), ln, yy in zip(ends, lines, ys):
        cv.lines(X(i) + 7, yy, ln, size, INK, 'start', 600)
    columns = [''] + [s['name'] or 'Value' for s in series]
    rows = [[(x_labels[i] if i < len(x_labels) else str(i))] + [vfmt(s['values'][i]) if i < len(s['values']) and s['values'][i] is not None else '' for s in series] for i in range(npts)]
    if len(x_labels) == 2 and npts > 2:
        rows = [r for k, r in enumerate(rows) if k in (0, npts - 1)]
        rows[0][0], rows[-1][0] = x_labels[0], x_labels[-1]
    return cv.finish(columns, rows, 'mini-line')


def mini_bars(rows, spec=None):
    """A small horizontal bar chart (300 x 170) with values at the bar ends and an optional reference line."""
    spec = dict(spec or {})
    W, H = spec.get('width', 300), spec.get('height', 170)
    fmt = formatter(spec.get('fmt'), '{:,.0f}')
    texts = [fmt(r['value']) for r in rows]
    left = spec.get('left') or min(max(text_width(r['label'], 12.5) for r in rows) + 10, 0.45 * W)
    ref = spec.get('ref')
    rowh, bar = spec.get('row_height', 30), 18
    hi = spec.get('x_max') or max([r['value'] for r in rows] + ([ref['value']] if ref else []))
    P = W - left - 4
    for r, t in zip(rows, texts):
        P = min(P, (W - 3 - left - 5 - text_width(t, 13, 600)) / max(r['value'] / float(hi), 1e-9))
    X = lambda v: left + v * P / float(hi)
    top = 12 + (16 if ref else 0)
    T = top + max((H - top - 12 - rowh * len(rows)) / 2.0, 0)
    cv = _Canvas(W, H, spec.get('label', ''))
    rx = X(ref['value']) if ref else None
    if ref:
        cv.line(rx, 18, rx, H - 6, INK, 1.5)
        cv.rules.append((rx - 0.75, 18, rx + 0.75, H - 6))
    for i, (r, t) in enumerate(zip(rows, texts)):
        yy = T + i * rowh
        cv.hbar(X(0), X(r['value']), yy, bar, color_of(r, BLUE), '%s: %s' % (r['label'], t))
        cv.text(left - 6, yy + 13, r['label'], 12.5, INK, 'end')
        _bar_value(cv, X(r['value']) - 1, X(0), yy + 13, t, 13, 600, rx)
    if ref:
        cv.place(ref['label'], [(rx - 4, 14, 'end'), (rx + 4, 14, 'start')], 12, INK, 600, avoid_obstacles=False)
    return cv.finish(['', 'Value'], [[r['label'], t] for r, t in zip(rows, texts)], 'mini-bars',
                     note=('%s: %s' % (ref['label'], fmt(ref['value']))) if ref else None)


def small_multiples(panels, spec=None):
    """A grid of small charts, each with its title above it (HTML around SVGs, so the grid reflows on a phone).

    panels: [{'title', 'kind': 'line' or 'bars', ...}] where a line panel has x_labels,
            series and spec keys of mini_line, and a bars panel has rows and spec keys of mini_bars.
    spec: columns (3), shared_scale (line panels use one y range), y_min, y_max.
    """
    spec = dict(spec or {})
    cols = spec.get('columns', 3)
    lines = [p for p in panels if p.get('kind', 'line') == 'line']
    if spec.get('shared_scale') and lines:
        allv = [v for p in lines for s in p['series'] for v in s['values'] if v is not None]
        lo, hi = spec.get('y_min', min(allv)), spec.get('y_max', max(allv))
    charts = []
    for p in panels:
        ps = dict(p.get('spec') or {})
        ps.setdefault('label', p.get('label') or p.get('title', ''))
        if p.get('kind', 'line') == 'line':
            if spec.get('shared_scale'):
                ps.setdefault('y_min', lo)
                ps.setdefault('y_max', hi)
            charts.append(mini_line(p.get('x_labels', []), p['series'], ps))
        else:
            charts.append(mini_bars(p['rows'], ps))
    cells = ''.join('<figure><p class="mt">%s</p>%s</figure>' % (_esc(p.get('title', '')), c) for p, c in zip(panels, charts))
    markup = '<div class="mini" style="--mini-cols:%d">%s</div>' % (cols, cells)
    rows = []
    for p, c in zip(panels, charts):
        for r in c.rows:
            rows.append(['%s: %s' % (p.get('title', ''), r[0])] + list(r[1:]))
    return Chart(markup, kind='html', chart='small-multiples', title=spec.get('label', ''), columns=['', 'Values'], rows=rows,
                 panels=charts, boxes=[], width=0.0, height=170.0 * math.ceil(len(panels) / float(cols)), uid='')


# ---------------------------------------------------------------- grid of two interacting assumptions
def _mix(c1, c2, t):
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return '#%02x%02x%02x' % tuple(int(round(x + (y - x) * t)) for x, y in zip(a, b))


def heat_grid(row_labels, col_labels, values, spec=None):
    """A table of one value across two assumptions, each cell tinted by its value.

    values: rows of numbers (None for an empty cell). spec: fmt, corner (heading of the
    row-label column), threshold (cells at or above it are bold, with a stronger tint),
    low and high tint colors, caption. Tints stay light enough for dark text to read.
    """
    spec = dict(spec or {})
    fmt = formatter(spec.get('fmt'), '{:,.0f}')
    flat = [v for r in values for v in r if v is not None]
    if not flat:
        raise ChartError('a grid needs values')
    lo, hi = min(flat), max(flat)
    c_lo, c_hi = spec.get('low_color', '#f6f8fb'), spec.get('high_color', '#c7dbf3')
    thr = spec.get('threshold')
    out = ['<div class="table heat"><table>']
    if spec.get('caption'):
        out.append('<caption class="sr-only">%s</caption>' % _esc(spec['caption']))
    out.append('<thead><tr><th scope="col">%s</th>%s</tr></thead><tbody>' % (_esc(spec.get('corner', '')), ''.join('<th scope="col" class="r">%s</th>' % _esc(c) for c in col_labels)))
    rows = []
    for lab, r in zip(row_labels, values):
        cells = []
        for v in r:
            if v is None:
                cells.append('<td class="r"></td>')
                continue
            t = 0.0 if hi == lo else (v - lo) / float(hi - lo)
            strong = thr is not None and v >= thr
            bg = _mix(c_lo, c_hi, 0.15 + 0.85 * t) if not strong else '#a9c9ef'
            txt = fmt(v)
            cells.append('<td class="r" style="background:%s">%s</td>' % (bg, ('<strong>%s</strong>' % _esc(txt)) if strong else _esc(txt)))
        out.append('<tr><th scope="row">%s</th>%s</tr>' % (_esc(lab), ''.join(cells)))
        rows.append([lab] + [fmt(v) if v is not None else '' for v in r])
    out.append('</tbody></table></div>')
    return Chart(''.join(out), kind='html', chart='grid', title=spec.get('caption', ''), columns=[spec.get('corner', '')] + list(col_labels), rows=rows,
                 boxes=[], width=0.0, height=0.0, uid='')


__all__ = ['Chart', 'ChartError', 'line_chart', 'column_chart', 'hbar_chart', 'stacked_bars', 'waterfall', 'dot_pair_chart', 'scatter',
           'mini_line', 'mini_bars', 'small_multiples', 'heat_grid', 'formatter', 'nice_scale', 'text_width', 'text_box', 'wrap',
           'spread', 'data_table_html', 'BLUE', 'ORANGE', 'GREY', 'DARK', 'LIGHT', 'INK', 'MUTED']
