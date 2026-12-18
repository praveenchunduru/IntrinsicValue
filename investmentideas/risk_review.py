"""Review conditional impairment paths against a frozen operating valuation.

A verified citation identifies a document. The reviewer must check whether it
supports the causal claim, the size of the shock and the proposed response.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
import math
import re

from . import memo_style, strategy, valuation


SPEC = """Add a "risk" object. Use single-line prose and inline [S#] references.
{"cases":[{"case":"exact saved downside case name","kind":"operating|financing|governance|valuation|legal",
"mechanism":"documented exposure [S#] and how it changes a modeled input",
"indicator":"public disclosure and numerical threshold","review_by":"YYYY-MM-DD",
"response":"management action still feasible","cost":"what the response sacrifices",
"impairment":"permanent|recoverable|uncertain","recovery":"why cash is lost or how and when it returns"}],
"joint":{"case":"one of those cases","mechanism":"why two modeled shocks reinforce each other [S#]",
"overlap":"which exposure is already counted and where"},
"funding":{"liquidity":"accessible liquidity and limitations [S#]",
"maturities":"debt and other cash due, amount and horizon [S#]",
"refinancing":"capacity, covenant constraints and fallback cost [S#]"},
"limits":"missing evidence and what the model may miss"}
Use 2-4 distinct cases below base, including bear where applicable. Joint must
change one operating input and at least one other driver in the same case. Evaluate
permanent harm even if reported earnings recover. Give a future review deadline.
Cite primary evidence in each mechanism and funding field. Use explicit units for
thresholds. Give cash amounts for liquidity and maturities for the same scope
and state the maturity window. No hand-entered per-share impacts, probabilities or
summed sensitivities. Leave missing fields open rather than inventing facts.
When timing matters, especially for supplier or refinancing risk, add funding.calendar.
A financing case requires it. For one borrower and one stressed path, give
{"as_of":"YYYY-MM-DD","currency":"plan currency","cash":0,"blocked":0,
"undrawn":0,"reserved":0,"expires":"YYYY-MM-DD or null if no line",
"basis":"borrower, opening balances, transfer limits, backstops and assumptions [S#]",
"events":[{"date":"YYYY-MM-DD","inflow":0,"outflow":0,"basis":"amounts and assumptions [S#]"}]}.
Use currency units, never scaled millions. Replace placeholders with sourced amounts
or explicit stresses. Include inaccessible cash in cash and identify it in blocked. Reserve overlapping
capacity once in reserved. Do not repeat these amounts as outflows. Show at least
two dates through the relevant maturity. With a calendar, write funding.maturities
as one or more comma-separated entries like 'USD 1000000 due 2028-03-31 [S4]'.
Use unscaled amounts without thousands separators. Include each amount in the
same date's outflow. For pre-funded maturities covered by reserved credit,
identify the matching part of that payment as backed on the event. Show repayment
through line expiry if drawn. Credit is
then released for payment once. Separate legal restrictions and other backstops
from a management decision to keep capacity unused for a later maturity.
For supplier stresses, distinguish faster terms on future purchases from
acceleration of invoices already outstanding. Explain how many invoices
change terms and when. For temporary use of capacity, cite permitted uses,
notice, covenants, redraw conditions, timing of repayment and incremental
interest. Include costs and distributions. Separate payments from later
receipts. The calculation assumes no uncommitted refinancing."""


def _line(value):
    if (not isinstance(value, str) or not 1 <= len(value.strip()) <= 900 or
            re.search(r'[\r\n<>]|\]\s*\(|^\s*(?:#|!\[|\|)', value)):
        return ''
    return value.strip()


_NUMBER = r'(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)'
_CURRENCY = r'(?:[$€£¥₹₩]|\b(?:USD|CAD|EUR|GBP|JPY|CNY|RMB|HKD|TWD|AUD|INR|CHF|KRW|BRL|MXN))'
_AMOUNT = re.compile(
    rf'{_CURRENCY}\s*{_NUMBER}|(?<![\w.]){_NUMBER}\s*(?:{_CURRENCY}(?!\s*\d)|thousand|million|billion|'
    r'trillion|mn|mm|bn|[kmbt]|dollars?|euros?|pounds?|yen|yuan)\b', re.I)
_QUANTITY = re.compile(
    rf'(?<![\w.]){_NUMBER}\s*(?:%|×|(?:x|times|percent(?:age points?)?|bps?|basis points?|'
    r'points?|hours?|days?|weeks?|months?|quarters?|years?|units?|orders?|customers?|suppliers?|'
    r'vendors?|sites?|plants?|stores?|deliveries|shipments?|wafers?|chips?|boards?|cases?|'
    r'(?:service )?slots?|square (?:feet|meters?)|vehicles?|tonnes?|barrels?|licenses?|permits?|'
    r'ton(?:ne)?s?|[kmg]?wh?)\b)', re.I)
_HORIZON = re.compile(
    r'\b(?:20\d{2}|FY\s*(?:20)?\d\d|Q[1-4]|H[12]|(?:next|this|current|coming|following)\s+'
    r'(?:fiscal\s+)?(?:quarter|year|month)|(?:\d+|one|two|three|six|nine|twelve|eighteen|'
    r'twenty[- ]four)[ -](?:days?|weeks?|months?|quarters?|years?))\b', re.I)


def _measured(text, field='indicator'):
    """Require economic units. A filing, date, note or product ID is insufficient."""
    clean = re.sub(r'\[[A-Z]\d+(?:#[^\]]*)?\]|https?://\S+|'
                   r'\b(?:note|item|section|page|table|exhibit|form)\s*\d[\w.-]*|'
                   r'\b(?:10-[KQ]|8-K|20-F|40-F|6-K|13[DFG])\b', ' ', text, flags=re.I)
    if field in ('liquidity', 'maturities'):
        # Prefer explicit currency. Bare scales need either a cash context
        # or a sentence boundary, so counts cannot masquerade as funding.
        unit = r'(?:thousand|million|billion|trillion|mn|mm|bn|[kmbt])'
        money = re.compile(
            rf'{_CURRENCY}\s*{_NUMBER}|(?<![\w.]){_NUMBER}\s*'
            rf'(?:(?:{unit}\s*)?(?:{_CURRENCY}(?!\s*\d)|(?:dollars?|euros?|pounds?|yen|yuan)\b)'
            rf'|{unit}\b(?=\s*(?:$|[.,;)]|(?:due|matur\w*|outstanding|available|is|was|are|'
            r'of|by|in|within|falls?|comes?|cash|debt|loan|bonds?|principal|facility|credit|'
            r'notes?|revolver|payment|balance)\b)))', re.I)
        return bool(money.search(clean) and
                    (field != 'maturities' or _HORIZON.search(money.sub(' ', clean))))
    # The review schedule by itself is neither an exposure nor a threshold.
    clean = re.sub(r'\b(?:next|past|previous|last|every|following|coming|after|in|for)'
                   r'\s+(?:the\s+)?\d+[ -]+(?:calendar\s+|fiscal\s+|consecutive\s+)?'
                   r'(?:days?|weeks?|months?|quarters?|years?)\b', ' ', clean, flags=re.I)
    return bool(_AMOUNT.search(clean) or _QUANTITY.search(clean))


def _primary(sources, available):
    """Allow historical evidence available by the cutoff. Check current coverage separately."""
    if isinstance(available, str):
        available = date.fromisoformat(available)
    if not isinstance(available,date):
        raise ValueError('A cutoff date is required')
    ids = set()
    for source in sources:
        sid = source['id']
        if not isinstance(sid, str) or not re.fullmatch(r'S[1-9]\d*', sid) or sid in ids:
            raise ValueError
        ids.add(sid)
    primary = strategy.source_ids(sources)
    for source in sources:
        data = source['data'] if isinstance(source.get('data'), dict) else {}
        metadata = data.get('metadata') or {}
        if not isinstance(metadata,dict):
            ids.discard(source['id'])
            continue
        dates = (source.get('published_at'), source.get('published_on'),
                 data.get('published_at'), data.get('published_on'), metadata.get('filingDate'),
                 metadata.get('acceptanceDateTime'), metadata.get('published_at'), metadata.get('published_on'))
        if ((source.get('kind') in ('sec_filing','issuer_release','filing_supplement','attached_extract')
             or source['id'] in primary and source.get('kind')!='sec_facts')
                and not any(dates)):
            ids.discard(source['id'])
            continue
        for stamp in dates:
            if not stamp:
                continue
            try:
                if (isinstance(stamp,str) and re.match(r'^\d{4}-\d{2}-\d{2}(?:$|[T ])',stamp)
                        and datetime.fromisoformat(stamp.removesuffix('Z')).date() <= available):
                    continue
            except (TypeError,ValueError):
                pass
            ids.discard(source['id'])
            break
    return ids, ids & primary


def filing_issues(plan, sources, primary):
    """Check operating initiations against the periodic coverage windows in credit_archive.

    Age the period covered, so a recent filing about an old fiscal year cannot
    refresh it. Historical and replayed editions use their own valuation date.
    """
    try:
        cutoff = date.fromisoformat(plan['valuation_date'])
    except (KeyError, TypeError, ValueError):
        return [('filing dates', 'A valuation date is required to check filing coverage.')]
    from .inputs import issuer_primary_ids
    primary = issuer_primary_ids(sources, primary, plan.get('ticker'))
    annual = []
    quarters = []
    for source in sources:
        if (source.get('kind') not in ('sec_filing', 'regulatory_primary', 'filing_supplement')
                or not isinstance(source.get('id'), str) or source['id'] not in primary):
            continue
        data = source.get('data')
        meta = data.get('metadata') if isinstance(data, dict) else None
        if not isinstance(meta, dict):
            continue
        try:
            period = date.fromisoformat(meta['reportDate'])
            filed = date.fromisoformat(meta['filingDate'])
        except (KeyError, TypeError, ValueError):
            continue
        if not period <= filed <= cutoff:
            continue
        form = meta.get('form')
        if form in ('10-K', '20-F', '40-F'):
            annual.append((period, form))
        elif form == '10-Q':
            quarters.append(period)
    if not annual or (cutoff - max(annual)[0]).days > 460:
        return [('annual filing', f'Provide a primary 10-K, 20-F or 40-F filed by {cutoff} '
                'covering a fiscal year ending within the preceding 460 days.')]
    period, form = max(annual)
    if form == '10-K' and (cutoff - max([period, *quarters])).days > 150:
        return [('interim filing', f'Provide a primary 10-Q or newer 10-K filed by {cutoff} '
                'covering a period ending within the preceding 150 days.')]
    return []


def _diff(a, b):
    if isinstance(a, list) and isinstance(b, list):
        return len(a) != len(b) or any(_diff(x, y) for x, y in zip(a, b))
    if type(a) in (int, float) and type(b) in (int, float):
        return not math.isclose(a, b, rel_tol=1e-10, abs_tol=1e-10)
    return a != b


def _comparison_case(plan, replay, name, scenario):
    """Expose the same rates for constant-rate and explicit rate schedules."""
    case = replay['scenarios' if scenario else 'counterfactuals'][name]
    if 'terminal_rate' in case:
        return case
    inputs = plan['scenarios'][name] if scenario else case['effective_inputs']
    rate = inputs.get('wacc', (replay.get('discount_rate_calculation') or {}).get('applied_wacc'))
    if rate is None:
        raise ValueError
    return dict(case, terminal_rate=rate, terminal_growth=inputs['terminal_growth'],
                explicit_forecast_years=len(case['cashflows']),
                cashflows=[dict(row, discount_rate=rate) for row in case['cashflows']])


def _drivers(plan, name, scenario, benchmark, case):
    """Compare effective inputs, excluding defaults and results of the same shock."""
    base = plan['scenarios']['base']
    trial = plan['scenarios'][name] if scenario else plan['counterfactuals'][name]
    effective = trial if scenario else case['effective_inputs']
    changed = set()
    years = min(benchmark['explicit_forecast_years'], case['explicit_forecast_years'])
    pairs = list(zip(benchmark['cashflows'], case['cashflows']))

    def tax(row):
        return [row['tax_rate'], row.get('terminal_tax_rate', row['tax_rate'])]

    if _diff(tax(base), tax(effective)):
        changed.add('tax')
    if _diff(benchmark['terminal_growth'], case['terminal_growth']):
        changed.add('long-run growth')
    if (_diff(benchmark['terminal_rate'], case['terminal_rate']) or
            any(_diff(a['discount_rate'], b['discount_rate']) for a, b in pairs)):
        changed.add('discount rate')
    if ('terminal_roic' in trial and trial.get('terminal_roic_basis') != 'terminal_rate'
            and not trial.get('terminal_roic_follows_rate')
            and _diff(benchmark['terminal_roic_applied'], case['terminal_roic_applied'])):
        changed.add('return on new capital')
    if 'sales_to_capital' in trial:
        ratios = [valuation._sales_to_capital_ratios(row['sales_to_capital'], path['explicit_forecast_years'], name)
                  for row, path in ((base, benchmark), (trial, case))]
        if any(_diff(a, b) and case['cashflows'][i]['revenue_growth'] != 0
               for i, (a, b) in enumerate(zip(*ratios))):
            changed.add('capital efficiency')
    if 'rnd_share_path' in trial and trial.get('rnd_basis') != 'plan_rnd_line':
        # Only the final share enters the continuing-value R&D addback.
        def share(row):
            return (row.get('terminal_rnd_addback') or {}).get('stated_final_share', 0)
        if _diff(share(benchmark), share(case)):
            changed.add('research spending')

    model = plan.get('operating_model') or {}
    operating = model.get('scenarios', {})
    old = operating.get('base') or {}
    new = (operating.get(name) if scenario else trial.get('operating_overrides')) or {}
    # A component volume shock can move the consolidated margin through fixed
    # expenses alone. Count the component inputs instead of those derived totals.
    if not new and any(_diff(a['revenue_growth'], b['revenue_growth']) for a, b in pairs[:years]):
        changed.add('sales growth')
    if ((not new or model['earnings_mode'] == 'aggregate_ebit_margins') and
            any(_diff(a['ebit_margin'], b['ebit_margin']) for a, b in pairs[:years])):
        changed.add('margin')
    active = {item['name'] for item in model.get('components', []) if item['base_revenue'] > 0}
    for key, row in new.get('components', {}).items():
        if key not in active:
            continue
        for field, family in (('growth_rates', 'sales growth'), ('gross_margins', 'margin')):
            if field in row and _diff(row[field], old['components'][key].get(field)):
                changed.add(family)
    expenses = old.get('expenses', {})
    revised = new.get('expenses', {})
    lines = expenses.keys() | revised.keys() if scenario else revised.keys()
    if any(_diff(expenses.get(key, [0]*years), revised.get(key, [0]*years)) for key in lines):
        changed.add('operating expenses')
    for key in new.get('expense_shares', {}):
        # Holding the cost ratio fixed while sales fall changes dollars on its
        # own. Check the actual rebased cost and the ratio that produced it.
        costs = case['operating_forecast']['effective_component_inputs']['expenses'][key]
        for before, after, (a, b) in zip(expenses[key], costs, pairs):
            if _diff(before, after) and _diff(before / a['revenue'], after / b['revenue']):
                changed.add('operating expenses')
                break
    return sorted(changed)


_DRIVER_FIELDS = {
    'sales growth': ('growth_rates',),
    'margin': ('ebit_margins',),
    'operating expenses': (),
    'tax': ('tax_rate', 'terminal_tax_rate'),
    'discount rate': ('wacc',),
    'long-run growth': ('terminal_growth', 'terminal_growth_basis'),
    'return on new capital': ('terminal_roic', 'terminal_roic_basis', 'terminal_roic_follows_rate'),
    'capital efficiency': ('sales_to_capital', 'sales_to_capital_path'),
    'research spending': ('rnd_share_path', 'rnd_basis'),
}


def _without_driver(plan, benchmark, name, driver):
    """Reprice the same path with just one family of assumptions restored to base."""
    from copy import deepcopy

    trial = deepcopy(plan)
    scenario = name in trial['scenarios']
    row = trial['scenarios' if scenario else 'counterfactuals'][name]
    base = trial['scenarios']['base']
    model = trial.get('operating_model') or {}
    operating = model.get('scenarios', {})
    details = operating.get(name) if scenario else row.get('operating_overrides')

    def restore(target, original, fields):
        # An omitted counterfactual input inherits the base assumption.
        for field in fields:
            if scenario and field in original:
                target[field] = original[field]
            else:
                target.pop(field, None)

    restore(row, base, _DRIVER_FIELDS[driver])
    if details and driver in ('sales growth', 'margin', 'operating expenses'):
        old = operating['base']
        if driver == 'operating expenses':
            restore(details, old, ('expenses',))
            # Remove a ratio shock while keeping the case's sales path. A
            # change in dollars caused solely by lower sales is not a shock.
            for key in details.get('expense_shares', {}):
                details['expense_shares'][key] = [
                    cost / step['revenue'] for cost, step in
                    zip(old['expenses'][key], benchmark['cashflows'])]
        else:
            field = 'growth_rates' if driver == 'sales growth' else 'gross_margins'
            components = details.get('components', {})
            for key in list(components):
                restore(components[key], old['components'][key], (field,))
                if not components[key]:
                    del components[key]
            if not components:
                details.pop('components', None)
        if scenario:
            # Rebuild derived totals, including any margin change caused by mix.
            row.pop('growth_rates', None)
            if model['earnings_mode'] == 'gross_profit_less_expenses':
                row.pop('ebit_margins', None)
        elif not details:
            row.pop('operating_overrides')
    if not scenario and not row:
        return benchmark['per_share_value']
    trial['counterfactuals'] = {} if scenario else {name: row}
    prepared, _, _ = valuation.materialize(trial)
    actuals, definitions, _ = valuation._validated(prepared)
    if scenario:
        result = valuation._project(actuals, definitions[name])
    else:
        result = valuation._counterfactuals(prepared, actuals, definitions)[name]
    return result['per_share_value']


def _joint_effects(plan, benchmark, case):
    """Count a shock only if removing it improves the joint case's value.

    These conditional comparisons are not additive. For example, a lower
    turnover ratio releases cash on shrinking sales, but costs cash on growth.
    """
    adverse, offsets = [], []
    for driver in case['drivers']:
        try:
            restored = _without_driver(plan, benchmark, case['case'], driver)
        except (ArithmeticError, ValueError):
            # A hybrid path may violate a horizon or terminal-value constraint.
            continue
        if _diff(restored, case['per_share_value']):
            if restored > case['per_share_value']:
                adverse.append(driver)
            else:
                offsets.append(driver)
    return adverse, offsets


def _driver_names(labels):
    return ', '.join(labels[:-1]) + ' and ' + labels[-1] if len(labels) > 1 else labels[0]


def _replay(plan, result):
    from .report_eval import _matches, _quote_day
    replay = valuation.evaluate(plan)
    if (not _quote_day(plan, result) or replay['market_price'] <= 0 or
            any(not _matches(result.get(k), replay.get(k)) for k in
                ('scenarios','counterfactuals','currency','market_price','model',
                 'valuation_date','effective_valuation_date'))):
        raise ValueError
    return replay


def _review_date(replay, issued_on):
    """A fresh edition can revisit an old price. Its triggers still need to be actionable."""
    cutoff = replay['valuation_date']
    return max(date.fromisoformat(cutoff),
               date.fromisoformat(replay.get('effective_valuation_date') or cutoff),
               date.fromisoformat(cutoff if issued_on is None else issued_on))


def _reserve_test(rows, money):
    """Compare preserving credit for dated principal with temporary use.

    The upper bound releases only future backed tranches. A negative cash
    balance continues to consume capacity even after the maturity is paid.
    The sensitivity never changes the binding schedule or clears a finding.
    """
    constrained = [r for r in rows if r['future'] and r['early'] < 0]
    if not constrained:
        return ''
    tight = min(constrained, key=lambda r: r['early'])
    worst = min(rows, key=lambda r: r['early'] + r['future'])
    minimum = worst['early'] + worst['future']
    when = tight['date']
    required = tight['capacity'] - tight['early']
    end_required = max(Decimal(0), tight['capacity'] - tight['end'])
    available = tight['capacity'] + tight['future']
    if any(not math.isfinite(x) for x in (required, end_required, available, minimum)):
        raise ValueError
    verdict = (f"Even then the calendar falls short by {money(-minimum)} on {worst['date']}."
               if minimum < 0 else
               f"The smallest cushion would be {money(minimum)} on {worst['date']}.")
    return (f"**The maturity reserve affects the cash test.** "
            f"On {when}, cash needs imply {money(required)} of borrowing before receipts "
            f"and {money(end_required)} after them. The schedule leaves {money(tight['capacity'])} "
            f"available. If the borrower could temporarily use the {money(tight['future'])} "
            f"reserved for later principal, capacity that day would reach {money(available)}. "
            f"{verdict} This test keeps other backstops intact and pays each maturity in full. "
            "It assumes no costs beyond those in the schedule. Access depends on permitted uses, "
            "notice, draw conditions, repayment and interest. The original stress remains open.")


def _calendar(data, cutoff, style, ids, primary, *, maturities=None):
    """Stress one obligor. Capacity is a stock, never a periodic receipt.

    Removing expired capacity also requires any earlier draw to be repaid.
    Test payments before receipts on each date as a separate ordering stress.
    """
    keys = {'as_of','currency','cash','blocked','undrawn','reserved','expires','basis','events'}

    def day(raw):
        if not isinstance(raw,str) or date.fromisoformat(raw).isoformat()!=raw:
            raise ValueError
        return date.fromisoformat(raw)

    def amount(x):
        if type(x) not in (int,float) or not math.isfinite(x) or x<0:
            raise ValueError
        return Decimal(str(x))

    def source(raw):
        line = _line(raw)
        refs = set(re.findall(r'\[(S\d+)(?:#[^\]]+)?\]',line))
        if len(line)<16 or not refs<=ids or not refs & primary or '|' in line:
            raise ValueError
        return line

    if not isinstance(data,dict) or set(data)!=keys or data['currency']!=style.code:
        raise ValueError
    start = day(data['as_of'])
    basis = source(data['basis'])
    liquid = amount(data['cash'])-amount(data['blocked'])
    spare = amount(data['undrawn'])-amount(data['reserved'])
    expiry = day(data['expires']) if data['expires'] is not None else None
    if (start>cutoff or min(liquid,spare)<0 or bool(data['undrawn'])!=(expiry is not None)
            or (expiry and expiry<=start)):
        raise ValueError
    events = data['events']
    if not isinstance(events,list) or not 2<=len(events)<=48:
        raise ValueError
    # A free-form date range cannot certify that the stress includes
    # each payment. Reconcile amounts by due date, including shared dates.
    due = {}
    if maturities is not None:
        for term in maturities.split(','):
            entry = re.fullmatch(r'([A-Z]{3}) (0|[1-9]\d*)(\.\d+)? due (\d{4}-\d\d-\d\d) \[(S\d+)\]',term.strip())
            if not entry or entry[1]!=style.code or entry[5] not in primary or entry[5] not in ids:
                raise ValueError
            when = day(entry[4])
            due[when] = due.get(when,Decimal(0))+Decimal(entry[2]+(entry[3] or ''))
        if not sum(due.values()):
            raise ValueError
    # Include a facility expiry between payments even when the author omitted
    # that date. Otherwise fresh receipts could mask a refinancing gap.
    dates = {}
    prev = start
    reserved = amount(data['reserved'])
    for event in events:
        if not isinstance(event,dict) or set(event)-{'backed'}!={'date','inflow','outflow','basis'}:
            raise ValueError
        when = day(event['date'])
        incoming,outgoing = amount(event['inflow']),amount(event['outflow'])
        if when<=prev or not (incoming or outgoing):
            raise ValueError
        backed = amount(event.get('backed',0))
        payable = due.pop(when,Decimal(0))
        if payable>outgoing or backed>min(reserved,payable) or (backed and when>=expiry):
            raise ValueError
        reserved -= backed
        dates[when] = incoming,outgoing,source(event['basis']),backed
        prev = when
    if due or prev<=cutoff:
        raise ValueError
    if expiry and expiry<prev:
        dates.setdefault(expiry,(Decimal(0),Decimal(0),'Committed line expires.',Decimal(0)))
    def money(value):
        return style.price(float(value)) if 0<abs(value)<1 else style.amount(float(value))

    terms = f" through the day before {expiry}" if expiry else ""
    table = ['| Date | In | Out | Spare line | Payments first | Closing headroom | Evidence and assumptions |',
             '|---|---:|---:|---:|---:|---:|---|']
    rows = []
    opening_spare = spare
    # The validation loop leaves all unrelated encumbrances in reserved.
    future = amount(data['reserved']) - reserved
    for when,(incoming,outgoing,note,backed) in sorted(dates.items()):
        if backed:
            spare += backed
            future -= backed
            note += f' Payment uses {money(backed)} of the previously reserved line.'
        capacity = spare if expiry and when<expiry else Decimal(0)
        early = liquid-outgoing+capacity
        liquid += incoming-outgoing
        end = liquid+capacity
        if not all(math.isfinite(x) for x in (early,end)):
            raise ValueError
        rows.append(dict(date=when.isoformat(),early=early,end=end,capacity=capacity,future=future))
        amounts = ' | '.join(map(money,(incoming,outgoing,capacity,early,end)))
        table.append(f'| {when} | {amounts} | {note} |')
    low = min(rows,key=lambda row:row['end'])
    first = min(rows,key=lambda row:row['early'])
    issues = []
    sensitivity = _reserve_test(rows, money)
    qualifier = ' with the maturity reserve intact' if sensitivity else ''
    if low['end']<0:
        action = ("Verify temporary access or another committed remedy."
                  if low['future'] else "Verify a committed remedy.")
        label = qualifier if low['future'] else ''
        issues.append(f"Closing funding gap of {money(-low['end'])} on {low['date']}{label}. {action}")
    if expiry and prev<expiry and liquid<0 and spare>0:
        issues.append(f"Unpaid draw of {money(min(spare,-liquid))} at the last event. "
                      f"Extend the schedule through {expiry} or document earlier repayment.")
    if first['early']<min(0.,low['end']):
        label = qualifier if first['future'] else ''
        issues.append(f"Payments before receipts leave a gap of {money(-first['early'])} on {first['date']}{label}. Verify settlement timing.")
    lead = (f"**Liquidity between reporting dates.** On {start}, {money(data['cash'])} of cash includes "
            f"{money(data['blocked'])} unavailable. The {money(data['undrawn'])} undrawn line has "
            f"{money(data['reserved'])} reserved, leaving {money(opening_spare)}{terms}. {basis}")
    explanation = (f"The lowest closing headroom is {money(low['end'])} on {low['date']}, versus "
                   f"{money(rows[-1]['end'])} at the end. Payments first assumes each date’s outflows settle "
                   "before its receipts. Headroom includes remaining credit once. The test adds no refinancing "
                   "or automatic draw costs and makes no second deduction from equity.")
    detail = [lead,'\n'.join(table),explanation]
    if sensitivity:
        detail.append(sensitivity)
    return detail,issues


def review(plan, result, sources, risk, *, issued_on=None):
    """Produce a loss comparison and blocking gaps. Never change the model."""
    if not isinstance(risk, dict) or not risk:
        gap = 'No documented impairment paths or funding assessment.'
        return dict(status='incomplete', markdown=gap, issues=[gap], cases=[])
    try:
        return _review(plan, result, sources, risk, issued_on)
    except (ArithmeticError, KeyError, TypeError, ValueError, IndexError, AttributeError):
        gap = 'The impairment analysis requires a dated quote, matching valuation replay and valid evidence.'
        return dict(status='incomplete', markdown=gap, issues=[gap], cases=[])


def _review(plan, result, sources, risk, issued_on):
    replay = _replay(plan, result)
    cutoff = date.fromisoformat(replay['valuation_date'])
    issued = _review_date(replay, issued_on)
    ids, primary = _primary(sources, cutoff)
    quote = replay['market_price']
    benchmark = _comparison_case(plan, replay, 'base', True)
    base = benchmark['per_share_value']
    style = memo_style.Style(replay['currency'])
    issues, cases = [], []

    def prose(row, field, label, cite=False, measure=False):
        line = _line(row.get(field))
        refs = set(re.findall(r'\[(S\d+)(?:#[^\]]+)?\]', line))
        if len(line) < 12 or not refs <= ids or (cite and not refs & primary):
            issues.append(f'{label} needs a specific {field} with valid evidence.')
            return ''
        if measure and not _measured(line, field):
            requirement = {'liquidity':'a cash amount', 'maturities':'a cash amount and time horizon'}
            issues.append(f"{label} needs {requirement.get(field, 'a threshold with units')} for {field}.")
        return line

    rows = risk.get('cases')
    if set(risk) - {'cases', 'joint', 'funding', 'limits'}:
        issues.append('Unverified fields outside the risk record.')
    if not isinstance(rows, list) or not 2 <= len(rows) <= 4:
        issues.append('Identify two to four distinct downside paths.')
        rows = rows[:4] if isinstance(rows, list) else []
    seen, paths = set(), set()
    for i, row in enumerate(rows, 1):
        label = f'Risk {i}'
        name = _line(row.get('case')) if isinstance(row, dict) else ''
        scenario = name in replay['scenarios']
        if (not name or name in seen or scenario == (name in replay.get('counterfactuals', {}))
                or name == 'base'):
            issues.append(f'{label} needs a unique saved case name.')
            continue
        case = _comparison_case(plan, replay, name, scenario)
        value = case['per_share_value']
        path = (tuple((f['fcff'], f['discount_rate']) for f in case['cashflows']),
                case['terminal_fcff'], case['terminal_rate'], case['terminal_growth'])
        if path in paths or value >= base or not _diff(value, base):
            issues.append(f'{name} does not identify a distinct loss versus base.')
            continue
        paths.add(path)
        seen.add(name)
        kind = row.get('kind')
        damage = row.get('impairment')
        if kind not in ('operating','financing','governance','valuation','legal'):
            issues.append(f'{name} needs a risk category.')
            kind = 'unclassified'
        if damage not in ('permanent', 'recoverable', 'uncertain'):
            issues.append(f'{name} needs an impairment judgment.')
            damage = 'unresolved'
        deadline = _line(row.get('review_by'))
        try:
            if date.fromisoformat(deadline) <= issued:
                raise ValueError
        except ValueError:
            issues.append(f'{name} requires a future review deadline.')
            deadline = 'undated'
        details = {k: prose(row, k, name, k == 'mechanism', k == 'indicator')
                   for k in ('mechanism','indicator','response','cost','recovery')}
        allowed = set(details) | {'kind','impairment','case','review_by'}
        if set(row) - allowed:
            issues.append(f'{name} has unverified fields outside the impairment record.')
        drivers = _drivers(plan, name, scenario, benchmark, case)
        if not drivers:
            issues.append(f'{name} has no identified change in modeled drivers.')
        # Separate the cash shortfall inside the forecast from the change in
        # residual value. Neither component is itself a realized shareholder loss.
        shares = benchmark['diluted_shares']
        forecast = (case['pv_forecast_fcff'] - benchmark['pv_forecast_fcff']) / shares
        continuing = (case['pv_terminal_value'] - benchmark['pv_terminal_value']) / shares
        if (case['diluted_shares'] != shares or
                not math.isclose(forecast+continuing, value-base, rel_tol=1e-8, abs_tol=1e-7)):
            issues.append(f'{name} changes the equity bridge or share basis.')
            continue
        cases.append(dict(case=name, kind=kind, impairment=damage, review_by=deadline, drivers=drivers,
                          per_share_value=value, change_from_base=value-base, gap_to_quote=value-quote,
                          fraction_to_quote=value/quote-1, forecast_change=forecast,
                          continuing_change=continuing, **details))
    if len(cases) < 2:
        issues.append('Fewer than two distinct losses could be reproduced.')
    for key in ('mechanism','indicator'):
        if len(set(x[key].casefold() for x in cases)) < len(cases):
            issues.append(f'Distinguish each path with its own {key}.')
    cases.sort(key=lambda x:x['per_share_value'])
    lines = []
    if cases:
        lines.append(f"Conditional values in {replay['currency']} per share. The quote is {style.price(quote)} "
                     f"and the base case is {style.per_share(base)}. Each stress is compared with that same base.")
        table = ['| Stress | Value | Change from base | Gap to quote | Gap as % of quote |',
                 '|---|---:|---:|---:|---:|']
        for item in cases:
            table.append(f"| {memo_style.dispute_name(item['case'],replay)} | {style.per_share(item['per_share_value'])} | "
                         f"{style.per_share(item['change_from_base'], True)} | "
                         f"{style.per_share(item['gap_to_quote'], True)} | "
                         f"{memo_style.fmt(item['fraction_to_quote'],'+.1%')} |")
        lines += ['\n'.join(table), 'These alternatives can overlap. The gaps compare conditional values, '
                  'without adding losses or assigning odds. The contribution from later years depends on '
                  'the terminal assumptions.']
        if cases[0]['per_share_value'] < 0:
            lines.append('A negative equity value flags a funding gap. A shareholder without leverage '
                         'can lose at most the amount invested.')
        for item in cases:
            lines += [f"**{memo_style.dispute_name(item['case'],replay)} · {item['kind']} · {item['impairment']}**",
                      item['mechanism'],
                      f"**Present value change per share.** Forecast cash flows "
                      f"{style.per_share(item['forecast_change'], True)}, later years "
                      f"{style.per_share(item['continuing_change'], True)}.",
                      f"**Management response and cost.** {item['response']} {item['cost']}",
                      item['recovery'], f"**Review by {item['review_by']}.** {item['indicator']}"]
    joint = risk.get('joint') or {}
    coupled = next((r for r in cases if r['case'] == joint.get('case')),None)
    losses, offsets = ([], [])
    if coupled and len(coupled['drivers']) >= 2:
        losses, offsets = _joint_effects(plan, benchmark, coupled)
    operating = {'sales growth', 'margin', 'operating expenses', 'capital efficiency', 'research spending'}
    if len(losses) < 2 or not operating.intersection(losses):
        issues.append('A combined stress needs two distinct inputs that each reduce value in the same path, '
                      'including an operating input.')
    else:
        mechanism = prose(joint, 'mechanism','Joint stress',cite=True)
        overlap = prose(joint,'overlap','Joint stress')
        if mechanism == coupled['mechanism'] or mechanism == overlap:
            issues.append('Explain the interaction and avoid counting the same loss twice.')
        changes = 'Changed drivers include ' + ', '.join(losses) + '.'
        if offsets:
            changes = (f"Changes in {_driver_names(losses)} each reduce value. "
                       f"Changes in {_driver_names(offsets)} offset part of the loss.")
        lines += [f"**Combined stress in {memo_style.dispute_name(coupled['case'],replay)}.** {changes} {mechanism} {overlap}"]
    funding = risk.get('funding') or {}
    parts = [prose(funding,k,'Funding',cite=True,measure=k!='refinancing')
             for k in ('liquidity','maturities','refinancing')]
    if len(set(parts))!=3:
        issues.append('Separate cash available, cash due and the cost of refinancing.')
    lines.append('**Funding under pressure.** '+' '.join(parts))
    if set(funding)-{'liquidity','maturities','refinancing','calendar'}:
        issues.append('Unverified fields in the funding record.')
    if 'calendar' in funding:
        try:
            detail,gaps = _calendar(funding['calendar'],cutoff,style,ids,primary,maturities=parts[1])
            lines.extend(detail)
            issues.extend(gaps)
        except (ArithmeticError,TypeError,ValueError):
            issues.append('Reconcile the funding calendar with each dated maturity, payment, available resource and primary source.')
    elif any(case['kind']=='financing' for case in cases):
        issues.append('A financing case needs a dated funding calendar to test interim shortfalls.')
    lines.append('**What remains unknown.** '+prose(risk,'limits','Risk analysis'))
    if issues:
        lines.insert(0,'**Risk review remains open.** '+issues[0])
    return dict(status='incomplete' if issues else 'review', markdown='\n\n'.join(x for x in lines if x),
                issues=issues,cases=cases)
