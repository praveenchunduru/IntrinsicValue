# Reference

Setup, commands, output files, models and costs, dated examples and test coverage. The
valuation rules are in the [underwriting guide](underwriting.md). The external audit,
live runs and open issues are in [audit status](audit-status.md).

Commands use `python3`, as on macOS and Linux. On Windows, type `py` in its place.

## Run locally

Install Python 3.9 or newer (the Mac's own `python3` works) and
[Git](https://git-scm.com/downloads). On a Mac that has never used developer tools, the
first `git` opens Apple's "install Command Line Tools" window; accept it once. Then:

```bash
git clone https://github.com/praveenchunduru/IntrinsicValue.git
cd IntrinsicValue
python3 -m intrinsicvalue --setup
python3 -m intrinsicvalue MSFT
```

Without Git, use **Code → Download ZIP** on the repository page, unpack it, and run the
same commands from the extracted folder. `python3 -m investmentideas` is the same program
under its package name.

`--setup` asks for your [OpenRouter key](https://openrouter.ai/settings/keys) and your
email and saves them in a `.env` file in the folder you run from, readable only by you.
The SEC asks every automated visitor for a contact email before it serves filings; it is
not another paid key, and it is sent only to sec.gov. The command line and the browser
form both read `.env` when they start. Only `OPENROUTER_API_KEY` and `SEC_CONTACT_EMAIL`
are read from it, a value exported in your shell takes priority, and a run never writes
to it. [`.env.example`](../.env.example) shows the two lines if you prefer to write the
file by hand. In PowerShell you can instead set `$env:OPENROUTER_API_KEY="sk-or-..."` and
`$env:SEC_CONTACT_EMAIL="you@example.com"` for one session.

Before any work a run checks, in order: the ticker is in the SEC company list bundled
with the program (a company name gets ticker suggestions), an SEC email is set, a key is
set, and OpenRouter accepts the key (one free call). Each failure stops at once with
what to do next. A dedicated key with a provider credit limit is recommended.

**Browser form.** Run `python3 -m intrinsicvalue` with no ticker. It prints an address
ending in `#token=...` and opens it in your browser on macOS, Windows and Linux desktops
(`--no-browser` to skip). Keep that terminal window open while a run is going. The form
holds the key and email in the program's memory for the session, never in the browser,
research files or logs, so a second ticker needs no re-pasting. It shows progress, the
rendered memo and downloads, and has a Stop button that ends the run after the current
step. The server listens on 127.0.0.1 only and is for one local user.

**Update.** `git pull` in the folder (or download the ZIP again and keep your
`research-output` folder). [CHANGELOG.md](../CHANGELOG.md) lists what changed, and
`python3 -m intrinsicvalue --version` shows the version you have.

Optional installation adds the `intrinsicvalue` and `investmentideas` commands without
runtime dependencies. On Debian and Ubuntu, `python3 -m venv` needs the `python3-venv`
package first.

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
python3 -m pip install .
intrinsicvalue --help
```

## Commands

```bash
# Once: save your OpenRouter key and your email (for SEC access) in .env in this folder.
python3 -m intrinsicvalue --setup

# Full research: Claude Haiku research, Claude Opus forecasts and report, GPT-6.2 Sol review
python3 -m intrinsicvalue AAPL

# The same, with an independently written memo (or that memo alone)
python3 -m intrinsicvalue AAPL --memo
python3 -m intrinsicvalue AAPL --memo-only

# Check inputs and collect evidence for free: no key, no model calls
python3 -m intrinsicvalue AAPL --dry-run

# Open the finished memo in your browser
python3 -m intrinsicvalue AAPL --open

# Past runs: date, ticker, status, base value, value / price, cost and memo path
python3 -m intrinsicvalue --list

# One forecast instead of three, and at most one revision round
python3 -m intrinsicvalue AAPL --plan-samples 1 --max-revisions 1

# Cheaper full analysis, or a four-call financial overview
python3 -m intrinsicvalue AAPL --profile economy
python3 -m intrinsicvalue AAPL --quick --profile economy

# Replay dated sources and review a supplied company-specific forecast
python3 -m intrinsicvalue AAPL --snapshot sources.json --forecast-plan assumptions.json

# Investigate independent review notes in the same saved full run
python3 -m intrinsicvalue AAPL --review-notes findings.txt --max-revisions 3

# Re-run the plan, draft and review of a saved run on its frozen evidence
python3 tools/replay.py research-output/AAPL/full-RUN_HASH replay-output --from draft

# Measure how far the value moves across four plan samples on the same evidence
python3 tools/replay.py research-output/AAPL/full-RUN_HASH samples-output --plan-samples 4 --budget 8

# Rebuild a saved report, its Excel model and PDF with the current code, at no cost
python3 tools/rerender.py research-output/AAPL/full-RUN_HASH rebuilt-report --report

# Rebuild a saved memo with the current rendering code, at no cost
python3 tools/rerender.py research-output/AAPL/full-RUN_HASH memo-rerendered.md

# Convert any memo.md to a readable, printable memo.html
python3 -m investmentideas.memo_html research-output/AAPL/full-RUN_HASH/memo.md

# Choose a different final reviewer without repeating completed research
python3 -m intrinsicvalue AAPL --review-model moonshotai/kimi-k3.1-pro
```

Use `--evidence` for focused text, `--sources` for supplemental source records,
`--counterfactuals` for computed base-case overrides, and `--draft` for an edited
author body. `--plan-samples N` (1-5) sets how many forecasts are written and averaged:
three by default in the balanced profile, one in the others. `--max-revisions N` (0-8,
default 3) limits the revision rounds after the first review. `--easy-model` and
`--strong-model` select explicit model IDs; unavailable IDs and unsupported pricing
fail before paid research. `--sec-contact you@example.com` sets the SEC contact for one
run without saving it; `SEC_CONTACT_EMAIL` or a contact-bearing `SEC_USER_AGENT` can
supply it instead. Every file option must name a regular file within its size limit.
See `--help` and the [underwriting guide](underwriting.md).

A run prints plain steps ("Step 4 of 9: writing the forecast (Claude Opus 5.5)") with the
time and money so far, and ends with what happened, the base value and value / price, the
cost, the memo path and the next step. Ctrl+C stops cleanly; run the same command again
to resume.

## The research report

A full run writes a long-form research report to `house-style/report-style.md` (v0.10) beside
the valuation: `report.md`, `report.html` (the primary copy), `report.pdf` when Chrome or
Chromium is installed, and `model.xlsx` (the workbook of `tools/build_workbook.py`, with its
keys file). `report-sources.json` is the linked source list, `report-ledger.json` the citations
of every paragraph (the reading copy carries none), `report-checks.json` every free check,
`exhibits.json` the exhibit catalog and `report-draft.json` the writer's text. The default
`memo.md` pairs the report opening with the model calculations. It enters the same independent
review. With `--memo`, a separate writer and review cycle produce the more detailed memo
in its place. With `--memo-only` the detailed memo runs alone. The CLI also creates
`memo.html`. See [memo delivery](memo-delivery.md) for free examples and the price tests.

How the stage runs (`investmentideas/report_stage.py`, `report_writer.py`):

1. **Free collection before the plan.** The dossier (the annual report by section, the 10-Qs
   since, the earnings release, the proxy, the annual reports five and ten years back) and the
   sixteen-year history, from sec.gov through the package's fetchers. A collection that fails is a
   recorded gap; a missing SEC contact stops the run before any paid call.
2. **Peers chosen by the plan.** The forecast plan names four to six peers, each with a one-line
   reason. Python checks each against the SEC issuer directory (not the company itself, no repeat,
   a reason given) and collects the peer comparison on both balance-sheet bases, the peers'
   business sections and fiscal-year-end prices. The industry-code fallback runs only when the
   plan names none that pass.
3. **The catalog and the model, free.** The exhibit catalog is computed for the run; the
   workbook is built with every case the exhibits show added as a full recalculation, each
   tested against the catalog's value by the workbook's Checks (so every value the report may
   print is a model case). A case the argument needs beyond these is requested in the plan as a
   named counterfactual.
4. **The writer.** One call with the dossier's reading copy (36,000 words), each exhibit's facts by
   id, the model's cases, a compact valuation brief and the source list. It returns the body in a
   small dialect: claim headings tagged with their place in the outline, exhibit lines whose titles
   are claims (`change(fact_id; operating margin)`) that Python turns into words, citations
   (`[S12]`, `[D3]`) that Python moves to the ledger, and evidence tables with a source and a
   verbatim quote for every cell.
5. **Free checks, then one fix call.** `quality.report_checks` runs before any paid review and
   after every edit (list below); a fix call answers the blockers and majors once, and the same
   problems are not sent again.
6. **The review loop.** A reviewer from another lab reads the report with every exhibit's numbers
   written out, against a rubric built from the Walmart prototype's round 9 and 10 reviews; its
   blockers and majors get a fresh check; the writer answers with quote-and-replace edits, which
   Python refuses when they add an untraced figure, a banned word or an em dash, drop a citation,
   or break an exhibit line, heading or placeholder. Findings on text code writes (subtitles,
   tables, source lines, tiles, the financial appendix) go to
   `report-computed-text-findings.json` and are never sent to a paid edit.

**Free checks.** Bold near a tenth of the words (5% to 18% a section, 7% to 14% overall) and only on
whole claims (a bold label, hedge, lone number or half sentence is refused); each section opening with
one bold claim; banned words in every line the writer writes, headings, title and evidence-table text
included ("initiating coverage" in any spelling, ratings, targets, upside, re-ratings, position
advice, probabilities on scenarios, internal words); em dashes, spaced en dashes and double hyphens;
relative dates; numbers and fractions in words; two names for one line; newsletter habits and
British spelling; the owner's voice rules, ported from the Control Points `voice_check.py` and
`tell_check.py`; references to exhibits (by key only), sections, appendices and the financial
appendix's tables (F1, F2 ...); titles composed from their facts by `exhibits.compose_title`, each
resting on a figure the exhibit prints; evidence cells sourced and found in their quote; every
printed figure tied by `report_trace` to one fact of the run with its unit, its company and its
period, at the precision printed (an exhibit fact or cell, a workbook line or case, the valuation,
the peer comparison, or the cited document that prints it in a sentence on the same line; a citation
alone traces nothing); quoted rates against the model's own rates; superlatives against the extreme,
since, only and every-year facts of the record; the title leading with the standard method's value
per share and the answer box giving that value with its range beside it (the owner's decision of
29 November 2026); the outline and v0.10's first two pages, read from the printed PDF (the debate
prints on page 1 when it fits and otherwise opens page 2, the disclosure line stays at the foot of
page 1, and the contents and summary financials are on page 2); empty sections and the timeline appendix; signposts outside their noise band; one
definition of the key variable, measured one way; and, once printed, page count, words a page and
white space. Blocking findings (blocker and major) go to the fix call and keep the report from
passing; the copy the run leaves says "Not final" on page 1 and in its title while any is open.

Rebuild a saved report, its model and PDF for free with `tools/rerender.py RUN OUT --report`;
`tools/replay.py` writes the report, reuses a saved run's report inputs and takes
`--report-inputs DIR` for saved documents.

**Cost of the report's calls.** Estimates, since no paid call of the report stage has run: prompt
sizes are the real prompts of the offline runs (the writer's cached prefix is about 400 KB: the
dossier's reading copy, every exhibit's facts with example claims, the model's cases, the appendix
tables and the valuation brief), and outputs rest on the report's own length, not on fake responses
or the memo's: 9,000 to 11,000 words of prose, priced at the top, 1.35 tokens a word, a third more
for the evidence tables and the DATA block, and an 8,000-token reasoning allowance (about 28,000
tokens for the writer). Prices are the configured models', fitted to the provider's own charges on
the saved runs of 26 and 27 November 2026 (Claude Opus 5.5: $4 a million input tokens, $8 to write
the cache, $0.20 to read it, $20 output; GPT-6.2 Sol: $2, $2.50, $0.10 and $10).
`report_stage.estimate_run` gives the same figures for each run and saves them in its state.

| Call | Model | Output (tokens) | Cost |
|---|---|---:|---:|
| Writer (prefix written to the cache) | Opus 5.5 | about 28,000 | about $1.50 |
| Fix (free checks), prefix read | Opus 5.5 | about 11,000 | about $0.37 |
| First review, its prefix written | GPT-6.2 Sol | about 14,000 | about $0.54 |
| Finding check | GPT-6.2 Sol | about 9,500 | about $0.21 |
| Each edit round (edits, fix, review, check), prefixes read | both | | about $1.24 |

So the report adds about $2.60 to a run before any edit, and about $6.35 with the three rounds
`--max-revisions 3` allows. These are estimates from the report's length, not invoices; the
first paid run will measure them. The budget pre-flight prices the report's stages as
reservations (uncached input at the cache-write price, the full output limit of 56,000 tokens for
the writer), within the default $20. The cached prefix lasts an hour, so a run that pauses longer
pays the write again.

The initial forecast estimate uses the cache-write price for the first sample's
evidence prefix and the cache-read price for repeated samples. It lists the extra
hold for a possible cache miss in `budget-preflight.json`.
Before sending each sample, the runner also holds enough of the allowance to
cover a cache miss at the catalog's write price. The ledger records the extra
hold as `cache_miss_hold_usd` and replaces the total hold with OpenRouter's
reported charge when it arrives. An uncertain charge retains the full hold.

## Editable, auditable output

Runs are saved below `research-output/TICKER/` in the folder you run from (`--output`
chooses another). Full runs use `full-RUN_HASH` folders; `--list` finds them for you.
The same ticker, models and evidence resume saved stages rather than paying again: on
the same UTC date, or across midnight UTC for an unfinished run started within the last
24 hours. A later run starts fresh evidence; use `--output fresh-folder` for a new
same-day snapshot. OS file locks prevent duplicate concurrent full runs.

To continue a specific unfinished run even after 24 hours, use `--list` in the
original workspace and copy the `full-…` name next to the saved valuation and
spend. Update to the latest `main` and run from that checkout. For example,
replace RUN_HASH with the 16 digits and letters shown for that run.

```sh
python3 -m intrinsicvalue AVGO --resume full-RUN_HASH --memo --budget 20
```

Keep the original output directory, profile, forecast count, models and evidence
options. The allowance includes earlier charges and outstanding reservations.
The saved research reflects its original date. Changes to the research rules
can require new work and review. A missing, finished or incompatible run stops
without creating a replacement. Add `--dry-run` for a free input check before
continuing. Run names are local to the workspace that started the request.

- `memo.html`: the memo as a self-contained page that opens in any browser and prints to PDF.
- `memo.md`: a computed first page (value, price and the S&P 500 ratio under the same method,
  a three-sentence "In brief" from the writer, scenarios, the exit multiple, what the price
  needs, dated tests), six prose sections, Appendix A (the model, one sensitivity table and
  one table of what would change the value), Appendix B (reported history), the notes specific
  to this company and run, the sources the memo cites and a two-line review footer. A run that stops before
  writing a memo leaves a short `memo.md` saying why.
- `method-notes.md`: the house method notes for the run, every source collected and the full
  review and retrieval record; the memo links it.
- `sources.json`, `sources_raw/`: provenance, exact excerpts, retrieval dates and document archives.
- `source-ledger.json`: paragraph-to-citation mapping; citation syntax is not semantic proof.
- `assumptions.json`, `valuation.json`, `cashflows.csv`, `sensitivity.csv`: editable inputs and reproducible calculations.
- `plan-consensus.json`: each forecast sample, its value and value impact, and how they were combined.
- `reviews/`, `revisions/`: frozen drafts, recorded findings, model responses, each round's
  edits (`edits-N.json`) and covered-file hashes.
- `computed-text-findings.json`: review findings on text the code writes, collected for a code fix.
- `budget-preflight.json`: the reservation floors priced before the first paid call.
- `state.json`, `usage.json`: checkpoints, requested/returned models, reported token usage and costs/reservations.
- `cost-summary.json`: cumulative stage/model costs, retained estimates and reported token-count coverage.

The browser offers the same files as downloads, named with the ticker and date. Edit
assumptions and recompute **offline**, at no cost:

```bash
python3 -m intrinsicvalue --revalue research-output/AAPL/full-RUN_HASH/assumptions.json
```

It prints the bear, base and bull value per share beside the saved valuation and the
change, and writes the new files to a `revalued` folder beside the assumptions file
(`--output` chooses another).

A provided draft archives the previous body and invalidates its approval. Supply the
author body only; valuation tables, source register and status are regenerated.

An offline revaluation updates model artifacts; it does not silently rewrite or
reapprove a previous memo. Generate/review a revised memo when inputs change.

## Research and valuation

Full mode retrieves keyless market/annual financial data, recent SEC filings and
supported issuer releases. Bounded OpenRouter web searches broaden the evidence
without a separate search key. Unavailable sources, excerpt limits, secondary
financial data and issuer-directory mapping fallbacks are disclosed.

Primary inline-XBRL and normalized SEC Companyfacts records lock supported annual
revenue, shares, the financial-debt, cash and finance-lease bridge, non-operating
investments, noncontrolling interests, preferred stock, pension obligations and the
dilutive share increment. Alternative
reported totals and disjoint components are reconciled; similar tag names alone
do not establish accounting scope. Conflicting or incomplete essential primary coverage
stops before paid research and produces no price target. The saved input-coverage report
identifies the missing disclosures. Cash classification and unidentified additional claims
remain explicit house policies, not reported facts.

Two debt inputs can rest on a labelled assumption. When the whole SEC entity record shows no
short-term borrowing amount beyond reported commercial paper and other short-term borrowings,
or no finance lease liability, the missing category is assumed zero. The coverage report marks
the field `pinned_with_disclosed_assumption`, the bridge lists the concepts that were scanned,
and the memo states the assumption. An undisclosed borrowing would lower equity value. An
equity-bridge line with no reported concept, such as preferred stock, is likewise zero by a
labelled assumption. Issuers
whose own facts conflict, or that report shares only by class, are refused with the specific
reason; see the [issuer sample](audit-status.md#live-validation-on-2026-11-14).

The workflow synthesizes evidence, builds a source-referenced forecast plan,
computes a bear/base/bull FCFF DCF in Python and writes a memo. In the balanced profile
the plan is written three times from the same evidence, and the plan valued averages
them input by input. The first draft is built to stand on its own:

- Python extracts the filings' revenue, cost and operating income by product, segment
  and geography, five years of reported history, the latest eight fiscal quarters, the
  10-K's margin, inventory, commitment and buyback disclosures, and the latest earnings
  release with its income statement, balance sheet and cash flow statement. The models
  see them before any web excerpt.
- Python renders every table and a valuation summary at the top of the memo. The first
  page lists six inputs, from revenue growth to one flat discount rate, with what each
  would have to be alone for value to equal the price, and where the required growth
  falls in published base rates. The model writes the interpretation around them and
  does no arithmetic of its own.
- Free checks trace every figure in the prose to the computed output or a primary
  source, then one small call fixes what they find. Citations of unverified web
  excerpts are labelled in the text, and a company fact that only an unverified excerpt
  supports is removed, replaced by the filed figure or attributed to the outside party
  that said it.
- A different model reviews the memo as the reader sees it, against the same written
  quality standard the writer was given. Up to three revision rounds follow by default
  if material findings remain. A round answers the findings with exact edits that code
  applies and checks; an edit that fails gets one retry with the reason, and the memo is
  rewritten only when the forecast changed. Findings still open stay visible.

The discount rate follows the conventions the equity risk premium was solved under.
The implied premium assumes the market grows at the Treasury rate forever; a
valuation that pairs it with lower terminal growth values the market itself at about
80% of its price. When the cash flows are in US dollars and the run collected that
premium and the industry beta table, the pipeline therefore starts from the current
cost of capital, moves to market-average business risk by year 10, and sets terminal
growth to the risk-free rate unless a scenario gives a company-specific reason for
less. Present values are dated at the valuation date when the reported balance sheet
allows it, and the method notes state the free cash flow of the elapsed part of year 1,
which neither the cash flows nor the bridge include. Year-1 margins must start from the
last reported results unless the plan cites evidence for a step. Costs are shares of revenue, final-year margins have
ceilings from the reported history and the latest twelve months, the terminal return on
new capital equals the terminal cost of capital after the 10-year forecast (a steady
state, with 10 years as a house horizon), the continuing value adds back net R&D
investment, and the base case is the headline value with bear and bull as unweighted
stress cases.
The memo reports value relative to price beside a stylized S&P 500 valued under the
same conventions, the discount rate the price implies beside the required return, and
the value under alternative conventions one change at a time. Beside those rows it
values the base case at other horizons, at an industry fade, under other rate
regimes and with a revenue-weighted country risk premium. The memo also places each scenario's revenue
growth, and the growth the price requires, in published base rates for
companies of the same size. None of these exhibits changes the value or checks the plan.
The memo sets no entry prices, margins of safety or position sizes. See
[market-consistent conventions](underwriting.md#keep-the-discount-rate-consistent-with-the-equity-risk-premium).

The valuation includes operating growth/margins, taxes, incremental sales-to-capital (one
ratio or a path), terminal reinvestment at terminal ROIC, discount rates, net debt,
non-operating investments, noncommon claims and diluted shares, bear, base and bull
cases, forecast return on invested capital, sensitivities and a reverse DCF where a
market price is available.
Optional company-specific operating schedules derive revenue and EBIT from sourced
starting categories and explicit forward drivers. Dated required-return inputs can
compute WACC; sector betas, issuer return history and debt-yield proxies retain their
different conventions and dates. Computed counterfactuals, calibration comparisons
and monitoring thresholds show conditional value changes without altering the house
cases. See the [underwriting guide](underwriting.md) for schemas,
accounting conventions, editable plans and limits. Forecasts remain house assumptions;
this FCFF model does not suit every sector or security and has no detailed refinancing,
NOL or lease-adjustment schedule.

## Model routing and costs

| Profile | Extraction and web research | Forecast, author and correction | Review |
|---|---|---|---|
| `balanced` (default) | Claude Haiku 5.5 | Claude Opus 5.5 | GPT-6.2 Sol |
| `economy` | DeepSeek V4.1 Flash, open-weight | DeepSeek V4 Pro, open-weight | Kimi K3.1 Pro, open-weight |
| `dev` (pipeline testing only) | Claude Haiku 5.5 | Claude Haiku 5.5 | GPT-6 Luna |

Each slot uses the newest model generation in the OpenRouter catalog (checked
2026-11-26); the tier follows the job. On the same Microsoft plan and evidence, Claude
Opus 5.5 wrote a shorter draft with fewer review findings than Claude Sonnet 4.6 or 5.5.

All selected models and their supported token pricing are checked against the live
OpenRouter catalog before paid work. A price that changes with prompt length or with
the UTC time of day, as DeepSeek V4.1 Flash's does, is reserved at its highest listed
level.
Provider fallback can use another provider **for the same model** under the same
price caps. There are no automatic client retries or silent switches to expensive
models. The default reviewer differs from the author model: when `--strong-model`
names the profile's reviewer, the profile's default author reviews instead. An
explicit `--review-model` can name any model, including the author; it is saved with
the run and invalidates its prior review;
forecasts and completed research are retained. A run folder saved before the
cross-model default keeps its saved reviewer unless `--review-model` is given.
Interrupted or failed requests preserve a reservation because a provider may already
have charged; a request OpenRouter refuses before any model runs (HTTP 400, 401, 402 or
403) is booked at zero. Completed stages are reused.

The cost summary separates provider-reported cost from retained estimates.
`state.json` also records full-versus-presented valuation-context UTF-8 byte sizes.
These measurements do not establish token savings, optimal routing or a quality/cost
frontier; see the [measurement limits](underwriting.md#costs-and-context-size).

As listed on 2026-11-26, Claude Haiku 5.5 cost $0.10/$0.50, Claude Opus 5.5 $4/$20 and
GPT-6.2 Sol $2/$10 per million input/output tokens ($4/$15 above 272,000 prompt
tokens); Exa Auto search cost $0.007 per request.

Measured on 2026-11-27, balanced profile: fresh runs on the edit loop, three forecasts
included, cost $3.94 to $5.47 (Walmart through three rounds $3.94, Alphabet $4.77,
Coca-Cola $5.47), and a fourth Walmart round cost $0.32. Review-only replays cost $0.41
to $2.23. Extra forecast samples cost about $0.30 each because the evidence is cached.
The first three runs that day, with one forecast and a full rewrite in revision, cost
$4.50 to $5.40. The default allowance is $20: a ceiling, because each call
reserves its prompt bytes at the model's highest price tier before it is sent, and a
GPT-6.2 Sol review alone reserves about $2.50.
Prices change. A four-call AAPL economy overview reported **$0.00757138** but had
factual/date errors. It establishes transport/cost functionality, not memo quality
or a promised full-run price. Full-memo cost depends on evidence and revisions.

Local budgets use conservative input-byte and maximum-output estimates before each
request. They are **not provider-enforced total spending caps**. Limit a dedicated
OpenRouter key too. Full research defaults to a **$20 total planning allowance** in
the CLI and local app; quick research retains $2. This is not a promised charge or
guaranteed completion. An explicit allowance is never raised automatically; prior
charges and uncertain reservations still count when resuming the same settings.

Free evidence collection precedes primary-input and budget preflights. An insufficient
initial allowance stops before paid research and saves `budget-preflight.json` with
an actionable resume instruction. Its known-context reservation floor covers the
forecast samples, the first draft and one review; each revision round is priced
beside it, with a usual-path and a worst-case floor for the whole run. Unknown future
search results, generated forecasts, valuation context, memo text and repairs can
require more. Complete actual prompts
are reserved again before each request. If primary evidence is missing, retry free
collection with a SEC contact or supply primary disclosures; dated snapshots remain frozen.
A run can stop with unresolved findings when its budget or revision limit is reached;
that status is preserved rather than treated as approval.

## Dated examples

The [revised AAPL memo dated November 6, 2026](../examples/AAPL-2026-11-06-revised/memo.md)
uses a company-specific operating bridge, explicit required-return inputs and
computed observation-to-value cases. Its [assumptions](../examples/AAPL-2026-11-06-revised/assumptions.json)
and [valuation](../examples/AAPL-2026-11-06-revised/valuation.json) are editable and
reproducible offline. Read the review findings and source limits alongside the memo;
arithmetic and model review do not establish forecast plausibility or investment certainty.
The [quality record](../examples/AAPL-2026-11-06-revised/quality-review.md) includes
fresh benchmark comparisons, conflicting automated reviews and independent
adjudications. Its earlier A / near-A+ assessment did not survive the independent
external audit. The paper was assembled through agent-directed editorial work,
not demonstrated as an output of an unassisted fresh pipeline run. The automated
attempts did not approve it. Historical files are retained for reproduction;
they do not establish benchmark parity or current pipeline readiness.
Its five additional OpenRouter requests report **$1.665431** in usage cost.

The [earlier AAPL snapshot](../examples/AAPL-2026-11-06/memo.md) retains its own
[source records](../examples/AAPL-2026-11-06/sources.json) and
[model-review record](../examples/AAPL-2026-11-06/review.json).

The cumulative AAPL run, including iterative research, corrections and failed or
formatting requests, recorded **$12.2630191** in reported charges and retained
reservations. This is an observed development-and-review run, not a promised price
for a new memo. It used Qwen for easy work, Claude for analytical work, and an
explicit GPT-5.4 final-review override. No key or account metadata is published.
The example is a dated snapshot, not a source of current quotes or an automatic
fallback for new research.

Recompute it without an API key:

```bash
python3 -m intrinsicvalue --revalue examples/AAPL-2026-11-06-revised/assumptions.json
```

## Verification and limitations

```bash
python3 -m unittest discover -s tests/public_runner -v
python3 -m pip install .
intrinsicvalue --help
```

The current source passes **1,237 tests** locally on Python 3.9, 3.12 and 3.13 (eight
skip unless saved runs are named for them); the v0.2.0 release passed 268. The CI matrix
tests Python 3.9, 3.10, 3.12 and 3.13 with synthetic evidence and mocked transports,
without model calls or secrets. [Live-validation guidance](openrouter_live_validation.md)
explains local budget controls and review provenance. Model review is a recorded
assessment, **not independent publication certification or a guarantee of investment
truth**. Live runs are recorded in [audit status](audit-status.md); financial facts,
forecasts and source support still require careful inspection.
The canonical input adapter recognizes a bounded set of US-GAAP/DEI concepts from
inline filings and SEC Companyfacts; unsupported taxonomies or missing bridge components require
additional primary coverage rather than a model-generated substitute.

This public edition is a standalone local research application. It does not
include the original repository’s signed publication system or private history.
