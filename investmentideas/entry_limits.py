"""Offline next-close checks for explicit buys, separate from return scoring."""
from bisect import bisect_right
from collections import Counter

from . import backtest


def _check_price(value):
    if not backtest._number(value) or value <= 0:
        raise ValueError('Use positive finite per-share prices')


def freeze(study, *, ceilings):
    """Commit one ceiling per buy before observing any subsequent close."""
    book = study['book']
    if backtest._digest(book) != study['sha256']:
        raise ValueError('Study changed after freeze')
    backtest._validate(book)
    buys = {(r['issuer'], r['signal']): r['evidence_sha256']
            for r in book['decisions'] if r['call'] == 'buy'}
    limits = {}
    for row in ceilings:
        if not isinstance(row, dict) or set(row) != {'issuer', 'signal', 'evidence_sha256', 'ceiling'}:
            raise ValueError('Supply only issuer, signal, evidence_sha256 and ceiling')
        key = row['issuer'], row['signal']
        if key not in buys or key in limits:
            raise ValueError('Unknown or duplicate buy')
        if row['evidence_sha256'] != buys[key]:
            raise ValueError('Stale ceiling evidence')
        _check_price(row['ceiling'])
        limits[key] = dict(row)
    if len(limits) != len(buys):
        raise ValueError('Every buy needs a ceiling')
    plan = dict(study_sha256=study['sha256'], ceilings=[limits[key] for key in buys])
    return dict(plan, sha256=backtest._digest(plan))


def audit(study, frozen, *, sessions, closes, as_of):
    """Check only the next scheduled close. Never infer an intraday execution."""
    if freeze(study, ceilings=frozen['ceilings']) != frozen:
        raise ValueError('Changed ceilings or stale study')
    cutoff = backtest._day(as_of)
    if (not sessions or list(sessions) != sorted(set(sessions))
            or any(backtest._day(s) > cutoff for s in sessions)):
        raise ValueError('Supply a sorted unique session calendar through the cutoff')
    known = set(sessions)
    if any(r['signal'] not in known for r in study['book']['decisions']):
        raise ValueError('Each decision needs a session in the calendar')

    rows = []
    for limit in frozen['ceilings']:
        row = dict(limit, status='pending_entry')
        rows.append(row)
        signal = row['signal']
        i = bisect_right(sessions, signal)
        entry = sessions[i] if i < len(sessions) else None
        if (backtest._day(entry or as_of) - backtest._day(signal)).days > 4:
            row['status'] = 'calendar_gap'
            continue
        if entry is None:
            continue
        row['entry'] = entry
        close = closes.get(row['issuer'], {}).get(entry)
        if close is None:
            row['status'] = 'missing_price'
            continue
        _check_price(close)
        row.update(close=close, status='within_limit' if close <= row['ceiling'] else 'unfilled')

    summary = dict(buys=len(rows), status=dict(Counter(r['status'] for r in rows)))
    return dict(as_of=as_of, study_sha256=study['sha256'], limits_sha256=frozen['sha256'],
                rows=rows, summary=summary)
