"""Golden test against the hand-built Walmart v3.6 prototype: the same exhibits, numbers, titles and chart labels.

The prototype drew its charts with bespoke code; report_charts draws them from the data the prototype
recorded. Geometry may differ (collisions fixed, legends replaced by direct labels); the data and the
words may not, except where report_golden.DIFFERENCES says why.
"""
import unittest

from investmentideas import report_charts as rc
from investmentideas import report_html as rh

import report_golden as g
import svg_marks as sm


class GoldenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fix, cls.expected, cls.skeleton = g.load()
        cls.exhibits = g.exhibits(cls.fix)
        cls.page = rh.render_report(cls.skeleton, cls.exhibits, tiles=cls.fix['tiles'], excel='Walmart-model.xlsx',
                                    appendix=g.build_appendix(cls.fix), kicker='Valuation research')
        figs = g.figures(cls.page)
        cls.new_ex = [f for f in figs if f['number']]
        cls.new_app = [f for f in figs if not f['number']]

    def test_formats_reproduce_the_prototype_strings(self):
        checked = 0
        for key, f in g.FMT.items():
            call = self.fix['charts'][key]['calls'][0]
            pairs = [(call.get('fmt') or {}, f[0])]
            if len(f) > 1:
                pairs.append((call.get('lab_fmt') or {}, f[1]))
            if len(f) > 2 and f[2]:
                pairs.append((call.get('total_fmt') or {}, f[2]))
            for samples, spec in pairs:
                fmt = rc.formatter(spec)
                for v, s in samples.items():
                    self.assertEqual(fmt(float(v)), s, (key, v))
                    checked += 1
        self.assertGreater(checked, 300)

    def test_same_exhibits_in_the_same_order(self):
        exp = self.expected['exhibits']
        self.assertEqual(len(self.new_ex), len(exp))
        self.assertEqual(len(exp), 62)
        for e, n in zip(exp, self.new_ex):
            for field in ('number', 'title', 'subtitle', 'source'):
                self.assertEqual(n[field], e[field], (e['number'], field))
            if e['cells']:
                self.assertEqual(n['cells'], e['cells'], e['number'])
            self.assertEqual('chart' in n['classes'], 'chart' in e['classes'], e['number'])
        self.assertEqual(self.page.problems, [])

    def test_financial_appendix(self):
        exp = self.expected['appendix']
        self.assertEqual(len(self.new_app), len(exp))
        for e, n in zip(exp, self.new_app):
            self.assertEqual((n['title'], n['source'], n['cells']), (e['title'], e['source'], e['cells']))
        self.assertIn('Model checks at the time of printing: 71 tests read OK', self.page)

    def test_key_figure_tiles(self):
        for value, label, note in self.expected['tiles']:
            self.assertIn('<div class="tv">%s</div><div class="tl">%s</div>' % (value, label), self.page)

    def test_charts_carry_the_prototype_labels(self):
        by_key = {e['key']: (e, n) for e, n in zip(self.expected['exhibits'], self.new_ex) if (e.get('placeholder') or '').startswith('chart:')}
        self.assertEqual(len(by_key), 41)
        total = exact = 0
        for key, (e, n) in by_key.items():
            old = self.fix['charts'][key]['texts']
            new = n['texts'] + n['mini_titles']
            new_nums = g.numbers(new + n['tips'])
            for t in old:
                total += 1
                if t in new:
                    exact += 1
                    continue
                nums = g.numbers([t])
                if nums and all(x in new_nums for x in nums):
                    continue                        # the same numbers, worded or wrapped differently
                self.assertIn(t, g.DIFFERENCES.get(key, {}), 'chart %s lost the label %r' % (key, t))
        self.assertGreaterEqual(exact / float(total), 0.95)

    def test_charts_carry_the_prototype_data_points(self):
        by_key = {e['key']: n for e, n in zip(self.expected['exhibits'], self.new_ex) if (e.get('placeholder') or '').startswith('chart:')}
        for key, n in by_key.items():
            if key in g.TOOLTIP_DIFFERENCES:
                continue
            have = set(g.numbers(n['texts'] + n['tips'] + n['mini_titles']))
            chart = self.exhibits[key]
            parts = [chart] if chart.kind == 'svg' else chart.panels
            for p in parts:
                have |= set(g.numbers([str(c) for r in p.rows for c in r]))
            missing = sorted(set(x for x in g.numbers(self.fix['charts'][key]['titles']) if x not in have))
            self.assertEqual(missing, [], key)

    def test_every_axis_states_its_gridlines(self):
        checked = 0
        for key, c in self.exhibits.items():
            if not isinstance(c, rc.Chart):
                continue
            for p in ([c] if c.kind == 'svg' else c.__dict__.get('panels', [])):
                m = sm.marks(p)
                for t in (sm.y_ticks(m), sm.x_ticks_vertical(m)):
                    if len(t) >= 2:
                        self.assertLess(sm.axis(t)[2], 0.15, (key, [x[0] for x in t]))
                        self.assertEqual(len(set(x[0] for x in t)), len(t), key)
                        checked += 1
        self.assertGreaterEqual(checked, 25)

    def test_no_walmart_chart_has_a_collision(self):
        for key, c in self.exhibits.items():
            if isinstance(c, rc.Chart) and (c.kind == 'svg' or c.__dict__.get('panels')):
                self.assertEqual(g.collisions(c), [], key)
                for p in ([c] if c.kind == 'svg' else c.panels):
                    self.assertEqual(p.dropped, [], key)


if __name__ == '__main__':
    unittest.main()
