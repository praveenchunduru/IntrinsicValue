"""Offline checks of the reading copy using synthetic operating-company traces."""
import copy
import math
import re
import unittest
from xml.etree import ElementTree

from investmentideas.initiation_charts import render


def fixture():
    years = ['2018', '2019', '2021', '2022', '2023', '2024']
    series = dict(values=dict(zip(years, [.12, .15, .20, .21, .24, .275])), unit='fraction',
                  dates={y: y + '-12-31' for y in years}, sources=['S3'],
                  missing_years=['2016', '2017', '2020'], basis_breaks=['2023'])
    changes = dict(volume=-8, pricing=4, tax=-2)
    trace = dict(history=dict(operating_margin=series),
                 cruxes=[dict(case=case, delta=d, currency='EUR') for case, d in changes.items()])
    result = dict(currency='EUR', valuation_date='2025-01-31', scenarios=dict(base=dict(per_share_value=50)),
                  counterfactuals={case: dict(per_share_value=50+d) for case, d in changes.items()})
    sections = [dict(title='Volume & mix', metric='operating_margin', case='volume'),
                dict(title='Pricing holds', case='pricing'), dict(title='Lower tax', case='tax')]
    rows = ['| Dispute | Change per share vs base |', '|---|---:|']
    rows.extend(f"| {s['title']} | EUR {changes[s['case']]:+,.2f} |" for s in sections)
    body = '# A decision\n\n' + '\n'.join(rows)
    body += '\n\n' + '\n\n'.join('## ' + s['title'] + '\n\nText.' for s in sections)
    return body, trace, result, sections


class InitiationCharts(unittest.TestCase):
    def test_table_enhanced_once_and_signed_bars_to_same_scale(self):
        args = fixture()
        before = copy.deepcopy(args)
        page = render(*args)
        self.assertEqual(args, before)
        self.assertEqual(page, render(*args))
        self.assertTrue(page.startswith('<!doctype html>'))
        self.assertIn('break-inside:avoid', page)
        opening = page.split('<h2')[0]
        self.assertEqual(opening.count('<table'), 1)
        self.assertIn('href="#volume-mix">Volume &amp; mix</a>', opening)
        self.assertIn('EUR +4.00', opening)
        self.assertIn('EUR -8.00', opening)
        bars = [ElementTree.fromstring(s).find('rect') for s in re.findall('<svg.*?</svg>', opening)]
        self.assertEqual([(float(b.get('x')), float(b.get('width'))) for b in bars],
                         [(0, 100), (100, 50), (75, 25)])

    def test_history_is_local_dated_and_discontinuous(self):
        page = render(*fixture())
        block = page.split('<h2 id="volume-mix">')[1].split('<h2')[0]
        self.assertIn('FY 2024 · 27.5%', block)
        self.assertIn('6 of 9 fiscal years observed', block)
        self.assertIn('2016–2017, 2020', block)
        self.assertIn('changed in 2023. [S3]', block)
        self.assertEqual(block.count('<polyline'), 3)
        self.assertEqual(page.count('class="iv-plot"'), 1)
        self.assertLess(block.index('<figure'), block.index('<p>Text.'))
        svg = ElementTree.fromstring(re.search('<svg.*?</svg>', block)[0])
        self.assertEqual(svg.get('role'), 'img')
        self.assertIn('FY 2024 ending 2024-12-31, 27.5%.', svg.find('{*}desc').text)
        self.assertIn('FY 2020, unavailable.', svg.find('{*}desc').text)

    def test_heading_not_position_and_repeated_metric_ids(self):
        body, trace, result, sections = fixture()
        sections[-1]['metric'] = sections[0]['metric']
        sections[1]['title'] = 'Unmatched section'
        sections[1]['metric'] = sections[0]['metric']
        page = render(body, trace, result, sections[::-1])
        self.assertEqual(page.count('class="iv-plot"'), 2)
        ids = re.findall(r' id="([^"]+)"', page)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertNotIn('Unmatched section', page)

    def test_missing_wrong_and_future_values_never_become_observations(self):
        body, trace, result, sections = fixture()
        series = trace['history']['operating_margin']
        for value in (None, True, '0.5', math.nan, math.inf, 10**500):
            with self.subTest(value=value):
                series['values']['2024'] = value
                series['dates']['2023'] = '2025-02-01'
                page = render(body, trace, result, sections)
                self.assertIn('FY 2022 · 21.0%', page)
                self.assertIn('2023–2024', page)
        series['values'] = {'2024': False}
        self.assertNotIn('class="iv-plot"', render(body, trace, result, sections))

    def test_currency_scaling_and_wrong_units(self):
        body, trace, result, sections = fixture()
        sections[0]['metric'] = 'acquisitions'
        series = trace['history']['acquisitions'] = dict(values={'2023': 0, '2024': 12500000}, unit='EUR')
        page = render(body, trace, result, sections)
        self.assertIn('Acquisitions · EUR millions', page)
        self.assertIn('FY 2024 · 12.5', page)
        series['unit'] = 'USD'
        self.assertNotIn('class="iv-plot"', render(body, trace, result, sections))

    def test_escaping_and_invalid_bar_data(self):
        body, trace, result, sections = fixture()
        title = 'Use <script>alert(1)</script> & "values"'
        sections[0]['title'] = title
        trace['history']['operating_margin']['sources'].append('<img src="x">')
        trace['cruxes'][1]['case'] = '<script>bad</script>'
        trace['cruxes'][2]['delta'] = True
        page = render('# Test\n\n## ' + title, trace, result, sections)
        self.assertNotIn('<script', page)
        self.assertNotIn('<img', page)
        self.assertIn('Content-Security-Policy', page)
        self.assertIn('&lt;script&gt;', page)
        self.assertEqual(page.count('<rect'), 1)
        result['counterfactuals']['volume']['per_share_value'] = 49
        self.assertNotIn('<rect', render(body, trace, result, sections))
        self.assertNotIn('<svg', render(body, {}, {}, []))
