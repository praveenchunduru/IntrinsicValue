"""Recalculate transaction, growth, external estimate and funding bridges.

Only dated inputs with declared assumptions may enter. A stress test never
updates the base, assigns a probability or silently combines overlapping risks.
"""
from __future__ import annotations

from calendar import month_abbr, month_name
from datetime import date
from decimal import Decimal
import hashlib
import math
from pathlib import Path
import re

from . import owner_scenarios, risk_review

SPEC="""Supply operating_checks for supported calculations. Use full model currency units and fractions,
never millions, percentages or shorthand. Include only applicable entries. Each needs basis (single line
with [S#] and dates distinguishing facts and assumptions), limit (single line stating what is unknown or
could reverse the result), plus these fields:
transaction {unit,price,variable_cost,existing_service,new_service,investment,annual_units,displaced,
tax,required_return,life_years,salvage}. Cost, price and displaced contribution per unit, total expansion
investment, whole useful life in years and after-tax disposal proceeds at expiry (zero if none).
Exclude depreciation from unit cash costs. The annual capital charge recovers the investment.
expansion {unit,installed,retired,productivity,base_year,years}. Supply one row for every explicit year
after base_year: {year,target,committed,opening_fraction}. Installed is qualified capacity at the start,
retired an annual count, committed counts new units each year, opening_fraction is their first-year output
relative to maturity. Target is units of paid output and productivity annual output per capacity unit.
outside {after_tax_gaps}, a vector starting in the first model year of external minus modeled after-tax
income in matched currency, with capital, financing and dilution fixed. Zero for a known unchanged period.
funding {cash,accessible,line,drawn,letters,rollover,maturities,operating_cash,supplier_call,embedded,
payments,discount_rate,delay_years,amendment_check}. Assume zero discretionary repurchases. Line is committed total.
Use each distinct claim once. Payments is the history of ONE commitment, each {as_of,source,remaining},
never the sum of different snapshots. Include later amendments. Use latest remaining balance as an adverse
ceiling only. Match remaining to one current commitment amount with explicit model currency in the
archived source. Cite each balance in basis. Avoid ambiguous amounts and comparative clauses.
amendment_check {through,no_change} records the review through the valuation date. For each cited source
and subsequent primary filing without a balance, no_change maps its S# to an exact statement that the
commitment is unchanged. Use {} when every source contributes a balance. Silence leaves the test open.
Embedded is the part already in cash forecast. Accessible is fraction available to the borrower.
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
    # Preserve the legacy arithmetic for replay. The evidence gate below
    # withholds acceptance until the useful life is supplied.
    charge=rate*budget
    if 'life_years' in r or 'salvage' in r:
        life=r.get('life_years')
        _valid(type(life) is int and life>0,'Specify a positive whole number of operating years')
        salvage=_n(r.get('salvage',0))
        _valid(salvage<=budget,'Check net salvage against the initial investment')
        # Level annual payments plus the disposal proceeds have PV = budget.
        annuity=-math.expm1(-life*math.log1p(rate))/rate
        charge=(budget-salvage)/annuity+salvage*rate
    return dict(existing=old,new=new,annual_profit=_n(unit*count,signed=True),
                hurdle=_n(charge),required_units=math.ceil(charge/unit) if unit>0 else None)


def expansion(r, horizon):
    """Project capacity from the supplied installation and retirement assumptions."""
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


def _publications(sources,cutoff):
    _, primary=risk_review._primary(sources,cutoff)
    publications={}
    for s in sources:
        if s['id'] not in primary:
            continue
        data=s['data'] if isinstance(s.get('data'),dict) else {}
        metadata=data.get('metadata') or {}
        stamps=[str(d)[:10] for d in (data.get('published_on'),data.get('published_at'),
                metadata.get('filingDate'),metadata.get('acceptanceDateTime'),
                s.get('published_on'),s.get('published_at')) if d]
        if stamps:
            publications[s['id']]=max(stamps)
    return publications


def _archive(source,folder):
    """The hashed native filing is also the only permissible edition copy."""
    from . import research
    sid=source['id']
    name=str(source.get('archive','')).replace('\\','/')
    _valid(re.fullmatch(r'S[1-9]\d*',sid) and
           name in (f"sources_raw/{sid}.{ext}" for ext in ('html','htm','txt')),
           'Check the filing archive reference')
    path=Path(folder)/name
    _valid(not path.is_symlink() and not path.parent.is_symlink() and path.is_file()
           and path.stat().st_size<=research.MAX_DOCUMENT_BYTES,'Missing or unsafe filing archive')
    raw=path.read_bytes()
    _valid(hashlib.sha256(raw).hexdigest()==source.get('archive_sha256'),'Filing archive checksum mismatch')
    return name,raw


def copy_archives(checks,sources,folder,tmp):
    """Copy only public filings used for balances or explicit no-change evidence."""
    from . import strategy
    if not checks or 'funding' not in checks:
        return
    row=checks['funding']
    ids={p['source'] for p in row['payments']}
    ids.update((row.get('amendment_check') or {}).get('no_change',{}))
    cited=set(re.findall(r'\[(S[1-9]\d*)\]',_line(row['basis'])))
    by_id={s['id']:s for s in sources}
    _valid(len(by_id)==len(sources) and ids<=cited & strategy.source_ids(sources),
           'Require unambiguous cited primary records for commitment evidence')
    for sid in sorted(ids):
        source=by_id[sid]
        if 'archive' not in source and 'archive_sha256' not in source:
            continue
        name,raw=_archive(source,folder)
        dest=Path(tmp)/name
        _valid(not dest.parent.is_symlink() and not dest.is_symlink(),'Unsafe filing destination')
        dest.parent.mkdir(exist_ok=True)
        if dest.exists():
            _valid(dest.is_file() and dest.stat().st_size==len(raw) and dest.read_bytes()==raw,
                   'A different filing already exists in the edition')
        else:
            with dest.open('xb') as handle:
                handle.write(raw)


def _disclosure(source,folder):
    """Read only the cited document. Titles, analyst notes and metadata are not evidence."""
    if folder is not None and ('archive' in source or 'archive_sha256' in source):
        from . import research
        name,raw=_archive(source,folder)
        text=raw.decode('utf-8')
        return text if name.endswith('.txt') else research.html_to_text(text)
    data=source.get('data')
    if isinstance(data,str):
        return data
    parts=[data.get('text'),data.get('excerpt')]
    parts.extend(item.get('text') if isinstance(item,dict) else item for item in data.get('excerpts',[]))
    return '. '.join(part for part in parts if isinstance(part,str))


_COMMITMENT=re.compile(r'\b(?:commitments?|(?:purchase|contractual|supplier|payment) obligations?)\b',re.I)
_UNCHANGED=re.compile(r'\b(?:unchanged|no (?:material )?(?:changes?|amendments?)|'
                      r'(?:has|have|did) not (?:change[ds]?|amend))\b',re.I)
_SCALES={'k':3,'thousand':3,'m':6,'mn':6,'million':6,'b':9,'bn':9,'billion':9,'tn':12,'trillion':12}
_SYMBOLS={'$':'USD','US$':'USD','£':'GBP','€':'EUR','¥':'JPY','₹':'INR','C$':'CAD','A$':'AUD'}
_CODES=r'USD|CAD|EUR|GBP|JPY|AUD|INR|CHF|HKD|CNY|TWD|BRL|MXN|KRW'
_MONEY=re.compile(r'(?<![\w.,$-])(?P<currency>US\$|C\$|A\$|[$€£¥₹]|'+_CODES+r')?\s*'
                  r'(?P<number>\d{1,3}(?:,\d{3})+|\d+)(?P<decimal>\.\d+)?'
                  r'(?:\s*(?P<scale>thousand|million|billion|trillion|mn|bn|tn|[kmb]))?'
                  r'(?!\w|[.,]\d)',re.I)
_STALE=re.compile(r'\b(?:previously|formerly|originally|historical|prior|superseded|'
                  r'no longer|replaced by)\b|\bfrom\s+[$€£¥₹\d]',re.I)
_MONTHS={name.lower():i for names in (month_abbr,month_name)
         for i,name in enumerate(names) if i}
_WRITTEN_DATE=re.compile(r'\b('+'|'.join(_MONTHS)+r')\.?\s+(?:(\d{1,2}),?\s+)?(\d{4})\b',re.I)


def _same_period(clause,as_of,report_date):
    """A date in a comparative disclosure takes precedence over its filing's period."""
    day=date.fromisoformat(as_of)
    years=re.findall(r'(?<!\d)(?:19|20)\d\d(?!\d)',clause)
    if any(int(y)!=day.year for y in years):
        return False
    for month,number,year in _WRITTEN_DATE.findall(clause):
        if _MONTHS[month.lower()]!=day.month or (number and int(number)!=day.day):
            return False
    for stamp in re.findall(r'\b\d{4}-\d\d-\d\d\b',clause):
        if stamp!=as_of:
            return False
    for month,number,year in re.findall(r'\b(\d{1,2})/(\d{1,2})/(\d{4})\b',clause):
        if (int(month),int(number))!=(day.month,day.day):
            return False
    if any(int(q)!=(day.month-1)//3+1 for q in re.findall(r'\bQ([1-4])\b',clause,re.I)):
        return False
    return bool(years) or not report_date or report_date==as_of


def _supports_balance(text,payment,currency,report_date):
    """Withhold an ambiguous comparison or a figure tied to another period or unit."""
    target=Decimal(str(payment['remaining']))
    for clause in re.split(r'(?<=[.!?;])\s+',text):
        if not _COMMITMENT.search(clause) or _STALE.search(clause):
            continue
        amounts=[m for m in _MONEY.finditer(clause) if m['currency'] or m['scale']]
        if len(amounts)!=1:
            continue
        match,=amounts
        unit=(match['currency'] or '').upper()
        if not unit or _SYMBOLS.get(unit,unit)!=currency:
            continue
        if re.match(r'\s*(?:%|shares\b|units\b)',clause[match.end():],re.I):
            continue
        # Keep the amount and the commitment label on the same side of a
        # clause boundary. Exclude the amount from the calendar-year test.
        masked=clause[:match.start()]+' AMOUNT '+clause[match.end():]
        if any(code.upper()!=currency for code in re.findall(r'\b(?:'+_CODES+r')\b',masked,re.I)):
            continue
        parts=re.split(r',|\b(?:and|or|but|whereas|while)\b',masked,flags=re.I)
        if not any(' AMOUNT ' in part and _COMMITMENT.search(part) for part in parts):
            continue
        scale=(match['scale'] or '').lower()
        value=Decimal(match['number'].replace(',','')+(match['decimal'] or ''))
        if (value.scaleb(_SCALES.get(scale,0))==target
                and _same_period(masked,payment['as_of'],report_date)):
            return True
    return False


def _funding_issues(row,sources,cutoff,folder,currency):
    publications=_publications(sources,cutoff)
    balances=funding(row,publications,cutoff,1)
    by_id={s['id']:s for s in sources}
    refs=set(re.findall(r'\[(S[1-9]\d*)\]',_line(row['basis'])))
    review=row.get('amendment_check') or {}
    problems=[]
    if review.get('through')!=cutoff:
        problems.append('Record the commitment amendment check through the valuation date.')
    unchanged=review.get('no_change',{})
    _valid(isinstance(unchanged,dict),'Use source IDs and unchanged passages in the amendment check')
    paid={p['source'] for p in row['payments']}
    for sid in sorted(paid|unchanged.keys()):
        if sid not in refs or sid not in publications or sid in paid and sid in unchanged:
            problems.append(f'Check the dated citation and balance status for {sid}.')
            continue
        try:
            text=' '.join(_disclosure(by_id[sid],folder).split())
        except (OSError,ValueError,TypeError,AttributeError):
            problems.append(f'Cannot verify the archived commitment evidence for {sid}.')
            continue
        if sid in unchanged:
            passage=' '.join(_line(unchanged[sid]).split())
            if passage not in text or not _COMMITMENT.search(passage) or not _UNCHANGED.search(passage):
                problems.append(f'No matching statement of an unchanged commitment in {sid}.')
        else:
            data=by_id[sid].get('data')
            data=data if isinstance(data,dict) else {}
            period=data.get('period_ended') or (data.get('metadata') or {}).get('reportDate')
            for p in row['payments']:
                if p['source']==sid and not _supports_balance(text,p,currency,period):
                    problems.append(f"Commitment balance on {p['as_of']} does not match {sid}.")
    later={sid for sid,stamp in publications.items() if stamp>balances['as_of']
           and by_id[sid].get('kind') in ('sec_filing','filing_supplement','issuer_release')}
    for sid in sorted((refs|later)-paid-unchanged.keys()):
        problems.append(f'Check {sid} for an amended balance or an explicit unchanged commitment.')
    # Equal amounts may represent separate obligations. Require review
    # before counting the same exposure in multiple cash outflows.
    claims={key:row[key] for key in ('maturities','rollover','supplier_call')}
    claims['commitment']=balances['incremental']
    seen={}
    for key,value in claims.items():
        if value and value in seen:
            problems.append(f'Check possible double counting between {seen[value]} and {key}.')
        seen[value]=key
    return problems


def issues(checks,sources,cutoff,*,folder=None,currency='USD'):
    """Return acceptance issues independently of replaying legacy calculations."""
    problems=[]
    if not isinstance(checks,dict):
        return ['Malformed operating checks.']
    if 'transaction' in checks:
        try:
            transaction(checks['transaction'])
            if 'life_years' not in checks['transaction']:
                problems.append('Supply the asset life to recover investment in the capital charge.')
        except (ValueError,KeyError,TypeError,AttributeError,ArithmeticError):
            problems.append('Check useful life, net salvage and operating inputs.')
    if 'funding' in checks:
        try:
            problems.extend(_funding_issues(checks['funding'],sources,cutoff,folder,currency))
        except (ValueError,KeyError,TypeError,AttributeError,ArithmeticError):
            problems.append('Reconcile commitment evidence, payment dates and cash needs.')
    return problems


def studies(plan,result,sources,checks):
    publications=_publications(sources,plan['valuation_date'])
    currency=plan['currency']
    base=result['scenarios']['base']
    allowed={'transaction','funding','outside','expansion'}
    _valid(isinstance(checks,dict) and checks and set(checks)<=allowed,'Unknown or empty operating test')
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
            if 'life_years' in r:
                text+=(f" The annual charge recovers {currency} {r['investment']:,.0f} over "
                       f"{r['life_years']} years at {r['required_return']:.2%}, with after-tax salvage of "
                       f"{currency} {r.get('salvage',0):,.0f} at expiry. Unit costs exclude depreciation.")
        elif kind=='expansion':
            anchor=(plan.get('valuation_timing') or {}).get('anchor_date')
            fiscal=(plan.get('input_dates',{}).get('revenue') or {}).get('end_date')
            expected=(date.fromisoformat(anchor or fiscal).year if anchor or fiscal
                      else date.fromisoformat(plan['valuation_date']).year-1)
            _valid(r['base_year']==expected,'Align the first cohort to the valuation model')
            rows=expansion(r,base.get('explicit_forecast_years') or len(plan['scenarios']['base']['growth_rates']))
            first=next((v for v in rows if v['shortfall']>0),None)
            title=(f"Assumed capacity falls short in {first['year']}" if first else
                   'Assumed capacity covers the forecast at the stated productivity')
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
            if 'amendment_check' in r:
                review=r['amendment_check']
                through=date.fromisoformat(review['through'])
                text+=f" The amendment review runs through {through}."
                for sid,passage in sorted(review.get('no_change',{}).items()):
                    _valid(sid in refs,'Cite the unchanged commitment in the funding basis')
                    text+=f" “{_line(passage)}” [{sid}]"
        out.append(dict(id='bridge-'+kind,title=title,text='\n\n'.join([basis,text,limit])))
    return out
