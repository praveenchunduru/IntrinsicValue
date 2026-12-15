"""Offline checks for the separate, manually dispatched validation workflow."""
from contextlib import ExitStack, redirect_stdout, redirect_stderr
from datetime import datetime, timedelta, timezone
import io
import sys
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from tools import private_validation as v


class PrivateTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.data = dict(limit=20, usage=0, limit_remaining=20, limit_reset=None, is_management_key=False,
                         expires_at=(self.now + timedelta(hours=20)).isoformat())
        self.env = {'GITHUB_REPOSITORY': v.REPO, 'GITHUB_REF': 'refs/heads/main',
                    'GITHUB_ACTOR': v.REPO.split('/')[0], 'GITHUB_EVENT_NAME': 'workflow_dispatch',
                    'GITHUB_RUN_ATTEMPT': '1'}

    def test_missing_limits_renewals_expiry_and_reuse(self):
        self.assertEqual(v.allowance(self.data, self.now), 20)
        for change in (dict(limit=21), dict(limit=None), dict(limit_reset='monthly'), dict(limit_remaining=-2),
                       dict(usage=0.01), dict(byok_usage=1), dict(limit_remaining=True), dict(limit=float('nan')),
                       dict(expires_at=self.now.isoformat()), dict(is_management_key=True),
                       dict(expires_at=(self.now + timedelta(days=2)).isoformat())):
            with self.subTest(change=change), self.assertRaises(ValueError):
                v.allowance(dict(self.data, **change), self.now)
        for key in self.data:
            with self.assertRaises(KeyError):
                v.allowance({k: x for k, x in self.data.items() if k != key}, self.now)

    def test_wrong_trigger_actor_ref_and_rerun_stop(self):
        for field in self.env:
            with patch.dict(os.environ, dict(self.env, **{field: 'other'}), clear=True):
                self.assertEqual(v.main(), 2)

    def test_wrong_main_or_missing_attempt(self):
        sha = 'a' * 40
        run = dict(id=1, run_attempt=1, head_sha=sha, head_branch='main', event='push',
                   path=v.WORKFLOW, status='completed', conclusion='success')
        runs = {'total_count': 1, 'workflow_runs': [run]}
        jobs = {'total_count': len(v.JOBS), 'jobs': [dict(name=n, status='completed', conclusion='success',
                                                          run_id=1, run_attempt=1) for n in v.JOBS]}
        self.assertTrue(v.verified_push(sha, sha, runs, jobs))
        self.assertFalse(v.verified_push(sha, 'b' * 40, runs, jobs))
        jobs['jobs'][0]['run_attempt'] = 2
        self.assertFalse(v.verified_push(sha, sha, runs, jobs))
        jobs['jobs'].pop(0)
        self.assertFalse(v.verified_push(sha, sha, runs, jobs))

    def test_free_cli_collection_is_reused_before_any_generation(self):
        """Run real CLI and resume code. Stop at the first synthetic completion with sockets disabled."""
        from investmentideas import __main__ as cli, report_stage
        from tools import offline_e2e
        if __package__:
            from .test_budget_workflow import FullContractTransport
        else:
            from test_budget_workflow import FullContractTransport

        class DispatchIntercepted(Exception):
            pass

        fixture = FullContractTransport()
        docs = offline_e2e._with_scope(dict(dossier={'cik': 320193, 'ticker': 'AAPL', 'documents': []},
                                           history=Path(__file__).parent / 'fixtures/workbook/AAPL/history.json.gz'))
        collector = report_stage.SavedCollector(docs)

        def transport(url, **kwargs):
            if url == v.preflight.KEY_URL:
                return {'data': self.data}
            if url.endswith('/models'):
                return fixture.transport(url, **kwargs)
            if url.endswith('/chat/completions'):
                raise DispatchIntercepted()
            raise AssertionError('unmocked service')

        def free_command(command, **kwargs):
            self.assertEqual(command[:3], [sys.executable, '-m', 'intrinsicvalue'])
            self.assertIn('--dry-run', command)
            self.assertNotIn('OPENROUTER_API_KEY', os.environ)
            with patch.object(sys, 'argv', command[2:]), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                cli.main()

        with ExitStack() as stack:
            root = Path(stack.enter_context(tempfile.TemporaryDirectory())) / 'checked'
            stack.enter_context(patch.dict(os.environ, {'SEC_CONTACT_EMAIL': 'fixture@example.org'}, clear=True))
            stack.enter_context(patch('socket.socket.connect', side_effect=AssertionError('network')))
            collected = stack.enter_context(fixture.installed())
            stack.enter_context(patch.object(report_stage, 'Collector', return_value=collector))
            service = stack.enter_context(patch.object(v.core, 'request_json', side_effect=transport))
            with patch.object(v, 'seal'), patch.object(v.subprocess, 'run', side_effect=free_command):
                folder = v.dry_run(root, 'AAPL', b'fixture')
            service.assert_not_called()
            state = v.acceptance._read(folder / 'state.json')
            self.assertEqual(state['outputs'], {'memo': True, 'report': True})
            self.assertTrue(state['report']['collected_before_plan'])
            os.environ['OPENROUTER_API_KEY'] = 'synthetic-only'
            with self.assertRaises(DispatchIntercepted):
                v.paid(root, 'AAPL')
            self.assertEqual(collected.call_count, 1)
            self.assertNotIn('OPENROUTER_API_KEY', os.environ)
            self.assertEqual(list((root / 'AAPL').glob('full-*')), [folder])
            self.assertEqual(len(v.acceptance._read(folder / 'state.json')['ledger']), 1)
            with self.assertRaises(ValueError):
                v.zero_spend_folder(root, 'AAPL')

    def test_malformed_budget_stops_before_the_research_process(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
                'OPENROUTER_API_KEY': 'fixture', 'SEC_CONTACT_EMAIL': 'fixture@example.org'}, clear=True), \
                patch.object(v.core, 'request_json', return_value={'data': dict(self.data, limit=30)}), \
                patch.object(v.pipeline, 'run') as run:
            folder = Path(directory) / 'KO' / 'full-example'
            folder.mkdir(parents=True)
            for name, obj in [('state', dict(ticker='KO', ledger=[], evidence_collected=True)), ('usage', []),
                              ('reported-inputs', {})]:
                (folder / (name + '.json')).write_text(json.dumps(obj))
            with self.assertRaises(ValueError):
                v.paid(Path(directory), 'KO')
            run.assert_not_called()
            self.assertNotIn('OPENROUTER_API_KEY', os.environ)
            (folder / 'usage.json').write_text('[{}]')
            with self.assertRaises(ValueError):
                v.zero_spend_folder(Path(directory), 'KO')

    @unittest.skipUnless(shutil.which('openssl'), 'requires the CLI used on the Ubuntu validation runner')
    def test_recover_authenticated_checkpoint_and_detect_change(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            raw = path / 'run'
            raw.mkdir()
            marker = b'This is the synthetic research checkpoint.'
            (raw / 'state.json').write_bytes(marker)
            cert, key, sealed = path / 'cert.der', path / 'secret.pem', path / 'checkpoint.cms'
            subprocess.run(['openssl', 'req', '-x509', '-nodes', '-newkey', 'rsa:2048', '-days', '1',
                            '-subj', '/CN=offline-test', '-keyout', str(key), '-outform', 'DER',
                            '-out', str(cert)], check=True, capture_output=True)
            v.seal(raw, cert.read_bytes(), sealed)
            self.assertNotIn(marker, sealed.read_bytes())
            command = ['openssl', 'cms', '-decrypt', '-binary', '-inform', 'DER', '-inkey', str(key),
                       '-in', str(sealed), '-out', str(path / 'decoded.tar.gz')]
            subprocess.run(command, check=True, capture_output=True)
            with tarfile.open(path / 'decoded.tar.gz') as tar:
                self.assertEqual(tar.getnames(), ['state.json'])
                self.assertEqual(tar.extractfile('state.json').read(), marker)
            changed = bytearray(sealed.read_bytes())
            changed[-1] ^= 1
            sealed.write_bytes(changed)
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
            (raw / 'unrelated').symlink_to(key)
            with self.assertRaises(ValueError):
                v.seal(raw, cert.read_bytes(), sealed)

    def test_only_manual_path_can_reference_provider_secret(self):
        root = Path(__file__).resolve().parents[2] / '.github' / 'workflows'
        normal = (root / 'public-runner.yml').read_text()
        self.assertNotIn('secrets.', normal)
        workflow = (root / 'private-validation.yml').read_text()
        self.assertNotIn('pull_request', workflow)
        self.assertIn('environment: intrinsicvalue-live', workflow)
        self.assertIn('workflow_dispatch:', workflow)
        self.assertIn('default: free-only', workflow)
        self.assertEqual(workflow.count('secrets.OPENROUTER_API_KEY'), 1)
        self.assertLess(workflow.index('steps.dry.outcome'), workflow.index('secrets.OPENROUTER_API_KEY'))
        self.assertIn('runner.temp }}/checkpoint.cms', workflow)
        self.assertNotIn('contents: write', workflow)
