"""Freeze one dated investment call for subsequent offline scoring.

A research hold can only enter the ledger as an abstention. The editorial
decision never infers an investment call from a price.
"""
import argparse
from datetime import date
import hashlib
import json
import os
from pathlib import Path

from . import complete_edition, report_eval


def _encoded(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def freeze(folder, *, issuer, call, reviews=()):
    folder = Path(folder)
    if (not isinstance(issuer,str) or not issuer or issuer.strip()!=issuer
            or call not in ('buy','pass','abstain')):
        raise ValueError('Use a permanent issuer identifier and an explicit call')
    stamp = report_eval.snapshot(folder,'operating','memo.md')
    standard = report_eval.load(folder,'standard.json',{})
    day = standard['issued_on']
    if date.fromisoformat(day).isoformat()!=day:
        raise ValueError('Use the original ISO issue date')
    owner = standard.get('owner') or {}
    linked = standard.get('economic_link')
    panel = complete_edition.panel(folder,list(reviews)) if reviews else None
    if call!='abstain':
        if (not linked or not panel or panel['snapshot']!=stamp
                or panel['decision']!='eligible for editorial review' or panel['holds']):
            raise ValueError('Only an abstention is available without a cleared panel')
        if any(date.fromisoformat(owner[k])>date.fromisoformat(day) for k in ('quote_date','valuation_date')):
            raise ValueError('Inputs must precede the decision')
        ledger = report_eval.load(folder,'forecast-ledger.json',None)
        if not ledger or ledger!=standard['forecasts'] or any(r['issued']!=day for r in ledger):
            raise ValueError('Missing or changed forecast ledger')
    # Same seven-file digest as backtest.edition_decision on the research branch.
    files = ('standard.json','memo.md','assumptions.json','valuation.json',
             'sources.json','input-map.json','forecast-ledger.json')
    evidence = {k:hashlib.sha256((folder/k).read_bytes()).hexdigest() for k in files}
    signal = dict(issuer=issuer,signal=day,available=day,issued=day,call=call,
                  evidence_sha256=hashlib.sha256(_encoded(evidence)).hexdigest())
    audit = report_eval.evaluate(folder,'operating') if not panel else None
    if report_eval.snapshot(folder,'operating','memo.md')!=stamp:
        raise ValueError('Edition changed during recording')
    return dict(snapshot=stamp,ticker=standard['ticker'],decision=signal,
                panel_sha256=hashlib.sha256(_encoded(panel)).hexdigest() if panel else None,
                research_status=(panel or audit)['decision'],
                findings=(panel['holds'] if panel else audit['issues']),
                horizon=linked['governing_years'] if linked else None,
                test=linked['governing'] if linked else None,
                hurdle=owner.get('hurdle'),margin_of_safety=owner.get('margin_of_safety'))


def store(directory, record):
    """One create-only record per issuer and issue day. Keep the digest separately."""
    signal = record['decision']
    key = hashlib.sha256(signal['issuer'].encode()).hexdigest()
    root = Path(directory)
    root.mkdir(parents=True,exist_ok=True)
    target = root/(signal['issued']+'-'+key+'.json')
    payload = _encoded(record)+b'\n'
    with os.fdopen(os.open(target,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o400),'wb') as output:
        output.write(payload)
    return dict(file=target.name,sha256=hashlib.sha256(payload).hexdigest())


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('edition',type=Path)
    parser.add_argument('--directory',type=Path,required=True)
    parser.add_argument('--issuer',required=True)
    parser.add_argument('--call',choices=['buy','pass','abstain'],required=True)
    parser.add_argument('--review',action='append',default=[],type=Path)
    args=parser.parse_args()
    result=freeze(args.edition,issuer=args.issuer,call=args.call,
                  reviews=[json.loads(f.read_text(encoding='utf-8')) for f in args.review])
    print(json.dumps(store(args.directory,result)))


if __name__=='__main__':
    main()
