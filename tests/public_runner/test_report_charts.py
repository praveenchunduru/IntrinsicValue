"""report_charts: number formats, accessible SVG, and labels that never collide or leave the canvas."""
import math
import random
import unittest
import xml.etree.ElementTree as ET

from investmentideas import report_charts as rc

from report_golden import collisions, svg_text_boxes

SVG = '{http://www.w3.org/2000/svg}'
LONG = 'A label long enough to need wrapping in most columns of a chart'


def years(n, start=2012):
    return ['FY%d' % (start + i) for i in range(n)]


class FormatTests(unittest.TestCase):
    def test_presets_and_format_strings(self):
        self.assertEqual(rc.formatter('pct1')(4.25), '4.3%')                  # halves round away from zero, as in Excel
        self.assertEqual(rc.formatter('usdB1')(1234.56), '$1,234.6B')
        self.assertEqual(rc.formatter('${:,.0f}')(2140), '$2,140')
        self.assertEqual(rc.formatter('x0')(37.4), '37x')

    def test_signs(self):
        bp = rc.formatter('bp_signed')
        self.assertEqual((bp(48), bp(-17)), ('+48 bp', '(17 bp)'))
        usd = rc.formatter({'fmt': '${:,.1f}B', 'sign': 'neg_parens'})
        self.assertEqual((usd(333.49), usd(-6.6)), ('$333.5B', '($6.6B)'))
        plus = rc.formatter({'fmt': '{:.0f}', 'sign': 'plus'})
        self.assertEqual((plus(40), plus(-80), plus(0)), ('+40', '-80', '0'))

    def test_halves_round_away_from_zero_like_excel(self):
        F = rc.formatter
        self.assertEqual([F()(v) for v in (0.5, 1.5, 2.5, -2.5, 3.5)], ['1', '2', '3', '-3', '4'])
        self.assertEqual(F('pct0')(12.5), '13%')
        self.assertEqual(F('{:.2f}')(0.125), '0.13')
        self.assertEqual(F('{:.2f}')(2.675), '2.68')                           # the decimal 2.675, not its binary neighbour
        self.assertEqual(F('{:.0%}')(0.125), '13%')
        self.assertEqual(F('{:.1e}')(0.00025), '2.5e-04')
        self.assertEqual(F('{:.1e}')(9.95), '1.0e+01')
        self.assertEqual(F('{:.2g}')(0.00125), '0.0013')
        self.assertEqual(F('usdB1')(1234.45), '$1,234.5B')
        self.assertEqual(F('bp_signed')(-2.5), '(3 bp)')
        self.assertEqual(F('bp_signed')(2.5), '+3 bp')
        self.assertEqual(F({'fmt': '{:.0f}', 'sign': 'plus'})(-0.5), '-1')
        self.assertEqual(F('pts1_signed')(0.05), '+0.1 pts')
        self.assertEqual(F('{:,}')(2.5), '2.5')                                # a format that does not round is left alone
        self.assertEqual(F('{:.1f}%')(-0.04), '0.0%')                          # still no negative zero
        # tick labels go through the same formatter, so an axis rounds the same way
        self.assertEqual(rc.tick_formatter('{:.1f}', [0, 0.25, 0.5], 0.25)(0.25), '0.25')

    def test_value_labels_that_would_all_read_zero_gain_decimals(self):
        c = rc.column_chart(['A', 'B'], [{'name': 'V', 'values': [0.0001, 0.0003]}])
        labels = [t for t in (b[4] for b in c.boxes) if t not in ('A', 'B')]
        self.assertIn('0.0001', labels)
        self.assertIn('0.0003', labels)
        self.assertEqual([r[1] for r in c.rows], ['0.0001', '0.0003'])
        h = rc.hbar_chart([{'label': 'A', 'value': 0.002}, {'label': 'B', 'value': 0.004}])
        self.assertEqual([r[1] for r in h.rows], ['0.002', '0.004'])
        # a format that shows some value is the caller's choice and is kept
        k = rc.column_chart(['A', 'B'], [{'name': 'V', 'values': [0.4, 1.6]}])
        self.assertEqual([r[1] for r in k.rows], ['0', '2'])

    def test_no_negative_zero(self):
        self.assertEqual(rc.formatter('{:+.1f} pts')(-0.04), '0.0 pts')      # zero carries no sign, + or -
        self.assertEqual(rc.formatter('{:.1f}%')(-0.01), '0.0%')

    def test_trim_only_whole_numbers(self):
        f = rc.formatter('pct1_trim')
        self.assertEqual((f(4.0), f(4.5), f(3.0000001)), ('4%', '4.5%', '3.0%'))

    def test_callable_passes_through(self):
        f = lambda v: 'v%d' % v
        self.assertIs(rc.formatter(f), f)

    def test_nice_scale_covers_the_data(self):
        for lo, hi in ((0, 7.3), (-13, 89), (0.001, 0.004), (120, 165), (-5, -1)):
            a, b, step = rc.nice_scale(lo, hi)
            self.assertLessEqual(a, min(lo, 0))
            self.assertGreaterEqual(b, max(hi, 0))
            self.assertLessEqual((b - a) / step, 12)


class TextTests(unittest.TestCase):
    def test_width_grows_with_text_and_weight(self):
        self.assertLess(rc.text_width('Walmart', 12), rc.text_width('Walmart U.S.', 12))
        self.assertLess(rc.text_width('Walmart', 12), rc.text_width('Walmart', 12, 600))
        self.assertAlmostEqual(rc.text_width('0000', 10), 4 * 0.556 * 10 * rc.WIDTH_FACTOR, places=6)

    def test_wrap_respects_width(self):
        lines = rc.wrap(LONG, 120, 12)
        self.assertGreater(len(lines), 1)
        self.assertTrue(all(rc.text_width(ln, 12) <= 120 or ' ' not in ln for ln in lines))
        self.assertEqual(' '.join(lines), LONG)

    def test_spread_keeps_order_and_gap_within_bounds(self):
        ys = rc.spread([[100, 14], [101, 14], [99, 14], [250, 14], [251, 14]], 10, 260, 14)
        order = sorted(range(5), key=lambda i: [100, 101, 99, 250, 251][i])
        placed = [ys[i] for i in order]
        self.assertTrue(all(b - a >= 14 - 1e-9 for a, b in zip(placed, placed[1:])))
        self.assertLessEqual(max(ys), 260)
        self.assertGreaterEqual(min(ys), 10)


class AccessibleSvgMixin:
    def check(self, chart, n_rows=None):
        self.assertIsInstance(chart, rc.Chart)
        root = ET.fromstring(str(chart))                     # well-formed
        self.assertEqual(root.get('role'), 'img')
        title, desc = root.find(SVG + 'title'), root.find(SVG + 'desc')
        self.assertTrue(title is not None and title.text)
        self.assertTrue(desc is not None and desc.text)
        self.assertEqual(root.get('aria-labelledby'), title.get('id'))
        self.assertEqual(root.get('aria-describedby'), desc.get('id'))
        if n_rows is not None:
            self.assertEqual(len(chart.rows), n_rows)
        table = chart.data_table()
        self.assertIn('<caption>', table)
        self.assertEqual(table.count('<tr>'), len(chart.rows) + (1 if chart.columns else 0))
        self.assertEqual(collisions(chart), [], collisions(chart)[:5])
        # The record of label boxes matches what the markup draws.
        w, h, boxes = svg_text_boxes(chart)
        self.assertEqual(sorted(b[4] for b in boxes), sorted(b[4] for b in chart.boxes))
        return root


class PrimitiveTests(AccessibleSvgMixin, unittest.TestCase):
    def test_line_chart_basic(self):
        c = rc.line_chart(years(15), [{'name': 'Revenue', 'values': [100 + 4 * i for i in range(15)], 'role': 'subject'},
                                      {'name': 'Operating profit', 'values': [100 - i + (i % 3) for i in range(15)], 'role': 'contrast'}],
                          {'fmt': '{:.0f}', 'label': 'Indexed to fiscal 2012', 'baseline': 100})
        self.check(c, 15)
        self.assertIn('Revenue 156', [b[4] for b in c.boxes])
        self.assertIn('stroke="#2a78d6"', c)

    def test_line_chart_forecast_gap_and_annotations(self):
        hist_ = [5.9, 5.9, 5.6, 5.6, 5.0, 4.7, 4.1, 4.3, 3.9, 4.1, 4.5, 3.4, 4.2, 4.3, 4.2]
        base = [4.3 + 0.07 * t for t in range(10)]
        c = rc.line_chart(years(25), [
            {'name': 'Reported', 'values': hist_ + [None] * 10, 'role': 'subject', 'label_at': 1},
            {'name': 'Base case', 'values': [None] * 14 + [4.2] + base, 'role': 'subject', 'forecast_dash': True},
            {'name': 'Needed', 'values': [None] * 15 + [4.3 + 0.33 * t for t in range(10)], 'role': 'contrast'}],
            {'y_min': 3, 'y_max': 8, 'fmt': '{:.0f}%', 'value_fmt': '{:.1f}%', 'forecast_from': 15, 'tick_every': 4,
             'refs': [{'value': 5.9, 'label': 'Highest since FY2012: 5.9%', 'at': 6}],
             'annotations': [{'x': 11, 'y': 3.4, 'text': 'Opioid charges', 'dot': True}], 'label': 'Margin path'})
        self.check(c, 25)
        self.assertIn('stroke-dasharray="6 4"', c)
        self.assertIn('Forecast', [b[4] for b in c.boxes])

    def test_line_chart_shaded_gap(self):
        c = rc.line_chart(years(15), [{'name': 'Gross margin', 'values': [25 - 0.01 * i for i in range(15)], 'role': 'subject'},
                                      {'name': 'Expenses', 'values': [19 + 0.12 * i for i in range(15)], 'role': 'contrast'}],
                          {'y_min': 18, 'y_max': 26, 'fmt': '{:.0f}%', 'value_fmt': '{:.1f}%',
                           'shade': {'between': ['Gross margin', 'Expenses'], 'gap_fmt': '{:.1f} pts', 'label': 'operating margin'}})
        self.check(c)
        self.assertIn('<polygon', c)
        texts = [b[4] for b in c.boxes]
        self.assertIn('6.0 pts', texts)
        self.assertIn('operating margin', texts)

    def test_column_chart_grouped_stacked_percent_and_refs(self):
        c = rc.column_chart(['Walmart U.S.', 'International', "Sam's Club"], [{'name': 'Sales', 'values': [68, 18, 13], 'role': 'context'},
                                                                               {'name': 'Profit', 'values': [77, 16, 7], 'role': 'subject'}],
                            {'fmt': '{:.0f}%', 'label': 'Shares'})
        self.check(c, 3)
        self.assertIn('77%', [b[4] for b in c.boxes])
        s = rc.column_chart(['FY24', 'FY25', 'FY26'], [{'name': 'A', 'values': [3, 4, 5], 'role': 'subject'}, {'name': 'B', 'values': [1, 2, 2], 'role': 'context'}],
                            {'stacked': True, 'fmt': '${:.0f}', 'label_fmt': '${:.1f}B'})
        self.check(s, 3)
        self.assertIn('$7.0B', [b[4] for b in s.boxes])
        p = rc.column_chart(['X', 'Y'], [{'name': 'A', 'values': [1, 3]}, {'name': 'B', 'values': [3, 1]}], {'percent': True, 'fmt': '{:.0f}%'})
        self.check(p)
        self.assertEqual(p.rows[0][1:3], ['25%', '75%'])
        r = rc.column_chart(['FY24', 'FY25'], [{'name': 'Price paid', 'values': [51, 73]}], {'refs': [{'value': 132, 'label': 'Share price $132', 'bold': True}],
                                                                                           'fmt': '${:.0f}', 'labels': 'all'})
        self.check(r)
        self.assertIn('Share price $132', [b[4] for b in r.boxes])

    def test_hbar_sorted_highlight_and_ref(self):
        c = rc.hbar_chart([{'label': 'Kroger', 'value': 8.3}, {'label': 'Walmart', 'value': 19.9, 'highlight': True}, {'label': 'Costco', 'value': 8.2}],
                          {'sort': 'desc', 'fmt': '{:.1f}%', 'ref': {'value': 19.0, 'label': 'Threshold 19%'}})
        self.check(c, 3)
        self.assertEqual([r[0] for r in c.rows], ['Walmart', 'Kroger', 'Costco'])
        self.assertIn('#2a78d6', c)

    def test_stacked_bars_and_100_percent_bar(self):
        one = rc.stacked_bars([{'label': '', 'parts': [{'name': 'Cost of goods sold', 'value': 75.1, 'role': 'light'},
                                                       {'name': 'Operating expenses', 'value': 20.7, 'role': 'context'},
                                                       {'name': 'Operating profit', 'value': 4.2, 'role': 'subject'}]}], {'fmt': '${:.1f}', 'percent': True})
        self.check(one, 1)
        rows = rc.stacked_bars([{'label': 'Base case', 'parts': [{'name': 'Cash flows', 'value': 118.6}, {'name': 'Terminal', 'value': 214.6}], 'total': '$333B'},
                                {'label': 'At the price', 'parts': [{'name': 'Cash flows', 'value': 118.6}, {'name': 'Terminal', 'value': 214.6},
                                                                   {'name': 'Beyond', 'value': 771, 'role': 'contrast'}], 'total': '$1,104B'}],
                               {'fmt': '${:.0f}B', 'label_once': True})
        self.check(rows, 2)

    def test_waterfall_bp_and_dollars(self):
        items = [{'label': 'Gross profit rate', 'value': 48}, {'label': 'Membership income', 'value': 10}, {'label': 'Depreciation', 'value': -17},
                 {'label': 'Advertising', 'value': -8}, {'label': 'Net change', 'value': 33, 'kind': 'total'}]
        c = rc.waterfall(items, {'fmt': 'bp_signed'})
        self.check(c, 5)
        texts = [b[4] for b in c.boxes]
        self.assertIn('(17 bp)', texts)
        self.assertIn('+48 bp', texts)
        self.assertEqual(c.rows[3][2], '+33 bp')   # the running total reaches 33 bp before the total bar

    def test_dot_pair_and_scatter(self):
        d = rc.dot_pair_chart([{'label': 'Walmart', 'start': 5.0, 'end': 4.2, 'highlight': True}, {'label': 'Amazon', 'start': 2.1, 'end': 11.2}],
                              {'fmt': '{:.0f}%', 'value_fmt': '{:.1f}%', 'change_fmt': '{:+.1f} pts', 'start_name': 'Ten years earlier', 'end_name': 'Latest'})
        self.check(d, 2)
        self.assertIn('+9.1 pts', [b[4] for b in d.boxes])
        s = rc.scatter([{'label': 'Walmart', 'x': 13, 'y': 37, 'highlight': True}, {'label': 'Costco', 'x': 26, 'y': 40}, {'label': 'Kroger', 'x': 8, 'y': 13}],
                       {'x_fmt': '{:.0f}%', 'y_fmt': '{:.0f}x', 'x_title': 'ROIC', 'y_title': 'EV / operating income',
                        'curves': [{'points': [(x / 2.0, 100 / (x / 2.0)) for x in range(4, 60)], 'label': 'Iso line', 'label_x': 20}]})
        self.check(s, 3)

    def test_small_multiples_and_heat_grid(self):
        panels = [{'title': 'Panel %d' % i, 'x_labels': ['14 years earlier', 'Latest year'],
                   'series': [{'name': 'Walmart', 'values': [5 - 0.05 * j for j in range(15)], 'role': 'muted'},
                              {'name': 'Rival %d' % i, 'values': [2 + i + 0.1 * j for j in range(15)], 'role': 'dark'}],
                   'spec': {'grid': [0, 4, 8, 12], 'fmt': '{:.0f}%', 'value_fmt': '{:.1f}%'}} for i in range(4)]
        panels.append({'title': 'Bars', 'kind': 'bars', 'rows': [{'label': 'Standard', 'value': 36}, {'label': 'Highest', 'value': 113}],
                       'spec': {'fmt': '${:.0f}', 'x_max': 150, 'ref': {'value': 132, 'label': 'Price $132'}}})
        g = rc.small_multiples(panels, {'columns': 3, 'shared_scale': True, 'y_min': 0, 'y_max': 12})
        self.assertEqual(g.kind, 'html')
        self.assertEqual(str(g).count('<figure>'), 5)
        for p in g.panels:
            self.check(p)
        h = rc.heat_grid(['4%', '5%'], ['Today', 'Median'], [[27, 51], [35, 146]], {'fmt': '${:.0f}', 'corner': 'Margin', 'threshold': 132})
        self.assertIn('<strong>$146</strong>', h)
        self.assertEqual(h.count('<strong>'), 1)
        self.assertEqual(h.count('style="background:'), 4)

    def test_text_is_escaped(self):
        c = rc.hbar_chart([{'label': '<script>alert(1)</script> & Co', 'value': 3}], {'label': 'A <b> title'})
        self.assertNotIn('<script>', c)
        self.assertIn('&lt;script&gt;', c)
        ET.fromstring(str(c))

    def test_empty_input_is_refused(self):
        with self.assertRaises(rc.ChartError):
            rc.line_chart(['a'], [{'name': 'x', 'values': [None]}])
        with self.assertRaises(rc.ChartError):
            rc.hbar_chart([])


class CollisionTests(AccessibleSvgMixin, unittest.TestCase):
    """Synthetic data built to make labels collide: long labels, crowded series, negative and tiny values."""

    def test_crowded_line_end_labels(self):
        series = [{'name': 'Company number %d with a long name' % i, 'values': [5 + 0.01 * i + 0.1 * math.sin(j + i) for j in range(15)],
                   'role': 'subject' if i == 0 else 'context'} for i in range(9)]
        self.check(rc.line_chart(years(15), series, {'fmt': '{:.1f}%'}))

    def test_line_labels_with_tiny_and_negative_values(self):
        series = [{'name': 'Tiny', 'values': [0.0001 * j for j in range(12)]}, {'name': 'Negative', 'values': [-3 + 0.1 * j for j in range(12)]},
                  {'name': 'Flat', 'values': [0.0] * 12}]
        self.check(rc.line_chart(['Q%d FY%d' % (1 + j % 4, 24 + j // 4) for j in range(12)], series, {'fmt': '{:.2f}'}))

    def test_many_long_x_labels_thin_out(self):
        c = rc.line_chart(['September %d' % (2000 + i) for i in range(30)], [{'name': 'Series', 'values': list(range(30))}], {})
        self.check(c)
        shown = [b[4] for b in c.boxes if b[4].startswith('September')]
        self.assertLess(len(shown), 30)
        self.assertIn('September 2029', shown)                  # thinning counts back from the latest period
        for n in (12, 15, 30):
            phone = rc.column_chart(years(n), [{'name': 'V', 'values': list(range(1, n + 1))}]).redraw(width=rc.PHONE_WIDTH)
            self.assertIn('FY%d' % (2012 + n - 1), [b[4] for b in phone.boxes])

    def test_columns_negative_crowded_and_long_categories(self):
        rnd = random.Random(7)
        cats = ['FY%02d' % i for i in range(1, 31)]
        vals = [rnd.uniform(-90, 120) for _ in cats]
        self.check(rc.column_chart(cats, [{'name': 'Change', 'values': vals}], {'fmt': {'fmt': '{:.0f}', 'sign': 'plus'}, 'labels': 'all'}))
        self.check(rc.column_chart(cats, [{'name': 'Change', 'values': vals}], {'fmt': '{:.0f}'}))
        long_cats = [LONG + ' %d' % i for i in range(4)]
        self.check(rc.column_chart(long_cats, [{'name': 'A', 'values': [1, 2, 3, 4]}, {'name': 'B', 'values': [4, 3, 2, 1]},
                                               {'name': 'C', 'values': [0.001, 0.002, 0.0, -0.001]}], {'fmt': '{:.3f}'}))

    def test_grouped_value_labels_thin_when_they_crowd(self):
        c = rc.column_chart(['C%d' % i for i in range(12)], [{'name': 'A', 'values': [1000.5 + i for i in range(12)]},
                                                             {'name': 'B', 'values': [1001.5 + i for i in range(12)]}], {'label_fmt': '${:,.1f}', 'labels': 'auto'})
        self.check(c)

    def test_stacked_columns_tiny_segments_and_long_legend(self):
        series = [{'name': 'Segment with a long legend name %d' % i, 'values': [0.01 * (i + 1)] * 5 + [10] * 5} for i in range(6)]
        self.check(rc.column_chart(['Y%d' % i for i in range(10)], series, {'stacked': True, 'label_fmt': '{:.2f}'}))

    def test_hbar_long_labels_negative_values_and_ref(self):
        rows = [{'label': LONG, 'value': -12.5}, {'label': 'Short', 'value': 0.001}, {'label': LONG + ' again', 'value': 99.9, 'highlight': True},
                {'label': 'Mid', 'value': 45}]
        self.check(rc.hbar_chart(rows, {'fmt': '{:.1f}%', 'ref': {'value': 98, 'label': 'Reference at 98%'}}))

    def test_stacked_bar_many_thin_segments(self):
        parts = [{'name': 'Part number %d' % i, 'value': v} for i, v in enumerate([60, 20, 8, 5, 3, 2, 1, 0.5, 0.3, 0.2])]
        self.check(rc.stacked_bars([{'label': '', 'parts': parts}], {'fmt': '{:.1f}%', 'percent': True}))

    def test_waterfall_long_labels_and_mixed_signs(self):
        items = [{'label': LONG, 'value': 1500, 'kind': 'total'}] + [{'label': 'Change %d %s' % (i, 'with a long description' * (i % 2)),
                                                                     'value': (-1) ** i * (300 - 40 * i)} for i in range(7)]
        items.append({'label': 'End', 'value': 1500 + sum(it['value'] for it in items[1:]), 'kind': 'total'})
        self.check(rc.waterfall(items, {'fmt': 'usdB1_signed'}))

    def test_scatter_overlapping_points(self):
        pts = [{'label': 'Company %d' % i, 'x': 10 + 0.2 * (i % 3), 'y': 20 + 0.2 * (i // 3)} for i in range(7)]
        pts.append({'label': 'Outlier with a long name', 'x': 31.9, 'y': 44.8, 'highlight': True})
        self.check(rc.scatter(pts, {'x_min': 0, 'x_max': 32, 'y_min': 0, 'y_max': 45}))

    def test_dot_pairs_negative_and_long(self):
        rows = [{'label': LONG, 'start': -4.0, 'end': 3.0}, {'label': 'B', 'start': 0.001, 'end': 0.002}, {'label': 'C', 'start': 12.0, 'end': -1.0, 'highlight': True}]
        self.check(rc.dot_pair_chart(rows, {'fmt': '{:.0f}%', 'change_fmt': '{:+.1f} pts'}))

    def test_mini_panels_crowded(self):
        c = rc.mini_line(['14 years earlier', 'The latest fiscal year'], [{'name': 'Revenue growth series', 'values': [100 + i for i in range(15)]},
                                                                          {'name': 'Profit growth series', 'values': [100.5 + i for i in range(15)]},
                                                                          {'name': 'Third', 'values': [101 + i for i in range(15)]}], {'fmt': '{:.0f}'})
        self.check(c)
        b = rc.mini_bars([{'label': 'Highest case of all', 'value': 131}, {'label': 'Low', 'value': 0.4}], {'fmt': '${:.0f}', 'x_max': 150,
                                                                                                          'ref': {'value': 132, 'label': 'Price $132'}})
        self.check(b)


class AttributeTests(unittest.TestCase):
    def test_colors_and_dashes_cannot_inject_attributes(self):
        bad = 'red" onmouseover="alert(1)'
        with self.assertRaises(rc.ChartError):
            rc.column_chart(['a'], [{'name': 'x', 'values': [1], 'color': bad}])
        with self.assertRaises(rc.ChartError):
            rc.line_chart(['a', 'b'], [{'name': 'x', 'values': [1, 2], 'dash': '4" onload="x'}])
        with self.assertRaises(rc.ChartError):
            rc.line_chart(['a', 'b'], [{'name': 'x', 'values': [1, 2], 'width': '2" onload="x'}])
        with self.assertRaises(rc.ChartError):
            rc.hbar_chart([{'label': 'a', 'value': 1, 'color': 'url(javascript:x)'}])
        with self.assertRaises(rc.ChartError):
            rc.heat_grid(['r'], ['c'], [[1]], {'high_color': '#fff;x'})
        ok = rc.line_chart(['a', 'b'], [{'name': 'x', 'values': [1, 2], 'color': '#abc', 'dash': '4,3'}, {'name': 'y', 'values': [2, 1], 'color': 'teal', 'dash': [6, 2]}])
        self.assertIn('stroke-dasharray="6 2"', ok)
        self.assertIn('stroke="teal"', ok)


Y10 = years(10, 2015)


def corpus():
    """Every chart the tests in this module draw, plus the reviewer's probes (render-2) and long unbreakable words."""
    long_word = 'Supercalifragilisticexpialidocious' * 3
    pts = [{'label': 'Company %d' % i, 'x': 10 + 0.2 * (i % 3), 'y': 20 + 0.2 * (i // 3)} for i in range(7)]
    pts.append({'label': 'Outlier with a long name', 'x': 31.9, 'y': 44.8, 'highlight': True})
    rnd = random.Random(7)
    cats = ['FY%02d' % i for i in range(1, 31)]
    vals = [rnd.uniform(-90, 120) for _ in cats]
    out = [
        ('line-basic', lambda: rc.line_chart(years(15), [{'name': 'Revenue', 'values': [100 + 4 * i for i in range(15)], 'role': 'subject'},
                                                         {'name': 'Operating profit', 'values': [100 - i + (i % 3) for i in range(15)], 'role': 'contrast'}],
                                             {'fmt': '{:.0f}', 'baseline': 100})),
        ('line-crowded', lambda: rc.line_chart(years(15), [{'name': 'Company number %d with a long name' % i, 'values': [5 + 0.01 * i + 0.1 * math.sin(j + i) for j in range(15)],
                                                            'role': 'subject' if i == 0 else 'context'} for i in range(9)], {'fmt': '{:.1f}%'})),
        ('line-tiny-negative', lambda: rc.line_chart(['Q%d FY%d' % (1 + j % 4, 24 + j // 4) for j in range(12)],
                                                     [{'name': 'Tiny', 'values': [0.0001 * j for j in range(12)]}, {'name': 'Negative', 'values': [-3 + 0.1 * j for j in range(12)]},
                                                      {'name': 'Flat', 'values': [0.0] * 12}], {'fmt': '{:.2f}'})),
        ('line-september', lambda: rc.line_chart(['September %d' % (2000 + i) for i in range(30)], [{'name': 'Series', 'values': list(range(30))}], {})),
        ('line-end-at-min', lambda: rc.line_chart(Y10[:6], [{'name': 'Net debt', 'values': [50, 40, 30, 20, 10, 0], 'role': 'subject'}], {'fmt': '${:,.0f}B'})),
        ('line-two-end-low', lambda: rc.line_chart(Y10, [{'name': 'Walmart', 'values': [5, 4, 4, 3, 3, 2, 2, 1, 1, 0.2], 'role': 'subject'},
                                                         {'name': 'Peer median', 'values': [5, 5, 4, 4, 3, 3, 2, 2, 1, 0.1], 'role': 'context'}],
                                                   {'fmt': '{:.0f}%', 'value_fmt': '{:.1f}%'})),
        ('line-endbottom', lambda: rc.line_chart(Y10[:3], [{'name': 'A long series name', 'values': [5, 3, 0]}, {'name': 'Another long series', 'values': [5, 3, 0.01]},
                                                           {'name': 'Third', 'values': [5, 3, 0.02]}])),
        ('line-3', lambda: rc.line_chart(Y10, [{'name': 'Walmart', 'values': [3.1, 3.3, 3.0, 2.9, 3.4, 3.9, 4.0, 3.8, 4.1, 4.3], 'role': 'subject'},
                                               {'name': 'Costco', 'values': [3.0, 3.1, 3.2, 3.2, 3.3, 3.5, 3.6, 3.5, 3.6, 3.6], 'role': 'contrast'},
                                               {'name': 'Target', 'values': [6.4, 6.0, 5.5, 5.8, 6.1, 8.0, 7.9, 3.5, 5.3, 5.3], 'role': 'context'}],
                                         {'fmt': '{:.0f}%', 'value_fmt': '{:.1f}%'})),
        ('line-long-words', lambda: rc.line_chart(Y10[:3], [{'name': long_word, 'values': [1, 2, 3]}],
                                                  {'refs': [{'value': 2, 'label': long_word, 'at': 1}], 'legend': True})),
        ('col-shares', lambda: rc.column_chart(['Walmart U.S.', 'International', "Sam's Club"], [{'name': 'Sales', 'values': [68, 18, 13], 'role': 'context'},
                                                                                                {'name': 'Profit', 'values': [77, 16, 7], 'role': 'subject'}], {'fmt': '{:.0f}%'})),
        ('col-stacked', lambda: rc.column_chart(['FY24', 'FY25', 'FY26'], [{'name': 'A', 'values': [3, 4, 5], 'role': 'subject'}, {'name': 'B', 'values': [1, 2, 2], 'role': 'context'}],
                                                {'stacked': True, 'fmt': '${:.0f}', 'label_fmt': '${:.1f}B'})),
        ('col-ref', lambda: rc.column_chart(['FY24', 'FY25'], [{'name': 'Price paid', 'values': [51, 73]}], {'refs': [{'value': 132, 'label': 'Share price $132', 'bold': True}],
                                                                                                           'fmt': '${:.0f}', 'labels': 'all'})),
        ('col-crowded-all', lambda: rc.column_chart(cats, [{'name': 'Change', 'values': vals}], {'fmt': {'fmt': '{:.0f}', 'sign': 'plus'}, 'labels': 'all'})),
        ('col-long-cats', lambda: rc.column_chart([LONG + ' %d' % i for i in range(4)], [{'name': 'A', 'values': [1, 2, 3, 4]}, {'name': 'B', 'values': [4, 3, 2, 1]},
                                                                                         {'name': 'C', 'values': [0.001, 0.002, 0.0, -0.001]}], {'fmt': '{:.3f}'})),
        ('col-grouped-thin', lambda: rc.column_chart(['C%d' % i for i in range(12)], [{'name': 'A', 'values': [1000.5 + i for i in range(12)]},
                                                                                     {'name': 'B', 'values': [1001.5 + i for i in range(12)]}], {'label_fmt': '${:,.1f}', 'labels': 'auto'})),
        ('col-stacked-legend', lambda: rc.column_chart(['Y%d' % i for i in range(10)], [{'name': 'Segment with a long legend name %d' % i, 'values': [0.01 * (i + 1)] * 5 + [10] * 5}
                                                                                        for i in range(6)], {'stacked': True, 'label_fmt': '{:.2f}'})),
        ('col-last-label', lambda: rc.column_chart(years(12, 2013), [{'name': 'Revenue', 'values': [400 + 30 * i for i in range(11)] + [1234.5]}], {'fmt': '${:,.1f}B', 'labels': 'last'})),
        ('col-12-all', lambda: rc.column_chart(years(12, 2013), [{'name': 'Revenue', 'values': [469.2 + 12.3 * i for i in range(12)]}], {'fmt': '${:,.1f}B', 'labels': 'all'})),
        ('col-25-all', lambda: rc.column_chart(years(25, 2000), [{'name': 'x', 'values': [1234.5 * (i + 1) for i in range(25)]}], {'labels': 'all', 'fmt': '${:,.1f}B'})),
        ('col-grouped-2', lambda: rc.column_chart(Y10[:5], [{'name': 'Walmart', 'values': [3.2, 3.4, 3.9, 4.1, 4.3], 'role': 'subject'},
                                                            {'name': 'Costco', 'values': [3.0, 3.1, 3.3, 3.5, 3.6], 'role': 'context'}], {'fmt': '{:.1f}%'})),
        ('col-long-ref-legend', lambda: rc.column_chart(['A', 'B'], [{'name': long_word, 'values': [1, 2]}, {'name': 'M', 'values': [2, 1]}],
                                                        {'refs': [{'value': 1.5, 'label': long_word}]})),
        ('hbar-ref', lambda: rc.hbar_chart([{'label': 'Kroger', 'value': 8.3}, {'label': 'Walmart', 'value': 19.9, 'highlight': True}, {'label': 'Costco', 'value': 8.2}],
                                           {'sort': 'desc', 'fmt': '{:.1f}%', 'ref': {'value': 19.0, 'label': 'Threshold 19%'}})),
        ('hbar-long', lambda: rc.hbar_chart([{'label': LONG, 'value': -12.5}, {'label': 'Short', 'value': 0.001}, {'label': LONG + ' again', 'value': 99.9, 'highlight': True},
                                             {'label': 'Mid', 'value': 45}], {'fmt': '{:.1f}%', 'ref': {'value': 98, 'label': 'Reference at 98%'}})),
        ('hbar-peers', lambda: rc.hbar_chart([{'label': n, 'value': v, 'highlight': n == 'Walmart'} for n, v in [('Walmart', 24.1), ('Costco', 48.0), ('Target', 14.9), ('Kroger', 12.3),
                                              ('Dollar General', 17.5), ("BJ's Wholesale Club Holdings", 19.0)]], {'fmt': 'x1', 'ref': {'value': 20, 'label': 'Median 20.0x'}})),
        ('hbar-long-words', lambda: rc.hbar_chart([{'label': long_word, 'value': 2}, {'label': 'B', 'value': 3}], {'ref': {'value': 1, 'label': long_word}})),
        ('sb-100', lambda: rc.stacked_bars([{'label': '', 'parts': [{'name': 'Cost of goods sold', 'value': 75.1, 'role': 'light'}, {'name': 'Operating expenses', 'value': 20.7, 'role': 'context'},
                                                                    {'name': 'Operating profit', 'value': 4.2, 'role': 'subject'}]}], {'fmt': '${:.1f}', 'percent': True})),
        ('sb-rows', lambda: rc.stacked_bars([{'label': 'Base case', 'parts': [{'name': 'Cash flows', 'value': 118.6}, {'name': 'Terminal', 'value': 214.6}], 'total': '$333B'},
                                             {'label': 'At the price', 'parts': [{'name': 'Cash flows', 'value': 118.6}, {'name': 'Terminal', 'value': 214.6},
                                                                                 {'name': 'Beyond', 'value': 771, 'role': 'contrast'}], 'total': '$1,104B'}], {'fmt': '${:.0f}B', 'label_once': True})),
        ('sb-thin', lambda: rc.stacked_bars([{'label': '', 'parts': [{'name': 'Part number %d' % i, 'value': v} for i, v in enumerate([60, 20, 8, 5, 3, 2, 1, 0.5, 0.3, 0.2])]}],
                                            {'fmt': '{:.1f}%', 'percent': True})),
        ('sb-longlabel', lambda: rc.stacked_bars([{'label': 'International operations excluding China', 'parts': [{'name': 'Stores', 'value': 60}, {'name': 'Online', 'value': 40}]},
                                                  {'label': 'US', 'parts': [{'name': 'Stores', 'value': 70}, {'name': 'Online', 'value': 30}]}], {'percent': True, 'fmt': '{:.0f}%'})),
        ('sb-long-word', lambda: rc.stacked_bars([{'label': long_word, 'parts': [{'name': 'A', 'value': -2}, {'name': 'B', 'value': 5}]}, {'label': 'Short', 'parts': [{'name': 'A', 'value': 1}]}])),
        ('wf-bp', lambda: rc.waterfall([{'label': 'Gross profit rate', 'value': 48}, {'label': 'Membership income', 'value': 10}, {'label': 'Depreciation', 'value': -17},
                                        {'label': 'Advertising', 'value': -8}, {'label': 'Net change', 'value': 33, 'kind': 'total'}], {'fmt': 'bp_signed'})),
        ('wf-long', lambda: rc.waterfall([{'label': LONG, 'value': 1500, 'kind': 'total'}, {'label': 'Change one with a long description', 'value': -300}, {'label': 'Change two', 'value': 260},
                                          {'label': long_word, 'value': -220}, {'label': 'End', 'value': 1240, 'kind': 'total'}], {'fmt': 'usdB1_signed'})),
        ('wf-bridge', lambda: rc.waterfall([{'label': 'Share price', 'value': 98.5, 'kind': 'total'}, {'label': 'Higher margins than the base case', 'value': -21.3},
                                            {'label': 'Faster growth', 'value': -12.0}, {'label': 'Lower cost of capital', 'value': -8.2},
                                            {'label': 'Value per share', 'value': 57.0, 'kind': 'total'}], {'fmt': {'fmt': '${:,.2f}', 'sign': 'parens'}})),
        ('dp-basic', lambda: rc.dot_pair_chart([{'label': 'Walmart', 'start': 5.0, 'end': 4.2, 'highlight': True}, {'label': 'Amazon', 'start': 2.1, 'end': 11.2}],
                                               {'fmt': '{:.0f}%', 'value_fmt': '{:.1f}%', 'change_fmt': '{:+.1f} pts', 'start_name': 'Ten years earlier', 'end_name': 'Latest'})),
        ('dp-long', lambda: rc.dot_pair_chart([{'label': LONG, 'start': -4.0, 'end': 3.0}, {'label': 'B', 'start': 0.001, 'end': 0.002}, {'label': 'C', 'start': 12.0, 'end': -1.0, 'highlight': True}],
                                              {'fmt': '{:.0f}%', 'change_fmt': '{:+.1f} pts'})),
        ('dp-long-key', lambda: rc.dot_pair_chart([{'label': long_word, 'start': 1, 'end': 2}], {'start_name': long_word, 'end_name': long_word})),
        ('sc-iso', lambda: rc.scatter([{'label': 'Walmart', 'x': 13, 'y': 37, 'highlight': True}, {'label': 'Costco', 'x': 26, 'y': 40}, {'label': 'Kroger', 'x': 8, 'y': 13}],
                                      {'x_fmt': '{:.0f}%', 'y_fmt': '{:.0f}x', 'x_title': 'ROIC', 'y_title': 'EV / operating income',
                                       'curves': [{'points': [(x / 2.0, 100 / (x / 2.0)) for x in range(4, 60)], 'label': 'Iso line', 'label_x': 20}]})),
        ('sc-crowded', lambda: rc.scatter(pts, {'x_min': 0, 'x_max': 32, 'y_min': 0, 'y_max': 45})),
        ('sc-titles-paths', lambda: rc.scatter([{'label': 'A', 'x': 1, 'y': 2}, {'label': 'B', 'x': 2, 'y': 1}],
                                               {'x_title': long_word, 'y_title': long_word, 'paths': [{'points': [(30, 40), (1, 2)]}]})),
        ('ml-crowded', lambda: rc.mini_line(['14 years earlier', 'The latest fiscal year'], [{'name': 'Revenue growth series', 'values': [100 + i for i in range(15)]},
                                                                                             {'name': 'Profit growth series', 'values': [100.5 + i for i in range(15)]},
                                                                                             {'name': 'Third', 'values': [101 + i for i in range(15)]}], {'fmt': '{:.0f}'})),
        ('ml-long-words', lambda: rc.mini_line([long_word, long_word], [{'name': long_word, 'values': [1, 2]}])),
        ('mb-ref', lambda: rc.mini_bars([{'label': 'Highest case of all', 'value': 131}, {'label': 'Low', 'value': 0.4}], {'fmt': '${:.0f}', 'x_max': 150,
                                                                                                                      'ref': {'value': 132, 'label': 'Price $132'}})),
        ('mb-long-ref', lambda: rc.mini_bars([{'label': 'A', 'value': 2}, {'label': 'B', 'value': -1}], {'ref': {'value': 1, 'label': long_word}})),
    ]
    return out


class BoundsTests(unittest.TestCase):
    """Every text box (by the code's own estimate) lies on the canvas and clear of every other, at full width and on a phone."""

    def test_every_label_on_the_canvas_and_clear_at_both_widths(self):
        checked = 0
        for name, make in corpus():
            chart = make()
            copies = [(name, chart)]
            try:
                copies.append((name + '@phone', chart.redraw(width=rc.PHONE_WIDTH)))
            except rc.ChartError:
                pass                       # the report then shows the full-width copy on phones
            for label, c in copies:
                self.assertEqual(collisions(c), [], (label, collisions(c)[:4]))
                checked += 1
        self.assertGreaterEqual(checked, 80)

    def test_reviewer_cases_draw_a_phone_copy(self):
        for name, make in corpus():
            if name in ('line-two-end-low', 'line-endbottom', 'sb-longlabel', 'col-last-label', 'col-12-all'):
                phone = make().redraw(width=rc.PHONE_WIDTH)
                self.assertEqual(phone.width, rc.PHONE_WIDTH, name)

    def test_last_column_label_moves_inward(self):
        c = rc.column_chart(years(12, 2013), [{'name': 'Revenue', 'values': [400 + 30 * i for i in range(11)] + [1234.5]}], {'fmt': '${:,.1f}B', 'labels': 'last'})
        for chart in (c, c.redraw(width=rc.PHONE_WIDTH)):
            box = [b for b in chart.boxes if b[4] == '$1,234.5B']
            self.assertEqual(len(box), 1)
            self.assertLessEqual(box[0][2], chart.width)

    def test_end_labels_clear_the_period_labels(self):
        c = rc.line_chart(Y10[:3], [{'name': 'A long series name', 'values': [5, 3, 0]}, {'name': 'Another long series', 'values': [5, 3, 0.01]},
                                    {'name': 'Third', 'values': [5, 3, 0.02]}])
        for chart in (c, c.redraw(width=rc.PHONE_WIDTH)):
            period = [b for b in chart.boxes if b[4] == 'FY2017'][0]
            ends = [b for b in chart.boxes if b[4] in ('A long series name 0', 'Another long series 0', 'Third 0')]
            self.assertTrue(ends)
            self.assertTrue(all(e[3] <= period[1] for e in ends), (ends, period))

    def test_stacked_bar_row_labels_wrap_inside_their_column(self):
        c = rc.stacked_bars([{'label': 'International operations excluding China', 'parts': [{'name': 'Stores', 'value': 60}, {'name': 'Online', 'value': 40}]},
                             {'label': 'US', 'parts': [{'name': 'Stores', 'value': 70}, {'name': 'Online', 'value': 30}]}], {'percent': True, 'fmt': '{:.0f}%'})
        phone = c.redraw(width=rc.PHONE_WIDTH)
        words = ' '.join(b[4] for b in phone.boxes)
        for w in 'International operations excluding China'.split():
            self.assertIn(w, words)
        self.assertTrue(all(b[0] >= 0 for b in phone.boxes))


if __name__ == '__main__':
    unittest.main()
