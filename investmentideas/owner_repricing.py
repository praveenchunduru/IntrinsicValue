"""Owner returns when a change in entry price changes future repurchases.

Use owner_returns.owner_return for an independently specified sale. Here
each trial purchase price determines the initial P/E and hence the whole
repurchase path. Monetary amounts and share counts use the same scale.
"""
import math

from .owner_returns import owner_return
from .owner_scenarios import repurchase_year


def _number(value, *, positive=False):
    try:
        if type(value) in (float, int) and math.isfinite(value) and (not positive or value > 0):
            return value
    except OverflowError:
        pass
    raise ValueError('Require a finite positive amount.' if positive else 'Require a finite amount.')


def justified_sale_pe(*, growth, return_on_equity, hurdle, exit_pe=None,
                      observed_growth=None, historical_pe=None):
    """Cross-check a sale multiple against the next buyer's equity cash flows.

    First post-sale profit equals sale-year profit. Retain g/R to fund the
    next year's growth, so the P/E is (1-g/R)/(k-g). R is the incremental
    equity return. Negative growth assumes release of capital. Compare g to
    exit-year net income growth, excluding changes in shares. A mismatch
    flags a change of regime for review. History is ten annual P/Es, oldest
    first, when available. It supplies context only.
    """
    k = _number(hurdle, positive=True)
    r = _number(return_on_equity, positive=True)
    if not -1 < _number(growth) < min(k, r):
        raise ValueError('Growth must exceed -100% and remain below the hurdle and equity return.')
    retention = _number(growth / r)
    justified = _number((1 - retention) / (k - growth), positive=True)
    chosen = justified if exit_pe is None else _number(exit_pe, positive=True)
    gaps = []
    if not math.isclose(chosen, justified, rel_tol=1e-10):
        gaps.append('The proposed sale P/E differs from the multiple supported by the buyer cash flows.')
    if observed_growth is not None:
        if _number(observed_growth) <= -1:
            raise ValueError('Exit-year income must be positive.')
        if not math.isclose(growth, observed_growth, rel_tol=1e-10, abs_tol=1e-12):
            gaps.append('Continuing growth differs from exit-year income growth.')
    # At R = k every growth rate produces 1/k. Never label a singular
    # inversion or a divergent perpetuity an implied growth rate.
    implied = None
    if r != k and chosen != 1 / r:
        candidate = (chosen * k - 1) / (chosen - 1 / r)
        if -1 < candidate < min(k, r):
            implied = candidate
    history = None
    if historical_pe is not None:
        if not isinstance(historical_pe, (list, tuple)) or len(historical_pe) != 10:
            raise ValueError('Supply ten annual P/E observations or omit history.')
        multiples = [_number(pe, positive=True) for pe in historical_pe]
        history = [min(multiples), max(multiples)]
    return dict(growth=growth, return_on_equity=r, hurdle=k, retention=retention,
                justified_pe=justified, exit_pe=chosen, implied_growth=implied,
                observed_growth=observed_growth, consistent=not gaps, gaps=gaps,
                historical_range=history)


def _schedule(entry_year, entry_income, annual, years):
    if (type(entry_year) is not int or type(years) is not int or years < 1
            or entry_year < 1 or entry_year + years > 9999
            or not isinstance(annual, (list, tuple)) or len(annual) != years):
        raise ValueError('Supply one forecast year per holding year after the entry year.')
    optional = dict(dividend=0., issue=0., proceeds=0., noncash_expense=0.)
    required = {'year', 'income', 'investment'}
    allowed = required.union(optional, {'flat_reason'})
    prior = _number(entry_income, positive=True)
    result = []
    for year, row in enumerate(annual, entry_year + 1):
        if (not isinstance(row, dict) or not required <= row.keys() <= allowed
                or type(row['year']) is not int or row['year'] != year):
            raise ValueError(f'Require consecutive dated earnings and investment including FY{year}.')
        data = {**optional, **row}
        income = _number(data['income'], positive=True)
        _number(data['investment'])  # Negative net investment releases capital.
        if (any(_number(data[key]) < 0 for key in optional)
                or (not data['issue'] and (data['proceeds'] or data['noncash_expense']))):
            raise ValueError('Require nonnegative payouts and issuance for any award addback or proceeds.')
        if 'flat_reason' in data or math.isclose(income, prior, rel_tol=1e-12):
            reason = data.get('flat_reason')
            if not isinstance(reason, str) or not reason.strip() or not reason.isprintable():
                raise ValueError(f'Explain flat income in FY{year} with flat_reason.')
        data['growth'] = _number(income / prior, positive=True) - 1
        result.append(data)
        prior = income
    return result


def _multiple(step, years, start, end, midpoint):
    if midpoint is not None:
        if step <= 5:
            years, end = 5, midpoint
        else:
            step, years, start = step - 5, years - 5, midpoint
    return end if step == years else start * (1 - step / years) + end * (step / years)


class _Infeasible(ValueError):
    """A trial price would exhaust cash or retiring shares."""


def _project(schedule, opening, entry_pe, exit_pe, midpoint_pe, excise):
    rows = []
    for step, row in enumerate(schedule, 1):
        pe = _multiple(step, len(schedule), entry_pe, exit_pe, midpoint_pe)
        investment = row['investment'] + row['dividend'] * opening
        try:
            result = repurchase_year(opening, row['income'], investment, pe, issue=row['issue'],
                                     proceeds=row['proceeds'], noncash_expense=row['noncash_expense'],
                                     excise=excise)
        except ValueError as exc:
            raise _Infeasible(f"FY{row['year']} cannot fund the repurchase. {exc}") from exc
        # In an extreme recapitalization, proceeds could fund retirement
        # beyond the no-issuance capacity. That breaks the monotone relation
        # between opening and closing shares required by this solver.
        if result['spend'] >= 2 * pe * row['income']:
            raise _Infeasible('The buyback requires a separate recapitalization model.')
        rows.append(dict(row, pe=pe, opening=opening, **result))
        opening = result['closing']
    return rows


def _solve(price, pv_at_price, present_value):
    """Bisect P = PV(receipts at P), requiring a feasible, verified root.

    A higher P raises or holds each repurchase P/E, leaving more shares,
    a weakly lower sale and fixed per-share dividends. Thus the root lies
    between the quote and the PV calculated at that quote. A trial outside
    the feasible interval must be on the side away from the known quote.
    """
    low, high = sorted((price, pv_at_price))
    for _ in range(1100):
        trial = low + (high - low) / 2
        try:
            pv = present_value(trial)
        except _Infeasible:
            move_low = trial < price
        else:
            if math.isclose(trial, pv, rel_tol=1e-13):
                return trial
            move_low = trial < pv
        if trial == low or trial == high:
            break
        if move_low:
            low = trial
        else:
            high = trial
    raise ValueError('No self-funded entry satisfies the hurdle within numerical precision.')


def reprice_owner(price, *, entry_year, entry_income, opening_shares, annual, years, exit_pe,
                  hurdle, margin_of_safety, excise=0., midpoint_pe=None):
    """Solve entry and independently reprice every reported return.

    Supply consecutive rows of year, income after interest and tax, and
    investment. Each annual dividend is per opening share. Spend all residual
    cash after investment, dividends and excise on repurchases. No borrowing
    is assumed. Optional issue, proceeds and noncash_expense follow
    owner_scenarios.repurchase_year. Explain unchanged income with flat_reason.

    Linearly interpolate P/E from each trial price / entry EPS to exit_pe.
    An optional fixed midpoint_pe anchors year five of longer paths. The
    buffered entry discounts the *solved ceiling* once. The separate
    discounted_sale case solves for an entry earning the hurdle after
    applying the same haircut only to the sale and preserving dividends.
    """
    schedule = _schedule(entry_year, entry_income, annual, years)
    for amount in (price, opening_shares, exit_pe):
        _number(amount, positive=True)
    if min(_number(hurdle), _number(excise)) < 0 or not 0 <= _number(margin_of_safety) < 1:
        raise ValueError('Require nonnegative rates and a safety margin in [0, 1).')
    if midpoint_pe is not None:
        _number(midpoint_pe, positive=True)
        if years <= 5:
            raise ValueError('A year-five P/E anchor requires a later exit.')
    entry_eps = _number(entry_income / opening_shares, positive=True)
    dividends = [row['dividend'] for row in schedule]
    factor = 1 - margin_of_safety

    def project(paid):
        initial = _number(paid / entry_eps, positive=True)
        rows = _project(schedule, opening_shares, initial, exit_pe, midpoint_pe, excise)
        return initial, rows

    def receipts(paid, sale):
        return owner_return(paid, dividends, sale, hurdle=hurdle, margin_of_safety=0.)

    def path(paid):
        initial, rows = project(paid)
        sale = rows[-1]['sale']
        base = receipts(paid, sale)
        stressed = receipts(paid, sale * factor)
        return dict(price=paid, entry_pe=initial, rows=rows, dividends=list(dividends),
                    eps=rows[-1]['eps'], exit_price=sale, cashflows=base['cashflows'],
                    irr=base['irr'], pv_receipts=base['entry_ceiling'],
                    discounted_sale_irr=stressed['irr'])

    def solve(haircut):
        def present_value(paid):
            _, rows = project(paid)
            value = rows[-1]['sale'] * haircut
            for dividend in reversed(dividends):
                value = (value + dividend) / (1 + hurdle)
            return _number(value, positive=True)

        return _solve(price, present_value(price), present_value)

    market = path(price)
    ceiling = path(solve(1.))
    buffered = path(ceiling['price'] * factor)
    stressed = path(solve(factor))
    if (not math.isclose(ceiling['irr'], hurdle, rel_tol=1e-10, abs_tol=1e-12)
            or not math.isclose(stressed['discounted_sale_irr'], hurdle, rel_tol=1e-10, abs_tol=1e-12)):
        raise ValueError('Repriced cash flows fail to earn the hurdle.')
    return dict(entry_year=entry_year, exit_year=schedule[-1]['year'], years=years,
                growth_steps=len(schedule), exit_growth=schedule[-1]['growth'],
                entry_eps=entry_eps, exit_pe=exit_pe, midpoint_pe=midpoint_pe,
                hurdle=hurdle, margin_of_safety=margin_of_safety, excise=excise,
                entry_ceiling=ceiling['price'], buffered_entry=buffered['price'],
                discounted_sale_entry=stressed['price'], market=market, ceiling=ceiling,
                buffered=buffered, discounted_sale=stressed)
