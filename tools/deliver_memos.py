"""Build the two dated examples from public inputs only, without a provider.

Local: python -m tools.deliver_memos --out /new/directory
CI: python -I tools/deliver_memos.py --out ... --check (installed wheel)
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
from pathlib import Path
import sys

from investmentideas import __version__, decision_memo, memo_html, memo_style, pipeline

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'tests/public_runner/fixtures'
CASES = {'KO': FIXTURES / 'report/KO', 'AAPL': ROOT / 'examples/AAPL-2026-11-06-revised'}


def load(ticker, name):
    path = CASES[ticker] / (name + '.json')
    raw = gzip.decompress(path.with_suffix('.json.gz').read_bytes()) if ticker == 'KO' else path.read_bytes()
    return json.loads(raw)


def example(ticker):
    plan = load(ticker, 'assumptions')
    sources = load(ticker, 'sources')
    result = pipeline._evaluate(plan)
    # Only the investment argument is editorial. All conditional values in
    # that argument, including old cases repriced under today's code, come
    # from the fresh calculation. Never copy an earlier review or value.
    intro = (FIXTURES / 'decision' / (ticker + '.md')).read_text(encoding='utf-8').strip()
    panel = {item['name']: item for item in result['convention_panel']['rows']}
    values = {**panel, **result['counterfactuals']}
    share = memo_style.Style(result['currency']).per_share
    intro = intro.format_map({key: share(item['per_share_value']) for key, item in values.items()
                              if item.get('per_share_value') is not None})
    memo = decision_memo.render(ticker, plan, result, sources, intro, historical=True)
    return plan, result, memo


def build(out, *, check=False):
    out = Path(out)
    # Never glob user runs into an artifact or mix different builds.
    out.mkdir(parents=True, exist_ok=False)
    for ticker in CASES:
        plan, result, memo = example(ticker)
        if check and memo != (ROOT / 'examples/decision-memos' / (ticker + '.md')).read_text(encoding='utf-8'):
            raise ValueError(f'{ticker} differs from the checked-in memo. Inspect the financial and editorial changes.')
        folder = out / ticker
        pipeline.save_valuation(folder, plan, result)
        (folder / 'memo.md').write_text(memo, encoding='utf-8')
        memo_html.write_beside(folder)
        if 'Source records unavailable' in memo or '<table>' not in (folder / 'memo.html').read_text(encoding='utf-8'):
            raise ValueError(f'{ticker} is missing its source records or rendered valuation tables.')
    return out


def manifest(directory, revision):
    files = {p.relative_to(directory).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in sorted(directory.rglob('*')) if p.is_file()}
    data = {'version': __version__, 'revision': revision, 'historical_examples': list(CASES), 'sha256': files}
    (directory / 'manifest.json').write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--revision', default='local')
    parser.add_argument('--wheel', type=Path)
    args = parser.parse_args()
    if args.wheel:
        if not sys.flags.isolated or Path(pipeline.__file__).resolve().parent == ROOT / "investmentideas":
            raise ValueError('Build the release using the installed wheel outside the source tree with python -I.')
        if not args.wheel.name.startswith('investmentideas_research-' + __version__ + '-'):
            raise ValueError('Wheel and runtime versions disagree.')
    out = build(args.out, check=args.check)
    if args.wheel:
        (out / args.wheel.name).write_bytes(args.wheel.read_bytes())
    manifest(out, args.revision)
    print('Verified dated research examples:', ', '.join(CASES), 'in', out)


if __name__ == '__main__':
    main()
