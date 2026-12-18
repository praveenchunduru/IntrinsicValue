"""Link selected strategic hypotheses to independently calculated valuation cases.

The selection is advisory. Missing tests stay visible to the reviewer and to
the research evaluation. A missing test never changes the locked forecast.
"""
from __future__ import annotations

import math
import re
from datetime import date


def _valid(value):
    return type(value) in (int, float) and math.isfinite(value)


def _differences(base, case):
    """First affected forecast year and cash flow, or a continuing-capital change."""
    fields = ('revenue_growth', 'ebit_margin', 'net_reinvestment', 'cash_operating_tax', 'nopat')
    before, after = base.get('cashflows'), case.get('cashflows')
    if not before or not after or len(before) != len(after):
        return None
    for a, b in zip(before, after):
        if a.get('year') != b.get('year'):
            return None
        changed = {k: [a[k], b[k]] for k in fields if _valid(a.get(k)) and _valid(b.get(k))
                   and not math.isclose(a[k], b[k], rel_tol=1e-10, abs_tol=1e-10)}
        if changed and all(_valid(x.get('fcff')) for x in (a,b)):
            return dict(year=a['year'], changes=changed, cash=[a['fcff'], b['fcff']])
    k = 'terminal_roic_applied'
    if (all(_valid(x.get(k)) and _valid(x.get('terminal_fcff')) for x in (base,case))
            and not math.isclose(base[k], case[k])):
        return dict(year='continuing', changes={k:[base[k],case[k]]},
                    cash=[base['terminal_fcff'],case['terminal_fcff']])
    return None


def _threshold(value):
    """Dates and reporting periods alone are not measured outcomes."""
    if not isinstance(value, str):
        return False
    value = re.sub(r'https?://\S+|\[S\d+(?:#[^\]]+)?\]', '', value, flags=re.I)
    value = re.sub(r'\b(?:19|20)\d{2}-\d{2}-\d{2}\b', '', value)
    value = re.sub(r'\b(?:Q[1-4]|H[12]|FY)\s*(?:20)?\d{0,2}\b', '', value, flags=re.I)
    value = re.sub(r'\b(?:19|20)\d{2}\b(?!%|[.,]\d)', '', value)
    # Identifiers, calendar labels and sample sizes are not decision thresholds.
    value = re.sub(r'(?i)\b(?:top|largest|first|last|sample of|form|item|section|page|study)\s*#?\d+\b', '', value)
    return bool(re.search(r'\d', value))


def trace(selection, result, primary_ids):
    """One computed, dated, economically distinct experiment per selected method."""
    from .strategy_library import catalog
    if not isinstance(selection, dict) or not selection.get('methods'):
        return []
    rows = []
    base = result['scenarios']['base']
    observations = result.get('monitoring') or []
    used = set()
    for name in selection['methods']:
        if not isinstance(name, str) or name not in catalog()['methods']:
            continue
        rec = dict(method=name, status='unresolved')
        rows.append(rec)
        matches = [x for x in observations if x.get('name') == 'strategy_' + name]
        if len(matches) != 1:
            rec['reason'] = 'Needs one dated observation with this method ID.'
            continue
        row = matches[0]
        refs = row.get('source_refs')
        if not (isinstance(refs, list) and refs and all(isinstance(r,str) and r in primary_ids for r in refs)):
            rec['reason'] = 'The observation lacks primary evidence.'
            continue
        try:
            as_of = max(date.fromisoformat(result[k]) for k in ('valuation_date', 'effective_valuation_date')
                        if result.get(k))
            future = date.fromisoformat(row['review_by']) > as_of
        except (TypeError, ValueError, KeyError):
            future = False
        observation = row.get('observation')
        if not future or not _threshold(row.get('threshold')) or not isinstance(observation, str) or not observation.strip():
            rec['reason'] = 'Needs an observation, a future review date and a measurable threshold.'
            continue
        key = row.get('counterfactual')
        case = (result.get('counterfactuals') or {}).get(key)
        path = (tuple(f.get('fcff') for f in case.get('cashflows', [])),
                case.get('terminal_fcff')) if case else None
        if not path or path in used:
            rec['reason'] = 'Needs a distinct operating counterfactual.'
            continue
        effect = _differences(base, case)
        old, new = base['per_share_value'], case.get('per_share_value')
        if (not effect or not _valid(new) or not _valid(old) or math.isclose(old, new)
                or row.get('direction') != ('raises_value' if new > old else 'lowers_value')):
            rec['reason'] = 'Missing economic change or inconsistent direction.'
            continue
        changed = (case.get('fixed_input_basis') or {}).get('changed_base_inputs', {})
        if (any(k in changed for k in ('wacc','terminal_growth'))
                or any(case.get(k) != base.get(k) for k in ('initial_rate','terminal_rate','terminal_growth'))
                or any(a.get('discount_rate') != b.get('discount_rate')
                       for a,b in zip(base['cashflows'],case['cashflows']))):
            rec['reason'] = 'Hold discount rates and long-run growth fixed to isolate the operating effect.'
            continue
        used.add(path)
        rec.update(status='measured', counterfactual=key, review_by=row['review_by'],
                   threshold=row['threshold'], source_refs=refs, base=old, alternative=new,
                   delta=new-old, **effect)
    return rows


def attach(state, result):
    """Rebuild the trace from this valuation even after a revision or consensus edit."""
    from .strategy import source_ids
    if not result or not result.get('scenarios'):
        return
    result.pop('strategy_effects',None)
    saved = state.get('strategy_selection')
    if not isinstance(saved,dict) or not isinstance(saved.get('methods'),list):
        return
    evidence = source_ids(state.get('sources'))
    rows = trace(saved, result, evidence)
    if rows:
        result['strategy_effects'] = rows


def lines(result, style, *, adaptive=True):
    """Use saved computed figures in the companion memo and detailed memo."""
    from .strategy_library import catalog
    from .memo_style import pct, fixed
    rows = result.get('strategy_effects') or []
    if not rows:
        return []
    labels = dict(revenue_growth='Sales growth', ebit_margin='Operating margin',
                  cash_operating_tax='Cash tax', nopat='After-tax operating profit',
                  net_reinvestment='Net investment', terminal_roic_applied='Return on new capital')
    authors = {r['url']:r['author'].split()[-1] for r in catalog()['works']}
    out = ['### What would change the forecast?', '']
    for row in rows:
        method = catalog()['methods'][row['method']]
        author = authors[method['sources'][0]]
        out.append('**' + author + ' · ' + row['method'].replace('_',' ') + '**')
        if row['status'] != 'measured':
            out += ['No quantified conclusion. ' + row['reason'],'']
            continue
        year = 'the continuing period' if row['year']=='continuing' else 'forecast year ' + str(row['year'])
        field = next(k for k in labels if k in row['changes'])
        fmt = pct if field in ('revenue_growth','ebit_margin','terminal_roic_applied') else style.amount
        a, b = row['changes'][field]
        refs = ' '.join('['+key+']' for key in row['source_refs'])
        before, after = row['cash']
        old_cash, new_cash = style.amount(before), style.amount(after)
        if adaptive and before != after and old_cash == new_cash:
            # Report the actual change when the level would round it away.
            old_cash, new_cash = [style.symbol+fixed(x, 2, True) for x in (before, after)]
            for scale, suffix in ((1e9,'B'), (1e6,'M'), (1e3,'K')):
                if abs(after-before) >= scale*.01:
                    old_cash, new_cash = [style.symbol+fixed(x/scale, 2, True)+suffix for x in (before, after)]
                    break
        out += [f"Review by {row['review_by']} · {row['threshold'].rstrip('.')} {refs}. "
                f"{labels[field]} moves from {fmt(a)} to {fmt(b)} in {year}. "
                f"Cash flow to the firm moves from {old_cash} to "
                f"{new_cash}. Value moves from {style.per_share(row['base'])} "
                f"to {style.per_share(row['alternative'])} per share.",'']
    return out + ['Each alternative starts from the same forecast. Do not add the changes together.']
