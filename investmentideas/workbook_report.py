"""Summary, Cover, Advantage, Sources and Checks sheets of the valuation workbook, the keys file and the build summary.

Checks follows model-style section 6 as amended in version 1.8: every test is one row (value A,
value B, difference, tolerance, status); integrity tests and tests of links and formulas feed the
master check; the engine-match tests feed the engine match; a second master is computed from the
difference and tolerance columns directly, also covers the tests that Cover and Summary show the
master check, and agrees with the first only when the status cells and the master's range are
intact (proposed rule R3).
"""
from __future__ import annotations

import os
import re

from .workbook import (HIST, F_CNT, F_DATE, F_M, F_PCT, F_PS, F_RATE, F_SH, F_TXT, F_X, F_BETA, BLACK, BLUE, GREEN,
                       MED, OK_FILL, ERR_FILL, DIF_FILL, SWITCH_FILL, SHEETS, STD_W, THIN, Sheet, WorkbookError, L, col,
                       day, mm, status_format, count_format)
from .workbook_cases import NAME, SCN, monitoring_label
from .xlsx import Border, Font, Hyperlink

# ================================================================ Summary
NOT_AVAILABLE = 'not available:'


def build_summary(b):
    s = Sheet(b, 'Summary', 'Summary', [2, 42, 9, 8, 14, 14, 14, 48], 'A6', 'H', 'H', 5)
    b.s['Summary'] = s
    D, C = b.s['DCF'], b.s['Cases']
    dk = b.dcf.k
    k = s.k
    s.r = 6
    for key, label, note in STATUS_LINES:
        s.row(key, label, None, None, note, bold=(key == 'master'))
    s.gap()
    s.sec('Value per share, scenario in use')
    r = s.one('vps', 'Value per share', '$', None, '=DCF!$E$%d' % dk['vps'], F_PS, bold=True)
    s.total_border(r, 'E', 'E', key_output=True)
    s.one('px', 'Market price', '$', None, '=DCF!$E$%d' % dk['px'], F_PS)
    s.one('ratio', 'Value per share as a share of the market price', '%', None, '=E%d/E%d' % (k['vps'], k['px']), F_PCT, italic=True)
    s.one('val_date', 'Valuation date', 'date', None, '=Inputs!$E$13', F_DATE)
    s.one('px_date', 'Market price date', 'date', None, '=Inputs!$E$%d' % b.s['Inputs'].k['px_date'], F_DATE)
    s.one('built', 'Model built', 'date', None, '=Inputs!$E$%d' % b.s['Inputs'].k['built'], F_DATE)
    s.gap()
    s.sec('Three scenarios')
    hr = s.header_row('Scenario', ['Pessimistic', 'Base', 'Optimistic'])
    b.summary_tables = []
    cells = []
    first = s.r
    for key, label, unit, fmt, note in (
            ('vps', 'Value per share', '$', F_PS, 'No odds are put on the scenarios'),
            ('ratio', 'Value per share as a share of the market price', '%', F_PCT, None),
            ('cagr', 'Revenue growth a year, model years', '%', F_PCT, None),
            ('m10', 'EBIT margin in year ten', '%', F_PCT, None),
            ('avg', 'Average EBIT margin, years 1 to 10', '%', F_PCT, None),
            ('req_x', 'Average margin the market price requires', '%', F_PCT,
             'The same points added in every year; n.a. where that solve is not exact or outside the engine\'s search (Cases)'),
            ('y10_x', 'Year-ten margin the price requires, equal steps', '%', F_PCT,
             'The rise in equal steps, held after year ten; n.a. where that solve is not exact')):
        r = s.row('s_' + key.replace('_x', ''), label, unit, None, note, bold=(key == 'vps'), italic=(key in ('ratio', 'cagr', 'm10')))
        for c, sk in zip('EFG', SCN):
            src = b.blocks['scenario_' + sk][key]
            if key.endswith('_x'):
                b.shown_margins = getattr(b, 'shown_margins', []) + [('scenario_' + sk, key)]
            s.v(c, r, '=Cases!$E$%d' % src, fmt, bold=(key == 'vps'), italic=(key in ('ratio', 'cagr', 'm10')))
            cells.append('E%d' % src)
        if key == 'vps':
            s.total_border(r, 'E', 'G', key_output=True)
    summary_check(b, s, 'Three scenarios', 'E%d:G%d' % (first, s.r - 1), cells)
    if 'best_link' in D.k or 'best' in b.s['Inputs'].k:
        s.one('best', 'Highest operating margin, fifteen fiscal years', '%', None, '=DCF!$E$%d' % D.k['best_link'] if 'best_link' in D.k else
              '=Inputs!$F$%d' % b.s['Inputs'].k['best'], F_PCT, note='Reported, for comparison')
    s.gap()
    s.page_break_before(s.r)
    s.sec('Enterprise value to equity value, scenario in use')
    s.one('spv', 'Present value of cash flows, model years', '$m', None, '=DCF!$E$%d' % dk['spv'], F_M)
    s.one('pvtv', 'Present value of terminal value', '$m', None, '=DCF!$E$%d' % dk['pvtv'], F_M)
    r = s.one('ev', 'Enterprise value', '$m', None, '=DCF!$E$%d' % dk['ev'], F_M, bold=True)
    s.total_border(r, 'E', 'E', key_output=True)
    first = s.r
    for key, label, value, src, kind in b.bridge:
        s.one('b_' + key, label, '$m', None, '=DCF!$E$%d' % D.k['br_' + key], F_M)
    last = s.r - 1
    r = s.one('eq', 'Equity value', '$m', None, '=DCF!$E$%d' % dk['eq'], F_M, bold=True)
    s.total_border(r, 'E', 'E', key_output=True)
    s.one('sh', 'Diluted shares', 'm shares', None, '=DCF!$E$%d' % dk['sh'], F_SH)
    r = s.one('vps_b', 'Value per share', '$', None, '=E%d/E%d' % (k['eq'], k['sh']), F_PS, bold=True)
    s.total_border(r, 'E', 'E', key_output=True)
    s.one('eq_calc', 'Enterprise value and the bridge items, summed', '$m', None, '=SUM(E%d:E%d)' % (k['ev'], last), F_M,
          note='Checks compares it with the equity value above')
    s.gap()
    s.sec('Key inputs, scenario in use')
    s.one('rev0', 'Base-year revenue', '$m', None, '=DCF!$F$%d' % dk['rev'], F_M)
    s.one('r0', 'Initial discount rate', '%', None, '=DCF!$E$%d' % dk['rate'], F_RATE)
    s.one('rT', 'Terminal discount rate', '%', None, '=DCF!$Q$%d' % dk['rate'], F_RATE)
    s.one('ronc', 'Return on new capital after the forecast', '%', None, '=DCF!$E$%d' % dk['roic'], F_RATE,
          note='Equal to the terminal rate under the run\'s rule')
    s.one('gT', 'Growth after the forecast', '%', None, '=DCF!$E$%d' % dk['gT'], F_RATE,
          note='Adds no value while the return equals the rate, except through R&D')
    s.gap()
    s.sec('Conventions of the engine, measured')
    for key, label in (('lost', 'Year 1 cash flow before the valuation date'), ('vps_oct', 'Value per share on the latest quarter\'s balances'),
                       ('vps11', 'Value per share, the following year\'s NOPAT capitalized'), ('vps_both', 'Value per share with both changes'),
                       ('zero_inv', 'Value per share with no net investment in the forecast years')):
        if key in D.k:
            s.one(key, label, '$m' if key == 'lost' else '$', None, D.link(key), F_M if key == 'lost' else F_PS)
    s.gap()
    s.page_break_before(s.r)
    s.sec('Alternative cases')
    s.header_row('Case', ['Value per share', 'Share of market price', 'Discount rate, year 1'], height=26)
    s.units_row(['$', '%', '%'])
    first = s.r
    cells = []
    from .workbook_model import ILLUSTRATION
    for c in b.cases['cases']:
        blk = b.blocks[c['key']]
        r = s.row('a%d' % c['number'], '%d. %s' % (c['number'], c['label']), None, None,
                  ILLUSTRATION.split(':')[0] if c.get('engine') is None and c.get('target') is None and c['kind'] != 'alias' else None)
        s.v('E', r, '=Cases!$E$%d' % blk['vps'], F_PS)
        s.v('F', r, '=Cases!$E$%d' % blk['ratio'], F_PCT)
        s.v('G', r, '=Cases!$E$%d' % blk['rate'], F_RATE)
        cells += ['E%d' % blk['vps'], 'E%d' % blk['ratio'], 'E%d' % blk['rate']]
    summary_check(b, s, 'Alternative cases', 'E%d:G%d' % (first, s.r - 1), cells)
    s.error_count(exclude=[(k['master'], k['changed'])])
    return s


# The status lines Summary and Cover show, read from the Checks sheet (rule 6.5 as amended in version 1.9).
STATUS_LINES = (
    ('master', 'Master check', 'Every integrity test on the Checks sheet'),
    ('master2', 'Second master check', 'From the differences and tolerances directly; agrees with the first'),
    ('typed', 'No formula or link typed over', 'Every formula and link the builder wrote, on every sheet, still a formula; no '
                                                 'formula on Checks edited'),
    ('settings', 'Check settings and engine figures as built', 'Any change to a tolerance, a bound or a frozen figure reads ERROR'),
    ('engine', 'Match with the engine\'s figures', 'DIFFERS while an input is changed; ERROR on Checks if it differs with none'),
    ('changed', 'Inputs changed from the saved run', 'Listed on Inputs, row by row: every input the engine match reads; a rival\'s '
                                                    'figure on Peers or a grid level is not among them'))


def summary_check(b, s, title, rng, cells):
    """A check total on the output sheet, and the same total built on Cases from the source cells (rule R2)."""
    key = 'chk_%d' % len(b.summary_tables)
    r = s.one(key, 'Check total of the table above: sum and sum of squares', None, None,
              '=SUM(%s)+SUMPRODUCT(%s,%s)' % (rng, rng, rng), '0.000000_)', note='Checks compares it with the same total on Cases')
    b.summary_tables.append({'sheet': s.name, 'title': title, 'row': r, 'cells': cells})


def finish_cases(b):
    """Check totals on Cases of every output table (Summary, Sensitivity), then the sheet's error count."""
    s = b.s['Cases']
    s.gap()
    s.sec('Check totals of the tables on Summary and Sensitivity, built here from the blocks')
    b.case_checks = []

    b.na_cells = {('Cases', blk.k[f], 5) for blk in b.blocks.values() for f in ('req_x', 'y10_x') if f in blk.k}
    b.na_cells |= {('DCF', b.dcf.k[f], 5) for f in ('req_x', 'y10_x')}
    b.na_cells |= {('Cases', r, 10) for r in getattr(b, 'proof_rows', {}).values() if s.ws._cells.get((r, 10)) is not None}
    shown = {'E%d' % b.blocks[key][field] for key, field in getattr(b, 'shown_margins', [])}
    shown |= {'J%d' % r for key, r in getattr(b, 'proof_rows', {}).items() if s.ws._cells.get((r, 10)) is not None}

    def sq(c):
        # A cell that can show n.a. is squared by SUMPRODUCT, which reads text as nil; SUM skips it as a reference.
        return ('SUMPRODUCT(%s,%s)' if c in shown else '%s*%s') % (c, c)

    def total(label, cells_):
        # Sum and sum of squares, in parts of at most 120 cells: a function takes at most 255 arguments and a
        # formula at most 8,192 characters in Excel.
        parts = [cells_[i:i + 120] for i in range(0, len(cells_), 120)]
        if len(parts) == 1:
            r_ = s.row(None, label)
            s.v('E', r_, '=SUM(%s)+%s' % (','.join(cells_), '+'.join(sq(c) for c in cells_)), '0.000000_)')
            return r_
        rows_ = []
        for j, part in enumerate(parts):
            r_ = s.row(None, '%s, part %d' % (label, j + 1), italic=True)
            s.v('E', r_, '=SUM(%s)+%s' % (','.join(part), '+'.join(sq(c) for c in part)), '0.000000_)', italic=True)
            rows_.append(r_)
        r_ = s.row(None, label)
        s.v('E', r_, '=SUM(E%d:E%d)' % (rows_[0], rows_[-1]), '0.000000_)')
        return r_
    for t in b.summary_tables:
        r = total('%s: %s' % (t['sheet'], t['title']), t['cells'])
        b.case_checks.append((t, r))
    for t in b.sens_tables:
        if t.get('grid'):
            # The levels come over from Inputs as links; each grid cell is then rebuilt from its block.
            I = b.s['Inputs']
            lv = []
            for q, key in enumerate(t['grid']['levels']):
                lv.append(s.one('gvl%d' % q, 'Value-grid level %d' % (q + 1), '%', None, I.link(key), F_PCT))
            terms = ['(E%d+(E%d-E%d)*E%d)' % (vps, lr, m10, slope) for lr in lv for vps, m10, slope in t['grid']['blocks']]
            r = s.row(None, 'Sensitivity: %s' % t['title'])
            s.v('E', r, '=' + '+'.join(terms) + '+' + '+'.join('%s*%s' % (x, x) for x in terms), '0.000000_)')
            b.case_checks.append((dict(t, sheet='Sensitivity'), r))
            continue
        srcs = []
        for src in t['sources']:
            m = re.match(r'^=Cases!\$([A-Z]+)\$(\d+)$', src)
            srcs.append('%s%s' % (m.group(1), m.group(2)))
        r = total('Sensitivity: %s' % t['title'], srcs)
        b.case_checks.append((dict(t, sheet='Sensitivity'), r))
    # Every margin the price requires that Summary or Sensitivity shows is a number only where its block's solve is
    # exact (review 2, M3).
    flag = {'req_x': 'lin_s', 'y10_x': 'lin_r'}
    pairs = sorted({(b.blocks[key][field], b.blocks[key][flag[field]]) for key, field in getattr(b, 'shown_margins', [])})
    s.one('req_open', 'Margins the price requires shown as a number without an exact solve', 'count', None,
          ('=' + '+'.join('COUNT(E%d)*(1-E%d)' % (x, f) for x, f in pairs)) if pairs else '=0', F_CNT)
    s.error_count()


# ================================================================ Advantage
def build_advantage(b):
    grid = b.extras.get('advantage')
    if grid:
        s = Sheet(b, 'Advantage', 'Competitive advantage: benefit and barrier', [2, 26, 44, 44, 30, 60, 8], 'A7', 'G', 'F', 6)
        b.s['Advantage'] = s
        for c, head in zip('BCDEFG', ['Source of advantage', 'Benefit shown', 'Barrier shown', 'Verdict', 'Evidence in the report', 'Source']):
            s.put('%s6' % c, head, bold=True, h='center' if c == 'G' else None)
        s.border(6, 2, 7, bottom=THIN)
        s.r = 7
        for row in grid['rows']:
            for c, text in zip('BCDEF', row):
                s.put('%s%d' % (c, s.r), text, wrap=True)
            s.put('G%d' % s.r, grid.get('source', 'R1'), h='center')
            b.cite(grid.get('source', 'R1'))
            s.r += 1
        s.gap()
        if grid.get('footnote'):
            s.put('B%d' % s.r, grid['footnote'], size=9)
            s.r += 1
        s.gap()
        r = s.row('errors', 'Error values on this sheet')
        s.put('C%d' % r, '=SUMPRODUCT(--ISERROR(B1:G%d))' % (r - 2), fmt=F_CNT, h='left')
        s.k['errors_col'] = 'C'
        return s
    # Without a grid from the report: the measures on this workbook that an advantage would show in.
    s = Sheet(b, 'Advantage', 'Competitive advantage: the measures that would show it', [2, 50, 9, 8, 16, 16, 60], 'A7', 'G', 'G', 6)
    b.s['Advantage'] = s
    P = b.s['Peers']
    pk = P.k
    med = b.peer_median_col
    for c, head in zip('BEFG', ['Measure', b.extras.get('subject_short') or b.ticker, 'Rivals\' median', 'What a lasting advantage would show']):
        s.put('%s6' % c, head, bold=True, h='right' if c in 'EF' else None)
    s.border(6, 2, 7, bottom=THIN)
    s.r = 7
    s.sec('Returns, margins and capital, against the rivals on Peers')
    for key, label, fmt, text in (('roic_avg', 'Return on invested capital, five-year average', F_PCT, 'Returns above the rivals\' and above the cost of capital'),
                                  ('opm', 'Operating margin, latest fiscal year', F_PCT, 'A margin above the rivals\' that lasts'),
                                  ('turn', 'Sales per $1 of invested capital', '0.00"x"_)', 'More sales from each dollar of capital'),
                                  ('mk_ei', 'Enterprise value over invested capital', F_X, 'The market\'s view of the returns ahead')):
        r = s.row(None, label, '%' if fmt == F_PCT else 'x')
        s.v('E', r, '=Peers!$E$%d' % pk[key], fmt)
        s.v('F', r, '=Peers!$%s$%d' % (med, pk[key]), fmt)
        s.put('G%d' % r, text, wrap=True)
    s.gap()
    extra = b.extras.get('advantage_rows') or []
    if extra:
        # Rows a report adds (extras advantage_rows): each a question with its benefit, barrier, verdict and evidence.
        s.sec('Questions the report asks, with its evidence')
        for row in extra:
            r = s.row(None, row['question'])
            s.put('G%d' % r, '%s Barrier: %s Verdict: %s%s' % (row['benefit'], row['barrier'], row['verdict'],
                                                              (' Evidence: ' + row['evidence']) if row.get('evidence') else ''),
                  wrap=True)
            s.put('D%d' % r, row.get('source', 'R1'), h='center')
            b.cite(row.get('source', 'R1'))
        s.gap()
    s.put('B%d' % s.r, 'The run carries no assessment of competitive advantage in text; the report holds it. '
                       'These are the figures a reader would test it against.', size=9)
    s.r += 2
    r = s.row('errors', 'Error values on this sheet', 'count')
    s.v('E', r, '=SUMPRODUCT(--ISERROR(B1:G%d))' % (r - 2), F_CNT)
    s.k['errors_col'] = 'E'
    return s


# ================================================================ Sources
def build_sources(b):
    s = Sheet(b, 'Sources', 'Sources', [2, 8, 60, 20, 80, 14, 14, 48], 'A7', 'H', 'H', 6)
    b.s['Sources'] = s
    for c, head in zip('BCDEFGH', ['ID', 'Title', 'Publisher', 'URL or file', 'Document date', 'Retrieved', 'Used for']):
        s.put('%s6' % c, head, bold=True, h='right' if c in 'FG' else 'left')
    s.border(6, 2, 8, bottom=THIN)
    s.r = 7
    rows = b.source_rows()
    b.source_ids = {}
    for sid, title, pub, url, doc, ret, used in rows:
        r = s.r
        s.put('B%d' % r, sid)
        s.put('C%d' % r, title, wrap=len(title) > 70)
        s.put('D%d' % r, pub)
        s.put('E%d' % r, url, wrap=len(url) > 90)
        if doc:
            s.put('F%d' % r, day(doc), fmt=F_DATE)
        if ret:
            s.put('G%d' % r, day(ret), fmt=F_DATE)
        s.put('H%d' % r, used, note=True, wrap=True)
        b.source_ids[sid] = r
        s.r += 1
    missing = sorted(x for x in b.cited if x not in b.source_ids)
    if missing:
        raise WorkbookError('source IDs cited but not listed on Sources: %s' % ', '.join(missing))
    s.gap()
    for line in ['File locations are relative to the folder that holds this workbook.',
                 'Engine conventions (EC) are constants of valuation.py; model conventions (MC) are settings of this workbook\'s builder.']:
        s.put('B%d' % s.r, line, size=9)
        s.r += 1
    s.gap()
    r = s.row('errors', 'Errors')
    s.put('C%d' % r, 'Error values on this sheet')
    s.put('F%d' % r, '=SUMPRODUCT(--ISERROR(B1:H%d))' % (r - 2), fmt=F_CNT)
    s.k['errors_col'] = 'F'
    return s


# ================================================================ Cover
def build_cover(b):
    s = Sheet(b, 'Cover', 'Discounted cash flow model', [2, 40, 16, 80], 'A6', 'D', 'D', 5, row4=('C', 'D'))
    b.s['Cover'] = s
    s.one_page_tall = True
    s.r = 6
    b.cover_rows = {}
    for key, label, note in STATUS_LINES:
        s.put('B%d' % s.r, label, bold=(key == 'master'))
        if key not in ('typed', 'settings'):
            s.put('D%d' % s.r, note, size=9, note=True)
        b.cover_rows[key] = s.r
        s.r += 1
    s.gap()
    run = b.run
    for label, value, fmt in (('Model', 'Ten-year discounted cash flow, unlevered', None), ('Company and ticker', b.company_line, None),
                              ('Valuation date', '=Summary!$E$%d' % b.s['Summary'].k['val_date'], F_DATE),
                              ('Market price date', '=Summary!$E$%d' % b.s['Summary'].k['px_date'], F_DATE),
                              ('Engine', 'IntrinsicValue %s, saved run %s' % (run.val.get('model', ''), run.name), None),
                              ('Model built', '=Summary!$E$%d' % b.s['Summary'].k['built'], F_DATE),
                              ('Built by', 'investmentideas/workbook.py, from the saved run and two data pulls', None),
                              ('Units', b.units, None)):
        s.put('B%d' % s.r, label)
        s.put('C%d' % s.r, value, fmt=fmt, h='left')
        s.r += 1
    s.gap()
    s.put('B%d' % s.r, 'Valuation research only. This file contains no rating, price target or recommendation.')
    s.no_wrap.add(s.r)
    s.r += 2
    s.sec('How to use this file')
    # One line each, left to run across the empty columns beside it, so the Cover prints on one page.
    for line in ['Change blue cells only: black cells are formulas, green cells are links from another sheet.',
                 'Choose the scenario on Inputs, cell E10; DCF and Summary follow it. Save the file on Base.',
                 'A changed input makes the engine match read DIFFERS and is listed on Inputs; the master checks stay OK.',
                 'A formula, a link, a check setting or an engine figure typed over reads ERROR above.']:
        s.put('B%d' % s.r, line)
        s.no_wrap.add(s.r)
        s.r += 1
    s.gap()
    s.sec('Color legend')
    for label, text, font, fill, bd in (
            ('Typed input', 'Input', Font(name='Arial', size=10, color=BLUE), None, None),
            ('Formula on the same sheet', 'Formula', Font(name='Arial', size=10, color=BLACK), None, None),
            ('Link from another sheet', 'Link', Font(name='Arial', size=10, color=GREEN), None, None),
            ('Check that passes', 'OK', Font(name='Arial', size=10, color='006100'), OK_FILL, None),
            ('Check that fails', 'ERROR', Font(name='Arial', size=10, color='9C0006'), ERR_FILL, None),
            ('Engine figure no longer matched', 'DIFFERS', Font(name='Arial', size=10, color='7F6000'), DIF_FILL, None),
            ('Scenario switch', 'Base', Font(name='Arial', size=10, color=BLUE), SWITCH_FILL, Border(top=MED, bottom=MED, left=MED, right=MED))):
        s.put('B%d' % s.r, label)
        cell = s.put('C%d' % s.r, text, h='left')
        cell.font = font
        if fill:
            cell.fill = fill
        if bd:
            cell.border = bd
        s.r += 1
    s.gap()
    s.sec('Sheets')
    index = [('Summary', 'Value per share, the three scenarios, the bridge, the engine\'s conventions measured, every case.'),
             ('Inputs', 'Every typed assumption, the switch, the case tables, the check settings, the engine\'s figures, the registers.'),
             ('WACC', 'Cost of capital: the run\'s rates and the rates of each alternative case.'),
             ('DCF', 'The valuation for the scenario in use.'),
             ('Cases', '%d full recalculations, the month-by-month rate scan, the stylized index, the solved returns.' % len(b.blocks)),
             ('Sensitivity', 'Value and the margin the market price requires, by method, by rates and by path.'),
             (HIST, 'Fifteen years of reported figures, segments, balances, share counts and monthly rates.'),
             ('Peers', 'The company and its rivals on one basis.'),
             ('Advantage', 'Competitive advantage: the evidence for each source.'),
             ('Sources', 'Where every typed figure comes from, with retrieval dates.'),
             ('Checks', 'Every test, the two master checks and the match with the engine.')]
    for name, text in index:
        cell = s.put('B%d' % s.r, name, underline='single')
        cell.hyperlink = Hyperlink(ref=cell.coordinate, location="'%s'!A1" % name, display=name)
        s.put('C%d' % s.r, text)
        s.r += 1
    s.gap()
    r = s.r
    s.put('B%d' % r, 'Error values on this sheet')
    first, last = min(b.cover_rows.values()), max(b.cover_rows.values())
    s.put('C%d' % r, '=SUMPRODUCT(--ISERROR(B1:D%d))+SUMPRODUCT(--ISERROR(B%d:D%d))' % (first - 1, last + 1, r - 2), fmt=F_CNT, h='left')
    s.k['errors'] = r
    s.k['errors_col'] = 'C'
    s.r += 1
    return s


# ================================================================ Checks
def build_checks(b):
    from . import workbook_model as wm
    from . import workbook_integrity as wi
    finish_cases(b)
    wi.reserve(b)
    s = Sheet(b, 'Checks', 'Checks', [2, 62, 9, 8, 15, 15, 15, 12, 10, 50], 'A7', 'J', 'J', 6)
    b.s['Checks'] = s
    for c, head in zip('BCEFGHIJ', ['Test', 'Unit', 'Value A', 'Value B', 'Difference', 'Tolerance', 'Status', 'Notes']):
        s.put('%s6' % c, head, bold=True, h='left' if c in 'BJ' else ('center' if c in 'CI' else 'right'))
    s.border(6, 2, 10, bottom=THIN)
    s.r = 7
    I, Dc, Cs, W, H, P, SE, SU = (b.s[x] for x in ('Inputs', 'DCF', 'Cases', 'WACC', HIST, 'Peers', 'Sensitivity', 'Summary'))
    TOLF = {'tol_ps': F_PS, 'tol_m': F_M, 'tol_r': '0.0000%_)', 'tol_c': F_CNT, 'tol_n': F_SH, 'tol_rel': '0.0000%_)',
            'tol_round': F_M, 'tol_hist': F_RATE}
    # The engine match has tolerances of its own (round 12, M3).
    ENGINE_TOL = {'tol_ps': 'tol_e_ps', 'tol_m': 'tol_e_m', 'tol_r': 'tol_e_r', 'tol_n': 'tol_e_n', 'tol_c': 'tol_e_c',
                  'tol_rel': 'tol_e_rel'}
    b.check_rows = []
    b.tol_use = {}
    b.text_tests = []
    eng = []

    # What each test is evidence of (review 2, M2): 'input' compares typed figures or tests one against a bound,
    # 'engine' a figure against the engine's, 'build' two builds of a derived figure, 'proof' a solved input, 'link'
    # guards links and formulas, 'meta' tests the checks themselves. The graph test in test_workbook reads it.
    b.test_kind = {}
    kind_now = ['input']

    def test(label, unit, a, bb, tol, fmt, note=None, word='ERROR', key=None, kind=None):
        r = s.row(key, label, unit, None, note)
        b.test_kind[r] = kind or ('engine' if word == 'DIFFERS' and kind_now[0] != 'proof' else kind_now[0])
        s.v('E', r, a, fmt)
        s.v('F', r, bb, fmt)
        s.v('G', r, '=E%d-F%d' % (r, r), fmt)
        if tol == 'zero':
            # A test of the check settings cannot take its tolerance from a setting it tests.
            s.v('H', r, '=0', F_CNT)
        else:
            if word == 'DIFFERS':
                tol = ENGINE_TOL.get(tol, tol)
            s.v('H', r, I.link(tol), TOLF.get(tol) or TOLF[tol.replace('_e_', '_')])
            b.tol_use[tol] = b.tol_use.get(tol, 0) + 1
        s.put('I%d' % r, '=IF(ABS(G%d)<=H%d,"OK","%s")' % (r, r, word), h='center')
        (eng if word == 'DIFFERS' else b.check_rows).append(r)
        return r

    def text_test(label, a, bb, note=None):
        # Two joined strings that must agree exactly: the difference is 1 where they do not.
        r = s.row(None, label, None, None, note)
        b.test_kind[r] = 'link'
        s.put('E%d' % r, a, h='right')
        s.put('F%d' % r, bb, h='right')
        s.put('G%d' % r, '=IF(E%d=F%d,0,1)' % (r, r), fmt=F_CNT)
        s.v('H', r, I.link('tol_c'), F_CNT)
        s.put('I%d' % r, '=IF(ABS(G%d)<=H%d,"OK","ERROR")' % (r, r), h='center')
        b.check_rows.append(r)
        b.text_tests.append(r)
        return r
    def na_test(label, reason, note=None):
        # A check on a line the filing does not report: the status says so and the master takes it as not failing.
        # Both figures are nil, so it can neither compute on an empty line nor pass a figure.
        r = test(label, 'count', '=0', '=0', 'tol_c', F_CNT, note)
        text = '%s %s' % (NOT_AVAILABLE, reason)
        s.put('I%d' % r, '="%s"' % text, h='center')
        b.na_checks = getattr(b, 'na_checks', []) + [r]
        b.na_texts = getattr(b, 'na_texts', []) + [text]
        return r
    blk = b.blocks
    dk = b.dcf.k
    s.sec('Model integrity: these feed the master check')
    test('DCF equals the same scenario recalculated on Cases', '$', '=DCF!$E$%d' % dk['vps'], Cs.link('vps_use'), 'tol_ps', F_PS,
         'Two separate builds of the same valuation', kind='build')
    test('Cash is not negative and no claim is positive', 'count', I.link('sign_ok'), I.link('pass'), 'tol_c', F_CNT, 'Catches a debt typed with the wrong sign')
    if 'o_sign_ok' in I.k:
        test('The same for the latest quarter\'s balances', 'count', I.link('o_sign_ok'), I.link('pass'), 'tol_c', F_CNT)
        test('The latest quarter\'s share count is close to the base year\'s shares outstanding', 'count', I.link('o_sh_ok'),
             I.link('pass'), 'tol_c', F_CNT, 'Two typed counts; catches either typed in the wrong unit')
    test('Dilutive shares lie between nil and their bound share of shares outstanding', 'count', I.link('dil_ok'), I.link('pass'),
         'tol_c', F_CNT, 'Catches the diluted or basic average typed in the wrong unit')
    test('Basic weighted-average shares are close to shares outstanding', 'count', I.link('bas_ok'), I.link('pass'), 'tol_c', F_CNT,
         'Two typed counts from different statements')
    if 'dil_rep_ok' in I.k:
        test('The run\'s diluted average is close to the income statement\'s', 'count', I.link('dil_rep_ok'), I.link('pass'),
             'tol_c', F_CNT, 'Two readings of the same filing')
    if 'q_out' in I.k:
        test('Base-year balances lie within their bounds of the latest quarter\'s, by kind', 'count', I.link('q_out'), I.link('none'),
             'tol_c', F_CNT, 'Each kind against its own ratio today; catches a large line typed ten times over or a tenth')
    if 'q_tie' in I.k:
        test('Base-year balances equal the peer pull\'s reading of the same balance sheet', 'count', I.link('q_tie'), I.link('none'),
             'tol_c', F_CNT, 'The latest quarter is the base-year end: two collectors, the same facts')
    test('Dollar amounts and share counts the valuation reads within their bound of the saved run', 'count', I.link('units_out'),
         I.link('none'), 'tol_c', F_CNT, 'Every one in the register of inputs; catches a slipped decimal or a figure in the wrong unit')
    test('Typed figures of the case tables inside their bounds', 'count', I.link('case_out'), I.link('none'), 'tol_c', F_CNT,
         'Catches a fixed return typed as a whole number, or a case figure with a slipped decimal')
    test('Other typed figures inside their bounds', 'count', I.link('par_out'), I.link('none'), 'tol_c', F_CNT,
         'Scenario growth and returns, rate columns, R&D shares, margin paths, ramp years')
    test('Figures of the engine\'s own cases within their bound of the values when built', 'count', I.link('case_fac'),
         I.link('none'), 'tol_c', F_CNT, 'A case\'s rate move, return, tax or ratio typed with a slipped decimal')
    test('Margins the price requires show a number only where the solve is exact', 'count', Cs.link('req_open'), I.link('none'),
         'tol_c', F_CNT, 'Every margin on Summary and Sensitivity; each scenario\'s is also proved by a full recalculation')
    test('Weights of debt and equity each lie between 0 and 1', 'count', W.link('w_ok'), I.link('pass'), 'tol_c', F_CNT)
    test('The terminal rate is reached after the years held', 'count', I.link('glide_ok'), I.link('pass'), 'tol_c', F_CNT)
    test('Terminal rate above growth and growth below the return, every case', 'count', Cs.link('pass_g'), Cs.link('blocks'), 'tol_c', F_CNT,
         'Cases passing against cases tested; cases on a solved input are tested with the engine match')
    test('Terminal rate above growth on DCF', 'count', '=DCF!$E$%d' % dk['ok_g'], I.link('pass'), 'tol_c', F_CNT)
    test('Equity value above zero in every case', 'count', Cs.link('pass_eq'), Cs.link('blocks'), 'tol_c', F_CNT)
    test('No bridge item larger than the bound share of enterprise value', 'count', Dc.link('br_big'), I.link('none'), 'tol_c', F_CNT,
         'Catches a balance typed in thousands')
    if 'o_big' in I.k:
        test('No latest-quarter item larger than the bound share of market value', 'count', I.link('o_big'), I.link('none'),
             'tol_c', F_CNT)
    test('Year 1 period length is above 0 and at most 1', 'count', I.link('stub_ok'), I.link('pass'), 'tol_c', F_CNT,
         'A valuation date outside the year after the base-year end fails it')
    test('Price date on or before the valuation date and close to it', 'count', I.link('date_ok'), I.link('pass'), 'tol_c', F_CNT)
    for key, label, note in (('g_out', 'Growth figures inside their bounds', 'Catches a growth rate typed as a whole number or with a slipped decimal'),
                             ('g_steps', 'Growth moving no more than the bound in a year', None),
                             ('m_steps', 'Margins and expense ratios moving no more than the bound in a year', 'Every segment margin, the fee lines included'),
                             ('ratio_out', 'Margins and expense ratios between 0 and 1', None),
                             ('s_out', 'Sales-to-capital inside its bounds and moving within the step', 'Catches a slipped decimal'),
                             ('tax_out', 'Tax rates within the bound of the marginal rate', None),
                             ('beta_out', 'Betas inside their bounds', 'Catches a beta typed with a slipped decimal'),
                             ('w_out', 'Industry weights between 0 and 1 and summing to 1', None),
                             ('rate_out', 'Rates, premiums, debt costs and tax inside their bounds', None),
                             ('ec_ok', 'Engine conventions inside their bounds', None),
                             ('rule_gaps', 'Every rule that needs a figure has one', 'A stated growth or a fixed return left blank'),
                             ('settings_out', 'Check settings inside their own bounds', 'A tolerance widened past its bound turns this')):
        if key in I.k:
            flag = key == 'ec_ok'
            test(label, 'count', I.link(key), I.link('pass' if flag else 'none'), 'zero' if key == 'settings_out' else 'tol_c', F_CNT,
                 'Tolerance fixed at nil, not a setting' if key == 'settings_out' else note)
    for c in b.cases['cases']:
        if c.get('target') is not None and c['kind'] != 'alias' and c.get('proof_of'):
            # A margin solved by formula on Cases: exact for any inputs, so it is model integrity.
            r = b.proof_rows[c['key']]
            test('Proof, case %d: the solved margin gives the figure it was solved for, where the solve is exact' % c['number'],
                 '$', '=Cases!$I$%d' % r, I.link('none'), 'tol_ps', F_PS,
                 'Counted where the source block flags its solve exact (Cases, column H)', kind='proof')

    def solved_proofs():
        # Inputs the engine solved by search, typed on Inputs: they reproduce their figures only at the inputs as
        # saved, so after a deliberate change they read DIFFERS with the engine match, not ERROR.
        word = 'DIFFERS'
        kind_now[0] = 'proof'
        for c in b.cases['cases']:
            if c.get('target') is not None and c['kind'] != 'alias' and not c.get('proof_of'):
                r = b.proof_rows[c['key']]
                test('Proof, case %d: value at the solved input gives the figure it was solved for' % c['number'], '$',
                     '=Cases!$E$%d' % r, '=Cases!$F$%d' % r, 'tol_ps', F_PS, c.get('note'), word=word)
        for which in ('implied', 'required'):
            if 'weighted_' + which in b.proof_rows:
                r = b.proof_rows['weighted_' + which]
                test('Proof: the weighted %s rate gives the figure it was solved for' % ('price' if which == 'implied' else 'house'),
                     '$', '=Cases!$E$%d' % r, '=Cases!$F$%d' % r, 'tol_ps', F_PS, word=word)
                test('The scenarios left out of that proof carry no weight', '%', Cs.link('omit_' + which), I.link('none'),
                     'tol_r', F_PCT, word=word)
        for key, r in getattr(b, 'irr_rows', {}).items():
            test('Proof: %s gives a present value of nil' % I.ws['B%d' % b.engine_rows[key]].value.lower(), '%',
                 '=Cases!$E$%d' % r, I.link('none'), 'tol_rel', '0.0000%_)', word=word)
        if 'blocks_s' in Cs.k:
            test('Cases on a solved input: terminal rate above growth', 'count', Cs.link('pass_g_s'), Cs.link('blocks_s'), 'tol_c',
                 F_CNT, word=word)
            test('Cases on a solved input: equity value above zero', 'count', Cs.link('pass_eq_s'), Cs.link('blocks_s'), 'tol_c',
                 F_CNT, word=word)
        if 'scan_low' in Cs.k:
            if 'rate_history_lowest' in blk:
                test('Lowest-value month: its full block equals the lowest of the month scan', '$',
                     '=Cases!$E$%d' % blk['rate_history_lowest']['vps'], Cs.link('scan_low'), 'tol_ps', F_PS,
                     'Tests the month the engine chose', word=word)
            if 'rate_history_highest' in blk:
                test('Highest-value month: its full block equals the highest of the month scan', '$',
                     '=Cases!$E$%d' % blk['rate_history_highest']['vps'], Cs.link('scan_high'), 'tol_ps', F_PS, word=word)
    s.gap()
    s.sec('Typed figures on History, Peers and Inputs: these feed the master check')
    if b.history_lines_reconcile:
        test('Gross profit less operating expenses equals operating income', '$m', H.link('gap_sum', 'S'), I.link('none'), 'tol_m', F_M, 'All fifteen years')
    if 'seg_rgap_sum' in H.k:
        test('Segments add to reported revenue', '$m', H.link('seg_rgap_sum', 'S'), I.link('none'), 'tol_m', F_M,
             'Every year whose segment note reconciles')
    if getattr(b, 'segment_oi_ties', False):
        test('Segments tie to reported operating income', '$m', H.link('seg_gap_sum', 'S'), I.link('none'), 'tol_m', F_M, 'Every year whose segment note reconciles')
    if 'eps_gap_max' in H.k:
        label = ('Earnings per share equal the earnings numerator over diluted shares' if 'eps_numerator' in H.k else
                 'Earnings per share equal net income over diluted shares')
        test(label, '$', H.link('eps_gap_max', 'S'), I.link('none'), 'tol_ps', F_PS,
             'Largest gap of fifteen years, within a cent of rounding')
    test('Each year end falls a year after the one before', 'count', H.link('fy_seq_n', 'S'), H.link('fy_seq_of', 'S'), 'tol_c', F_CNT,
         'Years passing against years tested')
    test('Signs on %s follow the convention' % HIST, 'count', H.link('sign_n', 'S'), H.link('sign_of', 'S'), 'tol_c', F_CNT,
         'Rows passing against rows tested: catches a cost or claim typed positive')
    if 'm_out' in H.k:
        test('Monthly rates inside their bounds and moving within the step', 'count', H.link('m_out', 'S'), I.link('none'), 'tol_c', F_CNT)
    if 'sb_sum' in I.k:
        test('Component bases of the run sum to reported revenue', '$m', I.link('sb_sum', 'F'), I.link('base_rev', 'F'), 'tol_m', F_M)
    for q, hkey in (b.extras.get('component_base_tests') or {}).items():
        test('Run\'s component base against History: %s' % I.ws['B%d' % I.k['sb%s' % q]].value.split(': ')[-1], '$m', I.link('sb%s' % q, 'F'),
             H.link(hkey, 'S'), 'tol_round', F_M)
    if 'peak_run' in I.k:
        if 'peak_calc' in I.k:
            test('Peak margin the run uses against History', '%', I.link('peak_run'), I.link('peak_calc'),
                 'tol_hist', F_RATE, 'Two readings of the same filings' if not getattr(b, 'oi_none', False) else
                 'The run\'s peak against the segment operating earnings on History; the filing has no consolidated line')
        else:
            na_test('Peak margin the run uses against History', 'the filing reports no consolidated operating income and '
                    'History holds no operating profit to rebuild the margin from')
    if 'med_run' in I.k:
        if 'hist_med' in I.k:
            test('Median return the run uses against History', '%', I.link('med_run'), I.link('hist_med', 'F'), 'tol_hist', F_RATE)
        else:
            na_test('Median return the run uses against History', 'the filing reports no operating income and History has no '
                    'pretax income and interest expense to stand in for it')
    test('Signs on Peers follow the convention', 'count', P.link('mk_ok'), P.link('mk_of'), 'tol_c', F_CNT)
    test('Price over earnings on Peers inside the bounds', 'count', P.link('pe_out'), I.link('none'), 'tol_c', F_CNT, 'Catches a price typed in the wrong unit')
    test('Capex over revenue on Peers moving within the bound', 'count', P.link('cx_steps'), I.link('none'), 'tol_c', F_CNT, 'Catches a slipped decimal')
    test('Operating margin on Peers moving within the bound', 'count', P.link('mg_steps'), I.link('none'), 'tol_c', F_CNT)
    test('Revenue on Peers moving within the bounds', 'count', P.link('rg_steps'), I.link('none'), 'tol_c', F_CNT,
         'Catches a total typed in the wrong unit')
    for t in b.extras.get('history_tests') or []:
        test(t['label'], t.get('unit', 'count'), H.link(t['a'], t.get('a_col', 'S')),
             H.link(t['b'], t.get('b_col', 'S')) if t.get('b') else I.link(t.get('b_input', 'none')), t.get('tol', 'tol_c'),
             {'count': F_CNT, '$m': F_M, '%': F_RATE}.get(t.get('unit', 'count'), F_CNT), t.get('note'))
    s.gap()
    kind_now[0] = 'link'
    s.sec('Links and formulas: these feed the master check')
    test('Equity value less enterprise value equals the bridge items on Inputs', '$m', Dc.link('bridge_calc'), I.link('bridge_net'), 'tol_m', F_M,
         'The same items by two sets of links; trips when a link is typed over')
    test('Discount rate in year 1 equals the initial rate', '%', Dc.link('rate1'), '=DCF!$E$%d' % dk['rate'], 'tol_r', F_RATE)
    test('Discount rate stays at the initial rate through the early years', '%', Dc.link('rateh'), '=DCF!$E$%d' % dk['rate'], 'tol_r', F_RATE)
    test('Discount rate in year ten equals the terminal rate', '%', Dc.link('rate10'), '=DCF!$Q$%d' % dk['rate'], 'tol_r', F_RATE)
    if 'rev10_use' in I.k:
        test('Year-ten revenue on DCF equals the component build', '$m', '=DCF!$P$%d' % dk['rev'], I.link('rev10_use', 'P'), 'tol_m', F_M,
             'Scenario in use; catches a number typed over a revenue row')
    if 'br_gross' in I.k and 'br_gross_d' in I.k:
        test('Margin bridge: the lines sum to the rise computed directly', '$m', I.link('br_gross'), I.link('br_gross_d'), 'tol_m', F_M)
    if 'f_gap' in SE.k and 'br_net' in I.k:
        test('Margin bridge equals the profit the base case needs', '$m', I.link('br_net'), SE.link('f_gap'), 'tol_m', F_M)
    test('Summary: the bridge sums to the equity value', '$m', SU.link('eq_calc'), SU.link('eq'), 'tol_m', F_M)
    test('Summary: equity value over shares equals the value per share', '$', SU.link('vps_b'), SU.link('vps'), 'tol_ps', F_PS)
    test('Period lengths on DCF equal those on Inputs', 'years', Dc.link('per_sum'), I.link('per_sum'), 'tol_r', '0.000000_)',
         'A period typed over on DCF leaves the two apart')
    test('Initial rates on WACC equal their weights times their costs', '%', W.link('wacc_sum'), W.link('wacc_chk_sum'), 'tol_r',
         '0.000000%_)')
    test('Every block\'s value per share equals its equity value over its shares', '$', Cs.link('vps_sum'), Cs.link('vps_alt'),
         'tol_ps', F_PS, 'Summed over the blocks; a value typed over its formula trips it')
    for t, r in b.case_checks:
        sheet = b.s[t['sheet']]
        test('%s table "%s" matches the blocks it reads' % (t['sheet'], t['title']), None, '=%s!$E$%d' % (t['sheet'], t['row']),
             '=Cases!$E$%d' % r, 'tol_r', '0.000000_)', 'Check totals built on each side; trips on a wrong link or a typed-over figure')
    # The integrity layer (round 12, M1 and M2): on every sheet, every formula and link still a formula, every
    # formula equal to its recomputation, every link equal to the cell it reads.
    b.typed_tests = {}
    for name in SHEETS:
        if name == 'Checks':
            continue
        sh = b.s[name]
        vc = sh.k.get('errors_col', 'E')
        b.typed_tests[name] = test('No formula or link typed over on %s' % name, 'count', '=%s!$%s$%d' % (name, vc, sh.k['typed_over']),
                                   I.link('none'), 'tol_c', F_CNT, 'ISFORMULA over every formula and link the builder wrote')
    for name in SHEETS:
        sh = b.s[name]
        if 'recalc_off' in sh.k:
            test('Every formula on %s equals its recomputation' % name, 'count',
                 '=%s!$%s$%d' % (name, sh.k.get('errors_col', 'E'), sh.k['recalc_off']), I.link('none'), 'tol_c', F_CNT,
                 'Each row\'s test beside the sheet; catches a formula edited or pasted over, in any block')
            test('Every integrity formula on %s equals its recomputation' % name, 'count',
                 '=%s!$%s$%d' % (name, sh.k.get('errors_col', 'E'), sh.k['recalc_int']), I.link('none'), 'tol_c', F_CNT,
                 'The link totals, registers and counts of the sheet\'s own integrity section')
    # Exact: the same cells summed in the same order on each side, so no tolerance a reader could widen (review 2, M4).
    for (dest, src) in sorted(b.link_pairs):
        D_, S_ = b.s[dest], b.s[src]
        test('Links from %s on %s equal the cells they read: numbers' % (src, dest), None,
             '=%s!$%s$%d' % (dest, D_.k.get('errors_col', 'E'), D_.k['lk_n_' + src]),
             '=%s!$%s$%d' % (src, S_.k.get('errors_col', 'E'), S_.k['lks_n_' + dest]), 'zero', '0.000000_)',
             'Plain sums in the same order on each sheet: exact unless a link is typed over or pointed elsewhere')
    # Checks' own links, by the sheet they read; the sums are written once every row of Checks is placed.
    b.checks_link_tests, b.checks_link_skip = {}, set()
    for name in SHEETS:
        if name == 'Checks':
            continue
        sh = b.s[name]
        r = test('Links on Checks from %s equal the cells they read: numbers' % name, None, '=0',
                 '=%s!$%s$%d' % (name, sh.k.get('errors_col', 'E'), sh.k['lks_n_Checks']), 'zero', '0.000000_)',
                 'Every value, bound and tolerance Checks links, summed here and on %s in the same order' % name if name == 'Inputs' else None)
        b.checks_link_tests[name] = [r, None]
        b.checks_link_skip.add((r, 6))
    for (dest, src) in sorted(b.link_pairs):
        D_, S_ = b.s[dest], b.s[src]
        n = len([key for key in D_.k if key.startswith('lk_t_%s_' % src)])
        for j in range(n):
            text_test('Links from %s on %s equal the cells they read: text%s' % (src, dest, (', part %d' % (j + 1)) if n > 1 else ''),
                      '=%s!$%s$%d' % (dest, D_.k.get('errors_col', 'E'), D_.k['lk_t_%s_%d' % (src, j)]),
                      '=%s!$%s$%d' % (src, S_.k.get('errors_col', 'E'), S_.k['lks_t_%s_%d' % (dest, j)]),
                      'The path, rule and case names a MATCH reads, joined in the same order on each sheet' if j == 0 else None)
    for name in SHEETS:
        if name == 'Checks':
            continue
        sh = b.s[name]
        r = text_test('Links on Checks from %s equal the cells they read: text' % name, '=""',
                      '=%s!$%s$%d' % (name, sh.k.get('errors_col', 'E'), sh.k['lks_t_Checks_0']))
        b.checks_link_tests[name][1] = r
        b.checks_link_skip.add((r, 6))
    s.gap()
    kind_now[0] = 'meta'
    s.sec('Error values: these feed the master check')
    for name in SHEETS:
        if name == 'Checks':
            continue
        sh = b.s[name]
        test('No error values on %s' % name, 'count', '=%s!$%s$%d' % (name, sh.k.get('errors_col', 'E'), sh.k['errors']), I.link('none'), 'tol_c', F_CNT)
    self_row = s.row(None, 'No error values on Checks', 'count')
    b.check_rows.append(self_row)
    b.test_kind[self_row] = 'meta'
    s.gap()
    s.sec('Check settings and the checks themselves')
    after = len(b.check_rows)
    r_count = test('Status cells above against the number of tests the builder wrote', 'count', '=COUNTA(I%d:I%d)' % (b.check_rows[0], self_row),
                   '=0', 'tol_c', F_CNT, 'Catches a status cell deleted or a row cut from the tests')
    tol_sum = s.row(None, 'Tolerances on the integrity tests, summed', None)
    s.v('E', tol_sum, '=SUM(H%d:H%d)' % (b.check_rows[0], r_count), '0.000000_)')
    s.v('G', tol_sum, '=E%d-F%d' % (tol_sum, tol_sum), '0.000000_)')
    s.v('H', tol_sum, I.link('tol_r'), '0.0000%_)')
    s.put('I%d' % tol_sum, '=IF(ABS(G%d)<=H%d,"OK","ERROR")' % (tol_sum, tol_sum), h='center')
    s.note(tol_sum, 'Against the total stated when the file was built; catches a tolerance typed over')
    b.check_rows.append(tol_sum)
    b.test_kind[tol_sum] = 'meta'
    settings_row = test('Check settings, engine figures and saved sums as built', 'count', I.link('settings_changed'), I.link('none'),
                        'zero', F_CNT, 'Each setting beside its value when built; frozen figures against their sums')
    hist_settings = None
    if 'settings_h' in H.k:
        hist_settings = test('Check settings on %s as built' % HIST, 'count', H.link('settings_h', H.k.get('errors_col', 'E')),
                             I.link('none'), 'zero', F_CNT)
    # The engine match reading DIFFERS with no input changed can only mean damage (round 12, M5).
    m5 = s.row(None, 'Engine tests that differ while no input has changed', 'count', None,
               'Every engine test passes whenever the register of inputs reads nil; trips on a fault no integrity test names')
    b.check_rows.append(m5)
    b.test_kind[m5] = 'meta'
    s.gap()
    mr = s.row('master', 'Master check', None, None, 'OK only when every status above reads OK', bold=True)
    first, last = b.check_rows[0], b.check_rows[-1]
    # A check on a line the filing does not report reads "not available: <reason>": counted as not failing, by its exact
    # text (COUNTIF wildcards are read differently by the builder's evaluator and by Excel).
    na_count = ''.join('+COUNTIF(I%d:I%d,"%s")' % (first, last, text) for text in dict.fromkeys(getattr(b, 'na_texts', [])))
    s.put('I%d' % mr, '=IF(COUNTIF(I%d:I%d,"OK")%s=COUNTA(I%d:I%d),"OK","ERROR")' % (first, last, na_count, first, last),
          bold=True, h='center')
    s.gap()
    s.sec('Cover and Summary show the checks: these feed the second master only')
    disp = []
    C = b.s['Cover']
    for label, a, bb in (('Cover shows the master check', '=Cover!$C$%d' % b.cover_rows['master'], '=I%d' % mr),
                         ('Summary shows the master check', SU.link('master'), '=I%d' % mr)):
        r = s.row(None, label, None)
        s.put('E%d' % r, a, h='center')
        s.put('F%d' % r, bb, h='center')
        s.put('G%d' % r, '=IF(E%d=F%d,0,1)' % (r, r), fmt=F_CNT)
        s.v('H', r, I.link('tol_c'), F_CNT)
        s.put('I%d' % r, '=IF(ABS(G%d)<=H%d,"OK","ERROR")' % (r, r), h='center')
        disp.append(r)
    s.gap()
    m2 = s.row('master2', 'Second master check', None, None,
               'From the values and tolerances themselves, the display tests included; also needs the first master at OK', bold=True)
    # Integrity rows by value A less value B (not the difference column, so a difference typed over cannot hide a
    # failure); the text tests and the display tests by their difference column.
    texts = sorted(b.text_tests)
    by_g = [(disp[0], disp[-1])] + ([(texts[0], texts[-1])] if texts else [])
    if texts and texts != list(range(texts[0], texts[-1] + 1)):
        raise WorkbookError('the text tests must sit together on Checks')
    numeric = [(first, texts[0] - 1), (texts[-1] + 1, last)] if texts else [(first, last)]
    numeric = [(a, z) for a, z in numeric if z >= a]
    errors = '+'.join(['SUMPRODUCT(--ISERROR(E%d:F%d))+SUMPRODUCT(--ISERROR(H%d:H%d))' % (a, z, a, z) for a, z in numeric] +
                      ['SUMPRODUCT(--ISERROR(G%d:H%d))' % (a, z) for a, z in by_g])
    fails = '+'.join(['SUMPRODUCT(--(ABS(E%d:E%d-F%d:F%d)>H%d:H%d))' % (a, z, a, z, a, z) for a, z in numeric] +
                     ['SUMPRODUCT(--(ABS(G%d:G%d)>H%d:H%d))' % (a, z, a, z) for a, z in by_g])
    stated = s.r
    # The row tests of Checks (first sum) are placed with the typed-over section; their row is reserved now.
    rt_rows = {}
    # Error values are counted first, so the status reads ERROR rather than the error itself (IF is lazy).
    m2_formula = ('=IF(%s+SUMPRODUCT(--ISERROR(I%d))>0,"ERROR",IF(AND(%s=0,I%d="OK",COUNTA(I%d:I%d)=E%d,IF(ISERROR(E{rt_a}),1,E{rt_a})=0),"OK","ERROR"))' % (
        errors, mr, fails, mr, first, last, stated))
    assert s.row(None, 'Status cells the builder wrote, as typed when built', 'count') == stated
    s.v('E', stated, I.link('st_status'), F_CNT)
    s.row(None, 'Status rows after the error count: these tests', 'count')
    s.v('E', stated + 1, I.link('st_after'), F_CNT)
    tol_stated = s.row(None, 'Tolerances on the integrity tests, summed, as typed when built', None)
    s.v('E', tol_stated, I.link('st_tol'), '0.000000_)')
    s.gap()
    s.page_break_before(s.r)
    eng_sec = s.r
    s.sec('Match with the engine: for the inputs as saved')
    kind_now[0] = 'engine'
    engine_tests(b, s, test)
    s.gap()
    s.sec('Match with the engine: inputs it solved reproduce their figures, at the inputs as saved')
    solved_proofs()
    s.gap()
    er = s.row('engine', 'Match with the engine\'s figures', None, None, 'DIFFERS while an input is changed; the test above it reads ERROR if not')
    s.put('I%d' % er, '=IF(COUNTIF(I%d:I%d,"OK")=COUNTA(I%d:I%d),"OK","DIFFERS")' % (eng[0], eng[-1], eng[0], eng[-1]), h='center')
    s.gap()
    for line in ['A test compares two values reached by different routes, or a value with a stated bound. Links and formulas tests guard links against being typed over.',
                 'The engine tests use the word DIFFERS, so a changed input does not read as a broken model; with no input changed they must pass.',
                 'The second master counts failures from the values, so a status or difference typed over, a range cut short or a display cell typed over still turns it.']:
        s.put('B%d' % s.r, line, size=9)
        s.r += 1
    # Fill the self-referencing cells now that every row is placed.
    # Its own row, the settings rows, the masters and the display tests are left out: each reads this row.
    s.v('E', self_row, '=SUMPRODUCT(--ISERROR(B1:J%d))+SUMPRODUCT(--ISERROR(B%d:J%d))' % (self_row - 1, eng_sec, s.r - 1), F_CNT)
    s.v('F', self_row, I.link('none'), F_CNT)
    s.v('G', self_row, '=E%d-F%d' % (self_row, self_row), F_CNT)
    s.v('H', self_row, I.link('tol_c'), F_CNT)
    s.put('I%d' % self_row, '=IF(ABS(G%d)<=H%d,"OK","ERROR")' % (self_row, self_row), h='center')
    b.tol_use['tol_c'] = b.tol_use.get('tol_c', 0) + 1
    # The engine test of the register: the row whose value A is the count of inputs changed.
    changed_row = b.changed_test_row
    s.v('E', m5, '=IF(E%d=0,SUMPRODUCT(--(ABS(E%d:E%d-F%d:F%d)>H%d:H%d)),0)' % (changed_row, eng[0], eng[-1], eng[0], eng[-1],
                                                                          eng[0], eng[-1]), F_CNT)
    s.v('F', m5, I.link('none'), F_CNT)
    s.v('G', m5, '=E%d-F%d' % (m5, m5), F_CNT)
    s.v('H', m5, '=0', F_CNT)
    s.put('I%d' % m5, '=IF(ABS(G%d)<=H%d,"OK","ERROR")' % (m5, m5), h='center')
    # The stated number of status cells and the expected tolerance sum are typed on Inputs when built, with the
    # other check settings, and frozen there (review 2, m4).
    count = sum(1 for r in range(first, last + 1) if s.ws['I%d' % r].value is not None)
    s.put('F%d' % r_count, '=E%d-E%d' % (stated, stated + 1), fmt=F_CNT)
    total = 0.0
    for r in range(first, r_count + 1):
        v = s.ws['H%d' % r].value
        if isinstance(v, str) and v.startswith('=Inputs!$E$'):
            row = int(v.split('$')[-1])
            total += I.ws['E%d' % row].value or 0.0
    for key, value, fmt in (('st_status', count, F_CNT), ('st_after', len(b.check_rows) - after, F_CNT), ('st_tol', total, '0.000000_)')):
        I.v('E', I.k[key], value, fmt)
        I.v('G', I.k[key], value, fmt)
    s.put('F%d' % tol_sum, '=E%d' % tol_stated, fmt='0.000000_)')
    status_format(s.ws, 'I%d:I%d' % (first, er))
    # Checks' own count of typed-over formulas, and the total every sheet's count gives, for Cover and Summary.
    s.gap()
    s.sec('Formulas and links typed over, every sheet: read by Cover and Summary')
    s.note(s.r - 1, 'Each count covers every formula of its sheet that does not read the count itself')
    tr = s.one('typed_over', 'Formulas and links typed over on Checks, and those no other count covers', 'count', None, '=0', F_CNT)
    rt_a = s.one('rt_a', 'Formulas on Checks that differ from their recomputation: the tests and the master', 'count', None, '=0',
                 F_CNT, note='Read by the second master')
    rt_b = s.one('rt_b', 'The same: the second master, the sum above and Checks\' own count', 'count', None, '=0', F_CNT,
                 note='Read by the typed-over line')
    s.put('I%d' % m2, m2_formula.replace('{rt_a}', str(rt_a)), bold=True, h='center')
    ta = s.one('typed_all', 'Formulas and links typed over, every sheet, and Checks formulas edited', 'count', None,
               '=E%d+E%d+%s' % (tr, rt_b, '+'.join('E%d' % r for r in b.typed_tests.values())), F_CNT)
    # An error value anywhere the total reads (a row test of a cell holding one) reads ERROR, never the error itself.
    ts = s.one('typed_status', 'Status', None, None, '=IF(ISERROR(E%d),"ERROR",IF(E%d=0,"OK","ERROR"))' % (ta, ta), F_TXT, h='center')
    sa = s.one('settings_all', 'Check settings, engine figures and saved sums changed since the build, every sheet', 'count', None,
               '=E%d' % settings_row + ('+E%d' % hist_settings if hist_settings else ''), F_CNT)
    ss = s.one('settings_status', 'Status', None, None, '=IF(ISERROR(E%d),"ERROR",IF(E%d=0,"OK","ERROR"))' % (sa, sa), F_TXT, h='center')
    status_format(s.ws, 'E%d:E%d' % (ts, ss))
    src = {'master': ('I', mr), 'master2': ('I', m2), 'typed': ('E', ts), 'settings': ('E', ss), 'engine': ('I', er),
           'changed': ('E', changed_row)}
    counts = {'typed': ta, 'settings': sa}
    for key, label, note in STATUS_LINES:
        c_, r_ = src[key]
        SU.put('E%d' % SU.k[key], '=Checks!$%s$%d' % (c_, r_), bold=(key == 'master'), h='left', fmt=F_CNT if key == 'changed' else None)
        if key in counts:
            SU.put('F%d' % SU.k[key], '=Checks!$E$%d' % counts[key], fmt='0" changed or typed over";-0;"none"', h='left')
        C.put('C%d' % b.cover_rows[key], '=Summary!$E$%d' % SU.k[key], bold=(key == 'master'), h='left',
              fmt=F_CNT if key == 'changed' else None)
        if key in counts:
            C.put('D%d' % b.cover_rows[key], '=Summary!$F$%d' % SU.k[key], fmt='0" changed or typed over";-0;"none"', h='left')
    status_format(SU.ws, 'E%d:E%d' % (SU.k['master'], SU.k['engine']))
    status_format(C.ws, 'C%d:C%d' % (b.cover_rows['master'], b.cover_rows['engine']))
    count_format(SU.ws, 'E%d' % SU.k['changed'])
    count_format(C.ws, 'C%d' % b.cover_rows['changed'])
    s.error_rows = (self_row,)
    s.k['errors'] = self_row
    b.check_layout = dict(master=mr, master2=m2, engine=er, first=first, last=last, eng=(eng[0], eng[-1]), display=disp,
                          typed_all=ta, settings_all=sa, typed_status=ts, settings_status=ss, m5=m5)
    return s


def engine_tests(b, s, test):
    I, W, Cs, Dc = (b.s[x] for x in ('Inputs', 'WACC', 'Cases', 'DCF'))
    er = b.engine_rows
    blk = b.blocks
    dk = b.dcf.k
    E = lambda key: '=Inputs!$E$%d' % er[key]

    def t(label, unit, a, key, tol, fmt, note=None):
        if key in er:
            test(label, unit, a, E(key), tol, fmt, note, 'DIFFERS')
    test('Scenario in use is Base', 'count', I.link('is_base'), I.link('pass'), 'tol_c', F_CNT, 'The file is meant to be saved on Base', 'DIFFERS')
    b.changed_test_row = test('Inputs unchanged from the saved run', 'count', I.link('changed'), I.link('none'), 'tol_c', F_CNT,
                              'Inputs lists any change', 'DIFFERS')
    test('Value per share on DCF equals the engine\'s', '$', '=DCF!$E$%d' % dk['vps'], '=Inputs!$Q$%d' % b.case_rows['scenario_base'], 'tol_ps',
         F_PS, 'Needs the scenario on Base', 'DIFFERS')
    t('Initial discount rate equals the engine\'s', '%', W.link('wacc'), 'e_r0', 'tol_r', F_RATE)
    t('Terminal discount rate equals the engine\'s', '%', W.link('waccT'), 'e_rT', 'tol_r', F_RATE)
    t('Unlevered beta equals the engine\'s', 'x', W.link('bu'), 'e_bu', 'tol_r', F_BETA)
    t('Relevered beta equals the engine\'s', 'x', W.link('bl'), 'e_bl', 'tol_r', F_BETA)
    t('Relevered market beta equals the engine\'s', 'x', W.link('blT'), 'e_blT', 'tol_r', F_BETA)
    t('Cost of equity equals the engine\'s', '%', W.link('coe'), 'e_coe', 'tol_r', F_RATE)
    t('Weight of equity equals the engine\'s', '%', W.link('we'), 'e_we', 'tol_r', F_RATE)
    if 'debt_neg' in I.k:
        t('Debt in the capital weights equals the engine\'s', '$m', I.link('debt_neg'), 'e_debt', 'tol_m', F_M)
    t('Market value of equity equals the engine\'s', '$m', I.link('mve'), 'e_mve', 'tol_m', F_M)
    t('Part of year 1 before the valuation date equals the engine\'s', 'years', I.link('stub'), 'e_stub', 'tol_r', '0.000000_)') if 'stub' in I.k else None
    t('Base-year revenue equals the engine\'s', '$m', I.link('base_rev', 'F'), 'e_rev', 'tol_m', F_M, 'Catches a mistyped revenue on History')
    t('Net debt equals the engine\'s', '$m', I.link('netdebt'), 'e_netdebt', 'tol_m', F_M, 'Net debt and other claims tested apart (proposed rule R12)') if 'netdebt' in I.k else None
    t('Other claims equal the engine\'s', '$m', I.link('claims_pos'), 'e_claims', 'tol_m', F_M) if 'claims_pos' in I.k else None
    t('Non-operating assets equal the engine\'s', '$m', I.link('nonop_all'), 'e_nonop', 'tol_m', F_M)
    t('Diluted shares equal the engine\'s', 'm shares', I.link('shares'), 'e_shares', 'tol_n', F_SH)
    b1 = blk['scenario_base'].k
    t('Enterprise value, base case, equals the engine\'s', '$m', '=Cases!$E$%d' % b1['ev'], 'e_ev', 'tol_m', F_M)
    t('Equity value, base case, equals the engine\'s', '$m', '=Cases!$E$%d' % b1['eq'], 'e_eq', 'tol_m', F_M)
    t('Terminal value, base case, equals the engine\'s', '$m', '=Cases!$E$%d' % b1['tv'], 'e_tv', 'tol_m', F_M)
    t('NOPAT in the terminal value, base case, equals the engine\'s', '$m', '=Cases!$Q$%d' % b1['nopat2'], 'e_nopatT', 'tol_m', F_M)
    t('Net R&D investment added back, base case, equals the engine\'s', '$m', '=Cases!$Q$%d' % b1['rnd'], 'e_rndT', 'tol_m', F_M)
    t('Revenue in year ten, base case, equals the engine\'s', '$m', '=Cases!$P$%d' % b1['rev'], 'e_rev10', 'tol_m', F_M)
    t('EBIT margin in year ten, base case, equals the engine\'s', '%', '=Cases!$P$%d' % b1['mg'], 'e_m10', 'tol_r', F_RATE)
    t('Weighted value equals the engine\'s', '$', Cs.link('weighted'), 'e_weighted', 'tol_ps', F_PS)
    pr = {row['input']: row for row in (b.run.val.get('price_requirements') or {}).get('rows') or []}
    if (pr.get('ebit_margin') or {}).get('status') == 'solved':
        t('Margin to add in every year, solved in block 1, equals the engine\'s search', '%', '=Cases!$E$%d' % b1['need'],
          'price_requirement_ebit_margin', 'tol_r', F_RATE, 'Two routes: the linear solve here, the engine\'s bisection')
    for c in b.cases['cases']:
        if c.get('engine') is None:
            continue
        a = '=Cases!$E$%d' % blk[c['key']]['vps']
        if c['kind'] == 'alias':
            # The block of the case it shares, against the engine's own figure for this case (review 2, M2).
            test('Case %d equals the engine: %s' % (c['number'], c['label']), '$', a, E('e_alias_' + c['key']), 'tol_ps', F_PS,
                 'The block of case %d, against the engine\'s figure for this case' % next(
                     x['number'] for x in b.cases['cases'] if x['key'] == c['alias']), 'DIFFERS')
        else:
            test('Case %d equals the engine: %s' % (c['number'], c['label']), '$', a, '=Inputs!$Q$%d' % b.case_rows[c['key']], 'tol_ps', F_PS,
                 None, 'DIFFERS')
    for i, m in enumerate(b.run.val.get('monitoring') or []):
        key = 'cf_' + m['counterfactual'] if m.get('counterfactual') else None
        if key in blk:
            t('Monitoring case equals the engine: %s' % monitoring_label(m, i), '$', '=Cases!$E$%d' % blk[key]['vps'], 'e_mon%d' % i, 'tol_ps', F_PS)
    if 'scan_med' in Cs.k:
        t('Median value across the months equals the engine\'s', '$', Cs.link('scan_med'), 'e_med', 'tol_ps', F_PS)
        t('Months valued equal the engine\'s', 'count', Cs.link('scan_n'), 'e_months', 'tol_c', F_CNT)
    if 'ix_ratio' in Cs.k:
        t('Stylized S&P 500: value over price equals the engine\'s', 'x', Cs.link('ix_ratio'), 'e_ix', 'tol_r', '0.0000_)')
        t('Stylized S&P 500 with no excess return equals the engine\'s', 'x', Cs.link('ix_ratio0'), 'e_ix0', 'tol_r', '0.0000_)')
        for sk in list(SCN) + ['weighted']:
            t('Company value to price over the index\'s: %s' % NAME.get(sk, sk).lower(), 'x', Cs.link('ix_rel_' + sk), 'e_ixr_' + sk, 'tol_r', '0.0000_)')
    t('Value with no net investment in the forecast years equals the engine\'s', '$', Dc.link('zero_inv'), 'e_zero_inv', 'tol_ps', F_PS)
    for j in range(4):
        keys = ['uniform_tax_%d_%s' % (j, sk) for sk in SCN]
        if 'e_ut%d' % j in er and all(k_ in blk for k_ in keys):
            pass
    for key, r in getattr(b, 'rp_rows', {}).items():
        t('Repurchase illustration equals the engine: %s' % I.ws['B%d' % er[key]].value.split(': ', 1)[-1], '$', '=Cases!$E$%d' % r, key, 'tol_ps', F_PS)
    for v in b.cases['variants']:
        row = next((x for x in (b.run.val.get('convention_panel') or {}).get('rows', []) if x['name'] == v['key']), None)
        if row and row.get('initial_rate') is not None:
            c = W.vc[v['key']]
            test('Rates %s: initial rate equals the engine\'s' % v['label'].lower(), '%', '=WACC!$%s$%d' % (c, W.k['wacc']),
                 '=Inputs!$E$%d' % rate_fig(b, v['key'] + '_r0', row['initial_rate']), 'tol_r', F_RATE, None, 'DIFFERS')
            test('Rates %s: terminal rate equals the engine\'s' % v['label'].lower(), '%', '=WACC!$%s$%d' % (c, W.k['waccT']),
                 '=Inputs!$E$%d' % rate_fig(b, v['key'] + '_rT', row['terminal_rate']), 'tol_r', F_RATE, None, 'DIFFERS')


def rate_fig(b, key, value):
    """An engine rate added to the engine-figures table after the fact (variants' published rates)."""
    I = b.s['Inputs']
    if key not in b.engine_rows:
        r = I.row(None, 'Engine rate: %s' % key.replace('_', ' '), '%', 'HA', 'convention_panel row of the same name')
        I.v('E', r, value, F_RATE)
        b.engine_rows[key] = r
    return b.engine_rows[key]


# ================================================================ summary of the build and the keys file
def summarize(b, values):
    layout = b.check_layout
    get = lambda r: values.get(('Checks', r, 9))
    failing = []
    for r in list(range(layout['first'], layout['last'] + 1)) + list(range(layout['eng'][0], layout['eng'][1] + 1)) + layout['display']:
        v = values.get(('Checks', r, 9))
        if v is not None and v != 'OK' and not str(v).startswith(NOT_AVAILABLE):
            failing.append('%s: %s (A %r, B %r)' % (b.s['Checks'].ws['B%d' % r].value, v, values.get(('Checks', r, 5)), values.get(('Checks', r, 6))))
    return {'master': get(layout['master']), 'master2': get(layout['master2']), 'engine': get(layout['engine']), 'failing': failing,
            'cases': len(b.cases['cases']), 'blocks': len({id(v) for v in b.blocks.values()}),
            'tests': layout['last'] - layout['first'] + 1, 'engine_tests': layout['eng'][1] - layout['eng'][0] + 1,
            'not_covered': b.cases['not_covered']}


ALIASES_CK = {'ronc': 'roic', 'f': 'ramp', 'oi': 'ebit', 'reinv': 'reinv', 'kw': 'mvx', 'r0': 'rate', 'tax_rate': 'trate'}


def keys(b):
    out = {'schema': 'intrinsicvalue.workbook.keys/1', 'sheets': {}}
    abbrev = {'History': 'H', HIST: 'H', 'Inputs': 'I', 'DCF': 'Dc', 'Cases': 'Cs', 'Sensitivity': 'SE', 'Peers': 'PE', 'WACC': 'W',
              'Summary': 'SU', 'Checks': 'CH', 'Cover': 'CO'}
    for name, sh in b.s.items():
        if name in abbrev:
            out[abbrev[name]] = dict(sh.k)
    for alias, target in (b.extras.get('key_aliases') or {}).items():
        sheet, key = alias.split('.', 1)
        if target in out.get(sheet, {}):
            out[sheet][key] = out[sheet][target]
    dk = dict(b.dcf.k)
    for old, new in ALIASES_CK.items():
        if new in dk:
            dk.setdefault(old, dk[new])
    out['DK'] = dk
    # The report's own numbering first (extras ck_order), then every other case, so each case has its keys.
    order = list(b.extras.get('ck_order') or [])
    order += [c['key'] for c in b.cases['cases'] if c['key'] not in order and c['key'] in b.blocks]
    ck, names = [], []
    for key in order:
        blk = b.blocks[key]
        entry = dict(blk.k)
        for old, new in ALIASES_CK.items():
            if new in entry:
                entry.setdefault(old, entry[new])
        for line, row in (getattr(b, 'case_bridge_rows', None) or {}).items():
            entry.setdefault(line, row)        # shared rows of the import block: the bridge does not vary by case
        if blk.case.get('kind') == 'rate' and blk.case.get('parent') in b.blocks:
            # A rate block reuses its parent's cash flows: their rows are this case's revenue, margin and so on.
            for name, row in b.blocks[blk.case['parent']].k.items():
                entry.setdefault(name, row)
        ck.append(entry)
        c = next(x for x in b.cases['cases'] if x['key'] == key)
        names.append((b.extras.get('case_names') or {}).get(key, c['label']))
    out['CK'] = ck
    out['cases'] = names
    out['case_keys'] = order
    out['CROW'] = [b.case_rows.get(key) for key in order]
    out['master'] = b.check_layout['master']
    out['master2'] = b.check_layout['master2']
    out['engine_row'] = b.check_layout['engine']
    out['mrow'] = b.s['Summary'].k['master']
    out['erow'] = b.s['Summary'].k['engine']
    out['sheet_names'] = list(SHEETS)
    out['engine'] = [next(x for x in b.cases['cases'] if x['key'] == key).get('engine') for key in order]
    return out
