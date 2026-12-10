"""The findings of the fifth exhibit review (review-exhibits-5.md), each held as a rule that fails on c78d1e2.

B1 a lease interest with no stated rate is n.a. with its reason, never 0.0; B2 each line of a two-line table keeps its own
years; M1 a gap printed beside its ends is the difference of the ends as printed; M2 a grid that shows one column shows the
base case's terminal growth; m1/m2 no figure prints finer than its table, in any unit or scale, even when a writer asks for
more; m3 to m8 the remaining minors. Fixtures: fixtures/exhibits/<TICKER>.json.
"""
import copy
import itertools
import json
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from investmentideas import exhibits, roic  # noqa: E402
import test_exhibits_review3 as r3  # noqa: E402
import test_exhibits_review4 as r4  # noqa: E402

TICKERS = r3.TICKERS
every_record, catalog, records = r3.every_record, r3.catalog, r3.records


def planted(ticker, edit, cases=False):
    data = records(ticker)
    edit(data)
    return exhibits.catalog(exhibits.Inputs(**data), cases=cases)


def candidates():
    for ticker, record in every_record():
        for item in exhibits.candidate_claims(record):
            yield ticker, record, item


# ---------------------------------------------------------------- B1
class LeaseInterestWithoutARate(unittest.TestCase):
    def year(self, end, **extra):
        row = {'fiscal_year_end': end, 'revenue': 1000, 'operating_income': 200, 'income_tax_expense': 40, 'pretax_income': 190, 'net_income': 150}
        row.update(extra)
        return row

    def test_roic_stores_no_interest_where_the_rate_is_missing(self):
        rows, _ = roic.history([self.year('2023-12-31', operating_lease_liability=100), self.year('2024-12-31', operating_lease_liability=140)])
        for item in rows:
            self.assertIsNone(item['operating_lease_interest'])
            self.assertIn('no operating lease discount rate', item['operating_lease_interest_reason'])
        # EBITA adds nothing either way, so no ROIC moves.
        self.assertEqual(rows[-1]['ebita'], 200)

    def test_roic_stores_a_true_zero_where_there_is_no_liability_and_a_figure_where_there_is_a_rate(self):
        rows, _ = roic.history([self.year('2023-12-31', operating_lease_liability=0), self.year('2024-12-31', operating_lease_liability=0, operating_lease_rate=.05)])
        self.assertEqual([item['operating_lease_interest'] for item in rows], [0.0, 0.0])
        rows, _ = roic.history([self.year('2023-12-31', operating_lease_liability=100),
                                self.year('2024-12-31', operating_lease_liability=140, operating_lease_rate=.05)])
        self.assertAlmostEqual(rows[-1]['operating_lease_interest'], 6)
        self.assertIsNone(rows[-1]['operating_lease_interest_reason'])

    def plant_apple(self, data):
        for company in data['peers']['companies']:
            if company['ticker'] == 'AAPL':
                company['history']['rows'][-1]['operating_lease_interest'] = 0.0      # what an older run stored
                company.setdefault('figures', {})['operating_lease_liabilities'] = {'value': 12.9e9}

    def test_a_stored_zero_beside_a_lease_liability_prints_na_with_its_reason_and_no_claim_rests_on_it(self):
        cat = planted('AAPL', self.plant_apple)
        record = cat['peer_economics']
        column = record.data['columns'].index('Operating lease interest ($B)')
        row = next(r for r in record.data['rows'] if 'Apple' in str(r[0]))
        self.assertTrue(str(row[column]).startswith('n.a.: '), row[column])
        self.assertNotRegex(str(row[column]), r'\b0\.0\b')
        self.assertFalse([f for f in record.facts if f['id'].startswith('apple_operating_lease_interest')])
        for item in exhibits.candidate_claims(record):
            self.assertNotRegex(item['text'], r"Apple's operating lease interest")

    def test_no_lease_interest_cell_is_zero_where_the_company_carries_a_lease_liability(self):
        for ticker in TICKERS:
            data = records(ticker)
            inputs = exhibits.Inputs(**data)
            liability = {inputs.peer_name(c['ticker']): ((c.get('figures') or {}).get('operating_lease_liabilities') or {}).get('value')
                         for c in data['peers']['companies']}
            record = catalog(ticker)['peer_economics']
            column = record.data['columns'].index('Operating lease interest ($B)')
            for row in record.data['rows'][:-1]:
                name = str(row[0]).strip('*')
                if re.fullmatch(r'\**0\.0\**', str(row[column])):
                    self.assertFalse((liability.get(name) or 0) > 0, (ticker, row))


# ---------------------------------------------------------------- B2
class EachLineKeepsItsYears(unittest.TestCase):
    def cells(self, record):
        return {r[0]: r[1:] for r in record.data['rows']}

    def test_alphabets_capital_expenditure_keeps_its_figures_where_only_depreciation_is_missing(self):
        record = catalog('GOOGL')['capex_depreciation']
        cells = self.cells(record)
        for year in range(2014, 2021):
            capex, depreciation = cells[str(year)]
            self.assertRegex(capex, r'^\d+\.\d+%$', year)
            self.assertEqual(depreciation, 'n.a.')
        self.assertIn('no depreciation and amortization figure for 2014 to 2020', record.subtitle)
        self.assertNotIn('no capital expenditure', record.subtitle)
        self.assertNotIn('no figure for', record.subtitle)
        records_ = [f for f in record.facts if f['kind'] == 'extreme' and f['metric'] == 'capital expenditure as a share of revenue']
        self.assertTrue(records_)
        for f in records_:
            self.assertFalse(f.get('missing'), f)       # capital expenditure has every year

    def test_deleting_one_lines_years_leaves_the_other_lines_cells_and_facts_unchanged(self):
        base = catalog('WMT')['capex_depreciation']
        for deleted, kept, name in (('depreciation_amortization', 0, 'depreciation and amortization'), ('capital_expenditure', 1, 'capital expenditure')):
            def edit(data):
                values = data['history']['annual']['lines'][deleted]['values']
                for y in ('2018', '2019', '2020'):
                    values.pop(y, None)
            record = planted('WMT', edit)['capex_depreciation']
            before, after = self.cells(base), self.cells(record)
            for year, cells in before.items():
                self.assertEqual(after[year][kept], cells[kept], (deleted, year))
            self.assertEqual([after[y][1 - kept] for y in ('FY2018', 'FY2019', 'FY2020')], ['n.a.'] * 3)
            self.assertIn(f'no {name} figure for FY2018 to FY2020', record.subtitle)
            kept_name = 'capital expenditure' if kept == 0 else 'depreciation and amortization'
            self.assertNotIn(f'no {kept_name} figure', record.subtitle)
            line = 'capital expenditure as a share of revenue' if kept == 0 else 'depreciation and amortization as a share of revenue'
            self.assertEqual([f['value'] for f in base.facts if f['kind'] == 'change' and f['metric'] == line],
                             [f['value'] for f in record.facts if f['kind'] == 'change' and f['metric'] == line])

    def test_the_same_rule_holds_for_revenue_and_operating_profit_and_for_the_three_margin_lines(self):
        base = catalog('WMT')
        def drop(line):
            def edit(data):
                data['history']['annual']['lines'][line]['values'].pop('2019', None)
            return edit
        record = planted('WMT', drop('operating_income'))['revenue_profit_indexed']
        cells = {r[0]: r[1:] for r in record.data['rows']}
        self.assertEqual(cells['FY2019'][1], 'n.a.')
        self.assertNotEqual(cells['FY2019'][0], 'n.a.')                      # revenue keeps its year
        self.assertIn('no operating profit figure for FY2019', record.subtitle)
        self.assertNotIn('no revenue figure', record.subtitle)
        record = planted('WMT', drop('operating_income'))['margin_structure']
        cells = {r[0]: r[1:] for r in record.data['rows']}
        self.assertNotEqual(cells['FY2019'][0], 'n.a.')                      # the gross margin needs no operating income
        self.assertEqual(cells['FY2019'][1:], ['n.a.', 'n.a.'])
        self.assertIn('no operating expenses and operating margin figure for FY2019', record.subtitle)
        self.assertNotIn('gross margin figure', record.subtitle)
        before = {r[0]: r[1] for r in base['margin_structure'].data['rows']}
        self.assertEqual({r[0]: r[1] for r in record.data['rows'] if r[0] != 'FY2019'}, {k: v for k, v in before.items() if k != 'FY2019'})


# ---------------------------------------------------------------- M1
FIG = re.compile(r'(negative )?\$?\d[\d,]*(?:\.\d+)?(?:T|B|M|%|x| points?| bp)?(?![\w.])')


def gap_and_ends(text):
    """(gap, end, end) as printed, for a sentence of the gap shapes ("X of A is G above its B", "G above ..., at A against B")."""
    m = re.search(r'((?:negative )?\$?\d[\d,]*(?:\.\d+)?(?:T|B|M|%|x| points?| bp)?) (?:above|below)\b', text)
    if not m or re.search(r'\$100\b', text):
        return None
    gap = m.group(1)
    rest = [f.group(0) for f in FIG.finditer(text) if f.start() != m.start(1) and not re.fullmatch(r'(FY)?\d{4}', f.group(0))]
    rest = [t for t in rest if value_of(t) is not None and not re.search(r'point', t)]
    if len(rest) != 2:
        return None
    return gap, rest[0], rest[1]


SCALE = {'T': 1e12, 'B': 1e9, 'M': 1e6, 'K': 1e3, '%': .01, 'x': 1.0, ' bp': 1e-4}


def value_of(token):
    """What a reader takes a printed figure to be (the test's own reading, apart from the package's)."""
    m = re.fullmatch(r'(negative )?\$?(\d[\d,]*(?:\.\d+)?)(T|B|M|K|%|x| bp| points?)?', token.strip())
    if not m:
        return None
    suffix = m.group(3) or ''
    return float(m.group(2).replace(',', '')) * SCALE.get(suffix, .01 if suffix.strip().startswith('point') else 1.0) * (-1 if m.group(1) else 1)


def subtracts(gap, a, b):
    """The gap as printed is what a reader gets by subtracting the two ends as printed."""
    g, x, y = value_of(gap), value_of(a), value_of(b)
    return None not in (g, x, y) and abs(abs(x - y) - g) <= 1e-9 * max(abs(x), abs(y), abs(g))


def divides(gap, a, b):
    g, x, y = value_of(gap), value_of(a), value_of(b)
    places = len(gap.split('.')[1].rstrip('%')) if '.' in gap else 0
    return None not in (g, x, y) and round(abs(x / y - 1) * 100, places) == round(g * 100, places) and abs(round(abs(x / y - 1) * 100, places + 3) - round(abs(x / y - 1) * 100, places)) < 0.5 * 10 ** -places


class AGapIsTheDifferenceOfItsEnds(unittest.TestCase):
    def test_the_reviewers_examples(self):
        wmt = catalog('WMT')['scenarios']
        facts = [f for f in wmt.facts if f['kind'] == 'level' and f.get('unit') == 'usd_per_share' and f['metric'] == 'value per share']
        self.assertGreaterEqual(len(facts), 3)
        for a, b in itertools.permutations(facts[:3], 2):
            title = exhibits.compose_title(wmt, {'type': 'gap', 'facts': [a['id'], b['id']]})
            if not title.ok:
                continue
            for variant in range(title.variants):
                text = exhibits.compose_title(wmt, {'type': 'gap', 'facts': [a['id'], b['id']], 'variant': variant}).text
                parts = gap_and_ends(text)
                if parts:
                    self.assertTrue(subtracts(*parts), text)

    def test_no_candidate_gap_prints_a_gap_that_is_not_the_difference_of_its_ends(self):
        count, bad = 0, []
        for ticker, record, item in candidates():
            if item['claim']['type'] != 'gap':
                continue
            by = {f['id']: f for f in record.facts}
            a, b = (by[i] for i in item['claim']['facts'])
            parts = gap_and_ends(item['text'])
            if not parts or a['unit'] not in ('pct', 'usd', 'usd_per_share', 'usdB'):
                continue
            count += 1
            if not subtracts(*parts):
                bad.append((ticker, record.key, item['text']))
        self.assertEqual(bad, [])
        self.assertGreater(count, 300)

    def test_a_relative_gap_agrees_with_its_printed_ends(self):
        count, bad = 0, []
        for ticker, record, item in candidates():
            if item['claim']['type'] != 'gap':
                continue
            by = {f['id']: f for f in record.facts}
            a, _ = (by[i] for i in item['claim']['facts'])
            m = re.search(r'(\d+%) (?:above|below)', item['text'])
            if a['unit'] not in ('x', 'ratio') or not m:
                continue
            ends = [t for t in re.findall(r'\d+(?:\.\d+)?x', item['text'])]
            if len(ends) == 2:
                count += 1
                if not divides(m.group(1), *ends):
                    bad.append((ticker, record.key, item['text']))
        self.assertEqual(bad, [])
        self.assertGreater(count, 5)

    def test_the_arithmetic_check_itself(self):
        self.assertTrue(exhibits.gap_agrees('$15', '$21', '$36'))
        self.assertFalse(exhibits.gap_agrees('$14', '$21', '$36'))
        self.assertFalse(exhibits.gap_agrees('$836.8B', '$2.7T', '$3.5T'))
        self.assertTrue(exhibits.gap_agrees('0.2 points', '3.7%', '3.5%'))
        self.assertFalse(exhibits.gap_agrees('0.2 points', '3.7%', '3.6%'))
        self.assertFalse(exhibits.relative_agrees('41%', '0.4x', '0.7x'))
        self.assertTrue(exhibits.relative_agrees('43%', '0.4x', '0.7x'))


# ---------------------------------------------------------------- M2
class TheGridKeepsTheBaseCasesGrowth(unittest.TestCase):
    def test_a_flat_grid_is_headed_by_the_base_cases_terminal_growth(self):
        flat = 0
        for ticker in TICKERS:
            record = catalog(ticker)['wacc_growth_grid']
            data = records(ticker)
            growth = data['valuation']['scenarios']['base']['terminal_growth']
            heads = [str(h) for h in record.data['columns'][1:]]
            if len(heads) == 1:
                flat += 1
                self.assertEqual(heads, [f'Terminal growth {growth * 100:.2f}%'], ticker)
                for f in record.facts:
                    self.assertTrue(any(f'{growth * 100:.2f}%' in c for c in f['conditions']), (ticker, f['id'], f['conditions']))
            else:
                self.assertIn(f'Terminal growth {growth * 100:.2f}%', heads, ticker)
        self.assertGreaterEqual(flat, 1)

    def test_a_stated_growth_is_the_column_the_flat_grid_keeps_and_a_growth_off_the_grid_names_no_rate(self):
        def stated(growth):
            def edit(data):
                data['valuation']['scenarios']['base']['terminal_growth'] = growth
            return edit
        row = records('WMT')['valuation']['sensitivity']
        grid = sorted({r['terminal_growth'] for r in row if r.get('terminal_growth') is not None})
        for column in grid:
            record = planted('WMT', stated(column))['wacc_growth_grid']
            if len(record.data['columns']) == 2:
                self.assertEqual(str(record.data['columns'][1]), f'Terminal growth {column * 100:.2f}%')
        record = planted('WMT', stated(0.031))['wacc_growth_grid']
        if len(record.data['columns']) == 2:
            self.assertEqual(str(record.data['columns'][1]), 'Any terminal growth')
            for f in record.facts:
                self.assertFalse([c for c in f['conditions'] if 'terminal growth of' in c], f['conditions'])


# ---------------------------------------------------------------- m1 and m2: no figure finer than its table
CLASS_SCALE = {'T': 1e12, 'B': 1e9, 'M': 1e6, 'K': 1e3, '%': .01, 'x': 1.0, ' bp': 1e-4}


def printed_resolution(token):
    """The smallest step a printed figure shows, in raw units: $713.2B is 1e8, 4.2% is 1e-3, $4.18 is 0.01."""
    m = re.match(r'(?:negative )?\$?(\d[\d,]*)(?:\.(\d+))?(T|B|M|K|%|x| bp| points?)?', token)
    decimals = len(m.group(2) or '')
    suffix = (m.group(3) or '')
    scale = CLASS_SCALE.get(suffix, .01 if suffix.strip().startswith('point') else 1.0)
    return scale * 10 ** -decimals


def table_resolution(record, value):
    """The finest step any table cell or chart label of the exhibit prints ``value`` at (a per-$100 amount as the percent too);
    None when no cell holds it. Scale and decimals come from the cell's own format, so $B columns with no suffix count."""
    best = None
    for cell in record.cells:
        name = cell.get('format')
        if not name or name not in exhibits.FORMATS or not isinstance(cell.get('value'), (int, float)):
            continue
        scale, spec = exhibits.FORMATS[name]
        found = re.search(r'\.(\d)f', spec['fmt'])
        step = 10 ** -(int(found.group(1)) if found else 0) / scale
        for raw, res in ((cell['value'], step), (cell['value'] * 100, step * 100)):
            if abs(raw - value) <= 1e-9 * max(1.0, abs(value)):
                best = res if best is None else min(best, res)
    return best


def finer_than_the_table(record, fact_ids, text):
    by = {f['id']: f for f in record.facts}
    out = []
    for fid in fact_ids:
        f = by[fid]
        for key in ('value', 'start', 'end'):
            v = f.get(key)
            if not isinstance(v, (int, float)) or isinstance(v, bool) or f.get('delta') or f.get('unit') not in ('pct', 'usd', 'usd_per_share', 'x', 'ratio'):
                continue
            table = table_resolution(record, float(v))
            if table is None:
                continue
            for m in FIG.finditer(text):
                token = m.group(0)
                printed = value_of(token)
                step = printed_resolution(token)
                if printed is not None and abs(abs(printed) - abs(float(v))) <= 0.5 * step * 1.0001 and step < table * 0.999:
                    out.append((token, f'{fid}: the table prints it at {table:g}'))
    return out


class NoFigureFinerThanItsTable(unittest.TestCase):
    def test_the_check_compares_across_units_and_scales(self):
        wmt = catalog('WMT')
        cost = wmt['cost_per_100']
        f = next(x for x in cost.facts if x['id'] == 'walmart_operating_profit_per_100_of_revenue_fy2026')
        self.assertEqual(finer_than_the_table(cost, [f['id']], 'Walmart earned $4.18 per $100'), [('$4.18', f'{f["id"]}: the table prints it at 0.1')])
        self.assertEqual(finer_than_the_table(cost, [f['id']], 'Walmart earned $4.2 per $100'), [])
        peers = wmt['peer_economics']
        g = next(x for x in peers.facts if x['id'] == 'walmart_revenue_latest_fiscal_year')
        self.assertTrue(finer_than_the_table(peers, [g['id']], 'Revenue was $713.2B'))
        self.assertEqual(finer_than_the_table(peers, [g['id']], 'Revenue was $713B'), [])

    def test_no_candidate_claim_prints_a_figure_finer_than_its_table(self):
        count, bad = 0, []
        for ticker, record, item in candidates():
            count += 1
            bad += [(ticker, record.key, why, item['text']) for why in finer_than_the_table(record, item['claim']['facts'], item['text'])]
        self.assertEqual(bad, [])
        self.assertGreater(count, 4000)

    def test_a_writers_explicit_precision_never_prints_finer_than_the_table(self):
        count, bad = 0, []
        for ticker, record in every_record():
            for f in record.facts:
                if f['kind'] != 'level' or f.get('delta') or f.get('measure') not in ('level', 'share') or not f.get('noun'):
                    continue
                for kind in ('level', 'share'):
                    for p in (2, 1):
                        claim = {'type': kind, 'facts': [f['id']], 'precision': p}
                        title = exhibits.compose_title(record, claim)
                        if not title.ok:
                            continue
                        count += 1
                        bad += [(ticker, record.key, why, title.text) for why in finer_than_the_table(record, [f['id']], title.text)]
        self.assertEqual(bad, [])
        self.assertGreater(count, 500)

    def test_the_reviewers_examples(self):
        wmt = catalog('WMT')
        cost = wmt['cost_per_100']
        title = exhibits.compose_title(cost, {'type': 'level', 'facts': ['walmart_operating_profit_per_100_of_revenue_fy2026']})
        self.assertEqual(title.text, "In FY2026, Walmart's operating profit per $100 of revenue was $4.2")
        shares = wmt['segment_shares']
        f = next(x for x in shares.facts if x['id'] == 'walmart_u_s_share_of_sales_fy2026')
        title = exhibits.compose_title(shares, {'type': 'share', 'facts': [f['id']], 'precision': 2})
        self.assertIn('68%', title.text)          # the bars label it 68% (review 8): a precision of two decimals is cut back to the label
        self.assertNotIn('68.4', title.text)
        peers = wmt['peer_economics']
        title = exhibits.compose_title(peers, {'type': 'level', 'facts': ['walmart_revenue_latest_fiscal_year']})
        self.assertIn('$713B', title.text)
        lease = next((x for x in peers.facts if x['id'].endswith('operating_lease_interest_latest_fiscal_year')), None)
        if lease:
            self.assertRegex(exhibits.compose_title(peers, {'type': 'level', 'facts': [lease['id']]}).text, r'\$\d+\.\dB')


# ---------------------------------------------------------------- the remaining minors
class Minors(unittest.TestCase):
    def test_m3_the_grids_row_labels_say_higher_or_lower_never_a_minus_sign(self):
        grid = catalog('MSFT')['wacc_growth_grid']
        labels = [str(r[0]) for r in grid.data['rows']]
        self.assertTrue(any('1 point lower' in l for l in labels) and any('1 point higher' in l for l in labels), labels)
        self.assertFalse([l for l in labels if re.search(r'\(-|\(\+', l)])

    def test_m4_no_exhibit_text_holds_an_em_dash(self):
        bad = []
        for ticker, record in every_record():
            for row in list(record.data.get('rows') or []) + [record.data.get('columns') or []]:
                bad += [(ticker, record.key, str(c)) for c in row if '—' in (c.text() if hasattr(c, 'text') else str(c))]
            for text in (record.subtitle, record.source):
                if '—' in text:
                    bad.append((ticker, record.key, text))
        self.assertEqual(bad, [])

    def test_m5_a_plural_line_takes_a_plural_verb_in_every_template(self):
        bad = []
        for ticker, record, item in candidates():
            if re.search(r"\b(products|services|products and services) (accounts|grows|rises|falls|holds|is unchanged|is level)\b", item['text']):
                bad.append((ticker, record.key, item['text']))
        self.assertEqual(bad, [])
        aapl = catalog('AAPL')
        texts = [i['text'] for r in aapl.available() for i in exhibits.candidate_claims(r)]
        self.assertTrue([t for t in texts if re.search(r'\b(products|services) (account for|grow)\b', t)], 'no plural line was told')

    def test_m6_a_condition_with_its_own_comma_is_closed_before_the_verb(self):
        wmt = catalog('WMT')['scenarios']
        price = next(f for f in wmt.facts if f.get('noun') == 'share price')
        value = next(f for f in wmt.facts if f.get('noun') in exhibits.PRICE_LINES and f.get('unit') == 'usd_per_share')
        for kind in ('compare', 'gap'):
            for text in r3.sentences(wmt, {'type': kind, 'facts': [value['id'], price['id']]})[1]:
                self.assertNotRegex(text, r'case, on the standard method at [A-Za-z0-9 ]+ rates (is|are|was|were)\b', text)
                self.assertRegex(text, r'rates, (is|are|was|were) ', text)

    def test_m7_without_a_scope_result_the_issuer_kind_decides_before_the_sic(self):
        def edit(data):
            for record in (data['history'], *[c for c in data['peers']['companies'] if c['ticker'] == 'WMT']):
                record.pop('filer_scope', None)
                record['issuer_kind'] = {'financial': False, 'kind': 'operating', 'basis': 'test'}
            for c in data['peers']['companies']:
                if c['ticker'] == 'WMT':
                    c['sic'] = '6199'
            data['history']['sic'] = '6199'
        cat = planted('WMT', edit)
        for key in ('roic_turnover', 'debt_leases', 'equity_bridge', 'ev_ebitda'):
            self.assertTrue(cat[key].available, (key, cat[key].reason))

    def test_m8_a_loss_is_told_as_a_loss_and_an_index_of_a_loss_is_not_told(self):
        def edit(data):
            lines = data['history']['annual']['lines']
            year = max(lines['operating_income']['values'])
            lines['operating_income']['values'][year] = -0.03 * lines['revenue']['values'][year]
        cat = planted('WMT', edit)
        cost = cat['cost_per_100']
        texts = [i['text'] for i in exhibits.candidate_claims(cost)]
        self.assertFalse([t for t in texts if 'profit per $100 of revenue was negative' in t], texts)
        self.assertTrue([t for t in texts if 'operating loss per $100 of revenue was $3' in t], texts)
        indexed = cat['revenue_profit_indexed']
        for item in exhibits.candidate_claims(indexed):
            self.assertNotRegex(item['text'], r'index.*negative', item['text'])


if __name__ == '__main__':
    unittest.main()
