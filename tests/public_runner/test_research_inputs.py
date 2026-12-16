"""Offline evidence tracing against computed and archived public-run records."""
import copy
import json
import unittest

from investmentideas import memo_standard, research_inputs, valuation
from tests.public_runner.test_valuation import plan
from tests.public_runner.test_workbook_no_operating_income import load as load_rok
from tools.deliver_memos import load


class ResearchInputs(unittest.TestCase):
    def test_numeric_path_coverage_and_no_inferred_citations(self):
        p = plan()
        p['x/y~z'] = [[True, 0, 1.25, '2'], {'value': 12, 'source_refs': ['S2', 'S99']}]
        p['scenarios']['base']['growth_rates'][0] = p['actuals']['revenue']
        packet = research_inputs.trace(p, {}, [{'id': 'S1'}, {'id': 'S2'}])
        rows = packet['inputs']
        self.assertEqual({k: v['value'] for k, v in rows.items()}, dict(memo_standard.numeric_paths(p)))
        self.assertIn('/x~1y~0z/0/1', packet['unresolved'])
        self.assertEqual(rows['/x~1y~0z/1/value']['sources'], ['S2'])
        self.assertEqual(rows['/scenarios/base/growth_rates/0']['kind'], 'assumption')
        self.assertFalse(rows['/scenarios/base/growth_rates/0']['sources'])
        self.assertIn('/actuals/revenue', packet['unresolved'])
        self.assertFalse(packet['cruxes'])

    def test_cases_are_distinct_and_repriced_from_the_same_base(self):
        p = plan()
        p['counterfactuals'] = dict(lower={'ebit_margins': [.06]*5}, twin={'ebit_margins': [.06]*5},
                                    faster={'growth_rates': [.09]*5}, rate={'wacc': .08}, idle={'tax_rate': .25})
        r = valuation.evaluate(p)
        ranked = research_inputs.trace(p, r, [])['cruxes']
        self.assertEqual(research_inputs.ranked_cases(p, r), [x['case'] for x in ranked])
        self.assertEqual({x['case'] for x in ranked}, {'lower', 'rate', 'faster'})
        self.assertEqual([abs(x['delta']) for x in ranked], sorted((abs(x['delta']) for x in ranked), reverse=True))
        for item in ranked:
            self.assertEqual(item['delta'], r['counterfactuals'][item['case']]['per_share_value']
                             - r['scenarios']['base']['per_share_value'])
        r['counterfactuals']['lower']['currency'] = 'EUR'
        r['counterfactuals']['twin']['fixed_input_basis']['reference_scenario'] = 'bear'
        r['counterfactuals']['rate']['cashflows'].pop()
        p['counterfactuals']['faster'] = dict(growth_rates=[.10]*5)
        self.assertFalse(research_inputs.trace(p, r, [])['cruxes'])

    def test_annual_gaps_are_not_filled_or_compounded_through(self):
        rows = [dict(fiscal_year_end=f'{y}-12-31', currency='USD', revenue=y, operating_income=y/2)
                for y in range(2009, 2027)]
        rows[-2]['filing_date'] = '2026-03-01'
        rows[-4]['currency'] = 'EUR'
        rows[-6]['operating_income'] = None
        rows[-7]['fiscal_year_start'] = '2020-10-01'
        rows.append(dict(rows[8], revenue=10))
        s = [dict(id='S1', kind='sec_facts', data={'historical_baseline': {'rows': rows}})]
        p = dict(currency='USD', valuation_date='2026-02-01')
        t = research_inputs.trace(p, {}, s)
        margin, growth = (t['history'][key] for key in ('operating_margin', 'revenue_growth'))
        self.assertEqual(margin['values']['2024'], .5)
        self.assertEqual(max(margin['values']), '2024')
        self.assertFalse(margin['ten_years'])
        self.assertEqual(margin['missing_years'], ['2017', '2020', '2021', '2023'])
        self.assertNotIn('2024', growth['values'])
        self.assertNotIn('2018', growth['values'])
        self.assertAlmostEqual(growth['values']['2019'], 2019/2018-1)

    def test_ko_uses_dated_sec_anchors_and_distinguishes_house_claims(self):
        p, r, s = [load('KO', k) for k in ('assumptions', 'valuation', 'sources')]
        before = copy.deepcopy((p, r, s))
        t = research_inputs.trace(p, r, s)
        self.assertEqual(before, (p, r, s))
        rows = t['inputs']
        self.assertEqual(rows['/market_price']['sources'], ['S1'])
        self.assertEqual(rows['/actuals/revenue']['kind'], 'reported')
        self.assertEqual(rows['/actuals/net_debt']['kind'], 'derived')
        self.assertEqual(rows['/reported_inputs/operating_reference/gross_margin']['kind'], 'derived')
        self.assertEqual(rows['/other_claims_bridge/additional_unidentified_claims']['kind'], 'assumption')
        self.assertEqual(rows['/net_debt_bridge/cash_components/cash_and_short_term_investments/facts/0/value']['sources'],
                         ['S2'])
        self.assertEqual(rows['/rate_history/months/0/1']['sources'], ['S7'])
        self.assertEqual(rows['/counterfactuals/recurring_charges_margin/ebit_margins/0']['kind'], 'assumption')
        self.assertEqual(t['cruxes'][0]['sources'], ['S4', 'S6'])
        self.assertEqual(t['cruxes'][0]['first_effect']['year'], 1)
        self.assertEqual(len(t['cruxes']), 2)
        self.assertTrue(any('Only 2' in x for x in t['gaps']))
        self.assertFalse(t['history']['operating_margin']['ten_years'])
        self.assertEqual(json.loads(json.dumps(t)), t)
        p['actuals']['revenue'] += 1
        s.append(copy.deepcopy(s[0]))
        changed = research_inputs.trace(p, r, s)
        self.assertIn('/actuals/revenue', changed['unresolved'])
        self.assertIn('/market_price', changed['unresolved'])
        self.assertFalse(changed['history'])

    def test_ko_report_history_matches_issuer_and_respects_publication_dates(self):
        p, r, s, h = [load('KO', k) for k in ('assumptions', 'valuation', 'sources', 'history')]
        h['annual']['lines']['operating_income']['sources']['2020']['filed'] = '2030-01-01'
        t = research_inputs.trace(p, r, s, history=h)
        growth = t['history']['revenue_growth']
        self.assertEqual(len(growth['values']), 15)
        self.assertEqual(growth['dates']['2025'], '2025-12-31')
        self.assertEqual(growth['sources'], ['S2'])
        self.assertTrue(growth['filings']['2025']['revenue'])
        self.assertEqual(growth['basis_breaks'], ['2017'])
        self.assertAlmostEqual(growth['values']['2017'], 35410 / 41863 - 1)
        self.assertEqual(growth['filings']['2017']['same_basis_growth'], '0000021344-19-000014')
        self.assertEqual(t['history']['operating_margin']['missing_years'], ['2020'])
        h['cik'] = 1234
        self.assertEqual(len(research_inputs.trace(p, r, s, history=h)['history']['revenue_growth']['values']), 5)

    def test_rok_rejected_segment_income_cannot_reenter_through_the_shorter_baseline(self):
        p, r, s, h = [load_rok(k) for k in ('assumptions', 'valuation', 'sources', 'history')]
        before = copy.deepcopy((s, h))
        series = research_inputs.trace(p, r, s, history=h)['history']
        self.assertFalse(series['operating_margin']['values'])
        # The other two years use pretax income plus net interest expense.
        self.assertEqual(set(series['return_on_invested_capital']['values']), {'2022', '2026'})
        self.assertIn('2025', series['gross_margin']['values'])
        self.assertEqual((s, h), before)

    def test_rejections_require_matching_issuer_anchor_and_available_evidence(self):
        for change in ('issuer', 'anchor', 'currency', 'future'):
            p, r, s, h = [load_rok(k) for k in ('assumptions', 'valuation', 'sources', 'history')]
            if change == 'issuer':
                h['cik'] += 1
            elif change == 'anchor':
                h['annual']['lines']['revenue']['values']['2026'] += 1
            elif change == 'currency':
                h['annual']['lines']['operating_income']['unit'] = 'EUR'
            else:
                line = h['annual']['lines']['operating_income']
                line['not_carried']['2025']['source']['filed'] = '2030-01-01'
                line['face_rejected']['2025']['filed'] = '2030-01-01'
            with self.subTest(change=change):
                series = research_inputs.trace(p, r, s, history=h)['history']
                self.assertIn('2025', series['operating_margin']['values'])

    def test_face_replacement_is_preserved_when_fiscal_labels_differ(self):
        p, r, s, h = [load_rok(k) for k in ('assumptions', 'valuation', 'sources', 'history')]
        source = next(item for item in s if item.get('kind') == 'sec_facts')
        baseline = source.get('historical_baseline') or source['data']['historical_baseline']
        for row in baseline['rows']:
            row['fiscal_year'] = int(row['fiscal_year_end'][:4]) - 1
        line = h['annual']['lines']['operating_income']
        line['not_carried'].clear()
        line['values']['2025'] = 834200000
        line['sources']['2025'] = dict(filed='2026-11-12', accession='replacement')
        series = research_inputs.trace(p, r, s, history=h)['history']
        self.assertEqual(series['operating_margin']['values'], {'2025': .1})
        self.assertEqual(set(series['return_on_invested_capital']['values']), {'2021', '2025'})

    def test_revised_apple_ranks_rates_separately_from_operating_cases(self):
        p, r, s = [load('AAPL', k) for k in ('assumptions', 'valuation', 'sources')]
        t = research_inputs.trace(p, r, s)
        rate, services, iphone = t['cruxes']
        self.assertEqual(rate['category'], 'financial')
        self.assertEqual(rate['drivers'], ['terminal_growth', 'wacc'])
        self.assertEqual(iphone['category'], 'operating')
        self.assertIn('operating_overrides/components/services/growth_rates', services['drivers'])
        self.assertIn('/actuals/shares_outstanding', t['unresolved'])
        text = research_inputs.prompt_context(t)
        self.assertEqual(text, research_inputs.prompt_context(research_inputs.trace(p, r, s[::-1])))
        self.assertLess(len(text), 5000)
        self.assertNotIn('https://', text)
