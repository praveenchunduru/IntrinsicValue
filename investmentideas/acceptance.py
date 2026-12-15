"""Offline investment review. Read a completed package without changing it.

Use python -m investmentideas.acceptance FOLDER --budget N [--decision FILE].
Exit 2 means blocked, 3 requires independent judgment, 0 means accepted.
This module has no provider transport, publishing or credential access.
"""
from __future__ import annotations

import argparse
from datetime import date
from decimal import Decimal
import json
import math
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from . import report_stage, underwriting as u, valuation


def _object(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError('duplicate key')
        out[key] = value
    return out


def _read(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError('missing file or symlink')
    value = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=_object)
    u.digest(value)  # reject NaN and infinities, including overflowing exponents
    return value


def _number(value):
    return type(value) in (float, int) and math.isfinite(value)


def _tie(left, right, name):
    if not _number(left) or not _number(right) or not math.isclose(left, right, rel_tol=1e-9, abs_tol=1e-7):
        raise ValueError(name)


def reperform(plan, saved):
    """Independently reconstruct cash flow, PV, terminal and equity identities.

    Also rerun the engine to catch coordinated changes in displayed inputs.
    Only supports the operating-company enterprise DCF used by this runner.
    """
    fresh = valuation.evaluate(plan)
    actual = plan['actuals']
    totals, weights = 0., 0.
    for case in ('bear', 'base', 'bull'):
        s = saved['scenarios'][case]
        if u.digest(s) != u.digest(fresh['scenarios'][case]):
            raise ValueError(case + ' differs from recalculation')
        shares = actual['shares_outstanding'] + actual.get('dilutive_shares', 0.)
        _tie(s['diluted_shares'], shares, 'dilution')
        if shares <= 0:
            raise ValueError('shares')
        pv, factor = 0., 1.
        previous = actual['revenue']
        for i, row in enumerate(s['cashflows'], 1):
            _tie(row['year'], i, 'year')
            _tie(row['revenue'], previous * (1 + row['revenue_growth']), 'sales')
            previous = row['revenue']
            ebit = row['revenue'] * row['ebit_margin']
            _tie(row['ebit'], ebit, 'ebit')
            nopat = ebit - row['cash_operating_tax']
            _tie(row['nopat'], nopat, 'operating profit after tax')
            cash = nopat - row['net_reinvestment']
            _tie(row['fcff'], cash, 'fcff')
            weight = 1 - s.get('stub_years', 0.) if i == 1 else 1.
            _tie(row.get('counted_fraction', 1.), weight, 'stub')
            factor /= (1 + row.get('discount_rate', s['initial_rate'])) ** weight
            _tie(row['discount_factor'], factor, 'discount')
            pv += cash * factor * weight
            _tie(row['pv_fcff'], cash * factor * weight, 'pv')
        _tie(s['pv_forecast_fcff'], pv, 'explicit PV')
        g, r, ron = s['terminal_growth'], s['terminal_rate'], s['terminal_roic_applied']
        if r <= g or ron <= 0:
            raise ValueError('terminal feasibility')
        profit = s['terminal_nopat_before_rnd_addback'] + s['terminal_rnd_net_investment']
        _tie(s['terminal_nopat'], profit, 'normalized profit')
        _tie(s['terminal_reinvestment'], profit * g / ron, 'terminal investment')
        cash = profit * (1 - g / ron)
        _tie(s['terminal_fcff'], cash, 'continuing cash')
        tv = cash / (r - g)
        _tie(s['terminal_enterprise_value'], tv, 'continuing value')
        _tie(s['pv_terminal_value'], tv * factor, 'terminal PV')
        ev = pv + tv * factor
        _tie(s['enterprise_value'], ev, 'enterprise')
        eq = ev - actual['net_debt'] - actual['other_equity_claims'] + actual.get('nonoperating_assets', 0)
        _tie(s['equity_value'], eq, 'equity')
        _tie(s['per_share_value'], eq / shares, 'per share')
        weights += s['probability']
        totals += s['probability'] * eq / shares
    _tie(weights, 1., 'probabilities')
    _tie(saved['weighted_per_share_value'], totals, 'weighted value')
    for key in ('market_price', 'valuation_date', 'reverse_dcf', 'price_requirements', 'counterfactuals'):
        if u.digest(fresh.get(key)) != u.digest(saved.get(key)):
            raise ValueError('stale ' + key)
    return {case: u.case_bridge(saved, case) for case in ('bear', 'bull')}


def charges(ledger, budget):
    if not isinstance(ledger, list) or not ledger or not _number(budget) or budget <= 0:
        raise ValueError('missing ledger or budget')
    total = Decimal('0')
    for row in ledger:
        cost = row['charged_or_reserved_usd']
        if not _number(cost) or cost < 0:
            raise ValueError('invalid cost')
        if (row.get('status') == 'failed_http' and row.get('http_status') in (400, 401, 402, 403) and cost == 0):
            continue
        known = (row.get('usage') or {}).get('cost')
        if row.get('status') not in ('complete', 'incomplete') or not _number(known) or known != cost:
            raise ValueError('billing unresolved')
        total += Decimal(str(cost))
    if total > Decimal(str(budget)):
        raise ValueError('over budget')
    return float(total)


def transaction(*, buyer_equity, buyer_shares, target_equity, target_shares, exchange_ratio,
                net_incremental_pv, cash_paid, break_cost):
    """Buyer share values on a common date. All inputs are amounts or share counts.

    Both equities already include standalone debt, assets and existing claims.
    Incremental PV is after tax, integration, time and new capital, before cash paid.
    Do not deduct financing twice. No automatic deal probability.
    """
    if (not all(_number(x) for x in locals().values()) or min(buyer_shares, target_shares) <= 0
            or min(exchange_ratio, cash_paid, break_cost) < 0):
        raise ValueError('invalid deal inputs')
    new = target_shares * exchange_ratio
    before = buyer_equity / buyer_shares
    return {'standalone': before, 'break': (buyer_equity - break_cost) / buyer_shares,
            'close': (buyer_equity + target_equity + net_incremental_pv - cash_paid) / (buyer_shares + new),
            'new_shares': new, 'buyer_fraction': buyer_shares / (buyer_shares + new),
            'net_pv_to_preserve_standalone': before * new + cash_paid - target_equity}


def continuing_return(case, price):
    """Conditional on fixed forecast, continuing profit, growth, risk and claims.

    Solve only for the return on new capital. The upper bound assumes that
    reinvestment tends to zero even as the business grows. It is a limit,
    never a defensible forecast or a cap on the value of a different business.
    """
    profit, growth, rate = case['terminal_nopat'], case['terminal_growth'], case['terminal_rate']
    shares = case['diluted_shares']
    factor = case['cashflows'][-1]['discount_factor']
    if not all(_number(x) for x in (price, profit, growth, rate, shares, factor)) or min(shares, factor) <= 0:
        raise ValueError('invalid continuing return inputs')
    if not (profit > 0 and rate > growth > 0):
        return {'status': 'outside_positive_growth_model'}
    fixed = (case['pv_forecast_fcff'] + case['equity_value'] - case['enterprise_value']) / shares
    capacity = profit * factor / (rate - growth) / shares
    upper = fixed + capacity
    required = (upper - price) / capacity
    answer = dict(explicit_pv_after_claims=fixed, zero_reinvestment_limit=upper,
                  no_excess_return_value=fixed + profit * factor / rate / shares,
                  required_reinvestment_fraction=required, required_return=None)
    if price >= upper:
        return dict(answer, status='no_finite_return')
    if price <= fixed:
        return dict(answer, status='nonpositive_continuing_cash')
    implied = growth / required
    _tie(fixed + capacity * (1 - growth / implied), price, 'implied continuing return')
    return dict(answer, status='solved', required_return=implied)


def diagnostics(plan, result, sources, gaps=()):
    """Triage thresholds trigger review. None changes the estimate."""
    questions = ['evidence_and_competition', 'capital_allocation', 'price_and_downside', 'accounting_and_risk']
    dated = plan['input_dates']
    day = date.fromisoformat(result.get('effective_valuation_date') or result['valuation_date'])
    quote = date.fromisoformat(dated['market_price']['observed_at'][:10])
    debt = date.fromisoformat(dated['net_debt']['instant'])
    shares = date.fromisoformat(dated['shares_outstanding']['instant'])
    if max(debt, shares, quote) > day:
        raise ValueError('future observation')
    if (day - quote).days > 7:
        questions.append('dated_price')
    if (day - min(debt, shares)).days > 120:
        questions.append('update_balance_sheet_and_dilution')
    if any(s.get('kind') == 'sec_transaction' for s in sources) or any(
            'registration of' in str(x) for x in gaps):
        questions.append('transaction_scope')
        has_table = any(w.get('topic') == 'projection_table'
                        for s in sources if s.get('kind') == 'sec_transaction'
                        for w in (s.get('data') or {}).get('valuation_excerpts', []))
        questions.append('reconcile_management_projections' if has_table else 'check_for_missing_projections')
    if any((s.get('data') or {}).get('metadata', {}).get('filingDate', '') > day.isoformat()
           for s in sources if s.get('kind') in ('sec_filing', 'sec_transaction')):
        raise ValueError('filing after valuation date')
    cases = result['scenarios']
    base, bull = cases['base'], cases['bull']
    end, up = base['cashflows'][-1], bull['cashflows'][-1]
    if abs(up['ebit_margin'] - end['ebit_margin']) <= .005 and up['revenue'] > 1.15 * end['revenue']:
        questions.append('margin_ceiling')
    if result['market_price'] > max(c['per_share_value'] for c in cases.values()) or (
            result['market_price'] < min(c['per_share_value'] for c in cases.values())):
        questions.append('outside_range')
    hurdle = continuing_return(base, result['market_price'])
    if hurdle['status'] != 'solved':
        questions.append('price_requires_other_changes')
    cash = {}
    for key in ('bear', 'base', 'bull'):
        s = cases[key]
        last = s['cashflows'][-1]
        change = s['terminal_fcff'] - last['fcff']
        profit = s['terminal_nopat'] - last['nopat']
        investment = s['terminal_reinvestment'] - last['net_reinvestment']
        _tie(change, profit - investment, 'continuing cash change')
        cash[key] = {'last_fcff': last['fcff'], 'first_continuing_fcff': s['terminal_fcff'],
                     'change_in_nopat': profit, 'change_in_investment': investment, 'change_in_fcff': change}
        if abs(change) >= .25 * max(1., abs(last['fcff'])):
            questions.append('terminal_transition_' + key)
    return {'questions': questions, 'transition': cash, 'base_continuing_return': hurdle,
            'as_of': day.isoformat(),
            'debt_age_days': (day - debt).days, 'share_age_days': (day - shares).days,
            'quote_age_days': (day - quote).days}


def workbook(folder, result):
    keys = _read(folder / 'model.xlsx.keys.json')
    cells = report_stage.read_workbook(folder / 'model.xlsx')
    if (report_stage._cell(cells, 'Summary', keys['SU']['master'], 'E') != 'OK'
            or report_stage._cell(cells, 'Checks', keys['master'], 'I') != 'OK'):
        raise ValueError('workbook summary')
    for i, case in enumerate(('base', 'bear', 'bull')):
        value = report_stage._cell(cells, 'Cases', keys['CK'][i]['vps'], 'E')
        _tie(value, result['scenarios'][case]['per_share_value'], 'workbook ' + case)


def _review(folder, state, plan, result, sources):
    record = state['report']
    last = record['reviews'][-1]
    model = record['model']
    if (state.get('complete') is not True or state.get('quality_status') != 'reviewed_draft'
            or state.get('report_final') is not True or state.get('artifact_integrity_blocked')
            or record.get('final') is not True or record.get('status') != 'reviewed'
            or record.get('open_findings') != [] or last['verdict'] != 'pass'
            or last.get('integrity_errors') != [] or last['iteration'] != record['iteration']
            or model.get('status') != 'built' or model.get('engine') != 'OK'
            or model.get('master') != 'OK' or model.get('failing_checks')):
        raise ValueError('completion state')
    if (not last.get('review_model') or not last.get('author_model')
            or last['review_model'] == last['author_model'] or not last.get('central_weakness')):
        raise ValueError('review identity or objection missing')
    if any(f['severity'] != 'minor' for f in last['findings'] + last['computed_text_findings'] + record['checks']):
        raise ValueError('open material finding')
    if (last['draft_digest'] != u.digest(record['draft'])
            or record['valuation_sha256'] != report_stage._sha({'plan': plan, 'result': result})
            or _read(folder / 'reviews' / ('report-review-%d.json' % last['iteration'])) != last):
        raise ValueError('review version')
    frozen = _read(folder / 'report-draft.json')
    frozen.pop('schema', None)
    checks = _read(folder / 'report-checks.json')
    if (frozen != record['draft'] or checks['status'] != 'final'
            or any(c['severity'] != 'minor' for c in checks['checks'])):
        raise ValueError('final copy')
    dossier = _read(folder / 'report-inputs' / 'dossier.json')
    if record['inputs']['dossier']['sha256'] != report_stage._sha(dossier):
        raise ValueError('evidence version')
    visible = (folder / 'report-review-copy.md').read_text(encoding='utf-8')
    evidence = u.primary_texts(report_stage.source_texts(sources, dossier), sources, dossier)
    checked = u.assess_links(last['value_links'], visible, evidence, result)
    if checked['errors'] or checked != last['underwriting']:
        raise ValueError('unverified economic links')
    return last


def evaluate(folder, budget):
    from . import pipeline
    where = 'read package'
    try:
        folder = Path(folder)
        state = _read(folder / 'state.json')
        plan = _read(folder / 'assumptions.json')
        result = _read(folder / 'valuation.json')
        sources = _read(folder / 'sources.json')
        where = 'settle charges and reservations'
        total = charges(state['ledger'], budget)
        if state['ledger'] != _read(folder / 'usage.json'):
            raise ValueError('ledger mismatch')
        where = 'verify reviewed files and sources'
        hashes = pipeline._delivered_artifact_hashes(folder, state)
        required = ('report.md', 'report.html', 'report-review-copy.md', 'model.xlsx', 'report-draft.json',
                    'report-checks.json', 'assumptions.json', 'valuation.json', 'sources.json', 'usage.json')
        if (any(not hashes.get(name) for name in required) or 'unsafe_path' in hashes.values()
                or hashes != state['completed_artifact_hashes'] or sources != state['sources']
                or pipeline._bad_archive_paths(folder, state, hashes)):
            raise ValueError('artifact mismatch')
        where = 'recalculate DCF and equity bridge'
        effects = reperform(plan, result)
        where = 'verify workbook cells'
        workbook(folder, result)
        where = 'verify independent review, model checks and evidence links'
        last = _review(folder, state, plan, result, sources)
        where = 'reconcile dates and continuing cash flow'
        facts = diagnostics(plan, result, sources, state.get('gaps', []))
        questions = facts['questions']
        if last['central_weakness'].get('memo_handles_it') != 'yes':
            questions.append('central_objection')
        if last.get('refuted'):
            questions.append('dismissals')
        for old, current in zip(state['report']['reviews'], state['report']['reviews'][1:]):
            if old['verdict'] == 'revise' and old['draft_digest'] == current['draft_digest']:
                raise ValueError('unchanged revision')
        if len(state['report']['reviews']) > 1:
            questions.append('prior_findings')
        token = u.digest([hashes, state['report']['reviews'], state['report']['inputs'], facts, effects])
        return dict(facts, status='REVIEW_REQUIRED', package=token, known_cost_usd=total,
                    effects_per_share=effects, evidence=last['underwriting']['rows'])
    except (ArithmeticError, AttributeError, BadZipFile, IndexError, KeyError, OSError, ParseError, TypeError, ValueError):
        return {'status': 'BLOCKED', 'failure': where}


def decide(report, decision):
    """Verify completeness and version. Authentication is an external review control."""
    if report.get('status') != 'REVIEW_REQUIRED':
        return report
    if (not isinstance(decision, dict) or decision.get('package') != report['package']
            or decision.get('verdict') != 'accept' or not isinstance(decision.get('reviewer'), str)
            or not decision['reviewer'].strip() or decision.get('open_material_findings') != []):
        return dict(report, status='BLOCKED', failure='missing or stale analyst decision')
    answers = decision.get('answers')
    if (not isinstance(answers, dict) or set(answers) != set(report['questions'])
            or any(not isinstance(v, str) or len(v.strip()) < 32 for v in answers.values())
            or len(set(v.strip().casefold() for v in answers.values())) != len(answers)):
        return dict(report, status='BLOCKED', failure='incomplete or duplicate answers')
    return dict(report, status='ACCEPTED')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--budget', type=float, required=True)
    parser.add_argument('--decision', type=Path)
    args = parser.parse_args()
    report = evaluate(args.folder, args.budget)
    if args.decision and report['status'] == 'REVIEW_REQUIRED':
        try:
            report = decide(report, _read(args.decision))
        except (ValueError, OSError):
            report = dict(report, status='BLOCKED', failure='unreadable decision')
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    return {'BLOCKED': 2, 'REVIEW_REQUIRED': 3, 'ACCEPTED': 0}[report['status']]


if __name__ == '__main__':
    raise SystemExit(main())
