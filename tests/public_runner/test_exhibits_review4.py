"""The findings of the fourth exhibit review (review-exhibits-4-verified.md), each held as a rule over the five companies.

B1 a figure keeps its measure word and its suffix; B2 a crossing says what its path does; B3 a tie at printed precision is
never printed as a record or a rank; B4 a residual is not set against a price; B5 shares are of a reconciled total; M1 a
gap in the inputs skips or caps and never fails; M3 evidence tables agree with their columns and rows; N1 the scope gate,
not the SIC code, says a filer is financial; and the minors. Fixtures: fixtures/exhibits/<TICKER>.json.
"""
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


if __name__ == '__main__':
    unittest.main()
