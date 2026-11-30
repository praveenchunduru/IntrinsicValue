#!/usr/bin/env python3
"""Prefetch and verify an offline SEC/Yahoo cache for IntrinsicValue data reviews.

Usage:
  python tools/prefetch_sec.py --cache ROOT --tickers T1,T2,... [--peers T:P1+P2,...] [--tenks 3] [--verify-only]

For each ticker, populates ROOT so that the following run fully offline:
  1. investmentideas.dossier.collect_dossier(ticker, cache_dir=ROOT/dossier/<T>, offline=True)
  2. investmentideas.history.collect_history(cik, cache_dir=ROOT/history/<T>, years=16, offline=True)
  3. investmentideas.peers.collect_peers(..., cache_dir=ROOT/peers/<T>) when --peers names peers
  4. Hand-check pages: FilingSummary.xml, every statement/disclosure R*.htm page, and index.json
     under ROOT/rpages/<T>/<accession>/ for the latest --tenks 10-K filings.

All network requests go strictly sequentially through the package's own fetchers
(investmentideas.sec_http, investmentideas.core.request_json, investmentideas.history.fetch_sec,
and the collectors' defaults), which supply the SEC contact and enforce sec.gov pacing.
This tool never reads, prints, logs, or saves any SEC contact email or API key.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from investmentideas import core, dossier, history, peers, sec_directory, sec_http  # noqa: E402

SCHEMA = 'intrinsicvalue.prefetch/1'
HISTORY_YEARS = 16
DEFAULT_TENKS = 3
SEC_ARCHIVES = 'https://www.sec.gov/Archives/edgar/data'
TENK_FORMS = frozenset({'10-K', '10-KT'})
_RPAGE_FILE = re.compile(r'^[Rr]\d+\.[Hh][Tt][Mm][Ll]?$')
_LONGNAME_CATEGORY = re.compile(r'\s-\s(Statement|Statements|Disclosure|Disclosures|Document|Schedule)\s-\s', re.I)
_SELECTED_CATEGORIES = frozenset({'statement', 'statements', 'disclosure', 'disclosures', 'note', 'notes'})
_SEC_JSON_PREFIX = re.compile(r'^https://(?:data|www)\.sec\.gov/')
_EMAIL_RE = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63}")
_COMMIT_RE = re.compile(r'^[0-9a-f]{40,64}$')
_OFFLINE_CACHE_MAX_AGE_HOURS = 24 * 365 * 100


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _redact_emails(text: str) -> str:
    return _EMAIL_RE.sub('[redacted]', str(text))


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.part')
    temporary.write_bytes(data)
    os.replace(temporary, path)


def _atomic_write_json(path: Path, payload: object) -> None:
    encoded = (json.dumps(payload, indent=2, sort_keys=True) + '\n').encode('utf-8')
    _atomic_write_bytes(path, encoded)


def _read_git_commit_from_files(repo_root: Path) -> str | None:
    git_entry = repo_root / '.git'
    git_dir: Path | None = None
    if git_entry.is_dir():
        git_dir = git_entry
    elif git_entry.is_file():
        try:
            line = git_entry.read_text(encoding='utf-8').strip()
        except OSError:
            return None
        if line.startswith('gitdir:'):
            raw = line.split(':', 1)[1].strip()
            candidate = Path(raw)
            git_dir = candidate if candidate.is_absolute() else (repo_root / candidate).resolve()
    if git_dir is None or not git_dir.is_dir():
        return None
    head_path = git_dir / 'HEAD'
    try:
        head = head_path.read_text(encoding='utf-8').strip()
    except OSError:
        return None
    if _COMMIT_RE.fullmatch(head):
        return head
    if not head.startswith('ref:'):
        return None
    ref_name = head.split(':', 1)[1].strip()
    # Worktrees share refs/packed-refs in commondir when present.
    search_dirs = [git_dir]
    common_path = git_dir / 'commondir'
    if common_path.is_file():
        try:
            common_raw = common_path.read_text(encoding='utf-8').strip()
            common_dir = Path(common_raw)
            if not common_dir.is_absolute():
                common_dir = (git_dir / common_dir).resolve()
            search_dirs.append(common_dir)
        except OSError:
            pass
    for base in search_dirs:
        ref_file = base / ref_name
        if ref_file.is_file():
            try:
                sha = ref_file.read_text(encoding='utf-8').strip()
                if _COMMIT_RE.fullmatch(sha):
                    return sha
            except OSError:
                pass
        packed = base / 'packed-refs'
        if packed.is_file():
            try:
                for line in packed.read_text(encoding='utf-8').splitlines():
                    if not line or line.startswith(('#', '^')):
                        continue
                    parts = line.split(' ', 1)
                    if len(parts) == 2 and parts[1].strip() == ref_name and _COMMIT_RE.fullmatch(parts[0].strip()):
                        return parts[0].strip()
            except OSError:
                pass
    return None


def git_commit(repo_root: Path = REPO) -> str | None:
    """Return the repository HEAD commit hash without reading process environment variables."""
    minimal_env = {
        'GIT_CONFIG_GLOBAL': os.devnull,
        'GIT_CONFIG_NOSYSTEM': '1',
        'PATH': '/usr/bin:/bin:/opt/homebrew/bin:/usr/local/bin',
    }
    try:
        proc = subprocess.run(
            ['git', '-C', str(repo_root), 'rev-parse', 'HEAD'],
            capture_output=True,
            text=True,
            timeout=5,
            env=minimal_env,
            check=False,
        )
        candidate = (proc.stdout or '').strip()
        if proc.returncode == 0 and _COMMIT_RE.fullmatch(candidate):
            return candidate
    except (OSError, subprocess.SubprocessError):
        pass
    return _read_git_commit_from_files(repo_root)


def parse_tickers(raw: str) -> list[str]:
    """Parse a comma-separated list of tickers, normalized and deduplicated."""
    if not raw or not raw.strip():
        raise ValueError('--tickers must name at least one ticker')
    tickers: list[str] = []
    seen: set[str] = set()
    for part in raw.split(','):
        token = part.strip()
        if not token:
            continue
        sym = core.symbol(token)
        if sym not in seen:
            seen.add(sym)
            tickers.append(sym)
    if not tickers:
        raise ValueError('--tickers must name at least one ticker')
    return tickers


def parse_peers(raw_items: list[str] | str | None) -> dict[str, list[str]]:
    """Parse --peers specifications of the form 'T:P1+P2,T2:P3+P4'."""
    if not raw_items:
        return {}
    items = [raw_items] if isinstance(raw_items, str) else list(raw_items)
    mapping: dict[str, list[str]] = {}
    for entry in items:
        for group in str(entry).split(','):
            group = group.strip()
            if not group:
                continue
            if ':' not in group:
                raise ValueError(f'Malformed --peers entry (expected TICKER:P1+P2): {group!r}')
            subject_raw, peers_raw = group.split(':', 1)
            subject = core.symbol(subject_raw)
            peer_list = mapping.setdefault(subject, [])
            for raw_peer in peers_raw.split('+'):
                token = raw_peer.strip()
                if not token:
                    continue
                peer_sym = core.symbol(token)
                if peer_sym != subject and peer_sym not in peer_list:
                    peer_list.append(peer_sym)
            if not peer_list:
                raise ValueError(f'--peers entry for {subject} names no peers')
    return mapping


def parse_valuation_date(value: str | None) -> str:
    """Validate YYYY-MM-DD valuation date (default: today UTC)."""
    today = datetime.now(timezone.utc).date()
    if value is None:
        return today.isoformat()
    text = str(value).strip()
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', text):
        raise ValueError('valuation_date must be YYYY-MM-DD')
    parsed = date.fromisoformat(text)
    if parsed > today:
        raise ValueError('valuation_date cannot be in the future')
    return parsed.isoformat()


def lookup_bundled_cik(ticker: str) -> int | None:
    """Look up a ticker's CIK in the package's bundled SEC issuer directory."""
    want = core.symbol(ticker).replace('-', '.')
    directory = sec_directory._read_snapshot()['directory']
    for row in directory.values():
        if str(row.get('ticker', '')).replace('-', '.').upper() == want:
            return int(row['cik_str'])
    return None


def resolve_cik(ticker: str, dossier_result: dict | None = None, manifest: dict | None = None) -> int | None:
    """Resolve CIK from dossier output, else bundled SEC directory, else saved manifest."""
    if isinstance(dossier_result, dict) and dossier_result.get('cik'):
        try:
            return int(dossier_result['cik'])
        except (TypeError, ValueError):
            pass
    bundled = lookup_bundled_cik(ticker)
    if bundled is not None:
        return bundled
    if isinstance(manifest, dict):
        ciks = manifest.get('ciks')
        if isinstance(ciks, dict) and ciks.get(ticker):
            try:
                return int(ciks[ticker])
            except (TypeError, ValueError):
                pass
        entry = (manifest.get('entries') or {}).get(ticker)
        if isinstance(entry, dict) and entry.get('cik'):
            try:
                return int(entry['cik'])
            except (TypeError, ValueError):
                pass
    return None


def _url_label(url: str) -> str:
    """Short human-readable identifier for a missing cached URL (never contains credentials)."""
    parsed = urlsplit(str(url))
    path = parsed.path.rstrip('/')
    tail = path.rsplit('/', 1)[-1] if path else parsed.hostname or 'resource'
    if parsed.hostname and 'yahoo.com' in parsed.hostname:
        if '/chart/' in path:
            return f'yahoo/{tail} (chart)'
        if '/timeseries/' in path:
            return f'yahoo/{tail} (timeseries)'
        return f'yahoo/{tail}'
    if '/companyfacts/' in path:
        return f'companyfacts/{tail}'
    if '/submissions/' in path:
        return f'submissions/{tail}'
    if '/Archives/edgar/data/' in path:
        parts = [seg for seg in path.split('/') if seg]
        if len(parts) >= 2:
            return f'{parts[-2]}/{parts[-1]}'
    return tail


class PeersJSONCache:
    """Caches Yahoo JSON responses under ROOT/peers/<T>/yahoo/ and enforces offline reads.

    SEC JSON responses are cached by investmentideas.peers._SECCache directly under
    ROOT/peers/<T>/. Yahoo responses bypass _SECCache, so this wrapper records them
    during prefetch via investmentideas.core.request_json and serves them during
    offline verification.
    """

    def __init__(self, cache_dir: Path, *, fetch_json=None, offline: bool = False,
                 allow_directory_fallback: bool = False):
        self.cache_dir = Path(cache_dir)
        self.yahoo_dir = self.cache_dir / 'yahoo'
        self.index_path = self.yahoo_dir / 'index.json'
        self.offline = bool(offline)
        self.allow_directory_fallback = bool(allow_directory_fallback)
        self._fetch_json = fetch_json if fetch_json is not None else core.request_json
        self.missing: list[str] = []
        self.yahoo_files: list[str] = []
        self._index: dict[str, dict[str, str]] = self._load_index()

    def _load_index(self) -> dict[str, dict[str, str]]:
        try:
            data = json.loads(self.index_path.read_text(encoding='utf-8'))
            if isinstance(data, dict) and isinstance(data.get('urls'), dict):
                return data['urls']
        except (OSError, ValueError):
            pass
        return {}

    def _save_index(self) -> None:
        _atomic_write_json(self.index_path, {'urls': self._index})

    def _yahoo_path(self, url: str) -> Path:
        digest = hashlib.sha256(url.encode('utf-8')).hexdigest()[:32]
        return self.yahoo_dir / f'{digest}.json'

    def _record_missing(self, label: str) -> None:
        if label not in self.missing:
            self.missing.append(label)

    def __call__(self, url: str):
        url = str(url)
        if _SEC_JSON_PREFIX.match(url):
            if self.offline:
                # peers._SECCache checks disk before calling fetch_json; reaching here means a cache miss.
                if not (self.allow_directory_fallback and url == sec_directory.DIRECTORY_URL):
                    self._record_missing(f'peers/{self.cache_dir.name}/{_url_label(url)}')
                raise RuntimeError('not in peers SEC cache (offline run)')
            return self._fetch_json(url)

        path = self._yahoo_path(url)
        if path.is_file():
            try:
                saved = json.loads(path.read_text(encoding='utf-8'))
                if isinstance(saved, dict):
                    if 'body' in saved:
                        return saved['body']
                    if saved.get('status') == 'unavailable':
                        raise RuntimeError('Yahoo secondary endpoint unavailable (recorded in cache)')
            except RuntimeError:
                raise
            except (OSError, ValueError):
                if self.offline:
                    self._record_missing(f'peers/{self.cache_dir.name}/{_url_label(url)} (corrupt cache)')
                    raise RuntimeError('corrupt peers yahoo cache (offline run)') from None
        if self.offline:
            self._record_missing(f'peers/{self.cache_dir.name}/{_url_label(url)}')
            raise RuntimeError('not in peers yahoo cache (offline run)')

        try:
            body = self._fetch_json(url)
        except (RuntimeError, OSError, ValueError):
            if '/timeseries/' in urlsplit(url).path:
                _atomic_write_json(path, {'url': url, 'status': 'unavailable'})
                rel = path.relative_to(self.cache_dir).as_posix()
                self._index[url] = {'file': rel, 'label': _url_label(url), 'status': 'unavailable'}
                self._save_index()
            raise
        _atomic_write_json(path, {'url': url, 'body': body})
        rel = path.relative_to(self.cache_dir).as_posix()
        self._index[url] = {'file': rel, 'label': _url_label(url)}
        self._save_index()
        if rel not in self.yahoo_files:
            self.yahoo_files.append(rel)
        return body


def collect_peers_offline(ticker: str, peer_list: list[str], cache_dir: Path, *,
                          valuation_date: str | None = None, now: float | None = None,
                          balance_sheet: str | None = None) -> tuple[dict, list[str]]:
    """Run investmentideas.peers.collect_peers fully offline against a prefetched cache."""
    cache_dir = Path(cache_dir)
    params: dict = {}
    params_path = cache_dir / 'params.json'
    if params_path.is_file():
        try:
            loaded = json.loads(params_path.read_text(encoding='utf-8'))
            if isinstance(loaded, dict):
                params = loaded
        except (OSError, ValueError):
            pass
    vdate = valuation_date or params.get('valuation_date') or datetime.now(timezone.utc).date().isoformat()
    effective_now = now if now is not None else params.get('now')
    basis = balance_sheet or params.get('balance_sheet') or 'latest'
    allow_dir_fallback = bool(params.get('directory_snapshot_used', False))

    offline_json = PeersJSONCache(cache_dir, offline=True, allow_directory_fallback=allow_dir_fallback)
    missing_docs: list[str] = []

    def offline_document(url: str) -> bytes:
        label = f'peers/{cache_dir.name}/sec-documents/{_url_label(url)}'
        if label not in missing_docs:
            missing_docs.append(label)
        raise history.HistoryUnavailable('not in peers document cache (offline run)')

    result = peers.collect_peers(
        ticker,
        list(peer_list),
        valuation_date=vdate,
        now=effective_now,
        balance_sheet=basis,
        cache_dir=cache_dir,
        cache_max_age_hours=_OFFLINE_CACHE_MAX_AGE_HOURS,
        fetch_json=offline_json,
        fetch_document=offline_document,
        statements=True,
    )
    missing = list(offline_json.missing)
    for item in missing_docs:
        if item not in missing:
            missing.append(item)
    return result, missing


def parse_filing_summary(xml_bytes: bytes) -> list[dict[str, str]]:
    """Parse FilingSummary.xml and return every statement or disclosure R*.htm page."""
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as error:
        raise ValueError(f'Invalid FilingSummary.xml: {error}') from None

    pages: list[dict[str, str]] = []
    seen_files: set[str] = set()
    for elem in root.iter():
        tag = elem.tag.rsplit('}', 1)[-1]
        if tag != 'Report':
            continue
        fields: dict[str, str] = {}
        for child in elem:
            child_tag = child.tag.rsplit('}', 1)[-1]
            if child.text is not None:
                fields[child_tag] = ' '.join(child.text.split())
        html_file = fields.get('HtmlFileName', '').strip()
        if not html_file or not _RPAGE_FILE.fullmatch(html_file):
            continue
        short_name = fields.get('ShortName', '').strip()
        long_name = fields.get('LongName', '').strip()
        menu_category = fields.get('MenuCategory', '').strip()
        report_type = fields.get('ReportType', '').strip()

        if menu_category:
            category = menu_category
            selected = menu_category.lower() in _SELECTED_CATEGORIES
        else:
            match = _LONGNAME_CATEGORY.search(long_name)
            if match:
                category = match.group(1)
                selected = category.lower() in _SELECTED_CATEGORIES
            else:
                category = report_type
                selected = category.lower() in _SELECTED_CATEGORIES

        if not selected:
            continue
        key = html_file.lower()
        if key in seen_files:
            continue
        seen_files.add(key)
        entry = {
            'file': html_file,
            'short_name': short_name,
            'category': category,
        }
        if long_name:
            entry['long_name'] = long_name
        pages.append(entry)
    return pages


def _load_submissions_json(cik: int, history_cache_dir: Path, *, fetch=None, offline: bool = False,
                           dossier_cache_dir: Path | None = None) -> tuple[dict | None, history._Retriever | None]:
    cik = history._cik(cik)
    url = f'{history.SUBMISSIONS}/CIK{cik:010d}.json'
    retriever = history._Retriever(history_cache_dir, fetch=fetch, offline=offline)
    try:
        data = retriever.json(url, mutable=True)
        if isinstance(data, dict):
            return data, retriever
    except (history.HistoryUnavailable, OSError, ValueError):
        pass
    if dossier_cache_dir is not None and dossier_cache_dir.is_dir():
        try:
            dcache = dossier.DocumentCache(dossier_cache_dir, offline=True)
            data = dcache.fetch_json(url)
            if isinstance(data, dict):
                return data, retriever
        except (dossier.DossierFetchError, OSError, ValueError):
            pass
    return None, None


def latest_tenks(cik: int, history_cache_dir: Path, count: int, *, fetch=None, offline: bool = False,
                 dossier_cache_dir: Path | None = None) -> list[dict]:
    """Return up to ``count`` latest 10-K/10-KT filings for ``cik`` (newest first)."""
    if count <= 0:
        return []
    submissions, retriever = _load_submissions_json(
        cik, history_cache_dir, fetch=fetch, offline=offline, dossier_cache_dir=dossier_cache_dir
    )
    if not isinstance(submissions, dict):
        return []
    filings = submissions.get('filings') or {}
    rows = [row for row in history._submission_rows(filings.get('recent') or {}) if row['form'] in TENK_FORMS]
    seen_acc = {row['accession'] for row in rows}
    if len(rows) < count and retriever is not None:
        for page in filings.get('files') or []:
            if len(rows) >= count:
                break
            name = page.get('name') if isinstance(page, dict) else None
            if not isinstance(name, str) or not re.fullmatch(r'CIK\d{10}-submissions-\d{3}\.json', name):
                continue
            try:
                page_data = retriever.json(f'{history.SUBMISSIONS}/{name}', mutable=True)
            except (history.HistoryUnavailable, OSError, ValueError):
                continue
            for row in history._submission_rows(page_data):
                if row['form'] in TENK_FORMS and row['accession'] not in seen_acc:
                    seen_acc.add(row['accession'])
                    rows.append(row)
    rows.sort(key=lambda row: (row['filed'], row['accession']), reverse=True)
    return rows[:count]


def fetch_rpages_for_filing(ticker: str, cik: int, filing: dict, rpages_root: Path, *,
                            fetch_sec=None) -> dict:
    """Download FilingSummary.xml and statement/disclosure R*.htm pages for one 10-K filing."""
    fetcher = fetch_sec if fetch_sec is not None else history.fetch_sec
    accession = filing['accession']
    compact = accession.replace('-', '')
    base_url = f'{SEC_ARCHIVES}/{int(cik)}/{compact}/'
    target_dir = Path(rpages_root) / ticker / accession
    summary_path = target_dir / 'FilingSummary.xml'

    if summary_path.is_file():
        summary_bytes = summary_path.read_bytes()
    else:
        summary_bytes = fetcher(base_url + 'FilingSummary.xml')
        if not isinstance(summary_bytes, (bytes, bytearray)):
            raise history.HistoryUnavailable('FilingSummary.xml fetcher did not return bytes')
        summary_bytes = bytes(summary_bytes)
        _atomic_write_bytes(summary_path, summary_bytes)

    pages = parse_filing_summary(summary_bytes)
    for page in pages:
        page_path = target_dir / page['file']
        if not page_path.is_file() or page_path.stat().st_size == 0:
            raw = fetcher(base_url + page['file'])
            if not isinstance(raw, (bytes, bytearray)):
                raise history.HistoryUnavailable(f"{page['file']} fetcher did not return bytes")
            _atomic_write_bytes(page_path, bytes(raw))

    index_payload = {
        'ticker': ticker,
        'cik': int(cik),
        'accession': accession,
        'form': filing['form'],
        'filed': filing['filed'],
        'report_date': filing.get('report_date'),
        'filing_summary': 'FilingSummary.xml',
        'pages': pages,
    }
    index_path = target_dir / 'index.json'
    _atomic_write_json(index_path, index_payload)

    return {
        'accession': accession,
        'form': filing['form'],
        'filed': filing['filed'],
        'report_date': filing.get('report_date'),
        'filing_summary': f'rpages/{ticker}/{accession}/FilingSummary.xml',
        'index': f'rpages/{ticker}/{accession}/index.json',
        'pages': [page['file'] for page in pages],
    }


def _list_cached_files(folder: Path) -> list[str]:
    if not folder.is_dir():
        return []
    found: list[str] = []
    for path in sorted(folder.rglob('*')):
        if not path.is_file():
            continue
        if path.name.endswith(('.part', '.tmp', '.404')):
            continue
        found.append(path.relative_to(folder).as_posix())
    return found


def _load_manifest(root: Path) -> dict | None:
    path = Path(root) / 'manifest.json'
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _summarize_dossier_docs(dossier_result: dict) -> list[dict]:
    docs = []
    for doc in dossier_result.get('documents') or []:
        docs.append({
            'role': doc.get('role'),
            'form': doc.get('form'),
            'accession': doc.get('accession'),
            'filing_date': doc.get('filing_date'),
            'period': doc.get('period'),
            'url': doc.get('url'),
        })
    return docs


def _summarize_history_filings(history_result: dict) -> list[dict]:
    filings = []
    for face in history_result.get('face_statements') or []:
        filings.append({
            'accession': face.get('accession'),
            'form': face.get('form'),
            'filed': face.get('filed'),
            'status': face.get('status'),
        })
    return filings


def _adapt_fetch_for_dossier(fetch_sec):
    if fetch_sec is None:
        return None

    def wrapped(url: str) -> bytes:
        try:
            return fetch_sec(url)
        except history.HistoryUnavailable as error:
            if '404' in str(error):
                raise dossier.DocumentNotFound(str(error)) from None
            raise dossier.DossierFetchError(str(error)) from None

    return wrapped


def _adapt_fetch_for_history(fetch_sec):
    if fetch_sec is None:
        return None

    def wrapped(url: str) -> bytes:
        try:
            return fetch_sec(url)
        except dossier.DocumentNotFound as error:
            raise history.HistoryUnavailable(f'SEC HTTP 404 ({error})') from None
        except dossier.DossierFetchError as error:
            raise history.HistoryUnavailable(str(error)) from None

    return wrapped


def prefetch_cache(cache_root: Path | str, tickers: list[str], *, peers_map: dict[str, list[str]] | None = None,
                   tenks: int = DEFAULT_TENKS, valuation_date: str | None = None, now: float | None = None,
                   fetch_sec=None, fetch_json=None, log_stream=None) -> dict:
    """Populate ``cache_root`` sequentially for ``tickers`` and write ``ROOT/manifest.json``."""
    root = Path(cache_root)
    root.mkdir(parents=True, exist_ok=True)
    peers_map = peers_map or {}
    unknown_subjects = [subj for subj in peers_map if subj not in tickers]
    if unknown_subjects:
        raise ValueError(f'--peers names ticker(s) not in --tickers: {", ".join(unknown_subjects)}')
    vdate = parse_valuation_date(valuation_date)
    effective_now = float(time.time() if now is None else now)
    commit = git_commit()
    dossier_fetch = _adapt_fetch_for_dossier(fetch_sec)
    history_fetch = _adapt_fetch_for_history(fetch_sec)

    existing = _load_manifest(root) or {}
    manifest: dict = {
        'schema': SCHEMA,
        'generated_at': _utcnow_iso(),
        'valuation_date': vdate,
        'now': effective_now,
        'tenks': int(tenks),
        'git_commit': commit,
        'tickers': list(existing.get('tickers') or []),
        'ciks': dict(existing.get('ciks') or {}),
        'peers': dict(existing.get('peers') or {}),
        'entries': dict(existing.get('entries') or {}),
    }

    for ticker in tickers:
        if ticker not in manifest['tickers']:
            manifest['tickers'].append(ticker)
        peer_list = list(peers_map.get(ticker) or [])
        if peer_list:
            manifest['peers'][ticker] = peer_list

        dossier_dir = root / 'dossier' / ticker
        history_dir = root / 'history' / ticker
        peers_dir = root / 'peers' / ticker
        rpages_root = root / 'rpages'

        # 1. Dossier (uses dossier's default sec_http fetcher when fetch_sec is None)
        dossier_res = dossier.collect_dossier(ticker, cache_dir=dossier_dir, peers=tuple(peer_list), fetch=dossier_fetch)
        cik = resolve_cik(ticker, dossier_result=dossier_res)
        if cik is None:
            raise LookupError(f'Could not resolve CIK for {ticker}')
        manifest['ciks'][ticker] = cik

        # 2. History (16 fiscal years; uses history.fetch_sec -> sec_http when fetch_sec is None)
        history_res = history.collect_history(cik, cache_dir=history_dir, years=HISTORY_YEARS, fetch=history_fetch)

        # 3. Peers (when --peers names peers for this ticker; SEC via _SECCache + sec-documents, Yahoo via PeersJSONCache)
        peers_entry = None
        if peer_list:
            peers_json_cache = PeersJSONCache(peers_dir, fetch_json=fetch_json, offline=False)
            peers_res = peers.collect_peers(
                ticker,
                peer_list,
                valuation_date=vdate,
                now=effective_now,
                balance_sheet='latest',
                cache_dir=peers_dir,
                fetch_json=peers_json_cache,
                fetch_document=history_fetch,
                statements=True,
            )
            snapshot_used = any('bundled snapshot' in str(gap) for gap in (peers_res.get('gaps') or []))
            params_payload = {
                'subject': ticker,
                'peers': peer_list,
                'valuation_date': vdate,
                'now': effective_now,
                'balance_sheet': 'latest',
                'years': peers.YEARS,
                'directory_snapshot_used': snapshot_used,
            }
            _atomic_write_json(peers_dir / 'params.json', params_payload)
            peers_entry = {
                'cache_dir': f'peers/{ticker}',
                'valuation_date': vdate,
                'now': effective_now,
                'peers': peer_list,
                'yahoo_files': sorted(peers_json_cache.yahoo_files),
            }

        # 4. R-pages for hand checks of latest --tenks 10-K filings
        rpages_filings: list[dict] = []
        if tenks > 0:
            tenk_rows = latest_tenks(cik, history_dir, tenks, fetch=history_fetch, offline=False,
                                     dossier_cache_dir=dossier_dir)
            for filing in tenk_rows:
                rpages_filings.append(
                    fetch_rpages_for_filing(ticker, cik, filing, rpages_root, fetch_sec=history_fetch)
                )

        fetched_at = _utcnow_iso()
        entry = {
            'ticker': ticker,
            'cik': cik,
            'issuer': dossier_res.get('issuer') or history_res.get('entity'),
            'fetched_at': fetched_at,
            'peers': peer_list,
            'valuation_date': vdate,
            'dossier': {
                'cache_dir': f'dossier/{ticker}',
                'documents': _summarize_dossier_docs(dossier_res),
            },
            'history': {
                'cache_dir': f'history/{ticker}',
                'years': HISTORY_YEARS,
                'filings': _summarize_history_filings(history_res),
                'cached_files': _list_cached_files(history_dir),
            },
            'rpages': {
                'cache_dir': f'rpages/{ticker}',
                'filings': rpages_filings,
            },
        }
        if peers_entry is not None:
            entry['peers_data'] = peers_entry
        manifest['entries'][ticker] = entry
        manifest['generated_at'] = fetched_at
        _atomic_write_json(root / 'manifest.json', manifest)

        if log_stream is not None:
            rpage_count = sum(len(item['pages']) for item in rpages_filings)
            summary_line = (
                f'{ticker}: prefetched cik={cik} dossier_docs={len(entry["dossier"]["documents"])} '
                f'history_files={len(entry["history"]["cached_files"])} '
                f'rpages={rpage_count} ({len(rpages_filings)} 10-K)'
            )
            if peer_list:
                summary_line += f' peers={"+".join(peer_list)}'
            print(_redact_emails(summary_line), file=log_stream)

    return manifest


def _is_offline_cache_miss(reason: str) -> bool:
    text = str(reason or '').lower()
    return (
        'not in the dossier cache' in text
        or 'not in the history cache' in text
        or 'network access is off' in text
        or 'manifest is damaged' in text
        or 'failed its sha-256 check' in text
    )


def verify_ticker(cache_root: Path, ticker: str, *, peer_list: list[str] | None = None,
                  tenks: int = DEFAULT_TENKS, valuation_date: str | None = None,
                  manifest: dict | None = None) -> list[str]:
    """Verify one ticker offline against ``cache_root``; return list of exact missing items."""
    root = Path(cache_root)
    missing: list[str] = []

    def add_missing(item: str) -> None:
        clean = _redact_emails(item)
        if clean not in missing:
            missing.append(clean)

    manifest_entry = ((manifest or {}).get('entries') or {}).get(ticker)
    effective_peers = list(peer_list) if peer_list is not None else list((manifest_entry or {}).get('peers') or [])

    # 1. Verify dossier offline
    dossier_dir = root / 'dossier' / ticker
    dossier_res = None
    if not (dossier_dir / 'manifest.json').is_file():
        add_missing(f'dossier/{ticker}/manifest.json')
    else:
        try:
            dossier_res = dossier.collect_dossier(
                ticker, cache_dir=dossier_dir, peers=tuple(effective_peers), offline=True
            )
        except Exception as error:  # noqa: BLE001
            add_missing(f'dossier/{ticker} ({type(error).__name__}: {error})')
        else:
            for problem in dossier_res.get('cache_problems') or []:
                rel = problem.get('file') or _url_label(problem.get('url', ''))
                detail = problem.get('problem') or 'missing'
                if detail == 'is missing':
                    add_missing(f'dossier/{ticker}/{rel}')
                else:
                    add_missing(f'dossier/{ticker}/{rel} ({detail})')
            for gap in dossier_res.get('gaps') or []:
                if _is_offline_cache_miss(gap.get('reason', '')):
                    if not (dossier_res.get('cache_problems') or []):
                        role = gap.get('role') or 'document'
                        who = gap.get('ticker') or ticker
                        add_missing(f'dossier/{ticker} ({who} {role})')

    cik = resolve_cik(ticker, dossier_result=dossier_res, manifest=manifest)
    if cik is None:
        add_missing(f'cik for {ticker}')
        return missing

    # 2. Verify history offline (years=16)
    history_dir = root / 'history' / ticker
    if not history_dir.is_dir():
        add_missing(f'history/{ticker}')
    else:
        recorded_files = ((manifest_entry or {}).get('history') or {}).get('cached_files') or []
        recorded_missing = False
        for rel in recorded_files:
            candidate = history_dir / rel
            if not candidate.is_file():
                add_missing(f'history/{ticker}/{rel}')
                recorded_missing = True
        try:
            hist_res = history.collect_history(cik, cache_dir=history_dir, years=HISTORY_YEARS, offline=True)
        except history.HistoryUnavailable as error:
            cf_rel = f'data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json'
            if not (history_dir / cf_rel).is_file():
                add_missing(f'history/{ticker}/{cf_rel}')
            elif not recorded_missing:
                add_missing(f'history/{ticker} ({error})')
        except Exception as error:  # noqa: BLE001
            add_missing(f'history/{ticker} ({type(error).__name__}: {error})')
        else:
            for gap in hist_res.get('gaps') or []:
                reason = gap.get('reason', '')
                if _is_offline_cache_miss(reason):
                    sub_rel = f'data.sec.gov/submissions/CIK{cik:010d}.json'
                    if not (history_dir / sub_rel).is_file():
                        add_missing(f'history/{ticker}/{sub_rel}')
                    elif not recorded_missing:
                        add_missing(f'history/{ticker} ({reason})')
            for face in hist_res.get('face_statements') or []:
                if face.get('status') == 'unavailable' and _is_offline_cache_miss(face.get('reason', '')):
                    if not recorded_missing:
                        acc = face.get('accession') or 'unknown'
                        add_missing(f'history/{ticker}/{acc}')
            segments = hist_res.get('segments') or {}
            if isinstance(segments, dict):
                for gap in segments.get('gaps') or []:
                    reason = gap.get('reason', '') if isinstance(gap, dict) else str(gap)
                    if _is_offline_cache_miss(reason) and not recorded_missing:
                        acc = gap.get('accession') if isinstance(gap, dict) else None
                        add_missing(f'history/{ticker}/{acc or reason}')

    # 3. Verify peers offline (when peers are named or recorded)
    if effective_peers:
        peers_dir = root / 'peers' / ticker
        if not peers_dir.is_dir():
            add_missing(f'peers/{ticker}')
        else:
            peers_meta = (manifest_entry or {}).get('peers_data') or {}
            vdate = valuation_date or peers_meta.get('valuation_date') or (manifest or {}).get('valuation_date')
            recorded_now = peers_meta.get('now') if peers_meta.get('now') is not None else (manifest or {}).get('now')
            try:
                _, peer_missing = collect_peers_offline(
                    ticker, effective_peers, peers_dir, valuation_date=vdate, now=recorded_now
                )
            except Exception as error:  # noqa: BLE001
                add_missing(f'peers/{ticker} ({type(error).__name__}: {error})')
            else:
                for item in peer_missing:
                    add_missing(item)

    # 4. Verify R-pages for latest --tenks 10-K filings
    if tenks > 0:
        expected_accessions = [
            row['accession']
            for row in latest_tenks(cik, history_dir, tenks, offline=True, dossier_cache_dir=dossier_dir)
        ]
        if not expected_accessions:
            for item in ((manifest_entry or {}).get('rpages') or {}).get('filings') or []:
                acc = item.get('accession')
                if acc and acc not in expected_accessions:
                    expected_accessions.append(acc)
            expected_accessions = expected_accessions[:tenks]

        if not expected_accessions:
            add_missing(f'rpages/{ticker} (no 10-K filings found)')
        else:
            for accession in expected_accessions:
                acc_dir = root / 'rpages' / ticker / accession
                summary_path = acc_dir / 'FilingSummary.xml'
                index_path = acc_dir / 'index.json'
                expected_pages: list[str] = []

                if not summary_path.is_file():
                    add_missing(f'rpages/{ticker}/{accession}/FilingSummary.xml')
                else:
                    try:
                        parsed_pages = parse_filing_summary(summary_path.read_bytes())
                        for page in parsed_pages:
                            if page['file'] not in expected_pages:
                                expected_pages.append(page['file'])
                    except (OSError, ValueError):
                        add_missing(f'rpages/{ticker}/{accession}/FilingSummary.xml (invalid XML)')

                if not index_path.is_file():
                    add_missing(f'rpages/{ticker}/{accession}/index.json')
                else:
                    try:
                        index_data = json.loads(index_path.read_text(encoding='utf-8'))
                        if not isinstance(index_data, dict) or not isinstance(index_data.get('pages'), list):
                            raise ValueError('malformed index.json')
                        for page in index_data['pages']:
                            fname = page.get('file') if isinstance(page, dict) else None
                            if isinstance(fname, str) and _RPAGE_FILE.fullmatch(fname) and fname not in expected_pages:
                                expected_pages.append(fname)
                    except (OSError, ValueError):
                        add_missing(f'rpages/{ticker}/{accession}/index.json (invalid JSON)')

                for fname in expected_pages:
                    page_path = acc_dir / fname
                    if not page_path.is_file() or page_path.stat().st_size == 0:
                        add_missing(f'rpages/{ticker}/{accession}/{fname}')

    return missing


def verify_cache(cache_root: Path | str, tickers: list[str], *, peers_map: dict[str, list[str]] | None = None,
                 tenks: int = DEFAULT_TENKS, valuation_date: str | None = None, out=None) -> tuple[bool, dict[str, list[str]]]:
    """Verify every ticker offline against ``cache_root``, printing one line per ticker."""
    root = Path(cache_root)
    manifest = _load_manifest(root)
    stream = out if out is not None else sys.stdout
    results: dict[str, list[str]] = {}
    all_ok = True
    for ticker in tickers:
        peer_list = peers_map.get(ticker) if peers_map is not None and ticker in peers_map else None
        missing = verify_ticker(
            root,
            ticker,
            peer_list=peer_list,
            tenks=tenks,
            valuation_date=valuation_date,
            manifest=manifest,
        )
        results[ticker] = missing
        if missing:
            all_ok = False
            print(_redact_emails(f'{ticker}: missing {"; ".join(missing)}'), file=stream)
        else:
            print(f'{ticker}: ok', file=stream)
    return all_ok, results


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='Prefetch and verify an offline SEC/Yahoo cache for IntrinsicValue data reviews.'
    )
    parser.add_argument('--cache', required=True, metavar='ROOT', help='Root cache directory')
    parser.add_argument('--tickers', required=True, metavar='T1,T2,...', help='Comma-separated list of tickers')
    parser.add_argument(
        '--peers',
        action='append',
        default=[],
        metavar='T:P1+P2,...',
        help='Optional peer lists per ticker (e.g. WMT:COST+TGT,HD:LOW+AZO)',
    )
    parser.add_argument(
        '--tenks',
        type=int,
        default=DEFAULT_TENKS,
        help=f'Number of latest 10-K filings for FilingSummary.xml and R*.htm pages (default: {DEFAULT_TENKS})',
    )
    parser.add_argument(
        '--valuation-date',
        default=None,
        metavar='YYYY-MM-DD',
        help='Valuation date for peers collection (default: today UTC, or recorded date during --verify-only)',
    )
    parser.add_argument(
        '--verify-only',
        action='store_true',
        help='Run collectors offline against ROOT and check R pages; print one line per ticker',
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.tenks < 0:
        print('Error: --tenks must be a non-negative integer', file=sys.stderr)
        return 2
    try:
        tickers = parse_tickers(args.tickers)
        peers_map = parse_peers(args.peers)
        unknown_subjects = [subj for subj in peers_map if subj not in tickers]
        if unknown_subjects:
            raise ValueError(f'--peers names ticker(s) not in --tickers: {", ".join(unknown_subjects)}')
        if args.valuation_date is not None:
            parse_valuation_date(args.valuation_date)
    except ValueError as error:
        print(_redact_emails(f'Error: {error}'), file=sys.stderr)
        return 2

    if args.verify_only:
        ok, _ = verify_cache(
            args.cache,
            tickers,
            peers_map=peers_map if peers_map else None,
            tenks=args.tenks,
            valuation_date=args.valuation_date,
        )
        return 0 if ok else 1

    try:
        prefetch_cache(
            args.cache,
            tickers,
            peers_map=peers_map,
            tenks=args.tenks,
            valuation_date=args.valuation_date,
            log_stream=sys.stderr,
        )
    except (sec_http.SECContactRequired, LookupError, ValueError, RuntimeError, OSError) as error:
        print(_redact_emails(f'Error: {error}'), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
