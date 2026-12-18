"""Can sales and margin targets coexist? Use the same issuer, filing and horizon."""
from __future__ import annotations

from datetime import date, timedelta
import hashlib
import json
from statistics import median

from . import cash_record, evidence_tables, growth_budget, history, inputs, memo_style, operating_history
from .resale import _amount, _positive, _same


def annual(payload, currency, cutoff):
    """Use reported operations including losses. A missing pair breaks an interval."""
    tags = payload['facts']['us-gaap']
    gaap, _ = cash_record._annual_facts(payload, currency, cutoff)
    years = evidence_tables._fiscal_years(gaap, history.DEFAULT_YEARS, cutoff.isoformat())
    observations = {k: operating_history._observations(tags, k, currency, cutoff)
                    for k in (*evidence_tables.REVENUE, 'OperatingIncomeLoss')}
    paired = {k: operating_history._series(observations[k], observations['OperatingIncomeLoss'])
              for k in evidence_tables.REVENUE}
    # An ambiguous total can disappear from _annual_facts while a
    # narrower sales tag survives. Inspect *all* the latest observations.
    annual_starts = {}
    for series in observations.values():
        for start, end in series:
            if (date.fromisoformat(end)-date.fromisoformat(start)).days >= 350:
                annual_starts.setdefault(end, set()).add(start)
    rows = []
    for item in years:
        period = item['start'], item['end']
        if len(annual_starts.get(item['end'], ())) != 1:
            continue
        chosen, revenue = item['revenue_concept'], item['revenue']
        sales, profit = paired[chosen]
        if (not sales.get(period) or not profit.get(period) or revenue <= 0
                or sales[period][0][0] != revenue or item['currency'] != currency):
            continue
        available = {k: dates[max(dates)] for k in evidence_tables.REVENUE
                     if (dates := observations[k].get(period))}
        if not all(available.values()):
            continue
        if any(row['val'] != revenue for row in available.values()):
            # Only the unambiguous reported total can supersede a component.
            if (chosen != 'Revenues' or any(row['val'] > revenue or row['filed'] > sales[period][0][1]
                                            for row in available.values())):
                continue
        aliases = {k for k, row in available.items() if row['val'] == revenue}
        income = profit[period][0][0]
        start, end = map(date.fromisoformat, period)
        if income > revenue or rows and start <= rows[-1][0]['end']:
            raise ValueError('Overlapping periods or operating income above sales')
        rows.append((dict(start=start, end=end, revenue=revenue, income=income, margin=income/revenue), aliases))
    # A tag change needs a common observation with identical revenue. Otherwise
    # earlier margins could use another denominator, even outside a counted window.
    current, accepted = None, []
    for row, aliases in reversed(rows):
        if current and not current.intersection(aliases):
            break
        accepted.append(row)
        current = aliases
    return accepted[::-1]


def windows(rows, span):
    """Count fiscal intervals, never bridge a gap in the middle of a period."""
    if type(span) is not int or span <= 0:
        raise ValueError('The comparison needs at least two fiscal years')
    for i in range(len(rows) - span):
        block = rows[i:i + span + 1]
        if all(a['end'] + timedelta(days=1) == b['start'] for a, b in zip(block, block[1:])):
            yield ((block[-1]['revenue'] / block[0]['revenue']) ** (1 / span) - 1,
                   block[-1]['margin'])


def counts(observed, growth, margin):
    pairs = [(g >= growth - 1e-12, m >= margin - 1e-12) for g, m in observed]
    return sum(g for g, _ in pairs), sum(m for _, m in pairs), sum(g and m for g, m in pairs)


def margin_case(case, first, target, research=None):
    """Move the last margin to an observed level with a linear change to the forecast.

    The opening margin, any purchase stub, revenue and explicit net investment stay fixed.
    """
    flows = case['cashflows']
    _positive(target)
    if target > 1 or first not in (0, 1) or len(flows) <= first+1:
        raise ValueError('Invalid margin or horizon')
    spread = target - flows[-1]['ebit_margin']
    path = []
    for i in range(first+1, len(flows)):
        row = flows[i]
        margin = _positive(row['ebit_margin'])
        _same(row['ebit'], margin * _positive(row['revenue']))
        revised = _positive(margin + spread*(i-first)/(len(flows)-first-1))
        profit = _positive(row['nopat']) * revised / margin
        path.append((profit, _amount(row['net_reinvestment'])))
    return growth_budget.ledger(case, path, research)


def _observations(plan, sources, payload, sid):
    data = next(s['data'] for s in sources if s['id'] == sid)
    body = json.dumps(payload, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    if (hashlib.sha256(body).hexdigest() != data['canonical_payload_sha256']
            or not inputs._cik(payload['cik'])
            or inputs._cik(payload['cik']) != inputs._cik(data['metadata']['cik'])):
        raise ValueError('Use only this issuer’s verified annual archive')
    rows = annual(payload, plan['currency'], date.fromisoformat(data['selection']['as_of']))
    operating = plan['reported_inputs']['operating_reference']
    if (not rows or rows[-1]['end'].isoformat() != operating['period']['end_date']
            or rows[-1]['start'].isoformat() != operating['period']['start_date']):
        raise ValueError('Unmatched annual reporting period')
    _same(rows[-1]['revenue'], plan['actuals']['revenue'])
    _same(rows[-1]['income'], operating['lines']['operating_income']['value'])
    return rows


def study(plan, result, sources, payload, sid, owner=None):
    """Call only after issuer, model, operating basis and price replay."""
    rows = _observations(plan, sources, payload, sid)
    margins = [r['margin'] for r in rows]
    levels = [median(margins), max(margins)]
    definitions = growth_budget.definitions_for(plan)
    style = memo_style.Style(plan['currency'])
    lines, switches, gaps = [], [], []
    for group in ('scenarios', 'counterfactuals'):
        for name, case in result.get(group, {}).items():
            label = memo_style.dispute_name(name, result) if group == 'counterfactuals' else name.title()
            flows = case['cashflows']
            first = int(flows[0].get('counted_fraction', 1) != 1)
            span = len(flows)-1-first
            if (span < 1 or case.get('steady_state_years') or any(
                    row.get('phase', 'explicit') != 'explicit' or row.get('counted_fraction', 1) != 1
                    for row in flows[first:])):
                gaps.append(label)
                continue
            pairs = list(windows(rows, span))
            if not pairs:
                gaps.append(label)
                continue
            growth = (_positive(flows[-1]['revenue']) / _positive(flows[first]['revenue'])) ** (1/span) - 1
            margin = _amount(flows[-1]['ebit_margin'])
            sales_hits, margin_hits, both = counts(pairs, growth, margin)
            basis = definitions[name] if group == 'scenarios' else case['effective_inputs']
            original, cleared = growth_budget._returns(plan, owner, case, style)
            values = [original]
            for kind, target in zip(('median', 'peak'), levels):
                try:
                    changed = margin_case(case, first, target, basis.get('rnd_share_path'))
                    value, test = growth_budget._returns(plan, owner, changed, style)
                    values.append(value)
                    if None not in (test, cleared) and test != cleared:
                        switches.append(f"{label} at the {kind} now " + ('clears' if test else 'misses'))
                except (KeyError, IndexError, TypeError, ArithmeticError, ValueError):
                    values.append('Unavailable')
            lines.append(f'| {label} | {span} | {growth:.2%} | {margin:.2%} | {sales_hits} | {margin_hits} | '
                         f'{both} of {len(pairs)} | ' + ' | '.join(values) + ' |')
    if not lines:
        return None
    table = ['| Case | Years | Sales CAGR | End margin | Sales hits | Margin hits | Both | Plan | Median | Peak |',
             '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    text = [
        f"[{sid}] supplies {len(rows)} annual pairs of sales and operating profit from "
        f"{rows[0]['end']} through {rows[-1]['end']}. Each pair comes from one filing. A sales tag change needs a matching overlap. "
        "The comparison runs from the first full forecast year to the last. Each historical interval "
        "must cover the same number of consecutive years. Sales hits match or exceed annualized growth. "
        "Margin hits match or exceed the final operating margin. Both must occur in the same interval "
        "to count together. Overlapping intervals cannot establish a probability.",
        f"The last three columns show value per share"
        + (" and the ten-year annual resale return at the quote" if owner else "")
        + f". The final two move the ending margin to the historical median of {levels[0]:.2%} and "
          f"peak of {levels[1]:.2%}. The change builds evenly after the first full year. "
          "Sales and explicit investment stay fixed. Unavailable marks a path outside the model.",
    ]
    for i in range(0, len(lines), 6):
        text.append('\n'.join(table + lines[i:i+6]))
    if gaps:
        text.append('No comparable full period for ' + ', '.join(gaps) + '.')
    if owner:
        text.append('An asterisk marks financing needs. A funded comparison requires separate terms. '
                    'Neither a missing return nor a financing need counts as a switch.')
    if switches:
        text.append(f"The result at the {owner['hurdle']:.1%} hurdle and {owner['margin_of_safety']:.1%} "
                    f"safety discount changes. " + '. '.join(switches) + '.')
    return dict(id='model-operating-precedents', title='How often sales and margins reached both targets',
                text='\n\n'.join(text))
