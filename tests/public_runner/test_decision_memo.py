"""Cross-check the price solutions independently, then test the delivered reading copy."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from investmentideas import decision_memo as memo, evidence_tables, memo_html, pipeline, quality, valuation, web
from tests.public_runner.test_valuation import plan
from tools import deliver_memos, public_memos


class JointEconomicsTests(unittest.TestCase):
    def test_supplied_forecast_does_not_inherit_the_original_sampling_claim(self):
        p, r, _ = deliver_memos.example('KO')
        style = pipeline._style(p, r)
        state = {'budget_preflight': {'plan_samples': 3}, 'provided_forecast_digest': 'analyst'}
        # Both a fresh supplied plan and an edited plan after three model calls.
        for prior in (None, {'sample_count': 3, 'method': 'mean'}):
            state['plan_consensus'] = prior
            self.assertIsNone(pipeline._sample_note(r, style, state))
            self.assertEqual(pipeline._sample_notes(r, style, state), [])
            self.assertIs(state['plan_consensus'], prior)
        self.assertIn('requested three samples', pipeline._sample_note(r, style, {'budget_preflight': state['budget_preflight']}))

    def test_rate_disclosure_follows_the_pricing_rule_even_when_no_rate_matches(self):
        for linked in (True, False):
            p = plan()
            p['market_price'] = 1000000
            for scenario in p['scenarios'].values():
                scenario.update(terminal_roic_follows_rate=linked, terminal_growth=.0049)
            r = pipeline._evaluate(p)
            row = r['implied_return_at_price']['scenarios']['base']
            self.assertIsNone(row['implied_return'])
            # The two search floors coincide. Only one changes the terminal return.
            self.assertAlmostEqual(row['search_floor'], .005)
            self.assertIs(row['terminal_return_tracks_rate'], linked)
            self.assertIs(pipeline._implied_follows(r['implied_return_at_price']), linked)

    def test_flat_rate_disclosure_tracks_base_and_mixed_scenarios(self):
        p, r, _ = deliver_memos.example('KO')
        first = pipeline.computed_summary(p, r)
        self.assertIn('terminal growth stays fixed', first)
        self.assertIn('new capital earns the tested discount rate', first)
        self.assertIn('4.0% (no-growth equivalent)', first)
        self.assertIn('below the 4.94% terminal growth assumption', memo.rate_test(r))
        self.assertIn('no-growth equivalent', r['implied_return_at_price']['basis'])
        detail, _ = pipeline._requirement_detail(r, pipeline._style(p, r))
        self.assertIn('bear, base and bull cases', '\n'.join(detail))
        self.assertIn('no-growth equivalent', '\n'.join(detail))
        p = plan()
        p['market_price'] = 23
        self.assertNotIn('earns the tested discount rate', pipeline.computed_summary(p, pipeline._evaluate(p)))
        p['scenarios']['bear']['terminal_roic_basis'] = 'terminal_rate'
        self.assertIn('only in the scenarios', pipeline.computed_summary(p, pipeline._evaluate(p)))

    def test_no_growth_equivalent_includes_equality_without_claiming_outside_funding(self):
        p = plan()
        p['actuals']['net_debt'] = 0
        for name, scenario in p['scenarios'].items():
            scenario.update(growth_rates=[0]*5, ebit_margins=[.2]*5, probability=float(name == 'base'),
                            terminal_roic_basis='terminal_rate', terminal_growth=.02)
        # $1.50 of annual operating profit per share gives a known rate at each quote.
        for price, rate in ((150, .01), (75, .02), (50, .03)):
            with self.subTest(rate=rate):
                p['market_price'] = price
                r = pipeline._evaluate(p)
                row = r['implied_return_at_price']['scenarios']['base']
                self.assertAlmostEqual(row['implied_return'], rate)
                for text in (memo.rate_test(r), memo.rate_test(r, warning_only=True), pipeline.computed_summary(p, r)):
                    self.assertEqual('no-growth equivalent' in text, rate <= .02)
                self.assertEqual('outside funding indefinitely' in memo.rate_test(r), rate < .02)

    def test_benefit_label_describes_what_was_deducted(self):
        for types, expected in [
                (['pension_plans'], 'unfunded pension obligations'),
                (['other_postretirement_plans'], 'other postretirement liabilities'),
                (['pension_plans']*2 + ['other_postretirement_plans']*2, 'pension and other postretirement liabilities'),
                (['combined_plans'], 'pension and other postretirement liabilities'),
                (['postemployment'], 'postemployment liabilities'),
                ([], 'defined-benefit liabilities')]:
            item = {'liability_lines': [{'plan': name} for name in types]}
            self.assertEqual(pipeline._benefit_label(item), f'Less {expected}, before tax')

    def test_joint_rates_recompute_investment_and_discount_each_flow(self):
        p, r, _ = deliver_memos.example('KO')
        base = r['scenarios']['base']
        given = p['scenarios']['base']
        panel = {row['name']: row['per_share_value'] for row in r['convention_panel']['rows']}
        rows = r['durable_returns_test']['rows']
        self.assertEqual(len(rows), 6)
        for row, value in zip(rows, (base['per_share_value'], panel['terminal_return_15_percent'],
                                     panel['terminal_return_25_percent'], panel['constant_initial_rate'])):
            self.assertAlmostEqual(row['per_share_value'], value)
        self.assertAlmostEqual(rows[0]['growth_solutions'][0], r['price_attribution']['constant_annual_growth'])
        for row in rows:
            ret, rate = row['terminal_return'], row['terminal_rate']
            self.assertAlmostEqual(row['reinvestment_rate'], base['terminal_growth'] / ret)
            growth, = row['growth_solutions']
            for sales_path, target in ((given['growth_rates'], row['per_share_value']), ([growth]*10, p['market_price'])):
                pv, sales = 0, p['actuals']['revenue']
                factor = (1 + base['initial_rate']) ** base['stub_years']
                for year, growth_rate in enumerate(sales_path):
                    new_sales = sales * (1 + growth_rate)
                    nopat = new_sales * given['ebit_margins'][year] * (1 - given['tax_rate'])
                    capital = (new_sales - sales) / given['sales_to_capital'][year]
                    factor /= 1 + (rate if row['discount_path'] == 'flat' else r['discounting']['base_rate_path'][year])
                    pv += (nopat - capital) * factor * (1 - base['stub_years'] if not year else 1)
                    sales = new_sales
                pv += nopat * factor * (1 - base['terminal_growth']/ret) / (rate - base['terminal_growth'])
                equity = pv - base['net_debt'] + base['nonoperating_assets'] - base['other_equity_claims']
                self.assertAlmostEqual(equity / base['diluted_shares'], target, places=6)
        self.assertNotIn('durable_returns_test', deliver_memos.example('AAPL')[1])

    def test_overlapping_segments_never_assert_an_unverified_reconciliation(self):
        source = next(s for s in deliver_memos.load('KO', 'sources') if s.get('breakdown_tables'))
        tables = source['breakdown_tables']
        for total in (47_941_000_000, 52_000_000_000, None):
            lines, _ = evidence_tables.breakdown_markdown(tables, source['id'],
                consolidated_revenue={'2025-12-31': total})
            text = '\n'.join(lines)
            self.assertIn('Segment rows can overlap', text)
            self.assertNotIn('shown sum to', text)
            self.assertNotIn('$865M', text)
            if total == 47_941_000_000:
                self.assertIn('Consolidated revenue for the year ended 2025-12-31 was $47.9B', text)
            if total is None:
                self.assertNotIn('Consolidated revenue for the year ended', text)

    def test_reprice_without_the_solver(self):
        # Unlike a full bull/bear, substitute sales only. Different margin, tax,
        # reinvestment, discount and terminal assumptions must stay behind.
        p = plan()
        p['market_price'] = 23
        b = p['scenarios']['base']
        b.update(ebit_margins=[-.04, .05, .10, .17, .2], sales_to_capital=[.8, 1, 1.5, 2, 3])
        p['scenarios']['bull'].update(wacc=.15, terminal_roic=.5, tax_rate=.3, sales_to_capital=4)
        before = copy.deepcopy(p)
        value = valuation.evaluate(p)
        self.assertEqual(before, p)
        for row in value['growth_margin_test']['rows']:
            with self.subTest(row['sales_path']):
                self.assertEqual(len(row['solutions']), 1)
                solution = row['solutions'][0]
                growth = p['scenarios'][row['sales_path']]['growth_rates']
                for shift, target in ((0, row['value_at_base_margins']), (solution['shift'], p['market_price'])):
                    sales, investment, pv = 1e9, 0, 0
                    for i in range(5):
                        new = sales * (1 + growth[i])
                        capital = (new - sales) / b['sales_to_capital'][i]
                        investment += capital
                        ebit = new * (b['ebit_margins'][i] + shift)
                        profit = ebit - max(ebit, 0) * .25
                        pv += (profit - capital) / 1.1 ** (i+1)
                        sales = new
                    terminal = profit * (1 - .02 / .15) / (.10 - .02)
                    self.assertAlmostEqual((pv + terminal / 1.1**5 - 1e8) / 1e8, target, places=7)
                    self.assertAlmostEqual(investment, row['net_reinvestment'], places=4)
                self.assertAlmostEqual(solution['final_margin'], .2 + solution['shift'])
        self.assertNotEqual(value['growth_margin_test']['rows'][2]['value_at_base_margins'],
                            value['scenarios']['bull']['per_share_value'])

    def test_no_solution_or_no_quote_is_explicit(self):
        p = plan()
        result = pipeline._evaluate(p)
        self.assertNotIn('growth_margin_test', result)
        self.assertIn('No quote', memo.render('ABC', p, result, [], ''))
        p['market_price'] = 100000
        value = pipeline._evaluate(p)
        self.assertTrue(all(not r['solutions'] for r in value['growth_margin_test']['rows']))
        text = memo.render('ABC', p, value, [], '')
        self.assertIn('No constant sales growth rate matched', text)
        self.assertIn('No match found', text)
        self.assertNotIn('What funds the price path', text)
        self.assertIn('No dated operating test', text)

    def test_multiple_solutions_and_different_horizons_do_not_select_a_convenient_answer(self):
        p = plan()
        p['market_price'] = 18
        p['scenarios']['bull'].update(growth_rates=[.05], ebit_margins=[.25])
        r = pipeline._evaluate(p)
        self.assertIn('Different horizon', '\n'.join(memo.joint_test(r)))
        r['reverse_dcf']['solution_projections'] = [{'constant_annual_growth': x} for x in [.04, .10]]
        text = memo.render('ABC', p, r, [], '')
        self.assertIn('4.0% or 10.0%', text)
        self.assertIn('Several growth paths', text)
        self.assertNotIn('What funds the price path', text)

    def test_negative_reinvestment_and_untrusted_sources(self):
        p = plan()
        p['scenarios']['base']['growth_rates'] = [-.02] * 5
        text = memo.render('ABC', p, pipeline._evaluate(p),
                           [{'id': 'S1', 'title': '<script>bad</script>', 'url': 'javascript:bad'}], '')
        self.assertIn('zero or negative', text)
        html = memo_html.convert(text)
        self.assertNotIn('<script>', html)
        self.assertNotIn('javascript:', html)

    def test_implied_rate_requires_a_like_for_like_comparator(self):
        p = plan()
        p['scenarios']['base']['terminal_roic_basis'] = 'terminal_rate'
        p['market_price'] = 180
        r = pipeline._evaluate(p)
        row = r['implied_return_at_price']['scenarios']['base']
        self.assertTrue(row['terminal_return_tracks_rate'])
        self.assertAlmostEqual(row['terminal_reinvestment_at_implied_rate'], .02 / row['implied_return'])
        self.assertGreater(row['terminal_reinvestment_at_implied_rate'], 1)
        self.assertIn('outside funding indefinitely', memo.rate_test(r))
        row.update(required_return_flat_equivalent=None, status='multiple_solutions')
        self.assertIn('no unique rate', memo.rate_test(r))
        self.assertEqual('', memo.rate_test(r, warning_only=True))


class OperatingOutlookTests(unittest.TestCase):
    def test_annual_operating_results_precede_three_full_years_and_revision_tests(self):
        for ticker, rows in {
                'KO': ['2025-12-31 actual [S2] [S4] | $47.9B | $13.8B | 28.7% | – | – | –',
                       '2026-12-31 base | $51.4B | $16.2B | 31.5% | $13.1B | $3.3B | $9.8B',
                       '2027-12-31 base', '2028-12-31 base'],
                'AAPL': ['2026-09-26 actual [S4] | $479B | $158B | 33.0% | – | – | –',
                         '2027-09-25 base', '2028-09-30 base', '2029-09-29 base']}.items():
            with self.subTest(ticker=ticker):
                p, r, body = deliver_memos.example(ticker)
                markers = ['How sales become cash', *rows, 'What would change the conclusion',
                           'What the price requires', 'From cash flow to value']
                positions = [body.index(m) for m in markers]
                self.assertEqual(positions, sorted(positions))
                self.assertIn('Neither measure represents net income', body)
                pools = quality.trace_pools(deliver_memos.load(ticker, 'sources'), (p, r))
                self.assertEqual(quality.untraced_figures(body[positions[0]:body.index('## Sources')], pools), [])
                if ticker == 'AAPL':
                    self.assertIn('iPhone growth', body)
                    self.assertNotIn('IPhone', body)
                    self.assertNotIn('operating margins ranged', body)
                else:
                    self.assertIn('7.4% in Bottling Investments to 59.1% in Latin America', body)
                    self.assertIn('9.3% of first-year cash flow', body)

    def test_broken_calendar_does_not_silently_become_an_anniversary(self):
        p, r, _ = deliver_memos.example('AAPL')
        p['forecast_periods'][1]['weeks'] = 52
        before = copy.deepcopy(p)
        body = memo.render('AAPL', p, r, deliver_memos.load('AAPL', 'sources'), '')
        self.assertIn('Year 2 base', body)
        self.assertNotIn('2028-09-30 base', body)
        self.assertIn('2026-09-26 actual [S4]', body)
        self.assertEqual(p, before)

    def test_matching_nonannual_dates_cannot_label_an_actual_as_a_full_year(self):
        p, r, _ = deliver_memos.example('KO')
        sources = deliver_memos.load('KO', 'sources')
        reported = p['reported_inputs']
        for start in ('2025-10-01', '2024-01-01', 'invalid'):
            with self.subTest(start=start):
                for period in (p['input_dates']['revenue'], reported['input_dates']['revenue'],
                               reported['operating_reference']['period']):
                    period['start_date'] = start
                body = memo.render('KO', p, r, sources, '')
                self.assertNotIn('2025-12-31 actual', body)
                self.assertNotIn('operating margins ranged', body)
                self.assertIn('The model starts from $47.9B in sales', body)
                self.assertIn('Year 1 base', body)

    def test_malformed_segment_series_are_skipped_without_losing_valid_members(self):
        source = next(s for s in deliver_memos.load('KO', 'sources') if s.get('breakdown_tables'))
        table = source['breakdown_tables']['segment']
        members = table['members']
        refs = [source['id']]
        expected = memo._segments([source], refs, '2025-12-31')
        self.assertIn('operating margins ranged', expected)
        for field, invalid in (('operating_margin', .4), ('revenue', {'value': 50}), ('operating_income', [])):
            with self.subTest(field=field):
                malformed = dict(members[0], **{field: invalid})
                table['members'] = [None, malformed, *members]
                self.assertEqual(memo._segments([source], refs, '2025-12-31'), expected)
                table['members'] = [malformed, members[1]]
                self.assertEqual(memo._segments([source], refs, '2025-12-31'), '')
        for key, invalid in (('members', None), ('fiscal_year_ends', 2025)):
            source['breakdown_tables']['segment'] = dict(table, members=members)
            source['breakdown_tables']['segment'][key] = invalid
            self.assertEqual(memo._segments([source], refs, '2025-12-31'), '')

    def test_mismatched_operating_details_and_segments_do_not_leak_into_actuals(self):
        p, r, _ = deliver_memos.example('KO')
        sources = deliver_memos.load('KO', 'sources')
        filing = next(s for s in sources if s.get('breakdown_tables'))
        filing['data']['metadata']['reportDate'] = '2024-12-31'
        ref = p['reported_inputs']['operating_reference']
        for mismatch in ({'conflicts': ['OperatingIncomeLoss']}, {'currency': 'EUR'},
                         {'period': {'start_date': '2025-05-01', 'end_date': '2025-12-31'}},
                         {'operating_margin': .99}, {'amount_unit': 'millions'}, {'unit': 'iso4217:GBP'},
                         {'lines': {'operating_income': dict(ref['lines']['operating_income'], source_refs=['S1'])}}):
            p['reported_inputs']['operating_reference'] = dict(ref, **mismatch)
            body = memo.render('KO', p, r, sources, '')
            self.assertNotIn('operating margins ranged', body)
            self.assertIn('2025-12-31 actual [S2] [S4] | $47.9B | – | –', body)
        p['reported_inputs']['actuals']['revenue'] += 1
        self.assertNotIn('2025-12-31 actual', memo.render('KO', p, r, sources, ''))

    def test_companion_preserves_forecast_and_opposing_evidence_without_pointers(self):
        body = """## 1. Results {#year}

Demand rose more slowly than shipments [D2].

## 2. Key issue {#key_variable}

The distributor carried less inventory despite the surge [S6].

## 3. Outlook {#forecast}

The forecast assumes the retailer cancels its order.

Exhibit {demand} gives the detail.

## 4. More {#forecast}

See Figure 12 for regional results."""
        opening = memo.report_opening(body)
        self.assertIn('Demand rose', opening)
        self.assertIn('less inventory', opening)
        self.assertIn('retailer cancels', opening)
        self.assertNotIn('Figure', opening)
        self.assertNotIn('Exhibit', opening)


class DeliveryTests(unittest.TestCase):
    def test_known_holds_cannot_mask_new_or_missing_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = deliver_memos.build(Path(tmp) / 'out') / 'KO'
            current = deliver_memos.report_eval.evaluate(folder, 'operating')
            known = current['issues']
            changes = [
                known[:-1],
                known + [known[0]],
                known + [dict(area='evidence', id='S4', reason='New issue')],
                [dict(known[0], reason='Changed reason')] + known[1:],
            ]
            for issues in changes:
                with self.subTest(issues=issues), patch.object(
                        deliver_memos.report_eval, 'evaluate', return_value=dict(current, issues=issues)):
                    with self.assertRaisesRegex(ValueError, 'review issues changed'):
                        deliver_memos.check_delivery(folder, 'KO')

    def test_changed_register_and_divergent_reading_copy_block_delivery(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = deliver_memos.build(Path(tmp) / 'out')
            for ticker in deliver_memos.CASES:
                register = json.loads((out / ticker / 'sources.json').read_text(encoding='utf-8'))
                sources = deliver_memos.load(ticker, 'sources')
                self.assertEqual([s['id'] for s in register], [s['id'] for s in sources])
                self.assertTrue(all('archive' not in s and 'excerpts' not in s['data'] for s in register))
            (out / 'KO/sources.json').write_text('[]', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'source register'):
                deliver_memos.check_delivery(out / 'KO', 'KO')
            (out / 'AAPL/memo.html').write_text('<table></table>', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'HTML differs'):
                deliver_memos.check_delivery(out / 'AAPL', 'AAPL')

    def test_unapproved_source_fields_cannot_enter_delivery(self):
        records = deliver_memos.load('KO', 'sources')
        records[0]['private'] = 'do not ship'
        records[0]['data']['internal'] = 'do not ship'
        with patch.object(deliver_memos, 'load', return_value=records):
            self.assertNotIn(b'do not ship', deliver_memos.public_register('KO'))
            records[0]['url'] = 'https://example.invalid/changed'
            with self.assertRaisesRegex(ValueError, 'approved source register'):
                deliver_memos.public_register('KO')

    def test_expected_coverage_and_numbers_from_public_evidence(self):
        for ticker, value, growth, rank, deadline in (
                ('KO', 42.86250766, .166660235, '98th percentile', '2027-02-28'),
                ('AAPL', 159.53059035, .168045681, '99th percentile', '2027-11-15')):
            with self.subTest(ticker):
                p, r, body = deliver_memos.example(ticker)
                base = r['scenarios']['base']
                self.assertAlmostEqual(base['per_share_value'], value, places=6)
                path, = r['reverse_dcf']['solution_projections']
                self.assertAlmostEqual(path['constant_annual_growth'], growth, places=7)
                pv_change = sum(path[k] - base[k] for k in ('pv_forecast_fcff', 'pv_terminal_value'))
                self.assertAlmostEqual(pv_change/base['diluted_shares'], p['market_price']-value, places=5)
                attribution = r['price_attribution']
                self.assertAlmostEqual(attribution['forecast_delta_per_share'] + attribution['continuing_delta_per_share'],
                                       p['market_price'] - value, places=5)
                sources = deliver_memos.load(ticker, 'sources')
                pools = quality.trace_pools(sources, (r, p))
                model_text = body.partition('## What the price requires')[2].partition('## Sources')[0]
                self.assertTrue(model_text)
                for text in (model_text, pipeline.computed_summary(p, r, sources=sources)):
                    self.assertEqual(quality.untraced_figures(text, pools), [])
                self.assertAlmostEqual(base['terminal_reinvestment_rate'],
                                       base.get('terminal_growth', .03) / base['terminal_roic_applied'])
                self.assertIn(rank, body)
                self.assertIn(deadline, body)
                self.assertIn(p['input_dates']['market_price']['observed_at'][:10], body)
                self.assertIn('Historical example', body)
                self.assertIn('incremental return', body)
                self.assertIn('What funds the price path?', body)
                self.assertIn('per-share values', body)
                self.assertIn('Year 10 margin at price', body)
                for source_id in quality.citation_ids(body.split('## Sources')[0]):
                    self.assertIn('- [' + source_id + '] [', body)
                self.assertGreaterEqual(body.count('The conditional value is'), 2)
                if ticker == 'KO':
                    self.assertIn('9.3% of first-year', body)
                    self.assertIn('+$51.4 from continuing value', body)
                    self.assertIn('123.5% of steady-state', body)
                    self.assertIn('outside funding indefinitely', body)
                    self.assertAlmostEqual(r['base_rates']['constant_price_path']['10']['compared_growth'],
                                           (1 + growth) / 1.02 - 1)
                    self.assertIn('earns its cost', body)
                else:
                    self.assertIn('6.30% matches the quote', body)
                    self.assertNotIn('outside funding indefinitely', body)
                    self.assertIn('without adjusting for intervening cash flows', body)
                    self.assertIn('only its cost in perpetuity', body)
                    self.assertIn('$360 [S30]', body)
                    self.assertIn('add net cash', body)

    def test_authored_memo_review_sees_the_same_tests_as_the_reader(self):
        p, r, _ = deliver_memos.example('KO')
        sources = deliver_memos.load('KO', 'sources')
        body = '## Investment case\n\nTest the margin against reported results [S4].'
        seen = pipeline.reader_view(body, sources, p, r, 'KO')
        rendered = pipeline._render(body, sources, [], p, r, {'ticker': 'KO'})
        self.assertTrue(rendered.startswith(seen))
        self.assertIn('| 16.7% annual sales growth | +$128B | +$3.36 | +$51.4 |', seen)
        self.assertIn('outside funding indefinitely', seen)
        self.assertIn('| Bull | 5.3% | $28.4B | $45.8 | 62.6% |', seen)
        self.assertNotIn('Year 10 margin at price', quality.writer_prose(seen))

    def test_build_is_offline_reviewable_and_does_not_include_private_files(self):
        with tempfile.TemporaryDirectory() as tmp, patch('socket.socket.connect', side_effect=AssertionError('network')):
            out = deliver_memos.build(Path(tmp) / 'delivery', check=True)
            deliver_memos.check_initiation(out)
            deliver_memos.manifest(out, 'tested')
            data = json.loads((out / 'manifest.json').read_text())
            allowed = {'memo.md', 'memo.html', 'assumptions.json', 'valuation.json', 'cashflows.csv',
                       'sensitivity.csv', 'sources.json'}
            self.assertEqual(set(data['sha256']), {f'{t}/{n}' for t in ('AAPL', 'KO') for n in allowed})
            for name, digest in data['sha256'].items():
                raw = (out / name).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), digest)
                public_memos._check_artifact(name, raw, ())
            for ticker in ('AAPL', 'KO'):
                html = (out / ticker / 'memo.html').read_text()
                self.assertIn('Year 10 margin at price', html)
                self.assertEqual(html.count('<table>'), 4 if ticker == 'KO' else 2)
                self.assertEqual('business risk and excess returns persist' in html, ticker == 'KO')
                self.assertIn('https://www.sec.gov/Archives/', html)
                self.assertIn('Content-Security-Policy', html)
            with self.assertRaises(FileExistsError):
                deliver_memos.build(out)

    def test_browser_checks_companion_even_when_downloading_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = {'outputs': {'memo': False, 'report': True}, 'report': {'companion_memo': True},
                     'complete': True, 'sources': []}
            (root / 'memo.md').write_text('reviewed')
            state['completed_artifact_hashes'] = pipeline._delivered_artifact_hashes(root, state)
            self.assertIsNone(web._browser_artifact_integrity(root, state))
            (root / 'memo.md').write_text('changed')
            self.assertIn('memo.md', web._browser_artifact_integrity(root, state))
