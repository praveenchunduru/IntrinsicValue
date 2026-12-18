"""Conditional, ex-distribution owner returns from the frozen operating forecast.

The reference case distributes residual cash. A separately identified policy
illustration may retain it or retire shares. Neither can set the reference price.
"""
from datetime import date
import math

from . import balance_roll
from .owner_returns import owner_return


def _periods(case, elapsed):
    """Cash accrues uniformly. Resale buys only the remaining stub and future business."""
    rows = case['cashflows']
    if len(rows) < 10:
        raise ValueError('Require ten operating years before an anniversary resale test')
    tail = case['terminal_enterprise_value']
    if not math.isclose(tail, case['terminal_fcff'] / (case['terminal_rate'] - case['terminal_growth']),
                        rel_tol=1e-8):
        raise ValueError('Reconcile continuing cash and enterprise value')
    # Market value at each fiscal boundary, with that year's cash already paid.
    values = [tail]
    for row in reversed(rows[1:]):
        tail = (row['fcff'] + tail) / (1 + row['discount_rate'])
        values.append(tail)
    values.reverse()
    terminal = dict(nopat=case['terminal_nopat'], net_reinvestment=case['terminal_reinvestment'],
                    fcff=case['terminal_fcff'], discount_rate=case['terminal_rate'])
    for i in range(10):
        current = rows[i]
        after = rows[i+1] if i+1 < len(rows) else terminal
        def blend(key):
            return (1-elapsed)*current[key] + elapsed*after[key]
        profit, investment = blend('nopat'), blend('net_reinvestment')
        if not math.isclose(profit-investment, blend('fcff'), abs_tol=.01, rel_tol=1e-9):
            raise ValueError('Reconcile earnings and investment with the operating cash ledger')
        end = values[i+1] if i+1 < len(values) else values[i]*(1+case['terminal_growth'])
        sale = ((1-elapsed)*after['fcff'] + end) / (1+after['discount_rate'])**(1-elapsed)
        yield profit, investment, sale


def assumptions(plan, case, *, zero_yield=False):
    bridge = balance_roll.estimate(plan, case, zero_yield=zero_yield)
    shares = case['diluted_shares']
    # Strip the operating EV once. Separately classified finance leases may
    # already be in other claims. Never deduct them again as financial debt.
    adjustment = shares*bridge['per_share_value'] - case['enterprise_value']
    expected = (bridge['cash'] + bridge['investments'] - bridge['debt']
                + bridge['separate_claim_debt'] - plan['actuals']['other_equity_claims'])
    if not math.isclose(adjustment, expected, rel_tol=1e-8, abs_tol=.01):
        raise ValueError('Reconcile cash, investments and claims with the equity bridge')
    # Distribute the assumed yield. The unchanged principal is already in
    # adjustment, so it contributes once at resale and never compounds.
    net_cost = bridge['interest'] - bridge['investment_income']
    asof = date.fromisoformat(plan['valuation_date'])
    if 'terminal_rate' not in case:
        # Older constant-rate ledgers save discount factors, not annual rates.
        if bridge['stub']:
            raise ValueError('Missing rates on a partial forecast')
        rate = 1/case['cashflows'][0]['discount_factor']-1
        if not all(math.isclose(r['discount_factor'],(1+rate)**(-i),rel_tol=1e-9)
                   for i,r in enumerate(case['cashflows'],1)):
            raise ValueError('Cannot infer a flat rate from the ledger')
        # A cash-rich firm can have a positive resale even when its operating
        # tail is worth zero. The recorded reinvestment fraction equals g/ROIC.
        if case['terminal_enterprise_value'] == 0:
            growth = case['terminal_reinvestment_rate'] * case['terminal_roic_applied']
        else:
            growth = rate - case['terminal_fcff']/case['terminal_enterprise_value']
        if not growth < rate:
            raise ValueError('Continuing growth must be below the inferred discount rate')
        case = dict(case,terminal_rate=rate,terminal_growth=growth,
                    cashflows=[dict(r,discount_rate=rate) for r in case['cashflows']])
    periods = []
    for n,(profit, investment, sale) in enumerate(_periods(case,bridge['stub']),1):
        periods.append(dict(year=asof.year+n, income=profit-net_cost,
                            investment=investment, enterprise=sale, equity=sale+adjustment,
                            first_slice=(1-bridge['stub'])*(case['cashflows'][n-1]['fcff']-net_cost)))
    if shares <= 0 or bridge['per_share_value'] <= 0 or min(r['equity'] for r in periods)<=0:
        raise ValueError('A nonpositive equity mark needs a restructuring analysis')
    return dict(bridge=bridge, shares=shares, periods=periods, adjustment=adjustment,
                quote=plan['market_price'], initial_income=case['cashflows'][0]['nopat']-net_cost)


def _path(inputs, price, payout=None, mode=None, excise=0., repurchase_share=None, capped_issue=False):
    """Owner holds one share. Sales and any buybacks settle at the same ex-cash price."""
    shares = inputs['shares']
    retained = 0.
    output = []
    for i, row in enumerate(inputs['periods']):
        available = row['income']-row['investment']
        dividend = max(available,0.)/shares if payout is None else payout[i]
        if repurchase_share is not None:
            dividend *= 1-repurchase_share
            residual = min(0.,available) + max(0.,available)*repurchase_share
        else:
            residual = available - dividend*shares if payout is not None else min(available,0.)
        # Previously retained funds are available before raising equity.
        surplus = retained + residual
        # A rounded cents-per-share payout multiplied by many shares can
        # exceed exact distributable cash by a unit of floating-point error.
        if payout is not None and abs(surplus) <= 4*math.ulp(max(abs(available), dividend*shares, retained)):
            surplus = 0.
        need = max(0., -surplus)
        # Annual netting can hide a seasonal shortfall before the next fiscal
        # year's inflow. A temporary draw repaid in-year is not permanent equity.
        temporary = max(0., -retained-row.get('first_slice',available)-need)
        spend = max(0.,surplus)/(1+excise) if mode=='repurchase' else 0.
        retained = 0. if mode=='repurchase' else max(0.,surplus)
        equity = row['equity']+retained
        if mode=='repurchase':
            # The initial premium over rolled DCF equity fades to zero by year ten.
            # Each trial price resets the premium and the number of shares retired.
            premium = price/inputs['bridge']['per_share_value']-1
            equity *= 1+premium*(9-i)/10
        # The anniversary mark assumes the shortfall is covered. Remove
        # newcomers' cash before pricing their shares. At fair issuance the
        # price equals the ex-distribution sale per share after the raise.
        issue_price = (equity-need)/shares
        if capped_issue:
            issue_price = min(issue_price, inputs['quote'], price, inputs['bridge']['per_share_value'])
        if issue_price <= 0:
            raise ValueError('New capital absorbs all pre-issue equity')
        issued = need/issue_price
        sale = (equity+spend)/(shares+issued)
        closing = equity/sale if spend else shares+issued
        if not math.isfinite(closing) or closing <= 0:
            raise ValueError('Invalid financing path')
        eps = row['income']/closing
        output.append(dict(row,opening=shares,closing=closing,issued=issued,
                           funding=need,interim=temporary,issue_price=issue_price if need else None,spend=spend,
                           retained=retained,dividend=dividend,sale=sale,eps=eps,
                           pe=sale/eps if eps>0 else None))
        shares = closing
    return output


def _hurdle(owner, quote, ceiling, reprice, at_price):
    if reprice:
        # Seek a positive solution. Zero itself can be a spurious fixed point
        # when new equity finances the business.
        def gap(price):
            return at_price(price)['entry_ceiling']-price
        hi = max(ceiling,quote)
        for _ in range(50):
            if gap(hi) <= 0:
                break
            hi *= 2
        else:
            raise ValueError('Unbounded hurdle solution')
        lo = hi
        for _ in range(60):
            lo /= 1.25
            if gap(lo) >= 0:
                break
        else:
            raise ValueError('No positive self-financed hurdle price')
        for _ in range(65):
            mid = (hi+lo)/2
            if gap(mid)>0:
                lo = mid
            else:
                hi = mid
        ceiling = (lo+hi)/2
    entry = ceiling*(1-owner['margin_of_safety'])
    c = at_price(ceiling)
    e = at_price(entry)
    if not math.isclose(c['irr'],owner['hurdle'],abs_tol=1e-8) or e['irr']+1e-8<owner['hurdle']:
        raise ValueError('Repricing does not support a buffered hurdle price')
    return dict(ceiling=ceiling,ceiling_sale=c['exit_price'],ceiling_dividends=c['dividends'],
                entry=entry,repriced_return=e['irr'])


def _solve(inputs, owner, horizon, market, **options):
    policy = dict(hurdle=owner['hurdle'],margin_of_safety=owner['margin_of_safety'])
    # Fair issuance depends only on the operating path. Trial prices matter
    # for the issue cap and for the buyback premium, even in dividend-only years.
    capped = options.get('capped_issue') and any(r['funding'] for r in market[:horizon])
    reprice = options.get('mode') == 'repurchase' or capped
    def at_price(price):
        path = _path(inputs,price,**options) if reprice and price != inputs['quote'] else market
        return owner_return(price,[r['dividend'] for r in path[:horizon]],path[horizon-1]['sale'],**policy)
    m = at_price(inputs['quote'])
    try:
        hurdle = _hurdle(owner,inputs['quote'],m['entry_ceiling'],reprice,at_price)
    except (ValueError, ArithmeticError):
        if not capped:
            raise
        # Dilution can prevent any positive trial price from earning the
        # hurdle. The return at the quote and the other horizon still stand.
        hurdle = dict(ceiling=None,ceiling_sale=None,ceiling_dividends=None,
                      entry=None,repriced_return=None)
    row = market[horizon-1]
    held = None
    if inputs['initial_income']>0 and row['eps']>0:
        pe = inputs['quote']*inputs['shares']/inputs['initial_income']
        held = owner_return(inputs['quote'],m['dividends'],pe*row['eps'],**policy)
    return dict(irr=m['irr'],eps=row['eps'],pe=row['pe'],sale=row['sale'],**hurdle,
                held_irr=held['irr'] if held else None,
                held_sale=held['exit_price'] if held else None)


def price(inputs, owner, **options):
    market = _path(inputs,inputs['quote'],**options)
    horizons = {str(h):_solve(inputs,owner,h,market,**options) for h in (5,10)}
    return dict(horizons=horizons, years=market, interim=max(r['interim'] for r in market), funding=sum(r['funding'] for r in market),
                opening_pe=(inputs['quote']*inputs['shares']/inputs['initial_income']
                            if inputs['initial_income']>0 else None))


def financing_stresses(plan, case, owner, inputs, calc):
    """Vary one convention at a time, preserving the reference calculation."""
    stresses = {}
    if calc['funding']:
        try:
            stresses['capped_issue'] = price(inputs, owner, capped_issue=True)
        except (ValueError, ArithmeticError):
            stresses['capped_issue'] = None
    if inputs['bridge']['investments']:
        try:
            # Reroll the purchase balance too. Without the yield, a deficit
            # can consume more reserves or require additional borrowing.
            stresses['zero_yield'] = price(assumptions(plan, case, zero_yield=True), owner)
        except (ValueError, ArithmeticError):
            stresses['zero_yield'] = None
    return stresses


def alternative(inputs, owner, payouts, mode, excise):
    """Keep the writer's capital allocation as a stress, including unmet dividends."""
    options = dict(payout=payouts, mode=mode, excise=excise)
    market = _path(inputs,inputs['quote'],**options)
    funding = sum(r['funding'] for r in market)
    try:
        return price(inputs,owner,**options)
    except ValueError:
        return dict(funding=funding,years=market,interim=max(r['interim'] for r in market),horizons={})
