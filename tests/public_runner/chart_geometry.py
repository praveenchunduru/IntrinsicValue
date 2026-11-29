"""A geometric collision check on a chart's SVG markup, independent of the chart's own records.

Every text element (value labels, totals, tick labels, end labels, names, keys) is measured with the module's text
width estimate and checked against every other text element, every mark (bars, columns, dots, data lines, connector
and leader lines) and every reference line or divider, and against the canvas edges. Gridlines and the zero line are
the background and are not checked; a white label drawn inside its own bar is allowed there.
"""
import re
import xml.etree.ElementTree as ET

from investmentideas import report_charts as rc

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
                b = rc.text_box(float(ch.get('x')), float(ch.get('y')) + dy, s, float(ch.get('font-size')), ch.get('text-anchor', 'start'),
                                ch.get('font-weight'))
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
