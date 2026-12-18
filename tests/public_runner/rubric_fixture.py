"""Invented passages and reader comments for offline tests. Never grade a real manuscript."""
from investmentideas import report_eval


# A claim and a separate reader inference for each question, in rubric order.
PAIRS = """The reference price of USD 60 puts the shares above our five-year ceiling.|The price rules out a purchase throughout the holding period.
Bottler reinvestment cuts future cash available per share.|Reinvestment limits the price a buyer can justify for new routes.
Contract renewal dates depend on how many stores remain open.|Renewal timing makes rival demand projections credible.
Treasury bonds offer a higher expected payoff over the same horizon.|The bond payoff clears our hurdle without exposure to freight costs.
The price buffer disappears if shipping costs rise five percent.|Fuel uncertainty consumes the entire buffer before wages rise.
The outside consensus for the fiscal year dates to March.|The consensus estimates precede the unexpected warehouse closure.
The outside estimates exclude the latest freight increase.|Freight explains the cash difference after adjusting for shipment size.
The forecast gap costs another dollar per share in delivery fees.|Substituting the fees isolates the price effect of transport delays.
Reverse pricing requires monthly shipments to double to justify the quote.|Reverse calculation exposes an implausible acceleration in demand.
The quote also fits a lower risk premium with flat volume.|The premium explains why the alternative requires fewer deliveries.
A broker target assumes cheaper financing after the debt reset.|The dated target rests on optimistic bank terms.
The return at a constant valuation falls below the dividend yield.|The valuation change accounts for the entire expected gain.
The reference set matches starting sales and channel mix.|The comparison holds channel maturity roughly constant across regions.
Our sample counts failed launches in the denominator of observed outcomes.|The sample avoids selection bias from surviving brands.
Demand peaked before the last cycle ended in these regions.|Demand remains well above historical winter levels.
Contract renewal data show a longer duration for new customers.|The renewal pattern extends visibility into future shipments.
An alternative cohort in the west has similar observed prices.|The western cohort leaves our conclusion intact despite lower competition.
A retail purchase includes delivery to the customer and collection of empties.|The customer pays for convenience with each purchase.
The concentrate invoice excludes rebates retained by the retail channel.|Rebates explain the gap between gross spending and producer receipts.
Extra shipments absorb incremental handling costs before payment arrives.|These costs reduce the cash contribution of smaller orders.
Repeat orders account for half the growth in reported cases.|Repeat demand survives the expiration of discounts.
The segment mix shifted toward higher margin concentrate sales.|Concentrate explains the expanding gap between volume and profits.
Inventory costs vary across channels at matched revenue.|Inventory absorbs additional cash at the same turnover.
Store brands compete with this supplier as substitutes in smaller markets.|Store brands limit price increases through cheaper customer alternatives.
Shelf contracts allow retailers to keep higher margins at renewal.|Retailer margins reveal bargaining power despite wholesale inflation.
Dense routes create an obstacle to imitation by new distributors.|Sharing routes protects the advantage against smaller rivals.
A named rival has capacity to serve another district within months.|Spare capacity lets that rival compress rents quickly.
Observed switching across markets contradicts the proposed lock in.|Switching weakens the favored explanation despite bundled discounts.
The competitive pricing test changes the margin assumption by two points.|Pricing pressure shortens the period of elevated margins in the valuation.
Shipments fell well short of the original targets disclosed in April.|Shipments missed commitments despite a favorable holiday calendar.
The manager has a record of delays on comparable launches.|Those delays support a slower execution schedule for distribution.
Cash awards increase with sales even when owner returns decline.|Sales incentives reward discounting and excess inventory.
Independent directors can veto related party deals under the voting rules.|Directors can protect minority owners against asset transfers.
Acquisition premiums double the cost of these investments.|Including premiums cuts measured returns below deposit yields.
Repurchase prices now imply a lower payoff than debt reduction.|Debt retirement improves expected returns and restores borrowing capacity.
The annual filing separates sales from grants and tax withholding.|Sales reflect voluntary changes in exposure after payroll adjustments.
Scheduled transactions overlap with plan changes at the new office.|These scheduled changes weaken the signal from executive disposals.
Voting control rests with founders despite minority cash rights.|Control concentrates the decision to replace directors despite nominal holdings.
The fund cut its position before the latest reporting date.|The position change predates the rebound in share prices.
The original entry price reflected an unusually deep discount.|That discount has closed for a new buyer despite better economics.
Recurring charges depressed reported earnings for five consecutive years.|Persistent charges belong in the operating baseline despite restructuring claims.
Receivables consumed working capital while reported profit grew.|Receivables explain why cash available for dividends fell.
The useful life estimate adds three years to delivery equipment.|The estimate boosts reported profit without extending replacement schedules.
Organic volume separates sales growth from changes in ownership.|Organic figures exclude the impact of acquired brands on underlying growth.
Repurchases barely offset issuance of shares under employee awards.|Net shares changed little despite heavy cash spending.
Usable resources exceed scheduled debt maturities in weak seasons.|Cash resources protect creditors through a seasonal slump.
The latest reported quarter includes a month of unusually early orders.|Early orders reduce the remaining period forecast through pull forwards.
Volume and yield reconcile the forecast to actual shipment counts.|Volume explains the revenue increase despite weaker local pricing.
Installed capacity covers planned growth for two more seasons.|Capacity allows higher sales before additional machinery arrives.
Fixed costs decline as a share of sales once the routes fill.|Fixed costs explain the rise in incremental margin through scale.
Peak working capital arrives before the seasonal collections.|Working capital drives the timing of additional bank borrowing.
Price sensitivity exceeds volume sensitivity across measured ranges.|Sensitivity ranking gives pricing priority over shipment frequency.
The valuation assigns residual cash to common equity after interest.|Equity cash belongs to shareholders after the senior deduction.
Our comparable financing costs come from domestic distributors.|Financing reflects local currency risk despite multinational customers.
The partial year excludes cash flows through the last quarter.|The calculation removes receipts distributed before the quote from cash.
The equity bridge deducts senior claims before dividing by diluted shares.|The bridge reconciles the quoted amount after employee warrant conversion.
Sale proceeds offset taxes and lost cash flows from transferred assets.|The sale reduces pending exposure to warehouse closures.
The estimate includes legal fees and future obligations to former staff.|Future payments capture litigation costs absent from reported liabilities.
Peer returns imply a lower range for distributable earnings.|The independent range challenges aggressive assumptions on inventory.
Continuing cash flows explain most of the value beyond year ten.|Later cash dominates the answer despite weak near term pricing.
Distribution rights protect the returns on new capital in small towns.|Those rights delay competitive erosion where routes overlap.
Replacement investment covers equipment wear before funding growth.|Replacement spending protects the mature business against fleet failures.
The final margin converges toward the first continuing period estimate.|Margin pressure reflects growing competition as growth slows.
The required duration exceeds the remaining term of key contracts.|Duration relies on renewal despite cheaper substitutes.
Stable growth stays below the cost of capital in perpetuity.|The growth assumption leaves a spread for positive capital formation.
The downside case links lost distribution contracts to lower sales.|Lost contracts drive shareholder losses through fixed lease costs.
Fixed rates isolate the effect of different operating paths.|Holding rates constant removes the financing bias from the comparison.
The favorable outcome needs a probability above seventy percent.|Required probability exceeds the frequency of successful launches.
The scenario weights reflect three distinct outcomes over five years.|Weights reconcile the combined payoff despite uneven regional growth.
Refinancing pressure threatens dilution and recovery for common owners.|Refinancing makes the loss persistent despite stronger demand.
A competing model changes the treatment of abandoned equipment.|The model challenge captures liquidation costs omitted by management.
Renewal disclosures could change earnings expectations next quarter.|Renewal uncertainty keeps expectations low until contracts arrive.
The retention threshold can be observed in the annual renewal report.|Falling retention would favor the competing explanation over loyalty.
Volume surprises change operating assumptions only after two quarters.|Volume changes trigger investigation before any automatic forecast revision.
Delayed savings lower the holding period return over ten years.|Delayed cuts consume the expected return through idle payroll.
Source tables report units and quantities for both delivery channels.|The tables support the factual claims after removing exports.
The estimate excludes management aspirations from the reported figures.|Separating the estimate from observations avoids treating targets as receipts.
Missing disclosures leave the strongest conflicting evidence unresolved.|Missing records reduce confidence in the estimated recovery.
Saved calculation inputs include the original cost for each route.|The inputs let readers reproduce the effect of higher mileage.
The decisive assumption is that distributors can pass on rising costs.|The opening identifies the assumption behind the pricing dispute.
The exhibit compares capital spending in common units across the regions.|The exhibit highlights the effect of maintenance spending on dividends."""


def _rows():
    pairs = PAIRS.splitlines()
    rows = report_eval.criteria()
    assert len(pairs)==len(rows)
    for row, pair in zip(rows, pairs):
        title = 'Opening' if row['id'] in ('TH01','EV05') else row['domain']
        anchor, note = pair.split('|')
        yield dict(id=row['id'], grade='met', section=title, anchor=anchor, note=note)


def _passages():
    sections = {}
    for row in _rows():
        sections.setdefault(row['section'], []).append(row['anchor'])
    return sections


def illustrate(memo):
    sections = _passages()
    lead = '\n\n'.join(sections.pop('Opening'))
    chapters = ['## '+title+'\n\n'+'\n\n'.join(lines) for title,lines in sections.items()]
    return '\n\n'.join([lead,memo,*chapters])


def add_sections(draft):
    sections = _passages()
    draft['thesis'] += ' '+' '.join(sections.pop('Opening'))
    draft['sections'].extend(dict(title=title, paragraphs=lines) for title,lines in sections.items())
    return draft


def grades(memo, prefix=''):
    rows = list(_rows())
    for row in rows:
        assert row['anchor'] in memo
        row['note'] = prefix + row['note']
    return rows
