"""Financing diagnostics. Never add a cash trough twice or presume credit is available."""
import math
from datetime import date

from . import memo_style

# Totals, competing measurements and aliases in the same family may overlap.
CLAIM_FAMILIES = (
    ('OperatingLeaseLiability',),
    ('UnrecordedUnconditionalPurchaseObligation', 'PurchaseObligation'),
    ('GuaranteeObligations', 'MaximumPotentialAmountOfFuturePaymentsUnderGuarantees'),
    ('SupplierFinance',), ('RestrictedCash',), ('ContingentConsideration',),
    ('UnrecognizedTaxBenefits', 'UncertainTaxPosition'),
    ('LossContingency', 'LitigationAccrual', 'LitigationLoss'),
)
CLAIMS = tuple(prefix for family in CLAIM_FAMILIES for prefix in family)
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

    def collect(value, sid='', available=cutoff):
        if isinstance(value, list):
            for item in value:
                collect(item, sid, available)
        if not isinstance(value,dict):
            return
        k = str(value.get('concept','')).split(':')[-1]
        # Keep dated estimates but exclude flows such as annual additions to a tax reserve.
        estimate = k.startswith(('LossContingencyEstimate', 'LossContingencyRange'))
        if k.startswith(CLAIMS) and (not value.get('start_date') or estimate):
            try:
                stamp = date.fromisoformat(value.get('instant') or value.get('end_date'))
                stamps = [date.fromisoformat(value[t][:10]) for t in
                          ('filed','filing_date','filingDate','filed_at','published_at','published_on') if t in value]
            except (TypeError,ValueError):
                return
            unit = str(value.get('unit') or 'check unit')
            amount = value.get('value',value.get('normalized_value'))
            ref = sid or value.get('source_id', '')
            if (stamp <= available and all(stamp <= d <= available for d in stamps) and k.isalnum() and
                    all(c.isalnum() or c in ' :_./-' for c in unit) and type(amount) in (int,float)
                    and math.isfinite(amount)):
                found.add((k, stamp.isoformat(), unit, amount, ref if isinstance(ref, str) and ref in primary else ''))
        for item in value.values():
            collect(item, sid, available)

    collect(plan)
    for source in sources:
        data = source.get('data')
        if source['id'] not in primary or not isinstance(data, dict):
            continue
        try:
            if source.get('kind') in ('sec_filing', 'regulatory_primary'):
                filed = date.fromisoformat((data.get('metadata') or {}).get('filingDate'))
                if filed <= cutoff:
                    collect(data.get('inline_facts'), source['id'], filed)
            elif source.get('kind') == 'sec_facts':
                selection = data.get('selection') or {}
                if not isinstance(selection, dict):
                    continue
                as_of = selection.get('as_of')
                if as_of is None or date.fromisoformat(as_of) <= cutoff:
                    collect(data.get('reported_facts'), source['id'])
        except (TypeError, ValueError):
            continue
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


def _smaller_balances(families, threshold):
    """Use one measure per unflagged family, pairing only matching current/noncurrent parts."""
    for rows in families.values():
        latest = max(day for day, _, _ in rows)
        balances = {}
        for day, concept, amount in rows:
            if day == latest:
                balances[concept] = max(balances.get(concept, 0), abs(amount))
        if max(balances.values()) >= threshold:
            continue
        choices = [(amount, concept) for concept, amount in balances.items()]
        for concept, amount in balances.items():
            if concept.endswith('Current'):
                other = concept.removesuffix('Current') + 'Noncurrent'
                if other in balances:
                    choices.append((amount + balances[other], concept + ' + ' + other))
        amount, label = max(choices)
        if amount:
            yield amount, f'{label} on {latest}'


def claim_issues(plan, result, sources=()):
    """Screen individual exposures and groups of smaller claims. Never deduct a face amount."""
    latest = {}
    for concept, day, unit, amount, _ in claims(plan, sources):
        key = (concept, unit.removeprefix('iso4217:'))
        if key not in latest or day > latest[key][0]:
            latest[key] = (day, set())
        if day == latest[key][0]:
            latest[key][1].add(amount)
    if not latest:
        return []
    threshold = CLAIM_MATERIALITY * result['scenarios']['base']['equity_value']
    allocated = _allocated_claims(plan)
    families = {}
    issues = []
    for (concept, unit), (day, amounts) in latest.items():
        family = next(group for group in CLAIM_FAMILIES if concept.startswith(group))
        for amount in sorted(amounts):
            if unit != plan.get('currency'):
                if not amount:
                    continue
                reason = 'Confirm the units before assessing materiality.'
            else:
                if (concept, day, unit, amount) in allocated:
                    continue
                families.setdefault(family, []).append((day, concept, amount))
                if not amount or abs(amount) < threshold:
                    continue
                reason = ('Reconcile this amount to the equity bridge or cash forecast. '
                          'Check for overlap before any deduction.')
            issues.append(f'{concept} on {day} ({unit} {amount:,.2f}). {reason}')
    smaller = list(_smaller_balances(families, threshold))
    total = sum(value for value, _ in smaller)
    if smaller and total >= threshold:
        labels = ', '.join(label for _, label in smaller)
        issues.append(f"Combined claims reach {plan['currency']} {total:,.2f} ({labels}). "
                      'Reconcile potential overlap with each other, the equity bridge and cash forecasts '
                      'before any deduction.')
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
                f'balances reaching {CLAIM_MATERIALITY:.0%} of base equity individually or together. '
                'Reported balances may overlap.',
                '| Reported tag | Date | Units | Amount |', '|---|---|---|---:|']
        for k,day,unit,amount,sid in tagged:
            ref = f' [{sid}]' if sid else ''
            rows.append(f'| {k}{ref} | {day} | {unit} | {amount:,.2f} |')
        lines.append('\n\n'.join([rows[0], '\n'.join(rows[1:])]))
    return lines
