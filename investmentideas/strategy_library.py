"""Reviewed reading list and analyst tests. Purely local, never company evidence."""
from __future__ import annotations

import argparse
from functools import lru_cache
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

FILE = Path(__file__).with_name('strategy_library.json')


def _require(ok, reason):
    if not ok:
        raise ValueError('Strategy library: ' + reason)


def _text(x, n=600):
    return (isinstance(x, str) and 0 < len(x) <= n and x == x.strip()
            and x.isprintable())


def validate(data, lenses):
    """Fail the build on missing sources, duplicate studies or orphan methods."""
    _require(isinstance(data, dict) and set(data) == {'works', 'methods'}, 'bad catalog')
    works, methods = data['works'], data['methods']
    _require(isinstance(works, list) and works and isinstance(methods, dict) and methods, 'empty catalog')
    refs = {}
    for row in works:
        fields = {'author', 'title', 'url', 'year', 'idea', 'limit', 'lenses'}
        _require(isinstance(row, dict) and set(row) == fields, 'invalid work')
        _require(all(_text(row[k]) for k in fields - {'year', 'lenses'}), 'missing work detail')
        _require(type(row['year']) is int and 1800 <= row['year'] <= 2100, 'year')
        url = urlsplit(row['url'])
        _require(url.scheme == 'https' and url.hostname and not url.username and
                 ' ' not in row['url'] and row['url'] not in refs, 'unsafe or duplicate work URL')
        tags = row['lenses']
        _require(isinstance(tags, list) and tags and all(_text(t) and t in lenses for t in tags)
                 and len(set(tags)) == len(tags), 'unknown or duplicate lens')
        refs[row['url']] = row
    for name, rule in methods.items():
        _require(isinstance(name, str) and re.fullmatch('[a-z][a-z_]{1,30}', name), 'invalid method ID')
        _require(isinstance(rule, dict) and set(rule) == {'when','test','reject','sources'}, name)
        _require(_text(rule['when'], 160) and _text(rule['test'], 400) and _text(rule['reject'], 350), name)
        sources = rule['sources']
        _require(isinstance(sources, list) and sources and all(_text(u) and u in refs for u in sources)
                 and len(set(sources)) == len(sources), 'check sources for ' + name)
    return data


@lru_cache(maxsize=1)
def catalog():
    from .strategy import LENSES
    return validate(json.loads(FILE.read_text(encoding='utf-8')), LENSES)


def menu():
    return '\n'.join(f"{name}: {rule['when']}" for name,rule in catalog()['methods'].items())


def guidance(item):
    ids = item.get('methods') or []
    if not ids:
        return ''
    methods = catalog()['methods']
    selected = [methods[k] for k in ids]
    return ('\nUse only if company evidence supports the test. These are analytical questions, '
            'never evidence, citations or automatic changes to a forecast.\n' +
            '\n'.join(x['test'] + ' ' + x['reject'] for x in selected))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--author', help='part of an author name')
    parser.add_argument('--lens', help='exact strategic question ID')
    parser.add_argument('--method', choices=catalog()['methods'], help='trace a test to its readings')
    args = parser.parse_args()
    rule = catalog()['methods'].get(args.method)
    results = [w for w in catalog()['works']
               if (not args.author or args.author.casefold() in w['author'].casefold())
               and (not args.lens or args.lens in w['lenses'])
               and (not rule or w['url'] in rule['sources'])]
    print(json.dumps({'method':rule, 'works':results}, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
