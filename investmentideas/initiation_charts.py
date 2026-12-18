"""Self-contained exhibits for the reading copy of a research initiation."""
from __future__ import annotations

from datetime import date
from html import escape
import math
import re

from . import memo_html, report_charts


_STYLE = """
:root{--ink:#182e3b;--accent:#135967;--rule:#d6dfe1}
main{border-top:5px solid var(--ink)}
h1{font-size:2.08rem;letter-spacing:-.022em;line-height:1.15}
h2{scroll-margin-top:1rem}
.iv-chart{margin:1.15rem 0 1.45rem;padding:.8rem 0;border-block:1px solid var(--rule);
 font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Arial,sans-serif;font-variant-numeric:tabular-nums}
.iv-chart figcaption{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;
 gap:.25rem 1rem;font-size:1.06rem;font-weight:650;margin-bottom:.4rem}
.iv-chart figcaption span{font-size:.86rem;color:var(--accent);font-weight:600}
.iv-chart small{display:block;color:#485f69;font-size:.8rem;margin-top:.45rem}
.iv-chart svg{display:block;width:100%;height:auto}
.iv-plot{overflow-x:auto}
.iv-cases td,.iv-cases th{padding:.52rem .25rem;vertical-align:middle}
.iv-cases tbody th{font-weight:500;background:transparent;overflow-wrap:anywhere}
.iv-cases a{text-decoration-color:#91b3bb;text-underline-offset:3px}
.iv-cases td:nth-last-child(2){width:34%;padding-inline:1rem}
.iv-cases td.r{white-space:nowrap;text-align:right}
.iv-cases td:last-child{width:1%;text-align:right;font-weight:650;white-space:nowrap}
.iv-cases tbody tr:last-child th{border-bottom:0}
@media screen and (max-width:540px){
 .iv-plot svg{min-width:30rem}
 .iv-cases td:nth-last-child(2){width:26%;padding-inline:.35rem}
 h1{font-size:1.7rem}
}
@media print{
 .iv-chart{break-inside:avoid;page-break-inside:avoid;print-color-adjust:exact;-webkit-print-color-adjust:exact}
 .iv-plot{overflow:visible}
 .iv-chart figcaption{font-size:11pt}
 .iv-chart small,.iv-chart figcaption span{font-size:8.5pt}
 p{orphans:3;widows:3}
}
"""
_H2 = re.compile(r'^<h2 id="([a-z0-9-]+)">(.*)</h2>$', re.M)
_METRICS = dict(operating_margin='Operating margin', gross_margin='Gross margin',
                capital_expenditure_to_revenue='Capital spending as a share of revenue',
                stock_compensation_to_revenue='Stock compensation as a share of revenue',
                revenue_growth='Revenue growth', acquisitions='Acquisitions',
                return_on_invested_capital='Return on invested capital')


def _number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _year(value):
    return isinstance(value, str) and re.fullmatch('[1-9][0-9]{3}', value)


def _intervals(years):
    spans = []
    for year in sorted(years):
        if spans and int(year) == int(spans[-1][1]) + 1:
            spans[-1][1] = year
        else:
            spans.append([year, year])
    return ', '.join(a if a == b else f'{a}–{b}' for a, b in spans)


def _history(metric, series, result, section_id):
    """Preserve the trace's fiscal labels, including empty years at either end."""
    if not isinstance(series, dict) or not re.fullmatch('[a-z][a-z0-9_]{0,79}', metric):
        return ''
    values = series.get('values')
    unit = series.get('unit')
    if not isinstance(values, dict) or not values:
        return ''
    if metric == 'acquisitions' or (metric not in _METRICS and unit != 'fraction'):
        if unit != result.get('currency') or not isinstance(unit, str) or not re.fullmatch('[A-Z]{3}', unit):
            return ''
    elif unit != 'fraction':
        return ''
    missing = {y for y in series.get('missing_years', []) if _year(y)}
    labels = missing.union(y for y in values if _year(y))
    if not labels or int(max(labels)) - int(min(labels)) >= 15:
        return ''
    years = [str(y) for y in range(int(min(labels)), int(max(labels)) + 1)]
    breaks = {year for year in series.get('basis_breaks', []) if year in years}
    dates = series.get('dates')
    clean = {}
    prior = None
    for year in years:
        if year in missing or not _number(values.get(year)):
            continue
        if dates is not None:
            try:
                end = date.fromisoformat(dates[year])
                if abs(end.year - int(year)) > 1 or end > date.fromisoformat(result['valuation_date']):
                    continue
            except (TypeError, KeyError, ValueError):
                continue
            if prior and not 320 <= (end - prior).days <= 400 and str(int(year)-1) in clean:
                breaks.add(year)
            prior = end
        clean[year] = values[year]
    if not clean:
        return ''
    name = _METRICS.get(metric, metric.replace('_', ' ').capitalize())
    if unit == 'fraction':
        scale, fmt, label = .01, 'pct1', name
    else:
        peak = max(abs(v) for v in clean.values())
        scale, suffix = next((s, t) for s, t in ((1e9, ' billions'), (1e6, ' millions'), (1, ''))
                             if peak >= s or s == 1)
        fmt, label = '{:,.1f}', f'{name} · {unit}{suffix}'

    # Keep separate reporting bases in separate series. The engine leaves
    # None positions empty, so neither a basis change nor a gap gets a line.
    segments = []
    for index, year in enumerate(years):
        if not segments or year in breaks:
            segments.append([None] * len(years))
        if year in clean:
            segments[-1][index] = clean[year] / scale
    lines = [dict(name=name, values=points, color='#116871', label=False, dot=False,
                  dots_at=[i for i, v in enumerate(points) if v is not None])
             for points in segments if any(v is not None for v in points)]
    title = f'{label} by fiscal year, {years[0]}–{years[-1]}'
    try:
        chart = report_charts.line_chart(years, lines, dict(label=title, x_name='Fiscal year',
                                          width=560, height=155, fmt=fmt, include_zero=False))
    except (ValueError, ArithmeticError):
        return ''
    # A finding can use the same historical series as another finding.
    svg = str(chart).replace(chart.uid + '-', chart.uid + '-' + section_id + '-')
    # Read a single observation per year, not a column for each reporting basis.
    observations = []
    for year, row in zip(years, chart.rows):
        value = next((v for v in row[1:] if v), 'unavailable')
        ending = f' ending {dates[year]}' if dates and year in clean else ''
        observations.append(f'FY {year}{ending}, {value}.')
    description = escape(' '.join(observations))
    svg = re.sub(r'(<desc [^>]*>).*?</desc>', lambda m: m[1] + description + '</desc>', svg, count=1)
    last = max(clean)
    latest = report_charts.formatter(fmt)(clean[last] / scale)
    note = [f'{len(clean)} of {len(years)} fiscal years observed.']
    gaps = set(years) - clean.keys()
    if gaps:
        note.append('Missing years include ' + _intervals(gaps) + '.')
    if breaks:
        note.append('Reporting basis or interval changed in ' + _intervals(breaks) + '.')
    refs = [f'[{s}]' for s in series.get('sources', []) if isinstance(s, str) and re.fullmatch('S[0-9]+', s)]
    return (f'<figure class="iv-chart"><figcaption>{label}<span>FY {last} · {latest}</span></figcaption>'
            f'<div class="iv-plot" tabindex="0">{svg}</div><small>{" ".join(note + refs)}</small></figure>')


def _decision(cruxes, result, links, *, expanded=False):
    """Enhance only the exact decision table, with a common scale on either side of zero."""
    currency = result.get('currency')
    if not isinstance(currency, str) or not re.fullmatch('[A-Z]{3}', currency):
        return '', ''
    rows = []
    for item in cruxes:
        if not isinstance(item, dict):
            continue
        case, delta = item.get('case'), item.get('delta')
        if (not isinstance(case, str) or not re.fullmatch('[a-zA-Z0-9_.-]{1,64}', case)
                or not _number(delta) or not delta or item.get('currency', currency) != currency):
            continue
        base = result.get('scenarios', {}).get('base', {}).get('per_share_value', item.get('base'))
        revised = result.get('counterfactuals', {}).get(case, {}).get('per_share_value', item.get('per_share_value'))
        if base is not None or revised is not None:
            if not (_number(base) and _number(revised) and math.isclose(revised - base, delta, abs_tol=1e-10)):
                continue
        rows.append((case, delta, item))
    if not rows:
        return '', ''
    rows = sorted(rows, key=lambda row: -abs(row[1]))[:3]
    peak = abs(rows[0][1])
    table = ['| Dispute | Change per share vs base |', '|---|---:|']
    if expanded:
        table = ['| Dispute | Base | Case | Change per share vs base |','|---|---:|---:|---:|']
    bars = []
    for case, delta, item in rows:
        title, anchor = links.get(case, (case, None))
        amount = f'{currency} {delta:+,.2f}'
        pair = ''
        if expanded:
            if not (_number(item.get('base')) and _number(item.get('per_share_value'))):
                return '', ''
            left, right = (f"{currency} {item[key]:,.2f}" for key in ('base','per_share_value'))
            pair = f"{left} | {right} | "
        table.append(f'| {title.replace("|", " / ")} | {pair}{amount} |')
        extra = f'<td class="r">{left}</td><td class="r">{right}</td>' if pair else ''
        text = escape(title if anchor else case.replace('_', ' ').capitalize())
        if anchor:
            text = f'<a href="#{anchor}">{text}</a>'
        width = abs(delta) / peak * 100
        x = 100 - width if delta < 0 else 100
        color = '#a04127' if delta < 0 else '#116871'
        bars.append(f'<tr><th scope="row">{text}</th>{extra}<td><svg viewBox="0 0 200 22" aria-hidden="true">'
                    f'<rect x="{x:.4f}" y="4" width="{width:.4f}" height="14" fill="{color}"/>'
                    '<line x1="100" x2="100" y1="0" y2="22" stroke="#6f818d"/></svg></td>'
                    f'<td>{amount}</td></tr>')
    header = ('<thead><tr><th>Dispute</th><th class="r">Base</th><th class="r">Case</th>'
              '<th class="r" colspan="2">Change per share vs base</th></tr></thead>' if expanded else '')
    figure = ('<figure class="iv-chart"><figcaption>Change in value per share'
              f'<span>{currency} versus the base case</span></figcaption>'
              f'<table class="iv-cases">{header}<tbody>{"".join(bars)}</tbody></table></figure>')
    return memo_html.body('\n'.join(table)), figure


def render(markdown, trace, result, sections):
    """Return a complete offline memo. Never interpolate manuscript HTML or use raw IDs."""
    page = memo_html.convert(markdown).replace('</style>', _STYLE + '</style>', 1)
    headings = {}
    for section in sections:
        title = section.get('title')
        if isinstance(title, str) and '\n' not in title and '\r' not in title:
            heading = _H2.fullmatch(memo_html.body('## ' + title.strip()))
            if heading:
                headings.setdefault(heading[2], section)
    links = {}

    def finding(match):
        section = headings.pop(match[2], None)
        if not section:
            return match[0]
        case, metric = section.get('case'), section.get('metric')
        if isinstance(case, str):
            links.setdefault(case, (section['title'].strip(), match[1]))
        if not isinstance(metric, str):
            return match[0]
        chart = _history(metric, trace.get('history', {}).get(metric), result, match[1])
        return match[0] + ('\n' + chart if chart else '')

    page = _H2.sub(finding, page)
    expanded = '| Dispute | Base | Case | Change per share vs base |' in markdown
    table, figure = _decision(trace.get('cruxes', []), result, links, expanded=expanded)
    if figure:
        first = _H2.search(page)
        index = first.start() if first else page.index('<footer>')
        opening = page[:index]
        if table in opening:
            opening = opening.replace(table, figure, 1)
        elif not expanded:
            opening += figure + '\n'
        page = opening + page[index:]
    return page
