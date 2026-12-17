"""Offline cash, operating productivity and returns from a single issuer's annual filings."""
from __future__ import annotations

import hashlib
import re
from statistics import median

from . import evidence_tables as evidence, risk_review, roic
from .companyfacts import _cik, _day

YEARS = 10
CFO = 'NetCashProvidedByUsedInOperatingActivities'
CAPEX = 'PaymentsToAcquirePropertyPlantAndEquipment'
AP = 'IncreaseDecreaseInAccountsPayable'
BUYBACK = 'PaymentsForRepurchaseOfCommonStock'
PAYABLES = 'AccountsPayableCurrent'
INVENTORY = 'InventoryNet'
# Keep the same operating capital and tax definitions as the main history.
_TAGS = {CFO, CAPEX, AP, BUYBACK, PAYABLES, INVENTORY, *evidence.REVENUE}
for _group in (evidence.DURATIONS, roic.DURATIONS, roic.INSTANTS, roic.RATES):
    _TAGS.update(tag for tags in _group.values() for tag in tags)
_TAGS.update(tag for tags in evidence.DEFERRED_TAX_PARTS for tag in tags)


def _number(x):
    # Exclude booleans, nonfinite values and impossible magnitudes before arithmetic.
    return type(x) in (int, float) and abs(x) < 1e30


def _annual_facts(payload, currency, cutoff):
    """Keep the latest timely comparative for each exact context. A tie must agree."""
    gaap = {}
    index = {}
    facts = payload.get('facts')
    tags = facts.get('us-gaap') if isinstance(facts, dict) else None
    if not isinstance(tags, dict):
        return gaap, index
    for tag in _TAGS.intersection(tags):
        record = tags[tag]
        unit = 'pure' if tag in roic.RATES.get('operating_lease_rate', ()) else currency
        units = record.get('units') if isinstance(record, dict) else None
        rows = units.get(unit) if isinstance(units, dict) else None
        if not isinstance(rows, list):
            continue
        latest = {}
        for item in rows:
            if not isinstance(item, dict) or str(item.get('form')) not in evidence.ANNUAL_FORMS:
                continue
            filed, end = _day(item.get('filed')), _day(item.get('end'))
            start = _day(item.get('start'))
            if (not filed or not end or not end <= filed <= cutoff or not _number(item.get('val'))
                    or not re.fullmatch(r'\d{10}-\d{2}-\d{6}', str(item.get('accn')))
                    or ('start' in item and (not start or not 350 <= (end - start).days <= 380))):
                continue
            key = (item.get('start'), item['end'])
            old = latest.get(key)
            if not old or filed > old[0]:
                latest[key] = filed, item
            elif filed == old[0] and old[1] and old[1]['val'] != item['val']:
                latest[key] = filed, None
        kept = [row for _, row in latest.values() if row]
        if kept:
            gaap[tag] = {'units': {unit: kept}}
            index[tag] = {period: row for period, (_, row) in latest.items() if row}
    return gaap, index


def _annual_rows(payload, currency, cutoff):
    gaap, index = _annual_facts(payload, currency, cutoff)
    periods = evidence._fiscal_years(gaap, YEARS + 1, cutoff.isoformat())
    inputs = [evidence._roic_inputs(gaap, p, cutoff.isoformat()) for p in periods]
    measures, _ = roic.history(inputs)
    rows = []
    for period, values, returns in zip(periods, inputs, measures):
        start, end = period['start'], period['end']

        def amount(tag, anchor=None, instant=False):
            # Cash flow components belong to one statement. Pair the two balances
            # separately, since annual filings usually show fewer balance dates.
            context = (None if instant else start, end)
            item = index.get(tag, {}).get(context)
            if not item:
                return None
            if anchor:
                other = index.get(anchor, {}).get(context)
                if other and (item['filed'], item.get('accn')) != (other['filed'], other.get('accn')):
                    return None
            return item['val']

        inventory = amount(INVENTORY, instant=True)
        payable = amount(PAYABLES, INVENTORY, instant=True)
        coverage = payable / inventory if (inventory or 0) > 0 and payable is not None and payable >= 0 else None
        rows.append(dict(returns, fiscal_year_start=start, revenue=period['revenue'], currency=currency,
                         operating_income=values['operating_income'], operating_cash_flow=amount(CFO),
                         capital_expenditure=amount(CAPEX, CFO), repurchases=amount(BUYBACK, CFO),
                         ap_change=amount(AP, CFO), coverage=coverage))
    return rows[-YEARS:]


def _sources(plan, sources):
    try:
        _, primary = risk_review._primary(sources, plan['valuation_date'])
    except (ValueError, TypeError, KeyError, AttributeError):
        return []
    return [s for s in sources if s['id'] in primary and s.get('source_tier') == 'regulatory_primary'
            and isinstance(s.get('data'), dict)]


def _history(plan, sources, raw_facts):
    cutoff = _day(plan.get('valuation_date'))
    currency = plan.get('currency')
    if not cutoff or not isinstance(currency, str) or not re.fullmatch('[A-Z]{3}', currency):
        return None, []
    refs = plan.get('source_refs', {}).get('revenue', [])
    if isinstance(refs,str):
        refs=[refs]
    candidates = [s for s in sources if s.get('kind') == 'sec_facts' and (not refs or s['id'] in refs)]
    if len(candidates) != 1:
        return None, []
    source = candidates[0]
    data = source['data']
    cik = _cik((data.get('metadata') or {}).get('cik'))
    if not cik:
        return None, []
    if raw_facts is not None:
        # The caller verifies the archive checksums before decoding the payload.
        if not isinstance(raw_facts, dict) or _cik(raw_facts.get('cik')) != cik:
            return None, []
        rows = _annual_rows(raw_facts, currency, cutoff)
    else:
        # A saved five-year baseline has no per-cell filing dates. Never backdate it.
        as_of = _day((data.get('selection') or {}).get('as_of'))
        if not as_of or as_of > cutoff:
            return None, []
        cutoff = as_of
        rows = (data.get('historical_baseline') or {}).get('rows') or []
    history = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        start, end = _day(r.get('fiscal_year_start')), _day(r.get('fiscal_year_end'))
        if (r.get('currency') != currency or not start or not end or end > cutoff
                or not 350 <= (end - start).days <= 380 or not _number(r.get('revenue')) or r['revenue'] <= 0):
            continue
        row = {k: r.get(k) if _number(r.get(k)) else None for k in (
            'revenue', 'operating_income', 'operating_cash_flow', 'capital_expenditure', 'repurchases',
            'ap_change', 'coverage', 'nopat', 'invested_capital', 'operating_lease_interest')}
        for name in ('capital_expenditure', 'repurchases'):
            if (row[name] or 0) < 0:
                row[name] = None
        row.update(start=start, end=end, year=end.year, tax=r.get('nopat_tax_basis'), ebit=r.get('ebit_basis'))
        history.append(row)
    history.sort(key=lambda r: r['end'])
    period = plan.get('input_dates', {}).get('revenue', {})
    if not history or any(k + '_date' in period and history[-1][k] != _day(period[k + '_date'])
                          for k in ('start', 'end')) or any(
            a['end'] >= b['start'] for a, b in zip(history, history[1:])):
        return None, []
    return source, history[-YEARS:]


def _consecutive(rows):
    return all((b['start'] - a['end']).days == 1 for a, b in zip(rows, rows[1:]))


def _tax(plan):
    rate = plan.get('scenarios', {}).get('base', {}).get('tax_rate')
    return rate if _number(rate) and 0 <= rate < 1 else None


def _return(gain, start, end):
    a, b = start['invested_capital'], end['invested_capital']
    if a is None or b is None:
        return None, None
    change = b - a
    if (gain is None or min(a, b) <= 0 or change < roic.ROIIC_MIN_CAPITAL_CHANGE * (a + b) / 2
            or (start['operating_lease_interest'] is None) != (end['operating_lease_interest'] is None)):
        return change, None
    return change, gain / change


def _windows(rows, tax):
    """Three profit years against matched capital and against capital a year earlier."""
    for i in range(roic.ROIIC_YEARS, len(rows)):
        j = i - roic.ROIIC_YEARS
        if not _consecutive(rows[j:i+1]):
            continue
        a, b = rows[j], rows[i]
        matched = historical = None
        if None not in (tax, a['operating_income'], b['operating_income']):
            matched = (b['operating_income'] - a['operating_income']) * (1 - tax)
        if (None not in (a['nopat'], b['nopat'], a['tax'], a['ebit'])
                and a['tax'] == b['tax'] and a['ebit'] == b['ebit']
                and (a['operating_lease_interest'] is None) == (b['operating_lease_interest'] is None)):
            historical = b['nopat'] - a['nopat']
        lag = None
        if j and _consecutive(rows[j-1:j+1]):
            lag = _return(historical, rows[j-1], rows[i-1])
        added, rate = _return(matched, a, b)
        yield dict(years=f"{a['year']}–{b['year']}", end=b['end'], added=added, gain=matched, rate=rate,
                   lag_years=f"{rows[j-1]['year']}–{rows[i-1]['year']}" if lag else None,
                   historical=historical, same=_return(historical, a, b)[1], lag=lag)


def latest_return(plan, sources, raw_facts=None):
    """Latest matched operating-income change at the base tax rate, or no usable signal."""
    _, rows = _history(plan, _sources(plan, sources), raw_facts)
    windows = list(_windows(rows, _tax(plan)))
    if windows and windows[-1]['end'] == rows[-1]['end']:
        return windows[-1]['rate']
    return None


# Flattened annual tables in SEC filing excerpts. Require a real year header and
# a complete numeric row per measure. Never fill a short row from the next one.
_LABELS = {
    'operating_cash_flow': r'(?:net )?cash (?:provided by|from) operating activities',
    'capital_expenditure': r'capital expenditures?',
    'revenue': r'(?:net )?(?:sales|revenue|revenues)',
    'operating_income': r'(?:operating income|income from operations)',
    'issuer_fcf': r'free cash flow',
    'coverage': r'accounts payable (?:to|/) inventory',
    'productivity': r'(?:net )?(?:sales|revenue) per (?:(?:weighted[- ](?:average|avg)|average) )?'
                    r'(?:store|location|employee|unit|restaurant|subscriber|customer|room|member)',
}


def _table(text, end):
    text = re.sub(r'(?<=\d)\s*\n\s*%', '%', text)
    lines = [s.strip() for s in text.splitlines() if s.strip() and s.strip() != '$']
    for i, line in enumerate(lines):
        units = re.match(r'^\(?(?:dollars )?in (thousands|millions)\b', line, re.I)
        if not units:
            continue
        years = []
        for year in reversed(lines[:i]):
            if not re.fullmatch(r'(?:19|20)\d\d', year):
                break
            years.append(int(year))
        if (not 2 <= len(years) <= 15 or sorted(years) != list(range(end.year-len(years)+1, end.year+1))
                or years not in (sorted(years), sorted(years, reverse=True))):
            continue
        years.reverse()
        scale = 1000 if units[1].lower() == 'thousands' else 1000000
        columns, unit = {}, None
        for j, label in enumerate(lines[i+1:], i+1):
            name = re.sub(r'(?:\s*\((?:\$|[a-z]|\d{1,2})\))+\s*$', '', label, flags=re.I).lower()
            for field, pattern in _LABELS.items():
                if not re.fullmatch(pattern, name):
                    continue
                if field == 'productivity' and re.search(r'\bper (?!share\b)', line, re.I):
                    continue
                if field in columns:
                    return None
                cells = []
                for cell in lines[j+1:j+2+len(years)]:
                    if ('%' in cell) != (field == 'coverage'):
                        break
                    value = cell.strip('$% ').replace('−', '-')
                    if not re.fullmatch(r'(?:-?\d[\d,]*(?:\.\d+)?|\(\d[\d,]*(?:\.\d+)?\))', value):
                        break
                    if ',' in value and not re.fullmatch(r'\d{1,3}(?:,\d{3})+(?:\.\d+)?', value.strip('-()')):
                        break
                    number = float(value.strip('()').replace(',', ''))
                    cells.append(-number if value.startswith('(') else number)
                if len(cells) == len(years) and all(_number(n) for n in cells):
                    columns[field] = cells
                    if field == 'productivity':
                        unit = name.capitalize()
        if {'operating_cash_flow', 'capital_expenditure'} <= columns.keys():
            return years, columns, scale, unit
    return None


def _supplement(rows, source, sources, cutoff, extend):
    """The issuer table must reconcile cash and capex before adding its other series."""
    cik = _cik(source['data'].get('metadata', {}).get('cik'))
    end = rows[-1]['end']
    by_year = {r['year']: r for r in rows}
    if not cik or len(by_year) != len(rows) or not _consecutive(rows):
        return rows, None, None
    filings = [s for s in sources if s.get('kind') == 'sec_filing' and s['data'].get('metadata')]
    for filing in sorted(filings, key=lambda s: str(s['data'].get('metadata', {}).get('filingDate')), reverse=True):
        data = filing['data']
        meta = data.get('metadata', {})
        filed = _day(meta.get('filingDate'))
        if (not filed or not end <= filed <= cutoff or _day(meta.get('reportDate')) != end
                or meta.get('form') not in evidence.ANNUAL_FORMS or _cik(meta.get('cik')) != cik):
            continue
        for excerpt in data.get('excerpts') or []:
            text = excerpt.get('text') if isinstance(excerpt, dict) else None
            if not isinstance(text, str) or ('text_sha256' in excerpt and
                    hashlib.sha256(text.encode()).hexdigest() != excerpt['text_sha256']):
                continue
            table = _table(text, end)
            if not table:
                continue
            years, columns, scale, unit = table
            extra = {year: {name: series[j] * (0.01 if name == 'coverage' else scale)
                            for name, series in columns.items()} for j, year in enumerate(years)}
            overlap = set(by_year).intersection(extra)
            if len(overlap) < 2 or any(
                    by_year[y][key] is None or abs(by_year[y][key] - extra[y][key]) > scale / 2
                    for key in ('operating_cash_flow', 'capital_expenditure') for y in overlap):
                continue
            if any(r['capital_expenditure'] < 0 or r.get('coverage', 0) < 0 for r in extra.values()):
                continue
            # Some tables give net sales excluding other revenue. Do not splice
            # those into a total-revenue history, even if the cash flows match.
            for key in ('revenue', 'operating_income', 'coverage'):
                if key not in columns:
                    continue
                tolerance = .0005 if key == 'coverage' else scale / 2
                if any(by_year[y].get(key) is not None and abs(by_year[y][key] - extra[y][key]) > tolerance
                       for y in overlap):
                    for entry in extra.values():
                        entry.pop(key)
            combined = []
            for y in sorted(set(by_year) | (set(extra) if extend else set()))[-YEARS:]:
                row = dict(by_year.get(y, {'year': y}))
                for key, value in extra.get(y, {}).items():
                    if key not in row or (key == 'coverage' and row[key] is None):
                        row[key] = value
                combined.append(row)
            return combined, filing['id'], unit
    return rows, None, None


def _money(value, scale=1e6):
    if value is None:
        return '—'
    x = value / scale
    if 0 < abs(x) < .1:
        return f'{x:.3g}'
    return f'{x:,.1f}' if scale == 1e6 else f'{x:,.0f}'


def _pct(value):
    return '—' if value is None else f'{value:.1%}'


def _grid(rows, columns):
    labels = [c[0] for c in columns]
    lines = ['| ' + ' | '.join(labels) + ' |', '|' + '---:|' * len(labels)]
    for row in rows:
        lines.append('| ' + ' | '.join(fmt(row.get(key)) for _, key, fmt in columns) + ' |')
    return '\n'.join(lines)


def _decomposition(rows, tax):
    """Do not extrapolate one company-wide incremental return to a new project."""
    if tax is None:
        return []
    values = []
    for span in (3,4,6):
        if len(rows)<=span or not _consecutive(rows[-span-1:]):
            continue
        a, b = rows[-span-1], rows[-1]
        if None in (a.get('operating_income'),b.get('operating_income')) or min(a['revenue'],b['revenue'])<=0:
            continue
        margin = b['operating_income']/b['revenue']
        gain = (b['operating_income']-a['operating_income'])*(1-tax)
        sales = (b['revenue']-a['revenue'])*margin*(1-tax)
        added, rate = _return(gain,a,b)
        if added is None:
            continue
        values.append(dict(period=f"{a['year']}–{b['year']}",sales=sales,margin=gain-sales,
                           added=added,rate=rate))
    if not values:
        return []
    return ['The sales effect applies the ending margin to added sales. The remaining change in after-tax '
            'profit comes from the margin change on opening sales. Neither identifies the return from new sites. '
            'Rent stays in operating costs. Where invested capital includes right-of-use assets, check the '
            'associated current liability before removing them.',
            _grid(values,[('Period','period',str),('Sales effect','sales',_money),
                          ('Margin effect','margin',_money),('Capital change','added',_money),
                          ('Return','rate',lambda x:'—' if x is None else f'{x:.2%}')])]



def _returns(rows, tax):
    windows = list(_windows(rows, tax))[-4:]
    if not any(w['added'] is not None and w['gain'] is not None for w in windows):
        return ['The available periods do not support a matched three-year return on added capital.']
    body = [f'The comparison applies the base tax rate of {tax:.2%} to the change in reported operating '
            'income, leaving rent in expenses. It divides that profit change by the increase in invested '
            'capital over the same three years. Overlapping periods share observations.',
            _grid(windows, [('Period', 'years', str), ('Profit change', 'gain', _money),
                            ('Capital change', 'added', _money),
                            ('Return', 'rate', lambda v: '—' if v is None else f'{v:.2%}')])]
    body.extend(_decomposition(rows,tax))
    w = windows[-1]
    if w['lag'] and None not in (w['same'], w['lag'][1], w['rate']):
        body.append(f"For {w['years']}, the historical measure of after-tax operating profit changed by "
                    f"{_money(w['historical'])} million. It uses each year’s tax rate and adds back "
                    f"acquired amortization and lease interest where measured. Dividing by "
                    f"{_money(w['lag'][0])} million invested in {w['lag_years']} gives {w['lag'][1]:.2%}. "
                    f"Matching the years gives {w['same']:.2%}. Changing the profit basis gives "
                    f"{w['rate']:.2%} as shown above.")
    body.append('Invested capital excludes excess cash, nonoperating investments and noninterest-bearing '
                'current liabilities. Returns require positive capital at both dates, an increase of at '
                'least 10% of their average and consistent lease data. The company totals combine old and '
                'new operations, including acquisitions.')
    return body


def _totals(rows, currency):
    matched = [r for r in rows if r.get('after') is not None]
    if len(matched) < 2:
        return []
    net = sum(r['after'] for r in matched)

    def amount(value):
        if abs(value) >= 1e9:
            return f'{currency} {value / 1e9:,.2f}bn'
        return f'{currency} {_money(value)}m'

    parts = [f'Operating cash after capex totaled {amount(net)} across {len(matched)} reported years.']
    if all(r.get('ap_change') is not None for r in matched):
        change = sum(r['ap_change'] for r in matched)
        parts.append(f'The net cash contribution from changes in payables was {amount(change)}.')
    if all(r.get('repurchases') is not None for r in matched):
        spent = sum(r['repurchases'] for r in matched)
        parts.append(f'Common share repurchases used {amount(spent)}.')
        if spent > net >= 0:
            parts.append(f'That exceeded cash after capex by {amount(spent - net)}. '
                         'These totals cannot identify how a particular purchase was funded.')
    else:
        parts.append('Incomplete buyback amounts prevent a full comparison.')
    return [' '.join(parts)]


def study(plan, result, sources, raw_facts=None):
    """Build a source-linked chapter without changing the underwriting or the forecast."""
    if any(k in result and result[k] != plan.get(k) for k in ('currency', 'valuation_date')):
        return None
    sources = _sources(plan, sources)
    source, history = _history(plan, sources, raw_facts)
    if not history:
        return None
    currency = plan['currency']
    rows, filing, unit = _supplement(history, source, sources, _day(plan['valuation_date']), raw_facts is None)
    for r in rows:
        cash, capex = r.get('operating_cash_flow'), r.get('capital_expenditure')
        if None not in (cash, capex):
            r['after'] = cash - capex
        if r.get('revenue'):
            for name, field in (('margin', 'operating_income'), ('cash_margin', 'after')):
                if r.get(field) is not None:
                    r[name] = r[field] / r['revenue']
            if None not in (r.get('after'), r.get('ap_change')):
                r['ex_ap'] = (r['after'] - r['ap_change']) / r['revenue']
    if not any(r.get('after') is not None for r in rows):
        return None

    def present(field):
        return any(r.get(field) is not None for r in rows)

    last, first = rows[-1], rows[0]
    paragraphs = []
    margins = [r['ex_ap'] for r in rows if r.get('ex_ap') is not None]
    if len(margins) >= 3 and last.get('ex_ap') is not None:
        paragraphs.append(f"Excluding the cash effect of payables, the margin after capex was "
                          f"{last['ex_ap']:.1%} in the year ended {last['end']}, against a "
                          f"{len(margins)}-year median of {median(margins):.1%}.")
    if len(rows) > 1 and (first.get('after') or 0) > 0 and last.get('after') is not None:
        trend = f"Cash after capex changed by {last['after'] / first['after'] - 1:+.0%}"
        if unit and (first.get('productivity') or 0) > 0 and last.get('productivity') is not None:
            trend += f" and nominal {unit.lower()} by {last['productivity'] / first['productivity'] - 1:+.0%}"
        paragraphs.append(f"{trend} from {first['year']} to {last['year']}.")

    cutoff = plan['valuation_date'] if raw_facts is not None else source['data']['selection']['as_of']
    origin = (f"Annual SEC company facts [{source['id']}] use the latest comparative available "
              f"by {cutoff} for each fiscal period")
    if filing:
        origin += (f'. The annual table [{filing}] agrees on operating cash and capex in every overlapping '
                   'year at its printed precision')
        if len(rows) > len(history):
            origin += ' and supplies the earlier years'
    if unit:
        origin += f'. The {unit.lower()} figures reflect nominal prices and can vary with business mix'
    paragraphs.append(f'{origin}. Amounts in {currency} millions unless indicated. A dash means unavailable.')
    year = ('Year ended', 'year', str)
    if len({r['year'] for r in rows}) != len(rows):
        year = ('Year ended', 'end', str)
    cash_columns = [year]
    if unit:
        cash_columns.append(('Per ' + unit.split(' per ')[1].replace('weighted-average ', '') + ' (000s)',
                             'productivity', lambda v: _money(v, 1e3)))
    cash_columns += [('Operating cash', 'operating_cash_flow', _money), ('Capex', 'capital_expenditure', _money),
                     ('After capex', 'after', _money)]
    if present('issuer_fcf'):
        cash_columns.append(('Issuer FCF', 'issuer_fcf', _money))
    if present('repurchases'):
        cash_columns.append(('Buybacks', 'repurchases', _money))
    paragraphs.append(_grid(rows, cash_columns))
    if last.get('issuer_fcf') is not None and last.get('after') is not None:
        gap = last['issuer_fcf'] - last['after']
        relation = f"{_money(abs(gap))} million {'above' if gap > 0 else 'below'}" if gap else 'equal to'
        paragraphs.append(f"In {last['year']} the issuer’s free cash flow was {relation} operating cash "
                          'less capex. The comparison leaves issuer adjustments separate from forecast cash flows.')
    paragraphs.extend(_totals(rows, currency))
    operating = [('Sales', 'revenue', _money), ('Operating margin', 'margin', _pct),
                 ('After capex / sales', 'cash_margin', _pct), ('AP / inventory', 'coverage', _pct),
                 ('AP change', 'ap_change', _money), ('Ex-AP margin', 'ex_ap', _pct)]
    paragraphs.append(_grid(rows, [year] + [c for c in operating if present(c[1])]))
    if margins:
        paragraphs.append('AP change is the signed cash flow effect of accounts payable. The last margin '
                          'subtracts that amount from cash after capex and divides by sales, retaining '
                          'inventory spending. It tests reliance on supplier funding. Deducting it again '
                          'in the forecast would double count working capital.')
    if present('coverage'):
        if (len(rows) > 1 and _consecutive(history) and last.get('coverage') is not None
                and rows[-2].get('coverage') is not None and (last.get('ap_change') or 0) > 0
                and round(last['coverage'], 3) < round(rows[-2]['coverage'], 3)):
            paragraphs.append(f"Payables contributed cash in {last['year']} even as their share of "
                              f"inventory fell from {rows[-2]['coverage']:.1%} to {last['coverage']:.1%}.")
        paragraphs.append('Payables relative to inventory compare year-end balances. Changes can reflect '
                          'purchase timing or mix, so the ratio alone cannot establish a change in vendor terms.')
    if not margins:
        paragraphs.append('A separate cash flow series for payables is unavailable. Balance movements can '
                          'include acquisitions or currency effects and cannot substitute for cash flows.')
    if len(rows) < YEARS or not _consecutive(history) or any(r.get('after') is None for r in rows):
        paragraphs.append('The available filings do not establish ten consecutive years on this basis.')
    paragraphs += _returns(history, _tax(plan))
    return dict(id='cash-record', title='Cash generation, reinvestment and operating productivity',
                text='\n\n'.join(paragraphs))
