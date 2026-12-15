# Regression evaluations

The [memo tests](../tests/public_runner/test_decision_memo.py) reprice
all six combinations of business risk and terminal returns using a second
cash-flow calculation. They also guard two presentation errors found in
review. Segment disclosures can overlap, so a precise reconciliation
cannot be inferred from displayed rows. A deduction that includes retiree
health liabilities must describe those as well as pension liabilities.
The [filing tests](../tests/public_runner/test_primary_focus.py) check
that a generic mention of tax risk does not crowd out the quantified
disclosure. The [equity bridge tests](../tests/public_runner/test_stab_truth.py)
check both single and multiple investment categories for unsupported
claims of additional surplus.

Treat a live failure as an evaluation case once it can be reproduced. Record the
code revision, entry point, saved run state, expected outcome, and observed
outcome. For a runner launched elsewhere, record the module path it actually
loaded as well as the Git revision. Use the smallest representative filing
facts or saved outputs as fixtures. Leave credentials and requester metadata
outside the fixture.

Review the diff and its surrounding code, verify each finding with a fixture or
observed run, and rank confirmed findings on the PR. Use a reviewer separate from
the author for spending, confidentiality and publication changes. For a fixed
regression, check that its fixture fails on the affected version and passes
after the fix. Keep a companion case that still stops when a required safeguard
is missing. [Claude Code Review workflow](https://code.claude.com/docs/en/code-review#how-reviews-work)

## Cases and evidence

| Incident | Cause or boundary | Evaluation |
| --- | --- | --- |
| Broadcom stopped before paid work | The combined-debt tag held gross principal. The disclosed costs bridged it to carrying debt exactly. | Replay the reported values and verify that incomplete or conflicting bridges still stop. [Issuer shapes](../tests/public_runner/test_live_issuer_shapes.py) · [Broadcom fix](https://github.com/praveenchunduru/IntrinsicValue/pull/8) |
| A Broadcom retry passed while its saved preview still showed the stop | The CLI returned after successful dry-run checks before refreshing the earlier failure notice. | Run a failing input check and a successful retry in the same folder. Check exit status, reported inputs, saved HTML, run listing and zero model requests together. [Dry-run retry](../tests/public_runner/test_budget_workflow.py) |
| Broadcom reached paid forecasting with ten eligible fiscal years | Collection succeeded, and only the workbook builder checked its 15-year minimum. Adding predecessors gave 16 years and triggered the existing merger-successor rule. | Run the full pipeline on a fresh request and a saved run. Check that short history and unsupported scope both stop before the router, and that the saved valuation and charges survive. Verify that 15 years passes the history gate. [Report preflight checks](../tests/public_runner/test_report_stage.py) |
| Broadcom's recovered history stopped at the predecessor rule | The rule treated a change of SEC registrant as a change of accounting entity. | Reconcile revenue, assets, liabilities, equity and shares across each disclosed transition before accepting the chain. Verify that an incomplete bridge or other scope signal still stops. The 2016 filings reconcile the $77M difference in assets and liabilities to the retrospective presentation of debt issuance costs. Label FY2016 as an acquisition year in the workbook and report. [2016 10-K](https://www.sec.gov/Archives/edgar/data/1649338/000164933816000151/avgo-10302016x10k.htm) · [2018 10-K](https://www.sec.gov/Archives/edgar/data/1730168/000173016818000084/avgo-11042018x10k.htm) |
| A reviewed short memo could mark an unfinished package complete | The memo and report shared the completion flag while the workbook was still being built. | Interrupt the combined request after memo review and verify it stays resumable. Repeat with the old premature completion flag and preserve the forecast. [Combined run](../tests/public_runner/test_full_pipeline.py) |
| An older Broadcom checkpoint still stopped at ten fiscal years | An earlier successful collection flag bypassed the new reconciliation on resume. A workflow update could also clear the failure status. | Restore a verified ten-year checkpoint and an old 16-year merger refusal. Verify both refresh on the first attempt, invalidate calendar-dependent prices and retain the ledger. Replay a named run after three days and an implementation change, with no new forecast charges. Reject a mismatched or completed run. [History](../tests/public_runner/test_report_stage.py) · [Resume](../tests/public_runner/test_full_pipeline.py) |
| Broadcom's workbook failed EPS and valuation checks in an offline replay | The EPS check used parent net income even when the same filing disclosed a different diluted earnings numerator. The workbook also set forecast R&D to zero when the plan specified it as an aggregate path. | Use the reconciled earnings numerator with the same EPS tolerance and verify that the aggregate forecast carries its R&D path into the workbook. Rebuild on the SEC history and a synthetic forecast with its ordinary engine checks enabled. [History and report tests](../tests/public_runner/test_report_stage.py) · [Workbook tests](../tests/public_runner/test_workbook.py) |
| The full Microsoft browser run stopped at a $10 allowance | The known-context reservation for Balanced exceeded the configured allowance. | Check the over-budget path before model calls. Record the selected profile, starting allowance and actual billed usage separately. [Budget checks](../tests/public_runner/test_budget_workflow.py) |
| An interrupted model request left uncertain spend | A request can incur a charge before a response reaches the runner. | Retain the reservation and confirm the resumed run counts it toward the same allowance. [Budget and resume checks](../tests/public_runner/test_budget_workflow.py) |
| A restart could hide the latest spending hold in the web and CLI displays | The run checkpoint saves its ledger before refreshing the derived cost files. | Save a pending reservation in the run state and leave the cost exports one request behind. Verify the CLI and restarted web worker both show the reported charge and the retained hold. [CLI checks](../tests/public_runner/test_usability.py) · [Hosted checks](../tests/public_runner/test_public_memos.py) |
| A restart after review could leave a completed memo with no archive retry | The run finished review before the worker updated the invitation to the archiving state. | Restart with a completed, reviewed package and its receipt still marked running. Verify that the archive retry uses the saved package without model calls. Repeat with changed files, embedded credentials, and a receipt without the credential-format check. [Hosted checks](../tests/public_runner/test_public_memos.py) |
| An injected cache miss could exceed the $10 allowance | A prior cache hit let the next forecast reserve at the cache-read price, and the provider could bill at the higher write price. The first forecast's preflight also priced its prefix as ordinary input. | Replay $9 of prior charges and a possible $1.25 cache miss. Reject the call before transport and verify that a permitted request holds its full cache-miss cost until the charge is known. Check that preflight prices the first write and lists the extra hold for later samples. [Cache-miss checks](../tests/public_runner/test_stab_loop.py) |
| An injected provider response interrupted a run after billing | The model client assumed every response had a completion, and malformed optional metadata could discard usable text. | Simulate empty completions, unavailable catalogs and malformed annotations. Check for a stage-specific stop, preserve a reported charge or the existing reservation, and resume only the unfinished stages. [Provider and resume checks](../tests/public_runner/test_usability.py) |
| A second Quick Overview could start in the same run folder | Quick Overview opened the same state and spending ledger without the full runner's lock. | Hold the run's lock and attempt a second start. Verify that it makes no model requests and leaves the saved state intact. [Quick Overview checks](../tests/public_runner/test_usability.py) |
| A rejected concurrent start could leave a stop notice in the active run | The CLI and browser wrote failure previews after inferring the run folder, outside its lock. | Hold the lock and request a second attempt through both interfaces. Verify the message reports an active run and the existing state and preview files are untouched. [Interface checks](../tests/public_runner/test_full_interface.py) |
| Microsoft stopped twice during paid collection on November 27 | Reasoning used most of the output allowance on two calls. | Verify provider settings and distinguish a truncated response from a valid response in the mocked client. [Reasoning and truncation checks](../tests/public_runner/test_crit_merge.py) · [Run history](audit-status.md#live-runs-on-the-change-set-2026-11-27) |
| Apple revisions ran up cost without clearing review findings on November 14 | The writer received thin filing evidence, used unverified excerpts for company facts and recomputed reported figures. | Flag excerpt-only claims and trace numbers to the workbook or a cited source. Replay the same draft and evidence when checking review changes. [Source checks](../tests/public_runner/test_stab_unverified.py) · [Figure checks](../tests/public_runner/test_report_stage.py) · [Replay history](audit-status.md#first-shot-changes-and-replays) |
| Microsoft and Apple drafts called computed figures reported on November 27 | The problem started in code-written text passed to the writer. | Check an incorrect label and a matching correct example at the point where the report uses the text. [Computed-figure checks](../tests/public_runner/test_stab_unverified.py) · [Run history](audit-status.md#live-runs-on-the-change-set-2026-11-27) |
| Chrome PDFs lost headings or showed ligatures and bad page breaks | The print output depended on renderer and font behavior under CI. | Inspect the generated PDF text, links, page numbers and table flow with Chrome. Recalculate workbook fixtures separately in LibreOffice. [Print checks](../tests/public_runner/test_report_print.py) · [CI jobs](../.github/workflows/public-runner.yml) |
| A report or workbook failed review | A completed generation can still have a workbook check or independent-review finding open. | Assert that blocking findings keep the output in draft and that the workbook checks run on the generated model. [Report stage](../tests/public_runner/test_report_stage.py) |
| Hosted consent and anonymous publication | The pilot review found gaps in spend reservations, restart recovery, archive access, spend display and source URLs. | Replay one approved request, an interrupted worker, a read-only archive credential, a missing exception folder and a publication retry. Confirm that a retry uses the saved package, ordinary citations survive and private usage stays out of GitHub. A deployed trial is still needed. [Hosted tests](../tests/public_runner/test_public_memos.py) · [Pilot review](https://github.com/praveenchunduru/IntrinsicValue/pull/7#pullrequestreview-6291256257) |
| Hosted authorization could create a key without an expiry | OpenRouter defaults to no expiry and lets users change the suggested setting. | Check that the authorization URL preselects one day. Simulate key metadata with a missing, invalid, expired or longer expiry and confirm that research and publication do not start. [Hosted tests](../tests/public_runner/test_public_memos.py) · [OpenRouter authorization settings](https://openrouter.ai/docs/guides/overview/auth/oauth#authorization-url-parameters) |

The long-report page-fill test on local Chrome for Testing 158.0.8127.107 found
pages 12 and 34 had 20.3% and 26.5% unused space mid-section. The same test failed
with the same measurements on the clean `1228e09` baseline. The PDF printer now
tries letting at most one paragraph or list fill space ahead of each exhibit
when several blocks floated ahead and the measured PDF still has mid-section
gaps. It compares the actual PDFs within the existing print limit. The same test
checks the 20% threshold. A separate fault-injection test checks that a Chrome
failure during a retry preserves a usable earlier PDF.

The Coca-Cola offline replay uses saved filing and valuation inputs and a
deterministic writer and reviewer. It exercises the report, workbook and PDF
together. [Replay harness](../tools/offline_e2e.py)

```sh
eval_output=$(mktemp -d)
python tools/offline_e2e.py --out "$eval_output" --company KO --fixtures tests/public_runner/fixtures/report
```

Inspect the report status, free check findings, PDF page counts, workbook master
check and formula errors in `$eval_output/summary.json`. The placeholder prose
is exempt from the length check. The replay provides an artifact baseline for
offline changes. The portable CI check requires a reviewed offline report,
traceable figures, and a workbook with its master check at `OK` and no formula
errors. [Offline end-to-end check](../tests/public_runner/test_offline_e2e.py)

On `e734a60`, the Coca-Cola replay produced a 19-page PDF and a workbook that
recalculated in LibreOffice with its master check at `OK` and zero formula
errors. The draft checks found 25 minor items and zero major or blocking items.

## What to verify offline

Replay the full entry point as well as the component that failed. The report
stage replay starts with a saved valuation. The pipeline tests start earlier and
exercise whether a request reaches paid stages at all. Check both a fresh
request and a copy of an interrupted run for changes to inputs, spending,
saved state or publication. Keep the network fixtures at the SEC, market-data
and provider boundaries where possible so the real parser, scope rule and
workbook checks see the same inputs together.

Cover representative filing shapes and use dated fixtures across revisions.
When a new issuer exposes a gap, keep a narrow fixture for the underlying shape
and an end-to-end case when the failure crossed stages. Include a supported case
and a case that should stop. For report delivery, check the reviewed result,
HTML, PDF and workbook independently. Paid tests are reserved for questions
such as actual provider behavior, billing and the quality of freshly generated
research.

## What to verify live

Replay changes to code and state offline first. Before a paid trial, open the
intended web entry point as the requester and confirm it is reachable. Confirm
the deployed revision and the spending allowance shown before approval.

Use one fresh Balanced run with three forecasts and independent review for the
first paid baseline. Record completion state, reviewed outputs, open findings,
model calls and provider-reported charges by stage. Track unsettled reservations
separately. The cost target is under $10 per completed run. Compare changes on
the same ticker and dated inputs, with the same review requirements, before
attributing savings or quality differences to a change.

Sample the material claims against the cited source or workbook, including the
period, units and whether the figure was reported, computed or forecast. Record
first-draft and final findings by severity. Require the reviewer to point to the
claim and supporting evidence. The November 14 replays produced different
findings on the same draft. Verify disputed material findings against the frozen
evidence before using verdict counts to judge a change.

Offline tests verify the software with mocked model calls. A successful dry run
verifies the free input checks. The paid run and review record supply the
evidence for live completion, research quality and cost.

## Pre-launch failures and release checks

Run `python3 -m unittest tests.public_runner.test_pipeline_integrity -v` for
the December retry, source, valuation-date, archive and hosted spending cases.
A failed report repair must remain eligible to run. A malformed review and
failed reformat must release only unusable cache entries. A conflicting check
keeps major findings open. A search resumed across UTC midnight uses its
original date. The original ledger remains authoritative in all cases.

A whole-year DCF may refer to a different date from the quote. For matching
annual revenue and debt anchors with no interim adjustment, valuation.json
carries effective_valuation_date and valuation_date_notice alongside the
market input date. The disclosure does not estimate interim cash flows.

Run `python3 -m tests.public_runner.release_replay -v` with Chrome and
LibreOffice installed. The invitation, callback, one report revision, PDF,
workbook recalculation and archive retry run locally. The KO financial inputs
are saved fixtures. The current engine reprices them and renders the actual companion memo.
The writer, reviewer and GitHub are simulated. The test compares the edited copy sent to
review with the archived bytes. [Delivery checks](memo-delivery.md) run on the packaged code. No report-length exemption is applied. Other tests exercise
the three-sample forecast and the short memo's review. Automated figure checks
cover direct dated claims only where structured evidence allows a comparison.
An independent review is still required for interpretation and attribution.
