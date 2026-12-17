"""Initiation review of a frozen forecast. These checks never change valuation inputs.

The digest detects drift between an accepted plan and a later replay. It does
not authenticate the planner. Source matches establish provenance only. The
reviewer still has to judge whether the cited observation supports the forecast.
"""
from __future__ import annotations

from difflib import SequenceMatcher
import hashlib
import json
import math
import re

from . import base_rates, memo_style, risk_review, valuation

BINDING = 'forecast_binding_sha256'
# Review thresholds, separate from the operating model's hard ceilings.
VALUE_TOLERANCE = .05
GROWTH_PERCENTILE = 75
PEAK = 'base_margin_held_at_reported_peak'
COUNTRY = valuation.COUNTRY_RISK_ROW
EVIDENCE = {
    'terminal_return': r'\b(?:roic|roiic|roce|returns? on (?:(?:new|incremental|invested) )?capital|reinvestment|invested capital)\b',
    'terminal_fade': r'\b(?:roic|roiic|roce|returns? on (?:(?:new|incremental|invested) )?capital|reinvestment|invested capital)\b',
    'margin_decline': r'\b(?:margins?|profit|costs?|expenses?|mix|efficiency)\b',
    'peak_margin': r'\b(?:margins?|profit|costs?|expenses?|mix|efficiency)\b',
    'country_risk': r'\b(?:countries|country|currency|foreign|international|geograph\w*|regional|domestic)\b',
    'growth': r'\b(?:sales|revenue|volume|growth|units|prices?|pricing)\b',
}


def _mapping(item):
    return item if isinstance(item, dict) else {}


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _explanation(plan, name):
    text = {key: _mapping(plan.get(key)).get(name) for key in
            ('scenario_rationales', 'capital_efficiency_basis', 'margin_continuity_basis')}
    if name == 'base':
        text['forecast_evidence'] = plan.get('forecast_evidence')
    return text


def _digests(plan, sources):
    """Bind each proposal to its own scenario, including segment-driven forecasts."""
    model = _mapping(plan.get('operating_model'))
    common = {k: v for k, v in model.items() if k != 'scenarios'}
    catalog = {s['id']: s for s in sources if isinstance(s.get('id'), str)}
    fingerprints = {}
    def fingerprint(ref):
        if ref not in fingerprints:
            source = catalog.get(ref, {})
            material = [source.get(k) for k in ('kind','source_tier','url','evidence_sha256','data')]
            raw = json.dumps(material,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':'))
            fingerprints[ref] = hashlib.sha256(raw.encode()).hexdigest()
        return fingerprints[ref]
    digests = {}
    for name in valuation.SCENARIOS:
        explanation = _explanation(plan, name)
        refs = set(re.findall(r'\[(S\d+)\]', json.dumps(explanation)))
        for record in _mapping(explanation.get('forecast_evidence')).values():
            sid = _mapping(record).get('source_ref')
            if isinstance(sid, str):
                refs.add(sid)
        payload = dict(name=name, scenario=plan['scenarios'][name], explanation=explanation,
                       components=common, operating=_mapping(model.get('scenarios')).get(name),
                       actuals=plan['actuals'], discount_rate=plan.get('discount_rate'),
                       valuation_date=plan.get('valuation_date'), timing=plan.get('valuation_timing'),
                       evidence={ref: fingerprint(ref) for ref in refs})
        if name == 'base':
            payload['disputes'] = plan.get('counterfactuals')
            payload['references'] = {k: plan.get(k) for k in
                                     ('cost_path_reference', 'reinvestment_reference', 'country_risk_reference','terminal_return_reference')}
        raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
        digests[name] = hashlib.sha256(raw.encode()).hexdigest()
    return digests


def capture(plan, sources, prior=None):
    """Called on acceptance only. Revaluation and resume must never renew a digest."""
    if BINDING in plan and (not prior or plan[BINDING] != prior.get(BINDING)):
        return
    digests = _digests(plan, sources)
    if prior:
        # A review correction that copies the explanation cannot silently
        # transfer it to changed numbers. Leave that scenario open for review.
        old = _mapping(prior.get(BINDING))
        for name in valuation.SCENARIOS:
            def vocabulary(version):
                rationale = _mapping(version.get('scenario_rationales')).get(name)
                return re.findall(r'\w+', str(rationale or '').casefold())
            # A blank edit, changed citation or unrelated supporting field
            # cannot by itself refresh the provenance of a changed forecast.
            diff = SequenceMatcher(None,vocabulary(prior),vocabulary(plan),autojunk=False)
            added = sum(j2-j1 for tag,_,_,j1,j2 in diff.get_opcodes() if tag!='equal')
            if name in old and added < 3:
                digests[name] = old[name]
    plan[BINDING] = digests


def _ranges(plan, result):
    """Read applied margins and growth, including those computed from product lines."""
    paths = {}
    for name in valuation.SCENARIOS:
        case = result['scenarios'][name]
        rows = [r for r in case['cashflows'] if r.get('phase', 'explicit') == 'explicit']
        spec = plan['scenarios'][name]
        paths[name] = {
            'margin': [r['ebit_margin'] for r in rows],
            'growth': [r['revenue_growth'] for r in rows],
            'capital': valuation._sales_to_capital_ratios(spec['sales_to_capital'], len(rows), name),
            'tax': [spec['tax_rate']],
        }
    labels = dict(margin='EBIT margin', growth='sales growth', capital='sales-to-capital', tax='tax rate')
    for key, label in labels.items():
        series = [paths[name][key] for name in valuation.SCENARIOS]
        if len({len(path) for path in series}) != 1:
            raise ValueError('Scenarios have different explicit forecast lengths')
        for year, (bear, base, bull) in enumerate(zip(*series), 1):
            lo, hi = sorted((bear, bull))
            if not lo - 1e-9 <= base <= hi + 1e-9:
                when = '' if key == 'tax' else f' in year {year}'
                fmt = '.3f' if key == 'capital' else '.2%'
                yield key + ' range', (f'Base {label}{when} is {base:{fmt}}, outside the bear and bull '
                                      f'range of {lo:{fmt}} to {hi:{fmt}}. Reconcile the three paths.')
                break


def _cited(text, timely, primary):
    if not isinstance(text, str) or len(text.strip()) < 40:
        return False
    refs = set(re.findall(r'\[(S\d+)\]', text))
    return refs <= timely and bool(refs & primary)


def _supported(plan, key, sources, primary):
    """Match a measured observation in a checksummed primary excerpt."""
    from .pipeline import _digest
    record = _mapping(_mapping(plan.get('forecast_evidence')).get(key))
    sid, quote, reason = (record.get(k) for k in ('source_ref', 'observation', 'mechanism'))
    if (not isinstance(sid, str) or sid not in primary or not isinstance(quote, str)
            or len(quote.strip()) < 30 or not risk_review._measured(quote) or not re.search(EVIDENCE[key], quote, re.I)
            or not isinstance(reason, str) or len(reason.strip()) < 40
            or not re.search(EVIDENCE[key], reason, re.I) or len(set(reason.casefold().split())) < 7):
        return False
    source = next(s for s in sources if s['id'] == sid)
    data = _mapping(source.get('data'))
    if source.get('evidence_sha256') != _digest(data):
        return False
    for item in data.get('excerpts') or ():
        text = item if isinstance(item, str) else _mapping(item).get('text')
        if isinstance(text, str) and ' '.join(quote.split()) in ' '.join(text.split()):
            return True
    return False


def _continuity(plan, result, timely, primary, supported):
    # Recompute from the plan and cash flows. Stored diagnostic rows can be
    # absent (valuation.evaluate) or stale after a hand edit.
    from . import pipeline
    cost = pipeline.cost_path_continuity(plan, result)
    if cost:
        case = cost['scenarios']['base']
        if not case['within_band']:
            yield 'margin ceiling', (f"Final base margin {case['final_ebit_margin']:.2%} exceeds the "
                                     f"planner ceiling of {case['ceiling']:.2%}.")
        peak = cost['max_operating_margin']
        high = max(row['ebit_margin'] for row in result['scenarios']['base']['cashflows']
                   if row.get('phase', 'explicit') == 'explicit')
        if high > peak + 1e-9 and 'peak_margin' not in supported:
            yield 'peak evidence', (f'Base margin reaches {high:.2%} against a reported peak of {peak:.2%}. '
                                    'Supply a primary passage and mechanism in forecast_evidence.peak_margin.')
        recent = _mapping(plan.get('cost_path_reference'))
        trough = recent.get('min_operating_margin')
        latest = _mapping(recent.get('latest_run_rate')).get('operating_margin')
        low = min(row['ebit_margin'] for row in result['scenarios']['base']['cashflows']
                  if row.get('phase','explicit') == 'explicit')
        if _finite(trough) and low < trough-1e-9 and 'margin_decline' not in supported:
            yield 'trough evidence', (f'Base margin falls to {low:.2%}, below the reported low of {trough:.2%}. '
                                      'Support the deterioration in forecast_evidence.margin_decline.')
        if _finite(latest):
            # The three-point test also applies to a drop that stays above
            # a historic trough, and to recoveries below a former peak.
            for level, key, label in ((high, 'peak_margin', 'expansion'), (low, 'margin_decline', 'decline')):
                change = (level-latest)*(1 if label=='expansion' else -1)
                if change >= .03-1e-9 and key not in supported:
                    yield 'margin '+label, (f'Base margin of {level:.2%} differs from the recent {latest:.2%} '
                                           f'by at least three points. Support the change in forecast_evidence.{key}.')
    for key, diagnostic, message in (
        ('margin continuity', pipeline.forecast_continuity, 'Year-one base margin leaves the reported band'),
        ('capital continuity', pipeline.reinvestment_continuity, 'Base reinvestment leaves the reported band'),
    ):
        check = diagnostic(plan, result)
        case = (check or {}).get('scenarios', {}).get('base', {})
        if case.get('within_band') is False and not _cited(case.get('stated_basis'), timely, primary):
            yield key, message + ' without a primary source in its continuity explanation.'
    rates = base_rates.compare(plan, result) or {}
    for horizon, row in rates.get('scenarios', {}).get('base', {}).items():
        position = row.get('percentile')
        if position is None and row.get('percentile_bounds'):
            position = row['percentile_bounds'][0]
        if _finite(position) and position > GROWTH_PERCENTILE and 'growth' not in supported:
            yield 'growth evidence', (f"Base {horizon}-year sales growth of {row['compound_growth']:.2%} exceeds "
                                      f"the {GROWTH_PERCENTILE}th percentile for comparable starting sales. "
                                      "Supply a primary passage and mechanism in forecast_evidence.growth.")
            break


def _panel(result):
    rows = (result.get('convention_panel') or {}).get('rows', [])
    panel = {row['name']: row for row in rows}
    if len(rows) != len(panel):
        raise ValueError('Duplicate sensitivity in the valuation panel')
    return panel


def reprice_return(base, target, terminal_value):
    """Reprice all investment after the explicit forecast, including late funding."""
    change = (terminal_value - base['terminal_enterprise_value'])*base['cashflows'][-1]['discount_factor']
    # Some forecasts end before the glide path. Investment in the intervening
    # years is proportional to 1/ROIC, including catch-up and financing cost.
    change += math.fsum(row['net_reinvestment'] * (1-base['terminal_roic_applied']/target)
                        * row['discount_factor'] for row in base['cashflows']
                        if row.get('phase') == 'steady_state')
    value = base['per_share_value'] + change/base['diluted_shares']
    return value if math.isfinite(value) else None


def _steady_state(base):
    """Hold the tax, profit, timing and growth path fixed. Change only terminal ROIC."""
    rate = base.get('terminal_rate')
    if rate is None:
        # Unversioned DCFs have one rate and no stub. Infer it from the ledger.
        rate = 1/base['cashflows'][0]['discount_factor'] - 1
    applied = base['terminal_roic_applied']
    if not _finite(rate) or rate <= 0 or not _finite(applied):
        raise ValueError('Check terminal return and cost of capital')
    return applied, rate, reprice_return(base,rate,base['terminal_nopat']/rate)


def _return_bridge(record, applied):
    """Require both ends of the analyst's bridge to appear in the explanation."""
    def percentages(key):
        pattern = r'(?<![\d.])([+-]?\d+(?:\.\d+)?)\s*(?:%|percent\b)'
        return {float(rate)/100 for rate in re.findall(pattern,record.get(key,''),re.I)}
    observed = percentages('observation')
    discussed = percentages('mechanism')
    return (bool(observed & discussed) and
            any(math.isclose(x,applied,rel_tol=0,abs_tol=.00005) for x in discussed))


def _terminal_issue(plan, result, supported):
    base = result['scenarios']['base']
    applied, rate, neutral = _steady_state(base)
    value = base['per_share_value']
    if neutral is None:
        yield 'terminal return', 'Resolve the nonfinite cost-of-capital sensitivity before relying on the base value.'
        return
    history = _mapping(plan.get('terminal_return_reference'))
    median = history.get('median_return_on_capital')
    fade = _mapping(_mapping(plan.get('forecast_evidence')).get('terminal_fade'))
    if (_finite(median) and abs(median-applied) >= .03-1e-9 and
            not ('terminal_fade' in supported and _return_bridge(fade,applied)
                 and f'{median:.2%}' in fade['mechanism'])):
        yield 'terminal fade', (f'The reported median return on capital is {median:.2%}. The model assumes '
                                f'{applied:.2%} on new capital after the forecast. Explain the duration and '
                                'competitive mechanism in forecast_evidence.terminal_fade with primary evidence.')
    if abs(value-neutral) <= abs(value)*VALUE_TOLERANCE + 1e-9:
        return
    record = _mapping(_mapping(plan.get('forecast_evidence')).get('terminal_return'))
    roic = record.get('applied_roic')
    if ('terminal_return' in supported and _finite(roic)
            and math.isclose(roic,applied,rel_tol=0,abs_tol=1e-8) and _return_bridge(record,applied)):
        return
    yield 'terminal return', (f'The model assumes new capital earns {applied:.2%} in perpetuity. Earning its {rate:.2%} cost '
                              f'instead changes value from {value:,.2f} to {neutral:,.2f} per share. '
                              'Reconcile applied_roic and primary evidence in forecast_evidence.terminal_return.')


def _policies(plan, result, supported):
    """Check both directions from equity value, without trusting a saved delta."""
    panel = _panel(result)
    base = result['scenarios']['base']
    value = base['per_share_value']
    peak = (plan.get('cost_path_reference') or {}).get('max_operating_margin')
    cap = _finite(peak) and peak > 0 and any(r['ebit_margin'] > peak for r in base['cashflows'])
    premium = (plan.get('country_risk_reference') or {}).get('status') == 'calculated'
    for name, key, applies in ((COUNTRY, 'country_risk', premium), (PEAK, 'peak_margin', cap)):
        label = key.replace('_', ' ')
        row = panel.get(name, {})
        alternative = row.get('per_share_value')
        if row.get('status') != 'calculated' or not _finite(alternative):
            if applies or row.get('status') in ('fragile_spread', 'not_calculated'):
                yield label, f'Resolve the missing or fragile {label} sensitivity before relying on the base value.'
            continue
        if any(row.get(k) != v for k, v in valuation._value_change(alternative, value).items()):
            yield label, f'The {label} sensitivity does not reconcile to base. Recompute the valuation.'
        elif key not in supported and abs(alternative - value) > abs(value) * VALUE_TOLERANCE + 1e-9:
            yield label, (f'The {label} sensitivity changes value from {value:,.2f} to {alternative:,.2f} '
                          f'per share, beyond the {VALUE_TOLERANCE:.0%} review threshold. '
                          f'Justify the base policy in forecast_evidence.{key} with primary evidence.')


def issues(plan, result, sources):
    """Stable initiation findings. A missing historical digest cannot be backfilled by replay."""
    try:
        timely, primary = risk_review._primary(sources, plan['valuation_date'])
    except (KeyError, TypeError, ValueError, AttributeError):
        timely, primary = set(), set()
    findings = []
    try:
        saved = _mapping(plan.get(BINDING))
        if not saved:
            findings.append(('binding', 'The original forecast has no saved digest linking rationales and inputs.'))
        current = _digests(plan, sources)
        for name, digest in current.items():
            if saved and saved.get(name) != digest:
                findings.append(('binding/' + name, f'Reconcile the {name} inputs, rationale and cited records '
                                 'with the accepted forecast digest.'))
            if not _cited(_mapping(plan.get('scenario_rationales')).get(name), timely, primary):
                findings.append(('rationale/' + name, f'Provide a {name} rationale citing timely primary evidence.'))
        supported = {key for key in EVIDENCE if saved.get('base') == current['base']
                     and _supported(plan, key, sources, primary)}
        findings.extend(_ranges(plan, result))
        findings.extend(_continuity(plan, result, timely, primary, supported))
        findings.extend(_policies(plan, result, supported))
        findings.extend(_terminal_issue(plan, result, supported))
    except (KeyError, TypeError, ValueError, AttributeError, ArithmeticError, IndexError):
        findings.append(('inputs', 'Cannot reconcile forecast inputs, reference data and scenario paths.'))
    return findings


def lines(plan, result, sources):
    """Separate one-at-a-time tests, with the issuer's own value and price as the anchor."""
    base = result['scenarios']['base']
    value, price = base['per_share_value'], result.get('market_price')
    index = (result.get('index_benchmark') or {}).get('value_to_price')
    output = []
    if _finite(index) and index > 0 and _finite(price) and price > 0:
        ratio = value / price
        output.append(f'Base value is {ratio:.2f}× the quote. The same method values a stylized S&P 500 at '
                      f'{index:.2f}× its price. The company’s value-to-price ratio is {ratio/index:.2f}× the index ratio.')
    else:
        output.append('The model lacks a comparable index value-to-price ratio.')
    money = memo_style.Style(plan['currency']).price
    panel = _panel(result)
    reference = plan.get('cost_path_reference') or {}
    peak = reference.get('max_operating_margin')
    ceiling = (reference.get('final_year_margin_ceilings') or {}).get('base')
    policies = ['The base discount rate excludes a separate country premium.']
    if _finite(ceiling) and _finite(peak):
        latest = (reference.get('latest_run_rate') or {}).get('operating_margin')
        anchor = max(peak, latest) if _finite(latest) else peak
        final = base['cashflows'][-1]['ebit_margin']
        policies.append(f'Base EBIT margin ends at {final:.2%} against a reported annual peak of {peak:.2%}. '
                        f'The {ceiling:.2%} ceiling allows {(ceiling-anchor)*100:.2f} points above '
                        + (f'the latest {anchor:.2%} run rate.' if anchor > peak else 'that peak.'))
    else:
        policies.append('No reported peak sets a final margin ceiling.')
    tests = []
    applied, rate, neutral = _steady_state(base)
    if neutral is None:
        tests.append('The return-at-cost sensitivity has no reliable estimate.')
    elif abs(applied-rate) > 1e-8:
        tests.append(f'The model assumes new capital earns {applied:.2%} in perpetuity. At its {rate:.2%} cost, '
                     f'value would be {money(neutral)}.')
    for name, label in ((COUNTRY, 'Adding the revenue-weighted country premium'),
                        (PEAK, 'Capping margins at the reported peak'),
                        ('constant_initial_rate', 'Holding the initial discount rate'),
                        ('competitive_advantage_period_20_years', 'Extending the advantage period to 20 years')):
        row = panel.get(name, {})
        alt = row.get('per_share_value')
        if row.get('status') == 'calculated' and _finite(alt):
            change = f' ({(alt-value)/abs(value):+.1%})' if value else ''
            tests.append(f'{label} gives {money(alt)}{change}.')
        elif name in (COUNTRY, PEAK):
            if name == PEAK and _finite(peak) and all(r['ebit_margin'] <= peak for r in base['cashflows']):
                tests.append(f'{label} leaves value unchanged.')
            else:
                tests.append(f'{label} has no reliable estimate.')
    output.append(' '.join(policies) + f' Each test starts from {money(value)}. ' + ' '.join(tests))
    return output
