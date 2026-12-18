"""Offline scoring of explicit entry decisions against frozen opportunity sets.

Dates are ISO exchange days. The calendar is an independent schedule of sessions.
Market data are total-return wealth indexes, never prices used to form a decision.
See docs/decision-backtests.md for the experiment contract and limitations.
"""
import hashlib
import json
import math
import re
from bisect import bisect_right
from calendar import monthrange
from collections import Counter
from copy import deepcopy
from datetime import date
from pathlib import Path

from .edition_format import requires_owner_link


def _day(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError('Use ISO calendar dates')
    return date.fromisoformat(value)


def _number(x):
    return type(x) in (int, float) and math.isfinite(x)


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False,
                                     separators=(',', ':')).encode()).hexdigest()


def _validate(book):
    policy = book['policy']
    if (book['kind'] not in ('reconstruction', 'recorded')
            or not all(isinstance(x, str) and x.strip() and x.strip() == x
                       for x in (policy['rule'], policy['benchmark'], book['cohort']))
            or not all(_number(policy[k]) for k in ('hurdle', 'cost_bps', 'material_gap'))
            or policy['hurdle'] <= -1 or not 0 <= policy['cost_bps'] < 10000
            or policy['material_gap'] <= 0):
        raise ValueError('Invalid study policy')
    horizons = policy['years']
    if (not isinstance(horizons, list) or not horizons
            or any(type(h) is not int or h < 1 for h in horizons)
            or len(set(horizons)) != len(horizons)
            or type(policy['primary']) is not int or policy['primary'] not in horizons):
        raise ValueError('Specify distinct whole-year horizons including the primary horizon')
    if not isinstance(book['decisions'], list) or not book['decisions']:
        raise ValueError('Empty cohort')
    seen = set()
    keys = {'issuer', 'signal', 'available', 'call', 'evidence_sha256'}
    if book['kind'] == 'recorded':
        keys.add('issued')
    for row in book['decisions']:
        if not isinstance(row, dict) or set(row) != keys:
            raise ValueError('Supply only the required decision fields')
        issuer, day = row['issuer'], row['signal']
        if (not isinstance(issuer, str) or not issuer.strip() or issuer != issuer.strip()
                or issuer == policy['benchmark'] or row['call'] not in ('buy', 'pass', 'abstain')
                or not isinstance(row['evidence_sha256'], str)
                or not re.fullmatch('[0-9a-f]{64}', row['evidence_sha256'])
                or _day(row['available']) > _day(day)
                or (issuer, day) in seen):
            raise ValueError('Invalid or duplicate decision, or evidence unavailable at signal')
        if book['kind'] == 'recorded' and row['issued'] != day:
            raise ValueError('Use the original actionable issue session for a recorded decision')
        seen.add((issuer, day))


def _legacy_cutoff(files, memo, issued):
    """Older summaries may omit dates that are present in the model itself."""
    from .report_eval import _model_refs
    from .risk_review import _primary

    plan = json.loads(files['assumptions.json'])
    result = json.loads(files['valuation.json'])
    if not isinstance(plan, dict) or not isinstance(result, dict):
        raise ValueError('Invalid edition model')
    dates = [_day(item[key]) for item in (plan, result)
             for key in ('valuation_date', 'effective_valuation_date') if key in item]
    quote = (plan.get('input_dates', {}).get('market_price') or {}).get('observed_at')
    if quote is not None:
        dates.append(_day(quote[:10]))
    if any(day > issued for day in dates):
        raise ValueError('Model or quote unavailable at the decision')
    refs = set(re.findall(r'\[(S\d+)(?:#[^\]]+)?\]', memo)) | set(_model_refs(plan))
    if refs:
        sources = json.loads(files['sources.json'])
        if not isinstance(sources, list) or not all(isinstance(row, dict) and 'id' in row for row in sources):
            raise ValueError('Invalid edition source register')
        timely, _ = _primary(sources, issued)
        if not refs <= timely:
            raise ValueError('Cited evidence unavailable at the decision')


def edition_decision(packet, *, ticker, issuer, call, reviews=()):
    """Bind an explicit fresh-money decision to a complete, dated memo packet.

    The caller verifies the actual recommendation and issue session. A hash of a
    draft does not certify publication, approval or contemporaneous availability.
    """
    packet = Path(packet)
    names = ('standard.json', 'memo.md', 'assumptions.json', 'valuation.json',
             'sources.json', 'input-map.json', 'forecast-ledger.json')
    files = {name: (packet / name).read_bytes() for name in names}
    if any(not data.strip() for data in files.values()):
        raise ValueError('Incomplete edition')
    standard = json.loads(files['standard.json'])
    memo = files['memo.md'].decode('utf-8')
    if requires_owner_link(packet, standard, memo=memo):
        from . import decision_record
        reviewed = decision_record.freeze(packet, issuer=issuer, call=call, reviews=reviews)
        if reviewed['ticker'] != ticker:
            raise ValueError('Issuer does not match the reviewed packet')
        return reviewed['decision']
    if reviews:
        raise ValueError('A panel requires a linked edition')
    day = standard['issued_on']
    issued = _day(day)
    owner = standard.get('owner') or {}
    ledger = json.loads(files['forecast-ledger.json'])
    if (ticker != standard['ticker'] or call not in ('buy', 'pass', 'abstain')
            or any(_day(owner[k]) > issued for k in ('valuation_date', 'quote_date') if k in owner)
            or not ledger or ledger != standard['forecasts']
            or any(r['issued'] != day for r in ledger)):
        raise ValueError('Check the edition, issue date, call and forecast ledger')
    _legacy_cutoff(files, memo, issued)
    hashes = {name: hashlib.sha256(raw).hexdigest() for name, raw in files.items()}
    return dict(issuer=issuer, signal=day, issued=day, available=day,
                call=call, evidence_sha256=_digest(hashes))


def freeze(*, kind, cohort, policy, decisions):
    """Copy a cohort with its policy before joining returns. Archive its hash separately."""
    book = dict(kind=kind, cohort=cohort, policy=policy, decisions=decisions)
    _validate(book)
    return {'book': json.loads(json.dumps(book)), 'sha256': _digest(book)}


def _rates(counts):
    def ratio(n, d):
        return n / d if d else None
    tp, tn, fp, fn = (counts[k] for k in ('TP', 'TN', 'FP', 'FN'))
    return dict(tp=tp, tn=tn, fp=fp, fn=fn, precision=ratio(tp, tp + fp),
                recall=ratio(tp, tp + fn), false_negative_rate=ratio(fn, tp + fn),
                false_positive_rate=ratio(fp, fp + tn), bad_buy_share=ratio(fp, tp + fp))


def _label(call, winner):
    if call == 'abstain':
        return 'unrated_winner' if winner else 'unrated_loser'
    return ('TP' if winner else 'FP') if call == 'buy' else ('FN' if winner else 'TN')


def _summary(rows, gap):
    counts = Counter(r['status'] for r in rows)
    resolved = [r for r in rows if r['status'] == 'resolved']
    classified = [r for r in resolved if r['call'] != 'abstain']
    by_test = {test: _rates(Counter(r[test] for r in classified))
               for test in ('both', 'absolute', 'relative')}
    errors = [r for r in classified if r['both'] in ('FP', 'FN')]
    return dict(total=len(rows), issuers=len({r['issuer'] for r in rows}),
                status=dict(counts), calls=dict(Counter(r['call'] for r in rows)),
                classified=len(classified),
                coverage=len(classified) / len(resolved) if resolved else None,
                unrated_winners=sum(r['both'] == 'unrated_winner' for r in resolved),
                material_errors=sum(abs(r['gap']) >= gap - 1e-12 for r in errors),
                **by_test)


def _anniversary(entered, h):
    d = _day(entered)
    year = d.year + h
    return d.replace(year=year, day=min(d.day, monthrange(year, d.month)[1])).isoformat()


def _annual(index, start, end, h, multiplier):
    a, b = index.get(start), index.get(end)
    if a is None or b is None:
        return None
    if not _number(a) or not _number(b) or a <= 0 or b < 0:
        raise ValueError('Supply valid wealth levels, including confirmed zero recoveries')
    growth = (b / a) * multiplier
    if not math.isfinite(growth):
        raise ValueError('Invalid wealth ratio')
    return growth ** (1 / h) - 1


def score(frozen, *, sessions, wealth, as_of):
    """Score buy-and-hold vintages. No interpolated returns, trades or calls."""
    book = frozen['book']
    if _digest(book) != frozen['sha256']:
        raise ValueError('Study changed after freeze')
    _validate(book)
    policy = book['policy']
    cutoff = _day(as_of)
    if (not sessions or list(sessions) != sorted(set(sessions))
            or any(_day(s) > cutoff for s in sessions)):
        raise ValueError('Supply a sorted unique session calendar through the cutoff')
    known_sessions = set(sessions)
    if any(r['signal'] not in known_sessions for r in book['decisions']):
        raise ValueError('Each decision needs a session in the calendar')
    fee = policy['cost_bps'] / 10000
    multiplier = (1 - fee) / (1 + fee)
    results = {}
    for h in policy['years']:
        rows = []
        for decision in book['decisions']:
            row = dict(decision, status='pending_entry')
            rows.append(row)
            i = bisect_right(sessions, row['signal'])
            if i == len(sessions):
                continue
            start = sessions[i]
            if (_day(start) - _day(row['signal'])).days > 4:
                row.update(status='missing', missing=['calendar'])
                continue
            due = _anniversary(start, h)
            row.update(entry=start, due=due, status='pending')
            if due > as_of:
                continue
            end = sessions[bisect_right(sessions, due) - 1]
            row.update(exit=end, status='missing')
            # Weekends and exchange holidays are part of the supplied calendar.
            if (_day(due) - _day(end)).days > 4:
                row['missing'] = ['calendar']
                continue
            stock, benchmark = (_annual(wealth.get(key, {}), start, end, h, multiplier)
                                for key in (row['issuer'], policy['benchmark']))
            if stock is None or benchmark is None:
                row['missing'] = [k for k, v in (('issuer', stock), ('benchmark', benchmark))
                                  if v is None]
                continue
            target = max(policy['hurdle'], benchmark)
            row.update(stock=stock, benchmark=benchmark, gap=stock - target, status='resolved')
            for test, threshold in dict(absolute=policy['hurdle'], relative=benchmark, both=target).items():
                # Ties do not clear the hurdle. Avoid a floating-point win at equality.
                row[test] = _label(row['call'], stock - threshold > 1e-12)
        results[str(h)] = {'rows': rows, 'summary': _summary(rows, policy['material_gap'])}
    return dict(as_of=as_of, study_sha256=frozen['sha256'], kind=book['kind'],
                cohort=book['cohort'], policy=deepcopy(policy), horizons=results)


def compare(reference, candidate, *, sessions, wealth, as_of):
    """Change only the entry rule on the very same evidence. Surface every flip."""
    studies = [score(b, sessions=sessions, wealth=wealth, as_of=as_of)
               for b in (reference, candidate)]
    a, b = studies
    if (a['kind'] != b['kind'] or a['cohort'] != b['cohort']
            or dict(a['policy'], rule=None) != dict(b['policy'], rule=None)):
        raise ValueError('Use the same study design and scoring policy')
    result = {}
    for horizon, first in a['horizons'].items():
        second = b['horizons'][horizon]
        other = {(r['issuer'], r['signal']): r for r in second['rows']}
        changes = []
        for row in first['rows']:
            alt = other.pop((row['issuer'], row['signal']), None)
            if alt is None or any(row[k] != alt[k] for k in ('available', 'evidence_sha256')):
                raise ValueError('Require matched issuers, dates and evidence')
            if row['call'] != alt['call']:
                changes.append(dict(issuer=row['issuer'], signal=row['signal'], status=row['status'],
                                    before=row['call'], after=alt['call'], gap=row.get('gap'),
                                    old_result=row.get('both'), new_result=alt.get('both')))
        if other:
            raise ValueError('Unpaired candidate decisions')
        result[horizon] = dict(reference=first['summary'], candidate=second['summary'], changes=changes)
    return dict(as_of=as_of, reference=a['study_sha256'], candidate=b['study_sha256'], horizons=result)


def wait_for_entry(frozen, *, sessions, wealth, as_of):
    """One issuer, one allocation. Own the benchmark until the first buy, then hold.

    This is an entry study, with no inference about exit policy from later passes.
    Value the portfolio net of liquidation costs at every session close.
    """
    result = score(frozen, sessions=sessions, wealth=wealth, as_of=as_of)
    policy = result['policy']
    years = policy['primary']
    rows = sorted(result['horizons'][str(years)]['rows'], key=lambda r: r['signal'])
    first = rows[0]
    issuer, alternative = first['issuer'], policy['benchmark']
    if any(r['issuer'] != issuer for r in rows):
        raise ValueError('One issuer per allocation')
    if first['call'] == 'abstain':
        raise ValueError('Require an explicit starting decision')
    report = dict(study_sha256=result['study_sha256'], status=first['status'],
                  start=first.get('entry'), due=first.get('due'))
    if first['status'] != 'resolved':
        return report
    start, end = first['entry'], first['exit']
    path = sessions[bisect_right(sessions, start) - 1:bisect_right(sessions, end)]
    if any((_day(b) - _day(a)).days > 4 for a, b in zip(path, path[1:])):
        return dict(report, status='missing', missing=['calendar'])
    switch = next((r['entry'] for r in rows if r['call'] == 'buy'
                   and r.get('entry', end) < end), None)
    fee = policy['cost_bps'] / 10000
    net = (1 - fee) / (1 + fee)
    opening = peak = 1.
    drawdown = 0.
    holding = None
    for day in path:
        asset = issuer if switch and day >= switch else alternative
        if holding != asset:
            # Sell the benchmark and buy the stock at this same close.
            if holding is not None:
                sold = _annual(wealth[holding], opened, day, 1, net)
                if sold is None:
                    return dict(report, status='missing', day=day, asset=holding)
                opening *= 1 + sold
            holding, opened = asset, day
        change = _annual(wealth[holding], opened, day, 1, net)
        if change is None:
            return dict(report, status='missing', day=day, asset=holding)
        capital = opening * (1 + change)
        peak = max(peak, capital)
        drawdown = min(drawdown, capital / peak - 1)
    return dict(report, switch=switch, exit=end, final_wealth=capital, max_drawdown=drawdown,
                annualized=capital ** (1 / years) - 1, immediate_buy=first['stock'],
                benchmark=first['benchmark'])
