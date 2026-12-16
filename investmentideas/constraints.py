"""Test whether complementary resources can support the same output in the same period."""
from __future__ import annotations

from datetime import date, timedelta
import math
import re

from . import competition_sources

QUESTIONS = {
    'business': ' Work backwards from paid output to the limiting physical resource, qualified labor, '
                'capital or permission. Find usable capacity, conversion losses, location and service dates. '
                'Read utilities, operators and counterparties as well as the issuer.',
    'challenge': ' Search for regulatory chokepoints, litigation, licenses and compliance costs. Identify '
                 'authority, jurisdiction, rule, effective date, appeals, proposed changes and relief. '
                 'Read the regulator or court itself. Who pays and can rivals obtain the same permission?',
    'expectations': ' Reconcile booked demand to capacity available at acceptance. Test what commissioning '
                    'delay or utilization would break the forecast, who can cancel and who funds idle assets. '
                    'Extend the constraint across the full forecast, including replacement and expansion capital.',
    'claims': ' Recheck permits, milestones and legal status against orders and subsequent disclosures. '
              'Separate already accrued costs, conditional refunds, pass-through and stranded commitments. '
              'Which entity owes the debt and can it use subsidiary cash? Check priority and dividend restrictions.',
}
FRAME = (' Find the binding constraint in place and time. Separate planned, contracted, connected, '
         'qualified and billable capacity. Compare the operating target to simultaneous usable inputs, '
         'including the customer’s own constraints. Identify which regulatory decision could change that limit.')
ARGUMENT = (' Explain the governing authority, whether a rule is proposed, effective or contested, '
            'who absorbs costs, what is already forecast and which constraint changes the cash path.')
REVIEW = (' Reconcile the last forecast year to cumulative capacity and funded expansion. Test access to '
          'cash at the actual obligor. Challenge full utilization on day one, missing complements or permits, and remedies that '
          'arrive too late. Reject adding several losses on the same units or treating a proposal as law.')
SPEC = """constraints is separate from supply_chain. Use single-line prose. For one material operating
target and jurisdiction give capacity {output,mode:average|deadline,start,end,target,sales_per_unit,
contribution,basis,mitigation,inputs}. Dates are inclusive YYYY-MM-DD. average means a constant level
of throughput over the period. deadline means units deliverable by the end. Use the same location,
service class and period. sales_per_unit is period sales per output unit in full model currency net of
cannibalization. contribution is an incremental fraction after avoidable cost. Cite issuer evidence for
basis. Explain demand, conversion, scope and who pays for idle inputs in mitigation.
inputs are complementary ceilings, never additive or sequential sources of loss. Each {name,unit,available,
per_unit,basis} has usable units at start, input required per unit of output, and a cited explanation.
Optional addition {quantity,on,stage:committed|conditional|announced}. Count only committed inputs from
the assumed usable date. Show the upside separately. Turn nameplate inputs into usable output before
comparing. If capacity is unknown, test a clearly labelled hypothetical supply limit. Do not invent facts.
In mitigation reconcile openings or throughput across the whole forecast to funded capacity, identify
the first unsupported year and show the extra capacity needed. Explain if no real constraint binds.
regulation {authority,jurisdiction,rule,source,status,effective_on,gross_cost,pass_through,embedded,basis,
transmission}. source is a dated external authority disclosure S# for the rule or court action. status is
proposed|adopted|effective|stayed|contested|repealed|pending. effective_on is YYYY-MM-DD or null if unknown.
Check scope, applicability, timeline and latest appeal. Stress an adverse cash operating expense in the same
period and currency as capacity, before pass_through (fraction). embedded is the NET expense already
forecast. Explain how much the company or customers bear and why. Cite subject evidence in transmission.
Include overlap, indicator (numeric public warning), review_by and decision at constraints top level. No
probabilities. Do not add overlapping losses. If unavailable, report unresolved rather than fabricate inputs."""


def _check(test, problem):
    if not test:
        raise ValueError(problem)


def _day(value):
    result = date.fromisoformat(value)
    _check(result.isoformat()==value,'Use calendar dates')
    return result


def _number(x, *, zero=False, limit=None):
    _check(type(x) in (int,float) and math.isfinite(x) and (x>=0 if zero else x>0)
           and (limit is None or x<=limit), 'Invalid units or fraction')
    return x


def _label(value):
    _check(isinstance(value,str) and 1<=len(value)<=140 and value.isprintable()
           and value.strip()==value and not re.search(r'[\[\]<>|*\x60]',value),'Invalid label')
    return value


def capacity(case):
    """Integrate the feasible output over simultaneous ceilings. No probability weights."""
    start, end = _day(case['start']), _day(case['end'])
    _check(start <= end and (end-start).days <= 3660, 'Invalid delivery window')
    stop = end+timedelta(days=1)
    target = _number(case['target'])
    unit_sales = _number(case['sales_per_unit'])
    margin = _number(case['contribution'],limit=1)
    mode = case['mode']
    _check(mode in ('average','deadline'), 'Specify a delivery convention')
    rows = case['inputs']
    _check(isinstance(rows,list) and 1<=len(rows)<=12,'Expected one to twelve input constraints')
    resources, keys = [], set()
    boundaries = {start,stop}
    for row in rows:
        name = _label(row['name'])
        key = ' '.join(name.casefold().split())
        _check(key not in keys, 'Repeated constraint')
        keys.add(key)
        available = _number(row['available'],zero=True)
        per_unit = _number(row['per_unit'])
        addition = row.get('addition')
        extra, ready, stage = 0, stop, None
        if addition is not None:
            extra = _number(addition['quantity'])
            ready = _day(addition['on'])
            stage = addition['stage']
            _check(ready >= start and stage in ('committed','conditional','announced'),
                   'Check addition stage and usable date')
            if ready < stop:
                boundaries.add(ready)
        resources.append((name,available,per_unit,extra,ready,stage))
    points = sorted(boundaries)
    periods = [(end,stop)] if mode=='deadline' else zip(points,points[1:])
    schedule = []
    for left,right in periods:
        weight = 1 if mode=='deadline' else (right-left).days/(stop-start).days
        ceilings = {}
        for name,current,quantity,extra,ready,stage in resources:
            increase = extra if ready <= left else 0
            ceilings[name] = [_number((current+x)/quantity,zero=True)
                              for x in (increase if stage=='committed' else 0, increase)]
        actual, potential = [min(target,min(row[i] for row in ceilings.values())) for i in (0,1)]
        binding = [k for k,v in ceilings.items() if v[0]==actual and actual<target]
        schedule.append(dict(on=left.isoformat(),weight=weight,usable=actual,conditional=potential,
                             binding=binding))
    gap = math.fsum((target-r['usable'])*r['weight'] for r in schedule)
    deliverable = math.fsum(r['usable']*r['weight'] for r in schedule)
    conditional = math.fsum(r['conditional']*r['weight'] for r in schedule)
    revenue = _number(gap*unit_sales,zero=True)
    return dict(deliverable=min(target,deliverable),conditional=min(target,conditional),shortfall=gap,
                sales_at_risk=revenue,ebit_at_risk=revenue*margin,schedule=schedule)


def regulatory_stress(row, cutoff):
    status = row['status']
    when = row['effective_on']
    _check(status in ('proposed','adopted','effective','stayed','contested','repealed','pending'),
           'Distinguish proposal, enactment, effective date and challenge')
    day = _day(when) if when is not None else None
    if status=='effective':
        _check(day and day <= _day(cutoff),'Check effective date')
    if status in ('proposed','pending'):
        _check(day is None,'A proposal has no operative date')
    if status=='adopted':
        _check(day is None or day>_day(cutoff), 'Recheck whether the rule already applies')
    gross = _number(row['gross_cost'])
    recovery = _number(row['pass_through'],zero=True,limit=1)
    retained = gross*(1-recovery)
    embedded = _number(row['embedded'],zero=True)
    _check(embedded <= retained or math.isclose(embedded,retained,rel_tol=1e-12),
           'Do not double count modeled costs or treat a saving as a risk')
    return dict(net_cost=retained,incremental=max(0,retained-embedded),status=status)


def _assessment(plan,result,sources,record,issued_on):
    from . import memo_style, risk_review
    cutoff = plan['valuation_date']
    replay = risk_review._replay(plan,result)
    ids, primary = risk_review._primary(sources,cutoff)
    events = competition_sources.verified(sources,cutoff)
    evidence = primary | (ids & events.keys())
    primary = {s['id'] for s in sources if s['id'] in primary
               and s.get('source_tier') in ('regulatory_primary','issuer_primary')}
    confirmed = primary | {k for k,v in events.items() if k in ids and v['stage'] in ('observed','shipped','authority')}

    def statement(value, require=None):
        line = risk_review._line(value)
        refs = set(re.findall(r'\[(S\d+)(?:#[^\]]+)?\]',line))
        _check(len(line)>=16 and '|' not in line and refs<=evidence and
               (require is None or refs & require),'Cite relevant dated sources')
        return line

    case = record['capacity']
    out = capacity(case)
    _check(_day(case['end']) >= _day(cutoff),'Use a forward operating target')
    unit = _label(case['output'])
    currency = replay['currency']
    style = memo_style.Style(currency)
    when = 'on average' if case['mode']=='average' else 'by the deadline'
    lines = [f"**{case['target']:,.6g} {unit} {when}.** {case['start']} to {case['end']}. "
             + statement(case['basis'],primary)]
    for item in case['inputs']:
        line = (f"**{item['name']}.** Assume {item['available']:,.6g} {_label(item['unit'])} available at the start. "
                + ('' if item['per_unit']==1 else f"Each unit of output requires {item['per_unit']:,.6g} {item['unit']}. "))
        more = item.get('addition')
        if more:
            line += f"Model a further {more['quantity']:,.6g} on {more['on']} ({more['stage']}). "
        required = confirmed if more and more['stage']=='committed' else evidence
        lines.append(line+statement(item['basis'],required))
    names = sorted({n for row in out['schedule'] for n in row['binding']})
    limit = 'Limits during the period include '+', '.join(names)+'.' if names else 'The tested inputs cover the target.'
    lines.extend([f"**Feasible output in this test.** {out['deliverable']:,.6g} {unit} {when}. {limit} "
                  f"Including conditional and announced additions on schedule gives {out['conditional']:,.6g}. "
                  f"At {currency} {case['sales_per_unit']:,.6g} in period sales per unit and "
                  f"{case['contribution']:.1%} contribution, the shortfall puts "
                  f"{style.amount(out['sales_at_risk'])} of sales and {style.amount(out['ebit_at_risk'])} of operating profit at risk.",
                  statement(case['mitigation'])])
    rule = record['regulation']
    policy = regulatory_stress(rule,cutoff)
    sid = rule['source']
    _check(sid in events and sid in ids and events[sid]['actor']==rule['authority'],
           'Identify the authority and its dated publication')
    event = events[sid]
    _check(event['stage']=='authority','Use the original authority publication')
    if rule['status'] in ('effective','adopted'):
        _check(not re.search(r'(?i)\b(?:proposed|proposal|would|draft|consultation|stayed|repealed|'
                             r'withdrawn|vacated|not (?:yet )?(?:in effect|effective)|suspended|enjoined)\b',
                             event['title']+' '+event['quote']),'Check whether the rule is in effect')
    if rule['effective_on']:
        _check(_day(rule['effective_on'])<=_day(case['end']),'Rule starts outside the case period')
    effective = 'Effective date '+rule['effective_on']+'.' if rule['effective_on'] else 'No operative date assumed.'
    lines.extend([f"**{_label(rule['rule'])} · {_label(rule['jurisdiction'])}.** {rule['authority']}, "
                  f"{event['date']} [{sid}]. Status at the cutoff is {rule['status']}. {effective} "
                  +statement(rule['basis']),
                  statement(rule['transmission'],primary),
                  f"**Separate regulatory sensitivity.** Assume {style.amount(rule['gross_cost'])} of operating cost "
                  f"with {rule['pass_through']:.1%} passed through. Of the {style.amount(policy['net_cost'])} "
                  f"retained, {style.amount(rule['embedded'])} is already forecast. Additional operating cost in that "
                  f"case is {style.amount(policy['incremental'])}.",statement(record['overlap'])])
    due = _day(record['review_by'])
    _check(due>risk_review._review_date(replay,issued_on) and risk_review._measured(record['indicator']),
           'Give a future review date and economic threshold')
    lines.append('**Review by '+due.isoformat()+'.** '+statement(record['indicator'])+' '+statement(record['decision']))
    return dict(markdown='\n\n'.join(lines),issues=[],computed=dict(capacity=out,regulation=policy))


def review(plan,result,sources,record,*,issued_on=None):
    if not record:
        gap = 'Physical or operating constraints and regulatory exposure remain open.'
    else:
        try:
            return _assessment(plan,result,sources,record,issued_on)
        except (ArithmeticError, AttributeError, IndexError, KeyError, TypeError, ValueError):
            gap = 'Recheck the delivery schedule, authority, legal status, operating cost and public warning.'
    return dict(markdown=gap,issues=[gap])
