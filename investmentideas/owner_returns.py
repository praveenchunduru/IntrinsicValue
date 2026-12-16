"""Annual, nominal, pre-tax returns to an owner of one share.

Supply one dividend per year and an ex-dividend sale price in the same
currency. No financing, share repurchases, or enterprise cash flows are
added to the investor's receipts. Rates and probabilities are fractions.
"""
import math


def _nonnegative(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def _pv(receipts, gross):
    value = 0.
    for cash in reversed(receipts):
        value = (value + cash) / gross
    return value


def _irr(price, receipts):
    """The PV of nonnegative receipts falls monotonically with the gross return."""
    total = math.fsum(receipts)
    if total == 0:
        return -1.0  # complete loss, the limiting return
    if total == price:
        return 0.0
    # At gross >= 1 each receipt discounts at least once.
    low, high = 0., max(1., total / price)
    if not math.isfinite(high):
        raise ValueError('Wealth to price ratio is outside the supported range.')
    # Large payoffs late in the holding period can require more than 80
    # halvings. Stop when the next midpoint is no longer representable.
    for _ in range(1100):
        mid = (low + high) / 2 if high <= 1e307 else low + (high-low)/2
        if mid == low or mid == high:
            break
        if _pv(receipts, mid) > price:
            low = mid
        else:
            high = mid
    return ((low + high) / 2 if high <= 1e307 else low + (high-low)/2) - 1


def owner_return(price, dividends, exit_price, *, hurdle, margin_of_safety):
    """Compute shareholder IRR, cash held idle and an opportunity-cost comparison.

    Year zero is the purchase. Sell at the end of the last dividend period.
    The entry ceiling discounts all receipts at the alternative return. Apply
    the requested margin once to that ceiling. Reinvestment at the hurdle
    gives a terminal wealth comparison on a common basis.
    """
    if (not _nonnegative(price) or price == 0 or not _nonnegative(exit_price)
            or not isinstance(dividends, (list, tuple)) or not dividends
            or not all(_nonnegative(d) for d in dividends)
            or not _nonnegative(hurdle) or not _nonnegative(margin_of_safety)
            or margin_of_safety >= 1):
        raise ValueError('Require positive price, nonnegative payouts and hurdle, and a margin in [0, 1).')
    years = len(dividends)
    receipts = list(dividends)
    receipts[-1] += exit_price
    try:
        wealth = math.fsum(receipts)
        ceiling = _pv(receipts, 1 + hurdle)
        factor = (1 + hurdle)**years
    except OverflowError as exc:
        raise ValueError('Wealth exceeds the supported numerical range.') from exc
    if not all(map(math.isfinite, (wealth, wealth/price, price*factor, ceiling*factor))):
        raise ValueError('Wealth exceeds the supported numerical range.')
    return dict(years=years, price=price, dividends=list(dividends), exit_price=exit_price,
                cashflows=[-price] + receipts, irr=_irr(price, receipts),
                idle_wealth=wealth, idle_cagr=(wealth/price)**(1/years) - 1,
                hurdle=hurdle, alternative_wealth=price*factor,
                reinvested_wealth=ceiling*factor, entry_ceiling=ceiling,
                margin_of_safety=margin_of_safety, buffered_entry=ceiling*(1-margin_of_safety))


def expected_owner_return(price, scenarios, *, hurdle, margin_of_safety):
    """Price mutually exclusive joint outcomes over a common holding period.

    Each scenario supplies a name, probability, dividends and exit_price.
    The IRR of expected cash flows generally differs from the mean of IRRs.
    """
    if not isinstance(scenarios, (list, tuple)) or not scenarios:
        raise ValueError('Provide one or more joint outcomes.')
    cases = {}
    for case in scenarios:
        if (not isinstance(case, dict)
                or set(case) != {'name', 'probability', 'dividends', 'exit_price'}
                or not isinstance(case['name'], str) or not case['name'].strip()
                or case['name'] in cases or not _nonnegative(case['probability'])
                or case['probability'] > 1):
            raise ValueError('Invalid or duplicate owner outcome.')
        result = owner_return(price, case['dividends'], case['exit_price'],
                              hurdle=hurdle, margin_of_safety=margin_of_safety)
        cases[case['name']] = dict(result, probability=case['probability'])
    years = next(iter(cases.values()))['years']
    if any(row['years'] != years for row in cases.values()):
        raise ValueError('Holding periods must match.')
    if not math.isclose(math.fsum(c['probability'] for c in cases.values()), 1,
                        rel_tol=0, abs_tol=1e-12):
        raise ValueError('Probabilities must sum to one.')

    def mean(metric):
        return math.fsum(c['probability'] * metric(c) for c in cases.values())

    def below_hurdle(case):
        # Repeated discounting can put a break-even PV a few ULPs below price.
        ceiling = case['entry_ceiling']
        return ceiling < price and not math.isclose(ceiling, price, rel_tol=4 * years * math.ulp(1.0))

    dividends = [mean(lambda c: c['dividends'][t]) for t in range(years)]
    expected = owner_return(price, dividends, mean(lambda c: c['exit_price']),
                            hurdle=hurdle, margin_of_safety=margin_of_safety)
    return dict(cases=cases, expected_cashflow_return=expected,
                mean_irr=mean(lambda c: c['irr']),
                probability_below_hurdle=mean(below_hurdle))
