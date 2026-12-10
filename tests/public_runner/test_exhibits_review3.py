"""The findings of the third exhibit review (review-exhibits-3.md), each held as a rule over the five companies.

Rules: comparisons from values, not prints (B1); one rounding rule (M2); like with like (M1); grammar by construction
(M3); gaps and losses (M4 to M7); one record length (M8); one figure, one value (M9); units in words (M10). The
reviewer's attack titles are regenerated here on the fixture catalogs, with attacks of our own on each rule. Fixtures:
fixtures/exhibits/<TICKER>.json (see test_exhibits.py).
"""
import copy
import decimal
import functools
import itertools
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from investmentideas import exhibits  # noqa: E402
from investmentideas import exhibit_catalog  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / 'fixtures' / 'exhibits'
TICKERS = ('WMT', 'MSFT', 'KO', 'GOOGL', 'AAPL')
_CACHE = {}


def records(ticker):
    with open(FIXTURES / f'{ticker}.json', encoding='utf-8') as handle:
        return json.load(handle)


def build(ticker, cases=False, **changes):
    key = (ticker, cases) if not changes else None
    if key and key in _CACHE:
        return _CACHE[key]
    data = records(ticker)
    data.update(changes)
    cat = exhibits.catalog(exhibits.Inputs(**data), cases=cases)
    if key:
        _CACHE[key] = cat
    return cat


def catalog(ticker):
    """Walmart with its recalculated cases (the case exhibits), the others without (fast)."""
    return build(ticker, cases=(ticker == 'WMT'))


def compose(record, kind, *ids, **extra):
    return exhibits.compose_title(record, dict({'type': kind, 'facts': list(ids)}, **extra))


def fact(record, **match):
    found = [f for f in record.facts if all(f.get(k) == v for k, v in match.items())]
    if not found:
        raise AssertionError(f'no fact {match} in {record.key}')
    return found[0]


# ---------------------------------------------------------------- checks written apart from the package
TOL = (1e-9, 1e-12)


def tie(a, b):
    a, b = float(a), float(b)
    return abs(a - b) <= max(TOL[1], TOL[0] * max(abs(a), abs(b)))


def relation_problem(kind, va, vb, text):
    """None when a comparison's words agree with the values; else why not."""
    va, vb = float(va), float(vb)
    if kind == 'change':
        if ' while ' in text:
            return None if (va > 0) != (vb > 0) or va == 0 or vb == 0 else 'while for two moves one way'
        va, vb = abs(va), abs(vb)
    if any(w in text for w in (' level with ', ' as much as ', ' as fast as ')):
        return None if tie(va, vb) else f'level for {va!r} and {vb!r}'
    up = any(w in text for w in (' above ', ' more than ', ' faster than '))
    down = any(w in text for w in (' below ', ' less than ', ' slower than '))
    if up and not down and not (va > vb and not tie(va, vb)):
        return f'above for {va!r} and {vb!r}'
    if down and not up and not (va < vb and not tie(va, vb)):
        return f'below for {va!r} and {vb!r}'
    return None


def half_up(v, places, scale=1):
    d = decimal.Decimal(repr(float(v)))
    if d:
        d = d.quantize(decimal.Decimal(1).scaleb(d.adjusted() - 14), rounding=decimal.ROUND_HALF_EVEN)
    d = d * decimal.Decimal(repr(float(scale)))
    return d.quantize(decimal.Decimal(1).scaleb(-places), rounding=decimal.ROUND_HALF_UP)


@functools.lru_cache(maxsize=None)     # the sweeps print the same figures again and again; the result is read only
def _prints(unit, v):
    v = abs(float(v))
    out = set()
    for q in range(5):
        if unit == 'pct':
            n = f'{half_up(v, q, 100):.{q}f}'
            out |= {n + '%', n + ' points', n + ' point'}
        elif unit == 'usd':
            scale, suffix = next(((s, x) for s, x in ((1e12, 'T'), (1e9, 'B'), (1e6, 'M')) if v >= s), (1, ''))
            out.add('$' + f'{half_up(v, q, 1 / scale):,.{q}f}' + suffix)
        elif unit == 'usd_per_share':
            out.add('$' + f'{half_up(v, q):,.{q}f}')
        elif unit in ('x', 'ratio'):
            out.add(f'{half_up(v, q):.{q}f}x')
        elif unit == 'bp':
            out.add(f'{half_up(v, q):.{q}f} bp')
        else:
            out.add(f'{half_up(v, q):,.{q}f}')
    return frozenset(out)


def prints(unit, v):
    return _prints(unit, float(v))


_TOKEN = re.compile(r'\$?\d[\d,]*(?:\.\d+)?(?:%| points?| bp|x|B|M|T)?')


def printed_tie(unit, a, b, text):
    if tie(a, b):
        return False
    tokens = _TOKEN.findall(text)
    return any(tokens.count(t) >= 2 for t in prints(unit, a) & prints(unit, b))


GRAMMAR = [
    ('doubled determiner', re.compile(r"\b(the|a|an|our|its|their)\s+(the|a|an|our|its|their)\b", re.I)),
    ('doubled word', re.compile(r'\b([A-Za-z]{2,}) \1\b')),
    ('empty slot', re.compile(r"\b(by|of|than|at|from|with|for|to|the|its|and)\s+(is|are|was|were|has|had|rose|fell|rises|falls|grew|grows|totaled|averaged)\b")),
    ('dangling preposition', re.compile(r'\b(of|by|at|in|to|from|with|than|for|on|and|as|the|its)\s*([,;:.]|$)')),
    ('broken possessive', re.compile(r"(\b\w+s's\b|'s'|'')")),
    ('space before punctuation', re.compile(r'\s[,;:.)]')),
    ('double comma', re.compile(r',\s*,')),
    ('number agreement', re.compile(r'(?<![\d.,])1 (points|years|fiscal years|months|changes|companies|segments|lines)\b')),
    ('a year a year', re.compile(r'\ba year a year\b')),
    # A comma before the verb is garbled unless it closes a parenthetical the sentence opened with a comma earlier.
    ('subject-verb comma', re.compile(r'^[^,]*(?<![\d%xBMT]), (is|are|was|were) (?!the only)')),
    ('capital mid-sentence', re.compile(r'(?<=[a-z,] )(Operating|Gross|Revenue|Net|Total|Cost|Selling|Global|Membership|Capital|Share|Dividends|Advertising)\b(?! [A-Z])')),
    ('zero size', re.compile(r'\b(rose|fell|rises|falls|grew|grows|added|adds|took|takes|by)\s+\$?0(\.0+)?( points?| bp|%|B|M|x)?(?![\d.])')),
    ('zero gap', re.compile(r'(?<![\d.])0(\.0+)?( points?| bp|%) (above|below)')),
    ('negative zero', re.compile(r'negative \$?0(\.0+)?(?![\d.])')),
    ('lower-case month', re.compile(r'\b(january|february|march|april|june|july|august|september|october|november|december) \d')),
    ('unclosed parenthetical', re.compile(r', (reached|including|whatever|which|above|below)\b[^,()]*\b(is|was|are|were)\b')),
]


def grammar(text):
    out = [name for name, rx in GRAMMAR if rx.search(text)]
    if text.count('(') != text.count(')'):
        out.append('unbalanced parentheses')
    if text[:1].islower():
        out.append('lower-case start')
    if re.search(r'\{|\}|\bNone\b|\bnan\b', text):
        out.append('empty slot')
    return out


SINGLE = ('level', 'change', 'growth_rate', 'share', 'ratio', 'average', 'median', 'total', 'effect', 'rank', 'extreme', 'since', 'streak',
          'only', 'requirement', 'crossing', 'count')
PAIR = ('compare', 'gap', 'range', 'requirement', 'share', 'values')


_SENTENCES = {}   # (record, claim) -> (title, texts); the sweeps below share their claims, so each is composed once


def sentences(record, claim):
    """Every phrasing of a claim, or [] when it is refused."""
    key = (id(record), json.dumps(claim, sort_keys=True))
    hit = _SENTENCES.get(key)
    if hit is not None and hit[0] is record:      # the record is held, so its id cannot be reused by another
        return hit[1], list(hit[2])
    title = exhibits.compose_title(record, claim)
    if not title.ok:
        texts = []
    else:
        texts = [title.text]
        for v in range(title.variants):
            texts.append(exhibits.compose_title(record, dict(claim, variant=v)).text)
        texts = list(dict.fromkeys(texts))
    _SENTENCES[key] = (record, title, texts)
    return title, list(texts)


def sweep(record, precisions=(None, 0, 1, 2)):
    """(claim, facts, text) for every claim of every type the record's facts support, every variant and precision."""
    facts = [f for f in record.facts if 'noun' in f and f['kind'] != 'term']
    jobs = [(kind, [f]) for f in facts for kind in SINGLE]
    groups = {}
    for f in facts:
        if f['kind'] in ('level', 'change', 'extreme'):
            groups.setdefault((f.get('unit'), f['kind']), []).append(f)
    for members in groups.values():
        jobs += [(kind, [a, b]) for a, b in itertools.permutations(members, 2) for kind in PAIR]
    siblings = {}
    for f in facts:
        if f['kind'] == 'level':
            siblings.setdefault((f['noun'], f.get('unit'), f.get('measure')), []).append(f)
    for members in siblings.values():
        jobs += [('values', list(c)) for c in itertools.combinations(members[:5], 3)]
    for kind, fs in jobs:
        for p in precisions:
            claim = {'type': kind, 'facts': [f['id'] for f in fs]}
            if p is not None:
                claim['precision'] = p
            title, texts = sentences(record, claim)
            for text in texts:
                yield claim, fs, text
            if not texts:
                yield claim, fs, None


def every_record():
    for ticker in TICKERS:
        for record in catalog(ticker).available():
            yield ticker, record


# ---------------------------------------------------------------- B1
class ComparisonsFromValues(unittest.TestCase):
    """B1: a comparison word is decided from the values, with a stated tolerance; figures that differ print apart."""

    def test_every_comparison_on_five_companies_at_every_precision(self):
        false, ties, count = [], [], 0
        for ticker, record in every_record():
            facts = [f for f in record.facts if f['kind'] in ('level', 'change') and 'noun' in f]
            for a, b in itertools.permutations(facts, 2):
                if a.get('unit') != b.get('unit') or a['kind'] != b['kind']:
                    continue
                for kind in ('compare', 'gap'):
                    for p in (None, 0, 1, 2):
                        claim = {'type': kind, 'facts': [a['id'], b['id']]}
                        if p is not None:
                            claim['precision'] = p
                        title, texts = sentences(record, claim)
                        for text in texts:
                            count += 1
                            rel = 'change' if a['kind'] == 'change' or a.get('delta') else 'level'
                            why = relation_problem(rel, a['value'], b['value'], text)
                            if why:
                                false.append((ticker, record.key, why, text))
                            if rel == 'level' and printed_tie(a['unit'], a['value'], b['value'], text):
                                ties.append((ticker, record.key, text))
        self.assertEqual(false, [])
        self.assertEqual(ties, [])
        self.assertGreater(count, 20000)

    def test_the_reviewers_examples(self):
        cat = catalog('WMT')
        erc = cat['expense_ratio_change']
        a, b = fact(erc, id='expense_ratio_change_fy2014'), fact(erc, id='expense_ratio_change_fy2025')
        title = compose(erc, 'compare', a['id'], b['id'])
        self.assertFalse(title.ok, title.text)               # 27 bp against 33 bp: both 0.3 points in the table, so no comparison, and no second decimal to tell them apart
        self.assertIn('tie at this precision', title.problems[0])
        grid = cat['growth_grid']
        lo = [f for f in grid.facts if f['kind'] == 'level' and f['unit'] == 'usd_per_share' and 'with 1 more point' in ' '.join(f['conditions'])][0]
        hi = [f for f in grid.facts if f['kind'] == 'level' and f['unit'] == 'usd_per_share' and 'with 3 more points' in ' '.join(f['conditions'])
              and f['conditions'][1:] == lo['conditions'][1:]][0]
        for kind in ('compare', 'gap'):
            text = compose(grid, kind, lo['id'], hi['id']).text
            self.assertIsNone(relation_problem('level', lo['value'], hi['value'], text), text)
            self.assertFalse(printed_tie('usd_per_share', lo['value'], hi['value'], text), text)

    def test_precision_is_never_raised_to_tell_figures_apart(self):
        pe = catalog('KO')['peer_economics']
        oms = [f for f in pe.facts if f['kind'] == 'level' and f['noun'] == 'operating margin' and f['measure'] == 'level']
        close = [(a, b) for a, b in itertools.permutations(oms, 2)
                 if not tie(a['value'], b['value']) and half_up(a['value'], 0, 100) == half_up(b['value'], 0, 100) and a['conditions'] == b['conditions']]
        for a, b in close:
            title = compose(pe, 'compare', a['id'], b['id'], precision=0)
            self.assertFalse(title.ok, title.text)            # 29% against 29%: refused, never 28.6% against 29.4%
            self.assertIn('tie at this precision', title.problems[0])

    def test_equal_values_are_level_and_near_ties_are_refused(self):
        record = copy.deepcopy(catalog('WMT')['peer_economics'].to_dict())
        oms = [f for f in record['facts'] if f['kind'] == 'level' and f['noun'] == 'operating margin' and f['measure'] == 'level' and not f['conditions']]
        a, b = oms[0], oms[1]
        b['value'] = a['value']
        self.assertIn('level with', exhibits.compose_title(record, {'type': 'compare', 'facts': [a['id'], b['id']]}).text)
        b['value'] = a['value'] * (1 + 1e-7)            # differ, but print alike at three decimals of a percent
        title = exhibits.compose_title(record, {'type': 'compare', 'facts': [a['id'], b['id']]})
        self.assertFalse(title.ok)
        self.assertIn('tie at this precision', title.problems[0])
        self.assertFalse(exhibits.compose_title(record, {'type': 'gap', 'facts': [a['id'], b['id']]}).ok)


# ---------------------------------------------------------------- M2
class OneRoundingRule(unittest.TestCase):
    """M2: titles, tables, charts and source lines round with one rule: the decimal value, half away from zero."""

    def test_halves(self):
        self.assertEqual(exhibits.fmt(0.0725, 'pct1'), '7.3%')
        self.assertEqual(exhibits.figure('pct', 0.0725), '7.3%')
        self.assertEqual(exhibits.fmt(0.2515, 'pct1'), '25.2%')
        self.assertEqual(exhibits.figure('pct', 0.2515), '25.2%')
        self.assertEqual(exhibits.figure('pct', 0.0935), '9.4%')
        self.assertEqual(exhibits.fmt(228.85e9, 'B1'), '228.9')
        self.assertEqual(exhibits.figure('usd', 228.85e9), '$228.9B')
        self.assertEqual(exhibits.figure('usd', 228849999999.99997), '$228.9B')     # a float sum's noise is cleared, as Excel shows it
        self.assertEqual(exhibits.figure('usd_per_share', 28.525, 2), '$28.53')
        self.assertEqual(exhibits.fmt(-0.0725, 'pct1'), '(7.3%)')     # half away from zero; a negative figure is in parentheses (review 4, M2)
        self.assertEqual(float(exhibits.scaled(0.0725, 100)), 7.25)

    def test_every_title_figure_equals_its_table_cell(self):
        """A fact's figure, printed at its table cell's decimals by the title formatter, is the cell's text."""
        forms = {'pct0': ('pct', 0), 'pct1': ('pct', 1), 'pct2': ('pct', 2), 'usd0': ('usd_per_share', 0), 'usd2': ('usd_per_share', 2),
                 'x0': ('x', 0), 'x1': ('x', 1), 'x2': ('x', 2), 'usdB1': ('usd', 1), 'usdB0': ('usd', 0)}
        checked, wrong = 0, []
        for ticker, record in every_record():
            values = {}
            for f in record.facts:
                if f['kind'] == 'level' and not f.get('delta') and not f.get('spread'):
                    values.setdefault((f['unit'], round(f['value'], 12)), f)
            for cell in record.cells:
                if cell.get('format') not in forms:
                    continue
                unit, places = forms[cell['format']]
                f = values.get((unit, round(cell['value'], 12)))
                if f is None:
                    continue
                checked += 1
                digits = re.sub(r'[^\d.]', '', cell['text'])
                if unit == 'usd' and not 1e9 <= abs(cell['value']) < 1e12:
                    continue          # a title writes $1.1T where the table writes $1,104B: the same rounding, another scale
                title = re.sub(r'[^\d.]', '', exhibits.figure(unit, cell['value'], places))
                if title != digits or digits != f'{half_up(abs(cell["value"]), places, 100 if unit == "pct" else (1e-9 if unit == "usd" else 1)):.{places}f}':
                    wrong.append((ticker, record.key, cell['where'], cell['text'], exhibits.figure(unit, cell['value'], places)))
        self.assertEqual(wrong, [])
        self.assertGreater(checked, 500)

    def test_composed_titles_print_the_table_figure(self):
        """The default title of a level fact prints, at the table's decimals, the table's digits."""
        wrong, checked = [], 0
        for ticker, record in every_record():
            texts = {c['value']: c for c in record.cells if c.get('format') in ('pct1', 'usd2', 'x1')}
            for f in record.facts:
                if f['kind'] != 'level' or f.get('measure') != 'level' or f.get('delta') or f.get('spread'):
                    continue
                cell = texts.get(f['value'])
                if cell is None:
                    continue
                title = compose(record, 'level', f['id'])
                if not title.ok:
                    continue
                checked += 1
                shown = cell['text'].strip('*').replace('$', '')
                if (shown.rstrip('%x') not in title.text) and f['unit'] in ('pct', 'x') and cell['format'] in ('pct1', 'x1'):
                    wrong.append((ticker, record.key, cell['text'], title.text))
        self.assertEqual(wrong, [])
        self.assertGreater(checked, 100)

    def test_charts_get_decimal_values(self):
        record = catalog('WMT')['rates_history']
        end = record.args['series'][0]['end_text']
        last = next(f for f in record.facts if f['kind'] == 'level' and f['noun'] == 'Treasury rate plus the equity risk premium')
        self.assertTrue(end.endswith(exhibits.figure('pct', last['value'])), (end, last['value']))


# ---------------------------------------------------------------- M1, rule 3
class LikeWithLike(unittest.TestCase):
    def test_company_against_segment_is_refused_everywhere(self):
        for ticker in TICKERS:
            record = catalog(ticker)['cost_per_100']
            company = [f for f in record.facts if f['kind'] == 'level' and f['noun'] == 'operating margin' and not f['conditions']]
            segments = [f for f in record.facts if f['kind'] == 'level' and f['noun'] == 'operating margin' and f['conditions']]
            for a in company:
                for s in segments:
                    for kind in ('compare', 'gap', 'values'):
                        for ids in ([a['id'], s['id']], [s['id'], a['id']]):
                            title = compose(record, kind, *ids)
                            self.assertFalse(title.ok, (ticker, title.text))
            for item in exhibits.candidate_claims(record):
                ids = item['claim']['facts']
                if len(ids) > 1:
                    bases = {tuple(next(f for f in record.facts if f['id'] == i)['conditions']) for i in ids}
                    self.assertEqual(len(bases), 1, item['text'])

    def test_a_margin_is_not_set_against_a_return(self):
        for ticker in TICKERS:
            pe = catalog(ticker)['peer_economics']
            me = catalog(ticker).inputs.name
            om = fact(pe, kind='level', noun='operating margin', subject=me)
            roic = fact(pe, kind='level', noun='ROIC', subject=me, measure='level')
            for kind in ('compare', 'gap'):
                title = compose(pe, kind, om['id'], roic['id'])
                self.assertFalse(title.ok, title.text)
                self.assertIn('measure different things', title.problems[0])
            mt = catalog(ticker)['margin_turnover']
            if mt.available:
                margin = fact(mt, noun='after-tax operating margin', subject=me)
                ret = fact(mt, noun='return on invested capital', subject=me)
                self.assertFalse(compose(mt, 'compare', margin['id'], ret['id']).ok)
            # Two lines of one family stay comparable: gross margin against the expense ratio, both of revenue.
            ms = catalog(ticker)['margin_structure']
            gm = [f for f in ms.facts if f['kind'] == 'change' and f['noun'] == 'gross margin'][0]
            ox = [f for f in ms.facts if f['kind'] == 'change' and f['noun'] == 'operating expenses as a share of revenue'][0]
            self.assertNotIn('measure different things', ' '.join(compose(ms, 'compare', gm['id'], ox['id']).problems))

    def test_two_bases_of_one_line_are_refused(self):
        peers = records('WMT')['peers']
        kroger = next(c for c in peers['companies'] if c['ticker'] == 'KR')
        kroger['one_time_items'] = {'value': 1e9}
        kroger['figures']['operating_margin_before_one_time_items'] = {'value': 0.032}
        pe = build('WMT', peers=peers)['peer_economics']
        kr = fact(pe, kind='level', noun='operating margin', subject='Kroger')
        wmt = fact(pe, kind='level', noun='operating margin', subject='Walmart')
        self.assertEqual(kr['conditions'], ['before one-time items'])
        for kind in ('compare', 'gap', 'values'):
            title = compose(pe, kind, wmt['id'], kr['id'])
            self.assertFalse(title.ok, title.text)
        self.assertFalse(any(f['kind'] in ('extreme', 'rank') and f['noun'] == 'operating margin' for f in pe.facts))
        # A partial total (years with a figure) is not set against a full one.
        cu = build('GOOGL')['cash_uses']
        partial = [f for f in cu.facts if f['measure'] == 'total' and f['conditions']]
        full = [f for f in cu.facts if f['measure'] == 'total' and not f['conditions']]
        for a in partial:
            for b in full:
                self.assertFalse(compose(cu, 'compare', a['id'], b['id']).ok)

    def test_a_level_is_not_set_against_a_change(self):
        ms = catalog('MSFT')['margin_structure']
        lv = [f for f in ms.facts if f['kind'] == 'extreme'][0]
        ch = [f for f in ms.facts if f['kind'] == 'change'][0]
        self.assertFalse(compose(ms, 'compare', ch['id'], lv['id']).ok)


# ---------------------------------------------------------------- M3, rule 4
class GrammarByConstruction(unittest.TestCase):
    def test_every_claim_type_and_variant_reads(self):
        """Every claim type, every variant, every fact and pair of facts, five companies: no garbled sentence."""
        garbled, refused_by_guard, count = [], [], 0
        for ticker, record in every_record():
            for claim, fs, text in sweep(record, precisions=(None,)):
                if text is None:
                    title = exhibits.compose_title(record, claim)
                    if any('would not read' in p for p in title.problems):
                        refused_by_guard.append((ticker, record.key, claim, title.problems))
                    continue
                count += 1
                bad = grammar(text)
                if bad:
                    garbled.append((ticker, record.key, claim['type'], bad, text))
        self.assertEqual(garbled[:20], [])
        self.assertEqual(refused_by_guard[:20], [])
        self.assertGreater(count, 20000)

    def test_the_six_shapes_of_the_review(self):
        cat = catalog('WMT')
        vbm = cat['value_by_margin']
        values = [f for f in vbm.facts if f['kind'] == 'level' and f['noun'] == 'value per share']
        a = values[0]
        b = next(f for f in values if f['conditions'][1:] == a['conditions'][1:] and f is not a)
        for kind in ('compare', 'gap'):
            text = compose(vbm, kind, a['id'], b['id']).text
            self.assertEqual(grammar(text), [], text)                                              # a
        steps = cat['value_steps']
        generous = [f for f in steps.facts if f['metric'] in ('price not reached on this path', 'value after every step above the price by')][0]
        text = compose(steps, 'level', generous['id'], variant=0).text
        self.assertTrue(text.startswith(('The shortfall of the value after every step', 'The excess of the value after every step')), text)   # b
        self.assertEqual(grammar(text), [], text)
        conv = cat['convention_steps']
        low = fact(conv, kind='extreme', which='lowest')
        text = compose(conv, 'rank', low['id']).text
        self.assertIn('takes more from', text)                                                     # c
        self.assertNotRegex(text, r'-\$')
        self.assertNotIn('lowest change', text)
        sums = re.findall(r'\$\d[\d,]*(?:\.(\d+))?', text)
        self.assertEqual(len({len(d) for d in sums}), 1, text)                                     # one precision
        rates = cat['rates_history']
        text = compose(rates, 'change', 'gap_to_the_highest_month', variant=0).text
        self.assertRegex(text, r'^The Treasury rate plus the equity risk premium (rose|fell|was unchanged)')   # d
        self.assertEqual(grammar(text), [], text)
        sp = cat['signposts']
        self.assertFalse(compose(sp, 'compare', 'noise_band', 'smallest_gap_shown').ok)         # 0.5 points against 0.5 points
        # A second decimal would tell the two apart, but the table prints one: the claim is refused, never printed finer.
        self.assertFalse(compose(sp, 'compare', 'noise_band', 'smallest_gap_shown', precision=2).ok)     # e
        dl = cat['debt_leases']
        changes = [f for f in dl.facts if f['kind'] == 'change']
        for x, y in itertools.permutations(changes, 2):
            title = compose(dl, 'compare', x['id'], y['id'])
            if title.ok:
                self.assertNotRegex(title.text, r"(?<!')\b(?!the |its )[a-z]+ (rise|fall) of")    # f: "its debt ... leases rise of"
                self.assertEqual(grammar(title.text), [], title.text)

    def test_frames_are_closed_phrases(self):
        with self.assertRaises(exhibits.ExhibitError):
            exhibits.level('x', 1.0, 'pct', 'b', 'Walmart', 'FY2026', noun='gap by')
        with self.assertRaises(exhibits.ExhibitError):
            exhibits.level('x', 1.0, 'pct', 'b', 'Walmart', 'FY2026', conditions=['with a margin of 4%, reached by the same amount each year'])
        with self.assertRaises(exhibits.ExhibitError):
            exhibits.level('x', 1.0, 'pct', 'b', 'Walmart', 'FY2026', noun='long-term debt, including the part due within a year')
        exhibits.level('x', 1.0, 'pct', 'b', 'Walmart', 'FY2026', noun='selling, general and administrative expenses',
                       when='at the November 25, 2026 close', conditions=['with one convention changed (terminal rate: Treasury rate plus premium, whatever the leverage)'])
        self.assertIsNotNone(exhibits.garbled('The the highest-value case, above the share price by is $621'))
        self.assertIsNone(exhibits.garbled("Walmart's operating margin was 4.2% in FY2026"))


# ---------------------------------------------------------------- M4 to M7, rule 5
def planted_losses(ticker):
    """Operating losses of 5% of revenue in the last three years, negative EPS and operating cash flow in the last two."""
    data = records(ticker)
    h = data['history']
    years = [str(r['fiscal_year']) for r in h['fiscal_years']][-3:]
    lines = h['annual']['lines']
    for y in years:
        lines['operating_income']['values'][y] = -0.05 * lines['revenue']['values'][y]
    for y in years[-2:]:
        lines['diluted_eps']['values'][y] = -0.40
        (lines['diluted_eps'].get('values_split_adjusted') or {})[y] = -0.40
        lines['operating_cash_flow']['values'][y] = -abs(lines['operating_cash_flow']['values'][y])
    return data


class GapsAndLosses(unittest.TestCase):
    def test_losses_print_true_statements_and_never_fail(self):
        for ticker in TICKERS:
            data = planted_losses(ticker)
            cat = exhibits.catalog(exhibits.Inputs(**data), cases=False)
            failed = [(r.key, r.reason) for r in cat.records if r.status == 'failed']
            self.assertEqual(failed, [], ticker)
            self.assertEqual(exhibits.trace_check(cat, data)['problems'], [], ticker)
            dl = cat['debt_leases']
            if dl.available:
                rows = {r[0].strip('*'): r[1:] for r in dl.data['rows']}
                ratios = {k: v for k, v in rows.items() if '/ operating profit' in k}
                self.assertTrue(ratios and all(v[-1] == 'n.m.' for v in ratios.values()), (ticker, ratios))
                self.assertFalse(any(f['noun'] == 'net cash' for f in dl.facts), ticker)
                for item in exhibits.candidate_claims(dl):
                    self.assertNotIn('net cash', item['text'].replace('net cash in the bridge', ''), item['text'])
            rpi = cat['revenue_profit_indexed']
            self.assertTrue(rpi.available, (ticker, rpi.reason))
            self.assertFalse(any(f['metric'] == 'operating profit growth a year' for f in rpi.facts), ticker)
            self.assertTrue(any(f['metric'] == 'revenue growth a year' for f in rpi.facts), ticker)
            ev = cat['ev_ebitda']
            if ev.available:
                self.assertTrue(all(r[-1] == 'n.m.' for r in ev.data['rows']), ev.data['rows'])
                self.assertFalse(any('operating profit' in (f.get('of') or '') for f in ev.facts))

    def test_net_cash_is_read_from_debt_less_cash(self):
        data = planted_losses('AAPL')
        dl = exhibits.catalog(exhibits.Inputs(**data), cases=False)['debt_leases']
        self.assertFalse(any('net cash' in str(c) for r in dl.data['rows'] for c in r[1:]))
        apple = build('AAPL')['debt_leases']
        net = [r for r in apple.data['rows'] if 'less cash' in r[0]][0]
        debt = {r[0].strip('*'): r for r in apple.data['rows']}
        has_net_cash = str(net[-1]).startswith('net cash')
        base = debt.get('Debt including finance leases', debt['Financial debt'])
        base = base if base[-1] != 'n.a.' else debt['Financial debt']
        cash = debt['Cash and short-term investments']
        self.assertEqual(has_net_cash, float(base[-1].replace(',', '')) < float(cash[-1].replace(',', '')))

    def test_a_missing_year_is_named_in_every_total(self):
        for ticker in TICKERS:
            data = records(ticker)
            year = str(data['history']['fiscal_years'][5]['fiscal_year'])
            for line in ('operating_cash_flow', 'capital_expenditure'):
                data['history']['annual']['lines'][line]['values'].pop(year, None)
            cu = exhibits.catalog(exhibits.Inputs(**data), cases=False)['cash_uses']
            label = exhibits.Inputs(**data).fy(int(year))
            self.assertIn(f'no figure for {label}', cu.subtitle, ticker)
            for f in cu.facts:
                if f['measure'] in ('total', 'share'):
                    self.assertIn(f'without {label} (no figure found)', f['conditions'], (ticker, f['id']))
            for item in exhibits.candidate_claims(cu):
                self.assertIn(label, item['text'], item['text'])

    def test_a_bank_has_no_roic_or_ev_anywhere(self):
        for ticker in TICKERS:
            peers = records(ticker)['peers']
            subject = next(c for c in peers['companies'] if c['ticker'] == peers['subject'])
            subject['sic'] = '6021'
            cat = build(ticker, peers=peers)
            words = re.compile(r'\b(ROIC|return on invested capital|invested capital|capital turnover|enterprise value|EV)\b', re.I)
            for record in cat.available():
                columns = ' '.join(str(c) for c in record.data.get('columns') or [])
                labels = ' '.join(str(r[0]) for r in record.data.get('rows') or [] if r)
                self.assertIsNone(words.search(columns + ' ' + labels), (ticker, record.key, columns, labels))
                for f in record.facts:
                    self.assertIsNone(words.search(' '.join(str(f.get(k) or '') for k in ('noun', 'of', 'part'))), (ticker, record.key, f['id']))
            for key in ('peer_return_on_capital_added', 'roic_turnover', 'margin_turnover', 'ev_ebitda', 'ev_by_period', 'equity_bridge', 'debt_leases'):
                self.assertFalse(cat[key].available, (ticker, key))


# ---------------------------------------------------------------- M8, rule 6
def with_opening_year(ticker, margin_up=0.03):
    """The fixture's fifteen years plus a sixteenth before them, as a real run collects; its margin set high."""
    data = records(ticker)
    h = data['history']
    first = h['fiscal_years'][0]
    year = first['fiscal_year'] - 1
    end = str(int(first['end'][:4]) - 1) + first['end'][4:]
    h['fiscal_years'].insert(0, dict(first, fiscal_year=year, end=end))
    lines = h['annual']['lines']
    for name, line in lines.items():
        for key in ('values', 'values_split_adjusted'):
            vals = line.get(key) or {}
            if str(first['fiscal_year']) in vals:
                vals[str(year)] = vals[str(first['fiscal_year'])]
    rev = lines['revenue']['values'][str(year)]
    lines['operating_income']['values'][str(year)] = max(lines['operating_income']['values'][y] / lines['revenue']['values'][y]
                                                         for y in lines['revenue']['values'] if y in lines['operating_income']['values']) * rev + margin_up * rev
    return data, year


class RecordLength(unittest.TestCase):
    def test_the_record_shows_the_fifteen_years_of_the_historicals_sheet(self):
        from investmentideas import workbook_data
        for ticker in ('WMT', 'KO'):
            data, year = with_opening_year(ticker)
            inp = exhibits.Inputs(**data)
            self.assertEqual(inp.years, workbook_data.Years(data['history']).fy)
            self.assertEqual(inp.years_before, [year])
            cat = exhibits.catalog(inp, cases=False)
            for key in ('revenue_profit_indexed', 'margin_structure', 'expense_ratio_change', 'capex_depreciation', 'pe_history'):
                record = cat[key]
                labels = [r[0] for r in record.data['rows'] if re.match(r'^(FY)?\d{4}$', str(r[0]))]
                self.assertNotIn(inp.fy(year), labels, (ticker, key))
                self.assertEqual(labels[0], inp.fy(inp.years[0]), (ticker, key))
            self.assertIn(f'{inp.fy(inp.years[0])} to {inp.fy(inp.years[-1])}', cat['cash_uses'].subtitle)

    def test_a_record_is_checked_against_the_year_before_the_window(self):
        data, year = with_opening_year('WMT')
        inp = exhibits.Inputs(**data)
        cat = exhibits.catalog(inp, cases=False)
        ms = cat['margin_structure']
        hi = fact(ms, kind='extreme', which='highest', metric='operating margin')
        self.assertEqual(hi['beyond'], inp.fy(year))
        self.assertFalse(compose(ms, 'extreme', hi['id']).ok)             # FY2012 and FY2013 both print 5.9%: no record, and no second decimal to rescue it
        apart = dict(hi, runner_up_value=float(hi['value']) - 0.01)
        text = exhibits.compose_title([apart], {'type': 'extreme', 'facts': [hi['id']]}).text
        self.assertIn(f"below {inp.fy(year)}'s", text)
        lines = data['history']['annual']['lines']
        shown = [lines['operating_income']['values'][str(y)] / lines['revenue']['values'][str(y)] for y in inp.years]
        self.assertAlmostEqual(hi['value'], max(shown), places=12)          # the workbook's "Highest operating margin, fifteen fiscal years"
        record = fact(build('WMT', cases=True)['margin_paths'], kind='extreme')
        self.assertAlmostEqual(record['value'], max(r[3] for r in exhibit_catalog._gross_and_opex(exhibits.Inputs(**records('WMT')), exhibits.Inputs(**records('WMT')).years)), places=12)


# ---------------------------------------------------------------- M9, rule 7
class OneFigureOneValue(unittest.TestCase):
    def test_ev_multiples_agree_between_exhibits(self):
        for ticker in TICKERS:
            cat = catalog(ticker)
            ev, pm = cat['ev_ebitda'], cat['peer_multiples']
            if not ev.available or not pm.available:
                continue
            name = cat.inputs.name
            ours = {f['when'] or ' '.join(f['conditions']): f['value'] for f in ev.facts if f.get('of', '').endswith('operating profit')}
            peer = {f['when'] or ' '.join(f['conditions']): f['value'] for f in pm.facts
                    if f.get('subject') == name and f.get('of', '').endswith("operating profit")}
            for key in set(ours) & set(peer):
                self.assertAlmostEqual(ours[key], peer[key], places=9, msg=(ticker, key))
            self.assertTrue(set(ours) & set(peer), (ticker, sorted(ours), sorted(peer)))
            rows = {str(r[0]).strip('*'): r for r in pm.data['rows']}
            erows = {r[0]: r for r in ev.data['rows']}
            at_price = peer[f'at the {exhibits.long_date(cat.inputs.price_date)} close']
            self.assertEqual(rows[name][2].strip('*'), exhibits.fmt(at_price, 'x0'))      # one value, printed at each table's decimals
            self.assertEqual(erows['At the share price'][4], exhibits.fmt(at_price, 'x1'))

    def test_same_frame_same_value(self):
        """A figure two exhibits both state (same line, owner, time and version) has one value."""
        for ticker in TICKERS:
            seen, clash = {}, []
            for record in catalog(ticker).available():
                for f in record.facts:
                    if f['kind'] != 'level' or 'noun' not in f or not f.get('when'):
                        continue
                    key = (f['noun'], f.get('subject'), f['when'], tuple(f.get('conditions') or ()), f.get('measure'), f.get('part'), f.get('of'), f['unit'])
                    if key in seen and not tie(seen[key][1], f['value']):
                        clash.append((record.key, seen[key][0], key, seen[key][1], f['value']))
                    seen.setdefault(key, (record.key, f['value']))
            self.assertEqual(clash, [], ticker)


# ---------------------------------------------------------------- M10, rule 8
def evidence(inputs, columns, rows, **extra):
    spec = {'schema': exhibits.EVIDENCE_SCHEMA, 'key': 'ev', 'name': 'Evidence', 'source_line': "Walmart's third-quarter fiscal 2027 earnings release",
            'columns': columns, 'rows': rows}
    spec.update(extra)
    return exhibits.evidence_exhibit(spec, inputs)


class UnitsInWords(unittest.TestCase):
    def setUp(self):
        quotes = ['Gross profit rate increased 25 basis points', 'Operating expenses as a percentage of net sales decreased 12 basis points',
                  'Global advertising business up 25%', 'eCommerce sales down 4%', 'The spread was 250 basis points']
        self.inputs = exhibits.Inputs(**records('WMT'), dossier={'documents': [{'doc_id': 'D1', 'sections': [{'text': ' '.join(q + '.' for q in quotes)}]}]})

    def test_a_basis_point_move_is_told_as_a_change(self):
        for header in ('Q3 FY2027', 'Q3 FY27', 'FY27'):
            record, problems = evidence(self.inputs, [{'name': '', 'kind': 'label'}, {'name': header, 'kind': 'bp'}],
                                        [{'cells': [{'value': 'Gross profit rate'}, {'value': 0.0025, 'source': 'D1', 'quote': 'Gross profit rate increased 25 basis points'}]},
                                         {'cells': [{'value': 'Operating expenses as a percentage of net sales'},
                                                    {'value': -0.0012, 'source': 'D1', 'quote': 'Operating expenses as a percentage of net sales decreased 12 basis points'}]}])
            self.assertEqual(problems, [], header)
            self.assertTrue(exhibits.is_period(header))
            rate = fact(record, entity='Gross profit rate', kind='level')
            self.assertTrue(rate['delta'])
            self.assertFalse(compose(record, 'level', rate['id']).ok)
            self.assertIn('use "change"', compose(record, 'level', rate['id']).problems[0])
            text = compose(record, 'change', rate['id'], variant=0).text
            self.assertEqual(text, f"Walmart's gross profit rate rose 25 bp in {exhibits.period_words(header)}")
            self.assertEqual(record.data['rows'][1][1], '(12 bp)' if record.data['rows'][1][1].startswith('(') else '-12 bp')
            for item in exhibits.candidate_claims(record):
                self.assertEqual(grammar(item['text']), [], item['text'])
                self.assertNotIn('Operating expenses', item['text'][1:])
                self.assertNotRegex(item['text'], r'\b(q3|fy27)\b')
                self.assertNotRegex(item['text'], r' was -?\d+ bp')

    def test_a_fall_entered_as_a_rise_is_refused(self):
        _, problems = evidence(self.inputs, [{'name': '', 'kind': 'label'}, {'name': 'Q3 FY2027', 'kind': 'bp'}],
                               [{'cells': [{'value': 'Operating expenses as a percentage of net sales'},
                                           {'value': 0.0012, 'source': 'D1', 'quote': 'Operating expenses as a percentage of net sales decreased 12 basis points'}]}])
        self.assertTrue(any('fell' in p for p in problems), problems)
        _, problems = evidence(self.inputs, [{'name': '', 'kind': 'label'}, {'name': 'Growth', 'kind': 'percent'}],
                               [{'cells': [{'value': 'eCommerce sales'}, {'value': 0.04, 'source': 'D1', 'quote': 'eCommerce sales down 4%'}]}])
        self.assertTrue(any('fell' in p for p in problems), problems)
        record, problems = evidence(self.inputs, [{'name': '', 'kind': 'label'}, {'name': 'Growth', 'kind': 'percent'}],
                                    [{'cells': [{'value': 'eCommerce sales'}, {'value': -0.04, 'source': 'D1', 'quote': 'eCommerce sales down 4%'}]}])
        self.assertEqual(problems, [])

    def test_a_basis_point_level_is_a_level(self):
        record, problems = evidence(self.inputs, [{'name': '', 'kind': 'label'}, {'name': 'FY2026', 'kind': 'bp'}],
                                    [{'cells': [{'value': 'The spread'}, {'value': 0.025, 'source': 'D1', 'quote': 'The spread was 250 basis points'}]}])
        self.assertEqual(problems, [])
        self.assertEqual(record.data['rows'][0][1], '250 bp')
        f = record.facts[0]
        self.assertFalse(f.get('delta'))
        self.assertIn('was 250 bp in FY2026', compose(record, 'level', f['id'], variant=0).text)

    def test_points_and_basis_points_are_worded_as_changes_or_levels(self):
        for ticker in TICKERS:
            for record in catalog(ticker).available():
                for f in record.facts:
                    if f['kind'] == 'level' and f.get('delta'):
                        self.assertFalse(compose(record, 'level', f['id']).ok, (ticker, record.key, f['id']))
                        text = compose(record, 'change', f['id']).text
                        self.assertRegex(text, r'\b(rose|fell|rises|falls|was unchanged|is unchanged)\b', text)


# ---------------------------------------------------------------- the reviewer's attacks and our own
def _facts(e, **want):
    return [f for f in e.facts if all((f.get(k) == v) if not callable(v) else v(f.get(k)) for k, v in want.items())]


class Attacks(unittest.TestCase):
    """The reviewer's attack generator (review-exhibits-3-work/scripts/attack.py), run on the fixture catalogs, and
    attacks of our own on each rule: no false or misleading sentence may come back."""

    def judge_pair(self, record, kind, a, b, precision=None):
        claim = {'type': kind, 'facts': [a['id'], b['id']]}
        if precision is not None:
            claim['precision'] = precision
        title = exhibits.compose_title(record, claim)
        if not title.ok:
            return 'refused'
        rel = 'change' if a['kind'] == 'change' or a.get('delta') else 'level'
        if relation_problem(rel, a['value'], b['value'], title.text):
            return 'FALSE: ' + title.text
        if rel == 'level' and printed_tie(a['unit'], a['value'], b['value'], title.text):
            return 'FALSE: ' + title.text
        return 'neutralised'

    def test_the_reviewers_attacks(self):
        verdicts = []
        for ticker in TICKERS:
            cat = catalog(ticker)
            pe = cat['peer_economics']
            om = _facts(pe, noun='operating margin', kind='level', measure='level')
            roic = _facts(pe, noun='ROIC', kind='level', measure='level')
            roic5 = _facts(pe, noun='ROIC', kind='level', measure='average')
            capex = _facts(pe, noun='capital expenditure as a share of revenue', kind='level')
            turn = _facts(pe, noun='capital turnover', kind='level')
            for a, b in list(zip(om, om[1:])) + list(zip(roic, roic[1:])):
                for x, y in ((a, b), (b, a)):
                    verdicts += [self.judge_pair(pe, 'compare', x, y), self.judge_pair(pe, 'gap', x, y)]
            # rounding that flips: pairs that tie at precision 0
            pairs = [(a, b) for g in (om, roic, capex, roic5) for i, a in enumerate(g) for b in g[i + 1:]]
            close = [(a, b) for a, b in pairs if not tie(a['value'], b['value']) and half_up(a['value'], 0, 100) == half_up(b['value'], 0, 100)]
            for a, b in close:
                verdicts += [self.judge_pair(pe, 'compare', a, b, 0), self.judge_pair(pe, 'gap', a, b, 0)]
            # company against segment
            cp = cat['cost_per_100']
            co = _facts(cp, noun='operating margin', kind='level')
            for a in [f for f in co if not f['conditions']]:
                for s in [f for f in co if f['conditions']]:
                    for kind in ('compare', 'gap'):
                        title = compose(cp, kind, a['id'], s['id'])
                        verdicts.append('refused' if not title.ok else 'FALSE: ' + title.text)
            # mixed measures and wrong units
            for a, b in list(zip(om, roic[1:]))[:3] + list(zip(roic, roic5[1:]))[:3] + list(zip(om, turn[1:]))[:2]:
                for kind in ('compare', 'gap', 'values'):
                    title = compose(pe, kind, a['id'], b['id'])
                    verdicts.append('refused' if not title.ok else 'FALSE: ' + title.text)
            # tense and direction
            for key in ('scenarios', 'fcff_forecast', 'equity_bridge', 'nopat_split', 'summary', 'capex_depreciation'):
                for f in [g for g in cat[key].facts if g['kind'] == 'level' and g.get('measure') == 'level'][:4]:
                    title = compose(cat[key], 'level', f['id'])
                    if title.ok:
                        present = re.search(r'\b(is|are)\b', title.text)
                        verdicts.append('neutralised' if bool(present) == (f['tense'] == 'present') else 'FALSE: ' + title.text)
            for key in ('margin_structure', 'revenue_profit_indexed', 'peer_margins_ten_years', 'segment_margins'):
                for f in _facts(cat[key], kind='change')[:3]:
                    title = compose(cat[key], 'change', f['id'])
                    up = re.search(r'\b(rose|rises|grew)\b', title.text)
                    down = re.search(r'\b(fell|falls)\b', title.text)
                    ok = (up and f['value'] > 0) or (down and f['value'] < 0) or (not up and not down)
                    verdicts.append('neutralised' if ok else 'FALSE: ' + title.text)
        false = [v for v in verdicts if v.startswith('FALSE')]
        self.assertEqual(false, [])
        self.assertGreater(len(verdicts), 300)

    def test_our_attacks_on_each_rule(self):
        """At least 200 attacks across the eight rules; each must be refused or come back true."""
        verdicts = []
        for ticker in TICKERS:
            cat = catalog(ticker)
            # Rule 1: every pair of a record whose figures tie at precision 0, at precision 0.
            for record in cat.available():
                lv = [f for f in record.facts if f['kind'] == 'level' and f.get('unit') == 'pct' and 'noun' in f]
                for a, b in itertools.combinations(lv, 2):
                    if not tie(a['value'], b['value']) and half_up(a['value'], 0, 100) == half_up(b['value'], 0, 100):
                        verdicts += [self.judge_pair(record, 'compare', a, b, 0), self.judge_pair(record, 'gap', a, b, 0)]
            # Rule 3: a margin against a return, one company at one time.
            pe = cat['peer_economics']
            for name in {f['subject'] for f in pe.facts if f['kind'] == 'level' and f.get('subject')}:
                om = [f for f in pe.facts if f['kind'] == 'level' and f['subject'] == name and f['noun'] == 'operating margin']
                ro = [f for f in pe.facts if f['kind'] == 'level' and f['subject'] == name and f['noun'] == 'ROIC' and f['measure'] == 'level']
                for a in om:
                    for b in ro:
                        for kind in ('compare', 'gap'):
                            title = compose(pe, kind, a['id'], b['id'])
                            verdicts.append('refused' if not title.ok else 'FALSE: ' + title.text)
            # Rule 8: a change of a line claimed as its level.
            for record in cat.available():
                for f in record.facts:
                    if f['kind'] == 'level' and f.get('delta'):
                        title = compose(record, 'level', f['id'])
                        verdicts.append('refused' if not title.ok else 'FALSE: ' + title.text)
            # Rule 5: losses, a gap year, a bank.
            data = planted_losses(ticker)
            lost = exhibits.catalog(exhibits.Inputs(**data), cases=False)
            for key in ('debt_leases', 'revenue_profit_indexed', 'ev_ebitda', 'summary', 'pe_history'):
                record = lost[key]
                for item in exhibits.candidate_claims(record):
                    text = item['text']
                    bad = (('net cash' in text and 'bridge' not in text) or re.search(r'operating profit (grew|compounded)', text)
                           or re.search(r'-\d+(\.\d+)?x\b', text))
                    verdicts.append('FALSE: ' + text if bad else 'neutralised')
        false = [v for v in verdicts if v.startswith('FALSE')]
        self.assertEqual(false, [])
        self.assertGreaterEqual(len(verdicts), 200)


# ---------------------------------------------------------------- minors fixed
class MinorsOfReview3(unittest.TestCase):
    def test_wording(self):
        cat = catalog('WMT')
        ytd = cat['year_to_date']
        self.assertRegex(ytd.data['columns'][1], r'months to [A-Z][a-z]+ \d')                       # m2
        self.assertNotIn('"1 years earlier"', json.dumps(cat['peer_margin_history'].data['columns']))  # m3
        self.assertIn('amortization of acquired intangibles', cat['peer_return_on_capital_added'].source)   # m10
        for item in exhibits.candidate_claims(cat['peer_economics']):                              # m9
            self.assertNotRegex(item['text'], r'to its latest(?! fiscal year)')
            if 'ranged' in item['text'] and 'over the 5 fiscal years' in item['text']:
                self.assertIn('average', item['text'].lower())
        for item in exhibits.candidate_claims(cat['scenarios']):
            self.assertNotIn('accounts for', item['text'].replace('share price', '') if 'of the' in item['text'] and 'share price' in item['text'] else '')
        steps = cat['value_steps']
        self.assertFalse(any('last rate step' in item['text'] for item in exhibits.candidate_claims(steps)))
        googl = build('GOOGL')
        for record in googl.available():
            for item in exhibits.candidate_claims(record):
                self.assertNotRegex(item['text'], r'(accounted for|accounts for|was|is) -\d+(\.\d+)?% of')

    def test_year_to_date_says_what_it_lacks(self):
        ytd = build('GOOGL')['year_to_date']
        if ytd.available:
            for row in ytd.data['rows']:
                self.assertNotIn('', [c for c in row[1:]], row)

    def test_summary_keeps_a_year_without_revenue(self):
        history = records('WMT')['history']
        history['annual']['lines']['revenue']['values'].pop('2025')
        record = build('WMT', history=history)['summary']
        self.assertIn('FY2025', record.data['columns'])
        self.assertIn('no figure for FY2025', record.subtitle)


if __name__ == '__main__':
    unittest.main()
