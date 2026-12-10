"""The offline slice of the dossier regression panel (``tools/dossier_panel.py``).

Each fixture under ``fixtures/dossier_panel/`` is one panel company's latest annual report (and exhibit 13) and
proxy statement, trimmed: every line of up to 25 words kept whole, longer prose kept as a stand-in of the same
length (prose that pointers, tenure statements and run-in headings live in is kept whole). The collector splits
them as it splits the filings, and every section is judged against the boundaries recorded by hand from the
filings (``fixtures/dossier_panel/expected.json``): no section is passed on with the wrong text, no correct
section is refused, and each verdict is the one the panel recorded. No network, no model calls.
"""
import gzip
import json
from pathlib import Path
import sys
import unittest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / 'tools'))

import dossier_panel as panel  # noqa: E402
from investmentideas import dossier as D  # noqa: E402

D_KEYS = D.ANNUAL_KEYS + D.PROXY_KEYS + ('mdna_overview', 'directors_compensation', 'major_shareholders')

FIXTURES = Path(__file__).with_name('fixtures') / 'dossier_panel'
BAD = ('wrong', 'gapped correct', 'given where none', 'bad anchor', 'missing', 'no text')


def payloads():
    for path in sorted(FIXTURES.glob('*.json.gz')):
        yield path.name.split('.')[0], json.loads(gzip.decompress(path.read_bytes()).decode('utf-8'))


class PanelSliceTests(unittest.TestCase):
    def test_fixtures_are_present(self):
        names = [name for name, _ in payloads()]
        self.assertGreaterEqual(len(names), 8, names)

    def test_every_section_at_its_boundary_or_a_stated_gap(self):
        for name, payload in payloads():
            with self.subTest(company=name):
                verdicts = panel.slice_verdicts(payload)
                bad = {key: value for key, value in verdicts.items() if value[0] in BAD}
                self.assertEqual(bad, {}, name)
                recorded = {(role, key): verdict for role, key, verdict in payload['verdicts']}
                self.assertEqual({key: value[0] for key, value in verdicts.items()}, recorded, name)

    def test_expected_boundaries_cover_the_panel(self):
        expected = json.loads((FIXTURES / 'expected.json').read_text(encoding='utf-8'))
        self.assertGreaterEqual(len(expected), 100)
        self.assertEqual(set(expected), {ticker for ticker, _ in panel.PANEL})
        # The first 57 companies carry the seven recorded sections each; review 4's 26 and fix 4's 20 hold-out companies
        # carry the sections their reviews and recorders read (10-Q MD&As, notes, market risk, incentive topics).
        first = [ticker for ticker, _ in panel.PANEL][:57]
        for ticker in first:
            keys = {(entry['role'], entry['key']) for entry in expected[ticker]}
            self.assertEqual(len(expected[ticker]), 7, ticker)
            self.assertLessEqual(keys, {('annual_report', key) for key in panel.ANNUAL_TRUTH} |
                                 {('proxy', key) for key in panel.PROXY_TRUTH}, ticker)
        allowed = set(D_KEYS)
        for ticker, entries in expected.items():
            for entry in entries:
                self.assertIn(entry['key'], allowed, ticker)
                self.assertTrue(entry.get('gap') or entry.get('start') or entry.get('parts'), ticker)
        self.assertTrue(panel.OUT_OF_SCOPE <= set(expected))

    def test_stand_ins_keep_word_counts(self):
        lines = ['ITEM 7. MANAGEMENT’S DISCUSSION AND ANALYSIS', ' '.join(['word'] * 40) + '.']
        trimmed = panel.trim('\n'.join(lines))
        self.assertEqual(trimmed[0], lines[0])
        self.assertEqual(trimmed[1]['w'], 40)
        rebuilt = panel.expand(trimmed).split('\n')
        self.assertEqual(len(rebuilt[1].split()), 40)
        self.assertTrue(rebuilt[1].endswith('.'))


if __name__ == '__main__':
    unittest.main()
