"""Offline share-count, insider transaction, fund position and incentive analysis."""
from __future__ import annotations

from collections import defaultdict
from datetime import date
import hashlib
import json
import re

from . import credit_files, inputs, memo_style, risk_review


SPEC = """Optional activity object. Use only dated, supplied regulatory filings. Each array may be
omitted. Each row needs source (a single S# id). Use YYYY-MM-DD, actual shares on a consistent split
basis, full currency units and short plain labels. Never estimate missing records or infer intent.
transactions: Form 4 Table I only, one row per transaction {owner,scope,date,line,code,shares,after,
plan,source}. Include class and direct or indirect account in scope. Use filing line number, signed
shares (+ acquisition, - disposal), holdings after the line, code P/S/M/A/F/G and per-line 10b5-1
plan true, false or null if unclear. Optional venue open-market or private for P/S only with explicit
support. Use the final amended record once. Exclude the matching derivative leg.
holdings: {holder,scope,date,shares,source} from 13F, 13D/G, N-PORT or proxy. Use identical scope only for a
comparable fund, mandate, share class and reporting perimeter. Optional outstanding on the same basis.
flows: {holder,scope,start,end,net_flow,opening_assets,source} only for the exact same fund between
two reporting dates. Use N-PORT or fund report net subscriptions less redemptions and beginning net assets in the same
currency. Do not substitute changes in assets or 13F market value.
pay: {executive,period_end,metric,unit,weight,target,actual,direction,source}. Use one performance
metric per row, including adjustments in the label, weight as fraction of the relevant award, direction
higher or lower and comparable realized result and target from the proxy. Do not give calculated totals."""

_INVALID = (AttributeError, ArithmeticError, KeyError, TypeError, ValueError)
_CODES = {'P': 'Purchase', 'S': 'Sale', 'M': 'Exercise or conversion', 'A': 'Award',
          'F': 'Withholding or exercise payment', 'G': 'Gift'}


def _require(condition):
    if not condition:
        raise ValueError('Unsupported activity record')


def _number(value, *, signed=False):
    _require(type(value) in (int, float) and abs(value) < 1e20 and (signed or value >= 0))
    _require(value == 0 or abs(value) >= 1e-12)
    return value


def _label(value):
    _require(isinstance(value, str) and 1 <= len(value) <= 100 and value == value.strip()
             and value.isprintable() and not re.search(r'[<>|#\[\]`*\\]|https?://', value, re.I))
    return value


def _day(value):
    day = date.fromisoformat(value)
    _require(day.isoformat() == value)
    return day


def _count(value, signed=False):
    if value and abs(value) < .001:
        return f'{value:+.3g}' if signed else f'{value:.3g}'
    return memo_style.fixed(value, 3, commas=True, signed=signed).rstrip('0').rstrip('.')


_PROXIES = {'DEF 14A', 'DEF 14C', 'DEF 14A/A', 'DEF 14C/A', 'DEFM14A'}
_FUND = {'NPORT-P', 'NPORT-P/A', 'N-CSR', 'N-CSR/A', 'N-CSRS', 'N-CSRS/A'}
_POSITIONS = _PROXIES | _FUND | {
    form + amendment for form in ('13F-HR', 'SC 13D', 'SC 13G', 'SCHEDULE 13D', 'SCHEDULE 13G')
    for amendment in ('', '/A')}


def _proxy_supplement(source, issuers):
    """Check the registered SEC proxy receipt, including older titles without an accession."""
    data = source['data']
    meta = data.get('metadata') or {}
    _require(source.get('source_tier') == 'regulatory_primary' and credit_files._fingerprint(source))
    if 'evidence_sha256' in source:
        encoded = json.dumps(data, sort_keys=True, ensure_ascii=False).encode()
        _require(hashlib.sha256(encoded).hexdigest() == source['evidence_sha256'])
    link = re.fullmatch(r'https://www\.sec\.gov/Archives/edgar/data/([1-9][0-9]{0,9})/'
                        r'([0-9]{18})/[A-Za-z0-9_.-]+\.(?:htm|html|txt)', source['url'])
    _require(link and (not issuers or link[1] in issuers))
    digits = link[2]
    accession = f'{digits[:10]}-{digits[10:12]}-{digits[12:]}'
    _require(data.get('accession', accession) == accession and meta.get('accessionNumber', accession) == accession
             and inputs._cik(meta.get('cik', link[1])) == link[1])
    stamp = data['published_on']
    filed = _day(stamp)
    _require(meta.get('filingDate', stamp) == stamp and source.get('published_on', stamp) == stamp)
    parts = source['title'].split(' • ')
    _require(parts[0].strip() and parts[2:] in ([stamp], [stamp, 'proxy']))
    form = parts[1].removesuffix(' ' + accession)
    _require(form in _PROXIES and meta.get('form', form) == form)
    return filed, form


def _publications(sources, primary):
    """Use registered release dates, never transaction dates or retrieval timestamps."""
    result = {}
    _, issuers, _ = inputs.snapshot_entities([s for s in sources if s.get('kind') == 'sec_facts'])
    for source in sources:
        key = source['id']
        if (key not in primary or source.get('kind') not in ('sec_filing', 'filing_supplement')
                or source.get('source_tier') not in ('regulatory_primary', 'regulator_primary')):
            continue
        data = source.get('data')
        if not isinstance(data, dict):
            continue
        if source['kind'] == 'filing_supplement':
            if data.get('coverage_type') == 'proxy':
                try:
                    result[key] = _proxy_supplement(source, issuers)
                except _INVALID:
                    pass
            continue
        meta = data.get('metadata') or {}
        stamp = (meta.get('filingDate') or source.get('published_on') or data.get('published_on')
                 or source.get('published_at') or data.get('published_at') or meta.get('acceptanceDateTime'))
        form = meta.get('form')
        if stamp and isinstance(form, str):
            name = form.strip().upper().removeprefix('FORM ')
            result[key] = _day(stamp[:10]), '4/A' if name == '4-A' else name
    return result


def _dated(row, field, publications):
    reported = _day(row[field])
    published, form = publications[row['source']]
    _require(reported <= published)
    return reported, published, form


def _transactions(activity, publications):
    grouped = defaultdict(list)
    seen = set()
    for row in activity.get('transactions', []):
        day, filed, form = _dated(row, 'date', publications)
        line, code, plan = row['line'], row['code'], row['plan']
        owner, scope = _label(row['owner']), _label(row['scope'])
        key = row['source'], line
        _require(form in ('4', '4/A') and type(line) is int and line > 0 and key not in seen)
        seen.add(key)
        qty = _number(row['shares'], signed=True)
        end = _number(row['after'])
        _require(qty and end >= qty and code in _CODES and (plan is None or type(plan) is bool))
        _require(code == 'G' or (qty > 0) == (code in ('P', 'M', 'A')))
        venue = row.get('venue')
        _require(venue is None or (code in ('P', 'S') and venue in ('open-market', 'private')))
        grouped[owner, scope].append((day, filed, row['source'], line, code, qty, end, plan, venue))
    if not grouped:
        return []
    lines = ['The supplied Form 4 entries cover common shares only. A plan flag applies to the indicated '
             'line. An unmarked sale cannot establish intent. Exercise and sale legs may be linked.']
    for (owner, scope), rows in sorted(grouped.items()):
        rows.sort()
        table = ['| Transaction | Filed | Form 4 | Shares | After | 10b5-1 |',
                 '|---|---|---|---:|---:|---|']
        opening = rows[0][6] - rows[0][5]
        previous = opening
        breaks = False
        market = []
        for day, filed, sid, line, code, qty, end, plan, venue in rows:
            breaks |= abs(previous + qty - end) > 1e-6
            previous = end
            event = _CODES[code]
            if code in ('P', 'S'):
                event += ', ' + (venue or 'venue unclear')
            if venue == 'open-market':
                market.append(qty)
            flag = {True: 'Flagged', False: 'Unmarked', None: 'Unknown'}[plan]
            table.append(f'| {day} | {filed} [{sid}] | {code} · {event} | {_count(qty, True)} | '
                         f'{_count(end)} | {flag} |')
        change = previous - opening
        size = f' ({change / opening:+.2%})' if opening else ''
        summary = (f'**{owner} · {scope}.** Implied opening stake of {_count(opening)} shares, '
                   f'last reported stake of {_count(previous)}, a change of {_count(change, True)}{size}.')
        if breaks:
            summary += ' Intermediate balances fail to reconcile. The supplied lines cannot explain the movement.'
        elif market:
            summary += f' Explicit open-market transactions net to {_count(sum(market), True)} shares.'
        else:
            summary += ' The sample establishes no separate open-market total.'
        lines += [summary, '\n'.join(table)]
    lines.append('A stronger signal would require repeated purchases relative to the prior stake, '
                 'a comparable history in the same role and confirmation of plan coverage.')
    return lines


def _flows(activity, publications):
    flows = {}
    for row in activity.get('flows', []):
        end, _, form = _dated(row, 'end', publications)
        _require(form in _FUND)
        key = _label(row['holder']), _label(row['scope']), _day(row['start']), end
        assets, flow = _number(row['opening_assets']), _number(row['net_flow'], signed=True)
        _require(key not in flows and key[2] < end and assets >= 1 and flow >= -assets)
        flows[key] = flow, assets, row['source']
    return flows


def _positions(activity, publications):
    positions = defaultdict(dict)
    for row in activity.get('holdings', []):
        day, filed, form = _dated(row, 'date', publications)
        _require(form in _POSITIONS)
        records = positions[_label(row['holder']), _label(row['scope'])]
        _require(day not in records)
        shares = _number(row['shares'])
        stake = ''
        if row.get('outstanding') is not None:
            denominator = _number(row['outstanding'])
            _require(denominator > 0 and shares <= denominator)
            stake = f' ({shares / denominator:.2%} of class)'
        records[day] = shares, stake, filed, row['source']
    # Missing or incomparable flows do not invalidate reported positions.
    try:
        flows = _flows(activity, publications)
    except _INVALID:
        flows = {}
    lines = []
    for (holder, scope), records in sorted(positions.items()):
        previous = None
        for day, (shares, stake, filed, sid) in sorted(records.items()):
            label = 'First supplied position' if previous is None else 'Position'
            line = (f'**{holder} · {scope}.** {label} on {day} was {_count(shares)} shares{stake}, '
                    f'disclosed {filed} after {(filed-day).days} days [{sid}].')
            if previous is not None:
                opening = records[previous][0]
                delta = shares - opening
                line += f' Change from {previous} was {_count(delta, True)} shares [{records[previous][3]}].'
                match = flows.get((holder, scope, previous, day))
                if match and opening:
                    flow, assets, ref = match
                    mechanical = _number(opening * flow / assets, signed=True)
                    line += (f' Net flows were {flow / assets:+.2%} of opening assets [{ref}]. '
                             f'Proportional allocation implies {_count(mechanical, True)} shares from flows '
                             f'and a residual of {_count(delta - mechanical, True)} shares.')
                else:
                    line += ' No comparable flow adjustment is available.'
            lines.append(line)
            previous = day
    if lines:
        lines.append('Position dates establish neither an entry date nor a purchase price. Flow estimates assume '
                     'proportional investment at opening prices. Index changes, reporting changes and timing can '
                     'also move the residual. Do not add affiliates or infer voting control or motive.')
    return lines


def _incentives(activity, publications):
    lines = []
    for row in activity.get('pay', []):
        period, filed, form = _dated(row, 'period_end', publications)
        _require(form in _PROXIES)
        who, metric, unit = (_label(row[k]) for k in ('executive', 'metric', 'unit'))
        target, actual = (_number(row[k], signed=True) for k in ('target', 'actual'))
        weight, direction = _number(row['weight']), row['direction']
        _require(0 < weight <= 1 and direction in ('higher', 'lower'))
        met = actual >= target if direction == 'higher' else actual <= target
        lines.append(f'**{who} · period ended {period}.** {metric} carried {weight:.2%} of the award. '
                     f'The result of {_count(actual)} {unit} {"met" if met else "missed"} the '
                     f'{_count(target)} {unit} target ({direction} is better), disclosed {filed} [{row["source"]}]. '
                     'The weight alone cannot determine the payout.')
        if (re.fullmatch(r'(?:adjusted |diluted |basic )*(?:EPS|earnings per share)', metric, re.I)
                and re.fullmatch('[A-Z]{3}', unit) and direction == 'higher' and 0 < actual < target):
            lines.append(f'With earnings fixed, a {1-actual/target:.2%} cut in weighted shares would close '
                         'the gap. A buyback above intrinsic value could meet that test while hurting owners.')
    return lines


def _history(sources, refs, cutoff, currency):
    """Keep the saved share basis. A cover count cannot close a fiscal-year bridge."""
    candidates = [s for s in sources if s['id'] in refs and s.get('kind') == 'sec_facts'
                  and s.get('source_tier') == 'regulatory_primary']
    if len(candidates) != 1:
        return []
    source = candidates[0]
    data = source['data']
    as_of = _day(data['selection']['as_of'])
    _require(as_of <= cutoff)
    rows = data['historical_baseline']['rows']
    prior, current = rows[-2:]
    start, end = (_day(r['fiscal_year_end']) for r in (prior, current))
    first, last = (_day(r['shares_outstanding_as_of']) for r in (prior, current))
    _require(350 <= (end-start).days <= 380 and start <= first < end <= last <= as_of)
    _require((first == start) == (last == end) and prior['currency'] == current['currency'] == currency)
    opening, closing = (_number(r['shares_outstanding']) for r in (prior, current))
    delta = closing - opening
    _require(opening > 0 and closing > 0 and _number(current['net_share_change'], signed=True) == delta)
    style = memo_style.Style(currency)
    lines = [f'Outstanding shares moved from {_count(opening)} on {first} to {_count(closing)} on {last}, '
             f'a net change of {_count(delta, True)} ({delta/opening:+.3%}) [{source["id"]}].']
    parts = []
    if current.get('repurchases') is not None:
        parts.append(f'cash spent on buybacks was {style.amount(_number(current["repurchases"]))}')
    if current.get('stock_compensation') is not None:
        parts.append(f'share-based compensation expense was {style.amount(_number(current["stock_compensation"]))}')
    bought = current.get('shares_repurchased')
    if bought is not None:
        parts.append(f'gross repurchases were {_count(_number(bought))} shares')
    if parts:
        lines.append(f'In the fiscal year ended {end}, ' + ' and '.join(parts) + f' [{source["id"]}].')
    if first != start:
        lines.append('The share counts fall after the fiscal year ends. Fiscal-year spending and the '
                     'change between cover dates cannot establish how much issuance offset buybacks.')
    elif bought is not None:
        lines.append(f'Adding gross repurchases back to the change leaves {_count(delta+bought, True)} shares '
                     f'from other movements [{source["id"]}]. That residual cannot isolate employee issuance.')
    else:
        lines.append('Gross shares repurchased are unavailable. Cash spending alone cannot isolate issuance.')
    return lines


def study(plan, result, sources, activity=None):
    """Return an attachable study, or None without a dated model or any admissible evidence."""
    try:
        cutoff = _day(plan['valuation_date'])
        currency = plan['currency']
        _require(result['valuation_date'] == str(cutoff) and result['currency'] == currency
                 and re.fullmatch('[A-Z]{3}', currency))
        _, primary = risk_review._primary(sources, cutoff)
        publications = _publications(sources, primary)
    except _INVALID:
        return None
    lines = []
    try:
        keys = plan['source_refs']['shares_outstanding']
        refs = primary.intersection([keys] if isinstance(keys, str) else keys)
        _require(refs)
        base = result['scenarios']['base']
        shares = _number(plan['actuals']['shares_outstanding'])
        extra = _number(plan['actuals'].get('dilutive_shares', 0))
        _require(shares > 0 and shares == _number(base['shares_outstanding'])
                 and shares + extra == _number(base['diluted_shares']))
        cited = ' '.join(f'[{key}]' for key in sorted(refs))
        lines.append(f'The {cutoff} model starts with {_count(shares)} shares outstanding {cited}. '
                     f'It allows {_count(extra)} additional shares for dilution ({extra/shares:.2%}), '
                     f'giving {_count(shares + extra)} shares for valuation. This allowance measures potential '
                     'dilution separately from changes in the outstanding count.')
        lines.extend(_history(sources, refs, cutoff, currency))
    except _INVALID:
        pass
    if len(lines) <= 1:
        lines.append('The available counts do not support a dated reconciliation of net dilution and buybacks.')
    for render, gap in (
        (_transactions, 'No usable Form 4 transaction series establishes insider purchases or sales. '
                        'The missing evidence does not establish inactivity.'),
        (_positions, 'Comparable outside positions and same-fund flows are unavailable. '
                     'A change in a holder’s conviction cannot be established.'),
        (_incentives, 'The evidence lacks a comparable target, result and incentive weight. '
                      'Management pay alignment remains unresolved.'),
    ):
        try:
            section = render(activity or {}, publications)
        except _INVALID:
            section = []
        lines.extend(section or [gap])
    text = '\n\n'.join(lines)
    if re.search(r'\[S[1-9]\d*\]', text):
        return dict(id='holder-activity', title='What changed for insiders and continuing shareholders', text=text)
