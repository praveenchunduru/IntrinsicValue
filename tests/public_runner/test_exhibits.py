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
import re
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from investmentideas import exhibits  # noqa: E402
from investmentideas import exhibit_catalog  # noqa: E402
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
                    self.assertIn(fact['kind'], ('level', 'change', 'extreme', 'only', 'since', 'all', 'rank', 'crossing'))
                    if fact['kind'] in ('level', 'change'):
                        self.assertIn(fact['measure'], exhibits.MEASURES + ('change',), (r.key, fact['id']))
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
        self.assertEqual([r.key for r in walmart().skipped()], ['price_against_index'])   # no index prices in the fixture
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

    def test_enterprise_value_rebuild_includes_temporary_equity(self):
        data = records('WMT')
        base = exhibits.Inputs(**data)
        before = float(exhibit_catalog.subject_ev_at_price(base))
        subject = next(company for company in data['peers']['companies'] if company['ticker'] == 'WMT')
        subject.setdefault('figures', {})['temporary_equity_claims'] = {'value': 3e9}
        after = float(exhibit_catalog.subject_ev_at_price(exhibits.Inputs(**data)))
        self.assertEqual(after - before, 3e9)

    def test_missing_operating_lease_interest_is_na_with_the_reason(self):
        data = records('WMT')
        subject = next(company for company in data['peers']['companies'] if company['ticker'] == 'WMT')
        latest = subject['history']['rows'][-1]
        latest['operating_lease_interest'] = None
        latest['operating_lease_interest_status'] = 'n.a.'
        latest['operating_lease_interest_reason'] = 'No weighted-average operating lease discount rate is tagged.'
        record = build('WMT', peers=data['peers'])['peer_economics']
        column = record.data['columns'].index('Operating lease interest ($B)')
        row = next(item for item in record.data['rows'] if item[0] == '**Walmart**')
        self.assertEqual(row[column], 'n.a.: No weighted-average operating lease discount rate is tagged.')
        self.assertNotIn('0', row[column])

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
        steps = [float(i['value']) for i in walmart()['value_steps'].args['items']]
        # Review 2 (m11): the optimistic forecast is split into its revenue path and its margins (20 = the two steps).
        self.assertEqual([round(v) for v in steps[:4] + [steps[4] + steps[5]] + steps[6:]], [36, 14, 16, 24, 20, 22, 132])
        self.assertEqual([r[1:] for r in self.rows('growth_grid')][0], ['$28.18', '$39.81', '$52.98', '$73.16'])
        # The table prints what the grid prints (whole dollars): review 7 M1, a title is never finer than the chart it heads.
        self.assertEqual(self.rows('value_by_margin')[1], ['4%', '$27', '$51', '$70'])

    def test_record_tables(self):
        self.assertEqual(self.rows('summary')[0], ['Revenue', '648.1', '681.0', '713.2', '749.7', '785.3', '892.0', '1,054.5'])
        self.assertEqual(self.rows('peer_return_on_capital_added')[0], ['**Walmart**', '45.1', '3.41x', '+12%', '+19%', '+11%'])
        self.assertEqual(self.rows('debt_leases')[4][1:], ['45.8', '51.5'])
        scen = {r[0]: r[1:] for r in self.rows('scenarios')}
        self.assertEqual(scen['Share of the gross profit gain kept'], ['n.a.', 'n.m.', '57%', '74%'])
        self.assertEqual(scen['Walmart U.S. gross margin'], ['n.a.', '27.6%', '29.0%', '29.5%'])


def fact(record, **match):
    found = [f for f in record.facts if all(f.get(k) == v for k, v in match.items())]
    if not found:
        raise AssertionError(f'no fact {match} in {record.key}')
    return found[0]


def compose(record, kind, *ids, **extra):
    return exhibits.compose_title(record, dict({'type': kind, 'facts': list(ids)}, **extra))


class ComposedTitles(unittest.TestCase):
    """Titles are composed from claims: the writer names a claim type and facts; Python writes every word."""

    def test_each_claim_type_writes_a_true_sentence(self):
        cat = walmart()
        rpi, ms, pe = cat['revenue_profit_indexed'], cat['margin_structure'], cat['peer_economics']
        rev = fact(rpi, kind='change', metric='revenue')['id']
        cagr = fact(rpi, metric='revenue growth a year')['id']
        cases = [
            (rpi, 'change', [rev], 0, "Walmart's revenue rose $266.7B from FY2012 to FY2026, to $713.2B"),
            (rpi, 'change', [rev], 2, "Walmart's revenue rose from $446.5B in FY2012 to $713.2B in FY2026"),
            (rpi, 'growth_rate', [cagr], 0, "Walmart's revenue grew 3.4% a year from FY2012 to FY2026"),
            (ms, 'extreme', [fact(ms, kind='extreme', metric='operating margin', which='lowest')['id']], 0,
             "Walmart's operating margin was lowest in FY2023, at 3.3%, of the 15 fiscal years from FY2012 to FY2026"),
            (cat['cost_per_100'], 'level', [fact(cat['cost_per_100'], metric='operating margin', entity='Walmart')['id']], 0,
             "Walmart's operating margin was 4.2% in FY2026"),
            (pe, 'rank', [fact(pe, kind='extreme', metric='roic', which='highest')['id']], 0,
             "Costco Wholesale had the highest ROIC of the 6 companies in its latest fiscal year, 29%, ahead of Amazon's 18%"),
            (cat['cash_uses'], 'share', [fact(cat['cash_uses'], metric='dividends as a share of operating cash flow')['id']], 0,
             "Dividends accounted for 21% of Walmart's operating cash flow from FY2012 to FY2026"),
            (cat['scenarios'], 'values', [fact(cat['scenarios'], metric='value per share', entity=e)['id'] for e in ('Pessimistic', 'Base', 'Optimistic')], 0,
             "Walmart's value per share is $21 in the pessimistic case, $36 in the base case and $44 in the optimistic case on the standard method at November 2026 rates"),
        ]
        for record, kind, ids, variant, text in cases:
            title = compose(record, kind, *ids, variant=variant)
            self.assertTrue(title.ok, (kind, ids, title.problems))
            self.assertEqual(title.text, text)
        # FY2012 and FY2013 both print 5.9%: no record is claimed, and no second decimal is printed to keep it alive.
        self.assertFalse(compose(ms, 'extreme', fact(ms, kind='extreme', metric='operating margin', which='highest')['id']).ok)

    def test_wrong_claims_are_refused_with_the_reason(self):
        cat = walmart()
        rpi, pe, seg = cat['revenue_profit_indexed'], cat['peer_economics'], cat['segment_shares']
        rev = fact(rpi, kind='change', metric='revenue')['id']
        cagr = fact(rpi, metric='revenue growth a year')['id']
        sales = fact(seg, metric='share of sales', entity='Walmart U.S.')['id']
        profit = fact(seg, metric='share of operating profit', entity='Walmart International')['id']
        om = fact(pe, kind='level', metric='operating margin', entity='Walmart')['id']
        roic5 = fact(pe, kind='level', metric='roic, five-year average', entity='Walmart')['id']
        revenue = fact(pe, kind='level', metric='revenue', entity='Walmart')['id']
        history = records('WMT')['history']
        del history['annual']['lines']['revenue']['values']['2019']
        gap = build('WMT', history=history)['revenue_profit_indexed']
        cases = [
            (rpi, {'type': 'level', 'facts': [cagr]}, 'compound growth rate over a window'),
            (rpi, {'type': 'growth_rate', 'facts': [rev]}, 'a change over a period'),
            (rpi, {'type': 'change', 'facts': [rev], 'text': 'Revenue did not rise'}, 'a claim holds only'),
            (rpi, {'type': 'boast', 'facts': [rev]}, 'is not a claim type'),
            (rpi, {'type': 'change', 'facts': ['revenue_change_fy2025']}, 'no fact'),
            (rpi, {'type': 'change', 'facts': [rev], 'precision': 5}, 'precision'),
            (pe, {'type': 'level', 'facts': [roic5]}, 'an average over a window'),
            (pe, {'type': 'compare', 'facts': [om, revenue]}, 'different units'),
            (seg, {'type': 'share', 'facts': [sales, profit]}, 'share neither the part nor the total'),
            (pe, {'type': 'extreme', 'facts': [fact(pe, kind='extreme', metric='roic', which='highest')['id']]}, 'use "rank"'),
            (gap, {'type': 'extreme', 'facts': [fact(gap, kind='extreme', metric='revenue', which='highest')['id']]}, 'no figure for FY2019'),
            (cat['peer_margins_ten_years'], {'type': 'streak', 'facts': [fact(cat['peer_margins_ten_years'], kind='change', entity='Walmart')['id']]}, 'a "streak" claim'),
        ]
        for record, claim, words in cases:
            title = exhibits.compose_title(record, claim)
            self.assertFalse(title.ok, (claim, title.text))
            self.assertTrue(any(words in p for p in title.problems), (claim, title.problems))
        self.assertFalse(exhibits.compose_title(build('KO')['buybacks'], {'type': 'level', 'facts': ['x']}).ok)

    def test_phrasings_are_deterministic_and_all_true(self):
        record = walmart()['revenue_profit_indexed']
        rev = fact(record, kind='change', metric='revenue')['id']
        first = compose(record, 'change', rev)
        self.assertEqual(first.text, compose(record, 'change', rev).text)
        self.assertGreaterEqual(first.variants, 3)
        texts = {compose(record, 'change', rev, variant=v).text for v in range(first.variants)}
        self.assertEqual(len(texts), first.variants)
        for text in texts:
            self.assertIn('FY2012', text)
            self.assertIn('FY2026', text)
            self.assertIn('rose', text)
        self.assertFalse(compose(record, 'change', rev, variant=first.variants).ok)

    def test_comparisons_compute_the_relation(self):
        cat = walmart()
        pe, pm10, sc = cat['peer_economics'], cat['peer_margins_ten_years'], cat['scenarios']
        walmart_om = fact(pe, kind='level', metric='operating margin', entity='Walmart')
        costco_om = fact(pe, kind='level', metric='operating margin', entity='Costco Wholesale')
        title = compose(pe, 'compare', walmart_om['id'], costco_om['id'], variant=0)
        self.assertEqual(title.text, "Walmart's operating margin of 4.2% was above Costco Wholesale's 3.9%, each in its latest fiscal year")
        self.assertIn('above', title.text)
        self.assertIn('below', compose(pe, 'compare', costco_om['id'], walmart_om['id'], variant=0).text)
        gap = compose(pe, 'gap', walmart_om['id'], costco_om['id'], variant=0)
        self.assertIn('points above', gap.text)
        # Signed changes are told by their direction, never compared as sizes across a rise and a fall.
        fall = fact(pm10, kind='change', entity='Dollar General')['id']
        rise = fact(pm10, kind='change', entity='Costco Wholesale')['id']
        text = compose(pm10, 'compare', fall, rise).text
        self.assertIn('fell', text)
        self.assertIn('while', text)
        self.assertNotIn('less than', text)
        value, price = fact(sc, metric='value per share', entity='Base')['id'], fact(sc, metric='share price')['id']
        self.assertIn('below its share price of $132', compose(sc, 'compare', value, price).text)

    def test_every_candidate_claim_composes_without_internal_or_relative_words(self):
        banned = re.compile(r"\b(today|this year|now|record|ever|engine|saved run|house|the plan|plan's|tenfold|peaked)\b|[^\x00-\u02ff$%’'—–]", re.I)
        for ticker in TICKERS:
            cat = walmart() if ticker == 'WMT' else build(ticker)
            count = 0
            for record in cat.available():
                for item in exhibits.candidate_claims(record):
                    count += 1
                    self.assertIsNone(banned.search(item['text']), (ticker, record.key, item['text']))
                    self.assertTrue(item['text'][:1].isupper() or item['text'][:1] == '$', item['text'])
            self.assertGreater(count, 400, ticker)

    def test_the_reviewers_titles_as_claims(self):
        """Review 2's Walmart titles as claims (fixture from fix2/titles_claims.py): false ones refused or impossible, true ones composed."""
        # The title probes specify a common November 25 close. Their trimmed
        # input omits price observations, so supply that premise explicitly.
        peers = records('WMT')['peers']
        for row in peers['companies']:
            if row['status'] == 'included':
                row['figures'].setdefault('price', {})['as_of'] = '2026-11-25'
        cat = build('WMT', cases=True, peers=peers)
        with open(FIXTURES / 'claims_review2_wmt.json', encoding='utf-8') as handle:
            probes = json.load(handle)
        wrong = []
        for probe in probes:
            if probe['claim'] is None:
                continue
            title = cat[probe['key']].compose_title(probe['claim'])
            if probe['result'] == 'refused':
                if title.ok:
                    wrong.append((probe['why'], title.text))
            elif not title.ok or title.text != probe['text']:
                wrong.append((probe['why'], title.problems or title.text))
        self.assertEqual(wrong, [])
        self.assertEqual(sum(1 for p in probes if p['expect'] is False), 59)
        self.assertEqual(sum(1 for p in probes if p['expect'] is True), 27)
        self.assertFalse(any(p['result'] in ('ACCEPTED', 'NOT EXPRESSED') for p in probes))

    def test_bind_title_is_retired(self):
        record = walmart()['revenue_profit_indexed']
        rev = fact(record, kind='change', metric='revenue')['id']
        self.assertFalse(record.bind_title(f'Revenue rose {{{rev}}}').ok)
        self.assertIn('compose_title', record.bind_title(f'Revenue rose {{{rev}}}').problems[0])
        self.assertEqual(record.bind_title(f'{{{rev}}}').text, '$266.7B')


class ReviewOneFixes(unittest.TestCase):
    """The findings of the first exhibit review (review-exhibits-1.md), each held by a test."""

    def test_growth_over_years_with_a_gap(self):   # B8, M1
        history = records('WMT')['history']
        del history['annual']['lines']['revenue']['values']['2019']
        record = build('WMT', history=history)['revenue_profit_indexed']
        labels = record.args['x_labels']
        self.assertIn('FY2019', labels)
        self.assertIsNone(record.args['series'][0]['values'][labels.index('FY2019')])
        self.assertIn('no revenue figure for FY2019', record.subtitle)      # fix 5: operating profit keeps its own year
        self.assertNotIn('operating profit figure', record.subtitle)
        self.assertIsNotNone(record.args['series'][1]['values'][labels.index('FY2019')])
        rev = history['annual']['lines']['revenue']['values']
        growth = next(f for f in record.facts if f['metric'] == 'revenue growth a year')['value']
        self.assertAlmostEqual(growth, (rev['2026'] / rev['2012']) ** (1 / 14) - 1, places=12)
        ranks = [f for f in record.facts if f['kind'] == 'extreme' and f['metric'] == 'revenue']
        self.assertTrue(ranks and all(f.get('missing') == 'FY2019' for f in ranks))
        self.assertFalse([f for f in record.facts if f['kind'] == 'extreme' and f['metric'] == 'operating profit' and f.get('missing')])
        title = compose(record, 'extreme', 'highest_revenue_years')
        self.assertFalse(title.ok)
        self.assertIn('no figure for FY2019', title.problems[0])

    def test_alphabet_axis_keeps_the_missing_years(self):   # M1 on the real record
        record = build('GOOGL')['capex_depreciation']
        self.assertIn('no depreciation and amortization figure for 2014 to 2020', record.subtitle)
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
        self.assertTrue(row[1].startswith('n.r. ($'), row)      # the grid's cell prints the same words (review 8)
        self.assertIn('n.r.: no margin up to 95%', cat['required_margin_steps'].subtitle)
        fact = next(f for f in cat['required_margin_steps'].facts if f['metric'] == 'value per share at the highest margin tried')
        self.assertLess(fact['value'], float(cat.inputs.price))

    def test_facts_carry_the_year_and_the_bound_their_text_prints(self):
        """The floor the price needs is reached by the last forecast year; a grid that stops at a margin says which."""
        for ticker in ('AAPL', 'KO'):
            cat = build(ticker, cases=True)
            inp = cat.inputs
            steps, level = cat['required_margin_steps'], cat['required_margin_level']
            asked = lambda f: f.get('kind') == 'extreme' and f['metric'].startswith('operating margin the price requires')
            for which in ('highest', 'lowest'):
                fact = next(f for f in steps.facts if asked(f) and f['which'] == which)
                self.assertEqual((fact['at'], fact['span']), (inp.forecast_fy(inp.horizon), None), ticker)
            floor = next(f for f in steps.facts if f['metric'] == 'operating margin the price requires at a 15% return')
            self.assertEqual(floor['at'], inp.forecast_fy(inp.horizon))
            for fact in (f for f in level.facts if asked(f)):
                self.assertEqual((fact['at'], fact['span']), (None, [inp.forecast_fy(1), inp.forecast_fy(inp.horizon)]), ticker)
            bounds = [f['bound'] for f in steps.facts if 'bound' in f]
            unreached = [f for f in steps.facts if f['metric'] == 'value per share at the highest margin tried']
            self.assertEqual(len(bounds), len(unreached), ticker)
            self.assertTrue(all(b == 0.95 for b in bounds))
            self.assertEqual(bool(bounds), '95%' in steps.subtitle, ticker)

    def test_value_steps_and_window_say_what_they_are(self):   # M5
        cat = build('KO', cases=True)
        facts = {f['metric']: f.get('value') for f in cat['value_steps'].facts}
        self.assertNotIn('price not reached on this path', facts)
        self.assertGreater(facts['value after every step above the price by'], 0)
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
        self.assertIn('range of error', record.subtitle)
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
        self.assertEqual(req['Revenue growth a year, one rate for every forecast year'], '34.84%')
        floor = next(f for f in cat['required_margin_steps'].facts if f['metric'] == 'operating margin the price requires at a 15% return')
        self.assertTrue(floor['entity'].startswith('15% after the forecast'))

    def test_growth_path_comparators_and_company_multiple_bases(self):
        cat = walmart()
        self.assertIn('compound annual rate', cat['price_requirements'].source)
        self.assertIn('replaces all years', cat['price_requirements'].source)
        self.assertIn('reported operating profit', cat['peer_multiples'].source)
        self.assertIn('Peer multiples use outstanding shares', cat['peer_multiples'].source)
        self.assertNotIn("market's average risk", cat['cost_of_capital'].source)
        for key in ('value_grid', 'value_by_margin'):
            self.assertNotIn('in bold', cat[key].subtitle)
        self.assertNotIn('finance leases are deducted', build('KO')['debt_leases'].source)

    def test_peer_sources_name_what_they_use(self):   # M11
        cat = walmart()
        for key in ('peer_margins_ten_years', 'peer_margin_history', 'peer_capex', 'peer_economics', 'margin_turnover'):
            self.assertNotIn('prices at', cat[key].source, key)
        self.assertIn('fifteen fiscal years', cat['peer_capex'].source)
        self.assertIn('prices at', cat['peer_multiples'].source)

    def test_accounting_depreciation_and_investment_residual_are_distinct(self):
        exhibit = build('KO')['capex_depreciation']
        self.assertIn('working capital', exhibit.subtitle)
        self.assertNotIn('depreciation implied', str(exhibit.facts).lower())
        self.assertIn('investment residual', str(exhibit.facts).lower())

    def test_base_conventions_and_peer_disclosures(self):
        valuation = records('KO')['valuation']
        base = valuation['scenarios']['base']
        base.update(terminal_growth_source='risk_free_rate', terminal_roic_applied=base['terminal_rate'])
        peers = records('KO')['peers']
        row = next(c for c in peers['companies'] if c['status'] == 'included' and c['ticker'] != 'KO')
        row['figures'].pop('operating_lease_liabilities', None)
        cat = build('KO', valuation=valuation, peers=peers)
        self.assertIn('Missing operating lease figures', cat['peer_multiples'].source)
        self.assertIn('Included in the standard case', cat['convention_steps'].source)
        self.assertNotIn('not applicable to this plan', cat['convention_steps'].source)

    def test_peer_multiples_use_the_observed_close_even_before_the_market_opens(self):
        peers = records('KO')['peers']
        peers['valuation_date'] = '2026-11-30'
        rows = [r for r in peers['companies'] if r['status'] == 'included' and r['ticker'] != 'KO']
        for row in rows:
            row.setdefault('figures', {}).setdefault('price', {})['as_of'] = '2026-11-27'
        exhibit = build('KO', peers=peers)['peer_multiples']
        self.assertIn('November 27, 2026 close', exhibit.subtitle)
        self.assertIn('November 27, 2026 close', exhibit.source)
        self.assertNotIn('November 30, 2026 close', str(exhibit.facts))
        rows[0]['figures']['price']['as_of'] = '2026-11-25'
        mixed = build('KO', peers=peers)['peer_multiples']
        self.assertIn('on or before November 30, 2026', mixed.subtitle)
        self.assertIn('November 27, 2026 close', str(mixed.facts))
        rows[0]['figures']['price'].pop('as_of')
        self.assertNotIn('November 30, 2026 close', build('KO', peers=peers)['peer_multiples'].source)

    def test_minor_findings(self):
        history = records('WMT')['history']
        history['fiscal_years'] = [r for r in history['fiscal_years'] if r['fiscal_year'] < 2026]
        record = build('WMT', history=history)['debt_leases']
        self.assertNotEqual(record.status, 'failed')                                   # m1
        ko = {r[0].strip('*'): r[1:] for r in build('KO')['debt_leases'].data['rows']}
        self.assertEqual(ko['Debt including finance leases'], ['n.a.', 'n.a.'])        # m2
        self.assertIn('Financial debt / operating profit', ko)
        bridge = walmart()['equity_bridge'].data['rows'][2][0]
        self.assertIn('minority interests', bridge)                                    # m3
        text = json.dumps({k: v for k, v in walmart().to_dict(traces=False).items() if k == 'exhibits'})
        for words in ("today's", 'Today', 'Now:'):
            self.assertNotIn(words, text)                                              # m5
        self.assertIn('15% return, median rates, last ten years', walmart()['growth_grid'].data['columns'])   # m6
        self.assertIn('as reported', next(f['basis'] for f in walmart()['peer_margins_ten_years'].facts if f['kind'] == 'change'))   # m7
        self.assertIn('split-adjusted', walmart()['buybacks'].source)                  # m8
        self.assertIn('diluted shares', walmart()['peer_multiples'].source)           # m9


class ReviewTwoFixes(unittest.TestCase):
    """The findings of the second exhibit review (review-exhibits-2.md), each held by a test."""

    def test_cost_per_100_cells_sit_under_their_columns(self):   # M1
        record = walmart()['cost_per_100']
        columns, rows = record.data['columns'], record.data['rows']
        self.assertTrue(all(len(r) == len(columns) for r in rows))
        us = next(r for r in rows if r[0] == 'Walmart U.S.')
        self.assertEqual(us[columns.index('Segment operating margin')], '5.2%')
        self.assertEqual(us[columns.index('Share of segment sales')], '68%')      # the table prints what the bars label (review 8)
        self.assertEqual(us[columns.index('Operating profit')], '')
        company = rows[0]
        self.assertEqual(company[columns.index('Segment operating margin')], '')
        self.assertEqual(company[columns.index('Operating profit')], '4.2%')

    def test_expense_ratio_rows_keep_their_year_after_a_gap(self):   # M2
        history = records('WMT')['history']
        for line in ('cost_of_revenue', 'gross_profit'):
            history['annual']['lines'][line]['values'].pop('2016', None)
        record = build('WMT', history=history)['expense_ratio_change']
        rows = {r[0]: r for r in record.data['rows']}
        self.assertNotIn('FY2016', rows)
        lines = history['annual']['lines']
        ratio = lambda y: (lines['revenue']['values'][y] - lines['cost_of_revenue']['values'][y] - lines['operating_income']['values'][y]) / lines['revenue']['values'][y]
        self.assertEqual(rows['FY2026'][1], f'{ratio("2026") * 100:.2f}%')
        self.assertEqual(rows['FY2017'][2], '')            # no change across the gap
        data = copy.deepcopy(records('WMT'))
        data['history'] = history
        self.assertEqual(exhibits.trace_check([record.to_dict()], data)['problems'], [])

    def test_the_tracer_checks_where_a_number_sits(self):   # M9
        item = copy.deepcopy(walmart()['expense_ratio_change'].to_dict())
        rows = item['data']['rows']
        rows[-1][1], rows[-2][1] = rows[-2][1], rows[-1][1]   # two years' ratios swapped
        problems = exhibits.trace_check([item], records('WMT'))['problems']
        self.assertTrue(any('computed from' in p or 'belongs' in p for p in problems), problems)
        item = copy.deepcopy(walmart()['cost_per_100'].to_dict())
        row = item['data']['rows'][1]
        row[-3], row[-4] = row[-4], row[-3]                   # a segment margin moved one column left
        self.assertTrue(exhibits.trace_check([item], records('WMT'))['problems'])
        item = copy.deepcopy(walmart()['summary'].to_dict())
        item['data']['rows'][3][3] = '1' + item['data']['rows'][3][3]   # "4.2%" inside "14.2%"
        self.assertTrue(any('belongs' in p for p in exhibits.trace_check([item], records('WMT'))['problems']))

    def test_uses_of_cash_say_what_was_found(self):   # M3
        text = build('MSFT')['cash_uses'].source
        self.assertNotIn('not reported', text)
        self.assertIn('no figure for them was found', text)
        labels = [r[0] for r in build('GOOGL')['cash_uses'].data['rows']]
        # Review 3 (m13): years with a zero are figures but not payments, so the label counts the years paid.
        self.assertTrue(any(l.startswith('Dividends (paid in') for l in labels), labels)

    def test_bridge_note_names_what_net_debt_nets(self):   # M4, m7
        apple = build('AAPL')['equity_bridge']
        self.assertIn('long-term marketable securities', apple.source)
        self.assertEqual(apple.data['rows'][1][0], 'Net cash')
        self.assertEqual(walmart()['equity_bridge'].data['rows'][1][0], 'Net debt')
        self.assertTrue(walmart()['equity_bridge'].data['rows'][1][1].startswith('('))   # a deduction, in parentheses
        # The debt table carries the bridge's own net debt, so the two exhibits cannot disagree.
        last = build('AAPL')['debt_leases'].data['rows'][-1]
        self.assertEqual(last[0], 'Net cash in the bridge to equity')
        self.assertEqual(last[-1], '56.8')
        self.assertIn('long-term marketable securities', build('AAPL')['debt_leases'].source)

    def test_signposts_tell_every_path_apart(self):   # M5
        for ticker in TICKERS:
            cat = walmart() if ticker == 'WMT' else build(ticker, cases=True) if ticker == 'AAPL' else build(ticker)
            record = cat['signposts']
            if not record.available:
                continue
            for row in record.data['rows']:
                if not row[0].startswith('Operating margin,'):
                    continue
                values = [float(c.strip('%')) for c in row[1:] if c.endswith('%')]
                gaps = [abs(a - b) for i, a in enumerate(values) for b in values[i + 1:]]
                self.assertGreaterEqual(min(gaps), 0.45, (ticker, row))

    def test_cross_basis_segment_changes_carry_the_caveat(self):   # M6, m12
        record = build('MSFT')['segment_margins']
        cross = [f for f in record.facts if f['kind'] == 'change' and f.get('caveat', '').startswith('across')]
        self.assertTrue(cross)
        self.assertIn('changes of segment basis', compose(record, 'change', cross[0]['id']).text)
        # The caveat travels into every claim that cites the fact, a comparison too.
        history = build('MSFT')['segment_history']
        rates = [f for f in history.facts if f.get('measure') == 'rate' and f.get('caveat')]
        # Two segments are compared over one window (a change told from the current basis has a window of its own).
        pair = next((a, b) for a in rates for b in rates if a is not b and a['when'] == b['when'])
        self.assertIn(pair[0]['caveat'], compose(history, 'compare', pair[0]['id'], pair[1]['id']).text)
        one = [f for f in record.facts if f['id'].endswith('margin_change_one_basis')]
        self.assertTrue(one and all(re.fullmatch(r'[a-z0-9_]+', f['id']) for f in one))

    def test_evidence_numbers_belong_to_their_row(self):   # M7, M8
        inputs = exhibits.Inputs(**records('WMT'))
        base = {'schema': exhibits.EVIDENCE_SCHEMA, 'source_line': "Walmart's third-quarter fiscal 2027 earnings release"}
        quote = 'Global advertising business2 up 25%'
        cases = [  # (cells, words)
            ([{'value': 'Walmart Connect'}, {'value': 0.25, 'source': 'S6', 'quote': quote}], "does not name the row"),
            ([{'value': 'Global advertising'}, {'value': 0.25, 'source': 'S6', 'quote': quote}], 'written as a usd figure'),
        ]
        for (cells, words), kind in zip(cases, ('percent', 'usd')):
            spec = dict(base, key='t', name='t', columns=[{'name': '', 'kind': 'label'}, {'name': 'Growth', 'kind': kind}], rows=[{'cells': cells}])
            record, problems = exhibits.evidence_exhibit(spec, inputs)
            self.assertEqual(record.status, 'rejected')
            self.assertTrue(any(words in p for p in problems), problems)
        self.assertEqual([round(v, 4) for v, _ in exhibits.quote_numbers('filed as EX-99.1 and business2')], [])
        # The review's swap: both figures are in one quote, each against the other's line.
        s6 = ' '.join(e['text'] for e in next(x for x in records('WMT')['sources'] if x['id'] == 'S6')['data']['excerpts'])
        start = s6.index('Revenue growth of 5.2%')
        passage = s6[start:s6.index('globally', start) + len('globally')]
        swapped = dict(base, key='swap', name='swap', columns=[{'name': '', 'kind': 'label'}, {'name': 'Q3 FY27', 'kind': 'percent'}],
                       rows=[{'cells': [{'value': 'eCommerce sales'}, {'value': 0.052, 'source': 'S6', 'quote': passage}]},
                             {'cells': [{'value': 'Revenue growth'}, {'value': 0.17, 'source': 'S6', 'quote': passage}]}])
        record, problems = exhibits.evidence_exhibit(swapped, inputs)
        self.assertEqual(record.status, 'rejected')
        self.assertEqual(sum('nearest' in p for p in problems), 2, problems)
        right = dict(swapped, rows=[{'cells': [{'value': 'eCommerce sales'}, {'value': 0.17, 'source': 'S6', 'quote': passage}]},
                                    {'cells': [{'value': 'Revenue growth'}, {'value': 0.052, 'source': 'S6', 'quote': passage}]}])
        self.assertEqual(exhibits.evidence_exhibit(right, inputs)[1], [])
        # Review 3 (M10): a basis-point figure is a change only when its quote says it rose or fell; then it shows its sign.
        for quote, shown, delta in (('Global advertising 25 basis points', '25 bp', None), ('Global advertising rose 25 basis points', '+25 bp', True)):
            record, problems = exhibits.evidence_exhibit(dict(base, key='bp', name='bp', columns=[{'name': '', 'kind': 'label'}, {'name': 'Change', 'kind': 'bp'}],
                                                             rows=[{'cells': [{'value': 'Global advertising'}, {'value': 0.0025, 'source': 'D1', 'quote': quote}]}]),
                                                        exhibits.Inputs(**records('WMT'), dossier={'documents': [{'doc_id': 'D1', 'sections': [{'text': quote}]}]}))
            self.assertEqual(problems, [])
            self.assertEqual(record.data['rows'][0][1], shown)
            self.assertEqual(record.facts[0]['value'], 25.0)
            self.assertEqual(record.facts[0].get('delta'), delta)

    def test_superlatives_state_their_window(self):   # M10
        for item in exhibits.candidate_claims(walmart()['margin_structure']):
            if item['claim']['type'] == 'extreme':
                self.assertIn('FY2012', item['text'])
                self.assertIn('FY2026', item['text'])

    def test_first_report_exhibits(self):   # M11
        cat = walmart()
        cost = cat['cost_of_capital']
        self.assertTrue(cost.available, cost.reason)
        rows = {r[0].strip('*'): r[1:] for r in cost.data['rows']}
        calc = records('WMT')['valuation']['discount_rate_calculation']
        self.assertEqual(rows['Cost of capital (WACC)'][0], f"{calc['market_wacc'] * 100:.2f}%")
        self.assertEqual(rows['Cost of capital (WACC)'][1], f"{calc['terminal_wacc'] * 100:.2f}%")
        history = cat['segment_history']
        self.assertTrue(history.available)
        self.assertEqual(len(history.data['columns']), 1 + 15)
        self.assertTrue(cat['ev_ebitda'].available)
        self.assertTrue(any(r[0].startswith('EBITDA') for r in cat['summary'].data['rows']))
        grid = cat['wacc_growth_grid']
        self.assertTrue(grid.available)
        self.assertIn('terminal growth does not move the value', grid.source)
        ytd = cat['year_to_date']
        self.assertTrue(ytd.available, ytd.reason)
        self.assertEqual(ytd.data['rows'][0][:3], ['Revenue', '365.7', '343.0'])
        self.assertIn('no index prices', cat['price_against_index'].reason)
        self.assertIn('no 10-Q', build('AAPL')['year_to_date'].reason)

    def test_price_against_an_index(self):   # M11
        data = records('WMT')
        closes = {y: {'value': 1000.0 * (1.08 ** (int(y) - 2012)), 'close_date': c['close_date']} for y, c in data['prices']['closes'].items()}
        index = {'schema': exhibits.PRICES_SCHEMA, 'symbol': '^GSPC', 'closes': closes}
        record = exhibits.catalog(exhibits.Inputs(**data, index_prices=index), cases=False)['price_against_index']
        self.assertTrue(record.available, record.reason)
        rate = fact(record, metric='index growth a year')
        self.assertAlmostEqual(rate['value'], 0.08, places=9)
        self.assertEqual(exhibits.trace_check([record.to_dict()], dict(data, index_prices=index))['problems'], [])

    def test_reading_copy(self):   # m3, m4, m5, m6, m9, m10, m16
        text = json.dumps([{k: r.to_dict(traces=False).get(k) for k in ('subtitle', 'source', 'data', 'notes', 'name')} for r in walmart().available()])
        for words in ('engine', "The plan's", "plan's", 'The plan forecasts', 'house conventions', 'earlier house rule', 'today', 'this year'):
            self.assertNotIn(words, text)
        for record in walmart().available():
            for field in (record.subtitle, record.source, json.dumps(record.data)):
                self.assertNotIn('operating income', field.replace('Operating income', 'operating income'), record.key)
        self.assertIn('annual report, FY2026', walmart()['cost_per_100'].source)
        self.assertIn('FY2024 to FY2026', walmart()['margin_bridge'].source)
        self.assertIn('2015 to 2025', build('GOOGL')['roic_turnover'].source)
        self.assertNotIn('trailing', walmart()['pe_history'].subtitle)
        extremes = [f for f in walmart()['pe_history'].facts if f['kind'] == 'extreme']
        self.assertTrue(all(f['entity'].startswith('FY') for f in extremes))
        self.assertIn('no finance lease figure was found', build('KO')['debt_leases'].source)
        msft = {r[0]: r[1:] for r in build('MSFT')['debt_leases'].data['rows']}
        net = next(v for k, v in msft.items() if 'less cash' in k)
        self.assertNotIn('net cash 0.0x', net)

    def test_names(self):   # m8
        dossier = {'documents': [{'doc_id': 'D1', 'role': 'annual_report', 'sections': [{'text': 'Our competitors include PepsiCo, Inc. and Keurig Dr Pepper.'}]}]}
        cat = exhibits.catalog(exhibits.Inputs(**records('KO'), dossier=dossier), cases=False)
        self.assertIn('PepsiCo', [r[0] for r in cat['peer_economics'].data['rows']])
        self.assertEqual(exhibits._poss('Productivity and Business Processes'), "Productivity and Business Processes'")
        labels = [r[0] for r in walmart()['scenarios'].data['rows']]
        self.assertTrue(any(l.startswith('Membership and other income') for l in labels), labels)

    def test_value_steps_split_the_optimistic_forecast(self):   # m11
        record = walmart()['value_steps']
        labels = [r[0] for r in record.data['rows']]
        self.assertIn('The optimistic forecast, at base-case margins', labels)
        self.assertIn('The optimistic margins', labels)
        step = fact(record, id='optimistic_margin_step')
        self.assertIn('with the optimistic ones', compose(record, 'effect', step['id']).text)

    def test_expense_ratio_extremes_are_changes(self):   # m13
        record = walmart()['expense_ratio_change']
        low = fact(record, kind='extreme', which='lowest')
        text = compose(record, 'extreme', low['id']).text
        self.assertIn('fell the most' if low['value'] < 0 else 'rose the least', text)

    def test_financial_company_skips(self):   # m14
        peers = records('WMT')['peers']
        peers['companies'][0]['sic'] = '6022'
        cat = build('WMT', peers=peers)
        for key in ('ev_by_period', 'equity_bridge', 'debt_leases', 'margin_turnover', 'roic_turnover', 'ev_ebitda'):
            self.assertFalse(cat[key].available, key)
        self.assertEqual(cat['peer_multiples'].data['columns'][1:2], ['Market value / net income'])
        self.assertNotIn('EV / operating profit', cat['peer_multiples'].data['columns'])

    def test_requirement_that_does_not_move(self):   # m15
        rows = {r[0]: r[2] for r in build('KO', cases=True)['price_requirements'].data['rows']}
        self.assertTrue(rows['Terminal growth'].startswith('n.m.'), rows['Terminal growth'])


class WriterStageItems(unittest.TestCase):
    """The four exhibit items the writer stage (report/writer) raised."""

    def test_a_unit_before_a_full_stop_is_read(self):
        self.assertEqual([round(v) for v, _ in exhibits.quote_numbers('revenue was $2,440 million.')], [2_440_000_000])
        self.assertEqual([round(v, 6) for v, _ in exhibits.quote_numbers('up 5.2%.')], [0.052])

    def test_source_lines_name_the_workbook_sheets(self):
        for record in walmart().available():
            self.assertNotIn('History.', record.source, record.key)
            self.assertNotIn('History and', record.source, record.key)
            self.assertNotIn('History', record.sheets, record.key)
            self.assertTrue(set(record.sheets) <= set(exhibits.SHEETS), record.key)
        self.assertIn('Model sheet: Historicals.', walmart()['revenue_profit_indexed'].source)
        self.assertEqual(walmart()['cost_of_capital'].sheets, ['WACC', 'Inputs'])

    def test_the_writer_adapter(self):
        record = walmart()['revenue_profit_indexed']
        rev = fact(record, kind='change', metric='revenue')['id']
        self.assertEqual(exhibits.exhibit_title(record, 'change', [rev], 'revenue').text, compose(record, 'change', rev).text)
        self.assertTrue(exhibits.exhibit_title(record, 'change', [rev]).ok)
        refused = exhibits.exhibit_title(record, 'change', [rev], 'net sales growth')
        self.assertFalse(refused.ok)
        self.assertIn('the noun comes from the facts', refused.problems[0])

    def test_a_table_of_text_is_titled_from_its_count(self):
        quote = 'Our acquisitions included Vizio in fiscal 2025 and Vibe in fiscal 2026.'
        dossier = {'documents': [{'doc_id': 'D1', 'sections': [{'text': quote}]}]}
        inputs = exhibits.Inputs(**records('WMT'), dossier=dossier)
        spec = {'schema': exhibits.EVIDENCE_SCHEMA, 'key': 'deals', 'name': 'Acquisitions', 'source_line': "Walmart's FY2026 10-K",
                'columns': [{'name': 'Company', 'kind': 'label'}, {'name': 'When', 'kind': 'text'}],
                'rows': [{'cells': [{'value': 'Vizio'}, {'text': 'Vizio in fiscal 2025', 'source': 'D1', 'quote': quote}]},
                         {'cells': [{'value': 'Vibe'}, {'text': 'Vibe in fiscal 2026', 'source': 'D1', 'quote': quote}]}],
                'rows_are': 'acquisitions', 'row_is': 'acquisition', 'span': ['FY2025', 'FY2026']}
        record, problems = exhibits.evidence_exhibit(spec, inputs)
        self.assertEqual(problems, [])
        count = next(f for f in record.facts if f['measure'] == 'count')
        self.assertEqual(compose(record, 'count', count['id'], variant=0).text, 'Walmart reported 2 acquisitions from FY2025 to FY2026: Vizio and Vibe')
        for change, words in ((dict(rows_are='mergers'), 'rows_are'), (dict(span=['last year', 'FY2026']), 'span is'),
                              (dict(rows=[{'cells': [{'value': 'Vizio'}, {'text': 'bought in 2019', 'source': 'D1', 'quote': quote}]}]), 'is not in its quote'),
                              (dict(rows=[{'cells': [{'value': 'Flipkart'}, {'text': 'Vizio in fiscal 2025', 'source': 'D1', 'quote': quote}]}]), 'names its label')):
            _, problems = exhibits.evidence_exhibit(dict(spec, **change), inputs)
            self.assertTrue(any(words in p for p in problems), (change, problems))


class SignConvention(unittest.TestCase):
    """One sign convention in every printed table: negatives in parentheses, liabilities and uses of cash positive."""

    AMOUNTS = ('B1', 'B0', 'B1_neg', 'usdB1', 'usdB0', 'usd0', 'usd2')

    def test_no_amount_prints_with_a_minus_sign(self):
        for ticker in TICKERS:
            cat = walmart() if ticker == 'WMT' else build(ticker)
            for record in cat.available():
                for cell in record.cells:
                    if cell.get('format') in self.AMOUNTS:
                        self.assertFalse(re.match(r'^\*?\*?-', cell['text']), (ticker, record.key, cell['where'], cell['text']))

    def test_liabilities_and_uses_print_positive(self):
        lines = ('Short-term borrowings', 'Long-term debt', 'Financial debt', 'Finance lease liabilities', 'Debt including finance leases',
                 'Operating lease liabilities')
        for ticker in TICKERS:
            cat = walmart() if ticker == 'WMT' else build(ticker)
            for row in cat['debt_leases'].data['rows']:
                if row[0].strip('*').startswith(lines) and '/' not in row[0]:
                    self.assertFalse(any(str(c).startswith('(') for c in row[1:]), (ticker, row))
            for row in cat['cash_uses'].data['rows']:
                self.assertFalse(any(str(c).startswith('(') for c in row[1:]), (ticker, row))
        # Liabilities a source stores as negative numbers still print as the filings show them.
        history = records('WMT')['history']
        for line in ('total_debt', 'long_term_debt', 'short_term_borrowings', 'finance_lease_liability', 'operating_lease_liability', 'capital_expenditure',
                     'dividends', 'repurchases'):
            history['annual']['lines'][line]['values'] = {y: -abs(v) for y, v in history['annual']['lines'][line]['values'].items()}
        cat = build('WMT', history=history)
        rows = {r[0].strip('*'): r[1:] for r in cat['debt_leases'].data['rows']}
        self.assertEqual(rows['Financial debt'][-1], '44.8')
        self.assertFalse(any(str(c).startswith('(') for r in cat['cash_uses'].data['rows'] for c in r[1:]))

    def test_deductions_say_so(self):
        cat = walmart()
        self.assertIn('deductions in parentheses', cat['equity_bridge'].subtitle)
        self.assertIn('in parentheses', cat['fcff_forecast'].subtitle)
        self.assertTrue(all(not r[0].startswith(('Less ', 'Plus ')) for r in cat['equity_bridge'].data['rows']))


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

    def test_indexed_columns_with_a_shared_row_suffix_stay_on_the_named_line(self):
        labels = ['Concentrate operations', 'Finished product operations']
        quotes = ['Concentrate operations $ 100 $ 200 $ 300', 'Finished product operations 10 20 30']
        def check(quote, row, index, amount):
            return exhibits._quote_belongs(quote, amount * 1e6, 'usd', labels[row], [labels[1-row]],
                                           {'quote_unit': 'M', 'quote_index': index})
        self.assertIsNone(check(quotes[0], 0, 2, 300))
        self.assertIsNone(check(quotes[1], 1, 2, 30))
        self.assertIsNotNone(check(' '.join(quotes), 0, 5, 30))
        self.assertIsNotNone(check(quotes[1], 0, 2, 30))
        self.assertIsNotNone(check(quotes[0], 0, 1, 300))

    def test_a_sourced_table_becomes_a_record(self):
        record, problems = exhibits.evidence_exhibit(fee_table(), self.inputs)
        self.assertEqual(problems, [])
        self.assertTrue(record.available)
        self.assertEqual(record.kind, 'evidence')
        self.assertEqual(record.args['rows'][1][1], '36%')
        title = compose(record, 'rank', 'highest_growth_rows', variant=0, precision=0)
        self.assertEqual(title.text, "Walmart Connect had the highest growth of the 3 lines, 36%, ahead of Global advertising's 25%", title.problems)
        self.assertFalse(compose(record, 'rank', 'walmart_connect_growth_growth').ok)
        result = exhibits.trace_check([record.to_dict()], records('WMT'), [fee_table()])
        self.assertEqual(result['problems'], [])

    def test_derived_cells_and_amount_quotes(self):
        spec = fee_table(columns=[{'name': '', 'kind': 'label'}, {'name': 'Q3 FY2027', 'kind': 'usd', 'scale': 'B'},
                                  {'name': 'Q3 FY2026', 'kind': 'usd', 'scale': 'B'}, {'name': 'Growth', 'kind': 'percent'}],
                         rows=[{'cells': [{'value': 'Membership and other income'},
                                          {'value': 2.078e9, 'source': 'S6', 'quote': 'Membership and other income 2,078 1,727 20', 'quote_unit': 'M'},
                                          {'value': 1.727e9, 'source': 'S6', 'quote': 'Membership and other income 2,078 1,727 20', 'quote_unit': 'M',
                                           'quote_index': 1},
                                          {'derived': 'r0c1 / r0c2 - 1'}]}], series_columns=[2, 1])
        record, problems = exhibits.evidence_exhibit(spec, self.inputs)
        self.assertEqual(problems, [])
        self.assertEqual(record.args['rows'][0][3], '20.3%')
        change_id = next(f['id'] for f in record.facts if f['kind'] == 'change')
        title = compose(record, 'change', change_id, variant=0)
        self.assertEqual(title.text, "Walmart's membership and other income rose $351M from Q3 FY2026 to Q3 FY2027, to $2.1B", title.problems)
        # Without quote_index the second amount of the line is not the one nearest its label, so the cell is refused.
        spec['rows'][0]['cells'][2].pop('quote_index')
        _, problems = exhibits.evidence_exhibit(spec, self.inputs)
        self.assertTrue(any('nearest' in p for p in problems), problems)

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
