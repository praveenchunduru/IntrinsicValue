"""Exercise the invitation boundary, a real worker crash and named resume without paid APIs."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from tests.public_runner import test_public_memos as web
from tools import hosted_memo, memo_worker, public_memos


def _offline_child():
    """Use the pipeline's offline fixtures in each fresh Python interpreter."""
    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    from tests.public_runner import test_full_pipeline as flow
    from investmentideas import pipeline

    def deny_network(event, args):
        if event == 'socket.connect':
            raise AssertionError('A release test must stay offline')
    sys.addaudithook(deny_network)
    fixture = flow.FullPipelineTests()
    fixture.setUp()
    original = flow.FakeRouter.complete

    def complete(router, stage, *args, **kwargs):
        if stage == 'web_challenge' and not resumed:
            os._exit(37)
        result = original(router, stage, *args, **kwargs)
        router.ledger[-1]['usage'] = {'cost': .01}
        return result

    def offline(ticker, key, budget, directory, resume=None):
        nonlocal resumed
        resumed = resume
        assert key == web.KEY and ticker == 'MSFT'
        assert not any(k.startswith('MEMO_') for k in os.environ)
        # Keep the actual checkpoint, stage cache, ledger, locks and identity.
        return pipeline.run(ticker, key, directory=directory, resume=resume, budget=budget, memo=True, report=False)

    resumed = None
    with patch.object(flow.FakeRouter, 'complete', complete), patch.object(hosted_memo, '_research', offline):
        memo_worker.main()


def checkpoint(directory, hold=False):
    folder = web.finished_run(Path(directory) / 'MSFT' / ('full-' + '1' * 16), complete=False)
    path = folder / 'state.json'
    state = json.loads(path.read_text())
    state['ledger'] = json.loads((folder / 'usage.json').read_text())[:2 if hold else 1]
    path.write_text(json.dumps(state))
    return folder


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.exchange = Mock(return_value=web.KEY)
        self.check = Mock(return_value=web.short_lived_key())
        self.publish = Mock(side_effect=lambda folder, ticker, *a, **kw: public_memos.reviewed_bundle(folder, ticker)[0])
        self.helper = web.HostedFlowTests()

    def server(self, **kwargs):
        return web.web_worker(self.directory, exchange=self.exchange, key_check=self.check,
                              publish=self.publish, **kwargs)

    def test_killed_child_resumes_real_stage_cache_with_one_exchange(self):
        launch = subprocess.run
        attempts = []

        def spawn(argv, **options):
            self.assertEqual(argv[1:], ['-m', 'tools.memo_worker'])
            self.assertNotIn(web.KEY, repr(argv) + repr(options['env']))
            self.assertEqual(options['stderr'], subprocess.DEVNULL)
            data = json.loads(options['input'])
            attempts.append((data['resume'], data['budget']))
            return launch([argv[0], '-c',
                           'from tests.public_runner.test_worker_recovery import _offline_child; _offline_child()'],
                          **options)

        with patch.object(memo_worker.subprocess, 'run', spawn), self.server() as request:
            self.helper.authorize(request)
            result = self.helper.result(request)
            self.assertEqual(len(attempts), 2, result)
            path, = self.directory.glob('invitation-*/research/MSFT/full-*/state.json')
            self.assertEqual(attempts, [(None, 10), (path.parent.name, 10)])
            state = json.loads(path.read_text())
            stages = [r['stage'] for r in state['ledger']]
            self.assertEqual(stages.count('web_business'), 1)
            self.assertEqual(stages.count('web_challenge'), 1)
            self.assertIn('review_0', stages)
            self.assertTrue(state['complete'])
            self.assertAlmostEqual(result['costs']['totals']['known_usage_cost_usd'], .01 * len(stages))
            self.assertEqual(result['status'], 'stopped')  # No reviewed report in this memo-only fixture.
            self.publish.assert_not_called()
            self.exchange.assert_called_once()
            self.assertEqual(self.check.call_count, 2)
            for file in self.directory.rglob('*'):
                if file.is_file():
                    self.assertNotIn(web.KEY.encode(), file.read_bytes(), file.name)

    def test_continue_after_fix_uses_original_key_and_accounts_for_hold(self):
        self.check.side_effect = [web.short_lived_key(), dict(web.short_lived_key(), limit_remaining=8)]
        calls = []

        def research(ticker, key, budget, directory, resume=None):
            self.assertEqual(key, web.KEY)
            calls.append((budget, resume))
            if not resume:
                checkpoint(directory, hold=True)
                raise memo_worker.WorkerExited()
            return web.finished_run(Path(directory) / ticker / resume)

        with self.server(research=research) as request:
            self.helper.authorize(request)
            paused = self.helper.result(request)
            self.assertEqual(calls, [(10, None)])  # Unsettled charge prevents automatic retry.
            self.assertTrue(paused['can_continue'])
            self.assertEqual(paused['remaining'], 9.33)
            self.assertEqual(request('/continue', method='POST')[0], 403)
            self.assertEqual(request('/continue', method='POST', authorized=True)[0], 202)
            self.assertEqual(request('/continue', method='POST', authorized=True)[0], 409)
            self.assertEqual(self.helper.result(request)['status'], 'complete')
            self.assertEqual(calls, [(10, None), (8.67, 'full-' + '1' * 16)])
            self.exchange.assert_called_once()
            self.publish.assert_called_once()

    def test_second_crash_stops_and_restart_forgets_the_credential(self):
        def crash(ticker, key, budget, directory, resume=None):
            if not resume:
                checkpoint(directory)
            raise memo_worker.WorkerExited()

        research = Mock(side_effect=crash)
        with self.server(research=research) as request:
            self.helper.authorize(request)
            paused = self.helper.result(request)
            self.assertTrue(paused['can_continue'])
            self.assertEqual(research.call_count, 2)
            self.assertNotIn(web.KEY, json.dumps(paused))
        with self.server(research=research) as request:
            restored = self.helper.result(request)
            self.assertFalse(restored['can_continue'])
            self.assertEqual(restored['remaining'], 9.58)
            self.assertEqual(request('/continue', method='POST', authorized=True)[0], 409)
            self.assertEqual(research.call_count, 2)
            self.exchange.assert_called_once()

    def test_normal_failure_expiry_and_changed_checkpoint_do_not_auto_retry(self):
        def stop(ticker, key, budget, directory):
            checkpoint(directory)
            raise RuntimeError(web.KEY)

        with self.server(research=stop) as request:
            self.helper.authorize(request)
            self.assertTrue(self.helper.result(request)['can_continue'])
            with patch.object(hosted_memo, 'monotonic', return_value=float('inf')):
                self.assertEqual(request('/continue', method='POST', authorized=True)[0], 409)
            path, = self.directory.glob('invitation-*/research/MSFT/full-*/state.json')
            saved = json.loads(path.read_text())
            saved['ledger'].clear()
            path.write_text(json.dumps(saved))
            self.assertEqual(request('/continue', method='POST', authorized=True)[0], 409)
            self.check.assert_called_once()
            self.publish.assert_not_called()

    def test_budget_failure_does_not_offer_another_key(self):
        def over_budget(ticker, key, budget, directory):
            checkpoint(directory)
            raise hosted_memo.core.BudgetExceeded('private details')

        with self.server(research=over_budget) as request:
            self.helper.authorize(request)
            result = self.helper.result(request)
            self.assertNotIn('resume_ticker', result)
            self.assertIn('approved allowance', result['message'])
            self.assertEqual(request('/continue', method='POST', authorized=True)[0], 409)
            self.assertEqual(request('/resume', method='POST', authorized=True,
                                     payload={'ticker': 'MSFT', 'approved': True})[0], 409)

    def test_worker_rechecks_expiration_before_restarting(self):
        self.check.side_effect = [web.short_lived_key(), dict(web.short_lived_key(), expires_at='2020-01-01T00:00:00Z')]

        def crash(ticker, key, budget, directory):
            checkpoint(directory)
            raise memo_worker.WorkerExited()

        research = Mock(side_effect=crash)
        with self.server(research=research) as request:
            self.helper.authorize(request)
            result = self.helper.result(request)
            self.assertFalse(result['can_continue'])
            self.assertEqual(result['remaining'], 9.58)
            research.assert_called_once()
            self.exchange.assert_called_once()
            self.publish.assert_not_called()
