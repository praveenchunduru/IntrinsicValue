# Changelog

User-visible changes, newest first. Update with `git pull`; `python3 -m intrinsicvalue --version` shows the version you have.

## 0.5.4

- Market data names separately deducted marketable securities. The reviewer can check those components and the actual trading session for each historical price.
- The appendix keeps rate cuts beside their own values. The report separates investment residuals from accounting depreciation, identifies missing peer lease data and distinguishes assumptions already in the base case from unmodeled alternatives.
- Filing links carry the document IDs used in the evidence ledger.

## 0.5.3

- The report separates the dates and definitions behind market and DCF multiples. Its growth tests distinguish a constant annual rate from a shift to the whole sales path.
- The appendix distinguishes business lines from reported segments and includes dated monitoring tests alongside their conditional values.
- Exhibit titles use the verified evidence table that supplied their facts. The reviewer also receives the filing metadata, the historical and forecast bases for comparison and the complete citation map.

## 0.5.2

- The price test now says when the discount rate also determines the return on future investment. The calculator records that rule even if no rate matches the price.
- A supplied forecast no longer inherits sampling claims from an earlier forecast. The run retains the original sample history for audit.
- The evidence packet separately captures potential changes to the effective tax rate and dollar claims for past years.

## 0.5.1

- The memo shows how much growth the price needs if today's cost of capital and unusually high returns on new investment both last. Each combination pays for the investment it needs.
- Segment disclosures may overlap. The memo shows consolidated sales separately and avoids inventing a reconciliation. The equity bridge names the benefit plans included in the deduction.
- Filing excerpts now capture quantified contingent tax exposure, operating charges, changes in consolidation and the operating cash-flow discussion. The bridge no longer assumes that excluded securities are incremental surplus assets.

## 0.5.0

- Full reports include an investment memo. The report reviewer sees the same memo the reader receives. The separate `--memo` and `--memo-only` paths retain their own review.
- The price tests attribute the difference in value to forecast and continuing cash flows. They solve for operating margins on three sales paths, charge each path for its own reinvestment and flag a price-implied discount rate that would require outside funding indefinitely.
- CI rebuilds the public Apple and Coca-Cola examples and delivers an installed, tested wheel with the memos and financial inputs. [Details and rollback](docs/memo-delivery.md)
- FRED requests use the versioned product identity to recover the dated AA yield when the old client name times out.

## 0.4.0 (2026-11-30)

- What the checks and tests do not yet guarantee is listed in [docs/known-limits.md](docs/known-limits.md).
- The writer's own evidence tables are numbered and drawn like any exhibit, and a reference to an exhibit that does not exist is a finding the writer is asked to fix, never a stopped run (the first real run stopped on it).
- The free checks were calibrated on that first real report: figures from a cited filing are read in the filing's own units and fiscal year, the case and method a paragraph names carry from sentence to sentence, and a credit rating is not read as a rating of the shares. Every edit the reviewer proposes is checked like the draft.
- The report writer is told what the first real run got wrong: each exhibit fact shows the exact title claim it accepts, evidence-table cells copy the filing as printed, a sentence holds at most three figures, the key measure is defined where it is first used, page 1 keeps to one page, and counts are read from the dated rows of the cited table. The forecast and the report have room to finish on their first paid request.
- Debt lines that already include finance leases are no longer counted twice against them, so a company that reports this way is valued instead of stopped.
- Exhibits print only what their charts show: a blank grid cell, a subtitle naming a line the chart leaves out and a peer line drawn across missing years are fixed. The filing sections read more pay tables whole and drop three warnings that were false.
- Three more kinds of company are refused before any paid call, each with the reason and the filings or figures it rests on: SPAC-born registrants (a 10-K cover that says shell company, or a trust account of half the assets), merger successors (total assets a later 10-K restates by a tenth, share counts restated by an exchange ratio that is no stock split's, or a registrant the company succeeded) and Up-C structures (units of an operating subsidiary exchangeable into Class A stock, exchangeable securities of a subsidiary, or a class of shares with no earnings per share beside a noncontrolling interest).
- The history reads each year's income lines from the latest statement that presents the year, takes pretax income and revenue from the statement's own line (not a gross line before excise taxes, nor a concept that adds equity-method earnings), leaves leases out of total debt, and puts a warning on a figure it cannot be sure of (a change of reporting entity, a share recast that is no stock split, paired share classes).
- A full run now writes a long-form research report (`report.html`, `report.md`, `report.pdf` when Chrome is installed) and its Excel model (`model.xlsx`), to the house style: a title that leads with the value per share, the answer first with the key figures, four findings and the debate, thirteen claim sections from the business to what would change the view, a timeline, a financial appendix drawn from the workbook, and every source linked. `--memo` also writes the earlier memo; `--memo-only` writes it alone.
- The forecast plan names four to six peers, each with a reason; the SEC directory checks them and their filings and figures are collected free.
- The writer reads the company's filings by section, its earlier annual reports, its peers' business sections and every exhibit's facts. Each figure the report prints (title, headings, prose, tables, captions) is tied by code to one fact of the run with its unit, its company and its period: an exhibit fact, a workbook line or case, or the cited filing that prints it. A citation does not excuse a figure. The workbook carries every case the exhibits show; the writer is not called until the dossier is collected and the workbook's checks pass.
- Free checks before and after every paid review, blocking where the house style is mechanical: bold on complete claims near a tenth, ratings, targets, upside and "initiating coverage" in any spelling, em dashes in any line, the owner's voice rules, quoted rates against the model, superlatives against the record, one definition of the key variable, references to exhibits, sections and appendix tables, a title that leads with the standard method's value per share and an answer box that gives it with its range, page 1 and page 2 as v0.10 sets them (the debate opens page 2 when page 1 is full), page and white-space limits (`report-checks.json`). A report with an open blocking finding says "Not final" on page 1 and in its title.
- The report writer follows house style 0.17: the body closes with a plain Conclusion (or Summary) section of three to five paragraphs; the prompt carries no first person and states the measured limits (sentence and paragraph size, bullets, hedge words), that a section carries no heading of its own and that each exhibit is cited once; a required margin always names its path (the base case's margins raised by an amount that grows evenly), in the key figures as in the prose; the page-1 foot and the closing notice are checked. The measured limits are advisory minor findings in `report-checks.json`.
- The report's free checks now read the whole report against itself, and the review loop cannot undo them: every kind of section is checked for order and repeats and an untagged numbered section is a major finding; the title leads with the value and then gives a governing thought; each TL;DR sentence is one sentence and page 1 holds one summary paragraph; the signposts stand in the section on what would change the view and every pair of paths clears the noise band; the key variable is caught in its plural and hyphen forms, in other words of definition and in a changed formula; a sentence that says the report was not written with AI or rests on non-public information is refused; tables and figures are named by key, appendices run A, B, C before the financial appendix; bold in an appendix, a tilde, a modified conclusion label ("final assessment") and a pointer such as "as noted earlier" are refused; two sentences that give opposite directions, two values or opposite claims about one advantage are found wherever they stand. An edit from the review loop is run through the same free checks and refused when it adds a blocker or a major (about a second or two of CPU for each edit).
- `tools/rerender.py RUN OUT --report` rebuilds report, model and PDF for free (`--no-model` keeps the saved workbook and stops when there is none); `tools/replay.py` writes the report.

## 0.3.0 (2026-11-27)

- `python3 -m intrinsicvalue` and an installed `intrinsicvalue` command, beside the existing `investmentideas`.
- `--setup` saves the OpenRouter key and SEC email once in `.env`; every run reads it.
- Checks before any work: the ticker is in the SEC company list (a company name gets ticker suggestions), the SEC email is set, and OpenRouter accepts the key. A mistyped key now fails in a second.
- `--dry-run` collects evidence and checks inputs with no key and no charge. Without a key and without `--dry-run`, a run stops at once with the setup command.
- Progress shows plain steps ("Step 4 of 9: writing the forecast"), time and money so far. Every run ends with the value, the cost, the memo path and the next step.
- Each run writes `memo.html` beside `memo.md`: a readable, self-contained page that prints to PDF. `--open` opens it.
- `--list` lists past runs. `--revalue` prints bear, base and bull values beside the saved ones.
- An unfinished run resumes within 24 hours, across midnight UTC.
- A refused OpenRouter call (HTTP 400, 401, 402 or 403) no longer counts against the allowance.
- Ctrl+C stops cleanly and says how to resume. A busy port, a bad port and a Python without web certificates get one-line fixes.
- Browser form: shorter, with specific error messages, a $20 limit in the form and the server, a saved key and email for the session, a Stop button, the rendered memo, and progress that survives a reload. The form opens in your browser automatically (`--no-browser` to skip).
- Python 3.9 is supported.
- The memo is about a third shorter and opens with its conclusion. Page one carries a three-sentence brief, the value beside a stylized market benchmark, the exit multiple, what the price needs beside a reported reference, and dated tests. The prose is six sections. The model, one sensitivity table and the reported history are appendices.
- House-wide method notes, the full source list and the review record move to `method-notes.md` beside the memo. The memo keeps the notes specific to the company and the sources it cites.
- Displayed figures round half up, so a table and the prose beside it show the same number.
- Review treats a contradiction between the prose and a table, a note or another section as a major finding. An empty or unfinished section stops a memo before review, and an edit that would hollow out a section is refused.
- A dollar figure written with no unit is checked as dollars only. It no longer passes by matching an unrelated count or an amount in billions.
- `--revalue` refuses a near-zero capital ratio and inputs that contradict the net-debt bridge, and names a misspelled input. A snapshot for a different company is refused before any paid step.
- `tools/rerender.py` and `tools/replay.py` report damaged or missing inputs in one line, never write inside a saved run, and write `memo.html` and `method-notes.md` with the memo.
