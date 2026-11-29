"""Write Walmart's company extras for the workbook builder (workbook-proof/inputs/WMT-extras.json).

The filings-pack rows, the October balances, the margin bridge, the Advantage grid and the cases the report
cites come from the hand-built prototype workbook (S/xl/Walmart-model.xlsx, the one round 10 reviewed) and
from report v3.8. Typed values are lifted cell by cell; formulas are translated to the builder's key syntax
({key} is the same column of that row, X[key] a fixed column). Sign conventions follow round 10's M4:
liabilities and cash paid are negative.

usage: python3 wmt_extras.py OLD_WORKBOOK OLD_KEYS OUT_JSON
"""
import json
import re
import sys
from openpyxl import load_workbook

old_path, keys_path, out_path = sys.argv[1:4]
OLD = json.load(open(keys_path))
wf = load_workbook(old_path)
wv = load_workbook(old_path, data_only=True)
HROW = {v: k for k, v in OLD['H'].items() if isinstance(v, int)}
RENAME = {}                       # old History key -> new key where the builder names it differently
YEARS = 'EFGHIJKLMNOPQRS'
UNIT = {'%': '%', '$m': '$m', '$': '$', 'm shares': 'm shares', 'count': 'count', 'm sq ft': 'm sq ft', 'x': 'x', 'date': 'date'}


def translate(formula, own):
    """Old History formula in column ``own`` -> the extras template."""
    def ref(m):
        dc, c, dr, r = m.group(1), m.group(2), m.group(3), int(m.group(4))
        if r not in HROW:
            raise ValueError('row %d of the old History has no key: %s' % (r, formula))
        key = RENAME.get(HROW[r], HROW[r])
        if c == own and not dc:
            return '{%s}' % key
        return '%s%s%s[%s]' % (dc, c, dr, key)
    return re.sub(r'(\$?)([A-Z]{1,3})(\$?)(\d+)', ref, formula)


def lift(key, label=None, note=None, unit=None, sign=1, formula=None, values=None, source=None, **extra):
    r = OLD['H'][key]
    ws, wsv = wf['History'], wv['History']
    row = {'key': key, 'label': label or ws['B%d' % r].value, 'unit': unit or UNIT.get(ws['C%d' % r].value, '$m')}
    src = source if source is not None else ws['D%d' % r].value
    if src:
        row['source'] = src
    n = note if note is not None else ws['U%d' % r].value
    if n:
        row['note'] = n
    if formula:
        row['formula'] = formula[0]
        row['columns'] = formula[1]
    elif values is not None:
        row['values'] = values
    else:
        typed, forms = {}, {}
        for c in YEARS + 'T':
            v = ws['%s%d' % (c, r)].value
            if v is None:
                continue
            if isinstance(v, str) and v.startswith('='):
                forms[c] = translate(v, c)
            else:
                typed[c] = sign * v if isinstance(v, (int, float)) else (v.date().isoformat() if hasattr(v, 'date') else v)
        if forms and typed:
            raise ValueError('%s mixes typed values and formulas; give it explicitly' % key)
        if forms:
            templates = {re.sub(r'\{', '{', f) for f in forms.values()}
            if len(templates) != 1:
                raise ValueError('%s: formulas differ across columns: %s' % (key, templates))
            row['formula'] = templates.pop()
            row['columns'] = list(forms)
        else:
            row['values'] = typed
    row.update(extra)
    return row


blocks = [
    {'title': 'Segment gross margins and the company\'s gross profit rate, from the annual reports', 'rows': [
        lift('seg_gm0'), lift('seg_gm1'), lift('seg_gm2'), lift('co_gm'),
        lift('seg_gpx', note='Segment sales at segment gross margins (S4) against gross profit less membership income'),
        lift('seg_gpx_max', note='The segment margins are reported to a tenth of a point')]},
    {'title': 'Net sales by merchandise category', 'rows': [lift('prod%d' % i) for i in range(8)] + [
        lift('grocery', note='The two grocery lines over the three segments')]},
    {'title': 'Fee revenue, fiscal 2026', 'rows': [lift('fee_ad'), lift('fee_mem'), lift('fee', bold=True, total_border=['S', 'S'])]},
    {'title': 'Change in each line\'s ratio to net sales, fiscal 2026 against 2025 (a rise is positive; a cost that rises lowers the margin)',
     'rows': [lift('chg_gm'), lift('chg_mem'), lift('chg_opex'), lift('chg_da'), lift('chg_sbc'), lift('chg_adv'), lift('chg_claims'),
              lift('chg_sum'),
              {'key': 'chg_om', 'label': 'Effect on operating margin: gross profit and membership income less expenses', 'unit': '%',
               'formula': '={chg_gm}+{chg_mem}-{chg_opex}', 'columns': ['S'], 'format': '0.00%_);(0.00%);"-"_)',
               'note': 'The convention of M4 (round 10): costs that rise take margin away'}]},
    {'title': 'Share repurchases', 'header': ['Fiscal year', {'Q': 'FY2024', 'R': 'FY2025', 'S': 'FY2026', 'T': 'Nine months'}], 'rows': [
        lift('buy_sh', sign=1),
        lift('buy_cash', label='Cash paid', note='An outflow, so negative; fiscal years are the repurchases line above',
             formula=('={rep}', ['Q', 'R', 'S'])),
        lift('buy_px_rep'),
        lift('buy_px', label='Average price paid, cash over shares', formula=('=-{buy_cash}/{buy_sh}', ['Q', 'R', 'S', 'T']),
             note='Cash paid is negative, so the sign changes on the ratio')]},
    {'title': 'Store base, comparable sales and capital spending, from the annual reports', 'rows': [
        lift('us_comp'), lift('us_ecom'), lift('sams_comp'), lift('us_units'), lift('us_sqft'), lift('sams_units'), lift('sams_sqft'),
        lift('intl_units'), lift('us_psf', unit='$sqft'), lift('us_capex', sign=1)]},
    {'title': 'Share price at fiscal year end', 'rows': [lift('px_fye', source='M2'), lift('pe_fye')]},
    {'title': 'Condensed statements: the lines Historicals does not carry above', 'rows': [
        lift('st_int'), lift('st_intinc'), lift('st_rou'), lift('st_ap', sign=-1, note='A liability, so negative (round 10, M4)'),
        lift('st_cfi'), lift('st_cff'),
        {'key': 'st_gap', 'label': 'Revenue less costs less operating income', 'unit': '$m',
         'formula': '={rev}+{cost}+{sga}-{opinc}', 'columns': ['Q', 'R', 'S'], 'note': 'Must be nil'},
        {'key': 'st_gap_sum', 'label': 'Sum of those differences, three years', 'unit': '$m',
         'formula': '=SUMIF(Q[st_gap]:S[st_gap],">0")-SUMIF(Q[st_gap]:S[st_gap],"<0")', 'columns': ['S']}]},
]
# The buy_cash nine-month figure is typed (the third-quarter release), the fiscal years link the repurchases line.
blocks[4]['rows'][1]['values_extra'] = {'T': -7800}

extras = {
    'subject_short': 'Walmart',
    'peer_names': {'COST': 'Costco', 'KR': 'Kroger', 'TGT': 'Target', 'DG': 'Dollar General', 'AMZN': 'Amazon'},
    'component_names': {'walmart_us': 'Walmart U.S.', 'walmart_international': 'Walmart International',
                        'sams_club_us': 'Sam\'s Club U.S.', 'membership_other_income': 'Membership and other income'},
    'component_history': {'walmart_us': 'seg_gm0', 'walmart_international': 'seg_gm1', 'sams_club_us': 'seg_gm2'},
    'component_base_tests': {'0': 'seg_rev0', '1': 'seg_rev1', '2': 'seg_rev2', '3': 'mem_inc'},
    'outside_segments_note': 'Membership and other income, outside the segment note',
    'history_blocks': blocks,
    'history_tests': [
        {'label': 'Condensed statements: revenue less costs equals operating income', 'unit': '$m', 'a': 'st_gap_sum',
         'b_input': 'none', 'tol': 'tol_m'},
        {'label': 'Segment gross margins reproduce gross profit, to their rounding', 'unit': '%', 'a': 'seg_gpx_max',
         'b_input': 'none', 'tol': 'tol_hist', 'note': 'Margins are reported to a tenth of a point'}],
    'key_aliases': {'H.st_cos': 'cost', 'H.st_sga': 'sga', 'H.st_tax': 'tax', 'H.st_pl': 'ni_all'},
    'latest_balances': {
        'as_of': '2026-10-31', 'source': 'S6',
        'lines': [{'key': 'o_cash', 'label': 'Cash and cash equivalents', 'value': 13432},
                  {'key': 'o_stb', 'label': 'Short-term borrowings', 'value': -12277},
                  {'key': 'o_ltd1', 'label': 'Long-term debt due within one year', 'value': -3221},
                  {'key': 'o_ltd', 'label': 'Long-term debt', 'value': -41962},
                  {'key': 'o_fl1', 'label': 'Finance lease obligations due within one year', 'value': -893},
                  {'key': 'o_fl', 'label': 'Long-term finance lease obligations', 'value': -5939},
                  {'key': 'o_nci', 'label': 'Noncontrolling interests', 'value': -6245},
                  {'key': 'o_rnci', 'label': 'Redeemable noncontrolling interests', 'value': -293}],
        'diluted_shares': 7952, 'shares_label': 'Diluted weighted-average shares, third quarter'},
    'sources': [
        {'id': 'S4', 'title': 'Walmart annual report (10-K) for fiscal 2026', 'publisher': 'SEC, EDGAR',
         'url': 'https://www.sec.gov/Archives/edgar/data/104169/000010416926000055/wmt-20260131.htm', 'document_date': '2026-03-13',
         'retrieved': '2026-11-27', 'used_for': 'Segment gross margins, merchandise categories, cost changes, fee lines, repurchases'},
        {'id': 'S6', 'title': 'Walmart third-quarter fiscal 2027 earnings release', 'publisher': 'SEC, EDGAR',
         'url': 'https://www.sec.gov/Archives/edgar/data/104169/000010416926000168/earningsreleasefy27q3.htm',
         'document_date': '2026-11-19', 'retrieved': '2026-11-27', 'used_for': 'October balances, nine-month repurchases'},
        {'id': 'F1', 'title': 'Walmart annual reports, fiscal 2012 to 2026: segments, MD&A and the store base', 'publisher': 'SEC, EDGAR',
         'url': 'IntrinsicValue-runs/2026-11-28-initiating-coverage-prototype/round8/data/filings_pack.json',
         'document_date': '2026-03-13', 'retrieved': '2026-11-28', 'used_for': 'Comparable sales, stores, square feet, U.S. capex'},
        {'id': 'M2', 'title': 'Walmart closing prices on the last trading day of each January, split adjusted', 'publisher': 'Yahoo Finance',
         'url': 'IntrinsicValue-runs/2026-11-28-initiating-coverage-prototype/round7/market/', 'document_date': '2026-11-25',
         'retrieved': '2026-11-28', 'used_for': 'Share price at fiscal year end on Historicals'},
        {'id': 'HC', 'title': 'The engine\'s own functions run on the saved run, for the cases the report numbers', 'publisher': 'IntrinsicValue',
         'url': 'IntrinsicValue-runs/2026-11-28-initiating-coverage-prototype/round3/cases/results.json', 'document_date': '2026-11-28',
         'retrieved': '2026-11-28', 'used_for': 'Engine values of cases 6, 8 to 15 and the base-year-margin grid, compared on Checks'},
        {'id': 'R1', 'title': 'Walmart research report, version 3.8', 'publisher': 'IntrinsicValue',
         'url': 'IntrinsicValue-runs/2026-11-28-initiating-coverage-prototype/WMT/report-v3.8.md', 'document_date': '2026-11-29',
         'retrieved': '2026-11-29', 'used_for': 'The Advantage sheet and the illustrative fee inputs'},
    ],
}
YC = list('GHIJKLMNOP')
P = '{P}'
extras['margin_bridge'] = {'title': 'Base case in the last forecast year against the base-year margins', 'lines': [
    {'key': 'br_us', 'label': 'Walmart U.S. gross margin change', 'formula': '={P}[sr1_0]*({P}[sm1_0]-F[sm1_0])',
     'note': 'Where advertising income is recorded'},
    {'key': 'br_oth', 'label': 'International and Sam\'s Club gross margin change',
     'formula': '={P}[sr1_1]*({P}[sm1_1]-F[sm1_1])+{P}[sr1_2]*({P}[sm1_2]-F[sm1_2])'},
    {'key': 'br_mem', 'label': 'Membership and other income growing faster',
     'formula': '=({P}[sr1_3]-F[sr1_3]*{P}[st1]/F[st1])*({P}[sm1_3]-F[base_gm])',
     'note': 'Its growth above the company\'s, at its margin less the company\'s'},
    {'key': 'br_mix', 'label': 'Mix: each line\'s margin against the company\'s',
     'formula': '={P}[sr1_0]*(F[sm1_0]-F[base_gm])+{P}[sr1_1]*(F[sm1_1]-F[base_gm])+{P}[sr1_2]*(F[sm1_2]-F[base_gm])'
                '+F[sr1_3]*{P}[st1]/F[st1]*({P}[sm1_3]-F[base_gm])',
     'note': 'Retail segments in year ten, and membership income grown with the company, at their margin less the company\'s'},
    {'key': 'br_gross', 'label': 'Gross profit above the base-year gross margin', 'formula': '=SUM(E[br_us]:E[br_mix])', 'bold': True,
     'total': True},
    {'key': 'br_opex', 'label': 'Operating expenses above the base-year share', 'formula': '={P}[st1]*(F[base_ox]-{P}[bx1])'},
    {'key': 'br_net', 'label': 'Operating profit above the base-year margin', 'formula': '=SUM(E[br_gross]:E[br_opex])', 'bold': True,
     'total': True},
    {'key': 'br_gross_d', 'label': 'The same gross profit rise, computed directly', 'formula': '={P}[st1]*({P}[bg1]-F[base_gm])',
     'note': 'Year-ten revenue times the rise in gross margin; Checks compares it with the sum above'}]}
extras['rate_variants'] = [{'key': 'median', 'label': 'Median rates of the last ten years', 'history_key': 'med', 'source': 'S7',
                            'note': 'Median Treasury rate and premium of the 120 months on Historicals'}]
R1 = 'R1'
extras['input_blocks'] = [
    {'title': 'Fee revenue paths behind the cases the report cites (report v3.8, section 8)', 'rows': [
        {'key': 'fp_t', 'label': 'Forecast year', 'unit': 'count', 'source': 'MC', 'values': {c: i + 1 for i, c in enumerate(YC)}},
        {'key': 'fp_n', 'label': 'Years in the forecast', 'unit': 'count', 'source': 'MC', 'values': {'E': 10}},
        {'key': 'fp_a0', 'label': 'Advertising revenue, base year', 'cells': {'F': '=Historicals!$S$[H:fee_ad]'}},
        {'key': 'fp_m0', 'label': 'Membership fees, base year', 'cells': {'F': '=Historicals!$S$[H:fee_mem]'}},
        {'key': 'fp_fee0', 'label': 'Fee revenue, base year', 'cells': {'F': '=SUM(F[fp_a0]:F[fp_m0])'}, 'bold': True},
        {'key': 'fp_kb', 'label': 'Share of the base case\'s added gross profit kept as operating profit', 'unit': '%',
         'cells': {'E': '=E[br_net]/E[br_gross]'}, 'note': 'From the margin bridge above'},
        {'key': 'fp_gb', 'label': 'Fee growth a year the base case implies', 'unit': '%',
         'cells': {'E': '=((F[fp_fee0]*P[st1]/F[st1]+E[br_gross])/F[fp_fee0])^(1/E[fp_n])-1'},
         'note': 'The growth that puts the base case\'s added gross profit in the two fee lines'},
        {'key': 'fp_xb', 'label': 'Base case: fee revenue above the amount that grows with revenue',
         'formula': '=$F$[fp_fee0]*(1+$E$[fp_gb])^{fp_t}-$F$[fp_fee0]*{st1}/$F$[st1]'},
        {'key': 'fp_k_half', 'label': 'Share kept: about half, the report\'s judgment', 'unit': '%', 'source': R1, 'values': {'E': 0.5}},
        {'key': 'fp_k_us', 'label': 'Share kept: Walmart U.S., FY2024 to FY2026', 'unit': '%', 'source': R1, 'values': {'E': 0.25}},
        {'key': 'fp_k_rep', 'label': 'Share kept: the company as reported, FY2024 to FY2026', 'unit': '%', 'source': R1,
         'values': {'E': 0.03}},
        {'key': 'fp_mb_half', 'label': 'EBIT margin: base fee growth, half kept', 'unit': '%',
         'formula': '={m1}+($E$[fp_k_half]-$E$[fp_kb])*{fp_xb}/{st1}'},
        {'key': 'fp_mb_us', 'label': 'EBIT margin: base fee growth, Walmart U.S.\'s share kept', 'unit': '%',
         'formula': '={m1}+($E$[fp_k_us]-$E$[fp_kb])*{fp_xb}/{st1}'},
        {'key': 'fp_mb_rep', 'label': 'EBIT margin: base fee growth, the reported share kept', 'unit': '%',
         'formula': '={m1}+($E$[fp_k_rep]-$E$[fp_kb])*{fp_xb}/{st1}'},
        {'key': 'fp_ga', 'label': 'Advertising growth a year today', 'unit': '%', 'source': R1, 'values': {'E': 0.25}},
        {'key': 'fp_gm', 'label': 'Membership fee growth a year today', 'unit': '%', 'source': R1, 'values': {'E': 0.17}},
        {'key': 'fp_ah', 'label': 'Advertising revenue, today\'s growth held ten years', 'cells': {'F': '=F[fp_a0]'},
         'formula': '={<fp_ah}*(1+$E$[fp_ga])', 'columns': YC},
        {'key': 'fp_mh', 'label': 'Membership fees, today\'s growth held ten years', 'cells': {'F': '=F[fp_m0]'},
         'formula': '={<fp_mh}*(1+$E$[fp_gm])', 'columns': YC},
        {'key': 'fp_xh', 'label': 'Fee revenue above the amount that grows with revenue, held',
         'formula': '={fp_ah}+{fp_mh}-$F$[fp_fee0]*{st1}/$F$[st1]'},
        {'key': 'fp_mgh', 'label': 'EBIT margin: today\'s growth held, half kept', 'unit': '%',
         'formula': '={m1}+($E$[fp_k_half]*{fp_xh}-$E$[fp_kb]*{fp_xb})/{st1}'},
        {'key': 'fp_cx', 'label': 'Ceiling on advertising, times its base-year share of revenue', 'unit': 'x', 'source': R1,
         'values': {'E': 2}},
        {'key': 'fp_af', 'label': 'Advertising revenue, growing to the ceiling then with revenue', 'cells': {'F': '=F[fp_a0]'},
         'formula': '=IF({<fp_af}<$E$[fp_cx]*$F$[fp_a0]/$F$[st1]*{<st1},MIN({<fp_af}*(1+$E$[fp_ga]),$E$[fp_cx]*$F$[fp_a0]/$F$[st1]*{st1}),'
                    '{<fp_af}*{st1}/{<st1})', 'columns': YC},
        {'key': 'fp_gmf', 'label': 'Membership fee growth, fading in equal steps to revenue growth in year ten', 'unit': '%',
         'formula': '=$E$[fp_gm]+($P$[st1]/$O$[st1]-1-$E$[fp_gm])*({fp_t}-1)/($E$[fp_n]-1)', 'columns': YC},
        {'key': 'fp_mf', 'label': 'Membership fees on that fade', 'cells': {'F': '=F[fp_m0]'},
         'formula': '={<fp_mf}*(1+{fp_gmf})', 'columns': YC},
        {'key': 'fp_xf', 'label': 'Fee revenue above the amount that grows with revenue, fade',
         'formula': '={fp_af}+{fp_mf}-$F$[fp_fee0]*{st1}/$F$[st1]'},
        {'key': 'fp_mgf', 'label': 'EBIT margin: fade to the ceiling, half kept', 'unit': '%',
         'formula': '={m1}+($E$[fp_k_half]*{fp_xf}-$E$[fp_kb]*{fp_xb})/{st1}'},
        {'key': 'mp_base', 'label': 'EBIT margin held at the base-year level', 'unit': '%', 'formula': '=$F$[base_opm]'},
    ]},
    {'title': 'Illustrative fee inputs for the Sensitivity sheet (report v3.8)', 'rows': [
        {'key': 'fg0', 'label': 'Fee revenue growth a year, low', 'unit': '%', 'source': R1, 'values': {'E': 0.10},
         'note': 'Illustrative inputs; the forecast does not use them'},
        {'key': 'fg1', 'label': 'Fee revenue growth a year, middle', 'unit': '%', 'source': R1, 'values': {'E': 0.15}},
        {'key': 'fg2', 'label': 'Fee revenue growth a year, high', 'unit': '%', 'source': R1, 'values': {'E': 0.20}},
        {'key': 'fk0', 'label': 'Share of added fee revenue kept, low', 'unit': '%', 'source': R1, 'values': {'E': 0.25}},
        {'key': 'fk1', 'label': 'Share of added fee revenue kept, high', 'unit': '%', 'source': R1, 'values': {'E': 0.5}}]},
]
extras['paths'] = [
    {'family': 'margin', 'key': 'base_year', 'label': 'EBIT margin held at the base-year level', 'row': 'mp_base'},
    {'family': 'margin', 'key': 'fee_kept_half', 'label': 'Base fee growth, half kept', 'row': 'fp_mb_half'},
    {'family': 'margin', 'key': 'fee_kept_us', 'label': 'Base fee growth, Walmart U.S.\'s share kept', 'row': 'fp_mb_us'},
    {'family': 'margin', 'key': 'fee_kept_rep', 'label': 'Base fee growth, the reported share kept', 'row': 'fp_mb_rep'},
    {'family': 'margin', 'key': 'fee_hold_half', 'label': 'Today\'s fee growth held ten years, half kept', 'row': 'fp_mgh'},
    {'family': 'margin', 'key': 'fee_fade_half', 'label': 'Fee growth fading to the ceiling, half kept', 'row': 'fp_mgf'}]
FIX = dict(roic_rule='Fixed return')
old_vals = {r['key'] if isinstance(r, dict) else None: None for r in []}
ws = wf['Inputs']
gg = [[ws.cell(OLD['I']['gg%d' % p], c).value for c in range(5, 9)] for p in range(4)]
cases = []


def case(key, label, engine=None, **f):
    item = dict(key=key, label=label, source='HC', group='extra', **f)
    if engine is not None:
        item['engine'] = engine
    cases.append(item)


N = {n: ws['N%d' % OLD['I']['case%d' % n]].value for n in range(1, 26)}
case('median_rates', 'Median rates of the last ten years', N[6], variant='median')
for n, (sc, var, roic) in {8: ('base', 'median', 0.15), 9: ('base', 'median', 0.25), 10: ('base', 'rate_history_highest', 0.15),
                           11: ('base', 'rate_history_highest', 0.25), 12: ('bull', 'median', 0.15), 13: ('bull', 'median', 0.25),
                           14: ('bull', 'rate_history_highest', 0.15), 15: ('bull', 'rate_history_highest', 0.25)}.items():
    key = '%s%s_%d' % ('opt_' if sc == 'bull' else '', 'median' if var == 'median' else 'aug21', round(roic * 100))
    label = '%s%d%% in perpetuity, %s rates' % ('Optimistic, ' if sc == 'bull' else '', round(roic * 100),
                                          'median' if var == 'median' else 'August 2021')
    case(key, label, N[n], scenario=sc, variant=var, roic=roic, **FIX)
methods = [('std', 'Standard method, today\'s rates', {}), ('f15', '15% in perpetuity, today\'s rates', dict(roic=0.15, **FIX)),
           ('f15m', '15% in perpetuity, median rates', dict(variant='median', roic=0.15, **FIX)),
           ('f15a', '15% in perpetuity, August 2021 rates', dict(variant='rate_history_highest', roic=0.15, **FIX))]
for p in range(4):
    for j, (mk, ml, f) in enumerate(methods):
        case('gg_%s_%d' % (mk, p), 'Base-year margin, %d point%s more growth: %s' % (p, '' if p == 1 else 's', ml[0].lower() + ml[1:]), gg[p][j],
             margin='base_year', growth_add=p / 100.0, **f)
for key, label, path, f in (('fee_kept_half', 'Fees: base growth, half kept', 'fee_kept_half', {}),
                            ('fee_kept_us', 'Fees: base growth, Walmart U.S.\'s share kept (25%)', 'fee_kept_us', {}),
                            ('fee_kept_rep', 'Fees: base growth, the reported share kept (3%)', 'fee_kept_rep', {}),
                            ('fee_hold_half', 'Fees: today\'s growth held ten years, half kept', 'fee_hold_half', {}),
                            ('fee_hold_half_aug15', 'Fees: today\'s growth held, half kept, 15% in perpetuity, August 2021 rates',
                             'fee_hold_half', dict(variant='rate_history_highest', roic=0.15, **FIX)),
                            ('fee_fade_half', 'Fees: growth fading to the ceiling, half kept', 'fee_fade_half', {})):
    case(key, label, None, margin=path, note='Report v3.8, section 8: fee path in place of the base case\'s', **f)
extras['cases'] = cases
extras['input_blocks_late'] = [
    {'title': 'Value per share at the base-year margin, growth added: the engine values of the cases above',
     'header': ['Extra revenue growth a year', {'E': 'Standard method, today\'s rates', 'F': '15% in perpetuity, today\'s rates',
                                                'G': '15% in perpetuity, median rates', 'H': '15% in perpetuity, August 2021 rates'}],
     'rows': [{'key': 'gg%d' % p, 'label': '%d point%s' % (p, '' if p == 1 else 's'), 'unit': '$',
               'cells': {c: '=$Q$[ca_gg_%s_%d]' % (mk, p) for c, (mk, _, _) in zip('EFGH', methods)},
               'note': 'Each is a full recalculation on Cases, tested there against this value' if p == 0 else None}
              for p in range(4)]}]
extras['margin_proofs'] = ['scenario_base', 'aug21_15']
extras['grid_cases'] = {'terminal_return_15_percent|rate_history_highest': 'aug21_15',
                        'terminal_return_25_percent|rate_history_highest': 'aug21_25'}
extras['value_grid'] = {'levels': [0.04, 0.05, 0.06, 0.07, 0.08, 0.09], 'cases': ['scenario_base', 'median_15', 'aug21_15'],
                        'source': 'R1'}
extras['fee_illustration'] = {'title': 'Fee income: how much of the added fee revenue would have to be kept',
                              'fee_label': 'Advertising and membership fees, base year',
                              'imports': {'f_m0_c': ['Operating margin, base year', '%', 'base_opm', 'F'],
                                          'f_fee_c': ['Advertising and membership fees, base year', '$m', 'fp_fee0', 'F'],
                                          'f_k0_c': ['Share of added fee revenue kept, low', '%', 'fk0', 'E'],
                                          'f_k1_c': ['Share of added fee revenue kept, high', '%', 'fk1', 'E'],
                                          'f_g0_c': ['Fee revenue growth a year, low', '%', 'fg0', 'E'],
                                          'f_g1_c': ['Fee revenue growth a year, middle', '%', 'fg1', 'E'],
                                          'f_g2_c': ['Fee revenue growth a year, high', '%', 'fg2', 'E']}}
order = ['scenario_base', 'scenario_bear', 'scenario_bull', 'terminal_return_15_percent', 'terminal_return_25_percent', 'median_rates',
         'rate_history_highest', 'median_15', 'median_25', 'aug21_15', 'aug21_25', 'opt_median_15', 'opt_median_25', 'opt_aug21_15',
         'opt_aug21_25', 'required_return_minus_1_point', 'required_return_plus_1_point', 'treasury_rate_minus_200_bp',
         'treasury_rate_minus_100_bp', 'treasury_rate_plus_100_bp', 'treasury_rate_plus_200_bp', 'proof_same_scenario_base',
         'proof_ramp_scenario_base', 'proof_same_aug21_15', 'proof_ramp_aug21_15']
names = ['Base case', 'Pessimistic case', 'Optimistic case', 'New investment earns 15% in perpetuity', 'New investment earns 25% in perpetuity',
         'Median rates of the last ten years', 'Rates of August 2021', '15% in perpetuity, median rates', '25% in perpetuity, median rates',
         '15% in perpetuity, August 2021 rates', '25% in perpetuity, August 2021 rates', 'Optimistic, 15% in perpetuity, median rates',
         'Optimistic, 25% in perpetuity, median rates', 'Optimistic, 15% in perpetuity, August 2021 rates',
         'Optimistic, 25% in perpetuity, August 2021 rates', 'Every discount rate 1 point lower', 'Every discount rate 1 point higher',
         'Treasury rate 2 points lower', 'Treasury rate 1 point lower', 'Treasury rate 1 point higher', 'Treasury rate 2 points higher',
         'Base case at the margin the price requires', 'Base case, margin rising in equal steps',
         '15% in perpetuity, Aug 2021 rates, same points', '15% in perpetuity, Aug 2021 rates, equal steps']
extras['ck_order'] = order            # the report's case numbers 1 to 25; the builder appends every other case
extras['case_names'] = dict(zip(order, names))
extras['old_case_values'] = {key: N[n + 1] for n, key in enumerate(order)}
adv = [
    ['Scale and density', 'Yes. Lower shelf prices, and an operating margin above Kroger\'s over five years.',
     'Yes. A rival needs the same volume and store density, and large food stores are being added at under 3% a year.',
     'Present against supermarkets. Absent against Costco and Amazon.',
     'Costco earns twice the return on capital. Amazon\'s sales are as large as Walmart\'s.'],
    ['Cornered resource: stores as a delivery network', 'Hard to find in the accounts. U.S. online sales are close to breakeven before advertising.',
     'Yes. Kroger wrote off the automated warehouses it built to do the same job without stores.', 'Partial.',
     'Each added dollar of capital has come with about $2.60 of sales over three years.'],
    ['Network economies: the marketplace', 'Too early to show.', 'Too early to show.', 'Open.', 'The number of sellers tripled in a year.'],
    ['Switching costs', 'Early signs. Walmart+ members spend four times what other customers do, on the company\'s figures.',
     'None in the core. A grocery shopper can go elsewhere next week at no cost.', 'Absent in the core. Open for membership.',
     'The new $120 membership covers Walmart+ and the upper tier of Sam\'s Club.'],
    ['Branding', 'None. The name promises a lower price and earns no premium.', 'Does not arise.', 'Absent.',
     'No price premium in any exhibit.'],
    ['Counter-positioning', 'None for Walmart.',
     'Costco has it against Walmart. A supercenter could copy the warehouse format only by giving up more than half its gross margin.',
     'Absent. It is a rival\'s advantage.', 'A Sam\'s Club sells $155m a year and a Costco warehouse $292m.'],
    ['Process power', 'Unproven. Running costs take a larger share of sales than in fiscal 2012.', 'Unproven.', 'Open.',
     'Management says its automated centers handle a unit for 20% less than manual ones.'],
    ['Fee income: can a rival copy it?', 'Yes. $10.8B of advertising and membership fees in FY2026, 1.5% of revenue.',
     'Yes against supermarkets: advertisers pay for reach, and Walmart has about 20% of U.S. grocery, 2.4 times Kroger\'s on one panel. '
     'None against Amazon, whose advertising revenue is ten times Walmart\'s.',
     'Present against supermarkets. Absent against Amazon.',
     'The two fee lines are on Historicals; the share of grocery and Amazon\'s advertising are in the report.'],
    ['Fee income: will Walmart keep it?', 'Partly so far: 3% to 57% of the FY2024 to FY2026 gain, about half of the tariff refunds (section 7).',
     'A matter of conduct. Kroger and Albertsons price by rule against Walmart, and Kroger reinvests its own fee profit in price.',
     'Open. Our judgment is about half; this is the advantage the price requires.',
     'The cases at other shares kept and the fee paths are on Cases: half kept $35, a quarter $32, 3% $29.']]
extras['advantage'] = {'rows': adv, 'source': 'R1',
                       'footnote': 'The first seven rows are the tests in Hamilton Helmer\'s 7 Powers; fee income is split into two '
                                   'questions, as report v3.8 asks them. An advantage is credited only with both a benefit and a barrier.'}
json.dump(extras, open(out_path, 'w'), indent=1)
print('rows', sum(len(b['rows']) for b in blocks))
