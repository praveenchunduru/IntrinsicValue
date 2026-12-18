"""Measure shortfalls on saved per-share paths. Runs offline without changing the forecast.

Nominal loss is measured on a sale with cash distributions held idle. Hurdle
shortfall is measured in purchase-date currency. The two measures overlap.
A reverse stress solves for a threshold and carries no scenario weight.
"""
from __future__ import annotations

from calendar import monthrange
from datetime import date
import json
import math

from . import memo_style as ms, owner_evidence
from .owner_returns import expected_owner_return


class _Gap(ValueError):
    """A safe, specific reason to withhold this section."""


def _shortfall(cost, recovery, years):
    # Match the existing return calculator at the boundary of the hurdle.
    if recovery >= cost or math.isclose(cost, recovery, rel_tol=4 * years * math.ulp(1.0)):
        return 0.
    return cost - recovery


def _path(row):
    price, n, sale = row['price'], row['years'], row['exit_price']
    paid = math.fsum(row['dividends'])
    receipts = math.fsum((paid, sale))
    loss = _shortfall(price, receipts, n)
    gap = _shortfall(price, row['entry_ceiling'], n)
    needed = _shortfall(price, paid, n)
    # If the case already loses money it needs a recovery, not a negative haircut.
    cushion = None
    if sale > 0 and not loss:
        cushion = max(0., 1 - needed / sale)
    # Scale each payout and the sale together. Half the stake is a severity
    # benchmark, never a predicted impairment or an added probability branch.
    joint = 1 - (.5 * price) / receipts if receipts > .5 * price else 0.
    return dict(probability=row['probability'], dividends=paid, exit_price=sale, nominal_receipts=receipts,
                nominal_loss=loss, nominal_loss_fraction=loss/price, hurdle_shortfall_pv=gap,
                sale_to_recover_principal=needed, exit_haircut_to_break_even=cushion,
                joint_cut_to_half_principal=joint)


def _horizon(price, quoted, weights, owner, n):
    item = owner[str(n)]
    year = quoted.year + n
    expected_date = quoted.replace(year=year, day=min(quoted.day, monthrange(year, quoted.month)[1]))
    if item['sale_date'] != expected_date.isoformat():
        raise _Gap('Each sale must fall on the matching anniversary of the quote.')
    mix = expected_owner_return(price, item['scenarios'], hurdle=owner['hurdle'],
                                margin_of_safety=owner['margin_of_safety'])
    expected = mix['expected_cashflow_return']
    if expected['years'] != n or {k: c['probability'] for k, c in mix['cases'].items()} != weights:
        raise _Gap('The holding periods and weights must match the operating cases.')
    for k in ('irr', 'entry_ceiling', 'buffered_entry'):
        x = item[k]
        if type(x) not in (int, float) or not math.isfinite(x) or not math.isclose(x, expected[k], rel_tol=1e-12):
            raise _Gap('The saved return or entry values disagree with the distributions and sale proceeds.')
    cases = {k: _path(mix['cases'][k]) for k in sorted(weights)}
    worst = min(cases, key=lambda k: cases[k]['nominal_receipts'])
    summary = dict(sale_date=item['sale_date'], cases=cases, worst_case=worst,
                   worst_nominal_loss=cases[worst]['nominal_loss'],
                   probability_of_nominal_loss=None, probability_below_hurdle=None,
                   probability_recovers_but_misses_hurdle=None,
                   weighted_nominal_loss=None, weighted_hurdle_shortfall_pv=None,
                   mean_loss_given_nominal_loss=None)
    if sum(p > 0 for p in weights.values()) > 1:
        # Average losses only. Gains elsewhere must not erase the cost of a bad state.
        mass = math.fsum(weights[k] for k in cases if cases[k]['nominal_loss'])
        lost_time = math.fsum(weights[k] for k,c in cases.items()
                              if c['hurdle_shortfall_pv'] and not c['nominal_loss'])
        loss = math.fsum(weights[k] * c['nominal_loss'] for k, c in cases.items())
        summary.update(probability_of_nominal_loss=mass,
                       probability_below_hurdle=mix['probability_below_hurdle'],
                       probability_recovers_but_misses_hurdle=lost_time,
                       weighted_nominal_loss=loss, mean_loss_given_nominal_loss=loss/mass if mass else None,
                       weighted_hurdle_shortfall_pv=math.fsum(weights[k] * c['hurdle_shortfall_pv']
                                                             for k, c in cases.items()))
    return summary, {k: c['dividends'] for k, c in mix['cases'].items()}


def _render(report):
    style = ms.Style(report['currency'])
    def amount(value):
        return 'under '+style.price(.01) if 0 < value < .01 else style.per_share(value)

    def pct(value):
        if 0 < value < .0001:
            return 'under 0.01%'
        if .9999 < value < 1:
            return 'over 99.99%'
        return ms.stated(value, decimals=2 if 0 < value < .001 or .999 < value < 1 else 1)

    price = report['market_price']
    quote = style.price(price) if price >= .01 else amount(price)
    hurdle = pct(report['hurdle'])
    lines = [f"One share cost {quote} on {report['quote_date']}. A sale locks in a nominal loss when the proceeds "
             "plus cash dividends fall short of that cost. A temporary decline alone cannot establish permanent impairment.",
             f"The hurdle gap discounts the same receipts at {hurdle}. The two shortfalls overlap. "
             "This comparison covers the original analyst paths only. Separate stress tests can show larger losses. "
             "All figures are pre-tax and per share."]
    rows = ['| Years | Case · weight | Dividends + sale | Loss | Hurdle gap today | Sale to recover cost | Sale cushion | Joint cut |',
            '|---:|---|---:|---:|---:|---:|---:|---:|']
    for n, h in report['horizons'].items():
        worst = h['worst_case']
        tag = ' (unweighted stress)' if not h['cases'][worst]['probability'] else ''
        message = (f"The {worst} case{tag} has the largest modeled loss of {amount(h['worst_nominal_loss'])}."
                   if h['worst_nominal_loss'] else 'Every modeled path recovers the purchase price.')
        if h['probability_of_nominal_loss'] is not None:
            if h['mean_loss_given_nominal_loss'] is not None:
                message += (f" Losing paths carry {pct(h['probability_of_nominal_loss'])} of the weight "
                            f"and cost {amount(h['mean_loss_given_nominal_loss'])} on average.")
            if h['probability_recovers_but_misses_hurdle']:
                message += (f" Paths that recover principal but miss the hurdle carry "
                            f"{pct(h['probability_recovers_but_misses_hurdle'])} of the weight.")
            message += f" The weighted hurdle shortfall before offsetting gains is {amount(h['weighted_hurdle_shortfall_pv'])}."
        lines.append(f'**Year {n}.** {message}')
        for k, c in h['cases'].items():
            cushion = c['exit_haircut_to_break_even']
            room = pct(cushion) if cushion is not None else ('Loss' if c['nominal_loss'] else 'Zero exit')
            joint = pct(c['joint_cut_to_half_principal']) if c['joint_cut_to_half_principal'] else 'Already'
            rows.append(f"| {n} | {k} · {pct(c['probability'])} | {amount(c['dividends'])} + {amount(c['exit_price'])} | "
                        f"{amount(c['nominal_loss'])} | {amount(c['hurdle_shortfall_pv'])} | "
                        f"{amount(c['sale_to_recover_principal'])} | {room} | {joint} |")
    if report['horizons']['5']['probability_of_nominal_loss'] is None:
        lines.append('Only one path carries weight. The remaining stresses cannot establish loss odds.')
    else:
        lines.append('Weights apply only to these modeled paths. They do not establish real-world frequencies.')
    lines += ['\n'.join(rows),
              'The sale cushion is the largest cut in sale proceeds that still recovers cost with payouts unchanged. '
              'The joint cut is an illustrative reverse stress. It reduces all dividends and the sale by the same '
              'fraction until half the purchase price remains. “Already” means the path recovers half or less.']
    return '\n\n'.join(lines)


def analyze(plan, result, owner):
    """Replay build_owner_evidence(...)[owner] against both model files.

    A single positive weight describes a conditional case, so no loss
    probabilities are returned. Zero-weight stresses still enter the worst case.
    """
    try:
        if not isinstance(owner, dict):
            raise _Gap('Complete, dated shareholder distributions and sale prices are required.')
        price, currency, quoted, valued, weights = owner_evidence._context(plan, result)
        if (not owner_evidence._amount(owner['market_price']) or owner['market_price'] != price
                or owner['currency'] != currency or owner['quote_date'] != quoted.isoformat()
                or owner['valuation_date'] != valued.isoformat()):
            raise _Gap('The shareholder paths use a different price, currency or date.')
        effective = date.fromisoformat(result.get('effective_valuation_date', result['valuation_date']))
        if not quoted <= effective <= valued:
            raise _Gap('The quote and effective DCF date do not support this comparison.')
        if len({r['ticker'] for r in (plan, result, owner) if 'ticker' in r}) > 1:
            raise _Gap('The issuer differs across the shareholder and operating records.')
        if set(owner['path_basis']) != set(weights):
            raise _Gap('Each path needs a stated basis.')
        for note in [owner['alternative'], owner['probability_basis'], *owner['path_basis'].values()]:
            owner_evidence._passage(note, 'assumptions', None)
        five, early = _horizon(price, quoted, weights, owner, 5)
        ten, full = _horizon(price, quoted, weights, owner, 10)
        if any(early[k] != full[k][:5] for k in weights):
            raise _Gap('The same case must use the same first five dividends at both horizons.')
        report = dict(status='computed', market_price=price, quote_date=str(quoted), currency=currency,
                      hurdle=owner['hurdle'], horizons={'5': five, '10': ten}, gaps=[])
        json.dumps(report, allow_nan=False)
        report['markdown'] = _render(report)
        return report
    except (KeyError, ValueError, ArithmeticError, TypeError, AttributeError) as exc:
        reason = str(exc) if isinstance(exc, _Gap) else 'The saved owner inputs could not be reconciled.'
        return dict(status='incomplete', gaps=[reason], horizons={}, markdown='Owner loss analysis is unavailable. '+reason)
