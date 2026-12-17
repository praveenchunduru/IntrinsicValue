"""Bind long-form research to the reviewed manuscript and compare independent judgments.

Offline only. Neither a set of supplements nor a panel can erase a prior hold.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import date
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
from . import report_eval, strategy, strategy_effects, valuation
from .memo_standard import manuscript_text

REVISION = '### A later test of the investment hypothesis'
HEADER = '## Supporting studies'
LIMIT = 2_000_000
_KEYS = {'id','title','text'}
_SLUG = re.compile('[a-z][a-z0-9_-]{1,59}')


def _digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _printed_study(text):
    """Check the rendered chapter after resolving and dropping definitions."""
    if HEADER in text or REVISION in text or manuscript_text(text)!=text:
        raise ValueError('Reserved or hidden study content')
    urls = re.findall(r'https?://[^\s)<>]+',text)
    for url in urls:
        parts = urlsplit(url)
        host = (parts.hostname or '').rstrip('.')
        if ('.' not in host or parts.username is not None or parts.port == 0 or
                any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]*[a-z0-9])?', label)
                    for label in host.encode('idna').decode().split('.'))):
            raise ValueError('Invalid external study reference')
    if not urls and not re.search(r'\[S[1-9]\d*(?:#[^\]\n]+)?\]',text):
        raise ValueError('A study needs a source or a reference to the evidence register')
    printed = re.sub(r'\[([^\]\n]+)\]\(https?://[^\s)]+\)', r'\1', text)
    printed = report_eval.reviewer_id(re.sub(r'https?://\S+', '', printed))
    if len(printed)<60:
        raise ValueError('Study needs visible analysis')
    return _digest(printed.casefold())


def read_studies(index):
    """Local Markdown only. File references resolve next to a user-supplied index."""
    index = Path(index)
    if index.is_symlink() or index.stat().st_size > LIMIT:
        raise ValueError('Use a local study index')
    spec = json.loads(index.read_text(encoding='utf-8'))
    if not isinstance(spec, list) or not 1 <= len(spec) <= 64:
        raise ValueError('Expected a nonempty list of supporting studies')
    studies = []
    size = 0
    for item in spec:
        if not isinstance(item,dict) or set(item) != {'id','title','file'}:
            raise ValueError('Each study needs id, title and file')
        name = item['file']
        if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*\.md',name):
            raise ValueError('Use a simple Markdown file name next to the index')
        file = index.parent/name
        if file.is_symlink() or not file.is_file() or file.stat().st_size>LIMIT:
            raise ValueError('Missing, linked or oversized study')
        size += file.stat().st_size
        if size > LIMIT:
            raise ValueError('Combined studies exceed the size limit')
        studies.append(dict(id=item['id'],title=item['title'],text=file.read_text(encoding='utf-8')))
    return studies


def attach(body, studies):
    """Make the complete text itself the object of review. No link-only attachments."""
    if not isinstance(studies,list) or not 1 <= len(studies) <= 64 or HEADER in body:
        raise ValueError('Expected a fresh manuscript and distinct studies')
    parts=[HEADER]
    entries=[]
    used=set()
    printed=set()
    for row in studies:
        if not isinstance(row,dict) or set(row)!=_KEYS or any(not isinstance(v,str) for v in row.values()):
            raise ValueError('Invalid study')
        key,title,source=row['id'],row['title'],row['text'].strip()
        if (not _SLUG.fullmatch(key) or key in used or not 5<=len(title)<=180
                or title.strip()!=title or re.search(r'[\x00-\x1f<>\[\]#]',title)
                or title.casefold() in used or len(source)<60 or _digest(source) in used):
            raise ValueError('Invalid or repeated study')
        used.update((key,title.casefold(),_digest(source)))
        # Do not certify evidence that a reader cannot see. Resolve reference
        # links locally before combining documents with overlapping footnotes.
        if '<!--' in source or '\x00' in source or HEADER in source:
            raise ValueError('Hidden or reserved content in study')
        refs={}
        def collect(match):
            key,url=match.groups()
            if key in refs:
                raise ValueError('Repeated reference in study')
            refs[key]=url
            return ''
        text=re.sub(r'(?m)^\[([^\]\n]+)\]:[ \t]+(https?://\S+)[ \t]*$',collect,source)
        def resolve(match):
            label, key = match.groups()
            if key not in refs:
                raise ValueError('Unknown study reference')
            return '['+label+']('+refs[key]+')'
        text=re.sub(r'\[([^\]\n]+)\]\[([^\]\n]+)\]',resolve,text)
        text=re.sub(r'(?m)^(#{1,5}) ',lambda m:'#'*min(6,len(m[1])+3)+' ',text).strip()
        signature=_printed_study(text)
        if signature in printed:
            raise ValueError('Duplicate printed study')
        printed.add(signature)
        block='### '+title+'\n\n'+text
        if manuscript_text(block)!=block:
            raise ValueError('Study contains unprinted content')
        parts.append(block)
        entries.append(dict(id=key,title=title,characters=len(block),sha256=_digest(block)))
    section='\n\n'.join(parts)+'\n'
    if len(section.encode()) > LIMIT:
        raise ValueError('Combined studies exceed the size limit')
    return body.rstrip()+'\n\n'+section,dict(studies=entries,sha256=_digest(section))


def verify(body,manifest):
    """Check the printed range for every receipt, not just the table of contents."""
    if not isinstance(manifest,dict) or set(manifest)!={'studies','sha256'}:
        return False
    if body.count(HEADER)!=1 or not isinstance(manifest['studies'],list) or not manifest['studies']:
        return False
    section=body[body.index(HEADER):]
    if len(manifest['studies'])>64 or len(section.encode())>LIMIT or _digest(section)!=manifest['sha256']:
        return False
    tail=section[len(HEADER):]
    seen=set()
    for item in manifest['studies']:
        if (not isinstance(item,dict) or set(item)!={'id','title','characters','sha256'}
                or not isinstance(item['id'],str) or not _SLUG.fullmatch(item['id'])
                or item['id'] in seen or not isinstance(item['title'],str)
                or type(item['characters']) is not int or item['characters']<=0
                or not tail.startswith('\n\n### '+item['title']+'\n\n')):
            return False
        seen.add(item['id'])
        end=item['characters']+2
        try:
            signature = _printed_study(tail[2:end].split('\n\n',1)[1])
        except (ValueError,IndexError,UnicodeError):
            return False
        title = item['title']
        if (signature in seen or title.casefold() in seen or len(title.strip())!=len(title)
                or not 5<=len(title)<=180 or re.search(r'[\x00-\x1f<>\[\]#]',title)
                or _digest(tail[2:end])!=item['sha256']):
            return False
        seen.update((signature,title.casefold()))
        tail=tail[end:]
    return tail=='\n'


def strategy_revision(plan, result, sources, proposal, issued):
    """New editorial hypothesis only. Never backfill, replace, or claim a native selection."""
    if not isinstance(proposal,dict) or set(proposal)!={'choice','tests','analyst','reason'}:
        raise ValueError('Supply a dated editorial choice, attribution, reason and observations')
    for key in ('analyst','reason'):
        if (not isinstance(proposal[key],str) or len(proposal[key].strip())<(2 if key=='analyst' else 20)
                or re.search(r'[\x00-\x1f<>]',proposal[key])):
            raise ValueError('Missing editorial attribution or reason')
    from .risk_review import _primary
    timely, primary = _primary(sources, plan['valuation_date'])
    selection=strategy.selection('STRATEGY '+json.dumps(proposal['choice']),primary)
    tests=proposal['tests']
    if not selection or not selection.get('methods') or not isinstance(tests,list):
        raise ValueError('An explicit supported selection with named methods is required')
    names=['strategy_'+name for name in selection['methods']]
    if (not all(isinstance(t,dict) for t in tests) or [t.get('name') for t in tests]!=names or
            any(t['name'] in names for t in plan.get('monitoring',[]))):
        raise ValueError('Use one new observation for each selected method')
    for t in tests:
        refs = t.get('source_refs')
        if not isinstance(refs,list) or not all(isinstance(k,str) and k in timely for k in refs):
            raise ValueError('Late or unknown observation evidence')
        if set(t)!={'name','counterfactual','observation','threshold','source_refs','direction','review_by'}:
            raise ValueError('Unsupported strategic observation fields')
        if date.fromisoformat(t['review_by'])<=date.fromisoformat(issued):
            raise ValueError('An editorial review date must be in the future')
        if not set(t['source_refs']).intersection(selection['sources']):
            raise ValueError('Link each test to evidence for the selected explanation')
    updated=dict(plan,monitoring=plan.get('monitoring',[])+tests)
    projected=valuation.evaluate(updated)
    # Do not repair stale cash flows, assumptions, or a broken parent by replaying it.
    for key in set(projected)-{'monitoring'}:
        if not report_eval._matches(projected[key],result.get(key)):
            raise ValueError('Parent differs from replay at '+key)
    if not report_eval._matches(projected['monitoring'][:-len(tests)],result.get('monitoring',[])):
        raise ValueError('Existing monitoring changed')
    effects=strategy_effects.trace(selection,projected,primary)
    if not effects or any(row['status']!='measured' for row in effects):
        raise ValueError('Each test must produce a distinct, measurable operating effect')
    for k,v in result.items():
        if k not in projected and k!='strategy_effects':
            projected[k]=v
    projected['strategy_effects']=effects
    return updated,projected,selection


def verify_revision(body,record,result,plan,choice):
    """The dated editorial addendum must match both the model paths and what was printed."""
    try:
        from .memo_style import Style
        r=record['strategy_revision']
        tests=r['tests']
        date0=date.fromisoformat(r['issued'])
        attribution='Added '+r['issued']+' by '+r['analyst']+'. '+r['reason']
        return bool(body.count(REVISION)==1 and r['issued']==record['issued_on'] and r['choice']==choice
                    and REVISION+'\n\n'+attribution in body
                    and all(set(t['source_refs']).intersection(choice['sources']) for t in tests)
                    and re.fullmatch('[0-9a-f]{64}',r['parent'])
                    and tests and plan['monitoring'][-len(tests):]==tests
                    and [t['name'] for t in tests]==['strategy_'+m for m in choice['methods']]
                    and all(t['observation'] in body and date.fromisoformat(t['review_by'])>date0 for t in tests)
                    and all(choice[k] in body for k in ('question','reason','driver','switch'))
                    and result['strategy_effects']
                    and r.get('precision') in (None,'adaptive')
                    and all(line in body for line in strategy_effects.lines(
                        result,Style(result['currency']),adaptive='precision' in r)[2:]))
    except (KeyError,ValueError,AttributeError,TypeError,IndexError):
        return False


def panel(folder, sheets, family='operating'):
    """Unanimous passes only. Disagreement and lack of evidence remain visible."""
    if not isinstance(sheets,list) or len(sheets)<2:
        raise ValueError('Two or more independent reviews required')
    snap=report_eval.snapshot(folder,family,'memo.md')
    reviewers,authors,decisions,individual=[],set(),[],[]
    signatures=set()
    rebuilds=[]
    holds=[]
    for sheet in sheets:
        if not isinstance(sheet,dict) or sheet.get('snapshot')!=snap:
            raise ValueError('All reviewers must see the same frozen package')
        author, reviewer=sheet.get('author'),sheet.get('reviewer')
        if not all(isinstance(s,str) and s.strip() for s in (author,reviewer)):
            raise ValueError('Record distinct reviewers and the manuscript author')
        authors.add(report_eval.reviewer_id(author))
        reviewers.append(report_eval.reviewer_id(reviewer))
        evaluation=report_eval.evaluate(folder,family,grade_sheet=sheet,require_ready=True)
        if evaluation['snapshot']!=snap:
            raise ValueError('Research changed during panel review')
        if evaluation['judgment']['status']!='recorded' or any(i['area']=='judge' for i in evaluation['issues']):
            raise ValueError('Provide distinct evidence and reasons for every judgment from an independent reviewer')
        if 'rebuild' in evaluation:
            rebuild = evaluation['rebuild']
            if any(report_eval.reviewer_id(prior['method']) == report_eval.reviewer_id(rebuild['method'])
                   and prior['case'] == rebuild['case']
                   and prior['reviewer_minus_model'] == rebuild['reviewer_minus_model'] for prior in rebuilds):
                raise ValueError('Duplicate calculation and method across reviewers')
            rebuilds.append(dict(rebuild, reviewer=reviewer))
        for issue in evaluation['issues']:
            if issue['area'] not in ('critical','judgment') and issue not in holds:
                holds.append(issue)
        rows={item['id']:item for item in sheet['grades']}
        signature=tuple((k, report_eval.reviewer_id(rows[k]['anchor']),
                         report_eval.reviewer_id(rows[k]['note'])) for k in sorted(rows))
        if signature in signatures:
            raise ValueError('Duplicate review evidence and reasons')
        signatures.add(signature)
        individual.append(rows)
        decisions.append(evaluation['decision'])
    if len(set(reviewers))!=len(reviewers) or len(authors)!=1 or authors.intersection(reviewers):
        raise ValueError('Record a common author and distinct reviewers')
    outcomes=[]
    for r in report_eval.criteria():
        entries=[s[r['id']] for s in individual]
        grades=[e['grade'] for e in entries]
        label=grades[0] if len(set(grades))==1 else 'disputed'
        outcomes.append(dict(id=r['id'],domain=r['domain'],critical=r['critical'],question=r['question'],
                             standard=r['pass'],outcome=label,
                             judgments=[{k:e[k] for k in ('grade','section','anchor','note')} for e in entries]))
    if report_eval.snapshot(folder,family,'memo.md')!=snap:
        raise ValueError('Research changed during panel review')
    eligible=all(d=='eligible for editorial review' for d in decisions) and all(
        row['outcome'] in ('met','na') for row in outcomes)
    return dict(snapshot=snap,reviewers=reviewers,decisions=decisions,holds=holds,rebuilds=rebuilds,
                counts=dict(Counter(r['outcome'] for r in outcomes)),criteria=outcomes,
                decision='eligible for editorial review' if eligible else 'hold')


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('reviews',nargs='+',type=Path)
    parser.add_argument('--family',default='operating',choices=report_eval.FAMILIES)
    args=parser.parse_args(argv)
    result=panel(args.folder,[json.loads(p.read_text(encoding='utf-8')) for p in args.reviews],args.family)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 2 if result['decision']=='hold' else 0


if __name__=='__main__':
    raise SystemExit(main())
