"""The exhibit catalog of the research report: every exhibit the house style can show, computed for any company.

``catalog(inputs)`` takes one company's saved valuation run (``valuation.json``,
``assumptions.json``, ``sources.json``), its fifteen-year history
(``history.collect_history``), its peer comparison (``peers.collect_peers``) and,
optionally, fiscal-year-end prices (``fiscal_year_prices``), the qualitative dossier
and the writer's evidence tables, and returns one record per exhibit. A record is
either available or skipped with the reason (no segments, no segment exhibits; a
bank, no enterprise-value exhibits; no rate history, no grid across rates).

Each available record carries

    key        stable name the report body cites as ``Exhibit {key}``
    name       what the exhibit is, for the gallery (the writer writes the takeaway title)
    subtitle   a plain subtitle (units, period, basis)
    source     the source line: who published the figures, and the model sheet
    sheets     the model sheets it draws on (Summary, Inputs, WACC, DCF, Cases, Sensitivity, Historicals, Peers)
    form       'chart', 'table' or 'grid'
    spec       {'primitive': a ``report_charts`` function or 'table', 'args': its arguments}
    data       the exhibit's numbers as a table: {'columns': [...], 'rows': [[...]]}
    facts      what the exhibit establishes, each with a stable id and a claim frame (``FRAME``: the line, whose
               it is, when, on which version of the method), for the writer to cite and for ``compose_title``
    cells      every number shown, with where it sits (row and column) and its trace

Every number is a traced value (``T``): a float that remembers where it came from. A
leaf names its record and path (``{"src": "history", "path": ["annual", "lines",
"revenue", "values", "2026"]}``), a constant is ``{"c": 100}``, arithmetic is
``{"op": "/", "a": [trace, trace]}``, a full recalculation of the valuation is
``{"src": "case", "case": {...}, "path": [...]}`` and a solved margin is
``{"src": "solve", ...}``, proved by recalculating at the solution. ``trace_check``
resolves every trace from the records again, recalculates every case, and checks
each displayed number against it: its value, its exact text (not a substring of the
cell), and its place (the row and column it was built for, the column its builder
named, and, in a row or column labelled with a fiscal year, a figure computed from that
year). Records: ``valuation``, ``assumptions``, ``sources`` (the run), ``history``,
``peers``, ``prices``, ``index_prices``.

Takeaway titles are composed, not written. The interface for the writer (``TITLE_DOC``):

    compose_title(exhibit, {"type": "change", "facts": ["walmart_revenue_change_fy2026"]}) -> Title
    candidate_claims(exhibit) -> [{"claim": {...}, "text": "..."}]   (every claim the exhibit supports)

A claim holds only a claim type, the fact ids it rests on, and optionally a phrasing
``variant`` and a ``precision``; it holds no words. Python writes the whole sentence from
fixed grammar per type (level, change, growth_rate, share, ratio, average, median, total,
effect, compare, gap, values, rank, extreme, range, since, streak, only, requirement,
crossing), naming the line, the company, the period, the version and every qualifier from
the facts' frames, and computing every direction and relation. Each type checks its facts
first (one unit for a comparison, a rank fact for a rank, a stated window and an unbroken
record for a superlative, a period spanned for a change) and refuses with a plain reason.
``Title`` has ok, text, problems, facts, variant. ``bind_title`` is retired: it accepts
only bare placeholders and refuses any word.

Evidence the generic sources do not hold (fee lines, a deal ledger, management's
targets) comes from the writer as an evidence table: ``evidence_exhibit(spec,
inputs)`` validates it (every cell sourced to a run source ``S#`` or a dossier
document ``D#``, every number found in the cited text next to the words of its row's
label and written as its column's kind, derived cells recomputed) and returns a record of
the same form. See ``EVIDENCE_SCHEMA`` and ``EVIDENCE_DOC``.

``write_gallery(catalog, path)`` renders every available exhibit, with its facts and
the skipped list, into one HTML page through ``report_html`` for review. The command
line is ``python -m investmentideas.exhibits gallery RUN_DIR --history H --peers P
[--prices X] --out page.html``. Standard library only.
"""
from __future__ import annotations

import copy
from datetime import date
import decimal
import functools
import html
import json
import math
from pathlib import Path
import re
import statistics
import zlib

from . import report_charts as rc

SCHEMA = 'intrinsicvalue.exhibits/1'
PRICES_SCHEMA = 'intrinsicvalue.exhibits.prices/1'
EVIDENCE_SCHEMA = 'intrinsicvalue.evidence-table/1'
# The model workbook's sheets (workbook.SHEETS): the reported history is "Historicals", since Excel reserves "History".
SHEETS = ('Summary', 'Inputs', 'WACC', 'DCF', 'Cases', 'Sensitivity', 'Historicals', 'Peers')
RECORDS = ('valuation', 'assumptions', 'sources', 'history', 'peers', 'prices', 'index_prices')
REL_TOL = 1e-9
DISPLAY_YEARS = 15     # the fiscal years the Historicals sheet shows; a year held before them only checks records


class ExhibitError(ValueError):
    """An exhibit cannot be built or validated as asked."""


class Skip(Exception):
    """Raised by a builder whose data the company does not have; the message is the reason."""


# ---------------------------------------------------------------- traced numbers
class T(float):
    """A float with its trace. Arithmetic with other T values or plain numbers keeps the trace."""

    __slots__ = ('t',)

    def __new__(cls, value, trace):
        obj = float.__new__(cls, value)
        obj.t = trace
        return obj

    def __reduce__(self):
        return (T, (float(self), self.t))

    def __deepcopy__(self, memo):
        return T(float(self), self.t)

    def _bin(self, op, other, swap=False):
        other = lift(other)
        a, b = (other, self) if swap else (self, other)
        x, y = float(a), float(b)
        if op == '+':
            value = x + y
        elif op == '-':
            value = x - y
        elif op == '*':
            value = x * y
        else:
            value = x / y if y else _zero_division()
        if op in ('+', '*') and isinstance(a.t, dict) and a.t.get('op') == op and len(a.t['a']) < 64:
            return T(value, {'op': op, 'a': a.t['a'] + [b.t]})
        return T(value, {'op': op, 'a': [a.t, b.t]})

    def __add__(self, other):
        if not isinstance(other, T) and other == 0 and not isinstance(other, bool):
            return self
        return self._bin('+', other)

    def __radd__(self, other):
        if not isinstance(other, T) and other == 0 and not isinstance(other, bool):
            return self
        return self._bin('+', other, True)

    def __sub__(self, other):
        return self._bin('-', other)

    def __rsub__(self, other):
        return self._bin('-', other, True)

    def __mul__(self, other):
        return self._bin('*', other)

    def __rmul__(self, other):
        return self._bin('*', other, True)

    def __truediv__(self, other):
        return self._bin('/', other)

    def __rtruediv__(self, other):
        return self._bin('/', other, True)

    def __neg__(self):
        return T(-float(self), {'op': 'neg', 'a': [self.t]})

    def __pos__(self):
        return self

    def __abs__(self):
        return T(abs(float(self)), {'op': 'abs', 'a': [self.t]})

    def __hash__(self):
        return float.__hash__(self)

    def __eq__(self, other):
        return float(self) == float(other) if isinstance(other, (int, float)) else NotImplemented


def _zero_division():
    raise ZeroDivisionError('traced division by zero')


def lift(value):
    """A T for a number: a T stays itself, a plain number becomes a constant."""
    if isinstance(value, T):
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f'not a number: {value!r}')
    return T(float(value), {'c': value})


def leaf(record, path, value):
    return T(float(value), {'src': record, 'path': list(path)})


def _fold(op, values):
    values = [lift(v) for v in values]
    if not values:
        raise ValueError(f'{op} of nothing')
    raw = [float(v) for v in values]
    result = {'min': min, 'max': max, 'avg': lambda xs: sum(xs) / len(xs), 'median': statistics.median}[op](raw)
    return T(result, {'op': op, 'a': [v.t for v in values]})


def tmin(values):
    return _fold('min', values)


def tmax(values):
    return _fold('max', values)


def tavg(values):
    return _fold('avg', values)


def tmedian(values):
    return _fold('median', values)


def tpow(base, exponent):
    base, exponent = lift(base), lift(exponent)
    return T(float(base) ** float(exponent), {'op': 'pow', 'a': [base.t, exponent.t]})


def cagr(start, end, years):
    """Compound growth a year; it needs two positive ends (a loss has no compound rate), so a builder asks first."""
    if float(start) <= 0 or float(end) <= 0:
        raise ExhibitError('a compound growth rate needs two positive ends')
    return tpow(end / start, lift(1.0) / years) - 1


def compoundable(*values):
    """True when every value is a positive number, so a compound rate between them exists."""
    return all(v is not None and float(v) > 0 for v in values)


OPS = {'+': lambda xs: sum(xs), '*': lambda xs: math.prod(xs), '-': lambda xs: xs[0] - xs[1],
       '/': lambda xs: xs[0] / xs[1], 'neg': lambda xs: -xs[0], 'abs': lambda xs: abs(xs[0]),
       'min': min, 'max': max, 'avg': lambda xs: sum(xs) / len(xs), 'median': statistics.median,
       'pow': lambda xs: xs[0] ** xs[1]}


# ---------------------------------------------------------------- record access
def resolve(data, path):
    """Walk ``path`` (keys, list indexes and {"field": value} selectors) through ``data``."""
    node = data
    for step in path:
        if isinstance(step, dict):
            (field, wanted), = step.items()
            matches = [item for item in node if isinstance(item, dict) and item.get(field) == wanted]
            if len(matches) != 1:
                raise KeyError(f'{len(matches)} items with {field} = {wanted!r}')
            node = matches[0]
        elif isinstance(node, list):
            node = node[int(step)]
        else:
            node = node[step]
    return node


class Doc:
    """One input record. ``num`` returns a traced number, or None when the value is missing."""

    def __init__(self, name, data):
        self.name, self.data = name, data

    def raw(self, *path, default=None):
        try:
            return resolve(self.data, path)
        except (KeyError, IndexError, TypeError, ValueError):
            return default

    def column(self, path, column, agg):
        """An aggregate ('median', 'min', 'max', 'avg') of one column of a list of rows, as one traced leaf."""
        rows = self.raw(*path)
        values = [float(row[column]) for row in rows]
        return T(OPS[agg](values), {'src': self.name, 'path': list(path), 'column': column, 'agg': agg})

    def num(self, *path):
        value = self.raw(*path)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return None
        return leaf(self.name, path, value)


# ---------------------------------------------------------------- number formats
# name: (scale applied to the stored value, report_charts format)
FORMATS = {
    'pct0': (100, 'pct0'), 'pct1': (100, 'pct1'), 'pct2': (100, 'pct2'),
    'pct1_signed': (100, {'fmt': '{:.1f}%', 'sign': 'plus'}), 'pct0_signed': (100, {'fmt': '{:.0f}%', 'sign': 'parens'}),
    'pts1': (100, {'fmt': '{:.1f} pts', 'sign': 'plus'}),
    'bp': (1e4, {'fmt': '{:.0f} bp', 'sign': 'plus'}), 'bp_plain': (1e4, '{:.0f} bp'),
    # One sign convention in every table: a negative amount is in parentheses, never a minus sign; liabilities and
    # uses of cash are printed as the positive amounts the filings show.
    'usd0': (1, 'usd0'), 'usd2': (1, 'usd2'), 'usdB0': (1e-9, {'fmt': '${:,.0f}B', 'sign': 'neg_parens'}),
    'usdB1': (1e-9, {'fmt': '${:,.1f}B', 'sign': 'neg_parens'}),
    'usdB1_signed': (1e-9, {'fmt': '${:,.1f}B', 'sign': 'parens'}), 'usdB0_signed': (1e-9, {'fmt': '${:,.0f}B', 'sign': 'parens'}),
    'B1': (1e-9, {'fmt': '{:,.1f}', 'sign': 'neg_parens'}), 'B0': (1e-9, {'fmt': '{:,.0f}', 'sign': 'neg_parens'}),
    'B2': (1e-9, {'fmt': '{:,.2f}', 'sign': 'neg_parens'}), 'B3': (1e-9, {'fmt': '{:,.3f}', 'sign': 'neg_parens'}),
    'B1_neg': (1e-9, {'fmt': '{:,.1f}', 'sign': 'neg_parens'}),
    'x0': (1, 'x0'), 'x1': (1, 'x1'), 'x2': (1, '{:.2f}x'), 'num0': (1, 'int'), 'num1': (1, 'num1'), 'num2': (1, 'num2'),
    'usd_per2': (1, '${:,.2f}'), 'sh_B1': (1e-9, '{:,.1f}B'), 'num3': (1, '{:.3f}'),
    'usd2_signed': (1, {'fmt': '${:,.2f}', 'sign': 'parens'}), 'usd0_signed': (1, {'fmt': '${:,.0f}', 'sign': 'parens'}),
}


def _house_sign(spec):
    """The house sign rule for every printed figure: a negative one is in parentheses, never a minus sign; a change keeps its
    plus sign, and a negative change is in parentheses too."""
    sd = rc._spec_dict(spec, '{:,.0f}')
    sd['sign'] = {None: 'neg_parens', 'plus': 'parens'}.get(sd.get('sign'), sd.get('sign'))
    return sd


# Amounts a table quotes at a scale of its own (an evidence table's $M and $K columns), at the house sign rule.
FORMATS.update({f'usd{word}{places}': (1 / scale, {'fmt': '${:,.%df}%s' % (places, word), 'sign': 'neg_parens'})
                for word, scale in (('K', 1e3), ('M', 1e6), ('T', 1e12), ('', 1.0)) for places in (0, 1)})
FORMATS = {name: (scale, _house_sign(spec)) for name, (scale, spec) in FORMATS.items()}


# One rounding rule for every figure the catalog prints: table cells, chart labels, titles and source lines.
# A value is read as the decimal of its shortest repr and cut to 15 significant digits, the precision Excel
# shows, which also clears the noise of binary arithmetic (0.0725 * 100 is 7.249999999999999 in binary, 7.25
# here); it is scaled in decimal and rounded half away from zero, as the Excel model rounds. The table formats
# (``fmt``), the chart values (``scaled``), the title figures (``figure``) and the tests all go through ``_dec``.
SIGNIFICANT_DIGITS = 15


def _dec(value, scale=1):
    """value * scale as a Decimal: the value's shortest repr, cut to 15 significant digits, scaled in decimal."""
    v = float(value)
    if not math.isfinite(v):
        raise ValueError(f'not a finite number: {v!r}')
    d = decimal.Decimal(repr(v))
    if d:
        d = d.quantize(decimal.Decimal(1).scaleb(d.adjusted() - SIGNIFICANT_DIGITS + 1), rounding=decimal.ROUND_HALF_EVEN)
    if scale != 1:
        d = d * decimal.Decimal(repr(float(scale)))
    return d


def round_half(value, places, scale=1):
    """The one rounding rule: value * scale rounded half away from zero to ``places`` decimals, as a Decimal."""
    return _dec(value, scale).quantize(decimal.Decimal(1).scaleb(-int(places)), rounding=decimal.ROUND_HALF_UP)


def clean(value, scale=1):
    """value * scale as the float of its decimal, which every formatter then rounds as ``round_half`` does."""
    return float(_dec(value, scale))


def scaled(value, scale):
    """A traced value times ``scale``, computed in decimal (for chart values: 0.0725 is drawn and labelled 7.25)."""
    value = lift(value)
    return T(clean(value, scale), {'op': '*', 'a': [value.t, {'c': scale}]})


def digits(value, places, scale=1, comma=True):
    """The printed digits of |value * scale| at ``places`` decimals, by the one rounding rule."""
    r = round_half(abs(float(value)), places, scale)
    return f'{r:,.{int(places)}f}' if comma else f'{r:.{int(places)}f}'


def fmt(value, name):
    scale, spec = FORMATS[name]
    return rc.formatter(spec)(clean(value, scale))


class F:
    """A formatted number in a table cell or label: the text is fmt(value), the value stays traced.

    ``col`` is the column the builder meant the number for (set by ``table_row``); the tracer checks the
    number sits under that column.
    """

    def __init__(self, value, form, bold=False):
        if form not in FORMATS:
            raise ExhibitError(f'unknown format {form}')
        self.value, self.form, self.bold, self.col = lift(value), form, bold, None

    def text(self):
        out = fmt(self.value, self.form)
        return f'**{out}**' if self.bold else out


class Txt:
    """Text with formatted numbers in it: Txt('{} of sales', F(share, 'pct0'))."""

    def __init__(self, template, *parts):
        self.template, self.parts, self.col = template, parts, None

    def text(self):
        return self.template.format(*[part.text() if isinstance(part, (F, Txt)) else str(part) for part in self.parts])


NA = 'n.a.'
NM = 'n.m.'


def table_row(columns, cells):
    """A data-table row from {column name: cell}: each cell lands under the column it names, a column not named is
    blank, and a name that is not a column is an error. The tracer later checks every number is still there."""
    unknown = [name for name in cells if name not in columns]
    if unknown:
        raise ExhibitError(f'no column {unknown[0]!r} in {columns!r}')
    row = []
    for name in columns:
        cell = cells.get(name, '')
        if isinstance(cell, (F, Txt)):
            cell.col = name
        row.append(cell)
    return row


# ---------------------------------------------------------------- facts
UNITS = ('pct', 'usd', 'usd_per_share', 'x', 'bp', 'count', 'index', 'ratio', 'years', 'number')
# What a figure is, for the title composer: a level of a line at a time, a compound growth rate over a window,
# a share of a total, a ratio of two lines, an average or a total over a window, a signed effect of one thing on
# another, or the level the share price requires.
MEASURES = ('level', 'rate', 'share', 'ratio', 'average', 'median', 'total', 'effect', 'requirement', 'count')
# The claim frame: what the composer reads to write a sentence about a fact. Every phrase in it is written by the
# builder, from the records, never by the writer.
#   noun        the line in prose ("operating margin")
#   measure     one of MEASURES (a change fact is its own kind)
#   subject     whose figure it is: the company, a segment, a peer, the index; None for a market rate
#   when        the time phrase ("in FY2026", "from FY2012 to FY2026", "in the latest fiscal year"); at / span
#               hold the same periods for validation
#   conditions  the version of the method or the case ("in the base case", "at November 2026 rates")
#   part, of    for a share: what is the share, and of what ("dividends", "Walmart's operating cash flow")
#   on          for an effect: what it moves ("Walmart's operating margin")
#   caveat      a qualification the sentence must carry ("across 4 changes of segment basis")
#   tense       'past' for what was reported, 'present' for the model and the price
#   delta       the figure is a change of the line (a percent figure is then a number of points); it is told as a
#               change ("rose 25 bp"), never as a level
#   spread      the figure is a difference between two levels of a percent line, in points (a range of error); a level
#   link        'be' when a share reads "is 27% of" rather than "accounts for 27% of"
#   path        for a figure on a path the share price requires (the base case's margins plus an amount that grows evenly):
#               'up', 'down', 'mixed' (the paths it is made from differ in sign) or 'flat', the sign of that amount. The
#               direction word of its time phrase comes from this sign, never from the shape
#   beyond      for a record over the years shown, the latest year held before them at or beyond it, with
#               beyond_value (rule 10: a record is checked against the full record held)
# Every phrase is a closed unit: no comma outside a date in a time phrase or a condition (so a sentence never has
# to close a parenthesis it did not open), no noun ending in a preposition or a comma. ``_check_frame`` holds it.
FRAME = ('noun', 'measure', 'subject', 'when', 'at', 'span', 'conditions', 'part', 'of', 'on', 'caveat', 'tense', 'suffix', 'delta', 'link',
         'items', 'singular', 'spread', 'beyond', 'beyond_value', 'places', 'path')
_PERIOD_LABEL = re.compile(r'^(?:FY)?\d{4}$|^(?:January|February|March|April|May|June|July|August|September|October|November|December) \d{4}$|'
                           r'^(?:Q[1-4]|[12]H|H[12]|9M|6M) (?:FY)?\d{4}$|^(?:(?:Q[1-4]|[12]H|H[12]|9M|6M) )?FY\d{2}$')
_HALF = {'1H': 'the first half of', 'H1': 'the first half of', '2H': 'the second half of', 'H2': 'the second half of',
         '9M': 'the nine months of', '6M': 'the six months of'}


def is_period(label):
    """A fiscal year ("FY2026", "2025", "FY26"), a quarter or half ("Q3 FY2027", "Q3 FY27", "1H FY27") or a month."""
    return bool(label) and bool(_PERIOD_LABEL.match(str(label).strip()))


def period_words(label):
    """A period label in prose: "Q3 FY27" is "Q3 FY2027", "1H FY27" "the first half of FY2027", "FY27" "FY2027"."""
    text = str(label).strip()
    text = re.sub(r'\bFY(\d{2})$', lambda m: f'FY20{m.group(1)}', text)
    m = re.match(r'^(1H|H1|2H|H2|9M|6M) (.+)$', text)
    return f'{_HALF[m.group(1)]} {m.group(2)}' if m else text


_DATE_IN_TEXT = re.compile(r'\b(?:January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}, \d{4}\b')
_NOUN_END = re.compile(r'(?:\b(?:by|of|at|in|to|from|with|than|for|on|and|or|the|a|an|its|our|their)|[,;:])\s*$', re.I)


def _check_frame(fact):
    """A builder's frame must be made of closed phrases; a fault here is the builder's, reported at build time."""
    noun = str(fact.get('noun') or '')
    if _NOUN_END.search(noun):
        raise ExhibitError(f'fact {fact["id"]}: the noun "{noun}" ends in a preposition or a stop; a noun names a line')
    for name in ('noun', 'part', 'of', 'on'):
        text = re.sub(r'\([^()]*\)', '', _DATE_IN_TEXT.sub('', str(fact.get(name) or '')))
        # A comma in a name is a list ("selling, general and administrative expenses"); any other comma opens a
        # parenthesis the sentence would have to close ("long-term debt, including the part due within a year").
        if ',' in text and ' and ' not in text.rsplit(',', 1)[1]:
            raise ExhibitError(f'fact {fact["id"]}: the {name} "{fact.get(name)}" holds a comma that is not a list')
    # A time phrase or a condition is a closed unit; a noun, a part or a total may be a list ("selling, general and
    # administrative expenses"), and a parenthesis closes itself.
    phrases = [fact.get('when')] + list(fact.get('conditions') or ()) + [fact.get(k) for k in ('caveat', 'suffix', 'mark')]
    for phrase in phrases:
        if phrase and ',' in re.sub(r'\([^()]*\)', '', _DATE_IN_TEXT.sub('', str(phrase))):
            raise ExhibitError(f'fact {fact["id"]}: the phrase "{phrase}" holds a comma outside a date; write it as one closed phrase')


def when_phrase(at=None, span=None):
    if span:
        return f'from {span[0]} to {span[1]}'
    if at == 'latest fiscal year':
        return 'in the latest fiscal year'
    return f'in {at}' if at else ''


def _frame(fact, frame, entity, period, window=None):
    """Fill the claim frame from the builder's frame keywords; the defaults read the fact's own fields."""
    unknown = set(frame) - set(FRAME)
    if unknown:
        raise ExhibitError(f'unknown frame keys {sorted(unknown)}')
    fact['noun'] = frame.get('noun') or fact['metric']
    fact['measure'] = frame.get('measure') or ('level' if fact['kind'] == 'level' else fact['kind'])
    if fact['measure'] not in MEASURES + ('change', 'extreme', 'since', 'all', 'only', 'rank', 'crossing'):
        raise ExhibitError(f'unknown measure {fact["measure"]}')
    fact['subject'] = frame['subject'] if 'subject' in frame else entity
    span = frame.get('span', list(window) if window else None)
    at = frame.get('at', period if not span and (is_period(period) or period == 'latest fiscal year') else None)
    fact['at'], fact['span'] = at, (list(span) if span else None)
    fact['when'] = frame['when'] if 'when' in frame else when_phrase(at, span)
    fact['conditions'] = list(frame.get('conditions') or ())
    for key in ('part', 'of', 'on', 'caveat', 'suffix', 'delta', 'link', 'items', 'singular', 'spread', 'beyond', 'path'):
        if frame.get(key):
            fact[key] = frame[key]
    if frame.get('beyond_value') is not None:
        fact['beyond_value'] = lift(frame['beyond_value'])
    if frame.get('places') is not None:
        fact['places'] = int(frame['places'])    # the decimals the exhibit's table prints this figure at, when the table holds it as text
    fact['tense'] = frame.get('tense')
    _check_frame(fact)
    return fact


def level(metric, value, unit, basis, entity=None, period=None, fid=None, window=None, **frame):
    """A number the exhibit shows: a margin, an amount, a multiple. ``window`` (from, to) for a figure over years.

    The legacy ``entity`` and ``period`` keep their labels (the gallery and the tests look facts up by them);
    the composer reads only the claim frame (``FRAME``).
    """
    fact = {'kind': 'level', 'id': fid or _fid(metric, entity, period), 'metric': metric, 'entity': entity,
            'period': period, 'value': lift(value), 'unit': unit, 'basis': basis}
    if window:
        fact['from'], fact['to'] = window
    return _frame(fact, frame, entity, period, window)


def change(metric, start, end, unit, basis, entity=None, start_period=None, end_period=None, fid=None, **frame):
    """A move from one value to another; the direction is computed, never stated."""
    start, end = lift(start), lift(end)
    delta = end - start
    fact = {'kind': 'change', 'id': fid or _fid(metric + ' change', entity, end_period), 'metric': metric,
            'entity': entity, 'from': start_period, 'to': end_period, 'start': start, 'end': end, 'value': delta,
            'unit': unit, 'basis': basis,
            'direction': 'up' if float(delta) > 1e-12 else ('down' if float(delta) < -1e-12 else 'flat')}
    if unit in ('usd', 'usd_per_share', 'count', 'index', 'x', 'pct') and float(start) > 0 and float(end) >= 0:
        fact['pct_change'] = end / start - 1
        fact['multiple'] = end / start
    if 'span' not in frame and is_period(start_period) and is_period(end_period):
        frame = dict(frame, span=[start_period, end_period])
    frame.setdefault('measure', 'change')
    return _frame(fact, frame, entity, None)


def extreme(metric, items, which, unit, basis, among, **frame):
    """The highest or lowest of ``items`` [(entity or period, value)] or [(name, value, conditions)], with the gap to the next one."""
    conds = {item[0]: list(item[2]) for item in items if len(item) > 2 and item[1] is not None}
    items = [(item[0], lift(item[1])) for item in items if item[1] is not None]
    if len(items) < 2:
        return None
    ordered = sorted(items, key=lambda item: float(item[1]), reverse=(which == 'highest'))
    (top, value), (second, runner) = ordered[0], ordered[1]
    fact = {'kind': 'extreme', 'id': _fid(f'{which} {metric}', None, among), 'metric': metric, 'which': which,
            'entity': top, 'value': value, 'runner_up': second, 'runner_up_value': runner,
            'gap': abs(value - runner), 'unit': unit, 'basis': basis, 'among': among, 'count': len(items)}
    if conds:
        fact['leader_conditions'], fact['runner_conditions'] = conds.get(top, []), conds.get(second, [])
    frame.setdefault('measure', 'extreme')
    frame.setdefault('subject', None)
    return _frame(fact, frame, None, None)


def _record_beyond(fact, before):
    """Rule 10: a record over the years shown is checked against the years held before them. The latest earlier year
    at or beyond the record is kept on the fact (``beyond``), and every sentence about the record says so."""
    beats = [(name, v) for name, v in before
             if (float(v) >= float(fact['value']) if fact['which'] == 'highest' else float(v) <= float(fact['value']))]
    if beats:
        fact['beyond'], fact['beyond_value'] = beats[-1][0], lift(beats[-1][1])
    return fact


def series_facts(metric, items, unit, basis, entity, missing=(), before=(), **frame):
    """Rank, "since" and every-year facts for a series [(period label, value)] in order.

    The extremes carry ``missing`` (labels of interior years without a figure), and no rank claim can be
    composed on them. ``before`` holds the years of the record held before the years shown [(label, value)]: a
    record over the years shown names the latest of them at or beyond it. The "since" fact says the latest value is
    the highest (or lowest) since the last earlier period at or beyond it, looking into ``before`` too; every-year
    facts are emitted only for an unbroken record, and only when true.
    """
    items = [(name, lift(v)) for name, v in items if v is not None]
    before = [(name, lift(v)) for name, v in before if v is not None]
    out = []
    if not items:
        return out
    span = [items[0][0], items[-1][0]]
    among = frame.pop('among', 'years')
    frame.setdefault('subject', entity)
    for which in ('highest', 'lowest'):
        fact = extreme(metric, items, which, unit, basis, among, span=span, **frame)
        if fact:
            fact['from'], fact['to'] = span
            if missing:
                fact['missing'] = ', '.join(missing)
            elif before and not frame.get('delta'):
                _record_beyond(fact, before)
            out.append(fact)
    if len(items) >= 3 and not missing:
        (last, value), earlier = items[-1], items[:-1]
        for which, beyond in (('highest', lambda a, b: a >= b), ('lowest', lambda a, b: a <= b)):
            hits = [name for name, v in earlier if beyond(float(v), float(value))]
            since = hits[-1] if hits and hits[-1] != earlier[-1][0] else None
            if not hits and before and not frame.get('delta'):
                held = [name for name, v in before if beyond(float(v), float(value))]
                since = held[-1] if held else None
            if since:
                # The years after ``since`` are all short of the latest value; the one nearest it must print apart from it.
                after = [v for _, v in (list(before) + items)[[name for name, _ in list(before) + items].index(since) + 1:-1]]
                fact = {'kind': 'since', 'id': _fid(f'{which} since', None, metric), 'metric': metric, 'which': which,
                        'entity': last, 'value': value, 'since': since, 'unit': unit, 'basis': basis,
                        'first': items[0][0], 'closest_value': lift(max(after, key=float) if which == 'highest' else min(after, key=float))}
                out.append(_frame(fact, dict(frame, measure='since', at=last, span=span), entity, None))
        steps = [float(items[i][1]) - float(items[i - 1][1]) for i in range(1, len(items))]
        claims = []
        if all(s > 0 for s in steps):
            claims.append('up every year')
        if all(s < 0 for s in steps):
            claims.append('down every year')
        if all(s >= 0 for s in steps) and not all(s > 0 for s in steps):
            claims.append('never down')
        if all(s <= 0 for s in steps) and not all(s < 0 for s in steps):
            claims.append('never up')
        for claim in claims:
            fact = {'kind': 'all', 'id': _fid(claim.replace(' ', '_'), None, metric), 'metric': metric, 'claim': claim,
                    'entity': entity, 'from': span[0], 'to': span[1], 'unit': unit, 'basis': basis}
            out.append(_frame(fact, dict(frame, measure='all', span=span), entity, None))
    return out


def only(metric, entity, predicate, basis, among, count=None, **frame):
    """The one item of ``among`` for which ``predicate`` (words) holds."""
    fact = {'kind': 'only', 'id': _fid(f'only {metric}', entity, among), 'metric': metric, 'entity': entity,
            'predicate': predicate, 'basis': basis, 'among': among, 'count': count}
    return _frame(fact, dict(frame, measure='only'), entity, None)


def rank(metric, items, name, unit, basis, among, **frame):
    """Where ``name`` stands among ``items`` [(name, value)], highest first: its position, the count and the leader."""
    items = [(n, lift(v)) for n, v in items if v is not None]
    if name not in [n for n, _ in items] or len(items) < 3:
        return None
    ordered = sorted(items, key=lambda item: -float(item[1]))
    position = [n for n, _ in ordered].index(name) + 1
    value = dict(items)[name]
    if any(float(v) == float(value) for n, v in items if n != name):
        return None
    fact = {'kind': 'rank', 'id': _fid(f'{name} rank {metric}', None, among), 'metric': metric, 'entity': name,
            'value': value, 'position': position, 'count': len(items), 'leader': ordered[0][0], 'leader_value': ordered[0][1],
            'unit': unit, 'basis': basis, 'among': among,
            'neighbour_values': [ordered[i][1] for i in (position - 2, position) if 0 <= i < len(ordered)]}
    return _frame(fact, dict(frame, measure='rank'), name, None)


def crossing(metric, path, mark, basis, runner_up=None, base_value=None, **frame):
    """The first year a path [(period, value)] reaches ``mark`` (value, words), or None within the path.

    The fact carries what its words assert: the path's maximum (a path that "stays below" the mark must stay below it as
    printed), the value in the year it reaches the mark, and the record's runner-up (``runner_up``: (label, value)), so
    the mark is printed apart from it."""
    value, words = lift(mark[0]), mark[1]
    hit = next(((label, v) for label, v in path if float(v) >= float(value)), None)
    fact = {'kind': 'crossing', 'id': _fid(f'{metric} crosses', None, words), 'metric': metric, 'value': value,
            'mark': words, 'year': hit[0] if hit else None, 'first': path[0][0], 'last': path[-1][0], 'unit': 'pct', 'basis': basis,
            'start_value': path[0][1], 'end_value': path[-1][1], 'path_max': lift(max(float(v) for _, v in path))}
    if hit:
        fact['year_value'] = lift(hit[1])
    if runner_up:
        fact['runner_up'], fact['runner_up_value'] = runner_up[0], lift(runner_up[1])
    if base_value is not None:
        fact['base_value'] = lift(base_value)
    return _frame(fact, dict(frame, measure='crossing'), None, None)


def _fid(metric, entity, period):
    text = ' '.join(str(part) for part in (entity, metric, period) if part)
    return re.sub(r'[^a-z0-9]+', '_', text.lower()).strip('_')


# ---------------------------------------------------------------- the record
_PLACES_FORM = re.compile(r'^(pct|x|sh_B|usdB|B|usd|usd_per)(\d)(?:_signed|_neg)?$')


def _same(value):
    """A value as a key that equal figures share (ten significant digits)."""
    return float(f'{float(value):.10g}')


STEADY_RANGE = 2.0   # a line that swings by more than this many times the change between its ends is not a trend from one end to the other


class Exhibit:
    """One exhibit: available (spec, data, facts, cells) or skipped (reason)."""

    def __init__(self, key, name, *, form='chart', primitive=None, args=None, data=None, subtitle='', source='',
                 sheets=(), units='', facts=(), notes=(), status='available', reason=None, kind='generic',
                 table_spec=None):
        self.key, self.name, self.form, self.primitive = key, name, form, primitive
        self.args, self.data = args or {}, data or {'columns': [], 'rows': []}
        self.subtitle, self.source, self.sheets, self.units = subtitle, source, list(sheets), units
        self.facts = [fact for fact in facts if fact]
        seen = {}
        for fact in self.facts:
            base = fact['id']
            if base in seen:
                seen[base] += 1
                fact['id'] = f'{base}_{seen[base]}'
            else:
                seen[base] = 1
        self.names, self.subject = [], None
        self.notes, self.status, self.reason, self.kind = list(notes), status, reason, kind
        self.table_spec = table_spec or {}
        self.cells = []
        if status == 'available':
            self._finish()

    # Walks args, data and facts: every T becomes a float (or F/Txt its text) and is listed in cells.
    def _finish(self):
        def walk(node, where):
            if isinstance(node, (F, Txt)):
                whole = node.text()
                for index, part in enumerate(node.parts if isinstance(node, Txt) else [node]):
                    if isinstance(part, F):
                        cell = {'where': where, 'part': index, 'value': float(part.value), 'format': part.form,
                                'text': fmt(part.value, part.form), 'trace': part.value.t, 'shown': whole}
                        if isinstance(node, Txt):
                            cell['template'] = node.template
                            cell['parts'] = [p.text() if isinstance(p, (F, Txt)) else str(p) for p in node.parts]
                        if node.col is not None:
                            cell['column'] = node.col
                        self.cells.append(cell)
                    elif isinstance(part, Txt):
                        walk(part, where)
                return whole
            if isinstance(node, T):
                self.cells.append({'where': where, 'value': float(node), 'trace': node.t})
                return float(node)
            if isinstance(node, dict):
                return {k: walk(v, f'{where}.{k}') for k, v in node.items()}
            if isinstance(node, (list, tuple)):
                return [walk(v, f'{where}[{i}]') for i, v in enumerate(node)]
            if isinstance(node, float) and not isinstance(node, bool) and math.isfinite(node) and where.startswith(('args', 'data')):
                # A bare float is allowed only for chart geometry (scale limits), never for data.
                return node
            return node
        self.args = walk(self.args, 'args')
        self.data = walk(self.data, 'data')
        # Where each table number sits: its row's label and its column's header, as built.
        for cell in self.cells:
            m = re.match(r'^data\.rows\[(\d+)\]\[(\d+)\]$', cell['where'])
            if m:
                r, c = int(m.group(1)), int(m.group(2))
                cell['row_label'] = str(self.data['rows'][r][0])
                columns = self.data.get('columns') or []
                cell['column_label'] = str(columns[c]) if c < len(columns) else None
        facts = []
        for index, fact in enumerate(self.facts):
            out = {}
            for k, v in fact.items():
                if isinstance(v, T):
                    self.cells.append({'where': f'facts[{index}].{k}', 'value': float(v), 'trace': v.t})
                    out[k] = float(v)
                else:
                    out[k] = v
            facts.append(out)
        self.facts = facts
        self._mark_steady()
        self._set_table_places()

    def _mark_steady(self):
        """A change between two years of a line the exhibit draws is told as a trend ("rose") only where the line's range between
        them is within ``STEADY_RANGE`` times the change; where it swings by more, the fact carries ``steady`` False and is told as
        a comparison of its two years. The line is the chart's series whose values at the two years are the fact's two figures
        (up to one scale)."""
        labels = [str(x) for x in (self.args or {}).get('x_labels') or []]
        series = [s for s in (self.args or {}).get('series') or [] if isinstance(s, dict)]
        if self.primitive != 'line_chart' or not labels or not series:
            return
        for fact in self.facts:
            if fact.get('kind') != 'change' or fact.get('from') not in labels or fact.get('to') not in labels or fact.get('direction') not in ('up', 'down'):
                continue
            i, j = labels.index(fact['from']), labels.index(fact['to'])
            if j - i < 2:
                continue
            for line in series:
                values = line.get('values') or []
                if len(values) <= j or not all(isinstance(values[k], (int, float)) for k in (i, j)) or not values[i] or not values[j]:
                    continue
                if abs(fact['start'] / values[i] - fact['end'] / values[j]) > 1e-6 * abs(fact['start'] / values[i]):
                    continue
                inner = [v for v in values[i:j + 1] if isinstance(v, (int, float))]
                if max(inner) - min(inner) > STEADY_RANGE * abs(values[j] - values[i]):
                    fact['steady'] = False
                break

    def _set_table_places(self):
        """A figure the exhibit prints with fewer decimals than the house default (a column of 33%, a row of 6x, revenue in
        whole billions, a per-$100 figure shown as a percent) is told in a title at those decimals, and never finer: the fact
        carries ``places``, the decimals its table (or chart label) prints its value at, lowering the default; and
        ``table_places``, the ceiling a writer's explicit precision is clamped to. A table that quotes amounts in billions
        (a "$B" column, with no suffix in the cell) sets ``figure_unit`` 'usdB': the title prints "$0.3B", not "$343M"."""
        shown = {}
        kinds = {'sh_B': 'count', 'B': 'tableB', 'usd': 'usd_per_share', 'usd_per': 'usd_per_share'}
        for cell in self.cells:
            m = _PLACES_FORM.match(cell.get('format') or '')
            if m and isinstance(cell.get('value'), (int, float)):
                kind = kinds.get(m.group(1), m.group(1))
                shown.setdefault((kind, _same(cell['value'])), set()).add(int(m.group(2)))
                if kind == 'pct':
                    # A dollar amount per $100 of revenue is the percent times 100: "4.2%" and "$4.2".
                    shown.setdefault(('per100', _same(float(cell['value']) * 100)), set()).add(int(m.group(2)))
        for fact in self.facts:
            if fact.get('delta') or fact.get('spread') or fact.get('kind') in ('term', 'crossing'):
                continue
            unit = fact.get('unit')
            kind = {'pct': 'pct', 'x': 'x', 'ratio': 'x', 'count': 'count', 'usd': 'usdB', 'usd_per_share': 'usd_per_share'}.get(unit)
            if not kind:
                continue
            change = fact.get('kind') == 'change'
            lookup = lambda v: shown.get((kind, _same(v))) or (shown.get(('tableB', _same(v))) if kind == 'usdB' else None)
            values = [fact.get(k) for k in (('start', 'end') if change else ('value',))]
            if change and isinstance(fact.get('value'), (int, float)) and lookup(fact['value']):
                values = [fact['value']]     # the table holds the change itself (a column of changes)
            if not all(isinstance(v, (int, float)) for v in values):
                continue
            # A change's ends are matched to the prose formats first ("$2.1B"): a $351M change between them is a derived figure
            # and keeps its own scale. Ends held only in a column of billions with no suffix ("2.1") are told in billions.
            derived = change and values != [fact.get('value')]
            found = [(shown.get((kind, _same(v))) if derived else lookup(v)) for v in values]
            in_billions = not derived
            if derived and kind == 'usdB' and not all(found):
                found = [shown.get(('tableB', _same(v))) for v in values]
                in_billions = all(found)
            figure_unit = None
            if kind == 'usdB' and not all(found) and all(abs(float(v)) < 1000 for v in values):
                found = [shown.get(('per100', _same(v))) for v in values]
            elif kind == 'usdB' and all(found) and all(abs(float(v)) < 1e12 for v in values):
                figure_unit = 'usdB' if in_billions else None   # a derived change between prose-format ends keeps its own scale
            elif kind == 'usdB':
                found = [None]
            if not all(found):
                continue
            tp = max(max(d) for d in found)
            if fact.get('places') is None:
                fact['table_places'] = tp
                default = _default_places(figure_unit or unit, fact.get('value') or 0)
                if figure_unit:
                    fact['figure_unit'] = figure_unit
                if tp < default:
                    fact['places'] = tp
            else:
                fact['table_places'] = min(fact['places'], tp)
        self._cap_at_chart()

    def _chart_print(self):
        """(units, decimals) a heat grid prints its cells at, from the chart's own format; None for any other exhibit."""
        spec = (self.args or {}).get('spec') or {}
        if self.primitive != 'heat_grid' or not spec.get('fmt'):
            return None
        probe = rc.formatter(spec['fmt'])(1234.5678)
        decimals = len(probe.split('.')[1].rstrip('%x )')) if '.' in probe else 0
        units = ('pct',) if probe.rstrip(')').endswith('%') else (('usd_per_share', 'usd') if '$' in probe else (('x', 'ratio') if probe.endswith('x') else ()))
        return units, decimals

    def _cap_at_chart(self):
        """A title is never finer than what the reader sees: a figure a heat grid prints at fewer decimals than its table holds
        is told at the grid's decimals. The fact carries ``places`` at most the chart's, and ``table_places`` too, the ceiling a
        writer's explicit precision is clamped to."""
        self._cap_at_labels()
        printed = self._chart_print()
        if not printed:
            return
        units, decimals = printed
        for fact in self.facts:
            if fact.get('unit') not in units or fact.get('delta') or fact.get('spread') or fact.get('kind') not in ('level', 'extreme'):
                continue
            value = fact.get('value')
            if not isinstance(value, (int, float)):
                continue
            now = fact['places'] if fact.get('places') is not None else _default_places(fact['unit'], value)
            fact['places'] = min(now, decimals)
            fact['table_places'] = min(fact.get('table_places', decimals), decimals)

    def _label_strings(self):
        """The strings the chart prints for its values: each plotted value at the format that labels it (a column's label_fmt or fmt,
        a waterfall's fmt, a dot pair's value_fmt, a line's end label), and every label the builder wrote (a row's text, a total,
        an end label, a note on the chart, a reference line's label). Nothing a chart does not print is here."""
        args = self.args or {}
        spec = args.get('spec') or {}
        out = []

        def shown(fmt_keys, values):
            for key in fmt_keys:
                if spec.get(key) is not None:
                    try:
                        f = rc.formatter(spec[key])
                        out.extend(str(f(float(v))) for v in values if isinstance(v, (int, float)))
                    except Exception:
                        pass
                    return

        series = [x for x in args.get('series') or [] if isinstance(x, dict)]
        rows = [x for x in args.get('rows') or [] if isinstance(x, dict)]
        if self.primitive == 'column_chart' and spec.get('labels') != 'none':
            shown(('label_fmt', 'fmt'), [v for x in series for v in x.get('values') or []])
            if spec.get('stacked') and spec.get('total_fmt') is not None:
                # a stacked column's total is printed above it at total_fmt
                lengths = [len(x.get('values') or []) for x in series]
                shown(('total_fmt',), [sum(x['values'][i] for x in series if i < len(x.get('values') or []) and isinstance(x['values'][i], (int, float)))
                                       for i in range(max(lengths or [0]))])
        elif self.primitive == 'hbar_chart':
            shown(('fmt',), [r.get('value') for r in rows if not r.get('text')])
        elif self.primitive == 'stacked_bars':
            shown(('fmt',), [part.get('value') for r in rows for part in r.get('parts') or [] if isinstance(part, dict)])
        elif self.primitive == 'waterfall':
            shown(('fmt',), [i.get('value') for i in args.get('items') or [] if isinstance(i, dict)])
        elif self.primitive == 'dot_pair_chart':
            shown(('value_fmt', 'fmt'), [r.get(k) for r in rows for k in ('start', 'end')])
        elif self.primitive == 'line_chart':
            shown(('value_fmt', 'fmt'), [[v for v in x.get('values') or [] if v is not None][-1] for x in series if any(v is not None for v in x.get('values') or [])
                                         and not x.get('end_text') and x.get('label', True) is not False])

        def words(node):
            """Every 'text', 'end_text' and 'total' a builder wrote, wherever it sits in the args (a row, a part, a series, a panel)."""
            if isinstance(node, dict):
                for k, v in node.items():
                    if k in ('text', 'end_text', 'total') and isinstance(v, str):
                        out.append(v)
                    elif isinstance(v, (dict, list)):
                        words(v)
            elif isinstance(node, list):
                for v in node:
                    words(v)
        words({k: v for k, v in args.items() if k != 'spec'})
        words(spec.get('annotations') or [])
        for ref in spec.get('refs') or []:
            if isinstance(ref, dict) and isinstance(ref.get('label'), str):
                out.append(ref['label'])
        return out

    def _cap_at_labels(self):
        """A figure a chart labels is never told in a title finer than its label, nor on another scale: a share the bars label
        "68%" is "68%" in the title (not "68.4%"), an enterprise value the bars label "$2,706B" is "$2,706B" (not "$2.7T"). A fact
        whose figure (or, for a change, both of whose ends) a printed label shows, at the label's decimals, carries ``places`` at most
        those, and ``table_places`` too, the ceiling a writer's explicit precision is clamped to; one the chart does not label is
        left to its table."""
        tokens = []
        for text in self._label_strings():
            for m in _LABEL_TOKEN.finditer(text):
                number, frac, suffix = m.group(3).replace(',', ''), m.group(4) or '', m.group(5) or ''
                dollar = '$' in m.group(2)
                if not dollar and not suffix:
                    continue          # a bare number is a year, a count or an axis step, never a labelled figure
                if dollar and suffix in ('B', 'T'):
                    forms = [('usd', 1e-9 if suffix == 'B' else 1e-12)]
                elif dollar and not suffix:
                    forms = [('usd_per_share', 1.0), ('usd', 1e-9)]
                elif suffix == '%':
                    forms = [('pct', 100.0)]
                elif suffix == 'x':
                    forms = [('x', 1.0), ('ratio', 1.0)]
                else:
                    continue
                tokens.append((forms, decimal.Decimal(number + ('.' + frac if frac else '')), len(frac)))
        if not tokens:
            return

        def labelled(unit, value):
            hits = []
            for forms, number, places in tokens:
                for form_unit, scale in forms:
                    if form_unit == unit and round_half(abs(float(value)), places, scale) == number:
                        hits.append((places, scale))
            return hits

        for fact in self.facts:
            unit = fact.get('unit')
            if fact.get('delta') or fact.get('spread') or fact.get('kind') in ('term', 'crossing') or unit not in ('pct', 'x', 'ratio', 'usd', 'usd_per_share'):
                continue
            if fact.get('kind') == 'change':
                values = [fact.get('start'), fact.get('end')]
            elif fact.get('kind') in ('level', 'extreme'):
                values = [fact.get('value')]
            else:
                continue
            if not all(isinstance(v, (int, float)) for v in values):
                continue
            hits = [labelled(unit, v) for v in values]
            if not all(hits):
                continue
            cap = min(p for hit in hits for p, _ in hit)
            billions = unit == 'usd' and all(any(scale == 1e-9 for _, scale in hit) for hit in hits)
            figure_unit = 'usdB' if billions else None
            now = fact['places'] if fact.get('places') is not None else _default_places(figure_unit or unit, fact.get('value') or values[-1])
            if figure_unit:
                fact['figure_unit'] = figure_unit
            fact['places'] = min(now, cap)
            fact['table_places'] = min(fact.get('table_places', cap), cap)

    @property
    def available(self):
        return self.status == 'available'

    def to_dict(self, traces=True):
        out = {'key': self.key, 'name': self.name, 'status': self.status, 'kind': self.kind}
        if not self.available:
            out['reason'] = self.reason
            return out
        out.update(names=self.names, subject=self.subject)
        out.update(form=self.form, subtitle=self.subtitle, source=self.source, sheets=self.sheets, units=self.units,
                   spec={'primitive': self.primitive, 'args': self.args, **({'table': self.table_spec} if self.table_spec else {})},
                   data=self.data, facts=self.facts, notes=self.notes)
        out['cells'] = self.cells if traces else len(self.cells)
        return out

    def render(self):
        """The exhibit for ``report_html.render_report``: a report_charts Chart, or a table dict."""
        if not self.available:
            raise ExhibitError(f'{self.key} is skipped: {self.reason}')
        if self.primitive == 'table':
            return dict(self.table_spec, head=self.args['head'], rows=self.args['rows'])
        function = getattr(rc, self.primitive)
        args = copy.deepcopy(self.args)
        if self.primitive == 'heat_grid':
            return function(args['row_labels'], args['col_labels'], args['values'], args.get('spec'))
        if self.primitive in ('line_chart', 'mini_line'):
            return function(args['x_labels'], args['series'], args.get('spec'))
        if self.primitive == 'column_chart':
            return function(args['categories'], args['series'], args.get('spec'))
        if self.primitive in ('hbar_chart', 'stacked_bars', 'dot_pair_chart', 'mini_bars'):
            return function(args['rows'], args.get('spec'))
        if self.primitive == 'waterfall':
            return function(args['items'], args.get('spec'))
        if self.primitive == 'scatter':
            return function(args['points'], args.get('spec'))
        if self.primitive == 'small_multiples':
            return function(args['panels'], args.get('spec'))
        raise ExhibitError(f'unknown primitive {self.primitive}')

    def compose_title(self, claim):
        return compose_title(self, claim)

    def bind_title(self, template):
        return bind_title(self, template)


def skipped(key, name, reason, kind='generic'):
    return Exhibit(key, name, status='skipped', reason=reason, kind=kind)


# ---------------------------------------------------------------- takeaway titles, composed from claims
# The writer does not write a title's words. It names a claim (a type and the facts it rests on) and Python
# writes the whole sentence from fixed grammar, taking the line, the company, the period, the version of the
# method and every qualifier from the facts' own claim frame (``FRAME``). Each claim type checks its facts
# before it writes: one unit for a comparison, a window for a superlative, a period spanned for a change.
# Free words, negation, look-alike letters, unlisted claims and swapped names cannot be written at all.

TITLE_DOC = """Composed titles: ``compose_title(exhibit, claim)``.

A claim is a dict with no free text:
    {"type": <claim type>, "facts": [<fact id>, ...], "variant": <int, optional>, "precision": <0-2, optional>}
``type`` and ``facts`` are required; no other key is accepted. ``variant`` picks one of the type's phrasings
(each states the same thing); without it the phrasing is chosen from the exhibit key and the fact ids, so a
report does not read as one mould but the same claim always gives the same sentence. ``precision`` sets the
decimals of every figure in the sentence, cut back to the decimals the cited facts' tables print (a precision never prints a figure finer than its table); without it each figure is printed at the precision its own table prints
(one decimal for a percent or a multiple), and never at more: a change that rounds to zero at that precision is told as
level ("held at 24.9%"), not printed. The result is a ``Title``: ok, text, problems (each a plain sentence), facts, variant.

Relations are decided from the values, never from their prints: "level with", "as much as" and "as fast as" only
for figures equal within a relative 1e-9; figures that differ but print alike at the precision asked are never shown
with more decimals to tell them apart: the claim is refused. Every
figure is rounded by the one rule of the tables (``round_half``). A comparison refuses figures on two bases
(before corporate costs, before one-time items, a total over the years with a figure), two lines of different
kinds (a margin against a return), a level against a change, a reported figure against a forecast as one period.
A fact that is a change of its line (a quoted basis-point move) is claimed with "change", never "level".

Claim types (n = number of facts):
  level        1   a figure at a time                     Walmart's operating margin was 4.2% in FY2026
  change       1   a change over the period it spans      Walmart's revenue rose $266.7B from FY2012 to FY2026, to $713.2B
                   (or a figure that is itself a change)  Walmart's gross profit rate rose 25 bp in Q3 FY2027
  growth_rate  1   compound growth over its window        Walmart's revenue grew 3.4% a year from FY2012 to FY2026
  share        1-3 a share of a total                     Dividends accounted for 31% of Walmart's operating cash flow ...
  ratio        1   one line over another                  Walmart's capital expenditure was 2.1x its depreciation ...
  average      1   an average over its window             Walmart's ROIC averaged 12.9% from FY2021 to FY2025
  median       1   a median over its window               The Treasury rate had a median of 2.9% over the 120 months ...
  total        1   a sum over its window                  Walmart's operating cash flow totaled $388.1B from ...
  effect       1   what one thing adds to another         The change in gross margin took 0.1 points from Walmart's ...
  compare      2   two figures of one unit, the relation computed: one line across companies, periods or versions
                   (one respect at a time), two lines of one company at one time, a value against the share price,
                   or a figure against its own average or median
  gap          2   the difference between two figures of one unit
  values       2-4 sibling figures that differ in one respect (company, period or version)
  rank         1   the leader of a group, or the company's place in it, with the group named
  extreme      1   the highest or lowest of a series, with the window stated (no rank with a year missing)
  range        2   the lowest and highest of one series
  since        1   the latest figure is the highest (or lowest) since a year of the record
  streak       1   rose (or fell) in every year of the window, or every company in the group did
  only         1   the one company of the group for which a stated thing holds
  requirement  1-2 what the share price requires, optionally against a record or a forecast of the same line
  crossing     1   the year a path reaches a level, or that it does not within the forecast
  count        1   how many rows a table of text holds   Walmart reported 3 acquisitions from FY2024 to FY2026: ...

``candidate_claims(exhibit)`` lists every claim the exhibit supports, each with its sentence, for the writer
to choose from. The writer stage's own call, ``exhibit_title(exhibit, claim_type, fact_ids, noun_phrase=None)``,
is the same thing: ``noun_phrase`` may only repeat the facts' own noun. ``bind_title`` is retired: it accepts only
bare placeholders and refuses any word.

A table of text (an evidence table with no number column: a deal ledger, a list of segments) is titled from its
count: the table states ``rows_are`` (the plural noun for its rows, a word its own quotes use) and, optionally,
``span`` ([first, last] period labels); the catalog makes a count fact of the rows, and a "count" claim writes
"Walmart reported 3 acquisitions from FY2024 to FY2026: Flipkart, Vizio and Jet.com" (the names are the rows'
labels, each found in its row's quotes; listed when there are four or fewer).
"""

CLAIM_KEYS = ('type', 'facts', 'variant', 'precision')
_TIME_AMONG = ('years', 'fiscal year ends', 'months', 'two-year windows')
_AMONG_WORDS = {'years': 'fiscal years', 'fiscal year ends': 'fiscal year ends', 'months': 'months', 'two-year windows': 'two-year windows',
                'companies': 'companies', 'segments': 'segments', 'conventions': 'conventions changed one at a time',
                'rows': 'lines', 'cells': 'versions of the method and rates', 'components': 'lines of the forecast'}
_MEASURE_TYPE = {'count': 'count', 'level': 'level', 'rate': 'growth_rate', 'share': 'share', 'ratio': 'ratio', 'average': 'average', 'median': 'median', 'total': 'total',
                 'effect': 'effect', 'requirement': 'requirement', 'change': 'change', 'since': 'since', 'all': 'streak', 'only': 'only',
                 'rank': 'rank', 'crossing': 'crossing'}
_MEASURE_NAME = {'level': 'a level', 'rate': 'a compound growth rate over a window', 'share': 'a share of a total', 'ratio': 'a ratio of two lines',
                 'count': 'a count of rows', 'average': 'an average over a window', 'median': 'a median over a window', 'total': 'a total over a window', 'effect': 'an effect of one thing on another',
                 'requirement': 'what the share price requires', 'change': 'a change over a period', 'since': 'a "since" fact',
                 'all': 'an every-year fact', 'only': 'an "only" fact', 'rank': "a company's place in its group", 'crossing': 'a crossing',
                 'extreme': 'a highest or lowest'}


class ClaimError(ValueError):
    """A claim its facts do not support; the message says why in a plain sentence."""


class Title:
    """A composed title: ok, the text, the problems (each a plain sentence), the facts it cites, the phrasing used."""

    def __init__(self, claim):
        self.claim, self.problems, self.facts, self._text, self.variant, self.variants = claim, [], [], None, None, 0

    @property
    def ok(self):
        return not self.problems and self._text is not None

    @property
    def text(self):
        return self._text if self.ok else ''

    def to_dict(self):
        return {'claim': self.claim, 'ok': self.ok, 'text': self.text if self.ok else None, 'problems': self.problems,
                'facts': self.facts, 'variant': self.variant, 'variants': self.variants}

    def __repr__(self):
        return f'Title(ok={self.ok}, text={self.text!r}, problems={self.problems})'


# Figures. Every figure in a title is printed by ``figure`` through the one rounding rule (``round_half``), so a
# title's number is its table cell's number at the same decimals.
def _default_places(unit, value):
    a = abs(float(value))
    if unit == 'pct':
        return 1
    if unit == 'bp':
        return 0
    if unit == 'usdB':
        return 1
    if unit == 'usd':
        if a >= 1e9:
            return 1
        if a >= 1e6:
            return 0
        return 2 if a < 1000 else 0
    if unit == 'usd_per_share':
        return 0 if a >= 10 else 2
    if unit in ('x', 'ratio'):
        return 1 if a < 10 else 0
    if unit == 'count':
        return 2 if a >= 1e9 else 0
    if unit == 'number':
        return 2
    return 0


def figure(unit, value, places=None):
    """A figure in prose, by the one rounding rule: 4.2%, $713.2B, $36, 12.5x, 25 bp."""
    v = float(value)
    q = _default_places(unit, v) if places is None else int(places)
    # In prose a negative figure is written "negative $22.6B", never with a bare minus sign before the dollar.
    sign = lambda text: ('negative ' if v < 0 and not _zero(text) else '') + text
    if unit == 'pct':
        return sign(digits(v, q, 100, comma=False)) + '%'
    if unit == 'bp':
        return sign(digits(v, q, comma=False)) + ' bp'
    if unit == 'usdB':
        return sign('$' + digits(v, q, 1e-9) + 'B')
    if unit == 'usd':
        a = abs(v)
        for scale, suffix in ((1e12, 'T'), (1e9, 'B'), (1e6, 'M')):
            if a >= scale:
                return sign('$' + digits(v, q, 1 / scale) + suffix)
        return sign('$' + digits(v, q))
    if unit == 'usd_per_share':
        return sign('$' + digits(v, q))
    if unit in ('x', 'ratio'):
        return sign(digits(v, q, comma=False)) + 'x'
    if unit == 'count':
        if abs(v) >= 1e9:
            return sign(digits(v, q, 1e-9)) + ' billion'
        if abs(v) >= 1e6:
            return sign(digits(v, 0 if places is None else q, 1e-6)) + ' million'
        return sign(digits(v, q))
    if unit in ('number', 'index', 'years'):
        return sign(digits(v, q))
    raise ClaimError(f'no figure form for the unit {unit}')


def _amount(unit, value, p=None):
    return figure(unit, value, p)


def _points(value, places, signed=True):
    """A difference of a percent line in points: '0.3 points', '1 point', '-0.3 points'."""
    v = float(value)
    text = digits(v, places, 100, comma=False)
    word = ' point' if re.fullmatch(r'1(\.0+)?', text) else ' points'
    return ('negative ' if signed and v < 0 and not _zero(text) else '') + text + word


def _loss_kind(f):
    """'amount' or 'margin' for a line whose negative figure is a loss (an operating profit, an operating margin), else None."""
    noun = f.get('noun') or ''
    if f.get('delta') or f.get('spread'):
        return None
    if f.get('unit') in ('usd', 'usdB') and re.search(r'\bprofit\b', noun):
        return 'amount'
    if f.get('unit') == 'pct' and re.search(r'\boperating margin$', noun):
        return 'margin'
    return None


def _loss_text(f, shown, size):
    """A negative profit or operating margin told as a loss ("a loss of $21.4B", "a loss of 3.0% of revenue"), never as a
    negative figure; ``shown(size)`` prints a positive figure. The same figure when it is not a loss, or rounds to nothing."""
    text = shown(size)
    if _zero(text):
        return text
    return 'a loss of ' + text + (' of revenue' if _loss_kind(f) == 'margin' else '')


def _fv(f, value, p=None):
    """A fact's figure: a change or spread of a percent line is in points, with its sign; anything else as its unit."""
    if (f.get('delta') or f.get('spread')) and f.get('unit') == 'pct':
        return _points(value, 1 if p is None else p)
    if float(value) < 0 and _loss_kind(f):
        return _loss_text(f, lambda v: figure(f['unit'], v, p), abs(float(value)))
    return figure(f['unit'], value, p)


def _delta_words(f):
    """How a highest or lowest change reads: rose the most, fell the most, rose the least, fell the least."""
    v = float(f['value'])
    if v == 0:
        raise ClaimError(f'the {f["which"]} change of {f["noun"]} is no change at all')
    if f['which'] == 'highest':
        return 'rose the most' if v > 0 else 'fell the least'
    return 'fell the most' if v < 0 else 'rose the least'


def _zero(text):
    return not re.sub(r'[^1-9]', '', text)


def _size(unit, value, p=None, like=()):
    """The size of a change or effect (no sign) at the precision of the table; None when it rounds to zero (a change that
    prints as nothing is not printed: the claim says level, or is refused). A size between per-share figures prints at their
    decimals (``like``: the figures it is the difference of): $8 between $36 and $44, not $7.88."""
    v = abs(float(value))
    base = (_default_places(unit, v) if p is None else p)
    if p is None and like and unit == 'usd_per_share':
        base = max(_default_places(unit, x) for x in like)
    out = _points(v, base) if unit == 'pct' else figure(unit, v, base)
    return None if _zero(out) else out


_PRINTED = re.compile(r'(?:negative |a loss of )?\$?(\d[\d,]*(?:\.\d+)?)\s*(T|B|M|K|%|x| bp| points?| million| billion)?(?: of revenue)?(?![A-Za-z])')


def printed_value(text):
    """The value a printed figure shows, in base units ($21 is 21, $2.7T is 2.7e12, 4.2% and 4.2 points are 0.042, 25 bp is
    0.0025): what a reader gets from reading it. None when ``text`` is not one figure."""
    m = _PRINTED.fullmatch(str(text).strip())
    if not m:
        return None
    n = float(m.group(1).replace(',', ''))
    scale = {'T': 1e12, 'B': 1e9, 'M': 1e6, 'K': 1e3, '%': .01, 'x': 1, ' bp': 1e-4, ' million': 1e6, ' billion': 1e9}.get(m.group(2) or '')
    if scale is None:
        scale = .01 if (m.group(2) or '').strip().startswith('point') else 1
    return -n * scale if str(text).strip().startswith(('negative', 'a loss of', '-', '(')) else n * scale


def relative_agrees(gap, end_a, end_b):
    """True when a relative gap ("41%" below) is what the two printed ends give: |a / b - 1| at the gap's own decimals."""
    g, a, b = printed_value(gap), printed_value(end_a), printed_value(end_b)
    if None in (g, a, b) or not b:
        return False
    places = len(gap.split('.')[1].rstrip('%')) if '.' in gap else 0
    return round_half(abs(a / b - 1), places, 100) == round_half(g, places, 100)


def gap_agrees(gap, end_a, end_b):
    """True when the gap as printed is the difference of the two ends as printed (a reader subtracts the figures a sentence
    shows): "$15 below" for $21 against $36, never "$14". A figure that cannot be read counts as agreeing only if it is not
    a figure of these units (a share of a ratio is a relative gap, not a difference)."""
    g, a, b = printed_value(gap), printed_value(end_a), printed_value(end_b)
    if None in (g, a, b):
        return False
    return abs(abs(a - b) - abs(g)) <= 1e-9 * max(abs(a), abs(b), abs(g), 1e-12)


# Comparisons are decided from the values, never from their prints. Two figures are level only when they are
# equal within this tolerance; figures that differ but print alike at the table's precision are never shown with more
# decimals to tell them apart: the claim is refused, and the composer falls back to the next claim the catalog offers.
TIE_REL, TIE_ABS = 1e-9, 1e-12


def _level(a, b):
    a, b = float(a), float(b)
    return abs(a - b) <= max(TIE_ABS, TIE_REL * max(abs(a), abs(b)))


def _ladder(unit, values, p):
    """The one precision at which figures set against each other are printed: the one asked, or the common default, which is
    what the exhibit's own table prints for the series. A figure is never printed with more decimals than its table to keep
    a claim alive: a claim that is false or tied with a neighbour at this precision is refused, and the composer falls back
    to the next claim the catalog offers. A list of one step: an int is the decimals of every figure; ('+', 0) is each
    figure's own default (amounts in dollars keep their own scale, B or M)."""
    if p is None:
        if unit == 'usd':
            return [('+', 0)]
        base = max(_default_places(unit, v) for v in values)
    else:
        base = p
    return [base]


def _at_places(unit, value, spec):
    return _default_places(unit, value) + spec[1] if isinstance(spec, tuple) else spec


def _fig_fn(f):
    """The formatter of one fact's figures at a step of the ladder (a change or spread of a percent line in points)."""
    unit = f['unit']
    if (f.get('delta') or f.get('spread')) and unit == 'pct':
        return lambda v, s: _points(v, _at_places('pct', v, s))
    if _loss_kind(f):
        return lambda v, s: (_loss_text(f, lambda a: figure(unit, a, _at_places(unit, a, s)), abs(float(v))) if float(v) < 0
                             else figure(unit, v, _at_places(unit, v, s)))
    return lambda v, s: figure(unit, v, _at_places(unit, v, s))


def _size_fn(unit):
    """The formatter of a size (no sign) at a step of the ladder."""
    if unit == 'pct':
        return lambda v, s: _points(abs(float(v)), _at_places('pct', v, s), signed=False)
    return lambda v, s: figure(unit, abs(float(v)), _at_places(unit, abs(float(v)), s))


def _nonzero(unit):
    return lambda texts: all(not _zero(t) for t in texts)


def _apart(fmt_one, values, unit, p, what='the two figures', ok=None):
    """(texts, step): the figures printed at the first step of the ladder at which every two that differ print
    differently (and ``ok(texts)`` holds). Raises ClaimError when two figures differ but print alike at every step."""
    texts, clash = [], []
    for step in _ladder(unit, values, p):
        texts = [fmt_one(v, step) for v in values]
        if ok and not ok(texts):
            continue
        clash = [(i, j) for i in range(len(values)) for j in range(i + 1, len(values))
                 if texts[i] == texts[j] and not _level(values[i], values[j])]
        if not clash:
            return texts, step
    if not clash:
        raise ClaimError(f'{what} round to nothing at this precision')
    raise ClaimError(f'{what} differ but tie at this precision ({texts[clash[0][0]]}), so no relation between them can be stated')


def _apart_from(fmt_one, value, others, unit, p, what):
    """(the value's text, the others' texts, step): the value printed at the first step of the ladder at which it differs
    from every one of ``others`` that is not level with it. Raises ClaimError when it ties one at every step."""
    values = [float(value)] + [float(o) for o in others]
    texts = []
    for step in _ladder(unit, values, p):
        texts = [fmt_one(v, step) for v in values]
        if all(texts[0] != t or _level(values[0], v) for t, v in zip(texts[1:], values[1:])):
            return texts[0], texts[1:], step
    raise ClaimError(f'{what} differs from a neighbouring figure but ties it at this precision ({texts[0]}), so no record or rank can be stated on it')


def _pair_texts(a, b, p, va=None, vb=None):
    """Two figures of one unit printed apart: (ta, tb, tie), tie True only when the values are level."""
    va = a['value'] if va is None else va
    vb = b['value'] if vb is None else vb
    unit = 'pct' if (a.get('delta') or a.get('spread')) and a.get('unit') == 'pct' else a['unit']
    (ta, tb), _ = _apart(_fig_fn(a), [float(va), float(vb)], unit, p)
    return ta, tb, _level(va, vb)


def _sizes_apart(unit, va, vb, p):
    """Two sizes (no sign) printed apart and neither printed as zero: (sa, sb, tie)."""
    (sa, sb), _ = _apart(_size_fn(unit), [abs(float(va)), abs(float(vb))], unit, p, 'the two changes', ok=_nonzero(unit))
    return sa, sb, _level(abs(float(va)), abs(float(vb)))


def _nil(f, value=None):
    """A change, effect or rate that is zero within the tolerance: only then is it "unchanged" or "flat"."""
    if value is None and f.get('kind') == 'change':
        return _level(f['start'], f['end'])
    v = abs(float(f['value'] if value is None else value))
    return v <= (1e-6 if f.get('unit') in ('usd', 'usdB') else TIE_ABS)


def _too_small(f):
    raise ClaimError(f'{f["id"]} is smaller than the precision can show and is not zero; no direction or size can be stated')


def _rel(va, vb, tie, rate=False):
    """The relation word, from the values: 'level with' only when they tie within the tolerance."""
    if tie:
        return 'as fast as' if rate else 'level with'
    up = float(va) > float(vb)
    return ('faster than' if up else 'slower than') if rate else ('above' if up else 'below')


def _poss(name):
    return name + ("'" if name.endswith('s') else "'s")


_DETERMINER = re.compile(r'^(the|a|an|our|its|their|this|these|that|each|every)\b', re.I)


def _np(f, noun=None):
    """The line in prose with its owner: "Walmart's operating margin", or "the Treasury rate" when it has none."""
    noun = noun or f['noun']
    if f.get('subject'):
        return f'{_poss(f["subject"])} {noun}'
    return noun if _DETERMINER.match(noun) else f'the {noun}'


def _join_conditions(items):
    """Conditions in a sentence: "at ... rates" stays with the phrase before it; other phrases are set off by commas."""
    out = []
    for c in items:
        c = str(c).strip().rstrip(',')
        if out and (c.startswith('at ') or c.startswith('on the path the share price requires')):
            out[-1] = out[-1] + ' ' + c
        else:
            out.append(c)
    return ', '.join(out)


def _cond(f):
    return _join_conditions(f.get('conditions') or ())


def _mid(text):
    """Conditions that sit between a noun and its verb, set off on both sides when they hold a comma of their own:
    "value per share in the pessimistic case, on the standard method at November 2026 rates, is below its share price"."""
    return text + ',' if text and ',' in text else text


def _past(f):
    return f.get('tense') in (None, 'past')


# Line names that take a plural verb. A name is plural only when listed: a guess from its last letter would make
# "the operating margin the share price requires" plural.
PLURAL_LINES = ('products', 'services', 'products and services', 'dividends', 'share repurchases', 'acquisitions', 'dividends and share repurchases', 'short-term borrowings',
                'finance lease liabilities', 'operating lease liabilities', 'cash and short-term investments', 'operating expenses',
                'other operating costs', 'selling, general and administrative expenses')


def _plural(text):
    """A line name that takes a plural verb ("dividends were"), by the list above; "... per $100 of revenue" keeps it."""
    text = str(text or '').strip().lower()
    return any(text == line or text.startswith(line + ' per ') for line in PLURAL_LINES)


def _be(f, plural=None):
    plural = _plural(f.get('noun')) if plural is None else plural
    return ('were' if plural else 'was') if _past(f) else ('are' if plural else 'is')


# Present-tense verbs that agree with the line they are about: "Apple's products grow 3.9% a year", "services rise".
_AGREE = {'grows': 'grow', 'rises': 'rise', 'falls': 'fall', 'holds at': 'hold at', 'is unchanged at': 'are unchanged at',
          'is unchanged': 'are unchanged', 'is level at': 'are level at'}


def _verb(f, past, present):
    if _past(f):
        return past
    return _AGREE.get(present, present) if present in _AGREE and _plural(f.get('noun')) else present


def _s(*parts):
    """A sentence from parts: empties dropped, spaces before commas removed, the first letter capitalized."""
    text = ' '.join(str(p).strip() for p in parts if p and str(p).strip())
    text = re.sub(r'\s+([,;:])', r'\1', re.sub(r'\s+', ' ', text))
    text = re.sub(r',(\s*,)+', ',', text).strip(' ,')
    return text[:1].upper() + text[1:]


def _at(label):
    return 'in' if is_period(label) else 'at'


def _lead(phrase):
    return phrase + ',' if phrase else ''


def _list(items):
    items = [i for i in items if i]
    return items[0] if len(items) == 1 else ', '.join(items[:-1]) + ' and ' + items[-1]


def _article(noun):
    if noun.endswith('growth'):
        return noun
    return ('an ' if noun[:1].lower() in 'aeio' else 'a ') + noun


def _one(facts):
    if len(facts) != 1:
        raise ClaimError(f'this claim is about one fact, not {len(facts)}')
    return facts[0]


def _need(f, kinds, measures, claim):
    if f['kind'] not in kinds or (measures and f.get('measure') not in measures):
        what = _MEASURE_NAME.get(f.get('measure') if f['kind'] in ('level', 'change') else f['kind'], f['kind'])
        hint = _MEASURE_TYPE.get(f.get('measure') if f['kind'] == 'level' else f['kind'])
        if f['kind'] == 'extreme':
            hint = 'extreme' if f.get('among') in _TIME_AMONG else 'rank'
        raise ClaimError(f'{f["id"]} is {what}, so a "{claim}" claim cannot be made on it' + (f'; use "{hint}"' if hint and hint != claim else ''))


def _dims(a, b):
    return {k: (a.get(k) or None) != (b.get(k) or None) for k in ('subject', 'noun', 'when', 'conditions', 'part', 'of')}


_REFERENCE = ('level', 'average', 'median')


# What is set against the share price: a value per share, or the price paid for shares. A residual of the bridge (the
# shortfall or excess of a case from the price) is already a gap to the price, not a level to set against it.
PRICE_LINES = ('value per share', 'average price paid for its own shares')


def _against_price(a, b):
    """A value per share set against the share price of the same company: the comparison the method exists to make."""
    return (a.get('unit') == b.get('unit') == 'usd_per_share' and b.get('noun') == 'share price' and a.get('measure') == b.get('measure') == 'level'
            and a.get('noun') in PRICE_LINES and a.get('subject') == b.get('subject'))


def _against_reference(a, b):
    """A figure against its own average or median over a window: one line, one company."""
    return ({a.get('measure'), b.get('measure')} <= set(_REFERENCE) and a.get('measure') != b.get('measure') and a.get('noun') == b.get('noun')
            and a.get('subject') == b.get('subject') and a.get('unit') == b.get('unit') and _basis(a) == _basis(b))


# The basis of a figure is part of its frame: a segment's margin before corporate costs, a margin before one-time
# items, NOPAT at our tax rate, a total over the years with a figure. A comparison refuses figures on two bases.
BASIS_TERMS = re.compile(r"^(before corporate costs|before one-time items|as reported|with NOPAT at the base case's tax rate|at the base case's tax rate|"
                         r'in the years with a figure|in the \d+ of the \d+ (fiscal )?years with a figure|without .+ \(no figure found\)|as one flat rate)$')


_VERSION_WORDS = re.compile(r'\b(case|method|rates|return|path|forecast|convention|growth|margin of|margin rising|held|shifted|discount rate)\b')


@functools.lru_cache(maxsize=65536)
def _is_basis(condition):
    return BASIS_TERMS.match(condition) is not None


@functools.lru_cache(maxsize=65536)
def _is_version(condition):
    return not _is_basis(str(condition)) and _VERSION_WORDS.search(condition) is not None


def _basis(f):
    return sorted(c for c in f.get('conditions') or () if _is_basis(str(c)))


def _versions(f):
    """The conditions that name a version of the method or a case (not a basis such as "before one-time items")."""
    return [c for c in f.get('conditions') or () if _is_version(c)]


# What a percent or a multiple is of: two different lines are set against each other only within one family (a
# margin against an expense ratio, both of revenue; a cost of equity against a cost of debt), never a margin against
# a return on capital.
_FAMILIES = (('return on capital', re.compile(r'\b(roic|return on invested capital|return on capital|return on new capital)\b', re.I)),
             ('required return', re.compile(r'\b(return the share price implies|return the model discount rates require)\b', re.I)),
             ('rate', re.compile(r'\b(cost of equity|cost of capital|cost of debt|treasury rate|equity risk premium|discount rate)\b', re.I)),
             ('share of revenue', re.compile(r'(\bmargin\b|as a share of revenue|per \$100 of (revenue|sales)|over revenue)', re.I)))


def _family(f):
    if f.get('spread'):
        return 'spread of a percent line'   # the range of error against the smallest gap between two paths
    if f.get('measure') == 'rate':
        return 'compound growth'          # growth rates of two lines compare as rates ("slower than its revenue")
    noun = str(f.get('noun') or '')
    for name, rx in _FAMILIES:
        if rx.search(noun):
            return name
    return noun.lower()


def _comparable(a, b, claim):
    if a['kind'] != b['kind']:
        raise ClaimError(f'{a["id"]} and {b["id"]} are different kinds of figure ({a["kind"]} and {b["kind"]})')
    if a.get('unit') != b.get('unit'):
        raise ClaimError(f'{a["id"]} and {b["id"]} are in different units ({a.get("unit")} and {b.get("unit")})')
    if bool(a.get('delta')) != bool(b.get('delta')) or bool(a.get('spread')) != bool(b.get('spread')):
        raise ClaimError(f'{a["id"]} and {b["id"]} are not both changes; a level is not set against a change')
    if _basis(a) != _basis(b):
        raise ClaimError(f'{a["id"]} and {b["id"]} are on different bases ({", ".join(_basis(a)) or "as stated"} against '
                         f'{", ".join(_basis(b)) or "as stated"}); compare figures on one basis')
    if _against_price(a, b) or _against_reference(a, b):
        return dict(_dims(a, b), special=True)
    if a.get('measure') != b.get('measure'):
        raise ClaimError(f'{a["id"]} is {_MEASURE_NAME.get(a.get("measure"))} and {b["id"]} {_MEASURE_NAME.get(b.get("measure"))}')
    d = _dims(a, b)
    if not any(d[k] for k in ('subject', 'noun', 'when', 'conditions', 'part', 'of')):
        raise ClaimError(f'{a["id"]} and {b["id"]} are the same figure')
    if d['noun'] and (d['subject'] or d['when'] or d['conditions']):
        raise ClaimError(f'{a["id"]} ({a["noun"]}) and {b["id"]} ({b["noun"]}) are different lines; compare one line across '
                         'companies, periods or versions, or two lines of one company at one time')
    if d['noun'] and a.get('unit') not in ('usd', 'usdB') and a.get('measure') not in ('share',) and _family(a) != _family(b):
        raise ClaimError(f'{a["id"]} ({a["noun"]}) and {b["id"]} ({b["noun"]}) measure different things; set like against like')
    if _past(a) != _past(b) and not d['when']:
        raise ClaimError(f'{a["id"]} and {b["id"]} are a reported figure and a forecast; compare them as two periods')
    va, vb = _versions(a), _versions(b)
    # Each part of the version that differs is a respect of its own: the 15% return at one month's rates set against the
    # 25% return at the medians differs in two, and says nothing about either.
    respects = sum(1 for k in ('subject', 'when') if d[k]) + max(len([c for c in va if c not in vb]), len([c for c in vb if c not in va]))
    if respects > 1:
        raise ClaimError(f'{a["id"]} and {b["id"]} differ in more than one respect (company, period, version); compare figures that differ in one')
    if a.get('measure') == 'ratio' and d['of']:
        raise ClaimError(f'{a["id"]} and {b["id"]} are ratios to different lines')
    if a.get('measure') == 'share' and d['of'] and d['part']:
        raise ClaimError(f'{a["id"]} and {b["id"]} are shares of different totals')
    if d['when'] and a.get('measure') in ('rate', 'average', 'total') and d['subject']:
        raise ClaimError(f'{a["id"]} and {b["id"]} cover different windows')
    return d


def _other(a, b, d):
    """How the second figure is named against the first: only what differs."""
    if d['subject']:
        head = _poss(b['subject']) if b.get('subject') else 'the'
    else:
        head = 'its' if a.get('subject') else 'the'
    noun = b['noun'] if d['noun'] or (not d['subject'] and not b.get('subject')) else ''
    if d['part'] and a.get('measure') == 'share':
        noun = _poss(b.get('part', ''))
        head = ''
    if head == 'the' and noun and _DETERMINER.match(noun):
        head = ''
    return ' '.join(x for x in (head, noun) if x)


def _ref(other, figure_text):
    """The second figure after its name: "Costco Wholesale's 3.9%", "its 5.9%", "the equity risk premium of 4.4%"."""
    if not other or other.endswith(("'s", "'")) or other in ('its', 'Its'):
        return f'{other} {figure_text}' if other else figure_text
    return f'{other} of {figure_text}'


def _split_conditions(a, b):
    """(a's own conditions, b's own, the shared ones): a version both figures are on is said once."""
    ca, cb = list(a.get('conditions') or ()), list(b.get('conditions') or ())
    common = [c for c in ca if c in cb]
    return (_join_conditions([c for c in ca if c not in common]), _join_conditions([c for c in cb if c not in common]),
            _join_conditions(common))


def _shared(a, b, d, key):
    if d[key]:
        return ''
    text = a.get(key) if key == 'when' else _cond(a)
    if key == 'when' and d['subject'] and text and ' its ' in f' {text} ':
        text = ', each ' + text
    return text or ''


def _beyond_tail(f, p, step=None):
    """For a record over the years shown, what the record held before them says: ", below FY2011's 6.1%". The year
    before is printed at the record's own precision (``step``), with more decimals only if the two would tie."""
    if not f.get('beyond'):
        return ''
    show = _fig_fn(f)
    tb = show(float(f['beyond_value']), step if step is not None else (p if p is not None else _ladder(f['unit'], [f['value']], None)[0]))
    tv = show(float(f['value']), step if step is not None else (p if p is not None else _ladder(f['unit'], [f['value']], None)[0]))
    if tv == tb and not _level(f['value'], f['beyond_value']):
        (tv, tb), _ = _apart(show, [float(f['value']), float(f['beyond_value'])], f['unit'], p)
    if _level(f['value'], f['beyond_value']):
        word = 'level with'
    else:
        word = 'below' if float(f['beyond_value']) > float(f['value']) else 'above'
    return f', {word} {_poss(f["beyond"])} {tb}'


# The claim types: each takes the facts and the precision and returns its phrasings, or raises ClaimError.
def _t_level(fs, p):
    f = _one(fs)
    _need(f, ('level',), ('level',), 'level')
    if f.get('delta'):
        raise ClaimError(f'{f["id"]} is a change of the line, not its level; use "change"')
    if f.get('unit') == 'index' and float(f['value']) < 0:
        raise ClaimError(f'{f["id"]} is an index of a loss; an index is not told for a loss, state the loss itself')
    v, np_, be, when, cond = _fv(f, f['value'], p), _np(f), _be(f), f['when'], _cond(f)
    if float(f['value']) < 0 and _loss_kind(f) == 'margin':
        # A negative operating margin is a loss too: "operating loss was 3.0% of revenue".
        np_ = _np(f, re.sub(r'operating margin$', 'operating loss', f['noun']))
        v = _fv(f, abs(float(f['value'])), p) + ' of revenue'
    elif float(f['value']) < 0 and f.get('unit') in ('usd', 'usdB', 'usd_per_share', 'pct') and re.search(r'\bprofit\b', f.get('noun') or ''):
        # A negative profit is a loss, told by its size: "operating loss per $100 of revenue was $3.00", not "profit ... was negative $3.00".
        np_ = _np(f, re.sub(r'\bprofit\b', 'loss', f['noun'], count=1))
        v = _fv(f, abs(float(f['value'])), p)
    return [_s(np_, be, v, f.get('suffix'), when, cond),
            _s(_lead(when), np_, be, v, f.get('suffix'), cond) if when else None,
            _s(_lead(cond), np_, be, v, f.get('suffix'), when) if cond else None]


def _t_growth_rate(fs, p):
    f = _one(fs)
    _need(f, ('level',), ('rate',), 'growth_rate')
    if not f.get('span'):
        raise ClaimError(f'{f["id"]} states no window, so no growth rate can be claimed on it')
    size = _size('pct', f['value'], p)
    np_, when, cond = _np(f), f['when'], _cond(f)
    if size is None:
        if not _nil(f):
            _too_small(f)
        return [_s(np_, _verb(f, 'was flat', 'is flat'), when, cond)]
    up = float(f['value']) > 0
    verb = _verb(f, 'grew', 'grows') if up else _verb(f, 'fell', 'falls')
    size = size.replace(' points', '%').replace(' point', '%')
    tail = (', ' + f['caveat']) if f.get('caveat') else ''
    out = [_s(np_, verb, size, 'a year', when, cond) + tail, _s(_lead(when), np_, verb, size, 'a year', cond) + tail]
    if up:
        out.append(_s(np_, _verb(f, 'compounded at', 'compounds at'), size, 'a year', when, cond) + tail)
    return out


def _t_ratio(fs, p):
    f = _one(fs)
    _need(f, ('level',), ('ratio',), 'ratio')
    v, np_, be, when, cond = figure(f['unit'], f['value'], p), _np(f), _be(f), f['when'], _cond(f)
    return [_s(np_, be, v, f['of'], when, cond), _s(_lead(when), np_, be, v, f['of'], cond) if when else None]


def _t_average(fs, p):
    f = _one(fs)
    _need(f, ('level',), ('average',), 'average')
    if not f.get('when'):
        raise ClaimError(f'{f["id"]} states no window')
    v, np_, cond = figure(f['unit'], f['value'], p), _np(f), _cond(f)
    verb = _verb(f, 'averaged', 'averages')
    return [_s(np_, verb, v, f.get('suffix'), f['when'], cond), _s(_lead(f['when']), np_, verb, v, f.get('suffix'), cond)]


def _t_median(fs, p):
    f = _one(fs)
    _need(f, ('level',), ('median',), 'median')
    if not f.get('when'):
        raise ClaimError(f'{f["id"]} states no window')
    v, np_, cond = figure(f['unit'], f['value'], p), _np(f), _cond(f)
    verb = _verb(f, 'had a median of', 'has a median of')
    return [_s(np_, verb, v, f['when'], cond), _s(_lead(f['when']), np_, verb, v, cond)]


def _t_total(fs, p):
    f = _one(fs)
    _need(f, ('level',), ('total',), 'total')
    if not f.get('when'):
        raise ClaimError(f'{f["id"]} states no window')
    v, np_, cond = figure(f['unit'], f['value'], p), _np(f), _cond(f)
    verb = _verb(f, 'totaled', 'totals')
    return [_s(np_, verb, v, f['when'], cond), _s(_lead(f['when']), np_, verb, v, cond)]


def _share_verb(f, plural=None):
    """A share reads "accounts for 27% of", or "is 27% of" when its frame says so (a value as a share of a price)."""
    if f.get('link') == 'be':
        return _be(f, _plural(f.get('part')) if plural is None else plural)
    return 'accounted for' if _past(f) else ('account for' if _plural(f.get('part')) else 'accounts for')


def _t_share(fs, p):
    if not 1 <= len(fs) <= 3:
        raise ClaimError('a share claim names one to three shares')
    for f in fs:
        _need(f, ('level',), ('share',), 'share')
        if float(f['value']) < 0:
            raise ClaimError(f'{f["id"]} is negative ({figure(f["unit"], f["value"], p)}), so it is not a share of the total; state the figure itself')
    a = fs[0]
    for b in fs[1:]:
        d = _dims(a, b)
        if d['when'] or _versions(a) != _versions(b) or _basis(a) != _basis(b):
            raise ClaimError(f'{a["id"]} and {b["id"]} are for different periods, versions or bases')
        if d['part'] and d['of']:
            raise ClaimError(f'{a["id"]} and {b["id"]} share neither the part nor the total')
        if not d['part'] and not d['of']:
            raise ClaimError(f'{a["id"]} and {b["id"]} are the same share')
    verb = _share_verb(a)
    when, cond = a['when'], _cond(a)
    texts, _ = _apart(_fig_fn(a), [float(f['value']) for f in fs], a['unit'], p, 'the shares')
    figure_of = dict(zip([f['id'] for f in fs], texts))
    fig = lambda f: figure_of[f['id']]
    if len(fs) == 1:
        return [_s(a['part'], verb, fig(a), 'of', a['of'], when, cond), _s(_lead(when), a['part'], verb, fig(a), 'of', a['of'], cond) if when else None,
                _s(a['part'], _be(a, _plural(a['part'])), fig(a), 'of', a['of'], when, cond)]
    if all(f['part'] == a['part'] for f in fs):
        items = _list([f'{fig(f)} of {f["of"]}' for f in fs])
        return [_s(a['part'], verb, items, when, cond), _s(_lead(when), a['part'], verb, items, cond) if when else None]
    if len({f['part'] for f in fs}) != len(fs) or not all(f['of'] == a['of'] for f in fs):
        raise ClaimError('the shares must have one part or one total')
    # A qualifier one share has and another lacks ("in the 9 of the 15 years with a figure") stays with its own figure.
    own = len({_cond(f) for f in fs}) > 1
    cond = '' if own else cond
    # Each part keeps its own case: a line in lower case, a name with its capitals.
    rest = _list([' '.join(x for x in (f['part'], 'for', fig(f), _cond(f) if own else '') if x) for f in fs[1:]])
    first = _cond(a) if own else ''
    return [_s(a['part'], verb, fig(a), 'of', a['of'], when, cond, first + ',', 'and' if len(fs) == 2 else '', rest),
            _s(_lead(when), a['part'], verb, fig(a), 'of', a['of'], cond, first + ',', 'and' if len(fs) == 2 else '', rest) if when else None]


def _t_change(fs, p):
    f = _one(fs)
    if f['kind'] == 'level' and f.get('delta'):
        # A figure that is itself a change of the line (a quoted "up 25 basis points", a two-year rise): told as a change.
        np_, when, cond = _np(f), f['when'], _cond(f)
        size = _size(f['unit'] if not f['unit'] == 'pct' else 'pct', f['value'], p)
        if size is None:
            if not _nil(f):
                _too_small(f)
            return [_s(np_, _verb(f, 'was unchanged', 'is unchanged'), when, cond)]
        verb = (_verb(f, 'rose', 'rises') if float(f['value']) > 0 else _verb(f, 'fell', 'falls'))
        return [_s(np_, verb, size, when, cond), _s(_lead(when), np_, verb, size, cond) if when else None]
    _need(f, ('change',), None, 'change')
    if not f.get('when'):
        raise ClaimError(f'{f["id"]} names no period, so no change can be claimed on it')
    np_, when, cond, cav = _np(f), f['when'], _cond(f), f.get('caveat')
    end = _fv(f, f['end'], p)
    size = _size(f['unit'], f['value'], p, like=(f['start'], f['end']))
    tail = (', ' + cav) if cav else ''
    if size is None or _level(f['start'], f['end']):
        if _nil(f):
            return [_s(np_, _verb(f, 'was unchanged at', 'is unchanged at'), end, when, cond) + tail]
        # Where the two ends print apart (25.0% and 24.9%) though the change rounds to nothing, "held" would contradict the
        # exhibit's own table and a printed change would need a decimal the table does not show: no claim at this precision.
        start = figure(f['unit'], f['start'], p)
        if start != end:
            raise ClaimError(f'{f["id"]}: the two ends print apart ({start} and {end}) while the change rounds to '
                             f'nothing, so neither a level nor a change is true at the table\'s precision')
        # A change that rounds to nothing at the table's precision is level, and is not printed: "held at 24.9%".
        return [_s(np_, _verb(f, 'held at', 'holds at'), end, when, cond) + tail,
                _s(_lead(when), np_, _verb(f, 'was level at', 'is level at'), end, cond) + tail]
    up = f['direction'] == 'up'
    verb = _verb(f, 'rose', 'rises') if up else _verb(f, 'fell', 'falls')
    span = f.get('span')
    if f.get('steady') is False and span:
        # The line dips on the way between the two years: "rose" would tell a trend the chart does not show, so the two years are
        # compared and nothing is said of the years between them.
        try:
            start_text, end_text = _apart(_fig_fn(f), [float(f['start']), float(f['end'])], f['unit'], p, 'the two ends')[0]
        except ClaimError:
            raise ClaimError(f'the two ends of {f["id"]} print alike at this precision')
        return [_s(np_, _verb(f, 'was', 'is'), end_text, _at(span[1]), span[1] + ',', 'against', start_text, _at(span[0]), span[0], cond) + tail,
                _s(f'{_at(span[1]).capitalize()} {span[1]},', np_, _verb(f, 'was', 'is'), end_text + ',', 'against', start_text, _at(span[0]), span[0], cond) + tail]
    try:
        start_text, end_text = _apart(_fig_fn(f), [float(f['start']), float(f['end'])], f['unit'], p, 'the two ends')[0]
    except ClaimError:
        start_text = end_text = None
    if f['unit'] in ('x', 'ratio'):
        if start_text is None:
            raise ClaimError(f'the two ends of {f["id"]} print alike at this precision')
        # A change in a multiple is told from one level to the other: "rose 23.4x" would read as a multiplication.
        if span:
            return [_s(np_, verb, 'from', start_text, _at(span[0]), span[0], 'to', end_text, _at(span[1]), span[1], cond) + tail]
        return [_s(np_, verb, 'from', start_text, 'to', end_text, when, cond) + tail]
    out = [_s(np_, verb, size, when + ',', 'to', end, cond) + tail, _s(_lead(when), np_, verb, size, 'to', end, cond) + tail]
    if span and start_text is not None:
        out.append(_s(np_, verb, 'from', start_text, _at(span[0]), span[0], 'to', end_text, _at(span[1]), span[1], cond) + tail)
    if f.get('pct_change') is not None and f['unit'] in ('usd', 'usdB', 'usd_per_share', 'count') and float(f['start']) > 0:
        pc = abs(float(f['pct_change']))
        if pc >= 0.01:
            out.append(_s(np_, verb, digits(pc, 0, 100, comma=False) + '%', when + ',', 'to', end, cond) + tail)
    return out


def _t_effect(fs, p):
    f = _one(fs)
    _need(f, ('level',), ('effect',), 'effect')
    size = _size(f['unit'], f['value'], p)
    when, cond = f['when'], _cond(f)
    if size is None:
        if not _nil(f):
            _too_small(f)
        return [_s(f['noun'], _verb(f, 'left', 'leaves'), f['on'], 'unchanged', when, cond)]
    up = float(f['value']) > 0
    verb = (_verb(f, 'added', 'adds'), 'to') if up else (_verb(f, 'took', 'takes'), 'from')
    return [_s(f['noun'], verb[0], size, verb[1], f['on'], when, cond), _s(_lead(when), f['noun'], verb[0], size, verb[1], f['on'], cond) if when else None]


_MEASURE_WORDS = {'average': 'average', 'median': 'median'}


def _measured_noun(f):
    """The line's noun with its measure word: "average ROIC", "median Treasury rate", "the average Treasury rate" (a figure
    is what its measure makes it: an average is not a level, and a sentence that drops the word states the wrong figure)."""
    noun, word = f['noun'], _MEASURE_WORDS.get(f.get('measure'))
    if not word:
        return noun
    m = _DETERMINER.match(noun)
    return f'{noun[:m.end()]} {word}{noun[m.end():]}' if m else f'{word} {noun}'


def _fig(f, text):
    """A figure's text with the suffix its fact carries ("4.0% a year"): the figure is not 4.0% without it."""
    suffix = f.get('suffix')
    return f'{text} {suffix}' if suffix and not str(text).endswith(str(suffix)) else text


def _ratio_np(f):
    """A figure's line in prose with everything its measure adds: a ratio named with what it is over, so a multiple cannot
    read as an amount ("Walmart's market value over its net income"), an average or a median with its word."""
    if f.get('measure') == 'ratio':
        return _np(f, f"{f['noun']} over {f['of']}")
    return _np(f, _measured_noun(f))


def _no_effects(a, claim):
    if a.get('measure') == 'effect':
        raise ClaimError(f'{a["id"]} is an effect of one thing on another; state each with an "effect" claim, not a {claim}')


def _requirements(a, b, d, p):
    """Two levels the share price requires, on two versions of the method: the requirement is said as one."""
    if d['subject'] or d['noun']:
        raise ClaimError(f'{a["id"]} and {b["id"]} are not one requirement on two versions')
    ta, tb, tie = _pair_texts(a, b, p)
    ca, cb, common = _split_conditions(a, b)
    wa, wb = (a['when'], b['when']) if d['when'] else ('', '')
    rel = _rel(a['value'], b['value'], tie)
    return [_s('the share price', _verb(a, 'required', 'requires'), _article(a['noun']), 'of', ta, a.get('suffix'), wa, ca + ',', rel, 'the', tb,
               _verb(b, 'it required', 'it requires'), wb, cb + (',' if (common or not d['when']) and a['when'] else ''), common,
               a['when'] if not d['when'] else '')]


def _t_compare(fs, p):
    if len(fs) != 2:
        raise ClaimError('a comparison names two facts')
    a, b = fs
    _no_effects(a, 'comparison')
    d = _comparable(a, b, 'compare')
    if a.get('measure') == 'requirement':
        return _requirements(a, b, d, p)
    if a['kind'] == 'change':
        return _compare_changes(a, b, d, p)
    if a['kind'] == 'level' and a.get('delta'):
        # Two figures that are changes of their line (quoted basis-point moves): compared as changes, never as levels.
        return _compare_changes(_as_change(a), _as_change(b), d, p)
    if a['kind'] != 'level':
        raise ClaimError(f'{a["id"]} is not a level or a change; compare levels or changes')
    other = _other(a, b, d)
    wa, wb = (a['when'], b['when']) if d['when'] else ('', '')
    ca, cb, common = _split_conditions(a, b) if d['conditions'] else ('', '', '')
    sw, sc = _shared(a, b, d, 'when'), (_shared(a, b, d, 'conditions') if not d['conditions'] else common)
    if a.get('measure') == 'rate':
        if (float(a['value']) > 0) != (float(b['value']) > 0):
            ta, tb = _sizes_apart('pct', a['value'], b['value'], p)[:2]
            ta, tb = ta.replace(' points', '%').replace(' point', '%'), tb.replace(' points', '%').replace(' point', '%')
            va = _verb(a, 'grew', 'grows') if float(a['value']) > 0 else _verb(a, 'fell', 'falls')
            vb = _verb(b, 'grew', 'grows') if float(b['value']) > 0 else _verb(b, 'fell', 'falls')
            right = other if other not in ('its', 'the') else _other_full(a, b, d)
            return [_s(_np(a), va, ta, 'a year', wa, ca, 'while', right, vb, tb, 'a year', wb, cb, sw, sc)]
        if float(a['value']) < 0:
            raise ClaimError('both figures fall; compare the falls as levels of a change instead')
        # A rate of growth is a size: neither is printed as 0% a year.
        (ta, tb), _ = _apart(_fig_fn(a), [float(a['value']), float(b['value'])], 'pct', p, ok=_nonzero('pct'))
        tie = _level(a['value'], b['value'])
        rel = _rel(a['value'], b['value'], tie, rate=True)
        verb = _verb(a, 'grew', 'grows')
        if other in ('its', ''):
            # The same line on another version or period: "slower than its 4.0% a year in the base case".
            return [_s(_np(a), verb, ta, 'a year', wa, ca, sw, sc + ',', rel, 'its', tb, 'a year', wb, cb)]
        return [_s(_np(a), verb, ta, 'a year', wa, ca, sw, sc + ',', rel, other + ',', 'at', tb, wb, cb),
                _s(_lead(sw), _np(a), verb, ta, 'a year', wa, ca, sc + ',', rel, other, wb, cb, 'at', tb)]
    ta, tb, tie = _pair_texts(a, b, p)
    rel = _rel(a['value'], b['value'], tie)
    be = _be(a)
    if d.get('special'):
        if _against_price(a, b):
            ref = ' '.join(x for x in ('its share price of', tb, b['when']) if x)
            return [_s(_np(a), 'of', ta, a['when'], _mid(_cond(a)), be, rel, ref), _s('At', ta + ',', _np(a), a['when'], _mid(_cond(a)), be, rel, ref)]
        word = 'average' if b['measure'] == 'average' else ('median' if b['measure'] == 'median' else 'level')
        ref = ' '.join(x for x in (f'its {word} of', _fig(b, tb), b['when'], _cond(b)) if x)
        return [_s(_ratio_np(a), 'of', _fig(a, ta), a['when'], _mid(_cond(a)), be, rel, ref)]
    if a.get('measure') == 'share':
        # The second share is "its 2.1%" of the same total, "Costco Wholesale's 2.1%" of another part, "the 2.1% of Costco
        # Wholesale's revenue" of another total; a time phrase both share closes the sentence ("..., each in its latest fiscal year").
        head = _poss(b['part']) if d['part'] else ('the' if d['of'] else 'its')
        closing = sw.startswith(', each')
        return [_s(a['part'], _share_verb(a), ta, 'of', a['of'], wa, ca, '' if closing else sw, sc + ',', rel,
                   head, tb, ('of ' + b['of']) if d['of'] else '', wb, cb, sw if closing else '')]
    ref = _ref(other, _fig(b, tb))
    ref = ref[:1].lower() + ref[1:] if ref.startswith(('The ', 'Its ')) else ref
    return [_s(_ratio_np(a), 'of', _fig(a, ta), wa, _mid(ca), be, rel, ref, wb, cb, sw, sc),
            _s('At', _fig(a, ta) + ',', _ratio_np(a), wa, _mid(ca), be, rel, ref, wb, cb, sw, sc)]


def _as_change(f):
    v = float(f['value'])
    return dict(f, direction='up' if v > 1e-12 else ('down' if v < -1e-12 else 'flat'))


def _other_full(a, b, d):
    """The second line named in full ("its debt including finance leases", "Costco Wholesale's operating margin")."""
    if d['subject']:
        return _np(b)
    noun = b['noun']
    if a.get('subject'):
        return f'its {noun}'
    return noun if _DETERMINER.match(noun) else f'the {noun}'


def _compare_changes(a, b, d, p):
    other = _other(a, b, d)
    wa, wb = (a['when'], b['when']) if d['when'] else ('', '')
    ca, cb, common = _split_conditions(a, b) if d['conditions'] else ('', '', '')
    sw, sc = _shared(a, b, d, 'when'), (_shared(a, b, d, 'conditions') if not d['conditions'] else common)
    va = _verb(a, 'rose', 'rises') if a['direction'] == 'up' else _verb(a, 'fell', 'falls')
    vb = _verb(b, 'rose', 'rises') if b['direction'] == 'up' else _verb(b, 'fell', 'falls')
    flat_a, flat_b = a['direction'] == 'flat' or _size(a['unit'], a['value'], p) is None, b['direction'] == 'flat' or _size(b['unit'], b['value'], p) is None
    for f, flat in ((a, flat_a), (b, flat_b)):
        if flat and not _nil(f, f['value']):
            _too_small(f)
    if flat_a or flat_b or a['direction'] != b['direction']:
        sa, sb = _size(a['unit'], a['value'], p), _size(b['unit'], b['value'], p)
        left = _s(_np(a), _verb(a, 'was unchanged', 'is unchanged')) if flat_a else _s(_np(a), va, sa)
        right_np = other if other not in ('its', 'the') and not d['noun'] else _other_full(a, b, d)
        right = _s(right_np, _verb(b, 'was unchanged', 'is unchanged')) if flat_b else _s(right_np, vb, sb)
        return [_s(left, wa, ca, 'while', right[:1].lower() + right[1:] if not (b.get('subject') and d['subject']) else right, wb, cb, sw, sc)]
    sa, sb, tie = _sizes_apart(a['unit'], a['value'], b['value'], p)
    if tie:
        rel = 'as much as'
    else:
        rel = 'more than' if abs(float(a['value'])) > abs(float(b['value'])) else 'less than'
    noun = 'rise' if a['direction'] == 'up' else 'fall'
    if sw.startswith(', each'):
        # A time phrase both companies share closes the sentence: "..., less than Salesforce's rise of 18.3 points, each over ...".
        return [_s(_np(a), va, sa, wa, ca + ',', rel, other, noun, 'of', sb, wb, cb, sw, sc)]
    if d['noun']:
        # Another line: "less than the rise of $5.7B in its debt including finance leases".
        return [_s(_np(a), va, sa, wa, ca, sw, sc + ',', rel, 'the', noun, 'of', sb, 'in', _other_full(a, b, d), wb, cb)]
    return [_s(_np(a), va, sa, wa, ca, sw, sc + ',', rel, other, noun, 'of', sb, wb, cb)]


def _t_gap(fs, p):
    if len(fs) != 2:
        raise ClaimError('a gap names two facts')
    a, b = fs
    _no_effects(a, 'gap')
    if a.get('measure') == 'requirement':
        raise ClaimError(f'{a["id"]} is what the share price requires; set two requirements side by side with a "compare" claim')
    d = _comparable(a, b, 'gap')
    if a.get('delta'):
        raise ClaimError(f'{a["id"]} and {b["id"]} are changes; set two changes side by side with a "compare" claim')
    ends_only = False
    diff = float(a['value']) - float(b['value'])
    tie = _level(a['value'], b['value'])
    if d.get('special'):
        ta, tb, _ = _pair_texts(a, b, p)
        word = 'its share price' if _against_price(a, b) else 'its ' + ('average' if b['measure'] == 'average' else 'median' if b['measure'] == 'median' else 'level')
        if tie:
            return [_s(_ratio_np(a), 'of', _fig(a, ta), a['when'], _mid(_cond(a)), _be(a), 'level with', word, 'of', _fig(b, tb), b['when'])]
        gap = _size(a['unit'] if not (a.get('delta') or a.get('spread')) else 'pct', diff, p, like=(a['value'], b['value']))
        if gap is None:
            raise ClaimError('the two figures differ by less than the precision can show; no gap can be stated')
        rel = 'above' if diff > 0 else 'below'
        if not gap_agrees(gap, ta, tb):
            # The gap and the ends are all printed, and do not subtract: say the direction at the ends, without the gap.
            return [_s(_ratio_np(a), 'of', _fig(a, ta), a['when'], _mid(_cond(a)), _be(a), rel, word, 'of', _fig(b, tb), b['when'],
                       _cond(b) if not _against_price(a, b) else '')]
        return [_s(_ratio_np(a), 'of', _fig(a, ta), a['when'], _mid(_cond(a)), _be(a), gap, rel, word, 'of', _fig(b, tb), b['when'],
                   _cond(b) if not _against_price(a, b) else '')]
    if a['kind'] != 'level' or a.get('measure') not in ('level', 'requirement', 'average', 'total', 'share'):
        raise ClaimError(f'{a["id"]} is {_MEASURE_NAME.get(a.get("measure"), a["kind"])}; a gap is between two levels')
    ta, tb, _ = _pair_texts(a, b, p)
    if a['unit'] in ('x', 'ratio'):
        if float(b['value']) <= 0:
            raise ClaimError(f'{b["id"]} is not positive, so the gap cannot be stated as a share of it')
        share = abs(float(a['value']) / float(b['value']) - 1)
        gap = None
        for q in _ladder('pct', [share], 0 if p is None else p):
            text = digits(share, q, 100, comma=False) + '%'
            if not _zero(text):
                gap = text
                break
        ends_only = gap is not None and not relative_agrees(gap, ta, tb)
    else:
        gap = _size(a['unit'] if not (a.get('delta') or a.get('spread')) else 'pct', diff, p, like=(a['value'], b['value']))
    other = _other(a, b, d)
    wa, wb = (a['when'], b['when']) if d['when'] else ('', '')
    ca, cb, common = _split_conditions(a, b) if d['conditions'] else ('', '', '')
    sw, sc = _shared(a, b, d, 'when'), (_shared(a, b, d, 'conditions') if not d['conditions'] else common)
    be = _be(a)
    if tie:
        return [_s(_ratio_np(a), 'of', _fig(a, ta), wa, _mid(ca), be, 'level with', _ref(other, _fig(b, tb)), wb, cb, sw, sc)]
    if gap is None:
        raise ClaimError('the two figures differ by less than the precision can show; no gap can be stated')
    rel = 'above' if diff > 0 else 'below'
    ref = _ref(other, _fig(b, tb))
    ref = ref[:1].lower() + ref[1:] if ref.startswith(('The ', 'Its ')) else ref
    if ends_only or (a['unit'] not in ('x', 'ratio') and not gap_agrees(gap, ta, tb)):
        # The gap and both ends would be printed and would not subtract: the ends alone say the direction.
        return [_s(_ratio_np(a), 'of', _fig(a, ta), wa, _mid(ca), be, rel, ref, wb, cb, sw, sc)]
    return [_s(_ratio_np(a), 'of', _fig(a, ta), wa, _mid(ca), be, gap, rel, ref, wb, cb, sw, sc),
            _s(_ratio_np(a), wa, _mid(ca), be, gap, rel, (_what_it(a) if other in ('its', '') else other), wb, cb, sw, sc + ',', 'at', _fig(a, ta),
               'against', _fig(b, tb))]


def _what_it(f):
    """The same line named again in a gap: "above what it is at August 2021 rates" (never "its level with", which would
    read as the relation "level with")."""
    plural = _plural(f.get('noun'))
    return f'what {"they" if plural else "it"} {_be(f)}'


def _t_values(fs, p):
    if not 2 <= len(fs) <= 4:
        raise ClaimError('a values claim names two to four facts')
    a = fs[0]
    varying = set()
    for b in fs[1:]:
        d = _comparable(a, b, 'values')
        if d['noun'] or d['part'] or d['of']:
            raise ClaimError(f'{a["id"]} and {b["id"]} are different lines; a values claim gives one line')
        varying |= {k for k in ('subject', 'when', 'conditions') if d[k]}
    if len(varying) != 1:
        raise ClaimError('the facts must differ in exactly one respect: the company, the period or the version')
    if len({json.dumps([f.get('subject'), f.get('when'), f.get('conditions')]) for f in fs}) != len(fs):
        raise ClaimError('two of the facts are the same figure')
    if a['kind'] != 'level' or a.get('measure') not in ('level', 'rate', 'share', 'average', 'total', 'ratio', 'requirement'):
        raise ClaimError(f'{a["id"]} is {_MEASURE_NAME.get(a.get("measure"), a["kind"])}; a values claim gives levels')
    if a.get('delta'):
        raise ClaimError(f'{a["id"]} is a change of the line; set changes side by side with "compare"')
    if a.get('measure') == 'requirement' and varying != {'conditions'}:
        raise ClaimError('a values claim on what the share price requires varies the version of the method only')
    if a.get('measure') == 'share' and any(float(f['value']) < 0 for f in fs):
        raise ClaimError('a negative figure is not a share of the total')
    key = varying.pop()
    # Sibling figures are read against each other: figures that differ print apart, at one precision.
    if a.get('measure') == 'rate':
        if len({float(f['value']) > 0 for f in fs}) != 1:
            raise ClaimError('the rates do not all move one way')
        texts, _ = _apart(lambda v, q: figure('pct', abs(v), q), [float(f['value']) for f in fs], 'pct', p, 'the figures', ok=_nonzero('pct'))
    else:
        texts, _ = _apart(_fig_fn(a), [float(f['value']) for f in fs], a['unit'], p, 'the figures')
    shown = dict(zip([f['id'] for f in fs], texts))
    # The suffix a fact carries ("a year") stays with each figure; a requirement says it once, after the list.
    fig = lambda f: (shown[f['id']] if a.get('measure') == 'requirement' else _fig(f, shown[f['id']])) + (f' {f["of"]}' if f.get('measure') == 'ratio' and f is a else '')
    common = [c for c in a.get('conditions') or () if all(c in (f.get('conditions') or ()) for f in fs)]
    tail = lambda f: f['when'] if key == 'when' else (_join_conditions([c for c in f.get('conditions') or () if c not in common]) if key == 'conditions' else '')
    verb = _be(a)
    if a.get('measure') == 'rate':
        verb = (_verb(a, 'grew', 'grows') if float(a['value']) > 0 else _verb(a, 'fell', 'falls'))
        fig = lambda f: shown[f['id']] + (' a year' if f is a else '')
    elif a.get('measure') in ('average', 'total'):
        verb = _verb(a, 'averaged', 'averages') if a['measure'] == 'average' else _verb(a, 'totaled', 'totals')
    shared_when = a['when'] if key != 'when' else ''
    shared_cond = _cond(a) if key != 'conditions' else _join_conditions(common)
    if key == 'subject':
        if shared_when and ' its ' in f' {shared_when} ':
            shared_when = ', each ' + shared_when
        rest = _list([f'{_poss(f["subject"])} {fig(f)}' for f in fs[1:]])
        head = a['part'] if a.get('measure') == 'share' else _np(a)
        if a.get('measure') == 'share':
            rest = _list([f'{f["part"]} {fig(f)}' for f in fs[1:]])
            return [_s(head, _share_verb(a), fig(a), 'of', a['of'] + ',', rest, shared_when, shared_cond)]
        # The shared time phrase closes the list: "..., Microsoft's 33.1% and Amazon's 18.5%, each in its latest fiscal year".
        # Two figures are joined by "and", three or more by commas.
        return [_s(head, verb, fig(a) + (' and' if len(fs) == 2 else ','), rest, shared_when, shared_cond)]
    items = _list([_s(fig(f), tail(f)) for f in fs])
    if a.get('measure') == 'requirement':
        return [_s('the share price', _verb(a, 'required', 'requires'), _article(a['noun']), 'of', items + ',', a.get('suffix'), shared_when, shared_cond)]
    if a.get('measure') == 'share':
        first = shown[a['id']]
        return [_s(a['part'], _share_verb(a), items.replace(first, first + ' of ' + a['of'], 1), shared_when, shared_cond)]
    return [_s(_np(a), verb, items, shared_when, shared_cond), _s(_lead(shared_when or shared_cond), _np(a), verb, items, shared_cond if shared_when else '')]


def _extreme_ok(f, p):
    """(leader text, runner-up text): the two printed apart (more decimals while they tie), or ClaimError."""
    if f.get('missing'):
        raise ClaimError(f'the record has no figure for {f["missing"]}, so no highest or lowest is established')
    if _level(f['value'], f['runner_up_value']):
        raise ClaimError(f'{f["entity"]} and {f["runner_up"]} tie, so neither is the {f["which"]}')
    unit = f['unit']
    values = [float(f['value']), float(f['runner_up_value'])]
    # A record a year before the window reached is printed at the record's own precision, so the two are told apart too.
    beyond = f.get('beyond') and not _level(f['value'], f['beyond_value'])
    if beyond:
        values.append(float(f['beyond_value']))
    show = _fig_fn(f)
    for step in _ladder(unit, values, p):
        texts = [show(v, step) for v in values]
        if texts[0] == texts[1] or (beyond and texts[0] == texts[2]):
            continue
        if f.get('delta') and _zero(texts[0]):
            continue
        return texts[0], texts[1], step
    raise ClaimError(f'{f["entity"]} and {f["runner_up"]} differ but tie at this precision ({texts[0]}), so neither is the {f["which"]}')


def _t_extreme(fs, p):
    f = _one(fs)
    _need(f, ('extreme',), None, 'extreme')
    if f.get('among') not in _TIME_AMONG:
        raise ClaimError(f'{f["id"]} ranks {f.get("among")}, not years; use "rank"')
    if not f.get('span'):
        raise ClaimError(f'{f["id"]} states no window, so no highest or lowest can be claimed')
    v, _, q = _extreme_ok(f, p)
    np_, be = _np(f), _be(f)
    where = f'of the {f["count"]} {_AMONG_WORDS[f["among"]]}'
    if f.get('delta'):
        size = _size_fn(f['unit'])(f['value'], q)
        words = _delta_words(f)
        if not _past(f):
            words = words.replace('rose', 'rises').replace('fell', 'falls')
        return [_s(np_, words, 'in', f['entity'] + ',', 'by', size + ',', where, f['when'], _cond(f)),
                _s(_lead(f['when']), np_, words, 'in', f['entity'] + ',', 'by', size, _cond(f))]
    tail = _beyond_tail(f, p, q)
    return [_s(np_, be, f['which'], 'in', f['entity'] + ',', 'at', v + ',', where, f['when'], _cond(f)) + tail,
            _s(_lead(f['when']), np_, be, f['which'], 'in', f['entity'] + ',', 'at', v, _cond(f)) + tail]


def _ordinal(n):
    return f'{n}{"th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")}'


def _t_rank(fs, p):
    f = _one(fs)
    if f['kind'] == 'rank':
        where = f'of the {f["count"]} {_AMONG_WORDS.get(f["among"], f["among"])}'
        when = (', each ' + f['when']) if ' its ' in f' {f["when"]} ' else f['when']
        if f.get('neighbour_values') is None:
            raise ClaimError(f'{f["id"]} does not carry its neighbours, so its rank cannot be checked')
        if f['position'] == 1:
            v, _, _ = _apart_from(_fig_fn(f), f['value'], f['neighbour_values'], f['unit'], p, f'{f["entity"]}')
            return [_s(_np(f), 'of', v, _verb(f, 'ranked', 'ranks'), _ordinal(f['position']), where, when, _cond(f))]
        others = [f['leader_value']] + [n for n in f['neighbour_values'] if not _level(n, f['leader_value'])]
        v, (lv, *_), _ = _apart_from(_fig_fn(f), f['value'], others, f['unit'], p, f'{f["entity"]} and its neighbours')
        behind = f', behind {_poss(f["leader"])} {lv}'
        return [_s(_np(f), 'of', v, _verb(f, 'ranked', 'ranks'), _ordinal(f['position']), where, when, _cond(f)) + behind]
    _need(f, ('extreme',), None, 'rank')
    if f.get('among') in _TIME_AMONG:
        raise ClaimError(f'{f["id"]} ranks {f.get("among")}; a highest or lowest over time is an "extreme" claim, with its window')
    v, rv, q = _extreme_ok(f, p)
    among = _AMONG_WORDS.get(f['among'], f['among'])
    where = f'of the {f["count"]} {among}'
    if f.get('delta'):
        size = _size_fn(f['unit'])(f['value'], q)
        words = _delta_words(f)
        if not _past(f):
            words = words.replace('rose', 'rises').replace('fell', 'falls')
        if f.get('among') == 'rows':
            # Each row is its own line: "Of the 2 lines, Walmart's gross profit rate rose the most in Q3 FY2027, by 25 bp".
            owner = _poss(f['subject']) + ' ' if f.get('subject') else ''
            return [_s('Of the', f['count'], among + ',', owner + f['entity'], words, f['when'] + ',', 'by', size, _cond(f))]
        return [_s('Of the', f['count'], among + ',', _poss(f['entity']), f['noun'], words, f['when'] + ',', 'by', size, _cond(f)),
                _s(_poss(f['entity']), f['noun'], words, where, f['when'] + ',', 'by', size, _cond(f))]
    when = f['when']
    beyond = 'ahead of' if f['which'] == 'highest' else 'below'
    if f.get('among') == 'conventions':
        return _rank_conventions(f, p)
    if f.get('among') == 'cells':
        if not f.get('leader_conditions'):
            raise ClaimError(f'{f["id"]} does not say which version leads')
        lead = _join_conditions(f['leader_conditions'])
        runner = _join_conditions(f.get('runner_conditions') or [])
        owner = _poss(f['subject']) if f.get('subject') else 'the'
        return [_s(owner, f['which'], f['noun'], where, when, _be(f), v + ',', lead, _cond(f)),
                _s(owner, f['which'], f['noun'], where, when, _be(f), v + ',', lead + (', against ' + rv + ' ' + runner if runner else ''), _cond(f))]
    has = _verb(f, 'had', 'have' if _plural(f['entity']) else 'has')
    return [_s(f['entity'], has, 'the', f['which'], f['noun'], where, when, _cond(f) + ',', v + ',', beyond, _poss(f['runner_up']), rv),
            _s('Of the', f['count'], among + ',', f['entity'], has, 'the', f['which'], f['noun'], when, _cond(f) + ',', v)]


def _lc(label):
    return label[:1].lower() + label[1:] if label and not label[1:2].isupper() else label


def _rank_conventions(f, p):
    """The convention whose change moves the value most: an effect, told by its direction, with sizes at one precision."""
    if not f.get('on'):
        raise ClaimError(f'{f["id"]} does not say what the conventions move')
    v, r = float(f['value']), float(f['runner_up_value'])
    if f['which'] == 'lowest':
        verb, prep = ('takes more', 'from') if v < 0 else ('adds less', 'to')
    else:
        verb, prep = ('adds more', 'to') if v > 0 else ('takes less', 'from')
    if v == 0:
        raise ClaimError(f'the {f["which"]} change is no change')
    verb = verb if not _past(f) else verb.replace('takes', 'took').replace('adds', 'added')
    sizes, _ = _apart(_size_fn(f['unit']), [v, r], f['unit'], p, 'the two conventions')
    head = f'changing one convention of the standard method ({_lc(f["entity"])})'
    same = (v > 0) == (r > 0) and r != 0
    runner = f'against {sizes[1]} for the next ({_lc(f["runner_up"])})' if same else ''
    return [_s(head, verb, prep, f['on'], f'than changing any other of the {f["count"]},', sizes[0], _cond(f) + (',' if runner else ''), runner)]


def _t_range(fs, p):
    if len(fs) != 2:
        raise ClaimError('a range names the highest and the lowest of one series')
    for f in fs:
        _need(f, ('extreme',), None, 'range')
        _extreme_ok(f, p)
    hi, lo = sorted(fs, key=lambda f: f['which'] != 'highest')
    if {hi['which'], lo['which']} != {'highest', 'lowest'}:
        raise ClaimError('a range needs one highest and one lowest')
    if hi.get('delta') or lo.get('delta'):
        raise ClaimError(f'{hi["id"]} and {lo["id"]} rank changes, which rise and fall; state each end with a "rank" or "extreme" claim')
    if any(hi.get(k) != lo.get(k) for k in ('metric', 'noun', 'subject', 'among', 'span', 'when', 'unit', 'conditions')):
        raise ClaimError(f'{hi["id"]} and {lo["id"]} are not the same series')
    # Each end is printed at the precision that sets it apart from its runner-up, both ends at one precision.
    steps = [_extreme_ok(f, p)[2] for f in (lo, hi)]
    step = max(steps, key=lambda s: s[1] if isinstance(s, tuple) else s)
    lv, hv = _fig_fn(lo)(float(lo['value']), step), _fig_fn(hi)(float(hi['value']), step)
    if lv == hv and not _level(lo['value'], hi['value']):
        (lv, hv), _ = _apart(_fig_fn(lo), [float(lo['value']), float(hi['value'])], lo['unit'], p, 'the lowest and the highest')
    if hi.get('among') in _TIME_AMONG:
        return [_s(_lead(hi['when']), _np(hi), _verb(hi, 'ranged from', 'ranges from'), lv, 'in', lo['entity'], 'to', hv, 'in', hi['entity'], _cond(hi)),
                _s(_np(hi), _verb(hi, 'ranged from', 'ranges from'), lv, 'in', lo['entity'], 'to', hv, 'in', hi['entity'],
                   f'over the {hi["count"]} {_AMONG_WORDS[hi["among"]]}', hi['when'], _cond(hi))]
    if hi.get('among') in ('cells', 'conventions'):
        raise ClaimError('a range over versions of the method is given by a rank claim on each end')
    when = (', each ' + hi['when']) if ' its ' in f' {hi["when"]} ' else hi['when']
    noun = hi['noun']
    return [_s(noun, _verb(hi, 'ranged from', 'ranges from'), lv, 'at', lo['entity'], 'to', hv, 'at', hi['entity'],
               f'among the {hi["count"]} {_AMONG_WORDS.get(hi["among"], hi["among"])}', when, _cond(hi))]


def _t_since(fs, p):
    f = _one(fs)
    _need(f, ('since',), None, 'since')
    if f.get('closest_value') is None:
        raise ClaimError(f'{f["id"]} does not carry the nearest value between its years, so its "{f["which"]} since" cannot be checked')
    v, _, _ = _apart_from(_fig_fn(f), f['value'], [f['closest_value']], f['unit'], p, f'the latest figure ({f["entity"]})')
    np_, be = _np(f), _be(f)
    return [_s(np_, 'in', f['entity'] + ',', v + ',', be, 'the', f['which'], 'since', f['since']),
            _s('At', v + ',', np_, 'in', f['entity'], be, 'the', f['which'], 'since', f['since'])]


def _t_streak(fs, p):
    f = _one(fs)
    _need(f, ('all',), None, 'streak')
    claim, when = f['claim'], f['when']
    if claim in ('up for every company', 'down for every company'):
        verb = _verb(f, 'raised', 'raises') if claim.startswith('up') else _verb(f, 'lowered', 'lowers')
        return [_s('every company in the group', verb, 'its', f['noun'], when)]
    words = {'up every year': (_verb(f, 'rose', 'rises') + ' every year'), 'down every year': (_verb(f, 'fell', 'falls') + ' every year'),
             'never down': _verb(f, 'did not fall in any year', 'does not fall in any year'),
             'never up': _verb(f, 'did not rise in any year', 'does not rise in any year')}[claim]
    return [_s(_np(f), words, when, _cond(f)), _s(_lead(when), _np(f), words, _cond(f))]


def _t_only(fs, p):
    f = _one(fs)
    _need(f, ('only',), None, 'only')
    group = f'of the {f["count"]} {_AMONG_WORDS.get(f["among"], f["among"])}' if f.get('count') else f'in the {f["among"]}'
    return [_s(f['entity'], 'is the only one', group, 'that', f['predicate'])]


def _t_requirement(fs, p):
    if not 1 <= len(fs) <= 2:
        raise ClaimError('a requirement claim names the requirement and, optionally, one record or forecast to set it against')
    a = fs[0]
    _need(a, ('level',), ('requirement',), 'requirement')
    if len(fs) == 1:
        v = figure(a['unit'], a['value'], p)
        head = _s('the share price', _verb(a, 'required', 'requires'), _article(a['noun']), 'of', v, a.get('suffix'), a['when'] + (',' if _cond(a) else ''), _cond(a))
        return [head, _s(_lead(_cond(a)), 'the share price', _verb(a, 'required', 'requires'), _article(a['noun']), 'of', v, a.get('suffix'), a['when'])
                if _cond(a) else None]
    b = fs[1]
    line = lambda f: re.sub(r'^(reported|base-case|forecast) ', '', f['noun'])
    if b.get('unit') != a.get('unit') or line(b) != line(a):
        raise ClaimError(f'{b["id"]} ({b["noun"]}) is not the line the price requires ({a["noun"]})')
    if _basis(a) != _basis(b):
        raise ClaimError(f'{a["id"]} and {b["id"]} are on different bases')
    if b['kind'] == 'extreme':
        if b.get('among') not in _TIME_AMONG or not b.get('span'):
            raise ClaimError(f'{b["id"]} is not a record over years')
        if b.get('missing'):
            raise ClaimError(f'the record has no figure for {b["missing"]}, so no highest or lowest is established')
    elif not (b['kind'] == 'level' and b.get('measure') in ('level', 'average')):
        raise ClaimError(f'{b["id"]} is neither a record over years nor a level of the same line')
    v, bv, tie = _pair_texts(a, b, p)
    if b['kind'] == 'extreme':
        lead, _, step = _extreme_ok(b, p)
        if len(lead) > len(bv):
            bv = lead
    rel = _rel(a['value'], b['value'], tie)
    head = _s('the share price', _verb(a, 'required', 'requires'), _article(a['noun']), 'of', v, a.get('suffix'), a['when'] + (',' if _cond(a) else ''), _cond(a))
    if b['kind'] == 'extreme':
        ref = _s(_poss(b['subject']) if b.get('subject') else 'the', b['which'], line(b), b['when'] + ',', bv, 'in', b['entity']) + _beyond_tail(b, p)
    else:
        ref = _s(_ratio_np(b), 'of', _fig(b, bv), b['when'], _cond(b))
    ref = ref[:1].lower() + ref[1:] if not b.get('subject') else ref
    return [_s(head + ',', rel, ref)]


def _crossing_mark(f, p):
    """(the mark printed, the precision step): printed apart from the record's runner-up and the year before the record,
    and true of the path as printed: a path that stays below the mark stays below it at the printed figure, and one that
    reaches it reaches the printed figure."""
    for k in ('path_max', 'runner_up_value'):
        if f.get(k) is None:
            raise ClaimError(f'{f["id"]} does not carry its {k.replace("_", " ")}, so the mark cannot be checked against the path and the record')
    v, runner = float(f['value']), float(f['runner_up_value'])
    if _level(v, runner):
        raise ClaimError(f'the record ties with {f.get("runner_up") or "another year"}, so it is not the highest')
    values = [v, runner] + ([float(f['beyond_value'])] if f.get('beyond') and not _level(v, f['beyond_value']) else [])
    for step in _ladder('pct', values, p):
        text = figure('pct', v, step)
        if any(figure('pct', o, step) == text for o in values[1:]):
            continue
        shown = float(text.rstrip('%').replace(',', '')) / 100
        if f.get('year'):
            if float(f['year_value']) < shown - 1e-12:
                continue
        elif float(f['path_max']) >= shown - 1e-12:
            continue
        return text, step
    raise ClaimError(f'the mark cannot be printed apart from the years of the record and true of the path at this precision ({figure("pct", v, p)})')


def _t_crossing(fs, p):
    f = _one(fs)
    _need(f, ('crossing',), None, 'crossing')
    if f.get('year') and f.get('base_value') is not None and float(f['base_value']) >= float(f['value']):
        # "Reaches" asserts a rise to the mark; a base year that already stands at it has nothing to reach.
        raise ClaimError(f'{f["id"]}: the last reported year already stands at the mark, so the path does not reach it')
    mark, step = _crossing_mark(f, p)
    words = f['mark']
    if f.get('beyond'):
        words = words.rstrip(')') + _beyond_tail(f, p, step) + ')' if words.endswith(')') else words + _beyond_tail(f, p, step)
    lead = _lead(_cond(f))
    if f.get('year'):
        return [_s(lead, _np(f), _verb(f, 'reached', 'reaches'), mark + ',', words + ',', 'in', f['year'])]
    return [_s(lead, _np(f), _verb(f, 'stayed below', 'stays below'), mark + ',', words + ',', 'through', f['last'])]


def _t_count(fs, p):
    f = _one(fs)
    _need(f, ('level',), ('count',), 'count')
    n = int(round(float(f['value'])))
    noun = f['noun'] if n != 1 else f.get('singular', f['noun'])
    who = f.get('subject') or 'the source'
    verb = _verb(f, 'reported', 'reports')
    items = f.get('items') or []
    listed = (': ' + _list(items)) if items and len(items) == n and n <= 4 else ''
    return [_s(who, verb, n, noun, f['when'], _cond(f)) + listed, _s(_lead(f['when']), who, verb, n, noun, _cond(f)) + listed if f['when'] else None]


CLAIM_TYPES = {'level': _t_level, 'count': _t_count, 'change': _t_change, 'growth_rate': _t_growth_rate, 'share': _t_share, 'ratio': _t_ratio,
               'average': _t_average, 'median': _t_median, 'total': _t_total, 'effect': _t_effect, 'compare': _t_compare, 'gap': _t_gap,
               'values': _t_values, 'rank': _t_rank, 'extreme': _t_extreme, 'range': _t_range, 'since': _t_since,
               'streak': _t_streak, 'only': _t_only, 'requirement': _t_requirement, 'crossing': _t_crossing}


# The last guard: a phrasing that would not read (two determiners in a row, a slot left empty, a preposition before a
# verb or a stop, a broken possessive) is never offered. The grammar above is built so this never fires on the five
# companies; the test sweep counts both.
_GARBLED = (('doubled determiner', re.compile(r"\b(the|a|an|our|its|their)\s+(the|a|an|our|its|their)\b", re.I)),
            ('doubled word', re.compile(r'\b([A-Za-z]+) \1\b')),
            ('dangling preposition', re.compile(r'\b(of|by|at|in|to|from|with|than|for|on|and|as)\s*(,|;|:|$)')),
            ('empty slot', re.compile(r"\b(by|of|than|at|from|with|for|to|the|its)\s+(is|are|was|were|has|had|rose|fell|rises|falls|grew|grows)\b")),
            ('broken possessive', re.compile(r"(\b\w+s's\b|'s'|'')")),
            ('punctuation', re.compile(r'(\s[,;:.)]|,\s*,|\(\s|,\s*\.)')),
            ('number agreement', re.compile(r'(?<![\d.,])1 (points|years|fiscal years|months|changes|companies|segments)\b')),
            ('repeated time phrase', re.compile(r'\ba year a year\b')))


@functools.lru_cache(maxsize=65536)
def garbled(text):
    """Why a composed sentence would not read, or None. A pure function of the text, so it is remembered."""
    for name, rx in _GARBLED:
        m = rx.search(text)
        if m:
            return f'{name} ("{m.group(0)}")'
    if text.count('(') != text.count(')'):
        return 'unbalanced parentheses'
    if text[:1].islower():
        return 'lower-case start'
    return None


def _record_facts(exhibit):
    if isinstance(exhibit, Exhibit):
        return (exhibit.facts, exhibit.key, None) if exhibit.available else (None, exhibit.key, exhibit.reason)
    if isinstance(exhibit, dict):
        return (exhibit['facts'], exhibit.get('key'), None) if exhibit.get('status') == 'available' else (None, exhibit.get('key'), exhibit.get('reason'))
    return list(exhibit), '', None


_CELL = re.compile(r'^\(?[+-]?\$?([\d,]+(?:\.(\d+))?)(B|M|%|x| pts| bp)?\)?$')
_LABEL_TOKEN = re.compile(r'(?<![\w.])(\()?([+-]?\$?)(\d[\d,]*)(?:\.(\d+))?(%|x|B|T)?(?![\w])')


def _exhibit_data(exhibit):
    if isinstance(exhibit, Exhibit):
        return exhibit.data
    return exhibit.get('data') if isinstance(exhibit, dict) else None


def _table_cells(exhibit, f):
    """[(printed number, decimals, scale, q0)] of the table cells that print this very value, and the decimals q0 the house
    default would print it at; [] when the table holds it nowhere or the figure is not one a table cell prints."""
    data = _exhibit_data(exhibit)
    value = f.get('value')
    unit = f.get('unit')
    if not data or f.get('kind') not in ('level', 'extreme') or not isinstance(value, (int, float)) or f.get('places') is not None or f.get('delta') or f.get('spread'):
        return []
    if unit not in ('pct', 'x', 'usd', 'usdB', 'usd_per_share'):
        return []
    v = abs(float(value))
    if unit == 'usd' and v >= 1e9:
        q0 = 1
    elif unit == 'usd' and v >= 1e6:
        q0 = 0
    else:
        q0 = _default_places(unit, v)
    columns = [str(c) for c in data.get('columns') or []]
    out = []
    for row in data.get('rows') or []:
        for j, cell in enumerate(row):
            text = (cell.text() if hasattr(cell, 'text') else str(cell)).replace('*', '').strip()
            m = _CELL.match(text)
            if not m:
                continue
            num, dec, suffix = float(m.group(1).replace(',', '')), len(m.group(2) or ''), m.group(3) or ''
            head = columns[j] if j < len(columns) else ''
            if unit in ('usd', 'usdB'):
                scale = 1e9 if (suffix == 'B' or '$B' in head or '$B' in (columns[0] if columns else '')) else (1e6 if suffix == 'M' else None)
            elif unit == 'pct':
                scale = 0.01 if suffix == '%' else None
            elif unit == 'x':
                scale = 1.0 if suffix == 'x' else None
            else:
                scale = 1.0 if '$' in text else None
            if not scale:
                continue
            if round_half(v, dec, 1 / scale) != decimal.Decimal(str(num)).quantize(decimal.Decimal(1).scaleb(-dec)):
                continue   # this cell does not print this value
            out.append((num, dec, 1 / scale, q0, v))
    return out


def table_decimals(exhibit, f):
    """The decimals the exhibit's table prints a fact's figure at, when a title printed at the house default would read as
    another figure beside that cell (a cell 23.5x with a title 23x: the reader rounds the cell to 24x), or as zero beside a
    cell that is not zero ($0.0B beside 0.04); else None.

    A title is never finer than its table, and it is never coarser where coarsening changes the reading: the figure is
    then printed at the table's decimals. Found from the cells that print this very value."""
    need = None
    for num, dec, scale, q0, v in _table_cells(exhibit, f):
        if dec <= q0:
            continue
        if round_half(num, q0) != round_half(v, q0, scale) or not round_half(v, q0, scale):   # another figure, or one that prints as zero
            need = dec if need is None else max(need, dec)
    return need


def table_coarsest(exhibit, f):
    """The fewest decimals the table prints a fact's figure at (None where no cell prints it)."""
    decs = [dec for _, dec, _, _, _ in _table_cells(exhibit, f)]
    return min(decs) if decs else None


def compose_title(exhibit, claim):
    """Write a takeaway title from a claim (see ``TITLE_DOC``). Returns a ``Title``; nothing in it is the writer's words."""
    title = Title(claim)
    bad = title.problems.append
    facts, key, reason = _record_facts(exhibit)
    if facts is None:
        bad(f'Exhibit {key} is skipped: {reason}')
        return title
    if not isinstance(claim, dict):
        bad('a claim is a dict: {"type": ..., "facts": [...]}')
        return title
    extra = sorted(set(claim) - set(CLAIM_KEYS))
    if extra:
        bad(f'a claim holds only {", ".join(CLAIM_KEYS)}; not {", ".join(extra)}')
    kind, ids = claim.get('type'), claim.get('facts')
    if kind not in CLAIM_TYPES:
        bad(f'"{kind}" is not a claim type; use one of {", ".join(CLAIM_TYPES)}')
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
        bad('name the facts as a list of fact ids')
        ids = []
    precision = claim.get('precision')
    if precision is not None and (isinstance(precision, bool) or not isinstance(precision, int) or not 0 <= precision <= 2):
        bad('precision is a whole number from 0 to 2')
    variant = claim.get('variant')
    if variant is not None and (isinstance(variant, bool) or not isinstance(variant, int) or variant < 0):
        bad('variant is a whole number from 0')
    by_id = {f['id']: f for f in facts}
    cited = []
    for i in ids:
        if i not in by_id:
            bad(f'no fact "{i}" in this exhibit')
        else:
            cited.append(by_id[i])
    if len(set(ids)) != len(ids):
        bad('a fact is named twice')
    if title.problems:
        return title
    if any(f['kind'] == 'term' or 'noun' not in f for f in cited):
        bad('a fact without a claim frame cannot be cited')
        return title
    # A table that quotes amounts in billions has its figures told in billions ("$0.3B", as the cell says), whatever the size.
    cited = [dict(f, unit=f['figure_unit']) if f.get('figure_unit') and f.get('unit') == 'usd' else f for f in cited]
    # Where the house default would print a figure coarser than its cell and the cell, rounded to that, reads as another figure
    # (cell 23.5x, title 23x), the figure is printed at the table's decimals.
    exact = {f['id']: table_decimals(exhibit, f) for f in cited}
    needed = [n for n in exact.values() if n is not None]
    if needed and len(cited) > 1:
        # Figures set side by side are printed at one precision: where another figure's table prints it coarser, the claim
        # would print that figure finer than its table, so no claim is made on the pair.
        for f in cited:
            coarsest = None if exact[f['id']] is not None else table_coarsest(exhibit, f)
            if coarsest is not None and coarsest < max(needed):
                bad(f'{f["id"]} is printed at {coarsest} decimals in the table, and the figure beside it needs {max(needed)}; '
                    f'one sentence cannot print both at their tables\' decimals')
                return title
    cited = [dict(f, places=exact[f['id']]) if exact[f['id']] is not None else f for f in cited]
    if precision is None:
        # Each figure is printed at the precision its own table prints (the facts carry it), never at more.
        placed = [f['places'] for f in cited if f.get('places') is not None]
        precision = min(placed) if placed else None
    else:
        # A writer's precision may coarsen a figure but never makes it finer than its table: the table's decimals where the
        # fact carries them, else the house default for the figure.
        ceiling = [f['table_places'] if f.get('table_places') is not None else
                   (f['places'] if f.get('places') is not None else
                    _default_places(f['unit'], f['value']) if f.get('kind') != 'change' and isinstance(f.get('value'), (int, float)) and f.get('unit') in ('pct', 'x', 'ratio', 'usd', 'usdB', 'usd_per_share') else None)
                   for f in cited]
        ceiling = [c for c in ceiling if c is not None]
        if ceiling:
            precision = min(precision, min(ceiling))
    try:
        phrasings = [t for t in CLAIM_TYPES[kind](cited, precision) if t]
    except ClaimError as error:
        bad(str(error))
        return title
    # A caveat a fact carries (a change across changes of segment basis) is said in every sentence that cites it.
    caveats = list(dict.fromkeys(f['caveat'] for f in cited if f.get('caveat')))
    phrasings = [t + ''.join(f', {c}' for c in caveats if c not in t) for t in phrasings]
    phrasings = list(dict.fromkeys(phrasings))
    unread = [(t, garbled(t)) for t in phrasings]
    phrasings = [t for t, why in unread if not why]
    if not phrasings:
        bad(f'the sentence would not read: {unread[0][1]}' if unread else 'no sentence can be composed from these facts')
        return title
    title.variants = len(phrasings)
    if variant is None:
        variant = zlib.crc32(f'{key}|{kind}|{",".join(ids)}'.encode('utf-8')) % len(phrasings)
    elif variant >= len(phrasings):
        bad(f'this claim has {len(phrasings)} phrasings; variant runs from 0 to {len(phrasings) - 1}')
        return title
    title.variant, title._text, title.facts = variant, phrasings[variant], list(ids)
    return title


def exhibit_title(exhibit, claim_type, fact_ids, noun_phrase=None, variant=None, precision=None):
    """The writer stage's call, kept callable: ``exhibit_title(exhibit, claim_type, fact_ids, noun_phrase)``.

    It is ``compose_title(exhibit, {"type": claim_type, "facts": fact_ids, ...})``. ``noun_phrase`` is accepted only
    when it is the cited facts' own noun (or None): the noun comes from the facts, so a writer's words cannot name
    another line ("net margin" for an operating margin). Any other noun phrase is refused with the facts' noun named.
    """
    claim = {'type': claim_type, 'facts': list(fact_ids) if isinstance(fact_ids, (list, tuple)) else [fact_ids]}
    if variant is not None:
        claim['variant'] = variant
    if precision is not None:
        claim['precision'] = precision
    title = compose_title(exhibit, claim)
    if noun_phrase is not None and title.ok:
        facts, _, _ = _record_facts(exhibit)
        nouns = {f.get('noun') for f in facts or () if f['id'] in claim['facts']}
        if str(noun_phrase).strip().lower() not in {str(n).lower() for n in nouns if n}:
            title.problems.append(f'the noun comes from the facts ({", ".join(sorted(str(n) for n in nouns if n))}), '
                                  f'not from the writer ("{noun_phrase}"); drop noun_phrase')
    return title


def candidate_claims(exhibit, precision=None):
    """Every claim the exhibit supports, each with its sentence: [{'claim': {...}, 'text': ...}]."""
    facts, key, _ = _record_facts(exhibit)
    if not facts:
        return []
    out = []

    def attempt(kind, ids):
        claim = {'type': kind, 'facts': ids}
        if precision is not None:
            claim['precision'] = precision
        title = compose_title(exhibit, claim)
        if title.ok:
            out.append({'claim': claim, 'text': title.text})
    for f in facts:
        if f['kind'] == 'term' or 'noun' not in f:
            continue
        if f['kind'] == 'level':
            attempt('change' if f.get('delta') else _MEASURE_TYPE[f['measure']], [f['id']])
        elif f['kind'] == 'extreme':
            attempt('extreme' if f.get('among') in _TIME_AMONG else 'rank', [f['id']])
        else:
            attempt(_MEASURE_TYPE.get(f['kind'], f['kind']), [f['id']])
    extremes = [f for f in facts if f['kind'] == 'extreme']
    for hi in extremes:
        for lo in extremes:
            if hi['which'] == 'highest' and lo['which'] == 'lowest' and hi['metric'] == lo['metric'] and hi.get('span') == lo.get('span'):
                attempt('range', [lo['id'], hi['id']])
    groups = {}
    for f in facts:
        if f['kind'] == 'level' and 'noun' in f:
            groups.setdefault((f['noun'], f['unit'], f['measure'], f.get('part'), f.get('of')), []).append(f)
    for members in groups.values():
        for i, a in enumerate(members):
            for b in members[i + 1:i + 3]:
                attempt('compare', [a['id'], b['id']])
                attempt('gap', [a['id'], b['id']])
        if 2 <= len(members) <= 4:
            attempt('values', [f['id'] for f in members])
    return out


def bind_title(exhibit, template):
    """Retired: titles are composed from claims (``compose_title``). Only bare placeholders, "{id}", are accepted."""
    title = Title({'template': template})
    facts, key, reason = _record_facts(exhibit)
    if facts is None:
        title.problems.append(f'Exhibit {key} is skipped: {reason}')
        return title
    by_id = {f['id']: f for f in facts}
    rest = re.sub(r'\{[a-z0-9_]+\}', '', str(template))
    if re.search(r'[^\s,;]', rest) or not re.search(r'\{[a-z0-9_]+\}', str(template)):
        title.problems.append('bind_title is retired: compose the title from a claim with compose_title(exhibit, claim); '
                              'only bare placeholders such as {fact_id}, with no words, are accepted here')
        return title
    parts = []
    for m in re.finditer(r'\{([a-z0-9_]+)\}|([^{}]+)', str(template)):
        if m.group(1):
            f = by_id.get(m.group(1))
            if f is None or f['kind'] not in ('level', 'change', 'extreme', 'since', 'rank'):
                title.problems.append(f'no figure "{m.group(1)}" in this exhibit')
                continue
            title.facts.append(f['id'])
            parts.append(_amount(f['unit'], f['value']))
        else:
            parts.append(m.group(2))
    if not title.problems:
        title._text = ''.join(parts)
    return title


# ---------------------------------------------------------------- inputs
_SUFFIX = re.compile(r'[,.]?\s+(?:inc|incorporated|corp|corporation|co|company|ltd|limited|plc|n\.?v|s\.?a|ag|se|com|'
                     r'holdings?|group)\.?$', re.I)
MONTHS = ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October',
          'November', 'December')


def short_name(issuer, text=None):
    """A company name as prose uses it: 'MICROSOFT CORP' is Microsoft, 'COCA COLA CO' Coca-Cola (with filing text)."""
    if not issuer:
        return None
    name = re.sub(r'\s*/[A-Za-z]+/?\s*$', '', str(issuer).strip())
    upper = name.isupper()
    previous = None
    while previous != name:
        previous, name = name, _SUFFIX.sub('', name).strip()
    name = re.sub(r'^the\s+', '', name, flags=re.I)
    if upper:
        name = ' '.join(token if len(token) <= 2 else token.capitalize() for token in name.split())
    if text:
        pattern = r'(?<![\w])' + r'[\s-]+'.join(re.escape(token) for token in name.split()) + r'(?![\w])'
        spellings = {}
        for match in re.finditer(pattern, text, re.I):
            found = match.group(0)
            if found[:1].isupper() and not found.isupper():
                spellings[found] = spellings.get(found, 0) + 1
        if spellings:
            name = max(spellings, key=spellings.get)
    return name


def long_date(day):
    day = date.fromisoformat(str(day)[:10])
    return f'{MONTHS[day.month - 1]} {day.day}, {day.year}'


def peer_close(inp, company=None):
    """The comparison date can fall before the opening bell, on a weekend or on a holiday."""
    cutoff = inp.records['peers']['valuation_date']
    companies = [company] if company is not None else [r for r in inp.peers_included() if r['ticker'] != inp.ticker]
    dates = {((r.get('figures') or {}).get('price') or {}).get('as_of') for r in companies}
    if len(dates) == 1:
        day = next(iter(dates))
        if isinstance(day, str) and day and day <= cutoff:
            return f'at the {long_date(day)} close'
    noun = 'close' if company is not None else 'closes'
    return f'at the latest {noun} on or before {long_date(cutoff)}'


def month_label(day):
    day = date.fromisoformat(str(day)[:10])
    return f'{MONTHS[day.month - 1]} {day.year}'


def _load(value):
    if value is None or isinstance(value, dict):
        return value
    with open(value, encoding='utf-8') as handle:
        return json.load(handle)


class Inputs:
    """One company's records for the catalog, with the helpers every builder uses."""

    def __init__(self, valuation, assumptions=None, sources=None, history=None, peers=None, prices=None, dossier=None,
                 evidence=(), names=None, index_prices=None):
        valuation, assumptions, history, peers, prices, dossier, index_prices = (_load(x) for x in (valuation, assumptions, history, peers,
                                                                                                  prices, dossier, index_prices))
        sources = _load(sources) if not isinstance(sources, list) else sources
        if not isinstance(valuation, dict) or 'scenarios' not in valuation:
            raise ExhibitError('valuation.json with scenarios is required')
        self.records = {'valuation': valuation, 'assumptions': assumptions, 'sources': sources, 'history': history,
                        'peers': peers, 'prices': prices, 'index_prices': index_prices}
        self.docs = {name: Doc(name, data) for name, data in self.records.items() if data is not None}
        self.v, self.a = self.docs['valuation'], self.docs.get('assumptions')
        self.hd, self.pd, self.xd = self.docs.get('history'), self.docs.get('peers'), self.docs.get('prices')
        self.ixd = self.docs.get('index_prices')
        self.dossier, self.evidence, self.names = dossier, list(evidence or ()), dict(names or {})
        self.text = self._filing_text()
        self.ticker = (peers or {}).get('subject') or (prices or {}).get('symbol')
        subject = self.peer(self.ticker) if self.ticker else None
        issuer = (subject or {}).get('issuer') or (history or {}).get('entity')
        self.name = self.names.get(self.ticker) or short_name(issuer, self.text) or self.ticker or 'The company'
        self.currency = valuation.get('currency', 'USD')
        self.price = self.v.num('market_price')
        self.price_date = ((assumptions or {}).get('input_dates', {}).get('market_price', {}).get('observed_at')
                           or valuation.get('valuation_date'))[:10]
        self._calendar()

    @classmethod
    def load(cls, run_dir, history=None, peers=None, prices=None, dossier=None, evidence=(), names=None, index_prices=None):
        run = Path(run_dir)
        need = lambda name: _load(str(run / name)) if (run / name).exists() else None
        return cls(need('valuation.json'), need('assumptions.json'), need('sources.json'), history, peers, prices,
                   dossier, evidence, names, index_prices)

    def _filing_text(self):
        parts = []
        for doc in (self.dossier or {}).get('documents', []):
            if doc.get('role') in ('annual_report', 'latest_annual_report', '10-K') or doc.get('form') in ('10-K', '20-F'):
                parts += [section.get('text', '') for section in doc.get('sections', [])]
        for source in self.records.get('sources') or []:
            data = source.get('data') if isinstance(source, dict) else None
            if isinstance(data, dict) and source.get('kind') in ('sec_filing', 'issuer_release'):
                parts += [item.get('text', '') for item in data.get('excerpts') or [] if isinstance(item, dict)]
        return '\n'.join(parts)[:2_000_000]

    def _calendar(self):
        history = self.records['history'] or {}
        self.fiscal_years = [row for row in history.get('fiscal_years') or [] if row.get('fiscal_year') is not None]
        end = ((self.records['assumptions'] or {}).get('input_dates', {}).get('revenue', {}) or {}).get('end_date')
        self.base_end = end
        rows = [row for row in self.fiscal_years if not end or row['end'] <= end]
        # The record shown is the fifteen fiscal years the workbook's Historicals sheet shows (workbook_data.Years); a
        # year held before them (the run collects sixteen, the first as the opening year for averages) is used only to
        # check a record against the full record held (rule 10), never shown or summed.
        held = [row['fiscal_year'] for row in rows]
        self.years = held[-DISPLAY_YEARS:]
        self.years_before = held[:-DISPLAY_YEARS]
        self.ends = {row['fiscal_year']: row['end'] for row in rows}
        self.base_fy = self.years[-1] if self.years else (int(end[:4]) if end else None)
        month = int((end or (rows[-1]['end'] if rows else '2000-12-31'))[5:7])
        self.calendar_year = month == 12
        self.horizon = len(self.v.raw('scenarios', 'base', 'cashflows') or [])

    def fy(self, year):
        return str(year) if self.calendar_year else f'FY{year}'

    def forecast_fy(self, t):
        """Label of forecast year t (1-based)."""
        return self.fy(self.base_fy + t) if self.base_fy else f'Year {t}'

    # Records
    def h(self, line, year, split=False):
        if not self.hd:
            return None
        if split:
            value = self.hd.num('annual', 'lines', line, 'values_split_adjusted', str(year))
            if value is not None:
                return value
        return self.hd.num('annual', 'lines', line, 'values', str(year))

    def series(self, line, years=None, split=False):
        return [self.h(line, y, split) for y in (years or self.years)]

    def peer(self, ticker):
        for record in (self.records.get('peers') or {}).get('companies') or []:
            if record.get('ticker') == ticker:
                return record
        return None

    def peers_included(self):
        return [c for c in (self.records.get('peers') or {}).get('companies') or [] if c.get('status') == 'included']

    def p(self, ticker, *path):
        return self.pd.num('companies', {'ticker': ticker}, *path) if self.pd else None

    def peer_history_value(self, ticker, field, index=-1):
        """(value, reason) for a peer-history field; an unavailable lease-interest figure is never read as zero."""
        record = self.peer(ticker) or {}
        rows = (record.get('history') or {}).get('rows') or []
        if not rows:
            return None, 'no peer history row is available'
        try:
            row = rows[index]
        except IndexError:
            return None, 'the requested peer history row is unavailable'
        value = row.get(field)
        if value is None:
            return None, row.get(field + '_reason') or f'{field.replace("_", " ")} is not available'
        if field == 'operating_lease_interest' and value == 0:
            # A zero beside a positive operating lease liability is an absence (the filing gave no discount rate; an
            # older run stored 0.0 for it), never "no interest": the liability is the company's own evidence.
            liability = row.get('operating_lease_liability')
            if liability is None and index in (-1, len(rows) - 1):
                liability = ((record.get('figures') or {}).get('operating_lease_liabilities') or {}).get('value')
            if isinstance(liability, (int, float)) and liability > 0:
                return None, row.get(field + '_reason') or 'the filing gives no operating lease discount rate'
        return value, None

    def peer_name(self, ticker):
        if ticker == self.ticker:
            return self.name
        record = self.peer(ticker) or {}
        return self.names.get(ticker) or short_name(record.get('issuer'), self.text) or ticker

    def scenario(self, name='base'):
        return self.v.raw('scenarios', name) or {}

    def cf(self, scenario, t, field):
        """Field of forecast year t (1-based) in a scenario's cash flows."""
        return self.v.num('scenarios', scenario, 'cashflows', t - 1, field)

    def possessive(self):
        return self.name + ("'" if self.name.endswith('s') else "'s")

    def history_span(self, years=None):
        years = years or self.years
        return f'{self.fy(years[0])} to {self.fy(years[-1])}'

    # Classification
    def sic(self):
        subject = self.peer(self.ticker) if self.ticker else None
        try:
            return int((subject or {}).get('sic'))
        except (TypeError, ValueError):
            return None

    def scope_category(self):
        """The category the scope gate (``history.filer_scope``) gave the filer, kept with its history or its peer record; None
        when the inputs hold no gate result."""
        for record in (self.records.get('history') or {}, (self.peer(self.ticker) if self.ticker else None) or {}):
            scope = record.get('filer_scope')
            if isinstance(scope, dict) and scope.get('category'):
                return scope['category']
        return None

    def is_financial(self):
        """A filer whose debt is part of its operations (a bank, a lender, a broker, an insurer): enterprise value is not meaningful.

        The scope gate decides, from what the company files: an operating company with a finance SIC code (a payments
        processor, an exchange operator) is operating, and its debt, ROIC and enterprise value are read as any operating
        company's. Without a gate result the history's own issuer kind decides, and the SIC code (6000-6411) only where that is absent too."""
        category = self.scope_category()
        if category is not None:
            return category in ('bank', 'insurer', 'financial_layout')
        # No gate result held: the history's own reading of the filer (issuer_kind) is the next answer, then the SIC range.
        for record in (self.records.get('history') or {}, (self.peer(self.ticker) if self.ticker else None) or {}):
            kind = record.get('issuer_kind')
            if isinstance(kind, dict) and isinstance(kind.get('financial'), bool):
                return kind['financial']
        sic = self.sic()
        return sic is not None and 6000 <= sic <= 6411


# ---------------------------------------------------------------- source lines
SCENARIO_NAMES = {'bear': 'Pessimistic', 'base': 'Base', 'bull': 'Optimistic'}


def sheets_phrase(sheets):
    sheets = list(dict.fromkeys(sheets))
    if not sheets:
        return ''
    if len(sheets) == 1:
        return f'Model sheet: {sheets[0]}.'
    return 'Model sheets: ' + ', '.join(sheets[:-1]) + ' and ' + sheets[-1] + '.'


def source_line(inp, documents, sheets, note=None, span=None):
    """'Source: <who published the figures>. <note> Model sheet: X.' from document keys and free phrases.

    ``span`` is the years the exhibit uses: a list of fiscal years, or (first label, last label); the filings
    are named for those years only (one year: "annual report for FY2026").
    """
    phrases = []
    if span is None:
        years_text = inp.history_span()
    elif isinstance(span, tuple):
        years_text = span[0] if span[0] == span[1] else f'{span[0]} to {span[1]}'
    else:
        years_text = inp.fy(span[0]) if len(span) == 1 else f'{inp.fy(span[0])} to {inp.fy(span[-1])}'
    single = (isinstance(span, tuple) and span[0] == span[1]) or (isinstance(span, list) and len(span) == 1)
    reports = 'annual report' if single else 'annual reports'
    for item in documents:
        if item == 'filings':
            phrases.append(f"{inp.possessive()} {reports}, {years_text}, as reported to the SEC")
        elif item == 'segment_note':
            phrases.append(f"{inp.possessive()} {reports}, segment note, {years_text}")
        elif item in ('peers', 'peers_latest', 'peers_history', 'peers_both'):
            # 'peers': the latest fiscal year and prices; 'peers_latest': the latest year only;
            # 'peers_history': the annual reports over the span shown; 'peers_both': both, no prices.
            day = (inp.records.get('peers') or {}).get('valuation_date')
            span = "each company's annual reports for its last fifteen fiscal years" if item in ('peers_history', 'peers_both') else None
            latest = "each company's annual report for its latest fiscal year"
            text = {'peers': latest, 'peers_latest': latest, 'peers_history': span, 'peers_both': span}[item] + ', as reported to the SEC'
            if item == 'peers' and day:
                text += f'; peer prices {peer_close(inp)} from Yahoo Finance'
            phrases.append(text)
        elif item == 'model':
            phrases.append(f"the model of {inp.name}, valued {long_date(inp.v.raw('valuation_date'))}")
        elif item == 'rates':
            phrases.append("Damodaran's monthly implied equity risk premium and matched Treasury rate")
        elif item == 'prices':
            phrases.append('Yahoo Finance closing prices, split-adjusted')
        elif item == 'buybacks':
            phrases.append(f"{inp.possessive()} 10-K share repurchase disclosures, as reported to the SEC")
        else:
            phrases.append(item)
    text = 'Source: ' + '; '.join(phrases) + '.'
    if note:
        text += ' ' + note.rstrip('.') + '.'
    return (text + ' ' + sheets_phrase(sheets)).strip()


# ---------------------------------------------------------------- recalculated cases
class Cases:
    """Full recalculations of the saved plan through the engine's own ``valuation.evaluate``.

    The plan is made explicit once (``valuation.materialize``: growth and margin paths per
    scenario, the segment forecast folded in) and must reproduce every scenario's value in
    ``valuation.json`` before any case is run. A case spec changes one scenario:

        {"scenario": "base" | "bear" | "bull",
         "terminal_roic": {"value", "trace"} (a fixed return on new capital after the forecast),
         "rates": {"risk_free_rate": {...}, "equity_risk_premium": {...}, "basis": "plan" | "median" | "month:YYYY-MM-01"},
         "margins": {"shape": "level" | "ramp", "added": {...}} | {"held": {...}},
         "margins_from": "base" (another scenario's margin path),
         "growth_added": {...}}

    Rates move as the engine's own rate rows move them: the pretax debt cost moves with the
    Treasury rate, terminal growth follows the Treasury rate, and a terminal return that
    follows the rate follows the new terminal rate. "level" adds the same amount to every
    year's margin; "ramp" adds an amount that grows evenly, nothing in year 1 and all of it in the
    last year, to the margins of the scenario, which keep their own year-to-year shape (the margin is then held). Parameters are {"value", "trace"} so that every
    input of a case is traced too.
    """

    # market_price is dropped too: with it the engine also solves the reverse DCF, the implied return, the price
    # requirements and the convention panel on every case (thousands of projections), and no exhibit or trace reads any
    # of them. A case reads only a scenario's value per share and enterprise value, which the price does not touch.
    DROP = ('operating_model', 'counterfactuals', 'monitoring', 'repurchase_tests', 'rate_history', 'beta_cross_checks', 'market_price')

    def __init__(self, assumptions, valuation):
        from . import valuation as engine
        self.engine, self.cache, self.evaluations = engine, {}, 0
        if not isinstance(assumptions, dict):
            raise ExhibitError('assumptions.json is needed to recalculate cases')
        plan = engine.materialize(copy.deepcopy(assumptions))[0]
        self.plan = {k: v for k, v in plan.items() if k not in self.DROP and not k.startswith('_')}
        self.rate_spec = self.plan.get('discount_rate') if isinstance(self.plan.get('discount_rate'), dict) else None
        result = self.evaluate({})
        for name, scenario in valuation['scenarios'].items():
            ours, theirs = result['scenarios'][name]['per_share_value'], scenario['per_share_value']
            if not math.isclose(ours, theirs, rel_tol=1e-9, abs_tol=1e-9):
                raise ExhibitError(f'the explicit plan gives {ours:.6f} for {name}, the run {theirs:.6f}')

    def capped(self, rf):
        """Whether a stated terminal growth of the plan exceeds the risk-free rate ``rf`` and so is capped at it in a case at those rates."""
        return any(s.get('terminal_growth') is not None and float(s['terminal_growth']) > rf + self.engine.GROWTH_CAP_TOLERANCE
                   for s in self.plan['scenarios'].values())

    @staticmethod
    def _value(param):
        return param['value'] if isinstance(param, dict) else float(param)

    def plan_for(self, spec):
        plan = copy.deepcopy(self.plan)
        name = spec.get('scenario', 'base')
        scenario = plan['scenarios'][name]
        if spec.get('terminal_roic') is not None:
            scenario.pop('terminal_roic_basis', None)
            scenario['terminal_roic'] = self._value(spec['terminal_roic'])
            scenario['terminal_roic_follows_rate'] = False
        if spec.get('rates') is not None:
            if self.rate_spec is None:
                raise ExhibitError('the plan has no dated discount-rate build to move')
            rate = plan['discount_rate']
            rf, erp = self._value(spec['rates']['risk_free_rate']), self._value(spec['rates']['equity_risk_premium'])
            old = rate['risk_free_rate']['value']
            # The engine's own rate-regime rule: a stated terminal growth above the new risk-free rate is capped at it.
            for each in plan['scenarios'].values():     # the engine values every scenario at the new rates
                if each.get('terminal_growth') is not None and float(each['terminal_growth']) > rf + self.engine.GROWTH_CAP_TOLERANCE:
                    each['terminal_growth'] = rf
            rate['risk_free_rate'] = dict(rate['risk_free_rate'], value=rf)
            rate['equity_risk_premium'] = dict(rate['equity_risk_premium'], value=erp)
            rate['pretax_cost_of_debt'] = dict(rate['pretax_cost_of_debt'], value=rate['pretax_cost_of_debt']['value'] + rf - old)
        if spec.get('margins_from'):
            # Another scenario's margin path, the rest of this scenario kept: how much of a scenario's value is its margins.
            scenario['ebit_margins'] = list(self.plan['scenarios'][spec['margins_from']]['ebit_margins'])
        margins = spec.get('margins')
        if margins:
            base = list(scenario['ebit_margins'])
            n = len(base)
            if 'held' in margins:
                scenario['ebit_margins'] = [self._value(margins['held'])] * n
            else:
                added = self._value(margins['added'])
                steps = [1.0] * n if margins['shape'] == 'level' else [t / float(max(n - 1, 1)) for t in range(n)]
                scenario['ebit_margins'] = [m + added * w for m, w in zip(base, steps)]
            if float(scenario['ebit_margins'][-1]) <= 0:
                # The premise of a going-concern case fails on these inputs: the exhibit is skipped, not failed.
                raise Skip('the margin of the case is not positive in its last forecast year, so there is no going-concern terminal value to state')
        if spec.get('growth_added') is not None:
            scenario['growth_rates'] = [g + self._value(spec['growth_added']) for g in scenario['growth_rates']]
        return plan

    def evaluate(self, spec):
        key = json.dumps(spec, sort_keys=True, default=str)
        if key not in self.cache:
            self.evaluations += 1
            self.cache[key] = self.engine.evaluate(self.plan_for(spec))
        return self.cache[key]

    def value(self, spec, field='per_share_value'):
        """A case result as a traced leaf (default the scenario's value per share)."""
        spec = _clean_spec(spec)
        path = ['scenarios', spec.get('scenario', 'base'), field]
        return T(resolve(self.evaluate(spec), path), {'src': 'case', 'case': spec, 'path': path})

    def solve(self, spec, shape, target, low=-0.5, high=0.9):
        """Points added to the margin path ('level' or 'ramp') that make the case's value equal ``target``.

        Value is linear in the margin while every margin is positive, so a secant step from two
        recalculations lands on the answer; it is then proved by a third. Returns a traced leaf.
        """
        spec = _clean_spec(spec)
        target = lift(target)

        def at(added):
            trial = dict(spec, margins={'shape': shape, 'added': {'value': added}})
            return self.evaluate(trial)['scenarios'][spec.get('scenario', 'base')]['per_share_value']
        x0, x1 = 0.0, 0.01
        v0, v1 = at(x0), at(x1)
        for _ in range(12):
            if v1 == v0:
                raise ExhibitError('value does not move with the margin')
            x2 = x1 + (float(target) - v1) * (x1 - x0) / (v1 - v0)
            x2 = min(max(x2, low), high)
            v2 = at(x2)
            if abs(v2 - float(target)) <= max(5e-4, 1e-7 * abs(float(target))):
                return T(x2, {'src': 'solve', 'value': x2, 'case': spec, 'shape': shape, 'target': target.t})
            x0, v0, x1, v1 = x1, v1, x2, v2
        raise ExhibitError('no margin in range gives the price')


def param(value):
    """A case parameter that carries its trace."""
    value = lift(value)
    return {'value': float(value), 'trace': value.t}


def _clean_spec(spec):
    return {k: v for k, v in spec.items() if v is not None}


# ---------------------------------------------------------------- the catalog
GROUPS = (('history', 'The business and its record'), ('peers', 'Against the peers'),
          ('valuation', 'The forecast and the value'), ('evidence', 'Evidence tables from the filings'))


class Catalog:
    """Every exhibit for one company: available, skipped (with the reason) and rejected evidence tables."""

    def __init__(self, inputs, records, context=None):
        self.inputs, self.records, self.context = inputs, records, context
        self.by_key = {record.key: record for record in records}

    def __getitem__(self, key):
        return self.by_key[key]

    def __iter__(self):
        return iter(self.records)

    def available(self):
        return [r for r in self.records if r.available]

    def skipped(self):
        return [r for r in self.records if not r.available]

    def rendered(self):
        """{key: Chart or table dict} for ``report_html.render_report``."""
        return {r.key: r.render() for r in self.available()}

    def to_dict(self, traces=True):
        inp = self.inputs
        return {'schema': SCHEMA, 'company': inp.name, 'ticker': inp.ticker, 'valuation_date': inp.v.raw('valuation_date'),
                'base_fiscal_year': inp.base_fy, 'exhibits': [r.to_dict(traces) for r in self.records],
                'counts': {'available': len(self.available()), 'skipped': len(self.skipped())},
                'cases_recalculated': getattr(getattr(self.context, 'cases', None), 'evaluations', 0)}


def catalog(inputs, cases=True):
    """Build every generic exhibit (and the writer's evidence tables) for ``inputs``."""
    from .exhibit_catalog import BUILDERS, Context
    context = Context(inputs, cases)
    records = []
    for key, name, group, function in BUILDERS:
        try:
            record = function(inputs, context)
        except Skip as reason:
            record = skipped(key, name, str(reason))
        except Exception as error:  # noqa: BLE001 - one exhibit's fault must not stop the catalog; it is reported as failed
            record = skipped(key, name, f'could not be built: {type(error).__name__}: {str(error)[:200]}')
            record.status = 'failed'
        record.group = group
        records.append(record)
    universe = _names_universe(inputs, context, records)
    for record in records:
        if record.available:
            record.names, record.subject = universe, inputs.name
            for fact in record.facts:
                # What was reported is told in the past tense; the model, its cases and the price in the present.
                if fact.get('tense') is None:
                    fact['tense'] = 'present' if record.group == 'valuation' else 'past'
    for spec in inputs.evidence:
        record, problems = evidence_exhibit(spec, inputs)
        record.group = 'evidence'
        if record.available:
            record.names, record.subject = universe, inputs.name
        records.append(record)
    return Catalog(inputs, records, context)


def _names_universe(inp, ctx, records):
    """Every company, segment and scenario name the catalog uses."""
    names = {inp.name}
    for c in (inp.records.get('peers') or {}).get('companies') or []:
        names.add(inp.peer_name(c['ticker']))
    for seg in ctx.segments or []:
        names.add(seg['label'])
    for record in records:
        for fact in record.facts if record.available else ():
            if fact.get('subject'):
                names.add(fact['subject'])
    return sorted(n for n in names if n)


# ---------------------------------------------------------------- tracing
class Tracer:
    """Recomputes traces from the records alone; cases run through a fresh engine plan."""

    def __init__(self, records, evidence=()):
        self.records = records
        self.cases = None
        self.evidence = {spec.get('key'): spec for spec in evidence or ()}
        self.case_runs = 0

    def _cases(self):
        if self.cases is None:
            self.cases = Cases(self.records['assumptions'], self.records['valuation'])
        return self.cases

    def params(self, node, problems):
        if isinstance(node, dict):
            if set(node) >= {'value', 'trace'}:
                got = self.value(node['trace'], problems)
                if got is None or not math.isclose(got, node['value'], rel_tol=1e-9, abs_tol=1e-12):
                    problems.append(f'case input {node["value"]!r} does not match its trace ({got!r})')
            for v in node.values():
                self.params(v, problems)
        elif isinstance(node, list):
            for v in node:
                self.params(v, problems)

    def value(self, trace, problems):
        if 'c' in trace:
            return float(trace['c'])
        if 'op' in trace:
            args = [self.value(a, problems) for a in trace['a']]
            if any(a is None for a in args):
                return None
            try:
                return float(OPS[trace['op']](args))
            except ZeroDivisionError:
                problems.append('division by zero')
                return None
        src = trace.get('src')
        if src in RECORDS and 'agg' in trace:
            try:
                rows = resolve(self.records[src], trace['path'])
                return float(OPS[trace['agg']]([float(row[trace['column']]) for row in rows]))
            except (KeyError, IndexError, TypeError, ValueError) as error:
                problems.append(f'{src} column {trace["path"]}[{trace["column"]}] not found ({error})')
                return None
        if src in RECORDS:
            try:
                got = resolve(self.records[src], trace['path'])
            except (KeyError, IndexError, TypeError, ValueError) as error:
                problems.append(f'{src} path {trace["path"]} not found ({error})')
                return None
            if isinstance(got, bool) or not isinstance(got, (int, float)):
                problems.append(f'{src} path {trace["path"]} is not a number')
                return None
            return float(got)
        if src == 'case':
            self.params(trace['case'], problems)
            self.case_runs += 1
            return float(resolve(self._cases().evaluate(trace['case']), trace['path']))
        if src == 'solve':
            # The proof of a solved margin: recalculate at it and reach the target.
            self.params(trace['case'], problems)
            target = self.value(trace['target'], problems)
            spec = dict(trace['case'], margins={'shape': trace['shape'], 'added': {'value': trace['value']}})
            self.case_runs += 1
            reached = resolve(self._cases().evaluate(spec), ['scenarios', spec.get('scenario', 'base'), 'per_share_value'])
            if target is None or abs(reached - target) > max(1e-3, 1e-6 * abs(target)):
                problems.append(f'solved margin {trace["value"]:.6f} gives {reached:.4f}, not the target {target}')
            return float(trace['value'])
        if src == 'evidence':
            spec = self.evidence.get(trace['key'])
            if spec is None:
                problems.append(f'evidence table {trace["key"]} not supplied')
                return None
            r, c = trace['cell']
            return float(spec['rows'][r]['cells'][c]['value'])
        problems.append(f'unknown trace {trace}')
        return None

    def number(self, trace, problems):
        return self.value(trace, problems)


def _locate(record, where):
    tokens = re.findall(r'\[(\d+)\]|\.?([A-Za-z_][A-Za-z0-9_]*)', where)
    node = record
    for index, name in tokens:
        node = node[int(index)] if index else node[name]
    return node


_YEAR_LABEL = re.compile(r'^(?:FY)?(\d{4})$')


def _label_year(label):
    m = _YEAR_LABEL.match(re.sub(r'[*]', '', str(label or '')).strip())
    return int(m.group(1)) if m else None


def _trace_years(trace, base_fy, out=None):
    """The fiscal years a trace reads: history and segment values by year, fiscal-year-end prices, forecast cash flows."""
    out = set() if out is None else out
    if not isinstance(trace, dict):
        return out
    path = trace.get('path') or []
    src = trace.get('src')
    if src == 'history' and len(path) >= 2 and path[-2] in ('values', 'values_split_adjusted') and str(path[-1]).isdigit():
        out.add(int(path[-1]))
    elif src in ('prices', 'index_prices') and len(path) >= 2 and path[0] == 'closes' and str(path[1]).isdigit():
        out.add(int(path[1]))
    elif src == 'valuation' and base_fy and 'cashflows' in path:
        i = path.index('cashflows')
        if i + 1 < len(path) and isinstance(path[i + 1], int):
            out.add(base_fy + path[i + 1] + 1)
    for arg in trace.get('a') or []:
        _trace_years(arg, base_fy, out)
    return out


def _base_fiscal_year(records):
    history, assumptions = records.get('history') or {}, records.get('assumptions') or {}
    end = ((assumptions.get('input_dates') or {}).get('revenue') or {}).get('end_date')
    years = [row['fiscal_year'] for row in history.get('fiscal_years') or [] if row.get('fiscal_year') is not None and (not end or row['end'] <= end)]
    return years[-1] if years else None


def _strip_bold(text):
    return text[2:-2] if isinstance(text, str) and text.startswith('**') and text.endswith('**') and len(text) >= 4 else text


def trace_record(record_dict, tracer, base_fy=None):
    """Problems with one exhibit's numbers: each cell recomputed from the records and found exactly where it is shown.

    A number is checked by its value (recomputed from the records), its text (formatted again, and equal to the
    whole cell or label, not merely inside it), and its place: a table number must still sit in the row and under
    the column it was built for, under the column its builder named, and in a row or column labelled with a fiscal
    year it must be computed from that year's figures.
    """
    problems = []
    view = {'args': record_dict['spec']['args'], 'data': record_dict['data'], 'facts': record_dict['facts']}
    data = record_dict.get('data') or {}
    for cell in record_dict['cells']:
        local = []
        got = tracer.number(cell['trace'], local)
        if got is None or not math.isclose(got, cell['value'], rel_tol=1e-9, abs_tol=1e-9):
            local.append(f'recomputed {got!r}, shown {cell["value"]!r}')
        elif cell.get('format') and fmt(got, cell['format']) != cell['text']:
            local.append(f'formats as {fmt(got, cell["format"])!r}, shown {cell["text"]!r}')
        try:
            shown = _locate(view, cell['where'])
        except (KeyError, IndexError, TypeError):
            local.append('not found where the record says it is shown')
            shown = None
        if cell.get('format'):
            if 'template' in cell:
                parts = list(cell['parts'])
                if cell['part'] >= len(parts) or _strip_bold(parts[cell['part']]) != cell['text']:
                    local.append(f'part {cell["part"]} of {shown!r} is not {cell["text"]!r}')
                expected = cell['template'].format(*parts)
            else:
                expected = cell['text']
            if not isinstance(shown, str) or _strip_bold(shown) != expected:
                local.append(f'shows {shown!r} where {expected!r} belongs')
        elif shown is not None and not (isinstance(shown, (int, float)) and math.isclose(shown, cell['value'], rel_tol=1e-12, abs_tol=1e-12)):
            local.append(f'shown {shown!r}, cell {cell["value"]!r}')
        m = re.match(r'^data\.rows\[(\d+)\]\[(\d+)\]$', cell['where'])
        if m and shown is not None:
            r, c = int(m.group(1)), int(m.group(2))
            columns = data.get('columns') or []
            row_label = str(data['rows'][r][0]) if data.get('rows') and r < len(data['rows']) else None
            column_label = str(columns[c]) if c < len(columns) else None
            if 'row_label' in cell and row_label != cell['row_label']:
                local.append(f'sits in row {row_label!r}, built for row {cell["row_label"]!r}')
            if 'column_label' in cell and column_label != cell['column_label']:
                local.append(f'sits under {column_label!r}, built under {cell["column_label"]!r}')
            if cell.get('column') is not None and column_label != cell['column']:
                local.append(f'sits under {column_label!r}, made for the column {cell["column"]!r}')
            years = _trace_years(cell['trace'], base_fy)
            for label in (row_label, column_label):
                year = _label_year(label)
                if year is not None and years and year not in years:
                    local.append(f'in {label}, but computed from {", ".join(str(y) for y in sorted(years))}')
        problems += [f'{record_dict["key"]} {cell["where"]}: {p}' for p in local]
    return problems


def trace_check(catalog_or_dicts, records, evidence=()):
    """Recompute every number of every available exhibit from ``records`` ({name: data}).

    Returns {'exhibits', 'numbers', 'case_recalculations', 'problems': [...]}.
    """
    tracer = Tracer(records, evidence)
    items = catalog_or_dicts.to_dict()['exhibits'] if isinstance(catalog_or_dicts, Catalog) else catalog_or_dicts
    base_fy = _base_fiscal_year(records)
    problems, numbers, count = [], 0, 0
    for item in items:
        if item.get('status') != 'available':
            continue
        count += 1
        numbers += len(item['cells'])
        problems += trace_record(item, tracer, base_fy)
    return {'exhibits': count, 'numbers': numbers, 'case_recalculations': tracer.case_runs, 'problems': problems}


# ---------------------------------------------------------------- evidence tables from the writer
EVIDENCE_KINDS = ('label', 'text', 'number', 'percent', 'usd', 'usd_per_share', 'multiple', 'bp', 'date')
_SCALE_WORDS = {'': 1.0, 'K': 1e3, 'M': 1e6, 'B': 1e9, 'T': 1e12}
# A number in a quote: a sign only when it stands apart ("EX-99" is a name, not minus 99; "business2" is a footnote mark).
_QUOTE_NUMBER = re.compile(r'(?<![\w.])(?<![\w.][-−])(?P<neg>\((?=\$?\s?\d)|[−-](?=\$?\d))?(?P<dollar>\$)?\s?(?P<n>\d[\d,]*(?:\.\d+)?)\s?(?P<unit>%|percent|bps?|basis points?|x|times|'
                           r'trillion|billion|million|thousand|bn|T|B|M|K)?(?!\w|\.\d)', re.I)
_UNIT_SCALE = {'trillion': 1e12, 't': 1e12, 'billion': 1e9, 'bn': 1e9, 'b': 1e9, 'million': 1e6, 'm': 1e6, 'thousand': 1e3, 'k': 1e3}
EVIDENCE_DOC = """An evidence table the writer supplies (``EVIDENCE_SCHEMA``):

    {"schema": "intrinsicvalue.evidence-table/1", "key": "fee_lines", "name": "Advertising and membership fees",
     "subtitle": "Global advertising revenue and membership fees by fiscal year, $B",
     "columns": [{"name": "", "kind": "label"},
                 {"name": "FY2025", "kind": "usd", "scale": "B", "decimals": 1}, ...],
     "series_columns": [1, 2, 3],          optional: columns that are periods, oldest first
     "rows": [{"cells": [{"value": "Advertising (global)"},
                         {"value": 4.4e9, "source": "S6", "quote": "advertising business grew 46% to $4.4 billion"},
                         {"text": "not disclosed", "source": "S4", "quote": "..."},
                         {"derived": "r0c2 / r0c1 - 1"}],
               "bold": false}],
     "source_line": "Walmart's FY2026 10-K (note 1) and quarterly earnings releases",
     "sheet": "Historicals" | null,
     "chart": null | {"primitive": "column_chart" | "hbar_chart" | "line_chart", "label_column": 0, "value_columns": [1, 2, 3]}}

A source cell copies the cited document exactly. A text cell repeats the source's words, a numeric cell uses the figure
at the precision printed, and the row label uses the source's label. A missing value uses only ``not disclosed``, ``n.a.``,
``n.m.``, ``none`` or ``-``. Correct: label ``Operating income``, value ``6.8e9``, quote ``Operating income $6.8 billion``.
Wrong: label ``Adjusted operating income``, text ``about $6.8B``, with that quote. A derived ratio has sourced numerator
and denominator cells, each with its exact label, printed figure and quote; the ratio is arithmetic over those two cells.

A row's label names its line as the source does: every number cell's quote must hold the label's words, and the
cell's number must be the one nearest them (``"quote_index": n``, from 0, picks the nth number of its kind in a
table line that holds several). A percent cell takes a number written with %, a bp cell one written in basis points,
an amount one written with $, a scale word or the stated ``quote_unit``. A row marked ``"total": true`` is shown but
left out of the highest and lowest.
Kinds: label (row names, unsourced), text, number, percent (a fraction: 0.46), usd (dollars;
``scale`` B/M/K sets the display), usd_per_share, multiple, bp, date. Every cell other than a
label is sourced: ``source`` is a run source id (S#, sources.json) or a dossier document id (D#,
with an optional ``section`` key), and ``quote`` is the passage, verbatim, that holds the cell.
The quote must be in that source's text, and a number cell's value must be one of the quote's
numbers at the precision the quote gives ("$6.4 billion" holds 6.4e9; "46%" holds 0.46; a table
amount in millions says ``"quote_unit": "M"``). A derived cell is arithmetic over other cells
(``rNcM``, zero-based) with + - * / and parentheses, recomputed, never typed. Facts follow from
the cells: each number for its row and column, the highest and lowest of each numeric column,
and, over ``series_columns``, each row's change from the first period to the last.
"""


def _norm(text):
    text = str(text).replace('’', "'").replace('‘', "'").replace('“', '"').replace('”', '"')
    text = text.replace('–', '-').replace('—', '-').replace('−', '-').replace('\xa0', ' ')
    return re.sub(r'\s+', ' ', text).strip().lower()


def _source_texts(inputs, source_id, section=None):
    """The texts a cell's source holds, or None when the source is unknown."""
    if source_id and source_id.startswith('S'):
        for source in inputs.records.get('sources') or []:
            if isinstance(source, dict) and source.get('id') == source_id:
                data = source.get('data') if isinstance(source.get('data'), dict) else {}
                texts = [item.get('text', '') for item in data.get('excerpts') or [] if isinstance(item, dict)]
                texts += [data[k] for k in ('excerpt', 'text') if isinstance(data.get(k), str)]
                return texts + [source.get('title') or '']
        return None
    if source_id and source_id.startswith('D'):
        for doc in (inputs.dossier or {}).get('documents', []):
            if doc.get('doc_id') == source_id:
                return [s.get('text', '') for s in doc.get('sections', []) if section is None or s.get('key') == section]
        return None
    return None


def quote_figures(quote, unit=None):
    """[{'value', 'tol', 'class', 'start', 'end'}] of the numbers in a quote, scaled by their own words.

    ``class`` is what the number is written as: 'percent' (% or percent), 'bp', 'usd' ($ or a scale word, or a
    bare table number with ``unit`` given), 'multiple' (x, times) or 'number'.
    """
    out = []
    for m in _QUOTE_NUMBER.finditer(quote):
        digits = m.group('n').replace(',', '')
        try:
            value = float(digits)
        except ValueError:
            continue
        decimals = len(digits.split('.')[1]) if '.' in digits else 0
        word = (m.group('unit') or '').lower()
        scale, kind = 1.0, 'number'
        if word in ('%', 'percent'):
            scale, kind = 0.01, 'percent'
        elif word in ('bp', 'bps', 'basis point', 'basis points'):
            scale, kind = 1e-4, 'bp'
        elif word in ('x', 'times'):
            kind = 'multiple'
        elif word in _UNIT_SCALE:
            scale, kind = _UNIT_SCALE[word], 'usd'
        elif unit:
            scale, kind = _SCALE_WORDS.get(unit.upper(), 1.0), 'usd'
        if m.group('dollar') and kind == 'number':
            kind = 'usd'
        sign = -1 if m.group('neg') else 1
        figure = {'value': sign * value * scale, 'tol': 0.5 * 10 ** -decimals * scale, 'class': kind, 'start': m.start(), 'end': m.end(),
                  'dollar': bool(m.group('dollar'))}
        out.append(figure)
        if m.group('neg'):
            out.append(dict(figure, value=value * scale))
    return out


def quote_numbers(quote, unit=None):
    """[(value, tolerance)] of the numbers in a quote, scaled by their own words (billion, %, bp)."""
    return [(f['value'], f['tol']) for f in quote_figures(quote, unit)]


_TEXT_MARKERS = {'not disclosed', 'n.a.', 'n.m.', 'none', '-', '—'}
_CELL_CLASSES = {'percent': ('percent',), 'bp': ('bp',), 'usd': ('usd',), 'usd_per_share': ('usd',), 'multiple': ('multiple', 'number'),
                 'number': ('number', 'usd')}
_LABEL_STOP = {'and', 'the', 'for', 'with', 'from', 'other', 'total', 'net', 'its', 'our', 'per', 'inc', 'ltd'}


def _label_words(label):
    return [w for w in re.findall(r'[a-z0-9]+', _norm(label)) if len(w) >= 3 and w not in _LABEL_STOP]


_UP_WORDS = re.compile(r'\b(increase[sd]?|increasing|up|rose|rise[sn]?|rising|grew|grow(?:s|n|th)?|expand(?:ed|s|ing)?|expansion|improve[sd]?|'
                       r'improving|improvement|higher|gain(?:ed|s)?|widen(?:ed|s)?)\b', re.I)
_DOWN_WORDS = re.compile(r'\b(decrease[sd]?|decreasing|down|fell|fall(?:s|en|ing)?|declin(?:e|ed|es|ing)|contract(?:ed|s|ion)|lower|'
                         r'narrow(?:ed|s)?|compress(?:ed|ion)?|reduc(?:e|ed|es|tion)|deleverag\w*|shrank|dropped)\b', re.I)


def quote_direction(quote, figure_found):
    """'up', 'down', 'both' or None: the direction the words next to a quoted number give it ("increased 25 basis
    points", "a 36% increase", "down 5%"): the four words before the number and the two after it."""
    before = re.findall(r"[A-Za-z]+", quote[:figure_found['start']])[-4:]
    units = ('basis', 'points', 'point', 'percent', 'percentage', 'bps', 'bp')
    after = [w for w in re.findall(r"[A-Za-z]+", quote[figure_found['end']:])[:4] if w.lower() not in units][:2]
    words = ' '.join(before + after)
    up, down = bool(_UP_WORDS.search(words)), bool(_DOWN_WORDS.search(words))
    return 'both' if up and down else ('up' if up else ('down' if down else None))


def _quote_belongs(quote, value, kind, label, others, cell, signed=True):
    """Why a number cell's quote does not tie the number to its row, or None.

    The quote must name the row's line (every word of its label but "and", "the", "other", "total" and the like), and the
    number must be written as the column's kind (a percent cell takes a number written with %, an amount one written
    with $ or a scale word or the stated table unit). Of the numbers of that kind, the one nearest the line's name must
    be the cell's; in a table line holding several numbers, ``quote_index`` names which one, counted from 0.
    """
    words = _label_words(label)
    if not words:
        return None
    norm = _norm(quote)
    own = [w for w in words if not any(w in _label_words(o) for o in others)] or words
    present = [w for w in words if re.search(r'(?<![a-z0-9])' + re.escape(w) + r'(?![a-z0-9])', norm)]
    if not present:
        return f'the quote does not name the row\'s line ("{label}")'
    if len(present) < len(words):
        missing = [w for w in words if w not in present]
        return f'the quote does not name the row\'s line ("{label}": no "{missing[0]}" in it); label the row as the source names it'
    figures = [f for f in quote_figures(quote, cell.get('quote_unit')) if f['class'] in _CELL_CLASSES.get(kind, ('number',))]
    if not figures:
        return f'the quote holds no number written as a {kind} figure'
    matches = (lambda f: abs(f['value'] - value) <= f['tol'] + 1e-12 * abs(value)) if signed else \
        (lambda f: abs(abs(f['value']) - abs(value)) <= f['tol'] + 1e-12 * abs(value))
    if 'quote_index' in cell:
        index = cell['quote_index']
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(figures):
            return f'quote_index {index!r} is not one of the {len(figures)} {kind} numbers of the quote'
        chosen = figures[index]
        if not matches(chosen):
            return f'{value!r} is not number {index} of the quote'
        before = norm[:chosen['start']]
        anchor = max((m.end() for w in own for m in re.finditer(r'(?<![a-z0-9])' + re.escape(w) + r'(?![a-z0-9])', before)), default=None)
        # Distinct rows can share their last word ("Concentrate operations"
        # and "Finished product operations"). Anchor an exact contiguous
        # label at its end. Still reject any intervening row after that label.
        full = re.finditer(r'(?<![a-z0-9])' + re.escape(_norm(label).strip()) + r'(?![a-z0-9])', before)
        anchor = max((m.end() for m in full), default=anchor)
        if anchor is None or re.search(r'[a-z]{3,}', re.sub(r'\b(?:billion|million|thousand|percent|bps?|basis|points?|times)\b', ' ', before[anchor:])):
            return 'the chosen number does not follow the row\'s line in the quote'
        return None
    spots = [m.start() for w in own for m in re.finditer(r'(?<![a-z0-9])' + re.escape(w) + r'(?![a-z0-9])', norm)]
    if not spots:
        spots = [m.start() for w in present for m in re.finditer(r'(?<![a-z0-9])' + re.escape(w) + r'(?![a-z0-9])', norm)]
    distance = lambda f: min(abs(f['start'] - p) for p in spots)
    nearest = min(figures, key=distance)
    if not matches(nearest):
        return f'the number nearest "{label}" in the quote is {nearest["value"]!r}, not {value!r}'
    if sum(1 for f in figures if distance(f) == distance(nearest)) > 1:
        return 'two numbers sit as near the row\'s line; name the one meant with quote_index'
    return None


def _evidence_value(cell, kind):
    value = cell.get('value')
    if kind in ('label', 'text', 'date'):
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


_REF = re.compile(r'r(\d+)c(\d+)')


def _derive(expression, getter):
    """Evaluate rNcM arithmetic over traced cells, refusing anything else."""
    import ast
    tree = ast.parse(_REF.sub(lambda m: f'cell_{m.group(1)}_{m.group(2)}', expression), mode='eval')

    def walk(node):
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            a, c = walk(node.left), walk(node.right)
            return {ast.Add: a.__add__, ast.Sub: a.__sub__, ast.Mult: a.__mul__, ast.Div: a.__truediv__}[type(node.op)](c)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -walk(node.operand)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return lift(node.value)
        if isinstance(node, ast.Name) and node.id.startswith('cell_'):
            _, r, c = node.id.split('_')
            return getter(int(r), int(c))
        raise ExhibitError(f'derived cells allow only rNcM, numbers and + - * /: {expression!r}')
    return walk(tree)


EVIDENCE_FORMATS = {'percent': ('pct', 'pct'), 'usd': ('usd', 'usd'), 'usd_per_share': ('usd_per_share', 'usd_per_share'),
                    'multiple': ('x', 'x'), 'bp': ('bp', 'bp'), 'number': ('count', 'number')}


_PERIOD_ORDER = re.compile(r'^(?:(Q[1-4]|1H|2H|H1|H2|9M|6M) )?(?:FY)?(\d{2}|\d{4})$')
_SUB_YEAR = {'Q1': 1, 'Q2': 2, 'Q3': 3, 'Q4': 4, '1H': 2, 'H1': 2, '2H': 4, 'H2': 4, '6M': 2, '9M': 3}


def _period_key(label):
    """(fiscal year, place in the year) of a period label, so columns can be told oldest first; None when it is no period."""
    text = str(label or '').strip()
    m = _PERIOD_ORDER.match(text)
    if m:
        year = int(m.group(2)) + (2000 if len(m.group(2)) == 2 else 0)
        return (year, _SUB_YEAR.get(m.group(1), 5))
    m = re.match(r'^(' + '|'.join(MONTHS) + r') (\d{4})$', text)
    return (int(m.group(2)), MONTHS.index(m.group(1)) + 1) if m else None


def _later_than_reported(label, base_fy):
    """A period no report can hold yet: a fiscal year after the base year, or a part of a year after the one following it."""
    key = _period_key(label)
    if key is None or not base_fy:
        return False
    return key[0] > int(base_fy) + (0 if key[1] == 5 else 1)


_FORWARD = re.compile(r"\b(expects?|expected|expecting|anticipates?|anticipated|guidance|guides|outlook|forecasts?|projects?|projected|will|plans? to|targets?)\b", re.I)


def _guided(column_name, quotes, base_fy):
    """Whether a column is the company's expectation: a period no report can hold yet, whose quotes look forward."""
    return _later_than_reported(column_name, base_fy) and any(_FORWARD.search(q or '') for q in quotes)


def _rival_in(label, inputs):
    """The peer company a row's label opens with ("Costco Wholesale operating margin"), or None."""
    subject = getattr(inputs, 'name', None)
    names = []
    for c in (getattr(inputs, 'records', {}).get('peers') or {}).get('companies') or []:
        try:
            names.append(inputs.peer_name(c['ticker']))
        except Exception:  # noqa: BLE001 - a peer without a name is no rival to look for
            continue
    for name in sorted({n for n in names if n and n != subject}, key=len, reverse=True):
        if re.match(r'^' + re.escape(name) + r"(?:'s|’s|')?(?:\s|$)", str(label or ''), re.I):
            return name
    return None


def _prose_label(label, quotes, inputs):
    """A row or line label inside a sentence: "Global advertising" is "global advertising", while a name ("Walmart
    Connect", "Sam's Club U.S.", "eCommerce", "VIZIO") keeps its capitals. A first word the table's quotes or the
    filings write in lower case is a common word; one they write capitalized mid-sentence and never in lower case is a
    name; without either, a label in sentence case ("Gross profit rate") is common and one in title case a name."""
    label = str(label or '').strip()
    first = label.split(' ', 1)[0]
    if not first or not first[:1].isupper() or first.isupper() or first[1:].lower() != first[1:]:
        return label
    names = {getattr(inputs, 'name', None)} | set((getattr(inputs, 'names', {}) or {}).values())
    if any(n and (label == n or label.startswith(n + ' ')) for n in names):
        return label
    rest = label.split(' ')[1:]
    if rest and rest[0][:1].isupper():
        return label
    texts = ' '.join(quotes) + ' ' + (getattr(inputs, 'text', '') or '')[:400_000]
    lower = re.search(r'(?<![A-Za-z])' + re.escape(first.lower()) + r'(?![A-Za-z])', texts)
    if lower:
        return first.lower() + label[len(first):]
    named = re.search(r'[a-z,] ' + re.escape(first) + r'(?![A-Za-z])', texts)
    if named or not rest:
        return label
    return first.lower() + label[len(first):]


def _evidence_format(column, value, moved=None):
    kind, decimals = column.get('kind'), column.get('decimals')
    if kind == 'percent':
        return F(value, {0: 'pct0', 2: 'pct2'}.get(decimals, 'pct1'))
    if kind == 'usd':
        scale = (column.get('scale') or 'B').upper()
        scale = scale if scale in _SCALE_WORDS else ''
        return F(value, f'usd{scale}{1 if decimals != 0 else 0}')
    if kind == 'usd_per_share':
        return F(value, 'usd2' if decimals != 0 else 'usd0')
    if kind == 'multiple':
        return F(value, 'x1' if decimals != 0 else 'x0')
    if kind == 'bp':
        # The cell holds a fraction (0.0025): a change ("increased 25 basis points") shows as +25 bp, a level as 25 bp.
        return F(value, 'bp' if moved else 'bp_plain')
    return F(value, {0: 'num0', 2: 'num2'}.get(decimals, 'num1'))


def evidence_exhibit(spec, inputs):
    """Validate a writer's evidence table and make it a record; returns (record, problems).

    A table with problems comes back with status 'rejected' and the problems as its reason.
    """
    problems = []
    key = spec.get('key') if isinstance(spec, dict) else None
    name = (spec or {}).get('name') or key or 'evidence table'
    if not isinstance(spec, dict) or spec.get('schema') != EVIDENCE_SCHEMA:
        problems.append(f'schema must be {EVIDENCE_SCHEMA}')
    if not key or not re.fullmatch(r'[a-z0-9_]+', str(key)):
        problems.append('key must be lowercase letters, digits and underscores')
    columns = (spec or {}).get('columns') or []
    rows = (spec or {}).get('rows') or []
    if not columns or not rows:
        problems.append('columns and rows are required')
    for c in columns:
        if c.get('kind') not in EVIDENCE_KINDS:
            problems.append(f'column {c.get("name")!r}: kind must be one of {", ".join(EVIDENCE_KINDS)}')
    if not str((spec or {}).get('source_line') or '').strip():
        problems.append('source_line (who published the figures) is required')
    series_in = (spec or {}).get('series_columns') or []
    if series_in:
        if not (isinstance(series_in, list) and all(isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(columns) for i in series_in)):
            problems.append('series_columns are numbers of columns')
        else:
            # A series is one kind of figure over periods, oldest first: its change reads from the first to the last.
            if len({columns[i].get('kind') for i in series_in}) != 1 or columns[series_in[0]].get('kind') in ('label', 'text', 'date'):
                problems.append('series_columns hold one kind of figure (a column of dollars and a column of percents are not one series)')
            keys = [_period_key(columns[i].get('name')) for i in series_in]
            if any(k is None for k in keys):
                problems.append('series_columns are named for periods ("Q3 FY2026", "FY2026")')
            elif any(b <= a for a, b in zip(keys, keys[1:])):
                problems.append('series_columns run oldest first: a change is told from the first column to the last')
    if problems:
        record = skipped(key or 'evidence', name, '; '.join(problems), kind='evidence')
        record.status = 'rejected'
        return record, problems
    values, texts, moved = {}, {}, {}

    def getter(r, c):
        if (r, c) not in values:
            raise ExhibitError(f'r{r}c{c} is not a number cell')
        return values[(r, c)]
    pending, row_quotes, cell_quotes = [], {}, {}
    label_col = next((i for i, c in enumerate(columns) if c.get('kind') == 'label'), None)
    for r, row in enumerate(rows):
        cells = row.get('cells') or []
        if label_col is not None and len(cells) > label_col and 'derived' not in cells[label_col]:
            texts[(r, label_col)] = str(cells[label_col].get('value', cells[label_col].get('text', '')))
        if len(cells) != len(columns):
            problems.append(f'row {r}: {len(cells)} cells for {len(columns)} columns')
            continue
        for c, (cell, column) in enumerate(zip(cells, columns)):
            kind = column['kind']
            if 'derived' in cell:
                pending.append((r, c, cell))
                continue
            if kind == 'label':
                texts[(r, c)] = str(cell.get('value', cell.get('text', '')))
                continue
            source, quote = cell.get('source'), cell.get('quote')
            if not source or not quote:
                problems.append(f'r{r}c{c}: every cell other than a label needs a source and a quote')
                continue
            held = _source_texts(inputs, source, cell.get('section'))
            if held is None:
                problems.append(f'r{r}c{c}: {source} is not a run source or dossier document')
                continue
            if not any(_norm(quote) in _norm(text) for text in held if text):
                problems.append(f'r{r}c{c}: the quote is not in {source}' + (f' ({cell["section"]})' if cell.get('section') else ''))
                continue
            value = _evidence_value(cell, kind)
            row_quotes.setdefault(r, []).append(quote)
            cell_quotes[(r, c)] = quote
            if kind in ('label', 'text', 'date') or (value is None and 'text' in cell):
                shown = str(cell.get('text', cell.get('value', '')))
                # A text cell says what its quote says: its words are in the quote ("not disclosed" and the like excepted).
                if _norm(shown) not in _TEXT_MARKERS and _norm(shown) not in _norm(quote):
                    problems.append(f'r{r}c{c}: the text "{shown}" is not in its quote')
                    continue
                texts[(r, c)] = shown
                continue
            if value is None:
                problems.append(f'r{r}c{c}: a {kind} cell needs a numeric value (or a text such as "not disclosed")')
                continue
            # A number the quote gives a direction ("increased 25 basis points", "down 5%") carries that direction as
            # its sign: a fall is entered as a negative number and matched by its size; any other number by its sign.
            found = [f for f in quote_figures(quote, cell.get('quote_unit')) if abs(abs(f['value']) - abs(value)) <= f['tol'] + 1e-12 * abs(value)]
            directions = {quote_direction(quote, f) for f in found}
            direction = directions.pop() if len(directions) == 1 else ('both' if directions else None)
            if direction == 'both':
                problems.append(f'r{r}c{c}: the quote says both that the figure rose and that it fell; quote the clause that holds it')
                continue
            if direction == 'down' and value > 0 or direction == 'up' and value < 0:
                problems.append(f'r{r}c{c}: the quote says the figure {"fell" if direction == "down" else "rose"}, so it is entered as a '
                                f'{"negative" if direction == "down" else "positive"} number')
                continue
            signed = direction is None
            if not any((abs(q - value) if signed else abs(abs(q) - abs(value))) <= tol + 1e-12 * abs(value)
                       for q, tol in quote_numbers(quote, cell.get('quote_unit'))):
                problems.append(f'r{r}c{c}: {value!r} is not among the numbers of the quote')
                continue
            label = texts.get((r, label_col)) if label_col is not None else None
            others = [str(o.get('cells', [{}])[label_col].get('value', '')) for k, o in enumerate(rows) if k != r and label_col is not None
                      and len(o.get('cells') or []) > label_col]
            why = _quote_belongs(quote, value, kind, label, others, cell, signed=signed) if label else None
            if why:
                problems.append(f'r{r}c{c}: {why}')
                continue
            moved[(r, c)] = direction is not None
            values[(r, c)] = T(value, {'src': 'evidence', 'key': key, 'cell': [r, c], 'source': source})
    for r, c, cell in pending:
        try:
            values[(r, c)] = _derive(cell['derived'], getter)
        except (ExhibitError, ZeroDivisionError, SyntaxError) as error:
            problems.append(f'r{r}c{c}: {error}')
    # A table of text: each row's label is named in one of its row's quotes, and the noun its rows are counted by is
    # a word of its own quotes, so the count title says nothing the sources do not.
    numeric = any(c.get('kind') in EVIDENCE_FORMATS for c in columns)
    if not numeric and label_col is not None:
        for r in range(len(rows)):
            label = texts.get((r, label_col), '')
            words = _label_words(label)
            if words and not any(all(re.search(r'(?<![a-z0-9])' + re.escape(w) + r'(?![a-z0-9])', _norm(q)) for w in words) for q in row_quotes.get(r, [])):
                problems.append(f'row {r}: no quote of the row names its label ("{label}")')
    rows_are = str((spec or {}).get('rows_are') or '').strip()
    if rows_are:
        if not re.fullmatch(r'[a-z][a-z -]*', rows_are) or not any(re.search(r'(?<![a-z])' + re.escape(rows_are) + r'(?![a-z])', _norm(q))
                                                                 for qs in row_quotes.values() for q in qs):
            problems.append(f'rows_are "{rows_are}" is not a lower-case word of the table\'s quotes')
    span_in = (spec or {}).get('span')
    if span_in is not None and not (isinstance(span_in, list) and len(span_in) == 2 and all(is_period(x) for x in span_in)):
        problems.append('span is [first, last], two fiscal years or months')
    if problems:
        record = skipped(key, name, '; '.join(problems[:12]), kind='evidence')
        record.status = 'rejected'
        return record, problems
    head = [c['name'] for c in columns]
    table, data, facts = [], [], []
    series = spec.get('series_columns') or []
    subject = inputs.name
    quotes = [q for qs in row_quotes.values() for q in qs]
    prose = lambda t: _prose_label(t, quotes, inputs)
    for r, row in enumerate(rows):
        line = []
        for c, column in enumerate(columns):
            if (r, c) in values:
                cell = _evidence_format(column, values[(r, c)], moved.get((r, c)))
                if row.get('bold') and isinstance(cell, F):
                    cell.bold = True
                line.append(cell)
            else:
                text = texts.get((r, c), '')
                line.append(f'**{text}**' if row.get('bold') and text else text)
        table.append(line)
    try:
        for c, column in enumerate(columns):
            unit = EVIDENCE_FORMATS.get(column['kind'], (None,))[0]
            if unit is None:
                continue
            period = column['name'] if (c in series or is_period(column['name'])) else None
            when = f'in {period_words(period)}' if period else ''
            # A column no report can hold yet is the company's guidance: said in the present tense and named as such.
            future = bool(period) and _guided(period, [cell_quotes.get((r, c)) for r in range(len(rows))], inputs.base_fy)
            guided = ["per the company's guidance"] if future else []
            items, kinds, rivals = [], set(), set()
            for r, row in enumerate(rows):
                if (r, c) in values:
                    entity = texts.get((r, label_col)) if label_col is not None else f'row {r + 1}'
                    v = values[(r, c)] * (1e4 if column['kind'] == 'bp' else 1)
                    # A row of another company ("Costco Wholesale operating margin") is that company's figure, not the subject's.
                    rival = _rival_in(entity, inputs)
                    own = re.sub(r"^" + re.escape(rival) + r"(?:'s|’s|')?\s*", '', entity, flags=re.I).strip() if rival else entity
                    noun = prose(own) if period else f'{prose(own)} {column["name"].lower()}'.strip()
                    rivals.add(rival)
                    # A basis-point figure the quote says rose or fell is a change of its line, told as a change; one with
                    # no direction in its quote (a spread) is a level.
                    delta = column['kind'] == 'bp' and moved.get((r, c))
                    kinds.add(bool(delta))
                    facts.append(level(column['name'] or 'value', v, unit, spec.get('source_line'), entity, column['name'], subject=rival or subject, noun=noun,
                                       at=period, when=when, tense='present' if future else 'past', delta=delta or None, conditions=guided))
                    if not row.get('total'):
                        items.append((prose(entity), v))
            if len(kinds) == 1 and rivals == {None}:
                for which in ('highest', 'lowest'):
                    facts.append(extreme(column['name'] or 'value', items, which, unit, spec.get('source_line'), 'rows', subject=subject,
                                         noun=(column['name'].lower() if not period else 'figure'), when=when, tense='present' if future else 'past',
                                         delta=(True in kinds) or None, conditions=guided))
        if len(series) >= 2:
            first, last = series[0], series[-1]
            for r in range(len(rows)):
                if (r, first) in values and (r, last) in values:
                    unit = EVIDENCE_FORMATS.get(columns[last]['kind'], ('count',))[0]
                    entity = texts.get((r, label_col)) if label_col is not None else f'row {r + 1}'
                    future = _guided(columns[last]['name'], [cell_quotes.get((r, last))], inputs.base_fy)
                    rival = _rival_in(entity, inputs)
                    own = re.sub(r"^" + re.escape(rival) + r"(?:'s|’s|')?\s*", '', entity or '', flags=re.I).strip() if rival else entity
                    facts.append(change(entity or 'value', values[(r, first)], values[(r, last)], unit, spec.get('source_line'), entity,
                                        columns[first]['name'], columns[last]['name'], subject=rival or subject, noun=prose(own or 'value'),
                                        tense='present' if future else 'past', conditions=["per the company's guidance"] if future else [],
                                        span=[period_words(columns[first]['name']), period_words(columns[last]['name'])]))
        if rows_are:
            counted = [r for r in range(len(rows)) if not rows[r].get('total')]
            labels_of = [texts.get((r, label_col)) for r in counted] if label_col is not None else []
            facts.append(level(f'number of {rows_are}', lift(float(len(counted))), 'count', spec.get('source_line'), subject, None,
                               fid=re.sub(r'[^a-z0-9]+', '_', f'number of {rows_are}').strip('_'), measure='count', noun=rows_are, subject=subject,
                               span=[period_words(x) for x in span_in] if span_in else None, tense='past',
                               items=[l for l in labels_of if l] if len(counted) <= 4 else None, singular=(spec.get('row_is') or None)))
    except ExhibitError as error:
        record = skipped(key, name, f'the table\'s labels cannot be written into a sentence: {error}', kind='evidence')
        record.status = 'rejected'
        return record, [record.reason]
    chart = spec.get('chart') or None
    source = 'Source: ' + spec['source_line'].strip().rstrip('.') + '.' + ((' ' + sheets_phrase([spec['sheet']])) if spec.get('sheet') else '')
    common = dict(subtitle=spec.get('subtitle', ''), source=source, sheets=[spec['sheet']] if spec.get('sheet') else [], units='as stated',
                  facts=facts, kind='evidence')
    if chart:
        lab, cols = chart.get('label_column', label_col or 0), chart.get('value_columns') or []
        prim = chart.get('primitive', 'column_chart')
        scale = lambda c, v: v * (100 if columns[c]['kind'] == 'percent' else (1e-9 if columns[c]['kind'] == 'usd' else 1))
        if prim == 'hbar_chart' and len(cols) == 1:
            args = {'rows': [{'label': texts.get((r, lab), ''), 'value': scale(cols[0], values[(r, cols[0])])} for r in range(len(rows)) if (r, cols[0]) in values],
                    'spec': {'fmt': '{:,.1f}', 'label': spec.get('name', '')}}
        elif prim in ('column_chart', 'line_chart'):
            cats = [columns[c]['name'] for c in cols]
            series_list = [{'name': texts.get((r, lab), ''), 'values': [scale(c, values[(r, c)]) if (r, c) in values else None for c in cols],
                            'role': ('subject', 'contrast', 'context', 'light')[r % 4]} for r in range(len(rows))]
            args = ({'categories': cats, 'series': series_list} if prim == 'column_chart' else {'x_labels': cats, 'series': series_list})
            args['spec'] = {'fmt': '{:,.1f}', 'label': spec.get('name', ''), 'legend': prim == 'column_chart'}
        else:
            record = skipped(key, name, f'chart primitive {prim} is not supported for evidence tables', kind='evidence')
            record.status = 'rejected'
            return record, [record.reason]
        record = Exhibit(key, name, primitive=prim, args=args, data={'columns': head, 'rows': table}, **common)
    else:
        record = Exhibit(key, name, form='table', primitive='table', args={'head': head, 'rows': table},
                         table_spec={'bold_rows': [r for r, row in enumerate(rows) if row.get('bold')]},
                         data={'columns': head, 'rows': table}, **common)
    return record, []


# ---------------------------------------------------------------- fiscal-year-end prices
def fiscal_year_prices(chart, symbol, history, *, chart_url=None, retrieved_at=None):
    """The close on (or the session before) each fiscal year end in ``history``, from one Yahoo daily chart.

    ``chart`` is the decoded ``/v8/finance/chart`` response (the package's ``peers.chart_url``
    covering the history, fetched with ``core.request_json``). Closes are Yahoo's split-adjusted
    ``close`` (not dividend-adjusted), so they sit on today's share basis, as the history's
    split-adjusted EPS does.
    """
    from .peers import closing_price, splits
    closes, gaps = {}, []
    for row in (history or {}).get('fiscal_years') or []:
        price, reason = closing_price(chart, symbol.upper(), row['end'])
        if price is None:
            gaps.append({'fiscal_year': row['fiscal_year'], 'reason': reason})
            continue
        days = (date.fromisoformat(row['end']) - date.fromisoformat(price['close_date'])).days
        if days > 7:
            gaps.append({'fiscal_year': row['fiscal_year'], 'reason': f'the nearest close is {days} days before the fiscal year end'})
            continue
        closes[str(row['fiscal_year'])] = dict(price, fiscal_year_end=row['end'])
    years = [r['end'] for r in (history or {}).get('fiscal_years') or []]
    return {'schema': PRICES_SCHEMA, 'symbol': symbol.upper(), 'chart_url': chart_url, 'retrieved_at': retrieved_at,
            'basis': "Yahoo Finance regular-session close on the fiscal year end or the last session before it; split-adjusted, not dividend-adjusted",
            'splits': splits(chart, years[0], years[-1]) if years else [], 'closes': closes, 'gaps': gaps}


# ---------------------------------------------------------------- the gallery
def _fact_line(fact):
    unit = fact.get('unit')

    def show(v):
        if v is None:
            return ''
        if unit == 'usd':
            return figure('usd', v, 1) if abs(v) >= 1e8 else '$' + digits(v, 2)
        if unit == 'usd_per_share':
            return figure(unit, v, 2)
        if unit in ('pct', 'x', 'bp'):
            return ('+' if unit == 'bp' and v > 0 else '') + figure(unit, v, 1 if unit != 'bp' else 0)
        return figure('number', v, 1)
    who = ', '.join(str(p) for p in (fact.get('entity'), fact.get('period')) if p)
    if fact['kind'] == 'change':
        delta = (('+' if fact['value'] > 0 else '') + _points(fact['value'], 1)) if unit == 'pct' else show(fact['value'])
        return f'{fact["metric"]} ({fact.get("entity") or ""}): {show(fact["start"])} to {show(fact["end"])}, {delta}, {fact["direction"]}'
    if fact['kind'] == 'extreme':
        return f'{fact["which"]} {fact["metric"]} among {fact["among"]}: {fact["entity"]} {show(fact["value"])}, next {fact["runner_up"]} {show(fact["runner_up_value"])}'
    if fact['kind'] == 'only':
        return f'only {fact["entity"]} {fact["predicate"]}'
    if fact['kind'] == 'rank':
        return f'{fact["metric"]}: {fact["entity"]} ranks {fact["position"]} of {fact["count"]}'
    if fact['kind'] == 'crossing':
        return f'{fact["metric"]} reaches {show(fact["value"])} ({fact["mark"]}) in {fact["year"] or "no year to " + fact["last"]}'
    if fact['kind'] == 'all':
        return f'{fact["metric"]}: {fact["claim"]}, {fact["from"]} to {fact["to"]}'
    if fact['kind'] == 'since':
        return f'{fact["metric"]} in {fact["entity"]}: the {fact["which"]} since {fact["since"]}'
    return f'{fact["metric"]}{" (" + who + ")" if who else ""}: {show(fact["value"])}'


def gallery_markdown(cat, max_facts=10):
    inp = cat.inputs
    av, sk = cat.available(), cat.skipped()
    lines = [f'# {inp.name}: the exhibit catalog', '',
             f'Every exhibit the house style can show for {inp.name}, computed from the saved run valued {long_date(inp.v.raw("valuation_date"))}, '
             f'its history and its peers: {len(av)} available and {len(sk)} skipped. Titles here name each exhibit; the takeaway title '
             f'is composed from a claim on the facts listed under each exhibit (each with its id).', '']
    for group, heading in GROUPS:
        members = [r for r in av if getattr(r, 'group', '') == group]
        if not members:
            continue
        lines += [f'## {heading}', '']
        for r in members:
            body = f'[[table:{r.key}]]' if r.primitive == 'table' else f'[[chart:{r.key}]]'
            lines += [f'**Exhibit {{{r.key}}}. {r.name}**', '', f'*{r.subtitle or r.name}*', '', body, '', r.source, '']
            shown = [f for f in r.facts if f['kind'] != 'only'][:max_facts] + [f for f in r.facts if f['kind'] == 'only']
            if shown:
                lines += [f'*Facts in {r.key} ({len(r.facts)} in all):* ' + '; '.join(_fact_line(f) for f in shown) + '.', '']
            claims = candidate_claims(r)
            if claims:
                lines += [f'*Titles its facts support ({len(claims)} claims; the first few):* ' + ' | '.join(c['text'] for c in claims[:4]) + '.', '']
    if sk:
        lines += ['## Not available for this company', '']
        lines += [f'- {r.key} ({r.status}): {r.reason}' for r in sk]
        lines.append('')
    return '\n'.join(lines)


def write_gallery(cat, path):
    """Render every available exhibit into one HTML page through ``report_html``; returns the Report."""
    from . import report_html
    exhibits = {}
    for r in cat.available():
        exhibits[('table:' if r.primitive == 'table' else '') + r.key] = r.render()
    return report_html.write_report(path, gallery_markdown(cat), exhibits, title=f'{cat.inputs.name}: exhibit catalog',
                                    kicker='Exhibit catalog', strict=False)


# ---------------------------------------------------------------- command line
def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(prog='python -m investmentideas.exhibits', description='The exhibit catalog of a saved run.')
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('gallery', 'catalog', 'trace'):
        p = sub.add_parser(name)
        p.add_argument('run_dir')
        p.add_argument('--history')
        p.add_argument('--peers')
        p.add_argument('--prices')
        p.add_argument('--index-prices')
        p.add_argument('--dossier')
        p.add_argument('--evidence', action='append', default=[])
        p.add_argument('--no-cases', action='store_true')
        p.add_argument('--out')
    args = parser.parse_args(argv)
    evidence = [_load(path) for path in args.evidence]
    inputs = Inputs.load(args.run_dir, history=args.history, peers=args.peers, prices=args.prices, dossier=args.dossier, evidence=evidence,
                         index_prices=args.index_prices)
    cat = catalog(inputs, cases=not args.no_cases)
    if args.command == 'gallery':
        out = args.out or str(Path(args.run_dir) / 'exhibit-gallery.html')
        report = write_gallery(cat, out)
        print(f'{out}: {len(cat.available())} exhibits, {len(cat.skipped())} skipped, {len(report.problems)} rendering problems')
    elif args.command == 'catalog':
        text = json.dumps(cat.to_dict(), indent=1, default=float)
        if args.out:
            Path(args.out).write_text(text, encoding='utf-8')
        else:
            print(text)
    else:
        result = trace_check(cat, inputs.records, evidence)
        print(json.dumps({k: v for k, v in result.items() if k != 'problems'}), len(result['problems']), 'problems')
        for problem in result['problems'][:50]:
            print(' ', problem)
        return 1 if result['problems'] else 0
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
