"""Reopen an immutable memo's findings for two independent, offline re-reviews.

This is a new decision about a successor manuscript. Never mutate a native
review, claim the original report passed, or admit a partial companion grade.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from . import complete_edition, report_eval as ev


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _read(folder, name):
    path=folder/name
    _require(not path.is_symlink() and path.is_file(), 'Missing native evidence or linked file')
    return json.loads(path.read_text(encoding='utf-8'))


def docket(parent, edition):
    """Only the same run and operating model, with additive test changes, can use this route."""
    p, e = Path(parent), Path(edition)
    _require(not p.is_symlink() and not e.is_symlink() and p.resolve()!=e.resolve(),'Use two frozen directories')
    identity=_read(p,'run-identity.json')
    _require(identity.get('id') and identity==_read(e,'run-identity.json'),'Different research origin')
    state=_read(p,'state.json')
    review=state['review_history'][-1]
    i=review['iteration']
    _require(type(i) is int and i>=0 and review['verdict'] in ('revise','reject','fail','pass'),
             'Missing native memo decision')
    manifest=review['manifest']
    revisions=p/'revisions'
    text=revisions/f'memo-{i}.md'
    _require(not revisions.is_symlink() and not text.is_symlink() and
             hashlib.sha256(text.read_bytes()).hexdigest()==manifest['memo_sha256'],'Reviewed manuscript missing')
    register=_read(p,'sources.json')
    sources=_read(e,'sources.json')
    _require(register==state['sources']==sources[:len(register)] and
             all(s['id']=='S'+str(n) for n,s in enumerate(register,1)),'Original evidence changed')
    # A failed later iteration can have added sources without securing a new review.
    _require(any(ev._hash(register[:n])==manifest['sources_sha256'] for n in range(len(register),0,-1)),
             'Cannot reproduce the reviewed source register')
    native=_read(p,'valuation.json')
    reviewed=native
    if ev._hash(reviewed)!=manifest['valuation_sha256']:
        prior=revisions/f'model-before-{i+1}'
        _require(not prior.is_symlink(),'Linked valuation archive')
        reviewed=_read(prior,'valuation.json')
    _require(ev._hash(reviewed)==manifest['valuation_sha256'],'Cannot reproduce the reviewed prices')
    plan=_read(p,'assumptions.json')
    result=_read(e,'valuation.json')
    revised=_read(e,'assumptions.json')
    def fixed(x):
        return {k:v for k,v in x.items() if k not in ('counterfactuals','monitoring')}
    _require(state['plan']==plan and state['valuation']==native and fixed(plan)==fixed(revised)
             and result['scenarios']==native['scenarios'] and state['ticker']==_read(e,'standard.json')['ticker']
             and all(revised['counterfactuals'].get(k)==v for k,v in plan.get('counterfactuals',{}).items())
             and all(m in revised.get('monitoring',[]) for m in plan.get('monitoring',[])),
             'Underlying model or issuer changed. A new full review is required')
    report=state.get('report') or {}
    _require(not state.get('review_invalidated') and not state.get('artifact_blocked_observed_hashes')
             and state.get('external_notes_digest')==state.get('external_notes_reviewed_digest')
             and state.get('quality_status') in ('needs_review','unresolved_findings','computed_text_open')
             and state.get('complete') is False and 'report_final' not in state
             and report.get('status') in (None,'collecting') and 'final' not in report
             and not any((p/name).exists() or (p/name).is_symlink()
                         for name in ('report-checks.json','report.md','review-status.json')),
             'Check the original review scope and status')
    _require(not (state.get('report') or {}).get('reviews') and not (state.get('report') or {}).get('open_findings')
             and not state.get('report_final') and not state.get('pending_revision')
             and not any((e/name).exists() for name in ('state.json','report-checks.json','report.md')),
             'This route only covers a derivative memo. Other review scopes need separate resolution')
    status=_read(e,'review-status.json')
    _require(set(status)<={'memo_open','review_status','reason'} and status.get('memo_open') is True
             and status.get('review_status')=='needs_review','Keep the original memo hold explicit')
    items=[]
    for row in review['findings']+review.get('computed_text_findings',[]):
        _require(row['id'] and row['issue'] and row['severity'] in ('blocker','major','minor'),
                 'Unverifiable prior finding')
        items.append({k:row.get(k) for k in ('id','severity','issue','fix','source_refs')})
    _require(bool(items),'No itemized decision to re-review')
    # A model edit between the last reviewer and a failed later iteration
    # can affect even a scenario with an unchanged name.
    _require(set(reviewed['scenarios'])==set(result['scenarios']) and
             set(reviewed.get('counterfactuals',{}))<=set(result.get('counterfactuals',{})),
             'A previously reviewed case disappeared')
    for key,case in sorted(result['scenarios'].items()):
        previous=reviewed['scenarios'][key]
        if case!=previous:
            items.append(dict(id='scenario/'+key, value=case['per_share_value'],
                              change=case['per_share_value']-previous['per_share_value'],
                              cash=case['cashflows'][0]['fcff'], previous=previous['per_share_value']))
    for key,case in sorted(result.get('counterfactuals',{}).items()):
        items.append(dict(id='case/'+key, value=case['per_share_value'],
                          change=case['per_share_value']-result['scenarios']['base']['per_share_value'],
                          cash=case['cashflows'][0]['fcff'], seen_before=case==reviewed.get('counterfactuals',{}).get(key)))
    _require(len(set(i['id'] for i in items))==len(items),'Ambiguous finding IDs')
    snap=ev.snapshot(e,'operating','memo.md')
    return dict(snapshot=snap, docket=ev._hash([identity,review,snap,items]), items=items)


def _verify_rows(items, sheets, body):
    required={i['id']:i for i in items}
    decisions={}
    unresolved=set()
    for sheet in sheets:
        rows=sheet['resolutions']
        _require(isinstance(rows,list) and len(rows)==len(required) and {r['id'] for r in rows}==set(required),
                 'Address every finding and every test exactly once')
        notes=set()
        for row in rows:
            key=row['id']
            anchor=row['anchor']
            note=ev.reviewer_id(row['note'])
            _require(isinstance(anchor,str) and 10<=len(ev.reviewer_id(anchor)) and len(anchor)<=200
                     and anchor in body and len(note)>=25 and note not in notes
                     and row['status'] in ('resolved','open'),'Use actual passages and individual rationales')
            notes.add(note)
            if key.startswith(('case/','scenario/')):
                case=required[key]
                _require(all(ev.finite(row.get(k)) and abs(row[k]-case[k])<=tol
                             for k,tol in (('value',.005),('change',1e-7),('cash',1))),
                         'Each case requires an independent value, change and first forecast cash check')
            prior=decisions.setdefault(key,[])
            _require(all(ev.reviewer_id(r['note'])!=note for r in prior),'Repeated disposition from another reader')
            prior.append(row)
            if row['status']!='resolved':
                unresolved.add(key)
    return decisions,sorted(unresolved)


def assess(parent, edition, sheets):
    record=docket(parent,edition)
    _require(len(sheets)>=2 and all(s.get('docket')==record['docket'] and s['snapshot']==record['snapshot']
                                     for s in sheets),'Need two reviews of this exact docket')
    panel=complete_edition.panel(edition,sheets)
    body=ev.manuscript_text((Path(edition)/'memo.md').read_text(encoding='utf-8'))
    responses,open_items=_verify_rows(record['items'],sheets,body)
    # Never disregard a hold from a different gate. In particular, ordinary
    # panel decisions collapse judgment issues, so check each original result.
    remaining=[]
    for sheet in sheets:
        evaluation=ev.evaluate(edition,'operating',grade_sheet=sheet,require_ready=True)
        for item in evaluation['issues']:
            if (item['area'],item['id'])!=('review','prior findings'):
                remaining.append(dict(reviewer=sheet['reviewer'],**item))
    _require(record==docket(parent,edition),'Files changed during adjudication')
    ok=not open_items and not remaining and set(panel['counts'])<={'met','na'}
    return dict(**record,decision='eligible for editorial review' if ok else 'hold',
                unresolved=open_items,remaining=remaining,reviewers=panel['reviewers'],
                counts=panel['counts'],responses=responses,
                scope='Successor manuscript only. The original run stays on hold. No publication approval.')


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('parent',type=Path)
    parser.add_argument('edition',type=Path)
    parser.add_argument('reviews',type=Path,nargs='*')
    args=parser.parse_args(argv)
    try:
        if not args.reviews:
            output=docket(args.parent,args.edition)
        else:
            output=assess(args.parent,args.edition,[_read(p.parent,p.name) for p in args.reviews])
        print(json.dumps(output,ensure_ascii=False,indent=2))
        return 2 if output.get('decision')=='hold' else 0
    except (KeyError,AttributeError,TypeError,OSError,IndexError,ValueError,ArithmeticError):
        print('Unverified re-review. Check the preserved parent, edition and complete review records.')
        return 2


if __name__=='__main__':
    raise SystemExit(main())
