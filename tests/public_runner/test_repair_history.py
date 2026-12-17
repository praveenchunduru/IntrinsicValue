"""Private forecast changes, with the paid router and data sources replaced."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from investmentideas import pipeline

import test_full_pipeline as full
import test_plan_repair as repairs


class RepairHistoryTests(unittest.TestCase):
    def setUp(self):
        full.FullPipelineTests.setUp(self)
        self.addCleanup(full.FullPipelineTests.tearDown, self)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.responses = {}
        self.prompts = []
        complete = full.FakeRouter.complete

        def scripted(router, stage, model, prompt, **kwargs):
            self.prompts.append(prompt)
            response = complete(router, stage, model, prompt, **kwargs)
            if stage not in self.responses:
                return response
            item = self.responses[stage]
            return item if isinstance(item, str) else json.dumps(item)

        for item in (patch.object(full.FakeRouter, 'complete', scripted),
                     patch.dict(pipeline.DEFAULT_OUTPUTS, memo=True, report=False)):
            item.start()
            self.addCleanup(item.stop)

    def research(self, **kwargs):
        return pipeline.run('AAPL', 'synthetic', directory=self.directory.name, **kwargs)

    def state(self):
        return json.loads(next(Path(self.directory.name).glob('AAPL/full-*/state.json')).read_text())

    def test_second_sample_records_each_repair_and_replay_once(self):
        first = repairs.invalid_plan()
        second = full.plan()
        second['scenarios']['base'].update(terminal_growth=.5, tax_rate=.22, growth_rates=[.01] * 5)
        final = full.plan()
        final['scenarios']['base'].update(terminal_roic=.17, ebit_margins=[.21] * 5)
        self.responses.update(valuation_plan_s2=first, valuation_plan_s2_repair=second, valuation_plan_s2_repair_2=final)
        self.research(plan_samples=2)
        state = self.state()
        rows = state['forecast_repair_history']
        self.assertEqual([(row['stage'], row['sample'], row['outcome']) for row in rows],
                         [('valuation_plan_s2_repair', 2, 'rejected'), ('valuation_plan_s2_repair_2', 2, 'accepted')])
        self.assertEqual(rows[0]['changes']['scenarios.base.sales_to_capital'], {'before': 0, 'after': 2})
        for field in ('terminal_growth', 'terminal_roic', 'tax_rate', 'growth_rates', 'ebit_margins'):
            self.assertEqual(rows[1]['changes']['scenarios.base.' + field],
                             {'before': second['scenarios']['base'][field], 'after': final['scenarios']['base'][field]})
        self.assertNotIn('scenarios.bear.tax_rate', rows[1]['changes'])
        # Replay the same cached sample before consensus, as after an interruption.
        def replay(stage, *args, **kwargs):
            return json.dumps(self.responses[stage])
        pipeline._draft_plan(state, replay, '', '', '', 2, False)
        self.assertEqual(len(state['forecast_repair_history']), 2)
        for row in rows:
            self.assertEqual(state['ledger'][row['ledger_entry'] - 1]['stage'], row['stage'])

    def test_identical_rejected_repair_survives_discard_and_fresh_attempt(self):
        self.responses.update(valuation_plan=repairs.invalid_plan(), valuation_plan_repair=repairs.invalid_plan())
        with self.assertRaisesRegex(RuntimeError, 'unchanged'):
            self.research()
        row, = self.state()['forecast_repair_history']
        self.assertEqual((row['sample'], row['outcome'], row['changes']), (1, 'rejected', {}))
        self.responses['valuation_plan_repair'] = full.plan()
        self.research()
        old, fresh = self.state()['forecast_repair_history']
        self.assertEqual(old, row)
        self.assertEqual(fresh['outcome'], 'accepted')
        self.assertGreater(fresh['ledger_entry'], old['ledger_entry'])

    def test_review_net_changes_use_valued_inputs_and_survive_interrupted_revision(self):
        full.FakeRouter.revise = full.FakeRouter.fail_revision = True
        corrected = repairs.corrected_plan()
        corrected['scenarios']['base'].update(wacc=.11, terminal_roic=.32)
        broken = copy.deepcopy(corrected)
        broken['scenarios']['base']['sales_to_capital'] = 0
        self.responses.update(model_response_1=broken, model_response_repair_1=corrected)
        with self.assertRaisesRegex(RuntimeError, 'revision interruption'):
            self.research()
        rows = self.state()['forecast_repair_history']
        rejected, accepted = rows
        self.assertEqual((rejected['stage'], rejected['outcome']), ('model_response_1', 'rejected'))
        self.assertNotIn('effective_changes', rejected)
        self.assertEqual((accepted['stage'], accepted['outcome'], accepted['sample']),
                         ('model_response_repair_1', 'accepted', None))
        self.assertEqual(accepted['changes'], {'scenarios.base.sales_to_capital': {'before': 0, 'after': 2}})
        effective = accepted['effective_changes']
        self.assertNotIn('scenarios.base.sales_to_capital', effective)
        self.assertEqual(effective['scenarios.base.ebit_margins'], {'before': [.2] * 5, 'after': [.25] * 5})
        self.assertEqual(effective['scenarios.base.terminal_roic'], {'before': .1, 'after': .11})
        full.FakeRouter.fail_revision = False
        folder = self.research()
        self.assertEqual(self.state()['forecast_repair_history'], rows)
        self.assertEqual(full.FakeRouter.calls.count('model_response_repair_1'), 1)
        for path in (folder / 'valuation.json', folder / 'assumptions.json', folder / 'memo.md',
                     folder / 'reviews' / 'model-response-1.json'):
            self.assertNotIn('forecast_repair_history', path.read_text())
        self.assertNotIn('forecast_repair_history', ''.join(self.prompts))

    def test_final_rejection_never_reports_an_effective_change(self):
        full.FakeRouter.revise = True
        self.responses.update(model_response_1='malformed', model_response_format_1='also malformed')
        for n in range(pipeline.PLAN_REPAIRS):
            self.responses['model_response_repair_1' + (f'_{n+1}' if n else '')] = repairs.invalid_plan(n)
        self.research()
        rows = self.state()['forecast_repair_history']
        self.assertEqual(len(rows), pipeline.PLAN_REPAIRS + 2)
        self.assertTrue(all(row['outcome'] == 'rejected' and 'effective_changes' not in row for row in rows))
        self.assertIsNone(rows[0]['changes'])
        self.assertEqual(self.state()['plan']['scenarios']['base']['sales_to_capital'], 2)

    def test_review_can_withdraw_a_rejected_edit_without_changing_the_forecast(self):
        full.FakeRouter.revise = True
        self.responses.update(model_response_1=repairs.invalid_plan(),
                              model_response_repair_1={'unchanged': True, 'reason': 'private explanation'})
        self.research()
        rows = self.state()['forecast_repair_history']
        self.assertEqual([row['outcome'] for row in rows], ['rejected', 'unchanged'])
        self.assertNotIn('effective_changes', rows[-1])
        self.assertNotIn('private explanation', json.dumps(rows))

    def test_numeric_projection_excludes_free_text_dynamic_names_and_invalid_numbers(self):
        secret = 'private-fake-key'
        bad = {'scenarios': {'base': {'tax_rate': secret, 'growth_rates': [True, .02, secret, float('inf')],
                                     'sales_to_capital': {'year1': 1, 'target': 2, 'target_year': 3, secret: 12}}},
               'operating_model': {'scenarios': {'base': {'components': {secret: {'gross_margins': [.4]}},
                                                         'expense_shares': {secret: [.12]}}}},
               'discount_rate': {'unlevered_beta': {'sectors': [{'sector': secret, 'weight': .7}]}},
               'reason': secret, 'finding_dispositions': {'F1': secret}}
        state = {}
        pipeline._record_forecast_repair(state, 'valuation_plan_repair', 1, 'rejected', full.plan(), bad)
        self.assertNotIn(secret, json.dumps(state, allow_nan=False))
        changes = state['forecast_repair_history'][0]['changes']
        self.assertEqual(changes['scenarios.base.growth_rates']['after'], [None, .02, None, None])
        self.assertEqual(changes['scenarios.base.sales_to_capital']['after'], {'year1': 1, 'target': 2, 'target_year': 3})
        for value in ([.4], [.12], .7):
            self.assertIn(value, [item['after'] for item in changes.values()])
