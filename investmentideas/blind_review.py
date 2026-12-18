"""Assign a blind operating-memo rebuild or seal the returned calculation offline.

The coordinator keeps the write-once receipts beside the frozen edition.
The reader gets only the assignment until the calculation is committed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re

from . import report_eval as ev

# Give every reader the same calculation rules. Keep these separate from the
# author's commentary and include them in the receipt for the assigned inputs.
CONVENTIONS = {
    'scope': 'Calculate two enterprise DCFs, base and one named dispute. Use base operations alone for all '
             'owner cash flows, annual_return and entry. Use aggregate currency units for the forecast and '
             'terminal present values. Use per-share currency units for prices, dividends and sale. Submit '
             'undiscounted receipts at each trial, annual rates as fractions and full working precision.',
    'rates': 'Use market equity and gross debt including finance leases. The leverage factor is '
             '1 + (1 - marginal tax rate) × debt/equity. For a historical equity beta, divide by that '
             'factor and by 1 - cash/(equity + debt). For sector betas use the weighted average. '
             'Multiply asset beta by the leverage factor. Combine the risk-free rate plus levered beta '
             'times the equity premium and the after-tax debt cost using market weights. A house_hurdle '
             'rate basis uses the supplied constant hurdle instead.',
    'glide_to_market_v1': 'In a ten-year forecast hold initial WACC through year 5, then interpolate linearly '
                          'to the terminal-beta WACC in year 10. For longer forecasts glide over the final '
                          'five years. If terminal growth is absent, use the risk-free rate. A dispute WACC '
                          'replaces the entire path, including the terminal rate.',
    'forecast': 'Apply one dispute to the base. From EBIT deduct tax on positive EBIT and the change '
                'in sales divided by sales-to-capital. Deduct incremental working capital separately only '
                'when a working_capital_ratio is given. Discount year-end cash flows from the valuation date.',
    'terminal': 'Use final-year revenue and margin at the terminal tax rate (defaulting to the forecast tax '
                'rate). Add back net R&D if provided, using six-year straight-line amortization at steady '
                'growth. Capitalize this NOPAT × (1 - growth/ROIC) / (terminal WACC - growth).',
    'timing': 'Let s be days elapsed from the fiscal anchor to valuation divided by days in that fiscal '
              'year, or zero without a stub. Count only 1 - s of first-year cash and discount it for '
              '1 - s years. Each purchase anniversary blends fiscal cash flows with weights 1 - s for '
              'the current year and s for the next, including the continuing stream.',
    'owners': 'Apply marginal tax to interest on gross debt including finance leases less risk-free interest on selected cash. '
              'Credit separate nonoperating investments at the same after-tax cash rate, outside operating profit. '
              'Pay elapsed surplus to prior holders and fund elapsed losses from cash then debt. Distribute residual '
              'cash after investment, net interest and the investment income credit on each anniversary. '
              'Finance a deficit at the remaining equity mark less the deficit, divided by opening shares. '
              'The flat issue price cap and zero investment yield are separate stresses.',
    'sale': 'After the last distribution, value the remaining enterprise cash flows at that anniversary. '
            'Subtract rolled net debt and other claims, add nonoperating assets and divide by closing shares. '
            'Count each lease claim once.',
    'entry': 'Solve the annual return on distributions and sale at the quote. Repeat the cash flows at the '
             'price earning the hurdle. Apply the buffer once to that hurdle PV by multiplying by '
             '1 - margin_of_safety.',
}


def _digest(value):
    data = json.dumps(value, sort_keys=True, allow_nan=False, separators=(',', ':'))
    return hashlib.sha256(data.encode()).hexdigest()


def _inputs(plan, record):
    """Limit the handoff to calculation inputs. Never export memo prose, results or run state."""
    from . import operating, valuation
    from .rates import _REQUIRED, _OPTIONAL

    def select(source, fields):
        return {key: source[key] for key in sorted(fields) if key in source}

    # Consolidate product forecasts without calculating a valuation. A dispute
    # on product mix can change both the aggregate margin and the R&D share.
    prepared, model = operating.apply(plan)
    fields = valuation.FORECAST_FIELDS + valuation.OPTIONAL_FORECAST_FIELDS

    def paths(spec, detail):
        values = select(spec, ('growth_rates', 'ebit_margins'))
        if detail and spec.get('rnd_basis') == 'plan_rnd_line':
            shares = valuation._plan_rnd_shares(detail['cashflows'])
            if shares is not None:
                values['rnd_share_path'] = shares
        return values

    scenarios = {}
    for name in valuation.SCENARIOS:
        spec = prepared['scenarios'][name]
        scenarios[name] = select(spec, fields)
        if model:
            scenarios[name].update(paths(spec, model['scenarios'][name]))
    disputes = {}
    for row in record['cruxes']:
        case = row['case']
        overrides = plan['counterfactuals'][case]
        changed = {}
        if 'operating_overrides' in overrides:
            spec, detail = operating.derive_counterfactual(plan, overrides['operating_overrides'])
            changed = paths(spec, detail)
        changed.update(select(overrides, fields))
        disputes[case] = changed

    owner = record['owner']
    rates = plan.get('discount_rate', {})
    rate_inputs = select(rates, ('as_of', 'basis', 'term_structure', 'lease_convention'))
    for key, row in select(rates, _REQUIRED + _OPTIONAL).items():
        rate_inputs[key] = select(row, ('observed_at', 'value'))
        if key == 'unlevered_beta' and row.get('calculation') == 'historical_issuer_cash_corrected':
            rate_inputs[key].update(select(row, ('historical_equity_beta', 'calculation')))
        if key == 'unlevered_beta' and row.get('calculation') == 'bottom_up_sector_weighted':
            rate_inputs[key]['calculation'] = row['calculation']
            rate_inputs[key]['sectors'] = [select(s, ('weight', 'cash_corrected_unlevered_beta'))
                                           for s in row['sectors']]
    bridge = plan.get('net_debt_bridge', {})
    return dict(
        ticker=record['ticker'], currency=plan['currency'], valuation_date=plan['valuation_date'],
        quote_date=owner['quote_date'],
        timing=select(plan.get('valuation_timing', {}), ('anchor_date', 'convention')),
        actuals=select(plan['actuals'], valuation.KNOWN_ACTUAL_KEYS),
        net_debt_bridge=select(bridge, ('as_of', 'debt', 'selected_cash_and_nonoperating_investments',
                                        'finance_leases_included_in_net_debt')),
        scenarios=scenarios, disputes=disputes, discount_rate=rate_inputs, conventions=dict(CONVENTIONS),
        market_price=plan['market_price'], hurdle=owner['hurdle'], margin_of_safety=owner['margin_of_safety'],
        governing_years=record['owner_model']['governing_years'])


def _assignment(folder, author, reviewer):
    names = {ev.reviewer_id(name) for name in (author, reviewer)}
    if len(names) != 2 or '' in names:
        raise ValueError('Assign a distinct author and reviewer before handing out inputs')
    snap = ev.snapshot(folder, 'operating', 'memo.md')
    record = ev.load(folder, 'standard.json', {})
    if not record.get('economic_link'):
        raise ValueError('A blind owner rebuild requires a linked initiation')
    inputs = _inputs(ev.load(folder, 'assumptions.json', {}), record)
    if ev.snapshot(folder, 'operating', 'memo.md') != snap:
        raise ValueError('Edition changed during assignment')
    return dict(snapshot=snap, author=author, reviewer=reviewer, inputs=inputs)


def _path(folder, assignment, step):
    # Only hashes enter the path, and no sheet controls the receipt directory.
    root = folder.resolve().parent / ('.blind-review-' + assignment['snapshot'])
    if root.is_symlink():
        raise ValueError('Linked review receipt directory')
    return root / (_digest(ev.reviewer_id(assignment['reviewer'])) + '.' + step)


def _store(path, digest):
    path.parent.mkdir(mode=0o700, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400)
    except FileExistsError:
        raise ValueError('This reviewer already has a receipt for this step') from None
    with os.fdopen(fd, 'wb') as stream:
        stream.write(digest.encode('ascii'))


def _verify(path, digest):
    if (path.is_symlink() or not path.is_file() or path.stat().st_size != 64
            or path.read_bytes() != digest.encode('ascii')):
        raise ValueError('Missing or mismatched coordinator receipt')


def prepare(folder, author, reviewer):
    assignment = _assignment(folder, author, reviewer)
    _store(_path(folder, assignment, 'assigned'), _digest(assignment))
    return dict(assignment, rebuild=dict(
        method='', case='', base=None, case_value=None, years=None, annual_return=None, entry=None,
        base_pv=dict(forecast=None, terminal=None), case_pv=dict(forecast=None, terminal=None),
        market_dividends=[], market_sale=None, hurdle_dividends=[], hurdle_sale=None))


def _validate(inputs, work):
    """Check the reviewer's own arithmetic, without comparing with the memo before sealing."""
    years = work['years']
    words = re.findall(r'[^\W\d_]+', ev.reviewer_id(work['method']))
    if len(set(words)) < 8 or work['case'] not in inputs['disputes']:
        raise ValueError('Describe the calculation method and choose one listed dispute')
    if type(years) is not int or years != inputs['governing_years']:
        raise ValueError('Use the governing horizon')
    actuals = inputs['actuals']
    shares = actuals['shares_outstanding'] + actuals.get('dilutive_shares', 0)
    adjustment = actuals.get('nonoperating_assets', 0) - actuals['net_debt'] - actuals['other_equity_claims']
    for key, field in (('base', 'base_pv'), ('case_value', 'case_pv')):
        forecast, terminal = work[field]['forecast'], work[field]['terminal']
        if (not all(ev.finite(v) for v in (forecast, terminal, work[key]))
                or abs((forecast + terminal + adjustment) / shares - work[key]) > .005001):
            raise ValueError('Reconcile forecast and terminal PV through claims and diluted shares')

    rate = work['annual_return']
    if not ev.finite(rate) or rate <= -1 or not ev.finite(work['entry']) or work['entry'] <= 0:
        raise ValueError('Supply a finite return above -100% and a positive entry')

    def pv(discount, trial):
        dividends, sale = work[trial + '_dividends'], work[trial + '_sale']
        if (not isinstance(dividends, list) or len(dividends) != years
                or not all(ev.finite(v) and v >= 0 for v in [sale, *dividends])):
            raise ValueError('Supply annual distributions and sale for each trial at the governing horizon')
        receipts = math.fsum(d / (1 + discount)**t for t, d in enumerate(dividends, 1))
        return receipts + sale / (1 + discount)**years

    # At most half a basis point of rounding in the submitted IRR.
    quote = inputs['market_price']
    if (pv(rate + .00005001, 'market') > quote + .005001 or
            (rate - .00005001 > -1 and pv(rate - .00005001, 'market') < quote - .005001)):
        raise ValueError('The stated return does not discount the market-trial receipts to the quote')
    entry = pv(inputs['hurdle'], 'hurdle') * (1 - inputs['margin_of_safety'])
    if not math.isfinite(entry) or abs(entry - work['entry']) > .005001:
        raise ValueError('Reconcile the buffered entry with the hurdle-trial receipts')


def _receipt(folder, response, *, with_inputs=True):
    assignment = _assignment(folder, response['author'], response['reviewer'])
    _verify(_path(folder, assignment, 'assigned'), _digest(assignment))
    if (response['snapshot'] != assignment['snapshot'] or
            (with_inputs and _digest(response['inputs']) != _digest(assignment['inputs']))):
        raise ValueError('Changed assignment or edition')
    _validate(assignment['inputs'], response['rebuild'])
    return _path(folder, assignment, 'committed'), _digest([assignment, response['rebuild']])


def commit(folder, response):
    path, digest = _receipt(folder, response)
    _store(path, digest)
    return digest


def reveal(folder, response):
    path, digest = _receipt(folder, response)
    _verify(path, digest)
    return dict(author=response['author'], reviewer=response['reviewer'], rebuild=response['rebuild'],
                snapshot=response['snapshot'], commitment=digest)


def compare(folder, sheet, record, result):
    """Recheck the separate receipt and flag material differences after disclosure."""
    path, digest = _receipt(folder, sheet, with_inputs=False)
    _verify(path, digest)
    if digest != sheet['commitment']:
        raise ValueError('Review does not match the sealed calculation')
    work = sheet['rebuild']
    row = record['economic_link']['horizons'][str(work['years'])]
    expected = dict(base=result['scenarios']['base']['per_share_value'],
                    case_value=result['counterfactuals'][work['case']]['per_share_value'],
                    entry=row['entry'], annual_return=row['irr'])
    gaps = {k: work[k] - v for k, v in expected.items()}
    outside = [k for k, v in expected.items()
               if abs(gaps[k]) > (.0025 if k == 'annual_return' else max(.01, abs(v) * .03))]
    # Equal headline totals can hide offsetting errors in the two stages of a DCF.
    for key, case in (('base_pv', result['scenarios']['base']),
                      ('case_pv', result['counterfactuals'][work['case']])):
        for part, source in (('forecast', 'pv_forecast_fcff'), ('terminal', 'pv_terminal_value')):
            component = key + '/' + part
            gaps[component] = work[key][part] - case[source]
            if abs(gaps[component]) > max(1, abs(case[source]) * .10):
                outside.append(component)
    # Payout and dilution conventions can trade cash today for a smaller final sale.
    # Keep that split visible even when the IRR and hurdle price agree.
    for key, source in (('market_sale', 'sale'), ('hurdle_sale', 'ceiling_sale')):
        gaps[key] = work[key] - row[source]
        if abs(gaps[key]) > max(.01, abs(row[source]) * .25):
            outside.append(key)
    # Detect offsetting changes between years, separately from a net shift
    # between dividends and resale. Use the model's discount rate for both paths.
    years = work['years']
    market = [r['dividend'] for r in record['economic_link']['years'][:years]]
    for key, model, rate, sale in (
            ('market_dividends', market, row['irr'], row['sale']),
            ('hurdle_dividends', row['ceiling_dividends'], record['owner']['hurdle'], row['ceiling_sale'])):
        if (not isinstance(model, list) or len(model) != years
                or not all(ev.finite(d) and d >= 0 for d in model)):
            raise ValueError('Missing or invalid annual model distributions')
        changes = []
        value = sale / (1 + rate)**years
        for year, (actual, expected_cash) in enumerate(zip(work[key], model), 1):
            delta = actual - expected_cash
            gaps[f'{key}/{year}'] = delta
            factor = (1 + rate)**year
            value += expected_cash / factor
            changes.append(delta / factor)
        # Count the dollars moved just once, regardless of the years involved.
        moved = min(math.fsum(max(0, d) for d in changes), math.fsum(max(0, -d) for d in changes))
        if moved > max(.01, value * .03):
            outside.append(key)
    # Even a small difference can change the decision or reverse the operating challenge.
    for key, threshold in (('entry', result['market_price']), ('annual_return', record['owner']['hurdle'])):
        if (work[key] >= threshold) != (expected[key] >= threshold) and key not in outside:
            outside.append(key)
    if ((work['case_value'] - work['base']) * (expected['case_value'] - expected['base']) <= 0
            and 'case_value' not in outside):
        outside.append('case_value')
    return dict(commitment=digest, method=work['method'], case=work['case'],
                reviewer_minus_model=gaps, unresolved=outside)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--author')
    parser.add_argument('--reviewer')
    parser.add_argument('--commit', type=Path, help='Seal a completed assignment before sharing the memo')
    args = parser.parse_args()
    try:
        if args.commit:
            if args.author or args.reviewer:
                raise ValueError('Use the author and reviewer assigned before the calculation')
            result = commit(args.folder, json.loads(args.commit.read_text(encoding='utf-8')))
        else:
            result = prepare(args.folder, args.author, args.reviewer)
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ArithmeticError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
