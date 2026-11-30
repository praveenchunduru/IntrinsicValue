"""The findings of the sixth exhibit review (review-exhibits-6.md), each held as a rule that fails on 7220df8.

B1 every direction word in a title, subtitle or source line comes from the sign of the figures it describes;
M1 no superlative inside a noun phrase that the catalog does not check; m1 to m7 the minors (agreement, the garbled path
phrase, a figure coarser than its table where that changes its reading, the bare "arithmetic", "market value at the model
value", a loss told as a loss, the NOPAT basis and a small lease interest). Fixtures: fixtures/exhibits/<TICKER>.json.
"""
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from investmentideas import exhibits  # noqa: E402
import test_exhibits_review3 as r3  # noqa: E402
import test_exhibits_review5 as r5  # noqa: E402

TICKERS = r3.TICKERS


def cases_catalog(ticker):
    return r3.build(ticker, cases=True)


def every_case_record():
    for ticker in TICKERS:
        for record in cases_catalog(ticker).available():
            yield ticker, record


def planted_price(ticker, factor):
    data = r3.records(ticker)
    data['valuation']['market_price'] = data['valuation']['market_price'] * factor
    return exhibits.catalog(exhibits.Inputs(**data), cases=True)


UP = re.compile(r'\b(rising|rises?|rose|raises?|raised|added|grows?|grew)\b', re.I)
DOWN = re.compile(r'\b(falling|falls?|fell|lowers|lowered|taken|cut)\b', re.I)
NEGATED = re.compile(r'\b(?:did not|does not) (?:rise|fall)\b|\bamount that grows evenly\b', re.I)   # the size of the amount added, not a direction
NAMES = ('noun', 'part', 'of', 'on', 'metric', 'predicate', 'suffix', 'caveat')


def fact_sign(f):
    """The sign of the figures a fact describes, from its data: a change by its direction, a figure that is itself a change
    or a growth rate by its sign, a path the share price requires by the sign of the amount it adds to the base case (its end less the base case's end),
    a streak by its claim."""
    if f['kind'] == 'change':
        return f.get('direction')
    if f['kind'] == 'all':
        return 'up' if f['claim'].startswith('up') else ('down' if f['claim'].startswith('down') else None)
    if f.get('path'):
        return f['path']
    if f['kind'] == 'level' and (f.get('delta') or f.get('measure') in ('rate', 'effect')) and isinstance(f.get('value'), (int, float)):
        return 'up' if float(f['value']) > 0 else ('down' if float(f['value']) < 0 else 'flat')
    if f['kind'] == 'extreme' and f.get('delta'):
        return 'mixed'
    return None


def direction_words(text):
    text = NEGATED.sub(' ', text)
    return {w.lower() for w in UP.findall(text)}, {w.lower() for w in DOWN.findall(text)}


def own_text(f):
    """Everything a fact says in its own words: its names (where a word like "added" is part of a line's name)."""
    return ' '.join(str(f.get(k) or '') for k in NAMES)


def stripped(text, facts):
    for f in facts:
        for k in NAMES:
            if f.get(k):
                text = re.sub(re.escape(str(f[k])), ' ', text, flags=re.I)
    return text


# ---------------------------------------------------------------- B1
class DirectionWordsFollowTheirSigns(unittest.TestCase):
    def test_every_composed_direction_word_is_backed_by_the_sign_of_a_fact_it_cites(self):
        bad, count, checked = [], 0, 0
        for ticker, record in every_case_record():
            by = {f['id']: f for f in record.facts}
            for item in exhibits.candidate_claims(record):
                count += 1
                facts = [by[i] for i in item['claim']['facts']]
                ups, downs = direction_words(stripped(item['text'], facts))
                signs = {fact_sign(f) for f in facts}
                if ups or downs:
                    checked += 1
                if ups and not (signs & {'up', 'mixed'}):
                    bad.append((ticker, record.key, sorted(ups), signs, item['text']))
                if downs and not (signs & {'down', 'mixed'}):
                    bad.append((ticker, record.key, sorted(downs), signs, item['text']))
        self.assertEqual(bad, [])
        self.assertGreater(count, 6000)
        self.assertGreater(checked, 300)

    def test_a_path_facts_own_phrases_say_only_its_own_direction(self):
        count = 0
        for ticker, record in every_case_record():
            for f in record.facts:
                if not f.get('path'):
                    continue
                count += 1
                phrases = ' '.join([f.get('when') or ''] + list(f.get('conditions') or ()))
                ups, downs = direction_words(phrases)
                want = f['path']
                self.assertEqual((bool(ups), bool(downs)), (want == 'up', want == 'down'), (ticker, record.key, f['id'], want, phrases))
        self.assertGreater(count, 150)

    def test_the_sign_a_path_fact_carries_is_the_sign_of_its_own_data(self):
        """The required end margin less the base case's last-year margin (a ramp), or the required average less the base case's average."""
        seen = set()
        for ticker in TICKERS:
            cat = cases_catalog(ticker)
            inp = cat.inputs
            first = float(inp.cf('base', inp.horizon, 'ebit_margin'))
            average = sum(float(inp.cf('base', t, 'ebit_margin')) for t in range(1, inp.horizon + 1)) / inp.horizon
            for key, start in (('required_margin_steps', first), ('required_margin_level', average), ('margin_paths', first)):
                if not cat[key].available:
                    continue
                for f in cat[key].facts:
                    if f.get('measure') == 'requirement' and f['kind'] == 'level':
                        want = 'up' if float(f['value']) > start + 1e-9 else ('down' if float(f['value']) < start - 1e-9 else 'flat')
                        self.assertEqual(f['path'], want, (ticker, key, f['id']))
                        seen.add(want)
        self.assertEqual(seen, {'up', 'down'})

    STATIC = re.compile(r'\b(rising|rises?|falling|falls?)\b[^.;]{0,40}\bby the same amount\b|\bsame amount (?:are |is )?(?:added|taken)\b|\b(?:added|taken) (?:to|from) every year\b', re.I)

    def static_strings(self, record):
        yield 'subtitle', record.subtitle or ''
        yield 'source', record.source or ''
        yield 'name', record.name or ''

    def test_a_subtitle_or_source_names_a_direction_only_where_every_path_it_describes_goes_that_way(self):
        found = 0
        for ticker, record in every_case_record():
            signs = {f['path'] for f in record.facts if f.get('path')}
            for where, text in self.static_strings(record):
                for m in self.STATIC.finditer(text):
                    found += 1
                    ups, downs = direction_words(m.group(0))
                    if ups:
                        self.assertEqual(signs, {'up'}, (ticker, record.key, where, m.group(0)))
                    if downs:
                        self.assertEqual(signs, {'down'}, (ticker, record.key, where, m.group(0)))
        # None remain at all: the lines that describe several paths name no direction.
        self.assertEqual(found, 0)

    def test_the_reviewers_lines_say_move_where_the_paths_differ_in_sign(self):
        for ticker in ('MSFT', 'GOOGL'):
            cat = cases_catalog(ticker)
            self.assertIn("the base case's margins plus an amount that grows evenly to the last forecast year", cat['signposts'].source)
            self.assertNotRegex(cat['required_margin_steps'].subtitle, r'\brises\b')
            self.assertIn('is moved by the same amount', cat['required_margin_level'].subtitle)
            titles = [i['text'] for key in ('required_margin_steps', 'margin_paths') for i in exhibits.candidate_claims(cat[key])]
            self.assertTrue([t for t in titles if "on the base case's margins lowered by an amount that grows evenly" in t])
            self.assertFalse([t for t in titles if re.search(r"operating margin of \d+\.\d% in \S+ on the base case's margins raised", t) and float(re.search(r'margin of ([\d.]+)%', t).group(1)) < 40])

    def test_planted_prices_above_and_below_flip_the_words_of_the_same_exhibits(self):
        for ticker in ('KO', 'MSFT'):
            for factor, word, other in ((0.3, 'lowered', 'raised'), (3.0, 'raised', 'lowered')):
                cat = planted_price(ticker, factor)
                texts = []
                for key in ('required_margin_steps', 'required_margin_level', 'margin_paths', 'value_by_terminal_margin'):
                    if cat[key].available:
                        texts += [i['text'] for i in exhibits.candidate_claims(cat[key])]
                        texts += [cat[key].subtitle, cat[key].source]
                paths = [f for key in ('required_margin_steps', 'margin_paths') if cat[key].available for f in cat[key].facts if f.get('path') in ('up', 'down')]
                self.assertTrue(paths, (ticker, factor))
                if all(f['path'] == ('down' if word == 'falling' else 'up') for f in paths):
                    self.assertTrue([t for t in texts if f"on the base case's margins {word} by an amount that grows evenly" in t], (ticker, factor))
                    self.assertFalse([t for t in texts if f"on the base case's margins {other} by an amount that grows evenly" in t], (ticker, factor))

    def test_a_level_path_says_added_or_taken_by_its_sign(self):
        added = taken = 0
        for ticker in TICKERS:
            record = cases_catalog(ticker)['required_margin_level']
            avg = next(f for f in record.facts if f.get('measure') == 'average' and f['kind'] == 'level')
            for f in record.facts:
                if f.get('measure') == 'requirement' and f['kind'] == 'level':
                    if float(f['value']) > float(avg['value']) + 1e-9:
                        self.assertIn('added to every year', f['when'])
                        added += 1
                    elif float(f['value']) < float(avg['value']) - 1e-9:
                        self.assertIn('taken from every year', f['when'])
                        taken += 1
        self.assertGreater(added, 0)
        self.assertGreater(taken, 0)


# ---------------------------------------------------------------- M1
SUPERLATIVE = re.compile(r'\b(highest|lowest|most|least|best|worst|largest|smallest|greatest|biggest|closest|nearest|fewest)\b', re.I)
RECORD_KINDS = ('extreme', 'rank', 'since', 'crossing')


class NoUncheckedSuperlative(unittest.TestCase):
    def test_no_fact_names_a_superlative_in_a_noun_or_a_condition(self):
        bad = []
        for ticker, record in every_case_record():
            for f in record.facts:
                if f['kind'] in RECORD_KINDS or 'noun' not in f:
                    continue
                for k in ('noun', 'part', 'of', 'on', 'when'):
                    for m in SUPERLATIVE.finditer(str(f.get(k) or '')):
                        bad.append((ticker, record.key, f['id'], k, m.group(0)))
                for c in f.get('conditions') or ():
                    for m in SUPERLATIVE.finditer(c):
                        bad.append((ticker, record.key, f['id'], 'condition', c))
        # The one superlative a noun may hold is a record the exhibit checks against its own rows (see the next test).
        self.assertEqual([b for b in bad if b[2] != 'smallest_gap_shown'], [])

    def test_a_superlative_in_a_composed_title_is_a_record_the_catalog_has_checked(self):
        count, unchecked = 0, []
        for ticker, record in every_case_record():
            by = {f['id']: f for f in record.facts}
            for item in exhibits.candidate_claims(record):
                facts = [by[i] for i in item['claim']['facts']]
                text = stripped(item['text'], facts)
                if not SUPERLATIVE.search(text):
                    continue
                count += 1
                if not any(f['kind'] in RECORD_KINDS or f.get('delta') for f in facts):
                    unchecked.append((ticker, record.key, item['text']))
                    continue
                for f in facts:
                    if f['kind'] == 'extreme':
                        # The record is the true highest or lowest of the items it ranked: nothing printed beats it.
                        self.assertGreaterEqual(f['gap'], 0)
                        better = (float(f['value']) - float(f['runner_up_value'])) * (1 if f['which'] == 'highest' else -1)
                        self.assertGreaterEqual(better, -1e-12, (ticker, record.key, f['id']))
        self.assertEqual(unchecked, [])
        self.assertGreater(count, 200)

    def test_the_smallest_gap_of_the_signposts_is_the_smallest_of_the_rows_it_prints(self):
        for ticker in TICKERS:
            record = cases_catalog(ticker)['signposts']
            gap = next(f for f in record.facts if f['id'] == 'smallest_gap_shown')
            smallest = None
            for row in record.data['rows']:
                if not str(row[0]).startswith('Operating margin, '):
                    continue
                values = [float(str(c).rstrip('%')) for c in row[1:] if re.fullmatch(r'-?\d+(?:\.\d+)?%', str(c))]
                spread = min(abs(a - b) for i, a in enumerate(values) for b in values[i + 1:])
                smallest = spread if smallest is None else min(smallest, spread)
            self.assertAlmostEqual(smallest, 100 * float(gap['value']), delta=0.15, msg=ticker)

    def test_the_value_steps_shortfall_is_not_called_the_highest_value_case(self):
        count = 0
        for ticker in TICKERS:
            cat = cases_catalog(ticker)
            if not cat['value_steps'].available:
                continue
            record = cat['value_steps']
            for item in exhibits.candidate_claims(record):
                count += 1
                self.assertNotRegex(item['text'], r'highest|best|most', item['text'])
            # The catalog prints values above the last step, which is why: no step value is the highest the report values.
            last = [f for f in record.facts if f['metric'] in ('price not reached on this path', 'value after every step above the price by')]
            self.assertTrue(last)
        self.assertGreater(count, 5)


# ---------------------------------------------------------------- the minors
class Minors(unittest.TestCase):
    def test_m1_m2_no_composed_string_holds_the_slips_of_the_mechanical_rewrite(self):
        slips = re.compile(r"\bsame amount are\b|\bshare path\b|\bprice's paths?\b|\bis arithmetic\b|: arithmetic\b|\bmodel value is\b|\bat the model value\b.*\bis \d", re.I)
        bad, count = [], 0
        for ticker, record in every_case_record():
            strings = [record.name, record.subtitle, record.source] + [i['text'] for i in exhibits.candidate_claims(record)]
            for s in strings:
                count += 1
                m = slips.search(str(s or ''))
                if m:
                    bad.append((ticker, record.key, m.group(0)))
        self.assertEqual(bad, [])
        self.assertGreater(count, 6000)

    def test_m2_the_path_the_share_price_requires_reads_whole(self):
        found = []
        for ticker in TICKERS:
            record = cases_catalog(ticker)['signposts']
            found += [i['text'] for i in exhibits.candidate_claims(record) if 'on the path the share price requires' in i['text']]
        self.assertTrue(found)

    def test_m3_a_title_is_printed_at_the_tables_decimals_where_the_house_default_would_read_as_another_figure(self):
        # The cell prints 23.5x; a title "23x" is read by rounding the cell to 24x.
        cell = re.compile(r'^\(?[+-]?\$?([\d,]+(?:\.(\d+))?)(B|M|%|x)?\)?$')
        bad, count = [], 0
        for ticker, record in every_case_record():
            by = {f['id']: f for f in record.facts}
            for item in exhibits.candidate_claims(record):
                for fid in item['claim']['facts']:
                    f = by[fid]
                    if f.get('unit') not in ('pct', 'x') or f['kind'] not in ('level', 'extreme') or f.get('delta') or f.get('spread'):
                        continue
                    for row in record.data['rows']:
                        for c in row:
                            m = cell.match(str(c).replace('*', '').strip())
                            if not m or not m.group(2) or (f['unit'] == 'pct') != (m.group(3) == '%') or (f['unit'] == 'x') != (m.group(3) == 'x'):
                                continue
                            scale = 100 if f['unit'] == 'pct' else 1
                            if exhibits.round_half(float(f['value']), len(m.group(2)), scale) != exhibits.round_half(float(m.group(1).replace(',', '')), len(m.group(2))):
                                continue
                            count += 1
                            for fig in re.findall(r'(\d[\d,]*(?:\.\d+)?)(%|x)\b', item['text']):
                                places = len(fig[0].split('.')[1]) if '.' in fig[0] else 0
                                if places >= len(m.group(2)) or abs(float(fig[0].replace(',', '')) - abs(float(f['value'])) * scale) > 0.5 * 10 ** -places:
                                    continue
                                reread = exhibits.round_half(float(m.group(1).replace(',', '')), places)
                                if float(reread) != float(fig[0].replace(',', '')):
                                    bad.append((ticker, record.key, fig, c, item['text']))
        self.assertEqual(bad, [])
        self.assertGreater(count, 1000)

    def test_m3_the_reviewers_examples(self):
        ev = cases_catalog('MSFT')['ev_ebitda']
        texts = [i['text'] for i in exhibits.candidate_claims(ev)]
        self.assertTrue([t for t in texts if '23.5x its FY2026 operating profit' in t], texts[:5])
        self.assertFalse([t for t in texts if re.search(r'at the share price is 23x its FY2026 operating profit', t)])
        wmt = cases_catalog('WMT')['required_margin_steps']
        self.assertFalse([i['text'] for i in exhibits.candidate_claims(wmt) if 'margin of 12.65% in' in i['text']])   # the grid prints 12.6%, so no title prints more

    def test_m4_the_capex_notes_say_what_the_last_point_is(self):
        for ticker in TICKERS:
            record = cases_catalog(ticker)['capex_depreciation']
            self.assertNotIn('arithmetic', record.subtitle)
            self.assertNotIn('arithmetic', record.source)

    def test_m5_a_peer_multiple_at_the_model_value_names_the_value_per_share(self):
        count = 0
        for ticker in TICKERS:
            record = cases_catalog(ticker)['peer_multiples']
            for item in exhibits.candidate_claims(record):
                self.assertNotIn('market value at the model value', item['text'])
                self.assertNotIn('at the model value', item['text'])
                count += 1
            texts = [i['text'] for i in exhibits.candidate_claims(record)]
            self.assertTrue([t for t in texts if re.search(r"market value is \d+(?:\.\d)?x [^,]* at \$\d+(?:\.\d\d)? a share", t)], (ticker, texts[:3]))
        self.assertGreater(count, 100)

    def planted_loss(self, ticker='WMT'):
        data = r3.records(ticker)
        lines = data['history']['annual']['lines']
        year = max(lines['operating_income']['values'])
        lines['operating_income']['values'][year] = -0.03 * lines['revenue']['values'][year]
        return exhibits.catalog(exhibits.Inputs(**data), cases=False)

    def test_m6_a_negative_operating_profit_or_margin_is_told_as_a_loss(self):
        cat = self.planted_loss()
        count = 0
        for record in cat.available():
            for item in exhibits.candidate_claims(record):
                text = item['text']
                if re.search(r'operating (profit|margin)', text) and re.search(r'negative \$?\d', text):
                    self.fail((record.key, text))
                count += 1
        texts = [i['text'] for key in ('revenue_profit_indexed', 'margin_structure') for i in exhibits.candidate_claims(cat[key])]
        self.assertTrue([t for t in texts if re.search(r'operating profit fell \$[\d.]+B to a loss of \$21\.4B', t)], texts)
        self.assertTrue([t for t in texts if 'at a loss of $21.4B' in t or 'from a loss of $21.4B' in t], texts)
        self.assertTrue([t for t in texts if 'a loss of 3.0% of revenue' in t or 'operating loss was 3.0% of revenue' in t], texts)
        self.assertGreater(count, 100)

    def test_m6_a_printed_loss_still_reads_as_a_negative_figure(self):
        self.assertEqual(exhibits.printed_value('a loss of $21.4B'), -21.4e9)
        self.assertEqual(exhibits.printed_value('a loss of 3.0% of revenue'), -0.03)
        self.assertEqual(exhibits.printed_value('negative $21.4B'), -21.4e9)

    def test_m7_the_nopat_basis_names_the_exception_and_no_positive_lease_interest_prints_as_zero(self):
        for ticker in TICKERS:
            record = cases_catalog(ticker)['peer_economics']
            self.assertNotIn('one basis for every company', record.source)
            column = record.data['columns'].index('Operating lease interest ($B)')
            for row in record.data['rows'][:-1]:
                cell = str(row[column]).strip('*')
                self.assertNotRegex(cell, r'^0\.0+$', (ticker, row))
        apple = cases_catalog('AAPL')['peer_economics']
        self.assertRegex(apple.source, r'Apple\b[^;]*: the filing gives no lease discount rate, so nothing is added')
        data = r3.records('KO')
        planted = {}
        for company in data['peers']['companies'][:3]:
            company['history']['rows'][-1]['operating_lease_interest'] = 48e6 - 6e6 * len(planted)
            planted[company['ticker']] = company['history']['rows'][-1]['operating_lease_interest']
        ko = exhibits.catalog(exhibits.Inputs(**data), cases=False)['peer_economics']
        column = ko.data['columns'].index('Operating lease interest ($B)')
        cells = [str(r[column]).strip('*') for r in ko.data['rows'][:-1]]
        self.assertTrue([c for c in cells if re.fullmatch(r'0\.0[1-9]\d?', c)], cells)
        self.assertFalse([c for c in cells if re.fullmatch(r'0\.0+', c)], cells)
        inputs = exhibits.Inputs(**data)
        names = [inputs.peer_name(t) for t in planted]
        for item in exhibits.candidate_claims(ko):
            for name in names:
                if name in item['text'] and 'lease interest' in item['text']:
                    self.assertNotRegex(item['text'], r'\$0\.0B', item['text'])
        # Two lease interests of different table precision are never set side by side: neither would print at its table's decimals.
        for item in exhibits.candidate_claims(ko):
            self.assertEqual(r5.finer_than_the_table(ko, item['claim']['facts'], item['text']), [], item['text'])


if __name__ == '__main__':
    unittest.main()
