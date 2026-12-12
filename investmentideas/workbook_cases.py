"""The alternative cases of the workbook, derived from a saved run: one per figure the engine publishes.

Each case is a full recalculation on the Cases sheet. ``catalog(builder)`` returns
the rate variants (columns of the WACC sheet), the forecast paths (rows of the
Inputs sheet that a case can select) and the cases themselves, each with the
engine's value per share and the place in ``valuation.json`` it comes from.

Two block shapes reproduce the engine's ``_project``. A *full* block recomputes the
forecast (growth, margin, taxes, reinvestment, steady-state years, the extension
years of a longer competitive-advantage period) as well as the discounting and the
continuing value. A *rate* block reuses the cash flows of its scenario's full
block and recomputes the discount-rate path, the discounting and the continuing
value; the builder uses it only where the engine's case leaves the forecast years
unchanged (the case changes rates, terminal growth, the return on new capital,
the terminal tax rate or the R&D add-back, and the forecast has no steady-state
years), which ``_project`` confirms: the forecast cash flows depend on none of
those inputs then.

A case whose figure is a solution the engine found by search (the margin, growth,
return or rate the price requires) carries the engine's solution as an input and a
``target``: the value its full recalculation must reproduce (the market price, or
the house value for the flat-rate equivalent).
"""
from __future__ import annotations

import math

from . import valuation
from .cap_fade import industry_fade

SCN = ('bear', 'base', 'bull')
NAME = {'bear': 'Pessimistic', 'base': 'Base', 'bull': 'Optimistic'}
# Rules a case chooses from (model-style 5.5: a method is a switch built from a list, never a typed zero).
RATE_METHODS = ('Rate path', 'One rate in every year', 'Terminal at Treasury plus premium', 'Initial rate in every year')
GROWTH_RULES = ('Treasury rate of the case', 'Stated, at most the Treasury rate', 'Stated')
RETURN_RULES = ('Terminal discount rate', 'Fixed return', 'Terminal rate plus a margin',
                'Higher of the terminal rate and a return', 'Forecast capital efficiency')
RND_RULES = ('Added back', 'Expensed')


class Case(dict):
    """One case: a dict with defaults, so the sheet builders read every field the same way."""

    def __init__(self, key, label, **fields):
        base = dict(key=key, label=label, kind='full', scenario='base', growth=None, margin=None, s2c=None,
                    growth_add=0.0, margin_add=0.0, margin_ramp=0.0, tax=None, terminal_tax=None, explicit=10,
                    model=10, rnd=None, variant='house', method=RATE_METHODS[0], shift=0.0, flat=None,
                    growth_rule=None, stated_growth=None, roic_rule=None, roic=None, engine=None, engine_path=None,
                    target=None, source='HA', group='convention', note=None, alias=None, extension=None,
                    published=True)
        base.update(fields)
        super().__init__(base)
        for name in ('growth', 'margin', 's2c'):
            if self[name] is None:
                self[name] = self['scenario']


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def pct(x):
    """A rate in plain words, with no more decimals than it carries ('15%', '16.5%')."""
    return '%s%%' % _short(x * 100)


def points(x):
    """A change in rate in points ('1 point', '0.5 points')."""
    v = _short(abs(x) * 100)
    return '%s point%s' % (v, '' if v == '1' else 's')


def _short(v):
    text = ('%.4f' % round(v, 4)).rstrip('0').rstrip('.')
    return text or '0'


def moved(x, what='lower', other='higher'):
    """'1 point lower', '2 points higher' or 'as in the run' for a change in rate."""
    if abs(x) < 1e-12:
        return 'as in the run'
    return '%s %s' % (points(x), what if x < 0 else other)


def catalog(b):
    """{'variants', 'paths', 'cases', 'not_covered'} for the builder's run."""
    run = b.run
    val, plan = run.val, run.plan
    defs = run.definitions
    base = defs['base']
    follows = {s: bool(defs[s].get('terminal_roic_follows_rate')) for s in SCN}
    house_growth_rule = {s: (GROWTH_RULES[0] if defs[s].get('terminal_growth_source') == 'risk_free_rate'
                             else GROWTH_RULES[1] if run.glide else GROWTH_RULES[2]) for s in SCN}
    out = {'variants': [], 'growth_paths': [], 'margin_paths': [], 's2c_paths': [], 'cases': [], 'not_covered': [],
           'house_growth_rule': house_growth_rule}
    spec = plan.get('discount_rate') or {}

    # ---------------------------------------------------------- rate variants (WACC columns)
    def variant(key, label, **kw):
        item = dict(key=key, label=label, rf_shift=0.0, month=None, beta=None, kd=None, tax=None, premium=0.0,
                    erp=None, rf=None, source='HA', note=None)
        item.update(kw)
        out['variants'].append(item)
        return key
    variant('house', 'The run\'s rates', note='The rates the engine values the company at')
    rows = {row['name']: row for row in val.get('convention_panel', {}).get('rows', [])}
    for delta in valuation.TREASURY_SHIFTS:
        name = 'treasury_rate_%s_%.0f_bp' % ('minus' if delta < 0 else 'plus', abs(delta) * 1e4)
        if name in rows and rows[name].get('status') in ('calculated', 'fragile_spread'):
            variant(name, 'Treasury rate %+.0f point%s' % (delta * 100, 's' if abs(delta) > .011 else ''),
                    rf_shift=delta, note='Premium and debt spread held')
    for which in ('lowest', 'highest'):
        row = rows.get('rate_history_' + which)
        if row and row.get('observed_at'):
            variant('rate_history_' + which, '%s-value month' % which.title(), month=row['observed_at'],
                    note='The month of ten years of rates at which the engine finds the %s value' % which)
    for item in (b.extras.get('rate_variants') or []):
        variant(item['key'], item['label'], **{k: v for k, v in item.items() if k not in ('key', 'label')})
    country = rows.get(valuation.COUNTRY_RISK_ROW)
    premium = (plan.get('country_risk_reference') or {}).get('weighted_premium')
    if country and country.get('status') in ('calculated', 'fragile_spread') and _number(premium):
        variant('country', 'Country premium on the cost of equity', premium=premium,
                note='Revenue-weighted country risk premium added to the cost of equity')
    for check in plan.get('beta_cross_checks') or []:
        beta = check.get('unlevered_beta') or {}
        if beta.get('calculation') == 'historical_issuer_cash_corrected':
            variant('beta:' + check['name'], 'Beta: ' + _beta_label(check['name']),
                    beta=('issuer', beta['historical_equity_beta']), source=_first(beta.get('source_refs'), 'HA'))
        elif _number(beta.get('value')):
            variant('beta:' + check['name'], 'Beta: ' + _beta_label(check['name']), beta=('value', beta['value']),
                    source=_first(beta.get('source_refs'), 'HA'))
        else:
            out['not_covered'].append('beta cross-check %s: an unlevered beta record the workbook does not build' % check['name'])
    for comp in plan.get('calibration_comparisons') or []:
        over = comp.get('overrides') or {}
        kw = {}
        beta = over.get('unlevered_beta')
        if beta:
            if beta.get('calculation') == 'historical_issuer_cash_corrected':
                kw['beta'] = ('issuer', beta['historical_equity_beta'])
            elif _number(beta.get('value')):
                kw['beta'] = ('value', beta['value'])
            else:
                out['not_covered'].append('calibration comparison %s: beta record not built' % comp['name'])
                continue
        if 'risk_free_rate' in over:
            kw['rf'], kw['erp'] = over['risk_free_rate']['value'], over['equity_risk_premium']['value']
        if 'pretax_cost_of_debt' in over:
            kw['kd'] = over['pretax_cost_of_debt']['value']
        if 'marginal_tax_rate' in over:
            kw['tax'] = over['marginal_tax_rate']['value']
        variant('calib:' + comp['name'], 'Comparison: ' + _beta_label(comp['name']), keep_kd=True,
                source=_first((beta or {}).get('source_refs'), 'HA'), **kw)

    # ---------------------------------------------------------- forecast paths (Inputs rows)
    def path(family, key, label, **kw):
        item = dict(key=key, label=label)
        item.update(kw)
        out[family + '_paths'].append(item)
    for s in SCN:
        path('growth', s, NAME[s], scenario=s, kind='scenario')
        path('margin', s, NAME[s], scenario=s, kind='scenario')
        path('s2c', s, NAME[s], scenario=s, kind='scenario')
    for name, over in (plan.get('counterfactuals') or {}).items():
        res = (val.get('counterfactuals') or {}).get(name)
        if res is None:
            continue
        label = 'Alternative: ' + plain(name)
        if 'operating_overrides' in over or 'growth_rates' in over:
            path('growth', 'cf:' + name, label, kind='counterfactual', name=name)
        if 'operating_overrides' in over or 'ebit_margins' in over:
            path('margin', 'cf:' + name, label, kind='counterfactual', name=name)
        if 'sales_to_capital' in over:
            path('s2c', 'cf:' + name, label, kind='counterfactual', name=name, spec=over['sales_to_capital'])
    for item in b.extras.get('paths') or []:
        path(item['family'], item['key'], item['label'], kind='row', row=item['row'],
             rnd_scenario=item.get('rnd_scenario', 'base'))
    peak = (plan.get('cost_path_reference') or {}).get('max_operating_margin')
    if _number(peak):
        path('margin', 'peak', 'Base, capped at the reported peak', kind='peak', peak=peak)

    cases = out['cases']

    def add(case):
        cases.append(case)
        return case

    # ---------------------------------------------------------- the three scenarios
    order = ('base', 'bear', 'bull')
    for s in order:
        add(Case('scenario_' + s, NAME[s] + ' scenario', scenario=s, group='scenario',
                 engine=val['scenarios'][s]['per_share_value'], engine_path='scenarios.%s.per_share_value' % s))
    # ---------------------------------------------------------- counterfactuals (and the monitoring cases that name them)
    for name, over in (plan.get('counterfactuals') or {}).items():
        res = (val.get('counterfactuals') or {}).get(name)
        if res is None:
            continue
        c = Case('cf_' + name, 'Alternative: ' + plain(name), group='counterfactual', engine=res['per_share_value'],
                 engine_path='counterfactuals.%s.per_share_value' % name)
        if 'operating_overrides' in over or 'growth_rates' in over:
            c['growth'] = 'cf:' + name
        if 'operating_overrides' in over or 'ebit_margins' in over:
            c['margin'] = 'cf:' + name
        if 'sales_to_capital' in over:
            c['s2c'] = 'cf:' + name
        if 'tax_rate' in over:
            c['tax'] = over['tax_rate']
        if 'terminal_tax_rate' in over:
            c['terminal_tax'] = over['terminal_tax_rate']
        if 'terminal_roic' in over:
            c['roic_rule'], c['roic'] = RETURN_RULES[1], over['terminal_roic']
        if 'terminal_growth' in over:
            c['growth_rule'], c['stated_growth'] = GROWTH_RULES[2], over['terminal_growth']
        if 'wacc' in over:
            c['method'], c['flat'] = RATE_METHODS[1], over['wacc']
        if 'rnd_share_path' in over:
            out['not_covered'].append('counterfactual %s overrides the R&D share directly' % name)
        unsupported = set(over) - {'operating_overrides', 'growth_rates', 'ebit_margins', 'sales_to_capital', 'tax_rate',
                                   'terminal_tax_rate', 'terminal_roic', 'terminal_growth', 'wacc', 'terminal_growth_basis'}
        if unsupported:
            out['not_covered'].append('counterfactual %s: %s' % (name, ', '.join(sorted(unsupported))))
            continue
        add(c)

    # ---------------------------------------------------------- convention panel
    terminal = run.engine['scenarios']['base'].get('terminal_rate', base.get('wacc'))
    labels = {
        'constant_initial_rate': 'The initial rate held in every year and after the forecast',
        'damodaran_default_terminal_rate': 'Terminal rate at the Treasury rate plus the premium',
        'terminal_growth_at_risk_free_rate': 'Terminal growth at the Treasury rate',
        'tax_to_marginal_rate': 'Tax after the forecast at the marginal rate',
        'terminal_return_equals_terminal_rate': 'Return on new capital at the terminal rate',
        'terminal_return_earlier_house_rule': 'Return on new capital: the earlier house rule',
        'terminal_return_rate_plus_4_points': 'Return on new capital at the terminal rate plus 4 points',
        'base_margin_held_at_reported_peak': 'Margin never above the reported peak',
        'terminal_return_15_percent': 'Return on new capital fixed at 15%',
        'terminal_return_25_percent': 'Return on new capital fixed at 25%',
        'terminal_reinvestment_continues_forecast': 'Reinvestment after the forecast at the forecast efficiency',
        'terminal_rnd_expensed': 'R&D left expensed after the forecast',
        'required_return_minus_1_point': 'Every discount rate 1 point lower',
        'required_return_plus_1_point': 'Every discount rate 1 point higher',
        'competitive_advantage_period_5_years': 'Competitive advantage period of 5 years',
        'competitive_advantage_period_15_years': 'Competitive advantage period of 15 years',
        'competitive_advantage_period_20_years': 'Competitive advantage period of 20 years',
        'competitive_advantage_period_industry_fade': 'Competitive advantage period by the industry fade',
        'rate_history_lowest': 'Rates of the lowest-value month',
        'rate_history_highest': 'Rates of the highest-value month',
        valuation.COUNTRY_RISK_ROW: 'Country risk premium on the cost of equity',
    }
    median_roic = (plan.get('terminal_return_reference') or {}).get('median_return_on_capital')
    fade = industry_fade(valuation._bottom_up_sectors(plan))
    for row in val.get('convention_panel', {}).get('rows', []):
        name, status = row['name'], row.get('status')
        if status not in ('calculated', 'fragile_spread'):
            continue
        fig = dict(engine=row['per_share_value'], engine_path='convention_panel.rows[%s].per_share_value' % name,
                   group='convention' if row.get('kind') in ('convention', 'sensitivity') else row.get('kind'))
        label = labels.get(name)
        if name.startswith('treasury_rate_'):
            add(Case(name, row_label(row, name), variant=name, group='regime', **{k: v for k, v in fig.items() if k != 'group'}))
            continue
        if label is None:
            out['not_covered'].append('convention panel row %s' % name)
            continue
        c = Case(name, label, **fig)
        if name == 'constant_initial_rate':
            c.update(method=RATE_METHODS[3])
        elif name == 'damodaran_default_terminal_rate':
            c.update(method=RATE_METHODS[2])
        elif name == 'terminal_growth_at_risk_free_rate':
            c.update(growth_rule=GROWTH_RULES[0])
        elif name == 'tax_to_marginal_rate':
            c.update(terminal_tax={'marginal': True})
        elif name == 'terminal_return_equals_terminal_rate':
            c.update(roic_rule=RETURN_RULES[0])
        elif name == 'terminal_return_earlier_house_rule':
            c.update(roic_rule=RETURN_RULES[3], roic={'earlier_rule': median_roic})
        elif name == 'terminal_return_rate_plus_4_points':
            c.update(roic_rule=RETURN_RULES[2], roic=0.04)
        elif name == 'base_margin_held_at_reported_peak':
            c.update(margin='peak')
        elif name == 'terminal_return_15_percent':
            c.update(roic_rule=RETURN_RULES[1], roic=0.15)
        elif name == 'terminal_return_25_percent':
            c.update(roic_rule=RETURN_RULES[1], roic=0.25)
        elif name == 'terminal_reinvestment_continues_forecast':
            c.update(roic_rule=RETURN_RULES[4], rnd=RND_RULES[1])
        elif name == 'terminal_rnd_expensed':
            c.update(rnd=RND_RULES[1])
        elif name in ('required_return_minus_1_point', 'required_return_plus_1_point'):
            c.update(shift=-0.01 if 'minus' in name else 0.01)
        elif name.startswith('competitive_advantage_period_'):
            years = row.get('horizon_years')
            if name.endswith('industry_fade'):
                years = run.explicit + fade['extension_years'] if fade.get('status') == 'mapped' else years
                if years:
                    c['label'] = 'Competitive advantage period by the industry fade, %d years' % years
            if not years:
                out['not_covered'].append(name)
                continue
            if years < run.explicit:
                c.update(explicit=years, model=10)
            else:
                c.update(explicit=years, model=years, extension=years)
        elif name.startswith('rate_history_'):
            c.update(variant=name)
        elif name == valuation.COUNTRY_RISK_ROW:
            if 'country' not in [v['key'] for v in out['variants']]:
                out['not_covered'].append(name)
                continue
            c.update(variant='country')
        add(c)

    # ---------------------------------------------------------- sensitivity grid
    for i, row in enumerate(val.get('sensitivity') or []):
        if row.get('per_share_value') is None:
            continue
        if run.glide:
            shift, growth = row['rate_shift'], row['terminal_growth']
            add(Case('sensitivity_%d' % i, 'Rates %s, growth after the forecast %s' % (
                moved(shift), moved(growth - base['terminal_growth'])),
                shift=shift, growth_rule=GROWTH_RULES[2], stated_growth={'offset': growth - base['terminal_growth']},
                engine=row['per_share_value'], engine_path='sensitivity[%d].per_share_value' % i, group='sensitivity'))
        else:
            add(Case('sensitivity_%d' % i, 'One rate of %s, growth after the forecast of %s' % (pct(row['wacc']), pct(row['terminal_growth'])),
                     method=RATE_METHODS[1],
                     flat=row['wacc'], growth_rule=GROWTH_RULES[2], stated_growth=row['terminal_growth'],
                     engine=row['per_share_value'], engine_path='sensitivity[%d].per_share_value' % i, group='sensitivity'))

    market = val.get('market_price')
    # ---------------------------------------------------------- reverse DCF
    for i, g in enumerate((val.get('reverse_dcf') or {}).get('constant_annual_growth_solutions') or []):
        path('growth', 'const:%d' % i, 'Constant growth the price requires' + (' (%d)' % (i + 1) if i else ''),
             kind='constant', value=g, engine_path='reverse_dcf.constant_annual_growth_solutions[%d]' % i)
        add(Case('reverse_dcf_%d' % i, 'Constant growth the price requires, recalculated', growth='const:%d' % i,
                 target='price', group='solve', engine_path='reverse_dcf.constant_annual_growth_solutions[%d]' % i,
                 note='Proof: value at the engine\'s solved growth equals the market price'))
    # ---------------------------------------------------------- price requirements
    for i, row in enumerate((val.get('price_requirements') or {}).get('rows') or []):
        name, status = row['input'], row.get('status')
        if status not in ('solved', 'not_reachable'):
            continue
        x = row['needed'] if status == 'solved' else row['at']
        key = 'price_requirement_' + name
        ref = {'engine': key}
        common = dict(group='solve', engine_path='price_requirements.rows[%d].%s' % (i, 'needed' if status == 'solved' else 'at'))
        if status == 'solved':
            common.update(target='price', note='Proof: value at the engine\'s solution equals the market price')
        else:
            common.update(engine=row['closest_value'], note='The engine finds no solution; this is the value at the end of its search')
        label = {'revenue_growth': 'Growth added in every year the price requires',
                 'ebit_margin': 'Margin added in every year the price requires',
                 'terminal_roic': 'Return on new capital the price requires',
                 'sales_to_capital': 'Sales-to-capital the price requires',
                 'terminal_growth': 'Growth after the forecast the price requires'}[name]
        if status != 'solved':
            label = label.replace('the price requires', 'at the end of the search')
        c = Case(key, label, value_spec=(x, row), **common)
        if name == 'revenue_growth':
            c['growth_add'] = ref
        elif name == 'ebit_margin':
            c['margin_add'] = ref
        elif name == 'terminal_roic':
            c.update(roic_rule=RETURN_RULES[1], roic=ref)
        elif name == 'sales_to_capital':
            path('s2c', 'flat:' + key, 'One ratio in every year: ' + label.lower(), kind='flat', value=ref)
            c['s2c'] = 'flat:' + key
        elif name == 'terminal_growth':
            c.update(growth_rule=GROWTH_RULES[2], stated_growth=ref)
        add(c)
    # ---------------------------------------------------------- implied return at the price
    implied = val.get('implied_return_at_price') or {}
    for s in SCN:
        row = (implied.get('scenarios') or {}).get(s) or {}
        if row.get('implied_return') is not None:
            add(Case('implied_return_' + s, NAME[s] + ': one rate at which value equals the price', scenario=s,
                     method=RATE_METHODS[1], flat={'engine': 'implied_return_' + s}, target='price', group='solve',
                     engine_path='implied_return_at_price.scenarios.%s.implied_return' % s))
        if row.get('required_return_flat_equivalent') is not None:
            add(Case('required_return_' + s, NAME[s] + ': one rate that gives the house value', scenario=s,
                     method=RATE_METHODS[1], flat={'engine': 'required_return_' + s}, target=('house', s), group='solve',
                     engine_path='implied_return_at_price.scenarios.%s.required_return_flat_equivalent' % s))
        if row.get('parallel_shift_of_house_path_to_price') is not None:
            add(Case('parallel_shift_' + s, NAME[s] + ': rate path moved until value equals the price', scenario=s,
                     shift={'engine': 'parallel_shift_' + s}, target='price', group='solve',
                     engine_path='implied_return_at_price.scenarios.%s.parallel_shift_of_house_path_to_price' % s))
    weighted = implied.get('probability_weighted_value') or {}
    for which, field in (('implied', 'implied_return'), ('required', 'required_return_flat_equivalent')):
        if weighted.get(field) is None:
            continue
        for s in SCN:
            if defs[s]['probability'] > 0:
                add(Case('weighted_%s_%s' % (which, s), NAME[s] + ': the weighted %s rate' % ('price' if which == 'implied' else 'house'),
                         scenario=s, method=RATE_METHODS[1], flat={'engine': 'weighted_' + which}, group='solve',
                         engine_path='implied_return_at_price.probability_weighted_value.' + field, published=False,
                         note='Part of the weighted solve: probabilities times these values give the %s' % (
                             'market price' if which == 'implied' else 'weighted value')))
    # ---------------------------------------------------------- computed diagnostics
    cd = val.get('computed_diagnostics') or {}
    for j, row in enumerate((cd.get('uniform_tax') or {}).get('changes') or []):
        if row.get('status') != 'calculated':
            continue
        for s in SCN:
            tt = {'value': row['tax_rate']} if 'terminal_tax_rate' in defs[s] else None
            add(Case('uniform_tax_%d_%s' % (j, s), '%s: one tax rate of %s for all scenarios' % (NAME[s], pct(row['tax_rate'])),
                     scenario=s, tax=row['tax_rate'], terminal_tax=tt, group='diagnostic',
                     engine=row['scenario_per_share_values'][s],
                     engine_path='computed_diagnostics.uniform_tax.changes[%d].scenario_per_share_values.%s' % (j, s)))
    for j, row in enumerate((cd.get('base_capital_efficiency') or {}).get('changes') or []):
        if row.get('status') != 'calculated':
            continue
        key = 'capital_efficiency_%d' % j
        path('s2c', 'flat:' + key, 'One ratio in every year: %.2fx' % row['sales_to_capital'], kind='flat', value=row['sales_to_capital'],
             engine_path='computed_diagnostics.base_capital_efficiency.changes[%d].sales_to_capital' % j)
        add(Case(key, 'Sales-to-capital held at %.2fx' % row['sales_to_capital'], s2c='flat:' + key, group='diagnostic',
                 engine=row['per_share_value'],
                 engine_path='computed_diagnostics.base_capital_efficiency.changes[%d].per_share_value' % j))
    for s in SCN:
        t = (cd.get('terminal_transition') or {}).get(s) or {}
        value = t.get('alternative_per_share_value_if_forecast_sales_to_capital_continued')
        if value is None:
            continue
        if s == 'base' and 'terminal_reinvestment_continues_forecast' in [c['key'] for c in cases]:
            add(Case('transition_base', 'Base: reinvestment after the forecast at the forecast efficiency', kind='alias',
                     alias='terminal_reinvestment_continues_forecast', engine=value, group='diagnostic',
                     engine_path='computed_diagnostics.terminal_transition.base.alternative_per_share_value_if_forecast_sales_to_capital_continued'))
            continue
        add(Case('transition_' + s, NAME[s] + ': reinvestment after the forecast at the forecast efficiency', scenario=s,
                 roic_rule=RETURN_RULES[4], rnd=RND_RULES[1], group='diagnostic', engine=value,
                 engine_path='computed_diagnostics.terminal_transition.%s.alternative_per_share_value_if_forecast_sales_to_capital_continued' % s))
    at_wacc = cd.get('base_terminal_return_at_wacc') or {}
    if at_wacc.get('per_share_value') is not None:
        if follows['base']:
            add(Case('terminal_return_at_wacc', 'Base: return on new capital at the terminal rate', kind='alias',
                     alias='scenario_base', engine=at_wacc['per_share_value'], group='diagnostic',
                     engine_path='computed_diagnostics.base_terminal_return_at_wacc.per_share_value'))
        else:
            add(Case('terminal_return_at_wacc', 'Base: return on new capital at the terminal rate', roic_rule=RETURN_RULES[0],
                     engine=at_wacc['per_share_value'], group='diagnostic',
                     engine_path='computed_diagnostics.base_terminal_return_at_wacc.per_share_value'))
    for j, row in enumerate((cd.get('base_wacc') or {}).get('changes') or []):
        if row.get('status') != 'calculated':
            continue
        alias = 'required_return_%s_1_point' % ('minus' if row['wacc_change_percentage_points'] < 0 else 'plus')
        if alias in [c['key'] for c in cases]:
            add(Case('base_wacc_%d' % j, 'Base: every rate %s, as a diagnostic' % moved(row['wacc_change_percentage_points'] / 100), kind='alias', alias=alias,
                     engine=row['per_share_value'], group='diagnostic',
                     engine_path='computed_diagnostics.base_wacc.changes[%d].per_share_value' % j))
        else:
            add(Case('base_wacc_%d' % j, 'Base: every rate %s' % moved(row['wacc_change_percentage_points'] / 100), shift=row['wacc_change_percentage_points'] / 100,
                     engine=row['per_share_value'], group='diagnostic',
                     engine_path='computed_diagnostics.base_wacc.changes[%d].per_share_value' % j))
    # ---------------------------------------------------------- beta checks and rate comparisons
    for i, row in enumerate(val.get('beta_cross_checks') or []):
        key = 'beta:' + row['name']
        if row.get('status') != 'calculated' or key not in [v['key'] for v in out['variants']]:
            continue
        add(Case('beta_check_' + row['name'], 'Beta: ' + _beta_label(row['name']), variant=key, group='regime',
                 engine=row['per_share_value'], engine_path='beta_cross_checks[%d].per_share_value' % i))
    for i, row in enumerate(val.get('calibration_comparisons') or []):
        key = 'calib:' + row['name']
        if row.get('status') != 'calculated' or key not in [v['key'] for v in out['variants']]:
            continue
        add(Case('comparison_' + row['name'], 'Comparison: ' + _beta_label(row['name']), variant=key, group='regime',
                 engine=row['per_share_value'], engine_path='calibration_comparisons[%d].per_share_value' % i))
    # ---------------------------------------------------------- company extras and the margin proofs
    for item in b.extras.get('cases') or []:
        fields = {k: v for k, v in item.items() if k not in ('key', 'label')}
        fields.setdefault('group', 'extra')
        fields.setdefault('source', 'HC')
        add(Case(item['key'], item['label'], **fields))
    # Every scenario's margin the price requires is shown on Summary, so each gets its own proof (review 2, M3); the
    # extras may add cases of their own.
    proofs = list(b.extras.get('margin_proofs') or ['scenario_base'])
    proofs += [key for key in ('scenario_base', 'scenario_bear', 'scenario_bull') if key not in proofs]
    for key in proofs:
        src = next((c for c in cases if c['key'] == key), None)
        if src is None:
            continue
        for path_kind, label in (('same', 'the same points added in every year'), ('ramp', "the base case's margins plus an amount that grows evenly to year ten")):
            fields = {k: v for k, v in src.items() if k not in ('key', 'label', 'engine', 'engine_path', 'target', 'alias',
                                                                'note', 'group', 'published', 'source')}
            fields.update(target='price', group='proof', source='HA', proof_of=key, proof_path=path_kind,
                          note='Proof: %s, solved on %s' % (label, src['label'].lower()))
            add(Case('proof_%s_%s' % (path_kind, key), src['label'] + ': margin the price requires, ' + label, **fields))
    numbered(out)
    decide_shapes(out, run)
    seen = {}
    for c in out['cases']:
        if c['label'] in seen:
            raise ValueError('cases %d and %d share the label %r' % (seen[c['label']], c['number'], c['label']))
        seen[c['label']] = c['number']
    return out


def numbered(out):
    for n, case in enumerate(out['cases'], 1):
        case['number'] = n


def decide_shapes(out, run):
    """Full block, rate block or alias for each case (module docstring)."""
    keys = {c['key']: c for c in out['cases']}
    # A case a margin proof solves on needs the margin rows of a full block.
    proof_sources = {c['proof_of'] for c in out['cases'] if c.get('proof_of')}
    for c in out['cases']:
        if c['kind'] == 'alias':
            continue
        same_ops = (c['key'] not in proof_sources and c['growth'] == c['scenario'] and c['margin'] == c['scenario'] and c['s2c'] == c['scenario'] and
                    _zero(c['growth_add']) and _zero(c['margin_add']) and _zero(c['margin_ramp']) and c['tax'] is None
                    and c['explicit'] == run.explicit and c['model'] == run.explicit and not c.get('proof_of'))
        c['kind'] = 'rate' if (same_ops and c['group'] != 'scenario') else 'full'
        if c['kind'] == 'rate':
            c['parent'] = 'scenario_' + c['scenario']
    for c in out['cases']:
        if c['kind'] == 'alias' and c['alias'] not in keys:
            raise ValueError('alias %s names no case' % c['alias'])


def _zero(value):
    return isinstance(value, (int, float)) and value == 0


def _first(refs, default):
    return refs[0] if isinstance(refs, list) and refs else default


def _beta_label(name):
    return {'regression_beta': 'measured regression beta', 'blume_adjusted_regression_beta': 'regression beta moved toward one',
            'historical_regression_beta': 'measured regression beta', 'historical_issuer_beta': 'measured issuer beta'}.get(
        name, plain(name))


def plain(name):
    """A plain-words label from a case's code name ('slower_membership_advertising_fees' -> 'Slower membership advertising fees')."""
    text = str(name).replace('_', ' ').replace('-', ' ').strip()
    text = text.replace(' ai ', ' AI ').replace('ai ', 'AI ' if text.startswith('ai ') else 'ai ')
    for word, fixed in ((' us ', ' U.S. '), (' rnd', ' R&D'), (' fy', ' FY'), (' q1', ' Q1'), (' h1', ' H1'),
                        (' capex ', ' capital spending ')):
        text = (' ' + text + ' ').replace(word, fixed).strip()
    return text[:1].upper() + text[1:]


def monitoring_label(row, index):
    """Display a neutral name in both sheets without altering the case or its inputs."""
    from .workbook import BANNED
    for key in ('name', 'counterfactual', 'calibration_comparison'):
        label = plain(row.get(key) or '')
        if label and not BANNED.search(label):
            return label
    return 'Scenario %d' % (index + 1)


def row_label(row, name):
    delta = {'minus_200': -2, 'minus_100': -1, 'plus_100': 1, 'plus_200': 2}
    for k, v in delta.items():
        if k in name:
            return 'Treasury rate %+d point%s' % (v, 's' if abs(v) > 1 else '')
    return plain(name)
