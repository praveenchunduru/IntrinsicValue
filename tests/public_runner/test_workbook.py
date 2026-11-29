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
                            W.lint(cell.value)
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

    def test_cases_report_v38_cites(self):
        # Base case at other shares kept ($35, $32, $29) and the fee paths ($52, about $130, $36), section 8 of v3.8.
        for key, value in (('fee_kept_half', 35), ('fee_kept_us', 32), ('fee_kept_rep', 29), ('fee_hold_half', 52),
                           ('fee_hold_half_aug15', 130), ('fee_fade_half', 36)):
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

    def test_guarded_formula_says_na(self):
        got = self.evaluate({'A1': 'n.a.', 'A2': 4.0, 'A3': '=IF(COUNT(A1,A2)=COUNTA(A1,A2),A1/A2,"n.a.")'})
        self.assertEqual(got['A3'], 'n.a.')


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
