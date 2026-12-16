"""Inputs, WACC, DCF, Cases and Sensitivity sheets of the valuation workbook (see workbook.py).

The projection on DCF and on every full block of Cases is the engine's ``_project``
written as formulas: growth and EBIT margins for the explicit years, steady-state
years at terminal growth and the final margin (funding the following year's growth,
the first also its own a year late with a year's return), cash taxes on positive EBIT
only, reinvestment at each year's sales-to-capital, a valuation-date stub that counts
only the unexpired part of year one and discounts every flow from the valuation date,
the rate held for the early years and moved in equal steps to the terminal rate, and
a continuing value of NOPAT x (1 - g / return on new capital) / (r - g), where NOPAT is
at the terminal tax rate and adds net R&D investment (R&D less six-year straight-line
amortization at terminal growth). A competitive-advantage period longer than ten
years adds a second band of ten years under the first.
"""
from __future__ import annotations

import math
import re

from . import operating, valuation
from .workbook import (HIST, F_CNT, F_DATE, F_DF, F_FYA, F_FYE, F_M, F_MON, F_PCT, F_PER, F_PS, F_PTS, F_RATE,
                       F_S2C, F_SH, F_TXT, F_X, F_BETA, MED, SCENARIOS, SWITCH_FILL, THIN, TIME_W, STD_W, YC,
                       Sheet, WorkbookError, L, col, day, mm)
from .workbook_cases import GROWTH_RULES, NAME, RATE_METHODS, RETURN_RULES, RND_RULES, SCN, monitoring_label, moved, pct
from .xlsx import Border, DataValidation

SCN_ROW = {'bear': 0, 'base': 1, 'bull': 2}
ILLUSTRATION = 'Workbook illustration: the engine publishes no figure for this case, so no engine test'
# The range the engine searches for a margin added in every year (valuation._price_requirements), when the run
# does not report it.
MARGIN_SHIFT_RANGE = (-0.30, 0.45)
EXT = [L(7 + i) for i in range(10)]          # band 2 (years 11 to 20) uses the same columns G..P


def _abs(r, c='E'):
    return '$%s$%d' % (c, r)


# ================================================================ Inputs
def build_inputs(b):
    run = b.run
    plan, defs = run.plan, run.definitions
    H = b.s[HIST]
    s = Sheet(b, 'Inputs', 'Inputs', TIME_W, 'F8', 'R', 'R', 7)
    b.s['Inputs'] = s
    s.paper = 'legal'
    k = s.k
    s.put('B6', 'Fiscal year', bold=True)
    s.put('F6', '=%s!$S$6' % HIST, fmt=F_FYA, bold=True)
    for i, c in enumerate(YC):
        s.put('%s6' % c, '=%s6+1' % L(6 + i), fmt=F_FYE, bold=True)
    s.put('Q6', 'Terminal', bold=True, h='right')
    s.put('R6', 'Notes', bold=True)
    s.put('B7', 'Period length')
    s.put('C7', 'years', h='center')
    s.border(7, 2, col('Q'), bottom=THIN)
    # Forecast year numbers, nil for the base year: the register's weights by year, which no input moves.
    s.put('B8', 'Forecast year number')
    s.put('C8', 'count', h='center')
    for c in ['F'] + list(YC):
        s.put('%s8' % c, '=%s$6-$F$6' % c, fmt=F_CNT)
    s.r = 9
    s.sec('Scenario and dates')
    r = s.one('switch', 'Scenario in use', None, 'MC', 'Base', F_TXT, kind='in', note='Choose from the list. Save the file on Base.')
    assert r == 10
    sw = s.ws['E10']
    sw.fill = SWITCH_FILL
    sw.border = Border(top=MED, bottom=MED, left=MED, right=MED)
    s.row('scn_no', 'Number of the scenario in use', 'count')
    s.row('is_base', 'Scenario in use is Base (1 = yes)', 'count')
    timing = run.plan.get('valuation_timing')
    r = s.one('val_date', 'Valuation date', 'date', 'HA', day(plan.get('valuation_date')), F_DATE)
    assert r == 13
    when = ((plan.get('input_dates') or {}).get('market_price') or {}).get('observed_at')
    s.one('px_date', 'Market price date', 'date', 'S1', day(when) if when else day(plan.get('valuation_date')), F_DATE)
    s.one('built', 'Model built', 'date', 'MC', b.built, F_DATE)
    s.one('pv_rule', 'Present value taken at', None, 'HA',
          'The valuation date' if timing else 'The base-year end', F_TXT, kind='in',
          note='The engine discounts from the valuation date when the run states a valuation-date stub')
    s.row('pv_rule_no', 'Number of that choice', 'count')
    s.row('pv_date', 'Date the present value is taken', 'date')
    r = s.row('fy_end', 'Fiscal year end', 'date', None, 'One year after the one before, as the engine counts the year')
    s.put('F%d' % r, '=%s!$S$%d' % (HIST, H.k['fy_end']), fmt=F_MON)
    for i, c in enumerate(YC):
        p = L(6 + i)
        s.put('%s%d' % (c, r), '=DATE(YEAR(%s%d)+1,MONTH(%s%d),MIN(DAY(%s%d),DAY(DATE(YEAR(%s%d)+1,MONTH(%s%d)+1,0))))' % (
            p, r, p, r, p, r, p, r, p, r), fmt=F_MON)
    # Row 7: year 1 counts the part after the present-value date, uncapped, so a stale date fails the check.
    s.put('G7', '=(G%d-%s)/(G%d-F%d)' % (r, s.ref('pv_date'), r, r), fmt=F_PER)
    for i, c in enumerate(YC[1:]):
        p = YC[i]
        s.put('%s7' % c, '=(%s%d-MAX(%s,%s%d))/(%s%d-%s%d)' % (c, r, s.ref('pv_date'), p, r, c, r, p, r), fmt=F_PER)
    s.note(7, 'Year 1 counts the part of the year after the valuation date and is not capped; later years are whole')
    s.one('days', 'Days in the first forecast year', 'days', None, '=G%d-F%d' % (r, r), F_CNT,
          note='From the dates, so a leap year counts 366 days as the engine does')
    s.one('stub_ok', 'Year 1 period is above 0 and at most 1 (1 = yes)', 'count', None, '=IF(AND(G7>0,G7<=1),1,0)', F_CNT)
    s.one('per_sum', 'Period lengths of the ten years, summed', 'years', None, '=SUM(G7:P7)', '0.000000_)',
          note='Compared on Checks with the same sum on DCF')
    s.gap()

    s.sec('From the reported history')
    s.one('base_rev', 'Revenue, base year', '$m', None, H.link('rev', 'S'), F_M, column='F')
    # No consolidated operating income line: History has no base-year figure to link, so nothing here divides it.
    if not getattr(b, 'oi_none', False):
        s.one('base_oi', 'Operating income, base year', '$m', None, H.link('opinc', 'S'), F_M, column='F')
        s.one('base_opm', 'Operating margin, base year', '%', None, '=F%d/F%d' % (k['base_oi'], k['base_rev']), F_PCT, column='F',
              italic=True)
    if getattr(b, 'hist_margin', True):
        best_note = ('Segment operating earnings over revenue; the filing reports no consolidated operating income'
                     if getattr(b, 'oi_none', False) else None)
        s.one('best', 'Highest operating margin, fifteen fiscal years', '%', None, H.link('best_margin'), F_PCT, column='F',
              note=best_note)
    s.one('base_gm', 'Gross margin, base year', '%', None, H.link('gm', 'S'), F_PCT, column='F')
    s.one('base_ox', 'Operating expenses over revenue, base year', '%', None, H.link('opexr', 'S'), F_PCT, column='F')
    if getattr(b, 'hist_peak5_ok', True):
        s.one('hist_peak5', 'Highest operating margin, last five fiscal years', '%', None, H.link('peak5', 'S'), F_PCT, column='F',
              note=('Segment operating earnings over revenue; the filing reports no consolidated operating income'
                    if getattr(b, 'oi_none', False) else None))
    if getattr(b, 'roic_med_ok', True):
        s.one('hist_med', 'Median return on invested capital, last five years', '%', None, H.link('roic_med', 'S'), F_PCT, column='F')
    cpr = plan.get('cost_path_reference') or {}
    trr = plan.get('terminal_return_reference') or {}
    if cpr.get('max_operating_margin') is not None and 'hist_peak5' not in k:
        # The run states a peak, History has no operating margin to set it against: Checks says so.
        s.one('peak_run', 'Reported peak operating margin the run uses', '%', 'HA', cpr['max_operating_margin'], F_PCT,
              note='History has no operating margin for this filer; Checks does not compare it')
    elif cpr.get('max_operating_margin') is not None:
        ttm = (cpr.get('latest_run_rate') or {}).get('operating_margin')
        if ttm is not None:
            s.one('ttm', 'Operating margin, latest twelve months', '%', 'HA', ttm, F_PCT,
                  note=(cpr.get('latest_run_rate') or {}).get('label', 'The run\'s latest twelve months'))
        s.one('peak_run', 'Reported peak operating margin the run uses', '%', 'HA', cpr['max_operating_margin'], F_PCT,
              note='The last five fiscal years; Checks compares it with History')
        s.one('peak_calc', 'The same from History', '%', None, '=F%d' % k['hist_peak5'], F_PCT)
        if 'ttm' in k:
            s.one('peak_ceil', 'Peak behind the base and bull margin ceilings', '%', None,
                  '=MAX(E%d,E%d)' % (k['peak_calc'], k['ttm']), F_PCT,
                  note='The higher of the five-year peak and the latest twelve months')
    if trr.get('median_return_on_capital') is not None:
        s.one('med_run', 'Median return on invested capital the run uses', '%', 'HA', trr['median_return_on_capital'], F_PCT,
              note='Used only by the earlier house rule; Checks compares it with History')
    s.gap()

    # ---------------------------------------------------------------- the forecast drivers
    om = run.operating
    for key, title, unit, fmt in (('g', 'Revenue growth', '%', F_PCT), ('m', 'EBIT margin', '%', F_PCT),
                                  ('s', 'Sales per $1 of new capital', 'x', F_S2C),
                                  ('d', 'R&D share of revenue, added back after the forecast', '%', F_PCT)):
        s.sec(title)
        for sk, nm in SCENARIOS:
            j = SCN_ROW[sk]
            s.row('%s%d' % (key, j), nm, unit, 'HA' if (key in ('s',) or (om is None and key in ('g', 'm'))) else None)
        s.series(key, 'In use', unit, None, YC, lambda c, i, key=key: '=INDEX(%s%d:%s%d,%s)' % (
            c, k[key + '0'], c, k[key + '2'], s.ref('scn_no')), fmt)
        s.gap()
    sw_list = '$B$%d:$B$%d' % (k['g0'], k['g2'])
    dv = DataValidation(type='list', formula1=sw_list, allow_blank=False, showErrorMessage=True, errorTitle='Scenario',
                        error='Choose a scenario from the list')
    s.ws.add_data_validation(dv)
    dv.add('E10')
    s.put('E%d' % k['scn_no'], '=MATCH(E10,%s,0)' % sw_list, fmt=F_CNT)
    s.put('E%d' % k['is_base'], '=IF(E10=$B$%d,1,0)' % k['g1'], fmt=F_CNT)
    # Ramps of sales-to-capital: first-year ratio, target and the year it is reached.
    ramps = {}
    s.sec('Sales-to-capital paths that move in a straight line')
    hr = s.header_row('Path', ['First year', 'Ratio reached', 'Year reached'], height=26)
    s.units_row(['x', 'x', 'years'])
    for sk, nm in SCENARIOS:
        spec = plan['scenarios'][sk].get('sales_to_capital')
        if isinstance(spec, dict):
            r = s.row('ramp_' + sk, nm, None, 'HA')
            s.v('E', r, spec['year1'], F_S2C)
            s.v('F', r, spec.get('target', spec['year1']), F_S2C)
            s.v('G', r, spec.get('target_year', 10), F_CNT)
            ramps[sk] = r
    for p in b.cases['s2c_paths']:
        if p['kind'] == 'counterfactual' and isinstance(p.get('spec'), dict):
            spec = p['spec']
            r = s.row('ramp_' + p['key'], p['label'], None, 'HA')
            s.v('E', r, spec['year1'], F_S2C)
            s.v('F', r, spec.get('target', spec['year1']), F_S2C)
            s.v('G', r, spec.get('target_year', 10), F_CNT)
            ramps[p['key']] = r
    if not ramps:
        s.row(None, 'None: every path is a ratio for each year or one ratio held')
    s.gap()

    def ramp_formula(r):
        return lambda c, i: '=IF($G$%d=1,$F$%d,$E$%d+($F$%d-$E$%d)*MIN(%s$6-$F$6-1,$G$%d-1)/($G$%d-1))' % (
            r, r, r, r, r, c, r, r)
    for sk, nm in SCENARIOS:
        j = SCN_ROW[sk]
        r = k['s%d' % j]
        spec = plan['scenarios'][sk].get('sales_to_capital')
        if sk in ramps:
            for i, c in enumerate(YC):
                s.v(c, r, ramp_formula(ramps[sk])(c, i), F_S2C)
        elif isinstance(spec, list):
            for c, v in zip(YC, spec):
                s.v(c, r, v, F_S2C)
        else:
            s.v('E', r, spec, F_S2C)
            for c in YC:
                s.v(c, r, '=$E$%d' % r, F_S2C)
    # Tax and the settings after the forecast, by scenario.
    s.sec('Tax and the rules after the forecast, by scenario')
    s.header_row('Scenario', ['Tax rate', 'Tax rate after the forecast', 'Growth after the forecast', 'Stated growth',
                              'Return on new capital', 'Fixed return', 'R&D after the forecast'], height=39)
    s.units_row(['%', '%', None, '%', None, '%', None])
    for sk, nm in SCENARIOS:
        j = SCN_ROW[sk]
        d = defs[sk]
        r = s.row('set%d' % j, nm, None, 'HA')
        s.v('E', r, d['tax_rate'], F_PCT)
        if 'terminal_tax_rate' in d:
            s.v('F', r, d['terminal_tax_rate'], F_PCT)
        else:
            s.v('F', r, '=E%d' % r, F_PCT)
        s.v('G', r, b.cases['house_growth_rule'][sk], F_TXT, kind='in', wrap=True)
        if d.get('terminal_growth_source') != 'risk_free_rate':
            s.v('H', r, d['terminal_growth'], F_RATE)
        s.v('I', r, RETURN_RULES[0] if d.get('terminal_roic_follows_rate') else RETURN_RULES[1], F_TXT, kind='in', wrap=True)
        if not d.get('terminal_roic_follows_rate'):
            s.v('J', r, d['terminal_roic'], F_RATE)
        s.v('K', r, RND_RULES[0] if d.get('rnd_share_path') else RND_RULES[1], F_TXT, kind='in', wrap=True)
        s.ws.row_dimensions[r].height = 26
        k['t%d' % j] = r
    r = s.row('set', 'In use')
    for c, fmt in zip('EFGHIJK', [F_PCT, F_PCT, F_TXT, F_RATE, F_TXT, F_RATE, F_TXT]):
        s.v(c, r, '=INDEX(%s%d:%s%d,%s)' % (c, k['set0'], c, k['set2'], s.ref('scn_no')), fmt, wrap=fmt == F_TXT)
    s.ws.row_dimensions[r].height = 26
    k['t'] = r
    s.gap()

    rules_block(b, s)
    build_operating(b, s)
    if b.extras.get('input_blocks'):
        from .workbook_data import extras_rows
        extras_rows(b, s, None, None, blocks=b.extras['input_blocks'], cols=YC)
    alternative_paths(b, s)
    cost_of_capital(b, s)
    bridge_inputs(b, s)
    month_links(b, s)
    engine_figures(b, s)
    settings_block(b, s)
    case_tables(b, s)
    if b.extras.get('input_blocks_late'):
        # Rows that read the case table (engine values of the extras cases, arranged as the report shows them).
        from .workbook_data import extras_rows
        extras_rows(b, s, None, None, blocks=b.extras['input_blocks_late'], cols=YC)
    bounds_block(b, s)
    s.error_count()
    return s


def rules_block(b, s):
    """The options each rule offers, as label cells that every list and MATCH refers to (rule 5.5)."""
    k = s.k
    s.sec('Options each rule offers')
    groups = [('rate_methods', 'Discount rate', RATE_METHODS), ('growth_rules', 'Growth after the forecast', GROWTH_RULES),
              ('return_rules', 'Return on new capital after the forecast', RETURN_RULES),
              ('rnd_rules', 'R&D after the forecast', RND_RULES),
              ('pv_rules', 'Present value taken at', ('The valuation date', 'The base-year end')),
              ('term_rules', 'Rate path', ('Glide to the market rate', 'One rate'))]
    b.rule_ranges = {}
    for key, title, options in groups:
        first = s.r
        for i, opt in enumerate(options):
            s.row('%s_%d' % (key, i), opt, None, None, title if i == 0 else None)
        b.rule_ranges[key] = '$B$%d:$B$%d' % (first, s.r - 1)
    s.gap()
    for key, cells in (('growth_rules', 'G%d:G%d' % (k['set0'], k['set2'])), ('return_rules', 'I%d:I%d' % (k['set0'], k['set2'])),
                       ('rnd_rules', 'K%d:K%d' % (k['set0'], k['set2'])), ('pv_rules', 'E%d' % k['pv_rule'])):
        dv = DataValidation(type='list', formula1=b.rule_ranges[key], allow_blank=False, showErrorMessage=True,
                            errorTitle='Rule', error='Choose from the list')
        s.ws.add_data_validation(dv)
        dv.add(cells)
    s.put('E%d' % k['pv_rule_no'], '=MATCH(E%d,%s,0)' % (k['pv_rule'], b.rule_ranges['pv_rules']), fmt=F_CNT)
    s.put('E%d' % k['pv_date'], '=CHOOSE(E%d,E%d,F%d)' % (k['pv_rule_no'], k['val_date'], k['fy_end']), fmt=F_DATE)


def build_operating(b, s):
    """The run's operating model by component, or the run's own growth and margin paths (no components)."""
    run = b.run
    om, plan = run.operating, run.plan
    k = s.k
    if om is None:
        for sk, nm in SCENARIOS:
            j = SCN_ROW[sk]
            d = run.definitions[sk]
            for c, g, m in zip(YC, d['growth_rates'], d['ebit_margins']):
                s.v(c, k['g%d' % j], g, F_PCT)
                s.v(c, k['m%d' % j], m, F_PCT)
            rnd_typed(s, run, sk, j)
        b.components = None
        return
    model = plan['operating_model']
    comps = model['components']
    mode = model['earnings_mode']
    b.components = comps
    extras = b.extras.get('component_history') or {}
    s.sec('The run\'s base-year revenue by component')
    for q, comp in enumerate(comps):
        s.one('sb%d' % q, 'Run\'s base-year revenue: %s' % comp_label(b, comp['name']), '$m', _src(comp.get('source_refs')),
              mm(comp['base_revenue']), F_M, column='F')
    r = s.one('sb_sum', 'Run\'s base-year revenue, all components', '$m', None,
              '=SUM(F%d:F%d)' % (k['sb0'], k['sb%d' % (len(comps) - 1)]), F_M, column='F', bold=True,
              note='Checks compares it with reported revenue')
    s.total_border(r, 'F', 'F')
    s.gap()
    expenses = list(model['scenarios']['base'].get('expenses', {}).keys()) if mode == 'gross_profit_less_expenses' else []
    b.expense_names = expenses
    for sk, nm in SCENARIOS:
        j = SCN_ROW[sk]
        sc = model['scenarios'][sk]
        s.sec('The run\'s forecast by component: %s scenario' % nm.lower())
        for q, comp in enumerate(comps):
            s.series('sg%d_%d' % (j, q), '%s: %s, growth' % (nm, comp_label(b, comp['name'])), '%', 'HA', YC,
                     sc['components'][comp['name']]['growth_rates'], F_PCT)
        if mode == 'gross_profit_less_expenses':
            for q, comp in enumerate(comps):
                r = s.series('sm%d_%d' % (j, q), '%s: %s, gross margin' % (nm, comp_label(b, comp['name'])), '%', 'HA', YC,
                             sc['components'][comp['name']]['gross_margins'], F_PCT)
                hkey = extras.get(comp['name'])
                if hkey and hkey in b.s[HIST].k:
                    s.v('F', r, b.s[HIST].link(hkey, 'S'), F_PCT)
            for e, name in enumerate(expenses):
                s.series('sx%d_%d' % (j, e), '%s: %s' % (nm, expense_label(name)), '$m', 'HA', YC,
                         [-mm(v) for v in sc['expenses'][name]], F_M, note='Costs, so negative' if (j, e) == (0, 0) else None)
        for q, comp in enumerate(comps):
            r = s.series('sr%d_%d' % (j, q), '%s: %s, revenue' % (nm, comp_label(b, comp['name'])), '$m', None, YC,
                         lambda c, i, j=j, q=q: '=%s{r}*(1+%s%d)' % (L(6 + i), c, k['sg%d_%d' % (j, q)]), F_M)
            s.v('F', r, '=F%d' % k['sb%d' % q], F_M)
        last = len(comps) - 1
        r = s.series('st%d' % j, nm + ': revenue', '$m', None, ['F'] + YC,
                     lambda c, i, j=j: '=SUM(%s%d:%s%d)' % (c, k['sr%d_0' % j], c, k['sr%d_%d' % (j, last)]), F_M, bold=True)
        s.total_border(r, 'F', 'P')
        for i, c in enumerate(YC):
            s.put('%s%d' % (c, k['g%d' % j]), '=%s%d/%s%d-1' % (c, k['st%d' % j], L(6 + i), k['st%d' % j]), fmt=F_PCT)
        if mode == 'gross_profit_less_expenses':
            r = s.series('gp%d' % j, nm + ': gross profit', '$m', None, YC, lambda c, i, j=j: '=SUMPRODUCT(%s%d:%s%d,%s%d:%s%d)' % (
                c, k['sr%d_0' % j], c, k['sr%d_%d' % (j, last)], c, k['sm%d_0' % j], c, k['sm%d_%d' % (j, last)]), F_M)
            ne = len(expenses) - 1
            r = s.series('sx%d' % j, nm + ': operating expenses', '$m', None, YC, lambda c, i, j=j: '=SUM(%s%d:%s%d)' % (
                c, k['sx%d_0' % j], c, k['sx%d_%d' % (j, ne)]), F_M, bold=True)
            s.total_border(r, 'G', 'P')
            s.series('eb%d' % j, nm + ': EBIT', '$m', None, YC, lambda c, i, j=j: '=%s%d+%s%d' % (
                c, k['gp%d' % j], c, k['sx%d' % j]), F_M)
            s.series('bg%d' % j, nm + ': gross margin', '%', None, YC, lambda c, i, j=j: '=%s%d/%s%d' % (
                c, k['gp%d' % j], c, k['st%d' % j]), F_PCT, italic=True)
            r = s.series('bx%d' % j, nm + ': operating expenses / revenue', '%', None, YC, lambda c, i, j=j: '=-%s%d/%s%d' % (
                c, k['sx%d' % j], c, k['st%d' % j]), F_PCT, italic=True,
                note='Costs are typed in dollars, as the engine holds them: a revenue what-if keeps them fixed' if j == 0 else None)
            s.v('F', r, '=F%d' % k['base_ox'], F_PCT, italic=True)
            for e, name in enumerate(expenses):
                s.series('sxr%d_%d' % (j, e), '%s: %s / revenue' % (nm, expense_label(name)), '%', None, YC,
                         lambda c, i, j=j, e=e: '=-%s%d/%s%d' % (c, k['sx%d_%d' % (j, e)], c, k['st%d' % j]), F_PCT, italic=True)
            for c in YC:
                s.put('%s%d' % (c, k['m%d' % j]), '=%s%d/%s%d' % (c, k['eb%d' % j], c, k['st%d' % j]), fmt=F_PCT)
            if 'research_and_development' in expenses and run.definitions[sk].get('rnd_follows_plan'):
                e = expenses.index('research_and_development')
                for c in YC:
                    s.put('%s%d' % (c, k['d%d' % j]), '=-%s%d/%s%d' % (c, k['sx%d_%d' % (j, e)], c, k['st%d' % j]), fmt=F_PCT)
            else:
                rnd_typed(s, run, sk, j)
        else:
            for c, m in zip(YC, run.definitions[sk]['ebit_margins']):
                s.v(c, k['m%d' % j], m, F_PCT)
            put_src(s, k['m%d' % j], 'HA')
            rnd_typed(s, run, sk, j)
        s.gap()
    s.series('rev10_use', 'Year-ten revenue, component build, in use', '$m', None, ['P'],
             lambda c, i: '=CHOOSE(%s,P%d,P%d,P%d)' % (s.ref('scn_no'), k['st0'], k['st1'], k['st2']), F_M,
             note='Checks compares it with the DCF sheet')
    margin_bridge(b, s)


def rnd_typed(s, run, sk, j):
    k = s.k
    path = run.definitions[sk].get('rnd_share_path')
    r = k['d%d' % j]
    if path:
        for c, v in zip(YC, path):
            s.v(c, r, v, F_PCT)
        put_src(s, r, 'HA')
    else:
        s.v('E', r, 0.0, F_PCT)
        for c in YC:
            s.v(c, r, '=$E$%d' % r, F_PCT)
        put_src(s, r, 'HA')
        if j == 0:
            s.note(r, 'No R&D share in the run for this scenario, so nothing is added back')


def put_src(s, r, sid):
    s.put('D%d' % r, sid, h='center')
    s.b.cite(sid)


def _src(refs):
    for ref in refs or []:
        if isinstance(ref, str) and ref.startswith('S'):
            return ref
    return 'HA'


def comp_label(b, name):
    names = b.extras.get('component_names') or {}
    if name in names:
        return names[name]
    from .workbook_cases import plain
    return plain(name)


def expense_label(name):
    return {'selling_general_administrative': 'selling, general and administrative expenses',
            'research_and_development': 'research and development'}.get(name, name.replace('_', ' '))


def margin_bridge(b, s):
    """The base case's added operating profit by source, where the extras give the base-year component margins."""
    spec = b.extras.get('margin_bridge')
    if not spec or b.components is None:
        return
    k = s.k
    s.sec(spec.get('title', 'Base case in the last forecast year against the base-year margins'))
    LC = 'P'
    lines = []
    for line in spec['lines']:
        f = line['formula']
        f = f.replace('{P}', LC)
        import re as _re
        f = _re.sub(r'\[([a-z0-9_]+)\]', lambda m: '%d' % k[m.group(1)], f)
        r = s.one(line['key'], line['label'], '$m', None, f, F_M, note=line.get('note'), bold=line.get('bold', False))
        if line.get('total'):
            s.total_border(r, 'E', 'E')
        lines.append(r)


def alternative_paths(b, s):
    """Forecast paths only alternative cases use: the counterfactual forecasts, the solved constant growth,
    the base margin capped at the reported peak, and sales-to-capital held at one ratio."""
    run, plan = b.run, b.run.plan
    k = s.k
    cat = b.cases
    om = run.operating
    model = plan.get('operating_model')
    comps = b.components
    alts = [p for kind in ('growth', 'margin', 's2c') for p in cat[kind + '_paths'] if p['kind'] != 'scenario']
    if not alts:
        return
    s.sec('Forecast paths that only the alternative cases use')
    b.path_rows = {'growth': {}, 'margin': {}, 'rnd': {}, 's2c': {}}
    for sk, nm in SCENARIOS:
        j = SCN_ROW[sk]
        b.path_rows['growth'][sk] = k['g%d' % j]
        b.path_rows['margin'][sk] = k['m%d' % j]
        b.path_rows['rnd'][sk] = k['d%d' % j]
        b.path_rows['s2c'][sk] = k['s%d' % j]
    done = set()
    for name, over in (plan.get('counterfactuals') or {}).items():
        key = 'cf:' + name
        if not any(p['key'] == key for p in alts):
            continue
        label = 'Alternative: ' + _plain(name)
        if 'operating_overrides' in over and comps:
            ops = over['operating_overrides']
            j = 1
            mode = model['earnings_mode']
            s.row(None, label + ', its forecast by component')
            pre = 'cf%d' % len(done)
            for q, comp in enumerate(comps):
                o = (ops.get('components') or {}).get(comp['name'], {})
                if 'growth_rates' in o:
                    s.series('%s_g%d' % (pre, q), '%s: growth' % comp_label(b, comp['name']), '%', 'HA', YC, o['growth_rates'], F_PCT)
                else:
                    s.series('%s_g%d' % (pre, q), '%s: growth, as the base case' % comp_label(b, comp['name']), '%', None, YC,
                             lambda c, i, q=q: '=%s%d' % (c, k['sg1_%d' % q]), F_PCT)
            if mode == 'gross_profit_less_expenses':
                for q, comp in enumerate(comps):
                    o = (ops.get('components') or {}).get(comp['name'], {})
                    if 'gross_margins' in o:
                        s.series('%s_m%d' % (pre, q), '%s: gross margin' % comp_label(b, comp['name']), '%', 'HA', YC,
                                 o['gross_margins'], F_PCT)
                    else:
                        s.series('%s_m%d' % (pre, q), '%s: gross margin, as the base case' % comp_label(b, comp['name']), '%',
                                 None, YC, lambda c, i, q=q: '=%s%d' % (c, k['sm1_%d' % q]), F_PCT)
                # Keep percentage inputs outside the contiguous dollar subtotal. The sxr prefix
                # also includes these paths in the workbook's expense-ratio checks.
                shares = ops.get('expense_shares') or {}
                ratio_rows = {}
                for e, ename in enumerate(b.expense_names):
                    if ename in shares:
                        path = operating._cost_shares(shares[ename], len(YC), 'operating_overrides.expense_shares.' + ename)
                        ratio_rows[e] = s.series('sxr_%s_%d' % (pre, e), expense_label(ename).capitalize() + ' / revenue',
                                                 '%', 'HA', YC, path, F_RATE)
                for e, ename in enumerate(b.expense_names):
                    o = (ops.get('expenses') or {}).get(ename)
                    if e in ratio_rows:
                        s.row('%s_x%d' % (pre, e), expense_label(ename).capitalize(), '$m')
                    elif o is not None:
                        s.series('%s_x%d' % (pre, e), expense_label(ename).capitalize(), '$m', 'HA', YC, [-mm(v) for v in o], F_M)
                    else:
                        s.series('%s_x%d' % (pre, e), expense_label(ename).capitalize() + ', as the base case', '$m', None, YC,
                                 lambda c, i, e=e: '=%s%d' % (c, k['sx1_%d' % e]), F_M)
            for q, comp in enumerate(comps):
                r = s.series('%s_r%d' % (pre, q), '%s: revenue' % comp_label(b, comp['name']), '$m', None, YC,
                             lambda c, i, q=q: '=%s{r}*(1+%s%d)' % (L(6 + i), c, k['%s_g%d' % (pre, q)]), F_M)
                s.v('F', r, '=F%d' % k['sb%d' % q], F_M)
            last = len(comps) - 1
            r = s.series('%s_rev' % pre, 'Revenue', '$m', None, ['F'] + YC, lambda c, i: '=SUM(%s%d:%s%d)' % (
                c, k['%s_r0' % pre], c, k['%s_r%d' % (pre, last)]), F_M, bold=True)
            s.total_border(r, 'F', 'P')
            if mode == 'gross_profit_less_expenses':
                for e, ratio in ratio_rows.items():
                    for c in YC:
                        s.v(c, k['%s_x%d' % (pre, e)], '=-%s%d*%s%d' % (c, ratio, c, k['%s_rev' % pre]), F_M)
                s.series('%s_gp' % pre, 'Gross profit', '$m', None, YC, lambda c, i: '=SUMPRODUCT(%s%d:%s%d,%s%d:%s%d)' % (
                    c, k['%s_r0' % pre], c, k['%s_r%d' % (pre, last)], c, k['%s_m0' % pre], c, k['%s_m%d' % (pre, last)]), F_M)
                ne = len(b.expense_names) - 1
                r = s.series('%s_x' % pre, 'Operating expenses', '$m', None, YC, lambda c, i: '=SUM(%s%d:%s%d)' % (
                    c, k['%s_x0' % pre], c, k['%s_x%d' % (pre, ne)]), F_M, bold=True)
                s.total_border(r, 'G', 'P')
            s.series('%s_gw' % pre, label + ': revenue growth', '%', None, YC, lambda c, i: '=%s%d/%s%d-1' % (
                c, k['%s_rev' % pre], L(6 + i), k['%s_rev' % pre]), F_PCT)
            b.path_rows['growth'][key] = k['%s_gw' % pre]
            if mode == 'gross_profit_less_expenses':
                s.series('%s_mg' % pre, label + ': EBIT margin', '%', None, YC, lambda c, i: '=(%s%d+%s%d)/%s%d' % (
                    c, k['%s_gp' % pre], c, k['%s_x' % pre], c, k['%s_rev' % pre]), F_PCT)
                b.path_rows['margin'][key] = k['%s_mg' % pre]
                if 'research_and_development' in b.expense_names and run.definitions['base'].get('rnd_follows_plan'):
                    e = b.expense_names.index('research_and_development')
                    s.series('%s_d' % pre, label + ': R&D share of revenue', '%', None, YC, lambda c, i, e=e: '=-%s%d/%s%d' % (
                        c, k['%s_x%d' % (pre, e)], c, k['%s_rev' % pre]), F_PCT)
                    b.path_rows['rnd'][key] = k['%s_d' % pre]
                else:
                    b.path_rows['rnd'][key] = k['d1']
            else:
                b.path_rows['margin'][key] = k['m1']
                b.path_rows['rnd'][key] = k['d1']
            done.add(name)
            s.gap()
            continue
        if 'growth_rates' in over:
            b.path_rows['growth'][key] = s.series('cfg_' + name, label + ': revenue growth', '%', 'HA', YC, over['growth_rates'], F_PCT)
        if 'ebit_margins' in over:
            b.path_rows['margin'][key] = s.series('cfm_' + name, label + ': EBIT margin', '%', 'HA', YC, over['ebit_margins'], F_PCT)
            b.path_rows['rnd'][key] = k['d1']
        done.add(name)
    for p in cat['s2c_paths']:
        if p['kind'] == 'counterfactual':
            spec = p['spec']
            r = s.row('s2cp_' + p['key'][3:], p['label'] + ': sales per $1 of new capital', 'x', None if isinstance(spec, dict) else 'HA')
            if isinstance(spec, dict):
                rr = k['ramp_' + p['key']]
                for c in YC:
                    s.v(c, r, '=IF($G$%d=1,$F$%d,$E$%d+($F$%d-$E$%d)*MIN(%s$6-$F$6-1,$G$%d-1)/($G$%d-1))' % (
                        rr, rr, rr, rr, rr, c, rr, rr), F_S2C)
            elif isinstance(spec, list):
                for c, v in zip(YC, spec):
                    s.v(c, r, v, F_S2C)
            else:
                s.v('E', r, spec, F_S2C)
                for c in YC:
                    s.v(c, r, '=$E$%d' % r, F_S2C)
            b.path_rows['s2c'][p['key']] = r
    for p in cat['growth_paths']:
        if p['kind'] == 'constant':
            r = s.row('cg_' + p['key'][6:], p['label'], '%', None, 'The engine\'s solution, from the engine figures below')
            b.path_rows['growth'][p['key']] = r
            b.pending_engine_links = getattr(b, 'pending_engine_links', []) + [(r, 'const:' + p['key'][6:])]
    for family in ('growth', 'margin'):
        for p in cat[family + '_paths']:
            if p['kind'] == 'row':
                # A path the extras build as a row of Inputs (input_blocks), named by its key.
                b.path_rows[family][p['key']] = k[p['row']]
                if family == 'margin':
                    # A margin-only override keeps the original scenario's R&D share.
                    b.path_rows['rnd'][p['key']] = b.path_rows['rnd'][p['rnd_scenario']]
    for p in cat['margin_paths']:
        if p['kind'] == 'peak':
            r = s.series('peak_path', p['label'], '%', None, YC, lambda c, i: '=MIN(%s%d,%s)' % (c, k['m1'], s.ref('peak_run')),
                         F_PCT)
            b.path_rows['margin']['peak'] = r
            b.path_rows['rnd']['peak'] = k['d1']
    for p in cat['s2c_paths']:
        if p['kind'] == 'flat':
            v = p['value']
            r = s.row('flat_' + p['key'][5:], p['label'], 'x', 'EC' if not isinstance(v, dict) else None)
            if isinstance(v, dict):
                b.pending_engine_links = getattr(b, 'pending_engine_links', []) + [(r, v['engine'])]
            else:
                s.v('E', r, v, F_S2C)
            for c in YC:
                s.v(c, r, '=$E$%d' % r, F_S2C)
            b.path_rows['s2c'][p['key']] = r
    s.gap()


def _plain(name):
    from .workbook_cases import plain
    return plain(name)


def cost_of_capital(b, s):
    run, plan = b.run, b.run.plan
    spec = plan.get('discount_rate') or {}
    H = b.s[HIST]
    k = s.k
    s.sec('Cost of capital')
    if 'rate_last' in H.k:
        s.one('rf', 'Treasury rate', '%', None, H.link('rate_last', 'E'), F_RATE, note='The latest month on History')
        s.one('erp', 'Equity risk premium', '%', None, H.link('rate_last', 'F'), F_RATE, note='Implied premium, the same month')
    else:
        s.one('rf', 'Treasury rate', '%', _src(spec['risk_free_rate'].get('source_refs')), spec['risk_free_rate']['value'], F_RATE)
        s.one('erp', 'Equity risk premium', '%', _src(spec['equity_risk_premium'].get('source_refs')),
              spec['equity_risk_premium']['value'], F_RATE)
    beta = spec.get('unlevered_beta') or {}
    b.beta_kind = beta.get('calculation') or 'value'
    if b.beta_kind == 'bottom_up_sector_weighted':
        s.header_row('Industry', ['Unlevered beta', 'Weight'])
        s.units_row(['x', '%'])
        first = s.r
        for i, sec in enumerate(beta['sectors']):
            r = s.row('sec%d' % i, sec['sector'], None, _src(beta.get('source_refs')))
            s.v('E', r, sec['cash_corrected_unlevered_beta'], F_BETA)
            s.v('F', r, sec['weight'], F_PCT)
        k['sec_first'], k['sec_last'] = first, s.r - 1
        s.one('w_sum', 'Weights, summed', '%', None, '=SUM(F%d:F%d)' % (first, s.r - 1), F_PCT, column='F', bold=True)
    elif b.beta_kind == 'historical_issuer_cash_corrected':
        s.one('beta_eq', 'Measured equity beta of the company', 'x', _src(beta.get('source_refs')),
              beta['historical_equity_beta'], F_BETA, note='Unlevered and cash-corrected on WACC')
    else:
        s.one('beta_u', 'Unlevered beta', 'x', _src(beta.get('source_refs')), beta['value'], F_BETA)
    tb = spec.get('terminal_unlevered_beta')
    s.one('bT', 'Unlevered beta of the whole market, for the terminal rate', 'x',
          _src((tb or {}).get('source_refs')), (tb or {}).get('value', 1.0), F_BETA,
          note=None if tb else 'The run has no glide; not used')
    s.one('kd', 'Pretax cost of debt', '%', _src(spec['pretax_cost_of_debt'].get('source_refs')), spec['pretax_cost_of_debt']['value'], F_RATE)
    s.one('mt', 'Marginal tax rate', '%', _src(spec['marginal_tax_rate'].get('source_refs')), spec['marginal_tax_rate']['value'], F_PCT)
    s.gap()
    s.sec('Discount-rate schedule')
    s.one('hold', 'Years at the initial rate', 'years', 'EC', valuation.GLIDE_HOLD_YEARS, F_CNT)
    s.one('end', 'Year the terminal rate is reached', 'years', 'EC', valuation.GLIDE_END_YEAR, F_CNT, note='The rate moves in equal steps in between')
    s.one('term_rule', 'Rate path', None, 'HA', 'Glide to the market rate' if run.glide else 'One rate', F_TXT, kind='in')
    s.one('term_no', 'Number of that choice', 'count', None, '=MATCH(E%d,%s,0)' % (k['term_rule'], b.rule_ranges['term_rules']), F_CNT)
    dv = DataValidation(type='list', formula1=b.rule_ranges['term_rules'], allow_blank=False, showErrorMessage=True)
    s.ws.add_data_validation(dv)
    dv.add('E%d' % k['term_rule'])
    s.one('glide_ok', 'That year comes after the years held (1 = yes)', 'count', None,
          '=IF(E%d>E%d,1,0)' % (k['end'], k['hold']), F_CNT, note='Otherwise the path has no steps and the check fails')
    s.one('life', 'R&D asset life', 'years', 'EC', valuation.RND_LIFE_YEARS, F_CNT, note='Straight-line amortization, as roic.py capitalizes R&D')
    s.one('min_spread', 'Least gap between the terminal rate and growth', '%', 'EC', valuation.MIN_TERMINAL_SPREAD, F_RATE,
          note='The engine refuses a closer gap in a house or rate case')
    s.gap()
    variants_table(b, s)


def variants_table(b, s):
    """Each rate variant (a column of WACC): Treasury rate, premium, beta, debt cost, tax and country premium."""
    k = s.k
    H = b.s[HIST]
    s.sec('Rates for the alternative cases (columns of the WACC sheet)')
    s.header_row('Rates', ['Treasury change', 'Treasury rate', 'Premium', 'Beta', 'Measured beta', 'Pretax debt cost',
                           'Marginal tax', 'Country premium'], height=39)
    s.units_row(['%', '%', '%', None, 'x', '%', '%', '%'])
    beta_opts_first = s.r
    b.variant_rows = {}
    for v in b.cases['variants']:
        r = s.row('var_' + v['key'], v['label'], None, v.get('source') if (v.get('beta') or v.get('rf_shift') or v.get('premium')
                                                                            or v.get('rf') is not None) else None, v.get('note'))
        b.variant_rows[v['key']] = r
        month = v.get('month')
        if month:
            s.v('F', r, H.link(v['key'] + '_r', 'E'), F_RATE)
            s.v('G', r, H.link(v['key'] + '_r', 'F'), F_RATE)
            s.v('E', r, '=F%d-%s' % (r, s.ref('rf')), F_RATE)
        elif v.get('history_key'):
            s.v('F', r, H.link(v['history_key'], 'E'), F_RATE)
            s.v('G', r, H.link(v['history_key'], 'F'), F_RATE)
            s.v('E', r, '=F%d-%s' % (r, s.ref('rf')), F_RATE)
        elif v.get('rf') is not None:
            s.v('F', r, v['rf'], F_RATE)
            s.v('G', r, v['erp'], F_RATE)
            s.v('E', r, '=F%d-%s' % (r, s.ref('rf')), F_RATE)
        else:
            if v.get('rf_shift'):
                s.v('E', r, v['rf_shift'], F_RATE)
            s.v('F', r, '=%s+E%d' % (s.ref('rf'), r), F_RATE)
            s.v('G', r, '=%s' % s.ref('erp'), F_RATE)
        beta = v.get('beta')
        if beta and beta[0] == 'issuer':
            s.v('H', r, 'Measured issuer beta', F_TXT, kind='in')
            s.v('I', r, beta[1], F_BETA)
        elif beta and beta[0] == 'value':
            s.v('H', r, 'Stated unlevered beta', F_TXT, kind='in')
            s.v('I', r, beta[1], F_BETA)
        else:
            s.v('H', r, {'bottom_up_sector_weighted': 'Industry mix', 'historical_issuer_cash_corrected': 'Measured issuer beta'}.get(
                b.beta_kind, 'Stated unlevered beta'), F_TXT, kind='in')
            if b.beta_kind == 'historical_issuer_cash_corrected':
                s.v('I', r, '=%s' % s.ref('beta_eq'), F_BETA)
            elif b.beta_kind not in ('bottom_up_sector_weighted',):
                s.v('I', r, '=%s' % s.ref('beta_u'), F_BETA)
        if v.get('kd') is not None:
            s.v('J', r, v['kd'], F_RATE)
        elif v.get('keep_kd'):
            s.v('J', r, '=%s' % s.ref('kd'), F_RATE)
        else:
            s.v('J', r, '=%s+F%d-%s' % (s.ref('kd'), r, s.ref('rf')), F_RATE)
        s.v('K', r, v['tax'] if v.get('tax') is not None else '=%s' % s.ref('mt'), F_PCT)
        if v.get('premium'):
            s.v('L', r, v['premium'], F_RATE)
    b.variant_first, b.variant_last = min(b.variant_rows.values()), max(b.variant_rows.values())
    s.row('beta_opt_0', 'Industry mix', None, None, 'The beta options a rate column can use')
    s.row('beta_opt_1', 'Measured issuer beta')
    s.row('beta_opt_2', 'Stated unlevered beta')
    b.rule_ranges['beta'] = '$B$%d:$B$%d' % (k['beta_opt_0'], k['beta_opt_2'])
    dv = DataValidation(type='list', formula1=b.rule_ranges['beta'], allow_blank=False, showErrorMessage=True)
    s.ws.add_data_validation(dv)
    dv.add('H%d:H%d' % (b.variant_first, b.variant_last))
    s.gap()


def bridge_inputs(b, s):
    H = b.s[HIST]
    k = s.k
    asof = (b.run.plan.get('net_debt_bridge') or {}).get('as_of')
    s.sec('Enterprise value to equity value: the balances the engine uses')
    first = s.r
    kinds = {}
    for key, label, value, src, kind in b.bridge:
        s.one(key, label, '$m', None, H.link(key, 'S'), F_M)
        kinds.setdefault(kind, []).append(k[key])
    last = s.r - 1
    r = s.one('bridge_net', 'Net of the items above', '$m', None, '=SUM(E%d:E%d)' % (first, last), F_M, bold=True)
    s.total_border(r, 'E', 'E')

    def sub(key, label, rows, note=None):
        if rows:
            a, z = min(rows), max(rows)
            if z - a + 1 != len(rows):
                raise WorkbookError('bridge lines of one kind must sit together')
            return s.one(key, label, '$m', None, '=SUM(E%d:E%d)' % (a, z), F_M, note=note)
        return s.one(key, label, '$m', None, '=0', F_M, note='None in the run')
    sub('cash_all', 'Cash the engine selects', kinds.get('cash'))
    sub('debt_all', 'Debt, including finance leases', sorted(kinds.get('debt', []) + ([k['leases']] if 'leases' in k else [])),
        note='Also the debt in the capital weights on WACC')
    sub('claims_other', 'Other claims: noncontrolling interests and the like',
        [k[key] for key, _, _, _, kind in b.bridge if kind == 'claim' and key != 'leases'])
    sub('nonop_all', 'Non-operating investments', kinds.get('nonop'))
    # The engine's own split, so net debt and other claims are each tested against it (proposed rule R12):
    # a balance moved from one to the other passes a test of the total.
    # The engine's net debt is its debt lines less cash; finance leases outside net debt are other claims.
    debt_rows = kinds.get('debt', []) + kinds.get('cash', [])
    claim_rows = kinds.get('claim', [])
    s.one('netdebt', 'Net debt as the engine states it: its debt lines less cash', '$m', None,
          ('=-(%s)' % '+'.join('E%d' % r for r in debt_rows)) if debt_rows else '=0', F_M)
    s.one('claims_pos', 'Other claims as the engine states them, finance leases outside net debt included', '$m', None,
          ('=-(%s)' % '+'.join('E%d' % r for r in claim_rows)) if claim_rows else '=0', F_M)
    s.one('sign_ok', 'Cash not negative, no claim positive (1 = yes)', 'count', None,
          '=IF(AND(MIN(%s)>=0,MAX(%s)<=0),1,0)' % (
              ','.join('E%d' % r for r in kinds.get('cash', []) + kinds.get('nonop', [])),
              ','.join('E%d' % r for r in kinds.get('debt', []) + kinds.get('claim', []))), F_CNT)
    s.gap()
    if getattr(b, 'latest', None):
        s.sec('The same at the latest quarter end, for comparison')
        for key, label, value, cls in b.latest['lines']:
            s.one(key, label, '$m', None, H.link(key, 'T'), F_M)
        s.one('o_net', 'Net of the items above', '$m', None, H.link('o_net', 'T'), F_M, bold=True)
        s.one('o_sh', H.ws['B%d' % H.k['o_sh']].value, 'm shares', None, H.link('o_sh', 'T'), F_SH)
        s.row('o_sh_use', 'Diluted shares at the latest quarter end', 'm shares', None,
              'The count above' if b.latest['diluted'] else 'The count above plus the base year\'s dilutive increment')
        s.one('o_sign_ok', 'Cash not negative, no claim positive (1 = yes)', 'count', None,
              '=IF(AND(%s),1,0)' % ','.join(('E%d>=0' if cls == 'pos' else 'E%d<=0') % k[key] for key, _, _, cls in b.latest['lines']),
              F_CNT)
        s.row('o_sh_ok', 'Share count near the base year\'s shares outstanding (1 = yes)', 'count', None,
              'Within the tolerance for share counts in the check settings')
        s.row('o_big', 'Items above larger than the bound share of market value', 'count', None, 'Catches a balance typed in thousands')
        # The latest quarter's lines summed by kind, beside the base-year kinds above (review 2, M1).
        for kind, label in (('cash', 'Cash'), ('debt', 'Debt, including finance leases'), ('claim', 'Other claims'),
                            ('nonop', 'Non-operating investments')):
            rows = [k[key] for key, _, _, _ in b.latest['lines'] if latest_kind(key) == kind]
            if rows:
                s.one('o_k_' + kind, 'Latest quarter by kind: %s' % label[0].lower() + label[1:], '$m', None,
                      '=' + '+'.join('E%d' % r for r in rows), F_M)
        s.row('q_out', 'Base-year balances outside their bounds against the latest quarter, by kind', 'count', None,
              'Cash, debt, other claims and investments, each against its own ratio today')
        if getattr(b, 'same_day_ties', None):
            s.note(s.r - 1, 'The latest quarter is the base-year end: two collectors read the same balance sheet')
            for key in b.same_day_ties:
                lab = H.ws['B%d' % H.k[key]].value
                s.one('tie_' + key, 'Peer pull\'s reading: %s' % (lab[0].lower() + lab[1:]), '$m', None, H.link(key, 'T'), F_M)
            s.row('q_tie', 'Base-year balances that differ from the peer pull\'s reading of the same fact', 'count', None,
                  'Within the tolerance for dollar amounts')
        s.gap()
    s.sec('Shares and market price')
    s.one('dil_w', 'Diluted weighted-average shares, base year', 'm shares', None, H.link('sh_dil_w', 'S'), F_SH)
    s.one('bas_w', 'Basic weighted-average shares, base year', 'm shares', None, H.link('sh_bas_w', 'S'), F_SH)
    s.one('sh_out', H.ws['B%d' % H.k['sh_out']].value, 'm shares', None, H.link('sh_out', 'S'), F_SH)
    s.one('sh_dil', 'Dilutive shares: diluted less basic weighted average', 'm shares', None,
          '=E%d-E%d' % (k['dil_w'], k['bas_w']), F_SH)
    r = s.one('shares', 'Diluted shares', 'm shares', None, '=SUM(E%d:E%d)' % (k['sh_out'], k['sh_dil']), F_SH, bold=True)
    s.total_border(r, 'E', 'E')
    s.row('dil_ok', 'Dilutive shares between nil and the bound share of shares outstanding (1 = yes)', 'count', None,
          'Each count typed once on Historicals; a count in the wrong unit trips this or the next')
    s.row('bas_ok', 'Basic weighted-average shares near shares outstanding (1 = yes)', 'count', None,
          'Two typed counts from different statements, within the tolerance for share counts')
    if not getattr(b, 'dil_w_linked', True):
        s.one('dil_hist', 'Diluted shares on the income statement, base year', 'm shares', None, H.link('sh', 'S'), F_SH)
        s.row('dil_rep_ok', 'The run\'s diluted average near the income statement\'s (1 = yes)', 'count', None,
              'Two readings of the same filing, within the tolerance for a run figure against History')
    s.one('price', 'Market price', '$', 'S1', b.run.market, F_PS, note='Regular-session close on the price date')
    s.one('mve', 'Market value of equity', '$m', None, '=E%d*E%d' % (k['price'], k['sh_out']), F_M,
          note='Price times shares outstanding, as the engine weights capital')
    if getattr(b, 'latest', None):
        s.put('E%d' % k['o_sh_use'], ('=E%d' % k['o_sh']) if b.latest['diluted'] else '=E%d+E%d' % (k['o_sh'], k['sh_dil']), fmt=F_SH)
    s.gap()


def month_links(b, s):
    """The months of rate history, linked from History, for the scan on Cases."""
    if not b.months:
        return
    H = b.s[HIST]
    k = s.k
    s.page_break_before(s.r)
    s.sec('Monthly Treasury rate and premium, linked from History, for the scan on Cases')
    s.header_row('Month', ['Treasury', 'Premium'])
    b.month_rows = []
    for when, hr in b.months:
        r = s.row(None, '')
        s.put('B%d' % r, '=%s!$B$%d' % (HIST, hr), fmt=F_DATE, h='left')
        s.v('E', r, '=%s!$E$%d' % (HIST, hr), F_RATE)
        s.v('F', r, '=%s!$F$%d' % (HIST, hr), F_RATE)
        b.month_rows.append(r)
    s.gap()


def engine_figures(b, s):
    """The figures the engine publishes that the workbook tests its own against, and the solutions it searches for."""
    run, val = b.run, b.run.val
    k = s.k
    figs = []

    def fig(key, label, unit, value, path, fmt, note=None):
        if value is None:
            return
        figs.append((key, label, unit, value, path, fmt, note))
    cal = val.get('discount_rate_calculation') or {}
    base = val['scenarios']['base']
    fig('e_r0', 'Initial discount rate', '%', cal.get('applied_wacc', base.get('initial_rate')), 'discount_rate_calculation.applied_wacc', F_RATE)
    if run.glide:
        fig('e_rT', 'Terminal discount rate', '%', cal.get('terminal_wacc'), 'discount_rate_calculation.terminal_wacc', F_RATE)
        fig('e_blT', 'Relevered beta of the whole market', 'x', cal.get('terminal_relevered_beta'), 'discount_rate_calculation.terminal_relevered_beta', F_BETA)
    fig('e_bu', 'Unlevered beta', 'x', ((cal.get('provenance') or {}).get('unlevered_beta') or {}).get('value'),
        'discount_rate_calculation.provenance.unlevered_beta.value', F_BETA)
    fig('e_bl', 'Relevered beta', 'x', cal.get('relevered_beta'), 'discount_rate_calculation.relevered_beta', F_BETA)
    fig('e_coe', 'Cost of equity', '%', cal.get('cost_of_equity'), 'discount_rate_calculation.cost_of_equity', F_RATE)
    fig('e_we', 'Weight of equity', '%', cal.get('equity_weight'), 'discount_rate_calculation.equity_weight', F_PCT)
    fig('e_debt', 'Debt in the capital weights', '$m', mm(cal.get('included_debt')), 'discount_rate_calculation.included_debt', F_M)
    fig('e_mve', 'Market value of equity in the weights', '$m', mm(cal.get('market_equity')), 'discount_rate_calculation.market_equity', F_M)
    fig('e_stub', 'Part of year 1 before the valuation date', 'years', (val.get('discounting') or {}).get('timing', {}).get('stub_years', 0.0),
        'discounting.timing.stub_years', '0.000000_)')
    fig('e_rev', 'Base-year revenue', '$m', mm(run.actuals['revenue']), 'actuals.revenue (assumptions.json)', F_M)
    fig('e_netdebt', 'Net debt', '$m', mm(run.actuals['net_debt']), 'actuals.net_debt (assumptions.json)', F_M)
    fig('e_claims', 'Other claims', '$m', mm(run.actuals['other_equity_claims']), 'actuals.other_equity_claims', F_M)
    fig('e_nonop', 'Non-operating assets', '$m', mm(run.actuals.get('nonoperating_assets', 0.0)), 'actuals.nonoperating_assets', F_M)
    fig('e_shares', 'Diluted shares', 'm shares', mm(base['diluted_shares']), 'scenarios.base.diluted_shares', F_SH)
    fig('e_ev', 'Enterprise value, base case', '$m', mm(base['enterprise_value']), 'scenarios.base.enterprise_value', F_M)
    fig('e_eq', 'Equity value, base case', '$m', mm(base['equity_value']), 'scenarios.base.equity_value', F_M)
    fig('e_tv', 'Terminal value, base case', '$m', mm(base['terminal_enterprise_value']), 'scenarios.base.terminal_enterprise_value', F_M)
    fig('e_nopatT', 'NOPAT capitalized in the terminal value, base case', '$m', mm(base['terminal_nopat']), 'scenarios.base.terminal_nopat', F_M)
    fig('e_rndT', 'Net R&D investment added back, base case', '$m', mm(base['terminal_rnd_net_investment']),
        'scenarios.base.terminal_rnd_net_investment', F_M)
    fig('e_rev10', 'Revenue, last forecast year, base case', '$m', mm(base['cashflows'][run.explicit - 1]['revenue']),
        'scenarios.base.cashflows[9].revenue', F_M)
    fig('e_m10', 'EBIT margin, last forecast year, base case', '%', base['cashflows'][run.explicit - 1]['ebit_margin'],
        'scenarios.base.cashflows[9].ebit_margin', F_RATE)
    fig('e_weighted', 'Weighted value per share', '$', val['weighted_per_share_value'], 'weighted_per_share_value', F_PS)
    for sk in SCN:
        fig('e_prob_%s' % sk, 'Weight on the %s scenario' % NAME[sk].lower(), '%', run.definitions[sk]['probability'],
            'scenarios.%s.probability' % sk, F_PCT)
    ib = val.get('index_benchmark') or {}
    if ib.get('status') == 'calculated':
        fig('e_ix', 'Stylized S&P 500: house value over its price', 'x', ib['value_to_price'], 'index_benchmark.value_to_price', '0.0000_)')
        fig('e_ix0', 'The same with no years of excess return', 'x', ib['value_to_price_with_no_excess_return_years'],
            'index_benchmark.value_to_price_with_no_excess_return_years', '0.0000_)')
        for sk, v in (ib.get('relative_value_to_price') or {}).items():
            fig('e_ixr_%s' % sk, 'Company value to price over the index\'s: %s' % (NAME.get(sk, sk).lower()), 'x', v,
                'index_benchmark.relative_value_to_price.%s' % sk, '0.0000_)')
    hist = (val.get('convention_panel') or {}).get('rate_history') or {}
    fig('e_med', 'Median base value across the months of rate history', '$', hist.get('median_per_share_value'),
        'convention_panel.rate_history.median_per_share_value', F_PS)
    fig('e_months', 'Months the engine values', 'count', hist.get('calculated'), 'convention_panel.rate_history.calculated', F_CNT)
    cd = val.get('computed_diagnostics') or {}
    fig('e_zero_inv', 'Base value with no net investment in the forecast years', '$',
        (cd.get('base_capital_efficiency') or {}).get('zero_explicit_forecast_net_investment_per_share_value'),
        'computed_diagnostics.base_capital_efficiency.zero_explicit_forecast_net_investment_per_share_value', F_PS)
    ut = (cd.get('uniform_tax') or {}).get('changes') or []
    for j, row in enumerate(ut):
        fig('e_ut%d' % j, 'Weighted value at one tax rate of %s' % pct(row.get('tax_rate') or 0), '$', row.get('weighted_per_share_value'),
            'computed_diagnostics.uniform_tax.changes[%d].weighted_per_share_value' % j, F_PS)
        fig('e_utr%d' % j, 'That tax rate', '%', row.get('tax_rate'), 'computed_diagnostics.uniform_tax.changes[%d].tax_rate' % j, F_PCT)
    for i, m in enumerate(val.get('monitoring') or []):
        fig('e_mon%d' % i, 'Monitoring case: %s' % monitoring_label(m, i), '$', m['conditional_per_share_value'],
            'monitoring[%d].conditional_per_share_value' % i, F_PS)
    # A case that shares another's block still has a figure of its own from the engine (review 2, M2).
    for c in b.cases['cases']:
        if c['kind'] == 'alias' and c.get('engine') is not None:
            fig('e_alias_' + c['key'], 'Engine value of case %d, %s' % (c['number'], c['label'][0].lower() + c['label'][1:]), '$',
                c['engine'], c['engine_path'], F_PS)
    # Returns at the market price: solutions of a search, each proved on Cases.
    vm = (cd.get('valuation_multiples') or {}).get('scenarios') or {}
    for sk in SCN:
        sc = val['scenarios'][sk]
        for key, field in (('at_px', 'fixed_exit_return_at_market_price'), ('at_val', 'fixed_exit_return_at_model_value')):
            sol = (sc.get(field) or {}).get('annual_return_solutions') or []
            if len(sol) == 1:
                fig('e_irr_%s_%s' % (key, sk), '%s: yearly return, %s' % (NAME[sk], 'bought at the price' if key == 'at_px' else 'bought at the value'),
                    '%', sol[0], 'scenarios.%s.%s.annual_return_solutions[0]' % (sk, field), F_RATE)
        for metric in ('ebit', 'nopat'):
            row = ((vm.get(sk) or {}).get('unchanged_entry_multiple_exit_returns') or {}).get(metric) or {}
            sol = row.get('annual_return_solutions') or []
            if len(sol) == 1:
                fig('e_irr_mx_%s_%s' % (metric, sk), '%s: yearly return, exit at the present %s multiple' % (NAME[sk], metric.upper()),
                    '%', sol[0], 'computed_diagnostics.valuation_multiples.scenarios.%s.unchanged_entry_multiple_exit_returns.%s.annual_return_solutions[0]' % (sk, metric), F_RATE)
    for j, t in enumerate(cd.get('repurchase_tests') or []):
        fig('e_rp_amt%d' % j, 'Repurchase illustration %d: amount' % (j + 1), '$m', mm(t['amount']), 'repurchase_tests[%d].amount (assumptions.json)' % j, F_M)
        fig('e_rp_px%d' % j, 'Repurchase illustration %d: price' % (j + 1), '$', t['price'], 'repurchase_tests[%d].price (assumptions.json)' % j, F_PS)
        for sk in SCN:
            fig('e_rp%d_%s' % (j, sk), 'Repurchase illustration %d: %s value after it' % (j + 1, NAME[sk].lower()), '$',
                t['scenarios'][sk]['post_repurchase_per_share_value'],
                'computed_diagnostics.repurchase_tests[%d].scenarios.%s.post_repurchase_per_share_value' % (j, sk), F_PS)
        fig('e_rpw%d' % j, 'Repurchase illustration %d: weighted value after it' % (j + 1), '$',
            t['post_repurchase_weighted_per_share_value'],
            'computed_diagnostics.repurchase_tests[%d].post_repurchase_weighted_per_share_value' % j, F_PS)
    # Solved inputs the alternative cases use.
    implied = val.get('implied_return_at_price') or {}
    for sk in SCN:
        row = (implied.get('scenarios') or {}).get(sk) or {}
        fig('implied_return_' + sk, '%s: one rate at which value equals the price' % NAME[sk], '%', row.get('implied_return'),
            'implied_return_at_price.scenarios.%s.implied_return' % sk, F_RATE)
        fig('required_return_' + sk, '%s: one rate that gives the house value' % NAME[sk], '%', row.get('required_return_flat_equivalent'),
            'implied_return_at_price.scenarios.%s.required_return_flat_equivalent' % sk, F_RATE)
        fig('parallel_shift_' + sk, '%s: move of the rate path to the price' % NAME[sk], '%', row.get('parallel_shift_of_house_path_to_price'),
            'implied_return_at_price.scenarios.%s.parallel_shift_of_house_path_to_price' % sk, F_RATE)
    w = implied.get('probability_weighted_value') or {}
    fig('weighted_implied', 'One rate at which the weighted value equals the price', '%', w.get('implied_return'),
        'implied_return_at_price.probability_weighted_value.implied_return', F_RATE)
    fig('weighted_required', 'One rate that gives the weighted value', '%', w.get('required_return_flat_equivalent'),
        'implied_return_at_price.probability_weighted_value.required_return_flat_equivalent', F_RATE)
    for i, g in enumerate((val.get('reverse_dcf') or {}).get('constant_annual_growth_solutions') or []):
        fig('const:%d' % i, 'Constant growth at which value equals the price', '%', g,
            'reverse_dcf.constant_annual_growth_solutions[%d]' % i, F_RATE)
    for i, row in enumerate((val.get('price_requirements') or {}).get('rows') or []):
        if row.get('status') == 'solved':
            fig('price_requirement_' + row['input'], 'Solved: %s' % row['label'].lower(), 'x' if row['input'] == 'sales_to_capital' else '%',
                row['needed'], 'price_requirements.rows[%d].needed' % i, F_S2C if row['input'] == 'sales_to_capital' else F_RATE)
        elif row.get('status') == 'not_reachable':
            fig('price_requirement_' + row['input'], 'End of the search: %s' % row['label'].lower(), 'x' if row['input'] == 'sales_to_capital' else '%',
                row['at'], 'price_requirements.rows[%d].at' % i, F_S2C if row['input'] == 'sales_to_capital' else F_RATE)
    # The engine's initial and terminal rate for each rate variant with a row on its convention panel.
    for v in b.cases['variants']:
        row = next((x for x in (val.get('convention_panel') or {}).get('rows', []) if x['name'] == v['key']), None)
        if row and row.get('initial_rate') is not None:
            fig(v['key'] + '_r0', 'Initial rate, rates %s' % v['label'].lower(), '%', row['initial_rate'],
                'convention_panel row of the same name, initial_rate', F_RATE)
            fig(v['key'] + '_rT', 'Terminal rate, rates %s' % v['label'].lower(), '%', row['terminal_rate'],
                'convention_panel row of the same name, terminal_rate', F_RATE)
    s.page_break_before(s.r)
    s.sec('Figures the engine publishes for the saved run, each beside its value when built')
    s.header_row('Figure', ['Value', None, 'Value as built', None, 'Changed'])
    for key, label, unit, value, path, fmt, note in figs:
        r = s.one('ef_' + key, label, unit, 'HA', value, fmt, note=path)
        # Frozen, cell by cell (round 12, M3): a figure the engine published is never an input.
        s.v('G', r, value, fmt)
        s.v('I', r, '=IF(E%d=G%d,0,1)' % (r, r), F_CNT)
    b.engine_rows = {key: k['ef_' + key] for key, *_ in figs}
    b.engine_span = (min(b.engine_rows.values()), max(b.engine_rows.values()))
    for r, key in getattr(b, 'pending_engine_links', []):
        target = b.engine_rows[key]
        if s.ws['G%d' % r].value is None:          # a constant-growth path: years link the solution
            for c in YC:
                s.v(c, r, '=$E$%d' % target, F_RATE)
        else:
            s.v('E', r, '=$E$%d' % target, F_S2C)
    s.gap()


def case_tables(b, s):
    """The alternative cases, one row each, in two tables: the forecast, and the rates and continuing value."""
    k = s.k
    cases = [c for c in b.cases['cases'] if c['kind'] != 'alias']
    b.case_rows = {}
    # A case names its paths by the label of the path's row, so the names here and on Cases always agree.
    names = {kind: {key: s.ws['B%d' % r].value for key, r in b.path_rows[kind].items()} for kind in ('growth', 'margin', 's2c')}
    b.path_names = names
    s.page_break_before(s.r)
    s.sec('Alternative cases: the forecast')
    s.header_row('Case', ['Growth path', 'Growth added', 'Margin path', 'Margin added', 'Added by year ten',
                          'Sales-to-capital path', 'R&D after the forecast', 'Tax rate', 'Tax after the forecast',
                          'Forecast years', 'Model years', 'Settings of', 'Engine value'], height=39)
    s.units_row([None, '%', None, '%', '%', None, None, '%', '%', 'years', 'years', None, '$'])
    for c in cases:
        r = s.row('ca_' + c['key'], '%d. %s' % (c['number'], c['label']), None, c.get('source', 'HA'),
                  c.get('engine_path') or c.get('note') or (ILLUSTRATION if c.get('engine') is None and c.get('target') is None else None))
        b.case_rows[c['key']] = r
        tset = k['set%d' % SCN_ROW[c['scenario']]]
        s.v('E', r, names['growth'][c['growth']], F_TXT, kind='in')
        s.v('F', r, _param(b, s, c['growth_add']), F_PCT)
        s.v('G', r, names['margin'][c['margin']], F_TXT, kind='in')
        s.v('H', r, _param(b, s, c['margin_add']), F_PCT)
        s.v('I', r, _param(b, s, c['margin_ramp']), F_PCT)
        s.v('J', r, names['s2c'][c['s2c']], F_TXT, kind='in')
        s.v('K', r, c['rnd'] if c['rnd'] else '=K%d' % tset, F_TXT, kind='in' if c['rnd'] else None)
        s.v('L', r, c['tax'] if c['tax'] is not None else '=E%d' % tset, F_PCT)
        tt = c['terminal_tax']
        if isinstance(tt, dict) and tt.get('marginal'):
            s.v('M', r, '=%s' % s.ref('mt'), F_PCT)
        elif isinstance(tt, dict):
            s.v('M', r, tt['value'], F_PCT)
        elif tt is not None:
            s.v('M', r, tt, F_PCT)
        elif c['tax'] is not None:
            s.v('M', r, '=L%d' % r, F_PCT)
        else:
            s.v('M', r, '=F%d' % tset, F_PCT)
        s.v('N', r, c['explicit'], F_CNT)
        s.v('O', r, c['model'], F_CNT)
        s.v('P', r, NAME[c['scenario']], F_TXT, kind='in')
        if c.get('engine') is not None:
            s.v('Q', r, c['engine'], F_PS)
    s.gap()
    s.sec('Alternative cases: rates and the continuing value')
    s.header_row('Case', ['Rates', 'Discount rate', 'Change to every rate', 'One rate', 'Growth after the forecast',
                          'Stated growth', 'Return on new capital', 'Return or margin', 'Growth offset'], height=39)
    s.units_row([None, None, '%', '%', None, '%', None, '%', '%'])
    variants = {v['key']: v['label'] for v in b.cases['variants']}
    for c in cases:
        # Every typed number carries a source ID (round 12, m3): the run's own, as on the first table.
        r = s.row('cb_' + c['key'], '%d. %s' % (c['number'], c['label']), None, c.get('source', 'HA'))
        b.case_rows['b:' + c['key']] = r
        tset = k['set%d' % SCN_ROW[c['scenario']]]
        s.v('E', r, variants[c['variant']], F_TXT, kind='in')
        s.v('F', r, c['method'], F_TXT, kind='in')
        s.v('G', r, _param(b, s, c['shift']), F_RATE)
        if c['flat'] is not None:
            s.v('H', r, _param(b, s, c['flat']), F_RATE)
        s.v('I', r, c['growth_rule'] if c['growth_rule'] else '=G%d' % tset, F_TXT, kind='in' if c['growth_rule'] else None)
        sg = c['stated_growth']
        if isinstance(sg, dict) and 'offset' in sg:
            s.v('M', r, sg['offset'], F_RATE)
            # The scenario's own growth after the forecast (by its rule, at the run's rates), plus the offset.
            house = 'CHOOSE(MATCH(G%d,%s,0),%s,MIN(H%d,%s),H%d)' % (tset, b.rule_ranges['growth_rules'], s.ref('rf'), tset,
                                                                  s.ref('rf'), tset)
            s.v('J', r, '=MIN(%s+M%d,%s)' % (house, r, s.ref('rf')), F_RATE)
        elif sg is not None:
            s.v('J', r, _param(b, s, sg), F_RATE)
        else:
            s.v('J', r, '=H%d' % tset, F_RATE)
        s.v('K', r, c['roic_rule'] if c['roic_rule'] else '=I%d' % tset, F_TXT, kind='in' if c['roic_rule'] else None)
        roic = c['roic']
        if isinstance(roic, dict) and 'earlier_rule' in roic:
            s.v('L', r, '=MIN(%s,%s)' % (s.ref('earlier_cap'), s.ref('med_run')), F_RATE)
        elif roic is not None:
            s.v('L', r, _param(b, s, roic), F_RATE)
        elif not c['roic_rule']:
            s.v('L', r, '=J%d' % tset, F_RATE)
    for colname, rk in (('F', 'rate_methods'), ('I', 'growth_rules'), ('K', 'return_rules')):
        dv = DataValidation(type='list', formula1=b.rule_ranges[rk], allow_blank=False, showErrorMessage=True)
        s.ws.add_data_validation(dv)
        dv.add('%s%d:%s%d' % (colname, b.case_rows['b:' + cases[0]['key']], colname, b.case_rows['b:' + cases[-1]['key']]))
    dv = DataValidation(type='list', formula1=b.rule_ranges['rnd_rules'], allow_blank=False, showErrorMessage=True)
    s.ws.add_data_validation(dv)
    dv.add('K%d:K%d' % (b.case_rows[cases[0]['key']], b.case_rows[cases[-1]['key']]))
    s.gap()


def _param(b, s, value):
    if isinstance(value, dict) and 'engine' in value:
        return '=$E$%d' % b.engine_rows[value['engine']]
    return value


def settings_block(b, s):
    """Check settings: tolerances and pass values, then bounds sized to the run (rule 6.2; proposed rule R5)."""
    run, plan = b.run, b.run.plan
    k = s.k
    s.page_break_before(s.r)
    s.sec('Check settings: each beside its value when built; any change reads ERROR on Checks')
    s.header_row('Setting', ['Value', 'Bound', 'Value as built', 'Bound as built', 'Changed'], height=26)
    tol = [('tol_ps', 'Tolerance for values per share', '$', 0.01, 0.05, F_PS, 'The standard\'s tolerance for a value per share'),
           ('tol_m', 'Tolerance for dollar amounts', '$m', 0.5, 1, F_M, 'Half a million: the filings round to the million'),
           ('tol_r', 'Tolerance for rates and ratios', '%', 1e-6, 1e-4, '0.0000%_)', 'A ten-thousandth of a point'),
           ('tol_n', 'Tolerance for share counts', 'm shares', 0.05, 0.5, F_SH, None),
           ('tol_c', 'Tolerance for counts', 'count', 0, 0, F_CNT, 'Counts must match exactly; the bound allows no slack'),
           ('none', 'Error values and failures allowed', 'count', 0, 0, F_CNT, None),
           ('tol_rel', 'Tolerance relative to the market price, for solved returns', '%', 1e-6, 1e-4, '0.0000%_)',
            'A return solved by search must give a present value within this share of the price'),
           ('tol_sh', 'Tolerance for share counts against each other', '%', 0.05, 0.10, F_PCT,
            'Buybacks and issuance move the count over a year'),
           ('tol_hist', 'Tolerance for a run figure against History', '%', 0.002, 0.01, F_RATE,
            'Two tenths of a point: two readings of the same filings'),
           ('tol_round', 'Tolerance for component bases against the segments', '$m', bases_tolerance(b), 2 * bases_tolerance(b), F_M,
            'The run rounds its component bases'),
           ('tol_reg', 'Tolerance for a saved sum against the sum now, relative', '%', 1e-9, 1e-6, '0.0000000%_)',
            'Registers of inputs changed and of frozen figures'),
           # The engine match has its own tolerances (round 12, M3): widening an integrity tolerance cannot
           # silence it, and the reverse.
           ('tol_e_ps', 'Engine match: tolerance for values per share', '$', 0.01, 0.05, F_PS, None),
           ('tol_e_m', 'Engine match: tolerance for dollar amounts', '$m', 0.5, 1, F_M, None),
           ('tol_e_r', 'Engine match: tolerance for rates and ratios', '%', 1e-6, 1e-4, '0.0000%_)', None),
           ('tol_e_n', 'Engine match: tolerance for share counts', 'm shares', 0.05, 0.5, F_SH, None),
           ('tol_e_c', 'Engine match: tolerance for counts', 'count', 0, 0, F_CNT, None),
           ('tol_e_rel', 'Engine match: tolerance relative to the price, for solved returns', '%', 1e-6, 1e-4, '0.0000%_)', None)]
    first = s.r
    b.settings_rows = []
    for key, label, unit, value, bound, fmt, note in tol:
        r = s.one(key, label, unit, 'MC', value, fmt, note=note)
        s.v('F', r, bound, fmt)
        s.v('G', r, value, fmt)
        s.v('H', r, bound, fmt)
        s.v('I', r, '=IF(AND(E%d=G%d,F%d=H%d),0,1)' % (r, r, r, r), F_CNT)
        b.settings_rows.append(r)
    last = s.r - 1
    r = s.one('pass', 'Value of a flag that passes', 'count', 'MC', 1, F_CNT)
    s.v('G', r, 1, F_CNT)
    s.v('I', r, '=IF(E%d=G%d,0,1)' % (r, r), F_CNT)
    b.settings_rows.append(r)
    pass_row = r
    # Figures the Checks sheet states for itself, typed here when Checks is built (review 2, m4).
    for key, label, fmt in (('st_status', 'Status cells on Checks, as built', F_CNT),
                            ('st_after', 'Status rows on Checks after the error count', F_CNT),
                            ('st_tol', 'Tolerances on the integrity tests on Checks, summed', '0.000000_)')):
        r = s.one(key, label, 'count' if fmt == F_CNT else None, 'MC', 0, fmt)
        s.v('G', r, 0, fmt)
        s.v('I', r, '=IF(E%d=G%d,0,1)' % (r, r), F_CNT)
        b.settings_rows.append(r)
    s.one('settings_out', 'Settings above their bounds, or a pass that is not 1', 'count', None,
          '=SUMPRODUCT(--(E%d:E%d>F%d:F%d))+SUMPRODUCT(--(E%d:E%d<0))+IF(E%d=1,0,1)' % (first, last, first, last, first, last, pass_row),
          F_CNT, note='Each tolerance at most its bound (proposed rule R3); counts allow no failure')
    s.gap()
    s.sec('Bounds on the typed inputs, sized to the run, each beside its value when built')
    s.header_row('Bound', ['Value', None, 'Value as built', None, 'Changed'])
    b.bound_first = s.r
    g = [v for sk in SCN for v in run.definitions[sk]['growth_rates']]
    comp_g = []
    om = plan.get('operating_model')
    if om:
        for sk in SCN:
            for comp in om['scenarios'][sk]['components'].values():
                comp_g += comp['growth_rates']
    for over in (plan.get('counterfactuals') or {}).values():
        for comp in ((over.get('operating_overrides') or {}).get('components') or {}).values():
            comp_g += comp.get('growth_rates', [])
        comp_g += over.get('growth_rates', [])
    allg = g + comp_g
    lo = math.floor((min(allg) - 0.10) * 100) / 100
    hi = math.ceil((max(allg) + 0.10) * 100) / 100
    s.one('b_g_lo', 'Bound: lowest growth a year', '%', 'MC', lo, F_PCT, note='Ten points below the lowest growth in the run')
    s.one('b_g_hi', 'Bound: highest growth a year', '%', 'MC', hi, F_PCT,
          note='Ten points above the highest: a what-if of a few points passes, a slipped decimal does not')
    s2c = [v for sk in SCN for v in (run.definitions[sk].get('sales_to_capital_path') or [run.definitions[sk]['sales_to_capital']] * 10)]
    s.one('b_s_lo', 'Bound: lowest sales per $1 of new capital', 'x', 'MC', round(min(s2c) / 2, 2), F_S2C,
          note='Half the lowest ratio in the run')
    s.one('b_s_hi', 'Bound: highest sales per $1 of new capital', 'x', 'MC', round(max(s2c) * 2, 2), F_S2C,
          note='Twice the highest: a slipped decimal trips it')
    path_bounds(b, s)
    s.one('b_tax', 'Bound: tax rates within this many points of the marginal rate', '%', 'MC', 0.10, F_PCT)
    s.one('b_beta_lo', 'Bound: lowest beta', 'x', 'MC', 0.3, F_BETA)
    s.one('b_beta_hi', 'Bound: highest beta', 'x', 'MC', 2.0, F_BETA, note='Wide of every industry average and measured beta in the run')
    s.one('b_rate_hi', 'Bound: highest Treasury rate, premium or debt cost', '%', 'MC', 0.15, F_RATE)
    s.one('b_kd', 'Bound: debt cost within this many points of the Treasury rate', '%', 'MC', 0.05, F_RATE)
    s.one('b_mt_lo', 'Bound: lowest marginal tax rate', '%', 'MC', 0.10, F_PCT)
    s.one('b_mt_hi', 'Bound: highest marginal tax rate', '%', 'MC', 0.40, F_PCT)
    # Sized to the run (round 12, M4): twice the largest bridge item's share of enterprise value today, at least a
    # tenth, so cash typed ten times over trips it for every company.
    ev = mm(run.val['scenarios']['base']['enterprise_value'])
    share = max([abs(v) for _, _, v, _, _ in b.bridge] + [0.0]) / ev if ev else 0.5
    s.one('b_bridge', 'Bound: largest bridge item as a share of enterprise value', '%', 'MC', max(0.10, math.ceil(share * 200) / 100), F_PCT,
          note='Twice the largest item today (%.1f%% of enterprise value), at least a tenth' % (share * 100))
    act = run.actuals
    dil = (act.get('dilutive_shares') or 0) / act['shares_outstanding'] if act.get('shares_outstanding') else 0
    s.one('b_dil', 'Bound: dilutive shares as a share of shares outstanding', '%', 'MC', max(0.02, math.ceil(dil * 400) / 100), F_PCT,
          note='Four times the run\'s (%.2f%%), at least two points: a share count in the wrong unit trips it' % (dil * 100))
    # Each kind against its own ratio today, half and twice, with no floor (review 2, M1): one debt line at a tenth
    # takes the kind well below half of today's ratio.
    names = {'cash': 'cash', 'debt': 'debt', 'claim': 'other claims', 'nonop': 'investments'}
    for kind, r_ in sorted(_quarter_ratios(b).items(), key=lambda x: [q for q, _ in QUARTER_KINDS].index(x[0])):
        s.one('b_q_lo_' + kind, 'Bound: lowest base-year %s over the latest quarter\'s' % names[kind], 'x', 'MC',
              math.floor(r_ * 50) / 100, F_S2C, note='Half the ratio today (%.2fx)' % r_)
        s.one('b_q_hi_' + kind, 'Bound: highest base-year %s over the latest quarter\'s' % names[kind], 'x', 'MC',
              math.ceil(r_ * 200) / 100, F_S2C, note='Twice the ratio today')
    param_bounds(b, s)
    s.one('b_life_lo', 'Bound: shortest R&D asset life', 'years', 'MC', 3, F_CNT,
          note='roic.py and the engine use six; the range other methods use')
    s.one('b_life_hi', 'Bound: longest R&D asset life', 'years', 'MC', 10, F_CNT)
    s.one('b_px_days', 'Bound: days the price may precede the valuation date', 'days', 'MC', 7, F_CNT)
    vdate = run.plan.get('valuation_date') or run.val.get('valuation_date')
    built_days = (b.built - day(vdate)).days if b.built and vdate else 0
    s.one('b_build_days', 'Bound: days the build may follow the valuation date', 'days', 'MC', max(0, built_days) + 31, F_CNT,
          note='A month past this build, so a date typed a year out trips it')
    pe = [x for x in (b.peers_pe() or []) if x and x > 0]
    s.one('b_pe_lo', 'Bound: lowest price over earnings on Peers', 'x', 'MC', math.floor(min(pe) / 3) if pe else 3, F_X,
          note='A third of the lowest today: a price in cents or a share count in thousands trips it')
    s.one('b_pe_hi', 'Bound: highest price over earnings on Peers', 'x', 'MC', math.ceil(max(pe) * 3) if pe else 200, F_X)
    cx_move, mg_move = _peer_moves(b)
    # Sized to the run (proposed rule R5): the larger of a floor and a quarter more than the largest move on Peers
    # today, rounded up to a whole point, so today's figures pass and a slipped decimal still trips it.
    s.one('b_cx', 'Bound: largest move in capex over revenue', '%', 'MC', max(0.10, math.ceil(cx_move * 125) / 100), F_PTS,
          note='Wide of every move on Peers today (the largest is %.1f points)' % (cx_move * 100))
    s.one('b_mg', 'Bound: largest move in operating margin on Peers', '%', 'MC', max(0.05, math.ceil(mg_move * 125) / 100), F_PTS,
          note='Wide of every move on Peers today (the largest is %.1f points)' % (mg_move * 100))
    lo_r, hi_r = _peer_revenue_ratios(b)
    s.one('b_rg_lo', 'Bound: lowest revenue over the year before on Peers', 'x', 'MC', math.floor(lo_r * 50) / 100, F_S2C,
          note='Half the lowest today (%.2fx)' % lo_r)
    s.one('b_rg_hi', 'Bound: highest revenue over the year before on Peers', 'x', 'MC', math.ceil(hi_r * 200) / 100, F_S2C,
          note='Twice the highest today (%.2fx)' % hi_r)
    s.one('earlier_cap', 'Ceiling of the earlier house rule for the return on new capital', '%', 'EC', 0.15, F_PCT,
          note='The rule from 15 to 26 November 2026: the median return, at most this')
    s.one('ix_ret', 'Market return on new capital, for the stylized S&P 500', '%', 'EC', valuation.MARKET_RETURN_ON_NEW_CAPITAL, F_PCT)
    s.one('ix_margin', 'Margin of the stylized index', '%', 'EC', .1, F_PCT, note='Cancels out of the ratio; the engine uses it')
    gv = b.extras.get('value_grid') or {}
    levels = gv.get('levels')
    if levels is None:
        m10 = run.definitions['base']['ebit_margins'][-1]
        # Whole points around the base year-ten margin; built from whole numbers so no two levels round alike.
        centre = int(round(m10 * 100))
        levels = [(centre + d) / 100.0 for d in (-3, -2, -1, 0, 1, 2)]
    b.grid_levels = list(levels)
    for q, lv in enumerate(levels):
        s.one('gl%d' % q, 'EBIT margin in year ten, level %d of the value grid' % (q + 1), '%', gv.get('source', 'MC'), lv, F_PCT,
              note='Levels the value grid on Sensitivity tests; illustrative' if q == 0 else None)
    # Every bound beside its value when built (round 12, M3): a bound loosened reads ERROR on Checks.
    for key in sorted(k, key=lambda x: k[x]):
        if k[key] >= b.bound_first and (key.startswith('b_') or key.startswith('bm_') or key.startswith('bml_')):
            r = k[key]
            fmt = s.ws['E%d' % r].number_format
            s.v('G', r, s.ws['E%d' % r].value, fmt)
            s.v('I', r, '=IF(E%d=G%d,0,1)' % (r, r), F_CNT)
            b.settings_rows.append(r)
    b.settings_rows.sort()
    s.gap()


def _typed_numbers(ws, r, cols):
    out = []
    for c in cols:
        cell = ws._cells.get((r, col(c)))
        if cell is not None and cell.data_type != 'f' and isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool):
            out.append(c)
    return out


def param_bounds(b, s):
    """Bounds on the typed figures of the case tables, the scenario settings, the rate columns and the R&D and
    margin paths, each sized to the run so that a slipped decimal or a rate typed as a whole number lands outside
    and a what-if of a few points does not (review 2, M1)."""
    run, plan, val = b.run, b.run.plan, b.run.val
    cases = [c for c in b.cases['cases'] if c['kind'] != 'alias']
    num = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)
    up = lambda x: math.ceil(x * 100 - 1e-9) / 100
    down = lambda x: math.floor(x * 100 + 1e-9) / 100
    s.one('b_add', 'Bound: growth or margin a case adds, either way', '%', 'MC', 0.10, F_PCT,
          note='Ten points: a case that adds a few points passes, a figure typed as a whole number does not')
    shifts = [abs(c['shift']) for c in cases if num(c['shift'])] + [abs(v.get('rf_shift') or 0) for v in b.cases['variants']]
    s.one('b_shift', 'Bound: change to every rate or to the Treasury rate, either way', '%', 'MC', max(0.05, up(2 * max(shifts + [0]))),
          F_RATE, note='Five points, or twice the run\'s widest move: a slipped decimal trips it')
    terms = [x.get('terminal_rate') for x in (val.get('convention_panel') or {}).get('rows', []) if num(x.get('terminal_rate'))]
    cal = val.get('discount_rate_calculation') or {}
    terms += [x for x in (cal.get('terminal_wacc'), cal.get('applied_wacc')) if num(x)]
    s.one('b_ret_lo', 'Bound: lowest fixed return on new capital', '%', 'MC', down(min(terms)) if terms else 0.05, F_RATE,
          note='The lowest terminal discount rate in the run, rounded down: a fixed return a tenth of itself trips it')
    fixed = [c['roic'] for c in cases if num(c['roic']) and c['roic_rule'] in (RETURN_RULES[1], RETURN_RULES[3])]
    fixed += [run.definitions[sk]['terminal_roic'] for sk in SCN if not run.definitions[sk].get('terminal_roic_follows_rate')
              and num(run.definitions[sk].get('terminal_roic'))]
    s.one('b_ret_hi', 'Bound: highest fixed return on new capital', '%', 'MC', max(0.5, up(2 * max(fixed + [0]))), F_RATE,
          note='Half, or twice the highest in the run: a return typed as a whole number trips it')
    margins = [c['roic'] for c in cases if num(c['roic']) and c['roic_rule'] == RETURN_RULES[2]]
    s.one('b_ret_m', 'Bound: highest margin of the return over the terminal rate', '%', 'MC', max(0.10, up(2 * max(margins + [0]))),
          F_RATE, note='Ten points, or twice the run\'s')
    prem = [v.get('premium') or 0 for v in b.cases['variants']]
    s.one('b_cp', 'Bound: highest country premium on the cost of equity', '%', 'MC', max(0.05, up(2 * max(prem + [0]))), F_RATE,
          note='Five points, or twice the run\'s premium')
    shares = [v for sk in SCN for v in (run.definitions[sk].get('rnd_share_path') or [])]
    s.one('b_rnd_hi', 'Bound: highest R&D share of revenue', '%', 'MC', min(1.0, up(2 * max(shares + [0]) + 0.05)), F_PCT,
          note='Twice the highest in the run plus five points')
    om = plan.get('operating_model')
    ebit = []
    if om is None or om.get('earnings_mode') != 'gross_profit_less_expenses':
        ebit = [v for sk in SCN for v in run.definitions[sk]['ebit_margins']]
    for over in (plan.get('counterfactuals') or {}).values():
        ebit += over.get('ebit_margins') or []
    gross = []
    if om and om.get('earnings_mode') == 'gross_profit_less_expenses':
        gross = [v for sk in SCN for comp in om['scenarios'][sk]['components'].values() for v in comp.get('gross_margins') or []]
        for over in (plan.get('counterfactuals') or {}).values():
            for comp in ((over.get('operating_overrides') or {}).get('components') or {}).values():
                gross += comp.get('gross_margins') or []
    # Lowest: an EBIT margin a third of the run's lowest, a gross margin half of it, or ten points below nil where the
    # run's own margins are near nil; a whole path typed a tenth of itself lands below (review 2, M1).
    for key, label, vals, part in (('mg', 'EBIT margin', ebit, 3.0), ('gm', 'gross margin', gross, 2.0)):
        if vals:
            s.one('b_%s_lo' % key, 'Bound: lowest %s a year' % label, '%', 'MC', down(min(min(vals) / part, 2 * min(vals) - 0.10)), F_PCT,
                  note='%s the lowest in the run, or ten points below twice it where that is lower' % (
                      'A third of' if part == 3 else 'Half'))
            s.one('b_%s_hi' % key, 'Bound: highest %s a year' % label, '%', 'MC', min(1.0, up(2 * max(vals) + 0.10)), F_PCT,
                  note='Twice the highest in the run plus ten points, at most 100%: a slipped decimal trips it')
    row = next((x for x in (val.get('price_requirements') or {}).get('rows') or [] if x.get('input') == 'ebit_margin'), {})
    lo, hi = (row.get('searched') or MARGIN_SHIFT_RANGE)
    s.one('b_need_lo', 'Bound: lowest margin added in every year the engine accepts', '%', 'EC', lo, F_PCT,
          note='The range of the engine\'s search for the margin the price requires')
    s.one('b_need_hi', 'Bound: highest margin added in every year the engine accepts', '%', 'EC', hi, F_PCT,
          note='A same-points margin solved past it is shown as n.a.: the engine searches no further')
    s.one('b_fac_case', 'Bound: largest move of a figure that defines one of the engine\'s cases, as a factor', 'x', 'MC', 4, F_S2C,
          note='A what-if moves such a figure less than fourfold; a slipped decimal moves it tenfold')
    s.one('b_fac', 'Bound: largest move of a dollar amount or share count from the saved run, as a factor', 'x', 'MC', 3, F_S2C,
          note='A what-if moves a balance or a dollar path by less than threefold; a slipped decimal moves it tenfold')


# Paths whose moves from one year to the next are bounded row by row (round 12), in two halves: the moves into years
# 2 to 5 (and from the base year into year 1, where the row holds it) and the moves into years 6 to 10. Each bound is
# the path's own largest move in that half plus a slack, so a path shifted or scaled as a whole passes, and a figure
# typed out of line with its neighbours trips, even late in a path whose first years move a lot.
PATH_SLACK = {'growth': 0.02, 'margin': 0.005, 'ratio': 0.005, 's2c': 0.25}
HALVES = (('early', 'years 1 to 5', 'F', 'K'), ('late', 'years 6 to 10', 'K', 'P'))


def path_rows(b, s):
    """(key, kind) of every forecast path a move bound covers: typed growth and margin rows, expense ratios, sales-to-capital."""
    k = s.k
    out = []
    typed = lambda x: s.ws._cells.get((k[x], col('G'))) is not None and s.ws['G%d' % k[x]].data_type != 'f'
    for x in sorted(k, key=lambda y: k[y]):
        if ((x.startswith('sg') and '_' in x) or x in ('g0', 'g1', 'g2') or x.startswith('cfg_')
                or re.fullmatch(r'cf\d+_g\d+', x)) and typed(x):
            out.append((x, 'growth'))
        elif ((x.startswith('sm') and '_' in x) or x in ('m0', 'm1', 'm2') or x.startswith('cfm_')
              or re.fullmatch(r'cf\d+_m\d+', x)) and typed(x):
            out.append((x, 'margin'))
        elif x.startswith('sxr'):
            out.append((x, 'ratio'))
        elif (x in ('s0', 's1', 's2') or x.startswith('s2cp_')) and typed(x):
            # A ratio held or ramped by formula from typed end points moves only as they do: a move test of it would
            # compare a figure with itself (review 2, M2); the end points carry the level bounds.
            out.append((x, 's2c'))
    return out


def path_bounds(b, s):
    """Two bounds per path (early and late moves); their values are set from the evaluated path, its own largest move
    in each half plus the slack (size_path_bounds)."""
    b.path_bound_rows = []
    for key, kind in path_rows(b, s):
        label = s.ws['B%d' % s.k[key]].value
        for half, words, a, z in HALVES:
            r = s.one('bm%s_%s' % ('' if half == 'early' else 'l', key), 'Bound: largest move, %s, %s' % (
                words, label[0].lower() + label[1:]), 'x' if kind == 's2c' else '%', 'MC', 0.0, F_S2C if kind == 's2c' else F_PTS,
                note=('Its own largest move in these years plus %s' % ('a quarter turn' if kind == 's2c' else
                                                                       '%.1f points' % (PATH_SLACK[kind] * 100))))
            b.path_bound_rows.append((r, s.k[key], kind, half))


def size_path_bounds(b, values):
    """Set each path's move bound from its evaluated figures (called once the workbook has been evaluated)."""
    s = b.s['Inputs']
    for r, pr, kind, half in getattr(b, 'path_bound_rows', []):
        cols = (['F'] if kind != 'growth' else []) + list(YC[:5]) if half == 'early' else list(YC[4:])
        xs = []
        for c in cols:
            cell = s.ws._cells.get((pr, col(c)))
            v = values.get(('Inputs', pr, col(c))) if cell is not None and cell.data_type == 'f' else (cell.value if cell else None)
            xs.append(v if isinstance(v, (int, float)) and not isinstance(v, bool) else None)
        moves = [abs(z - a) for a, z in zip(xs, xs[1:]) if a is not None and z is not None]
        own = max(moves) if moves else 0.0
        q = 100.0 if kind == 's2c' else 10000.0
        # Rounded up past the grid, so a move of exactly the slack passes in every program's comparison.
        bound = math.ceil((own + PATH_SLACK[kind]) * q + 1e-6) / q
        s.v('E', r, bound, s.ws['E%d' % r].number_format)
        s.v('G', r, bound, s.ws['E%d' % r].number_format)


def latest_kind(key):
    """The kind of a latest-quarter line by its key: cash, other claims, non-operating investments, or debt."""
    if key == 'o_cash':
        return 'cash'
    if 'nonop' in key:
        return 'nonop'
    if 'nci' in key or 'pref' in key:
        return 'claim'
    return 'debt'


QUARTER_KINDS = (('cash', 'cash_all'), ('debt', 'debt_all'), ('claim', 'claims_other'), ('nonop', 'nonop_all'))


def _quarter_ratios(b):
    """{kind: base-year balance over the latest quarter's}, for each kind both dates hold (cash, debt, claims, investments)."""
    lt = getattr(b, 'latest', None)
    if not lt:
        return {}
    kinds = {}
    for key, label, value, src, kind in b.bridge:
        kinds.setdefault('debt' if (kind == 'debt' or key == 'leases') else kind, []).append(value)
    latest = {}
    for key, label, value, cls in lt['lines']:
        latest[latest_kind(key)] = latest.get(latest_kind(key), 0.0) + value
    return {kind: sum(kinds[kind]) / latest[kind] for kind, _ in QUARTER_KINDS
            if kind in kinds and latest.get(kind) and sum(kinds[kind])}


def bases_tolerance(b):
    """The largest gap between a component base and its reported segment, rounded up to the next $50m."""
    gaps = b.extras.get('component_base_tolerance')
    return gaps if gaps is not None else 150


def _peer_revenue_ratios(b):
    """The lowest and highest revenue over the year before across the Peers sheet's fifteen-year series."""
    from .workbook_data import _values
    h = b.history or {}
    fys = [int(y['fiscal_year']) for y in (h.get('fiscal_years') or [])][-15:]
    rev, _ = _values(h, 'revenue')
    series = [[rev.get(fy) for fy in fys]]
    for rec in [c for c in (b.peers or {}).get('companies') or [] if c.get('role') == 'peer' and c.get('status') == 'included']:
        series.append([r.get('revenue') for r in ((rec.get('history') or {}).get('rows') or [])][:15])
    ratios = [s[i] / s[i - 1] for s in series for i in range(1, len(s)) if s[i] and s[i - 1]]
    return (min(ratios), max(ratios)) if ratios else (0.5, 2.0)


def _peer_moves(b):
    """The largest year-to-year move in capex over revenue and in operating margin across the Peers sheet's
    fifteen-year series: the subject from History's lines, each rival from its peer record."""
    from .workbook_data import _values
    series = []
    h = b.history or {}
    fys = [int(y['fiscal_year']) for y in (h.get('fiscal_years') or [])][-15:]
    rev, _ = _values(h, 'revenue')
    capex, _ = _values(h, 'capital_expenditure')
    oi, _ = _values(h, 'operating_income')
    series.append(([capex.get(fy) for fy in fys], [rev.get(fy) for fy in fys], [oi.get(fy) for fy in fys]))
    for rec in getattr(b, 'peer_rivals_data', None) or [c for c in (b.peers or {}).get('companies') or []
                                                          if c.get('role') == 'peer' and c.get('status') == 'included']:
        rows = (rec.get('history') or {}).get('rows') or []
        series.append(([r.get('capital_expenditure') for r in rows], [r.get('revenue') for r in rows],
                       [r.get('operating_income') for r in rows]))
    cx = mg = 0.0
    for cap, rv, op in series:
        for i in range(1, min(len(rv), 15)):
            if rv[i] and rv[i - 1]:
                if cap[i] is not None and cap[i - 1] is not None:
                    cx = max(cx, abs(cap[i] / rv[i] - cap[i - 1] / rv[i - 1]))
                if op[i] is not None and op[i - 1] is not None:
                    mg = max(mg, abs(op[i] / rv[i] - op[i - 1] / rv[i - 1]))
    return cx, mg


def _moves(b, what):
    run, plan = b.run, b.run.plan
    rows = []
    om = plan.get('operating_model')
    if what == 'growth':
        rows = [run.definitions[s]['growth_rates'] for s in SCN]
        if om:
            rows += [c['growth_rates'] for s in SCN for c in om['scenarios'][s]['components'].values()]
    elif what == 'margin':
        rows = [run.definitions[s]['ebit_margins'] for s in SCN]
        if om and om['earnings_mode'] == 'gross_profit_less_expenses':
            rows += [c['gross_margins'] for s in SCN for c in om['scenarios'][s]['components'].values()]
    else:
        rows = [run.definitions[s].get('sales_to_capital_path') or [run.definitions[s]['sales_to_capital']] * 10 for s in SCN]
    out = 0.0
    for row in rows:
        for a, z in zip(row, row[1:]):
            out = max(out, abs(z - a))
    return out


def _count_rows(s, key, label, terms, note=None):
    """A count of failing terms on one row, in parts under it when one formula would pass Excel's length."""
    terms = terms or ['0']
    groups, cur = [], []
    for t in terms:
        if cur and sum(len(u) + 1 for u in cur) + len(t) > 7000:
            groups.append(cur)
            cur = []
        cur.append(t)
    groups.append(cur)
    if len(groups) == 1:
        return s.one(key, label, 'count', None, '=' + '+'.join(groups[0]), F_CNT, note=note)
    r = s.row(key, label, 'count', None, note)
    rows = []
    for j, g in enumerate(groups):
        rows.append(s.one(None, '%s, part %d' % (label, j + 1), 'count', None, '=' + '+'.join(g), F_CNT, italic=True))
    s.put('E%d' % r, '=SUM(E%d:E%d)' % (rows[0], rows[-1]), fmt=F_CNT)
    return r


def params_out(b, s):
    """Counts of the typed figures of the case tables and the other parameters outside their bounds (review 2, M1)."""
    k, ws = s.k, s.ws
    ref = s.ref
    fixed = '$B$%d' % k['return_rules_1']
    higher = '$B$%d' % k['return_rules_3']
    margin = '$B$%d' % k['return_rules_2']
    yrs = 'COUNT($G$6:$P$6)'

    def ret(rule, cell):
        return ('IF(OR(%s=%s,%s=%s),IF(OR(%s<%s,%s>%s),1,0),IF(%s=%s,IF(OR(%s<=0,%s>%s),1,0),0))' % (
            rule, fixed, rule, higher, cell, ref('b_ret_lo'), cell, ref('b_ret_hi'), rule, margin, cell, cell, ref('b_ret_m')))
    terms = []
    cases = [c for c in b.cases['cases'] if c['kind'] != 'alias']
    for c in cases:
        r = b.case_rows[c['key']]
        typed = _typed_numbers(ws, r, 'FHILMNO')
        # A case the report's exhibits show (group 'extra') carries the exhibit catalog's own grid of margin paths, which
        # reaches past a what-if's ten points (a margin the price needs); its figures are tied to their built values
        # by case_figures, which reads a slipped decimal as ERROR whatever the level.
        for c_ in [x for x in typed if x in 'FHI' and c.get('group') != 'extra']:
            terms.append('IF(ABS(%s%d)>%s,1,0)' % (c_, r, ref('b_add')))
        for c_ in [x for x in typed if x in 'LM']:
            terms.append('IF(ABS(%s%d-%s)>%s,1,0)' % (c_, r, ref('mt'), ref('b_tax')))
        if 'N' in typed and 'O' in typed:
            terms.append('IF(OR(N{r}<1,N{r}>O{r},O{r}>{y}+{y},ROUND(N{r},0)<>N{r},ROUND(O{r},0)<>O{r}),1,0)'.format(r=r, y=yrs))
        rb = b.case_rows['b:' + c['key']]
        typed = _typed_numbers(ws, rb, 'GHJLM')
        if 'G' in typed:
            terms.append('IF(ABS(G%d)>%s,1,0)' % (rb, ref('b_shift')))
        if 'H' in typed:
            terms.append('IF(OR(H%d<%s,H%d>%s),1,0)' % (rb, ref('rf'), rb, ref('b_rate_hi')))
        if 'J' in typed:
            terms.append('IF(OR(J%d<-%s,J%d>%s),1,0)' % (rb, ref('b_add'), rb, ref('b_rate_hi')))
        if 'M' in typed:
            terms.append('IF(ABS(M%d)>%s,1,0)' % (rb, ref('b_add')))
        if 'L' in typed:
            terms.append(ret('K%d' % rb, 'L%d' % rb))
    _count_rows(s, 'case_out', 'Typed figures of the case tables outside their bounds', terms,
                note='Growth and margin added, tax, years, rate changes, one rate, stated growth and the return or margin')
    terms = []
    for j in range(3):
        r = k['set%d' % j]
        typed = _typed_numbers(ws, r, 'HJ')
        if 'H' in typed:
            terms.append('IF(OR(H%d<-%s,H%d>%s),1,0)' % (r, ref('b_add'), r, ref('b_rate_hi')))
        if 'J' in typed:
            terms.append(ret('I%d' % r, 'J%d' % r))
    for r in sorted(b.variant_rows.values()):
        typed = _typed_numbers(ws, r, 'EKL')
        if 'E' in typed:
            terms.append('IF(ABS(E%d)>%s,1,0)' % (r, ref('b_shift')))
        if 'K' in typed:
            terms.append('IF(ABS(K%d-%s)>%s,1,0)' % (r, ref('mt'), ref('b_tax')))
        if 'L' in typed:
            terms.append('IF(OR(L%d<0,L%d>%s),1,0)' % (r, r, ref('b_cp')))
    for x in sorted(k, key=lambda y: k[y]):
        r = k[x]
        typed = _typed_numbers(ws, r, YC)
        if not typed or len(typed) < len(YC):
            continue
        rng = 'G%d:P%d' % (r, r)
        if re.fullmatch(r'd[012]', x):
            terms.append('SUMPRODUCT(--(%s<0))+SUMPRODUCT(--(%s>%s))' % (rng, rng, ref('b_rnd_hi')))
        elif (re.fullmatch(r'm[012]', x) or x.startswith('cfm_')) and 'b_mg_lo' in k:
            terms.append('SUMPRODUCT(--(%s<%s))+SUMPRODUCT(--(%s>%s))' % (rng, ref('b_mg_lo'), rng, ref('b_mg_hi')))
        elif (re.fullmatch(r'sm\d+_\d+', x) or re.fullmatch(r'cf\d+_m\d+', x)) and 'b_gm_lo' in k:
            terms.append('SUMPRODUCT(--(%s<%s))+SUMPRODUCT(--(%s>%s))' % (rng, ref('b_gm_lo'), rng, ref('b_gm_hi')))
    for x in sorted(k):
        if x.startswith('ramp_') and _typed_numbers(ws, k[x], 'G'):
            terms.append('IF(OR(G{r}<1,G{r}>{y},ROUND(G{r},0)<>G{r}),1,0)'.format(r=k[x], y=yrs))
    for x in ('earlier_cap', 'ix_ret'):
        terms.append('IF(OR(%s<%s,%s>%s),1,0)' % (ref(x), ref('b_ret_lo'), ref(x), ref('b_ret_hi')))
    _count_rows(s, 'par_out', 'Other typed figures outside their bounds', terms,
                note='Scenario growth and returns, rate columns, R&D shares, margin paths, ramp years, return constants')
    case_figures(b, s)


def case_figures(b, s):
    """The figures that define the engine's own cases (a case's rate move, return, tax or ratio, a rate column's move,
    premium or beta) and the company's own readings the extras type on Inputs, each against its value when built: a
    what-if moves one by less than the bound factor, a slipped decimal moves it tenfold, also where the figure lands
    inside its level bound (review 2, M1)."""
    k, ws = s.k, s.ws
    cells = []
    for c in [c for c in b.cases['cases'] if c['kind'] != 'alias']:
        r = b.case_rows[c['key']]
        cells += [(r, x, c['label'], x) for x in _typed_numbers(ws, r, 'FHILM')]
        # The years of a case that sets its own horizon (a competitive advantage period): 20 typed as 2 is still a
        # whole number below the model years, which the level bound allows.
        cells += [(r, x, c['label'], x) for x in _typed_numbers(ws, r, 'NO') if ws['%s%d' % (x, r)].value != b.run.explicit]
        rb = b.case_rows['b:' + c['key']]
        cells += [(rb, x, c['label'], x) for x in _typed_numbers(ws, rb, 'GHJLM')]
    for v in b.cases['variants']:
        r = b.variant_rows[v['key']]
        cells += [(r, x, 'Rates ' + v['label'][0].lower() + v['label'][1:], x) for x in _typed_numbers(ws, r, 'EFGIJKL')]
    for x in sorted(k):
        if x.startswith('flat_') or (x.startswith('ramp_') and x[5:] not in SCN):
            cells += [(k[x], c_, ws['B%d' % k[x]].value, c_) for c_ in _typed_numbers(ws, k[x], 'EF')]
    # The company's own readings and case figures the extras type on Inputs (Walmart's fee grid, shares kept,
    # ceilings, readings by period): the same bound, so a slipped decimal in one reads ERROR (review 2, M1).
    for r in sorted(set(getattr(b, 'extras_input_rows', []))):
        cells += [(r, c_, ws['B%d' % r].value, c_) for c_ in _typed_numbers(ws, r, [L(i) for i in range(5, 18)])
                  if ws['%s%d' % (c_, r)].number_format not in (F_DATE, F_MON)]
    cells = [x for x in cells if ws['%s%d' % (x[1], x[0])].value]
    if not cells:
        s.one('case_fac', 'Figures of the engine\'s cases moved by the bound factor or more', 'count', None, '=0', F_CNT)
        return
    s.gap()
    s.sec('Figures of the engine\'s own cases against their values when built')
    hr = s.header_row('Figure', ['Value as built', 'Value now', 'Moved by the bound factor'], height=26)
    rows = []
    for r, c_, label, _ in cells:
        rr = s.row(None, '%s, column %s' % (label, c_), None, 'MC')
        cell = ws['%s%d' % (c_, r)]
        s.v('E', rr, cell.value, cell.number_format)
        s.v('F', rr, '=%s%d' % (c_, r), cell.number_format)
        s.v('G', rr, '=IF(OR(ABS(F%d)>ABS(E%d)*%s,ABS(F%d)*%s<ABS(E%d)),1,0)' % (rr, rr, s.ref('b_fac_case'), rr, s.ref('b_fac_case'), rr), F_CNT)
        rows.append(rr)
    s.one('case_fac', 'Figures of the engine\'s cases moved by the bound factor or more', 'count', None,
          '=SUM(G%d:G%d)' % (rows[0], rows[-1]), F_CNT)


def bounds_block(b, s):
    """Counts of typed inputs outside their bounds, read by Checks (rules 6.2 and 6.3; proposed rule R5)."""
    k = s.k
    s.sec('Inputs against their bounds, read by the Checks sheet')
    grows = ['G%d:P%d' % (k[x], k[x]) for x in sorted(k) if (x.startswith('sg') and '_' in x) or x in ('g0', 'g1', 'g2')
             or x.startswith('cfg_') or (x.startswith('cf') and '_g' in x and x.split('_g')[-1].isdigit())]
    parts = ['SUMPRODUCT(--(%s<%s))+SUMPRODUCT(--(%s>%s))' % (g, s.ref('b_g_lo'), g, s.ref('b_g_hi')) for g in grows]
    s.one('g_out', 'Growth figures outside the bounds', 'count', None, '=' + '+'.join(parts), F_CNT)

    def moves(kinds):
        out = []
        for br, pr, kind, half in b.path_bound_rows:
            if kind not in kinds:
                continue
            if half == 'early':
                start = 'F' if kind != 'growth' and s.ws._cells.get((pr, col('F'))) is not None and s.ws['F%d' % pr].value is not None else 'G'
                last = 'K'
            else:
                start, last = 'K', 'P'
            nxt, before = L(col(start) + 1), L(col(last) - 1)
            out.append('SUMPRODUCT(--(ABS(%s%d:%s%d-%s%d:%s%d)>$E$%d))' % (nxt, pr, last, pr, start, pr, before, pr, br))
        return out
    steps = moves(('growth',))
    if steps:
        s.one('g_steps', 'Growth moves from one year to the next beyond each path\'s bound', 'count', None, '=' + '+'.join(steps), F_CNT,
              note='Each path\'s own largest move in the run plus the slack in its bound')
    mparts = moves(('margin', 'ratio'))
    if mparts:
        s.one('m_steps', 'Margin and expense-ratio moves in a year beyond each path\'s bound', 'count', None, '=' + '+'.join(mparts),
              F_CNT, note='Every segment margin, the fee lines included, and every expense ratio')
    mrows = [x for x in sorted(k) if (x.startswith('sm') and '_' in x) or (x.startswith('bx') and x[2:].isdigit())
             or (x.startswith('sxr')) or x in ('m0', 'm1', 'm2')]
    ratio_rows = [x for x in mrows if not x.startswith('m')]
    if ratio_rows:
        s.one('ratio_out', 'Margins and expense ratios outside 0 to 1', 'count', None, '=' + '+'.join(
            'SUMPRODUCT(--(G%d:P%d<0))+SUMPRODUCT(--(G%d:P%d>1))' % (k[x], k[x], k[x], k[x]) for x in ratio_rows), F_CNT)
    # The engine's diagnostic ratios (one ratio in every year) take the bound on the engine's case figures instead:
    # sized over them, this bound would let a scenario's ratio typed ten times over pass.
    srows = ['s0', 's1', 's2'] + [x for x in k if x.startswith('s2cp_')]
    s.one('s_out', 'Sales-to-capital outside the bounds or moving beyond each path\'s bound', 'count', None, '=' + '+'.join(
        'SUMPRODUCT(--(G%d:P%d<%s))+SUMPRODUCT(--(G%d:P%d>%s))' % (k[x], k[x], s.ref('b_s_lo'), k[x], k[x], s.ref('b_s_hi'))
        for x in srows) + ''.join('+' + m for m in moves(('s2c',))), F_CNT)
    taxes = 'E%d:F%d' % (k['set0'], k['set2'])
    s.one('tax_out', 'Tax rates more than the bound from the marginal rate', 'count', None,
          '=SUMPRODUCT(--(ABS(%s-%s)>%s))' % (taxes, s.ref('mt'), s.ref('b_tax')), F_CNT)
    betas = []
    if 'sec_first' in k:
        betas.append('E%d:E%d' % (k['sec_first'], k['sec_last']))
    betas.append('E%d' % k['bT'])
    betas.append('I%d:I%d' % (b.variant_first, b.variant_last))
    # COUNTIF skips blanks and text, so a column with no beta in it counts nothing.
    s.one('beta_out', 'Betas outside the bounds', 'count', None, '=' + '+'.join(
        'COUNTIF(%s,"<"&%s)+COUNTIF(%s,">"&%s)' % (x, s.ref('b_beta_lo'), x, s.ref('b_beta_hi')) for x in betas), F_CNT)
    if 'sec_first' in k:
        s.one('w_out', 'Industry weights outside 0 to 1, or not summing to 1', 'count', None,
              '=SUMPRODUCT(--(F%d:F%d<0))+SUMPRODUCT(--(F%d:F%d>1))+IF(ABS(F%d-1)>%s,1,0)' % (
                  k['sec_first'], k['sec_last'], k['sec_first'], k['sec_last'], k['w_sum'], s.ref('tol_r')), F_CNT)
    rates = 'F%d:G%d' % (b.variant_first, b.variant_last)
    debt = 'J%d:J%d' % (b.variant_first, b.variant_last)
    s.one('rate_out', 'Rates, premiums and debt costs outside the bounds', 'count', None,
          '=SUMPRODUCT(--(%s<0))+SUMPRODUCT(--(%s>%s))+SUMPRODUCT(--(%s<0))+SUMPRODUCT(--(%s>%s))+SUMPRODUCT(--(ABS(%s-F%d:F%d)>%s))'
          '+IF(OR(%s<%s,%s>%s),1,0)' % (
              rates, rates, s.ref('b_rate_hi'), debt, debt, s.ref('b_rate_hi'), debt, b.variant_first, b.variant_last, s.ref('b_kd'),
              s.ref('mt'), s.ref('b_mt_lo'), s.ref('mt'), s.ref('b_mt_hi')), F_CNT,
          note='Treasury rates, premiums and debt costs from 0 to the bound, debt cost near the Treasury rate, marginal tax in its band')
    s.one('date_ok', 'Price date on or before the valuation date and close to it, build date after it (1 = yes)', 'count', None,
          '=IF(AND(%s<=%s,%s-%s<=%s,%s>=%s,%s-%s<=%s),1,0)' % (
              s.ref('px_date'), s.ref('val_date'), s.ref('val_date'), s.ref('px_date'), s.ref('b_px_days'),
              s.ref('built'), s.ref('val_date'), s.ref('built'), s.ref('val_date'), s.ref('b_build_days')), F_CNT)
    # The engine's conventions (round 12, M4): R&D life in its range, the hold at least a year, the glide ending
    # within the forecast, and the index and earlier-rule constants between nil and one.
    s.one('ec_ok', 'Engine conventions inside their bounds (1 = yes)', 'count', None,
          '=IF(AND(%s>=%s,%s<=%s,%s>=1,%s<=COUNT($G$6:$P$6),%s>=0,%s<=%s,%s>0,%s<=1,%s>0,%s<=1,%s>0,%s<=1),1,0)' % (
              s.ref('life'), s.ref('b_life_lo'), s.ref('life'), s.ref('b_life_hi'), s.ref('hold'), s.ref('end'),
              s.ref('min_spread'), s.ref('min_spread'), s.ref('b_rate_hi'), s.ref('earlier_cap'), s.ref('earlier_cap'),
              s.ref('ix_ret'), s.ref('ix_ret'), s.ref('ix_margin'), s.ref('ix_margin')), F_CNT,
          note='R&D life between its bounds, years held at least one, the glide ending within the forecast years')
    # A rule that needs a figure carries one (round 12, m4): a stated growth, or a fixed return or margin.
    g_rules, r_rules = b.rule_ranges['growth_rules'], b.rule_ranges['return_rules']
    a, z = k['set0'], k['set2']
    first_g = g_rules.split(':')[0]
    rr = r_rules.split(':')
    r0 = rr[0]
    r_last = '$B$%d' % int(rr[1].split('$')[-1])
    s.one('rule_gaps', 'Rules that need a figure and have none', 'count', None,
          '=SUMPRODUCT((G%d:G%d<>%s)*(H%d:H%d=""))+SUMPRODUCT((I%d:I%d<>%s)*(I%d:I%d<>%s)*(J%d:J%d=""))' % (
              a, z, first_g, a, z, a, z, r0, a, z, r_last, a, z), F_CNT,
          note='A stated growth with no figure, or a fixed return or margin with none, would read as nil')
    params_out(b, s)
    # Shares (round 12, B1): the dilutive increment between nil and its bound share of shares outstanding, and the
    # basic average near shares outstanding; each a typed figure against another typed figure, never itself.
    s.put('E%d' % k['dil_ok'], '=IF(AND(E%d>=0,E%d<=%s*E%d),1,0)' % (k['sh_dil'], k['sh_dil'], s.ref('b_dil'), k['sh_out']), fmt=F_CNT)
    s.put('E%d' % k['bas_ok'], '=IF(ABS(E%d/E%d-1)<=%s,1,0)' % (k['bas_w'], k['sh_out'], s.ref('tol_sh')), fmt=F_CNT)
    if 'dil_hist' in k:
        s.put('E%d' % k['dil_rep_ok'], '=IF(ABS(E%d/E%d-1)<=%s,1,0)' % (k['dil_w'], k['dil_hist'], s.ref('tol_hist')), fmt=F_CNT)
    if 'o_big' in k:
        s.put('E%d' % k['o_big'], '=' + '+'.join('IF(ABS(E%d)>%s*%s,1,0)' % (k[key], s.ref('b_bridge'), s.ref('mve'))
                                                 for key, _, _, _ in b.latest['lines']), fmt=F_CNT)
    if 'o_sh_ok' in k:
        s.put('E%d' % k['o_sh_ok'], '=IF(ABS(E%d/E%d-1)<=%s,1,0)' % (k['o_sh'], k['sh_out'], s.ref('tol_sh')), fmt=F_CNT)
    if 'q_out' in k:
        terms = ['IF(AND(E%d<>0,E%d<>0),IF(OR(E%d/E%d<%s,E%d/E%d>%s),1,0),0)' % (
            k[a_], k['o_k_' + kind], k[a_], k['o_k_' + kind], s.ref('b_q_lo_' + kind), k[a_], k['o_k_' + kind], s.ref('b_q_hi_' + kind))
            for kind, a_ in QUARTER_KINDS if a_ in k and 'o_k_' + kind in k and 'b_q_lo_' + kind in k]
        s.put('E%d' % k['q_out'], ('=' + '+'.join(terms)) if terms else '=0', fmt=F_CNT)
    if 'q_tie' in k:
        s.put('E%d' % k['q_tie'], '=' + '+'.join('IF(ABS(E%d-E%d)>%s,1,0)' % (k[key], k['tie_' + key], s.ref('tol_m'))
                                                 for key in b.same_day_ties), fmt=F_CNT)
    s.gap()


# ================================================================ WACC
def build_wacc(b):
    I = b.s['Inputs']
    variants = b.cases['variants']
    vc = [L(5 + i) for i in range(len(variants))]
    note = L(5 + len(variants))
    s = Sheet(b, 'WACC', 'Cost of capital', [2, 42, 9, 8] + [13] * len(variants) + [40], 'A6', note, note, 6)
    b.s['WACC'] = s
    s.vc = dict(zip([v['key'] for v in variants], vc))
    b.wacc_cols = vc
    k = s.k
    s.put('B6', 'Rates', bold=True)
    for c, v in zip(vc, variants):
        s.put('%s6' % c, '=Inputs!$B$%d' % b.variant_rows[v['key']], bold=True, h='right', wrap=True)
    s.ws.row_dimensions[6].height = 39
    s.border(6, 2, col(note), bottom=THIN)
    s.r = 8
    s.sec('Inputs brought in')
    for key, label, src_col, fmt, unit in (('rf', 'Treasury rate', 'F', F_RATE, '%'), ('erp', 'Equity risk premium', 'G', F_RATE, '%'),
                                           ('beta_kind', 'Beta used', 'H', F_TXT, None), ('beta_m', 'Measured or stated beta', 'I', F_BETA, 'x'),
                                           ('kd', 'Pretax cost of debt', 'J', F_RATE, '%'), ('mt', 'Marginal tax rate', 'K', F_PCT, '%'),
                                           ('cp', 'Country premium on the cost of equity', 'L', F_RATE, '%')):
        r = s.row(key, label, unit)
        for c, v in zip(vc, variants):
            vr = b.variant_rows[v['key']]
            if key == 'cp' and I.ws['L%d' % vr].value is None:
                continue
            if key == 'beta_m' and I.ws['I%d' % vr].value is None:
                continue
            s.v(c, r, '=Inputs!$%s$%d' % (src_col, vr), fmt, h='right' if fmt == F_TXT else None)
    if b.beta_kind == 'bottom_up_sector_weighted':
        for i in range(I.k['sec_last'] - I.k['sec_first'] + 1):
            s.one('sb%d' % i, 'Industry beta: %s' % I.ws['B%d' % (I.k['sec_first'] + i)].value, 'x', None,
                  '=Inputs!$E$%d' % (I.k['sec_first'] + i), F_BETA)
        for i in range(I.k['sec_last'] - I.k['sec_first'] + 1):
            s.one('sw%d' % i, 'Weight: %s' % I.ws['B%d' % (I.k['sec_first'] + i)].value, '%', None,
                  '=Inputs!$F$%d' % (I.k['sec_first'] + i), F_PCT)
    s.one('bT', 'Unlevered beta of the whole market', 'x', None, I.link('bT'), F_BETA)
    s.one('mve', 'Market value of equity', '$m', None, I.link('mve'), F_M)
    s.one('debt', 'Debt, including finance leases', '$m', None, I.link('debt_all'), F_M, note='A claim, so negative')
    s.one('cash', 'Cash the engine selects', '$m', None, I.link('cash_all'), F_M, note='For the cash correction of a measured beta')
    s.one('term_no', 'Rate path: 1 glides to the market rate, 2 holds one rate', 'count', None, I.link('term_no'), F_CNT)
    for i, opt in enumerate(('Industry mix', 'Measured issuer beta', 'Stated unlevered beta')):
        s.one('bopt%d' % i, 'Beta option %d' % (i + 1), None, None, '=Inputs!$B$%d' % I.k['beta_opt_%d' % i], F_TXT, h='right')
    s.gap()
    s.sec('Capital structure at market value')
    e = lambda key: '$E$%d' % k[key]
    s.one('de', 'Debt to equity', '%', None, '=ABS(%s)/%s' % (e('debt'), e('mve')), F_PCT, italic=True)
    s.one('we', 'Weight of equity', '%', None, '=%s/(%s+ABS(%s))' % (e('mve'), e('mve'), e('debt')), F_PCT)
    s.one('wd', 'Weight of debt', '%', None, '=ABS(%s)/(%s+ABS(%s))' % (e('debt'), e('mve'), e('debt')), F_PCT)
    r = s.one('wsum', 'Sum of the weights', '%', None, '=SUM(%s:%s)' % (e('we'), e('wd')), F_PCT, bold=True)
    s.total_border(r, 'E', 'E')
    s.one('w_ok', 'Both weights lie between 0 and 1 (1 = yes)', 'count', None,
          '=IF(AND(%s>=0,%s<=1,%s>=0,%s<=1),1,0)' % (e('we'), e('we'), e('wd'), e('wd')), F_CNT)
    s.one('cashf', 'Cash as a share of equity and debt', '%', None, '=%s/(%s+ABS(%s))' % (e('cash'), e('mve'), e('debt')), F_PCT)
    s.gap()
    s.sec('Discount rates')

    def across(key, label, unit, fmt, f, note=None, bold=False):
        r = s.row(key, label, unit, None, note, bold=bold)
        for c in vc:
            s.v(c, r, f(c), fmt, bold=bold)
        return r
    if b.beta_kind == 'bottom_up_sector_weighted':
        n = I.k['sec_last'] - I.k['sec_first']
        mix = 'SUMPRODUCT($E$%d:$E$%d,$E$%d:$E$%d)' % (k['sb0'], k['sb%d' % n], k['sw0'], k['sw%d' % n])
    else:
        mix = '0'
    across('bu', 'Unlevered beta', 'x', F_BETA, lambda c: '=IF(%s%d=$E$%d,%s,IF(%s%d=$E$%d,%s%d/(1+(1-%s%d)*$E$%d)/(1-$E$%d),%s%d))' % (
        c, k['beta_kind'], k['bopt0'], mix, c, k['beta_kind'], k['bopt1'], c, k['beta_m'], c, k['mt'], k['de'], k['cashf'], c, k['beta_m']),
        note='Industry mix, a measured beta unlevered and corrected for cash, or a stated beta')
    across('bl', 'Relevered beta', 'x', F_BETA, lambda c: '=%s%d*(1+(1-%s%d)*$E$%d)' % (c, k['bu'], c, k['mt'], k['de']),
           note='Unlevered beta x (1 + (1 - tax) x debt to equity)')
    across('coe', 'Cost of equity', '%', F_RATE, lambda c: '=%s%d+%s%d*%s%d+%s%d' % (c, k['rf'], c, k['bl'], c, k['erp'], c, k['cp']))
    across('kdat', 'After-tax cost of debt', '%', F_RATE, lambda c: '=%s%d*(1-%s%d)' % (c, k['kd'], c, k['mt']))
    across('wacc', 'Initial discount rate', '%', F_RATE, lambda c: '=$E$%d*%s%d+$E$%d*%s%d' % (k['we'], c, k['coe'], k['wd'], c, k['kdat']),
           bold=True, note='Applies in the early forecast years')
    across('blT', 'Relevered beta of the whole market', 'x', F_BETA, lambda c: '=$E$%d*(1+(1-%s%d)*$E$%d)' % (k['bT'], c, k['mt'], k['de']))
    across('coeT', 'Cost of equity at that beta', '%', F_RATE, lambda c: '=%s%d+%s%d*%s%d+%s%d' % (c, k['rf'], c, k['blT'], c, k['erp'], c, k['cp']))
    across('waccT_g', 'Terminal rate on the glide', '%', F_RATE, lambda c: '=$E$%d*%s%d+$E$%d*%s%d' % (k['we'], c, k['coeT'], k['wd'], c, k['kdat']))
    across('waccT', 'Terminal discount rate', '%', F_RATE, lambda c: '=CHOOSE($E$%d,%s%d,%s%d)' % (k['term_no'], c, k['waccT_g'], c, k['wacc']),
           bold=True, note='Reached in year ten; used for the terminal value')
    across('rfe', 'Treasury rate plus the premium', '%', F_RATE, lambda c: '=%s%d+%s%d' % (c, k['rf'], c, k['erp']),
           note='Damodaran\'s default terminal rate, for comparison')
    across('spread', 'Cost of debt less the Treasury rate', '%', F_RATE, lambda c: '=%s%d-%s%d' % (c, k['kd'], c, k['rf']))
    s.gap()
    s.sec('For the Checks sheet')
    across('wacc_chk', 'Initial rate rebuilt: the equity weight at its cost, the rest at the cost of debt', '%', F_RATE,
           lambda c: '=$E$%d*%s%d+(1-$E$%d)*%s%d' % (k['we'], c, k['coe'], k['we'], c, k['kdat']))
    s.one('wacc_sum', 'Initial rates, every column', '%', None, '=SUM(E%d:%s%d)' % (k['wacc'], vc[-1], k['wacc']), '0.000000%_)')
    s.one('wacc_chk_sum', 'The same rebuilt', '%', None, '=SUM(E%d:%s%d)' % (k['wacc_chk'], vc[-1], k['wacc_chk']), '0.000000%_)',
          note='A rate typed over its formula leaves the two apart')
    s.error_count()
    return s


# ================================================================ the projection block
class Block(object):
    """Row numbers of one block, by key."""

    def __init__(self, case, kind):
        self.case, self.kind, self.k = case, kind, {}

    def __getitem__(self, key):
        return self.k[key]


FULL_ORDER = ['xflag', 'mflag', '#Free cash flow to the firm', 'g', 's2c', 'rev', 'ramp', 'mfin', 'mg', 'trate', 'ebit', 'tax',
              'nopat', 'rnds', 'rnd', 'nopat2', 'rx', 'rf2', 'rl', 'fcff', 'reinv', '-', '#Discounting', 'hold', 'rate', 'rT', 'df', 'pv',
              '-', '#Value per share', 'gT', 'roic', 'tv', 'spv', 'pvtv', 'ev', 'bridge', 'eq', 'sh', 'vps', 'px', 'ratio', 'cagr',
              'm10', '-', '#Margin the market price requires', 'mvx', 'mvs', 'need', 'avg', 'req', 'need_r', 'y10', 'avg_r', 'slope', 'lin_s', 'lin_r', 'req_x', 'y10_x',
              '-', '#Tests read by the Checks sheet', 'ok_g', 'ok_eq']
BAND2 = ['xflag2', 'mflag2', 'g2', 'rev2', 'ebit2', 'tax2', 'nopat2b', 'rx2', 'rf2b', 'fcff2', 'rate2', 'df2', 'pv2', 'mvx2', 'mvs2']


def _layout(start, sections, ext, header):
    """Row numbers of a block before it is written, so every formula can name any row of it."""
    k, r = {}, start + (1 if header else 0)
    for item in FULL_ORDER:
        if item == '-':
            r += 1 if sections else 0
        elif item.startswith('#'):
            r += 1 if sections else 0
        else:
            k[item] = r
            r += 1
    if ext:
        r += 1
        for item in BAND2:
            k[item] = r
            r += 1
    return k


def write_full(s, spec, b, ext=False):
    """A full recalculation: the forecast, steady-state years, discounting and the continuing value.

    ``spec`` gives formula fragments for the drivers: growth(c), margin(c) and s2c(c) for the explicit
    years, margin_at_final and rnd_final (the margin and R&D share at the last explicit year), and the
    scalar cells as text: growth_add, margin_add, ramp, tax, ttax, explicit, model, initial, terminal, gT,
    roic (formulas of this block's own rows, given as functions of the layout), rnd_factor, hold, end, life,
    rev0, bridge, shares, price, year (row of forecast-year numbers), period (row 7) and year2.
    """
    blk = Block(spec.get('case'), 'full')
    sections = bool(spec.get('section'))
    k = _layout(s.r, sections, ext, bool(spec.get('header')))
    blk.k = k
    notes = bool(spec.get('notes'))
    Y, Y2, PER = spec['year'], spec.get('year2'), spec['period']
    E = lambda key: '$E$%d' % k[key]
    Q = lambda key: '$Q$%d' % k[key]
    yr = lambda c: '%s$%d' % (c, Y)
    gT, roic = E('gT'), E('roic')
    last = lambda key: 'SUMPRODUCT(--($G$%d:$P$%d=%s),G%d:P%d)' % (Y, Y, E('mflag'), k[key], k[key]) + (
        '+SUMPRODUCT(--($G$%d:$P$%d=%s),G%d:P%d)' % (Y2, Y2, E('mflag'), k[key + '2'], k[key + '2']) if ext else '')
    rate_f = lambda c, ycell, mf: '%s*(%s+(%s-%s)*IF(%s>%s,MIN(1,MAX(0,(%s-%s)/(%s-%s))),IF(%s>%s,1,0)))' % (
        mf, E('rate'), Q('rate'), E('rate'), Q('hold'), E('hold'), ycell, E('hold'), Q('hold'), E('hold'), ycell, E('hold'))
    X = lambda c: '%s%d' % (c, k['xflag'])
    M = lambda c: '%s%d' % (c, k['mflag'])
    share_final = 'INDEX($G$%d:$P$%d,MIN(%s,$P$%d))' % (k['ramp'], k['ramp'], E('xflag'), Y)
    rows = {
        'xflag': ('Explicit forecast year (1 = yes)', 'count', F_CNT, dict(e=spec['explicit'], g=lambda c, p: '=IF(%s<=%s,1,0)' % (yr(c), E('xflag')))),
        'mflag': ('Year in the model (1 = yes)', 'count', F_CNT, dict(e=spec['model'], g=lambda c, p: '=IF(%s<=%s,1,0)' % (yr(c), E('mflag')),
                                                                      note='Years after the forecast are steady-state years')),
        'g': ('Revenue growth', '%', F_PCT, dict(e=spec['growth_add'], g=lambda c, p: '=%s*(%s+%s)+(%s-%s)*%s' % (
            X(c), spec['growth'](c), E('g'), M(c), X(c), gT), note='Column E: growth added in every forecast year')),
        's2c': ('Sales per $1 of new capital', 'x', F_S2C, dict(g=lambda c, p: '=%s' % spec['s2c'](c))),
        'rev': ('Revenue', '$m', F_M, dict(f='=%s' % spec['rev0'], g=lambda c, p: '=%s*%s%d*(1+%s%d)' % (M(c), p, k['rev'], c, k['g']),
                                            q='=' + last('rev'))),
        'ramp': ('Share of a rise to year ten reached', '%', F_PCT, dict(e=spec['ramp'], italic=True, g=lambda c, p: '=(%s-1)/($P$%d-1)' % (yr(c), Y),
                                                                     note='Column E: margin added by year ten in equal steps, nil in year 1')),
        'mfin': ('EBIT margin in the last forecast year, held after it', '%', F_PCT, dict(
            e='=%s%s+%s*%s' % (spec['margin_at_final'], '' if spec['margin_add'] == '0' else '+' + spec['margin_add'], E('ramp'),
                               share_final))),
        'mg': ('EBIT margin', '%', F_PCT, dict(e=('=' + spec['margin_add']) if not spec['margin_add'].startswith('=') else spec['margin_add'],
                                               g=lambda c, p: '=%s*(%s+%s+%s*%s%d)+(%s-%s)*%s' % (
                                                   X(c), spec['margin'](c), E('mg'), E('ramp'), c, k['ramp'], M(c), X(c), E('mfin')),
                                               q='=%s' % E('mfin'), note='Column E: margin added in every forecast year')),
        'ebit': ('EBIT', '$m', F_M, dict(g=lambda c, p: '=%s%d*%s%d' % (c, k['rev'], c, k['mg']), q='=Q%d*Q%d' % (k['rev'], k['mg']))),
        'trate': ('Tax rate on EBIT', '%', F_PCT, dict(e=spec['tax'], q=spec['ttax'], italic=True,
                                                       g=lambda c, p: '=%s*%s+(%s-%s)*%s' % (X(c), E('trate'), M(c), X(c), Q('trate')),
                                                       note='Column E: the forecast rate; column Q: the rate after the forecast')),
        'tax': ('Cash taxes on EBIT', '$m', F_M, dict(g=lambda c, p: '=-MAX(%s%d,0)*%s%d' % (c, k['ebit'], c, k['trate']),
                                                      q='=-Q%d*Q%d' % (k['ebit'], k['trate']), note='No tax credit on a loss, as the engine')),
        'nopat': ('NOPAT', '$m', F_M, dict(g=lambda c, p: '=SUM(%s%d:%s%d)' % (c, k['ebit'], c, k['tax']), q='=SUM(Q%d:Q%d)' % (k['ebit'], k['tax']))),
        'rnds': ('Share of R&D that is net investment, at growth after the forecast', '%', F_PCT, dict(
            e='=IF(%s=0,0,1-(1-(1+%s)^-%s)/(%s*%s))' % (gT, gT, spec['life'], gT, spec['life']))),
        'rnd': ('Net R&D investment added back after the forecast', '$m', F_M, dict(
            e=('=MIN(%s,MAX(0,1-%s))*%s' % (spec['rnd_final'], E('mfin'), spec['rnd_factor']), F_PCT),
            q='=%s*Q%d*%s' % (E('rnd'), k['rev'], E('rnds')),
            note='Column E: R&D share of revenue in the last forecast year, at most one less the margin')),
        'nopat2': ('NOPAT including net R&D investment', '$m', F_M, dict(bold=True, total=True,
                                                                         g=lambda c, p: '=SUM(%s%d:%s%d)' % (c, k['nopat'], c, k['rnd']),
                                                                         q='=SUM(Q%d:Q%d)' % (k['nopat'], k['rnd']))),
        'rx': ('Investment for the year\'s own growth', '$m', F_M, dict(g=lambda c, p: '=-%s*(%s%d-%s%d)/%s%d' % (
            X(c), c, k['rev'], p, k['rev'], c, k['s2c']))),
        'rf2': ('Investment for the following year\'s growth', '$m', F_M, dict(
            e=('=%s*(1-%s)/%s' % (E('mfin'), Q('trate'), roic), F_S2C),
            g=lambda c, p: '=-(%s-%s)*(1-IF(%s=%s,1,0))*%s%d*%s*%s' % (M(c), X(c), yr(c), E('mflag'), c, k['rev'], gT, E('rf2')),
            q='=-Q%d*%s/%s' % (k['nopat2'], gT, roic),
            note='Column E: capital per dollar of added revenue after the forecast; column Q: NOPAT x growth / return')),
        'rl': ('Own growth funded a year late, with a year\'s return', '$m', F_M, dict(
            g=lambda c, p: '=-IF(%s=%s+1,1,0)*%s*(%s%d-%s%d)*%s*(1+%s%d)' % (yr(c), E('xflag'), M(c), c, k['rev'], p, k['rev'], E('rf2'), c, k['rate']))),
        'fcff': ('Free cash flow to the firm', '$m', F_M, dict(bold=True, total=True, g=lambda c, p: '=SUM(%s%d:%s%d)' % (c, k['nopat2'], c, k['rl']),
                                                               q='=SUM(Q%d:Q%d)' % (k['nopat2'], k['rl']))),
        'reinv': ('Net new investment, the three lines above', '$m', F_M, dict(
            g=lambda c, p: '=SUM(%s%d:%s%d)' % (c, k['rx'], c, k['rl']), q='=SUM(Q%d:Q%d)' % (k['rx'], k['rl']))),
        'hold': ('Years at the initial rate; the year the terminal rate is reached', 'years', F_CNT, dict(
            e='=IF(%s>%s,%s,MAX(%s,%s-(%s-%s)))' % (E('mflag'), spec['end'], spec['hold'], spec['hold'], E('mflag'), spec['end'], spec['hold']),
            q='=IF(%s>%s,%s,%s)' % (E('mflag'), spec['end'], spec['end'], E('mflag')),
            note='Column E: years held; column Q: the year the terminal rate applies from')),
        'rate': ('Discount rate', '%', F_RATE, dict(e=spec['initial'], q=spec['terminal'], g=lambda c, p: '=' + rate_f(c, yr(c), M(c)),
                                                    note='Column E: initial rate; column Q: terminal rate; equal steps in between')),
        'rT': ('Terminal discount rate', '%', F_RATE, dict(e='=Q%d' % k['rate'], italic=True,
                                                          note='The rate after the forecast, in column E for a reader of column E')),
        'df': ('Discount factor', 'x', F_DF, dict(e='=(1+$G$%d)^(1-G$%d)' % (k['rate'], PER),
                                                   g=lambda c, p: ('=%s/(1+%s%d)' % (E('df'), c, k['rate'])) if c == 'G' else '=%s%d/(1+%s%d)' % (p, k['df'], c, k['rate']),
                                                   note='Column E: year-1 rate over the part of the year before the valuation date; year 1 starts the chain')),
        'pv': ('Present value of cash flow', '$m', F_M, dict(g=lambda c, p: '=%s%d*%s$%d*%s%d*%s' % (c, k['fcff'], c, PER, c, k['df'], M(c)),
                                                             note='Year 1 counts only the part after the valuation date; each year discounted from its end')),
        'gT': ('Growth after the forecast', '%', F_RATE, dict(e=spec['gT'])),
        'roic': ('Return on new capital after the forecast', '%', F_RATE, dict(e=spec['roic'](k))),
        'tv': ('Terminal value at the end of the last model year', '$m', F_M, dict(
            e='=IF(%s=1,Q%d/Q%d,Q%d*(1-%s/%s)/(Q%d-%s))' % (spec['roic_rule_no'], k['nopat2'], k['rate'], k['nopat2'], gT, roic,
                                                         k['rate'], gT),
            note='NOPAT x (1 - growth / return) / (terminal rate - growth); NOPAT over the rate when the return is the rate')),
        'spv': ('Present value of cash flows in the model years', '$m', F_M, dict(
            e='=SUM(G%d:P%d)' % (k['pv'], k['pv']) + ('+SUM(G%d:P%d)' % (k['pv2'], k['pv2']) if ext else ''))),
        'pvtv': ('Present value of terminal value', '$m', F_M, dict(e='=%s*(%s)' % (E('tv'), last('df')))),
        'ev': ('Enterprise value', '$m', F_M, dict(e='=SUM(E%d:E%d)' % (k['spv'], k['pvtv']), bold=True, key_output=True)),
        'bridge': ('Equity bridge items, net', '$m', F_M, dict(e='=%s' % spec['bridge'])),
        'eq': ('Equity value', '$m', F_M, dict(e='=SUM(E%d:E%d)' % (k['ev'], k['bridge']), bold=True, key_output=True)),
        'sh': ('Diluted shares', 'm shares', F_SH, dict(e='=%s' % spec['shares'])),
        'vps': ('Value per share', '$', F_PS, dict(e='=E%d/E%d' % (k['eq'], k['sh']), bold=True, key_output=True)),
        'px': ('Market price', '$', F_PS, dict(e='=%s' % spec['price'])),
        'ratio': ('Value per share as a share of the market price', '%', F_PCT, dict(e='=E%d/E%d' % (k['vps'], k['px']), italic=True)),
        'cagr': ('Revenue growth a year over the model years', '%', F_PCT, dict(e='=(Q%d/F%d)^(1/%s)-1' % (k['rev'], k['rev'], E('mflag')), italic=True)),
        'm10': ('EBIT margin in the last forecast year', '%', F_PCT, dict(e='=%s' % E('mfin'), italic=True)),
        'mvx': ('Value of a point of margin in each forecast year', '$m', F_M, dict(
            g=lambda c, p: '=%s*%s%d*(1-%s%d)*%s$%d*%s%d' % (X(c), c, k['rev'], c, k['trate'], c, PER, c, k['df']),
            note='Exact while EBIT stays positive: value rises in a straight line with the margin')),
        'mvs': ('Value of a point of margin after the forecast', '$m', F_M, dict(
            g=lambda c, p: '=(%s-%s)*(1-%s)*(%s%d-(1-IF(%s=%s,1,0))*%s%d*%s/%s-IF(%s=%s+1,1,0)*(%s%d-%s%d)*(1+%s%d)/%s)*%s$%d*%s%d' % (
                M(c), X(c), Q('trate'), c, k['rev'], yr(c), E('mflag'), c, k['rev'], gT, roic, yr(c), E('xflag'),
                c, k['rev'], p, k['rev'], c, k['rate'], roic, c, PER, c, k['df']),
            q='=IF(%s=1,Q%d*(1-%s)/Q%d,Q%d*(1-%s)*(1-%s/%s)/(Q%d-%s))*(%s)' % (
                spec['roic_rule_no'], k['rev'], Q('trate'), k['rate'], k['rev'], Q('trate'), gT, roic, k['rate'], gT, last('df')))),
        'need': ('Margin to add in every year for the market price', '%', F_PCT, dict(
            e='=(E%d-E%d)*E%d/(SUM(G%d:P%d)+SUM(G%d:Q%d)%s)' % (k['px'], k['vps'], k['sh'], k['mvx'], k['mvx'], k['mvs'], k['mvs'],
                                                            ('+SUM(G%d:P%d)+SUM(G%d:P%d)' % (k['mvx2'], k['mvx2'], k['mvs2'], k['mvs2'])) if ext else ''))),
        'avg': ('Average EBIT margin over the forecast years', '%', F_PCT, dict(
            e='=SUMPRODUCT(G%d:P%d,G%d:P%d)/MIN(%s,$P$%d)' % (k['mg'], k['mg'], k['xflag'], k['xflag'], E('xflag'), Y))),
        'req': ('Average margin the market price requires', '%', F_PCT, dict(e='=E%d+E%d' % (k['avg'], k['need']),
                                                                             note='If the same points are added in every year')),
        'need_r': ('Margin to add by year ten, in equal steps', '%', F_PCT, dict(
            e='=(E%d-E%d)*E%d/(SUMPRODUCT(G%d:P%d,G%d:P%d)+%s*(SUM(G%d:Q%d)%s))' % (
                k['px'], k['vps'], k['sh'], k['mvx'], k['mvx'], k['ramp'], k['ramp'], share_final, k['mvs'], k['mvs'],
                ('+SUM(G%d:P%d)+SUM(G%d:P%d)' % (k['mvx2'], k['mvx2'], k['mvs2'], k['mvs2'])) if ext else ''),
            note='Nothing added in year 1, all of it by year ten')),
        'y10': ('Year-ten margin the market price requires', '%', F_PCT, dict(e='=E%d+E%d' % (k['m10'], k['need_r']),
                                                                              note='On the equal-steps path; held after year ten')),
        'avg_r': ('Average margin on that path, forecast years', '%', F_PCT, dict(e='=E%d+E%d*AVERAGE(G%d:P%d)' % (k['avg'], k['need_r'], k['ramp'], k['ramp']))),
        'slope': ('Value per share per unit of year-ten margin', '$', F_PS, dict(
            e='=(SUMPRODUCT(G%d:P%d,G%d:P%d)+%s*SUM(G%d:Q%d))/E%d' % (k['mvx'], k['mvx'], k['ramp'], k['ramp'], share_final, k['mvs'], k['mvs'], k['sh']),
            note='Added in equal steps; a point of margin adds a hundredth of it')),
        # The solves above are exact while value is a straight line in margin: while the R&D added back after the
        # forecast stays below its cap of one less the final margin, no year's EBIT turns negative (no tax credit on
        # a loss), and the return on new capital does not follow the margin (the last return rule).
        'lin_s': ('Same points: the solve is exact (1 = yes)', 'count', F_CNT, dict(
            e='=IF(AND(%s,OR(%s=0,%s+E%d<=1-%s),SUMPRODUCT(--(G%d:P%d+E%d<0))=0,%s+E%d>=0),1,0)' % (
                spec['roic_free'], spec['rnd_factor'], E('mfin'), k['need'], spec['rnd_final'], k['mg'], k['mg'], k['need'],
                E('mfin'), k['need']),
            note='0 where the margin needed passes the R&D cap, makes a year a loss, or moves the return on new capital')),
        'lin_r': ('Equal steps: the solve is exact (1 = yes)', 'count', F_CNT, dict(
            e='=IF(AND(%s,OR(%s=0,%s+E%d*%s<=1-%s),SUMPRODUCT(--(G%d:P%d+E%d*(G%d:P%d*G%d:P%d+(1-G%d:P%d)*%s)<0))=0,%s+E%d*%s>=0),1,0)' % (
                spec['roic_free'], spec['rnd_factor'], E('mfin'), k['need_r'], share_final, spec['rnd_final'], k['mg'], k['mg'],
                k['need_r'], k['ramp'], k['ramp'], k['xflag'], k['xflag'], k['xflag'], k['xflag'], share_final, E('mfin'),
                k['need_r'], share_final))),
        # What Summary and Sensitivity show: the margin only where its solve is exact and no year passes 100%.
        'req_x': ('Average margin the market price requires, where exact', '%', F_PCT, dict(
            e='=IF(AND(E%d=1,E%d>=%s,E%d<=%s,SUMPRODUCT(--(G%d:P%d+E%d>1))=0,%s+E%d<=1),E%d,"n.a.")' % (
                k['lin_s'], k['need'], spec['need_lo'], k['need'], spec['need_hi'], k['mg'], k['mg'], k['need'], E('mfin'),
                k['need'], k['req']),
            note='n.a. where the solve is not exact, passes the engine\'s range or takes a year past 100%')),
        'y10_x': ('Year-ten margin the market price requires, where exact', '%', F_PCT, dict(
            e='=IF(AND(E%d=1,SUMPRODUCT(--(G%d:P%d+E%d*(G%d:P%d*G%d:P%d+(1-G%d:P%d)*%s)>1))=0,E%d<=1),E%d,"n.a.")' % (
                k['lin_r'], k['mg'], k['mg'], k['need_r'], k['ramp'], k['ramp'], k['xflag'], k['xflag'], k['xflag'], k['xflag'],
                share_final, k['y10'], k['y10']),
            note='n.a. where the solve is not exact or takes a year past 100%')),
        'ok_g': ('Terminal rate above growth and growth below the return (1 = yes)', 'count', F_CNT, dict(
            e='=IF(OR(%s=1,AND(Q%d-%s>0,%s<%s)),1,0)' % (spec['roic_rule_no'], k['rate'], gT, gT, roic),
            note='Passes also when the return follows the rate, where the value is NOPAT over the rate')),
        'ok_eq': ('Equity value above zero (1 = yes)', 'count', F_CNT, dict(e='=IF(E%d>0,1,0)' % k['eq'])),
    }
    if spec.get('header'):
        s.sec(spec['header'])
    for item in FULL_ORDER:
        if item == '-':
            if sections:
                s.gap()
            continue
        if item.startswith('#'):
            if sections:
                s.sec(item[1:])
            continue
        label, unit, fmt, d = rows[item]
        note = d.get('note') if notes else ('Year 1 starts the chain from column E' if item == 'df' else None)
        r = s.row(None, label, unit, None, note, bold=d.get('bold', False), italic=d.get('italic', False))
        assert r == k[item], (item, r, k[item])
        kw = dict(bold=d.get('bold', False), italic=d.get('italic', False))
        if 'e' in d:
            e = d['e']
            if isinstance(e, tuple):
                s.v('E', r, e[0], e[1], **kw)
            else:
                s.v('E', r, e, fmt, **kw)
        if 'f' in d:
            s.v('F', r, d['f'], fmt, **kw)
        if 'g' in d:
            for i, c in enumerate(YC):
                s.v(c, r, d['g'](c, L(col(c) - 1)), fmt, **kw)
        if 'q' in d:
            s.v('Q', r, d['q'], fmt, **kw)
        if d.get('total'):
            s.total_border(r, 'G', 'Q')
        if d.get('key_output'):
            s.total_border(r, 'E', 'E', key_output=True)
    if ext:
        s.gap()
        write_band2(s, blk, spec)
    return blk


def write_band2(s, blk, spec):
    """Years 11 to 20 of a longer competitive-advantage period, under the first band, the same rows."""
    k = blk.k
    E = lambda key: '$E$%d' % k[key]
    Q = lambda key: '$Q$%d' % k[key]
    Y, Y2 = spec['year'], spec['year2']
    yr = lambda c: '%s$%d' % (c, Y2)
    X = lambda c: '%s%d' % (c, k['xflag2'])
    M = lambda c: '%s%d' % (c, k['mflag2'])
    prev = lambda c, key: ('P%d' % k[key]) if c == 'G' else '%s%d' % (L(col(c) - 1), k[key + '2'] if key + '2' in k else k[key])
    g10 = '$P$%d' % k['g']
    rows = [
        ('xflag2', 'Explicit forecast year (1 = yes)', 'count', F_CNT, lambda c: '=IF(%s<=%s,1,0)' % (yr(c), E('xflag'))),
        ('mflag2', 'Year in the model (1 = yes)', 'count', F_CNT, lambda c: '=IF(%s<=%s,1,0)' % (yr(c), E('mflag'))),
        ('g2', 'Revenue growth', '%', F_PCT, lambda c: '=%s*(%s+(%s-%s)*(%s-$P$%d)/(%s-$P$%d))+(%s-%s)*%s' % (
            X(c), g10, E('gT'), g10, yr(c), Y, E('xflag'), Y, M(c), X(c), E('gT'))),
        ('rev2', 'Revenue', '$m', F_M, lambda c: '=%s*%s*(1+%s%d)' % (M(c), ('P%d' % k['rev']) if c == 'G' else '%s%d' % (L(col(c) - 1), k['rev2']), c, k['g2'])),
        ('ebit2', 'EBIT', '$m', F_M, lambda c: '=%s%d*%s*%s' % (c, k['rev2'], E('mfin'), M(c))),
        ('tax2', 'Cash taxes on EBIT', '$m', F_M, lambda c: '=-MAX(%s%d,0)*(%s*%s+(%s-%s)*%s)' % (c, k['ebit2'], X(c), E('trate'), M(c), X(c), Q('trate'))),
        ('nopat2b', 'NOPAT', '$m', F_M, lambda c: '=SUM(%s%d:%s%d)' % (c, k['ebit2'], c, k['tax2'])),
        ('rx2', 'Investment for the year\'s own growth', '$m', F_M, lambda c: '=-%s*(%s%d-%s)/$P$%d' % (
            X(c), c, k['rev2'], ('P%d' % k['rev']) if c == 'G' else '%s%d' % (L(col(c) - 1), k['rev2']), k['s2c'])),
        ('rf2b', 'Investment for the following year\'s growth', '$m', F_M, lambda c: '=-(%s-%s)*(1-IF(%s=%s,1,0))*%s%d*%s*%s' % (
            M(c), X(c), yr(c), E('mflag'), c, k['rev2'], E('gT'), E('rf2'))),
        ('fcff2', 'Free cash flow to the firm', '$m', F_M, lambda c: '=SUM(%s%d:%s%d)' % (c, k['nopat2b'], c, k['rf2b'])),
        ('rate2', 'Discount rate', '%', F_RATE, lambda c: '=%s*(%s+(%s-%s)*IF(%s>%s,MIN(1,MAX(0,(%s-%s)/(%s-%s))),IF(%s>%s,1,0)))' % (
            M(c), E('rate'), Q('rate'), E('rate'), Q('hold'), E('hold'), yr(c), E('hold'), Q('hold'), E('hold'), yr(c), E('hold'))),
        ('df2', 'Discount factor', 'x', F_DF, lambda c: '=%s/(1+%s%d)' % (('P%d' % k['df']) if c == 'G' else '%s%d' % (L(col(c) - 1), k['df2']), c, k['rate2'])),
        ('pv2', 'Present value of cash flow', '$m', F_M, lambda c: '=%s%d*%s%d*%s' % (c, k['fcff2'], c, k['df2'], M(c))),
        ('mvx2', 'Value of a point of margin in each forecast year', '$m', F_M, lambda c: '=%s*%s%d*(1-%s)*%s%d' % (X(c), c, k['rev2'], E('trate'), c, k['df2'])),
        ('mvs2', 'Value of a point of margin after the forecast', '$m', F_M, lambda c: '=(%s-%s)*(1-%s)*%s%d*(1-(1-IF(%s=%s,1,0))*%s/%s)*%s%d' % (
            M(c), X(c), Q('trate'), c, k['rev2'], yr(c), E('mflag'), E('gT'), E('roic'), c, k['df2'])),
    ]
    for key, label, unit, fmt, f in rows:
        r = s.row(None, label + ', years 11 to 20', unit, None,
                  'Year 11 continues from year 10 above' if key in ('rev2', 'rx2', 'df2') else None)
        assert r == k[key], (key, r, k[key])
        for c in YC:
            s.v(c, r, f(c), fmt)


# ================================================================ Cases
def build_cases(b):
    I, W = b.s['Inputs'], b.s['WACC']
    s = Sheet(b, 'Cases', 'Alternative cases, each a full recalculation', TIME_W, 'F8', 'R', 'R', 7)
    b.s['Cases'] = s
    s.paper = 'legal'
    timeline_header(s)
    k = s.k
    Y = 8
    s.put('B8', 'Forecast year number')
    s.put('C8', 'count', h='center')
    for c in YC:
        s.put('%s8' % c, '=%s$6-$F$6' % c, fmt=F_CNT)
    s.r = 9
    r = s.row('year2', 'Forecast year number, second band', 'count')
    for c in YC:
        s.v(c, r, '=%s$%d+$P$%d' % (c, Y, Y), F_CNT)
    s.gap()
    s.sec('Inputs brought in')
    # Forecast paths, each a row of Inputs.
    pr = b.path_rows if hasattr(b, 'path_rows') else None
    if pr is None:
        b.path_rows = pr = {'growth': {}, 'margin': {}, 'rnd': {}, 's2c': {}}
        for sk, nm in SCENARIOS:
            j = SCN_ROW[sk]
            pr['growth'][sk], pr['margin'][sk], pr['rnd'][sk], pr['s2c'][sk] = I.k['g%d' % j], I.k['m%d' % j], I.k['d%d' % j], I.k['s%d' % j]
    b.import_paths = {}
    for kind, title in (('growth', 'Growth path'), ('margin', 'Margin path'), ('rnd', 'R&D share with margin path'), ('s2c', 'Sales-to-capital path')):
        keys = [p['key'] for p in b.cases['margin_paths' if kind == 'rnd' else kind + '_paths']]
        first = s.r
        for key in keys:
            ir = pr[kind][key]
            r = s.row(None, '')
            s.put('B%d' % r, '=Inputs!$B$%d' % ir if kind != 'rnd' else '=Inputs!$B$%d' % pr['margin'][key], h='left')
            s.put('C%d' % r, '%' if kind != 's2c' else 'x', h='center')
            for c in YC:
                s.v(c, r, '=Inputs!%s%d' % (c, ir), F_PCT if kind != 's2c' else F_S2C)
        b.import_paths[kind] = (first, s.r - 1)
    s.note(b.import_paths['growth'][0], 'Each path is a row of Inputs; a case picks one by name')
    for key, label, src, fmt, unit in (('rev0', 'Base-year revenue', I.link('base_rev', 'F'), F_M, '$m'),
                                       ('hold', 'Years at the initial rate', I.link('hold'), F_CNT, 'years'),
                                       ('end', 'Year the terminal rate is reached', I.link('end'), F_CNT, 'years'),
                                       ('life', 'R&D asset life', I.link('life'), F_CNT, 'years'),
                                       ('bridge', 'Equity bridge items, net', I.link('bridge_net'), F_M, '$m'),
                                       ('shares', 'Diluted shares', I.link('shares'), F_SH, 'm shares'),
                                       ('price', 'Market price', I.link('price'), F_PS, '$'),
                                       ('mt', 'Marginal tax rate', I.link('mt'), F_PCT, '%'),
                                       ('ix_ret', 'Market return on new capital, stylized index', I.link('ix_ret'), F_PCT, '%'),
                                       ('ix_margin', 'Margin of the stylized index', I.link('ix_margin'), F_PCT, '%'),
                                       ('need_lo', 'Lowest margin added in every year the engine accepts', I.link('b_need_lo'), F_PCT, '%'),
                                       ('need_hi', 'Highest margin added in every year the engine accepts', I.link('b_need_hi'), F_PCT, '%')):
        s.one(key, label, unit, None, src, fmt, column='F' if key == 'rev0' else 'E')
    # The bridge line by line, the same in every case: the keys file gives each block these rows (a reader that sums
    # a block's bridge lines gets the net above).
    b.case_bridge_rows = {}
    for key, label, value, srcs, kind in b.bridge:
        b.case_bridge_rows[key] = s.one('cb_' + key, 'Bridge: ' + label[0].lower() + label[1:], '$m', None, I.link(key), F_M)
    # Inputs the extras bring to Cases (for Sensitivity, which reads Cases only): {cases_key: [label, unit, inputs_key, column]}.
    for key, (label, unit, ikey, icol) in ((b.extras.get('fee_illustration') or {}).get('imports') or {}).items():
        s.one(key, label, unit, None, I.link(ikey, icol), {'%': F_PCT, '$m': F_M, '$': F_PS}.get(unit, F_M))
    # Rules: the option lists.
    b.case_rule_ranges = {}
    for rk in ('rate_methods', 'growth_rules', 'return_rules', 'rnd_rules'):
        rng = b.rule_ranges[rk]
        a, z = [int(x.split('$')[-1]) for x in rng.split(':')]
        first = s.r
        for i, ir in enumerate(range(a, z + 1)):
            s.one(None, 'Option %d' % (i + 1) if i else {'rate_methods': 'Discount-rate options', 'growth_rules': 'Growth options',
                                                          'return_rules': 'Return options', 'rnd_rules': 'R&D options'}[rk],
                  None, None, '=Inputs!$B$%d' % ir, F_TXT, h='right')
        b.case_rule_ranges[rk] = '$E$%d:$E$%d' % (first, s.r - 1)
    # Rates: each WACC column.
    vc = b.wacc_cols
    for key, label, wk in (('v_name', 'Rates', None), ('v_r0', 'Initial discount rate', 'wacc'), ('v_rT', 'Terminal discount rate', 'waccT'),
                           ('v_rf', 'Treasury rate', 'rf'), ('v_rfe', 'Treasury rate plus the premium', 'rfe')):
        r = s.row(key, label, None if key == 'v_name' else '%')
        for i, v in enumerate(b.cases['variants']):
            c = L(5 + i)
            if key == 'v_name':
                s.v(c, r, '=WACC!$%s$6' % vc[i], F_TXT, h='right', wrap=True)
            else:
                s.v(c, r, '=WACC!$%s$%d' % (vc[i], W.k[wk]), F_RATE)
    s.ws.row_dimensions[k['v_name']].height = 39
    b.variant_span = 'E%%d:%s%%d' % L(4 + len(b.cases['variants']))
    for key, label in (('w_we', 'Weight of equity'), ('w_wd', 'Weight of debt'), ('w_bl', 'Relevered beta'), ('w_blT', 'Relevered beta of the whole market'),
                       ('w_kd', 'Pretax cost of debt'), ('w_rf0', 'Treasury rate of the run'), ('w_term', 'Rate path: 1 glide, 2 one rate')):
        src = {'w_we': ('E', 'we'), 'w_wd': ('E', 'wd'), 'w_bl': ('E', 'bl'), 'w_blT': ('E', 'blT'), 'w_kd': ('E', 'kd'),
               'w_rf0': ('E', 'rf'), 'w_term': ('E', 'term_no')}[key]
        s.one(key, label, 'count' if key == 'w_term' else ('x' if 'b' in key[2:4] else '%'), None, '=WACC!$%s$%d' % (src[0], W.k[src[1]]),
              F_CNT if key == 'w_term' else (F_BETA if 'b' in key[2:4] else F_RATE))
    s.one('w_mt', 'Marginal tax rate in the run\'s rates', '%', None, '=WACC!$E$%d' % W.k['mt'], F_PCT)
    # Scenario settings after the forecast.
    for sk, nm in SCENARIOS:
        j = SCN_ROW[sk]
        s.one('house_g_' + sk, 'Growth after the forecast as the run states it: %s' % nm.lower(), '%', None, '=Inputs!$H$%d' % I.k['set%d' % j], F_RATE)
    # The case tables, one row each.
    s.gap()
    s.sec('The cases, as defined on Inputs')
    b.case_imports = {}
    colsA = 'EFGHIJKLMNOPQ'
    for c in [c for c in b.cases['cases'] if c['kind'] != 'alias']:
        ra = s.row(None, '')
        s.put('B%d' % ra, '=Inputs!$B$%d' % b.case_rows[c['key']], h='left')
        for cc in colsA:
            if I.ws['%s%d' % (cc, b.case_rows[c['key']])].value is not None:
                fmt = F_TXT if cc in 'EGJKP' else (F_CNT if cc in 'NO' else (F_PS if cc == 'Q' else F_PCT))
                s.v(cc, ra, '=Inputs!$%s$%d' % (cc, b.case_rows[c['key']]), fmt, h='right' if fmt == F_TXT else None)
        rb = s.row(None, '')
        s.put('B%d' % rb, '  rates', h='left')
        for cc in 'EFGHIJKLM':
            if I.ws['%s%d' % (cc, b.case_rows['b:' + c['key']])].value is not None:
                fmt = F_TXT if cc in 'EFIK' else F_RATE
                s.v(cc, rb, '=Inputs!$%s$%d' % (cc, b.case_rows['b:' + c['key']]), fmt, h='right' if fmt == F_TXT else None)
        b.case_imports[c['key']] = (ra, rb)
    s.gap()
    # The blocks.
    b.blocks = {}
    for c in b.cases['cases']:
        if c['kind'] == 'alias':
            continue
        s.gap()
        s.page_break_before(s.r)
        if c['kind'] == 'full':
            b.blocks[c['key']] = case_full(b, s, c)
        else:
            b.blocks[c['key']] = case_rate(b, s, c)
    for c in b.cases['cases']:
        if c['kind'] == 'alias':
            b.blocks[c['key']] = b.blocks[c['alias']]
    sections_after_blocks(b, s)
    return s


def timeline_header(s):
    s.put('B6', 'Fiscal year', bold=True)
    s.put('F6', '=Inputs!F6', fmt=F_FYA, bold=True)
    for c in YC:
        s.put('%s6' % c, '=Inputs!%s6' % c, fmt=F_FYE, bold=True)
    s.put('Q6', 'Terminal', bold=True, h='right')
    s.put('R6', 'Notes', bold=True)
    s.put('B7', 'Period length')
    s.put('C7', 'years', h='center')
    for c in YC:
        s.put('%s7' % c, '=Inputs!%s7' % c, fmt=F_PER)
    s.border(7, 2, col('Q'), bottom=THIN)
    s.r = 9


def _case_refs(b, s, c):
    ra, rb = b.case_imports[c['key']]
    k = s.k
    gp, mp, dp, sp = (b.import_paths[x] for x in ('growth', 'margin', 'rnd', 's2c'))
    match = lambda cell, rng: 'MATCH(%s,$B$%d:$B$%d,0)' % (cell, rng[0], rng[1])
    vn = k['v_name']
    vspan = lambda r: '$E$%d:$%s$%d' % (r, L(4 + len(b.cases['variants'])), r)
    vno = 'MATCH($E$%d,%s,0)' % (rb, vspan(vn))
    method = 'MATCH($F$%d,%s,0)' % (rb, b.case_rule_ranges['rate_methods'])
    vinit = 'INDEX(%s,%s)' % (vspan(k['v_r0']), vno)
    vterm = 'INDEX(%s,%s)' % (vspan(k['v_rT']), vno)
    vrf = 'INDEX(%s,%s)' % (vspan(k['v_rf']), vno)
    vrfe = 'INDEX(%s,%s)' % (vspan(k['v_rfe']), vno)
    shift, flat = '$G$%d' % rb, '$H$%d' % rb
    initial = '=CHOOSE(%s,%s+%s,%s,%s+%s,%s+%s)' % (method, vinit, shift, flat, vinit, shift, vinit, shift)
    terminal = '=CHOOSE(%s,%s+%s,%s,%s+%s,%s+%s)' % (method, vterm, shift, flat, vrfe, shift, vinit, shift)
    grule = 'MATCH($I$%d,%s,0)' % (rb, b.case_rule_ranges['growth_rules'])
    gT = '=CHOOSE(%s,%s,MIN($J$%d,%s),$J$%d)' % (grule, vrf, rb, vrf, rb)
    rrule = 'MATCH($K$%d,%s,0)' % (rb, b.case_rule_ranges['return_rules'])
    rndf = 'IF(MATCH($K$%d,%s,0)=1,1,0)' % (ra, b.case_rule_ranges['rnd_rules'])
    # The last return rule makes the return on new capital follow the margin, so a margin solve is not linear there.
    roic_free = '$K$%d<>$E$%s' % (rb, b.case_rule_ranges['return_rules'].split('$')[-1])
    return dict(ra=ra, rb=rb, gp=gp, mp=mp, dp=dp, sp=sp, match=match, initial=initial, terminal=terminal, gT=gT, rrule=rrule,
                rndf=rndf, vrf=vrf, roic_free=roic_free)


def case_full(b, s, c):
    R = _case_refs(b, s, c)
    k = s.k
    ra, rb = R['ra'], R['rb']
    gp, mp, dp, sp = R['gp'], R['mp'], R['dp'], R['sp']
    gm = R['match']('$E$%d' % ra, gp)
    mm_ = R['match']('$G$%d' % ra, mp)
    sm = R['match']('$J$%d' % ra, sp)
    ext = c['model'] > 10
    spec = dict(case=c, header='Case %d. %s' % (c['number'], c['label']), year=8, year2=k['year2'], period=7,
                growth=lambda col_: 'INDEX(%s$%d:%s$%d,%s)' % (col_, gp[0], col_, gp[1], gm),
                margin=lambda col_: 'INDEX(%s$%d:%s$%d,%s)' % (col_, mp[0], col_, mp[1], mm_),
                s2c=lambda col_: 'INDEX(%s$%d:%s$%d,%s)' % (col_, sp[0], col_, sp[1], sm),
                margin_at_final='INDEX($G$%d:$P$%d,%s,MIN($N$%d,$P$8))' % (mp[0], mp[1], mm_, ra),
                rnd_final='INDEX($G$%d:$P$%d,%s,MIN($N$%d,$P$8))' % (dp[0], dp[1], mm_, ra),
                growth_add='=$F$%d' % ra, margin_add='$H$%d' % ra, ramp='=$I$%d' % ra, tax='=$L$%d' % ra, ttax='=$M$%d' % ra,
                explicit='=$N$%d' % ra, model='=$O$%d' % ra, initial=R['initial'], terminal=R['terminal'], gT=R['gT'],
                roic_rule_no=R['rrule'], rnd_factor=R['rndf'], hold=_abs(k['hold']), end=_abs(k['end']), life=_abs(k['life']),
                rev0=_abs(k['rev0'], 'F'), bridge=_abs(k['bridge']), shares=_abs(k['shares']), price=_abs(k['price']),
                need_lo=_abs(k['need_lo']), need_hi=_abs(k['need_hi']))
    spec['roic'] = lambda kk: '=CHOOSE(%s,$Q$%d,$L$%d,$Q$%d+$L$%d,MAX($Q$%d,$L$%d),$E$%d*(1-$Q$%d)*$P$%d)' % (
        R['rrule'], kk['rate'], rb, kk['rate'], rb, kk['rate'], rb, kk['mfin'], kk['trate'], kk['s2c'])
    spec['roic_free'] = R['roic_free']
    if c.get('proof_of'):
        # A proof adds the margin its source case solved for, on this sheet, and must return the market price.
        src = b.blocks[c['proof_of']].k
        if c['proof_path'] == 'same':
            spec['margin_add'] = '$E$%d' % src['need']
        else:
            spec['ramp'] = '=$E$%d' % src['need_r']
    return write_full(s, spec, b, ext=ext)


def case_rate(b, s, c):
    """A rate block: the scenario's cash flows, recalculated discounting and continuing value."""
    R = _case_refs(b, s, c)
    parent = b.blocks[c['parent']].k
    ra, rb = R['ra'], R['rb']
    blk = Block(c, 'rate')
    k = blk.k
    s.sec('Case %d. %s' % (c['number'], c['label']))
    s.note(s.r - 1, 'The cash flows of case %d, which this case leaves unchanged; rates and the continuing value recalculated'
           % b.blocks[c['parent']].case['number'])

    def row(key, label, unit, note=None, **kw):
        r = s.row(None, label, unit, None, note, **kw)
        k[key] = r
        return r
    r = row('rate', 'Discount rate', '%')
    s.v('E', r, R['initial'], F_RATE)
    s.v('Q', r, R['terminal'], F_RATE)
    hold, end = _abs(s.k['hold']), _abs(s.k['end'])
    for c_ in YC:
        s.v(c_, r, '=$E$%d+($Q$%d-$E$%d)*IF(%s>%s,MIN(1,MAX(0,(%s$8-%s)/(%s-%s))),IF(%s$8>%s,1,0))' % (
            r, r, r, end, hold, c_, hold, end, hold, c_, hold), F_RATE)
    r = row('rT', 'Terminal discount rate', '%', italic=True)
    s.v('E', r, '=Q%d' % k['rate'], F_RATE, italic=True)
    r = row('df', 'Discount factor', 'x', note='Year 1 starts the chain from column E')
    s.v('E', r, '=(1+$G$%d)^(1-G$7)' % k['rate'], F_DF)
    for i, c_ in enumerate(YC):
        prev = '$E$%d' % r if i == 0 else '%s%d' % (YC[i - 1], r)
        s.v(c_, r, '=%s/(1+%s%d)' % (prev, c_, k['rate']), F_DF)
    r = row('pv', 'Present value of the cash flows of case %d' % b.blocks[c['parent']].case['number'], '$m')
    for c_ in YC:
        s.v(c_, r, '=%s%d*%s$7*%s%d' % (c_, parent['fcff'], c_, c_, k['df']), F_M)
    r = row('gT', 'Growth after the forecast', '%')
    s.v('E', r, R['gT'], F_RATE)
    r = row('trate', 'Tax rate after the forecast', '%')
    s.v('E', r, '=$M$%d' % ra, F_PCT)
    r = row('roic', 'Return on new capital after the forecast', '%')
    s.v('E', r, '=CHOOSE(%s,$Q$%d,$L$%d,$Q$%d+$L$%d,MAX($Q$%d,$L$%d),$E$%d*(1-$E$%d)*$P$%d)' % (
        R['rrule'], k['rate'], rb, k['rate'], rb, k['rate'], rb, parent['mfin'], k['trate'], parent['s2c']), F_RATE)
    r = row('rnd', 'Net R&D investment added back after the forecast', '$m')
    s.v('E', r, '=MIN(INDEX($G$%d:$P$%d,%s,$P$8),MAX(0,1-$E$%d))*%s' % (
        R['dp'][0], R['dp'][1], R['match']('$G$%d' % ra, R['mp']), parent['mfin'], R['rndf']), F_PCT)
    g = '$E$%d' % k['gT']
    life = _abs(s.k['life'])
    s.v('Q', r, '=$E$%d*$Q$%d*IF(%s=0,0,1-(1-(1+%s)^-%s)/(%s*%s))' % (r, parent['rev'], g, g, life, g, life), F_M)
    r = row('nopat2', 'NOPAT for the terminal value', '$m')
    s.v('Q', r, '=$Q$%d*$E$%d*(1-$E$%d)+Q%d' % (parent['rev'], parent['mfin'], k['trate'], k['rnd']), F_M)
    r = row('tv', 'Terminal value at the end of year ten', '$m')
    s.v('E', r, '=IF(%s=1,Q%d/Q%d,Q%d*(1-E%d/E%d)/(Q%d-E%d))' % (R['rrule'], k['nopat2'], k['rate'], k['nopat2'], k['gT'], k['roic'],
                                                               k['rate'], k['gT']), F_M)
    r = row('spv', 'Present value of cash flows, years 1 to 10', '$m')
    s.v('E', r, '=SUM(G%d:P%d)' % (k['pv'], k['pv']), F_M)
    r = row('pvtv', 'Present value of terminal value', '$m')
    s.v('E', r, '=E%d*P%d' % (k['tv'], k['df']), F_M)
    r = row('ev', 'Enterprise value', '$m', bold=True)
    s.v('E', r, '=SUM(E%d:E%d)' % (k['spv'], k['pvtv']), F_M, bold=True)
    s.total_border(r, 'E', 'E', key_output=True)
    r = row('bridge', 'Equity bridge items, net', '$m')
    s.v('E', r, '=%s' % _abs(s.k['bridge']), F_M)
    r = row('eq', 'Equity value', '$m', bold=True)
    s.v('E', r, '=SUM(E%d:E%d)' % (k['ev'], k['bridge']), F_M, bold=True)
    s.total_border(r, 'E', 'E', key_output=True)
    r = row('sh', 'Diluted shares', 'm shares')
    s.v('E', r, '=%s' % _abs(s.k['shares']), F_SH)
    r = row('vps', 'Value per share', '$', bold=True)
    s.v('E', r, '=E%d/E%d' % (k['eq'], k['sh']), F_PS, bold=True)
    s.total_border(r, 'E', 'E', key_output=True)
    r = row('px', 'Market price', '$')
    s.v('E', r, '=%s' % _abs(s.k['price']), F_PS)
    r = row('ratio', 'Value per share as a share of the market price', '%', italic=True)
    s.v('E', r, '=E%d/E%d' % (k['vps'], k['px']), F_PCT, italic=True)
    r = row('mvx', 'Value of a point of margin, each year and after', '$m')
    for c_ in YC:
        s.v(c_, r, '=%s%d*%s%d*(1-%s%d)*%s$7*%s%d' % (c_, parent['xflag'], c_, parent['rev'], c_, parent['trate'], c_, c_, k['df']), F_M)
    s.v('Q', r, '=IF(%s=1,$Q$%d*(1-$E$%d)/Q%d,$Q$%d*(1-$E$%d)*(1-E%d/E%d)/(Q%d-E%d))*P%d' % (
        R['rrule'], parent['rev'], k['trate'], k['rate'], parent['rev'], k['trate'], k['gT'], k['roic'], k['rate'], k['gT'], k['df']), F_M)
    r = row('need', 'Margin to add in every year for the market price', '%')
    s.v('E', r, '=(E%d-E%d)*E%d/SUM(G%d:Q%d)' % (k['px'], k['vps'], k['sh'], k['mvx'], k['mvx']), F_PCT)
    r = row('need_r', 'Margin to add by year ten, in equal steps', '%')
    s.v('E', r, '=(E%d-E%d)*E%d/(SUMPRODUCT(G%d:P%d,G%d:P%d)+Q%d)' % (k['px'], k['vps'], k['sh'], k['mvx'], k['mvx'], parent['ramp'], parent['ramp'], k['mvx']), F_PCT)
    r = row('y10', 'Year-ten margin the market price requires', '%')
    s.v('E', r, '=$E$%d+E%d' % (parent['mfin'], k['need_r']), F_PCT)
    r = row('m10', 'EBIT margin in the last forecast year', '%', italic=True)
    s.v('E', r, '=$E$%d' % parent['mfin'], F_PCT, italic=True)
    r = row('avg', 'Average EBIT margin over the forecast years', '%')
    s.v('E', r, '=$E$%d' % parent['avg'], F_PCT)
    r = row('req', 'Average margin the market price requires', '%')
    s.v('E', r, '=E%d+E%d' % (k['avg'], k['need']), F_PCT)
    r = row('slope', 'Value per share per unit of year-ten margin', '$')
    s.v('E', r, '=(SUMPRODUCT(G%d:P%d,G%d:P%d)+Q%d)/E%d' % (k['mvx'], k['mvx'], parent['ramp'], parent['ramp'], k['mvx'], k['sh']), F_PS)
    # The same exactness flags as a full block, on the parent's margins (rule 6.3; review 2, M3).
    share = 'INDEX($G$%d:$P$%d,%s,$P$8)' % (R['dp'][0], R['dp'][1], R['match']('$G$%d' % ra, R['mp']))
    mg, ramp, mfin = parent['mg'], parent['ramp'], '$E$%d' % parent['mfin']
    r = row('lin_s', 'Same points: the solve is exact (1 = yes)', 'count')
    s.v('E', r, '=IF(AND(%s,OR(%s=0,%s+E%d<=1-%s),SUMPRODUCT(--(G%d:P%d+E%d<0))=0,%s+E%d>=0),1,0)' % (
        R['roic_free'], R['rndf'], mfin, k['need'], share, mg, mg, k['need'], mfin, k['need']), F_CNT)
    r = row('lin_r', 'Equal steps: the solve is exact (1 = yes)', 'count')
    s.v('E', r, '=IF(AND(%s,OR(%s=0,%s+E%d<=1-%s),SUMPRODUCT(--(G%d:P%d+E%d*G%d:P%d<0))=0,%s+E%d>=0),1,0)' % (
        R['roic_free'], R['rndf'], mfin, k['need_r'], share, mg, mg, k['need_r'], ramp, ramp, mfin, k['need_r']), F_CNT)
    lo, hi = _abs(s.k['need_lo']), _abs(s.k['need_hi'])
    r = row('req_x', 'Average margin the market price requires, where exact', '%')
    s.v('E', r, '=IF(AND(E%d=1,E%d>=%s,E%d<=%s,SUMPRODUCT(--(G%d:P%d+E%d>1))=0,%s+E%d<=1),E%d,"n.a.")' % (
        k['lin_s'], k['need'], lo, k['need'], hi, mg, mg, k['need'], mfin, k['need'], k['req']), F_PCT)
    r = row('y10_x', 'Year-ten margin the market price requires, where exact', '%')
    s.v('E', r, '=IF(AND(E%d=1,SUMPRODUCT(--(G%d:P%d+E%d*G%d:P%d>1))=0,E%d<=1),E%d,"n.a.")' % (
        k['lin_r'], mg, mg, k['need_r'], ramp, ramp, k['y10'], k['y10']), F_PCT)
    r = row('ok_g', 'Terminal rate above growth and growth below the return (1 = yes)', 'count')
    s.v('E', r, '=IF(OR(%s=1,AND(Q%d-E%d>0,E%d<E%d)),1,0)' % (R['rrule'], k['rate'], k['gT'], k['gT'], k['roic']), F_CNT)
    r = row('ok_eq', 'Equity value above zero (1 = yes)', 'count')
    s.v('E', r, '=IF(E%d>0,1,0)' % k['eq'], F_CNT)
    return blk


def sections_after_blocks(b, s):
    """After the blocks: the scenario in use, the weighted value, the solves, the month scan, the index, returns."""
    k = s.k
    blocks = b.blocks
    s.gap()
    s.page_break_before(s.r)
    s.sec('All cases, read by the Checks and Sensitivity sheets')
    I = b.s['Inputs']
    s.one('scn_no', 'Number of the scenario in use', 'count', None, I.link('scn_no'), F_CNT)
    s.one('vps_use', 'Value per share of the scenario in use, from its own block', '$', None,
          '=CHOOSE(E%d,E%d,E%d,E%d)' % (k['scn_no'], blocks['scenario_bear']['vps'], blocks['scenario_base']['vps'], blocks['scenario_bull']['vps']),
          F_PS, note='Blocks of the pessimistic, base and optimistic scenarios, in the order of the switch')
    for sk in SCN:
        s.one('prob_' + sk, 'Weight on the %s scenario' % NAME[sk].lower(), '%', None, '=Inputs!$E$%d' % b.engine_rows['e_prob_%s' % sk], F_PCT)
    s.one('weighted', 'Weighted value per share', '$', None, '=%s' % '+'.join(
        'E%d*E%d' % (k['prob_' + sk], blocks['scenario_' + sk]['vps']) for sk in SCN), F_PS)
    # Cases built on an input the engine solved by search (a rate or growth typed from the run) are tested
    # apart: their solved input holds only at the inputs as saved, so they belong to the engine match.
    full = [c for c in b.cases['cases'] if c['kind'] != 'alias' and c.get('group') != 'solve']
    solved = [c for c in b.cases['cases'] if c['kind'] != 'alias' and c.get('group') == 'solve']
    distinct = list({id(blk): blk for blk in blocks.values() if 'eq' in blk.k}.values())
    s.one('vps_sum', 'Value per share, every block, summed', '$', None, '=SUM(%s)' % ','.join('E%d' % blk['vps'] for blk in distinct),
          F_PS)
    s.one('vps_alt', 'The same from equity value over shares', '$', None,
          '=' + '+'.join('E%d/E%d' % (blk['eq'], blk['sh']) for blk in distinct), F_PS,
          note='A block value typed over its formula leaves the two apart')
    for suffix, group, what in (('', full, 'Cases tested'), ('_s', solved, 'Cases on a solved input tested')):
        if not group:
            continue
        s.one('blocks' + suffix, what, 'count', None, '=COUNTA(%s)' % ','.join('E%d' % blocks[c['key']]['ok_g'] for c in group), F_CNT)
        s.one('pass_g' + suffix, 'Of them, with the terminal rate above growth', 'count', None,
              '=SUM(%s)' % ','.join('E%d' % blocks[c['key']]['ok_g'] for c in group), F_CNT)
        s.one('pass_eq' + suffix, 'Of them, with equity value above zero', 'count', None,
              '=SUM(%s)' % ','.join('E%d' % blocks[c['key']]['ok_eq'] for c in group), F_CNT)
    b.case_value_rows = {}
    s.gap()
    s.sec('Every case: number and value per share')
    s.header_row('Case', ['Number', 'Value per share'])
    s.units_row(['count', '$'])
    first = s.r
    for c in b.cases['cases']:
        r = s.row(None, '%d. %s' % (c['number'], c['label']))
        s.v('F', r, '=E%d' % blocks[c['key']]['vps'], F_PS)
        b.case_value_rows[c['key']] = r
    last = s.r - 1
    # Case numbers as formulas: the row above plus one, so none is typed on a calc sheet.
    for i, r in enumerate(range(first, last + 1)):
        s.v('E', r, '=1' if i == 0 else '=E%d+1' % (r - 1), F_CNT)
    b.case_list = (first, last)
    s.one('check_cases', 'Check total of the list above: case number times value', '$', None,
          '=SUMPRODUCT(E%d:E%d,F%d:F%d)' % (first, last, first, last), F_PS)
    proofs(b, s)
    month_scan(b, s)
    index_benchmark(b, s)
    returns_section(b, s)
    repurchase_section(b, s)


def proofs(b, s):
    """Values that must reproduce a target: the market price at a solved input, or the house value."""
    k = s.k
    b.proof_rows = {}
    out = [c for c in b.cases['cases'] if c.get('target') is not None and c['kind'] != 'alias']
    if not out:
        return
    s.gap()
    s.sec('Proofs: each solved input recalculated in full gives the figure it was solved for')
    s.header_row('Case', ['Value per share', 'Solved for', 'Difference', 'Margin solve exact (1 = yes)', 'Difference tested',
                          'Value shown'], height=26)
    s.note(s.r - 1, 'Margin solves: the difference counts only where the source block flags the solve exact; Sensitivity shows the '
           'value there and n.a. elsewhere')
    for c in out:
        r = s.row(None, '%d. %s' % (c['number'], c['label']), '$')
        s.v('E', r, '=E%d' % b.blocks[c['key']]['vps'], F_PS)
        t = c['target']
        if t == 'price':
            s.v('F', r, '=%s' % _abs(k['price']), F_PS)
        else:
            s.v('F', r, '=E%d' % b.blocks['scenario_' + t[1]]['vps'], F_PS)
        s.v('G', r, '=E%d-F%d' % (r, r), F_PS)
        if c.get('proof_of'):
            # A margin solve is linear; it is exact only where the source block's own flag says so.
            s.v('H', r, '=E%d' % b.blocks[c['proof_of']].k['lin_s' if c.get('proof_path') != 'ramp' else 'lin_r'], F_CNT)
            s.v('I', r, '=G%d*H%d' % (r, r), F_PS)
            s.v('J', r, '=IF(H%d=1,E%d,"n.a.")' % (r, r), F_PS)
        b.proof_rows[c['key']] = r
    # Proofs that only together reach their target: the weighted solves.
    for which in ('implied', 'required'):
        keys = [c['key'] for c in b.cases['cases'] if c['key'].startswith('weighted_%s_' % which)]
        if not keys:
            continue
        r = s.row(None, 'Weighted %s rate: weights times the values' % ('price' if which == 'implied' else 'house'), '$')
        s.v('E', r, '=' + '+'.join('E%d*E%d' % (k['prob_' + key.split('_')[-1]], b.blocks[key]['vps']) for key in keys), F_PS)
        s.v('F', r, ('=%s' % _abs(k['price'])) if which == 'implied' else '=E%d' % k['weighted'], F_PS)
        s.v('G', r, '=E%d-F%d' % (r, r), F_PS)
        b.proof_rows['weighted_' + which] = r
        s.one('omit_' + which, 'Weight on the scenarios left out of that sum', '%', None,
              '=' + ('+'.join('E%d' % k['prob_' + sk] for sk in SCN if not any(key.endswith('_' + sk) for key in keys)) or '0'), F_PCT)
    # The linear solve on block 1 against the engine's searched margin, a second route.
    pr = (b.run.val.get('price_requirements') or {}).get('rows') or []


def month_scan(b, s):
    """Base value at each month's Treasury rate and premium, the base cash flows fixed (the engine's rate-history scan)."""
    if not getattr(b, 'month_rows', None):
        return
    k = s.k
    base = b.blocks['scenario_base'].k
    I = b.s['Inputs']
    s.gap()
    s.page_break_before(s.r)
    s.sec('Base value at each month of rate history: base cash flows, each month\'s rates')
    s.note(s.r - 1, 'Two rows a month: the rates and discount factors, then the rate path and growth; debt cost moves with the Treasury rate')
    r = s.row(None, 'Glide weight by year')
    for c in YC:
        s.v(c, r, '=IF(%s>%s,MIN(1,MAX(0,(%s$8-%s)/(%s-%s))),IF(%s$8>%s,1,0))' % (
            _abs(k['end']), _abs(k['hold']), c, _abs(k['hold']), _abs(k['end']), _abs(k['hold']), c, _abs(k['hold'])), F_PCT)
    wrow = r
    grule = 'MATCH(Inputs!$G$%d,%s,0)' % (I.k['set1'], b.case_rule_ranges['growth_rules'])
    r = s.one('scan_grule', 'Growth rule of the base scenario', 'count', None, '=Inputs!$G$%d' % I.k['set1'], F_TXT, h='right')
    r2 = s.one('scan_grule_no', 'Number of that rule', 'count', None, '=MATCH(E%d,%s,0)' % (r, b.case_rule_ranges['growth_rules']), F_CNT)
    # The rule's number reads the rule's name on the row below it.
    rr = s.one('scan_rrule_no', 'Return rule of the base scenario, by number', 'count', None,
               '=MATCH(E%d,%s,0)' % (s.r + 1, b.case_rule_ranges['return_rules']), F_CNT)
    rrt = s.one('scan_rrule', 'Return rule of the base scenario', None, None, '=Inputs!$I$%d' % I.k['set1'], F_TXT, h='right')
    fixr = s.one('scan_fixed', 'Fixed return of the base scenario', '%', None, '=Inputs!$J$%d' % I.k['set1'], F_RATE)
    stated = s.one('scan_stated', 'Stated growth of the base scenario', '%', None, '=Inputs!$H$%d' % I.k['set1'], F_RATE)
    b.scan_value_cells = []
    b.scan_rows = []
    life = _abs(k['life'])
    for mr in b.month_rows:
        r1 = s.row(None, '', '%')
        s.put('B%d' % r1, '=Inputs!$B$%d' % mr, fmt=F_DATE, h='left')
        s.v('E', r1, '=Inputs!$E$%d' % mr, F_RATE)
        s.v('F', r1, '=Inputs!$F$%d' % mr, F_RATE)
        r2_ = s.row(None, '  initial and terminal rate, growth after the forecast', '%')
        we, wd, bl, blT, kd, rf0, mt, term = (_abs(k[x]) for x in ('w_we', 'w_wd', 'w_bl', 'w_blT', 'w_kd', 'w_rf0', 'w_mt', 'w_term'))
        s.v('E', r2_, '=%s*(E%d+%s*F%d)+%s*(%s+E%d-%s)*(1-%s)' % (we, r1, bl, r1, wd, kd, r1, rf0, mt), F_RATE)
        s.v('F', r2_, '=CHOOSE(%s,%s*(E%d+%s*F%d)+%s*(%s+E%d-%s)*(1-%s),E%d)' % (term, we, r1, blT, r1, wd, kd, r1, rf0, mt, r2_), F_RATE)
        s.v('Q', r2_, '=CHOOSE(%s,E%d,MIN(%s,E%d),%s)' % (_abs(r2), r1, _abs(stated), r1, _abs(stated)), F_RATE)
        for i, c in enumerate(YC):
            prev = '(1+$E$%d)^(1-G$7)' % r2_ if i == 0 else '%s%d' % (YC[i - 1], r1)
            s.v(c, r1, '=%s/(1+$E$%d+($F$%d-$E$%d)*%s$%d)' % (prev, r2_, r2_, r2_, c, wrow), F_DF)
        g = '$Q$%d' % r2_
        roic = 'CHOOSE(%s,$F$%d,%s,$F$%d+%s,MAX($F$%d,%s),$E$%d*(1-$Q$%d)*$P$%d)' % (
            _abs(rr), r2_, _abs(fixr), r2_, _abs(fixr), r2_, _abs(fixr), base['mfin'], base['trate'], base['s2c'])
        nopat = '($Q$%d+$E$%d*$Q$%d*IF(%s=0,0,1-(1-(1+%s)^-%s)/(%s*%s)))' % (base['nopat'], base['rnd'], base['rev'], g, g, life, g, life)
        s.v('Q', r1, '=(SUMPRODUCT($G$%d:$P$%d,G$7:P$7,G%d:P%d)+IF(%s=1,%s/$F$%d,%s*(1-%s/%s)/($F$%d-%s))*P%d+%s)/%s' % (
            base['fcff'], base['fcff'], r1, r1, _abs(rr), nopat, r2_, nopat, g, roic, r2_, g, r1, _abs(k['bridge']), _abs(k['shares'])),
            F_PS)
        b.scan_value_cells.append('Q%d' % r1)
        b.scan_rows.append((r1, r2_))
    s.gap()
    cells = ','.join(b.scan_value_cells)
    s.one('scan_low', 'Lowest value across the months', '$', None, '=MIN(%s)' % cells, F_PS)
    s.one('scan_high', 'Highest value across the months', '$', None, '=MAX(%s)' % cells, F_PS)
    s.one('scan_med', 'Median value across the months', '$', None, '=MEDIAN(%s)' % cells, F_PS)
    s.one('scan_n', 'Months valued', 'count', None, '=COUNTA(%s)' % cells, F_CNT)
    s.one('scan_spread', 'Months whose terminal rate is at least the least gap above growth', 'count', None,
          ('=' + '+'.join('IF(F%d-Q%d>=%s,1,0)' % (r2_, r2_, _abs(k['min_spread_c'])) for _, r2_ in b.scan_rows))
          if 'min_spread_c' in k else '=0', F_CNT)


def index_benchmark(b, s):
    """The stylized S&P 500 valued under the house conventions (valuation._index_benchmark)."""
    val = b.run.val
    ib = val.get('index_benchmark') or {}
    if ib.get('status') != 'calculated':
        return
    k = s.k
    s.gap()
    s.page_break_before(s.r)
    s.sec('Stylized S&P 500 under the house conventions')
    vcol = 'E'
    rate = s.one('ix_rate', 'Discount rate: Treasury rate plus the premium', '%', None, '=E%d' % k['v_rfe'], F_RATE)
    g = s.one('ix_g', 'Growth: the Treasury rate', '%', None, '=E%d' % k['v_rf'], F_RATE)
    s2c = s.one('ix_s2c', 'Sales per $1 of new capital', 'x', None, '=%s/((1+E%d)*%s)' % (_abs(k['ix_ret']), g, _abs(k['ix_margin'])), F_S2C,
                note='So that each year invests growth over return of its NOPAT for the next year\'s growth')
    rev = s.row('ix_rev', 'Revenue of the index, base year one', 'x')
    s.v('F', rev, '=E%d/E%d' % (g, g), F_DF)
    for i, c in enumerate(YC):
        s.v(c, rev, '=%s%d*(1+$E$%d)' % (L(6 + i), rev, g), F_DF)
    nop = s.series('ix_nopat', 'NOPAT: the margin, no tax', 'x', None, YC, lambda c, i: '=%s%d*%s' % (c, rev, _abs(k['ix_margin'])), F_DF)
    inv = s.series('ix_inv', 'Investment for the year\'s growth', 'x', None, YC, lambda c, i: '=-(%s%d-%s%d)/$E$%d' % (c, rev, L(6 + i), rev, s2c), F_DF)
    fc = s.series('ix_fcff', 'Free cash flow', 'x', None, YC, lambda c, i: '=SUM(%s%d:%s%d)' % (c, nop, c, inv), F_DF)
    df = s.series('ix_df', 'Discount factor, whole years', 'x', None, YC, lambda c, i: ('=1/(1+$E$%d)' % rate) if i == 0 else '=%s{r}/(1+$E$%d)' % (YC[i - 1], rate), F_DF)
    house = s.one('ix_house', 'House value: ten years of excess returns, then none', 'x', None,
                  '=SUMPRODUCT(G%d:P%d,G%d:P%d)+P%d*(1+E%d)/E%d*P%d' % (fc, fc, df, df, nop, g, rate, df), '0.0000_)')
    price = s.one('ix_price', 'Price: those returns forever', 'x', None,
                  '=(1+E%d)*%s*(1-E%d/%s)/(E%d-E%d)' % (g, _abs(k['ix_margin']), g, _abs(k['ix_ret']), rate, g), '0.0000_)')
    s.one('ix_ratio', 'House value over price', 'x', None, '=E%d/E%d' % (house, price), '0.0000_)', bold=True)
    s.one('ix_ratio0', 'The same with no years of excess return', 'x', None,
          '=(E%d-E%d)/(E%d*(1-E%d/%s))' % (rate, g, rate, g, _abs(k['ix_ret'])), '0.0000_)')
    for sk in SCN:
        s.one('ix_rel_' + sk, 'Value to price of the %s scenario, over the index\'s' % NAME[sk].lower(), 'x', None,
              '=E%d/E%d' % (b.blocks['scenario_' + sk]['ratio'], k['ix_ratio']), '0.0000_)')
    s.one('ix_rel_weighted', 'Weighted value to price, over the index\'s', 'x', None,
          '=E%d/%s/E%d' % (k['weighted'], _abs(k['price']), k['ix_ratio']), '0.0000_)')


def returns_section(b, s):
    """Yearly returns at the market price that the engine solves for, each proved by a present value of nil."""
    val = b.run.val
    k = s.k
    rows = {}
    keys = [key for key in b.engine_rows if key.startswith('e_irr_')]
    if not keys:
        return
    I = b.s['Inputs']
    s.gap()
    s.page_break_before(s.r)
    s.sec('Yearly returns at the market price: proofs that each solved return gives a present value of nil')
    s.note(s.r - 1, 'Cash flows per share at each discount time, the opening bridge settled at once, the exit sold at the last year')
    times = s.series('ret_time', 'Discount time of each year\'s cash flow', 'years', None, YC,
                     lambda c, i: '=G$7' if i == 0 else '=%s{r}+%s$7' % (YC[i - 1], c), F_PER)
    s.one('ret_open', 'Opening bridge, settled at once, per share', '$', None, '=%s/%s' % (_abs(k['bridge']), _abs(k['shares'])), F_PS)
    b.irr_rows = {}
    for sk in SCN:
        blk = b.blocks['scenario_' + sk].k
        cf = s.series('ret_cf_' + sk, '%s: cash flow per share' % NAME[sk], '$', None, YC,
                      lambda c, i: '=%s%d*%s$7/%s' % (c, blk['fcff'], c, _abs(k['shares'])), F_PS)
        ev0 = s.one('ret_mev_' + sk, '%s: enterprise value at the market price' % NAME[sk], '$m', None,
                    '=%s*%s-%s' % (_abs(k['price']), _abs(k['shares']), _abs(k['bridge'])), F_M) if sk == 'bear' else k['ret_mev_bear']
        for key in [x for x in keys if x.endswith('_' + sk)]:
            irr_cell = s.one('irr_' + key, I.ws['B%d' % b.engine_rows[key]].value, '%', None, '=Inputs!$E$%d' % b.engine_rows[key], F_RATE)
            if '_mx_' in key:
                metric = 'ebit' if '_ebit_' in key else 'nopat2'
                mult = '%s/G%d' % ('E%d' % k['ret_mev_bear'], blk[metric if metric == 'ebit' else 'nopat'])
                exit_ = '%s*P%d/%s' % (mult, blk[metric if metric == 'ebit' else 'nopat'], _abs(k['shares']))
                entry = _abs(k['price'])
            else:
                exit_ = 'E%d/%s' % (blk['tv'], _abs(k['shares']))
                entry = _abs(k['price']) if '_at_px_' in key else 'E%d' % blk['vps']
            r = s.one('npv_' + key, 'Present value at that return, over the price', '%', None,
                      '=(-%s+E%d+SUMPRODUCT(G%d:P%d,(1+E%d)^-G%d:P%d)+%s*(1+E%d)^-P%d)/%s' % (
                          entry, k['ret_open'], cf, cf, irr_cell, times, times, exit_, irr_cell, times, _abs(k['price'])), '0.0000%_)')
            b.irr_rows[key] = r


def repurchase_section(b, s):
    """The engine's one-period repurchase illustrations, recomputed from the scenario values (valuation._repurchase_tests)."""
    tests = (b.run.val.get('computed_diagnostics') or {}).get('repurchase_tests') or []
    if not tests:
        return
    k = s.k
    I = b.s['Inputs']
    s.gap()
    s.sec('Repurchase illustrations: cash spent once at a stated price, operating value unchanged')
    b.rp_rows = {}
    for j, t in enumerate(tests):
        amt = s.one('rp_amt%d' % j, 'Illustration %d: amount spent' % (j + 1), '$m', None, '=Inputs!$E$%d' % b.engine_rows['e_rp_amt%d' % j], F_M)
        px = s.one('rp_px%d' % j, 'Illustration %d: price paid' % (j + 1), '$', None, '=Inputs!$E$%d' % b.engine_rows['e_rp_px%d' % j], F_PS)
        rem = s.one('rp_sh%d' % j, 'Shares left after it', 'm shares', None, '=%s-E%d/E%d' % (_abs(k['shares']), amt, px), F_SH)
        vals = []
        for sk in SCN:
            r = s.one('rp%d_%s' % (j, sk), '%s: value per share after it' % NAME[sk], '$', None,
                      '=(E%d+%s-E%d)/E%d' % (b.blocks['scenario_' + sk]['ev'], _abs(k['bridge']), amt, rem), F_PS)
            b.rp_rows['e_rp%d_%s' % (j, sk)] = r
            vals.append(r)
        r = s.one('rpw%d' % j, 'Weighted value per share after it', '$', None, '=' + '+'.join(
            'E%d*E%d' % (k['prob_' + sk], v) for sk, v in zip(SCN, vals)), F_PS)
        b.rp_rows['e_rpw%d' % j] = r


# ================================================================ DCF
def build_dcf(b):
    I, W, C = b.s['Inputs'], b.s['WACC'], b.s['Cases']
    s = Sheet(b, 'DCF', 'Discounted cash flow, scenario in use', TIME_W, 'F8', 'R', 'R', 7)
    b.s['DCF'] = s
    s.paper = 'legal'
    timeline_header(s)
    k = s.k
    s.put('B8', 'Forecast year number')
    s.put('C8', 'count', h='center')
    for c in YC:
        s.put('%s8' % c, '=%s$6-$F$6' % c, fmt=F_CNT)
    s.r = 9
    s.gap()
    s.sec('Inputs brought in')
    for key, label, unit, fmt in (('g', 'Revenue growth', '%', F_PCT), ('m', 'EBIT margin', '%', F_PCT),
                                  ('s', 'Sales per $1 of new capital', 'x', F_S2C), ('d', 'R&D share of revenue', '%', F_PCT)):
        s.series('in_' + key, label, unit, None, YC, lambda c, i, key=key: '=Inputs!%s%d' % (c, I.k[key]), fmt)
    t = I.k['t']
    for key, label, colname, fmt in (('tax', 'Tax rate', 'E', F_PCT), ('ttax', 'Tax rate after the forecast', 'F', F_PCT),
                                     ('grule', 'Growth after the forecast: rule', 'G', F_TXT), ('stated', 'Stated growth', 'H', F_RATE),
                                     ('rrule', 'Return on new capital: rule', 'I', F_TXT), ('fixed', 'Fixed return', 'J', F_RATE),
                                     ('rndrule', 'R&D after the forecast', 'K', F_TXT)):
        s.one(key, label, None if fmt == F_TXT else '%', None, '=Inputs!$%s$%d' % (colname, t), fmt, h='right' if fmt == F_TXT else None)
    for key, label, src, fmt, unit in (('rev0', 'Base-year revenue', I.link('base_rev', 'F'), F_M, '$m'),
                                       ('r0', 'Initial discount rate', '=WACC!$E$%d' % W.k['wacc'], F_RATE, '%'),
                                       ('rT', 'Terminal discount rate', '=WACC!$E$%d' % W.k['waccT'], F_RATE, '%'),
                                       ('rf', 'Treasury rate', '=WACC!$E$%d' % W.k['rf'], F_RATE, '%'),
                                       ('hold', 'Years at the initial rate', I.link('hold'), F_CNT, 'years'),
                                       ('end', 'Year the terminal rate is reached', I.link('end'), F_CNT, 'years'),
                                       ('life', 'R&D asset life', I.link('life'), F_CNT, 'years'),
                                       ('bridge', 'Equity bridge items, net', I.link('bridge_net'), F_M, '$m'),
                                       ('shares', 'Diluted shares', I.link('shares'), F_SH, 'm shares'),
                                       ('price', 'Market price', I.link('price'), F_PS, '$'),
                                       ('bound', 'Bound: largest bridge item as a share of enterprise value', I.link('b_bridge'), F_PCT, '%'),
                                       ('need_lo', 'Lowest margin added in every year the engine accepts', I.link('b_need_lo'), F_PCT, '%'),
                                       ('need_hi', 'Highest margin added in every year the engine accepts', I.link('b_need_hi'), F_PCT, '%')):
        s.one(key, label, unit, None, src, fmt, column='F' if key == 'rev0' else 'E')
    for i, (key, label, value, src, kind) in enumerate(b.bridge):
        s.one('br_' + key, label, '$m', None, I.link(key), F_M)
    k['br_first'], k['br_last'] = k['br_' + b.bridge[0][0]], k['br_' + b.bridge[-1][0]]
    if getattr(b, 'latest', None):
        s.one('o_net', 'Net of the bridge items at the latest quarter end', '$m', None, I.link('o_net'), F_M)
        s.one('o_sh', 'Diluted shares at the latest quarter end', 'm shares', None, I.link('o_sh_use'), F_SH)
    for rk in ('growth_rules', 'return_rules', 'rnd_rules'):
        a, z = [int(x.split('$')[-1]) for x in b.rule_ranges[rk].split(':')]
        first = s.r
        for i, ir in enumerate(range(a, z + 1)):
            s.one(None, ('Option %d' % (i + 1)) if i else {'growth_rules': 'Growth options', 'return_rules': 'Return options',
                                                          'rnd_rules': 'R&D options'}[rk], None, None, '=Inputs!$B$%d' % ir, F_TXT, h='right')
        k['rng_' + rk] = '$E$%d:$E$%d' % (first, s.r - 1)
    s.gap()
    grule = 'MATCH(%s,%s,0)' % (s.ref('grule'), k['rng_growth_rules'])
    rrule = 'MATCH(%s,%s,0)' % (s.ref('rrule'), k['rng_return_rules'])
    spec = dict(header=None, section=True, notes=True, year=8, year2=None, period=7,
                growth=lambda c: '%s$%d' % (c, k['in_g']), margin=lambda c: '%s$%d' % (c, k['in_m']), s2c=lambda c: '%s$%d' % (c, k['in_s']),
                margin_at_final='$P$%d' % k['in_m'], rnd_final='$P$%d' % k['in_d'], growth_add='=0', margin_add='0', ramp='=0',
                tax='=%s' % s.ref('tax'), ttax='=%s' % s.ref('ttax'), explicit='=$P$8', model='=$P$8',
                initial='=%s' % s.ref('r0'), terminal='=%s' % s.ref('rT'),
                gT='=CHOOSE(%s,%s,MIN(%s,%s),%s)' % (grule, s.ref('rf'), s.ref('stated'), s.ref('rf'), s.ref('stated')),
                roic_rule_no=rrule, rnd_factor='IF(MATCH(%s,%s,0)=1,1,0)' % (s.ref('rndrule'), k['rng_rnd_rules']),
                hold=s.ref('hold'), end=s.ref('end'), life=s.ref('life'), rev0=s.ref('rev0', 'F'), bridge=s.ref('bridge'),
                shares=s.ref('shares'), price=s.ref('price'), need_lo=s.ref('need_lo'), need_hi=s.ref('need_hi'))
    spec['roic'] = lambda kk: '=CHOOSE(%s,$Q$%d,%s,$Q$%d+%s,MAX($Q$%d,%s),$E$%d*(1-$Q$%d)*$P$%d)' % (
        rrule, kk['rate'], s.ref('fixed'), kk['rate'], s.ref('fixed'), kk['rate'], s.ref('fixed'), kk['mfin'], kk['trate'], kk['s2c'])
    spec['roic_free'] = '%s<>$E$%s' % (s.ref('rrule'), k['rng_return_rules'].split('$')[-1])
    blk = write_full(s, spec, b)
    kk = blk.k
    b.dcf = blk
    s.k.update({'b_' + x: y for x, y in kk.items()})
    s.page_break_before(kk['gT'] - 1)
    s.gap()
    s.sec('For the Checks sheet')
    s.one('bridge_calc', 'Equity value less enterprise value', '$m', None, '=E%d-E%d' % (kk['eq'], kk['ev']), F_M,
          note='Compared with the bridge items summed on Inputs')
    s.one('per_sum', 'Period lengths of the ten years, summed', 'years', None, '=SUM(G7:P7)', '0.000000_)')
    s.one('rate1', 'Discount rate in year 1', '%', None, '=G%d' % kk['rate'], F_RATE)
    s.one('rateh', 'Rate in the last year at the initial rate', '%', None, '=INDEX(G%d:P%d,%s)' % (kk['rate'], kk['rate'], s.ref('hold')), F_RATE)
    s.one('rate10', 'Discount rate in year ten', '%', None, '=P%d' % kk['rate'], F_RATE)
    s.one('br_big', 'Bridge items larger than the bound share of enterprise value', 'count', None,
          '=SUMPRODUCT(--(ABS(E%d:E%d)>%s*E%d))' % (k['br_first'], k['br_last'], s.ref('bound'), kk['ev']), F_CNT)
    s.gap()
    s.sec('Conventions of the engine, measured')
    s.one('lost', 'Year 1 cash flow before the valuation date', '$m', None, '=G%d*(1-G$7)' % kk['fcff'], F_M,
          note='In neither the cash flows nor the base-year balances')
    if getattr(b, 'latest', None):
        s.one('vps_oct', 'Value per share on the latest quarter\'s balances and shares', '$', None,
              '=(E%d+E%d)/E%d' % (kk['ev'], k['o_net'], k['o_sh']), F_PS, note='The engine uses the base-year balances')
    s.one('vps11', 'Value per share, the following year\'s NOPAT capitalized', '$', None,
          '=(E%d+E%d*(1+E%d)+E%d)/E%d' % (kk['spv'], kk['pvtv'], kk['gT'], kk['bridge'], kk['sh']), F_PS,
          note='The engine capitalizes the last model year\'s NOPAT')
    if getattr(b, 'latest', None):
        s.one('vps_both', 'Value per share with both changes', '$', None,
              '=(E%d+E%d*(1+E%d)+E%d)/E%d' % (kk['spv'], kk['pvtv'], kk['gT'], k['o_net'], k['o_sh']), F_PS)
    s.one('zero_inv', 'Value per share with no net investment in the forecast years', '$', None,
          '=(E%d-SUMPRODUCT(G%d:P%d,G%d:P%d,G$7:P$7)+E%d)/E%d' % (kk['ev'], kk['rx'], kk['rx'], kk['df'], kk['df'], kk['bridge'], kk['sh']),
          F_PS, note='The engine\'s illustration: only the forecast years\' investment set to nil')
    s.error_count()
    return s


# ================================================================ Sensitivity
def build_sensitivity(b):
    C = b.s['Cases']
    s = Sheet(b, 'Sensitivity', 'What the market price requires, and the effect of rates', [2, 42, 9, 8] + [14] * 6 + [48], 'E7', 'K', 'K', 6)
    b.s['Sensitivity'] = s
    k = s.k
    s.r = 8
    blocks = b.blocks
    b.sens_tables = []
    b.shown_margins = getattr(b, 'shown_margins', [])

    def link(key, field):
        return '=Cases!$E$%d' % blocks[key][field]

    def table(title, heads, rows, note=None, key=None):
        s.sec(title)
        hr = s.header_row('Case' if len(rows) else '', heads, height=39)
        first = s.r
        for label, unit, fmt, cells in rows:
            r = s.row(None, label, unit, None, None)
            for i, cell in enumerate(cells):
                if cell is not None:
                    s.v(L(5 + i), r, cell, fmt)
        last = s.r - 1
        if note:
            s.note(hr, note)
        width = max(len(cells) for _, _, _, cells in rows)
        rng = 'E%d:%s%d' % (first, L(4 + width), last)
        r = s.one('chk_%d' % len(b.sens_tables), 'Check total: sum and sum of squares of the table', '$', None,
                  '=SUM(%s)+SUMPRODUCT(%s,%s)' % (rng, rng, rng), F_PS, note='Compared on Checks with the same total built on Cases')
        b.sens_tables.append({'title': title, 'cells': [(rr, ii, c) for rr, (label, unit, fmt, cells) in enumerate(rows) for ii, c in enumerate(cells) if c],
                              'row': r, 'sources': [src for _, _, _, cells in rows for src in cells if src]})
        s.gap()
    sens = [c for c in b.cases['cases'] if c['group'] == 'sensitivity']
    if sens:
        shifts = sorted({c['shift'] for c in sens})
        grow = sorted({round(c['stated_growth']['offset'], 10) for c in sens if isinstance(c['stated_growth'], dict)})
        rows = []
        for g in grow:
            cells = []
            for sh in shifts:
                c = next((x for x in sens if x['shift'] == sh and isinstance(x['stated_growth'], dict) and abs(x['stated_growth']['offset'] - g) < 1e-12), None)
                cells.append(link(c['key'], 'vps') if c else None)
            rows.append(('Growth after the forecast %s' % moved(g), '$', F_PS, cells))
        table('Value per share: every rate moved, by growth after the forecast', ['Rates %s' % moved(sh) for sh in shifts],
              rows, note='The engine\'s grid; the moves are on the case table on Inputs')
    keys = {c['key'] for c in b.cases['cases']}
    rate_cols = [('scenario_base', 'Today\'s rates')] + [(x, lab) for x, lab in (('rate_history_lowest', 'Lowest-value month'),
                                                                                    ('rate_history_highest', 'Highest-value month')) if x in keys]
    rule_rows = [('The run\'s rule', 'scenario_base')] + [
        ('Return fixed at %s' % pct(c['roic']), c['key']) for c in b.cases['cases']
        if c['key'] in ('terminal_return_15_percent', 'terminal_return_25_percent')]
    combos = b.extras.get('grid_cases') or {}
    rows = []
    for label, base_key in rule_rows:
        cells = []
        for rk, _ in rate_cols:
            key = base_key if rk == 'scenario_base' else (rk if base_key == 'scenario_base' else combos.get('%s|%s' % (base_key, rk)))
            cells.append(link(key, 'vps') if key in keys else None)
        if any(cells):
            rows.append((label, '$', F_PS, cells))
    if rows:
        table('Value per share: return on new capital after the forecast, by the rates used', [lab for _, lab in rate_cols], rows,
              note='Base forecast in every cell')
        for field, title in (('req_x', 'Average EBIT margin the market price requires, same points every year'),
                             ('y10_x', 'EBIT margin in year ten the market price requires, rise in equal steps')):
            rows2 = []
            for label, base_key in rule_rows:
                cells = []
                for rk, _ in rate_cols:
                    key = base_key if rk == 'scenario_base' else (rk if base_key == 'scenario_base' else combos.get('%s|%s' % (base_key, rk)))
                    cells.append(link(key, field) if key in keys else None)
                if any(cells):
                    rows2.append((label, '%', F_PCT, cells))
                b.shown_margins += [(key, field) for key in [base_key if rk == 'scenario_base' else (
                    rk if base_key == 'scenario_base' else combos.get('%s|%s' % (base_key, rk))) for rk, _ in rate_cols] if key in keys]
            table(title, [lab for _, lab in rate_cols], rows2,
                  note='n.a. where the block flags its solve not exact (Cases), or a year would pass 100%')
    for title, group in (('Treasury rate moved, premium and debt spread held', 'regime'),):
        tr = [c for c in b.cases['cases'] if c['key'].startswith('treasury_rate_')]
        if tr:
            order = sorted(tr, key=lambda c: c['key'])
            cells = []
            heads = []
            for c in tr:
                heads.append(c['label'].replace('Treasury rate ', ''))
            table(title, ['Initial rate', 'Terminal rate', 'Value per share'],
                  [(c['label'], '%', F_RATE, [link(c['key'], 'rate'), '=Cases!$Q$%d' % blocks[c['key']]['rate'], None]) for c in tr] +
                  [], note='Value per share on the row below each')
            # Values per share of the same cases as their own table, so units stay one per row.
            table('Value per share at each Treasury rate', ['Value per share'], [(c['label'], '$', F_PS, [link(c['key'], 'vps')]) for c in tr])
    # Value per share at a given operating margin in year ten (the engine's value is linear in the margin path).
    gv = b.extras.get('value_grid') or {}
    levels = b.grid_levels          # set with the inputs on Inputs, one list for both sheets
    methods = [m for m in (gv.get('cases') or ['scenario_base', 'terminal_return_15_percent', 'rate_history_highest']) if m in keys][:3]
    I = b.s['Inputs']
    s.sec('Value per share at a given EBIT margin in year ten: the forecast path moved in equal steps')
    hr = s.header_row('EBIT margin in year ten', ['Margin'] + [next(c['label'] for c in b.cases['cases'] if c['key'] == m) for m in methods], height=52)
    for gkey, glabel, unit, fmt, field in (('gv_v', 'Value per share at the forecast margin', '$', F_PS, 'vps'),
                                           ('gv_m', 'EBIT margin in year ten, forecast', '%', F_PCT, 'm10'),
                                           ('gv_s', 'Value per share for a whole unit of margin', '$', F_PS, 'slope')):
        r = s.row(gkey, glabel, unit)
        for i, m in enumerate(methods):
            s.v(L(6 + i), r, link(m, field), fmt)
    s.units_row(['%'] + ['$'] * len(methods))
    b.gv_levels = []
    for q, lv in enumerate(levels):
        r = s.row('gv_%d' % q, 'Value per share at this margin', None, None,
                  'Exact for this path: value is linear in the margin while EBIT stays positive' if q == 0 else None)
        s.v('E', r, '=Inputs!$E$%d' % I.k['gl%d' % q] if 'gl%d' % q in I.k else lv, F_PCT)
        if 'gl%d' % q not in I.k:
            raise WorkbookError('value-grid levels must be inputs')
        for i in range(len(methods)):
            c = L(6 + i)
            s.v(c, r, '=%s%d+($E%d-%s%d)*%s%d' % (c, k['gv_v'], r, c, k['gv_m'], c, k['gv_s']), F_PS)
        b.gv_levels.append(r)
    # Check total of the grid, built again on Cases from the blocks and the levels on Inputs (rule R2).
    if methods:
        rng = 'F%d:%s%d' % (b.gv_levels[0], L(5 + len(methods)), b.gv_levels[-1])
        r = s.one('chk_gv', 'Check total: sum and sum of squares of the grid', '$', None,
                  '=SUM(%s)+SUMPRODUCT(%s,%s)' % (rng, rng, rng), F_PS, note='Compared on Checks with the same total built on Cases')
        b.sens_tables.append({'title': 'Value per share at a given EBIT margin in year ten', 'row': r, 'sources': None,
                              'grid': {'levels': ['gl%d' % q for q in range(len(levels))],
                                       'blocks': [(blocks[m]['vps'], blocks[m]['m10'], blocks[m]['slope']) for m in methods]}})
    s.gap()
    # Proofs of the margin the price requires.
    pr = [c for c in b.cases['cases'] if c['group'] == 'proof']
    if pr:
        s.sec('Proof of the margin the market price requires: full recalculations')
        s.note(s.r - 1, 'Value per share at the solved margin; n.a. where the solve is not exact, so no proof is claimed')
        for c in pr:
            s.one('proof_' + c['key'], '%d. %s' % (c['number'], c['label']), '$', None, '=Cases!$J$%d' % b.proof_rows[c['key']], F_PS)
        s.one('proof_px', 'Market price', '$', None, '=Cases!$E$%d' % C.k['price'], F_PS)
        s.gap()
    illustration(b, s)
    if b.extras.get('sensitivity_blocks'):
        # Company rows that read the case blocks (signposts by year, say): one row a period, a column a path.
        from .workbook_data import extras_rows
        extras_rows(b, s, None, None, blocks=b.extras['sensitivity_blocks'], cols=list('EFGHIJ'))
    s.error_count()
    return s


def illustration(b, s):
    spec = b.extras.get('fee_illustration')
    if not spec:
        return
    C = b.s['Cases']
    I = b.s['Inputs']
    k = s.k
    base = b.blocks['scenario_base']
    s.sec(spec['title'])
    s.one('f_oi', 'Operating profit in year ten, base case', '$m', None, '=Cases!$P$%d' % base['ebit'], F_M)
    s.one('f_rev', 'Revenue in year ten, base case', '$m', None, '=Cases!$P$%d' % base['rev'], F_M)
    s.one('f_rev0', 'Revenue, base year', '$m', None, '=Cases!$F$%d' % base['rev'], F_M)
    s.one('f_m0', 'Operating margin, base year', '%', None, '=Cases!$E$%d' % C.k['f_m0_c'], F_PCT)
    s.one('f_n', 'Years', 'count', None, '=Cases!$P$8', F_CNT)
    s.one('f_gap', 'Profit needed above the base-year margin', '$m', None, '=E%d-E%d*E%d' % (k['f_oi'], k['f_rev'], k['f_m0']), F_M,
          note='Year-ten operating profit less year-ten revenue at the base-year margin')
    key = spec.get('price_case', 'scenario_base')
    s.one('f_mpx', 'Year-ten margin the price requires, in its case', '%', None, '=Cases!$E$%d' % b.blocks[key]['y10_x'], F_PCT,
          note='n.a. where that solve is not exact')
    b.shown_margins.append((key, 'y10_x'))
    s.one('f_gap_px', 'Profit the price needs above the base margin', '$m', None, '=IF(COUNT(E%d)=1,(E%d-E%d)*E%d,"n.a.")' % (
        k['f_mpx'], k['f_mpx'], k['f_m0'], k['f_rev']), F_M)
    s.one('f_fee', spec['fee_label'], '$m', None, '=Cases!$E$%d' % C.k['f_fee_c'], F_M)
    s.one('f_scaled', 'The same, grown in line with revenue', '$m', None, '=E%d*E%d/E%d' % (k['f_fee'], k['f_rev'], k['f_rev0']), F_M)
    s.one('f_k0', 'Share kept as profit, low', '%', None, '=Cases!$E$%d' % C.k['f_k0_c'], F_PCT)
    s.one('f_k1', 'Share kept as profit, high', '%', None, '=Cases!$E$%d' % C.k['f_k1_c'], F_PCT)
    s.header_row('Fee revenue growth a year', ['Low', 'Middle', 'High'])
    r = s.row('f_g', 'Growth a year', '%')
    for c, j in zip('EFG', range(3)):
        s.v(c, r, '=Cases!$E$%d' % C.k['f_g%d_c' % j], F_PCT)
    r = s.row('f_y10', 'Fee revenue in year ten', '$m')
    for c in 'EFG':
        s.v(c, r, '=%s*(1+%s%d)^%s' % (s.ref('f_fee'), c, k['f_g'], s.ref('f_n')), F_M)
    r = s.row('f_above', 'Above the amount that grows with revenue', '$m')
    for c in 'EFG':
        s.v(c, r, '=%s%d-%s' % (c, k['f_y10'], s.ref('f_scaled')), F_M)
    for key, label, kc in (('f_p0', 'Profit if the low share is kept', 'f_k0'), ('f_p1', 'Profit if the high share is kept', 'f_k1')):
        r = s.row(key, label, '$m')
        for c in 'EFG':
            s.v(c, r, '=%s%d*%s' % (c, k['f_above'], s.ref(kc)), F_M)
    r = s.row('f_kb', 'Share that must be kept for the base case', '%', None, 'Above 100% means more than all of it')
    for c in 'EFG':
        s.v(c, r, '=%s/%s%d' % (s.ref('f_gap'), c, k['f_above']), F_PCT)
    r = s.row('f_kp', 'Share that must be kept for the market price', '%')
    for c in 'EFG':
        s.v(c, r, '=IF(COUNT(%s)=1,%s/%s%d,"n.a.")' % (s.ref('f_gap_px'), s.ref('f_gap_px'), c, k['f_above']), F_PCT)
    s.gap()
