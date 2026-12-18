"""Post-mortem on a frozen forecast. Never an input to a historical signal."""
from __future__ import annotations

import math
from .resale import _amount, _positive, _same


def reconcile(*, quote, entry, exit_price, net_wealth, sales, profit, shares, adjustment,
              end_sales=None, end_profit=None, end_shares=None, end_adjustment=None,
              forecast=None):
    """Reconcile wealth on one original share, in money rather than annualized points.

    Use comparable reported operating income, the same split basis for prices and
    shares and a signed equity adjustment (assets less claims). Net wealth is the
    final value of one share bought at entry, including reinvestment and costs.
    The signal quote may differ from the execution price. The order of the
    attribution is fixed, so interaction effects belong to the later term.
    """
    quote, entry, shares = map(_positive, (quote, entry, shares))
    sales, profit = map(_positive, (sales, profit))
    if _amount(exit_price) < 0 or _amount(net_wealth) < 0:
        raise ValueError('Supply nonnegative wealth and sale price')
    enterprise = _positive(quote*shares-_amount(adjustment))
    multiple = enterprise/profit
    terms = dict(execution=quote-entry, distributions_and_costs=net_wealth-exit_price)
    if (end_sales is None) != (end_profit is None):
        raise ValueError('Pass both operating observations or neither')
    if end_sales is None:
        terms['unallocated_price_change'] = exit_price-quote
    else:
        volume_profit = _positive(end_sales)*(profit/sales)
        terms['sales'] = (volume_profit-profit)*multiple/shares
        terms['margin'] = (_amount(end_profit)-volume_profit)*multiple/shares
        residual = exit_price-quote-terms['sales']-terms['margin']
        if end_shares is not None:
            terms['share_count'] = exit_price*(1-_positive(end_shares)/shares)
            residual -= terms['share_count']
        if end_adjustment is not None:
            terms['balance'] = (_amount(end_adjustment)-adjustment)/shares
            residual -= terms['balance']
        # A loss or nonpositive EV has no comparable positive exit multiple.
        if (end_shares is not None and end_adjustment is not None
                and end_profit > 0 and exit_price*end_shares > end_adjustment):
            terms['multiple'] = (exit_price*end_shares-end_adjustment-end_profit*multiple)/shares
            _same(residual, terms['multiple'])
        else:
            terms['unallocated_residual'] = residual
    _same(math.fsum(terms.values()), net_wealth-entry)
    result = dict(terms=terms, gain=net_wealth-entry)
    if forecast is not None and end_sales is not None:
        growth = _amount(forecast['growth_per_share'])
        repricing = _amount(forecast['repricing_per_share'])
        _same(quote+growth+repricing, forecast['reference']['sale'])
        _same(growth, enterprise/shares*(_positive(forecast['profit_factor'])-1))
        effects = dict(operating_surprise=terms['sales']+terms['margin']-growth,
                       reverse_forecast_repricing=-repricing)
        effects.update({k:v for k,v in terms.items()
                        if k not in ('execution','distributions_and_costs','sales','margin')})
        gap = exit_price-forecast['reference']['sale']
        _same(math.fsum(effects.values()), gap)
        result.update(sale_miss=gap, sale_effects=effects)
    return result


def price_threshold(*, sales_before, sales_after, expense_before, expense_after):
    """Remove enough current revenue to restore the old expense ratio.

    Positive means that price/mix of that size, expressed as a fraction of
    current revenue, would fully explain the apparent leverage. Hold nominal
    expenses fixed. This does not estimate the price effect or productivity.
    """
    before = _positive(expense_before)/_positive(sales_before)
    after = _positive(expense_after)/_positive(sales_after)
    return dict(ratio_change=after-before, current_sales_fraction=1-after/before,
                revenue_at_parity=expense_after/before)


def expense_test(history, year_end):
    """Only compare consecutive fiscal years on a common gross and operating basis."""
    from datetime import date
    try:
        gross, operating = (history[k] for k in ('gross_margin', 'operating_margin'))
        prior, current = sorted(operating['values'], key=int)[-2:]
        dates = [operating['dates'][k] for k in (prior, current)]
        if (int(current)-int(prior) != 1 or dates[1] != year_end
                or not 350 <= (date.fromisoformat(dates[1])-date.fromisoformat(dates[0])).days <= 380):
            return None
        for line in (gross, operating):
            if (line['unit'] != 'fraction' or not line['sources']
                    or current in map(str, line['basis_breaks'])
                    or [line['dates'][k] for k in (prior,current)] != dates):
                return None
        ratios = []
        for k in (prior, current):
            first, second = gross['filings'][k], operating['filings'][k]
            if not (first['revenue'] and first['gross_profit'] == first['revenue']
                    == second['revenue'] == second['operating_income']):
                return None
            ratios.append(_amount(gross['values'][k])-_amount(operating['values'][k]))
        test = price_threshold(sales_before=1, sales_after=1,
                               expense_before=ratios[0], expense_after=ratios[1])
        return dict(periods=dates, ratios=ratios, fraction=test['current_sales_fraction'],
                    sources=sorted(set(gross['sources']+operating['sources'])))
    except (KeyError, TypeError, IndexError, ValueError, ArithmeticError):
        return None


def expense_text(test):
    before, after = test['ratios']
    first, last = test['periods']
    fraction = test['fraction']
    refs = ' '.join(f'[{s}]' for s in test['sources'])
    return (f"**What the expense ratio can tell us.** Expenses between gross and operating profit took "
            f"{before:.2%} of sales in the year to {first} and {after:.2%} in the year to {last} {refs}. "
            f"With those costs fixed, sales {abs(fraction):.2%} "
            f"{'lower' if fraction > 0 else 'higher'} would restore the earlier ratio. "
            "Price and mix alone can change this ratio. A productivity claim needs evidence on units and resources.")
