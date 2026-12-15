"""The generic exhibits: one builder per exhibit, each computing from the run, the history and the peers.

Builders take (inputs, context) and return an ``exhibits.Exhibit`` or raise ``exhibits.Skip``
with the reason. ``BUILDERS`` lists them in report order; ``exhibits.catalog`` runs them.
Every number is a traced value (``exhibits.T``), so the record can be checked against the
records it came from. Percentages are stored as fractions and drawn in percent; amounts
are in dollars and drawn in billions. Every fact carries its claim frame (``exhibits.FRAME``),
set here from the records: the line in prose, whose it is, the time phrase and the version
of the method (``case_conditions``), so that ``exhibits.compose_title`` can write a title
about it without a word from the writer. A table row whose cells are placed in more than
one step is built with ``table_row`` (cells by column name), so a cell cannot land under
another column.
"""
from __future__ import annotations

import datetime
import math
import re

from . import exhibits as ex
from . import report_charts as rc
from .exhibits import (MONTHS, NA, NM, SCENARIO_NAMES, Cases, Exhibit, ExhibitError, F, Skip, T, Txt, cagr, change, compoundable, crossing,
                       digits, extreme, lift, level, long_date, month_label, only, param, rank, scaled, series_facts, source_line, table_row,
                       tavg, tmax, tmedian, tmin)

BUILDERS = []
SCENARIOS = ('bear', 'base', 'bull')
SMALL_SEGMENT = 0.02     # a segment under 2% of segment sales, or with a margin beyond +/-100%, stays out of the margin charts
NOISE_BAND = 0.005       # signposts: paths closer than half a point of operating margin cannot be told apart in a year's results


BASIS_JUMP = 0.25   # a segment line that moves by more than a quarter at a change of basis is not told across it
SEGMENT_REVENUE_TOLERANCE = 0.05   # the segments' revenue may differ from consolidated revenue by eliminations and the like, not by a segment


def segment_sales(inp, ctx):
    """(the total of every segment that reports revenue in the base year, the names of those without operating income).

    A share of segment sales is of that whole, never of the segments that happen to report income; the total is checked
    against consolidated revenue, so a segment missing from the note is a skip, not a larger share for the others."""
    segments = ctx.segments or []
    total = sum(seg_value(inp, 'revenue', s['key'], inp.base_fy) for s in segments)
    revenue = inp.h('revenue', inp.base_fy)
    if revenue is None or float(revenue) <= 0 or abs(float(total) / float(revenue) - 1) > SEGMENT_REVENUE_TOLERANCE:
        raise Skip("the segments' revenue does not reconcile to consolidated revenue, so no segment's share of sales can be stated")
    return total, [s['label'] for s in segments if not s['income']]


def no_income_note(names):
    return (f'{", ".join(names)} reports no segment operating income, so {"it is" if len(names) == 1 else "they are"} left out of the shares of '
            f'operating profit and the margins; shares of sales are of every segment that reports revenue')


def prints(rows, symbol=NM):
    """True when a cell of the table prints ``symbol``: a legend defines only the symbols the exhibit prints."""
    return any(cell == symbol for row in rows for cell in row if isinstance(cell, str))


def segments_left_out_note(names):
    return f'{", ".join(names)} left out of the chart: under 2% of segment sales, or a margin beyond plus or minus 100%'
METHODS = (('standard', None), ('return15', 0.15), ('return25', 0.25))


def builder(key, name, group):
    def wrap(function):
        BUILDERS.append((key, name, group, function))
        return function
    return wrap


def lc(label):
    """A label inside a sentence: 'Median rates' becomes 'median rates'; month names keep their capital."""
    first = label.split(' ', 1)[0]
    return label if first in MONTHS else label[:1].lower() + label[1:]


def pc(x):
    """A fraction in percent for a chart, scaled in decimal so a label rounds as its table cell does."""
    return None if x is None else scaled(x, 100)


def b(x):
    return None if x is None else scaled(x, 1e-9)


def pct_text(x, places=None):
    """A fraction as a percent in a phrase, by the one rounding rule: 0.15 is "15%", 0.0425 with places=2 "4.25%"."""
    if places is None:
        places = 0 if abs(float(x) * 100 - round(float(x) * 100)) < 1e-9 else 1
    return digits(x, places, 100, comma=False) + '%'


def need(value, reason):
    if value is None:
        raise Skip(reason)
    return value


def span(have):
    """(every fiscal year from the first to the last with a figure, the interior years without one)."""
    if not have:
        return [], []
    years = list(range(have[0], have[-1] + 1))
    present = set(have)
    return years, [y for y in years if y not in present]


def missing_phrase(inp, missing, line=None):
    """'; no figure for FY2014 to FY2020' for the subtitle, or ''. ``line`` names the one line that lacks them
    ('; no depreciation figure for FY2014 to FY2020'), where the exhibit has other lines that do not."""
    if not missing:
        return ''
    runs, start = [], missing[0]
    for a, c in zip(missing, missing[1:] + [None]):
        if c != a + 1:
            runs.append(inp.fy(start) if start == a else f'{inp.fy(start)} to {inp.fy(a)}')
            start = c
    return f'; no {line + " " if line else ""}figure for ' + ', '.join(runs)


def missing_by_line(inp, lines):
    """The subtitle's gap phrase for an exhibit of several lines: ``lines`` is [(line name, years it lacks)]. Lines that lack
    the same years are named together ("; no gross margin and operating margin figure for FY2019"), and where every line lacks
    the same years none is named ("; no figure for FY2019"): a line that has a figure is never said to lack it."""
    groups = {}
    for name, years in lines:
        if years:
            groups.setdefault(tuple(years), []).append(name)
    if not groups:
        return ''
    if len(groups) == 1 and len(next(iter(groups.values()))) == len(lines):
        return missing_phrase(inp, list(next(iter(groups))))
    out = ''
    for years, names in groups.items():
        out += missing_phrase(inp, list(years), ', '.join(names[:-1]) + (' and ' if len(names) > 1 else '') + names[-1])
    return out


def lc_label(label):
    """A label inside a sentence ('Median rates, last ten years' to 'median rates, last ten years')."""
    return lc(label)


def ratio(a, c):
    if a is None or c is None or float(c) == 0:
        return None
    return a / c


# ---------------------------------------------------------------- claim frames: the phrases the title composer uses
PRESENT = {'tense': 'present'}
SCENARIO_PHRASE = {'bear': 'in the pessimistic case', 'base': 'in the base case', 'bull': 'in the optimistic case'}
LATEST = {'at': 'latest fiscal year', 'when': 'in its latest fiscal year'}


def over_years(years):
    """The time phrase for a change over a peer's window: 'over the 10 fiscal years to its latest fiscal year'."""
    return f'over the {years} fiscal years to its latest fiscal year'


def held_before(inp, value):
    """[(label, value)] for the fiscal years held before the fifteen shown, to check a record against (rule 10)."""
    out = []
    for y in inp.years_before:
        try:
            v = value(y)
        except (TypeError, ZeroDivisionError):
            v = None
        if v is not None:
            out.append((inp.fy(y), v))
    return out


def method_phrase(ctx, method):
    if method is None:
        return 'on the standard method' if ctx.standard_rule == 'terminal_rate' else "with the forecast's own return on new capital"
    return f'with new capital earning {pct_text(method)} after the forecast'


CAP_PHRASE = 'with stated terminal growth capped at the risk-free rate'


def rates_phrase(ctx, key):
    rates = ctx.rates[key]
    # A stated terminal growth above the risk-free rate of these rates is capped at it, as the valuation's own rate rows cap it.
    cap = ' ' + CAP_PHRASE if key != 'plan' and ctx.cases is not None and ctx.cases.capped(rates['rf']) else ''
    if key == 'median':
        return ('at the median rates of the last ten years' if rates['label'].endswith('ten years') else f'at the median rates of the {rates["label"].split("last ")[-1]}') + cap
    return f'at {rates["label"]}' + cap


def case_conditions(ctx, method=None, rates='plan', scenario=None):
    """The version of the method a case value is on, in words: scenario, return on new capital, rates."""
    out = [SCENARIO_PHRASE[scenario]] if scenario else []
    return out + [method_phrase(ctx, method), rates_phrase(ctx, rates)]


def span_label(inp, years):
    return (inp.fy(years[0]), inp.fy(years[-1]))


# ---------------------------------------------------------------- shared context
class Context:
    """What several builders share: segments, peers, the recalculated cases and the rate sets."""

    def __init__(self, inp, cases=True):
        self.inp = inp
        self.segments, self.segment_reason = _segments(inp)
        self.cases, self.case_reason = None, None
        if not cases:
            self.case_reason = 'recalculated cases were not requested'
        elif inp.a is None:
            self.case_reason = 'assumptions.json is needed to recalculate cases'
        else:
            try:
                self.cases = Cases(inp.records['assumptions'], inp.records['valuation'])
            except (ExhibitError, ValueError, KeyError) as error:
                self.case_reason = f'the saved plan could not be recalculated: {error}'
        self.rates = _rate_sets(inp, self)
        self.standard = inp.v.num('scenarios', 'base', 'per_share_value')
        rule = (inp.records.get('assumptions') or {}).get('scenarios', {}).get('base', {}).get('terminal_roic_basis')
        self.standard_rule = rule
        self.standard_label = ('Return on new capital equals the cost of capital (standard method)' if rule == 'terminal_rate'
                               else "The forecast's own return on new capital")

    def need_cases(self):
        if self.cases is None:
            raise Skip(self.case_reason)
        return self.cases

    def spec(self, method=None, rates='plan', scenario='base', **extra):
        spec = {'scenario': scenario}
        if method is not None:
            spec['terminal_roic'] = param(lift(method))
        if rates != 'plan':
            spec['rates'] = self.rates[rates]['spec']
        spec.update({k: v for k, v in extra.items() if v is not None})
        return spec

    def value(self, method=None, rates='plan', scenario='base', **extra):
        cases = self.need_cases()
        if method is None and rates == 'plan' and not extra:
            return self.inp.v.num('scenarios', scenario, 'per_share_value')
        return cases.value(self.spec(method, rates, scenario, **extra))

    def rate_keys(self):
        return [key for key in ('plan', 'median', 'month') if key in self.rates]


def _rate_sets(inp, ctx):
    """Today's rates, the medians of the ten-year history, and the month that gives the highest value."""
    sets = {}
    plan_rf = inp.a.num('discount_rate', 'risk_free_rate', 'value') if inp.a else None
    observed = (inp.a.raw('discount_rate', 'equity_risk_premium', 'observed_at') if inp.a else None) or inp.v.raw('valuation_date')
    sets['plan'] = {'label': f'{month_label(observed)} rates' if observed else 'Model rates', 'spec': None, 'short': 'plan'}
    months = inp.a.raw('rate_history', 'months') if inp.a else None
    if plan_rf is None or not months or ctx.cases is None or ctx.cases.rate_spec is None:
        return sets
    rf = [inp.a.num('rate_history', 'months', i, 1) for i in range(len(months))]
    erp = [inp.a.num('rate_history', 'months', i, 2) for i in range(len(months))]
    med_rf, med_erp = inp.a.column(['rate_history', 'months'], 1, 'median'), inp.a.column(['rate_history', 'months'], 2, 'median')
    sets['median'] = {'label': 'Median rates, last ten years' if len(months) >= 110 else f'Median rates, last {len(months)} months',
                      'spec': {'risk_free_rate': param(med_rf), 'equity_risk_premium': param(med_erp), 'basis': 'median'},
                      'short': 'median', 'rf': med_rf, 'erp': med_erp}
    rows = inp.v.raw('convention_panel', 'rows') or []
    high = next((row for row in rows if row.get('name') == 'rate_history_highest' and row.get('observed_at')), None)
    if high:
        index = next((i for i, m in enumerate(months) if m[0] == high['observed_at']), None)
        if index is not None:
            sets['month'] = {'label': f'{month_label(months[index][0])} rates', 'month': months[index][0],
                             'spec': {'risk_free_rate': param(rf[index]), 'equity_risk_premium': param(erp[index]),
                                      'basis': 'month:' + months[index][0]},
                             'short': month_label(months[index][0]), 'rf': rf[index], 'erp': erp[index]}
    return sets


def _segments(inp):
    history = inp.records.get('history') or {}
    seg = history.get('segments')
    if not seg:
        return None, 'the history holds no segment note'
    lines = seg.get('lines') or {}
    revenue, income = lines.get('revenue'), lines.get('operating_income')
    if not revenue or not inp.base_fy:
        return None, 'the segment note reports no segment revenue'
    year = str(inp.base_fy)
    roles = seg.get('members') or {}
    out = []
    for key, member in (revenue.get('members') or {}).items():
        if year not in (member.get('values') or {}) or roles.get(key, {}).get('role', 'segment') != 'segment':
            continue
        from .evidence_tables import filing_spelling
        label = filing_spelling(member.get('label') or key, inp.text)
        if label == 'All Other Segments':
            # The XBRL name of the catch-all segment; the plan's own component names it as the filing does ("Other Bets").
            named = [c['name'] for c in ((inp.records['valuation'].get('operating_forecasts') or {}).get('components') or []) if c['name'].startswith('other_')]
            if named:
                label = ' '.join(w.capitalize() for w in named[0].split('_and_')[0].split('_'))
        has_income = year in ((income or {}).get('members', {}).get(key, {}).get('values') or {})
        out.append({'key': key, 'label': label, 'income': has_income})
    if len(out) < 2:
        return None, 'fewer than two segments are reported for the base year'
    out.sort(key=lambda s: -float(inp.hd.raw('segments', 'lines', 'revenue', 'members', s['key'], 'values', year)))
    return out, None


def seg_value(inp, line, key, year):
    return inp.hd.num('segments', 'lines', line, 'members', key, 'values', str(year))


# ---------------------------------------------------------------- history: the business and its record
# Cost lines as nouns in a sentence.
LINE_NOUNS = {'Cost of revenue': 'cost of revenue', 'Research and development': 'research and development spending',
              'Selling, general and administrative': 'selling, general and administrative expenses', 'Other operating costs': 'other operating costs',
              'Operating expenses': 'operating expenses', 'Gross margin': 'gross margin'}


@builder('cost_per_100', 'Where $100 of revenue goes, for the company and each segment', 'history')
def cost_per_100(inp, ctx):
    y = inp.base_fy
    rev, oi = need(inp.h('revenue', y), 'revenue not reported for the base year'), need(inp.h('operating_income', y), 'operating income not reported')
    cor = inp.h('cost_of_revenue', y)
    if cor is None and inp.h('gross_profit', y) is not None:
        cor = rev - inp.h('gross_profit', y)
    need(cor, 'cost of revenue not reported')
    per = lambda x: scaled(x / rev, 100)
    opex = rev - cor - oi
    parts, labels = [('Cost of revenue', per(cor), 'light')], []
    rnd, sga = inp.h('research_and_development', y), inp.h('selling_general_administrative', y)
    if sga is None and inp.h('selling_and_marketing', y) is not None and inp.h('general_and_administrative', y) is not None:
        sga = inp.h('selling_and_marketing', y) + inp.h('general_and_administrative', y)
    listed = [(name, value) for name, value in (('Research and development', rnd), ('Selling, general and administrative', sga)) if value is not None]
    other = opex - sum(value for _, value in listed) if listed else None
    # With segment rows below, more than three parts would make every row tall; the expense lines stay in the data.
    detail = listed and float(other) >= -0.0005 * float(rev) and not (ctx.segments and len(listed) + (abs(float(other)) > 0.001 * float(rev)) > 1)
    if detail:
        for name, value in listed:
            parts.append((name, per(value), 'context'))
        if abs(float(other)) > 0.001 * float(rev):
            parts.append(('Other operating costs', per(other), 'pale'))
    else:
        parts.append(('Operating expenses', per(opex), 'context'))
    parts.append(('Operating profit', per(oi), 'subject'))
    fy = inp.fy(y)
    rows = [{'label': inp.name, 'parts': [{'name': n, 'value': v, 'role': r} for n, v, r in parts],
             'total': Txt('{} margin', F(oi / rev, 'pct1'))}]
    seg_columns = ['Segment operating margin', 'Share of segment sales', 'Share of segment profit']
    columns = [''] + [n for n, _, _ in parts] + seg_columns
    data_rows = [table_row(columns, dict({'': inp.name}, **{n: F(v / 100, 'pct1') for n, v, _ in parts}))]
    revenue_of = f"{inp.possessive()} revenue"
    basis = f'operating income over revenue, {fy}'
    facts = [level('operating profit per $100 of revenue', per(oi), 'usd', basis, inp.name, fy),
             level('operating margin', oi / rev, 'pct', basis, inp.name, fy)]
    for n, v, _ in parts[:-1]:
        facts += [level(n.lower() + ' per $100 of revenue', v, 'usd', f'{n.lower()} over revenue, {fy}', inp.name, fy, noun=f'{LINE_NOUNS[n]} per $100 of revenue'),
                  level(n.lower() + ' as a share of revenue', v / 100, 'pct', f'{n.lower()} over revenue, {fy}', inp.name, fy,
                        measure='share', part=LINE_NOUNS[n], of=revenue_of)]
    # A line the bars do not draw (research and development, selling and administrative cost, when they are not shown apart from the
    # other operating costs) is no fact of this exhibit: a title rests on what the chart shows.
    note = None
    segment_note = None
    try:
        total_rev, without = segment_sales(inp, ctx) if ctx.segments else (None, [])
    except Skip as reason:
        # The exhibit stands without its segment rows; it says why they are not there.
        total_rev, without, segment_note = None, [], f'No segment is shown: {str(reason)[0].lower() + str(reason)[1:]}'
    if total_rev is not None:
        segs = [seg for seg in ctx.segments if seg['income']]
        revs = [seg_value(inp, 'revenue', seg['key'], y) for seg in segs]
        incs = [seg_value(inp, 'operating_income', seg['key'], y) for seg in segs]
        total_inc = sum(incs)
        in_profit = sum(i for i in incs if float(i) >= 0)    # a share of profit is of the segments in profit, as in segment_shares
        profit_of = 'segment operating profit' if not without else 'segment operating profit of the segments that report it'
        margins, left_out = [], []
        for seg, r, i in zip(segs, revs, incs):
            m = i / r
            if abs(float(m)) > 1 or float(r) < SMALL_SEGMENT * float(total_rev):
                left_out.append(seg['label'])
                continue
            margins.append((seg['label'], m))
            # A segment's share of segment profit is a share only for a segment in profit, of a positive total.
            share_r, share_i = r / total_rev, (i / in_profit if float(in_profit) > 0 and float(i) >= 0 else None)
            row_parts = ([{'name': 'Costs', 'value': per_seg(r - i, r), 'role': 'light'}, {'name': 'Operating profit', 'value': per_seg(i, r), 'role': 'subject'}]
                         if float(i) >= 0 else [{'name': 'Costs', 'value': lift(100.0), 'role': 'light'}])
            rows.append({'label': seg['label'], 'parts': row_parts,
                         'total': Txt('{} margin; {} of sales, {} of profit', F(m, 'pct1'), F(share_r, 'pct0'), F(share_i, 'pct0')) if share_i is not None else Txt('{} margin; {} of sales', F(m, 'pct1'), F(share_r, 'pct0'))})
            data_rows.append(table_row(columns, {'': seg['label'], 'Segment operating margin': F(m, 'pct1'), 'Share of segment sales': F(share_r, 'pct0'),
                                                 'Share of segment profit': F(share_i, 'pct0') if share_i is not None else (NM if float(i) < 0 else NA)}))
            seg_basis = f'segment operating income over segment revenue, {fy}'
            facts += [level('operating margin', m, 'pct', seg_basis, seg['label'], fy, conditions=['before corporate costs']),
                      level('operating profit per $100 of sales', i / r * 100, 'usd', seg_basis, seg['label'], fy, conditions=['before corporate costs']),
                      level('share of segment sales', share_r, 'pct', f"of the segments' total revenue, {fy}", seg['label'], fy,
                            measure='share', part=seg['label'], of='segment sales')]
            if share_i is not None:
                facts.append(level('share of segment operating profit', share_i, 'pct', f"of the segments' total operating income, {fy}", seg['label'], fy,
                                   measure='share', part=seg['label'], of=profit_of))
        for which in ('highest', 'lowest'):
            facts.append(extreme('segment operating margin', margins, which, 'pct', fy, 'segments', at=fy, when=f'in {fy}',
                                 conditions=['before corporate costs']))
        if abs(float(total_inc) - float(oi)) > 0.02 * abs(float(oi)):
            note = ("Segment figures are each segment's own measure of operating profit, before corporate costs, eliminations "
                    "and other items the segment note reconciles")
        if left_out:
            note = ((note + '. ') if note else '') + segments_left_out_note(left_out)
        if without:
            note = ((note + '. ') if note else '') + no_income_note(without)
    elif segment_note:
        note = segment_note
    if len(rows) == 1:
        columns, data_rows = columns[:-3], [r[:-3] for r in data_rows]
    return Exhibit('cost_per_100', 'Where $100 of revenue goes', primitive='stacked_bars',
                   args={'rows': rows, 'spec': {'fmt': '${:,.1f}', 'x_max': 100.0, 'label_once': True,
                                                'label': f'Where each $100 of {inp.possessive()} {fy} revenue went'}},
                   data={'columns': columns, 'rows': data_rows},
                   subtitle=f'Each $100 of {fy} revenue' + (", and of each segment's sales; at right, each segment's share of sales and of segment operating profit" if len(rows) > 1 else ''),
                   source=source_line(inp, ['filings'] + (['segment_note'] if len(rows) > 1 else []), ['Historicals'], note, span=[y]),
                   sheets=['Historicals'], units='$ per $100 of revenue', facts=facts)


def per_seg(x, r):
    return scaled(x / r, 100)


@builder('segment_shares', "Each segment's share of sales and of operating profit", 'history')
def segment_shares(inp, ctx):
    segs = [s for s in need(ctx.segments, ctx.segment_reason) if s['income']]
    if len(segs) < 2:
        raise Skip('fewer than two segments report operating income')
    y = inp.base_fy
    revs = [seg_value(inp, 'revenue', s['key'], y) for s in segs]
    incs = [seg_value(inp, 'operating_income', s['key'], y) for s in segs]
    tr, without = segment_sales(inp, ctx)
    ti = sum(i for i in incs if float(i) >= 0)
    if float(ti) <= 0:
        raise Skip("the segments' operating income sums to a loss")
    # A share of profit is stated only for a segment in profit, of the total of the segments in profit; a loss-making
    # segment has no share of profit and is named in the note.
    losses = [s['label'] for s, i in zip(segs, incs) if float(i) < 0]
    profit_of = 'segment operating profit' if not without else 'segment operating profit of the segments that report it'
    sr, si = [r / tr for r in revs], [i / ti if float(i) >= 0 else None for i in incs]
    names = [s['label'] for s in segs]
    facts = []
    fy = inp.fy(y)
    for n, a, c in zip(names, sr, si):
        facts.append(level('share of sales', a, 'pct', f"of the segments' revenue, {fy}", n, fy, measure='share', part=n, of='segment sales'))
        if c is not None:
            facts.append(level('share of operating profit', c, 'pct', f"of the segments' operating income, {fy}", n, fy, measure='share', part=n, of=profit_of))
    profits = [(n, c) for n, c in zip(names, si) if c is not None]
    for which in ('highest', 'lowest'):
        facts += [extreme('share of operating profit', profits, which, 'pct', fy, 'segments', noun='share of segment operating profit', at=fy, when=f'in {fy}'),
                  extreme('share of sales', list(zip(names, sr)), which, 'pct', fy, 'segments', noun='share of segment sales', at=fy, when=f'in {fy}')]
    notes = [n for n in (no_income_note(without) if without else '',
                         (f'{", ".join(losses)} made a loss, so {"it has" if len(losses) == 1 else "they have"} no share of operating profit; the shares are of the '
                          'segments in profit') if losses else '') if n]
    return Exhibit('segment_shares', "Each segment's share of sales and of operating profit", primitive='column_chart',
                   args={'categories': names, 'series': [{'name': 'Share of sales', 'values': [pc(x) for x in sr], 'role': 'context'},
                                                          {'name': 'Share of segment operating profit', 'values': [pc(x) for x in si], 'role': 'subject'}],
                         'spec': {'fmt': 'pct0', 'labels': 'all', 'legend': True,
                                  'label': f"Each segment's share of {inp.possessive()} sales and of segment operating profit, {inp.fy(y)}"}},
                   data={'columns': ['Segment', 'Share of sales', 'Share of segment operating profit'],
                         'rows': [[n, F(a, 'pct0'), F(c, 'pct0') if c is not None else NM] for n, a, c in zip(names, sr, si)]},      # the table prints what the bars label
                   subtitle=f"Share of the segments' total revenue and operating profit, {inp.fy(y)}",
                   source=source_line(inp, ['segment_note'], ['Historicals'], '. '.join(notes) or None, span=[y]), sheets=['Historicals'], units='% of segment totals', facts=facts)


def _breaks_within(seg, years):
    """The changes of segment basis between two years of the exhibit, sorted: a change before its first year or after its last has
    no line to break and no change to caveat, so no text names it."""
    first, last = min(years), max(years)
    return sorted({tuple(item['between']) for item in seg.get('breaks') or []
                   if item.get('line') in ('revenue', 'operating_income') and item.get('kind') in ('restatement', 'reorganization', 'unverified')
                   and first <= item['between'][0] and item['between'][1] <= last})


@builder('segment_margins', 'Segment operating margins over time, with the changes of basis marked', 'history')
def segment_margins(inp, ctx):
    segs = [s for s in need(ctx.segments, ctx.segment_reason) if s['income']]
    if not segs:
        raise Skip('no segment reports operating income')
    years = inp.years
    seg = inp.records['history']['segments']
    breaks = _breaks_within(seg, years)
    cut_after = {a for a, _ in breaks}
    series, facts, annotations, table = [], [], [], []
    palette = ['subject', 'dark', 'context', 'light', 'contrast', 'muted']
    top = 0.0
    base_total = sum(float(seg_value(inp, 'revenue', s['key'], inp.base_fy) or 0) for s in segs)
    left_out = []
    for n, s in enumerate(segs[:6]):
        values = []
        for y in years:
            r, i = seg_value(inp, 'revenue', s['key'], y), seg_value(inp, 'operating_income', s['key'], y)
            values.append(i / r if r is not None and i is not None and float(r) > 0 else None)
        known = [(y, v) for y, v in zip(years, values) if v is not None]
        if len(known) < 3:
            continue
        share = float(seg_value(inp, 'revenue', s['key'], inp.base_fy) or 0) / base_total if base_total else 0
        if share < SMALL_SEGMENT or any(abs(float(v)) > 1 for _, v in known):
            left_out.append(s['label'])
            table.append([s['label']] + [F(v, 'pct1') if v is not None else NA for v in values])
            continue
        top = max(top, max(float(v) for _, v in known))
        pieces, current = [], []
        for y, v in zip(years, values):
            current.append(v)
            if y in cut_after:
                pieces.append(current)
                current = []
        pieces.append(current)
        offset = 0
        for k, piece in enumerate(pieces):
            full = [None] * offset + [pc(v) for v in piece] + [None] * (len(years) - offset - len(piece))
            offset += len(piece)
            if all(v is None for v in full):
                continue
            last = k == len(pieces) - 1
            series.append({'name': s['label'] if last else f'{s["label"]} (earlier basis {k + 1})', 'values': full,
                           'role': palette[n % len(palette)], 'width': 2.5 if n == 0 else 1.8, 'label': None if last else False})
        (y0, v0), (y1, v1) = known[0], known[-1]
        crossed = len([b for b in breaks if y0 <= b[0] < y1])
        # A change across changes of basis must say so: the sentence carries the caveat, and the like-for-like change is a fact of its own.
        facts.append(change('operating margin', v0, v1, 'pct', f'segment operating income over segment revenue, {inp.fy(y0)} to {inp.fy(y1)}'
                            + (f', across {crossed} changes of basis' if crossed else ''),
                            s['label'], inp.fy(y0), inp.fy(y1), conditions=['before corporate costs'],
                            caveat=(f'across {crossed} change{"s" if crossed > 1 else ""} of segment basis' if crossed else None)))
        since = [b[1] for b in breaks if b[1] <= y1]
        if since:
            start = max(since)
            same = [(y, v) for y, v in known if y >= start]
            if len(same) >= 2 and same[0][0] != y0:
                facts.append(change('operating margin', same[0][1], same[-1][1], 'pct',
                                    f'on one basis, {inp.fy(same[0][0])} to {inp.fy(same[-1][0])}', s['label'],
                                    inp.fy(same[0][0]), inp.fy(same[-1][0]), fid=re.sub(r'[^a-z0-9]+', '_', f'{s["label"]} margin change one basis'.lower()).strip('_'),
                                    conditions=['before corporate costs'], caveat='on one segment basis'))
        facts.append(level('operating margin', v1, 'pct', f'segment operating income over segment revenue, {inp.fy(y1)}', s['label'], inp.fy(y1),
                           conditions=['before corporate costs']))
        table.append([s['label']] + [F(v, 'pct1') if v is not None else NA for v in values])
    if not series:
        raise Skip('no segment has three years of operating margin')
    if len(breaks) <= 2:
        for a, c in breaks:
            if c in years:
                annotations.append({'x': years.index(c), 'y': top * 100 * 1.04 + 0.2, 'text': 'Basis change', 'size': 10.5})
    latest = [(s['label'], seg_value(inp, 'operating_income', s['key'], inp.base_fy) / seg_value(inp, 'revenue', s['key'], inp.base_fy)) for s in segs
              if s['label'] not in left_out]
    for which in ('highest', 'lowest'):
        facts.append(extreme('operating margin', latest, which, 'pct', inp.fy(inp.base_fy), 'segments', at=inp.fy(inp.base_fy),
                             when=f'in {inp.fy(inp.base_fy)}', conditions=['before corporate costs']))
    note = None
    if breaks:
        pairs = ', '.join(f'{inp.fy(a)} and {inp.fy(c)}' for a, c in breaks)
        note = (f'The line breaks where a later report changed the basis and the earlier years were not restated onto it '
                f'(between {pairs})')
    if left_out:
        note = ((note + '. ') if note else '') + segments_left_out_note(left_out) + "; their segment revenue and operating profit are in the model's Historicals sheet"
    return Exhibit('segment_margins', 'Segment operating margins over time', primitive='line_chart',
                   args={'x_labels': [inp.fy(y) for y in years], 'series': series,
                         'spec': {'fmt': 'pct0', 'value_fmt': 'pct1', 'annotations': annotations, 'tick_every': 2, 'height': 280,
                                  'label': f"{inp.possessive()} operating margin by segment, {inp.history_span()}"}},
                   data={'columns': ['Segment'] + [inp.fy(y) for y in years], 'rows': table},
                   subtitle='Operating margin by segment, on segment revenue and before corporate costs' + ('; gaps mark changes of basis' if breaks else ''),
                   source=source_line(inp, ['segment_note'], ['Historicals'], note), sheets=['Historicals'], units='% of segment revenue', facts=facts)


@builder('segment_history', 'Revenue by segment, every year of the record', 'history')
def segment_history(inp, ctx):
    segs = need(ctx.segments, ctx.segment_reason)
    seg = inp.records['history']['segments']
    years = [y for y in inp.years if any(seg_value(inp, 'revenue', s['key'], y) is not None for s in segs)]
    if len(years) < 3:
        raise Skip('fewer than three years of segment revenue')
    years, _ = span(years)
    breaks = _breaks_within(seg, years)
    labels = [inp.fy(y) for y in years]
    columns = ['Segment'] + labels
    table, series, facts = [], [], []
    palette = ['subject', 'dark', 'context', 'light', 'contrast', 'muted']
    # The chart draws each segment's revenue, so the table, the facts a title may rest on, the subtitle and the source speak of
    # revenue only: a segment's operating profit is in segment_shares and segment_margins, and in the model's Historicals sheet.
    word = 'revenue'
    for n, s in enumerate(segs):
        values = [seg_value(inp, 'revenue', s['key'], y) for y in years]
        table.append([f'{s["label"]}, {word}'] + [F(v, 'B1_neg') if v is not None else NA for v in values])
        known = [(y, v) for y, v in zip(years, values) if v is not None]
        if len(known) < 2:
            continue
        (y0, v0), (y1, v1) = known[0], known[-1]
        crossed = len([b for b in breaks if y0 <= b[0] < y1])
        caveat = f'across {crossed} change{"s" if crossed > 1 else ""} of segment basis' if crossed else None
        # A line that jumps at a change of basis (its earlier years not restated) is not told across the jump: the change is
        # of the years on the current basis, the only like-for-like ones.
        value_at = dict(known)
        jumps = [b for b in breaks if y0 <= b[0] < y1 and value_at.get(b[0]) and value_at.get(b[1])
                 and abs(float(value_at[b[1]]) / float(value_at[b[0]]) - 1) > BASIS_JUMP]
        current = [(y, v) for y, v in known if y >= max(b[1] for b in jumps)] if jumps else known
        if len(current) >= 2:
            if jumps:
                (y0, v0), (y1, v1) = current[0], current[-1]
                crossed = len([b for b in breaks if y0 <= b[0] < y1])
                caveat = 'on one segment basis' if not crossed else f'across {crossed} change{"s" if crossed > 1 else ""} of segment basis'
            facts.append(change(word, v0, v1, 'usd', f'segment note, {inp.fy(y0)} to {inp.fy(y1)}' + (f', across {crossed} changes of basis' if crossed else ''),
                                s['label'], inp.fy(y0), inp.fy(y1), fid=re.sub(r'[^a-z0-9]+', '_', f'{s["label"]} {word} change'.lower()).strip('_'),
                                caveat=caveat))
            if float(v0) > 0 and float(v1) > 0 and y1 > y0:
                facts.append(level(f'{word} growth a year', cagr(v0, v1, y1 - y0), 'pct', f'compound, {inp.fy(y0)} to {inp.fy(y1)}', s['label'], inp.fy(y1),
                                   window=(inp.fy(y0), inp.fy(y1)), measure='rate', noun='revenue', caveat=caveat,
                                   fid=re.sub(r'[^a-z0-9]+', '_', f'{s["label"]} revenue growth a year'.lower()).strip('_')))
        if n < 6:
            series.append({'name': s['label'], 'values': [b(v) if v is not None else None for v in values], 'role': palette[n % len(palette)],
                           'width': 2.5 if n == 0 else 1.8})
    note = None
    if breaks:
        pairs = ', '.join(f'{inp.fy(a)} and {inp.fy(c)}' for a, c in breaks)
        note = f'A later report changed the segment basis between {pairs} without restating the earlier years, so a change across those years is not like for like'
    return Exhibit('segment_history', 'Revenue by segment', primitive='line_chart',
                   args={'x_labels': labels, 'series': series,
                         'spec': {'fmt': '${:,.0f}', 'value_fmt': '${:,.1f}', 'tick_every': 2, 'height': 280,
                                  'label': f"{inp.possessive()} revenue by segment, {labels[0]} to {labels[-1]}, in billions of dollars"}},
                   data={'columns': columns, 'rows': table},
                   subtitle=f'Revenue by segment, {labels[0]} to {labels[-1]}, $B',
                   source=source_line(inp, ['segment_note'], ['Historicals'], note, span=[years[0], years[-1]]),
                   sheets=['Historicals'], units='$B', facts=facts)


@builder('revenue_profit_indexed', 'Revenue and operating profit, indexed', 'history')
def revenue_profit_indexed(inp, ctx):
    have = [y for y in inp.years if inp.h('revenue', y) is not None and inp.h('operating_income', y) is not None]
    if len(have) < 3:
        raise Skip('fewer than three years of revenue and operating income')
    years, missing = span(have)
    rev, oi = inp.series('revenue', years), inp.series('operating_income', years)
    if float(oi[0]) <= 0:
        raise Skip('operating income in the first year is not positive, so it cannot be indexed')
    ri = [scaled(r / rev[0], 100) if r is not None else None for r in rev]
    oii = [scaled(o / oi[0], 100) if o is not None else None for o in oi]
    f0, f1 = inp.fy(years[0]), inp.fy(years[-1])
    elapsed = years[-1] - years[0]
    facts = [change('revenue', rev[0], rev[-1], 'usd', f'reported revenue, {f0} to {f1}', inp.name, f0, f1),
             change('operating profit', oi[0], oi[-1], 'usd', f'reported operating income, {f0} to {f1}', inp.name, f0, f1),
             level('revenue index', ri[-1], 'index', f'{f0} = 100', inp.name, f1, noun=f'revenue index ({f0} = 100)'),
             level('operating profit index', oii[-1], 'index', f'{f0} = 100', inp.name, f1, noun=f'operating profit index ({f0} = 100)')]
    # A compound rate needs two positive ends: with a loss in the last year there is none for operating profit, and
    # the exhibit keeps its revenue facts and its chart.
    if compoundable(rev[0], rev[-1]):
        facts.append(level('revenue growth a year', cagr(rev[0], rev[-1], elapsed), 'pct', f'compound over {elapsed} fiscal years, {f0} to {f1}', inp.name, f1,
                           window=(f0, f1), noun='revenue', measure='rate'))
    if compoundable(oi[0], oi[-1]):
        facts.append(level('operating profit growth a year', cagr(oi[0], oi[-1], elapsed), 'pct', f'compound over {elapsed} fiscal years, {f0} to {f1}', inp.name, f1,
                           window=(f0, f1), noun='operating profit', measure='rate'))
    # Each line keeps the years it has: a year without operating income leaves that year's revenue where it is.
    missing_rev, missing_oi = [y for y, r in zip(years, rev) if r is None], [y for y, o in zip(years, oi) if o is None]
    facts += series_facts('revenue', [(inp.fy(y), r) for y, r in zip(years, rev) if r is not None], 'usd', f'reported revenue, {f0} to {f1}', inp.name,
                          [inp.fy(y) for y in missing_rev], before=held_before(inp, lambda y: inp.h('revenue', y)))
    facts += series_facts('operating profit', [(inp.fy(y), o) for y, o in zip(years, oi) if o is not None], 'usd', f'reported operating income, {f0} to {f1}', inp.name,
                          [inp.fy(y) for y in missing_oi], before=held_before(inp, lambda y: inp.h('operating_income', y)))
    missing_text = missing_by_line(inp, [('revenue', missing_rev), ('operating profit', missing_oi)])
    cell = lambda x, form: F(x, form) if x is not None else NA
    return Exhibit('revenue_profit_indexed', 'Revenue and operating profit, indexed', primitive='line_chart',
                   args={'x_labels': [inp.fy(y) for y in years],
                         # The end labels give the dollars the index stands for, and the subtitle the dollars of the base year, so a title in
                         # dollars is on the chart's own page, not only an index.
                         'series': [{'name': 'Revenue', 'values': ri, 'role': 'subject', 'end_text': Txt('Revenue {} ({})', F(ri[-1], 'num0'), F(rev[-1], 'usdB1'))},
                                    {'name': 'Operating profit', 'values': oii, 'role': 'contrast',
                                     'end_text': Txt('Operating profit {} ({})', F(oii[-1], 'num0'), F(oi[-1], 'usdB1'))}],
                         'spec': {'fmt': 'int', 'baseline': 100.0, 'include_zero': False, 'tick_every': 2,
                                  'label': f"{inp.possessive()} revenue and operating profit, {f0} = 100"}},
                   data={'columns': ['', 'Revenue', 'Operating profit', 'Revenue index', 'Operating profit index'],
                         'rows': [[inp.fy(y), cell(r, 'B1'), cell(o, 'B1'), cell(a, 'num0'), cell(c, 'num0')]
                                  for y, r, o, a, c in zip(years, rev, oi, ri, oii)]},
                   subtitle=f'Revenue and operating profit, {f0} = 100 ({f0}: revenue {ex.fmt(rev[0], "usdB1")}, operating profit {ex.fmt(oi[0], "usdB1")})' + missing_text, source=source_line(inp, ['filings'], ['Historicals']),
                   sheets=['Historicals'], units=f'index, {f0} = 100', facts=facts)


def _gross_and_opex(inp, years):
    rows = []
    for y in years:
        rev, oi = inp.h('revenue', y), inp.h('operating_income', y)
        cor, gp = inp.h('cost_of_revenue', y), inp.h('gross_profit', y)
        if rev is None or oi is None or (cor is None and gp is None) or float(rev) <= 0:
            continue
        gross = rev - cor if cor is not None else gp
        rows.append((y, gross / rev, (gross - oi) / rev, oi / rev))
    return rows


def _margin_parts(inp, y):
    """(gross margin, operating expenses over revenue, operating margin) of a year, each None where its own inputs are missing:
    a year without operating income still has its gross margin, a year without cost of revenue still has its operating margin."""
    rev, oi = inp.h('revenue', y), inp.h('operating_income', y)
    cor, gp = inp.h('cost_of_revenue', y), inp.h('gross_profit', y)
    if rev is None or float(rev) <= 0:
        return None, None, None
    gross = rev - cor if cor is not None else gp
    return (gross / rev if gross is not None else None, (gross - oi) / rev if gross is not None and oi is not None else None,
            oi / rev if oi is not None else None)


@builder('margin_structure', 'Gross margin and the operating expense ratio over time', 'history')
def margin_structure(inp, ctx):
    rows = _gross_and_opex(inp, inp.years)
    if len(rows) < 3:
        raise Skip('fewer than three years with cost of revenue and operating income')
    years, _ = span([r[0] for r in rows])      # the span runs between years with every line; inside it each line keeps its own years
    f0, f1 = inp.fy(years[0]), inp.fy(years[-1])
    gm, ox, om = [[_margin_parts(inp, y)[k] for y in years] for k in range(3)]
    gap_years = {k: [y for y, v in zip(years, line) if v is None] for k, line in enumerate((gm, ox, om))}
    facts = [change('gross margin', gm[0], gm[-1], 'pct', f'gross profit over revenue, {f0} to {f1}', inp.name, f0, f1),
             change('operating expenses as a share of revenue', ox[0], ox[-1], 'pct', f'gross profit less operating income, over revenue, {f0} to {f1}', inp.name, f0, f1, fid='expense_ratio_change'),
             change('operating margin', om[0], om[-1], 'pct', f'operating income over revenue, {f0} to {f1}', inp.name, f0, f1)]
    before = {y: _margin_parts(inp, y) for y in inp.years_before}
    for k, (metric, values) in enumerate((('gross margin', gm), ('operating expenses as a share of revenue', ox), ('operating margin', om))):
        facts += series_facts(metric, [(inp.fy(y), v) for y, v in zip(years, values) if v is not None], 'pct', f0 + ' to ' + f1, inp.name, [inp.fy(y) for y in gap_years[k]],
                              before=held_before(inp, lambda y, k=k: before[y][k] if y in before else None))
    missing_text = missing_by_line(inp, [('gross margin', gap_years[0]), ('operating expenses', gap_years[1]), ('operating margin', gap_years[2])])
    return Exhibit('margin_structure', 'Gross margin and operating expenses, share of revenue', primitive='line_chart',
                   args={'x_labels': [inp.fy(y) for y in years],
                         'series': [{'name': 'Gross margin', 'values': [pc(v) for v in gm], 'role': 'subject'},
                                    {'name': 'Operating expenses', 'values': [pc(v) for v in ox], 'role': 'contrast'}],
                         'spec': {'fmt': 'pct0', 'value_fmt': 'pct1', 'include_zero': False, 'tick_every': 2,
                                  'shade': {'between': ['Gross margin', 'Operating expenses'], 'label': 'Operating margin', 'opacity': 0.07},
                                  'label': f"{inp.possessive()} gross margin and operating expenses as shares of revenue, {f0} to {f1}"}},
                   data={'columns': ['', 'Gross margin', 'Operating expenses / revenue', 'Operating margin'],
                         'rows': [[inp.fy(y)] + [F(x, 'pct1') if x is not None else NA for x in (a, c, d)] for y, a, c, d in zip(years, gm, ox, om)]},
                   subtitle=f'Share of revenue, {f0} to {f1}; the shaded gap is the operating margin' + missing_text,
                   source=source_line(inp, ['filings'], ['Historicals'], 'Operating expenses are gross profit less operating profit'),
                   sheets=['Historicals'], units='% of revenue', facts=facts)


@builder('expense_ratio_change', 'The year-by-year change in the operating expense ratio', 'history')
def expense_ratio_change(inp, ctx):
    rows = _gross_and_opex(inp, inp.years)
    if len(rows) < 3:
        raise Skip('fewer than three years with cost of revenue and operating income')
    pairs = [(rows[i][0], rows[i][2] - rows[i - 1][2]) for i in range(1, len(rows)) if rows[i][0] == rows[i - 1][0] + 1]
    if len(pairs) < 2:
        raise Skip('fewer than two consecutive years')
    years, deltas = [p[0] for p in pairs], [p[1] for p in pairs]
    _, missing = span([r[0] for r in rows])
    ratio_by = {r[0]: r[2] for r in rows}
    ranked = sorted(range(len(deltas)), key=lambda i: -float(deltas[i]))
    highlight = [i for i in ranked[:2] if float(deltas[i]) > 0]
    noun = 'operating expenses as a share of revenue'
    facts = [change(noun, ratio_by[y - 1], ratio_by[y], 'pct', f'{inp.fy(y - 1)} to {inp.fy(y)}', inp.name, inp.fy(y - 1), inp.fy(y),
                    fid=f'expense_ratio_change_{inp.fy(y).lower()}') for y, _ in pairs]
    window = [inp.fy(pairs[0][0]), inp.fy(pairs[-1][0])]
    for which in ('highest', 'lowest'):
        fact = extreme('one-year change in the expense ratio', [(inp.fy(y), scaled(d, 1e4)) for y, d in pairs], which, 'bp', 'one year', 'years',
                       subject=inp.name, noun=noun, span=window, delta=True)
        fact['from'], fact['to'] = window
        facts.append(fact)
    facts.append(change(noun, rows[0][2], rows[-1][2], 'pct', f'{inp.fy(rows[0][0])} to {inp.fy(rows[-1][0])}', inp.name, inp.fy(rows[0][0]), inp.fy(rows[-1][0])))
    if missing:
        for fact in facts:
            if fact and fact['kind'] == 'extreme':
                fact['missing'] = ', '.join(inp.fy(y) for y in missing)
    else:
        facts += [f for f in series_facts(noun, [(inp.fy(r[0]), r[2]) for r in rows], 'pct',
                                          f'{inp.fy(rows[0][0])} to {inp.fy(rows[-1][0])}', inp.name) if f['kind'] in ('all', 'since')]
    if len(pairs) >= 3:
        twos = [(f'{inp.fy(pairs[i][0])} and {inp.fy(pairs[i + 1][0])}', scaled(pairs[i][1] + pairs[i + 1][1], 1e4), pairs[i][0]) for i in range(len(pairs) - 1)
                if pairs[i + 1][0] == pairs[i][0] + 1]
        if len(twos) >= 2:
            fact = extreme('two-year rise in the expense ratio', [t[:2] for t in twos], 'highest', 'bp', 'two years', 'two-year windows', subject=inp.name,
                           noun=noun, span=window, delta=True)
            if missing:
                fact['missing'] = ', '.join(inp.fy(y) for y in missing)
            facts.append(fact)
            best = max(twos, key=lambda t: float(t[1]))
            # The largest two-year move is a change of the line, told as one: "rose 45 bp from FY2012 to FY2014".
            facts.append(level('two-year change in the expense ratio', best[1], 'bp', best[0], inp.name, best[0], fid='largest_two_year_rise',
                               noun=noun, when=f'from {inp.fy(best[2] - 1)} to {inp.fy(best[2] + 1)}', delta=True))
    columns = ['', 'Operating expenses / revenue', 'Change (bp)']
    change_by = dict(pairs)
    # Each row is keyed by its own fiscal year: a year without a figure leaves its row out and moves no other row.
    table = [table_row(columns, {'': inp.fy(r[0]), 'Operating expenses / revenue': F(r[2], 'pct2'),
                                 **({'Change (bp)': F(change_by[r[0]], 'bp')} if r[0] in change_by else {})}) for r in rows]
    return Exhibit('expense_ratio_change', 'Change in operating expenses as a share of revenue, by year', primitive='column_chart',
                   args={'categories': [inp.fy(y) for y in years], 'series': [{'name': 'Change', 'values': [scaled(d, 1e4) for d in deltas], 'role': 'context'}],
                         'spec': {'fmt': {'fmt': '{:.0f}', 'sign': 'plus'}, 'labels': 'all', 'highlight': highlight, 'height': 250,
                                  'label': f"Change in {inp.possessive()} operating expenses as a share of revenue, by fiscal year, in basis points"}},
                   data={'columns': columns, 'rows': table},
                   subtitle='Change in operating expenses as a share of revenue, by year, in basis points' + missing_phrase(inp, missing),
                   source=source_line(inp, ['filings'], ['Historicals'], 'Operating expenses are gross profit less operating profit'),
                   sheets=['Historicals'], units='basis points of revenue', facts=facts)


@builder('capex_depreciation', 'Capital expenditure and depreciation as a share of revenue', 'history')
def capex_depreciation(inp, ctx):
    # Each line takes its own years: a year without depreciation leaves capital expenditure's figure where it is.
    have_cap = [y for y in inp.years if inp.h('capital_expenditure', y) is not None and inp.h('revenue', y) is not None]
    have_da = [y for y in inp.years if inp.h('depreciation_amortization', y) is not None and inp.h('revenue', y) is not None]
    if len(have_cap) < 3 or len(have_da) < 3:
        raise Skip('fewer than three years of capex and depreciation')
    years, _ = span(sorted(set(have_cap) | set(have_da)))
    cap = [inp.h('capital_expenditure', y) / inp.h('revenue', y) if y in have_cap else None for y in years]
    da = [inp.h('depreciation_amortization', y) / inp.h('revenue', y) if y in have_da else None for y in years]
    labels = [inp.fy(y) for y in years]
    series = [{'name': 'Capital expenditure', 'values': [pc(v) for v in cap], 'role': 'subject'},
              {'name': 'Depreciation and amortization', 'values': [pc(v) for v in da], 'role': 'context'}]
    first_c, last_c = inp.fy(have_cap[0]), inp.fy(have_cap[-1])
    first_d, last_d = inp.fy(have_da[0]), inp.fy(have_da[-1])
    f0, f1 = labels[0], labels[-1]
    cap_by, da_by = dict(zip(years, cap)), dict(zip(years, da))
    facts = [change('capital expenditure as a share of revenue', cap_by[have_cap[0]], cap_by[have_cap[-1]], 'pct', f'{first_c} to {last_c}', inp.name, first_c, last_c),
             change('depreciation and amortization as a share of revenue', da_by[have_da[0]], da_by[have_da[-1]], 'pct', f'{first_d} to {last_d}', inp.name, first_d, last_d)]
    both = [y for y in have_cap if y in set(have_da)]
    if both:
        facts.append(level('capital expenditure over depreciation', inp.h('capital_expenditure', both[-1]) / inp.h('depreciation_amortization', both[-1]), 'x', inp.fy(both[-1]), inp.name, inp.fy(both[-1]),
                           noun='capital expenditure', measure='ratio', of='its depreciation and amortization'))
    cap_gaps = [y for y in range(have_cap[0], have_cap[-1] + 1) if y not in set(have_cap)]
    facts += series_facts('capital expenditure as a share of revenue', [(inp.fy(y), cap_by[y]) for y in have_cap], 'pct', f'{first_c} to {last_c}', inp.name, [inp.fy(y) for y in cap_gaps],
                          before=held_before(inp, lambda y: ratio(inp.h('capital_expenditure', y), inp.h('revenue', y))))
    missing_cap, missing_da = [y for y in years if cap_by[y] is None], [y for y in years if da_by[y] is None]
    missing_text = missing_by_line(inp, [('capital expenditure', missing_cap), ('depreciation and amortization', missing_da)])
    annotations, spec_extra, note = [], {}, None
    n = inp.horizon
    if n and years[-1] == inp.base_fy and cap[-1] is not None:
        rev_n, reinv_n = inp.cf('base', n, 'revenue'), inp.cf('base', n, 'net_reinvestment')
        implied = cap[-1] - reinv_n / rev_n
        labels = labels + [inp.forecast_fy(t) for t in range(1, n + 1)]
        series[0]['values'] += [None] * n
        series[1]['values'] += [None] * n
        series.append({'name': f'Capex held at the {f1} share', 'values': [None] * (len(years) - 1) + [pc(cap[-1])] * (n + 1), 'role': 'subject', 'dash': '4 4', 'width': 1.4, 'label': False})
        annotations.append({'x': len(labels) - 1, 'y': pc(implied), 'dot': True, 'color': rc.GREY,
                            'text': Txt('Investment residual, {}: {}', inp.forecast_fy(n), F(implied, 'pct1'))})
        spec_extra = {'forecast_from': len(years), 'forecast_label': 'Base case'}
        facts.append(level('investment residual as a share of revenue', implied, 'pct',
                           f'{inp.forecast_fy(n)}: capex held at the {f1} share of revenue less the base case\'s net new investment', inp.name, inp.forecast_fy(n),
                           tense='present', conditions=['in the base case', f'with capital expenditure held at its {f1} share of revenue']))
        note = (f"{inp.forecast_fy(n)}: residual with capex held at its {f1} share of revenue less the base case's net new investment, "
                "which counts working capital too")
    if any((inp.hd.raw('annual', 'lines', 'depreciation_amortization', 'sources', str(y)) or {}).get('depreciation_only') for y in years):
        note = ((note + '. ') if note else '') + 'Some years report depreciation only, without amortization'
    return Exhibit('capex_depreciation', 'Capital expenditure and depreciation, share of revenue', primitive='line_chart',
                   args={'x_labels': labels, 'series': series,
                         'spec': dict({'fmt': 'pct0', 'value_fmt': 'pct1', 'annotations': annotations, 'tick_every': 2,
                                       'label': f"{inp.possessive()} capital expenditure and depreciation as shares of revenue"}, **spec_extra)},
                   data={'columns': ['', 'Capital expenditure / revenue', 'Depreciation and amortization / revenue'],
                         'rows': [[inp.fy(y), F(c, 'pct2') if c is not None else NA, F(d, 'pct2') if d is not None else NA] for y, c, d in zip(years, cap, da)]},
                   subtitle='Capital expenditure and depreciation and amortization as a share of revenue' + ('; last point is fixed capex share less net investment including working capital' if annotations else '') + missing_text,
                   source=source_line(inp, ['filings'] + (['model'] if annotations else []), ['Historicals'] + (['DCF'] if annotations else []), note),
                   sheets=['Historicals'] + (['DCF'] if annotations else []), units='% of revenue', facts=facts)


@builder('margin_bridge', 'The change in operating margin, split into gross margin and expenses', 'history')
def margin_bridge(inp, ctx, window=2):
    y1 = inp.base_fy
    y0 = y1 - window
    if y0 not in inp.years:
        raise Skip(f'the history does not reach {window} years before the base year')
    def parts(y):
        rev, oi = inp.h('revenue', y), inp.h('operating_income', y)
        cor = inp.h('cost_of_revenue', y)
        gross = rev - cor if cor is not None else inp.h('gross_profit', y)
        if rev is None or oi is None or gross is None:
            return None
        lines = {}
        for name, line in (('Research and development', 'research_and_development'), ('Selling, general and administrative', 'selling_general_administrative')):
            value = inp.h(line, y)
            if value is not None:
                lines[name] = value / rev
        return {'gross': gross / rev, 'opex': (gross - oi) / rev, 'om': oi / rev, 'lines': lines}
    a, c = parts(y0), parts(y1)
    if not a or not c:
        raise Skip('gross profit or operating income missing in the window')
    items = [{'label': 'Gross margin', 'value': scaled(c['gross'] - a['gross'], 1e4)}]
    facts = [change('gross margin', a['gross'], c['gross'], 'pct', f'{inp.fy(y0)} to {inp.fy(y1)}', inp.name, inp.fy(y0), inp.fy(y1))]
    shared = [k for k in c['lines'] if k in a['lines']]
    if shared:
        rest_a = a['opex'] - sum(a['lines'][k] for k in shared)
        rest_c = c['opex'] - sum(c['lines'][k] for k in shared)
        for k in shared:
            items.append({'label': k, 'value': scaled(-(c['lines'][k] - a['lines'][k]), 1e4)})
            facts.append(change(k.lower() + ' as a share of revenue', a['lines'][k], c['lines'][k], 'pct', f'{inp.fy(y0)} to {inp.fy(y1)}', inp.name, inp.fy(y0), inp.fy(y1)))
        if abs(float(rest_c - rest_a)) >= 0.5e-4:
            items.append({'label': 'Other operating costs', 'value': scaled(-(rest_c - rest_a), 1e4)})
    else:
        items.append({'label': 'Operating expenses', 'value': scaled(-(c['opex'] - a['opex']), 1e4)})
    facts.append(change('operating expenses as a share of revenue', a['opex'], c['opex'], 'pct', f'{inp.fy(y0)} to {inp.fy(y1)}', inp.name, inp.fy(y0), inp.fy(y1)))
    for item in items:
        source = 'the change in gross margin' if item['label'] == 'Gross margin' else f'the change in {LINE_NOUNS.get(item["label"], item["label"].lower())} as a share of revenue'
        facts.append(level(f'operating margin effect of {item["label"].lower()}', item['value'] / 1e4, 'pct',
                           f'basis points of revenue, {inp.fy(y0)} to {inp.fy(y1)}', inp.name, inp.fy(y1),
                           fid=f'effect_{re.sub("[^a-z]+", "_", item["label"].lower())}', window=(inp.fy(y0), inp.fy(y1)),
                           measure='effect', noun=source, on=f"{inp.possessive()} operating margin", subject=None))
    items.append({'label': 'Change in operating margin', 'value': scaled(c['om'] - a['om'], 1e4), 'kind': 'total'})
    facts.append(change('operating margin', a['om'], c['om'], 'pct', f'{inp.fy(y0)} to {inp.fy(y1)}', inp.name, inp.fy(y0), inp.fy(y1)))
    gained = c['gross'] - a['gross']
    if float(gained) > 0 and 0 <= float((c['om'] - a['om']) / gained) <= 1:
        facts.append(level('share of the gross margin gain kept', (c['om'] - a['om']) / gained, 'pct',
                           f'change in operating margin over change in gross margin, {inp.fy(y0)} to {inp.fy(y1)}', inp.name, f'{inp.fy(y0)} to {inp.fy(y1)}',
                           window=(inp.fy(y0), inp.fy(y1)), measure='share', part=f"the rise in {inp.possessive()} operating margin",
                           of='the rise in its gross margin'))
    return Exhibit('margin_bridge', f'The change in operating margin, {inp.fy(y0)} to {inp.fy(y1)}', primitive='waterfall',
                   args={'items': items, 'spec': {'fmt': 'bp_signed', 'label': f"Change in {inp.possessive()} operating margin, {inp.fy(y0)} to {inp.fy(y1)}, in basis points of revenue"}},
                   data={'columns': ['', f'{inp.fy(y0)}', f'{inp.fy(y1)}', 'Change (bp)'],
                         'rows': [['Gross margin', F(a['gross'], 'pct2'), F(c['gross'], 'pct2'), F(gained, 'bp')],
                                  ['Operating expenses / revenue', F(a['opex'], 'pct2'), F(c['opex'], 'pct2'), F(c['opex'] - a['opex'], 'bp')],
                                  ['Operating margin', F(a['om'], 'pct2'), F(c['om'], 'pct2'), F(c['om'] - a['om'], 'bp')]]},
                   subtitle=f'Change in operating margin, {inp.fy(y0)} to {inp.fy(y1)}, in basis points of revenue; a rise in costs counts against the margin',
                   source=source_line(inp, ['filings'], ['Historicals'], span=[y0, y1]), sheets=['Historicals'], units='basis points of revenue', facts=facts)


@builder('roic_turnover', 'Return on invested capital and capital turnover', 'history')
def roic_turnover(inp, ctx):
    if inp.is_financial():
        raise Skip('a financial company: its debt is part of operations, so invested capital and its returns are not meaningful')
    subject = need(inp.peer(inp.ticker) if inp.ticker else None, 'no peer record holds the company\'s own returns')
    hist = subject.get('history') or {}
    ends = hist.get('fiscal_year_end') or []
    good = [i for i, e in enumerate(ends) if e and hist['return_on_invested_capital'][i] is not None and hist['capital_turnover'][i] is not None]
    if len(good) < 3:
        raise Skip('fewer than three years of return on invested capital')
    idx = list(range(good[0], good[-1] + 1))
    by_end = {v: k for k, v in inp.ends.items()}
    lab = lambda i: inp.fy(by_end.get(ends[i], int(ends[i][:4]))) if ends[i] else inp.fy(by_end.get(ends[good[-1]], int(ends[good[-1]][:4])) + i - good[-1])
    roic = [inp.p(inp.ticker, 'history', 'return_on_invested_capital', i) if i in good else None for i in idx]
    turn = [inp.p(inp.ticker, 'history', 'capital_turnover', i) if i in good else None for i in idx]
    labels = [lab(i) for i in idx]
    gaps = [lab(i) for i in idx if i not in good]
    known = [r for r in roic if r is not None]
    facts = [change('return on invested capital', roic[0], roic[-1], 'pct', f'NOPAT over average invested capital, {labels[0]} to {labels[-1]}', inp.name, labels[0], labels[-1]),
             level('return on invested capital, average', tavg(known), 'pct', f'{labels[0]} to {labels[-1]}' + (', years with a figure' if gaps else ''), inp.name, f'{labels[0]} to {labels[-1]}',
                   window=(labels[0], labels[-1]), measure='average', noun='return on invested capital',
                   conditions=['in the years with a figure'] if gaps else ()),
             level('return on invested capital', roic[-1], 'pct', labels[-1], inp.name, labels[-1]),
             change('capital turnover', turn[0], turn[-1], 'x', f'revenue over average invested capital, {labels[0]} to {labels[-1]}', inp.name, labels[0], labels[-1])]
    facts += series_facts('return on invested capital', list(zip(labels, roic)), 'pct', f'{labels[0]} to {labels[-1]}', inp.name, gaps)
    def axis(values):
        values = [v for v in values if v is not None]
        lo, hi, step = rc.nice_scale(min(0.0, min(float(v) for v in values)), max(float(v) for v in values), 4, True)
        return {'y_min': lo, 'y_max': hi, 'grid': rc.ticks(lo, hi, step)}
    panels = [{'title': 'Return on invested capital', 'kind': 'line', 'x_labels': labels,
               'series': [{'name': 'ROIC', 'values': [pc(v) for v in roic], 'role': 'subject'}],
               'spec': dict({'fmt': 'pct0', 'value_fmt': 'pct1'}, **axis([pc(v) for v in roic]))},
              {'title': 'Capital turnover (revenue per $1 of invested capital)', 'kind': 'line', 'x_labels': labels,
               'series': [{'name': 'Turnover', 'values': turn, 'role': 'dark'}], 'spec': dict({'fmt': 'x1', 'value_fmt': 'x1'}, **axis(turn))}]
    return Exhibit('roic_turnover', 'Return on invested capital and capital turnover', primitive='small_multiples',
                   args={'panels': panels, 'spec': {'columns': 2, 'label': f"{inp.possessive()} return on invested capital and capital turnover"}},
                   data={'columns': ['', 'ROIC', 'Capital turnover'], 'rows': [[l, F(r, 'pct1') if r is not None else NA, F(t, 'x2') if t is not None else NA] for l, r, t in zip(labels, roic, turn)]},
                   subtitle=f'NOPAT over average invested capital, and revenue over average invested capital, {labels[0]} to {labels[-1]}' + ('; no figure for ' + ', '.join(gaps) if gaps else ''),
                   source=source_line(inp, ['filings'], ['Historicals', 'Peers'], 'Invested capital and NOPAT on the operating approach of Mauboussin and Callahan (2022), at each year\'s cash tax',
                                      span=(labels[0], labels[-1])),
                   sheets=['Historicals', 'Peers'], units='% and x', facts=facts)


@builder('cash_uses', 'Sources and uses of cash', 'history')
def cash_uses(inp, ctx):
    have = [y for y in inp.years if inp.h('operating_cash_flow', y) is not None and inp.h('capital_expenditure', y) is not None]
    if len(have) < 3:
        raise Skip('fewer than three years of operating cash flow and capex')
    # The window is every fiscal year from the first to the last with both lines; a year inside it without them is
    # named in the subtitle and in every total, never dropped silently.
    span_years, missing = span(have)
    years = have
    ocf = sum(inp.h('operating_cash_flow', y) for y in years)
    if float(ocf) <= 0:
        raise Skip('cumulative operating cash flow is not positive')
    win = (inp.fy(span_years[0]), inp.fy(span_years[-1]))
    window = inp.history_span(span_years)
    of = f"{inp.possessive()} operating cash flow"
    gap_words = [f'without {_years_words(inp, missing)} (no figure found)'] if missing else []
    # The whole the bars are shares of is drawn too, as a bar at 100% with its dollars, so the total a title leads with is on the chart.
    rows, data, notes = [{'label': 'Operating cash flow', 'value': pc(lift(1.0)), 'text': Txt('{} ({})', F(lift(1.0), 'pct0'), F(ocf, 'usdB0'))}], [], []
    facts = [level('operating cash flow, cumulative', ocf, 'usd', window, inp.name, window, window=win,
                   measure='total', noun='operating cash flow', conditions=gap_words)]
    for name, line in (('Capital expenditure', 'capital_expenditure'), ('Acquisitions', 'acquisitions'), ('Dividends', 'dividends'), ('Share repurchases', 'repurchases')):
        got = [y for y in years if inp.h(line, y) is not None]
        if not got:
            # A statement about what we found, not about what the company reported.
            notes.append(f'{name.lower()} are not shown: no figure for them was found in the tagged data of the filings')
            continue
        # A use of cash is the positive amount paid, whatever sign a source stores it with.
        total = sum(abs(inp.h(line, y)) for y in got)
        share = total / ocf
        partial = len(got) != len(years)
        paid = [y for y in got if float(inp.h(line, y)) != 0]
        # A zero is a figure, not a payment: a line paid in few years says so ("paid in 2 of the 13 years").
        if len(paid) < len(got):
            label = f'{name} (paid in {len(paid)} of the {len(years)} years' + (f'; no figure for {len(years) - len(got)}' if partial else '') + ')'
        else:
            label = name if not partial else f'{name} (figures for {len(got)} of the {len(years)} years)'
        rows.append({'label': label, 'value': pc(share), 'text': Txt('{} ({})', F(share, 'pct0'), F(total, 'usdB0')), 'highlight': line in ('dividends', 'repurchases')})
        data.append([label, F(total, 'usdB0'), F(share, 'pct0')])      # the table prints what the bars label
        conds = gap_words + ([f'in the {len(got)} of the {len(years)} years with a figure'] if partial else [])
        facts += [level(name.lower() + ', cumulative', total, 'usd', window, inp.name, window, window=win,
                        measure='total', noun=name.lower(), conditions=conds),
                  level(name.lower() + ' as a share of operating cash flow', share, 'pct', window, inp.name, window, window=win,
                        measure='share', part=name.lower(), of=of, conditions=conds)]
        if partial:
            notes.append(f'{name.lower()}: years without a figure are left out of the total')
    returned = [abs(inp.h(l, y)) for l in ('dividends', 'repurchases') for y in years if inp.h(l, y) is not None]
    if returned and all(inp.h(l, y) is not None for l in ('dividends', 'repurchases') for y in years):
        facts.append(level('dividends and repurchases as a share of operating cash flow', sum(returned) / ocf, 'pct', window, inp.name,
                           window, window=win, measure='share', part='dividends and share repurchases', of=of, conditions=gap_words))
    if missing:
        notes.insert(0, f'{_years_words(inp, missing)}: no operating cash flow or capital expenditure was found, so every total leaves {"it" if len(missing) == 1 else "them"} out')
    note = '; '.join(notes)
    return Exhibit('cash_uses', 'Where the operating cash flow went', primitive='hbar_chart',
                   args={'rows': rows, 'spec': {'fmt': 'pct0', 'label': f"{inp.possessive()} uses of operating cash flow, {window}"}},
                   data={'columns': ['', 'Total', 'Share of operating cash flow'], 'rows': [['Operating cash flow', F(ocf, 'usdB0'), F(lift(1.0), 'pct0')]] + data},
                   subtitle=f'Cumulative cash outlays divided by operating cash flow, {window}. The sum can exceed operating cash flow' + missing_phrase(inp, missing),
                   source=source_line(inp, ['filings'], ['Historicals'], (note[:1].upper() + note[1:]) if note else None, span=[span_years[0], span_years[-1]]),
                   sheets=['Historicals'], units='% of cumulative operating cash flow', facts=facts)


def _years_words(inp, years):
    """'FY2018' or 'FY2018 and FY2020' or 'FY2014 to FY2016'."""
    runs, start = [], years[0]
    for a, c in zip(years, years[1:] + [None]):
        if c != a + 1:
            runs.append(inp.fy(start) if start == a else f'{inp.fy(start)} to {inp.fy(a)}')
            start = c
    return ' and '.join(runs)


LIABILITY_LINES = ('Short-term borrowings', 'Long-term debt, including the part due within a year', 'Financial debt', 'Finance lease liabilities',
                   'Debt including finance leases', 'Operating lease liabilities')


@builder('debt_leases', 'Debt, leases and working capital', 'history')
def debt_leases(inp, ctx):
    if inp.is_financial():
        raise Skip('a financial company: its debt is part of operations, so the leverage table is not meaningful')
    y = inp.base_fy
    years = [x for x in (y - 1, y) if x in inp.years]
    if not years or years[-1] != y:
        raise Skip('the history does not hold the base year')
    def col(x):
        get = lambda line: inp.h(line, x)
        debt = get('total_debt')
        fin = get('finance_lease_liability')
        if fin is None and get('finance_lease_current') is not None and get('finance_lease_noncurrent') is not None:
            fin = get('finance_lease_current') + get('finance_lease_noncurrent')
        cash = get('cash_and_short_term_investments') or get('cash')
        wc = get('current_assets') - get('current_liabilities') if get('current_assets') is not None and get('current_liabilities') is not None else None
        total = debt + fin if debt is not None and fin is not None else None
        base = total if total is not None else debt
        oi = get('operating_income')
        stb, ltd = get('short_term_borrowings'), get('long_term_debt')
        # The parts are shown only when they add up to financial debt: one family of concepts.
        parts_ok = debt is not None and ltd is not None and abs(float(ltd) + float(stb or 0) - float(debt)) <= 0.01 * abs(float(debt))
        name = 'Debt including finance leases' if total is not None else 'Financial debt'
        # A ratio to operating profit means something only over a profit: with a loss both ratios are n.m. And "net
        # cash" is read from the sign of debt less cash, never from the sign of a ratio.
        net = abs(base) - cash if base is not None and cash is not None else None
        loss = oi is not None and float(oi) <= 0
        return {'Short-term borrowings': stb if parts_ok else None, 'Long-term debt, including the part due within a year': ltd if parts_ok else None,
                'Financial debt': debt, 'Finance lease liabilities': fin, 'Debt including finance leases': total,
                'Operating lease liabilities': get('operating_lease_liability'), 'Cash and short-term investments': cash, 'Working capital': wc,
                'Debt / operating profit': NM if loss and base is not None else ratio(abs(base) if base is not None else None, oi),
                'Net debt / operating profit': NM if loss and net is not None else (ratio(net, oi) if net is not None else None),
                '_name': name, '_net': net}
    cols = [col(x) for x in years]
    if cols[-1]['Financial debt'] is None:
        raise Skip('total debt not reported')
    rows, facts = [], []
    debt_name = cols[-1]['_name']
    for label in cols[-1]:
        if label.startswith('_'):
            continue
        values = [c[label] for c in cols]
        if all(v is None for v in values) and label != 'Debt including finance leases':
            continue
        is_ratio = '/' in label
        shown = label.replace('Debt /', f'{debt_name} /').replace('Net debt /', f'{debt_name}, less cash /') if is_ratio else label
        def cell(v, net=label.startswith('Net debt')):
            if v is None:
                return NA
            if v is NM:
                return NM
            if not is_ratio:
                # A liability is the positive amount the filing shows, whatever sign a source stores it with;
                # only working capital, an asset less a liability, can be negative, in parentheses.
                return F(abs(v) if label in LIABILITY_LINES else v, 'B1_neg')
            # A ratio near zero keeps two decimals, so a small net cash position does not read as "0.0x".
            form = 'x2' if abs(float(v)) < 0.1 else 'x1'
            return Txt('net cash {}', F(-v, form)) if net and float(v) < 0 else F(v, form)   # v < 0 here only when debt is below cash
        rows.append([f'**{shown}**' if shown.startswith('Debt including') and not is_ratio else shown] + [cell(v) for v in values])
        at_end = f'at {long_date(inp.ends[y])}'
        if values[-1] is not None and values[-1] is not NM:
            metric = (shown[0].lower() + shown[1:]).replace(', including', ' including')
            if label.startswith('Net debt') and float(values[-1]) < 0:
                facts.append(level(f'net cash over operating income', -values[-1], 'x', f'cash less {debt_name.lower()}, {at_end}', inp.name, inp.fy(y),
                                   measure='ratio', noun='net cash', of='its operating profit', when=at_end))
            elif is_ratio:
                facts.append(level(metric, values[-1], 'x', at_end, inp.name, inp.fy(y), measure='ratio',
                                   noun=('net debt' if label.startswith('Net debt') else debt_name.lower()), of='its operating profit', when=at_end))
            else:
                facts.append(level(metric, values[-1], 'usd', at_end, inp.name, inp.fy(y), when=at_end))
        if len(values) == 2 and None not in values and not is_ratio and NM not in values:
            facts.append(change((label[0].lower() + label[1:]).replace(', including', ' including'), values[0], values[1], 'usd', f'{inp.fy(years[0])} to {inp.fy(y)}', inp.name, inp.fy(years[0]), inp.fy(y),
                                when=f'from {long_date(inp.ends[years[0]])} to {long_date(inp.ends[y])}'))
    # The bridge to equity's own net debt, so this table and the bridge cannot disagree (Apple's bridge also nets its
    # long-term marketable securities, which this table's cash line leaves out).
    nd = inp.v.num('scenarios', 'base', 'net_debt')
    bridge_note = ''
    if nd is not None:
        net_cash = float(nd) < 0
        label = 'Net cash in the bridge to equity' if net_cash else 'Net debt in the bridge to equity'
        rows.append([label] + [''] * (len(years) - 1) + [F(-nd if net_cash else nd, 'B1_neg')])
        facts.append(level('net debt in the bridge to equity', -nd if net_cash else nd, 'usd', _net_debt_note(inp), inp.name, inp.fy(y),
                           noun='net cash in the bridge to equity' if net_cash else 'net debt in the bridge to equity', when=f'at {long_date(inp.ends[y])}'))
        bridge_note = '; the last row is the net debt of the bridge to equity: ' + _net_debt_note(inp)[0].lower() + _net_debt_note(inp)[1:]
    return Exhibit('debt_leases', 'Debt, leases and working capital', form='table', primitive='table',
                   args={'head': ['$B unless stated'] + [f'{long_date(inp.ends[x])}' for x in years], 'rows': rows},
                   table_spec={'bold_rows': [i for i, r in enumerate(rows) if r[0].startswith('**')]},
                   data={'columns': ['$B'] + [inp.fy(x) for x in years], 'rows': rows},
                   subtitle=f'Balance sheet at the end of {inp.fy(years[0])} and {inp.fy(y)}, $B; liabilities as positive amounts, a negative working capital in parentheses'
                   + ('; n.m.: no ratio to an operating loss' if any(c.get('Debt / operating profit') is NM for c in cols) else ''),
                   source=source_line(inp, ['filings'], ['Historicals'], 'The valuation expenses operating rent. The market snapshot includes operating lease debt when available'
                                      + ('' if cols[-1]['Finance lease liabilities'] is not None else
                                         '. In the tagged filings no finance lease figure was found for a separate deduction. The combined debt figure is unavailable')
                                      + bridge_note, span=years),
                   sheets=['Historicals'], units='$B', facts=facts)


@builder('summary', 'Reported years and the base case forward', 'valuation')
def summary(inp, ctx):
    # The last three reported years, each in its own column; a year without revenue keeps its column, filled with n.a.
    years = list(inp.years[-3:])
    n = inp.horizon
    if not any(inp.h('revenue', y) is not None for y in years) or not n:
        raise Skip('no reported years or no forecast')
    fyears = [t for t in (1, 2, 5, n) if t <= n]
    fyears = list(dict.fromkeys(fyears))
    head = ['$B unless stated'] + [inp.fy(y) for y in years] + [inp.forecast_fy(t) for t in fyears]
    def hist_row(fn):
        return [fn(y) for y in years]
    def growth(y):
        a, c = inp.h('revenue', y - 1), inp.h('revenue', y)
        return F(c / a - 1, 'pct1') if a is not None and c is not None else NA
    sub = inp.peer(inp.ticker) if inp.ticker else None
    roic_by_end = {}
    if sub:
        for i, e in enumerate(sub['history'].get('fiscal_year_end') or []):
            if sub['history']['return_on_invested_capital'][i] is not None:
                roic_by_end[e] = inp.p(inp.ticker, 'history', 'return_on_invested_capital', i)
    h = lambda line, form, bold=False: (lambda y: F(inp.h(line, y), form, bold) if inp.h(line, y) is not None else NA)
    margin = lambda y: (F(inp.h('operating_income', y) / inp.h('revenue', y), 'pct1', True)
                        if inp.h('operating_income', y) is not None and inp.h('revenue', y) is not None and float(inp.h('revenue', y)) > 0 else NA)
    rows = [['Revenue'] + hist_row(h('revenue', 'B1')) + [F(inp.cf('base', t, 'revenue'), 'B1') for t in fyears],
            ['Revenue growth'] + hist_row(growth) + [F(inp.cf('base', t, 'revenue_growth'), 'pct1') for t in fyears],
            ['Operating profit'] + hist_row(h('operating_income', 'B1')) + [F(inp.cf('base', t, 'ebit'), 'B1') for t in fyears],
            ['**Operating margin**'] + hist_row(margin) + [F(inp.cf('base', t, 'ebit_margin'), 'pct1', True) for t in fyears],
            ['Diluted EPS, split-adjusted'] + hist_row(lambda y: F(inp.h('diluted_eps', y, split=True), 'usd2') if inp.h('diluted_eps', y, split=True) is not None else NA) + [NA] * len(fyears),
            ['EBITDA (operating profit plus depreciation and amortization)'] + hist_row(lambda y: F(inp.h('operating_income', y) + inp.h('depreciation_amortization', y), 'B1')
                                                                                       if inp.h('depreciation_amortization', y) is not None and inp.h('operating_income', y) is not None else NA) + [NA] * len(fyears),
            # Capex is a use of cash, subtracted as the positive amount paid whatever sign a source stores it with.
            ['Cash from operations less capex (reported)'] + hist_row(lambda y: F(inp.h('operating_cash_flow', y) - abs(inp.h('capital_expenditure', y)), 'B1_neg') if inp.h('operating_cash_flow', y) is not None and inp.h('capital_expenditure', y) is not None else NA) + [NA] * len(fyears),
            ['Free cash flow to the firm (forecast)'] + [NA] * len(years) + [F(inp.cf('base', t, 'fcff'), 'B1_neg') for t in fyears]]
    if not inp.is_financial():
        # A bank's debt is part of its operations: no invested capital, so no ROIC (as roic_turnover and the peer tables).
        rows.append(['ROIC'] + hist_row(lambda y: F(roic_by_end[inp.ends[y]], 'pct1') if inp.ends.get(y) in roic_by_end else NA) + [NA] * len(fyears))
    shown = need([y for y in years if inp.h('revenue', y) is not None and inp.h('operating_income', y) is not None] or None,
                 'no reported year with revenue and operating profit')
    y1 = shown[-1]
    m0 = inp.h('operating_income', y1) / inp.h('revenue', y1)
    fn, base = inp.forecast_fy(n), dict(PRESENT, conditions=[SCENARIO_PHRASE['base']])
    facts = [change('operating margin', m0, inp.cf('base', n, 'ebit_margin'), 'pct', f'{inp.fy(y1)} reported to {fn} in the base case', inp.name, inp.fy(y1), fn, **base),
             change('revenue', inp.h('revenue', y1), inp.cf('base', n, 'revenue'), 'usd', f'{inp.fy(y1)} reported to {fn}, base case', inp.name, inp.fy(y1), fn, **base),
             level('revenue growth a year, base case', cagr(inp.h('revenue', y1), inp.cf('base', n, 'revenue'), n), 'pct', f'compound, {inp.fy(y1)} to {fn}', inp.name,
                   window=(inp.fy(y1), fn), measure='rate', noun='revenue', **base),
             change('operating profit', inp.h('operating_income', y1), inp.cf('base', n, 'ebit'), 'usd', f'{inp.fy(y1)} to {fn}, base case', inp.name, inp.fy(y1), fn, **base),
             level('free cash flow to the firm', inp.cf('base', 1, 'fcff'), 'usd', f'base case, {inp.forecast_fy(1)}', inp.name, inp.forecast_fy(1), **base),
             level('free cash flow to the firm', inp.cf('base', n, 'fcff'), 'usd', f'base case, {fn}', inp.name, fn, **base)]
    if inp.h('depreciation_amortization', y1) is not None:
        facts.append(level('EBITDA', inp.h('operating_income', y1) + inp.h('depreciation_amortization', y1), 'usd', f'operating income plus depreciation and amortization, {inp.fy(y1)}',
                           inp.name, inp.fy(y1), tense='past'))
    return Exhibit('summary', 'Reported years and the base case', form='table', primitive='table',
                   args={'head': head, 'rows': rows}, table_spec={'bold_rows': [3]},
                   data={'columns': head, 'rows': rows},
                   subtitle=f'Three reported years and the base case forward, $B unless stated' + missing_phrase(inp, [y for y in years if inp.h('revenue', y) is None]),
                   source=source_line(inp, ['filings', 'model'], ['Historicals', 'DCF'], 'Reported free cash flow is cash from operations less capex; the forecast is net operating profit after tax (NOPAT) less net new investment',
                                      span=[years[0] - 1, years[-1]]),
                   sheets=['Historicals', 'DCF'], units='$B', facts=facts)


@builder('pe_history', 'The price-earnings multiple at each fiscal year end', 'history')
def pe_history(inp, ctx):
    if not inp.xd:
        raise Skip('no fiscal-year-end prices were collected')
    have = [y for y in inp.years if inp.xd.num('closes', str(y), 'value') is not None and inp.h('diluted_eps', y, split=True) is not None]
    years, missing = span(have)
    pes = []
    for y in years:
        price, eps = inp.xd.num('closes', str(y), 'value'), inp.h('diluted_eps', y, split=True)
        pes.append(price / eps if price is not None and eps is not None and float(eps) > 0 else None)
    if len([p for p in pes if p is not None]) < 3:
        raise Skip('fewer than three fiscal years with a price and positive earnings')
    eps_last = inp.h('diluted_eps', inp.base_fy, split=True)
    if eps_last is None or float(eps_last) <= 0:
        raise Skip('latest diluted EPS is not positive')
    now = inp.price / eps_last
    fy_last = inp.fy(inp.base_fy)
    month = month_label(inp.price_date)
    labels = [inp.fy(y) for y in years] + [month]
    values = pes + [now]
    refs, facts = [], []
    eps_words = f'{fy_last} diluted EPS'
    ours = [('standard', ctx.standard, None, 'plan')]
    if ctx.cases and 'median' in ctx.rates:
        ours.append(('relaxed', ctx.value(0.15, 'median'), 0.15, 'median'))
    for key, v, method, rates in ours:
        refs.append({'value': v / eps_last, 'label': Txt('At {}: {}', F(v, 'usd0'), F(v / eps_last, 'x0'))})
        facts.append(level('multiple of earnings at the model value', v / eps_last, 'x', f'{"standard value" if key == "standard" else "15% return at median rates"} over {fy_last} diluted EPS',
                           inp.name, key, measure='ratio', noun='value per share', of=f'its {eps_words}', when='', tense='present',
                           conditions=case_conditions(ctx, method, rates)))
    fyends = [(l, p) for l, p in zip(labels[:-1], pes) if p is not None]
    gaps = [l for l, p in zip(labels[:-1], pes) if p is None]
    close = f'at the {long_date(inp.price_date)} close'
    facts += [change('price over trailing diluted EPS', fyends[0][1], now, 'x', f'{fyends[0][0]} fiscal year end to {month}', inp.name, fyends[0][0], month,
                     noun='price-earnings multiple', when=f'from the {fyends[0][0]} fiscal year end to the {long_date(inp.price_date)} close',
                     span=[f'the {fyends[0][0]} fiscal year end', f'the {long_date(inp.price_date)} close'], tense='past'),
              level('price over trailing diluted EPS', now, 'x', f'price at the {long_date(inp.price_date)} close over {fy_last} diluted EPS', inp.name, month,
                    measure='ratio', noun='share price', of=f'its {eps_words}', when=close, tense='present')]
    # The highest and lowest are among fiscal year ends only: the latest close is a different date of a later year.
    for which in ('highest', 'lowest'):
        fact = extreme('price over trailing diluted EPS', fyends, which, 'x', f'{fyends[0][0]} to {fyends[-1][0]}, fiscal year ends', 'fiscal year ends',
                       subject=inp.name, noun="price-earnings multiple at the fiscal year end", span=[fyends[0][0], fyends[-1][0]])
        fact['from'], fact['to'] = fyends[0][0], fyends[-1][0]
        if gaps or missing:
            fact['missing'] = ', '.join(gaps)
        facts.append(fact)
    return Exhibit('pe_history', "Share price over the year's diluted earnings at each fiscal year end", primitive='line_chart',
                   args={'x_labels': labels, 'series': [{'name': 'P/E', 'values': values, 'role': 'subject', 'end_text': Txt(month + ': {}', F(now, 'x0'))}],
                         'spec': {'fmt': 'x0', 'value_fmt': 'x1', 'refs': refs, 'tick_every': 2,
                                  'label': f"{inp.possessive()} share price over the fiscal year's diluted earnings per share at each fiscal year end"}},
                   data={'columns': ['', 'Price', 'Diluted EPS', 'P/E'],
                         'rows': [[inp.fy(y)] + [F(x, 'usd2') if x is not None else NA for x in (inp.xd.num('closes', str(y), 'value'), inp.h('diluted_eps', y, split=True))]
                                  + [F(p, 'x1') if p is not None else (NA if y in missing else NM)] for y, p in zip(years, pes)]
                                 + [[labels[-1], F(inp.price, 'usd2'), F(eps_last, 'usd2'), F(now, 'x1')]]},
                   subtitle=(f"Share price over the fiscal year's diluted EPS at each fiscal year end, and the {long_date(inp.price_date)} close over {fy_last} diluted EPS; "
                             'dashed lines show the multiple at the model values' + missing_phrase(inp, missing)),
                   source=source_line(inp, ['filings', 'prices', 'model'], ['Historicals'], 'Earnings per share are split-adjusted to the current share count'
                                      + ('; a year with no multiple in the line had earnings that were not positive' if any(p is None and y not in missing for y, p in zip(years, pes)) else ''),
                                      span=[years[0], years[-1]]),
                   sheets=['Historicals'], units='x', facts=facts)


YTD_LINES = (('Revenue', ('us-gaap:Revenues', 'us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax', 'us-gaap:SalesRevenueNet'), 'usd'),
             ('Gross profit', ('us-gaap:GrossProfit',), 'usd'),
             ('Cost of revenue', ('us-gaap:CostOfRevenue', 'us-gaap:CostOfGoodsAndServicesSold'), 'usd'),
             ('Operating profit', ('us-gaap:OperatingIncomeLoss',), 'usd'),
             ('Net income', ('us-gaap:NetIncomeLoss',), 'usd'),
             ('Diluted EPS', ('us-gaap:EarningsPerShareDiluted',), 'usd_per_share'),
             ('Cash from operations', ('us-gaap:NetCashProvidedByUsedInOperatingActivities',), 'usd'),
             ('Capital expenditure', ('us-gaap:PaymentsToAcquirePropertyPlantAndEquipment',), 'usd'))


def _days(a, c):
    from datetime import date
    return (date.fromisoformat(c) - date.fromisoformat(a)).days


@builder('year_to_date', 'The fiscal year to date against the same period a year earlier, from the latest 10-Q', 'history')
def year_to_date(inp, ctx):
    sources = inp.records.get('sources') or []
    filings = [s for s in sources if isinstance(s, dict) and s.get('kind') == 'sec_filing' and isinstance(s.get('data'), dict)
               and ((s['data'].get('metadata') or {}).get('form') == '10-Q' or '10-Q' in str(s.get('title'))) and s['data'].get('inline_facts')]
    src = need(max(filings, key=lambda s: (s['data'].get('metadata') or {}).get('reportDate') or '') if filings else None,
               'the run holds no 10-Q with tagged figures')
    facts_in = src['data']['inline_facts']
    report = (src['data'].get('metadata') or {}).get('reportDate')
    durations = [f for f in facts_in if not f.get('dimensions') and f.get('start_date') and f.get('end_date') and f.get('normalized_value') is not None]
    current = [f for f in durations if f['end_date'] == report] if report else []
    need(current or None, 'the 10-Q holds no figures for the period it reports')
    start = min(f['start_date'] for f in current)
    length = _days(start, report)
    sd = inp.docs['sources']

    def pick(concepts, end, begin):
        for concept in concepts:
            for i, f in enumerate(facts_in):
                if (f.get('concept') == concept and not f.get('dimensions') and f.get('end_date') and f.get('start_date')
                        and abs(_days(f['end_date'], end)) <= 7 and abs(_days(f['start_date'], begin)) <= 7 and f.get('normalized_value') is not None):
                    return sd.num({'id': src['id']}, 'data', 'inline_facts', i, 'normalized_value'), concept
        return None, None
    from datetime import date, timedelta
    prior_end = (date.fromisoformat(report) - timedelta(days=364)).isoformat()
    prior_start = (date.fromisoformat(start) - timedelta(days=364)).isoformat()
    lines = {}
    for name, concepts, unit in YTD_LINES:
        now, concept = pick(concepts, report, start)
        if now is None:
            continue
        before, _ = pick((concept,), prior_end, prior_start)
        lines[name] = (now, before, unit)
    if 'Revenue' not in lines or lines['Revenue'][1] is None:
        raise Skip('the 10-Q does not report revenue for the period and the same period a year earlier')
    if 'Gross profit' not in lines and 'Cost of revenue' in lines and None not in lines['Cost of revenue'][:2]:
        cost = lines['Cost of revenue']
        lines['Gross profit'] = (lines['Revenue'][0] - cost[0], lines['Revenue'][1] - cost[1], 'usd')
    months = round(length / 30.4)
    period = f'{months} months to {long_date(report)}'
    head = period[:1].upper() + period[1:]
    columns = ['', head, 'Same months a year earlier', 'Change']
    rows, facts = [], []
    when_now, when_cmp = f'in the {period}', f'year on year in the {period}'
    for name in ('Revenue', 'Gross profit', 'Operating profit', 'Net income', 'Diluted EPS', 'Cash from operations', 'Capital expenditure'):
        if name not in lines:
            continue
        now, before, unit = lines[name]
        form = 'usd2' if unit == 'usd_per_share' else 'B1_neg'
        # NetIncomeLoss is attributable to the parent. ProfitLoss would include minority interests.
        label = 'Net income attributable to the parent' if name == 'Net income' else name
        cells = {'': label, head: F(now, form), 'Same months a year earlier': NA, 'Change': NA}
        noun = label.lower() if name != 'Diluted EPS' else 'diluted EPS'
        facts.append(level(noun, now, unit, f'{period}, 10-Q', inp.name, period, noun=noun, when=f'in the {period}'))
        if before is not None:
            cells['Same months a year earlier'] = F(before, form)
            cells['Change'] = F(now / before - 1, 'pct1_signed') if float(before) > 0 and float(now) > 0 else NM
            facts.append(change(noun, before, now, unit, f'{period} against the same months a year earlier, 10-Q', inp.name, 'a year earlier', period,
                                fid=re.sub(r'[^a-z0-9]+', '_', f'{noun} change year to date').strip('_'), noun=noun, when=when_cmp))
        rows.append(table_row(columns, cells))
    for margin, top in (('Gross margin', 'Gross profit'), ('Operating margin', 'Operating profit')):
        if top in lines and None not in lines[top][:2]:
            now, before = lines[top][0] / lines['Revenue'][0], lines[top][1] / lines['Revenue'][1]
            rows.append(table_row(columns, {'': margin, head: F(now, 'pct1'), 'Same months a year earlier': F(before, 'pct1'),
                                            'Change': F(now - before, 'pts1')}))
            facts += [level(margin.lower(), now, 'pct', f'{period}, 10-Q', inp.name, period, when=f'in the {period}'),
                      change(margin.lower(), before, now, 'pct', f'{period} against the same months a year earlier, 10-Q', inp.name, 'a year earlier', period,
                             fid=re.sub(r'[^a-z0-9]+', '_', f'{margin} change year to date'.lower()).strip('_'), when=when_cmp)]
    filed = (src['data'].get('metadata') or {}).get('filingDate')
    return Exhibit('year_to_date', 'The fiscal year to date', form='table', primitive='table',
                   args={'head': columns, 'rows': rows}, data={'columns': columns, 'rows': rows},
                   subtitle=f'The {period} against the same months a year earlier, $B unless stated',
                   source=source_line(inp, [f"{inp.possessive()} quarterly report on Form 10-Q for the period to {long_date(report)}" + (f', filed {long_date(filed)}' if filed else '')
                                            + ', as tagged in the filing'], ['Historicals'],
                                      'Revenue is the total the filing reports; the margins are the period\'s profit over that revenue'
                                      + ('; n.a.: the year-earlier figure is not among the tagged facts the run holds' if any(l[1] is None for l in lines.values()) else '')
                                      + ('; gross profit is not shown: the filing tags neither it nor the cost of revenue' if 'Gross profit' not in lines else '')),
                   sheets=['Historicals'], units='$B', facts=facts)


@builder('price_against_index', 'The share price against the index, at each fiscal year end', 'history')
def price_against_index(inp, ctx):
    if not inp.xd:
        raise Skip('no fiscal-year-end prices were collected')
    if not inp.ixd:
        raise Skip('no index prices were collected (pass index_prices: exhibits.fiscal_year_prices of an index chart)')
    symbol = (inp.records.get('index_prices') or {}).get('symbol') or 'the index'
    index_name = {'^GSPC': 'the S&P 500', 'SPY': 'the S&P 500 (SPY)', '^SPX': 'the S&P 500'}.get(symbol, symbol)
    years = [y for y in inp.years if inp.xd.num('closes', str(y), 'value') is not None and inp.ixd.num('closes', str(y), 'value') is not None]
    if len(years) < 3:
        raise Skip('fewer than three fiscal year ends with both prices')
    years, missing = span(years)
    mine = [inp.xd.num('closes', str(y), 'value') for y in years]
    theirs = [inp.ixd.num('closes', str(y), 'value') for y in years]
    labels = [inp.fy(y) for y in years]
    a0, i0 = mine[0], theirs[0]
    mi = [scaled(v / a0, 100) if v is not None else None for v in mine]
    ti = [scaled(v / i0, 100) if v is not None else None for v in theirs]
    elapsed = years[-1] - years[0]
    win = (labels[0], labels[-1])
    facts = [change('share price', a0, mine[-1], 'usd_per_share', f'fiscal year ends, {win[0]} to {win[1]}', inp.name, win[0], win[1],
                    noun='share price', when=f'from the {win[0]} fiscal year end to the {win[1]} fiscal year end', span=None),
             change('index level', i0, theirs[-1], 'index', f'fiscal year ends, {win[0]} to {win[1]}', index_name, win[0], win[1], subject=None,
                    noun=f'level of {index_name[4:] if index_name.startswith("the ") else index_name}', when=f'from the {win[0]} fiscal year end to the {win[1]} fiscal year end', span=None),
             level('share price growth a year', cagr(a0, mine[-1], elapsed), 'pct', f'compound, {win[0]} to {win[1]} fiscal year ends', inp.name, win[1], window=win,
                   measure='rate', noun='share price', when=f'from the {win[0]} fiscal year end to the {win[1]} fiscal year end'),
             level('index growth a year', cagr(i0, theirs[-1], elapsed), 'pct', f'compound, {win[0]} to {win[1]} fiscal year ends', index_name, win[1], window=win,
                   measure='rate', subject=None, noun=index_name[4:] if index_name.startswith('the ') else index_name,
                   when=f'from the {win[0]} fiscal year end to the {win[1]} fiscal year end'),
             level('share price relative to the index', scaled(mi[-1] / ti[-1], 100), 'index', f'{win[0]} = 100 for both', inp.name, win[1],
                   noun=f'share price relative to {index_name} (both 100 at the {win[0]} fiscal year end)', when=f'at the {win[1]} fiscal year end')]
    cell = lambda v, form: F(v, form) if v is not None else NA
    return Exhibit('price_against_index', 'The share price against the index', primitive='line_chart',
                   args={'x_labels': labels, 'series': [{'name': inp.name, 'values': mi, 'role': 'subject'}, {'name': index_name[:1].upper() + index_name[1:], 'values': ti, 'role': 'context'}],
                         'spec': {'fmt': 'int', 'baseline': 100.0, 'include_zero': False, 'tick_every': 2,
                                  'label': f"{inp.possessive()} share price and {index_name} at each fiscal year end, {win[0]} = 100"}},
                   data={'columns': ['', 'Share price', 'Index level', 'Share price, indexed', 'Index, indexed'],
                         'rows': [[l, cell(m, 'usd2'), cell(t, 'num0'), cell(x, 'num0'), cell(z, 'num0')] for l, m, t, x, z in zip(labels, mine, theirs, mi, ti)]},
                   subtitle=f'Share price and {index_name} at each fiscal year end, {win[0]} = 100; prices only, before dividends' + missing_phrase(inp, missing),
                   source=source_line(inp, ['prices'], ['Historicals'], f'Closes on the fiscal year end or the session before it; {index_name} is {symbol} on Yahoo Finance'),
                   sheets=['Historicals'], units=f'index, {win[0]} = 100', facts=facts)


# ---------------------------------------------------------------- peers
def _peer_rows(inp):
    rows = inp.peers_included()
    if len(rows) < 2 or not any(r.get('ticker') == inp.ticker for r in rows):
        raise Skip('no peer comparison with the company and at least one rival')
    return rows


def _om_latest(inp, c):
    figs = c.get('figures') or {}
    key = 'operating_margin_before_one_time_items' if c.get('one_time_items') else 'operating_margin'
    return inp.p(c['ticker'], 'figures', key, 'value'), bool(c.get('one_time_items'))


@builder('peer_margins_ten_years', "Peers' operating margins ten years apart", 'peers')
def peer_margins_ten_years(inp, ctx):
    rows, facts, data, gains, windows = [], [], [], [], []
    charges = []
    for c in _peer_rows(inp):
        hist = c['history']
        offsets = hist['offsets']
        start_i = next((offsets.index(o) for o in (-10, -9) if o in offsets and hist['operating_margin'][offsets.index(o)] is not None), None)
        # Both ends as reported, on one basis: the latest year includes any one-time items, as ten years earlier does.
        last_i = len(offsets) - 1
        end = inp.p(c['ticker'], 'history', 'operating_margin', last_i) if offsets and hist['operating_margin'][last_i] is not None else None
        adjusted = bool(c.get('one_time_items'))
        if start_i is None or end is None:
            continue
        start = inp.p(c['ticker'], 'history', 'operating_margin', start_i)
        years = -offsets[start_i]
        name = inp.peer_name(c['ticker']) + ('' if years == 10 else f' ({years} years)')
        rows.append({'label': name, 'start': pc(start), 'end': pc(end), 'highlight': c['ticker'] == inp.ticker})
        if adjusted:
            charges.append(inp.peer_name(c['ticker']))
        data.append([name, F(start, 'pct1'), F(end, 'pct1'), F(end - start, 'pts1')])
        facts.append(change('operating margin', start, end, 'pct', f'{years} fiscal years to the latest, as reported', inp.peer_name(c['ticker']), f'{years} years earlier', 'latest fiscal year',
                            when=over_years(years), conditions=['as reported']))
        gains.append((inp.peer_name(c['ticker']), end - start))
        windows.append(years)
    if len(rows) < 2:
        raise Skip('fewer than two companies have margins ten years apart')
    same = len(set(windows)) == 1
    window = over_years(windows[0]) if same else 'over the 9 or 10 fiscal years to its latest fiscal year'
    for which in ('highest', 'lowest'):
        facts.append(extreme('change in operating margin', gains, which, 'pct', 'ten years', 'companies', noun='operating margin', when=window, delta=True,
                             conditions=['as reported']))
    risers = [n for n, g in gains if float(g) >= 0.01]
    if len(risers) == 1:
        facts.append(only('operating margin gain of a point or more', risers[0], f'added at least 1 point of operating margin {window}',
                          'operating margin change', 'companies', count=len(gains)))
    up = [n for n, g in gains if float(g) > 0]
    for claim, test in (('up for every company', lambda g: float(g) > 0), ('down for every company', lambda g: float(g) < 0)):
        froms = sorted({f['from'] for f in facts if f and f['kind'] == 'change'})
        if all(test(g) for _, g in gains):
            fact = {'kind': 'all', 'id': claim.replace(' ', '_'), 'metric': 'operating margin', 'claim': claim, 'entity': None,
                    'from': froms[0] if len(froms) == 1 else ' or '.join(froms), 'to': 'latest fiscal year', 'unit': 'pct',
                    'basis': 'every company in the exhibit'}
            facts.append(ex._frame(fact, {'measure': 'all', 'noun': 'operating margin', 'subject': None, 'when': window}, None, None))
    if len(up) == 1:
        facts.append(only('rise in operating margin', up[0], f'raised its operating margin {window}', 'operating margin change', 'companies', count=len(gains)))
    note = (f'Both years as reported; {", ".join(charges)}: the latest year includes the one-time items the filing separates' if charges else 'Both years as reported')
    return Exhibit('peer_margins_ten_years', "Operating margin ten years earlier and in the latest year", primitive='dot_pair_chart',
                   args={'rows': rows, 'spec': {'fmt': 'pct0', 'value_fmt': 'pct1', 'change_fmt': '{:+.1f} pts', 'start_name': 'Ten years earlier', 'end_name': 'Latest fiscal year',
                                                'label': f'Operating margin ten years earlier and in the latest fiscal year, {inp.name} and peers'}},
                   data={'columns': ['', 'Ten years earlier', 'Latest fiscal year', 'Change'], 'rows': data},
                   subtitle="Operating margin ten fiscal years before each company's latest, and in the latest",
                   source=source_line(inp, ['peers_history'], ['Peers'], note), sheets=['Peers'], units='% of revenue', facts=facts)


GAP_DAYS = 450      # two fiscal years of one company end 364 to 371 days apart; further apart, a year between them has no figure


def _end_day(iso):
    return datetime.date.fromisoformat(str(iso)[:10]).toordinal()


def _month_year(day):
    d = datetime.date.fromordinal(day)
    return f'{MONTHS[d.month - 1]} {d.year}'


def _dated_points(values, ends):
    """[(day the fiscal year ends, margin)] for the years with a figure, oldest first."""
    return [(_end_day(e), v) for v, e in zip(values, ends) if v is not None and e]


def _gaps(points):
    """[(day before, day after)]: the consecutive points of a dated series further apart than a year's end to the next."""
    return [(a, c) for (a, _), (c, _) in zip(points, points[1:]) if c - a > GAP_DAYS]


def _drawn_with_breaks(points):
    """(xs, values, x names) of a dated series with a None between two points a year or more has no figure between, at the middle
    of the gap, so the line is drawn in separate pieces and never joins two years across the years with no figure."""
    xs, values = [], []
    for k, (day, v) in enumerate(points):
        if k and day - points[k - 1][0] > GAP_DAYS:
            xs.append((points[k - 1][0] + day) // 2)
            values.append(None)
        xs.append(day)
        values.append(v)
    return xs, values, [_month_year(x) for x in xs]


@builder('peer_margin_history', "Peers' operating margins over fifteen years", 'peers')
def peer_margin_history(inp, ctx):
    rows = _peer_rows(inp)
    me = next(c for c in rows if c['ticker'] == inp.ticker)
    mine = [pc(inp.p(inp.ticker, 'history', 'operating_margin', i)) if v is not None else None for i, v in enumerate(me['history']['operating_margin'])]
    mine_pts = _dated_points(mine, me['history']['fiscal_year_end'])
    panels, facts, broken = [], [], []
    for c in rows:
        if c['ticker'] == inp.ticker:
            continue
        values = [pc(inp.p(c['ticker'], 'history', 'operating_margin', i)) if v is not None else None for i, v in enumerate(c['history']['operating_margin'])]
        known = [(i, v) for i, v in enumerate(values) if v is not None]
        if len(known) < 3:
            continue
        span = f'{-c["history"]["offsets"][known[0][0]]} years before the latest to the latest'
        peer_pts = _dated_points(values, c['history']['fiscal_year_end'])
        # Each series is drawn against the day its fiscal years end, so two companies whose years end months apart are never
        # drawn as one period. The company's line covers the years that end within the span the peer reports, between the end of the
        # peer's first year and the end of its last, so the two lines and the axis's two labels cover the same stretch of time.
        near = [(d, v) for d, v in mine_pts if peer_pts[0][0] <= d <= peer_pts[-1][0]]
        if len(peer_pts) != len(known) or len(near) < 2:
            continue
        # A year with no figure is a break in the line, never a straight run from the year before to the year after.
        name = inp.peer_name(c['ticker'])
        mxs, mvals, mnames = _drawn_with_breaks(near)
        pxs, pvals, pnames = _drawn_with_breaks(peer_pts)
        for who, points in ((name, peer_pts), (inp.name, near)):
            for a, z in _gaps(points):
                if (who, a, z) not in broken:
                    broken.append((who, a, z))
        panels.append({'title': name, 'kind': 'line', 'x_labels': [_month_year(peer_pts[0][0]), _month_year(peer_pts[-1][0])],
                       'series': [{'name': inp.name, 'values': mvals, 'xs': mxs, 'x_names': mnames, 'role': 'muted', 'width': 1.4, 'label': False},
                                  {'name': name, 'values': pvals, 'xs': pxs, 'x_names': pnames, 'role': 'dark', 'end_text': F(known[-1][1] / 100, 'pct1')}],
                       'spec': {'fmt': 'pct0', 'value_fmt': 'pct1'}})
        back = -c['history']['offsets'][known[0][0]]
        facts.append(change('operating margin', known[0][1] / 100, known[-1][1] / 100, 'pct', span, inp.peer_name(c['ticker']), 'first year', 'latest fiscal year',
                            when=over_years(back), conditions=['as reported']))
    if not panels:
        raise Skip('no peer has three years of operating margin')
    known_i = [i for i, v in enumerate(mine) if v is not None]
    facts.append(change('operating margin', mine[known_i[0]] / 100, mine[known_i[-1]] / 100, 'pct', 'fifteen years to the latest', inp.name, 'first year', 'latest fiscal year',
                        when=over_years(-me['history']['offsets'][known_i[0]]), conditions=['as reported']))
    allv = [float(v) for p in panels for sr in p['series'] for v in sr['values'] if v is not None]
    lo, hi, step = rc.nice_scale(min(0.0, min(allv)), max(allv), 4, True)
    for p in panels:
        p['spec'].update(grid=rc.ticks(lo, hi, step))
    notes = [n for n in (_charges_note(inp, rows), _gaps_note(broken)) if n]
    return Exhibit('peer_margin_history', 'Operating margin over fifteen fiscal years, each peer against the company', primitive='small_multiples',
                   args={'panels': panels, 'spec': {'columns': 3, 'shared_scale': True, 'y_min': lo, 'y_max': hi,
                                                    'label': f'Operating margin over fifteen fiscal years, each peer with {inp.name} behind it'}},
                   data={'columns': ['Company'] + [(f'{-o} year earlier' if o == -1 else f'{-o} years earlier') if o else 'Latest' for o in me['history']['offsets']],
                         'rows': [[inp.peer_name(c['ticker'])] + [F(inp.p(c['ticker'], 'history', 'operating_margin', i), 'pct1') if v is not None else NA
                                                                  for i, v in enumerate(c['history']['operating_margin'])] for c in rows]},
                   subtitle=f"Operating margin, fifteen fiscal years to each company's latest, each drawn at the month its fiscal year ends (the companies' year ends differ); "
                            f"the grey line is {inp.name}'s fiscal years ending within the span the peer reports; a line breaks where a year has no figure",
                   source=source_line(inp, ['peers_history'], ['Peers'], '. '.join(notes) or None), sheets=['Peers'], units='% of revenue', facts=facts)


def _gaps_note(broken):
    """The stretches with no figure, by company: 'Target: no operating margin for the fiscal years between those ending ...'."""
    if not broken:
        return None
    return '; '.join(f'{who}: no operating margin for the fiscal years between those ending {_month_year(a)} and {_month_year(z)}, so its line breaks there'
                     for who, a, z in broken)


def _charges_note(inp, rows):
    named = [inp.peer_name(c['ticker']) for c in rows if c.get('one_time_items')]
    if not named:
        return None
    return f'{", ".join(named)}: every year as reported, the latest including the one-time items its filing separates'


@builder('peer_capex', "Capital expenditure as a share of revenue, against peers", 'peers')
def peer_capex(inp, ctx):
    rows, facts, data, latest = [], [], [], []
    for c in _peer_rows(inp):
        h = c['history']
        o = h['offsets']
        if -5 not in o or h['capital_expenditure_to_revenue'][o.index(-5)] is None or h['capital_expenditure_to_revenue'][-1] is None:
            continue
        a = inp.p(c['ticker'], 'history', 'capital_expenditure_to_revenue', o.index(-5))
        z = inp.p(c['ticker'], 'history', 'capital_expenditure_to_revenue', len(o) - 1)
        first = inp.p(c['ticker'], 'history', 'capital_expenditure_to_revenue', 0) if h['capital_expenditure_to_revenue'][0] is not None else None
        name = inp.peer_name(c['ticker'])
        rows.append({'label': name, 'start': pc(a), 'end': pc(z), 'highlight': c['ticker'] == inp.ticker})
        data.append([name, F(first, 'pct1') if first is not None else NA, F(a, 'pct1'), F(z, 'pct1')])
        facts.append(change('capital expenditure as a share of revenue', a, z, 'pct', 'five fiscal years to the latest', name, 'five years earlier', 'latest fiscal year',
                            when=over_years(5)))
        if first is not None:
            facts.append(change('capital expenditure as a share of revenue', first, z, 'pct', 'fourteen fiscal years to the latest', name, 'fourteen years earlier', 'latest fiscal year',
                                fid=re.sub(r'[^a-z0-9]+', '_', f'{name} capex fourteen years'.lower()).strip('_'), when=over_years(-o[0])))
        latest.append((name, z))
        facts.append(level('capital expenditure as a share of revenue', z, 'pct', 'latest fiscal year', name, 'latest fiscal year', measure='share',
                           part='capital expenditure', of=f"{_poss(name)} revenue", subject=name, **LATEST))
    if len(rows) < 2:
        raise Skip('fewer than two companies have capex five years apart')
    rows.sort(key=lambda r: -float(r['end']))
    facts += [extreme('capital expenditure as a share of revenue', latest, which, 'pct', 'latest fiscal year', 'companies', **LATEST) for which in ('highest', 'lowest')]
    return Exhibit('peer_capex', 'Capital expenditure as a share of revenue', primitive='dot_pair_chart',
                   args={'rows': rows, 'spec': {'fmt': 'pct0', 'value_fmt': 'pct1', 'change_fmt': '{:+.1f} pts', 'start_name': 'Five years earlier', 'end_name': 'Latest fiscal year',
                                                'label': f'Capital expenditure as a share of revenue five years earlier and in the latest fiscal year, {inp.name} and peers'}},
                   data={'columns': ['', 'Fourteen years earlier', 'Five years earlier', 'Latest fiscal year'], 'rows': data},
                   subtitle="Capital expenditure as a share of revenue, five fiscal years before each company's latest and in the latest; the model's Peers sheet also gives fourteen years earlier",
                   source=source_line(inp, ['peers_history'], ['Peers']), sheets=['Peers'], units='% of revenue', facts=facts)


def _poss(name):
    return name + ("'" if name.endswith('s') else "'s")


@builder('peer_return_on_capital_added', 'The return on capital added, against peers', 'peers')
def peer_return_on_capital_added(inp, ctx):
    if inp.is_financial():
        raise Skip('a financial company: its debt is part of operations, so invested capital and the return on it are not meaningful')
    tax = need(inp.v.num('scenarios', 'base', 'cashflows', 0, 'cash_operating_tax'), 'no forecast tax') / inp.v.num('scenarios', 'base', 'cashflows', 0, 'ebit')
    tax = inp.a.num('scenarios', 'base', 'tax_rate') if inp.a and inp.a.num('scenarios', 'base', 'tax_rate') is not None else tax
    rows, facts, data, five = [], [], [], []
    for c in _peer_rows(inp):
        hist = c['history']
        recs = {r['offset']: (i, r) for i, r in enumerate(hist.get('rows') or [])}
        def point(o):
            if o not in recs:
                return None
            i, r = recs[o]
            if r.get('nopat') is None or r.get('nopat_tax_rate') is None or r.get('invested_capital') is None or r.get('revenue') is None:
                return None
            nopat = inp.p(c['ticker'], 'history', 'rows', i, 'nopat') / (1 - inp.p(c['ticker'], 'history', 'rows', i, 'nopat_tax_rate')) * (1 - tax)
            return nopat, inp.p(c['ticker'], 'history', 'rows', i, 'invested_capital'), inp.p(c['ticker'], 'history', 'rows', i, 'revenue')
        def window(end, years):
            a, z = point(end - years), point(end)
            if not a or not z:
                return None, None, None
            added = z[1] - a[1]
            if float(added) <= 0.05 * float(a[1]):
                return None, None, added
            return (z[0] - a[0]) / added, (z[2] - a[2]) / added, added
        r5, s5, d5 = window(0, 5)
        r3, _, _ = window(0, 3)
        r3b, _, _ = window(-1, 3)
        name = inp.peer_name(c['ticker'])
        cell = lambda q: F(q, 'pct0_signed') if q is not None else NM
        data.append([f'**{name}**' if c['ticker'] == inp.ticker else name, F(d5, 'B1_neg') if d5 is not None else NA,
                     F(s5, 'x2') if s5 is not None else NM, cell(r5), cell(r3), cell(r3b)])
        a5, z5 = point(-5), point(0)
        if a5 and z5:
            facts += [change('after-tax operating profit', a5[0], z5[0], 'usd', 'five fiscal years to the latest, at the base case tax rate', name, 'five years earlier', 'latest fiscal year',
                             when=over_years(5), conditions=["at the base case's tax rate"]),
                      change('invested capital', a5[1], z5[1], 'usd', 'five fiscal years to the latest', name, 'five years earlier', 'latest fiscal year', when=over_years(5))]
        for value, label, when in ((r5, 'five years', over_years(5)), (r3, 'three years', over_years(3)),
                                   (r3b, 'three years to a year earlier', 'over the 3 fiscal years to the year before its latest')):
            if value is not None:
                facts.append(level(f'return on capital added, {label}', value, 'pct', f'change in NOPAT at the base case tax rate over the change in invested capital, {label}', name, label,
                                   noun='return on capital added', when=when, conditions=["with NOPAT at the base case's tax rate"]))
        if r5 is not None:
            five.append((name, r5))
    if len(data) < 2:
        raise Skip('fewer than two companies have five years of capital')
    facts.append(level('tax rate applied', tax, 'pct', "the base case's cash operating tax rate", inp.name, noun='tax rate applied to every company', subject=None,
                       tense='present', when='', places=0))
    facts += [extreme('return on capital added, five years', five, which, 'pct', 'five years', 'companies', noun='return on capital added', when=over_years(5),
                      conditions=["with NOPAT at the base case's tax rate"]) for which in ('highest', 'lowest')]
    head = ['', 'Capital added, five years ($B)', 'Revenue added per $1', 'Return on capital added: five years', 'Three years', 'Three years to a year earlier']
    return Exhibit('peer_return_on_capital_added', 'Return on the capital added', form='table', primitive='table',
                   args={'head': head, 'rows': data}, table_spec={'bold_rows': [i for i, r in enumerate(data) if r[0].startswith('**')]},
                   data={'columns': head, 'rows': data},
                   subtitle="Change in after-tax operating profit over the change in invested capital, windows ending in each company's latest fiscal year",
                   source=source_line(inp, ['peers_history'], ['Peers'], "Operating profit with the amortization of acquired intangibles and, where the filing gives its lease discount rate, the interest in operating lease cost added back, "
                                      "taxed at the base case's tax rate for every company" + ('; n.m.: capital fell or grew less than 5%' if prints(data) else '')),
                   sheets=['Peers'], units='%', facts=facts)


PEER_FRAMES = {'Revenue ($B)': {'noun': 'revenue'}, 'Operating margin': {'noun': 'operating margin'},
               'Capex / revenue': {'noun': 'capital expenditure as a share of revenue'}, 'Capital turnover': {'noun': 'capital turnover'},
               'ROIC': {'noun': 'ROIC'},
               'ROIC, five-year average': {'noun': 'ROIC', 'measure': 'average', 'when': over_years(5), 'at': None}}


@builder('peer_economics', 'Business models in figures: the company and its peers', 'peers')
def peer_economics(inp, ctx):
    rows = _peer_rows(inp)
    cols = [('Revenue ($B)', 'revenue', 'B0', 'usd'), ('Operating margin', None, 'pct1', 'pct'),
            ('Capex / revenue', 'capital_expenditure_to_revenue', 'pct1', 'pct'), ('Capital turnover', 'capital_turnover', 'x1', 'x'),
            ('ROIC', 'return_on_invested_capital', 'pct0', 'pct'), ('ROIC, five-year average', 'return_on_invested_capital_five_year_average', 'pct0', 'pct'),
            ('Operating lease interest ($B)', 'operating_lease_interest', 'B1', 'usd')]
    if inp.is_financial():
        # A bank's debt is part of its operations: no invested capital, so no turnover and no ROIC, for it or its peers.
        cols = [c for c in cols if c[1] not in ('capital_turnover', 'return_on_invested_capital', 'return_on_invested_capital_five_year_average')]
    data, facts, by_col = [], [], {c[0]: [] for c in cols}
    adjusted, no_lease_rate = [], []
    for c in rows:
        name = inp.peer_name(c['ticker'])
        line = [f'**{name}**' if c['ticker'] == inp.ticker else name]
        for label, key, form, unit in cols:
            if key is None:
                value, adj = _om_latest(inp, c)
                if adj:
                    adjusted.append(name)
            elif key == 'operating_lease_interest':
                value, reason = inp.peer_history_value(c['ticker'], key)
            else:
                value = inp.p(c['ticker'], 'figures', key, 'value')
            if key == 'operating_lease_interest' and value is None:
                no_lease_rate.append(name)
            if key == 'operating_lease_interest' and value is not None and float(value) > 0:
                # A positive amount never prints as 0.0 beside a positive liability, and one under the threshold never prints at the
                # threshold's own figure (0.05): below $0.05B an amount prints at three decimals, as the note says.
                form = 'B1' if float(value) >= 0.05e9 else 'B3'
            line.append(F(value, form, c['ticker'] == inp.ticker) if value is not None else
                        (f'{NA}: {reason}' if key == 'operating_lease_interest' else NA))
            if value is not None:
                metric = label.replace(' ($B)', '').lower()
                frame = dict(LATEST, **PEER_FRAMES.get(label, {}))
                if key is None and adj:
                    frame['conditions'] = ['before one-time items']
                facts.append(level(metric, value, unit, 'latest fiscal year', name, 'latest fiscal year', **frame))
                by_col[label].append((name, value))
        data.append(line)
    median = (inp.records['peers'].get('median') or {}).get('figures') or {}
    line = ['Median of the peers']
    for label, key, form, unit in cols:
        if key == 'operating_lease_interest':
            line.append(f'{NA}: a median operating lease interest is not reported')
            continue
        key = key or 'operating_margin_before_one_time_items'
        value = inp.pd.num('median', 'figures', key, 'value') if (median.get(key) or {}).get('value') is not None else None
        line.append(F(value, form) if value is not None else NA)
    data.append(line)
    for label, key, _, unit in cols:
        if key == 'operating_lease_interest':
            continue
        metric = label.replace(' ($B)', '').lower()
        frame = {k: v for k, v in dict(LATEST, **PEER_FRAMES.get(label, {})).items() if k in ('noun', 'when', 'at')}
        if label == 'ROIC, five-year average':
            frame['noun'] = 'average ROIC'     # a five-year average is told as one in a rank too
        if key is None and adjusted:
            # Margins on two bases (some before one-time items, some as reported) are not ranked together.
            if len(adjusted) != len(by_col[label]):
                continue
            frame['conditions'] = ['before one-time items']
        for which in ('highest', 'lowest'):
            facts.append(extreme(metric, by_col[label], which, unit, 'latest fiscal year', 'companies', **frame))
        facts.append(rank(metric, by_col[label], inp.name, unit, 'latest fiscal year', 'companies', **frame))
    head = [''] + [c[0] for c in cols]
    note = ('Invested capital and NOPAT by the operating approach of Mauboussin and Callahan (2022), at each year\'s cash tax, with the interest in operating lease cost '
            'added to operating profit at the lease discount rate the filing gives'
            + (f'; {", ".join(no_lease_rate)}: the filing gives no lease discount rate, so nothing is added (n.a. in the cell, with the reason)' if no_lease_rate else '')
            + '; amounts under $0.05B print at three decimals' if not inp.is_financial() else
            'A financial company: its debt is part of operations, so capital turnover and ROIC are not shown')
    if adjusted:
        note += f'; {", ".join(adjusted)}: operating margin before the one-time items the filing separates'
    return Exhibit('peer_economics', 'Business models in figures', form='table', primitive='table',
                   args={'head': head, 'rows': data}, table_spec={'bold_rows': [i for i, r in enumerate(data) if r[0].startswith('**')]},
                   data={'columns': head, 'rows': data}, subtitle='Latest fiscal year of each company',
                   source=source_line(inp, ['peers_both'], ['Peers'], note), sheets=['Peers'], units='mixed', facts=facts)


@builder('margin_turnover', 'After-tax margin against capital turnover, with lines of equal ROIC', 'peers')
def margin_turnover(inp, ctx):
    if inp.is_financial():
        raise Skip('a financial company: its debt is part of operations, so invested capital and its returns are not meaningful')
    points, facts, data, excluded, rois = [], [], [], [], []
    for c in _peer_rows(inp):
        h = c['history']
        last = (h.get('rows') or [{}])[-1]
        roic, turn = inp.p(c['ticker'], 'figures', 'return_on_invested_capital', 'value'), inp.p(c['ticker'], 'figures', 'capital_turnover', 'value')
        name = inp.peer_name(c['ticker'])
        if roic is None or turn is None or float(turn) <= 0:
            continue
        if last.get('return_on_capital_unbounded') or float(turn) > 25:
            excluded.append(name)
            continue
        margin = roic / turn
        points.append({'label': name, 'x': turn, 'y': pc(margin), 'highlight': c['ticker'] == inp.ticker})
        data.append([name, F(turn, 'x1'), F(margin, 'pct1'), F(roic, 'pct1')])
        facts += [level('after-tax operating margin', margin, 'pct', 'NOPAT over revenue, latest fiscal year', name, 'latest fiscal year', **LATEST),
                  level('return on invested capital', roic, 'pct', 'latest fiscal year', name, 'latest fiscal year', **LATEST),
                  level('capital turnover', turn, 'x', 'revenue over average invested capital, latest fiscal year', name, 'latest fiscal year', **LATEST)]
        rois.append((name, roic))
    if len(points) < 2:
        raise Skip('fewer than two companies with bounded returns on capital')
    paths, spec = [], {}
    me = inp.peer(inp.ticker)
    h = me['history']
    idx = [i for i in range(len(h['offsets'])) if h['capital_turnover'][i] is not None and h['return_on_invested_capital'][i] is not None]
    track = [(inp.p(inp.ticker, 'history', 'capital_turnover', i), inp.p(inp.ticker, 'history', 'return_on_invested_capital', i)) for i in idx]
    if len(track) >= 2 and not (h.get('rows') or [{}])[-1].get('return_on_capital_unbounded') and inp.name not in excluded:
        first_t, first_r = track[0]
        back = -h['offsets'][idx[0]]
        by_end = {v: k for k, v in inp.ends.items()}
        end0 = h['fiscal_year_end'][idx[0]]
        points.append({'label': f'{inp.name}, {inp.fy(by_end.get(end0, int(end0[:4])))}', 'x': first_t, 'y': pc(first_r / first_t), 'size': 3.5, 'color': rc.BLUE})
        paths.append({'points': [(first_t, pc(first_r / first_t)), (track[-1][0], pc(track[-1][1] / track[-1][0]))], 'color': '#9cc3ee', 'width': 1.4})
        facts.append(change('capital turnover', first_t, track[-1][0], 'x', f'{back} fiscal years to the latest', inp.name, f'{back} years earlier', 'latest fiscal year',
                            when=over_years(back)))
        facts.append(change('after-tax operating margin', first_r / first_t, track[-1][1] / track[-1][0], 'pct', f'{back} fiscal years to the latest', inp.name, f'{back} years earlier', 'latest fiscal year',
                            when=over_years(back)))
    xs = [float(p['x']) for p in points]
    ys = [float(p['y']) for p in points]
    hi_r = max(float(r) for _, r in rois)
    step = rc.nice_scale(0, hi_r * 100, 4)[2]
    levels = [step * k for k in (1, 2, 3)]
    x_hi = max(xs) * 1.15
    y_hi = max(ys) * 1.25
    curves = []
    for lev in levels:
        pts = [(x / 20.0, lev / (x / 20.0)) for x in range(1, int(x_hi * 20) + 1) if lev / (x / 20.0) <= y_hi]
        if len(pts) >= 2:
            curves.append({'points': pts, 'label': f'ROIC {lev:g}%'})
    facts += [extreme('return on invested capital', rois, which, 'pct', 'latest fiscal year', 'companies', **LATEST) for which in ('highest', 'lowest')]
    note = 'ROIC is the after-tax margin times capital turnover'
    if excluded:
        note += f'; {", ".join(excluded)} left out: invested capital too small for a meaningful return'
    return Exhibit('margin_turnover', 'After-tax margin against capital turnover', primitive='scatter',
                   args={'points': points, 'spec': {'x_fmt': 'x0', 'y_fmt': 'pct0', 'x_min': 0.0, 'x_max': x_hi, 'y_min': 0.0, 'y_max': y_hi, 'curves': curves, 'paths': paths,
                                                    'x_title': 'Revenue per $1 of invested capital', 'y_title': 'After-tax operating margin', 'height': 330,
                                                    'label': f'After-tax operating margin against capital turnover, {inp.name} and peers, with lines of equal return on invested capital'}},
                   data={'columns': ['', 'Capital turnover', 'After-tax operating margin', 'ROIC'], 'rows': data},
                   subtitle=f"After-tax operating margin against capital turnover in the latest fiscal year; dashed lines join points of equal ROIC, and the light line is {inp.possessive()} move over the record",
                   source=source_line(inp, ['peers_both'], ['Peers', 'Historicals'], note), sheets=['Peers', 'Historicals'], units='% and x', facts=facts)


MULTIPLE_WORDS = {'price_to_earnings': ('market value', "its latest fiscal year's net income"),
                  'ev_to_operating_income': ('enterprise value', "its latest fiscal year's operating profit"),
                  'ev_with_leases_to_average_invested_capital': ('enterprise value with operating leases', 'its average invested capital in its latest fiscal year')}


MULTIPLE_RANK_NOUNS = {'price_to_earnings': 'market value over net income', 'ev_to_operating_income': 'enterprise value over operating profit',
                       'ev_with_leases_to_average_invested_capital': 'enterprise value with operating leases over average invested capital'}


# The company's own multiples, at the price or at a value of ours, from one place: the bridge to equity (diluted
# shares, the bridge's net debt and other claims, less nonoperating assets) over the base year's reported figures.
# Exhibit ev_ebitda and the company's rows of peer_multiples both print them from here, so the two cannot disagree.
def subject_ev_at_price(inp, scenario='base'):
    s = lambda f: inp.v.num('scenarios', scenario, f)
    nonop = s('nonoperating_assets') if s('nonoperating_assets') is not None else lift(0.0)
    temporary = inp.p(inp.ticker, 'figures', 'temporary_equity_claims', 'value') if inp.ticker else None
    return inp.price * s('diluted_shares') + s('net_debt') + s('other_equity_claims') + (temporary or lift(0.0)) - nonop


def subject_ev(inp, ctx, method=None, rates='plan'):
    """The enterprise value on a version of the method, base forecast: the model's own, or a recalculated case."""
    if method is None and rates == 'plan':
        return inp.v.num('scenarios', 'base', 'enterprise_value')
    return ctx.cases.value(ctx.spec(method, rates), 'enterprise_value')


def subject_multiple(inp, key, ev, per_share):
    """One of the company's multiples on our bridge, or None when its denominator is not positive (n.m.)."""
    y = inp.base_fy
    if key == 'price_to_earnings':
        # The latest fiscal year's net income, as the peer comparison holds it for every company (else the history's).
        ni = inp.p(inp.ticker, 'figures', 'net_income', 'value') if inp.ticker else None
        num, den = per_share * inp.v.num('scenarios', 'base', 'diluted_shares'), ni if ni is not None else inp.h('net_income', y)
    elif key == 'ev_to_operating_income':
        num, den = ev, inp.h('operating_income', y)
    elif key == 'ev_to_ebitda':
        oi, da = inp.h('operating_income', y), inp.h('depreciation_amortization', y)
        num, den = ev, (oi + da if oi is not None and da is not None else None)
    elif key == 'ev_with_leases_to_average_invested_capital':
        lease = inp.h('operating_lease_liability', y)
        if lease is None and inp.ticker:
            lease = inp.p(inp.ticker, 'figures', 'operating_lease_liabilities', 'value')
        num = ev + abs(lease) if lease is not None else None
        den = inp.p(inp.ticker, 'figures', 'average_invested_capital', 'value') if inp.ticker else None
    else:
        raise ExhibitError(f'no multiple {key}')
    if num is None or den is None or float(den) <= 0 or float(num) <= 0 or float(num / den) > 100:
        return None
    return num / den


MULTIPLE_COLUMNS = (('Market value / net income', 'price_to_earnings'), ('EV / operating profit', 'ev_to_operating_income'),
                    ('EV with operating leases / average invested capital', 'ev_with_leases_to_average_invested_capital'))
# Each peer on its latest balance sheet, as the peer comparison collected it. Operating profit bears the lease cost, so
# it is set against enterprise value without operating leases; invested capital holds the leased assets, so it is set
# against enterprise value with them. (numerator figure, denominator figure, preferred figure)
PEER_MULTIPLE_PARTS = {'price_to_earnings': ('market_value', 'net_income'),
                       'ev_to_operating_income': ('enterprise_value_excluding_operating_leases', 'operating_income_before_one_time_items'),
                       'ev_with_leases_to_average_invested_capital': ('enterprise_value', 'average_invested_capital')}


def peer_multiple(inp, c, key):
    num, den = (inp.p(c['ticker'], 'figures', part, 'value') for part in PEER_MULTIPLE_PARTS[key])
    if key == 'price_to_earnings' and (c.get('multiples') or {}).get(key, {}).get('status') not in (None, 'ok'):
        return None
    if num is None or den is None or float(den) <= 0 or float(num) <= 0 or float(num / den) > 100:
        return None
    return num / den


@builder('peer_multiples', 'Peer multiples, and what the model values imply', 'peers')
def peer_multiples(inp, ctx):
    rows = _peer_rows(inp)
    cols = list(MULTIPLE_COLUMNS)
    if inp.is_financial():
        # A bank's debt is part of its operations: enterprise value is not meaningful, so only the earnings multiple is shown.
        cols = cols[:1]
    data, facts, by_col = [], [], {c[0]: [] for c in cols}
    close = ex.peer_close(inp)
    price_close = f'at the {long_date(inp.price_date)} close'
    adjusted, missing_leases = [], []
    for c in rows:
        name = inp.peer_name(c['ticker'])
        mine = c['ticker'] == inp.ticker
        if not mine and not inp.is_financial():
            figures = c.get('figures') or {}
            reported = (figures.get('operating_income') or {}).get('value')
            before = (figures.get('operating_income_before_one_time_items') or {}).get('value')
            if before is not None and reported is not None and before != reported:
                adjusted.append(name)
            if (figures.get('operating_lease_liabilities') or {}).get('value') is None:
                missing_leases.append(name)
        observed = price_close if mine else ex.peer_close(inp, c)
        line = [f'**{name}**' if mine else name]
        for label, key in cols:
            if mine:
                value = subject_multiple(inp, key, subject_ev_at_price(inp), inp.price)
            else:
                value = peer_multiple(inp, c, key)
            if value is None:
                line.append(NM)
                continue
            line.append(F(value, 'x1' if 'invested' in key else 'x0', mine))
            noun, of = MULTIPLE_WORDS[key]
            facts.append(level(label.lower().replace('operating profit', 'operating income'), value, 'x', f'latest fiscal year, price {observed}', name,
                               'latest fiscal year', measure='ratio', noun=noun, of=of, when=observed))
            by_col[label].append((name, value))
        if not inp.is_financial():
            roic5 = inp.p(c['ticker'], 'figures', 'return_on_invested_capital_five_year_average', 'value')
            line.append(F(roic5, 'pct0', mine) if roic5 is not None else NA)
        om, _ = _om_latest(inp, c)
        line.append(F(om, 'pct1', mine) if om is not None else NA)
        data.append(line)
    ours = [('the standard value', ctx.standard, None, 'plan')]
    if ctx.cases:
        ours.append((f'15% return, {lc(ctx.rates["plan"]["label"])}', ctx.value(0.15), 0.15, 'plan'))
        if 'median' in ctx.rates:
            ours.append((f'15% return, {lc(ctx.rates["median"]["label"])}', ctx.value(0.15, 'median'), 0.15, 'median'))
    for label, value, method, rates in ours:
        ev = subject_ev(inp, ctx, method, rates)
        line = [Txt('{} at {} ({})', inp.name, F(value, 'usd0'), label)]
        for col, key in cols:
            multiple = subject_multiple(inp, key, ev, value)
            if multiple is None:
                line.append(NM)
                continue
            line.append(F(multiple, 'x1' if 'invested' in key else 'x0'))
            noun, of = MULTIPLE_WORDS[key]
            facts.append(level(col.lower().replace('operating profit', 'operating income') + ' at the model value', multiple, 'x',
                               f'{label} on the bridge to equity', inp.name, label,
                               measure='ratio', noun=noun, of=of, when='', tense='present',
                               conditions=[f'at {ex.figure("usd_per_share", value, 0 if abs(float(value)) >= 10 else 2)} a share'] + case_conditions(ctx, method, rates, 'base')))
        data.append(line + [''] * (len(data[0]) - len(line)))
    # The company's figure is on our bridge, each peer's on its own balance sheet: the same measure, ranked together,
    # at each one's latest close (the company's is the price of the valuation, the peers' that of the comparison).
    group_close = close if price_close == close else f'{close} ({inp.possessive()} {price_close})'
    for label, key in cols:
        words = MULTIPLE_RANK_NOUNS[key]
        for which in ('highest', 'lowest'):
            facts.append(extreme(label.lower().replace('operating profit', 'operating income'), by_col[label], which, 'x', 'latest fiscal year', 'companies',
                                 noun=words, when=group_close))
        facts.append(rank(label.lower().replace('operating profit', 'operating income'), by_col[label], inp.name, 'x', 'latest fiscal year', 'companies',
                          noun=words, when=group_close))
    head = [''] + [c[0] for c in cols] + ([] if inp.is_financial() else ['ROIC, five-year average']) + ['Operating margin']
    note = (f"{inp.possessive()} rows use price or value times diluted shares over {inp.fy(inp.base_fy)} net income. "
            "Enterprise value adds net debt and other claims and subtracts nonoperating assets. Its operating multiple uses "
            "reported operating profit. Peer multiples use outstanding shares and each latest balance sheet. "
            "Operating multiples exclude operating lease debt and use peer profit before identified one-time items. "
            "The invested-capital multiple includes operating lease debt"
            + (". Adjusted peer operating profit differs from reported for " + ", ".join(adjusted) if adjusted else "")
            + (". Missing operating lease figures for " + ", ".join(missing_leases) if missing_leases else "")
            + (f". {inp.possessive()} market row uses its price at the {long_date(inp.price_date)} close" if price_close != close else '')
            + (". n.m.: an input is missing, a value is nonpositive or the multiple exceeds 100x" if prints(data) else ''))
    if inp.is_financial():
        note = (f'A financial company: enterprise value and invested capital are not meaningful, so only the earnings multiple is shown. '
                f'{inp.possessive()} rows use price or value times diluted shares over its {inp.fy(inp.base_fy)} net income'
                + (". n.m.: an input is missing, a value is nonpositive or the multiple exceeds 100x" if prints(data) else ''))
    return Exhibit('peer_multiples', 'What the market pays, and what the model values imply', form='table', primitive='table',
                   args={'head': head, 'rows': data}, table_spec={'bold_rows': [i for i, r in enumerate(data) if isinstance(r[0], str) and r[0].startswith('**')]},
                   data={'columns': head, 'rows': data},
                   subtitle=f'Latest fiscal year; peer prices {close}',
                   source=source_line(inp, ['peers', 'model'], ['Peers'], note), sheets=['Peers'], units='x', facts=facts)


MULTIPLE_PARTS = {'price_to_earnings': ('market_value', 'net_income'),
                  'ev_to_operating_income_before_one_time_items': ('enterprise_value', 'operating_income_before_one_time_items'),
                  'ev_to_invested_capital': ('enterprise_value', 'invested_capital'),
                  'ev_to_average_invested_capital': ('enterprise_value', 'average_invested_capital')}


# ---------------------------------------------------------------- the forecast
_STOP = {'and', 'the', 'of', 'other'}


def _letters(text, stop=False):
    words = re.findall(r'[a-z]+', text.lower())
    return ''.join(w for w in words if not (stop and w in _STOP))


def component_label(inp, ctx, name):
    """A forecast component's name as the filings spell its segment, else its own words."""
    for s in ctx.segments or []:
        if _letters(name) == _letters(s['label']) or _letters(name, True) == _letters(s['label'], True):
            return s['label']
    for s in ctx.segments or []:
        if len(_letters(s['label'], True)) >= 4 and _letters(name, True).startswith(_letters(s['label'], True)):
            return s['label']
    from .evidence_tables import filing_spelling
    words = name.replace('_', ' ').strip()
    words = filing_spelling(words, inp.text) if inp.text else words
    return words[:1].upper() + words[1:]


def _operating(inp):
    of = inp.records['valuation'].get('operating_forecasts') or {}
    if of.get('earnings_mode') != 'gross_profit_less_expenses' or not of.get('components'):
        return None
    return of


def _base_year_margins(inp):
    y = inp.base_fy
    rev, oi = inp.h('revenue', y), inp.h('operating_income', y)
    cor = inp.h('cost_of_revenue', y)
    gross = rev - cor if (rev is not None and cor is not None) else inp.h('gross_profit', y)
    if rev is None or oi is None:
        raise Skip('base-year revenue or operating income missing from the history')
    return rev, gross, oi


def _base_revenue(inp):
    value = inp.a.num('actuals', 'revenue') if inp.a else None
    return value if value is not None else inp.cf('base', 1, 'revenue') / (1 + inp.cf('base', 1, 'revenue_growth'))


@builder('scenarios', 'The three scenarios, and where each margin comes from', 'valuation')
def scenarios(inp, ctx):
    n = need(inp.horizon or None, 'no forecast')
    rev0 = _base_revenue(inp)
    rev_h, gross0, oi0 = _base_year_margins(inp)
    of = _operating(inp)
    head = ['', f'{inp.fy(inp.base_fy)} actual'] + [SCENARIO_NAMES[s] for s in SCENARIOS]
    rows, facts = [], []
    growth = {s: cagr(rev0, inp.cf(s, n, 'revenue'), n) for s in SCENARIOS}
    rows.append([f'Revenue growth a year, {inp.forecast_fy(1)} to {inp.forecast_fy(n)}', NA] + [F(growth[s], 'pct1') for s in SCENARIOS])
    f0, fn = inp.fy(inp.base_fy), inp.forecast_fy(n)
    sc = lambda s: dict(PRESENT, conditions=[SCENARIO_PHRASE[s]], subject=inp.name)
    for s in SCENARIOS:
        facts.append(level('revenue growth a year', growth[s], 'pct', f'compound, {f0} to {fn}', SCENARIO_NAMES[s], fn, window=(f0, fn),
                           **dict(sc(s), measure='rate', noun='revenue')))
        facts[-1]['period'] = fn
    if of:
        for idx, comp in enumerate(of['components']):
            name, label = comp['name'], component_label(inp, ctx, comp['name'])
            path = lambda s, field: inp.v.num('operating_forecasts', 'scenarios', s, 'cashflows', n - 1, 'components', name, field)
            gms = {s: path(s, 'gross_margin') for s in SCENARIOS}
            if all(float(g) >= 0.9 for g in gms.values()):
                rows.append([f'{label}, revenue ($B)', F(inp.v.num('operating_forecasts', 'components', idx, 'base_revenue'), 'B1')] + [F(path(s, 'revenue'), 'B1') for s in SCENARIOS])
                # A fee line ("Membership and other income") is the company's line, named in lower case; a segment keeps its name.
                prose = ex._prose_label(label, [], inp)
                owner = dict(subject=inp.name, noun=prose) if prose != label else dict(subject=label, noun='revenue')
                facts += [level(f'{label} revenue', path(s, 'revenue'), 'usd', f'{SCENARIO_NAMES[s].lower()} case, {fn}', SCENARIO_NAMES[s], fn,
                                **dict(sc(s), **owner)) for s in SCENARIOS]
            else:
                rows.append([f'{label} gross margin', NA] + [F(gms[s], 'pct1') for s in SCENARIOS])
                facts += [level(f'{label} gross margin', gms[s], 'pct', f'{SCENARIO_NAMES[s].lower()} case, {fn}', SCENARIO_NAMES[s], fn,
                                **dict(sc(s), subject=label, noun='gross margin')) for s in SCENARIOS]
        cf = lambda s, field: inp.v.num('operating_forecasts', 'scenarios', s, 'cashflows', n - 1, field)
        if gross0 is not None:
            rows.append(['Company gross margin', F(gross0 / rev_h, 'pct1')] + [F(cf(s, 'gross_profit') / cf(s, 'revenue'), 'pct1') for s in SCENARIOS])
            rows.append(['Operating expenses / revenue', F((gross0 - oi0) / rev_h, 'pct1')] + [F(cf(s, 'operating_expenses') / cf(s, 'revenue'), 'pct1') for s in SCENARIOS])
            facts += [level('gross margin', cf(s, 'gross_profit') / cf(s, 'revenue'), 'pct', f'{fn}', SCENARIO_NAMES[s], fn, **sc(s)) for s in SCENARIOS]
            kept_row = ['Share of the gross profit gain kept', NA]
            for s in SCENARIOS:
                gain = cf(s, 'gross_profit') - cf(s, 'revenue') * (gross0 / rev_h)
                added = inp.cf(s, n, 'ebit') - cf(s, 'revenue') * (oi0 / rev_h)
                if float(gain) > 0 and 0 <= float(added / gain) <= 1:
                    kept_row.append(F(added / gain, 'pct0'))
                    facts.append(level('share of the gross profit gain kept', added / gain, 'pct',
                                       f'{fn} operating profit above the {f0} margin over gross profit above the {f0} gross margin',
                                       SCENARIO_NAMES[s], fn, **dict(sc(s), measure='share', part=f'the operating profit added above the {f0} operating margin',
                                                                     of=f'the gross profit added above the {f0} gross margin')))
                else:
                    kept_row.append(NM)
                facts.append(level('added operating profit', added, 'usd', f'{fn} operating profit above the {f0} margin on the same revenue', SCENARIO_NAMES[s], fn,
                                   **dict(sc(s), measure='effect', subject=None, noun=f'the operating margin change from {f0}', on=f"{inp.possessive()} operating profit in {fn}",
                                          when='')))
            pending_kept = kept_row
    rows.append([f'**Operating margin, {inp.forecast_fy(n)}**', F(oi0 / rev_h, 'pct1', True)] + [F(inp.cf(s, n, 'ebit_margin'), 'pct1', True) for s in SCENARIOS])
    if of and gross0 is not None:
        rows.append(pending_kept)
    if not of:
        rows.append([f'Revenue growth, {inp.forecast_fy(1)}', NA] + [F(inp.cf(s, 1, 'revenue_growth'), 'pct1') for s in SCENARIOS])
    rows.append(['Value per share', NA] + [F(inp.v.num('scenarios', s, 'per_share_value'), 'usd0') for s in SCENARIOS])
    rows.append(['Value as a share of the price', NA] + [F(inp.v.num('scenarios', s, 'per_share_value') / inp.price, 'pct0') for s in SCENARIOS])
    facts.append(level('operating margin', oi0 / rev_h, 'pct', f'reported, {f0}', inp.name, f0, tense='past'))
    for s in SCENARIOS:
        facts.append(change('operating margin', oi0 / rev_h, inp.cf(s, n, 'ebit_margin'), 'pct', f'{f0} reported to {fn}, {SCENARIO_NAMES[s].lower()} case',
                            SCENARIO_NAMES[s], f0, fn, **sc(s)))
        value_case = dict(sc(s), conditions=case_conditions(ctx, None, 'plan', s), when='')
        facts += [level('operating margin', inp.cf(s, n, 'ebit_margin'), 'pct', f'{SCENARIO_NAMES[s].lower()} case, {fn}', SCENARIO_NAMES[s], fn, **sc(s)),
                  level('value per share', inp.v.num('scenarios', s, 'per_share_value'), 'usd_per_share', f'{SCENARIO_NAMES[s].lower()} case', SCENARIO_NAMES[s], **value_case),
                  level('value as a share of the price', inp.v.num('scenarios', s, 'per_share_value') / inp.price, 'pct', f'{SCENARIO_NAMES[s].lower()} case', SCENARIO_NAMES[s],
                        **dict(value_case, measure='share', part='the value per share', of=f'the {long_date(inp.price_date)} share price', link='be'))]
    facts.append(level('share price', inp.price, 'usd_per_share', f'{long_date(inp.price_date)} close', inp.name, tense='present', when=f'at the {long_date(inp.price_date)} close'))
    return Exhibit('scenarios', 'The three scenarios', form='table', primitive='table',
                   args={'head': head, 'rows': rows}, table_spec={'bold_rows': [i for i, r in enumerate(rows) if r[0].startswith('**')]},
                   data={'columns': head, 'rows': rows},
                   subtitle=f'Three scenarios in {inp.forecast_fy(n)}, and where each margin comes from' if of else f'Three scenarios in {inp.forecast_fy(n)}',
                   source=source_line(inp, ['model', 'filings'], ['Inputs', 'Cases', 'Historicals'],
                                      ('Each business line uses its own revenue for gross margin. The company uses consolidated revenue'
                                       + ('; n.m.: operating expenses fall as a share of revenue, so the added operating profit is more than the gross profit gain (or there is no gain)'
                                          if prints(rows) else '')
                                       + '; the scenarios carry no odds') if of else 'The scenarios carry no odds'),
                   sheets=['Inputs', 'Cases', 'Historicals'], units='mixed', facts=facts)


@builder('base_case_added_profit', "What the base case adds to operating profit, by source", 'valuation')
def base_case_added_profit(inp, ctx):
    of = _operating(inp)
    n = need(inp.horizon or None, 'no forecast')
    if not of:
        return _added_profit_company(inp, ctx)
    rev0, gross0, oi0 = _base_year_margins(inp)
    need(gross0, 'base-year gross profit missing')
    rev_n = inp.cf('base', n, 'revenue')
    cfp = lambda t, *path: inp.v.num('operating_forecasts', 'scenarios', 'base', 'cashflows', t - 1, *path)
    items, facts, data, gross_gain, small = [], [], [], None, None
    mix = -(rev_n * (gross0 / rev0))
    for comp in of['components']:
        name, label = comp['name'], component_label(inp, ctx, comp['name'])
        r_n = cfp(n, 'components', name, 'revenue')
        g1, gn = cfp(1, 'components', name, 'gross_margin'), cfp(n, 'components', name, 'gross_margin')
        effect = r_n * (gn - g1)
        mix = mix + r_n * g1
        if abs(float(effect)) >= 0.0005 * float(rev_n):
            items.append({'label': f'{label}: gross margin, {inp.forecast_fy(1)} to {inp.forecast_fy(n)}', 'value': b(effect)})
        else:
            # Too small to draw alone, but still part of the total: pooled below so the bars add up.
            small = effect if small is None else small + effect
        data.append([label, F(g1, 'pct1'), F(gn, 'pct1'), F(effect, 'B1_neg')])
        facts.append(level(f'{label} gross margin effect', effect, 'usd', f'{inp.forecast_fy(n)} revenue times the gross margin change from {inp.forecast_fy(1)}', label, inp.forecast_fy(n),
                           measure='effect', subject=None, noun=f"{_poss(label)} gross margin change from {inp.forecast_fy(1)} to {inp.forecast_fy(n)}",
                           on=f"{inp.possessive()} operating profit in {inp.forecast_fy(n)}", when='', conditions=[SCENARIO_PHRASE['base']], tense='present'))
        gross_gain = effect if gross_gain is None else gross_gain + effect
    if small is not None and float(small) != 0:
        items.append({'label': f'Other business lines, gross margin, {inp.forecast_fy(1)} to {inp.forecast_fy(n)}', 'value': b(small)})
    gross_gain = gross_gain + mix
    gm1 = cfp(1, 'gross_profit') / cfp(1, 'revenue')
    step = rev_n * (gm1 - gross0 / rev0)
    mix_only = mix - step
    opex = -(cfp(n, 'operating_expenses') - rev_n * ((gross0 - oi0) / rev0))
    total = gross_gain + opex
    check = inp.cf('base', n, 'ebit') - rev_n * (oi0 / rev0)
    if abs(float(total) - float(check)) > 1e6:
        raise Skip('the segment gross profits do not add up to the forecast operating profit')
    items = ([{'label': f'Gross margin step into {inp.forecast_fy(1)}', 'value': b(step)}] + items +
             [{'label': 'Mix of business lines growing at different rates', 'value': b(mix_only)}, {'label': 'Operating expenses', 'value': b(opex)},
              {'label': f'Added operating profit, {inp.forecast_fy(n)}', 'value': b(check), 'kind': 'total'}])
    data += [[f'Gross margin step into {inp.forecast_fy(1)}', F(gross0 / rev0, 'pct1'), F(gm1, 'pct1'), F(step, 'B1_neg')],
             ['Mix of business lines growing at different rates', '', '', F(mix_only, 'B1_neg')], ['Operating expenses', '', '', F(opex, 'B1_neg')],
             ['**Added operating profit**', '', '', F(check, 'B1_neg', True)]]
    f0, f1, fn = inp.fy(inp.base_fy), inp.forecast_fy(1), inp.forecast_fy(n)
    on = f"{inp.possessive()} operating profit in {fn}"
    eff = lambda noun, target=on: dict(measure='effect', subject=None, noun=noun, on=target, when='', conditions=[SCENARIO_PHRASE['base']], tense='present')
    # The changes against base-year margins are effects in the last forecast year, not changes from the base year: a
    # change fact would read as operating profit rising from FY2026 to FY2036, which is a different figure.
    facts += [level('added operating profit', check, 'usd', f'{fn} operating profit above the {f0} margin on the same revenue', inp.name, fn,
                    **eff(f'the operating margin change from {f0}')),
              level('gross profit gain', gross_gain, 'usd', f'{fn} gross profit above the {f0} gross margin on the same revenue', inp.name, fn,
                    **eff(f'the gross margin change from {f0}', f"{inp.possessive()} gross profit in {fn}")),
              level('operating expense effect', opex, 'usd', f'{fn} operating expenses beyond the {f0} expense ratio', inp.name, fn,
                    **eff(f'the change in operating expenses as a share of revenue from {f0}')),
              level('gross margin step into the first forecast year', step, 'usd', f'{fn} revenue times the company gross margin change from {f0} to {f1}', inp.name, f1,
                    **eff(f'the gross margin step from {f0} to {f1}')),
              level('mix effect', mix_only, 'usd', 'business lines growing at different rates at their first-year gross margins', inp.name, fn,
                    **eff('the mix of business lines growing at different rates'))]
    if float(gross_gain) > 0 and 0 <= float(check / gross_gain) <= 1:
        facts.append(level('share of the gross profit gain kept', check / gross_gain, 'pct', 'added operating profit over the gross profit gain', inp.name, fn,
                           measure='share', part=f'the operating profit added above the {f0} operating margin', of=f'the gross profit added above the {f0} gross margin',
                           when=f'in {fn}', conditions=[SCENARIO_PHRASE['base']], tense='present'))
    return Exhibit('base_case_added_profit', 'What the base case adds to operating profit', primitive='waterfall',
                   args={'items': items, 'spec': {'fmt': 'usdB1_signed', 'label': f"{inp.possessive()} base-case operating profit in {inp.forecast_fy(n)} above what {inp.fy(inp.base_fy)} margins would give, by source, in billions of dollars"}},
                   data={'columns': ['', f'Gross margin, {inp.forecast_fy(1)}', f'Gross margin, {inp.forecast_fy(n)}', 'Effect ($B)'], 'rows': data},
                   subtitle=f'Operating profit in {inp.forecast_fy(n)} above what {inp.fy(inp.base_fy)} margins would give on the same revenue, $B',
                   source=source_line(inp, ['model', 'filings'], ['Inputs', 'Historicals'],
                                      "The first bar is the company gross margin change into the first forecast year; each business line contributes its last-year revenue times its gross margin change after that; mix is the rest of the gross profit gain"),
                   sheets=['Inputs', 'Historicals'], units='$B', facts=facts)


def _added_profit_company(inp, ctx):
    """For a plan not built by segment: operating profit in the last forecast year against the base year, by source, at company level."""
    n = inp.horizon
    rev0, _, oi0 = _base_year_margins(inp)
    m0 = oi0 / rev0
    rev_n, ebit_n = inp.cf('base', n, 'revenue'), inp.cf('base', n, 'ebit')
    growth = (rev_n - rev0) * m0
    margin = rev_n * (inp.cf('base', n, 'ebit_margin') - m0)
    items = [{'label': f'Operating profit, {inp.fy(inp.base_fy)}', 'value': b(oi0), 'kind': 'total'},
             {'label': f'Revenue growth at the {inp.fy(inp.base_fy)} margin', 'value': b(growth)},
             {'label': f'Operating margin change on {inp.forecast_fy(n)} revenue', 'value': b(margin)},
             {'label': f'Operating profit, {inp.forecast_fy(n)}', 'value': b(ebit_n), 'kind': 'total'}]
    f0, f1 = inp.fy(inp.base_fy), inp.forecast_fy(n)
    base = dict(conditions=[SCENARIO_PHRASE['base']], tense='present')
    rise = f"the rise in {inp.possessive()} operating profit from {f0} to {f1}"
    facts = [level('operating profit', oi0, 'usd', f'reported, {f0}', inp.name, f0, tense='past'),
             level('operating profit', ebit_n, 'usd', f'base case, {f1}', inp.name, f1, **base),
             level('operating profit from revenue growth at the base-year margin', growth, 'usd', f'added revenue, {f0} to {f1}, at the {f0} margin', inp.name, f1,
                   measure='effect', subject=None, noun=f'revenue growth at the {f0} operating margin', on=f"{inp.possessive()} operating profit from {f0} to {f1}", when='', **base),
             level('added operating profit', margin, 'usd', f'{f1} operating profit above the {f0} margin on the same revenue', inp.name, f1,
                   measure='effect', subject=None, noun=f'the operating margin change from {f0}', on=f"{inp.possessive()} operating profit in {f1}", when='', **base),
             change('operating margin', m0, inp.cf('base', n, 'ebit_margin'), 'pct', f'{f0} reported to {f1}, base case', inp.name, f0, f1, **base)]
    if float(growth + margin) > 0:
        facts.append(level('share of the added operating profit from the margin', margin / (growth + margin), 'pct', f'{f0} to {f1}, base case', inp.name, f1,
                           measure='share', part='the operating margin change', of=rise, when='', **base))
    data = [[f'Operating profit, {f0}', F(oi0, 'B1_neg')], [f'Revenue growth at the {f0} margin', F(growth, 'B1_neg')],
            [f'Operating margin change on {f1} revenue', F(margin, 'B1_neg')], [f'**Operating profit, {f1}**', F(ebit_n, 'B1_neg', True)]]
    return Exhibit('base_case_added_profit', 'What the base case adds to operating profit', primitive='waterfall',
                   args={'items': items, 'spec': {'fmt': 'usdB1_signed', 'label': f"{inp.possessive()} base-case operating profit from {f0} to {f1}, by source, in billions of dollars"}},
                   data={'columns': ['', 'Effect ($B)'], 'rows': data},
                   subtitle=f'Operating profit from {f0} to {f1} in the base case: revenue growth at the {f0} margin, then the margin change, $B',
                   source=source_line(inp, ['model', 'filings'], ['Inputs', 'Historicals'],
                                      'The forecast is of the operating margin of the whole company, not segment gross margins and expenses, so the split is at company level',
                                      span=[inp.base_fy]),
                   sheets=['Inputs', 'Historicals'], units='$B', facts=facts)


@builder('growth_contribution', "Each segment's contribution to the base case's revenue growth", 'valuation')
def growth_contribution(inp, ctx):
    of = need(_operating(inp), 'the forecast is not built by segment')
    n = inp.horizon
    comps = of['components']
    if len(comps) < 2:
        raise Skip('the forecast has one component')
    prev_total = _base_revenue(inp)
    prev = {c['name']: inp.v.num('operating_forecasts', 'components', i, 'base_revenue') for i, c in enumerate(comps)}
    series = {c['name']: [] for c in comps}
    for t in range(1, n + 1):
        total = inp.cf('base', t, 'revenue')
        for c in comps:
            r = inp.v.num('operating_forecasts', 'scenarios', 'base', 'cashflows', t - 1, 'components', c['name'], 'revenue')
            series[c['name']].append(scaled((r - prev[c['name']]) / prev_total, 100))
            prev[c['name']] = r
        prev_total = total
    first = {c['name']: inp.v.num('operating_forecasts', 'components', i, 'base_revenue') for i, c in enumerate(comps)}
    gain = inp.cf('base', n, 'revenue') - _base_revenue(inp)
    shares, facts = [], []
    roles = ['subject', 'context', 'light', 'contrast', 'dark', 'pale']
    for c in comps:
        label = component_label(inp, ctx, c['name'])
        # A segment keeps its name; a revenue line of the forecast ("Membership and other income") is the company's line.
        is_segment = any(label == seg['label'] for seg in ctx.segments or [])
        prose = label if is_segment else ex._prose_label(label, [], inp)
        r_n = inp.v.num('operating_forecasts', 'scenarios', 'base', 'cashflows', n - 1, 'components', c['name'], 'revenue')
        share = (r_n - first[c['name']]) / gain
        shares.append((prose, share))
        win = (inp.fy(inp.base_fy), inp.forecast_fy(n))
        base = dict(conditions=[SCENARIO_PHRASE['base']], tense='present')
        owner = dict(noun='revenue') if prose == label else dict(subject=inp.name, noun=prose)
        facts += [level('share of revenue growth', share, 'pct', f'{win[0]} to {win[1]}, base case', label, inp.forecast_fy(n), window=win, measure='share', part=prose,
                        of=f"{inp.possessive()} revenue growth", **base)]
        if compoundable(first[c['name']], r_n):
            facts.append(level('revenue growth a year', cagr(first[c['name']], r_n, n), 'pct', f'compound, {win[0]} to {win[1]}, base case', label, window=win,
                               measure='rate', **dict(owner, **base)))
    facts += [extreme('share of revenue growth', shares, which, 'pct', 'base case', 'components', noun=f"share of {inp.possessive()} revenue growth",
                      when=f'from {inp.fy(inp.base_fy)} to {inp.forecast_fy(n)}', conditions=[SCENARIO_PHRASE['base']], tense='present') for which in ('highest', 'lowest')]
    return Exhibit('growth_contribution', "Contribution to revenue growth by segment, base case", primitive='column_chart',
                   args={'categories': [inp.forecast_fy(t) for t in range(1, n + 1)],
                         'series': [{'name': component_label(inp, ctx, c['name']), 'values': series[c['name']], 'role': roles[i % len(roles)]} for i, c in enumerate(comps)],
                         'spec': {'stacked': True, 'fmt': '{:.0f}%', 'label_fmt': '{:.1f} pts', 'total_fmt': '{:.1f}%', 'labels': 'none', 'legend': True,
                                  'label': f"Contribution of each segment to {inp.possessive()} revenue growth in the base case, in percentage points"}},
                   data={'columns': ['Segment'] + [inp.forecast_fy(t) for t in range(1, n + 1)],
                         'rows': [[component_label(inp, ctx, c['name'])] + [F(v * 0.01, 'pct1') for v in series[c['name']]] for c in comps]},
                   subtitle='Contribution to revenue growth by segment, in percentage points; base case',
                   source=source_line(inp, ['model'], ['Inputs']), sheets=['Inputs'], units='percentage points', facts=facts)


@builder('nopat_split', 'After-tax operating profit split into net new investment and free cash flow', 'valuation')
def nopat_split(inp, ctx):
    n = need(inp.horizon or None, 'no forecast')
    years = list(range(1, n + 1))
    fc = [b(inp.cf('base', t, 'fcff')) for t in years]
    rv = [b(inp.cf('base', t, 'net_reinvestment')) for t in years]
    facts = []
    base = dict(conditions=[SCENARIO_PHRASE['base']], tense='present')
    for t in (1, n):
        nopat, reinv = inp.cf('base', t, 'nopat'), inp.cf('base', t, 'net_reinvestment')
        ft = inp.forecast_fy(t)
        facts += [level('NOPAT', nopat, 'usd', f'base case, {ft}', inp.name, ft, **base),
                  level('net new investment', reinv, 'usd', f'base case, {ft}', inp.name, ft, **base),
                  level('free cash flow to the firm', inp.cf('base', t, 'fcff'), 'usd', f'base case, {ft}', inp.name, ft, **base),
                  level('share of NOPAT reinvested', reinv / nopat, 'pct', f'base case, {ft}', inp.name, ft, measure='share', part='net new investment',
                        of=f"{inp.possessive()} NOPAT", **base)]
    facts.append(change('free cash flow to the firm', inp.cf('base', 1, 'fcff'), inp.cf('base', n, 'fcff'), 'usd', 'base case', inp.name, inp.forecast_fy(1), inp.forecast_fy(n), **base))
    facts.append(change('share of NOPAT reinvested', inp.cf('base', 1, 'net_reinvestment') / inp.cf('base', 1, 'nopat'), inp.cf('base', n, 'net_reinvestment') / inp.cf('base', n, 'nopat'),
                        'pct', 'base case', inp.name, inp.forecast_fy(1), inp.forecast_fy(n), **base))
    return Exhibit('nopat_split', 'NOPAT split into net new investment and free cash flow', primitive='column_chart',
                   args={'categories': [inp.forecast_fy(t) for t in years],
                         'series': [{'name': 'Free cash flow', 'values': fc, 'role': 'subject'}, {'name': 'Net new investment', 'values': rv, 'role': 'context'}],
                         'spec': {'stacked': True, 'fmt': '${:,.0f}', 'label_fmt': '${:,.1f}B', 'total_fmt': '${:,.0f}B', 'labels': 'auto', 'legend': True,
                                  'label': f"{inp.possessive()} base-case NOPAT split into net new investment and free cash flow, in billions of dollars"}},
                   data={'columns': ['', 'NOPAT', 'Net new investment', 'Free cash flow'],
                         'rows': [[inp.forecast_fy(t), F(inp.cf('base', t, 'nopat'), 'B1'), F(inp.cf('base', t, 'net_reinvestment'), 'B1_neg'), F(inp.cf('base', t, 'fcff'), 'B1_neg')] for t in years]},
                   subtitle='Base-case NOPAT split into net new investment and free cash flow, $B',
                   source=source_line(inp, ['model'], ['DCF'], 'Net new investment is the added revenue divided by the sales-to-capital assumption'),
                   sheets=['DCF'], units='$B', facts=facts)


@builder('fcff_forecast', 'The forecast, from revenue to free cash flow', 'valuation')
def fcff_forecast(inp, ctx):
    n = need(inp.horizon or None, 'no forecast')
    rev0, _, oi0 = _base_year_margins(inp)
    years = list(range(1, n + 1))
    head = ['$B unless stated', f'{inp.fy(inp.base_fy)} actual'] + [inp.forecast_fy(t) for t in years]
    c = lambda t, f: inp.cf('base', t, f)
    rows = [['Revenue', F(rev0, 'B1')] + [F(c(t, 'revenue'), 'B1') for t in years],
            ['Revenue growth', NA] + [F(c(t, 'revenue_growth'), 'pct1') for t in years],
            ['Operating margin', F(oi0 / rev0, 'pct1')] + [F(c(t, 'ebit_margin'), 'pct1') for t in years],
            ['Operating profit', F(oi0, 'B1')] + [F(c(t, 'ebit'), 'B1') for t in years],
            ['Cash operating tax', NA] + [F(-c(t, 'cash_operating_tax'), 'B1_neg') for t in years],
            ['**NOPAT**', NA] + [F(c(t, 'nopat'), 'B1', True) for t in years],
            ['Net new investment', NA] + [F(-c(t, 'net_reinvestment'), 'B1_neg') for t in years],
            ['**Free cash flow to the firm**', NA] + [F(c(t, 'fcff'), 'B1_neg', True) for t in years],
            ['Discount rate', NA] + [F(c(t, 'discount_rate'), 'pct2') for t in years],
            ['Discount factor', NA] + [F(c(t, 'discount_factor'), 'num3') for t in years]]
    if c(1, 'counted_fraction') is not None:
        # The first year is counted for the part still ahead of the valuation date: present value is free cash flow
        # times the factor times this share, so the row lets the reader rebuild it.
        rows.append(['Share of the year counted', NA] + [F(c(t, 'counted_fraction'), 'num3') if c(t, 'counted_fraction') is not None else NA for t in years])
    rows.append(['Present value of free cash flow', NA] + [F(c(t, 'pv_fcff'), 'B1_neg') for t in years])
    base = dict(conditions=[SCENARIO_PHRASE['base']], tense='present')
    facts = [level('present value of the forecast cash flows', inp.v.num('scenarios', 'base', 'pv_forecast_fcff'), 'usd', 'base case', inp.name,
                   noun=f'present value of the cash flows from {inp.forecast_fy(1)} to {inp.forecast_fy(n)}', **base),
             level('discount rate', c(1, 'discount_rate'), 'pct', f'{inp.forecast_fy(1)}', inp.name, inp.forecast_fy(1), **base),
             level('discount rate', c(n, 'discount_rate'), 'pct', f'{inp.forecast_fy(n)}', inp.name, inp.forecast_fy(n), **base),
             change('operating margin', oi0 / rev0, c(n, 'ebit_margin'), 'pct', f'{inp.fy(inp.base_fy)} reported to {inp.forecast_fy(n)}, base case', inp.name, inp.fy(inp.base_fy),
                    inp.forecast_fy(n), **base)]
    return Exhibit('fcff_forecast', 'The base case, from revenue to free cash flow', form='table', primitive='table',
                   args={'head': head, 'rows': rows}, table_spec={'bold_rows': [5, 7], 'cls': 'wide'},
                   data={'columns': head, 'rows': rows},
                   subtitle='Base case, $B unless stated; tax and net new investment are deductions, in parentheses; the first forecast year is the part still to come',
                   source=source_line(inp, ['model', 'filings'], ['DCF', 'Historicals'], 'The first year is discounted for the part of it still ahead of the valuation date'),
                   sheets=['DCF', 'Historicals'], units='$B', facts=facts)


def _ev_price(inp, scenario='base'):
    return subject_ev_at_price(inp, scenario)


@builder('ev_by_period', 'Enterprise value by period, against enterprise value at the share price', 'valuation')
def ev_by_period(inp, ctx):
    if inp.is_financial():
        raise Skip('a financial company: enterprise value is not meaningful')
    s = lambda f: inp.v.num('scenarios', 'base', f)
    pvf, pvt, ev = need(s('pv_forecast_fcff'), 'no present values'), s('pv_terminal_value'), s('enterprise_value')
    evp = _ev_price(inp)
    n = inp.horizon
    first = f'Cash flows, {inp.forecast_fy(1)} to {inp.forecast_fy(n)}'
    rows = [{'label': 'The base case', 'parts': [{'name': first, 'value': b(pvf), 'role': 'subject'}, {'name': 'Terminal value', 'value': b(pvt), 'role': 'context'}],
             'total': F(ev, 'usdB0')}]
    if float(evp) > float(ev):
        rows.append({'label': 'At the share price', 'parts': [{'name': first, 'value': b(pvf), 'role': 'subject', 'label': False},
                                                              {'name': 'Terminal value', 'value': b(pvt), 'role': 'context', 'label': False},
                                                              {'name': 'Beyond the forecast', 'value': b(evp - ev), 'role': 'contrast'}], 'total': F(evp, 'usdB0')})
    else:
        rows.append({'label': 'At the share price', 'parts': [{'name': 'Enterprise value at the price', 'value': b(evp), 'role': 'contrast'}], 'total': F(evp, 'usdB0')})
    base = dict(conditions=case_conditions(ctx, None, 'plan', 'base'), tense='present')
    close = f'at the {long_date(inp.price_date)} close'
    facts = [level('enterprise value', ev, 'usd', 'base case', inp.name, **base),
             level('enterprise value at the share price', evp, 'usd', f'price at the {long_date(inp.price_date)} close', inp.name, when=close, tense='present',
                   noun='enterprise value at the share price'),
             level('terminal value share of enterprise value', pvt / ev, 'pct', 'base case', inp.name, measure='share', part='the terminal value',
                   of=f"{inp.possessive()} enterprise value", **base),
             level('present value of the forecast cash flows', pvf, 'usd', 'base case', inp.name, subject=None,
                   noun=f"present value of {inp.possessive()} cash flows from {inp.forecast_fy(1)} to {inp.forecast_fy(n)}", **base),
             level('the base-case enterprise value as a share of the price\'s', ev / evp, 'pct', 'base case', inp.name, measure='share', part='the base-case enterprise value',
                   of=f'the enterprise value at the share price {close}', link='be', **base),
             level('forecast cash flows as a share of the price\'s enterprise value', pvf / evp, 'pct', 'base case', inp.name, measure='share',
                   part=f'the present value of the cash flows from {inp.forecast_fy(1)} to {inp.forecast_fy(n)}', of=f'the enterprise value at the share price {close}', link='be', **base)]
    return Exhibit('ev_by_period', 'Enterprise value by period', primitive='stacked_bars',
                   args={'rows': rows, 'spec': {'fmt': '${:,.0f}B', 'label_once': True, 'label': f"{inp.possessive()} enterprise value in the base case, by period, against enterprise value at the share price, in billions of dollars"}},
                   data={'columns': ['', 'Forecast cash flows', 'Terminal value', 'Enterprise value'],
                         'rows': [['The base case', F(pvf, 'B1'), F(pvt, 'B1'), F(ev, 'B1')], ['At the share price', '', '', F(evp, 'B1')]]},
                   subtitle='Enterprise value by period, base case, against enterprise value at the share price, $B',
                   source=source_line(inp, ['model'], ['DCF'], 'Enterprise value at the price equals diluted equity value plus net debt and other claims less nonoperating assets'),
                   sheets=['DCF'], units='$B', facts=facts)


@builder('equity_bridge', 'From enterprise value to value per share', 'valuation')
def equity_bridge(inp, ctx):
    if inp.is_financial():
        raise Skip('a financial company: enterprise value is not meaningful')
    s = lambda sc, f: inp.v.num('scenarios', sc, f)
    head = ['$B unless stated'] + [SCENARIO_NAMES[x] for x in SCENARIOS]
    net_cash = float(s('base', 'net_debt')) < 0
    rows = [['Enterprise value'] + [F(s(x, 'enterprise_value'), 'B1') for x in SCENARIOS],
            (['Net cash'] + [F(-s(x, 'net_debt'), 'B1') for x in SCENARIOS]) if net_cash else
            (['Net debt'] + [F(-s(x, 'net_debt'), 'B1_neg') for x in SCENARIOS]),
            [f'Other claims ({_other_claims_words(inp)})'] + [F(-s(x, 'other_equity_claims'), 'B1_neg') for x in SCENARIOS]]
    if any(float(s(x, 'nonoperating_assets') or 0) for x in SCENARIOS):
        rows.append(['Nonoperating assets'] + [F(s(x, 'nonoperating_assets'), 'B1') for x in SCENARIOS])
    rows += [['**Equity value**'] + [F(s(x, 'equity_value'), 'B1', True) for x in SCENARIOS],
             ['Diluted shares (billions)'] + [F(s(x, 'diluted_shares'), 'B1') for x in SCENARIOS],
             ['**Value per share ($)**'] + [F(s(x, 'per_share_value'), 'usd2', True) for x in SCENARIOS],
             ['Share price ($)'] + [F(inp.price, 'usd2') for _ in SCENARIOS],
             ['Value as a share of the price'] + [F(s(x, 'per_share_value') / inp.price, 'pct0') for x in SCENARIOS]]
    facts = []
    close = f'at the {long_date(inp.price_date)} close'
    for x in SCENARIOS:
        case = dict(conditions=case_conditions(ctx, None, 'plan', x), tense='present', subject=inp.name)
        facts += [level('value per share', s(x, 'per_share_value'), 'usd_per_share', f'{SCENARIO_NAMES[x].lower()} case', SCENARIO_NAMES[x], **case),
                  level('equity value', s(x, 'equity_value'), 'usd', f'{SCENARIO_NAMES[x].lower()} case', SCENARIO_NAMES[x], **case),
                  level('enterprise value', s(x, 'enterprise_value'), 'usd', f'{SCENARIO_NAMES[x].lower()} case', SCENARIO_NAMES[x], **case),
                  level('value as a share of the price', s(x, 'per_share_value') / inp.price, 'pct', f'{SCENARIO_NAMES[x].lower()} case', SCENARIO_NAMES[x],
                        **dict(case, measure='share', part='the value per share', of=f'the share price {close}', link='be'))]
    end = long_date(inp.ends[inp.base_fy]) if inp.base_fy in inp.ends else None
    claims = s('base', 'net_debt') + s('base', 'other_equity_claims')
    facts += [(level('net debt and other claims', claims, 'usd', 'the bridge to equity', inp.name, tense='present', when=f'at {end}' if end else '',
                     noun='net debt and other claims') if float(claims) >= 0 else
               level('net debt and other claims', -claims, 'usd', 'the bridge to equity', inp.name, tense='present', when=f'at {end}' if end else '',
                     noun='net cash less other claims')),
              level('diluted shares', s('base', 'diluted_shares'), 'count', 'outstanding plus the dilutive increment', inp.name, tense='present', noun='diluted share count', places=1),
              level('share price', inp.price, 'usd_per_share', f'{long_date(inp.price_date)} close', inp.name, tense='present', when=close)]
    return Exhibit('equity_bridge', 'From enterprise value to value per share', form='table', primitive='table',
                   args={'head': head, 'rows': rows}, table_spec={'bold_rows': [i for i, r in enumerate(rows) if r[0].startswith('**')]},
                   data={'columns': head, 'rows': rows}, subtitle='The bridge to value per share in each scenario, $B unless stated; deductions in parentheses',
                   source=source_line(inp, ['model'], ['DCF', 'Summary'], _net_debt_note(inp)),
                   sheets=['DCF', 'Summary'], units='$B', facts=facts)


_CASH_WORDS = {'cash_and_cash_equivalents': 'cash and cash equivalents', 'cash_and_short_term_investments': 'cash and short-term investments',
               'current_marketable_securities': 'current marketable securities', 'noncurrent_marketable_securities': 'long-term marketable securities',
               'short_term_investments': 'short-term investments', 'marketable_securities': 'marketable securities',
               'available_for_sale_debt_securities': 'debt securities available for sale'}


def _net_debt_note(inp):
    """What net debt nets, from the bridge's own cash components (Apple nets its long-term marketable securities too)."""
    bridge = (inp.records.get('assumptions') or {}).get('net_debt_bridge') or {}
    parts = [_CASH_WORDS.get(k, k.replace('_', ' ')) for k, v in (bridge.get('cash_components') or {}).items()
             if (v.get('value') if isinstance(v, dict) else v)]
    when = f' at {long_date(bridge["as_of"])}' if bridge.get('as_of') else ' at the fiscal year end'
    if not parts:
        return 'Net debt is debt less cash and short-term investments' + when
    text = parts[0] if len(parts) == 1 else ', '.join(parts[:-1]) + ' and ' + parts[-1]
    return f'Net debt is financial debt less {text}{when}'


_CLAIM_WORDS = (('finance_lease_claim', 'finance leases'), ('noncontrolling_interests', 'minority interests'),
                ('redeemable_noncontrolling_interests', 'minority interests'), ('preferred_stock', 'preferred stock'),
                ('unfunded_defined_benefit_obligations', 'pensions'), ('defined_benefit_obligations', 'pensions'),
                ('additional_unidentified_claims', 'an allowance for other claims'))


def _other_claims_words(inp):
    """What the plan's other claims are made of, from its other-claims bridge."""
    bridge = ((inp.records.get('assumptions') or {}).get('other_claims_bridge') or {})
    if not bridge:
        return 'finance leases, minority interests and other claims'
    found = []
    pieces = dict(bridge.get('components') or {})
    pieces.update({k: bridge.get(k) for k in ('finance_lease_claim', 'additional_unidentified_claims')})
    for key, words in _CLAIM_WORDS:
        item = pieces.get(key)
        value = item.get('value') if isinstance(item, dict) else item
        if isinstance(value, (int, float)) and value and words not in found:
            found.append(words)
    for key, item in pieces.items():
        value = item.get('value') if isinstance(item, dict) else item
        if key not in dict(_CLAIM_WORDS) and isinstance(value, (int, float)) and value:
            words = key.replace('_', ' ')
            if words not in found:
                found.append(words)
    if not found:
        return 'none reported'
    return ', '.join(found[:-1]) + (' and ' if len(found) > 1 else '') + found[-1]


@builder('ev_ebitda', 'Enterprise value over EBITDA, at the share price and at the model values', 'valuation')
def ev_ebitda(inp, ctx):
    if inp.is_financial():
        raise Skip('a financial company: enterprise value is not meaningful')
    y = inp.base_fy
    oi, da = inp.h('operating_income', y), inp.h('depreciation_amortization', y)
    need(oi, 'base-year operating income missing')
    need(da, 'base-year depreciation and amortization missing')
    ebitda = oi + da
    if float(ebitda) <= 0:
        raise Skip('base-year EBITDA is not positive')
    fy = inp.fy(y)
    columns = ['', 'Enterprise value ($B)', f'EBITDA, {fy} ($B)', 'EV / EBITDA', 'EV / operating profit']
    close = f'at the {long_date(inp.price_date)} close'
    versions = [('At the share price', subject_ev_at_price(inp), inp.price, [], close)]
    versions.append((f'At the standard value, {ctx.rates["plan"]["label"]}', subject_ev(inp, ctx), ctx.standard, case_conditions(ctx, None, 'plan', 'base'), ''))
    if ctx.cases:
        versions.append((f'At a 15% return, {ctx.rates["plan"]["label"]}', subject_ev(inp, ctx, 0.15), ctx.value(0.15), case_conditions(ctx, 0.15, 'plan', 'base'), ''))
        if 'median' in ctx.rates:
            versions.append((f'At a 15% return, {lc(ctx.rates["median"]["label"])}', subject_ev(inp, ctx, 0.15, 'median'), ctx.value(0.15, 'median'),
                             case_conditions(ctx, 0.15, 'median', 'base'), ''))
    rows, facts = [], [level('EBITDA', ebitda, 'usd', f'operating income plus depreciation and amortization, {fy}', inp.name, fy, tense='past')]
    loss = float(oi) <= 0
    for label, ev, per_share, conds, when in versions:
        to_ebitda = subject_multiple(inp, 'ev_to_ebitda', ev, per_share)
        to_oi = subject_multiple(inp, 'ev_to_operating_income', ev, per_share)
        rows.append(table_row(columns, {'': label, 'Enterprise value ($B)': F(ev, 'B1'), f'EBITDA, {fy} ($B)': F(ebitda, 'B1'),
                                        'EV / EBITDA': F(to_ebitda, 'x1') if to_ebitda is not None else NM,
                                        'EV / operating profit': F(to_oi, 'x1') if to_oi is not None else NM}))
        noun = 'enterprise value at the share price' if label == 'At the share price' else 'enterprise value'
        if to_ebitda is not None:
            facts.append(level('ev / ebitda', to_ebitda, 'x', label, inp.name, label, measure='ratio', noun=noun, of=f'its {fy} EBITDA', when=when,
                               conditions=conds, tense='present'))
        if to_oi is not None:
            facts.append(level('ev / operating profit', to_oi, 'x', label, inp.name, label, measure='ratio', noun=noun, of=f'its {fy} operating profit', when=when,
                               conditions=conds, tense='present'))
    return Exhibit('ev_ebitda', 'Enterprise value over EBITDA', form='table', primitive='table',
                   args={'head': columns, 'rows': rows}, data={'columns': columns, 'rows': rows},
                   subtitle=f'Enterprise value at the share price and at the model values, over {fy} EBITDA and operating profit' + ('; n.m.: no multiple of an operating loss' if loss and prints(rows) else ''),
                   source=source_line(inp, ['filings', 'model'], ['DCF', 'Historicals'],
                                      'EBITDA is reported operating profit plus depreciation and amortization; enterprise value at the price adds net debt, '
                                      'temporary equity claims and other claims to diluted equity value and deducts nonoperating assets'
                                      + ('; n.m.: the denominator is not positive' if prints(rows) else ''), span=[y]),
                   sheets=['DCF', 'Historicals'], units='x', facts=facts)


@builder('cost_of_capital', 'The cost of capital, built up', 'valuation')
def cost_of_capital(inp, ctx):
    calc = inp.v.raw('discount_rate_calculation')
    need(calc if isinstance(calc, dict) and calc.get('market_wacc') is not None else None, 'the run holds no cost-of-capital calculation')
    need(inp.a, 'assumptions.json is needed for the inputs of the cost of capital')
    d = lambda key: inp.v.num('discount_rate_calculation', key)
    a = lambda *path: inp.a.num('discount_rate', *path)
    rf, erp, tax, kd = a('risk_free_rate', 'value'), a('equity_risk_premium', 'value'), a('marginal_tax_rate', 'value'), a('pretax_cost_of_debt', 'value')
    need(None if None in (rf, erp, tax, kd) else rf, 'the discount-rate inputs are incomplete')
    ub_spec = inp.a.raw('discount_rate', 'unlevered_beta') or {}
    if ub_spec.get('value') is not None:
        ub = a('unlevered_beta', 'value')
        ub_words = 'unlevered beta as stated'
    else:
        sectors = ub_spec.get('sectors') or []
        need(sectors or None, 'no unlevered beta in the inputs')
        ub = sum(a('unlevered_beta', 'sectors', i, 'weight') * a('unlevered_beta', 'sectors', i, 'cash_corrected_unlevered_beta') for i in range(len(sectors)))
        ub_words = 'the weighted average of the industry unlevered betas of ' + '; '.join(str(s['sector']) for s in sectors)
    equity, debt = d('market_equity'), d('included_debt')
    de = debt / equity
    beta = ub * (1 + (1 - tax) * de)
    ke = rf + beta * erp
    kd_after = kd * (1 - tax)
    we, wd = equity / (equity + debt), debt / (equity + debt)
    wacc = we * ke + wd * kd_after
    tub = a('terminal_unlevered_beta', 'value')
    terminal = None
    if tub is not None:
        tbeta = tub * (1 + (1 - tax) * de)
        tke = rf + tbeta * erp
        terminal = (tub, tbeta, tke, we * tke + wd * kd_after)
    # The build must give the rates the valuation used; a mismatch is a fault, not a footnote.
    checks = [(beta, 'relevered_beta'), (ke, 'cost_of_equity'), (kd_after, 'after_tax_cost_of_debt'), (we, 'equity_weight'), (wd, 'debt_weight'), (wacc, 'market_wacc'), (de, 'debt_to_equity')]
    if terminal:
        checks += [(terminal[1], 'terminal_relevered_beta'), (terminal[2], 'terminal_cost_of_equity'), (terminal[3], 'terminal_wacc')]
    for ours, key in checks:
        if d(key) is not None and abs(float(ours) - float(d(key))) > 1e-9:
            raise ExhibitError(f'the build gives {key} {float(ours):.8f}, the valuation {float(d(key)):.8f}')
    columns = ['', 'First forecast years', 'Terminal value']
    t = (lambda i: terminal[i]) if terminal else (lambda i: None)
    cell = lambda v, form: F(v, form) if v is not None else ''
    spec = [('Treasury rate', rf, rf, 'pct2'), ('Equity risk premium', erp, erp, 'pct2'), ('Unlevered beta', ub, t(0), 'num2'),
            ('Debt over market equity', de, de, 'pct1'), ('Marginal tax rate', tax, tax, 'pct1'), ('Relevered beta', beta, t(1), 'num2'),
            ('**Cost of equity**', ke, t(2), 'pct2'), ('Pretax cost of debt', kd, kd, 'pct2'), ('After-tax cost of debt', kd_after, kd_after, 'pct2'),
            ('Equity weight', we, we, 'pct1'), ('Debt weight', wd, wd, 'pct1'), ('**Cost of capital (WACC)**', wacc, t(3), 'pct2')]
    rows = [table_row(columns, {'': label, 'First forecast years': cell(now, form), 'Terminal value': cell(later, form)}) for label, now, later, form in spec]
    hold = inp.v.raw('discounting', 'hold_years')
    glide = inp.v.raw('discounting', 'glide_end_year')
    now_words = f'in forecast years 1 to {hold}' if hold else 'in the first forecast years'
    pres = dict(tense='present', subject=inp.name)
    facts = [level('cost of equity', ke, 'pct', now_words, inp.name, when=now_words, **pres),
             level('cost of capital', wacc, 'pct', now_words, inp.name, when=now_words, noun='weighted average cost of capital', **pres),
             level('after-tax cost of debt', kd_after, 'pct', now_words, inp.name, when=now_words, **pres),
             level('relevered beta', beta, 'number', now_words, inp.name, when=now_words, noun='relevered beta', **pres),
             level('equity weight', we, 'pct', 'market equity over market equity plus debt', inp.name, measure='share', part='equity',
                   of=f"{inp.possessive()} capital at market value", when='', tense='present'),
             level('Treasury rate', rf, 'pct', 'the rate used', None, subject=None, when='', conditions=[rates_phrase(ctx, 'plan')], tense='present',
                   noun='Treasury rate used'),
             level('equity risk premium', erp, 'pct', 'the premium used', None, subject=None, when='', conditions=[rates_phrase(ctx, 'plan')], tense='present',
                   noun='equity risk premium used')]
    if terminal:
        tw = f'from forecast year {glide} and in the terminal value' if glide else 'in the terminal value'
        facts += [level('cost of equity', terminal[2], 'pct', tw, inp.name, fid='terminal_cost_of_equity', when=tw, **pres),
                  level('cost of capital', terminal[3], 'pct', tw, inp.name, fid='terminal_cost_of_capital', when=tw, noun='weighted average cost of capital', **pres)]
    note = (f'Beta: {ub_words}, relevered at market debt over equity and the marginal tax rate; cost of equity is the Treasury rate plus beta times the premium'
            + (f'. The rate holds for forecast years 1 to {hold}, then moves by the same amount each year to the terminal rate by year {glide}, using the assumed terminal beta and the financing weights shown'
               if hold and glide and terminal else ''))
    return Exhibit('cost_of_capital', 'The cost of capital', form='table', primitive='table',
                   args={'head': columns, 'rows': rows}, table_spec={'bold_rows': [i for i, r in enumerate(rows) if str(r[0]).startswith('**')]},
                   data={'columns': columns, 'rows': rows},
                   subtitle=f'The cost of capital, built up, {lc(ctx.rates["plan"]["label"])}',
                   source=source_line(inp, ['model', 'rates'], ['WACC', 'Inputs'], note), sheets=['WACC', 'Inputs'], units='%', facts=facts)


# ---------------------------------------------------------------- the value tested
@builder('value_steps', 'From the standard value to the share price, one change at a time', 'valuation')
def value_steps(inp, ctx):
    ctx.need_cases()
    steps, facts = [], []
    v1 = ctx.standard
    on = f"{inp.possessive()} value per share"
    steps.append({'label': f'Standard method, {ctx.rates["plan"]["label"]}', 'value': v1, 'kind': 'total', 'text': F(v1, 'usd0'),
                  'noun': None})
    v4 = ctx.value(0.15)
    steps.append({'label': 'New capital earns 15% after the forecast', 'value': v4 - v1, 'noun': 'letting new capital earn 15% after the forecast in place of the cost of capital'})
    last, last_rates = v4, 'plan'
    if 'median' in ctx.rates:
        v8 = ctx.value(0.15, 'median')
        steps.append({'label': ctx.rates['median']['label'], 'value': v8 - last, 'noun': f'moving to {rates_phrase(ctx, "median")[3:]} from {ctx.rates["plan"]["label"]}'})
        last, last_rates = v8, 'median'
    if 'month' in ctx.rates:
        v10 = ctx.value(0.15, 'month')
        steps.append({'label': f'{ctx.rates["month"]["label"]}' + (' in place of the median' if last_rates == 'median' else ''), 'value': v10 - last,
                      'noun': f'moving to {ctx.rates["month"]["label"]} from ' + ('the median rates' if last_rates == 'median' else ctx.rates['plan']['label'])})
        last, last_rates = v10, 'month'
    # The optimistic forecast in two steps (rule 9: the margin's share of the gap): its revenue path and the rest of the
    # forecast at base-case margins, then its margins.
    v12 = ctx.value(0.15, last_rates, scenario='bull', margins_from='base')
    v14 = ctx.value(0.15, last_rates, scenario='bull')
    steps.append({'label': 'The optimistic forecast, at base-case margins', 'value': v12 - last,
                  'noun': 'the optimistic forecast of revenue and investment at base-case margins'})
    steps.append({'label': 'The optimistic margins', 'value': v14 - v12, 'noun': "replacing the base case's operating margins with the optimistic ones"})
    gap = inp.price - v14
    steps.append({'label': 'Price less final model value', 'value': gap, 'kind': 'gap' if float(gap) > 0 else 'delta',
                  'text': F(gap, 'usd0') if float(gap) > 0 else None, 'noun': None})
    steps.append({'label': 'Share price', 'value': inp.price, 'kind': 'total', 'text': F(inp.price, 'usd0'), 'noun': None})
    nouns = [st.pop('noun', None) for st in steps]
    steps = [{k: v for k, v in st.items() if v is not None} for st in steps]
    generous = case_conditions(ctx, 0.15, last_rates, 'bull')
    for st, noun in zip(steps, nouns):
        if st.get('kind') == 'total':
            facts.append(level('value per share', st['value'], 'usd_per_share', st['label'], inp.name, st['label'], tense='present',
                               **({'noun': 'share price', 'when': f'at the {long_date(inp.price_date)} close'} if st['label'] == 'Share price' else
                                  {'conditions': case_conditions(ctx, None, 'plan', 'base'), 'when': ''})))
        elif noun:
            facts.append(level('value per share step', st['value'], 'usd_per_share', st['label'], inp.name, st['label'], measure='effect', subject=None,
                               noun=noun, on=on, when='', tense='present'))
    # The last step's value is named by where it sits on this path, never as the best the report values: other exhibits
    # (value_by_margin, value_grid) print values above it.
    facts += [level('value per share after every step on this path', v14, 'usd_per_share', f'optimistic forecast, 15% return, {lc(ctx.rates[last_rates]["label"])}', inp.name,
                    noun='value per share', conditions=generous, when='', tense='present'),
              (level('price not reached on this path', gap, 'usd_per_share', 'share price less the value after every step', inp.name, tense='present', when='',
                     noun='shortfall of the value after every step from the share price', subject=None, conditions=generous) if float(gap) > 0 else
               level('value after every step above the price by', -gap, 'usd_per_share', 'the value after every step less the share price', inp.name, tense='present', when='',
                     noun='excess of the value after every step over the share price', subject=None, conditions=generous)),
              level('method and rate steps', last - v1, 'usd_per_share', 'from the standard value to the last rate step, base forecast', inp.name, measure='effect',
                    subject=None, noun=f'moving from the standard method to new capital earning 15% after the forecast {rates_phrase(ctx, last_rates)}', on=on,
                    when='', tense='present', conditions=[SCENARIO_PHRASE['base']]),
              level('optimistic margin step', v14 - v12, 'usd_per_share', 'the optimistic margins against base-case margins on the optimistic revenue path', inp.name,
                    measure='effect', subject=None, noun="replacing the base case's operating margins with the optimistic ones", on=on, when='', tense='present',
                    fid='optimistic_margin_step')]
    return Exhibit('value_steps', 'From the standard value to the share price', primitive='waterfall',
                   args={'items': steps, 'spec': {'fmt': {'fmt': '${:,.0f}', 'sign': 'parens'}, 'tip_fmt': '${:,.2f}',
                                                  'label': f"From the standard value of {inp.name}'s shares to the share price, one change at a time"}},
                   data={'columns': ['Step', 'Change ($ a share)', 'Value after the step ($ a share)'],
                         'rows': _running(steps)},
                   subtitle='Value per share under successive assumptions. The last adjustment reconciles the final model value to the quote',
                   source=source_line(inp, ['model', 'rates'], ['Cases', 'Sensitivity']), sheets=['Cases', 'Sensitivity'], units='$ a share', facts=facts)


CONVENTION_NAMES = {
    'constant_initial_rate': 'The first-year discount rate held in every year and in the terminal value',
    'damodaran_default_terminal_rate': 'Terminal rate: Treasury rate plus premium, whatever the leverage',
    'terminal_growth_at_risk_free_rate': 'Terminal growth at the Treasury rate',
    'tax_to_marginal_rate': 'Steady-state tax at the marginal rate',
    'terminal_return_equals_terminal_rate': 'New capital earns the terminal rate after the forecast',
    'terminal_return_earlier_house_rule': 'New capital earns the five-year median ROIC',
    'terminal_return_rate_plus_4_points': 'New capital earns the terminal rate plus 4 points',
    'base_margin_held_at_reported_peak': 'Operating margin held at the reported peak',
    'terminal_return_15_percent': 'New capital earns 15% after the forecast',
    'terminal_return_25_percent': 'New capital earns 25% after the forecast',
    'terminal_reinvestment_continues_forecast': "Reinvestment after the forecast continues the forecast's rate",
    'terminal_rnd_expensed': 'Research and development expensed in the terminal value'}


@builder('convention_steps', 'What each convention is worth, one change at a time', 'valuation')
def convention_steps(inp, ctx):
    rows_in = (inp.v.raw('convention_panel', 'rows') or [])
    conv = [r for r in rows_in if r.get('kind') == 'convention']
    done = [r for r in conv if r.get('status') == 'calculated' and r.get('per_share_value') is not None]
    if inp.is_financial():
        # A bank has no invested capital, so no convention built on its return on invested capital.
        done = [r for r in done if r.get('name') != 'terminal_return_earlier_house_rule']
    if len(done) < 2:
        raise Skip('the run holds fewer than two conventions valued')
    standard = need(ctx.standard, 'no standard value')
    std = dict(conditions=case_conditions(ctx, None, 'plan', 'base'), tense='present', when='', subject=inp.name)
    rows, data, facts = [], [], [level('value per share', standard, 'usd_per_share', 'standard method, base case', inp.name, 'standard method', **std)]
    items = []
    for r in done:
        value = inp.v.num('convention_panel', 'rows', {'name': r['name']}, 'per_share_value')
        label = CONVENTION_NAMES.get(r['name']) or r.get('label', r['name']).split(' (')[0]
        delta = value - standard
        rows.append({'label': label, 'value': delta, 'text': Txt('{} ({})', F(delta, 'usd0_signed'), F(value, 'usd0'))})
        data.append([label, F(value, 'usd2'), F(delta, 'usd2_signed'), F(delta / standard, 'pct0_signed')])
        changed = f'with one convention changed ({label[:1].lower() + label[1:]})'
        facts += [level('value per share', value, 'usd_per_share', f'one convention changed: {label}', label, subject=inp.name, tense='present', when='',
                        conditions=[SCENARIO_PHRASE['base'], changed]),
                  level('change in value per share', delta, 'usd_per_share', f'against the standard value: {label}', label, measure='effect', subject=None,
                        noun=f'changing one convention of the standard method ({label[:1].lower() + label[1:]})', on=f"{inp.possessive()} value per share",
                        when='', tense='present', conditions=[SCENARIO_PHRASE['base']])]
        items.append((label, delta, [changed]))
    for which in ('highest', 'lowest'):
        facts.append(extreme('change in value per share', items, which, 'usd_per_share', 'one convention at a time', 'conventions', subject=inp.name,
                             noun='change in value per share', when='', conditions=[SCENARIO_PHRASE['base']], tense='present',
                             on=f"{inp.possessive()} value per share"))
    base = inp.records['valuation']['scenarios']['base']
    in_base = set()
    if base.get('terminal_growth_source') == 'risk_free_rate':
        in_base.add('terminal_growth_at_risk_free_rate')
    if base.get('terminal_rate') is not None and base.get('terminal_rate') == base.get('terminal_roic_applied'):
        in_base.add('terminal_return_equals_terminal_rate')
    skipped_names = [CONVENTION_NAMES.get(r['name'], r['name']) for r in conv if r not in done and r['name'] not in in_base]
    already_used = [CONVENTION_NAMES[r['name']] for r in conv if r not in done and r['name'] in in_base]
    note = 'Each row changes one convention of the standard method and recalculates; the rows are alternatives and do not add'
    if already_used:
        note += '. Included in the standard case: ' + ', '.join(label.lower() for label in already_used)
    if skipped_names:
        note += '. No separate estimate for ' + '; '.join(n[:1].lower() + n[1:] for n in skipped_names)
    rows.sort(key=lambda r: -float(r['value']))
    return Exhibit('convention_steps', 'What each convention is worth', primitive='hbar_chart',
                   args={'rows': rows, 'spec': {'fmt': {'fmt': '${:,.0f}', 'sign': 'parens'},
                                                'label': f"Change in {inp.possessive()} value per share when one convention of the standard method changes"}},
                   data={'columns': ['Convention changed', 'Value per share', 'Change ($ a share)', 'Change'], 'rows': data},
                   subtitle=f'Change in value per share from the standard value of one convention at a time, base case, {lc(ctx.rates["plan"]["label"])}',
                   source=source_line(inp, ['model'], ['Sensitivity'], note), sheets=['Sensitivity'], units='$ a share', facts=facts)


@builder('index_benchmark', 'What the method does to an ordinary business: the S&P 500 under the same conventions', 'valuation')
def index_benchmark(inp, ctx):
    ib = inp.v.raw('index_benchmark')
    if not isinstance(ib, dict) or ib.get('status') != 'calculated' or ib.get('value_to_price') is None:
        raise Skip('the run holds no index benchmark')
    g = lambda *path: inp.v.num('index_benchmark', *path)
    rows = [['The S&P 500 under the conventions of the standard method', F(g('value_to_price'), 'pct0')]]
    ours = f'on the conventions of the standard method {rates_phrase(ctx, "plan")}'
    share = dict(measure='share', link='be', tense='present', when='')
    facts = [level('index value as a share of its price', g('value_to_price'), 'pct', 'the S&P 500 under the conventions of the standard method', 'S&P 500',
                   part='the value of a stylized S&P 500', of='its price', conditions=[ours], **share)]
    if g('value_to_price_with_no_excess_return_years') is not None:
        rows.append(['The S&P 500 with no years of excess return on new capital', F(g('value_to_price_with_no_excess_return_years'), 'pct0')])
        facts.append(level('index value as a share of its price, no excess-return years', g('value_to_price_with_no_excess_return_years'), 'pct', 'new capital earns the cost of capital from the start', 'S&P 500',
                           noun='index value as a share of its price',
                           part='the value of a stylized S&P 500', of='its price', conditions=[ours, 'with new capital earning the cost of capital from the start'], **share))
    rows.append([f'{inp.name}, base case', F(g('company_base_value_to_price'), 'pct0')])
    facts.append(level('value as a share of the price', g('company_base_value_to_price'), 'pct', 'base case', inp.name, part=f'the value per share of {inp.name}',
                       of='its share price', conditions=case_conditions(ctx, None, 'plan', 'base'), **share))
    if g('relative_value_to_price', 'base') is not None:
        rows.append([f'{inp.name} against the index (the two ratios divided)', F(g('relative_value_to_price', 'base'), 'pct0')])
        facts.append(level('value to price relative to the index', g('relative_value_to_price', 'base'), 'pct', "the company's value-to-price over the index's", inp.name,
                           noun="value-to-price ratio as a share of the index's", tense='present', when='', conditions=[ours]))
    month = ctx.rates['plan']['label'].replace(' rates', '')
    facts += [level('Treasury rate', g('risk_free_rate'), 'pct', 'the model rates', None, tense='past', when=f'in {month}' if month.split(' ')[0] in MONTHS else ''),
              level('equity risk premium', g('equity_risk_premium'), 'pct', 'the model rates', None, tense='past', when=f'in {month}' if month.split(' ')[0] in MONTHS else ''),
              level('return on new capital, index', g('market_return_on_new_capital'), 'pct', 'the market return on new capital in the benchmark', 'S&P 500',
                    noun='return on new capital in the stylized index', subject=None, tense='present', when='')]
    return Exhibit('index_benchmark', 'What the method does to an ordinary business', form='table', primitive='table',
                   args={'head': ['', 'Value as a share of the price'], 'rows': rows}, data={'columns': ['', 'Value as a share of the price'], 'rows': rows},
                   subtitle=f'Value as a share of the price under the conventions of the standard method at {lc(ctx.rates["plan"]["label"])}: a stylized S&P 500 and {inp.name}',
                   source=source_line(inp, ['model', 'rates'], ['Sensitivity'],
                                      'A stylized index: earnings grow at the Treasury rate and new capital earns 15% for ten years, then the cost of capital; '
                                      'not a reproduction of the cash flows behind the premium'),
                   sheets=['Sensitivity'], units='% of price', facts=facts)


def _running(steps):
    out, run = [], None
    for st in steps:
        if st.get('kind') == 'total':
            run = st['value']
            out.append([st['label'], '', F(run, 'usd2')])
        else:
            run = run + st['value']
            out.append([st['label'], F(st['value'], 'usd2_signed'), F(run, 'usd2')])
    return out


def _method_rows(ctx):
    return [(ctx.standard_label, None), ('15% after the forecast', 0.15), ('25% after the forecast', 0.25)]


@builder('value_grid', 'Value per share by method and by the rates used', 'valuation')
def value_grid(inp, ctx):
    ctx.need_cases()
    keys = ctx.rate_keys()
    if len(keys) < 2:
        raise Skip('no monthly rate history to set other rates against today\'s')
    values, facts, cells = [], [], []
    for label, method in _method_rows(ctx):
        row = []
        for k in keys:
            v = ctx.value(method, k)
            row.append(v)
            conds = case_conditions(ctx, method, k, 'base')
            facts.append(level('value per share', v, 'usd_per_share', f'{label}, {ctx.rates[k]["label"]}', label, ctx.rates[k]['label'], subject=inp.name,
                               conditions=conds, when='', tense='present'))
            cells.append((f'{label}, {ctx.rates[k]["label"]}', v, conds[1:]))
        values.append(row)
    facts += [extreme('value per share', cells, which, 'usd_per_share', 'method and rates', 'cells', subject=inp.name, when='',
                      conditions=[SCENARIO_PHRASE['base']], tense='present') for which in ('highest', 'lowest')]
    cols = [ctx.rates[k]['label'] for k in keys]
    rows = [m[0] for m in _method_rows(ctx)]
    return Exhibit('value_grid', 'Value per share by method and rates', form='grid', primitive='heat_grid',
                   args={'row_labels': rows, 'col_labels': cols, 'values': values,
                         'spec': {'fmt': 'usd0', 'corner': 'Return on new capital after the forecast', 'threshold': inp.price,
                                  'caption': f'{inp.possessive()} value per share by the return on new capital after the forecast and by the rates used'}},
                   data={'columns': ['Return on new capital'] + cols, 'rows': [[r] + [F(v, 'usd0') for v in row] for r, row in zip(rows, values)]},   # the table prints what the grid prints
                   subtitle='Value per share by the return on new capital after the forecast and by the rates used; base-case forecast',
                   source=source_line(inp, ['model', 'rates'], ['Sensitivity', 'Cases'], 'Each cell is a full recalculation; terminal growth moves with the Treasury rate'),
                   sheets=['Sensitivity', 'Cases'], units='$ a share', facts=facts)


@builder('wacc_growth_grid', 'Value per share by the discount rate and terminal growth', 'valuation')
def wacc_growth_grid(inp, ctx):
    rows_in = inp.v.raw('sensitivity') or []
    usable = [(i, r) for i, r in enumerate(rows_in) if isinstance(r, dict) and r.get('terminal_growth') is not None and
              (r.get('rate_shift') is not None or r.get('wacc') is not None)]
    if len(usable) < 4:
        raise Skip('the run holds no grid of discount rate against terminal growth')
    key = 'rate_shift' if all(r.get('rate_shift') is not None for _, r in usable) else 'wacc'
    shifts = sorted({round(float(r[key]), 10) for _, r in usable})
    growths = sorted({round(float(r['terminal_growth']), 10) for _, r in usable})
    by = {(round(float(r[key]), 10), round(float(r['terminal_growth']), 10)): (i, r) for i, r in usable}
    num = lambda i, field: inp.v.num('sensitivity', i, field)
    row_labels, values, table, facts = [], [], [], []
    first_at = {g: next(i for (sh, gg), (i, _) in by.items() if gg == g) for g in growths}
    col_labels = [f'Terminal growth {pct_text(g, 2)}' for g in growths]
    col_heads = [Txt('Terminal growth {}', F(num(first_at[g], 'terminal_growth'), 'pct2')) for g in growths]
    for sh in shifts:
        some = next(by[(sh, g)] for g in growths if (sh, g) in by)
        i0, r0 = some
        rate = num(i0, 'initial_rate') if key == 'rate_shift' and r0.get('initial_rate') is not None else num(i0, key)
        label = Txt('{} in the first years' + (f' ({abs(sh) * 100:.0f} point{"s" if abs(sh) > 0.01 else ""} {"higher" if sh > 0 else "lower"})' if key == 'rate_shift' and sh else ''), F(rate, 'pct2'))
        row_labels.append(Txt(label.template, *label.parts))
        line, cells = [], [label]
        for g, col in zip(growths, col_labels):
            item = by.get((sh, g))
            if item is None or item[1].get('per_share_value') is None:
                line.append(None)
                cells.append(NM)
                continue
            v = num(item[0], 'per_share_value')
            line.append(v)
            cells.append(F(v, 'usd0'))   # the grid prints whole dollars, and so does its table
            shift_words = ('at the model discount rates' if not sh else f'with the discount rate {abs(sh) * 100:.0f} point{"s" if abs(sh) > 0.01 else ""} '
                           + ('higher' if sh > 0 else 'lower') + ' in every year')
            facts.append(level('value per share', v, 'usd_per_share', f'{label.text()}, terminal growth {pct_text(g, 2)}', inp.name, col, when='', tense='present',
                               conditions=[SCENARIO_PHRASE['base'], method_phrase(ctx, None), shift_words, f'with terminal growth of {pct_text(g, 2)}'],
                               fid=re.sub(r'[^a-z0-9]+', '_', f'value shift {sh:+.3f} growth {g:.4f}').strip('_')))
        values.append(line)
        table.append(cells)
    flat = all(len({round(float(v), 6) for v in line if v is not None}) <= 1 for line in values)
    by_growth = 'and terminal growth'
    if flat and len(growths) > 1:
        by_growth = "at any terminal growth (the value does not move with it)"
        # The value does not move with terminal growth (new capital earns its cost): one growth column says it all, and it is
        # the base case's own (the growth the model uses, stated or the Treasury rate), never the grid's middle column.
        base_growth = (inp.scenario('base') or {}).get('terminal_growth')
        keep = next((k for k, g in enumerate(growths) if base_growth is not None and abs(g - float(base_growth)) < 1e-9), None)
        if keep is not None:
            by_growth = "at the base case's terminal growth, which does not move the value"
        if keep is None:
            # No column of the grid is the base case's growth: the one column names no rate, and no sentence claims one.
            keep = len(growths) // 2
            col_heads = [Txt('{}', 'Any terminal growth')] * len(growths)
            for f in facts:
                f['conditions'] = [c for c in f['conditions'] if not str(c).startswith('with terminal growth of')]
        values = [[line[keep]] for line in values]
        table = [[cells[0], cells[1 + keep]] for cells in table]
        col_heads = [col_heads[keep]]
        drop = {col_labels[i] for i in range(len(col_labels)) if i != keep}
        facts = [f for f in facts if f.get('period') not in drop]
    empty = any(v is None for line in values for v in line)     # a cell the grid leaves empty says so in its own words
    note = ('Each cell is a full recalculation of the valuation with the discount-rate path shifted and terminal growth set'
            + ('; on the standard method new capital earns the cost of capital after the forecast, so terminal growth does not move the value'
               if flat and ctx.standard_rule == 'terminal_rate' else '')
            + ('; n.m.: terminal growth too close to the terminal rate' if empty else ''))
    return Exhibit('wacc_growth_grid', 'Value per share by discount rate and terminal growth', form='grid', primitive='heat_grid',
                   args={'row_labels': row_labels, 'col_labels': col_heads, 'values': values,
                         'spec': {'fmt': 'usd0', 'corner': 'Discount rate', 'threshold': inp.price,
                                  'cell_text': [[NM if v is None else None for v in line] for line in values],
                                  'caption': f'{inp.possessive()} value per share by the discount rate and terminal growth, standard method'}},
                   data={'columns': ['Discount rate'] + [Txt(h.template, *h.parts) for h in col_heads], 'rows': table},
                   subtitle=f'Value per share, base case on the standard method, by the discount rate (the whole path moved) {by_growth}',
                   source=source_line(inp, ['model', 'rates'], ['Sensitivity'], note), sheets=['Sensitivity'], units='$ a share', facts=facts)


@builder('rates_history', 'The rates the method uses, against their history', 'valuation')
def rates_history(inp, ctx):
    months = need(inp.a.raw('rate_history', 'months') if inp.a else None, 'no monthly rate history in the plan')
    sums = [inp.a.num('rate_history', 'months', i, 1) + inp.a.num('rate_history', 'months', i, 2) for i in range(len(months))]
    labels = [month_label(m[0]) for m in months]
    # The median line is the median-rates case: the median Treasury rate plus the median premium, as the cases use them.
    med_rf = ctx.rates['median']['rf'] if 'median' in ctx.rates else inp.a.column(['rate_history', 'months'], 1, 'median')
    med_erp = ctx.rates['median']['erp'] if 'median' in ctx.rates else inp.a.column(['rate_history', 'months'], 2, 'median')
    med = med_rf + med_erp
    i_lo = min(range(len(sums)), key=lambda i: float(sums[i]))
    i_hi = max(range(len(sums)), key=lambda i: float(sums[i]))
    window = f'over the {len(months)} months from {labels[0]} to {labels[-1]}'
    total = 'Treasury rate plus the equity risk premium'
    past = dict(tense='past', subject=None)
    facts = [level('Treasury rate plus equity risk premium', sums[-1], 'pct', labels[-1], None, labels[-1], noun=total, **past),
             level('median Treasury rate plus median equity risk premium', med, 'pct', f'the median-rates case, {labels[0]} to {labels[-1]}', None,
                   noun='sum of the median Treasury rate and the median equity risk premium', when=window, **past),
             change('Treasury rate plus equity risk premium', sums[0], sums[-1], 'pct', f'{labels[0]} to {labels[-1]}', None, labels[0], labels[-1], noun=total, **past)]
    facts += [extreme('Treasury rate plus equity risk premium', list(zip(labels, sums)), which, 'pct', f'{labels[0]} to {labels[-1]}', 'months', noun=total,
                      span=[labels[0], labels[-1]], **past) for which in ('highest', 'lowest')]
    for fact in facts[-2:]:
        fact['from'], fact['to'] = labels[0], labels[-1]
    if i_hi != len(sums) - 1:
        # From the highest month to the latest: a change of the line, told as one ("fell 0.1 points from October 2026 to November 2026").
        facts.append(change('Treasury rate plus equity risk premium', sums[i_hi], sums[-1], 'pct', f'{labels[i_hi]} to {labels[-1]}', None, labels[i_hi], labels[-1],
                            fid='gap_to_the_highest_month', noun=total, **past))
    facts += [level('Treasury rate', inp.a.num('rate_history', 'months', len(months) - 1, 1), 'pct', labels[-1], None, labels[-1], **past),
              level('equity risk premium', inp.a.num('rate_history', 'months', len(months) - 1, 2), 'pct', labels[-1], None, labels[-1], **past)]
    facts += [level('Treasury rate, median', med_rf, 'pct', f'{labels[0]} to {labels[-1]}', None, noun='Treasury rate', measure='median', when=window, **past),
              level('equity risk premium, median', med_erp, 'pct', f'{labels[0]} to {labels[-1]}', None, noun='equity risk premium', measure='median', when=window, **past)]
    annotations = [{'x': i_lo, 'y': pc(sums[i_lo]), 'text': Txt('{}: {}', labels[i_lo], F(sums[i_lo], 'pct1')), 'dot': True, 'color': rc.GREY},
                   {'x': i_hi, 'y': pc(sums[i_hi]), 'text': Txt('{}: {}', labels[i_hi], F(sums[i_hi], 'pct1')), 'dot': True, 'color': rc.GREY, 'position': 'above'}]
    return Exhibit('rates_history', 'Treasury rate plus equity risk premium, by month', primitive='line_chart',
                   args={'x_labels': labels, 'series': [{'name': 'Treasury rate plus premium', 'values': [pc(v) for v in sums], 'role': 'subject', 'width': 2,
                                                         'end_text': Txt('{}: {}', labels[-1], F(sums[-1], 'pct1'))}],
                         'spec': {'fmt': 'pct0', 'value_fmt': 'pct2', 'include_zero': False, 'tick_every': 12, 'annotations': annotations, 'dots': True,
                                  'refs': [{'value': pc(med), 'label': Txt('Median rates: {} + {} = {}', F(med_rf, 'pct1'), F(med_erp, 'pct1'), F(med, 'pct1'))}],
                                  'label': f'Treasury rate plus the implied equity risk premium, monthly, {labels[0]} to {labels[-1]}'}},
                   data={'columns': ['Month', 'Treasury rate', 'Equity risk premium', 'Sum'],
                         'rows': [[labels[i], F(inp.a.num('rate_history', 'months', i, 1), 'pct2'), F(inp.a.num('rate_history', 'months', i, 2), 'pct2'), F(sums[i], 'pct2')] for i in range(len(months))]},
                   subtitle='Treasury rate plus the implied equity risk premium, by month; the dashed line is the median-rates case, the median Treasury rate plus the median premium',
                   source=source_line(inp, ['rates'], ['Historicals', 'Inputs']), sheets=['Historicals', 'Inputs'], units='%', facts=facts)


@builder('growth_grid', 'Value with the margin held at the base-year level, by extra growth and method', 'valuation')
def growth_grid(inp, ctx):
    cases = ctx.need_cases()
    held = inp.v.num('forecast_continuity', 'reported_operating_margin')
    if held is None:
        rev, _, oi = _base_year_margins(inp)
        held = oi / rev
    cols = [('Standard method, ' + lc(ctx.rates['plan']['label']), None, 'plan'), ('15% return, ' + lc(ctx.rates['plan']['label']), 0.15, 'plan')]
    for k in ('median', 'month'):
        if k in ctx.rates:
            cols.append((f'15% return, {lc(ctx.rates[k]["label"])}', 0.15, k))
    rows, facts, table = [], [], []
    for g in (0, 0.01, 0.02, 0.03):
        label = 'Base-case growth' if not g else f'+{int(g * 100)} point{"s" if g > 0.01 else ""} a year'
        row = []
        for name, method, k in cols:
            v = ctx.value(method, k, margins={'held': param(held)}, growth_added=param(lift(g)) if g else None)
            row.append(v)
        rows.append((label, row))
    held_words = f'with the operating margin held at its {inp.fy(inp.base_fy)} level'
    growth_words = {0: 'at base-case revenue growth', 0.01: 'with 1 more point of revenue growth a year', 0.02: 'with 2 more points of revenue growth a year',
                    0.03: 'with 3 more points of revenue growth a year'}
    for j, (name, method, k) in enumerate(cols):
        conds = [held_words, method_phrase(ctx, method), rates_phrase(ctx, k)]
        facts.append(change('value per share', rows[0][1][j], rows[-1][1][j], 'usd_per_share', f'margin held at {inp.fy(inp.base_fy)}; {name}; base growth to 3 more points a year', name,
                            'base-case growth', '+3 points a year', subject=inp.name, when='from base-case revenue growth to 3 more points a year', conditions=conds,
                            tense='present'))
        for (label, row), g in zip(rows, (0, 0.01, 0.02, 0.03)):
            facts.append(level('value per share', row[j], 'usd_per_share', f'margin held at {inp.fy(inp.base_fy)}; {name}; {label}', name, label, subject=inp.name,
                               conditions=[growth_words[g]] + conds, when='', tense='present'))
    facts.append(level('operating margin held', held, 'pct', f'reported, {inp.fy(inp.base_fy)}', inp.name, inp.fy(inp.base_fy), noun='operating margin', tense='past'))
    head = [f"Shift to each year's revenue growth, {inp.forecast_fy(1)} to {inp.forecast_fy(inp.horizon)}"] + [c[0] for c in cols]
    # The table prints the cents the data hold and the titles cite: a grid in whole dollars would print $29, $29 for $28.86 and $29.22.
    body = [[label] + [F(v, 'usd2') for v in row] for label, row in rows]
    return Exhibit('growth_grid', f'Value at the {inp.fy(inp.base_fy)} margin, by extra growth and method', form='table', primitive='table',
                   args={'head': head, 'rows': body}, data={'columns': head, 'rows': [[label] + [F(v, 'usd2') for v in row] for label, row in rows]},
                   subtitle=f'Value per share with the operating margin held at the {inp.fy(inp.base_fy)} level, by extra revenue growth and method',
                   source=source_line(inp, ['model', 'rates'], ['Cases', 'Sensitivity'], "Each extra dollar of revenue needs net new investment at the base case's sales-to-capital ratio; each cell is a full recalculation"),
                   sheets=['Cases', 'Sensitivity'], units='$ a share', facts=facts)


def _required(inp, ctx, shape, method, rates):
    key = (shape, method, rates)
    store = ctx.__dict__.setdefault('_required', {})
    if key not in store:
        try:
            store[key] = ctx.cases.solve(ctx.spec(method, rates), shape, inp.price)
        except (ExhibitError, ValueError, ArithmeticError):
            store[key] = None
    return store[key]


CAP_MARGIN = 0.95   # the highest operating margin tried; the engine refuses margins of 100% or more


def _unreached(inp, ctx, shape, method, rates):
    """(margin, value) at the highest margin tried, when no margin below it reaches the price; else None."""
    margins = _base_margins(inp)
    added = CAP_MARGIN - (float(margins[-1]) if shape == 'ramp' else max(float(m) for m in margins))
    try:
        value = ctx.value(method, rates, margins={'shape': shape, 'added': param(lift(CAP_MARGIN) - (margins[-1] if shape == 'ramp' else tmax(margins)))})
    except (ExhibitError, ValueError, ArithmeticError):
        return None
    if float(value) >= float(inp.price):
        return None
    reached = (margins[-1] if shape == 'ramp' else tavg(margins)) + (lift(CAP_MARGIN) - (margins[-1] if shape == 'ramp' else tmax(margins)))
    return reached, value


def _base_margins(inp):
    return [inp.cf('base', t, 'ebit_margin') for t in range(1, inp.horizon + 1)]


def _required_grid(inp, ctx, shape):
    ctx.need_cases()
    keys = ctx.rate_keys()
    margins = _base_margins(inp)
    f1, fn = inp.forecast_fy(1), inp.forecast_fy(inp.horizon)
    start = margins[-1] if shape == 'ramp' else tavg(margins)   # the base case's last-year margin, or its own average: the sign of the amount added
    when_for = (lambda sign: ramp_when(fn, f1, sign)) if shape == 'ramp' else (lambda sign: f'on average from {f1} to {fn} {level_words(sign)}')
    values, cells, facts, texts = [], [], [], {}
    for label, method in _method_rows(ctx):
        row = []
        for k in keys:
            d = _required(inp, ctx, shape, method, k)
            if d is None:
                row.append(None)
                miss = _unreached(inp, ctx, shape, method, k)
                if miss:
                    reached, value = miss
                    # The cell of the grid prints this text (a cell is never blank), at the whole dollars the grid's other cells print.
                    texts[(label, k)] = Txt('n.r. ({} at {})', F(value, 'usd0'), F(reached, 'pct0'))
                    top = (f'at a {pct_text(CAP_MARGIN)} operating margin in {fn} (the top of the range tried)' if shape == 'ramp' else
                           f'on a level path averaging {pct_text(reached)} with its highest year at {pct_text(CAP_MARGIN)} (the top of the range tried)')
                    unreached = level('value per share at the highest margin tried', value, 'usd_per_share',
                                      f'{label}, {ctx.rates[k]["label"]}: no margin up to {CAP_MARGIN:.0%} reaches the price', label, ctx.rates[k]['label'],
                                      subject=inp.name, when='', tense='present', noun='value per share',
                                      conditions=[top] + case_conditions(ctx, method, k))
                    unreached['bound'] = CAP_MARGIN   # the top of the grid of margins tried (a fraction): the figure the conditions and the grid's note print
                    facts.append(unreached)
                continue
            m = margins[-1] + d if shape == 'ramp' else tavg(margins) + d
            row.append(m)
            conds = case_conditions(ctx, method, k)
            cells.append((f'{label}, {ctx.rates[k]["label"]}', m, conds))
            sign = path_sign(m, start)
            facts.append(level('operating margin the price requires', m, 'pct', f'{label}, {ctx.rates[k]["label"]}, ' +
                               (f'reached in {fn} on {ramp_base(sign, "the last forecast year")}' if shape == 'ramp' else 'ten-year average, every year moved by the same amount'),
                               label, ctx.rates[k]['label'], window=(f1, fn), measure='requirement', noun='operating margin', subject=inp.name, when=when_for(sign),
                               conditions=conds, tense='present', path=sign))
        values.append(row)
    if not cells:
        raise Skip('no version of the method reaches the price at any margin in range')
    # The year the requirement is reached by (a ramp) or the years it is averaged over (a level path): the facts carry
    # what their time phrase prints.
    # A record over several paths says no direction unless they all go one way.
    req = lambda group: dict(subject=None, noun='operating margin the share price requires', tense='present',
                             when=when_for(joint_sign(path_sign(v, start) for _, v, _ in group)), path=joint_sign(path_sign(v, start) for _, v, _ in group),
                             **({'at': fn} if shape == 'ramp' else {'span': [f1, fn]}))
    facts += [extreme('operating margin the price requires', cells, which, 'pct', 'method and rates', 'cells', **req(cells)) for which in ('highest', 'lowest')]
    # The floor on the method the value steps and the paths the share price requires use (15% after the forecast), so floor and gap match.
    fifteen = [(name, v, c) for name, v, c in cells if name.startswith('15% after the forecast')]
    facts.append(extreme('operating margin the price requires at a 15% return', fifteen, 'lowest', 'pct', '15% return, by rates', 'cells', **req(fifteen)))
    peak = [(inp.fy(y), inp.h('operating_income', y) / inp.h('revenue', y)) for y in inp.years if inp.h('operating_income', y) is not None and inp.h('revenue', y) is not None]
    if peak:
        facts.append(margin_record(inp, peak))
    facts.append(level('operating margin, base case', margins[-1] if shape == 'ramp' else tavg(margins), 'pct',
                       f'{fn}' if shape == 'ramp' else 'ten-year average', 'Base', subject=inp.name, noun='operating margin', tense='present',
                       conditions=[SCENARIO_PHRASE['base']], **({'when': f'in {fn}'} if shape == 'ramp' else {'measure': 'average', 'when': f'from {f1} to {fn}'})))
    return keys, values, facts, texts


def _grid_rows(rows, keys, values, texts, ctx):
    """The table of a required-margin grid, at the decimals the grid prints (pct1): a table never carries a finer figure than the chart."""
    return [[r] + [F(v, 'pct1') if v is not None else texts.get((r, k), NA) for v, k in zip(row, keys)] for r, row in zip(rows, values)]


def _grid_words(rows, keys, values, texts):
    """What each empty cell of a grid prints: its text ("n.r. ($309 at 95%)"), or n.a.; a cell with a figure prints that."""
    return [[None if v is not None else texts.get((r, k), NA) for v, k in zip(row, keys)] for r, row in zip(rows, values)]


def _grid_note(texts, shape='ramp'):
    top = pct_text(CAP_MARGIN)
    if not texts:
        said = ''
    elif shape == 'ramp':
        said = f'; n.r.: no margin up to {top} in the last forecast year reaches the price, and the cell gives the value at {top}'
    else:
        said = f'; n.r.: no level path with a year up to {top} reaches the price, and the cell gives the value at the highest path tried and its average margin'
    return said + "; the paths the share price requires in the other exhibits use the 15% row"


@builder('required_margin_steps', 'The year-ten margin the price requires, by method and rates', 'valuation')
def required_margin_steps(inp, ctx):
    keys, values, facts, texts = _required_grid(inp, ctx, 'ramp')
    cols, rows = [ctx.rates[k]['label'] for k in keys], [m[0] for m in _method_rows(ctx)]
    n = inp.horizon
    return Exhibit('required_margin_steps', f'Operating margin in {inp.forecast_fy(n)} that makes value equal the share price', form='grid', primitive='heat_grid',
                   args={'row_labels': rows, 'col_labels': cols, 'values': [[pc(v) if v is not None else None for v in row] for row in values],
                         'spec': {'fmt': 'pct1', 'corner': 'Return on new capital after the forecast', 'cell_text': _grid_words(rows, keys, values, texts),
                                  'caption': f'Operating margin in {inp.forecast_fy(n)} that makes {inp.possessive()} value equal the share price'}},
                   data={'columns': ['Return on new capital'] + cols, 'rows': _grid_rows(rows, keys, values, texts, ctx)},
                   subtitle=f'Operating margin in {inp.forecast_fy(n)} that makes value equal the share price; each path is the base case\'s margins plus an amount that grows evenly from nothing in {inp.forecast_fy(1)} to {inp.forecast_fy(n)}, and the margin is then held' + _grid_note(texts),
                   source=source_line(inp, ['model', 'rates'], ['Sensitivity', 'Cases'], 'Each margin is solved and recalculated to match the price under the stated inputs'),
                   sheets=['Sensitivity', 'Cases'], units='% of revenue', facts=facts)


@builder('required_margin_level', 'The average margin the price requires on a level path, by method and rates', 'valuation')
def required_margin_level(inp, ctx):
    keys, values, facts, texts = _required_grid(inp, ctx, 'level')
    cols, rows = [ctx.rates[k]['label'] for k in keys], [m[0] for m in _method_rows(ctx)]
    n = inp.horizon
    return Exhibit('required_margin_level', 'Average operating margin the price requires, the same change every year', form='grid', primitive='heat_grid',
                   args={'row_labels': rows, 'col_labels': cols, 'values': [[pc(v) if v is not None else None for v in row] for row in values],
                         'spec': {'fmt': 'pct1', 'corner': 'Return on new capital after the forecast', 'cell_text': _grid_words(rows, keys, values, texts),
                                  'caption': f'Average operating margin, {inp.forecast_fy(1)} to {inp.forecast_fy(n)}, that makes {inp.possessive()} value equal the share price'}},
                   data={'columns': ['Return on new capital'] + cols, 'rows': _grid_rows(rows, keys, values, texts, ctx)},
                   subtitle=f'Average operating margin, {inp.forecast_fy(1)} to {inp.forecast_fy(n)}, that makes value equal the share price, when every year of the forecast is moved by the same amount' + _grid_note(texts, 'level'),
                   source=source_line(inp, ['model', 'rates'], ['Sensitivity', 'Cases'], 'Each margin is solved and recalculated to match the price under the stated inputs'),
                   sheets=['Sensitivity', 'Cases'], units='% of revenue', facts=facts)


def margin_record(inp, peak):
    """The highest reported operating margin of the fifteen fiscal years shown, the workbook's "Highest operating margin,
    fifteen fiscal years"; a record with a year missing is no record, and a year held before the fifteen that reached
    it is named with it (rule 10)."""
    fact = extreme('reported operating margin', peak, 'highest', 'pct', f'{peak[0][0]} to {peak[-1][0]}', 'years', subject=inp.name, noun='operating margin',
                   span=[peak[0][0], peak[-1][0]], tense='past')
    fact['from'], fact['to'] = peak[0][0], peak[-1][0]
    _, gaps = span([y for y in inp.years if inp.h('operating_income', y) is not None and inp.h('revenue', y) is not None])
    if gaps:
        fact['missing'] = ', '.join(inp.fy(y) for y in gaps)
    else:
        ex._record_beyond(fact, [(label, lift(v)) for label, v in held_before(inp, lambda y: ratio(inp.h('operating_income', y), inp.h('revenue', y)))])
    return fact


def path_conditions(ctx, method, rates):
    """The words for one of the share price's margin paths."""
    return [f"on the path the share price requires {method_phrase(ctx, method)} {rates_phrase(ctx, rates)}"]


def path_sign(end, start):
    """'up', 'down' or 'flat': the sign of the amount a path the share price requires adds to the base case, the end less the base
    case's own end (its last-year margin, or its average for a level path). Every direction word that describes such a path is
    read from this: the amount grows evenly, so every year's addition has this sign, while the margin keeps the base case's
    year-to-year shape and says nothing of its own direction."""
    d = float(end) - float(start)
    return 'up' if d > 1e-9 else ('down' if d < -1e-9 else 'flat')


def joint_sign(signs):
    """One sign for several paths: theirs when they agree, 'mixed' when they differ (the words then name no direction)."""
    signs = set(signs)
    return signs.pop() if len(signs) == 1 else 'mixed'


def ramp_words(sign):
    """The verb for the amount a path the share price requires adds to the base case's margins: 'raised' where the amount is
    positive, 'lowered' where it is negative, 'adjusted' for no amount or for paths of different signs. The amount grows evenly
    to the last forecast year, so every year's addition has the sign of the last; the margin itself keeps the base case's
    year-to-year shape, so no word here says which way the margin moves from one year to the next."""
    return {'up': 'raised', 'down': 'lowered'}.get(sign, 'adjusted')


def ramp_base(sign, fn):
    """The base case's margins with the amount the path adds, in the words every text uses for a required path."""
    return f"the base case's margins {ramp_words(sign)} by an amount that grows evenly to {fn}"


def ramp_when(fn, f1, sign):
    return f"in {fn} on {ramp_base(sign, 'the last forecast year')}"


def level_words(sign):
    """The same amount added to every year of a forecast, taken from it, or (the paths differ in sign) moved by."""
    return {'up': 'with the same amount added to every year of the forecast',
            'down': 'with the same amount taken from every year of the forecast'}.get(sign, 'with every year of the forecast moved by the same amount')


def ramp_condition(lev, fn, sign):
    return f"with {ramp_base(sign, 'the last forecast year')} so that the operating margin reaches {fmt_level(lev)} in {fn}"


def _price_paths(inp, ctx):
    """[(label, key, added points)]: the path the share price requires with new capital earning 15%, at the most generous rates first.

    With a rate history these are the month that gives the highest value and the ten-year medians
    (the standard method's path, usually far above both, is in the required-margin grids); without
    one, the standard method and 15% at today's rates.
    """
    if 'month' in ctx.rates or 'median' in ctx.rates:
        paths = [(f'The price, 15% at {lc(ctx.rates[k]["label"])}', (0.15, k)) for k in ('month', 'median') if k in ctx.rates]
    else:
        paths = [('The price, standard method', (None, 'plan')), (f'The price, 15% return', (0.15, 'plan'))]
    out = []
    for label, (method, k) in paths:
        d = _required(inp, ctx, 'ramp', method, k)
        if d is not None:
            out.append((label, (method, k), d))
    return out


PRICE_REQUIREMENT_ROWS = {'revenue_growth': ('Revenue growth a year, every forecast year shifted', 'pct2', 'over_forecast'),
                          'ebit_margin': ('Operating margin, every forecast year shifted (average)', 'pct1', 'over_forecast'),
                          'terminal_roic': ('Return on new capital after the forecast', 'pct1', None),
                          'sales_to_capital': ('Sales-to-capital ratio, every forecast year', 'x1', None),
                          'terminal_growth': ('Terminal growth', 'pct2', None)}
# How each requirement reads in a sentence: (noun, suffix, time phrase).
PRICE_REQUIREMENT_WORDS = {'revenue_growth': ('revenue growth', 'a year', 'on average over the forecast with every year shifted by the same amount'),
                           'ebit_margin': ('operating margin', '', 'on average over the forecast with every year shifted by the same amount'),
                           'terminal_roic': ('return on new capital after the forecast', '', ''),
                           'sales_to_capital': ('sales-to-capital ratio', '', 'in every forecast year'),
                           'terminal_growth': ('terminal growth rate', '', '')}


@builder('price_requirements', 'What the price requires, one input at a time', 'valuation')
def price_requirements(inp, ctx):
    rows_in = inp.v.raw('price_requirements', 'rows') or []
    if not rows_in:
        raise Skip('the run holds no price requirements')
    rows, facts = [], []
    others = ['with every other input as in the base case'] + case_conditions(ctx, None, 'plan')
    legend = {}      # the symbols a cell prints, and so the only ones the source defines
    for i, r in enumerate(rows_in):
        name, form, path_key = PRICE_REQUIREMENT_ROWS.get(r.get('input'), (r.get('label', r.get('input')), 'num2', None))
        noun, suffix, when = PRICE_REQUIREMENT_WORDS.get(r.get('input'), (name.lower(), '', ''))
        get = lambda *path: inp.v.num('price_requirements', 'rows', i, *path)
        house = get('house_path', path_key) if path_key and get('house_path', path_key) is not None else get('house')
        if house is None:
            continue
        unit = 'x' if form.startswith('x') else 'pct'
        capital = r.get('house_sales_to_capital_path') if r.get('input') == 'sales_to_capital' else None
        varies = bool(capital and len(set(capital)) > 1)
        house_cell = F(house, form)
        if varies:
            name = 'Sales to capital, one ratio in all years'
            house_cell = Txt('{} to {}', F(get('house_sales_to_capital_path', 0), form),
                             F(get('house_sales_to_capital_path', len(capital) - 1), form))
            legend['capital'] = 'the base column shows the first and last sales-to-capital ratios. The test applies one ratio throughout'
        averaged = bool(path_key and when.startswith('on average'))
        base_fact = level(f'{name.lower()}, base case', house, unit, 'base case', 'Base', subject=inp.name, noun=noun, suffix=suffix or None,
                          when='in the first forecast year' if varies else 'over the forecast' if averaged else ('in every forecast year' if when == 'in every forecast year' else ''),
                          conditions=[SCENARIO_PHRASE['base']], tense='present', **({'measure': 'average'} if averaged else {}))
        if r.get('status') == 'solved':
            needed = get('needed_path', path_key) if path_key and get('needed_path', path_key) is not None else get('needed')
            rows.append([name, house_cell, F(needed, form)])
            facts += [base_fact,
                      level(f'{name.lower()} the price requires', needed, unit, 'one input changed, all others fixed', inp.name, measure='requirement',
                            noun=noun, suffix=suffix or None, when=when, conditions=others, tense='present')]
        elif r.get('status') == 'not_reachable' and get('closest_value') is not None and get('at') is not None:
            at = get('at_path', path_key) if path_key and get('at_path', path_key) is not None else get('at')
            if abs(float(get('closest_value')) - float(ctx.standard)) < 0.005:
                # The value does not move with this input on the standard method (new capital earns its cost), so no level reaches the price.
                rows.append([name, house_cell, Txt('n.m.: value does not move with this input')])
                legend['n.m.'] = 'n.m.: the value does not move with the input on the standard method, where new capital earns its cost'
                facts.append(base_fact)
                continue
            legend['n.r.'] = 'n.r.: no level in the range tried reaches the price, and the value at the end of the range is shown'
            rows.append([name, house_cell, Txt('n.r.: {} at {}', F(get('closest_value'), 'usd2'), F(at, form))])
            facts += [base_fact,
                      level(f'value per share at the end of the range tried for {name.lower()}', get('closest_value'), 'usd_per_share', 'below the price', inp.name,
                            noun='value per share', when='', tense='present',
                            conditions=[f'with the {noun} at the end of the range tried'] + others)]
    rd = inp.v.raw('reverse_dcf') or {}
    if rd.get('status') == 'solved' and rd.get('constant_annual_growth_solutions'):
        g = inp.v.num('reverse_dcf', 'constant_annual_growth_solutions', 0)
        house = cagr(_base_revenue(inp), inp.cf('base', inp.horizon, 'revenue'), inp.horizon)
        rows.append(['Revenue growth a year, one rate for every forecast year', F(house, 'pct2'), F(g, 'pct2')])
        legend['growth'] = ('base revenue growth is the compound annual rate of the original forecast. The shift preserves '
                            'yearly differences and the constant rate replaces all years')
        win = (inp.fy(inp.base_fy), inp.forecast_fy(inp.horizon))
        facts += [level('revenue growth a year the price requires, one rate for every year', g, 'pct', 'reverse DCF, the margin path of the base case', inp.name,
                        measure='requirement', noun='revenue growth', suffix='a year', when='at one rate in every forecast year',
                        conditions=['on the margin path of the base case'] + others[1:], tense='present'),
                  level('revenue growth a year, base case', house, 'pct', 'compound over the forecast', 'Base', subject=inp.name, window=win, measure='rate', noun='revenue',
                        conditions=[SCENARIO_PHRASE['base']], tense='present')]
    ir = inp.v.raw('implied_return_at_price', 'scenarios', 'base') or {}
    if ir.get('status') == 'solved':
        rows.append(['Flat discount rate matching base value or price', F(inp.v.num('implied_return_at_price', 'scenarios', 'base', 'required_return_flat_equivalent'), 'pct1'),
                     F(inp.v.num('implied_return_at_price', 'scenarios', 'base', 'implied_return'), 'pct1')])
        facts += [level('return the price implies', inp.v.num('implied_return_at_price', 'scenarios', 'base', 'implied_return'), 'pct', 'base case, a flat rate', 'Base',
                        subject=None, noun='return the share price implies', when='', conditions=[SCENARIO_PHRASE['base'], 'as one flat rate'], tense='present'),
                  level('required return, flat equivalent', inp.v.num('implied_return_at_price', 'scenarios', 'base', 'required_return_flat_equivalent'), 'pct', 'base case', 'Base',
                        subject=None, noun='return the model discount rates require', when='', conditions=[SCENARIO_PHRASE['base'], 'as one flat rate'], tense='present')]
    if len(rows) < 2:
        raise Skip('fewer than two price requirements were solved or bounded')
    head = ['Input tested', 'Base case', 'What the price requires']
    if ir.get('terminal_return_tracks_rate'):
        legend['rate'] = 'the flat rate also determines what new capital earns after the forecast, with terminal growth fixed'
    return Exhibit('price_requirements', 'What the price requires, one input at a time', form='table', primitive='table',
                   args={'head': head, 'rows': rows}, data={'columns': head, 'rows': rows},
                   subtitle='Separate tests of what would make base value equal the share price. Each row preserves the other operating and financing rules',
                   source=source_line(inp, ['model'], ['Sensitivity'],
                                      '; '.join(legend[k] for k in ('n.r.', 'n.m.', 'growth', 'capital', 'rate') if k in legend) or None),
                   sheets=['Sensitivity'], units='mixed', facts=facts)


@builder('margin_paths', 'Operating margin: reported, the scenarios, and the paths the price requires', 'valuation')
def margin_paths(inp, ctx):
    ctx.need_cases()
    years = [y for y in inp.years if inp.h('operating_income', y) is not None and inp.h('revenue', y) is not None]
    n = inp.horizon
    if not years or years[-1] != inp.base_fy:
        raise Skip('the history does not reach the base year')
    reported = [inp.h('operating_income', y) / inp.h('revenue', y) for y in years]
    labels = [inp.fy(y) for y in years] + [inp.forecast_fy(t) for t in range(1, n + 1)]
    pad = [None] * (len(years) - 1)
    series = [{'name': 'Reported', 'values': [pc(v) for v in reported] + [None] * n, 'role': 'subject', 'width': 2.5, 'label': False}]
    labels_h = [inp.fy(y) for y in years]
    record = margin_record(inp, list(zip(labels_h, reported)))
    _, gaps = span(years)
    facts = [level('operating margin', reported[-1], 'pct', f'reported, {inp.fy(years[-1])}', inp.name, inp.fy(years[-1]), tense='past'), record]
    mark = (record['value'], f'the highest of its fiscal years from {labels_h[0]} to {labels_h[-1]} (in {record["entity"]})')
    fn = inp.forecast_fy(n)
    for s, role, dash in (('bull', 'context', '2 4'), ('base', 'subject', '6 4'), ('bear', 'context', '2 4')):
        path = [inp.cf(s, t, 'ebit_margin') for t in range(1, n + 1)]
        series.append({'name': SCENARIO_NAMES[s] if s != 'base' else 'Base case', 'values': pad + [pc(reported[-1])] + [pc(v) for v in path], 'role': role, 'dash': dash, 'width': 1.6})
        facts.append(level('operating margin', path[-1], 'pct', f'{SCENARIO_NAMES[s].lower()} case, {fn}', SCENARIO_NAMES[s], fn, subject=inp.name,
                           conditions=[SCENARIO_PHRASE[s]], tense='present'))
        if not gaps:
            facts.append(crossing('operating margin', [(inp.forecast_fy(t), path[t - 1]) for t in range(1, n + 1)], mark, f'{SCENARIO_NAMES[s].lower()} case',
                                  subject=inp.name, noun='operating margin', conditions=[SCENARIO_PHRASE[s]], tense='present', when='',
                                  beyond=record.get('beyond'), beyond_value=record.get('beyond_value'),
                                  runner_up=(record['runner_up'], record['runner_up_value']), base_value=reported[-1]))
    base = _base_margins(inp)
    for label, (method, k), d in _price_paths(inp, ctx):   # d, the amount added in the last year, is the sign of the path's wording
        path = [m + d * (t / float(max(n - 1, 1))) for t, m in enumerate(base)]
        series.append({'name': label, 'values': [None] * len(years) + [pc(v) for v in path], 'role': 'contrast', 'width': 2, 'dash': None if not series[-1]['name'].startswith('The price') else '4 3'})
        sign = path_sign(path[-1], base[-1])
        facts.append(level('operating margin the price requires', path[-1], 'pct', f'{label}, {fn}, on {ramp_base(sign, "the last forecast year")}', label, fn, measure='requirement',
                           subject=inp.name, noun='operating margin', when=ramp_when(fn, inp.forecast_fy(1), sign),
                           conditions=case_conditions(ctx, method, k), tense='present', path=sign))
        if not gaps:
            facts.append(crossing('operating margin', [(inp.forecast_fy(t), path[t - 1]) for t in range(1, n + 1)], mark, label, subject=inp.name,
                                  noun='operating margin', conditions=path_conditions(ctx, method, k), tense='present', when='',
                                  beyond=record.get('beyond'), beyond_value=record.get('beyond_value'),
                                  runner_up=(record['runner_up'], record['runner_up_value']), base_value=reported[-1]))
    top = max(range(len(reported)), key=lambda i: float(reported[i]))
    refs = [{'value': pc(reported[top]), 'label': Txt('Highest reported, {}: {}', inp.fy(years[top]), F(reported[top], 'pct1'))}]
    return Exhibit('margin_paths', 'Operating margin: reported, the scenarios, and the paths the share price requires', primitive='line_chart',
                   args={'x_labels': labels, 'series': series,
                         'spec': {'fmt': 'pct0', 'value_fmt': 'pct1', 'tick_every': 4, 'forecast_from': len(years), 'refs': refs, 'height': 320,
                                  'label': f"{inp.possessive()} operating margin: reported, the three scenarios, and the paths the share price requires"}},
                   data={'columns': ['', 'Reported'] + [s['name'] for s in series[1:]],
                         'rows': [[labels[i]] + [F(s['values'][i] / 100, 'pct1') if s['values'][i] is not None else '' for s in series] for i in range(len(labels))]},
                   subtitle='Operating margin: reported, the three scenarios, and the paths the share price requires; each path the share price requires is the base case\'s margins plus an amount that grows evenly to the last forecast year, and is then held',
                   source=source_line(inp, ['filings', 'model'], ['Historicals', 'Inputs', 'Cases']), sheets=['Historicals', 'Inputs', 'Cases'], units='% of revenue', facts=facts)


def _margin_levels(inp, ctx, count=6, reach=None):
    base10 = float(_base_margins(inp)[-1])
    step = 0.01 if base10 < 0.15 else (0.02 if base10 < 0.30 else 0.05)
    center = round(base10 / step) * step
    levels = [round(center + k * step, 4) for k in range(-2, count - 2)]
    if reach is not None:
        while levels[-1] < reach and len(levels) < 16:
            levels.append(round(levels[-1] + step, 4))
    return [lev for lev in levels if lev > 0], step


@builder('value_by_margin', 'Value per share by year-ten margin and method', 'valuation')
def value_by_margin(inp, ctx):
    ctx.need_cases()
    base10 = _base_margins(inp)[-1]
    levels, step = _margin_levels(inp, ctx)
    cols = [('Standard method, ' + lc(ctx.rates['plan']['label']), None, 'plan')]
    for k in ('median', 'month'):
        if k in ctx.rates:
            cols.append((f'15% return, {lc(ctx.rates[k]["label"])}', 0.15, k))
    values, facts = [], []
    for lev in levels:
        row = [ctx.value(m, k, margins={'shape': 'ramp', 'added': param(lift(lev) - base10)}) for _, m, k in cols]
        values.append(row)
    fn = inp.forecast_fy(inp.horizon)
    for j, (name, method, k) in enumerate(cols):
        conds = case_conditions(ctx, method, k)
        slope = (values[-1][j] - values[0][j]) / ((levels[-1] - levels[0]) * 100)
        facts.append(level('value per point of year-ten margin', slope, 'usd_per_share', f'{name}; the base case\'s margins plus an amount that grows evenly', name, subject=inp.name,
                           noun=f'value per share for each point of {fn} operating margin', when='', conditions=[f"with the base case's margins plus an amount that grows evenly to {fn}"] + conds,
                           tense='present'))
        for lev, row in zip(levels, values):
            facts.append(level('value per share', row[j], 'usd_per_share', f'{name}; {fn} margin {lev:.0%}', name, f'{lev:.0%} margin', subject=inp.name, when='',
                               conditions=[ramp_condition(lev, fn, path_sign(lev, base10))] + conds, tense='present', path=path_sign(lev, base10)))
    rows = [fmt_level(lev) for lev in levels]
    return Exhibit('value_by_margin', 'Value per share by year-ten margin and method', form='grid', primitive='heat_grid',
                   args={'row_labels': rows, 'col_labels': [c[0] for c in cols], 'values': values,
                         'spec': {'fmt': 'usd0', 'corner': f'Operating margin in {inp.forecast_fy(inp.horizon)}', 'threshold': inp.price,
                                  'caption': f'{inp.possessive()} value per share by the operating margin reached in {inp.forecast_fy(inp.horizon)} and by method'}},
                   data={'columns': ['Margin'] + [c[0] for c in cols], 'rows': [[r] + [F(v, 'usd0') for v in row] for r, row in zip(rows, values)]},
                   subtitle=f'Value per share at a given operating margin in {inp.forecast_fy(inp.horizon)}, the base case\'s margins plus an amount that grows evenly to that year',
                   source=source_line(inp, ['model', 'rates'], ['Sensitivity', 'Cases'], 'Each cell is a full recalculation'),
                   sheets=['Sensitivity', 'Cases'], units='$ a share', facts=facts)


def fmt_level(lev):
    return pct_text(lev)


@builder('value_by_terminal_margin', 'Value per share by the margin reached in the last forecast year', 'valuation')
def value_by_terminal_margin(inp, ctx):
    ctx.need_cases()
    base10 = _base_margins(inp)[-1]
    d = _required(inp, ctx, 'ramp', None, 'plan')
    reach = float(base10 + d) if d is not None else None
    levels, step = _margin_levels(inp, ctx, count=6, reach=reach)
    values = [ctx.value(None, 'plan', margins={'shape': 'ramp', 'added': param(lift(lev) - base10)}) for lev in levels]
    fn = inp.forecast_fy(inp.horizon)
    conds = case_conditions(ctx, None, 'plan')
    facts = [level('value per point of year-ten margin', (values[-1] - values[0]) / ((levels[-1] - levels[0]) * 100), 'usd_per_share', 'standard method; the base case\'s margins plus an amount that grows evenly',
                   inp.name, noun=f'value per share for each point of {fn} operating margin', when='', conditions=[f"with the base case's margins plus an amount that grows evenly to {fn}"] + conds, tense='present')]
    facts += [level('value per share', v, 'usd_per_share', f'standard method; {fn} margin {lev:.0%}', inp.name, f'{lev:.0%} margin', when='', tense='present',
                    conditions=[ramp_condition(lev, fn, path_sign(lev, base10))] + conds, path=path_sign(lev, base10)) for lev, v in zip(levels, values)]
    if d is not None:
        sign = path_sign(base10 + d, base10)
        facts.append(level('operating margin the price requires', base10 + d, 'pct', f'standard method, {fn}, on {ramp_base(sign, "the last forecast year")}', inp.name, measure='requirement',
                           noun='operating margin', when=ramp_when(fn, inp.forecast_fy(1), sign), conditions=conds, tense='present',
                           places=0, path=sign))   # read off a table whose rows step a whole point of margin
    annotations = [{'x': pc(base10), 'y': ctx.standard, 'dot': True, 'text': Txt('Base case: {} at {}', F(ctx.standard, 'usd0'), F(base10, 'pct1'))}]
    return Exhibit('value_by_terminal_margin', 'Value per share by the year-ten margin', primitive='line_chart',
                   args={'x_labels': [fmt_level(lev) for lev in levels], 'series': [{'name': 'Value per share', 'values': values, 'role': 'subject', 'label': False}],
                         'spec': {'fmt': 'usd0', 'value_fmt': 'usd2', 'x_values': [lev * 100 for lev in levels], 'annotations': annotations,
                                  'x_ticks': [(lev * 100, fmt_level(lev)) for lev in levels],
                                  'refs': [{'value': inp.price, 'label': Txt('Share price {}', F(inp.price, 'usd0'))}],
                                  'label': f"{inp.possessive()} value per share by the operating margin reached in {inp.forecast_fy(inp.horizon)}, standard method"}},
                   data={'columns': [f'Operating margin in {inp.forecast_fy(inp.horizon)}', 'Value per share'],
                         'rows': [[fmt_level(lev), F(v, 'usd2')] for lev, v in zip(levels, values)]},
                   subtitle=f'Value per share on the standard method at {lc(ctx.rates["plan"]["label"])}, by the operating margin reached in {inp.forecast_fy(inp.horizon)}, with the base case\'s margins plus an amount that grows evenly to that year',
                   source=source_line(inp, ['model'], ['Sensitivity', 'Cases'], 'Each point is a full recalculation'),
                   sheets=['Sensitivity', 'Cases'], units='$ a share', facts=facts)


def _apart_from(series, t, last):
    """True when, from year ``t`` to ``last``, every pair of paths keeps the order it has in ``t`` and is at least the range of error
    apart in every year: the first year from which each pair stays apart (a path that starts below another and crosses it is not
    apart in its first year, nor in any year before the crossing)."""
    first = series[t]
    for i, a in enumerate(first):
        for j in range(i + 1, len(first)):
            sign = a < first[j]
            for u in range(t, last + 1):
                x, y = series[u][i], series[u][j]
                if (x < y) != sign or abs(x - y) < NOISE_BAND:
                    return False
    return True


@builder('signposts', 'Signposts: the level each path reaches by year, and its value', 'valuation')
def signposts(inp, ctx):
    n = need(inp.horizon or None, 'no forecast')
    paths = _price_paths(inp, ctx) if ctx.cases else []
    base = _base_margins(inp)
    path_margin = lambda d, t: base[t - 1] + d * ((t - 1) / float(max(n - 1, 1)))
    # Show only the years from which every path stays at least the range of error from every other, on the same side, to the last
    # forecast year (rule 9): the base, optimistic and pessimistic cases and each of the paths the share price requires, all pairs. A
    # year where two paths sit within the band cannot tell them apart in one year's results, and a year before two paths cross has
    # them in the other order than the years after it, so neither is a signpost.
    series = {t: [float(inp.cf(sc, t, 'ebit_margin')) for sc in SCENARIOS] + [float(path_margin(d, t)) for _, _, d in paths] for t in range(1, n + 1)}
    spreads = {t: min(abs(a - c) for i, a in enumerate(ms) for c in ms[i + 1:]) for t, ms in series.items()}
    apart = [t for t in range(1, n + 1) if _apart_from(series, t, n)]
    if not apart:
        raise Skip(f'there is no forecast year from which all the paths stay at least {NOISE_BAND:.1%} of operating margin apart, so no year tells them apart')
    pick = [apart[round(i * (len(apart) - 1) / 4)] for i in range(5)] if len(apart) > 5 else apart
    years = sorted(dict.fromkeys(pick))[:5]
    head = ['Signal'] + [Txt('{} ({})', SCENARIO_NAMES[s], F(inp.v.num('scenarios', s, 'per_share_value'), 'usd0')) for s in SCENARIOS] + \
           [Txt('{} ({})', label, F(inp.price, 'usd0')) for label, _, _ in paths]
    rows, facts = [], [level('range of error in operating margin', lift(NOISE_BAND), 'pct', 'paths closer than this in operating margin cannot be told apart in one year', None,
                             fid='noise_band', subject=None, spread=True, noun='range of error', when='', tense='present'),
                       level('smallest gap between two paths in a year shown', tmin([lift(spreads[t]) for t in years]), 'pct', 'the closest two paths in the years shown',
                             None, fid='smallest_gap_shown', subject=None, spread=True, noun='smallest gap between two paths in the years shown', when='', tense='present')]
    for t in years:
        line = [f'Operating margin, {inp.forecast_fy(t)}'] + [F(inp.cf(s, t, 'ebit_margin'), 'pct1') for s in SCENARIOS]
        for s in SCENARIOS:
            facts.append(level('operating margin', inp.cf(s, t, 'ebit_margin'), 'pct', f'{SCENARIO_NAMES[s].lower()} case, {inp.forecast_fy(t)}', SCENARIO_NAMES[s], inp.forecast_fy(t),
                               subject=inp.name, conditions=[SCENARIO_PHRASE[s]], tense='present'))
        for label, (method, k), d in paths:
            m = path_margin(d, t)
            line.append(F(m, 'pct1'))
            facts.append(level('operating margin on the price\'s path', m, 'pct', f'{label}, {inp.forecast_fy(t)}', label, inp.forecast_fy(t), subject=inp.name,
                               noun='operating margin', conditions=path_conditions(ctx, method, k), tense='present'))
        rows.append(line)
    rows.append(['Value per share'] + [F(inp.v.num('scenarios', s, 'per_share_value'), 'usd0') for s in SCENARIOS] + [F(inp.price, 'usd0') for _ in paths])
    of = _operating(inp)
    if of and n >= 2:
        comps = sorted(of['components'], key=lambda c: -float(c['base_revenue']))
        fee = [c for c in comps if float(inp.v.raw('operating_forecasts', 'scenarios', 'base', 'cashflows', 1, 'components', c['name'], 'gross_margin')) >= 0.9]
        chosen = [c for c in comps if c not in fee][:2] + fee[:2]
        for comp in chosen:
            label = component_label(inp, ctx, comp['name'])
            get = lambda s, f: inp.v.num('operating_forecasts', 'scenarios', s, 'cashflows', 1, 'components', comp['name'], f)
            if float(get('base', 'gross_margin')) >= 0.9:
                rows.append([f'{label}, revenue {inp.forecast_fy(2)} ($B)'] + [F(get(s, 'revenue'), 'B1') for s in SCENARIOS] + [NA] * len(paths))
            else:
                rows.append([f'{label} gross margin, {inp.forecast_fy(2)}'] + [F(get(s, 'gross_margin'), 'pct1') for s in SCENARIOS] + [NA] * len(paths))
    for s in SCENARIOS:
        facts.append(level('value per share', inp.v.num('scenarios', s, 'per_share_value'), 'usd_per_share', f'{SCENARIO_NAMES[s].lower()} case', SCENARIO_NAMES[s],
                           subject=inp.name, conditions=case_conditions(ctx, None, 'plan', s), when='', tense='present'))
    return Exhibit('signposts', 'Signposts: each path by year', form='table', primitive='table',
                   args={'head': head, 'rows': rows}, data={'columns': head, 'rows': rows},
                   subtitle=("The level each path reaches by year, and the model value on each path; the years shown are those from which every path, "
                             + ("the three scenarios and each of the paths the share price requires, " if paths else 'each of the three scenarios, ')
                             + "stays on the same side of every other to the last forecast year, at least 0.5 points of operating margin from every other, the range of error, within which one year's results cannot tell two paths apart"
                             + ("; each path the share price requires is worth the share price" if paths else '')),
                   source=source_line(inp, ['model'], ['Inputs', 'Cases'], "Operating margins are operating profit over total revenue; each path the share price requires is the base case's margins plus an amount that grows evenly to the last forecast year"),
                   sheets=['Inputs', 'Cases'], units='% of revenue', facts=facts)


@builder('buybacks', 'The average price paid for repurchased shares, against the model values', 'valuation')
def buybacks(inp, ctx):
    sources = inp.records.get('sources') or []
    src = next((s for s in sources if isinstance(s, dict) and s.get('kind') == 'sec_facts' and isinstance(s.get('data'), dict)
                and (s['data'].get('historical_baseline') or {}).get('rows')), None)
    need(src, 'the run holds no reported repurchase history')
    rows = src['data']['historical_baseline']['rows']
    sd = inp.docs['sources']
    by_end = {v: k for k, v in inp.ends.items()}
    pts = [(i, r) for i, r in enumerate(rows) if r.get('average_repurchase_price')]
    if len(pts) < 2:
        raise Skip('fewer than two years with a stated average repurchase price')
    labels = [inp.fy(by_end.get(r['fiscal_year_end'], int(r['fiscal_year_end'][:4]))) for _, r in pts]
    prices = [sd.num({'id': src['id']}, 'data', 'historical_baseline', 'rows', i, 'average_repurchase_price') for i, _ in pts]
    refs = [{'value': ctx.standard, 'label': Txt('The standard value {}', F(ctx.standard, 'usd0'))}]
    present = dict(tense='present', when='')
    facts = [level('the standard value', ctx.standard, 'usd_per_share', 'base case, standard method', inp.name, noun='value per share',
                   conditions=case_conditions(ctx, None, 'plan', 'base'), **present),
             level('share price', inp.price, 'usd_per_share', f'{long_date(inp.price_date)} close', inp.name, tense='present', when=f'at the {long_date(inp.price_date)} close')]
    if ctx.cases and 'median' in ctx.rates:
        relaxed = ctx.value(0.15, 'median')
        refs.append({'value': relaxed, 'label': Txt('15% return, median rates {}', F(relaxed, 'usd0'))})
        facts.append(level('value per share, 15% return at median rates', relaxed, 'usd_per_share', 'base case', inp.name, noun='value per share',
                           conditions=case_conditions(ctx, 0.15, 'median', 'base'), **present))
    refs.append({'value': inp.price, 'label': Txt('Share price {}', F(inp.price, 'usd0')), 'bold': True})
    noun = 'average price paid for its own shares'
    facts += [level('average repurchase price', p, 'usd_per_share', f'{l}, stated in the 10-K', inp.name, l, noun=noun, tense='past') for l, p in zip(labels, prices)]
    facts += [change('average repurchase price', prices[0], prices[-1], 'usd_per_share', f'{labels[0]} to {labels[-1]}', inp.name, labels[0], labels[-1], noun=noun,
                     tense='past'),
              level('latest repurchase price over the standard value', prices[-1] / ctx.standard, 'x', labels[-1], inp.name, labels[-1], measure='ratio',
                    noun=f'{noun} in {labels[-1]}', of='the standard value per share', when='')]
    years_int = [by_end.get(r['fiscal_year_end'], int(r['fiscal_year_end'][:4])) for _, r in pts]
    missing = [inp.fy(y) for y in range(years_int[0], years_int[-1] + 1) if y not in years_int]
    facts += [f for f in series_facts('average repurchase price', list(zip(labels, prices)), 'usd_per_share', f'{labels[0]} to {labels[-1]}', inp.name,
                                      missing=missing, noun=noun, tense='past') if f['kind'] in ('extreme', 'all', 'since')]
    return Exhibit('buybacks', 'Average price paid on share repurchases, against the model values', primitive='column_chart',
                   args={'categories': labels, 'series': [{'name': 'Average price paid', 'values': prices, 'role': 'subject'}],
                         'spec': {'fmt': 'usd0', 'label_fmt': 'usd2', 'labels': 'all', 'refs': refs, 'height': 240,
                                  'label': f"Average price {inp.name} paid for its own shares by fiscal year, against the model values and the share price"}},
                   data={'columns': ['', 'Average price paid', 'Shares repurchased (millions)', 'Amount ($B)'],
                         'rows': [[l, F(p, 'usd2'), F(sd.num({'id': src['id']}, 'data', 'historical_baseline', 'rows', i, 'shares_repurchased') / 1e6, 'num1') if r.get('shares_repurchased') else NA,
                                   F(sd.num({'id': src['id']}, 'data', 'historical_baseline', 'rows', i, 'repurchases'), 'B1') if r.get('repurchases') else NA] for (i, r), l, p in zip(pts, labels, prices)]},
                   subtitle='Average price paid on share repurchases by fiscal year, against the model values and the share price',
                   source=source_line(inp, ['buybacks', 'model'], ['Historicals', 'Cases'],
                                      f"Average prices from {src.get('title') or 'SEC company facts'}: for each year, the figure of the latest 10-K that reports it, "
                                      'so a year before a stock split is on the split-adjusted basis when a later 10-K restated it'),
                   sheets=['Historicals', 'Cases'], units='$ a share', facts=facts)
