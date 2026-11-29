"""Offline tests of the exhibit catalog on trimmed records of five saved runs (Walmart, Microsoft,
Coca-Cola, Alphabet, Apple; fixtures/exhibits/<TICKER>.json, made by exhibits-proof/make_fixtures.py).

Each fixture holds the six records the catalog reads: the run's valuation, assumptions and sources,
the fifteen-year history (history.collect_history), the peer comparison (peers.collect_peers) and the
fiscal-year-end prices (exhibits.fiscal_year_prices). Walmart is built with its recalculated cases
and checked against the hand-built Walmart report v3.7; the others are built without cases, which
keeps the suite fast, plus one Coca-Cola case run.
"""
import contextlib
import copy
import io
import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from investmentideas import exhibits  # noqa: E402
from investmentideas import report_charts as rc  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / 'fixtures' / 'exhibits'
TICKERS = ('WMT', 'MSFT', 'KO', 'GOOGL', 'AAPL')
_CACHE = {}


def records(ticker):
    with open(FIXTURES / f'{ticker}.json', encoding='utf-8') as handle:
        return json.load(handle)


def build(ticker, cases=False, **changes):
    key = (ticker, cases) if not changes else None
    if key and key in _CACHE:
        return _CACHE[key]
    data = records(ticker)
    data.update(changes)
    cat = exhibits.catalog(exhibits.Inputs(**data), cases=cases)
    if key:
        _CACHE[key] = cat
    return cat


def walmart():
    return build('WMT', cases=True)


class TracedNumbers(unittest.TestCase):
    def test_arithmetic_keeps_the_trace(self):
        a = exhibits.leaf('history', ['annual', 'lines', 'revenue', 'values', '2026'], 713.163)
        b = exhibits.leaf('history', ['annual', 'lines', 'operating_income', 'values', '2026'], 29.825)
        margin = b / a * 100
        self.assertAlmostEqual(float(margin), 29.825 / 713.163 * 100)
        tracer = exhibits.Tracer({'history': {'annual': {'lines': {'revenue': {'values': {'2026': 713.163}},
                                                                   'operating_income': {'values': {'2026': 29.825}}}}}})
        problems = []
        self.assertAlmostEqual(tracer.value(margin.t, problems), float(margin))
        self.assertEqual(problems, [])
        self.assertIs(sum([a]), a)
        self.assertEqual(float(-a + a), 0.0)

    def test_division_by_zero_only_when_dividing(self):
        zero = exhibits.lift(0.0)
        x = exhibits.lift(5.0)
        self.assertEqual(float(x + zero), 5.0)
        self.assertEqual(float(x * zero), 0.0)
        with self.assertRaises(ZeroDivisionError):
            x / zero

    def test_aggregates(self):
        values = [exhibits.lift(v) for v in (3.0, 1.0, 2.0)]
        self.assertEqual(float(exhibits.tmedian(values)), 2.0)
        self.assertEqual(float(exhibits.tmax(values)), 3.0)
        self.assertAlmostEqual(float(exhibits.cagr(exhibits.lift(100.0), exhibits.lift(121.0), 2)), 0.1)


class Structure(unittest.TestCase):
    def test_every_record_is_typed_and_renders(self):
        for ticker in TICKERS:
            cat = walmart() if ticker == 'WMT' else build(ticker)
            keys = [r.key for r in cat.records]
            self.assertEqual(len(keys), len(set(keys)), ticker)
            for r in cat.records:
                self.assertIn(r.status, ('available', 'skipped'), f'{ticker} {r.key}: {r.reason}')
                if not r.available:
                    self.assertTrue(r.reason, f'{ticker} {r.key} skipped without a reason')
                    continue
                d = r.to_dict()
                self.assertTrue(d['source'].startswith('Source: '), r.key)
                self.assertRegex(d['source'], r'Model sheets?: ', r.key)
                self.assertTrue(set(d['sheets']) <= set(exhibits.SHEETS), r.key)
                self.assertTrue(d['subtitle'] and d['name'], r.key)
                self.assertTrue(d['facts'], f'{ticker} {r.key} establishes no facts')
                for fact in d['facts']:
                    self.assertIn(fact['kind'], ('level', 'change', 'extreme', 'only'))
                    if fact['kind'] != 'only':
                        self.assertIn(fact['unit'], exhibits.UNITS)
                        self.assertTrue(math.isfinite(fact['value']))
                    self.assertTrue(fact.get('basis') or fact['kind'] == 'only')
                self.assertTrue(d['cells'], r.key)
                rendered = r.render()
                if r.primitive == 'table':
                    self.assertEqual(len(rendered['head']), len(rendered['rows'][0]), r.key)
                else:
                    self.assertIsInstance(rendered, rc.Chart, r.key)
                json.dumps(d)

    def test_coverage_of_the_five_companies(self):
        self.assertEqual(len(walmart().available()), len(walmart().records))
        counts = {t: len(build(t).available()) for t in TICKERS[1:]}
        self.assertTrue(all(n >= 24 for n in counts.values()), counts)

    def test_names_and_fiscal_labels(self):
        self.assertEqual(walmart().inputs.name, 'Walmart')
        self.assertEqual(build('KO').inputs.name, 'Coca-Cola')
        self.assertEqual(build('MSFT').inputs.name, 'Microsoft')
        self.assertEqual(walmart().inputs.fy(2026), 'FY2026')
        self.assertEqual(build('KO').inputs.fy(2025), '2025')
        labels = [s['label'] for s in walmart().context.segments]
        self.assertIn("Sam's Club U.S.", labels)


class SkipRules(unittest.TestCase):
    def assertSkipped(self, cat, key, words):
        record = cat[key]
        self.assertFalse(record.available, key)
        self.assertIn(words, record.reason, key)

    def test_without_cases_the_recalculated_exhibits_say_so(self):
        cat = build('MSFT')
        for key in ('value_steps', 'value_grid', 'growth_grid', 'required_margin_steps', 'required_margin_level',
                    'margin_paths', 'value_by_margin', 'value_by_terminal_margin'):
            self.assertSkipped(cat, key, 'recalculated cases were not requested')
        self.assertTrue(cat['signposts'].available)

    def test_no_segment_build_in_the_forecast(self):
        cat = build('KO')
        self.assertSkipped(cat, 'base_case_added_profit', 'not built from segment gross margins')
        self.assertSkipped(cat, 'growth_contribution', 'not built by segment')
        self.assertTrue(cat['scenarios'].available)

    def test_no_segments_no_segment_exhibits(self):
        history = records('WMT')['history']
        history['segments'] = None
        cat = build('WMT', history=history)
        self.assertSkipped(cat, 'segment_shares', 'no segment note')
        self.assertSkipped(cat, 'segment_margins', 'no segment note')
        self.assertTrue(cat['cost_per_100'].available)
        self.assertEqual(len(cat['cost_per_100'].args['rows']), 1)

    def test_a_bank_gets_no_enterprise_value_exhibits(self):
        peers = records('WMT')['peers']
        peers['companies'][0]['sic'] = '6022'
        cat = build('WMT', peers=peers)
        for key in ('ev_by_period', 'equity_bridge', 'debt_leases'):
            self.assertSkipped(cat, key, 'financial company')

    def test_missing_records(self):
        cat = build('AAPL', prices=None, peers=None)
        self.assertSkipped(cat, 'pe_history', 'no fiscal-year-end prices')
        for key in ('peer_margins_ten_years', 'peer_multiples', 'margin_turnover', 'peer_economics'):
            self.assertSkipped(cat, key, 'no peer comparison')
        self.assertSkipped(cat, 'roic_turnover', 'no peer record')

    def test_no_stated_buyback_prices(self):
        self.assertSkipped(build('KO'), 'buybacks', 'stated average repurchase price')

    def test_no_rate_history_keeps_todays_rates_only(self):
        data = records('KO')
        data['assumptions'].pop('rate_history')
        cat = exhibits.catalog(exhibits.Inputs(**data), cases=True)
        self.assertSkipped(cat, 'rates_history', 'no monthly rate history')
        self.assertSkipped(cat, 'value_grid', 'no monthly rate history')
        grid = cat['required_margin_steps']
        self.assertTrue(grid.available)
        self.assertEqual(len(grid.args['col_labels']), 1)


class Tracing(unittest.TestCase):
    def test_walmart_every_number_traces_back(self):
        cat = walmart()
        result = exhibits.trace_check(cat, records('WMT'))
        self.assertEqual(result['problems'], [])
        self.assertGreater(result['numbers'], 3000)
        self.assertGreater(result['case_recalculations'], 100)

    def test_other_companies_trace_back(self):
        for ticker in TICKERS[1:]:
            result = exhibits.trace_check(build(ticker), records(ticker))
            self.assertEqual(result['problems'], [], ticker)

    def test_a_changed_number_is_caught(self):
        items = copy.deepcopy(walmart().to_dict()['exhibits'])
        grid = next(e for e in items if e['key'] == 'value_grid')
        grid['spec']['args']['values'][0][0] += 1.0
        problems = exhibits.trace_check([grid], records('WMT'))['problems']
        self.assertTrue(any('values[0][0]' in p for p in problems), problems)
        summary = next(e for e in items if e['key'] == 'summary')
        changed = records('WMT')
        changed['history']['annual']['lines']['revenue']['values']['2026'] += 1e9
        self.assertTrue(exhibits.trace_check([summary], changed)['problems'])

    def test_a_solved_margin_is_proved(self):
        items = copy.deepcopy(walmart().to_dict()['exhibits'])
        grid = next(e for e in items if e['key'] == 'required_margin_steps')
        cell = grid['cells'][0]

        def tamper(node):
            if isinstance(node, dict):
                if node.get('src') == 'solve':
                    node['value'] += 0.002
                for v in node.values():
                    tamper(v)
            elif isinstance(node, list):
                for v in node:
                    tamper(v)
        tamper(cell['trace'])
        problems = exhibits.trace_check([dict(grid, cells=[cell])], records('WMT'))['problems']
        self.assertTrue(any('solved margin' in p for p in problems), problems)


class WalmartAgainstReport37(unittest.TestCase):
    """Figures of the hand-built Walmart report v3.7 that the generic catalog reproduces."""

    def rows(self, key):
        return walmart()[key].data['rows']

    def test_value_by_method_and_rates(self):
        values = walmart()['value_grid'].args['values']
        self.assertEqual([[round(v) for v in row] for row in values], [[36, 51, 76], [50, 66, 90], [58, 71, 93]])

    def test_margin_the_price_requires(self):
        grid = walmart()['required_margin_steps'].args['values']
        self.assertEqual([[round(v, 1) for v in row] for row in grid], [[17.0, 12.5, 8.5], [12.6, 9.8, 7.3], [11.0, 9.1, 7.1]])
        level = walmart()['required_margin_level'].args['values']
        self.assertEqual([[round(v, 2) for v in row] for row in level], [[13.79, 10.66, 7.64], [10.86, 8.69, 6.65], [9.68, 8.16, 6.48]])

    def test_steps_growth_grid_and_value_by_margin(self):
        steps = [round(float(i['value'])) for i in walmart()['value_steps'].args['items']]
        self.assertEqual(steps, [36, 14, 16, 24, 20, 22, 132])
        self.assertEqual([r[1:] for r in self.rows('growth_grid')][0], ['$28.18', '$39.81', '$52.98', '$73.16'])
        self.assertEqual(self.rows('value_by_margin')[1], ['4%', '$27.36', '$51.11', '$70.46'])

    def test_record_tables(self):
        self.assertEqual(self.rows('summary')[0], ['Revenue', '648.1', '681.0', '713.2', '749.7', '785.3', '892.0', '1,054.5'])
        self.assertEqual(self.rows('peer_return_on_capital_added')[0], ['**Walmart**', '45.1', '3.41x', '+12%', '+19%', '+11%'])
        self.assertEqual(self.rows('debt_leases')[4][1:], ['45.8', '51.5'])
        scen = {r[0]: r[1:] for r in self.rows('scenarios')}
        self.assertEqual(scen['Share of the gross profit gain kept'], ['n.a.', 'none', '57%', '74%'])
        self.assertEqual(scen['Walmart U.S. gross margin'], ['n.a.', '27.6%', '29.0%', '29.5%'])


class Titles(unittest.TestCase):
    TRUE = [('summary', 'Our base case lifts the operating margin from 4.2% to 5.0% by FY2036'),
            ('cost_per_100', 'Walmart earns about $4 of operating profit on $100 of revenue, and Walmart U.S. about $5 on $100 of its sales'),
            ('revenue_profit_indexed', 'Revenue grew 60% and operating profit 13%'),
            ('margin_structure', 'Gross margin held near 25% while operating expenses rose 1.7 points'),
            ('peer_capex', "Walmart's capex has doubled as a share of revenue since FY2021, to 3.7%, level with Target's 3.6%"),
            ('peer_economics', 'Costco earns the highest return in the group with the second-lowest margin'),
            ('margin_turnover', 'Costco earns 29% on capital with a 3% after-tax margin; Walmart earns 14% with 3.6%'),
            ('base_case_added_profit', 'The base case adds $16B of gross profit and keeps $9B'),
            ('value_steps', 'Method and forecast changes take the value from $36 to $110, and $22 is not reached on this path'),
            ('value_grid', 'Value per share ranges from $36 to $93 across method and rates'),
            ('required_margin_steps', 'Across method and rates, the price requires a margin of 7.1% to 17.0%'),
            ('rates_history', 'The Treasury rate plus the equity risk premium was near its highest of the last ten years in November 2026'),
            ('pe_history', "Walmart's multiple of earnings went from 14x to 48x in fifteen years"),
            ('debt_leases', 'Debt and finance leases are 1.7x operating profit; all three agencies rate Walmart AA')]
    FALSE = [('revenue_profit_indexed', 'Revenue fell 60% and operating profit 13%', 'says a fall'),
             ('revenue_profit_indexed', 'Revenue grew 62% and operating profit 13%', '"62%"'),
             ('summary', 'Our base case lowers the operating margin from 4.2% to 5.0% by FY2036', 'says a fall'),
             ('peer_margins_ten_years', 'Walmart added the most margin of any retailer in ten years', 'which the title does not name'),
             ('peer_margins_ten_years', 'Only Costco raised its operating margin in ten years', 'exclusivity'),
             ('peer_economics', 'Walmart earns the highest return in the group', 'does not name'),
             ('value_grid', 'Value per share ranges from $36 to $95 across method and rates', '"$95"'),
             ('peer_capex', "Walmart's capex has tripled as a share of revenue since FY2021", 'tripled'),
             ('margin_turnover', 'Kroger earns 29% on capital', 'figure of Costco'),
             ('expense_ratio_change', 'The expense ratio fell 173 bp in FY2016 and FY2017', 'says a fall'),
             ('margin_paths', "Every version needs a higher margin than Walmart's best, 6.1% in FY2011", '"6.1%"')]

    def test_true_titles_pass(self):
        for key, title in self.TRUE:
            check = walmart()[key].check_title(title)
            self.assertTrue(check.ok, f'{key}: {title}: {check.problems}')
            self.assertTrue(check.matches or key in ('peer_economics', 'rates_history'), key)

    def test_false_titles_fail_with_the_reason(self):
        for key, title, words in self.FALSE:
            check = walmart()[key].check_title(title)
            self.assertFalse(check.ok, f'{key}: {title}')
            self.assertTrue(any(words in p for p in check.problems), f'{key}: {check.problems}')

    def test_precision_and_rank_margins(self):
        record = walmart()['revenue_profit_indexed']
        self.assertTrue(record.check_title('Revenue grew about 60%').ok)
        self.assertFalse(record.check_title('Revenue grew 59.0%').ok)
        self.assertTrue(record.check_title('Revenue grew 59.7%').ok)
        facts = [exhibits.extreme('margin', [('A', 0.0501), ('B', 0.0499)], 'highest', 'pct', 'x', 'companies')]
        facts = [dict(f, value=float(f['value']), runner_up_value=float(f['runner_up_value']), gap=float(f['gap'])) for f in facts]
        self.assertFalse(exhibits.check_title(facts, 'A has the highest margin, 5%').ok)
        self.assertTrue(exhibits.check_title(facts, 'A has the highest margin, 5.01%').ok)

    def test_numbers_in_words_are_flagged(self):
        check = walmart()['ev_by_period'].check_title('Terminal value is 64% of our enterprise value, and our forecast explains under a third of the price')
        self.assertTrue(check.ok)
        self.assertTrue(check.warnings)

    def test_skipped_record(self):
        self.assertFalse(build('KO')['buybacks'].check_title('Anything').ok)


def fee_table(**changes):
    spec = {'schema': exhibits.EVIDENCE_SCHEMA, 'key': 'fee_growth', 'name': 'Fee-line growth',
            'subtitle': 'Year-on-year growth, quarter to October 2026',
            'columns': [{'name': '', 'kind': 'label'}, {'name': 'Growth', 'kind': 'percent', 'decimals': 0}],
            'rows': [{'cells': [{'value': 'Global advertising'}, {'value': 0.25, 'source': 'S6', 'quote': 'Global advertising business2 up 25%'}]},
                     {'cells': [{'value': 'Walmart Connect'}, {'value': 0.36, 'source': 'S6', 'quote': 'including 36% increase in Walmart Connect (ex-VIZIO and Vibe)'}]},
                     {'cells': [{'value': 'Membership fee revenue'}, {'value': 0.17, 'source': 'S6', 'quote': 'Membership fee revenue grew 17% globally'}]}],
            'source_line': "Walmart's third-quarter fiscal 2027 earnings release", 'sheet': None}
    spec.update(changes)
    return spec


class EvidenceTables(unittest.TestCase):
    def setUp(self):
        self.inputs = exhibits.Inputs(**records('WMT'))

    def test_a_sourced_table_becomes_a_record(self):
        record, problems = exhibits.evidence_exhibit(fee_table(), self.inputs)
        self.assertEqual(problems, [])
        self.assertTrue(record.available)
        self.assertEqual(record.kind, 'evidence')
        self.assertEqual(record.args['rows'][1][1], '36%')
        self.assertTrue(record.check_title('Walmart Connect grew 36%, the fastest of the three lines').ok)
        self.assertTrue(record.check_title('Walmart Connect, at 36%, had the highest growth').ok)
        self.assertFalse(record.check_title('Membership fees grew 19%').ok)
        result = exhibits.trace_check([record.to_dict()], records('WMT'), [fee_table()])
        self.assertEqual(result['problems'], [])

    def test_derived_cells_and_amount_quotes(self):
        spec = fee_table(columns=[{'name': '', 'kind': 'label'}, {'name': 'Q3 FY2027', 'kind': 'usd', 'scale': 'B'},
                                  {'name': 'Q3 FY2026', 'kind': 'usd', 'scale': 'B'}, {'name': 'Growth', 'kind': 'percent'}],
                         rows=[{'cells': [{'value': 'Membership and other income'},
                                          {'value': 2.078e9, 'source': 'S6', 'quote': 'Membership and other income 2,078 1,727 20', 'quote_unit': 'M'},
                                          {'value': 1.727e9, 'source': 'S6', 'quote': 'Membership and other income 2,078 1,727 20', 'quote_unit': 'M'},
                                          {'derived': 'r0c1 / r0c2 - 1'}]}], series_columns=[2, 1])
        record, problems = exhibits.evidence_exhibit(spec, self.inputs)
        self.assertEqual(problems, [])
        self.assertEqual(record.args['rows'][0][3], '20.3%')
        self.assertTrue(record.check_title('Membership and other income rose 20.3% to $2.1B').ok)

    def test_problems_reject_the_table(self):
        cases = [
            (fee_table(rows=[{'cells': [{'value': 'Ads'}, {'value': 0.25}]}]), 'needs a source and a quote'),
            (fee_table(rows=[{'cells': [{'value': 'Ads'}, {'value': 0.25, 'source': 'S6', 'quote': 'advertising grew 25% this year'}]}]), 'quote is not in S6'),
            (fee_table(rows=[{'cells': [{'value': 'Ads'}, {'value': 0.26, 'source': 'S6', 'quote': 'Global advertising business2 up 25%'}]}]), 'not among the numbers'),
            (fee_table(rows=[{'cells': [{'value': 'Ads'}, {'value': 0.25, 'source': 'S99', 'quote': 'x'}]}]), 'not a run source'),
            (fee_table(rows=[{'cells': [{'value': 'Ads'}, {'derived': '__import__("os")'}]}]), 'derived cells allow only'),
            (fee_table(source_line=''), 'source_line'),
            (fee_table(key='Bad Key'), 'key must be'),
        ]
        for spec, words in cases:
            record, problems = exhibits.evidence_exhibit(spec, self.inputs)
            self.assertEqual(record.status, 'rejected')
            self.assertTrue(any(words in p for p in problems), (words, problems))

    def test_dossier_sources_and_a_chart(self):
        dossier = {'documents': [{'doc_id': 'D3', 'sections': [{'key': 'item7', 'text': "Sam's Club membership and other income was $2.5 billion, and fuel added $0.6 billion."}]}]}
        data = records('WMT')
        inputs = exhibits.Inputs(**data, dossier=dossier)
        spec = fee_table(columns=[{'name': '', 'kind': 'label'}, {'name': 'FY2026 ($B)', 'kind': 'usd', 'scale': 'B'}],
                         rows=[{'cells': [{'value': 'Membership and other income'}, {'value': 2.5e9, 'source': 'D3', 'section': 'item7', 'quote': 'membership and other income was $2.5 billion'}]},
                               {'cells': [{'value': 'Fuel'}, {'value': 0.6e9, 'source': 'D3', 'quote': 'fuel added $0.6 billion'}]}],
                         chart={'primitive': 'hbar_chart', 'label_column': 0, 'value_columns': [1]})
        record, problems = exhibits.evidence_exhibit(spec, inputs)
        self.assertEqual(problems, [])
        self.assertIsInstance(record.render(), rc.Chart)
        cat = exhibits.catalog(exhibits.Inputs(**dict(records('KO')), evidence=[fee_table(key='ko_rejected')]))
        self.assertEqual(cat['ko_rejected'].status, 'rejected')


class GalleryAndPrices(unittest.TestCase):
    def test_gallery_renders_every_available_exhibit(self):
        cat = build('GOOGL')
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'gallery.html')
            report = exhibits.write_gallery(cat, path)
            page = Path(path).read_text(encoding='utf-8')
        self.assertEqual(report.problems, [])
        self.assertEqual(len(report.exhibits), len(cat.available()))
        self.assertIn('Not available for this company', page)
        self.assertIn('Alphabet', page)

    def test_fiscal_year_prices_from_a_chart(self):
        chart = {'chart': {'result': [{'meta': {'symbol': 'XYZ', 'currency': 'USD', 'exchangeTimezoneName': 'America/New_York', 'priceHint': 2},
                                       'timestamp': [1735655400, 1767191400, 1767364200], 'indicators': {'quote': [{'close': [10.0, 12.5, 13.0]}]}}]}}
        history = {'fiscal_years': [{'fiscal_year': 2024, 'end': '2024-12-31'}, {'fiscal_year': 2025, 'end': '2025-12-31'},
                                    {'fiscal_year': 2023, 'end': '2023-12-29'}]}
        prices = exhibits.fiscal_year_prices(chart, 'xyz', history)
        self.assertEqual(prices['closes']['2024']['value'], 10.0)
        self.assertEqual(prices['closes']['2025']['value'], 12.5)
        self.assertEqual([g['fiscal_year'] for g in prices['gaps']], [2023])

    def test_command_line(self):
        data = records('KO')
        with tempfile.TemporaryDirectory() as folder:
            run = Path(folder)
            for name in ('valuation', 'assumptions', 'sources'):
                (run / f'{name}.json').write_text(json.dumps(data[name]), encoding='utf-8')
            for name in ('history', 'peers', 'prices'):
                (run / f'{name}-record.json').write_text(json.dumps(data[name]), encoding='utf-8')
            args = [str(run), '--history', str(run / 'history-record.json'), '--peers', str(run / 'peers-record.json'),
                    '--prices', str(run / 'prices-record.json'), '--no-cases']
            with contextlib.redirect_stdout(io.StringIO()) as said:
                self.assertEqual(exhibits.main(['gallery'] + args + ['--out', str(run / 'g.html')]), 0)
            self.assertIn('0 rendering problems', said.getvalue())
            self.assertTrue((run / 'g.html').exists())
            self.assertEqual(exhibits.main(['catalog'] + args + ['--out', str(run / 'c.json')]), 0)
            saved = json.loads((run / 'c.json').read_text(encoding='utf-8'))
            self.assertEqual(saved['schema'], exhibits.SCHEMA)


if __name__ == '__main__':
    unittest.main()
