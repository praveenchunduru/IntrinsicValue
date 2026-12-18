# Did the research improve the decision?

An excellent manuscript can be wrong. Track the accuracy of the business forecasts, the results of the entry decisions and the experience of an investor following the updates. Keep separate records for each. Editorial approval and a reviewer’s score have no bearing on the historical return.

## Run a quarterly review

At earnings, reconcile the prior thesis with the release, call and subsequent filing. Open a new edition even for a reaffirmed call. Keep the original memo, assumptions, forecast ledger, quote, decision, cutoff, source archive and code version intact. Link each new edition to its predecessor. Report the old and new forecasts, the signed surprises, what changed in value per share and what moved in the market price. State separately what a new buyer and an existing owner should do. A fresh-money pass does not imply an exit.

Use the annual filing to rebuild the history, competitive analysis and capital model. Between reports, reopen for evidence that could invalidate the thesis, including a covenant event, a material acquisition, a new competitor, a supply constraint, a regulatory decision or a change in capital needs. Price moves can put the security in range without changing the thesis.

The following command reads an existing edition and a supplied file of updates. It prints a work queue, with no network requests, scheduled jobs, trades or edits to the original.

```sh
python3 -m investmentideas.refresh path/to/packet --as-of 2026-05-12 --updates updates.json
```

This fictional file assumes the edition predates May 7.

```json
{
  "ticker": "XYZ",
  "events": [
    {"kind":"results","published":"2026-05-07","source":"First quarter earnings release"},
    {"kind":"filing","form":"10-Q","published":"2026-05-08","source":"First quarter quarterly report"},
    {"kind":"material","published":"2026-05-11","source":"Principal supplier capacity notice"},
    {"kind":"price","price":76,"currency":"USD","published":"2026-05-12","source":"Exchange close"}
  ],
  "observations": []
}
```

- Supply only evidence released after the edition date through the cutoff. Resolve same-day ordering separately. For observations use the [forecast ledger fields](../MEMO_STANDARD.md). A due forecast without an observation is awaiting evidence. Later editions cannot overwrite the target.
- Annual filings take priority over results and quarterly filings. The queue also lists events, dated risk checks and graded forecasts. A 15% move from the edition quote or a crossing of either five- or ten-year buffered price prompts review. Normalize for currency, splits and distributions before comparing quotes.
- Omit `--updates` for a calendar check. At 90 days the planner requests a source check even if no event was supplied. This fallback and the price threshold are review heuristics. Neither authorizes a trade. The planner has no news or market feed.

## Freeze the experiment

1. Define a point-in-time eligible universe, including names later acquired, bankrupt or delisted. Preserve the roster before scoring, along with stable security identifiers, share classes and symbol histories. Keep unassessable companies as abstentions with reasons in the evidence. A list of today’s successful companies cannot answer the question.
2. Choose a primary holding period aligned with the memo’s capital allocation decision. Use five and ten years where appropriate. Treat one and three years as diagnostics. Lock the benchmark, hurdle, trading costs, execution convention, currency, tax treatment and severity threshold before any outcomes. A sector-relative comparison is a separate study.
3. Rebuild inputs from first releases using public availability dates, including publication delays. Keep later restatements, hindsight narratives and adjusted prices out of the signal. Save the source snapshots and assumptions. A model trained on subsequent events can recognize the company even when browsing is off. Label historical simulations as reconstructions. Start a separate contemporaneous record for actual memos.
4. Reserve untouched issuers and later periods. A training label can enter a walk-forward fit only after its entire outcome window closed. Purge overlapping train and test windows. Select thresholds on development data, lock a version and evaluate once on the holdout. Reusing that holdout to tune another version makes it development data.
5. Archive the cohort, configuration, source digests and original decision bytes independently with the issue time. A SHA-256 checksum detects edits relative to the saved hash. It cannot establish when a call was made or whether a source was complete. Compare the frozen list with the eligibility roster before interpreting results.

## Score a frozen set of decisions offline

Run this synthetic example from the repository root. The entry rule must supply an explicit `buy`, `pass` or `abstain`. An editorial hold is never converted to a recommendation.

```python
from datetime import date, timedelta
from hashlib import sha256
from investmentideas.backtest import compare, freeze, score, wait_for_entry

policy = dict(rule="base-v1", benchmark="INDEX", hurdle=.09, cost_bps=10,
              material_gap=.02, years=[1, 3, 5], primary=5)
row = dict(issuer="ID-001", signal="2018-01-02", available="2018-01-02",
           evidence_sha256=sha256(b"synthetic source snapshot").hexdigest(), call="pass")
study = dict(kind="reconstruction", cohort="synthetic", policy=policy, decisions=[row])
base = freeze(**study)
candidate = freeze(**dict(study, policy=dict(policy, rule="variant-v1"),
                          decisions=[dict(row, call="buy")]))

# Two smooth synthetic wealth paths on a fictional weekday exchange.
start, end = date(2018, 1, 2), date(2023, 1, 3)
days = [start + timedelta(days=i) for i in range((end-start).days + 1)]
sessions = [d.isoformat() for d in days if d.weekday() < 5]
wealth = {k: {s: 100 * (1+r)**(i/261) for i, s in enumerate(sessions)}
          for k, r in [("ID-001", .12), ("INDEX", .08)]}
market = dict(sessions=sessions, wealth=wealth, as_of=end.isoformat())
print(score(base, **market)["horizons"]["5"]["summary"])
print(compare(base, candidate, **market)["horizons"]["5"]["changes"])
print(wait_for_entry(base, **market))
```

For linked initiations, use [decision_record](initiation-checks.md#record-decisions-before-observing-outcomes) and preserve the receipt for each decision. The backtest entry point checks the same panel using the supplied `reviews` and accepts only an explicit abstention on a held edition. A price review uses either linked entry threshold. Withheld entries do not trigger a review at the analyst’s illustration. The separate 15% price move trigger still applies.

For a legacy packet, call `investmentideas.backtest.edition_decision(packet, ticker="XYZ", issuer="ID-001", call="pass")` after verifying the explicit fresh-money recommendation. It binds the decision to the source ledger, memo, valuation, assumptions, input map, standard and forecast ledger. It cannot certify approval or publication. Keep drafts separate from issued recommendations.

For a recorded call, use `kind="recorded"` and include `issued` on every row. It must match the original actionable session. The daily interface requires verified exchange-session dates. Preserve the original timestamp separately and resolve timezone, after-hours and non-session publication before registration. Use distinct cohorts for initiations and subsequent updates. Never treat a reconstructed memo as a call issued in the past.

The caller supplies a complete independent trading calendar through the cutoff. For this US-equity implementation, gaps over four days around entry or exit require review, as do such gaps anywhere in a simulated allocation. Use split- and distribution-aware wealth series in a common currency. Record confirmed zero recovery as zero. Supply documented liquidation proceeds, merger consideration and subsequent reinvestment through the horizon. An absent quote remains missing. Missing endpoints, unresolved corporate actions and immature outcomes must stay visible. Report the unresolved count alongside every rate.

The decision uses the signal close, with market execution at the next session’s close. The price may cross back through the signal threshold before execution. Separately check slippage and unfilled orders for a limit-price strategy. The endpoint is the last session on or before the entry anniversary, scored only once the anniversary has passed or arrived. Both instruments pay the same fee on entry and exit. Net annual return is `((end/start) * (1-fee)/(1+fee)) ** (1/years) - 1`.

## Interpret the results

The combined test requires a strict win against both the hurdle and the benchmark. The scorer also reports each test independently. For example a stock that earns 11% when the hurdle is 9% and the index earns 12% is an absolute winner and a relative loser. Record both conclusions.

| Question | Measure |
| --- | --- |
| How many qualifying opportunities did we miss? | False negatives divided by all qualifying opportunities with a call |
| How many nonqualifying opportunities did we buy? | False positives divided by all nonqualifying opportunities with a call |
| How many buys disappointed? | False positives divided by buys |
| How much did the mistakes cost? | Annualized gap against the stronger hurdle, severity count and capital outcome |
| Did the rule avoid difficult cases? | Coverage among resolved outcomes, unrated winners, missing outcomes and eligibility roster reconciliation |

Empty denominators stay undefined. Compare always-buy, always-pass, a simple valuation screen and one change at a time. `compare` pairs identical dates, issuers, scoring policy and evidence. It exposes which calls changed and the corresponding cost or benefit. Report material errors in both directions. Inspect errors in revenue, margin, reinvestment, leverage, dilution and valuation separately, including cases where the price call was right for the wrong reason.

`wait_for_entry` follows one allocation from the first actionable date to the primary horizon. It owns the benchmark until the first buy, switches at the next close and holds that security. It charges both legs and measures peak-to-trough drawdown from daily liquidation values. This tests entry timing only. A full portfolio test would need explicit rules for exits, sizing, taxes, liquidity and simultaneous signals.

Repeated observations of one issuer can reflect a single cycle. Show unique issuers, calendar clusters, sector and initial valuation strata. Use non-overlapping starts as a robustness check and issuer- and time-block uncertainty estimates before making population claims. Publish paired results on the reserved sample, including downside severity and coverage. Do not change a production rule on the evidence of one memorable example.


## Proposed first independent study

These are proposed research choices. No broad sample has been scored.

- Start with all eligible US operating-company common shares on each historical selection date, including subsequent exits from the exchange. Require the original filings and quotes needed for a call. Keep failures in the roster and report why they could not be assessed. Test banks, insurers and other businesses that require different valuation models in separate groups.
- Lock a five-year primary test with a ten-year follow-up, a 9% nominal USD hurdle and SPY as the investable alternative. Report one- and three-year diagnostics separately. Reconcile both absolute and relative errors. Repeat the relative comparison against an investable sector alternative fixed on each selection date.
- Use an earlier period to design the rules. Reserve later dates and a disjoint set of issuer IDs for confirmation. Leave at least a full primary holding period between the last development entry and the first confirmation entry. Exclude every company used to develop a hand benchmark from the blind comparison. Keep familiar examples in a separate diagnostic panel.
- Group companies by sector, scale, capital intensity, starting profitability, growth, leverage and valuation using only contemporaneous data. Check separately for winners the screen is likely to miss and apparently cheap companies whose economics are already deteriorating. Never sample on the eventual return.
- Run the identical roster under the current decision rule, the simpler valuation screen, always buy and always pass. Test the entry cushion separately from the duration of competitive advantage. Record executable prices and run a separate limit-price variant. Score earnings-date decisions, a price-trigger variant and a single allocation separately.
- Decide what counts as an improvement before unblinding. A useful challenger should reduce economically large mistakes without relying on fewer decisions, more concentrated exposures or deeper losses. Publish both error rates, annualized opportunity gaps, loss tails, missed upside, drawdowns, turnover and uncertainty. If the trade-off remains ambiguous, keep the existing policy and log the question for prospective evaluation.

The [CFA Institute discussion of backtesting and simulation](https://www.cfainstitute.org/insights/professional-learning/refresher-readings/2026/backtesting-and-simulation) provides background on rolling tests, survivorship and look-ahead bias.

## Did the next close stay within the buy limit?

Use the synthetic `candidate` above. Before looking at outcomes, freeze one positive per-share ceiling for each buy and archive the plan and hash independently. The plan binds each issuer and signal date to its original evidence and the entire study. A changed study, stale evidence or an edited ceiling fails validation.

```python
from investmentideas import entry_limits

limits = entry_limits.freeze(candidate, ceilings=[
    dict(issuer="ID-001", signal="2018-01-02", evidence_sha256=row["evidence_sha256"], ceiling=100)
])

# Join observed closing prices only after freezing the limits.
report = entry_limits.audit(candidate, limits, sessions=sessions, as_of=end.isoformat(),
                            closes={"ID-001": {"2018-01-03": 101, "2018-01-04": 98}})
print(report["summary"])  # One unfilled buy. The later 98 is irrelevant.
```

Supply actual closes on the ceiling’s currency and share basis. Reserve total-return indexes for `backtest.score`. A next-session close at or below the ceiling counts as `within_limit`. A higher close counts as `unfilled` under this close-only convention. Neither result establishes an intraday fill or changes the call or its score. A pending session (`pending_entry`), absent close (`missing_price`) or gap over four calendar days (`calendar_gap`) stays unresolved.

## Did the forecast miss the business or the sale price?

Freeze a dated decision and all exclusions before opening the outcome file. Keep the same owners, financing, distributions, horizon, required return and price discount in both columns of a resale comparison. Shortening ten years to five is a separate experiment. Compare calls both on the full original roster and on common graded observations. Report the names moving into and out of abstention, along with missed winners, losing buys and unresolved events. Check the next executable purchase price against the signal limit separately.

An initiation now measures the sale price in multiples of after-tax operating profit. The latest four contiguous quarters must reconcile to the reported annual run rate. A plan with no trailing year can use a dated fiscal year if the cited history confirms its sales, currency and operating income. Missing trailing evidence cannot trigger an annual substitution. A missing comparison requires review even if the other horizon reconciles. The price includes net assets and claims once. The dividend stream stays fixed and all remaining cash goes to owners. An issuance or an interim funding need makes that horizon ineligible. A pass that depends on a lower multiple deserves as much scrutiny as a buy that needs expansion. Either change in the buffered decision raises a review finding. A flat multiple is a sensitivity derived from today's price. It supplies no independent estimate of fair value.

The second table solves for the final operating profit needed to clear the hurdle and discount. Take the required equity sale per share times shares, remove the fixed equity adjustment, then divide by the assumed sale multiple. Compare the annual growth from reported after-tax profit with the forecast. Repeat using the opening multiple. When even an unchanged multiple leaves a gap, quantify which combination of volume, price and cost could close it and what reinvestment that would require. When both marks clear, test how far profits could fall. These conditional calculations keep interim distributions unchanged. A new operating path must fund its own growth before it can inform the decision.

A flat expense ratio also requires interpretation. When two comparable annual gross and operating margins exist, the exhibit computes the change in sales that alone would restore the previous expense ratio. Compare that size with realized price and mix, and check units per paid hour or another physical measure before crediting productivity.

For a retrospective, call the following only after scoring the frozen book. Supply money in one currency and adjust shares and prices to the original split basis. Net wealth includes reinvested distributions and trading costs. This synthetic example starts with two shares outstanding and ten of net debt.

```python
from investmentideas.return_attribution import reconcile

result = reconcile(quote=50, entry=51, exit_price=75, net_wealth=83,
                   sales=100, profit=10, shares=2, adjustment=-10,
                   end_sales=150, end_profit=18, end_shares=1.8, end_adjustment=-5)
assert result["gain"] == 32
```

The terms add to the gain on one share. Change sales first at the original operating margin, then change the margin at the original market multiple. Reprice the business, update net assets, then spread the new equity across the final shares. A decline in shares can lift per-share value while debt rises. Read the two effects together. The calculation assigns interactions in this order and makes no causal claim. Acquisitions, changes in accounting and differences between diluted and end-of-period shares require separate checks. Missing evidence remains in a combined residual. Pass a corresponding result from investmentideas.resale.compare as forecast to reconcile the sale error separately from investor receipts.

Do not reset the hurdle or adopt a new rule on the same companies that suggested it. Specify what would disqualify the rule and repeat the comparison on different issuers and periods. Overlapping observations are dependent. Even a clean reconstruction cannot establish live performance.
