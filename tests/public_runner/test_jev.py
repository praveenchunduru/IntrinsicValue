from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import copy
import hashlib
import io
import json
import logging
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

from investmentideas import costs, jev, sec_http

FIXTURE_PATH = Path(__file__).resolve().parent / 'fixtures' / 'jev_bakeoff_recorded.json'


def _load_fixture():
    return json.loads(FIXTURE_PATH.read_text(encoding='utf-8'))


class FakeJevTransport:
    """Offline fake transport serving recorded bake-off responses without network access."""

    def __init__(self, fixture):
        self.fixture = fixture
        self.by_hash = {}
        self.by_item1 = {}
        self.by_row_label = {}
        for item in fixture['scope'].values():
            self.by_hash[item['request_sha256']] = item['response']
            self.by_item1[item['item1']] = item['response']
        for item in fixture['lines'].values():
            self.by_hash[item['request_sha256']] = item['response']
            row = item['row']
            self.by_row_label[(row['label'], row['concept'])] = item['response']
        self.requests = []
        self.before_call = None

    def __call__(self, request, timeout=60):
        if self.before_call is not None:
            self.before_call(request)
        raw_body = request.data or b''
        digest = hashlib.sha256(raw_body).hexdigest()
        payload = json.loads(raw_body.decode('utf-8'))
        self.requests.append({
            'url': request.full_url,
            'method': request.get_method(),
            'digest': digest,
            'payload': payload,
            'has_auth': request.has_header('Authorization'),
            'user_agent': request.get_header('User-agent'),
            'timeout': timeout,
        })
        if digest in self.by_hash:
            response = self.by_hash[digest]
        else:
            state = payload.get('state') or {}
            if 'item_1_business_opening' in state and state['item_1_business_opening'] in self.by_item1:
                response = self.by_item1[state['item_1_business_opening']]
            elif ('row_label' in state and
                  (state.get('row_label'), state.get('xbrl_concept')) in self.by_row_label):
                response = self.by_row_label[(state.get('row_label'), state.get('xbrl_concept'))]
            else:
                raise AssertionError(f'Unrecorded Jev request digest {digest}')
        return io.BytesIO(json.dumps(response).encode('utf-8'))


class JevClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = _load_fixture()

    def setUp(self):
        # Forbid any accidental live socket connection in every test.
        self._net_guard = patch.object(
            socket,
            'create_connection',
            side_effect=AssertionError('Network access is forbidden in unit tests'),
        )
        self._net_guard.start()
        self.addCleanup(self._net_guard.stop)

    def _make_client(self, cache_dir, *, key='sk-or-v1-synthetic-secret-key-98765', spend_cap=jev.DEFAULT_SPEND_CAP,
                     offline=False, transport=None):
        env = {jev.API_KEY_ENV: key} if key is not None else {}
        return jev.JevClient(
            cache_dir,
            spend_cap=spend_cap,
            offline=offline,
            environ=env,
            transport=transport,
        )

    def test_scope_classification_recorded_hashes_and_threshold_at_0_9(self):
        transport = FakeJevTransport(self.fixture)
        with tempfile.TemporaryDirectory() as tmp:
            client = self._make_client(tmp, transport=transport)

            # High-confidence recorded cases (>= 0.9) return {category, probabilities, confidence}.
            jpm = self.fixture['scope']['JPM']
            res_jpm = jev.classify_filer(jpm['item1'], client=client, company=jpm['company'])
            self.assertIsNotNone(res_jpm)
            self.assertEqual(set(res_jpm.keys()), {'category', 'probabilities', 'confidence'})
            self.assertEqual(res_jpm['category'], 'bank')
            self.assertAlmostEqual(res_jpm['confidence'], 0.99)
            self.assertAlmostEqual(res_jpm['probabilities']['bank'], 0.99)
            # Exact request hash matches the bake-off cache entry.
            self.assertEqual(transport.requests[0]['digest'], jpm['request_sha256'])
            self.assertEqual(transport.requests[0]['url'], 'https://openrouter.ai/api/alpha/decisions')
            self.assertEqual(transport.requests[0]['payload']['model'], 'typesafe/jev-1.14')

            # Calling classify_filer(business_text, client=client) without company also works.
            wmt = self.fixture['scope']['WMT']
            res_wmt = jev.classify_filer(wmt['item1'], client=client)
            self.assertIsNotNone(res_wmt)
            self.assertEqual(res_wmt['category'], 'operating')
            self.assertAlmostEqual(res_wmt['confidence'], 1.0)

            aep = self.fixture['scope']['AEP']
            res_aep = jev.classify_filer(aep['item1'], client=client, company=aep['company'])
            self.assertIsNotNone(res_aep)
            self.assertEqual(res_aep['category'], 'utility')
            self.assertAlmostEqual(res_aep['confidence'], 0.92)

            # Below 0.9 confidence (AXP at 0.89, MSTR at 0.53): returns None so caller keeps its rules.
            axp = self.fixture['scope']['AXP']
            self.assertIsNone(jev.classify_filer(axp['item1'], client=client, company=axp['company']))

            mstr = self.fixture['scope']['MSTR']
            self.assertIsNone(jev.classify_filer(mstr['item1'], client=client, company=mstr['company']))

            # Exact 0.90 boundary check: 0.90 passes, 0.8999 defers to rules.
            exact_90 = copy.deepcopy(jpm['response'])
            exact_90['answers']['category']['confidence'] = 0.9
            transport.by_item1['Exact boundary business description.'] = exact_90
            res_90 = jev.classify_filer('Exact boundary business description.', client=client)
            self.assertIsNotNone(res_90)
            self.assertEqual(res_90['category'], 'bank')
            self.assertAlmostEqual(res_90['confidence'], 0.9)

    def test_map_statement_rows_recorded_hashes_and_threshold_at_0_9(self):
        transport = FakeJevTransport(self.fixture)
        with tempfile.TemporaryDirectory() as tmp:
            client = self._make_client(tmp, transport=transport)
            keys = ('0-0', '365-2', '189-0', 'neg-293', '294-1', '37-0')
            rows = [self.fixture['lines'][k]['row'] for k in keys]

            mapped = jev.map_statement_rows(rows, client=client)
            self.assertIsNotNone(mapped)
            self.assertEqual(len(mapped), 6)
            for idx, k in enumerate(keys):
                self.assertEqual(transport.requests[idx]['digest'], self.fixture['lines'][k]['request_sha256'])
                self.assertEqual(set(mapped[idx].keys()), {'row_id', 'standard_line', 'role', 'confidence'})
                self.assertIsNone(mapped[idx]['role'])

            # >= 0.9 confidence: Jev's standard_line is returned (including exact 0.90 and 'none').
            self.assertEqual(mapped[0], {'row_id': '0-0', 'standard_line': 'revenue', 'role': None, 'confidence': 1.0})
            self.assertEqual(mapped[1], {'row_id': '365-2', 'standard_line': 'related_party_debt', 'role': None, 'confidence': 1.0})
            self.assertEqual(mapped[2], {'row_id': '189-0', 'standard_line': 'long_term_debt', 'role': None, 'confidence': 0.9})
            self.assertEqual(mapped[3], {'row_id': 'neg-293', 'standard_line': 'none', 'role': None, 'confidence': 0.95})

            # < 0.9 confidence (0.89 and 0.57): standard_line is None so caller keeps its rules.
            self.assertEqual(mapped[4]['row_id'], '294-1')
            self.assertIsNone(mapped[4]['standard_line'])
            self.assertAlmostEqual(mapped[4]['confidence'], 0.89)

            self.assertEqual(mapped[5]['row_id'], '37-0')
            self.assertIsNone(mapped[5]['standard_line'])
            self.assertAlmostEqual(mapped[5]['confidence'], 0.57)

            # Alternate history.py-style row keys (row_id, row_label, xbrl_concept, integer position) map identically.
            r0 = self.fixture['lines']['0-0']['row']
            alt_row = {
                'row_id': 0,
                'statement_title': r0['statement'],
                'section_heading_above': r0['section'],
                'row_label': r0['label'],
                'xbrl_concept': r0['concept'],
                'rows_before': r0['before'],
                'rows_after': r0['after'],
                'position': r0['index'],
                'n_rows': r0['n_rows'],
                'first_value_shown': r0['first_value'],
            }
            before_calls = len(transport.requests)
            alt_mapped = jev.map_statement_rows([alt_row], client=client)
            self.assertEqual(alt_mapped, [{'row_id': 0, 'standard_line': 'revenue', 'role': None, 'confidence': 1.0}])
            # Identical canonical state hit the disk cache without another transport call.
            self.assertEqual(len(transport.requests), before_calls)

    def test_disk_cache_reuses_responses_without_network_or_spend(self):
        transport = FakeJevTransport(self.fixture)
        with tempfile.TemporaryDirectory() as tmp:
            client = self._make_client(tmp, transport=transport)
            jpm = self.fixture['scope']['JPM']
            axp = self.fixture['scope']['AXP']

            first = jev.classify_filer(jpm['item1'], client=client, company=jpm['company'])
            self.assertEqual(first['category'], 'bank')
            self.assertEqual(len(transport.requests), 1)
            spent_after_first = client.spent
            self.assertAlmostEqual(spent_after_first, 7.0266e-05)

            # Second identical call hits disk cache: 0 extra calls, $0 extra spend.
            second = jev.classify_filer(jpm['item1'], client=client, company=jpm['company'])
            self.assertEqual(second, first)
            self.assertEqual(len(transport.requests), 1)
            self.assertAlmostEqual(client.spent, spent_after_first)
            self.assertEqual(client.last_status, 'cache_hit')

            # Below-threshold response is also cached on disk and still defers (< 0.9) on replay.
            self.assertIsNone(jev.classify_filer(axp['item1'], client=client, company=axp['company']))
            self.assertEqual(len(transport.requests), 2)
            self.assertIsNone(jev.classify_filer(axp['item1'], client=client, company=axp['company']))
            self.assertEqual(len(transport.requests), 2)

            # A fresh client pointed at the same cache_dir reuses the disk cache with a failing transport.
            def fail_if_called(request, timeout=60):
                raise AssertionError('Cached request should not hit transport')

            reloaded = self._make_client(tmp, transport=fail_if_called)
            self.assertAlmostEqual(reloaded.spent, client.spent)
            self.assertEqual(
                jev.classify_filer(jpm['item1'], client=reloaded, company=jpm['company']),
                first,
            )

    def test_spend_cap_defaults_to_quarter_dollar_persists_reservations_and_stops(self):
        with tempfile.TemporaryDirectory() as tmp:
            default_client = self._make_client(tmp, transport=FakeJevTransport(self.fixture))
            self.assertEqual(default_client.spend_cap, 0.25)

        # Each line call bills ~5.0e-5 USD (reserves ~5.3e-5 USD). With a $0.00011 cap:
        # row 1 (~5.0e-5) succeeds, row 2 (~5.0e-5 + ~5.3e-5 <= 1.1e-4) succeeds, row 3 exceeds cap and stops.
        transport = FakeJevTransport(self.fixture)
        observed_pending = []

        with tempfile.TemporaryDirectory() as tmp:
            ledger_file = Path(tmp) / 'ledger.json'

            def check_persisted_before_network(request):
                disk_ledger = json.loads(ledger_file.read_text(encoding='utf-8'))
                observed_pending.append(disk_ledger[-1]['status'])
                self.assertGreater(disk_ledger[-1]['charged_or_reserved_usd'], 0.0)

            transport.before_call = check_persisted_before_network
            client = self._make_client(tmp, spend_cap=0.00011, transport=transport)

            r1 = self.fixture['lines']['0-0']['row']
            r2 = self.fixture['lines']['365-2']['row']
            r3 = self.fixture['lines']['189-0']['row']

            self.assertIsNotNone(jev.map_statement_rows([r1], client=client))
            self.assertIsNotNone(jev.map_statement_rows([r2], client=client))
            self.assertFalse(client.stopped)
            self.assertEqual(observed_pending, ['pending', 'pending'])

            # Third uncached call would exceed $0.00011: stops before calling transport and returns None.
            self.assertIsNone(jev.map_statement_rows([r3], client=client))
            self.assertTrue(client.stopped)
            self.assertEqual(client.last_status, 'cap_exceeded')
            self.assertEqual(len(transport.requests), 2)

            # Once stopped, subsequent calls also return None without calling transport.
            self.assertIsNone(jev.map_statement_rows([r1], client=client))
            self.assertEqual(len(transport.requests), 2)

            # Ledger integrates cleanly with investmentideas.costs.cost_summary.
            summary = costs.cost_summary(client.ledger)
            self.assertEqual(summary['totals']['request_count'], 2)
            self.assertAlmostEqual(
                summary['totals']['known_usage_cost_usd'],
                4.9518e-05 + 4.9434e-05,
            )

    def test_uncertain_billing_retains_reservation_while_auth_refusal_releases_it(self):
        jpm = self.fixture['scope']['JPM']
        with tempfile.TemporaryDirectory() as tmp:
            # 401 is refused before model execution -> reservation released to 0.
            def unauthorized(request, timeout=60):
                raise HTTPError(request.full_url, 401, 'Unauthorized', {}, io.BytesIO(b'{"error":{"message":"bad key"}}'))

            client = self._make_client(tmp, spend_cap=0.00012, transport=unauthorized)
            self.assertIsNone(jev.classify_filer(jpm['item1'], client=client, company=jpm['company']))
            self.assertEqual(client.spent, 0.0)
            self.assertEqual(client.ledger[-1]['status'], 'failed_http')

            # Timeout / network drop has uncertain billing -> reservation stays held against the cap (~0.000101 USD).
            def timeout_drop(request, timeout=60):
                raise TimeoutError('connection timed out mid-flight')

            client_timeout = self._make_client(tmp, spend_cap=0.00012, transport=timeout_drop)
            self.assertIsNone(jev.classify_filer(jpm['item1'], client=client_timeout, company=jpm['company']))
            self.assertGreater(client_timeout.spent, 0.00010)
            self.assertEqual(client_timeout.ledger[-1]['status'], 'failed_transport')

            # Second call (~0.000025 USD) would fit in 0.00012 alone, but exceeds 0.00012 with the retained reservation.
            calls = []
            client_reloaded = self._make_client(
                tmp,
                spend_cap=0.00012,
                transport=lambda req, timeout=60: calls.append(req),
            )
            self.assertAlmostEqual(client_reloaded.spent, client_timeout.spent)
            self.assertIsNone(jev.classify_filer('Another public Item 1 business opening.', client=client_reloaded))
            self.assertEqual(calls, [])

            # A damaged ledger file stops new paid calls rather than resetting spend to zero.
            (Path(tmp) / 'ledger.json').write_text('{corrupt-json', encoding='utf-8')
            corrupt_client = self._make_client(
                tmp,
                spend_cap=0.25,
                transport=lambda req, timeout=60: calls.append(req),
            )
            self.assertTrue(corrupt_client.stopped)
            self.assertIsNone(jev.classify_filer(jpm['item1'], client=corrupt_client))
            self.assertEqual(calls, [])

    def test_no_key_offline_and_error_behaviour_return_none(self):
        transport = FakeJevTransport(self.fixture)
        jpm = self.fixture['scope']['JPM']
        row = self.fixture['lines']['0-0']['row']

        with tempfile.TemporaryDirectory() as tmp:
            # Populate cache first to prove no-key and offline still return None (never bypass rules).
            warm = self._make_client(tmp, transport=transport)
            self.assertIsNotNone(jev.classify_filer(jpm['item1'], client=warm, company=jpm['company']))
            self.assertIsNotNone(jev.map_statement_rows([row], client=warm))
            warm_calls = len(transport.requests)

            # client=None
            self.assertIsNone(jev.classify_filer(jpm['item1'], client=None))
            self.assertIsNone(jev.map_statement_rows([row], client=None))

            # Missing, blank, or whitespace/control-char key -> returns None, 0 calls.
            for bad_key in (None, '', '   ', 'sk-bad key', 'sk-bad\r\nX-Injected: 1'):
                with self.subTest(bad_key=repr(bad_key)):
                    nokey = self._make_client(tmp, key=bad_key, transport=transport)
                    self.assertFalse(nokey.has_key)
                    self.assertIsNone(jev.classify_filer(jpm['item1'], client=nokey, company=jpm['company']))
                    self.assertIsNone(jev.map_statement_rows([row], client=nokey))
            self.assertEqual(len(transport.requests), warm_calls)

            # Offline mode -> returns None, 0 calls.
            offline_client = self._make_client(tmp, offline=True, transport=transport)
            self.assertIsNone(jev.classify_filer(jpm['item1'], client=offline_client, company=jpm['company']))
            self.assertIsNone(jev.map_statement_rows([row], client=offline_client))
            self.assertEqual(offline_client.last_status, 'offline')
            self.assertEqual(len(transport.requests), warm_calls)

        # Transport, HTTP, JSON, refusal, and schema errors all return None without raising.
        error_cases = [
            ('http_429', lambda req, timeout=60: (_ for _ in ()).throw(
                HTTPError(req.full_url, 429, 'Too Many Requests', {'Retry-After': '10'}, io.BytesIO(b'rate limit')))),
            ('http_503', lambda req, timeout=60: (_ for _ in ()).throw(
                HTTPError(req.full_url, 503, 'Service Unavailable', {}, io.BytesIO(b'upstream down')))),
            ('url_error', lambda req, timeout=60: (_ for _ in ()).throw(URLError('dns failure'))),
            ('bad_json', lambda req, timeout=60: io.BytesIO(b'not-json-{{{')),
            ('oversize_resp', lambda req, timeout=60: io.BytesIO(b' ' * (jev.MAX_RESPONSE_BYTES + 10))),
            ('refusal_ans', lambda req, timeout=60: io.BytesIO(json.dumps({
                'model': jev.MODEL,
                'answers': {'category': {'type': 'refusal', 'reason': 'declined'}},
                'usage': {'cost': 0.0, 'input_tokens': 10, 'output_tokens': 1},
            }).encode('utf-8'))),
            ('unknown_choice', lambda req, timeout=60: io.BytesIO(json.dumps({
                'model': jev.MODEL,
                'answers': {'category': {
                    'type': 'choice',
                    'choice': 'hedge_fund',
                    'confidence': 0.99,
                    'probabilities': {'hedge_fund': 1.0},
                }},
                'usage': {'cost': 0.0, 'input_tokens': 10, 'output_tokens': 1},
            }).encode('utf-8'))),
        ]
        for label, bad_transport in error_cases:
            with self.subTest(error=label), tempfile.TemporaryDirectory() as tmp:
                err_client = self._make_client(tmp, transport=bad_transport)
                self.assertIsNone(jev.classify_filer(jpm['item1'], client=err_client))

        # Model or URL override is refused before transport.
        with tempfile.TemporaryDirectory() as tmp:
            guarded = self._make_client(tmp, transport=transport)
            before = len(transport.requests)
            self.assertIsNone(guarded.decide({'x': 1}, jev.SCOPE_QUESTIONS, model='openai/gpt-6'))
            self.assertIsNone(guarded.decide({'x': 1}, jev.SCOPE_QUESTIONS, url='https://example.com/decisions'))
            self.assertEqual(len(transport.requests), before)

    def test_key_never_appears_in_logs_exceptions_repr_or_saved_files(self):
        secret = 'sk-or-v1-TOP-SECRET-DO-NOT-LEAK-424242'
        jpm = self.fixture['scope']['JPM']

        log_stream = io.StringIO()
        handler = logging.StreamHandler(log_stream)
        handler.setLevel(logging.DEBUG)
        jev_logger = logging.getLogger('investmentideas.jev')
        old_level = jev_logger.level
        jev_logger.setLevel(logging.DEBUG)
        jev_logger.addHandler(handler)
        self.addCleanup(lambda: (jev_logger.removeHandler(handler), jev_logger.setLevel(old_level)))

        with tempfile.TemporaryDirectory() as tmp:
            # 1. Successful call whose upstream response tries to echo the secret in an extra field.
            def echoing_success(request, timeout=60):
                body = copy.deepcopy(jpm['response'])
                body['debug_echo'] = f'Bearer {secret}'
                body['model'] = f'bad model {secret}'
                return io.BytesIO(json.dumps(body).encode('utf-8'))

            client = self._make_client(tmp, key=secret, transport=echoing_success)
            self.assertNotIn(secret, repr(client))
            self.assertNotIn(secret, str(client))
            self.assertNotIn(secret, json.dumps(client.__dict__, default=str))

            res = jev.classify_filer(jpm['item1'], client=client, company=jpm['company'])
            self.assertEqual(res['category'], 'bank')

            # 2. HTTP error and transport error whose exception messages and bodies echo the secret.
            def echoing_http_error(request, timeout=60):
                raise HTTPError(
                    request.full_url,
                    502,
                    f'upstream echoed {secret}',
                    {'X-Echo': secret},
                    io.BytesIO(f'{{"error":"invalid key {secret}"}}'.encode('utf-8')),
                )

            def echoing_runtime_error(request, timeout=60):
                raise RuntimeError(f'connection failed with header Authorization: Bearer {secret}')

            client_http = self._make_client(tmp, key=secret, transport=echoing_http_error)
            self.assertIsNone(jev.classify_filer('Second public Item 1 text.', client=client_http))

            client_rt = self._make_client(tmp, key=secret, transport=echoing_runtime_error)
            self.assertIsNone(jev.classify_filer('Third public Item 1 text.', client=client_rt))

            # 3. Constructor validation exceptions never include the key.
            with patch.dict('os.environ', {jev.API_KEY_ENV: secret}):
                with self.assertRaises(ValueError) as bad_cap:
                    jev.JevClient(tmp, spend_cap=-1.0)
                self.assertNotIn(secret, str(bad_cap.exception))

            # Check logs and every file saved in cache_dir.
            self.assertNotIn(secret, log_stream.getvalue())
            saved_files = [p for p in Path(tmp).rglob('*') if p.is_file()]
            self.assertTrue(saved_files)
            for file_path in saved_files:
                content = file_path.read_text(encoding='utf-8')
                self.assertNotIn(secret, content, f'Secret leaked into {file_path}')

    def test_size_limits_refuse_oversized_inputs_before_transport(self):
        transport = FakeJevTransport(self.fixture)
        base_row = self.fixture['lines']['0-0']['row']

        with tempfile.TemporaryDirectory() as tmp:
            client = self._make_client(tmp, transport=transport)

            # Oversized business_text (> 32 KB UTF-8).
            huge_text = 'Item 1. Business. ' * 2500
            self.assertGreater(len(huge_text.encode('utf-8')), jev.MAX_BUSINESS_BYTES)
            self.assertIsNone(jev.classify_filer(huge_text, client=client))
            self.assertEqual(client.last_status, 'size_refused')

            # Oversized company name (> 512 B UTF-8).
            self.assertIsNone(jev.classify_filer('Valid Item 1 opening.', client=client, company='C' * 600))
            self.assertEqual(client.last_status, 'size_refused')

            # Oversized row label (> 2 KB UTF-8) in a batch refuses the entire batch before any call.
            oversized_row = dict(base_row, label='L' * (jev.MAX_ROW_FIELD_BYTES + 10))
            self.assertIsNone(jev.map_statement_rows([base_row, oversized_row], client=client))
            self.assertEqual(client.last_status, 'size_refused')

            # Too many rows (> MAX_ROWS).
            self.assertIsNone(jev.map_statement_rows([base_row] * (jev.MAX_ROWS + 1), client=client))
            self.assertEqual(client.last_status, 'size_refused')

            # Direct state over MAX_STATE_BYTES.
            self.assertIsNone(client.decide({'blob': 'x' * (jev.MAX_STATE_BYTES + 1)}, jev.SCOPE_QUESTIONS))
            self.assertEqual(client.last_status, 'size_refused')

            # Zero requests sent and zero dollars reserved across all size refusals.
            self.assertEqual(transport.requests, [])
            self.assertEqual(client.spent, 0.0)

    def test_default_transport_uses_sec_http_redirect_boundary_without_leaking_sec_contact(self):
        jpm = self.fixture['scope']['JPM']
        opener = MagicMock()
        opener.open.return_value = io.BytesIO(json.dumps(jpm['response']).encode('utf-8'))

        with tempfile.TemporaryDirectory() as tmp, \
                sec_http.sec_contact_scope('analyst@example.com'), \
                patch.object(sec_http, 'build_opener', return_value=opener) as build_mock:
            client = self._make_client(tmp, transport=None)
            res = jev.classify_filer(jpm['item1'], client=client, company=jpm['company'])
            self.assertEqual(res['category'], 'bank')
            boundary = build_mock.call_args.args[0]
            self.assertTrue(boundary.authenticated)
            self.assertEqual(boundary.allowed_hosts, frozenset({'openrouter.ai'}))
            sent_request = opener.open.call_args.args[0]
            self.assertNotIn('analyst@example.com', sent_request.get_header('User-agent'))

    def test_corrupt_cache_entry_is_ignored_and_replaced(self):
        transport = FakeJevTransport(self.fixture)
        jpm = self.fixture['scope']['JPM']
        with tempfile.TemporaryDirectory() as tmp:
            cache_file = Path(tmp) / 'responses' / f"{jpm['request_sha256']}.json"
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text('{broken-cache', encoding='utf-8')

            client = self._make_client(tmp, transport=transport)
            res = jev.classify_filer(jpm['item1'], client=client, company=jpm['company'])
            self.assertEqual(res['category'], 'bank')
            self.assertEqual(len(transport.requests), 1)
            # Re-written cache entry is now valid JSON and reused on the next call.
            self.assertEqual(
                jev.classify_filer(jpm['item1'], client=client, company=jpm['company']),
                res,
            )
            self.assertEqual(len(transport.requests), 1)

    def test_empty_and_malformed_inputs_return_none_or_empty_without_requests(self):
        transport = FakeJevTransport(self.fixture)
        with tempfile.TemporaryDirectory() as tmp:
            client = self._make_client(tmp, transport=transport)
            self.assertEqual(jev.map_statement_rows([], client=client), [])
            for bad_text in ('', '   \n\t  ', 123, ['text']):
                self.assertIsNone(jev.classify_filer(bad_text, client=client))
            for bad_rows in ('not-a-sequence', {'label': 'x'}, [{'label': ''}], [{'label': 123}], [123]):
                self.assertIsNone(jev.map_statement_rows(bad_rows, client=client))
            self.assertEqual(transport.requests, [])
            self.assertEqual(client.spent, 0.0)

    def test_concurrent_calls_cannot_exceed_spend_cap(self):
        jpm = self.fixture['scope']['JPM']
        barrier = threading.Barrier(2)
        sent = []
        sent_lock = threading.Lock()

        def slow_transport(request, timeout=60):
            with sent_lock:
                sent.append(request)
            try:
                barrier.wait(timeout=0.05)
            except threading.BrokenBarrierError:
                pass
            return io.BytesIO(json.dumps(jpm['response']).encode('utf-8'))

        with tempfile.TemporaryDirectory() as tmp:
            # Cap allows at most two JPM-sized reservations (~0.000101 each) out of four concurrent distinct calls.
            client = self._make_client(tmp, spend_cap=0.00021, transport=slow_transport)
            inputs = [f"{jpm['item1']} [{i}]" for i in range(4)]
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(lambda text: jev.classify_filer(text, client=client), inputs))
            self.assertLessEqual(len(sent), 2)
            self.assertEqual(sum(1 for r in results if r is not None), len(sent))
            self.assertLessEqual(client.spent, client.spend_cap)


if __name__ == '__main__':
    unittest.main()
