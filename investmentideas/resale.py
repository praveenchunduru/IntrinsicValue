"""Attribute owner returns without treating today's price as evidence of fair value."""
from __future__ import annotations

import math

from .owner_returns import owner_return


def _amount(x):
    if type(x) not in (int, float) or not math.isfinite(x):
        raise ValueError('Use finite monetary amounts and rates')
    return x


def _positive(x):
    if _amount(x) <= 0:
        raise ValueError('A positive denominator or price is required')
    return x


def _same(a, b):
    if not math.isclose(_amount(a), _amount(b), rel_tol=1e-9, abs_tol=1e-7):
        raise ValueError('Reconcile the owner path and operating bridge')


def compare(*, quote, opening_nopat, adjustment, carrying_cost, years, horizon, hurdle,
            margin_of_safety, outside_multiple=None):
    """Compare the same cash rights at two resale marks.

    The fixed-share reference distributes all available operating cash. Strip
    financing once from equity earnings to recover NOPAT. Reject a different
    capital policy or external funding, which requires a new share-price path.
    An optional contemporaneous outside ratio can be tested on identical terms.
    """
    if type(horizon) is not int or horizon not in (5, 10) or len(years) < horizon:
        raise ValueError('Require five or ten complete holding years')
    quote, profit = _positive(quote), _positive(opening_nopat)
    if _amount(hurdle)<0 or not 0<=_amount(margin_of_safety)<1:
        raise ValueError('Invalid hurdle or safety discount')
    shares = _positive(years[0]['opening'])
    adjustment, carrying_cost = _amount(adjustment), _amount(carrying_cost)
    start_ev = _positive(quote*shares-adjustment)
    opening = start_ev/profit
    dividends = []
    for item in years[:horizon]:
        if any(_amount(item[k]) != 0 for k in ('issued','interim','funding','spend','retained')):
            raise ValueError('Funding or a change in payout policy needs a separate resale test')
        _same(item['opening'],shares)
        _same(item['closing'],shares)
        _same(_amount(item['income'])-_amount(item['investment']), _amount(item['dividend'])*shares)
        _same(_amount(item['enterprise'])+adjustment,_amount(item['sale'])*shares)
        dividends.append(item['dividend'])
    final_profit = _positive(item['income']+carrying_cost)
    exit_ev = _positive(item['enterprise'])
    policy = dict(hurdle=hurdle,margin_of_safety=margin_of_safety)
    def mark(multiple):
        sale = (_positive(multiple)*final_profit+adjustment)/shares
        cash = owner_return(quote, dividends, _positive(sale), **policy)
        ratio = cash['buffered_entry']/quote
        return dict(multiple=multiple,sale=sale,irr=cash['irr'],coverage=ratio,
                    clears=ratio>=1-1e-12,unbuffered=cash['entry_ceiling']/quote>=1-1e-12)

    reference = mark(exit_ev/final_profit)
    unchanged = mark(opening)
    _same(reference['sale'],item['sale'])
    growth = (final_profit-profit)*opening/shares
    repricing = (exit_ev-final_profit*opening)/shares
    _same(growth+repricing,reference['sale']-quote)
    compound = (1+hurdle)**horizon
    payouts = math.fsum(d/(1+hurdle)**i for i,d in enumerate(dividends,1))
    required = max(0.,(quote/(1-margin_of_safety)-payouts)*compound)
    needed = max(0.,(required*shares-adjustment)/final_profit)
    result = dict(years=horizon,opening=opening,reference=reference,unchanged=unchanged,
                  needed=_amount(needed),growth_per_share=growth,repricing_per_share=repricing,
                  payout_pv=payouts,required_sale=_amount(required),profit_factor=final_profit/profit,
                  changes_test=reference['clears']!=unchanged['clears'])
    if outside_multiple is not None:
        result['outside'] = mark(outside_multiple)
    return result
