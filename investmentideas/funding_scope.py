"""Financing diagnostics. Never add a cash trough twice or presume credit is available."""
import math
from datetime import date

from . import memo_style

CLAIMS = ('OperatingLeaseLiability', 'UnrecordedUnconditionalPurchaseObligation',
          'PurchaseObligation', 'GuaranteeObligations', 'SupplierFinance', 'RestrictedCash',
          'ContingentConsideration', 'MaximumPotentialAmountOfFuturePaymentsUnderGuarantees')
ISSUE_DISCOUNT = .20
CLAIM_MATERIALITY = .05


def _amount(n):
    if type(n) not in (float, int) or not math.isfinite(n) or n < 0:
        raise ValueError('Use finite nonnegative funding amounts')
    return n


def _price_issues(case, quote, schedule, discount):
    """Fully diluted stress. Include all new shares and only the PV of their proceeds.

    The DCF already includes each year's operating losses and the opening cash
    bridge. Neither is a second charge. Drawing a line adds an offsetting debt.
    """
    equity = case['equity_value']
    shares = case['diluted_shares']
    value = equity / shares
    priced = []
    for need in schedule:
        price = min(quote, value) * (1 - discount)
        new_shares = _amount(need['proceeds'] / price)
        shares = _amount(shares + new_shares)
        equity = _amount(equity + need['pv_proceeds'])
        # At par, rounding a quotient can otherwise show a tiny issuance gain.
        value = min(value, equity / shares)
        priced.append(dict(need, issue_price=price, new_shares=new_shares, per_share_value=value))
    return priced


def requirements(plan, cases):
    """Pre-financing, undiscounted cash trough by scenario, including the partial first year."""
    evidence = plan.get('funding_resources')
    cash = line = 0.
    if evidence is not None:
        if (not isinstance(evidence, dict) or set(evidence) != {'cash', 'undrawn', 'as_of', 'sources'}
                or not isinstance(evidence['sources'], list) or not evidence['sources']
                or not all(isinstance(s, str) and s for s in evidence['sources'])
                or date.fromisoformat(evidence['as_of']) > date.fromisoformat(plan['valuation_date'])):
            raise ValueError('Identify available cash and undrawn committed credit at the valuation date')
        cash, line = map(_amount, (evidence['cash'], evidence['undrawn']))
    quote = plan.get('market_price')
    results = {}
    for name, case in cases.items():
        cumulative = low = gap = 0.
        schedule = []
        for r in case['cashflows']:
            cumulative += r['fcff'] * r.get('counted_fraction', 1.)
            if cumulative < low:
                low, year = cumulative, r['year']
                # Retain intervening surpluses. Use each resource once, then
                # raise only the increase in the unfunded peak deficit.
                required = max(0., -low - cash - line)
                if required > gap:
                    proceeds = required - gap
                    factor = r.get('discount_factor', 1.)
                    if not 0 < factor <= 1:
                        raise ValueError('Check the issue date discount factor')
                    schedule.append(dict(year=year, proceeds=proceeds, pv_proceeds=proceeds * factor))
                    gap = required
        if low >= 0:
            continue
        row = dict(trough=low, year=year, cash=cash, undrawn=line, funding_gap=gap,
                   resources_verified=False, sources=evidence['sources'] if evidence else [],
                   issue_schedule=schedule)
        if gap:
            if case['equity_value'] <= 0:
                row['pricing_gap'] = 'The model gives common equity no positive value.'
            elif quote is None or not _amount(quote):
                row['pricing_gap'] = 'A positive market quote is missing.'
            else:
                row['issue_schedule'] = _price_issues(case, quote, schedule, 0.)
                row['discounted_issue_schedule'] = _price_issues(case, quote, schedule, ISSUE_DISCOUNT)
                issued = sum(issue['new_shares'] for issue in row['issue_schedule'])
                row['new_share_fraction'] = issued / (case['diluted_shares'] + issued)
        results[name] = row
    return results


def claims(plan, sources=()):
    """Enumerate relevant filed amounts. Related balances may overlap."""
    found = set()
    cutoff = date.fromisoformat(plan['valuation_date'])
    from .risk_review import _primary
    primary = _primary(sources, cutoff)[1]

    def collect(value, sid=''):
        if isinstance(value, list):
            for item in value:
                collect(item,sid)
        if not isinstance(value,dict):
            return
        k = str(value.get('concept','')).split(':')[-1]
        if k.startswith(CLAIMS):
            try:
                stamp = date.fromisoformat(value.get('instant') or value.get('end_date'))
                stamps = [date.fromisoformat(value[t][:10]) for t in
                          ('filed','filing_date','filingDate','filed_at','published_at','published_on') if t in value]
            except (TypeError,ValueError):
                return
            unit = str(value.get('unit') or 'check unit')
            amount = value.get('value',value.get('normalized_value'))
            ref = sid or value.get('source_id', '')
            if (stamp <= cutoff and all(stamp <= d <= cutoff for d in stamps) and k.isalnum() and
                    all(c.isalnum() or c in ' :_./-' for c in unit) and type(amount) in (int,float)
                    and math.isfinite(amount)):
                found.add((k, stamp.isoformat(),unit,amount,ref if ref in primary else ''))
        for item in value.values():
            collect(item,sid)

    collect(plan)
    for source in sources:
        if source['id'] not in primary or source.get('kind') != 'sec_facts':
            continue
        data = source.get('data') or {}
        as_of = (data.get('selection') or {}).get('as_of')
        try:
            if as_of is not None and date.fromisoformat(as_of) > cutoff:
                continue
        except (TypeError, ValueError):
            continue
        collect(data.get('reported_facts'),source['id'])
    return sorted(found)


def _allocated_claims(plan):
    """A source fact or a coincidentally equal total does not establish allocation."""
    bridge = plan.get('other_claims_bridge') or {}
    components = (bridge.get('components') or {}).values()
    total = (plan.get('actuals') or {}).get('other_equity_claims')
    currency = plan.get('currency')
    if (not components or bridge.get('currency') != currency or bridge.get('other_equity_claims') != total
            or bridge.get('amount_unit', 'currency_units') != 'currency_units'):
        return set()
    leases = (0 if bridge.get('finance_leases_included_in_net_debt')
              else bridge.get('reported_finance_lease_liabilities') or 0)
    values = [leases, bridge.get('additional_unidentified_claims', 0), *(c.get('value') for c in components)]
    if (any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in values)
            or not math.isclose(sum(values), total, rel_tol=1e-10, abs_tol=1e-6)):
        return set()
    return {(str(item.get('concept')).split(':')[-1], bridge.get('as_of'), currency, item['value'])
            for item in components}


def claim_issues(plan, result, sources=()):
    """Screen each latest balance separately. Never sum overlapping tags or deduct a face amount."""
    latest = {}
    for concept, day, unit, amount, _ in claims(plan, sources):
        key = (concept, unit.removeprefix('iso4217:'))
        if key not in latest or day > latest[key][0]:
            latest[key] = (day, set())
        if day == latest[key][0]:
            latest[key][1].add(amount)
    if not latest:
        return []
    equity = result['scenarios']['base']['equity_value']
    allocated = _allocated_claims(plan)
    issues = []
    for (concept, unit), (day, amounts) in latest.items():
        for amount in sorted(amounts):
            if not amount:
                continue
            if unit != plan.get('currency'):
                reason = 'Confirm the units before assessing materiality.'
            elif abs(amount) < CLAIM_MATERIALITY * equity or (concept, day, unit, amount) in allocated:
                continue
            else:
                reason = ('Reconcile this amount to the equity bridge or cash forecast. '
                          'Check for overlap before any deduction.')
            issues.append(f'{concept} on {day} ({unit} {amount:,.2f}). {reason}')
    return issues


def scope_lines(plan, result, sources=()):
    lines = []
    funding = result.get('funding_requirement', {})
    money = memo_style.Style(plan.get('currency'))
    if funding:
        note = ('**Funding after reinvestment.** This test uses cash before interest and dividends. '
                'Verify access to cash and credit, borrowing costs and issue terms.')
        if any(r.get('discounted_issue_schedule') for r in funding.values()):
            note += (' Each year the assumed issue price is the lower of the quote and the model value per '
                     'share after earlier issues. This stress counts all new shares and discounts each year’s '
                     'proceeds at the operating rate. Fees are excluded.')
        lines.append(note)
    for name, row in funding.items():
        text = (f"**Funding review · {name}.** The cumulative shortfall peaks at {money.amount(-row['trough'])} "
                f"in year {row['year']}.")
        if row['cash'] or row['undrawn']:
            text += (f" After {money.amount(row['cash'])} in cash and {money.amount(row['undrawn'])} in "
                     f"undrawn credit, {money.amount(row['funding_gap'])} remains to finance.")
        else:
            text += ' No opening liquidity assumed.'
        needs = row['issue_schedule']
        if needs:
            text += ' New funding by year is ' + ', '.join(
                f"Y{n['year']} {money.amount(n['proceeds'])}" for n in needs) + '.'
            if 'pricing_gap' in row:
                text += ' Dilution cannot be priced. ' + row['pricing_gap']
            else:
                stress = row['discounted_issue_schedule'][-1]['per_share_value']
                text += (f" New shares represent {row['new_share_fraction']:.1%} of final shares. "
                         f"Value after issuance is {money.price(needs[-1]['per_share_value'])} per share. "
                         f"Issuing at a {ISSUE_DISCOUNT:.0%} discount each year gives {money.price(stress)}.")
        lines.append(text)
    tagged = claims(plan,sources)
    if tagged:
        rows = ['**Other claims to reconcile before any further deduction.** The screen flags unmatched latest '
                f'balances of at least {CLAIM_MATERIALITY:.0%} of base equity. Reported balances may overlap.',
                '| Reported tag | Date | Units | Amount |', '|---|---|---|---:|']
        for k,day,unit,amount,sid in tagged:
            ref = f' [{sid}]' if sid else ''
            rows.append(f'| {k}{ref} | {day} | {unit} | {amount:,.2f} |')
        lines.append('\n\n'.join([rows[0], '\n'.join(rows[1:])]))
    return lines
