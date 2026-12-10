"""SVG chart primitives for the research report's reading copy. Standard library only.

Every primitive takes plain lists and dicts and a spec (units, number format, highlight,
annotations; never a title, which the exhibit carries in the HTML around the chart) and
returns a Chart: the SVG markup as a string, with the chart's data table and the box of
every label it drew attached.

The house rules for charts: one value axis and no dual axes, direct labels in place of
legends where a line or bar can carry its own name, thin marks, and a two-color palette
(blue for the subject, orange for contrast or decreases, greys for context).

What a chart states is what its data says:

- every finite value is drawn (a value with no neighbour gets a dot), None and NaN are gaps,
  and an infinite value is refused;
- each tick label states its gridline's value exactly: the step is chosen from what the axis
  format can print (a 2.5 step never goes under a whole-number format), the format gains
  decimals when the step needs them, and a format that still cannot state a tick is refused;
- limits the caller gives are honoured when the data fits inside them and widened, with a
  note in Chart.notes, when they would cut data off or lift a bar off its zero baseline;
- stack totals are the signed sum of their parts, and negative parts are drawn on the far
  side of zero; a waterfall whose totals do not follow from its steps is refused;
- a label that finds no clear place is never lost: names and values that cannot sit by their
  mark go to a numbered key under the plot, which prints with the chart;
- a line's end label sits level with its line's end (within END_TOL units); labels that must be
  spread apart keep the order of their lines (lines that end on one value in the order they
  arrive), and each one moved further gets a hairline leader to its own end; an end dot that a
  later one would hide is drawn as a ring around it.

Labels are sized from their text. Text width is estimated from Helvetica's character
widths with a margin for the system sans-serif faces the page asks for. One rule holds for
every chart at every width it is drawn (the desktop and printed copy, and the phone copy):
every text element (value labels, totals, tick labels, end labels, names, keys) is clear of
every other text element, of every mark (bars, columns, dots, data lines, connectors and
leaders) and of every reference line and divider, and stays on the canvas. Gridlines and the
zero line are the background. Margins grow to fit the longest label instead of clipping it,
and stacked bars keep room at the end of each bar for its total. When something cannot fit,
the chart degrades in this order:

1. tick and period labels are thinned (every k-th, keeping the latest) and kept on the canvas;
2. a label is wrapped into the room it has (names, totals, reference labels), and a value
   label that would sit on a neighbouring bar or a line moves inside its own bar, in white;
3. a label that still has no clear place goes to the key under the plot, numbered at its
   point or with its series' swatch (value labels that 'auto' mode leaves out are stated by
   the axis instead);
4. if a collision is still left, the chart is refused (ChartError) and the report shows the
   chart's data table in its place on a phone.

Wrapping comes before the key because it keeps a label at its mark. _Canvas.collisions is the
check; finish() runs it on every chart.

Type size: chart text is set in canvas units. The page prints a full-width chart at the text
column's width (162 mm, 0.72 pt a unit at the default 640-unit width) and small multiples
three to a row; report_html keeps every chart large enough that its smallest text prints at
7 pt or more, and draws a narrower copy of each chart for phones (Chart.redraw).

Accessibility: each SVG has role="img", a <title> and a <desc> that reads out its data,
and Chart.data_table() gives the same data as an HTML table for screen readers.
"""
from __future__ import annotations

import copy
import decimal
import functools
import hashlib
import html
import inspect
import math
import re
import string
import unicodedata

BLUE = '#2a78d6'
ORANGE = '#eb6834'
INK = '#363737'
MUTED = '#6b6c6c'     # axis and other small grey text: 5.3:1 on white
AXIS = MUTED
GRID = '#e6e6e6'
ZERO = '#cfcfcf'
GREY = '#9a9b9b'
DARK = '#5c5d5d'
LIGHT = '#d9dada'
PALE = '#ececec'
SANS = "'SF Pro Display',-apple-system,system-ui,Inter,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"

ROLES = {'subject': BLUE, 'contrast': ORANGE, 'context': GREY, 'dark': DARK, 'light': LIGHT, 'pale': PALE,
         'increase': BLUE, 'decrease': ORANGE, 'total': DARK, 'gap': ORANGE, 'muted': '#c9caca'}
# Colors given in turn to series that have no role or color when a chart has more than one of them.
AUTO_COLORS = (BLUE, ORANGE, DARK, GREY, LIGHT, '#c9caca')
LINE_COLORS = (BLUE, ORANGE, DARK, GREY)

# Helvetica advance widths, characters 32 to 126, in thousandths of an em (parentheses and hyphen widened to SF Pro's).
_W = ([278, 278, 355, 556, 556, 889, 667, 191, 360, 360, 389, 584, 278, 370, 278, 278] + [556] * 10
      + [278, 278, 584, 584, 584, 556, 1015]
      + [667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611]
      + [278, 278, 278, 469, 556, 333]
      + [556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500]
      + [334, 260, 334, 584])
_SPECIAL = {'’': 222, '‘': 222, '“': 333, '”': 333, '–': 556, '—': 1000, '−': 584,
            ' ': 278, '•': 350, '×': 584, '…': 1000, 'é': 556, 'è': 556, '£': 556, '€': 556}
WIDTH_FACTOR = 1.08   # SF Pro, Segoe UI and Roboto set a little wider than Helvetica; checked against Chrome on macOS
BOLD_FACTOR = 1.07
ASCENT, DESCENT = 0.76, 0.24
PAD = 2.0             # clearance kept between any two labels, in canvas units
KEY_SIZE = 11         # text of the key under a chart
_LEAD = '__lead__'
PHONE_WIDTH = 360     # canvas width of the copy drawn for phones


class ChartError(ValueError):
    """Raised when a chart is given data it cannot draw truthfully (empty series, an infinite value,
    a waterfall that does not add up, an axis format that cannot state its ticks, bars too thin to see)."""


class Chart(str):
    """An SVG (or, for small multiples and grids, HTML) string with its data and label boxes attached.

    Attributes: kind ('svg' or 'html'), title, columns and rows (the data table),
    boxes (x0, y0, x1, y1, text) of every label drawn, rules (boxes of reference lines that
    no label may cross), dropped (labels that found no clear place by their mark; each is
    listed in the key under the plot), key (the key's entries), thinned (value labels left to
    the axis), notes (what the chart changed from the spec, such as a widened axis), min_font
    (the smallest text, in canvas units), width and height of the canvas.
    """

    def __new__(cls, markup, **attrs):
        obj = str.__new__(cls, markup)
        obj.__dict__.update(attrs)
        return obj

    def data_table(self, cls='sr-only', table_id=None):
        """The chart's data as an HTML table, for screen readers."""
        return data_table_html(self.__dict__.get('title', ''), self.__dict__.get('columns', []), self.__dict__.get('rows', []), cls, table_id)

    def redraw(self, **spec):
        """The same chart drawn again with spec keys changed (for example width=360 for a phone)."""
        fn = self.__dict__.get('_redraw')
        if fn is None:
            raise ChartError('this chart was not drawn by a report_charts primitive and cannot be redrawn')
        return fn(**spec)


def _redrawable(fn):
    """Record each call, so that Chart.redraw can draw the chart again with a changed spec."""
    sig = inspect.signature(fn)

    @functools.wraps(fn)
    def wrapper(*args, **kw):
        bound = sig.bind(*args, **kw)
        saved = copy.deepcopy(dict(bound.arguments))
        chart = fn(*args, **kw)

        def again(**overrides):
            a = copy.deepcopy(saved)
            a['spec'] = dict(a.get('spec') or {}, **overrides)
            return wrapper(**a)
        chart.__dict__['_redraw'] = again
        return chart
    return wrapper


# ---------------------------------------------------------------- values
def _num(v, what, allow_none=True):
    """A value as a float; None (and NaN) as a gap where gaps are allowed; anything else refused."""
    if v is None or (isinstance(v, float) and v != v):
        if allow_none:
            return None
        raise ChartError('%s has no value' % what)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        try:
            v = float(v)
        except (TypeError, ValueError):
            raise ChartError('%s is not a number: %r' % (what, v))
    v = float(v)
    if v != v:
        if allow_none:
            return None
        raise ChartError('%s has no value (NaN)' % what)
    if math.isinf(v):
        raise ChartError('%s is infinite' % what)
    return v


def _values(values, name):
    return [_num(v, 'series %r, position %d' % (name, i)) for i, v in enumerate(values or [])]


# ---------------------------------------------------------------- text measure and number formats
def _wide(ch):
    """Thousandths of an em for a character outside the Helvetica table: a full em for a wide (East Asian) character,
    a little more for an emoji or other pictograph, 600 for the rest."""
    o = ord(ch)
    if o >= 0x1F000 or 0x2600 <= o <= 0x27BF:
        return 1100
    if unicodedata.east_asian_width(ch) in ('W', 'F'):
        return 1000
    return 600


def text_width(text, size=12, weight=None):
    """Estimated advance width of a label in canvas units."""
    units = 0
    for ch in str(text):
        o = ord(ch)
        units += _W[o - 32] if 32 <= o <= 126 else _SPECIAL.get(ch) or _wide(ch)
    w = units / 1000.0 * size * WIDTH_FACTOR
    if weight and int(weight) >= 600:
        w *= BOLD_FACTOR
    return w


def text_box(x, y, text, size=12, anchor='start', weight=None):
    """Box (x0, y0, x1, y1) of one line of text drawn with its baseline at y."""
    w = text_width(text, size, weight)
    x0 = x if anchor == 'start' else (x - w / 2.0 if anchor == 'middle' else x - w)
    return (x0, y - ASCENT * size, x0 + w, y + DESCENT * size)


def wrap_hard(text, max_width, size=12, weight=None):
    """Word wrap that also breaks a word wider than max_width, so no label is ever wider than its room. The end of a
    broken word shares its line with the words after it, so a value is never left alone below a long name."""
    lines, cur = [], ''
    for word in str(text).split():
        trial = (cur + ' ' + word).strip()
        if cur and text_width(trial, size, weight) > max_width:
            lines.append(cur)
            cur = word
        else:
            cur = trial
        while text_width(cur, size, weight) > max_width and len(cur) > 1:
            k = len(cur) - 1
            while k > 1 and text_width(cur[:k], size, weight) > max_width:
                k -= 1
            lines.append(cur[:k])
            cur = cur[k:]
    if cur or not lines:
        lines.append(cur)
    return lines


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
_SIGN_MODES = ('parens', 'plus', 'neg_parens')
_FSPEC = re.compile(r'^(?P<fa>(?:.?[<>=^])?)(?P<sign>[-+ ]?)(?P<alt>#?)(?P<zero>0?)(?P<width>\d*)(?P<group>[,_]?)'
                    r'(?:\.(?P<prec>\d+))?(?P<type>[bcdeEfFgGnosxX%]?)$')


def _spec_dict(spec, default):
    """A format spec as a dict ({'fmt', 'sign', ...}), or None for a callable."""
    if spec is None:
        spec = default
    if callable(spec):
        return None
    if isinstance(spec, str):
        spec = _PRESETS.get(spec, spec)
    if isinstance(spec, str):
        spec = {'fmt': spec}
    spec = dict(spec)
    if 'fmt' not in spec:
        d = default if isinstance(default, str) else (default.get('fmt') if isinstance(default, dict) else None)
        spec['fmt'] = d or '{:,.0f}'
    if not isinstance(spec['fmt'], str):
        raise ChartError('a number format needs a format string in "fmt": %r' % (spec,))
    return spec


def _unit(f):
    """Half a unit of the last decimal a formatter prints, in value units (a part in 10^9 for a callable)."""
    sd = getattr(f, 'spec', None)
    if not sd:
        return 1e-9
    m = _FSPEC.match(_field(sd['fmt'])[1])
    if not m or m.group('type') in ('e', 'E', 'g', 'G'):
        return 1e-9
    prec = int(m.group('prec') or 0) + (2 if m.group('type') == '%' else 0)
    return 0.5 * 10 ** -prec


def _field(base):
    parts = list(string.Formatter().parse(base))
    fields = [p for p in parts if p[1] is not None]
    if len(fields) != 1:
        raise ChartError('a number format needs exactly one {} field: %r' % base)
    return parts, fields[0][2] or ''


def _rebuild(parts, fspec):
    out = []
    for lit, name, spec, conv in parts:
        out.append(lit.replace('{', '{{').replace('}', '}}'))
        if name is not None:
            out.append('{%s%s%s}' % (name, ('!' + conv) if conv else '', (':' + fspec) if fspec else ''))
    return ''.join(out)


def _unsigned_spec(fspec):
    m = _FSPEC.match(fspec)
    if not m or m.group('sign') not in ('+', ' '):
        return fspec
    return m.group('fa') + m.group('alt') + m.group('zero') + m.group('width') + m.group('group') + \
        (('.' + m.group('prec')) if m.group('prec') is not None else '') + m.group('type')


def _more_decimals(spec, extra):
    """The same format with `extra` more decimals (a whole-number or general format becomes fixed-point)."""
    spec = dict(spec)
    parts, fspec = _field(spec['fmt'])
    m = _FSPEC.match(fspec)
    if not m:
        raise ChartError('cannot add decimals to the format %r' % spec['fmt'])
    t = m.group('type')
    prec = int(m.group('prec')) if m.group('prec') is not None else (0 if t in ('', 'd', 'f', 'F', '%', 'n') else 0)
    if t in ('', 'd', 'n', 'g', 'G'):
        t = 'f'
    new = m.group('fa') + m.group('sign') + m.group('alt') + m.group('zero') + m.group('width') + m.group('group') + '.%d' % (prec + extra) + t
    spec['fmt'] = _rebuild(parts, new)
    return spec


_ROUNDING = decimal.Context(prec=400, Emax=999999, Emin=-999999, rounding=decimal.ROUND_HALF_UP)


def _half_up(v, ftype, prec):
    """v rounded half away from zero to the digits a format type prints, as Excel rounds (2.5 to 3, 0.125 to 0.13).

    The value is read from its shortest repr, so 2.675 is the decimal 2.675 and rounds to 2.68; the
    rounded figure is returned as a float that the format then prints without rounding again.
    """
    if v == 0 or not math.isfinite(v):
        return v
    d = decimal.Decimal(repr(v))
    if ftype in ('f', 'F', '%'):
        q = -((6 if prec is None else prec) + (2 if ftype == '%' else 0))
    elif ftype in ('e', 'E'):
        q = d.adjusted() - (6 if prec is None else prec)
    elif ftype in ('g', 'G', 'n') or (ftype == '' and prec is not None):
        q = d.adjusted() - max(6 if prec is None else prec, 1) + 1
    else:
        return v            # repr-style output ('{:,}'), which does not round
    try:
        return float(d.quantize(decimal.Decimal(1).scaleb(q), context=_ROUNDING))
    except (decimal.InvalidOperation, OverflowError):
        return v


def formatter(spec=None, default='{:,.0f}'):
    """A callable number format from a spec.

    The spec is a callable; a preset name ('pct1', 'usdB1', 'bp_signed', ...); a Python
    format string such as '{:.1f}%', '${:,.0f}' or '{:.1%}'; or a dict with 'fmt' plus 'sign'
    ('parens' for (12 bp) and +12 bp, 'neg_parens' for (12 bp) and 12 bp, 'plus' for +12
    and -12), 'trim' (a whole number drops its decimals: 4.0% becomes 4%),
    'prefix'/'suffix' and 'minus' (the character for a minus sign; '−' for the
    typographic one; the default hyphen keeps numbers searchable and pasteable).
    Halves round away from zero, as in the Excel model (2.5 prints 3, 12.5% under '{:.0f}%' 13%).
    A value is formatted first; one whose printed digits are all zero prints as zero, with no
    sign ("0.0%", never "-0.0%" or "+0.0 pts"). None and NaN print as ''.
    """
    if callable(spec):
        return spec
    sd = _spec_dict(spec, default)
    base = sd['fmt']
    sign, trim = sd.get('sign'), sd.get('trim')
    prefix, suffix, minus = sd.get('prefix', ''), sd.get('suffix', ''), sd.get('minus')
    if sign is not None and sign not in _SIGN_MODES:
        raise ChartError('unknown sign style %r (use one of %s)' % (sign, ', '.join(_SIGN_MODES)))
    parts, fspec = _field(base)
    plain = _unsigned_spec(fspec)
    base_plain = _rebuild(parts, plain)
    pct = fspec.endswith('%')
    lead = parts[0][0] if parts and parts[0][1] is not None else ''
    try:
        base.format(1.5)
    except (ValueError, IndexError, KeyError) as exc:
        raise ChartError('the number format %r cannot print a number: %s' % (base, exc))
    fm = _FSPEC.match(fspec)
    ftype, fprec = (fm.group('type'), (int(fm.group('prec')) if fm.group('prec') is not None else None)) if fm else (None, None)

    def f(v):
        if v is None:
            return ''
        v = float(v)
        if v != v:
            return ''
        raw, v = v, _half_up(v, ftype, fprec)
        digits = format(abs(v), plain) if not math.isinf(v) else '1'
        if not re.search(r'[1-9]', digits):
            v = 0.0
        if sign in _SIGN_MODES or v == 0.0:
            s = base_plain.format(abs(v))
        elif v < 0 and lead:
            s = '-' + base_plain.format(abs(v))      # -$30B, never $-30B
        else:
            s = base.format(v)
        scaled = raw * (100.0 if pct else 1.0)
        if trim and not math.isinf(v) and round(scaled, 9) == int(round(scaled)):
            s = re.sub(r'\.0+(?=[^\d]*$)', '', s)
        if sign == 'parens':
            s = ('(%s)' % s) if v < 0 else (('+' + s) if v > 0 else s)
        elif sign == 'plus':
            s = ('-' + s) if v < 0 else (('+' + s) if v > 0 else s)
        elif sign == 'neg_parens':
            s = ('(%s)' % s) if v < 0 else s
        if minus and v < 0:
            s = re.sub(r'-(?=[\d$.(£€])', minus, s, count=1)
        return prefix + s + suffix
    f.spec = sd
    return f


_LABEL_NUM = re.compile(r'(\d[\d,]*(?:\.\d*)?|\.\d+)(?:[eE]([-+]?\d+))?')


def label_value(text):
    """The number a label states ('$1,234.5B' 1234.5, '(17 bp)' -17, '−5%' -5), or None."""
    t = str(text).replace('−', '-')
    m = _LABEL_NUM.search(t)
    if not m:
        return None
    x = float(m.group(1).replace(',', '') + (('e' + m.group(2)) if m.group(2) else ''))
    head = t[:m.start()]
    if '-' in head or ('(' in head and ')' in t[m.end():]):
        x = -x
    return x


def states_exactly(fmt, values, step=None):
    """True when the labels fmt(v) are distinct and each states v exactly, at one scale (100 for a '%' format)."""
    vals = [float(v) for v in values]
    if not vals:
        return True
    texts = [fmt(v) for v in vals]
    if len(set(texts)) != len(texts):
        return False
    parsed = [label_value(t) for t in texts]
    if any(p is None for p in parsed):
        return False
    nz = [v for v in vals if abs(v) > 1e-12]
    if not nz:
        return all(abs(p) < 1e-12 for p in parsed)
    ref = max(nz, key=abs)
    pr = parsed[vals.index(ref)]
    if pr == 0 or (pr > 0) != (ref > 0):
        return False
    scale = 10.0 ** round(math.log10(abs(pr / ref)))
    unit = abs(step) if step else max(abs(v) for v in nz)
    tol = 1e-6 * unit * scale
    return all(abs(p - v * scale) <= tol for p, v in zip(parsed, vals))


def nice_scale(lo, hi, max_ticks=6, include_zero=True, steps=(1, 2, 2.5, 5, 10)):
    """Round axis limits and a step that covers [lo, hi]; the step is one of `steps` times a power of ten."""
    lo, hi = float(lo), float(hi)
    if not (math.isfinite(lo) and math.isfinite(hi)):
        raise ChartError('an axis needs finite limits')
    if include_zero:
        lo, hi = min(lo, 0.0), max(hi, 0.0)
    if hi < lo:
        lo, hi = hi, lo
    if hi == lo:
        d = abs(lo) * 0.1 or 1.0
        lo, hi = (lo, hi + d) if lo == 0 else (lo - d, hi + d)
    raw = (hi - lo) / float(max(max_ticks - 1, 1))
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in tuple(steps) + (10,) if m * mag >= raw - 1e-12 * mag)
    return math.floor(lo / step + 1e-9) * step, math.ceil(hi / step - 1e-9) * step, step


def ticks(lo, hi, step):
    n = int(math.floor((hi - lo) / float(step) + 1e-9))
    return [_clean_tick(lo + i * step, step) for i in range(n + 1)]


def _clean_tick(v, step):
    d = max(0, -int(math.floor(math.log10(abs(step)))) + 3) if step else 10
    v = round(v, min(d, 12))
    return 0.0 if v == 0 else v


def tick_formatter(fmt_spec, values, step=None, default='{:,.0f}'):
    """A formatter whose label for each tick states the tick exactly: the given format, or the same
    format with as many more decimals as the ticks need. A callable that cannot is refused."""
    f = formatter(fmt_spec, default)
    if states_exactly(f, values, step):
        return f
    sd = getattr(f, 'spec', None)
    if sd is not None:
        for extra in range(1, 7):
            g = formatter(_more_decimals(sd, extra), default)
            if states_exactly(g, values, step):
                return g
    raise ChartError('the axis format cannot state its tick values exactly: %s print as %s; give the axis a format '
                     'with more decimals, or ticks it can print' % ([_n(float(v)) for v in values], [f(v) for v in values]))


def _legible(f, values):
    """A value-label format that says something: when f prints every nonzero value as zero (bars of 0.0001
    and 0.0003 under a whole-number format), the same format with as many more decimals as it takes for each
    to print a nonzero figure (up to six). A callable, or a format that already shows a value, is kept: a value
    rounded to zero beside others the format shows ("0.0 pts" in a bridge) is the format's own statement."""
    sd = getattr(f, 'spec', None)
    nz = [v for v in values if v is not None and v == v and v != 0]
    if sd is None or not nz or any(label_value(f(v)) for v in nz):
        return f
    g = f
    for extra in range(1, 7):
        try:
            g = formatter(_more_decimals(sd, extra))
        except ChartError:
            return f
        if all(label_value(g(v)) for v in nz):
            break
    return g


def _as_precise(f, axis):
    """The value format f with at least the decimals its axis prints, when the axis is f's own format given more decimals
    to state its ticks (points at 1.00 to 1.19 under '{:,.0f}' then read 1.05, not 1). A callable is kept."""
    if getattr(f, 'spec', None) is None or getattr(axis, 'spec', None) is None or _unit(axis) >= _unit(f):
        return f
    for extra in range(1, 7):
        g = formatter(_more_decimals(f.spec, extra))
        if _unit(g) <= _unit(axis) * (1 + 1e-9):
            return g
    return f


def _auto_scale(lo, hi, max_ticks, include_zero, fmt_spec, default):
    """nice_scale with the step chosen from what the format prints: no 2.5 step under a format that would round it."""
    f = formatter(fmt_spec, default)
    for steps in ((1, 2, 2.5, 5, 10), (1, 2, 5, 10)):
        a, b, st = nice_scale(lo, hi, max_ticks, include_zero, steps)
        if states_exactly(f, ticks(a, b, st), st):
            return a, b, st
    return nice_scale(lo, hi, max_ticks, include_zero, (1, 2, 5, 10))


def _value_axis(spec, dmin, dmax, notes, keys=('y_min', 'y_max', 'y_step', 'y_ticks'), fmt_spec=None, default='{:,.0f}',
                max_ticks=6, include_zero=True, bar=False, steps_from_format=True):
    """Limits, step, ticks and tick formatter for a value axis.

    The caller's limits are kept where the data (and, for bars, zero) lies inside them; a limit
    that would cut data off, or lift bars off zero, is widened and a note is added. One limit
    alone is honoured and the other found from the data.
    """
    kmin, kmax, kstep, kticks = keys
    lo, hi, step, given = spec.get(kmin), spec.get(kmax), spec.get(kstep), spec.get(kticks)
    if step is not None and not step > 0:
        raise ChartError('%s must be positive' % kstep)
    need_lo, need_hi = (min(dmin, 0.0), max(dmax, 0.0)) if bar else (dmin, dmax)
    span = (need_hi - need_lo) or abs(need_hi) or 1.0
    eps = 1e-9 * span
    if lo is not None and hi is not None and hi <= lo:
        raise ChartError('%s must be above %s' % (kmax, kmin))
    widened = False
    if lo is not None and need_lo < lo - eps:
        notes.append('%s %s would cut off %s; the axis starts at or below it' % (
            kmin, _n(float(lo)), ('the zero baseline of the bars' if bar and need_lo == 0 and dmin >= 0 else 'the lowest value, %s' % _n(float(dmin)))))
        lo = math.floor(need_lo / step + 1e-9) * step if step else None
        widened = True
    if hi is not None and need_hi > hi + eps:
        notes.append('%s %s would cut off %s; the axis ends at or above it' % (
            kmax, _n(float(hi)), ('the zero baseline of the bars' if bar and need_hi == 0 and dmax <= 0 else 'the highest value, %s' % _n(float(dmax)))))
        hi = math.ceil(need_hi / step - 1e-9) * step if step else None
        widened = True
    if lo is None and hi is None:
        lo, hi, st = _auto_scale(need_lo, need_hi, max_ticks, include_zero, fmt_spec, default)
        step = step or st
    elif lo is None:            # only the upper limit given: the lower one from the data
        base_lo = min(need_lo, 0.0) if include_zero else need_lo
        st = _auto_scale(min(base_lo, hi), hi, max_ticks, False, fmt_spec, default)[2]
        step = step or st
        lo = math.floor(min(base_lo, hi - step) / step + 1e-9) * step
    elif hi is None:            # only the lower limit given: the upper one from the data
        base_hi = max(need_hi, 0.0) if include_zero and lo <= 0 else need_hi
        st = _auto_scale(lo, max(base_hi, lo), max_ticks, False, fmt_spec, default)[2]
        step = step or st
        hi = lo + math.ceil((max(base_hi, lo + step) - lo) / step - 1e-9) * step
    elif step is None:
        f = formatter(fmt_spec, default)
        for steps in ((1, 2, 2.5, 5, 10), (1, 2, 5, 10)):
            step = nice_scale(lo, hi, max_ticks, False, steps)[2]
            if states_exactly(f, ticks(lo, hi, step), step):
                break
    if hi <= lo:
        raise ChartError('%s must be above %s' % (kmax, kmin))
    if given:
        tks = sorted(float(t) for t in given)
        d = tks[1] - tks[0] if len(tks) >= 2 else 0.0
        regular = d > 0 and all(abs((b - a) - d) < 1e-9 * abs(d) for a, b in zip(tks, tks[1:]))
        short = bool(tks) and (tks[0] > need_lo + eps or tks[-1] < need_hi - eps)
        if regular and (widened or short):
            # Ticks that stop short of the data are carried on by their own step until a gridline lies at or past it,
            # so no value is drawn beyond the last labelled gridline; the axis reaches the outermost tick.
            while tks[0] - d >= lo - 1e-9 * d or tks[0] > need_lo + eps:
                tks.insert(0, _clean_tick(tks[0] - d, d))
            while tks[-1] + d <= hi + 1e-9 * d or tks[-1] < need_hi - eps:
                tks.append(_clean_tick(tks[-1] + d, d))
            if short and not widened:
                notes.append('%s stop short of the data (%s to %s); they are carried on by their step to %s and %s' % (
                    kticks, _n(float(dmin)), _n(float(dmax)), _n(tks[0]), _n(tks[-1])))
            lo, hi = min(lo, tks[0]), max(hi, tks[-1])
        elif short:
            raise ChartError('%s %s do not cover the data (%s to %s) and are not evenly spaced, so they cannot be carried on; '
                             'give ticks that span the data' % (kticks, [_n(t) for t in tks], _n(float(dmin)), _n(float(dmax))))
        tks = [t for t in tks if lo - eps <= t <= hi + eps]
        tstep = min((b - a for a, b in zip(tks, tks[1:])), default=step or (hi - lo))
    else:
        tks = ticks(lo, hi, step)
        tstep = step
    return float(lo), float(hi), step, tks, tstep


def color_of(item, default=GREY):
    return item.get('color') or ROLES.get(item.get('role') or '', None) or default


def _assign_colors(items, palette=AUTO_COLORS, strict=False, what='series', overflow=None):
    """Give items without a role or color a color in turn from the palette, when there is more than one of them.
    Items beyond the palette take `overflow` (context grey for lines, so no second line reads as the subject), or the
    palette again from its start."""
    bare = [it for it in items if not it.get('color') and not ROLES.get(it.get('role') or '')]
    if len(bare) < 2:
        return
    used = set(color_of(it) for it in items if it not in bare)
    free = [c for c in palette if c not in used] or list(palette)
    if strict and len(bare) > len(free):
        raise ChartError('%d %s have no role or color, and a chart with a legend can tell only %d apart by color; give each a role or color'
                         % (len(bare), what, len(free)))
    for k, it in enumerate(bare):
        it['color'] = free[k] if k < len(free) else (overflow or free[k % len(free)])


_PERIOD = re.compile(r"^(?:(?:FY|CY|Q[1-4]|H[12]|[1-4]Q)\s?(?:FY\s?)?)?'?\d{2}(?:\d{2})?(?:[-/]\d{1,2})?(?:\s?(?:Q[1-4]|H[12]|E|A))?$"
                     r"|^(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s?'?\d{2,4}$", re.I)


def _is_period(label):
    return bool(_PERIOD.match(str(label).strip()))


def _year_positions(labels):
    """x positions for year labels with gaps (2010, 2011, 2015), or None when the labels are not all years."""
    ys = []
    for s in labels:
        m = re.match(r"^(?:FY|CY)?\s?'?(\d{4}|\d{2})$", str(s).strip(), re.I)
        if not m:
            return None
        ys.append(int(m.group(1)))
    if len(ys) < 3 or len(set(len(str(y)) for y in ys)) != 1 or any(b <= a for a, b in zip(ys, ys[1:])):
        return None
    if all(b - a == ys[1] - ys[0] for a, b in zip(ys, ys[1:])):
        return None
    return [float(y) for y in ys]


# ---------------------------------------------------------------- canvas: elements, label boxes and placement
# Control characters (they make an SVG invalid XML) and bidirectional controls (they reverse the figures after a name):
# removed from every piece of text a chart writes.
_CONTROL = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200e\u200f\u202a-\u202e\u2066-\u2069]')


def _esc(s):
    return html.escape(_CONTROL.sub('', str(s)), quote=False)


def _att(s):
    return html.escape(_CONTROL.sub('', str(s)), quote=True)


_COLOR = re.compile(r'^(?:#[0-9a-fA-F]{3}|#[0-9a-fA-F]{6}|[A-Za-z]{1,30})$')
_DASH = re.compile(r'^[\d.,\s]{1,40}$')


def _color(c):
    """A color written into an attribute: #rgb, #rrggbb or a CSS color name; anything else is refused."""
    if not isinstance(c, str) or not _COLOR.match(c):
        raise ChartError('a color must be #rgb, #rrggbb or a CSS color name, not %r' % (c,))
    return c


def _dash(d):
    """A stroke-dasharray: numbers separated by spaces or commas (a list of numbers is joined); anything else is refused."""
    if isinstance(d, (list, tuple)):
        d = ' '.join(_n(float(_num(x, 'a dash length', False))) for x in d)
    if not isinstance(d, str) or not _DASH.match(d) or not re.search(r'\d', d):
        raise ChartError('a dash pattern must be numbers separated by spaces or commas, such as "4 3", not %r' % (d,))
    return d


def _len(v, what='a stroke width'):
    """A number written into an attribute."""
    return _n(float(_num(v, what, False)))


def _n(v):
    if isinstance(v, float):
        if v != 0 and abs(v) < 0.05:
            return ('%.6g' % v)
        return ('%.1f' % v).rstrip('0').rstrip('.')
    return str(v)


def _overlap(a, b, pad=PAD):
    return a[0] < b[2] + pad and b[0] < a[2] + pad and a[1] < b[3] + pad and b[1] < a[3] + pad


def _area(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return max(w, 0) * max(h, 0)


def _segment_hits(seg, box):
    """True when the segment (x1, y1, x2, y2, half stroke width) crosses the inside of the box (Liang-Barsky, the box grown
    by the half width)."""
    x1, y1, x2, y2, hw = seg
    x0, y0, xa, ya = box[0] - hw, box[1] - hw, box[2] + hw, box[3] + hw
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


def _core(box, inset=0.5):
    """A text box less a hairline at each edge: a line that only touches a label (a leader to it) does not cross it."""
    return (box[0] + inset, box[1] + inset, box[2] - inset, box[3] - inset)


MARK_TOL = 0.25       # a label may touch a mark by this much (canvas units) before it is on it


class _Canvas:
    """The drawing, and the geometry of everything on it: every label's box (boxes), every mark (obstacles: bars, columns,
    dots; segs: data lines, connectors, leaders, reference lines and dividers) and reference-line boxes (rules).
    Gridlines and the zero line are the background. finish() checks every label against every other label, every
    mark and every line, and against the canvas; a chart with a collision left is refused (ChartError)."""

    def __init__(self, width, height, label):
        self.w, self.h, self.label = float(width), float(height), label
        self.parts, self.boxes, self.obstacles, self.soft, self.rules, self.dropped = [], [], [], [], [], []
        self.segs, self.inside = [], {}     # inside: label index -> the mark box it is drawn in (a white value inside its bar)
        self.key, self.notes, self.thinned = [], [], []    # key entries: (number or None, text, swatch color, or _LEAD for a heading)
        self.bottom = 0.0
        self.min_font = None
        self.plot_left = None   # the plot's left edge, where a chart has a value axis there: no marker sits left of it

    # drawing
    def add(self, markup, bottom=None):
        self.parts.append(markup)
        if bottom is not None:
            self.bottom = max(self.bottom, bottom)

    def line(self, x1, y1, x2, y2, col=GRID, w=1, dash=None, mark=None):
        """A line. Any line but a gridline or the zero line is a mark that no label may cross (mark=False: a legend swatch)."""
        self.add('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="%s"%s/>' % (
            x1, y1, x2, y2, _color(col), _len(w), (' stroke-dasharray="%s"' % _dash(dash)) if dash else ''), max(y1, y2))
        if mark if mark is not None else col not in (GRID, ZERO):
            self.segs.append((x1, y1, x2, y2, float(w) / 2.0))

    def poly(self, pts, col, w=2, dash=None, opacity=None):
        if len(pts) < 2:
            return
        self.add('<polyline points="%s" fill="none" stroke="%s" stroke-width="%s" stroke-linejoin="round" stroke-linecap="round"%s%s/>' % (
            ' '.join('%.1f,%.1f' % p for p in pts), _color(col), _len(w), (' stroke-dasharray="%s"' % _dash(dash)) if dash else '',
            (' opacity="%s"' % _len(opacity, 'an opacity')) if opacity is not None else ''), max(p[1] for p in pts))
        for a, b in zip(pts, pts[1:]):
            self.segs.append((a[0], a[1], b[0], b[1], float(w) / 2.0))

    def dot(self, x, y, col, r=4.5, tip=None, hollow=False, obstacle=True):
        fill, stroke = ('#fff', _color(col)) if hollow else (_color(col), '#fff')
        r = float(_num(r, 'a dot size', False))
        self.add('<circle cx="%.1f" cy="%.1f" r="%s" fill="%s" stroke="%s" stroke-width="2">%s</circle>' % (
            x, y, _n(r), fill, stroke, ('<title>%s</title>' % _esc(tip)) if tip else ''), y + r)
        if obstacle:
            self.obstacles.append((x - r, y - r, x + r, y + r))

    def hover(self, x, y, tip, r=8):
        self.add('<circle cx="%.1f" cy="%.1f" r="%s" fill="transparent"><title>%s</title></circle>' % (x, y, r, _esc(tip)))

    def rect(self, x, y, w, h, col, tip=None, rx=2.5, opacity=None, obstacle=True):
        w, h = max(w, 1.0), max(h, 1.0)
        rx = min(float(rx), w / 2.0, h / 2.0)
        self.add('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="%s" fill="%s"%s>%s</rect>' % (
            x, y, w, h, _n(rx), _color(col), (' opacity="%s"' % _len(opacity, 'an opacity')) if opacity is not None else '',
            ('<title>%s</title>' % _esc(tip)) if tip else ''), y + h)
        if obstacle:
            self.obstacles.append((x, y, x + w, y + h))

    def hbar(self, x0, x1, y, h, col, tip, opacity=None):
        """A horizontal bar from x0 to x1, rounded at its outer end (x1)."""
        a, b = min(x0, x1), max(x0, x1)
        w = max(b - a, 1.0)
        r = min(4.0, w / 2.0, h / 2.0)
        if x1 >= x0:
            d = 'M%.1f,%.1f H%.1f a%.1f,%.1f 0 0 1 %.1f,%.1f V%.1f a%.1f,%.1f 0 0 1 -%.1f,%.1f H%.1f Z' % (a, y, a + w - r, r, r, r, r, y + h - r, r, r, r, r, a)
        else:
            d = 'M%.1f,%.1f H%.1f a%.1f,%.1f 0 0 0 -%.1f,%.1f V%.1f a%.1f,%.1f 0 0 0 %.1f,%.1f H%.1f Z' % (b, y, b - w + r, r, r, r, r, y + h - r, r, r, r, r, b)
        self.add('<path d="%s" fill="%s"%s><title>%s</title></path>' % (d, _color(col), (' opacity="%s"' % _len(opacity, 'an opacity')) if opacity is not None else '', _esc(tip)), y + h)
        self.obstacles.append((a, y, a + w, y + h))

    def text(self, x, y, s, size=12, fill=INK, anchor='start', weight=None, register=True, inside=None):
        """One line of text; `inside` is the box of the mark it is drawn in on purpose (a white value inside its bar)."""
        self.add('<text x="%.1f" y="%.1f" font-size="%s" fill="%s" text-anchor="%s"%s>%s</text>' % (
            x, y, _n(size), _color(fill), anchor, (' font-weight="%s"' % weight) if weight else '', _esc(s)))
        box = text_box(x, y, s, size, anchor, weight)
        if register:
            if inside is not None:
                self.inside[len(self.boxes)] = tuple(inside)
            self.boxes.append(box + (str(s),))
        self.bottom = max(self.bottom, box[3])
        self.min_font = size if self.min_font is None else min(self.min_font, size)
        return box

    def lines(self, x, y, lines, size=12, fill=INK, anchor='start', weight=None, lh=None):
        lh = lh or size * 1.2
        boxes = [self.text(x, y + i * lh, s, size, fill, anchor, weight) for i, s in enumerate(lines)]
        return (min(b[0] for b in boxes), boxes[0][1], max(b[2] for b in boxes), boxes[-1][3])

    # placement
    def score(self, box, avoid_obstacles=True, inside=None):
        """0 when the box is on the canvas and clear of every label, mark and line; larger is worse.
        avoid_obstacles=False lets the box sit on bars and dots (never on a line); `inside` is a mark it may sit in."""
        s = 0.0
        out = max(0, -box[0]) + max(0, box[2] - self.w) + max(0, -box[1]) + max(0, box[3] - self.h)
        s += out * 1000
        for b in self.boxes:
            if _overlap(box, b):
                s += 100 + 10 * _area(box, b)
        if avoid_obstacles:
            for b in self.obstacles:
                if inside is not None and tuple(b) == tuple(inside):
                    continue
                if _overlap(box, b, 0.5):
                    s += 20 + _area(box, b)
        core = _core(box, 0.0)
        for g in self.segs:
            if _segment_hits(g, core):
                s += 40
        for b in self.rules:
            if _overlap(box, b, 0.5):
                s += 50
        for b in self.soft:
            if _overlap(box, b, 0):
                s += 1
        return s

    def clear(self, box, inside=None):
        return self.score(box, True, inside) == 0

    def place(self, lines, candidates, size=12, fill=INK, weight=None, lh=None, avoid_obstacles=True, required=True, key=None, key_color=None,
              number_at=None, wraps=()):
        """Draw a label at the first candidate (x, y, anchor) where it is clear; else at the least bad one, kept on the canvas.

        wraps: narrower widths to wrap the label to, tried in turn when it finds no clear place on one line or as given;
        `candidates` may then be a function of the lines (a label above its mark rises by its extra lines).
        With required=False a label with no clear place is not drawn by its mark: it goes to the
        key under the plot (as `key`, or its own text, with a swatch of `key_color`), and None is returned.
        number_at=(x, y, r): the key entry is numbered, and the number is set beside that point when it finds room there.
        """
        if isinstance(lines, str):
            lines = [lines]
        lh = lh or size * 1.2
        text = ' '.join(lines)
        variants = [lines] + [wrap_hard(text, w, size, weight) for w in wraps if w > 0]
        best = None
        for ls in variants:
            for x, y, anchor in (candidates(ls) if callable(candidates) else candidates):
                boxes = [text_box(x, y + i * lh, s, size, anchor, weight) for i, s in enumerate(ls)]
                box = (min(b[0] for b in boxes), boxes[0][1], max(b[2] for b in boxes), boxes[-1][3])
                dx = (-box[0] + 1 if box[0] < 0 else 0) or ((self.w - 1 - box[2]) if box[2] > self.w else 0)
                if dx:
                    x += dx
                    box = (box[0] + dx, box[1], box[2] + dx, box[3])
                sc = self.score(box, avoid_obstacles)
                if best is None or sc < best[0]:
                    best = (sc, x, y, anchor, ls)
                if sc == 0:
                    break
            if best[0] == 0:
                break
        sc, x, y, anchor, ls = best
        if sc > 0 and not required:
            self.to_key(text, key, key_color, number_at)
            return None
        return self.lines(x, y, ls, size, fill, anchor, weight, lh)

    def to_key(self, text, key=None, color=None, number_at=None):
        """A label with no clear place by its mark: listed in the key under the plot, numbered at its point when there is room."""
        self.dropped.append(text)
        if number_at is not None:
            k = 1 + sum(1 for m, _, _ in self.key if isinstance(m, int))
            if self.marker(number_at[0], number_at[1], number_at[2], k):
                self.key.append((k, key or text, color))
                return
        self.key.append((None, key or text, color))

    def collisions(self):
        """Every collision left on the canvas: ('overlap', a, b) between two labels, ('on a mark', label) on a bar, column or
        dot, ('on a line', label) across a data line, connector, leader, reference line or divider, ('off canvas', label)."""
        out = []
        boxes = self.boxes
        for i, b in enumerate(boxes):
            if b[0] < -0.01 or b[1] < -0.01 or b[2] > self.w + 0.01 or b[3] > self.h + 0.01:
                out.append(('off canvas', b[4]))
            for c in boxes[i + 1:]:
                if b[0] < c[2] and c[0] < b[2] and b[1] < c[3] and c[1] < b[3]:
                    out.append(('overlap', b[4], c[4]))
            own = self.inside.get(i)
            for m in self.obstacles:
                if min(b[2], m[2]) - max(b[0], m[0]) > MARK_TOL and min(b[3], m[3]) - max(b[1], m[1]) > MARK_TOL:
                    if own is not None and tuple(m) == own:
                        continue
                    out.append(('on a mark', b[4]))
                    break
            core = _core(b)
            if any(_segment_hits(g, core) for g in self.segs) or any(_overlap(core, r, 0) for r in self.rules):
                out.append(('on a line', b[4]))
        return out

    def shift(self, dy):
        """Move everything drawn by dy (a crop): the markup in a group, and every recorded box and line."""
        body = ''.join(self.parts)
        self.parts = ['<g transform="translate(0,%.1f)">' % dy, body, '</g>']
        self.boxes = [(b[0], b[1] + dy, b[2], b[3] + dy, b[4]) for b in self.boxes]
        self.obstacles = [(b[0], b[1] + dy, b[2], b[3] + dy) for b in self.obstacles]
        self.rules = [(b[0], b[1] + dy, b[2], b[3] + dy) for b in self.rules]
        self.segs = [(a, b + dy, c, d + dy, w) for a, b, c, d, w in self.segs]
        self.inside = {i: (b[0], b[1] + dy, b[2], b[3] + dy) for i, b in self.inside.items()}
        self.bottom += dy

    def marker(self, px, py, r, number):
        """A small number beside a point whose name did not fit; returns True when it found a clear place."""
        t = str(number)
        for d in (r + 3, r + 8, r + 14):
            for x, y, anchor in ((px + d, py + 4, 'start'), (px - d, py + 4, 'end'), (px, py - d - 1, 'middle'), (px, py + d + 9, 'middle'),
                                 (px + d - 1, py - d + 2, 'start'), (px - d + 1, py - d + 2, 'end'), (px + d - 1, py + d + 7, 'start'), (px - d + 1, py + d + 7, 'end')):
                box = text_box(x, y, t, KEY_SIZE, anchor, 600)
                if self.plot_left is not None and box[0] < self.plot_left:
                    continue            # beside the axis a number reads as part of a tick label ("1 3" as 13)
                if self.score(box) == 0:
                    self.text(x, y, t, KEY_SIZE, INK, anchor, 600)
                    return True
        return False

    def draw_key(self, y0):
        """The key: entries left to right under the plot, wrapping; returns the y below it."""
        if not self.key:
            return y0
        size, lh = KEY_SIZE, KEY_SIZE * 1.35
        x, y = 4.0, y0 + ASCENT * size + 4
        maxx = self.w - 4
        items = [(m, t, (None if c == _LEAD else c), c == _LEAD) for m, t, c in self.key]
        for m, t, c, lead in items:
            words = ('%s %s' % (m, t)) if m is not None else t
            sw = 13 if c else 0
            w = sw + text_width(words, size, 600 if lead else None)
            if x > 4 and (x + w > maxx or lead):
                x, y = 4.0, y + lh
            if w > maxx - 4:          # an entry wider than the canvas wraps on its own
                if x > 4:
                    x, y = 4.0, y + lh
                for k, ln in enumerate(wrap_hard(words, maxx - 4 - sw, size)):
                    if k == 0 and c:
                        self.add('<rect x="%.1f" y="%.1f" width="9" height="9" rx="1.5" fill="%s"/>' % (x, y - 8, _color(c)))
                    self.text(x + sw, y, ln, size, INK, 'start')
                    y += lh
                y -= lh
                x = maxx
                continue
            if c:
                self.add('<rect x="%.1f" y="%.1f" width="9" height="9" rx="1.5" fill="%s"/>' % (x, y - 8, _color(c)))
            self.text(x + sw, y, words, size, INK, 'start', 600 if lead else None)
            x += w + 14
        return y + DESCENT * size + 4

    def finish(self, columns, rows, kind_hint, crop=False, note=None):
        if not self.label:   # every chart needs an accessible name; the spec's 'label' is the better one
            names = [str(c) for c in (columns or [])[1:] if c] or [str(r[0]) for r in rows[:4]]
            self.label = 'Chart of ' + ', '.join(names)
        h = self.h
        if crop:
            h = math.ceil(self.bottom + 4)
            self.h = h
        if self.key:
            h = math.ceil(self.draw_key(h))
            self.h = h
        problems = self.collisions()
        if problems:
            raise ChartError('at width %s the labels cannot all be placed clear of each other and of the marks (%s); draw the chart '
                             'wider, with fewer or shorter labels, or show its table' % (_n(self.w), '; '.join(
                                 '%s: %s' % (p[0], ' / '.join(str(t)[:40] for t in p[1:])) for p in problems[:3])))
        uid ='ch-' + hashlib.sha1((self.label + repr(rows) + repr(self.w)).encode('utf-8')).hexdigest()[:10]
        desc = describe(columns, rows, note)
        head = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %s %s" role="img" aria-labelledby="%s-t" aria-describedby="%s-d" '
                'style="width:100%%;height:auto;font-family:%s"><title id="%s-t">%s</title><desc id="%s-d">%s</desc>') % (
            _n(self.w), _n(float(h)), uid, uid, _att(SANS), uid, _esc(self.label), uid, _esc(desc))
        return Chart(head + ''.join(self.parts) + '</svg>', kind='svg', chart=kind_hint, title=self.label, columns=columns, rows=rows,
                     boxes=list(self.boxes), rules=list(self.rules), dropped=list(self.dropped), width=self.w, height=float(h), uid=uid,
                     key=[('%s %s' % (m, t)) if m is not None else t for m, t, c in self.key if c != _LEAD], notes=list(self.notes),
                     thinned=list(self.thinned), min_font=self.min_font or 0.0)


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
    """The data as an HTML table. With cls='sr-only' (the default) the table is for screen readers only: it sits inside a
    <div class="sr-only">, because a table box does not clip its own content and would widen the page however it is
    hidden; the table itself then carries the class 'sr-data'."""
    hidden = cls == 'sr-only'
    out = ['<table class="%s"%s><caption>%s</caption>' % ('sr-data' if hidden else _att(cls), (' id="%s"' % _att(table_id)) if table_id else '',
                                                       _esc(title))]
    if columns:
        out.append('<thead><tr>' + ''.join('<th scope="col">%s</th>' % _esc(c) for c in columns) + '</tr></thead>')
    out.append('<tbody>')
    for r in rows:
        out.append('<tr><th scope="row">%s</th>%s</tr>' % (_esc(r[0]), ''.join('<td>%s</td>' % _esc(c) for c in r[1:])))
    out.append('</tbody></table>')
    return ('<div class="sr-only">%s</div>' % ''.join(out)) if hidden else ''.join(out)


END_TOL = 3.0         # an end label's first line sits within this of its line's end (canvas units), or a leader joins them; 4 in Chrome
LEADER_GUTTER = 12.0  # room between the plot and the end labels kept for leaders when any label is moved off its line's end
LEADER = GREY         # leaders are hairlines in context grey


def spread(items, top, bottom, gap):
    """Spread label baselines so that none is closer than its predecessor's height; keep them in [top, bottom].

    items: list of [y, height] or [y, height, tiebreak] in any order; labels keep the order of their y, and labels
    wanted at one y keep the order of their tiebreak (the y their line arrives from, so the labels of lines that end on
    one value stack in the order the lines come in). Returns the new y values in the same order as the items.
    """
    order = sorted(range(len(items)), key=lambda i: (items[i][0], items[i][2] if len(items[i]) > 2 else 0.0))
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


def _approach(values, last, Y):
    """The y a line arrives at its end from: its last value that differs from the end value (the end itself if none)."""
    end = values[last]
    eps = 1e-9 * (abs(end) or 1.0)
    prev = next((v for v in reversed(values[:last]) if v is not None and abs(v - end) > eps), end)
    return Y(prev)


def _end_labels(want, top, bottom, lh):
    """Baselines for the end labels (want: [[wanted baseline, height, tiebreak]]) and whether any had to move more than
    END_TOL from where it was wanted, so that it needs a leader."""
    ys = spread(want, top, bottom, lh)
    return ys, any(abs(y - w[0]) > END_TOL for y, w in zip(ys, want))


def _draw_end_label(cv, x, yy, lines, size, weight, end_x, end_y, wanted):
    """An end label at x with its first baseline at yy; one moved more than END_TOL from its line's end (end_x, end_y)
    gets a hairline leader from that end to the label's first line."""
    box = cv.lines(x, yy, lines, size, INK, 'start', weight)
    if abs(yy - wanted) > END_TOL:
        cv.line(end_x, end_y, x - 2.0, yy - 0.35 * size, LEADER, 0.75)
    return box


RING_STEP = 1.5       # each end dot hidden under a later one is drawn as a ring this much wider than the one inside it


def _end_dots(cv, dots, r=4.0, max_ring=8.5):
    """End dots drawn after the lines. A dot that a later one would hide (centres closer than the radius, so more than
    half of it is covered) is drawn as a ring around it, a wider ring for each later dot that would hide it, so that
    every line's end shows; a ring that would touch a label already drawn (a tick label beside the plot's edge) or pass
    max_ring stays a plain dot."""
    for k, d in enumerate(dots):
        x, y, col, tip = (tuple(d) + (None,))[:4]
        under = sum(1 for d2 in dots[k + 1:] if math.hypot(d2[0] - x, d2[1] - y) < r)
        rr = r + RING_STEP * under
        box = (x - rr - 1, y - rr - 1, x + rr + 1, y + rr + 1)
        clear = rr <= max_ring and not any(min(b[2], box[2]) - max(b[0], box[0]) > MARK_TOL and min(b[3], box[3]) - max(b[1], box[1]) > MARK_TOL
                                           for b in cv.boxes) and box[0] >= 0 and box[2] <= cv.w and box[1] >= 0
        if under and clear:
            cv.add('<circle cx="%.1f" cy="%.1f" r="%s" fill="none" stroke="%s" stroke-width="2">%s</circle>' % (
                x, y, _n(rr), _color(col), ('<title>%s</title>' % _esc(tip)) if tip else ''), y + rr + 1)
            cv.obstacles.append(box)
        else:
            cv.dot(x, y, col, r, tip)


def _bar_value(cv, x_end, x_start, y, text, size, weight, rule_x=None, bar_box=None):
    """A value at the end of a horizontal bar; if it would cross a reference line it goes inside the bar's end, in white, or past the line."""
    box = text_box(x_end + 6, y, text, size, 'start', weight)
    if rule_x is None or not (box[0] - 2 <= rule_x <= box[2] + 2):
        return cv.text(x_end + 6, y, text, size, INK, 'start', weight)
    if text_width(text, size, weight) + 12 <= abs(x_end - x_start):
        return cv.text(x_end - 6, y, text, size, '#fff', 'end', weight, inside=bar_box)
    return cv.text(rule_x + 6, y, text, size, INK, 'start', weight)


def _legend_layout(items, width):
    """(row, x offset, lines) for each legend entry, left to right and wrapping; a name wider than the
    legend is broken over rows of its own. Returns (layout, number of rows)."""
    out, row, x = [], 0, 0.0
    room = max(width - 36, 20)
    for name, _ in items:
        lines = wrap_hard(name, room, 12)
        w = 20 + max(text_width(ln, 12) for ln in lines) + 16
        if x and (x + w > width or len(lines) > 1):
            row, x = row + 1, 0.0
        out.append((row, x, lines))
        row += len(lines) - 1
        x = (x + w) if len(lines) == 1 else width
    return out, row + 1


def _legend(cv, items, x0, y, max_x, swatch='line'):
    """Legend entries left to right, wrapping to a new row; returns the y below the legend."""
    layout, rows = _legend_layout(items, max_x - x0)
    for (name, col), (row, dx, lines) in zip(items, layout):
        x, row_y = x0 + dx, y + 18 * row
        if swatch == 'line':
            cv.add('<rect x="%.1f" y="%.1f" width="14" height="3" rx="1.5" fill="%s"/>' % (x, row_y - 5, _color(col)))
            cv.lines(x + 20, row_y, lines, 12, lh=18)
        else:
            cv.add('<rect x="%.1f" y="%.1f" width="10" height="10" rx="2" fill="%s"/>' % (x, row_y - 9, _color(col)))
            cv.lines(x + 15, row_y, lines, 12, lh=18)
    return y + 18 * (rows - 1) + 8


def _legend_rows(items, width):
    return _legend_layout(items, width)[1]


def _ring(px, py, d):
    """Eight label spots (x, baseline, anchor) at distance d around a point."""
    e = 0.7 * d
    return [(px + d, py + 4, 'start'), (px - d, py + 4, 'end'), (px, py - d, 'middle'), (px, py + d + 8, 'middle'),
            (px + e, py - e, 'start'), (px - e, py - e, 'end'), (px + e, py + e + 8, 'start'), (px - e, py + e + 8, 'end')]


def _xlabels(cv, positions, labels, y, slot, size=11, min_gap=8, every=None):
    """Period labels under an axis: thinned to every k-th when they would touch, kept on the canvas."""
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
        # Every position labelled (years): keep every k-th counting back from the latest, k the smallest step
        # at which the kept labels clear.
        k = every or 1
        last = len(labels) - 1
        while True:
            keep = [i for i in idx if (last - i) % k == 0]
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
@_redrawable
def line_chart(x_labels, series, spec=None):
    """Lines over a category or numeric x axis, labelled at their ends.

    series: [{'name', 'values' (None or NaN for gaps), 'role' or 'color', 'width', 'dash',
              'label': False to leave unlabelled, 'end_text': label in place of "name value",
              'bold': bool, 'label_at': index for an inline name label instead of an end label,
              'forecast_dash': dash the steps past forecast_from}]
    spec: y_min, y_max (either or both; widened with a note when they would cut off data), y_step,
          y_ticks (explicit tick values), fmt (axis), tick_fmt, value_fmt (end labels),
          width (640), height (270), x_values (numeric x positions; x_labels then may be
          empty strings; year labels with gaps such as 2010, 2011, 2015 are placed by year),
          x_ticks [(x, label)], tick_every, baseline (a value drawn darker),
          forecast_from (index where the forecast starts: a divider and 'forecast_label'),
          forecast_dash (dash every series past forecast_from),
          shade {'between': [name_a, name_b], 'color', 'opacity', 'label', 'gap_fmt'},
          refs [{'value', 'label', 'at' (index: inline label) , 'dash', 'color'}],
          annotations [{'x' (index or x value), 'y', 'text', 'dot', 'color', 'bold'}],
          legend (bool), hover (bool, default True), dots (end dots, default True).
    A value with no neighbour is drawn as a dot.
    """
    spec = dict(spec or {})
    if not series:
        raise ChartError('a line chart needs at least one value')
    series = [dict(s, values=_values(s.get('values'), s.get('name'))) for s in series]
    if not any(v is not None for s in series for v in s['values']):
        raise ChartError('a line chart needs at least one value')
    x_labels = [('' if x is None else str(x)) for x in (x_labels or [])]
    if spec.get('x_values'):
        xs = [_num(v, 'x value %d' % i, False) for i, v in enumerate(spec['x_values'])]
        if len(x_labels) > len(xs):
            raise ChartError('%d x labels for %d x values' % (len(x_labels), len(xs)))
        x_labels += [''] * (len(xs) - len(x_labels))
    else:
        xs = _year_positions(x_labels) or [float(i) for i in range(len(x_labels))]
    n = len(xs)
    for s in series:
        if len(s['values']) > n:
            raise ChartError('series %r has %d values for %d x positions; give a label (or x value) for each' % (s.get('name'), len(s['values']), n))
    if any(b < a for a, b in zip(xs, xs[1:])):
        raise ChartError('x values must not decrease')
    ff = spec.get('forecast_from')
    if ff is not None and not (isinstance(ff, int) and 1 <= ff <= n - 1):
        raise ChartError('forecast_from must be an index from 1 to %d (the first forecast point), not %r' % (n - 1, ff))
    _assign_colors(series, LINE_COLORS, strict=bool(spec.get('legend')), overflow=GREY)
    W, H = spec.get('width', 640), spec.get('height', 270)
    refs = [dict(r, value=_num(r.get('value'), 'reference line %r' % r.get('label'), False)) for r in spec.get('refs') or []]

    def position(v, what):
        """An x position given as an index (a whole number from 0 to n - 1); anything else is refused, never read as
        another point or an x value."""
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v < n:
            raise ChartError('%s must be an index from 0 to %d, not %r' % (what, n - 1, v))
        return v
    for r in refs:
        if r.get('at') is not None:
            position(r['at'], 'reference line %r: at' % r.get('label'))
    for a in spec.get('annotations') or []:
        if spec.get('x_values'):
            _num(a.get('x'), 'annotation %r: x' % a.get('text'), False)
        else:
            position(a.get('x'), 'annotation %r: x' % a.get('text'))
    vals = [v for s in series for v in s['values'] if v is not None] + [r['value'] for r in refs] + \
        [_num(a.get('y'), 'annotation %r' % a.get('text'), False) for a in spec.get('annotations') or []]
    cv = _Canvas(W, 1, spec.get('label', ''))
    lo, hi, step, tks, tstep = _value_axis(spec, min(vals), max(vals), cv.notes, fmt_spec=spec.get('tick_fmt') or spec.get('fmt'),
                                           include_zero=spec.get('include_zero', True))
    tf = tick_formatter(spec.get('tick_fmt') or spec.get('fmt'), tks, tstep)
    vfmt = formatter(spec.get('value_fmt')) if spec.get('value_fmt') else _as_precise(formatter(spec.get('fmt'), '{:,.0f}'), tf)
    vfmt = _legible(vfmt, [v for s in series for v in s['values']])
    tick_text = [tf(t) for t in tks]
    L = spec.get('left') or max(30.0, max(text_width(t, 11) for t in tick_text) + 12)
    cv.plot_left = L
    # x limits: honoured when every position lies inside them, else widened with a note (as the value axis is).
    xlo, xhi = min(xs), max(xs)
    for k, want, cut in (('x_min', lambda v: v > xlo, 'lowest'), ('x_max', lambda v: v < xhi, 'highest')):
        v = spec.get(k)
        if v is None:
            continue
        v = _num(v, k, False)
        if want(v) and abs(v - (xlo if k == 'x_min' else xhi)) > 1e-9 * (abs(xhi - xlo) or 1):
            cv.notes.append('%s %s would cut off the %s x position, %s; the axis reaches it' % (k, _n(v), cut, _n(float(xlo if k == 'x_min' else xhi))))
        elif k == 'x_min':
            xlo = v
        else:
            xhi = v
    if xhi == xlo:
        xhi = xlo + 1
    # End labels: series that reach the last x, and refs without an inline position, share the right-hand column.
    end_items, inline_items = [], []
    for s in series:
        last = max((i for i, v in enumerate(s['values']) if v is not None), default=None)
        if last is None or s.get('label') is False:
            continue
        text = s.get('end_text') or ('%s %s' % (s.get('name', ''), vfmt(s['values'][last]))).strip()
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
        e['lines'] = wrap_hard(e['text'], R - 14, size, 600 if e['bold'] else None)
    # End labels sit above the period labels under the axis (whose tops are at H - 8 - ASCENT * 11), so the
    # lowest baseline is that less a gap and the label's descent. When the labels need more height than
    # the chart has, the chart grows.
    end_top, end_floor = ASCENT * size + 1, 8 + ASCENT * 11 + PAD + DESCENT * size
    lh_end = size * 1.2
    need = max(sum(lh_end * len(e['lines']) for e in end_items) + size + 4,
               sum(lh_end * len(e['lines']) for e in end_items) - lh_end + end_top + end_floor) if end_items else 0
    if need > H:
        H = int(math.ceil(need))
    legend_items = [(s.get('name', ''), color_of(s)) for s in series] if spec.get('legend') else []
    T = 14 + (18 * _legend_rows(legend_items, W - L) if legend_items else 0) + spec.get('top_extra', 0)
    B = 28
    cv.h = float(H)
    Y = lambda v: T + (hi - v) * (H - T - B) / float(hi - lo)
    # The end column: each label is wanted level with its line's end. Labels that need more room than their ends' spacing
    # are spread apart (in the order of their ends; lines that end on one value in the order they arrive); a label moved
    # more than END_TOL gets a leader to its own end, and the plot then gives up LEADER_GUTTER units so the leaders have room.
    end_ys, gutter = [], 0.0
    if end_items:
        want = []
        for e in end_items:
            if 'ref' in e:
                want.append([Y(e['ref']['value']) + 4, lh_end * len(e['lines']), Y(e['ref']['value'])])
            else:
                want.append([Y(e['s']['values'][e['i']]) + 4, lh_end * len(e['lines']), _approach(e['s']['values'], e['i'], Y)])
        end_ys, moved = _end_labels(want, end_top, H - end_floor, lh_end)
        for e, w in zip(end_items, want):
            e['wanted'] = w[0]
        if moved:
            gutter = LEADER_GUTTER
    R = R + gutter
    X = lambda v: L + (v - xlo) * (W - L - R) / float(xhi - xlo)
    base = spec.get('baseline')
    for t, s in zip(tks, tick_text):
        cv.line(L, Y(t), W - R, Y(t), ZERO if (base is not None and abs(t - base) < 1e-9) or (t == 0 and lo < 0) else GRID)
        cv.text(L - 6, Y(t) + 4, s, 11, MUTED, 'end')
    if spec.get('x_ticks'):
        # Explicit ticks are thinned like period labels when they would touch, and kept on the canvas.
        given = [(float(_num(xv, 'x tick', False)), str(lab)) for xv, lab in spec['x_ticks']]
        given = [(xv, lab) for xv, lab in given if xlo - 1e-9 * (xhi - xlo) <= xv <= xhi + 1e-9 * (xhi - xlo)]
        _xlabels(cv, [X(xv) for xv, _ in given], [lab for _, lab in given], H - 8, 9999, every=spec.get('tick_every'))
    else:
        slot = (W - L - R) / float(max(n - 1, 1)) if not spec.get('x_values') else 9999
        _xlabels(cv, [X(x) for x in xs], list(x_labels), H - 8, slot, every=spec.get('tick_every'))
    if ff is not None:
        # The divider sits half a step before the first forecast point (half the usual step when the years have a gap).
        steps = sorted(b - a for a, b in zip(xs, xs[1:]) if b > a)
        usual = steps[len(steps) // 2] if steps else 1.0
        fx = X(xs[ff - 1] + min(xs[ff] - xs[ff - 1], usual) / 2.0)
        cv.line(fx, T, fx, H - B, '#bdbdbd', 1, '3 3')
        flab = spec.get('forecast_label', 'Forecast')
        fc = [(fx + 5, T + 10 + d, 'start') for d in (0, 14, 28)] + [(fx - 5, T + 10 + d, 'end') for d in (0, 14, 28)]
        forecast_label = (flab, fc)
    else:
        forecast_label = None
    sh = spec.get('shade')
    if sh:
        by = {s.get('name'): s['values'] for s in series}
        a, b = by[sh['between'][0]], by[sh['between'][1]]
        idx = [i for i in range(min(len(a), len(b))) if a[i] is not None and b[i] is not None]
        pts = [(X(xs[i]), Y(a[i])) for i in idx] + [(X(xs[i]), Y(b[i])) for i in reversed(idx)]
        cv.add('<polygon points="%s" fill="%s" opacity="%s"/>' % (' '.join('%.1f,%.1f' % p for p in pts), _color(sh.get('color', BLUE)), _len(sh.get('opacity', 0.08), 'an opacity')))
    for r in refs:
        cv.line(L, Y(r['value']), W - R, Y(r['value']), r.get('color', DARK), r.get('width', 1), r.get('dash', '5 4'))
    # Lines, drawn context first so the subject sits on top.
    order = sorted(series, key=lambda s: {GREY: 0, LIGHT: 0, DARK: 1}.get(color_of(s), 2))
    fdash = spec.get('forecast_dash')
    end_dots = []
    for s in order:
        col, w, dash = color_of(s), s.get('width', 2), s.get('dash')
        v = s['values']
        name = s.get('name', '')
        # Each step between two adjacent values takes the series' dash, or the forecast dash past forecast_from.
        segs = []
        for i in range(1, len(v)):
            if v[i] is None or v[i - 1] is None:
                continue
            st = dash or ('6 4' if (ff is not None and s.get('forecast_dash', fdash) and i >= ff) else None)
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
                    cv.hover(X(xs[i]), Y(val), '%s, %s: %s' % (name, x_labels[i] or _n(float(xs[i])), vfmt(val)))
        last = max((i for i, val in enumerate(v) if val is not None), default=None)
        end_dot = last is not None and spec.get('dots', True) and s.get('dot', True)
        if end_dot:
            end_dots.append((X(xs[last]), Y(v[last]), col))
        # A value with no neighbour has no line through it: it gets a dot of its own.
        for i, val in enumerate(v):
            if val is None or (end_dot and i == last):
                continue
            if (i == 0 or v[i - 1] is None) and (i == len(v) - 1 or v[i + 1] is None):
                cv.dot(X(xs[i]), Y(val), col, max(2.5, min(3.5, w + 1)), '%s, %s: %s' % (name, x_labels[i] or _n(float(xs[i])), vfmt(val)))
        for i in s.get('dots_at', []):
            if 0 <= i < len(v) and v[i] is not None:
                cv.dot(X(xs[i]), Y(v[i]), col, 4)
    _end_dots(cv, end_dots)
    # Tick labels and marks are in. The end column first (it sits right of every line), then the labels inside the plot,
    # each where it is clear of every label, mark and line; one with no clear place goes to the key under the chart.
    for e, yy in zip(end_items, end_ys):
        if 'ref' in e:
            ex, ey = W - R + 5.0, Y(e['ref']['value'])
        else:
            ex, ey = X(xs[e['i']]) + 5.0, Y(e['s']['values'][e['i']])
        _draw_end_label(cv, W - R + 10 + gutter, yy, e['lines'], size, 600 if e['bold'] else None, ex, ey, e['wanted'])
    notes_at = []
    for a in spec.get('annotations') or []:
        xv = float(a['x']) if spec.get('x_values') else xs[a['x']]
        px, py = X(xv), Y(a['y'])
        if a.get('dot'):
            cv.dot(px, py, a.get('color', BLUE), a.get('r', 4.5))
        else:
            cv.line(px, py - 5, px, py + 5, MUTED, 1)        # a short tick marks the point a note without a dot refers to
        notes_at.append((a, px, py))
    if sh and (sh.get('gap_fmt') or sh.get('label')):
        by = {s.get('name'): s['values'] for s in series}
        a, b = by[sh['between'][0]], by[sh['between'][1]]
        idx = [i for i in range(min(len(a), len(b))) if a[i] is not None and b[i] is not None]
        if sh.get('gap_fmt') and idx:
            gf = formatter(sh['gap_fmt'])
            for i, anchor, dx in ((idx[0], 'start', 8), (idx[-1], 'end', -8)):
                gy = Y((a[i] + b[i]) / 2.0) + 4
                cv.place(gf(a[i] - b[i]), [(X(xs[i]) + dx, gy + d, anchor) for d in (0, -4, 4, -8, 8)], 12, INK, 600, required=False,
                         key='Gap at %s: %s' % (x_labels[i] or _n(float(xs[i])), gf(a[i] - b[i])))
        if sh.get('label') and idx:
            m = idx[len(idx) // 2]
            cands = [(X(xs[q]), Y((a[q] + b[q]) / 2.0) + 4, 'middle') for q in sorted(idx, key=lambda q: abs(q - m))]
            cv.place(sh['label'], cands, 11, MUTED, required=False, key='Shaded: %s' % sh['label'], key_color=_color(sh.get('color', BLUE)))
    for e in inline_items:
        s, i = e['s'], e['s'].get('label_at', e['i'])
        if not (0 <= i < len(s['values'])) or s['values'][i] is None:
            raise ChartError('series %r: label_at %r is not a position with a value' % (s.get('name'), i))
        text = s.get('inline_text', s.get('name', '')) if s.get('label_at') is not None else e['text']
        px, py = X(xs[i]), Y(s['values'][i])
        cands = [(px + 8, py - 9, 'start'), (px - 8, py - 9, 'end'), (px + 8, py + 16, 'start'), (px - 8, py + 16, 'end'), (px, py - 10, 'middle'),
                 (px, py + 18, 'middle')] + _ring(px, py, 22) + _ring(px, py, 36)
        cv.place(text, cands, size, INK, 600 if e['bold'] else None, required=False, key_color=color_of(s))
    for r in refs:
        if r.get('label') and r.get('at') is not None:
            px, py = X(xs[r['at']]), Y(r['value'])
            room = max(W - R - 4 - px, px - L - 4, 40)
            lines = wrap_hard(r['label'], room, 11)

            def cands(ls, px=px, py=py):
                up = py - 6 - 13.2 * (len(ls) - 1)
                return [(x0, y0, anc) for y0 in (up, py + 14) for x0, anc in ((px, 'start'), (px, 'end'), (L + 4, 'start'), (W - R - 4, 'end'))]
            cv.place(lines, cands, 11, r.get('color', DARK), required=False, key='Reference line: %s' % r['label'], wraps=(room / 2.0, room / 3.0, 40))
    for a, px, py in notes_at:
        cands = [(px + 9, py + 14, 'start'), (px + 9, py - 8, 'start'), (px - 9, py - 8, 'end'), (px - 9, py + 14, 'end'), (px, py - 11, 'middle'),
                 (px, py + 19, 'middle')] + _ring(px, py, 24) + _ring(px, py, 40)
        if a.get('position') == 'above':
            cands = cands[1:2] + cands
        if not a.get('dot'):
            # With no dot at its point, a note set off to one side reads as another point's name: it sits on its own x,
            # centred over or under the tick at its point, or just beside the tick.
            cands = [(px, py - 9 - 14 * k, 'middle') for k in (0, 1, 2)] + [(px, py + 17 + 14 * k, 'middle') for k in (0, 1, 2)] + \
                [(px + 5, py + 4, 'start'), (px - 5, py + 4, 'end')]
        cv.place(a['text'], cands, a.get('size', 11.5), INK, 600 if a.get('bold') else None, required=False,
                 number_at=(px, py, a.get('r', 4.5) if a.get('dot') else 2))
    if forecast_label:
        cv.place(forecast_label[0], forecast_label[1], 11, MUTED, required=False, key='%s: right of the dashed divider' % forecast_label[0])
    if legend_items:
        _legend(cv, legend_items, L, 12, W - R)
    columns = [spec.get('x_name', '')] + [s.get('name', '') for s in series]
    rows = []
    for i in range(n):
        lab = x_labels[i] if x_labels[i] else _n(float(xs[i]))
        rows.append([lab] + [vfmt(s['values'][i]) if i < len(s['values']) and s['values'][i] is not None else '' for s in series])
    note = '; '.join('%s: %s' % (r.get('label') or 'Reference', vfmt(r['value'])) for r in refs) or None
    return cv.finish(columns, rows, 'line', note=note)


# ---------------------------------------------------------------- column chart (grouped, stacked, 100%)
@_redrawable
def column_chart(categories, series, spec=None):
    """Vertical columns, grouped or stacked, positive and negative.

    series: [{'name', 'values' (None or NaN for none), 'role' or 'color', 'colors': per-category colors}]
    spec: y_min, y_max (either or both; widened with a note when they would cut off data or lift the
          bars off zero), y_step, y_ticks, fmt (axis), label_fmt (value labels), total_fmt (stack totals),
          stacked, percent (stacked to 100; parts must not be negative), totals ('net', the signed sum
          of the parts and the default; 'positive', the sum of the positive parts; 'none'),
          labels ('auto', 'all', 'none', 'last' or a list of category indices), highlight (category
          indices drawn in the subject color when there is one series), refs [{'value', 'label', 'bold'}]
          (dashed lines labelled at the right), legend (default when more than one series),
          forecast_from (index of the first forecast category: a divider, and lighter columns),
          width (640), height (250), bar_max (24), tip_fmt (tooltips and the data table, when
          they need more precision than the labels).
    Period labels (FY2012, Q1 FY24, 2021-08) are thinned when they crowd; names are wrapped, and
    numbered with a key under the chart when they cannot fit. Value labels that 'all' asks for but
    that cannot fit go to the key; in 'auto' mode the chart labels what fits and the axis states the rest.
    """
    spec = dict(spec or {})
    if not categories or not series:
        raise ChartError('a column chart needs categories and series')
    categories = ['' if c is None else str(c) for c in categories]
    series = [dict(s, values=_values(s.get('values'), s.get('name'))) for s in series]
    k, n = len(series), len(categories)
    for s in series:
        if len(s['values']) > n:
            raise ChartError('series %r has %d values for %d categories' % (s.get('name'), len(s['values']), n))
    mat = [[(s['values'][i] if i < len(s['values']) else None) for i in range(n)] for s in series]
    if not any(v is not None for m in mat for v in m):
        raise ChartError('a column chart needs at least one value')
    stacked = bool(spec.get('stacked') or spec.get('percent'))
    if spec.get('percent'):
        if any(v is not None and v < 0 for m in mat for v in m):
            raise ChartError('a 100% stack cannot show a negative part; use stacked columns, which draw it below zero')
        for i in range(n):
            tot = sum(m[i] or 0 for m in mat)
            for m in mat:
                if m[i] is not None and tot:
                    m[i] = 100.0 * m[i] / tot
    has_legend = spec.get('legend', k > 1) and k > 1
    _assign_colors(series, AUTO_COLORS, strict=bool(has_legend))
    W, H = spec.get('width', 640), spec.get('height', 250)
    lfmt = formatter(spec.get('label_fmt')) if spec.get('label_fmt') else formatter(spec.get('fmt'), '{:,.0f}')
    tfmt = formatter(spec.get('total_fmt')) if spec.get('total_fmt') else lfmt
    pfmt = formatter(spec.get('tip_fmt')) if spec.get('tip_fmt') else lfmt
    # A 100% stack's totals would all read 100: none unless asked for.
    totals = spec.get('totals') or ('positive' if spec.get('net_total') is False else ('none' if spec.get('percent') else 'net'))
    if totals not in ('net', 'positive', 'none'):
        raise ChartError("totals must be 'net', 'positive' or 'none'")
    refs = [dict(r, value=_num(r.get('value'), 'reference line %r' % r.get('label'), False)) for r in spec.get('refs') or []]
    pos = [sum(max(m[i] or 0, 0) for m in mat) for i in range(n)]
    neg = [sum(min(m[i] or 0, 0) for m in mat) for i in range(n)]
    net = [p + q for p, q in zip(pos, neg)]
    # Value labels that would all print as zero (0.0001 and 0.0003 under a whole-number format) gain decimals.
    lfmt = _legible(lfmt, [v for m in mat for v in m])
    tfmt = _legible(formatter(spec.get('total_fmt')) if spec.get('total_fmt') else lfmt, net + pos)
    pfmt = formatter(spec.get('tip_fmt')) if spec.get('tip_fmt') else lfmt
    if stacked:
        dmin, dmax = min(neg + [0]), max(pos + [0])
    else:
        flat = [v for m in mat for v in m if v is not None]
        dmin, dmax = min(flat + [0]), max(flat + [0])
    dmin, dmax = min([dmin] + [r['value'] for r in refs]), max([dmax] + [r['value'] for r in refs])
    cv = _Canvas(W, H, spec.get('label', ''))
    lo, hi, step, tks0, tstep = _value_axis(spec, dmin, dmax, cv.notes, fmt_spec=spec.get('fmt'), bar=True)
    auto_hi, auto_lo = spec.get('y_max') is None or any('y_max' in t for t in cv.notes), spec.get('y_min') is None or any('y_min' in t for t in cv.notes)
    legend_items = [(s.get('name', ''), color_of(s)) for s in series] if has_legend else []
    ref_w = max([text_width(r['label'], 11.5, 600 if r.get('bold') else None) for r in refs] or [0])
    R = spec.get('right') or (min(ref_w + 18, 0.4 * W) if refs else 10)
    ref_lines = [wrap_hard(r['label'], R - 10, 11.5, 600 if r.get('bold') else None) for r in refs]
    # The axis may gain a step of headroom; size its labels for the widest it could carry.
    wide_ticks = tks0 if spec.get('y_ticks') else ticks(lo - 2 * step, hi + 4 * step, step)
    tf = tick_formatter(spec.get('fmt'), wide_ticks, tstep)
    L = spec.get('left') or max(30.0, max(text_width(tf(t), 11) for t in wide_ticks) + 12)
    slot = (W - L - R) / float(n)
    cat_lines = [wrap(c, max(slot - 6, 20), 11) for c in categories]
    fits = max(len(c) for c in cat_lines) <= 3 and not any(text_width(w, 11) > slot - 4 for c in categories for w in c.split())
    cat_mode = 'wrap' if fits else ('thin' if all(_is_period(c) for c in categories if c) else 'key')
    if cat_mode == 'key':
        if text_width(str(n), 11) > slot - 2:
            raise ChartError('%d category names cannot be shown under %d columns; use hbar_chart, which gives each name a row' % (n, n))
        for i, c in enumerate(categories):
            cv.key.append((i + 1, c, None))
    if cat_mode != 'wrap':
        cat_lines = [[c] for c in categories]
    nl = max(len(c) for c in cat_lines)
    T = 18 + (18 * _legend_rows(legend_items, W - L) if legend_items else 0)
    B = 16 + 13 * nl
    lsize = 10.5
    labels_mode = spec.get('labels', 'auto')
    top_labels = labels_mode not in ('none', False) and not (stacked and totals == 'none')
    # Headroom: a value label must sit inside the plot, above the tallest column and below the lowest.
    for _ in range(4):
        Y = lambda v: T + (hi - v) * (H - T - B) / float(hi - lo)
        if Y(dmax) - 5 - ASCENT * lsize < T - 4 and top_labels and auto_hi and not spec.get('y_ticks'):
            hi += step
            continue
        if dmin < 0 and Y(dmin) + 13 + DESCENT * lsize > H - B and top_labels and auto_lo and not spec.get('y_ticks'):
            lo -= step
            continue
        break
    Y = lambda v: T + (hi - v) * (H - T - B) / float(hi - lo)
    tks = tks0 if spec.get('y_ticks') else ticks(lo, hi, step)
    for t in tks:
        cv.line(L, Y(t), W - R, Y(t), ZERO if (t == 0 and lo < 0) else GRID)
        cv.text(L - 6, Y(t) + 4, tf(t), 11, MUTED, 'end')
    per = 1 if stacked else k
    sp = 2.0
    bw = min(spec.get('bar_max', 24), (slot - 8) / per - 2)
    if bw < 6:     # many columns: narrower gaps between them
        gap, sp = max(1.0, 0.2 * slot), (1.0 if per > 1 else 0.0)
        bw = min(spec.get('bar_max', 24), (slot - gap - (per - 1) * sp) / per)
    if bw < 2.5:
        raise ChartError('%d categories with %d bars each leave columns %.1f units wide; use fewer categories, a line chart, or a wider canvas'
                         % (n, per, bw))
    hl = set(spec.get('highlight') or [])
    ff = spec.get('forecast_from')
    if ff is not None and not (isinstance(ff, int) and 1 <= ff <= n - 1):
        raise ChartError('forecast_from must be an index from 1 to %d (the first forecast category), not %r' % (n - 1, ff))
    centers = [L + slot * (i + 0.5) for i in range(n)]
    value_labels = []   # (x, y, text, bold, series index, category index, the bar's box)
    y0 = Y(0)
    for i in range(n):
        base_p, base_n = 0.0, 0.0
        for j, s in enumerate(series):
            v = mat[j][i]
            if v is None:
                continue
            col = (s.get('colors') or [None] * n)[i] or color_of(s)
            if hl and k == 1 and not s.get('colors'):
                col = BLUE if i in hl else GREY
            op = 0.55 if (ff is not None and i >= ff) else None
            tip = '%s, %s: %s' % (categories[i], s.get('name', ''), pfmt(v))
            if stacked:
                if v >= 0:
                    top, bot = Y(base_p + v), Y(base_p)
                    base_p += v
                else:
                    top, bot = Y(base_n), Y(base_n + v)
                    base_n += v
                x0 = centers[i] - bw / 2.0
                if v != 0:
                    hh = bot - top
                    if hh >= 3:          # a hairline of white between stacked parts
                        cv.rect(x0, top + 1, bw, hh - 2, col, tip, opacity=op)
                    else:
                        cv.rect(x0, (top + bot) / 2.0 - 0.5, bw, 1, col, tip, opacity=op)
            else:
                x0 = centers[i] - (per * bw + (per - 1) * sp) / 2.0 + j * (bw + sp)
                yv = Y(v)
                if v > 0:
                    hh = y0 - yv
                    bar_box = (x0, yv if hh >= 1 else y0 - 1, x0 + bw, (yv if hh >= 1 else y0 - 1) + max(hh, 1))
                    cv.rect(x0, yv if hh >= 1 else y0 - 1, bw, max(hh, 1), col, tip, opacity=op)
                elif v < 0:
                    hh = yv - y0
                    bar_box = (x0, y0, x0 + bw, y0 + max(hh, 1))
                    cv.rect(x0, y0, bw, max(hh, 1), col, tip, opacity=op)
                else:
                    bar_box = None
                value_labels.append((x0 + bw / 2.0, (yv - 5) if v >= 0 else (yv + 13), lfmt(v), i in hl, j, i, bar_box))
        if stacked and totals != 'none' and any(m[i] is not None for m in mat):
            t = net[i] if totals == 'net' else pos[i]
            yy = (Y(base_p) - 5) if t >= 0 else (Y(base_n) + 13)
            value_labels.append((centers[i], yy, tfmt(t), True, -1, i, None))
            if totals == 'net' and pos[i] > 0 and neg[i] < 0:
                # A mixed stack: a dark tick across the column marks the net level its total states.
                cv.line(centers[i] - bw / 2.0 - 2, Y(net[i]), centers[i] + bw / 2.0 + 2, Y(net[i]), INK, 2)
    # Reference lines and the forecast divider are marks too: drawn before the value labels, which must clear them.
    for r in refs:
        cv.line(L, Y(r['value']), W - R, Y(r['value']), r.get('color', DARK), 1, r.get('dash', '5 4'))
    if ff is not None:
        fx = L + slot * ff
        cv.line(fx, T - 6, fx, H - B, '#bdbdbd', 1, '3 3')
    # A value label stays on the canvas: one that would cross an edge (a wide label on the last column) moves inward, as
    # period labels do. One that would sit on a neighbouring bar, a reference line or the divider goes inside the top of
    # its own bar, in white, when it fits there; else it is left out (to the axis in 'auto' mode, to the key otherwise).
    weight_of = lambda bold: 600 if (bold or stacked or spec.get('label_bold')) else None
    placed = []
    for x, y, t, bold, j, i, bar_box in value_labels:
        wt = weight_of(bold)
        half = text_width(t, lsize, wt) / 2.0
        x = min(max(x, 1 + half), W - 1 - half)
        fill, inside, blocked = INK, None, False
        if not cv.clear(text_box(x, y, t, lsize, 'middle', wt)):
            blocked = True
            if bar_box is not None and 2 * half + 4 <= bar_box[2] - bar_box[0] and bar_box[3] - bar_box[1] >= lsize + 6:
                iy = bar_box[1] + ASCENT * lsize + 3 if mat[j][i] >= 0 else bar_box[3] - DESCENT * lsize - 3
                xi = (bar_box[0] + bar_box[2]) / 2.0
                if cv.clear(text_box(xi, iy, t, lsize, 'middle', wt), inside=bar_box):
                    x, y, fill, inside, blocked = xi, iy, '#fff', bar_box, False
        placed.append((x, y, t, bold, j, i, fill, inside, blocked))
    chosen, left_out = _choose_value_labels(placed, labels_mode, k, n, lsize, stacked)
    for x, y, t, bold, j, i, fill, inside, _ in chosen:
        cv.text(x, y, t, lsize, fill, 'middle', weight_of(bold), inside=inside)
    if left_out:
        if labels_mode == 'auto' or labels_mode == 'last':
            cv.thinned.extend(c[2] for c in left_out)
        else:
            cv.key.append((None, 'Values not labelled above:', _LEAD))
            for c in left_out:
                t, j, i = c[2], c[4], c[5]
                cv.key.append((None, '%s%s %s' % (categories[i], (', ' + series[j].get('name', '')) if (k > 1 and j >= 0) else '', t), None))
    if ff is not None:
        cv.place(spec.get('forecast_label', 'Forecast'), [(fx + 5, T + 4, 'start'), (fx - 5, T + 4, 'end'), (fx + 5, T + 16, 'start'), (fx - 5, T + 16, 'end')],
                 11, MUTED, required=False, key='%s: right of the dashed divider' % spec.get('forecast_label', 'Forecast'))
    if cat_mode == 'thin':
        _xlabels(cv, centers, list(categories), H - 8, slot)
    elif cat_mode == 'key':
        for i in range(n):
            cv.text(centers[i], H - B + 16, str(i + 1), 11, MUTED, 'middle')
    else:
        for i, lines in enumerate(cat_lines):
            for li, s in enumerate(lines):
                cv.text(centers[i], H - B + 16 + 13 * li, s, 11, MUTED, 'middle')
    ref_items = []
    for r in refs:
        ref_items.append([Y(r['value']) + 4, 11.5 * 1.2 * len(ref_lines[len(ref_items)])])
    for r, ls, yy in zip(refs, ref_lines, spread(ref_items, 10, H - B, 14)):
        cv.lines(W - R + 8, yy, ls, 11.5, INK, 'start', 600 if r.get('bold') else None)
    if legend_items:
        _legend(cv, legend_items, L, 15, W - R, 'square')
    columns = [spec.get('x_name', '')] + [s.get('name', '') for s in series] + (['Total'] if stacked and k > 1 else [])
    rows = []
    for i in range(n):
        r = [categories[i]] + [pfmt(mat[j][i]) if mat[j][i] is not None else '' for j in range(k)]
        if stacked and k > 1:
            r.append(tfmt(net[i]))
        rows.append(r)
    afmt = formatter(spec.get('fmt'), '{:,.0f}')
    return cv.finish(columns, rows, 'column', note='; '.join('%s: %s' % (r['label'], afmt(r['value'])) for r in refs) or None)


def _choose_value_labels(cands, mode, k, n, size, stacked):
    """Value labels to draw, as asked, thinned until no two touch; returns (chosen, left out). A candidate whose last
    field is True is blocked (it would sit on a bar or a line): it is never drawn, and is left out when it was asked for."""
    if mode == 'none' or mode is False:
        return [], []
    is_blocked = lambda c: len(c) > 6 and c[-1]
    if isinstance(mode, (list, tuple, set)):
        asked = [c for c in cands if c[5] in mode]
        return [c for c in asked if not is_blocked(c)], [c for c in asked if is_blocked(c)]
    pool = cands
    if mode == 'last':
        pool = [c for c in cands if c[4] in (k - 1, -1)]
    elif mode == 'auto' and not stacked and k > 2:
        pool = [c for c in cands if c[4] == k - 1]
    asked = cands if mode == 'all' else pool
    pool = [c for c in pool if not is_blocked(c)]

    def clear(cs):
        boxes = [text_box(c[0], c[1], c[2], size, 'middle', 600) for c in cs]
        return not any(_overlap(boxes[a], boxes[b], 1.0) for a in range(len(boxes)) for b in range(a + 1, len(boxes)))

    def rest(chosen):
        ids = set(id(c) for c in chosen)
        return [c for c in asked if id(c) not in ids]
    if clear(pool):
        return pool, rest(pool)
    if not stacked and k > 1:
        last = [c for c in pool if c[4] == k - 1]
        if clear(last):
            return last, rest(last)
        pool2 = last
    else:
        pool2 = pool
    for step in (2, 3, 4, 5, 6, 8, 10):
        thin = [c for c in pool2 if c[5] % step == (n - 1) % step or c[3]]
        if clear(thin):
            return thin, rest(thin)
    return [], rest([])


# ---------------------------------------------------------------- horizontal bars
@_redrawable
def hbar_chart(rows, spec=None):
    """Horizontal bars, one row per item, with the value at the end of each bar.

    rows: [{'label', 'value', 'highlight', 'muted', 'bold', 'role' or 'color', 'text'}]
    spec: fmt, tip_fmt, sort ('desc', 'asc' or None), x_max (widened with a note when below the data),
          ref {'value', 'label'}, left (label column width, else measured), width (640),
          row_height (28), bar (17).
    """
    spec = dict(spec or {})
    if not rows:
        raise ChartError('a bar chart needs rows')
    rows = [dict(r, value=_num(r.get('value'), 'row %r' % r.get('label'), False), label='' if r.get('label') is None else str(r['label'])) for r in rows]
    if spec.get('sort') == 'desc':
        rows.sort(key=lambda r: -r['value'])
    elif spec.get('sort') == 'asc':
        rows.sort(key=lambda r: r['value'])
    W, rowh, bar = spec.get('width', 640), spec.get('row_height', 28), spec.get('bar', 17)
    fmt = _legible(formatter(spec.get('fmt'), '{:,.0f}'), [r['value'] for r in rows])
    pfmt = formatter(spec.get('tip_fmt')) if spec.get('tip_fmt') else fmt
    texts = [r.get('text') or fmt(r['value']) for r in rows]
    tips = [(t if pfmt(r['value']) == t else '%s (%s)' % (t, pfmt(r['value']))) for r, t in zip(rows, texts)]
    bold = [bool(r.get('bold', r.get('highlight'))) for r in rows]
    left = spec.get('left') or min(max(text_width(r['label'], 12, 600 if b else None) for r, b in zip(rows, bold)) + 22, 0.45 * W)
    lab_lines = [wrap_hard(r['label'], left - 16, 12, 600 if b else None) for r, b in zip(rows, bold)]
    heights = [max(rowh, 15 * len(ls) + 8) for ls in lab_lines]
    ref = spec.get('ref')
    if ref:
        ref = dict(ref, value=_num(ref.get('value'), 'reference line', False))
    cv = _Canvas(W, 1, spec.get('label', ''))
    vmin = min([0.0] + [r['value'] for r in rows] + ([ref['value']] if ref else []))
    need = max([0.0] + [r['value'] for r in rows] + ([ref['value']] if ref else []))
    vmax = spec.get('x_max')
    if vmax is not None and vmax < need - 1e-9 * (abs(need) or 1):
        cv.notes.append('x_max %s would cut off the highest value, %s; the scale ends at it' % (_n(float(vmax)), _n(need)))
        vmax = None
    vmax = need if vmax is None else float(vmax)
    if vmax <= vmin:
        vmax = vmin + 1.0
    negw = max([text_width(t, 12, 600) + 10 for r, t in zip(rows, texts) if r['value'] < 0] or [0])
    plot0 = left + negw
    # The plot ends where the widest value label still fits on the canvas.
    P = W - plot0 - 4
    for r, t, b in zip(rows, texts, bold):
        if r['value'] >= 0:
            frac = (r['value'] - vmin) / float(vmax - vmin)
            P = min(P, (W - 4 - plot0 - 8 - text_width(t, 12, 600 if b else None)) / max(frac, 1e-9))
    if P < 20:
        raise ChartError('the bar values leave no room for the bars at width %s' % _n(float(W)))
    X = lambda v: plot0 + (v - vmin) * P / float(vmax - vmin)
    # The reference label sits above the plot on the wider side of its line, wrapped to fit there.
    ref_lines = wrap_hard(ref['label'], max(X(ref['value']) - 10, W - X(ref['value']) - 10, 20), 12, 600) if ref and ref.get('label') else []
    T = 6 + (16 + 15 * (len(ref_lines) - 1) if ref_lines else 0)
    H = T + sum(heights) + 8
    cv.h = float(H)
    if vmin < 0:
        cv.line(X(0), T - 2, X(0), H - 6, ZERO)
    y = T
    for r, t, tip, b, ls, hh in zip(rows, texts, tips, bold, lab_lines, heights):
        yy = y + (hh - bar) / 2.0
        col = r.get('color') or ROLES.get(r.get('role') or '') or (BLUE if r.get('highlight') else GREY)
        if r['value'] != 0:
            cv.hbar(X(0), X(r['value']), yy, bar, col, '%s: %s' % (r['label'], tip), 0.45 if r.get('muted') else None)
        own = cv.obstacles[-1] if r['value'] != 0 else None
        ly = yy + bar / 2.0 + 4 - (len(ls) - 1) * 7.5
        cv.lines(left - 10, ly, ls, 12, INK, 'end', 600 if b else None, 15)
        if r['value'] >= 0:
            _bar_value(cv, X(r['value']) + 2, X(0), yy + bar / 2.0 + 4, t, 12, 600 if b else None, X(ref['value']) if ref else None, own)
        else:
            cv.text(X(r['value']) - 8, yy + bar / 2.0 + 4, t, 12, INK, 'end', 600 if b else None)
        y += hh
    if ref:
        cv.line(X(ref['value']), T - 10 if ref.get('label') else T - 2, X(ref['value']), H - 6, INK, 1.5)
        cv.rules.append((X(ref['value']) - 0.75, T - 10, X(ref['value']) + 0.75, H - 6))
        if ref.get('label'):
            cv.place(ref_lines, [(X(ref['value']) - 6, T - 6 - 15 * (len(ref_lines) - 1), 'end'), (X(ref['value']) + 6, T - 6 - 15 * (len(ref_lines) - 1), 'start')],
                     12, INK, 600, lh=15)
    columns = ['', spec.get('value_name', 'Value')]
    return cv.finish(columns, [[r['label'], t] for r, t in zip(rows, tips)], 'hbar',
                     note=('%s: %s' % (ref.get('label') or 'Reference', fmt(ref['value']))) if ref else None)


# ---------------------------------------------------------------- horizontal stacked bars and 100% bars
def _total_mismatch(text, fmt, value):
    """For a stack's total text: None when it states the parts' signed sum, or is not a figure in the parts' own unit
    ("5.2% margin; 68% of sales" beside parts in dollars); else what the parts add up to, as the parts' format prints it."""
    t = str(text).strip()
    if label_value(t) is None or len(_LABEL_NUM.findall(t)) != 1:
        return None
    unit = lambda s: re.sub(r'[-+()−\s]', '', _LABEL_NUM.sub('#', s))
    if unit(t) != unit(fmt(value if value else 1.0)):
        return None
    m = _LABEL_NUM.search(t.replace('−', '-'))
    dec = len(m.group(1).split('.')[1]) if '.' in m.group(1) else 0
    if abs(label_value(t) - value) <= 0.5 * 10 ** -dec * (1 + 1e-9) + 1e-9 * abs(value):
        return None
    return fmt(value)


@_redrawable
def stacked_bars(rows, spec=None):
    """Horizontal stacked bars; with spec percent=True each row is scaled to 100.

    rows: [{'label' (may be empty for a single bar), 'parts': [{'name', 'value', 'role' or
            'color', 'text' (label in place of "name value"), 'label': False}], 'total': text}]
    spec: fmt (segment values), tip_fmt, x_max (a shared scale; default the largest row; widened with
          a note when below the data), percent (parts must not be negative), width (640), bar (24),
          label_once (a part's name is printed only the first time it appears; later rows keep its value).
    Positive parts stack to the right of zero and negative parts to the left, as in stacked
    columns. Segment labels go below or above their segment, wherever they are clear; a label
    with no clear place goes to the key under the chart, with its segment's color.
    A row's total prints at the end of its bar, in room kept for it: the bars keep at least a
    third of the canvas, a total too wide for what is left wraps, and totals that still cannot
    fit go to the key. A total that states a figure in the parts' own unit ("$333B" beside parts
    in '${:.0f}B') must be the signed sum of the parts, within half a unit of its last decimal.
    """
    spec = dict(spec or {})
    if not rows:
        raise ChartError('stacked bars need rows')
    W, bar = spec.get('width', 640), spec.get('bar', 24)
    rows = [dict(r, parts=[dict(p, value=_num(p.get('value'), 'part %r of row %r' % (p.get('name'), r.get('label')), False))
                           for p in (r.get('parts') or [])]) for r in rows]
    if any(not r['parts'] for r in rows):
        raise ChartError('each stacked bar needs at least one part')
    if spec.get('percent'):
        if any(p['value'] < 0 for r in rows for p in r['parts']):
            raise ChartError('a 100% bar cannot show a negative part; use stacked bars without percent, which draw it left of zero')
        for r in rows:
            tot = sum(p['value'] for p in r['parts'])
            for p in r['parts']:
                p['value'] = 100.0 * p['value'] / tot if tot else 0.0
    fmt = _legible(formatter(spec.get('fmt'), '{:,.0f}'), [p['value'] for r in rows for p in r['parts']])
    pfmt = formatter(spec.get('tip_fmt')) if spec.get('tip_fmt') else fmt
    for r in rows:
        if r.get('total'):
            wrong = _total_mismatch(r['total'], fmt, sum(p['value'] for p in r['parts']))
            if wrong is not None:
                raise ChartError('stacked bars: the total "%s" of row %r is not the sum of its parts, which add up to %s'
                                 % (r['total'], r.get('label') or '', wrong))
    # One color for each part name across the rows; names without a role or color get one in turn.
    names = list(dict.fromkeys(p.get('name') for r in rows for p in r['parts']))
    proto = {}
    for r in rows:
        for p in r['parts']:
            proto.setdefault(p.get('name'), {'color': p.get('color'), 'role': p.get('role')})
    items = [proto[nm] for nm in names]
    _assign_colors(items, AUTO_COLORS)
    for r in rows:
        for p in r['parts']:
            if not p.get('color') and not ROLES.get(p.get('role') or ''):
                p['color'] = proto[p.get('name')].get('color') or GREY
    has_labels = any(r.get('label') for r in rows)
    left = (min(max(text_width(r.get('label', ''), 12, 600) for r in rows) + 22, 0.4 * W)) if has_labels else 0
    # Row labels wrap in their column (a word wider than the column is broken), and rows grow to hold them.
    lab_lines = [wrap_hard(r['label'], left - 14, 12, 600) if r.get('label') else [] for r in rows]
    nlab = max([len(ls) for ls in lab_lines] + [1])
    pos = [sum(p['value'] for p in r['parts'] if p['value'] > 0) for r in rows]
    neg = [sum(p['value'] for p in r['parts'] if p['value'] < 0) for r in rows]
    cv = _Canvas(W, 1, spec.get('label', ''))
    lo = min([0.0] + neg)
    hi = spec.get('x_max')
    if hi is not None and hi < max(pos + [0.0]) - 1e-9 * (max(pos + [0.0]) or 1):
        cv.notes.append('x_max %s would cut off the longest bar, %s; the scale ends at it' % (_n(float(hi)), _n(max(pos))))
        hi = None
    hi = max(pos + [0.0]) if hi is None else float(hi)
    if hi <= lo:
        hi = lo + 1.0
    # Room for the totals at the bars' ends: the plot keeps at least a third of the canvas (90 units at the least). A total
    # wider than the room left wraps, in up to three lines; totals that still do not fit go to the key, one entry a row.
    totals = [str(r['total']) if r.get('total') else '' for r in rows]
    p_min = max(90.0, W / 3.0)
    tot_lines = [[t] if t else [] for t in totals]
    widest = max([text_width(t, 12, 600) for t in totals if t] or [0])
    if widest and widest + 10 > W - left - p_min:
        room = W - left - p_min - 10
        tot_lines = [wrap_hard(t, room, 12, 600) if t else [] for t in totals] if room >= 40 else None
        if tot_lines is None or max(len(ls) for ls in tot_lines) > 3:
            for r, t in zip(rows, totals):
                if t:
                    cv.key.append((None, ('%s, total: %s' % (r['label'], t)) if r.get('label') else 'Total: %s' % t, None))
            tot_lines = [[] for _ in rows]
    ntot = max([len(ls) for ls in tot_lines] + [1])
    tot_w = max([max(text_width(ln, 12, 600) for ln in ls) + 10 for ls in tot_lines if ls] or [0])
    R = tot_w + 2
    if W - left - R < 40:
        raise ChartError('stacked bars: the row labels and totals leave no room for the bars at width %s' % _n(float(W)))
    X = lambda v: left + (v - lo) * (W - left - R) / float(hi - lo)
    lane = 17
    # Lanes above and below each bar hold the segment labels; the canvas is cropped to what is used.
    nl = 2 + max(len(r['parts']) for r in rows) // 4
    rowh = max(nl * lane + bar + nl * lane + 6, 15 * nlab + 8, 15 * ntot + 8)
    pad = max(0.0, 7.5 * (max(nlab, ntot) - 1) + ASCENT * 12 + 2 - (nl * lane + bar / 2.0 + 4))   # room above the first row's label
    H = pad + rowh * len(rows) + 6
    cv.h = float(H)
    if lo < 0:
        cv.line(X(0), pad + nl * lane - 4, X(0), pad + nl * lane + (len(rows) - 1) * rowh + bar + 4, ZERO)
    seen = set()
    pending = []
    for i, r in enumerate(rows):
        yy = pad + nl * lane + i * rowh
        if r.get('label'):
            cv.lines(left - 10, yy + bar / 2.0 + 4 - 7.5 * (len(lab_lines[i]) - 1), lab_lines[i], 12, INK, 'end', 600, 15)
        run_p, run_n = 0.0, 0.0
        for p in r['parts']:
            v = p['value']
            if v >= 0:
                x0, x1 = X(run_p), X(run_p + v)
                run_p += v
                draw = (x0, max(x1 - x0 - 2, 1.5))
            else:
                x0, x1 = X(run_n + v), X(run_n)
                run_n += v
                draw = (x0 + 2 if x1 - x0 > 3.5 else x0, max(x1 - x0 - 2, 1.5))
            col = color_of(p, GREY)
            if v != 0:
                cv.rect(draw[0], yy, draw[1], bar, col, '%s: %s' % (p.get('name'), pfmt(v)), rx=3)
            if p.get('label', True):
                if p.get('text'):
                    text = p['text']
                elif spec.get('label_once') and p.get('name') in seen:
                    text = fmt(v)                    # the name was given above; the value is this row's own
                else:
                    text = '%s %s' % (p.get('name'), fmt(v))
                pending.append((text, x0, x1, yy, p.get('bold', False), col))
            seen.add(p.get('name'))
        if tot_lines[i]:
            cv.lines(X(run_p) + 6, yy + bar / 2.0 + 4 - 7.5 * (len(tot_lines[i]) - 1), tot_lines[i], 12, INK, 'start', 600, 15)
    # Larger segments are labelled first, so they get the lane next to the bar.
    pending.sort(key=lambda q: -(q[2] - q[1]))
    for text, x0, x1, yy, b, col in pending:
        mid = (x0 + x1) / 2.0
        cands = []
        for k in range(nl):
            for ly in (yy + bar + 14 + k * lane, yy - 6 - k * lane):
                cands += [(mid, ly, 'middle'), (x0, ly, 'start'), (x1 - 2, ly, 'end')]
        cv.place(text, cands, 12, INK, 600 if b else None, required=False, key_color=col)
    # Crop: shift everything up so the top lanes that hold nothing are dropped.
    top_used = min([b[1] for b in cv.boxes] + [pad + nl * lane])
    shift = max(top_used - 4, 0)
    if shift:
        cv.shift(-shift)
    columns = [''] + [str(nm) for nm in names]
    data = []
    for r in rows:
        vals = {p.get('name'): pfmt(p['value']) for p in r['parts']}
        data.append([r.get('label') or 'Total'] + [vals.get(c, '') for c in names])
    return cv.finish(columns, data, 'stacked', crop=True)


# ---------------------------------------------------------------- waterfall
def _unsigned_format(spec):
    """The level format that goes with a change format: no plus sign on a positive level."""
    if spec is None or callable(spec) and not isinstance(spec, (str, dict)):
        return spec
    sd = _spec_dict(spec, {'fmt': '{:,.1f}', 'sign': 'parens'})
    if sd.get('sign') == 'parens':
        sd['sign'] = 'neg_parens'
    elif sd.get('sign') == 'plus':
        sd.pop('sign')
    parts, fspec = _field(sd['fmt'])
    sd['fmt'] = _rebuild(parts, _unsigned_spec(fspec))
    return sd


@_redrawable
def waterfall(items, spec=None):
    """A bridge drawn as horizontal bars: totals from zero, changes from the running total.

    items: [{'label', 'value', 'kind': 'total' | 'delta' | 'gap' | 'reset', 'text': label override}]
           A 'total' must equal the running sum of what comes before it (within `tolerance`);
           a 'reset' is a level that need not ('reset' draws as a total).
    spec: fmt (changes, e.g. 'bp_signed' or 'usdB1_signed'), total_fmt (totals; by default the
          change format without its plus sign when the bridge starts from a level, and the change
          format itself when it starts with a change, so a net change keeps its sign), tip_fmt,
          x_min, x_max (widened with a note when they would cut off a bar or zero), tolerance
          (default half a unit of the last decimal the total format prints, for each step),
          width (640), colors by kind ({'increase', 'decrease', 'total', 'gap'}), row_height (30), bar (18).
    """
    spec = dict(spec or {})
    if not items:
        raise ChartError('a waterfall needs items')
    items = [dict(it, value=_num(it.get('value'), 'item %r' % it.get('label'), False), label='' if it.get('label') is None else str(it['label']))
             for it in items]
    for it in items:
        if it.get('kind', 'delta') not in ('total', 'delta', 'gap', 'reset'):
            raise ChartError("item %r: kind must be 'total', 'delta', 'gap' or 'reset'" % it['label'])
    W, rowh, bar = spec.get('width', 640), spec.get('row_height', 30), spec.get('bar', 18)
    fspec = spec.get('fmt') or {'fmt': '{:,.1f}', 'sign': 'parens'}
    fmt = formatter(fspec)
    is_level = lambda it: it.get('kind', 'delta') in ('total', 'reset')
    if spec.get('total_fmt'):
        tfmt = formatter(spec['total_fmt'])
    else:
        tfmt = formatter(_unsigned_format(fspec)) if is_level(items[0]) else fmt
    pfmt = formatter(spec.get('tip_fmt')) if spec.get('tip_fmt') else fmt
    unit = spec.get('tolerance')
    if unit is None:
        unit = _unit(tfmt)
    colors = dict(increase=BLUE, decrease=ORANGE, total=DARK, gap=ORANGE)
    colors.update(spec.get('colors') or {})
    spans, run, steps = [], 0.0, 0
    for k, it in enumerate(items):
        kind = it.get('kind', 'delta')
        if kind == 'total' and k > 0:
            tol = unit * max(steps, 1) + 1e-9 * max(abs(run), abs(it['value']), 1.0)
            if abs(it['value'] - run) > tol:
                raise ChartError('waterfall: "%s" is %s, but the items before it add up to %s; fix the data, or give the item '
                                 "kind 'reset' if it is a new level that does not follow from the steps" % (it['label'], tfmt(it['value']), tfmt(run)))
        if is_level(it):
            a, b = 0.0, it['value']
            run, steps = it['value'], 0
        else:
            a, b = run, run + it['value']
            run, steps = b, steps + 1
        spans.append((a, b))
    texts = [it.get('text') or (tfmt if is_level(it) else fmt)(it['value']) for it in items]
    strong = [it.get('kind') in ('total', 'gap', 'reset') for it in items]
    cv = _Canvas(W, 1, spec.get('label', ''))
    need_lo = min([0.0] + [min(s) for s in spans])
    need_hi = max([0.0] + [max(s) for s in spans])
    lo, hi = spec.get('x_min'), spec.get('x_max')
    span = (need_hi - need_lo) or 1.0
    if lo is not None and lo > need_lo + 1e-9 * span:
        cv.notes.append('x_min %s would cut off %s; the scale starts there' % (_n(float(lo)), 'zero' if need_lo == 0 else _n(need_lo)))
        lo = None
    if hi is not None and hi < need_hi - 1e-9 * span:
        cv.notes.append('x_max %s would cut off %s; the scale ends there' % (_n(float(hi)), 'zero' if need_hi == 0 else _n(need_hi)))
        hi = None
    lo = need_lo if lo is None else float(lo)
    hi = need_hi if hi is None else float(hi)
    if hi <= lo:
        hi = lo + 1.0
    left = spec.get('left') or min(max(text_width(it['label'], 12, 600 if s else None) for it, s in zip(items, strong)) + 22, 0.45 * W)
    lab_lines = [wrap_hard(it['label'], left - 16, 12, 600 if s else None) for it, s in zip(items, strong)]
    heights = [max(rowh, 15 * len(ls) + 8) for ls in lab_lines]
    P = W - left - 4
    for (a, b), t, s in zip(spans, texts, strong):
        frac = (max(a, b) - lo) / float(hi - lo)
        P = min(P, (W - 4 - left - 7 - text_width(t, 12, 600 if s else None)) / max(frac, 1e-9))
    if P < 20:
        raise ChartError('the waterfall labels leave no room for the bars at width %s' % _n(float(W)))
    X = lambda v: left + (v - lo) * P / float(hi - lo)
    T = 8
    H = T + sum(heights) + 8
    cv.h = float(H)
    cv.line(X(0), T - 2, X(0), H - 6, ZERO)
    y, prev_end = T, None
    for it, (a, b), t, s, ls, hh in zip(items, spans, texts, strong, lab_lines, heights):
        kind = it.get('kind', 'delta')
        yy = y + (hh - bar) / 2.0
        col = colors['total'] if kind in ('total', 'reset') else (colors['gap'] if kind == 'gap' else (colors['increase'] if it['value'] >= 0 else colors['decrease']))
        if kind not in ('total', 'reset') and prev_end is not None:
            cv.line(X(a), yy - (hh - bar) / 2.0 - 1, X(a), yy + 1, '#bdbdbd', 1, '2 2')
        tip = '%s: %s' % (it['label'], (tfmt if is_level(it) else pfmt)(it['value'])) + ('' if is_level(it) else ', reaching %s' % tfmt(b))
        if a != b:
            cv.hbar(X(a), X(b), yy, bar, col, tip)
        cv.lines(left - 10, yy + bar / 2.0 + 4 - (len(ls) - 1) * 7.5, ls, 12, INK, 'end', 600 if s else None, 15)
        cv.text(max(X(a), X(b)) + 7, yy + bar / 2.0 + 4, t, 12, INK, 'start', 600 if s else None)
        prev_end = b
        y += hh
    rows = []
    for it, (a, b), t in zip(items, spans, texts):
        rows.append([it['label'], (tfmt if is_level(it) else pfmt)(it['value']), tfmt(b)])
    return cv.finish(['', spec.get('value_name', 'Value'), 'Running total'], rows, 'waterfall')


# ---------------------------------------------------------------- dot pairs: earlier against latest
@_redrawable
def dot_pair_chart(rows, spec=None):
    """Two values per row joined by a line: an earlier value (hollow) and the latest (filled).

    rows: [{'label', 'start', 'end', 'highlight'}]
    spec: x_min, x_max (widened with a note when they would cut off data), x_step, fmt (axis),
          value_fmt (tooltips and data), change_fmt (right-hand column, e.g. '{:+.1f} pts'; None to omit),
          start_name, end_name (the key), width (640).
    """
    spec = dict(spec or {})
    if not rows:
        raise ChartError('a dot-pair chart needs rows')
    rows = [dict(r, start=_num(r.get('start'), 'row %r start' % r.get('label'), False), end=_num(r.get('end'), 'row %r end' % r.get('label'), False),
                 label='' if r.get('label') is None else str(r['label'])) for r in rows]
    W, rowh = spec.get('width', 640), spec.get('row_height', 30)
    vfmt = formatter(spec['value_fmt']) if spec.get('value_fmt') else formatter(spec.get('fmt'), '{:,.0f}')
    cfmt = formatter(spec['change_fmt']) if spec.get('change_fmt') else None
    vals = [v for r in rows for v in (r['start'], r['end'])]
    cv = _Canvas(W, 1, spec.get('label', ''))
    lo, hi, step, tks, tstep = _value_axis(spec, min(vals), max(vals), cv.notes, keys=('x_min', 'x_max', 'x_step', 'x_ticks'),
                                           fmt_spec=spec.get('fmt'), max_ticks=7, include_zero=True)
    tf = tick_formatter(spec.get('fmt'), tks, tstep)
    bold = [bool(r.get('highlight')) for r in rows]
    left = spec.get('left') or min(max(text_width(r['label'], 12, 600 if b else None) for r, b in zip(rows, bold)) + 24, 0.4 * W)
    ch = [cfmt(r['end'] - r['start']) for r in rows] if cfmt else [''] * len(rows)
    R = max([text_width(c, 12, 600) for c in ch] + [0]) + 26 if cfmt else 16
    R = max(R, text_width(tf(tks[-1]), 11) / 2.0 + 4)
    sn, en = spec.get('start_name', 'Earlier'), spec.get('end_name', 'Latest')
    # The key: a hollow and a filled dot with their names, side by side when they fit, else one under the other;
    # a name wider than the room is broken over lines.
    kx = left + 6
    room = W - 4 - (kx + 10)
    sn_lines, en_lines = wrap_hard(sn, room, 12), wrap_hard(en, room, 12)
    kx2 = kx + 10 + max(text_width(ln, 12) for ln in sn_lines) + 22
    if len(sn_lines) > 1 or kx2 + 10 + max(text_width(ln, 12) for ln in en_lines) > W - 4:
        kx2, ky2 = kx, 14 + 15 * len(sn_lines)
    else:
        ky2 = 14
    T = 26 + (ky2 - 14) + 15 * (len(en_lines) - 1)
    nl = max(len(wrap_hard(r['label'], left - 18, 12, 600 if b else None)) for r, b in zip(rows, bold))
    rowh = max(rowh, 15 * nl + 6)
    H = T + rowh * len(rows) + 26
    cv.h = float(H)
    X = lambda v: left + (v - lo) * (W - left - R) / float(hi - lo)
    for g in tks:
        cv.line(X(g), T - 6, X(g), H - 22)
    # Tick labels are thinned, keeping the last, when they would touch (a phone), and kept on the canvas.
    _xlabels(cv, [X(g) for g in tks], [tf(g) for g in tks], H - 6, 9999)
    cv.add('<circle cx="%.1f" cy="10" r="4.5" fill="#fff" stroke="%s" stroke-width="2"/>' % (kx, DARK))
    cv.lines(kx + 10, 14, sn_lines, 12, lh=15)
    cv.add('<circle cx="%.1f" cy="%.1f" r="5" fill="%s"/>' % (kx2, ky2 - 4, DARK))
    cv.lines(kx2 + 10, ky2, en_lines, 12, lh=15)
    lab_lines = [wrap_hard(r['label'], left - 18, 12, 600 if b else None) for r, b in zip(rows, bold)]
    for i, (r, b, c) in enumerate(zip(rows, bold, ch)):
        yy = T + i * rowh + rowh / 2.0
        col = BLUE if b else DARK
        cv.line(X(r['start']), yy, X(r['end']), yy, col, 2)
        cv.add('<circle cx="%.1f" cy="%.1f" r="4.5" fill="#fff" stroke="%s" stroke-width="2"><title>%s, %s: %s</title></circle>' % (X(r['start']), yy, col, _esc(r['label']), _esc(sn.lower()), _esc(vfmt(r['start']))))
        cv.add('<circle cx="%.1f" cy="%.1f" r="5.5" fill="%s" stroke="#fff" stroke-width="1.5"><title>%s, %s: %s</title></circle>' % (X(r['end']), yy, col, _esc(r['label']), _esc(en.lower()), _esc(vfmt(r['end']))))
        cv.obstacles += [(X(r['start']) - 4.5, yy - 4.5, X(r['start']) + 4.5, yy + 4.5), (X(r['end']) - 5.5, yy - 5.5, X(r['end']) + 5.5, yy + 5.5)]
        ls = lab_lines[i]
        cv.lines(left - 12, yy + 4 - (len(ls) - 1) * 7.5, ls, 12, INK, 'end', 600 if b else None, 15)
        if cfmt:
            cv.text(W - R + 14, yy + 4, c, 12, INK, 'start', 600 if b else None)
    columns = ['', sn, en] + (['Change'] if cfmt else [])
    return cv.finish(columns, [[r['label'], vfmt(r['start']), vfmt(r['end'])] + ([c] if cfmt else []) for r, c in zip(rows, ch)], 'dotpair')


# ---------------------------------------------------------------- scatter with labelled points
@_redrawable
def scatter(points, spec=None):
    """Labelled points on two value axes (one quantity each; never two scales for one quantity).

    points: [{'label', 'x', 'y', 'highlight', 'size', 'color', 'text' (label override), 'tip'}]
    spec: x_min, x_max, x_step, x_ticks, x_fmt, x_title; y_min, y_max, y_step, y_ticks, y_fmt, y_title
          (limits are widened with a note when they would cut off a point);
          curves [{'points': [(x, y)], 'label', 'label_x'}] (dashed reference curves),
          paths [{'points': [(x, y)], 'color', 'width'}] (a line joining points, e.g. a
          company's move over time), width (640), height (320).
    A name with no clear place beside its point is replaced by a number there, and the key
    under the chart gives the name and both values.
    """
    spec = dict(spec or {})
    if not points:
        raise ChartError('a scatter needs points')
    points = [dict(p, x=_num(p.get('x'), 'point %r x' % p.get('label'), False), y=_num(p.get('y'), 'point %r y' % p.get('label'), False)) for p in points]
    W, H = spec.get('width', 640), spec.get('height', 320)
    paths = [dict(pth, points=[(_num(a, 'path point x', False), _num(b, 'path point y', False)) for a, b in pth.get('points') or []])
             for pth in spec.get('paths') or []]
    spec['curves'] = [dict(c, points=[(_num(a, 'curve point x', False), _num(b, 'curve point y', False)) for a, b in c.get('points') or []])
                      for c in spec.get('curves') or []]
    spots = ['right', 'left', 'above', 'below', 'upper-right', 'lower-right', 'upper-left', 'lower-left']
    for p in points:
        if p.get('label_pos') and p['label_pos'] not in spots:
            raise ChartError('point %r: label_pos must be one of %s, not %r' % (p.get('label'), ', '.join(spots), p['label_pos']))
    # Paths are part of the data, so the axes cover them; reference curves are clipped to the axes instead.
    xs = [p['x'] for p in points] + [a for pth in paths for a, _ in pth['points']]
    ys = [p['y'] for p in points] + [b for pth in paths for _, b in pth['points']]
    cv = _Canvas(W, H, spec.get('label', ''))
    xlo, xhi, xstep, xtk, xts = _value_axis(spec, min(xs), max(xs), cv.notes, keys=('x_min', 'x_max', 'x_step', 'x_ticks'),
                                            fmt_spec=spec.get('x_fmt'), include_zero=False)
    ylo, yhi, ystep, ytk, yts = _value_axis(spec, min(ys), max(ys), cv.notes, keys=('y_min', 'y_max', 'y_step', 'y_ticks'),
                                            fmt_spec=spec.get('y_fmt'), include_zero=spec.get('y_include_zero', True))
    xtf, ytf = tick_formatter(spec.get('x_fmt'), xtk, xts), tick_formatter(spec.get('y_fmt'), ytk, yts)
    # A point's values (key, tooltip, data table) carry at least the decimals its axis needed to state its ticks.
    xf = _as_precise(formatter(spec.get('x_fmt'), '{:,.0f}'), xtf)
    yf = _as_precise(formatter(spec.get('y_fmt'), '{:,.0f}'), ytf)
    ytxt = [ytf(t) for t in ytk]
    L = spec.get('left') or max(36.0, max(text_width(t, 11) for t in ytxt) + 12)
    cv.plot_left = L
    R = spec.get('right', 20)
    yt_lines = wrap_hard(spec['y_title'], W - 4 - max(L - 36, 2), 11) if spec.get('y_title') else []
    xt_lines = wrap_hard(spec['x_title'], W - 8, 11) if spec.get('x_title') else []
    T = (28 + 13 * (len(yt_lines) - 1)) if yt_lines else 14
    B = (44 + 13 * (len(xt_lines) - 1)) if xt_lines else 28
    X = lambda v: L + (v - xlo) * (W - L - R) / float(xhi - xlo)
    Y = lambda v: T + (yhi - v) * (H - T - B) / float(yhi - ylo)
    for t, s in zip(ytk, ytxt):
        cv.line(L, Y(t), W - R, Y(t))
        cv.text(L - 6, Y(t) + 4, s, 11, MUTED, 'end')
    _xlabels(cv, [X(t) for t in xtk], [xtf(t) for t in xtk], H - B + 20, 9999)
    if xt_lines:
        half = max(text_width(ln, 11) for ln in xt_lines) / 2.0
        cv.lines(min(max((L + W - R) / 2.0, half + 2), W - 2 - half), H - 6 - 13 * (len(xt_lines) - 1), xt_lines, 11, MUTED, 'middle', lh=13)
    if yt_lines:
        cv.lines(max(L - 36, 2), 12, yt_lines, 11, MUTED, lh=13)
    for c in spec.get('curves') or []:
        pts = [(X(a), Y(b)) for a, b in c['points'] if xlo <= a <= xhi and ylo <= b <= yhi]
        cv.poly(pts, '#c9caca', 1, '4 4')
    for pth in paths:
        cv.poly([(X(a), Y(b)) for a, b in pth['points']], pth.get('color', BLUE), pth.get('width', 1.5))
    order = sorted(range(len(points)), key=lambda i: not points[i].get('highlight'))
    for i in order:
        p = points[i]
        col = p.get('color') or (BLUE if p.get('highlight') else DARK)
        r = p.get('size', 6.5 if p.get('highlight') else 5.5)
        cv.dot(X(p['x']), Y(p['y']), col, r, p.get('tip') or '%s: %s, %s' % (p.get('label'), xf(p['x']), yf(p['y'])))
    for c in spec.get('curves') or []:
        if c.get('label'):
            # Beside the curve at label_x if clear there, else at the next clear spot along it, above or below.
            lx = c.get('label_x', (xlo + xhi) / 2.0)
            inside = [q for q in c['points'] if xlo <= q[0] <= xhi and ylo <= q[1] <= yhi] or c['points']
            cands = []
            for q in sorted(inside, key=lambda q: abs(q[0] - lx)):
                cands += [(X(q[0]), Y(q[1]) - 5, 'middle'), (X(q[0]), Y(q[1]) + 13, 'middle'), (X(q[0]) + 4, Y(q[1]) - 5, 'start'),
                          (X(q[0]) - 4, Y(q[1]) + 13, 'end')]
            near = min(inside, key=lambda q: abs(q[0] - lx))
            cv.place(c['label'], cands, 10.5, MUTED, required=False, key='Dashed curve: %s' % c['label'], number_at=(X(near[0]), Y(near[1]), 1))
    unplaced = []
    for i in order:
        p = points[i]
        if p.get('label') is None or p.get('show_label') is False:
            continue
        px, py = X(p['x']), Y(p['y'])
        r = p.get('size', 6.5 if p.get('highlight') else 5.5)
        text, weight = str(p.get('text') or p['label']), 600 if p.get('highlight') else None
        placed = None
        # Rings of candidate spots, nearest first; a label set further out gets a hairline back to its point.
        for ring, d in enumerate((r + 4, 2.4 * r + 12, 4 * r + 24)):
            cands = [(px + d, py + 4, 'start'), (px - d, py + 4, 'end'), (px, py - d - 2, 'middle'), (px, py + d + 10, 'middle'),
                     (px + d - 2, py - d, 'start'), (px + d - 2, py + d + 8, 'start'), (px - d + 2, py - d, 'end'), (px - d + 2, py + d + 8, 'end')]
            if ring == 0 and p.get('label_pos'):
                cands = [cands[spots.index(p['label_pos'])]] + cands
            for c in cands:
                box = text_box(c[0], c[1], text, 12, c[2], weight)
                if cv.score(box) == 0 and (ring == 0 or _leader_clear(cv, px, py, box)):
                    placed = (c, ring, box)
                    break
            if placed:
                break
        if placed is None:
            unplaced.append((p, text, px, py, r))
            continue
        (x0, y0, anchor), ring, box = placed
        if ring:
            tx_, ty_ = _leader_end(px, py, box)
            cv.line(px, py, tx_, ty_, '#bdbdbd', 0.75)
        cv.text(x0, y0, text, 12, INK, anchor, weight)
    k0 = sum(1 for m, _, _ in cv.key if isinstance(m, int))
    for k, (p, text, px, py, r) in enumerate(unplaced, k0 + 1):
        cv.dropped.append(text)
        values = '%s, %s' % (xf(p['x']), yf(p['y']))
        if cv.marker(px, py, r, k):
            cv.key.append((k, '%s (%s)' % (text, values), None))
        else:
            cv.key.append((None, '%s (%s)' % (text, values), None))
    columns = ['', spec.get('x_name', 'x'), spec.get('y_name', 'y')]
    return cv.finish(columns, [[p.get('label'), xf(p['x']), yf(p['y'])] for p in points], 'scatter')


def _leader_end(px, py, box):
    """Where a hairline from a point meets the label set away from it: the nearest point of the box's top or bottom edge."""
    return min(max(px, box[0]), box[2]), (box[3] if box[3] < py else box[1])


def _leader_clear(cv, px, py, box):
    """True when the hairline from a point to a label set away from it would cross no other label."""
    tx, ty = _leader_end(px, py, box)
    seg = (px, py, tx, ty, 0.375)
    return not any(_segment_hits(seg, _core(b)) for b in cv.boxes)


# ---------------------------------------------------------------- small multiples
MINI_W, MINI_H = 240, 150     # three to a printed row: 0.61 pt a unit, so 11.5 units print at 7 pt


@_redrawable
def mini_line(x_labels, series, spec=None):
    """A small line chart (240 x 150): first and last x labels, end labels, optional light gridlines.

    series: [{'name', 'values', 'role' or 'color', 'width', 'dash', 'label': False}]
    spec: y_min, y_max (shared across panels when given; widened with a note when they would cut
          off data), fmt (gridlines), value_fmt (end labels), grid (values for gridlines; those
          outside the range are left out), forecast_from, width (240), height (150).
    A value with no neighbour is drawn as a dot.
    A series may carry xs (one increasing number for each of its values, such as the day a period ends) and x_names (the
    words for each of them): every point is then drawn at its own x, the first and last x labels sit at the smallest and the
    largest x drawn, and series that report different periods share one axis. Without xs the points are evenly spaced
    by position and the first and last labels name the first and last positions.
    """
    spec = dict(spec or {})
    W, H = spec.get('width', MINI_W), spec.get('height', MINI_H)
    if not series:
        raise ChartError('a mini line chart needs values')
    series = [dict(s, values=_values(s.get('values'), s.get('name'))) for s in series]
    has_x = any(s.get('xs') is not None for s in series)
    if has_x:
        for s in series:
            xs = s.get('xs')
            if xs is None or len(xs) != len(s['values']) or any(b <= a for a, b in zip(xs, xs[1:])):
                raise ChartError('series %r needs one increasing x for each value when any series has xs' % (s.get('name'),))
            names = s.get('x_names')
            if names is not None and len(names) != len(xs):
                raise ChartError('series %r needs one x name for each x' % (s.get('name'),))
    _assign_colors(series, LINE_COLORS)
    fmt = formatter(spec.get('fmt'), '{:,.0f}')
    vals = [v for s in series for v in s['values'] if v is not None]
    if not vals:
        raise ChartError('a mini line chart needs values')
    vfmt = _legible(formatter(spec['value_fmt']) if spec.get('value_fmt') else fmt, vals)
    cv = _Canvas(W, H, spec.get('label', ''))
    lo, hi = spec.get('y_min'), spec.get('y_max')
    dmin, dmax = min(vals), max(vals)
    span = (dmax - dmin) or abs(dmax) or 1.0
    if lo is not None and dmin < lo - 1e-9 * span:
        cv.notes.append('y_min %s would cut off the lowest value, %s; the panel starts at it' % (_n(float(lo)), _n(dmin)))
        lo = dmin
    if hi is not None and dmax > hi + 1e-9 * span:
        cv.notes.append('y_max %s would cut off the highest value, %s; the panel ends at it' % (_n(float(hi)), _n(dmax)))
        hi = dmax
    lo = dmin if lo is None else float(lo)
    hi = dmax if hi is None else float(hi)
    if hi <= lo:
        d = abs(lo) * 0.1 or 1.0
        lo, hi = lo - d, hi + d
    grid = [g for g in (spec.get('grid') or []) if lo - 1e-9 * span <= g <= hi + 1e-9 * span]
    gsize = 11.5
    gf = tick_formatter(spec.get('fmt'), grid) if grid else fmt
    if not spec.get('value_fmt'):
        vfmt = _legible(_as_precise(fmt, gf), vals)          # end labels carry the decimals the gridlines needed
    gl = max([text_width(gf(g), gsize) for g in grid] or [0])
    L = (gl + 8) if grid else 6
    ends = []
    for s in series:
        idx = [i for i, v in enumerate(s['values']) if v is not None]
        if idx and s.get('label', True) is not False and s.get('name'):
            ends.append((s, idx[-1], s.get('end_text') or '%s %s' % (s['name'], vfmt(s['values'][idx[-1]]))))
    size = 12
    widest = max([text_width(t, size, 600) for _, _, t in ends] or [0])
    R = spec.get('right') or min(widest + 12, 0.45 * W)
    # The first and last x labels share the width under the panel; a long one wraps, and the panel's foot grows.
    xl = [x_labels[0] if x_labels else '', x_labels[-1] if (x_labels and len(x_labels) > 1) else '']
    xl_lines = [wrap_hard(t, W / 2.0 - 8, 12) if t else [] for t in xl]
    nxl = max([len(ls) for ls in xl_lines] + [1])
    T, B = 10, 22 + 14 * (nxl - 1)
    npts = max(len(s['values']) for s in series)
    # End labels level with their ends where they fit. When they must be spread apart, a label moved more than END_TOL
    # gets a leader (see line_chart); the leaders' gutter comes out of the label column, never the small plot, so the
    # labels are wrapped again to the narrower room and the panel grows if they need the height.
    H0 = H
    for gutter in (0.0, LEADER_GUTTER):
        if gutter and R - 9 - gutter < 40:
            R = gutter + 9 + 40                    # a narrow column widens instead, so a label keeps 40 units
        end_lines = [wrap_hard(t, R - 9 - gutter, size, 600) for _, _, t in ends]
        need = sum(size * 1.2 * len(ln) for ln in end_lines) + B + size + 4
        H = int(math.ceil(need)) if need > H0 else H0
        Y = lambda v, H=H: T + (hi - v) * (H - T - B) / float(hi - lo)
        want = [[Y(s['values'][i]) + 4, size * 1.2 * len(ln), _approach(s['values'], i, Y)] for (s, i, _), ln in zip(ends, end_lines)]
        end_ys, moved = _end_labels(want, ASCENT * size + 1, H - B - 2, size * 1.2) if ends else ([], False)
        if not moved:
            break
    cv.h = float(H)
    if has_x:
        drawn = [float(x) for s in series for x, v in zip(s['xs'], s['values']) if v is not None]
        x0, x1 = min(drawn), max(drawn)
        X = lambda i, s=None: L + (float(s['xs'][i]) - x0) * (W - L - R) / ((x1 - x0) or 1.0)
        right_edge = W - R if x1 > x0 else L
    else:
        X = lambda i, s=None: L + i * (W - L - R) / float(max(npts - 1, 1))
        right_edge = X(npts - 1)
    for g in grid:
        cv.line(L, Y(g), W - R, Y(g))
        cv.text(L - 4, Y(g) + 4, gf(g), gsize, MUTED, 'end')
    cv.line(L, H - B, W - R, H - B, ZERO)
    xy = H - B + 18
    if xl_lines[0]:
        cv.lines(L, xy, xl_lines[0], 12, MUTED, 'start', lh=14)
    if xl_lines[1]:
        # The last label ends at the last point if it can; else it centres on it, reaching into the margin.
        cv.place(xl_lines[1], [(right_edge, xy, 'end'), (right_edge, xy, 'middle'), (right_edge - 6, xy, 'start')], 12, MUTED, lh=14,
                 avoid_obstacles=False)
    ff = spec.get('forecast_from')
    if ff is not None:
        if not (isinstance(ff, int) and 1 <= ff <= npts - 1):
            raise ChartError('forecast_from must be an index from 1 to %d' % (npts - 1))
        fx = (X(ff - 1) + X(ff)) / 2.0
        cv.line(fx, T, fx, H - B, '#bdbdbd', 1, '3 3')
    end_dots = []
    for s in sorted(series, key=lambda s: {GREY: 0, LIGHT: 0, '#c9caca': 0}.get(color_of(s), 1)):
        col, w = color_of(s), s.get('width', 2.5)
        v = s['values']
        run = []
        for i, val in enumerate(v):
            if val is None:
                cv.poly(run, col, w, s.get('dash'))
                run = []
            else:
                run.append((X(i, s), Y(val)))
        cv.poly(run, col, w, s.get('dash'))
        idx = [i for i, val in enumerate(v) if val is not None]
        end_dot = bool(idx) and s.get('dot', True)
        if end_dot:
            end_dots.append((X(idx[-1], s), Y(v[idx[-1]]), col, '%s: %s' % (s.get('name') or 'Value', vfmt(v[idx[-1]]))))
        for i in idx:
            if end_dot and i == idx[-1]:
                continue
            if (i == 0 or v[i - 1] is None) and (i == len(v) - 1 or v[i + 1] is None):
                cv.dot(X(i, s), Y(v[i]), col, 3, '%s: %s' % (s.get('name') or 'Value', vfmt(v[i])))
    _end_dots(cv, end_dots, max_ring=5.5)            # the end labels start 7 units right of the last point
    for (s, i, t), ln, yy, w in zip(ends, end_lines, end_ys, want):
        _draw_end_label(cv, X(i, s) + 7 + gutter, yy, ln, size, 600, X(i, s) + 5.0, Y(s['values'][i]), w[0])
    columns = [''] + [s.get('name') or 'Value' for s in series]
    if has_x:
        at = {}
        for k, s in enumerate(series):
            for i, x in enumerate(s['xs']):
                if s['values'][i] is not None:
                    row = at.setdefault(float(x), [(s.get('x_names') or [_n(float(x))] * len(s['xs']))[i]] + [''] * len(series))
                    row[1 + k] = vfmt(s['values'][i])
        return cv.finish(columns, [at[x] for x in sorted(at)], 'mini-line')
    rows = [[(x_labels[i] if i < len(x_labels) else str(i))] + [vfmt(s['values'][i]) if i < len(s['values']) and s['values'][i] is not None else '' for s in series] for i in range(npts)]
    if len(x_labels) == 2 and npts > 2:
        rows = [r for k, r in enumerate(rows) if k in (0, npts - 1)]
        rows[0][0], rows[-1][0] = x_labels[0], x_labels[-1]
    return cv.finish(columns, rows, 'mini-line')


@_redrawable
def mini_bars(rows, spec=None):
    """A small horizontal bar chart (240 wide; as tall as its rows need) with values at the bar ends and an optional reference line.

    rows: [{'label', 'value', 'role' or 'color'}]; spec: fmt, x_max (widened with a note when
    below the data), ref {'value', 'label'}, width (240), height (150, the least height), row_height (26).
    Bars run from zero: negative values to the left, with their labels on the canvas.
    """
    spec = dict(spec or {})
    if not rows:
        raise ChartError('mini bars need rows')
    rows = [dict(r, value=_num(r.get('value'), 'row %r' % r.get('label'), False), label='' if r.get('label') is None else str(r['label'])) for r in rows]
    W, H0 = spec.get('width', MINI_W), spec.get('height', MINI_H)
    fmt = _legible(formatter(spec.get('fmt'), '{:,.0f}'), [r['value'] for r in rows])
    texts = [fmt(r['value']) for r in rows]
    lsize, vsize = 12, 12
    ref = spec.get('ref')
    if ref:
        ref = dict(ref, value=_num(ref.get('value'), 'reference line', False))
    rowh, bar = spec.get('row_height', 26), 16
    cv = _Canvas(W, 1, spec.get('label', ''))
    widest = max(text_width(r['label'], lsize) for r in rows)
    left = spec.get('left') or min(widest + 10, 0.45 * W)
    longest_word = max([text_width(w, lsize) for r in rows for w in r['label'].split()] or [0])
    left = max(left, min(longest_word + 10, 0.6 * W))
    lab_lines = [wrap_hard(r['label'], left - 8, lsize) for r in rows]
    heights = [max(rowh, 14 * len(ls) + 8) for ls in lab_lines]
    vmin = min([0.0] + [r['value'] for r in rows] + ([ref['value']] if ref else []))
    need = max([0.0] + [r['value'] for r in rows] + ([ref['value']] if ref else []))
    vmax = spec.get('x_max')
    if vmax is not None and vmax < need - 1e-9 * (abs(need) or 1):
        cv.notes.append('x_max %s would cut off the highest value, %s; the scale ends at it' % (_n(float(vmax)), _n(need)))
        vmax = None
    vmax = need if vmax is None else float(vmax)
    if vmax <= vmin:
        vmax = vmin + 1.0
    negw = max([text_width(t, vsize, 600) + 8 for r, t in zip(rows, texts) if r['value'] < 0] or [0])
    plot0 = left + negw
    P = W - plot0 - 4
    for r, t in zip(rows, texts):
        if r['value'] >= 0:
            frac = (r['value'] - vmin) / float(vmax - vmin)
            P = min(P, (W - 3 - plot0 - 6 - text_width(t, vsize, 600)) / max(frac, 1e-9))
    if P < 12:
        raise ChartError('the mini-bar labels leave no room for the bars at width %s' % _n(float(W)))
    X = lambda v: plot0 + (v - vmin) * P / float(vmax - vmin)
    ref_lines = wrap_hard(ref['label'], max(X(ref['value']) - 8, W - X(ref['value']) - 8, 20), 12, 600) if ref and ref.get('label') else []
    top = 10 + (16 + 14 * (len(ref_lines) - 1) if ref_lines else 0)
    H = max(float(H0), top + sum(heights) + 8)
    T = top + max((H - top - 8 - sum(heights)) / 2.0, 0)
    cv.h = H
    rx = X(ref['value']) if ref else None
    if ref:
        cv.line(rx, top - 6, rx, H - 4, INK, 1.5)
        cv.rules.append((rx - 0.75, top - 6, rx + 0.75, H - 4))
    if vmin < 0:
        cv.line(X(0), T - 2, X(0), T + sum(heights) + 2, ZERO)
    y = T
    for r, t, ls, hh in zip(rows, texts, lab_lines, heights):
        yy = y + (hh - bar) / 2.0
        if r['value'] != 0:
            cv.hbar(X(0), X(r['value']), yy, bar, color_of(r, BLUE), '%s: %s' % (r['label'], t))
        own = cv.obstacles[-1] if r['value'] != 0 else None
        cv.lines(left - 6, yy + bar / 2.0 + 4 - (len(ls) - 1) * 7, ls, lsize, INK, 'end', None, 14)
        if r['value'] >= 0:
            _bar_value(cv, X(r['value']) - 1, X(0), yy + bar / 2.0 + 4, t, vsize, 600, rx, own)
        else:
            cv.text(X(r['value']) - 5, yy + bar / 2.0 + 4, t, vsize, INK, 'end', 600)
        y += hh
    if ref and ref.get('label'):
        ry = top - 8 - 14 * (len(ref_lines) - 1)
        cv.place(ref_lines, [(rx - 4, ry, 'end'), (rx + 4, ry, 'start')], 12, INK, 600, lh=14)
    return cv.finish(['', 'Value'], [[r['label'], t] for r, t in zip(rows, texts)], 'mini-bars',
                     note=('%s: %s' % (ref.get('label') or 'Reference', fmt(ref['value']))) if ref else None)


def small_multiples(panels, spec=None):
    """A grid of small charts, each with its title above it (HTML around SVGs, so the grid reflows on a phone).

    panels: [{'title', 'kind': 'line' or 'bars', ...}] where a line panel has x_labels,
            series and spec keys of mini_line, and a bars panel has rows and spec keys of mini_bars.
    spec: columns (3), shared_scale (line panels use one y range: y_min and y_max when given,
          widened with a note when they would cut off a panel's data).
    """
    spec = dict(spec or {})
    if not panels:
        raise ChartError('small multiples need panels')
    cols = spec.get('columns', 3)
    lines = [p for p in panels if p.get('kind', 'line') == 'line']
    notes = []
    if spec.get('shared_scale') and lines:
        allv = [v for p in lines for s in p['series'] for v in _values(s.get('values'), s.get('name')) if v is not None]
        if not allv:
            raise ChartError('small multiples need values')
        lo, hi = spec.get('y_min'), spec.get('y_max')
        if lo is not None and min(allv) < lo:
            notes.append('y_min %s would cut off a panel\'s lowest value, %s; the shared range starts there' % (_n(float(lo)), _n(min(allv))))
            lo = None
        if hi is not None and max(allv) > hi:
            notes.append('y_max %s would cut off a panel\'s highest value, %s; the shared range ends there' % (_n(float(hi)), _n(max(allv))))
            hi = None
        lo = min(allv) if lo is None else lo
        hi = max(allv) if hi is None else hi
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
    for p, c in zip(panels, charts):
        notes += ['%s: %s' % (p.get('title', ''), t) for t in c.notes]
    cells = ''.join('<figure><p class="mt">%s</p>%s</figure>' % (_esc(p.get('title', '')), c) for p, c in zip(panels, charts))
    markup = '<div class="mini" style="--mini-cols:%d">%s</div>' % (cols, cells)
    rows = []
    for p, c in zip(panels, charts):
        for r in c.rows:
            rows.append(['%s: %s' % (p.get('title', ''), r[0])] + list(r[1:]))
    return Chart(markup, kind='html', chart='small-multiples', title=spec.get('label', ''), columns=['', 'Values'], rows=rows,
                 panels=charts, boxes=[], width=0.0, height=max(c.height for c in charts) * math.ceil(len(panels) / float(cols)), uid='',
                 notes=notes, key=[], dropped=[], thinned=[], min_font=min(c.min_font for c in charts),
                 panel_width=max(c.width for c in charts), columns_n=cols)


# ---------------------------------------------------------------- grid of two interacting assumptions
def _mix(c1, c2, t):
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return '#%02x%02x%02x' % tuple(int(round(x + (y - x) * t)) for x, y in zip(a, b))


def heat_grid(row_labels, col_labels, values, spec=None):
    """A table of one value across two assumptions, each cell tinted by its value.

    values: rows of numbers (None or NaN for an empty cell), one row for each row label and one
    value for each column label (any other shape is refused). spec: fmt, corner (heading of the
    row-label column), threshold (cells at or above it are bold, with a stronger tint),
    low and high tint colors, caption, cell_text (rows of text or None, one for each cell: the words an
    empty cell prints, such as "n.r." with the figure it stands for; an empty cell with none stays blank).
    Tints stay light enough for dark text to read.
    """
    spec = dict(spec or {})
    row_labels, col_labels = list(row_labels), list(col_labels)
    values = [list(r) for r in values]
    if len(values) != len(row_labels):
        raise ChartError('a grid has %d rows of values for %d row labels' % (len(values), len(row_labels)))
    for lab, r in zip(row_labels, values):
        if len(r) != len(col_labels):
            raise ChartError('grid row %r has %d values for %d columns' % (lab, len(r), len(col_labels)))
    values = [[_num(v, 'grid cell %r, %r' % (lab, c)) for v, c in zip(r, col_labels)] for lab, r in zip(row_labels, values)]
    fmt = formatter(spec.get('fmt'), '{:,.0f}')
    flat = [v for r in values for v in r if v is not None]
    if not flat:
        raise ChartError('a grid needs values')
    lo, hi = min(flat), max(flat)
    c_lo, c_hi = spec.get('low_color', '#f6f8fb'), spec.get('high_color', '#c7dbf3')
    for c in (c_lo, c_hi):
        if not (isinstance(c, str) and re.match(r'^#[0-9a-fA-F]{6}$', c)):
            raise ChartError('a grid tint must be a #rrggbb color, not %r' % (c,))
    thr = spec.get('threshold')
    words = spec.get('cell_text')
    if words is not None:
        words = [list(r) for r in words]
        if len(words) != len(row_labels) or any(len(r) != len(col_labels) for r in words):
            raise ChartError('cell_text needs one entry for each cell of the grid')
        for lab, r, w in zip(row_labels, values, words):
            if any(t is not None and (not isinstance(t, str) or v is not None) for v, t in zip(r, w)):
                raise ChartError('cell_text is text for an empty cell only (row %r)' % (lab,))
    out = ['<div class="table heat"><table>']
    if spec.get('caption'):
        out.append('<caption class="sr-only">%s</caption>' % _esc(spec['caption']))
    out.append('<thead><tr><th scope="col">%s</th>%s</tr></thead><tbody>' % (_esc(spec.get('corner', '')), ''.join('<th scope="col" class="r">%s</th>' % _esc(c) for c in col_labels)))
    rows = []
    for n, (lab, r) in enumerate(zip(row_labels, values)):
        cells = []
        for j, v in enumerate(r):
            if v is None:
                said = words[n][j] if words is not None else None
                cells.append('<td class="r">%s</td>' % _esc(said or ''))
                continue
            t = 0.0 if hi == lo else (v - lo) / float(hi - lo)
            strong = thr is not None and v >= thr
            bg = _mix(c_lo, c_hi, 0.15 + 0.85 * t) if not strong else '#a9c9ef'
            txt = fmt(v)
            cells.append('<td class="r" style="background:%s">%s</td>' % (bg, ('<strong>%s</strong>' % _esc(txt)) if strong else _esc(txt)))
        out.append('<tr><th scope="row">%s</th>%s</tr>' % (_esc(lab), ''.join(cells)))
        rows.append([lab] + [fmt(v) if v is not None else ((words[n][j] or '') if words is not None else '') for j, v in enumerate(r)])
    out.append('</tbody></table></div>')
    return Chart(''.join(out), kind='html', chart='grid', title=spec.get('caption', ''), columns=[spec.get('corner', '')] + list(col_labels), rows=rows,
                 boxes=[], width=0.0, height=0.0, uid='', notes=[], key=[], dropped=[], thinned=[], min_font=0.0)


__all__ = ['Chart', 'ChartError', 'line_chart', 'column_chart', 'hbar_chart', 'stacked_bars', 'waterfall', 'dot_pair_chart', 'scatter',
           'mini_line', 'mini_bars', 'small_multiples', 'heat_grid', 'formatter', 'nice_scale', 'text_width', 'text_box', 'wrap',
           'spread', 'data_table_html', 'label_value', 'states_exactly', 'tick_formatter', 'ticks',
           'BLUE', 'ORANGE', 'GREY', 'DARK', 'LIGHT', 'INK', 'MUTED', 'AXIS', 'PHONE_WIDTH', 'MINI_W', 'MINI_H']
