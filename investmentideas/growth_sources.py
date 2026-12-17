"""Test the capital needed for continuing growth without changing the signed forecast."""
from __future__ import annotations

from datetime import date
import math
import re

from . import capital_paths, inputs, memo_style, owner_cash, risk_review


SPEC = """When business lines require materially different investment, separate them.
Only with support, supply optional growth_sources, an array of 2 to 8 objects:
name, share (fraction of incremental after-tax operating profit, all shares total 1),
intensity (net capital for one extra unit of annual after-tax profit, possibly zero),
years (whole years of advantage AFTER the last modeled year, 1 to 100), source_ref
(a primary issuer S#), observation (at least 30 characters copied from a measured
primary excerpt), mechanism (explain the estimates and why competitors catch up),
indicator (one numeric public test) and review_by (future ISO date).
Cite distinct observations. Distinguish price, mix, added capacity and acquisitions
where warranted. These are sensitivities only. Do not invent a split. Include a
specific limit in limits when a material split is unavailable."""


def terms(base):
    """Read both historical flat-rate ledgers and dated ledgers."""
    rate = base.get('terminal_rate')
    if rate is None:
        rate = 1/base['cashflows'][0]['discount_factor']-1
    growth = base.get('terminal_growth')
    if growth is None:
        growth = base['terminal_reinvestment_rate']*base['terminal_roic_applied']
    profit = base['terminal_nopat']
    if not (0 < growth < rate < 1 and profit > 0 and
            math.isclose(base['terminal_fcff'], profit-base['terminal_reinvestment'],abs_tol=.01) and
            math.isclose(base['terminal_enterprise_value']*(rate-growth),base['terminal_fcff'],abs_tol=.01)):
        raise ValueError('The continuing stream needs positive profit and growth below the discount rate.')
    return profit, rate, growth


def reprice(plan, base, owner, channels=None):
    """Reconstruct every extra fiscal cash flow before the owner sells.

    None is the limiting case of zero net investment forever. An explicit list
    of channels always reverts to earning the cost of capital at finite dates.
    """
    profit, rate, growth = terms(base)
    if len(base['cashflows']) < 10:
        raise ValueError('The horizon must support both owner tests.')
    flows = [dict(row,discount_rate=row.get('discount_rate',rate)) for row in base['cashflows']]
    discount = flows[-1]['discount_factor']
    if channels is None:
        additional = 0
        tail = profit/(rate-growth)
        investment = 0.
    else:
        rows = [dict(row,replacement=1/rate) for row in channels]
        schedule = capital_paths.continuing(profit,rate,growth,rows)
        additional = max(row['years'] for row in rows)
        tail = schedule['value']
        for n in range(additional):
            cost = growth * profit * math.fsum(row['share'] * (row['intensity'] if n < row['years'] else 1/rate)
                                               for row in rows)
            flows.append(dict(nopat=profit, net_reinvestment=cost, fcff=profit-cost,
                              discount_rate=rate,discount_factor=discount/(1+rate)**(n+1)))
            profit *= 1+growth
        investment = profit*growth/rate
    end = (profit-investment)/(rate-growth)
    check = end
    for row in reversed(flows[len(base['cashflows']):]):
        check = (row['fcff']+check)/(1+rate)
    if not math.isclose(tail,check,abs_tol=.01):
        raise ValueError('Reconcile annual capital spending and continuing value.')
    change = (tail-base['terminal_enterprise_value'])*discount
    equity = base['equity_value']+change
    value = equity/base['diluted_shares']
    if not all(map(math.isfinite,[value,tail,end])):
        raise ValueError('The continuing value is outside the supported range.')
    # This is an internal cash ledger, never a replacement operating plan.
    trial = dict(base,cashflows=flows,terminal_rate=rate,terminal_growth=growth,
                 terminal_nopat=profit,terminal_reinvestment=investment,terminal_fcff=profit-investment,
                 terminal_enterprise_value=end,enterprise_value=base['enterprise_value']+change,
                 equity_value=equity,per_share_value=value)
    result = dict(value=value,tail=tail,extra_years=additional,owner=None)
    if owner:
        try:
            test = owner_cash.price(owner_cash.assumptions(plan,trial),owner)
        except (ValueError, ArithmeticError):
            return result
        result['owner'] = dict(returns={h:r['irr'] for h,r in test['horizons'].items()},
                               funding=test['funding'],interim=test['interim'])
    return result


def _verified(rows, sources, ticker, as_of, issued_on=None):
    from .pipeline import _digest
    from .strategy_effects import _threshold
    if not isinstance(rows,list) or not 2<=len(rows)<=8:
        raise ValueError('Provide two to eight separate sources of incremental profit.')
    primary = risk_review._primary(sources,as_of)[1]
    good = inputs.issuer_primary_ids(sources,primary,ticker)
    catalog = {s['id']:s for s in sources if s.get('id') in good}
    seen = set()
    names = set()
    channels = []
    for row in rows:
        if not isinstance(row,dict) or set(row) != {'name','share','intensity','years','source_ref',
                                                     'observation','mechanism','indicator','review_by'}:
            raise ValueError('Check the growth source fields.')
        name,quote,basis,test = (row[k] for k in ('name','observation','mechanism','indicator'))
        if any(not isinstance(x,str) or x!=x.strip() or re.search(r'[<>|\r\n\[\]]',x)
               for x in (name,quote,basis,test)):
            raise ValueError('Give plain text for every source of growth.')
        if not isinstance(row['source_ref'],str) or row['source_ref'] not in catalog:
            raise ValueError('Identify the issuer document that supports each source of profit.')
        source = catalog[row['source_ref']]
        data = source.get('data') or {}
        passages = [q.get('text') if isinstance(q,dict) else q for q in data.get('excerpts') or []]
        fact = ' '.join(quote.split())
        identity = ' '.join(re.findall(r'\w+', fact.casefold()))
        repeated = any(identity in other or other in identity for other in seen)
        if (not 1<=len(name)<=80 or name.casefold() in names or repeated or not 30<=len(fact)<=700
                or not risk_review._measured(fact) or source.get('evidence_sha256')!=_digest(data)
                or not any(isinstance(q,str) and fact in ' '.join(q.split()) for q in passages)):
            raise ValueError('Use distinct measured observations from verified issuer excerpts.')
        if (type(row['years']) is not int or not 1<=row['years']<=100
                or type(row['share']) not in (int,float) or row['share']<=0 or len(set(basis.split()))<8
                or not (_threshold(test) and risk_review._measured(test))
                or not isinstance(row['review_by'],str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',row['review_by'])
                or date.fromisoformat(row['review_by'])<=date.fromisoformat(max(as_of,issued_on or as_of))):
            raise ValueError('Give positive weights, duration, competitive rationale and a dated numerical test.')
        seen.add(identity)
        names.add(name.casefold())
        channels.append({k:row[k] for k in ('name','share','intensity','years')})
    return channels


def study(plan, base, owner, rows, sources, ticker, *, issued_on=None):
    channels = _verified(rows,sources,ticker,plan['valuation_date'],issued_on)
    case = reprice(plan,base,owner,channels)
    _,rate,growth = terms(base)
    style = memo_style.Style(plan['currency'])
    start = len(base['cashflows'])+1
    lines = ['### How much capital the next sale requires',
             f'This sensitivity holds annual profit growth at {growth:.2%} from year {start}. '
             f'Once each advantage expires, new investment earns the {rate:.2%} cost of capital. '
             'The figures below are estimates. The quoted observations alone cannot establish them.',
             '| Source of profit growth | Share of added profit | Investment per unit of added profit | Years of advantage | Investment in the first year |\n'
             '|---|---:|---:|---:|---:|\n'+'\n'.join(
                f"| {r['name']} | {r['share']:.1%} | {r['intensity']:.2f} | {r['years']} | "
                f"{style.amount(base['terminal_nopat']*growth*r['share']*r['intensity'])} |" for r in rows)]
    for r in rows:
        lines.append(f"**{r['name']}.** “{r['observation']}” [{r['source_ref']}] {r['mechanism']} "
                     f"Test by {r['review_by']} · {r['indicator']}")
    message = (f"Value moves from {style.price(base['per_share_value'])} to {style.price(case['value'])} per share. ")
    if case['owner']:
        returns = case['owner']['returns']
        message += (f"At the quote the modeled resale returns are {returns['5']:.2%} over five years "
                    f"and {returns['10']:.2%} over ten years, annualized.")
        if case['owner']['funding'] or case['owner']['interim']:
            message += ' Both tests depend on access to financing.'
    else:
        message += 'The cash flows do not support a verified owner comparison.'
    return dict(calculation=case,inputs=rows),lines+[message]
