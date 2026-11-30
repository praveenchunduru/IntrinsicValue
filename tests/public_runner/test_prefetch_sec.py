"""Offline tests for tools/prefetch_sec.py using small canned SEC and Yahoo responses.

Verifies that:
- a prefetched cache passes --verify-only and runs dossier, history, and peers offline;
- a missing R page, FilingSummary.xml, dossier filing, history filing, or peers Yahoo/SEC
  cache file is reported by exact name;
- all live requests go through investmentideas.sec_http (which supplies the SEC contact),
  and nothing in stdout, stderr, logs, manifest.json, or saved metadata contains any string
  resembling an email address.
"""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from email.message import Message
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.parse import urlsplit

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from investmentideas import dossier, history, peers, sec_http  # noqa: E402
from tools import prefetch_sec  # noqa: E402

FIXTURES = Path(__file__).with_name('fixtures')
HISTORY_FIXTURES = FIXTURES / 'history'
ARCHIVES = 'https://www.sec.gov/Archives/edgar/data/'
EMAIL_RE = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63}")

WMT_CIK = 104169
COST_CIK = 909832
VALUATION_DATE = '2026-11-28'
NOW = datetime(2026, 11, 28, 22, 0, tzinfo=timezone.utc).timestamp()

WMT_10K_2025_ACC = '0000104169-25-000021'
WMT_10K_2024_ACC = '0000104169-24-000056'
COST_10K_2022_ACC = '0000909832-22-000021'

FILING_SUMMARY_MODERN = """<?xml version="1.0"?>
<FilingSummary>
  <Version>3.24.4</Version>
  <MyReports>
    <Report>
      <HtmlFileName>R1.htm</HtmlFileName>
      <LongName>0001000 - Document - Cover Page</LongName>
      <ShortName>Cover Page</ShortName>
      <MenuCategory>Cover</MenuCategory>
      <ReportType>Sheet</ReportType>
    </Report>
    <Report>
      <HtmlFileName>R2.htm</HtmlFileName>
      <LongName>1001000 - Statement - Consolidated Statements of Income</LongName>
      <ShortName>Consolidated Statements of Income</ShortName>
      <MenuCategory>Statements</MenuCategory>
      <ReportType>Sheet</ReportType>
    </Report>
    <Report>
      <HtmlFileName>R3.htm</HtmlFileName>
      <LongName>1002000 - Statement - Consolidated Balance Sheets</LongName>
      <ShortName>Consolidated Balance Sheets</ShortName>
      <MenuCategory>Statements</MenuCategory>
      <ReportType>Sheet</ReportType>
    </Report>
    <Report>
      <HtmlFileName>R10.htm</HtmlFileName>
      <LongName>2101100 - Disclosure - Debt and Borrowings</LongName>
      <ShortName>Debt and Borrowings</ShortName>
      <MenuCategory>Notes</MenuCategory>
      <ReportType>Notes</ReportType>
    </Report>
    <Report>
      <HtmlFileName>R11.htm</HtmlFileName>
      <LongName>2102100 - Disclosure - Segment Information</LongName>
      <ShortName>Segment Information</ShortName>
      <MenuCategory>Disclosure</MenuCategory>
      <ReportType>Notes</ReportType>
    </Report>
    <Report>
      <HtmlFileName>R25.htm</HtmlFileName>
      <LongName>3101100 - Disclosure - Accounting Policies (Policies)</LongName>
      <ShortName>Accounting Policies (Policies)</ShortName>
      <MenuCategory>Policies</MenuCategory>
      <ReportType>Sheet</ReportType>
    </Report>
    <Report>
      <HtmlFileName>R40.htm</HtmlFileName>
      <LongName>4101100 - Disclosure - Debt (Tables)</LongName>
      <ShortName>Debt (Tables)</ShortName>
      <MenuCategory>Tables</MenuCategory>
      <ReportType>Sheet</ReportType>
    </Report>
    <Report>
      <HtmlFileName>R60.htm</HtmlFileName>
      <LongName>5101100 - Disclosure - Debt (Details)</LongName>
      <ShortName>Debt (Details)</ShortName>
      <MenuCategory>Details</MenuCategory>
      <ReportType>Sheet</ReportType>
    </Report>
    <Report>
      <ShortName>All Reports</ShortName>
      <LongName>All Reports</LongName>
      <ReportType>Book</ReportType>
    </Report>
  </MyReports>
</FilingSummary>
""".encode('utf-8')

FILING_SUMMARY_LEGACY = """<?xml version="1.0"?>
<FilingSummary>
  <MyReports>
    <Report>
      <HtmlFileName>R1.htm</HtmlFileName>
      <LongName>000100 - Document - Document and Entity Information</LongName>
      <ShortName>Document and Entity Information</ShortName>
    </Report>
    <Report>
      <HtmlFileName>R2.htm</HtmlFileName>
      <LongName>100100 - Statement - Statements of Operations</LongName>
      <ShortName>Statements of Operations</ShortName>
    </Report>
    <Report>
      <HtmlFileName>R9.htm</HtmlFileName>
      <LongName>200100 - Disclosure - Commitments and Contingencies</LongName>
      <ShortName>Commitments and Contingencies</ShortName>
    </Report>
  </MyReports>
</FilingSummary>
""".encode('utf-8')


def _chart_payload(symbol: str, price: float) -> dict:
    sessions = ('2026-11-23', '2026-11-24', '2026-11-25', '2026-11-27')
    stamps = [int(datetime.fromisoformat(day + 'T14:30:00+00:00').timestamp()) for day in sessions]
    closes = [price - 1.5, price - 0.8, price - 0.3, price]
    return {
        'chart': {
            'result': [{
                'meta': {
                    'symbol': symbol,
                    'currency': 'USD',
                    'exchangeTimezoneName': 'America/New_York',
                    'fullExchangeName': 'NYSE',
                    'priceHint': 2,
                    'currentTradingPeriod': {
                        'regular': {'start': stamps[-1], 'end': stamps[-1] + 23400},
                    },
                },
                'timestamp': stamps,
                'indicators': {'quote': [{'close': closes}]},
            }],
            'error': None,
        }
    }


def _build_canned_world():
    """Return (sec_pages, yahoo_charts) for WMT and COST from existing trimmed fixtures."""
    directory = {
        '0': {'cik_str': WMT_CIK, 'ticker': 'WMT', 'title': 'Walmart Inc.'},
        '1': {'cik_str': COST_CIK, 'ticker': 'COST', 'title': 'Costco Wholesale Corp'},
    }
    wmt_subs = (HISTORY_FIXTURES / 'wmt_submissions.json').read_bytes()
    wmt_cf = (HISTORY_FIXTURES / 'wmt_companyfacts.json').read_bytes()
    wmt_2025 = (HISTORY_FIXTURES / 'wmt_0000104169-25-000021.htm').read_bytes()
    wmt_2024 = (HISTORY_FIXTURES / 'wmt_0000104169-24-000056.htm').read_bytes()

    cost_subs = (HISTORY_FIXTURES / 'cost_submissions.json').read_bytes()
    cost_cf = (HISTORY_FIXTURES / 'cost_companyfacts.json').read_bytes()
    cost_2022 = (HISTORY_FIXTURES / 'cost_0000909832-22-000021.htm').read_bytes()

    r2_html = b'<html><body><table><tr><td>Total revenues</td><td>680,985</td></tr></table></body></html>'
    r3_html = b'<html><body><table><tr><td>Total assets</td><td>260,823</td></tr></table></body></html>'
    r10_html = b'<html><body><p>Note 6. Debt and Borrowings</p></body></html>'
    r11_html = b'<html><body><p>Note 12. Segment Information</p></body></html>'
    r9_html = b'<html><body><p>Note 9. Commitments and Contingencies</p></body></html>'

    sec_pages: dict[str, bytes] = {
        'https://www.sec.gov/files/company_tickers.json': json.dumps(directory).encode('utf-8'),
        f'https://data.sec.gov/submissions/CIK{WMT_CIK:010d}.json': wmt_subs,
        f'https://data.sec.gov/api/xbrl/companyfacts/CIK{WMT_CIK:010d}.json': wmt_cf,
        f'{ARCHIVES}{WMT_CIK}/{WMT_10K_2025_ACC.replace("-", "")}/wmt-20250131.htm': wmt_2025,
        f'{ARCHIVES}{WMT_CIK}/{WMT_10K_2024_ACC.replace("-", "")}/wmt-20240131.htm': wmt_2024,
        f'{ARCHIVES}{WMT_CIK}/{WMT_10K_2025_ACC.replace("-", "")}/FilingSummary.xml': FILING_SUMMARY_MODERN,
        f'{ARCHIVES}{WMT_CIK}/{WMT_10K_2025_ACC.replace("-", "")}/R2.htm': r2_html,
        f'{ARCHIVES}{WMT_CIK}/{WMT_10K_2025_ACC.replace("-", "")}/R3.htm': r3_html,
        f'{ARCHIVES}{WMT_CIK}/{WMT_10K_2025_ACC.replace("-", "")}/R10.htm': r10_html,
        f'{ARCHIVES}{WMT_CIK}/{WMT_10K_2025_ACC.replace("-", "")}/R11.htm': r11_html,
        f'{ARCHIVES}{WMT_CIK}/{WMT_10K_2024_ACC.replace("-", "")}/FilingSummary.xml': FILING_SUMMARY_LEGACY,
        f'{ARCHIVES}{WMT_CIK}/{WMT_10K_2024_ACC.replace("-", "")}/R2.htm': r2_html,
        f'{ARCHIVES}{WMT_CIK}/{WMT_10K_2024_ACC.replace("-", "")}/R9.htm': r9_html,
        f'https://data.sec.gov/submissions/CIK{COST_CIK:010d}.json': cost_subs,
        f'https://data.sec.gov/api/xbrl/companyfacts/CIK{COST_CIK:010d}.json': cost_cf,
        f'{ARCHIVES}{COST_CIK}/{COST_10K_2022_ACC.replace("-", "")}/cost-20220828.htm': cost_2022,
        f'{ARCHIVES}{COST_CIK}/{COST_10K_2022_ACC.replace("-", "")}/FilingSummary.xml': FILING_SUMMARY_LEGACY,
        f'{ARCHIVES}{COST_CIK}/{COST_10K_2022_ACC.replace("-", "")}/R2.htm': r2_html,
        f'{ARCHIVES}{COST_CIK}/{COST_10K_2022_ACC.replace("-", "")}/R9.htm': r9_html,
    }
    yahoo_charts = {
        'WMT': _chart_payload('WMT', 91.25),
        'COST': _chart_payload('COST', 945.50),
    }
    return sec_pages, yahoo_charts


class FakeWorld:
    """Serves canned SEC bytes and Yahoo JSON, tracking all requests and thread IDs."""

    def __init__(self):
        self.sec_pages, self.yahoo_charts = _build_canned_world()
        self.sec_calls: list[str] = []
        self.json_calls: list[str] = []
        self.thread_ids: set[int] = set()

    def fetch_sec(self, url: str) -> bytes:
        self.thread_ids.add(threading.get_ident())
        self.sec_calls.append(url)
        if url not in self.sec_pages:
            raise history.HistoryUnavailable('SEC HTTP 404')
        return self.sec_pages[url]

    def fetch_json(self, url: str):
        self.thread_ids.add(threading.get_ident())
        self.json_calls.append(url)
        if url in self.sec_pages:
            return json.loads(self.sec_pages[url].decode('utf-8'))
        if url.startswith(peers.CHART):
            symbol = url[len(peers.CHART):].split('?', 1)[0]
            if symbol in self.yahoo_charts:
                return self.yahoo_charts[symbol]
        raise RuntimeError(f'HTTP 404 for {url}')


class _FakeHTTPResponse:
    """Minimal urllib response object for exercising real sec_http/core/dossier/history fetchers."""

    def __init__(self, url: str, body: bytes, content_type: str):
        self._url = url
        self._body = body
        self._stream = io.BytesIO(body)
        self.headers = Message()
        self.headers['Content-Type'] = content_type

    def geturl(self) -> str:
        return self._url

    def read(self, size: int = -1) -> bytes:
        return self._stream.read(size)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _content_type_for(url: str) -> str:
    path = urlsplit(url).path.lower()
    if path.endswith('.json') or '/chart/' in path or '/timeseries/' in path:
        return 'application/json'
    if path.endswith('.xml'):
        return 'application/xml'
    return 'text/html'


class PrefetchUnitTests(unittest.TestCase):
    def test_parse_tickers_and_peers(self):
        self.assertEqual(prefetch_sec.parse_tickers('wmt, brk.b, WMT, cost'), ['WMT', 'BRK-B', 'COST'])
        self.assertEqual(
            prefetch_sec.parse_peers(['wmt:cost+tgt,brk.b:chubb']),
            {'WMT': ['COST', 'TGT'], 'BRK-B': ['CHUBB']},
        )
        with self.assertRaises(ValueError):
            prefetch_sec.parse_tickers(' , ')
        with self.assertRaises(ValueError):
            prefetch_sec.parse_peers(['WMT_NO_COLON'])

    def test_parse_filing_summary_filters_statement_and_disclosure_pages(self):
        modern = prefetch_sec.parse_filing_summary(FILING_SUMMARY_MODERN)
        self.assertEqual(
            [(p['file'], p['short_name'], p['category']) for p in modern],
            [
                ('R2.htm', 'Consolidated Statements of Income', 'Statements'),
                ('R3.htm', 'Consolidated Balance Sheets', 'Statements'),
                ('R10.htm', 'Debt and Borrowings', 'Notes'),
                ('R11.htm', 'Segment Information', 'Disclosure'),
            ],
        )
        legacy = prefetch_sec.parse_filing_summary(FILING_SUMMARY_LEGACY)
        self.assertEqual(
            [(p['file'], p['short_name'], p['category']) for p in legacy],
            [
                ('R2.htm', 'Statements of Operations', 'Statement'),
                ('R9.htm', 'Commitments and Contingencies', 'Disclosure'),
            ],
        )

    def test_parse_filing_summary_rejects_path_traversal(self):
        bad = b"""<FilingSummary><MyReports>
          <Report><HtmlFileName>../R2.htm</HtmlFileName><ShortName>Bad</ShortName><MenuCategory>Statements</MenuCategory></Report>
          <Report><HtmlFileName>R2.htm</HtmlFileName><ShortName>Good</ShortName><MenuCategory>Statements</MenuCategory></Report>
        </MyReports></FilingSummary>"""
        pages = prefetch_sec.parse_filing_summary(bad)
        self.assertEqual([p['file'] for p in pages], ['R2.htm'])

    def test_resolve_cik_falls_back_to_bundled_sec_directory(self):
        self.assertEqual(prefetch_sec.resolve_cik('WMT', dossier_result={'cik': None}), WMT_CIK)
        self.assertEqual(prefetch_sec.resolve_cik('WMT', dossier_result={'cik': 999}), 999)


class PrefetchEndToEndTests(unittest.TestCase):
    def _prefetch_into(self, root: Path, fake: FakeWorld | None = None):
        fake = fake or FakeWorld()
        log_buf = io.StringIO()
        manifest = prefetch_sec.prefetch_cache(
            root,
            ['WMT', 'COST'],
            peers_map={'WMT': ['COST']},
            tenks=2,
            valuation_date=VALUATION_DATE,
            now=NOW,
            fetch_sec=fake.fetch_sec,
            fetch_json=fake.fetch_json,
            log_stream=log_buf,
        )
        return manifest, fake, log_buf.getvalue()

    def _run_verify_cli(self, root: Path, extra_args: list[str] | None = None):
        argv = ['--cache', str(root), '--tickers', 'WMT,COST', '--peers', 'WMT:COST', '--tenks', '2', '--verify-only']
        if extra_args:
            argv.extend(extra_args)
        stdout = io.StringIO()
        stderr = io.StringIO()

        def forbid_network(*args, **kwargs):
            raise AssertionError(f'Unexpected network call during --verify-only: {args!r}')

        with mock.patch.object(sec_http, 'open_http', side_effect=forbid_network), \
             mock.patch.object(sec_http, '_urlopen', side_effect=forbid_network), \
             mock.patch.object(sec_http, 'build_opener', side_effect=forbid_network), \
             redirect_stdout(stdout), redirect_stderr(stderr):
            code = prefetch_sec.main(argv)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_prefetched_cache_passes_verify_only_and_collectors_run_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest, fake, logs = self._prefetch_into(root)

            # Single-threaded sequential execution only
            self.assertEqual(fake.thread_ids, {threading.get_ident()})
            # Cover / Policies / Tables / Details pages were never requested
            self.assertFalse(any(url.endswith(('R1.htm', 'R25.htm', 'R40.htm', 'R60.htm')) for url in fake.sec_calls))

            # Manifest contents
            saved_manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
            self.assertEqual(saved_manifest['tickers'], ['WMT', 'COST'])
            self.assertEqual(saved_manifest['ciks'], {'WMT': WMT_CIK, 'COST': COST_CIK})
            self.assertEqual(saved_manifest['peers'], {'WMT': ['COST']})
            self.assertTrue(saved_manifest['generated_at'])
            self.assertTrue(saved_manifest['entries']['WMT']['fetched_at'])
            self.assertRegex(saved_manifest['git_commit'] or '', r'^[0-9a-f]{40,64}$')
            self.assertEqual(len(saved_manifest['entries']['WMT']['rpages']['filings']), 2)
            self.assertEqual(manifest['ciks'], saved_manifest['ciks'])

            # R-pages index.json lists short name and category
            index_2025 = json.loads((root / 'rpages' / 'WMT' / WMT_10K_2025_ACC / 'index.json').read_text(encoding='utf-8'))
            self.assertEqual(
                [(p['file'], p['short_name'], p['category']) for p in index_2025['pages']],
                [
                    ('R2.htm', 'Consolidated Statements of Income', 'Statements'),
                    ('R3.htm', 'Consolidated Balance Sheets', 'Statements'),
                    ('R10.htm', 'Debt and Borrowings', 'Notes'),
                    ('R11.htm', 'Segment Information', 'Disclosure'),
                ],
            )
            self.assertTrue((root / 'rpages' / 'WMT' / WMT_10K_2025_ACC / 'FilingSummary.xml').is_file())
            self.assertTrue((root / 'rpages' / 'WMT' / WMT_10K_2025_ACC / 'R2.htm').is_file())
            self.assertFalse((root / 'rpages' / 'WMT' / WMT_10K_2025_ACC / 'R1.htm').exists())
            self.assertFalse((root / 'rpages' / 'WMT' / WMT_10K_2025_ACC / 'R60.htm').exists())

            # --verify-only passes with one line per ticker and ZERO network calls
            code, out, err = self._run_verify_cli(root)
            self.assertEqual(code, 0, msg=f'stdout={out!r} stderr={err!r}')
            self.assertEqual(out.splitlines(), ['WMT: ok', 'COST: ok'])
            self.assertEqual(err, '')

            # Direct offline calls to the three collectors succeed with no network
            def forbid(*args, **kwargs):
                raise AssertionError('network call forbidden')

            with mock.patch.object(sec_http, 'open_http', side_effect=forbid), \
                 mock.patch.object(sec_http, '_urlopen', side_effect=forbid), \
                 mock.patch.object(sec_http, 'build_opener', side_effect=forbid):
                d_res = dossier.collect_dossier('WMT', cache_dir=root / 'dossier' / 'WMT', offline=True)
                self.assertEqual(d_res['cik'], WMT_CIK)
                self.assertEqual(d_res['network_calls'], 0)
                self.assertEqual(d_res['cache_problems'], [])

                h_res = history.collect_history(WMT_CIK, cache_dir=root / 'history' / 'WMT', years=16, offline=True)
                self.assertEqual(h_res['cik'], WMT_CIK)
                self.assertEqual(h_res['retrieval']['network_requests'], 0)
                self.assertTrue(h_res['fiscal_years'])

                p_res, p_missing = prefetch_sec.collect_peers_offline('WMT', ['COST'], root / 'peers' / 'WMT')
                self.assertEqual(p_missing, [])
                by_ticker = {row['ticker']: row for row in p_res['companies']}
                self.assertEqual(by_ticker['WMT']['figures']['price']['value'], 91.25)
                self.assertEqual(by_ticker['COST']['figures']['price']['value'], 945.50)

            self.assertIn('WMT: prefetched', logs)

    def test_missing_rpage_is_reported_by_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._prefetch_into(root)

            missing_page = root / 'rpages' / 'WMT' / WMT_10K_2025_ACC / 'R2.htm'
            missing_page.unlink()

            code, out, _ = self._run_verify_cli(root)
            self.assertEqual(code, 1)
            lines = out.splitlines()
            self.assertEqual(len(lines), 2)
            self.assertTrue(lines[0].startswith('WMT: missing '))
            self.assertIn(f'rpages/WMT/{WMT_10K_2025_ACC}/R2.htm', lines[0])
            self.assertEqual(lines[1], 'COST: ok')

    def test_missing_filing_summary_is_reported_by_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._prefetch_into(root)

            (root / 'rpages' / 'WMT' / WMT_10K_2025_ACC / 'FilingSummary.xml').unlink()

            code, out, _ = self._run_verify_cli(root)
            self.assertEqual(code, 1)
            lines = out.splitlines()
            self.assertEqual(len(lines), 2)
            self.assertIn(f'rpages/WMT/{WMT_10K_2025_ACC}/FilingSummary.xml', lines[0])
            self.assertEqual(lines[1], 'COST: ok')

    def test_missing_dossier_filing_is_reported_by_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._prefetch_into(root)

            filing = root / 'dossier' / 'WMT' / 'www.sec.gov' / 'Archives' / 'edgar' / 'data' / str(WMT_CIK) / \
                WMT_10K_2025_ACC.replace('-', '') / 'wmt-20250131.htm'
            self.assertTrue(filing.is_file())
            filing.unlink()

            code, out, _ = self._run_verify_cli(root)
            self.assertEqual(code, 1)
            lines = out.splitlines()
            self.assertEqual(len(lines), 2)
            self.assertIn('wmt-20250131.htm', lines[0])
            self.assertEqual(lines[1], 'COST: ok')

    def test_missing_history_filing_is_reported_by_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._prefetch_into(root)

            filing = root / 'history' / 'WMT' / 'www.sec.gov' / 'Archives' / 'edgar' / 'data' / str(WMT_CIK) / \
                WMT_10K_2024_ACC.replace('-', '') / 'wmt-20240131.htm'
            self.assertTrue(filing.is_file())
            filing.unlink()

            code, out, _ = self._run_verify_cli(root)
            self.assertEqual(code, 1)
            lines = out.splitlines()
            self.assertEqual(len(lines), 2)
            self.assertIn('wmt-20240131.htm', lines[0])
            self.assertEqual(lines[1], 'COST: ok')

    def test_missing_history_companyfacts_is_reported_by_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._prefetch_into(root)

            cf = root / 'history' / 'WMT' / 'data.sec.gov' / 'api' / 'xbrl' / 'companyfacts' / f'CIK{WMT_CIK:010d}.json'
            self.assertTrue(cf.is_file())
            cf.unlink()

            code, out, _ = self._run_verify_cli(root)
            self.assertEqual(code, 1)
            lines = out.splitlines()
            self.assertEqual(len(lines), 2)
            self.assertIn(f'CIK{WMT_CIK:010d}.json', lines[0])
            self.assertEqual(lines[1], 'COST: ok')

    def test_missing_peers_sec_json_is_reported_by_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._prefetch_into(root)

            # Remove COST's companyfacts from WMT's peers SEC cache
            import hashlib
            cost_cf_url = f'https://data.sec.gov/api/xbrl/companyfacts/CIK{COST_CIK:010d}.json'
            digest = hashlib.sha256(cost_cf_url.encode()).hexdigest()[:32]
            cached = root / 'peers' / 'WMT' / f'{digest}.json'
            self.assertTrue(cached.is_file())
            cached.unlink()

            code, out, _ = self._run_verify_cli(root)
            self.assertEqual(code, 1)
            lines = out.splitlines()
            self.assertEqual(len(lines), 2)
            self.assertIn(f'CIK{COST_CIK:010d}.json', lines[0])
            self.assertEqual(lines[1], 'COST: ok')

    def test_missing_peers_yahoo_price_is_reported_by_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._prefetch_into(root)

            yahoo_index = json.loads((root / 'peers' / 'WMT' / 'yahoo' / 'index.json').read_text(encoding='utf-8'))
            cost_entry = next(v for u, v in yahoo_index['urls'].items() if '/COST?' in u)
            (root / 'peers' / 'WMT' / cost_entry['file']).unlink()

            code, out, _ = self._run_verify_cli(root)
            self.assertEqual(code, 1)
            lines = out.splitlines()
            self.assertEqual(len(lines), 2)
            self.assertIn('yahoo/COST', lines[0])
            self.assertEqual(lines[1], 'COST: ok')

    def test_verify_only_without_manifest_still_reports_missing_rpage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._prefetch_into(root)

            (root / 'manifest.json').unlink()
            (root / 'rpages' / 'WMT' / WMT_10K_2025_ACC / 'R10.htm').unlink()

            code, out, _ = self._run_verify_cli(root)
            self.assertEqual(code, 1)
            lines = out.splitlines()
            self.assertEqual(len(lines), 2)
            self.assertIn(f'rpages/WMT/{WMT_10K_2025_ACC}/R10.htm', lines[0])
            self.assertEqual(lines[1], 'COST: ok')

    def test_no_email_address_in_output_logs_or_manifest_via_real_sec_http_path(self):
        """Exercise the real CLI + package fetchers with a dummy SEC_CONTACT_EMAIL."""
        dummy_contact = 'prefetch-audit-contact@example.com'
        sec_pages, yahoo_charts = _build_canned_world()
        seen_headers: list[tuple[str, str]] = []

        def fake_transport(request, timeout=90):
            url = request.full_url
            ua = request.get_header('User-agent') or ''
            seen_headers.append((url, ua))
            if url in sec_pages:
                return _FakeHTTPResponse(url, sec_pages[url], _content_type_for(url))
            if url.startswith(peers.CHART):
                symbol = url[len(peers.CHART):].split('?', 1)[0]
                if symbol in yahoo_charts:
                    raw = json.dumps(yahoo_charts[symbol]).encode('utf-8')
                    return _FakeHTTPResponse(url, raw, 'application/json')
            raise HTTPError(url, 404, 'Not Found', Message(), io.BytesIO(b''))

        class _FakeOpener:
            def open(self, request, timeout=90):
                return fake_transport(request, timeout=timeout)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prefetch_out, prefetch_err = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, {'SEC_CONTACT_EMAIL': dummy_contact}, clear=False), \
                 mock.patch.object(sec_http, 'build_opener', return_value=_FakeOpener()), \
                 mock.patch.object(sec_http, '_urlopen', side_effect=fake_transport), \
                 mock.patch.object(sec_http.time, 'sleep', return_value=None), \
                 redirect_stdout(prefetch_out), redirect_stderr(prefetch_err):
                code = prefetch_sec.main([
                    '--cache', str(root),
                    '--tickers', 'WMT',
                    '--peers', 'WMT:COST',
                    '--tenks', '2',
                    '--valuation-date', VALUATION_DATE,
                ])
            self.assertEqual(code, 0, msg=f'stdout={prefetch_out.getvalue()!r} stderr={prefetch_err.getvalue()!r}')

            # Verify sec_http attached the SEC contact ONLY on sec.gov outbound requests, never Yahoo
            sec_uas = [ua for url, ua in seen_headers if urlsplit(url).hostname in sec_http.SEC_HOSTS]
            yahoo_uas = [ua for url, ua in seen_headers if urlsplit(url).hostname not in sec_http.SEC_HOSTS]
            self.assertTrue(sec_uas)
            self.assertTrue(yahoo_uas)
            self.assertTrue(all(dummy_contact in ua for ua in sec_uas))
            self.assertTrue(all(dummy_contact not in ua for ua in yahoo_uas))

            # Verify offline passes
            verify_out, verify_err = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, {'SEC_CONTACT_EMAIL': dummy_contact}, clear=False), \
                 mock.patch.object(sec_http, 'build_opener', side_effect=AssertionError('no network')), \
                 mock.patch.object(sec_http, '_urlopen', side_effect=AssertionError('no network')), \
                 redirect_stdout(verify_out), redirect_stderr(verify_err):
                vcode = prefetch_sec.main([
                    '--cache', str(root),
                    '--tickers', 'WMT',
                    '--peers', 'WMT:COST',
                    '--tenks', '2',
                    '--verify-only',
                ])
            self.assertEqual(vcode, 0, msg=verify_out.getvalue())
            self.assertEqual(verify_out.getvalue().splitlines(), ['WMT: ok'])

            # Assert ZERO email-like strings in outputs, logs, manifest, or tool metadata files
            artifacts = {
                'prefetch_stdout': prefetch_out.getvalue(),
                'prefetch_stderr': prefetch_err.getvalue(),
                'verify_stdout': verify_out.getvalue(),
                'verify_stderr': verify_err.getvalue(),
                'manifest.json': (root / 'manifest.json').read_text(encoding='utf-8'),
                'peers_params.json': (root / 'peers' / 'WMT' / 'params.json').read_text(encoding='utf-8'),
                'yahoo_index.json': (root / 'peers' / 'WMT' / 'yahoo' / 'index.json').read_text(encoding='utf-8'),
            }
            for idx in (root / 'rpages').rglob('index.json'):
                artifacts[str(idx.relative_to(root))] = idx.read_text(encoding='utf-8')

            for name, text in artifacts.items():
                self.assertNotIn(dummy_contact, text, f'contact leaked in {name}')
                self.assertIsNone(EMAIL_RE.search(text), f'email-like string found in {name}: {EMAIL_RE.findall(text)}')


if __name__ == '__main__':
    unittest.main()
