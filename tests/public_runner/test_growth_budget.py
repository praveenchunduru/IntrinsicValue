"""Test spending, earnings and shareholder returns separately, including contrary cases."""
from copy import deepcopy
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from investmentideas import (complete_edition, fieldwork, growth_budget as budget,
                             investment_studies, owner_cash, pipeline, valuation)
from tests.public_runner.test_investment_studies import inputs

OWNER = dict(hurdle=.10, margin_of_safety=.15)


def example():
    plan, sources = inputs()
    plan['reported_inputs'] = dict(operating_reference=dict(
        currency='USD', period=dict(start_date='2025-01-01', end_date='2025-12-31'),
        lines=dict(operating_income=dict(basis='reported', value=200, source_refs=['S1']))))
    pin(plan, sources)
    return plan, sources


def pin(plan, sources):
    plan['reinvestment_reference'] = pipeline.reinvestment_reference(sources)
    sources[0]['evidence_sha256'] = pipeline._digest(sources[0]['data'])


def exhibits(plan, sources, gaps=None):
    result = valuation.evaluate(plan)
    rows = investment_studies.studies(plan, result, sources, owner=OWNER, gaps=gaps)
    return {x['id']: x['text'] for x in rows}


class GrowthBudget(unittest.TestCase):
    def test_two_changes_conserve_their_own_budget_and_leave_the_other_untouched(self):
        rows = [dict(nopat=p, net_reinvestment=b) for p, b in [(10, 0), (12, 20), (13, 5), (16, 5)]]
        result = budget.alternatives(rows, .1)
        self.assertAlmostEqual(result['required'], .20)
        self.assertEqual(result['fixed_spend'], [(12, 20), (12.5, 5), (13, 5)])
        self.assertEqual(result['fixed_profit'], [(12, 20), (13, 10), (16, 30)])
        self.assertAlmostEqual(result['profit_change'], -3)
        self.assertAlmostEqual(result['extra_capital'], 30)
        more = budget.alternatives(rows, .40)
        self.assertAlmostEqual(more['profit_change'], 6)
        self.assertAlmostEqual(more['extra_capital'], -15)
        for multiple in (1e-6, 1000., 1e9):
            scaled = budget.alternatives([{k: v * multiple for k, v in x.items()} for x in rows], .1)
            for key in ('profit_change', 'extra_capital', 'spent', 'gain'):
                self.assertAlmostEqual(result[key], scaled[key] / multiple)
            self.assertAlmostEqual(result['required'], scaled['required'])

    def test_dcf_and_owner_reprice_without_touching_the_stub_or_the_source(self):
        p, s = example()
        result = valuation.evaluate(p)
        baseline = result['scenarios']['base']
        before = deepcopy((p, s, result))
        flows = baseline['cashflows']
        test = budget.alternatives(flows, .20)
        for policy in ('fixed_spend', 'fixed_profit'):
            case = budget.ledger(baseline, test[policy])
            self.assertEqual(case['cashflows'][:-3], flows[:-3])
            earnings = flows[-4]['nopat']
            pv = math.fsum(r['pv_fcff'] for r in flows[:-3])
            for prior, r in zip(flows[-4:], flows[-3:]):
                if policy == 'fixed_profit':
                    capex = (r['nopat'] - prior['nopat']) * 5
                    earnings = r['nopat']
                else:
                    capex = r['net_reinvestment']
                    earnings += .2 * capex
                pv += (earnings - capex) * r['discount_factor']
            tail = baseline['pv_terminal_value'] * earnings / flows[-1]['nopat']
            self.assertAlmostEqual(case['per_share_value'], (pv + tail - 50) / 100)
            for row in case['cashflows']:
                self.assertAlmostEqual(row['fcff'], row['nopat'] - row['net_reinvestment'])
            owner = owner_cash.price(owner_cash.assumptions(p, case), OWNER)
            self.assertAlmostEqual(owner['horizons']['10']['irr'], .0868 if policy == 'fixed_spend' else .0912, places=4)
        self.assertEqual(before, (p, s, result))
        text = exhibits(p, s)['model-growth-budget']
        self.assertIn('| Base | 32.00% | 20.00%', text)
        self.assertIn('$31.59 / 9.28% | $30.17 / 8.68% | $31.20 / 9.12%', text)

    def test_buffer_crossing_is_a_comparison_only(self):
        p, s = example()
        result = valuation.evaluate(p)
        matched = budget.matched_history(p, s)
        before = deepcopy((p, result))
        text = budget.study(p, result, matched, dict(hurdle=.09, margin_of_safety=0))['text']
        self.assertIn('Base at 20.00% with fixed spend now misses', text)
        self.assertNotIn('Base at 20.00% with fixed profit now misses', text)
        self.assertEqual(before, (p, result))

    def test_tax_only_move_and_separate_terminal_research_do_not_create_extra_profit(self):
        p, s = example()
        p['counterfactuals'] = {'higher_tax': dict(tax_rate=.3)}
        for case in p['scenarios'].values():
            case.update(terminal_tax_rate=.25, rnd_share_path=[.1] * 10, rnd_basis='reported_share')
        base = valuation.evaluate(p)['scenarios']['base']
        self.assertGreater(base['terminal_rnd_net_investment'], 0)
        path = budget.alternatives(base['cashflows'], .2)['fixed_spend']
        changed = budget.ledger(base, path, [.1] * 10)
        expected = path[-1][0] * .75 / .8 + base['terminal_rnd_net_investment']
        self.assertAlmostEqual(changed['terminal_nopat'], expected)
        self.assertAlmostEqual(changed['terminal_fcff'], expected * (1 - base['terminal_reinvestment_rate']))
        text = exhibits(p, s)['model-growth-budget']
        self.assertIn('| higher tax | 28.00% | 17.50%', text)
        self.assertNotIn('unresolved', text)

    def test_impossible_cases_leave_other_periods_and_alternatives_visible(self):
        p, s = example()
        s[0]['data']['historical_baseline']['rows'].insert(0, dict(
            fiscal_year_start='2021-01-01', fiscal_year_end='2021-12-31', currency='USD',
            revenue=600, operating_income=0, invested_capital=530))
        pin(p, s)
        p['counterfactuals'] = {'capex': dict(sales_to_capital=.45),
                                'stock': dict(working_capital_ratio=.85),
                                'lab': dict(sales_to_capital=.4, rnd_share_path=[.1]*7 + [.8,.8,.1])}
        text = exhibits(p, s)['model-growth-budget']
        def line(label, rate):
            return next(r for r in text.splitlines() if r.startswith('| ' + label + ' |') and rate in r)
        self.assertIn('$30.23 /', line('capex', ' 20.00%'))
        self.assertIn('Infeasible | $26.28 /', line('capex', ' 200.00%'))
        self.assertIn('| Infeasible |', line('lab', ' 20.00%'))
        self.assertTrue(line('stock', ' 20.00%').endswith('| Infeasible |'))

    def test_gaps_in_sources_do_not_move_the_other_historical_studies(self):
        for error in ('substring', 'period', 'future', 'conflict', 'digest', 'units', 'stale'):
            p, s = example()
            a = p['reported_inputs']['operating_reference']
            data = s[0]['data']
            history = data['historical_baseline']
            if error == 'substring':
                a['lines']['operating_income']['source_refs'] = 'S10'
            if error == 'period':
                a['period']['start_date'] = '2025-11-30'
            if error == 'future':
                history['rows'][0]['filing_date'] = '2027-01-29'
            if error == 'conflict':
                s[0]['historical_baseline'] = deepcopy(history)
                s[0]['historical_baseline']['rows'][-1]['invested_capital'] = 1300
            if error == 'units':
                history['rows'][1]['currency'] = 'CAD'
            if error == 'stale':
                data['selection']['as_of'] = '2025-12-01'
            if error == 'digest':
                history['rows'][0]['invested_capital'] = 620
            else:
                pin(p, s)
            with self.subTest(error=error):
                gaps = []
                out = exhibits(p, s, gaps)
                self.assertNotIn('model-growth-budget', out)
                self.assertNotIn('model-reinvestment-reset', out)
                self.assertNotIn('75.00%', out['model-duration'])
                self.assertTrue(any('growth budget' in g for g in gaps))

    def test_a_quote_cannot_borrow_another_issuers_history(self):
        p, s = example()
        s[0]['data']['metadata'].update(ticker='AAPL', cik=320193)
        s[2]['data']['symbol'] = 'NVDA'
        pin(p, s)
        gaps = []
        self.assertEqual(exhibits(p, s, gaps), {})
        self.assertTrue(any('quote' in g for g in gaps))
        s[2]['data']['symbol'] = 'AAPL'
        self.assertIn('model-growth-budget', exhibits(p, s))

    def test_peer_order_does_not_override_the_issuer(self):
        p, s = example()
        peer = deepcopy(s[0])
        peer['id'] = 'S4'
        peer['data']['metadata']['cik'] = 100
        peer['data']['historical_baseline']['rows'][-1]['revenue'] = 1200
        peer['evidence_sha256'] = pipeline._digest(peer['data'])
        one = exhibits(p, [peer] + s)
        two = exhibits(p, s + [peer])
        self.assertEqual(one['model-growth-budget'], two['model-growth-budget'])

    def test_both_owner_and_legacy_dcf_preserve_working_capital(self):
        p, s = example()
        p['scenarios']['base']['working_capital_ratio'] = .85
        rows = exhibits(p, s)
        self.assertIn('Infeasible', rows['model-reinvestment-reset'])
        self.assertIn('Infeasible', rows['model-growth-budget'])
        self.assertNotIn('$28.31', rows['model-reinvestment-reset'])

    def test_withdraw_or_decline_does_not_borrow_the_growth_formula(self):
        rows = [dict(nopat=i+1, net_reinvestment=5) for i in range(4)]
        for change in (dict(nopat=2), dict(net_reinvestment=0), dict(counted_fraction=.9),
                       dict(net_reinvestment=False), dict(phase='steady_state')):
            with self.assertRaises(ValueError):
                budget.alternatives([*rows[:-1], dict(rows[-1], **change)], .20)
        for invalid in (0, -.02, True, math.nan, math.inf):
            with self.assertRaises(ValueError):
                budget.alternatives(rows, invalid)

    def test_research_replay_fails_if_the_comparison_is_edited(self):
        p, s = example()
        result = valuation.evaluate(p)
        with TemporaryDirectory() as folder:
            record = {}
            rows, receipt = fieldwork.assemble(Path(folder), p, result, s, record, None)
            self.assertIn('model-growth-budget', receipt['generated'])
            text, manifest = complete_edition.attach('Draft', rows)
            record.update(studies=manifest, research=receipt)
            self.assertTrue(fieldwork.verify(Path(folder), text, p, result, s, record))
            self.assertFalse(fieldwork.verify(Path(folder), text.replace('$30.17', '$30.18'),
                                              p, result, s, record))
