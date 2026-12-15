"""Incidents from the December pre-launch replay. All provider calls are fake."""
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from investmentideas import core, pipeline, quality, report_stage as stage, report_writer, valuation
from tests.public_runner import test_full_pipeline as flow, test_public_memos as web, test_usability as cli
from tests.public_runner.test_valuation import plan
from tools import public_memos


class Earlier(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime.now(timezone.utc) - timedelta(days=2)


class RetryTests(unittest.TestCase):
    def setUp(self):
        # Reuse the ordinary fake collector and pricing fixture without
        # inheriting its tests or overriding the production cache.
        case = flow.FullPipelineTests()
        case.setUp()
        self.addCleanup(case.tearDown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_resume_between_searches_keeps_the_research_day(self):
        original = flow.FakeRouter.complete

        def interrupt(router, name, *args, **kwargs):
            if name == 'web_challenge':
                raise RuntimeError('interrupted after business')
            return original(router, name, *args, **kwargs)

        with patch.object(pipeline, 'datetime', Earlier), patch.object(flow.FakeRouter, 'complete', interrupt):
            with self.assertRaisesRegex(RuntimeError, 'interrupted after business'):
                pipeline.run('AAPL', 'synthetic', directory=self.root, memo=True, report=False)
        folder, = self.root.glob('AAPL/full-*')
        path = folder / 'state.json'
        saved = json.loads(path.read_text())
        # Also exercise a legacy partial checkpoint.
        saved.pop('research_day')
        path.write_text(json.dumps(saved))
        pipeline.run('AAPL', 'synthetic', directory=self.root, memo=True, report=False, resume=folder.name)
        after = json.loads(path.read_text())
        self.assertEqual(after['ledger'][:len(saved['ledger'])], saved['ledger'])
        self.assertEqual(sum(r['stage'] == 'web_business' for r in after['ledger']), 1)
        self.assertTrue(after['complete'])

    def retry_report(self, repair):
        original = flow.FakeRouter.complete
        calls = []
        history = {'cik': 99, 'fiscal_years': [{'fiscal_year': year} for year in range(2010, 2026)],
                   'filer_scope': {'supported': True, 'category': 'operating'}}
        collector = stage.SavedCollector({'dossier': {'cik': 99}, 'history': history})

        def answer(router, name, *args, **kwargs):
            if name.startswith('report_'):
                calls.append(name)
            if name == 'report_fix_0' and not resumed:
                raise core.BudgetExceeded('simulation')
            result = original(router, name, *args, **kwargs)
            if name.startswith('report_review'):
                return '{"verdict":"pass","findings":[],"central_weakness":{"claim":"Fixture only. The sales path is uncertain.","computed_effect":"Not computed by the test double.","memo_handles_it":"yes"}}' if resumed else 'not JSON'
            if name.startswith('report_fix'):
                return '{"edits":[]}'
            return result

        def render(*args, **kwargs):
            checks = []
            if repair and calls.count('report_fix_0') < 2:
                checks.append({'id': 'wording', 'severity': 'major', 'issue': 'Unclear.', 'fix': 'Clarify.'})
            return checks, {'review_copy': 'The evidence is set out below.', 'titles': []}, None

        def build(folder, state, *args):
            state['report']['model'] = {'status': 'built'}
            return {}, {'cases': []}, {}

        inputs = Mock(dossier={'documents': []}, records={})
        with ExitStack() as stack:
            stack.enter_context(patch.object(flow.FakeRouter, 'complete', answer))
            stack.enter_context(patch.multiple(stage, collect_after_plan=Mock(), build_catalog=Mock(return_value=(inputs, {})),
                build_model=build, render=render, trace_material=Mock(), edit_guard=Mock(), valuation_text=Mock(return_value='{}'),
                financial_appendix=Mock(return_value={'tables': []}),
                _draft_from_text=Mock(return_value={'body': 'The evidence is set out below.'})))
            stack.enter_context(patch.multiple(report_writer, writer_prompt=Mock(return_value=('prefix', 'prompt')),
                                              catalog_block=Mock(return_value=''), cases_block=Mock(return_value='')))
            stack.enter_context(patch('investmentideas.dossier.reading_copy', return_value={'text': 'dossier'}))
            options = dict(directory=self.root, memo=False, report=True, report_collector=collector,
                           max_revisions=0, pdf=False)
            resumed = False
            with self.assertRaises(core.BudgetExceeded if repair else stage.ReportStageError):
                pipeline.run('AAPL', 'synthetic', **options)
            folder, = self.root.glob('AAPL/full-*')
            before = json.loads((folder / 'state.json').read_text())
            self.assertFalse(before['report'].get('fixed'))
            resumed = True
            pipeline.run('AAPL', 'synthetic', resume=folder.name, **options)
            after = json.loads((folder / 'state.json').read_text())
            self.assertTrue(after['report']['final'])
            self.assertEqual(after['ledger'][:len(before['ledger'])], before['ledger'])
            self.assertEqual(calls.count('report_draft'), 1)
            self.assertEqual(calls.count('report_fix_0' if repair else 'report_review_0'), 2)

    def test_unfunded_repair_is_retried(self):
        self.retry_report(True)

    def test_invalid_review_and_invalid_reformat_can_recover(self):
        self.retry_report(False)


class IntegrityTests(unittest.TestCase):
    def test_conflicting_or_partial_dismissal_keeps_major_finding(self):
        visible = 'The evidence is set out below.'
        finding = {'id': 'F1', 'severity': 'major', 'rule': 'RM5', 'issue': 'Unsupported.',
                   'source_refs': [], 'current_excerpt': visible, 'fix': 'Explain.'}
        no = {'id': 'F1', 'upheld': False, 'reason': 'Supported by the cited passage.'}
        yes = dict(no, upheld=True)
        review = json.dumps({'verdict': 'revise', 'findings': [finding]})
        for decisions in ([no, yes], [no, dict(no, id=[])], [dict(no, reason=' ')], [yes], [], [no]):
            with self.subTest(decisions=decisions), patch.object(stage, 'valuation_text', return_value=''), \
                    patch.multiple(report_writer, catalog_block=Mock(return_value=''), cases_block=Mock(return_value='')):
                ctx = {'reviewer': 'mock', 'plan': {}, 'result': {},
                       'call': Mock(side_effect=[review, json.dumps({'checks': decisions})])}
                material = Mock(dossier={}, inputs=Mock(records={}))
                result = stage._review(ctx, material, visible, [], {'iteration': 0}, ('reading', {}, {}))
                self.assertEqual(bool(result['findings']), decisions != [no])
                self.assertEqual(bool(result['refuted']), decisions == [no])

    def test_report_repetition_is_blocking_and_table_rows_are_ignored(self):
        text = ' '.join('word%d' % i for i in range(42))
        body = '\n\n'.join([text] * 84)
        checks = quality.report_checks({'draft': body, 'reading': body})
        self.assertIn(('repeated-prose', 'major'), [(c['id'], c['severity']) for c in checks])
        self.assertFalse(quality.repeated_paragraphs(('| ' + text + ' |\n\n') * 10))

    def test_direct_claim_needs_the_cited_record_and_the_right_metric(self):
        sources = [{'id': 'S1', 'data': {'revenue': 351.1e9, 'operating_income': 347e6}},
                   {'id': 'S2', 'data': {'revenue': 184e9}}]
        for claim, expected in [('Revenue was $351.1 billion [S1].', False),
                                ('Revenue was $351.1 billion [S2].', True),
                                ('Operating income was $351.1 billion [S1].', True),
                                ('Revenue was $827.1 billion [S1].', True),
                                ('The company acquired its largest competitor [S2].', True)]:
            with self.subTest(claim=claim):
                issues = quality.prereview_checks(claim, sources)
                self.assertEqual(any(x['id'] == 'citation-mismatch' and x['severity'] == 'major' for x in issues), expected)

    def test_annual_claim_cannot_borrow_another_year_or_metric(self):
        rows = [{'fiscal_year_end': '2024-11-01', 'currency': 'USD', 'revenue': 35e9, 'operating_income': 12e9},
                {'fiscal_year_end': '2025-11-01', 'currency': 'USD', 'revenue': 40e9, 'operating_income': 16e9}]
        sources = [{'id': 'S1', 'data': {'historical_baseline': {'rows': rows}}}]
        for amount in (35, 16, 40):
            issues = quality.prereview_checks(f'FY2025 revenue was ${amount} billion [S1].', sources)
            self.assertEqual(any(x['id'] == 'citation-mismatch' for x in issues), amount != 40)

    def test_fiscal_year_end_is_not_presented_as_the_current_valuation(self):
        a = plan()
        a.update(valuation_date='2026-12-12', input_dates={'revenue': {'end_date': '2025-11-02'},
                                                          'net_debt': {'instant': '2025-11-02'}})
        result = valuation.evaluate(a)
        self.assertEqual(result['effective_valuation_date'], '2025-11-02')
        inputs = Mock(base_end='2025-11-02', price=123, price_date='2026-12-11')
        inputs.v.raw.return_value = a['valuation_date']
        line = stage.meta_line(inputs, {'plan': a})
        self.assertIn('fiscal year-end November 2, 2025', line)
        self.assertIn('dated December 12, 2026', line)
        from investmentideas.report_trace import Pool
        pool = Pool('Broadcom', 2025)
        notice = valuation.fiscal_value_notice(a, stage.exhibits.long_date)
        self.assertIn('The model is dated December 12, 2026', notice)
        self.assertNotIn('market inputs are dated', notice)
        self.assertFalse(quality._code_text_issues({'code_texts': [('meta line', notice)]}, pool))
        self.assertNotIn('Valued December 12', line)
        self.assertIn('2025-11-02', pipeline.computed_summary(a, result))
        a['valuation_timing'] = {'convention': 'stub_v1', 'anchor_date': '2025-11-02'}
        a['valuation_date'] = '2026-11-01'
        self.assertFalse(valuation.fiscal_value_notice(a))

    def test_archive_requires_report_and_workbook_agreement(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = web.finished_run(Path(tmp))
            path = folder / 'state.json'
            for bad in ({'final': False}, {'open_findings': ['major']}, {'status': 'unresolved_findings'},
                        {'model': {'status': 'built', 'engine': 'OK', 'master': 'ERROR'}}):
                state = json.loads(path.read_text())
                original = path.read_text()
                state['report'].update(bad)
                path.write_text(json.dumps(state))
                with self.assertRaises(public_memos.ArchiveError):
                    public_memos.reviewed_bundle(folder, 'MSFT')
                path.write_text(original)

    def test_strict_cli_refuses_unresolved_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = web.finished_run(Path(tmp) / 'MSFT' / 'full-example', complete=False)
            code, _, err, _ = cli.run_cli(['MSFT', '--require-final'],
                {'SEC_CONTACT_EMAIL': cli.EMAIL, 'OPENROUTER_API_KEY': cli.KEY}, runner=Mock(return_value=folder))
            self.assertEqual(code, 2)
            self.assertIn('did not pass final review', err)

    def test_live_costs_failure_and_explicit_resume_share_one_allowance(self):
        ready, release = threading.Event(), threading.Event()
        key_checks = [web.short_lived_key(), dict(web.short_lived_key(), limit_remaining=9.33)]
        calls = []
        name = 'full-' + '1' * 16

        def interrupt(ticker, key, budget, directory, resume=None):
            calls.append((ticker, budget, resume))
            if not resume:
                folder = web.finished_run(Path(directory) / ticker / name, complete=False)
                path = folder / 'state.json'
                state = json.loads(path.read_text())
                state['ledger'] = json.loads((folder / 'usage.json').read_text())
                path.write_text(json.dumps(state))
                ready.set()
                release.wait(timeout=5)
            raise OverflowError('synthetic sensitive details')

        with tempfile.TemporaryDirectory() as tmp, web.web_worker(
                tmp, exchange=lambda *args: web.KEY, key_check=Mock(side_effect=key_checks),
                research=interrupt, publish=Mock()) as request:
            helper = web.HostedFlowTests()
            helper.authorize(request)
            self.assertTrue(ready.wait(5))
            live = json.loads(request('/status', authorized=True)[1])
            release.set()
            self.assertEqual(live['status'], 'running')
            self.assertAlmostEqual(live['costs']['totals']['total_charged_or_reserved_usd'], .67)
            stopped = helper.result(request)
            self.assertEqual(stopped['status'], 'stopped')
            self.assertEqual(stopped['remaining'], 9.33)
            self.assertNotIn('synthetic sensitive', json.dumps(stopped))

            def resume(ticker, approved=True):
                return request('/resume', method='POST', authorized=True, payload={'ticker': ticker, 'approved': approved})

            self.assertEqual(resume('AAPL')[0], 409)
            self.assertEqual(resume('MSFT', False)[0], 400)
            status, data, _ = resume('MSFT')
            self.assertEqual(status, 200)
            params = parse_qs(urlsplit(json.loads(data)['url']).query)
            self.assertEqual(params['limit'], ['9.33'])
            callback = urlsplit(params['callback_url'][0]).path + '?code=test'
            self.assertEqual(request(callback)[0], 303)
            self.assertEqual(request(callback)[0], 403)
            self.assertEqual(helper.result(request)['status'], 'stopped')
            self.assertEqual(calls, [('MSFT', 10, None), ('MSFT', 10, name)])


class WorkbookReplayTests(unittest.TestCase):
    def test_monitoring_labels_leave_investment_language_filter_in_force(self):
        from investmentideas.workbook import BANNED
        from investmentideas.workbook_cases import monitoring_label
        row = {'name': 'ramp_upside_check', 'counterfactual': 'slower_growth'}
        self.assertTrue(BANNED.search('Ramp upside check'))
        self.assertEqual(monitoring_label(row, 1), 'Slower growth')
        self.assertEqual(row['name'], 'ramp_upside_check')
        row['counterfactual'] = 'downside'
        self.assertEqual(monitoring_label(row, 1), 'Scenario 2')
        row['name'] = 'chip_revenue'
        self.assertEqual(monitoring_label(row, 1), 'Chip revenue')

    def test_margin_swaps_keep_the_original_scenarios_research_spending(self):
        cases = Mock()
        cases.evaluate.return_value = {'scenarios': {s: {'per_share_value': 123} for s in ('bear', 'bull')}}
        catalog = Mock()
        catalog.context.cases = cases
        specs = [{'scenario': s, **change} for s in ('bear', 'bull')
                 for change in ({'margins_from': 'base'}, {'margins': {'held': .25}})]
        with patch.object(stage, '_case_specs', return_value=(specs, [])):
            extras, notes = stage.workbook_extras(catalog, {}, {'scenarios': {'base': {'ebit_margins': [.3]*10}}})
        self.assertEqual(notes, [])
        rows = {p['key']: p for p in extras['paths']}
        self.assertEqual(len(rows), 4)
        self.assertEqual(len({row['label'] for row in extras['input_blocks'][0]['rows']}), 4)
        for case in extras['cases']:
            self.assertEqual(rows[case['margin']]['rnd_scenario'], case['scenario'])

    def test_matching_path_endpoints_do_not_hide_different_interim_growth(self):
        def case(path):
            return {'overrides': {'operating_overrides': {'components': {'chips': {'growth_rates': path}}}}}
        result = {'counterfactuals': {'fast': case([.5, .94, .55, .12, .05]), 'slow': case([.5, .85, 0, 0, .05])}}
        self.assertIn('Y3 55%', pipeline._case_words(result, 'fast'))
        self.assertIn('Y3 0%', pipeline._case_words(result, 'slow'))
        del result['counterfactuals']['slow']
        self.assertIn('moving to', pipeline._case_words(result, 'fast'))

    def test_small_lease_additions_are_distinct_from_zero_and_absence(self):
        from investmentideas import evidence_tables, memo_style
        rows = [{'fiscal_year_end': f'{year}-11-01', 'finance_lease_additions': v}
                for year, v in enumerate([0, 49e6, None], 2023)]
        note = pipeline._lease_history_note(rows, memo_style.Style('USD'))
        for label in ('zero in FY2023', '$49.0M in FY2024', 'unavailable in FY2025'):
            self.assertIn(label, note)
        self.assertEqual(['0.0', '0.049', 'n/a'], [
            evidence_tables._money(row['finance_lease_additions'], preserve_small=True) for row in rows])
