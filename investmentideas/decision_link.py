"""Rebuild the economic decision separately from analyst payoff illustrations."""
import math
import re

from . import funding_scope, memo_style, owner_evidence, owner_repricing

SPEC = """
Initiations are experimental. Keep typed owner paths for comparison only. No typed price,
return or entry recommendation belongs in the prose. To support a separate decision provide
owner_model with mode fixed_shares or repurchase for a separate payout sensitivity,
governing_years 10 unless a shorter 5-year mandate is documented, excise (fraction),
exit_pe {"10":multiple}, buyer_growth, buyer_roe and basis (dated primary [S#] reference,
the numeric growth, ROE and hurdle percentages, economic evidence and duration).
Every basis must quote a measured earnings, sales, payout or capital observation of at least
30 characters verbatim inside double quotes immediately followed by [S#]. Explain growth and ROE
at the stated hurdle outside the quoted passage, including all three percentages.
The illustrative multiple equals (1-g/ROE)/(hurdle-g) with growth capped at DCF
long-run growth. Give historical_pe (ten annual multiples) or history_gap.
Use model-operating-precedents where available. Explain whether the same historical
period supports both targets, how competition could change the margin, and whether
the resale test survives. Never infer odds by counting overlapping periods.
Use model-growth-budget where available. Explain whether the strongest opposing
case can earn its implied incremental return. Distinguish profit from existing
assets from returns on new spending. Trace the bottleneck to volume, price,
cost or capital and say which reported result would resolve the disagreement.
The program derives net financing cost, resale values, timing, any annual funding
and distributions from the operating plan. Do not supply interest, extensions or entry prices.
"""

def _number(n, minimum=0):
    if type(n) not in (float, int) or not math.isfinite(n) or n < minimum:
        raise ValueError('Invalid owner assumption')
    return n


def timing(plan, result):
    """Shift each cash receipt by half its actual accrual period, including the continuing stream."""
    base = result['scenarios']['base']
    fallback = plan['scenarios']['base'].get('wacc') or (result.get('discount_rate_calculation') or {}).get('applied_wacc')
    rate = base.get('terminal_rate', fallback)
    explicit = math.fsum(r['pv_fcff']*(1+r.get('discount_rate', fallback))**
                         (r.get('counted_fraction', 1)/2) for r in base['cashflows'])
    terminal = base['pv_terminal_value'] * math.sqrt(1 + rate)
    return (explicit + terminal + base['equity_value'] - base['enterprise_value']) / base['diluted_shares']


def model_lines(plan, result, sources=()):
    base = result['scenarios']['base']
    money = memo_style.Style(plan['currency']).price
    returns = base.get('fixed_exit_return_at_market_price', {}).get('annual_return_solutions', [])
    diagnostic = (f"{returns[0]:.2%}" if len(returns)==1 else 'unresolved')
    lines = [owner_evidence.range_line(result),
             f"Year-end cash flows give {money(base['per_share_value'])} per share. "
             f"Midyear receipts give {money(timing(plan, result))}. The fixed-exit DCF return at the quote "
             f"is {diagnostic} after settling the opening claims. This assumes distribution of operating cash."]
    k = (base.get('terminal_rate') or plan['scenarios']['base'].get('wacc') or
         (result.get('discount_rate_calculation') or {}).get('applied_wacc'))
    g = base.get('terminal_growth', plan['scenarios']['base'].get('terminal_growth'))
    if 0 < g < min(k, .15):
        tail = base['terminal_nopat'] * (1-g/.15)/(k-g)
        from .forecast_binding import reprice_return
        value = reprice_return(base, .15, tail)
        if value is None:
            lines.append('The 15% return sensitivity has no reliable estimate.')
        else:
            lines.append(f"If new capital earns 15% indefinitely at unchanged growth and risk, "
                         f"value moves from {money(base['per_share_value'])} to {money(value)}. This is a sensitivity.")
    return lines + funding_scope.scope_lines(plan,result,sources)


def _return_comparisons(plan, result, owner):
    """Carry each long-run return assumption through the same owner calculation."""
    from copy import deepcopy
    from . import owner_cash, valuation
    material, _, _ = valuation.materialize(deepcopy(plan))
    actuals, scenarios, _ = valuation._validated(material)
    base = scenarios['base']
    rate = base.get('terminal_rate',base.get('wacc'))
    policies = [('At the cost of capital',dict(base,terminal_roic=rate,terminal_roic_follows_rate=True))]
    median = (plan.get('terminal_return_reference') or {}).get('median_return_on_capital')
    if type(median) in (int,float) and math.isfinite(median) and median > max(0,base['terminal_growth']):
        policies.append((f'Reported median held at {median:.2%}',
                         dict(base,terminal_roic=median,terminal_roic_follows_rate=False)))
    for row in (result.get('convention_panel') or {}).get('rows',[]):
        if row.get('name')=='competitive_advantage_period_industry_fade' and row.get('status')=='calculated':
            years = row['horizon_years']
            if len(base['growth_rates']) < years <= valuation.MAX_EXHIBIT_YEARS:
                policies.append((f'Industry fade over {years} years',valuation._extended_forecast(base,years)))
    comparisons = {}
    for label, spec in policies:
        try:
            case = valuation._project(actuals,spec)
            test = owner_cash.price(owner_cash.assumptions(plan,case),owner)
            comparisons[label] = dict(value=case['per_share_value'], horizons=test['horizons'],
                                      funding=test['funding'],interim=test['interim'])
        except (ValueError, ArithmeticError, KeyError, TypeError, IndexError):
            comparisons[label] = None
    return comparisons


def derive(plan, result, owner, model):
    """Two real holding periods, each marked to the remaining operating DCF."""
    from . import owner_cash
    years, mode = model['governing_years'], model['mode']
    if type(years) is not int or years not in (5,10) or mode not in ('fixed_shares','repurchase'):
        raise ValueError('Choose a holding period and a policy illustration')
    history = model.get('historical_pe')
    if history is None and (not isinstance(model.get('history_gap'), str) or
                            len(model['history_gap'].strip()) < 20):
        raise ValueError('Explain missing historical multiples')
    base = result['scenarios']['base']
    extension = _number(model.get('extension_growth',0))
    if extension>max(0.,base.get('terminal_growth',0),max(r['revenue_growth'] for r in base['cashflows'])):
        raise ValueError('Reconcile the extension with the forecast')
    if set(model['exit_pe'])!={'10'}:
        raise ValueError('Only the illustrative ten-year buyer has a multiple input')
    test = owner_repricing.justified_sale_pe(growth=model['buyer_growth'],return_on_equity=model['buyer_roe'],
            hurdle=owner['hurdle'],exit_pe=model['exit_pe']['10'],historical_pe=history)
    if not test['consistent']:
        # A hurdle sensitivity may leave an otherwise internally consistent
        # illustration anchored to a different, explicitly stated required return.
        growth, roe, pe = model['buyer_growth'], model['buyer_roe'], model['exit_pe']['10']
        prior = growth + (1-growth/roe)/pe
        rates = re.findall(r'(?i)(?:requires?|hurdle|discount rate)(?: of| is)? (\d+(?:\.\d+)?)%',model['basis'])
        if not any(math.isclose(float(rate)/100,prior,abs_tol=.00005) for rate in rates):
            raise ValueError('Reconcile proposed multiple with the buyer illustration')
        test = owner_repricing.justified_sale_pe(growth=growth,return_on_equity=roe,
                   hurdle=prior,exit_pe=pe,historical_pe=history)
        test['illustrative_hurdle'] = prior
    inputs = owner_cash.assumptions(plan,base)
    calc = owner_cash.price(inputs,owner)
    calc['return_comparisons'] = _return_comparisons(plan,result,owner)
    calc['financing_stresses'] = owner_cash.financing_stresses(plan,base,owner,inputs,calc)
    payouts = owner_evidence._dividends(owner['paths']['base'],'base')
    capacity = max((r['income']-r['investment'])/inputs['shares'] for r in inputs['periods'])
    if max(payouts)>max(capacity,0.):
        raise ValueError('An illustrative payout exceeds even peak annual cash capacity')
    excise = _number(model['excise'])
    if excise>1:
        raise ValueError('Use a fractional repurchase tax')
    scenario = owner_cash.alternative(inputs,owner,payouts,mode,excise)
    disputes = {}
    for key,case in sorted(result.get('counterfactuals',{}).items()):
        try:
            alt = owner_cash.price(owner_cash.assumptions(plan,case),owner)
            disputes[key] = dict(horizons=alt['horizons'],funding=alt['funding'],interim=alt['interim'])
        except (KeyError,TypeError,IndexError,ValueError,ArithmeticError):
            disputes[key] = None
    return dict(calc,bridge=inputs['bridge'],sale_adjustment=inputs['adjustment'],
                buyer=test,policy_test=scenario,disputes=disputes,governing_years=years,
                governing=calc['horizons'][str(years)])


def _dispute_financing(calc, plan, result):
    """Use the same ten-year financing conditions in the decision and the review."""
    from . import balance_roll
    amount = memo_style.Style(plan['currency']).amount
    for key, alt in calc['disputes'].items():
        if alt is None:
            continue
        label = memo_style.dispute_name(key,result).capitalize()
        case = result['counterfactuals'][key]
        for reason in balance_roll.issues(plan,case):
            bridge = balance_roll.estimate(plan,case)
            # Report a shared stale balance once. Separate a dispute only
            # when it changes the opening cash roll or crosses a review limit.
            if (bridge['elapsed_cash'] == calc['bridge']['elapsed_cash']
                    and reason in balance_roll.issues(plan,result['scenarios']['base'])):
                continue
            if bridge['incremental_debt']:
                impact = f"requires {amount(bridge['incremental_debt'])} of extra debt"
            else:
                impact = f"implies {amount(bridge['elapsed_cash'])} of net cash flow"
            yield 'opening balance/'+key, f"{label} {impact} before purchase. {reason}"
        if alt['funding']>0:
            yield 'financing/'+key, (
                f"{label} requires {amount(alt['funding'])} in new equity over ten years at the quote. "
                "Verify issue terms and dilution before relying on the resale return.")
        if alt['interim']>.01:
            yield 'interim funding/'+key, (
                f"{label} needs temporary financing of up to {amount(alt['interim'])} over ten years. "
                "Verify availability and covenants. The return excludes the cost of this facility.")


def issues(plan, result, record, sources=()):
    """Flag material policy disagreements. The frozen operating plan sets the amounts."""
    from . import balance_roll
    case = result['scenarios']['base']
    for reason in balance_roll.issues(plan,case):
        yield 'opening balance',reason
    calc = record.get('economic_link')
    if not calc:
        return
    from . import resale_review
    comparison = resale_review.review(plan,result,record,sources)
    if not comparison:
        yield 'resale evidence', 'Reconcile the year of reported operating profit, its source and date before relying on resale multiples.'
    if comparison:
        completed = {row['years'] for row in comparison['rows']}
        for n in (5, 10):
            if n not in completed:
                yield f'resale reconciliation/{n}', (
                    f'The {n}-year comparison is unavailable. Reconcile the sale, earnings, '
                    'share count and financing needs before relying on that horizon.')
    for row in resale_review.switches(comparison):
        yield 'resale dependence', (resale_review.warning(row) +
                                    ' Explain the change using reinvestment returns, risk and comparable prices.')
    if calc['bridge']['investments'] > 0:
        yield 'investment income', ('Confirm distributions from separate investments and exclude income '
                                    'already counted in operations. The cash yield is an assumption.')
    if calc['funding']>0 or calc['policy_test']['funding']>0:
        yield 'financing','Verify the timing and terms of external equity or a distribution cut before relying on either path.'
    if calc['interim']>.01 or calc['policy_test']['interim']>.01:
        yield 'interim funding','Verify temporary liquidity, its cost and covenants before netting later receipts against earlier deficits.'
    yield from _dispute_financing(calc,plan,result)
    if any(d is None for d in calc['disputes'].values()):
        yield 'dispute','Resolve the missing resale test for an operating dispute.'
    if calc['governing_years']!=10:
        yield 'horizon','Document the shorter holding mandate before using a five-year price.'
    base = min(case['per_share_value'],calc['bridge']['per_share_value'])
    if any(r['ceiling']>base+.005 for r in calc['horizons'].values()):
        yield 'entry vs value','At least one hurdle price exceeds DCF equity per share. Reconcile the return requirements and cash dates.'
    model = record['owner_model']
    basis = model['basis']
    numbers = [float(n)/100 for n in re.findall(r'(\d+(?:\.\d+)?)\s*(?:%|percent\b)',basis,re.I)]
    if any(not any(math.isclose(n,x,abs_tol=.00005) for n in numbers)
           for x in (model['buyer_growth'],model['buyer_roe'],record['owner']['hurdle'])):
        yield 'buyer basis','Reconcile the growth, incremental return and hurdle in the illustrative buyer explanation.'
    interest = calc['bridge']['interest']
    typed = model.get('after_tax_interest')
    if typed is not None or 'entry_after_tax_interest' in model:
        if (not isinstance(typed,list) or len(typed)!=10 or any(type(n) not in (int,float)
                or not math.isclose(n,interest,rel_tol=.01,abs_tol=.01)
                for n in [model.get('entry_after_tax_interest'), *typed])):
            yield 'interest','Remove the superseded interest schedule or reconcile it to net carrying cost within 1%.'


def _sourced(text, primary):
    return (isinstance(text,str) and text.isprintable() and len(text.strip())>=40
            and set(re.findall(r'\[(S\d+)\]',text)) & primary and not re.search(r'[|<>#]',text))


def _asserted(text):
    """Keep typed recommendations out of the opening even when the table reconciles."""
    from .report_eval import reviewer_id
    if entry_claim(text):
        return True
    text = reviewer_id(re.sub(r'[*_~' + chr(96) + r']|\[S\d+\]', '',text))
    text = re.sub(r'\breturns? on (?:new |incremental |invested )?(?:capital|equity|assets)\b', 'profitability', text)
    text = re.sub(r'\b(?:eps|journal|accounting|ledger|bookkeeping) entry of\b', 'observation of', text)
    action = r'\b(?:fair value|per annum|yield|accumulate|purchase price|price target|entry|annual(?:ized|ised)? returns?|return|irr|buy|sell|reopen|purchase|worth|upside|downside|cagr|a year|per year|annually)\b'
    amount = r'[$€£¥₹]\s*\d|\b(?:usd|eur|gbp|cad|jpy|inr)\s*\d|\d\s*%|\d+\s*(?:dollars?|percent)\b'
    return bool(re.search(action,text) and (re.search(amount,text) or re.search(r'\b(?:below|above|at|under)\s+\d',text)))



def entry_claim(body):
    """Screen the assembled manuscript, including appendices and supplied studies.

    Allow reported broker targets, acquisition prices and historical transactions.
    A reviewer still needs to assess indirect recommendations and attribution.
    """
    from .report_eval import reviewer_id
    if owner_evidence.hold_prices(body) != body:
        return True
    text = re.sub(r'\[([^\]]+)\]\(https?://[^)]+\)', r'\1', body)
    text = re.sub(r'[*_~' + chr(96) + r']|\[S\d+\]', '', text)
    # A symbol or issuer may appear between the action and its preposition.
    # Keep a standalone AT / BELOW intact even if the entire line is uppercase.
    text = re.sub(r'\b((?i:buy|sell|accumulate|purchase|reopen|revisit|review|reconsider|enter|add)) '
                  r'\$?[A-Z]{1,8}(?:\.[A-Z])?(?= (?i:(?:only )?(?:at|below|under|above|near|around|up to))\b)',
                  r'\1 shares', text)
    text = reviewer_id(text)
    # A reported EPS entry is an observation in a document. Keep checking
    # the rest of the sentence for a separate trading instruction.
    text = re.sub(r'\b(?:eps|journal|accounting|ledger|bookkeeping) entry of\b', 'observation of', text)
    amount = r'(?:(?:us|ca|au)?[$€£¥₹]|(?:usd|eur|gbp|cad|jpy|inr))?\s*\d'
    label = (r'(?:buffered (?:price|entry)|entry(?: (?:level|point|ceiling|price|threshold|trigger))?'
             r'|(?:buy|purchase|reopen|hurdle|reconsideration|review) (?:price|ceiling|level|threshold|trigger))')
    instruction = (r'(?:buy|sell|accumulate|purchase|enter|reopen|reconsider|revisit|review|add(?: to (?:the |our )?position)?)'
                   r'(?: (?:the stock|(?:the )?shares|it|research|the price|the case))?(?: only)? (?:at(?: or below)?|below|under|above|near|around|up to'
                   r'|(?:if|when) (?:the )?(?:stock|shares?|price|quote) (?:falls? to|reaches|drops? to|hits?|is below))')
    return bool(re.search(r'\b(?:' + label + r'|'+instruction+r')\b'
                          r'(?: (?:is|of|to|at|would be|comes to|falls to|rises to|below|under|near|around))?'
                          r'\s*[:=<>≤≥–—-]?\s*' + amount, text))


def _matches(revised, calc):
    if set(revised.get('eps',{})) != {'5','10'}:
        return False
    for h,row in calc['horizons'].items():
        eps, pe, price = (_number(revised[k][h]) for k in ('eps','exit_pe','exit_price'))
        if (not math.isclose(price,eps*pe,abs_tol=.005) or not math.isclose(row['eps'],eps,abs_tol=.00001)
                or not math.isclose(pe,row['pe'],abs_tol=1e-6) or not math.isclose(row['sale'],price,abs_tol=.005)):
            return False
    return all(type(x) in (float,int) for x in revised['dividends']) and revised['dividends']==[r['dividend'] for r in calc['years']]


def render(plan, result, record, primary, sources=()):
    """Only computed amounts can populate the opening table. Leave unresolved inputs in evidence."""
    from . import balance_roll, forecast_binding
    lines = forecast_binding.lines(plan,result,sources)+model_lines(plan,result,sources)
    lines.extend(balance_roll.lines(plan,result['scenarios']['base']))
    hold = 'Owner return and entry price withheld pending a reconciliation to operating cash and shares.'
    model, owner = record.get('owner_model'),record.get('owner')
    try:
        basis = model['basis']
        def supported(text):
            return _sourced(text,primary) and not _asserted(text)
        if not supported(basis):
            raise ValueError('Provide a sourced reconciliation of the sale assumption')
        calc = derive(plan,result,owner,model)
        terminal_growth = result['scenarios']['base'].get('terminal_growth',
                                    plan['scenarios']['base'].get('terminal_growth'))
        test = calc['buyer']
        if test['growth']<0 or test['growth']>terminal_growth:
            raise ValueError('Show faster perpetual growth in a separate scenario')
        if not test['consistent'] and not supported(model.get('transition_bridge')):
            raise ValueError('Explain the transition between final and continuing growth')
        if _asserted(model.get('history_gap','')):
            raise ValueError('Keep unverified recommendations out of the opening')
        if 'decision_path' in record and not _matches(record['decision_path'],calc):
            raise ValueError('The proposed revision disagrees with derived earnings, payouts or sale')
    except (ValueError,KeyError,TypeError,IndexError,AttributeError,ArithmeticError):
        return '\n\n'.join(lines+[hold]), None
    money = memo_style.Style(owner['currency']).price
    years = calc['governing_years']
    bridge = calc['bridge']
    status = 'Conditional on new equity. ' if calc['funding'] else ''
    lines += [f"**Resale tests.** {status}The {years}-year test uses a {owner['hurdle']:.2%} hurdle "
              f"and a {owner['margin_of_safety']:.0%} safety discount. Both sales share the DCF’s assumptions about "
              "future growth, reinvestment and risk.",
              "An owner receives residual cash after investment and net interest, including assumed investment income. At each anniversary "
              "a buyer pays the present value of the remaining business plus net assets, after claims. "
              "The last column holds the opening earnings multiple constant on the same share path."
              + (f" That multiple is {calc['opening_pe']:.1f}×." if calc['opening_pe'] else '')]
    grid=['| Base operations | EPS | Sale | Resale IRR | Hurdle price | Entry | P/E held |',
          '|---|---:|---:|---:|---:|---:|---:|']
    def percent(value):
        return f'{value:.2%}' if value is not None else 'n.m.'
    for h,row in calc['horizons'].items():
        pe = f"{row['pe']:.2f}×" if row['pe'] else 'n.m.'
        grid.append(f"| {h} years at {pe} | {money(row['eps'])} | {money(row['sale'])} | "
                    f"{row['irr']:.2%} | {money(row['ceiling'])} | {money(row['entry'])} | {percent(row['held_irr'])} |")
    lines.append('\n'.join(grid))
    if calc['return_comparisons']:
        grid=[f'| Return on new capital · {years} years | DCF value | Resale IRR | Entry |',
              '|---|---:|---:|---:|']
        for label, scenario in calc['return_comparisons'].items():
            if scenario is None:
                grid.append(f"| {label} | Unavailable | Unresolved | Withheld |")
                continue
            row = scenario['horizons'][str(years)]
            caution = ' (financing required)' if scenario['funding'] or scenario['interim'] else ''
            grid.append(f"| {label}{caution} | {money(scenario['value'])} | {row['irr']:.2%} | {money(row['entry'])} |")
        lines.append('\n'.join(grid))
        lines.append('These tests change one assumption at a time. A return earned on existing assets '
                     'may be unavailable on new investment. Industry history cannot establish how long this firm will earn excess returns.')
    if calc['disputes']:
        grid=[f'| Dispute at {years} years | Resale IRR | Entry |', '|---|---:|---:|']
        for key, alt in calc['disputes'].items():
            label = memo_style.dispute_name(key,result).capitalize()
            if alt:
                row = alt['horizons'][str(years)]
                grid.append(f"| {label} | {row['irr']:.2%} | {money(row['entry'])} |")
            else:
                grid.append(f'| {label} | Unresolved | Withheld |')
        lines.append('\n'.join(grid))
        financing = [note for _,note in _dispute_financing(calc,plan,result)]
        if financing:
            lines.extend(['**Dispute financing.**', '\n'.join('- '+note for note in financing)])
    scenario = calc['policy_test']
    amounts = memo_style.Style(owner['currency']).amount
    if max(calc['interim'],scenario['interim'])>.01:
        lines.append(f"**Interim liquidity.** Before the next fiscal year’s cash arrives, the largest temporary gap "
                     f"is {amounts(calc['interim'])} under full distribution and {amounts(scenario['interim'])} under "
                     "the analyst policy. The tests exclude the cost of that temporary facility pending terms.")
    if calc['funding'] or scenario['funding']:
        lines.append(f"**Funding review.** At the quote the business needs {amounts(calc['funding'])} in new equity. "
                     f"The analyst’s payout policy needs {amounts(scenario['funding'])}. Each shortfall dilutes existing "
                     "holders at that year’s pre-issue equity value per share. Opening reserves stay invested. "
                     "Funding terms remain unverified.")
    lines.extend(_financing_stress_lines(calc))
    return '\n\n'.join(lines), calc


def _financing_stress_lines(calc):
    years = calc['governing_years']
    for key, stress in calc['financing_stresses'].items():
        shift = ('Capping future issues at the lowest of the opening quote, trial price, opening model value '
                 'and pre-issue value' if key=='capped_issue' else
                 'Receiving no income on separate investments')
        if stress is None:
            yield f"{shift} leaves no supported financing path."
            continue
        row = stress['horizons'][str(years)]
        original = calc['governing']['irr']
        if row['irr'] == original:
            text = f"{shift} leaves the {years}-year resale return unchanged at {original:.2%}."
        else:
            text = f"{shift} changes the {years}-year resale return from {original:.2%} to {row['irr']:.2%}."
        if row['ceiling'] is None:
            text += f" The {years}-year test has no supported hurdle price."
        yield text


def payout_comparison(plan,result,history,record):
    """A historically anchored allocation, with no credit for debt-funded distributions."""
    from . import owner_cash
    try:
        anchor = plan['input_dates']['revenue']['end_date']
        div, buy = (history[k] for k in ('dividends','repurchases'))
        last, = [int(y) for y,end in div['dates'].items() if end==anchor]
        years = [str(last-i) for i in (2,1,0)]
        for y in years:
            if (div['dates'][y]!=buy['dates'][y] or
                    any(r['unit']!=plan['currency'] or y in r['basis_breaks']
                        or r['origin']!='report-inputs/history.json' for r in (div,buy)) or
                    not div['filings'][y]['dividends'] or not buy['filings'][y]['repurchases']):
                return None
        paid, spent = (math.fsum(_number(series['values'][y]) for y in years)
                       for series in (div,buy))
        fraction = spent/(spent+paid)
        inputs = owner_cash.assumptions(plan,result['scenarios']['base'])
        test = owner_cash.price(inputs,record['owner'],mode='repurchase',excise=0.,repurchase_share=fraction)
        return dict(horizons=test['horizons'],share=fraction,dividends=paid,buybacks=spent,
                    years=years,sources=sorted(set(div['sources']+buy['sources'])))
    except (KeyError,IndexError,TypeError,ValueError,ArithmeticError,AttributeError):
        return None


def appendix(plan,record):
    link = record['economic_link']
    model = record['owner_model']
    bridge = link['bridge']
    money = memo_style.Style(plan['currency']).price
    lines = ['### How cash reaches one share',
             f"Years end on anniversaries of {plan['valuation_date']}. The first year includes "
             f"{1-bridge['stub']:.1%} of the first fiscal year. Cash accrues evenly. The same fraction "
             "of the final fiscal year remains with the next buyer.",
             f"Annual net interest after tax is {bridge['interest']:,.0f}. The annual rate on debt is "
             f"{bridge['debt_rate']:.2%} and the selected cash earns {bridge['cash_rate']:.2%}. "
             f"Cash and investments less debt and other claims add {link['sale_adjustment']:+,.0f} to enterprise "
             "value at sale."]
    if bridge['investments']:
        lines.append(f"Separate investments of {bridge['investments']:,.0f} earn an assumed "
                     f"{bridge['investment_rate']:.2%} after tax, or {bridge['investment_income']:,.0f} annually. "
                     "Actual distributions may differ. The zero-income test shows the effect.")
    historical = record.get('payout_comparison')
    if historical:
        h = str(link['governing_years'])
        r = historical['horizons'][h]
        amount = memo_style.Style(plan['currency']).amount
        refs = ' '.join('['+sid+']' for sid in historical['sources'])
        lines.append(f"**Reported capital allocation.** In fiscal {historical['years'][0]}–{historical['years'][-1]}, "
                     f"gross repurchases took {historical['share']:.1%} of total payouts "
                     f"({amount(historical['buybacks'])} of buybacks and {amount(historical['dividends'])} of "
                     f"dividends) {refs}. Splitting each year’s available cash that way before excise tax "
                     f"gives {r['irr']:.2%} a year over {h} years and a buffered price of {money(r['entry'])}. "
                     "The opening premium or discount to model value falls evenly over ten years. Gross "
                     "purchases can offset employee issuance. They do not measure net share retirement.")
    else:
        lines.append('A comparable three-year payout mix could not be established from the dated filings.')
    stress = link['policy_test']
    mode = ('Residual cash buys shares at the resale price. The opening premium or discount to model '
            'value falls in equal steps to zero over ten years.' if model['mode']=='repurchase'
            else 'Any cash left after the stated dividends stays on the balance sheet and earns zero.')
    lines.append('**Payout sensitivity.** '+mode+' The analyst dividend path applies only here.')
    for h in ('5','10'):
        if h in stress['horizons']:
            r = stress['horizons'][h]
            lines.append(f"At {h} years, a sale at {money(r['sale'])} gives {r['irr']:.2%} a year. "
                         f"The buffered price is {money(r['entry'])}.")
    if not stress['horizons']:
        lines.append('The payout sensitivity has no supported positive hurdle solution.')
    test = link['buyer']
    lines.append(f"**Separate buyer illustration.** At {test['growth']:.2%} growth and "
                 f"{test['return_on_equity']:.2%} returns on new equity, the proposed multiple is "
                 f"{test['justified_pe']:.2f}×. This hypothesis has no weight in the resale tests.")
    lines.append('**Evidence for the buyer illustration.** '+record['owner_model']['basis'])
    if 'illustrative_hurdle' in test:
        lines.append(f"The illustration assumes a {test['illustrative_hurdle']:.2%} buyer hurdle. "
                     "The resale calculation uses the separately specified owner hurdle.")
    if test['historical_range']:
        lo,hi = test['historical_range']
        lines.append(f"The historical P/E observations span {lo:g}× to {hi:g}×.")
    else:
        lines.append('Historical multiples unavailable. '+' '.join(model['history_gap'].split()))
    return lines


def illustration(owner, result):
    """Show the largest annual payout against unlevered FCFF on the same annual basis."""
    text = ['**Analyst illustrations only.** The following fixed receipts do not set a purchase price. '
            'Financing, changes in shares and timing can separate dividends from operating cash.']
    if owner:
        case = result['scenarios']['base']
        div = owner_evidence._dividends(owner['paths']['base'],'base')
        funds = [x['fcff']/case['diluted_shares'] for x in case['cashflows'] if x.get('counted_fraction',1)==1]
        if funds:
            text.append(f"Base dividends reach {max(div):,.2f} per share. Full-year operating cash after "
                        f"investment ranges from {min(funds):,.2f} to {max(funds):,.2f} per current diluted share.")
    return '\n\n'.join(text)
