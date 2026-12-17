"""A short memo from the same cash flows, evidence and argument as the report.

No provider calls. The review loop reads the exact note that goes to the reader.
The separately authored memo also carries the joint sales/margin test.
"""
from __future__ import annotations

from datetime import date, timedelta
import math
import re

from . import base_rates, memo_style as ms, quality


def _refs(*groups):
    items = (key for group in groups for key in ([group] if isinstance(group, str) else group))
    return ' '.join('[' + key + ']' for key in dict.fromkeys(items)
                    if isinstance(key, str) and re.fullmatch(r'S\d+', key))


def _pct(value):
    return ms.fmt(value, ms.P1)


def _rate(value):
    return ms.fmt(value, ms.P2)


def _table(headers, rows):
    return ['| ' + ' | '.join(headers) + ' |', '|---|' + '---:|' * (len(headers) - 1),
            *['| ' + ' | '.join(row) + ' |' for row in rows]]


def remaining_year(result):
    """Show the operating hurdle from the last reported period to fiscal year-end."""
    check = result.get('remaining_year')
    if not check:
        return []
    amount = ms.Style(check['currency']).amount
    actual, period = check['year_to_date'], check['period']
    dates = actual['period']
    timing = ('The DCF separately prorates first-year cash flow from the valuation date.'
              if result['scenarios']['base'].get('stub_years') else
              'The DCF still counts the full first year of cash flow.')
    lines = ['### What must the rest of the fiscal year deliver?', '',
             f'From {dates["start_date"]} through {dates["end_date"]}, the company reported '
             f'{amount(actual["revenue"])} in sales and {amount(actual["operating_income"])} in operating income '
             f'({_pct(actual["operating_margin"])} margin) {_refs(actual["source_refs"])}. '
             f'Subtracting the unrounded results from each full-year forecast gives the sales and EBIT needed from '
             f'{period["start_date"]} through the modeled year-end of {period["end_date"]}. {timing}', '']
    rows = []
    for name in ('bear', 'base', 'bull'):
        row = check['scenarios'][name]
        rows.append([name.title(), amount(row['full_year_revenue']), amount(row['full_year_ebit']),
                     amount(row['revenue']), amount(row['ebit']), ms.pct(row['operating_margin'])])
    lines += _table(['Case', 'Full-year sales', 'Full-year EBIT', 'Remaining sales', 'Remaining EBIT',
                     'Implied margin'], rows)
    if any(row['revenue'] <= 0 for row in check['scenarios'].values()):
        lines += ['', 'Where reported sales already meet or exceed the full-year forecast, the remaining '
                  'operating margin has no meaningful denominator.']
    return lines


def joint_test(result):
    """Shared by the report digest and the longer, independently written memo."""
    test = result.get('growth_margin_test')
    if not test:
        return []
    style = ms.Style(result['currency'])
    rows = []
    for row in test['rows']:
        if row['status'] in ('different_horizon', 'not_calculated'):
            reason = 'Different horizon' if row['status'] == 'different_horizon' else 'Unavailable'
            rows.append([row['sales_path'].title(), '–', '–', '–', reason])
            continue
        margins = ' or '.join(_pct(x['final_margin']) for x in row['solutions'])
        rows.append([row['sales_path'].title(), _pct(row['compound_growth']),
                     style.amount(row['net_reinvestment']), style.per_share(row['value_at_base_margins']),
                     margins or 'No match found'])
    years = test['years']
    lines = ['### Which combinations of growth and margin explain the price?', '',
             f'The base operating margin ends at {_pct(test["base_final_margin"])}. First change sales alone, '
             'funding each path at the base sales-to-capital ratios. Then shift every base operating margin by '
             'the same number of percentage points until value equals the quote. The last margin persists. '
             'Tax rates, discount rates, terminal growth and returns stay fixed.', '']
    lines += _table(['Sales path', f'Annual growth over {years} years', 'Total net investment',
                     'Value at base margins', f'Year {years} margin at price'], rows)
    lines += ['', 'The bear and bull rows borrow only sales from those scenarios. Investment sums full years '
              'before discounting. Each margin is a conditional solution, with no claim that the business can earn it.']
    peak = result.get('cost_path_continuity') or {}
    if peak.get('max_operating_margin') is not None:
        lines.append(f'The highest reported annual margin in the comparison was '
                     f'{_pct(peak["max_operating_margin"])} {_refs(peak.get("source_refs", []))}.')
    return lines


def durable_returns(result):
    """Show the price argument when risk and returns on new capital change together."""
    test = result.get('durable_returns_test')
    if not test:
        return []
    share = ms.Style(result['currency']).per_share
    start = _rate(test['initial_rate'])
    rows = []
    for row in test['rows']:
        path = f'{start} to {_rate(row["terminal_rate"])}' if row['discount_path'] == 'base' else f'Flat {start}'
        if row['status'] == 'rate_at_or_below_growth':
            cells = ['–', '–', 'Rate at or below growth']
        elif row['status'] == 'not_calculated':
            cells = ['–', '–', 'Unavailable']
        else:
            growth = ' or '.join(_pct(g) for g in row['growth_solutions'])
            cells = [_pct(row['reinvestment_rate']), share(row['per_share_value']), growth or 'No match found']
        rows.append([path, _rate(row['terminal_return']), *cells])
    lines = ['### What if business risk and excess returns persist?', '',
             f'Keep forecast sales and try two discount paths. On each path, vary what new capital earns after '
             f'year {test["years"]}. Each case funds {_rate(test["terminal_growth"])} perpetual growth. '
             'The last column replaces forecast growth with the constant annual rate needed to match the price, '
             'keeping base margins and capital efficiency.', '']
    lines += _table(['Cost of capital', 'Terminal return', 'Profit reinvested in perpetuity',
                     'Value per share', 'Sales growth at price'], rows)
    lines += ['', 'A lower discount rate raises the value of each future dollar. A higher return lets the business '
              'keep more of those dollars at the same growth rate. The effects interact. '
              'Returns above cost require an advantage that survives competition indefinitely. '
              'The growth search covers −50% to 50% a year.']
    # Show the economic time horizon of the most generous tested path, even
    # when that path has no finite solution. A price match isn't a forecast.
    candidates = [r for r in test['rows'] if r.get('duration')]
    if candidates:
        row = max(candidates, key=lambda r: r['per_share_value'])
        d = row['duration']
        short, long = d['values']
        risk = ('a flat ' + start if row['discount_path'] == 'flat'
                else 'the forecast path from ' + start + ' to ' + _rate(row['terminal_rate']))
        answer = {
            'below_at_cost': 'The value already exceeds the quote with new projects earning their cost.',
            'above_perpetual': 'Even permanent excess returns fall short of the quote on this sales path.',
            'perpetual_only': 'Only permanent excess returns match the quote on this sales path.',
            'finite': 'Matching the quote takes about %.1f additional years on this path.' %
                      (d['additional_years_at_price'] or 0),
        }[d['status']]
        lines += ['', f'At {risk}, suppose new projects earn {_rate(row["terminal_return"])} after year '
                  f'{test["years"]}. If that advantage lasts another 10 years, the value is '
                  f'{share(short["per_share"])} per share. Extending it to 30 years gives {share(long["per_share"])}. '
                  'New projects then earn their cost while earlier projects keep their earnings. ' + answer]
    if any(row.get('narrow_spread') for row in test['rows']):
        lines.append('The terminal discount rate in at least one fixed-return case sits within two points of '
                     'perpetual growth. Small changes there can move the value sharply.')
    return lines


def _price(plan, result, style):
    base = result['scenarios']['base']
    reverse = result.get('reverse_dcf') or {}
    paths = reverse.get('solution_projections') or []
    if not paths:
        bounds = reverse.get('search_range')
        return ([f'No constant sales growth rate matched the quote in the search from {_pct(bounds[0])} '
                 f'to {_pct(bounds[1])}. Other paths could still explain the price.'] if bounds else
                ['No reverse valuation is available.'])
    n = base.get('explicit_forecast_years', len(base['cashflows']))
    end = base['cashflows'][n-1]
    growth = (end['revenue'] / plan['actuals']['revenue']) ** (1 / n) - 1
    rates = [p['constant_annual_growth'] for p in paths]
    answer = ' or '.join(_pct(r) for r in rates)
    lines = [f'**The price test.** Base sales compound at {_pct(growth)} over {n} years. '
             f'At constant growth of {answer} a year, the model matches the quote. '
             'This holds the base margins, tax rates, capital efficiency, cost of capital and terminal '
             'assumptions fixed. Investors could price a different combination.']
    comparison = result.get('base_rates') or {}
    ref = (comparison.get('references') or {}).get(str(n))
    positions = ((comparison.get('scenarios') or {}).get('base') or {}).get(str(n))
    if ref and positions:
        ranks = [base_rates.constant_positions(comparison, rate, n)[str(n)]['description'] for rate in rates]
        basis = (f'real growth assuming {_pct(comparison["inflation_assumption"])} inflation'
                 if ref['growth_basis'] == 'real' else 'nominal growth')
        method = 'interpolated bins' if ref['method'] == 'bins' else 'a normal approximation'
        lines += ['', f'Among companies starting with sales {ref["class_label"]} in {ref["price_year"]} dollars, '
                  f'the base falls at the {positions["description"]} and the price test at the {" or ".join(ranks)}. '
                  f'The comparison uses {basis} and {method} ({ref["source_short"]}, {ref["exhibit"]}, '
                  f'p. {ref["page"]}). These ranks describe history. Company-specific odds remain unknown.']
    else:
        lines += ['', 'No comparable historical growth distribution covers this currency, size and horizon.']
    if len(paths) > 1:
        return lines + ['', 'Several growth paths clear the quote. The evidence would have to distinguish them.']
    match = paths[0]
    rows = match['cashflows'][:n]
    lines += ['', price_bridge(result, style)]
    negative = sum(f['fcff'] < 0 for f in rows)
    if negative:
        lines.append(f'The price path generates negative free cash flow in {negative} of {n} years.')
    return lines


def price_bridge(result, style, *, table=False):
    """Attribute a unique price match. Never silently pick the first of several roots."""
    paths = (result.get('reverse_dcf') or {}).get('solution_projections') or []
    attribution = result.get('price_attribution')
    if len(paths) != 1 or not attribution:
        return ''
    n = attribution['years']
    growth = _pct(attribution['constant_annual_growth'])
    forecast = attribution['forecast_delta_per_share']
    continuing = attribution['continuing_delta_per_share']
    investment = style.amount(attribution['change_in_net_investment'], signed=True)
    if table:
        return '\n'.join(_table(
            ['Price path vs. base', f'Net investment change over {n} years',
             'Forecast value change per share', 'Continuing value change per share'],
            [[f'{growth} annual sales growth', investment, style.per_share(forecast, signed=True),
              style.per_share(continuing, signed=True)]]))
    text = (f'**What funds the price path?** At constant {growth} sales growth, '
            f'year {n} sales reach {style.amount(attribution["price_path_final_sales"])} against '
            f'{style.amount(attribution["base_final_sales"])} in the base. Cumulative net investment changes '
            f'by {investment}. Holding financing and shares fixed, '
            f'the change in present value per share is {style.per_share(forecast, signed=True)} from forecast cash '
            f'flows and {style.per_share(continuing, signed=True)} from continuing value.')
    if abs(continuing) > abs(forecast) and abs(continuing) > .01:
        text += ' Most of the difference depends on profit that survives beyond the forecast.'
    return text


def no_growth_equivalent(row):
    """A linked terminal return prices only flat earnings at or below growth."""
    spread = row.get('terminal_spread_at_implied_return')
    # Bisection can leave the rate a few floating-point units above exact equality.
    return bool(row.get('terminal_return_tracks_rate') and spread is not None and spread <= 1e-12)


def rate_test(result, *, warning_only=False):
    """Separate operating expectations from discount-rate and terminal funding assumptions."""
    row = ((result.get('implied_return_at_price') or {}).get('scenarios') or {}).get('base') or {}
    implied = row.get('implied_return')
    equivalent = row.get('required_return_flat_equivalent')
    if implied is None or equivalent is None:
        if warning_only or not row:
            return ''
        return ('Several flat rates fit the valuation, so there is no unique rate comparison.'
                if row.get('status') == 'multiple_solutions' else
                'The flat-rate search could not match both base value and the quote.')
    burden = row.get('terminal_reinvestment_at_implied_rate')
    warning = ''
    flat_earnings = no_growth_equivalent(row)
    if flat_earnings:
        spread = row['terminal_spread_at_implied_return']
        below = spread < -1e-12
        relation = 'below' if below else 'equal to'
        warning = (f'A flat {_rate(implied)} matches the quote, {relation} the {_rate(implied - spread)} terminal growth assumption. '
                   'The match uses a no-growth equivalent that holds after-tax operating profit flat forever.')
        if below and burden is not None:
            warning += (f' Sustaining the assumed growth would require reinvesting {_pct(burden)} of steady-state '
                        'after-tax operating profit and raising outside funding indefinitely.')
    elif burden is not None and burden > 1:
        warning = (f'At the price-implied rate of {_rate(implied)}, the base growth assumption requires '
                   f'reinvesting {_pct(burden)} of steady-state after-tax operating profit. '
                   'That would require outside funding indefinitely, which makes this explanation hard to sustain.')
    elif row.get('fragile'):
        warning = ('The price-implied rate is within two percentage points of perpetual growth. '
                   'A small change in either can move value sharply.')
    if warning_only:
        return warning
    text = (f'**Could the cost of capital explain the price?** With the base operating forecast, '
            f'a flat {_rate(equivalent)} discount rate reproduces base value. ')
    if not flat_earnings:
        text += f'A flat {_rate(implied)} matches the quote. '
    if row.get('terminal_return_tracks_rate'):
        text += 'In each test, new investment eventually earns the tested rate. '
    else:
        text += 'The terminal return on new capital stays fixed. '
    if flat_earnings:
        return text + warning + ' Shareholder returns remain uncertain.'
    return text + 'These rates price the business. Shareholder returns remain uncertain.' + (' ' + warning if warning else '')


def _annual_end(period):
    """Require the same annual duration for reported results and forecast anchors."""
    try:
        start = date.fromisoformat(period['start_date'])
        end = date.fromisoformat(period['end_date'])
    except (KeyError, TypeError, ValueError):
        return None
    return end if 320 <= (end - start).days <= 400 else None


def _forecast_dates(plan, count):
    """Use an explicit fiscal calendar as a unit. Never mix a broken one with anniversaries."""
    from .valuation import _one_year_after
    try:
        annual = plan['input_dates']['revenue']
        anchor = _annual_end(annual)
        if anchor is None:
            return []
        if (plan.get('valuation_timing') or {}).get('anchor_date', annual['end_date']) != annual['end_date']:
            return []
        periods = plan.get('forecast_periods', [])
        if not isinstance(periods, list):
            return []
        ends = []
        for index in range(count):
            if periods:
                row = periods[index]
                if not isinstance(row, dict) or row.get('year', index + 1) != index + 1:
                    return []
                end = date.fromisoformat(row.get('period_end', row.get('end_date')))
                start = (anchor + timedelta(days=1)).isoformat()
                days = (end - anchor).days
                if (days not in (364, 365, 366, 371) or row.get('weeks', days / 7) != days / 7 or
                        row.get('end_date', end.isoformat()) != end.isoformat() or
                        any(row.get(k, start) != start for k in ('period_start', 'start_date'))):
                    return []
            else:
                end = _one_year_after(anchor)
            ends.append(end.isoformat())
            anchor = end
        return ends
    except (KeyError, IndexError, TypeError, ValueError, OverflowError):
        return []


def _segments(sources, refs, annual):
    """Compare same-axis reported margins. Segment sales can include internal transfers."""
    from .pipeline import _finite_number
    for source in sources:
        if source.get('id') not in refs or source.get('source_tier') != 'regulatory_primary':
            continue
        data = source.get('data') or {}
        metadata = data.get('metadata') if isinstance(data, dict) else None
        if not isinstance(metadata, dict) or metadata.get('reportDate') != annual:
            continue
        tables = source.get('breakdown_tables') or data.get('breakdown_tables') or {}
        if not isinstance(tables, dict):
            continue
        for axis in ('segment', 'geography', 'product_or_service'):
            table = tables.get(axis)
            if not isinstance(table, dict) or not isinstance(table.get('members'), list):
                continue
            ends = table.get('fiscal_year_ends')
            if not isinstance(ends, list) or ends[:1] != [annual]:
                continue
            margins = []
            for item in table['members']:
                if not isinstance(item, dict):
                    continue
                series = [item.get(k) for k in ('operating_margin', 'revenue', 'operating_income')]
                if not all(isinstance(values, list) and values for values in series):
                    continue
                label = item.get('label')
                margin, sales, profit = (values[0] for values in series)
                if (isinstance(label, str) and re.fullmatch(r"[\w .,’&'()-]{1,70}", label) and
                        all(_finite_number(x) for x in (margin, sales, profit)) and sales > 0 and
                        math.isclose(margin, profit / sales)):
                    margins.append((margin, label.removesuffix(' Segment')))
            if len(margins) >= 2:
                margins.sort(reverse=True)
                pairs = [margins[0], margins[-1]]
                if pairs[0][1] == pairs[1][1]:
                    continue
                return ('For the year ended ' + annual + ', operating margins ranged from '
                        f'{_pct(pairs[1][0])} in {pairs[1][1]} to {_pct(pairs[0][0])} in {pairs[0][1]} '
                        f'among the disclosed lines with both sales and operating income {_refs(source["id"])}. '
                        'These lines can overlap and may exclude corporate costs.')
    return ''


def _outlook(plan, result, sources, style):
    """Keep reported income, full operating years and the valuation stub on their own bases."""
    from .pipeline import _finite_number
    base = result['scenarios']['base']
    flows = base['cashflows'][:min(3, base.get('explicit_forecast_years', 3))]
    ends = _forecast_dates(plan, len(flows))
    dates = (plan.get('input_dates') or {}).get('revenue') or {}
    sales = plan['actuals']['revenue']
    reported = plan.get('reported_inputs') or {}
    filed = (reported.get('input_dates') or {}).get('revenue') or {}
    refs = result['source_refs']['revenue']
    currency = result['currency']
    def same_units(row):
        return (row.get('currency', currency) == currency and row.get('amount_unit', 'currency_units') == 'currency_units'
                and row.get('unit', currency) in (currency, 'iso4217:' + currency, 'currency_units'))

    primary = {s.get('id') for s in sources if 'regulatory_primary' in (s.get('kind'), s.get('source_tier'))}
    def sourced(ids):
        return isinstance(ids, list) and bool(ids) and all(isinstance(k, str) and k in primary for k in ids)

    matched = (_annual_end(dates) is not None and reported.get('currency') == currency and
               same_units(reported) and sourced(refs) and
               (reported.get('actuals') or {}).get('revenue') == sales and
               all(dates.get(k) and dates[k] == filed.get(k) for k in ('start_date', 'end_date')))
    lines = ['## How sales become cash', '']
    rows = []
    if matched:
        annual = dates['end_date']
        segments = _segments(sources, refs, annual)
        if segments:
            lines += [segments, '']
        reference = reported.get('operating_reference') or {}
        if 'operating_reference' not in reported and sources:
            # Earlier plans predate the reference. Read the same primary facts without repinning the plan.
            from .inputs import canonical_reported_inputs
            prior = canonical_reported_inputs(sources, currency=result['currency'], as_of=plan.get('valuation_date'))
            if (prior.get('actuals') or {}).get('revenue') == sales:
                reference = prior.get('operating_reference') or {}
        income = (reference.get('lines') or {}).get('operating_income') or {}
        actual = [annual + ' actual', style.amount(sales), '–', '–', '–', '–', '–']
        if (not reference.get('conflicts') and reference.get('currency') == result['currency'] and
                all((reference.get('period') or {}).get(k) == dates[k] for k in ('start_date', 'end_date')) and
                same_units(reference) and same_units(income) and
                income.get('basis') == 'reported' and sourced(income.get('source_refs')) and
                _finite_number(income.get('value')) and _finite_number(reference.get('operating_margin')) and
                math.isclose(reference['operating_margin'], income['value'] / sales)):
            actual[2:4] = [style.amount(income['value']), _pct(reference['operating_margin'])]
            refs = [*refs, *income['source_refs']]
        actual[0] += ' ' + _refs(refs)
        rows.append(actual)
    else:
        lines += [f'The model starts from {style.amount(sales)} in sales {_refs(refs)}.', '']
    for i, f in enumerate(flows):
        period = ends[i] if ends else f'Year {i + 1}'
        rows.append([period + ' base', style.amount(f['revenue']), style.amount(f['ebit']),
                     _pct(f['ebit_margin']), style.amount(f['nopat']), style.amount(f['net_reinvestment']),
                     style.amount(f['fcff'])])
    lines += _table(['Full year', 'Revenue', 'EBIT', 'EBIT margin', 'NOPAT', 'Net investment', 'FCFF'], rows)
    periods = plan.get('forecast_periods')
    basis = ''
    if ends:
        if not periods:
            basis = 'Base dates are modeled year-end anniversaries. '
        elif all(row.get('fiscal_year') for row in periods[:len(ends)]):
            basis = 'Base dates follow the forecast fiscal calendar. '
        else:
            basis = 'Each base row covers the year ending on the date shown. '
    lines += ['', basis + 'The base forecast subtracts net investment from after-tax operating profit (NOPAT) '
              'to get free cash flow to the firm (FCFF), before payments to lenders and shareholders. '
              'Neither measure represents net income.' + (' Dashes mark figures without a comparable reported basis.' if matched else '')]
    if base.get('stub_years'):
        lines += ['', f'The valuation includes only {_pct(1 - base["stub_years"])} of first-year cash flow. '
                  'The debt balance stays at the reporting date.']
    return lines


def _economics(plan, result, style):
    from .pipeline import _listed_investment_note
    base = result['scenarios']['base']
    flows = base['cashflows']
    n = base.get('explicit_forecast_years', len(flows))
    amount, share = style.amount, style.per_share
    dates, refs = plan.get('input_dates') or {}, result['source_refs']
    lines = ['## From cash flow to value']
    wacc = result['computed_diagnostics']['base_wacc']['baseline_wacc']
    final = base.get('terminal_rate', wacc)
    g = base.get('terminal_growth', plan['scenarios']['base'].get('terminal_growth'))
    ret = base['terminal_roic_applied']
    economics = result.get('incremental_economics')
    if economics:
        invested = economics['net_investment']
        if invested > 0:
            incremental = economics['incremental_return']
            lines += ['', f'Over the last three explicit years, the forecast adds '
                      f'{amount(economics["nopat_change"])} of annual after-tax profit '
                      f'on {amount(invested)} of net investment. That implies a {_pct(incremental)} incremental '
                      f'return against a year {n} cost of capital of {_rate(flows[n-1].get("discount_rate", wacc))}. '
                      'Margin changes on existing sales can also move that return.']
        else:
            lines += ['', 'Net investment over the last three years is zero or negative, so a return on '
                      'incremental capital would be misleading.']
    calc = result.get('discount_rate_calculation')
    if calc:
        model = plan['discount_rate']
        rate_refs = _refs(key for field in ('risk_free_rate', 'equity_risk_premium', 'unlevered_beta', 'pretax_cost_of_debt')
                          for key in model[field].get('source_refs', []))
        lines += ['', f'The risk-free rate of {_rate(model["risk_free_rate"]["value"])} and equity premium of '
                  f'{_rate(model["equity_risk_premium"]["value"])} imply a {_rate(calc["cost_of_equity"])} equity cost '
                  f'at a levered beta of {ms.fmt(calc["relevered_beta"], ms.F2)}. Debt costs '
                  f'{_rate(calc["after_tax_cost_of_debt"])} after tax and accounts for {_pct(calc["debt_weight"])} '
                  f'of financing {rate_refs}.']
    rate_path = (f'The weighted average cost of capital starts at {_rate(wacc)} and ends at {_rate(final)}.'
                 if wacc != final else f'The discount rate stays at {_rate(wacc)}.')
    if calc and calc.get('basis') == 'house_hurdle':
        rate_path = f'The analyst uses a {_rate(wacc)} hurdle rate in place of the {_rate(calc["market_wacc"])} cost of capital.'
    lines += ['', rate_path + f' In steady state, growth of {_rate(g)} and a return of {_rate(ret)} on new capital require reinvesting '
              f'{_pct(base["terminal_reinvestment_rate"])} of after-tax operating profit.']
    if base.get('terminal_rnd_net_investment'):
        lines.append(f'Terminal profit includes {amount(base["terminal_rnd_net_investment"])} of net research '
                     'investment to avoid charging it twice.')
    panel = {row['name']: row.get('per_share_value') for row in (result.get('convention_panel') or {}).get('rows', [])}
    neutral = panel.get('terminal_return_equals_terminal_rate')
    if math.isclose(ret, final, abs_tol=1e-10):
        lines.append('New investment then earns its cost. Faster growth alone adds no value at fixed terminal profit.')
    elif neutral is not None:
        lines.append(f'If new investment earned only its cost in perpetuity, value would be {share(neutral)} per share.')
    horizons = [(y, panel.get(f'competitive_advantage_period_{y}_years')) for y in (5, 15, 20) if y != n]
    cases = [f'{share(v)} for {y} years' for y, v in horizons if v is not None]
    if cases:
        lines += ['', f'**How long can the economics last?** Changing the {n}-year forecast horizon and then '
                  'applying the same terminal rules gives per-share values of ' + ', '.join(cases) + '.']
    values = [panel.get('required_return_' + direction + '_1_point') for direction in ('minus', 'plus')]
    if all(v is not None for v in values):
        lines.append(f'Moving discount rates down one point gives {share(values[0])}. '
                     f'Moving them up one point gives {share(values[1])}.')
    fraction = base['terminal_value_fraction']
    weight = (f' ({_pct(fraction)} of enterprise value)' if base['enterprise_value'] > 0 else '')
    debt = (f'add net cash of {amount(-base["net_debt"])}' if base["net_debt"] < 0 else
            f'subtract net debt of {amount(base["net_debt"])}')
    bridge_keys = ('net_debt', 'shares_outstanding', 'other_equity_claims', 'nonoperating_assets', 'dilutive_shares')
    sources = _refs(*(refs.get(field) or [] for field in bridge_keys))
    lines += ['', f'**From operations to equity.** Forecast cash flows are worth {amount(base["pv_forecast_fcff"])} '
              f'and continuing value contributes {amount(base["pv_terminal_value"])}{weight}. '
              f'From {amount(base["enterprise_value"])} of enterprise value, {debt}, deduct '
              f'{amount(base["other_equity_claims"])} of other claims and add {amount(base["nonoperating_assets"])} '
              f'of separate assets. Equity of {amount(base["equity_value"])} divided by '
              f'{ms.fixed(base["diluted_shares"], 0, commas=True)} model shares gives '
              f'{share(base["per_share_value"])} a share {sources}.']
    listed = _listed_investment_note(plan.get('nonoperating_assets_bridge') or {}, base,
                                     (dates.get('net_debt') or {}).get('instant'), style)
    if listed:
        lines += ['', listed]
    return lines


def _monitoring(result, style, sources):
    from . import strategy_effects
    from .pipeline import _case_words, _threshold_text
    tests = list(result.get('monitoring') or [])
    # Keep the observation's dates when a threshold refers back to its comparison
    # periods. Only the display copy changes, never the stored valuation trace.
    effects = []
    for effect in result.get('strategy_effects') or []:
        if effect['status'] == 'measured':
            test = next((t for t in tests if t['name'] == 'strategy_' + effect['method']
                         and all(t.get(k) == effect[k] for k in ('counterfactual', 'review_by', 'threshold'))), None)
            if test:
                tests.remove(test)
                year = r'(?<!\d)(?:19|20)\d{2}\b'
                if re.search(year, test['observation']) and not re.search(year, effect['threshold']):
                    context = test['observation'].strip().rstrip('.')
                    effect = dict(effect, threshold=context + '. ' + effect['threshold'])
        effects.append(effect)
    lines = strategy_effects.lines({'strategy_effects': effects}, style)
    if lines and not tests:
        if result.get('monitoring'):
            lines += ['', 'The review dates and thresholds are analyst judgments.']
        return lines
    if lines:
        lines.append('')
    lines += ['## What would change the conclusion', '']
    if not tests:
        return lines + ['No dated operating test was supplied. The timing of a revision remains unresolved.']
    tests.sort(key=lambda t: abs(t['value_change']['dollar_delta']), reverse=True)
    # Cover both directions when supplied, and favor the most consequential operating test.
    tests.sort(key=lambda t: 'counterfactual' not in t)
    selected = []
    for direction in (1, -1):
        case = next((t for t in tests if t['value_change']['dollar_delta'] * direction > 0), None)
        if case:
            selected.append(case)
    selected.extend(t for t in tests if t not in selected)
    for test in sorted(selected[:3], key=lambda t: t['review_by']):
        name = test.get('counterfactual') or test['calibration_comparison']
        change = _case_words(result, name, sources)
        if len(change) > 155:
            change = test['name'].replace('_', ' ')
        lines += [f'- **{test["review_by"]}** · {_threshold_text(test, style)}. '
                  f'{change}. The conditional value is '
                  f'{style.per_share(test["conditional_per_share_value"])} a share '
                  f'({style.per_share(test["value_change"]["dollar_delta"], signed=True)} versus base).']
    lines += ['', 'The review dates and thresholds are analyst judgments. Each test changes its own assumptions. '
              'The effects can overlap.']
    return lines


def report_opening(body):
    """Preserve the author's argument verbatim. Never export orphan exhibit pointers.

    The report ledger holds the dossier references. Only the opening paragraph
    of each designated section is meant to stand alone in the companion memo.
    """
    sections = {'business', 'industry', 'advantage', 'management', 'key_variable', 'forecast', 'year'}
    seen, paragraphs = set(), []
    selected = False
    for section, kind, text in quality.report_paragraphs(body):
        if kind == 'heading':
            tag = re.search(r'\{#([a-z_]+)\}\s*$', text)
            selected = bool(tag and tag[1] in sections)
        if kind != 'p' or (section != 'Opening' and not selected):
            continue
        selected = False
        plain = quality.strip_citations(text).replace('**', '').strip()
        if plain.casefold().rstrip(':') == 'key takeaways':
            continue
        if not plain or plain in seen or re.search(r'\b(?:exhibits?|table|figure)\s+(?:\d|\{)|\[\[|[{}]', plain, re.I):
            continue
        paragraphs.append(plain)
        seen.add(plain)
    return '\n\n'.join(paragraphs)


def render(ticker, plan, result, sources, opening, *, historical=False):
    """Return the complete memo, including a traceable, restricted source list."""
    from .pipeline import _cited_ids, _label_unverified, _source_title
    style = ms.Style(result['currency'])
    date = result.get('effective_valuation_date') or result.get('valuation_date') or 'undated'
    price, cases = result.get('market_price'), result['scenarios']
    quote = ((plan.get('input_dates') or {}).get('market_price') or {}).get('observed_at')
    lines = [f'# {ticker} · Investment memo', '']
    if historical:
        lines += ['**Historical example. On hold for independent review.** Recalculated from saved public inputs. The argument was edited separately. '
                  'The evidence and quote retain their original dates.', '']
        from .forecast_binding import _steady_state
        applied, rate, neutral = _steady_state(cases['base'])
        path = 'a changing discount rate' if 'initial_rate' in cases['base'] else 'a flat discount rate'
        weights = '/'.join(f"{cases[k]['probability']:.0%}" for k in ('bear','base','bull'))
        contrast = (f" At its {rate:.2%} cost of capital, the same business would be worth "
                    f"{style.price(neutral)} per share." if neutral is not None and abs(applied-rate) > 1e-8 else '')
        lines += [f"This edition uses {path} and {weights} bear/base/bull weights. "
                  f"It assumes new capital earns {applied:.2%} after the forecast.{contrast} "
                  "Compare examples only after aligning these assumptions.", '']
    lines += [f'**Base value {style.per_share(cases["base"]["per_share_value"])} per share** on {date}. '
              f'Bear {style.per_share(cases["bear"]["per_share_value"])}, bull {style.per_share(cases["bull"]["per_share_value"])}. '
              f'Amounts in {result["currency"]}.']
    if price:
        lines.append(f'The quote was {style.price(price)} on {quote[:10] if quote else "an unrecorded date"} '
                     f'{_refs(result["source_refs"].get("market_price", []))}.')
    if result.get('valuation_date_notice'):
        lines += ['', result['valuation_date_notice']]
    if price:
        values = [cases[k]['per_share_value'] for k in ('bear', 'base', 'bull')]
        if price > max(values):
            lines += ['', '**The quote exceeds all three scenario values.**']
        elif price < min(values):
            lines += ['', '**All three scenario values exceed the quote.**']
        else:
            lines += ['', '**The quote falls within the range of scenario values.**']
    if opening:
        lines += ['', opening]
    lines += [''] + _outlook(plan, result, sources, style)
    if result.get('remaining_year'):
        lines += [''] + remaining_year(result)
    lines += [''] + _monitoring(result, style, sources)
    if price:
        lines += ['', '## What the price requires', ''] + _price(plan, result, style) + [''] + joint_test(result)
        rates = rate_test(result)
        if rates:
            lines += ['', rates]
        if result.get('durable_returns_test'):
            lines += [''] + durable_returns(result)
    else:
        lines += ['', 'No quote is available for a price comparison.']
    lines += [''] + _economics(plan, result, style)
    body = _label_unverified('\n'.join(lines), sources)
    ids = _cited_ids(body)
    citations = []
    for source in sources:
        if source.get('id') not in ids:
            continue
        title = _source_title(source, plan, result).replace('[', '(').replace(']', ')')
        url = source.get('url') or ''
        if url.startswith(('https://', 'http://')) and not re.search(r'[\s<>]', url):
            title = f'[{title}]({url.replace("(", "%28").replace(")", "%29")})'
        citations.append(f'- [{source["id"]}] {title}')
    missing = ids - {s.get('id') for s in sources}
    if missing:
        citations.append('Source records unavailable for ' + ', '.join(sorted(missing)) + '.')
    if not historical:
        citations.append('The accompanying report ledger maps the business analysis to the underlying filings.')
    return body + '\n\n## Sources\n\n' + '\n'.join(citations) + (
        '\n\nThe analysis uses [expectations investing](https://www.expectationsinvesting.com/), '
        '[competitive advantage periods](https://www.morganstanley.com/im/publication/insights/articles/article_theneglectedvaluedriver_ltr.pdf) '
        'and [discounted cash flow valuation](https://pages.stern.nyu.edu/~adamodar/pdfiles/eqnotes/valpacket1spr25.pdf).'
        '\n\n*AI-assisted research for education. Verify the evidence and assumptions. Not investment advice.*\n')
