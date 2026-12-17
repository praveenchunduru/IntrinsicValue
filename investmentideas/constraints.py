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
Each input may have additions [{quantity,on,stage:committed|conditional|announced,ramp_days,source}].
Use one input for all tranches of the same resource. on is the first service date. Optional ramp_days
is the number of days from zero to full service, default 0 for immediate use. For committed tranches
give a separate S# source per tranche with observed counterparty or authority evidence of a signed
agreement or binding order specifying the quantity, unit and service date. Cite it in basis. Label
unsupported tranches conditional. Explain the conversion to usable units. Never invent commitments.
In mitigation reconcile openings or throughput across the whole forecast to funded capacity, identify
the first unsupported year and show the extra capacity needed. Explain if no real constraint binds.
Omit regulation when only testing capacity. Optional regulation
{authority,jurisdiction,rule,source,status,effective_on,gross_cost,pass_through,embedded,basis,
transmission}. source is a dated external authority disclosure S# for the rule or court action. status is
proposed|adopted|effective|stayed|contested|repealed|pending. effective_on is YYYY-MM-DD or null if unknown.
Check scope, applicability, timeline and latest appeal. Stress an adverse cash operating expense in the same
period and currency as capacity, before pass_through (fraction). embedded is the NET expense already
forecast. Direct expense may be zero. If the rule cuts a rival's costs, add rival_source (an observed
or shipped outside disclosure) and rival_savings in period currency. Cite both the rival and issuer in
transmission and explain switching, pricing and any forecast implications. Keep rival savings separate.
For any rule include overlap at constraints top level. Always give indicator (numeric public warning),
review_by and decision at constraints top level. No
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


def _additions(row):
    """Retain old single-tranche records without allowing two conflicting schedules."""
    if row.get('addition') is not None:
        _check('additions' not in row, 'Use addition or additions, not both')
        return [row['addition']]
    values = row.get('additions', [])
    _check(isinstance(values, list) and len(values) <= 120, 'Invalid list of additions')
    return values


def capacity(case):
    """Hypothetical schedule arithmetic. The reviewed exhibit screens commitments first."""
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
        tranches = []
        for addition in _additions(row):
            extra = _number(addition['quantity'])
            ready = _day(addition['on'])
            stage = addition['stage']
            ramp = addition.get('ramp_days', 0)
            _check(not (addition.keys()-{'quantity','on','stage','ramp_days','source'}),
                   'Unknown addition field')
            _check(type(ramp) is int and 0 <= ramp <= 3660, 'Invalid commissioning ramp')
            _check(ready >= start and stage in ('committed','conditional','announced'),
                   'Check addition stage and usable date')
            if ready < stop:
                tranches.append((extra, ready, stage, ramp))
                # The limiting complement can change on any day during a ramp.
                boundaries.update(ready + timedelta(days=d) for d in range(min(ramp+1, (stop-ready).days)))
        resources.append((name, available, per_unit, tranches))
    points = sorted(boundaries)
    periods = [(end,stop)] if mode=='deadline' else zip(points,points[1:])
    schedule = []
    for left,right in periods:
        weight = 1 if mode=='deadline' else (right-left).days/(stop-start).days
        ceilings = {}
        for name,current,quantity,tranches in resources:
            firm, upside = [], []
            for extra,ready,stage,ramp in tranches:
                if ready <= left:
                    fraction = min(1, (left-ready).days/ramp) if ramp else 1
                    (firm if stage=='committed' else upside).append(extra*fraction)
            ceilings[name] = [_number((current+math.fsum(values))/quantity,zero=True)
                              for values in (firm, firm+upside)]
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
    gross = _number(row['gross_cost'],zero=True)
    recovery = _number(row['pass_through'],zero=True,limit=1)
    retained = gross*(1-recovery)
    embedded = _number(row['embedded'],zero=True)
    _check(embedded <= retained or math.isclose(embedded,retained,rel_tol=1e-12),
           'Do not double count modeled costs or treat a saving as a risk')
    result = dict(net_cost=retained,incremental=max(0,retained-embedded),status=status)
    if 'rival_savings' in row or 'rival_source' in row:
        _check(isinstance(row.get('rival_source'),str), 'Name the rival disclosure')
        result['rival_savings'] = _number(row.get('rival_savings'))
    return result


def _supports_tranche(term, item, events):
    """Check the stored passage, not a label or an issuer's expansion objective."""
    source = term.get('source')
    event = events.get(source)
    if (not event or event['stage'] not in ('observed','shipped','authority')
            or event['date'] > term['on'] or f'[{source}]' not in item['basis']):
        return False
    quote = event['quote']
    if re.search(r'\b(?:no|not|unsigned|non[- ]?binding|proposed|draft|tentative|conditional|'
                 r'retir\w*|decommission\w*|withdraw\w*|reduc\w*|cut\w*|clos\w*|remov\w*|curtail\w*|'
                 r'pending|subject to|up to|terminat\w*|cancel\w*|suspended|revoked|may(?! \d)|could|'
                 r'expected|intend\w*|plan\w*|will sign|to sign|would)\b', event['title']+' '+quote, re.I):
        return False
    # A single clause must link the obligation, actual input units and start date.
    signed = (r'\b(?:(?:signed|executed|binding)\b.{0,45}\b(?:contract|agreement|order)|'
              r'(?:contract|agreement|order)\b.{0,30}\b(?:signed|executed|binding))\b')
    unit = re.escape(_label(item['unit']))
    amount = r'(?<![\w.,+-])(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?\s*'+unit+r'(?!\w)'
    day = _day(term['on'])
    dates = [term['on'], day.strftime('%B ')+str(day.day)+day.strftime(', %Y')]
    service = r'\b(?:on|from|starting|beginning|effective|commencing)\s+(?:'+'|'.join(dates)+r')\b'
    for clause in re.split(r';|\.\s+',quote):
        if not re.search(signed,clause,re.I):
            continue
        for match in re.finditer(amount,clause):
            units = float(match[1].replace(',','')+'.'+(match[2] or '0'))
            # A signing date before the quantity does not establish in-service timing.
            if units == term['quantity'] and re.match(r'\s*,?\s*'+service,clause[match.end():],re.I):
                return True
    return False


def _screen(case, events):
    issues, used, inputs = [], set(), []
    _check(isinstance(case['inputs'],list) and 1<=len(case['inputs'])<=12,
           'Expected one to twelve input constraints')
    for item in case['inputs']:
        tranches = []
        for term in _additions(item):
            if term['stage']=='committed':
                sid = term.get('source')
                if sid in used or not _supports_tranche(term,item,events):
                    issues.append(f"Treat {item['name']} on {term['on']} as conditional until a distinct "
                                  "signed counterparty agreement or binding order supports the quantity and date.")
                    term = dict(term,stage='conditional')
                else:
                    used.add(sid)
            tranches.append(term)
        row = dict(item, additions=tranches)
        row.pop('addition',None)
        inputs.append(row)
    return dict(case,inputs=inputs), issues


def _price_shortfall(case, out, replay):
    """One-off disruption with unchanged spending. Match the base DCF's annual cash dates."""
    from .valuation import _one_year_after
    base = replay['scenarios']['base']
    start, end = _day(case['start']), _day(case['end'])
    timing = replay.get('discounting',{}).get('timing',{})
    anchor = _day(timing.get('anchor_date') or replay.get('effective_valuation_date') or replay['valuation_date'])
    deadline = case['mode']=='deadline'
    first = end if deadline else start
    if first <= _day(replay['valuation_date']):
        return dict(status='unpriced', reason='Isolate future losses from output already earned at the cutoff.')
    # Allocate an average-throughput loss by lost unit-days. A missed delivery is
    # recognized on its deadline. This avoids charging the same loss every year.
    starts = [_day(row['on']) for row in out['schedule']] + [end+timedelta(days=1)]
    intervals = [(left,right,case['target']-row['usable'])
                 for left,right,row in zip(starts,starts[1:],out['schedule'])]
    days = (end-first).days+1
    rows = []
    for flow in base['cashflows']:
        if flow.get('phase','explicit') != 'explicit' or anchor >= end:
            break
        previous, anchor = anchor, _one_year_after(anchor)
        if anchor < first:
            continue
        lo, hi = previous+timedelta(days=1), anchor+timedelta(days=1)
        units = math.fsum(gap*max(0,(min(right,hi)-max(left,lo)).days)/days
                          for left,right,gap in intervals)
        lost = units*case['sales_per_unit']*case['contribution']
        fraction = flow.get('counted_fraction',1)
        if units*case['sales_per_unit'] > flow['revenue']*fraction:
            return dict(status='unpriced', reason='Sales at risk exceed the corresponding base forecast.')
        # Follow the model's zero floor on cash taxes and do not prorate a
        # second time when the service window is inside the first-year stub.
        tax = flow['cash_operating_tax']/flow['ebit'] if flow['ebit']>0 else 0
        saved = min(lost*tax,flow['cash_operating_tax']*fraction)
        rows.append(dict(year=flow['year'],ebit_loss=lost,tax_saved=saved,
                         pv_loss=(lost-saved)*flow['discount_factor']))
    if anchor < end:
        return dict(status='unpriced',reason='The delivery window exceeds the explicit cash flow forecast.')
    pv = math.fsum(row['pv_loss'] for row in rows)
    impact = _number(pv/base['diluted_shares'],zero=True)
    value = base['per_share_value']
    return dict(status='priced',base_per_share=value,loss_per_share=impact,
                stressed_per_share=value-impact,annual=rows)


def _assessment(plan,result,sources,record,issued_on):
    from . import memo_style, risk_review
    cutoff = plan['valuation_date']
    replay = risk_review._replay(plan,result)
    ids, primary = risk_review._primary(sources,cutoff)
    events = competition_sources.verified(sources,cutoff)
    evidence = primary | (ids & events.keys())
    primary = {s['id'] for s in sources if s['id'] in primary
               and s.get('source_tier') in ('regulatory_primary','issuer_primary')}
    events = {sid: event for sid,event in events.items() if sid in ids}

    def statement(value, require=None):
        line = risk_review._line(value)
        refs = set(re.findall(r'\[(S\d+)(?:#[^\]]+)?\]',line))
        _check(len(line)>=16 and '|' not in line and refs<=evidence and
               (require is None or refs & require),'Cite relevant dated sources')
        return line

    case, issues = _screen(record['capacity'],events)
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
        for more in item['additions']:
            ramp = more.get('ramp_days',0)
            timing = f'full use after {ramp} days' if ramp else 'immediate use assumed'
            status = more['stage']
            if status=='committed':
                sid = more['source']
                status += f" per {events[sid]['actor']} [{sid}]"
            line += f"Add {more['quantity']:,.6g} on {more['on']} ({status}, {timing}). "
        lines.append(line+statement(item['basis'],evidence))
    if any(term['stage']=='committed' for item in case['inputs'] for term in item['additions']):
        lines.append('Commitment checks use dated excerpts. Confirm the underlying contracts, '
                     'cancellation rights and commissioning assumptions before relying on delivery.')
    lines.extend(issues)
    names = sorted({n for row in out['schedule'] for n in row['binding']})
    limit = 'Limits during the period include '+', '.join(names)+'.' if names else 'The assumed inputs cover the target.'
    lines.extend([f"**Feasible output in this test.** {out['deliverable']:,.6g} {unit} {when}. {limit} "
                  f"Including conditional and announced additions on schedule gives {out['conditional']:,.6g}. "
                  f"At {currency} {case['sales_per_unit']:,.6g} in period sales per unit and "
                  f"{case['contribution']:.1%} contribution, the shortfall puts "
                  f"{style.amount(out['sales_at_risk'])} of sales and {style.amount(out['ebit_at_risk'])} of operating profit at risk.",
                  statement(case['mitigation'])])
    if out['shortfall']:
        price = out['valuation'] = _price_shortfall(case,out,replay)
        if price['status']=='priced':
            lines.append(f"**One-time shortfall.** The after-tax loss reduces the base value of "
                         f"{style.per_share(price['base_per_share'])} by {style.symbol}{price['loss_per_share']:.3g} "
                         "per share at the forecast discount rates. Assume lost orders are never recaptured. "
                         "Investment and terminal cash flow stay fixed.")
        else:
            gap = 'Capacity loss remains unpriced. '+price['reason']
            issues.append(gap)
            lines.append(gap)
    policy = None
    if record.get('regulation') is not None:
        try:
            policy, text = _rule(record,cutoff,events,statement,primary,style)
            lines.extend(text)
        except (ArithmeticError, AttributeError, IndexError, KeyError, TypeError, ValueError):
            issues.append('Recheck the rule, its authority, status, cost and transmission.')
            lines.append(issues[-1])
    due = _day(record['review_by'])
    _check(due>risk_review._review_date(replay,issued_on) and risk_review._measured(record['indicator']),
           'Give a future review date and economic threshold')
    lines.append('**Review by '+due.isoformat()+'.** '+statement(record['indicator'])+' '+statement(record['decision']))
    return dict(markdown='\n\n'.join(lines),issues=issues,computed=dict(capacity=out,regulation=policy))


def _rule(record,cutoff,events,statement,primary,style):
    rule = record['regulation']
    case = record['capacity']
    lines = []
    policy = regulatory_stress(rule,cutoff)
    sid = rule['source']
    _check(sid in events and events[sid]['actor']==rule['authority'],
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
    if 'rival_savings' in policy:
        source = rule['rival_source']
        rival = events[source]
        _check(rival['stage'] in ('observed','shipped'), 'Cite a rival operating disclosure')
        statement(rule['transmission'],{source})
        lines.append(f"Assume {rival['actor']} [{source}] saves {style.amount(policy['rival_savings'])}. "
                     "Any effect on the issuer’s sales, investment or advantage period requires a separate case.")
    return policy,lines


def review(plan,result,sources,record,*,issued_on=None):
    if not record:
        gap = 'Physical or operating constraints and regulatory exposure remain open.'
    else:
        try:
            return _assessment(plan,result,sources,record,issued_on)
        except (ArithmeticError, AttributeError, IndexError, KeyError, TypeError, ValueError):
            gap = 'Recheck the delivery schedule, authority, legal status, operating cost and public warning.'
    return dict(markdown=gap,issues=[gap])
