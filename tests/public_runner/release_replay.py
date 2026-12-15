"""Offline release check requiring both Chrome and LibreOffice.

Use python -m tests.public_runner.release_replay. Starts from saved KO forecasts.
The writer and reviewer are deterministic. No production threshold is overridden.
"""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from urllib.parse import parse_qs, urlsplit
from time import monotonic, sleep

from investmentideas import pipeline, report_stage, report_html
from tools import offline_e2e as replay, public_memos
from tests.public_runner import test_public_memos as web


class Revision(replay.FakeCall):
    """Supply long-form layout inputs and force a correction before approval."""

    quote = 'The value turns on whether the operating record supports the forecast carried into the model.'
    correction = 'The value depends on the profit the company can earn after paying for distribution.'

    def __call__(self, name, model, prompt, **kwargs):
        if name.startswith('report_review_'):
            self.reviewed_memo = prompt.split('<<<COMPANION MEMO>>>\n', 1)[1].rsplit('\nREPORT>>>', 1)[0]
        if name == 'report_draft':
            body = super().__call__(name, model, prompt, **kwargs)
            # Distinct paragraphs exercise pagination and text extraction. Only
            # the layout and the edit contract are under test, not investment merit.
            tests = (
                'Compare the changes with the filing before relying on the latest quarter.',
                'Read the cash flow statement alongside the income statement to locate the difference.',
                'Check whether the same relationship holds during a slowdown in demand.',
                'Consider what the customer might do if a competitor offered a lower price.',
                'Look for a change in the mix of products before attributing the difference to price.',
                'Trace what the business must spend to retain customers when contracts expire.',
            )
            for kind, heading in replay.HEADINGS:
                marker = '{#' + kind + '}'
                paragraphs = [
                    f'Consider {heading.lower()} from the perspective of {party}. {question} '
                    f'The effect on {factor} can persist after the initial change in sales. '
                    'Compare the cash payment with the expense recognized over the same period. '
                    'The difference helps explain when higher accounting earnings can translate into cash for owners.'
                    for question, party, factor in zip(tests,
                        ('suppliers', 'distributors', 'employees', 'customers', 'retailers', 'shareholders'),
                        ('working capital', 'inventory', 'unit costs', 'volume', 'gross profit', 'cash generation'))]
                body = body.replace(marker, marker + '\n\n' + '\n\n'.join(paragraphs), 1)
            return body
        scripted = {
            'report_review_0': {'verdict': 'revise', 'findings': [
                {'id': 'F1', 'severity': 'major', 'rule': 'RM5', 'issue': 'Circular argument.',
                 'current_excerpt': self.quote, 'source_refs': [], 'fix': 'Explain what drives profit.'}]},
            'report_finding_check_0': {'checks': [{'id': 'F1', 'upheld': True, 'reason': 'Circular argument.'}]},
            'report_edits_1': {'edits': [{'finding': 'F1', 'quote': self.quote, 'replacement': self.correction}]},
        }
        if name in scripted:
            self.stages.append(name)
            return json.dumps(scripted[name])
        return super().__call__(name, model, prompt, **kwargs)


class ReleaseReplay(unittest.TestCase):
    def research(self, ticker, key, cap, directory):
        folder = Path(directory) / ticker / 'full-fixture'
        folder.mkdir(parents=True)
        root = Path(__file__).with_name('fixtures') / 'report'
        _, paths, documents = replay._fixture_documents(root, ticker)
        replay._copy_run_inputs(paths, folder)
        state = {'ticker': ticker, 'sources': replay._load(folder / 'sources.json'),
                 'outputs': {'report': True, 'memo': False}, 'plan': replay._load(folder / 'assumptions.json'),
                 'plan_peers': [{'ticker': name, 'reason': 'saved peer'} for name in replay.PEERS[ticker]]}
        result = pipeline._evaluate(state['plan'])
        pipeline.save_valuation(folder, state['plan'], result)
        collector = report_stage.SavedCollector(replay._with_scope(documents), directory=replay._directory(ticker))
        report_stage.collect_before_plan(folder, state, ticker, collector=collector)
        call = Revision(folder, ticker)
        record = report_stage.run({
            'folder': folder, 'state': state, 'ticker': ticker, 'plan': state['plan'],
            'result': result, 'call': call, 'strong': replay.WRITER_MODEL,
            'reviewer': replay.REVIEW_MODEL, 'max_revisions': 1, 'collector': collector, 'pdf': True,
            'fonts': False, 'progress': print,
        })
        print('Review stages', call.stages, 'open findings', record['open_findings'])
        self.assertTrue(record['final'], record.get('checks'))
        self.assertIn('report_review_1', call.stages)
        self.assertIn(call.correction, (folder / 'report.md').read_text())
        self.assertGreater(replay._pdf_counts(folder)[0], 1)
        self.assertEqual(replay._workbook_check(folder / 'model.xlsx'),
                         {'evaluator': 'libreoffice', 'master_check': 'OK', 'formula_errors': 0})
        memo = (folder / 'memo.md').read_bytes()
        self.assertEqual(memo, call.reviewed_memo.encode())
        self.assertEqual(hashlib.sha256(memo).hexdigest(), record['reviews'][-1]['memo_sha256'])
        self.assertIn(call.correction, memo.decode())
        self.assertNotIn(call.quote, memo.decode())
        self.assertIn('98th percentile', memo.decode())
        self.assertIn('| Bull | 5.3% | $28.4B | $45.8 | 62.6% |', memo.decode())
        self.assertIn('2027-02-28', memo.decode())
        (folder / 'run-identity.json').write_text('{"started_at":"2026-11-27T00:00:00+00:00"}')
        state.update(complete=True, report_final=record['final'], quality_status='reviewed_draft',
                     completed_artifact_hashes=pipeline._delivered_artifact_hashes(folder, state))
        (folder / 'state.json').write_text(json.dumps(state))
        self.folder = folder
        return folder

    def test_review_print_recalculate_and_retry_publication(self):
        self.assertTrue(report_html.find_chrome())
        self.assertTrue(replay._soffice())
        github = web.FakeGitHub(conflict=True)
        errors = []

        def research(*args):
            try:
                return self.research(*args)
            except Exception as exc:
                errors.append(exc)
                raise

        def publish(*args, **kwargs):
            return public_memos.publish_completed_memo(*args, opener=github, **kwargs)

        with tempfile.TemporaryDirectory() as tmp, web.web_worker(
                tmp, exchange=lambda *args: web.KEY, key_check=lambda key: web.short_lived_key(),
                research=research, publish=publish) as request:
            code, data, _ = request('/start', method='POST', authorized=True, payload={'ticker': 'KO', 'approved': True})
            self.assertEqual(code, 200)
            callback = parse_qs(urlsplit(json.loads(data)['url']).query)['callback_url'][0]
            self.assertEqual(request(urlsplit(callback).path + '?code=test')[0], 303)
            deadline = monotonic() + 900
            while monotonic() < deadline:
                state = json.loads(request('/status', authorized=True)[1])
                if state['status'] not in ('pending', 'running', 'archiving'):
                    break
                sleep(.25)
            if errors:
                raise errors[0]
            self.assertEqual(state['status'], 'complete', state)
            self.assertEqual(sum(verb == 'PATCH' for verb, _, _ in github.requests), 2)
            self.assertEqual(set(github.public_files), set(public_memos.REQUIRED + public_memos.OPTIONAL))
            for name, content in github.public_files.items():
                self.assertEqual(content, (self.folder / name).read_bytes())


if __name__ == '__main__':
    unittest.main()
