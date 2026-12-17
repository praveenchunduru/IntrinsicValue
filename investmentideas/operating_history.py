"""Annual share counts and discrete fiscal quarters from a verified Companyfacts archive."""
from __future__ import annotations

from datetime import timedelta
import math
import re

from . import cash_record as cash, evidence_tables as evidence, history, inputs
from .companyfacts import _day

COMMON = evidence.SHARES_OUTSTANDING[0]
DILUTED = evidence.DURATIONS['diluted_shares'][0]


def _observations(tags, tag, unit, cutoff):
    """Index each reporting date separately. Never break a same-day tie by file order."""
    record = tags.get(tag)
    units = record.get('units') if isinstance(record, dict) else None
    rows = units.get(unit) if isinstance(units, dict) else None
    by_period = {}
    for row in rows if isinstance(rows, list) else ():
        if not isinstance(row, dict) or str(row.get('form')) not in evidence.QUARTERLY_FORMS:
            continue
        start, end, filed = (_day(row.get(k)) for k in ('start', 'end', 'filed'))
        if (not filed or not end or not end <= filed <= cutoff or not cash._number(row.get('val'))
                or not re.fullmatch(r'\d{10}-\d{2}-\d{6}', str(row.get('accn')))):
            continue
        if tag == COMMON:
            if 'start' in row:
                continue
        elif not start or not (evidence.QUARTER_DAYS[0] <= (end - start).days <= 300
                               or 350 <= (end - start).days <= 380 and row['form'] in evidence.ANNUAL_FORMS):
            continue
        dates = by_period.setdefault((row.get('start'), row['end']), {})
        old = dates.setdefault(row['filed'], row)
        if (tag == cash.CAPEX and row['val'] < 0 or
                old and (old['val'], old['accn']) != (row['val'], row['accn'])):
            dates[row['filed']] = None
    return by_period


def _series(*measures):
    """Carry earlier filings only while they agree with the latest comparative.

    Preserve duplicate readings so the existing quarter subtraction can match
    two nearby filing dates. Cash and capex must come from the same statement
    at each endpoint, even when both were restated on the same day.
    """
    output = [{} for _ in measures]
    for period in set().union(*measures):
        dates = sorted(set().union(*(m.get(period, {}) for m in measures)), reverse=True)
        latest = None
        for series in output:
            series[period] = []
        for day in dates:
            rows = [m.get(period, {}).get(day) for m in measures]
            if not all(rows) or len({r['accn'] for r in rows}) != 1:
                break
            values = [r['val'] for r in rows]
            if latest is not None and values != latest:
                break
            latest = values
            for series, value in zip(output, values):
                series[period].append((value, day))
    return output


def _shares(data):
    """Apply the historical workbook's split factors once, using the filing's basis."""
    gaap = {tag: {'units': {'shares': [row for dates in readings.values()
                                       for row in dates.values() if row and row['val'] > 0]}}
            for tag, readings in data.items()}
    events = history._split_events(gaap)
    recasts = history.recast_events(gaap)
    counts = {}
    for tag in (COMMON, DILUTED):
        for period, dates in data[tag].items():
            filed = max(dates)
            row = dates[filed]
            if not row or row['val'] <= 0 or recasts and filed < recasts[-1][0]:
                continue
            factor = math.prod(ratio for day, ratio in events if filed < day)
            counts[tag, period] = row['val'] * history.snap_split(factor)
    return counts, events, recasts


def _amounts(row, operating, capex):
    if capex is not None and capex >= 0 and operating is not None:
        row.update(operating=operating, capex=capex, after=operating - capex)


def _next(end):
    return (_day(end) + timedelta(days=1)).isoformat()


def _withhold(row, key):
    if key == 'sales':
        row['sales'] = None
    else:
        for field in ('operating', 'capex', 'after'):
            row.pop(field, None)


def _quarters(year, sales, operating, capex, shares):
    """Use actual cumulative endpoints, including 52/53-week years. No guessed dates."""
    first, last = year['start'], year.get('end')
    ends = sorted(end for start, end in sales.keys() | operating.keys() if start == first and
                  (not last or end < last) and (_day(end) - _day(first)).days <= 300)
    if last:
        if len(ends) != 3:
            return []
        ends.append(last)
    elif len(ends) > 3:
        return []
    rows = []
    previous = None
    for end in ends:
        start = _next(previous) if previous else first
        days = (_day(end) - _day(start)).days
        if not evidence.QUARTER_DAYS[0] <= days <= evidence.QUARTER_DAYS[1]:
            return []

        def read(series):
            if (start, end) in series and not series[start, end]:
                return None, False
            value, basis, _ = evidence._quarter_value(series, first, start, end, previous, last)
            return value, value is not None and basis != 'reported'

        revenue, derived = read(sales)
        flow, calculated = read(operating)
        spend, _ = read(capex)
        row = dict(start=start, end=end, days=days + 1, sales=revenue, common=shares.get((COMMON, (None, end))),
                   diluted=shares.get((DILUTED, (start, end))),
                   sales_derived=derived, cash_derived=calculated)
        _amounts(row, flow, spend)
        rows.append(row)
        previous = end
    for key, series in (('sales', sales), ('operating', operating), ('capex', capex)):
        # A direct quarter can be on a different basis than a later annual recast.
        if last and all(q.get(key) is not None for q in rows) and (year.get(key) is None or
                not math.isclose(sum(q[key] for q in rows), year[key], rel_tol=1e-12, abs_tol=.01)):
            for row in rows:
                _withhold(row, key)
            continue
        # A trailing year can include quarters with no annual total yet. Check
        # direct readings against the same vintage-pair rules as derived ones.
        for prior, row in zip(rows, rows[1:]):
            start, end = row['start'], row['end']
            if row.get(key) is None or not series.get((start, end)):
                continue
            cumulative = {(first, day): series.get((first, day)) for day in (prior['end'], end)}
            implied, _, _ = evidence._quarter_value(cumulative, first, start, end, prior['end'], last)
            if implied is not None and not math.isclose(row[key], implied, rel_tol=1e-12, abs_tol=.01):
                _withhold(row, key)
    return rows


def _records(payload, currency, cutoff):
    tags = payload['facts']['us-gaap']
    annual, _ = cash._annual_facts(payload, currency, cutoff)
    years = evidence._fiscal_years(annual, history.DEFAULT_YEARS, cutoff.isoformat())
    shares, events, recasts = _shares({tag: _observations(tags, tag, 'shares', cutoff)
                                       for tag in evidence.SPLIT_SHARE_CONCEPTS})
    flows = [_observations(tags, tag, currency, cutoff) for tag in (cash.CFO, cash.CAPEX)]
    operating, capex = _series(*flows)
    purchases = {tag: _observations(tags, tag, currency, cutoff) for tag in evidence.ACQUISITIONS}
    revenues = {tag: _series(_observations(tags, tag, currency, cutoff))[0] for tag in evidence.REVENUE}
    quarters = []
    for year in years:
        start, end = year['start'], year['end']
        period = start, end
        parts = {tag: data[period][max(data[period])] for tag, data in purchases.items() if period in data}
        deals = None
        if parts and all(parts.values()) and len({(r['accn'], r['filed']) for r in parts.values()}) == 1:
            lines = {tag: {'units': {currency: [r]}} for tag, r in parts.items()}
            deals, _ = evidence._acquisitions(lines, None, start, end, currency, cutoff.isoformat())
        year.update(sales=year['revenue'], common=shares.get((COMMON, (None, end))),
                    diluted=shares.get((DILUTED, period)), deals=deals)
        if operating.get(period):
            _amounts(year, operating[period][0][0], capex[period][0][0])
        # Permit a different quarterly sales tag only if its annual total ties.
        options = [year['revenue_concept']] + [tag for tag, series in revenues.items()
                   if tag != year['revenue_concept'] and series.get(period) and series[period][0][0] == year['sales']]
        rows = max((_quarters(year, revenues[tag], operating, capex, shares) for tag in options),
                   key=lambda group: (sum(r['sales'] is not None for r in group), len(group)))
        year['quarters'] = len(rows)
        if rows and rows[-1].get('after') is None and year.get('after') is not None:
            for label, measure in zip(('Operating cash', 'Capex'), flows):
                dates = measure[period]
                old, new = dates[min(dates)], dates[max(dates)]
                if old and old['val'] != new['val']:
                    year['revision'] = (
                        f"{label} for the year ended {end} changed from {cash._money(old['val'])} "
                        f"(filed {old['filed']}) to {cash._money(new['val'])} (filed {new['filed']}). "
                        "Fourth-quarter cash could not be reconciled on the later basis.")
                    break
        quarters.extend(rows)
    if years:
        quarters.extend(_quarters(dict(start=_next(years[-1]['end'])), revenues[years[-1]['revenue_concept']],
                                  operating, capex, shares))
    return years, quarters, events, recasts


def _count(value):
    return '—' if value is None else f'{value / 1e6:,.3f}'


def _quarter_table(rows):
    def marked(value, derived):
        return cash._money(value) + ('†' if value is not None and derived else '')

    printed = [dict(q, sales=marked(q['sales'], q['sales_derived']),
                    operating=marked(q.get('operating'), q['cash_derived']),
                    capex=marked(q.get('capex'), q['cash_derived'])) for q in rows]
    columns = [('Quarter ended', 'end', str), ('Days', 'days', str), ('Sales', 'sales', str),
               ('Operating cash', 'operating', str), ('Capex', 'capex', str), ('After capex', 'after', cash._money)]
    for label, key in (('Common', 'common'), ('Diluted avg.', 'diluted')):
        if any(q[key] is not None for q in rows):
            columns.append((label, key, _count))
    # The checked printer treats a table as one unit. Repeat the headings
    # every four years and keep the same columns even when a block has gaps.
    return '\n\n'.join(cash._grid(printed[start:start+16], columns) for start in range(0,len(printed),16))


def study(plan, result, sources, raw_facts=None):
    """Extend the ten-year issuer table only when additional primary observations exist."""
    if not raw_facts or any(k in result and result[k] != plan.get(k) for k in ('currency', 'valuation_date')):
        return None
    source, matched = cash._history(plan, cash._sources(plan, sources), raw_facts)
    if not matched or (plan.get('actuals', {}).get('revenue', matched[-1]['revenue']) != matched[-1]['revenue']):
        return None
    if ((plan.get('ticker') or any(s.get('kind') == 'market_snapshot' for s in sources))
            and source['id'] not in inputs.issuer_primary_ids(sources, {source['id']}, plan.get('ticker'))):
        return None
    currency, cutoff = plan['currency'], _day(plan['valuation_date'])
    years, quarters, events, recasts = _records(raw_facts, currency, cutoff)
    if (len(years) < 2 or years[-1]['end'] != matched[-1]['end'].isoformat()
            or any(y['revenue'] <= 0 for y in years) or any(a['end'] >= b['start'] for a, b in zip(years, years[1:]))):
        return None
    measured = sum(q.get('after') is not None for q in quarters)
    if not measured and not any(y.get(k) is not None for y in years for k in ('common', 'diluted', 'deals')):
        return None
    lines = [f"SEC company facts [{source['id']}] cover {len(years)} reported fiscal years through {years[-1]['end']}. "
             f"Amounts are in {currency} millions and shares in millions. Each observation uses filings available "
             f"by {cutoff}. A dash marks missing or conflicting evidence. Cash after capex subtracts purchases of "
             "property and equipment from operating cash, before acquisitions and financing."]
    if any(_next(a['end']) != b['start'] for a, b in zip(years, years[1:])):
        lines.append('The annual periods have gaps. Adjacent rows can span more than one fiscal year.')
    lines.append('Common shares are outstanding at period end. Diluted shares are weighted averages for earnings '
                 'per share. Each average requires the exact period in the filing.')
    if events:
        factors = ', '.join(f'{ratio:g}× first reflected in filings on {day}' for day, ratio in events)
        lines.append(f'Share counts use the latest split basis inferred from restated counts ({factors}).')
    if recasts:
        lines.append(f'Counts reported before the unresolved change of basis on {recasts[-1][0]} are omitted.')
    deals = sum(y['deals'] is not None for y in years)
    coverage = (f'Tagged business purchases net of acquired cash cover {deals} of {len(years)} years.'
                if deals else 'The archive has no comparable annual series for business purchases net of acquired cash.')
    if deals < len(years):
        coverage += ' Missing tags leave acquisition spending unknown.'
    lines.append(coverage + ' Acquired operations and reporting changes can affect comparisons across years.')
    columns = [('Year ended', 'end', str), ('Sales', 'sales', cash._money), ('Operating cash', 'operating', cash._money),
               ('Capex', 'capex', cash._money), ('After capex', 'after', cash._money)]
    if deals:
        columns.append(('Acquisitions', 'deals', cash._money))
    lines.append(cash._grid(years, columns + [('Common', 'common', _count), ('Diluted avg.', 'diluted', _count)]))
    missing = [y['end'] for y in years if not y['quarters']]
    if missing:
        lines.append('Quarter dates could not be established for fiscal years ending ' + ', '.join(missing) + '.')
    if quarters:
        trailing = quarters[-4:]
        if (len(trailing) == 4 and trailing[-1]['end'] > years[-1]['end']
                and all(q.get('after') is not None for q in trailing)
                and all(_next(a['end']) == b['start'] for a, b in zip(trailing, trailing[1:]))
                and 350 <= (_day(trailing[-1]['end']) - _day(trailing[0]['start'])).days <= 380):
            lines.append(f"Across the four quarters ended {trailing[-1]['end']}, "
                         f"{cash._money(sum(q['operating'] for q in trailing))} of operating cash "
                         f"less {cash._money(sum(q['capex'] for q in trailing))} of capex left "
                         f"{cash._money(sum(q['after'] for q in trailing))} million.")
        lines.append(f'Cash after capex is measurable in {measured} of {len(quarters)} identified quarters. '
                     'A dagger (†) marks differences of cumulative amounts from the same fiscal year, including '
                     f'the full year less nine months. Paired filings must be within {evidence.VINTAGE_PAIR_DAYS} '
                     'days. Direct quarters that conflict with comparable cumulative figures and complete '
                     'quarterly series that disagree with annual totals are withheld. '
                     'Compare similar quarter lengths.')
        lines.extend(y['revision'] for y in years if 'revision' in y)
        lines.append(_quarter_table(quarters))
    return dict(id='cash-record-periods', title='Fiscal quarters, investment and share counts', text='\n\n'.join(lines))
