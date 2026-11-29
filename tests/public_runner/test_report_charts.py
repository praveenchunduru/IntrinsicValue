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
        self.assertEqual(rc.formatter('pct1')(4.25), '4.2%')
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
        rows = rc.stacked_bars([{'label': 'Base case', 'parts': [{'name': 'Cash flows', 'value': 119}, {'name': 'Terminal', 'value': 215}], 'total': '$333B'},
                                {'label': 'At the price', 'parts': [{'name': 'Cash flows', 'value': 119}, {'name': 'Terminal', 'value': 215},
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
        self.assertIn('September 2000', shown)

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


if __name__ == '__main__':
    unittest.main()
