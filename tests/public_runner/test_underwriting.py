"""Positive and adverse controls for the investment release decision. No network."""
from copy import deepcopy
from datetime import date
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from investmentideas import acceptance as gate, core, pipeline, report_stage, report_writer, research
from investmentideas import underwriting as u, valuation

FIXTURES = Path(__file__).parent / 'fixtures' / 'workbook'
BASE = {'AAPL': 138.86070219, 'MSFT': 364.03256262, 'WMT': 32.26062352, 'GOOGL': 220.50402255, 'KO': 42.86250766}


def model(ticker='KO'):
    with gzip.open(FIXTURES / ticker / 'assumptions.json.gz') as stream:
        plan = json.load(stream)
    return plan, valuation.evaluate(plan)


def examples():
    facts = ['Retailers can cancel orders without penalty each quarter.',
             'Capital expenditure includes a second bottling line.',
             'The distributor can return inventory after ninety days.']
    links = []
    for lens, claim, fact, driver, test in zip(u.LENSES, (
            'Retailers can change brands before we can raise prices.',
            'The second line absorbs cash before it raises output.',
            'Returned stock can consume the cash needed to pay suppliers.'),
            facts, ('ebit_margin', 'net_reinvestment', 'revenue'), (
            'Check next quarter for net price rising faster than unit costs.',
            'Check whether utilization rises above 80 percent next year.',
            'Check returns against the prior year after the next ninety days.')):
        links.append(dict(lens=lens, report_quote=claim, source='D1', source_quote=fact, year=3,
                          case='bear', driver=driver, mechanism=claim, disconfirm=test))
    return links, '\n'.join(x['report_quote'] for x in links), {'D1': '\n'.join(facts)}


class ValuationTests(TestCase):
    def test_five_frozen_companies_fifteen_cases(self):
        for ticker, expected in BASE.items():
            with self.subTest(ticker=ticker):
                plan, result = model(ticker)
                effects = gate.reperform(plan, result)
                self.assertAlmostEqual(result['scenarios']['base']['per_share_value'], expected, places=6)
                for case in ('bear', 'bull'):
                    self.assertAlmostEqual(expected + sum(effects[case].values()),
                                           result['scenarios'][case]['per_share_value'], places=6)

    def test_return_required_by_price_round_trips_and_has_limits(self):
        for ticker in BASE:
            _, result = model(ticker)
            base = result['scenarios']['base']
            hurdle = gate.continuing_return(base, base['per_share_value'])
            self.assertAlmostEqual(hurdle['required_return'], base['terminal_roic_applied'])
            self.assertAlmostEqual(hurdle['no_excess_return_value'], base['per_share_value'])
            upper = hurdle['zero_reinvestment_limit']
            for price in (upper, upper + 1):
                self.assertEqual(gate.continuing_return(base, price)['status'], 'no_finite_return')
            low = gate.continuing_return(base, hurdle['explicit_pv_after_claims'])
            self.assertEqual(low['status'], 'nonpositive_continuing_cash')
            for field in ('terminal_growth', 'terminal_nopat'):
                self.assertEqual(gate.continuing_return(dict(base, **{field: 0}), 12)['status'],
                                 'outside_positive_growth_model')
            premium = gate.continuing_return(base, (upper + base['per_share_value']) / 2)
            self.assertAlmostEqual(premium['required_return'], 2 * base['terminal_roic_applied'])

    def test_corrupt_identical_engine_and_saved_results_still_fail(self):
        plan, result = model()
        for key in ('per_share_value', 'terminal_reinvestment', 'pv_terminal_value', 'diluted_shares',
                    'enterprise_value', 'terminal_nopat', 'terminal_fcff'):
            wrong = deepcopy(result)
            wrong['scenarios']['base'][key] *= 1.01
            with self.subTest(field=key), patch.object(valuation, 'evaluate', return_value=wrong), \
                    self.assertRaises(ValueError):
                gate.reperform(plan, wrong)

    def test_reject_changed_forecast_and_stale_reverse_case(self):
        plan, result = model()
        for key in ('reverse_dcf', 'price_requirements'):
            with self.subTest(field=key), self.assertRaises(ValueError):
                gate.reperform(plan, dict(result, **{key: {}}))
        result['scenarios']['bull']['cashflows'][1]['revenue'] *= 2
        with self.assertRaises(ValueError):
            gate.reperform(plan, result)

    def test_continuing_cash_and_deal_triggers_are_not_a_forced_markdown(self):
        plan, result = model()
        before = u.digest(result)
        facts = gate.diagnostics(plan, result, [{'kind': 'sec_transaction'}])
        self.assertIn('transaction_scope', facts['questions'])
        self.assertIn('terminal_transition_base', facts['questions'])
        self.assertIn('update_balance_sheet_and_dilution', facts['questions'])
        self.assertEqual(before, u.digest(result))
        with self.assertRaises(ValueError):
            gate.diagnostics(plan, result, [{'kind': 'sec_filing', 'data': {'metadata': {'filingDate': '2099-10-01'}}}])

    def test_stock_combination_overpayment_and_break_cost(self):
        values = dict(buyer_equity=1000, buyer_shares=100, target_equity=300, target_shares=20,
                      exchange_ratio=2, cash_paid=0, net_incremental_pv=40, break_cost=10)
        deals = gate.transaction(**values)
        self.assertEqual(deals['new_shares'], 40)
        self.assertAlmostEqual(deals['close'], 1340 / 140)
        self.assertEqual(deals['break'], 9.9)
        self.assertEqual(deals['net_pv_to_preserve_standalone'], 100)
        self.assertEqual(gate.transaction(**dict(values, net_incremental_pv=100))['close'], 10)
        with self.assertRaises(ValueError):
            gate.transaction(**dict(values, buyer_shares=0))


class EvidenceTests(TestCase):
    def test_cost_case_names_the_annual_spending_instead_of_a_scenario_id(self):
        costs = {'research_and_development': [52.17e9, 55.2e9, 78.2e9],
                 'selling_general_administrative': [32.2e9, 34e9, 32.2e9]}
        case = {'overrides': {'operating_overrides': {'expenses': costs}}}
        result = {'currency': 'USD', 'counterfactuals': {'operating_cost_leverage': case}}
        words = pipeline._case_words(result, 'operating_cost_leverage')
        self.assertIn('Research and development costs $52.2B in year 1, moving to $78.2B by year 3', words)
        self.assertIn('Selling, general and administrative costs Y1 $32.2B, Y2 $34.0B, Y3 $32.2B', words)
        self.assertNotIn('%', words)
        self.assertNotIn('leverage', words)
        result['currency'] = 'EUR'
        costs['research_and_development'] = [12e6] * 3
        self.assertIn('€12.0M in every year', pipeline._case_words(result, 'operating_cost_leverage'))

    def test_exact_distinct_links_and_changed_driver(self):
        _, result = model()
        links, visible, docs = examples()
        proof = u.assess_links(links, visible, docs, result)
        self.assertEqual(proof['errors'], [])
        self.assertEqual(len(proof['rows']), 3)
        for key, wrong in (('year', True), ('year', 81), ('source', 'D33'), ('source_quote', 'invented'),
                           ('report_quote', 'misquoted'), ('driver', 'prominence'), ('case', 'base'),
                           ('disconfirm', ''), ('lens', 'downside'), ('report_quote', links[1]['report_quote'])):
            bad = deepcopy(links)
            bad[0][key] = wrong
            with self.subTest(field=key):
                self.assertTrue(u.assess_links(bad, visible, docs, result)['errors'])
        result['scenarios']['bear'] = result['scenarios']['base']
        self.assertTrue(u.assess_links(links, visible, docs, result)['errors'])

    def test_filing_windows_have_offsets_and_never_set_actuals(self):
        document = '<p>Proposed exchange ratio of 2.5.</p>' + '<p>Other data</p>' * 100 + 'Unlevered free cash flow'
        row = research._source('Registration', 'https://www.sec.gov/', document, kind='sec_transaction',
                               source_tier='regulatory_primary', metadata={})
        row['id'] = 'S12'
        text = research.html_to_text(document)
        for item in row['data']['valuation_excerpts']:
            self.assertEqual(item['text'], text[item['start']:item['end']])
        with patch.object(pipeline, 'inline_breakdown_facts', side_effect=AssertionError):
            self.assertNotIn('inline_facts', pipeline._prepare_source(row)['data'])
        self.assertIn('Unlevered free cash flow', u.filing_reading([row]))
        self.assertIn('exchange ratio', report_stage.source_texts([row], {})['S12'])
        self.assertIn('exchange ratio', pipeline._evidence_context([row]))
        self.assertEqual(u.primary_texts({'S1': 'text'}, [{'id': 'S1', 'source_tier': 'secondary'}], {}), {})

    def test_projection_numbers_keep_their_header_and_basis(self):
        preamble = 'See standalone projections, including unlevered free cash flow. ' + 'Background. ' * 1600
        years = '2027E 2028E 2029E 2030E 2031E'
        rows = ('Sales 10 12 14 19 21 ' + 'Costs and adjustments. ' * 24
                + 'Unlevered free cash flow excluding grants 1 2 3 4 5 '
                + 'Unlevered free cash flow including grants (1) 0 1 2 3')
        doc = preamble + 'Issuer standalone projections in millions ' + years + ' ' + rows
        source = research._source('Registration', 'https://www.sec.gov/', doc, kind='sec_transaction',
                                  source_tier='regulatory_primary', metadata={})
        source['id'] = 'S8'
        windows = source['data']['valuation_excerpts']
        self.assertEqual(windows[0]['topic'], 'projection_table')
        self.assertEqual(research.html_to_text(doc)[windows[0]['start']:windows[0]['end']], windows[0]['text'])
        for panel in (pipeline._evidence_context([source]), u.filing_reading([source]),
                      report_stage.source_texts([source], {})['S8']):
            for phrase in (years, 'Sales 10 12 14', 'including grants (1) 0 1 2 3'):
                self.assertIn(phrase, panel)
        self.assertEqual(research._projection_tables(doc.replace('2030E', '2027E')), [])
        self.assertEqual(research._projection_tables(preamble), [])
        self.assertLessEqual(len(research._projection_tables(doc * 8)), 2)
        plan, result = model()
        self.assertIn('reconcile_management_projections', gate.diagnostics(plan, result, [source])['questions'])
        self.assertIn('check_for_missing_projections', gate.diagnostics(plan, result, [], ['SEC S-4 registration of Example'])['questions'])

    def test_registration_dates_amendments_and_paths(self):
        recent = dict(form=['S-4', 'S-4/A', 'F-4', 'S-4/A'], filingDate=['2026-01-12', '2026-01-14',
                      '2026-03-01', '2026-01-15'], reportDate=[''] * 4,
                      accessionNumber=['0000000001-26-000001'] * 4, primaryDocument=['a.htm', 'b.htm', 'c.htm', '../d.htm'])
        submissions = {'filings': {'recent': recent}}
        self.assertEqual(research.registration_record(submissions, date(2026, 2, 1))['primaryDocument'], 'b.htm')
        self.assertIsNone(research.registration_record(submissions, date(2028, 3, 1)))
        self.assertIsNone(research.registration_record(submissions, date(2025, 3, 1)))

    def test_reviewer_cannot_pass_blank_or_unchanged_work_or_cite_invented_id(self):
        draft = {'body': 'The evidence is set out below.'}
        earlier = {'verdict': 'revise', 'draft_digest': u.digest(draft), 'findings': []}
        record = {'iteration': 1, 'draft': draft, 'reviews': [earlier]}
        material = Mock(dossier={}, inputs=Mock(records={}))
        ctx = {'call': Mock(return_value='{"verdict":"pass","findings":[]}'), 'plan': {}, 'result': {}, 'reviewer': 'two'}
        with patch.multiple(report_writer, catalog_block=Mock(return_value=''), cases_block=Mock(return_value='')):
            def run():
                return report_stage._review(ctx, material, draft['body'], [], record, ('reading', {}, {}))
            self.assertEqual(run()['integrity_errors'], ['review-missing-weakness', 'review-unchanged-draft'])
            finding = {'id': 'F1', 'severity': 'major', 'rule': 'RM14', 'issue': 'Unsupported.',
                       'source_refs': ['D999'], 'current_excerpt': draft['body'], 'fix': 'Explain.'}
            ctx['call'].return_value = json.dumps({'verdict': 'revise', 'findings': [finding]})
            self.assertIn('review-unknown-source', run()['integrity_errors'])

    def test_one_standard_for_forecast_writer_and_reviewer(self):
        for prompt in (pipeline.UNDERWRITING_GUIDANCE, report_writer.RULES, report_writer.REVIEW_INSTRUCTIONS):
            self.assertIn(u.METHOD, prompt)
        for rule in range(14, 18):
            self.assertEqual(report_writer.REPORT_RULE_SEVERITY['RM%d' % rule], 'major')


class CompletionTests(TestCase):
    def test_cost_controls(self):
        item = dict(status='complete', usage={'cost': 10}, charged_or_reserved_usd=10)
        self.assertEqual(gate.charges([item, item], 20), 20)
        for bad in [dict(item, status='uncertain'), dict(item, status='pending'), dict(item, usage={}),
                    dict(item, charged_or_reserved_usd=-1), dict(item, charged_or_reserved_usd=float('nan')),
                    dict(item, charged_or_reserved_usd=True)]:
            with self.assertRaises(ValueError):
                gate.charges([bad], 20)
        with self.assertRaises(ValueError):
            gate.charges([item, item, item], 20)

    def test_invalid_saved_reservation_stops_before_transport(self):
        router = core.Router.__new__(core.Router)
        router.catalog = {'test': {'pricing': {'prompt': '0.000001', 'completion': '0.000002'}}}
        router.estimate = Mock(return_value=1.)
        router.budget = 20.
        with patch.object(core, 'request_json', side_effect=AssertionError):
            for amount in (float('nan'), -10., True, None):
                router.ledger = [{'charged_or_reserved_usd': amount}]
                with self.assertRaises(core.BudgetExceeded):
                    router.complete('review', 'test', 'simulated')

    def test_malformed_saved_data_never_releases(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for body in ('{}', '{"ok":0,"ok":1}', '{"ok":NaN}', '{"ok":1e999}'):
                (folder / 'state.json').write_text(body)
                self.assertEqual(gate.evaluate(folder, 20)['status'], 'BLOCKED')

    def test_malformed_workbook_is_a_stop(self):
        with TemporaryDirectory() as tmp:
            package(Path(tmp))
            report = gate.evaluate(tmp, 20)
            self.assertEqual(report.get('failure'), 'verify workbook cells')

    @patch.object(gate, 'workbook', return_value=None)
    def test_complete_package_needs_separate_decision_and_any_file_change_revokes_it(self, check):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            package(folder)
            report = gate.evaluate(folder, 20)
            self.assertEqual(report['status'], 'REVIEW_REQUIRED', report)
            decision = dict(package=report['package'], reviewer='Analyst', verdict='accept', open_material_findings=[],
                            answers={k: k + ' checked against the recorded fixture in this test.' for k in report['questions']})
            self.assertEqual(gate.decide(report, decision)['status'], 'ACCEPTED')
            for bad in (dict(package='old'), dict(answers={}), dict(open_material_findings=['wrong debt'])):
                self.assertEqual(gate.decide(report, dict(decision, **bad))['status'], 'BLOCKED')
            (folder / 'model.xlsx').write_bytes(b'changed')
            self.assertEqual(gate.decide(gate.evaluate(folder, 20), decision)['status'], 'BLOCKED')


def package(folder):
    """Exercise the evidence and file binding contract. Workbook and PDF have dedicated CI jobs."""
    plan, result = model()
    links, visible, texts = examples()
    draft = {'body': visible}
    dossier = {'documents': [{'doc_id': 'D1', 'sections': [{'text': texts['D1']}]}]}
    review = dict(verdict='pass', iteration=0, integrity_errors=[], author_model='one', review_model='two',
                  central_weakness={'claim': 'Test case', 'memo_handles_it': 'yes', 'computed_effect': 'fixture'},
                  draft_digest=u.digest(draft), value_links=links, findings=[], computed_text_findings=[],
                  underwriting=u.assess_links(links, visible, texts, result))
    record = dict(model=dict(status='built', master='OK', engine='OK'), open_findings=[], checks=[], draft=draft,
                  status='reviewed', final=True, iteration=0, reviews=[review],
                  inputs={'dossier': {'sha256': report_stage._sha(dossier)}},
                  valuation_sha256=report_stage._sha({'plan': plan, 'result': result}))
    state = dict(report=record, complete=True, quality_status='reviewed_draft', report_final=True, sources=[],
                 ledger=[dict(status='complete', charged_or_reserved_usd=1, usage={'cost': 1})])
    for filename in ('report.md', 'report.html', 'model.xlsx', 'report-review-copy.md'):
        (folder / filename).write_text(visible)
    for filename, data in [('report-draft', draft), ('report-checks', {'status': 'final', 'checks': []}), ('assumptions', plan), ('valuation', result),
                           ('sources', []), ('usage', state['ledger']), ('report-inputs/dossier', dossier),
                           ('reviews/report-review-0', review)]:
        report_stage._save(folder / (filename + '.json'), data)
    state['completed_artifact_hashes'] = pipeline._delivered_artifact_hashes(folder, state)
    report_stage._save(folder / 'state.json', state)
