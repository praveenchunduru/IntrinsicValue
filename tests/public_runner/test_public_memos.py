import base64
from contextlib import contextmanager
import hashlib
from http.client import HTTPConnection
import io
import json
from pathlib import Path
import tempfile
from threading import Thread
from time import monotonic, sleep
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from tools import hosted_memo, public_memos


BODY = b'# MSFT\n\nReviewed against the public filings.\n'
ORIGIN = 'https://memo.example.org'
INVITATION = 'test_private_invitation_' + 'x' * 32
APP_TOKEN = 'ghs_fixtureapp'
KEY = 'sk-or-fixture-key'
CONTACT = 'service@example.org'


def finished_run(folder, *, body=BODY, complete=True):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'memo.md').write_bytes(body)
    (folder / 'usage.json').write_text('[{"internal":"never publish"}]')
    (folder / 'run-identity.json').write_text('{"started_at":"2026-12-10T02:00:00+00:00"}')
    (folder / 'state.json').write_text(json.dumps({
        'ticker': 'MSFT',
        'complete': complete,
        'quality_status': 'reviewed_draft',
        'completed_artifact_hashes': {'memo.md': hashlib.sha256(body).hexdigest()},
    }))
    return folder


class Response(io.BytesIO):
    def __init__(self, body=b'{}', status=201):
        super().__init__(body)
        self.status = status


class ArchiveTests(unittest.TestCase):
    def test_publish_only_reviewed_text_under_the_app_identity(self):
        opener = Mock(return_value=Response())
        with tempfile.TemporaryDirectory() as temp:
            folder = finished_run(Path(temp))
            path = public_memos.publish_completed_memo(folder, 'MSFT', APP_TOKEN, opener=opener)
        request = opener.call_args.args[0]
        self.assertTrue(path.startswith('documents/memos/MSFT/2026-12-10-'))
        self.assertTrue(request.full_url.endswith('/contents/' + path))
        self.assertEqual(request.get_method(), 'PUT')
        payload = json.loads(request.data)
        self.assertEqual(set(payload), {'message', 'content', 'branch'})
        self.assertEqual(base64.b64decode(payload['content']), BODY)
        self.assertNotIn(APP_TOKEN, request.data.decode())

    def test_retry_accepts_an_already_committed_identical_blob(self):
        conflict = HTTPError('https://api.github.com', 422, 'exists', {}, None)
        digest = hashlib.sha1(b'blob ' + str(len(BODY)).encode() + b'\0' + BODY).hexdigest()
        found = Response(json.dumps({'sha': digest}).encode(), status=200)
        opener = Mock(side_effect=[conflict, found])
        with tempfile.TemporaryDirectory() as temp:
            path = public_memos.publish_completed_memo(finished_run(Path(temp)), 'MSFT', APP_TOKEN, opener=opener)
        retry = opener.call_args.args[0]
        self.assertEqual(retry.get_method(), 'GET')
        self.assertTrue(retry.full_url.endswith(path + '?ref=main'))

    def test_incomplete_edited_and_private_memos_never_reach_github(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            incomplete = finished_run(root / 'incomplete', complete=False)
            edited = finished_run(root / 'edited')
            (edited / 'memo.md').write_bytes(BODY + b'Changed after review.')
            contact = finished_run(root / 'contact', body=BODY + CONTACT.encode())
            secret = finished_run(root / 'secret', body=BODY + KEY.encode())
            opener = Mock()
            for folder in (incomplete, edited, contact, secret):
                with self.subTest(folder=folder.name), self.assertRaises(public_memos.ArchiveError):
                    public_memos.publish_completed_memo(folder, 'MSFT', APP_TOKEN, opener=opener)
            opener.assert_not_called()


@contextmanager
def web_worker(directory, **settings):
    server = hosted_memo.create_server(
        address=('127.0.0.1', 0), origin=ORIGIN, invitation=INVITATION, budget=10,
        directory=directory, sec_contact=CONTACT, app_token=APP_TOKEN, **settings,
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
    def test_invited_request_batches_consent_oauth_review_and_publication(self):
        exchange = Mock(return_value=KEY)
        research = Mock(side_effect=lambda ticker, key, cap, directory: finished_run(Path(directory)))
        opener = Mock(return_value=Response())

        def publish(*args, **kwargs):
            return public_memos.publish_completed_memo(*args, opener=opener, **kwargs)

        with tempfile.TemporaryDirectory() as temp, web_worker(
            temp, exchange=exchange, key_check=Mock(return_value={'limit_remaining': 10}),
            research=research, publish=publish,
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
            denied = dict(approved, approved=False)
            self.assertEqual(request('/start', method='POST', authorized=True, payload=denied)[0], 400)
            code, content, _ = request('/start', method='POST', authorized=True, payload=approved)
            self.assertEqual(code, 200)
            auth = urlsplit(json.loads(content)['url'])
            self.assertEqual(auth.netloc, 'openrouter.ai')
            parameters = parse_qs(auth.query)
            self.assertEqual(parameters['limit'], ['10'])
            self.assertEqual(parameters['code_challenge_method'], ['S256'])
            callback = urlsplit(parameters['callback_url'][0]).path + '?code=one-time-code'
            research.assert_not_called()
            self.assertEqual(request(callback)[0], 303)
            self.assertEqual(request(callback)[0], 403)
            deadline = monotonic() + 5
            while monotonic() < deadline:
                status = json.loads(request('/status', authorized=True)[1])
                if status['status'] not in ('pending', 'running'):
                    break
                sleep(0.01)
            self.assertEqual(status['status'], 'complete')
            self.assertIn('/documents/memos/MSFT/', status['url'])
            self.assertNotIn(KEY, json.dumps(status))
            self.assertNotIn(CONTACT, json.dumps(status))
            research.assert_called_once()
            opener.assert_called_once()
            verifier = exchange.call_args.args[1]
            digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
            self.assertEqual(parameters['code_challenge'], [digest])
