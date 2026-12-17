# What can go on the decision page

Initiations are experimental. Compare each forecast with management’s public targets, competitor economics and the business’s own history before accepting it. A value that reconciles arithmetically can still rest on an implausible margin, cost of capital or period of excess returns.

## What sets the reference price

A company can report rising profit while borrowing to pay shareholders. Follow the money first. The reference case pays out available cash after investment and net interest, then sells the remaining business at the fifth or tenth purchase anniversary. The model prices each sale from the future operating cash flows at that date. The valuation and resale tests share a terminal assumption. Their agreement provides no independent evidence that the terminal assumption is right.

The [synthetic KO exercise](../tests/public_runner/fixtures/decision/initiation-ko.json) is deliberately incomplete. The [locked test outputs](../tests/public_runner/fixtures/decision/initiation-ko-reference.json) preserve every open issue and both horizons. The quote is historical. Keep this edition on hold.

### Follow a receipt from the forecast to the owner

1. Start with gross financing debt and the plan’s pretax debt rate. Subtract the risk-free yield on selected cash, then apply the marginal tax rate. Include finance leases once. Interest can be negative for a company with surplus cash. Verify refinancing rates and the accessibility of reserves separately.
2. The historical DCF keeps its original balance sheet. The purchase-date estimate prorates the first year’s cash after interest. Assume prior owners received positive cash. Reduce reserves by any deficit, then increase debt if reserves run out. Also show the effect of retaining all cash. A recent reported balance should replace this approximation in research. A material deficit (2% of equity), retained surplus (5%), additional borrowing or a missing stub across dates requires reconciliation.
3. Blend each fiscal year with the next in proportion to the part already elapsed at purchase. Cash accrues evenly and goes to owners on anniversaries. The final partial year uses the continuing stream. Mark the remaining fiscal stub and future operations at the plan’s discount rates. Add selected cash and other investments and deduct debt and other claims once at sale. Only selected cash earns separate income.
4. For a shortfall, issue equity each year at the lowest of quote, trial price, rolled value per share and pre-issue equity per share. Existing reserves remain invested during the holding period. Share count increases before the sale. A temporary gap between fiscal periods needs separate financing evidence even if later cash covers the gap. The conditional test omits facility charges. Distress and nonpositive pre-issue equity require a separate analysis.
5. Solve for the price that earns the owner’s hurdle. Reprice share issues and any modeled buybacks at each trial price. Apply the safety margin once to the solved price and verify the resulting return. Compare the result with a sale at an unchanged opening P/E, holding the same share path. The opening multiple uses first fiscal year income after net interest. Each operating dispute gets its own resale calculation. The review distinguishes a change in the cash balance or borrowing before purchase from temporary liquidity and equity funding after purchase. A stale opening balance shared by all paths appears once.

### Capital allocation and resale assumptions

The history comparison uses three complete and comparable fiscal years of gross buybacks and dividends. It applies that split to annual available cash before excise. A separate analyst sensitivity uses the supplied dividend path. In repurchase mode, the opening premium or discount to rolled equity fades linearly to zero over ten years. Each share purchase and a selling owner receive the same price. In fixed-share mode, cash left after dividends stays on the balance sheet at zero yield. Both tests allow new shares to fund deficits. Share grants and changes in capital structure require separate review.

Supply `owner_model.mode` (`fixed_shares` or `repurchase`), `excise` as a fraction and `governing_years` (10 by default). A five-year mandate requires review. Omit legacy interest schedules and extension assumptions. The buyer illustration needs `buyer_growth`, `buyer_roe`, and `exit_pe["10"]` equal to (1 − growth / return on equity) / (hurdle − growth). The illustrative growth rate must be nonnegative, no higher than DCF long-run growth and below both the hurdle and incremental return. Explain all three rates with numbers and dated primary references in `basis`. Include `historical_pe` for ten annual observations or explain the omission in `history_gap`. Changing the buyer illustration, payout policy or analyst dividend cannot improve the reference price. An unreconciled illustration may block the table. Any supplied `decision_path` must tie to computed EPS, payouts, multiples and both sales.

## What requires review

The planner saves a digest of accepted scenario inputs, rationales, dates, financials, operating components, disputes and cited records. Revaluation cannot supply a missing original digest. An unchanged rationale, a space, or a supporting-field edit cannot refresh a changed forecast. A substantive edit still requires judgment. The digest detects changes and does not authenticate the analyst or source.

Check each year's base growth, margin, sales-to-capital and cash tax against both stress paths. A forecast above peak annual margin or upper-quartile comparable growth needs evidence. Compare the company’s value-to-price ratio with the house index and show the peak-margin and country-risk tests. A 5% change in base value calls for supporting evidence. These are review thresholds. They leave the cash flows and discount rate unchanged.

The relevant `forecast_evidence` records are `peak_margin`, `growth` and `country_risk`. Supply a primary `source_ref`, a measured `observation` matching a checksummed excerpt available by the cutoff, and a `mechanism` explaining the connection to the forecast. A human reviewer checks relevance, offsets and whether the economics warrant the assumption.

The separate funding stress uses cumulative operating cash before interest and dividends. Optional `funding_resources` includes `cash`, committed `undrawn`, `as_of` and `sources`. Each new trough requires only the incremental shortfall. Discount issue proceeds once against the already loss-inclusive DCF. Cap prices at the lower of the quote and the prior per-share model value, then test a 20% discount. This diagnostic and the anniversary equity model answer different questions. Never add their effects. Flag unmatched latest obligations of at least 5% of base equity for review. An obligation can already be in expenses or other claims.


If explicit `working_capital_ratio` is supplied, it multiplies the change in sales and may be negative. Sales-to-capital then means fixed capital only. Otherwise it covers both. Terminal ROIC remains inclusive. Reconcile the additional tagged claims before making any deduction. In particular, check whether rent already reduces earnings and whether current lease liabilities reduce recorded invested capital.

A strict strategy selection needs a `comparison` with one `metric`, `unit`, numeric `observed`, dated primary `source`, future ISO `period`, `comparator` and numeric `threshold`. Numeric `primary_prediction` and `alternative_prediction` must fall on opposite sides of that rule. The reviewer must still establish whether the source supports the inference. ST05 requires a pass. If the conclusion or disproof changes, the reader also sees the approved versions.

## Independent review

For a linked owner return, [assign a blind rebuild and seal the calculation](blind-review.md) before releasing the manuscript. Each reader supplies a method, forecast and terminal present values for the base and a dispute, and annual cash and sale proceeds at the quote and hurdle price. The evaluator compares the sealed results within documented bands and holds material differences for reconciliation. The coordinator verifies identity and access independently.

Changing any tracked reader file requires a new review. Rebuild old editions from their parent when the new evidence files are absent. The checkout printer verifies HTML before printing, then checks ordered text and positions. A human still needs to inspect charts and layout. See [delivery checks](delivery-checks.md) for the scope of the installed wheel.
## Record decisions before observing outcomes

Each permanent issuer ID gets one create-only file per issue day. Keep the returned hash in an independent, dated archive. Preserve coverage, including abstentions. A hold says that the evidence is incomplete. Mapping every hold to a pass would bias the measured false-negative rate.

```sh
python3 -m investmentideas.decision_record "$edition" --directory "$ledger" \
  --issuer ID-001 --call abstain
```

For an actual published buy or pass, supply the explicit call and repeat `--review path/to/completed.json` for at least two readers. Both reviews must clear the frozen edition. The coordinator must confirm the call, publication, actionable trading session and issuer identity. Review eligibility alone establishes none of those. The output's `decision` field fits the recorded cohort in the separate decision-backtests branch.

Freeze the opportunity set, benchmark, horizon, trading costs and hurdle before joining future total returns. Track false positives and false negatives against both the hurdle and benchmark, their severity, abstention rate and data gaps. Keep refreshed calls separate from initiations and distinguish reconstructed history from real decisions. A replay of selected historical examples cannot estimate the hit rate.
