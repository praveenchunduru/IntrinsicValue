"""Evaluate the formulas of a workbook built with ``investmentideas.xlsx``, in Python.

The workbook builder (``workbook.py``) writes live formulas. This module computes
every formula's value so the file can carry cached values (it opens showing the
engine's numbers before any recalculation) and so the tests can check engine
parity offline, without a spreadsheet program. It is a second, independent route
to the numbers LibreOffice or Excel compute from the same formulas.

Only the part of the formula language the house standard allows is supported
(model-style.md rule 5.4): arithmetic, comparison and string literals; cell and
range references, on the same sheet or another; SUM, SUMPRODUCT, PRODUCT, INDEX,
MATCH, CHOOSE, IF, IFERROR, AND, OR, ABS, MIN, MAX, ROUND, COUNT, COUNTIF, COUNTA,
SUMIF, ISERROR, AVERAGE, MEDIAN, DATE, YEAR, MONTH, DAY, and ISFORMULA, which reads a cell's content (a
formula or not) and never its value. Arrays follow Excel: an
operator or ABS, ISERROR or a comparison applied to a range works element by
element, and SUMPRODUCT, SUM, MIN, MAX, AVERAGE and MEDIAN reduce them. Errors
are values (``XLError``) and propagate as Excel's do. Anything else raises
``FormulaError``, so a formula the standard bans cannot pass silently.
"""
from __future__ import annotations

import datetime as _dt
import math
import re

__all__ = ['XLError', 'FormulaError', 'Evaluator', 'evaluate', 'parse']


class FormulaError(ValueError):
    """A formula this evaluator (and the house standard) does not accept."""


class XLError(object):
    """A spreadsheet error value such as #DIV/0!."""
    __slots__ = ('code',)

    def __init__(self, code):
        self.code = code

    def __repr__(self):
        return self.code

    def __eq__(self, other):
        return isinstance(other, XLError) and other.code == self.code

    def __hash__(self):
        return hash(self.code)


DIV0, VALUE, REF, NA, NUM, NAME = (XLError(c) for c in ('#DIV/0!', '#VALUE!', '#REF!', '#N/A', '#NUM!', '#NAME?'))

_EPOCH = _dt.datetime(1899, 12, 30)


def _serial(value):
    if isinstance(value, _dt.datetime):
        whole = value
    else:
        whole = _dt.datetime(value.year, value.month, value.day)
    days = (whole - _EPOCH).days + (whole - _EPOCH).seconds / 86400.0
    if whole < _dt.datetime(1900, 3, 1):
        days -= 1
    return float(days)


def _date_of(serial):
    return (_EPOCH + _dt.timedelta(days=int(serial))).date()


# ---------------------------------------------------------------- parsing
_TOKEN = re.compile(r"""
    (?P<ws>\s+)
  | (?P<str>"(?:[^"]|"")*")
  | (?P<ref>(?:(?:'(?:[^']|'')+'|[A-Za-z_][A-Za-z0-9_]*)!)?\$?[A-Za-z]{1,3}\$?[0-9]+(?::\$?[A-Za-z]{1,3}\$?[0-9]+)?)
  | (?P<num>[0-9]+(?:\.[0-9]*)?(?:[eE][+-]?[0-9]+)?|\.[0-9]+(?:[eE][+-]?[0-9]+)?)
  | (?P<func>[A-Za-z][A-Za-z0-9.]*(?=\())
  | (?P<bool>TRUE|FALSE)(?![A-Za-z0-9(])
  | (?P<op><=|>=|<>|[-+*/^&=<>(),:%])
""", re.VERBOSE)
_CELL = re.compile(r"^\$?([A-Za-z]{1,3})\$?([0-9]+)$")


def _col_letter(n):
    s = ''
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _col_index(letters):
    n = 0
    for ch in letters.upper():
        n = n * 26 + ord(ch) - 64
    return n


def _tokens(text):
    pos, out = 0, []
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m:
            raise FormulaError('cannot read formula at %r: %s' % (text[pos:pos + 20], text))
        pos = m.end()
        kind = m.lastgroup
        if kind == 'ws':
            continue
        out.append((kind, m.group(kind)))
    return out


class _Parser(object):
    """Recursive descent, Excel precedence: comparison < & < +- < */ < ^ < unary minus < %."""

    def __init__(self, text, sheet):
        self.toks, self.i, self.sheet, self.text = _tokens(text), 0, sheet, text

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else (None, None)

    def take(self, value=None):
        tok = self.peek()
        if value is not None and tok[1] != value:
            raise FormulaError('expected %r in %s' % (value, self.text))
        self.i += 1
        return tok

    def parse(self):
        node = self.comparison()
        if self.i != len(self.toks):
            raise FormulaError('unexpected %r in %s' % (self.peek()[1], self.text))
        return node

    def comparison(self):
        node = self.concat()
        while self.peek()[1] in ('=', '<>', '<', '>', '<=', '>='):
            op = self.take()[1]
            node = ('bin', op, node, self.concat())
        return node

    def concat(self):
        node = self.additive()
        while self.peek()[1] == '&':
            self.take()
            node = ('bin', '&', node, self.additive())
        return node

    def additive(self):
        node = self.term()
        while self.peek()[1] in ('+', '-'):
            op = self.take()[1]
            node = ('bin', op, node, self.term())
        return node

    def term(self):
        node = self.power()
        while self.peek()[1] in ('*', '/'):
            op = self.take()[1]
            node = ('bin', op, node, self.power())
        return node

    def power(self):
        node = self.unary()
        while self.peek()[1] == '^':
            self.take()
            node = ('bin', '^', node, self.unary())
        return node

    def unary(self):
        if self.peek()[1] in ('-', '+'):
            op = self.take()[1]
            operand = self.unary()
            return ('neg', operand) if op == '-' else operand
        return self.primary()

    def primary(self):
        kind, value = self.take()
        if kind == 'num':
            return ('num', float(value))
        if kind == 'str':
            return ('str', value[1:-1].replace('""', '"'))
        if kind == 'bool':
            return ('bool', value == 'TRUE')
        if kind == 'ref':
            return self.reference(value)
        if kind == 'func':
            name = value.upper()
            self.take('(')
            args = []
            if self.peek()[1] != ')':
                while True:
                    args.append(self.comparison())
                    if self.peek()[1] == ',':
                        self.take()
                        continue
                    break
            self.take(')')
            return ('call', name, args)
        if value == '(':
            node = self.comparison()
            self.take(')')
            return node
        raise FormulaError('unexpected %r in %s' % (value, self.text))

    def reference(self, text):
        sheet = self.sheet
        if '!' in text:
            sheet, text = text.rsplit('!', 1)
            if sheet.startswith("'"):
                sheet = sheet[1:-1].replace("''", "'")
        if ':' in text:
            a, b = text.split(':')
            (c1, r1), (c2, r2) = self._cell(a), self._cell(b)
            return ('range', sheet, min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2))
        c, r = self._cell(text)
        return ('cell', sheet, r, c)

    @staticmethod
    def _cell(text):
        m = _CELL.match(text)
        return _col_index(m.group(1)), int(m.group(2))


def parse(text, sheet):
    """The syntax tree of formula ``text`` (with or without the leading '=') on ``sheet``."""
    return _Parser(text[1:] if text.startswith('=') else text, sheet).parse()


# ---------------------------------------------------------------- values
class _Array(object):
    """A rectangular block of values (a range or an element-wise result)."""
    __slots__ = ('rows',)

    def __init__(self, rows):
        self.rows = rows

    def flat(self):
        return [v for row in self.rows for v in row]

    @property
    def shape(self):
        return len(self.rows), (len(self.rows[0]) if self.rows else 0)


def _num(v):
    """A scalar as a number, as arithmetic sees it."""
    if isinstance(v, XLError):
        return v
    if v is None:
        return 0.0
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, (_dt.date, _dt.datetime)):
        return _serial(v)
    if isinstance(v, str):
        # Excel: text that reads as a number converts; an empty string (a formula's "") is #VALUE!.
        if v.strip() == '':
            return VALUE
        try:
            return float(v)
        except ValueError:
            return VALUE
    return VALUE


def _scalar(v):
    if isinstance(v, _Array):
        if v.shape == (1, 1):
            return v.rows[0][0]
        return VALUE
    return v


def _elementwise(fn, *args):
    arrays = [a for a in args if isinstance(a, _Array)]
    if not arrays:
        return fn(*args)
    shape = arrays[0].shape
    for a in arrays:
        if a.shape != shape:
            if a.shape not in ((1, shape[1]), (shape[0], 1), (1, 1)):
                return _Array([[NA] * shape[1] for _ in range(shape[0])])
    rows = []
    for i in range(shape[0]):
        row = []
        for j in range(shape[1]):
            vals = []
            for a in args:
                if isinstance(a, _Array):
                    r = 0 if a.shape[0] == 1 else i
                    c = 0 if a.shape[1] == 1 else j
                    vals.append(a.rows[r][c])
                else:
                    vals.append(a)
            row.append(fn(*vals))
        rows.append(row)
    return _Array(rows)


def _compare(op, a, b):
    if isinstance(a, XLError):
        return a
    if isinstance(b, XLError):
        return b
    a = '' if a is None and isinstance(b, str) else a
    b = '' if b is None and isinstance(a, str) else b
    if isinstance(a, str) or isinstance(b, str):
        if not (isinstance(a, str) and isinstance(b, str)):
            # Excel orders numbers before text
            ka, kb = (1 if isinstance(a, str) else 0), (1 if isinstance(b, str) else 0)
        else:
            ka, kb = a.lower(), b.lower()
    else:
        ka, kb = _num(a), _num(b)
        if isinstance(ka, XLError):
            return ka
        if isinstance(kb, XLError):
            return kb
    return {'=': ka == kb, '<>': ka != kb, '<': ka < kb, '>': ka > kb, '<=': ka <= kb, '>=': ka >= kb}[op]


def _arith(op, a, b):
    if op == '&':
        if isinstance(a, XLError):
            return a
        if isinstance(b, XLError):
            return b
        return _text(a) + _text(b)
    x, y = _num(a), _num(b)
    if isinstance(x, XLError):
        return x
    if isinstance(y, XLError):
        return y
    if op == '+':
        return x + y
    if op == '-':
        return x - y
    if op == '*':
        return x * y
    if op == '/':
        return DIV0 if y == 0 else x / y
    if op == '^':
        try:
            if x == 0 and y < 0:
                return DIV0
            r = x ** y
            if isinstance(r, complex) or not math.isfinite(r):
                return NUM
            return r
        except (OverflowError, ZeroDivisionError, ValueError):
            return NUM
    raise FormulaError(op)


def _text(v):
    if v is None:
        return ''
    if isinstance(v, bool):
        return 'TRUE' if v else 'FALSE'
    if isinstance(v, float):
        return repr(v) if not v.is_integer() else str(int(v))
    return str(v)


def _numbers(args, *, strict=False):
    """Numbers from function arguments: ranges skip text, booleans and blanks; direct values convert."""
    out = []
    for a in args:
        if isinstance(a, _Array):
            for v in a.flat():
                if isinstance(v, XLError):
                    return v
                if isinstance(v, bool) or v is None or isinstance(v, str):
                    continue
                out.append(_num(v))
        else:
            if isinstance(a, XLError):
                return a
            if a is None:
                continue
            n = _num(a)
            if isinstance(n, XLError):
                return n
            out.append(n)
    return out


def _truth(v):
    if isinstance(v, XLError):
        return v
    if isinstance(v, str):
        return VALUE
    return bool(_num(v))


# ---------------------------------------------------------------- evaluator
class Evaluator(object):
    """Values of every formula cell of a workbook, computed on demand and remembered."""

    def __init__(self, workbook):
        self.wb = workbook
        self.sheets = {ws.title: ws for ws in workbook.worksheets}
        self.values = {}
        self.trees = {}
        self._active = set()

    def raw(self, sheet, row, col):
        ws = self.sheets.get(sheet)
        if ws is None:
            return REF
        c = ws._cells.get((row, col))
        return None if c is None else c.value

    def is_formula(self, sheet, row, col):
        ws = self.sheets.get(sheet)
        c = ws._cells.get((row, col)) if ws is not None else None
        return c is not None and getattr(c, 'data_type', None) == 'f'

    def value(self, sheet, row, col):
        key = (sheet, row, col)
        if key in self.values:
            return self.values[key]
        v = self.raw(sheet, row, col)
        if self.is_formula(sheet, row, col):
            if key in self._active:
                raise FormulaError('circular reference at %s!%s%d' % (sheet, _col_letter(col), row))
            self._active.add(key)
            try:
                cached = self.trees.get(key)
                if cached is None or cached[0] != v:
                    cached = self.trees[key] = (v, parse(v, sheet))
                result = _scalar(self.eval(cached[1]))
            finally:
                self._active.discard(key)
            if isinstance(result, float) and not math.isfinite(result):
                result = NUM
            self.values[key] = result
            return result
        if isinstance(v, (_dt.date, _dt.datetime)):
            v = _serial(v)
        return v

    def eval(self, node):
        kind = node[0]
        if kind == 'num':
            return node[1]
        if kind == 'str':
            return node[1]
        if kind == 'bool':
            return node[1]
        if kind == 'cell':
            return self.value(node[1], node[2], node[3])
        if kind == 'range':
            _, sheet, r1, c1, r2, c2 = node
            return _Array([[self.value(sheet, r, c) for c in range(c1, c2 + 1)] for r in range(r1, r2 + 1)])
        if kind == 'neg':
            return _elementwise(lambda v: _arith('-', 0.0, v), self.eval(node[1]))
        if kind == 'bin':
            # A long chain (a + b + c ...) parses left-deep; walk its spine in a loop, not by recursion.
            spine = []
            while node[0] == 'bin':
                spine.append((node[1], node[3]))
                node = node[2]
            value = self.eval(node)
            for op, right in reversed(spine):
                rv = self.eval(right)
                if op in ('=', '<>', '<', '>', '<=', '>='):
                    value = _elementwise(lambda a, b, op=op: _compare(op, a, b), value, rv)
                else:
                    value = _elementwise(lambda a, b, op=op: _arith(op, a, b), value, rv)
            return value
        if kind == 'call':
            return self.call(node[1], node[2])
        raise FormulaError(kind)

    # -- functions
    def call(self, name, args):
        fn = getattr(self, '_f_' + name.replace('.', '_'), None)
        if fn is None:
            raise FormulaError('function %s is not allowed' % name)
        return fn(args)

    def _all(self, args):
        return [self.eval(a) for a in args]

    def _refs(self, args):
        """Arguments of SUM, MIN, MAX, AVERAGE, MEDIAN and PRODUCT: a reference to one cell is read as a reference, so
        text, a blank or a logical value in it is skipped, as Excel and LibreOffice do; a direct value converts."""
        return [_Array([[self.eval(a)]]) if a[0] == 'cell' else self.eval(a) for a in args]

    def _f_IF(self, args):
        test = _truth(_scalar(self.eval(args[0])))
        if isinstance(test, XLError):
            return test
        if test:
            return self.eval(args[1]) if len(args) > 1 else True
        return self.eval(args[2]) if len(args) > 2 else False

    def _f_IFERROR(self, args):
        v = _scalar(self.eval(args[0]))
        return self.eval(args[1]) if isinstance(v, XLError) else v

    def _f_AND(self, args):
        result = True
        for v in self._all(args):
            for item in (v.flat() if isinstance(v, _Array) else [v]):
                if isinstance(item, XLError):
                    return item
                if isinstance(item, str) or item is None:
                    continue
                if not _truth(item):
                    result = False
        return result

    def _f_OR(self, args):
        result = False
        for v in self._all(args):
            for item in (v.flat() if isinstance(v, _Array) else [v]):
                if isinstance(item, XLError):
                    return item
                if isinstance(item, str) or item is None:
                    continue
                if _truth(item):
                    result = True
        return result

    def _f_CHOOSE(self, args):
        n = _num(_scalar(self.eval(args[0])))
        if isinstance(n, XLError):
            return n
        k = int(n)
        if not 1 <= k < len(args):
            return VALUE
        return self.eval(args[k])

    def _f_ABS(self, args):
        return _elementwise(lambda v: (lambda n: n if isinstance(n, XLError) else abs(n))(_num(v)), self.eval(args[0]))

    def _f_ISERROR(self, args):
        return _elementwise(lambda v: isinstance(v, XLError), self.eval(args[0]))

    def _f_ISFORMULA(self, args):
        """Whether a cell holds a formula, element by element over a range (Excel 2013 and later). It reads the
        cells' contents, never their values, so a count of formulas typed over evaluates nothing it covers."""
        node = args[0]
        if node[0] == 'cell':
            return self.is_formula(node[1], node[2], node[3])
        if node[0] == 'range':
            _, sheet, r1, c1, r2, c2 = node
            return _Array([[self.is_formula(sheet, r, c) for c in range(c1, c2 + 1)] for r in range(r1, r2 + 1)])
        raise FormulaError('ISFORMULA takes a reference')

    def _f_ROUND(self, args):
        v, d = _num(_scalar(self.eval(args[0]))), _num(_scalar(self.eval(args[1])))
        if isinstance(v, XLError):
            return v
        if isinstance(d, XLError):
            return d
        q = 10 ** int(d)
        return math.floor(abs(v) * q + .5) / q * (1 if v >= 0 else -1)

    def _f_SUM(self, args):
        nums = _numbers(self._refs(args))
        return nums if isinstance(nums, XLError) else math.fsum(nums)

    def _f_PRODUCT(self, args):
        nums = _numbers(self._refs(args))
        if isinstance(nums, XLError):
            return nums
        out = 1.0
        for n in nums:
            out *= n
        return out

    def _f_MIN(self, args):
        nums = _numbers(self._refs(args))
        return nums if isinstance(nums, XLError) else (min(nums) if nums else 0.0)

    def _f_MAX(self, args):
        nums = _numbers(self._refs(args))
        return nums if isinstance(nums, XLError) else (max(nums) if nums else 0.0)

    def _f_AVERAGE(self, args):
        nums = _numbers(self._refs(args))
        if isinstance(nums, XLError):
            return nums
        return DIV0 if not nums else math.fsum(nums) / len(nums)

    def _f_MEDIAN(self, args):
        nums = _numbers(self._refs(args))
        if isinstance(nums, XLError):
            return nums
        if not nums:
            return NUM
        s = sorted(nums)
        m = len(s) // 2
        return s[m] if len(s) % 2 else (s[m - 1] + s[m]) / 2

    def _f_SUMPRODUCT(self, args):
        arrays = []
        for a in self._all(args):
            if not isinstance(a, _Array):
                a = _Array([[a]])
            arrays.append(a)
        shape = arrays[0].shape
        if any(a.shape != shape for a in arrays):
            return VALUE
        total = []
        for i in range(shape[0]):
            for j in range(shape[1]):
                prod = 1.0
                for a in arrays:
                    v = a.rows[i][j]
                    if isinstance(v, XLError):
                        return v
                    if isinstance(v, bool):
                        n = 1.0 if v else 0.0
                        # Excel: a bare boolean array counts as zero in SUMPRODUCT unless coerced;
                        # the builder always coerces with -- or arithmetic, so treat it as the number.
                    elif v is None or isinstance(v, str):
                        n = 0.0
                    else:
                        n = _num(v)
                    prod *= n
                total.append(prod)
        return math.fsum(total)

    def _f_COUNTA(self, args):
        count = 0
        for node, v in zip(args, self._all(args)):
            if isinstance(v, _Array):
                if node[0] == 'range':
                    _, sheet, r1, c1, r2, c2 = node
                    count += sum(1 for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)
                                 if self.raw(sheet, r, c) is not None)
                else:
                    count += sum(1 for item in v.flat() if item is not None)
            elif v is not None:
                count += 1
        return float(count)

    def _f_COUNT(self, args):
        """Numbers only: text (a labeled gap, "n.a."), blanks, booleans and errors in a reference are skipped."""
        count = 0
        for v in self._all(args):
            items = v.flat() if isinstance(v, _Array) else [v]
            count += sum(1 for item in items if isinstance(item, (int, float, _dt.date)) and not isinstance(item, bool))
        return float(count)

    def _f_SUMIF(self, args):
        rng, crit = self.eval(args[0]), _scalar(self.eval(args[1]))
        total = self.eval(args[2]) if len(args) > 2 else rng
        items = rng.flat() if isinstance(rng, _Array) else [rng]
        values = total.flat() if isinstance(total, _Array) else [total]
        if len(values) != len(items):
            return VALUE
        out = []
        for item, value in zip(items, values):
            if self._criterion(item, crit) and isinstance(value, (int, float)) and not isinstance(value, bool):
                out.append(float(value))
        return math.fsum(out)

    @staticmethod
    def _criterion(item, crit):
        op, target = '=', crit
        if isinstance(crit, str):
            for prefix in ('<=', '>=', '<>', '<', '>', '='):
                if crit.startswith(prefix):
                    op, target = prefix, crit[len(prefix):]
                    break
            try:
                target = float(target)
            except ValueError:
                pass
        if isinstance(item, XLError) or item is None:
            return False
        if isinstance(target, str):
            return isinstance(item, str) and _compare(op, item, target) is True
        return not isinstance(item, str) and _compare(op, item, target) is True

    def _f_COUNTIF(self, args):
        rng, crit = self.eval(args[0]), _scalar(self.eval(args[1]))
        items = rng.flat() if isinstance(rng, _Array) else [rng]
        op, target = '=', crit
        if isinstance(crit, str):
            for prefix in ('<=', '>=', '<>', '<', '>', '='):
                if crit.startswith(prefix):
                    op, target = prefix, crit[len(prefix):]
                    break
            try:
                target = float(target)
            except ValueError:
                pass
        count = 0
        for item in items:
            if isinstance(item, XLError) or item is None:
                continue
            if isinstance(target, str):
                if isinstance(item, str) and _compare(op, item, target) is True:
                    count += 1
            elif not isinstance(item, str) and _compare(op, item, target) is True:
                count += 1
        return float(count)

    def _f_INDEX(self, args):
        rng = self.eval(args[0])
        if not isinstance(rng, _Array):
            rng = _Array([[rng]])
        r = _num(_scalar(self.eval(args[1])))
        c = _num(_scalar(self.eval(args[2]))) if len(args) > 2 else None
        if isinstance(r, XLError):
            return r
        if isinstance(c, XLError):
            return c
        rows, cols = rng.shape
        if c is None:
            if rows == 1:
                r, c = 1, r
            elif cols == 1:
                c = 1
            else:
                return REF
        r, c = int(r), int(c)
        if not (1 <= r <= rows and 1 <= c <= cols):
            return REF
        return rng.rows[r - 1][c - 1]

    def _f_MATCH(self, args):
        target = _scalar(self.eval(args[0]))
        rng = self.eval(args[1])
        kind = _num(_scalar(self.eval(args[2]))) if len(args) > 2 else 1.0
        if isinstance(target, XLError):
            return target
        if kind != 0:
            raise FormulaError('MATCH is used with exact match only')
        items = rng.flat() if isinstance(rng, _Array) else [rng]
        for i, item in enumerate(items, 1):
            if isinstance(item, XLError) or item is None:
                continue
            if isinstance(target, str) != isinstance(item, str):
                continue
            if _compare('=', item, target) is True:
                return float(i)
        return NA

    def _f_DATE(self, args):
        y, m, d = (_num(_scalar(v)) for v in self._all(args))
        for v in (y, m, d):
            if isinstance(v, XLError):
                return v
        y, m, d = int(y), int(m), int(d)
        y += (m - 1) // 12
        m = (m - 1) % 12 + 1
        first = _dt.date(y, m, 1)
        return _serial(first) + d - 1

    def _part(self, args, attr):
        v = _num(_scalar(self.eval(args[0])))
        if isinstance(v, XLError):
            return v
        return float(getattr(_date_of(v), attr))

    def _f_YEAR(self, args):
        return self._part(args, 'year')

    def _f_MONTH(self, args):
        return self._part(args, 'month')

    def _f_DAY(self, args):
        return self._part(args, 'day')


def evaluate(workbook, known=None, stale=(), trees=None):
    """{(sheet, row, column): value} for every formula cell of ``workbook``.

    ``known`` is an earlier result to start from: every cell in it keeps its value except the cells in ``stale``
    (formulas written or changed since, and everything that reads them), which are computed again. ``trees`` is a
    parse cache ({cell: (formula, tree)}) shared between evaluations; a formula that changed is parsed again."""
    ev = Evaluator(workbook)
    if trees is not None:
        ev.trees = trees
    if known:
        stale = set(stale)
        ev.values.update((k, v) for k, v in known.items() if k not in stale)
    out = {}
    for ws in workbook.worksheets:
        for (row, col), cell in sorted(ws._cells.items()):
            if getattr(cell, 'data_type', None) == 'f':
                out[(ws.title, row, col)] = ev.value(ws.title, row, col)
    return out, ev


def references(tree):
    """Every reference in a formula's syntax tree: ('cell', sheet, row, col) and ('range', sheet, r1, c1, r2, c2)."""
    out = []
    stack = [tree]
    while stack:
        node = stack.pop()
        kind = node[0]
        if kind in ('cell', 'range'):
            out.append(node)
        elif kind == 'neg':
            stack.append(node[1])
        elif kind == 'bin':
            stack.extend((node[2], node[3]))
        elif kind == 'call':
            stack.extend(node[2])
    return out
