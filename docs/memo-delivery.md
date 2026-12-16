# From a stock price to a testable investment case

The default run writes `memo.md` with the report. The reviewer sees each revision
of both in the same call. The memo uses the opening and standalone first
paragraphs on the business, year so far, industry, advantage, key variable,
forecast and management. It omits unresolved exhibit references. The writer
must distinguish independent estimates for matching periods and definitions
from a single analyst, company guidance and a scenario that fits the price.

The operating table shows annual revenue and, when the period, currency and
sources agree, operating income and margin. It then shows up to three full
years from the unrounded base forecast. Dates follow the supplied fiscal
calendar or, absent one, anniversaries of the last reported year-end. An
inconsistent calendar falls back to numbered model years. After-tax operating
profit less net investment gives FCFF. Neither figure measures shareholder
earnings. The valuation can count less than a full first year. The memo keeps
that fraction separate from the operating forecast and the remaining-year
test. The dated conditions for revising the forecast precede the price tests.

A material finding in either document keeps
the package from finishing review. The CLI renders the memo as self-contained
HTML. The local browser serves the same view from the checked Markdown.

Use `--memo` for a more detailed, separately drafted memo or `--memo-only` for
that memo alone. These include the price bridge in the summary and the joint
growth and margin test in Appendix A. Hosted requests use the detailed path.
Use `--require-final` in automation. A review with unresolved findings can return
2. A changed artifact invalidates completion. Keep the original run directory
and ledger on a retry.

When the report writer reaches its output limit during management, capital
allocation, monitoring or the conclusion, the runner can keep the completed
sections and request only the remaining text and supporting data. This retry
uses the original output limit and the same spending ledger. A named resume
checks the saved text digest and the original request before reusing sections.
The complete draft still goes through the exhibit checks and independent
review. An earlier or structurally ambiguous cutoff uses the existing single
larger retry. An analyst can supply a complete edited manuscript with
`--report-draft` on the same named run.

## Choosing the analysis

The [strategy studies](strategy/README.md) trace the available tests to primary
works and explain how to add an investor. Keep the [dated analyst record](street-record.md)
alongside the research when one is available. The valuation report can address
the economic argument while keeping recommendations in the separate record.

The existing evidence synthesis can return one proposed explanation, a competing
explanation, the disputed forecast driver, the reason for choosing it, primary
source IDs and the observation that would favor the rival. See
[strategy.py](../investmentideas/strategy.py). A missing or invalid selection
falls back to the evidence. The writer can overturn a valid one. Passing the
format and source checks does not establish that the reasoning is sound.

For example, a bottler selling more cases may be serving more outlets, shipping
larger packages or winning repeat customers. Ask which predicts the observed
profit after delivery costs and who must invest in another route. A hardware
maker selling more services presents a different problem. Separate new fees
from earlier device payments and compare renewal economics after service costs.
Write down the assumption that changes, quantify its effect and name the next
observation that would make you reverse the change. The reviewer can raise a
major finding under M8 or RM14 for an unsupported mechanism. A documented
unknown with bounded consequences is a legitimate result.

The examples use edited arguments with recalculated values. Offline tests
verify the data transfer, model and rendering. They cannot judge the quality
of a new model-generated argument.

## Three checks on the interpretation

- A compatible interim period in the same fiscal year lets the runner subtract
  reported sales and operating income from the full-year forecast. Compare
  the implied remainder with seasonality, reporting days and one-time charges.
  The cash flow discounting stub is a different period.
- On eligible ten-year or longer paths, the duration test starts **after**
  the forecast and holds the rest of the operating forecast fixed. If the
  at-cost value is A, the perpetual high-return value is B and the discount
  rate k exceeds growth g, another n years of high returns give
  A + (B − A) × [1 − ((1 + g)/(1 + k))^n]. Earlier projects keep earning.
  The quote may have no finite crossing. A flat implied rate at or below
  growth with returns equal to cost describes a level-earnings equivalent.
  A growing perpetuity would not converge there. Compare the authors’
  [market-implied period exercise](https://www.expectationsinvesting.com/online-tutorial-8)
  and [Mauboussin and Callahan on duration](https://www.morganstanley.com/im/publication/insights/articles/article_theneglectedvaluedriver_ltr.pdf#page=37).
- When the filing identifies a same-date exchange-traded subtotal, compare
  quoted stakes only with that subtotal. The note shows the pre-tax difference
  per diluted share. The base keeps carrying values and never adds the same
  assets twice. Older saved runs may lack the dimensional facts.

## Reading the evidence

1. Start with a disagreement you can test. What benefit reaches a customer, who
   captures it and how might competitors or suppliers take it away? Connect that
   mechanism to demand, pricing, operating costs, investment and risk. See
   [Damodaran on converting a story into model inputs](https://pages.stern.nyu.edu/~adamodar/pdfiles/execs/val2day2022.pdf#page=140)
   and [Mauboussin and Callahan on competitive advantage](https://www.morganstanley.com/im/publication/insights/articles/article_measuringthemoat.pdf).
2. Read the quote as a set of conditional scenarios, following
   [Mauboussin and Rappaport](https://www.expectationsinvesting.com/).
   The constant-growth solve holds margins, tax, capital efficiency, rates and
   terminal assumptions fixed. Compare its rank with the base case over the same
   horizon and starting-sales cohort. The source tables and inflation conversion
   are in [base_rates.py](../investmentideas/base_rates.py). Evidence about
   this business must justify a departure from the distribution. The ranks
   alone do not predict an outcome. See [Bayes and Base Rates 2.0](https://www.morganstanley.com/im/publication/insights/articles/article_bayesandbaserates2_ltr.pdf).
3. For a unique match, subtract the base present values of forecast and continuing
   cash flows from the corresponding values on that path. Divide both differences
   by the same share count. They sum to price less base value before rounding.
   The net investment comparison covers full fiscal years, even when the
   first discounted cash flow covers only a fraction of a year.
4. In `valuation.json`, `growth_margin_test` takes each scenario's revenue path
   and funds it at the base sales-to-capital ratios. It then searches for a
   parallel shift in base EBIT margins. It respects the model margin bounds,
   positive final margin, taxes on positive profit, changing rates and terminal
   research expense adjustment. The last shifted margin persists. Compare it
   with the record. An economically unlikely answer is useful evidence.
   The long report separately tests a gradually widening margin difference.
   The full scenarios change several inputs. These cases cannot be added together.
5. Trace profit through investment to free cash flow and reconcile enterprise to
   equity value. Compare the three-year change in after-tax operating profit
   with net capital spent over those years. Margin recovery can drive the ratio.
   Test a shorter advantage period, lower risk and returns on new investment
   at cost. The house convention funds future growth from capital already
   committed. See [the timing rules](underwriting.md),
   [Competitive Advantage Period](https://www.morganstanley.com/im/publication/insights/articles/article_theneglectedvaluedriver_ltr.pdf)
   and [Damodaran on excess returns and terminal value](https://pages.stern.nyu.edu/~adamodar/New_Home_Page/valquestions/termvalueexreturns.htm).
6. Isolate the discount rate. Use the same operating assumptions to find a
   flat rate that reproduces base value, then another that fits the quote.
   The rate can change the terminal return on new capital when both move
   together. At that return, divide perpetual growth by the return to test
   funding. More than 100% requires ongoing outside financing. A solution
   in the model can still be economically implausible. These are operating
   discount rates, independent of an investor's realized return.
7. Test the interaction. For a forecast whose discount rate moves toward
   market risk and whose terminal return follows that rate, the
   `durable_returns_test` compares two risk paths. Keep the planned path
   or hold the initial rate flat. Pair each with three returns on new
   capital in perpetuity, first the cost of capital and then 15% and 25%.
   Use the same terminal growth. Recalculate the investment required, the
   value per share and all bracketed constant-growth solutions between
   −50% and +50%. A discount rate at or below perpetual growth is flagged
   and omitted from this comparison. Stress cases have no assigned odds.
   A business can have low risk and durable pricing power, but a return
   earned on old assets alone cannot establish the return on new money.
8. Revisit the strongest contrary case on a dated operating observation.
   The model prices the specified change. A threshold alone cannot prove causality.
   The review tests use the saved quote and dates. A fiscal year-end DCF can
   precede the quote. Check the date notice before drawing a conclusion.

## Continuous delivery

Open the [runner on main](https://github.com/praveenchunduru/IntrinsicValue/actions/workflows/public-runner.yml?query=branch%3Amain).
Choose a successful run and download the `IntrinsicValue-release-<commit>`
artifact from its summary. GitHub requires sign-in to download artifacts.
Each bundle includes the tested Python wheel, a manifest with the revision
and SHA-256 digests, and two historical examples with Markdown, HTML, editable
assumptions, full calculations and CSVs. Open `KO/memo.html` or `AAPL/memo.html`.
The [KO](../examples/decision-memos/KO.md) and [AAPL](../examples/decision-memos/AAPL.md)
Markdown copies also remain in Git.

Pull requests and manual runs off main produce previews. Every eligible main push
and manual main run delivers after the Python matrix, Chrome print checks,
LibreOffice recalculation, worker recovery and publication replay pass. The
delivery job installs its own wheel, rebuilds both examples from public inputs,
checks the rendered Markdown against the repository, verifies digests and
downloads the archive by the ID returned by this upload. If retrieval fails,
the job waits 15 seconds and retries that ID once in a clean directory.
Both attempts require digest verification. A failed retry stops delivery.
The job compares every downloaded file with its
original and runs the installed command on both companies' downloaded
assumptions. The valuations and cash-flow and sensitivity CSVs must match
byte for byte. Artifacts expire after 30 days.
No provider, archive credential or write permission is needed. Archive-only
pushes do not trigger releases. A live request follows the separate
[authorization and publication process](web-memo-requests.md).

Reproduce from the repository root with Python 3.9 or later in a new output directory.

```sh
python3 -m tools.deliver_memos --out dist/examples --check
python3 -m unittest discover -s tests/public_runner -v
python3 -m tests.public_runner.release_replay -v
```

The final command requires Chrome and LibreOffice. To inspect an intentional
model change, build without `--check` into a new folder and compare both
memos, cash flows, sources and valuation differences before updating the
examples. The company arguments live in `tests/public_runner/fixtures/decision`.
They are editorial inputs. The examples reprice existing public plans and
carry no new reviewer verdict. The legacy Apple plan has explicit scenario
weights, an earlier DCF date and an unusually high terminal return. Repricing
it under current code changes the values from the archived 2026 write-up.

If the package fails to reproduce, a material figure changes unexpectedly
or the review binding breaks, withhold the release and use the last successful
artifact in a clean environment. Revert the offending commit through a tested
pull request. Preserve existing private run folders, holds and usage logs.
Never replay a paid request under a new allowance to roll back software.
