"""Reprice the saved operating and shareholder paths without changing the thesis.

The valuation model owns forecast timing, capital structure and the quote. Only
the separate shareholder record can supply dividends, EPS and an equity hurdle.
"""
from __future__ import annotations

from datetime import date
import math
import re
from urllib.parse import urlsplit

from . import cash_record, growth_budget, inputs, memo_style, owner_evidence, owner_scenarios, report_eval, risk_review, valuation
from .owner_returns import owner_return

_INVALID = (ArithmeticError, AttributeError, IndexError, KeyError, TypeError, ValueError)


def _study(name, title, paragraphs):
    return dict(id='model-' + name, title=title, text='\n\n'.join(paragraphs))


def _cites(refs):
    return ' '.join(f'[{key}]' for key in sorted(set(refs), key=lambda k: int(k[1:])))


def _evidence(plan, result, sources):
    price, currency, quoted, valued, _ = owner_evidence._context(plan, result)
    timely, primary = risk_review._primary(sources, valued)
    refs = {k: [v] if isinstance(v,str) else v for k,v in plan['source_refs'].items()}
    anchor = (plan.get('valuation_timing') or {}).get('anchor_date')
    balance = (plan.get('net_debt_bridge') or {}).get('as_of')
    dated = (plan.get('input_dates') or {}).get('net_debt') or {}
    dates = [day for day in (anchor, balance, dated.get('instant')) if day is not None]
    if len(set(dates)) > 1:
        raise ValueError('The stub and dated net debt must use the same balance sheet')
    ticker = plan.get('ticker')
    issuers = [s for s in sources if s.get('kind') == 'sec_facts' and s['id'] in refs['revenue']]
    if ticker and any(inputs.snapshot_entity_conflict(ticker, [src]) for src in issuers):
        raise ValueError('Operating history belongs to another issuer')
    # A manual valuation may point to a dated market-data citation instead of
    # carrying the provider response. Always describe the price as a model input.
    quote = set()
    for source in sources:
        if source['id'] not in timely or source['id'] not in refs['market_price']:
            continue
        if source.get('kind') == 'market_snapshot':
            data = source['data']
            # Standalone research notebooks do not pass through initiation's
            # identity preflight. Restrict the check to cited issuer history.
            symbol = data.get('symbol')
            if ticker and symbol and inputs._class_symbol(ticker) != inputs._class_symbol(symbol):
                raise ValueError('The quote belongs to another security')
            if symbol and any(inputs.snapshot_entity_conflict(symbol, [src]) for src in issuers):
                raise ValueError('Quote and reported financials describe different issuers')
            if (data['currency'] != currency or not report_eval.finite(data['regularMarketPrice'])
                    or data['regularMarketPrice'] != price
                    or date.fromisoformat(data['quote_observed_at_utc'][:10]) != quoted):
                raise ValueError('The quote changed')
        elif source.get('source_tier') == 'market_data':
            url = urlsplit(source.get('url', ''))
            if url.scheme not in ('http', 'https') or not url.hostname:
                continue
        else:
            continue
        quote.add(source['id'])
    filings = set(refs['revenue']) & primary
    shares = set(refs['shares_outstanding']) & primary
    if not quote or not filings or not shares:
        raise ValueError('A dated quote and primary operating and share evidence are required')
    # Use a fresh replay for exhibits. A supplement cannot repair a stale parent.
    replay = valuation.evaluate(plan)
    for key in ('model', 'source_refs', 'scenarios', 'counterfactuals', 'monitoring', 'effective_valuation_date'):
        if not report_eval._matches(result.get(key), replay.get(key)):
            raise ValueError('Valuation differs from replay')
    if not report_eval._quote_day(plan, replay):
        raise ValueError('The quote postdates the effective DCF')
    return replay, timely, primary, _cites(quote), _cites(filings | shares | (set(refs['net_debt']) & primary))


def _price(plan, result, timely, quote, filings, style):
    base = result['scenarios']['base']
    p, value = result['market_price'], base['per_share_value']
    money, amount = style.price, style.amount
    quoted = plan['input_dates']['market_price']['observed_at'][:10]
    valued = result.get('effective_valuation_date') or result['valuation_date']
    needed = base['pv_terminal_value'] + (p - value) * base['diluted_shares']
    lines = [
        f"The model’s {money(p)} quote on {quoted} {quote} implies {amount(needed)} of present value "
        f"after year {len(base['cashflows'])} if forecast cash flows and the equity bridge hold. "
        f"The {valued} base DCF assigns {amount(base['pv_terminal_value'])} to those later years "
        f"and {amount(base['pv_forecast_fcff'])} to the forecast, or {money(value)} per diluted share "
        f"after debt, other claims and nonoperating assets. The starting accounts come from {filings}.",
    ]
    bridge_day = (plan.get('net_debt_bridge') or {}).get('as_of')
    if bridge_day and date.fromisoformat(bridge_day) < date.fromisoformat(valued):
        lines.append(f"Net debt is dated {bridge_day}. These tests hold it fixed and give no credit "
                     "for any later cash generation or debt repayment.")
    rows = ['| Forecast test | Base | At the quote |', '|---|---:|---:|']
    labels = {'revenue_growth': 'Compound sales growth', 'ebit_margin': 'Average operating margin'}
    for row in result['price_requirements']['rows']:
        key = row['input']
        if key in labels and row.get('needed_path') and row.get('house_path'):
            rows.append(f"| {labels[key]} | {row['house_path']['over_forecast']:.2%} "
                        f"| {row['needed_path']['over_forecast']:.2%} |")
    if len(rows) > 2:
        lines.extend(['Each test shifts one assumption by equal percentage points in every explicit year. '
                      'The averages include any modeled transition years. These are separate ways to match the price.',
                      '\n'.join(rows)])
    cases = result['scenarios']
    low = min(cases, key=lambda name: cases[name]['per_share_value'])
    high = max(cases, key=lambda name: cases[name]['per_share_value'])
    bottom, top = cases[low]['per_share_value'], cases[high]['per_share_value']
    if bottom == top:
        lines.append(f'All operating cases give {money(top)} per share.')
    else:
        verdict = ('Even the highest case falls short.' if top < p else
                   'Every case covers the quote.' if bottom >= p else 'The price falls inside that range.')
        lines.append(f"The operating cases span {money(bottom)} ({low}) to {money(top)} ({high}). {verdict}")
    implied=result.get('implied_return_at_price',{}).get('scenarios',{}).get('base',{})
    if (implied.get('status')=='solved' and implied.get('terminal_return_tracks_rate') and
            report_eval.finite(implied.get('terminal_reinvestment_at_implied_rate')) and
            0<=implied['terminal_reinvestment_at_implied_rate']<1 and
            implied['implied_return']>base['terminal_growth']):
        rate=implied['implied_return']
        burden=implied['terminal_reinvestment_at_implied_rate']
        free=base['terminal_nopat']*(1-burden)
        lines.append(f"Keeping the base operations and using one discount rate, the quote requires {rate:.2%}. "
                     f"If new projects earn that same rate in maturity, growth absorbs {burden:.2%} of profit. "
                     f"Only {amount(free)} remains in the first continuing year. "
                     "A different operating path changes the rate needed to justify the price.")
    elif (implied.get('status')=='solved' and implied.get('terminal_return_tracks_rate')
          and implied['implied_return']<=base['terminal_growth']):
        lines.append(f"The flat rate of {implied['implied_return']:.2%} that matches the price is at or below "
                     "the assumed growth rate. The model uses a no-growth equivalent at maturity. "
                     "It cannot finance that growth from profit at the implied rate.")
    # Publish the largest supported observation on each side. Keep analyst
    # thresholds on a single line without extra citations, markup or links.
    tests = {}
    for row in result.get('monitoring', []):
        refs = set([row['source_refs']] if isinstance(row['source_refs'],str) else row['source_refs']) & timely
        threshold = row['threshold'].strip().replace('<=', '≤').replace('>=', '≥').replace('<','less than ').replace('>','more than ')
        if (not refs or len(threshold) > 240 or not threshold.isprintable()
                or re.search(r'[<>|#\[\]`]|https?://', threshold, re.I)):
            continue
        delta = row['conditional_per_share_value'] - value
        if delta and abs(delta) > abs(tests.get(delta > 0, (0,))[0]):
            tests[delta > 0] = (delta, row['review_by'], threshold, refs)
    for delta, review, trigger, refs in tests.values():
        revised = value + delta
        effect = 'covers' if revised >= p else 'falls short of'
        lines.append(f"The {review} review tests “{trigger}” {_cites(refs)}. "
                     f"This signal alone would prompt review. The linked case gives {money(revised)} per share and {effect} the quote.")
    return _study('price-hurdle', 'The cash flows needed to justify the quote', lines)


def _fade(growth, ret, rate, years):
    return owner_scenarios.investment_fade(1., growth, ret, rate, years)['continuing_value']


def _duration(plan, result, growth, rate, historical, timely, filings, style):
    base = result['scenarios']['base']
    rows = base['cashflows']
    shares, profit = base['diluted_shares'], base['terminal_nopat']
    bridge = base['equity_value'] - base['enterprise_value']
    factor = rows[-1]['discount_factor']
    fixed = (base['pv_forecast_fcff'] + bridge) / shares
    money, amount = style.price, style.amount
    free = fixed + factor * profit / (rate - growth) / shares
    verdict = 'falls short of' if free < result['market_price'] else 'covers'
    lines = [
        f"At the model’s discount rates, sustaining {growth:.2%} growth after year {len(rows)} with zero net investment gives "
        f"{money(free)} per share. This limiting case {verdict} the quote. The base instead invests "
        f"{amount(base['terminal_reinvestment'])} out of {amount(profit)} of first continuing profit. "
        f"That spending funds the following year’s growth. Opening capital and shares use {filings}.",
    ]
    returns = []
    future = result.get('incremental_economics', {})
    forecast = future.get('incremental_return')
    if forecast and forecast >= growth:
        returns.append(forecast)
        lines.append(f"The final three explicit years add {amount(future['nopat_change'])} of annual after-tax "
                     f"operating profit on {amount(future['net_investment'])} of spending, implying {forecast:.2%}.")
    if historical is not None and historical >= growth:
        if historical not in returns:
            returns.append(historical)
        lines.append(f"The latest three-year change in operating income taxed at the forecast rate, divided by "
                     f"the same period’s change in invested capital, gives {historical:.2%} {filings}. "
                     "Margin changes and acquisition timing can distort this estimate.")
    if not returns:
        returns.append(base['terminal_roic_applied'])
    paths = [('Model', rate, fixed, factor)]
    # Re-discount actual cash flows rather than adding a rate sensitivity to a
    # duration premium. Transition funding itself depends on rates in short plans.
    if not base.get('steady_state_years'):
        initial = base.get('initial_rate', rate)
        alternatives = [('Flat', initial if initial != rate else rate + .01)]
        if initial == rate:
            lines.append("The flat-rate stress raises the discount rate by one percentage point in every year.")
        for case in result.get('beta_cross_checks', []):
            if case.get('name') == 'blume_adjusted_regression_beta' and case.get('status') == 'calculated':
                spec = next(item for item in plan['beta_cross_checks'] if item['name'] == case['name'])
                refs = set(spec['unlevered_beta'].get('source_refs', [])) & timely
                if refs and case['wacc'] >= growth + valuation.MIN_TERMINAL_SPREAD:
                    alternatives.append(('Beta', case['wacc']))
                    lines.append(f"The beta test holds the {case['wacc']:.2%} cost of capital from the adjusted "
                                 f"historical beta {_cites(refs)} flat throughout. This assumes the measured risk lasts.")
        for label, flat in alternatives:
            if not growth + valuation.MIN_TERMINAL_SPREAD <= flat < 1:
                continue
            pv = math.fsum(r['fcff'] * r.get('counted_fraction', 1) /
                           (1 + flat)**r.get('discount_time', r['year']) for r in rows)
            paths.append((label, flat, (pv + bridge) / shares,
                          (1 + flat)**-rows[-1].get('discount_time', len(rows))))
    table = ['| WACC | Start return | Reinvest | 0 years | 5 years | 10 years | 30 years | Forever |',
             '|---|---:|---:|---:|---:|---:|---:|---:|']
    best = None
    for label, cost, start, discount in paths:
        for ret in returns:
            multiples = [_fade(growth, ret, cost, years) for years in (0, 5, 10, 30)]
            multiples.append((1 - growth / ret) / (cost - growth))
            prices = [start + discount * profit * m / shares for m in multiples]
            if best is None or prices[-1] > best[0]:
                best = prices[-1], prices[0], cost, ret
            values = ' | '.join(map(money, prices))
            table.append(f'| {label} {cost:.2%} | {ret:.2%} | {growth / ret:.1%} | {values} |')
    lines += ['\n'.join(table),
              "Values are per share. The model row shows the final weighted average cost of capital (WACC). "
              "Over each finite period the return on new investment moves in equal steps to that cost. "
              "The first year retains growth divided by the starting return. Once the period ends, "
              "existing profit continues without expansion. Forever holds the starting return constant. "
              "All tests preserve earlier operating cash flows and the equity bridge."]
    lasting, at_cost, cost, ret = best
    price = result['market_price']
    if at_cost < price < lasting:
        years = valuation._advantage_duration(at_cost, lasting, cost, growth, price)['additional_years_at_price']
        lines.append(f"The highest perpetual value uses a {ret:.2%} return on new capital and a final WACC of {cost:.2%}. "
                     f"Even holding that return in full before an abrupt drop to cost requires {years:.1f} "
                     "extra years to match the quote. This gives a lower bound on duration.")
    elif at_cost < lasting < price:
        lines.append(f"Even the highest perpetual value, {money(lasting)}, leaves a gap of "
                     f"{money(price - lasting)} per share. Extending the advantage alone cannot close it.")
    return _study('duration', 'What a longer advantage buys at different costs of capital', lines)


def _resets(base, growth, rate, ret, filings, style, research=None):
    rows = base['cashflows']
    if (base.get('steady_state_years') or base.get('terminal_rnd_net_investment')
            or not math.isclose(base['terminal_nopat'], rows[-1]['nopat'])):
        return None
    rows_out = ['| Reset period | Profit change at end | Fixed spend | Extra capital | Fixed profit | 5-year fade | 10-year fade |',
                '|---|---:|---:|---:|---:|---:|---:|']
    shares, value = base['diluted_shares'], base['per_share_value']
    money = style.price
    for count in (6, 3):
        try:
            test = growth_budget.alternatives(rows, ret, count)
        except _INVALID:
            continue
        funded = preserved = 'Infeasible'
        fades = ['Infeasible'] * 2
        try:
            spending = growth_budget.ledger(base, test['fixed_spend'], research)
            funded = money(spending['per_share_value'])
            for i, years in enumerate((5, 10)):
                tail = spending['terminal_nopat'] * _fade(growth, ret, rate, years) * rows[-1]['discount_factor']
                fades[i] = money(spending['per_share_value'] + (tail - spending['pv_terminal_value']) / shares)
        except _INVALID:
            pass
        try:
            preserved = money(growth_budget.ledger(base, test['fixed_profit'], research)['per_share_value'])
        except _INVALID:
            pass
        rows_out.append(f"| Years {len(rows)-count+1}–{len(rows)} | {style.amount(test['profit_change'], True)} "
                        f"| {funded} | {style.amount(test['extra_capital'], True)} | {preserved} "
                        f"| {fades[0]} | {fades[1]} |")
    if len(rows_out) <= 2:
        return None
    return _study('reinvestment-reset', 'What if new capital earns its recent return sooner?', [
        f"Start at {money(value)} per share. Replace forecast returns with the three-year historical "
        f"estimate of {ret:.2%} {filings}. One or two three-year periods test timing. "
        "The first forecast year and any partial-year cash flow stay unchanged.",
        '\n'.join(rows_out),
        "Fixed spend applies that return to each year’s budget and carries the resulting profit change "
        "through the remaining forecast and continuing value. Fixed profit instead divides each forecast "
        "profit gain by the historical return and discounts the extra investment. Extra capital is the "
        "undiscounted total. Both preserve the original continuing assumptions.",
        f"The last two columns combine fixed spending with a new continuing value. Starting at {ret:.2%}, "
        f"new returns converge to {rate:.2%} over five or ten years while profit grows at {growth:.2%} "
        "after the first continuing year. Profit then stays level. These alternatives overlap."])


def _buyer(evidence, money):
    """Test the price paid at resale against cash earned after the sale."""
    owner = evidence['owner']
    k = owner['hurdle']
    if k <= 0:
        return []
    # A dimensionless stress anchored to the policy rate, not an assumption that
    # an unlevered operating return can be earned on new common equity.
    ret = 2 * k
    table = ['| Ten-year exit | P/E | Growth | Retain | P/E after fade | Seller IRR | Buffered entry |',
             '|---|---:|---:|---:|---:|---:|---:|']
    for name, test in evidence['repricing']['10'].items():
        if 'eps' not in test:
            continue
        pe = test['exit_pe']
        if pe < 1 / k:
            continue  # A shrinking operation would need an explicit release of capital.
        growth = (pe * k - 1) / (pe - 1 / ret)
        if not 0 <= growth < k:
            continue
        fade_pe = _fade(growth, ret, k, 10)
        seller = owner_return(owner['market_price'], evidence['computed']['10']['cases'][name]['dividends'],
                              test['eps'] * fade_pe, hurdle=k, margin_of_safety=owner['margin_of_safety'])
        table.append(f"| {name.title()} | {pe:.2f}× | {growth:.2%} | {growth/ret:.2%} | {fade_pe:.2f}× "
                     f"| {seller['irr']:.2%} | {money(seller['buffered_entry'])} |")
    if len(table) <= 2:
        return []
    return [
        f"**What the next buyer must earn.** For each ten-year sale at or above the flat-earnings "
        f"multiple of {1/k:.2f}×, assume first-year earnings hold steady. Test a return on new common "
        f"equity of {ret:.2%}, twice the buyer’s assumed {k:.2%} hurdle. This is an illustrative "
        "equity return independent of the operating DCF. A buyer receives the unretained share of earnings. "
        "Solve P/E = (1 − growth / return) / (hurdle − growth) for perpetual growth.",
        '\n'.join(table),
        "For the last three columns, let that return fade to the hurdle over ten years after sale. "
        "Invest for the same growth each year, then distribute level earnings. Reprice the seller’s "
        "exit with this multiple, holding dividends, EPS and all earlier repurchases fixed."]


def _resale(plan, result, owner, timely, primary, quote, style):
    evidence = owner_evidence.build_owner_evidence(plan, result, owner, source_ids=timely)
    if (not evidence['owner'] or any(not report_eval._matches(owner.get(k), v)
                                     for k, v in evidence['owner'].items())):
        return None
    refs = set()
    for passage in owner['path_basis'].values():
        support = primary.intersection(re.findall(r'\[(S\d+)\]', passage))
        if not support:
            return None
        refs.update(support)
    money, hurdle, margin = style.price, owner['hurdle'], owner['margin_of_safety']
    p = owner['market_price']
    lines = [f"The model uses {money(p)} per share {quote}. The competing investment is assumed to compound at {hurdle:.2%} "
             f"before tax. The buffered test discounts receipts at that hurdle and then reduces the "
             f"entry ceiling by {margin:.2%} once. The owner paths use {_cites(refs)}. "
             "Each sale target credits interim dividends compounded at the hurdle. Required multiples "
             "hold earnings per share fixed. A dash means the model gives a direct sale price."]
    table = ['| Years | Case | Sale | To match | With buffer | P/E to match | P/E with buffer |',
             '|---:|---|---:|---:|---:|---:|---:|']
    for horizon, mix in evidence['computed'].items():
        for name, row in mix['cases'].items():
            required = evidence['repricing'][horizon][name]['required_exit']
            buffered = owner_evidence._required(p / (1 - margin), row['dividends'], hurdle)
            eps = evidence['repricing'][horizon][name].get('eps')
            multiples = f"{required/eps:.2f}× | {buffered/eps:.2f}×" if eps else '— | —'
            table.append(f"| {horizon} | {name.title()} | {money(row['exit_price'])} | {money(required)} "
                         f"| {money(buffered)} | {multiples} |")
    lines.append('\n'.join(table))
    ten = evidence['computed']['10']
    outcome = ten['expected_cashflow_return']
    verdict = ('clears both tests' if outcome['buffered_entry'] >= p or report_eval.close(outcome['buffered_entry'], p)
               else 'clears only the raw hurdle' if outcome['entry_ceiling'] >= p or report_eval.close(outcome['entry_ceiling'], p)
               else 'falls short of both tests')
    lines.append(f"After ten years the weighted receipts with reinvested dividends give "
                 f"{money(outcome['reinvested_wealth'])} against {money(outcome['alternative_wealth'])} "
                 f"in the alternative. The weighted path {verdict}.")
    best = max(ten['cases'], key=lambda key: ten['cases'][key]['entry_ceiling'])
    low, high = (ten['cases'][key]['entry_ceiling'] for key in ('base', best))
    if low < p <= high:
        weight = owner_scenarios.required_weight(low, high, p)
        lines.append(f"A two-outcome mix of base and {best} would need {weight:.2%} in {best} to match "
                     "the raw hurdle. This is a break-even weight. The forecast weights stay unchanged.")
    lines.extend(_buyer(evidence, money))
    return _study('resale', 'What a buyer must pay to justify holding one share', lines)


def studies(plan, result, sources, *, owner=None, raw_facts=None, gaps=None):
    """Produce attachable chapters. Missing evidence withholds the dependent test."""
    try:
        replay, timely, primary, quote, filings = _evidence(plan, result, sources)
        style = memo_style.Style(replay['currency'])
        out = [_price(plan, replay, timely, quote, filings, style)]
        base = replay['scenarios']['base']
        spec = plan['scenarios']['base']
        growth = base.get('terminal_growth', spec.get('terminal_growth'))
        rate = base.get('terminal_rate', spec.get('wacc', replay.get('discount_rate_calculation', {}).get('applied_wacc')))
        matched = history = None
        try:
            if 'reinvestment_reference' in plan:
                matched = growth_budget.matched_history(plan, sources, raw_facts)
                history = matched[2][-1]['rate']
            else:
                history = cash_record.latest_return(plan, sources, raw_facts)
        except _INVALID:
            pass
        if (report_eval.finite(growth) and report_eval.finite(rate)
                and 0 < growth <= rate - valuation.MIN_TERMINAL_SPREAD):
            out.append(_duration(plan, replay, growth, rate, history, timely, filings, style))
            if history is not None and history >= growth:
                research = growth_budget.definitions_for(plan)['base'].get('rnd_share_path')
                reset = _resets(base, growth, rate, history, filings, style, research)
                if reset:
                    out.append(reset)
    except _INVALID:
        if gaps is not None:
            gaps.extend(['Withheld price hurdle. The quote, dated sources or model failed replay.',
                         'Withheld advantage duration. The inputs could not be reconciled.'])
            if owner:
                gaps.append('Withheld resale analysis. Resolve the model and quote first.')
        return []
    budget = None
    if 'reinvestment_reference' in plan:
        try:
            budget = growth_budget.study(plan, replay, matched, owner) if matched else None
        except _INVALID:
            budget = None
        if budget:
            out.append(budget)
        elif gaps is not None:
            gaps.append('Withheld growth budget. Check the matched capital history and full forecast years.')
    if raw_facts is not None and (matched or 'reinvestment_reference' not in plan):
        from . import operating_precedents
        try:
            sid = matched[0] if matched else growth_budget.matched_operations(plan, sources, raw_facts)[0]['id']
            comparison = operating_precedents.study(plan, replay, sources, raw_facts, sid, owner)
        except _INVALID:
            comparison = None
        if comparison:
            out.append(comparison)
        elif budget:
            budget['text'] += ('\n\nNo verified full-period comparison for sales growth and final margin. '
                               'The shorter capital comparisons cannot establish how often both targets held.')
    if gaps is not None and not any(row['id']=='model-duration' for row in out):
        gaps.append('Withheld advantage duration. The growth and rate spread do not support this test.')
    if owner:
        try:
            resale = _resale(plan, replay, owner, timely, primary, quote, style)
            if resale:
                out.append(resale)
        except _INVALID:
            resale = None
        if not resale and gaps is not None:
            gaps.append('Withheld resale analysis. Shareholder cash flows could not be reconciled.')
    return out
