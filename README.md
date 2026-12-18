# IntrinsicValue

**Open-source equity valuation built to a hedge-fund research standard.**

Enter a ticker. Get an investment memo, a discounted cash flow valuation, a research report with its
Excel model and every source linked, in under an hour, for an estimated $4 to $8 in model fees.

**Not investment advice.** Research and education only. Language models write the report
and make mistakes. Do your own work before you invest.

Read the historical [Coca-Cola](examples/decision-memos/KO.md) and
[Apple](examples/decision-memos/AAPL.md) examples or download the
[tested package and models](docs/memo-delivery.md).

## Get started

Using an AI agent? Ask it to follow the [fresh research instructions](https://github.com/praveenchunduru/IntrinsicValue/blob/main/AGENTS.md#fresh-research-requests)
for your ticker. These instructions cover getting the latest code, checking inputs
for free and using your approved spending limit. Keep your OpenRouter key in the
agent’s secure settings.

Needs Python 3.9 or newer (the Mac's own `python3` works) and an
[OpenRouter API key](https://openrouter.ai/settings/keys).

```bash
git clone https://github.com/praveenchunduru/IntrinsicValue.git
cd IntrinsicValue
python3 -m intrinsicvalue --setup
python3 -m intrinsicvalue MSFT
```

`--setup` asks once for your key and your email (the SEC asks for a contact before it
serves filings) and saves them in `.env`. Prefer a form? Run `python3 -m intrinsicvalue`
with no ticker and your browser opens it. On Windows, use `py` in place of `python3`.

The local runner saves research on your computer. The invitation-only hosted worker
archives completed memos, reports, and Excel models without requester attribution
when configured.
[Web requests and the public archive](docs/web-memo-requests.md)

- **Companies:** US domestic 10-K filers that report like an operating company. Banks, insurers, other financials, REITs, utilities, partnerships, foreign filers, SPAC-born registrants, merger successors and Up-C structures are refused before any paid call, with the reason.
- **Output:** keep the window open until the run ends. It prints the value, the cost and the paths to `report.html`, `report.pdf` (when Chrome is installed) and `model.xlsx`. Open `memo.html` for the short investment case. Use `--memo` for a separately written and reviewed memo with appendices.
- For automation, use `--require-final`. An unfinished review then returns exit code 2. Check the valuation date notice before comparing a fiscal year-end value with a later market quote.
- **Past runs:** `--list` shows each run's date, value, cost and report.
- **Rerun:** an unfinished run resumes automatically within 24 hours. For an older run, use the [`--resume` name](docs/reference.md#editable-auditable-output) shown by `--list` in the original workspace. `--dry-run` checks inputs for free.
- **Spend:** `--budget` sets the ceiling for a run. The default is $20.
- **Revalue:** edit `assumptions.json` and recompute offline at no cost with `--revalue`.
- **Update:** `git pull`. Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## Review a saved memo

Try the offline evaluator on a historical example. It should return `hold` because
the package predates the current checks and has no independent grading sheet.

```bash
python3 -m investmentideas.report_eval examples/AAPL-2026-11-06-revised --family operating
```

Start with the [research charter](RESEARCH_CHARTER.md) for what a reader
should understand and how an independent investor should challenge the argument.
For a new research run, `--thesis FILE` records an approved hypothesis before research.
The experimental [initiation step](MEMO_STANDARD.md#build-an-initiation-from-a-saved-run)
turns a completed operating-company model and analyst record into a layered draft
with historical charts, annual and quarterly cash records where available, shareholder
returns and a forecast ledger. The opening distinguishes the sale required for the
hurdle from the modeled resale. It holds a partly elapsed fiscal year fixed when
testing what later operations could justify the quote.
The [owner return calculation](docs/initiation-checks.md) shares the DCF’s
terminal assumptions. For a linked edition, [seal the independent calculation](docs/blind-review.md)
before showing the memo to the reviewer. Then use `--sheet --reveal` to prepare the review.
The evaluator’s `--require-ready` option adds ten checks and a separate capital impairment review.
The [credit and supply-chain workflow](MEMO_STANDARD.md#trace-the-risk-to-one-share)
collects recent SEC filings and accepts public presentations and rating records.
Use the [complete research guide](docs/complete-research.md) for operating studies,
the two prose reviews, local print checks and independent review of prior findings.
The [delivery checks](docs/delivery-checks.md) cover the installed wheel and historical examples.
[Quarterly reviews and offline backtests](docs/decision-backtests.md) track forecasts,
missed opportunities, losing buys and whether the next close met each entry limit.
See the [memo standard](MEMO_STANDARD.md)
for the required analyst records, exit codes and optional Jev preview.

## Methodology

The rules follow best practice from leading investors and valuation experts.

- **Evidence:** SEC filings, the latest earnings release, market data and web research.
- **Forecast:** ten years, written three times from the same evidence and averaged.
- **Valuation:** discounted cash flow, computed in code. Language models do no arithmetic.
- **Discount rate:** current implied equity risk premium and industry betas, moving to market-average risk by year ten.
- **Growth:** paid for with reinvestment. R&D counts as investment.
- **Terminal value:** new investment earns its cost of capital. Growth equals the risk-free rate.
- **Cases:** the base case is the headline. Bear and bull are unweighted stress cases in new house forecasts.
- **Price test:** hold capital efficiency and rates fixed. Compare the revenue growth needed at base margins with historical outcomes. Then solve for the margin needed on three different sales paths.
- **Benchmark:** a stylized S&P 500 values at about 0.80 of its price under the same rules (November 2026).
- **Report:** written from the company's filings, its peers' filings and the model. Code ties each printed figure to one fact of the run, with its unit, company and year; a report with an open blocking finding is marked not final.
- **Review:** a model from a different lab checks the report against the evidence.

More: [method](docs/underwriting.md) · [commands and outputs](docs/reference.md) · [known limits](docs/known-limits.md) · [audit record](docs/audit-status.md)
