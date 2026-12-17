"""Synthetic per-share inputs, with no issuer, quote or provider calls."""
import copy
import json
import math
import unittest

from investmentideas import memo_standard, pipeline, risk_review
from investmentideas.owner_evidence import basis_issues, build_owner_evidence
from investmentideas.owner_returns import owner_return


def example(weights=(.25, .5, .25)):
    scenarios = {name: dict(probability=p) for name, p in zip(('bear', 'base', 'bull'), weights)}
    plan = dict(currency='EUR', market_price=100, valuation_date='2024-03-01', scenarios=scenarios,
                input_dates=dict(market_price=dict(observed_at='2024-02-29T20:00:00Z')))
    result = copy.deepcopy(plan)
    for case in result['scenarios'].values():
        case.update(enterprise_value=10_000, per_share_value=999, cashflows=[dict(fcff=2_000)])
    inputs = dict(hurdle=.10, margin_of_safety=.15,
                  alternative='A comparable investment compounds at ten percent.',
                  probability_basis='The valuation supplies the joint scenario weights.',
                  paths=dict(
                      bear=dict(dividends=0, exit_price={'5': 0, '10': 0},
                                basis='No payout or recovery after the lease expires [S1].'),
                      base=dict(dividends=10, eps={'5': 5, '10': 5}, exit_pe=20,
                                basis='Flat annual earnings and a constant multiple [S1].'),
                      bull=dict(dividends=list(range(1, 11)), eps={'5': 10, '10': 20},
                                exit_pe={'5': 20, '10': 15},
                                basis='Higher volume funds rising payouts despite a lower exit multiple [S2].')))
    return plan, result, inputs


class OwnerEvidenceTests(unittest.TestCase):
    def test_each_assumption_requires_its_own_verified_primary_observation(self):
        fact = 'Cash dividends reached $5 million after new deliveries.'
        quote = f'“{fact}” [S1] '
        def source(key, excerpt):
            data = dict(excerpts=[excerpt], metadata=dict(filingDate='2024-02-25', ticker='KO'))
            return dict(id=key, kind='sec_filing', source_tier='regulatory_primary',
                        evidence_sha256=pipeline._digest(data), data=data)
        sources = [source('S1',dict(text='Annual report. '+fact.replace(' ', '  '))),
                   source('S2','The holding company issued additional shares.')]
        plan, result, inputs = example((0,1,0))
        for path in inputs['paths'].values():
            path['basis'] = quote+'Lower volumes limit dividend growth and the sale multiple.'
        model = dict(buyer_growth=.03, buyer_roe=.14,
                     basis=quote+'Use 3% growth at 14% ROE with a 10% hurdle for this market.')
        def findings():
            evidence = build_owner_evidence(plan,result,inputs,source_ids={'S1','S2'})
            self.assertEqual('computed',evidence['status'])
            record = dict(ticker='KO',owner=evidence['owner'],owner_model=model)
            primary = risk_review._primary(sources, plan['valuation_date'])[1]
            return set(dict(basis_issues(record,primary,sources)))
        self.assertEqual(set(),findings())
        first = sources[0]
        peer = copy.deepcopy(first)
        peer['data']['metadata'].update(ticker='AAPL', cik=320193)
        peer['evidence_sha256'] = pipeline._digest(peer['data'])
        sources[0] = peer
        self.assertEqual({'buyer evidence','path/base evidence','path/bear evidence','path/bull evidence'},
                         findings())
        sources[0] = first
        path = inputs['paths']['bear']
        before = path['basis']
        for changed in (before.replace('[S1]','[S2]'),before.replace('$5','$7'),
                        before.replace(quote,'[S1] ')):
            path['basis'] = changed
            self.assertEqual({'path/bear evidence'},findings())
        path['basis'] = before
        for change in (dict(evidence_sha256='stale'),dict(source_tier='secondary'),
                       dict(published_on='2024-04-01')):
            original = sources[0]
            sources[0] = dict(original,**change)
            self.assertEqual({'buyer evidence','path/base evidence','path/bear evidence','path/bull evidence'},
                             findings())
            sources[0] = original
        model['basis'] = quote+'Clouds shifted 3% as 14% of the valley reached 10% humidity.'
        self.assertEqual({'buyer rationale'},findings())
        model['basis'] = model['basis'].replace(quote,'[S1] ')
        self.assertEqual({'buyer rationale','buyer evidence'},findings())

    def test_owner_anchors_replay_in_both_horizons(self):
        plan, result, inputs = example()
        before = copy.deepcopy((plan, result, inputs))
        evidence = build_owner_evidence(plan, result, inputs, source_ids={'S1', 'S2'})
        self.assertEqual((plan, result, inputs), before)
        self.assertEqual(evidence['status'], 'computed', evidence['gaps'])
        owner, markdown = evidence['owner'], evidence['markdown']
        report = memo_standard.audit(markdown, plan, result, dict(owner=owner), {}, {}, {}, {'S1', 'S2'})
        self.assertEqual(report['gates']['owner_returns'], [])
        self.assertIn('€100.00', markdown)
        self.assertIn('2024-02-29', markdown)
        self.assertIn('2024-03-01', markdown)
        for h, sale in (('5', '2029-02-28'), ('10', '2034-02-28')):
            self.assertEqual(owner[h]['sale_date'], sale)
            mix = evidence['computed'][h]
            self.assertEqual(mix, report['computed'][h])
            self.assertEqual(mix['cases']['bear']['irr'], -1)
            self.assertIsNone(evidence['repricing'][h]['bear']['buffered_irr'])
            self.assertEqual(mix['cases']['bull']['dividends'], list(range(1, int(h) + 1)))
            expected = mix['expected_cashflow_return']
            self.assertEqual(expected['exit_price'], 100 if h == '5' else 125)
            self.assertEqual(expected['cashflows'][1], 5.25)
            self.assertEqual(expected['cashflows'][-1], expected['exit_price'] + 5 + .25 * int(h))
            self.assertNotAlmostEqual(expected['irr'], mix['mean_irr'])
            self.assertAlmostEqual(owner[h]['ceiling_irr'], .10)
            self.assertGreater(owner[h]['buffered_irr'], .10)
            self.assertAlmostEqual(owner[h]['buffered_entry'], .85 * expected['entry_ceiling'])
            self.assertAlmostEqual(expected['alternative_wealth'], 100 * 1.10 ** int(h))

    def test_consistent_returns_cannot_swap_the_case_weights(self):
        plan,result,_=example((0,1,0))
        alternative=build_owner_evidence(*example((0,0,1)))
        gates=memo_standard.audit(alternative['markdown'],plan,result,
                 dict(owner=alternative['owner']),{},{},{},{'S1','S2'})['gates']
        self.assertEqual(len(gates['owner_returns']),2)

    def test_base_only_does_not_assign_odds_to_stresses(self):
        evidence = build_owner_evidence(*example((0, 1, 0)))
        self.assertIn('Zero-weight paths are stress tests', evidence['markdown'])
        for h in ('5', '10'):
            self.assertAlmostEqual(evidence['owner'][h]['irr'], .10)
            self.assertEqual(evidence['computed'][h]['probability_below_hurdle'], 0)
            self.assertAlmostEqual(evidence['owner'][h]['buffered_entry'], 85)
            test = evidence['repricing'][h]['base']
            self.assertAlmostEqual(test['required_exit'], 100)
            self.assertAlmostEqual(test['break_even_pe'], 20)

    def test_cash_flows_exactly_at_the_hurdle_do_not_count_as_misses(self):
        plan, result, inputs = example()
        for payout, probability in ((10, .25), (9.999999, .75)):
            inputs['paths']['base']['dividends'] = payout
            evidence = build_owner_evidence(plan, result, inputs)
            for h in ('5', '10'):
                self.assertEqual(evidence['computed'][h]['probability_below_hurdle'], probability)

    def test_missing_exit_only_permits_a_conditional_threshold(self):
        plan, result, inputs = example()
        del inputs['paths']['bull']['exit_pe']
        evidence = build_owner_evidence(plan, result, inputs)
        self.assertEqual(evidence['status'], 'incomplete')
        self.assertIsNone(evidence['owner'])
        self.assertFalse(evidence['computed'])
        for h, prices in evidence['required_exit'].items():
            self.assertAlmostEqual(prices['bear'], 100 * 1.10 ** int(h))
            check = owner_return(100, list(range(1, int(h) + 1)), prices['bull'],
                                 hurdle=.10, margin_of_safety=0)
            self.assertAlmostEqual(check['irr'], .10)

    def test_no_negative_sale_needed_when_dividends_alone_cover_the_hurdle(self):
        plan, result, inputs = example()
        inputs['paths']['base']['dividends'] = 40
        evidence = build_owner_evidence(plan, result, inputs)
        for h in ('5', '10'):
            self.assertEqual(evidence['repricing'][h]['base']['required_exit'], 0)
            self.assertEqual(evidence['repricing'][h]['base']['break_even_pe'], 0)

    def test_fail_closed_on_unsupported_or_inconsistent_data(self):
        for change in (
                lambda p, r, i: p.update(family='bank'),
                lambda p, r, i: r.update(model='dividend-discount'),
                lambda p, r, i: p.pop('market_price'),
                lambda p, r, i: p.update(market_price=0),
                lambda p, r, i: r.update(market_price=101),
                lambda p, r, i: r.update(currency='USD'),
                lambda p, r, i: r.update(valuation_date='2024-03-02'),
                lambda p, r, i: p['input_dates']['market_price'].update(observed_at='2024-04-01'),
                lambda p, r, i: r['scenarios']['bull'].update(probability=.3),
                lambda p, r, i: i.update(hurdle=math.nan),
                lambda p, r, i: i.update(hurdle=1e15),
                lambda p, r, i: i.update(margin_of_safety=True),
                lambda p, r, i: i.pop('alternative'),
                lambda p, r, i: i['paths'].pop('bear'),
                lambda p, r, i: i['paths']['base'].update(dividends=[1] * 9),
                lambda p, r, i: i['paths']['base'].update(dividends=False),
                lambda p, r, i: i['paths']['base'].update(probability=1),
                lambda p, r, i: i['paths']['base'].update(exit_price={'5': 60, '10': 120}),
                lambda p, r, i: i['paths']['base'].update(basis='Unsupported source [S3].'),
                lambda p, r, i: i['paths']['base'].update(exit_pe=math.inf),
                lambda p, r, i: i['paths']['base'].update(eps={'5': -1, '10': 2})):
            with self.subTest(change=change):
                data = example()
                change(*data)
                evidence = build_owner_evidence(*data, source_ids={'S1', 'S2'})
                self.assertEqual(evidence['status'], 'incomplete')
                self.assertIsNone(evidence['owner'])
                self.assertTrue(evidence['gaps'])
                json.dumps(evidence, allow_nan=False)
        plan, result, _ = example()
        self.assertFalse(build_owner_evidence(plan, result)['required_exit'])
        self.assertFalse(build_owner_evidence(*example(), source_ids={'S1'})['required_exit'])
