"""Offline initiation gates for frozen and legacy operating forecasts."""
import copy
import json
import unittest

from investmentideas import forecast_binding as binding, pipeline, valuation
from tools import deliver_memos


def findings(plan, sources, result=None):
    return dict(binding.issues(plan, result or pipeline._evaluate(plan), sources))


class ForecastBindingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.legacy = deliver_memos.load('KO', 'assumptions')
        cls.register = json.loads(deliver_memos.public_register('KO'))
        cls.baseline = pipeline._evaluate(cls.legacy)

    def setUp(self):
        self.plan = copy.deepcopy(self.legacy)
        self.sources = copy.deepcopy(self.register)

    def test_each_legacy_mutation_adds_a_distinct_finding(self):
        before = findings(self.plan, self.sources, self.baseline)
        self.assertIn('binding', before)
        for field, issue in (('ebit_margins', 'margin range'), ('growth_rates', 'growth range'),
                             ('sales_to_capital', 'capital range'), ('tax_rate', 'tax range')):
            with self.subTest(field=field):
                changed = copy.deepcopy(self.plan)
                base = changed['scenarios']['base']
                if field == 'tax_rate':
                    base[field] = .10
                elif field == 'sales_to_capital':
                    base[field] = [x * 2 for x in base[field]]
                    base['sales_to_capital_path'] = list(base[field])
                else:
                    step = .03 if field == 'ebit_margins' else .02
                    base[field] = [x + step for x in base[field]]
                result = pipeline._evaluate(changed)
                self.assertNotEqual(result['scenarios']['base']['per_share_value'],
                                    self.baseline['scenarios']['base']['per_share_value'])
                # Even a stale diagnostic cannot waive the reinvestment check.
                result['reinvestment_continuity'] = self.baseline['reinvestment_continuity']
                added = findings(changed, self.sources, result).keys() - before.keys()
                self.assertIn(issue, added)
                if field == 'sales_to_capital':
                    self.assertIn('capital continuity', added)

    def test_legacy_terminal_return_requires_evidence_in_both_directions(self):
        reference = self.baseline['scenarios']['base']['per_share_value']
        for roic in (.35, .06):
            with self.subTest(roic=roic):
                plan = copy.deepcopy(self.plan)
                spec = plan['scenarios']['base']
                spec.pop('terminal_roic_basis')
                spec['terminal_roic'] = roic
                result = pipeline._evaluate(plan)
                note = findings(plan,self.sources,result)['terminal return']
                self.assertIn(f'{roic:.2%}', note)
                self.assertIn(f'{reference:.2f}', note)
                self.assertAlmostEqual(binding._steady_state(result['scenarios']['base'])[2],reference)
                self.assertIn(f'{roic:.2%} in perpetuity', ' '.join(binding.lines(plan,result,self.sources)))
                text = 'Reported return on incremental capital was 12% over the last fiscal year.'
                source = self.sources[3]
                source['data']['excerpts'] = [dict(text=text)]
                source['evidence_sha256'] = pipeline._digest(source['data'])
                mechanism = (f'The return on incremental capital moves from 12% to {roic:.2%} '
                             'because the next distribution agreements change the share of fleet cost borne by franchisees.')
                for claimed, reason in ((roic,mechanism), (roic+.01,mechanism),
                                        (roic,mechanism.replace('12%', '19%')),
                                        (roic,mechanism.replace(f'{roic:.2%}', '18%'))):
                    item = dict(source_ref=source['id'], observation=text, applied_roic=claimed, mechanism=reason)
                    frozen = dict(plan,forecast_evidence={'terminal_return':item})
                    binding.capture(frozen,self.sources)
                    self.assertEqual('terminal return' in findings(frozen,self.sources,result), claimed!=roic or reason!=mechanism)

    def test_return_sensitivity_reprices_the_years_before_the_glide_ends(self):
        actuals = dict(revenue=1000, net_debt=120, other_equity_claims=10, shares_outstanding=100)
        plan = dict(convention=valuation.GLIDE, initial_rate=.07, terminal_rate=.09, stub_years=.4,
                    terminal_growth=.04, ebit_margins=[.18]*5, growth_rates=[.06]*5,
                    sales_to_capital=1.5, tax_rate=.18)
        for roic in (.06, .20):
            base = valuation._project(actuals,dict(plan,terminal_roic=roic))
            self.assertGreater(base['cashflows'][5]['late_funding_return'],0)
            neutral = valuation._project(actuals,dict(plan,terminal_roic=.09))
            self.assertAlmostEqual(binding._steady_state(base)[2],neutral['per_share_value'])
            alternative = valuation._project(actuals,dict(plan,terminal_roic=.15))
            tail = base['terminal_nopat']*(1-.04/.15)/(.09-.04)
            self.assertAlmostEqual(binding.reprice_return(base,.15,tail),alternative['per_share_value'])

    def test_steady_years_can_take_the_impact_across_the_review_threshold(self):
        from tests.public_runner.test_market_consistency import plan
        inputs = plan(years=6)
        inputs['scenarios']['base']['terminal_roic'] = .091
        result = valuation.evaluate(inputs)
        neutral = result.pop('computed_diagnostics')['base_terminal_return_at_wacc']['per_share_value']
        base = result['scenarios']['base']
        self.assertAlmostEqual(binding._steady_state(base)[2],neutral)
        self.assertAlmostEqual(neutral/base['per_share_value']-1, -.0545, places=4)
        self.assertIn('terminal return',dict(binding._terminal_issue(inputs,result,set())))

    def test_nonfinite_alternative_cannot_be_waived_by_evidence(self):
        inputs = dict(self.plan,forecast_evidence=dict(terminal_return=dict(applied_roic=.35)))
        result = copy.deepcopy(self.baseline)
        result['scenarios']['base'].update(terminal_nopat=1e308,terminal_roic_applied=.35)
        flags = dict(binding._terminal_issue(inputs,result,{'terminal_return'}))
        self.assertIn('nonfinite', flags['terminal return'])
        self.assertIn('no reliable estimate', ' '.join(binding.lines(inputs,result,self.sources)))

    def test_capture_survives_relock_and_replay_cannot_renew_it(self):
        sources = deliver_memos.load('KO', 'sources')
        locked, _, result = pipeline._lock_and_value(self.plan, {'sources': sources})
        self.assertNotIn(binding.BINDING, self.plan)
        self.assertEqual(set(locked[binding.BINDING]), set(valuation.SCENARIOS))
        self.assertEqual(result['scenarios'], self.baseline['scenarios'])
        saved = json.loads(json.dumps(locked))
        resumed, _ = pipeline._lock_plan(saved, sources)
        self.assertFalse(any(k.startswith('binding') for k in findings(resumed, sources)))
        for field in ('input', 'rationale', 'reference', 'evidence'):
            with self.subTest(field=field):
                edited = copy.deepcopy(resumed)
                register = copy.deepcopy(self.register)
                if field == 'input':
                    edited['scenarios']['base']['growth_rates'][-1] += .0001
                if field == 'rationale':
                    edited['scenario_rationales']['base'] += ' An unsupported revision.'
                if field == 'reference':
                    edited['cost_path_reference']['max_operating_margin'] += .03
                if field == 'evidence':
                    register[3]['evidence_sha256'] = '0' * 64
                replay = pipeline._evaluate(edited)
                binding.capture(edited, register)
                self.assertEqual(edited[binding.BINDING], saved[binding.BINDING])
                self.assertIn('binding/base', findings(edited, register, replay))

    def test_correction_with_unchanged_explanation_retains_original_digest(self):
        binding.capture(self.plan, self.sources)
        corrected = copy.deepcopy(self.plan)
        del corrected[binding.BINDING]
        corrected['scenarios']['base']['tax_rate'] = .191
        binding.capture(corrected, self.sources, self.plan)
        self.assertIn('binding/base', findings(corrected, self.sources))
        corrected['scenario_rationales']['base'] += ' Revised for reported foreign tax [S4].'
        binding.capture(corrected, self.sources, self.plan)
        self.assertNotIn('binding/base', findings(corrected, self.sources))

    def test_formatting_disputes_and_changed_source_bytes(self):
        binding.capture(self.plan, self.sources)
        for field in ('space','extra','dispute','source','anchor'):
            p = copy.deepcopy(self.plan)
            register = copy.deepcopy(self.sources)
            if field in ('space','extra'):
                p['scenarios']['base']['tax_rate'] += .001
                p['scenario_rationales']['base'] += '  '
                if field=='extra':
                    p['capital_efficiency_basis'] = {'base':' '}
                binding.capture(p,register,self.plan)
            if field=='dispute':
                p['counterfactuals']['recurring_charges_margin']['ebit_margins'][0] -= .02
            if field=='source':
                register[3]['data']['extra']='different input under the same source ID'
            if field=='anchor':
                p['valuation_timing']['anchor_date']='2025-12-30'
            self.assertIn('binding/base',findings(p,register,self.baseline),field)

    def test_accepted_plans_need_support_for_deterioration_as_well_as_recovery(self):
        def accepted(shift):
            p = copy.deepcopy(self.plan)
            for scenario in [*p['scenarios'].values(), *p['counterfactuals'].values()]:
                if 'ebit_margins' not in scenario:
                    continue
                scenario['ebit_margins'] = [m+shift for m in scenario['ebit_margins']]
            binding.capture(p,self.sources)
            return findings(p,self.sources)
        middle = accepted(-.03)
        self.assertIn('terminal fade', middle)
        self.assertIn('peak evidence', accepted(0.).keys()-middle.keys())
        self.assertIn('margin decline', accepted(-.06).keys()-middle.keys())
        self.plan['cost_path_reference']['min_operating_margin'] = .27
        self.assertIn('trough evidence',accepted(-.06))

    def test_component_paths_are_bound_and_checked_on_applied_growth(self):
        plan = deliver_memos.load('AAPL', 'assumptions')
        sources = json.loads(deliver_memos.public_register('AAPL'))
        binding.capture(plan, sources)
        base = plan['operating_model']['scenarios']['base']
        base['components']['iPhone']['growth_rates'][3] += .3
        errors = findings(plan, sources)
        self.assertIn('binding/base', errors)
        self.assertIn('year 4', errors['growth range'])

    def test_policy_threshold_in_both_directions_and_incomplete_panel(self):
        before = findings(self.plan, self.sources, self.baseline)
        self.assertTrue({'country risk', 'peak margin', 'peak evidence'} <= before.keys())
        for key, issue in ((binding.COUNTRY, 'country risk'), (binding.PEAK, 'peak margin')):
            for change in (-.051, -.05, .05, .051):
                with self.subTest(key=key, change=change):
                    result = copy.deepcopy(self.baseline)
                    row = next(row for row in result['convention_panel']['rows'] if row['name'] == key)
                    base = result['scenarios']['base']['per_share_value']
                    row['per_share_value'] = base * (1 + change)
                    row.update(valuation._value_change(row['per_share_value'], base))
                    self.assertEqual(issue in findings(self.plan, self.sources, result), abs(change) > .05)
            row['percent_delta'] = 0
            self.assertIn('reconcile', findings(self.plan, self.sources, result)[issue])
            result['convention_panel']['rows'].remove(row)
            self.assertIn('missing', findings(self.plan, self.sources, result)[issue])

    def test_reader_context_and_materiality_are_separate_from_price(self):
        lines = ' '.join(binding.lines(self.plan, self.baseline, self.sources))
        for text in ('0.44×', '0.80×', '0.55×', '35.04%', '28.71%', '$38.25', '$38.68', '$48.90', '$49.57'):
            self.assertIn(text, lines)
        self.assertAlmostEqual(self.baseline['scenarios']['base']['per_share_value'], 42.8625076613)
        self.assertEqual(self.plan, self.legacy)

    def _evidence(self):
        # Synthetic measured observations make the control eligible for review.
        records = {
            'terminal_fade': ('The reported return on invested capital was 18.22% in the last fiscal year.',
                              'Distribution contracts expire in a decade, reducing ROIC from the median 18.22% to 8.74%.'),
            'peak_margin': ('Automating the bottling line cut its operating costs by 12% in 2025.',
                            'The rollout to remaining plants raises the consolidated margin.'),
            'country_risk': ('We hedge 90% of our foreign currency exposure through 2032.',
                             'Those foreign hedges reduce incremental volatility during most of the forecast.'),
            'growth': ('The order book shows a 20% annual increase in contracted volume.',
                       'The new contracts support faster revenue growth in the first three years.'),
        }
        source = self.sources[3]
        source['data']['excerpts'] = [{'text': text} for text, _ in records.values()]
        source['evidence_sha256'] = pipeline._digest(source['data'])
        self.plan['forecast_evidence'] = {
            key: dict(source_ref=source['id'], observation=text, mechanism=reason)
            for key, (text, reason) in records.items()
        }

    def test_only_matched_timely_evidence_can_resolve_policy_flags(self):
        self._evidence()
        binding.capture(self.plan, self.sources)
        self.assertEqual(findings(self.plan, self.sources, self.baseline), {})
        self.assertEqual(pipeline._evaluate(self.plan), self.baseline)
        for fault in ('stale', 'missing', 'late', 'secondary', 'filler', 'edited', 'uncited', 'unrelated'):
            with self.subTest(fault=fault):
                plan, sources = copy.deepcopy(self.plan), copy.deepcopy(self.sources)
                record = plan['forecast_evidence']['country_risk']
                if fault == 'stale':
                    sources[3]['data']['excerpts'].append({'text': 'Changed bytes'})
                elif fault == 'missing':
                    record['observation'] += ' Claims not printed.'
                elif fault == 'late':
                    sources[3]['published_at'] = '2026-11-28'
                elif fault == 'secondary':
                    sources[3]['source_tier'] = 'secondary'
                elif fault == 'filler':
                    record['mechanism'] = 'country ' * 10
                elif fault == 'edited':
                    record['mechanism'] += ' Added after the freeze.'
                elif fault == 'uncited':
                    record['source_ref'] = 'S999'
                elif fault == 'unrelated':
                    record['observation'] = plan['forecast_evidence']['growth']['observation']
                if fault != 'edited':
                    plan.pop(binding.BINDING)
                    binding.capture(plan, sources)
                self.assertIn('country risk', findings(plan, sources, self.baseline))

    def test_upper_quartile_growth_requires_evidence_even_inside_stress_band(self):
        self.plan['scenarios']['base']['growth_rates'] = [.125] * 10
        self.plan['scenarios']['bull']['growth_rates'] = [.14] * 10
        result = pipeline._evaluate(self.plan)
        result.pop('base_rates')
        errors = findings(self.plan, self.sources, result)
        self.assertNotIn('growth range', errors)
        self.assertIn('growth evidence', errors)
        self._evidence()
        binding.capture(self.plan, self.sources)
        self.assertEqual(findings(self.plan, self.sources, result), {})


if __name__ == '__main__':
    unittest.main()
