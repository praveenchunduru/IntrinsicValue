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
    facts      what the exhibit establishes, each with a stable id, for the writer to cite
               and for ``bind_title`` to fill a takeaway title from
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

Takeaway titles are the writer's, written bound to the facts: ``bind_title(record,
template)`` takes text with placeholders that name facts ("Operating profit [grew:op_growth]
{op_growth} a year") and fills each from the fact, so no number can be wrong or
misattributed. Claim words come only from a fixed vocabulary and each must name the fact
that supports it; free text may hold no digits, number words or claim words, and each
clause may name only the entities, periods and metrics of the figures it cites. A title
that fails gets a plain reason for each problem. See ``TITLE_DOC``.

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
    'usd2_signed': (1, {'fmt': '${:,.2f}', 'sign': 'parens'}), 'usd0_signed': (1, {'fmt': '${:,.0f}', 'sign': 'parens'}),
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


def level(metric, value, unit, basis, entity=None, period=None, fid=None, window=None):
    """A number the exhibit shows: a margin, an amount, a multiple. ``window`` (from, to) for a figure over years."""
    fact = {'kind': 'level', 'id': fid or _fid(metric, entity, period), 'metric': metric, 'entity': entity,
            'period': period, 'value': lift(value), 'unit': unit, 'basis': basis}
    if window:
        fact['from'], fact['to'] = window
    return fact


def change(metric, start, end, unit, basis, entity=None, start_period=None, end_period=None, fid=None):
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


def series_facts(metric, items, unit, basis, entity, missing=()):
    """Rank, "since" and every-year facts for a series [(period label, value)] in order.

    The extremes carry ``missing`` (labels of interior years without a figure), and a rank
    word cannot be bound to them. The "since" fact says the latest value is the highest (or
    lowest) since the last earlier period at or beyond it; every-year facts are emitted only
    for an unbroken record, and only when true.
    """
    items = [(name, lift(v)) for name, v in items if v is not None]
    out = []
    for which in ('highest', 'lowest'):
        fact = extreme(metric, items, which, unit, basis, 'years')
        if fact:
            fact['from'], fact['to'] = items[0][0], items[-1][0]
            if missing:
                fact['missing'] = ', '.join(missing)
            out.append(fact)
    if len(items) >= 3 and not missing:
        (last, value), earlier = items[-1], items[:-1]
        for which, beyond in (('highest', lambda a, b: a >= b), ('lowest', lambda a, b: a <= b)):
            hits = [name for name, v in earlier if beyond(float(v), float(value))]
            if hits and hits[-1] != earlier[-1][0]:
                out.append({'kind': 'since', 'id': _fid(f'{which} since', None, metric), 'metric': metric, 'which': which,
                            'entity': last, 'value': value, 'since': hits[-1], 'unit': unit, 'basis': basis})
        steps = [float(items[i][1]) - float(items[i - 1][1]) for i in range(1, len(items))]
        claims = []
        if all(s > 0 for s in steps):
            claims.append('up every year')
        if all(s < 0 for s in steps):
            claims.append('down every year')
        if all(s >= 0 for s in steps):
            claims.append('never down')
        if all(s <= 0 for s in steps):
            claims.append('never up')
        for claim in claims:
            out.append({'kind': 'all', 'id': _fid(claim.replace(' ', '_'), None, metric), 'metric': metric, 'claim': claim,
                        'entity': entity, 'from': items[0][0], 'to': items[-1][0], 'unit': unit, 'basis': basis})
    return out


def term(fid, text, names=(), basis='a defined term'):
    """A numeral that is part of a name or a defined term ("15% return", "FY2036"), with the names it stands for."""
    return {'kind': 'term', 'id': fid, 'metric': 'term', 'text': text, 'names': list(names), 'basis': basis}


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

    def bind_title(self, template):
        return bind_title(self, template)


def skipped(key, name, reason, kind='generic'):
    return Exhibit(key, name, status='skipped', reason=reason, kind=kind)


# ---------------------------------------------------------------- takeaway titles, bound to the facts
# A title is a template: text with placeholders that name the exhibit's facts, "{id}" or "{id.field}"
# or "{id.field:form}", and claim words written as "[word:id]" or "[word:id,id2]" from a fixed
# vocabulary. Python fills each placeholder with the fact's formatted value and keeps a claim word
# only when its fact supports it, so no number can be wrong and no word can claim more than a fact
# establishes. Free text may hold no digits, number words or claim words, and the names in each
# clause must be the names of the facts it cites.

TITLE_DOC = """Bound titles: ``bind_title(record, template)``.

Placeholders  {id} the fact's value; {id.field} one of its parts; {id.field:form} at a chosen precision.
  number fields  value (default), size (a change without its sign; needs a direction word on the same
                 fact), start, end, gap, runner_up_value, pct_change, multiple
  text fields    entity, runner_up, period, from, to, since, predicate (an "only" fact), text (a term)
  forms          pct0 pct1 pct2 (a share or margin), pts0 pts1 pts2 bp (a change in a share),
                 usd0 usd1 usd2 usdM0 usdB0 usdB1 usdT1 (an amount), x0 x1 x2 (a multiple), num0 num1
Claim words   [word:id] for one fact, [word:a,b] for a comparison of a with b (a on the left of the word)
  direction   rose grew increased gained climbed expanded widened added adds lifted raised rise gain
              increase expansion growth | fell declined dropped shrank narrowed contracted eased lost
              cut cuts lowered reduced fall decline drop contraction | held unchanged was flat
              (a change fact, or a growth, step or effect figure, moving that way)
  comparison  above below higher than lower than more than less than greater than larger than smaller
              than exceeds tops over under trails behind ahead of faster than slower than at least
              at most level with in line with the same as (two facts in the same unit)
  ratio       doubled tripled halved more than doubled more than tripled more than halved twice
              more than twice three times half less than half (a change's end over its start, or a
              multiple or share)
  rank        highest largest most biggest greatest top peak peaked fastest leads led | lowest
              smallest least fewest slowest low bottom trough; second-highest second-largest
              second-lowest second-smallest (an extreme fact, its leader or runner-up named)
  since       highest since, lowest since (a "since" fact, with {id.since} after it)
  only        only, the only (an "only" fact, with {id.entity} and {id.predicate} in the clause)
  every year  rose every year, grew every year, increased every year, fell every year, declined every
              year, never fell, never declined, never rose (an "all" fact)
Terms (kind "term") hold numerals that are part of a name or a defined term: {return15} is "15% return".
"""

_DIR_WORDS = {'up': ('rose', 'rises', 'rise', 'grew', 'grows', 'increased', 'increases', 'increase', 'gained', 'gains', 'gain',
                     'climbed', 'climbs', 'expanded', 'expands', 'expansion', 'widened', 'widens', 'added', 'adds', 'add',
                     'lifted', 'lifts', 'raised', 'raises', 'growth'),
              'down': ('fell', 'falls', 'fall', 'declined', 'declines', 'decline', 'dropped', 'drops', 'drop', 'shrank', 'shrinks',
                       'narrowed', 'narrows', 'contracted', 'contracts', 'contraction', 'eased', 'eases', 'lost', 'loses', 'cut',
                       'cuts', 'lowered', 'lowers', 'reduced', 'reduces', 'subtracts', 'takes away'),
              'flat': ('held', 'holds', 'held steady', 'unchanged', 'was flat', 'is flat')}
_CMP_WORDS = {'above': '>', 'higher than': '>', 'more than': '>', 'greater than': '>', 'larger than': '>', 'bigger than': '>',
              'exceeds': '>', 'exceeded': '>', 'tops': '>', 'topped': '>', 'over': '>', 'ahead of': '>', 'faster than': '>',
              'below': '<', 'lower than': '<', 'less than': '<', 'smaller than': '<', 'under': '<', 'trails': '<', 'trailed': '<',
              'behind': '<', 'slower than': '<', 'at least': '>=', 'at most': '<=', 'level with': '=', 'in line with': '=',
              'the same as': '=', 'matches': '=', 'matched': '='}
_RATIO_WORDS = {'doubled': ('~', 2.0), 'tripled': ('~', 3.0), 'halved': ('~', 0.5), 'twice': ('~', 2.0), 'three times': ('~', 3.0),
                'half': ('~', 0.5), 'more than doubled': ('>', 2.0), 'more than tripled': ('>', 3.0), 'more than halved': ('<', 0.5),
                'more than twice': ('>', 2.0), 'more than three times': ('>', 3.0), 'less than half': ('<', 0.5)}
_RANK_WORDS = {'highest': 'highest', 'largest': 'highest', 'most': 'highest', 'biggest': 'highest', 'greatest': 'highest', 'top': 'highest',
               'peak': 'highest', 'peaked': 'highest', 'fastest': 'highest', 'leads': 'highest', 'led': 'highest',
               'lowest': 'lowest', 'smallest': 'lowest', 'least': 'lowest', 'fewest': 'lowest', 'slowest': 'lowest', 'low': 'lowest',
               'bottom': 'lowest', 'trough': 'lowest'}
_RUNNER_WORDS = {'second-highest': 'highest', 'second-largest': 'highest', 'second-lowest': 'lowest', 'second-smallest': 'lowest'}
_SINCE_WORDS = {'highest since': 'highest', 'lowest since': 'lowest'}
_ONLY_WORDS = ('only', 'the only')
_ALL_WORDS = {'rose every year': 'up every year', 'rose in every year': 'up every year', 'grew every year': 'up every year',
              'grew in every year': 'up every year', 'increased every year': 'up every year', 'fell every year': 'down every year',
              'fell in every year': 'down every year', 'declined every year': 'down every year', 'never fell': 'never down',
              'never declined': 'never down', 'never rose': 'never up', 'every company raised': 'up for every company',
              'every company in the group raised': 'up for every company', 'every company lowered': 'down for every company',
              'every company in the group lowered': 'down for every company'}
VOCABULARY = {**{w: ('direction', d) for d, words in _DIR_WORDS.items() for w in words},
              **{w: ('compare', op) for w, op in _CMP_WORDS.items()}, **{w: ('ratio', r) for w, r in _RATIO_WORDS.items()},
              **{w: ('rank', r) for w, r in _RANK_WORDS.items()}, **{w: ('runner_up', r) for w, r in _RUNNER_WORDS.items()},
              **{w: ('since', r) for w, r in _SINCE_WORDS.items()}, **{w: ('only', None) for w in _ONLY_WORDS},
              **{w: ('all', c) for w, c in _ALL_WORDS.items()}}

_NUMBER_WORDS = re.compile(
    r"\b(zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|"
    r"nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundreds?|thousands?|millions?|billions?|trillions?|dozens?|"
    r"half|halves|thirds?|quarters?|fifths?|tenths?|twice|thrice|double[sd]?|doubling|triple[sd]?|tripling|quadrupled?|"
    r"second|fourth|sixth|seventh|eighth|ninth|percent|percentage|bps?|basis)\b", re.I)
_CLAIM_WORDS = re.compile(
    r"\b(ris(?:e|es|en|ing)|rose|gr[eo]w|grows|growing|grown|gain(?:s|ed|ing)?|increas\w*|climb\w*|expand\w*|expansion|widen\w*|"
    r"add(?:s|ed|ing)?|lift(?:s|ed|ing)?|rais(?:e|es|ed|ing)|boost\w*|jump\w*|surg\w*|soar\w*|spik(?:e|es|ed|ing)|swell\w*|swollen|"
    r"balloon\w*|rall(?:y|ies|ied)|rebound\w*|recover\w*|improv\w*|accelerat\w*|"
    r"fall(?:s|en|ing)?|fell|drop\w*|declin\w*|slump\w*|plung\w*|sink\w*|sank|sunk|tumbl\w*|dip(?:s|ped|ping)?|eas(?:e|es|ed|ing)|"
    r"compress\w*|contract(?:s|ed|ing|ion)?|shr[iau]nk\w*|narrow\w*|cut(?:s|ting)?|los(?:e|es|ing|t|s)|loss(?:es)?|slid(?:e|es|ing)?|"
    r"slip\w*|erod\w*|erosion|collaps\w*|crash\w*|deteriorat\w*|worsen\w*|decelerat\w*|slow\w*|shed(?:s|ding)?|trim(?:s|med|ming)?|"
    r"reduc\w*|lower\w*|weaken\w*|fad(?:e|es|ed|ing)|retreat\w*|halv\w*|subtract\w*|held|holds?|unchanged|flat|steady|stable|"
    r"high(?:er|est|s)?|low(?:er|est|s)?|top(?:s|ped|ping)?|bottom\w*|peak\w*|trough\w*|records?|best|worst|most|least|more|less|"
    r"fewer|few|greater|greatest|larg(?:er|est)|small(?:er|est)|bigg(?:er|est)|fast(?:er|est)|lead(?:s|ing)?|led|trail\w*|lag\w*|"
    r"beat\w*|outpac\w*|outgr\w*|outperform\w*|underperform\w*|surpass\w*|overtak\w*|exceed\w*|above|below|beyond|ahead|behind|"
    r"match(?:es|ed)?|equal\w*|same|level|nearly|almost|barely|just|near|close|up|down|"
    r"only|alone|sole(?:ly)?|unique\w*|every|each|never|always|ever|all|any|none|nobody|unprecedented|unmatched|"
    r"strong\w*|weak\w*|better|worse|negative|positive|not|no|nor|neither|without|hardly|scarcely|nothing|since|over|under)\b", re.I)
_EXEMPT = re.compile(r"\b(?:make|makes|made|making) up\b|\btrailing(?=\s+(?:diluted\s+)?(?:earnings|eps)\b)", re.I)
_SPLIT = re.compile(r'[;:,—]|\b(?:while|whereas|but|and|against|versus|vs\.?|though|although|yet)\b', re.I)
_TOKEN = re.compile(r'\{([^{}]*)\}|\[([^\[\]]*)\]')
_COMMON = {'the', 'our', 'a', 'an', 'at', 'in', 'on', 'of', 'for', 'with', 'from', 'to', 'by', 'as', 'its', 'their', 'this', 'that',
           'these', 'those', 'it', 'they', 'we', 'what', 'where', 'how', 'why', 'which', 'who', 'when', 'if', 'what', 'there', 'here',
           'between', 'across', 'after', 'before', 'through', 'within', 'into', 'per', 'cash', 'free', 'capital', 'return', 'returns',
           'net', 'debt', 'enterprise', 'equity', 'terminal', 'base', 'case', 'standard', 'method', 'value', 'values', 'price', 'share',
           'shares', 'margin', 'margins', 'revenue', 'sales', 'operating', 'gross', 'profit', 'income', 'growth', 'new', 'reported',
           'segment', 'segments', 'peers', 'peer', 'company', 'companies', 'group', 'business', 'paths', 'path', 'signposts', 'pessimistic',
           'optimistic', 'bull', 'bear', 'dividends', 'repurchases', 'buybacks', 'capex', 'depreciation', 'treasury', 'nopat', 'roic',
           'eps', 'ebit', 'p/e', 'rates', 'rate', 'median', 'at', 'even', 'each', 'investors', 'market', 'buying', 'paying', 'pays'}

# Metric nouns a title may name, each with the words that name it.
METRIC_NOUNS = {
    'revenue': ('revenue', 'revenues', 'sales', 'net sales'),
    'operating profit': ('operating profit', 'operating income', 'operating earnings', 'ebit'),
    'operating margin': ('operating margin', 'operating margins', 'ebit margin'),
    'gross margin': ('gross margin', 'gross margins'), 'gross profit': ('gross profit',),
    'operating expenses': ('operating expenses', 'operating expense', 'expense ratio', 'operating expense ratio', 'opex'),
    'cost of revenue': ('cost of revenue', 'cost of sales'),
    'capital expenditure': ('capital expenditure', 'capital expenditures', 'capex', 'capital spending'),
    'depreciation': ('depreciation', 'depreciation and amortization', 'amortization'),
    'return on invested capital': ('return on invested capital', 'roic', 'return on capital', 'returns on capital'),
    'return on capital added': ('return on capital added', 'return on the capital added'),
    'capital turnover': ('capital turnover', 'turnover'), 'invested capital': ('invested capital',),
    'free cash flow': ('free cash flow', 'fcff'), 'operating cash flow': ('operating cash flow', 'cash from operations'),
    'nopat': ('nopat', 'after-tax operating profit'), 'net new investment': ('net new investment', 'reinvestment', 'reinvests', 'reinvested'),
    'dividends': ('dividends', 'dividend'), 'repurchases': ('repurchases', 'buybacks', 'share repurchases', 'repurchase price'),
    'acquisitions': ('acquisitions',), 'debt': ('debt', 'borrowings'), 'leases': ('leases', 'lease liabilities'),
    'working capital': ('working capital',), 'enterprise value': ('enterprise value',), 'equity value': ('equity value',),
    'terminal value': ('terminal value',), 'value': ('value', 'values', 'value per share', 'worth'),
    'share price': ('share price', 'price', 'stock price'),
    'earnings': ('earnings', 'eps', 'net income', 'earnings per share', 'p/e', 'multiple of earnings', 'price-earnings', 'trailing earnings',
                 'trailing diluted eps', 'trailing diluted earnings'),
    'treasury rate': ('treasury rate', 'risk-free rate'), 'equity risk premium': ('equity risk premium', 'risk premium', 'premium'),
    'discount rate': ('discount rate', 'cost of capital'), 'tax rate': ('tax rate',),
    'research and development': ('research and development', 'r&d'),
    'selling, general and administrative': ('selling, general and administrative', 'sg&a'), 'margin': ('margin', 'margins'),
    'growth': ('growth',), 'cash': ('cash',)}
_IMPLIED = (('margin', ('revenue',)), ('operating margin', ('operating profit',)), ('gross margin', ('gross profit',)),
            ('price over', ('earnings',)), ('multiple', ('earnings',)))
SCENARIO_ALIASES = {'Base': ('base case', 'base forecast', 'central case'),
                    'Optimistic': ('optimistic', 'optimistic case', 'bull case', 'bull', 'upside case', 'upside'),
                    'Pessimistic': ('pessimistic', 'pessimistic case', 'bear case', 'bear', 'downside case', 'downside')}

TITLE_FORMS = {'pct0': (100, '{:.0f}%'), 'pct1': (100, '{:.1f}%'), 'pct2': (100, '{:.2f}%'),
               'pts0': (100, '{:.0f} points'), 'pts1': (100, '{:.1f} points'), 'pts2': (100, '{:.2f} points'), 'bp': (1e4, '{:.0f} bp'),
               'usd0': (1, '${:,.0f}'), 'usd1': (1, '${:,.1f}'), 'usd2': (1, '${:,.2f}'), 'usdM0': (1e-6, '${:,.0f}M'),
               'usdB0': (1e-9, '${:,.0f}B'), 'usdB1': (1e-9, '${:,.1f}B'), 'usdT1': (1e-12, '${:,.1f}T'),
               'x0': (1, '{:.0f}x'), 'x1': (1, '{:.1f}x'), 'x2': (1, '{:.2f}x'), 'num0': (1, '{:,.0f}'), 'num1': (1, '{:,.1f}'),
               'count': (1e-9, '{:,.2f} billion')}
_UNIT_FORMS = {'pct': ('pct0', 'pct1', 'pct2'), 'pct_delta': ('pts0', 'pts1', 'pts2', 'bp'), 'bp': ('bp', 'pts0', 'pts1', 'pts2'),
               'usd': ('usd0', 'usd1', 'usd2', 'usdM0', 'usdB0', 'usdB1', 'usdT1'), 'usd_per_share': ('usd0', 'usd2'),
               'x': ('x0', 'x1', 'x2'), 'index': ('num0', 'num1'), 'count': ('count', 'num0'), 'years': ('num0', 'num1'),
               'ratio': ('x1', 'x2')}
NUMBER_FIELDS = ('value', 'size', 'start', 'end', 'gap', 'runner_up_value', 'pct_change', 'multiple')
TEXT_FIELDS = ('entity', 'runner_up', 'period', 'from', 'to', 'since', 'predicate', 'text')
_SIGNED_LEVEL = re.compile(r'growth|change|return on capital added|\bstep\b|effect|added operating profit|steps', re.I)
_SCENARIOS = ('Base', 'Optimistic', 'Pessimistic')


class Title:
    """A bound title: ok, the rendered text, the problems (each a plain sentence) and the facts it cites."""

    def __init__(self, template):
        self.template, self.problems, self.facts, self.parts = template, [], [], []

    @property
    def ok(self):
        return not self.problems

    @property
    def text(self):
        out = ''.join(self.parts)
        return out[:1].upper() + out[1:] if out else out

    def to_dict(self):
        return {'template': self.template, 'ok': self.ok, 'text': self.text if self.ok else None, 'problems': self.problems,
                'facts': self.facts}

    def __repr__(self):
        return f'Title(ok={self.ok}, text={self.text!r}, problems={self.problems})'


def _delta_unit(fact):
    return 'pct_delta' if fact.get('unit') == 'pct' and (fact['kind'] == 'change' or fact.get('signed_pct')) else fact.get('unit')


def _default_form(fact, field, value):
    unit = fact.get('unit')
    if field == 'pct_change':
        return 'pct0'
    if field == 'multiple':
        return 'x1'
    if unit == 'pct':
        return 'pts1' if field in ('value', 'size', 'gap') and fact['kind'] in ('change', 'extreme') and (fact['kind'] == 'change' or field == 'gap') else 'pct1'
    if unit == 'bp':
        return 'bp'
    if unit == 'usd':
        v = abs(value)
        return 'usdT1' if v >= 1e12 else ('usdB1' if v >= 1e9 else ('usdM0' if v >= 1e6 else 'usd2'))
    return {'usd_per_share': 'usd0', 'x': 'x1', 'index': 'num0', 'count': 'count', 'years': 'num1', 'ratio': 'x2'}.get(unit, 'num1')


def _title_number(fact, field, form, value, signed):
    unit = fact.get('unit')
    if field == 'pct_change':
        allowed = _UNIT_FORMS['pct']
    elif field == 'multiple':
        allowed = _UNIT_FORMS['x']
    elif unit == 'pct' and (fact['kind'] == 'change' and field in ('value', 'size', 'gap') or field == 'gap'):
        allowed = _UNIT_FORMS['pct_delta']
    else:
        allowed = _UNIT_FORMS.get(unit, ('num0', 'num1'))
    form = form or _default_form(fact, field, value)
    if form not in allowed:
        return None, f'"{form}" is not a form for this figure; use one of {", ".join(allowed)}'
    scale, pattern = TITLE_FORMS[form]
    if unit == 'bp' and form.startswith('pts'):
        scale = 0.01
    if unit == 'bp' and form == 'bp':
        scale = 1
    shown = value * scale
    text = pattern.format(abs(shown) if (signed is False or shown == 0) else shown)
    digits = re.sub(r'[^0-9]', '', text)
    if form.startswith('pts') and re.match(r'^-?1(\.0+)? points$', text.lstrip('+-')):
        text = text.replace('points', 'point')
    if signed is True and shown > 0 and not set(digits) <= {'0'}:
        text = '+' + text
    if signed is True and shown < 0 and not text.startswith('-'):
        text = '-' + text
    return text, None


def _norm_name(text):
    return re.sub(r"\s+", ' ', str(text).strip().lower().replace('’', "'"))


class _Lexicon:
    """The names a title can use for an exhibit: entities, periods and metric nouns, each to what it names."""

    def __init__(self, facts, names, subject):
        self.subject = subject
        entities, periods = {}, {}
        for fact in facts:
            for key in ('entity', 'runner_up'):
                if fact.get(key) and fact['kind'] not in ('term',):
                    target = periods if fact['kind'] == 'extreme' and fact.get('among') in ('years', 'fiscal year ends', 'months',
                                                                                            'two-year windows', 'cells') else entities
                    target.setdefault(_norm_name(fact[key]), {fact[key]})
            for key in ('period', 'from', 'to', 'since'):
                if fact.get(key):
                    periods.setdefault(_norm_name(fact[key]), {fact[key]})
        for name in names or ():
            entities.setdefault(_norm_name(name), {name})
        if subject:
            entities.setdefault(_norm_name(subject), {subject})
        for canon, aliases in SCENARIO_ALIASES.items():
            if any(fact.get('entity') == canon for fact in facts):
                for alias in aliases:
                    entities.setdefault(alias, {canon})
        for key, values in list(entities.items()):
            words = key.split()
            first = words[0].rstrip("',.") if words else ''
            if len(words) > 1 and len(first) >= 5 and first.isalpha() and first not in entities and first not in _COMMON:
                entities.setdefault(first, set()).update(values)
        all_names = [str(fact.get(key)) for fact in facts for key in ('entity', 'runner_up', 'period', 'from', 'to', 'since') if fact.get(key)]
        for key, values in list(periods.items()):
            head = key.split(',')[0].strip()
            if head != key and len(head) > 6 and not re.search(r'\d', head):
                periods.setdefault(head, set()).update(values)
        if any('standard method' in _norm_name(n) for n in all_names):
            entities.setdefault('standard method', set()).update(n for n in all_names if 'standard method' in _norm_name(n))
        if any(_norm_name(n).startswith('median rates') for n in all_names):
            periods.setdefault('median rates', set()).update(n for n in all_names if 'median rates' in _norm_name(n))
        self.entities, self.periods = entities, periods
        metrics = {}
        for canon, words in METRIC_NOUNS.items():
            for word in words:
                metrics.setdefault(word, {canon})
        for fact in facts:
            key = _norm_name(fact.get('metric') or '')
            if key and fact['kind'] != 'term' and key not in metrics:
                metrics[key] = set(self.carried(fact)[0]) - {'growth'} if fact['kind'] == 'change' and 'growth' not in key else set(self.carried(fact)[0])
        self.metrics = metrics
        keys = [(k, 'entity') for k in entities] + [(k, 'period') for k in periods] + [(k, 'metric') for k in metrics]
        keys.sort(key=lambda item: -len(item[0]))
        self.pattern = [(re.compile(r"(?<![\w&])" + re.escape(k).replace(r'\ ', r'\s+') + r"(?:'s|')?(?![\w&])", re.I), k, kind)
                        for k, kind in keys]

    @staticmethod
    def carried(fact):
        """(direct, implied): the metric nouns a fact's figure is about."""
        text = _norm_name(fact.get('metric') or '')
        direct = {canon for canon, words in METRIC_NOUNS.items() for w in words if re.search(r'(?<![\w&])' + re.escape(w) + r'(?![\w&])', text)}
        if fact['kind'] == 'change':
            direct |= {'growth'}
        implied = set()
        for key, extra in _IMPLIED:
            if key in text:
                implied |= set(extra)
        return direct, implied - direct

    def mentions(self, text):
        """[(start, end, kind, names)] of the longest names in free text."""
        found, taken = [], []
        for pattern, key, kind in self.pattern:
            for m in pattern.finditer(text):
                if any(m.start() < b and a < m.end() for a, b in taken):
                    continue
                taken.append((m.start(), m.end()))
                names = (self.entities if kind == 'entity' else self.periods if kind == 'period' else self.metrics)[key]
                found.append((m.start(), m.end(), kind, set(names), m.group(0)))
        return sorted(found)


def _parse(template):
    """Items: ('text', s), ('ph', id, field, form, raw), ('word', word, [ids], raw)."""
    items, pos = [], 0
    for m in _TOKEN.finditer(template):
        if m.start() > pos:
            items.append(('text', template[pos:m.start()]))
        if m.group(1) is not None:
            body = m.group(1).strip()
            ref, _, form = body.partition(':')
            fid, _, field = ref.partition('.')
            items.append(('ph', fid.strip(), field.strip() or None, form.strip() or None, m.group(0)))
        else:
            word, _, ids = m.group(2).partition(':')
            items.append(('word', word.strip(), [i.strip() for i in ids.split(',') if i.strip()], m.group(0)))
        pos = m.end()
    if pos < len(template):
        items.append(('text', template[pos:]))
    return items


def _entity_kind(name, subject):
    if name is None:
        return 'none'
    if name == subject:
        return 'company'
    if name in _SCENARIOS:
        return 'scenario'
    text = str(name).lower()
    if any(w in text for w in ('method', 'after the forecast', 'return', 'the price,', 'rates')):
        return 'method'
    return 'named'


def _attributes(fact, runner=False):
    keys = ('entity', 'period', 'from', 'to', 'since') if fact['kind'] != 'extreme' else ('entity', 'from', 'to')
    out = {fact.get(k) for k in keys if fact.get(k)}
    if fact['kind'] == 'extreme' and runner:
        out = {fact.get('runner_up')}
    # A company figure from one scenario's forecast belongs to that scenario too.
    basis = str(fact.get('basis') or '').lower()
    for name in _SCENARIOS:
        if f'{name.lower()} case' in basis:
            out.add(name)
    return out


def bind_title(exhibit, template):
    """Bind a takeaway title template to an exhibit's facts (see ``TITLE_DOC``). Returns a ``Title``."""
    title = Title(template)
    if isinstance(exhibit, Exhibit):
        if not exhibit.available:
            title.problems.append(f'Exhibit {exhibit.key} is skipped: {exhibit.reason}')
            return title
        facts, names, subject = exhibit.facts, getattr(exhibit, 'names', ()), getattr(exhibit, 'subject', None)
    elif isinstance(exhibit, dict):
        if exhibit.get('status') != 'available':
            title.problems.append(f'Exhibit {exhibit.get("key")} is skipped: {exhibit.get("reason")}')
            return title
        facts, names, subject = exhibit['facts'], exhibit.get('names') or (), exhibit.get('subject')
    else:
        facts, names, subject = list(exhibit), (), None
    by_id = {f['id']: f for f in facts}
    lex = _Lexicon(facts, names, subject)
    items = _parse(template)
    bad = title.problems.append
    # Pass 1: free text, placeholders and words, each to a token with what it names and cites.
    tokens = []
    for item in items:
        if item[0] == 'text':
            text = item[1]
            if re.search(r'[{}\[\]]', text):
                bad(f'"{text.strip()}": an unclosed placeholder or claim word')
            cursor = 0
            for start, end, kind, found, raw in lex.mentions(text):
                tokens.append(('free', text[cursor:start]))
                tokens.append(('name', kind, found, raw))
                cursor = end
            tokens.append(('free', text[cursor:]))
            continue
        if item[0] == 'ph':
            _, fid, field, form, raw = item
            fact = by_id.get(fid)
            if fact is None:
                bad(f'{raw}: no fact "{fid}" in this exhibit')
                continue
            field = field or ('text' if fact['kind'] == 'term' else 'value')
            if field not in NUMBER_FIELDS + TEXT_FIELDS:
                bad(f'{raw}: "{field}" is not a field; use one of {", ".join(NUMBER_FIELDS + TEXT_FIELDS)}')
                continue
            tokens.append(('ph', fact, field, form, raw))
        else:
            _, word, ids, raw = item
            entry = VOCABULARY.get(word.lower())
            if entry is None:
                bad(f'{raw}: "{word}" is not in the claim vocabulary')
                continue
            cited = [by_id.get(i) for i in ids]
            if not ids or None in cited:
                missing = [i for i, f in zip(ids, cited) if f is None]
                bad(f'{raw}: ' + (f'no fact "{missing[0]}" in this exhibit' if missing else 'name the fact it is about, as [word:id]'))
                continue
            tokens.append(('word', word, entry, cited, raw))
    if title.problems:
        return title
    # Pass 2: free text holds no numbers and no claims.
    for index, token in enumerate(tokens):
        if token[0] != 'free':
            continue
        text = _EXEMPT.sub(' ', token[1])
        if re.search(r'\d', text):
            bad(f'"{token[1].strip()}": a number outside a placeholder; write it as {{fact}} or a term')
        if re.search(r'[%$]', text):
            bad(f'"{token[1].strip()}": a figure sign outside a placeholder')
        nxt0 = tokens[index + 1] if index + 1 < len(tokens) else None
        if re.search(r'[+\-\u2212(]\s*$', text) and nxt0 and nxt0[0] == 'ph' and nxt0[2] in NUMBER_FIELDS:
            bad(f'"{token[1].strip()}": a sign written beside a figure; the placeholder carries the sign')
        for m in _NUMBER_WORDS.finditer(text):
            bad(f'"{m.group(0)}": a number in words; write it as {{fact}} or a term')
        nxt = next((t for t in tokens[index + 1:] if not (t[0] == 'free' and not t[1].strip())), None)
        for m in _CLAIM_WORDS.finditer(text):
            word = m.group(0).lower()
            rest = text[m.end():]
            if word == 'since' and not rest.strip() and nxt and nxt[0] == 'ph' and nxt[2] in ('from', 'period', 'since', 'to'):
                continue
            if word in ('over', 'under') and not rest.strip() and nxt and nxt[0] == 'ph' and nxt[2] in TEXT_FIELDS:
                continue
            if word == 'over' and re.match(r'\s+the\s+(?:forecast|record|years|history)\b', rest, re.I):
                continue
            if word == 'under' and re.match(r'\s+the\s+(?:standard\s+)?method\b', rest, re.I):
                continue
            if word == 'each' and re.match(r'\s+(?:segment|company|scenario|path|method)\b', rest, re.I) is None:
                pass
            bad(f'"{m.group(0)}" makes a claim in free text; use the vocabulary, as [word:fact]')
        for m in re.finditer(r"\b([A-Z][\w&.'-]*)", text):
            word = m.group(1).rstrip("'s").rstrip("'").rstrip('.')
            if word.lower() in _COMMON or word.lower() in VOCABULARY or not word:
                continue
            bad(f'"{m.group(1)}" is a name the exhibit\'s facts do not hold')
    if title.problems:
        return title
    # Pass 3: clauses. Split the free text at clause breaks; a clause that cites no figure joins the next one.
    clauses, current = [], []
    for token in tokens:
        if token[0] == 'free':
            pieces = _SPLIT.split(token[1])
            for k, piece in enumerate(pieces):
                if k:
                    clauses.append(current)
                    current = []
                current.append(('free', piece))
        else:
            current.append(token)
    clauses.append(current)
    def cites(clause):
        return any(t[0] == 'word' or (t[0] == 'ph' and t[2] in NUMBER_FIELDS) for t in clause)
    merged, carry = [], []
    for clause in clauses:
        carry += clause
        if cites(carry):
            merged.append(carry)
            carry = []
    if carry:
        if merged:
            merged[-1] += carry
        else:
            merged.append(carry)
    # Pass 4: each clause (or each side of a comparison) names only what its facts are about.
    words_on = {}
    for clause in merged:
        for t in clause:
            if t[0] == 'word':
                for f in t[3]:
                    words_on.setdefault(f['id'], []).append(t[2])
    previous = {'names': set(), 'metric': set()}
    for clause in merged:
        compare = next((i for i, t in enumerate(clause) if t[0] == 'word' and t[2][0] == 'compare'), None)
        sides = [clause] if compare is None else [clause[:compare], clause[compare + 1:]]
        side_facts = []
        for s, side in enumerate(sides):
            cited = []
            for t in side:
                if t[0] == 'ph' and t[2] in NUMBER_FIELDS:
                    cited.append((t[1], False))
            if compare is not None:
                cmp_facts = clause[compare][3]
                if len(cmp_facts) != 2:
                    bad(f'{clause[compare][4]}: a comparison names two facts, as [word:a,b]')
                    continue
                cited.append((cmp_facts[s], False))
            for t in side:
                if t[0] == 'word' and t[2][0] != 'compare':
                    for f in t[3]:
                        if (f, False) not in cited and (f, True) not in cited:
                            cited.append((f, t[2][0] == 'runner_up'))
            side_facts.append(cited)
            named = {'names': [], 'metric': []}
            for pos, t in enumerate(side):
                if t[0] == 'name':
                    if t[1] == 'metric':
                        named['metric'].append((pos, t[2], t[3]))
                    else:
                        named['names'].append((set(t[2]), t[3].strip()))
                elif t[0] == 'ph' and t[2] in TEXT_FIELDS:
                    fact, field = t[1], t[2]
                    if fact['kind'] == 'term':
                        if fact.get('names'):
                            named['names'].append((set(fact['names']), fact.get('text')))
                    elif field in ('entity', 'runner_up', 'period', 'from', 'to', 'since') and fact.get(field):
                        named['names'].append(({fact.get(field)}, str(fact.get(field))))
            # Names that belong to none of the figures cited here.
            attrs = set()
            for f, runner in cited:
                attrs |= _attributes(f, runner)
                if f['kind'] in ('only', 'all', 'since'):
                    attrs |= {f.get('entity')}
            subject_ok = all(_entity_kind(f.get('entity'), subject) in ('company', 'scenario', 'method', 'none') or
                             (f['kind'] == 'extreme' and f.get('entity') == subject) for f, _ in cited)
            for group, raw in named['names']:
                if not cited or group & attrs or (subject in group and subject_ok):
                    continue
                owners = ', '.join(sorted(str(a) for a in attrs if a)) or 'no named item or period'
                bad(f'"{raw}" is named beside figures of {owners}')
            own_metrics = [m for m in named['metric']]
            carried = [_Lexicon.carried(f) for f, _ in cited]
            direct = set().union(*[c[0] for c in carried]) if carried else set()
            implied = set().union(*[c[1] for c in carried]) if carried else set()
            if not own_metrics and s == 0 and previous['metric'] and cited and not any(previous['metric'] <= (c[0] | c[1]) for c in carried):
                bad(f'a clause that names no metric reads as {", ".join(sorted(previous["metric"]))}, from the clause before it, '
                    f'but cites {", ".join(sorted({f.get("metric") for f, _ in cited if f.get("metric")}))}')
            for pos, canon, raw in own_metrics:
                if cited and not any(canon <= (c[0] | c[1]) for c in carried):
                    what = ', '.join(sorted({f.get('metric') for f, _ in cited if f.get('metric')}))
                    bad(f'"{raw.strip()}" is named beside a figure of {what}')
            # The metric named just before a figure or a claim word must be that figure's own.
            last_metric = None
            for pos, t in enumerate(side):
                if t[0] == 'name' and t[1] == 'metric':
                    last_metric = t
                elif last_metric is not None and ((t[0] == 'ph' and t[2] in NUMBER_FIELDS) or (t[0] == 'word' and t[2][0] in ('direction', 'ratio', 'rank', 'runner_up'))):
                    targets = [t[1]] if t[0] == 'ph' else t[3][:1]
                    for f in targets:
                        d, _ = _Lexicon.carried(f)
                        if not last_metric[2] <= d:
                            bad(f'"{last_metric[3].strip()}" comes just before a figure of {f.get("metric")}')
            # Which figure it is: a fact that has siblings must be told apart by name.
            own = set().union(*[g for g, _ in named['names']]) if named['names'] else set()
            ent_named = per_named = own or (previous['names'] if s == 0 else set())
            for f, runner in cited:
                if f['kind'] in ('extreme',):
                    who = f.get('runner_up') if runner else f.get('entity')
                    if who not in ent_named and who not in per_named:
                        bad(f'the {"runner-up" if runner else "leader"} of {f.get("metric")} is {who}; name it, as {{{f["id"]}.{"runner_up" if runner else "entity"}}}')
                    continue
                if f['kind'] in ('term', 'only', 'all', 'since'):
                    continue
                sibs = [g for g in facts if g is not f and g['kind'] == f['kind'] and g.get('metric') == f.get('metric') and g.get('unit') == f.get('unit')]
                if f.get('entity') and any(g.get('entity') != f.get('entity') for g in sibs):
                    if f['entity'] not in ent_named and not (f['entity'] == subject and not ent_named and _entity_kind(f['entity'], subject) == 'company' and
                                                               all(_entity_kind(g.get('entity'), subject) not in ('named',) for g in sibs if g.get('entity') != f['entity'])):
                        bad(f'which figure: {f.get("metric")} is given for several {"cases" if f["entity"] in _SCENARIOS else "items"}; name {f["entity"]}')
                same = [g for g in sibs if g.get('entity') == f.get('entity')]
                for key in (('period',) if f['kind'] == 'level' else ('from', 'to')):
                    if f.get(key) and any(g.get(key) != f.get(key) for g in same) and f[key] not in per_named:
                        bad(f'which figure: {f.get("metric")} is given for several periods; name {f[key]}')
            if s == 0:
                previous = {'names': own or previous['names'],
                            'metric': set().union(*[c for _, c, _ in named['metric']]) or previous['metric']}
    if title.problems:
        return title
    # Pass 5: every claim word against its fact, and render.
    signed_off = {fid for fid, kinds in words_on.items() if any(k[0] in ('direction',) for k in kinds)}
    for clause in merged:
        for t in clause:
            if t[0] == 'word':
                problem = _word_problem(t[1], t[2], t[3], clause)
                if problem:
                    bad(f'{t[4]}: {problem}')
    for t in tokens:
        if True:
            if t[0] == 'free':
                title.parts.append(t[1])
            elif t[0] == 'name':
                title.parts.append(t[3])
            elif t[0] == 'word':
                title.parts.append(t[1])
                for f in t[3]:
                    if f['id'] not in title.facts:
                        title.facts.append(f['id'])
            else:
                fact, field, form, raw = t[1], t[2], t[3], t[4]
                if fact['id'] not in title.facts:
                    title.facts.append(fact['id'])
                if field in TEXT_FIELDS:
                    value = fact.get(field)
                    if value is None:
                        bad(f'{raw}: this fact has no {field}')
                        continue
                    text = str(value)
                    if field != 'text' and (value in _SCENARIOS or _entity_kind(value, subject) == 'method' or field in ('period', 'from', 'to', 'since')):
                        text = text if re.match(r'(FY)?\d', text) or text.split(' ')[0] in MONTHS else text[:1].lower() + text[1:]
                    title.parts.append(text)
                    continue
                if fact['kind'] in ('term', 'only', 'all'):
                    bad(f'{raw}: this fact has no figure; use {{{fact["id"]}.{"text" if fact["kind"] == "term" else "entity"}}}')
                    continue
                value = fact.get(field) if field != 'size' else fact.get('value')
                if value is None:
                    bad(f'{raw}: this fact has no {field}')
                    continue
                directional = fact['kind'] == 'change' or (fact['kind'] == 'level' and _SIGNED_LEVEL.search(str(fact.get('metric'))))
                if field == 'size':
                    if fact['id'] not in signed_off:
                        bad(f'{raw}: a size without its sign needs a direction word on {fact["id"]}, as [rose:{fact["id"]}]')
                        continue
                    signed = False
                elif field in ('value', 'gap') and directional:
                    signed = False if fact['id'] in signed_off else (True if fact['kind'] == 'change' else None)
                else:
                    signed = None
                text, problem = _title_number(fact, field, form, float(value), signed)
                if problem:
                    bad(f'{raw}: {problem}')
                    continue
                if signed is False and fact['id'] in signed_off and set(re.sub(r'[^0-9]', '', text)) <= {'0'}:
                    bad(f'{raw}: the change rounds to zero at this precision, so no direction can be claimed')
                    continue
                title.parts.append(text)
    return title


def _close(a, b, tol=0.05):
    return abs(a - b) <= tol * abs(b)


def _word_problem(word, entry, cited, clause):
    """Why a claim word is not supported by its fact(s), or None."""
    kind, arg = entry
    f = cited[0]
    if kind == 'direction':
        if len(cited) != 1:
            return 'a direction word is about one fact'
        if f['kind'] == 'change':
            direction = f['direction']
            if arg == 'flat':
                return None if abs(float(f['value'])) < (0.0005 if f.get('unit') == 'pct' else 0.005 * max(abs(float(f['start'])), 1e-12)) else f'{f["metric"]} moved'
        elif f['kind'] == 'level' and _SIGNED_LEVEL.search(str(f.get('metric'))):
            v = float(f['value'])
            direction = 'up' if v > 0 else ('down' if v < 0 else 'flat')
        else:
            return f'{f["id"]} is a level, not a change; a direction word needs a change or a growth figure'
        if arg == 'flat':
            return None if direction == 'flat' else f'{f["metric"]} moved'
        if direction != arg:
            return f'{f.get("metric")} {"rose" if direction == "up" else "fell" if direction == "down" else "did not move"}' + \
                   (f' from {f.get("from")} to {f.get("to")}' if f.get('from') else '')
        return None
    if kind == 'compare':
        if len(cited) != 2:
            return 'a comparison names two facts, as [word:a,b]'
        a, b = cited
        if a.get('unit') != b.get('unit'):
            return f'{a["id"]} and {b["id"]} are in different units'
        x, y = float(a['value']), float(b['value'])
        ok = {'>': x > y, '<': x < y, '>=': x >= y, '<=': x <= y,
              '=': abs(x - y) <= (0.001 if a.get('unit') == 'pct' else 0.05 if a.get('unit') == 'x' else 0.01 * max(abs(x), abs(y)))}[arg]
        return None if ok else f'{a.get("entity") or a["id"]} ({a.get("metric")}) is not {word} {b.get("entity") or b["id"]}'
    if len(cited) != 1:
        return f'"{word}" is about one fact'
    if kind == 'ratio':
        op, target = arg
        if f['kind'] == 'change':
            ratio_value = f.get('multiple')
        elif f['kind'] == 'level' and f.get('unit') in ('x', 'pct', 'ratio'):
            ratio_value = f.get('value')
        else:
            ratio_value = None
        if ratio_value is None:
            return f'{f["id"]} holds no ratio of one figure to another'
        r = float(ratio_value)
        ok = _close(r, target) if op == '~' else (r > target if op == '>' else r < target)
        return None if ok else f'the ratio is {r:.2f}, not {word}'
    if kind in ('rank', 'runner_up'):
        if f['kind'] != 'extreme':
            return f'{f["id"]} is not a ranking'
        if f['which'] != arg:
            return f'{f["id"]} ranks the {f["which"]}, not the {arg}'
        if f.get('missing'):
            return f'the record has no figure for {f["missing"]}, so the rank is not established over the record'
        if not kind == 'runner_up' and f.get('gap') is not None and float(f['gap']) == 0:
            return f'{f["entity"]} ties with {f["runner_up"]}'
        return None
    if kind == 'since':
        if f['kind'] != 'since' or f.get('which') != arg:
            return f'{f["id"]} is not a "{word}" fact'
        if not any(t[0] == 'ph' and t[1] is f and t[2] == 'since' for t in clause):
            return f'say since when, as {{{f["id"]}.since}}'
        return None
    if kind == 'only':
        if f['kind'] != 'only':
            return f'{f["id"]} does not establish that only one item qualifies'
        if not any(t[0] == 'ph' and t[1] is f and t[2] == 'predicate' for t in clause):
            return f'say what only it does, as {{{f["id"]}.predicate}}'
        return None
    if kind == 'all':
        if f['kind'] != 'all':
            return f'{f["id"]} does not establish a claim about every year'
        if f.get('claim') != arg:
            return f'the record shows "{f.get("claim")}", not "{arg}"'
        return None
    return 'unknown claim word'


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
        elif item in ('peers', 'peers_latest', 'peers_history', 'peers_both'):
            # 'peers': the latest fiscal year and prices; 'peers_latest': the latest year only;
            # 'peers_history': the annual reports over the span shown; 'peers_both': both, no prices.
            day = (inp.records.get('peers') or {}).get('valuation_date')
            span = "each company's annual reports for its last fifteen fiscal years" if item in ('peers_history', 'peers_both') else None
            latest = "each company's annual report for its latest fiscal year"
            text = {'peers': latest, 'peers_latest': latest, 'peers_history': span, 'peers_both': span}[item] + ', as reported to the SEC'
            if item == 'peers' and day:
                text += f'; prices at the {long_date(day)} close from Yahoo Finance'
            phrases.append(text)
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
    universe = _names_universe(inputs, context, records)
    for record in records:
        if record.available:
            record.names, record.subject = universe, inputs.name
            record.facts += _terms(inputs, context, record)
    for spec in inputs.evidence:
        record, problems = evidence_exhibit(spec, inputs)
        record.group = 'evidence'
        if record.available:
            record.names, record.subject = universe, inputs.name
        records.append(record)
    return Catalog(inputs, records, context)


_WORD_NUMBERS = {1: 'one', 2: 'two', 3: 'three', 4: 'four', 5: 'five', 6: 'six', 7: 'seven', 8: 'eight', 9: 'nine', 10: 'ten',
                 11: 'eleven', 12: 'twelve', 13: 'thirteen', 14: 'fourteen', 15: 'fifteen'}


def _names_universe(inp, ctx, records):
    """Every company, segment and scenario name the catalog uses, so a title cannot name one beside another's figure."""
    names = {inp.name}
    for c in (inp.records.get('peers') or {}).get('companies') or []:
        names.add(inp.peer_name(c['ticker']))
    for s in ctx.segments or []:
        names.add(s['label'])
    for record in records:
        for fact in record.facts if record.available else ():
            if fact.get('entity') and fact['kind'] in ('level', 'change'):
                names.add(fact['entity'])
    return sorted(n for n in names if n)


def _terms(inp, ctx, record):
    """The defined terms a title may use in this exhibit: fiscal years, the methods and rate sets, windows in words."""
    out, held = [], set()
    strings = [str(f.get(k)) for f in record.facts for k in ('entity', 'runner_up', 'period', 'from', 'to', 'since') if f.get(k)]
    def add(fid, text, names):
        if fid not in held and fid not in {f['id'] for f in record.facts}:
            held.add(fid)
            out.append(term(fid, text, names))
    if inp.base_fy:
        for fid, label in (('base_year', inp.fy(inp.base_fy)), ('first_forecast_year', inp.forecast_fy(1)),
                           ('last_forecast_year', inp.forecast_fy(inp.horizon) if inp.horizon else None)):
            if label and label in strings:
                add(fid, label, [label])
    low = lambda s: s.lower()
    for fid, text, test in (('standard_method', 'standard method', lambda s: 'standard method' in low(s) or s == ctx.standard_label),
                            ('return15', '15% return', lambda s: low(s).startswith('15%') or ' 15%' in low(s) or 'earns 15%' in low(s)),
                            ('return25', '25% return', lambda s: low(s).startswith('25%') or ' 25%' in low(s))):
        names = sorted({s for s in strings if test(s)})
        if names:
            add(fid, text, names)
    for key, rates in ctx.rates.items():
        names = sorted({s for s in strings if rates['label'].lower() in s.lower()})
        if names:
            add(f'rates_{key}', rates['label'][:1].lower() + rates['label'][1:] if rates['label'].split(' ')[0] not in MONTHS else rates['label'], names)
    for s in strings:
        m = re.match(r'^(\d+) (?:fiscal )?years earlier$', s)
        if m and int(m.group(1)) in _WORD_NUMBERS:
            add(f'years_{m.group(1)}', f'{_WORD_NUMBERS[int(m.group(1))]} years', [s])
    if record.key == 'cost_per_100':
        add('per_100', '$100', [])
    return out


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
    if fact['kind'] == 'term':
        return f'term {{{fact["id"]}}}: {fact["text"]}'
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
             f'its history and its peers: {len(av)} available and {len(sk)} skipped. Titles here name each exhibit; the writer supplies '
             f'the takeaway title bound to the facts listed under each exhibit (each with its id).', '']
    for group, heading in GROUPS:
        members = [r for r in av if getattr(r, 'group', '') == group]
        if not members:
            continue
        lines += [f'## {heading}', '']
        for r in members:
            body = f'[[table:{r.key}]]' if r.primitive == 'table' else f'[[chart:{r.key}]]'
            lines += [f'**Exhibit {{{r.key}}}. {r.name}**', '', f'*{r.subtitle or r.name}*', '', body, '', r.source, '']
            shown = [f for f in r.facts if f['kind'] not in ('only', 'term')][:max_facts] + [f for f in r.facts if f['kind'] in ('only', 'term')]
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
