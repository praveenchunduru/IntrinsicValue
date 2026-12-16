"""Compute downside separately from the headline valuation or reviewer's grades."""
from __future__ import annotations
import re

from . import competition, constraints, credit_files, owner_risk, risk_review, supply_chain


def analyze(plan,result,sources,record,texts=None):
    groups={}
    issued=record.get('issued_on')
    for key, title, method in (
        ('impairment','How capital could be lost',lambda:risk_review.review(plan,result,sources,record.get('risk'),issued_on=issued)),
        ('credit','What the balance sheet leaves out',lambda:credit_files.review(
            sources,record.get('credit'),record.get('coverage'),plan['valuation_date'])),
        ('supply','Where delivery could break down',lambda:supply_chain.review(
            plan,result,sources,record.get('supply_chain'),texts,issued_on=issued)),
        ('competition','Who could take the next order',lambda:competition.review(
            plan,result,sources,record.get('competition'),issued_on=issued)),
        ('constraints','What limits growth and who bears the cost',lambda:constraints.review(
            plan,result,sources,record.get('constraints'),issued_on=issued)),
        ('owner','What an owner stands to lose',lambda:owner_risk.analyze(plan,result,record.get('owner')))):
        try:
            part=method()
            problems=part.get('issues',part.get('gaps',[]))
            if not part.get('markdown'):
                problems=problems+['No risk evidence presented']
            groups[key]=dict(title=title,issues=problems,markdown=part.get('markdown',''))
            if 'computed' in part:
                groups[key]['computed']=part['computed']
        except (ArithmeticError,AttributeError,TypeError,KeyError,IndexError,ValueError):
            groups[key]=dict(title=title,issues=['Invalid risk evidence'],markdown='')
    return groups


def verify(body,record,groups,sources,cutoff):
    """Match the replayed exhibits to the actual version the reader saw."""
    problems=[]
    summary=record.get('risk_summary')
    opening=re.split(r'^## ',body,maxsplit=1,flags=re.M)[0]
    try:
        ids,primary=risk_review._primary(sources,cutoff)
    except (AttributeError,TypeError,KeyError,ValueError):
        ids,primary=set(),set()
    refs=set(re.findall(r'\[(S\d+)(?:#[^\]]+)?\]',risk_review._line(summary)))
    if (not refs<=ids or not refs & primary or len(summary.strip())<35
            or '**Capital at risk.** '+summary not in opening):
        problems.append('Explain a primary-evidence-backed impairment mechanism in the decision')
    for name,group in groups.items():
        problems.extend(name+' · '+str(issue) for issue in group['issues'])
        if group['markdown'] and group['markdown'] not in body:
            problems.append('Missing or stale risk exhibit for '+name)
    return problems
