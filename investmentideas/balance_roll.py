"""A separate purchase-date balance estimate, leaving the archived DCF intact."""
from datetime import date
import math

from . import memo_style, valuation

DEFICIT_LIMIT = .02
RETENTION_LIMIT = .05
BORROWING_STRESS = .02


def _balances(plan):
    """Reconcile gross financing amounts to the bridge before estimating net interest."""
    bridge = plan.get('net_debt_bridge') or {}
    terms = plan.get('discount_rate') or {}

    def read(record, field):
        item = record.get(field)
        return valuation._number(item.get('value') if isinstance(item, dict) else item, field)

    debt = read(bridge, 'debt')
    cash = read(bridge, 'selected_cash_and_nonoperating_investments')
    net = read(plan['actuals'], 'net_debt')
    if min(cash, debt) < 0 or not math.isclose(debt - cash, net, rel_tol=1e-8, abs_tol=1e-6):
        raise ValueError('Reconcile gross debt and selected cash with net debt.')
    financial = read(terms, 'financial_debt')
    leases = read(terms, 'finance_lease_debt')
    separate = 0 if bridge.get('finance_leases_included_in_net_debt') else leases
    if (min(financial, leases) < 0
            or not math.isclose(financial + leases, debt + separate, rel_tol=1e-8, abs_tol=1e-6)
            or separate > read(plan['actuals'], 'other_equity_claims')):
        raise ValueError('Reconcile financial debt and finance leases to the dated balance sheet.')
    debt_rate = read(terms, 'pretax_cost_of_debt')
    cash_rate = read(terms, 'risk_free_rate')
    tax = read(terms, 'marginal_tax_rate')
    if not (0 <= debt_rate < 1 and -1 < cash_rate < 1 and 0 <= tax < 1):
        raise ValueError('Check financing yields and marginal tax rate.')
    return debt + separate, cash, separate, debt_rate * (1 - tax), cash_rate * (1 - tax), tax


def estimate(plan, case, *, zero_yield=False):
    """Estimate the cash omitted by stub discounting, without touching the operating DCF.

    Finance leases accrue interest once even when their principal is in other
    claims. A positive surplus goes to prior owners. Losses consume cash first.
    Separate investments pay an assumed cash yield. Their principal stays in
    the equity bridge and is unavailable to fund the elapsed deficit.
    """
    timing = valuation._timing(plan)
    stub = valuation._number(case.get('stub_years', 0), 'stub_years')
    if not math.isclose(stub, timing['stub_years'], abs_tol=1e-10):
        raise ValueError('Reconcile the elapsed forecast fraction to the valuation date.')
    bridge_day = valuation._measurement_day(plan.get('net_debt_bridge'))
    input_day = valuation._measurement_day((plan.get('input_dates') or {}).get('net_debt'))
    as_of = bridge_day or input_day
    if not as_of or (input_day and input_day != as_of):
        raise ValueError('Confirm the date of the net debt balance.')
    anchor = timing.get('anchor_date', as_of)
    day = date.fromisoformat(plan['valuation_date'])
    if date.fromisoformat(as_of) > day or as_of != anchor:
        raise ValueError('Match the opening balance sheet to the DCF anchor before rolling cash forward.')

    debt, cash, separate, debt_rate, cash_rate, tax = _balances(plan)
    # Use only the investments added separately in this DCF. Securities
    # already netted against debt earn their return in opening_interest.
    investments = valuation._number(case.get('nonoperating_assets', 0.), 'nonoperating_assets')
    if investments < 0:
        raise ValueError('Check nonoperating assets in the equity bridge.')
    investment_rate = 0. if zero_yield else cash_rate
    investment_income = investments * investment_rate
    opening_interest = debt * debt_rate - cash * cash_rate
    elapsed = (case['cashflows'][0]['fcff'] - opening_interest + investment_income) * stub
    paid = max(0., elapsed)
    borrowing = max(0., -elapsed - cash)
    debt += borrowing
    cash = max(0., cash + min(0., elapsed))
    interest = debt * debt_rate - cash * cash_rate
    shares = case['diluted_shares']
    base = case['per_share_value']
    value = base + min(0., elapsed) / shares
    retained = base + elapsed / shares
    return dict(as_of=as_of, anchor=anchor, stub=stub, elapsed_cash=elapsed,
                distributed=paid, incremental_debt=borrowing, cash=cash, debt=debt,
                separate_claim_debt=separate, debt_rate=debt_rate, cash_rate=cash_rate,
                investments=investments, investment_rate=investment_rate, investment_income=investment_income,
                opening_interest=opening_interest, interest=interest,
                stressed_interest=interest + borrowing * BORROWING_STRESS * (1 - tax),
                retained_interest=interest - paid * cash_rate,
                per_share_value=value, retained_per_share_value=retained)


def lines(plan, case):
    """Show the original DCF, purchase-date estimate and full retention alternative."""
    try:
        roll = estimate(plan, case)
    except (TypeError, ValueError, KeyError, ArithmeticError, IndexError, AttributeError):
        return ['**Purchase-date balance unavailable.** Reconcile the balance sheet, dates and financing rates. '
                'The DCF uses opening net debt.']
    if not roll['stub']:
        if roll['as_of'] == plan['valuation_date']:
            return []
        return [f"**Balance sheet dated {roll['as_of']}.** The DCF counts the full first year. "
                f"It makes no adjustment for cash flows through {plan['valuation_date']}."]
    money = memo_style.Style(plan['currency'])
    income = ' and investment income' if roll['investments'] else ''
    text = (f"**Purchase-date balance estimate.** The DCF at {money.price(case['per_share_value'])} per share "
            f"uses net debt from {roll['as_of']}. Prorating first-year cash after net interest{income} through "
            f"{plan['valuation_date']} gives {money.amount(roll['elapsed_cash'])}. ")
    if roll['elapsed_cash'] < 0:
        text += (f"Using cash first to fund the deficit lowers value to {money.price(roll['per_share_value'])} "
                 "per share. There is no surplus to retain.")
    else:
        text += (f"Paying that surplus to prior owners leaves {money.price(roll['per_share_value'])} per share. "
                 f"Retaining it gives {money.price(roll['retained_per_share_value'])}.")
    text += ' These are estimates pending reported balances.'
    financing = (f"Estimated debt of {money.amount(roll['debt'])} at {roll['debt_rate']:.2%} and selected cash "
                 f"of {money.amount(roll['cash'])} at the risk-free rate of {roll['cash_rate']:.2%}, both after tax, "
                 f"imply annual net interest {'expense' if roll['interest'] >= 0 else 'income'} "
                 f"of {money.amount(abs(roll['interest']))}.")
    if roll['incremental_debt']:
        financing += (f" The shortfall needs {money.amount(roll['incremental_debt'])} of unverified borrowing. "
                      f"Adding {BORROWING_STRESS * 10_000:.0f} basis points to its pretax cost raises annual net expense to "
                      f"{money.amount(roll['stressed_interest'])}.")
    if roll['investments']:
        financing += (f" Separate investments of {money.amount(roll['investments'])} are assumed to pay "
                      f"{roll['investment_rate']:.2%} after tax, or {money.amount(roll['investment_income'])} a year. "
                      "Verify distributions and exclude any income already in operating profit.")
    return [text, financing]


def issues(plan, case):
    """Escalate borrowing, material elapsed cash or an unmeasurable gap."""
    try:
        roll = estimate(plan, case)
    except (TypeError, ValueError, KeyError, ArithmeticError, IndexError, AttributeError):
        return ['Reconcile the purchase-date balance sheet, financing rates and elapsed cash.']
    if not roll['stub'] and roll['as_of']!=plan['valuation_date']:
        return ['A full first forecast year starts from an earlier balance. Reconcile the elapsed period or model a stub.']
    if roll['incremental_debt']:
        return ['Elapsed cash burn exhausts selected cash. Verify the added debt, terms and current balance sheet.']
    elapsed = roll['elapsed_cash']
    threshold = DEFICIT_LIMIT if elapsed < 0 else RETENTION_LIMIT
    if elapsed and abs(elapsed) >= threshold * abs(case['equity_value']):
        direction = 'deficit' if elapsed < 0 else 'surplus'
        return [f'The estimated elapsed {direction} is at least {threshold:.0%} of the equity value in this case. '
                'Reconcile cash and distributions to a more recent balance sheet.']
    return []
