"""The report stage of a run: free collection, the exhibit catalog, the workbook, the writer and its review.

A run with the report output (the default) produces, beside the saved valuation:

    report.md, report.html, report.pdf (when Chrome or Chromium is found)
    model.xlsx and model.xlsx.keys.json (tools/build_workbook.py's workbook)
    report-sources.json (the hyperlinked source list), report-ledger.json (each paragraph's citations)
    report-checks.json (every free check), exhibits.json (the catalog), report-draft.json (the writer's text)

The stage runs in two parts inside ``pipeline._run``:

1. ``collect_before_plan``: the dossier (the company's filings and its earlier annual reports) and
   the fifteen-year history, free, before any paid call, so a failed collection costs nothing.
2. ``run``: after the forecast plan is valued, the peer comparison for the peers the plan names
   (validated through the SEC directory; the SIC fallback only when it names none), the dossier
   with those peers' business sections, fiscal-year-end prices, the exhibit catalog, the workbook
   (every case the catalog shows is added to it, so every value printed is a model case), then the
   writer, the free checks with one fix call, and the review loop of quote-and-replace edits.

Nothing here prints, logs or saves the SEC contact address: collection goes through the package's
own fetchers (sec_http, core.request_json), which carry it in the request only. Model calls go
through the ``call`` the pipeline passes in, which caches each stage by its prompt and reserves
spending before each request. ``rerender(folder)`` rebuilds the report, model and PDF for free from
a saved run. Standard library only.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import xml.etree.ElementTree as ET
import zipfile

from . import exhibits, quality, report_writer as W

INPUTS = 'report-inputs'
PEER_MIN, PEER_MAX = 4, 6
HISTORY_YEARS = 16                   # the workbook reads sixteen: the first is the opening year for averages
KEY = 'report'
OUTPUT_FILES = ('report.md', 'report.html', 'report.pdf', 'model.xlsx', 'model.xlsx.keys.json', 'report-sources.json',
                'report-ledger.json', 'report-checks.json', 'exhibits.json', 'report-draft.json')
DISCLOSURE = ('*Written by a model from the company\'s filings, its peers\' filings and our model, checked by code and by '
              'a separate model review. It is valuation research and gives no investment advice.*')
# Prices of the configured models, fitted to the cost the provider reported on 74 and 75 calls of
# the saved runs of 26 to 27 November 2026 (worst residual under $1e-15); US dollars per million tokens.
PRICES = {'anthropic/claude-opus-5.5': {'input': 4.0, 'cache_read': 0.2, 'cache_write': 8.0, 'output': 20.0},
          'openai/gpt-6.2-sol': {'input': 2.0, 'cache_read': 0.1, 'cache_write': 2.5, 'output': 10.0}}
BYTES_PER_TOKEN = 3.6
# Free checks no edit to the prose can answer: they go with the findings on code-written text, never to a paid edit.
CODE_ONLY_CHECKS = frozenset({'model-checks'})                # UTF-8 bytes per token on the saved runs' prompts (prompt bytes / prompt tokens)


class ReportStageError(RuntimeError):
    """The report stage cannot continue (a missing SEC contact, a ticker outside the SEC directory)."""


# ---------------------------------------------------------------- collection
class Collector:
    """Free collection through the package's own fetchers: sec.gov (dossier, history, peers) and Yahoo (prices)."""

    def __init__(self, folder):
        self.folder = Path(folder) / INPUTS

    def dossier(self, ticker, peers=()):
        from . import dossier
        return dossier.collect_dossier(ticker, self.folder / 'dossier-cache', peers=peers)

    def history(self, cik, as_of=None):
        from . import history
        return history.collect_history(cik, cache_dir=self.folder / 'history-cache', years=HISTORY_YEARS, as_of=as_of)

    def peers(self, ticker, tickers, valuation_date, basis):
        from . import peers
        return peers.collect_peers(ticker, tickers, valuation_date=valuation_date, balance_sheet=basis,
                                   cache_dir=self.folder / 'peers-cache')

    def chart(self, ticker, price_date, since):
        from . import core, peers
        url = peers.chart_url(ticker, price_date, since=since)
        return url, core.request_json(url)

    def directory(self):
        from . import core
        from .sec_directory import load_directory
        return load_directory(core.request_json)[0]


class SavedCollector:
    """Collection from saved documents: {'dossier', 'history', 'peers', 'peers_latest', 'chart' or 'prices'} paths or dicts.

    For offline runs, replays and tests. A missing document is a collection gap, as a failed fetch is.
    """

    def __init__(self, documents, directory=None):
        self.documents, self._directory = dict(documents), directory

    def _get(self, name):
        value = self.documents.get(name)
        if value is None:
            raise LookupError(f'no saved {name}')
        if isinstance(value, (str, Path)):
            return _read(value)
        return copy.deepcopy(value)

    def dossier(self, ticker, peers=()):
        return self._get('dossier')

    def history(self, cik, as_of=None):
        return self._get('history')

    def peers(self, ticker, tickers, valuation_date, basis):
        return self._get('peers_latest' if basis == 'latest' else 'peers')

    def chart(self, ticker, price_date, since):
        if self.documents.get('chart') is None:
            raise LookupError('no saved chart')
        return None, self._get('chart')

    def saved_prices(self):
        return self._get('prices') if self.documents.get('prices') is not None else None

    def directory(self):
        if self._directory is not None:
            return self._directory
        from .sec_directory import _read_snapshot
        return _read_snapshot()['directory']


def _read(path):
    import gzip
    path = Path(path)
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(path, 'rt', encoding='utf-8') as handle:
        return json.load(handle)


def _save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.part')
    temporary.write_text(json.dumps(value, default=float), encoding='utf-8')
    os.replace(temporary, path)


def _sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def _record(state):
    return state.setdefault(KEY, {'inputs': {}, 'iteration': 0, 'reviews': [], 'status': 'collecting'})


def _collect_one(folder, state, name, function, progress):
    """Run one collection, save it under report-inputs/, and record it; a failure is a recorded gap, never a stop."""
    from .sec_http import SECContactRequired
    record = _record(state)['inputs']
    path = Path(folder) / INPUTS / f'{name}.json'
    if record.get(name, {}).get('status') == 'ok' and path.is_file():
        return _read(path)
    progress(f'Report collection: {name}')
    try:
        value = function()
    except SECContactRequired as error:
        raise ReportStageError(f'{error}') from None
    except Exception as error:  # noqa: BLE001 - one collector's failure must not stop the run; it is a recorded gap
        record[name] = {'status': 'failed', 'reason': f'{type(error).__name__}: {str(error)[:300]}'}
        return None
    _save(path, value)
    record[name] = {'status': 'ok', 'file': f'{INPUTS}/{name}.json', 'sha256': _sha(value)}
    return value


def collect_before_plan(folder, state, ticker, *, collector=None, as_of=None, progress=lambda m: None):
    """The dossier without peers and the history: free, before any paid stage."""
    collector = collector or Collector(folder)
    dossier = _collect_one(folder, state, 'dossier', lambda: collector.dossier(ticker, ()), progress)
    cik = (dossier or {}).get('cik')
    if cik is None:
        try:
            directory = collector.directory()
            cik = next((int(row['cik_str']) for row in directory.values() if row.get('ticker', '').upper() == ticker.upper()), None)
        except Exception:  # noqa: BLE001
            cik = None
    if cik is not None:
        _collect_one(folder, state, 'history', lambda: collector.history(cik, as_of), progress)
    else:
        _record(state)['inputs']['history'] = {'status': 'failed', 'reason': f'{ticker} has no SEC CIK'}
    return state


def validate_peers(raw, subject, directory):
    """(tickers, reasons, refused) from the forecast plan's peers field, checked against the SEC directory.

    The plan names four to six comparable companies, each with a one-line reason. A ticker the SEC
    directory does not list, the company itself, a repeat or an entry without a reason is refused
    with why; at most six are kept.
    """
    listed = {str(row.get('ticker', '')).upper(): row for row in (directory or {}).values() if isinstance(row, dict)}
    tickers, reasons, refused = [], {}, []
    for item in raw if isinstance(raw, list) else []:
        ticker = str(item.get('ticker') if isinstance(item, dict) else item or '').strip().upper().replace('.', '-')
        reason = str(item.get('reason') or '').strip() if isinstance(item, dict) else ''
        if not re.fullmatch(r'[A-Z][A-Z0-9-]{0,9}', ticker):
            refused.append({'ticker': ticker, 'why': 'not a ticker'})
        elif ticker == subject.upper():
            refused.append({'ticker': ticker, 'why': 'the company itself'})
        elif ticker in tickers:
            refused.append({'ticker': ticker, 'why': 'named twice'})
        elif ticker not in listed:
            refused.append({'ticker': ticker, 'why': 'not in the SEC issuer directory'})
        elif not reason:
            refused.append({'ticker': ticker, 'why': 'no reason given'})
        elif len(tickers) >= PEER_MAX:
            refused.append({'ticker': ticker, 'why': f'more than {PEER_MAX} named'})
        else:
            tickers.append(ticker)
            reasons[ticker] = reason[:300]
    return tickers, reasons, refused


def choose_peers(state, ticker, collector):
    """The peer set: the plan's (validated), or None for the SIC fallback when the plan names none that pass."""
    raw = state.get('plan_peers')
    record = _record(state)
    if not raw:
        record['peers'] = {'basis': 'sic_fallback', 'reason': 'the forecast plan names no peers', 'tickers': None}
        return None
    try:
        directory = collector.directory()
    except Exception as error:  # noqa: BLE001
        record['peers'] = {'basis': 'sic_fallback', 'tickers': None,
                           'reason': f'the SEC directory could not be read ({type(error).__name__})'}
        return None
    tickers, reasons, refused = validate_peers(raw, ticker, directory)
    if not tickers:
        record['peers'] = {'basis': 'sic_fallback', 'tickers': None, 'refused': refused,
                           'reason': 'none of the plan\'s peers passed the SEC directory check'}
        return None
    record['peers'] = {'basis': 'forecast_plan', 'tickers': tickers, 'reasons': reasons, 'refused': refused,
                       **({'note': f'the plan named {len(tickers)} valid peers; the outline asks for {PEER_MIN} to {PEER_MAX}'}
                          if len(tickers) < PEER_MIN else {})}
    return tickers


def collect_after_plan(folder, state, ticker, plan, *, collector=None, progress=lambda m: None):
    """Peers on both balance-sheet bases, the dossier with the peers' sections, and fiscal-year-end prices."""
    collector = collector or Collector(folder)
    record = _record(state)
    tickers = choose_peers(state, ticker, collector)
    day = str(plan.get('valuation_date') or '')[:10]
    peers_doc = _collect_one(folder, state, 'peers', lambda: collector.peers(ticker, tickers, day, 'fiscal_year_end'), progress)
    chosen = tickers or [c.get('ticker') for c in (peers_doc or {}).get('companies') or []
                         if c.get('ticker') != ticker and c.get('status') == 'included']
    _collect_one(folder, state, 'peers-latest', lambda: collector.peers(ticker, tickers if tickers else chosen or None, day,
                                                                        'latest'), progress)
    if chosen and record['inputs'].get('dossier-peers', {}).get('status') != 'ok':
        value = _collect_one(folder, state, 'dossier-peers', lambda: collector.dossier(ticker, tuple(chosen)), progress)
        if value is not None:
            _save(Path(folder) / INPUTS / 'dossier.json', value)
            record['inputs']['dossier'] = {'status': 'ok', 'file': f'{INPUTS}/dossier.json', 'sha256': _sha(value),
                                           'peers': chosen}
    history = _load_input(folder, state, 'history')
    if history and record['inputs'].get('prices', {}).get('status') != 'ok':
        def prices():
            saved = getattr(collector, 'saved_prices', lambda: None)()
            if saved is not None:
                return saved
            years = history.get('fiscal_years') or []
            since = years[0]['start'] if years and years[0].get('start') else (years[0]['end'] if years else None)
            url, chart = collector.chart(ticker, day, since)
            return exhibits.fiscal_year_prices(chart, ticker, history, chart_url=url)
        _collect_one(folder, state, 'prices', prices, progress)
    return state


def _load_input(folder, state, name):
    entry = _record(state)['inputs'].get(name) or {}
    path = Path(folder) / INPUTS / f'{name}.json'
    if entry.get('status') == 'ok' and path.is_file():
        return _read(path)
    return None


def inputs_status(state):
    return {name: entry.get('status') for name, entry in (_record(state).get('inputs') or {}).items()}


# ---------------------------------------------------------------- the catalog and the model
def catalog_inputs(folder, state, evidence=()):
    folder = Path(folder)
    need = lambda name: _read(folder / name) if (folder / name).is_file() else None
    return exhibits.Inputs(need('valuation.json'), need('assumptions.json'), need('sources.json'),
                           _load_input(folder, state, 'history'), _load_input(folder, state, 'peers-latest') or
                           _load_input(folder, state, 'peers'), _load_input(folder, state, 'prices'),
                           _load_input(folder, state, 'dossier'), evidence)


def build_catalog(folder, state, progress=lambda m: None):
    progress('Report: the exhibit catalog')
    inputs = catalog_inputs(folder, state)
    catalog = exhibits.catalog(inputs, cases=True)
    _save(Path(folder) / 'exhibits.json', catalog.to_dict(traces=False))
    return inputs, catalog


def _case_specs(catalog):
    """The recalculated cases the catalog's exhibits show: [(spec, value)], and the solved margins: [(spec, shape, value)]."""
    shown, solved, seen = [], [], set()

    def walk(trace):
        if not isinstance(trace, dict):
            return
        if trace.get('src') == 'case':
            spec = trace.get('case') or {}
            key = json.dumps(spec, sort_keys=True, default=str)
            if ('case', key) not in seen:
                seen.add(('case', key))
                shown.append(spec)
        elif trace.get('src') == 'solve':
            spec = trace.get('case') or {}
            key = json.dumps([spec, trace.get('shape')], sort_keys=True, default=str)
            if ('solve', key) not in seen:
                seen.add(('solve', key))
                solved.append((spec, trace.get('shape'), trace.get('value')))
        for value in trace.values():
            if isinstance(value, dict):
                walk(value)
            elif isinstance(value, list):
                for item in value:
                    walk(item)
    for record in catalog.available():
        for cell in record.cells:
            walk(cell.get('trace'))
    return shown, solved


def _param(value):
    return value['value'] if isinstance(value, dict) else value


def workbook_extras(catalog, valuation, assumptions):
    """Extras that put every case the catalog shows into the workbook as a full recalculation.

    Each case the exhibits print (a fixed return on new capital, another set of rates, a margin
    held, added in every year or in equal steps, growth added) becomes a workbook case whose value
    the workbook's Checks test against the catalog's recalculation; each solved margin becomes the
    required-margin rows of its case, with the workbook's own proof at the price.
    """
    cases_engine = getattr(getattr(catalog, 'context', None), 'cases', None)
    if cases_engine is None:
        return {}, []
    shown, solved = _case_specs(catalog)
    rows = {row.get('name'): row for row in (valuation.get('convention_panel') or {}).get('rows') or []}
    highest = (rows.get('rate_history_highest') or {}).get('observed_at')
    source = ((assumptions.get('rate_history') or {}).get('source_refs') or ['HA'])[0]
    extras = {'rate_variants': [], 'cases': [], 'paths': [], 'input_blocks': [], 'margin_proofs': ['scenario_base'],
              'case_names': {}}
    variants, held_rows, notes, keys = {}, {}, [], {}

    def variant(rates):
        basis = rates.get('basis')
        rf, erp = _param(rates.get('risk_free_rate')), _param(rates.get('equity_risk_premium'))
        if isinstance(basis, str) and basis.startswith('month:') and highest and basis[6:] == highest:
            return 'rate_history_highest', exhibits.month_label(highest) + ' rates'
        key = 'iv_median' if basis == 'median' else 'iv_' + re.sub(r'[^a-z0-9]+', '_', str(basis).lower()).strip('_')
        label = 'Median rates of the last ten years' if basis == 'median' else (
            exhibits.month_label(basis[6:]) + ' rates' if str(basis).startswith('month:') else 'Rates of the case')
        if key not in variants:
            variants[key] = {'key': key, 'label': label, 'rf': rf, 'erp': erp, 'source': source,
                             'note': 'Treasury rate and premium as the exhibit catalog recalculates them; the debt cost moves '
                                     'with the Treasury rate'}
            extras['rate_variants'].append(variants[key])
        return key, label

    def held_path(level):
        key = 'iv_held_%d' % round(level * 1e6)
        if key not in held_rows:
            held_rows[key] = {'key': 'mp_' + key, 'label': f'EBIT margin held at {100 * level:.2f}%', 'unit': '%',
                              'source': 'HA', 'values': {c: level for c in 'GHIJKLMNOP'}}
            extras['paths'].append({'family': 'margin', 'key': key, 'label': f'Margin held at {100 * level:.2f}%',
                                    'row': 'mp_' + key})
        return key

    def case_for(spec, value=None, solved_margin=None):
        spec = dict(spec)
        fields, words = {'scenario': spec.get('scenario', 'base')}, []
        if fields['scenario'] != 'base':
            words.append({'bear': 'pessimistic', 'bull': 'optimistic'}[fields['scenario']] + ' scenario')
        if spec.get('terminal_roic') is not None:
            fields.update(roic=_param(spec['terminal_roic']), roic_rule='Fixed return')
            words.append(f'{100 * fields["roic"]:.0f}% return on new capital')
        if spec.get('rates'):
            fields['variant'], label = variant(spec['rates'])
            words.append(label[:1].lower() + label[1:] if not label[:1].isdigit() and label.split()[0] not in
                         exhibits.MONTHS else label)
        margins = spec.get('margins') or {}
        if 'held' in margins:
            fields['margin'] = held_path(_param(margins['held']))
            words.append(f'margin held at {100 * _param(margins["held"]):.1f}%')
        elif margins:
            added = _param(margins.get('added'))
            fields['margin_add' if margins.get('shape') == 'level' else 'margin_ramp'] = added
            words.append(('margin %+.2f points in every year' if margins.get('shape') == 'level'
                          else 'margin %+.2f points by the last year, in equal steps') % (100 * added))
        if spec.get('growth_added') is not None:
            fields['growth_add'] = _param(spec['growth_added'])
            words.append('growth %+.0f point%s a year' % (100 * fields['growth_add'], '' if abs(fields['growth_add']) <= .01 else 's'))
        key = 'iv_' + hashlib.sha256(json.dumps(fields, sort_keys=True, default=str).encode()).hexdigest()[:10]
        if key in keys:
            return keys[key]
        label = 'Report case: ' + (', '.join(words) if words else 'base case')
        try:
            engine = value if value is not None else cases_engine.evaluate(spec)['scenarios'][fields['scenario']]['per_share_value']
        except Exception as error:  # noqa: BLE001
            notes.append(f'{label}: not recalculated ({type(error).__name__})')
            return None
        if not words:
            keys[key] = 'scenario_base'
            return 'scenario_base'
        extras['cases'].append(dict(fields, key=key, label=label, engine=engine, source='HA', group='extra',
                                    note='A case the report\'s exhibits show, recalculated by the exhibit catalog'))
        extras['case_names'][key] = label
        keys[key] = key
        return key
    for spec in shown:
        case_for(spec)
    for spec, shape, value in solved:
        base = {k: v for k, v in spec.items() if k != 'margins'}
        key = case_for(base)
        if key and key not in extras['margin_proofs']:
            extras['margin_proofs'].append(key)
    if held_rows:
        extras['input_blocks'].append({'title': 'Margin paths held at a level, for the cases the report shows',
                                       'rows': list(held_rows.values())})
    return {k: v for k, v in extras.items() if v}, notes


def build_model(folder, state, catalog, progress=lambda m: None):
    """Build model.xlsx with every catalog case added; returns (summary or None, keys or None, values or {})."""
    from .workbook import WorkbookError, build_workbook
    folder = Path(folder)
    record = _record(state)
    history, peers_fye = _load_input(folder, state, 'history'), _load_input(folder, state, 'peers')
    latest = _load_input(folder, state, 'peers-latest')
    if not history or not (peers_fye or latest):
        record['model'] = {'status': 'not_built', 'reason': 'the history or the peer comparison was not collected'}
        return None, None, {}
    valuation, assumptions = _read(folder / 'valuation.json'), _read(folder / 'assumptions.json')
    extras, notes = workbook_extras(catalog, valuation, assumptions)
    progress('Report: the workbook')
    out = folder / 'model.xlsx'
    # Strict first; a workbook whose own checks fail is still saved last, with its failures named, so the report
    # has its model and its reader sees on the Cover and in report-checks.json what does not tie.
    attempts = [('with every case the exhibits show', extras, True), ('without the exhibits\' cases', {}, True),
                ('with every case the exhibits show, saved with failing checks', extras, False)]
    failures = []
    for label, chosen, strict in attempts:
        try:
            summary = build_workbook(str(folder), history, peers_fye or latest, str(out), peers_latest=latest,
                                     extras=chosen or None, built=str(valuation.get('valuation_date') or '')[:10] or None,
                                     strict=strict)
        except (WorkbookError, ValueError, KeyError, TypeError, IndexError, ZeroDivisionError) as error:
            failures.append(f'{label}: {type(error).__name__}: {str(error)[:400]}')
            continue
        keys = _read(str(out) + '.keys.json')
        values = read_workbook(out)
        ok = summary.get('master') == 'OK' and summary.get('engine') == 'OK' and not summary.get('error_values')
        record['model'] = {'status': 'built' if ok else 'built_with_failing_checks', 'cases': summary.get('cases'),
                           'master': summary.get('master'), 'engine': summary.get('engine'),
                           'formulas': summary.get('formulas'), 'extras': label,
                           'report_cases': len(chosen.get('cases') or []), 'case_notes': notes,
                           **({'failing_checks': list(summary.get('failing') or [])[:20]} if not ok else {}),
                           **({'earlier_attempts': failures} if failures else {})}
        return summary, keys, values
    last = failures[-1] if failures else None
    record['model'] = {'status': 'failed', 'reason': last}
    return None, None, {}


def read_workbook(path):
    """{sheet: {(row, column letter): cached value}} from an .xlsx, standard library only."""
    ns = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
          'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
    out = {}
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        shared = []
        if 'xl/sharedStrings.xml' in names:
            root = ET.fromstring(archive.read('xl/sharedStrings.xml'))
            shared = [''.join(t.text or '' for t in si.iter('{%s}t' % ns['m'])) for si in root.findall('m:si', ns)]
        rels = ET.fromstring(archive.read('xl/_rels/workbook.xml.rels'))
        targets = {rel.get('Id'): rel.get('Target') for rel in rels}
        book = ET.fromstring(archive.read('xl/workbook.xml'))
        for sheet in book.find('m:sheets', ns):
            target = targets.get(sheet.get('{%s}id' % ns['r']), '')
            target = target.lstrip('/')
            target = target if target.startswith('xl/') else 'xl/' + target
            cells = {}
            for cell in ET.fromstring(archive.read(target)).iter('{%s}c' % ns['m']):
                ref, kind = cell.get('r'), cell.get('t')
                v = cell.find('m:v', ns)
                if v is None or v.text is None:
                    inline = cell.find('m:is', ns)
                    if inline is not None:
                        cells[_ref(ref)] = ''.join(t.text or '' for t in inline.iter('{%s}t' % ns['m']))
                    continue
                if kind == 's':
                    value = shared[int(v.text)]
                elif kind in ('str', 'e'):
                    value = v.text
                elif kind == 'b':
                    value = bool(int(v.text))
                else:
                    try:
                        value = float(v.text)
                    except ValueError:
                        value = v.text
                cells[_ref(ref)] = value
            out[sheet.get('name')] = cells
    return out


def _ref(ref):
    match = re.match(r'([A-Z]+)(\d+)', ref or '')
    return (int(match.group(2)), match.group(1)) if match else (0, ref)


def _cell(values, sheet, row, column):
    if row is None:
        return None
    return (values.get(sheet) or {}).get((int(row), column))


# ---------------------------------------------------------------- what code writes: tiles, meta line, appendix, sources
def _fmt_money(value, decimals=0):
    if not isinstance(value, (int, float)):
        return 'n.a.'
    return ('-' if value < 0 else '') + f'${abs(value):,.{decimals}f}'


def _fact(catalog, key, predicate):
    try:
        record = catalog[key]
    except KeyError:
        return None
    if not record.available:
        return None
    return next((f for f in record.facts if predicate(f)), None)


def tiles(inputs, catalog):
    """The key-figure row: share price, our value, the range, value / price, the margin now and in the base case's last year."""
    v = inputs.v
    price = v.num('market_price')
    base, bear, bull = (v.num('scenarios', s, 'per_share_value') for s in ('base', 'bear', 'bull'))
    out = [(_fmt_money(price), 'Share price', f'{exhibits.long_date(inputs.price_date)} close'),
           (_fmt_money(base), 'Our value', 'standard method, base case')]
    if bear is not None and bull is not None:
        out.append((f'{_fmt_money(bear)} to {_fmt_money(bull)}', 'Range', 'pessimistic to optimistic'))
    if price and base is not None:
        out.append((f'{base / price:.2f}', 'Value / price', 'base case'))
    first = inputs.cf('base', 1, 'ebit_margin') if inputs.horizon else None
    last = inputs.cf('base', inputs.horizon, 'ebit_margin') if inputs.horizon else None
    reported = v.num('forecast_continuity', 'reported_operating_margin')
    if reported is not None:
        out.append((f'{100 * reported:.1f}%', 'Operating margin', f'{inputs.fy(inputs.base_fy)}, reported' if inputs.base_fy else 'reported'))
    elif first is not None:
        out.append((f'{100 * first:.1f}%', 'Operating margin', 'first forecast year'))
    if last is not None:
        out.append((f'{100 * last:.1f}%', 'Operating margin', f'{inputs.forecast_fy(inputs.horizon)}, base case'))
    # The floor on the most generous terms credited: the lowest margin the price requires at a 15% return on new
    # capital, reached in equal steps by the last forecast year (house style rule 9; report v3.8's 7.3%).
    floor = _fact(catalog, 'required_margin_steps', lambda f: f.get('id') == 'lowest_operating_margin_the_price_requires_at_a_15_return_cells')
    if floor is not None and isinstance(floor.get('value'), (int, float)):
        out.append((f'{100 * floor["value"]:.1f}%', 'Price needs', f'margin by {inputs.forecast_fy(inputs.horizon)}, at least'))
    return out[:7]


def meta_line(inputs, state):
    """The line under the title: who, when, the price and where it came from, the fiscal year, the model link."""
    history = inputs.records.get('history') or {}
    issuer = (history.get('entity') or inputs.name)
    end = inputs.base_end
    fiscal = ''
    if end:
        fiscal = f' Fiscal years end in {exhibits.MONTHS[int(end[5:7]) - 1]}.'
    price = inputs.price
    return (f'*{issuer} ({inputs.ticker or state.get("ticker")}). Valued {exhibits.long_date(inputs.v.raw("valuation_date"))}. '
            f'Share price {_fmt_money(price, 2)} at the {exhibits.long_date(inputs.price_date)} close.{fiscal} '
            f'Model: [[excel]].*')


def financial_appendix(keys, values, inputs):
    """The financial appendix generated from the recalculated workbook: history, forecast, cash flows, rates, bridge, cases."""
    if not keys or not values:
        return {'title': 'Financial appendix', 'intro': 'The workbook could not be built for this run, so the appendix '
                'is not shown; the exhibits are drawn from the saved valuation.', 'tables': []}
    hist, cases = 'Historicals', 'Cases'
    H, CK = keys.get('H') or {}, keys.get('CK') or []
    head_row = 6
    columns = [c for c in 'EFGHIJKLMNOPQRS' if isinstance(_cell(values, hist, head_row, c), (int, float))]
    columns = columns[-6:]
    years = [inputs.fy(int(_cell(values, hist, head_row, c))) for c in columns]
    tables = []

    def money(v):
        return 'n.a.' if not isinstance(v, (int, float)) else f'{v / 1000:,.1f}'

    def pct(v):
        return 'n.a.' if not isinstance(v, (int, float)) else f'{100 * v:.1f}%'

    lines = [('Revenue', 'rev', money), ('Gross profit', 'gp', money), ('Operating income', 'opinc', money),
             ('Operating margin', 'opm', pct), ('Net income', 'ni', money), ('Diluted EPS ($)', 'eps', lambda v: 'n.a.'
              if not isinstance(v, (int, float)) else f'{v:,.2f}'), ('Capital expenditure', 'capex', money),
             ('Depreciation and amortization', 'da', money)]
    rows = []
    for label, key, form in lines:
        if key in H:
            rows.append([label] + [form(_cell(values, hist, H[key], c)) for c in columns])
    if rows and columns:
        tables.append({'title': 'Reported history, $B unless stated', 'head': [''] + years, 'rows': rows,
                       'source': 'Source: the company\'s annual reports, as reported to the SEC. Model sheet: Historicals.'})
    if CK:
        base = CK[0]
        year_cols = list('GHIJKLMNOP')[:max(1, inputs.horizon or 10)]
        labels = [inputs.forecast_fy(t + 1) for t in range(len(year_cols))]
        frows = []
        for label, key, form in (('Revenue', 'rev', money), ('Revenue growth', 'g', pct), ('EBIT margin', 'mg', pct),
                                 ('NOPAT', 'nopat', money), ('Net new investment', 'reinv', money),
                                 ('Free cash flow to the firm', 'fcff', money), ('Discount factor', 'df',
                                  lambda v: 'n.a.' if not isinstance(v, (int, float)) else f'{v:.3f}')):
            if key in base:
                frows.append([label] + [form(_cell(values, cases, base[key], c)) for c in year_cols])
        if frows:
            tables.append({'title': 'The base case forward, $B unless stated', 'head': [''] + labels, 'rows': frows,
                           'source': 'Source: our model, base scenario, recalculated in full. Model sheet: Cases.'})
        bridge = []
        for label, key, form in (('Present value of the forecast years', 'spv', money),
                                 ('Present value of the continuing value', 'pvtv', money), ('Enterprise value', 'ev', money),
                                 ('Net debt and other claims', 'bridge', money), ('Equity value', 'eq', money),
                                 ('Diluted shares (millions)', 'sh', lambda v: 'n.a.' if not isinstance(v, (int, float)) else f'{v:,.0f}'),
                                 ('Value per share ($)', 'vps', lambda v: 'n.a.' if not isinstance(v, (int, float)) else f'{v:,.2f}')):
            if key in base:
                bridge.append([label, form(_cell(values, cases, base[key], 'E'))])
        if bridge:
            tables.append({'title': 'From enterprise value to value per share, base case', 'head': ['', '$B unless stated'],
                           'rows': bridge, 'cls': 'narrow',
                           'source': 'Source: our model. Model sheet: Cases.'})
    W_ = keys.get('W') or {}
    rate_rows = []
    for label, key in (('Treasury rate', 'rf'), ('Equity risk premium', 'erp'), ('Levered beta', 'bl'),
                       ('Cost of equity', 'coe'), ('Pretax cost of debt', 'kd'), ('After-tax cost of debt', 'kdat')):
        if key in W_:
            value = _cell(values, 'WACC', W_[key], 'E')
            rate_rows.append([label, (f'{value:.2f}' if key == 'bl' else pct(value)) if isinstance(value, (int, float)) else 'n.a.'])
    if rate_rows:
        tables.append({'title': 'Cost of capital at the run\'s rates', 'head': ['', 'Base case'], 'rows': rate_rows,
                       'cls': 'narrow', 'source': 'Source: our model. Model sheet: WACC.'})
    case_rows = []
    for name, entry in zip(keys.get('cases') or [], CK):
        value = _cell(values, cases, entry.get('vps'), 'E')
        if isinstance(value, (int, float)):
            case_rows.append([name, f'{value:,.2f}'])
    if case_rows:
        tables.append({'title': 'Every case in the model: value per share ($)', 'head': ['Case', 'Value per share'],
                       'rows': case_rows, 'cls': 'narrow',
                       'source': 'Source: our model; each case is a full recalculation on the Cases sheet, tested against '
                                 'the valuation on the Checks sheet.'})
    status = keys.get('master')
    note = ('The method\'s conventions: free cash flow to the firm over ten forecast years; after them new capital earns '
            'the terminal discount rate (the standard method), so growth after the forecast adds no value; growth after '
            'the forecast follows the Treasury rate; each alternative case changes one convention or input and is '
            'recalculated in full.')
    master = _cell(values, 'Checks', status, 'I') if isinstance(status, int) else None
    if master is not None:
        note += f' The model\'s Checks sheet reads {master}.'
    return {'title': 'Financial appendix', 'intro': 'Drawn from the recalculated workbook ([[excel]]).', 'tables': tables,
            'note': note}


def source_list(cited, sources, dossier):
    """[{'group', 'items'}] of every cited source, each linked where it has a public address."""
    by_id = {s.get('id'): s for s in sources or [] if isinstance(s, dict)}
    docs = {d.get('doc_id'): d for d in (dossier or {}).get('documents', [])}
    subject = (dossier or {}).get('ticker')
    groups = {'company': [], 'peers': [], 'other': []}
    for identifier in cited:
        if identifier.startswith('D') and identifier in docs:
            d = docs[identifier]
            text = f'{d.get("issuer") or d.get("ticker")}, {d.get("form")}' + (f' {d.get("exhibit")}' if d.get('exhibit') else '') + \
                   (f', period {d.get("period")}' if d.get('period') else '') + (f', filed {d.get("filing_date")}' if d.get('filing_date') else '')
            item = {'text': text, 'url': d.get('url')} if d.get('url') else {'text': text}
            groups['company' if d.get('ticker') == subject else 'peers'].append(item)
        elif identifier in by_id:
            s = by_id[identifier]
            text = str(s.get('title') or identifier)[:200]
            item = {'text': text, 'url': s.get('url')} if str(s.get('url') or '').startswith('http') else {'text': text}
            groups['company' if s.get('source_tier') == 'regulatory_primary' else 'other'].append(item)
    out = []
    for key, title in (('company', 'The company'), ('peers', 'Competitors'), ('other', 'Market data, rates and other sources')):
        if groups[key]:
            out.append({'group': title, 'items': groups[key]})
    out.append({'group': 'The model', 'items': [{'text': 'model.xlsx: the workbook behind every exhibit and value'}]})
    return out


# ---------------------------------------------------------------- the reading copy
class Material:
    """Everything one assembly of the report needs and yields."""

    def __init__(self, folder, state, inputs, catalog, keys, values):
        self.folder, self.state, self.inputs, self.catalog = Path(folder), state, inputs, catalog
        self.keys, self.values = keys, values
        self.dossier = inputs.dossier

    def records(self, evidence_records):
        out = {r.key: r for r in self.catalog.available()}
        out.update({r.key: r for r in evidence_records if r.available})
        return out


def evidence_records(inputs, tables):
    out = []
    for spec in tables or []:
        record, problems = exhibits.evidence_exhibit(spec, inputs)
        out.append(record)
    return out


def trace_material(material, evidence):
    """Trace pools of the model: valuation, plan, catalog facts and cells, workbook values, evidence cells."""
    folder = material.folder
    computed = []
    for name in ('valuation.json', 'assumptions.json'):
        if (folder / name).is_file():
            computed.append(_read(folder / name))
    numbers = []
    for record in list(material.catalog.available()) + [r for r in evidence if r.available]:
        numbers += [c['value'] for c in record.cells if isinstance(c.get('value'), (int, float))]
        for fact in record.facts:
            numbers += [fact[k] for k in ('value', 'start', 'end', 'gap', 'runner_up_value', 'pct_change', 'multiple', 'size')
                        if isinstance(fact.get(k), (int, float)) and not isinstance(fact.get(k), bool)]
    for sheet in (material.values or {}).values():
        numbers += [v for v in sheet.values() if isinstance(v, float)]
    computed.append(numbers)
    # Workbook amounts are in millions: their billions and units trace too.
    computed.append([v * 1e6 for v in numbers if isinstance(v, float) and abs(v) >= 1])
    pools = quality.trace_pools([], computed)
    return pools


def source_texts(sources, dossier):
    out = {}
    for s in sources or []:
        if isinstance(s, dict) and s.get('id'):
            out[s['id']] = json.dumps(s.get('data'), default=str)[:400000]
    for d in (dossier or {}).get('documents', []):
        out[d.get('doc_id')] = '\n'.join(section.get('text', '') for section in d.get('sections', []))
    return out


def assemble(material, draft):
    """(markdown, info, exhibits for render_report, evidence records) for one draft."""
    evidence = evidence_records(material.inputs, draft.get('evidence_tables'))
    records = material.records(evidence)
    markdown, info = W.assemble(draft, records, meta_line=meta_line(material.inputs, material.state),
                                disclosure=DISCLOSURE)
    rendered = {}
    for key in dict.fromkeys(info['placed']):
        record = records.get(key)
        if record is not None:
            try:
                rendered[key] = record.render()
            except Exception as error:  # noqa: BLE001 - a chart that cannot draw is a recorded problem, not a stop
                info.setdefault('render_problems', []).append(f'{key}: {type(error).__name__}: {str(error)[:200]}')
    return markdown, info, rendered, evidence


def check_material(material, draft, info, evidence, printed=None, body_pages=None):
    record = {'first': None, 'last': None}
    years = material.inputs.years
    if years:
        record = {'first': years[0], 'last': years[-1]}
    for doc in (material.dossier or {}).get('documents', []):
        if doc.get('role') == 'earlier_annual_report' and doc.get('period'):
            try:
                year = int(str(doc['period'])[:4])
                record['first'] = year if record['first'] is None else min(record['first'], year)
            except ValueError:
                pass
    extremes = [f['value'] for r in material.catalog.available() for f in r.facts
                if f.get('kind') in ('extreme', 'since', 'only', 'all') and isinstance(f.get('value'), (int, float))]
    signposts = None
    try:
        sp = material.catalog['signposts']
        signposts = sp.to_dict(traces=False) if sp.available else None
    except KeyError:
        signposts = None
    placed = info['placed']
    available = [r.key for r in material.catalog.available()] + [r.key for r in evidence if r.available]
    return {'draft': draft['body'], 'reading': info.get('reading', ''), 'titles': info['titles'],
            'evidence': [{'key': r.key, 'status': r.status, 'problems': [r.reason] if r.reason else []} for r in evidence],
            'placed': placed, 'available': available, 'sections': W.numbered_sections(draft['body']),
            'required': W.REQUIRED_KINDS, 'pools': trace_material(material, evidence),
            'source_texts': source_texts(material.inputs.records.get('sources'), material.dossier),
            'record': record, 'extremes': extremes, 'signposts': signposts,
            'key_variable': draft.get('key_variable') or {}, 'printed': printed, 'body_pages': body_pages}


def render(material, draft, *, pdf=True, fonts=False, progress=lambda m: None):
    """Write report.md, report.html, report.pdf and the side files; return (checks, info, print result).

    fonts=True (a real run) lets the PDF printer fetch the house face, Spectral, from Google Fonts and nothing else;
    without it the PDF is printed offline in the fallback serif, and the print note says so."""
    from . import report_html
    folder = material.folder
    markdown, info, rendered, evidence = assemble(material, draft)
    appendix = financial_appendix(material.keys, material.values, material.inputs)
    sources = source_list(info['cited'], material.inputs.records.get('sources'), material.dossier)
    page_title = re.search(r'^# (.+)$', markdown, re.M)
    report = report_html.render_report(markdown, rendered, tiles=tiles(material.inputs, material.catalog),
                                       excel='model.xlsx' if (folder / 'model.xlsx').is_file() else None,
                                       appendix=appendix, sources=sources,
                                       title=(page_title.group(1) if page_title else material.inputs.name),
                                       kicker=f'{material.inputs.name}: valuation research', strict=False)
    reading = markdown.replace('[[financial-appendix]]', '')
    copy_md = _markdown_copy(markdown, sources, appendix)
    (folder / 'report.md').write_text(copy_md, encoding='utf-8')
    records = material.records(evidence)
    info['review_copy'] = review_copy(copy_md, records)
    (folder / 'report-review-copy.md').write_text(info['review_copy'], encoding='utf-8')
    (folder / 'report.html').write_text(str(report), encoding='utf-8')
    info['reading'] = reading
    info['render_problems'] = list(info.get('render_problems') or []) + list(getattr(report, 'problems', []) or [])
    printed, body_pages = None, None
    result = None
    if pdf:
        progress('Report: printing the PDF')
        result = report_html.print_pdf(folder / 'report.html', folder / 'report.pdf', fonts=fonts)
        if result.get('ok'):
            printed = result.get('printed') or {}
            sections = printed.get('sections') or {}
            appendix_page = min((page for sid, page in sections.items() if str(sid).startswith(('appendix', 'financial'))),
                                default=None)
            body_pages = (appendix_page - 1) if appendix_page else printed.get('pages')
        elif (folder / 'report.pdf').exists():
            (folder / 'report.pdf').unlink()
    checks = quality.report_checks(check_material(material, draft, info, evidence, printed, body_pages))
    model = (material.state.get(KEY) or {}).get('model') or {}
    if model.get('status') != 'built':
        checks.append({'id': 'model-checks', 'severity': 'major',
                       'issue': ('The workbook was saved but its own checks fail, so a value printed may not tie to the model.'
                                 if model.get('status') == 'built_with_failing_checks' else
                                 'The workbook could not be built, so no value printed can be shown to be a model case.'),
                       'fix': 'A code fix: the workbook or its inputs (the writer cannot answer this).',
                       'items': list(model.get('failing_checks') or [model.get('reason') or ''])[:20]})
    if info['render_problems']:
        checks.append({'id': 'render-problems', 'severity': 'major', 'issue': 'The renderer reported problems in the body.',
                       'fix': 'Correct the dialect where the problem is named.', 'items': info['render_problems'][:40]})
    _save(folder / 'report-sources.json', sources)
    _save(folder / 'report-ledger.json', info['ledger'])
    _save(folder / 'report-checks.json', {'checks': checks, 'titles': info['titles'], 'print': (result or {}).get('note')})
    _save(folder / 'report-draft.json', dict(draft, schema=W.SCHEMA))
    return checks, info, result


def _markdown_copy(markdown, sources, appendix):
    """report.md: the reading copy as Markdown, with the appendix tables and the sources written out."""
    from . import report_html
    md = markdown
    lines = []
    for table in appendix.get('tables') or []:
        lines += [f'**{table["title"]}**', '', '| ' + ' | '.join(table['head']) + ' |',
                  '|' + '|'.join('---' for _ in table['head']) + '|']
        lines += ['| ' + ' | '.join(str(c) for c in row) + ' |' for row in table['rows']]
        lines += ['', table.get('source', ''), '']
    block = '## Financial appendix\n\n' + (appendix.get('intro', '') + '\n\n' if appendix.get('intro') else '') + '\n'.join(lines) + \
            ('\n' + appendix['note'] + '\n' if appendix.get('note') else '')
    md = md.replace('[[financial-appendix]]', block)
    md = md.replace('[[excel]]', '[model.xlsx](model.xlsx)').replace('[[tiles]]', '').replace('[[contents]]', '')
    try:
        md, _ = report_html.number_exhibits(md)
    except report_html.ReportError:
        pass                                   # the checks report the broken references; the copy keeps the keys
    return md.rstrip() + '\n\n' + report_html._sources_md(sources) + '\n'


def _text_table(record):
    """An exhibit's numbers as a pipe table, for the reviewer (charts included)."""
    data = record.data if isinstance(record.data, dict) else {}
    head, rows = data.get('columns') or [], data.get('rows') or []
    if not head and isinstance(record.args, dict) and record.args.get('head'):
        head, rows = record.args['head'], record.args.get('rows') or []

    def cell(value):
        if isinstance(value, float):
            return f'{value:,.4g}' if abs(value) < 1e6 else f'{value:,.0f}'
        return re.sub(r'\s+', ' ', str(value if value is not None else '')).replace('|', '/')
    if not head:
        return '(no table data)'
    lines = ['| ' + ' | '.join(cell(h) for h in head) + ' |', '|' + '|'.join('---' for _ in head) + '|']
    for row in rows[:60]:
        row = list(row) + [''] * (len(head) - len(row))
        lines.append('| ' + ' | '.join(cell(v) for v in row[:len(head)]) + ' |')
    return '\n'.join(lines)


def review_copy(markdown, records):
    """The report as the reviewer reads it: the reading copy with every exhibit's numbers written out as a table."""
    def swap(match):
        record = records.get(match.group(2))
        return _text_table(record) if record is not None else match.group(0)
    return re.sub(r'^\[\[(chart|table):([a-z0-9_]+)\]\]$', swap, markdown, flags=re.M)


# ---------------------------------------------------------------- the paid part
BRIEF_SCENARIO_FIELDS = ('per_share_value', 'value_to_price', 'enterprise_value', 'equity_value', 'net_debt', 'diluted_shares',
                         'pv_forecast_fcff', 'pv_terminal_value', 'terminal_value_fraction', 'initial_rate', 'terminal_rate',
                         'terminal_growth', 'terminal_roic_applied', 'explicit_forecast_years')


def valuation_text(plan, result):
    """The valuation as the writer and the reviewer read it: values, conventions, requirements and cases, compactly.

    The exhibits' facts and the workbook's cases carry the detail; the full valuation context (about 175 KB on
    Coca-Cola) would double the cached prefix for no figure the report may print that they lack.
    """
    from .prompt_context import rounded
    result = result or {}
    brief = {'valuation_date': result.get('valuation_date'), 'currency': result.get('currency'),
             'market_price': result.get('market_price'),
             'scenarios': {name: {field: scenario.get(field) for field in BRIEF_SCENARIO_FIELDS if field in scenario}
                           for name, scenario in (result.get('scenarios') or {}).items()},
             'conventions': [{k: row.get(k) for k in ('name', 'label', 'per_share_value', 'dollar_delta', 'status')}
                             for row in (result.get('convention_panel') or {}).get('rows') or []],
             'counterfactuals': {name: {k: value.get(k) for k in ('per_share_value', 'value_to_price', 'label') if k in value}
                                 for name, value in (result.get('counterfactuals') or {}).items() if isinstance(value, dict)},
             'price_requirements': [{k: row.get(k) for k in ('input', 'label', 'house', 'needed', 'status')}
                                    for row in (result.get('price_requirements') or {}).get('rows') or []],
             'reverse_dcf': {k: v for k, v in (result.get('reverse_dcf') or {}).items() if k != 'solution_projections'},
             'implied_return_at_price': result.get('implied_return_at_price'),
             'index_benchmark': {k: v for k, v in (result.get('index_benchmark') or {}).items() if not isinstance(v, (list, dict))},
             'monitoring': result.get('monitoring'),
             'forecast_continuity': result.get('forecast_continuity'),
             'scenario_rationales': (plan or {}).get('scenario_rationales')}
    return json.dumps(rounded(brief), separators=(',', ':'), default=str)[:60000]


def _draft_from_text(text):
    draft = W.parse_writer(text)
    return {'body': draft['body'], 'key_variable': draft['key_variable'], 'evidence_tables': draft['evidence_tables']}


def run(ctx):
    """The stage after the valuation. ``ctx`` is a dict the pipeline builds:

    folder, state, ticker, plan, result, call (the pipeline's cached, reserved model call), checkpoint,
    progress, strong (writer model), reviewer, max_revisions, collector (optional), pdf (bool),
    draft (an optional provided writer text), reasoning ('stage name' -> None).
    Returns the report record (also in state['report']).
    """
    folder, state = Path(ctx['folder']), ctx['state']
    progress, checkpoint, call = ctx.get('progress', lambda m: None), ctx.get('checkpoint', lambda: None), ctx['call']
    record = _record(state)
    collect_after_plan(folder, state, ctx['ticker'], ctx['plan'], collector=ctx.get('collector'), progress=progress)
    checkpoint()
    inputs, catalog = build_catalog(folder, state, progress)
    summary, keys, values = build_model(folder, state, catalog, progress)
    checkpoint()
    material = Material(folder, state, inputs, catalog, keys, values)
    dossier = inputs.dossier
    from .dossier import reading_copy
    reading = ''
    if dossier:
        try:
            reading = reading_copy(dossier, W.READING_COPY_WORDS)['text']
        except (ValueError, KeyError, TypeError) as error:
            record.setdefault('gaps', []).append(f'the dossier\'s reading copy failed: {error}')
    gaps = [f'{name}: {entry.get("reason")}' for name, entry in record['inputs'].items() if entry.get('status') != 'ok']
    gaps += [' '.join(str(part) for part in (g.get('ticker'), g.get('role'), g.get('section')) if part) + ': ' + str(g.get('reason'))
             if isinstance(g, dict) else str(g) for g in (dossier or {}).get('gaps', [])[:10] if g]
    prefix, prompt = W.writer_prompt(company=inputs.name, ticker=ctx['ticker'], reading=reading, catalog=catalog,
                                     keys=keys, valuation_text=valuation_text(ctx['plan'], ctx['result']),
                                     sources=inputs.records.get('sources'), dossier=dossier, gaps=gaps)
    record['prompt_bytes'] = {'prefix': len(prefix.encode()), 'writer': len(prompt.encode())}
    valued = _sha({'plan': ctx['plan'], 'result': ctx['result']})
    if record.get('draft') and record.get('valuation_sha256') not in (None, valued) and not ctx.get('draft'):
        # The valuation changed since the draft was written: its figures are stale, so it is drafted again.
        for field in ('draft', 'reviews', 'fixed', 'status'):
            record.pop(field, None)
    record['valuation_sha256'] = valued
    if not record.get('draft'):
        text = ctx.get('draft') or call('report_draft', ctx['strong'], prompt, tokens=W.REPORT_TOKENS, prefix=prefix)
        try:
            record['draft'] = _draft_from_text(text)
        except W.DraftError as error:
            text = call('report_draft_format', ctx['strong'], 'Your report could not be read: ' + str(error) +
                        '. Return it again in the writer\'s dialect, the body between <<<REPORT and REPORT>>> and the data '
                        'between <<<DATA and DATA>>>, changing nothing else.\n' + W.WRITER_FORMAT + '\nYour response:\n' +
                        text[:400000], tokens=W.REPORT_TOKENS)
            record['draft'] = _draft_from_text(text)
        record['draft_origin'] = 'provided' if ctx.get('draft') else 'writer'
        record['iteration'] = 0
        record['reviews'] = []
        checkpoint()
    max_revisions = int(ctx.get('max_revisions', 3))
    pdf = ctx.get('pdf', True)
    # A real run (the live collector) prints in Spectral, fetched from Google Fonts; a run given its own collector (an
    # offline run, a replay, a test) keeps the network off.
    fonts = ctx.get('fonts', ctx.get('collector') is None)
    while True:
        iteration = record['iteration']
        draft = record['draft']
        checks, info, printed = render(material, draft, pdf=pdf, fonts=fonts, progress=progress)
        fixable = [c for c in checks if c['severity'] in ('blocker', 'major') and c['id'] not in
                   ('page-count', 'words-per-page', 'white-space', 'render-problems') and c['id'] not in CODE_ONLY_CHECKS]
        fixed = record.setdefault('fixed', [])
        attempted = _sha([[c['id'], c.get('items')] for c in fixable])
        # The same problems an earlier fix call left in place are not sent again: it declined to change them.
        repeated = attempted in (record.get('fix_attempts') or [])
        if fixable and iteration not in fixed and not repeated:
            fixed.append(iteration)
            record.setdefault('fix_attempts', []).append(attempted)
            response = call(f'report_fix_{iteration}', ctx['strong'], W.FIX_INSTRUCTIONS + '\n' + W.TITLE_RULES +
                            '\nProblems:\n' + json.dumps(fixable)[:60000] + '\nBody:\n' + draft['body'],
                            tokens=W.FIX_TOKENS, prefix=prefix)
            edits, tables = W.parse_edits(response)
            pools = check_material(material, draft, info, evidence_records(inputs, draft.get('evidence_tables')))['pools']
            body, applied = W.apply_edits(draft['body'], edits or [], {c['id']: c for c in fixable}, pools)
            record['draft'] = dict(draft, body=body, evidence_tables=W.merge_tables(draft.get('evidence_tables') or [], tables))
            _save(folder / 'reviews' / f'report-fix-{iteration}.json', {'checks': [c['id'] for c in fixable], 'edits': applied})
            checkpoint()
            checks, info, printed = render(material, record['draft'], pdf=pdf, fonts=fonts, progress=progress)
            draft = record['draft']
        visible = info['review_copy']
        deterministic = [{'id': c['id'], 'severity': c['severity'], 'issue': c['issue'] + (
            ' Examples: ' + '; '.join(str(i)[:160] for i in c.get('items', [])[:6]) if c.get('items') else ''),
            'fix': c['fix'], 'source_refs': [], 'origin': 'free_check'} for c in checks]
        review = _review(ctx, material, visible, deterministic, record, prefix_parts=(reading, catalog, keys))
        titles = [t.get('text') for t in info['titles']]
        computed = [f for f in review['findings'] if (f.get('origin') == 'free_check' and f['id'] in CODE_ONLY_CHECKS) or
                    (f.get('origin') != 'free_check' and W.computed_text_finding(f, draft['body'], titles))]
        prose = [f for f in review['findings'] if f not in computed]
        material_findings = [f for f in prose if f['severity'] in ('blocker', 'major')]
        record_entry = {'iteration': iteration, 'verdict': 'revise' if material_findings or any(
            f['severity'] in ('blocker', 'major') for f in computed) else 'pass',
            'findings': prose, 'computed_text_findings': computed, 'checks': [c['id'] for c in checks],
            'review_model': ctx['reviewer'], 'author_model': ctx['strong']}
        record['reviews'] = [r for r in record['reviews'] if r['iteration'] != iteration] + [record_entry]
        _save(folder / 'reviews' / f'report-review-{iteration}.json', record_entry)
        if computed:
            _save(folder / 'report-computed-text-findings.json', {
                'iteration': iteration, 'basis': 'Findings that quote text code writes (subtitles, tables, source lines, the '
                'tiles, the meta line, the financial appendix). No edit can change it; fix it in code.', 'findings': computed})
        checkpoint()
        if not material_findings:
            record['status'] = 'reviewed' if not any(f['severity'] in ('blocker', 'major') for f in computed) else 'computed_text_open'
            break
        if iteration >= max_revisions:
            record['status'] = 'unresolved_findings'
            break
        response = call(f'report_edits_{iteration + 1}', ctx['strong'], W.EDIT_INSTRUCTIONS + '\n' + W.TITLE_RULES + '\n' +
                        W.REPORT_RUBRIC + '\nFindings:\n' + json.dumps([{k: f.get(k) for k in ('id', 'severity', 'rule', 'issue',
                        'current_excerpt', 'fix', 'source_refs')} for f in prose])[:80000] + '\nBody:\n' + draft['body'],
                        tokens=W.EDIT_TOKENS, prefix=prefix)
        edits, tables = W.parse_edits(response)
        pools = check_material(material, draft, info, evidence_records(inputs, draft.get('evidence_tables')))['pools']
        body, applied = W.apply_edits(draft['body'], edits or [], {f['id']: f for f in prose}, pools)
        record['draft'] = dict(draft, body=body, evidence_tables=W.merge_tables(draft.get('evidence_tables') or [], tables))
        _save(folder / 'reviews' / f'report-edits-{iteration + 1}.json', {'iteration': iteration, 'edits': applied,
              'unanswered': [f['id'] for f in material_findings if not any(e['applied'] and e['finding'] == f['id'] for e in applied)]})
        record['iteration'] = iteration + 1
        checkpoint()
    record['checks'] = [{'id': c['id'], 'severity': c['severity'], 'count': len(c.get('items') or [])} for c in checks]
    record['outputs'] = {name: (folder / name).is_file() for name in OUTPUT_FILES}
    record['print'] = (printed or {}).get('note') if printed else 'PDF not printed'
    face = (printed or {}).get('fonts') or {}
    if face.get('requested') and not face.get('house_embedded'):
        record.setdefault('notes', []).append('The PDF is set in the fallback serif: Spectral could not be loaded from Google Fonts.')
    checkpoint()
    return record


def _review(ctx, material, visible, deterministic, record, prefix_parts):
    """One review of the current report, its finding check, and the combined findings."""
    reading, catalog, keys = prefix_parts
    iteration = record['iteration']
    review_prefix = ('DOSSIER:\n' + (reading or '') + '\n\n' + W.catalog_block(catalog) + '\n\n' + W.cases_block(keys) +
                     '\n\nVALUATION SUMMARY:\n' + valuation_text(ctx['plan'], ctx['result']) + '\n')
    earlier = record['reviews'][-1] if record.get('reviews') else None
    ledger = ('\nFindings from the previous review; verify each against this report and do not re-raise a resolved one:\n' +
              json.dumps([{k: f.get(k) for k in ('id', 'severity', 'issue')} for f in earlier.get('findings', [])])
              if earlier else '')
    prompt = (W.REVIEW_INSTRUCTIONS + '\n' + W.REPORT_RUBRIC + ledger + '\n' + W.REVIEW_SCHEMA +
              '\nDeterministic diagnostics from the free checks (facts, not for you to re-judge):\n' +
              json.dumps([{k: d[k] for k in ('id', 'severity', 'issue')} for d in deterministic])[:30000] +
              '\nReport (quote only text between the markers):\n<<<REPORT\n' + visible + '\nREPORT>>>\n')
    raw = ctx['call'](f'report_review_{iteration}', ctx['reviewer'], prompt, tokens=12000, prefix=review_prefix)
    try:
        value = quality.parse_json(_json_block(raw))
        parsed = quality.parse_review(json.dumps(value), memo=visible, anchor_embellished=True,
                                      rule_severity=W.REPORT_RULE_SEVERITY, source_pattern=re.compile(r'[SD][1-9][0-9]*\Z'))
    except ValueError as error:
        raw = ctx['call'](f'report_review_format_{iteration}', ctx['reviewer'],
                          'Reformat the recorded review below exactly into the schema; do not conduct a new review. '
                          'Each finding quotes one contiguous passage of the report.\n' + W.REVIEW_SCHEMA +
                          '\nFormat error: ' + str(error) + '\nREPORT:\n' + visible + '\nRECORDED REVIEW:\n' + raw, tokens=12000)
        value = quality.parse_json(_json_block(raw))
        parsed = quality.parse_review(json.dumps(value), memo=visible, anchor_embellished=True,
                                      rule_severity=W.REPORT_RULE_SEVERITY, source_pattern=re.compile(r'[SD][1-9][0-9]*\Z'))
    findings = parsed['findings']
    for finding in findings:
        if finding['id'] in {d['id'] for d in deterministic}:
            finding['id'] += '-reviewer'
    material = [f for f in findings if f['severity'] in ('blocker', 'major')]
    refuted = {}
    if material:
        try:
            check = ctx['call'](f'report_finding_check_{iteration}', ctx['reviewer'], W.FINDING_CHECK + '\nFindings:\n' +
                                json.dumps([{k: f.get(k) for k in ('id', 'severity', 'rule', 'issue', 'current_excerpt', 'fix')}
                                            for f in material]) + '\nReport:\n<<<REPORT\n' + visible + '\nREPORT>>>\n',
                                tokens=4000, prefix=review_prefix)
            for item in (quality.parse_json(_json_block(check)) or {}).get('checks', []):
                if isinstance(item, dict) and item.get('upheld') is False and isinstance(item.get('reason'), str):
                    refuted[item.get('id')] = item['reason'][:300]
        except Exception as error:  # noqa: BLE001 - an unusable check keeps every finding, as if upheld
            record.setdefault('notes', []).append(f'finding check {iteration} not used: {type(error).__name__}')
    kept = [f for f in findings if f['id'] not in refuted]
    for f in findings:
        if f['id'] in refuted:
            f['refuted'] = refuted[f['id']]
    return {'findings': kept + deterministic, 'refuted': [f for f in findings if f['id'] in refuted],
            'central_weakness': parsed.get('central_weakness')}


def _json_block(text):
    text = (text or '').strip()
    fence = re.search(r'```(?:json)?\s*(\{.*\})\s*```', text, re.S)
    if fence:
        return fence.group(1)
    start = text.find('{')
    return text[start:] if start > 0 else text


# ---------------------------------------------------------------- free rebuild
def rerender(folder, out_dir=None, *, pdf=True, model=True, progress=lambda m: None):
    """Rebuild the report, the model and the PDF of a saved run from its saved inputs and draft; no model is called.

    ``out_dir`` (default: the run folder) receives the outputs: the run's valuation files, report
    inputs and state are copied there first when it is another folder, so a saved run is never
    changed. Returns {'checks', 'outputs', 'print'}.
    """
    source = Path(folder)
    state = _read(source / 'state.json')
    record = state.get(KEY) or {}
    if not record.get('draft'):
        raise ReportStageError(f'{source} has no saved report draft to rebuild')
    target = Path(out_dir) if out_dir else source
    if target.resolve() != source.resolve():
        target.mkdir(parents=True, exist_ok=True)
        for name in ('valuation.json', 'assumptions.json', 'sources.json', 'cashflows.csv', 'sensitivity.csv'):
            if (source / name).is_file():
                shutil.copyfile(source / name, target / name)
        if (source / INPUTS).is_dir():
            for path in (source / INPUTS).glob('*.json'):
                (target / INPUTS).mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target / INPUTS / path.name)
    inputs, catalog = build_catalog(target, state, progress)
    keys, values = None, {}
    if model:
        summary, keys, values = build_model(target, state, catalog, progress)
    elif (target / 'model.xlsx').is_file() and (target / 'model.xlsx.keys.json').is_file():
        keys, values = _read(target / 'model.xlsx.keys.json'), read_workbook(target / 'model.xlsx')
    material = Material(target, state, inputs, catalog, keys, values)
    checks, info, printed = render(material, record['draft'], pdf=pdf, progress=progress)
    return {'checks': checks, 'outputs': {name: (target / name).is_file() for name in OUTPUT_FILES},
            'print': (printed or {}).get('note') if printed else 'PDF not printed', 'folder': str(target)}


# ---------------------------------------------------------------- cost
def stage_cost(model, prompt_tokens, completion_tokens, cached_tokens=0, cache_write_tokens=0):
    """US dollars at the configured prices (PRICES); None for a model without a recorded price."""
    price = PRICES.get(model)
    if not price:
        return None
    uncached = max(0, prompt_tokens - cached_tokens - cache_write_tokens)
    return (uncached * price['input'] + cached_tokens * price['cache_read'] + cache_write_tokens * price['cache_write'] +
            completion_tokens * price['output']) / 1e6


def estimate(stages, writer='anthropic/claude-opus-5.5', reviewer='openai/gpt-6.2-sol'):
    """The report's per-run cost from measured prompt sizes.

    ``stages`` is [{'stage', 'prefix_bytes', 'prompt_bytes', 'completion_tokens'}]. The writer's
    prefix (dossier, exhibits, cases, valuation) is written to the cache by the writer call and read
    by the fix and edit calls; the reviewer's prefix is written by its first review and read after.
    """
    rows, written = [], set()
    for stage in stages:
        model = reviewer if 'review' in stage['stage'] or 'finding_check' in stage['stage'] else writer
        prefix = stage.get('prefix_bytes', 0) / BYTES_PER_TOKEN
        body = stage.get('prompt_bytes', 0) / BYTES_PER_TOKEN
        key = (model, stage.get('prefix_key'))
        read = key in written and prefix
        written.add(key)
        cost = stage_cost(model, int(prefix + body), int(stage['completion_tokens']),
                          cached_tokens=int(prefix) if read else 0, cache_write_tokens=0 if read else int(prefix))
        rows.append(dict(stage, model=model, usd=round(cost, 4) if cost is not None else None))
    return {'stages': rows, 'total_usd': round(sum(r['usd'] or 0 for r in rows), 2)}


def preflight_stages(priced, *, strong, reviewer, reading_bytes, max_revisions):
    """Reservation floors for the report's paid stages, priced by the pipeline's ``priced`` helper."""
    filler = 'x' * max(0, int(reading_bytes))
    first = [priced('report_draft', strong, W.WRITER_OPENING + W.RULES + W.WRITER_FORMAT + W.DATA_DOC + filler, W.REPORT_TOKENS),
             priced('report_fix_0', strong, W.FIX_INSTRUCTIONS + filler, W.FIX_TOKENS),
             priced('report_review_0', reviewer, W.REVIEW_INSTRUCTIONS + W.REPORT_RUBRIC + filler * 2, 12000),
             priced('report_finding_check_0', reviewer, W.FINDING_CHECK + filler * 2, 4000)]
    rounds = []
    for number in range(1, max_revisions + 1):
        usual = [priced(f'report_edits_{number}', strong, W.EDIT_INSTRUCTIONS + filler, W.EDIT_TOKENS),
                 priced(f'report_fix_{number}', strong, W.FIX_INSTRUCTIONS + filler, W.FIX_TOKENS),
                 priced(f'report_review_{number}', reviewer, W.REVIEW_INSTRUCTIONS + filler * 2, 12000),
                 priced(f'report_finding_check_{number}', reviewer, W.FINDING_CHECK + filler * 2, 4000)]
        rounds.append({'round': number, 'usual_stages': usual, 'conditional_stages': [],
                       'usual_floor_usd': sum(r['reservation_floor_usd'] for r in usual), 'conditional_floor_usd': 0.0})
    return first, rounds


__all__ = ['Collector', 'SavedCollector', 'collect_before_plan', 'collect_after_plan', 'validate_peers', 'build_catalog',
           'workbook_extras', 'build_model', 'read_workbook', 'tiles', 'financial_appendix', 'source_list', 'render', 'run',
           'rerender', 'estimate', 'stage_cost', 'PRICES', 'OUTPUT_FILES', 'ReportStageError']
