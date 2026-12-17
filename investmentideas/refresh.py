"""Plan a review from an immutable memo edition and optional dated updates.

Run python3 -m investmentideas.refresh PACKET --as-of YYYY-MM-DD [--updates FILE].
FILE contains the ticker and optional events and observations arrays. Supply
publication dates, not fiscal period ends. Quotes must use the edition's currency
and share basis. No market data, filings or model calls are requested.
"""
import argparse
from datetime import date, timedelta
from decimal import Decimal
import json
from pathlib import Path

from .edition_format import requires_owner_link
from .memo_standard import score_forecasts


def _price(value):
    if type(value) not in (int, float) or not 0 < value < float('inf'):
        raise ValueError('Expected a positive finite price')
    return Decimal(str(value))


def _trigger(event, owner, record, linked):
    kind = event['kind']
    if kind == 'filing':
        form = event['form'].strip().upper().removesuffix('/A')
        if not form:
            raise ValueError('Specify a filing form')
        if form in ('10-K', '20-F', '40-F'):
            return 'annual_rebuild'
        return 'quarterly_review' if form == '10-Q' else 'event_review'
    if kind == 'results':
        return 'quarterly_review'
    if kind == 'material':
        return 'event_review'
    if kind != 'price':
        raise ValueError('Expected results, filing, material or price')
    if not owner.get('quote_date'):
        raise ValueError('A price review requires a dated edition quote')
    old, new = _price(owner['market_price']), _price(event['price'])
    if event.get('currency', owner['currency']) != owner['currency']:
        raise ValueError('Quote currency changed')
    if abs(new - old) >= old * Decimal('0.15'):
        return 'price_review'
    # A withheld linked table must never fall back to analyst illustrations.
    # Preserve the original receipt format only for pre-link editions.
    if linked:
        if 'economic_link' not in record:
            raise ValueError('Missing computed owner decision. Restore the original edition')
        link = record['economic_link']
        if link is None:
            return None
        try:
            entries = [_price(link['horizons'][h]['entry']) for h in ('5', '10')]
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError('Reconcile both computed entry prices before planning a price review') from exc
    else:
        entries = [_price(owner[h]['buffered_entry']) for h in ('5', '10')]
    return 'price_review' if any((old <= entry) != (new <= entry) for entry in entries) else None


def _checks(record, cutoff):
    """Surface the dated public tests already specified by the analyst."""
    items = [('supply_chain', record.get('supply_chain')),
             ('constraints', record.get('constraints')),
             ('competition', (record.get('competition') or {}).get('stress'))]
    items.extend((r['case'], r) for r in (record.get('risk') or {}).get('cases', []))
    return sorted((dict(topic=name, review_by=r['review_by'], indicator=r['indicator'],
                        due=date.fromisoformat(r['review_by']) <= cutoff)
                   for name, r in items if r and r.get('review_by')),
                  key=lambda row: row['review_by'])


def plan_refresh(packet, *, as_of, updates=None):
    """Return a read-only work queue. A missed deadline is never a reported result."""
    record = json.loads((Path(packet) / 'standard.json').read_text(encoding='utf-8'))
    ledger = json.loads((Path(packet) / 'forecast-ledger.json').read_text(encoding='utf-8'))
    issued, cutoff = map(date.fromisoformat, (record['issued_on'], as_of))
    owner = record.get('owner') or {}
    if issued > cutoff or any(date.fromisoformat(owner[k]) > issued
                              for k in ('valuation_date', 'quote_date') if k in owner):
        raise ValueError('Edition or quote unavailable by the stated date')
    if ledger != record['forecasts'] or any(r['issued'] != record['issued_on'] for r in ledger):
        raise ValueError('Forecast ledger differs from this edition')
    if updates is None:
        updates = {'ticker': record['ticker']}
    if (updates['ticker'] != record['ticker'] or set(updates) - {'ticker', 'events', 'observations'}
            or not all(isinstance(updates.get(k, []), list) for k in ('events', 'observations'))):
        raise ValueError('Supply this ticker and optional events and observations arrays')

    linked = requires_owner_link(packet, record)
    triggers = []
    for event in updates.get('events', []):
        if (not isinstance(event['source'], str) or not event['source'].strip()
                or not issued < date.fromisoformat(event['published']) <= cutoff):
            raise ValueError('Each event needs a source and a publication after issue through as-of')
        review = _trigger(event, owner, record, linked)
        if review:
            triggers.append(dict(event, review=review))

    queue = dict(pending=[], awaiting=[], graded=[])
    scored = score_forecasts(ledger, as_of, updates.get('observations', []))
    for row in sorted(scored.values(), key=lambda r: r['due']):
        group = {'pending': 'pending', 'awaiting observation': 'awaiting'}.get(row['status'], 'graded')
        queue[group].append(row)

    checks = _checks(record, cutoff)
    backstop = issued + timedelta(days=90)
    reviews = {item['review'] for item in triggers}
    if queue['graded'] or any(item['due'] for item in checks):
        reviews.add('event_review')
    if cutoff >= backstop or queue['awaiting']:
        reviews.add('check_sources')
    priority = ('annual_rebuild', 'quarterly_review', 'event_review', 'price_review', 'check_sources')
    return dict(ticker=record['ticker'], issued_on=issued.isoformat(), as_of=cutoff.isoformat(),
                action=next((r for r in priority if r in reviews), 'monitor'),
                backstop=backstop.isoformat(), stale=cutoff >= backstop,
                events_supplied=len(updates.get('events', [])), triggers=triggers,
                checks=checks, forecasts=queue)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('packet', type=Path)
    parser.add_argument('--as-of', required=True)
    parser.add_argument('--updates', type=Path)
    args = parser.parse_args()
    try:
        updates = json.loads(args.updates.read_text(encoding='utf-8')) if args.updates else None
        if args.updates and not isinstance(updates, dict):
            raise ValueError('Updates must be a JSON object')
        result = plan_refresh(args.packet, as_of=args.as_of, updates=updates)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
