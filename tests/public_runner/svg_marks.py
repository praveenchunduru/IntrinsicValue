"""Marks read back out of a report_charts SVG, independent of the chart's own records: rects, bar paths, polylines,
circles, lines and texts, with group translations applied; and the value axes recovered from the gridlines and the
tick labels drawn on them, so a test can check every mark against the scale the reader sees.
"""
import re
import xml.etree.ElementTree as ET

from investmentideas import report_charts as rc

NS = '{http://www.w3.org/2000/svg}'
GRIDLINES = (rc.GRID, rc.ZERO)
_BAR = re.compile(r'M([-\d.]+),([-\d.]+) H([-\d.]+) a([-\d.]+),([-\d.]+) 0 0 ([01]) ([-\d.]+),([-\d.]+) V([-\d.]+)')


def marks(svg):
    root = ET.fromstring(str(svg))
    vb = [float(v) for v in root.get('viewBox').split()]
    out = {'w': vb[2], 'h': vb[3], 'rect': [], 'bar': [], 'poly': [], 'circle': [], 'line': [], 'text': []}

    def walk(el, dy):
        for ch in el:
            tag = ch.tag.split('}')[-1]
            title = ch.find(NS + 'title')
            tip = title.text if title is not None else None
            if tag == 'g':
                m = re.match(r'translate\(([-\d.]+),([-\d.]+)\)', ch.get('transform') or '')
                walk(ch, dy + (float(m.group(2)) if m else 0.0))
            elif tag == 'rect':
                out['rect'].append(dict(x=float(ch.get('x')), y=float(ch.get('y')) + dy, w=float(ch.get('width')), h=float(ch.get('height')),
                                        fill=ch.get('fill'), tip=tip, opacity=ch.get('opacity')))
            elif tag == 'path':
                m = _BAR.match(ch.get('d'))
                mx, my, hx = float(m.group(1)), float(m.group(2)), float(m.group(3))
                end = hx + float(m.group(7))
                out['bar'].append(dict(x0=min(mx, end), x1=max(mx, end), start=mx, end=end, y=my + dy, fill=ch.get('fill'), tip=tip,
                                       opacity=ch.get('opacity')))
            elif tag == 'polyline':
                pts = [tuple(float(v) for v in p.split(',')) for p in ch.get('points').split()]
                out['poly'].append(dict(pts=[(x, y + dy) for x, y in pts], stroke=ch.get('stroke'), dash=ch.get('stroke-dasharray')))
            elif tag == 'circle':
                out['circle'].append(dict(cx=float(ch.get('cx')), cy=float(ch.get('cy')) + dy, r=float(ch.get('r')), fill=ch.get('fill'),
                                          stroke=ch.get('stroke'), tip=tip))
            elif tag == 'line':
                out['line'].append(dict(x1=float(ch.get('x1')), y1=float(ch.get('y1')) + dy, x2=float(ch.get('x2')), y2=float(ch.get('y2')) + dy,
                                        stroke=ch.get('stroke'), dash=ch.get('stroke-dasharray')))
            elif tag == 'text':
                out['text'].append(dict(x=float(ch.get('x')), y=float(ch.get('y')) + dy, s=''.join(ch.itertext()), size=float(ch.get('font-size')),
                                        anchor=ch.get('text-anchor'), fill=ch.get('fill'), weight=ch.get('font-weight')))
    walk(root, 0.0)
    return out


def fit(points):
    """Least-squares line pos = a + b * value through (value, pos) points; returns (a, b, largest residual)."""
    n = len(points)
    sv = sum(p[0] for p in points)
    sy = sum(p[1] for p in points)
    svv = sum(p[0] ** 2 for p in points)
    svy = sum(p[0] * p[1] for p in points)
    b = (n * svy - sv * sy) / float(n * svv - sv ** 2)
    a = (sy - b * sv) / n
    return a, b, max(abs(a + b * v - y) for v, y in points)


def y_ticks(m, offset=4.0):
    """(label, value it states, gridline y) for each tick label at the left of a horizontal gridline."""
    out = []
    for t in m['text']:
        if t['anchor'] != 'end':
            continue
        for ln in m['line']:
            if ln['stroke'] in GRIDLINES and abs(ln['y1'] - ln['y2']) < 0.01 and abs(ln['y1'] - (t['y'] - offset)) < 0.11 and ln['x1'] > t['x'] and abs(ln['x2'] - ln['x1']) > 20:
                out.append((t['s'], rc.label_value(t['s']), ln['y1']))
                break
    return out


def x_ticks_vertical(m):
    """(label, value, gridline x) for tick labels centred under vertical gridlines (dot-pair charts)."""
    out = []
    for t in m['text']:
        if t['anchor'] != 'middle':
            continue
        for ln in m['line']:
            if ln['stroke'] in GRIDLINES and abs(ln['x1'] - ln['x2']) < 0.01 and abs(ln['x1'] - t['x']) < 0.11 and ln['y2'] < t['y'] and abs(ln['y2'] - ln['y1']) > 20:
                out.append((t['s'], rc.label_value(t['s']), ln['x1']))
                break
    return out


def axis(ticks):
    """The value-to-position map the tick labels imply: (a, b, residual), from [(label, value, pos)]."""
    return fit([(v, p) for _, v, p in ticks])
