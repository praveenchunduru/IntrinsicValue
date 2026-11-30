"""The findings of the eighth exhibit review (prereview-exhibits-gemini.md), each held as a rule that fails on 9f311a0.

B1 a cell of a grid is never blank, and a legend defines only symbols the exhibit prints; B2 a chart's subtitle, source and
title facts speak of what it draws; B3 a line is broken where a year has no figure; M1 a title is never finer than the labels
of a chart (every primitive) nor on another scale; M2 a peer panel's grey line lies inside the span its subtitle names; M3 a
source names only the changes of basis between the exhibit's years, and no text points to a table that is not printed; M4 a
signpost year is one from which every pair of paths stays apart on one side; m1 a title in dollars over an index chart has
its dollars on the page, and a collapsed grid's subtitle names one variable. Fixtures: fixtures/exhibits/<TICKER>.json.
"""
import copy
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


def label_text(html):
    """The text a chart draws as its own labels: every <text> node but the muted ones (axis ticks and category names), and no tooltip."""
    return ' '.join(t for attrs, t in re.findall(r'<text\b([^>]*)>([^<]*)</text>', str(html)) if 'fill="#6b6c6c"' not in attrs)


def page_text(html):
    """Everything drawn or written in a chart, tooltips included."""
    return ' '.join(re.findall(r'>([^<>]+)<', str(html)))


def printed_text(record):
    """Every word a reader sees in the exhibit itself (not its title, subtitle or source): the cells of a table, the markup of a
    grid or chart (its drawn text and its tooltips), as one string."""
    if record.primitive == 'table':
        return ' '.join(str(c) for row in [record.args['head']] + list(record.args['rows']) for c in row)
    return re.sub(r'<[^>]+>', ' ', str(record.render()))


# ---------------------------------------------------------------- B1
class AGridCellIsNeverBlank(unittest.TestCase):
    def test_a_cell_with_no_figure_prints_the_words_it_is_given(self):
        grid = str(rc.heat_grid(['a', 'b'], ['x', 'y'], [[1.0, None], [None, 4.0]], {'fmt': '{:.0f}', 'cell_text': [[None, 'n.r. ($309 at 95%)'], ['n.a.', None]]}))
        self.assertIn('<td class="r">n.r. ($309 at 95%)</td>', grid)
        self.assertIn('<td class="r">n.a.</td>', grid)
        self.assertNotIn('<td class="r"></td>', grid)
        self.assertEqual(rc.heat_grid(['a'], ['x', 'y'], [[1.0, None]], {'cell_text': [[None, 'n.m.']]}).rows, [['a', '1', 'n.m.']])

    def test_text_for_a_cell_with_a_figure_or_of_the_wrong_shape_is_refused(self):
        with self.assertRaises(rc.ChartError):
            rc.heat_grid(['a'], ['x', 'y'], [[1.0, 2.0]], {'cell_text': [[None, 'n.a.']]})
        with self.assertRaises(rc.ChartError):
            rc.heat_grid(['a'], ['x', 'y'], [[1.0, None]], {'cell_text': [['n.a.']]})
        with self.assertRaises(rc.ChartError):
            rc.heat_grid(['a'], ['x', 'y'], [[1.0, None]], {'cell_text': [[None, 7]]})

    def test_no_grid_of_the_catalog_has_a_blank_cell(self):
        grids = 0
        for ticker, record in every_case_record():
            if record.primitive != 'heat_grid':
                continue
            grids += 1
            html = str(record.render())
            self.assertNotIn('<td class="r"></td>', html, (ticker, record.key))
            empty = [(i, j) for i, row in enumerate(record.args['values']) for j, v in enumerate(row) if v is None]
            words = (record.args['spec'] or {}).get('cell_text')
            for i, j in empty:
                self.assertTrue(words and words[i][j], (ticker, record.key, i, j))
                self.assertIn(words[i][j], html)
        self.assertGreaterEqual(grids, 25)

    def test_the_figure_a_title_gives_for_an_unreached_price_is_in_the_cell(self):
        """AAPL's reported blank cell: the title's "$309 at a 95% operating margin" is printed in the grid."""
        count = 0
        for ticker in TICKERS:
            record = cases_catalog(ticker)['required_margin_steps']
            html = re.sub(r'<[^>]+>', ' ', str(record.render()))
            for fact in record.facts:
                if fact['metric'] != 'value per share at the highest margin tried':
                    continue
                shown = exhibits.figure('usd_per_share', fact['value'], 0)
                self.assertIn(shown, html, (ticker, shown))
                self.assertIn('n.r.', html)
                count += 1
        self.assertGreater(count, 0)

    def test_the_wording_of_the_note_and_the_cell_agree(self):
        for ticker in TICKERS:
            for key in ('required_margin_steps', 'required_margin_level'):
                record = cases_catalog(ticker)[key]
                if 'n.r.' in record.subtitle:
                    self.assertNotIn('data table', record.subtitle)
                    self.assertIn('the cell gives the value', record.subtitle)
                    self.assertIn('n.r.', printed_text(record))

    def test_no_text_points_to_a_data_table_that_is_not_printed(self):
        """A chart's data table is for screen readers (and a phone, when a chart cannot be drawn), never printed; only a table
        exhibit is a table, and a grid is its own table."""
        count = 0
        for ticker, record in every_case_record():
            for text in (record.subtitle, record.source):
                if record.primitive != 'table':
                    self.assertNotRegex(text or '', r'(?i)\b(data )?tables?\b', (ticker, record.key))      # a grid is its own table and needs no pointer to one
                count += 1
        self.assertGreater(count, 400)

    def test_a_legend_defines_only_the_symbols_the_exhibit_prints(self):
        """"n.r.: ..." in a subtitle or source needs an "n.r." in the exhibit; "n.m." likewise."""
        defined = 0
        for ticker, record in every_case_record():
            symbols = set(re.findall(r'\b(n\.[a-z]\.):', (record.subtitle or '') + ' ' + (record.source or '')))
            if not symbols:
                continue
            text = printed_text(record)
            for symbol in symbols:
                defined += 1
                self.assertIn(symbol, text, (ticker, record.key, symbol))
        self.assertGreater(defined, 4)

    def test_the_price_requirements_source_defines_n_r_and_n_m_only_where_a_row_prints_them(self):
        record = cases_catalog('WMT')['price_requirements']
        for symbol in ('n.r.', 'n.m.'):
            self.assertEqual(symbol in record.source, any(symbol in str(c) for row in record.args['rows'] for c in row), symbol)


# ---------------------------------------------------------------- B2
class ASegmentChartSpeaksOfWhatItDraws(unittest.TestCase):
    def test_the_revenue_chart_is_titled_sourced_and_factual_about_revenue_only(self):
        for ticker in TICKERS:
            record = r3.build(ticker)['segment_history']
            drawn = [s['name'] for s in record.args['series']]
            self.assertTrue(drawn)
            self.assertTrue(record.subtitle.startswith('Revenue by segment'), record.subtitle)
            for text in [record.subtitle, record.source, record.name] + [i['text'] for i in exhibits.candidate_claims(record)]:
                self.assertNotRegex(text, r'(?i)operating (profit|income)', (ticker, text))
            self.assertTrue(all(f['noun'] == 'revenue' for f in record.facts if f.get('noun')), ticker)
            self.assertTrue(all('operating' not in str(r[0]) for r in record.data['rows']))

    def test_a_title_fact_names_only_a_line_the_bars_draw(self):
        """cost_per_100: research and development or selling and administrative cost per $100 is a fact only where the bars draw it."""
        checked = 0
        for ticker in TICKERS:
            record = r3.build(ticker)['cost_per_100']
            drawn = {p['name'].lower() for row in record.args['rows'] for p in row['parts']}
            for f in record.facts:
                m = re.match(r'(.+?) (per \$100 of revenue|as a share of revenue)$', f['metric'])
                if m and f['entity'] == record.args['rows'][0]['label']:
                    checked += 1
                    self.assertIn(m.group(1), drawn | {'operating profit'}, (ticker, f['metric']))
        self.assertGreater(checked, 10)

    def test_the_words_of_a_charts_subtitle_are_in_what_it_draws(self):
        """For every chart: a measure the subtitle names ("revenue", "operating profit") is the name of a series, a bar, a label or a
        note the chart prints."""
        checked = 0
        for ticker, record in every_case_record():
            if record.primitive in ('table', 'heat_grid'):
                continue
            drawn = page_text(record.render()).lower() + ' ' + ' '.join(str(c).lower() for c in record.args.get('categories') or [])
            for word, forms in (('operating profit', ('operating profit', 'operating income')), ('revenue', ('revenue', 'sales'))):
                if re.match(r'%s\b' % word, (record.subtitle or '').lower()):         # a subtitle that opens by naming what is drawn
                    checked += 1
                    self.assertTrue(any(f in drawn for f in forms), (ticker, record.key, word))
        self.assertGreater(checked, 10)


# ---------------------------------------------------------------- B3
GAP = getattr(ec, "GAP_DAYS", 450)


class ALineIsBrokenWhereAYearHasNoFigure(unittest.TestCase):
    def runs(self, series):
        """The runs of consecutive figures in a drawn series (a None ends one)."""
        out, run = [], []
        for x, v in zip(series['xs'], series['values']):
            if v is None:
                out.append(run)
                run = []
            else:
                run.append(x)
        return out + [run]

    def test_no_drawn_series_joins_two_years_further_apart_than_a_year(self):
        series_count = 0
        for ticker in TICKERS:
            for panel in r3.build(ticker)['peer_margin_history'].args['panels']:
                for series in panel['series']:
                    series_count += 1
                    for run in self.runs(series):
                        self.assertTrue(run, (ticker, panel['title']))
                        self.assertTrue(all(b - a <= GAP for a, b in zip(run, run[1:])), (ticker, panel['title'], series['name']))
        self.assertGreaterEqual(series_count, 30)

    def test_walmarts_target_panel_is_drawn_in_two_pieces_and_the_source_says_why(self):
        record = r3.build('WMT')['peer_margin_history']
        panel = next(p for p in record.args['panels'] if p['title'] == 'Target')
        target = panel['series'][1]
        pieces = self.runs(target)
        self.assertEqual(len(pieces), 2)
        self.assertEqual((datetime.date.fromordinal(pieces[0][-1]).isoformat(), datetime.date.fromordinal(pieces[1][0]).isoformat()), ('2013-02-02', '2017-01-28'))
        mini = str(rc.mini_line(panel['x_labels'], panel['series'], panel['spec']))
        self.assertEqual(len(re.findall(r'<polyline', mini)), 3)       # the company's line, and the peer's two pieces
        self.assertIn('Target: no operating margin for the fiscal years between those ending February 2013 and January 2017', record.source)
        self.assertIn('line breaks', record.subtitle)

    def test_a_missing_year_planted_in_a_peer_breaks_its_line_and_is_named(self):
        data = r3.records('KO')
        peers = copy.deepcopy(data['peers'])
        victim = next(c for c in peers['companies'] if c['ticker'] != 'KO' and c['history']['operating_margin'][8] is not None)
        victim['history']['operating_margin'][8] = None
        record = r3.build('KO', peers=peers)['peer_margin_history']
        panel = next(p for p in record.args['panels'] if p['title'] != 'Coca-Cola' and None in p['series'][1]['values'])
        self.assertEqual(len(self.runs(panel['series'][1])), 2)
        self.assertIn(f'{panel["title"]}: no operating margin for the fiscal years between those ending', record.source)
        rc.mini_line(panel['x_labels'], panel['series'], panel['spec'])

    def test_a_series_that_breaks_keeps_its_label_over_its_last_point(self):
        series = [{'name': 'a', 'values': [1.0, None, 3.0], 'xs': [0, 500, 1000], 'role': 'dark'}]
        chart = str(rc.mini_line(['one', 'two'], series))
        self.assertEqual(len(re.findall(r'<circle', chart)) >= 1, True)
        self.assertNotIn('<polyline', chart)           # two lone points, each a dot, and no line between them


# ---------------------------------------------------------------- M2
class APeerPanelsGreyLineStaysInsideThePeersSpan(unittest.TestCase):
    def test_every_company_point_lies_between_the_peers_first_and_last_year_end(self):
        outside = panels = 0
        for ticker in TICKERS:
            for panel in r3.build(ticker)['peer_margin_history'].args['panels']:
                me, peer = panel['series'][0], panel['series'][1]
                lo, hi = min(peer['xs']), max(peer['xs'])
                panels += 1
                outside += sum(1 for x, v in zip(me['xs'], me['values']) if v is not None and not lo <= x <= hi)
                self.assertEqual(panel['x_labels'], [exhibits_month_year(lo), exhibits_month_year(hi)])
        self.assertEqual(outside, 0)
        self.assertGreaterEqual(panels, 15)

    def test_the_subtitle_states_the_rule_the_panels_follow(self):
        record = r3.build('MSFT')['peer_margin_history']
        self.assertIn("the grey line is Microsoft's fiscal years ending within the span the peer reports", record.subtitle)
        alphabet = next(p for p in record.args['panels'] if p['title'] == 'Alphabet')
        self.assertEqual(alphabet['x_labels'][1], 'December 2025')          # Microsoft's June 2026 year end is not drawn in Alphabet's panel
        self.assertLessEqual(max(alphabet['series'][0]['xs']), max(alphabet['series'][1]['xs']))


def exhibits_month_year(day):
    d = datetime.date.fromordinal(day)
    return f'{exhibits.MONTHS[d.month - 1]} {d.year}'


# ---------------------------------------------------------------- M3
class ASourceNamesOnlyBreaksBetweenTheYearsItShows(unittest.TestCase):
    PAIR = re.compile(r'(?:FY)?(\d{4}) and (?:FY)?(\d{4})')

    def test_every_change_of_basis_a_segment_source_names_lies_between_the_exhibits_years(self):
        named = 0
        for ticker in TICKERS:
            cat = r3.build(ticker)
            for key in ('segment_margins', 'segment_history'):
                record = cat[key]
                years = [int(re.search(r'\d{4}', str(x)).group()) for x in record.args['x_labels']]
                for a, c in self.PAIR.findall(record.source):
                    named += 1
                    self.assertTrue(years[0] <= int(a) and int(c) <= years[-1], (ticker, key, a, c, years[0], years[-1]))
        self.assertGreater(named, 10)

    def test_a_break_before_the_first_year_or_after_the_last_is_not_named(self):
        seg = {'breaks': [{'between': [2010, 2011], 'line': 'revenue', 'kind': 'restatement'}, {'between': [2012, 2013], 'line': 'revenue', 'kind': 'restatement'},
                          {'between': [2014, 2015], 'line': 'operating_income', 'kind': 'reorganization'}, {'between': [2025, 2026], 'line': 'revenue', 'kind': 'restatement'},
                          {'between': [2013, 2014], 'line': 'cost', 'kind': 'restatement'}]}
        self.assertEqual(ec._breaks_within(seg, list(range(2011, 2026))), [(2012, 2013), (2014, 2015)])

    def test_no_subtitle_speaks_of_gaps_where_no_change_of_basis_is_in_the_years(self):
        for ticker in TICKERS:
            record = r3.build(ticker)['segment_margins']
            self.assertEqual('gaps mark changes of basis' in record.subtitle, 'between' in record.source and 'changed the basis' in record.source, ticker)

    def test_left_out_segments_are_pointed_to_the_workbook_not_to_a_table(self):
        record = r3.build('GOOGL')['segment_margins']
        self.assertIn('left out of the chart', record.source)
        self.assertNotIn('data table', record.source)
        self.assertIn("Historicals sheet", record.source)


# ---------------------------------------------------------------- M4
class ASignpostYearIsOneFromWhichEveryPairStaysApart(unittest.TestCase):
    def test_the_rule_on_planted_paths(self):
        series = {1: [0.10, 0.20, 0.50], 2: [0.12, 0.20, 0.50], 3: [0.20, 0.12, 0.50], 4: [0.30, 0.10, 0.50], 5: [0.40, 0.08, 0.50]}
        # paths 0 and 1 cross between years 2 and 3; path 2 is far above both in every year
        self.assertFalse(ec._apart_from(series, 1, 5))
        self.assertFalse(ec._apart_from(series, 2, 5))
        self.assertTrue(ec._apart_from(series, 3, 5))
        self.assertFalse(ec._apart_from({1: [0.1, 0.5], 2: [0.1, 0.5], 3: [0.1, 0.103]}, 1, 3))   # the pair closes within the range of error: no year from which it stays apart

    def paths(self, cat):
        inp, ctx = cat.inputs, cat.context
        n = inp.horizon
        base = ec._base_margins(inp)
        paths = ec._price_paths(inp, ctx)
        series = {t: [float(inp.cf(sc, t, 'ebit_margin')) for sc in ec.SCENARIOS] + [float(base[t - 1] + d * ((t - 1) / float(max(n - 1, 1)))) for _, _, d in paths]
                  for t in range(1, n + 1)}
        return n, series

    def test_in_every_printed_year_every_pair_keeps_its_order_and_its_gap_to_the_last_forecast_year(self):
        printed = 0
        for ticker in TICKERS:
            cat = cases_catalog(ticker)
            if 'signposts' not in cat.by_key or not cat.by_key['signposts'].available:
                continue
            record = cat['signposts']
            n, series = self.paths(cat)
            years = [t for t in range(1, n + 1) if f'Operating margin, {cat.inputs.forecast_fy(t)}' in [str(r[0]) for r in record.args['rows']]]
            self.assertTrue(years, ticker)
            for t in years:
                printed += 1
                first = series[t]
                for i, a in enumerate(first):
                    for j in range(i + 1, len(first)):
                        for u in range(t, n + 1):
                            self.assertEqual(series[u][i] < series[u][j], a < first[j], (ticker, t, u, i, j))
                            self.assertGreaterEqual(abs(series[u][i] - series[u][j]), ec.NOISE_BAND, (ticker, t, u, i, j))
        self.assertGreater(printed, 8)

    def test_the_subtitle_says_from_which_year_the_paths_stay_apart(self):
        record = cases_catalog('MSFT')['signposts']
        self.assertIn('the years shown are those from which every path', record.subtitle)
        self.assertIn('on the same side of every other to the last forecast year', record.subtitle)


# ---------------------------------------------------------------- M1
LABEL = re.compile(r'(?<![\w.])\(?(\$?)(\d[\d,]*)(?:\.(\d+))?(%|x|B|T)?(?![\w])')


def half_up(value, places):
    return float(exhibits.round_half(value, places))


def tokens(text):
    """[(kind, value, decimals)] of the labelled figures in a text: '%', '$' (per share or billions), '$B', '$T', 'x'."""
    out = []
    for m in LABEL.finditer(text):
        dollar, number, frac, suffix = m.group(1), m.group(2).replace(',', ''), m.group(3) or '', m.group(4) or ''
        if not dollar and not suffix:
            continue
        kind = ('$' + suffix) if dollar else suffix
        out.append((kind, float(number + ('.' + frac if frac else '')), len(frac)))
    return out


class ATitleIsNeverFinerThanTheLabelsOfItsChart(unittest.TestCase):
    def finer(self, claim_text, chart_text):
        bad = []
        chart = tokens(chart_text)
        for kind, value, dec in tokens(claim_text):
            for k2, v2, d2 in chart:
                if k2 == kind and d2 < dec and abs(half_up(value, d2) - v2) < 1e-9 * max(1, v2):
                    bad.append((claim_text, kind, value, v2))
        return bad

    def test_no_claim_over_any_chart_prints_more_decimals_than_a_label_of_the_chart(self):
        charts = claims = 0
        for ticker, record in every_case_record():
            if record.primitive in ('table', 'heat_grid') or not record.facts:
                continue
            charts += 1
            drawn = label_text(record.render())
            for item in exhibits.candidate_claims(record):
                claims += 1
                self.assertEqual(self.finer(item['text'], drawn), [], (ticker, record.key))
        self.assertGreater(charts, 60)
        self.assertGreater(claims, 800)

    def test_the_reported_titles(self):
        shares = [i['text'] for i in exhibits.candidate_claims(cases_catalog('WMT')['segment_shares'])]
        self.assertIn('In FY2026, Walmart U.S. accounted for 68% of segment sales', shares)
        self.assertFalse([t for t in shares if '68.4%' in t])
        uses = [i['text'] for i in exhibits.candidate_claims(cases_catalog('WMT')['cash_uses'])]
        self.assertFalse([t for t in uses if re.search(r'\$\d+\.\d+B', t)], uses)       # whole billions, as the bars print them

    def test_the_total_a_cash_uses_title_leads_with_is_drawn(self):
        for ticker in TICKERS:
            record = cases_catalog(ticker)['cash_uses']
            total = next(f for f in record.facts if f['metric'] == 'operating cash flow, cumulative')
            shown = exhibits.figure('usdB', total['value'], total['places'])
            self.assertIn(shown, label_text(record.render()), (ticker, shown))
            self.assertEqual(record.args['rows'][0]['label'], 'Operating cash flow')

    def test_a_dollar_figure_over_bars_in_billions_is_told_in_billions(self):
        for ticker in TICKERS:
            record = cases_catalog(ticker)['ev_by_period']
            texts = [i['text'] for i in exhibits.candidate_claims(record)]
            self.assertFalse([t for t in texts if re.search(r'\$\d[\d.,]*T\b', t)], (ticker, texts))
            self.assertTrue([t for t in texts if re.search(r'\$\d{1,3}(,\d{3})*B\b', t)])

    def test_the_labelled_figure_is_capped_for_each_primitive(self):
        """The figure a bar, a waterfall step, a dot pair or a line end prints is told no finer than it prints."""
        def one(primitive, args, value, unit, kind='level'):
            fact = exhibits.level('x', value, unit, 'now', 'Co', 'now', subject='Co', when='in 2026', tense='present', noun='thing')
            return exhibits.Exhibit('t', 't', primitive=primitive, args=args, data={'columns': [], 'rows': []}, facts=[fact], subtitle='s', source='s').facts[0]
        col = one('column_chart', {'categories': ['a'], 'series': [{'name': 's', 'values': [exhibits.scaled(exhibits.lift(0.6841), 100)]}], 'spec': {'fmt': 'pct0', 'labels': 'all'}},
                  exhibits.lift(0.6841), 'pct')
        self.assertEqual(col['places'], 0)
        wf = one('waterfall', {'items': [{'label': 'a', 'value': 4.0209}], 'spec': {'fmt': 'usdB1_signed'}}, exhibits.lift(4.0209e9), 'usd')
        self.assertEqual((wf['places'], wf.get('figure_unit')), (1, 'usdB'))
        dp = one('dot_pair_chart', {'rows': [{'label': 'a', 'start': 5.27, 'end': 12.34}], 'spec': {'fmt': 'pct0', 'value_fmt': 'pct1'}}, exhibits.lift(0.1234), 'pct')
        self.assertEqual(dp['places'], 1)
        hb = one('hbar_chart', {'rows': [{'label': 'a', 'value': 49.3, 'text': '49% ($216B)'}], 'spec': {'fmt': 'pct0'}}, exhibits.lift(215.7e9), 'usd')
        self.assertEqual((hb['places'], hb['figure_unit']), (0, 'usdB'))
        sb = one('stacked_bars', {'rows': [{'label': 'a', 'parts': [{'name': 'p', 'value': 2706.3}], 'total': '$2,706B'}], 'spec': {'fmt': '${:,.0f}B'}}, exhibits.lift(2.7063e12), 'usd')
        self.assertEqual((sb['places'], sb['figure_unit']), (0, 'usdB'))
        # a figure no label shows is left at its table's decimals
        other = one('column_chart', {'categories': ['a'], 'series': [{'name': 's', 'values': [exhibits.scaled(exhibits.lift(0.5), 100)]}], 'spec': {'fmt': 'pct0', 'labels': 'all'}},
                    exhibits.lift(0.1234), 'pct')
        self.assertNotIn('places', other)


# ---------------------------------------------------------------- m1
class MinorsOfReview8(unittest.TestCase):
    def test_a_title_in_dollars_over_the_index_chart_has_its_dollars_on_the_page(self):
        checked = 0
        for ticker in TICKERS:
            record = cases_catalog(ticker)['revenue_profit_indexed']
            page = record.subtitle + ' ' + label_text(record.render())
            for f in record.facts:
                if f['kind'] == 'change' and f['unit'] == 'usd':
                    # the two ends of a line a title tells in dollars: the first year in the subtitle, the last on the end label
                    for end in (f['start'], f['end']):
                        checked += 1
                        self.assertIn(exhibits.figure('usdB', end, 1), page, (ticker, f['id']))
        self.assertGreater(checked, 5)

    def test_a_collapsed_grid_names_one_variable_in_its_subtitle(self):
        collapsed = 0
        for ticker in TICKERS:
            record = cases_catalog(ticker)['wacc_growth_grid']
            if len(record.args['col_labels']) == 1:
                collapsed += 1
                self.assertNotRegex(record.subtitle, r'\(the whole path moved\) and terminal growth')
                self.assertRegex(record.subtitle, r'terminal growth')
                self.assertIn('does not move', record.subtitle)
            else:
                self.assertIn('and terminal growth', record.subtitle)
        self.assertGreaterEqual(collapsed, 1)


if __name__ == '__main__':
    unittest.main()
