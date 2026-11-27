"""Code-written memo text checked line by line against the computed data (memo audits, 2026-11-27).

Four audits of the Alphabet, Coca-Cola, Microsoft and Walmart memos found labels on the
wrong basis, notes false for the company in front of them and source links broken by the
number formatter. Each test pins a general rule; saved runs named in
INTRINSICVALUE_SAVED_RUNS are re-rendered and checked against their own state.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import re
import unittest

from investmentideas import memo_style, pipeline

from tests.public_runner.test_stab_memo import saved_runs

URL = re.compile(r'https?://[^\s;,]+(?:[;,](?!\s)[^\s;,]*)*')


def rerender_tool():
    spec = importlib.util.spec_from_file_location('rerender', Path(__file__).resolve().parents[2] / 'tools' / 'rerender.py')
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


def saved_state(folder):
    return json.loads((Path(folder) / 'state.json').read_text(encoding='utf-8-sig'))


class ProtectedTextTests(unittest.TestCase):
    def test_compact_leaves_web_addresses_accessions_and_timestamps_alone(self):
        text = ('https://www.sec.gov/Archives/edgar/data/1652044/000165204426000018/goog-20251231.htm; '
                'EDGAR Filing Documents for 0001628280-26-010047; retrieved 2026-11-27T09:16:58.543981+00:00; '
                'and $126,843,000,000 of cash')
        out = memo_style.compact(text, memo_style.Style('USD'))
        self.assertIn('https://www.sec.gov/Archives/edgar/data/1652044/000165204426000018/goog-20251231.htm', out)
        self.assertIn('0001628280-26-010047', out)
        self.assertIn('2026-11-27T09:16:58.543981+00:00', out)
        self.assertIn('$127B', out)

    def test_source_lines_print_the_stored_address_and_drop_a_false_disclaimer(self):
        source = {'id': 'S8', 'title': 'Damodaran US sector beta table; no issuer sector assigned',
                  'url': 'https://example.test/betas.html?id=1234567&x=1', 'retrieved_at': '2026-11-27T00:00:00Z',
                  'data': {'dataset': 'damodaran_us_sector_betas'}}
        result = {'discount_rate_calculation': {'provenance': {'unlevered_beta': {
            'sectors': [{'sector': 'Beverage (Soft)', 'weight': 1.0}], 'source_refs': ['S8']}}}}
        line = pipeline._source_line(source, plan={}, result=result)
        self.assertIn('https://example.test/betas.html?id=1234567&x=1', line)
        self.assertNotIn('no issuer sector assigned', line)
        self.assertIn('Beverage (Soft) at 100%', line)
        self.assertNotIn('no issuer sector assigned', pipeline._source_line(source, plan={}, result={}))


class SavedRunSourceTests(unittest.TestCase):
    """Every web address printed for a saved run equals the address stored for that source."""

    def test_printed_web_addresses_equal_the_stored_ones(self):
        runs = saved_runs()
        if not runs:
            self.skipTest('INTRINSICVALUE_SAVED_RUNS names no saved run')
        tool = rerender_tool()
        for folder in runs:
            state = saved_state(folder)
            stored = {source['id']: source.get('url') for source in state['sources']}
            for name, text in (('memo', tool.rerender(folder)), ('method notes', tool.method_notes(folder))):
                with self.subTest(run=Path(folder).name, file=name):
                    section = text.split('\n## Sources', 1)[1].split('\n## Run record', 1)[0].split('\n## Review', 1)[0]
                    lines = [line for line in section.split('\n') if line.startswith('- [S')]
                    self.assertTrue(lines)
                    for line in lines:
                        sid = re.match(r'- \[(S\d+)', line).group(1)
                        url = stored.get(sid)
                        if isinstance(url, str) and url.startswith('http'):
                            self.assertIn(f', {url}; retrieved', line)
                    for source in state['sources']:
                        title = str(source.get('title') or '')
                        if 'issuer' not in title:
                            # Titles are printed as stored apart from the unassigned-issuer disclaimer.
                            hit = [line for line in lines if line.startswith(f'- [{source["id"]}]') or
                                   line.startswith(f'- [{source["id"]} unverified]')]
                            for line in hit:
                                self.assertIn(title, line)
                    self.assertNotRegex(section, r'no issuer (?:sector|exposure) assigned')


if __name__ == '__main__':
    unittest.main()
