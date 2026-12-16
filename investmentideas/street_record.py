"""Render a dated, manually sourced sell-side appendix as Markdown, offline."""
import argparse
from datetime import date
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


RATINGS = ('Strong Buy', 'Buy', 'Hold', 'Sell', 'Strong Sell')


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _fields(record, keys, name):
    _require(isinstance(record, dict) and set(record) == set(keys.split()),
             f'{name} must have exactly these fields — {keys}')


def _text(value, name):
    _require(isinstance(value, str) and value and value.strip() == value
             and value.isprintable() and len(value) <= 500
             and not re.search(r'[<>|\\`*\[\]_]', value), f'Invalid plain text for {name}')
    return value


def _date(value):
    _require(isinstance(value, str) and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value),
             'Use YYYY-MM-DD for dates')
    return date.fromisoformat(value)


def _link(record):
    source = _text(record['source'], 'source')
    url = record['url']
    _require(isinstance(url, str) and url.isascii() and url.isprintable()
             and not re.search(r'[ <>|\\()\[\]`"]', url), 'Invalid source URL')
    parts = urlsplit(url)
    _require(parts.scheme == 'https' and re.fullmatch(
        r'(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?\.)+[a-zA-Z]{2,}', parts.netloc),
        'Use an HTTPS source URL with a domain name and no credentials')
    return f'[{source}]({url})'


def _price(value):
    _require(type(value) in (int, float) and 0 < value < 10**12 and round(value, 2) == value,
             'Targets must be positive USD amounts with at most two decimal places')
    return f'${value:,.2f}'


def render(record):
    """Validate the entire record before returning any Markdown."""
    _fields(record, 'ticker as_of observed_on source url ratings total targets actions unknowns',
            'Snapshot')
    ticker = record['ticker']
    _require(isinstance(ticker, str) and re.fullmatch(r'[A-Z][A-Z0-9.-]{0,14}', ticker),
             'Invalid ticker')
    cutoff = _date(record['as_of'])
    observed = _date(record['observed_on'])
    _require(cutoff <= observed, 'Snapshot must be available by the observation date')
    counts, total = record['ratings'], record['total']
    _require(isinstance(counts, dict) and set(counts) == set(RATINGS)
             and all(type(n) is int and n >= 0 for n in counts.values()),
             'Provide nonnegative integer counts for all five ratings')
    _require(type(total) is int and total > 0 and total == sum(counts.values()),
             'Rating counts must add up to the reported total')
    targets = record['targets']
    _fields(targets, 'months low mean median high', 'Consensus targets')
    months = targets['months']
    _require(type(months) is int and months > 0, 'Specify the target horizon in months')
    low, mean, median, high = (targets[k] for k in ('low', 'mean', 'median', 'high'))
    prices = [_price(n) for n in (low, mean, median, high)]
    _require(low <= mean <= high and low <= median <= high, 'Mean or median outside target range')

    lines = [
        f'# {ticker} analyst ratings and price targets', '',
        f'As of **{cutoff}**. Sources checked on {observed}. All prices in USD per share.', '',
        f'## {total} ratings and {months}-month price targets', '',
        f'{_link(record)} reports the following distribution and target estimates.', '',
        '| ' + ' | '.join(RATINGS) + ' |',
        '|---:|---:|---:|---:|---:|',
        '| ' + ' | '.join(str(counts[k]) for k in RATINGS) + ' |', '',
        f'**Mean {prices[1]}** · Median {prices[2]} · Range {prices[0]}–{prices[3]}', '',
        '## Selected analyst actions', '',
        '| Date | Firm | Analyst | Rating | Price target | Source |',
        '|---|---|---|---|---:|---|',
    ]
    actions = record['actions']
    _require(isinstance(actions, list) and actions, 'Include at least one named analyst action')
    seen = set()
    rows = []
    for action in actions:
        _fields(action, 'date firm analyst prior_rating rating prior_target target source url',
                'Analyst action')
        day = _date(action['date'])
        _require(day <= cutoff, 'Analyst action after the snapshot date')
        firm = _text(action['firm'], 'firm')
        analyst = _text(action['analyst'], 'analyst')
        key = (day, firm.casefold(), analyst.casefold())
        _require(key not in seen, 'Duplicate analyst action')
        seen.add(key)
        before = _text(action['prior_rating'], 'prior_rating')
        after = _text(action['rating'], 'rating')
        rating = f'Maintained {after}' if before == after else f'{before} → {after}'
        target = _price(action['target'])
        if action['prior_target'] is not None:
            target = f"{_price(action['prior_target'])} → {target}"
        rows.append(f'| {day} | {firm} | {analyst} | {rating} | {target} | {_link(action)} |')
    lines.extend(sorted(rows, reverse=True))
    lines.extend(['', '## Limits of the evidence', '', _text(record['unknowns'], 'unknowns')])
    return '\n'.join(lines) + '\n'


def _unique_fields(pairs):
    data = dict(pairs)
    _require(len(data) == len(pairs), 'Duplicate field in JSON')
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, metavar='source.json')
    args = parser.parse_args()
    try:
        content = args.source.read_text(encoding='utf-8')
        markdown = render(json.loads(content, object_pairs_hook=_unique_fields))
    except (ValueError, OSError, RecursionError) as exc:
        parser.error(str(exc))
    print(markdown, end='')


if __name__ == '__main__':
    main()
