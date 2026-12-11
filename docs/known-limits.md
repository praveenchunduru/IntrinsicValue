# Known limits (0.4.0)

What the free checks and the tests do not yet guarantee. Each run's `report-checks.json` lists the findings for that
report, and a report with an open blocking finding says "Not final" on page 1.

## Companies

- US domestic 10-K filers that report like an operating company.
- These are refused before any paid call, with the reason shown:
  - banks, insurers and other financials;
  - REITs and utilities;
  - partnerships and foreign filers;
  - SPAC-born registrants, merger successors and Up-C structures.
- The refusal reads the company's own filings and figures. A filing the pipeline cannot read can let one of those
  shapes through.
- A reviewed predecessor chain can qualify when the issuer's filings establish accounting continuity and the shared
  annual figures reconcile. The workbook and report label any acquisition that changes comparability. The merger-scope
  checks still apply when an additional reporting-entity change is detected.

## Financial history

- Tested on 72 unseen companies chosen to be hard.
- About 90% of the valuation line-years are filled. The rest are left blank and named as gaps.
- A figure the collector cannot confirm carries a warning on its line. The writer treats a warning as doubt about the
  figure.

## Filing sections

- Business, risk factors, MD&A and the pay table are read whole for 94% to 100% of the companies in the test sets.
- Notes, incentive plans and ownership tables are less reliable. A section that may be cut or wrong carries a warning,
  or is left out with the reason given.

## The writer's checks

- Code ties every figure the report prints to one fact of the model or to a document the sentence cites, with its unit,
  company, case and period. It blocks many kinds of wrong or forbidden wording. It also re-checks every edit the
  reviewer proposes.
- The checks were calibrated on one real report so far. A real run on a company they have not seen can still raise
  findings the writer cannot clear, and then the report stays "Not final".
- A sentence that names no year can quote any year's value of its line and pass.
- Contradictions between sections are caught for figures and directions, but not for claims in other words.
- A model from a different lab reviews each draft as a second check.

## Always

Not investment advice. Language models write the report and make mistakes. Check the source before you rely on a
figure.
