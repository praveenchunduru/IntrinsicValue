"""Review render-3: every label clear of every other label, every mark and every reference line, at every width a
chart is drawn; and the chart findings that go with it. The geometry is read back from the markup (chart_geometry),
not from the chart's own records."""
import math
import unittest

from investmentideas import report_charts as rc

import chart_geometry as cg
import svg_marks as sm

W = rc.PHONE_WIDTH


def copies(chart):
    """The chart and its phone copy (when it can be drawn: else the page shows the table on a phone)."""
    out = [chart]
    try:
        out.append(chart.redraw(width=W))
    except rc.ChartError:
        pass
    return out


def said(chart):
    """Every word the chart shows: its labels and its key."""
    return ' '.join(t[1] for t in cg.elements(chart)[2])


class Geometry(unittest.TestCase):
    def clear(self, chart, name=''):
        for c in copies(chart):
            self.assertEqual(cg.chart_collisions(c), [], (name, c.width, cg.chart_collisions(c)[:4]))


class StackedTotals(Geometry):
    """R3-1: stacked bars keep room for their totals, and the plot never collapses."""
    ROWS = [{'label': 'Walmart', 'parts': [{'name': 'Cost of revenue', 'value': 75.1}, {'name': 'Selling, general and administrative', 'value': 20.7},
                                           {'name': 'Operating profit', 'value': 4.2}], 'total': '4.2% margin'},
            {'label': 'Walmart U.S.', 'parts': [{'name': 'Costs', 'value': 94.8}, {'name': 'Operating profit', 'value': 5.2}],
             'total': '5.2% margin; 68% of sales, 77% of profit'},
            {'label': 'Walmart International', 'parts': [{'name': 'Costs', 'value': 96.1}, {'name': 'Operating profit', 'value': 3.9}],
             'total': '3.9% margin; 18% of sales, 16% of profit'}]

    def test_the_cost_per_100_chart_on_a_phone(self):
        c = rc.stacked_bars(self.ROWS, {'fmt': '${:,.1f}', 'x_max': 100})
        for chart in copies(c):
            self.assertEqual(cg.chart_collisions(chart), [], chart.width)
            bars = [r for r in sm.marks(chart)['rect'] if r['tip']]
            longest = max(r['x'] + r['w'] for r in bars) - min(r['x'] for r in bars)
            self.assertGreaterEqual(longest, chart.width / 3.0 - 3, chart.width)       # the plot keeps a third of the canvas
            words = said(chart)
            for r in self.ROWS:
                for w in r['total'].replace(';', ' ').split():
                    self.assertIn(w.strip(','), words, (chart.width, r['total']))      # each total by its bar, wrapped, or in the key
        self.assertEqual(len(copies(c)), 2)

    def test_a_total_too_long_for_any_room_goes_to_the_key(self):
        total = '3.9% margin; 18% of sales, 16% of profit, 12% of capital employed, 9% of the growth'
        c = rc.stacked_bars([{'label': 'Walmart International', 'parts': [{'name': 'Costs', 'value': 96.1}, {'name': 'Operating profit', 'value': 3.9}],
                              'total': total}], {'fmt': '${:,.1f}', 'x_max': 100})
        self.clear(c)
        phone = c.redraw(width=W)
        self.assertIn('Walmart International, total: ' + total, phone.key)

    def test_no_room_for_the_bars_is_refused(self):
        with self.assertRaises(rc.ChartError):
            rc.stacked_bars([{'label': 'L' * 40, 'parts': [{'name': 'A', 'value': 1}]}], {'width': 60})


class ColumnValueLabels(Geometry):
    """R3-2: a column's value label is checked against the bars and the reference lines, not only other labels."""

    def test_grouped_columns_never_label_the_neighbouring_bar(self):
        for mode in ('auto', 'all'):
            c = rc.column_chart(['FY%d' % y for y in range(2012, 2027)], [{'name': 'Capex', 'values': [12.7 + 0.5 * i for i in range(15)]},
                                                                           {'name': 'Depreciation', 'values': [8.1 + 0.4 * i for i in range(15)]}],
                                {'fmt': 'usdB0', 'label_fmt': 'usdB1', 'labels': mode})
            self.clear(c, mode)
            if mode == 'all':
                for chart in copies(c):                    # every value asked for is on the chart or in its key
                    words = said(chart)
                    for v in [12.7 + 0.5 * i for i in range(15)] + [8.1 + 0.4 * i for i in range(15)]:
                        self.assertIn('$%.1fB' % v, words, chart.width)

    def test_forty_quarters(self):
        self.clear(rc.column_chart(['Q%d %d' % (q, 2016 + i) for i in range(10) for q in range(1, 5)],
                                   [{'name': 'Comp', 'values': [math.sin(i / 2.0) * 5 for i in range(40)], 'role': 'subject'}], {'fmt': '{:.1f}%'}))

    def test_a_value_label_never_crosses_a_reference_line(self):
        c = rc.column_chart(['FY2023', 'FY2024', 'FY2025', 'FY2026'], [{'name': 'Price paid', 'values': [44.72, 50.87, 61.0, 95.13], 'role': 'subject'}],
                            {'fmt': 'usd0', 'label_fmt': 'usd2', 'labels': 'all',
                             'refs': [{'value': 66, 'label': '15% return $66'}, {'value': 36, 'label': 'Our value $36'}, {'value': 132, 'label': 'Price $132', 'bold': True}]})
        self.clear(c)
        for chart in copies(c):
            self.assertIn('$61.00', said(chart))
        # A label too wide for its bar cannot move inside it: it goes to the key; one that fits goes inside, in white.
        wide = rc.column_chart(['A', 'B'], [{'name': 'V', 'values': [60, 90], 'role': 'subject'}],
                               {'fmt': '{:.0f}', 'labels': 'all', 'bar_max': 60, 'refs': [{'value': 64, 'label': 'Ref 64'}]})
        self.clear(wide)
        inside = [t for t in sm.marks(wide)['text'] if t['s'] == '60' and t['anchor'] == 'middle']
        self.assertEqual(len(inside), 1)
        self.assertEqual(inside[0]['fill'], '#fff')
        bar = [r for r in sm.marks(wide)['rect'] if r['tip'] and r['tip'].endswith(': 60')][0]
        self.assertTrue(bar['y'] < inside[0]['y'] < bar['y'] + bar['h'])

    def test_a_stacked_total_clears_the_bars_and_lines(self):
        self.clear(rc.column_chart(['A', 'B', 'C'], [{'name': 'Core', 'values': [5, 6, 7]}, {'name': 'Other', 'values': [-3, 2, -1]}],
                                   {'stacked': True, 'refs': [{'value': 6, 'label': 'Six'}]}))


class Ticks(Geometry):
    """R3-3: tick labels given or drawn are thinned and kept on the canvas at every width."""

    def test_explicit_line_ticks_thin_on_a_phone(self):
        xs = [3 + i for i in range(16)]
        c = rc.line_chart(['%d%%' % x for x in xs], [{'name': 'Value per share', 'values': [20 + 8 * i for i in range(16)], 'role': 'subject'}],
                          {'x_values': xs, 'x_ticks': [(x, '%d%%' % x) for x in xs], 'fmt': '${:.0f}'})
        self.clear(c)
        phone = c.redraw(width=W)
        ticks = [t['s'] for t in sm.marks(phone)['text'] if t['s'].endswith('%') and t['y'] > phone.height - 12]
        self.assertLess(len(ticks), 16)
        self.assertIn('18%', ticks)                                        # the last tick is kept

    def test_long_explicit_ticks_stay_on_the_canvas(self):
        self.clear(rc.line_chart(['a', 'b', 'c', 'd'], [{'name': 'S', 'values': [1, 2, 3, 4]}],
                                 {'x_values': [0, 1, 2, 3], 'x_ticks': [(0, 'Start of the long period'), (1, 'Second long label'), (2, 'Third long label'),
                                                                        (3, 'The end of all of it')]}))

    def test_scatter_and_dot_pair_ticks(self):
        self.clear(rc.scatter([{'label': 'A', 'x': 2000000, 'y': 1}, {'label': 'B', 'x': 10000000, 'y': 3}], {'x_fmt': '${:,.0f}'}))
        self.clear(rc.dot_pair_chart([{'label': 'Walmart', 'start': 0, 'end': 10000000}, {'label': 'Target', 'start': 2000000, 'end': 7000000}],
                                     {'fmt': '${:,.0f}'}))


class LineLabels(Geometry):
    """R3-4: labels inside a line chart clear the data lines, the forecast divider and reference lines."""

    def test_capex_and_depreciation_with_a_forecast(self):
        years = ['FY%d' % y for y in range(2012, 2037)]
        capex = [3 + 0.2 * i for i in range(15)] + [None] * 10
        da = [2.5 + 0.05 * i for i in range(15)] + [None] * 10
        base = [None] * 14 + [capex[14]] + [capex[14]] * 10
        implied = [None] * 24 + [da[14] * 1.2]
        c = rc.line_chart(years, [{'name': 'Capital expenditure', 'values': capex, 'role': 'subject'},
                                  {'name': 'Depreciation and amortization', 'values': da, 'role': 'context'},
                                  {'name': 'Base case', 'values': base, 'role': 'subject', 'dash': '5 4', 'label': False},
                                  {'name': 'Depreciation implied, FY2036', 'values': implied, 'role': 'context', 'end_text': 'Depreciation implied, FY2036: 3.4%'}],
                          {'fmt': '{:.0f}%', 'value_fmt': '{:.1f}%', 'forecast_from': 15, 'forecast_label': 'Base case'})
        self.clear(c)
        for chart in copies(c):
            self.assertIn('Depreciation and amortization', said(chart))

    def test_annotations_and_inline_labels_clear_lines_and_references(self):
        c = rc.line_chart(['FY%d' % y for y in range(2012, 2027)] + ['FY2036'],
                          [{'name': 'Actual', 'values': [5 - 0.05 * i for i in range(15)] + [None], 'role': 'subject'},
                           {'name': 'Base case', 'values': [None] * 14 + [4.3, 5.0], 'dash': '5 4'}],
                          {'fmt': 'pct0', 'value_fmt': 'pct1', 'refs': [{'value': 4.5, 'label': 'Median 4.5%'}], 'forecast_from': 15,
                           'annotations': [{'x': 7, 'y': 4.65, 'text': 'Peak margin before the pandemic', 'dot': True}]})
        self.clear(c)
        for chart in copies(c):
            self.assertIn('Peak margin before the pandemic', said(chart))

    def test_the_divider_sits_before_the_first_forecast_year_across_a_gap(self):
        c = rc.line_chart(['FY2024', 'FY2025', 'FY2026', 'FY2036'], [{'name': 'S', 'values': [1, 2, 3, 4]}], {'forecast_from': 3})
        m = sm.marks(c)
        div = [ln for ln in m['line'] if ln['dash'] == '3 3'][0]
        pts = sorted(p for pl in m['poly'] for p in pl['pts'])
        x26, x36 = pts[2][0], pts[3][0]
        self.assertLess(div['x1'] - x26, (x36 - x26) / 4.0)                  # half a year after FY2026, not at FY2031


class Refusal(unittest.TestCase):
    def test_a_collision_left_on_the_canvas_refuses_the_chart(self):
        cv = rc._Canvas(200, 100, 'probe')
        cv.rect(10, 10, 80, 40, rc.BLUE)
        cv.text(20, 30, 'On the bar', 12)
        with self.assertRaises(rc.ChartError):
            cv.finish([], [], 'probe')
        cv = rc._Canvas(200, 100, 'probe')
        cv.poly([(0, 50), (200, 50)], rc.BLUE)
        cv.text(20, 54, 'Struck through', 12)
        with self.assertRaises(rc.ChartError):
            cv.finish([], [], 'probe')
        cv = rc._Canvas(200, 100, 'probe')
        cv.rect(10, 10, 80, 40, rc.BLUE)
        cv.text(20, 30, 'Inside', 12, '#fff', inside=cv.obstacles[-1])      # drawn in its bar on purpose
        cv.finish([], [], 'probe')


class ChartMinors(unittest.TestCase):
    def test_label_once_keeps_each_rows_values(self):                       # R3-5
        rows = [{'label': 'Q%d' % q, 'parts': [{'name': 'Stores', 'value': 50 + q}, {'name': 'Online', 'value': 50 - q}]} for q in range(1, 5)]
        c = rc.stacked_bars(rows, {'fmt': '{:.0f}%', 'label_once': True})
        words = said(c)
        for q in range(1, 5):
            self.assertIn('%d%%' % (50 + q), words)
            self.assertIn('%d%%' % (50 - q), words)
        self.assertEqual(words.count('Stores'), 1)

    def test_a_total_in_the_parts_unit_must_be_their_sum(self):              # R3-5
        parts = [{'name': 'Cash flows', 'value': 118.6}, {'name': 'Terminal', 'value': 214.6}]
        rc.stacked_bars([{'label': 'Base', 'parts': parts, 'total': '$333B'}], {'fmt': '${:.0f}B'})           # 333.2: rounding
        with self.assertRaises(rc.ChartError):
            rc.stacked_bars([{'label': 'Base', 'parts': parts, 'total': '$350B'}], {'fmt': '${:.0f}B'})
        rc.stacked_bars([{'label': 'Base', 'parts': parts, 'total': '5.2% margin'}], {'fmt': '${:.0f}B'})     # not a figure in the parts' unit

    def test_point_values_carry_the_decimals_the_axis_needed(self):          # R3-6
        pts = [{'label': 'Company number %d' % i, 'x': 1 + i / 100.0, 'y': 10} for i in range(20)]
        c = rc.scatter(pts, {})
        self.assertEqual(len(set(r[1] for r in c.rows)), 20)
        self.assertIn('1.05', [r[1] for r in c.rows])
        mini = rc.mini_line(['a', 'b'], [{'name': 'S', 'values': [0.2, 0.7]}], {'grid': [0, 0.5, 1.0], 'fmt': '{:.0f}'})
        self.assertIn('S 0.7', [t['s'] for t in sm.marks(mini)['text']])            # the gridlines print 0.5, so the end label is 0.7

    def test_more_lines_than_colors(self):                                   # R3-12
        series = [{'name': 'S%d' % i, 'values': [i, i + 1, i + 2]} for i in range(6)]
        c = rc.line_chart(['a', 'b', 'c'], series)
        strokes = [p['stroke'] for p in sm.marks(c)['poly']]
        self.assertEqual(strokes.count(rc.BLUE), 1)                         # one subject blue, the rest context grey
        with self.assertRaises(rc.ChartError):
            rc.line_chart(['a', 'b', 'c'], series, {'legend': True})

    def test_x_limits_that_cut_data_are_widened(self):                      # R3-13
        c = rc.line_chart(['2010', '2011', '2012', '2013'], [{'name': 'S', 'values': [1, 2, 3, 4]}], {'x_values': [0, 1, 2, 3], 'x_min': 1, 'x_max': 2})
        self.assertEqual(len(c.notes), 2)
        m = sm.marks(c)
        xs = [p[0] for pl in m['poly'] for p in pl['pts']]
        self.assertTrue(all(0 <= x <= c.width for x in xs))

    def test_percent_stack_axis_ends_at_100(self):                          # R3-17
        c = rc.column_chart(['A', 'B'], [{'name': 'X', 'values': [30, 60]}, {'name': 'Y', 'values': [70, 40]}], {'percent': True, 'fmt': '{:.0f}%'})
        texts = [t['s'] for t in sm.marks(c)['text']]
        self.assertIn('100%', texts)
        self.assertNotIn('120%', texts)
        self.assertEqual(texts.count('100%'), 1)                            # the axis, not a total on every column

    def test_a_mixed_stack_marks_its_net_level(self):                       # R3-17
        c = rc.column_chart(['A'], [{'name': 'Core', 'values': [12]}, {'name': 'Other', 'values': [-6]}], {'stacked': True})
        m = sm.marks(c)
        ticks = [ln for ln in m['line'] if ln['stroke'] == rc.INK]
        self.assertEqual(len(ticks), 1)
        a, b, _ = sm.axis(sm.y_ticks(m))
        self.assertAlmostEqual(ticks[0]['y1'], a + b * 6, delta=0.6)

    def test_a_broken_word_shares_its_line_with_the_value(self):            # R3-17
        word = 'A' * 30                                                     # three pieces at 120 units, the last four letters
        lines = rc.wrap_hard(word + ' 4.2%', 120, 12)
        self.assertTrue(lines[-1].endswith(' 4.2%'), lines)
        self.assertNotEqual(lines[-1], '4.2%')
        self.assertTrue(all(rc.text_width(ln, 12) <= 120 for ln in lines))

    def test_scatter_axis_need_not_start_at_zero(self):                     # R3-17
        pts = [{'label': 'A', 'x': 1, 'y': 55}, {'label': 'B', 'x': 2, 'y': 60}]
        self.assertEqual(sm.y_ticks(sm.marks(rc.scatter(pts, {})))[0][1], 0)
        self.assertGreater(sm.y_ticks(sm.marks(rc.scatter(pts, {'y_include_zero': False})))[0][1], 0)


if __name__ == '__main__':
    unittest.main()
