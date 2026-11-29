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
                ids = [fact['id'] for fact in d['facts']]
                self.assertEqual(len(ids), len(set(ids)), f'{ticker} {r.key}: fact ids repeat')
                for fact in d['facts']:
                    self.assertIn(fact['kind'], ('level', 'change', 'extreme', 'only', 'since', 'all', 'term'))
                    if fact['kind'] in ('level', 'change', 'extreme', 'since'):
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
        self.assertSkipped(cat, 'growth_contribution', 'not built by segment')
        self.assertTrue(cat['scenarios'].available)
        # M10: the base case's added operating profit is split by source at company level instead.
        record = cat['base_case_added_profit']
        self.assertTrue(record.available)
        items = record.args['items']
        self.assertAlmostEqual(items[0]['value'] + items[1]['value'] + items[2]['value'], items[3]['value'], places=6)
        self.assertIn('company level', record.source)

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
        self.assertEqual(scen['Share of the gross profit gain kept'], ['n.a.', 'n.m.', '57%', '74%'])
        self.assertEqual(scen['Walmart U.S. gross margin'], ['n.a.', '27.6%', '29.0%', '29.5%'])


class Titles(unittest.TestCase):
    """Bound titles: the writer names facts; Python fills the figures and checks each claim word."""
    TRUE = [('summary', 'The base case [lifts:walmart_operating_margin_change_fy2036] the operating margin from '
                        '{walmart_operating_margin_change_fy2036.start} to {walmart_operating_margin_change_fy2036.end} by {walmart_operating_margin_change_fy2036.to}',
             'The base case lifts the operating margin from 4.2% to 5.0% by FY2036'),
            ('revenue_profit_indexed', 'Revenue [grew:walmart_revenue_growth_a_year_fy2026] {walmart_revenue_growth_a_year_fy2026} a year from '
                                       '{walmart_revenue_growth_a_year_fy2026.from} to {walmart_revenue_growth_a_year_fy2026.to}, operating profit '
                                       '{walmart_operating_profit_growth_a_year_fy2026}',
             'Revenue grew 3.4% a year from FY2012 to FY2026, operating profit 0.9%'),
            ('cost_per_100', '{walmart_u_s_operating_margin_fy2026.entity} earns {walmart_u_s_operating_profit_per_100_of_sales_fy2026:usd0} on {per_100} of its sales',
             'Walmart U.S. earns $5 on $100 of its sales'),
            ('cost_per_100', 'Cost of revenue takes {walmart_cost_of_revenue_as_a_share_of_revenue_fy2026} of Walmart revenue', 'Cost of revenue takes 75.1% of Walmart revenue'),
            ('margin_structure', "Walmart's operating margin [fell:walmart_operating_margin_change_fy2026] {walmart_operating_margin_change_fy2026.size} "
                                 'while gross margin [fell:walmart_gross_margin_change_fy2026] {walmart_gross_margin_change_fy2026.size:bp}',
             "Walmart's operating margin fell 1.8 points while gross margin fell 5 bp"),
            ('margin_structure', 'Gross margin was [highest:highest_gross_margin_years] in {highest_gross_margin_years.entity}, at {highest_gross_margin_years}',
             'Gross margin was highest in FY2017, at 25.6%'),
            ('peer_economics', '{highest_roic_companies.entity} earns the [highest:highest_roic_companies] ROIC in the group',
             'Costco Wholesale earns the highest ROIC in the group'),
            ('peer_economics', "Walmart's operating margin is [lower than:walmart_operating_margin_latest_fiscal_year,target_operating_margin_latest_fiscal_year] Target's",
             "Walmart's operating margin is lower than Target's"),
            ('equity_bridge', 'Our base case values Walmart at {base_value_per_share} a share, {base_value_as_a_share_of_the_price:pct0} of the price',
             'Our base case values Walmart at $36 a share, 27% of the price'),
            ('equity_bridge', 'The optimistic case is [below:optimistic_value_per_share,walmart_share_price] the share price',
             'The optimistic case is below the share price'),
            ('value_steps', 'A {return15} on new capital after the forecast [adds:walmart_value_per_share_step_new_capital_earns_15_after_the_forecast] '
                            '{walmart_value_per_share_step_new_capital_earns_15_after_the_forecast} a share',
             'A 15% return on new capital after the forecast adds $14 a share'),
            ('required_margin_steps', 'On the {standard_method} at {rates_plan} the price requires a '
                                      '{return_on_new_capital_equals_the_cost_of_capital_standard_method_operating_margin_the_price_requires_november_2026_rates} '
                                      'operating margin in {last_forecast_year}',
             'On the standard method at November 2026 rates the price requires a 17.0% operating margin in FY2036'),
            ('scenarios', 'The optimistic case reaches a {optimistic_operating_margin_fy2036} operating margin in {optimistic_operating_margin_fy2036.period}',
             'The optimistic case reaches a 5.7% operating margin in FY2036'),
            ('signposts', "Paths within {noise_band} of margin cannot be told apart in a year's results", None),
            ('signposts', 'The paths are told apart from {first_year_told_apart.period}', None)]
    FALSE = [('revenue_profit_indexed', 'Revenue [grew:walmart_operating_profit_growth_a_year_fy2026] {walmart_operating_profit_growth_a_year_fy2026} a year',
              'named beside a figure of operating profit growth a year'),
             ('revenue_profit_indexed', 'Revenue [grew:walmart_revenue_growth_a_year_fy2026] {walmart_revenue_growth_a_year_fy2026} a year, and '
                                        '{walmart_operating_profit_growth_a_year_fy2026}', 'reads as revenue'),
             ('margin_structure', "Walmart's operating margin jumped {walmart_operating_margin_change_fy2026.size}", 'makes a claim in free text'),
             ('margin_structure', 'Operating margin [rose:walmart_operating_margin_change_fy2026] {walmart_operating_margin_change_fy2026.size}', 'operating margin fell'),
             ('margin_structure', 'Operating margin change: +{walmart_operating_margin_change_fy2026.size}', 'a sign written beside a figure'),
             ('margin_structure', 'Operating margin change: {walmart_operating_margin_change_fy2026.size}', 'needs a direction word'),
             ('margin_structure', 'Gross margin was [highest:highest_gross_margin_years] in {walmart_gross_margin_change_fy2026.from}', 'name it'),
             ('margin_structure', 'Gross margin [rose every year:walmart_gross_margin_change_fy2026]', 'does not establish a claim about every year'),
             ('cost_per_100', 'Walmart U.S. earns a {walmart_operating_margin_fy2026} operating margin', 'is named beside'),
             ('cost_per_100', 'Operating margin is below 4% of revenue', 'a number outside a placeholder'),
             ('cost_per_100', 'Operating profit is a quarter of revenue', 'a number in words'),
             ('scenarios', 'The bull case reaches a {base_operating_margin_fy2036} operating margin', 'is named beside'),
             ('scenarios', 'Operating margin reaches {optimistic_operating_margin_fy2036}', 'name Optimistic'),
             ('equity_bridge', 'Our base case value per share is [above:base_value_per_share,walmart_share_price] the share price', 'is not above'),
             ('peer_economics', 'Amazon has the [highest:highest_capital_turnover_companies] capital turnover', 'is named beside'),
             ('peer_economics', '{highest_roic_companies.entity} has the [highest:highest_roic_companies] revenue', 'named beside a figure of roic'),
             ('peer_margins_ten_years', '[Only:walmart_operating_margin_change_latest_fiscal_year] {walmart_operating_margin_change_latest_fiscal_year.entity}', 'does not establish'),
             ('required_margin_steps', 'On the {standard_method} the price requires {15_after_the_forecast_operating_margin_the_price_requires_november_2026_rates}', 'is named beside'),
             ('revenue_profit_indexed', 'Revenue has [grew every year:walmart_revenue_change_fy2026] since 2001', 'a number outside a placeholder'),
             ('revenue_profit_indexed', 'Operating profit [doubled:walmart_operating_profit_change_fy2026]', 'not doubled'),
             ('summary', '{no_such_fact}', 'no fact'),
             ('summary', 'Margins [soared:walmart_operating_margin_change_fy2036]', 'not in the claim vocabulary'),
             ('summary', 'Margins never [rose:walmart_operating_margin_change_fy2036]', 'makes a claim in free text'),
             ('signposts', 'The paths are told apart from {first_year_told_apart.period} by {noise_band}', 'named beside')]

    def test_true_titles_bind(self):
        for key, template, text in self.TRUE:
            title = walmart()[key].bind_title(template)
            self.assertTrue(title.ok, f'{key}: {template}: {title.problems}')
            if text:
                self.assertEqual(title.text, text)

    def test_false_titles_are_refused_with_the_reason(self):
        for key, template, words in self.FALSE:
            title = walmart()[key].bind_title(template)
            self.assertFalse(title.ok, f'{key}: {template} gave {title.text}')
            self.assertTrue(any(words in p for p in title.problems), f'{key}: {title.problems}')

    def test_figures_come_from_the_facts(self):
        record = walmart()['margin_structure']
        fact = next(f for f in record.facts if f['id'] == 'walmart_gross_margin_change_fy2026')
        for form, shown in (('bp', f'{abs(fact["value"]) * 1e4:.0f} bp'), ('pts2', f'{abs(fact["value"]) * 100:.2f} points')):
            title = record.bind_title(f'Gross margin [fell:{fact["id"]}] {{{fact["id"]}.size:{form}}}')
            self.assertEqual(title.text, f'Gross margin fell {shown}')
        self.assertFalse(record.bind_title(f'Gross margin [fell:{fact["id"]}] {{{fact["id"]}.size:pts0}}').ok)   # rounds to zero
        signed = record.bind_title('Operating margin change: {walmart_operating_margin_change_fy2026}')
        self.assertEqual(signed.text, 'Operating margin change: -1.8 points')

    def test_the_reviewers_titles_in_the_bound_form(self):
        """The 271 probe titles of review 1, rewritten bound (fixture made by exhibits-fix/bound_titles.py), for Walmart."""
        with open(FIXTURES / 'bound_titles_wmt.json', encoding='utf-8') as handle:
            probes = json.load(handle)
        wrong = []
        for probe in probes:
            title = walmart()[probe['exhibit']].bind_title(probe['template'])
            if title.ok != probe['truth']:
                wrong.append((probe['category'], probe['template'], title.problems))
        self.assertEqual(wrong, [])
        self.assertGreater(len(probes), 50)

    def test_skipped_record(self):
        self.assertFalse(build('KO')['buybacks'].bind_title('Anything').ok)


class ReviewOneFixes(unittest.TestCase):
    """The findings of the first exhibit review (review-exhibits-1.md), each held by a test."""

    def test_growth_over_years_with_a_gap(self):   # B8, M1
        history = records('WMT')['history']
        del history['annual']['lines']['revenue']['values']['2019']
        record = build('WMT', history=history)['revenue_profit_indexed']
        labels = record.args['x_labels']
        self.assertIn('FY2019', labels)
        self.assertIsNone(record.args['series'][0]['values'][labels.index('FY2019')])
        self.assertIn('no figure for FY2019', record.subtitle)
        rev = history['annual']['lines']['revenue']['values']
        growth = next(f for f in record.facts if f['metric'] == 'revenue growth a year')['value']
        self.assertAlmostEqual(growth, (rev['2026'] / rev['2012']) ** (1 / 14) - 1, places=12)
        ranks = [f for f in record.facts if f['kind'] == 'extreme']
        self.assertTrue(ranks and all(f.get('missing') == 'FY2019' for f in ranks))
        title = record.bind_title('Revenue was [highest:highest_revenue_years] in {highest_revenue_years.entity}')
        self.assertFalse(title.ok)
        self.assertIn('no figure for FY2019', title.problems[0])

    def test_alphabet_axis_keeps_the_missing_years(self):   # M1 on the real record
        record = build('GOOGL')['capex_depreciation']
        self.assertIn('no figure for 2014 to 2020', record.subtitle)
        self.assertEqual(record.args['x_labels'][:11], [str(y) for y in range(2011, 2022)])

    def test_loss_making_unit_left_out_of_the_margin_charts(self):   # M2, m4
        cat = build('GOOGL')
        names = [s['name'] for s in cat['segment_margins'].args['series']]
        self.assertNotIn('Other Bets', names)
        self.assertIn('Other Bets left out', cat['segment_margins'].source)
        self.assertIn('Other Bets', [r[0] for r in cat['segment_margins'].data['rows']])
        self.assertNotIn('Other Bets', [r['label'] for r in cat['cost_per_100'].args['rows']])
        self.assertIn('Other Bets', [r[0] for r in cat['scenarios'].data['rows'] if r[0].startswith('Other')][0])

    def test_median_line_is_the_median_case(self):   # M3
        cat = walmart()
        facts = {f['metric']: f.get('value') for f in cat['rates_history'].facts}
        median = cat.context.rates['median']
        self.assertAlmostEqual(facts['median Treasury rate plus median equity risk premium'], float(median['rf']) + float(median['erp']), places=12)
        self.assertIn('Median rates:', cat['rates_history'].args['spec']['refs'][0]['label'])

    def test_unreached_margin_is_explained(self):   # M4
        cat = build('AAPL', cases=True)
        row = cat['required_margin_steps'].data['rows'][0]
        self.assertTrue(row[1].startswith('n.r.: $'), row)
        self.assertIn('n.r.: no margin up to 95%', cat['required_margin_steps'].subtitle)
        fact = next(f for f in cat['required_margin_steps'].facts if f['metric'] == 'value per share at the highest margin tried')
        self.assertLess(fact['value'], float(cat.inputs.price))

    def test_value_steps_and_window_say_what_they_are(self):   # M5
        cat = build('KO', cases=True)
        facts = {f['metric']: f.get('value') for f in cat['value_steps'].facts}
        self.assertNotIn('price not reached on this path', facts)
        self.assertGreater(facts['most generous case above the price by'], 0)
        self.assertTrue(any(r[1].startswith('($') for r in cat['value_steps'].data['rows'] if r[1]))
        turn = next(f for f in build('GOOGL')['margin_turnover'].facts if f['metric'] == 'capital turnover' and f['kind'] == 'change')
        self.assertEqual(turn['from'], '10 years earlier')

    def test_share_of_the_gain_kept_stays_within_its_meaning(self):   # M6
        for ticker in ('GOOGL', 'AAPL'):
            cat = build(ticker)
            row = next(r for r in cat['scenarios'].data['rows'] if r[0] == 'Share of the gross profit gain kept')
            self.assertIn('n.m.', row, ticker)
            for key in ('scenarios', 'base_case_added_profit'):
                kept = [f['value'] for f in cat[key].facts if 'gain kept' in f['metric']]
                self.assertTrue(all(0 <= v <= 1 for v in kept), (ticker, key, kept))

    def test_signposts_tell_the_paths_apart(self):   # M8
        cat = walmart()
        record = cat['signposts']
        self.assertIn('noise band', record.subtitle)
        band = next(f['value'] for f in record.facts if f['id'] == 'noise_band')
        first = record.data['rows'][0]
        base, price_paths = float(first[2].strip('%')), [float(c.strip('%')) for c in first[4:]]
        self.assertTrue(all(abs(p - base) >= band * 100 - 0.05 for p in price_paths), first)
        self.assertTrue(all(f'(${float(cat.inputs.price):.0f})' in h for h in record.data['columns'][4:]))

    def test_method_exhibits(self):   # M9
        cat = walmart()
        conv = {r[0]: r[1] for r in cat['convention_steps'].data['rows']}
        self.assertEqual(conv["Reinvestment after the forecast continues the forecast's rate"], '$40.71')
        self.assertEqual(conv['Operating margin held at the reported peak'], '$31.78')
        self.assertEqual(cat['index_benchmark'].data['rows'][0][1], '80%')
        req = {r[0]: r[2] for r in cat['price_requirements'].data['rows']}
        self.assertEqual(req['Revenue growth a year, one rate for every forecast year'], '34.8%')
        floor = next(f for f in cat['required_margin_steps'].facts if f['metric'] == 'operating margin the price requires at a 15% return')
        self.assertTrue(floor['entity'].startswith('15% after the forecast'))

    def test_peer_sources_name_what_they_use(self):   # M11
        cat = walmart()
        for key in ('peer_margins_ten_years', 'peer_margin_history', 'peer_capex', 'peer_economics', 'margin_turnover'):
            self.assertNotIn('prices at', cat[key].source, key)
        self.assertIn('fifteen fiscal years', cat['peer_capex'].source)
        self.assertIn('prices at', cat['peer_multiples'].source)

    def test_minor_findings(self):
        history = records('WMT')['history']
        history['fiscal_years'] = [r for r in history['fiscal_years'] if r['fiscal_year'] < 2026]
        record = build('WMT', history=history)['debt_leases']
        self.assertNotEqual(record.status, 'failed')                                   # m1
        ko = {r[0].strip('*'): r[1:] for r in build('KO')['debt_leases'].data['rows']}
        self.assertEqual(ko['Debt including finance leases'], ['n.a.', 'n.a.'])        # m2
        self.assertIn('Financial debt / operating income', ko)
        bridge = walmart()['equity_bridge'].data['rows'][2][0]
        self.assertIn('minority interests', bridge)                                    # m3
        text = json.dumps({k: v for k, v in walmart().to_dict(traces=False).items() if k == 'exhibits'})
        for words in ("today's", 'Today', 'Now:'):
            self.assertNotIn(words, text)                                              # m5
        self.assertIn('15% return, median rates, last ten years', walmart()['growth_grid'].data['columns'])   # m6
        self.assertIn('as reported', next(f['basis'] for f in walmart()['peer_margins_ten_years'].facts if f['kind'] == 'change'))   # m7
        self.assertIn('split-adjusted', walmart()['buybacks'].source)                  # m8
        self.assertIn('diluted shares', walmart()['peer_multiples'].source)           # m9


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
        title = record.bind_title('{highest_growth_rows.entity} [grew:walmart_connect_growth_growth] {walmart_connect_growth_growth:pct0}, '
                                  'the [fastest:highest_growth_rows] of the lines')
        self.assertEqual(title.text, 'Walmart Connect grew 36%, the fastest of the lines', title.problems)
        self.assertFalse(record.bind_title('Membership fees grew 19%').ok)
        self.assertFalse(record.bind_title('{global_advertising_growth_growth.entity} grew [fastest:highest_growth_rows]').ok)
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
        title = record.bind_title('{membership_and_other_income_growth_growth.entity} [rose:membership_and_other_income_growth_growth] '
                                  '{membership_and_other_income_growth_growth} to {membership_and_other_income_q3_fy2027_q3_fy2027:usdB1}')
        self.assertEqual(title.text, 'Membership and other income rose 20.3% to $2.1B', title.problems)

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
