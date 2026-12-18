"""Build the two dated examples from public inputs only, without a provider.

Local: python -m tools.deliver_memos --out /new/directory
CI: python -I tools/deliver_memos.py --out ... --check (installed wheel)
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

from investmentideas import (__version__, decision_memo, initiation, initiation_charts,
                             memo_html, memo_style, pipeline, report_eval)

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'tests/public_runner/fixtures'
CASES = {'KO': FIXTURES / 'report/KO', 'AAPL': ROOT / 'examples/AAPL-2026-11-06-revised'}

# These are historical examples. Freeze their known gaps, including the reasons,
# so a new problem, a duplicate, or a missing check cannot hide behind "hold".
COMMON_ISSUES = [
    ('strategy', 'choice', 'Supply primary evidence and paired, dated predictions for the competing explanations'),
    ('strategy', 'tests', 'No measurable strategic test. Keep the investment question open.'),
    ('judge', 'complete', 'Missing evidence-backed independent grades'),
]
EXPECTED_ISSUES = {
    'KO': COMMON_ISSUES,
    'AAPL': COMMON_ISSUES + [
        ('evidence', 'quote day', 'Check quote after valuation date or missing date'),
        ('evidence', 'S20', 'Evidence unavailable or ambiguously dated at the model cutoff'),
    ],
}
REGISTER_SHA256 = {
    'KO': '6eac4c9bf3c3b2681be40b05b2d2b1fb061d932f80043328c381b81bf4fdb55b',
    'AAPL': 'd99ae1c4c1803d91516e9df7afe72efdb93137f744f5eb3ec3a89b864f1cef20',
}


def load(ticker, name):
    path = CASES[ticker] / (name + '.json')
    raw = gzip.decompress(path.with_suffix('.json.gz').read_bytes()) if ticker == 'KO' else path.read_bytes()
    return json.loads(raw)


def public_register(ticker):
    """Export citation metadata only. Excerpts can contain contact information."""
    def subset(row, names):
        return {k: row[k] for k in names.split() if k in row}

    records = []
    for source in load(ticker, 'sources'):
        item = subset(source, 'id title url kind source_tier published_at published_on retrieved_at '
                              'observation_date ingestion_method raw_document_sha256 evidence_sha256')
        data = source.get('data', {})
        item['data'] = subset(data, 'symbol equity_symbol currency regularMarketPrice regularMarketTime quote_observed_at_utc '
                                    'observed_at published_at published_on')
        if 'metadata' in data:
            item['data']['metadata'] = subset(data['metadata'], 'issuer ticker cik sic sicDescription form '
                                             'accessionNumber primaryDocument reportDate filingDate '
                                             'acceptanceDateTime published_at published_on source_url')
        records.append(item)
    raw = (json.dumps(records, indent=2, sort_keys=True, ensure_ascii=False) + '\n').encode('utf-8')
    if hashlib.sha256(raw).hexdigest() != REGISTER_SHA256[ticker]:
        raise ValueError(f'{ticker} differs from the approved source register.')
    return raw


def check_delivery(folder, ticker):
    register = (folder / 'sources.json').read_bytes()
    if register != public_register(ticker):
        raise ValueError(f'{ticker} differs from the approved source register.')
    body = (folder / 'memo.md').read_text(encoding='utf-8')
    if (folder / 'memo.html').read_text(encoding='utf-8') != memo_html.convert(body):
        raise ValueError(f'{ticker} HTML differs from the delivered Markdown.')
    report = report_eval.evaluate(folder, 'operating')
    observed = sorted((i['area'], i['id'], i['reason']) for i in report['issues'])
    if observed != sorted(EXPECTED_ISSUES[ticker]):
        raise ValueError(f'{ticker} review issues changed. Inspect the findings. {observed!r}')
    if report['judgment']['status'] != 'unreviewed' or report['decision'] != 'hold':
        raise ValueError(f'{ticker} historical research must retain its unreviewed status.')


def check_initiation(delivery):
    """Test both capital structures without putting synthetic editions in the release."""
    for ticker in ('KO', 'AAPL'):
        _check_edition(delivery, ticker)


def _check_edition(delivery, ticker):
    draft = json.loads((FIXTURES / f'decision/initiation-{ticker.lower()}.json').read_text(encoding='utf-8'))
    with TemporaryDirectory() as work:
        folder = Path(work)
        for name in ('assumptions.json', 'valuation.json', 'sources.json', 'memo.md'):
            shutil.copyfile(delivery / ticker / name, folder / name)
        if ticker == 'KO':
            (folder / 'report-inputs').mkdir()
            (folder / 'report-inputs/history.json').write_text(json.dumps(load('KO', 'history')), encoding='utf-8')
        data = initiation.prepare(folder, .10, .15)
        target, evaluation = initiation.build(folder, data, draft)
        record = json.loads((target / 'standard.json').read_text(encoding='utf-8'))
        studies = set(record['research']['generated'])
        required = ({'model-price-hurdle', 'model-duration', 'model-resale', 'model-cases'}
                    if ticker == 'KO' else {'model-cases', 'holder-activity'})
        if (record['ticker'] != ticker or not required <= studies or not record.get('owner')
                or not (record.get('economic_link') or {}).get('buyer', {}).get('consistent')
                or data['trace']['inputs']['/market_price']['kind'] != 'reported'):
            raise ValueError(f'Incomplete {ticker} initiation, quote, model studies or owner table.')
        body = (target / 'memo.md').read_text(encoding='utf-8')
        html = initiation_charts.render(body, data['trace'], data['result'], draft['sections'])
        if '<svg' not in html or (target / 'memo.html').read_text(encoding='utf-8') != html:
            raise ValueError('Initiation HTML and Markdown disagree or charts are absent.')
        link = record['economic_link']
        if ((link['bridge']['interest'] < 0) != (ticker == 'AAPL') or
                set(link['disputes']) != set(data['result']['counterfactuals']) or
                not all(link['disputes'].values())):
            raise ValueError(f'{ticker} financing or dispute coverage changed.')
        check_reference(evaluation, link, body, ticker=ticker)
        check_decision_page(ticker,record['decision_facts'],body)


def check_decision_page(ticker, facts, body):
    """Keep the independent sale calculation, growth limit and reader copy aligned."""
    expected = {'KO': (97.59,75.49,'$206'), 'AAPL': (344.17,164.94,'$707')}
    quote, bound, required = expected[ticker]
    link = facts['sale']
    lead = body.split('\n## ',1)[0]
    if (link['years']!=10 or link['hurdle']!=.10 or
            not math.isclose(link['required_sale']+link['reinvested_distributions'],quote*1.1**10) or
            round(facts['capital_free']['value'],2)!=bound or required+' (' not in lead or
            f"{link['irr']:.1%} a year" not in lead):
        raise ValueError(f'{ticker} sale or capital sensitivity changed.')
    if ticker=='KO':
        targets = {r['metric']:round(r['required']*100,1) for r in facts['forward'] if r['years']==9}
        if targets!={'revenue_growth':18.,'ebit_margin':67.} or '18.0%' not in lead or '67.0%' not in lead:
            raise ValueError('First-year-fixed quote comparison changed.')
    elif 'forward' in facts or 'market' in facts or 'What the price requires.' in lead:
        raise ValueError('The historical quote cannot support a current comparison.')


def check_reference(evaluation, link, body, *, ticker='KO'):
    """Freeze the expected reasons, mathematics and reader-visible prices together."""
    reference = json.loads((FIXTURES / f'decision/initiation-{ticker.lower()}-reference.json').read_text(encoding='utf-8'))
    findings = sorted(evaluation['issues'],key=lambda i:(i['area'],i['id'],i['reason']))
    if (findings != reference['issues'] or evaluation['decision'] != 'hold'
            or evaluation['judgment']['status'] != 'unreviewed'):
        raise ValueError(f'Synthetic {ticker} initiation findings changed. Inspect {findings!r}')
    expected = reference['horizons']
    if (link['governing_years']!=10 or link['governing']!=link['horizons']['10']
            or set(link['horizons'])!=set(expected)):
        raise ValueError('The assigned holding period or its decision changed.')
    from investmentideas import decision_link
    if decision_link.entry_claim(body):
        raise ValueError(f'{ticker} reader table or narrative discloses a trading threshold.')
    lead = body.split('\n## ',1)[0]
    if initiation._hold_line(len(findings)) not in lead:
        raise ValueError(f'{ticker} reader table must state the hold and issue count.')
    for h, fields in expected.items():
        row = link['horizons'][h]
        for k, value in fields.items():
            if type(row[k]) not in (int,float) or not math.isclose(row[k],value,rel_tol=0.,abs_tol=1e-8):
                raise ValueError(f'{ticker} {h}y {k} changed. Inspect the cash ledger before updating the fixture.')
        visible = [line for line in lead.splitlines() if line.startswith(f'| {h} years at ')]
        expected_tail = [f"${fields['sale']:.2f}", f"{fields['irr']:.2%}", 'Withheld',
                         'Withheld', f"{fields['held_irr']:.2%}"]
        if len(visible)!=1 or [cell.strip() for cell in visible[0].split('|')[3:-1]]!=expected_tail:
            raise ValueError(f'{ticker} {h}y reader table changed.')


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
        (folder / 'sources.json').write_bytes(public_register(ticker))
        (folder / 'memo.md').write_text(memo, encoding='utf-8')
        memo_html.write_beside(folder)
        if 'Source records unavailable' in memo or '<table>' not in (folder / 'memo.html').read_text(encoding='utf-8'):
            raise ValueError(f'{ticker} is missing its source records or rendered valuation tables.')
        if check:
            check_delivery(folder, ticker)
    return out


def manifest(directory, revision):
    files = {p.relative_to(directory).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in sorted(directory.rglob('*')) if p.is_file()}
    data = {'version': __version__, 'revision': revision, 'historical_examples': list(CASES), 'sha256': files}
    data['scope'] = ('Historical examples awaiting independent review. The source registers contain citation '
                     'metadata. Edition PDF output is unsupported.')
    data['expected_issues'] = {
        ticker: [dict(area=area, id=key, reason=reason) for area, key, reason in issues]
        for ticker, issues in EXPECTED_ISSUES.items()
    }
    (directory / 'manifest.json').write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--revision', default='local')
    parser.add_argument('--wheel', type=Path)
    args = parser.parse_args()
    if args.wheel:
        if not sys.flags.isolated or any(Path(module.__file__).resolve().parent == ROOT / 'investmentideas'
                                         for module in (pipeline, initiation, report_eval)):
            raise ValueError('Build the release using the installed wheel outside the source tree with python -I.')
        if not args.wheel.name.startswith('investmentideas_research-' + __version__ + '-'):
            raise ValueError('Wheel and runtime versions disagree.')
    out = build(args.out, check=args.check)
    if args.check:
        check_initiation(out)
        print('Replayed KO and AAPL initiations with synthetic inputs in temporary directories.')
    if args.wheel:
        (out / args.wheel.name).write_bytes(args.wheel.read_bytes())
    manifest(out, args.revision)
    print('Verified dated research examples:', ', '.join(CASES), 'in', out)


if __name__ == '__main__':
    main()
