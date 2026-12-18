"""Challenge the investment behind every operating path, including the best opposing case."""
from __future__ import annotations

from copy import deepcopy
from datetime import date
import math

from . import cash_record, memo_style, owner_cash, valuation
from .resale import _amount, _positive, _same


def alternatives(rows, rate, count=3):
    """Two mutually exclusive ways to earn the comparison return.

    Keep annual spending OR keep each year's profit gain. Carry forward the
    revised profit level. Never cap a weak year at zero or apply both changes.
    """
    rate = _positive(rate)
    if type(count) is not int or not 0 < count < len(rows):
        raise ValueError('Include the opening year and complete investment window')
    start = _positive(rows[-count - 1]['nopat'])
    profit = prior = start
    fixed_spend, fixed_profit = [], []
    for row in rows[-count:]:
        gain = _amount(row['nopat']) - prior
        budget = _positive(row['net_reinvestment'])
        if (gain < 0 or row.get('phase', 'explicit') != 'explicit'
                or _amount(row.get('counted_fraction', 1)) != 1):
            raise ValueError('Declines, transitions and partial years need separate economics')
        prior = row['nopat']
        profit = _amount(profit + rate * budget)
        fixed_spend.append((profit, budget))
        fixed_profit.append((prior, _amount(gain / rate)))
    if prior == start:
        raise ValueError('No profit growth to fund')
    spent = math.fsum(i for _, i in fixed_spend)
    return dict(required=_amount((prior - start) / spent), gain=prior - start, spent=spent,
                extra_capital=math.fsum(i for _, i in fixed_profit) - spent,
                profit_change=profit - prior, fixed_spend=fixed_spend, fixed_profit=fixed_profit)


def ledger(case, path, research_shares=None):
    """Rebuild only the DCF and owner cash ledger. This is not an amended operating plan."""
    rows = case['cashflows']
    if case.get('steady_state_years') or not 0 < len(path) < len(rows):
        raise ValueError('A transition period needs a separate funding schedule')
    flows = list(rows[:-len(path)])
    for row, (profit, spend) in zip(rows[-len(path):], path):
        cash = _amount(profit - spend)
        ebit = _positive(row['ebit']) * profit / _positive(row['nopat'])
        margin = ebit / _positive(row['revenue'])
        if margin + (research_shares[len(flows)] if research_shares else 0) > 1 + 1e-12:
            raise ValueError('The expense budget cannot support research')
        revised_row = dict(row, nopat=profit, net_reinvestment=spend, fcff=cash, ebit=ebit,
                           cash_operating_tax=ebit - profit, ebit_margin=margin,
                           pv_fcff=cash * row['discount_factor'])
        if 'working_capital_change' in row:
            fixed = spend - row['working_capital_change']
            if fixed < 0:
                raise ValueError('The investment budget cannot fund working capital')
            revised_row['fixed_reinvestment'] = fixed
        flows.append(revised_row)
    # Hold the explicit and continuing tax rates separately. With revenue
    # fixed, the original dollar R&D addback enters once, never proportionally.
    before = case['terminal_nopat_before_rnd_addback']
    research = case['terminal_rnd_net_investment']
    _same(before + research, case['terminal_nopat'])
    spend = (case.get('terminal_rnd_addback') or {}).get('research_and_development', 0)
    if flows[-1]['ebit'] + spend > flows[-1]['revenue'] * (1 + 1e-12):
        raise ValueError('The margin cannot fund the reported research intensity')
    before *= flows[-1]['ebit'] / rows[-1]['ebit']
    scale = _positive(before + research) / _positive(case['terminal_nopat'])
    revised = dict(case, cashflows=flows, terminal_nopat_before_rnd_addback=before)
    for key in ('terminal_nopat', 'terminal_reinvestment', 'terminal_fcff',
                'terminal_enterprise_value', 'pv_terminal_value'):
        revised[key] = _amount(case[key] * scale)
    pv = math.fsum(row['pv_fcff'] for row in flows)
    ev = _amount(pv + revised['pv_terminal_value'])
    equity = _amount(case['equity_value'] + (ev - case['enterprise_value']))
    revised.update(pv_forecast_fcff=pv, enterprise_value=ev, equity_value=equity,
                   terminal_value_fraction=revised['pv_terminal_value']/ev if ev else None,
                   per_share_value=equity / _positive(case['diluted_shares']))
    return revised


def matched_operations(plan, sources, raw_facts=None):
    """Validate sales and operating profit even when there is no usable capital change."""
    from .pipeline import _digest
    source, rows = cash_record._history(plan, cash_record._sources(plan, sources), raw_facts)
    if not source or len(rows) < 2:
        raise ValueError('No matched operating history')
    sid = source['id']
    line = plan['reported_inputs']['operating_reference']
    income = line['lines']['operating_income']
    end = rows[-1]['end'].isoformat()
    if (not isinstance(income['source_refs'], list) or sid not in income['source_refs']
            or rows[-1]['start'].isoformat() != line['period']['start_date']
            or income['basis'] != 'reported' or line['currency'] != plan['currency']
            or end != line['period']['end_date']
            or end != plan['net_debt_bridge']['as_of']
            or source['evidence_sha256'] != _digest(source['data'])):
        raise ValueError('Reconcile operating and investment sources')
    _same(rows[-1]['revenue'], plan['actuals']['revenue'])
    _same(rows[-1]['operating_income'], income['value'])
    data = source['data']
    selected = date.fromisoformat(data['selection']['as_of'])
    if not rows[-1]['end'] <= selected <= date.fromisoformat(plan['valuation_date']):
        raise ValueError('Use only information known at valuation')
    for record in (data, source):
        if 'historical_baseline' not in record:
            continue
        saved = record['historical_baseline']['rows'][-5:]
        if len(saved) != len(rows[-5:]):
            raise ValueError('Inconsistent annual coverage')
        for r, original in zip(saved, rows[-5:]):
            if (r['fiscal_year_end'] != original['end'].isoformat() or r['currency'] != plan['currency']
                    or r.get('fiscal_year_start', original['start'].isoformat()) != original['start'].isoformat()):
                raise ValueError('Inconsistent annual period or currency')
            filed = r.get('filing_date')
            if filed is not None and not original['end'] <= date.fromisoformat(filed) <= selected:
                raise ValueError('Annual filing outside the selection window')
            for key in ('revenue', 'operating_income', 'invested_capital'):
                if r.get(key) is not None or original[key] is not None:
                    _same(r[key], original[key])
    return source, rows


def matched_history(plan, sources, raw_facts=None):
    """Use the cash record's same-period comparisons, never the return on legacy assets."""
    from .pipeline import reinvestment_reference
    source, rows = matched_operations(plan, sources, raw_facts)
    sid = source['id']
    tax = cash_record._tax(plan)
    reference = plan['reinvestment_reference']
    if (tax is None or len(rows) < 4 or reference['source_refs'] != [sid]
            or reference != reinvestment_reference([source], plan['actuals']['revenue'])
            or rows[-1]['end'].isoformat() != reference['fiscal_year_end']):
        raise ValueError('Reconcile the annual capital history')
    windows = list(cash_record._windows(rows[-5:], tax))
    if not windows or windows[-1]['end'] != rows[-1]['end']:
        raise ValueError('Missing fiscal years')
    return sid, tax, windows


def _returns(plan, owner, case, style):
    value = style.price(case['per_share_value'])
    if not owner:
        return value, None
    try:
        test = owner_cash.price(owner_cash.assumptions(plan, case), owner)
        row = test['horizons']['10']
        funded = test['funding'] > 0 or test['interim'] > .01
        clears = None if funded else row['entry'] >= plan['market_price'] * (1 - 1e-12)
        return f"{value} / {row['irr']:.2%}" + ('*' if funded else ''), clears
    except (ValueError, ArithmeticError, KeyError, IndexError, TypeError):
        return value + ' / unresolved', None


def definitions_for(plan):
    prepared, _, _ = valuation.materialize(deepcopy(plan))
    return valuation._validated(prepared)[1]


def study(plan, result, matched, owner=None):
    """Called only on the replayed valuation. Show both ends of the observed range."""
    sid, tax, history = matched
    rates = sorted({_positive(w['rate']) for w in history if w['rate'] is not None and w['rate'] > 0})
    if not rates:
        return None
    definitions = definitions_for(plan)
    style = memo_style.Style(plan['currency'])
    marks = ', '.join(w['years'] + ' at ' + (f"{w['rate']:.2%}" if w['rate'] is not None else 'n.m.')
                      for w in history)
    rows = ['| Case | Implied return | Historical test | Profit change at fixed spend | Extra spend at fixed profit | Original | Fixed spend | Fixed profit |',
            '|---|---:|---:|---:|---:|---:|---:|---:|']
    omitted, switches = [], []
    for group in ('scenarios', 'counterfactuals'):
        for name, case in result.get(group, {}).items():
            label = memo_style.dispute_name(name, result) if group == 'counterfactuals' else name.title()
            try:
                # Normalize observed returns to this case's own operating
                # tax rate. A tax change alone must not manufacture an edge.
                inputs = definitions[name] if group == 'scenarios' else case['effective_inputs']
                flows = case['cashflows']
                ratio = _positive(flows[-1]['nopat']) / _positive(flows[-1]['ebit'])
                for row in flows[-4:]:
                    _same(row['nopat'], _positive(row['ebit']) * ratio)
                for observed in rates:
                    rate = observed * ratio / (1 - tax)
                    test = alternatives(case['cashflows'], rate)
                    original, clears = _returns(plan, owner, case, style)
                    values = [original]
                    for policy in ('fixed_spend', 'fixed_profit'):
                        try:
                            changed = ledger(case, test[policy], inputs.get('rnd_share_path'))
                            value, revised = _returns(plan, owner, changed, style)
                            values.append(value)
                            if None not in (clears, revised) and revised != clears:
                                outcome = 'clears' if revised else 'misses'
                                switches.append(f"{label} at {rate:.2%} with {policy.replace('_', ' ')} now {outcome}")
                        except (ValueError, ArithmeticError, KeyError, IndexError, TypeError):
                            values.append('Infeasible')
                    rows.append(f"| {label} | {test['required']:.2%} | {rate:.2%} | "
                                f"{style.amount(test['profit_change'], True)} | "
                                f"{style.amount(test['extra_capital'], True)} | {' | '.join(values)} |")
            except (ValueError, ArithmeticError, KeyError, IndexError, TypeError):
                omitted.append(label)
    if len(rows) == 2:
        return None
    note = 'The final three columns give DCF value per share'
    if owner:
        note += (' and the annual ten-year resale return at the quote. The owner takes residual cash after '
                 'financing costs. An asterisk marks a need for outside or interim funds')
    text = ["The implied return is the increase in annual "
            "after-tax operating profit divided by net spending in the final three forecast years. Historical returns "
            f"use the change in invested capital and a {tax:.1%} operating tax rate [{sid}]. "
            f"The record shows {marks}. Overlapping periods share observations. The table restates each positive "
            "rate at the tax rate of the case under review.",
            note + '. Each comparison holds continuing economics and the opening balance sheet fixed.',
            '\n'.join(rows),
            "Fixed spending lets profit grow by the historical rate times each year’s budget. Fixed profit "
            "instead funds each annual gain at that rate. A negative spending difference means less investment. "
            "These are separate sensitivities. Older assets, acquisitions and lease accounting can affect "
            "the historical ratio. It cannot establish the return on the next project."]
    if switches:
        text.append(f"At the quote, the {owner['hurdle']:.1%} hurdle with a "
                    f"{owner['margin_of_safety']:.1%} discount changes outcome in these tests. "
                    + '. '.join(switches) + '. Cases that need additional funding are excluded from this comparison.')
    if any('Infeasible' in r for r in rows):
        text.append('An infeasible path cannot fund working capital or research, exceeds sales or fails to reconcile continuing cash.')
    if omitted:
        text.append("Cases outside this test include " + ', '.join(omitted) +
                    ". The calculation requires positive spending, rising or flat annual profit with a net gain, "
                    "three full years and a consistent basis for continuing profit.")
    return dict(id='model-growth-budget', title='How much capital the operating cases require',
                text='\n\n'.join(text))
