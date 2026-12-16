"""Value distinct sources of profit growth as a transparent underwriting sensitivity.

Amounts have one consistent unit. Capital paid at each year end funds next
year's profit. The first continuing profit is supplied explicitly. Existing
capital earns the supplied profit even after new projects lose their advantage.
"""
from __future__ import annotations
import math


def _number(x):
    return type(x) in (int, float) and math.isfinite(x)


def continuing(profit, rate, growth, channels):
    """PV at the end of the explicit period with a common profit growth path.

    Each share refers to incremental after-tax profit, never shares of sales.
    Each intensity is net investment / incremental after-tax profit, hence zero
    permits a price increase without new capital. At expiry the replacement
    investment intensity applies. Changing that assumption is an explicit stress.
    """
    if (not all(_number(x) for x in (profit,rate,growth)) or profit <= 0 or not 0 <= growth < rate < 1
            or not isinstance(channels,list) or not channels):
        raise ValueError('Require positive profit, rate above nonnegative growth, and channels.')
    rows = []
    for c in channels:
        if not isinstance(c,dict) or set(c) != {'name','share','intensity','years','replacement'}:
            raise ValueError('Each growth channel requires a name, share, years and both intensities.')
        name, share, first, years, later = (c[k] for k in ('name','share','intensity','years','replacement'))
        if (not isinstance(name,str) or not name.strip() or any(r['name']==name for r in rows)
                or not all(_number(x) for x in (share,first,later))
                or not 0 <= share <= 1 or min(first,later) < 0 or type(years) is not int or not 0<=years<=200):
            raise ValueError('Invalid or duplicate growth channel.')
        remaining = ((1+growth)/(1+rate))**years
        amount = profit*growth*share
        pv = amount * (first*(1-remaining) + later*remaining) / (rate-growth)
        rows.append(dict(c, first_investment=amount*(first if years else later),
                         later_investment=amount*later, capital_pv=pv))
    if not math.isclose(math.fsum(x['share'] for x in rows),1,rel_tol=0,abs_tol=1e-9):
        raise ValueError('Growth allocation must total 100%.')
    capital = math.fsum(x['capital_pv'] for x in rows)
    return dict(value=profit/(rate-growth)-capital, before_investment=profit/(rate-growth),
                capital_pv=capital, channels=rows,
                first_rate=sum(x['first_investment'] for x in rows)/profit,
                later_rate=sum(x['later_investment'] for x in rows)/profit)


def equity_cases(operations, adjustments, shares, outcomes):
    """Mutually exclusive outcomes carry both past claims and prospective operating effects."""
    if not (_number(operations) and _number(shares) and shares>0 and isinstance(adjustments,dict)
            and all(_number(x) for x in adjustments.values()) and isinstance(outcomes,list) and outcomes):
        raise ValueError('Invalid balance sheet or outcome inputs.')
    rows = []
    bridge = math.fsum(adjustments.values())
    for case in outcomes:
        if (not isinstance(case,dict) or set(case) != {'name','weight','claim_pv','operating_delta'}
                or not isinstance(case['name'],str) or not case['name'].strip()
                or any(r['name']==case['name'] for r in rows)
                or not all(_number(case[k]) for k in ('weight','claim_pv','operating_delta'))
                or not 0<=case['weight']<=1):
            raise ValueError('Invalid or duplicate outcome.')
        equity = operations + bridge + case['claim_pv'] + case['operating_delta']
        rows.append(dict(case, equity=equity, per_share=equity/shares))
    if not math.isclose(math.fsum(r['weight'] for r in rows),1,rel_tol=0,abs_tol=1e-9):
        raise ValueError('Scenario weights must sum to one.')
    return dict(cases=rows, adjustments=adjustments, before_contingencies=(operations+bridge)/shares,
                weighted=math.fsum(x['per_share']*x['weight'] for x in rows))
