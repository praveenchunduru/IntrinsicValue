"""Labeled gaps: where history or peers record no figure, the workbook shows "n.a." and computes around it.

A gap is typed as the text ``n.a.`` (blue, as an input, with the reason in the row's note), never a zero
and never a blank a formula would read as zero. After every sheet is built, ``guard`` walks the formulas
of the analysis sheets (Historicals, Peers, Summary, Advantage, Sensitivity) and wraps each one that
reads a gap-capable cell directly, or adds a column of components that holds one, in
``IF(COUNT(those cells)=COUNTA(those cells), formula, "n.a.")``. Its own row then becomes gap-capable, and the walk repeats
until nothing changes. Ranges that run across years or companies (medians, averages, highs and lows,
COUNTIF and SUMIF) skip text, so a gap drops out of them by formula. A range inside SUMPRODUCT that
could hold a gap is refused: SUMPRODUCT would return #VALUE!.

Rows typed for roic.py (lease balances, amortization, invested-capital lines) mark their gaps "nil": the
formulas there treat an untagged line as nil, as roic.py does, so those gaps do not propagate.
"""
import re

from .xlsx import Alignment


def lint(formula):
    from .workbook import lint as _lint
    _lint(formula)

GAP = 'n.a.'
SHEETS = ('Historicals', 'Peers', 'Summary', 'Advantage', 'Sensitivity')
_STR = re.compile(r'"[^"]*"')
_REF = re.compile(r"(?:(?:'([^']+)'|([A-Za-z][A-Za-z0-9_]*))!)?\$?([A-Z]{1,3})\$?(\d+)(?::\$?([A-Z]{1,3})\$?(\d+))?(?![\w(])")


def _col(letters):
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n


def _letters(n):
    s = ''
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def refs(formula, sheet):
    """(sheet, column letters, row, end column letters or None, end row or None) for each reference."""
    out = []
    for m in _REF.finditer(_STR.sub('""', formula)):
        name = m.group(1) or m.group(2) or sheet
        out.append((name, m.group(3), int(m.group(4)), m.group(5), int(m.group(6)) if m.group(6) else None))
    return out


def guard(b):
    """Wrap the formulas that read gaps; return the number of cells wrapped (also kept on ``b``)."""
    rows = {(sheet, r) for sheet, r, _c, _reason, nil in b.gap_cells if not nil}
    wrapped = set()
    changed = True
    while changed:
        changed = False
        for name in SHEETS:
            ws = b.s[name].ws if name in b.s else None
            if ws is None:
                continue
            for (r, c), cell in list(ws._cells.items()):
                f = cell.value
                if not (isinstance(f, str) and f.startswith('=')) or (name, r, c) in wrapped:
                    continue
                if '"%s"' % GAP in f and (name, r) not in rows:
                    # A formula that can say n.a. makes its row gap-capable.
                    rows.add((name, r))
                    changed = True
                if 'COUNT(' in f:
                    # Already written around gaps.
                    continue
                cells = []
                # SUMPRODUCT(--ISERROR(range)) counts errors and reads text as no error: safe with gaps.
                risky = 'SUMPRODUCT' in f.replace('SUMPRODUCT(--ISERROR(', '')
                for sheet, c1, r1, c2, r2 in refs(f, name):
                    if _col(c1) <= 4 and (c2 is None or _col(c2) <= 4):
                        continue                      # labels, units and source IDs hold no figures
                    if c2 is None:
                        if (sheet, r1) in rows:
                            cells.append('%s%s%d' % ('' if sheet == name else sheet + '!', c1, r1))
                    elif c1 == c2:
                        hit = [rr for rr in range(min(r1, r2), max(r1, r2) + 1) if (sheet, rr) in rows]
                        cells += ['%s%s%d' % ('' if sheet == name else sheet + '!', c1, rr) for rr in hit]
                        if hit and risky:
                            raise ValueError('%s!%s%d: SUMPRODUCT over a range that can hold a gap: %s' % (name, _letters(c), r, f))
                    elif risky and any((sheet, rr) in rows for rr in range(min(r1, r2), max(r1, r2) + 1)):
                        raise ValueError('%s!%s%d: SUMPRODUCT over a range that can hold a gap: %s' % (name, _letters(c), r, f))
                if not cells:
                    continue
                if re.fullmatch(r"=(?:[A-Za-z][A-Za-z0-9_]*!)?\$?[A-Z]{1,3}\$?\d+", f):
                    # A plain link shows the gap as it is.
                    pass
                else:
                    # Every cell it reads that could hold a gap holds a number (COUNTA counts text, COUNT does not).
                    listed = ','.join(dict.fromkeys(cells))
                    cell.value = '=IF(COUNT(%s)=COUNTA(%s),%s,"%s")' % (listed, listed, f[1:], GAP)
                    lint(cell.value)
                    wrapped.add((name, r, c))
                    a = cell.alignment
                    if a is None or a.horizontal is None:
                        cell.alignment = Alignment(horizontal='right', wrap_text=getattr(a, 'wrap_text', None) if a else None)
                if (name, r) not in rows:
                    rows.add((name, r))
                    changed = True
    b.gap_rows = rows
    b.gap_wrapped = len(wrapped)
    return len(wrapped)
