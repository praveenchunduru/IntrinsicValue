"""Offline assignment, precommit and reveal for linked initiation reviews."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from investmentideas import blind_review as blind, complete_edition, initiation, report_eval, valuation
from tests.public_runner import rubric_fixture, test_initiation as fixture
from tools import deliver_memos


class BlindReview(unittest.TestCase):
    def setUp(self):
        stage = TemporaryDirectory()
        self.addCleanup(stage.cleanup)
        folder = self.folder = Path(stage.name) / 'frozen'
        folder.mkdir()
        (folder / 'memo.md').write_text('Private draft. Entry 32.61. Return -1.95%.')
        # Synthetic numbers isolate the old transcription attack and the independent
        # reader's 43.12 / 31.98 / -1.93% from future changes to the production model.
        plan = dict(currency='USD', valuation_date='2026-11-27', market_price=97.59,
                    actuals=dict(shares_outstanding=98, dilutive_shares=2, net_debt=100,
                                 other_equity_claims=10, nonoperating_assets=50),
                    net_debt_bridge=dict(debt=125, selected_cash_and_nonoperating_investments=25),
                    scenarios={k: dict(tax_rate=.2) for k in ('bear', 'base', 'bull')},
                    counterfactuals=dict(charges=dict(ebit_margins=[.28] * 10)),
                    discount_rate=dict(pretax_cost_of_debt=dict(value=.05, label='Private data')))
        # Synthetic model receipts reconcile to the fixed market and entry prices.
        distributions = [2.02322, 2.39699, 2.51214, 2.66014, 2.85558, 3.00272, 3.14427, 3.30108, 3.43349, 3.56167]
        def schedule(price, rate, sale):
            value = sum(d / (1 + rate)**i for i, d in enumerate(distributions, 1))
            scale = (price - sale / (1 + rate)**10) / value
            return [d * scale for d in distributions]

        market = [dict(dividend=d) for d in schedule(97.59, -.0195, 61.84)]
        row = dict(irr=-.0195, entry=32.61, sale=61.84, ceiling_sale=67.63,
                   ceiling_dividends=schedule(32.61 / .85, .1, 67.63))
        self.record = dict(ticker='XX', owner_model=dict(governing_years=10, basis='Private basis'),
                           economic_link=dict(horizons={'10': row}, years=market), cruxes=[dict(case='charges')],
                           owner=dict(hurdle=.1, margin_of_safety=.15, quote_date='2026-11-25'))
        self.result = dict(market_price=97.59,
                           scenarios=dict(base=dict(per_share_value=42.86, pv_forecast_fcff=2000, pv_terminal_value=2346)),
                           counterfactuals=dict(charges=dict(per_share_value=37.64, pv_forecast_fcff=1800,
                                                             pv_terminal_value=2024)))
        for key, value in [('standard', self.record), ('assumptions', plan), ('valuation', self.result)]:
            (folder / (key + '.json')).write_text(json.dumps(value))
        # The original independent reader treated residual buybacks as distributions
        # per opening share. This shifts cash out of the final sale.
        self.work = dict(method='Discounted year-end cash and treated residual repurchases as distributions per share.',
                         case='charges', years=10, base=43.12, case_value=37.8, entry=31.98, annual_return=-.0193,
                         base_pv=dict(forecast=2026, terminal=2346), case_pv=dict(forecast=1800, terminal=2040),
                         market_dividends=distributions, hurdle_dividends=distributions,
                         market_sale=53.56468, hurdle_sale=53.56468)

    def accepted(self, sheet):
        return report_eval._independent_numbers(sheet, self.record, self.result, self.folder)

    def cli(self, module, *args):
        with patch('sys.argv', [module.__name__, str(self.folder), *map(str, args)]), redirect_stdout(StringIO()) as out:
            module.main()
        return json.loads(out.getvalue())

    def test_two_stage_cli_and_convention_differences(self):
        packet = self.cli(blind, '--author', 'Ann', '--reviewer', 'Lee')
        self.assertNotRegex(json.dumps(packet), r'Private|32\.61|42\.86|economic_link|per_share_value')
        self.assertIn('base operations alone',packet['inputs']['conventions']['scope'])
        self.assertEqual(packet['inputs']['net_debt_bridge']['debt'], 125)
        self.assertEqual(packet['inputs']['discount_rate']['pretax_cost_of_debt']['value'], .05)
        self.assertIsNone(packet['rebuild']['base'])
        path = self.folder.parent / 'rebuild.json'
        path.write_text(json.dumps(dict(packet, rebuild=self.work)))
        sheet_args = ('--family', 'operating', '--sheet')
        for extra in ((), ('--reveal', path)):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                self.cli(report_eval, *sheet_args, *extra)
        digest = self.cli(blind, '--commit', path)
        sheet = self.cli(report_eval, *sheet_args, '--reveal', path)
        self.assertEqual(sheet['commitment'], digest)
        self.assertEqual(sheet['rebuild'], self.work)
        self.assertTrue(self.accepted(sheet))
        self.assertEqual(report_eval.snapshot(self.folder, 'operating', 'memo.md'), packet['snapshot'])

    def test_only_the_assigned_review_can_be_committed_once(self):
        with self.assertRaises(ValueError):
            blind.prepare(self.folder, 'Ann', 'ANn\u200b')
        response = dict(blind.prepare(self.folder, 'Ann', 'Lee'), rebuild=self.work)
        for change in (dict(author='Eve'), dict(reviewer='Sam'), dict(inputs={}), dict(snapshot='stale')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                blind.commit(self.folder, dict(response, **change))
        self.assertFalse(self.accepted(dict(response, commitment=blind._digest(self.work))))
        blind.commit(self.folder, response)
        with self.assertRaises(ValueError):
            blind.commit(self.folder, response)
        sheet = blind.reveal(self.folder, response)
        for change in (dict(author='Eve'), dict(reviewer='Sam'), dict(commitment='x'),
                       dict(rebuild=dict(self.work, method=self.work['method'] + ' Changed.'))):
            self.assertFalse(self.accepted(dict(sheet, **change)))
        receipt, _ = blind._receipt(self.folder, response)
        other = receipt.with_suffix('.copy')
        receipt.rename(other)
        self.assertFalse(self.accepted(sheet))
        receipt.symlink_to(other)
        self.assertFalse(self.accepted(sheet))
        receipt.unlink()
        other.rename(receipt)
        (self.folder / 'memo.md').write_text('Revised')
        self.assertFalse(self.accepted(sheet))

    def test_component_disputes_have_operating_paths_without_memo_or_answers(self):
        plan = deliver_memos.load('AAPL', 'assumptions')
        plan['scenarios']['base']['rnd_basis'] = 'plan_rnd_line'
        plan['operating_model']['components'][0]['disclosure'] = 'Private component notes'
        plan['discount_rate']['risk_free_rate']['calculation'] = 'Private rate notes'
        record = dict(self.record, ticker='AAPL', cruxes=[dict(case=k) for k in plan['counterfactuals']])
        for key, value in [('standard', record), ('assumptions', plan)]:
            (self.folder / (key + '.json')).write_text(json.dumps(value))
        expected = valuation.evaluate(plan)
        with patch.object(valuation, 'evaluate', side_effect=AssertionError('Do not value the assignment')):
            inputs = blind.prepare(self.folder, 'Ann', 'Lee')['inputs']
        self.assertNotRegex(json.dumps(inputs), r'Private|per_share_value|pv_forecast|cashflows|operating_overrides')
        for name, case in expected['scenarios'].items():
            spec = inputs['scenarios'][name]
            self.assertEqual(spec['growth_rates'], [r['revenue_growth'] for r in case['cashflows']])
            self.assertEqual(spec['ebit_margins'], [r['ebit_margin'] for r in case['cashflows']])
            self.assertNotIn('wacc', spec)
        self.assertEqual(set(inputs['disputes']), set(expected['counterfactuals']))
        for name, case in expected['counterfactuals'].items():
            changes = inputs['disputes'][name]
            self.assertTrue(changes)
            if 'operating_overrides' in plan['counterfactuals'][name]:
                for key in ('growth_rates', 'ebit_margins', 'rnd_share_path'):
                    self.assertEqual(changes[key], case['effective_inputs'][key])
            else:
                self.assertEqual(changes, plan['counterfactuals'][name])

    def test_blank_assignment_seals_calculation_conventions(self):
        response = blind.prepare(self.folder, 'Ann', 'Lee')
        rules = response['inputs']['conventions']
        for phrase in ('risk-free rate', 'year 5', 'year 10'):
            self.assertIn(phrase, rules['glide_to_market_v1'])
        self.assertIn('1 - margin_of_safety', rules['entry'])
        self.assertIn('1 - s', rules['timing'])
        self.assertIn('residual cash', rules['owners'])
        self.assertIn('gross debt', rules['owners'])
        self.assertIn('claims', rules['sale'])
        rules['entry'] = 'Use the quote.'
        with self.assertRaisesRegex(ValueError, 'Changed assignment'):
            blind.commit(self.folder, dict(response, rebuild=self.work))

    def test_transcription_and_bad_derivations_fail_before_sealing(self):
        packet = blind.prepare(self.folder, 'Ann', 'Lee')
        copied = dict(years=10, case='charges', base=42.86, case_value=37.64, annual_return=-.0195, entry=32.61)
        self.assertFalse(self.accepted(dict(packet, rebuild=copied)))
        for change in (dict(method='Copied'), dict(entry=32.61), dict(annual_return=-.01), dict(years=True),
                       dict(case='missing'), dict(base=42.86), dict(case_value=37.64), dict(market_dividends=[]),
                       dict(hurdle_sale=float('nan')), dict(market_sale=True), dict(hurdle_dividends=[-1] * 10)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                blind.commit(self.folder, dict(packet, rebuild=dict(self.work, **change)))
        # Invalid attempts did not consume the review.
        blind.commit(self.folder, dict(packet, rebuild=self.work))

    def test_two_basis_points_still_matter_when_the_hurdle_flips(self):
        work = dict(self.work, annual_return=.0999)
        quote = sum(d / 1.0999**n for n, d in enumerate(work['market_dividends'], 1)) + work['market_sale'] / 1.0999**10
        self.result['market_price'] = quote
        self.record['economic_link']['horizons']['10']['irr'] = .1001
        plan = dict(fixture.read(self.folder / 'assumptions.json'), market_price=quote)
        for key, value in [('standard', self.record), ('assumptions', plan), ('valuation', self.result)]:
            (self.folder / (key + '.json')).write_text(json.dumps(value))
        response = dict(blind.prepare(self.folder, 'Ann', 'Lee'), rebuild=work)
        blind.commit(self.folder, response)
        sheet = blind.reveal(self.folder, response)
        self.assertEqual(blind.compare(self.folder, sheet, self.record, self.result)['unresolved'], ['annual_return'])

    def test_offsetting_components_and_material_differences_remain_open(self):
        for name, value, terminal, issue in (('A', 46, 2634, 'base'), ('B', 43.12, 100, 'base_pv/forecast')):
            work = dict(self.work, base=value, base_pv=dict(forecast=value * 100 + 60 - terminal, terminal=terminal))
            response = dict(blind.prepare(self.folder, 'Ann', name), rebuild=work)
            blind.commit(self.folder, response)
            sheet = blind.reveal(self.folder, response)
            self.assertFalse(self.accepted(sheet))
            self.assertIn(issue, blind.compare(self.folder, sheet, self.record, self.result)['unresolved'])

    def test_equal_present_values_cannot_hide_dividends_moved_between_years(self):
        for key, rate, year in (('market_dividends', self.work['annual_return'], 1),
                                ('hurdle_dividends', self.record['owner']['hurdle'], 10)):
            with self.subTest(key=key):
                work = deepcopy(self.work)
                pv = sum(d / (1 + rate)**i for i, d in enumerate(work[key], 1))
                work[key] = [0.] * 10
                work[key][year-1] = pv * (1 + rate)**year
                response = dict(blind.prepare(self.folder, 'Ann', key), rebuild=work)
                blind.commit(self.folder, response)
                sheet = blind.reveal(self.folder, response)
                result = blind.compare(self.folder, sheet, self.record, self.result)
                self.assertEqual(result['unresolved'], [key])
                self.assertGreater(result['reviewer_minus_model'][f'{key}/{year}'], 10)
                self.assertFalse(self.accepted(sheet))

    def test_incomplete_model_receipts_cannot_clear_a_review(self):
        response = dict(blind.prepare(self.folder, 'Ann', 'Lee'), rebuild=self.work)
        blind.commit(self.folder, response)
        sheet = blind.reveal(self.folder, response)
        for key in ('market', 'hurdle'):
            record = deepcopy(self.record)
            link = record['economic_link']
            if key == 'market':
                link['years'].pop()
            else:
                link['horizons']['10']['ceiling_dividends'].pop()
            self.assertFalse(report_eval._independent_numbers(sheet, record, self.result, self.folder))


class LinkedReview(unittest.TestCase):
    def test_linked_edition_checks_receipt_and_keeps_panel_disagreement(self):
        fixture.InitiationTests.setUpClass()
        t = fixture.InitiationTests()
        t.setUp()
        self.addCleanup(t.doCleanups)
        draft = fixture.read(Path(__file__).parent / 'fixtures/decision/initiation-ko.json')
        rubric_fixture.add_sections(draft)
        folder, _ = initiation.build(t.folder, t.prepare(), draft)
        record = fixture.read(folder / 'standard.json')
        result = fixture.read(folder / 'valuation.json')
        memo = (folder / 'memo.md').read_text(encoding='utf-8')
        case = record['cruxes'][0]['case']
        h = record['owner_model']['governing_years']
        row = record['economic_link']['horizons'][str(h)]

        def sheet(name, shift):
            response = blind.prepare(folder, 'Ann', name)
            # Synthetic evidence for the end-to-end receipt check, never real grades.
            work = response['rebuild']
            work.update(method='Repriced the full forecast with annual dividends and independent resale trials.',
                        years=h, case=case, entry=row['entry'], annual_return=row['irr'],
                        market_dividends=[r['dividend'] for r in record['economic_link']['years'][:h]],
                        market_sale=row['sale'], hurdle_dividends=row['ceiling_dividends'], hurdle_sale=row['ceiling_sale'])
            for field, pv, data in (('base', 'base_pv', result['scenarios']['base']),
                                    ('case_value', 'case_pv', result['counterfactuals'][case])):
                work[field] = data['per_share_value'] + shift
                work[pv] = dict(forecast=data['pv_forecast_fcff'] + shift * data['diluted_shares'],
                                terminal=data['pv_terminal_value'])
            blind.commit(folder, response)
            return dict(blind.reveal(folder, response), grades=rubric_fixture.grades(memo, name + ' evaluated '))

        one, two = sheet('Lee', .1), sheet('Kim', 3)
        panel = complete_edition.panel(folder, [one, two])
        self.assertTrue({'buyer evidence', 'path/bear evidence', 'path/base evidence', 'path/bull evidence'}
                        <= {r['id'] for r in panel['holds'] if r['area']=='owner'})
        self.assertIn('rebuild differences', {r['id'] for r in panel['holds']})
        self.assertFalse(panel['rebuilds'][0]['unresolved'])
        self.assertIn('base', panel['rebuilds'][1]['unresolved'])
        with self.assertRaisesRegex(ValueError, 'Duplicate calculation'):
            complete_edition.panel(folder, [one, sheet('Fin', .1)])
        forged = deepcopy(one)
        forged['rebuild']['method'] += ' Revised.'
        invalid = report_eval.evaluate(folder, 'operating', grade_sheet=forged)
        self.assertIn(('judge', 'independent calculation'), {(r['area'], r['id']) for r in invalid['issues']})
        t.request.assert_not_called()
