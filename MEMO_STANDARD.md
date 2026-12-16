# Reviewing an investment memo

Use this standard to decide whether a particular manuscript is ready for an editor.
A reader should be able to identify the disputed business assumption, see what it
changes per share and name the next public result that would reverse the decision.

| Stage | Command | What it establishes |
| --- | --- | --- |
| Research | `python3 -m intrinsicvalue TICKER --memo --thesis FILE` | A full run starts from an approved hypothesis and asks a different model to challenge it. This can incur model fees. |
| Existing review | Add `--require-final` to the research command | An unfinished native review returns exit code 2. This workflow remains available without a thesis. |
| Offline evaluation | `python3 -m investmentideas.report_eval RUN --family operating` | Rechecks the saved model, sources, strategy, prior findings and independent grades. Runs the ten gates when `standard.json` is present. |
| Strict evaluation | Add `--require-ready` to the evaluator | Always runs the ten gates. A hold returns exit code 2 even when the native review passed. |

The best result is **eligible for editorial review**. An editor still checks the
evidence, judgments and publication decision. The evaluator reads local files and
prints JSON. It stays offline unless you explicitly enable paid Jev review.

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
per observed ID, published from its due date through the cutoff. Error is actual
minus target. An absolute error within tolerance counts as a hit. Unobserved
rows remain pending or awaiting observation. There is no automatic results feed.
Never backdate a prediction or use later disclosures to reconstruct a track record.

## Obtain an independent reading

Freeze the package before creating a sheet. Replace the folder below with the
actual run path. Keep the form and evaluation output outside the run.

```sh
run=path/to/completed-run
python3 -m investmentideas.report_eval "$run" --family operating --sheet > review.json
```

Have a separate reader assess the manuscript before seeing any classifier output.
Enter distinct `author` and `reviewer` names. For each of the
[81 criteria across 14 domains](investmentideas/research_criteria.json), fill in
`grade` (`met`, `partial`, `fail` or `na`), an exact `anchor` of 10–200 characters
from the manuscript and a specific `note` of at least 12 characters. Explain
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
