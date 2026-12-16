"""Recalculate transaction, growth, external estimate and funding bridges.

Only dated inputs with declared assumptions may enter. A stress test never
updates the base, assigns a probability or silently combines overlapping risks.
"""
from __future__ import annotations

from datetime import date
import math
import re

from . import owner_scenarios, risk_review

SPEC="""Supply operating_checks for supported calculations. Use full model currency units and fractions,
never millions, percentages or shorthand. Include only applicable entries. Each needs basis (single line
with [S#] and dates distinguishing facts and assumptions), limit (single line stating what is unknown or
could reverse the result), plus these fields:
transaction {unit,price,variable_cost,existing_service,new_service,investment,annual_units,displaced,
tax,required_return}. Cost, price and displaced contribution per unit, total expansion investment.
expansion {unit,installed,retired,productivity,base_year,years}. Supply one row for every explicit year
after base_year: {year,target,committed,opening_fraction}. Installed is qualified capacity at the start,
retired an annual count, committed counts new units each year, opening_fraction is their first-year output
relative to maturity. Target is units of paid output and productivity annual output per capacity unit.
outside {after_tax_gaps}, a vector starting in the first model year of external minus modeled after-tax
income in matched currency, with capital, financing and dilution fixed. Zero for a known unchanged period.
funding {cash,accessible,line,drawn,letters,rollover,maturities,operating_cash,supplier_call,embedded,
payments,discount_rate,delay_years}. Assume zero discretionary repurchases. Line is committed total.
Use each distinct claim once. Payments is the history of ONE commitment, each {as_of,source,remaining},
never the sum of different snapshots. Include later amendments. Use latest remaining balance as an adverse
ceiling only. Embedded is the part already in cash forecast. Accessible is fraction available to the borrower.
Cite actual dated statements and avoid using a later silent filing as proof of settlement. No invented
point estimates. Omit unsupported calculations and explain missing quantities in fieldwork."""

def _valid(ok, reason):
    if not ok:
        raise ValueError(reason)


def _n(x, *, positive=False, fraction=False, signed=False):
    _valid(type(x) in (int,float) and math.isfinite(x) and (signed or x>=0) and (not positive or x>0)
           and (not fraction or x<=1), 'Invalid operating amount or rate')
    return x


def transaction(r):
    """Operating contribution and hurdle on the new investment, before corporate overhead."""
    contribution=(_n(r['price'],positive=True)-_n(r['variable_cost'])-_n(r['displaced']))
    old=contribution-_n(r['existing_service'])
    new=contribution-_n(r['new_service'])
    tax=_n(r['tax'],fraction=True)
    _valid(tax<1,'Tax consumes all profit')
    rate=_n(r['required_return'],positive=True,fraction=True)
    budget=_n(r['investment'],positive=True)
    count=_n(r['annual_units'],positive=True)
    unit=new*(1-tax) if new>0 else new
    return dict(existing=old,new=new,annual_profit=_n(unit*count,signed=True),
                hurdle=_n(rate*budget),required_units=math.ceil(rate*budget/unit) if unit>0 else None)


def expansion(r, horizon):
    """Only capacity already qualified or funded for this year enters the schedule."""
    installed=_n(r['installed'])
    retired=_n(r['retired'])
    productivity=_n(r['productivity'],positive=True)
    _valid(type(r['base_year']) is int and type(horizon) is int and 1<=horizon<=100 and
           isinstance(r['years'],list) and len(r['years'])==horizon,'Reconcile the whole forecast')
    rows=[]
    for i,y in enumerate(r['years'],start=r['base_year']+1):
        _valid(type(y['year']) is int and y['year']==i and installed>=retired,'Check timing and retirements')
        installed-=retired
        new=_n(y['committed'])
        average=installed+new*_n(y['opening_fraction'],fraction=True)
        installed+=new
        output=_n(average*productivity)
        target=_n(y['target'])
        rows.append(dict(year=i, target=target, capacity=output, shortfall=max(0,target-output),
                         needed=math.ceil(max(0,target-output)/productivity)))
    return rows


def funding(r, publications, cutoff, shares):
    """Stress the most recent balance, never a stale face amount plus later updates."""
    day=date.fromisoformat(cutoff)
    payments=r['payments']
    _valid(isinstance(payments,list) and 1<=len(payments)<=50,'Supply dated commitment balances')
    records={}
    for row in payments:
        stamp=date.fromisoformat(row['as_of'])
        _valid(stamp<=date.fromisoformat(publications[row['source']])<=day,'Check balance and disclosure dates')
        balance=_n(row['remaining'])
        _valid(records.get(stamp,balance)==balance,'Resolve conflicting balances')
        records[stamp]=balance
    latest=max(records)
    outstanding=records[latest]
    included=_n(r['embedded'])
    _valid(included<=outstanding,'Check obligations already reflected in cash')
    unpaid=outstanding-included
    free=_n(r['line'])-_n(r['drawn'])-_n(r['letters'])
    _valid(free>=0,'Draws and letters exceed the facility')
    residual=free-_n(r['rollover'])-_n(r['maturities'])
    cash=_n(r['cash'])
    local=cash*_n(r['accessible'],fraction=True)
    before=_n(r['operating_cash'],signed=True)-_n(r['supplier_call'])-unpaid
    after=before+residual
    delay=_n(r['delay_years'])
    rate=_n(r['discount_rate'],fraction=True)
    loss=unpaid/_n(shares,positive=True)
    return dict(as_of=latest.isoformat(), outstanding=outstanding, incremental=unpaid, unused=residual,
                before_line=before, after_line=after, residual=after+local,
                required_access=max(0,-after)/cash if cash else (None if after<0 else 0.),
                loss_per_share=loss, timing_per_share=loss*(1-(1+rate)**(-delay)))


def outside(r, base, flat=None):
    """Include only the remaining portion of a partially elapsed first year."""
    differences=r['after_tax_gaps']
    flows=base['cashflows']
    _valid(isinstance(differences,list) and 0<len(differences)<=len(flows),'Use comparable forecast years')
    amounts=[_n(n,signed=True)*f.get('counted_fraction',1) for n,f in zip(differences,flows)]
    # Persistence uses the full annual gap, even when the sole estimate is a stub.
    factors=[f['discount_factor'] for f in flows]
    tail=base.get('terminal_rate')
    if tail is None:
        tail=flows[-1].get('discount_rate',flat)
    raw=owner_scenarios.earnings_gap(differences,factors,base['diluted_shares'],tail)
    early=math.fsum((a-b)*d for a,b,d in zip(amounts,differences,factors))/base['diluted_shares']
    return {k:_n(v+early,signed=True) for k,v in raw.items()}


def _line(s):
    _valid(isinstance(s,str) and s.isprintable() and 12<=len(s)<=1600 and
           not re.search(r'[|<>#]|\]\s*\(|https?://',s),'Use a concise, visible explanation')
    return s


def studies(plan,result,sources,checks):
    _, primary=risk_review._primary(sources,plan['valuation_date'])
    currency=plan['currency']
    base=result['scenarios']['base']
    allowed={'transaction','funding','outside','expansion'}
    _valid(isinstance(checks,dict) and checks and set(checks)<=allowed,'Unknown or empty operating test')
    publications={}
    for s in sources:
        if s['id'] not in primary:
            continue
        data=s['data'] if isinstance(s.get('data'),dict) else {}
        metadata=data.get('metadata')
        if metadata is not None and not isinstance(metadata,dict):
            continue
        stamp=(data.get('published_on') or (metadata or {}).get('filingDate')
               or s.get('published_on') or s.get('published_at'))
        if isinstance(stamp,str) and stamp:
            publications[s['id']]=stamp[:10]
    out=[]
    for kind,r in sorted(checks.items()):
        basis,limit=_line(r['basis']),_line(r['limit'])
        refs=set(re.findall(r'\[(S[1-9]\d*)\]',basis))
        _valid(refs & publications.keys(),'Cite a dated issuer or regulatory record')
        if kind in ('transaction','expansion'):
            unit=r['unit']
            _valid(isinstance(unit,str) and re.fullmatch(r'[\w .-]{1,50}',unit),'Name the operating unit')
        if kind=='transaction':
            x=transaction(r)
            needed=(f"{x['required_units']:,} units a year" if x['required_units'] else
                    'a positive contribution before volume can cover the investment')
            title='The return on one more sale'
            text=(f"Each {unit} contributes {currency} {x['existing']:,.2f} on existing capacity and "
                  f"{x['new']:,.2f} on new capacity after displacement. The expansion earns {currency} "
                  f"{x['annual_profit']:,.0f} after tax against a {x['hurdle']:,.0f} capital charge. "
                  f"Covering that charge requires {needed}. This excludes shared overhead and any tax relief on losses.")
        elif kind=='expansion':
            anchor=(plan.get('valuation_timing') or {}).get('anchor_date')
            fiscal=(plan.get('input_dates',{}).get('revenue') or {}).get('end_date')
            expected=(date.fromisoformat(anchor or fiscal).year if anchor or fiscal
                      else date.fromisoformat(plan['valuation_date']).year-1)
            _valid(r['base_year']==expected,'Align the first cohort to the valuation model')
            rows=expansion(r,base.get('explicit_forecast_years') or len(plan['scenarios']['base']['growth_rates']))
            first=next((v for v in rows if v['shortfall']>0),None)
            title=(f"Funded capacity falls short in {first['year']}" if first else
                   'Funded capacity covers the forecast at the assumed productivity')
            text=(f"Paid output in {unit}. Retirements come first. Each shortfall is measured separately. "
                  "Extra capacity is the number of mature units needed that year.\n\n"
                  "| Year | Target | Available | Shortfall | Extra capacity |\n|---|---:|---:|---:|---:|\n"
                  +'\n'.join(f"| {v['year']} | {v['target']:,.2f} | {v['capacity']:,.2f} | "
                              f"{v['shortfall']:,.2f} | {v['needed']:,} |" for v in rows))
        elif kind=='outside':
            x=outside(r,base,plan['scenarios']['base'].get('wacc'))
            title='The value of the outside earnings difference'
            text=(f"Assuming the earnings difference converts to cash, the effect per share is {currency} "
                  f"{x['expiry']:+,.2f} if it ends after the estimates, {x['explicit']:+,.2f} if the last annual "
                  f"difference persists through the forecast and {x['level']:+,.2f} if it lasts forever. "
                  "Capital spending, financing and dilution stay fixed.")
        else:
            x=funding(r,publications,plan['valuation_date'],base['diluted_shares'])
            _valid(all(v['source'] in refs for v in r['payments']),'Cite all changes to the same commitment')
            title='How much cash must reach the borrower'
            access='unfunded' if x['required_access'] is None or x['required_access']>1 else f"{x['required_access']:.1%}"
            text=(f"The latest balance supplied for this test, {currency} {x['outstanding']:,.0f} at {x['as_of']} sets the stress ceiling. "
                  f"Check for later payments or new commitments. The additional payment is {x['incremental']:,.0f}. After reserving for maturities "
                  f"and rollover, line capacity net of those needs is {x['unused']:,.0f}. Before using cash on hand "
                  f"the balance is {x['after_line']:+,.0f}. Required access to group cash is {access}. "
                  f"At the assumed access level the balance is {x['residual']:+,.0f}. Delayed recovery costs "
                  f"{currency} {x['timing_per_share']:,.3f} per diluted share. A complete loss instead costs "
                  f"{x['loss_per_share']:,.3f}. The two outcomes are alternatives.")
        out.append(dict(id='bridge-'+kind,title=title,text='\n\n'.join([basis,text,limit])))
    return out
