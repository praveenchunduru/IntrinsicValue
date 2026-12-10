# IntrinsicValue

**Open-source equity valuation built to a hedge-fund research standard.**

Enter a ticker. Get a discounted cash flow valuation, a long-form research report with its
Excel model and every source linked, in under an hour, for an estimated $4 to $8 in model fees.

**Not investment advice.** Research and education only. Language models write the report
and make mistakes. Do your own work before you invest.

## Get started

**Mac and Windows:** Extract the desktop download and open **Start IntrinsicValue**
inside the folder. Your browser opens the research form. The download includes
Python. Look for `IntrinsicValue-Mac.tar.gz` or `IntrinsicValue-Windows.zip`.
[Desktop builds](https://github.com/praveenchunduru/IntrinsicValue/actions/workflows/desktop-downloads.yml)

Enter a ticker and an email for SEC filings, then
answer two questions for each paid request.

1. **Which OpenRouter key should pay?** Sign in, add credits, then select **Create API Key**.
   Name the key, optionally give it a spending limit in OpenRouter, and paste the copied key
   into the form. The app holds it in memory for the session. [Credits](https://openrouter.ai/settings/credits) · [API keys](https://openrouter.ai/settings/keys)
2. **Do you authorize up to $10 for this request?** Check the approval box and click **Start research**.
   The cap covers this run, including charges already recorded if you resume it.

Your computer sends the key directly to OpenRouter, and your own account pays for the run.
When it finishes, get the memo and Excel model from the browser's download buttons.

To run from source, open a terminal in the repository folder and enter
`python3 -m intrinsicvalue` (`py -m intrinsicvalue` on Windows). Source runs need
Python 3.9 or newer. For a memo directly from the terminal, use
`python3 -m intrinsicvalue MSFT --memo --sec-contact you@example.com`.
It prompts for a key and asks you to approve the cap. An explicit `--budget 10` supplies
that approval for commands run from scripts.

- **Companies:** US domestic 10-K filers that report like an operating company. Banks, insurers, other financials, REITs, utilities, partnerships, foreign filers, SPAC-born registrants, merger successors and Up-C structures are refused before any paid call, with the reason.
- **Output:** keep the window open until the run ends. Full research in the browser produces the memo, Excel model and full report. On the command line, add `--memo` to include the shorter memo alongside the report.
- **Past runs:** `--list` shows each run's date, value, cost and report.
- **Rerun:** an unfinished run of the same ticker resumes within 24 hours and does not pay twice. `--dry-run` checks inputs for free.
- **Spend:** The standard full run asks for up to $10. The run can stop before completion if its remaining allowance cannot cover the next step.
- **Revalue:** edit `assumptions.json` and recompute offline at no cost with `--revalue`.
- **Update:** `git pull`. Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## Methodology

The rules follow best practice from leading investors and valuation experts.

- **Evidence:** SEC filings, the latest earnings release, market data and web research.
- **Forecast:** ten years, written three times from the same evidence and averaged.
- **Valuation:** discounted cash flow, computed in code. Language models do no arithmetic.
- **Discount rate:** current implied equity risk premium and industry betas, moving to market-average risk by year ten.
- **Growth:** paid for with reinvestment. R&D counts as investment.
- **Terminal value:** new investment earns its cost of capital. Growth equals the risk-free rate.
- **Cases:** the base case is the headline. Bear and bull are unweighted stress cases.
- **Benchmark:** a stylized S&P 500 values at about 0.80 of its price under the same rules (November 2026).
- **Report:** written from the company's filings, its peers' filings and the model. Code ties each printed figure to one fact of the run, with its unit, company and year; a report with an open blocking finding is marked not final.
- **Review:** a model from a different lab checks the report against the evidence.

More: [method](docs/underwriting.md) · [commands and outputs](docs/reference.md) · [known limits](docs/known-limits.md) · [audit record](docs/audit-status.md)
