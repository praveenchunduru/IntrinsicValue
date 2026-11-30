"""report_charts states what its data says: every mark is read back out of the SVG and checked against the data and
the scale its own tick labels state; tick labels against their gridlines; labels against the canvas. Inputs are
negative, zero, sparse, crowded and very long on purpose."""
import math
import random
import re
import unittest

from investmentideas import report_charts as rc

from report_golden import collisions
import svg_marks as sm

TOL = 0.15          # coordinates are written to a tenth of a unit


def years(n, start=2012):
    return ['FY%d' % (start + i) for i in range(n)]


class Truth(unittest.TestCase):
    def clean(self, chart):
        for c in ([chart] if chart.kind == 'svg' else chart.panels):
            self.assertEqual(collisions(c), [], collisions(c)[:4])

    def axis_exact(self, ticks, what='', direction=None):
        """Tick labels are distinct and each states its gridline's value: one straight line through all of them.
        direction 'up' (a value axis up the page) or 'right' (across it) checks which way the values run."""
        self.assertGreaterEqual(len(ticks), 2, what)
        labels = [t[0] for t in ticks]
        self.assertEqual(len(set(labels)), len(labels), (what, labels))
        a, b, res = sm.axis(ticks)
        self.assertLess(res, TOL, (what, labels))
        if direction == 'up':
            self.assertLess(b, 0, ('higher values must sit higher on the page', what, labels))
        elif direction == 'right':
            self.assertGreater(b, 0, ('higher values must sit further right', what, labels))
        return a, b

    def y_axis(self, m, what=''):
        return self.axis_exact(sm.y_ticks(m), what, 'up')

    def bar_rect(self, m, tip_prefix):
        found = [r for r in m['rect'] if (r['tip'] or '').startswith(tip_prefix)]
        self.assertEqual(len(found), 1, (tip_prefix, [r['tip'] for r in m['rect']][:8]))
        return found[0]


class TickTests(Truth):
    def test_roic_record_has_no_rounded_quarter_steps(self):
        roic = [4.1, 4.6, 5.2, 5.9, 6.4, 7.6, 9.1, 10.8, 12.0, 9.4, 7.0, 7.5, 8.1, 8.6, 9.2]
        c = rc.column_chart(years(15), [{'name': 'ROIC', 'values': roic}], {'fmt': '{:.0f}%', 'label_fmt': '{:.1f}%'})
        m = sm.marks(c)
        self.y_axis(m, 'roic')
        self.assertNotIn('2%', [t[0] for t in sm.y_ticks(m)])
        # an automatic scale takes a step the format prints (0, 5, 10, 15) before it adds decimals
        self.assertEqual([t[0] for t in sorted(sm.y_ticks(m), key=lambda t: t[1])], ['0%', '5%', '10%', '15%'])
        self.clean(c)

    def test_a_given_quarter_step_gains_a_decimal(self):
        c = rc.column_chart(['A', 'B'], [{'name': 'V', 'values': [3, 9]}], {'y_min': 0, 'y_max': 10, 'y_step': 2.5, 'fmt': '{:.0f}%'})
        labels = [t[0] for t in sm.y_ticks(sm.marks(c))]
        self.assertIn('2.5%', labels)
        self.assertIn('7.5%', labels)
        self.y_axis(sm.marks(c))

    def test_tiny_and_huge_values_get_distinct_exact_ticks(self):
        for vals in ([0.0004, 0.0012, 0.0021], [1.2e12, 3.4e12, 2.2e12], [-0.003, 0.001]):
            c = rc.column_chart(['A', 'B', 'C'][:len(vals)], [{'name': 'V', 'values': vals}], {'labels': 'all'})
            self.y_axis(sm.marks(c), vals)

    def test_random_ranges_and_formats(self):
        rnd = random.Random(20261129)
        fmts = ['{:.0f}%', '{:.1f}%', '{:,.0f}', '${:,.1f}B', 'x1', 'bp', {'fmt': '{:.0f}', 'sign': 'plus'}, 'pct1_trim', '${:,.0f}']
        for k in range(60):
            mag = 10 ** rnd.randint(-2, 5)
            lo = rnd.uniform(-1, 1) * mag * rnd.choice([0, 0, 1])
            hi = lo + rnd.uniform(0.05, 3) * mag
            vals = [rnd.uniform(lo, hi) for _ in range(6)]
            fmt = fmts[k % len(fmts)]
            col = rc.column_chart(['A%d' % i for i in range(6)], [{'name': 'V', 'values': vals}], {'fmt': fmt})
            self.y_axis(sm.marks(col), ('column', fmt, vals))
            ln = rc.line_chart(years(6), [{'name': 'V', 'values': vals}], {'fmt': fmt, 'include_zero': bool(k % 2)})
            self.y_axis(sm.marks(ln), ('line', fmt, vals))
            dp = rc.dot_pair_chart([{'label': 'R%d' % i, 'start': vals[i], 'end': vals[i + 1]} for i in range(5)], {'fmt': fmt})
            self.axis_exact(sm.x_ticks_vertical(sm.marks(dp)), ('dotpair', fmt, vals), 'right')

    def test_fraction_data_with_a_percent_format(self):
        c = rc.line_chart(years(5), [{'name': 'Margin', 'values': [0.041, 0.052, 0.047, 0.06, 0.058]}], {'fmt': '{:.0%}', 'value_fmt': '{:.1%}'})
        m = sm.marks(c)
        ticks = sm.y_ticks(m)
        self.axis_exact(ticks)
        self.assertTrue(all(t[0].endswith('%') and t[1] >= 0 for t in ticks))
        self.assertIn('Margin 5.8%', [t['s'] for t in m['text']])

    def test_a_callable_format_that_cannot_state_a_tick_is_refused(self):
        with self.assertRaises(rc.ChartError):
            rc.column_chart(['A', 'B'], [{'name': 'V', 'values': [1, 9]}], {'fmt': lambda v: '%d' % round(v), 'y_ticks': [0, 2.5, 5, 7.5, 10]})


class FormatTests(unittest.TestCase):
    def test_percent_general_and_exponent_types_keep_their_value(self):
        self.assertEqual(rc.formatter('{:.0%}')(0.4), '40%')
        self.assertEqual(rc.formatter('{:.1%}')(0.04), '4.0%')
        self.assertEqual(rc.formatter('{:.2g}')(0.0031), '0.0031')
        self.assertEqual(rc.formatter('{:.1e}')(0.00031), '3.1e-04')
        self.assertEqual(rc.formatter('{:.0%}')(0.004), '0%')

    def test_zero_has_no_sign_and_minus_goes_before_the_currency(self):
        self.assertEqual(rc.formatter('{:+.1f} pts')(-0.04), '0.0 pts')
        self.assertEqual(rc.formatter('{:+.1f} pts')(0.0), '0.0 pts')
        self.assertEqual(rc.formatter('signed_int')(0), '0')
        self.assertEqual(rc.formatter('bp_signed')(0.2), '0 bp')
        self.assertEqual(rc.formatter('${:,.0f}B')(-30), '-$30B')
        self.assertEqual(rc.formatter({'fmt': '${:,.1f}B', 'minus': '−'})(-6.6), '−$6.6B')
        self.assertEqual(rc.formatter('{:.1f}%')(float('nan')), '')

    def test_label_value_reads_what_a_label_states(self):
        for s, v in (('$1,234.5B', 1234.5), ('(17 bp)', -17), ('−5%', -5), ('+40', 40), ('-$30B', -30), ('3.1e-04', 0.00031)):
            self.assertAlmostEqual(rc.label_value(s), v)


class ColumnTests(Truth):
    def check_columns(self, cats, series, spec=None, stacked=False):
        c = rc.column_chart(cats, series, spec)
        m = sm.marks(c)
        a, b = self.y_axis(m, cats)
        Y = lambda v: a + b * v
        for s in series:
            for i, v in enumerate(s['values']):
                if v is None:
                    continue
                prefix = '%s, %s:' % (cats[i], s['name'])
                if v == 0:
                    self.assertFalse([r for r in m['rect'] if (r['tip'] or '').startswith(prefix)], 'a zero draws no bar')
                    continue
                r = self.bar_rect(m, prefix)
                top, bot = r['y'], r['y'] + r['h']
                if not stacked:
                    want = (Y(v), Y(0)) if v > 0 else (Y(0), Y(v))
                    if abs(want[1] - want[0]) >= 1:
                        self.assertAlmostEqual(top, want[0], delta=TOL, msg=prefix)
                        self.assertAlmostEqual(bot, want[1], delta=TOL, msg=prefix)
                    else:                                     # a sliver sits on the correct side of zero
                        self.assertTrue(bot <= Y(0) + TOL if v > 0 else top >= Y(0) - TOL, prefix)
        return c, m, Y

    def test_grouped_bars_negative_zero_and_tiny(self):
        self.check_columns(['A', 'B', 'C', 'D', 'E'], [{'name': 'V', 'values': [10, -5, 0, 3.3, 25]}], {'fmt': '{:.0f}', 'label_fmt': '{:.1f}', 'labels': 'all'})
        self.check_columns(['A', 'B', 'C'], [{'name': 'P', 'values': [100, 0.01, -0.01]}, {'name': 'Q', 'values': [-40, 55, 0]},
                                             {'name': 'R', 'values': [None, 7, -80]}])

    def test_value_labels_say_the_values(self):
        c, m, Y = self.check_columns(['A', 'B', 'C'], [{'name': 'V', 'values': [10, -5, 0]}], {'labels': 'all', 'label_fmt': '{:.1f}'})
        labels = [t['s'] for t in m['text'] if t['size'] == 10.5]
        self.assertEqual(sorted(labels), sorted(['10.0', '-5.0', '0.0']))

    def test_stacked_parts_net_totals_and_sides(self):
        cats = ['FY1', 'FY2', 'FY3']
        series = [{'name': 'Core', 'values': [5, 5, -1]}, {'name': 'Corporate', 'values': [-3, 2, -4]}]
        c, m, Y = self.check_columns(cats, series, {'stacked': True, 'fmt': '{:.0f}'}, stacked=True)
        for i in range(3):
            pos, neg = 0.0, 0.0
            for s in series:
                v = s['values'][i]
                r = self.bar_rect(m, '%s, %s:' % (cats[i], s['name']))
                if v > 0:
                    lo_y, hi_y = Y(pos + v), Y(pos)
                    pos += v
                else:
                    lo_y, hi_y = Y(neg), Y(neg + v)
                    neg += v
                self.assertAlmostEqual(r['y'], lo_y + 1, delta=TOL)
                self.assertAlmostEqual(r['y'] + r['h'], hi_y - 1, delta=TOL)
        totals = sorted((t['x'], t['s'], t['y']) for t in m['text'] if t['size'] == 10.5)
        self.assertEqual([t[1] for t in totals], ['2', '7', '-5'])
        self.assertGreater(totals[2][2], Y(0))                     # a negative total sits below the stack
        self.assertEqual([r[-1] for r in c.rows], ['2', '7', '-5'])
        self.clean(c)

    def test_all_negative_stack(self):
        c, m, Y = self.check_columns(['FY1'], [{'name': 'A', 'values': [-5]}, {'name': 'B', 'values': [-2]}], {'stacked': True}, stacked=True)
        self.assertEqual([t['s'] for t in m['text'] if t['size'] == 10.5], ['-7'])

    def test_percent_stack_refuses_negatives(self):
        with self.assertRaises(rc.ChartError):
            rc.column_chart(['A'], [{'name': 'P', 'values': [8]}, {'name': 'N', 'values': [-2]}], {'percent': True})

    def test_series_without_roles_get_different_colors(self):
        c = rc.column_chart(['A', 'B'], [{'name': 'S%d' % j, 'values': [1 + j, 2]} for j in range(3)])
        fills = set(r['fill'] for r in sm.marks(c)['rect'] if r['tip'])
        self.assertEqual(len(fills), 3)
        with self.assertRaises(rc.ChartError):
            rc.column_chart(['A'], [{'name': 'S%d' % j, 'values': [1]} for j in range(9)])

    def test_highlight_lands_on_its_category(self):
        c = rc.column_chart(['A', 'B', 'C'], [{'name': 'V', 'values': [3, 4, 5]}], {'highlight': [1]})
        fills = [r['fill'] for r in sorted(sm.marks(c)['rect'], key=lambda r: r['x'])]
        self.assertEqual(fills, [rc.GREY, rc.BLUE, rc.GREY])

    def test_many_columns_never_overlap_and_too_many_are_refused(self):
        months = ['%d-%02d' % (2021 + i // 12, 1 + i % 12) for i in range(60)]
        c = rc.column_chart(months, [{'name': 'V', 'values': [1 + i % 7 for i in range(60)]}])
        rects = sorted([r for r in sm.marks(c)['rect'] if r['tip']], key=lambda r: r['x'])
        self.assertEqual(len(rects), 60)
        self.assertTrue(all(b['x'] >= a['x'] + a['w'] - 0.05 for a, b in zip(rects, rects[1:])))
        with self.assertRaises(rc.ChartError):
            rc.column_chart(months, [{'name': 'S%d' % j, 'values': [1] * 60, 'role': 'context'} for j in range(3)])

    def test_category_names_are_never_thinned(self):
        names = ['Walmart', 'Costco', 'Albertsons', 'Kroger', 'Target', 'Dollar General', 'Dollar Tree', "BJ's Wholesale", 'Amazon', 'Aldi', 'Lidl', 'Publix']
        c = rc.column_chart(names, [{'name': 'Margin', 'values': list(range(1, 13))}], {'fmt': '{:.0f}%'})
        texts = ' '.join(t['s'] for t in sm.marks(c)['text'])
        for n in names:
            self.assertIn(n, texts)
        self.clean(c)
        yrs = rc.column_chart(years(30, 1997), [{'name': 'V', 'values': list(range(30))}])
        shown = [t['s'] for t in sm.marks(yrs)['text'] if t['s'].startswith('FY')]
        self.assertLess(len(shown), 30)                              # years may thin: the axis is ordered

    def test_explicit_limits_that_cut_off_data_are_widened_with_a_note(self):
        c, m, Y = self.check_columns(['A', 'B'], [{'name': 'V', 'values': [60, 80]}], {'y_min': 50, 'y_max': 100, 'y_step': 10})
        self.assertTrue(c.notes)
        self.assertTrue(all(0 <= r['y'] and r['y'] + r['h'] <= m['h'] for r in m['rect']))
        c, m, Y = self.check_columns(['A', 'B'], [{'name': 'V', 'values': [60, 180]}], {'y_min': 0, 'y_max': 100, 'y_step': 20})
        self.assertTrue(c.notes)
        self.assertGreaterEqual(min(r['y'] for r in m['rect']), 0)

    def test_labels_all_that_cannot_fit_go_to_the_key(self):
        c = rc.column_chart(['C%d' % i for i in range(30)], [{'name': 'V', 'values': [1000.5 + 37 * i for i in range(30)]}],
                            {'labels': 'all', 'label_fmt': '{:,.0f}'})
        drawn = set(t['s'] for t in sm.marks(c)['text'])
        for i in range(30):
            v = rc.formatter('{:,.0f}')(1000.5 + 37 * i)
            self.assertTrue(v in drawn or any(v in k for k in c.key), v)
        self.clean(c)

    def test_forecast_divider_and_lighter_columns(self):
        c = rc.column_chart(years(6), [{'name': 'V', 'values': [1, 2, 3, 4, 5, 6]}], {'forecast_from': 4})
        m = sm.marks(c)
        rects = sorted([r for r in m['rect'] if r['tip']], key=lambda r: r['x'])
        div = [ln for ln in m['line'] if ln['dash'] == '3 3']
        self.assertEqual(len(div), 1)
        self.assertTrue(rects[3]['x'] + rects[3]['w'] < div[0]['x1'] < rects[4]['x'])
        self.assertEqual([r['opacity'] for r in rects[:4]], [None] * 4)
        self.assertTrue(all(r['opacity'] for r in rects[4:]))


class LineTests(Truth):
    def points(self, c, series):
        """Every finite value is drawn: a polyline vertex or a dot at (x, Y(v)) in the series color."""
        m = sm.marks(c)
        a, b = self.y_axis(m)
        hovers = {}
        for ci in m['circle']:
            if ci['fill'] == 'transparent':
                hovers[ci['tip']] = ci['cx']
        for s in series:
            col = s.get('color') or rc.ROLES.get(s.get('role') or '')
            for i, v in enumerate(s['values']):
                if v is None or v != v:
                    continue
                tips = [t for t in hovers if t.startswith('%s, ' % s['name']) and t.split(', ')[1].split(':')[0] == c.rows[i][0]]
                self.assertTrue(tips, (s['name'], i))
                x, y = hovers[tips[0]], a + b * v
                on_line = any(abs(px - x) < TOL and abs(py - y) < TOL for pl in m['poly'] if col is None or pl['stroke'] == col for px, py in pl['pts'])
                dot = any(abs(ci['cx'] - x) < TOL and abs(ci['cy'] - y) < TOL and ci['fill'] != 'transparent' for ci in m['circle'])
                self.assertTrue(on_line or dot, (s['name'], i, v))
        return m, a, b

    def test_negatives_gaps_and_end_label(self):
        series = [{'name': 'S', 'values': [3.0, -2.0, None, 4.0, 0.0, -1.5], 'role': 'subject'}]
        c = rc.line_chart(['Y%d' % i for i in range(6)], series, {'fmt': '{:.0f}'})
        m, a, b = self.points(c, series)
        self.assertEqual(len(m['poly']), 2)
        self.assertIn('S -2', [t['s'] for t in m['text']])
        self.clean(c)

    def test_isolated_values_are_drawn(self):
        series = [{'name': 'S', 'values': [1, None, 3, None, 5], 'role': 'subject'}]
        c = rc.line_chart(['A', 'B', 'C', 'D', 'E'], series)
        self.points(c, series)
        nan = [{'name': 'N', 'values': [1, float('nan'), 3, 4], 'role': 'subject'}]
        c = rc.line_chart(['A', 'B', 'C', 'D'], nan)
        self.assertNotIn('nan', str(c))
        self.points(c, nan)

    def test_infinite_values_and_bad_shapes_are_refused(self):
        with self.assertRaises(rc.ChartError):
            rc.line_chart(['A', 'B'], [{'name': 'S', 'values': [1, float('inf')]}])
        with self.assertRaises(rc.ChartError):
            rc.line_chart(['A', 'B'], [{'name': 'S', 'values': [1, 2, 3]}])
        for ff in (0, 4, 9):
            with self.assertRaises(rc.ChartError):
                rc.line_chart(['A', 'B', 'C', 'D'], [{'name': 'S', 'values': [1, 2, 3, 4]}], {'forecast_from': ff})

    def test_forecast_divider_sits_between_the_last_actual_and_first_forecast(self):
        series = [{'name': 'S', 'values': [1, 2, 3, 4, 5, 6], 'forecast_dash': True, 'role': 'subject'}]
        c = rc.line_chart(['Y%d' % i for i in range(6)], series, {'forecast_from': 4})
        m, a, b = self.points(c, series)
        xs = sorted(ci['cx'] for ci in m['circle'] if ci['fill'] == 'transparent')
        div = [ln for ln in m['line'] if ln['dash'] == '3 3']
        self.assertEqual(len(div), 1)
        self.assertAlmostEqual(div[0]['x1'], (xs[3] + xs[4]) / 2.0, delta=TOL)
        dashed = [pl for pl in m['poly'] if pl['dash'] == '6 4']
        self.assertEqual(len(dashed), 1)
        self.assertAlmostEqual(dashed[0]['pts'][0][0], xs[3], delta=TOL)

    def test_uneven_years_are_placed_by_year(self):
        c = rc.line_chart(['2010', '2011', '2015', '2025'], [{'name': 'S', 'values': [1, 2, 3, 4]}])
        pts = sm.marks(c)['poly'][0]['pts']
        x0, x1 = pts[0][0], pts[-1][0]
        self.assertEqual([round((p[0] - x0) / (x1 - x0), 3) for p in pts], [0.0, round(1 / 15.0, 3), round(5 / 15.0, 3), 1.0])

    def test_limits_honoured_alone_and_widened_when_they_cut_off_data(self):
        c = rc.line_chart(years(5), [{'name': 'S', 'values': [45, 50, 61, 70, 90]}], {'y_min': 40})
        ticks = sorted(t[1] for t in sm.y_ticks(sm.marks(c)))
        self.assertEqual(ticks[0], 40)
        c = rc.line_chart(years(5), [{'name': 'S', 'values': [5, 10, 31, 7, 9]}], {'y_min': 0, 'y_max': 14})
        self.assertTrue(c.notes)
        self.points(c, [{'name': 'S', 'values': [5, 10, 31, 7, 9]}])
        m = sm.marks(c)
        self.assertTrue(all(0 <= y <= m['h'] for pl in m['poly'] for _, y in pl['pts']))

    def test_crowded_and_long(self):
        series = [{'name': 'Company number %d with a long name' % i, 'values': [5 + 0.01 * i + 0.1 * math.sin(j + i) for j in range(15)],
                   'role': 'subject' if i == 0 else 'context'} for i in range(18)]
        c = rc.line_chart(years(15), series, {'fmt': '{:.1f}%'})
        self.points(c, series)
        self.clean(c)


class BarTests(Truth):
    def hbars(self, c, rows):
        m = sm.marks(c)
        bars = {b['tip'].split(':')[0]: b for b in m['bar']}
        zero = None
        lines = [ln for ln in m['line'] if abs(ln['x1'] - ln['x2']) < 0.01 and ln['stroke'] == rc.ZERO]
        if lines:
            zero = lines[0]['x1']
        drawn = [r for r in rows if r['value'] != 0]
        self.assertEqual(len(bars), len(drawn))
        if not drawn:
            return m, None, None
        if zero is None:
            zero = min(b['start'] for b in bars.values())
        unit = None
        for r in drawn:
            b = bars[r['label']]
            self.assertAlmostEqual(b['start'], zero, delta=TOL, msg=r['label'])
            u = (b['end'] - zero) / r['value']
            self.assertGreater(u, 0, r['label'])                    # negative values run left of zero
            unit = unit or u
            if abs(r['value'] * unit) > 2:
                self.assertAlmostEqual(u, unit, delta=0.01 * unit + TOL / abs(r['value']), msg=r['label'])
            self.assertTrue(0 <= b['x0'] and b['x1'] <= m['w'])
        return m, zero, unit

    def test_hbar_lengths_from_zero(self):
        rows = [{'label': 'A', 'value': 10}, {'label': 'B', 'value': 20, 'highlight': True}, {'label': 'C', 'value': -5}, {'label': 'D', 'value': 0}]
        c = rc.hbar_chart(rows, {'fmt': '{:.0f}'})
        m, zero, unit = self.hbars(c, rows)
        self.assertEqual([b['fill'] for b in m['bar'] if b['tip'].startswith('B:')], [rc.BLUE])
        self.assertEqual(sorted(t['s'] for t in m['text'] if t['s'] in ('10', '20', '-5', '0')), ['-5', '0', '10', '20'])
        self.clean(c)

    def test_hbar_all_zero_all_negative_and_short_x_max(self):
        c = rc.hbar_chart([{'label': 'Buybacks', 'value': 0}, {'label': 'Dividends', 'value': 0}])
        self.clean(c)
        rows = [{'label': 'A', 'value': -5}, {'label': 'B', 'value': -10}]
        self.hbars(rc.hbar_chart(rows), rows)
        rows = [{'label': 'A', 'value': 50}, {'label': 'B', 'value': 150}]
        c = rc.hbar_chart(rows, {'x_max': 100})
        self.assertTrue(c.notes)
        self.hbars(c, rows)

    def test_hbar_sort(self):
        c = rc.hbar_chart([{'label': 'A', 'value': 2}, {'label': 'B', 'value': 5}, {'label': 'C', 'value': 1}, {'label': 'D', 'value': 5}], {'sort': 'desc'})
        self.assertEqual([r[0] for r in c.rows], ['B', 'D', 'A', 'C'])
        drawn = [b['tip'].split(':')[0] for b in sorted(sm.marks(c)['bar'], key=lambda b: b['y'])]
        self.assertEqual(drawn, ['B', 'D', 'A', 'C'])

    def test_mini_bars_negative_all_negative_many_rows_long_names(self):
        for rows in ([{'label': 'Walmart', 'value': 12}, {'label': 'Peer', 'value': -6}],
                     [{'label': 'A', 'value': -5}, {'label': 'B', 'value': -10}],
                     [{'label': n, 'value': v} for n, v in (('Northwind', 9.2), ('Costco Wholesale Corporation', 22.1), ('Target', 14.0), ('Kroger', -2.0),
                                                            ('Dollar General', 6.1), ("BJ's Wholesale", 17.5), ('Albertsons', 5), ('Aldi', 7), ('Lidl', 8))],
                     [{'label': 'Zero', 'value': 0}, {'label': 'Also zero', 'value': 0}]):
            c = rc.mini_bars(rows, {'fmt': '{:.0f}%', 'ref': {'value': 4, 'label': 'Ref 4%'}})
            m, zero, unit = self.hbars(c, rows)
            for r in rows:
                self.assertIn('%.0f%%' % r['value'] if r['value'] else '0%', [t['s'] for t in m['text']])
            words = ' '.join(t['s'] for t in m['text'])
            for r in rows:
                for w in r['label'].split():
                    self.assertIn(w, words)
            self.clean(c)
        with self.assertRaises(rc.ChartError):
            rc.mini_bars([])

    def bar_ends_and_labels(self, c, rows, gap):
        """Each value label starts `gap` units past its bar's end (ends before it, for a bar left of zero), and the
        longest bar's label ends at the plot's right edge, W - 4: the scale is the one the canvas was sized for."""
        m, zero, unit = self.hbars(c, rows)
        bars = {b['tip'].split(':')[0]: b for b in m['bar']}
        rights = []
        for r in rows:
            if r['value'] == 0:
                continue
            b = bars[r['label']]
            t = [t for t in m['text'] if t['s'] == r['text'] and abs(t['y'] - (b['y'] + 12)) < 3]      # on the bar's row
            self.assertEqual(len(t), 1, (r['label'], [x['s'] for x in m['text']]))
            t = t[0]
            if r['value'] > 0:
                self.assertEqual(t['anchor'], 'start')
                self.assertAlmostEqual(t['x'] - b['end'], gap, delta=TOL, msg=r['label'])
                rights.append(rc.text_box(t['x'], t['y'], t['s'], t['size'], 'start', t['weight'])[2])
            else:
                self.assertEqual(t['anchor'], 'end')
                self.assertAlmostEqual(b['end'] - t['x'], gap, delta=TOL, msg=r['label'])
        self.assertAlmostEqual(max(rights), m['w'] - 4, delta=0.2)
        return m, zero, unit

    def test_hbar_bars_end_on_the_scale_their_labels_and_canvas_imply(self):
        rows = [{'label': 'A', 'value': 10, 'text': '10'}, {'label': 'B', 'value': 25, 'text': '25', 'highlight': True}, {'label': 'C', 'value': -5, 'text': '-5'},
                {'label': 'D', 'value': 3, 'text': '3'}]
        self.bar_ends_and_labels(rc.hbar_chart([dict(r) for r in rows], {'fmt': '{:.0f}'}), rows, 8)
        rows = [r for r in rows if r['value'] > 0]
        self.bar_ends_and_labels(rc.hbar_chart([dict(r) for r in rows], {'fmt': '{:.0f}'}), rows, 8)

    def test_mini_bars_lengths_from_zero_and_labels_at_their_ends(self):
        rows = [{'label': 'Walmart', 'value': 12, 'text': '12%'}, {'label': 'Costco', 'value': 4, 'text': '4%'}, {'label': 'Target', 'value': -3, 'text': '-3%'}]
        self.bar_ends_and_labels(rc.mini_bars([dict(r) for r in rows], {'fmt': '{:.0f}%'}), rows, 5)
        rows = rows[:2]
        c = rc.mini_bars([dict(r) for r in rows], {'fmt': '{:.0f}%'})
        m, zero, unit = self.bar_ends_and_labels(c, rows, 5)
        bars = sorted(m['bar'], key=lambda b: b['y'])
        self.assertAlmostEqual((bars[0]['end'] - zero) / (bars[1]['end'] - zero), 12 / 4.0, delta=0.02)

    def test_stacked_bars_shared_scale_and_negative_parts(self):
        rows = [{'label': 'Base', 'parts': [{'name': 'Cash flows', 'value': 120}, {'name': 'Dilution', 'value': -30}, {'name': 'Terminal', 'value': 210}], 'total': '$300B'},
                {'label': 'Other', 'parts': [{'name': 'Cash flows', 'value': 60}, {'name': 'Terminal', 'value': 90}]}]
        c = rc.stacked_bars(rows, {'fmt': '${:.0f}B'})
        m = sm.marks(c)
        segs = [r for r in m['rect'] if r['tip']]
        self.assertEqual(len(segs), 5)
        unit = None
        by_row = {}
        for s in segs:
            by_row.setdefault(round(s['y']), []).append(s)
        for (y, ss), r in zip(sorted(by_row.items()), rows):
            ss.sort(key=lambda s: s['x'])
            pos = [p for p in r['parts'] if p['value'] > 0]
            neg = [p for p in r['parts'] if p['value'] < 0]
            if neg:
                left = ss[0]
                self.assertTrue(left['tip'].startswith('Dilution'))
            for s in ss:
                p = next(p for p in r['parts'] if s['tip'].startswith(p['name'] + ':'))
                u = (s['w'] + 2) / abs(p['value'])
                unit = unit or u
                self.assertAlmostEqual(u, unit, delta=0.01 * unit)
            self.assertTrue(all(b['x'] >= a['x'] + a['w'] - 0.05 for a, b in zip(ss, ss[1:])))
        self.clean(c)
        with self.assertRaises(rc.ChartError):
            rc.stacked_bars([{'label': '', 'parts': [{'name': 'a', 'value': 8}, {'name': 'b', 'value': -2}]}], {'percent': True})
        rc.stacked_bars([{'label': '', 'parts': [{'name': 'a', 'value': 0}, {'name': 'b', 'value': 0}]}])

    def test_stacked_bar_segment_names_are_never_lost(self):
        parts = [{'name': 'Part number %d' % i, 'value': v} for i, v in enumerate([60, 20, 8, 5, 3, 2, 1, 0.5, 0.3, 0.2, 0.1, 0.1])]
        c = rc.stacked_bars([{'label': '', 'parts': parts}], {'fmt': '{:.1f}%', 'percent': True})
        texts = ' '.join(t['s'] for t in sm.marks(c)['text'])
        for p in parts:
            self.assertIn(p['name'], texts)
        self.clean(c)


class WaterfallTests(Truth):
    def test_spans_follow_the_running_total(self):
        items = [{'label': 'Start', 'value': 100, 'kind': 'total'}, {'label': 'Up', 'value': 30}, {'label': 'Down', 'value': -150},
                 {'label': 'Gap', 'value': 20, 'kind': 'gap'}, {'label': 'End', 'value': 0, 'kind': 'total'}]
        c = rc.waterfall(items, {'fmt': {'fmt': '{:.0f}', 'sign': 'parens'}})
        m = sm.marks(c)
        bars = {b['tip'].split(':')[0]: b for b in m['bar']}
        zero = [ln for ln in m['line'] if abs(ln['x1'] - ln['x2']) < 0.01 and ln['stroke'] == rc.ZERO][0]['x1']
        unit = (bars['Start']['end'] - zero) / 100.0
        run = 0.0
        for it in items:
            a, b = (0.0, it['value']) if it.get('kind') == 'total' else (run, run + it['value'])
            run = b
            if a == b:
                self.assertNotIn(it['label'], bars)
                continue
            bar = bars[it['label']]
            self.assertAlmostEqual(bar['start'], zero + unit * a, delta=TOL, msg=it['label'])
            self.assertAlmostEqual(bar['end'], zero + unit * b, delta=TOL, msg=it['label'])
        self.assertIn('100', [t['s'] for t in m['text']])         # a level carries no plus sign
        self.clean(c)

    def test_totals_must_add_up(self):
        with self.assertRaises(rc.ChartError):
            rc.waterfall([{'label': 'Start', 'value': 100, 'kind': 'total'}, {'label': 'Up', 'value': 10}, {'label': 'Down', 'value': -5},
                          {'label': 'End', 'value': 120, 'kind': 'total'}])
        rc.waterfall([{'label': 'Start', 'value': 100, 'kind': 'total'}, {'label': 'Up', 'value': 10}, {'label': 'New level', 'value': 120, 'kind': 'reset'}])

    def test_level_totals_unsigned_change_totals_signed(self):
        lv = rc.waterfall([{'label': 'Debt', 'value': 45, 'kind': 'total'}, {'label': 'Repaid', 'value': -5}, {'label': 'After', 'value': 40, 'kind': 'total'}],
                          {'fmt': 'usdB1_signed'})
        texts = [t['s'] for t in sm.marks(lv)['text']]
        self.assertIn('$45.0B', texts)
        self.assertIn('$40.0B', texts)
        self.assertIn('($5.0B)', texts)
        ch = rc.waterfall([{'label': 'Gross', 'value': 48}, {'label': 'Costs', 'value': -15}, {'label': 'Net change', 'value': 33, 'kind': 'total'}],
                          {'fmt': 'bp_signed'})
        self.assertIn('+33 bp', [t['s'] for t in sm.marks(ch)['text']])

    def test_tolerance_at_its_boundary(self):
        # Half a unit of the total format's last decimal per step: '{:,.1f}' gives 0.05 a step, so two steps allow 0.1.
        steps = [{'label': 'Start', 'value': 100, 'kind': 'total'}, {'label': 'Up', 'value': 10}, {'label': 'Down', 'value': -5}]
        for end in (105.09, 104.91):
            rc.waterfall(steps + [{'label': 'End', 'value': end, 'kind': 'total'}])
        for end in (105.11, 104.89, 106):
            with self.assertRaises(rc.ChartError):
                rc.waterfall(steps + [{'label': 'End', 'value': end, 'kind': 'total'}])
        # A whole-number format allows half a unit a step: three steps allow 1.5.
        steps = [{'label': 'Start', 'value': 50, 'kind': 'total'}, {'label': 'A', 'value': 3}, {'label': 'B', 'value': -2}, {'label': 'C', 'value': 4}]
        fmt = {'fmt': {'fmt': '{:.0f}', 'sign': 'parens'}}
        rc.waterfall(steps + [{'label': 'End', 'value': 56.4, 'kind': 'total'}], fmt)
        rc.waterfall(steps + [{'label': 'End', 'value': 53.6, 'kind': 'total'}], fmt)
        for end in (56.6, 53.4):
            with self.assertRaises(rc.ChartError):
                rc.waterfall(steps + [{'label': 'End', 'value': end, 'kind': 'total'}], fmt)

    def test_limits_that_cut_off_zero_are_widened_and_zero_data_draws(self):
        c = rc.waterfall([{'label': 'Start', 'value': 100, 'kind': 'total'}, {'label': 'Up', 'value': 10}, {'label': 'End', 'value': 110, 'kind': 'total'}],
                         {'x_min': 80})
        self.assertTrue(c.notes)
        m = sm.marks(c)
        self.assertTrue(all(b['x0'] >= 0 for b in m['bar']))
        self.clean(c)
        rc.waterfall([{'label': 'A', 'value': 0, 'kind': 'total'}, {'label': 'B', 'value': 0}])


class PointTests(Truth):
    def test_dot_pairs_on_the_axis(self):
        rows = [{'label': 'A', 'start': -4, 'end': 6}, {'label': 'B', 'start': 10, 'end': 10, 'highlight': True}]
        c = rc.dot_pair_chart(rows, {'fmt': '{:.0f}', 'change_fmt': '{:+.0f}'})
        m = sm.marks(c)
        a, b = self.axis_exact(sm.x_ticks_vertical(m), direction='right')
        for ci in m['circle']:
            if ci['tip']:
                v = float(ci['tip'].rsplit(': ', 1)[1])
                self.assertAlmostEqual(ci['cx'], a + b * v, delta=TOL)
        self.assertIn('+10', [t['s'] for t in m['text']])
        self.assertIn('0', [t['s'] for t in m['text'] if t['x'] > m['w'] - 60])
        self.clean(c)

    def test_scatter_positions_on_both_axes(self):
        pts = [{'label': 'Walmart', 'x': 13, 'y': 37, 'highlight': True}, {'label': 'Costco', 'x': 26, 'y': 40}, {'label': 'Kroger', 'x': -3, 'y': -2}]
        c = rc.scatter(pts, {'x_fmt': '{:.0f}%', 'y_fmt': '{:.0f}x'})
        m = sm.marks(c)
        ay, by = self.y_axis(m)
        xt = [(t['s'], rc.label_value(t['s']), t['x']) for t in m['text'] if t['anchor'] == 'middle' and t['s'].endswith('%') and t['size'] == 11]
        ax, bx = self.axis_exact(xt, direction='right')
        for p in pts:
            ci = [c_ for c_ in m['circle'] if (c_['tip'] or '').startswith(p['label'] + ':')][0]
            self.assertAlmostEqual(ci['cx'], ax + bx * p['x'], delta=TOL)
            self.assertAlmostEqual(ci['cy'], ay + by * p['y'], delta=TOL)
        self.assertEqual([c_['fill'] for c_ in m['circle'] if (c_['tip'] or '').startswith('Walmart')], [rc.BLUE])

    def test_scatter_both_axes_run_the_right_way_and_paths_stay_inside(self):
        pts = [{'label': 'Low', 'x': 1, 'y': 1}, {'label': 'High', 'x': 4, 'y': 9}]
        c = rc.scatter(pts, {'paths': [{'points': [(1, 1), (30, 40)]}]})
        m = sm.marks(c)
        ay, by = self.y_axis(m)
        xt = [(t['s'], rc.label_value(t['s']), t['x']) for t in m['text'] if t['anchor'] == 'middle' and t['size'] == 11 and rc.label_value(t['s']) is not None]
        ax, bx = self.axis_exact(xt, direction='right')
        lo = [c_ for c_ in m['circle'] if (c_['tip'] or '').startswith('Low:')][0]
        hi = [c_ for c_ in m['circle'] if (c_['tip'] or '').startswith('High:')][0]
        self.assertLess(hi['cy'], lo['cy'])                      # the higher value sits higher
        self.assertGreater(hi['cx'], lo['cx'])
        path = [p for p in m['poly'] if p['stroke'] == rc.BLUE][0]
        self.assertTrue(all(0 <= x <= m['w'] and 0 <= y <= m['h'] for x, y in path['pts']), path['pts'])
        for (x, y), (vx, vy) in zip(path['pts'], [(1, 1), (30, 40)]):
            self.assertAlmostEqual(x, ax + bx * vx, delta=TOL)
            self.assertAlmostEqual(y, ay + by * vy, delta=TOL)

    def test_crowded_scatter_names_every_point(self):
        pts = [{'label': 'Company %d' % i, 'x': 10 + 0.2 * (i % 4), 'y': 20 + 0.15 * (i // 4)} for i in range(13)]
        c = rc.scatter(pts, {'x_fmt': '{:.1f}%', 'y_fmt': '{:.1f}x'})
        texts = [t['s'] for t in sm.marks(c)['text']]
        for p in pts:
            self.assertTrue(p['label'] in texts or any(k.split(' (')[0].endswith(p['label']) for k in c.key), p['label'])
        self.assertEqual(len(c.dropped), len(c.key))
        self.clean(c)


class SmallTests(Truth):
    def test_mini_line_points_gaps_isolated_values_and_grid(self):
        series = [{'name': 'S', 'values': [4, None, 6, 7, None, 2], 'role': 'subject'}]
        c = rc.mini_line(['FY1', 'FY6'], series, {'grid': [0, 5, 10, 50], 'y_min': 0, 'y_max': 10, 'fmt': '{:.0f}%'})
        m = sm.marks(c)
        ticks = sm.y_ticks(m)
        self.assertEqual(sorted(t[1] for t in ticks), [0, 5, 10])        # a gridline outside the range is left out
        a, b = self.axis_exact(ticks, direction='up')
        ys = [round(y, 1) for pl in m['poly'] for _, y in pl['pts']] + [round(ci['cy'], 1) for ci in m['circle']]
        for v in (4, 6, 7, 2):
            self.assertTrue(any(abs(y - (a + b * v)) < TOL for y in ys), v)
        self.assertEqual(len(m['poly']), 1)
        self.clean(c)

    def test_mini_line_vertices_follow_the_values_from_the_panel_bottom_to_its_top(self):
        vals = [3, 7, 1, 5, 9, 2]
        c = rc.mini_line(['FY1', 'FY6'], [{'name': 'S', 'values': vals, 'role': 'subject'}], {'fmt': '{:.0f}'})
        m = sm.marks(c)
        pts = m['poly'][0]['pts']
        self.assertEqual(len(pts), len(vals))
        base = [ln for ln in m['line'] if ln['stroke'] == rc.ZERO and abs(ln['y1'] - ln['y2']) < 0.01][0]['y1']
        for i in range(len(vals)):
            for j in range(len(vals)):
                if vals[i] > vals[j]:
                    self.assertLess(pts[i][1], pts[j][1], (vals[i], vals[j]))
        self.assertAlmostEqual(pts[vals.index(min(vals))][1], base, delta=TOL)     # the lowest value on the panel's floor
        self.assertAlmostEqual(pts[vals.index(max(vals))][1], 10, delta=TOL)       # the highest at the top of the panel
        # proportional in between
        k = (pts[vals.index(min(vals))][1] - pts[vals.index(max(vals))][1]) / float(max(vals) - min(vals))
        for (x, y), v in zip(pts, vals):
            self.assertAlmostEqual(y, base - k * (v - min(vals)), delta=TOL)

    def test_heat_grid_tint_deepens_with_the_value(self):
        vals = [[5, 1, 9], [3, 7, 2]]
        h = rc.heat_grid(['a', 'b'], ['x', 'y', 'z'], vals, {'fmt': '{:.0f}'})
        cells = re.findall(r'background:#([0-9a-f]{6})">(?:<strong>)?([^<]+)<', str(h))
        self.assertEqual(len(cells), 6)

        def lum(hexc):
            r, g, b = (int(hexc[i:i + 2], 16) for i in (0, 2, 4))
            return 0.2126 * r + 0.7152 * g + 0.0722 * b
        by_value = sorted((float(v), lum(c)) for c, v in cells)
        self.assertTrue(all(b[1] < a[1] for a, b in zip(by_value, by_value[1:])), by_value)   # higher values are darker

    def test_shared_range_is_widened_for_a_panel_beyond_it(self):
        panels = [{'title': 'P%d' % i, 'x_labels': ['A', 'B'], 'series': [{'name': 'S', 'values': [1, 2 + 10 * i]}]} for i in range(3)]
        g = rc.small_multiples(panels, {'shared_scale': True, 'y_min': 0, 'y_max': 12})
        self.assertTrue(g.notes)
        for p in g.panels:
            m = sm.marks(p)
            self.assertTrue(all(0 <= y <= m['h'] for pl in m['poly'] for _, y in pl['pts']))
            self.clean(p)

    def test_heat_grid_shapes(self):
        with self.assertRaises(rc.ChartError):
            rc.heat_grid(['r1', 'r2'], ['a', 'b', 'c'], [[1, 2, 3], [4, 5]])
        with self.assertRaises(rc.ChartError):
            rc.heat_grid(['r1', 'r2'], ['a', 'b'], [[1, 2], [3, 4], [5, 6]])
        h = rc.heat_grid(['r1'], ['a', 'b'], [[1, float('nan')]])
        self.assertEqual(h.rows, [['r1', '1', '']])

    def test_redraw_for_a_phone_keeps_the_data(self):
        c = rc.line_chart(years(15), [{'name': 'Revenue', 'values': [100 + 4 * i for i in range(15)], 'role': 'subject'}], {'fmt': '{:.0f}'})
        p = c.redraw(width=rc.PHONE_WIDTH)
        self.assertEqual(p.width, rc.PHONE_WIDTH)
        self.assertEqual(p.rows, c.rows)
        self.assertNotEqual(p.uid, c.uid)
        self.clean(p)



class ReviewThreeTruth(Truth):
    """The third review's surviving chart mutations: an end label beside its own line's last value (M03), stacked bars
    that widen an x_max that would cut a bar (M07), and a scatter key that states each point's own x and y (M10)."""

    def test_each_end_label_sits_at_its_lines_last_value(self):
        series = [{'name': 'High', 'values': [10, 30, 50], 'role': 'subject'}, {'name': 'Middle', 'values': [5, 20, 30], 'role': 'contrast'},
                  {'name': 'Low', 'values': [1, 2, 4], 'role': 'context'}]
        for c in (rc.line_chart(['A', 'B', 'C'], series, {'fmt': '{:.0f}'}), rc.line_chart(['A', 'B', 'C'], series, {'fmt': '{:.0f}'}).redraw(width=rc.PHONE_WIDTH)):
            m = sm.marks(c)
            a, b = self.y_axis(m)
            for s in series:
                label = [t for t in m['text'] if t['s'] == '%s %d' % (s['name'], s['values'][-1])]
                self.assertEqual(len(label), 1, s['name'])
                end = a + b * s['values'][-1]
                self.assertAlmostEqual(label[0]['y'] - 4, end, delta=1.0)          # the baseline sits 4 units below the point it names
                line = [pl for pl in m['poly'] if pl['stroke'] == rc.ROLES[s['role']]][0]
                self.assertAlmostEqual(line['pts'][-1][1], end, delta=TOL)
                self.assertGreater(label[0]['x'], line['pts'][-1][0])

    def test_stacked_bars_widen_an_x_max_that_cuts_a_bar(self):
        rows = [{'label': 'A', 'parts': [{'name': 'P', 'value': 30}, {'name': 'Q', 'value': 50}]}, {'label': 'B', 'parts': [{'name': 'P', 'value': 20}]}]
        c = rc.stacked_bars(rows, {'x_max': 50})
        self.assertTrue(any('x_max 50' in n for n in c.notes), c.notes)
        rects = [r for r in sm.marks(c)['rect'] if r['tip']]
        self.assertTrue(all(0 <= r['x'] and r['x'] + r['w'] <= c.width for r in rects))
        unit = [(r['w'] + 2) / float(r['tip'].rsplit(': ', 1)[1]) for r in rects]   # each segment drawn 2 units short, for the white gap
        self.assertLess(max(unit) - min(unit), 0.02 * max(unit), unit)
        whole = rc.stacked_bars(rows, {'x_max': 100})
        self.assertEqual(whole.notes, [])

    def test_the_scatter_key_states_each_points_own_values(self):
        pts = [{'label': 'Company number %d' % i, 'x': 1 + 0.01 * i, 'y': 20 + i, 'tip': 't'} for i in range(12)]
        c = rc.scatter(pts, {'x_fmt': '{:.2f}x', 'y_fmt': '{:.0f}%'})
        self.assertTrue(c.key)
        by = {p['label']: p for p in pts}
        for entry in c.key:
            m = re.match(r'^(?:\d+ )?(Company number \d+) \((.*), (.*)\)$', entry)
            self.assertTrue(m, entry)
            p = by[m.group(1)]
            self.assertEqual((m.group(2), m.group(3)), ('%.2fx' % p['x'], '%d%%' % p['y']), entry)
        for row in c.rows:
            p = by[row[0]]
            self.assertEqual(row[1:], ['%.2fx' % p['x'], '%d%%' % p['y']])



class EndLabelTests(Truth):
    """Review render-4, MAJOR 1: an end label stays level with its own line's end, or a leader joins them."""

    def labels(self, chart, series, spec=None, mini=False):
        import chart_geometry as cg
        labs = cg.end_labels(chart, series, spec, mini)
        for lab in labs:
            self.assertIsNotNone(lab['dist'], lab)
            self.assertTrue(lab['dist'] <= cg.END_DISTANCE or lab['joined'], lab)
        return labs

    def test_lines_that_end_on_one_value_are_labelled_in_the_order_they_arrive(self):
        """Five series end at 10%, arriving from 30, 20, 10, 0 and -10 (given in another order): the labels run down the
        column in the order the lines come in, so the top label names the line that arrives from the top."""
        arrive = {'C': 10.0, 'A': 30.0, 'E': -10.0, 'B': 20.0, 'D': 0.0}
        series = [{'name': 'Company %s' % k, 'values': [v, v, 10.0]} for k, v in arrive.items()]
        for width in (640, rc.PHONE_WIDTH):
            chart = rc.line_chart(['FY2024', 'FY2025', 'FY2026'], series, {'fmt': '{:.0f}%', 'value_fmt': '{:.1f}%', 'width': width})
            labs = sorted(self.labels(chart, series, {'fmt': '{:.0f}%'}), key=lambda lab: lab['centre'])
            self.assertEqual([lab['text'].split()[1] for lab in labs], ['A', 'B', 'C', 'D', 'E'], width)
            self.assertGreaterEqual(sum(lab['joined'] for lab in labs), 4, width)

    def test_close_ends_get_leaders_and_a_hidden_end_dot_shows_as_a_ring(self):
        """Eight close series (the review's L05): every label is level with its end or joined to it; a dot that a later dot
        would hide is drawn as a ring around it."""
        series = [{'name': 'Series %d' % k, 'values': [float(k), 0.4 + 0.9 * k]} for k in range(8)]
        for width in (640, rc.PHONE_WIDTH):
            chart = rc.line_chart(['2025', '2026'], series, {'width': width, 'value_fmt': '{:.1f}'})
            self.assertEqual(len(self.labels(chart, series)), 8)
            self.clean(chart)
        same = [{'name': 'Base', 'values': [1, 5], 'role': 'subject'}, {'name': 'Peer', 'values': [3, 5], 'role': 'context'}]
        chart = rc.line_chart(['2025', '2026'], same, {'y_min': 0, 'y_max': 6})
        rings = re.findall(r'<circle cx="([\d.]+)" cy="([\d.]+)" r="([\d.]+)" fill="none" stroke="(#[0-9a-f]+)"', str(chart))
        self.assertEqual(len(rings), 1, rings)
        self.assertEqual(rings[0][3], rc.GREY)                # the context line is drawn first, so its dot is the ring
        self.assertGreater(float(rings[0][2]), 4.0)
        self.clean(chart)

    def test_a_reference_label_moved_off_its_line_is_joined_to_it(self):
        series = [{'name': 'Base case', 'values': [20, 31.5], 'role': 'subject'}, {'name': 'Pessimistic', 'values': [20, 25.2], 'role': 'context'}]
        spec = {'fmt': '{:.0f}%', 'value_fmt': '{:.1f}%', 'refs': [{'value': 32.7, 'label': 'The price, 15% at August 2021 rates 32.7%'},
                                                                 {'value': 28.7, 'label': 'Highest reported, 2025: 28.7%'}]}
        for width in (640, rc.PHONE_WIDTH):
            chart = rc.line_chart(['2025', '2035'], series, dict(spec, width=width))
            labs = self.labels(chart, series, spec)
            self.assertEqual(sorted(lab['owner'] for lab in labs), ['ref', 'ref', 'series', 'series'])
            self.clean(chart)

    def test_mini_line_labels_spread_apart_keep_their_leaders_and_the_panel(self):
        series = [{'name': 'Walmart', 'values': [4.0, 5.1], 'color': '#c9caca'}, {'name': 'Costco Wholesale', 'values': [3.0, 5.0], 'role': 'dark'}]
        chart = rc.mini_line(['14 years earlier', 'Latest year'], series, {'grid': [0, 4, 8], 'fmt': '{:.0f}%', 'value_fmt': '{:.1f}%', 'y_min': 0, 'y_max': 8})
        labs = self.labels(chart, series, {'grid': [0, 4, 8], 'fmt': '{:.0f}%'}, mini=True)
        self.assertEqual(len(labs), 2)
        self.assertTrue(any(lab['joined'] for lab in labs))
        self.clean(chart)

    def test_leaders_keep_the_twelve_unit_gutter(self):
        series = [{'name': 'Alpha', 'values': [8.0, 10.1], 'role': 'subject'}, {'name': 'Bravo', 'values': [6.0, 10.0], 'role': 'context'}]
        for width in (640, rc.PHONE_WIDTH):
            chart = rc.line_chart(['2025', '2026'], series, {'width': width, 'value_fmt': '{:.1f}'})
            self.assertTrue(any(lab['joined'] for lab in self.labels(chart, series)), width)
            m = sm.marks(chart)
            end_x = max(px for pl in m['poly'] for px, _ in pl['pts'])
            end_texts = [t for t in m['text'] if t['x'] > end_x and t['anchor'] == 'start' and t['fill'] == rc.INK]
            self.assertEqual(len(end_texts), 2)
            for t in end_texts:
                self.assertGreaterEqual(t['x'] - end_x, 20.0, (width, t))
            self.clean(chart)

    def test_arrival_order_looks_past_equal_penultimate_values(self):
        series = [{'name': 'Below', 'values': [0.0, 10.0, 10.0]}, {'name': 'Above', 'values': [20.0, 10.0, 10.0]}]
        for width in (640, rc.PHONE_WIDTH):
            chart = rc.line_chart(['FY2024', 'FY2025', 'FY2026'], series, {'fmt': '{:.0f}%', 'value_fmt': '{:.1f}%', 'width': width})
            labs = sorted(self.labels(chart, series, {'fmt': '{:.0f}%'}), key=lambda lab: lab['centre'])
            self.assertEqual([lab['text'].split()[0] for lab in labs], ['Above', 'Below'], width)
            self.clean(chart)

    def test_three_lines_on_one_end_show_three_distinct_radii(self):
        series = [{'name': 'Context', 'values': [1.0, 5.0], 'role': 'context'},
                  {'name': 'Contrast', 'values': [3.0, 5.0], 'role': 'contrast'},
                  {'name': 'Subject', 'values': [4.0, 5.0], 'role': 'subject'}]
        chart = rc.line_chart(['2025', '2026'], series, {'y_min': 0, 'y_max': 6})
        m = sm.marks(chart)
        end_x = max(px for pl in m['poly'] for px, _ in pl['pts'])
        radii = {round(c['r'], 2) for c in m['circle'] if c['fill'] != 'transparent' and abs(c['cx'] - end_x) < 0.5}
        self.assertEqual(radii, {4.0, 5.5, 7.0})
        self.clean(chart)

    def test_mini_panel_with_leaders_widens_column_to_keep_forty_units(self):
        series = [{'name': 'A', 'values': [2.0, 5.05], 'role': 'subject'}, {'name': 'B', 'values': [4.0, 5.0], 'role': 'context'}]
        chart = rc.mini_line(['FY20', 'FY26'], series, {'y_min': 0, 'y_max': 8, 'value_fmt': '{:.1f}'})
        self.assertTrue(any(lab['joined'] for lab in self.labels(chart, series, mini=True)))
        m = sm.marks(chart)
        end_x = max(px for pl in m['poly'] for px, _ in pl['pts'])
        end_texts = [t for t in m['text'] if t['x'] > end_x and t['anchor'] == 'start' and t['fill'] == rc.INK]
        self.assertEqual(len(end_texts), 2)
        for t in end_texts:
            self.assertGreaterEqual(chart.width - t['x'], 40.0, t)
        self.clean(chart)

    def test_reference_leader_starts_with_series_leaders_and_never_crosses(self):
        import chart_geometry as cg
        series = [{'name': 'Base case', 'values': [30.0, 35.1], 'role': 'subject'},
                  {'name': 'Optimistic', 'values': [30.0, 38.0], 'role': 'contrast'},
                  {'name': 'Pessimistic', 'values': [30.0, 29.0], 'role': 'context'}]
        spec = {'fmt': '{:.0f}%', 'value_fmt': '{:.1f}%',
                'refs': [{'value': 36.2, 'label': 'The price, 15% at August 2021 rates 36.2%'},
                         {'value': 35.3, 'label': 'Highest reported, FY2012: 35.3%'}]}
        for width in (640, rc.PHONE_WIDTH):
            chart = rc.line_chart(['FY2025', 'FY2035'], series, dict(spec, width=width))
            labs = self.labels(chart, series, spec)
            self.assertTrue(any(lab['owner'] == 'ref' and lab['joined'] for lab in labs), width)
            self.assertTrue(any(lab['owner'] == 'series' and lab['joined'] for lab in labs), width)
            _, lines, _ = cg._attrs(chart)
            xr = max(max(ln[0], ln[2]) for ln in lines if ln[4] in cg.BACKGROUND and abs(ln[1] - ln[3]) < 0.01)
            leaders = [ln for ln in lines if ln[4] == rc.GREY and ln[5] < 1.0]
            self.assertGreaterEqual(len(leaders), 2, width)
            for ln in leaders:
                self.assertAlmostEqual(ln[0], xr + 5.0, delta=0.15, msg=(width, ln))
            for idx, a in enumerate(leaders):
                for b in leaders[idx + 1:]:
                    if abs(a[1] - b[1]) > 0.01:
                        self.assertGreater((a[1] - b[1]) * (a[3] - b[3]), 0.0, (width, a, b))
            self.clean(chart)


class BoundaryTests(unittest.TestCase):
    """Review render-4, MINOR 11: a direct test at each boundary its mutants moved without a test noticing."""

    def test_an_explicit_tick_the_format_cannot_state_gains_decimals(self):
        """Ticks of a third: '0.33' does not state 1/3 (it is off by a hundredth of the step), so the axis format gains
        decimals until it does, to a part in a million of the step."""
        thirds = [0, 1 / 3.0, 2 / 3.0, 1]
        self.assertFalse(rc.states_exactly(rc.formatter('{:.2f}'), thirds, 1 / 3.0))
        f = rc.tick_formatter('{:.2f}', thirds, 1 / 3.0)
        self.assertGreaterEqual(len(f(1 / 3.0).split('.')[1]), 6, f(1 / 3.0))
        self.assertTrue(rc.states_exactly(rc.formatter('{:.2f}'), [0, 0.25, 0.5], 0.25))
        self.assertEqual(rc.tick_formatter('{:.2f}', [0, 0.25, 0.5], 0.25)(0.25), '0.25')

    def test_the_final_check_catches_a_near_overlap(self):
        """Labels drawn by hand, past placement, two units into each other or one unit into a bar: collisions() reports
        each, and finish() refuses the chart."""
        cv = rc._Canvas(300, 100, 'probe')
        w = rc.text_width('AAAA', 12)
        cv.text(10, 50, 'AAAA', 12)
        cv.text(10 + w - 2.0, 50, 'BBBB', 12)
        self.assertIn(('overlap', 'AAAA', 'BBBB'), cv.collisions())
        cv = rc._Canvas(300, 100, 'probe')
        box = cv.text(10, 50, 'CCCC', 12)
        cv.rect(box[2] - 1.0, box[3] - 1.0, 40, 30, rc.BLUE)
        self.assertIn(('on a mark', 'CCCC'), cv.collisions())
        with self.assertRaises(rc.ChartError):
            cv.finish(['', 'x'], [['a', '1']], 'probe')

    def test_a_mini_line_y_min_that_would_cut_data_is_widened(self):
        chart = rc.mini_line(['a', 'b', 'c'], [{'name': 's', 'values': [1.0, 5.0, 3.0]}], {'y_min': 3})
        self.assertTrue([n for n in chart.notes if 'would cut off' in n], chart.notes)
        floor = max(float(y) for y in re.findall(r'<line x1="[\d.]+" y1="([\d.]+)" x2="[\d.]+" y2="\1" stroke="%s"' % rc.ZERO, str(chart)))
        pts = [float(p.split(',')[1]) for p in re.search(r'<polyline points="([^"]+)"', str(chart)).group(1).split()]
        self.assertLessEqual(max(pts), floor + 0.05)

    def test_a_stack_total_one_unit_of_its_last_decimal_off_is_refused(self):
        parts = [{'name': 'x', 'value': 3.0}, {'name': 'y', 'value': 4.5}]
        rc.stacked_bars([{'label': 'A', 'parts': parts, 'total': '$7.5B'}], {'fmt': '${:,.1f}B'})
        with self.assertRaises(rc.ChartError):
            rc.stacked_bars([{'label': 'A', 'parts': parts, 'total': '$7.6B'}], {'fmt': '${:,.1f}B'})
        near = [{'name': 'x', 'value': 3.0}, {'name': 'y', 'value': 4.54}]        # 7.54 prints 7.5: within half a unit
        rc.stacked_bars([{'label': 'A', 'parts': near, 'total': '$7.5B'}], {'fmt': '${:,.1f}B'})

    def test_a_grid_cell_at_the_threshold_is_bold(self):
        grid = rc.heat_grid(['a'], ['x', 'y', 'z'], [[38, 37.99, 39]], {'threshold': 38, 'fmt': '{:.2f}'})
        self.assertIn('<strong>38.00</strong>', grid)
        self.assertIn('<strong>39.00</strong>', grid)
        self.assertNotIn('<strong>37.99</strong>', grid)

    def test_an_infinite_value_is_refused_by_every_primitive(self):
        inf = float('inf')
        calls = [lambda: rc.hbar_chart([{'label': 'a', 'value': inf}, {'label': 'b', 'value': 1}]),
                 lambda: rc.waterfall([{'label': 'a', 'value': 1, 'kind': 'total'}, {'label': 'b', 'value': inf}]),
                 lambda: rc.column_chart(['a', 'b'], [{'name': 's', 'values': [1, -inf]}]),
                 lambda: rc.line_chart(['a', 'b'], [{'name': 's', 'values': [1, inf]}]),
                 lambda: rc.stacked_bars([{'label': 'A', 'parts': [{'name': 'x', 'value': inf}]}]),
                 lambda: rc.dot_pair_chart([{'label': 'a', 'start': 1, 'end': inf}]),
                 lambda: rc.scatter([{'label': 'a', 'x': inf, 'y': 1}, {'label': 'b', 'x': 1, 'y': 2}]),
                 lambda: rc.mini_bars([{'label': 'a', 'value': inf}]),
                 lambda: rc.mini_line(['a', 'b'], [{'name': 's', 'values': [1, inf]}])]
        for k, call in enumerate(calls):
            with self.assertRaises(rc.ChartError, msg=k):
                call()


class MinorFourTests(Truth):
    """Review render-4, chart minors: ticks that stop short of the data, unchecked indices, wide scripts, a marker beside
    the axis, and a note without a dot."""

    def test_given_ticks_short_of_the_data_are_carried_on(self):
        chart = rc.line_chart(['a', 'b', 'c'], [{'name': 's', 'values': [1, 12, 5]}], {'y_ticks': [0, 2, 4, 6]})
        self.assertTrue([n for n in chart.notes if 'stop short of the data' in n], chart.notes)
        labels = re.findall(r'text-anchor="end">([\d.]+)</text>', str(chart))
        self.assertIn('12', labels)                          # a labelled gridline at or above the highest value
        col = rc.column_chart(['a', 'b'], [{'name': 's', 'values': [5, 50]}], {'y_ticks': [0, 10, 20]})
        self.assertIn('50', re.findall(r'text-anchor="end">([\d.]+)</text>', str(col)))
        with self.assertRaises(rc.ChartError):
            rc.line_chart(['a', 'b'], [{'name': 's', 'values': [1, 12]}], {'y_ticks': [0, 1, 5]})
        self.clean(chart)
        self.clean(col)

    def test_indices_and_spots_are_checked(self):
        line = lambda spec: rc.line_chart(['a', 'b', 'c'], [{'name': 's', 'values': [1, 2, 3]}], spec)
        for bad in ({'annotations': [{'x': 3, 'y': 1, 'text': 'late'}]}, {'annotations': [{'x': -1, 'y': 1, 'text': 'where'}]},
                    {'annotations': [{'x': 1.5, 'y': 1, 'text': 'half'}]}, {'refs': [{'value': 2, 'label': 'r', 'at': 5}]}):
            with self.assertRaises(rc.ChartError, msg=bad):
                line(bad)
        self.clean(line({'annotations': [{'x': 2, 'y': 3, 'text': 'last', 'dot': True}], 'refs': [{'value': 2, 'label': 'r', 'at': 0}]}))
        with self.assertRaises(rc.ChartError):
            rc.scatter([{'label': 'a', 'x': 1, 'y': 2, 'label_pos': 'sideways'}, {'label': 'b', 'x': 2, 'y': 3}])
        with self.assertRaises(rc.ChartError):
            rc.scatter([{'label': 'a', 'x': 1, 'y': 2}, {'label': 'b', 'x': 2, 'y': 3}], {'curves': [{'points': [(1, 'two')]}]})

    def test_wide_scripts_count_a_full_em(self):
        self.assertAlmostEqual(rc.text_width('阿里巴巴', 10), 4 * 10 * rc.WIDTH_FACTOR)
        self.assertGreater(rc.text_width('🚀', 10), 10 * rc.WIDTH_FACTOR)
        self.assertAlmostEqual(rc.text_width('é', 10), rc.text_width('e', 10))

    def test_a_numbered_marker_never_sits_left_of_the_value_axis(self):
        pts = [{'label': 'Same %d' % k, 'x': 2, 'y': 3} for k in range(5)] + [{'label': 'Apart', 'x': 8, 'y': 1}]   # the review's P02
        chart = rc.scatter(pts, {})
        left = min(float(x) for x in re.findall(r'<line x1="([\d.]+)" y1="[\d.]+" x2="[\d.]+" y2="[\d.]+" stroke="%s"' % rc.GRID, str(chart)))
        for x, anchor, t in re.findall(r'<text x="([\d.]+)" y="[\d.]+" font-size="11" fill="#363737" text-anchor="(\w+)" font-weight="600">(\d+)</text>', str(chart)):
            box = rc.text_box(float(x), 0, t, 11, anchor, 600)
            self.assertGreaterEqual(box[0], left - 0.01, (t, box))
        self.clean(chart)

    def test_a_note_without_a_dot_marks_its_point_and_stays_on_its_x(self):
        series = [{'name': 'A', 'values': [50, 40, 42, 45]}, {'name': 'B', 'values': [30, 31, 35, 38]}]
        chart = rc.line_chart(['FY2012', 'FY2013', 'FY2014', 'FY2015'], series, {'annotations': [{'x': 1, 'y': 55, 'text': 'Basis change'}],
                                                                                'y_min': 0, 'y_max': 60})
        tick = re.search(r'<line x1="([\d.]+)" y1="([\d.]+)" x2="\1" y2="([\d.]+)" stroke="%s" stroke-width="1"/>' % rc.MUTED, str(chart))
        self.assertIsNotNone(tick)
        note = re.search(r'<text x="([\d.]+)" y="[\d.]+" font-size="11.5" fill="#363737" text-anchor="(\w+)">Basis change</text>', str(chart))
        self.assertEqual((note.group(1), note.group(2)), (tick.group(1), 'middle'))
        self.clean(chart)

if __name__ == '__main__':
    unittest.main()
