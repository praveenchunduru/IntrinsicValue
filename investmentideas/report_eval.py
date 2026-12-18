"""Independent, offline acceptance checks on a frozen research package.

An exact calculation is necessary but cannot approve the investment argument.
Use a separate, blind reviewer for the evidence rubric. Never writes a run.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import date
import hashlib
import json
import math
from pathlib import Path
import re
import unicodedata

from . import strategy, strategy_effects
from .edition_format import requires_owner_link
from .memo_standard import audit, manuscript_text

FAMILIES = {
    'operating': 'Operating company. Check maintenance investment, tax and net operating assets.',
    'bank': 'Bank. Underwrite loan cohorts, deposits, regulatory capital and distributable common equity.',
    'insurance': 'Insurer. Test underwriting reserves, float, capital requirements and subsidiary distributions.',
    'reit': 'Property. Use asset NAV, lease rolls, recurring capex, leverage and AFFO.',
    'commodity': 'Resource producer. Use reserves, cost curves, sustaining capital and cycle-normal prices.',
    'biotech': 'Development portfolio. Use milestone probabilities, cash runway, financing and dilution.',
    'holding': 'Holding company. Use look-through NAV, trapped cash, taxes and parent liabilities.',
    'distress': 'Distressed equity. Model liquidity runway, refinancing, claim priority and recovery.',
    'unclassified': 'Analyst must select and justify the business model.',
}
FILES = ('memo.md','report.md','assumptions.json','valuation.json','sources.json','review-status.json','selection.json','report-checks.json')
FILES += ('standard.json','thesis.json','opposition.json','run-identity.json','supply-evidence.txt')
REPORT_FILES = ('report-ledger.json','report-sources.json')


def criteria():
    rows = json.loads(Path(__file__).with_name('research_criteria.json').read_text(encoding='utf-8'))
    seen = set()
    for r in rows:
        if (set(r) != {'id','domain','question','pass','trap','critical'} or r['id'] in seen
                or not all(isinstance(r[k],str) and r[k].strip() for k in ('id','domain','question','pass','trap'))
                or type(r['critical']) is not bool):
            raise ValueError('Invalid or duplicate research criterion')
        seen.add(r['id'])
    if not rows:
        raise ValueError('Empty rubric')
    return rows


def _hash(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def reviewer_id(name):
    """Ignore formatting controls, composition, case and spacing in a reviewer identity."""
    if not isinstance(name, str):
        return ''
    # Variation selectors and the combining grapheme joiner can be invisible
    # without belonging to Cf. Keep visible accents and ordinary word breaks.
    plain=re.sub('[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u3164\ufe00-\ufe0f'
                 '\uffa0\ufff0-\ufff8\U000e0000-\U000e0fff]', '', name)
    plain=''.join(c for c in plain if c.isspace() or unicodedata.category(c) not in ('Cf','Cc','Cs'))
    return ' '.join(unicodedata.normalize('NFKC',plain).casefold().split())


def _open_review(review):
    if not isinstance(review,dict) or review.get('verdict') != 'pass':
        return True
    for key in ('findings','computed_text_findings'):
        fields = review.get(key, [])
        if not isinstance(fields,list) or any(not isinstance(f,dict) or
                reviewer_id(f.get('severity')) in ('blocker','major') for f in fields):
            return True
    return False


def _run_review(folder):
    """Read only review and strategy decisions from native runs. Never export session data."""
    state = load(folder, 'state.json', {})
    report = state.get('report') or {}
    decisions = {k: state[k] for k in ('ticker','strategy_selection', 'quality_status', 'report_final', 'complete')
                 if k in state}
    if not isinstance(report,dict):
        decisions['report_open']=True
        report={}
    if report:
        decisions['report'] = {k: report[k] for k in ('status', 'final', 'open_findings') if k in report}
    # Older findings may have been resolved in a later iteration. A stale
    # summary must not conceal the latest review's outstanding findings.
    for key, history in (('memo_open',state.get('review_history')), ('report_open',report.get('reviews'))):
        if history:
            decisions[key]=not isinstance(history,list) or _open_review(history[-1])
    # Invalidations win even when an interrupted save left a previous pass in
    # the history. Do not carry the notes, hashes or revision into the export.
    if (state.get('review_invalidated') or state.get('artifact_blocked_observed_hashes')
            or state.get('pending_revision') or
            state.get('external_notes_digest')!=state.get('external_notes_reviewed_digest')):
        decisions['memo_open']=True
    return decisions


def snapshot(folder, family, manuscript):
    folder = Path(folder)
    receipt=folder/'supply-evidence.txt'
    if receipt.is_symlink():
        raise ValueError('Use a local supply receipt without links')
    if receipt.is_file():
        from . import research
        if receipt.stat().st_size>research.MAX_DOCUMENT_BYTES:
            raise ValueError('Supply receipt exceeds the archive size limit')
    extras = ('annual-comparisons.json','memo.html','owner.json','analyst.json','forecast-ledger.json','input-map.json','report.html')
    if any((folder / name).is_symlink() for name in extras):
        raise ValueError('Reader files must be local')
    names = FILES + extras + (REPORT_FILES if manuscript == 'report.md' else ())
    files = [(name, hashlib.sha256((folder / name).read_bytes()).hexdigest())
             for name in names if (folder / name).is_file()]
    if (folder / 'state.json').is_file():
        files.append(('run decisions', _hash(_run_review(folder))))
    return _hash([family, manuscript, criteria(), files])


def load(folder,name,default):
    path=folder/name
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else default


def finite(x):
    return type(x) in (int,float) and math.isfinite(x)


def close(a,b):
    return finite(a) and finite(b) and math.isclose(a,b,rel_tol=1e-8,abs_tol=1e-7)


def arithmetic(result,check,plan=None):
    """Re-derive each saved flow without calling the forecast engine."""
    base = result['scenarios']['base']
    plan = plan or {}
    scenarios = result['scenarios']
    weights = [case['probability'] for case in scenarios.values()]
    check('math', 'probabilities', all(finite(w) and 0 <= w <= 1 for w in weights)
          and close(math.fsum(weights), 1), 'Scenario probabilities must sum to one')
    weighted = math.fsum(case['probability'] * case['per_share_value'] for case in scenarios.values())
    check('math', 'weighted value', close(weighted, result.get('weighted_per_share_value')),
          'The headline does not match the probability-weighted scenario values')
    if result.get('market_price'):
        check('math', 'weighted ratio', close(weighted / result['market_price'], result.get('weighted_value_to_price')),
              'The probability-weighted value to price ratio does not reconcile')
    cases = list(scenarios.items())
    cases += [('alternative/'+k,v) for k,v in result.get('counterfactuals',{}).items()]
    for name,case in cases:
        def tie(key,a,b):
            check('math',name+'/'+key,close(a,b),f'Saved {a} versus reconstructed {b}')
        flows = case['cashflows']
        check('math',name+'/years',bool(flows),'Missing cash flows')
        pv=0
        factor=1
        prior=plan.get('actuals',{}).get('revenue')
        # Original integer-year, constant-rate projections omit the rate and growth fields.
        inputs = case.get('effective_inputs') or plan.get('scenarios',{}).get(name,{})
        rate = case.get('terminal_rate', inputs.get('wacc', (result.get('discount_rate_calculation') or {}).get('applied_wacc')))
        growth = case.get('terminal_growth', inputs.get('terminal_growth'))
        for i,row in enumerate(flows):
            key=str(i+1)+'/'
            tie(key+'period',row['year'],i+1)
            tie(key+'margin',row['ebit'],row['revenue']*row['ebit_margin'])
            if prior is not None:
                tie(key+'sales',row['revenue'],prior*(1+row['revenue_growth']))
            prior=row['revenue']
            if 'nopat_before_rnd_addback' in row:
                tie(key+'tax',row['nopat_before_rnd_addback'],row['ebit']-row['cash_operating_tax'])
            else:
                tie(key+'tax',row['nopat'],row['ebit']-row['cash_operating_tax'])
            cash=row['nopat']-row['net_reinvestment']
            tie(key+'cash',row['fcff'],cash)
            part=row.get('counted_fraction',1)
            check('math',name+'/'+key+'stub',0<=part<=1 and (i==0 or part==1),'Check partial year')
            factor/=(1+row.get('discount_rate',rate))**part
            tie(key+'discount',row['discount_factor'],factor)
            pv+=cash*part*factor
            tie(key+'pv',row['pv_fcff'],cash*part*factor)
        tie('explicit',case['pv_forecast_fcff'],pv)
        tie('terminal profit',case['terminal_nopat'],
            case['terminal_nopat_before_rnd_addback'] + case['terminal_rnd_net_investment'])
        roic = case['terminal_roic_applied']
        check('math',name+'/terminal return',finite(roic) and roic > 0,'Invalid terminal return on capital')
        if roic > 0:
            tie('terminal investment',case['terminal_reinvestment'],case['terminal_nopat'] * growth / roic)
        tie('terminal cash',case['terminal_fcff'],case['terminal_nopat'] - case['terminal_reinvestment'])
        spread=rate-growth
        check('math',name+'/convergence',spread>0,'Growth must be less than terminal cost')
        if spread<=0:
            continue
        tail=case['terminal_fcff']/spread*factor
        tie('tail',case['pv_terminal_value'],tail)
        tie('enterprise',case['enterprise_value'],pv+tail)
        equity=pv+tail-case['net_debt']-case['other_equity_claims']+case['nonoperating_assets']
        tie('net claims',case['equity_value'],equity)
        tie('dilution',case['diluted_shares'],case['shares_outstanding']+case['dilutive_shares'])
        check('math',name+'/shares',case['diluted_shares']>0,'Invalid share count')
        if case['diluted_shares']>0:
            tie('per share',case['per_share_value'],equity/case['diluted_shares'])
    for i,row in enumerate(result.get('monitoring',[])):
        if 'counterfactual' in row:
            case = result.get('counterfactuals',{}).get(row['counterfactual'],{})
            delta=row['conditional_per_share_value']-base['per_share_value']
            check('link',str(i)+'/reprice',close(row['conditional_per_share_value'],case.get('per_share_value'))
                  and close(row.get('base_per_share_value'),base['per_share_value'])
                  and close(row['value_change']['dollar_delta'],delta),'Monitoring does not reproduce the named case')
            # Legacy monitoring has no directional assertion. Verify its sign
            # from the linked prices. The stricter strategy test requires an
            # explicit direction even when the generic schema omits it.
            direction='raises_value' if delta>0 else 'lowers_value'
            check('link',str(i)+'/direction',row.get('direction',direction)==direction
                  and delta!=0 and (row['value_change']['dollar_delta']>0)==(delta>0),
                  'No effect or incorrect direction')


_COMMON = set("""
about above after again all also among analysis analyst another available because below both business call
could company compared decision does each enough even every evidence explain explains first from give gives
have into identifies important including instead investment investor latest makes material memo most much
must other over question reader relevant review reviewer same should show shows specific stated such than
that their them these they this those through under using what when where whether which while with would
""".split())


def _terms(text):
    """Use visible content words only. Numbers, links and criterion IDs cannot make the connection."""
    plain = re.sub(r'https?://\S+|\[[SD]\d+[^\]]*\]', ' ', text)
    terms = set(re.findall(r'\b[^\W\d_]{4,}\b', reviewer_id(plain))) - _COMMON
    return {word[:-1] if len(word)>4 and word.endswith('s') else word for word in terms}


def _sections(body):
    """The title belongs to the opening. Source registers and headings are not supporting prose."""
    sections = {}
    title = 'Opening'
    start = 0
    for heading in re.finditer(r'(?m)^ {0,3}(#{1,6})[ \t]+([^\n]+)$',body):
        sections.setdefault(title,[]).append(body[start:heading.start()])
        if len(heading[1])>1 or start:
            title = heading[2].strip()
            if title=='Opening':
                title = None  # Reserve Opening for the actual lead, even if a later heading repeats it.
        start = heading.end()
    sections.setdefault(title,[]).append(body[start:])
    return sections


def _located(sections, section, anchor, key):
    if (not isinstance(section,str) or section.casefold() in ('sources','underlying research','references')
            or key=='EV05' and section!='Opening' or re.search(r'https?://|\]\(',anchor)):
        return False
    # A mid-word slice or a passage straddling a heading is not a quotation.
    pattern = re.compile(r'(?<!\w)' + re.escape(anchor) + r'(?!\w)')
    return sum(bool(pattern.search(part)) for part in sections.get(section,())) == 1


def score(rows,body,grade_sheet,digest,check):
    """Never infer a grade from a keyword. Hold omissions and weak evidence open."""
    if grade_sheet is None:
        return {'status':'unreviewed','missing':[r['id'] for r in rows]}
    if not isinstance(grade_sheet,dict) or grade_sheet.get('snapshot')!=digest:
        raise ValueError('Review does not match this frozen package, rubric, manuscript and model family')
    graders=[grade_sheet.get(k) for k in ('author','reviewer')]
    names=[reviewer_id(x) for x in graders if reviewer_id(x)]
    check('judge','independence',len(set(names))==2,'Record distinct author and reviewer identities')
    items=grade_sheet.get('grades')
    if not isinstance(items,list) or any(not isinstance(x,dict) for x in items):
        raise ValueError('Expected grades as a list of records')
    by_id={x.get('id'):x for x in items}
    if len(items)!=len(by_id) or not set(by_id)<={r['id'] for r in rows}:
        raise ValueError('Duplicate or unknown grade ID')
    def words(text):
        # Ignore serial numbers, source IDs, punctuation and invisible characters.
        text=re.sub(r'https?://\S+|\b[a-z]{1,4}\d+\b',' ',reviewer_id(text))
        return ' '.join(re.findall(r'[^\W\d_]+',text))

    domains={}
    missing=[]
    anchors=[]
    templates=set()
    sections=_sections(body)
    for r in rows:
        key=r['id']
        entry=by_id.get(key,{})
        if any(k in entry and (type(entry[k]) is not type(v) or entry[k]!=v) for k,v in r.items()):
            raise ValueError('Review altered the rubric for '+key)
        value=entry.get('grade')
        if value is not None and not isinstance(value,str):
            raise ValueError('Expected a text grade for '+key)
        anchor,note=entry.get('anchor',''),entry.get('note','')
        excerpt=reviewer_id(anchor)
        topic=_terms(r['question']+' '+r['pass'])
        quoted=_terms(anchor) if isinstance(anchor,str) and len(anchor)<=200 else set()
        supported=(value in ('met','partial','fail','na') and isinstance(anchor,str)
                   and 40<=len(excerpt) and len(anchor)<=200 and bool(quoted & topic)
                   and _located(sections,entry.get('section'),anchor,key))
        if supported:
            # A sliding window over one passage is still one piece of evidence.
            # Compare runs of eight characters to catch copies elsewhere, too.
            runs={excerpt[i:i+8] for i in range(len(excerpt)-7)}
            supported=all(3*len(runs & prior)<2*min(len(runs),len(prior)) for prior in anchors)
            if supported:
                anchors.append(runs)
        check('judge',key,supported,'Give the enclosing heading or Opening and a distinct 40–200 character '
              'passage addressing this question or pass standard.')
        # Repeating the prompt or the quotation is not an independent explanation.
        template=' '+words(note)+' '
        for copied in (r['question'],r['pass'],r['trap'],r['domain'],anchor):
            template=template.replace(' '+words(copied)+' ',' ')
        template=template.strip()
        discussed=_terms(template)
        explained=(len(template)>=12 and template not in templates and bool(discussed & quoted)
                   and bool(discussed & topic) and len((quoted | discussed) & topic)>=2
                   and len(discussed - quoted - topic)>=2)
        check('judge',key,explained,'Connect a detail of the passage to this criterion and explain your '
              'judgment in your own words without reusing a template.')
        templates.add(template)
        if not supported or not explained:
            missing.append(key)
            value='unverified'
        counts=domains.setdefault(r['domain'],Counter())
        counts[value]+=1
        if r['critical']:
            check('critical',key,value=='met','Material criterion requires a supported pass. '+r['question'])
        elif value in ('fail','partial','unverified'):
            check('judgment',key,False,r['question'])
    check('judge','passages',len(anchors)>1 or len(domains)==1,
          'A single passage cannot support an entire multi-domain review')
    for domain,counts in domains.items():
        check('judge',domain,counts['na']!=sum(counts.values()),'A domain cannot be waived in full')
    return {'status':'partial' if missing else 'recorded','missing':missing,
            'distribution':dict(sum(domains.values(),Counter())),'domains':domains}


def _matches(saved, rebuilt):
    """Compare replayed schedules as well as totals, allowing numeric round-off."""
    if isinstance(rebuilt, dict):
        return (isinstance(saved, dict) and saved.keys() == rebuilt.keys()
                and all(_matches(saved[k], v) for k, v in rebuilt.items()))
    if isinstance(rebuilt, (tuple, list)):
        return (isinstance(saved, list) and len(saved) == len(rebuilt)
                and all(_matches(a, b) for a, b in zip(saved, rebuilt)))
    if finite(rebuilt):
        return close(saved, rebuilt)
    return type(saved) is type(rebuilt) and saved == rebuilt


def _quote_day(plan, result):
    observed = (plan.get('input_dates', {}).get('market_price') or {}).get('observed_at')
    at = result.get('effective_valuation_date') or result.get('valuation_date')
    try:
        return date.fromisoformat(observed[:10]) <= date.fromisoformat(at)
    except (TypeError, ValueError):
        return False


def _ledger_refs(folder, body, check):
    """Native report copy replaces the ledger's exhibit keys with printed numbers."""
    ledger = load(folder, 'report-ledger.json', [])
    register = load(folder, 'report-sources.json', [])
    if not isinstance(ledger, list) or not isinstance(register, list):
        raise ValueError('Invalid report ledger or source list')
    documents = set()
    for group in register:
        for item in group.get('items', []):
            if re.match(r'https?://', item.get('url') or '') and item['url'] in body:
                documents.update(re.findall(r'\bD[1-9]\d*\b', item.get('text', '')))
    text = ' '.join(body.split())
    refs = set()
    for index, entry in enumerate(ledger):
        keys = entry.get('sources')
        if not keys:
            continue
        if not isinstance(keys, list) or not all(isinstance(k,str) for k in keys):
            raise ValueError('Invalid report source identifiers')
        passage = ' '.join(entry.get('text', '').split())
        parts = re.split(r'\{[a-zA-Z0-9_.-]+\}', passage)
        pattern = r'\d+'.join(re.escape(part) for part in parts)
        present = bool(passage and re.search(pattern, text))
        check('evidence', 'ledger/'+str(index), present, 'Cited report passage missing from the manuscript')
        if present:
            refs.update(keys)
    return refs, documents


def _prior_open(folder, state):
    record = load(folder, 'review-status.json', {})
    report = state.get('report') or {}
    checks = load(folder, 'report-checks.json', {})
    if (not isinstance(record,dict) or not isinstance(checks,dict)
            or not isinstance(checks.get('checks',[]),list)):
        return True
    return (record.get('memo_open') or record.get('report_open') or record.get('report_final', True) is not True
            or any(k in record and record[k] not in ('pass','reviewed','final','reviewed_draft')
                   for k in ('review_status','report_status','memo_status','quality_status'))
            or any(k in record and _open_review(record[k]) for k in ('memo','report'))
            or state.get('memo_open') or state.get('report_open')
            or ('quality_status' in state and state['quality_status'] not in ('reviewed_draft','reviewed','final'))
            or state.get('report_final', True) is not True or state.get('complete', True) is not True
            or report.get('open_findings') or report.get('final', True) is not True
            or ('status' in report and report['status'] not in ('reviewed','final'))
            or ('status' in checks and checks['status'] not in ('final','pass'))
            or any(not isinstance(r,dict) or reviewer_id(r.get('severity')) in ('blocker','major')
                   for r in checks.get('checks', [])))


def _model_refs(node, bound=False):
    if isinstance(node,dict):
        for key,value in node.items():
            yield from _model_refs(value,bound or key in ('source_ref','source_refs'))
    elif isinstance(node,list):
        for value in node:
            yield from _model_refs(value,bound)
    elif bound and isinstance(node,str) and re.fullmatch(r'S\d+',node):
        yield node


def _independent_numbers(sheet, record, result, folder=None, *, details=None):
    """A grade sheet alone cannot establish an earlier calculation."""
    from . import blind_review
    if folder is None:
        return False
    try:
        comparison = blind_review.compare(Path(folder), sheet, record, result)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, ArithmeticError):
        return False
    if details is not None:
        details['rebuild'] = comparison
    return not comparison['unresolved']


def _printed_evidence(raw, parts):
    """Match whole tables in the evidence, including their final row and unique headers."""
    evidence = raw.partition('\n## Evidence\n')[2].partition('\n## ')[0]
    block = '\n\n' + '\n\n'.join(parts) + '\n\n'
    headers = [part.partition('\n')[0] for part in parts if part.startswith('|')]
    return (('\n'+evidence+'\n').count(block)==1
            and all(raw.count('\n'+header+'\n')==1 for header in headers))


def _supply_texts(folder, record):
    from . import research
    texts={}
    evidence=folder/'supply-evidence.txt'
    supply=record.get('supply_chain')
    sid=supply.get('source') if isinstance(supply,dict) else None
    if (isinstance(sid,str) and not evidence.is_symlink() and evidence.is_file()
            and evidence.stat().st_size<=research.MAX_DOCUMENT_BYTES):
        try:
            texts[sid]=evidence.read_bytes().decode('utf-8')
        except (OSError,UnicodeError):
            pass
    return texts


def _replay_manuscript(folder, data, draft, owner, expected, lines, record, raw):
    """Replay the argument and exhibits before any separately hashed studies."""
    from . import complete_edition, initiation
    data.update(issue_day=record['issued_on'], index=record.get('coverage', {}),
                texts=_supply_texts(folder,record))
    initiation._evidence(data, draft, owner, expected, lines)
    body = '\n\n'.join(x for x in lines if x)+'\n'
    if 'strategy_revision' in record:
        body += initiation._revision_text(record['strategy_revision'],data['result'])
    gaps = record.get('research',{}).get('gaps')
    if gaps:
        body += '\n### Limits of the operating evidence\n\n'+'\n\n'.join(gaps)+'\n'
    if 'studies' in record:
        body = body.rstrip()+'\n\n'
        raw, marker, _ = raw.partition(complete_edition.HEADER)
        if not marker:
            return False
    return raw==body and all(record.get(key)==value for key,value in expected.items())


def _reader_checks(folder, plan, result, sources, record, check):
    """Reconstruct the reader's opening and HTML, independently of the saved grade."""
    from . import initiation, initiation_charts
    try:
        raw = (folder/'memo.md').read_text(encoding='utf-8')
        draft = load(folder,'analyst.json',{})
        trace = load(folder,'input-map.json',{})
        from . import research_inputs
        a = record.get('asset_review')
        asset = dict(folder=folder,analyst=a['analyst'],rationale=a['rationale'],evidence=a['evidence']) if a else None
        actual = research_inputs.trace(plan,result,sources,asset_review=asset,
                         receipt=load(folder,'annual-comparisons.json',{}))
        if trace!=actual:
            raise ValueError('Historical series, input map or case order changed')
        html = initiation_charts.render(raw, trace, result, draft['sections'])
        check('evidence','reader HTML',(folder/'memo.html').read_bytes()==html.encode('utf-8'),
              'HTML is missing or differs from the frozen manuscript and exhibits')
        forecasts = initiation._dated_forecasts(draft,record['issued_on'])
        forecast_lines = initiation._forecast_evidence(result,forecasts,record['issued_on'])
        check('evidence','forecast ledger',
              load(folder,'forecast-ledger.json',None)==record['forecasts']==forecasts
              and _printed_evidence(raw,forecast_lines),
              'Reconcile the printed scenarios and forecasts with the valuation and dated ledger')
        owner = load(folder,'owner.json',{})
        if not isinstance(record.get('owner'),dict):
            raise ValueError('Supply complete supported shareholder paths before calculating a decision')
        policy = {k:record['owner'][k] for k in ('hurdle','margin_of_safety')}
        data = dict(plan=plan,result=result,sources=sources,policy=policy,trace=trace,
                    state={'ticker':record['ticker']},thesis=load(folder,'thesis.json',{}))
        rebuilt = initiation._owner(data,draft,{s['id'] for s in sources})
        if owner!=rebuilt or owner['owner']!=record['owner']:
            raise ValueError('Owner path or policy differs from its source')
        data['open_at_build'] = record.get('open_at_build')
        expected, lines = initiation._opening(data,draft,rebuilt)
        for row in trace['cruxes']:
            case = result['counterfactuals'][row['case']]
            start = result['scenarios']['base']['per_share_value']
            end = case['per_share_value']
            if (not close(row['base'],start) or not close(row['per_share_value'],end)
                    or not close(row['delta'],end-start)):
                raise ValueError('Dispute values do not match the model')
        lead = raw.split('\n## ',1)[0].strip()
        if lead!='\n\n'.join(x for x in lines if x).strip():
            raise ValueError('The printed decision differs from the operating comparison')
        for key in ('economic_link','owner_model','payout_comparison','decision_path','presentation','verdicts',
                    'thesis','market_belief','falsifier','why_different','risk_summary',
                    'decision_facts','decision_exhibits'):
            if record.get(key)!=expected.get(key):
                raise ValueError('Printed decision changed. Check '+key)
        if expected.get('economic_link') and not _printed_evidence(raw,initiation._sale_evidence(plan,expected)):
            raise ValueError('The resale assumptions, payout sensitivity or annual cash ledger changed')
        initiation._argument(data,draft,expected,lines)
        if record.get('unmatched_inputs')!=expected.get('unmatched_inputs'):
            raise ValueError('Unmatched inputs changed')
        limits = record['limits']
        box = '### What remains uncertain\n\n'+'\n'.join('- '+x for x in limits)
        check('evidence','uncertainties',limits==initiation._limits(data,draft,rebuilt,record)
              and (not limits or raw.count(box)==1), 'Restore all stated limits in the evidence')
        check('evidence','manuscript replay',
              _replay_manuscript(folder,data,draft,rebuilt,expected,lines,record,raw),
              'The printed argument, exhibits, citations or findings differ from the analyst record and model')
        return expected['economic_link'] is not None
    except (ValueError, TypeError, OSError, AttributeError, KeyError, IndexError, ArithmeticError) as error:
        check('evidence','reader package',False,'Cannot replay the reader package. '+str(error)[:200])
        return False



def evaluate(folder,family='unclassified',manuscript='memo.md',grade_sheet=None,*,require_ready=False):
    """The decision applies only to the files read here. No threshold averaging."""
    folder=Path(folder)
    if family not in FAMILIES or manuscript not in ('memo.md','report.md'):
        raise ValueError('Unknown model family or manuscript')
    rows=criteria()
    digest=snapshot(folder,family,manuscript)
    checks=Counter()
    findings=[]
    def check(area,key,ok,reason):
        checks[area]+=1
        if not ok:
            findings.append(dict(area=area,id=key,reason=reason))
    check('model','scope',family=='operating',FAMILIES[family])
    body=(folder/manuscript).read_text(encoding='utf-8') if (folder/manuscript).is_file() else ''
    body=manuscript_text(body)
    check('evidence','manuscript',bool(body.strip()),'Missing manuscript')
    state=_run_review(folder)
    plan=load(folder,'assumptions.json',{})
    result=load(folder,'valuation.json',{})
    sources=load(folder,'sources.json',[])
    if not isinstance(sources,list) or not all(isinstance(s,dict) for s in sources):
        raise ValueError('Invalid source register')
    ids=[s.get('id') for s in sources]
    check('evidence','sources',bool(ids) and all(isinstance(k,str) and k.strip() for k in ids)
          and len(ids)==len(set(ids)),
          'Missing or duplicate source identifiers')
    refs=set(re.findall(r'\[(S\d+)(?:#[^\]]+)?\]',body))
    documents=set()
    if manuscript=='report.md' and (folder/'report-ledger.json').is_file():
        linked,documents=_ledger_refs(folder,body,check)
        refs.update(linked)
    check('evidence','references',bool(refs),'No inline or linked source IDs in this manuscript')
    for key in sorted(refs):
        check('evidence',key,key in ids or key in documents,'Reference missing from register')
    for key in sorted(set(_model_refs(plan))):
        check('evidence','assumptions/'+key,key in ids,'Model input reference missing from register')
    from .risk_review import _primary
    try:
        timely, primary = _primary(sources, plan['valuation_date'])
    except (KeyError, ValueError, TypeError):
        timely, primary = set(), set()
    for key in sorted((refs | set(_model_refs(plan))) & set(ids) - timely):
        check('evidence',key,False,'Evidence unavailable or ambiguously dated at the model cutoff')
    from .inputs import snapshot_entity_conflict, operating_company_gate, snapshot_entities, _cik
    _, registrants, _ = snapshot_entities(sources)
    if registrants:
        for source in sources:
            if source.get('kind') not in ('filing_supplement','sec_filing','issuer_release'):
                continue
            match = re.match(r'https?://(?:www\.)?sec\.gov/archives/edgar/data/(\d+)/',
                             str(source.get('url')),re.I)
            if match and _cik(match[1]) not in registrants:
                check('evidence','issuer',False,'The SEC archive path points to a different issuer')
    if family=='operating':
        gate=operating_company_gate(sources,{})
        if gate['financial_institution'] or gate['sic']=='6798':
            route={'bank':'bank','insurer':'insurance'}.get(gate['financial_institution'],'reit')
            check('model','issuer family',False,FAMILIES[route])
    labels=[x['ticker'] for x in (state,plan,result,load(folder,'thesis.json',{}),
                                load(folder,'standard.json',{})) if isinstance(x,dict) and 'ticker' in x]
    if labels:
        check('evidence','issuer',all(isinstance(k,str) and k.strip() and k==labels[0] for k in labels)
              and not snapshot_entity_conflict(labels[0],sources),
              'Ticker disagrees with the saved research, valuation or source identity')
    check('evidence','primary',bool((primary | documents) & refs),'No primary filing or issuer reference identified')
    check('model','plan',isinstance(plan,dict) and bool(plan),'Missing plan')
    check('model','calculation',isinstance(result,dict) and bool(result),'Missing model')
    if result:
        try:
            check('model','cases',{'base','bear','bull'}<=set(result['scenarios']),'Need opposing operating cases')
            arithmetic(result,check,plan)
            if plan:
                from .valuation import evaluate as calculate
                rebuilt=calculate(plan)
                for name, row in rebuilt.get('funding_requirement',{}).items():
                    check('model','funding/'+name,False,
                          f"Cash trough {row['trough']:,.2f} in {row['year']}. Verify liquidity, costs and dilution.")
                for group in ('scenarios','counterfactuals'):
                    check('replay',group,set(rebuilt.get(group,{}))==set(result.get(group,{})),'Case inventory differs')
                    for key,item in rebuilt.get(group,{}).items():
                        actual=result.get(group,{}).get(key,{})
                        check('replay',group+'/'+key,_matches(actual,item),
                              'Saved case or cash flow schedule differs from saved assumptions')
                # The manuscript may rely on a reverse DCF, sensitivity or
                # discount-rate calculation even when scenario values agree.
                fields=set(rebuilt) | {'valuation_date','effective_valuation_date','monitoring','weighted_value_to_price'}
                for key in sorted(fields-{'scenarios','counterfactuals'}):
                    check('replay',key,_matches(result.get(key),rebuilt.get(key)),
                          'Saved model field differs from replayed assumptions')
                check('replay','quote',close(result.get('market_price'),plan.get('market_price')),'Quote mismatch')
                check('evidence','quote day',_quote_day(plan,result),'Check quote after valuation date or missing date')
            selected=load(folder,'selection.json',state.get('strategy_selection'))
            if state.get('strategy_selection') is not None:
                check('strategy','source',selected==state['strategy_selection'],'Exported choice disagrees with the run')
            valid=strategy.selection('STRATEGY '+json.dumps(selected),primary)
            strict = require_ready or (folder/'analyst.json').is_file()
            check('strategy','choice',bool(valid) and (not strict or strategy.paired(valid,plan['valuation_date'])),
                  'Supply primary evidence and paired, dated predictions for the competing explanations')
            effects=strategy_effects.trace(valid,result,primary)
            check('strategy','tests',bool(effects),'No measurable strategic test. Keep the investment question open.')
            for row in effects:
                check('strategy',row['method'],row['status']=='measured',row.get('reason','unresolved'))
            if result.get('strategy_effects') is not None:
                check('strategy','binding',result['strategy_effects']==effects,'Stored strategic effects are stale')
        except (KeyError,IndexError,TypeError,ValueError,ArithmeticError,AttributeError) as e:
            check('model','schema',False,'Model cannot be verified. '+str(e)[:250])
    check('review','prior findings',not _prior_open(folder,state),
          'Prior review has open findings. A companion pass cannot clear them.')
    assessment=score(rows,body,grade_sheet,digest,check)
    check('judge','complete',assessment['status']=='recorded','Missing evidence-backed independent grades')
    details={}
    from .complete_edition import HEADER, REVISION, verify, verify_revision
    record=load(folder,'standard.json',{})
    owner_edition=requires_owner_link(folder,record,memo=body if manuscript=='memo.md' else None)
    if require_ready or owner_edition or (folder/'standard.json').is_file() or HEADER in body or REVISION in body:
        if isinstance(record,dict) and any(k in record for k in ('studies','strategy_revision','asset_review')):
            status = load(folder,'review-status.json',{})
            check('review','parent receipt',isinstance(status,dict) and bool(
                    set(status) & {'review_status','quality_status','memo','report','report_status','memo_status'}),
                  'An assembled edition needs its parent review status')
        if isinstance(record,dict) and ('studies' in record or HEADER in body):
            check('evidence','supporting studies',verify(body,record.get('studies')),
                  'Study text or order differs from the assembled edition')
        manifest=record.get('studies') if isinstance(record,dict) else None
        chapters=manifest.get('studies') if isinstance(manifest,dict) else None
        generated=isinstance(chapters,list) and any(
            isinstance(row,dict) and str(row.get('id','')).startswith(('model-','field-','cash-record'))
            for row in chapters)
        from . import fieldwork
        if isinstance(record,dict) and (set(record)&{'research','fieldwork','operating_checks','fieldwork_method','activity'} or generated):
            check('evidence','research replay',fieldwork.verify(folder,body,plan,result,sources,record),
                  'Computed or attributed research differs from the verified evidence and model')
        if isinstance(record,dict) and ('fieldwork_method' in record or 'research' in record or generated):
            structured=record.get('fieldwork',{})
            substantive={k for k,r in structured.items() if isinstance(r,dict) and 'case' in r} if isinstance(structured,dict) else set()
            missing=set(fieldwork.CORE)-substantive
            receipt=record.get('research')
            computed=receipt.get('generated') if isinstance(receipt,dict) else None
            supplied={c.get('id') for c in chapters if isinstance(c,dict) and isinstance(c.get('id'),str)
                      and c['id'] not in computed} if isinstance(chapters,list) and isinstance(computed,list) else set()
            mapping=record.get('study_topics')
            method=record.get('fieldwork_method')
            if method=='external studies':
                missing={k for k in fieldwork.CORE if not isinstance(mapping,dict)
                         or not isinstance(mapping.get(k),str) or mapping[k] not in supplied}
            check('evidence','operating research',
                  (method=='structured' and not missing) or
                  (method=='external studies' and not missing and
                   len({mapping[k] for k in fieldwork.CORE})==len(fieldwork.CORE)),
                  'Use separate supported studies or sourced findings for the core topics. Missing: '+', '.join(sorted(missing)))
        if isinstance(record,dict) and record.get('operating_checks'):
            from . import operating_checks
            for issue in operating_checks.issues(record['operating_checks'],sources,plan['valuation_date'],folder=folder,currency=plan['currency']):
                check('evidence','operating inputs',False,issue)
        if isinstance(record,dict):
            from .owner_evidence import basis_issues
            for key, reason in basis_issues(record, primary, sources):
                check('owner',key,False,reason)
        if isinstance(record,dict) and (owner_edition or '| Annual return | Entry after ' in body):
            from .owner_evidence import verify_opening
            from . import investment_studies
            try:
                investment_studies._evidence(plan,result,sources)
            except (KeyError, IndexError, ValueError, TypeError, AttributeError, ArithmeticError) as error:
                check('evidence','quote and operating inputs',False,'Reconcile the quote and operating evidence. '+str(error))
            receipt = record.get('research')
            if isinstance(receipt,dict) and receipt.get('gaps'):
                check('evidence','withheld studies',False,'Resolve the omissions listed under limits of the operating evidence')
            from . import decision_link, forecast_binding, funding_scope
            if 'open_at_build' in record and decision_link.entry_claim(body):
                check('standard','withheld prices',False,'Remove trading thresholds from the entire held edition')
            for key, reason in forecast_binding.issues(plan,result,sources):
                check('forecast',key,False,reason)
            for reason in funding_scope.claim_issues(plan,result,sources):
                check('risk','unreconciled claim',False,reason)
            if family == 'operating':
                from .risk_review import filing_issues
                for key, reason in filing_issues(dict(plan,ticker=record.get('ticker') or plan.get('ticker')),sources,primary):
                    check('evidence',key,False,reason)
            linked = _reader_checks(folder,plan,result,sources,record,check)
            if linked:
                for key, reason in decision_link.issues(plan,result,record,sources):
                    check('owner',key,False,reason)
            if linked and grade_sheet is not None:
                matched = _independent_numbers(grade_sheet,record,result,folder,details=details)
                check('judge','independent calculation','rebuild' in details,
                      'Verify the assigned reviewer, sealed calculation and separate coordinator receipts')
                if 'rebuild' in details:
                    check('review','rebuild differences',matched,
                          'Reconcile the sealed review with the model for '+', '.join(details['rebuild']['unresolved']))
            check('standard','decision table',linked and record.get('presentation') in (2,3)
                  and verify_opening(body,record,result),
                  'Reconcile the sale, earnings, financing and dividends to the operating forecast before using owner returns')
        if isinstance(record,dict) and 'asset_review' in record:
            from .research_inputs import nonoperating_bound
            try:
                a=record['asset_review']
                replayed=nonoperating_bound(plan,result,sources,folder,analyst=a['analyst'],
                                            rationale=a['rationale'],evidence=a['evidence'])
                ok=(replayed==a and a['statement'] in body and any(
                    set(a['inputs'])<=set(row['inputs']) and set(a['sources'])<=set(row['sources'])
                    for row in record['findings']))
            except (KeyError,TypeError,ValueError,OSError,AttributeError,ArithmeticError):
                ok=False
            check('evidence','asset sensitivity',ok,'Cannot reproduce the attributed asset assumption and its upper sensitivity')
        if isinstance(record,dict) and ('strategy_revision' in record or REVISION in body):
            check('strategy','later test',verify_revision(body,record,result,plan,load(folder,'selection.json',{})),
                  'Later hypothesis, timing, monitoring or attribution differs from the edition')
        if isinstance(record,dict) and isinstance(record.get('owner'),dict) and 'path_basis' in record['owner']:
            from .owner_evidence import verify_table
            # Pre-existing editions stored sale inputs only in the separate analyst record.
            legacy = {}
            if 'paths' not in record['owner']:
                legacy = load(folder,'analyst.json',{})
            check('standard','owner_returns',verify_table(body,record,primary,plan,result,timely,legacy),
                  'Owner identity, assumptions or displayed receipts differ from the scenario paths')
        standard=audit(body,plan,result,record,load(folder,'thesis.json',{}),
                       load(folder,'run-identity.json',{}),load(folder,'opposition.json',{}),
                       {key for key in ids if isinstance(key,str) and key.strip()})
        from . import editorial
        details['editorial']=editorial.review(body)
        details['standard']=standard
        for gate,errors in standard['gates'].items():
            check('standard',gate,not errors,' '.join(errors))
        from . import risk_package
        record=record if isinstance(record,dict) else {}
        texts = _supply_texts(folder, record)
        groups=risk_package.analyze(plan,result,sources,record,texts)
        risks=risk_package.verify(body,record,groups,sources,plan.get('valuation_date') if isinstance(plan,dict) else None)
        details['risk']={'decision':'hold' if risks else 'review','issues':risks}
        for name in ('competition','constraints'):
            if groups[name].get('computed'):
                details['risk'][name]=groups[name]['computed']
        check('risk','capital impairment',not risks,' '.join(risks))
    if owner_edition and isinstance(record,dict) and grade_sheet is None and manuscript=='memo.md':
        count = record.get('open_at_build')
        check('evidence','issue count',type(count) is int and count==len(findings),
              'The number of open findings on the draft differs from the ungraded evaluation')
    if digest!=snapshot(folder,family,manuscript):
        raise ValueError('Run changed during audit')
    return dict(snapshot=digest, manuscript=manuscript, family=family, route=FAMILIES[family],
                decision='hold' if findings else 'eligible for editorial review',
                checks=checks,issues=findings,judgment=assessment,**details,
                scope='Offline checks and reviewer attestations. No assertion of investment accuracy or release approval.')


def main():
    from . import jev_review
    p=argparse.ArgumentParser(description=__doc__)
    jev_review.options(p)
    p.add_argument('folder',type=Path)
    p.add_argument('--family',choices=FAMILIES,default='unclassified')
    p.add_argument('--manuscript',choices=['memo.md','report.md'],default='memo.md')
    p.add_argument('--grades',type=Path)
    p.add_argument('--sheet',action='store_true',help='Create a blank anchored review form on stdout')
    p.add_argument('--reveal',type=Path,help='Include the previously committed rebuild on a linked review form')
    p.add_argument('--require-ready',action='store_true',help='Return 2 when any item remains open')
    args=p.parse_args()
    try:
        if args.sheet:
            if args.jev_prose or args.jev_preview or args.jev_public_digest is not None or args.jev_cache or args.jev_budget is not None or args.require_ready or args.grades:
                raise ValueError('Generate the blank sheet separately from evaluation')
            form=dict(snapshot=snapshot(args.folder,args.family,args.manuscript),author='',reviewer='',
                      grades=[dict(r,grade='',section='',anchor='',note='') for r in criteria()])
            record = load(args.folder,'standard.json',{})
            if record.get('economic_link'):
                from . import blind_review
                if not args.reveal:
                    raise ValueError('Use investmentideas.blind_review before sharing the memo, then --sheet --reveal FILE')
                proof = blind_review.reveal(args.folder,json.loads(args.reveal.read_text(encoding='utf-8')))
                if proof['snapshot'] != form['snapshot']:
                    raise ValueError('Rebuild requires this exact operating memo')
                form.update(proof)
            elif args.reveal:
                raise ValueError('Only linked editions have a sealed owner calculation')
            print(json.dumps(form,indent=2,ensure_ascii=False))
            return
        if args.reveal:
            raise ValueError('Use --reveal with --sheet')
        sheet=json.loads(args.grades.read_text(encoding='utf-8')) if args.grades else None
        out=evaluate(args.folder,args.family,args.manuscript,sheet,require_ready=args.require_ready)
        jev_review.run(args,out,criteria(),sheet,snapshot)
    except (OSError,ValueError,TypeError,AttributeError,KeyError,ArithmeticError) as e:
        p.error(str(e))
    print(json.dumps(out,indent=2,ensure_ascii=False))
    if args.require_ready and out['decision']=='hold':
        raise SystemExit(2)


if __name__=='__main__':
    main()
