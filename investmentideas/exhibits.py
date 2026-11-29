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
    sheets     the model sheets it draws on (Summary, Inputs, DCF, Cases, Sensitivity, History, Peers)
    form       'chart', 'table' or 'grid'
    spec       {'primitive': a ``report_charts`` function or 'table', 'args': its arguments}
    data       the exhibit's numbers as a table: {'columns': [...], 'rows': [[...]]}
    facts      what the exhibit establishes, each a number with its basis, for the writer to
               cite and for ``check_title`` to test a takeaway title against
    cells      every number shown, with where it sits and its trace

Every number is a traced value (``T``): a float that remembers where it came from. A
leaf names its record and path (``{"src": "history", "path": ["annual", "lines",
"revenue", "values", "2026"]}``), a constant is ``{"c": 100}``, arithmetic is
``{"op": "/", "a": [trace, trace]}``, a full recalculation of the valuation is
``{"src": "case", "case": {...}, "path": [...]}`` and a solved margin is
``{"src": "solve", ...}``, proved by recalculating at the solution. ``trace_check``
resolves every trace from the records again, recalculates every case, and checks
each displayed number against it. Records: ``valuation``, ``assumptions``,
``sources`` (the run), ``history``, ``peers``, ``prices``.

Takeaway titles are the writer's. ``check_title(record, title)`` reads the title's
numbers (13%, $713B, 4x, 173 bp, 2.4 points) and its direction and rank words
("rose", "fell", "highest", "only", "doubled") and accepts the title only when the
record's facts hold each number at the precision written and each word's direction.

Evidence the generic sources do not hold (fee lines, a deal ledger, management's
targets) comes from the writer as an evidence table: ``evidence_exhibit(spec,
inputs)`` validates it (every cell sourced to a run source ``S#`` or a dossier
document ``D#``, every number found in the cited text, derived cells recomputed)
and returns a record of the same form. See ``EVIDENCE_SCHEMA``.

``write_gallery(catalog, path)`` renders every available exhibit, with its facts and
the skipped list, into one HTML page through ``report_html`` for review. The command
line is ``python -m investmentideas.exhibits gallery RUN_DIR --history H --peers P
[--prices X] --out page.html``. Standard library only.
"""
from __future__ import annotations

import copy
from datetime import date
import html
import json
import math
from pathlib import Path
import re
import statistics

from . import report_charts as rc

SCHEMA = 'intrinsicvalue.exhibits/1'
PRICES_SCHEMA = 'intrinsicvalue.exhibits.prices/1'
EVIDENCE_SCHEMA = 'intrinsicvalue.evidence-table/1'
SHEETS = ('Summary', 'Inputs', 'DCF', 'Cases', 'Sensitivity', 'History', 'Peers')
RECORDS = ('valuation', 'assumptions', 'sources', 'history', 'peers', 'prices')
REL_TOL = 1e-9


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
    return tpow(end / start, lift(1.0) / years) - 1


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
    'usd0': (1, 'usd0'), 'usd2': (1, 'usd2'), 'usdB0': (1e-9, 'usdB0'), 'usdB1': (1e-9, 'usdB1'),
    'usdB1_signed': (1e-9, {'fmt': '${:,.1f}B', 'sign': 'parens'}), 'usdB0_signed': (1e-9, {'fmt': '${:,.0f}B', 'sign': 'parens'}),
    'B1': (1e-9, '{:,.1f}'), 'B0': (1e-9, '{:,.0f}'), 'B1_neg': (1e-9, {'fmt': '{:,.1f}', 'sign': 'neg_parens'}),
    'x0': (1, 'x0'), 'x1': (1, 'x1'), 'x2': (1, '{:.2f}x'), 'num0': (1, 'int'), 'num1': (1, 'num1'), 'num2': (1, 'num2'),
    'usd_per2': (1, '${:,.2f}'), 'sh_B1': (1e-9, '{:,.1f}B'), 'num3': (1, '{:.3f}'),
}


def fmt(value, name):
    scale, spec = FORMATS[name]
    return rc.formatter(spec)(float(value) * scale)


class F:
    """A formatted number in a table cell or label: the text is fmt(value), the value stays traced."""

    def __init__(self, value, form, bold=False):
        if form not in FORMATS:
            raise ExhibitError(f'unknown format {form}')
        self.value, self.form, self.bold = lift(value), form, bold

    def text(self):
        out = fmt(self.value, self.form)
        return f'**{out}**' if self.bold else out


class Txt:
    """Text with formatted numbers in it: Txt('{} of sales', F(share, 'pct0'))."""

    def __init__(self, template, *parts):
        self.template, self.parts = template, parts

    def text(self):
        return self.template.format(*[part.text() if isinstance(part, (F, Txt)) else str(part) for part in self.parts])


NA = 'n.a.'
NM = 'n.m.'


# ---------------------------------------------------------------- facts
UNITS = ('pct', 'usd', 'usd_per_share', 'x', 'bp', 'count', 'index', 'ratio', 'years')


def level(metric, value, unit, basis, entity=None, period=None, fid=None):
    """A number the exhibit shows: a margin, an amount, a multiple."""
    return {'kind': 'level', 'id': fid or _fid(metric, entity, period), 'metric': metric, 'entity': entity,
            'period': period, 'value': lift(value), 'unit': unit, 'basis': basis}


def change(metric, start, end, unit, basis, entity=None, start_period=None, end_period=None, fid=None):
    """A move from one value to another; the direction is computed, never stated."""
    start, end = lift(start), lift(end)
    delta = end - start
    fact = {'kind': 'change', 'id': fid or _fid(metric + ' change', entity, end_period), 'metric': metric,
            'entity': entity, 'from': start_period, 'to': end_period, 'start': start, 'end': end, 'value': delta,
            'unit': unit, 'basis': basis,
            'direction': 'up' if float(delta) > 1e-12 else ('down' if float(delta) < -1e-12 else 'flat')}
    if unit in ('usd', 'usd_per_share', 'count', 'index', 'x') and float(start) > 0:
        fact['pct_change'] = end / start - 1
        fact['multiple'] = end / start
    return fact


def extreme(metric, items, which, unit, basis, among):
    """The highest or lowest of ``items`` [(entity or period, value)], with the gap to the next one."""
    items = [(name, lift(v)) for name, v in items if v is not None]
    if len(items) < 2:
        return None
    ordered = sorted(items, key=lambda item: float(item[1]), reverse=(which == 'highest'))
    (top, value), (second, runner) = ordered[0], ordered[1]
    return {'kind': 'extreme', 'id': _fid(f'{which} {metric}', None, among), 'metric': metric, 'which': which,
            'entity': top, 'value': value, 'runner_up': second, 'runner_up_value': runner,
            'gap': abs(value - runner), 'unit': unit, 'basis': basis, 'among': among, 'count': len(items)}


def only(metric, entity, predicate, basis, among):
    """The one item of ``among`` for which ``predicate`` (words) holds."""
    return {'kind': 'only', 'id': _fid(f'only {metric}', entity, among), 'metric': metric, 'entity': entity,
            'predicate': predicate, 'basis': basis, 'among': among}


def _fid(metric, entity, period):
    text = ' '.join(str(part) for part in (entity, metric, period) if part)
    return re.sub(r'[^a-z0-9]+', '_', text.lower()).strip('_')


# ---------------------------------------------------------------- the record
class Exhibit:
    """One exhibit: available (spec, data, facts, cells) or skipped (reason)."""

    def __init__(self, key, name, *, form='chart', primitive=None, args=None, data=None, subtitle='', source='',
                 sheets=(), units='', facts=(), notes=(), status='available', reason=None, kind='generic',
                 table_spec=None):
        self.key, self.name, self.form, self.primitive = key, name, form, primitive
        self.args, self.data = args or {}, data or {'columns': [], 'rows': []}
        self.subtitle, self.source, self.sheets, self.units = subtitle, source, list(sheets), units
        self.facts = [fact for fact in facts if fact]
        self.notes, self.status, self.reason, self.kind = list(notes), status, reason, kind
        self.table_spec = table_spec or {}
        self.cells = []
        if status == 'available':
            self._finish()

    # Walks args, data and facts: every T becomes a float (or F/Txt its text) and is listed in cells.
    def _finish(self):
        def walk(node, where):
            if isinstance(node, (F, Txt)):
                for index, part in enumerate(node.parts if isinstance(node, Txt) else [node]):
                    if isinstance(part, F):
                        self.cells.append({'where': where, 'part': index, 'value': float(part.value), 'format': part.form,
                                           'text': fmt(part.value, part.form), 'trace': part.value.t})
                    elif isinstance(part, Txt):
                        walk(part, where)
                return node.text()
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

    @property
    def available(self):
        return self.status == 'available'

    def to_dict(self, traces=True):
        out = {'key': self.key, 'name': self.name, 'status': self.status, 'kind': self.kind}
        if not self.available:
            out['reason'] = self.reason
            return out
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

    def check_title(self, title):
        return check_title(self, title)


def skipped(key, name, reason, kind='generic'):
    return Exhibit(key, name, status='skipped', reason=reason, kind=kind)


# ---------------------------------------------------------------- takeaway titles
APPROX = r'(?:about|around|roughly|nearly|almost|some|close to|near|approximately|over|more than|under|less than|at least|at most|up to)'
_NUM = r'\(?[-−]?\d[\d,]*(?:\.\d+)?\)?'
_PATTERNS = [
    ('usd', re.compile(r'(?P<approx>' + APPROX + r'\s+)?(?P<neg>[-−(])?\$\s?(?P<n>\d[\d,]*(?:\.\d+)?)\s?(?P<scale>trillion|billion|million|thousand|T|B|bn|M|m|K|k)?\b\)?', re.I)),
    ('pct', re.compile(r'(?P<approx>' + APPROX + r'\s+)?(?P<n>' + _NUM + r')\s?(?:%|percent\b)', re.I)),
    ('bp', re.compile(r'(?P<approx>' + APPROX + r'\s+)?(?P<n>' + _NUM + r')\s?(?:bp|bps|basis points?)\b', re.I)),
    ('pts', re.compile(r'(?P<approx>' + APPROX + r'\s+)?(?P<n>' + _NUM + r')\s?(?:percentage points?|points?|pts|pp)\b', re.I)),
    ('x', re.compile(r'(?P<approx>' + APPROX + r'\s+)?(?P<n>\d[\d,]*(?:\.\d+)?)\s?x\b', re.I)),
]
_SCALE = {'trillion': 1e12, 't': 1e12, 'billion': 1e9, 'b': 1e9, 'bn': 1e9, 'million': 1e6, 'm': 1e6, 'thousand': 1e3, 'k': 1e3}
_PERIOD = re.compile(r"\b(?:FY|fiscal\s+)?(?:19|20)\d\d\b|\bQ[1-4]\b|\b(?:19|20)\d\d[-–/](?:19|20)?\d\d\b", re.I)
UP = re.compile(r'\b(rose|rise[sn]?|rising|grew|grow(?:s|ing|n)?|gain(?:s|ed|ing)?|increas(?:e|es|ed|ing)|climb(?:s|ed|ing)?|'
                r'up|higher|added|adds|expand(?:s|ed|ing)?|widen(?:s|ed|ing)?|improv(?:e|es|ed|ing)|recover(?:s|ed|ing)?|lifts?|lifted|'
                r'rais(?:e|es|ed|ing)|boost(?:s|ed|ing)?|doubl(?:e|es|ed|ing)|tripl(?:e|es|ed)|outgr[eo]w\w*)\b', re.I)
DOWN = re.compile(r'\b(fell|fall(?:s|ing|en)?|drop(?:s|ped|ping)?|declin(?:e|es|ed|ing)|lost|los(?:e|es|ing)|down|lower|lowers|lowered|lowering|'
                  r'reduc(?:e|es|ed|ing)|trim(?:s|med)?|shr[ai]nk(?:s|ing)?|shrunk|cut|cuts|narrow(?:s|ed|ing)?|halved|slid|slipp(?:ed|ing)|'
                  r'gave back|gives back|give back|eroded?|worsen(?:s|ed)?)\b', re.I)
HIGHEST = re.compile(r'\b(highest|largest|most|biggest|best|top|peak|record|greatest|fastest|strongest|leads?)\b', re.I)
LOWEST = re.compile(r'\b(lowest|smallest|least|worst|bottom|slowest|weakest|trough)\b', re.I)
ONLY = re.compile(r'\b(only|alone|sole|no other|none other)\b', re.I)
RATIO_WORDS = {'doubled': 2.0, 'double': 2.0, 'doubles': 2.0, 'twice': 2.0, 'tripled': 3.0, 'triple': 3.0, 'three times': 3.0,
               'halved': 0.5, 'half': 0.5}
WORD_NUMBERS = re.compile(r'\b(a third|two[- ]thirds|a quarter|three[- ]quarters|a fifth|an eighth|nine in ten|one in \w+)\b', re.I)


class TitleCheck:
    """The verdict on a title: ok, problems (each a sentence), the facts each number matched, warnings."""

    def __init__(self, title):
        self.title, self.problems, self.matches, self.warnings = title, [], [], []

    @property
    def ok(self):
        return not self.problems

    def to_dict(self):
        return {'title': self.title, 'ok': self.ok, 'problems': self.problems, 'warnings': self.warnings,
                'matches': self.matches}

    def __repr__(self):
        return f'TitleCheck(ok={self.ok}, problems={self.problems})'


def title_numbers(title):
    """[(kind, value, decimals, approximate, text)] of the numbers in a title; periods (FY2026, 2021) are left out."""
    found, taken = [], []
    text = _PERIOD.sub(lambda m: ' ' * len(m.group(0)), title)
    for kind, pattern in _PATTERNS:
        for m in pattern.finditer(text):
            if any(m.start() < b and a < m.end() for a, b in taken):
                continue
            raw = m.group('n')
            neg = raw.startswith(('(', '-', '−')) or (kind == 'usd' and bool(m.group('neg')))
            digits = raw.strip('()-−').replace(',', '')
            try:
                value = float(digits)
            except ValueError:
                continue
            decimals = len(digits.split('.')[1]) if '.' in digits else 0
            if kind == 'usd' and m.group('scale'):
                value *= _SCALE[m.group('scale').lower()]
            taken.append((m.start(), m.end()))
            found.append((kind, -value if neg else value, decimals, bool(m.group('approx')),
                          m.group(0).strip(), (m.group('scale') or '').lower() if kind == 'usd' else ''))
    return found


def _forms(fact):
    """[(kind, value, what)] the fact's numbers can be written as in a title."""
    unit, out = fact.get('unit'), []

    def add(kind, value, what):
        if value is not None and math.isfinite(value):
            out.append((kind, value, what))
    values = [('value', fact.get('value'))]
    if fact['kind'] == 'change':
        values += [('start', fact.get('start')), ('end', fact.get('end'))]
    if fact['kind'] == 'extreme':
        values += [('runner-up', fact.get('runner_up_value')), ('gap', fact.get('gap'))]
    for what, value in values:
        if value is None:
            continue
        is_delta = fact['kind'] == 'change' and what == 'value' or what == 'gap'
        magnitudes = (value, abs(value)) if is_delta else (value,)
        for v in dict.fromkeys(magnitudes):
            if unit == 'pct':
                add('pct', v * 100, what)
                if is_delta:
                    add('pts', v * 100, what)
                    add('bp', v * 1e4, what)
            elif unit == 'bp':
                add('bp', v, what)
                add('pts', v / 100, what)
            elif unit in ('usd', 'usd_per_share'):
                add('usd', v, what)
            elif unit == 'x':
                add('x', v, what)
            else:
                add('plain', v, what)
    if fact.get('pct_change') is not None:
        add('pct', fact['pct_change'] * 100, 'change')
        add('pct', abs(fact['pct_change']) * 100, 'change')
    if fact.get('multiple') is not None:
        add('x', fact['multiple'], 'multiple')
        add('ratio', fact['multiple'], 'multiple')
    return out


def _matches(number, form_value, kind, decimals, approx, scale_word):
    value = number
    if kind == 'usd' and scale_word:
        # $713B rounds at the billions written: tolerance half a unit of the last digit, in dollars.
        unit = _SCALE[scale_word]
        tol = 0.5 * 10 ** -decimals * unit
    else:
        tol = 0.5 * 10 ** -decimals
    if approx:
        tol = max(tol * 2, abs(value) * 0.1)
    return abs(form_value - value) <= tol + 1e-9 * max(1.0, abs(value))


def _mentions(title, name):
    """The title names ``name``, or its first word when that is a word of five letters or more ("Costco" for Costco Wholesale)."""
    if not name:
        return False
    found = lambda text: re.search(r'(?<![A-Za-z])' + re.escape(text) + r"(?![A-Za-z])", title, re.I) is not None
    name = str(name)
    first = name.split()[0].rstrip("',.")
    return found(name) or (len(name.split()) > 1 and len(first) >= 5 and first.isalpha() and found(first))


_NOUNS = {'gain', 'gains', 'rise', 'fall', 'drop', 'increase', 'decline', 'cut', 'cuts', 'loss', 'growth'}
_DETERMINER = re.compile(r"\b(?:the|a|an|its|their|his|her|our|this|that|of|any|no|each|every|whose|which)\s+(?:\w+\s+)?$", re.I)
_BASIS = re.compile(r'\b(?:on|per|of|for|in)\s+(?:every\s+|each\s+)?\$100\b', re.I)
_RANK_PREFIX = re.compile(r'(second|third)[- ]$', re.I)
_NEAR_PREFIX = re.compile(r'\b(?:near|close to|almost|nearly)\s+(?:its\s+|the\s+|their\s+)?$', re.I)


def _ratio_ok(facts, forms, ratio):
    if any(abs(value - ratio) <= 0.1 * ratio for fact, kind, value, what in forms if kind == 'ratio'):
        return True
    for fact in facts:
        if fact['kind'] == 'change' and fact.get('unit') == 'pct' and float(fact['start']) > 0:
            if abs(float(fact['end']) / float(fact['start']) - ratio) <= 0.1 * ratio:
                return True
    levels = [f for f in facts if f['kind'] == 'level' and float(f['value']) > 0]
    for a in levels:
        for c in levels:
            if a is not c and a['metric'] == c['metric'] and a.get('unit') == c.get('unit'):
                if abs(float(a['value']) / float(c['value']) - ratio) <= 0.1 * ratio:
                    return True
    return False


def check_title(exhibit, title):
    """Test a takeaway title against the exhibit's facts.

    Each number must be one of the facts' numbers at the precision written ("4.2%" holds
    0.0418; "about $4" allows 10%), in a unit that fits (a margin as %, its change as
    points or bp, an amount as $, a multiple as x). "$100" as a basis ("on $100 of
    revenue") is not a claim. A direction word ("rose", "fell", "lifts") needs a change
    fact with that direction among the facts the title's numbers or names point to;
    "doubled", "twice" and "half" need two figures in that ratio. "Highest", "lowest" and
    "only" need a rank fact for a named entity or period ("second-lowest" for the
    runner-up), and the leader must stand clear of the runner-up at the precision written;
    "near its highest" needs only the rank to exist. Fractions in words ("a third") are
    flagged as warnings: house rule 10 writes numbers as numbers.
    """
    check = TitleCheck(title)
    facts = exhibit.facts if isinstance(exhibit, Exhibit) else exhibit
    if isinstance(exhibit, Exhibit) and not exhibit.available:
        check.problems.append(f'Exhibit {exhibit.key} is skipped: {exhibit.reason}')
        return check
    forms = [(fact, kind, value, what) for fact in facts for kind, value, what in _forms(fact)]
    used = []
    mentioned = {fact.get('entity') for fact in facts if fact.get('entity') and _mentions(title, fact.get('entity'))}
    claims = _BASIS.sub(lambda m: ' ' * len(m.group(0)), title)
    for kind, number, decimals, approx, text, scale in title_numbers(claims):
        hits = [(fact, what) for fact, fkind, value, what in forms if fkind == kind and _matches(number, value, kind, decimals, approx, scale)]
        if not hits:
            check.problems.append(f'"{text}" is not among the exhibit\'s figures at the precision written')
            continue
        named = [hit for hit in hits if _mentions(title, hit[0].get('entity')) or _mentions(title, hit[0].get('period'))]
        if mentioned and not [hit for hit in hits if hit[0].get('entity') is None or hit[0].get('entity') in mentioned]:
            owners = ', '.join(sorted({str(hit[0].get('entity')) for hit in hits}))
            check.problems.append(f'"{text}" is the figure of {owners}, which the title does not name beside it')
            continue
        best = (named or hits)[0]
        used.extend(named or hits)
        check.matches.append({'text': text, 'fact': best[0]['id'], 'as': best[1]})
    for word, ratio in RATIO_WORDS.items():
        if re.search(r'\b' + word + r'\b', title, re.I) and not _ratio_ok(facts, forms, ratio):
            check.problems.append(f'"{word}" needs one figure about {ratio:g} times another; the exhibit has none')
    # A growth rate or a change shown as a level ("growth 36%") moves in the direction of its sign.
    changes = [fact for fact in facts if fact['kind'] == 'change'] + \
              [dict(fact, direction='up' if float(fact['value']) > 0 else ('down' if float(fact['value']) < 0 else 'flat'))
               for fact in facts if fact['kind'] == 'level' and re.search(r'growth|change|return on capital added|\bstep\b|effect', str(fact.get('metric')), re.I)]
    for pattern, direction in ((UP, 'up'), (DOWN, 'down')):
        for m in pattern.finditer(title):
            word = m.group(1).lower()
            if word in ('higher', 'lower') or (word in ('up', 'down') and re.match(r'(?:up|down) to\b', title[m.start():], re.I)):
                continue   # a comparison or a range, checked by its numbers
            if word in _NOUNS and _DETERMINER.search(title[:m.start()]):
                continue   # "the gain", "a rise": a noun, not a claim that something moved
            if not changes:
                check.problems.append(f'"{m.group(1)}" claims a change, and the exhibit establishes none')
                continue
            pointed = [c for c in changes if any(c['id'] == fact['id'] for fact, _ in used)] or \
                      [fact for fact in changes if _mentions(title, fact.get('entity')) or _mentions(title, fact.get('metric'))]
            pool = pointed or changes
            if not any(fact['direction'] == direction for fact in pool):
                what = 'figures it cites' if pointed else "exhibit's changes"
                movement = 'a rise' if direction == 'up' else 'a fall'
                check.problems.append(f'"{m.group(1)}" says {movement}, and the {what} moved the other way')
    decimals = max([d for _, _, d, *_ in title_numbers(claims)] + [1])
    for pattern, which in ((HIGHEST, 'highest'), (LOWEST, 'lowest')):
        for m in pattern.finditer(title):
            word = m.group(1).lower()
            ranks = [fact for fact in facts if fact['kind'] == 'extreme' and fact['which'] == which]
            if word in ('most', 'top', 'record', 'lead', 'leads', 'best', 'worst', 'bottom') and not ranks:
                continue   # ordinary words ("most of the gain", "the top of the range") unless the exhibit ranks
            before = title[:m.start()]
            if not ranks:
                check.problems.append(f'"{m.group(1)}" claims a rank the exhibit does not establish')
                continue
            if _NEAR_PREFIX.search(before):
                continue
            if _RANK_PREFIX.search(before):
                if not any(_mentions(title, fact['runner_up']) for fact in ranks):
                    check.problems.append(f'"{before.split()[-1]}{m.group(1)}": the runner-up in the exhibit is not the one named')
                continue
            named = [fact for fact in ranks if _mentions(title, fact['entity'])]
            if not named:
                leaders = ', '.join(sorted({str(fact['entity']) for fact in ranks}))
                check.problems.append(f'"{m.group(1)}": the {which} in the exhibit is {leaders}, which the title does not name')
                continue
            fact = named[0]
            scale = {'pct': 100, 'bp': 1, 'x': 1}.get(fact['unit'], 1)
            if fact.get('gap') is not None and round(float(fact['gap']) * scale, decimals) == 0:
                check.problems.append(f'"{m.group(1)}": {fact["entity"]} leads {fact["runner_up"]} by less than the precision written')
    for m in ONLY.finditer(title):
        if not [fact for fact in facts if fact['kind'] == 'only' and _mentions(title, fact['entity'])]:
            check.problems.append(f'"{m.group(1)}" claims exclusivity the exhibit does not establish')
    for m in WORD_NUMBERS.finditer(title):
        check.warnings.append(f'"{m.group(1)}": house rule 10 writes numbers as numbers')
    return check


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
                 evidence=(), names=None):
        valuation, assumptions, history, peers, prices, dossier = (_load(x) for x in (valuation, assumptions, history, peers,
                                                                                    prices, dossier))
        sources = _load(sources) if not isinstance(sources, list) else sources
        if not isinstance(valuation, dict) or 'scenarios' not in valuation:
            raise ExhibitError('valuation.json with scenarios is required')
        self.records = {'valuation': valuation, 'assumptions': assumptions, 'sources': sources, 'history': history,
                        'peers': peers, 'prices': prices}
        self.docs = {name: Doc(name, data) for name, data in self.records.items() if data is not None}
        self.v, self.a = self.docs['valuation'], self.docs.get('assumptions')
        self.hd, self.pd, self.xd = self.docs.get('history'), self.docs.get('peers'), self.docs.get('prices')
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
    def load(cls, run_dir, history=None, peers=None, prices=None, dossier=None, evidence=(), names=None):
        run = Path(run_dir)
        need = lambda name: _load(str(run / name)) if (run / name).exists() else None
        return cls(need('valuation.json'), need('assumptions.json'), need('sources.json'), history, peers, prices,
                   dossier, evidence, names)

    def _filing_text(self):
        parts = []
        for doc in (self.dossier or {}).get('documents', []):
            if doc.get('role') in ('annual_report', 'latest_annual_report', '10-K') or doc.get('form') in ('10-K', '20-F'):
                parts += [section.get('text', '') for section in doc.get('sections', [])]
        for source in self.records.get('sources') or []:
            data = source.get('data') if isinstance(source, dict) else None
            if isinstance(data, dict) and source.get('kind') == 'sec_filing':
                parts += [item.get('text', '') for item in data.get('excerpts') or [] if isinstance(item, dict)]
        return '\n'.join(parts)[:2_000_000]

    def _calendar(self):
        history = self.records['history'] or {}
        self.fiscal_years = [row for row in history.get('fiscal_years') or [] if row.get('fiscal_year') is not None]
        end = ((self.records['assumptions'] or {}).get('input_dates', {}).get('revenue', {}) or {}).get('end_date')
        self.base_end = end
        rows = [row for row in self.fiscal_years if not end or row['end'] <= end]
        self.years = [row['fiscal_year'] for row in rows]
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

    def peer_name(self, ticker):
        if ticker == self.ticker:
            return self.name
        record = self.peer(ticker) or {}
        return self.names.get(ticker) or short_name(record.get('issuer')) or ticker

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

    def is_financial(self):
        """Banks, lenders, brokers and insurers (SIC 6000-6411): enterprise value is not meaningful."""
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


def source_line(inp, documents, sheets, note=None):
    """'Source: <who published the figures>. <note> Model sheet: X.' from document keys and free phrases."""
    phrases = []
    for item in documents:
        if item == 'filings':
            phrases.append(f"{inp.possessive()} annual reports, {inp.history_span()}, as reported to the SEC")
        elif item == 'segment_note':
            phrases.append(f"{inp.possessive()} annual reports, segment note, {inp.history_span()}")
        elif item == 'peers':
            day = (inp.records.get('peers') or {}).get('valuation_date')
            phrases.append("each company's annual report for its latest fiscal year, as reported to the SEC"
                           + (f'; prices at the {long_date(day)} close from Yahoo Finance' if day else ''))
        elif item == 'model':
            phrases.append(f"our model of {inp.name}, valued {long_date(inp.v.raw('valuation_date'))}")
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
         "growth_added": {...}}

    Rates move as the engine's own rate rows move them: the pretax debt cost moves with the
    Treasury rate, terminal growth follows the Treasury rate, and a terminal return that
    follows the rate follows the new terminal rate. "level" adds the same points to every
    year's margin; "ramp" adds them in equal steps, nothing in year 1 and all of it in the
    last year (the margin is then held). Parameters are {"value", "trace"} so that every
    input of a case is traced too.
    """

    DROP = ('operating_model', 'counterfactuals', 'monitoring', 'repurchase_tests', 'rate_history', 'beta_cross_checks')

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
            rate['risk_free_rate'] = dict(rate['risk_free_rate'], value=rf)
            rate['equity_risk_premium'] = dict(rate['equity_risk_premium'], value=erp)
            rate['pretax_cost_of_debt'] = dict(rate['pretax_cost_of_debt'], value=rate['pretax_cost_of_debt']['value'] + rf - old)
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
    for spec in inputs.evidence:
        record, problems = evidence_exhibit(spec, inputs)
        record.group = 'evidence'
        records.append(record)
    return Catalog(inputs, records, context)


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


def trace_record(record_dict, tracer):
    """Problems with one exhibit's numbers: each cell recomputed from the records and found where it is shown."""
    problems = []
    view = {'args': record_dict['spec']['args'], 'data': record_dict['data'], 'facts': record_dict['facts']}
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
            if not isinstance(shown, str) or cell['text'] not in shown:
                local.append(f'text {cell["text"]!r} is not in {shown!r}')
        elif shown is not None and not (isinstance(shown, (int, float)) and math.isclose(shown, cell['value'], rel_tol=1e-12, abs_tol=1e-12)):
            local.append(f'shown {shown!r}, cell {cell["value"]!r}')
        problems += [f'{record_dict["key"]} {cell["where"]}: {p}' for p in local]
    return problems


def trace_check(catalog_or_dicts, records, evidence=()):
    """Recompute every number of every available exhibit from ``records`` ({name: data}).

    Returns {'exhibits', 'numbers', 'case_recalculations', 'problems': [...]}.
    """
    tracer = Tracer(records, evidence)
    items = catalog_or_dicts.to_dict()['exhibits'] if isinstance(catalog_or_dicts, Catalog) else catalog_or_dicts
    problems, numbers, count = [], 0, 0
    for item in items:
        if item.get('status') != 'available':
            continue
        count += 1
        numbers += len(item['cells'])
        problems += trace_record(item, tracer)
    return {'exhibits': count, 'numbers': numbers, 'case_recalculations': tracer.case_runs, 'problems': problems}


# ---------------------------------------------------------------- evidence tables from the writer
EVIDENCE_KINDS = ('label', 'text', 'number', 'percent', 'usd', 'usd_per_share', 'multiple', 'bp', 'date')
_SCALE_WORDS = {'': 1.0, 'K': 1e3, 'M': 1e6, 'B': 1e9, 'T': 1e12}
_QUOTE_NUMBER = re.compile(r'(?P<neg>[(−-])?\$?\s?(?P<n>\d[\d,]*(?:\.\d+)?)\s?(?P<unit>%|percent|bps?|basis points?|x|times|'
                           r'trillion|billion|million|thousand|bn|T|B|M|K)?(?![\w.])', re.I)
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
     "sheet": "History" | null,
     "chart": null | {"primitive": "column_chart" | "hbar_chart" | "line_chart", "label_column": 0, "value_columns": [1, 2, 3]}}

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


def quote_numbers(quote, unit=None):
    """[(value, tolerance)] of the numbers in a quote, scaled by their own words (billion, %, bp)."""
    out = []
    for m in _QUOTE_NUMBER.finditer(quote):
        digits = m.group('n').replace(',', '')
        try:
            value = float(digits)
        except ValueError:
            continue
        decimals = len(digits.split('.')[1]) if '.' in digits else 0
        word = (m.group('unit') or '').lower()
        scale = 1.0
        if word in ('%', 'percent'):
            scale = 0.01
        elif word in ('bp', 'bps', 'basis point', 'basis points'):
            scale = 1e-4
        elif word in _UNIT_SCALE:
            scale = _UNIT_SCALE[word]
        elif unit:
            scale = _SCALE_WORDS.get(unit.upper(), 1.0)
        sign = -1 if m.group('neg') else 1
        out.append((sign * value * scale, 0.5 * 10 ** -decimals * scale))
        if m.group('neg'):
            out.append((value * scale, 0.5 * 10 ** -decimals * scale))
    return out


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


def _evidence_format(column, value):
    kind, decimals = column.get('kind'), column.get('decimals')
    if kind == 'percent':
        return F(value, {0: 'pct0', 2: 'pct2'}.get(decimals, 'pct1'))
    if kind == 'usd':
        scale = (column.get('scale') or 'B').upper()
        name = {'B': 'usdB1' if decimals != 0 else 'usdB0'}.get(scale)
        if name:
            return F(value, name)
        return Txt('${}{}', F(value / _SCALE_WORDS.get(scale, 1.0), 'num1' if decimals != 0 else 'num0'), scale if scale != '' else '')
    if kind == 'usd_per_share':
        return F(value, 'usd2' if decimals != 0 else 'usd0')
    if kind == 'multiple':
        return F(value, 'x1' if decimals != 0 else 'x0')
    if kind == 'bp':
        return F(value * 1e-4, 'bp')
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
    if problems:
        record = skipped(key or 'evidence', name, '; '.join(problems), kind='evidence')
        record.status = 'rejected'
        return record, problems
    values, texts = {}, {}

    def getter(r, c):
        if (r, c) not in values:
            raise ExhibitError(f'r{r}c{c} is not a number cell')
        return values[(r, c)]
    pending = []
    for r, row in enumerate(rows):
        cells = row.get('cells') or []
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
            if kind in ('label', 'text', 'date') or (value is None and 'text' in cell):
                texts[(r, c)] = str(cell.get('text', cell.get('value', '')))
                continue
            if value is None:
                problems.append(f'r{r}c{c}: a {kind} cell needs a numeric value (or a text such as "not disclosed")')
                continue
            stored = value * (1e4 if kind == 'bp' else 1.0)
            if not any(abs(q - value) <= tol + 1e-12 * abs(value) for q, tol in quote_numbers(quote, cell.get('quote_unit'))):
                problems.append(f'r{r}c{c}: {value!r} is not among the numbers of the quote')
                continue
            values[(r, c)] = T(value, {'src': 'evidence', 'key': key, 'cell': [r, c], 'source': source})
    for r, c, cell in pending:
        try:
            values[(r, c)] = _derive(cell['derived'], getter)
        except (ExhibitError, ZeroDivisionError, SyntaxError) as error:
            problems.append(f'r{r}c{c}: {error}')
    if problems:
        record = skipped(key, name, '; '.join(problems[:12]), kind='evidence')
        record.status = 'rejected'
        return record, problems
    head = [c['name'] for c in columns]
    table, data, facts = [], [], []
    label_col = next((i for i, c in enumerate(columns) if c['kind'] == 'label'), None)
    for r, row in enumerate(rows):
        line = []
        for c, column in enumerate(columns):
            if (r, c) in values:
                cell = _evidence_format(column, values[(r, c)])
                if row.get('bold') and isinstance(cell, F):
                    cell.bold = True
                line.append(cell)
            else:
                text = texts.get((r, c), '')
                line.append(f'**{text}**' if row.get('bold') and text else text)
        table.append(line)
    for c, column in enumerate(columns):
        unit = EVIDENCE_FORMATS.get(column['kind'], (None,))[0]
        if unit is None:
            continue
        items = []
        for r, row in enumerate(rows):
            if (r, c) in values:
                entity = texts.get((r, label_col)) if label_col is not None else f'row {r + 1}'
                v = values[(r, c)] * (1e4 if column['kind'] == 'bp' else 1)
                facts.append(level(column['name'] or 'value', v, unit, spec.get('source_line'), entity, column['name']))
                items.append((entity, v))
        facts.append(extreme(column['name'] or 'value', items, 'highest', unit, spec.get('source_line'), 'rows'))
        facts.append(extreme(column['name'] or 'value', items, 'lowest', unit, spec.get('source_line'), 'rows'))
    series = spec.get('series_columns') or []
    if len(series) >= 2:
        first, last = series[0], series[-1]
        for r in range(len(rows)):
            if (r, first) in values and (r, last) in values:
                unit = EVIDENCE_FORMATS.get(columns[last]['kind'], ('count',))[0]
                entity = texts.get((r, label_col)) if label_col is not None else f'row {r + 1}'
                facts.append(change(entity or 'value', values[(r, first)], values[(r, last)], unit, spec.get('source_line'), entity,
                                    columns[first]['name'], columns[last]['name']))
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
        if unit == 'pct':
            return f'{v * 100:.1f}%'
        if unit == 'usd':
            return f'${v / 1e9:,.1f}B' if abs(v) >= 1e8 else f'${v:,.2f}'
        if unit == 'usd_per_share':
            return f'${v:,.2f}'
        if unit == 'x':
            return f'{v:.1f}x'
        if unit == 'bp':
            return f'{v:+.0f} bp'
        return f'{v:,.1f}'
    who = ', '.join(str(p) for p in (fact.get('entity'), fact.get('period')) if p)
    if fact['kind'] == 'change':
        delta = f'{fact["value"] * 100:+.1f} pts' if unit == 'pct' else show(fact['value'])
        return f'{fact["metric"]} ({fact.get("entity") or ""}): {show(fact["start"])} to {show(fact["end"])}, {delta}, {fact["direction"]}'
    if fact['kind'] == 'extreme':
        return f'{fact["which"]} {fact["metric"]} among {fact["among"]}: {fact["entity"]} {show(fact["value"])}, next {fact["runner_up"]} {show(fact["runner_up_value"])}'
    if fact['kind'] == 'only':
        return f'only {fact["entity"]} {fact["predicate"]}'
    return f'{fact["metric"]}{" (" + who + ")" if who else ""}: {show(fact["value"])}'


def gallery_markdown(cat, max_facts=10):
    inp = cat.inputs
    av, sk = cat.available(), cat.skipped()
    lines = [f'# {inp.name}: the exhibit catalog', '',
             f'Every exhibit the house style can show for {inp.name}, computed from the saved run valued {long_date(inp.v.raw("valuation_date"))}, '
             f'its history and its peers: {len(av)} available and {len(sk)} skipped. Titles here name each exhibit; the writer supplies '
             f'the takeaway title, and the catalog checks it against the facts listed under each exhibit.', '']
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
        p.add_argument('--dossier')
        p.add_argument('--evidence', action='append', default=[])
        p.add_argument('--no-cases', action='store_true')
        p.add_argument('--out')
    args = parser.parse_args(argv)
    evidence = [_load(path) for path in args.evidence]
    inputs = Inputs.load(args.run_dir, history=args.history, peers=args.peers, prices=args.prices, dossier=args.dossier, evidence=evidence)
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
