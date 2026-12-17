"""Synthetic receipts to exercise review mechanics. These are not actual KO judgments."""
from investmentideas import report_eval


# Keep these independent of the prompt, quotation and serial number.
REASONS = {
    'TH': ['The quoted price exceeds the upside case.', 'Bottler reinvestment limits route expansion.',
           'Route demand explains the competing forecasts.', 'Bond yields exceed the modeled payoff.',
           'A narrow price buffer leaves little room for error.'],
    'EX': ['The dated consensus precedes the call.', 'The margin gap explains the forecast difference.',
           'Repricing recurring costs isolates the share impact.', 'Reverse pricing implies sustained growth.',
           'Lower required returns also explain the premium.', 'The bullish target assumes cheaper financing.',
           'Holding the exit multiple fixed isolates operating gains.'],
    'BR': ['The comparison controls for channel mix.', 'The sample includes unsuccessful launches.',
           'Demand remains above midcycle levels.', 'Contract renewals extend pricing visibility.',
           'Regional peers leave the conclusion intact.'],
    'UN': ['Retail prices include local delivery.', 'The concentrate invoice isolates producer receipts.',
           'Extra shipments absorb handling costs.', 'Repeat orders confirm sustained demand.',
           'Higher concentrate sales explain margin gains.', 'Inventory growth absorbs additional cash.'],
    'ST': ['Store brands limit feasible price increases.', 'Shelf contracts protect retailer margins.',
           'Route density raises entry costs.', 'Additional capacity follows sustained excess returns.',
           'Observed switching rules out buyer lock-in.', 'The pricing test changes margin persistence.'],
    'MG': ['Shipments missed the prior guidance range.', 'Past rollout delays inform the schedule.',
           'Sales awards favor growth over cash returns.', 'Independent directors can block related deals.',
           'Returns include acquisition premiums.', 'The debt payoff dominates new investment.'],
    'OW': ['The filing separates gifts from sales.', 'Scheduled transactions weaken the signal.',
           'Voting control differs from cash rights.', 'The reported holding predates the quote.',
           'The original entry discount has closed.'],
    'EQ': ['Recurring charges reduce sustainable profit.', 'Receivables explain the cash shortfall.',
           'Longer asset lives inflate reported income.', 'Organic volume excludes acquired brands.',
           'Repurchases barely offset issued shares.', 'Downside coverage exceeds the payment schedule.'],
    'FC': ['The opening balance matches the filing.', 'Volume and pricing reconcile to sales.',
           'Installed capacity covers planned shipments.', 'Fixed costs decline relative to revenue.',
           'Peak working capital precedes collections.', 'Price sensitivity dominates volume uncertainty.'],
    'VL': ['Common equity excludes senior claims.', 'The hurdle reflects comparable capital costs.',
           'The stub excludes elapsed cash flows.', 'Diluted units reconcile the equity bridge.',
           'Sale proceeds offset disposed operations.', 'The liability estimate includes legal expenses.',
           'Peer prices bound the independent estimate.'],
    'DR': ['Continuing cash accounts for most value.', 'Distribution rights extend the advantage.',
           'Replacement capital covers equipment wear.', 'Margins fade as competitors expand.',
           'The required duration exceeds contract life.', 'Stable growth stays below the discount rate.'],
    'SC': ['The downside loses distribution contracts.', 'Fixed rates isolate the operating spread.',
           'The favorable case needs excessive weight.', 'Scenario weights reproduce the blended payoff.',
           'Refinancing pressure threatens equity recovery.', 'A liquidation check bounds the downside.'],
    'MO': ['Renewal disclosures should update expectations.', 'Falling retention contradicts durable demand.',
           'Volume surprises trigger the repricing rule.', 'Delayed savings push back the payoff.'],
    'EV': ['Source tables reconcile to reported quantities.', 'Estimates are separated from observations.',
           'Missing disclosures remain explicit gaps.', 'The saved inputs reproduce the scenario change.',
           'The opening states the decisive assumption.', 'The exhibit isolates capital requirements.'],
}


def grades(memo, prefix=''):
    # Use disjoint prose excerpts, skipping repeated boilerplate and tables.
    body=report_eval.manuscript_text(memo)
    excerpts=(line[i:i+70] for line in body.splitlines() if not line.startswith('|')
              for i in range(0,len(line)-69,70)
              if all(body.count(line[j:j+20])==1 for j in (i+5,i+25,i+45)))
    return [dict(id=row['id'], grade='met', anchor=next(excerpts),
                 note=prefix+REASONS[row['id'][:2]][int(row['id'][2:])-1])
            for row in report_eval.criteria()]
