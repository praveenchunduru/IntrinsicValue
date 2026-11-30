"""Write Walmart's company extras for the workbook builder (workbook-proof/inputs/WMT-extras.json).

The filings-pack rows, the October balances, the margin bridge, the Advantage grid and the cases the report
cites come from the hand-built prototype workbook (S/xl/Walmart-model.xlsx, the one round 10 reviewed) and
from report v3.8. Typed values are lifted cell by cell; formulas are translated to the builder's key syntax
({key} is the same column of that row, X[key] a fixed column). Sign conventions follow round 10's M4:
liabilities and cash paid are negative.

usage: python3 wmt_extras.py OLD_WORKBOOK OLD_KEYS OUT_JSON [RUN_DIR]

RUN_DIR (report v4.3) is the run the workbook is built from. Its engine-cases.json (round14/build/engine_cases.py) replaces
the engine values the hand-built workbook typed for run ef6ca14, and its valuation.json gives the numbered cases' values,
so the extras follow the rebased base case (run 2026-11-29-WMT-base-rebased) without a figure typed from the old one.
"""
import json
import os
import re
import sys
from openpyxl import load_workbook

old_path, keys_path, out_path = sys.argv[1:4]
RUN = sys.argv[4] if len(sys.argv) > 4 else None
RUN_ENGINE = json.load(open(os.path.join(RUN, 'engine-cases.json'))) if RUN else {}
RUN_VAL = json.load(open(os.path.join(RUN, 'valuation.json'))) if RUN else None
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
    {'title': 'Change in each line\'s ratio to net sales, fiscal 2024 to 2026: the two years the FY2025 and FY2026 reports give, summed '
              '(a rise is positive; a cost that rises lowers the margin)',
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
        {'id': 'R1', 'title': 'Walmart research report, version 4.1', 'publisher': 'IntrinsicValue',
         'url': 'IntrinsicValue-runs/2026-11-28-initiating-coverage-prototype/WMT/report-v4.1.md', 'document_date': '2026-11-29',
         'retrieved': '2026-11-29', 'used_for': 'The Advantage sheet, the illustrative fee inputs, the fee grid and the advertising ceilings'},
        {'id': 'C3', 'title': 'Walmart third-quarter fiscal 2027 earnings call', 'publisher': 'Walmart',
         'url': 'https://stock.walmart.com', 'document_date': '2026-11-19', 'retrieved': '2026-11-28',
         'used_for': 'The CFO: the top of FY2027 guidance implies reported operating profit growth of about 10%'},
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
# ---- round 11 (report v4.0): every reading of what Walmart kept, on one basis, and the range that counts every cost
PCT2 = '0.00%_);(0.00%);"-"_)'
READ = []


def reading(rid, label, gained, reached, counts, note, src=None, longrun=False):
    """Three rows a reading: gained and reached (share of net sales, or of revenue for the long windows) and the share kept."""
    def cell(v):
        return {'cells': {'E': v}} if isinstance(v, str) else {'values': {'E': v}, 'source': src}
    READ.append(dict(key='kr_%s_g' % rid, label=label + ': gross margin plus membership and other income gained', unit='%',
                     format=PCT2, note=note, **cell(gained)))
    READ.append(dict(key='kr_%s_r' % rid, label=label + ': operating margin gained', unit='%', format=PCT2, **cell(reached)))
    if not longrun:
        READ.append(dict(key='kr_%s_k' % rid, label=label + ': share kept', unit='%', cells={'E': '=E[kr_%s_r]/E[kr_%s_g]' % (rid, rid)},
                         note='Counts every cost' if counts else 'Leaves out costs our method counts'))


# Cross-sheet references must be pure links (model-style: links tie to the cells they read), so the Historicals figures come first.
for key, hk, c, label in (('kr_h_gm', 'chg_gm', 'S', 'Gross profit rate, change FY2024 to FY2026'),
                          ('kr_h_mem', 'chg_mem', 'S', 'Membership and other income, change FY2024 to FY2026'),
                          ('kr_h_om', 'chg_om', 'S', 'Operating margin, change FY2024 to FY2026'),
                          ('kr_h_sbc', 'chg_sbc', 'S', 'Share-based pay, change FY2024 to FY2026'),
                          ('kr_h_cl', 'chg_claims', 'S', 'U.S. liability claims, change FY2024 to FY2026'),
                          ('kr_h_gm26', 'gm', 'S', 'Gross margin on revenue, FY2026'), ('kr_h_gm22', 'gm', 'O', 'Gross margin on revenue, FY2022'),
                          ('kr_h_gm12', 'gm', 'E', 'Gross margin on revenue, FY2012'), ('kr_h_om26', 'opm', 'S', 'Operating margin, FY2026'),
                          ('kr_h_om22', 'opm', 'O', 'Operating margin, FY2022'), ('kr_h_om12', 'opm', 'E', 'Operating margin, FY2012')):
    READ.append(dict(key=key, label=label, unit='%', format=PCT2, cells={'E': '=Historicals!$%s$[H:%s]' % (c, hk)}))
READ.append(dict(key='kr_pp_amt', label='PhonePe share-based pay charge, FY2026, one-time', unit='$m', source='S4', values={'E': 722},
                 note='Inside share-based pay in the bridge above (10-K, operating expenses)'))
READ.append(dict(key='kr_ns26', label='Net sales, FY2026', unit='$m', source='S4', values={'E': 706413}))
reading('rep', 'Company as reported, FY2024 to FY2026', '=E[kr_h_gm]+E[kr_h_mem]', '=E[kr_h_om]', True,
        'On net sales; the bridge on Historicals')
reading('pp', 'Company before the one-time PhonePe charge, FY2024 to FY2026', '=E[kr_rep_g]', '=E[kr_rep_r]+E[kr_pp_amt]/E[kr_ns26]', True,
        'The charge is one-time; every recurring cost is counted')
reading('sbc', 'Company before share-based pay and liability claims, FY2024 to FY2026', '=E[kr_rep_g]',
        '=E[kr_rep_r]+E[kr_h_sbc]+E[kr_h_cl]', False, 'Leaves out two costs our method counts, share-based pay among them')
reading('us2', 'Walmart U.S., FY2024 to FY2026', 0.007840, 0.001947, True,
        'Segment gross profit rate +47 and +22 bp (MD&A); membership and other income 0.45% to 0.54% of net sales; '
        'segment operating margin 5.01% to 5.21%', src='F1')
reading('usq', 'Walmart U.S., quarter to October 2026', 0.00709, 0.00252, True,
        'Gross profit rate +49.9 bp and membership and other income +21.0 bp of net sales; operating margin +25.2 bp', src='S6')
READ.append(dict(key='kr_tar_amt', label='Tariff refunds received, quarter to July 2026', unit='$m', source='S5', values={'E': 2900}))
READ.append(dict(key='kr_tar_ns', label='Net sales, six months to July 2026', unit='$m', source='S5', values={'E': 361784}))
reading('tar', 'Tariff refunds attributed, six months to July 2026', '=E[kr_tar_amt]/E[kr_tar_ns]', 0.0042, True,
        'An attribution, not the measure defined on page 2: the refunds against net sales, and the whole six-month change in '
        'the operating margin, 42 bp, given to them', src='S5')
# ---- round 12 (report v4.1): the first half of FY2027 on the measure defined on page 2, as reported and before the refunds
for key, label, value in (('kr_h1_ns0', 'Net sales, six months to July 2025', 339731),
                          ('kr_h1_cs1', 'Cost of sales, six months to July 2026', -271862),
                          ('kr_h1_cs0', 'Cost of sales, six months to July 2025', -257074),
                          ('kr_h1_mi1', 'Membership and other income, six months to July 2026', 3904),
                          ('kr_h1_mi0', 'Membership and other income, six months to July 2025', 3280),
                          ('kr_h1_oi1', 'Operating income, six months to July 2026', 16876),
                          ('kr_h1_oi0', 'Operating income, six months to July 2025', 14421)):
    READ.append(dict(key=key, label=label, unit='$m', source='S5', values={'E': value},
                     note='A cost, so negative' if '_cs' in key else None))
reading('h1', 'Company as reported, six months to July 2026 against a year earlier',
        '=(E[kr_tar_ns]+E[kr_h1_cs1])/E[kr_tar_ns]-(E[kr_h1_ns0]+E[kr_h1_cs0])/E[kr_h1_ns0]+E[kr_h1_mi1]/E[kr_tar_ns]-E[kr_h1_mi0]/E[kr_h1_ns0]',
        '=E[kr_h1_oi1]/E[kr_tar_ns]-E[kr_h1_oi0]/E[kr_h1_ns0]', True,
        'On net sales, the measure defined on page 2; the one-time tariff refunds are inside the gain')
reading('h1x', 'Company before the tariff refunds, six months to July 2026', '=E[kr_h1_g]-E[kr_tar_amt]/E[kr_tar_ns]',
        '=E[kr_h1_r]-E[kr_tar_amt]/E[kr_tar_ns]', True, 'The refunds taken out of both lines; no gain to keep', longrun=True)
reading('l22', 'Company as reported, FY2022 to FY2026 (on revenue)', '=E[kr_h_gm26]-E[kr_h_gm22]',
        '=E[kr_h_om26]-E[kr_h_om22]', True, 'Gross margin on total revenue includes membership and other income; no gain to keep',
        longrun=True)
reading('l12', 'Company as reported, FY2012 to FY2026 (on revenue)', '=E[kr_h_gm26]-E[kr_h_gm12]',
        '=E[kr_h_om26]-E[kr_h_om12]', True, 'No gain to keep', longrun=True)
ALLCOST = ['rep', 'pp', 'us2', 'usq', 'h1']          # round 12: the attributed tariff reading is not on the defined measure
RECUR = ['pp', 'us2', 'usq']                          # the readings with no one-time item inside them
READ.append(dict(key='kr_lo', label='Lowest share kept, readings that count every cost', unit='%',
                 cells={'E': '=MIN(%s)' % ','.join('E[kr_%s_k]' % r for r in ALLCOST)}, bold=True))
READ.append(dict(key='kr_hi', label='Highest share kept, readings that count every cost', unit='%',
                 cells={'E': '=MAX(%s)' % ','.join('E[kr_%s_k]' % r for r in ALLCOST)}, bold=True))
READ.append(dict(key='kr_lo_x', label='Lowest share kept before one-time items, readings that count every cost', unit='%',
                 cells={'E': '=MIN(%s)' % ','.join('E[kr_%s_k]' % r for r in RECUR)}, bold=True,
                 note='Without the PhonePe charge (FY2024 to FY2026) or the tariff refunds (first half of FY2027)'))
READ.append(dict(key='kr_hi_x', label='Highest share kept before one-time items, readings that count every cost', unit='%',
                 cells={'E': '=MAX(%s)' % ','.join('E[kr_%s_k]' % r for r in RECUR)}, bold=True))
extras['input_blocks'].insert(0, {'title': 'What Walmart kept of each gain: every reading, operating margin gained over gross margin plus '
                                           'membership and other income gained', 'rows': READ})
# The shares kept that the fee cases use come from the readings above (round 11): no figure typed twice.
for row in extras['input_blocks'][1]['rows']:
    if row['key'] == 'fp_k_us':
        row.update(label='Share kept: Walmart U.S., FY2024 to FY2026', cells={'E': '=E[kr_us2_k]'}, note='From the readings above')
        row.pop('values'), row.pop('source')
    elif row['key'] == 'fp_k_rep':
        row.update(label='Share kept: the company as reported, FY2024 to FY2026', cells={'E': '=E[kr_rep_k]'}, note='From the readings above')
        row.pop('values'), row.pop('source')
extras['input_blocks'][1]['rows'] += [
    {'key': 'fp_mb_pp', 'label': 'EBIT margin: base fee growth, kept as before the PhonePe charge', 'unit': '%',
     'formula': '={m1}+($E$[kr_pp_k]-$E$[fp_kb])*{fp_xb}/{st1}'},
    {'key': 'fp_mb_usq', 'label': 'EBIT margin: base fee growth, kept as Walmart U.S. in the quarter to October 2026', 'unit': '%',
     'formula': '={m1}+($E$[kr_usq_k]-$E$[fp_kb])*{fp_xb}/{st1}'},
    {'key': 'fp_mb_tar', 'label': 'EBIT margin: base fee growth, kept as with the tariff refunds', 'unit': '%',
     'formula': '={m1}+($E$[kr_tar_k]-$E$[fp_kb])*{fp_xb}/{st1}'},
    {'key': 'fp_mb_h1', 'label': 'EBIT margin: base fee growth, kept as in the first half of FY2027', 'unit': '%',
     'formula': '={m1}+($E$[kr_h1_k]-$E$[fp_kb])*{fp_xb}/{st1}'}]

# ---- round 11: the advertising ceiling at two, four and six times its FY2026 share of revenue, membership fees at the base case's growth
CEIL = []
CEIL.append({'key': 'fc_mb', 'label': 'Membership fees growing at the base case\'s fee growth', 'cells': {'F': '=F[fp_m0]'},
             'formula': '={<fc_mb}*(1+$E$[fp_gb])', 'columns': YC})
for m in (2, 4, 6):
    CEIL.append({'key': 'fc_cx%d' % m, 'label': 'Ceiling on advertising, times its FY2026 share of revenue', 'unit': 'x', 'source': R1,
                 'values': {'E': m}} if m != 2 else
                {'key': 'fc_cx2', 'label': 'Ceiling on advertising, times its FY2026 share of revenue', 'unit': 'x', 'cells': {'E': '=E[fp_cx]'},
                 'note': 'The CFO\'s best-in-class, as the report reads it'})
    CEIL.append({'key': 'fc_a%d' % m, 'label': 'Advertising revenue: 25%% a year until %d times its FY2026 share, then with revenue' % m,
                 'cells': {'F': '=F[fp_a0]'},
                 'formula': '=IF({<fc_a%d}<$E$[fc_cx%d]*$F$[fp_a0]/$F$[st1]*{<st1},MIN({<fc_a%d}*(1+$E$[fp_ga]),$E$[fc_cx%d]*$F$[fp_a0]/$F$[st1]*{st1}),'
                            '{<fc_a%d}*{st1}/{<st1})' % (m, m, m, m, m), 'columns': YC})
    CEIL.append({'key': 'fc_x%d' % m, 'label': 'Fee revenue above the amount that grows with revenue, ceiling %d times' % m,
                 'formula': '={fc_a%d}+{fc_mb}-$F$[fp_fee0]*{st1}/$F$[st1]' % m})
    CEIL.append({'key': 'fc_m%d' % m, 'label': 'EBIT margin: advertising ceiling %d times, half kept' % m, 'unit': '%',
                 'formula': '={m1}+($E$[fp_k_half]*{fc_x%d}-$E$[fp_kb]*{fp_xb})/{st1}' % m})
extras['input_blocks'].insert(2, {'title': 'The advertising ceiling: advertising at 25% a year until two, four or six times its FY2026 share of revenue',
                                  'rows': CEIL})

# ---- round 11: value by fee growth and share kept (both lines growing at one rate), the grid the debate needs
GRID = [{'key': 'fv_g%d' % i, 'label': 'Fee grid: growth a year of both fee lines, level %d' % (i + 1), 'unit': '%', 'source': R1,
         'values': {'E': g}} for i, g in enumerate((0.10, 0.15, 0.20, 0.25))]
GRID += [{'key': 'fv_k%d' % j, 'label': 'Fee grid: share of the added fee revenue kept, level %d' % (j + 1), 'unit': '%', 'source': R1,
          'values': {'E': k}} for j, k in enumerate((0.25, 0.50, 0.75))]
GRID.append({'key': 'fv_x_b', 'label': 'Fee grid: fee revenue above the amount that grows with revenue, the base case\'s growth',
             'formula': '={fp_xb}'})
for i in range(4):
    GRID.append({'key': 'fv_x%d' % i, 'label': 'Fee grid: fee revenue above the amount that grows with revenue, growth level %d' % (i + 1),
                 'formula': '=$F$[fp_fee0]*(1+$E$[fv_g%d])^{fp_t}-$F$[fp_fee0]*{st1}/$F$[st1]' % i})
for i in ['b', 0, 1, 2, 3]:
    for j in range(3):
        if i == 'b' and j == 1:
            continue          # the base growth at half kept is the fee case above (fp_mb_half)
        GRID.append({'key': 'fv_m%s_%d' % (i, j), 'label': 'EBIT margin: fee growth %s, share kept level %d' % (
            'as in the base case' if i == 'b' else 'level %d' % (i + 1), j + 1), 'unit': '%',
            'formula': '={m1}+($E$[fv_k%d]*{fv_x%s}-$E$[fp_kb]*{fp_xb})/{st1}' % (j, '_b' if i == 'b' else i)})
# round 12 (report v4.1): the advertising ceilings at the grid's highest share kept (75%), to size the ceiling at two shares
for m in (2, 4, 6):
    GRID.append({'key': 'fc_m%d_k75' % m, 'label': 'EBIT margin: advertising ceiling %d times, share kept level 3' % m, 'unit': '%',
                 'formula': '={m1}+($E$[fv_k2]*{fc_x%d}-$E$[fp_kb]*{fp_xb})/{st1}' % m})
extras['input_blocks'].insert(3, {'title': 'Value by fee growth and share kept: the margin paths of the grid\'s cases', 'rows': GRID})
# The Sensitivity sheet's fee illustration reads the grid's upper three growth rates and two shares kept (one input each).
for row in extras['input_blocks'][-1]['rows']:
    link = {'fg0': 'fv_g1', 'fg1': 'fv_g2', 'fg2': 'fv_g3', 'fk0': 'fv_k0', 'fk1': 'fv_k1'}.get(row['key'])
    if link:
        row.pop('values'), row.pop('source', None)
        row['cells'] = {'E': '=E[%s]' % link}
        row['note'] = 'From the fee grid above'
        row['label'] = row['label'].replace('low', 'first').replace('middle', 'second').replace('high', 'third') if row['key'].startswith('fg') else row['label']
extras['input_blocks'][-1]['title'] = 'Fee inputs for the Sensitivity sheet, linked to the fee grid'
# ---- round 12 (report v4.1): advertising and membership fees on each path, for the signposts. Our three scenarios read their gross
# gain as fee revenue growing at one rate (the base case's is fp_gb); the fee route is today's growth held (case fee_hold_half).
FEEPATH = []
for j, nm in ((0, 'pessimistic'), (2, 'optimistic')):
    FEEPATH.append({'key': 'fs_g%d' % j, 'label': 'Fee growth a year that would supply the %s case\'s added gross profit' % nm, 'unit': '%',
                    'cells': {'E': '=((F[fp_fee0]*P[st%d]/F[st%d]+P[st%d]*(P[bg%d]-F[base_gm]))/F[fp_fee0])^(1/E[fp_n])-1' % (j, j, j, j)},
                    'note': 'As the base case\'s rate above: its year-ten gross gain carried by the two fee lines'})
for j, nm, g in ((0, 'pessimistic', '$E$[fs_g0]'), (1, 'base', '$E$[fp_gb]'), (2, 'optimistic', '$E$[fs_g2]')):
    FEEPATH.append({'key': 'fs_f%d' % j, 'label': 'Advertising and membership fees, %s path, at that growth' % nm,
                    'formula': '=$F$[fp_fee0]*(1+%s)^{fp_t}' % g, 'columns': YC})
FEEPATH.append({'key': 'fs_fh', 'label': 'Advertising and membership fees on the fee route: today\'s growth held', 'formula': '={fp_ah}+{fp_mh}',
                'columns': YC, 'bold': True})
extras['input_blocks'].append({'title': 'Advertising and membership fees on each path, for the signposts', 'rows': FEEPATH})
extras['paths'] = [
    {'family': 'margin', 'key': 'base_year', 'label': 'EBIT margin held at the base-year level', 'row': 'mp_base'},
    {'family': 'margin', 'key': 'fee_kept_half', 'label': 'Base fee growth, half kept', 'row': 'fp_mb_half'},
    {'family': 'margin', 'key': 'fee_kept_us', 'label': 'Base fee growth, Walmart U.S.\'s share kept', 'row': 'fp_mb_us'},
    {'family': 'margin', 'key': 'fee_kept_rep', 'label': 'Base fee growth, the reported share kept', 'row': 'fp_mb_rep'},
    {'family': 'margin', 'key': 'fee_hold_half', 'label': 'Today\'s fee growth held ten years, half kept', 'row': 'fp_mgh'},
    {'family': 'margin', 'key': 'fee_fade_half', 'label': 'Fee growth fading to the ceiling, half kept', 'row': 'fp_mgf'},
    {'family': 'margin', 'key': 'fee_kept_pp', 'label': 'Base fee growth, kept as before the PhonePe charge', 'row': 'fp_mb_pp'},
    {'family': 'margin', 'key': 'fee_kept_usq', 'label': 'Base fee growth, kept as Walmart U.S. in the latest quarter', 'row': 'fp_mb_usq'},
    {'family': 'margin', 'key': 'fee_kept_tar', 'label': 'Base fee growth, kept as with the tariff refunds', 'row': 'fp_mb_tar'}]
for m in (2, 4, 6):
    extras['paths'].append({'family': 'margin', 'key': 'fee_ceil_%d' % m, 'label': 'Advertising ceiling %d times, half kept' % m,
                            'row': 'fc_m%d' % m})
for i in ['b', 0, 1, 2, 3]:
    for j in range(3):
        if i == 'b' and j == 1:
            continue
        extras['paths'].append({'family': 'margin', 'key': 'fee_grid_%s_%d' % (i, j),
                                'label': 'Fee grid: growth %s, kept level %d' % ('of the base case' if i == 'b' else 'level %d' % (i + 1), j + 1),
                                'row': 'fv_m%s_%d' % (i, j)})
# round 12 (report v4.1)
extras['paths'].append({'family': 'margin', 'key': 'fee_kept_h1', 'label': 'Base fee growth, kept as in the first half of FY2027',
                        'row': 'fp_mb_h1'})
for m in (2, 4, 6):
    extras['paths'].append({'family': 'margin', 'key': 'fee_ceil_%d_k75' % m, 'label': 'Advertising ceiling %d times, 75%% kept' % m,
                            'row': 'fc_m%d_k75' % m})
FIX = dict(roic_rule='Fixed return')
old_vals = {r['key'] if isinstance(r, dict) else None: None for r in []}
ws = wf['Inputs']
gg = [[ws.cell(OLD['I']['gg%d' % p], c).value for c in range(5, 9)] for p in range(4)]
cases = []


def case(key, label, engine=None, **f):
    item = dict(key=key, label=label, source='HC', group='extra')
    item.update(f)                    # a case may name its own source (report v4.3: case 151 reads run ef6ca14)
    if key in RUN_ENGINE and engine is not None:
        engine = RUN_ENGINE[key]      # the engine's value on the run the workbook is built from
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
# ---- round 11 (report v4.0) cases. AUG15 is the most generous terms the report credits.
AUG15 = dict(variant='rate_history_highest', roic=0.15, **FIX)
for key, label, path in (('fee_kept_pp', 'Fees: base growth, kept as before the PhonePe charge (21%)', 'fee_kept_pp'),
                         ('fee_kept_usq', 'Fees: base growth, kept as Walmart U.S. in the quarter to October 2026 (36%)', 'fee_kept_usq'),
                         ('fee_kept_tar', 'Fees: base growth, kept as with the tariff refunds (52%)', 'fee_kept_tar')):
    case(key, label, None, margin=path, note='Report v4.0, section 8: a reading of what Walmart kept, applied to the base case\'s fee gain')
for m in (2, 4, 6):
    case('fee_ceil_%d' % m, 'Fees: advertising ceiling %d times its FY2026 share, half kept' % m, None, margin='fee_ceil_%d' % m,
         note='Report v4.0, section 9: advertising at 25% a year until the ceiling, membership fees at the base case\'s growth')
    case('fee_ceil_%d_aug15' % m, 'Fees: advertising ceiling %d times, half kept, 15%% in perpetuity, August 2021 rates' % m, None,
         margin='fee_ceil_%d' % m, note='Report v4.0, section 9: the same on the most generous terms', **AUG15)
GROW = {0: '10%', 1: '15%', 2: '20%', 3: '25%', 'b': 'base growth'}
KEPT = {0: '25%', 1: '50%', 2: '75%'}
for i in ['b', 0, 1, 2, 3]:
    for j in range(3):
        path = 'fee_grid_%s_%d' % (i, j)
        if not (i == 'b' and j == 1):
            case(path, 'Fee grid: %s a year, %s kept' % (GROW[i], KEPT[j]), None, margin=path,
                 note='Report v4.0, section 9: both fee lines at one growth rate, a share of the added fee revenue kept')
        case(path + '_aug15', 'Fee grid: %s a year, %s kept, 15%% in perpetuity, August 2021 rates' % (GROW[i], KEPT[j]), None,
             margin='fee_kept_half' if (i, j) == ('b', 1) else path,
             note='Report v4.0, section 9: the grid on the most generous terms', **AUG15)
for p in (9, 10):
    case('gg_f15a_%d' % p, 'Base-year margin, %d points more growth: 15%% in perpetuity, August 2021 rates' % p, None,
         margin='base_year', growth_add=p / 100.0, note='Report v4.0, section 11: the growth the price needs at the FY2026 margin', **AUG15)
# ---- round 12 (report v4.1) cases, appended so that cases 1 to 142 keep their numbers
case('fee_fade_half_aug15', 'Fees: growth fading to the ceiling, half kept, 15% in perpetuity, August 2021 rates', None, margin='fee_fade_half',
     note='Report v4.1, page 1: advertising stopped at best-in-class on the most generous terms', **AUG15)
case('fee_kept_h1', 'Fees: base growth, kept as in the first half of FY2027 (66%)', None, margin='fee_kept_h1',
     note='Report v4.1, section 8: the first half of FY2027 on the defined measure, applied to the base case\'s fee gain')
for m in (2, 4, 6):
    case('fee_ceil_%d_k75' % m, 'Fees: advertising ceiling %d times its FY2026 share, 75%% kept' % m, None, margin='fee_ceil_%d_k75' % m,
         note='Report v4.1, section 9: the ceiling at the grid\'s highest share kept')
    case('fee_ceil_%d_k75_aug15' % m, 'Fees: advertising ceiling %d times, 75%% kept, 15%% in perpetuity, August 2021 rates' % m, None,
         margin='fee_ceil_%d_k75' % m, note='Report v4.1, section 9: the same on the most generous terms', **AUG15)
extras['cases'] = cases
extras['input_blocks_late'] = [
    {'title': 'Value per share at the base-year margin, growth added: the engine values of the cases above',
     'header': ['Extra revenue growth a year', {'E': 'Standard method, today\'s rates', 'F': '15% in perpetuity, today\'s rates',
                                                'G': '15% in perpetuity, median rates', 'H': '15% in perpetuity, August 2021 rates'}],
     'rows': [{'key': 'gg%d' % p, 'label': '%d point%s' % (p, '' if p == 1 else 's'), 'unit': '$',
               'cells': {c: '=$Q$[ca_gg_%s_%d]' % (mk, p) for c, (mk, _, _) in zip('EFGH', methods)},
               'note': 'Each is a full recalculation on Cases, tested there against this value' if p == 0 else None}
              for p in range(4)]}]
# round 12: the same-points and equal-steps paths on the optimistic forecast, and with a 25% return, each proved at the price
extras['margin_proofs'] = ['scenario_base', 'aug21_15', 'rate_history_highest', 'aug21_25', 'opt_aug21_15', 'opt_aug21_25']
extras['grid_cases'] = {'terminal_return_15_percent|rate_history_highest': 'aug21_15',
                        'terminal_return_25_percent|rate_history_highest': 'aug21_25'}
extras['value_grid'] = {'levels': [0.04, 0.05, 0.06, 0.07, 0.08, 0.09], 'cases': ['scenario_base', 'median_15', 'aug21_15'],
                        'source': 'R1'}
extras['fee_illustration'] = {'title': 'Fee income: how much of the added fee revenue would have to be kept',
                              'fee_label': 'Advertising and membership fees, base year',
                              # round 11: the price's requirement on the most generous terms (7.3%), as the report quotes it
                              'price_case': 'aug21_15',
                              'imports': {'f_m0_c': ['Operating margin, base year', '%', 'base_opm', 'F'],
                                          'f_fee_c': ['Advertising and membership fees, base year', '$m', 'fp_fee0', 'F'],
                                          'f_k0_c': ['Share of added fee revenue kept, low', '%', 'fk0', 'E'],
                                          'f_k1_c': ['Share of added fee revenue kept, high', '%', 'fk1', 'E'],
                                          'f_g0_c': ['Fee revenue growth a year, low', '%', 'fg0', 'E'],
                                          'f_g1_c': ['Fee revenue growth a year, middle', '%', 'fg1', 'E'],
                                          'f_g2_c': ['Fee revenue growth a year, high', '%', 'fg2', 'E']}}
# ---- round 11: signposts on the Sensitivity sheet, one row a forecast year: each path's operating margin, the price's path from
# its proof case, the smallest gap between neighbouring paths, and the line that would have to carry the price's extra margin.
SIGN = []
PROOF = 'proof_ramp_aug21_15'
YRS = [(2027 + t, c) for t, c in enumerate(YC)]
for fy, c in YRS:
    i = lambda key: '=Inputs!$%s$[I:%s]' % (c, key)
    SIGN.append({'key': 'sg_m%d' % fy, 'label': 'FY%d: operating margin by path, and the smallest gap between neighbors' % fy, 'unit': '%',
                 'format': PCT2,
                 'cells': {'E': i('m0'), 'F': i('m1'), 'G': i('m2'), 'H': '=Cases!$%s$[case:%s:mg]' % (c, PROOF),
                           'I': '=H[sg_m%d]-G[sg_m%d]' % (fy, fy),
                           'J': '=MIN(F[sg_m%d]-E[sg_m%d],G[sg_m%d]-F[sg_m%d],H[sg_m%d]-G[sg_m%d])' % ((fy,) * 6)},
                 'note': 'Pessimistic, base, optimistic, the price\'s path, the price\'s path less optimistic, the smallest gap'
                 if fy == 2027 else None})
for fy, c in YRS:
    i = lambda key: '=Inputs!$%s$[I:%s]' % (c, key)
    SIGN.append({'key': 'sg_k%d' % fy, 'label': 'FY%d: base revenue, membership gross margin, Walmart U.S. revenue' % fy, 'unit': '$m',
                 'cells': {'E': i('st1'), 'F': i('sm1_3'), 'G': i('sr1_0')}, 'note': 'Links to Inputs, for the two blocks below'
                 if fy == 2027 else None})
for fy, c in YRS:
    i = lambda key: '=Inputs!$%s$[I:%s]' % (c, key)
    SIGN.append({'key': 'sg_mem%d' % fy, 'label': 'FY%d: membership and other income by path, and on the price\'s path' % fy, 'unit': '$m',
                 'cells': {'E': i('sr0_3'), 'F': i('sr1_3'), 'G': i('sr2_3'),
                           'H': '=F[sg_mem%d]+(H[sg_m%d]-F[sg_m%d])*E[sg_k%d]/F[sg_k%d]' % ((fy,) * 5)},
                 'note': 'Pessimistic, base, optimistic, and the price\'s path if all its extra margin came from this line, at its gross margin'
                 if fy == 2027 else None})
for fy, c in YRS:
    i = lambda key: '=Inputs!$%s$[I:%s]' % (c, key)
    SIGN.append({'key': 'sg_us%d' % fy, 'label': 'FY%d: Walmart U.S. gross margin by path, and on the price\'s path' % fy, 'unit': '%',
                 'format': PCT2,
                 'cells': {'E': i('sm0_0'), 'F': i('sm1_0'), 'G': i('sm2_0'),
                           'H': '=F[sg_us%d]+(H[sg_m%d]-F[sg_m%d])*E[sg_k%d]/G[sg_k%d]' % ((fy,) * 5)},
                 'note': 'Pessimistic, base, optimistic, and the price\'s path if all its extra margin came from this line'
                 if fy == 2027 else None})
# round 12 (report v4.1): the fee route as a second path to the price, every pair's gap, and fee revenue on each path
for fy, c in YRS:
    SIGN.append({'key': 'sg_f%d' % fy, 'label': 'FY%d: the fee route\'s margin, and the gaps between pairs of paths' % fy, 'unit': '%',
                 'format': PCT2,
                 'cells': {'E': '=Inputs!$%s$[I:fp_mgh]' % c, 'F': '=E[sg_f%d]-G[sg_m%d]' % (fy, fy), 'G': '=E[sg_f%d]-F[sg_m%d]' % (fy, fy),
                           'H': '=H[sg_m%d]-F[sg_m%d]' % (fy, fy), 'I': '=G[sg_m%d]-F[sg_m%d]' % (fy, fy),
                           'J': '=F[sg_m%d]-E[sg_m%d]' % (fy, fy)},
                 'note': 'Fee route (today\'s fee growth held, half kept); its gap to optimistic and to base; the price\'s path less base; '
                         'optimistic less base; base less pessimistic' if fy == 2027 else None})
for fy, c in YRS:
    i = lambda key: '=Inputs!$%s$[I:%s]' % (c, key)
    SIGN.append({'key': 'sg_fee%d' % fy, 'label': 'FY%d: advertising and membership fees by path' % fy, 'unit': '$m',
                 'cells': {'E': i('fs_f0'), 'F': i('fs_f1'), 'G': i('fs_f2'), 'H': i('fs_fh')},
                 'note': 'Pessimistic, base and optimistic at the fee growth that carries each one\'s gross gain; the fee route'
                 if fy == 2027 else None})
# round 12: FY2027 as guided, on the signposts' basis (reported, and before the one-time tariff refunds)
SIGN += [
    {'key': 'sg_g27_g', 'label': 'FY2027 guided: reported operating profit growth at the top of the range', 'unit': '%', 'source': 'C3',
     'values': {'E': 0.10}, 'note': 'The CFO on the third-quarter call: "10-ish-percent"'},
    {'key': 'sg_g27_oi', 'label': 'FY2026 operating profit, reported', 'cells': {'E': '=Historicals!$S$[H:opinc]'}},
    {'key': 'sg_g27_rev', 'label': 'FY2027 revenue, base case', 'cells': {'E': '=Inputs!$G$[I:st1]'}},
    {'key': 'sg_g27_ref', 'label': 'Tariff refunds received, quarter to July 2026', 'cells': {'E': '=Inputs!$E$[I:kr_tar_amt]'}},
    {'key': 'sg_g27_k', 'label': 'Share of the refunds that reached operating profit, by attribution', 'unit': '%',
     'cells': {'E': '=Inputs!$E$[I:kr_tar_k]'}},
    {'key': 'sg_g27_m', 'label': 'FY2027 guided operating margin: reported; before the refunds; before the part that reached operating profit',
     'unit': '%', 'format': PCT2, 'bold': True,
     'cells': {'E': '=E[sg_g27_oi]*(1+E[sg_g27_g])/E[sg_g27_rev]', 'F': '=(E[sg_g27_oi]*(1+E[sg_g27_g])-E[sg_g27_ref])/E[sg_g27_rev]',
               'G': '=(E[sg_g27_oi]*(1+E[sg_g27_g])-E[sg_g27_k]*E[sg_g27_ref])/E[sg_g27_rev]'},
     'note': 'On base-case revenue, as the signposts are read'}]
# round 12: the share of added fee revenue that meets the price, by fee growth, on the most generous terms. Value is a straight line
# in the share kept (the margin path is), so two cells of the grid give the share exactly; the third tests the line.
GCOLS = list('EFGHI')
GLEV = [0, 'b', 1, 2, 3]
FT = []
for j in range(3):
    FT.append({'key': 'ft_v%d' % j, 'label': 'Value per share on the most generous terms, %s kept: fee growth 10%%, the base case\'s, 15%%, 20%%, 25%%'
               % KEPT[j], 'unit': '$',
               'cells': {cc: '=Cases!$E$[case:fee_grid_%s_%d_aug15:vps]' % (g, j) for cc, g in zip(GCOLS, GLEV)}})
FT.append({'key': 'ft_k', 'label': 'Shares kept in the grid', 'unit': '%',
           'cells': {'E': '=Inputs!$E$[I:fv_k0]', 'F': '=Inputs!$E$[I:fv_k1]', 'G': '=Inputs!$E$[I:fv_k2]'}})
FT.append({'key': 'ft_px', 'label': 'Market price', 'unit': '$', 'cells': {'E': '=Cases!$E$[case:scenario_base:px]'}})
FT.append({'key': 'ft_need', 'label': 'Share of the added fee revenue that must be kept for the market price', 'unit': '%', 'bold': True,
           'formula': '=$E$[ft_k]+($E$[ft_px]-{ft_v0})/({ft_v1}-{ft_v0})*($F$[ft_k]-$E$[ft_k])', 'columns': GCOLS,
           'note': 'Above 100%, no share kept meets the price at that growth'})
FT.append({'key': 'ft_lin', 'label': 'The third share kept less its straight-line value', 'unit': '$',
           'formula': '={ft_v2}-({ft_v1}+({ft_v1}-{ft_v0})*($G$[ft_k]-$F$[ft_k])/($F$[ft_k]-$E$[ft_k]))', 'columns': GCOLS,
           'note': 'Nil when value is a straight line in the share kept, so the share above is exact'})
extras['sensitivity_blocks'] = [{'title': 'Signposts: where the paths part, year by year (the price\'s path is case %s, the margin that '
                                          'returns the price with a 15%% return at August 2021 rates)' % PROOF, 'rows': SIGN},
                                {'title': 'Fee growth and the share kept that meets the price, on the most generous terms (the fee grid\'s cases)',
                                 'rows': FT}]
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
if RUN_VAL is not None:
    # Report v4.3: the numbered cases' values on the run the workbook is built from (the scenarios, the convention panel's
    # rows of the same name, and the extras cases above), so the test of the numbering follows the rebased base case.
    panel = {r['name']: r.get('per_share_value') for r in RUN_VAL['convention_panel']['rows']}
    for key in order:
        if extras['old_case_values'][key] is None:
            continue
        if key.startswith('scenario_'):
            extras['old_case_values'][key] = RUN_VAL['scenarios'][key[len('scenario_'):]]['per_share_value']
        elif key in panel:
            extras['old_case_values'][key] = panel[key]
        else:
            extras['old_case_values'][key] = RUN_ENGINE[key]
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
     'Yes against supermarkets: advertisers pay for reach, and Walmart has about 20% of U.S. grocery, 2.4 times Kroger\'s on commercial estimates. '
     'None against Amazon, whose advertising revenue is ten times Walmart\'s.',
     'Present against supermarkets. Absent against Amazon.',
     'The two fee lines are on Historicals; the share of grocery and Amazon\'s advertising are in the report.'],
    ['Fee income: will Walmart keep it?', 'Partly so far: 21% to 36% of each recent gain before one-time items, on every reading that counts all costs, and none over fifteen years (section 8).',
     'A matter of conduct. Kroger and Albertsons price by rule against Walmart, and Kroger reinvests its own fee profit in price.',
     'Open. Our judgment is about half; this is the advantage the price requires.',
     'The cases at other shares kept and the fee paths are on Cases: half kept $33, Walmart U.S.\'s 25% $30, 3% $28.']]
extras['advantage'] = {'rows': adv, 'source': 'R1',
                       'footnote': 'The first seven rows are the tests in Hamilton Helmer\'s 7 Powers; fee income is split into two '
                                   'questions, as report v3.8 asks them. An advantage is credited only with both a benefit and a barrier.'}
# ---- round 13 (report v4.2). Cases are appended after round 12's, so cases 1 to 150 keep their numbers (the builder's margin
# proofs follow the extras cases, so they move up by the eight cases added here).
R13 = []
# 1. Report v4.3 rebased the base case: the 0.6-point FY2027 step in Walmart U.S. gross margin of run ef6ca14 was the size of the
# one-time tariff refunds and nothing shows it recurring, so the base path now rises 0.1 point a year from FY2026 (run
# 2026-11-29-WMT-base-rebased). v4.2's base case is kept as one case: the step put back, 0.5 points above the base path in every
# year. Segment sales and the expense ratio are unchanged, so the step is a straight addition to the margin.
R13 += [
    {'key': 'os_us27', 'label': 'Walmart U.S. gross margin in FY2027, base case of run ef6ca14 (report v4.2)', 'unit': '%',
     'format': PCT2, 'source': 'RB', 'values': {'E': 0.281},
     'note': 'That path rose 0.6 points in FY2027 and 0.1 a year after it, to 29.0% in FY2036'},
    {'key': 'os_step', 'label': 'The FY2027 step the rebase removed: that margin less the base case\'s FY2027 margin', 'unit': '%',
     'format': PCT2, 'cells': {'E': '=E[os_us27]-G[sm1_0]'},
     'note': 'About the size of the one-time tariff refunds (0.6 points of Walmart U.S. net sales in the half year)'},
    {'key': 'os_us', 'label': 'Walmart U.S. gross margin with the FY2027 step (report v4.2\'s base case)', 'unit': '%',
     'formula': '={sm1_0}+$E$[os_step]', 'columns': YC},
    {'key': 'os_m', 'label': 'EBIT margin with the FY2027 step (report v4.2\'s base case)', 'unit': '%',
     'formula': '={m1}+$E$[os_step]*{sr1_0}/{st1}', 'columns': YC, 'note': 'The step times Walmart U.S. net sales over revenue, every year'},
    {'key': 'os_gm', 'label': 'Company gross margin with the FY2027 step', 'unit': '%',
     'formula': '={bg1}+$E$[os_step]*{sr1_0}/{st1}', 'columns': YC},
    {'key': 'os_gross', 'label': 'Gross profit above the base-year gross margin, with the step, last forecast year',
     'cells': {'E': '=E[br_gross]+E[os_step]*P[sr1_0]'}},
    {'key': 'os_net', 'label': 'Operating profit above the base-year margin, with the step, last forecast year',
     'cells': {'E': '=E[br_net]+E[os_step]*P[sr1_0]'}},
    {'key': 'os_k', 'label': 'Share of the added gross profit kept, with the step', 'unit': '%', 'cells': {'E': '=E[os_net]/E[os_gross]'}},
    {'key': 'os_gb', 'label': 'Fee growth a year that would supply that gross gain', 'unit': '%',
     'cells': {'E': '=((F[fp_fee0]*P[st1]/F[st1]+E[os_gross])/F[fp_fee0])^(1/E[fp_n])-1'}, 'note': 'As the base case\'s rate above'}]
# 2. The fee growth that meets the price with half kept, both fee lines at one rate, on the most generous terms: two cases a point
# apart that bracket the price (report v4.2, finding 4), and what the fee lines would be in FY2036.
for j, g in enumerate((0.22, 0.23)):
    R13 += [
        {'key': 'th_g%d' % j, 'label': 'Fee growth a year, both fee lines: the bracket of the price at half kept, level %d' % (j + 1),
         'unit': '%', 'source': R1, 'values': {'E': g}},
        {'key': 'th_x%d' % j,
         'formula': '=$F$[fp_fee0]*(1+$E$[th_g%d])^{fp_t}-$F$[fp_fee0]*{st1}/$F$[st1]' % j, 'label': 'Fee revenue above the amount that grows with revenue, both fee lines at %d%%' % round(100 * g)},
        {'key': 'th_m%d' % j, 'label': 'EBIT margin: both fee lines at %d%% a year, half kept' % round(100 * g), 'unit': '%',
         'formula': '={m1}+($E$[fp_k_half]*{th_x%d}-$E$[fp_kb]*{fp_xb})/{st1}' % j},
        {'key': 'th_s%d' % j, 'label': 'Advertising and membership fees in the last forecast year at %d%% a year, share of base revenue' % round(100 * g), 'unit': '%',
         'cells': {'E': '=F[fp_fee0]*(1+E[th_g%d])^E[fp_n]/P[st1]' % j}}]
# 3. The same points added in every year from FY2028, FY2027 left on the case's own path (it is three quarters reported). The added
# margin is solved from the source case's own rows on Cases (round13/solve_late.py, re-solved on the rebased base case for v4.3: the price less the value, times the shares, over the
# value of a point of margin in FY2028 to FY2036 and after the forecast); each case's proof on Cases tests that it returns the price.
LATE = {'rate_history_highest': ('m1', 0.03253398395865499, 'the standard method at August 2021 rates', {'variant': 'rate_history_highest'}),
        'aug21_15': ('m1', 0.022568809006696913, '15% in perpetuity, August 2021 rates', AUG15),
        'aug21_25': ('m1', 0.020830601618232664, '25% in perpetuity, August 2021 rates', dict(variant='rate_history_highest', roic=0.25, **FIX)),
        'opt_aug21_15': ('m2', 0.009649475230464607, 'optimistic, 15% in perpetuity, August 2021 rates', dict(scenario='bull', **AUG15)),
        'opt_aug21_25': ('m2', 0.007967802790618834, 'optimistic, 25% in perpetuity, August 2021 rates',
                         dict(scenario='bull', variant='rate_history_highest', roic=0.25, **FIX))}
R13.append({'key': 'lp_on', 'label': 'Margin added from FY2028 (1 = yes)', 'unit': 'count', 'source': 'MC',
            'values': {c: (0 if i == 0 else 1) for i, c in enumerate(YC)}, 'note': 'FY2027 is three quarters reported'})
for src, (mrow, need, words, f) in LATE.items():
    R13 += [
        {'key': 'lp_x_%s' % src, 'label': 'Margin added in every year from FY2028 for the market price: %s' % words, 'unit': '%',
         'format': '0.0000%_);(0.0000%);"-"_)', 'source': R1, 'values': {'E': need},
         'note': 'Solved from that case\'s value of a point of margin by year; the proof on Cases returns the price'},
        {'key': 'lp_m_%s' % src, 'label': 'EBIT margin: the same points from FY2028, %s' % words, 'unit': '%',
         'formula': '={%s}+{lp_on}*$E$[lp_x_%s]' % (mrow, src), 'columns': YC}]
extras['input_blocks'].append({'title': 'Report v4.2\'s base case with its FY2027 step (removed in v4.3), the fee growth that meets the '
                                        'price at half kept, and the same points added from FY2028', 'rows': R13})
extras['paths'] += [{'family': 'margin', 'key': 'base_step', 'label': 'Report v4.2\'s base case: the FY2027 step in Walmart U.S. gross margin',
                     'row': 'os_m'}]
extras['paths'] += [{'family': 'margin', 'key': 'fee_thr_%d' % j, 'label': 'Both fee lines at %s, half kept' % g, 'row': 'th_m%d' % j}
                    for j, g in enumerate(('22%', '23%'))]
extras['paths'] += [{'family': 'margin', 'key': 'late_%s' % src, 'label': 'The same points from FY2028: %s' % LATE[src][2],
                     'row': 'lp_m_%s' % src} for src in LATE]
# The engine value is run ef6ca14's base case, so Checks proves the step path is v4.2's base case to the cent.
case('base_step', 'Report v4.2\'s base case: the FY2027 step in Walmart U.S. gross margin (run ef6ca14)', 35.71530162607931,
     margin='base_step', source='RB',
     note='Report v4.3: the step the rebase removed, the size of the one-time tariff refunds; 0.5 points above the base path every year')
for j, g in enumerate(('22%', '23%')):
    case('fee_thr_%d_aug15' % j, 'Fee grid: %s a year, half kept, 15%% in perpetuity, August 2021 rates' % g, None, margin='fee_thr_%d' % j,
         note='Report v4.2, finding 4: the fee growth that meets the price with half kept, bracketed', **AUG15)
for src in LATE:
    case('late_%s' % src, 'Same points added from FY2028 for the market price: %s' % LATE[src][2], None, margin='late_%s' % src,
         target='price', note='Report v4.2, section 11: FY2027 left on the forecast path; the solved margin must return the price',
         **LATE[src][3])
# 4. FY2027 so far on the signposts' measure, before one-time items: adjusted operating income less the tariff refunds.
extras['sensitivity_blocks'].append({'title': 'FY2027 so far on the signposts\' measure: operating profit before one-time items and the tariff refunds', 'rows': [
    {'key': 'sg_n_adj', 'label': 'Adjusted operating income, nine months to October: FY2027; FY2026', 'source': 'S6',
     'values': {'E': 24827, 'F': 22274}, 'note': 'Walmart\'s measure, before its one-time items; actual currency'},
    {'key': 'sg_n_rev', 'label': 'Total revenues, nine months to October: FY2027; FY2026', 'source': 'S6', 'values': {'E': 554523, 'F': 522507}},
    {'key': 'sg_n_ref', 'label': 'Tariff refunds received, quarter to July 2026', 'cells': {'E': '=Inputs!$E$[I:kr_tar_amt]'}},
    {'key': 'sg_n_oi', 'label': 'Operating profit before one-time items and the refunds: FY2027; FY2026; growth', 'bold': True,
     'cells': {'E': '=E[sg_n_adj]-E[sg_n_ref]', 'F': '=F[sg_n_adj]', 'G': '=E[sg_n_oi]/F[sg_n_oi]-1'}},
    {'key': 'sg_n_m', 'label': 'Operating margin before one-time items and the refunds: FY2027; FY2026; change', 'unit': '%', 'format': PCT2,
     'bold': True, 'cells': {'E': '=E[sg_n_oi]/E[sg_n_rev]', 'F': '=F[sg_n_oi]/F[sg_n_rev]', 'G': '=E[sg_n_m]-F[sg_n_m]'}}]})
# F10 (round 13 facts): the illustration's shares are an approximation from year-ten profit; the exact shares are in the fee grid block.
extras['fee_illustration']['title'] = ('Fee income, an approximation from year-ten profit: the share of added fee revenue to be kept '
                                       '(the exact shares that meet the price are in the fee grid block below)')
for src_ in extras['sources']:
    if src_['id'] == 'R1':
        src_.update(title='Walmart research report, version 4.2',
                    url='IntrinsicValue-runs/2026-11-28-initiating-coverage-prototype/WMT/report-v4.2.md',
                    used_for='The Advantage sheet, the illustrative fee inputs, the fee grid, the advertising ceilings, the fee growth '
                             'bracketing the price at half kept, and the margins solved for the same points from FY2028')
# ---- round 14 (report v4.3): the base case rebased. The run is 2026-11-29-WMT-base-rebased; run ef6ca14 is kept for case 151.
# On the rebased base case the fee growth that carries the gross gain (fp_gb, 10.2%) no longer equals the growth that doubles
# advertising's share of revenue (best-in-class, 11.5%), so both are rows, with advertising in FY2036 at each.
extras['input_blocks'].append({'title': 'Report v4.3: advertising in FY2036 at the base case\'s fee growth, against best-in-class', 'rows': [
    {'key': 'fp_g2x', 'label': 'Advertising growth a year that takes it to best-in-class (twice its FY2026 share of revenue) by FY2036',
     'unit': '%', 'cells': {'E': '=(E[fc_cx2]*P[st1]/F[st1])^(1/E[fp_n])-1'}},
    {'key': 'fp_a2x', 'label': 'Advertising at best-in-class in the last forecast year', 'cells': {'E': '=E[fc_cx2]*F[fp_a0]/F[st1]*P[st1]'}},
    {'key': 'fp_ab', 'label': 'Advertising in the last forecast year at the base case\'s fee growth', 'cells': {'E': '=F[fp_a0]*(1+E[fp_gb])^E[fp_n]'}},
    {'key': 'fp_abs', 'label': 'Advertising at the base case\'s fee growth, share of revenue in the last forecast year', 'unit': '%',
     'format': PCT2, 'cells': {'E': '=E[fp_ab]/P[st1]'}},
    {'key': 'fp_abx', 'label': 'Advertising at the base case\'s fee growth, times its FY2026 share of revenue', 'unit': 'x',
     'cells': {'E': '=E[fp_abs]/(F[fp_a0]/F[st1])'}}]})
for src_ in extras['sources']:
    if src_['id'] == 'R1':
        src_.update(title='Walmart research report, version 4.3',
                    url='IntrinsicValue-runs/2026-11-28-initiating-coverage-prototype/WMT/report-v4.3.md', document_date='2026-11-29')
    elif src_['id'] == 'HC' and RUN:
        src_.update(title='The engine\'s own functions run on the saved run, for the cases the report numbers',
                    url='IntrinsicValue-runs/%s/engine-cases.json' % os.path.basename(os.path.normpath(RUN)),
                    document_date='2026-11-29', retrieved='2026-11-29',
                    used_for='Engine values of cases 6, 8 to 15 and the base-year-margin grid, compared on Checks '
                             '(round14/build/engine_cases.py, the routes of round 3\'s run_cases.py)')
extras['sources'].append({'id': 'RB', 'title': 'Walmart run ef6ca14: the base case before the rebase (report v4.2)',
                          'publisher': 'IntrinsicValue',
                          'url': 'IntrinsicValue-runs/2026-11-27-WMT-confirm-ef6ca14/assumptions.json and valuation.json',
                          'document_date': '2026-11-27', 'retrieved': '2026-11-29',
                          'used_for': 'Case 151: its FY2027 Walmart U.S. gross margin (28.1%) and its value per share, compared on Checks'})
json.dump(extras, open(out_path, 'w'), indent=1)
print('rows', sum(len(b['rows']) for b in blocks))
