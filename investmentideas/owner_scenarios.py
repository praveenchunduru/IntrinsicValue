"""Offline stress tests for shareholder returns and the persistence of an earnings gap.

Monetary amounts and share counts must use the same scale. No probability
or duration is inferred from the quoted price without explicit conditions.
"""
import math


def _number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError('Expected a finite number')
    return value


def required_weight(low, high, target):
    """Minimum high-outcome weight on common-date receipts. None means unreachable."""
    if min(map(_number, (low, high, target))) < 0 or low > high:
        raise ValueError('Use ordered nonnegative payoffs and a nonnegative target')
    if low >= target or math.isclose(low, target, rel_tol=1e-14):
        return 0.
    if high < target and not math.isclose(high, target, rel_tol=1e-14):
        return None
    return min(1., (target-low)/(high-low))


def hurdle_bounds(cases):
    """Mix the extreme present values of receipts, including all interim dividends."""
    if not cases:
        raise ValueError('Supply at least one outcome')
    first = next(iter(cases.values()))
    if any(any(c[k] != first[k] for k in ('price', 'hurdle', 'years', 'margin_of_safety'))
           for c in cases.values()):
        raise ValueError('Use a common quote, horizon, hurdle and safety margin')
    low, *rest = sorted(cases, key=lambda k: _number(cases[k]['entry_ceiling']))
    high = rest[-1] if rest else low
    a, b = cases[low]['entry_ceiling'], cases[high]['entry_ceiling']
    margin = _number(first['margin_of_safety'])
    if not 0 <= margin < 1:
        raise ValueError('Invalid safety margin')
    return dict(low=low, high=high, raw=required_weight(a, b, first['price']),
                buffered=required_weight(a, b, first['price']/(1-margin)))


def repurchase_year(opening, income, investment, pe, *, issue=0., proceeds=0.,
                    noncash_expense=0., excise=0.):
    """Spend cash after investment at the annual average EPS multiple.

    Use either expensed cash-equivalent compensation or explicit awards with
    noncash expense added back and associated cash proceeds. No debt plug.
    """
    if (min(map(_number, (opening, income, pe))) <= 0 or
            min(map(_number, (issue, proceeds, noncash_expense, excise))) < 0 or
            (not issue and (proceeds or noncash_expense))):
        raise ValueError('Invalid share, income, award, multiple or tax input')
    budget = (income-_number(investment)+proceeds+noncash_expense)/(1+excise)
    capacity = _number(2*pe*income*(1+issue/opening))
    if budget < 0 or budget >= capacity - 4*math.ulp(capacity):
        raise ValueError('No feasible self-funded repurchase')
    retired = _number(budget*(opening+issue/2)/(pe*income+budget/2))
    closing = opening+issue-retired
    if retired < 0 or closing <= 0:
        raise ValueError('No feasible self-funded repurchase')
    average = (opening+closing)/2
    eps = income/average
    sale = _number(pe*eps)
    if not math.isclose(retired*sale, budget, rel_tol=1e-10, abs_tol=1e-9):
        raise ValueError('Cash and shares do not reconcile')
    return dict(closing=closing, retired=retired, spend=budget, average=average,
                eps=eps, sale=sale)


def earnings_gap(gaps, discounts, shares, rate):
    """PV per share of incremental after-tax cash, holding capital and debt fixed.

    Gaps cover consecutive forecast periods. Compare expiry, a fixed dollar
    gap through the explicit period, and a level perpetuity thereafter.
    """
    if (not gaps or len(gaps) > len(discounts) or min(_number(shares), _number(rate)) <= 0
            or any(not 0 < _number(d) <= 1 for d in discounts)
            or any(x < y for x, y in zip(discounts, discounts[1:]))):
        raise ValueError('Supply dated gaps, ordered discount factors, shares and a positive rate')
    near = math.fsum(_number(g)*d for g, d in zip(gaps, discounts))/shares
    explicit = near + gaps[-1]*math.fsum(discounts[len(gaps):])/shares
    return dict(expiry=_number(near), explicit=_number(explicit),
                level=_number(explicit+gaps[-1]*discounts[-1]/rate/shares))


def investment_fade(profit, growth, starting_return, cost, years):
    """Value a finite investment advantage at the last explicit year end.

    First continuing profit is supplied after maintenance and tax. Investment
    today increases next year's profit. Once the excess return reaches zero,
    capitalize all remaining profit at cost with zero further growth.
    """
    if (type(years) is not int or not 0 <= years <= 200
            or min(map(_number, (profit, starting_return, cost))) <= 0
            or not 0 <= _number(growth) < 1):
        raise ValueError('Use positive normalized profit and rates and a finite horizon')
    path = []
    discount = 1.
    for i in range(years):
        marginal = starting_return + (cost-starting_return)*i/years
        investment = profit*growth/marginal
        cash = profit-investment
        discount /= 1+cost
        path.append(dict(year=i+1, profit=profit, incremental_return=marginal,
                         investment=investment, cash=cash, pv=cash*discount))
        profit *= 1+growth
    residual = discount*profit/cost
    value = _number(math.fsum([residual]+[r['pv'] for r in path]))
    return dict(schedule=path, residual_pv=residual, continuing_value=value)
