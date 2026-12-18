# Reviewing an investment memo

**The initiation workflow is experimental.** Read the [decision and evidence checks](docs/initiation-checks.md)
before interpreting a computed return. A reproduced price alone cannot support an investment decision.

Use this standard to decide whether a particular manuscript is ready for an editor.
A reader should be able to identify the disputed business assumption, see what it
changes per share and name the next public result that would reverse the decision.

| Stage | Command | What it establishes |
| --- | --- | --- |
| Research | `python3 -m intrinsicvalue TICKER --memo --thesis FILE` | A full run starts from an approved hypothesis and asks a different model to challenge it. This can incur model fees. |
| Existing review | Add `--require-final` to the research command | An unfinished native review returns exit code 2. This workflow remains available without a thesis. |
| Offline evaluation | `python3 -m investmentideas.report_eval RUN --family operating` | Rechecks the saved model, sources, strategy, prior findings and independent grades. Runs the ten gates when `standard.json` is present. |
| Strict evaluation | Add `--require-ready` to the evaluator | Always runs the ten gates and the capital impairment review. A hold returns exit code 2 even when the native review passed. |

The best result is **eligible for editorial review**. An editor still checks the
evidence, judgments and publication decision. The evaluator reads local files and
prints JSON. It stays offline unless you explicitly enable paid Jev review.

For a new full CLI run with `--require-final`, the free key check also compares
the available key limit with the planning reserve for the first draft and
review. A shortfall pauses before the first paid call. Later revisions may
still exceed the remaining allowance. HTTP 403 can indicate a provider
budget or access restriction. Preserve the existing run and ledger.

## Record the hypothesis before research

The following fictional `thesis.json` shows all eight keys. Replace the example
with a real approval for the ticker before collecting evidence.

```json
{
  "ticker": "TEST",
  "thesis": "Delivery costs will rise as stores place smaller orders.",
  "market_belief": "The market expects stable delivery costs.",
  "why_different": "New stops add fewer cases per trip.",
  "falsifier": "The thesis fails if cases per stop rise above 20.",
  "cruxes": ["Delivery cost per stop", "Price sensitivity of orders", "Fleet utilization"],
  "approved_by": "Example analyst",
  "approved_on": "2020-02-09"
}
```

Use an uppercase ticker matching the command, a one-sentence thesis, a different
market belief, a falsifier containing a number and three distinct disputes.
Allow at least 12 characters for each statement and dispute. Supply a nonblank
approver and a real ISO date on or before the run starts. Keep the UTF-8 file and
its JSON serialization within 12,000 bytes. Extra keys are rejected.

For example, with a genuine MSFT brief and SEC contact configured, first run
`python3 -m intrinsicvalue MSFT --memo --thesis thesis.json --dry-run`.
This collects inputs without model fees. For an authorized paid run, follow the
[fresh research instructions](AGENTS.md#fresh-research-requests) with the same
brief and models. The thesis applies to full research. It is incompatible with
`--quick` and `--revalue`.

The runner saves `thesis.json` and records `thesis_sha256` and `started_at` in
`run-identity.json`. The brief sent to research models omits the approval name and
date. The challenge stage uses a reviewer model distinct from the writer and saves
`opposition.json` with `author`, `opponent` and `text`. Treat its claims as hypotheses
to check. A different model ID alone cannot establish independent judgment.
Keep the original files and spending ledger for retries. Changing the thesis or
review model changes the run identity.

## Trace the risk to one share

Start with the event that would permanently reduce what a shareholder can collect.
Identify a counterparty, the cash it can withdraw, what management could do in time
and what it would give up. Write down the observable result that would change the
judgment. Use a named downside alongside the bear case. At least one case must
combine an adverse operating assumption with a second adverse driver. Restore
one driver at a time and reprice the joint case. If unwinding the driver makes
the case worse, the driver cushions the loss and cannot count as a second shock.
The reviewer checks whether the changes belong together and their sizes are
credible. A review date must follow the valuation and the edition date.

For each business, look past the first supplier. Two AI assemblers may rely
on the same memory packaging line. In retail, one missing part can cost the
entire order. Track alternative capacity, qualification time, prepaid orders,
inventory funding and who absorbs cancellations. Connect the constraint to
a saved sales, margin or reinvestment case. A claim of limited exposure needs
a quantified bound on cost, time lost or business at risk. A supplier count
or share alone leaves the question open.

### Collect the available record

Set `SEC_CONTACT_EMAIL` privately for SEC access. The following example makes no
model calls. Choose a fresh output directory. Read `coverage.json` before deciding
whether to rely on the archive.

```sh
python3 -m investmentideas.credit_archive MSFT --out credit --include-current --include-events
python3 -m intrinsicvalue MSFT --memo --thesis thesis.json --sources credit/sources.json --dry-run
```

The collector checks recent submissions for the latest annual filing, subsequent
quarters, proxy, bond terms, prospectuses and selected current reports for
facility exhibits. The runner ordinarily retrieves the latest annual
and quarterly filings, so `--include-current` also adds those to the supplement.
Read amendments separately. A foreign issuer can
require different interim sources. The supplement fits up to 19 records within the
runner's 3 MB limit. It retains excerpts when the entire text will not fit. Missing
documents and the search limits are recorded. Review the quarter sequence, rating
actions, event calendar, subsequent filings and exhibits against the issuer's record.

With `--include-events`, the collector also looks for presentations and transcripts
in up to eight recent Item 7.01 or 8.01 filings within 548 days. It checks linked
EX-99 exhibits in the same accession and dates them by filing date. A press
announcement, image-only slides and a PDF without accessible filing text leave
gaps. Check the issuer's event site for those and for unfiled appearances.

Add `--manifest events.json` to include public text from investor days, conference
presentations, earnings calls, annual meetings or credit records. Add `--local-only`
to work entirely offline. Each entry names a UTF-8 text file under the manifest's
directory. Verify the issuer, publication date, public URL and attribution before
supplying the file. Use only public text you can share with the research provider.

```json
[
  {"category":"conference","published_on":"2025-05-07","title":"Fictional conference",
   "file":"remarks.txt","url":"https://example.com/remarks","source_tier":"issuer_primary"},
  {"category":"rating_action","published_on":"2025-05-09","title":"Fictional rating action",
   "file":"rating.txt","url":"https://example.com/rating","source_tier":"agency_primary"}
]
```

### What must reach the decision

| Question | Evidence and judgment |
| --- | --- |
| What breaks first? | Name the binding supplier, distribution, technology or service dependency. Check common upstream facilities, qualification time, inventory cover, prepayments, capacity and cancellations. For AI infrastructure, follow the constraint from yields, memory, packaging, tools or power to customer acceptance. |
| Who funds the shortfall? | Align unrestricted liquidity, maturities and covenants by date and legal entity. Reconcile commercial paper with its backstop, trade finance with payables and guarantees with recorded debt. Check indirect exposure to private lenders through financed customers and suppliers. |
| What is enforceable? | Reconcile remaining performance obligations with recognized revenue, collection, cancellation rights and costs to serve. Bound purchase commitments, tax, litigation, leases and contingent claims. A silent search cannot establish zero exposure. |
| What did creditors and management say? | Separate issuer from issue ratings, expected grades from assigned grades, withdrawals from downgrades, and original spreads from current yields. Date the agency evidence. Test a measurable management promise against subsequent filings and cash. |
| How much is at stake? | Tie a material bottleneck to a lower sales, margin or capital-efficiency path. Show its modeled cash flow and the full case value. Separate the combined stress from any isolated supplier cost. For low exposure, support a numerical bound. |
| Can the owner recover? | Compare distributions and resale proceeds over five and ten years. Separate a loss of principal from missing a return hurdle. A conditional loss does not imply odds. With a single weighted case the engine withholds loss probabilities. |

The [author instructions](investmentideas/initiation.py) incorporate the
[risk](investmentideas/risk_review.py), [credit](investmentideas/credit_files.py)
and [supply-chain](investmentideas/supply_chain.py) records. The compiler creates
the coverage receipt from local archives. It searches verified text and sends
selected passages for analysis. An independent reader still needs to test the
contracts, completeness of the source set, claims, substitutions and loss mechanism.
When the supply analysis cites an archived document, the local edition retains
its verified text in `supply-evidence.txt`. Keep that file private with the model.
The offline audit checks its digest and looks up the exact passage again.
The strict evaluator replays the cases, checks the evidence identifiers and saved
digests, and requires the exhibits in the actual manuscript. It leaves the decision
on hold when materiality is unresolved or required support is missing.

### Identify who can redirect the next sale

Start from the customer's job and budget, including doing nothing or doing the work internally. Follow one unit of customer spend from the scarce input to the party that chooses the supplier. Include a distributor, gatekeeper, complementary service or capital provider wherever it controls access. A trading partner can compete for one step while supplying another.

For each important layer, define the market by product, geography, unit, period and qualification requirements. Compare the alternatives each side could actually use within the time available. Show evidence from prices, rebates, lead times, switching costs, tender results or contract terms. A large account can have a weak negotiating position if no substitute can deliver in time. Numerous vendors can depend on one upstream facility or license.

Use concentration figures only on compatible denominators. Customer exposure, site counts, product mix, design wins and sector revenue share answer different questions. If individual shares are comparable, report the Herfindahl lower and upper bounds. With shares measured in percentage points, square and sum named shares for the lower bound. Add the square of the entire residual for the upper bound. Reviewers must check the market definition, common ownership, period and numerical attribution. Omit the calculation when shares are unavailable.

Test five routes to losing business. Cover direct competition, expansion from another layer, focused new entrants, AI or automation, and substitutes. Identify who controls the default, what has already shipped, what customers do with it, what costs fall and who keeps the savings. Trace capital commitments, hiring, pricing changes and regulatory filings for evidence of intent. Check withdrawals, failed launches and facts favoring the incumbent. For an unproven route, give the evidence searched, remaining uncertainty and what would settle it. Name the leading challenge and explain why it outranks the others.

The analyst's `competition` record links dated actions to a finite incremental shock. A discount applies to retained sales, diversion to sales lost at their contribution after avoided cost, and a fee to newly taxed or intermediated transactions. Select one for the stress. Explain the coincidence of exposure, uptake, loss per affected sales dollar and duration, what is already priced, and the evidence required to change the main forecast. The engine discounts each period's lost profit at its saved cash tax, fraction of year owned and discount factor, then divides by diluted shares. It solves for the penetration needed to cut archived base value by 5% if that is feasible. A separate operating case is necessary for tax losses, material changes in investment or persistent impairment. Never add two losses on one order.

### Find the constraint on incremental output

Keep the existing supply, credit, impairment and owner reviews. Add a `constraints` record for one economically important target. Capacity can be scarce even when suppliers have no physical goods to ship. Consider staffing, approvals, rights, financing, operating hours, fulfillment, customer acceptance and the customer's ability to put the product to work. Track common bottlenecks beyond immediate suppliers. For each, distinguish promised resources from local, usable, qualified capacity on the dates revenue can start. Give the conversion to one comparable unit of output and account for resource consumption, redundancy and yield. Separate current work from incremental capacity. Cite the issuer and look for an independent contradiction.

- Use `average` for throughput available over the inclusive period. At each change date use the minimum of demand and the simultaneous ceilings. Weight each interval by its days. Use `deadline` only for units that can be supplied by a point in time. Rate and timing assumptions must reconcile to sales per output unit for that period.
- Use `committed` additions only from a defensible in-service date. Conditional and announced additions appear in a separate sensitivity. A promised or permitted project can still face construction, qualification, financing or customer delays. Never pool incompatible sites or use a later resource to close an earlier gap.
- Check the regulator, jurisdiction, docket and subsequent changes. Separate proposals, adoption, effectiveness, stays, appeals and repeal. Explain coverage, exemptions, compliance timing and effects on rivals. Show the gross operating cost under an adverse assumption, customer recovery and net amount already embedded. A one-time recovery, tax deposit, fine, financing cost or asset write-down belongs in its own bridge.
- An operating sensitivity is a bound. Distinguish revenue postponed from permanent destruction. Show cancellation rights, stranded costs, funding needs, prepayments and the cost of delay as relevant. State whether a bottleneck protects incumbents. Never automatically sum losses or change the base on the strength of a simulated shortage.

### Supply evidence and check the replay

The [scout guide](docs/competition-scout.md) describes local files, optional SEC retrieval and how to turn reviewed passages into dated records. The ordinary search lanes ask these questions without increasing the number of paid calls. Search snippets stay unverified. The new checks require reviewed external disclosures. A normal web run alone cannot clear them. A publication receipt protects record integrity and cannot independently authenticate a quotation, its legal effect or the writer's interpretation.

For an offline edition, `moves.json` contains the six-field records from the guide. A prior saved parent stays intact. Supply existing asset, study or revision options again when rebuilding an edition that uses them.

```sh
python3 -m investmentideas.initiation "$run" --hurdle .09 --buffer .15 \
  --competition-sources moves.json --dry-run
python3 -m investmentideas.initiation "$run" --hurdle .09 --buffer .15 \
  --competition-sources moves.json --record analyst.json
```

Check `competition.gaps` in the free dry run before considering an author call. At least two outside actors, one observed activity or released product, and a dated authority document are needed. Use the converted `--sources` format for the main runner. The local attachment option belongs to offline preparation and compilation. Examine `investmentideas.competition.SPEC` and `investmentideas.constraints.SPEC` for the analyst fields. The two modules recalculate the exhibits and expose the underlying numbers under `risk.competition` and `risk.constraints` in the evaluation. Missing or inconsistent evidence holds a strict edition. Preserve earlier review findings. The independent 81-question rubric remains separate.

See [what sets the decision price](docs/initiation-checks.md) for cash timing, equity financing, resale tests and how to record abstentions alongside decisions.

### Separate a reserve breach from a cash shortfall

A financing stress preserves the entire stated reserve. Match any principal
backed by that reserve to its due date with the event’s `backed` amount.
If an earlier payment breaches the reserve, the calendar also tests temporary
access to just the part backing later principal. It still pays every maturity,
keeps all other backstops and restricted cash unavailable, and removes the
line at expiry. A surplus in the second calculation cannot clear a warning.

To rely on temporary borrowing, document permitted uses, notice, covenants,
redraw rights, settlement dates and costs. Include cash interest once.
Distinguish a change in terms for new orders from a demand for early payment
of outstanding invoices. State which contracts can be repriced and when.

## Build an initiation from a saved run

The thesis workflow now uses available annual history before selecting a strategy
and making the forecast. It saves an input map alongside the model. The map
separates figures reproduced from the dated sources, derived values, other linked
fields, assumptions and unresolved inputs. Only the first two supply automatic
receipts. The analyst must explain the forecast.

The following commands illustrate a 10% nominal annual hurdle and a 20% discount
to the present value of expected shareholder receipts. Both are example policies.
Choose the economic comparison and justify these inputs for the actual edition.

```sh
run=path/to/full-run
python3 -m investmentideas.initiation "$run" --hurdle .10 --buffer .20 --dry-run
python3 -m investmentideas.initiation "$run" --hurdle .10 --buffer .20 --record analyst.json
```

Both commands work offline. The second compiles a supplied analyst record in
the [author format](investmentideas/initiation.py) with the
[owner assumptions](investmentideas/owner_evidence.py). The headings, cruxes,
input references, verdicts and opposition response come from the record. Python
calculates the return tables and reproduces the dated history, scenario range,
weights and ranked changes from the saved research. A missing shareholder path
leaves returns open. A heading or a registered source alone proves no claim.

To generate the record with **one separately authorized paid call**, use
`--budget AMOUNT --confirm DIGEST` in place of `--record analyst.json`.
Use the digest from the dry run with the same inputs and policies. The
Balanced writer receives the manuscripts, challenge, model presentation and
evidence context. Check that these can be disclosed to the provider. The
research ledger and the new `initiation-stage.json` have separate caps. Set
their sum, plus any Jev allowance, within the total approved spend. An
interrupted call retains its reservation. Repeating the same command reuses
the saved response or stops if billing or the output is uncertain. Preserve
the ledger and correct an unusable response offline with `--record`.

Look in the returned `initiation-…` directory for `memo.html`, the Markdown,
analyst record, forecast ledger, owner calculations, input map, standard and
evaluation. Keep the parent directory for the original memo, full report,
workbook, source files and reviews. The compiler returns 2 on a hold, including
the normal first pass awaiting independent grades. Use that new directory for
the review sheet. Never promote the generated record to independent grades.

## Review the whole edition

Keep the short decision brief as a separate reading option. Grade the complete
manuscript with all the studies on which the decision rests. A source link alone
does not put a study in front of the reader. Supply `--studies studies/index.json`
with `--record` to append up to 64 local Markdown files, in order, to the
printable HTML and the graded Markdown. A one-study index looks like this.

```json
[{"id":"delivery","title":"A new route requires another shift","file":"delivery.md"}]
```

Use simple filenames next to the index. Cite the register inline or use external
source links. Reference definitions resolve within each file. The compiler rejects
symlinks, unprinted passages and duplicate studies. A change to a chapter, order
or heading requires a fresh review. Rebuild from the original parent.

Two optional, attributed offline inputs preserve the original research record.

- `--asset-review assets.json` takes `analyst`, `rationale` and an `evidence`
  object with `facts` and `filing` register IDs and an `excerpts` array. It covers
  a narrow unresolved nonoperating asset question. The archived SEC Companyfacts
  file and corresponding annual filing must reconcile. The manuscript identifies
  the assumption and quantifies the effect of assigning the entire other-asset
  balance to shareholders. This is a sensitivity, never a reported zero.
- `--strategy-revision revision.json` takes `analyst`, `reason`, `choice` and
  `tests`. Use the strategy choice and monitoring fields below, in the same
  order as the selected methods. It can supply a missing hypothesis only. The
  reprice must preserve original operations, scenarios and monitoring, measure
  each new comparison and print its economic effect. The new tests carry their
  own date. They cannot close a prior review.

For offline verification, select the actual records a reader needs. Include
the note behind a disaggregated sales claim, for example, and the company
facts behind a peer comparison. Use the saved parent as the archive. The
following commands use example source IDs and a peer file cited in the memo.

```sh
receipt=$(python3 -m investmentideas.review_evidence "$edition" packet \
  --archive "$run" --source S2 --source S4 --peer-facts peer.json)
python3 -m investmentideas.review_evidence "$edition" packet --verify "$receipt"
```

For linked owner returns, [seal each reader's calculation](docs/blind-review.md)
before releasing the edition. Then give each reader their own review form,
the same edition and the same private packet.
Keep the checksum separately with the instructions. The packet pins the cited
register files and the selected peer bytes to the edition. A peer file requires
a matching SEC Companyfacts URL in the manuscript. Check filing dates, issuer,
units and management claims yourself. The checksum cannot establish truth,
completeness or the provenance of a locally supplied peer file.

Use separate readers who cannot see one another’s judgments. Collect an anchor
and a specific reason for each grade. Compare successive editions locally.

```sh
python3 -m investmentideas.complete_edition "$edition" first.json second.json > panel.json
python3 -m investmentideas.review_changes earlier.json panel.json > comparison.html
```

The first command emits the full receipt on a hold and returns 2. Only unanimous
passes earn a point. A split remains open, even with a majority. Nonapplicable
criteria never add points. The comparison checks the common rubric and shows
all judgments, original issues and reopened questions. Identity and repetition
checks cannot prove that reviewers worked independently. A panel cannot erase
an earlier hold or authorize publication.

The owner exhibit records raw exit inputs for both horizons. The evaluator
recomputes the table, all stress paths, proceeds and hurdle weights from them.
Older records require their matching analyst input. For two extreme outcomes
the minimum favorable weight uses present values of dividends plus resale,
with and without the safety allowance. It measures the odds required under
those assumptions. It does not forecast those odds. The offline
`investmentideas.owner_scenarios` helpers also allow testing self-funded
repurchases, the persistence of an earnings difference and annual returns on
new investment as they converge to the cost of capital.

## Assemble the review package

Work from a private copy of the completed run. Preserve the original review
findings. Keep the selected Markdown manuscript, `assumptions.json`,
`valuation.json`, `sources.json` and the native review and identity records together.
Use `--manuscript report.md` throughout for the long report. Its
`report-ledger.json` and `report-sources.json` link printed exhibits to documents.
The default manuscript is `memo.md`.

The evaluator reconstructs cash flows and the equity bridge, replays scenarios and
counterfactuals from assumptions, checks source references and flags missing or late
quote dates. It reads the strategy choice from `state.json` or an exported
`selection.json`. If both exist they must agree. The choice records `primary`,
`alternative`, `question`, `reason`, `driver`, `switch`, primary `sources` and up to
two `methods` from the [strategy catalog](investmentideas/strategy_library.json).
Select different `primary` and `alternative` IDs from
[`LENSES`](investmentideas/strategy.py). Use arrays for source and method IDs.
Readiness requires at least one measured test. Each method needs a
`strategy_<method ID>` monitoring record with a public observation, numerical
threshold, future `review_by`, primary `source_refs`, direction and a distinct
operating counterfactual. Hold discount rates and terminal growth constant.
Compare each effect with the same base. Adding them can double count the change.

A target both paths already meet tracks progress. It cannot settle the dispute.
For a modeled annual observation, supply a structured `threshold` in the monitoring row.

```json
{"year": 3, "metric": "ebit_margin", "comparison": "ge", "value": 0.22}
```

Here only the alternative may reach 22% operating margin in forecast year three.
Year one includes any partial period. Give the row a unique name and a review
date after the explicit fiscal period ends. The engine checks the full and
printed values against both paths. It reports the period, cutoff and both
predictions. The other metrics are `revenue` in whole currency units,
`revenue_growth` and `incremental_return_3y`. The last divides the three-year
change in after-tax operating profit by cumulative net investment over those
years. It requires four explicit annual profit levels and positive investment.
Use `gt`, `ge`, `lt` or `le` and give rates as fractions to one basis point.
External indicators still use text and require a reviewer to assess whether
they distinguish the forecasts. A dropped optional test remains a research gap.

Only `--family operating` can clear scope. Other families and the default
`unclassified` return a hold with guidance on the analysis needed. Older packages
may lack fields required to replay the model. Preserve those gaps, including any
missing original approvals or forecasts. A historical hold can reflect an
incompatible file format.

### Ten gates in standard.json

An analyst can prepare this file directly or review the compiler's draft.
The runner cannot approve its own work. For a complete
synthetic example, see [edition() in the gate tests](tests/public_runner/test_memo_standard.py).
Its `package` object is the content of `standard.json`. The surrounding test data
exercise the gates in isolation. They are insufficient for a full model replay.

Use exact, case-sensitive passages of at least 12 characters for manuscript
excerpts. Open with the decision, then use `## ` headings for the argument.
Set `evidence_heading` to the exact heading that starts supporting material, such
as `## Supporting evidence`. Its first occurrence ends the argument.

| Gate | Fields and checks |
| --- | --- |
| 1. Thesis | Include `ticker` and the final `thesis`, `market_belief`, `why_different` and `falsifier` as passages from the decision. The original approval must match the saved digest and start date. Explain any change of mind. |
| 2. Cruxes | Supply three `cruxes` objects in descending order of absolute per-share effect across all counterfactuals. Each has a `case` key, signed `delta` (case minus base) and `sections` listing argument titles. Total words in the linked sections must follow the same order, allowing ties. |
| 3. Findings | Give one `findings` object per argument heading in order. Use `title` without the Markdown prefix or a question mark, registered `sources`, and exact section passages for `finding`, `sets` and `changes_if`. State `confidence` as `low`, `medium` or `high` in the section. End it with `changes_if`, starting with the observable result instead of “If”. |
| 4. Traceability | Each finding has a nonempty `inputs` object mapping JSON pointers into `assumptions.json` to exact numeric values. Use top-level `reported` for observed inputs, e.g. `{"/market_price":{"value":100,"source":"S1","evidence":"Shares closed at $100."}}`. Cover every numerical leaf, including array entries. Escape `~` as `~0` and `/` as `~1` inside keys. |
| 5. History | Each crux also needs `history` mapping at least ten consecutive year strings to numbers through at most the valuation year, a `reference_class`, registered `sources` and a `comparison` excerpt. Check that the years, units and comparators are genuinely comparable. |
| 6. Decisive number | Each finding supplies a `decisive` passage containing the key number. If the data are missing, cite the gap in `decisive` and give an `unavailable` passage in that section bounding the effect. A reader must judge the bound. |
| 7. Opposing case | Copy `opposition_excerpt` from the independent challenge text and `opposition_response` from the manuscript. Address the strongest objection, including what it would change in the model. |
| 8. Owner returns | Supply `owner` with a competing investment, probability rationale and both holding periods as described below. The evaluator recomputes each return and entry price. |
| 9. Verdicts | Use four distinct manuscript passages in `verdicts` under `business`, `moat`, `management` and `price`. Judge the security at the quoted price separately from the business. |
| 10. Forecasts | Record five to ten measurable `forecasts` on their actual issue date. Keep the original targets for later scoring. |

A nonempty error list under any `standard.gates` key holds the edition.
`standard.computed` includes unmapped pointers, argument word counts, owner
calculations and forecast status when available. Its `writing` warnings flag
paragraphs for editing. They do not decide the result.

### Owner cash flows and capital assumptions

In `owner`, supply `alternative` and `probability_basis` as manuscript passages,
a nonnegative `hurdle` and a `margin_of_safety` from zero up to but excluding one.
Both `"5"` and `"10"`
are objects containing `scenarios`, `irr`, `buffered_entry` and a manuscript
`excerpt`. For each horizon use at least two mutually exclusive cases with
unique names and probabilities totaling one. A five-year case looks like this.

```json
{"name":"weak","probability":0.5,"dividends":[10,10,10,10,10],"exit_price":80}
```

Use rates as fractions and nonnegative per-share receipts in one currency.
The calculation buys at `market_price`, receives one dividend per year and sells
ex-dividend at the end. Report the annual nominal pre-tax IRR of expected cash
flows. The probability-weighted mean of scenario IRRs is a separate statistic.
Discount expected receipts at the hurdle and multiply by one minus the safety
margin to get the buffered entry. Justify distributions, exit values and weights
from evidence. The supplied paths are analyst inputs.

For an initiation, include a measured financial observation in every
`owner.paths.<case>.basis`, including zero-weight cases, and in
`owner_model.basis`. Use double quotes around at least 30 characters copied
from one dated primary excerpt, immediately followed by its `[S#]` identifier.
Only whitespace can change. The evaluator checks the excerpt in that
source's `data.excerpts` against its saved data checksum. A date, page
number or citation alone supplies no measurement.

Use at least seven distinct words outside the quote to explain how the
observation bears on dividends and the eventual sale in each path. In the
buyer illustration, explain the growth, return on equity and required hurdle
and give all three percentages outside the quotation. Unsupported assumptions
remain open findings even when the calculations reproduce. A reader still
has to assess the source, the proposed mechanism and the size of the effect.

For separate sensitivities, [capital_paths.py](investmentideas/capital_paths.py)
provides `continuing` to vary investment per unit of incremental after-tax profit
and its duration by growth source. `equity_cases` combines signed adjustments,
claims and operating changes in mutually exclusive outcomes. These helpers do
not automatically change the saved DCF.

### Score forecasts only as results become public

Each forecast needs a unique `id`, descriptive `metric`, numerical `target`,
nonnegative absolute `tolerance`, `unit`, `issued`, later `due` and `source`.
For example, one row of a fictional ledger might read as follows.

```json
{"id":"F0","metric":"Orders on route 1","target":100,"tolerance":2,"unit":"cases","issued":"2020-02-10","due":"2021-02-10","source":"Annual route report"}
```

The compiler sets `issued_on` to the UTC compilation date. It never backdates a
new prediction to the model date. A later compilation makes a separate edition.
Older records without this field use the valuation date and are held when the run
started later. The edition audit uses this issue date as its cutoff. Later,
call `investmentideas.memo_standard.score_forecasts(forecasts, as_of, observations)`
with the original rows, an ISO cutoff date and separate observations containing
`id`, `actual`, matching `unit`, `published` and `source`. Supply one observation
per observed ID, published from its due date through the cutoff unless the
ledger explicitly names the period end as described below. Error is actual
minus target. An absolute error within tolerance counts as a hit. Unobserved
rows remain pending or awaiting observation. There is no automatic results feed.
Never backdate a prediction or use later disclosures to reconstruct a track record.

#### Compare competing forecasts on the same evidence

Use the estimate the analyst defends as the target. If a different case predicts
the very same metric, period and accounting basis, preserve the competing estimate
in the same row. These fields belong in the draft before compilation.

```json
{"id":"volume","metric":"Fiscal 2027 completed orders","period_end":"2027-12-31","target":100,"comparison":{"case":"recovery","target":110},"unit":"million orders","tolerance":3,"due":"2028-03-31","source":"Fiscal 2027 annual operating statistics"}
```

The comparison needs a distinct numerical target and a short case ID starting
with a letter. Both use one unit, source and absolute tolerance. `period_end`
must be later than issue and earlier than `due`. When supplied, repeat the exact
period end on the observation. Its publication must be after period close and
no later than the cutoff. An annual report filed in February can then settle a
December forecast with a March review deadline. The score contains both signed
errors, with the second under `comparison_score`. Count this as one observed
outcome. A forecast can miss while its alternative hits, or both can miss.
Keep older ledgers intact. Use a new dated edition to record competing estimates.

For later editions, use the [quarterly review and decision backtest guide](docs/decision-backtests.md).
Keep the original entry decision, updated thesis and operating forecast scores
separate. The offline tools require supplied events and market data.

## Obtain an independent reading

Freeze the package before creating a sheet. Replace the folder below with the
actual run path. Keep the form and evaluation output outside the run.
When the opening has a linked owner return, use the
[blind calculation and reveal workflow](docs/blind-review.md) to create
each form before distributing the manuscript. For other runs use this command.

```sh
run=path/to/completed-run
python3 -m investmentideas.report_eval "$run" --family operating --sheet > review.json
```

Have a separate reader assess the manuscript before seeing any classifier output.
Enter distinct `author` and `reviewer` names. For each of the
[81 criteria across 14 domains](investmentideas/research_criteria.json), fill in
`grade` (`met`, `partial`, `fail` or `na`), `section`, `anchor` and `note`.
Use the enclosing Markdown heading without its leading hashes for `section`,
or `Opening` for the lead before the first subsection. EV05 must cite the lead.
Quote a distinct, exact passage of 40–200 characters at word boundaries from
that section in `anchor`. Avoid headings, links and source lists.

Use the `note` to connect a specific detail in the quotation to the question
or pass standard and explain your judgment. The offline check looks for at
least one substantive term from the question or pass standard in each of the
anchor and note, two such terms across both, and a shared term between them.
Write at least 12 characters of independent reasoning and include two content
words of your own beyond the quote and standard. The check uses words of at
least four letters and ignores common words, numbers and IDs. It can miss
synonyms and cannot establish the truth of a claim.
Substantially overlapping passages, numbered templates and copied rubric text cannot supply the evidence.
Leave any sealed `rebuild` and `commitment` intact. Explain
inapplicability with evidence. All critical criteria require `met`, each domain
needs at least one `met` and any partial, failed or unverified item holds the
edition. Reusing the same passage and rationale for multiple passes or waivers
also holds it. Keep the supplied rubric and snapshot intact.

```sh
python3 -m investmentideas.report_eval "$run" --family operating \
  --grades review.json --require-ready > evaluation.json
```

Read `decision` and `issues` in the output. Without `--require-ready`, a
successful diagnostic command can return zero with open issues. Invalid inputs
or a stale sheet can also exit 2 with an error on stderr. Generate a new sheet
and repeat review if the manuscript, family, rubric, tracked files or saved
review decisions change. A matching hash establishes consistency. It cannot
authenticate a person, validate a citation's meaning or clear earlier findings.

## Optional Jev second reading

Preview locally without a key, network request or charge. Treat the preview
file as sensitive because the excerpts collectively contain the whole manuscript.

```sh
python3 -m investmentideas.report_eval "$run" --family operating \
  --jev-preview > preview.json
```

A preview always returns `hold`. Inspect `packets`, `model`, `endpoint`,
`public_digest` and `reservation_usd` under `jev_preview`.
The reservation estimates the amount to set aside for the packets. It is
separate from the research budget. Oversize text and some sensitive patterns
are rejected. The filter cannot establish permission to disclose a manuscript.

**Only public, explicitly approved text may be sent.** For an authorized paid
review, use the same evaluation command with the completed grades and add all
three options together, replacing `--jev-preview` if present.

- `--jev-public-digest DIGEST` confirms the exact previewed package and requests.
- `--jev-budget USD` sets a separate positive cumulative cap for this ledger.
- `--jev-cache DIRECTORY` points to a private persistent cache and spending ledger.
  Provide `OPENROUTER_API_KEY` privately in the environment. Reuse the directory
  for retries so existing charges and uncertain reservations count against the cap.

Each domain request contains the model, manuscript excerpts and questions.
The reviewer’s grades, notes and private run state stay local. Jev can add a hold
and cannot clear one. Only a supported classification paired with a human
`met` avoids a Jev issue for that item. Even a human `na` requires inspection.
The 0.90 threshold for the classification and passage is provisional. The
[transport tests](tests/public_runner/test_jev_review.py) use simulated responses.
This manuscript review has no demonstrated live accuracy or calibration.
