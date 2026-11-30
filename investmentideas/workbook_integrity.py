"""The integrity layer of the valuation workbook (model-style rules 6.6 to 6.9, version 1.9).

Every sheet but Checks ends with a section the Checks sheet reads:

* Formulas and links typed over. A count of the cells the builder wrote as formulas that no longer hold one,
  by ``ISFORMULA`` over every formula cell of the sheet (rectangles of formula cells only, so nothing
  cancels). A number typed over a link, a block value, a check total or a status cell shows here.
* Formulas against their recomputation. Each row of a sheet carries, in the column after its notes, a test
  that recomputes every formula of the row from its own precedents and counts the cells that differ: a formula
  edited, a range cut short or a row pasted over shows here, in any block, not only the one in use. The two sides
  are the same expression evaluated twice, so they agree exactly and the test takes no tolerance a reader could
  widen. The integrity rows themselves (link totals, registers, counts) have row tests of their own.
* Links against their sources. For each pair of sheets, a check total of the link cells on one and of the
  cells they read on the other, summed in the same order on both sides, so the two agree exactly unless a
  link is typed over or pointed elsewhere. Text links (path, rule and case names a MATCH reads) are joined
  into one string on each side.

On Inputs the section also holds the register of inputs changed from the saved run, built from the
workbook's own dependencies: every typed input, and every link from Historicals, that any figure the engine
match tests depends on, each row by its sum, sum of squares and a sum weighted by forecast year (so a value
moved from one year to another shows), text by its joined string. The check settings, the engine's figures,
the engine values of the cases and the register's own saved sums are frozen: any change to them reads ERROR.

The checks sheet's own typed-over count, and the total of every sheet's count that Cover and Summary show,
come last; each count covers every formula of its sheet that does not depend on the count itself, which the
dependency graph decides, so no count can create a circular reference. Checks' count also takes ISFORMULA of every
formula on another sheet that the sheet's own count cannot cover (the count itself, its row tests, the Cover and
Summary status lines), so typing over a count shows on the Cover. Checks has row tests too, summed in two parts
that the second master and the typed-over line read, so no Cover line can be switched off by
editing the formula behind it with nothing else turning.
"""
from __future__ import annotations

import re
from collections import defaultdict

from . import workbook_eval as E
from .workbook import F_CNT, F_M, F_PS, F_SH, LINK_RE, SHEETS, WorkbookError, L, col

MONEY_FORMATS = (F_M, F_PS, F_SH)

CHECKS = 'Checks'
PART_CHARS = 3500         # a part, and its row test beside it, stay well inside Excel's 8,192 characters as stored
LINK_PART = 120            # cells summed in one part: within Excel's 255 arguments to a function
TEXT_PART = 300            # links joined in one part: formula and joined text inside Excel's limits
TEXT_CHARS = 30000         # cached text of one joined part: inside Excel's 32,767 characters to a cell, measured, never guessed
JOIN_FORMULA = 8100        # a register join's formula and the row test that repeats it, inside Excel's 8,192 characters
F_TOT = '0.000000_)'


# ---------------------------------------------------------------- the dependency graph
class Graph(object):
    """Precedents of every formula cell and the reverse index, from the formulas as written."""

    def __init__(self, wb, trees=None):
        self.wb = wb
        self.trees = trees if trees is not None else {}
        self.prec = {}
        self.single = defaultdict(set)
        self.ranges = defaultdict(list)          # ranges of many rows: scanned in full
        self.by_row = defaultdict(list)          # ranges of a few rows, filed under each row they span
        for ws in wb.worksheets:
            for (r, c), cell in ws._cells.items():
                if cell.data_type == 'f':
                    self.add((ws.title, r, c), cell.value)

    def tree(self, key, formula):
        cached = self.trees.get(key)
        if cached is not None and cached[0] == formula:
            return cached[1]
        t = E.parse(formula, key[0])
        self.trees[key] = (formula, t)
        return t

    def add(self, key, formula):
        refs = E.references(self.tree(key, formula))
        self.prec[key] = refs
        for ref in refs:
            if ref[0] == 'cell':
                self.single[(ref[1], ref[2], ref[3])].add(key)
            elif ref[4] - ref[2] < 64:
                for r in range(ref[2], ref[4] + 1):
                    self.by_row[(ref[1], r)].append((ref[3], ref[5], key))
            else:
                self.ranges[ref[1]].append((ref[2], ref[3], ref[4], ref[5], key))

    def dependents(self, cell):
        sheet, r, c = cell
        out = set(self.single.get(cell, ()))
        for c1, c2, key in self.by_row.get((sheet, r), ()):
            if c1 <= c <= c2:
                out.add(key)
        for r1, c1, r2, c2, key in self.ranges.get(sheet, ()):
            if r1 <= r <= r2 and c1 <= c <= c2:
                out.add(key)
        return out

    def downstream(self, cells):
        """Every formula cell that reads any of ``cells``, directly or through other formulas."""
        seen, todo = set(), list(cells)
        while todo:
            cell = todo.pop()
            for dep in self.dependents(cell):
                if dep not in seen:
                    seen.add(dep)
                    todo.append(dep)
        return seen

    def precedents(self, key):
        """Cells a formula cell reads (ranges expanded to the cells that exist)."""
        out = []
        for ref in self.prec.get(key, ()):
            if ref[0] == 'cell':
                out.append((ref[1], ref[2], ref[3]))
            else:
                _, sheet, r1, c1, r2, c2 = ref
                ws = self.wb[sheet]
                if (r2 - r1 + 1) * (c2 - c1 + 1) <= max(4096, len(ws._cells)):
                    out.extend((sheet, r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1) if (r, c) in ws._cells)
                else:
                    out.extend((sheet, r, c) for (r, c) in ws._cells if r1 <= r <= r2 and c1 <= c <= c2)
        return out


def is_link(cell):
    return cell.data_type == 'f' and bool(LINK_RE.match(cell.value))


def link_target(formula):
    body = formula[1:]
    sheet, ref = body.rsplit('!', 1)
    if sheet.startswith("'"):
        sheet = sheet[1:-1].replace("''", "'")
    m = re.match(r'^\$?([A-Z]{1,3})\$?(\d+)$', ref)
    return sheet, int(m.group(2)), col(m.group(1))


# ---------------------------------------------------------------- phase 1: rows the Checks sheet links
def value_col(s):
    return s.k.get('errors_col', 'E')


def _row(s, key, label, formula, fmt=F_CNT):
    """A row of the integrity section: label in B, the value in the sheet's error-count column."""
    r = s.row(key, label, None)
    if isinstance(formula, str):
        formula = formula.replace('{r}', str(r))
    s.put('%s%d' % (value_col(s), r), formula, fmt=fmt)
    b = s.b
    b.integrity_rows.setdefault(s.name, set()).add(r)
    return r


def scan_links(b):
    """{(dest sheet, source sheet): [(row, col, source row, source col)]} for every pure link outside Checks."""
    pairs = defaultdict(list)
    for name in SHEETS:
        if name == CHECKS:
            continue
        ws = b.s[name].ws
        for (r, c), cell in sorted(ws._cells.items()):
            if is_link(cell):
                sheet, sr, sc = link_target(cell.value)
                if sheet != CHECKS:
                    pairs[(name, sheet)].append((r, c, sr, sc))
    return dict(pairs)


def reserve(b):
    """Append each sheet's integrity section (placeholders) and the Inputs registers' summary rows, so the
    Checks sheet can link them. Called once every sheet but Checks is complete."""
    from .workbook import HIST
    b.integrity_rows = {}
    b.link_pairs = scan_links(b)
    _reserve_text_parts(b)
    I = b.s['Inputs']
    b.hist_sheet_name = HIST
    b.integrity_first = {}
    for name in SHEETS:
        if name == CHECKS:
            continue
        s = b.s[name]
        s.gap()
        b.integrity_first[name] = s.r
        s.sec('Integrity of this sheet, read by the Checks sheet')
        b.integrity_rows.setdefault(name, set()).add(s.r - 1)
        _row(s, 'typed_over', 'Formulas and links typed over on this sheet', '=0')
        _row(s, 'recalc_off', 'Formulas that differ from their recomputation in the row test column', '=0')
        _row(s, 'recalc_int', 'Formulas of this section that differ from their recomputation', '=0')
        # Links against the cells they read: numbers by a plain sum (no squares, so a rate beside $ millions still
        # moves it), text joined in parts, each summed or joined in the same order on both sheets.
        for (dest, src) in sorted(b.link_pairs):
            if dest == name:
                _row(s, 'lk_n_' + src, 'Links from %s on this sheet: sum of the numbers' % src, '=0', F_TOT)
                for j in range(_n_parts(b, (dest, src))):
                    _row(s, 'lk_t_%s_%d' % (src, j), 'Links from %s on this sheet: text, joined, part %d' % (src, j + 1), '=""', None)
        for (dest, src) in sorted(b.link_pairs):
            if src == name:
                _row(s, 'lks_n_' + dest, 'Cells %s links to: sum of the numbers' % dest, '=0', F_TOT)
                for j in range(_n_parts(b, (dest, src))):
                    _row(s, 'lks_t_%s_%d' % (dest, j), 'Cells %s links to: text, joined, part %d' % (dest, j + 1), '=""', None)
        # The cells Checks links to on this sheet, summed and joined in the order Checks reads them (review 2, M4).
        _row(s, 'lks_n_Checks', 'Cells Checks links to: sum of the numbers', '=0', F_TOT)
        _row(s, 'lks_t_Checks_0', 'Cells Checks links to: text, joined', '=""', None)
        if name == b.hist_sheet_name and getattr(b, 'hist_settings', None):
            # The bounds typed on this sheet, each beside its value when built: any change reads ERROR.
            flags = []
            for r0 in b.hist_settings:
                label = s.ws['B%d' % r0].value
                r = _row(s, None, 'As built: %s' % (label[0].lower() + label[1:]), '=IF(E%d=F%d,0,1)' % (r0, s.r))
                s.put('F%d' % r, s.ws['E%d' % r0].value, fmt=s.ws['E%d' % r0].number_format)
                s.put('D%d' % r, 'MC', h='center')
                flags.append(r)
            b.cite('MC')
            _row(s, 'settings_h', 'Check settings on this sheet changed since the build', '=SUM(E%d:E%d)' % (flags[0], flags[-1]))
        if name == 'Inputs':
            _row(s, 'changed', 'Inputs changed from the saved run', '=0')
            _row(s, 'units_out', 'Dollar amounts and share counts moved by the bound factor or more from the saved run', '=0')
            _row(s, 'settings_changed', 'Check settings, engine figures and saved sums changed since the build', '=0')
    b.hist_sheet = HIST


# ---------------------------------------------------------------- phase 2: fill the section
def snapshot(wb):
    return {(ws.title, r, c): (cell.data_type, cell.value) for ws in wb.worksheets for (r, c), cell in ws._cells.items()}


def refresh(b, graph, before, values):
    """Re-evaluate what changed since ``before`` (a snapshot) and everything that reads it."""
    now = snapshot(b.wb)
    dirty = {k for k, v in now.items() if before.get(k) != v} | {k for k in before if k not in now}
    for key in dirty:
        kind, f = now.get(key, (None, None))
        if kind == 'f':
            graph.add(key, f)
    stale = dirty | graph.downstream(dirty)
    values, ev = E.evaluate(b.wb, known=values, stale=stale, trees=graph.trees)
    return values, now


def finish(b, values, ev):
    """Write the link totals, the registers, the row tests and the typed-over counts, evaluating as it goes.
    Called after the gap guard, before print setup; returns the final values."""
    from .workbook_model import size_path_bounds
    before = snapshot(b.wb)
    size_path_bounds(b, values)
    trees = ev.trees
    link_totals(b, values)
    graph = Graph(b.wb, trees)
    # Checks links the joins just written; their cached text is measured to split what Checks joins in turn.
    values, before = refresh(b, graph, before, values)
    checks_links(b, values, graph)
    graph = Graph(b.wb, trees)
    register(b, values, graph)
    values, before = refresh(b, graph, before, values)
    fill_frozen(b, values)
    values, before = refresh(b, graph, before, values)
    fill_frozen_sums(b, values)
    values, before = refresh(b, graph, before, values)
    row_tests(b, values, 'regular')
    values, before = refresh(b, graph, before, values)
    b.typed_over_cover, b.typed_over_cells = {}, {}
    for name in SHEETS:
        if name != CHECKS:
            b.typed_over_cover[name] = typed_over(b, graph, name, 'typed_over')
    values, before = refresh(b, graph, before, values)
    row_tests(b, values, 'integrity')
    values, before = refresh(b, graph, before, values)
    checks_row_tests(b, values, graph)
    values, before = refresh(b, graph, before, values)
    b.typed_over_cover[CHECKS] = typed_over(b, graph, CHECKS, 'typed_over')
    values, before = refresh(b, graph, before, values)
    checks_row_tests_of_count(b, values, graph)
    values, before = refresh(b, graph, before, values)
    b.graph = graph
    return values


def _len16(text):
    """Characters as Excel counts them: UTF-16 units."""
    return len(text.encode('utf-16-le', 'surrogatepass')) // 2


def _text_parts(items, max_count=None, max_chars=None, max_formula=None):
    """Consecutive runs (start, end) of ``items`` = [(text length, reference length)] that one join holds: at most
    ``max_count`` cells, joined text (cells and their one-character separators) at most ``max_chars`` characters
    (TEXT_CHARS when None) and a formula at most ``max_formula``. A single cell is never cut: it is a part of its own."""
    limit = TEXT_CHARS if max_chars is None else max_chars
    runs, start, text, formula = [], 0, 0, 1
    for i, (n, ref) in enumerate(items):
        if i > start and ((max_count is not None and i - start >= max_count) or text + 1 + n > limit
                          or (max_formula is not None and formula + 5 + ref > max_formula)):
            runs.append((start, i))
            start, text, formula = i, 0, 1
        text += n + (1 if i > start else 0)
        formula += ref + (5 if i > start else 0)
    if start < len(items):
        runs.append((start, len(items)))
    return runs


def _link_text_items(txt, value_of):
    """(text length, reference length) of each text link, the longer of what the link and the cell it reads hold, so
    one split serves both joins."""
    items = []
    for r, c, sr, sc, dest, src in txt:
        a, z = value_of(dest, r, c), value_of(src, sr, sc)
        n = max(_len16(a) if isinstance(a, str) else 0, _len16(z) if isinstance(z, str) else 0)
        items.append((n, max(len('%s%d' % (L(c), r)), len('%s%d' % (L(sc), sr)))))
    return items


def _n_parts(b, pair):
    return b.link_text_parts[pair]


def _reserve_text_parts(b):
    """Rows to reserve for each pair's joined text: the parts by count as before, more where the cached text of the
    links, measured on the sheets as built so far, would pass TEXT_CHARS. A split that later turns out to need more
    than this stops the build (link_totals)."""
    ev = E.Evaluator(b.wb)

    def value_of(sheet, r, c):
        try:
            return ev.value(sheet, r, c)
        except Exception:
            return None
    b.link_text_parts = {}
    for pair, links in b.link_pairs.items():
        dest, src = pair
        txt = [(r, c, sr, sc, dest, src) for r, c, sr, sc in links if isinstance(value_of(dest, r, c), str)]
        by_count = max(1, -(-len(links) // TEXT_PART))
        b.link_text_parts[pair] = max(by_count, len(_text_parts(_link_text_items(txt, value_of), TEXT_PART)))


def _sum_parts(s, key, label, cells):
    """A plain sum of many cells, in parts of at most LINK_PART cells (rows added under everything else)."""
    vc = value_col(s)
    if not cells:
        s.put('%s%d' % (vc, s.k[key]), '=0', fmt=F_TOT)
        return
    chunks = [cells[i:i + LINK_PART] for i in range(0, len(cells), LINK_PART)]
    if len(chunks) == 1:
        s.put('%s%d' % (vc, s.k[key]), '=SUM(%s)' % ','.join(chunks[0]), fmt=F_TOT)
        return
    rows = []
    for j, part in enumerate(chunks):
        r = s.row(None, '%s, part %d' % (label, j + 1), None, italic=True)
        s.b.integrity_rows.setdefault(s.name, set()).add(r)
        s.put('%s%d' % (vc, r), '=SUM(%s)' % ','.join(part), fmt=F_TOT, italic=True)
        rows.append(r)
    s.put('%s%d' % (vc, s.k[key]), '=SUM(%s%d:%s%d)' % (vc, rows[0], vc, rows[-1]), fmt=F_TOT)


def link_totals(b, values):
    """Each pair of sheets: the numeric links summed and the text links joined on one, the cells they read summed
    and joined in the same order on the other."""
    for (dest, src), links in sorted(b.link_pairs.items()):
        D, S_ = b.s[dest], b.s[src]
        num, txt = [], []
        for r, c, sr, sc in links:
            (txt if isinstance(values.get((dest, r, c)), str) else num).append((r, c, sr, sc))
        _sum_parts(D, 'lk_n_' + src, 'Links from %s, numbers' % src, ['%s%d' % (L(c), r) for r, c, _, _ in num])
        _sum_parts(S_, 'lks_n_' + dest, 'Cells %s links to, numbers' % dest, ['%s%d' % (L(sc), sr) for _, _, sr, sc in num])
        def value_of(sheet, r, c):
            if (sheet, r, c) in values:
                return values[(sheet, r, c)]
            cell = b.wb[sheet]._cells.get((r, c))
            return None if cell is None else cell.value
        runs = _text_parts(_link_text_items([x + (dest, src) for x in txt], value_of), TEXT_PART)
        if len(runs) > _n_parts(b, (dest, src)):
            raise WorkbookError('Links from %s on %s: the joined text needs %d parts, %d were reserved'
                                % (src, dest, len(runs), _n_parts(b, (dest, src))))
        for j in range(_n_parts(b, (dest, src))):
            part = txt[runs[j][0]:runs[j][1]] if j < len(runs) else []
            for sheet, key, refs in ((D, 'lk_t_%s_%d' % (src, j), ['%s%d' % (L(c), r) for r, c, _, _ in part]),
                                     (S_, 'lks_t_%s_%d' % (dest, j), ['%s%d' % (L(sc), sr) for _, _, sr, sc in part])):
                sheet.put('%s%d' % (value_col(sheet), sheet.k[key]), ('=' + '&"|"&'.join(refs)) if refs else '=""')


# ---------------------------------------------------------------- row tests
def test_column(s):
    used = max([c for (r, c) in s.ws._cells] + [col(s.last)])
    return L(used + 1)


def row_tests(b, values, which):
    """Each row's formulas recomputed from their precedents, in the column after the sheet's last column: the
    regular rows into ``recalc_off`` (``which`` = 'regular'), the integrity rows into ``recalc_int``. A test compares
    a cell with the same expression evaluated again, so it is exact: no tolerance (review 2, M4)."""
    if which == 'regular':
        b.row_test_cols = {}
    for name in SHEETS:
        if name == CHECKS:
            continue
        s = b.s[name]
        ws = s.ws
        integ = b.integrity_rows.get(name, set())
        rows = {}
        skip_int = {s.k['recalc_int']} | b.no_int_tests.get(name, set())
        tests_cols = b.row_test_cols.get(name)
        for (r, c), cell in sorted(ws._cells.items()):
            if cell.data_type != 'f' or is_link(cell) or r < 4:
                continue
            if tests_cols and col(tests_cols[0]) <= c:
                continue
            if which == 'regular' and r in integ:
                continue
            if which == 'integrity' and (r not in integ or r in skip_int):
                continue
            rows.setdefault(r, []).append((c, cell.value))
        if which == 'regular':
            tc = test_column(s)
            s.put('%s6' % tc, 'Row test', bold=True, h='right')
            ws.column_dimensions[tc].width = 9
            b.row_test_cols[name] = (tc, tc)
        tc = b.row_test_cols[name][0]
        cells, extra = [], 0
        for r, items in sorted(rows.items()):
            terms = ['(%s%d<>(%s))' % (L(c), r, f[1:]) for c, f in items]
            groups, cur = [], []
            for t in terms:
                if cur and sum(len(u) + 1 for u in cur) + len(t) > PART_CHARS:
                    groups.append(cur)
                    cur = []
                cur.append(t)
            groups.append(cur)
            for j, g in enumerate(groups):
                cc = L(col(tc) + j)
                extra = max(extra, j)
                s.put('%s%d' % (cc, r), '=0+' + '+'.join(g), fmt=F_CNT)
                cells.append((r, col(tc) + j))
        last = L(col(tc) + extra)
        if which == 'regular':
            b.row_test_cols[name] = (tc, last)
            key = 'recalc_off'
        else:
            b.row_test_cols[name] = (tc, L(max(col(last), col(b.row_test_cols[name][1]))))
            key = 'recalc_int'
        b.rt_rows = getattr(b, 'rt_rows', {})
        mine = sorted({r for r, c in cells})
        b.rt_rows.setdefault(name, {})[which] = set(mine)
        other = sorted(b.rt_rows[name].get('regular' if which == 'integrity' else 'integrity', set()))
        # Blocks of rows that hold this pass's tests and none of the other pass's: one range each, every column of tests.
        spans, start = [], None
        for i, r in enumerate(mine):
            if start is None:
                start = r
            nxt = mine[i + 1] if i + 1 < len(mine) else None
            if nxt is None or any(r < o < nxt for o in other):
                spans.append('%s%d:%s%d' % (tc, start, b.row_test_cols[name][1], r))
                start = None
        if len(spans) > LINK_PART:
            raise WorkbookError('%s: row tests in too many blocks for one sum' % name)
        s.put('%s%d' % (value_col(s), s.k[key]), ('=SUM(%s)' % ','.join(spans)) if spans else '=0', fmt=F_CNT)


def checks_row_tests(b, values, graph):
    """Row tests on Checks, in two sums: the second master reads the first (every test, the first master, the
    display tests, the settings line), the typed-over line the second (the second master, the first sum and Checks'
    own count). Each formula's test goes where it cannot make a circle."""
    s = b.s[CHECKS]
    ws = s.ws
    lay = b.check_layout
    k = s.k
    tc = 'K'
    s.put('%s6' % tc, 'Row test', bold=True, h='right')
    ws.column_dimensions[tc].width = 9
    ws.column_dimensions['L'].width = 9
    to_rows = {k['typed_over']} | set(getattr(b, 'checks_to_parts', []))
    group = {}
    # The typed-over total and its status read Checks' own count (and so every count's ISFORMULA terms): a row test of
    # them read by either master would put the masters downstream of that count, which then could not cover them.
    # They are left without one; editing them blinds the typed-over line only, and both masters still read every
    # sheet's count through the tests above.
    for r in sorted({r for (r, c) in ws._cells}):
        if r <= 6:
            continue
        group[r] = ('L' if r in (lay['master2'], k['rt_a']) else
                    None if r in (lay['typed_all'], lay['typed_status'], k['rt_b']) or r in to_rows else 'K')
    b.checks_rt = {'K': [], 'L': []}
    for r, g in sorted(group.items()):
        if g is None:
            continue
        items = [(c, cell.value) for (rr, c), cell in sorted(ws._cells.items())
                 if rr == r and c < col('K') and cell.data_type == 'f' and not is_link(cell)]
        if not items:
            continue
        f = '=0+' + '+'.join('(%s%d<>(%s))' % (L(c), r, v[1:]) for c, v in items)
        if len(f) > PART_CHARS * 2:
            raise WorkbookError('Checks row %d: row test too long' % r)
        s.put('%s%d' % (g, r), f, fmt=F_CNT)
        graph.add((CHECKS, r, col(g)), f)
        b.checks_rt[g].append(r)
    for key, g in (('rt_a', 'K'),):
        rows = b.checks_rt[g]
        f = ('=SUM(%s)' % ','.join('%s%d:%s%d' % (g, a, g, z) for a, z in _runs(rows))) if rows else '=0'
        s.put('E%d' % k[key], f, fmt=F_CNT)
        graph.add((CHECKS, k[key], 5), f)


def checks_row_tests_of_count(b, values, graph):
    """Row tests of Checks' own typed-over count and its parts, into the sum the typed-over line reads (the count
    cannot cover them: they read it), then that sum."""
    s = b.s[CHECKS]
    ws = s.ws
    k = s.k
    for r in sorted({k['typed_over']} | set(getattr(b, 'checks_to_parts', []))):
        items = [(c, cell.value) for (rr, c), cell in sorted(ws._cells.items())
                 if rr == r and c < col('K') and cell.data_type == 'f' and not is_link(cell)]
        if items:
            f = '=0+' + '+'.join('(%s%d<>(%s))' % (L(c), r, v[1:]) for c, v in items)
            s.put('L%d' % r, f, fmt=F_CNT)
            graph.add((CHECKS, r, col('L')), f)
            b.checks_rt['L'].append(r)
    rows = sorted(b.checks_rt['L'])
    f = ('=SUM(%s)' % ','.join('L%d:L%d' % (a, z) for a, z in _runs(rows))) if rows else '=0'
    s.put('E%d' % k['rt_b'], f, fmt=F_CNT)
    graph.add((CHECKS, k['rt_b'], 5), f)


# ---------------------------------------------------------------- the registers on Inputs
def frozen_cells(b):
    """Typed cells on Inputs that the user does not change: check settings, engine figures and their kin."""
    I = b.s['Inputs']
    out = set()
    for r in getattr(b, 'settings_rows', []):
        for c in ('E', 'F'):
            if I.ws._cells.get((r, col(c))) is not None:
                out.add(('Inputs', r, col(c)))
    for r in b.engine_rows.values():
        out.add(('Inputs', r, col('E')))
    for key, r in b.case_rows.items():
        if not key.startswith('b:'):
            out.add(('Inputs', r, col('Q')))
    return out


def register(b, values, graph):
    """The register of inputs changed and the register of frozen figures, on the Inputs integrity section."""
    I = b.s['Inputs']
    ws = I.ws
    eng0, eng1 = b.check_layout['eng']
    targets = [(CHECKS, r, 5) for r in range(eng0, eng1 + 1) if b.s[CHECKS].ws._cells.get((r, 9)) is not None]
    frozen = frozen_cells(b)
    reg, seen, todo = set(), set(), list(targets)
    stray, behind = set(), set()
    while todo:
        key = todo.pop()
        if key in seen:
            continue
        seen.add(key)
        sheet, r, c = key
        cell = b.wb[sheet]._cells.get((r, c))
        if cell is None:
            continue
        if cell.data_type != 'f':
            if sheet == 'Inputs':
                if key not in frozen and cell.value is not None:
                    reg.add(key)
            elif cell.value is not None:
                stray.add(key)
            continue
        if sheet == 'Inputs' and is_link(cell):
            reg.add(key)          # a link from Historicals: its value is the typed figure it reads
            target = link_target(cell.value)
            tcell = b.wb[target[0]]._cells.get((target[1], target[2]))
            if tcell is not None and tcell.data_type == 'f':
                behind.add(target)    # a sum of reported figures: each is tested on its own below
            continue
        todo.extend(graph.precedents(key))
    if stray:
        raise WorkbookError('typed figures reach the engine match without an Inputs link: %s' % ', '.join(
            '%s!%s%d' % (s_, L(c_), r_) for s_, r_, c_ in sorted(stray)[:8]))
    b.register_cells = reg
    # Rows of the register: one per Inputs row, numbers and text apart; months of rates (dates in B) together.
    by_row = defaultdict(list)
    for _, r, c in reg:
        by_row[r].append(c)
    I.gap()
    I.sec('Inputs changed from the saved run: every input the engine match depends on')
    hr = I.header_row('Input', ['Saved sum', 'Sum now', 'Saved squares', 'Squares now', 'Saved, by year', 'By year now',
                                'Changed', 'Moved by the bound factor'], height=39)
    b.integrity_rows['Inputs'].update({hr, hr - 1})
    tol = I.ref('tol_reg')
    b.register = []
    month_rows = set(getattr(b, 'month_rows', None) or [])
    pending_month = []

    fac = I.ref('b_fac')
    b.units_rows = []

    def numeric_row(label, ranges, weights, money=False):
        r = I.row(None, label)
        b.integrity_rows['Inputs'].add(r)
        I.put('F%d' % r, '=SUM(%s)' % ','.join(ranges), fmt=F_TOT)
        I.put('H%d' % r, '=' + '+'.join('SUMPRODUCT(%s,%s)' % (x, x) for x in ranges), fmt=F_TOT)
        I.put('J%d' % r, '=' + '+'.join('SUMPRODUCT(%s,%s)' % (x, w) for x, w in zip(ranges, weights)), fmt=F_TOT)
        I.put('K%d' % r, '=IF(OR(ABS(F%d-E%d)>%s*MAX(1,ABS(E%d)),ABS(H%d-G%d)>%s*MAX(1,ABS(G%d)),ABS(J%d-I%d)>%s*MAX(1,ABS(I%d))),1,0)'
              % (r, r, tol, r, r, r, tol, r, r, r, tol, r), fmt=F_CNT)
        if money:
            # A dollar amount or share count moved threefold or more (squares ninefold) from the saved run: a slipped
            # decimal or a figure in the wrong unit, on any of them (review 2, M1).
            I.put('L%d' % r, '=IF(G%d=0,0,IF(OR(H%d>G%d*%s*%s,H%d*%s*%s<G%d),1,0))' % (r, r, r, fac, fac, r, fac, fac, r), fmt=F_CNT)
            b.units_rows.append(r)
        b.register.append(('n', r))

    def text_row(label, cells, lens):
        # One row where the joined text fits in a cell; else parts, each its own row, saved and compared on its own.
        runs = _text_parts([(n, len(x)) for n, x in zip(lens, cells)], max_formula=JOIN_FORMULA)
        for j, (a, z) in enumerate(runs):
            r = I.row(None, label + ', text' + (', part %d' % (j + 1) if len(runs) > 1 else ''))
            b.integrity_rows['Inputs'].add(r)
            I.put('F%d' % r, '=' + '&"|"&'.join(cells[a:z]), wrap=True, h='left')
            I.put('K%d' % r, '=IF(F%d=E%d,0,1)' % (r, r), fmt=F_CNT)
            b.register.append(('t', r))

    for r in sorted(by_row):
        cols = sorted(by_row[r])
        num = [c for c in cols if not isinstance(values.get(('Inputs', r, c), ws._cells[(r, c)].value), str)]
        txt = [c for c in cols if c not in num]
        label = ws['B%d' % r].value
        if not isinstance(label, str) or not label.strip() or ws._cells[(r, 2)].data_type == 'f':
            label = 'Inputs row %d' % r
        if r in month_rows and num == [col('E'), col('F')] and not txt:
            pending_month.append(r)
            continue
        if num:
            ranges, weights = [], []
            for a, z in _runs(num):
                ranges.append('%s%d:%s%d' % (L(a), r, L(z), r) if z > a else '%s%d' % (L(a), r))
                weights.append('%s$8:%s$8' % (L(a), L(z)) if z > a else '%s$8' % L(a))
            # Dollar amounts and share counts, and every reported figure linked from Historicals whatever its unit (a
            # change in a margin as a company reports it, say): none is a lever a what-if moves threefold.
            money = all(ws._cells[(r, c)].number_format in MONEY_FORMATS or is_link(ws._cells[(r, c)]) for c in num)
            numeric_row(label, ranges, weights, money=money)
        if txt:
            text_row(label, ['%s%d' % (L(c), r) for c in txt],
                     [_len16(v) if isinstance(v, str) else 0 for v in
                      (values.get(('Inputs', r, c), ws._cells[(r, c)].value) for c in txt)])
    if pending_month:
        for a, z in _runs(pending_month):
            numeric_row('Monthly Treasury rate and premium, linked from %s' % b.hist_sheet,
                        ['E%d:E%d' % (a, z), 'F%d:F%d' % (a, z)], ['$B$%d:$B$%d' % (a, z)] * 2)
    first, last = b.register[0][1], b.register[-1][1]
    I.put('E%d' % I.k['changed'], '=SUM(K%d:K%d)' % (first, last), fmt=F_CNT)
    b.register_range = (first, last)
    # A line linked from Historicals that sums reported figures (long-term debt with the part due in a year, say)
    # dilutes a slip in one of them: each such figure is linked here and tested against its saved value on its own
    # (review 2, M1). Their changes are already counted by the line above them.
    leaves = set()
    for sheet, r0, c0 in sorted(behind):
        stack, done = [(sheet, r0, c0)], set()
        while stack:
            x = stack.pop()
            if x in done:
                continue
            done.add(x)
            cell = b.wb[x[0]]._cells.get((x[1], x[2]))
            if cell is None:
                continue
            if cell.data_type == 'f':
                stack.extend(p for p in graph.precedents(x) if p[0] == x[0])
            elif isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool) and cell.number_format in MONEY_FORMATS:
                leaves.add(x)
    b.leaf_rows = []
    if leaves:
        I.gap()
        I.sec('Reported figures behind the linked sums above, against their saved values')
        hr = I.header_row('Figure', ['Saved value', 'Value now', None, None, None, None, None, 'Moved by the bound factor'], height=26)
        b.integrity_rows['Inputs'].update({hr, hr - 1})
        H = b.s[b.hist_sheet_name]
        for sheet, r0, c0 in sorted(leaves):
            label = b.wb[sheet]['B%d' % r0].value or ('%s row %d' % (sheet, r0))
            r = I.row(None, label)
            b.integrity_rows['Inputs'].add(r)
            I.put('F%d' % r, '=%s!$%s$%d' % (sheet, L(c0), r0), fmt=F_TOT)
            I.put('L%d' % r, '=IF(E%d=0,0,IF(OR(ABS(F%d)>ABS(E%d)*%s,ABS(F%d)*%s<ABS(E%d)),1,0))' % (r, r, r, fac, r, fac, r), fmt=F_CNT)
            b.leaf_rows.append(r)
    I.put('E%d' % I.k['units_out'], '=SUM(L%d:L%d)' % (first, b.leaf_rows[-1] if b.leaf_rows else last), fmt=F_CNT)
    frozen_register(b, values)


def _runs(cols):
    out = []
    for c in sorted(cols):
        if out and c == out[-1][1] + 1:
            out[-1][1] = c
        else:
            out.append([c, c])
    return [tuple(x) for x in out]


def frozen_register(b, values):
    """Sums of the frozen figures beside their values when built; any change counts."""
    I = b.s['Inputs']
    I.gap()
    I.sec('Frozen figures against their sums when built: any change reads ERROR on Checks')
    hr = I.header_row('Figures', ['Sum when built', 'Sum now', 'Squares when built', 'Squares now', None, None, 'Changed'], height=26)
    b.integrity_rows['Inputs'].update({hr, hr - 1})
    tol = I.ref('tol_reg')
    b.frozen_rows = []

    def row(label, cells):
        # Runs of consecutive rows in one column become ranges, so the formulas stay short.
        by_col = defaultdict(list)
        for r_, c_ in cells:
            by_col[c_].append(r_)
        refs = []
        for c_ in sorted(by_col):
            for a, z in _runs(by_col[c_]):
                refs.append('%s%d:%s%d' % (L(c_), a, L(c_), z) if z > a else '%s%d' % (L(c_), a))
        chunks = [refs[i:i + LINK_PART] for i in range(0, len(refs), LINK_PART)]
        r = I.row(None, label)
        b.integrity_rows['Inputs'].add(r)
        I.put('F%d' % r, '=' + '+'.join('SUM(%s)' % ','.join(ch) for ch in chunks), fmt=F_TOT)
        I.put('H%d' % r, '=' + '+'.join('SUMPRODUCT(%s,%s)' % (x, x) for x in refs), fmt=F_TOT)
        I.put('K%d' % r, '=IF(OR(ABS(F%d-E%d)>%s*MAX(1,ABS(E%d)),ABS(H%d-G%d)>%s*MAX(1,ABS(G%d))),1,0)'
              % (r, r, tol, r, r, r, tol, r), fmt=F_CNT)
        b.frozen_rows.append(r)
        return r
    # The engine's figures sit beside their values when built (Inputs, engine figures); the register's saved sums
    # need no freezing: a saved sum changed alone reads as an input changed, and changed to hide an input changed
    # leaves the engine match differing with no input changed, which reads ERROR (rule 6.9).
    q = [(r, col('Q')) for key, r in b.case_rows.items() if not key.startswith('b:')
         and I.ws._cells.get((r, col('Q'))) is not None]
    if q:
        row('Engine values of the alternative cases', q)
    # Every setting and bound once more, by magnitude: a change made in a setting, its bound and both as-built copies
    # still moves a sum typed here (review 2, M4).
    small, large = [], []
    for r in b.settings_rows:
        for c in ('E', 'F'):
            cell = I.ws._cells.get((r, col(c)))
            if cell is not None and cell.data_type != 'f' and isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool):
                (small if abs(cell.value) < 1 else large).append((r, col(c)))
    if small:
        row('Check settings and bounds below 1, values and bounds', small)
    if large:
        row('Check settings and bounds of 1 and above, values and bounds', large)
    flags = ['K%d' % r for r in b.frozen_rows]
    settings = 'SUM(I%d:I%d)+SUM(I%d:I%d)' % (b.settings_rows[0], b.settings_rows[-1], b.engine_span[0], b.engine_span[1])
    I.put('E%d' % I.k['settings_changed'], '=%s%s' % (settings, ''.join('+' + f for f in flags)), fmt=F_CNT)


def fill_frozen(b, values):
    """Type the saved sums once every formula has a value (after evaluation): register first, then frozen sums."""
    I = b.s['Inputs']
    for kind, r in b.register:
        if kind == 'n':
            for src, dst in (('F', 'E'), ('H', 'G'), ('J', 'I')):
                I.put('%s%d' % (dst, r), values[('Inputs', r, col(src))], fmt=F_TOT)
        else:
            I.put('E%d' % r, values[('Inputs', r, col('F'))], kind='in', wrap=True, h='left')
        I.put('D%d' % r, 'HA', h='center')
    for r in getattr(b, 'leaf_rows', []):
        I.put('E%d' % r, values[('Inputs', r, col('F'))], fmt=F_TOT)
        I.put('D%d' % r, 'HA', h='center')
    b.cite('HA')


def fill_frozen_sums(b, values):
    I = b.s['Inputs']
    for r in b.frozen_rows:
        for src, dst in (('F', 'E'), ('H', 'G')):
            I.put('%s%d' % (dst, r), values[('Inputs', r, col(src))], fmt=F_TOT)
        I.put('D%d' % r, 'MC', h='center')


# ---------------------------------------------------------------- typed-over counts
def rectangles(cells):
    """Rectangles that cover ``cells`` (row, col) exactly: runs in each row, stacked where rows repeat."""
    by_row = defaultdict(list)
    for r, c in cells:
        by_row[r].append(c)
    runs = []
    for r in sorted(by_row):
        for a, z in _runs(by_row[r]):
            runs.append((a, z, r))
    open_ = {}
    out = []
    for a, z, r in sorted(runs, key=lambda x: (x[0], x[1], x[2])):
        key = (a, z)
        if key in open_ and open_[key][1] == r - 1:
            open_[key][1] = r
        else:
            if key in open_:
                out.append((open_[key][0], a, open_[key][1], z))
            open_[key] = [r, r]
    for (a, z), (r1, r2) in open_.items():
        out.append((r1, a, r2, z))
    return sorted(out)


def coverage_terms(rects, sheet=None):
    pre = '' if sheet is None else ("'%s'!" % sheet if not re.fullmatch(r'[A-Za-z]+', sheet) else '%s!' % sheet)
    terms = []
    for r1, c1, r2, c2 in rects:
        if r1 == r2 and c1 == c2:
            terms.append('(1-ISFORMULA(%s%s%d))' % (pre, L(c1), r1))
        else:
            terms.append('SUMPRODUCT(1-ISFORMULA(%s%s%d:%s%d))' % (pre, L(c1), r1, L(c2), r2))
    return terms


def typed_over(b, graph, name, key):
    """Write sheet ``name``'s count of formulas typed over: every formula on it that does not read the count. On
    Checks the count also covers, across sheets, every formula another sheet's own count cannot (review 2, M4)."""
    s = b.s[name]
    ws = s.ws
    count = (name, s.k[key], col(value_col(s)) if name != CHECKS else col('E'))
    down = graph.downstream([count])
    skip = {count}
    if name == CHECKS:
        # The sum the typed-over line reads will hold the row tests of this count: it cannot cover that sum.
        skip.add((CHECKS, s.k['rt_b'], col('E')))
    cells = [(r, c) for (r, c), cell in ws._cells.items()
             if cell.data_type == 'f' and (name, r, c) not in down and (name, r, c) not in skip]
    b.typed_over_cells[name] = {(name, r, c) for r, c in cells}
    terms = coverage_terms(rectangles(cells))
    if name == CHECKS:
        b.checks_cross = {}
        for other in SHEETS:
            if other == CHECKS:
                continue
            ows = b.s[other].ws
            left = [(r, c) for (r, c), cell in ows._cells.items() if cell.data_type == 'f'
                    and (other, r, c) not in b.typed_over_cells.get(other, set()) and (other, r, c) not in down]
            b.checks_cross[other] = len(left)
            terms += coverage_terms(rectangles(left), other)
    groups, cur, size = [], [], 0
    for t in terms:
        if cur and size + len(t) + 1 > PART_CHARS:
            groups.append(cur)
            cur, size = [], 0
        cur.append(t)
        size += len(t) + 1
    if cur:
        groups.append(cur)
    vc = L(count[2])
    part_rows = []
    for j, g in enumerate(groups):
        r = s.row(None, 'Formulas typed over on this sheet, part %d' % (j + 1) if name != CHECKS else
                  'Formulas typed over on Checks, and those no other count covers, part %d' % (j + 1), None, italic=True)
        b.integrity_rows.setdefault(name, set()).add(r)
        s.put('%s%d' % (vc, r), '=' + '+'.join(g), fmt=F_CNT, italic=True)
        graph.add((name, r, count[2]), ws['%s%d' % (vc, r)].value)
        part_rows.append(r)
    if name == CHECKS:
        b.checks_to_parts = part_rows
    f = '=SUM(%s%d:%s%d)+SUMPRODUCT(1-ISFORMULA(%s%d:%s%d))' % (vc, part_rows[0], vc, part_rows[-1], vc, part_rows[0], vc,
                                                                 part_rows[-1])
    s.put('%s%d' % (vc, count[1]), f, fmt=F_CNT)
    graph.add(count, f)
    return len(cells) + (sum(b.checks_cross.values()) if name == CHECKS else 0)


# ---------------------------------------------------------------- Checks' own links
def checks_links(b, values, graph):
    """Checks' links, by the sheet they read: the numbers summed and the text joined on Checks, the cells they read
    summed and joined in the same order on that sheet, tested on Checks (review 2, M4). Links that read the masters
    (the display tests) are left out: a test of them would read the master it feeds."""
    s = b.s[CHECKS]
    ws = s.ws
    lay = b.check_layout
    down = graph.downstream([(CHECKS, lay['master'], 9), (CHECKS, lay['master2'], 9)])
    skip = set(getattr(b, 'checks_link_skip', set()))
    b.no_int_tests = {}
    by_src = defaultdict(list)
    for (r, c), cell in sorted(ws._cells.items()):
        if is_link(cell) and (CHECKS, r, c) not in down and (r, c) not in skip:
            sheet, sr, sc = link_target(cell.value)
            if sheet != CHECKS:
                by_src[sheet].append((r, c, sr, sc))
    for src, (num_row, txt_row) in sorted(b.checks_link_tests.items()):
        links = by_src.get(src, [])
        num = [x for x in links if not isinstance(values.get((CHECKS, x[0], x[1])), str)]
        txt = [x for x in links if isinstance(values.get((CHECKS, x[0], x[1])), str)]
        S_ = b.s[src]
        # Checks' side: plain sums in parts of at most LINK_PART cells, rows added at the foot of Checks.
        refs = ['%s%d' % (L(c), r) for r, c, _, _ in num]
        if len(refs) <= LINK_PART:
            f = ('=SUM(%s)' % ','.join(refs)) if refs else '=0'
        else:
            rows = []
            for j in range(0, len(refs), LINK_PART):
                r_ = s.row(None, 'Links on Checks from %s, numbers, part %d' % (src, j // LINK_PART + 1), None, italic=True)
                s.put('E%d' % r_, '=SUM(%s)' % ','.join(refs[j:j + LINK_PART]), fmt=F_TOT, italic=True)
                rows.append(r_)
            f = '=SUM(E%d:E%d)' % (rows[0], rows[-1])
        s.put('E%d' % num_row, f, fmt=F_TOT)
        first = S_.r
        _sum_parts(S_, 'lks_n_Checks', 'Cells Checks links to, numbers', ['%s%d' % (L(sc), sr) for _, _, sr, sc in num])
        # These rows read the cells Checks links, which include this sheet's own tests of its row tests: they take
        # no row test of their own (the test on Checks compares them).
        b.no_int_tests.setdefault(src, set()).update(set(range(first, S_.r)) | {S_.k['lks_n_Checks'], S_.k['lks_t_Checks_0']})
        # The joined text in parts that stay inside a cell. The first part is compared on its test row as always; each
        # later part sits on a row of its own on Checks and on the sheet it reads, and the first part's value on Checks
        # carries a mark where any of them differ, so a text cell typed over in any part reads ERROR.
        def value_of(sheet, r, c):
            if (sheet, r, c) in values:
                return values[(sheet, r, c)]
            cell = b.wb[sheet]._cells.get((r, c))
            return None if cell is None else cell.value
        runs = _text_parts(_link_text_items([x + (CHECKS, src) for x in txt], value_of), TEXT_PART)
        later = []
        for j, (a, z) in enumerate(runs[1:], 1):
            part = txt[a:z]
            rc = s.row('lk_t_Checks_%s_%d' % (src, j), 'Links on Checks from %s, text, part %d' % (src, j + 1), None, italic=True)
            s.put('E%d' % rc, '=' + '&"|"&'.join('%s%d' % (L(c), r) for r, c, _, _ in part), h='right', italic=True)
            rs = S_.row('lks_t_Checks_%d' % j, 'Cells Checks links to: text, joined, part %d' % (j + 1), None, italic=True)
            S_.put('%s%d' % (value_col(S_), rs), '=' + '&"|"&'.join('%s%d' % (L(sc), sr) for _, _, sr, sc in part))
            s.put('F%d' % rc, S_.link('lks_t_Checks_%d' % j, value_col(S_)), h='right', italic=True)
            b.integrity_rows.setdefault(src, set()).add(rs)
            b.no_int_tests[src].add(rs)
            later.append((rc, rs))
        first_part = txt[runs[0][0]:runs[0][1]] if runs else []
        f = ('=' + '&"|"&'.join('%s%d' % (L(c), r) for r, c, _, _ in first_part)) if first_part else '=""'
        if later:
            lo, hi = later[0][0], later[-1][0]       # the part rows are consecutive on Checks
            f += '&IF(SUMPRODUCT(--(E%d:E%d<>F%d:F%d))=0,"","#DIFFERS")' % (lo, hi, lo, hi)
        s.put('E%d' % txt_row, f, h='right')
        S_.put('%s%d' % (value_col(S_), S_.k['lks_t_Checks_0']),
               ('=' + '&"|"&'.join('%s%d' % (L(sc), sr) for _, _, sr, sc in first_part)) if first_part else '=""')
