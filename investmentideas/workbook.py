"""The valuation workbook: a banker-grade Excel model, with live formulas, built from a saved run.

``build_workbook(run_dir, history=..., peers=..., out=...)`` writes the twelve sheets
of house-style/model-style.md (Cover, Summary, Inputs, WACC, DCF, Cases,
Sensitivity, History, Peers, Advantage, Sources, Checks) for any saved run of the
pipeline, from its ``assumptions.json``, ``valuation.json`` and ``sources.json``,
from ``history.collect_history`` and ``peers.collect_peers`` output, and from an
optional company-specific extras file. Every figure the engine publishes in
``valuation.json`` is either computed by the workbook's own formulas or, where it
is a solution the engine finds by search (a goal seek), typed as the engine's
figure and proved by a full recalculation at that figure. Checks test the two
against each other; ``build_workbook`` also evaluates every formula in Python
(``workbook_eval``) and refuses to save a workbook whose formulas do not
reproduce the engine to within 1e-9 relative.

The sheet builders live in ``workbook_data`` (History, Peers), ``workbook_model``
(Inputs, WACC, DCF, Cases, Sensitivity) and ``workbook_report`` (Summary, Cover,
Advantage, Sources, Checks); ``workbook_cases`` derives the list of alternative
cases from the run, and ``workbook_integrity`` writes the section every sheet ends
with (formulas typed over, row tests, links against their sources) and the registers
on Inputs (model-style 6.7 to 6.9). This module holds the shared layout rules: fonts, colors,
number formats, the column grid, a row cursor per sheet, the lint that refuses a
numeric literal or a cross-sheet calculation inside a formula, print setup, the
keys file and the cached values.

Usage from the command line: ``tools/build_workbook.py RUN_DIR``.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import math
import os
import re

from . import xlsx
from .xlsx import Alignment, Border, Font, PatternFill, Side

SCHEMA = 'intrinsicvalue.workbook/1'
# Excel's user interface reserves the sheet name "History" (change tracking) and XlsxWriter refuses it,
# so the reported-history sheet is named Historicals (model-style 1.1 as amended in version 1.8).
HIST = 'Historicals'
SHEETS = ('Cover', 'Summary', 'Inputs', 'WACC', 'DCF', 'Cases', 'Sensitivity', HIST, 'Peers', 'Advantage',
          'Sources', 'Checks')
TAB = {'Cover': '1F3864', 'Summary': '1F3864', 'Inputs': 'FFC000', 'WACC': '2F5597', 'DCF': '2F5597',
       'Cases': '2F5597', 'Sensitivity': '2F5597', HIST: 'A6A6A6', 'Peers': 'A6A6A6', 'Advantage': 'A6A6A6',
       'Sources': 'A6A6A6', 'Checks': 'C00000'}
SCENARIOS = (('bear', 'Pessimistic'), ('base', 'Base'), ('bull', 'Optimistic'))
SCENARIO_NAMES = [name for _, name in SCENARIOS]

# ---------------------------------------------------------------- style (model-style.md section 3 and 4)
BLUE, BLACK, GREEN = '0000FF', '000000', '008000'
F_M = '#,##0_);(#,##0);"-"_)'
F_PS = '$#,##0.00_);($#,##0.00);"-"_)'
F_PCT = '0.0%_);(0.0%);"-"_)'
F_RATE = '0.00%_);(0.00%);"-"_)'
F_X = '0.0"x"_);(0.0"x");"-"_)'
F_S2C = '0.00"x"_);(0.00"x");"-"_)'
F_BETA = '0.00_)'
F_DF = '0.000_)'
F_SH = '#,##0.0_);(#,##0.0);"-"_)'
F_PER = '0.00_)'
F_CNT = '0_);(0);"-"_)'
F_FYA = '"FY"0"A"'
F_FYE = '"FY"0"E"'
F_DATE = 'd mmm yyyy'
F_MON = 'mmm-yy'
F_PTS = F_RATE
F_TXT = '@'
SEC_FILL = PatternFill('solid', start_color='D9E1F2', end_color='D9E1F2')
SWITCH_FILL = PatternFill('solid', start_color='FFF2CC', end_color='FFF2CC')
OK_FILL = PatternFill('solid', start_color='C6EFCE', end_color='C6EFCE')
ERR_FILL = PatternFill('solid', start_color='FFC7CE', end_color='FFC7CE')
DIF_FILL = PatternFill('solid', start_color='FFEB9C', end_color='FFEB9C')
THIN = Side(style='thin', color='000000')
DBL = Side(style='double', color='000000')
MED = Side(style='medium', color='000000')
YC = [xlsx.get_column_letter(7 + i) for i in range(10)]        # G..P, forecast years 1 to 10
TIME_W = [2, 42, 9, 8, 12, 11] + [11] * 10 + [11, 48]
STD_W = [2, 42, 9, 8, 14, 48]
# The words rule 7.10 keeps out of every label and note (whole words); company names are exempt.
BANNED = re.compile(r'\b(rating|buy|sell|hold|target|upside|downside|entry|position|probability)\b|margin of safety|—',
                    re.IGNORECASE)
LINK_RE = re.compile(r"^=('[^']+'|[A-Za-z]+)!\$?[A-Z]{1,3}\$?\d+$")
NUMBER_RE = re.compile(r'(?<![A-Za-z_.$])\d+\.?\d*(?:[eE][+-]?\d+)?')


class WorkbookError(ValueError):
    """A run the builder cannot turn into a workbook that reproduces the engine."""


CROSS_ISFORMULA = re.compile(r"ISFORMULA\((?:'[^']+'|[A-Za-z]+)!\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?\)")


def lint(formula, sheet=None):
    """Refuse a formula that calculates across sheets or carries a number other than 0 or 1 (rules 5.1, 5.3). On
    Checks, ISFORMULA may take a cell on another sheet: it reads whether the cell holds a formula, never its value
    (rule 5.3 as amended in version 1.10)."""
    plain = CROSS_ISFORMULA.sub('ISFORMULA(A1)', formula) if sheet == 'Checks' else formula
    if '!' in plain and not LINK_RE.match(plain):
        raise WorkbookError('not a pure link: ' + formula)
    body = re.sub(r'"[^"]*"', '', formula)
    body = re.sub(r"(?:'[^']+'|[A-Za-z]+)!", '', body)
    body = re.sub(r'\$?[A-Z]{1,3}\$?\d+', '', body)
    for n in NUMBER_RE.findall(body):
        if n not in ('0', '1'):
            raise WorkbookError('number inside a formula: ' + formula)
    for name in re.findall(r'([A-Z][A-Z0-9.]*)\(', body):
        if name not in ALLOWED_FUNCTIONS:
            raise WorkbookError('function %s is not on the allowed list: %s' % (name, formula))
    # Excel's own limits: 8,192 characters as stored (ISFORMULA is stored as _xlfn.ISFORMULA), 255 arguments to a
    # function, 64 levels of nesting.
    if len(formula) + 6 * formula.count('ISFORMULA(') > 8192:
        raise WorkbookError('formula longer than Excel allows (%d characters): %s...' % (len(formula), formula[:80]))
    stack, deepest = [], 0
    for ch in re.sub(r'"[^"]*"', '""', formula):
        if ch == '(':
            stack.append(1)
            deepest = max(deepest, len(stack))
        elif ch == ')' and stack:
            if stack.pop() > 255:
                raise WorkbookError('a function with more than 255 arguments: %s...' % formula[:80])
        elif ch == ',' and stack:
            stack[-1] += 1
    if deepest > 64:
        raise WorkbookError('formula nested deeper than Excel allows: %s...' % formula[:80])


# ISFORMULA (Excel 2013 and later) counts formulas typed over (model-style 5.4 as amended in version 1.9).
ALLOWED_FUNCTIONS = {'SUM', 'SUMPRODUCT', 'PRODUCT', 'INDEX', 'MATCH', 'CHOOSE', 'IF', 'IFERROR', 'AND', 'OR', 'ABS',
                     'MIN', 'MAX', 'ROUND', 'COUNT', 'COUNTIF', 'COUNTA', 'SUMIF', 'ISERROR', 'AVERAGE', 'MEDIAN', 'YEARFRAC', 'DATE',
                     'YEAR', 'MONTH', 'DAY', 'ISFORMULA'}


def col(letter):
    return xlsx.column_index_from_string(letter)


def L(index):
    return xlsx.get_column_letter(index)


def mm(value):
    """Whole currency units to millions; None stays None."""
    return None if value is None else value / 1e6


def day(text):
    if text is None:
        return None
    if isinstance(text, dt.date):
        return text
    y, m, d = (int(x) for x in str(text)[:10].split('-'))
    return dt.date(y, m, d)


def plain_money(value):
    return '{:,.0f}'.format(value)


class Sheet(object):
    """One sheet: a row cursor, a key-to-row map and the common row shapes (head.py, generalized)."""

    def __init__(self, builder, name, title, widths, freeze, last, notecol, titles, row4=('E', 'F'), first_row=6):
        self.b, self.name = builder, name
        self.ws = builder.wb[name]
        self.r, self.k, self.secs = first_row, {}, []
        self.last, self.notecol, self.titles = last, notecol, titles
        self.forced_breaks = []
        self.paper = 'letter'
        self.fixed_scale = None
        self.one_page_tall = False
        self.no_wrap = set()
        ws = self.ws
        ws.sheet_view.showGridLines = False
        ws.sheet_view.zoomScale = 85
        for i, w in enumerate(widths):
            ws.column_dimensions[L(i + 1)].width = w
        self.put('B1', builder.company_line, bold=True, size=14)
        ws.row_dimensions[1].height = 20
        self.put('B2', title, bold=True, size=12)
        self.put('B3', builder.units, size=9)
        self.put('B4', 'Scenario in use')
        if name == 'Inputs':
            self.put(row4[0] + '4', '=E10', h='left')
            self.put(row4[1] + '4', '=E13', fmt=F_DATE, h='left')
        else:
            self.put(row4[0] + '4', '=Inputs!$E$10', h='left')
            self.put(row4[1] + '4', '=Inputs!$E$13', fmt=F_DATE, h='left')
        ws.freeze_panes = freeze

    # -- cells
    def put(self, ref, value, kind=None, fmt=None, bold=False, italic=False, size=10, h=None, wrap=False, note=False,
            underline=None):
        return self.b.put(self.ws, ref, value, kind=kind, fmt=fmt, bold=bold, italic=italic, size=size, h=h, wrap=wrap,
                          note=note, underline=underline)

    def ref(self, key, column='E', absolute=True):
        return ('$%s$%d' if absolute else '%s%d') % (column, self.k[key])

    def link(self, key, column='E'):
        return '=%s!$%s$%d' % (self.name, column, self.k[key])

    def rlink(self, key, column):
        """A link that reads the same column relatively (for timeline rows, rule 5.2)."""
        return '=%s!%s%d' % (self.name, column, self.k[key])

    def sec(self, text, last=None):
        self.secs.append(self.r)
        for c in range(2, col(last or self.last) + 1):
            self.ws.cell(self.r, c).fill = SEC_FILL
        self.put('B%d' % self.r, text, bold=True)
        self.r += 1
        return self.r - 1

    def gap(self, n=1):
        self.r += n

    def row(self, key, label, unit=None, src=None, note=None, bold=False, italic=False, wrap_note=True):
        r = self.r
        if key:
            if key in self.k:
                raise WorkbookError('%s: key %s used twice' % (self.name, key))
            self.k[key] = r
        self.put('B%d' % r, label, bold=bold, italic=italic)
        if unit:
            self.put('C%d' % r, unit, h='center')
        if src:
            self.put('D%d' % r, src, h='center')
            self.b.cite(src)
        if note:
            self.note(r, note, wrap=wrap_note)
        self.r += 1
        return r

    def note(self, r, text, wrap=True):
        self.put('%s%d' % (self.notecol, r), text, size=9, note=True, wrap=wrap)

    def na(self, column, r, reason=None, nil=False):
        """A labeled gap: the figure history or peers could not supply, typed as n.a. (never nil or blank)."""
        from .workbook_gaps import GAP
        self.put('%s%d' % (column, r), GAP, kind='in', h='right')
        self.b.gap_cells.append((self.name, r, column, reason, nil))

    def v(self, column, r, value, fmt, **kw):
        if value is None:
            return None
        return self.put('%s%d' % (column, r), value, fmt=fmt, **kw)

    def one(self, key, label, unit, src, value, fmt, note=None, column='E', **kw):
        r = self.row(key, label, unit, src, note, bold=kw.get('bold', False), italic=kw.get('italic', False))
        self.v(column, r, value, fmt, **kw)
        return r

    def series(self, key, label, unit, src, cols, values, fmt, note=None, **kw):
        r = self.row(key, label, unit, src, note, bold=kw.get('bold', False), italic=kw.get('italic', False))
        for i, c in enumerate(cols):
            value = values(c, i) if callable(values) else values[i]
            if isinstance(value, str) and '{r}' in value:
                value = value.replace('{r}', str(r))
            self.v(c, r, value, fmt, **kw)
        return r

    def header_row(self, first, heads, start='E', height=None, wrap=True, align='right', last=None):
        """A bold table header with a thin bottom border (rule 2.5)."""
        r = self.row(None, first)
        self.put('B%d' % r, first, bold=True)
        for i, text in enumerate(heads):
            if text is None:
                continue
            self.put('%s%d' % (L(col(start) + i), r), text, bold=True, h=align, wrap=wrap)
        if height:
            self.ws.row_dimensions[r].height = height
        self.border(r, 2, col(last or self.last), bottom=THIN)
        return r

    def units_row(self, units, start='E'):
        r = self.row(None, 'Unit')
        for i, u in enumerate(units):
            if u:
                self.put('%s%d' % (L(col(start) + i), r), u, h='right')
        return r

    def border(self, r, c1, c2, top=None, bottom=None):
        for c in range(c1, c2 + 1):
            cell = self.ws.cell(r, c)
            old = cell.border
            cell.border = Border(top=top or old.top, bottom=bottom or old.bottom, left=old.left, right=old.right)

    def total_border(self, r, c1, c2, key_output=False):
        self.border(r, col(c1), col(c2), top=THIN, bottom=DBL if key_output else None)

    def page_break_before(self, row):
        if row > 1:
            self.forced_breaks.append(row)

    def error_count(self, exclude=None, label_col='E'):
        """The count of error values on this sheet, under the content (rule 6.3)."""
        self.gap()
        end = self.r - 1
        r = self.row('errors', 'Error values on this sheet', 'count')
        if exclude:
            parts = []
            start = 1
            for a, z in sorted(exclude):
                if a - 1 >= start:
                    parts.append('SUMPRODUCT(--ISERROR(B%d:%s%d))' % (start, self.last, a - 1))
                start = z + 1
            parts.append('SUMPRODUCT(--ISERROR(B%d:%s%d))' % (start, self.last, end))
            formula = '=' + '+'.join(parts)
        else:
            formula = '=SUMPRODUCT(--ISERROR(B1:%s%d))' % (self.last, end)
        self.v(label_col, r, formula, F_CNT)
        return r


class Builder(object):
    """State shared by the sheet builders: the workbook, the run, the sheets and the sources cited."""

    def __init__(self, run, history, peers, peers_latest=None, extras=None, built=None):
        self.run = run
        self.history = history
        self.peers = peers
        self.peers_latest = peers_latest
        self.extras = extras or {}
        self.built = built or dt.date.today()
        self.wb = xlsx.Workbook()
        # The writer starts with one sheet: it becomes the Cover, so the book holds the twelve sheets only.
        self.wb.active.title = SHEETS[0]
        for name in SHEETS[1:]:
            self.wb.create_sheet(name)
        self.wb._default_font = self.wb._intern(Font(name='Arial', size=10, family=2), Font)
        self.cited = set()
        self.text_cells = set()
        # Every string in the inputs that starts with "=": text from a filing, a run or a peer record that the
        # builder writes (alone or at the start of a label) must stay text, never become a formula.
        self.data_text = _equals_strings((run.plan, run.val, run.sources, history, peers, peers_latest, extras),
                                         extra=(run.entity, run.ticker, getattr(run, 'name', None)))
        self.gap_cells = []      # (sheet, row, column, reason, nil): labeled gaps (workbook_gaps)
        self.src = {}
        self.input_files = {}
        self.formulas = 0
        self.s = {}
        self.ticker = run.ticker
        self.company_line = '%s (%s)' % (run.entity, run.ticker)
        self.units = run.units_statement
        self.tests = []          # (key, row) on Checks, filled by workbook_report

    # -- writing
    def put(self, ws, ref, value, kind=None, fmt=None, bold=False, italic=False, size=10, h=None, wrap=False,
            note=False, underline=None):
        cell = ws[ref]
        if isinstance(value, float) and not math.isfinite(value):
            raise WorkbookError('%s!%s: not a finite number' % (ws.title, ref))
        is_formula = (isinstance(value, str) and value.startswith('=') and kind != 'text' and
                      not any(value.startswith(text) for text in self.data_text))
        if isinstance(value, str) and not is_formula:
            # Text the builder writes is stored as text, never read as a formula (xlsx.Cell.set_text).
            cell.set_text(value)
            self.text_cells.add((ws.title, cell.row, cell.column))
            kind = None if kind == 'text' else kind
        else:
            cell.value = value
        if is_formula:
            lint(value, ws.title)
            self.formulas += 1
            if fmt == F_TXT:
                fmt, h = None, (h or 'left')
        elif isinstance(value, str) and not note and BANNED.search(value) and not self._exempt(value):
            raise WorkbookError('%s!%s: banned word in %r (rule 7.10)' % (ws.title, ref, value))
        if kind is None:
            kind = ('ln' if '!' in value else 'f') if is_formula else ('tx' if isinstance(value, str) else 'in')
        colour = {'in': BLUE, 'f': BLACK, 'ln': GREEN, 'tx': BLACK}[kind]
        cell.font = Font(name='Arial', size=size, bold=bold, italic=italic, color=colour, underline=underline)
        if fmt:
            cell.number_format = fmt
        if h is None:
            h = 'left' if (kind == 'tx' or fmt == F_TXT) else 'right'
        cell.alignment = Alignment(horizontal=h, vertical='top' if wrap else 'bottom', wrap_text=wrap,
                                   indent=1 if note else 0)
        if note and isinstance(value, str) and BANNED.search(value) and not self._exempt(value):
            raise WorkbookError('%s!%s: banned word in note %r (rule 7.10)' % (ws.title, ref, value))
        return cell

    def _exempt(self, text):
        """Company names (Target is a company), the Cover statement and the engine's field names quoted as
        locators (valuation.json paths such as scenarios.bear.probability) are exempt from rule 7.10."""
        stripped = text.replace('This file contains no rating, price target or recommendation.', '')
        stripped = re.sub(r'\b[a-z][a-z0-9_]*(?:(?:\.|\[)[A-Za-z0-9_\]\[]+)+', '', stripped)
        for name in self.company_names():
            stripped = re.sub(r'\b%s\b' % re.escape(name), '', stripped, flags=re.IGNORECASE)
        return not BANNED.search(stripped)

    def company_names(self):
        names = {self.run.entity, self.ticker}
        for c in (self.peers or {}).get('companies') or []:
            names.add(c.get('ticker') or '')
            names.add(self.peer_name(c))
        return [n for n in names if n]

    def peer_name(self, record):
        extras = (self.extras.get('peer_names') or {})
        if record.get('ticker') in extras:
            return extras[record['ticker']]
        return short_name(record.get('issuer') or record.get('ticker') or '')

    def cite(self, source_id):
        for part in re.split(r'[,\s]+', source_id):
            if part:
                self.cited.add(part)


    # -- sources
    def annual_report_id(self, fy):
        """A source ID for the annual report the segment note of fiscal year ``fy`` comes from (F + two digits)."""
        filings = ((self.history or {}).get('segments') or {}).get('filings') or []
        match = [f for f in filings if f.get('fiscal_year') == fy and f.get('status') == 'read']
        if not match:
            return None
        f = sorted(match, key=lambda x: x.get('filed') or '')[-1]
        sid = 'F%02d' % (fy % 100)
        self.src.setdefault(sid, (sid, 'Annual report (%s) for fiscal %d, filed %s' % (f.get('form', '10-K'), fy, f.get('filed')),
                                  'SEC, EDGAR', f.get('index_url') or f.get('document_url') or '', f.get('filed'),
                                  (self.history or {}).get('generated_at', '')[:10], 'Segments on %s' % HIST))
        self.cited.add(sid)
        return sid

    def segment_report_id(self, fy, line='revenue'):
        """The source ID of the annual report history read fiscal ``fy``'s segment figures from (its basis)."""
        seg = (self.history or {}).get('segments') or {}
        basis = (((seg.get('lines') or {}).get(line) or {}).get('basis') or {}).get(str(fy)) or {}
        acc = basis.get('filing')
        match = [f for f in seg.get('filings') or [] if acc and f.get('accession') == acc]
        return self.annual_report_id(match[0]['fiscal_year']) if match else self.annual_report_id(fy)

    def peer_source_id(self, rec):
        rivals = [c for c in (self.peers or {}).get('companies') or [] if c.get('role') == 'peer' and c.get('status') == 'included']
        i = [c['ticker'] for c in rivals].index(rec['ticker']) + 1
        sid = 'P%d' % i
        fy = rec.get('fiscal_year') or {}
        self.src.setdefault(sid, (sid, 'SEC company facts and annual report: %s, fiscal year to %s' % (self.peer_name(rec), fy.get('end')),
                                  'SEC, EDGAR', rec.get('companyfacts_url') or '', fy.get('filed'),
                                  ((self.peers or {}).get('retrieved_at') or '')[:10] or None, 'Peers: %s' % self.peer_name(rec)))
        self.cited.add(sid)
        return sid

    def peers_pe(self):
        out = []
        for c in (self.peers or {}).get('companies') or []:
            m = (c.get('multiples') or {}).get('price_to_earnings') or {}
            if m.get('value') is not None:
                out.append(m['value'])
        return out

    def source_rows(self):
        """Every source the workbook cites: the run's own, the two data pulls, the conventions, the extras."""
        rows = dict(self.src)
        run = self.run
        for item in run.sources if isinstance(run.sources, list) else []:
            sid = item.get('id')
            if sid in self.cited and sid not in rows:
                data = item.get('data') or {}
                doc = (data.get('quote_observed_at_utc') or '')[:10] or None
                rows[sid] = (sid, item.get('title') or sid, _publisher(item), item.get('url') or '', doc,
                             (item.get('retrieved_at') or '')[:10] or None, 'The saved run\'s source %s' % sid)
        files = self.input_files
        rows['HA'] = ('HA', 'IntrinsicValue run %s: the plan and the engine\'s output' % run.name, 'IntrinsicValue',
                      os.path.join(run.folder_ref, 'assumptions.json') + ' and valuation.json',
                      run.val.get('effective_valuation_date', run.val.get('valuation_date')),
                      run.val.get('valuation_date'), run.val.get('valuation_date_notice') or 'House forecasts, the engine\'s figures and the solved inputs')
        rows['HS'] = ('HS', 'Reported history: SEC company facts, sixteen fiscal years, as history.collect_history reads them',
                      'SEC, EDGAR', '%s (from %s)' % (files.get('history') or 'history.json', (self.history or {}).get('companyfacts_url', '')),
                      _latest_filed(self.history), ((self.history or {}).get('generated_at') or '')[:10] or None,
                      'Every figure on %s from company facts' % HIST)
        rows['HG'] = ('HG', 'Segment notes of each annual report, as history.collect_history reads them', 'SEC, EDGAR',
                      files.get('history') or 'history.json', _latest_filed(self.history),
                      ((self.history or {}).get('generated_at') or '')[:10] or None, 'Segments; the row of IDs names each annual report')
        rows['C1'] = ('C1', 'Return on invested capital by the method of roic.py (Mauboussin and Callahan, October 2022)',
                      'IntrinsicValue', 'investmentideas/roic.py', None, None, 'Method settings and the opening invested capital')
        rows['EC'] = ('EC', 'Engine conventions: constants of valuation.py', 'IntrinsicValue', 'investmentideas/valuation.py', None, None,
                      'Years at the initial rate, the glide end, R&D life, the least terminal gap, the fixed returns of the convention rows')
        rows['MC'] = ('MC', 'Model conventions set by the workbook builder', 'IntrinsicValue', 'investmentideas/workbook.py', None,
                      self.built.isoformat(), 'Check settings, bounds, the build date and the scenario switch')
        if self.peers:
            rows['PP'] = ('PP', 'Peer figures as peers.collect_peers reads them from company facts', 'SEC, EDGAR',
                          files.get('peers') or 'peers.json', self.peers.get('valuation_date'), ((self.peers.get('retrieved_at') or '')[:10]) or None,
                          'Every typed figure on Peers but the market rows; the row of IDs names each company')
            closes = {((c.get('figures') or {}).get('price') or {}).get('as_of')
                      for c in self.peers.get('companies') or [] if c.get('status') == 'included'}
            day = next(iter(closes)) if len(closes) == 1 else None
            timing = 'on ' + day if day else 'on or before %s' % self.peers.get('valuation_date')
            rows['PM'] = ('PM', 'Closing prices %s from Yahoo Finance daily charts, saved in the peer pull' % timing,
                          'Yahoo Finance', files.get('peers') or 'peers.json', day,
                          ((self.peers.get('retrieved_at') or '')[:10]) or None, 'Market rows on Peers')
        if getattr(self, 'latest', None):
            lt = self.latest
            if lt['source'] == 'HQ':
                rows['HQ'] = ('HQ', 'Latest quarterly balance sheet and share count, as peers.collect_peers reads them', 'SEC, EDGAR',
                              files.get('peers_latest') or 'peers-latest.json', lt['when'], None, 'Balances at the latest quarter end')
        for item in self.extras.get('sources') or []:
            rows[item['id']] = (item['id'], item['title'], item['publisher'], item['url'], item.get('document_date'),
                                item.get('retrieved'), item.get('used_for', ''))
        order = sorted(rows, key=lambda sid: (0 if re.fullmatch(r'S\d+', sid) else 1, int(sid[1:]) if re.fullmatch(r'S\d+', sid) else 0, sid))
        return [rows[sid] for sid in order if sid in self.cited or sid in ('HA', 'MC', 'EC')]


def _publisher(item):
    url = item.get('url') or ''
    for host, name in (('sec.gov', 'SEC, EDGAR'), ('yahoo', 'Yahoo Finance'), ('stern.nyu.edu', 'Damodaran Online'),
                       ('stlouisfed', 'FRED'), ('fred', 'FRED')):
        if host in url:
            return name
    return item.get('kind', '').replace('_', ' ') or 'Source'


def _latest_filed(history):
    filings = ((history or {}).get('segments') or {}).get('filings') or []
    dates = [f.get('filed') for f in filings if f.get('filed')]
    return max(dates) if dates else None


def short_name(issuer):
    """A company's everyday name from its SEC registrant name ('COSTCO WHOLESALE CORP /NEW' -> 'Costco Wholesale')."""
    text = re.sub(r'\s*/[A-Z]+/?\s*$', '', issuer or '').strip()
    text = re.sub(r'[,.]?\s+(INC|CORP|CORPORATION|CO|COMPANY|LTD|PLC|HOLDINGS|GROUP|N\.V|S\.A)\.?$', '', text,
                  flags=re.IGNORECASE).strip()
    text = re.sub(r'[,.]?\s+(INC|CORP|CORPORATION|CO|COMPANY)\.?$', '', text, flags=re.IGNORECASE).strip()
    if text.isupper():
        text = ' '.join(w if len(w) <= 3 and w not in ('THE', 'AND') else w.capitalize() for w in text.split())
    return text


# ---------------------------------------------------------------- the run
class Run(object):
    """A saved run: the plan, the engine's output and the sources, with the engine's own internals."""

    def __init__(self, folder, name=None):
        from . import valuation
        self.folder = str(folder)
        self.name = name or os.path.basename(os.path.normpath(self.folder))
        self.plan = _json(os.path.join(self.folder, 'assumptions.json'))
        self.val = _json(os.path.join(self.folder, 'valuation.json'))
        path = os.path.join(self.folder, 'sources.json')
        self.sources = _json(path) if os.path.exists(path) else {}
        identity = os.path.join(self.folder, 'run-identity.json')
        self.identity = _json(identity) if os.path.exists(identity) else {}
        if self.plan.get('unavailable'):
            raise WorkbookError('the run is marked unavailable: ' + str(self.plan.get('reason')))
        # The engine's own reading of the plan, so the workbook follows exactly what it valued.
        self.engine = valuation.evaluate(self.plan)
        self.check_saved()
        self.materialized, self.operating, self.calibration = valuation.materialize(copy.deepcopy(self.plan))
        self.actuals, self.definitions, self.market = valuation._validated(self.materialized)
        self.discounting = self.materialized.get('_discounting') or {'convention': 'constant'}
        self.timing = self.materialized.get('_timing') or {'stub_years': 0.0}
        self.glide = self.discounting.get('convention') == valuation.GLIDE
        srcs = {item.get('id'): item for item in self.sources} if isinstance(self.sources, list) else {}
        quote = (srcs.get('S1') or {}).get('data') or {}
        facts = ((srcs.get('S2') or {}).get('data') or {}).get('metadata') or {}
        self.ticker = quote.get('symbol') or facts.get('ticker') or _ticker_from_name(self.name) or 'TICKER'
        self.entity = facts.get('issuer') or quote.get('longName') or self.ticker
        self.folder_ref = self.folder
        base = self.definitions['base']
        self.explicit = len(base['growth_rates'])
        if self.explicit != valuation.GLIDE_END_YEAR or any(len(d['growth_rates']) != self.explicit
                                                            for d in self.definitions.values()):
            raise WorkbookError('the workbook is built for the house ten-year forecast; this run has %d years'
                                % self.explicit)
        self.units_statement = None

    def check_saved(self):
        """The saved valuation.json must be the engine's output for the saved plan (to 1e-9)."""
        mismatch = []

        def walk(a, b, path):
            if isinstance(a, dict) and isinstance(b, dict):
                for k in a:
                    if k in b:
                        walk(a[k], b[k], path + '/' + str(k))
            elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
                for i, (x, y) in enumerate(zip(a, b)):
                    walk(x, y, '%s[%d]' % (path, i))
            elif (isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool)
                  and not math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)):
                mismatch.append(path)
        walk(self.engine, self.val, '')
        if mismatch:
            raise WorkbookError('valuation.json is not the engine output for assumptions.json (first: %s); '
                                'revalue the run first' % mismatch[0])


def _equals_strings(docs, extra=()):
    """Strings in the input documents (and their plain-label forms) that begin with "="."""
    found = set()

    def walk(x):
        if isinstance(x, dict):
            for k, v in dict.items(x):      # the plain dict view: a scan of every string reads no field as used
                walk(k)
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)
        elif isinstance(x, str) and x.lstrip().startswith('='):
            s = x.strip()
            found.update({s, s.replace('_', ' '), s[:1] + s[1:2].upper() + s[2:].replace('_', ' ')})
    walk(docs)
    walk(list(extra))
    return frozenset(x for x in found if len(x) > 1)


def _json(path):
    with open(path, encoding='utf-8') as handle:
        return json.load(handle)


def _ticker_from_name(name):
    m = re.match(r'^\d{4}-\d{2}-\d{2}-([A-Z.]+)-', name or '')
    return m.group(1) if m else None


# ---------------------------------------------------------------- finishing: print, views, cached values
def status_format(ws, rng):
    from .xlsx import DifferentialStyle, Rule
    for word, fg, bg in (('OK', '006100', 'C6EFCE'), ('ERROR', '9C0006', 'FFC7CE'), ('DIFFERS', '7F6000', 'FFEB9C')):
        dxf = DifferentialStyle(font=Font(color=fg), fill=PatternFill(bgColor=bg, fill_type='solid'))
        ws.conditional_formatting.add(rng, Rule(type='cellIs', operator='equal', formula=['"%s"' % word], dxf=dxf))


def count_format(ws, rng):
    """A count of inputs changed: green at nil, the DIFFERS color above it (it turns with any what-if)."""
    from .xlsx import DifferentialStyle, Rule
    for op, fg, bg in (('equal', '006100', 'C6EFCE'), ('greaterThan', '7F6000', 'FFEB9C')):
        dxf = DifferentialStyle(font=Font(color=fg), fill=PatternFill(bgColor=bg, fill_type='solid'))
        ws.conditional_formatting.add(rng, Rule(type='cellIs', operator=op, formula=['0'], dxf=dxf))


# Printable height of a landscape page with 0.75-inch top and bottom margins, in points, and the
# height of a default row (Arial 10). Used to place manual breaks before section headers.
PAGE_HEIGHT_PT = 7.0 * 72
ROW_PT = 12.75
PAPER_WIDTH_PT = {'letter': 10.0 * 72, 'legal': 13.0 * 72}
PAPER_CODE = {'letter': '1', 'legal': '5'}
MIN_SCALE = 60


def width_points(ws, first='B', last='R'):
    """The print width of columns first..last in points (Excel: a width of w characters is 7w + 5 pixels)."""
    total = 0.0
    for c in range(col(first), col(last) + 1):
        w = ws.column_dimensions[L(c)].width or 8.43
        total += (7 * w + 5) * 0.75
    return total


def finish_sheet(s):
    """Print setup (rules 7.5 to 7.8, 7.6 as amended in version 1.8), views and tab color."""
    ws = s.ws
    ws.sheet_properties.tabColor = TAB[s.name]
    ws.page_setup.orientation = 'landscape'
    last_row = s.r - 1
    ws.print_area = 'B1:%s%d' % (s.last, last_row)
    ws.print_title_rows = '1:%d' % s.titles
    ws.oddHeader.left.text = xlsx.escape_header_footer(s.b.company_line)
    ws.oddHeader.right.text = '&A'
    ws.oddFooter.left.text = '&F'
    ws.oddFooter.center.text = 'Page &P of &N'
    ws.page_margins = xlsx.PageMargins(left=0.5, right=0.5, top=0.75, bottom=0.75)
    ws.print_options.gridLines = False
    wrap_long_labels(s)
    # Excel's width rule with a margin: LibreOffice lays the same widths out slightly wider, and a sheet that
    # fits one program to the point spills a column onto extra pages in the other.
    width = width_points(ws, 'B', s.last) * PRINT_MARGIN
    paper = s.paper
    scale = min(100, int(PAPER_WIDTH_PT[paper] / width * 100))
    if scale < MIN_SCALE and paper == 'letter':
        paper = 'legal'
        scale = min(100, int(PAPER_WIDTH_PT[paper] / width * 100))
    if scale < MIN_SCALE:
        raise WorkbookError('%s prints at %d%%, below the %d%% floor' % (s.name, scale, MIN_SCALE))
    if s.fixed_scale:
        scale = min(scale, s.fixed_scale)
    ws.page_setup.paperSize = PAPER_CODE[paper]
    # Fit to one page wide and as many tall as the content needs (round 12, m5): a column widened in Excel still
    # prints on one page across. The scale computed here is the floor test and LibreOffice's starting point;
    # LibreOffice keeps the manual breaks with this setting. The Cover fits one page in both directions.
    ws.sheet_properties.pageSetUpPr = xlsx.PageSetupProperties(fitToPage=True)
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1 if s.one_page_tall else 0
    ws.page_setup.scale = scale
    s.print_scale, s.print_paper = scale, paper
    if s.one_page_tall:
        s.page_breaks, s.rows_per_page = [], None
        tall = sum((s.ws.row_dimensions[r].height or ROW_PT) for r in range(1, s.r))
        fit = min(scale, int(PAGE_HEIGHT_PT / tall * 100)) if tall else scale
        if fit < MIN_SCALE:
            raise WorkbookError('%s does not fit one page above the %d%% floor (%d%%)' % (s.name, MIN_SCALE, fit))
        s.print_scale = fit
    else:
        paginate(s, scale)
    for view in ws.sheet_view.selection:
        view.activeCell = 'A1'
        view.sqref = 'A1'


PRINT_MARGIN = 1.05


def wrap_long_labels(s):
    """A label longer than column B wraps in its cell (rule 7.11: a label fits its column in print); the row
    keeps no fixed height, so Excel and LibreOffice size it to the lines."""
    ws = s.ws
    width = ws.column_dimensions['B'].width or 8.43
    from .xlsx import Alignment
    for (r, c), cell in list(ws._cells.items()):
        if c != 2 or r <= s.titles or not isinstance(cell.value, str) or cell.data_type == 'f' or r in s.no_wrap:
            continue
        # Arial 10 averages about 1.1 characters to a width unit; bold runs wider.
        cap = width * (0.95 if (cell.font is not None and cell.font.bold) else 1.05)
        if len(cell.value) > cap:
            a = cell.alignment
            cell.alignment = Alignment(horizontal=a.horizontal if a else None, vertical='top', wrap_text=True)


def paginate(s, scale):
    """Manual breaks before section headers, so no page starts inside a block (rule 7.6)."""
    rows_per_page = int(PAGE_HEIGHT_PT / (ROW_PT * scale / 100.0))
    heights = {}
    for r, dim in s.ws.row_dimensions.items():
        if dim.height:
            heights[r] = dim.height
    def h(r):
        return heights.get(r, ROW_PT)
    budget = PAGE_HEIGHT_PT / (scale / 100.0)
    title = sum(h(r) for r in range(1, s.titles + 1))
    starts = sorted(set(s.secs) | set(s.forced_breaks))
    last = s.r - 1
    page_top, used = 1, 0.0
    breaks = []
    for n, start in enumerate(starts):
        end = (starts[n + 1] - 1) if n + 1 < len(starts) else last
        size = sum(h(r) for r in range(start, end + 1))
        if start in s.forced_breaks and start > 1:
            breaks.append(start)
            page_top, used = start, title + size
            continue
        if page_top == 1:
            used = sum(h(r) for r in range(1, start))
            page_top = start
        if used + size > budget and start > s.titles + 1 and used > title:
            breaks.append(start)
            used = title + size
        else:
            used += size
    for r in sorted(set(breaks)):
        s.ws.row_breaks.append(xlsx.Break(id=r - 1))
    s.page_breaks = sorted(set(breaks))
    s.rows_per_page = rows_per_page


def apply_cached_values(builder):
    """Evaluate every formula in Python and store the result as the cell's cached value (rule 5.13)."""
    from .workbook_eval import evaluate
    values, ev = evaluate(builder.wb)
    return values, ev, set_cached_values(builder, values)


def set_cached_values(builder, values):
    """Store evaluated values as the cells' cached values; return the error values found."""
    from .workbook_eval import XLError
    errors = []
    for (sheet, row, column), value in values.items():
        cell = builder.wb[sheet]._cells[(row, column)]
        if isinstance(value, XLError):
            errors.append('%s!%s%d %s' % (sheet, L(column), row, value.code))
            cell.cached_value = value.code
        elif value is None:
            cell.cached_value = 0
        else:
            cell.cached_value = value
    return errors


def build_workbook(run_dir, history, peers, out, peers_latest=None, extras=None, built=None, keys_out=None,
                   strict=True):
    """Build, evaluate and save the workbook for the saved run in ``run_dir``; return a summary dict.

    ``history``, ``peers``, ``peers_latest`` and ``extras`` are the decoded JSON documents (or paths to them).
    ``strict`` refuses to save when a formula yields an error value or the engine-match tests fail.
    """
    from . import workbook_cases, workbook_data, workbook_model, workbook_report
    history, peers = _load(history), _load(peers)
    peers_latest, extras = _load(peers_latest), _load(extras)
    run = Run(run_dir)
    run.units_statement = units_statement(history, run)
    b = Builder(run, history, peers, peers_latest, extras, built=day(built) if built else None)
    out_dir = os.path.dirname(os.path.abspath(out))
    rel = lambda doc: os.path.relpath(doc._path, out_dir) if getattr(doc, '_path', None) else None
    b.input_files = {'history': rel(history), 'peers': rel(peers), 'peers_latest': rel(peers_latest)}
    run.folder_ref = os.path.relpath(run.folder, out_dir)
    b.cases = workbook_cases.catalog(b)
    workbook_data.build_history(b)
    workbook_model.build_inputs(b)
    workbook_data.build_peers(b)
    workbook_model.build_wacc(b)
    workbook_model.build_cases(b)
    workbook_model.build_dcf(b)
    workbook_model.build_sensitivity(b)
    workbook_report.build_summary(b)
    workbook_report.build_advantage(b)
    workbook_report.build_sources(b)
    workbook_report.build_cover(b)
    workbook_report.build_checks(b)
    from . import workbook_gaps, workbook_integrity
    try:
        workbook_gaps.guard(b)
    except ValueError as error:
        raise WorkbookError(str(error))
    from .workbook_eval import evaluate
    values, ev = evaluate(b.wb)
    # The integrity layer: move bounds from the evaluated paths, link totals, row tests, the registers and the
    # counts of formulas typed over, each evaluated as it is written.
    values = workbook_integrity.finish(b, values, ev)
    for name in SHEETS:
        finish_sheet(b.s[name])
    b.wb.active = 0
    for ws in b.wb.worksheets:
        ws.sheet_view.tabSelected = (ws.title == 'Cover')
    b.wb.calculation.fullCalcOnLoad = True
    b.wb.calculation.iterate = False
    b.wb.properties.title = '%s discounted cash flow model' % run.entity
    b.wb.properties.creator = 'IntrinsicValue'
    errors = set_cached_values(b, values)
    summary = workbook_report.summarize(b, values)
    summary['error_values'] = errors
    if strict and (errors or summary['master'] != 'OK' or summary['engine'] != 'OK' or summary['master2'] != 'OK'):
        raise WorkbookError('the workbook does not pass its own checks: master %s, second master %s, engine %s, '
                            '%d error values; failing: %s' % (summary['master'], summary['master2'], summary['engine'],
                                                               len(errors), '; '.join(summary['failing'][:8] + errors[:4])))
    os.makedirs(os.path.dirname(os.path.abspath(out)) or '.', exist_ok=True)
    b.wb.save(out)
    keys = workbook_report.keys(b)
    with open(keys_out or (str(out) + '.keys.json'), 'w', encoding='utf-8') as handle:
        json.dump(keys, handle, indent=1, sort_keys=True)
    summary['out'] = str(out)
    summary['formulas'] = sum(1 for ws in b.wb.worksheets for cell in ws._cells.values() if cell.data_type == 'f')
    summary['integrity'] = {'typed_over_covered': getattr(b, 'typed_over_cover', {}),
                            'row_tested_sheets': sorted(getattr(b, 'row_test_cols', {})),
                            'link_pairs': len(getattr(b, 'link_pairs', {})), 'register_rows': len(getattr(b, 'register', [])),
                            'settings_frozen': len(getattr(b, 'settings_rows', []))}
    # A gap stops at the analysis sheets: no cell of Inputs, WACC, DCF, Cases or Checks may say n.a.
    # The margins the price requires show n.a. by design where their solve is not exact (rule 6.3); every other n.a.
    # is a data gap and stops at the analysis sheets.
    designed = set(getattr(b, 'na_cells', set()))
    for name in SHEETS:          # text joins of the link totals carry those n.a. cells as text
        sh = b.s[name]
        designed |= {(name, sh.k[key], col(sh.k.get('errors_col', 'E'))) for key in sh.k if key.startswith(('lk_t_', 'lks_t_'))}
    designed |= {('Checks', r, c) for r in getattr(b, 'text_tests', []) for c in (5, 6)}
    reached = sorted('%s!%s%d' % (sh, L(c), r) for (sh, r, c), v in values.items()
                     if v == workbook_gaps.GAP and sh not in workbook_gaps.SHEETS and (sh, r, c) not in designed)
    summary['gaps'] = {'typed': len(b.gap_cells), 'formulas_guarded': getattr(b, 'gap_wrapped', 0),
                       'valuation_cells_showing_na': reached}
    if strict and reached:
        raise WorkbookError('a labeled gap reaches the valuation: %s' % ', '.join(reached[:8]))
    summary['print'] = {name: {'scale': b.s[name].print_scale, 'paper': b.s[name].print_paper,
                               'breaks': len(b.s[name].page_breaks)} for name in SHEETS}
    return summary


class _Doc(dict):
    pass


def _load(value):
    if value is None or isinstance(value, dict):
        return value
    with open(value, encoding='utf-8') as handle:
        doc = _Doc(json.load(handle))
    doc._path = str(value)
    return doc


def units_statement(history, run):
    end = day((run.plan.get('valuation_timing') or {}).get('anchor_date') or
              ((run.plan.get('input_dates') or {}).get('revenue') or {}).get('end_date'))
    months = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October',
              'November', 'December']
    when = '%d %s' % (end.day, months[end.month - 1]) if end else 'the fiscal year end'
    if end and (end + dt.timedelta(days=1)).day != 1:
        when = 'on or near %s' % when      # 52-53 week years end on a weekday near the month end
    return 'US dollars in millions except per-share data. Fiscal years end %s.' % when
