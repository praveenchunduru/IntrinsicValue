"""A short decision page, derived from the same dated cash flows as the exhibits."""
from __future__ import annotations

import copy
import math

from . import balance_roll, growth_sources, memo_style, owner_cash, owner_evidence, resale_review, valuation
from .owner_returns import owner_return


def _meets(rate, hurdle):
    """Include mathematical equality despite the numerical IRR solver's last bits."""
    return rate>=hurdle or math.isclose(rate,hurdle,rel_tol=0,abs_tol=1e-12)


def _money(currency, value):
    symbol = memo_style.SYMBOLS.get(currency,currency+' ')
    return symbol+memo_style.fixed(value,0 if abs(value)>=10 else 2,commas=True)


def market_test(result):
    """Change one operating driver at a time. Never assert a unique market forecast."""
    tests = []
    for row in (result.get('price_requirements') or {}).get('rows',[]):
        if not isinstance(row,dict):
            continue
        key = row.get('input')
        if key not in ('revenue_growth','ebit_margin') or row.get('status')!='solved' or row.get('kind')!='shift':
            continue
        start, target = row.get('house_path') or {}, row.get('needed_path') or {}
        measure = 'average' if key=='ebit_margin' else 'compound_annual_growth'
        if (start.get('measure')!=measure or target.get('measure')!=measure or
                not start.get('years') or start.get('years')!=target.get('years')):
            continue
        forecast, required = start.get('over_forecast'), target.get('over_forecast')
        if not all(type(x) in (float,int) and math.isfinite(x) for x in (forecast,required)):
            continue
        if tests and start['years']!=tests[0]['years']:
            continue
        tests.append(dict(metric=key,years=start['years'],forecast=forecast,required=required))
    return tests


def forward_test(plan,result):
    """Leave the full first fiscal year (including actuals) intact and re-solve.

    A year with reported results or an elapsed stub is already partly known.
    Spread a parallel shift only over subsequent explicit years. A non-unique
    or infeasible solution does not support a headline.
    """
    normalized,_,_ = valuation.materialize(copy.deepcopy(plan))
    actuals,definitions,quote = valuation._validated(normalized)
    base = definitions['base']
    original = valuation._project(actuals,base)
    flows = original['cashflows']
    if (len(base['growth_rates'])<=1 or not flows[0]['revenue']>0 or quote!=result['market_price']
            or not math.isclose(original['per_share_value'],result['scenarios']['base']['per_share_value'])):
        return []
    trials = []
    years = len(flows)-1
    for key,field,low,high in (('revenue_growth','growth_rates',-.2,.3),('ebit_margin','ebit_margins',-.3,.45)):
        def project(shift):
            path = base[field][:1]+[v+shift for v in base[field][1:]]
            if min(path)<=-1 or (field=='ebit_margins' and max(path)>=1):
                raise ValueError('The shift is outside the operating model.')
            return valuation._project(actuals,dict(base,**{field:path}))
        def gap(x):
            return project(x)['per_share_value']-quote
        def measure(path):
            if field=='growth_rates':
                return (path[-1]['revenue']/path[0]['revenue'])**(1/years)-1
            return math.fsum(f['ebit_margin'] for f in path[1:])/years
        solutions = valuation._roots(gap,low,high,samples=64)
        if len(solutions)!=1 or not math.isclose(gap(solutions[0]),0,abs_tol=1e-6):
            continue
        matched = project(solutions[0])['cashflows']
        if matched[0]!=flows[0]:
            raise ValueError('The first fiscal year moved during the forward test.')
        trials.append(dict(metric=key,years=years,forecast=measure(flows),required=measure(matched),
                           shift=solutions[0],start_year=2))
    return trials


def exit_test(price, link, hurdle):
    """Solve the sale needed at the quote, with the very same distributions."""
    n = link['governing_years']
    paid = math.fsum(r['dividend']*(1+hurdle)**(n-i) for i,r in enumerate(link['years'][:n],1))
    required = max(0.,price*(1+hurdle)**n-paid)
    row = link['horizons'][str(n)]
    return dict(years=n, sale=row['sale'], required_sale=required, reinvested_distributions=paid,
                required_pe=required/row['eps'] if row['eps']>0 else None,
                hurdle=hurdle, irr=row['irr'], held=row['held_irr'])


def _market_text(tests):
    sentences = []
    for t in tests:
        if t['metric']=='revenue_growth':
            sentences.append(f"annual sales growth of {t['required']:.1%} (forecast {t['forecast']:.1%})")
        else:
            sentences.append(f"an average operating margin of {t['required']:.1%} (forecast {t['forecast']:.1%})")
    n = tests[0]['years']
    window = (f"Holding the first fiscal year fixed, the next {n} years would need "
              if tests[0].get('start_year')==2 else f"Over {n} years, the quote implies ")
    return "**What the price requires.** "+window+' or '.join(sentences)+'. Each test changes one input.'


def _strategy(result,link,check,currency):
    cases = [(r,link.get('disputes',{}).get(r.get('counterfactual'))) for r in result.get('strategy_effects') or []
             if isinstance(r,dict) and r.get('status')=='measured']
    lines, effects = [], []
    if cases:
        lines = ['### Which strategic tests could change the decision',
                 'Each result assumes the operating change specified in the test. The tests overlap.']
    for r,scenario in cases:
        name = r['method'].replace('_',' ').capitalize()
        refs = ' '.join(f'[{sid}]' for sid in r['source_refs'])
        heading = f"**{name} · {r['review_by']}.** {r['threshold'].rstrip('.')} {refs}."
        if not scenario or str(check['years']) not in scenario.get('horizons',{}):
            lines.append(heading+' The shareholder return is unresolved.')
            continue
        rate = scenario['horizons'][str(check['years'])]['irr']
        moves = (_meets(rate,check['hurdle'])) != (_meets(check['irr'],check['hurdle']))
        relation = 'clears' if _meets(rate,check['hurdle']) else 'falls short of'
        warning = ' This case requires financing.' if scenario['funding'] or scenario['interim'] else ''
        if r.get('year')==1 and result['scenarios']['base'].get('stub_years'):
            warning += (' This scenario already changes the partly elapsed first fiscal year. '
                        'The later observation tests the hypothesis. It cannot change reported results.')
        effects.append(dict(case=r['counterfactual'],method=r['method'],annual_return=rate,
                            change=rate-check['irr'],crosses_hurdle=moves))
        lines.append(heading+f" Value changes by {memo_style.fixed(r['delta'],2,signed=True)} {currency} per share. "
                     f"The {check['years']}-year return moves from {check['irr']:.2%} to {rate:.2%}. "
                     f"That {relation} the {check['hurdle']:.2%} hurdle.{warning}")
    message = ''
    if effects:
        upward = not _meets(check['irr'],check['hurdle'])
        extreme = (max if upward else min)(effects,key=lambda row:row['annual_return'])
        rate = extreme['annual_return']
        if extreme['crosses_hurdle']:
            message = (f"One operating change moves the return across the hurdle to {rate:.1%} a year. "
                       "The evidence section shows which assumption changes.")
        elif len(effects)==len(cases):
            if len(effects)==1:
                message = f"The alternative operating case yields {rate:.1%} a year."
            else:
                edge = 'highest' if upward else 'lowest'
                message = (f"Keeping the base resale rule, the {edge} return across the {len(effects)} "
                           f"strategic tests is {rate:.1%} a year.")
    return effects,lines,message


def _exit_text(check, currency):
    n, irr, hurdle = check['years'],check['irr'],check['hurdle']
    text = (f"**Owner return.** Paying out all surplus cash yields {irr:.1%} a year over {n} years. The sale price "
            "equals the discounted value of the cash flows after the sale.")
    if check['held'] is not None:
        text += f" At the opening multiple of first-year earnings, the return is {check['held']:.1%}."
    if check['required_sale']>0:
        required = _money(currency,check['required_sale'])
        if check['required_pe'] is not None:
            required += f" ({check['required_pe']:.1f}× earnings)"
        text += (f" To earn {hurdle:.1%}, a buyer must sell for {required}, "
                 f"compared with {_money(currency,check['sale'])} in the model.")
    else:
        text += f" Distributions alone cover the {hurdle:.1%} hurdle."
    return text


def _limit_text(limit, quote, currency, n):
    gap = quote-limit['value']
    price = _money(currency,limit['value'])
    if gap>=.005:
        ending = f" That still leaves {_money(currency,gap)} per share to explain."
    elif gap>0:
        ending = ' The gap falls below one cent per share.'
    else:
        ending = ' That would cover the quote. The cost of expansion matters to the decision.'
    return (f"**The cost of growth.** With the same profits and no net investment "
            f"after year {n}, value reaches {price}."+ending)


def buyback_timing(plan,base,record):
    """Vary when the initial premium disappears, at the quote only.

    Apply each mark once to the equity available at that anniversary. Passing
    the rolled value as the price argument disables the default linear premium
    in _path. The quote, distributions, excise and year-ten equity stay fixed.
    """
    model = record.get('owner_model') or {}
    if model.get('mode')!='repurchase':
        return None
    policy = record['economic_link']['policy_test']
    if policy['funding'] or policy['interim']:
        return None
    owner = record['owner']
    inputs = owner_cash.assumptions(plan,base)
    quoted = inputs['quote']
    value = inputs['bridge']['per_share_value']
    premium = quoted/value-1
    payouts = owner_evidence._dividends(owner['paths']['base'],'base')
    cases = {}
    for key,start,end in (('early',0,5),('even',0,10),('late',5,10)):
        periods = []
        for n,row in enumerate(inputs['periods'],1):
            weight = min(1.,max(0.,(end-n)/(end-start)))
            periods.append(dict(row,equity=row['equity']*(1+premium*weight)))
        path = owner_cash._path(dict(inputs,periods=periods),value,payout=payouts,
                                mode='repurchase',excise=model['excise'])
        if any(r['interim'] or r['funding'] for r in path) or not any(r['spend'] for r in path):
            return None
        sale = path[-1]['sale']
        irr = owner_return(quoted,payouts,sale,hurdle=owner['hurdle'],
                           margin_of_safety=owner['margin_of_safety'])['irr']
        cases[key] = dict(year_five=path[4]['sale'],closing=path[-1]['closing'],sale=sale,irr=irr)
    if not math.isclose(cases['even']['sale'],policy['years'][-1]['sale'],abs_tol=1e-8):
        raise ValueError('Reconcile the repurchase path to the capital allocation illustration.')
    return cases


def multiple_recovery(plan,result,record):
    """Buy shares on two paths to the same year-ten earnings multiple.

    At each mark market equity is earnings times P/E. This gives the exact
    modeled multiple on the post-buyback share count. No new funding is assumed.
    """
    model = record.get('owner_model') or {}
    if model.get('mode')!='repurchase':
        return []
    owner = record['owner']
    payouts = owner_evidence._dividends(owner['paths']['base'],'base')
    tests = []
    for name,case in result['scenarios'].items():
        try:
            inputs = owner_cash.assumptions(plan,case)
            periods = inputs['periods']
            if inputs['initial_income']<=0 or any(p['income']<=0 for p in periods):
                continue
            opening = inputs['quote']*inputs['shares']/inputs['initial_income']
            middle = periods[4]['equity']/periods[4]['income']
            row = dict(case=name,opening=opening,middle=middle)
            def trial(mid,price):
                # Only the first leg of the path changes at a new entry price.
                # Both forward anchors remain fixed in earnings multiples.
                start = opening*price/inputs['quote']
                marked = []
                for i,period in enumerate(periods,1):
                    pe = start+(mid-start)*i/5 if i<=5 else mid+(opening-mid)*(i-5)/5
                    marked.append(dict(period,equity=pe*period['income']))
                # The marks already include the premium. Disable the default fade.
                path = owner_cash._path(dict(inputs,periods=marked),inputs['bridge']['per_share_value'],
                                        payout=payouts,mode='repurchase',excise=model['excise'])
                if any(r['interim'] or r['funding'] for r in path) or not any(r['spend'] for r in path):
                    return None
                sale = path[-1]['sale']
                rate = owner_return(price,payouts,sale,hurdle=owner['hurdle'],
                                    margin_of_safety=owner['margin_of_safety'])['irr']
                return dict(irr=rate,sale=sale,shares=path[-1]['closing'])
            for key,mid in (('constant',opening),('recovery',middle)):
                market = trial(mid,inputs['quote'])
                if market is None:
                    break
                stress = trial(mid,inputs['quote']/(1-owner['margin_of_safety']))
                if stress is None:
                    break
                row[key] = dict(market,buffered_sale=stress['sale'],buffered_irr=stress['irr'],
                                covers_buffer=_meets(stress['irr'],owner['hurdle']))
            if 'recovery' in row:
                tests.append(row)
        except (ValueError,ArithmeticError):
            continue
    return tests


def _recovery_text(tests):
    table = ['| Operations | Opening and exit P/E | Year-five reset P/E | Constant P/E return | Reset and recovery return | Recovery clears safety test |',
             '|---|---:|---:|---:|---:|---:|']
    for row in tests:
        table.append(f"| {row['case'].capitalize()} | {row['opening']:.1f}× | {row['middle']:.1f}× | "
                     f"{row['constant']['irr']:.2%} | {row['recovery']['irr']:.2%} | "
                     f"{'Yes' if row['recovery']['covers_buffer'] else 'No'} ({row['recovery']['buffered_irr']:.2%}) |")
    return ['### What if the earnings multiple recovers',
            'Both paths end at the opening earnings multiple for that operating case. The first holds it constant. '
            'The second moves evenly to the DCF multiple in year five and back by year ten. '
            'Lower prices during the holding period let the company retire more shares. '
            'These annual returns assume the base dividend schedule and illustrative repurchase tax. '
            'For the last column we divide the quote by one minus the safety discount, reprice purchases '
            'to the same fifth and tenth year multiples, then compare that return with the hurdle. '
            'Only paths with positive earnings and no financing shortfall appear. A premium exit needs separate evidence.',
            '\n'.join(table)]


def _timing_text(cases, currency):
    style = memo_style.Style(currency)
    table = ['| Gap to model value closes | Fifth-year price | Final shares | Tenth-year price | Annual return |',
             '|---|---:|---:|---:|---:|']
    for k,label in (('early','Years 1–5'),('even','Years 1–10'),('late','Years 6–10')):
        r = cases[k]
        table.append(f"| {label} | {style.price(r['year_five'])} | {r['closing']:,.0f} | "
                     f"{style.price(r['sale'])} | {r['irr']:.2%} |")
    return ['### How repurchase timing changes one share',
            'These tests use the illustrative dividends and repurchase tax. The percentage premium or discount '
            'to model value closes evenly over the stated years. Cheaper purchases retire more shares for the same '
            'spending. Final company value stays fixed. These paths have no weight in the decision.',
            '\n'.join(table)]


def layers(plan, result, record, summary, *, comparable, sources=()):
    """Preserve the complete return, financing and operating exhibits for replay."""
    currency = result['currency']
    link = record.get('economic_link')
    base = result['scenarios']['base']
    quote = result['market_price']
    lead, appendix = [], []
    facts = {}
    parts = owner_evidence.hold_prices(summary).split('\n\n')
    if link:
        check = exit_test(quote,link,record['owner']['hurdle'])
        facts['sale'] = check
        lead.append(_exit_text(check,currency))
        if comparable:
            review = resale_review.review(plan,result,record,sources)
            facts['resale'] = review
            appendix.extend(resale_review.exhibit(review,currency))
            for row in resale_review.switches(review):
                lead.append(resale_review.warning(row))
        if balance_roll.issues(plan,base):
            lead.append('The starting cash and debt estimates need reconciliation. They could change both value and return.')
        if link['funding'] or link['interim']>.01:
            lead.append('These returns require outside financing. The timing and terms remain unverified.')
    if comparable:
        tests = market_test(result)
        if tests:
            facts['market'] = tests
        if base.get('stub_years') or result.get('remaining_year'):
            if tests:
                appendix.append('**Full-period sensitivity.** This shifts the entire first fiscal year, '
                                'including the portion already elapsed. '+_market_text(tests))
            tests = forward_test(plan,result)
            if tests:
                facts['forward'] = tests
            else:
                lead.append('Holding the first year fixed, the model found no unique sales or margin path to the quote.')
        if tests:
            lead.append(_market_text(tests))
    lead.append(owner_evidence.range_line(result))
    if link:
        try:
            limit = growth_sources.reprice(plan,base,record['owner'])
        except (ValueError,ArithmeticError,KeyError):
            limit = None
        if limit:
            facts['capital_free'] = limit
            n = len(base['cashflows'])
            if comparable and quote>base['per_share_value']:
                lead.append(_limit_text(limit,quote,currency,n))
            if limit['owner']:
                alt = limit['owner']['returns']
                warning = (' Financing terms remain open.' if limit['owner']['funding']
                           or limit['owner']['interim'] else '')
                appendix.append(f"Eliminating all net investment after year {n} while preserving profit growth "
                                f"gives {memo_style.Style(currency).price(limit['value'])} per share. "
                                f"The five- and ten-year resale returns become {alt['5']:.2%} and {alt['10']:.2%} "
                                f"a year. This is an upper bound on savings after year {n} with nonnegative "
                                f"investment, unchanged risk and the same growth path.{warning}")
    for part in parts:
        if part==owner_evidence.range_line(result):
            continue
        if part.startswith('| Base operations |') or (not link and part.startswith(('Year-end cash flows','Owner return'))):
            lead.append(part)
        else:
            appendix.append(part)
    if link:
        timing = buyback_timing(plan,base,record)
        if timing:
            facts['buyback_timing'] = timing
            appendix.extend(_timing_text(timing,currency))
        recovery = multiple_recovery(plan,result,record)
        if recovery:
            facts['multiple_recovery'] = recovery
            appendix.extend(_recovery_text(recovery))
            if check['years']==10 and not _meets(check['irr'],check['hurdle']):
                best = next((r for r in recovery if r['case']=='base' and _meets(r['recovery']['irr'],check['hurdle'])),
                            max(recovery,key=lambda r:r['recovery']['irr']))
                if _meets(best['recovery']['irr'],check['hurdle']):
                    lead.append(f"With {best['case']} operations, a different resale path earns {best['recovery']['irr']:.1%} a year if the company "
                                f"repurchases shares as the P/E moves to {best['middle']:.1f}× in year five and "
                                f"back to {best['opening']:.1f}× at sale. "
                                f"That path {'clears' if best['recovery']['covers_buffer'] else 'falls short of'} the safety test "
                                "after repricing buybacks.")
        effects, details, message = _strategy(result,link,check,currency)
        if effects:
            facts['strategy'] = effects
        appendix.extend(details)
        if message:
            lead.append(message)
        if not comparable:
            lead.insert(0,'The return tests use the historical quote and the valuation date shown above.')
        lead.append('The DCF and resale tests share the same long-run assumptions. The last column holds the opening price-to-earnings ratio constant.')
    return facts,lead,appendix
