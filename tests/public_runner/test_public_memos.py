import base64
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
from http.client import HTTPConnection
import io
import json
from pathlib import Path
import tempfile
from threading import Thread
from time import monotonic, sleep
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

from investmentideas import xlsx
from tools import hosted_memo, public_memos


BODY = b'# MSFT\n\nReviewed against the public filings.\n'
ORIGIN = 'https://memo.example.org'
INVITATION = 'test_private_invitation_' + 'x' * 32
APP_TOKEN = 'ghs_fixtureapp'
KEY = 'sk-or-v1-' + 'ab' * 32
CONTACT = 'service@example.org'


def short_lived_key():
    expires = datetime.now(timezone.utc) + timedelta(days=1)
    return {'limit_remaining': 10, 'expires_at': expires.isoformat(timespec='milliseconds').replace('+00:00', 'Z')}


def finished_run(folder, *, body=BODY, complete=True, workbook_creator='IntrinsicValue', pdf=True):
    folder.mkdir(parents=True, exist_ok=True)
    workbook = xlsx.Workbook()
    workbook.properties.creator = workbook_creator
    workbook.save(folder / 'model.xlsx')
    (folder / 'memo.md').write_bytes(body)
    (folder / 'report.md').write_bytes(BODY)
    (folder / 'report.html').write_text('<!doctype html><title>MSFT</title><h1>Research</h1>')
    if pdf:
        (folder / 'report.pdf').write_bytes(b'%PDF-1.4\n/Title (MSFT)\n%%EOF')
    (folder / 'usage.json').write_text(json.dumps([
        {'stage': 'valuation_plan', 'status': 'complete', 'model': 'example/writer',
         'usage': {'cost': .42}, 'charged_or_reserved_usd': .42},
        {'stage': 'report_review_0', 'status': 'uncertain', 'model': 'example/reviewer',
         'charged_or_reserved_usd': .25, 'internal': 'never publish'},
    ]))
    (folder / 'run-identity.json').write_text('{"started_at":"2026-12-10T02:00:00+00:00"}')
    paths = public_memos.REQUIRED + public_memos.OPTIONAL
    (folder / 'state.json').write_text(json.dumps({
        'ticker': 'MSFT',
        'complete': complete,
        'quality_status': 'reviewed_draft',
        'report_final': complete,
        'report': {'status': 'reviewed', 'final': complete, 'open_findings': [],
                   'model': {'status': 'built', 'master': 'OK', 'engine': 'OK'}},
        'completed_artifact_hashes': {
            name: hashlib.sha256((folder / name).read_bytes()).hexdigest() if (folder / name).exists() else None
            for name in paths
        },
    }))
    return folder


def interrupted_job(directory, *, recoverable=True, **package):
    digest = hashlib.sha256(INVITATION.encode()).hexdigest()
    invite = Path(directory) / ('invitation-' + digest)
    folder = finished_run(invite / 'research' / 'MSFT' / 'full-fixture', **package)
    receipt = {'status': 'running', 'ticker': 'MSFT', 'message': 'Preparing'}
    if recoverable:
        receipt['can_recover_archive'] = True
    (invite / 'job.json').write_text(json.dumps(receipt))
    return folder


class FakeGitHub:
    """A Git ref that changes only when the final non-forced update succeeds."""
    def __init__(self, *, conflict=False, writable=True):
        self.requests = []
        self.blobs = {}
        self.entries = []
        self.public_files = {}
        self.conflict = conflict
        self.writable = writable

    def __call__(self, request, timeout):
        route = urlsplit(request.full_url).path.split('/IntrinsicValue', 1)[1]
        verb = request.get_method()
        payload = json.loads(request.data) if request.data else {}
        self.requests.append((verb, route, payload))
        if route == '/git/ref/heads/main':
            result = {'object': {'sha': 'current-head'}}
        elif route == '/git/commits/current-head':
            result = {'tree': {'sha': 'current-tree'}}
        elif route.startswith('/contents/'):
            if not self.public_files:
                raise HTTPError(request.full_url, 404, 'not found', {}, None)
            result = [{'name': name, 'sha': public_memos._blob_sha(content)}
                      for name, content in self.public_files.items()]
        elif route == '/git/blobs':
            if not self.writable:
                raise HTTPError(request.full_url, 403, 'read only', {}, None)
            content = base64.b64decode(payload['content'])
            sha = public_memos._blob_sha(content)
            self.blobs[sha] = content
            result = {'sha': sha}
        elif route == '/git/trees':
            self.entries = payload['tree']
            result = {'sha': 'new-tree'}
        elif route == '/git/commits' and verb == 'POST':
            result = {'sha': 'new-head'}
        elif route == '/git/refs/heads/main' and verb == 'PATCH':
            if self.conflict:
                self.conflict = False
                raise HTTPError(request.full_url, 422, 'moved', {}, None)
            self.public_files = {entry['path'].rsplit('/', 1)[-1]: self.blobs[entry['sha']]
                                 for entry in self.entries}
            result = {'object': {'sha': payload['sha']}}
        else:
            raise AssertionError((verb, route))
        return io.BytesIO(json.dumps(result).encode())


class ArchiveTests(unittest.TestCase):
    def test_a_public_citation_can_have_a_home_path_segment(self):
        with tempfile.TemporaryDirectory() as directory:
            body = BODY + b'Source: https://example.org/home/filings/annual.pdf\n'
            folder = finished_run(Path(directory), body=body)
            _, bundle = public_memos.reviewed_bundle(folder, 'MSFT')
            self.assertEqual(bundle['memo.md'], body)

    def test_publish_all_reviewed_deliverables_in_a_single_commit(self):
        github = FakeGitHub()
        with tempfile.TemporaryDirectory() as temp:
            folder = finished_run(Path(temp))
            path = public_memos.publish_completed_memo(folder, 'MSFT', APP_TOKEN, opener=github)
        self.assertTrue(path.startswith('documents/memos/MSFT/2026-12-10-'))
        self.assertEqual(set(github.public_files), {'memo.md', 'report.md', 'report.html', 'report.pdf', 'model.xlsx'})
        self.assertEqual(github.public_files['memo.md'], BODY)
        self.assertTrue(all(x['path'].startswith(path + '/') for x in github.entries))
        self.assertEqual(github.requests[-1], ('GET', f'/contents/{path}', {}))
        self.assertEqual(github.requests[-2], ('PATCH', '/git/refs/heads/main', {'sha': 'new-head', 'force': False}))
        commits = [payload for verb, route, payload in github.requests if verb == 'POST' and route == '/git/commits']
        self.assertEqual(commits, [{'message': 'Archive MSFT research', 'tree': 'new-tree', 'parents': ['current-head']}])
        with ZipFile(io.BytesIO(github.public_files['model.xlsx'])) as model:
            self.assertIn(b'<dc:creator>IntrinsicValue</dc:creator>', model.read('docProps/core.xml'))
        self.assertNotIn(APP_TOKEN, json.dumps(github.requests))

    def test_missing_post_commit_receipt_retries_without_another_write(self):
        github = FakeGitHub()

        def missing(request, timeout):
            if request.get_method() == 'GET' and '?ref=new-head' in request.full_url:
                return io.BytesIO(b'[]')
            return github(request, timeout)

        with tempfile.TemporaryDirectory() as tmp:
            folder = finished_run(Path(tmp))
            with self.assertRaises(public_memos.ArchiveUnavailable):
                public_memos.publish_completed_memo(folder, 'MSFT', APP_TOKEN, opener=missing)
            github.requests.clear()
            public_memos.publish_completed_memo(folder, 'MSFT', APP_TOKEN, opener=github)
            self.assertTrue(all(method == 'GET' for method, _, _ in github.requests))

    def test_retry_never_exposes_a_partial_package_or_creates_a_duplicate(self):
        github = FakeGitHub(conflict=True)
        with tempfile.TemporaryDirectory() as temp:
            folder = finished_run(Path(temp), pdf=False)
            with self.assertRaises(public_memos.ArchiveUnavailable):
                public_memos.publish_completed_memo(folder, 'MSFT', APP_TOKEN, opener=github)
            self.assertEqual(github.public_files, {})
            path = public_memos.publish_completed_memo(folder, 'MSFT', APP_TOKEN, opener=github)
            self.assertEqual(set(github.public_files), set(public_memos.REQUIRED))
            github.requests.clear()
            self.assertEqual(public_memos.publish_completed_memo(folder, 'MSFT', APP_TOKEN, opener=github), path)
            self.assertTrue(all(method == 'GET' for method, _, _ in github.requests))

    def test_incomplete_edited_and_private_memos_never_reach_github(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            incomplete = finished_run(root / 'incomplete', complete=False)
            edited = finished_run(root / 'edited')
            (edited / 'memo.md').write_bytes(BODY + b'Changed after review.')
            contact = finished_run(root / 'contact', body=BODY + CONTACT.encode())
            secret = finished_run(root / 'secret', body=BODY + KEY.encode())
            embedded_key = finished_run(root / 'embedded-key', body=BODY + ('prefix' + KEY + 'suffix').encode())
            attributed = finished_run(root / 'attributed', workbook_creator='Requester Agent')
            local_path = finished_run(root / 'local-path', body=BODY + b'File location /home/research/source.pdf')
            private_query = finished_run(root / 'private-query',
                                         body=BODY + b'https://example.org/report?file=%2Fhome%2Fresearch%2Fsource.pdf')
            opener = Mock()
            for folder in (incomplete, edited, contact, secret, embedded_key, attributed, local_path, private_query):
                with self.subTest(folder=folder.name), self.assertRaises(public_memos.ArchiveError):
                    public_memos.publish_completed_memo(folder, 'MSFT', APP_TOKEN, opener=opener)
            opener.assert_not_called()


@contextmanager
def web_worker(directory, **settings):
    settings.setdefault('archive_check', Mock())
    server = hosted_memo.create_server(
        address=('127.0.0.1', 0), origin=ORIGIN, invitation=INVITATION, budget=10,
        directory=directory, sec_contact=CONTACT, app_token=settings.pop('app_token', APP_TOKEN), **settings,
    )
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def request(path, *, method='GET', payload=None, authorized=False):
        headers = {'Origin': ORIGIN}
        if authorized:
            headers['Authorization'] = 'Bearer ' + INVITATION
        connection = HTTPConnection('127.0.0.1', server.server_port, timeout=5)
        try:
            connection.request(method, path, body=json.dumps(payload) if payload is not None else None, headers=headers)
            response = connection.getresponse()
            return response.status, response.read(), response.getheader('Location')
        finally:
            connection.close()

    try:
        yield request
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


class HostedFlowTests(unittest.TestCase):
    def authorize(self, request):
        code, body, _ = request('/start', method='POST', authorized=True, payload={'ticker': 'MSFT', 'approved': True})
        self.assertEqual(code, 200, body)
        auth = parse_qs(urlsplit(json.loads(body)['url']).query)
        callback = urlsplit(auth['callback_url'][0]).path + '?code=one-time-code'
        self.assertEqual(request(callback)[0], 303)

    def result(self, request):
        deadline = monotonic() + 5
        while monotonic() < deadline:
            state = json.loads(request('/status', authorized=True)[1])
            if state['status'] not in ('pending', 'running', 'archiving'):
                return state
            sleep(0.01)
        self.fail('The offline worker did not finish')

    def test_live_entry_point_keeps_balanced_full_research_defaults(self):
        with patch.object(hosted_memo.pipeline, 'run') as runner:
            hosted_memo._research('MSFT', KEY, 30, '/run')
        runner.assert_called_once_with('MSFT', KEY, budget=30, directory='/run', profile='balanced', memo=True)
        self.assertEqual(hosted_memo.pipeline.default_plan_samples('balanced'), 3)
        self.assertEqual(hosted_memo.pipeline._outputs(memo=True), {'memo': True, 'report': True})

    def test_invited_request_batches_consent_oauth_review_and_publication(self):
        exchange = Mock(return_value=KEY)
        research = Mock(side_effect=lambda ticker, key, cap, directory: finished_run(Path(directory)))
        github = FakeGitHub()

        def publish(*args, **kwargs):
            return public_memos.publish_completed_memo(*args, opener=github, **kwargs)

        with tempfile.TemporaryDirectory() as temp, web_worker(
            temp, exchange=exchange, key_check=Mock(return_value=short_lived_key()),
            research=research, publish=publish,
            archive_check=lambda token: public_memos.check_archive_access(token, opener=github),
        ) as request:
            page = request('/')[1]
            self.assertNotIn(b'type="email"', page)
            self.assertNotIn(CONTACT.encode(), page)
            self.assertIn(b'public posting', page)
            self.assertEqual(request('/status')[0], 403)
            approved = {'ticker': 'MSFT', 'approved': True}
            self.assertEqual(request('/start', method='POST', payload=approved)[0], 403)
            with_contact = dict(approved, email='person@example.org')
            self.assertEqual(request('/start', method='POST', authorized=True, payload=with_contact)[0], 400)
            attributed = dict(approved, agent='Requester Agent')
            self.assertEqual(request('/start', method='POST', authorized=True, payload=attributed)[0], 400)
            denied = dict(approved, approved=False)
            self.assertEqual(request('/start', method='POST', authorized=True, payload=denied)[0], 400)
            code, content, _ = request('/start', method='POST', authorized=True, payload=approved)
            self.assertEqual(code, 200)
            auth = urlsplit(json.loads(content)['url'])
            self.assertEqual(auth.netloc, 'openrouter.ai')
            parameters = parse_qs(auth.query)
            self.assertEqual(parameters['limit'], ['10'])
            self.assertEqual(parameters['expiration'], ['1-day'])
            self.assertEqual(parameters['code_challenge_method'], ['S256'])
            callback = urlsplit(parameters['callback_url'][0]).path + '?code=one-time-code'
            research.assert_not_called()
            self.assertEqual(request(callback)[0], 303)
            self.assertEqual(request(callback)[0], 403)
            status = self.result(request)
            self.assertEqual(status['status'], 'complete')
            self.assertIn('/documents/memos/MSFT/', status['url'])
            self.assertNotIn(KEY, json.dumps(status))
            self.assertNotIn(CONTACT, json.dumps(status))
            research.assert_called_once()
            self.assertEqual(status['costs']['totals']['request_count'], 2)
            self.assertEqual(status['costs']['totals']['known_usage_cost_usd'], .42)
            self.assertEqual(status['costs']['totals']['retained_estimates_usd'], .25)
            self.assertEqual({row['stage'] for row in status['costs']['by_stage']},
                             {'valuation_plan', 'report_review_0'})
            self.assertNotIn('never publish', json.dumps(status))
            self.assertNotIn('usage.json', github.public_files)
            self.assertEqual(set(github.public_files), set(public_memos.REQUIRED + public_memos.OPTIONAL))
            verifier = exchange.call_args.args[1]
            digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
            self.assertEqual(parameters['code_challenge'], [digest])
            receipt, = Path(temp).glob('invitation-*/job.json')
            self.assertTrue(json.loads(receipt.read_text())['can_recover_archive'])
            self.assertNotIn(KEY, receipt.read_text())

    def test_openrouter_must_confirm_a_short_expiry_before_paid_research(self):
        now = datetime.now(timezone.utc)
        expiries = (None, 'invalid', now.replace(tzinfo=None).isoformat(),
                    (now - timedelta(seconds=1)).isoformat(), (now + timedelta(days=7)).isoformat())
        for expiry in expiries:
            with self.subTest(expiry=expiry), tempfile.TemporaryDirectory() as directory:
                research, publish = Mock(), Mock()
                with web_worker(directory, exchange=Mock(return_value=KEY), research=research, publish=publish,
                                key_check=Mock(return_value={'limit_remaining': 10, 'expires_at': expiry})) as request:
                    self.authorize(request)
                    result = self.result(request)
                    self.assertEqual(result['status'], 'stopped')
                    self.assertIn('expires within one day', result['message'])
                    self.assertNotIn('costs', result)
                research.assert_not_called()
                publish.assert_not_called()

    def test_read_only_archive_stops_before_openrouter_authorization(self):
        github = FakeGitHub(writable=False)
        exchange, research = Mock(), Mock()
        with tempfile.TemporaryDirectory() as directory, web_worker(
                directory, exchange=exchange, research=research,
                archive_check=lambda token: public_memos.check_archive_access(token, opener=github)) as request:
            code, body, _ = request('/start', method='POST', authorized=True, payload={'ticker': 'MSFT', 'approved': True})
            self.assertEqual(code, 503)
            self.assertIn(b'No model calls were made', body)
            self.assertEqual(github.public_files, {})
            exchange.assert_not_called()
            research.assert_not_called()

    def test_upstream_failure_with_no_folder_restores_costs_and_consumes_invitation(self):
        def fail(ticker, key, budget, directory):
            finished_run(Path(directory) / ticker / 'full-fixture', complete=False)
            raise hosted_memo.core.HTTPFailure(500, 'openrouter.ai')

        research = Mock(side_effect=fail)
        exchange = Mock(return_value=KEY)
        settings = dict(exchange=exchange, key_check=Mock(return_value=short_lived_key()), research=research)
        with tempfile.TemporaryDirectory() as directory:
            with web_worker(directory, **settings) as request:
                self.authorize(request)
                before = self.result(request)
                self.assertEqual(before['status'], 'stopped')
                self.assertEqual(before['costs']['totals']['known_usage_cost_usd'], .42)
                self.assertEqual(before['costs']['totals']['retained_estimates_usd'], .25)
            with web_worker(directory, **settings) as request:
                self.assertEqual(self.result(request), before)
                code, _, _ = request('/start', method='POST', authorized=True, payload={'ticker': 'MSFT', 'approved': True})
                self.assertEqual(code, 409)
            receipt, = Path(directory).glob('invitation-*/job.json')
            saved = receipt.read_text()
            for value in (INVITATION, KEY, APP_TOKEN, CONTACT, 'one-time-code', exchange.call_args.args[1]):
                self.assertNotIn(value, saved)
            research.assert_called_once()

    def test_archive_retry_after_restart_uses_a_fresh_credential_and_no_model_calls(self):
        research = Mock(side_effect=lambda ticker, key, cap, directory: finished_run(Path(directory)))
        exchange = Mock(return_value=KEY)
        unavailable = Mock(side_effect=public_memos.ArchiveUnavailable('Archive is down'))
        settings = dict(exchange=exchange, key_check=Mock(return_value=short_lived_key()), research=research)
        github = FakeGitHub()
        publisher = Mock(side_effect=lambda *a, **k: public_memos.publish_completed_memo(*a, opener=github, **k))
        with tempfile.TemporaryDirectory() as directory, patch.object(hosted_memo, 'sleep'):
            with web_worker(directory, publish=unavailable, **settings) as request:
                self.authorize(request)
                self.assertEqual(self.result(request)['status'], 'archive_pending')
            with web_worker(directory, publish=publisher, app_token=lambda: 'ghs_fresh_fixture', **settings) as request:
                self.assertEqual(self.result(request)['status'], 'archive_pending')
                self.assertEqual(request('/archive', method='POST', authorized=True)[0], 202)
                self.assertEqual(self.result(request)['status'], 'complete')
                self.assertEqual(publisher.call_args.args[2], 'ghs_fresh_fixture')
            with web_worker(directory, **settings) as request:
                self.assertEqual(self.result(request)['status'], 'complete')
            research.assert_called_once()
            exchange.assert_called_once()
            self.assertEqual(set(github.public_files), set(public_memos.REQUIRED + public_memos.OPTIONAL))

    def test_restart_during_research_keeps_the_consumed_invitation_and_ledger(self):
        exchange, research = Mock(), Mock()
        with tempfile.TemporaryDirectory() as directory:
            folder = interrupted_job(directory, complete=False)
            usage_path = folder / 'usage.json'
            ledger = json.loads(usage_path.read_text())
            run_path = folder / 'state.json'
            run = json.loads(run_path.read_text())
            run_path.write_text(json.dumps(dict(run, ledger=ledger)))
            # The worker stopped after saving the run and before refreshing the usage export.
            usage_path.write_text(json.dumps(ledger[:1]))
            with web_worker(directory, exchange=exchange, research=research) as request:
                state = self.result(request)
                self.assertEqual(state['status'], 'stopped')
                self.assertIn('restarted during research', state['message'])
                self.assertEqual(state['costs']['totals']['request_count'], 2)
                self.assertEqual(state['costs']['totals']['known_usage_cost_usd'], .42)
                self.assertEqual(state['costs']['totals']['retained_estimates_usd'], .25)
                code, _, _ = request('/start', method='POST', authorized=True, payload={'ticker': 'MSFT', 'approved': True})
                self.assertEqual(code, 409)
            exchange.assert_not_called()
            research.assert_not_called()

    def test_restart_after_review_can_publish_without_running_research_again(self):
        exchange, research, github = Mock(), Mock(), FakeGitHub()
        publisher = Mock(side_effect=lambda *a, **k: public_memos.publish_completed_memo(*a, opener=github, **k))
        with tempfile.TemporaryDirectory() as directory:
            folder = interrupted_job(directory)
            with web_worker(directory, exchange=exchange, research=research, publish=publisher) as request:
                state = self.result(request)
                self.assertEqual(state['status'], 'archive_pending')
                self.assertEqual(state['costs']['totals']['request_count'], 2)
                publisher.assert_not_called()
                self.assertEqual(request('/archive', method='POST', authorized=True)[0], 202)
                self.assertEqual(self.result(request)['status'], 'complete')
            with web_worker(directory, exchange=exchange, research=research, publish=publisher) as request:
                self.assertEqual(self.result(request)['status'], 'complete')
                self.assertEqual(request('/archive', method='POST', authorized=True)[0], 409)
            self.assertEqual(github.public_files, {name: (folder / name).read_bytes()
                                                  for name in public_memos.REQUIRED + public_memos.OPTIONAL})
            publisher.assert_called_once()
        exchange.assert_not_called()
        research.assert_not_called()

    def test_restart_withholds_changed_private_or_unverified_packages(self):
        for kind in ('changed', 'private', 'unverified credential format'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as directory:
                publish = Mock()
                body = BODY + ('prefix' + KEY + 'suffix').encode() if kind == 'private' else BODY
                folder = interrupted_job(directory, recoverable=kind != 'unverified credential format', body=body)
                if kind == 'changed':
                    (folder / 'memo.md').write_bytes(BODY + b'Changed after review.')
                with web_worker(directory, publish=publish) as request:
                    self.assertEqual(self.result(request)['status'], 'stopped')
                    self.assertEqual(request('/archive', method='POST', authorized=True)[0], 409)
                publish.assert_not_called()

    def test_unwritable_invitation_receipt_stops_before_key_exchange(self):
        exchange, research = Mock(), Mock()
        with tempfile.TemporaryDirectory() as directory, web_worker(directory, exchange=exchange, research=research) as request:
            code, data, _ = request('/start', method='POST', authorized=True, payload={'ticker': 'MSFT', 'approved': True})
            self.assertEqual(code, 200)
            auth = parse_qs(urlsplit(json.loads(data)['url']).query)
            callback = urlsplit(auth['callback_url'][0]).path + '?code=one-time-code'
            with patch.object(hosted_memo.core, 'save', side_effect=OSError('fixture disk is unwritable')):
                self.assertEqual(request(callback)[0], 503)
            self.assertFalse(list(Path(directory).glob('invitation-*/job.json')))
            exchange.assert_not_called()
            research.assert_not_called()
