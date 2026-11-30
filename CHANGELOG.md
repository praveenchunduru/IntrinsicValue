# Changelog

User-visible changes, newest first. Update with `git pull`; `python3 -m intrinsicvalue --version` shows the version you have.

## Unreleased (report/house-style)

- Three more kinds of company are refused before any paid call, each with the reason and the filings or figures it rests on: SPAC-born registrants (a 10-K cover that says shell company, or a trust account of half the assets), merger successors (total assets a later 10-K restates by a tenth, share counts restated by an exchange ratio that is no stock split's, or a registrant the company succeeded) and Up-C structures (units of an operating subsidiary exchangeable into Class A stock, exchangeable securities of a subsidiary, or a class of shares with no earnings per share beside a noncontrolling interest).
- The history reads each year's income lines from the latest statement that presents the year, takes pretax income and revenue from the statement's own line (not a gross line before excise taxes, nor a concept that adds equity-method earnings), leaves leases out of total debt, and puts a warning on a figure it cannot be sure of (a change of reporting entity, a share recast that is no stock split, paired share classes).
- A full run now writes a long-form research report (`report.html`, `report.md`, `report.pdf` when Chrome is installed) and its Excel model (`model.xlsx`), to the house style: a title that leads with the value per share, the answer first with the key figures, four findings and the debate, thirteen claim sections from the business to what would change the view, a timeline, a financial appendix drawn from the workbook, and every source linked. `--memo` also writes the earlier memo; `--memo-only` writes it alone.
- The forecast plan names four to six peers, each with a reason; the SEC directory checks them and their filings and figures are collected free.
- The writer reads the company's filings by section, its earlier annual reports, its peers' business sections and every exhibit's facts. Each figure the report prints (title, headings, prose, tables, captions) is tied by code to one fact of the run with its unit, its company and its period: an exhibit fact, a workbook line or case, or the cited filing that prints it. A citation does not excuse a figure. The workbook carries every case the exhibits show; the writer is not called until the dossier is collected and the workbook's checks pass.
- Free checks before and after every paid review, blocking where the house style is mechanical: bold on complete claims near a tenth, ratings, targets, upside and "initiating coverage" in any spelling, em dashes in any line, the owner's voice rules, quoted rates against the model, superlatives against the record, one definition of the key variable, references to exhibits, sections and appendix tables, a title that leads with the standard method's value per share and an answer box that gives it with its range, page 1 and page 2 as v0.10 sets them (the debate opens page 2 when page 1 is full), page and white-space limits (`report-checks.json`). A report with an open blocking finding says "Not final" on page 1 and in its title.
- The report writer follows house style 0.17: the body closes with a plain Conclusion (or Summary) section of three to five paragraphs; the prompt carries no first person and states the measured limits (sentence and paragraph size, bullets, hedge words), that a section carries no heading of its own and that each exhibit is cited once; a required margin always names its path (the base case's margins raised by an amount that grows evenly), in the key figures as in the prose; the page-1 foot and the closing notice are checked. The measured limits are advisory minor findings in `report-checks.json`.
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
