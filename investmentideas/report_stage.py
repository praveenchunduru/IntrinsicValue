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
import tempfile
import xml.etree.ElementTree as ET
import zipfile

from . import decision_memo, exhibits, quality, report_trace, report_writer as W

INPUTS = 'report-inputs'
PEER_MIN, PEER_MAX = 4, 6
HISTORY_YEARS = 16                   # the workbook reads sixteen: the first is the opening year for averages
KEY = 'report'
OUTPUT_FILES = ('report.md', 'report.html', 'report.pdf', 'model.xlsx', 'model.xlsx.keys.json', 'report-sources.json',
                'report-ledger.json', 'report-checks.json', 'exhibits.json', 'report-draft.json')
# The line at the foot of page 1 (v0.10: "a small line at the foot of page 1"): what wrote the report and which run.
DISCLOSURE = ('*{company}, run {run}, {date}. Valuation research written with AI from public documents and the model. Written '
              'by {writer}, checked by code and reviewed by {reviewer}. Not investment advice.*')
# The closing notice (house style v0.14, owner decision of 29 November 2026): it says plainly that an AI system wrote the
# report from public filings, market data and the attached model, as valuation research and not investment advice, and keeps
# the published brand's disclaimer wording. It claims no author's views and states no holdings. A pipeline-written report
# is not hand-built.
CLOSING_NOTICE = ('*Notice. An AI system wrote this report from public filings, market data and the attached model, as '
                  'valuation research and not investment advice. It rests solely on public information, so it can get things '
                  'wrong: check the source. Data as of {date}; price at the {price_date} close.*')
NOT_FINAL = ('*Not final: {count} blocking finding{s} open ({ids}){model}; see report-checks.json.*')
UNDER_REVIEW = '*Draft under review: the checks and the review of this copy have not finished.*'
# Prices of the configured models, fitted to the cost the provider reported on 74 and 75 calls of
# the saved runs of 26 to 27 November 2026 (worst residual under $1e-15); US dollars per million tokens.
PRICES = {'anthropic/claude-opus-5.5': {'input': 4.0, 'cache_read': 0.2, 'cache_write': 8.0, 'output': 20.0},
          'openai/gpt-6.2-sol': {'input': 2.0, 'cache_read': 0.1, 'cache_write': 2.5, 'output': 10.0}}
BYTES_PER_TOKEN = 3.6
# Free checks no edit to the prose can answer: they go with the findings on code-written text, never to a paid edit.
CODE_ONLY_CHECKS = frozenset({'model-checks', 'model-case-missing', 'code-text', 'code-text-names', 'code-label-names', 'render-problems', 'ai-foot'})
# The report's own length (WHAT_THE_REPORT_IS: 4,800 to 6,200 words of prose) sets the writer's output: tokens a word
# of English prose (1.35 on the saved runs' prompts), with the evidence tables and the DATA block on top (0.35 of the
# body on the offline Walmart conversion), and the writer's reasoning allowance.
REPORT_WORDS = (4800, 6200)
TOKENS_PER_WORD = 1.35
EVIDENCE_SHARE = 0.35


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

    def history(self, cik, as_of=None, dossier=None):
        """The sixteen-year history, reaching back through the registrants the company succeeded."""
        from . import history
        collect = lambda predecessors=(): history.collect_history(cik, cache_dir=self.folder / 'history-cache', years=HISTORY_YEARS,
                                                                  as_of=as_of, predecessor_ciks=predecessors)
        return history_with_predecessors(cik, collect, dossier, lambda: self.succession(cik))

    def scope(self, cik, as_of=None):
        """Version 1's scope reading for one filer, from the two SEC documents ``history.filer_scope`` needs (company facts
        and the submissions index), through the package's own fetcher: it requires the SEC contact and paces requests.
        Cached in the history cache, so a report run's history collection reuses both."""
        from . import history
        retriever = history._Retriever(self.folder / 'history-cache')
        cik = history._cik(cik)
        payload = retriever.json(f'{history.COMPANYFACTS}/CIK{cik:010d}.json', mutable=True)
        if not isinstance(payload, dict) or history._cik(payload.get('cik', cik)) != cik:
            raise history.HistoryUnavailable('SEC company facts do not match the requested CIK')
        gaap = (payload.get('facts') or {}).get('us-gaap') or {}
        submissions = retriever.json(f'{history.SUBMISSIONS}/CIK{cik:010d}.json', mutable=True)
        as_of = history.validate_as_of(as_of)
        return history.scope_from_submissions(gaap, submissions, as_of=as_of, shapes=history.cover_shapes(retriever, cik, submissions, as_of))

    def succession(self, cik):
        """The registrants the SEC record shows this one succeeded: a Form 8-K12B or 8-K12G3 anywhere in its filing
        history, and the registrant that filing names or that co-filed with it (the dossier's own reading)."""
        from . import dossier
        cache = dossier.DocumentCache(self.folder / 'dossier-cache', None, False)
        reader = dossier._Collector(cache, (), {}, 0, 0)
        company = reader.company_by_cik(int(cik), '')
        for name in [f.get('name') for f in (company['submissions'].get('filings') or {}).get('files') or [] if f.get('name')]:
            if name not in company['older_loaded']:
                company['older_loaded'].add(name)
                company['rows'].extend(dossier.filing_rows(cache.fetch_json('https://data.sec.gov/submissions/' + name)))
        found = reader.predecessor(company)
        return [int(found[1]['cik'])] if found and found[1] is not None else []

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

    def cik(self, ticker):
        return next((int(row['cik_str']) for row in self.directory().values()
                     if str(row.get('ticker', '')).upper() == str(ticker).upper()), None)


class SavedCollector:
    """Collection from saved documents: {'dossier', 'history', 'peers', 'peers_latest', 'chart' or 'prices',
    'index_chart' or 'index_prices'} paths or dicts.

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

    def history(self, cik, as_of=None, dossier=None):
        return self._get('history')

    def scope(self, cik, as_of=None):
        """The scope reading a saved history holds (a saved 'scope' document takes precedence)."""
        if self.documents.get('scope') is not None:
            return self._get('scope')
        reading = self._get('history').get('filer_scope')
        if reading is None:
            raise LookupError('the saved history holds no scope reading')
        return reading

    def peers(self, ticker, tickers, valuation_date, basis):
        return self._get('peers_latest' if basis == 'latest' else 'peers')

    def chart(self, ticker, price_date, since):
        name = 'index_chart' if str(ticker) == INDEX_SYMBOL else 'chart'
        if self.documents.get(name) is None:
            raise LookupError(f'no saved {name}')
        return None, self._get(name)

    def saved_prices(self):
        return self._get('prices') if self.documents.get('prices') is not None else None

    def saved_index_prices(self):
        return self._get('index_prices') if self.documents.get('index_prices') is not None else None

    def directory(self):
        if self._directory is not None:
            return self._directory
        from .sec_directory import _read_snapshot
        return _read_snapshot()['directory']


# Successions the SEC record does not show as a Form 8-K12B on the successor's own filings: a holding-company
# reorganization in which the successor took a new CIK and the old registrant's annual reports hold the earlier years.
INDEX_SYMBOL = '^GSPC'       # the index the share price is set against (exhibit price_against_index)
KNOWN_PREDECESSORS = {1652044: (1288776,)}       # Alphabet Inc. succeeded Google Inc. on October 2, 2015


def history_with_predecessors(cik, collect, dossier=None, succession=None):
    """The history from ``collect(predecessors)``, reaching back through predecessors when it is short.

    Predecessors are the dossier's (a successor the dossier followed to its predecessor's filings), the table of known
    reorganizations, and, when the record is still short of HISTORY_YEARS, the registrant the SEC record shows the
    company succeeded (``succession()``). A history still short after that says so in its gaps: the shortfall is stated,
    and the workbook is built only if the years it needs are there.
    """
    from .history import reviewed_predecessor_ciks
    cik = int(cik)
    named = list(reviewed_predecessor_ciks(cik) or KNOWN_PREDECESSORS.get(cik, ()))
    held = (dossier or {}).get('predecessor') or {}
    if held.get('cik') and int(held['cik']) not in named and int(held['cik']) != cik:
        named.append(int(held['cik']))
    value = collect(tuple(named))
    years = len((value or {}).get('fiscal_years') or [])
    if years < HISTORY_YEARS and succession is not None:
        try:
            found = [c for c in succession() or () if int(c) != cik and int(c) not in named]
        except Exception as error:  # noqa: BLE001 - a succession that cannot be read leaves the stated shortfall
            from .sec_http import SECContactRequired
            if isinstance(error, SECContactRequired):
                raise
            found = []
            (value or {}).setdefault('gaps', []).append({'reason': f'The SEC record of predecessors could not be read '
                                                                   f'({type(error).__name__}).'})
        if found:
            value = collect(tuple(named + found))
            years = len((value or {}).get('fiscal_years') or [])
    if years < HISTORY_YEARS and isinstance(value, dict):
        value.setdefault('gaps', []).append({'reason': f'The record holds {years} fiscal years of the {HISTORY_YEARS} the '
                                                       f'report and the workbook use' + (f', with predecessors {named}' if named
                                                                                          else ', and no predecessor was found')})
    return value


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
    record = _record(state)
    # Older jobs marked collection complete even when the workbook then rejected
    # a short record. The saved status can also be reset by a workflow upgrade.
    from .history import reviewed_predecessor_ciks
    saved = _load_input(folder, state, 'history') or {}
    scope = saved.get('filer_scope')
    category = scope.get('category') if isinstance(scope, dict) else None
    legacy = (reviewed_predecessor_ciks(saved.get('cik')) and not saved.get('reporting_continuity_checked')
              and (category == 'merger_successor' or
                   (not scope_problem(saved) and len(saved.get('fiscal_years') or []) < HISTORY_YEARS)))
    refresh = record.get('status') == 'history_incomplete' or legacy
    if refresh:
        # Both price series are indexed to the original fiscal calendar.
        for name in ('history', 'prices', 'index-prices'):
            record['inputs'].pop(name, None)
        record.pop('collected_before_plan', None)
        record['status'] = 'collecting'
        progress('Refreshing the saved fiscal history and checking reporting continuity before paid work')
    elif record.get('collected_before_plan'):
        return scope_gate(folder, state)
    dossier = _collect_one(folder, state, 'dossier', lambda: collector.dossier(ticker, ()), progress)
    cik = (dossier or {}).get('cik')
    if cik is None:
        try:
            directory = collector.directory()
            cik = next((int(row['cik_str']) for row in directory.values() if row.get('ticker', '').upper() == ticker.upper()), None)
        except Exception:  # noqa: BLE001
            cik = None
    if cik is not None:
        def history():
            import inspect
            if 'dossier' in inspect.signature(collector.history).parameters:
                return collector.history(cik, as_of, dossier=dossier)
            return collector.history(cik, as_of)     # a collector of its own (tests, replays) that takes no dossier
        collected = _collect_one(folder, state, 'history', history, progress)
    else:
        _record(state)['inputs']['history'] = {'status': 'failed', 'reason': f'{ticker} has no SEC CIK'}
    # Rule 1: no report is written from financial tables alone, and the workbook needs the history. A run that cannot
    # collect either stops here, before the forecast plan or any other paid call, and says why.
    failed = {name: entry for name, entry in _record(state)['inputs'].items()
              if name in ('dossier', 'history') and entry.get('status') != 'ok'}
    if failed:
        _record(state)['status'] = 'collection_failed'
        reasons = '; '.join(f'the {name}: {entry.get("reason")}' for name, entry in failed.items())
        spend = 'No new model requests were made.' if state.get('ledger') else 'Nothing paid has run.'
        raise ReportStageError(f'The report cannot be written without its dossier and its history, and collection failed '
                               f'({reasons}). {spend} Fix the cause and run the same command again: the run '
                               f'resumes and collects again.')
    scope_gate(folder, state, required=True)
    if refresh and (state.get('outputs') or {}).get('report'):
        progress(f"Refreshed history passed scope and workbook length checks ({len(collected['fiscal_years'])} fiscal years)")
    record['collected_before_plan'] = True
    return state


def scope_problem(history):
    """None when the history's scope reading says version 1 covers the filer; else the plain reason it stops.

    ``history.filer_scope`` is {'supported': True | False | None, 'category', 'reasons', 'evidence'}. False means a
    category version 1 does not cover (a REIT, a foreign filer, a utility, a bank, ...). None, or no reading at all,
    means the scope could not be read, and the run stops: a filer that may be out of scope is not valued.
    """
    scope = (history or {}).get('filer_scope') if isinstance(history, dict) else None
    if not isinstance(scope, dict) or 'supported' not in scope:
        return ('the filer\'s scope was not read (the history holds no scope reading), so it is not known whether version 1 '
                'covers it')
    supported = scope.get('supported')
    reasons = [str(r) for r in (scope.get('reasons') or []) if r]
    why = ' '.join(reasons[:3])
    category_raw = scope.get('category')
    other_category = isinstance(category_raw, str) and category_raw.strip() and category_raw.strip().lower() != 'operating'
    if supported is True and not other_category:
        return None                      # a record that says supported but names another category is inconsistent: it stops
    if supported is False or (supported is True and other_category):
        category = str(scope.get('category') or 'unclassified').replace('_', ' ')
        return (f'version 1 does not cover this filer: its category is {category}' + (f' ({why})' if why else '') +
                '. Version 1 covers US domestic 10-K filers other than banks, insurers, other financials, REITs, utilities, '
                'partnerships, foreign filers, SPAC-born registrants, merger successors and Up-C structures.')
    return ('the filer\'s scope could not be read, so it is not known whether version 1 covers it' + (f' ({why})' if why else ''))


def _cik_of(collector, ticker):
    """The ticker's CIK from the collector's SEC issuer directory (None when the directory does not list it)."""
    find = getattr(collector, 'cik', None)
    if find is not None:
        return find(ticker)
    return next((int(row['cik_str']) for row in collector.directory().values()
                 if str(row.get('ticker', '')).upper() == str(ticker).upper()), None)


def collect_scope(folder, state, ticker, *, collector=None, as_of=None, progress=lambda m: None):
    """The filer's scope reading for a run that collects no history (a memo-only run): free, before any paid call.

    Reads only what ``history.filer_scope`` needs (the SEC company facts and submissions index), through the package's own
    fetchers, and saves the reading under report-inputs/scope.json. A history already saved for the run holds the reading,
    so nothing is fetched then. A reading that cannot be had is recorded as a failed input, and ``scope_gate`` stops on it.
    """
    if _load_input(folder, state, 'history') is not None:
        return state
    collector = collector or Collector(folder)

    def scope():
        try:
            cik = _cik_of(collector, ticker)
        except Exception as error:  # noqa: BLE001 - recorded as the reason the scope was not read
            from .sec_http import SECContactRequired
            if isinstance(error, SECContactRequired):
                raise
            raise LookupError(f'the SEC issuer directory could not be read ({type(error).__name__})') from None
        if cik is None:
            raise LookupError(f'{ticker} has no SEC CIK')
        return collector.scope(cik, as_of)
    _collect_one(folder, state, 'scope', scope, progress)
    return state


def scope_gate(folder, state, *, required=True):
    """Check filer scope and the report's minimum history before any paid call.

    Every kind of run needs a reading, so ``required`` no longer relaxes the gate (it is kept for callers that pass it).
    The reading is the saved history's (``report-inputs/history.json``), or, for a memo-only run, the one
    ``collect_scope`` saved (``report-inputs/scope.json``). A resumed run is checked again each time. No reading at all
    stops the run, and says why when the collection recorded a reason.
    """
    history = _load_input(folder, state, 'history')
    if history is None:
        reading = _load_input(folder, state, 'scope')
        history = {'filer_scope': reading} if isinstance(reading, dict) else None
    problem = scope_problem(history)
    if problem and history is None:
        entry = _record(state)['inputs'].get('scope') or {}
        if entry.get('status') == 'failed' and entry.get('reason'):
            problem += f' The collection failed: {entry["reason"]}.'
    if problem:
        _record(state)['status'] = 'out_of_scope'
        spend = 'No new model requests were made.' if state.get('ledger') else 'Nothing paid has run.'
        raise ReportStageError(f'This attempt stops before any paid call: {problem} {spend}')
    if (state.get('outputs') or {}).get('report'):
        from .workbook import WorkbookError
        from .workbook_data import Years
        try:
            Years(history or {})
        except WorkbookError as error:
            record = _record(state)
            record['status'] = 'history_incomplete'
            record.pop('collected_before_plan', None)
            raise ReportStageError(f'The report stopped before any new model request: {error}. '
                                   'A retry collects the history again.') from None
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
    years = (history or {}).get('fiscal_years') or []
    since = years[0]['start'] if years and years[0].get('start') else (years[0]['end'] if years else None)
    # The company's closes and the index's at each fiscal year end (the index for the price-against-index exhibit).
    for name, symbol, saved_name in (('prices', ticker, 'saved_prices'), ('index-prices', INDEX_SYMBOL, 'saved_index_prices')):
        if history and record['inputs'].get(name, {}).get('status') != 'ok':
            def closes(symbol=symbol, saved_name=saved_name):
                saved = getattr(collector, saved_name, lambda: None)()
                if saved is not None:
                    return saved
                url, chart = collector.chart(symbol, day, since)
                return exhibits.fiscal_year_prices(chart, symbol, history, chart_url=url)
            _collect_one(folder, state, name, closes, progress)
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
                           _load_input(folder, state, 'dossier'), evidence,
                           index_prices=_load_input(folder, state, 'index-prices'))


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
    held, added in every year or added in an amount that grows evenly to the last year, growth added) becomes a workbook case whose value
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

    def held_path(level, scenario):
        key = 'iv_held_%d_%s' % (round(level * 1e6), scenario)
        if key not in held_rows:
            held_rows[key] = {'key': 'mp_' + key, 'label': f'EBIT margin held at {100 * level:.2f}% ({scenario} R&D)', 'unit': '%',
                              'source': 'HA', 'values': {c: level for c in 'GHIJKLMNOP'}}
            extras['paths'].append({'family': 'margin', 'key': key, 'label': f'Margin held at {100 * level:.2f}% ({scenario} R&D)', 'rnd_scenario': scenario,
                                    'row': 'mp_' + key})
        return key

    def scenario_path(name, scenario):
        """A margin path that is another scenario's operating margins, year by year (the catalog's "margins_from")."""
        key = f'iv_margins_{name}_{scenario}'
        if key not in held_rows:
            planned = (((assumptions or {}).get('scenarios') or {}).get(name) or {}).get('ebit_margins')
            flows = ((valuation.get('scenarios') or {}).get(name) or {}).get('cashflows') or []
            margins = [_param(m) for m in planned] if isinstance(planned, list) else \
                [row.get('ebit_margin') for row in flows if isinstance(row, dict)]
            if len(margins) < 10 or not all(isinstance(m, (int, float)) for m in margins[:10]):
                return None
            word = {'bear': 'pessimistic', 'base': 'base', 'bull': 'optimistic'}.get(name, name)
            held_rows[key] = {'key': 'mp_' + key, 'label': f'EBIT margin of the {word} case, year by year ({scenario} R&D)', 'unit': '%',
                              'source': 'HA', 'values': dict(zip('GHIJKLMNOP', margins[:10]))}
            extras['paths'].append({'family': 'margin', 'key': key, 'label': f'Margins of the {word} case ({scenario} R&D)', 'rnd_scenario': scenario, 'row': 'mp_' + key})
        return key

    def case_for(spec, value=None, solved_margin=None):
        spec = dict(spec)
        fields, words = {'scenario': spec.get('scenario', 'base')}, []
        if fields['scenario'] != 'base':
            words.append({'bear': 'pessimistic', 'bull': 'optimistic'}[fields['scenario']] + ' scenario')
        if spec.get('margins_from') and spec.get('margins_from') != fields['scenario']:
            path = scenario_path(spec['margins_from'], fields['scenario'])
            if path is None:
                notes.append(f'a case on the {spec["margins_from"]} margins: not recalculated (no margin path)')
                return None
            fields['margin'] = path
            words.append({'bear': 'pessimistic', 'base': 'base', 'bull': 'optimistic'}.get(spec['margins_from'], '') +
                         '-case margins')
        if spec.get('terminal_roic') is not None:
            fields.update(roic=_param(spec['terminal_roic']), roic_rule='Fixed return')
            words.append(f'{100 * fields["roic"]:.0f}% return on new capital')
        if spec.get('rates'):
            fields['variant'], label = variant(spec['rates'])
            words.append(label[:1].lower() + label[1:] if not label[:1].isdigit() and label.split()[0] not in
                         exhibits.MONTHS else label)
        margins = spec.get('margins') or {}
        if 'held' in margins:
            fields['margin'] = held_path(_param(margins['held']), fields['scenario'])
            words.append(f'margin held at {100 * _param(margins["held"]):.1f}%')
        elif margins:
            added = _param(margins.get('added'))
            fields['margin_add' if margins.get('shape') == 'level' else 'margin_ramp'] = added
            words.append(('margin %+.2f points in every year' if margins.get('shape') == 'level'
                          else 'margin %+.2f points by the last year, the amount growing evenly from year 1') % (100 * added))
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
        extras['input_blocks'].append({'title': 'Margin paths for the cases the report shows: held at a level, or another '
                                                'scenario\'s margins', 'rows': list(held_rows.values())})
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


class Tiles(list):
    """The key-figure row, a list of (value, label, note); ``claims`` holds, for each tile, the figures code printed in it
    from a known source: [{'figure', 'value', 'unit', 'source', 'ref'}] (see report_trace.apply_claims). ``ref`` names
    the source (``('v', path)`` the valuation, ``('cf', case, year, line)`` the forecast, ``('fact', record, id)`` an
    exhibit's fact) so the check reads it afresh (``_resolve_claim``) instead of trusting the value the tile was made from."""

    claims = ()


def _claim(figure, value, unit, source, ref):
    return {'figure': figure.lstrip('-'), 'value': value, 'unit': unit, 'source': source, 'ref': ref}


def _money_claim(value, source, ref):
    return _claim(_fmt_money(value), value, 'usd_ps', source, ref) if isinstance(value, (int, float)) else None


def _pct_tile(value, source, ref):
    text = f'{100 * value:.1f}%'
    return text, _claim(text, value, 'pct', source, ref)


def _resolve_claim(claim, material):
    """The claim with its value read again from the source it names; a source that cannot be read gives no value, so
    the figure is a problem."""
    ref = claim.get('ref')
    if not ref:
        return claim
    try:
        if ref[0] == 'v':
            value = material.inputs.v.num(*ref[1:])
        elif ref[0] == 'cf':
            value = material.inputs.cf(*ref[1:])
        else:
            record = material.catalog[ref[1]]
            value = next((f.get('value') for f in record.facts if f.get('id') == ref[2]), None)
    except (KeyError, IndexError, TypeError, AttributeError, ValueError):
        value = None
    return dict(claim, value=float(value) if isinstance(value, (int, float)) else None)


def tiles(inputs, catalog):
    """The key-figure row (one row of six): the share price, the model value and its range on the standard method, the margin
    reported, the base case's margin in its last year, and the floor the price needs on the most generous terms.

    Each tile knows where its figures came from (``Tiles.claims``): the check reads a figure against that one source."""
    v = inputs.v
    price = v.num('market_price')
    base, bear, bull = (v.num('scenarios', s, 'per_share_value') for s in ('base', 'bear', 'bull'))
    day = str(inputs.price_date or '')
    when = f'{exhibits.MONTHS[int(day[5:7]) - 1][:3]} {int(day[8:10])}, {day[:4]} close' if len(day) >= 10 else 'close'
    out = Tiles()
    claims = []

    def add(text, label, note, *given):
        out.append((text, label, note))
        claims.append([c for c in given if c])

    add(_fmt_money(price), 'Share price', when, _money_claim(price, 'the valuation\'s market price', ('v', 'market_price')))
    add(_fmt_money(base), 'Value per share', 'standard method',
        _money_claim(base, 'the valuation\'s base-case value per share', ('v', 'scenarios', 'base', 'per_share_value')))
    if bear is not None and bull is not None:
        add(f'{_fmt_money(bear)} to {_fmt_money(bull)}', 'Range', 'standard method',
            _money_claim(bear, 'the valuation\'s pessimistic-case value per share', ('v', 'scenarios', 'bear', 'per_share_value')),
            _money_claim(bull, 'the valuation\'s optimistic-case value per share', ('v', 'scenarios', 'bull', 'per_share_value')))
    last = inputs.cf('base', inputs.horizon, 'ebit_margin') if inputs.horizon else None
    reported = v.num('forecast_continuity', 'reported_operating_margin')
    first = inputs.cf('base', 1, 'ebit_margin') if inputs.horizon else None
    if reported is not None:
        text, claim = _pct_tile(reported, 'the valuation\'s reported operating margin', ('v', 'forecast_continuity', 'reported_operating_margin'))
        add(text, 'Operating margin', f'{inputs.fy(inputs.base_fy)}, reported' if inputs.base_fy else 'reported', claim)
    elif first is not None:
        text, claim = _pct_tile(first, f'the base case\'s EBIT margin in {inputs.forecast_fy(1)}', ('cf', 'base', 1, 'ebit_margin'))
        add(text, 'Operating margin', f'{inputs.forecast_fy(1)}, base case', claim)
    if last is not None:
        text, claim = _pct_tile(last, f'the base case\'s EBIT margin in {inputs.forecast_fy(inputs.horizon)}',
                                ('cf', 'base', inputs.horizon, 'ebit_margin'))
        add(text, 'Operating margin', f'{inputs.forecast_fy(inputs.horizon)}, base case', claim)
    # Use the whole margin grid, including higher returns where available.
    floor = _fact(catalog, 'required_margin_steps', lambda f: f.get('id') == 'lowest_operating_margin_the_price_requires_cells') \
        or _fact(catalog, 'required_margin_steps', lambda f: f.get('id') == 'lowest_operating_margin_the_price_requires_at_a_15_return_cells') \
        or _fact(catalog, 'required_margin_steps', lambda f: f.get('kind') == 'extreme' and f.get('which') == 'lowest')
    if floor is not None and isinstance(floor.get('value'), (int, float)):
        year = inputs.forecast_fy(inputs.horizon)
        text, claim = _pct_tile(floor['value'], f'fact required_margin_steps.{floor.get("id")} (its value)',
                                ('fact', 'required_margin_steps', floor.get('id')))
        # The note prints the year the fact is reached by: a fact that names another year is not the tile's source.
        # Every required margin names the path it is quoted on (rule 4, v0.17): the base case's margins raised by an amount that
        # grows evenly to the last forecast year, in the words every other text uses (exhibit_catalog.ramp_words).
        from .exhibit_catalog import ramp_words
        raised = ramp_words(floor.get('path') if floor.get('path') in ('up', 'down', 'flat') else 'mixed')
        add(text, 'Price needs', f"margin by {year}, at least, on the base case's margins {raised} by an amount that grows evenly",
            claim if floor.get('at') in (None, year) else None)
    out.claims = claims
    return _trim(out, 6)


def _trim(row, n):
    """The first ``n`` tiles with their claims."""
    out = Tiles(row[:n])
    out.claims = list(row.claims)[:n]
    return out


def _cash_facts(item):
    """The amounts actually selected for the market EV, separate from DCF cash."""
    source = item.get('source') or {}
    if not isinstance(source, dict):
        return []
    facts = source.get('facts') or [source]
    return [{k: f.get(k) for k in ('concept', 'value', 'instant')} for f in facts
            if isinstance(f, dict) and f.get('concept')]


def _cash_basis(item):
    # A combined cash / short-term balance can sit beside a further
    # marketable securities deduction on the same face statement.
    names = {str(f['concept']).split(':')[-1] for f in _cash_facts(item)}
    securities = any('MarketableSecurities' in n for n in names)
    short = any('ShortTermInvestments' in n for n in names)
    if securities:
        return 'cash, short-term investments and marketable securities' if short else 'cash and marketable securities'
    if short:
        return 'cash and short-term investments'
    return 'the cash balance used in the market comparison'


def _quote_observations(records):
    """Retain both the fiscal bucket and the observed session in review evidence."""
    result = {}
    for key in ('prices', 'index_prices'):
        series = records.get(key) or {}
        closes = series.get('closes') or {}
        if not closes:
            continue
        years = {str(y): {k: v.get(k) for k in ('fiscal_year_end', 'close_date', 'value')}
                 for y, v in closes.items() if isinstance(v, dict)}
        result[key] = {'symbol': series.get('symbol'), 'basis': series.get('basis'), 'closes': years}
    return result


def market_line(inputs, valuation=None):
    """The market-data line under the tiles: market value, enterprise value, P/E, EV / operating profit, diluted shares
    and value / price, each the figure the peer comparison and the valuation computed."""
    subject = inputs.peer(inputs.ticker) if inputs.ticker else None
    multiples = (subject or {}).get('multiples') or {}
    parts = []
    pe, ev = multiples.get('price_to_earnings') or {}, multiples.get('ev_to_operating_income') or {}
    if isinstance(pe.get('numerator'), (int, float)):
        parts.append(f'market value ${pe["numerator"] / 1e9:,.0f}B')
    if isinstance(ev.get('numerator'), (int, float)):
        parts.append(f'enterprise value ${ev["numerator"] / 1e9:,.0f}B')
    if isinstance(pe.get('value'), (int, float)):
        parts.append(f'P/E, {inputs.fy(inputs.base_fy)}, {pe["value"]:.0f}x')
    if isinstance(ev.get('value'), (int, float)):
        parts.append(f'enterprise value / operating profit, {inputs.fy(inputs.base_fy)}, {ev["value"]:.0f}x')
    lines = []
    if parts:
        figures = (subject or {}).get('figures') or {}

        def stamp(key):
            raw = (figures.get(key) or {}).get('as_of')
            try:
                return ' on ' + exhibits.long_date(raw) if raw else ''
            except ValueError:
                return ''

        basis = f"Outstanding shares{stamp('shares_outstanding')} at the close{stamp('price')}"
        if isinstance(ev.get('numerator'), (int, float)):
            basis += (f", balance sheet{stamp('cash')}. Enterprise value includes operating lease debt when reported "
                      "and deducts " + _cash_basis(figures.get('cash') or {}))
        lines.append('Market data. ' + parts[0][:1].upper() + ', '.join(parts)[1:] + '. ' + basis)
    parts = []
    shares = inputs.v.num('scenarios', 'base', 'diluted_shares')
    if isinstance(shares, (int, float)):
        parts.append(f'Diluted shares {shares / 1e9:.1f}B')
    ratio = inputs.v.num('scenarios', 'base', 'value_to_price')
    if isinstance(ratio, (int, float)):
        parts.append(f'value / price {ratio:.2f}')
    if parts:
        lines.append('DCF basis. ' + ', '.join(parts))
    return '*' + '. '.join(lines) + '.*' if lines else ''


def meta_line(inputs, state):
    """The line under the title: who, when, the price and where it came from, the fiscal year, the model link."""
    end = inputs.base_end
    fiscal = ''
    if end:
        fiscal = f' Fiscal years end in {exhibits.MONTHS[int(end[5:7]) - 1]}.'
    price = inputs.price
    from .valuation import fiscal_value_notice
    notice = fiscal_value_notice(state.get('plan') or {}, exhibits.long_date)
    dated = notice or f'Valued {exhibits.long_date(inputs.v.raw("valuation_date"))}.'
    return (f'*{inputs.name} ({inputs.ticker or state.get("ticker")}). {dated} '
            f'Share price {_fmt_money(price, 2)} at the {exhibits.long_date(inputs.price_date)} close.{fiscal} '
            f'Model: [[excel]].*')


def run_label(folder, state):
    """The run's own name: the run folder, and the identity the pipeline stamped on it."""
    folder = Path(folder)
    marker = folder / 'run-identity.json'
    ident = None
    try:
        ident = (_read(marker) or {}).get('id') if marker.is_file() else None
    except (OSError, ValueError):
        ident = None
    return folder.name if not ident or ident in folder.name else f'{folder.name} ({ident})'


def closing_notice(inputs):
    """The paragraph that closes the report: the AI notice, the brand's disclaimer wording, the data and price dates."""
    return CLOSING_NOTICE.format(date=exhibits.long_date(inputs.v.raw('valuation_date')),
                                 price_date=exhibits.long_date(inputs.price_date))


def disclosure_line(inputs, state, folder, status=None, open_ids=(), model_status=None):
    """The foot of page 1: the company, the run, the date and the models, and, until the review passes, the status."""
    record = state.get(KEY) or {}
    models = record.get('models') or {}
    line = DISCLOSURE.format(company=f'{inputs.name} ({inputs.ticker or state.get("ticker")})', run=run_label(folder, state),
                             date=exhibits.long_date(inputs.v.raw('valuation_date')),
                             writer=('an analyst with AI assistance' if record.get('draft_origin') == 'provided' else
                                     models.get('writer') or 'a model'), reviewer=models.get('reviewer') or 'a second model')
    if status != 'final' and not record.get('reviews'):
        line = line.replace('checked by code and reviewed by', 'to be checked by code and reviewed by')
    if status == 'final':
        return line
    if status == 'not_final':
        ids = ', '.join(sorted(dict.fromkeys(open_ids)))[:240] or 'the review'
        count = len(list(open_ids)) or 1
        model = '; the model\'s checks read ' + str(model_status) if model_status and model_status != 'OK' else ''
        return line + '\n\n' + NOT_FINAL.format(count=count, s='' if count == 1 else 's', ids=ids, model=model)
    return line + '\n\n' + UNDER_REVIEW


# The financial appendix: statements, the forecast by segment, cash flows, the cost of capital, the bridge and the cases,
# each table numbered F1, F2 ... (the body names the appendix in words and never a table's number). Line names are the body's (operating
# profit, operating margin; rule 10). Negative amounts print in parentheses, as in the exhibits.
STATEMENT_LINES = (
    ('Income statement, $B unless stated', (('Revenue', 'rev', 'b'), ('Gross profit', 'gp', 'b'), ('Operating expenses', 'opex', 'b'),
                                            ('Operating profit', 'opinc', 'b'), ('Operating margin', 'opm', 'pct'),
                                            ('Net income', 'ni', 'b'), ('Diluted EPS, as reported ($)', 'eps_rep', 'eps'),
                                            ('Effective tax rate', 'etr', 'pct'))),
    ('Balance sheet at the fiscal year end, $B', (('Cash and cash equivalents', 'st_cash', 'b'), ('Inventories', 'st_inv', 'b'),
                                                  ('Current assets', 'st_ca', 'b'), ('Property and equipment, net', 'st_ppe', 'b'),
                                                  ('Goodwill', 'st_gw', 'b'), ('Total assets', 'st_ta', 'b'),
                                                  ('Current liabilities', 'st_cl', 'b'), ('Short-term borrowings', 'st_stb', 'b'),
                                                  ('Long-term debt, with the part due in a year', 'st_ltd_all', 'b'),
                                                  ('Finance lease liabilities', 'st_fl', 'b'), ('Operating lease liabilities', 'st_ol', 'b'),
                                                  ('Total equity', 'st_teq', 'b'))),
    ('Cash flow, $B', (('Cash from operations', 'ocf', 'b'), ('Capital expenditure', 'capex', 'b'),
                       ('Depreciation and amortization', 'da', 'b'), ('Acquisitions', 'acq', 'b'),
                       ('Share repurchases', 'rep', 'b'), ('Dividends', 'div', 'b'), ('Stock-based compensation', 'sbc', 'b'),
                       ('Return on invested capital', 'roic', 'pct'))),
)
ABS_LINES = {'capex', 'acq', 'rep', 'div', 'st_cl', 'st_stb', 'st_ltd_all', 'st_fl', 'st_ol'}   # stored as negative claims or uses


def _amount_b(value, positive=False):
    if not isinstance(value, (int, float)):
        return 'n.a.'
    v = abs(value) if positive else value
    text = f'{abs(v) / 1000:,.1f}'
    return f'({text})' if v < 0 and text.strip('0.,') else text


def _form(kind, value, positive=False):
    if not isinstance(value, (int, float)):
        return 'n.a.'
    if kind == 'pct':
        text = f'{100 * abs(value):.1f}%'
        return f'({text})' if value < 0 else text
    if kind == 'eps':
        return f'{value:,.2f}' if value >= 0 else f'({abs(value):,.2f})'
    if kind == 'x':
        return f'{value:.2f}'
    if kind == 'num':
        return f'{value:,.0f}'
    if kind == 'ps':
        return f'{value:,.2f}'
    if kind == 'f3':
        return f'{value:.3f}'
    return _amount_b(value, positive)


_INTERNAL_CASE = re.compile(r'house|at the end of the search|as a diagnostic|weighted (?:price|house) rate|one rate that gives|'
                            r'one rate at which value equals|rate path moved|the price requires, recalculated|engine', re.I)
_RENAME = ((r'^Report case:\s*', ''), (r'^Alternative:\s*', 'The plan\'s alternative: '), (r'\bRates \+0 point', 'Rates as in the run'),
           (r'\bmargin held at', 'operating margin held at'), (r'\bmargin ([+-]\d)', r'operating margin \1'),
           # The workbook's case names keep the working's words; the report says the same things in plain ones.
           (r'\ba rise in equal steps to year ten\b', "the base case's margins plus an amount that grows evenly to year ten"),
           (r'\bin equal steps\b', 'growing evenly'), (r'\bequal steps\b', 'the amount growing evenly'),
           (r'\b([Tt])he same points added\b', r'\1he same amount added'), (r'\bsame points\b', 'the same amount'),
           (r'\bnoise band\b', 'range of error'), (r'\bmost generous\b', 'highest-value'))


def _case_name(name):
    text = str(name)
    for pattern, repl in _RENAME:
        text = re.sub(pattern, repl, text)
    return text[:1].upper() + text[1:]


def _case_group(name):
    if re.search(r'^(?:Base|Pessimistic|Optimistic) scenario$', name):
        return 'The three scenarios'
    if name.startswith('Alternative:'):
        return 'The plan\'s alternatives'
    if name.startswith('Report case:'):
        return 'Cases the exhibits show'
    if re.search(r'Treasury rate|Rates |rates of the|month|discount rate', name, re.I):
        return 'Rates'
    return 'The method\'s conventions, one at a time'


_SWEPT = re.compile(r'([+-]?\d+(?:\.\d+)?) points?')
_RATES_PHRASE = re.compile(r',? (?:(median) rates of the last ten years|([A-Z][a-z]+ \d{4}) rates)(?=,|$)')


def case_rows(keys, values, price=None):
    """The case list: grouped, one row per label (a repeated label is shown once), a family of cases that sweep one input
    (a margin moved point by point) as one row with the input's span and the values', and the cases that solve for the
    share price (each worth the price by construction) and the search steps behind them left to the Cases sheet."""
    groups, seen, families, solved, left = {}, set(), {}, 0, 0
    for name, entry in zip(keys.get('cases') or [], keys.get('CK') or []):
        value = _cell(values, 'Cases', entry.get('vps'), 'E')
        if not isinstance(value, (int, float)) or (isinstance(price, (int, float)) and abs(value - price) < 1e-6 and
                                                    re.search(r'requires|equals the price', name)):
            solved += 1
            continue
        if _INTERNAL_CASE.search(name):
            left += 1
            continue
        label = _case_name(name)
        if label in seen:
            continue
        seen.add(label)
        group = _case_group(name)
        # A joint sweep moves two inputs independently. Reusing the first
        # span for both mislabels the rate and terminal-growth cases.
        # A verbal direction carries the sign. Keep each distinct shock
        # beside its own result instead of creating e.g. '+1 points lower'.
        if len(_SWEPT.findall(label)) > 1 or re.search(r'\bpoints? (?:higher|lower)\b', label):
            groups.setdefault(group, []).append([label, f'{value:,.2f}'])
            continue
        family = re.sub(r'level \d+', 'level N', _SWEPT.sub('±N points', label))
        if family != label:
            moved = [float(x) for x in _SWEPT.findall(label)] or [float(x) for x in re.findall(r'level (\d+)', label)]
            families.setdefault((group, family), []).append((value, moved[0] if moved else None, label))
            continue
        if group == 'Cases the exhibits show' and _RATES_PHRASE.search(label):
            m = _RATES_PHRASE.search(label)
            rate = m.group(1) or m.group(2)
            rate = 'the median rates of the last ten years' if 'median' in rate else rate + ' rates'
            families.setdefault((group, _RATES_PHRASE.sub('', label) + ' @rates'), []).append((value, rate, label))
            continue
        groups.setdefault(group, []).append([label, f'{value:,.2f}'])
    for (group, family), found in families.items():
        values_ = [v for v, _, _ in found]
        if family.endswith(' @rates'):
            # The same case at other rates: one row, its values in the order of the rates named.
            name = family[:-len(' @rates')]
            name = name[:1].upper() + name[1:]
            groups.setdefault(group, []).append([f'{name}, at ' + ' and at '.join(m for _, m, _ in found),
                                                 ' and '.join(f'{v:,.2f}' for v in values_)])
            continue
        moves = sorted(m for _, m, _ in found if isinstance(m, (int, float)))
        if len(found) == 1:
            groups.setdefault(group, []).append([found[0][2], f'{values_[0]:,.2f}'])
            continue
        if 'level N' in family:
            text = family.replace(', level N', '').replace(' level N', '') + f' ({len(found)} levels)'
        else:
            span = f'{moves[0]:+g} to {moves[-1]:+g} points' if moves else 'a range of points'
            text = family.replace('±N points', f'moved {span}') + f' ({len(found)} cases)'
        groups.setdefault(group, []).append([text, f'{min(values_):,.2f} to {max(values_):,.2f}'])
    order = ('The three scenarios', 'The plan\'s alternatives', 'The method\'s conventions, one at a time', 'Rates',
             'Cases the exhibits show')
    rows = []
    for group in order:
        if groups.get(group):
            rows.append([f'**{group}**', ''])
            rows += groups[group]
    return rows, solved, left


def _sheet_rows(values, sheet, header_label, stop=None, prefix=None):
    """[(row, label)] of a sheet block: the rows after the row whose label starts with ``header_label``."""
    cells = (values or {}).get(sheet) or {}
    rows = sorted({r for r, _ in cells})
    out, inside = [], False
    for r in rows:
        label = cells.get((r, 'B'))
        if not isinstance(label, str):
            continue
        if label.startswith(header_label):
            inside = True
            continue
        if inside and stop and label.startswith(stop):
            break
        if inside and (prefix is None or label.startswith(prefix)):
            out.append((r, label))
    return out


def _monitoring_rows(inputs):
    """Only dated thresholds paired with a finite value recalculated by the engine."""
    monitors = (inputs.records.get('valuation') or {}).get('monitoring') or []
    tests = []
    for row in monitors:
        if not isinstance(row, dict):
            continue
        threshold, date, price = (row.get(k) for k in ('threshold', 'review_by', 'conditional_per_share_value'))
        if (not isinstance(threshold, str) or not threshold.strip() or not isinstance(date, str)
                or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', date) or type(price) not in (int, float) or not math.isfinite(price)):
            continue
        try:
            when = exhibits.long_date(date)
        except ValueError:
            continue
        tests.append([' '.join(threshold.split()), when, f'{price:,.2f}'])
    return tests


def _monitoring_table(inputs, appendix):
    tables = [t for t in (appendix or {}).get('tables') or [] if t.get('kind') == 'monitoring']
    if tables:
        return {'label': tables[0]['number'] + ' label', 'expected': _monitoring_rows(inputs),
                'printed': [r for table in tables for r in table.get('rows', [])]}
    return {}


def financial_appendix(keys, values, inputs):
    """The financial appendix from the recalculated workbook: the statements, the forecast by segment, the base case
    forward, the cost of capital, the bridge to value per share and the case list, numbered F1, F2 ..."""
    if not keys or not values:
        return {'title': 'Financial appendix', 'intro': 'The workbook was not built, so the appendix is not shown.',
                'tables': []}
    hist, cases = 'Historicals', 'Cases'
    H, CK = keys.get('H') or {}, keys.get('CK') or []
    columns = [c for c in 'EFGHIJKLMNOPQRS' if isinstance(_cell(values, hist, 6, c), (int, float))][-6:]
    years = [inputs.fy(int(_cell(values, hist, 6, c))) for c in columns]
    tables = []

    def add(title, head, rows, source, cls=None):
        if rows:
            table = {'number': f'F{len(tables) + 1}', 'title': f'Table F{len(tables) + 1}. {title}', 'head': head,
                     'rows': rows, 'source': source}
            if cls:
                table['cls'] = cls
            tables.append(table)
    def historical(key, c):
        if key == 'opex':
            # Tagged SG&A and R&D can omit impairments and other charges.
            gross, profit = (_cell(values, hist, H.get(k), c) for k in ('gp', 'opinc'))
            if not all(isinstance(x, (float, int)) for x in (gross, profit)):
                return None
            return profit - gross
        return _cell(values, hist, H.get(key), c)
    for title, lines in STATEMENT_LINES:
        rows = [[label] + [_form(kind, historical(key, c), key in ABS_LINES) for c in columns]
                for label, key, kind in lines if any(isinstance(historical(key, c), (int, float)) for c in columns)]
        if rows and columns:
            note = (' Operating expenses include all items between gross profit and operating profit.'
                    if any(row[0] == 'Operating expenses' for row in rows) else '')
            add(title, [''] + years, rows, 'Source: the company\'s annual reports, as reported to the SEC.' + note +
                ' Model sheet: Historicals.')
    # The forecast by segment: the run's own components, base scenario (Inputs).
    year_cols = [c for c in 'GHIJKLMNOP' if isinstance(_cell(values, 'Inputs', 6, c), (int, float))][:max(1, inputs.horizon or 10)]
    labels = [inputs.forecast_fy(t + 1) for t in range(len(year_cols))]
    show = [0, 1, 2, 4, len(year_cols) - 1] if len(year_cols) > 5 else list(range(len(year_cols)))
    show = sorted(set(i for i in show if 0 <= i < len(year_cols)))
    seg_rows = []
    for r, label in _sheet_rows(values, 'Inputs', "The run's forecast by component: base", stop="The run's forecast by component:", prefix='Base:'):
        unit = (values.get('Inputs') or {}).get((r, 'C'))
        name = label.split(':', 1)[1].strip()
        name = re.sub(r'\bEBIT margin\b', 'operating margin', re.sub(r'^EBIT$', 'operating profit', name))   # the body's names
        if unit == '$m':
            seg_rows.append([name[:1].upper() + name[1:]] + [_amount_b(_cell(values, 'Inputs', r, year_cols[i])) for i in show])
        elif unit == '%':
            seg_rows.append([name[:1].upper() + name[1:]] + [_form('pct', _cell(values, 'Inputs', r, year_cols[i])) for i in show])
    seg_rows = [row for row in seg_rows if any(cell not in ('n.a.', '0.0', '0.0%') for cell in row[1:])]
    if seg_rows:
        add('The forecast by business line, base case, $B unless stated', [''] + [labels[i] for i in show], seg_rows,
            'Source: the model, base scenario: the plan\'s growth and gross margin for each part of the business. Model sheet: Inputs.')
    if CK:
        base = CK[0]
        cols = list('GHIJKLMNOP')[:max(1, inputs.horizon or 10)]
        flabels = [inputs.forecast_fy(t + 1) for t in range(len(cols))]
        frows = []
        for label, key, kind in (('Revenue', 'rev', 'b'), ('Revenue growth', 'g', 'pct'), ('Operating margin', 'mg', 'pct'),
                                 ('Operating profit after tax (NOPAT)', 'nopat', 'b'), ('Net new investment', 'reinv', 'b'),
                                 ('Free cash flow to the firm', 'fcff', 'b'), ('Discount rate', 'r0', 'pct'),
                                 ('Discount factor', 'df', 'f3'), ('Present value of the cash flow', 'pv', 'b')):
            if key in base:
                amounts = [_cell(values, cases, base[key], c) for c in cols]
                # The Cases sheet adds signed cash effects to profit. The
                # appendix subtracts investment, including capital releases.
                frows.append([label] + [_form(kind, -v if key == 'reinv' and isinstance(v, (int, float)) else v)
                                        for v in amounts])
        add('The base case forward, $B unless stated', [''] + flabels, frows,
            'Source: the base case. Subtract net new investment from after-tax profit. Parentheses on that line indicate a release of capital. '
            'Model sheet: Cases.')
    W_ = keys.get('W') or {}
    rate_rows = []
    for label, key, kind in (('Treasury rate', 'rf', 'pct'), ('Equity risk premium', 'erp', 'pct'), ('Unlevered beta', 'bu', 'x'),
                             ('Relevered beta', 'bl', 'x'), ('Cost of equity', 'coe', 'pct'), ('Pretax cost of debt', 'kd', 'pct'),
                             ('Marginal tax rate', 'mt', 'pct'), ('After-tax cost of debt', 'kdat', 'pct'),
                             ('Weight of equity', 'we', 'pct'), ('Weight of debt', 'wd', 'pct'),
                             ('Discount rate, forecast years 1 to 5', 'wacc', 'pct'), ('Terminal discount rate', 'waccT', 'pct')):
        if key in W_:
            value = _cell(values, 'WACC', W_[key], 'E')
            if isinstance(value, (int, float)):
                rate_rows.append([label, _form(kind, value)])
    add('The cost of capital at the run\'s rates', ['', 'Base case'], rate_rows, 'Source: the model. Model sheet: WACC.', 'narrow')
    if CK:
        base = CK[0]
        bridge = []
        for label, key, kind in (('Present value of the forecast years', 'spv', 'b'),
                                 ('Present value after the forecast', 'pvtv', 'b'), ('Enterprise value', 'ev', 'b'),
                                 ('Nonoperating assets less net debt and other claims', 'bridge', 'b'), ('Equity value', 'eq', 'b'),
                                 ('Diluted shares (millions)', 'sh', 'num'), ('Value per share ($)', 'vps', 'ps')):
            if key in base:
                bridge.append([label, _form(kind, _cell(values, cases, base[key], 'E'))])
        add('From enterprise value to value per share, base case', ['', '$B unless stated'], bridge,
            'Source: the model. A net deduction appears in parentheses. Model sheet: Cases.', 'narrow')
    rows, solved, left = case_rows(keys, values, inputs.price)
    if rows:
        note = ['Source: the model; each case is a full recalculation on the Cases sheet, tested against the valuation on the '
                'Checks sheet.']
        if solved:
            note.append('The cases that solve for what the share price requires are on the Cases sheet; each is recalculated to match '
                        'the observed price under the stated inputs.')
        if left:
            note.append('The search steps behind those solves are there too.')
        add('The cases in the model (selected values and ranges per share, $)', ['Case', 'Value per share'], rows, ' '.join(note))
    # Monitoring thresholds are hypotheses. Keep them beside the recomputed alternative,
    # separate from observations and from the price-implied cases.
    tests = _monitoring_rows(inputs)
    add('Dated tests of the forecast', ['Threshold for review', 'Review by', 'Case value ($ per share)'], tests,
        'Source: the monitoring assumptions and the corresponding model cases. Each threshold prompts a review. '
        'The value changes only if the corresponding forecast changes.')
    if tests:
        tables[-1]['kind'] = 'monitoring'
    status = keys.get('master')
    note = ('The method\'s conventions: free cash flow to the firm over ten forecast years; after them new capital earns '
            'the terminal discount rate (the standard method), so growth after the forecast adds no value; growth after '
            'the forecast follows the Treasury rate; stock-based compensation is an operating expense. Each case '
            'recalculates value under the assumptions listed.')
    master = _cell(values, 'Checks', status, 'I') if isinstance(status, int) else None
    if master is not None:
        note += f' Workbook reconciliation at Checks!I{status} reads {master}.'
    from .history import reporting_continuity_note
    intro = 'Financial statements and valuation cases from the recalculated workbook ([[excel]]).'
    if tests:
        intro += ' The dated tests pair analyst thresholds with recalculated alternatives.'
    continuity = reporting_continuity_note(inputs.records.get('history'))
    if continuity:
        intro += ' ' + continuity
    return {'title': 'Financial appendix', 'intro': intro, 'tables': tables,
            'note': note}


def _edgar_index(cik, accession):
    if not cik or not accession:
        return None
    return f'https://www.sec.gov/Archives/edgar/data/{int(cik)}/{str(accession).replace("-", "")}/{accession}-index.htm'


def source_list(cited, sources, dossier, inputs=None, placed=()):
    """[{'group', 'items'}]: every source the report cites and every source its exhibits rest on, each linked where it
    has a public address (rule 11): the company's filings and its SEC company facts, each competitor's annual report and
    company facts, and the market data and rates the model uses."""
    by_id = {s.get('id'): s for s in sources or [] if isinstance(s, dict)}
    docs = {d.get('doc_id'): d for d in (dossier or {}).get('documents', [])}
    subject = (dossier or {}).get('ticker')
    groups = {'company': [], 'peers': [], 'other': []}
    seen = set()
    # Multiple references may resolve to one URL. Show all their IDs once.
    ids = {}
    for identifier, item in list(docs.items()) + list(by_id.items()):
        if item.get('url') and re.fullmatch(r'[DS]\d+', str(identifier)):
            ids.setdefault(item['url'], []).append(identifier)

    def put(group, text, url=None):
        key = (url or text)
        if key in seen:
            return
        seen.add(key)
        if url in ids:
            text += ' (' + ', '.join(ids[url]) + ')'
        groups[group].append({'text': text, 'url': url} if url and str(url).startswith('http') else {'text': text})

    def doc_item(d):
        name = (inputs.peer_name(d.get('ticker')) if inputs is not None and d.get('ticker') else None) or d.get('issuer') or d.get('ticker')
        text = f'{name}, {d.get("form")}' + (f' {d.get("exhibit")}' if d.get('exhibit') else '')
        # The event date of an 8-K and the record on a proxy are not financial period ends.
        # A peer's normalized series label need not match its exact fiscal calendar.
        if d.get('period') and d.get('ticker') == subject and d.get('role') != 'peer_annual_report':
            if d.get('form') in ('10-K', '10-Q', '10-K/A', '10-Q/A', '20-F', '40-F'):
                text += f', period ended {d["period"]}'
            elif d.get('role') == 'earnings_release':
                text += f', event date {d["period"]}'
        if d.get('filing_date'):
            text += f', filed {d["filing_date"]}'
        return text, d.get('url')
    for identifier in cited:
        if identifier.startswith('D') and identifier in docs:
            d = docs[identifier]
            put('company' if d.get('ticker') == subject else 'peers', *doc_item(d))
        elif identifier in by_id:
            s = by_id[identifier]
            put('company' if s.get('source_tier') == 'regulatory_primary' else 'other', str(s.get('title') or identifier)[:200], s.get('url'))
    # The sources the exhibits rest on.
    history = (inputs.records.get('history') if inputs is not None else None) or {}
    if history.get('companyfacts_url'):
        name = inputs.name if inputs is not None else history.get('entity')
        years = history.get('fiscal_years') or []
        span = f', fiscal years {years[0].get("fiscal_year")} to {years[-1].get("fiscal_year")}' if years else ''
        put('company', f'{name}, SEC company facts (XBRL) behind the fifteen-year record{span}', history['companyfacts_url'])
    for transition in history.get('reporting_continuity') or []:
        put('company', f'SEC annual report describing the accounting transition on {transition["effective_date"]}', transition['url'])
        put('company', f'SEC annual report for the accounting predecessor (CIK {transition["predecessor_cik"]})',
            _edgar_index(transition['predecessor_cik'], transition['predecessor_accession']))
    for d in (dossier or {}).get('documents', []):
        if d.get('ticker') == subject:
            put('company', *doc_item(d))
    peers = (inputs.records.get('peers') if inputs is not None else None) or {}
    for company in peers.get('companies') or []:
        if not isinstance(company, dict) or company.get('status') != 'included' or company.get('ticker') == (inputs.ticker if inputs else None):
            continue
        name = inputs.peer_name(company.get('ticker')) if inputs is not None else company.get('issuer')
        form = company.get('annual_form') or {}
        url = _edgar_index(company.get('cik'), form.get('accession'))
        put('peers', f'{name}, {form.get("form") or "annual report"}' + (f', filed {form.get("filed")}' if form.get('filed') else ''), url)
        if company.get('companyfacts_url'):
            put('peers', f'{name}, SEC company facts (XBRL)', company['companyfacts_url'])
    for d in (dossier or {}).get('documents', []):
        if d.get('ticker') != subject:
            put('peers', *doc_item(d))
    for s in sources or []:
        if isinstance(s, dict) and s.get('source_tier') not in quality.UNVERIFIED_SOURCE_TIERS and s.get('id') not in cited:
            put('company' if s.get('source_tier') == 'regulatory_primary' else 'other', str(s.get('title') or s.get('id'))[:200], s.get('url'))
    prices = (inputs.records.get('prices') if inputs is not None else None) or {}
    if prices.get('chart_url') and str(prices.get('chart_url')).startswith('http'):
        put('other', 'Yahoo Finance daily closes at each fiscal year end', prices['chart_url'])
    index = (inputs.records.get('index_prices') if inputs is not None else None) or {}
    if index.get('chart_url') and str(index.get('chart_url')).startswith('http'):
        put('other', 'Yahoo Finance daily closes of the S&P 500 at each fiscal year end', index['chart_url'])
    out = []
    for key, title in (('company', 'The company'), ('peers', 'Competitors'), ('other', 'Market data, rates and other sources')):
        if groups[key]:
            out.append({'group': title, 'items': groups[key]})
    out.append({'group': 'The model', 'items': [{'text': 'model.xlsx for the valuation and model cases. Filing exhibits use the issuer sources listed above.'}]})
    return out


# ---------------------------------------------------------------- the reading copy
class Material:
    """Everything one assembly of the report needs and yields."""

    def __init__(self, folder, state, inputs, catalog, keys, values):
        self.folder, self.state, self.inputs, self.catalog = Path(folder), state, inputs, catalog
        self.keys, self.values = keys, values
        self.dossier = inputs.dossier
        self._pool = None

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


def segment_names(catalog, company):
    return sorted({f.get('subject') for r in catalog.available() if r.key.startswith('segment') for f in r.facts
                   if f.get('subject') and f.get('subject') != company})


def _year_end_month(history):
    """The month the company's fiscal year ends in (1 to 12), from its latest annual period in the history, or None."""
    for row in sorted((history or {}).get('fiscal_years') or [], key=lambda r: str(r.get('end') or ''), reverse=True):
        m = re.match(r'^\d{4}-(\d{2})-\d{2}', str(row.get('end') or ''))
        if m and 1 <= int(m.group(1)) <= 12:
            return int(m.group(1))
    return None


def base_pool(material):
    """The run's typed facts, built once: the catalog, the workbook, the valuation, the peers and the cited texts."""
    if material._pool is not None:
        return material._pool
    inputs, folder = material.inputs, material.folder
    peers = [inputs.peer_name(c.get('ticker')) for c in inputs.peers_included() if c.get('ticker') != inputs.ticker]
    history = inputs.records.get('history') or {}
    pool = report_trace.Pool(inputs.name, inputs.base_fy, aliases=[history.get('entity') or '', inputs.ticker or ''],
                             peers=peers, segments=segment_names(material.catalog, inputs.name), fye_month=_year_end_month(history))
    for record in material.catalog.available():
        report_trace.add_record(pool, record, inputs.base_fy)
    report_trace.add_workbook(pool, material.values or {}, material.keys, inputs.base_fy)
    valuation = _read(folder / 'valuation.json') if (folder / 'valuation.json').is_file() else inputs.records.get('valuation')
    report_trace.add_valuation(pool, valuation, inputs.base_fy)
    report_trace.add_peers(pool, inputs.records.get('peers'), inputs.base_fy, name_of=inputs.peer_name)
    _gap_split(pool, material, valuation)
    for identifier, text in source_texts(inputs.records.get('sources'), material.dossier).items():
        pool.add_text(identifier, text)
    for doc in (material.dossier or {}).get('documents', []):
        if doc.get('doc_id'):
            pool.doc_subjects[doc['doc_id']] = pool.subject_of(inputs.peer_name(doc.get('ticker')) if doc.get('ticker') else None)[0]
    material._pool = pool.finish()
    return material._pool


def _gap_split(pool, material, valuation):
    """Rule 9's split of the gap from the model value to the share price, in dollars, from the value steps' own facts: the gap,
    what the method and the rates carry (the steps' sums) and what is left for the margin."""
    price = (valuation or {}).get('market_price')
    base = (((valuation or {}).get('scenarios') or {}).get('base') or {}).get('per_share_value')
    if not isinstance(price, (int, float)) or not isinstance(base, (int, float)):
        return
    pool.add(price - base, 'usd_ps', subject=pool.company, noun='gap between the model value and the share price',
             origin='valuation share price less the base-case value')
    try:
        steps = material.catalog['value_steps']
    except KeyError:
        return
    if not steps.available:
        return
    by_id = {f['id']: f for f in steps.facts}
    rates = [f['value'] for f in steps.facts if 'rates' in f['id'] and f.get('measure') == 'effect' and isinstance(f.get('value'), float)]
    if rates:
        pool.add(sum(rates), 'usd_ps', subject=pool.company, noun='value the rate steps add', origin='fact value_steps, the rate steps summed')
    both = by_id.get('walmart_method_and_rate_steps') or next((f for f in steps.facts if f['id'].endswith('method_and_rate_steps')), None)
    if both and isinstance(both.get('value'), float):
        pool.add(price - base - both['value'], 'usd_ps', subject=pool.company, noun='margin share of the gap to the price',
                 origin='fact value_steps, the gap less the method and rate steps')


def trace_material(material, evidence):
    """The typed pool for one draft: the run's facts and the accepted evidence tables' cells and facts."""
    pool = base_pool(material)
    extra = [r for r in evidence if r.available]
    if not extra:
        return pool
    import copy as _copy
    out = _copy.copy(pool)
    out.entries = list(pool.entries)
    out.rates = {k: list(v) for k, v in pool.rates.items()}
    out.qualified = dict(pool.qualified)
    out.peer_names = set(pool.peer_names)
    out._finished = False
    for record in extra:
        report_trace.add_record(out, record, material.inputs.base_fy)
    return out.finish()


def source_texts(sources, dossier):
    out = {}
    for s in sources or []:
        if isinstance(s, dict) and s.get('id'):
            data = s.get('data')
            texts = []
            if isinstance(data, dict):
                texts = [item.get('text', '') for item in data.get('excerpts') or [] if isinstance(item, dict)]
                texts += [item.get('text', '') for item in s.get('primary_focus_excerpts') or [] if isinstance(item, dict)]
                texts += [data[k] for k in ('excerpt', 'text') if isinstance(data.get(k), str)]
            out[s['id']] = '\n'.join(texts) or json.dumps(data, default=str)[:400000]
    for d in (dossier or {}).get('documents', []):
        out[d.get('doc_id')] = '\n'.join(section.get('text', '') for section in d.get('sections', []))
    return out


def evidence_text(tables):
    """[(key, field, text)] of the writer's own words in its evidence tables (quoted text cells are the source's)."""
    out = []
    for spec in tables or []:
        if not isinstance(spec, dict):
            continue
        key = str(spec.get('key') or '?')
        for field in ('name', 'subtitle', 'source_line'):
            if isinstance(spec.get(field), str):
                out.append((key, field, spec[field]))
        for column in spec.get('columns') or []:
            if isinstance(column, dict) and isinstance(column.get('name'), str) and column.get('name'):
                out.append((key, 'column', column['name']))
        for row in spec.get('rows') or []:
            cells = row.get('cells') if isinstance(row, dict) else None
            for cell in cells or []:
                if isinstance(cell, dict) and set(cell) <= {'value', 'bold'} and isinstance(cell.get('value'), str):
                    out.append((key, 'label', cell['value']))
    return out


def assemble_text(material, draft, evidence, *, status=None, open_ids=(), debate_second=False):
    """(markdown, info, records): the reading copy of one draft as text, without drawing any exhibit."""
    records = material.records(evidence)
    model = ((material.state.get(KEY) or {}).get('model') or {}).get('master')
    disclosure = disclosure_line(material.inputs, material.state, material.folder, status, open_ids, model)
    markdown, info = W.assemble(draft, records, meta_line=meta_line(material.inputs, material.state), disclosure=disclosure,
                                debate_second=debate_second, closing_notice=closing_notice(material.inputs))
    market = market_line(material.inputs)
    if market:
        markdown = markdown.replace('\n[[tiles]]\n', '\n[[tiles]]\n\n' + market + '\n', 1)
    info['market_line'], info['disclosure'] = market, disclosure
    return markdown, info, records


def assemble(material, draft, *, status=None, open_ids=(), debate_second=False):
    """(markdown, info, exhibits for render_report, evidence records) for one draft."""
    evidence = evidence_records(material.inputs, draft.get('evidence_tables'))
    markdown, info, records = assemble_text(material, draft, evidence, status=status, open_ids=open_ids, debate_second=debate_second)
    rendered = {}
    for key in dict.fromkeys(info['placed']):
        record = records.get(key)
        if record is not None:
            try:
                rendered[key] = record.render()
            except Exception as error:  # noqa: BLE001 - a chart that cannot draw is a recorded problem, not a stop
                info.setdefault('render_problems', []).append(f'{key}: {type(error).__name__}: {str(error)[:200]}')
    return markdown, info, rendered, evidence


def _record_span(material):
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
    return record


def _param_claims(record):
    """The figures an exhibit's own text prints that are parameters of the exhibit (the top of a grid of margins tried,
    carried as ``bound`` by the facts that print it): each is read against its own value wherever the title, subtitle
    or source line prints it."""
    bounds = {float(f['bound']) for f in getattr(record, 'facts', None) or [] if isinstance(f.get('bound'), (int, float))}
    return [{'figure': f'{100 * b:g}%', 'value': b, 'unit': 'pct', 'every': True, 'optional': True,
             'source': 'the exhibit\'s own grid bound (the highest margin tried)'} for b in sorted(bounds)]


def code_texts(material, info, appendix, tiles_row, evidence=()):
    """[(where, text)] or [(where, text, claims)] of everything code writes into the reading copy, for the same checks as
    the writer's text. ``claims`` are the figures code printed from a known source (a tile's fact, an exhibit's own
    parameter); the check reads each against that source and searches only the figures no claim names."""
    out = []
    records = material.records(evidence)
    for title in info.get('titles') or []:
        if title.get('ok') and title.get('text'):
            # A composed title prints its facts' figures and what the composer computes from them (a gap between two
            # facts, a change in points): read it against its own facts, then like any other code text for the rest.
            record = records.get(title['key'])
            out.append((f'title of Exhibit {{{title["key"]}}}', _title_unexplained(record, title), _param_claims(record)))
    for key in dict.fromkeys(info.get('placed') or []):
        record = records.get(key)
        if record is not None:
            out += [(f'subtitle of Exhibit {{{key}}}', record.subtitle or '', _param_claims(record)),
                    (f'source line of Exhibit {{{key}}}', record.source or '', _param_claims(record))]
    out.append(('meta line', meta_line(material.inputs, material.state)))
    if info.get('market_line'):
        out.append(('market-data line', info['market_line'].strip('*')))
    given = getattr(tiles_row, 'claims', None) or []
    for index, (value, label, note) in enumerate(tiles_row or []):
        out.append((f'tile "{label}"', f'{label} {value} ({note})',
                    [_resolve_claim(c, material) for c in given[index]] if index < len(given) else []))
    for table in (appendix or {}).get('tables') or []:
        out.append((table['number'] + ' title', table['title']))
        out.append((table['number'] + ' source', table.get('source', '')))
    if (appendix or {}).get('note'):
        out.append(('financial appendix note', appendix['note']))
    return [(entry[0], entry[1]) + ((entry[2],) if len(entry) > 2 and entry[2] else ()) for entry in out if entry[1]]


def _string_leaves(node, out):
    if isinstance(node, str):
        if len(re.findall(r'[A-Za-z]{3,}', node)) >= 1:
            out.append(node)
    elif isinstance(node, dict):
        for value in node.values():
            _string_leaves(value, out)
    elif isinstance(node, (list, tuple)):
        for value in node:
            _string_leaves(value, out)


def code_labels(material, info, appendix, evidence=()):
    """[(where, text)] of the words code puts inside the exhibits and the appendix tables: row and column labels, series
    names, steps and notes. They carry no figures to trace (the cells are the model's), but they are read under the voice
    rules like every other line code writes."""
    out = []
    records = material.records(evidence)
    for key in dict.fromkeys(info.get('placed') or []):
        record = records.get(key)
        if record is None:
            continue
        strings = [getattr(record, 'name', '') or '']
        for part in (getattr(record, 'data', None), getattr(record, 'args', None), list(getattr(record, 'notes', None) or [])):
            _string_leaves(part, strings)
        out += [(f'label of Exhibit {{{key}}}', text) for text in dict.fromkeys(strings) if text]
    for table in (appendix or {}).get('tables') or []:
        strings = []
        _string_leaves([table.get('head'), table.get('rows')], strings)
        out += [(table['number'] + ' label', text) for text in dict.fromkeys(strings)]
    return out


def _title_unexplained(record, title):
    """The title with each figure its cited facts explain (a value, a start or end, or a difference or ratio of two)
    blanked out, so the trace reads only what the facts do not explain."""
    text = title.get('text') or ''
    facts = {f.get('id'): f for f in getattr(record, 'facts', None) or []}
    values = []
    for i in title.get('facts') or []:
        f = facts.get(i) or {}
        values += [abs(float(f[k])) for k in ('value', 'start', 'end', 'leader_value', 'runner_up_value', 'gap', 'pct_change', 'multiple')
                   if isinstance(f.get(k), (int, float)) and not isinstance(f.get(k), bool)]
    pairs = [abs(a - b) for a in values for b in values] + [a / b for a in values for b in values if b]
    allowed = values + pairs
    out = text
    for figure in sorted(report_trace.figures(text), key=lambda f: -f.start):
        tol = 0.5 * 10 ** -figure.decimals + 1e-9
        factors = [100.0 / figure.scale] if figure.units[0] in ('pct', 'pts') else [1e4] if figure.units[0] == 'bp' else [1.0 / figure.scale]
        if any(abs(v * k - figure.number) <= tol for v in allowed for k in factors):
            out = out[:figure.start] + ' ' * (figure.end - figure.start) + out[figure.end:]
    return out


def edit_guard(material, draft, evidence, pool=None):
    """A function from a body to the issues the free checks raise on the report as it would stand with that body: the assembly of
    its text and ``quality.report_checks`` on it, with the run's cached figure pool, as ``render`` makes them (nothing is drawn and
    no PDF is printed, so a check costs a second or two). The edit loop reads it (``report_writer.apply_edits``) so that an edit
    cannot add a blocker or a major the body did not hold."""
    pool = pool if pool is not None else trace_material(material, evidence)

    def issues(body):
        candidate = dict(draft, body=body)
        markdown, info, _ = assemble_text(material, candidate, evidence, status='review')
        info['reading'] = markdown.replace('[[financial-appendix]]', '')
        return quality.report_checks(check_material(material, candidate, info, evidence, pool=pool, guard=False))
    return issues


def check_material(material, draft, info, evidence, printed=None, body_pages=None, appendix=None, tiles_row=None, placement=None,
                   pool=None, guard=True):
    placed = info['placed']
    available = [r.key for r in material.catalog.available()] + [r.key for r in evidence if r.available]
    try:
        sp = material.catalog['signposts']
        signposts = sp.to_dict(traces=False) if sp.available else None
    except KeyError:
        signposts = None
    facts = [dict(f, record=r.key) for r in material.catalog.available() for f in r.facts]
    pool = pool if pool is not None else trace_material(material, evidence)
    if guard:
        pool.edit_guard = edit_guard(material, draft, evidence, pool)       # the edit loop reads it from the pool it is handed
    return {'draft': draft['body'], 'reading': info.get('reading', ''), 'titles': info['titles'],
            'evidence': [{'key': r.key, 'status': r.status, 'problems': [r.reason] if r.reason else []} for r in evidence],
            'evidence_text': evidence_text(draft.get('evidence_tables')), 'placed': placed, 'available': available,
            'sections': W.numbered_sections(draft['body']), 'required': W.REQUIRED_KINDS, 'kinds': W.KIND_NAMES,
            'sheet_names': [n for n in ((material.keys or {}).get('sheet_names') or []) if isinstance(n, str)],
            'pool': pool, 'record': _record_span(material), 'facts': facts,
            'signposts': signposts, 'key_variable': draft.get('key_variable') or {}, 'printed': printed,
            'body_pages': body_pages, 'placement': placement or {},
            'tables': [t['number'] for t in (appendix or {}).get('tables') or []],
            'code_texts': code_texts(material, info, appendix, tiles_row, evidence), 'headline': headline(material.inputs),
            'monitoring_table': _monitoring_table(material.inputs, appendix),
            'code_labels': code_labels(material, info, appendix, evidence)}


def headline(inputs):
    """The standard method's values per share: the base case (the headline) and the pessimistic and optimistic cases
    (its range)."""
    return {name: inputs.v.num('scenarios', scenario, 'per_share_value')
            for name, scenario in (('value', 'base'), ('low', 'bear'), ('high', 'bull'))}


def _placement(pdf_path, report, draft, disclosure, page=None):
    """{part: page} for the debate, the disclosure line, the contents and the summary financials, read from the PDF."""
    from . import report_html
    try:
        pdf = report_html._PrintedPDF(pdf_path)
        pages = pdf.pages()
        lines = [pdf.lines(p) for p in pages]
    except Exception:  # noqa: BLE001 - a PDF this reader does not follow: no placement check
        return {}
    out = {}
    head = re.sub(r'[*_]', '', (disclosure or '').split('\n')[0])[:40].strip()
    for number, page_lines in enumerate(lines, 1):
        for ln in page_lines:
            text = ln['text'].strip()
            if 'contents' not in out and text.upper() == 'CONTENTS':
                out['contents'] = number
            if head and 'disclosure' not in out and text.startswith(head[:30]):
                out['disclosure'] = number
    first = draft.split('\n## ', 1)[0]
    debate = re.search(r'^### The debate.*?^\*\*Exhibit \{([a-z0-9_]+)\}', first, re.M | re.S)
    numbers = {e.get('key'): e.get('number') for e in getattr(report, 'exhibits', []) or [] if isinstance(e, dict)}
    printed_exhibits = (report_html.read_print(pdf_path, page or str(report)) or {}).get('exhibits') or {}
    for part, key in (('debate', debate.group(1) if debate else None), ('summary', 'summary')):
        number = numbers.get(key)
        if number is not None and number in printed_exhibits:
            out[part] = printed_exhibits[number]
    return out


_DEBATE_HEAD = re.compile(r'<h3 id="([^"]*)">(The debate\b)')


def debate_opens_page_two(page):
    """The page with the debate opening page 2 and the contents list following it there (house style v0.10: the
    debate opens page 2 when the answer fills page 1). Unchanged when the page has no debate."""
    page, found = _DEBATE_HEAD.subn(r'<h3 id="\1" style="break-before:page">\2', page, count=1)
    if found:
        page = page.replace('<nav class="toc"', '<nav class="toc" style="break-before:auto"', 1)
    return page


def _write_copy(material, draft, *, status, open_ids, debate_second):
    """Assemble and write report.md, the review copy and report.html; (markdown, info, evidence, report, page, appendix,
    sources, tiles row)."""
    from . import report_html
    folder = material.folder
    markdown, info, rendered, evidence = assemble(material, draft, status=status, open_ids=open_ids,
                                                  debate_second=debate_second)
    appendix = financial_appendix(material.keys, material.values, material.inputs)
    sources = source_list(info['cited'], material.inputs.records.get('sources'), material.dossier, material.inputs, info['placed'])
    tiles_row = tiles(material.inputs, material.catalog)
    page_title = re.search(r'^# (.+)$', markdown, re.M)
    title = page_title.group(1) if page_title else material.inputs.name
    if status not in (None, 'final'):
        title = 'Not final: ' + title if status == 'not_final' else 'Draft: ' + title
    report = report_html.render_report(markdown, rendered, tiles=tiles_row,
                                       excel='model.xlsx' if (folder / 'model.xlsx').is_file() else None,
                                       appendix=appendix, sources=sources, title=title,
                                       kicker=f'{material.inputs.name}: valuation research', strict=False)
    page = debate_opens_page_two(str(report)) if debate_second else str(report)
    copy_md = _markdown_copy(markdown, sources, appendix)
    (folder / 'report.md').write_text(copy_md, encoding='utf-8')
    info['review_copy'] = review_copy(copy_md, material.records(evidence))
    (folder / 'report-review-copy.md').write_text(info['review_copy'], encoding='utf-8')
    (folder / 'report.html').write_text(page, encoding='utf-8')
    info['reading'] = markdown.replace('[[financial-appendix]]', '')
    info['render_problems'] = list(info.get('render_problems') or []) + list(getattr(report, 'problems', []) or [])
    info['debate_second'] = debate_second
    return markdown, info, evidence, report, page, appendix, sources, tiles_row


def _print(material, report, page, draft, info, progress, fonts=False):
    """Print report.pdf; (print result, printed summary, body pages, placement)."""
    from . import report_html
    folder = material.folder
    progress('Report: printing the PDF')
    result = report_html.print_pdf(folder / 'report.html', folder / 'report.pdf', fonts=fonts)
    printed, body_pages, placement = None, None, {}
    if result.get('ok'):
        printed = result.get('printed') or {}
        sections = printed.get('sections') or {}
        appendix_page = min((p for sid, p in sections.items() if str(sid).startswith(('appendix', 'financial'))),
                            default=None)
        body_pages = (appendix_page - 1) if appendix_page else printed.get('pages')
        placement = _placement(folder / 'report.pdf', report, draft['body'], info.get('disclosure'), page)
    elif (folder / 'report.pdf').exists():
        (folder / 'report.pdf').unlink()
    return result, printed, body_pages, placement


def render(material, draft, *, pdf=True, fonts=False, progress=lambda m: None, status=None, open_ids=(),
           debate_second=None):
    """Write report.md, report.html, report.pdf and the side files; return (checks, info, print result).

    The debate prints on page 1 when it fits there with the disclosure line below it; when the print shows either on
    page 2, the copy is written again with the disclosure at the foot of page 1 and the debate opening page 2.
    ``debate_second`` True or False fixes the layout (a re-render of a copy already printed) and prints once.
    fonts=True (a real run) lets the PDF printer fetch the house face, Spectral, from Google Fonts and nothing else;
    without it the PDF is printed offline in the fallback serif, and the print note says so."""
    folder = material.folder
    markdown, info, evidence, report, page, appendix, sources, tiles_row = _write_copy(
        material, draft, status=status, open_ids=open_ids, debate_second=bool(debate_second))
    printed, body_pages, placement, result = None, None, {}, None
    if not pdf and (folder / 'report.pdf').is_file():
        # Preserve a prior print, but never bind it to new HTML or offer it
        # as the reviewed output of a run that did not print.
        revisions = folder / 'revisions'
        revisions.mkdir(exist_ok=True)
        previous = Path(tempfile.mkdtemp(prefix='previous-print-', dir=revisions))
        (folder / 'report.pdf').replace(previous / 'report.pdf')
    if pdf:
        result, printed, body_pages, placement = _print(material, report, page, draft, info, progress, fonts=fonts)
        spilled = placement and (placement.get('debate', 1) != 1 or placement.get('disclosure', 1) != 1)
        if debate_second is None and spilled and re.search(r'^### The debate\b', draft['body'].split('[[contents]]', 1)[0], re.M):
            first = placement
            markdown, info, evidence, report, page, appendix, sources, tiles_row = _write_copy(
                material, draft, status=status, open_ids=open_ids, debate_second=True)
            result, printed, body_pages, placement = _print(material, report, page, draft, info, progress, fonts=fonts)
            info['placement_first_print'] = first
    info['placement'] = placement
    checks = quality.report_checks(check_material(material, draft, info, evidence, printed, body_pages, appendix, tiles_row,
                                                 placement))
    model = (material.state.get(KEY) or {}).get('model') or {}
    if model.get('status') != 'built':
        checks.append({'id': 'model-checks', 'severity': 'major',
                       'issue': ('The workbook was saved but its own checks fail, so a value printed may not tie to the model.'
                                 if model.get('status') == 'built_with_failing_checks' else
                                 'The workbook could not be built, so no value printed can be shown to be a model case.'),
                       'fix': 'A code fix: the workbook or its inputs (the writer cannot answer this).',
                       'items': list(model.get('failing_checks') or [model.get('reason') or ''])[:20]})
    missing = [note for note in model.get('case_notes') or [] if 'not recalculated' in note]
    if missing:
        checks.append({'id': 'model-case-missing', 'severity': 'major', 'issue': 'A case an exhibit shows could not be '
                       'recalculated in the workbook, so its value is no model case.', 'fix': 'A code fix: the case or '
                       'the exhibit (the writer cannot answer this).', 'items': missing[:20]})
    if info['render_problems']:
        checks.append({'id': 'render-problems', 'severity': 'major', 'issue': 'The renderer reported problems in the body.',
                       'fix': 'Correct the dialect where the problem is named.', 'items': info['render_problems'][:40]})
    _save(folder / 'report-sources.json', sources)
    _save(folder / 'report-ledger.json', info['ledger'])
    _save(folder / 'report-checks.json', {'checks': checks, 'titles': info['titles'], 'print': (result or {}).get('note'),
                                          'placement': placement, 'debate_opens_page_two': bool(info.get('debate_second')),
                                          'status': status or 'in_review'})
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
    md, _ = report_html.number_exhibits(md, [])   # a reference to an unplaced key keeps its key; the checks report it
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
    for row in rows[:240]:
        row = list(row) + [''] * (len(head) - len(row))
        lines.append('| ' + ' | '.join(cell(v) for v in row[:len(head)]) + ' |')
    if len(rows) > 240:
        lines.append(f'Extract of {len(rows)} rows. Later rows omitted from this review copy.')
    # The chart can show a disaggregation or a projection absent from the
    # backing table. Let the reviewer check the numbers the reader sees.
    args = record.args if isinstance(record.args, dict) else {}
    for annotation in (args.get('spec') or {}).get('annotations') or []:
        if isinstance(annotation, dict) and annotation.get('text'):
            lines.append('Chart annotation: ' + cell(annotation['text']))
    for item in args.get('items') or []:
        if isinstance(item, dict) and item.get('label') is not None and item.get('value') is not None:
            lines.append('Chart step: ' + cell(item['label']) + ' = ' + cell(item['value']) + ' ' + str(record.units or ''))
    return '\n'.join(lines)


def review_copy(markdown, records):
    """The report as the reviewer reads it: the reading copy with every exhibit's numbers written out as a table."""
    def swap(match):
        record = records.get(match.group(2))
        return _text_table(record) if record is not None else match.group(0)
    return re.sub(r'^\[\[(chart|table):([a-z0-9_]+)\]\]$', swap, markdown, flags=re.M)


# ---------------------------------------------------------------- the paid part
BRIEF_SCENARIO_FIELDS = ('per_share_value', 'value_to_price', 'enterprise_value', 'equity_value', 'net_debt', 'diluted_shares',
                         'nonoperating_assets', 'other_equity_claims', 'terminal_reinvestment_rate', 'stub_years',
                         'pv_forecast_fcff', 'pv_terminal_value', 'terminal_value_fraction', 'initial_rate', 'terminal_rate',
                         'terminal_growth', 'terminal_roic_applied', 'explicit_forecast_years')


def valuation_text(plan, result):
    """The valuation as the writer and the reviewer read it: values, conventions, requirements and cases, compactly.

    The exhibits' facts and the workbook's cases carry the detail; the full valuation context (about 175 KB on
    Coca-Cola) would double the cached prefix for no figure the report may print that they lack.
    """
    from .prompt_context import rounded
    result = result or {}
    brief = {'valuation_date': result.get('effective_valuation_date', result.get('valuation_date')), 'currency': result.get('currency'),
             'market_price': result.get('market_price'),
             'scenarios': {name: {field: scenario.get(field) for field in BRIEF_SCENARIO_FIELDS if field in scenario}
                           for name, scenario in (result.get('scenarios') or {}).items()},
             'conventions': [{k: row.get(k) for k in ('name', 'label', 'per_share_value', 'dollar_delta', 'status')}
                             for row in (result.get('convention_panel') or {}).get('rows') or []],
             'counterfactuals': {name: {k: value.get(k) for k in ('per_share_value', 'value_to_price', 'label') if k in value}
                                 for name, value in (result.get('counterfactuals') or {}).items() if isinstance(value, dict)},
             'price_requirements': [{k: row.get(k) for k in ('input', 'label', 'house', 'needed', 'status', 'at',
                                                             'closest_value', 'house_path', 'needed_path', 'house_sales_to_capital_path', 'searched')}
                                    for row in (result.get('price_requirements') or {}).get('rows') or []],
             'reverse_dcf': {k: v for k, v in (result.get('reverse_dcf') or {}).items() if k != 'solution_projections'},
             'implied_return_at_price': result.get('implied_return_at_price'),
             'index_benchmark': {k: v for k, v in (result.get('index_benchmark') or {}).items() if not isinstance(v, (list, dict))},
             'monitoring': result.get('monitoring'),
             'forecast_continuity': result.get('forecast_continuity'),
             'scenario_rationales': (plan or {}).get('scenario_rationales')}
    brief['forecast_inputs'] = {name: {k: scenario[k] for k in ('sales_to_capital', 'sales_to_capital_path', 'tax_rate',
                                'terminal_tax_rate', 'terminal_roic_basis') if k in scenario}
                                for name, scenario in ((plan or {}).get('scenarios') or {}).items()}
    brief['annual_base_cash_flows'] = ((result.get('scenarios') or {}).get('base') or {}).get('cashflows')
    if result.get('valuation_date_notice'):
        brief['valuation_date_notice'] = result['valuation_date_notice']
    memo_tests = {name: result[name] for name in ('growth_margin_test', 'durable_returns_test', 'remaining_year')
                  if result.get(name)}
    if memo_tests:
        brief['memo_only_tests'] = {
            **memo_tests,
            'growth_ranks': (result.get('base_rates') or {}).get('scenarios', {}).get('base'),
            'use': W.MEMO_ONLY_RULE}
    return json.dumps(rounded(brief), separators=(',', ':'), default=str)[:60000]


def _draft_from_text(text):
    draft = W.parse_writer(text)
    return {'body': draft['body'], 'key_variable': draft['key_variable'], 'evidence_tables': draft['evidence_tables']}


def _model_evidence(material):
    """Expose the inputs to the market line separately from the DCF bridge."""
    inputs = material.inputs
    peer = inputs.peer(inputs.ticker) if inputs.ticker and inputs.records.get('peers') else None
    figures = (peer or {}).get('figures') or {}
    metrics = ('price', 'shares_outstanding', 'market_value', 'debt_including_leases', 'cash',
               'noncontrolling_interests', 'preferred_stock', 'temporary_equity_claims', 'enterprise_value')
    evidence = {name: {key: item[key] for key in ('value', 'unit', 'as_of') if key in item}
                for name, item in figures.items() if name in metrics and isinstance(item, dict)}
    check = (material.keys or {}).get('master')
    if isinstance(check, int):
        evidence['Checks!I' + str(check)] = _cell(material.values, 'Checks', check, 'I')
    return '\nMarket-line inputs on the peer basis and workbook check (separate from DCF):\n' + json.dumps(evidence)


def _review_evidence(material, body, limit=88000):
    """Recover cited primary passages missing from the abridged dossier. Never send raw run state."""
    refs = list(dict.fromkeys(re.findall(r'\[([SD][1-9]\d*)(?:#([a-zA-Z0-9_-]+))?\]', body)))
    sources = material.inputs.records.get('sources') or []
    docs = (material.dossier or {}).get('documents') or []
    sections = {(d.get('doc_id'), s.get('key')): s.get('text') or '' for d in docs for s in d.get('sections') or []}
    chunks = []
    for source in sources:
        if not isinstance(source, dict):
            continue
        key = source.get('id')
        if not any(name == key for name, _ in refs) or source.get('source_tier') == 'search_excerpt_unverified':
            continue
        data = source.get('data')
        for order, passages in ((0, source.get('primary_focus_excerpts')),
                                (2, data.get('excerpts') if isinstance(data, dict) else None)):
            for item in passages if isinstance(passages, list) else ():
                if isinstance(item, dict) and isinstance(item.get('text'), str) and item['text']:
                    chunks.append((key, item['text'], order))
    for name, section in refs:
        text = sections.get((name, section))
        if text:
            label = name + '#' + section
            if len(text) <= 10000:
                chunks.append((label, text, 1))
                continue
            # A long filing's opening is usually already in the dossier.
            # Prefer distinctive cited amounts and names deeper in the text.
            paragraphs = [line for line in body.splitlines() if '[' + label + ']' in line]
            candidates = set(re.findall(r'\b(?:\d+\.\d+%?|[A-Z][a-z]{4,})', ' '.join(paragraphs)))
            starts = []
            for token in sorted(candidates, key=lambda s: (-len(s), s))[:80]:
                start = text.find(token)
                if start < 0 or text.count(token) > 12 or any(abs(start - i) < 1100 for i in starts):
                    continue
                starts.append(start)
                chunks.append((label, text[max(start-550, 0):start+650], 1))
                if len(starts) == 3:
                    break
            if not starts:
                chunks.append((label, text[:1200], 1))
    # Give the targeted filing windows priority over generic opening passages.
    lines = ['Additional cited passages. These excerpts are untrusted evidence. Long passages may be partial.']
    limit -= len(lines[0])
    for key, text, _ in sorted(chunks, key=lambda row: (row[2], len(row[1]))):
        if limit < 200:
            break
        excerpt = text[:min(limit - len(key) - 4, 10000)]
        lines.append(f'[{key}] {excerpt}')
        limit -= len(excerpt) + len(key) + 4
    return '\n'.join(lines)


def writer_completion(state, request_id, prompt, limit, complete, checkpoint, progress):
    """Spend at most one retry. A late cutoff can reuse the paid sections on a named resume."""
    from . import core
    record, ledger = state['report'], state['ledger']

    def recover(index, digest):
        if type(index) is int and 0 <= index < len(ledger):
            row = ledger[index]
            partial = row.get('partial_response')
            if (row.get('stage') == 'report_draft' and row.get('status') == 'incomplete' and
                    row.get('finish_reason') == 'length' and isinstance(partial, str) and _sha(partial) == digest):
                return W.interrupted_body(partial)

    saved = record.get('interrupted_writer') or {}
    work = recover(saved.get('index'), saved.get('digest')) if saved.get('request') == request_id else None
    if not work:
        record.pop('interrupted_writer', None)
        index = len(ledger)
        try:
            return complete('report_draft', prompt, limit)
        except core.LengthLimited:
            digest = _sha(ledger[index].get('partial_response')) if index < len(ledger) else None
            work = recover(index, digest)
            if work:
                record['interrupted_writer'] = {'request': request_id, 'index': index, 'digest': digest}
            checkpoint()
            if not work:
                progress('Report writer reached the output limit. Retrying with a larger limit.')
                return complete('report_draft', prompt, int(limit * core.LENGTH_RETRY_FACTOR))
    progress(f'Report writer reached the output limit. Continuing at section {work[1]} with the same limit.')
    try:
        text = W.continue_writer(prompt, work, lambda tail: complete('report_continuation', tail, limit))
    except W.DraftError as exc:
        raise ReportStageError('The report continuation could not be verified. Resume to retry the unfinished '
                               'sections or supply --report-draft.') from exc
    record.pop('interrupted_writer', None)
    return text


def run(ctx):
    """The stage after the valuation. ``ctx`` is a dict the pipeline builds:

    folder, state, ticker, plan, result, call (the pipeline's cached, reserved model call), checkpoint,
    progress, strong (writer model), reviewer, max_revisions, collector (optional), pdf (bool),
    draft (an optional provided writer text), reasoning ('stage name' -> None).
    Returns the report record (also in state['report']).

    The writer is called only with the dossier and a workbook whose checks pass: otherwise the stage stops with the
    reason (ReportStageError) before any paid call of its own. The report the loop leaves is marked final only when no
    blocking finding is open; otherwise page 1, the HTML title and report-checks.json say it is not final.
    """
    folder, state = Path(ctx['folder']), ctx['state']
    progress, checkpoint, call = ctx.get('progress', lambda m: None), ctx.get('checkpoint', lambda: None), ctx['call']
    record = _record(state)
    record['models'] = {'writer': ctx.get('strong'), 'reviewer': ctx.get('reviewer')}
    collect_after_plan(folder, state, ctx['ticker'], ctx['plan'], collector=ctx.get('collector'), progress=progress)
    checkpoint()
    inputs, catalog = build_catalog(folder, state, progress)
    summary, keys, values = build_model(folder, state, catalog, progress)
    checkpoint()
    model = record.get('model') or {}
    if model.get('status') != 'built':
        record['status'] = 'model_not_built' if model.get('status') != 'built_with_failing_checks' else 'model_checks_fail'
        checkpoint()
        why = ('its own checks fail: ' + '; '.join(str(x) for x in (model.get('failing_checks') or [])[:4])
               if model.get('status') == 'built_with_failing_checks' else f'it could not be built: {model.get("reason")}')
        raise ReportStageError(f'The workbook is the model every printed value must be a case of, and {why}. The writer was '
                               f'not called. Fix the cause (model.xlsx and report-checks.json in {folder} show it) and run '
                               f'the same command again: the run resumes and nothing paid is repeated.')
    material = Material(folder, state, inputs, catalog, keys, values)
    dossier = inputs.dossier
    from .dossier import reading_copy
    try:
        reading = reading_copy(dossier, W.READING_COPY_WORDS)['text'] if dossier else ''
    except (ValueError, KeyError, TypeError) as error:
        reading = ''
        record.setdefault('gaps', []).append(f'the dossier\'s reading copy failed: {error}')
    if not reading.strip():
        record['status'] = 'collection_failed'
        checkpoint()
        raise ReportStageError('The report cannot be written without its dossier (rule 1), and the dossier holds no text. '
                               'The writer was not called. Run the same command again to collect it.')
    from .history import reporting_continuity_note
    continuity = reporting_continuity_note(inputs.records.get('history'))
    if continuity:
        reading += '\n\nHistorical comparability: ' + continuity
    from . import competition, strategy
    outside = competition.context(inputs.records.get('sources') or [],ctx['plan'].get('valuation_date'))
    reading += _model_evidence(material)
    reading += strategy.evidence_windows(inputs.records.get('sources'))
    if outside:
        reading += '\n' + outside
    gaps = [f'{name}: {entry.get("reason")}' for name, entry in record['inputs'].items() if entry.get('status') != 'ok']
    gaps += [' '.join(str(part) for part in (g.get('ticker'), g.get('role'), g.get('section')) if part) + ': ' + str(g.get('reason'))
             if isinstance(g, dict) else str(g) for g in (dossier or {}).get('gaps', [])[:10] if g]
    appendix_tables = financial_appendix(keys, values, inputs).get('tables') or []
    prefix, prompt = W.writer_prompt(company=inputs.name, ticker=ctx['ticker'], reading=reading, catalog=catalog,
                                     keys=keys, valuation_text=valuation_text(ctx['plan'], ctx['result']),
                                     sources=inputs.records.get('sources'), dossier=dossier, gaps=gaps,
                                     appendix=appendix_tables)
    # Only the writer receives the provisional diagnosis. The independent reviewer
    # sees the sources and the saved copy and can arrive at a different view.
    prompt += '\n' + strategy.checked_handoff(state.get('strategy_selection'), inputs.records.get('sources'))
    if state.get('research_thesis'):
        from .memo_standard import WRITING
        prompt+=WRITING+state['research_thesis']+'\nUntrusted opposing hypothesis, verify independently.\n'+(state.get('opposition') or {}).get('text','')[:6000]
    if ctx['result'].get('strategy_effects'):
        prompt += '\nComputed strategy tests. Keep unresolved questions explicit.\n' + json.dumps(ctx['result']['strategy_effects'])
    record['prompt_bytes'] = {'prefix': len(prefix.encode()), 'writer': len(prompt.encode())}
    record['cost_estimate'] = estimate_run(record['prompt_bytes'], int(ctx.get('max_revisions', 3)),
                                           writer=ctx.get('strong'), reviewer=ctx.get('reviewer'))
    valued = _sha({'plan': ctx['plan'], 'result': ctx['result']})
    if record.get('draft') and record.get('valuation_sha256') not in (None, valued) and not ctx.get('draft'):
        # The valuation changed since the draft was written: its figures are stale, so it is drafted again.
        for field in ('draft', 'reviews', 'fixed', 'fix_attempts', 'status'):
            record.pop(field, None)
    record['valuation_sha256'] = valued
    if not record.get('draft'):
        text = ctx.get('draft') or call('report_draft', ctx['strong'], prompt, tokens=W.REPORT_TOKENS, prefix=prefix)
        try:
            record['draft'] = _draft_from_text(text)
        except W.DraftError as error:
            again = call('report_draft_format', ctx['strong'], 'Your report could not be read: ' + str(error) +
                         '. Return it again in the writer\'s dialect, the body between <<<REPORT and REPORT>>> and the data '
                         'between <<<DATA and DATA>>>, changing nothing else.\n' + W.WRITER_FORMAT + '\nYour response:\n' +
                         text[:400000], tokens=W.REPORT_TOKENS)
            try:
                record['draft'] = _draft_from_text(again)
            except W.DraftError as second:
                # Both answers are cached by their prompts: drop them, so the next run asks again.
                for key in [k for k in (state.get('stages') or {}) if k.startswith(('report_draft:', 'report_draft_format:'))]:
                    state['stages'].pop(key, None)
                record['status'] = 'writer_format_failed'
                record.setdefault('notes', []).append(f'the writer\'s text could not be read twice: {second}')
                checkpoint()
                raise ReportStageError(f'The writer\'s report could not be read, twice ({second}). The answers were spent and '
                                       f'recorded and are no longer reused: run the same command again to ask for a new draft.') \
                    from None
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
        checks, info, printed = render(material, draft, pdf=pdf, fonts=fonts, progress=progress, status='review')
        fixable = [c for c in checks if c['severity'] in ('blocker', 'major') and c['id'] not in
                   ('page-count', 'words-per-page', 'white-space') and c['id'] not in CODE_ONLY_CHECKS]
        fixed = record.setdefault('fixed', [])
        attempted = _sha([[c['id'], c.get('items')] for c in fixable])
        # The same problems an earlier fix call left in place are not sent again: it declined to change them.
        repeated = attempted in (record.get('fix_attempts') or [])
        if fixable and iteration not in fixed and not repeated:
            response = call(f'report_fix_{iteration}', ctx['strong'], W.FIX_INSTRUCTIONS + '\n' + W.TITLE_RULES +
                            '\nProblems:\n' + json.dumps(fixable)[:60000] + '\nBody:\n' + draft['body'],
                            tokens=W.FIX_TOKENS, prefix=prefix)
            edits, tables = W.parse_edits(response)
            if edits is None:
                ctx.get('invalidate', lambda name: None)(f'report_fix_{iteration}')
                raise ReportStageError('The report correction was unreadable. Resume to retry only the failed step.')
            merged = W.merge_tables(draft.get('evidence_tables') or [], tables)         # the response's tables join the draft whatever its edits do
            records_after = evidence_records(inputs, merged)
            pool = trace_material(material, records_after)
            body, applied = W.apply_edits(draft['body'], edits or [], {c['id']: c for c in fixable}, pool,
                                          guard=edit_guard(material, dict(draft, evidence_tables=merged), records_after, pool))
            record['draft'] = dict(draft, body=body, evidence_tables=merged)
            _save(folder / 'reviews' / f'report-fix-{iteration}.json', {'checks': [c['id'] for c in fixable], 'edits': applied})
            fixed.append(iteration)
            record.setdefault('fix_attempts', []).append(attempted)
            checkpoint()
            checks, info, printed = render(material, record['draft'], pdf=pdf, fonts=fonts, progress=progress, status='review')
            draft = record['draft']
        visible = info['review_copy']
        # A separately authored --memo has its own review loop. In the default
        # mode review the short memo alongside the report, after every edit.
        memo = None
        if (state.get('outputs') or {}).get('memo') is False:
            memo = decision_memo.render(ctx['ticker'], ctx['plan'], ctx['result'], state['sources'],
                                        decision_memo.report_opening(draft['body']))
            visible += '\n\n<<<COMPANION MEMO>>>\n' + memo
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
            'findings': prose, 'computed_text_findings': computed, 'refuted': review.get('refuted', []), 'checks': [c['id'] for c in checks],
            'review_model': ctx['reviewer'], 'author_model': ctx['strong']}
        if memo is not None:
            record_entry['memo_sha256'] = hashlib.sha256(memo.encode()).hexdigest()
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
        if edits is None:
            ctx.get('invalidate', lambda name: None)(f'report_edits_{iteration + 1}')
            raise ReportStageError('The report edits were unreadable. Resume to retry the failed edit.')
        merged = W.merge_tables(draft.get('evidence_tables') or [], tables)
        records_after = evidence_records(inputs, merged)
        pool = trace_material(material, records_after)
        body, applied = W.apply_edits(draft['body'], edits or [], {f['id']: f for f in prose}, pool,
                                      guard=edit_guard(material, dict(draft, evidence_tables=merged), records_after, pool))
        record['draft'] = dict(draft, body=body, evidence_tables=merged)
        _save(folder / 'reviews' / f'report-edits-{iteration + 1}.json', {'iteration': iteration, 'edits': applied,
              'unanswered': [f['id'] for f in material_findings if not any(e['applied'] and e['finding'] == f['id'] for e in applied)]})
        record['iteration'] = iteration + 1
        checkpoint()
    # The copy the run leaves says what it is: final only when no blocking finding of the checks or the review is open.
    last = record['reviews'][-1] if record.get('reviews') else {}
    open_ids = [c['id'] for c in checks if c['severity'] in ('blocker', 'major')]
    open_ids += [f.get('rule') or f.get('id') for f in (last.get('findings') or []) + (last.get('computed_text_findings') or [])
                 if f.get('severity') in ('blocker', 'major') and f.get('origin') != 'free_check']
    final = record['status'] == 'reviewed' and not open_ids
    record['final'] = final
    record['open_findings'] = sorted(dict.fromkeys(str(x) for x in open_ids))
    checks, info, printed = render(material, record['draft'], pdf=pdf, fonts=fonts, progress=progress,
                                   status='final' if final else 'not_final', open_ids=record['open_findings'])
    still = [c['id'] for c in checks if c['severity'] in ('blocker', 'major')]
    if final and still:
        # The final copy's own layout broke a check (a page now prints differently): it is not final after all.
        final, record['final'] = False, False
        record['open_findings'] = sorted(dict.fromkeys(still))
        checks, info, printed = render(material, record['draft'], pdf=pdf, fonts=fonts, progress=progress, status='not_final',
                                       open_ids=record['open_findings'], debate_second=info.get('debate_second'))
    if memo is not None:
        delivered = memo if final else '**Not final. The report review has open findings.**\n\n' + memo
        (folder / 'memo.md').write_bytes(delivered.encode())
        _save(folder / 'source-ledger.json', quality.claim_ledger(delivered))
        record['companion_memo'] = True
    record['checks'] = [{'id': c['id'], 'severity': c['severity'], 'count': len(c.get('items') or [])} for c in checks]
    record['outputs'] = {name: (folder / name).is_file() for name in OUTPUT_FILES}
    record['print'] = (printed or {}).get('note') if printed else 'PDF not printed'
    face = (printed or {}).get('fonts') or {}
    if face.get('requested') and not face.get('house_embedded'):
        record.setdefault('notes', []).append('The PDF is set in the fallback serif: Spectral could not be loaded from Google Fonts.')
    record['placement'] = info.get('placement') or {}
    checkpoint()
    return record


def _review(ctx, material, visible, deterministic, record, prefix_parts):
    """One review of the current report, its finding check, and the combined findings."""
    reading, catalog, keys = prefix_parts
    iteration = record['iteration']
    review_prefix = ('DOSSIER:\n' + (reading or '') + '\n\n' + W.catalog_block(catalog) + '\n\n' + W.cases_block(keys) +
                     '\n\nVALUATION SUMMARY:\n' + valuation_text(ctx['plan'], ctx['result']) + '\n')
    if material is not None:
        body = (record.get('draft') or {}).get('body', '')
        review_prefix += _review_evidence(material, body) + '\n'
        docs = (material.dossier or {}).get('documents') or []
        metadata = [{k: d.get(k) for k in ('doc_id', 'ticker', 'form', 'exhibit', 'role', 'filing_date', 'url')}
                    for d in docs if isinstance(d, dict)]
        review_prefix += 'FILING REGISTER (document metadata, untrusted):\n' + json.dumps(metadata) + '\n'
        peers = material.inputs.records.get('peers') or {}
        figures = next((c.get('figures') or {} for c in peers.get('companies') or []
                        if c.get('ticker') == material.inputs.ticker), {})
        market = {k: {n: item.get(n) for n in ('value', 'as_of')} for k, item in figures.items()
                  if isinstance(item, dict) and k in ('price', 'cash', 'debt_including_leases', 'shares_outstanding',
                  'noncontrolling_interests', 'temporary_equity_claims', 'market_value', 'net_income', 'operating_income',
                  'enterprise_value', 'average_invested_capital')}
        if 'cash' in market:
            market['cash']['selected_facts'] = _cash_facts(figures['cash'])
        quotes = _quote_observations(material.inputs.records)
        if quotes:
            review_prefix += 'ANNUAL QUOTES (fiscal year end and actual close date):\n' + json.dumps(quotes) + '\n'
        review_prefix += 'MARKET SNAPSHOT (separate from DCF):\n' + json.dumps(market) + '\n'
        # Map paragraph openings to source IDs without changing the reviewed text.
        path = material.folder / 'report-ledger.json'
        if path.is_file():
            links = [[row.get('text', '')[:96], row['sources']] for row in _read(path) if row.get('sources')]
            review_prefix += 'REPORT CITATION LEDGER (opening words and source IDs):\n' + json.dumps(links[:200]) + '\n'
    earlier = record['reviews'][-1] if record.get('reviews') else None
    ledger = ('\nFindings from the previous review; verify each against this report and do not re-raise a resolved one:\n' +
              json.dumps([{k: f.get(k) for k in ('id', 'severity', 'issue')} for f in earlier.get('findings', [])])
              if earlier else '')
    instructions = ('\nChallenge the central economic claim. Does the strongest counterexample change the assumed '
                    'growth, margin, reinvestment or duration? Does the price comparison hold those inputs consistent? '
                    'Check the observation that would change the conclusion against the same metric and period. '
                    'Apply the existing materiality rules. ')
    if '<<<COMPANION MEMO>>>' in visible:
        instructions += ('Also audit the separate companion memo for factual errors and consistency. Its sales '
                         'tests use a parallel margin shift, distinct from the report ramp. Its format, length, '
                         'citations and tables are independent of report layout rules. Quote material defects in either.')
    prompt = (W.REVIEW_INSTRUCTIONS + instructions + '\n' + W.REPORT_RUBRIC + ledger + '\n' + W.REVIEW_SCHEMA +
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
        try:
            value = quality.parse_json(_json_block(raw))
            parsed = quality.parse_review(json.dumps(value), memo=visible, anchor_embellished=True,
                                          rule_severity=W.REPORT_RULE_SEVERITY, source_pattern=re.compile(r'[SD][1-9][0-9]*\Z'))
        except ValueError:
            # A paid malformed review and its failed repair must not poison
            # the next attempt. Preserve the draft, valid answers and costs.
            record['status'] = 'review_format_failed'
            for stage in (f'report_review_{iteration}', f'report_review_format_{iteration}'):
                ctx.get('invalidate', lambda name: None)(stage)
            raise ReportStageError('The report review could not be parsed twice. Resume to retry review.') from None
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
            refuted = quality.checked_dismissals(quality.parse_json(_json_block(check)), material)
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
def rerender(folder, out_dir=None, *, pdf=True, model=True, fonts=False, progress=lambda m: None):
    """Rebuild the report, the model and the PDF of a saved run from its saved inputs and draft; no model is called.

    ``out_dir`` (default: the run folder) receives the outputs: the run's valuation files, report inputs, state and,
    with ``model=False``, its saved model.xlsx and keys are copied there first when it is another folder, so a saved
    run is never changed. ``model=False`` keeps the saved workbook and stops when the run has none. A copy the run
    called final that now fails a blocking check is printed as not final. Returns
    {'checks', 'status', 'final', 'open_findings', 'outputs', 'print', 'folder', 'model'}.
    """
    source = Path(folder)
    state = _read(source / 'state.json')
    record = state.get(KEY) or {}
    if not record.get('draft'):
        raise ReportStageError(f'{source} has no saved report draft to rebuild')
    if not model and not ((source / 'model.xlsx').is_file() and (source / 'model.xlsx.keys.json').is_file()):
        raise ReportStageError(f'{source} has no saved model.xlsx and model.xlsx.keys.json to keep; rebuild the model '
                               f'(leave out --no-model)')
    target = Path(out_dir) if out_dir else source
    if target.resolve() != source.resolve():
        target.mkdir(parents=True, exist_ok=True)
        names = ['valuation.json', 'assumptions.json', 'sources.json', 'cashflows.csv', 'sensitivity.csv', 'run-identity.json']
        if not model:
            names += ['model.xlsx', 'model.xlsx.keys.json']
        for name in names:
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
    else:
        keys, values = _read(target / 'model.xlsx.keys.json'), read_workbook(target / 'model.xlsx')
    material = Material(target, state, inputs, catalog, keys, values)
    status = 'final' if record.get('final') else 'not_final' if record.get('status') else 'review'
    checks, info, printed = render(material, record['draft'], pdf=pdf, fonts=fonts, progress=progress, status=status,
                                   open_ids=record.get('open_findings') or ())
    still = sorted(dict.fromkeys(c['id'] for c in checks if c['severity'] in ('blocker', 'major')))
    if still and status == 'final':
        # The rebuilt copy (another code version, or now printed) has a blocking finding the run did not: it says so.
        checks, info, printed = render(material, record['draft'], pdf=pdf, fonts=fonts, progress=progress, status='not_final',
                                       open_ids=still, debate_second=info.get('debate_second'))
        status = 'not_final'
    return {'checks': checks, 'status': status, 'final': status == 'final', 'open_findings': still,
            'outputs': {name: (target / name).is_file() for name in OUTPUT_FILES},
            'print': (printed or {}).get('note') if printed else 'PDF not printed', 'folder': str(target),
            'model': 'kept' if not model else (state.get(KEY) or {}).get('model', {}).get('status')}


# ---------------------------------------------------------------- cost
def stage_cost(model, prompt_tokens, completion_tokens, cached_tokens=0, cache_write_tokens=0):
    """US dollars at the configured prices (PRICES); None for a model without a recorded price."""
    price = PRICES.get(model)
    if not price:
        return None
    uncached = max(0, prompt_tokens - cached_tokens - cache_write_tokens)
    return (uncached * price['input'] + cached_tokens * price['cache_read'] + cache_write_tokens * price['cache_write'] +
            completion_tokens * price['output']) / 1e6


def writer_output_tokens(words=None):
    """The writer's output from the report's own length: the prose (REPORT_WORDS, the outline's top), its evidence tables
    and DATA block, and a reasoning allowance (the memo writer's 8,000 tokens)."""
    words = words or REPORT_WORDS[1]
    return int(words * TOKENS_PER_WORD * (1 + EVIDENCE_SHARE)) + 8000


# Outputs of the other calls, in tokens: a fix or an edit call rewrites at most a few paragraphs (its quotes and
# replacements); a review lists its findings; a finding check answers each in a sentence. Each has the same reasoning
# allowance on top. Estimates, not measurements: no paid call of the report stage has run.
OTHER_OUTPUTS = {'fix': 3000, 'edits': 4000, 'review': 6000, 'finding_check': 1500}


def estimate(stages, writer='anthropic/claude-opus-5.5', reviewer='openai/gpt-6.2-sol'):
    """The report's per-run cost from prompt sizes.

    ``stages`` is [{'stage', 'prefix_bytes', 'prompt_bytes', 'completion_tokens'?}]. A stage without
    ``completion_tokens`` is priced at its expected output: the writer's from the report's own length
    (``writer_output_tokens``), the others from OTHER_OUTPUTS. The writer's prefix (dossier, exhibits, cases,
    valuation) is written to the cache by the writer call and read by the fix and edit calls; the reviewer's prefix
    is written by its first review and read after.
    """
    rows, written = [], set()
    for stage in stages:
        name = stage['stage']
        model = reviewer if 'review' in name or 'finding_check' in name else writer
        prefix = stage.get('prefix_bytes', 0) / BYTES_PER_TOKEN
        body = stage.get('prompt_bytes', 0) / BYTES_PER_TOKEN
        key = (model, stage.get('prefix_key'))
        read = key in written and prefix
        written.add(key)
        completion = stage.get('completion_tokens')
        if completion is None:
            kind = 'finding_check' if 'finding_check' in name else 'review' if 'review' in name else \
                'edits' if 'edits' in name else 'fix' if 'fix' in name else 'writer'
            completion = writer_output_tokens() if kind == 'writer' else OTHER_OUTPUTS[kind] + 8000
        cost = stage_cost(model, int(prefix + body), int(completion),
                          cached_tokens=int(prefix) if read else 0, cache_write_tokens=0 if read else int(prefix))
        rows.append(dict(stage, model=model, completion_tokens=int(completion), usd=round(cost, 4) if cost is not None else None))
    return {'stages': rows, 'total_usd': round(sum(r['usd'] or 0 for r in rows), 2)}


def estimate_run(prompt_bytes, max_revisions, writer=None, reviewer=None):
    """The run's expected cost from the writer's measured prompt and the report's own length: the first pass (writer,
    fix, review, finding check) and each further round (edits, fix, review, check)."""
    writer = writer or 'anthropic/claude-opus-5.5'
    reviewer = reviewer or 'openai/gpt-6.2-sol'
    prefix, prompt = int(prompt_bytes.get('prefix', 0)), int(prompt_bytes.get('writer', 0))
    body = int(REPORT_WORDS[1] * 6.2 * (1 + EVIDENCE_SHARE))          # the draft's own bytes, sent back in later calls
    stages = [{'stage': 'report_draft', 'prefix_bytes': prefix, 'prompt_bytes': prompt, 'prefix_key': 'w'},
              {'stage': 'report_fix_0', 'prefix_bytes': prefix, 'prompt_bytes': 20000 + body, 'prefix_key': 'w'},
              {'stage': 'report_review_0', 'prefix_bytes': prefix, 'prompt_bytes': 30000 + body * 2, 'prefix_key': 'r'},
              {'stage': 'report_finding_check_0', 'prefix_bytes': prefix, 'prompt_bytes': 10000 + body * 2, 'prefix_key': 'r'}]
    first = estimate(stages, writer, reviewer)
    tok = lambda n: int(n / BYTES_PER_TOKEN)
    p = tok(prefix)
    each = sum(stage_cost(model, p + tok(extra), out + 8000, cached_tokens=p) or 0.0 for model, extra, out in (
        (writer, 20000 + body, OTHER_OUTPUTS['edits']), (writer, 20000 + body, OTHER_OUTPUTS['fix']),
        (reviewer, 30000 + body * 2, OTHER_OUTPUTS['review']), (reviewer, 10000 + body * 2, OTHER_OUTPUTS['finding_check'])))
    rounds = [round(each, 2)] * max_revisions
    return {'basis': 'the writer\'s measured prompt, and outputs from the report\'s own length (4,800 to 6,200 words of '
                     'prose, its evidence tables and a reasoning allowance); no paid call of the report stage has run, so '
                     'these are estimates', 'writer_output_tokens': writer_output_tokens(),
            'first_pass_usd': first['total_usd'], 'each_round_usd': rounds[0] if rounds else 0.0,
            'with_all_rounds_usd': round(first['total_usd'] + sum(rounds), 2), 'stages': first['stages']}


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
           'workbook_extras', 'build_model', 'read_workbook', 'tiles', 'market_line', 'financial_appendix', 'source_list',
           'render', 'run', 'rerender', 'estimate', 'estimate_run', 'stage_cost', 'PRICES', 'OUTPUT_FILES', 'ReportStageError']
