# Review a linked initiation before seeing the memo

Use this offline workflow when the opening includes a computed owner return
(`standard.json` has a populated `economic_link`). The coordinator keeps the
frozen edition and its parent private. Use a separate reviewer for each
calculation and verify their identity and independence outside the software.

Keep the original summary, analyst inputs and manuscript together. The
evaluator, backtest and refresh planner also check these files for signs of
a computed owner decision. Removing the presentation or decision fields
cannot restore the analyst's illustrative entry prices. Only an abstention
can be recorded for an initiation without a cleared panel.
For an older packet without a computed owner decision, the backtest checks
the available model and quote dates and the sources cited by the manuscript
and model against the issue day. Preserve the original timestamp separately
to resolve publication order within a day.

## 1. Assign the reader

Run from a private working directory outside the edition. Substitute the
actual author and reader.

```sh
edition=/path/to/edition
python3 -m investmentideas.blind_review "$edition" \
  --author "Author" --reviewer "Reader A" > assignment-a.json
```

Give the reader only `assignment-a.json`. It contains the quote, policy,
dated financial inputs, forecasts, named dispute overrides and a blank
`rebuild`. Keep the manuscript, valuation outputs, reviewer grades, docket
and classifier results back until the calculation is sealed.

For an independent assessment of the assumptions, ask the reader to record
their own prior estimates and reasons before seeing even the assignment.
Keep that dated record separately. The supplied conventions constrain the
rebuild, so two matching answers can still reflect the same mistaken premise.

## 2. Calculate and seal

The reader returns a copy named `calculation-a.json`, filling only `rebuild`.
Keep full precision for intermediate figures and use decimal rates.

- In `method`, describe the forecast timing, continuing value, financing and
  resale calculation in your own words. Use at least eight distinct words.
- Choose one `case` from `inputs.disputes`. Apply its changes to the base
  assumptions. In `base_pv` and `case_pv`, give the present values of the
  explicit forecast and continuing business in whole currency units under
  `forecast` and `terminal`. Add nonoperating assets, deduct reported net debt
  and other claims, then divide by diluted shares. Record the two per-share
  results as `base` and `case_value`.
- For the governing `years`, compute per-share cash distributions on each
  purchase anniversary and sale proceeds after the last payment. Include
  one amount per year, including zeros. Use `market_dividends` and
  `market_sale` for the quoted purchase price. Record the annual rate that
  discounts those receipts to the quote in `annual_return`.
- Repeat at the price earning the hurdle. Recalculate any dilution at that
  trial price. Supply `hurdle_dividends` and `hurdle_sale`. Discount those
  receipts at the hurdle and apply the safety discount once to obtain
  `entry`. The [owner calculation](initiation-checks.md) describes the
  treatment of cash, debt and financing.

The coordinator seals the returned file before releasing the memo.

```sh
python3 -m investmentideas.blind_review "$edition" \
  --commit calculation-a.json > commitment-a.json
```

The command validates the reader's own arithmetic with rounding allowances
of half a cent and half a basis point. It makes no comparison with the
published answers at this stage. Keep the original response and the returned
SHA-256 digest separately. Repeat both steps with a new name and files for
each additional reader.

## 3. Reveal and grade

After collecting the commitments, give each reader their own form and the
same frozen memo and evidence. Leave the sealed fields unchanged. Complete
the [anchored review](../MEMO_STANDARD.md#obtain-an-independent-reading).
For each criterion, identify the section, quote the passage and explain how
it supports the grade. Check the underlying documents for the buyer and
every owner path, including the assumptions behind extrapolating a measured
fact. The automated checks can detect misplaced quotations and unrelated
wording but cannot establish whether a passage supports the proposed inference.

```sh
python3 -m investmentideas.report_eval "$edition" --family operating \
  --sheet --reveal calculation-a.json > review-a.json
python3 -m investmentideas.report_eval "$edition" --family operating \
  --grades review-a.json --require-ready > result-a.json
```

Read `rebuild.reviewer_minus_model` and `rebuild.unresolved`. Price differences
over 3% of model value (one-cent minimum) or return gaps over 25 basis points
hold the edition for reconciliation. A reversal at the quote or hurdle, or a
lost or reversed dispute direction, also triggers a hold. Differences over
10% in a forecast or terminal PV (one currency unit minimum) or 25% of
either resale (one-cent minimum) can expose offsetting errors even if the
totals agree. The wider sale band permits different splits between cash
distributions and resale proceeds while retaining the tighter checks on
return and entry.

Check each year's per-share differences under `market_dividends/1`,
`hurdle_dividends/1` and the following years. For each trial the evaluator
discounts these differences at the model's return for that trial and totals
increases and decreases separately. The smaller absolute total measures
the cash shifted between years. A shift over 3% of the quote or the
unbuffered hurdle price, respectively, with a one-cent minimum, needs
reconciliation even if the total present value is unchanged. These review
thresholds leave exact engine replay intact.
Preserve disagreements and explain them in the grades. A new edition needs
fresh assignments and calculations.

## Receipt custody

The coordinator's commands create read-only assignment and calculation
digests in a sibling directory named `.blind-review-<snapshot>`. One slot per
normalized reviewer name prevents accidental replacement. Keep this directory
beside the original edition when moving a review. The evaluator and panel
check the receipts independently of the supplied sheet. Missing or changed
receipts prevent clearance.

Someone with control of that directory can recreate receipts or read the
memo early. A local hash cannot authenticate people or prove when they saw
the memo. Keep the original digests in a separately controlled, dated record
and verify the actual review procedure before relying on the result.

### Detached signatures for external verification

When authenticated evidence is needed, use a signing process outside this
tool. The coordinator and each reviewer should hold separate signing keys
unavailable to the author. Verify their public key fingerprints through an
independent channel before issuing the assignment.

1. Have the coordinator sign the exact assignment file. Have the reader
   verify the detached signature before starting.
2. Have the reader sign the exact returned calculation. Verify it against
   that reader's key, check the snapshot and identities, then commit the file.
   Have the coordinator sign the commitment. Archive all files and signatures
   with a dated custodian outside the author's control before disclosure.
3. Have the reader sign the completed review after disclosure. Verify that
   signature and match the snapshot and commitment to the archived originals.
   Hold the review if any check fails. Preserve the original bytes, since
   reformatting JSON can invalidate a detached signature.

The CLI creates and checks local receipts only. It does not sign files,
verify external signatures or consult the dated archive. A valid signature
attests to the use of a key. It cannot establish when the reviewer first saw
the memo, whether reviewers collaborated or whether the analysis is sound.
