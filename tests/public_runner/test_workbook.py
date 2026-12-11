"""The valuation workbook builder (investmentideas.workbook) on five saved runs, offline.

Fixtures: tests/public_runner/fixtures/workbook/<TICKER>/, trimmed by workbook-proof/scripts/trim.py to the
fields a build reads (a build from them equals a build from the full pulls in every cell but the run-folder
location on Sources). Each class builds what it needs once; a build takes a few seconds.

The LibreOffice test recalculates one workbook (all five when INVESTMENTIDEAS_WORKBOOK_SOFFICE=all) and
compares every formula cell with the cached values; it is skipped where soffice is not installed.
"""
import copy
import gzip
import io
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from investmentideas import history as history_module
from investmentideas import workbook as W
from investmentideas import workbook_eval as E
from investmentideas import workbook_gaps as G
from investmentideas import workbook_integrity as WI
from investmentideas import workbook_report as R

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, 'fixtures', 'workbook')
INDEX = json.load(open(os.path.join(FIX, 'runs.json'), encoding='utf-8'))
RUNS = INDEX['runs']
TICKERS = ('WMT', 'MSFT', 'KO', 'GOOGL', 'AAPL')
# Keys the Walmart report reads that come from Walmart's company extras (the filings pack), not a generic run.
EXTRAS_ONLY = {'seg_gm0', 'seg_gm1', 'seg_gm2', 'fee_ad', 'fee_mem', 'chg_gm', 'chg_mem', 'chg_opex', 'chg_da', 'chg_sbc',
               'chg_adv', 'chg_claims', 'buy_px', 'us_comp', 'us_ecom', 'us_sqft', 'us_psf', 'pe_fye', 'st_cos', 'st_sga',
               'st_int', 'st_tax', 'st_pl', 'st_rou', 'st_ap', 'st_cfi', 'st_cff', 'br_us', 'br_oth', 'br_mem', 'br_mix',
               'br_gross', 'br_opex', 'br_net', 'o_stb', 'o_ltd1', 'o_ltd', 'o_fl1', 'o_fl', 'o_rnci', 'gg0', 'gg1', 'gg2',
               'gg3', 'f_rev', 'f_m0', 'f_gap', 'f_fee', 'f_scaled'}


def load(ticker, name):
    with gzip.open(os.path.join(FIX, ticker, name + '.json.gz'), 'rt', encoding='utf-8') as handle:
        return json.load(handle)


def run_folder(ticker, root):
    folder = os.path.join(root, RUNS[ticker])
    os.makedirs(folder, exist_ok=True)
    for name in ('assumptions', 'valuation', 'sources', 'run-identity'):
        path = os.path.join(FIX, ticker, name + '.json.gz')
        if os.path.exists(path):
            with gzip.open(path, 'rt', encoding='utf-8') as src, open(os.path.join(folder, name + '.json'), 'w',
                                                                        encoding='utf-8') as dst:
                dst.write(src.read())
    return folder


def build(ticker, root, history=None, peers=None, latest=None, strict=True, run_class=None, extras=None):
    """Build one workbook; return (summary, builder, evaluated values, path)."""
    captured = {}
    original = R.summarize

    def capture(b, values):
        captured['b'], captured['v'] = b, values
        return original(b, values)
    out = os.path.join(root, ticker + '.xlsx')
    patches = [mock.patch.object(R, 'summarize', capture)]
    if run_class is not None:
        patches.append(mock.patch.object(W, 'Run', run_class))
    for p in patches:
        p.start()
    try:
        summary = W.build_workbook(run_folder(ticker, root), history or load(ticker, 'history'),
                                   peers or load(ticker, 'peers'), out, peers_latest=latest or load(ticker, 'peers-latest'),
                                   extras=extras, built=INDEX['built'], strict=strict)
    finally:
        for p in reversed(patches):
            p.stop()
    return summary, captured['b'], captured['v'], out


def cells(ws):
    return sorted(ws._cells.items())


def is_formula(cell):
    return cell.data_type == 'f'


# ---------------------------------------------------------------- review 2, M2: no check compares a figure with itself
STRUCTURAL = {'COUNTA', 'COUNT', 'ISFORMULA'}     # read whether a cell holds something, never its value


def _value_refs(tree):
    out, stack = [], [tree]
    while stack:
        n = stack.pop()
        if n[0] in ('cell', 'range'):
            out.append(n)
        elif n[0] == 'neg':
            stack.append(n[1])
        elif n[0] == 'bin':
            stack.extend((n[2], n[3]))
        elif n[0] == 'call' and n[1] not in STRUCTURAL:
            stack.extend(n[2])
    return out


class Leaves(object):
    """The typed cells each cell's value depends on, as bit sets, through every formula (structural reads aside)."""

    def __init__(self, b):
        self.b, self.bit, self.memo, self.trees = b, {}, {}, b.graph.trees
        I, H = b.s['Inputs'], b.s['Historicals']
        # Check settings, bounds, the pass and nil values: the stated bounds a test compares against, never evidence.
        self.settings = {('Inputs', r, c) for r in b.settings_rows for c in range(5, 10)}
        self.settings |= {('Historicals', r, 5) for r in getattr(b, 'hist_settings', [])}

    def cells(self, ref):
        if ref[0] == 'cell':
            return [(ref[1], ref[2], ref[3])]
        ws = self.b.wb[ref[1]]
        return [(ref[1], r, c) for (r, c) in ws._cells if ref[2] <= r <= ref[4] and ref[3] <= c <= ref[5]]

    def refs(self, key):
        cell = self.b.wb[key[0]]._cells[(key[1], key[2])]
        cached = self.trees.get(key)
        tree = cached[1] if cached is not None and cached[0] == cell.value else E.parse(cell.value, key[0])
        return [x for ref in _value_refs(tree) for x in self.cells(ref)]

    def of(self, key):
        stack = [key]
        while stack:
            k = stack[-1]
            if k in self.memo:
                stack.pop()
                continue
            cell = self.b.wb[k[0]]._cells.get((k[1], k[2]))
            if cell is None or cell.data_type != 'f':
                if cell is None or cell.value is None or k in self.settings:
                    self.memo[k] = 0
                else:
                    self.memo[k] = 1 << self.bit.setdefault(k, len(self.bit))
                stack.pop()
                continue
            todo = [x for x in self.refs(k) if x not in self.memo]
            if todo:
                stack.extend(todo)
                continue
            bits = 0
            for x in self.refs(k):
                bits |= self.memo[x]
            self.memo[k] = bits
            stack.pop()
        return self.memo[key]

    def of_tree(self, tree, sheet):
        bits = 0
        for ref in _value_refs(tree):
            for x in self.cells(ref):
                bits |= self.of(x)
        return bits


def _terminal(b, key):
    """Follow pure links to the cell they end at."""
    seen = set()
    while key not in seen:
        seen.add(key)
        cell = b.wb[key[0]]._cells.get((key[1], key[2]))
        if cell is None or cell.data_type != 'f' or not W.LINK_RE.match(cell.value):
            return key
        sheet, ref = cell.value[1:].rsplit('!', 1)
        m = re.match(r'\$?([A-Z]+)\$?(\d+)$', ref)
        key = (sheet.strip("'"), int(m.group(2)), W.col(m.group(1)))
    return key


def self_comparisons(b):
    """Every Checks test that compares a figure with itself, directly or through cells built from it: the two sides
    end at the same cell; or, for a test of typed figures or of the engine, both sides reach a typed cell in common;
    or a comparison, difference or ratio in the formula a side ends at has the same typed cells on both its sides."""
    lv = Leaves(b)
    ws = b.s['Checks'].ws
    bad = []
    for r, kind in sorted(b.test_kind.items()):
        a, z = _terminal(b, ('Checks', r, 5)), _terminal(b, ('Checks', r, 6))
        label = ws['B%d' % r].value
        if a == z:
            bad.append('%s: both sides end at %s!%s%d' % (label, a[0], W.L(a[2]), a[1]))
            continue
        if kind in ('input', 'engine') and lv.of(a) & lv.of(z):
            bad.append('%s: both sides read the same typed cell' % label)
        for side in (a, z) if kind == 'input' else ():
            # A flag or count that tests typed figures: no comparison, difference or ratio inside it may set two
            # different cells against each other when both are built from the same typed figures.
            cell = b.wb[side[0]]._cells.get((side[1], side[2]))
            if cell is None or cell.data_type != 'f':
                continue
            stack = [E.parse(cell.value, side[0])]
            while stack:
                n = stack.pop()
                if n[0] == 'bin':
                    if n[1] in ('/', '-', '<', '>', '<=', '>=', '=', '<>'):
                        x, y = lv.of_tree(n[2], side[0]), lv.of_tree(n[3], side[0])
                        direct = [{c for ref in _value_refs(t) for c in lv.cells(ref)} for t in (n[2], n[3])]
                        if x and x == y and direct[0] != direct[1]:
                            bad.append('%s: %s!%s%d compares cells built from the same typed figures' % (label, side[0], W.L(side[2]), side[1]))
                    stack.extend((n[2], n[3]))
                elif n[0] == 'neg':
                    stack.append(n[1])
                elif n[0] == 'call' and n[1] not in STRUCTURAL:
                    stack.extend(n[2])
    return bad


def formulas_without_cover(b):
    """{sheet: (formulas no ISFORMULA count covers, formulas no row test recomputes)}."""
    iso, rt = set(), set()
    for ws in b.wb.worksheets:
        for (r, c), cell in ws._cells.items():
            if cell.data_type != 'f':
                continue
            if 'ISFORMULA(' in cell.value:
                for node in E.references(E.parse(cell.value, ws.title)):
                    if node[0] == 'cell':
                        iso.add((node[1], node[2], node[3]))
                    else:
                        iso.update((node[1], rr, cc) for rr in range(node[2], node[4] + 1) for cc in range(node[3], node[5] + 1))
            for m in re.finditer(r'\(\$?([A-Z]{1,3})\$?(\d+)<>\(', cell.value):
                rt.add((ws.title, int(m.group(2)), W.col(m.group(1))))
    out = {}
    for ws in b.wb.worksheets:
        f = {(ws.title, r, c) for (r, c), cell in ws._cells.items() if cell.data_type == 'f'}
        plain = {x for x in f if not W.LINK_RE.match(ws._cells[(x[1], x[2])].value)
                 and not ws._cells[(x[1], x[2])].value.startswith('=0+(')}
        out[ws.title] = (f - iso, plain - rt)
    return out


def cover_after(b, values, edits):
    """Cover's six lines after ``edits`` [(sheet, ref, value or function of the old value)], evaluated again from the
    cells they reach; the workbook is restored after."""
    wb, saved, touched = b.wb, [], set()
    for sheet, ref, value in edits:
        cell = wb[sheet][ref]
        saved.append((cell, cell.value, cell.data_type))
        if callable(value):
            value = value(values[(sheet, cell.row, cell.column)] if cell.data_type == 'f' else cell.value)
        if isinstance(value, str) and not value.startswith('='):
            cell.set_text(value)
        else:
            cell.value = value
        touched.add((sheet, cell.row, cell.column))
    try:
        for key in touched:
            cell = wb[key[0]]._cells[(key[1], key[2])]
            if cell.data_type == 'f':
                b.graph.add(key, cell.value)
        got, _ = E.evaluate(wb, known=values, stale=touched | b.graph.downstream(touched), trees=b.graph.trees)
    finally:
        for cell, value, kind in reversed(saved):
            if kind == 's':
                cell.set_text(value)
            else:
                cell.value = value
        for key in touched:
            cell = wb[key[0]]._cells[(key[1], key[2])]
            if cell.data_type == 'f':
                b.graph.add(key, cell.value)
    return tuple(got.get(('Cover', b.cover_rows[k], 3)) for k in ('master', 'master2', 'typed', 'settings', 'engine', 'changed'))


class FiveRunsTest(unittest.TestCase):
    """Engine parity and the structural rules on every fixture run."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        # Walmart is built with its company extras, as the report uses it; the other four are generic runs.
        cls.built = {t: build(t, cls.tmp, extras=load(t, 'extras') if t == 'WMT' else None) for t in TICKERS}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_engine_parity(self):
        for t, (summary, b, values, out) in self.built.items():
            with self.subTest(t):
                self.assertEqual((summary['master'], summary['master2'], summary['engine']), ('OK', 'OK', 'OK'),
                                 summary.get('failing'))
                self.assertEqual(summary['error_values'], [])
                self.assertEqual(summary['not_covered'], [])
                self.assertGreaterEqual(summary['engine_tests'], 90)
                self.assertGreaterEqual(summary['cases'], 70)
                self.assertTrue(os.path.exists(out) and os.path.exists(out + '.keys.json'))

    def test_base_value_equals_the_engine(self):
        for t, (summary, b, values, out) in self.built.items():
            with self.subTest(t):
                vps = values[('DCF', b.dcf.k['vps'], 5)]
                engine = b.run.val['scenarios']['base']['per_share_value']
                self.assertAlmostEqual(vps, engine, delta=1e-9 * abs(engine))

    def test_twelve_sheets_and_historicals_name(self):
        for t, (summary, b, values, out) in self.built.items():
            with self.subTest(t):
                names = [ws.title for ws in b.wb.worksheets]
                self.assertEqual(names, list(W.SHEETS))
                self.assertIn('Historicals', names)
                self.assertNotIn('History', names)

    def test_every_formula_passes_the_lint_and_has_a_cached_value(self):
        for t, (summary, b, values, out) in self.built.items():
            with self.subTest(t):
                n = 0
                for ws in b.wb.worksheets:
                    for (r, c), cell in cells(ws):
                        if is_formula(cell):
                            W.lint(cell.value, ws.title)
                            self.assertIsNotNone(cell.cached_value, '%s!%s%d' % (ws.title, W.L(c), r))
                            n += 1
                self.assertEqual(n, len([k for k in values if k[0] in W.SHEETS]))

    def test_cached_values_reevaluate_the_same(self):
        summary, b, values, out = self.built['KO']
        again, _ = E.evaluate(b.wb)
        for key, value in again.items():
            cell = b.wb[key[0]]._cells[(key[1], key[2])]
            cached = cell.cached_value
            if isinstance(value, float):
                self.assertAlmostEqual(cached, value, delta=1e-9 * max(1.0, abs(value)), msg=str(key))
            elif isinstance(value, E.XLError):
                self.fail('error value at %s' % (key,))
            else:
                self.assertEqual(cached, 0 if value is None else value, str(key))

    def test_colours_follow_the_cell_kind(self):
        for t, (summary, b, values, out) in self.built.items():
            with self.subTest(t):
                for ws in b.wb.worksheets:
                    for (r, c), cell in cells(ws):
                        font = cell.font
                        rgb = (font.color.rgb or '')[-6:] if font is not None and font.color is not None else W.BLACK
                        if is_formula(cell):
                            pure_link = re.fullmatch(r"=[A-Za-z]+!\$?[A-Z]+\$?\d+", cell.value)
                            if pure_link:
                                self.assertEqual(rgb, W.GREEN, '%s!%s%d %s' % (ws.title, W.L(c), r, cell.value))
                            elif '!' not in cell.value:
                                self.assertEqual(rgb, W.BLACK, '%s!%s%d %s' % (ws.title, W.L(c), r, cell.value))
                        elif isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool) and c >= 5:
                            self.assertEqual(rgb, W.BLUE, '%s!%s%d typed %r' % (ws.title, W.L(c), r, cell.value))

    def test_every_text_cell_is_written_as_text(self):
        # Model-written and source-derived text goes through set_text(), so it can never become a formula.
        for t, (summary, b, values, out) in self.built.items():
            with self.subTest(t):
                for ws in b.wb.worksheets:
                    for (r, c), cell in cells(ws):
                        if isinstance(cell.value, str) and not is_formula(cell):
                            self.assertIn((ws.title, r, c), b.text_cells, '%s!%s%d' % (ws.title, W.L(c), r))
                            self.assertEqual(cell.data_type, 's')

    def test_keys_the_walmart_renderer_reads(self):
        reads = json.load(open(os.path.join(FIX, 'renderer-keys.json'), encoding='utf-8'))['keys']
        summary, b, values, out = self.built['WMT']
        keys = json.load(open(out + '.keys.json', encoding='utf-8'))
        missing = []
        for item in reads:
            key, section = item['key'], item['section']
            if section == 'CK':
                i, sub = re.match(r'CK\[(\d+)\]\.(\w+)', key).groups()
                ok = int(i) < len(keys['CK']) and sub in keys['CK'][int(i)]
            else:
                sub = key.split('.', 1)[1] if '.' in key else key
                ok = sub in (keys.get(section) or {}) if isinstance(keys.get(section), dict) else key in keys
                if sub in EXTRAS_ONLY:
                    continue
            if not ok:
                missing.append(key)
        self.assertEqual(missing, [])

    def test_print_scale_and_paper(self):
        for t, (summary, b, values, out) in self.built.items():
            with self.subTest(t):
                for name, p in summary['print'].items():
                    self.assertGreaterEqual(p['scale'], 60, name)
                    self.assertIn(p['paper'], ('letter', 'legal'), name)

    def test_each_figure_typed_once_and_sourced(self):
        # Round 12, B1 and m2: no figure typed twice on Historicals; m3: every typed number carries a source ID.
        for t, (summary, b, values, out) in self.built.items():
            with self.subTest(t):
                ws = b.s['Historicals'].ws
                seen, twice = {}, []
                for (r, c), cell in sorted(ws._cells.items()):
                    if c >= 5 and isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool) and cell.value:
                        label = ws._cells.get((r, 2))
                        key = (label.value if label is not None else None, c, round(abs(cell.value), 9))
                        if key in seen:
                            twice.append('%s rows %d and %d' % (key[0], seen[key], r))
                        seen[key] = r
                self.assertEqual(twice, [])
                for name in ('Inputs', 'Historicals', 'Peers'):
                    ws = b.s[name].ws
                    ids = {r for (r, c), cell in ws._cells.items() if c > 4 and isinstance(cell.value, str)
                           and re.fullmatch(r'[A-Z]{1,2}\d{0,2}', cell.value or '')}
                    missing = [W.L(c) + str(r) for (r, c), cell in sorted(ws._cells.items())
                               if c >= 5 and isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool)
                               and not ((ws._cells.get((r, 4)) is not None and ws._cells[(r, 4)].value) or ids)]
                    self.assertEqual(missing, [], name)

    def test_a_rate_beside_millions_still_trips_its_checks(self):
        # Round 12 rerun: a premium pointed at another month, a bound on Historicals and an engine rate changed a
        # little, on every company; each must read ERROR whatever the magnitudes beside it.
        for t, (summary, b, values, out) in self.built.items():
            I, H = b.s['Inputs'], b.s['Historicals']
            cases = [[('Inputs', 'E%d' % I.k['erp'], '=Historicals!$F$%d' % H.k['m_first'])],
                     [('Historicals', 'E%d' % H.k['m_step'], H.ws['E%d' % H.k['m_step']].value * 10)],
                     [('Inputs', 'E%d' % b.engine_rows['e_r0'], I.ws['E%d' % b.engine_rows['e_r0']].value + 0.001)]]
            for edits in cases:
                with self.subTest(t, edit=edits[0][1]):
                    saved, touched = [], set()
                    for sheet, ref, value in edits:
                        cell = b.wb[sheet][ref]
                        saved.append((cell, cell.value, cell.cached_value if cell.data_type == 'f' else None))
                        cell.value = value
                        touched.add((sheet, cell.row, cell.column))
                    try:
                        got, _ = E.evaluate(b.wb, known=values, stale=touched | b.graph.downstream(touched), trees=b.graph.trees)
                    finally:
                        for cell, value, cached in saved:
                            cell.value = value
                            if cached is not None:
                                cell.cached_value = cached
                    self.assertEqual(got[('Cover', b.cover_rows['master'], 3)], 'ERROR')

    def test_no_check_compares_a_figure_with_itself(self):
        # Review 2, M2: walk the dependency graph of every check on all five runs.
        for t, (summary, b, values, out) in self.built.items():
            with self.subTest(t):
                self.assertEqual(self_comparisons(b), [])

    def test_case_labels_are_unique_and_carry_their_figure(self):
        # Review 2, m3: four repeated labels in every workbook; levels and steps named by number only.
        for t, (summary, b, values, out) in self.built.items():
            with self.subTest(t):
                labels = [c['label'] for c in b.cases['cases']]
                self.assertEqual(len(labels), len(set(labels)))
                self.assertFalse([x for x in labels if re.search(r'level \d|step \d|first level|second level|: shorter|: longer', x)])
                keys = {c['key']: c['label'] for c in b.cases['cases']}
                if 'terminal_return_15_percent' in keys:
                    self.assertIn('15%', keys['terminal_return_15_percent'])

    def test_every_formula_has_a_count_and_a_row_test(self):
        # Review 2, M4: a formula typed over shows on some count, a formula edited on some row test. The few left
        # out are the sinks: the typed-over line and its displays, the sums of the row tests, and the sums Checks'
        # link tests compare (a change to either side of those shows in the test itself).
        for t, (summary, b, values, out) in self.built.items():
            with self.subTest(t):
                ch = b.s['Checks'].k
                lay = b.check_layout
                sinks_iso = {('Cover', b.cover_rows['typed'], 3), ('Cover', b.cover_rows['typed'], 4),
                             ('Summary', b.s['Summary'].k['typed'], 5), ('Summary', b.s['Summary'].k['typed'], 6),
                             ('Checks', ch['rt_b'], 5), ('Checks', lay['typed_all'], 5), ('Checks', lay['typed_status'], 5)}
                sinks_rt = set(sinks_iso) - {('Cover', b.cover_rows['typed'], 3), ('Summary', b.s['Summary'].k['typed'], 5)}
                for name in W.SHEETS:
                    sh = b.s[name]
                    if name != 'Checks':
                        vc = W.col(sh.k.get('errors_col', 'E'))
                        sinks_rt |= {(name, sh.k['recalc_int'], vc)} | {(name, r, vc) for r in b.no_int_tests.get(name, set())}
                for name, (no_iso, no_rt) in formulas_without_cover(b).items():
                    left = {x for x in no_iso if x not in sinks_iso and not (x[0] == 'Checks' and x[2] == W.col('L'))}
                    self.assertEqual(sorted(left), [], name + ': no ISFORMULA count')
                    self.assertEqual(sorted(x for x in no_rt if x not in sinks_rt), [], name + ': no row test')

    def test_margins_the_price_requires_are_exact_or_na(self):
        # Review 2, M3: every margin Summary and Sensitivity show is a number only where its solve is exact and
        # inside the engine's search; Apple's base margin, which the engine cannot reach, shows n.a.
        for t, (summary, b, values, out) in self.built.items():
            with self.subTest(t):
                flag = {'req_x': 'lin_s', 'y10_x': 'lin_r'}
                for key, field in b.shown_margins:
                    blk = b.blocks[key]
                    v = values[('Cases', blk[field], 5)]
                    if isinstance(v, float):
                        self.assertEqual(values[('Cases', blk[flag[field]], 5)], 1.0, (key, field))
                        self.assertLessEqual(v, 1.0)
                S = b.s['Summary']
                cells = [values[('Summary', S.k[k], c)] for k in ('s_req', 's_y10') for c in (5, 6, 7)]
                self.assertTrue(all(isinstance(x, float) or x == 'n.a.' for x in cells))
                pr = {x['input']: x for x in (b.run.val.get('price_requirements') or {}).get('rows') or []}
                if (pr.get('ebit_margin') or {}).get('status') == 'not_reachable':
                    self.assertEqual(values[('Summary', S.k['s_req'], 6)], 'n.a.')
                proofs = {c['proof_of'] for c in b.cases['cases'] if c.get('proof_of')}
                self.assertTrue({'scenario_bear', 'scenario_base', 'scenario_bull'} <= proofs)

    def test_review2_slips_that_shrink_or_sit_in_the_case_table_read_error(self):
        # Review 2, M1: the debt lines a tenth or a thousandth of themselves, the part due in a year ten times over,
        # a fixed return typed as a whole number or a tenth, a gross margin path a tenth of itself, a diagnostic ratio
        # ten times over: each reads ERROR on the Cover.
        for t in ('AAPL', 'WMT'):
            summary, b, values, out = self.built[t]
            I, H = b.s['Inputs'].k, b.s['Historicals'].k
            edits = [[('Historicals', 'S%d' % H['st_ltd'], lambda v: v * 0.1)],
                     [('Historicals', 'S%d' % H['st_ltd'], lambda v: v * 0.001)],
                     [('Historicals', 'S%d' % H['st_ltdc'], lambda v: v * 10)],
                     [('Inputs', 'L%d' % I['cb_terminal_return_15_percent'], lambda v: v * 100)],
                     [('Inputs', 'L%d' % I['cb_terminal_return_15_percent'], lambda v: v * 0.1)],
                     [('Inputs', '%s%d' % (c, I['sm1_0']), lambda v: v * 0.1) for c in 'GHIJKLMNOP']]
            flat = sorted(x for x in I if x.startswith('flat_capital'))
            if flat:
                edits.append([('Inputs', 'E%d' % I[flat[0]], lambda v: v * 10)])
            # A company's own reading typed on Inputs by the extras (Walmart's share of fee income kept, say).
            ws = b.s['Inputs'].ws
            for r in sorted(set(getattr(b, 'extras_input_rows', []))):
                typed = [c for c in 'EFGHIJKLMNOP' if ws._cells.get((r, W.col(c))) is not None
                         and ws['%s%d' % (c, r)].data_type != 'f' and isinstance(ws['%s%d' % (c, r)].value, float) and ws['%s%d' % (c, r)].value]
                if typed:
                    edits += [[('Inputs', '%s%d' % (typed[0], r), lambda v: v * 10)], [('Inputs', '%s%d' % (typed[0], r), lambda v: v * 0.1)]]
                    break
            # A reported figure Inputs links from Historicals in a unit of its own (Walmart's change in its gross
            # profit rate, in percent), ten times over and a tenth.
            from investmentideas.workbook_integrity import MONEY_FORMATS
            for sh, r, c in sorted(b.register_cells):
                cell = ws._cells[(r, c)]
                m = re.fullmatch(r"=Historicals!\$?([A-Z]+)\$?(\d+)", cell.value) if cell.data_type == 'f' else None
                if m and cell.number_format not in MONEY_FORMATS and values.get((sh, r, c)):
                    ref = m.group(1) + m.group(2)
                    edits += [[('Historicals', ref, lambda v: v * 10)], [('Historicals', ref, lambda v: v * 0.1)]]
                    break
            for e in edits:
                with self.subTest(t, edit=e[0][1]):
                    self.assertIn('ERROR', cover_after(b, values, e)[:4])

    def test_review2_whatifs_stay_inputs_changed(self):
        for t in ('KO', 'WMT'):
            summary, b, values, out = self.built[t]
            I, H = b.s['Inputs'].k, b.s['Historicals'].k
            sg = 'sg1_0' if 'sg1_0' in I else 'g1'
            for e in ([('Inputs', 'E%d' % I['set1'], lambda v: v + 0.03)], [('Inputs', 'K%d' % I[sg], lambda v: v + 0.02)],
                      [('Historicals', 'S%d' % H['st_cash'], lambda v: v * 1.1)], [('Inputs', 'E%d' % I['kd'], lambda v: v + 0.01)]):
                with self.subTest(t, edit=e[0][1]):
                    got = cover_after(b, values, e)
                    self.assertEqual(got[:4], ('OK', 'OK', 'OK', 'OK'))

    def test_review2_integrity_layer_cannot_be_switched_off_unseen(self):
        # Review 2, M4: a count typed over, both masters edited, a register flag and the no-change test edited, a
        # tolerance changed in all four of its cells, the Cover's master typed over: each shows on the Cover.
        for t in ('AAPL', 'WMT'):
            summary, b, values, out = self.built[t]
            I, H, D = b.s['Inputs'].k, b.s['Historicals'].k, b.dcf.k
            lay = b.check_layout
            sg = 'sg1_0' if 'sg1_0' in I else 'g1'
            ws = b.s['Inputs'].ws
            reg = next(r for kind, r in b.register if kind == 'n' and ('G%d:P%d' % (I[sg], I[sg])) in (ws['F%d' % r].value or ''))
            cases = {
                'count typed 0, then a formula typed over': [('DCF', 'E%d' % b.s['DCF'].k['typed_over'], 0),
                                                             ('DCF', 'K%d' % D['ebit'], lambda v: v)],
                'both masters edited, then a growth x100': [('Checks', 'I%d' % lay['master'], '="OK"'),
                                                            ('Checks', 'I%d' % lay['master2'], '="OK"'),
                                                            ('Inputs', 'I%d' % I[sg], lambda v: v * 100)],
                'register flag and the no-change test edited, then a growth moved': [
                    ('Inputs', 'K%d' % reg, '=0'), ('Checks', 'E%d' % lay['m5'], '=0'), ('Inputs', 'K%d' % I[sg], lambda v: v + 0.02)],
                'a tolerance in all four cells, then a return formula edited': [('Inputs', '%s%d' % (c, I['tol_r']), 0.5) for c in 'EFGH'] + [
                    ('Historicals', 'S%d' % H['roic'], '=(%s)*1.2' % b.s['Historicals'].ws['S%d' % H['roic']].value[1:])],
                'Cover master typed OK': [('Cover', 'C%d' % b.cover_rows['master'], 'OK')],
                'Cover error count edited, then an error value there': [
                    ('Cover', 'C%d' % b.s['Cover'].k['errors'], '=0'), ('Cover', 'C%d' % (b.cover_rows['changed'] + 3), '=1/0')],
            }
            for name, e in cases.items():
                with self.subTest(t, case=name):
                    self.assertIn('ERROR', cover_after(b, values, e)[:4])

    def test_every_cited_source_is_listed(self):
        for t, (summary, b, values, out) in self.built.items():
            with self.subTest(t):
                ws = b.s['Sources'].ws
                listed = {cell.value for (r, c), cell in cells(ws) if c == 2 and isinstance(cell.value, str)}
                self.assertTrue(b.cited <= listed, sorted(b.cited - listed))


class WalmartExtrasTest(unittest.TestCase):
    """Walmart's company extras: the filings-pack rows, the cases report v3.8 cites and the Advantage grid."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.extras = load('WMT', 'extras')
        cls.summary, cls.b, cls.values, cls.out = build('WMT', cls.tmp, extras=cls.extras)
        cls.keys = json.load(open(cls.out + '.keys.json', encoding='utf-8'))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def vps(self, key):
        return self.values[('Cases', self.b.blocks[key]['vps'], 5)]

    def test_checks_pass(self):
        self.assertEqual((self.summary['master'], self.summary['master2'], self.summary['engine']), ('OK', 'OK', 'OK'))
        self.assertEqual(self.summary['error_values'], [])

    def test_every_key_the_renderer_reads(self):
        reads = json.load(open(os.path.join(FIX, 'renderer-keys.json'), encoding='utf-8'))['keys']
        missing = []
        for item in reads:
            key, section = item['key'], item['section']
            if section == 'CK':
                i, sub = re.match(r'CK\[(\d+)\]\.(\w+)', key).groups()
                ok = int(i) < len(self.keys['CK']) and sub in self.keys['CK'][int(i)]
            else:
                sub = key.split('.', 1)[1] if '.' in key else key
                ok = sub in (self.keys.get(section) or {})
            if not ok:
                missing.append(key)
        self.assertEqual(missing, [])

    def test_the_report_numbering_reproduces_the_prototype(self):
        # The 21 numbered cases of the hand-built workbook, to the cent (22 to 25 are proofs at the price).
        for key, value in self.extras['old_case_values'].items():
            if value is not None:
                self.assertAlmostEqual(self.vps(key), value, delta=0.005, msg=key)
        self.assertEqual(self.keys['case_keys'][:3], ['scenario_base', 'scenario_bear', 'scenario_bull'])

    def test_no_cached_text_passes_the_cell_limit_and_the_big_joins_split(self):
        longest = max(WI._len16(v) for v in self.values.values() if isinstance(v, str))
        self.assertLess(longest, 32767)
        self.assertTrue([k for k in self.b.s['Checks'].k if k.startswith('lk_t_Checks_')])

    def test_cases_report_v38_cites(self):
        # Base case at other shares kept and the fee paths, section 8 of v3.8; on the base case rebased for report v4.3
        # ($33, $30, $28; $51, $129, $35).
        for key, value in (('fee_kept_half', 33), ('fee_kept_us', 30), ('fee_kept_rep', 28), ('fee_hold_half', 51),
                           ('fee_hold_half_aug15', 129), ('fee_fade_half', 35)):
            self.assertEqual(round(self.vps(key)), value, key)

    def test_advantage_asks_the_two_fee_questions(self):
        ws = self.b.s['Advantage'].ws
        labels = [cell.value for (r, c), cell in cells(ws) if c == 2 and isinstance(cell.value, str)]
        self.assertIn('Fee income: can a rival copy it?', labels)
        self.assertIn('Fee income: will Walmart keep it?', labels)

    def test_signs_follow_round_10(self):
        H = self.b.s['Historicals']
        self.assertLess(H.ws['S%d' % H.k['st_ap']].value, 0)
        self.assertLess(self.values[('Historicals', H.k['buy_cash'], W.col('S'))], 0)
        self.assertGreater(self.values[('Historicals', H.k['buy_px'], W.col('S'))], 0)

    def inp(self, key, column='E'):
        return self.values[('Inputs', self.b.s['Inputs'].k[key], W.col(column))]

    def sens(self, key, column):
        return self.values[('Sensitivity', self.b.s['Sensitivity'].k[key], W.col(column))]

    def test_round11_readings_of_what_was_kept(self):
        # Report v4.0, section 8: every reading on one basis, and the range that counts every cost (3% to about half).
        for rid, share in (('rep', 0.034), ('pp', 0.211), ('sbc', 0.569), ('us2', 0.248), ('usq', 0.355), ('tar', 0.524)):
            self.assertAlmostEqual(self.inp('kr_%s_k' % rid), share, delta=0.0006, msg=rid)
        self.assertAlmostEqual(self.inp('kr_lo'), self.inp('kr_rep_k'), places=12)
        # Round 12: the attributed tariff reading left the range; the first half of FY2027 on the defined measure tops it.
        self.assertAlmostEqual(self.inp('kr_hi'), self.inp('kr_h1_k'), places=12)
        self.assertLess(self.inp('kr_l12_g'), 0)          # no gain to keep over fifteen years
        # The fee cases read their shares from the readings, so the two figures cannot drift apart.
        self.assertEqual(self.inp('fp_k_us'), self.inp('kr_us2_k'))
        self.assertEqual(self.inp('fp_k_rep'), self.inp('kr_rep_k'))

    def test_round11_cases_report_v40_cites(self):
        # Values on the base case rebased for report v4.3 (run 2026-11-29-WMT-base-rebased).
        expect = {'fee_kept_pp': 30.03, 'fee_kept_usq': 31.38, 'fee_ceil_2': 34.42, 'fee_ceil_4': 41.28, 'fee_ceil_6': 46.81,
                  'fee_ceil_6_aug15': 118.56, 'fee_grid_b_2': 35.06, 'fee_grid_0_0': 30.30, 'fee_grid_2_1_aug15': 117.29,
                  'fee_grid_2_2_aug15': 139.40, 'fee_grid_3_1_aug15': 145.86, 'gg_f15a_9': 126.90, 'gg_f15a_10': 135.46}
        for key, value in expect.items():
            self.assertAlmostEqual(self.vps(key), value, delta=0.006, msg=key)
        # The grid's half-kept cell at the base case's growth is the fee case itself.
        self.assertAlmostEqual(self.vps('fee_grid_b_0'), self.vps('fee_kept_us'), delta=0.05)
        numbers = [c['number'] for c in self.b.cases['cases']]
        self.assertEqual(numbers, list(range(1, len(numbers) + 1)))
        self.assertEqual([c['group'] for c in self.b.cases['cases'][-4:]], ['proof'] * 4)

    def test_round11_fee_illustration_uses_the_floor(self):
        # The price's row on Sensitivity measures against the 7.3% of the most generous terms, as Exhibit 25 prints it.
        self.assertAlmostEqual(self.sens('f_mpx', 'E'), self.values[('Cases', self.b.blocks['aug21_15']['y10'], 5)], places=12)
        self.assertAlmostEqual(self.sens('f_kp', 'F'), 0.648, delta=0.001)
        self.assertAlmostEqual(self.sens('f_kp', 'G'), 0.390, delta=0.001)

    def test_round11_signposts_read_the_proof_case(self):
        S = self.b.s['Sensitivity']
        proof = self.b.blocks['proof_ramp_aug21_15']
        for t, c in enumerate('GHIJKLMNOP'):
            fy = 2027 + t
            self.assertEqual(S.ws['H%d' % S.k['sg_m%d' % fy]].value, '=Cases!$%s$%d' % (c, proof['mg']))
        self.assertAlmostEqual(self.sens('sg_m2036', 'H'), self.values[('Cases', proof['y10'], 5)], places=12)
        self.assertAlmostEqual(self.sens('sg_m2029', 'I'), 0.00045, delta=0.00002)
        self.assertAlmostEqual(self.sens('sg_m2032', 'J'), 0.00681, delta=0.00002)
        self.assertAlmostEqual(self.sens('sg_mem2030', 'H'), 19140, delta=2)

    def test_round12_first_half_on_the_defined_measure(self):
        # Report v4.1, Exhibit 19: the first half of FY2027 on the page-2 measure (66% as reported, no gain before the refunds),
        # and the range before one-time items (21% to 36%).
        self.assertAlmostEqual(self.inp('kr_h1_g'), 0.00639, delta=0.00001)
        self.assertAlmostEqual(self.inp('kr_h1_r'), 0.00420, delta=0.00001)
        self.assertAlmostEqual(self.inp('kr_h1_k'), 0.657, delta=0.001)
        self.assertLess(self.inp('kr_h1x_g'), 0)
        self.assertLess(self.inp('kr_h1x_r'), 0)
        self.assertEqual(self.inp('kr_lo_x'), self.inp('kr_pp_k'))
        self.assertEqual(self.inp('kr_hi_x'), self.inp('kr_usq_k'))
        self.assertAlmostEqual(self.vps('fee_kept_h1'), 34.20, delta=0.006)

    def test_round12_cases_report_v41_cites(self):
        expect = {'fee_fade_half_aug15': 87.16, 'fee_ceil_2_k75': 37.60, 'fee_ceil_4_k75': 47.89, 'fee_ceil_6_k75': 56.19,
                  'fee_ceil_2_k75_aug15': 94.02, 'fee_ceil_4_k75_aug15': 118.91, 'fee_ceil_6_k75_aug15': 141.31}
        for key, value in expect.items():
            self.assertAlmostEqual(self.vps(key), value, delta=0.006, msg=key)
        # Every proof returns the price: the same points and the equal steps, on the base and the optimistic forecasts.
        price = self.values[('Cases', self.b.blocks['scenario_base']['px'], 5)]
        for src in ('scenario_base', 'aug21_15', 'rate_history_highest', 'aug21_25', 'opt_aug21_15', 'opt_aug21_25'):
            for kind in ('same', 'ramp'):
                self.assertAlmostEqual(self.vps('proof_%s_%s' % (kind, src)), price, delta=0.006)
        self.assertEqual([c['group'] for c in self.b.cases['cases'][-12:]], ['proof'] * 12)
        numbers = {c['key']: c['number'] for c in self.b.cases['cases']}
        self.assertEqual(numbers['gg_f15a_10'], 142)          # appended cases leave cases 1 to 142 where report v4.0 had them

    def test_round12_fee_share_that_meets_the_price(self):
        # Value is a straight line in the share kept, so two grid cells give the share exactly; the third tests the line.
        for c, share in (('H', 0.666), ('I', 0.404)):
            self.assertAlmostEqual(self.sens('ft_need', c), share, delta=0.001)
        for c in 'EFG':
            self.assertGreater(self.sens('ft_need', c), 1)
        for c in 'EFGHI':
            self.assertAlmostEqual(self.sens('ft_lin', c), 0, places=6)

    def test_round12_signposts_fee_route_and_fee_revenue(self):
        S = self.b.s['Sensitivity']
        I = self.b.s['Inputs']
        for t, c in enumerate('GHIJKLMNOP'):
            fy = 2027 + t
            self.assertEqual(S.ws['E%d' % S.k['sg_f%d' % fy]].value, '=Inputs!$%s$%d' % (c, I.k['fp_mgh']))
        self.assertAlmostEqual(self.sens('sg_f2031', 'G'), 0.0067, delta=0.0001)       # fee route above base by FY2031
        self.assertAlmostEqual(self.sens('sg_f2033', 'F'), 0.0040, delta=0.0001)       # and optimistic in FY2033
        self.assertAlmostEqual(self.sens('sg_fee2028', 'F'), 13116, delta=2)
        self.assertAlmostEqual(self.sens('sg_fee2028', 'H'), 16023, delta=2)
        self.assertAlmostEqual(self.inp('fs_g0'), 0.0384, delta=0.0001)
        self.assertAlmostEqual(self.inp('fs_g2'), 0.1417, delta=0.0001)
        self.assertAlmostEqual(self.sens('sg_g27_m', 'E'), 0.0438, delta=0.0001)
        self.assertAlmostEqual(self.sens('sg_g27_m', 'F'), 0.0399, delta=0.0001)

    def test_round13_cases_report_v42_cites(self):
        # Report v4.2's cases on the base case rebased for v4.3: the fee growth that meets the price at half kept (22% short, 23%
        # over), and the same points added from FY2028. Case 151 is v4.2's base case, the FY2027 step put back (round 14).
        price = self.values[('Cases', self.b.blocks['scenario_base']['px'], 5)]
        self.assertLess(self.vps('fee_thr_0_aug15'), price)
        self.assertGreater(self.vps('fee_thr_1_aug15'), price)
        self.assertAlmostEqual(self.vps('fee_thr_0_aug15'), 127.51, delta=0.006)
        self.assertAlmostEqual(self.vps('fee_thr_1_aug15'), 133.20, delta=0.006)
        I = self.b.s['Inputs']
        for src in ('rate_history_highest', 'aug21_15', 'aug21_25', 'opt_aug21_15', 'opt_aug21_25'):
            key = 'late_' + src
            self.assertAlmostEqual(self.vps(key), price, delta=0.005, msg=key)
            mg = [self.values[('Cases', self.b.blocks[key]['mg'], W.col(c))] for c in 'GHIJKLMNOP']
            path = [self.inp('m2' if 'opt' in src else 'm1', c) for c in 'GHIJKLMNOP']
            self.assertAlmostEqual(mg[0], path[0], places=12)                     # FY2027 left on the forecast path
            self.assertAlmostEqual(mg[1] - path[1], I.ws['E%d' % I.k['lp_x_' + src]].value, places=12)   # a typed input
        self.assertAlmostEqual(self.values[('Cases', self.b.blocks['late_aug21_15']['mg'], W.col('H'))], 0.0636, delta=0.0001)
        numbers = {c['key']: c['number'] for c in self.b.cases['cases']}
        self.assertEqual(numbers['fee_ceil_6_k75_aug15'], 150)                 # round 12's cases keep their numbers
        self.assertEqual([numbers['base_step'], numbers['late_opt_aug21_25']], [151, 158])
        # FY2027 so far before one-time items: adjusted operating income less the tariff refunds, nine months.
        self.assertAlmostEqual(self.sens('sg_n_m', 'E'), 0.03954, delta=0.00001)
        self.assertAlmostEqual(self.sens('sg_n_m', 'F'), 0.04263, delta=0.00001)
        self.assertAlmostEqual(self.sens('sg_n_oi', 'G'), -0.0156, delta=0.0001)

    def test_round14_base_case_rebased(self):
        # Report v4.3: the base case without the FY2027 step ($32, FY2027 margin 4.0%, 45% kept, fees at 10.2% a year), and
        # case 151, the step put back 0.5 points in every year, equal to run ef6ca14's base case on Checks.
        self.assertAlmostEqual(self.vps('scenario_base'), 32.26, delta=0.006)
        self.assertAlmostEqual(self.inp('m1', 'G'), 0.0400, delta=0.00005)
        I = self.b.s['Inputs']
        self.assertAlmostEqual(I.ws['P%d' % I.k['sm1_0']].value, 0.285, places=12)     # typed: the rebased path
        self.assertAlmostEqual(self.inp('fp_kb'), 0.450, delta=0.001)
        self.assertAlmostEqual(self.inp('fp_gb'), 0.102, delta=0.001)
        self.assertAlmostEqual(self.inp('os_step'), 0.005, places=12)
        self.assertAlmostEqual(self.vps('base_step'), 35.7153016, delta=1e-6)
        step = self.b.blocks['base_step']['mg']
        self.assertAlmostEqual(self.values[('Cases', step, W.col('G'))], 0.04335, delta=0.00001)
        self.assertAlmostEqual(self.inp('os_k'), 0.567, delta=0.001)
        self.assertAlmostEqual(self.inp('os_gb'), 0.1145, delta=0.0001)
        case = next(c for c in self.b.cases['cases'] if c['key'] == 'base_step')
        self.assertEqual((case['source'], case['engine']), ('RB', 35.71530162607931))
        # Advertising at the base case's fee growth falls short of best-in-class, which needs 11.5% a year.
        self.assertAlmostEqual(self.inp('fp_g2x'), 0.1145, delta=0.0001)
        self.assertAlmostEqual(self.inp('fp_ab'), 16907, delta=1)
        self.assertAlmostEqual(self.inp('fp_abs'), 0.0160, delta=0.0001)

    def test_case_reference_in_an_extras_formula(self):
        from investmentideas.workbook_data import template
        S = self.b.s['Sensitivity']
        row = self.b.blocks['scenario_base']['vps']
        self.assertEqual(template(self.b, S, '=Cases!$E$[case:scenario_base:vps]', 'E', list('EFGHIJ')), '=Cases!$E$%d' % row)


class LabeledGapsTest(unittest.TestCase):
    """A figure history or peers could not supply shows as n.a., drops out of medians, and is never nil."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        hist, peers = load('WMT', 'history'), load('WMT', 'peers')
        cls.year = 2018
        hist['annual']['lines']['cost_of_revenue']['values'].pop(str(cls.year))
        rival = [c for c in peers['companies'] if c.get('role') == 'peer' and c.get('status') == 'included'][0]
        cls.rival = rival['ticker']
        rival['figures']['operating_income']['value'] = None
        rival['history']['rows'][5]['revenue'] = None
        cls.summary, cls.b, cls.values, cls.out = build('WMT', cls.tmp, history=hist, peers=peers)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def value(self, sheet, key, column):
        return self.values.get((sheet, self.b.s[sheet].k[key], W.col(column)))

    def test_build_still_passes_every_check(self):
        self.assertEqual((self.summary['master'], self.summary['master2'], self.summary['engine']), ('OK', 'OK', 'OK'))
        self.assertEqual(self.summary['error_values'], [])
        self.assertEqual(self.summary['gaps']['valuation_cells_showing_na'], [])
        self.assertGreater(self.summary['gaps']['formulas_guarded'], 0)

    def test_history_gap_is_labeled_and_carried_through(self):
        H = self.b.s['Historicals']
        c = [col for fy, col in zip(range(2012, 2027), 'EFGHIJKLMNOPQRS') if fy == self.year][0]
        self.assertEqual(H.ws['%s%d' % (c, H.k['cost'])].value, G.GAP)
        self.assertEqual(self.value('Historicals', 'gp', c), G.GAP)
        self.assertEqual(self.value('Historicals', 'gm', c), G.GAP)
        margins = [self.value('Historicals', 'gm', x) for x in 'EFGHIJKLMNOPQRS']
        self.assertFalse(any(m == 0 for m in margins))
        self.assertIn('n.a. in fiscal %d' % self.year, H.ws['U%d' % H.k['cost']].value)

    def test_peer_gap_is_labeled_and_left_out_of_the_median(self):
        P = self.b.s['Peers']
        col = P.ws  # noqa
        rival_col = self.b.peer_cols[1 + [r['ticker'] for r in self.b.peer_rivals].index(self.rival)]
        self.assertEqual(P.ws['%s%d' % (rival_col, P.k['oi'])].value, G.GAP)
        self.assertEqual(self.value('Peers', 'opm', rival_col), G.GAP)
        others = [self.value('Peers', 'opm', c) for c in self.b.peer_cols[1:] if c != rival_col]
        self.assertAlmostEqual(self.value('Peers', 'opm', self.b.peer_median_col), statistics.median(others), places=12)
        self.assertEqual(self.value('Peers', 'mk_ee', rival_col), G.GAP)
        self.assertEqual(P.ws['%s%d' % (rival_col, P.k['rev15_5'])].value, G.GAP)
        self.assertEqual(self.value('Peers', 'm15_5', rival_col), G.GAP)

    def test_no_formula_reads_a_gap_as_nil(self):
        # Every formula on the analysis sheets that reads a typed gap directly says n.a. or skips it by rule.
        gaps = {(s, r, W.col(c)) for s, r, c, _reason, nil in self.b.gap_cells if not nil}
        for name in G.SHEETS:
            for (r, c), cell in cells(self.b.s[name].ws):
                if not is_formula(cell):
                    continue
                for sheet, c1, r1, c2, r2 in G.refs(cell.value, name):
                    if c2 is None and (sheet, r1, W.col(c1)) in gaps:
                        self.assertTrue('COUNT(' in cell.value or re.fullmatch(r"=[A-Za-z]*!?\$?[A-Z]+\$?\d+", cell.value),
                                        '%s!%s%d %s' % (name, W.L(c), r, cell.value))


class HeaderAndTextTest(unittest.TestCase):
    """A company name with & prints as text in headers; one starting with = stays text in cells."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def named(self, entity):
        class Named(W.Run):
            def __init__(self, folder):
                super().__init__(folder)
                self.entity = entity
        return build('KO', os.path.join(self.tmp, str(abs(hash(entity)))), run_class=Named)

    def test_ampersand_is_escaped_in_headers(self):
        summary, b, values, out = self.named('AT&T Inc.')
        for ws in b.wb.worksheets:
            self.assertIn('AT&&T Inc.', ws.oddHeader.left.text)
        with zipfile.ZipFile(out) as z:
            sheet = z.read('xl/worksheets/sheet1.xml').decode('utf-8')
        self.assertIn('AT&amp;&amp;T', sheet)

    def test_name_starting_with_equals_stays_text(self):
        summary, b, values, out = self.named('=HYPERLINK("x") Corp')
        hits = [(ws.title, r, c) for ws in b.wb.worksheets for (r, c), cell in cells(ws)
                if isinstance(cell.value, str) and cell.value.startswith('=HYPERLINK')]
        self.assertTrue(hits)
        for sheet, r, c in hits:
            self.assertEqual(b.wb[sheet]._cells[(r, c)].data_type, 's')


class WhatIfTest(unittest.TestCase):
    """Typing errors turn the master check; a deliberate change reads DIFFERS with the master OK."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.summary, cls.b, cls.values, cls.out = build('KO', cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def status(self, edits):
        wb = self.b.wb
        saved = {}
        for sheet, ref, value in edits:
            cell = wb[sheet][ref]
            saved[(sheet, ref)] = (cell.value, cell.data_type)
            cell.value = value
        try:
            values, _ = E.evaluate(wb)
        finally:
            for (sheet, ref), (value, kind) in saved.items():
                wb[sheet][ref].value = value
        S = self.b.s['Summary']
        return tuple(values[('Summary', S.k[k], 5)] for k in ('master', 'engine', 'master2'))

    def test_tax_rate_typed_as_a_whole_number(self):
        I = self.b.s['Inputs']
        self.assertIn('ERROR', self.status([('Inputs', 'E%d' % I.k['t1'], 25)]))

    def test_bridge_balance_typed_in_thousands(self):
        H = self.b.s['Historicals']
        ref = 'S%d' % H.k['bridge_first']
        self.assertIn('ERROR', self.status([('Historicals', ref, self.b.wb['Historicals'][ref].value * 1000)]))

    def test_tolerance_widened_is_caught(self):
        I = self.b.s['Inputs']
        self.assertIn('ERROR', self.status([('Inputs', 'E%d' % I.k['tol_c'], 1)]))

    def test_deliberate_treasury_move_reads_differs(self):
        H = self.b.s['Historicals']
        rf = self.b.wb['Historicals']['E%d' % H.k['rate_last']].value
        master, engine, master2 = self.status([('Historicals', 'E%d' % H.k['rate_last'], rf + 0.005)])
        self.assertEqual((master, engine, master2), ('OK', 'DIFFERS', 'OK'))


class IntegrityLayerTest(unittest.TestCase):
    """Round 12: every material error a user can make trips a check on its own (model-style 6.6 to 6.9, v1.9)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.summary, cls.b, cls.values, cls.out = build('KO', cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def cover(self, edits):
        """Cover's six status lines after ``edits`` [(sheet, ref, value or function of the old value)], evaluated
        again from the cells the edits reach."""
        wb, b = self.b.wb, self.b
        saved, touched = [], set()
        for sheet, ref, value in edits:
            cell = wb[sheet][ref]
            saved.append((cell, cell.value, cell.data_type))
            if callable(value):
                old = self.values[(sheet, cell.row, cell.column)] if cell.data_type == 'f' else cell.value
                value = value(old)
            if isinstance(value, str) and not value.startswith('='):
                cell.set_text(value)
            else:
                cell.value = value
            touched.add((sheet, cell.row, cell.column))
        try:
            stale = touched | b.graph.downstream(touched)
            values, _ = E.evaluate(wb, known=self.values, stale=stale, trees=b.graph.trees)
        finally:
            for cell, value, kind in reversed(saved):
                if kind == 's':
                    cell.set_text(value)
                else:
                    cell.value = value
        C = b.cover_rows
        return tuple(values.get(('Cover', C[k], 3)) for k in ('master', 'master2', 'typed', 'settings', 'engine', 'changed'))

    def alt(self):
        return [blk for key, blk in self.b.blocks.items() if blk.kind == 'full' and not key.startswith('scenario')][3].k

    def test_build_passes_every_check(self):
        self.assertEqual(self.cover([]), ('OK', 'OK', 'OK', 'OK', 'OK', 0))

    def test_every_formula_is_covered_by_a_typed_over_count(self):
        b = self.b
        for name in W.SHEETS:
            s = b.s[name]
            ws = s.ws
            covered = set()
            # The sheet's own count, and Checks' count across sheets (review 2, M4).
            for other in {name, 'Checks'}:
                ows = b.s[other].ws
                parts = [(r, c) for (r, c), cell in ows._cells.items() if cell.data_type == 'f' and 'ISFORMULA(' in cell.value]
                for r, c in parts:
                    for ref in E.references(E.parse(ows._cells[(r, c)].value, other)):
                        if ref[1] != name:
                            continue
                        if ref[0] == 'cell':
                            covered.add((ref[2], ref[3]))
                        else:
                            covered.update((rr, cc) for rr in range(ref[2], ref[4] + 1) for cc in range(ref[3], ref[5] + 1))
            count = (name, s.k['typed_over'], W.col(s.k.get('errors_col', 'E')) if name != 'Checks' else 5)
            down = {(r, c) for sh, r, c in b.graph.downstream([count]) if sh == name}
            formulas = {(r, c) for (r, c), cell in ws._cells.items() if cell.data_type == 'f'}
            missing = formulas - covered
            if name == 'Checks':
                missing -= {(s.k['rt_b'], 5), (s.k['typed_all'], 5), (s.k['typed_status'], 5)}
                missing -= {(r, W.col('L')) for r in {s.k['typed_over']} | set(b.checks_to_parts)}
            elif name in ('Cover', 'Summary'):
                row = b.cover_rows['typed'] if name == 'Cover' else s.k['typed']
                missing -= {(row, 3), (row, 4)} if name == 'Cover' else {(row, 5), (row, 6)}
            self.assertEqual(missing, set(), name)
        # Checks' count covers, across sheets, what each sheet's own count cannot: the count itself among them
        # (review 2, M4); only the typed-over line and its displays read Checks' count.
        ch = b.s['Checks']
        uncovered = {(sh, r) for sh, r, c in b.graph.downstream([('Checks', ch.k['typed_over'], 5)])}
        self.assertEqual(uncovered, {('Checks', ch.k['typed_all']), ('Checks', ch.k['typed_status']), ('Checks', ch.k['rt_b']),
                                     ('Checks', ch.k['typed_over']),
                                     ('Summary', b.s['Summary'].k['typed']), ('Cover', b.cover_rows['typed'])})
        dcf = b.s['DCF']
        self.assertNotIn(('DCF', dcf.k['typed_over'], 5), formulas_without_cover(b)['DCF'][0])
        self.assertNotIn(('Cover', b.cover_rows['master'], 3), formulas_without_cover(b)['Cover'][0])

    def test_every_formula_has_a_row_test(self):
        b = self.b
        for name, (first, last) in b.row_test_cols.items():
            ws = b.s[name].ws
            skip = b.integrity_rows[name] | {b.s[name].k['errors']}
            tests = {}
            for (r, c), cell in ws._cells.items():
                if W.col(first) <= c <= W.col(last) and cell.data_type == 'f':
                    tests.setdefault(r, '')
                    tests[r] += cell.value
            for (r, c), cell in ws._cells.items():
                if cell.data_type != 'f' or r <= 4 or r in skip or W.col(first) <= c <= W.col(last) or W.LINK_RE.match(cell.value):
                    continue
                self.assertIn('(%s%d<>(' % (W.L(c), r), tests.get(r, ''), '%s!%s%d' % (name, W.L(c), r))

    def test_typed_over_anywhere_reads_error(self):
        alt = self.alt()
        blk = self.b.blocks['scenario_bull'].k
        for edits in ([('Cases', 'E%d' % blk['tv'], lambda v: v * 1.1)],          # a scenario not in use
                      [('Cases', 'K%d' % alt['rev'], lambda v: v * 1.1)],          # an alternative case
                      [('Inputs', 'E%d' % self.b.s['Inputs'].k['erp'], lambda v: v + 0.01)]):   # a link
            master, master2, typed, settings, engine, changed = self.cover(edits)
            self.assertEqual((master, typed), ('ERROR', 'ERROR'), edits)

    def test_formula_edited_in_any_block_reads_error(self):
        alt = self.alt()
        got = self.cover([('Cases', 'E%d' % alt['spv'], '=SUM(G%d:O%d)' % (alt['pv'], alt['pv']))])
        self.assertEqual(got[:3], ('ERROR', 'ERROR', 'OK'))

    def test_link_pointed_elsewhere_reads_error(self):
        I, H = self.b.s['Inputs'], self.b.s['Historicals']
        got = self.cover([('Inputs', 'E%d' % I.k['erp'], '=Historicals!$F$%d' % H.k['m_first'])])
        self.assertEqual(got[0], 'ERROR')

    def test_settings_and_frozen_figures_cannot_be_loosened(self):
        I, D = self.b.s['Inputs'], self.b.dcf.k
        tv = ('DCF', 'E%d' % D['tv'], lambda v: v * 1.1)
        for edits in ([('Inputs', 'E%d' % I.k['tol_ps'], 1000), ('Inputs', 'F%d' % I.k['tol_ps'], 10000), tv],
                      [('Inputs', 'E%d' % I.k['tol_e_ps'], 1000)],
                      [('Inputs', 'E%d' % self.b.engine_rows['e_ev'], lambda v: v * 1.1)]):
            got = self.cover(edits)
            self.assertEqual((got[0], got[3]), ('ERROR', 'ERROR'), edits)

    def test_masters_typed_over_still_show_on_the_cover(self):
        ch, D = self.b.s['Checks'], self.b.dcf.k
        got = self.cover([('Checks', 'I%d' % ch.k['master'], 'OK'), ('Checks', 'I%d' % ch.k['master2'], 'OK'),
                          ('Checks', 'I%d' % ch.k['engine'], 'OK'), ('DCF', 'E%d' % D['tv'], lambda v: v * 1.1)])
        self.assertEqual(got[2], 'ERROR')

    def test_a_deliberate_change_differs_and_an_error_after_it_still_trips(self):
        H = self.b.s['Historicals']
        self.assertEqual(self.cover([('Inputs', 'E10', 'Optimistic')]), ('OK', 'OK', 'OK', 'OK', 'DIFFERS', 1))
        got = self.cover([('Inputs', 'E10', 'Optimistic'), ('Historicals', 'S%d' % H.k['sh_rep'], lambda v: v * 1000)])
        self.assertEqual(got[0], 'ERROR')

    def test_engine_differing_with_no_input_changed_reads_error(self):
        # A formula edited in a block no integrity test reads, with every input as saved (round 12, M5).
        blk = self.b.blocks['scenario_bear'].k
        got = self.cover([('Cases', 'E%d' % blk['spv'], '=SUM(G%d:O%d)' % (blk['pv'], blk['pv']))])
        self.assertEqual((got[0], got[5]), ('ERROR', 0))

    def test_share_counts_typed_once_and_tested_against_each_other(self):
        H, I = self.b.s['Historicals'], self.b.s['Inputs']
        self.assertTrue(self.b.dil_w_linked)
        self.assertEqual(H.ws['S%d' % H.k['sh_dil_w']].value, '=S%d' % H.k['sh'])
        self.assertEqual(self.cover([('Historicals', 'S%d' % H.k['sh_rep'], lambda v: v * 1000)])[0], 'ERROR')
        self.assertEqual(self.cover([('Historicals', 'S%d' % H.k['sh_out'], lambda v: v * 1000)])[0], 'ERROR')

    def test_no_figure_typed_twice_on_historicals(self):
        # A label typed with the same figure in the same column twice is one figure typed twice (rule 1.4).
        ws = self.b.s['Historicals'].ws
        seen, twice = {}, []
        for (r, c), cell in sorted(ws._cells.items()):
            if c >= 5 and isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool) and cell.value:
                label = ws._cells.get((r, 2))
                key = (label.value if label is not None else None, c, round(abs(cell.value), 9))
                if key in seen:
                    twice.append('%s rows %d and %d' % (key[0], seen[key], r))
                seen[key] = r
        self.assertEqual(twice, [])

    def test_every_typed_number_carries_a_source(self):
        for name in ('Inputs', 'Historicals', 'Peers'):
            ws = self.b.s[name].ws
            ids = {r for (r, c), cell in ws._cells.items() if c > 4 and isinstance(cell.value, str) and re.fullmatch(r'[A-Z]{1,2}\d{0,2}', cell.value or '')}
            missing = []
            for (r, c), cell in sorted(ws._cells.items()):
                if c >= 5 and isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool):
                    d = ws._cells.get((r, 4))
                    if not ((d is not None and d.value) or ids):
                        missing.append('%s!%s%d' % (name, W.L(c), r))
            self.assertEqual(missing, [], name)

    def test_print_fits_one_page_wide_and_the_cover_one_page(self):
        for ws in self.b.wb.worksheets:
            self.assertTrue(ws.sheet_properties.pageSetUpPr.fitToPage, ws.title)
            self.assertEqual(ws.page_setup.fitToWidth, 1, ws.title)
            self.assertEqual(ws.page_setup.fitToHeight, 1 if ws.title == 'Cover' else 0, ws.title)

    def test_terminal_value_guards_the_return_that_follows_the_rate(self):
        D = self.b.dcf.k
        self.assertTrue(self.b.s['DCF'].ws['E%d' % D['tv']].value.startswith('=IF('))
        self.assertEqual(self.b.s['DCF'].ws['E%d' % D['rf2']].number_format, W.F_S2C)
        self.assertNotIn('+0+', self.b.s['DCF'].ws['E%d' % D['mfin']].value)


class SplitTextJoinTest(unittest.TestCase):
    """A text join that would pass Excel's 32,767 characters to a cell is split into measured parts, each compared on
    its own: here the part size is lowered so the saved Coca-Cola run's joins split, as Walmart's 170 cases do."""
    LIMIT = 3000

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        with mock.patch.object(WI, 'TEXT_CHARS', cls.LIMIT):
            cls.summary, cls.b, cls.values, cls.out = build('KO', cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    cover = IntegrityLayerTest.cover

    def join_cells(self):
        """(sheet, row, label) of every joined-text cell of the integrity layer, split or not."""
        out = []
        for name, sh in self.b.s.items():
            out += [(name, r, key) for key, r in sh.k.items() if key.startswith(('lk_t_', 'lks_t_'))]
        return out

    def text(self, sheet, row):
        sh = self.b.s[sheet]
        return self.values.get((sheet, row, W.col(sh.k.get('errors_col', 'E'))), '')

    def parts(self, sheet, prefix):
        """Rows of ``sheet`` whose key starts with ``prefix`` and that hold text, in part order."""
        sh = self.b.s[sheet]
        keys = sorted((k for k in sh.k if k.startswith(prefix)), key=lambda k: int(k.rsplit('_', 1)[1]))
        return [sh.k[k] for k in keys if self.text(sheet, sh.k[k])]

    def first_ref(self, sheet, row):
        sh = self.b.s[sheet]
        formula = sh.ws['%s%d' % (sh.k.get('errors_col', 'E'), row)].value
        return formula[1:].split('&"|"&')[0].split('&IF(')[0]

    def test_the_build_passes_and_no_join_passes_the_limit(self):
        self.assertEqual((self.summary['master'], self.summary['master2'], self.summary['engine']), ('OK', 'OK', 'OK'))
        for sheet, row, key in self.join_cells():
            self.assertLessEqual(WI._len16(self.text(sheet, row)), self.LIMIT, (sheet, key))
        for row, label in self.checks_part_rows():
            self.assertLessEqual(WI._len16(self.values[('Checks', row, 5)]), self.LIMIT, label)

    def checks_part_rows(self):
        C = self.b.s['Checks']
        return [(r, k) for k, r in C.k.items() if k.startswith('lk_t_Checks_')]

    def test_the_joins_really_split(self):
        self.assertGreaterEqual(len(self.parts('Cases', 'lk_t_Inputs_')), 2)
        self.assertGreaterEqual(len(self.parts('Inputs', 'lks_t_Cases_')), 2)
        self.assertGreaterEqual(len(self.parts('Inputs', 'lks_t_Checks_')), 2)
        self.assertTrue(self.checks_part_rows())
        # Both sides in the same parts: the part on one sheet equals its counterpart on the other.
        for (a, b_) in zip(self.parts('Cases', 'lk_t_Inputs_'), self.parts('Inputs', 'lks_t_Cases_')):
            self.assertEqual(self.text('Cases', a), self.text('Inputs', b_))

    def test_text_typed_over_in_any_part_reads_error(self):
        edits = []
        for sheet, sh in self.b.s.items():
            for src in {k[len('lk_t_'):].rsplit('_', 1)[0] for k in sh.k if k.startswith('lk_t_') and sheet != 'Checks'}:
                rows = self.parts(sheet, 'lk_t_%s_' % src)
                if len(rows) > 1:
                    edits += [(sheet, self.first_ref(sheet, r)) for r in rows]
        for row, label in self.checks_part_rows():
            edits.append(('Checks', self.first_ref('Checks', row)))
        # The first part of a split Checks join sits on its test row (E there): its first cell, too.
        C = self.b.s['Checks']
        for src, (num_row, txt_row) in self.b.checks_link_tests.items():
            if 'lk_t_Checks_%s_1' % src in C.k:
                edits.append(('Checks', self.first_ref('Checks', txt_row)))
        self.assertGreater(len(edits), 3)
        self.assertEqual(self.cover([]), ('OK', 'OK', 'OK', 'OK', 'OK', 0))
        for sheet, ref in edits:
            with self.subTest(sheet=sheet, ref=ref):
                got = self.cover([(sheet, ref, lambda v: v + 'x')])
                self.assertEqual(got[0], 'ERROR', got)

    def test_a_text_link_in_a_later_part_pointed_elsewhere_reads_error(self):
        rows = self.parts('Cases', 'lk_t_Inputs_')
        ws = self.b.s['Cases'].ws
        sh = self.b.s['Cases']
        refs0 = ws['%s%d' % (sh.k.get('errors_col', 'E'), rows[0])].value[1:].split('&"|"&')
        self.assertEqual(self.cover([]), ('OK', 'OK', 'OK', 'OK', 'OK', 0))
        for r in rows[1:]:
            ref = self.first_ref('Cases', r)
            now = self.values[('Cases', ws[ref].row, ws[ref].column)]
            # Another text link on the sheet that reads a different text, so the join must change.
            other = next(x for x in refs0 if self.values[('Cases', ws[x].row, ws[x].column)] != now)
            with self.subTest(ref=ref):
                self.assertEqual(self.cover([('Cases', ref, ws[other].value)])[0], 'ERROR')

    def test_a_later_checks_part_pointed_elsewhere_reads_error(self):
        for row, label in self.checks_part_rows():
            with self.subTest(label):
                got = self.cover([('Checks', 'F%d' % row, '=Inputs!$E$%d' % self.b.s['Inputs'].k['erp'])])
                self.assertEqual(got[0], 'ERROR', got)


class SplitRegisterRowTest(unittest.TestCase):
    """A register row of inputs with several text cells splits the same way: each part has its saved copy and its test."""
    LIMIT = 60

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        with mock.patch.object(WI, 'TEXT_CHARS', cls.LIMIT):
            cls.summary, cls.b, cls.values, cls.out = build('KO', cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    cover = IntegrityLayerTest.cover

    def part_rows(self):
        ws = self.b.s['Inputs'].ws
        return [r for kind, r in self.b.register if kind == 't' and re.search(r', text, part \d+$', ws['B%d' % r].value)]

    def test_rows_split_in_parts_that_fit_and_the_build_passes(self):
        ws = self.b.s['Inputs'].ws
        rows = self.part_rows()
        self.assertTrue(any(ws['B%d' % r].value.endswith('part 2') for r in rows))
        self.assertEqual((self.summary['master'], self.summary['master2']), ('OK', 'OK'))
        for r in rows:
            cells = ws['F%d' % r].value[1:].split('&"|"&')
            if len(cells) > 1:
                self.assertLessEqual(WI._len16(self.values[('Inputs', r, 6)]), self.LIMIT)

    def test_text_changed_in_any_part_counts_as_an_input_changed(self):
        ws = self.b.s['Inputs'].ws
        rows = self.part_rows()
        self.assertEqual(self.cover([])[5], 0)
        for r in rows:
            ref = ws['F%d' % r].value[1:].split('&"|"&')[-1]
            with self.subTest(row=r, ref=ref):
                self.assertGreaterEqual(self.cover([('Inputs', ref, lambda v: v + 'x')])[5], 1)


class TextPartsTest(unittest.TestCase):
    """The split of one join into parts (workbook_integrity._text_parts)."""

    def test_what_fits_is_one_part(self):
        self.assertEqual(WI._text_parts([(10, 5)] * 20), [(0, 20)])
        self.assertEqual(WI._text_parts([]), [])

    def test_parts_stay_inside_the_character_limit_with_their_separators(self):
        runs = WI._text_parts([(10, 5)] * 7, max_chars=32)
        self.assertEqual(runs, [(0, 3), (3, 6), (6, 7)])
        for a, z in runs:
            self.assertLessEqual(10 * (z - a) + (z - a - 1), 32)

    def test_a_cell_longer_than_the_limit_is_a_part_of_its_own(self):
        self.assertEqual(WI._text_parts([(5, 5), (50, 5), (5, 5)], max_chars=20), [(0, 1), (1, 2), (2, 3)])

    def test_count_and_formula_limits(self):
        self.assertEqual(WI._text_parts([(1, 5)] * 5, max_count=2), [(0, 2), (2, 4), (4, 5)])
        self.assertEqual(WI._text_parts([(1, 5)] * 4, max_formula=17), [(0, 2), (2, 4)])

    def test_length_is_counted_in_utf16_units(self):
        self.assertEqual(WI._len16('ab'), 2)
        self.assertEqual(WI._len16('a\U0001F600'), 3)


class EvaluatorTest(unittest.TestCase):
    """The parts of the formula language the gap handling relies on."""

    def evaluate(self, setup):
        from investmentideas import xlsx
        wb = xlsx.Workbook()
        ws = wb.active
        ws.title = 'S'
        for ref, value in setup.items():
            if isinstance(value, str) and not value.startswith('='):
                ws[ref].set_text(value)
            else:
                ws[ref].value = value
        values, _ = E.evaluate(wb)
        return {ref: values.get(('S', ws[ref].row, ws[ref].column)) for ref in setup if str(setup[ref]).startswith('=')}

    def test_count_counts_numbers_only(self):
        got = self.evaluate({'A1': 1.5, 'A2': 'n.a.', 'A3': '=COUNT(A1:A2,A4)', 'A5': '=COUNTA(A1:A2)'})
        self.assertEqual(got['A3'], 1.0)
        self.assertEqual(got['A5'], 2.0)

    def test_sumif_and_countif_skip_text(self):
        got = self.evaluate({'A1': 2.0, 'A2': 'n.a.', 'A3': -3.0, 'B1': '=SUMIF(A1:A3,">0")-SUMIF(A1:A3,"<0")',
                             'B2': '=COUNTIF(A1:A3,">"&A1)', 'B3': '=MEDIAN(A1:A3)'})
        self.assertEqual(got['B1'], 5.0)
        self.assertEqual(got['B2'], 0.0)
        self.assertEqual(got['B3'], -0.5)

    def test_empty_string_in_arithmetic_is_value_error(self):
        got = self.evaluate({'A1': '=IF(1>0,"",0)', 'A2': '=A1+1'})
        self.assertIsInstance(got['A2'], E.XLError)
        self.assertEqual(got['A2'].code, '#VALUE!')

    def test_isformula_reads_contents_not_values(self):
        got = self.evaluate({'A1': 2.0, 'B1': '=A1*3', 'C1': '=SUMPRODUCT(1-ISFORMULA(A1:B1))', 'D1': '=IF(ISFORMULA(B1),0,1)'})
        self.assertEqual(got['C1'], 1.0)
        self.assertEqual(got['D1'], 0.0)

    def test_long_chains_evaluate_without_recursion(self):
        setup = {'A%d' % i: float(i) for i in range(1, 1201)}
        setup['B1'] = '=' + '+'.join('A%d' % i for i in range(1, 1201))
        self.assertEqual(self.evaluate(setup)['B1'], 1200 * 1201 / 2)

    def test_guarded_formula_says_na(self):
        got = self.evaluate({'A1': 'n.a.', 'A2': 4.0, 'A3': '=IF(COUNT(A1,A2)=COUNTA(A1,A2),A1/A2,"n.a.")'})
        self.assertEqual(got['A3'], 'n.a.')


class AggregateForecastTests(unittest.TestCase):
    def test_aggregate_forecast_keeps_its_research_and_development_path(self):
        from types import SimpleNamespace
        from investmentideas import workbook_model as model
        definitions = {name: {'growth_rates': [.05] * 10, 'ebit_margins': [.20] * 10, 'rnd_share_path': [.17] * 10}
                       for name, _ in model.SCENARIOS}
        builder = SimpleNamespace(run=SimpleNamespace(operating=None, plan={}, definitions=definitions))
        sheet = mock.Mock()
        sheet.k = {f'{label}{i}': offset + i for label, offset in (('g', 10), ('m', 20), ('d', 30)) for i in range(3)}
        model.build_operating(builder, sheet)
        for row in (30, 31, 32):
            sheet.v.assert_any_call('G', row, .17, W.F_PCT)
            sheet.v.assert_any_call('P', row, .17, W.F_PCT)


class HistoryLeaseRateLineTest(unittest.TestCase):
    """history.py reads roic.py's operating-lease rate (a pure ratio), so Historicals can rebuild lease interest."""

    def test_rate_line_is_collected_as_a_pure_unit(self):
        from investmentideas import roic
        lines = {line[0]: line for line in history_module.ANNUAL_LINES}
        for name in roic.RATES:
            self.assertIn(name, lines)
            self.assertEqual(lines[name][2], 'pure')
        self.assertTrue(history_module._unit_matches('pure', 'pure', 'USD'))
        self.assertFalse(history_module._unit_matches('USD', 'pure', 'USD'))


def _soffice():
    found = shutil.which('soffice')
    mac = '/Applications/LibreOffice.app/Contents/MacOS/soffice'
    return found or (mac if os.path.exists(mac) else None)


XCU = ('<?xml version="1.0" encoding="UTF-8"?>\n<oor:items xmlns:oor="http://openoffice.org/2001/registry" '
       'xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n'
       '<item oor:path="/org.openoffice.Office.Calc/Formula/Load"><prop oor:name="OOXMLRecalcMode" oor:op="fuse">'
       '<value>0</value></prop></item>\n</oor:items>\n')
NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


def read_values(path):
    """{(sheet, ref): (value, is_formula)} from an .xlsx, with the standard library."""
    z = zipfile.ZipFile(path)
    wbx = ET.fromstring(z.read('xl/workbook.xml'))
    rels = ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))
    target = {r.get('Id'): r.get('Target') for r in rels}
    strings = []
    if 'xl/sharedStrings.xml' in z.namelist():
        strings = [''.join(t.text or '' for t in si.iter(NS + 't')) for si in ET.fromstring(z.read('xl/sharedStrings.xml'))]
    out = {}
    for s in wbx.find(NS + 'sheets'):
        rid = s.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
        part = target[rid].lstrip('/')
        part = part if part.startswith('xl/') else 'xl/' + part
        for c in ET.fromstring(z.read(part)).iter(NS + 'c'):
            v, t = c.find(NS + 'v'), c.get('t')
            text = v.text if v is not None else None
            if t == 's' and text is not None:
                value = strings[int(text)]
            elif t in ('str', 'e', 'inlineStr'):
                value = text if t != 'inlineStr' else ''.join(x.text or '' for x in c.iter(NS + 't'))
            elif t == 'b':
                value = text == '1'
            else:
                value = float(text) if text not in (None, '') else None
            out[(s.get('name'), c.get('r'))] = (value, c.find(NS + 'f') is not None)
    return out


@unittest.skipUnless(_soffice(), 'LibreOffice (soffice) is not installed')
class LibreOfficeParityTest(unittest.TestCase):
    def test_recalculated_values_equal_the_cached_ones(self):
        tickers = TICKERS if os.environ.get('INVESTMENTIDEAS_WORKBOOK_SOFFICE') == 'all' else ('KO',)
        with tempfile.TemporaryDirectory() as tmp:
            profile = os.path.join(tmp, 'profile')
            os.makedirs(os.path.join(profile, 'user'))
            with open(os.path.join(profile, 'user', 'registrymodifications.xcu'), 'w') as f:
                f.write(XCU)
            for t in tickers:
                with self.subTest(t):
                    summary, b, values, out = build(t, os.path.join(tmp, t), extras=load(t, 'extras') if t == 'WMT' else None)
                    outdir = os.path.join(tmp, t, 'lo')
                    done = subprocess.run([_soffice(), '-env:UserInstallation=' + Path(profile).as_uri(), '--headless',
                                           '--convert-to', 'xlsx', '--outdir', outdir, out],
                                          capture_output=True, text=True, timeout=900)
                    recalc = os.path.join(outdir, os.path.basename(out))
                    self.assertTrue(os.path.exists(recalc), done.stderr + done.stdout)
                    mine, theirs = read_values(out), read_values(recalc)
                    compared = 0
                    for key, (value, formula) in mine.items():
                        if not formula:
                            continue
                        other = theirs.get(key, (None, True))[0]
                        compared += 1
                        if isinstance(value, float) and isinstance(other, float):
                            self.assertLessEqual(abs(value - other), 1e-6 * max(1.0, abs(value)), key)
                        elif value in (None, '') and other in (None, ''):
                            continue
                        else:
                            self.assertEqual(value, other, key)
                    self.assertGreater(compared, 15000)
                    S = b.s['Summary']
                    for k in ('master', 'engine', 'master2'):
                        self.assertEqual(theirs[('Summary', 'E%d' % S.k[k])][0], 'OK')


if __name__ == '__main__':
    unittest.main()
