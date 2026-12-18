"""Compare contemporaneous public evidence and reprice the author's operating claims.

The evidence search proposes leads. The writer must explain the mechanism and
its limits. No availability, adoption, intention or economic result is inferred
from a keyword, a holding change or a contract face value.
"""
from __future__ import annotations

from datetime import date
import hashlib
import json
import math
import re

from . import competition_sources, memo_style, risk_review

# One common economic question per group of related exhibits. Select the
# relevant local units, cohort and channel for this issuer, never a ticker rule.
TOPICS = {
    'customer': (
        'Repeat demand and who chooses the supplier',
        r'retention|repeat (?:orders?|business)|renewal|switching|churn|transactions?|wallet share|reorders?',
        'Follow one purchase from payer to user. Separate price from units, renewals from new logos, order frequency '
        'from order size and one account from a representative cohort. Include the strongest customer-side evidence. '
        'Compare two periods with similar demand but different prices. Compute how much price or mix alone '
        'would erase apparent expense leverage. Test throughput per paid hour against a dated wage or cost index. '
        'Carry that cost path through the last forecast year. Compute the paid hours per unit that the budget '
        'implies and reprice at flat staffing where labor matters. State what remains unobservable.'),
    'economics': (
        'Contribution from an additional sale',
        r'unit cost|cost per|gross (?:margin|profit)|average (?:ticket|revenue)|incremental (?:margin|cost)|delivery costs?',
        'Rebuild one transaction for each important channel. Separate cannibalization, direct costs, step costs and '
        'supplier funding. Compare the next sale with the economics of the marginal competitor.'),
    'cohorts': (
        'The investment needed to replace and expand capacity',
        r'openings?|expansion|commissioning|utili[sz]ation|new facilit|capacity|construction|ramp.up',
        'Split maintenance from expansion, acquired from organic capacity, existing from new cohorts and owned from '
        'leased assets. Match expensed rent with cash investment. Show whether measuring returns on asset growth '
        'instead would reverse the conclusion. Reconcile units, productivity and capital through the final year. '
        'Price a one-period delay.'),
    'accounts': (
        'Reported profit and recurring cash',
        r'adjusted|non.?gaap|one.time|restructuring|settlement|refund|capitalized|impairment',
        'Reconcile reported, adjusted and cash economics. Restore costs that recur. Identify differences in '
        'tax, leases, currency, working capital, grants and investment timing.'),
    'management': (
        'What management promised and delivered',
        r'guidance|outlook|incentive|performance (?:goal|award|target)|compensation|succession|acquisition',
        'Compare original and revised targets with like-for-like outcomes on two dated disclosures. Evaluate key '
        'appointments, incentives, and returns on deals against the price paid. Separate per-unit and aggregate costs.'),
    'ownership': (
        'Whose capital is at risk',
        r'beneficial[ly ]|13[fdg]\b|form [45]\b|insider|exercise price|10b5.1|redemptions?|restricted stock|share repurchase',
        'Compare share counts and cash spent. Separate voluntary purchases and sales from grants, option exercises '
        'and tax withholding. Reconcile gifts by event date to the proxy. Distinguish voting authority from '
        'reported holdings. Check first disclosed holding, flow-adjusted changes and dated investor commentary. '
        'A filing date is not an investment date. Never infer conviction from a position alone.'),
    'outside': (
        'The earnings difference and the premium in the price',
        r'consensus|estimate[s]? for|price target|outperform|overweight|underweight|rating[s]? (?:of|on)|earnings per share|diluted eps',
        'Compare dated analyst ratings and estimates to the same metric, period and share count. Separate multiple '
        'change, earnings and distributions. Isolate the remaining bet after granting the outside forecast.'),
    'power': (
        'Changes in bargaining power',
        r'exclusive|alternative suppliers?|substitut|competitor|negotiat|pricing power|pilot|bundl|automation|artificial intelligence',
        'Find the strongest counterparty, alternative provider or entrant at another layer. What has it shipped, '
        'who can switch, who pays for the next order and how do those changes affect the years of excess returns?'),
    'funding': (
        'What the borrower can pay',
        r'commercial paper|revolv|credit facility|covenant|supplier financ|private credit|unsecured|guarantee|restricted cash',
        'Trace dated maturities, issue and issuer ratings, spread and priority to the borrower. Reserve common '
        'backstops once. Test earlier supplier payments, blocked transfers, buyback suspension and refinancing together. '
        'Pair lost access to opening cash with weaker operating receipts through the next maturity. Compare '
        'the earliest cash shortfall with the final balance. Use a dated funding calendar when timing matters.'),
    'obligations': (
        'Commitments, cancellations and permissions',
        r'commitments?|cancel[l]?ation|purchase obligations?|remaining performance|permit|regulat|tariff|legal proceedings|approval',
        'Reconcile committed costs and contract revenue to existing forecasts. What can be deferred, whose approval '
        'is missing, when can billing start, and how much loss would remain after recovery?'),
}

# These questions apply even where the physical unit or distribution model varies.
CORE = ('customer','economics','accounts','management','power','funding')

GUIDE = """For each economic question use the supplied leads only after checking context. Compare two dated
records or state what is missing. Separate disclosed facts from assumed stresses. Explain which forecast
changes and why, and identify a public observation that could reverse the judgment. A search result is a lead.
When a topic does not apply, give the economic reason. Use the terminology of this business. Keep the
decision short. Move evidence, alternative histories and secondary calculations to supporting studies."""

SPEC = """Return fieldwork as a JSON object with a record for every topic id. Each record is either
{gap: specific missing evidence or inapplicability, consequence: effect on the decision or bounded uncertainty}
or {title: finding in plain language, observation: explanation with inline [S#], challenge: contrary explanation
with a different [S#], implication: why the selected model case is relevant, case: exact counterfactual name,
changes_if: measurable public test}. Use single lines. A case is an illustration of exposure, not an automatic
change to the base. Support the observation or challenge with primary evidence. Include specific dated facts
and figures. Gaps in customer, economics, accounts, management, power or funding keep the review open. Do not invent a price, holder, transaction or peer."""

def _records(sources, cutoff, texts):
    timely, primary = risk_review._primary(sources, cutoff)
    outside = competition_sources.verified(sources, cutoff)
    for s in sources:
        sid = s['id']
        data = s.get('data')
        if sid not in timely or not isinstance(data, dict):
            continue
        stamp = (data.get('published_on') or (data.get('metadata') or {}).get('filingDate')
                 or s.get('published_on') or s.get('published_at'))
        if not isinstance(stamp, str):
            continue
        # An archive takes precedence over hand-picked excerpts, even when
        # an edited excerpt would be a better lexical match.
        if texts.get(sid):
            content = texts[sid]
        elif sid in outside:
            content = data.get('passage','')
        else:
            spans = data.get('excerpts')
            if not isinstance(spans, list):
                spans = [dict(text=data.get('excerpt',''))]
            content = '\n'.join(r['text'] for r in spans if isinstance(r,dict) and isinstance(r.get('text'),str))
        if not content:
            continue
        yield sid, stamp[:10], sid in primary or sid in outside, ' '.join(content.split())


def leads(sources, cutoff, texts=None):
    """Two different publication dates when possible. Keep space for earlier guidance."""
    groups = {key: [] for key in TOPICS}
    patterns = {key: re.compile(item[1],re.I) for key,item in TOPICS.items()}
    for sid, stamp, first, content in _records(sources, cutoff, texts or {}):
        for key,pattern in patterns.items():
            best = None
            for match in pattern.finditer(content):
                start=max(0, match.start()-110)
                passage=content[start:match.end()+155]
                score = (2 if re.search(r'\d(?:[,.]\d+)?(?:%| million| billion| basis points)',passage) else 0)
                score += bool(re.search(r'\b(?:declin\w*|increas\w*|fell|rose|decreas\w*|improv\w*|cut|raised)\b',passage,re.I))
                if best is None or score>best[0]:
                    best = (score,passage)
                if score==3:
                    break
            if best:
                groups[key].append((first, stamp, best[0], sid, best[1]))
    out={}
    for key, rows in groups.items():
        selected=[]
        if rows:
            a=max(rows)
            selected.append(a)
            other=[r for r in rows if r[1]!=a[1] and r[4]!=a[4]]
            if other:
                selected.append(max(other,key=lambda r:(r[0],r[2],-date.fromisoformat(r[1]).toordinal())))
        out[key]=[dict(source=sid, published=stamp, text=x, primary_or_counterparty=primary)
                  for primary,stamp,_,sid,x in selected]
    return out


def context(index):
    return GUIDE+'\n'+json.dumps({k:dict(question=v[2],leads=index.get(k,[]))
                                  for k,v in TOPICS.items()},ensure_ascii=False)


def _line(x, length=20):
    if (not isinstance(x,str) or not length <= len(x.strip()) <= 1800 or not x.isprintable()
            or re.search(r'[\x60<>|#]|\]\s*\(|https?://|^[-*]',x)):
        raise ValueError('Use visible single-line analysis with inline source IDs')
    return x.strip()


def _number(x):
    if type(x) not in (int,float) or not math.isfinite(x):
        raise ValueError('Missing financial input')
    return x


def comparison(base, case, currency):
    """Break the valuation change into explicit cash, continuing value and residual bridge."""
    shares=_number(base['diluted_shares'])
    if shares<=0 or _number(case['diluted_shares'])!=shares:
        raise ValueError('Use the same positive diluted share count')
    left, right = (_number(row['per_share_value']) for row in (base,case))
    cash, continuing = [(_number(case[k])-_number(base[k]))/shares
                        for k in ('pv_forecast_fcff','pv_terminal_value')]
    remainder=right-left-cash-continuing
    a,b=base['cashflows'],case['cashflows']
    if len(a)!=len(b) or not a:
        raise ValueError('Mismatched case schedules')
    i=next((i for i,(x,y) in enumerate(zip(a,b)) if any(x.get(k)!=y.get(k) for k in
            ('revenue','ebit','net_reinvestment','fcff','discount_rate','discount_factor'))),None)
    change=''
    if i is not None:
        x,y=a[i],b[i]
        if x['year']!=y['year']:
            raise ValueError('Mismatched periods')
        change=(f" In forecast year {x['year']}, operating profit changes by {currency} "
                f"{(y['ebit']-x['ebit'])/1e6:+,.2f}m, cash tax by "
                f"{((y['ebit']-y['nopat'])-(x['ebit']-x['nopat']))/1e6:+,.2f}m, cash to the firm by "
                f"{(y['fcff']-x['fcff'])/1e6:+,.2f}m and investment by "
                f"{currency} {(y['net_reinvestment']-x['net_reinvestment'])/1e6:+,.2f}m.")
    return (f"Value moves from {currency} {left:,.2f} to {right:,.2f} a share. The forecast accounts for "
            f"{cash:+,.2f} and continuing value for {continuing:+,.2f}."
            + (f" The equity bridge adds {remainder:+,.2f}." if abs(remainder)>.005 else '') + change)


def compile_topics(answers, sources, plan, result):
    """Render independently checkable author analysis. Missing evidence stays explicit."""
    if not isinstance(answers,dict) or set(answers)!=set(TOPICS):
        raise ValueError('Resolve each economic question or disclose a specific gap')
    timely, primary = risk_review._primary(sources,plan['valuation_date'])
    primary |= set(competition_sources.verified(sources,plan['valuation_date']))
    by_id = {s['id']:s for s in sources}
    dated={sid for sid,s in by_id.items() if sid in timely and str(s.get('url','')).startswith('https://')
           and s.get('kind') not in ('search_excerpt','user_evidence') and
           (s.get('published_on') or s.get('published_at') or (isinstance(s.get('data'),dict) and
            (s['data'].get('published_on') or (isinstance(s['data'].get('metadata'),dict) and
             s['data']['metadata'].get('filingDate')))))}
    studies, gaps, used = [], [], set()
    for key, (name,_,_) in TOPICS.items():
        row=answers[key]
        if not isinstance(row,dict):
            raise ValueError('Invalid research response')
        if set(row)=={'gap','consequence'}:
            gaps.append(f"**{name}.** {_line(row['gap'])} {_line(row['consequence'])}")
            continue
        if set(row)!={'title','observation','challenge','implication','case','changes_if'}:
            raise ValueError('Incomplete research response')
        title=_line(row['title'],8)
        if '?' in title or '[' in title or len(title)>150:
            raise ValueError('A study title must state a finding')
        passages=[_line(row[k]) for k in ('observation','challenge','implication','changes_if')]
        if any(p.casefold() in used for p in passages) or len(set(p.casefold() for p in passages))!=4:
            raise ValueError('Repeated research conclusion')
        used.update(p.casefold() for p in passages)
        refs=[set(re.findall(r'\[(S[1-9]\d*)\]',p)) for p in passages]
        first,second=refs[:2]
        if (not first or not second or not (first|second)&primary or not set.union(*refs)<=dated or
                not any(a!=b and by_id[a].get('url')!=by_id[b].get('url') for a in first for b in second)):
            raise ValueError('Require two different disclosures and a primary record')
        from .memo_standard import _measured
        if not _measured(passages[0]) or not _measured(passages[-1]):
            raise ValueError('Give a measured observation and a measurable disproof')
        case=row['case']
        if math.isclose(result['counterfactuals'][case]['per_share_value'],result['scenarios']['base']['per_share_value']):
            raise ValueError('No changed economics in linked case')
        effect=comparison(result['scenarios']['base'],result['counterfactuals'][case],result['currency'])
        studies.append(dict(id='field-'+key,title=title,
                            text='\n\n'.join(passages[:3]+[effect,passages[-1]])))
    return studies, gaps


def _revenue_refs(plan):
    ids=plan.get('source_refs',{}).get('revenue',[])
    return {ids} if isinstance(ids,str) else set(ids)


def facts(folder, plan, sources):
    """Only the matching, canonical SEC archive can extend the selected observations."""
    from . import inputs, research
    rows=[s for s in sources if s.get('kind')=='sec_facts' and s.get('source_tier')=='regulatory_primary'
          and s.get('id') in _revenue_refs(plan)]
    if len(rows)!=1:
        return None, None
    source=rows[0]
    sid=source['id']
    name='sources_raw/'+sid+'.json'
    if not re.fullmatch(r'S[1-9]\d*',sid) or str(source.get('archive','')).replace('\\','/')!=name:
        return None, None
    path=folder/name
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError('Linked Companyfacts archive')
    if not path.is_file():
        return None, None
    if path.stat().st_size>research.MAX_DOCUMENT_BYTES:
        raise ValueError('Oversize Companyfacts archive')
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=source.get('archive_sha256'):
        raise ValueError('Companyfacts archive changed')
    payload=json.loads(raw)
    canonical=json.dumps(payload,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    cik=inputs._cik(source['data']['metadata']['cik'])
    if (not cik or inputs._cik(payload['cik'])!=cik
            or source.get('url')!=f'https://data.sec.gov/api/xbrl/companyfacts/CIK{int(cik):010d}.json'
            or hashlib.sha256(canonical).hexdigest()!=source['data'].get('canonical_payload_sha256')):
        raise ValueError('Mismatched Companyfacts issuer or receipt')
    return name, payload


def _isolate_operations(plan, others):
    """Decompose joint moves without assigning their interaction to either driver."""
    from . import valuation
    import copy
    materialized,_,_ = valuation.materialize(copy.deepcopy(plan))
    actuals,definitions,_ = valuation._validated(materialized)
    base = definitions['base']
    tests = {}
    for key,case in others.items():
        inputs = case.get('effective_inputs',{})
        fields = ('growth_rates','ebit_margins')
        if not all(k in inputs and len(inputs[k])==len(base[k]) and
                   any(not math.isclose(a,b,abs_tol=1e-9) for a,b in zip(inputs[k],base[k])) for k in fields):
            continue
        def price(*keys):
            trial = dict(base,**{k:inputs[k] for k in keys})
            return _number(valuation._project(actuals,trial)['per_share_value'])
        try:
            sales,margin,joint = price(fields[0]),price(fields[1]),price(*fields)
            tests[key] = dict(sales=sales,margin=margin,joint=joint,other=case['per_share_value']-joint)
        except (ValueError,ArithmeticError):
            tests[key] = None
    return tests


def casebook(plan, result, sources):
    """Keep small tests and zero-weight paths even when only the top three lead."""
    base=result['scenarios']['base']
    others=result.get('counterfactuals') or {}
    if not others:
        return None
    from . import valuation, report_eval
    try:
        replay=valuation.evaluate(plan)
    except (ValueError,KeyError,IndexError,AttributeError,TypeError,ArithmeticError):
        return None
    if not all(report_eval._matches(result.get(k),replay.get(k)) for k in ('scenarios','counterfactuals','monitoring','currency','valuation_date')):
        return None
    timely, primary=risk_review._primary(sources,plan['valuation_date'])
    refs=sorted(_revenue_refs(plan) & primary)
    if not refs:
        return None
    lines=[f"Figures in {result['currency']} per diluted share. Each test starts from the same base "
           f"of {base['per_share_value']:,.2f}, with sales anchored to "+' '.join('['+s+']' for s in refs)+
           '. Forecast cash and continuing value are discounted to the same date. Related changes can overlap.']
    rows=['| Test | Value | Change | Forecast | Later years | Other claims and rounding |',
          '|---|---:|---:|---:|---:|---:|']
    isolated = _isolate_operations(plan,others)
    bridge = ['| Test | Sales path alone | Margin path alone | Both paths | Other changes |',
              '|---|---:|---:|---:|---:|']
    for key,case in sorted(others.items(), key=lambda x:-abs(x[1]['per_share_value']-base['per_share_value'])):
        if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_. -]{0,119}',key):
            raise ValueError('Invalid case label')
        shares=_number(base['diluted_shares'])
        if shares<=0 or _number(case['diluted_shares'])!=shares:
            raise ValueError('Unmatched share counts')
        cash,later=[(_number(case[k])-_number(base[k]))/shares for k in ('pv_forecast_fcff','pv_terminal_value')]
        value=_number(case['per_share_value'])
        change=value-_number(base['per_share_value'])
        label=memo_style.dispute_name(key,result)
        if key in isolated:
            test=isolated[key]
            if test:
                prices = ' | '.join(memo_style.fixed(test[k],2,commas=True) for k in ('sales','margin','joint'))
                bridge.append(f"| {label} | {prices} | {memo_style.fixed(test['other'],2,signed=True)} |")
            else:
                bridge.append(f'| {label} | Unresolved | Unresolved | Unresolved | Unresolved |')
        deltas = ' | '.join(memo_style.fixed(v,2,commas=True,signed=True) for v in (change,cash,later,change-cash-later))
        rows.append(f'| {label} | {memo_style.fixed(value,2,commas=True)} | {deltas} |')
        for item in result.get('monitoring',[]):
            if item.get('counterfactual')==key:
                ids=item.get('source_refs',[])
                refs=sorted(set([ids] if isinstance(ids,str) else ids)&timely)
                if refs and item.get('threshold') and item.get('review_by'):
                    raw=' '.join(item['threshold'].split())
                    raw=raw.replace('>=','≥').replace('<=','≤').replace('<','less than ').replace('>','more than ')
                    try:
                        test=_line(raw,1)
                    except ValueError:
                        continue
                    day=date.fromisoformat(item['review_by'])
                    role='Strategic test' if item.get('name','').startswith('strategy_') else 'Review signal'
                    lines.append(f"**{role} · {label.capitalize()} · {day}.** {test} "+' '.join('['+s+']' for s in refs))
    if len(lines)>1:
        lines.insert(1,'A signal prompts a review. Adopting a different forecast also requires evidence of the economic cause. '
                        'Tests linked to the same case share a single value effect.')
    lines.insert(1,'\n'.join(rows))
    if len(bridge)>2:
        lines[2:2]=['**Separating sales growth from operating margin.** The first three columns of numbers are '
                    'values per share. Each changes only the indicated paths, holding all other base assumptions '
                    'fixed. Faster sales also require investment. The two effects can interact. The final column '
                    'is the difference between the full test and the two paths together.', '\n'.join(bridge)]
    return dict(id='model-cases',title='Which assumptions move the forecast and which change later cash flows',
                text='\n\n'.join(lines))


def automatic(folder, plan, result, sources, owner=None, gaps=None):
    from . import cash_record, investment_studies, operating_history
    name, raw=facts(folder,plan,sources)
    studies=investment_studies.studies(plan,result,sources,owner=owner,raw_facts=raw,gaps=gaps)
    for row in (cash_record.study(plan,result,sources,raw_facts=raw),
                operating_history.study(plan,result,sources,raw_facts=raw), casebook(plan,result,sources)):
        if row:
            studies.append(row)
    return studies, name


def assemble(folder, plan, result, sources, record, supplied):
    withheld=[] if 'market_price' in plan else None
    automatic_rows, archive=automatic(folder,plan,result,sources,record.get('owner'),withheld)
    if 'open_at_build' in record:
        from .owner_evidence import hold_prices
        for row in automatic_rows:
            row['text'] = hold_prices(row['text'])
    responses=record.get('fieldwork')
    field,gaps=compile_topics(responses,sources,plan,result) if responses is not None else ([],[])
    gaps.extend(withheld or [])
    if 'operating_checks' in record:
        from . import operating_checks
        field.extend(operating_checks.studies(plan,result,sources,record['operating_checks']))
    if 'activity' in record:
        from . import owner_activity
        activity=owner_activity.study(plan,result,sources,record['activity'])
        if activity:
            field.append(activity)
        elif record['activity']:
            raise ValueError('No primary evidence for ownership test')
    # Never let a hand chapter silently replace an analytical calculation.
    rows=list(supplied or [])+field+automatic_rows
    return rows, dict(archive=archive, generated=[r['id'] for r in field+automatic_rows],
                      gaps=gaps, version=1)


def verify(folder, body, plan, result, sources, record):
    """Rebuild generated content independently of the saved chapter manifest."""
    from . import complete_edition as ce
    try:
        rebuilt,receipt=assemble(folder,plan,result,sources,record,None)
        if receipt!=record['research'] or not rebuilt:
            return False
        suffix, manifest=ce.attach('',rebuilt)
        entries=record['studies']['studies']
        return (body.endswith(suffix.split(ce.HEADER,1)[1]) and
                entries[-len(rebuilt):]==manifest['studies'] and
                all(body.count(gap)==1 for gap in receipt['gaps']))
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, ArithmeticError):
        return False


def write_notebook(folder, plan, result, sources):
    """Offer free analysis on native runs without ever changing an approved manuscript."""
    import os
    from tempfile import NamedTemporaryFile
    from . import complete_edition
    target=folder/'research-studies.md'
    if target.is_symlink():
        raise ValueError('Do not write through linked research files')
    # Legacy packages can omit the quote, cash-flow schedule or canonical
    # archive. Never present an unsupported reconstruction as finished.
    try:
        studies,_=automatic(folder,plan,result,sources)
        intro=('# Operating evidence and valuation tests\n\n'
               'Supplementary analysis for independent review. Source numbers refer to sources.json. '
               'Quoted returns and model scenarios remain conditional.')
        if not studies:
            raise ValueError('Insufficient evidence')
        body,manifest=complete_edition.attach(intro,studies)
        if not complete_edition.verify(body,manifest):
            raise ValueError('Cannot verify reconstructed studies')
    except (ValueError,KeyError,TypeError,AttributeError,ArithmeticError,IndexError):
        body=('# Operating evidence unavailable\n\nCheck the issuer, model, quote date and source archives. '
              'No supplemental analysis could be verified.\n')
    with NamedTemporaryFile(dir=folder, mode='w',encoding='utf-8',delete=False) as stream:
        stream.write(body)
    os.replace(stream.name,target)
