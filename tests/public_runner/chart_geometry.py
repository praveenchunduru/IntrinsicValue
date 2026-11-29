"""A geometric collision check on a chart's SVG markup, independent of the chart's own records.

Every text element (value labels, totals, tick labels, end labels, names, keys) is measured with real glyph widths,
measured in Chrome in the charts' font (chart_glyphs; never the module's own width estimate, which this check tests), and
checked against every other text element, every mark (bars, columns, dots, data lines, connector
and leader lines) and every reference line or divider, and against the canvas edges. Gridlines and the zero line are
the background and are not checked; a white label drawn inside its own bar is allowed there.
"""
import re
import xml.etree.ElementTree as ET

from investmentideas import report_charts as rc

import chart_glyphs

NS = '{http://www.w3.org/2000/svg}'
BACKGROUND = (rc.GRID, rc.ZERO)
_NUM = re.compile(r'-?[\d.]+')


def _path_box(d):
    nums = [float(v) for v in _NUM.findall(d)]
    m = re.match(r'M([-\d.]+),([-\d.]+) H([-\d.]+) a[-\d.]+,([-\d.]+) 0 0 ([01]) ([-\d.]+),([-\d.]+) V([-\d.]+)', d)
    if not m:
        xs, ys = nums[0::2], nums[1::2]
        return (min(xs), min(ys), max(xs), max(ys))
    x0, y0, hx = float(m.group(1)), float(m.group(2)), float(m.group(3))
    end = hx + float(m.group(6))
    y1 = float(m.group(8)) + float(m.group(4))
    return (min(x0, end), y0, max(x0, end), y1)


def elements(svg):
    """(width, height, texts, marks, lines) read from the markup: texts as (box, text, fill), marks as boxes, lines as
    (x1, y1, x2, y2, half stroke width, what)."""
    root = ET.fromstring(str(svg))
    vb = [float(v) for v in root.get('viewBox').split()]
    texts, marks, lines = [], [], []

    def walk(el, dy):
        for ch in el:
            tag = ch.tag.split('}')[-1]
            if tag == 'g':
                m = re.match(r'translate\(([-\d.]+),([-\d.]+)\)', ch.get('transform') or '')
                walk(ch, dy + (float(m.group(2)) if m else 0.0))
            elif tag == 'text':
                s = ''.join(ch.itertext())
                b = chart_glyphs.text_box(float(ch.get('x')), float(ch.get('y')) + dy, s, float(ch.get('font-size')),
                                          ch.get('text-anchor', 'start'), ch.get('font-weight'))
                texts.append((b, s, ch.get('fill')))
            elif tag == 'rect':
                x, y, w, h = (float(ch.get(k)) for k in ('x', 'y', 'width', 'height'))
                marks.append((x, y + dy, x + w, y + dy + h))
            elif tag == 'path':
                b = _path_box(ch.get('d'))
                marks.append((b[0], b[1] + dy, b[2], b[3] + dy))
            elif tag == 'circle':
                if (ch.get('fill') or '') == 'transparent':
                    continue                      # a hover target, not drawn
                cx, cy, r = float(ch.get('cx')), float(ch.get('cy')) + dy, float(ch.get('r'))
                marks.append((cx - r, cy - r, cx + r, cy + r))
            elif tag == 'polyline':
                pts = [tuple(float(v) for v in p.split(',')) for p in ch.get('points').split()]
                hw = float(ch.get('stroke-width') or 1) / 2.0
                for a, b in zip(pts, pts[1:]):
                    lines.append((a[0], a[1] + dy, b[0], b[1] + dy, hw, 'line'))
            elif tag == 'line':
                if ch.get('stroke') in BACKGROUND:
                    continue
                hw = float(ch.get('stroke-width') or 1) / 2.0
                lines.append((float(ch.get('x1')), float(ch.get('y1')) + dy, float(ch.get('x2')), float(ch.get('y2')) + dy, hw,
                              'dashed rule' if ch.get('stroke-dasharray') else 'rule'))
    walk(root, 0.0)
    return vb[2], vb[3], texts, marks, lines


def segment_hits(x1, y1, x2, y2, box):
    """True when the segment crosses the inside of the box (Liang-Barsky)."""
    x0, y0, xa, ya = box
    if xa <= x0 or ya <= y0:
        return False
    dx, dy = x2 - x1, y2 - y1
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x1 - x0), (dx, xa - x1), (-dy, y1 - y0), (dy, ya - y1)):
        if p == 0:
            if q <= 0:
                return False
            continue
        t = q / p
        if p < 0:
            if t > t1:
                return False
            t0 = max(t0, t)
        else:
            if t < t0:
                return False
            t1 = min(t1, t)
    return t0 < t1


def _inside(a, b, tol=0.6):
    return a[0] >= b[0] - tol and a[1] >= b[1] - tol and a[2] <= b[2] + tol and a[3] <= b[3] + tol


def check(svg, pad=0.0, tol=0.25):
    """Every collision in one SVG: ('overlap', a, b), ('on a mark', text), ('on a line', text, kind), ('off canvas', text)."""
    w, h, texts, marks, lines = elements(svg)
    out = []
    for i, (b, s, fill) in enumerate(texts):
        if b[0] < -0.01 or b[1] < -0.01 or b[2] > w + 0.01 or b[3] > h + 0.01:
            out.append(('off canvas', s))
        for c, t, _ in texts[i + 1:]:
            if b[0] < c[2] + pad and c[0] < b[2] + pad and b[1] < c[3] + pad and c[1] < b[3] + pad:
                out.append(('overlap', s, t))
        for m in marks:
            if min(b[2], m[2]) - max(b[0], m[0]) > tol and min(b[3], m[3]) - max(b[1], m[1]) > tol:
                if fill == '#fff' and _inside(b, m):
                    continue                      # a white label inside its own bar
                out.append(('on a mark', s))
                break
        core = (b[0] + 0.5, b[1] + 0.5, b[2] - 0.5, b[3] - 0.5)
        for x1, y1, x2, y2, hw, what in lines:
            grown = (core[0] - hw, core[1] - hw, core[2] + hw, core[3] + hw)
            if segment_hits(x1, y1, x2, y2, grown):
                out.append(('on a line', s, what))
                break
    return out


def svgs(markup):
    """Every <svg> element in a chart or page fragment."""
    return re.findall(r'<svg\b.*?</svg>', str(markup), re.S)


def chart_collisions(chart):
    """Collisions in a Chart: its SVG, or each panel of small multiples."""
    if chart.kind == 'svg':
        return check(chart)
    out = []
    for c in chart.__dict__.get('panels', []):
        out += check(c)
    return out


# ---------------------------------------------------------------- end labels against their own line ends
END_DISTANCE = 4.0        # an end label's first line sits within this of its line's end (ink centre to end), or a leader joins them


def _attrs(svg):
    """Texts (x, y, s, anchor, fill, size, weight), lines (x1, y1, x2, y2, stroke, width, dashed) and circles (cx, cy, r,
    fill, title) of a chart, translate() of groups applied."""
    root = ET.fromstring(str(svg))
    texts, lines, circles = [], [], []

    def walk(el, dy):
        for ch in el:
            tag = ch.tag.split('}')[-1]
            if tag == 'g':
                m = re.match(r'translate\(([-\d.]+),([-\d.]+)\)', ch.get('transform') or '')
                walk(ch, dy + (float(m.group(2)) if m else 0.0))
            elif tag == 'text':
                texts.append((float(ch.get('x')), float(ch.get('y')) + dy, ''.join(ch.itertext()), ch.get('text-anchor', 'start'), ch.get('fill'),
                              float(ch.get('font-size')), ch.get('font-weight')))
            elif tag == 'line':
                lines.append((float(ch.get('x1')), float(ch.get('y1')) + dy, float(ch.get('x2')), float(ch.get('y2')) + dy, ch.get('stroke'),
                              float(ch.get('stroke-width') or 1), bool(ch.get('stroke-dasharray'))))
            elif tag == 'circle':
                t = ch.find(NS + 'title')
                circles.append((float(ch.get('cx')), float(ch.get('cy')) + dy, float(ch.get('r')), ch.get('fill'), t.text if t is not None else None))
    walk(root, 0.0)
    return texts, lines, circles


def _norm(s):
    return re.sub(r'\s+', '', str(s))


def _owner(text, series, refs):
    best = None
    for s in series:
        if s.get('label') is False:
            continue
        for cand in (s.get('end_text'), s.get('name')):
            if cand and _norm(text).startswith(_norm(cand)) and (best is None or len(_norm(cand)) > best[0]):
                best = (len(_norm(cand)), 'series', s)
    for r in refs:
        if r.get('label') and _norm(text) == _norm(r['label']) and (best is None or len(_norm(r['label'])) >= best[0]):
            best = (len(_norm(r['label'])), 'ref', r)
    return best


def _whole_label(text, series, refs):
    own = _owner(text, series, refs)
    if not own:
        return False
    if own[1] == 'ref' or (own[2].get('end_text') and _norm(text) == _norm(own[2]['end_text'])):
        return True
    return bool(re.search(r'\d', _norm(text)[len(_norm(own[2].get('name', ''))):]))


def end_labels(svg, series, spec=None, mini=False):
    """Each end label of a line chart (or mini line) read back from the markup: its text, owner (a series or a reference
    line), its first line's ink centre (real glyph heights), its line's end (from the chart's own tick labels and
    gridlines, or for a panel without ticks from its end dot's tooltip), its distance from that end, and whether a leader
    joins the two: a context-grey hairline from the end to the label's first line."""
    spec = spec or {}
    texts, lines, circles = _attrs(svg)
    grid = [ln for ln in lines if ln[4] in BACKGROUND and abs(ln[1] - ln[3]) < 0.01]
    xr = max([max(ln[0], ln[2]) for ln in grid] or [0.0])
    if mini:
        xr = max([c[0] for c in circles if c[3] != 'transparent' and c[2] >= 3.9] or [xr])
    refs = [r for r in spec.get('refs') or [] if r.get('label') and r.get('at') is None]
    pct = 100.0 if re.search(r'%\}', str(getattr(rc.formatter(spec.get('tick_fmt') or spec.get('fmt')), 'spec', {}).get('fmt', ''))) else 1.0
    ticks = []
    for x, y, s, anchor, fill, size, weight in texts:
        v = rc.label_value(s)
        if fill == rc.MUTED and anchor == 'end' and v is not None and any(abs(g[1] - (y - 4)) < 0.11 for g in grid):
            ticks.append((v / pct, y - 4))
    scale = None
    if len(set(v for v, _ in ticks)) >= 2:
        (v1, y1), (v2, y2) = min(ticks), max(ticks)
        scale = lambda v: y1 + (y2 - y1) * (v - v1) / (v2 - v1)
    col = [t for t in texts if t[3] == 'start' and t[0] > xr + 5 and t[4] == rc.INK]
    groups = []
    for t in col:
        if groups and abs(t[0] - groups[-1]['x']) < 0.05 and abs(t[1] - groups[-1]['last'] - 1.2 * t[5]) < 0.3 \
                and not _whole_label(groups[-1]['text'], series, refs):
            groups[-1]['text'] += ' ' + t[2]
            groups[-1]['last'] = t[1]
        else:
            groups.append({'text': t[2], 'x': t[0], 'y': t[1], 'last': t[1], 'size': t[5], 'weight': t[6]})
    leaders = [ln for ln in lines if ln[4] == rc.GREY and ln[5] < 1.0]          # hairlines in context grey
    out = []
    for gr in groups:
        own = _owner(gr['text'], series, refs)
        if own is None:
            continue
        item = own[2]
        if own[1] == 'ref':
            ex, ey = xr, scale(float(item['value'])) if scale else None
        else:
            vals = [None if (v is None or v != v) else float(v) for v in item.get('values') or []]
            last = max(i for i, v in enumerate(vals) if v is not None)
            tips = [c for c in circles if c[4] and (c[4].startswith(item.get('name', '') + ', ') or c[4].startswith(item.get('name', '') + ': '))]
            ex = tips[-1][0] if tips else xr
            ey = scale(vals[last]) if scale else (tips[-1][1] if tips else None)
        box = chart_glyphs.text_box(gr['x'], gr['y'], _first_line(col, gr), gr['size'], 'start', gr['weight'])
        centre = (box[1] + box[3]) / 2.0
        joined = [ln for ln in leaders if ex - 0.5 <= ln[0] <= ex + 8 and abs(ln[1] - ey) < 0.6 and abs(ln[2] - (gr['x'] - 2)) < 1.0
                  and box[1] - 1 <= ln[3] <= box[3] + 1] if ey is not None else []
        out.append({'text': gr['text'], 'owner': own[1], 'end': (ex, ey), 'centre': centre, 'dist': None if ey is None else abs(centre - ey),
                    'joined': bool(joined)})
    return out


def _first_line(col, gr):
    return next(t[2] for t in col if abs(t[0] - gr['x']) < 0.05 and abs(t[1] - gr['y']) < 0.01)
