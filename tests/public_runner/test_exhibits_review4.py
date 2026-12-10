"""The findings of the fourth exhibit review (review-exhibits-4-verified.md), each held as a rule over the five companies.

B1 a figure keeps its measure word and its suffix; B2 a crossing says what its path does; B3 a tie at printed precision is
never printed as a record or a rank; B4 a residual is not set against a price; B5 shares are of a reconciled total; M1 a
gap in the inputs skips or caps and never fails; M3 evidence tables agree with their columns and rows; N1 the scope gate,
not the SIC code, says a filer is financial; and the minors. Fixtures: fixtures/exhibits/<TICKER>.json.
"""
import copy
import itertools
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from investmentideas import exhibits  # noqa: E402
import test_exhibits_review3 as r3  # noqa: E402

TICKERS = r3.TICKERS
every_record, catalog, sentences, prints = r3.every_record, r3.catalog, r3.sentences, r3.prints


def texts_of(record, claim):
    return sentences(record, claim)[1]


# ---------------------------------------------------------------- B1
class MeasureWordsAndSuffixes(unittest.TestCase):
    """B1: an average, a median or a figure "a year" keeps its word wherever its figure is printed."""

    def test_every_claim_naming_an_average_median_or_suffixed_figure_says_so(self):
        bad, count = [], 0
        for ticker, record in every_record():
            facts = [f for f in record.facts if f['kind'] == 'level' and 'noun' in f]
            special = [f for f in facts if f.get('measure') in ('average', 'median') or f.get('suffix')]
            for s in special:
                for o in facts:
                    if o is s or o.get('unit') != s.get('unit'):
                        continue
                    for kind in ('compare', 'gap', 'requirement'):
                        for ids in ((s, o), (o, s)):
                            for p in (None, 0):
                                claim = {'type': kind, 'facts': [f['id'] for f in ids]}
                                if p is not None:
                                    claim['precision'] = p
                                for text in texts_of(record, claim):
                                    count += 1
                                    bad += [(ticker, record.key, kind, why, text) for why in self.problems(text, ids)]
                members = [f for f in facts if f['noun'] == s['noun'] and f.get('measure') == s.get('measure') and f.get('unit') == s.get('unit')]
                if 2 <= len(members) <= 4 and s in members:
                    for text in texts_of(record, {'type': 'values', 'facts': [f['id'] for f in members]}):
                        count += 1
                        bad += [(ticker, record.key, 'values', why, text) for why in self.problems(text, members)]
        self.assertEqual(bad, [])
        self.assertGreater(count, 200)

    @staticmethod
    def problems(text, facts):
        out = []
        for f in facts:
            word = {'average': 'average', 'median': 'median'}.get(f.get('measure'))
            if word and not re.search(rf'\b{word} |averaged|had a median of|has a median of', text):
                out.append(f'{f["id"]} is a {word} but the sentence never says so')
            suffix = f.get('suffix')
            if suffix and f.get('measure') != 'requirement':
                shown = [t for t in prints(f['unit'], f['value']) if t in text]
                for t in shown:
                    for m in re.finditer(re.escape(t) + r'(?![\d.])', text):
                        if not text[m.end():].startswith(' ' + suffix) and not re.match(r'\s*[,;]?\s*(and|above|below)\b', text[m.end():]):
                            out.append(f'{f["id"]}: {t} is printed without "{suffix}"')
                        break
        return out

    def test_the_reviewers_examples(self):
        seen = 0
        for ticker in TICKERS:
            cat = catalog(ticker)
            for key, noun, pattern in (('price_requirements', 'revenue growth', r'average revenue growth of \d+\.\d% a year over the forecast'),
                                       ('required_margin_level', 'operating margin', r'average operating margin of \d')):
                record = cat.by_key.get(key)
                if record is None or not record.available:
                    continue
                req = next((f for f in record.facts if f.get('measure') == 'requirement' and f['noun'] == noun), None)
                avg = next((f for f in record.facts if f.get('measure') == 'average' and f['noun'] == noun), None)
                if req and avg:
                    seen += 1
                    self.assertRegex(r3.compose(record, 'requirement', req['id'], avg['id']).text, pattern, (ticker, key))
            rh = cat.by_key.get('rates_history')
            if rh is not None and rh.available:
                med = next(f for f in rh.facts if f['id'] == 'treasury_rate_median')
                now = next(f for f in rh.facts if f['id'] == 'treasury_rate_november_2026')
                for kind in ('compare', 'gap'):
                    self.assertIn('median Treasury rate of', r3.compose(rh, kind, med['id'], now['id']).text)
        self.assertGreater(seen, 3)


# ---------------------------------------------------------------- B2
class CrossingsSayWhatThePathDoes(unittest.TestCase):
    """B2: "stays below X" is true of the path at X as printed, and X prints apart from the record's runner-up."""

    MARK = re.compile(r'(?:stays below|stayed below|reaches|reached) (\d+(?:\.(\d+))?)%')

    def test_every_crossing_title_is_true_of_its_path_and_prints_apart_from_the_runner_up(self):
        count, bad = 0, []
        for ticker in TICKERS:
            record = r3.build(ticker, cases=True).by_key['margin_paths']
            for f in (f for f in record.facts if f['kind'] == 'crossing'):
                for p in (None, 0, 1):
                    claim = {'type': 'crossing', 'facts': [f['id']]}
                    if p is not None:
                        claim['precision'] = p
                    for text in texts_of(record, claim):
                        count += 1
                        m = self.MARK.search(text)
                        shown, places = float(m.group(1)) / 100, len(m.group(2) or '')
                        if f['year'] is None and not float(f['path_max']) < shown:
                            bad.append((ticker, p, 'path reaches the printed mark', text))
                        if f['year'] is not None and float(f['year_value']) < shown - 1e-12:
                            bad.append((ticker, p, 'path falls short of the printed mark', text))
                        for other in (f['runner_up_value'], f.get('beyond_value')):
                            if other is not None and prints_at('pct', other, places) == m.group(1) + '%':
                                bad.append((ticker, p, 'a year of the record prints the same', text))
        self.assertEqual(bad, [])
        self.assertGreater(count, 20)

    def test_the_reviewers_examples(self):
        apple = r3.build('AAPL', cases=True).by_key['margin_paths']
        base = next(f for f in apple.facts if f['kind'] == 'crossing' and f['year'] is None)
        self.assertGreaterEqual(float(base['path_max']), 0.35)
        # The path ends at 35.12%: "stays below 35%" is false, and 35.3% is a decimal the table does not print. Refused.
        self.assertEqual(texts_of(apple, {'type': 'crossing', 'facts': [base['id']], 'precision': 0}), [])
        walmart = r3.build('WMT', cases=True).by_key['margin_paths']
        crossings = [f for f in walmart.facts if f['kind'] == 'crossing']
        for f in crossings:
            # FY2012 and FY2013 both print 5.9%: no crossing of the record is told, and none at 5.93%.
            self.assertEqual(texts_of(walmart, {'type': 'crossing', 'facts': [f['id']]}), [], f['id'])
        self.assertTrue(crossings)

    def test_a_fact_without_its_path_or_runner_up_is_refused(self):
        walmart = r3.build('WMT', cases=True).by_key['margin_paths']
        f = next(f for f in walmart.facts if f['kind'] == 'crossing')
        for key in ('path_max', 'runner_up_value'):
            bare = {k: v for k, v in f.items() if k != key}
            self.assertFalse(exhibits.compose_title([bare], {'type': 'crossing', 'facts': [f['id']]}).ok, key)


def _number(cell):
    text = str(cell.text() if hasattr(cell, 'text') else cell).replace('**', '').replace(',', '')
    try:
        return -float(text.strip('()')) if text.startswith('(') else float(text)
    except ValueError:
        return None


def prints_at(unit, value, places):
    return f'{r3.half_up(abs(float(value)), places, 100):.{places}f}%'


# ---------------------------------------------------------------- B3
class RecordsAndRanksPrintApart(unittest.TestCase):
    """B3: "the highest since" and "ranked 2nd" print the figure apart from the nearest figure they beat or trail."""

    def test_no_since_or_rank_title_prints_a_figure_that_ties_a_neighbour(self):
        count, bad = 0, []
        for ticker, record in every_record():
            for f in record.facts:
                if f['kind'] not in ('since', 'rank'):
                    continue
                neighbours = [f['closest_value']] if f['kind'] == 'since' else list(f['neighbour_values'])
                kind = 'since' if f['kind'] == 'since' else 'rank'
                for p in (None, 0, 1):
                    claim = {'type': kind, 'facts': [f['id']]}
                    if p is not None:
                        claim['precision'] = p
                    for text in texts_of(record, claim):
                        count += 1
                        tokens = set(r3._TOKEN.findall(text))
                        own = prints(f['unit'], f['value'])
                        for n in neighbours:
                            clash = tokens & own & prints(f['unit'], n)
                            if clash and not r3.tie(f['value'], n):
                                bad.append((ticker, record.key, p, sorted(clash), text))
        self.assertEqual(bad, [])
        self.assertGreater(count, 50)

    def test_the_reviewers_examples(self):
        wmt = catalog('WMT').by_key['margin_structure']
        f = next(f for f in wmt.facts if f['kind'] == 'since' and f['noun'] == 'gross margin')
        # FY2025 also prints 24.9%: the claim is refused, not rescued with 24.93%.
        self.assertEqual(texts_of(wmt, {'type': 'since', 'facts': [f['id']]}), [])

    def test_a_fact_without_its_neighbours_is_refused(self):
        msft = catalog('MSFT').by_key['peer_multiples']
        f = next(f for f in msft.facts if f['kind'] == 'rank')
        bare = {k: v for k, v in f.items() if k != 'neighbour_values'}
        self.assertFalse(exhibits.compose_title([bare], {'type': 'rank', 'facts': [f['id']]}).ok)


# ---------------------------------------------------------------- B4
class ResidualsAreNotSetAgainstThePrice(unittest.TestCase):
    """B4: the shortfall or excess of a case is a gap to the price; it is never compared with the price itself."""

    def test_compare_and_gap_refuse_a_residual_against_the_share_price_in_both_orders(self):
        seen = 0
        for ticker in TICKERS:
            record = r3.build(ticker, cases=True).by_key['value_steps']
            price = next(f for f in record.facts if f['noun'] == 'share price' and f['kind'] == 'level')
            residuals = [f for f in record.facts if f.get('noun', '').startswith(('shortfall', 'excess'))]
            self.assertTrue(residuals, ticker)
            for f in residuals:
                for kind in ('compare', 'gap'):
                    for ids in ((f['id'], price['id']), (price['id'], f['id'])):
                        seen += 1
                        self.assertEqual(texts_of(record, {'type': kind, 'facts': list(ids)}), [], (ticker, kind, ids))
        self.assertGreaterEqual(seen, 20)

    def test_a_value_per_share_is_still_set_against_the_price(self):
        for ticker in TICKERS:
            record = r3.build(ticker, cases=True).by_key['equity_bridge']
            price = next(f for f in record.facts if f['noun'] == 'share price' and f['kind'] == 'level')
            value = next(f for f in record.facts if f['noun'] == 'value per share' and f['kind'] == 'level' and f['id'] != price['id'])
            texts = texts_of(record, {'type': 'gap', 'facts': [value['id'], price['id']]})
            self.assertTrue(texts and 'share price of' in texts[0], (ticker, texts))


# ---------------------------------------------------------------- B5, M5 (c)
class SharesAreOfAReconciledTotal(unittest.TestCase):
    """B5: a share of segment sales is of every segment that reports revenue. M5 (c): a share of profit is of the segments in profit."""

    def planted(self, ticker):
        data = r3.records(ticker)
        seg = data['history']['segments']
        revenue = seg['lines']['revenue']['members']
        income = seg['lines']['operating_income']['members']
        base = max(y for m in revenue.values() for y in m['values'])
        roles = seg.get('members') or {}
        segments = {k: m for k, m in revenue.items() if base in m['values'] and roles.get(k, {}).get('role', 'segment') == 'segment'}
        largest = max(segments, key=lambda k: float(segments[k]['values'][base]))
        income[largest]['values'].pop(base)
        total = sum(float(m['values'][base]) for m in segments.values())
        return data, base, segments, total, largest

    def test_a_segment_without_base_year_income_does_not_inflate_the_others_shares(self):
        checked = 0
        for ticker in ('WMT', 'MSFT'):
            data, base, segments, total, largest = self.planted(ticker)
            cat = exhibits.catalog(exhibits.Inputs(**data), cases=False)
            for key in ('segment_shares', 'cost_per_100'):
                record = cat.by_key[key]
                if not record.available:
                    self.assertIn('reconcile', record.reason)
                    continue
                shares = [f for f in record.facts if f.get('of') == 'segment sales']
                self.assertTrue(shares, (ticker, key))
                true_shares = sorted(float(m['values'][base]) / total for m in segments.values())
                for f in shares:
                    checked += 1
                    self.assertTrue(any(tie_close(float(f['value']), v) for v in true_shares), (ticker, key, f['part'], f['value'], true_shares))
                self.assertIn('reports no segment operating income', record.source)
        self.assertGreaterEqual(checked, 4)

    def test_a_segment_missing_from_the_note_skips_the_shares_with_the_reason(self):
        data = r3.records('MSFT')
        seg = data['history']['segments']
        revenue = seg['lines']['revenue']['members']
        base = max(y for m in revenue.values() for y in m['values'])
        largest = max((k for k, m in revenue.items() if base in m['values']), key=lambda k: float(revenue[k]['values'][base]))
        revenue[largest]['values'].pop(base)
        cat = exhibits.catalog(exhibits.Inputs(**data), cases=False)
        record = cat.by_key['segment_shares']
        self.assertFalse(record.available)
        self.assertIn('reconcile', record.reason)

    def test_a_loss_making_segment_has_no_share_of_profit_and_the_positive_shares_sum_to_100(self):
        record = catalog('GOOGL').by_key['segment_shares']
        profit = [f for f in record.facts if f.get('of', '').startswith('segment operating profit') and f['kind'] == 'level']
        self.assertTrue(profit)
        self.assertTrue(all(float(f['value']) >= 0 for f in profit))
        self.assertAlmostEqual(sum(float(f['value']) for f in profit), 1.0, places=9)
        for f in record.facts:
            if f['kind'] == 'extreme' and 'operating profit' in f['noun']:
                self.assertGreaterEqual(float(f['value']), 0)


def tie_close(a, b):
    return abs(a - b) < 1e-9


# ---------------------------------------------------------------- M1
class GapsInTheInputsSkipOrCap(unittest.TestCase):
    """M1: a premise that fails on the inputs skips an exhibit; a stated terminal growth is capped by the engine's own rate rule."""

    def test_a_stated_terminal_growth_above_a_historical_rate_is_capped_not_failed(self):
        import copy
        from investmentideas import valuation
        data = r3.records('KO')
        for scenario in data['assumptions']['scenarios'].values():
            scenario['terminal_growth'] = 0.025
            scenario['terminal_growth_basis'] = 'Mature beverage volume plus inflation below the current Treasury rate'
        data['valuation'] = valuation.evaluate(copy.deepcopy(data['assumptions']))
        cat = exhibits.catalog(exhibits.Inputs(**data), cases=True)
        self.assertEqual([(r.key, r.reason) for r in cat.records if r.status == 'failed'], [])
        capped = {c for r in cat.available() for f in r.facts for c in f.get('conditions') or () if 'capped at the risk-free rate' in c}
        self.assertTrue(any('August 2021' in c for c in capped), capped)
        plain = {c for r in cat.available() for f in r.facts for c in f.get('conditions') or () if 'November 2026 rates' in c}
        self.assertTrue(plain and not any('capped' in c for c in plain), plain)

    def test_a_base_year_loss_skips_the_exhibits_that_need_a_positive_margin(self):
        for ticker in ('WMT', 'KO', 'AAPL'):
            data = r3.records(ticker)
            lines = data['history']['annual']['lines']
            for year in [str(x['fiscal_year']) for x in data['history']['fiscal_years']][-3:]:
                lines['operating_income']['values'][year] = -0.05 * lines['revenue']['values'][year]
            if 'forecast_continuity' in data['valuation']:
                data['valuation']['forecast_continuity']['reported_operating_margin'] = -0.05
            cat = exhibits.catalog(exhibits.Inputs(**data), cases=True)
            self.assertEqual([(r.key, r.reason) for r in cat.records if r.status == 'failed'], [], ticker)
            grid = cat.by_key['growth_grid']
            self.assertEqual(grid.status, 'skipped', ticker)
            self.assertIn('not positive', grid.reason)


# ---------------------------------------------------------------- M3
class EvidenceTablesAgreeWithTheirColumnsAndRows(unittest.TestCase):
    """M3: a table's facts agree with their column (order, unit, tense) and their row (whose figure it is)."""

    Q_NEW = 'Membership and other income was $2,078 million in Q3 FY2027'
    Q_OLD = 'Membership and other income was $1,727 million in Q3 FY2026'
    QUOTES = [Q_NEW, Q_OLD, 'Membership and other income rose 20.8% in Q3 FY2027', 'we expect consolidated net sales growth of 4.8% for FY2027',
              'Costco Wholesale operating margin was 3.9% in FY2025']

    def setUp(self):
        text = ' '.join(q + '.' for q in self.QUOTES)
        self.inputs = exhibits.Inputs(**r3.records('WMT'), dossier={'documents': [{'doc_id': 'D1', 'sections': [{'text': text}]}]})
        self.label = {'name': 'Line', 'kind': 'label'}

    def cell(self, value, quote):
        return {'value': value, 'source': 'D1', 'quote': quote}

    def table(self, columns, rows, **extra):
        return r3.evidence(self.inputs, [self.label] + columns, [{'cells': [{'value': label}] + cells} for label, cells in rows], **extra)

    def test_a_series_newest_first_is_rejected(self):
        record, problems = self.table([{'name': 'Q3 FY2027', 'kind': 'usd'}, {'name': 'Q3 FY2026', 'kind': 'usd'}],
                                      [('Membership and other income', [self.cell(2078e6, self.Q_NEW), self.cell(1727e6, self.Q_OLD)])], series_columns=[1, 2])
        self.assertEqual(record.status, 'rejected')
        self.assertTrue(any('oldest first' in p for p in problems), problems)

    def test_a_series_across_two_units_is_rejected(self):
        record, problems = self.table([{'name': 'Q3 FY2026', 'kind': 'usd'}, {'name': 'Q3 FY2027', 'kind': 'percent'}],
                                      [('Membership and other income', [self.cell(1727e6, self.Q_OLD),
                                                                        self.cell(0.208, 'Membership and other income rose 20.8% in Q3 FY2027')])],
                                      series_columns=[1, 2])
        self.assertEqual(record.status, 'rejected')
        self.assertTrue(any('one kind of figure' in p for p in problems), problems)

    def test_a_series_oldest_first_still_composes_its_change(self):
        record, problems = self.table([{'name': 'Q3 FY2026', 'kind': 'usd'}, {'name': 'Q3 FY2027', 'kind': 'usd'}],
                                      [('Membership and other income', [self.cell(1727e6, self.Q_OLD), self.cell(2078e6, self.Q_NEW)])], series_columns=[1, 2])
        self.assertEqual(problems, [])
        change = next(f for f in record.facts if f['kind'] == 'change')
        self.assertIn('rose', r3.compose(record, 'change', change['id']).text)

    def test_a_future_column_is_the_companys_guidance_in_the_present_tense(self):
        record, problems = self.table([{'name': 'FY2027', 'kind': 'percent'}],
                                      [('Consolidated net sales growth', [self.cell(0.048, 'we expect consolidated net sales growth of 4.8% for FY2027')])])
        self.assertEqual(problems, [])
        text = r3.compose(record, 'level', record.facts[0]['id']).text
        self.assertIn('is 4.8%', text)
        self.assertIn("guidance", text)
        self.assertNotIn(' was ', text)

    def test_a_rivals_row_is_the_rivals_figure(self):
        record, problems = self.table([{'name': 'FY2025', 'kind': 'percent'}],
                                      [('Costco Wholesale operating margin', [self.cell(0.039, 'Costco Wholesale operating margin was 3.9% in FY2025')])])
        self.assertEqual(problems, [])
        text = r3.compose(record, 'level', record.facts[0]['id']).text
        self.assertTrue(text.startswith("Costco Wholesale's operating margin was 3.9%"), text)
        self.assertNotIn("Walmart's Costco", text)


# ---------------------------------------------------------------- N1
class TheScopeGateSaysWhoIsFinancial(unittest.TestCase):
    """N1: an operating filer with a finance SIC code is an operating company; the gate's category decides, not the code."""

    def build(self, sic, category):
        data = r3.records('WMT')
        peers = data['peers']
        next(c for c in peers['companies'] if c['ticker'] == peers['subject'])['sic'] = sic
        if category:
            data['history']['filer_scope'] = {'supported': category == 'operating', 'category': category, 'reasons': [], 'evidence': {}}
        return exhibits.catalog(exhibits.Inputs(**data), cases=False)

    def test_an_operating_filer_with_a_finance_sic_code_gets_every_operating_exhibit(self):
        cat = self.build('6199', 'operating')
        for key in ('roic_turnover', 'debt_leases', 'ev_by_period', 'peer_economics', 'peer_multiples'):
            self.assertTrue(cat[key].available, (key, cat[key].reason))
        for record in cat.available():
            self.assertNotIn('financial company', record.source, record.key)

    def test_a_bank_by_the_gate_is_financial_whatever_its_code(self):
        cat = self.build('5331', 'bank')
        for key in ('roic_turnover', 'debt_leases', 'ev_by_period'):
            self.assertFalse(cat[key].available, key)

    def test_without_a_gate_result_the_code_still_answers(self):
        cat = self.build('6021', None)
        self.assertFalse(cat['roic_turnover'].available)


# ---------------------------------------------------------------- m1, m2
class MinorsOfReview4(unittest.TestCase):
    def test_growth_grid_prints_the_cents_its_data_and_titles_hold(self):
        for ticker in TICKERS:
            record = r3.build(ticker, cases=True).by_key['growth_grid']
            self.assertTrue(record.available, ticker)
            printed = [[str(c.text()) if hasattr(c, 'text') else str(c) for c in row] for row in record.args['rows']]
            held = [[str(c.text()) if hasattr(c, 'text') else str(c) for c in row] for row in record.data['rows']]
            self.assertEqual(printed, held, ticker)

    def test_a_crossing_is_not_said_to_reach_a_mark_the_last_reported_year_already_stands_at(self):
        count = 0
        for ticker in TICKERS:
            record = r3.build(ticker, cases=True).by_key['margin_paths']
            for f in (f for f in record.facts if f['kind'] == 'crossing' and f['year']):
                if float(f['base_value']) >= float(f['value']):
                    count += 1
                    self.assertEqual(texts_of(record, {'type': 'crossing', 'facts': [f['id']]}), [], (ticker, f['id']))
        self.assertGreater(count, 3)


# ---------------------------------------------------------------- M2
class OneSignRule(unittest.TestCase):
    """M2: a negative figure is in parentheses in every format and in every printed cell; a positive change keeps its plus sign."""

    MINUS = re.compile(r'[-−]\$?\d|\$[-−]')

    def test_no_format_prints_a_minus_sign(self):
        for name, (scale, _) in exhibits.FORMATS.items():
            for x in (-0.0004, -0.4, -13, -2.5e9):
                text = exhibits.fmt(x / scale if scale > 1 else x, name)
                self.assertIsNone(self.MINUS.search(text), (name, x, text))

    def test_a_negative_change_is_in_parentheses_and_a_positive_one_keeps_its_plus(self):
        self.assertEqual(exhibits.fmt(-0.0013, 'bp'), '(13 bp)')
        self.assertEqual(exhibits.fmt(0.0013, 'bp'), '+13 bp')
        self.assertEqual(exhibits.fmt(-0.13, 'pct1_signed'), '(13.0%)')
        self.assertEqual(exhibits.fmt(-0.4, 'usd2'), '($0.40)')

    def test_evidence_amounts_at_any_scale_are_in_parentheses(self):
        for scale, value, text in (('M', -25e6, '($25.0M)'), ('B', -2.5e9, '($2.5B)'), ('K', -1500.0, '($1.5K)')):
            self.assertEqual(exhibits._evidence_format({'kind': 'usd', 'scale': scale, 'decimals': 1}, value).text(), text)
        self.assertEqual(exhibits._evidence_format({'kind': 'usd', 'scale': 'M', 'decimals': 1}, 2078e6).text(), '$2,078.0M')

    def test_no_printed_cell_of_the_five_catalogs_has_a_minus_sign(self):
        bad = []
        for ticker, record in every_record():
            # Every cell of every row, the first (the row's label) and the column heads too: a row label is printed text.
            for row in list(record.data.get('rows') or []) + [record.data.get('columns') or []]:
                for cell in row:
                    text = cell.text() if hasattr(cell, 'text') else str(cell)
                    if self.MINUS.search(text.replace('**', '')):
                        bad.append((ticker, record.key, text))
        self.assertEqual(bad, [])


# ---------------------------------------------------------------- M4 and the three titles read at the margin
class Grammar(unittest.TestCase):
    """M4: the compositions the review found garbled, held as rules over every candidate claim of the five companies."""

    RULES = (('its N% of another total', re.compile(r"\bits \d[\d.,]*[%x]? of [A-Z]")), ('products has', re.compile(r'\bproducts has\b')),
             ('their after the only one', re.compile(r'\bthe only one\b.*\btheir latest\b')),
             ('the same words twice', re.compile(r'\b(highest tried)\b.*\b\1\b', re.S)))
    PAIR = re.compile(r"[\d%x], [A-Z][^,]*['’]s? \d")

    def test_no_candidate_claim_reads_garbled(self):
        count, bad = 0, []
        for ticker in TICKERS:
            for record in r3.build(ticker, cases=True).available():
                for item in exhibits.candidate_claims(record):
                    count += 1
                    text = item['text']
                    bad += [(ticker, record.key, name, text) for name, rx in self.RULES if rx.search(text)]
                    if item['claim']['type'] == 'values' and len(item['claim']['facts']) == 2 and self.PAIR.search(text):
                        bad.append((ticker, record.key, 'two figures joined by a comma', text))
        self.assertEqual(bad, [])
        self.assertGreater(count, 1000)

    def test_the_reviewers_examples(self):
        wmt = r3.build('WMT', cases=True).by_key['peer_capex']
        shares = [f for f in wmt.facts if f['kind'] == 'level' and f.get('measure') == 'share'][:2]
        texts = texts_of(wmt, {'type': 'compare', 'facts': [f['id'] for f in shares]})
        self.assertTrue(texts)
        self.assertNotIn('its 2.1% of', texts[0])
        googl = r3.build('GOOGL', cases=True).by_key['segment_margins']
        at = [f for f in googl.facts if f['kind'] == 'level' and f['noun'] == 'operating margin' and 'before corporate costs' in (f.get('conditions') or []) and f.get('at')]
        pair = [f for f in at if f['at'] == at[0]['at']][:2]
        if len(pair) == 2:
            self.assertIn(' and ', texts_of(googl, {'type': 'values', 'facts': [f['id'] for f in pair]})[0])


    def test_a_change_and_the_end_it_leads_to_are_printed_at_the_same_decimals(self):
        rx = re.compile(r"(?:rose|fell|rises|falls) (\d+(?:\.(\d+))?) points?\b.*? to (\d+(?:\.(\d+))?)%")
        count, bad = 0, []
        for ticker, record in every_record():
            for f in record.facts:
                if f['kind'] != 'change' or f.get('unit') != 'pct':
                    continue
                for p in (None, 0):
                    claim = {'type': 'change', 'facts': [f['id']]}
                    if p is not None:
                        claim['precision'] = p
                    for text in texts_of(record, claim):
                        m = rx.search(text)
                        if m:
                            count += 1
                            if len(m.group(4) or '') < len(m.group(2) or ''):
                                bad.append((ticker, record.key, text))
        self.assertEqual(bad, [])
        self.assertGreater(count, 20)


    def test_a_segment_change_is_not_told_across_a_jump_at_a_change_of_basis(self):
        checked = 0
        for ticker in TICKERS:
            data = r3.records(ticker)
            seg = data['history']['segments']
            breaks = {tuple(b['between']) for b in seg.get('breaks') or [] if b.get('line') in ('revenue', 'operating_income')
                      and b.get('kind') in ('restatement', 'reorganization', 'unverified')}
            record = catalog(ticker).by_key['segment_history']
            rows = {row[0]: row[1:] for row in record.data['rows']}
            labels = [str(c) for c in record.data['columns'][1:]]
            for f in record.facts:
                if f['kind'] != 'change' or f['noun'] not in ('revenue', 'operating profit'):
                    continue
                line = rows.get(f'{f["entity"]}, {f["noun"]}')
                if line is None or f['span'] is None:
                    continue
                first, last = labels.index(f['span'][0]), labels.index(f['span'][1])
                values = {y: _number(c) for y, c in zip(labels, line)}
                years = {int(re.search(r'\d{4}', l).group()): l for l in labels}
                for a, b in breaks:
                    if a in years and b in years and labels.index(years[a]) >= first and labels.index(years[b]) <= last:
                        va, vb = values[years[a]], values[years[b]]
                        if va and vb:
                            checked += 1
                            # the builder tests the raw values at 25%; the table is at one decimal, so a little slack
                            self.assertLessEqual(abs(vb / va - 1), 0.30, (ticker, f['id'], a, b, va, vb))
        self.assertGreater(checked, 5)


if __name__ == '__main__':
    unittest.main()


# ---------------------------------------------------------------- the table's own precision
FIGURE = re.compile(r'(?<![\w.])(\$?)(\d[\d,]*)(?:\.(\d+))?(%|x| points?| pts| bp|B|M|T|K)?(?![\w])')


def _kind(match):
    suffix = (match.group(4) or '').strip()
    return match.group(1), {'point': 'pts', 'points': 'pts'}.get(suffix, suffix)


def figures_in(text):
    """[(printed, class, decimals, number)] for every figure with a unit in a piece of text (years and bare counts are not figures)."""
    out = []
    for m in FIGURE.finditer(text):
        if not (m.group(1) or m.group(4)) or (re.match(r'(?:FY)?\d{4}$', m.group(2)) and not m.group(3) and not m.group(4)):
            continue
        out.append((m.group(0).strip(), _kind(m), len(m.group(3) or ''), float((m.group(2) + '.' + (m.group(3) or '0')).replace(',', ''))))
    return out


def more_decimals_than_the_table(record, fact_ids, text):
    """Figures in ``text`` that print a value the exhibit's tables and chart labels hold at more decimals than they print it:
    "24.93%" where the table says 24.9%. The values are the cited facts' own; a cell is the same value only when its raw value is."""
    cells = [c for c in record.cells if c.get('format') and c.get('text')]
    by_id = {f['id']: f for f in record.facts}
    tokens = figures_in(text)
    bad = []
    for fid in fact_ids:
        f = by_id[fid]
        values = [f.get(k) for k in ('value', 'start', 'end', 'leader_value', 'runner_up_value', 'closest_value', 'beyond_value')]
        for v in values + list(f.get('neighbour_values') or []):
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                continue
            shown = [c for c in cells if abs(c['value'] - v) <= 1e-9 * max(1.0, abs(v))]
            if not shown:
                continue
            for printed, kind, d, _ in tokens:
                same = [len(re.search(r'(?:\.(\d+))?\D*$', c['text']).group(1) or '') for c in shown if (figures_in(c['text']) or [(0, 0)])[0][1] == kind]
                if same and d > max(same) and printed in prints(f['unit'], v):
                    bad.append((printed, f'the table prints {shown[0]["text"]}'))
    return bad


class TheTablesOwnPrecision(unittest.TestCase):
    """A title prints each figure at the precision its table prints for the series, and never at more: a claim that is false
    or tied at that precision is refused, and the composer falls back to the next claim the catalog offers."""

    def test_the_check_catches_what_the_owner_named(self):
        wmt = catalog('WMT').by_key['margin_structure']
        change = next(f for f in wmt.facts if f['kind'] == 'change' and f['noun'] == 'gross margin')
        self.assertEqual(more_decimals_than_the_table(wmt, [change['id']], "Walmart's gross margin fell 0.05 points to 24.93%"), [('24.93%', 'the table prints 24.9%')])
        self.assertEqual(more_decimals_than_the_table(wmt, [change['id']], "Walmart's gross margin held at 24.9%"), [])

    def test_no_candidate_claim_prints_more_decimals_than_its_table(self):
        count, bad = 0, []
        for ticker in TICKERS:
            for record in r3.build(ticker, cases=True).available():
                for item in exhibits.candidate_claims(record):
                    count += 1
                    bad += [(ticker, record.key, why, item['text']) for why in more_decimals_than_the_table(record, item['claim']['facts'], item['text'])]
        self.assertEqual(bad, [])
        self.assertGreater(count, 1000)

    def test_a_figure_the_table_prints_in_whole_numbers_is_told_in_whole_numbers(self):
        aapl = catalog('AAPL').by_key['peer_economics']
        level = next(f for f in aapl.facts if f['kind'] == 'level' and f.get('measure') == 'level' and f['noun'] == 'ROIC' and f.get('subject') == 'Apple')
        self.assertEqual(level.get('places'), 0)
        text = texts_of(aapl, {'type': 'level', 'facts': [level['id']]})[0]
        self.assertRegex(text, r'\b\d+%')
        self.assertNotRegex(text, r'\d\.\d%')

    def test_a_tie_at_the_tables_precision_is_refused_not_told_with_more_decimals(self):
        wmt = r3.build('WMT', cases=True)
        ms = wmt.by_key['margin_structure']
        highest = next(f for f in ms.facts if f['kind'] == 'extreme' and f['metric'] == 'operating margin' and f['which'] == 'highest')
        title = exhibits.compose_title(ms, {'type': 'extreme', 'facts': [highest['id']]})
        self.assertFalse(title.ok)                                       # FY2012 and FY2013 both print 5.9%
        self.assertIn('tie at this precision', title.problems[0])
        for p in (None, 0, 1):
            for f in (f for f in wmt.by_key['margin_paths'].facts if f['kind'] == 'crossing'):
                claim = {'type': 'crossing', 'facts': [f['id']]}
                if p is not None:
                    claim['precision'] = p
                for text in texts_of(wmt.by_key['margin_paths'], claim):
                    self.assertNotRegex(text, r'\d\.\d\d%', text)

    def test_a_change_that_rounds_to_nothing_is_told_as_level(self):
        wmt = catalog('WMT').by_key['margin_structure']
        change = next(f for f in wmt.facts if f['kind'] == 'change' and f['noun'] == 'gross margin')
        self.assertLess(abs(float(change['value'])), 0.0005)
        # Walmart's ends print 25.0% and 24.9%: "held" would contradict the exhibit's own table, so no claim is made.
        self.assertEqual(texts_of(wmt, {'type': 'change', 'facts': [change['id']]}), [])
        title = exhibits.compose_title(wmt, {'type': 'change', 'facts': [change['id']]})
        self.assertFalse(title.ok)
        self.assertIn('print apart', title.problems[0])
        # Where the two ends print alike, the change is told as level, at the end's own precision.
        same = dict(change, start=0.2491, end=0.2494, value=0.0003, id='planted_level')
        record = copy.copy(wmt)
        record.facts = [same]
        planted = texts_of(record, {'type': 'change', 'facts': ['planted_level']})
        self.assertTrue(planted)
        for text in planted:
            self.assertRegex(text, r'\b(held at|was level at) 24\.9%')
            self.assertNotRegex(text, r'0\.0\d? points|fell|rose')
        count = 0
        for ticker, record in every_record():
            for f in (f for f in record.facts if f['kind'] == 'change' and f.get('unit') == 'pct'):
                for text in texts_of(record, {'type': 'change', 'facts': [f['id']]}):
                    count += 1
                    self.assertNotRegex(text, r'(?<![\d.])0(?:\.0*)? points?\b', text)
        self.assertGreater(count, 20)
