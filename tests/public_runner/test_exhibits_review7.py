"""The findings of the seventh exhibit review (review-exhibits-7.md), each held as a rule that fails on 511679d.

B1 a path the share price requires is the base case's margins plus an amount that grows evenly, and every text says that and
nothing about the margin's own steps; B2 and M2 a peer panel draws each series at the day its fiscal year ends and prints
at its edges the dates of the points there; M1 a title is never finer than the chart it heads; m1 to m3 the minors (a table
column the subtitle names, a lease interest under the threshold, a "rose" over a line that swings). Fixtures:
fixtures/exhibits/<TICKER>.json.
"""
import datetime
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from investmentideas import exhibit_catalog as ec  # noqa: E402
from investmentideas import exhibits  # noqa: E402
from investmentideas import report_charts as rc  # noqa: E402
import test_exhibits_review3 as r3  # noqa: E402

TICKERS = r3.TICKERS


def cases_catalog(ticker):
    return r3.build(ticker, cases=True)


def every_case_record():
    for ticker in TICKERS:
        for record in cases_catalog(ticker).available():
            yield ticker, record


def texts_of(record):
    yield record.subtitle or ''
    yield record.source or ''
    yield record.name or ''
    for item in exhibits.candidate_claims(record):
        yield item['text']
    for fact in record.facts:
        yield fact.get('when') or ''
        yield from fact.get('conditions') or ()


# ---------------------------------------------------------------- B1
class RequiredPathsAreBasePlusAnEvenlyGrowingAmount(unittest.TestCase):
    def path_steps(self, cat, fact):
        """(the amounts added to the base case's margins, the margins of the path), by the case engine's own plan."""
        inp = cat.inputs
        base = [float(inp.cf('base', t, 'ebit_margin')) for t in range(1, inp.horizon + 1)]
        added = float(fact['value']) - base[-1]
        plan = cat.context.cases.plan_for({'margins': {'shape': 'ramp', 'added': added}})
        path = [float(m) for m in plan['scenarios']['base']['ebit_margins']]
        return [p - b for p, b in zip(path, base)], path

    def test_the_added_amount_grows_evenly_and_has_one_sign_in_every_year(self):
        count = uneven_margins = 0
        for ticker in TICKERS:
            cat = cases_catalog(ticker)
            record = cat['required_margin_steps']
            for f in record.facts:
                if f.get('measure') != 'requirement' or f['kind'] != 'level':
                    continue
                count += 1
                amounts, path = self.path_steps(cat, f)
                steps = [b - a for a, b in zip(amounts, amounts[1:])]
                self.assertAlmostEqual(amounts[0], 0.0, places=12)
                self.assertLess(max(steps) - min(steps), 1e-9, (ticker, f['id']))     # every year's step of the amount is the same
                margin_steps = [b - a for a, b in zip(path, path[1:])]
                uneven_margins += max(margin_steps) - min(margin_steps) > 0.0015       # the margin keeps the base case's shape
                # The word on the path is the sign of the amount, which every year shares.
                words = ' '.join([f.get('when') or ''] + list(f.get('conditions') or ()))
                if f['path'] == 'up':
                    self.assertTrue(all(a >= -1e-12 for a in amounts))
                    self.assertIn('raised', words)
                    self.assertNotIn('lowered', words)
                elif f['path'] == 'down':
                    self.assertTrue(all(a <= 1e-12 for a in amounts))
                    self.assertIn('lowered', words)
                    self.assertNotIn('raised', words)
        self.assertGreaterEqual(count, 40)
        self.assertGreater(uneven_margins, 10)    # most paths are not even in the margin itself: no text may say they are

    def test_no_text_says_a_margin_moves_by_the_same_amount_each_year(self):
        false = re.compile(r'\b(?:rising|falling|moving|rises?|falls?|moves?|moved|rose|fell)\b[^.;]{0,60}\bby the same amount each year\b|'
                           r'\bmargin\b[^.;]{0,80}\bsame amount each year\b|\bsame amount each year\b[^.;]{0,80}\bmargin\b', re.I)
        rate_glide = re.compile(r'moves by the same amount each year to the terminal rate')   # the discount rate does move in even steps
        count = 0
        for ticker, record in every_case_record():
            for text in texts_of(record):
                count += 1
                if record.key == 'cost_of_capital' and rate_glide.search(text):
                    continue
                self.assertIsNone(false.search(text), (ticker, record.key, text))
        self.assertGreater(count, 10000)

    def test_a_text_that_describes_the_added_amount_names_it_as_the_base_case_plus_that_amount(self):
        seen = set()
        for ticker, record in every_case_record():
            for text in texts_of(record):
                if 'grows evenly' in text:
                    seen.add(record.key)
                    self.assertRegex(text, r"the base case's margins (?:raised|lowered|adjusted|plus)", (ticker, record.key, text))
        self.assertTrue({'required_margin_steps', 'margin_paths', 'signposts', 'value_by_margin', 'value_by_terminal_margin'} <= seen, seen)

    def test_the_margin_path_series_are_the_base_plus_the_amount_and_the_words_follow_its_sign(self):
        for ticker in TICKERS:
            record = cases_catalog(ticker)['margin_paths']
            series = {s['name']: s['values'] for s in record.args['series']}
            n = len([v for v in series[next(k for k in series if k.startswith('The price'))] if v is not None])
            base = [v for v in series['Base case'] if v is not None][-n:]
            for name, values in series.items():
                if not name.startswith('The price'):
                    continue
                path = [v for v in values if v is not None]
                amounts = [p - b for p, b in zip(path, base)]
                steps = [b - a for a, b in zip(amounts, amounts[1:])]
                self.assertLess(max(steps) - min(steps), 1e-6, (ticker, name))
                facts = [f for f in record.facts if f.get('basis', '').startswith(name) and f.get('measure') == 'requirement']
                self.assertTrue(facts)
                for f in facts:
                    word = 'raised' if amounts[-1] > 0 else 'lowered'
                    self.assertIn(word, f['when'])
        # The subtitle names the amount, not the margin, as what grows evenly.
        self.assertIn('plus an amount that grows evenly', cases_catalog('MSFT')['margin_paths'].subtitle)


# ---------------------------------------------------------------- B2, M2
MONTHS = exhibits.MONTHS


def month_year(day):
    d = datetime.date.fromordinal(day)
    return f'{MONTHS[d.month - 1]} {d.year}'


class PeerPanelsLabelWhatTheyDraw(unittest.TestCase):
    def panels(self, ticker):
        record = r3.build(ticker)['peer_margin_history']
        return record, record.args['panels']

    def test_every_edge_label_names_the_day_of_the_point_drawn_there_and_sits_over_it(self):
        count = 0
        for ticker in TICKERS:
            record, panels = self.panels(ticker)
            chart = record.render()
            for panel, mini in zip(panels, chart.panels):
                xs = [x for s in panel['series'] for x, v in zip(s['xs'], s['values']) if v is not None]
                self.assertEqual(panel['x_labels'], [month_year(min(xs)), month_year(max(xs))], (ticker, panel['title']))
                svg = str(mini)
                points = [float(x) for poly in re.findall(r'<polyline[^>]*points="([^"]*)"', svg) for x, _ in (p.split(',') for p in poly.split())]
                left = re.search(r'<text x="([\d.]+)"[^>]*text-anchor="start">%s</text>' % re.escape(panel['x_labels'][0]), svg)
                right = re.search(r'<text x="([\d.]+)"[^>]*text-anchor="(end|middle|start)">%s</text>' % re.escape(panel['x_labels'][1]), svg)
                self.assertTrue(left and right, (ticker, panel['title'], panel['x_labels']))
                self.assertAlmostEqual(float(left.group(1)), min(points), delta=0.11, msg=(ticker, panel['title']))
                # The right label ends at, is centred on, or starts by its point; a label that is pushed in from the edge still covers it.
                width = rc.text_width(panel['x_labels'][1], 12)
                x = float(right.group(1))
                span = {'end': (x - width, x), 'middle': (x - width / 2, x + width / 2), 'start': (x, x + width)}[right.group(2)]
                self.assertTrue(span[0] - 0.11 <= max(points) <= span[1] + 0.11, (ticker, panel['title'], span, max(points)))
                count += 1
        self.assertGreaterEqual(count, 15)

    def test_each_series_is_drawn_against_the_fiscal_year_ends_it_reports(self):
        count = 0
        for ticker in TICKERS:
            cat = r3.build(ticker)
            record, panels = self.panels(ticker)
            rows = {c['ticker']: c for c in ec._peer_rows(cat.inputs)}
            names = {cat.inputs.peer_name(t): t for t in rows}
            me = rows[cat.inputs.ticker]['history']
            for panel in panels:
                peer = rows[names[panel['title']]]['history']
                for series, hist in ((panel['series'][1], peer), (panel['series'][0], me)):
                    reported = {datetime.date.fromisoformat(e).toordinal(): v for e, v in zip(hist['fiscal_year_end'], hist['operating_margin']) if v is not None}
                    self.assertTrue(series['xs'])
                    for x, v, name in zip(series['xs'], series['values'], series['x_names']):
                        if v is None:
                            continue         # the middle of a stretch with no figure: a break in the line (review 8, B3), not a year
                        self.assertIn(x, reported, (ticker, panel['title'], name))
                        self.assertAlmostEqual(float(v) / 100, float(reported[x]), places=6)
                        self.assertEqual(name, month_year(x))
                        count += 1
        self.assertGreater(count, 300)

    def test_two_fiscal_calendars_are_never_drawn_as_one_period(self):
        """The company's fiscal year ends months from its peer's, and its point is drawn months from the peer's, not over it."""
        shifted = 0
        for ticker in TICKERS:
            record, panels = self.panels(ticker)
            for panel in panels:
                me, peer = panel['series'][0], panel['series'][1]
                lo, hi = min(peer['xs']), max(peer['xs'])      # review 8, M2: strictly within the span the subtitle names
                self.assertTrue(all(lo <= x <= hi for x in me['xs']), (ticker, panel['title']))
                nearest = [min(abs(x - y) for y in peer['xs']) for x in me['xs']]
                shifted += sum(1 for d in nearest if d > 31)
        self.assertGreater(shifted, 20)     # the year ends differ by months in this set, and the points sit apart by as many
        record = cases_catalog('AAPL')['peer_margin_history']
        hp = next(p for p in record.args['panels'] if p['title'] == 'HP')
        self.assertEqual(max(hp['series'][0]['xs']), datetime.date(2025, 9, 27).toordinal())   # Apple's FY2026 (to September 2026) is not drawn over HP's 2025
        self.assertIn('differ', record.subtitle)

    def test_a_series_with_xs_needs_one_increasing_x_for_each_value(self):
        for bad in ({'xs': [3, 2, 1]}, {'xs': [1, 2]}, {'xs': None}):
            series = [{'name': 'a', 'values': [1.0, 2.0, 3.0], 'xs': [1, 2, 3]}, dict({'name': 'b', 'values': [1.0, 2.0, 3.0]}, **bad)]
            with self.assertRaises(rc.ChartError):
                rc.mini_line(['x', 'y'], series)

    def test_points_sit_at_their_own_x_whatever_their_position(self):
        chart = rc.mini_line(['one', 'two'], [{'name': 'a', 'values': [1.0, 2.0], 'xs': [0, 100], 'role': 'dark'},
                                              {'name': 'b', 'values': [1.5, 1.7], 'xs': [50, 100], 'role': 'muted'}], {'width': 240})
        polys = [[float(p.split(',')[0]) for p in poly.split()] for poly in re.findall(r'<polyline[^>]*points="([^"]*)"', str(chart))]
        self.assertEqual(len(polys), 2)
        wide = max(polys, key=lambda p: p[-1] - p[0])
        short = min(polys, key=lambda p: p[-1] - p[0])
        self.assertAlmostEqual(short[0], (wide[0] + wide[-1]) / 2, delta=0.11)      # x = 50 sits halfway between 0 and 100
        self.assertAlmostEqual(short[-1], wide[-1], delta=0.11)


# ---------------------------------------------------------------- M1
class TitlesAreNeverFinerThanTheirChart(unittest.TestCase):
    FIGURES = {'pct': re.compile(r'(\d+)\.(\d+)%'), '$': re.compile(r'\$(\d[\d,]*)\.(\d+)'), 'x': re.compile(r'(\d+)\.(\d+)x')}

    def test_no_claim_over_a_heat_grid_prints_more_decimals_than_the_grid(self):
        grids = count = 0
        for ticker, record in every_case_record():
            if record.primitive != 'heat_grid':
                continue
            grids += 1
            probe = rc.formatter(record.args['spec']['fmt'])(1234.5678)
            places = len(probe.split('.')[1].rstrip('%x )')) if '.' in probe else 0
            kind = 'pct' if probe.endswith('%') else ('$' if '$' in probe else 'x')
            for item in exhibits.candidate_claims(record):
                count += 1
                for whole, dec in self.FIGURES[kind].findall(item['text']):
                    self.assertLessEqual(len(dec), places, (ticker, record.key, item['text']))
        self.assertGreaterEqual(grids, 25)
        self.assertGreater(count, 800)

    def test_the_reviewers_example_prints_the_grid_cell(self):
        record = cases_catalog('GOOGL')['required_margin_steps']
        texts = [i['text'] for i in exhibits.candidate_claims(record)]
        self.assertFalse([t for t in texts if '43.05%' in t])
        self.assertTrue([t for t in texts if 'an operating margin of 43.0% in' in t])
        self.assertIn('43.0%', [c for row in record.data['rows'] for c in map(str, row)])     # the table prints what the grid prints

    def test_a_table_never_carries_a_finer_figure_than_its_grid(self):
        for ticker in TICKERS:
            record = cases_catalog(ticker)['required_margin_steps']
            for row in record.data['rows']:
                for cell in row[1:]:
                    self.assertNotRegex(str(cell), r'\d\.\d\d%', (ticker, cell))

    def test_a_figure_the_grid_does_not_hold_is_capped_at_the_grid_too(self):
        record = cases_catalog('WMT')['value_by_margin']
        slopes = [f for f in record.facts if f['metric'] == 'value per point of year-ten margin']
        self.assertTrue(slopes)
        self.assertTrue(all(f['places'] == 0 for f in slopes))


# ---------------------------------------------------------------- minors
class Minors(unittest.TestCase):
    def test_m1_the_capex_subtitle_names_every_column_of_its_table(self):
        for ticker in TICKERS:
            record = r3.build(ticker)['peer_capex']
            if not record.available:
                continue
            self.assertEqual(record.data['columns'][1:], ['Fourteen years earlier', 'Five years earlier', 'Latest fiscal year'])
            self.assertIn("five fiscal years before each company's latest and in the latest", record.subtitle)
            self.assertIn('fourteen years earlier', record.subtitle)

    def test_m2_an_amount_under_the_threshold_never_prints_at_the_thresholds_own_figure(self):
        data = r3.records('KO')
        amounts = [48e6, 94e6, 17e6, 8e6, 39e6]
        peers = data['peers']
        for company, amount in zip(peers['companies'], amounts):
            row = company['history']['rows'][-1]
            row['operating_lease_interest'] = amount
        record = r3.build('KO', peers=peers)['peer_economics']
        col = record.data['columns'].index('Operating lease interest ($B)')
        shown = {str(r[0]).strip('*'): str(r[col]).strip('*') for r in record.data['rows']}
        self.assertIn('three decimals', record.source)
        self.assertNotIn('more decimals', record.source)
        printed = [v for v in shown.values() if re.fullmatch(r'\d+\.\d+', v)]
        self.assertGreaterEqual(len(printed), 5, shown)
        for row, amount in zip(record.data['rows'], amounts):
            name, text = str(row[0]).strip('*'), str(row[col]).strip('*')
            if amount < 0.05e9:
                self.assertEqual(text, f'{amount / 1e9:.3f}', (name, text))
                self.assertNotEqual(text, '0.05')
            else:
                self.assertEqual(len(text.split('.')[1]), 1, (name, text))

    def test_m3_a_rise_between_two_years_over_a_line_that_swings_is_told_as_a_comparison(self):
        record = cases_catalog('KO')['revenue_profit_indexed']
        texts = [i['text'] for i in exhibits.candidate_claims(record)]
        self.assertFalse([t for t in texts if re.search(r'revenue (?:rose|grew)', t) and '2011' in t])
        self.assertIn("Coca-Cola's revenue was $47.9B in 2025, against $46.5B in 2011", texts)
        # Walmart's revenue climbs in step with its range, so it is still told as a rise.
        wmt = [i['text'] for i in exhibits.candidate_claims(cases_catalog('WMT')['revenue_profit_indexed'])]
        self.assertTrue([t for t in wmt if 'revenue rose' in t])


if __name__ == '__main__':
    unittest.main()
