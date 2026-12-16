"""History and Peers sheets of the valuation workbook (see workbook.py).

History holds every reported figure the model uses, typed once (model-style 1.4):
fifteen fiscal years from ``history.collect_history``, the segments it reads from
each annual report, the balances and share counts the valuation uses at the
base-year end and the latest quarter, the monthly Treasury rate and premium, and
any company-specific rows the extras file supplies. Derived figures (gross profit,
margins, NOPAT, invested capital, returns, split-adjusted shares and earnings per
share) are formulas on the typed lines (proposed rule R6, adopted in 1.8).

Peers holds the subject and its rivals from ``peers.collect_peers``: the subject's
column links History and Inputs; the rivals' reported lines are typed, and margins,
returns and multiples are formulas.
"""
from __future__ import annotations

import datetime as dt
import re

from . import roic
from .workbook import (HIST, F_CNT, F_DATE, F_FYA, F_M, F_MON, F_PCT, F_PS, F_PTS, F_RATE, F_S2C, F_SH, F_TXT, F_X,
                       Sheet, THIN, WorkbookError, L, col, day, mm)

HC = [L(5 + i) for i in range(15)]          # E..S: fifteen fiscal years, oldest left
EPS_IDENTITY_REL = 0.01                       # reported EPS against net income over diluted shares (history.py: 2%)
LATEST = 'T'                                 # the latest quarter (balances) or the year to date


def _values(history, line):
    data = ((history.get('annual') or {}).get('lines') or {}).get(line) or {}
    return {int(k): v for k, v in (data.get('values') or {}).items()}, data


def _adjusted(history, line):
    data = ((history.get('annual') or {}).get('lines') or {}).get(line) or {}
    return {int(k): v for k, v in (data.get('values_split_adjusted') or {}).items()}


def gap_reason(history, line, fy):
    """History's own reason for a missing line-year, or a plain one."""
    for g in ((history.get('annual') or {}).get('gaps') or []):
        if g.get('line') == line and int(g.get('fiscal_year') or 0) == fy:
            return g.get('reason')
    return 'no figure in the history for fiscal %d' % fy


def gap_note(history, line, years):
    """The note for a row with labeled gaps: the years, and history's reason where one reason covers them."""
    reasons = {gap_reason(history, line, fy) for fy in years}
    head = 'n.a. in fiscal %s' % _year_list(years)
    if len(reasons) == 1:
        reason = reasons.pop()
        reason = re.sub(r' for (\d{4}-\d\d-\d\d to \d{4}-\d\d-\d\d|fiscal \d{4})\.?$', '', reason or '').rstrip('.')
        if reason and len(head) + len(reason) < 120:
            return '%s: %s' % (head, reason[0].lower() + reason[1:])
    return head + ': no figure history could tie to the filings'


def _year_list(fys):
    """2015 to 2021 and 2011: runs of consecutive years as ranges."""
    out, run = [], []
    for fy in sorted(fys):
        if run and fy != run[-1] + 1:
            out.append(run)
            run = []
        run.append(fy)
    if run:
        out.append(run)
    parts = []
    for r in out:
        parts += ['%d to %d' % (r[0], r[-1])] if len(r) > 2 else [str(x) for x in r]
    return parts[0] if len(parts) == 1 else ', '.join(parts[:-1]) + ' and ' + parts[-1]


class Years(object):
    """The fifteen display years and the opening year before them."""

    def __init__(self, history):
        cal = history.get('fiscal_years') or []
        if len(cal) < 15:
            raise WorkbookError('the history holds %d fiscal years; the workbook needs fifteen' % len(cal))
        self.display = cal[-15:]
        self.opening = cal[-16] if len(cal) >= 16 else None
        self.fy = [c['fiscal_year'] for c in self.display]
        self.col = dict(zip(self.fy, HC))
        self.base = self.fy[-1]


def build_history(b):
    from .history import reporting_continuity_note
    h = b.history
    years = Years(h)
    b.years = years
    s = Sheet(b, HIST, 'Reported history', [2, 40, 8, 7] + [11] * 15 + [11, 34], 'E7', 'U', 'U', 6)
    b.s[HIST] = s
    s.paper = 'legal'
    ws = s.ws
    s.put('B6', 'Fiscal year', bold=True)
    s.put('T6', 'Latest', bold=True, h='right')
    s.put('U6', 'Notes', bold=True)
    s.border(6, 2, col('U'), bottom=THIN)
    s.r = 8
    lines = (h.get('annual') or {}).get('lines') or {}
    signs = {'neg': [], 'pos': []}

    def hist_row(key, label, unit, line, sign=1, fmt=F_M, src='HS', note=None, adjusted=False, scale=mm, required=False,
                 cls=None):
        values, data = _values(h, line)
        if adjusted:
            values = _adjusted(h, line) or values
        if not values and not required:
            return None
        missing = [fy for fy in years.fy if values.get(fy) is None]
        if missing and not note:
            note = gap_note(h, line, missing)
        row = s.row(key, label, unit, src, note)
        for fy, c in years.col.items():
            v = values.get(fy)
            if v is None:
                s.na(c, row, gap_reason(h, line, fy))
                continue
            v = scale(v) if scale else v
            s.v(c, row, sign * v, fmt)
        if cls:
            signs[cls].append(row)
        return row

    s.sec('Income statement')
    r = s.row('fy_end', 'Fiscal year end', 'date', 'HS')
    for entry in years.display:
        s.v(years.col[entry['fiscal_year']], r, day(entry['end']), F_MON)
    offset = h.get('fiscal_year_label_offset') or 0
    for entry in years.display:
        c = years.col[entry['fiscal_year']]
        if offset:
            s.put('%s6' % c, entry['fiscal_year'], fmt=F_FYA, bold=True)
        else:
            s.put('%s6' % c, '=YEAR(%s%d)' % (c, r), fmt=F_FYA, bold=True)
    hist_row('rev', 'Revenue', '$m', 'revenue', required=True, cls='pos', note=reporting_continuity_note(h) or None)
    hist_row('cost', 'Cost of revenue', '$m', 'cost_of_revenue', sign=-1, cls='neg')
    k = s.k
    r = s.series('gp', 'Gross profit', '$m', None, HC, lambda c, i: '=SUM(%s%d:%s%d)' % (c, k['rev'], c, k['cost']), F_M,
                 bold=True, note='Revenue less cost of revenue')
    s.total_border(r, 'E', 'S')
    # Operating expenses as reported: selling and marketing with G&A where both are tagged every year, else SG&A.
    expense_rows = []
    rnd = hist_row('rnd', 'Research and development', '$m', 'research_and_development', sign=-1, cls='neg')
    if rnd:
        expense_rows.append(rnd)
    sm, _ = _values(h, 'selling_and_marketing')
    ga, _ = _values(h, 'general_and_administrative')
    if all(fy in sm and fy in ga for fy in years.fy):
        expense_rows.append(hist_row('sm', 'Selling and marketing', '$m', 'selling_and_marketing', sign=-1, cls='neg'))
        expense_rows.append(hist_row('ga', 'General and administrative', '$m', 'general_and_administrative', sign=-1, cls='neg'))
    else:
        expense_rows.append(hist_row('sga', 'Selling, general and administrative expenses', '$m',
                                     'selling_general_administrative', sign=-1, cls='neg', required=True))
    first, lastx = min(expense_rows), max(expense_rows)
    r = s.series('opex', 'Operating expenses in the lines above', '$m', None, HC,
                 lambda c, i: '=SUM(%s%d:%s%d)' % (c, first, c, lastx), F_M, bold=True)
    s.total_border(r, 'E', 'S')
    s.series('opinc_calc', 'Gross profit less the listed operating expenses', '$m', None, HC,
             lambda c, i: '=SUM(%s%d:%s%d)' % (c, k['gp'], c, lastx), F_M)
    hist_row('opinc', 'Operating income, as reported', '$m', 'operating_income', required=True)
    # A filer whose income statement has no consolidated operating income line leaves this row empty. Nothing below
    # may divide or take a median over the empty row: the figure the run used is shown on its own row with its
    # basis, and a line with no figure at all is left out (the Checks sheet then says so).
    _oi_have = {fy for fy, v in _values(h, 'operating_income')[0].items() if v is not None and fy in years.fy}
    b.oi_none = not _oi_have
    b.oi_missing = len(_oi_have) < len(years.fy)
    b.oi_seg = {}
    if b.oi_none:
        carried = (_values(h, 'operating_income')[1].get('not_carried') or {})
        b.oi_seg = {int(fy): float(item['value']) for fy, item in carried.items()
                    if isinstance(item, dict) and isinstance(item.get('value'), (int, float)) and int(fy) in years.fy}
    if b.oi_seg:
        r = s.row('opinc_seg', 'Segment operating earnings, the operating profit the run\'s margin reference uses', '$m', 'HS',
                  'Not the income statement: it reports no consolidated operating income. These are the figures tagged '
                  'us-gaap:OperatingIncomeLoss in a segment note, before corporate costs; Checks compares the run\'s peak '
                  'margin with the margins they give')
        for fy, c in years.col.items():
            if fy in b.oi_seg:
                s.v(c, r, mm(b.oi_seg[fy]), F_M)
            else:
                s.na(c, r, 'no segment operating earnings tagged for fiscal %d' % fy)
    gaps = []
    rev_v, _ = _values(h, 'revenue')
    oi_v, _ = _values(h, 'operating_income')
    cost_v, _ = _values(h, 'cost_of_revenue')
    exp_v = [_values(h, line)[0] for line in (['research_and_development'] if rnd else []) +
             (['selling_and_marketing', 'general_and_administrative'] if 'sm' in k else ['selling_general_administrative'])]
    for fy in years.fy:
        built = (rev_v.get(fy) or 0) - (cost_v.get(fy) or 0) - sum(e.get(fy) or 0 for e in exp_v)
        gaps.append(abs((oi_v.get(fy) or 0) - built))
    b.history_lines_reconcile = max(gaps) < 1e6
    s.series('gap', 'Operating items not in the lines above' if not b.history_lines_reconcile else
             'Reported less built operating income', '$m', None, HC,
             lambda c, i: '=%s%d-%s%d' % (c, k['opinc'], c, k['opinc_calc']), F_M,
             note=('Nil in every year: the lines explain operating income' if b.history_lines_reconcile else
                   'Charges and credits the filing data does not tag on their own lines'))
    s.one('gap_sum', 'Sum of the differences, all years', '$m', None,
          '=SUMIF(E%d:S%d,">0")-SUMIF(E%d:S%d,"<0")' % (k['gap'], k['gap'], k['gap'], k['gap']), F_M, column='S')
    hist_row('pretax', 'Income before income taxes', '$m', 'pretax_income')
    if b.oi_missing:
        # roic.py's own stand-in for a missing operating income: pretax income plus net interest expense.
        hist_row('int_exp', 'Interest expense', '$m', 'interest_expense')
        hist_row('int_inc', 'Interest income', '$m', 'interest_income')
    hist_row('tax', 'Income taxes', '$m', 'income_tax_expense', sign=-1, note='An outflow, so negative')
    hist_row('def_tax', 'of which deferred tax', '$m', 'deferred_tax_expense', sign=-1)
    hist_row('ni_all', 'Net income including noncontrolling interests', '$m', 'net_income_including_noncontrolling')
    hist_row('ni', 'Net income', '$m', 'net_income', required=True)
    if 'pretax' in k and 'tax' in k:
        s.series('etr', 'Effective tax rate', '%', None, HC,
                 lambda c, i: '=-%s%d/%s%d' % (c, k['tax'], c, k['pretax']), F_PCT, italic=True)
    shares_v, sh_data = _values(h, 'diluted_shares')
    eps_v, eps_data = _values(h, 'diluted_eps')
    missing = [fy for fy in years.fy if shares_v.get(fy) is None]
    hist_row('sh_rep', 'Diluted shares, as reported', 'm shares', 'diluted_shares', fmt=F_SH, required=True,
             note=('n.a. in fiscal %s: no annual report tags the total, only counts by share class' % _year_list(missing))
             if missing else None)
    splits = (h.get('annual') or {}).get('splits') or []

    def factor(fy):
        # The splits filed after the filing each year's figure comes from (history's own split list).
        src = ((sh_data.get('sources') or {}).get(str(fy)) or (eps_data.get('sources') or {}).get(str(fy)) or {})
        filed = src.get('filed')
        if not filed:
            return 1.0
        f = 1.0
        for sp in splits:
            if (sp.get('first_filed_on_new_basis') or '') > filed:
                f *= sp['factor']
        return f
    factors = {fy: factor(fy) for fy in years.fy}
    adj = _adjusted(h, 'diluted_shares')
    for fy in years.fy:
        if fy in adj and shares_v.get(fy) and abs(adj[fy] / shares_v[fy] - factors[fy]) > 1e-6 * factors[fy]:
            raise WorkbookError('fiscal %d: the split factor from the filing dates (%.4f) differs from history\'s '
                                'split-adjusted shares (%.4f)' % (fy, factors[fy], adj[fy] / shares_v[fy]))
    r = s.row('split', 'Shares each reported share has become since', 'x', 'HS',
              'Stock splits since the filing; 1 means none' if all(abs(f - 1) < 1e-9 for f in factors.values())
              else 'Stock splits since each filing, from the share counts reported before and after')
    for fy, c in years.col.items():
        s.v(c, r, round(factors[fy], 6), '0.000_)')
    s.series('sh', 'Diluted shares, on today\'s basis', 'm shares', None, HC,
             lambda c, i: ('=%s%d*%s%d' % (c, k['sh_rep'], c, k['split'])) if years.fy[i] not in missing else
             '=IF(COUNT(%s%d)>0,%s%d*%s%d,"n.a.")' % (c, k['sh_rep'], c, k['sh_rep'], c, k['split']), F_SH)
    eps_missing = [fy for fy in years.fy if eps_v.get(fy) is None]
    hist_row('eps_rep', 'Diluted earnings per share, as reported', '$', 'diluted_eps', fmt=F_PS, scale=None)
    if 'eps_rep' in k:
        s.series('eps', 'Diluted earnings per share, on today\'s basis', '$', None, HC,
                 lambda c, i: ('=%s%d/%s%d' % (c, k['eps_rep'], c, k['split'])) if years.fy[i] not in eps_missing else
                 '=IF(COUNT(%s%d)>0,%s%d/%s%d,"n.a.")' % (c, k['eps_rep'], c, k['eps_rep'], c, k['split']), F_PS)
        b.eps_years = [fy for fy in years.fy if fy not in missing and fy not in eps_missing]
        b.eps_numerator_years = eps_numerator_inputs(s, h, years, sh_data, b.eps_years)
    s.series('growth', 'Revenue growth', '%', None, HC[1:], lambda c, i: '=%s%d/%s%d-1' % (c, k['rev'], HC[i], k['rev']),
             F_PCT, italic=True)
    s.series('gm', 'Gross margin', '%', None, HC, lambda c, i: '=%s%d/%s%d' % (c, k['gp'], c, k['rev']), F_PCT, italic=True)
    s.series('opexr', 'Operating expenses as a share of revenue', '%', None, HC,
             lambda c, i: '=-%s%d/%s%d' % (c, k['opex'], c, k['rev']), F_PCT, italic=True)
    b.hist_margin, b.hist_peak5_ok = True, True
    if not b.oi_none:
        s.series('opm', 'Operating margin', '%', None, HC, lambda c, i: '=%s%d/%s%d' % (c, k['opinc'], c, k['rev']), F_PCT,
                 italic=True)
        s.one('best_margin', 'Highest operating margin, fifteen fiscal years', '%', None,
              '=MAX(E%d:S%d)' % (k['opm'], k['opm']), F_PCT)
        s.one('peak5', 'Highest operating margin, last five fiscal years', '%', None,
              '=MAX(O%d:S%d)' % (k['opm'], k['opm']), F_PCT, column='S')
    elif b.oi_seg:
        s.series('opm', 'Operating margin on segment operating earnings', '%', None, HC,
                 lambda c, i: '=IF(COUNT(%s%d)>0,%s%d/%s%d,"n.a.")' % (c, k['opinc_seg'], c, k['opinc_seg'], c, k['rev']), F_PCT,
                 italic=True, note='Segment operating earnings over revenue: the filing has no consolidated operating income')
        s.one('best_margin', 'Highest operating margin, fifteen fiscal years', '%', None,
              '=IF(COUNT(E%d:S%d)=0,"n.a.",MAX(E%d:S%d))' % (k['opm'], k['opm'], k['opm'], k['opm']), F_PCT)
        s.one('peak5', 'Highest operating margin, last five fiscal years', '%', None,
              '=IF(COUNT(O%d:S%d)=0,"n.a.",MAX(O%d:S%d))' % (k['opm'], k['opm'], k['opm'], k['opm']), F_PCT, column='S')
        b.hist_peak5_ok = any(fy in years.fy[-5:] for fy in b.oi_seg)
    else:
        b.hist_margin = b.hist_peak5_ok = False
    s.gap()

    s.sec('Cash flow')
    hist_row('ocf', 'Cash from operations', '$m', 'operating_cash_flow', cls='pos')
    hist_row('capex', 'Capital expenditure', '$m', 'capital_expenditure', sign=-1, cls='neg')
    hist_row('da', 'Depreciation and amortization', '$m', 'depreciation_amortization',
             note='Non-cash, inside cash from operations')
    hist_row('acq', 'Acquisitions', '$m', 'acquisitions', sign=-1, cls='neg')
    hist_row('rep', 'Share repurchases', '$m', 'repurchases', sign=-1, cls='neg')
    hist_row('div', 'Dividends', '$m', 'dividends', sign=-1, cls='neg')
    hist_row('sbc', 'Share-based compensation', '$m', 'stock_compensation', note='Non-cash, inside operating expenses')
    s.series('capexr', 'Capital expenditure over revenue', '%', None, HC,
             lambda c, i: '=-%s%d/%s%d' % (c, k['capex'], c, k['rev']), F_PCT, italic=True)
    s.gap()

    returns_block(b, s, years, signs)
    balances_block(b, s, years, signs)
    link_repeats(b, s, years)
    segments_block(b, s, years, signs)
    rates_block(b, s, years)
    extras_rows(b, s, years, signs)
    history_tests(b, s, years, signs)
    s.error_count()
    return s


def eps_numerator_inputs(s, history, years, share_data, eps_years):
    """Put a separately reconciled earnings numerator beside EPS where it differs from parent income."""
    parent, _ = _values(history, 'net_income')
    consolidated, _ = _values(history, 'net_income_including_noncontrolling')
    common, _ = _values(history, 'net_income_to_common')
    diluted, _ = _values(history, 'diluted_eps_numerator')
    numerators = {'net_income_to_common': common, 'diluted_eps_numerator': diluted}
    sources = share_data.get('sources') or {}
    values = {}
    for year in eps_years:
        basis = (sources.get(str(year), {}).get('eps_check') or {}).get('numerator_line')
        value = numerators.get(basis, parent).get(year)
        if value is not None and value != parent.get(year):
            values[year] = value
    if values:
        row = s.row('eps_numerator', 'Reconciled earnings numerator for diluted EPS', '$m', 'HS',
                    "Shown where the filing's EPS calculation uses a different measure of earnings from the parent's net income")
        for year, value in values.items():
            column = years.col[year]
            cell = f'={column}{s.k["ni_all"]}' if 'ni_all' in s.k and value == consolidated.get(year) else mm(value)
            s.v(column, row, cell, F_M)
    return set(values)


def returns_block(b, s, years, signs):
    """NOPAT, invested capital and returns by Mauboussin and Callahan's method (roic.py), as formulas (rule R6)."""
    h, k = b.history, s.k
    cal = (h.get('fiscal_years') or [])
    rows_in = _roic_rows(h, cal)
    b.roic_rows = rows_in
    s.sec('Returns on capital, by the method of roic.py')
    s.one('ret_tax_cap', 'Highest tax rate the cash-tax method accepts', '%', 'C1', .5, F_PCT,
          note='Above it, or below zero, the method falls back as roic.py does')
    s.one('ret_tax_fb', 'Tax rate when no cash or effective rate is usable', '%', 'C1', roic.STATUTORY_TAX_FALLBACK, F_PCT)
    s.one('ret_cash', 'Operating cash, as a share of revenue', '%', 'C1', roic.OPERATING_CASH_SHARE, F_PCT,
          note='Cash above this share of revenue is excess and leaves invested capital')

    def typed(key, label, field, sign=1, unit='$m', fmt=F_M, note=None, scale=mm, cls=None, always=False):
        values = [rows_in.get(fy, {}).get(field) for fy in years.fy]
        if not always and all(v is None for v in values):
            return None
        missing = [fy for fy in years.fy if rows_in.get(fy, {}).get(field) is None]
        if missing and not note:
            note = 'n.a. counts as nil here, as roic.py treats an untagged line (fiscal %s)' % _year_list(missing)
        row = s.row(key, label, unit, 'HS', note)
        for fy, c in years.col.items():
            v = rows_in.get(fy, {}).get(field)
            if v is None:
                s.na(c, row, 'untagged; nil for returns, as roic.py', nil=True)
                continue
            s.v(c, row, sign * (scale(v) if scale else v), fmt)
        if cls:
            signs[cls].append(row)
        return row
    typed('ret_lease', 'Operating lease liability at year end', 'operating_lease_liability', always=True)
    typed('ret_lrate', 'Discount rate on operating leases', 'operating_lease_rate', unit='%', fmt=F_RATE, scale=None,
          always=True)
    if getattr(b, 'oi_missing', False) and 'pretax' in k and 'int_exp' in k:
        def _ebit(c, i):
            inc = ('IF(COUNT(%s%d)>0,%s%d,0)' % (c, k['int_inc'], c, k['int_inc'])) if 'int_inc' in k else '0'
            stand_in = ('IF(AND(COUNT(%s%d)>0,COUNT(%s%d)>0),%s%d+%s%d-%s,"n.a.")' % (
                c, k['pretax'], c, k['int_exp'], c, k['pretax'], c, k['int_exp'], inc))
            if 'opinc_seg' in k:
                stand_in = 'IF(COUNT(%s%d)>0,%s%d,%s)' % (c, k['opinc_seg'], c, k['opinc_seg'], stand_in)
            return '=IF(COUNT(%s%d)>0,%s%d,%s)' % (c, k['opinc'], c, k['opinc'], stand_in)
        r_oi = s.series('ret_oi', 'Operating profit the run uses for returns', '$m', None, HC, _ebit, F_M,
                        note='No consolidated operating income line: segment operating earnings where tagged, else pretax '
                             'income plus net interest expense, as roic.py does; other non-operating items stay in')
    else:
        r_oi = s.series('ret_oi', 'Operating income', '$m', None, HC, lambda c, i: '=%s%d' % (c, k['opinc']), F_M)
    typed('ret_amort', 'Amortization of acquired intangibles', 'amortization_acquired_intangibles', always=True)
    opening_lease = rows_in.get('opening', {}).get('operating_lease_liability')
    r = s.row('ret_li', 'Interest inside operating lease cost', '$m', None,
              'Lease rate times the average liability; nil where either is untagged')
    for i, c in enumerate(HC):
        prev = HC[i - 1] if i else None
        if prev:
            s.v(c, r, '=IF(AND(COUNT(%s%d)>0,COUNT(%s%d)>0),%s%d*IF(COUNT(%s%d)>0,AVERAGE(%s%d,%s%d),%s%d),0)' % (
                c, k['ret_lease'], c, k['ret_lrate'], c, k['ret_lrate'], prev, k['ret_lease'], prev, k['ret_lease'],
                c, k['ret_lease'], c, k['ret_lease']), F_M)
        else:
            s.v(c, r, '=IF(AND(COUNT(%s%d)>0,COUNT(%s%d)>0),%s%d*%s%d,0)' % (
                c, k['ret_lease'], c, k['ret_lrate'], c, k['ret_lrate'], c, k['ret_lease']), F_M)
    if opening_lease is not None and rows_in.get(years.fy[0], {}).get('operating_lease_rate') is not None:
        raise WorkbookError('the first year has a lease rate and an opening lease liability; extend the history')
    # EBITA: operating income, amortization of acquired intangibles and lease interest, the three rows above.
    r = s.series('ebita', 'EBITA', '$m', None, HC, lambda c, i: '=SUM(%s%d:%s%d)' % (c, r_oi, c, k['ret_li']), F_M,
                 bold=True, note='Operating income plus amortization and lease interest')
    s.total_border(r, 'E', 'S')
    r = s.row('ret_rate', 'Cash tax rate', '%', None, 'Provision less deferred tax over pretax income, as roic.py')
    for c in HC:
        prov, dfr, pre = '(-%s%d)' % (c, k['tax']), '(-%s%d)' % (c, k['def_tax']) if 'def_tax' in k else '0', '%s%d' % (c, k['pretax'])
        cash = '(%s-%s)/%s' % (prov, dfr, pre)
        eff = '%s/%s' % (prov, pre)
        has_def = 'COUNT(%s%d)>0' % (c, k['def_tax']) if 'def_tax' in k else 'FALSE'
        known = 'AND(COUNT(%s%d)=1,COUNT(%s%d)=1)' % (c, k['tax'], c, k['pretax'])
        cap, fb = s.ref('ret_tax_cap'), s.ref('ret_tax_fb')
        # Nested so a gap in deferred tax is never read: Excel's AND evaluates every argument.
        effective = 'IF(AND(%s>=0,%s<=%s),%s,%s)' % (eff, eff, cap, eff, fb)
        s.v(c, r, '=IF(%s,IF(%s>0,IF(%s,IF(AND(%s>=0,%s<=%s),%s,%s),%s),%s),%s)' % (
            known, pre, has_def, cash, cash, cap, cash, effective, effective, fb, fb), F_PCT, italic=True)
    s.series('nopat', 'Operating profit after tax (NOPAT)', '$m', None, HC,
             lambda c, i: '=%s%d*(1-%s%d)' % (c, k['ebita'], c, k['ret_rate']), F_M, bold=True)
    typed('ic_assets', 'Total assets', 'assets', cls='pos')
    typed('ic_cl', 'Current liabilities', 'current_liabilities', sign=-1, cls='neg')
    typed('ic_debt', 'Debt inside current liabilities, added back', 'debt_current_resolved', always=True,
          note='Short-term borrowings and the current part of long-term debt, as roic.py reads them')
    typed('ic_cashsec', 'Cash and short-term investments', 'cash_resolved', always=True)
    r = s.row('ic_excess', 'Excess cash, deducted', '$m', None, 'Cash above the operating share of revenue')
    for c in HC:
        s.v(c, r, '=-MAX(0,%s%d-%s*%s%d)' % (c, k['ic_cashsec'], s.ref('ret_cash'), c, k['rev']), F_M)
    typed('ic_inv', 'Non-operating investments, deducted', 'investments_resolved', sign=-1, always=True,
          note='Long-term securities and equity stakes, as roic.py reads them')
    typed('ic_pens', 'Pension assets, deducted', 'pension_assets', sign=-1, always=True)
    # Invested capital: assets, current liabilities, debt added back, excess cash, investments and pension assets.
    r = s.row('ic', 'Invested capital at year end', '$m', None, 'Includes goodwill and acquired intangibles', bold=True)
    for c in HC:
        s.v(c, r, '=SUM(%s%d:%s%d)+SUM(%s%d:%s%d)' % (c, k['ic_assets'], c, k['ic_debt'], c, k['ic_excess'], c, k['ic_pens']),
            F_M, bold=True)
    s.total_border(r, 'E', 'S')
    opening = rows_in.get('opening_capital')
    r = s.row('ic_open', 'Invested capital at the end of the year before the first', '$m', 'C1',
              'The same build for fiscal %s, the opening for the first year\'s averages' % (
                  years.opening['fiscal_year'] if years.opening else 'n/a'))
    if opening is not None:
        s.v('E', r, mm(opening), F_M)
    r = s.row('ic_mean', 'Average invested capital, opening and closing', '$m', None)
    for i, c in enumerate(HC):
        prev = ('$E$%d' % k['ic_open']) if i == 0 else '%s%d' % (HC[i - 1], k['ic'])
        if i == 0 and opening is None:
            continue
        s.v(c, r, '=AVERAGE(%s,%s%d)' % (prev, c, k['ic']), F_M)
    for key, label, fmt, num in (('turn', 'Sales per $1 of invested capital', F_S2C, 'rev'),
                                 ('roic', 'Return on invested capital', F_PCT, 'nopat')):
        r = s.row(key, label, 'x' if key == 'turn' else '%', None,
                  'Over the average of opening and closing capital' if key == 'roic' else None, italic=(key == 'roic'))
        for i, c in enumerate(HC):
            prev = ('$E$%d' % k['ic_open']) if i == 0 else '%s%d' % (HC[i - 1], k['ic'])
            if i == 0 and opening is None:
                continue
            s.v(c, r, '=%s%d/%s%d' % (c, k[num], c, k['ic_mean']), fmt, italic=(key == 'roic'))
    b.roic_med_ok = not getattr(b, 'oi_none', False) or 'int_exp' in k
    s.one('roic_med', 'Median return, last five fiscal years', '%', None,
          ('=IF(COUNT(O%d:S%d)=0,"n.a.",MEDIAN(O%d:S%d))' % (k['roic'], k['roic'], k['roic'], k['roic']))
          if getattr(b, 'oi_missing', False) else '=MEDIAN(O%d:S%d)' % (k['roic'], k['roic']), F_PCT, column='S')
    s.one('roic_avg5', 'Average return, last five fiscal years', '%', None,
          ('=IF(COUNT(O%d:S%d)=0,"n.a.",AVERAGE(O%d:S%d))' % (k['roic'], k['roic'], k['roic'], k['roic']))
          if getattr(b, 'oi_missing', False) else '=AVERAGE(O%d:S%d)' % (k['roic'], k['roic']), F_PCT, column='S')
    s.gap()


def _roic_rows(h, cal):
    """roic.py's input rows by fiscal year, from the history pull, with the selections roic.py makes resolved."""
    lines = (h.get('annual') or {}).get('lines') or {}

    def v(line, fy):
        return {int(a): b for a, b in ((lines.get(line) or {}).get('values') or {}).items()}.get(fy)
    out = {}
    rows = []
    for entry in cal:
        fy = entry['fiscal_year']
        row = {'fiscal_year_end': entry['end']}
        for name in ('revenue', 'operating_income', 'income_tax_expense', 'pretax_income', 'net_income',
                     'selling_general_administrative', 'cost_of_revenue', 'gross_profit', 'research_and_development'):
            row[name] = v(name, fy)
        for name in list(roic.DURATIONS) + list(roic.INSTANTS) + list(roic.RATES):
            row[name] = v(name, fy)
        rows.append(row)
    measures, _ = roic.history(rows)
    for entry, row, m in zip(cal, rows, measures):
        fy = entry['fiscal_year']
        short = (row.get('short_term_borrowings') if row.get('short_term_borrowings') is not None else
                 (row.get('commercial_paper') or 0) + (row.get('other_short_term_borrowings') or 0))
        debt = (row.get('debt_current') if row.get('debt_current') is not None else
                (row.get('long_term_debt_current') or 0) + (short or 0))
        if row.get('cash_and_short_term_investments') is not None:
            cash = row['cash_and_short_term_investments'] + (0 if row.get('securities_current') is not None else
                                                             (row.get('marketable_securities_other') or 0))
        elif not roic.unsplit_securities(row):
            cash = (row.get('cash') or 0) + (row.get('securities_current') or 0)
        else:
            cash = sum(row.get(n) or 0 for n in ('cash', 'securities_unsplit', 'equity_securities_marketable',
                                                  'marketable_securities_other'))
        inv = sum(amount for _, amount in roic.nonoperating_investments(row))
        rate = row.get('operating_lease_rate')
        item = dict(row, debt_current_resolved=debt, cash_resolved=cash, investments_resolved=inv,
                    operating_lease_rate=(rate if rate is not None and 0 <= rate < .5 else None),
                    nopat=m.get('nopat'), invested_capital=m.get('invested_capital'),
                    roic=m.get('return_on_invested_capital'))
        out[fy] = item
    if len(cal) >= 16:
        out['opening'] = out[cal[-16]['fiscal_year']]
        out['opening_capital'] = out['opening'].get('invested_capital')
    return out


def _component_label(name):
    return {'cash_and_cash_equivalents': 'Cash and cash equivalents',
            'cash_and_short_term_investments': 'Cash and short-term investments',
            'current_marketable_securities': 'Marketable securities, current',
            'noncurrent_marketable_securities': 'Marketable securities, noncurrent',
            'short_term_investments': 'Short-term investments',
            'short_term_borrowings': 'Short-term borrowings', 'commercial_paper': 'Commercial paper',
            'other_short_term_borrowings': 'Other short-term borrowings',
            'term_debt': 'Long-term debt, including the part due within a year',
            'current_term_debt': 'Long-term debt due within one year', 'noncurrent_term_debt': 'Long-term debt',
            'term_debt_and_finance_leases': 'Long-term debt and finance leases, including the part due within a year',
            'noncontrolling_interests': 'Noncontrolling interests',
            'redeemable_noncontrolling_interests': 'Redeemable noncontrolling interests',
            'preferred_stock': 'Preferred stock', 'long_term_investments': 'Long-term investments',
            'equity_method_investments': 'Equity-method investments',
            'equity_securities_nonmarketable': 'Equity securities without a market price',
            'equity_securities_marketable': 'Marketable equity securities',
            'other_long_term_investments': 'Other long-term investments'}.get(name, name.replace('_', ' ').capitalize())


# Keys the Walmart report's renderer reads, by bridge component (kept for that report).
BRIDGE_KEYS = {'cash_and_cash_equivalents': 'cash', 'short_term_borrowings': 'stb', 'term_debt': 'ltd',
               'noncontrolling_interests': 'nci', 'redeemable_noncontrolling_interests': 'rnci'}


def bridge_lines(b):
    """The engine's equity bridge, line by line, from the run's own bridges: (key, label, value $m, sources, kind)."""
    plan = b.run.plan
    nb, ob, nab = plan.get('net_debt_bridge') or {}, plan.get('other_claims_bridge') or {}, plan.get('nonoperating_assets_bridge') or {}
    refs = plan.get('source_refs') or {}
    out = []
    used = set()
    b.bridge_concepts = {}

    def concept(item):
        facts = (item.get('facts') if isinstance(item, dict) else None) or []
        names = [f.get('concept') for f in facts if f.get('concept')]
        return names[0] if names and all(n == names[0] for n in names) else None

    def key_for(name, kind):
        key = BRIDGE_KEYS.get(name) or ('br_' + re.sub(r'[^a-z0-9]+', '_', name)[:24])
        while key in used:
            key += '_'
        used.add(key)
        return key
    for name, item in (nb.get('cash_components') or {}).items():
        out.append((key_for(name, 'cash'), _component_label(name), mm(item['value']), _srcs(item, refs.get('net_debt')), 'cash'))
        b.bridge_concepts[out[-1][0]] = concept(item)
    for name, item in (nb.get('debt_components') or {}).items():
        out.append((key_for(name, 'debt'), _component_label(name), -mm(item['value'] if isinstance(item, dict) else item),
                    _srcs(item, refs.get('net_debt')), 'debt'))
        b.bridge_concepts[out[-1][0]] = concept(item)
    if not nb.get('finance_leases_included_in_net_debt') and (ob.get('finance_lease_claim') or 0):
        key = 'leases'
        used.add(key)
        out.append((key, 'Finance lease liabilities', -mm(ob['finance_lease_claim']), _first(refs.get('other_equity_claims')), 'claim'))
    for name, item in (ob.get('components') or {}).items():
        value = item['value'] if isinstance(item, dict) else item
        out.append((key_for(name, 'claim'), _component_label(name), -mm(value), _srcs(item, refs.get('other_equity_claims')), 'claim'))
        b.bridge_concepts[out[-1][0]] = concept(item)
    extra = ob.get('additional_unidentified_claims') or 0
    if extra:
        out.append(('br_unidentified', 'Further claims, by assumption', -mm(extra), 'HA', 'claim'))
    for name, item in (nab.get('components') or {}).items():
        out.append((key_for(name, 'nonop'), _component_label(name), mm(item['value']), _srcs(item, refs.get('nonoperating_assets')), 'nonop'))
        b.bridge_concepts[out[-1][0]] = concept(item)
    if not (nab.get('components') or {}):
        out.append(('nonop', 'Non-operating investments', 0.0, 'HA', 'nonop'))
    # The engine's totals: the lines must reproduce them exactly.
    act = b.run.actuals
    cash = sum(v for _, _, v, _, kd in out if kd == 'cash')
    debt = -sum(v for _, _, v, _, kd in out if kd == 'debt')
    claims = -sum(v for _, _, v, _, kd in out if kd == 'claim')
    nonop = sum(v for _, _, v, _, kd in out if kd == 'nonop')
    for label, mine, theirs in (('net debt', debt - cash, mm(act['net_debt'])), ('other claims', claims, mm(act['other_equity_claims'])),
                                ('non-operating assets', nonop, mm(act.get('nonoperating_assets', 0.0)))):
        if abs(mine - theirs) > 1e-6:
            raise WorkbookError('the run\'s bridge lines give %s of %.3f; the engine values %.3f' % (label, mine, theirs))
    return out


def _srcs(item, default):
    refs = (item.get('source_refs') if isinstance(item, dict) else None) or default or ['HA']
    refs = [r for r in refs if isinstance(r, str) and re.fullmatch(r'S\d+', r)] or ['HA']
    return refs[0]


def _first(refs):
    refs = [r for r in (refs or []) if isinstance(r, str) and re.fullmatch(r'S\d+', r)]
    return refs[0] if refs else 'HA'


def _short_borrowings(history):
    """Recover missing totals only where both parts reconcile to a reported debt total."""
    direct = _values(history, 'short_term_borrowings')[0]
    paper, other, due, long_term, current, total = (
        _values(history, line)[0] for line in ('commercial_paper', 'other_short_term_borrowings',
        'long_term_debt_current', 'long_term_debt_noncurrent', 'debt_current', 'total_debt'))
    for year in paper.keys() & other.keys() & due.keys():
        if direct.get(year) is not None or None in (paper[year], other[year], due[year]):
            continue
        short = paper[year] + other[year]
        checks = []
        if current.get(year) is not None:
            checks.append(current[year] - due[year])
        if total.get(year) is not None and long_term.get(year) is not None:
            checks.append(total[year] - due[year] - long_term[year])
        if checks and short >= 0 and all(abs(x - short) < .01 for x in checks):
            direct[year] = short
    return direct


def balances_block(b, s, years, signs):
    """Balances and share counts: the base-year bridge the engine values, the latest quarter, the weighted averages."""
    plan = b.run.plan
    k = s.k
    s.sec('Balance sheet, fifteen fiscal years')
    h = b.history

    def line(key, label, name, sign=1, cls=None, note=None):
        values = _short_borrowings(h) if name == 'short_term_borrowings' else _values(h, name)[0]
        if not values:
            return None
        r = s.row(key, label, '$m', 'HS', note)
        for fy, c in years.col.items():
            if fy in values and values[fy] is not None:
                s.v(c, r, sign * mm(values[fy]), F_M)
        if cls:
            signs[cls].append(r)
        return r
    line('st_cash', 'Cash and cash equivalents', 'cash', cls='pos')
    line('st_inv', 'Inventories', 'inventory', cls='pos')
    line('st_ca', 'Current assets', 'current_assets', cls='pos')
    line('st_ppe', 'Property and equipment, net', 'property_plant_equipment', cls='pos')
    line('st_gw', 'Goodwill', 'goodwill', cls='pos')
    line('st_ta', 'Total assets', 'assets', cls='pos')
    line('st_cl', 'Current liabilities', 'current_liabilities', -1, cls='neg')
    line('st_stb', 'Short-term borrowings', 'short_term_borrowings', -1, cls='neg',
         note='Reported total or commercial paper plus other short-term borrowings when the sum reconciles to debt.')
    line('st_ltdc', 'Long-term debt due within one year', 'long_term_debt_current', -1, cls='neg')
    line('st_ltd', 'Long-term debt', 'long_term_debt_noncurrent', -1, cls='neg')
    if 'st_ltdc' in k and 'st_ltd' in k:
        r = s.series('st_ltd_all', 'Long-term debt, with the part due in a year', '$m', None, HC,
                     lambda c, i: '=SUM(%s%d:%s%d)' % (c, k['st_ltdc'], c, k['st_ltd']), F_M, bold=True)
        s.total_border(r, 'E', 'S')
    line('st_fl', 'Finance lease liabilities', 'finance_lease_liability', -1, cls='neg')
    line('st_oll', 'Operating lease liabilities, long term', 'operating_lease_noncurrent', -1, cls='neg')
    line('st_ol', 'Operating lease liabilities', 'operating_lease_liability', -1, cls='neg')
    line('st_liab', 'Total liabilities', 'liabilities', -1, cls='neg')
    line('st_nci', 'Noncontrolling interests', 'noncontrolling_interest', -1, cls='neg')
    line('st_eq', 'Shareholders\' equity', 'equity')
    line('st_teq', 'Total equity', 'equity_including_noncontrolling')
    s.gap()

    # The engine's bridge, typed once here (rule 1.4); Inputs links each line.
    asof = (plan.get('net_debt_bridge') or {}).get('as_of')
    s.sec('Balances the valuation uses, at %s' % _long_date(asof))
    b.bridge = bridge_lines(b)
    for key, label, value, src, kind in b.bridge:
        r = s.one(key, label, '$m', src, value, F_M, column='S',
                  note=('Cash the engine selects; a positive figure' if kind == 'cash' else
                        'An investment outside cash, added to equity value' if kind == 'nonop' else None))
        signs['pos' if kind in ('cash', 'nonop') else 'neg'].append(r)
    k['bridge_first'], k['bridge_last'] = k[b.bridge[0][0]], k[b.bridge[-1][0]]
    scb = plan.get('share_count_bridge') or {}
    dates = plan.get('input_dates') or {}
    # The diluted weighted average is the income statement's diluted share count for the base year (round 12, B1):
    # typed once there and linked here when the run reads the same figure; otherwise typed, and tested against it.
    dil = mm(scb.get('diluted_weighted_average'))
    rep, split = s.ws['S%d' % k['sh_rep']].value, s.ws['S%d' % k['split']].value
    today = rep * split if isinstance(rep, (int, float)) and isinstance(split, (int, float)) else None
    b.dil_w_linked = today is not None and dil is not None and abs(today - dil) <= 1e-9 * max(1.0, abs(dil))
    if b.dil_w_linked:
        s.one('sh_dil_w', 'Diluted weighted-average shares, base year', 'm shares', None, '=S%d' % k['sh'], F_SH, column='S',
              note='The income statement\'s diluted shares above, on today\'s basis')
    else:
        s.one('sh_dil_w', 'Diluted weighted-average shares, base year', 'm shares',
              _first((plan.get('source_refs') or {}).get('dilutive_shares')), dil, F_SH, column='S',
              note='The run\'s reading; Checks compares it with the income statement\'s diluted shares')
    s.one('sh_bas_w', 'Basic weighted-average shares, base year', 'm shares', _first((plan.get('source_refs') or {}).get('dilutive_shares')),
          mm(scb.get('basic_weighted_average')), F_SH, column='S')
    s.one('sh_out', 'Shares outstanding, %s' % _long_date((dates.get('shares_outstanding') or {}).get('instant')), 'm shares',
          _first((plan.get('source_refs') or {}).get('shares_outstanding')), mm(b.run.actuals['shares_outstanding']), F_SH,
          column='S', note='The count the engine divides by, before the dilutive increment')
    for key in ('sh_dil_w', 'sh_bas_w', 'sh_out'):
        signs['pos'].append(k[key])
    act = b.run.actuals
    if abs(mm(scb.get('diluted_weighted_average', 0) - scb.get('basic_weighted_average', 0)) - mm(act.get('dilutive_shares', 0))) > 1e-6:
        raise WorkbookError('the share-count bridge does not give the engine\'s dilutive shares')
    s.gap()
    latest_block(b, s, years, signs)


# A figure that two blocks of Historicals read from the same filing line is typed once (rule 1.4; round 12, m2):
# (row typed for roic.py, the balance-sheet row it repeats, the sign between them).
REPEATS = (('ic_assets', 'st_ta', 1), ('ic_cl', 'st_cl', 1), ('ret_lease', 'st_ol', -1))
# The engine's bridge lines and the balance-sheet rows that hold the same filing figure.
BRIDGE_BALANCE = {'cash': 'st_cash', 'stb': 'st_stb', 'nci': 'st_nci', 'leases': 'st_fl', 'br_current_term_debt': 'st_ltdc',
                  'br_noncurrent_term_debt': 'st_ltd', 'ltd': ('st_ltdc', 'st_ltd'), 'br_cash_and_short_term_inve': 'ic_cashsec'}


def _same(a, z):
    return isinstance(a, (int, float)) and isinstance(z, (int, float)) and abs(a - z) <= 1e-9 * max(1.0, abs(a))


def _figure(ws, ref):
    """A typed figure, or the figure a sum of same-sheet cells (=S12+S13, =-S12) links to; None otherwise."""
    v = ws[ref].value
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v
    if isinstance(v, str) and re.fullmatch(r'=-?[A-Z]+\d+(\+[A-Z]+\d+)*', v):
        sign = -1 if v.startswith('=-') else 1
        vals = [_figure(ws, x) for x in v.lstrip('=-').split('+')]
        return sign * sum(vals) if all(x is not None for x in vals) else None
    return None


def link_repeats(b, s, years):
    """Replace a typed figure by a link to the row that already holds it: the returns rows that repeat the
    balance sheet and the engine's bridge lines that repeat a balance-sheet line. When the latest quarter is the
    base-year end, its figures stay the peer pull's own reading, and each bridge line the pull reads under the same
    concept is typed beside it in the latest column, so the two collectors are tested against each other."""
    k, ws = s.k, s.ws
    b.repeats_linked = []
    for key, other, sign in REPEATS:
        if key not in k or other not in k:
            continue
        for c in HC:
            a, z = ws['%s%d' % (c, k[key])].value, ws['%s%d' % (c, k[other])].value
            if isinstance(z, (int, float)) and _same(a, sign * z):
                s.v(c, k[key], ('=%s%d' if sign > 0 else '=-%s%d') % (c, k[other]), F_M)
                b.repeats_linked.append((key, c))
    for key, label, value, src, kind in b.bridge:
        target = BRIDGE_BALANCE.get(key)
        if target is None:
            continue
        parts = target if isinstance(target, tuple) else (target,)
        if not all(p in k for p in parts):
            continue
        typed = [ws['S%d' % k[p]].value for p in parts]
        if all(isinstance(v, (int, float)) for v in typed) and _same(value, sum(typed)):
            s.v('S', k[key], '=' + '+'.join('S%d' % k[p] for p in parts), F_M)
            ws['D%d' % k[key]].value = None
            s.note(k[key], 'The balance-sheet figure above, from the same filing')
            b.repeats_linked.append((key, 'S'))
    # When the latest quarter is the base-year end, its figures stay typed as the peer pull reads them: a second
    # collector's reading of the same balance sheet, tested against the first (review 2, M2). A link here would
    # make every test of the two compare a figure with itself.
    b.same_day_ties = []
    lt = getattr(b, 'latest', None)
    if not lt or 'o_sh' not in k:
        return
    asof = (b.run.plan.get('net_debt_bridge') or {}).get('as_of')
    b.latest_same_day = bool(asof and lt['when'] and str(lt['when'])[:10] == str(asof)[:10])
    if not b.latest_same_day:
        return
    facts = getattr(b, 'latest_facts', None) or {}
    for key, label, value, src, kind in b.bridge:
        got = facts.get((getattr(b, 'bridge_concepts', None) or {}).get(key))
        if got is None or kind == 'nonop' or got[1] != kind:
            continue
        s.v(LATEST, k[key], got[0] if kind == 'cash' else -got[0], F_M)
        note = ws['%s%d' % (s.notecol, k[key])].value
        s.note(k[key], ((note + '. ') if note else '') + 'Latest column: the same fact as the peer pull reads it (HQ)')
        b.cite('HQ')
        b.same_day_ties.append(key)


def latest_block(b, s, years, signs):
    """Balances at the latest quarter end, beside the year-end ones the engine uses (model-style 1.3, version 1.4)."""
    extras = (b.extras.get('latest_balances') or {})
    k = s.k
    lines, shares, when, src = [], None, None, 'HQ'
    if extras:
        when, src = extras['as_of'], extras.get('source', 'HQ')
        lines = [(x['key'], x['label'], x['value'], 'pos' if x['value'] >= 0 else 'neg') for x in extras['lines']]
        shares = extras.get('diluted_shares')
        shares_label = extras.get('shares_label', 'Diluted shares, latest quarter')
    elif b.peers_latest:
        subject = next((c for c in b.peers_latest.get('companies') or [] if c.get('role') == 'subject'), None)
        if subject and subject.get('status') == 'included':
            f = subject['figures']
            when = subject['balance_sheet']['date']
            lines = [('o_cash', 'Cash and short-term investments', mm(f['cash']['value']), 'pos'),
                     ('o_debt', 'Debt, including finance leases', -mm(f['debt']['value']), 'neg'),
                     ('o_nci', 'Noncontrolling interests', -mm(f['noncontrolling_interests']['value']), 'neg'),
                     ('o_pref', 'Preferred stock', -mm(f['preferred_stock']['value']), 'neg')]
            nonop = subject['balance_sheet'].get('memo_nonoperating_investments')
            if nonop:
                lines.append(('o_nonop', 'Non-operating investments', mm(nonop), 'pos'))
            shares = mm(f['shares_outstanding']['value'])
            shares_label = 'Shares outstanding, %s' % _long_date(subject['balance_sheet'].get('shares_date'))
            b.latest_source = subject
            # The facts each total is built from, by concept: a second reading of each balance (review 2, M2).
            b.latest_facts = {}
            for field, kind in (('cash', 'cash'), ('debt', 'debt'), ('noncontrolling_interests', 'claim'), ('preferred_stock', 'claim')):
                for fact in ((f.get(field) or {}).get('source') or {}).get('facts') or []:
                    if fact.get('concept') and isinstance(fact.get('value'), (int, float)) and fact.get('instant') == when:
                        b.latest_facts.setdefault(fact['concept'], (mm(fact['value']), kind))
    if not lines:
        b.latest = None
        return
    s.sec('Balances at the latest quarter end, %s, for comparison' % _long_date(when))
    for key, label, value, cls in lines:
        r = s.one(key, label, '$m', src, value, F_M, column=LATEST)
        signs[cls].append(r)
    first, last = k[lines[0][0]], k[lines[-1][0]]
    r = s.one('o_net', 'Net of the items above', '$m', None, '=SUM(%s%d:%s%d)' % (LATEST, first, LATEST, last), F_M,
              column=LATEST, bold=True)
    s.total_border(r, LATEST, LATEST)
    s.one('o_sh', shares_label, 'm shares', src, shares, F_SH, column=LATEST,
          note=None if extras else 'Plus the base year\'s dilutive increment on Inputs')
    signs['pos'].append(k['o_sh'])
    b.latest = {'when': when, 'lines': lines, 'diluted': bool(extras), 'source': src}
    s.gap()


def _long_date(text):
    if not text:
        return 'the balance-sheet date'
    d = day(text)
    months = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October',
              'November', 'December']
    return '%d %s %d' % (d.day, months[d.month - 1], d.year)


def segments_block(b, s, years, signs):
    seg = (b.history or {}).get('segments')
    b.segments = None
    if not seg:
        return
    k = s.k
    order = (b.extras.get('segment_order') or {})
    out = {}
    for line, title in (('revenue', 'Segment revenue'), ('operating_income', 'Segment operating income')):
        data = (seg.get('lines') or {}).get(line)
        if not data:
            continue
        # Each year on the basis history chose for it (its latest annual report). Superseded readings are
        # earlier versions of the same years and are never added to them.
        members = dict(data.get('members') or {})
        names = order.get(line) or sorted(members, key=lambda m: -(_last_value(members[m], years) or 0))
        if line == 'operating_income' and 'revenue' in out and not order.get(line):
            first = [m for _, m, _ in out['revenue'] if m in members]
            names = first + [m for m in names if m not in first]
        names = [m for m in names if m in members and any(int(fy) in years.col for fy in members[m].get('values') or {})]
        if not names:
            continue
        if line == 'revenue':
            s.sec('Segments, fiscal %d to %d, from each annual report' % (years.fy[0], years.fy[-1]))
            r = s.row(None, 'Annual report each year is read from')
            for fy, c in years.col.items():
                sid = b.segment_report_id(fy, line)
                if sid:
                    s.put('%s%d' % (c, r), sid, h='right')
        rows = []
        for i, m in enumerate(names):
            label = '%s: %s' % (members[m].get('label') or m, 'revenue' if line == 'revenue' else 'operating income')
            key = ('seg_rev%d' if line == 'revenue' else 'seg_oi%d') % i
            r = s.row(key, label, '$m', 'HG', 'Each year from the latest annual report that shows it' if i == 0 else None)
            for fy_text, v in (members[m].get('values') or {}).items():
                c = years.col.get(int(fy_text))
                if c and v is not None:
                    s.v(c, r, mm(v), F_M)
            rows.append((key, m, r))
        recon = data.get('reconciling') or {}
        rrows = []
        for j, (m, item) in enumerate(recon.items()):
            vals = {int(a): v for a, v in (item.get('values') or {}).items() if int(a) in years.col}
            if not any(vals.values()):
                continue
            key = ('seg_rec%d' % j) if line == 'revenue' else ('head_office' if j == 0 else 'seg_orec%d' % j)
            r = s.row(key, (item.get('label') or m) + (', reconciling' if line == 'revenue' else ''), '$m', 'HG')
            for fy, v in vals.items():
                s.v(years.col[fy], r, mm(v), F_M)
            rrows.append(r)
        first, lastr = rows[0][2], (rrows[-1] if rrows else rows[-1][2])
        if line == 'revenue':
            r = s.series('seg_rev_sum', 'Segment total', '$m', None, HC,
                         lambda c, i: '=SUM(%s%d:%s%d)' % (c, first, c, lastr), F_M, bold=True)
            s.total_border(r, 'E', 'S')
            s.series('mem_inc', 'Revenue outside the segment note', '$m', None, HC,
                     lambda c, i: '=%s%d-%s%d' % (c, k['rev'], c, k['seg_rev_sum']), F_M,
                     note=b.extras.get('outside_segments_note', 'Total revenue less the segment total'))
            rtie = (seg.get('tie_out') or {}).get('revenue') or {}
            rties = {fy: (rtie.get(str(fy)) or {}).get('ties') in ('exact', 'within_rounding') for fy in years.fy}
            # Where the note adds to a narrower total than revenue on this sheet (Walmart's net sales, without
            # membership income), the filings' own difference is typed, so the test still has a figure to meet.
            outside = {fy: (rtie.get(str(fy)) or {}).get('annual_record_difference') or 0 for fy in years.fy}
            if any(rties.values()):
                s.series('seg_rties', 'Segment note reconciles to revenue (1 = yes)', 'count', 'HG', HC,
                         lambda c, i: 1 if rties[years.fy[i]] else 0, F_CNT,
                         note='0 where items outside the note are not all tagged')
                if any(abs(v) >= 0.5e6 for v in outside.values()):
                    s.series('seg_rout', 'Revenue the filings report outside the note', '$m', 'HG', HC,
                             lambda c, i: mm(outside[years.fy[i]]), F_M,
                             note='Total revenue less the total the segment note adds to, as filed')
                    s.series('seg_rdiff', 'Revenue outside the note, less the filings\' figure, years that reconcile', '$m', None, HC,
                             lambda c, i: '=%s%d*(%s%d-%s%d)' % (c, k['seg_rties'], c, k['mem_inc'], c, k['seg_rout']), F_M)
                else:
                    s.series('seg_rdiff', 'Revenue outside the note, years that reconcile', '$m', None, HC,
                             lambda c, i: '=%s%d*%s%d' % (c, k['seg_rties'], c, k['mem_inc']), F_M)
                s.one('seg_rgap_sum', 'Revenue outside the note, years that reconcile, all years', '$m', None,
                      '=SUMIF(E%d:S%d,">0")-SUMIF(E%d:S%d,"<0")' % (k['seg_rdiff'], k['seg_rdiff'], k['seg_rdiff'], k['seg_rdiff']),
                      F_M, column='S', note='Must be nil: each reconciling year adds to revenue')
            out['revenue'] = rows
        else:
            r = s.series('seg_total', 'Operating income built from the segments', '$m', None, HC,
                         lambda c, i: '=SUM(%s%d:%s%d)' % (c, first, c, lastr), F_M, bold=True,
                         note='Compared on Checks with the reported figure')
            s.total_border(r, 'E', 'S')
            out['operating_income'] = rows
    # Segment margins, where a segment reports both lines.
    rev_rows = {m: (key, r) for key, m, r in out.get('revenue', [])}
    for i, (key, m, r) in enumerate(out.get('operating_income', [])):
        if m in rev_rows:
            rr = rev_rows[m][1]
            s.series('seg_om%d' % i, s.ws['B%d' % rr].value.replace(': revenue', ': operating margin'), '%', None, HC,
                     lambda c, j, rr=rr, r=r: '=IF(%s%d>0,%s%d/%s%d,"n.a.")' % (c, rr, c, r, c, rr), F_PCT, italic=True)
    b.segments = out
    if 'revenue' in out:
        tie = (seg.get('tie_out') or {}).get('operating_income') or {}
        # A year counts when the filing's segment note adds to its own consolidated figure and that figure is
        # the one on this sheet (a later filing can restate the year, as Alphabet's fiscal 2012 for Motorola).
        ties = {fy: (tie.get(str(fy)) or {}).get('ties') in ('exact', 'within_rounding') and
                abs((tie.get(str(fy)) or {}).get('annual_record_difference') or 0) < 0.5e6 for fy in years.fy}
        if 'seg_total' in k:
            # Typed from history's tie-out: 1 where the filing's segment note, with its reconciling items,
            # adds to reported operating income. Only those years are held to a nil difference.
            s.series('seg_ties', 'Segment note reconciles to operating income (1 = yes)', 'count', 'HG', HC,
                     lambda c, i: 1 if ties[years.fy[i]] else 0, F_CNT,
                     note='0 where the reconciling items are not all tagged, or the note restates the reported year')
        if 'seg_total' in k:
            s.series('seg_diff', 'Segments less reported, years that reconcile', '$m', None, HC,
                     lambda c, i: '=%s%d*(%s%d-%s%d)' % (c, k['seg_ties'], c, k['seg_total'], c, k['opinc']), F_M)
        s.one('seg_gap_sum', 'Operating income from the segments less reported, years that reconcile', '$m', None,
              '=SUMIF(E%d:S%d,">0")-SUMIF(E%d:S%d,"<0")' % (k['seg_diff'], k['seg_diff'], k['seg_diff'], k['seg_diff'])
              if 'seg_total' in k else '=0', F_M, column='S',
              note='Must be nil: each reconciling year rebuilt from its segments')
        b.segment_oi_ties = 'seg_total' in k and any(ties.values())
    s.gap()


def _last_value(item, years):
    vals = {int(a): v for a, v in (item.get('values') or {}).items()}
    for fy in reversed(years.fy):
        if vals.get(fy) is not None:
            return vals[fy]
    return None


def rates_block(b, s, years):
    """The monthly Treasury rate and premium the rate-history cases use (from the run's own rate history)."""
    plan = b.run.plan
    hist = plan.get('rate_history') or {}
    months = hist.get('months') or []
    b.months = []
    if not months:
        return
    k = s.k
    src = _first(hist.get('source_refs'))
    s.page_break_before(s.r)
    s.sec('Monthly Treasury rate and equity risk premium, %d months' % len(months))
    r = s.row(None, 'Month')
    s.put('B%d' % r, 'Month', bold=True)
    s.put('E%d' % r, 'Treasury', bold=True, h='right')
    s.put('F%d' % r, 'Premium', bold=True, h='right')
    s.border(r, 2, 6, bottom=THIN)
    first = s.r
    for i, (when, rf, erp) in enumerate(months):
        r = s.row('rate_last' if i == len(months) - 1 else None, day(when), '%', src,
                  'The latest month: the run\'s Treasury rate and premium' if i == len(months) - 1 else None)
        cell = s.ws['B%d' % r]
        cell.number_format = F_DATE
        from .workbook import BLUE
        from .xlsx import Font, Alignment
        cell.font = Font(name='Arial', size=10, color=BLUE)
        cell.alignment = Alignment(horizontal='left')
        s.v('E', r, rf, F_RATE)
        s.v('F', r, erp, F_RATE)
        b.months.append((when, r))
    lastm = s.r - 1
    k['m_first'], k['m_last'] = first, lastm
    s.gap()
    r = s.row('med', 'Median of the months above', '%')
    s.v('E', r, '=MEDIAN(E%d:E%d)' % (first, lastm), F_RATE)
    s.v('F', r, '=MEDIAN(F%d:F%d)' % (first, lastm), F_RATE)
    # The months the engine finds lowest and highest; each a typed date, its rates found by INDEX.
    for v in b.cases['variants']:
        if v.get('month'):
            key = v['key']
            s.one(key + '_m', 'Month: %s' % v['label'].lower(), 'date', 'HA', day(v['month']), F_DATE,
                  note='Chosen by the engine\'s scan of the months; the scan on Cases tests it')
            r = s.row(key + '_r', 'Rates in that month', '%')
            for c in ('E', 'F'):
                s.v(c, r, '=INDEX(%s%d:%s%d,MATCH(%s,B%d:B%d,0))' % (c, first, c, lastm, s.ref(key + '_m'), first, lastm), F_RATE)
    s.gap()


SHEET_ABBREV = {'H': HIST, 'I': 'Inputs', 'W': 'WACC', 'Dc': 'DCF', 'Cs': 'Cases', 'SE': 'Sensitivity', 'PE': 'Peers'}


def template(b, s, f, c, cols):
    """An extras formula for column ``c``: {key} is this column of that row, {<key} the column before, X[key] a fixed
    column of this sheet, [S:key] the row of a key on sheet S (H, I, ...), for a fixed reference there, and
    [case:KEY:FIELD] the row of FIELD in case KEY's block on Cases (sheets built after Cases only)."""
    k = s.k
    prev = L(col(c) - 1)
    f = re.sub(r'\[case:([a-z0-9_]+):([a-z0-9_]+)\]', lambda m: '%d' % b.blocks[m.group(1)][m.group(2)], f)
    f = re.sub(r'\{<([a-z0-9_]+)\}', lambda m: '%s%d' % (prev, k[m.group(1)]), f)
    f = re.sub(r'\{([a-z0-9_]+)\}', lambda m: '%s%d' % (c, k[m.group(1)]), f)
    f = re.sub(r'\[([A-Za-z]+):([a-z0-9_]+)\]', lambda m: '%d' % b.s[SHEET_ABBREV[m.group(1)]].k[m.group(2)], f)
    f = re.sub(r'\[([a-z0-9_]+)\]', lambda m: '%d' % k[m.group(1)], f)
    return f.replace('{c}', c)


def extras_rows(b, s, years, signs, blocks=None, cols=None):
    """Company-specific rows from the extras file: series typed once here, with their own sources and units."""
    blocks = (b.extras.get('history_blocks') or []) if blocks is None else blocks
    cols = cols or HC
    k = s.k
    from .workbook import F_X as FX
    fmts = {'$m': F_M, '%': F_PCT, 'pts': F_PTS, 'count': F_CNT, 'm sq ft': F_M, 'm shares': F_SH, '$': F_PS,
            'x': FX, 'date': F_DATE, '$sqft': '#,##0_);(#,##0);"-"_)'}
    for block in blocks:
        rows = [row for row in block['rows'] if row.get('values') or row.get('formula') or row.get('cells')]
        if not rows:
            continue
        if block.get('break'):
            s.page_break_before(s.r)
        s.sec(block['title'])
        if block.get('header'):
            r = s.row(None, block['header'][0])
            s.put('B%d' % r, block['header'][0], bold=True)
            for c, text in block['header'][1].items():
                s.put('%s%d' % (c, r), text, bold=True, h='right')
            s.border(r, 2, col('U'), bottom=THIN)
        for row in rows:
            unit = row.get('unit', '$m')
            fmt = row.get('format') or fmts.get(unit, F_M)
            if unit == '$sqft':
                unit = '$'
            r = s.row(row['key'], row['label'], unit, row.get('source'), row.get('note'), bold=row.get('bold', False),
                      italic=row.get('italic', False))
            if s.name == 'Inputs':
                # A company's own readings typed on Inputs: each takes the bound on the figures that define a case.
                b.extras_input_rows = getattr(b, 'extras_input_rows', []) + [r]
            if row.get('formula'):
                for c in row.get('columns', cols):
                    s.v(c, r, template(b, s, row['formula'], c, cols), fmt, italic=row.get('italic', False),
                        bold=row.get('bold', False))
                for c, value in (row.get('values_extra') or {}).items():
                    s.v(c, r, value, fmt)          # a typed figure beside the formulas (a later period, say)
            else:
                for c, value in (row.get('values') or {}).items():
                    if value is None:
                        continue
                    if unit == 'date':
                        value = day(value)
                    s.v(c, r, value, fmt)
            for c, f in (row.get('cells') or {}).items():
                s.v(c, r, template(b, s, f, c, cols) if isinstance(f, str) and f.startswith('=') else f, fmt)
            if row.get('sign') in ('pos', 'neg') and signs is not None:
                signs[row['sign']].append(r)
            if row.get('total_border'):
                s.total_border(r, row['total_border'][0], row['total_border'][1])
        s.gap()


def history_tests(b, s, years, signs):
    k = s.k
    s.sec('Tests of the typed figures, read by the Checks sheet')
    if 'eps' in k:
        both = set(getattr(b, 'eps_years', years.fy))
        cols = [c for fy, c in zip(years.fy, HC) if fy in both]
        adjusted = {years.col[fy] for fy in getattr(b, 'eps_numerator_years', ())}
        s.series('eps_calc', 'Earnings numerator over diluted shares' if adjusted else 'Net income over diluted shares',
                 '$', None, cols, lambda c, i: '=%s%d/%s%d' % (c, k['eps_numerator' if c in adjusted else 'ni'], c, k['sh']), F_PS,
                 note=None if len(cols) == len(HC) else 'Years with both a share count and earnings per share')
        s.series('eps_gap', 'Reported less calculated earnings per share', '$', None, cols,
                 lambda c, i: '=%s%d-%s%d' % (c, k['eps'], c, k['eps_calc']), F_PS)
        s.one('eps_rel', 'Share of earnings per share the two readings may differ by', '%', 'C1', EPS_IDENTITY_REL, F_PCT,
              note='Reported earnings per share and net income over diluted shares differ by more than rounding where '
                   'the share count is rounded or earnings are shared with participating securities; history.py accepts 2%')
        s.series('eps_excess', 'Difference beyond that share', '$', None, cols,
                 lambda c, i: '=MAX(0,ABS(%s%d)-%s*ABS(%s%d))' % (c, k['eps_gap'], s.ref('eps_rel'), c, k['eps_calc']), F_PS)
        s.one('eps_gap_max', 'Largest difference beyond that share, years with both' if len(cols) < len(HC) else
              'Largest difference beyond that share, fifteen years', '$', None,
              '=MAX(E%d:S%d)' % (k['eps_excess'], k['eps_excess']), F_PS, column='S')
    s.one('fy_lo', 'Shortest fiscal year accepted', 'days', 'C1', roic.CONSECUTIVE_DAYS[0], F_CNT,
          note='The range roic.py accepts for consecutive fiscal years')
    s.one('fy_hi', 'Longest fiscal year accepted', 'days', 'C1', roic.CONSECUTIVE_DAYS[1], F_CNT)
    r = s.series('fy_seq', 'Year end a year after the one before (1 = yes)', 'count', None, HC[1:],
                 lambda c, i: '=IF(AND(%s%d-%s%d>=%s,%s%d-%s%d<=%s),1,0)' % (
                     c, k['fy_end'], HC[i], k['fy_end'], s.ref('fy_lo'), c, k['fy_end'], HC[i], k['fy_end'], s.ref('fy_hi')),
                 F_CNT)
    s.one('fy_seq_n', 'Years that pass', 'count', None, '=SUM(F%d:S%d)' % (r, r), F_CNT, column='S')
    s.one('fy_seq_of', 'Years tested', 'count', None, '=COUNTA(F%d:S%d)' % (r, r), F_CNT, column='S')
    pos = ['MIN(E%d:%s%d)>=0' % (row, LATEST, row) for row in sorted(set(signs['pos']))]
    neg = ['MAX(E%d:%s%d)<=0' % (row, LATEST, row) for row in sorted(set(signs['neg']))]
    parts = pos + neg
    s.one('sign_n', 'Typed rows whose signs follow the convention', 'count', None,
          '=' + '+'.join('IF(%s,1,0)' % p for p in parts), F_CNT, column='S',
          note='Revenue, assets, cash and share counts positive; costs, outflows and claims negative')
    s.one('sign_of', 'Typed rows tested for sign', 'count', None, '=' + '+'.join('1' for _ in parts) if len(parts) <= 1 else
          '=COUNTA(%s)' % ','.join('B%d' % row for row in sorted(set(signs['pos'] + signs['neg']))), F_CNT, column='S')
    b.hist_settings = [k['fy_lo'], k['fy_hi']] + ([k['eps_rel']] if 'eps_rel' in k else [])
    if 'm_first' in k:
        s.one('m_lo', 'Bound: lowest monthly rate or premium', '%', 'MC', 0.0, F_RATE)
        s.one('m_hi', 'Bound: highest monthly rate or premium', '%', 'MC', 0.15, F_RATE,
              note='Wide of every month since 1990; a rate typed as a whole number trips it')
        s.one('m_step', 'Bound: largest move in a month', '%', 'MC', 0.01, F_PTS,
              note='Several times the largest monthly move in the table')
        b.hist_settings += [k['m_lo'], k['m_hi'], k['m_step']]
        a, z = k['m_first'], k['m_last']
        s.one('m_out', 'Months outside the bounds or moving beyond the step', 'count', None,
              '=SUMPRODUCT(--(E%d:F%d<%s))+SUMPRODUCT(--(E%d:F%d>%s))+SUMPRODUCT(--(ABS(E%d:F%d-E%d:F%d)>%s))' % (
                  a, z, s.ref('m_lo'), a, z, s.ref('m_hi'), a + 1, z, a, z - 1, s.ref('m_step')), F_CNT, column='S')
    s.gap()


# ================================================================ Peers
def build_peers(b):
    p = b.peers
    companies = [c for c in (p or {}).get('companies') or [] if c.get('status') == 'included']
    subject = next((c for c in companies if c.get('role') == 'subject'), None)
    rivals = [c for c in companies if c.get('role') == 'peer'][:5]
    if subject is None:
        raise WorkbookError('the peers pull has no subject record')
    pc = [L(5 + i) for i in range(1 + len(rivals))]          # E = subject, F.. = rivals
    med = L(5 + 1 + len(rivals))
    note = L(col(med) + 1)
    s = Sheet(b, 'Peers', '%s and %s' % (b.run.entity if len(b.run.entity) < 30 else b.ticker,
                                          'its rivals' if len(rivals) != 5 else 'five rivals'),
              [2, 42, 9, 8] + [14] * (len(pc) + 1) + [48], 'E7', note, note, 6)
    b.s['Peers'] = s
    b.peer_cols = pc
    b.peer_rivals = rivals
    b.peer_median_col = med
    s.put('B6', 'Company', bold=True)
    for c, rec in zip(pc, [subject] + rivals):
        s.put('%s6' % c, b.peer_name(rec) if rec is not subject else (b.extras.get('subject_short') or b.peer_name(rec)),
              bold=True, h='right', wrap=True)
    s.put('%s6' % med, 'Median, rivals', bold=True, h='right', wrap=True)
    # Company names wrap in their 14-wide columns (rule 7.11): two lines for the header row.
    s.ws.row_dimensions[6].height = 26
    s.put('%s6' % note, 'Notes', bold=True)
    s.border(6, 2, col(note), bottom=THIN)
    s.r = 7
    r = s.row(None, 'Source')
    for i, rec in enumerate(rivals):
        s.put('%s%d' % (pc[i + 1], r), b.peer_source_id(rec), h='right')
    s.put('E%d' % r, 'History', h='right')
    H = b.s[HIST]
    I = b.s['Inputs']
    k = s.k
    signs = {'pos': [], 'neg': []}

    def rival_row(key, label, unit, fmt, subject_value, getter, src='PP', note=None, italic=False, median=True, cls=None):
        r = s.row(key, label, unit, src, note, italic=italic)
        s.v('E', r, subject_value, fmt, italic=italic)
        missing = []
        for c, rec in zip(pc[1:], rivals):
            v = getter(rec)
            if v is not None:
                s.v(c, r, v, fmt, italic=italic)
            else:
                s.na(c, r, peer_gap_reason(rec, key))
                missing.append(b.peer_name(rec))
        if missing and not note:
            s.note(r, 'n.a. for %s: no figure in the peer record; left out of the median' % ', '.join(missing))
        if median and rivals:
            s.v(med, r, '=MEDIAN(%s%d:%s%d)' % (pc[1], r, pc[-1], r), fmt, italic=italic)
        if cls:
            signs[cls].append(r)
        return r

    def fig(name, scale=mm, sign=1):
        def get(rec):
            v = (rec['figures'].get(name) or {}).get('value')
            return None if v is None else sign * (scale(v) if scale else v)
        return get
    s.sec('Latest fiscal year')
    rival_row('fy_end', 'Fiscal year end', 'date', F_DATE, H.link('fy_end', 'S'),
              lambda rec: day(rec['fiscal_year']['end']), median=False)
    rival_row('rev', 'Revenue', '$m', F_M, H.link('rev', 'S'), fig('revenue'), cls='pos')
    rival_row('oi', 'Operating income', '$m', F_M, H.link('opinc', 'S'), fig('operating_income'))
    rival_row('chg', 'One-off charges inside operating income', '$m', F_M, 0.0,
              lambda rec: mm(sum(x['amount'] for x in rec.get('one_time_items') or [])), src='PP',
              note='Only items the filing separates; nil where none is supplied', median=False, cls='neg')
    r = s.row('opm', 'Operating margin', '%', None, None, italic=True)
    for c in pc:
        s.v(c, r, '=%s%d/%s%d' % (c, k['oi'], c, k['rev']), F_PCT, italic=True)
    s.v(med, r, '=MEDIAN(%s%d:%s%d)' % (pc[1], r, pc[-1], r), F_PCT, italic=True)
    r = s.row('opm_adj', 'Operating margin before one-off charges', '%', None, None, italic=True)
    for c in pc:
        s.v(c, r, '=(%s%d-%s%d)/%s%d' % (c, k['oi'], c, k['chg'], c, k['rev']), F_PCT, italic=True)
    s.v(med, r, '=MEDIAN(%s%d:%s%d)' % (pc[1], r, pc[-1], r), F_PCT, italic=True)
    rival_row('nopat', 'NOPAT, by the method of roic.py', '$m', F_M, H.link('nopat', 'S'),
              lambda rec: mm(rec['history']['rows'][-1].get('nopat')) if rec['history']['rows'][-1].get('nopat') is not None else None,
              src='PP')
    rival_row('ic_avg', 'Average invested capital', '$m', F_M, None, fig('average_invested_capital'), src='PP', cls='pos')
    # The subject on the same basis as its rivals: the average of the last two year ends on Historicals.
    s.put('E%d' % k['ic_avg'], '=%s!$S$%d' % (HIST, H.k['ic_mean']), fmt=F_M)
    r = s.row('turn', 'Sales per $1 of invested capital', 'x', None)
    s.v('E', r, H.link('turn', 'S'), F_S2C)
    for c in pc[1:]:
        s.v(c, r, '=%s%d/%s%d' % (c, k['rev'], c, k['ic_avg']), F_S2C)
    s.v(med, r, '=MEDIAN(%s%d:%s%d)' % (pc[1], r, pc[-1], r), F_S2C)
    r = s.row('cap', 'Invested capital per $1 of sales', '$')
    for c in pc:
        s.v(c, r, '=1/%s%d' % (c, k['turn']), F_PS)
    s.v(med, r, '=MEDIAN(%s%d:%s%d)' % (pc[1], r, pc[-1], r), F_PS)
    avg_row = s.row('roic_avg', 'Return on invested capital, five-year average', '%', None, 'Same method for all, one-off charges included')
    # Fifteen-year series: margins, returns and capex over revenue, each computed from typed lines (rule R6).
    blocks = [('Revenue, fifteen fiscal years', 'rev15', 'revenue', 'rev', F_M, 'pos'),
              ('Operating income, fifteen fiscal years', 'oi15', 'operating_income', 'opinc', F_M, None),
              ('Capital expenditure, fifteen fiscal years', 'cx15', 'capital_expenditure', 'capex', F_M, 'neg'),
              ('NOPAT, fifteen fiscal years', 'np15', 'nopat', 'nopat', F_M, None),
              ('Average invested capital, fifteen fiscal years', 'ic15', 'average_invested_capital', None, F_M, 'pos')]
    block_gaps = {}
    for title, key, field, hkey, fmt, cls in blocks:
        s.gap()
        s.sec(title)
        for j in range(15):
            back = 14 - j
            lab = 'Latest fiscal year' if back == 0 else ('1 year earlier' if back == 1 else '%d years earlier' % back)
            if hkey:
                subj = '=' + HIST + '!$%s$%d' % (HC[j], H.k[hkey])
            elif j == 0:
                subj = None
            else:
                subj = None
            r = s.row('%s_%d' % (key, j), lab, '$m', 'PP' if j else 'PP')
            if hkey:
                s.v('E', r, subj, fmt)
            elif field == 'average_invested_capital':
                if j == 0 and H.k.get('ic_open'):
                    pass
            for c, rec in zip(pc[1:], rivals):
                rows = rec['history']['rows']
                if len(rows) > j and rows[j].get(field) is not None:
                    v = rows[j][field]
                    s.v(c, r, (-mm(v) if field == 'capital_expenditure' else mm(v)), fmt)
                else:
                    s.na(c, r, (rows[j].get('status') if len(rows) > j else None) or 'no figure in the peer record')
                    block_gaps.setdefault(key, set()).add(b.peer_name(rec))
            if cls:
                signs[cls].append(r)
        if key in block_gaps and key != 'ic15':
            s.note(k['%s_0' % key], 'n.a. where the peer record has no figure (%s); left out of the medians'
                   % ', '.join(sorted(block_gaps[key])))
        if field == 'average_invested_capital':
            # The subject's average capital from History's year-end figures.
            for j in range(15):
                r = k['%s_%d' % (key, j)]
                prev = (HIST + '!$E$%d' % H.k['ic_open']) if j == 0 else None
                s.v('E', r, '=' + HIST + '!$%s$%d' % (HC[j], H.k['ic']), fmt)
            s.note(k['ic15_0'], 'Subject: year-end capital from History; its returns are on History')
    # One typed copy of each figure (rule R6): a rival's latest-year revenue and operating income read the latest
    # row of the fifteen-year block when they are the same number.
    for latest_key, block_key in (('rev', 'rev15_14'), ('oi', 'oi15_14')):
        for c in pc[1:]:
            top, low = s.ws['%s%d' % (c, k[latest_key])], s.ws['%s%d' % (c, k[block_key])]
            if isinstance(top.value, (int, float)) and isinstance(low.value, (int, float)) and abs(top.value - low.value) < 1e-9:
                s.put('%s%d' % (c, k[latest_key]), '=%s%d' % (c, k[block_key]), fmt=F_M)
    for title, key, num, den, fmt, scale in (
            ('Operating margin, fifteen fiscal years', 'm15', 'oi15', 'rev15', F_PCT, None),
            ('Return on invested capital, fifteen fiscal years', 'r15', 'np15', 'ic15', F_PCT, None),
            ('Capital expenditure over revenue, fifteen fiscal years', 'c15', 'cx15', 'rev15', F_PCT, '-')):
        s.gap()
        s.sec(title)
        for j in range(15):
            back = 14 - j
            lab = 'Latest fiscal year' if back == 0 else ('1 year earlier' if back == 1 else '%d years earlier' % back)
            r = s.row('%s_%d' % (key, j), lab, '%', None, italic=True)
            for c in pc:
                if c == 'E' and key == 'r15':
                    s.v(c, r, '=' + HIST + '!$%s$%d' % (HC[j], H.k['roic']), fmt, italic=True)
                    continue
                n, d = '%s%d' % (c, k['%s_%d' % (num, j)]), '%s%d' % (c, k['%s_%d' % (den, j)])
                s.v(c, r, '=IF(AND(COUNT(%s)=1,COUNT(%s)=1),%s%s/%s,"n.a.")' % (n, d, '-' if scale else '', n, d), fmt, italic=True)
            s.v(med, r, '=MEDIAN(%s%d:%s%d)' % (pc[1], r, pc[-1], r), fmt, italic=True)
        if key == 'm15':
            # Revenue over the year before, where both years have a figure: a total typed in the wrong unit is a
            # thousandfold move that no margin test sees in a low-margin business.
            s.gap()
            s.sec('Revenue over the year before')
            for j in range(1, 15):
                back = 14 - j
                lab = 'Latest fiscal year' if back == 0 else ('1 year earlier' if back == 1 else '%d years earlier' % back)
                r = s.row('rg15_%d' % j, lab, 'x', None, italic=True)
                for c in pc:
                    a, z = '%s%d' % (c, k['rev15_%d' % j]), '%s%d' % (c, k['rev15_%d' % (j - 1)])
                    s.v(c, r, '=IF(AND(COUNT(%s)=1,COUNT(%s)=1),%s/%s,"n.a.")' % (a, z, a, z), F_S2C, italic=True)
        if key in ('m15', 'c15'):
            # Each year's move from the year before, only where both years have both figures, so a rival's
            # missing early year is never read as a move from nil.
            s.gap()
            s.sec('Move in %s from the year before, points' % ('operating margin' if key == 'm15' else 'capex over revenue'))
            for j in range(1, 15):
                back = 14 - j
                lab = 'Latest fiscal year' if back == 0 else ('1 year earlier' if back == 1 else '%d years earlier' % back)
                r = s.row('%s_mv%d' % (key, j), lab, '%', None, italic=True)
                for c in pc:
                    cells = ['%s%d' % (c, k['%s_%d' % (x, jj)]) for x in (num, den) for jj in (j, j - 1)]
                    s.v(c, r, '=IF(AND(%s),ABS(%s%d-%s%d),"n.a.")' % (
                        ','.join('COUNT(%s)=1' % x for x in cells), c, k['%s_%d' % (key, j)], c, k['%s_%d' % (key, j - 1)]),
                        F_PTS, italic=True)
    for c in pc:
        s.v(c, avg_row, '=AVERAGE(%s%d:%s%d)' % (c, k['r15_10'], c, k['r15_14']), F_PCT)
    s.v(med, avg_row, '=MEDIAN(%s%d:%s%d)' % (pc[1], avg_row, pc[-1], avg_row), F_PCT)
    market_block(b, s, subject, rivals, pc, med, signs)
    peers_tests(b, s, pc, med, signs)
    s.error_count()
    s.paper = 'letter'
    return s


def peer_gap_reason(rec, field):
    """The peer record's own reason for a missing figure, or a plain one."""
    fig = (rec.get('figures') or {}).get(field) or {}
    return fig.get('reason') or fig.get('status') or 'no figure in the peer record for %s' % field


def market_block(b, s, subject, rivals, pc, med, signs):
    H, I = b.s[HIST], b.s['Inputs']
    k = s.k
    when = (b.peers or {}).get('valuation_date')
    s.gap()
    s.sec('Market value at the close of %s' % _long_date(when))

    def mk(key, label, unit, fmt, field, subject_value, sign=1, note=None, cls=None, src='PM'):
        r = s.row(key, label, unit, src, note)
        s.v('E', r, subject_value, fmt)
        for c, rec in zip(pc[1:], rivals):
            v = (rec['figures'].get(field) or {}).get('value')
            if v is not None:
                s.v(c, r, sign * (v if unit == '$' else mm(v)), fmt)
            else:
                s.na(c, r, peer_gap_reason(rec, field))
        if cls:
            signs[cls].append(r)
        return r
    mk('mk_px', 'Share price', '$', F_PS, 'price', I.link('price'), cls='pos')
    mk('mk_sh', 'Shares outstanding', 'm shares', F_SH, 'shares_outstanding', I.link('sh_out'), cls='pos',
       note='Subject: the count the engine uses, from Inputs')
    mk('mk_ni', 'Net income to common, latest fiscal year', '$m', F_M, 'net_income', H.link('ni', 'S'))
    mk('mk_debt', 'Debt, including finance leases', '$m', F_M, 'debt', I.link('debt_all'), sign=-1, cls='neg',
       note='Subject: the bridge lines on Inputs')
    mk('mk_ol', 'Operating lease liabilities', '$m', F_M, 'operating_lease_liabilities',
       H.link('st_ol', 'S') if 'st_ol' in H.k else 0.0, sign=-1, cls='neg')
    mk('mk_cash', 'Cash and short-term investments', '$m', F_M, 'cash', I.link('cash_all'), cls='pos')
    mk('mk_min', 'Noncontrolling interests and preferred stock', '$m', F_M, 'noncontrolling_interests', I.link('claims_other'),
       sign=-1, cls='neg')
    for c, rec in zip(pc[1:], rivals):
        pref = (rec['figures'].get('preferred_stock') or {}).get('value')
        nci = (rec['figures'].get('noncontrolling_interests') or {}).get('value')
        if pref is None or nci is None:
            s.na(c, k['mk_min'], peer_gap_reason(rec, 'preferred_stock' if pref is None else 'noncontrolling_interests'))
        else:
            s.v(c, k['mk_min'], -mm(nci + pref), F_M)
    r = s.row('mk_net', 'Net of debt, leases, cash and other claims', '$m', None, None, bold=True)
    for c in pc:
        s.v(c, r, '=SUM(%s%d:%s%d)' % (c, k['mk_debt'], c, k['mk_min']), F_M, bold=True)
    s.total_border(r, 'E', pc[-1])
    r = s.row('mk_cap', 'Market value of equity', '$m')
    for c in pc:
        s.v(c, r, '=%s%d*%s%d' % (c, k['mk_px'], c, k['mk_sh']), F_M)
    r = s.row('mk_ev', 'Enterprise value', '$m', None, 'Market value of equity less the net of the claims above', bold=True)
    for c in pc:
        s.v(c, r, '=%s%d-%s%d' % (c, k['mk_cap'], c, k['mk_net']), F_M, bold=True)
    s.total_border(r, 'E', pc[-1], key_output=True)
    for key, label, field, f in (
            ('mk_pe', 'Market value over net income', 'price_to_earnings', '=%(c)s%(cap)d/%(c)s%(ni)d'),
            ('mk_ee', 'Enterprise value over operating income', 'ev_to_operating_income', '=%(c)s%(ev)d/%(c)s%(oi)d'),
            ('mk_ea', 'The same before one-off charges', 'ev_to_operating_income_before_one_time_items',
             '=%(c)s%(ev)d/(%(c)s%(oi)d-%(c)s%(chg)d)'),
            ('mk_es', 'Enterprise value over revenue', 'ev_to_sales', '=%(c)s%(ev)d/%(c)s%(rev)d'),
            ('mk_ei', 'Enterprise value over invested capital', 'ev_to_average_invested_capital', '=%(c)s%(ev)d/%(c)s%(ic)d')):
        r = s.row(key, label, 'x')
        excluded = []
        for c, rec in zip(pc, [subject] + rivals):
            # Preserve the peer pull's exclusions from its median and the P/E bounds.
            reading = ((rec.get('multiples') or {}).get(field) or {})
            if rec is not subject and reading.get('status') == 'n.m.':
                s.v(c, r, 'n.m.', F_TXT, h='right')
                excluded.append('%s: %s' % (rec['ticker'], reading.get('reason') or 'Not meaningful.'))
                continue
            s.v(c, r, f % dict(c=c, cap=k['mk_cap'], ni=k['mk_ni'], ev=k['mk_ev'], oi=k['oi'], chg=k['chg'], rev=k['rev'],
                               ic=k['ic_avg']), F_X)
        if excluded:
            s.note(r, 'Excluded from the median. ' + ' '.join(excluded))
        # A missing price for every rival leaves no numeric multiple for MEDIAN.
        row = '%s%d:%s%d' % (pc[1], r, pc[-1], r)
        s.v(med, r, '=IF(COUNT(%s)>0,MEDIAN(%s),"n.a.")' % (row, row), F_X)


def peers_tests(b, s, pc, med, signs):
    I = b.s['Inputs']
    k = s.k
    s.gap()
    s.sec('Tests of the typed figures, read by the Checks sheet')
    s.one('pe_lo', 'Bound: lowest price over earnings', 'x', None, I.link('b_pe_lo'), F_X)
    s.one('pe_hi', 'Bound: highest price over earnings', 'x', None, I.link('b_pe_hi'), F_X)
    s.one('cx_b', 'Bound: largest move in capex over revenue', '%', None, I.link('b_cx'), F_PTS)
    s.one('mg_b', 'Bound: largest move in operating margin', '%', None, I.link('b_mg'), F_PTS)
    last = pc[-1]
    parts = ['MIN(E%d:%s%d)>=0' % (r, last, r) for r in sorted(set(signs['pos']))] + \
            ['MAX(E%d:%s%d)<=0' % (r, last, r) for r in sorted(set(signs['neg']))]
    s.one('mk_ok', 'Typed rows whose signs follow the convention', 'count', None,
          '=' + '+'.join('IF(%s,1,0)' % p for p in parts), F_CNT,
          note='Revenue, price, shares, cash and capital positive; capex, charges and claims negative')
    s.one('mk_of', 'Typed rows tested for sign', 'count', None,
          '=COUNTA(%s)' % ','.join('B%d' % r for r in sorted(set(signs['pos'] + signs['neg']))), F_CNT)
    pe = 'E%d:%s%d' % (k['mk_pe'], last, k['mk_pe'])
    s.one('pe_out', 'Price over earnings outside the bounds', 'count', None,
          '=COUNTIF(%s,"<"&E%d)+COUNTIF(%s,">"&E%d)' % (pe, k['pe_lo'], pe, k['pe_hi']), F_CNT,
          note='Catches a price or a share count typed in the wrong unit; a loss-making rival is excluded by the bound')
    s.one('cx_steps', 'Moves in capex over revenue beyond the bound', 'count', None,
          '=COUNTIF(E%d:%s%d,">"&E%d)' % (k['c15_mv1'], last, k['c15_mv14'], k['cx_b']),
          F_CNT, note='Fifteen years for every company; catches a slipped decimal')
    s.one('rg_lo', 'Bound: lowest revenue over the year before', 'x', None, I.link('b_rg_lo'), F_S2C)
    s.one('rg_hi', 'Bound: highest revenue over the year before', 'x', None, I.link('b_rg_hi'), F_S2C)
    s.one('rg_steps', 'Years of revenue outside those bounds', 'count', None,
          '=COUNTIF(E%d:%s%d,"<"&E%d)+COUNTIF(E%d:%s%d,">"&E%d)' % (k['rg15_1'], last, k['rg15_14'], k['rg_lo'],
                                                                   k['rg15_1'], last, k['rg15_14'], k['rg_hi']), F_CNT,
          note='Catches a revenue total typed in the wrong unit')
    s.one('mg_steps', 'Moves in operating margin beyond the bound', 'count', None,
          '=COUNTIF(E%d:%s%d,">"&E%d)' % (k['m15_mv1'], last, k['m15_mv14'], k['mg_b']),
          F_CNT)
