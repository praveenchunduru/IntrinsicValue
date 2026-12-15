"""A short memo from the same cash flows, evidence and argument as the report.

No provider calls. The review loop reads the exact note that goes to the reader.
The separately authored memo also carries the joint sales/margin test.
"""
from __future__ import annotations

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
    if burden is not None and burden > 1:
        warning = (f'At the price-implied rate of {_rate(implied)}, the base growth assumption requires '
                   f'reinvesting {_pct(burden)} of steady-state after-tax operating profit. '
                   'That would require outside funding indefinitely, which makes this explanation hard to sustain.')
    elif row.get('fragile'):
        warning = ('The price-implied rate is within two percentage points of perpetual growth. '
                   'A small change in either can move value sharply.')
    if warning_only:
        return warning
    text = (f'**Could the cost of capital explain the price?** With the base operating forecast, '
            f'a flat {_rate(equivalent)} discount rate reproduces base value. A flat {_rate(implied)} matches the quote. ')
    if row.get('terminal_return_tracks_rate'):
        text += 'In each test, new investment eventually earns the tested rate. '
    else:
        text += 'The terminal return on new capital stays fixed. '
    return text + 'These rates price the business. Shareholder returns remain uncertain.' + (' ' + warning if warning else '')


def _economics(plan, result, style):
    base = result['scenarios']['base']
    flows = base['cashflows']
    n = base.get('explicit_forecast_years', len(flows))
    amount, share = style.amount, style.per_share
    dates, refs = plan.get('input_dates') or {}, result['source_refs']
    annual = (dates.get('revenue') or {}).get('end_date', 'an unspecified date')
    lines = ['## How sales become cash', '',
             f'Reported sales for the year ended {annual} were {amount(plan["actuals"]["revenue"])} '
             f'{_refs(refs["revenue"])}. The forecast deducts net investment from after-tax operating profit '
             'to obtain free cash flow to the firm. The table shows full years.', '']
    rows = []
    for i in sorted({1, min(5, n), n}):
        f = flows[i-1]
        rows.append([str(i), amount(f['revenue']), _pct(f['ebit_margin']), amount(f['nopat']),
                     amount(f['net_reinvestment']), amount(f['fcff'])])
    lines += _table(['Year', 'Sales', 'EBIT margin', 'After-tax profit', 'Net investment', 'Free cash flow'], rows)
    if base.get('stub_years'):
        lines += ['', f'The valuation includes only {_pct(1 - base["stub_years"])} of first-year cash flow. '
                  'The debt balance stays at the reporting date.']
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
    return lines


def _monitoring(result, style, sources):
    from .pipeline import _case_words, _threshold_text
    lines = ['## What would change the conclusion', '']
    tests = sorted(result.get('monitoring') or [], key=lambda t: abs(t['value_change']['dollar_delta']), reverse=True)
    if not tests:
        return lines + ['No dated operating test was supplied. The timing of a revision remains unresolved.']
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
    """Keep the report's checked abstract and debate. Dossier references live in the report ledger."""
    return '\n\n'.join(text for section, kind, text, _ in quality.writer_units(body)
                       if section == 'Opening' and kind == 'p')


def render(ticker, plan, result, sources, opening, *, historical=False):
    """Return the complete memo, including a traceable, restricted source list."""
    from .pipeline import _cited_ids, _label_unverified, _source_title
    style = ms.Style(result['currency'])
    date = result.get('effective_valuation_date') or result.get('valuation_date') or 'undated'
    price, cases = result.get('market_price'), result['scenarios']
    quote = ((plan.get('input_dates') or {}).get('market_price') or {}).get('observed_at')
    lines = [f'# {ticker} · Investment memo', '']
    if historical:
        lines += ['**Historical example.** Recalculated from saved public inputs. No fresh research or independent '
                  'review was performed for this edition.', '']
    else:
        lines += ['The opening comes from the accompanying report. Its source ledger and exhibits document the argument.', '']
    lines += [f'**Base value {style.per_share(cases["base"]["per_share_value"])} per share** on {date}. '
              f'Bear {style.per_share(cases["bear"]["per_share_value"])}, bull {style.per_share(cases["bull"]["per_share_value"])}. '
              f'Amounts in {result["currency"]}.']
    if price:
        lines.append(f'The quote was {style.price(price)} on {quote[:10] if quote else "an unrecorded date"} '
                     f'{_refs(result["source_refs"].get("market_price", []))}.')
    if result.get('valuation_date_notice'):
        lines += ['', result['valuation_date_notice']]
    if opening:
        lines += ['', opening]
    if price:
        lines += ['', '## What the price requires', ''] + _price(plan, result, style) + [''] + joint_test(result)
        rates = rate_test(result)
        if rates:
            lines += ['', rates]
        if result.get('durable_returns_test'):
            lines += [''] + durable_returns(result)
    else:
        lines += ['', 'No quote is available for a price comparison.']
    lines += [''] + _economics(plan, result, style) + [''] + _monitoring(result, style, sources)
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
    return body + '\n\n## Sources\n\n' + '\n'.join(citations) + (
        '\n\nThe analysis uses [expectations investing](https://www.expectationsinvesting.com/), '
        '[competitive advantage periods](https://www.morganstanley.com/im/publication/insights/articles/article_theneglectedvaluedriver_ltr.pdf) '
        'and [discounted cash flow valuation](https://pages.stern.nyu.edu/~adamodar/pdfiles/eqnotes/valpacket1spr25.pdf).'
        '\n\n*AI-assisted research for education. Verify the evidence and assumptions. Not investment advice.*\n')
