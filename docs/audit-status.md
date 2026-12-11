# Audit and repair status

See the [regression evaluations](regression-evals.md) for the incident-to-test
record and the checks for a live run.

## Current state (2026-11-28)

- **Review status.** Five memos passed independent review on 2026-11-27 under the
  eight-section outline: Apple's first full run after one revision, Alphabet's fresh run
  after two rounds, and review-only replays of Microsoft, Coca-Cola and Walmart. On
  2026-11-28 the memo was rebuilt (see below) and the review made stricter. **No memo has
  yet passed review under the new outline.** A Walmart redraft went through eight review
  rounds across two replays ($5.99): major findings fell from eight to one blocker and one
  major, and in the last two rounds every finding was in the model's prose. Each round
  fixed the findings before it and drew two or three new ones. No first draft has passed
  without a revision round under either outline.
- **Memo.** A readability review graded the 10,500-word memo D for simplicity and
  structure. It is now about 7,000 words with a 2,200-word reading path: a first page with
  a three-sentence brief, the value beside a stylized market benchmark, the exit multiple,
  what the price needs and dated tests; six prose sections; the model and the reported
  history as appendices; and house-wide method notes in `method-notes.md` beside the memo.
- **Code-written text.** Two rounds of line-by-line audits of four memos against their
  computed data found 102 and then 67 defects in text the code writes. 162 are fixed in
  the generating code; the rest are listed under
  [Still open](#still-open-after-2026-11-14).
- **Usability.** A new-user review on 2026-11-27 graded first use C and ongoing use D+.
  Adversarial tests broke the command line in 88 of 307 cases (34 defects) and the browser
  form in 18 of 136; no key or email leaked and every request check held. Version 0.3.0
  answers both: one-time `--setup`, checks before any work (ticker, SEC email, key), plain
  progress and a closing summary, `memo.html`, `--list`, `--dry-run`, clean stops, a
  shorter browser form, and saved-state and input hardening with a regression test for
  each defect. See the [changelog](../CHANGELOG.md). The fixes have not been re-graded by
  an independent reviewer.
- **Cost.** Fresh balanced runs on 2026-11-27 cost $3.94 to $7.34 each under the old
  outline. No fresh run has been made under the new one; a redraft and four review rounds
  on saved evidence cost $3.12.
- **Tests.** 1,237 offline tests pass on Python 3.9, 3.12 and 3.13; CI runs 3.9, 3.10,
  3.12 and 3.13 with mocked transports only.

The rest of this page is the record, oldest first: the November 6 external audit, the
repairs it led to, and each live run since.

## The external audit of November 6, 2026

The independent audit supplied on November 6, 2026 assessed the revised Apple memo
at B− and the process/software at C. Its reported grade supersedes this repository's
earlier A / near-A+ benchmark-parity claim. The linked
[audit](https://claude.ai/artifact/K7pjgPGRjFyGQiyxowdfg7) and supplied reproduction
scripts are the starting evidence for repairs; each defect still requires checking
against the code and actual source data.

The v0.2.0 showcase was assembled through agent-directed research and editorial
iterations. Its arithmetic checks and mocked software tests did not demonstrate
that a fresh automated run could retrieve primary inputs, finish within its
default allowance, or produce comparable research. Historical examples and exact
review records are retained unchanged for reproducibility.

## Priority repairs

1. Configure a real SEC requester contact and use it consistently across directory,
   company-facts, submissions and filing requests. Verify actual responses; a
   header change alone is not evidence that access works.
2. Replace Apple-specific cash/debt requirements with explicitly classified,
   reconciled alternatives. Preserve unknowns, accounting scope and provenance;
   do not make missing liabilities zero to improve a coverage statistic.
3. Check the full workflow's allowance before paid work and verify draft/review
   completion with realistic evidence and generated-output sizes. An allowance
   is not a promised cost or a guarantee of completion.
4. Resolve reproduced credential-redirect, excerpt-runtime, evidence-delivery and
   stale-approval defects. Keep spending reservations and review findings intact.
5. Improve the research workflow's treatment of variant views, above-price bull
   arguments, temporary margin benefits, inventory, repurchase economics,
   valuation multiples and an explicit conditional purchase price.

## Evidence required before claiming completion

- Actual SEC retrieval through the application's paths, with a configured contact.
- Primary-input results for a declared multi-issuer sample, including supported
  alternatives, contradictory disclosures and correctly rejected unsupported cases.
- Offline regression tests for the reproduced failures, with honest scope limits.
- A fresh pipeline-produced memo and its complete request ledger; no supplied
  replacement draft or prewritten forecast used to claim automated success.
- Independent critique of that generated paper against accessible benchmark papers
  and primary evidence. A grade or a passing model verdict is not an acceptance
  substitute.

## Implementation checkpoint

The current repair code adds requester identity configuration shared across SEC
paths, bounded source retrieval, accounting-scope alternatives, source-honest
Companyfacts normalization, and explicit missing/conflicting-input reports before
paid work. A contact is supplied through the local form, `--sec-contact`,
`SEC_CONTACT_EMAIL`, or a contact-bearing `SEC_USER_AGENT`; no personal email is
committed. Authenticated redirects are refused, and SEC contact details are not
forwarded to issuer hosts.

Full mode now defaults to a $10 cumulative planning allowance, while quick mode
retains $2 and explicit allowances are preserved. An insufficient known-context
allowance stops before paid requests. Offline full-workflow simulations include
large evidence and generated-output shapes, no assumed cache savings, and up to
three revisions. Those are simulated costs, not observed bills or proof of memo
quality; see [validation details](openrouter_live_validation.md).

Evidence delivery, bounded excerpt selection, changed-workflow resumption and
artifact integrity have regression coverage. Completed file hashes are checked
before reuse; changed artifacts lose their reviewed status, edited files are
preserved, and source-archive drift stops paid work. Browser status and downloads
check delivered-file bindings without invoking models or changing saved files.
Fresh independent reviewers reproduced the original integrity failures and
verified their repair using offline transports.

The repair implementation passes 389 offline tests from source and a fresh
installed wheel, with no runtime dependencies. Both historical Apple models'
main values and annual cashflows reproduce exactly; a source secret scan found
no findings. The [repair CI run](https://github.com/praveenchunduru/IntrinsicValue/actions/runs/42307996274)
tests Python 3.10, 3.12 and 3.13. This is regression coverage for tested software
behavior, not a replacement for the live evidence required above.

Research/author/review instructions now require economic engagement with sourced
opposing views, an honest explanation of any differentiated thesis, normalization
of material one-offs, inventory/procurement links, and repurchase economics.
Deterministic diagnostics supply valuation multiples and comparable exit-multiple
returns. Cash-funded repurchase cases are calculated rather than left to prose
arithmetic. Entry policies were later removed from the research pipeline; see the
valuation-method section below. These capabilities have not yet
established the quality of a newly generated memo.

## Validation still open

Live SEC retrieval and paid full-memo runs were made on 2026-11-14; see the section
below. No live run has yet produced an approved memo.

The trimmed recorded Microsoft and CoreWeave fixtures remain partial: both lack
sufficient debt scope and outstanding shares. The historical Apple showcase source
records also lack sufficient positive short-term-financing scope under the stricter
adapter. These failures are reported before paid research. They are not evidence
of complete multi-issuer support, and no replacement coverage percentage is claimed.
Retrieving and examining actual complete filings is still required.

The public Apple feed was reachable in a free probe, but its 20 entries exposed
only the latest quarterly results. Keeping up to three discovered financial
releases does not establish retrieval of prior-quarter refund evidence. The full
audit finding tables and stopping criteria have not been independently read here:
the linked artifact's body required authentication. The supplied summary and
reproduction scripts support the repairs above, not closure of every finding.

Repairs remain in progress. No new claim of A+ quality, benchmark parity or live
end-to-end success is made here. Historical examples remain unchanged. Licensing
decisions remain deferred.


## Live validation on 2026-11-14

This section records what a fresh clone did against live SEC, market and
OpenRouter services, and what was changed in response. It replaces the
"Validation still open" statement above for the items it covers.

### What failed before the repairs

- Full mode stopped at the free primary-input preflight for all eleven issuers
  tried (AAPL, MSFT, GOOGL, NVDA, AMZN, META, COST, KO, WMT, CRM, HD). No paid
  request was made.
- Quick mode failed on its first request, twice. With SEC access working, every
  prompt carried about 264 KB of per-filing SEC records and the 3,500-token
  output limit cut the answer off.
- FRED closed the connection for the calibration request, so the debt-yield
  proxy was missing from every run.
- Yahoo's trailing live-quote point made the weekly parser reject the series,
  so no historical beta was assigned.

### Issuer sample after the repairs

The same free preflight, run live through the application with a requester
contact and no model key:

| Issuer | Result | Net-debt basis or reason |
|---|---|---|
| AAPL | complete | commercial paper plus long-term debt; identified-category assumption |
| MSFT | complete | long-term debt; identified-category assumption |
| GOOGL | complete | gross principal reconciled to carrying debt; identified-category assumption |
| NVDA | complete | reported current debt equals current long-term debt (no short-term financing assumption) |
| COST | complete | current plus noncurrent long-term debt; identified-category assumption |
| KO | complete | commercial paper, other short-term borrowings and combined long-term debt; identified-category assumption |
| WMT | complete | reported short-term borrowings plus long-term debt (no short-term financing assumption); total revenues selected |
| CRM | complete | long-term debt; identified-category assumption |
| AMZN | refused | long-term debt total differs from its parts and no reported amount reconciles them |
| HD | refused | long-term debt excluding leases exceeds the combined family less reported leases |
| META | refused | outstanding shares reported only by class |
| JPM | refused | no supported cash selection; a bank does not suit this FCFF model |
| XOM | refused | cover-page and balance-sheet share counts differ; annual revenue concept unsupported |

JPM and XOM were added after the rules were written, as a check outside the
issuers the rules were developed on. Eight of thirteen is a sample result. It
is not a coverage rate for other issuers, sectors or filing years.

Six of the eight completions rest on the labelled short-term financing
assumption described in the [underwriting guide](underwriting.md). It and the
finance-lease assumption are the two bounded places where an absent tag is treated
as zero. For short-term financing the run must have fetched the whole SEC entity
record, that record must show no other short-term borrowing amount on the
balance-sheet date, and any reported total or contradicting current-debt amount
overrides it. A finance-lease liability is assumed zero only when no lease concept
is reported. Each field so pinned is reported as `pinned_with_disclosed_assumption`,
and the memo states it. A reader who needs a reported basis for every input should
check each field's status in `reported-inputs.json` and treat assumption-based
completions as provisional.

### First paid full-memo run (AAPL, balanced, $10 allowance)

The run used Qwen for research and Claude Sonnet 4.6 for the plan, draft, review and
corrections. It made 26 requests, reported $7.35 in provider cost and retained $8.86
in charges and reservations. It ended without an approved memo:

- The forecast plan took three attempts and seven requests. Six responses failed
  validation, for reasons including a currency code written as the operating model's
  unit, undocumented label fields and counterfactuals written as a list. The first
  attempt made one repair and the second three; neither cleared the independent
  defects, and the third attempt succeeded.
- The first draft request timed out at the fixed 180-second wait while generating
  and kept its reservation.
- Both reviews needed a format repair. Each recorded twelve findings, and the
  reviewer was the author model.
- The second revision reached its 14,000-token output limit and was discarded.

The computed weighted value was $155.31 against a $356.27 quote.

### Valuation method

The $155 result was examined by nine independent critics, a four-agent red team and
a reproduction of Damodaran's November 1, 2026 implied equity risk premium (4.41%,
reproduced to 4.4148% from his published spreadsheet). The premium is solved with
index earnings growing at the Treasury rate forever, and the plan paired it with
terminal growth near 3%. Under that pairing the index itself
values at about 80% of its price. Constant firm-level discount rates and a terminal
return equal to the cost of capital for every firm lower it further.

The engine and pipeline now apply the conventions the premium assumes, described in
the [underwriting guide](underwriting.md#keep-the-discount-rate-consistent-with-the-equity-risk-premium).
The memo reports value relative to price, the discount rate the price implies beside
the required return, and a fixed panel of alternative conventions. The audit asked for
an explicit conditional purchase price; that request is declined. This project values
companies and sets no entry prices, margins of safety or position sizes.

Offline, the first run's repaired plan under the new conventions, with its 17% debt
tax shield raised to the 21% statutory rate the pipeline now requires, gives a
weighted $216.21 with the regression beta and $208.87 with a bottom-up beta (74.25%
Computers/Peripherals, 25.75% Software), or 0.61 and 0.59 of the quote. The price
implies a 7.45% discount rate against a 9.15-9.31% required return. The largest
single convention step is the terminal return on new capital set equal to the
terminal rate, which takes the base value to $146.34. These values are not tuned to
the price.

Two independent code reviews of the change, each with adversarial verification,
confirmed 26 and then 41 findings. All are fixed except one documented limit: the
rate has no debt beta, so no credit spread rises with leverage. The suite has 512
offline tests. Saved plans without the new fields reproduce their earlier values
exactly, including both shipped Apple examples.

### Second paid run (AAPL, balanced, $10 allowance)

Run on commit 73c46ce, it made 9 requests and reported $1.59, all in research and the
forecast-plan stage. It stopped after three plan repairs with "Invalid structured
JSON". Two repairs were valid plans preceded by a paragraph of analysis, which the
plan stage's parser rejected; the review-correction stage already accepted one
complete fenced JSON block. The plan stage now does the same (commit 912989a).

The repaired plans also set Apple's R&D at $68-96 billion and SG&A at $43-55 billion
against $45.8 billion and $29.8 billion reported, putting year-1 EBIT margin at 20-27%
against a reported 33.0%. Nothing in front of the forecast author or the validator
carried the reported expense levels. The pipeline now gives the author the reported
operating lines and checks year-1 continuity (commit 58cf7bd and the second review's
fixes), described in the
[underwriting guide](underwriting.md#start-year-1-from-the-reported-results). The
first run's plan passes that check, within 2.4 points of the reported margin: its
$155 came from the rate and terminal conventions.

### Third paid run (AAPL, balanced, $10 allowance)

Run on commit da02cc6, it completed the whole workflow: research, plan, draft, four
reviews and three revisions (the default limit), in 26 requests with $6.79 reported.
It ended with unresolved findings, so no memo was approved.

- The plan took three requests. The first plan's stated EBIT margins disagreed with
  its own drivers in later years. The first repair wrote Apple's separately reported
  $1.456 billion of finance leases as a zero allocation inside debt. The second
  repair passed. Python now copies debt, finance leases and market equity from the
  reported bridges (commit 2f1145b).
- Year-1 EBIT margins were 31.4%, 32.6% and 33.9% (bear, base, bull) against the
  reported 33.0%.
- The bottom-up beta of 1.30 (74% Computers/Peripherals at 1.32 and 26% Software at
  1.25 in Damodaran's January table) gives a 10.65% initial cost of capital, moving
  to 8.88% by year 10.
- The weighted value is $209.08 against $356.27, or 0.59 of the price. The price
  implies a 7.46% discount rate against a 9.30% required return. Setting the terminal
  return on new capital equal to the terminal rate lowers the base value by $59, the
  largest convention step. With base margins and capital efficiency fixed, the price
  needs about 12.9% annual revenue growth for ten years.
- GPT-5.4 reviewed each draft, and material findings went 11, 10, 9 and 10. They
  concerned the memo's evidence and argument: central claims sourced to unverified
  search excerpts, convention deltas added together although they are computed one at
  a time, and an opposing case left unanswered. The author's corrections kept the
  forecast unchanged each time.
- Every review paid a format repair for its quotations; the first response is now
  anchored the same way (commit 66a539e). The memo body ran to about 5,600 words
  against a 4,500-word budget.

The three paid runs reported $15.73 in total.

### First-shot changes and replays

Run 3's review rounds cost $4.99 of its $6.79 and did not converge. An investigation of
its first draft traced most findings to the inputs the writing model received:
about 16 KB of the 232 KB 10-K reached the models, with no category, segment or margin
tables, so the writer used 27 unverified web excerpts for company facts; the writer and
reviewer applied different standards to those excerpts; and the writer did its own
arithmetic (a 60.7% products margin against 39.3% reported, a $290.88 buyback price
called "below" a $209.08 value). The changes described in the
[underwriting guide](underwriting.md#how-the-first-draft-is-produced) followed.

`tools/replay.py` re-ran the later stages on run 3's frozen evidence:

| Replay | Paid stages | Cost | Review of the first draft |
|---|---|---:|---|
| Run 3 as run (old pipeline) | plan, draft, review | $1.80 to the first review | 11 major, 3 minor; central weakness and gap "partly" |
| 1 | plan, draft, fix call, review | $2.90 (incl. $1.01 re-paid after a code change) | 3 major, 3 minor; both "yes"; all majors were unlabelled unverified material |
| 2 | fix call, review | $0.40 | 3 major, 4 minor; both "yes" |
| 3 | fix call, review (inline labels) | $0.40 | 2 major, 5 minor; both "partly"; no labelling or figure findings remained |

The plan passed on its first response in every replay. With cached evidence a GPT-5.4
review cost $0.07. The remaining major findings concern the argument (naming every
computed driver of the gap, answering the opposing case with operating evidence); the
memo sections now ask for both. The reviewer's verdict varied between replays of the
same draft, so one review verdict carries noise.

A four-reviewer Opus code review of these changes then reproduced 25 defects, 11 major,
including mixed pre- and post-split per-share history (NVDA), an average buyback price a
third too high (MSFT), a segment table dropped when two revenue concepts were tagged
(WMT), and completed runs stranded by a same-day code update under the new default of
one revision. All are fixed except product tables tagged on combined product and segment
axes (GOOGL, META, WMT), which are not yet extracted. The suite has 512 offline tests.

### Final live run (AAPL, balanced, $10 allowance)

One folder, resumed after each fix, $7.38 charged in total against the $10 allowance:

1. The plan call spent its whole 18,000-token limit on extended thinking and returned
   no text ($0.58). The plan stage no longer thinks; a thinking stage that ends that
   way is retried once without it.
2. The first draft drew 3 major findings and none minor; both the central weakness
   and the gap to price were judged handled. All three traced to code or prompts: a
   multiples footnote that said "integer model years" under stub timing, shift rows
   that showed year 1 only (the writer added the shift by hand), and no rule for
   attributing model outputs. Each was fixed.
3. The revision grew the memo to 4,284 words. The free length check sent a 1,300-word
   cut to the fix call, which overran its limit while deleting required conclusion
   rows, and the failure stopped the run ($0.44). Length is now left to the writing
   stages, an incomplete fix response no longer stops a run, and the revise prompt
   carries the shared standard and the current word count as a ceiling.
4. On the final code (a code change discards the plan and draft and keeps the
   evidence) the full cycle cost $3.54: plan, draft, fix call, review, targeted
   research, forecast response, revision, fix call, review. The first draft drew 4
   major findings and 1 minor (run 3 as run: 11 and 3), with the central weakness and
   the gap judged "partly" handled; the revision left 3 major and 3 minor, with both
   judged handled, at 3,731 words. The run ended
   `unresolved_findings`.

The weighted value was $237.99, $237.11 and $237.23 per share (0.67 of the price) in
the three plans written from this evidence. The last review's majors were a house tax
rate called unattributed although the sentence names it as a house assumption, and
plan-written monitoring and repurchase rows that cite unverified excerpts. The plan
and correction prompts now carry the evidence-tier rule; this change has not been
run live. The suite has 520 offline tests.

### Phase 1: removing the remaining failure classes (2026-11-15)

The target: on a benchmark of eight companies, the first draft's review has no blocker
and no major finding that survives an independent check, reruns on the same evidence
move the value by less than 2%, and a memo costs about $4 or less. No value is tuned to
the price.

Changes: the reported history adds operating income and EPS growth, shares
outstanding, the change in shares outstanding and shares repurchased; the rubric's rules
carry IDs and a finding is graded no higher than its rule; every reviewer blocker or
major is checked once more in a fresh context, and Python refutes "number in no source"
findings whose figures it can trace; Python states which inputs alone can and cannot
bring value to the price; historical buyback cases use the reported program figures;
the source register labels unverified sources. An Opus review of the first version
reproduced 8 defects, the worst letting a refutation of the assessment finding remove a
reviewer major with the same ID and pass the draft; all are fixed.

Replays from the plan stage on the final live run's evidence, first draft only:

| Replay | Code | Cost | Review of the first draft after the check |
|---|---|---:|---|
| 1 | finding check, rule IDs, share columns | $2.08 | 5 major, 3 minor; gap to price "no". Two majors were the conclusion and variant view naming different causes of the gap |
| 2 | + Python gap attribution, house-assumption labels | $2.08 | 1 major, 1 minor; weakness and gap "yes". The check refuted one major; the other called a figure from the history table absent |

Run offline on replay 2's saved review, the later Python fact-check refutes that last
major, leaving one minor finding: replay 2's first draft would have passed. That has not
been observed in a paid run. Weighted values were $232.71 and $242.27 (0.65 and 0.68 of
the price), 4% apart; the earlier three plans on this evidence were within 0.4%. The
stability target of 2% is not met: the plan author's forecasts vary between runs. The
suite has 547 offline tests.

### Microsoft (2026-11-15)

A live run, first draft only, cost $1.99 (one plan repair). The check refuted one
reviewer misreading and upheld one real error, a Microsoft Cloud gross margin set beside
the Intelligent Cloud segment's as one measure; 1 major, 1 minor. The review missed the
largest problem: year-1 reinvestment of $43.6 billion against $81.6 billion reported
(capital expenditure $115.9 billion less depreciation $34.3 billion), at sales-to-capital
1.55 against a reported three-year incremental rate of 0.78. A reinvestment continuity
check now sends such a plan back unless a cited basis explains the fall.

A replay from the plan stage on the same evidence cost $2.52 (two plan repairs). The plan
raised year-1 reinvestment to $53-66 billion (sales-to-capital 0.90-1.20) and stated no
basis. The base value moved from $760.16 to $751.11 and the weighted value from $778.94
to $790.32 (1.49 and 1.51 times the $523.88 price); the bear and bull cases moved more.
The value rests mostly on the growth and margin path and the 25% terminal return on new
capital (base value $510.13 at the terminal discount rate). The first draft drew 3
surviving majors: an RPO "further increase" from $678 to $677 billion, an unsupported
statement about Azure reporting, and a variant view the reviewer read as a second
attribution of the gap because the review prompt said no section may attribute it
otherwise. That wording now says no section may contradict the computed account. The
check refuted two false "unlabelled" findings.

Across the five first drafts on the final code (Apple live, Apple replays 1 and 2,
Microsoft live and replay), surviving majors were 4, 5, 1, 1 and 3. Most of the
remaining ones are single factual slips by the writer that a revision usually corrects.
The suite has 552 offline tests.

### Writer comparison on Microsoft (2026-11-15)

Three replays ran in parallel from the same saved Microsoft plan and evidence, so only
the writing model and the revision differed ($6.17 in total). OpenRouter now lists
Claude Sonnet 5.5 at $2/$10 per million tokens and Opus 5.5 at $4/$20, against $3/$15
for the configured Sonnet 4.6.

| Arm | Cost | First draft, surviving findings | After one revision | Prose words |
|---|---:|---|---|---:|
| Sonnet 4.6, one revision | $2.68 | 1 blocker ("accretive" read as trading language), 1 major (gap attribution); gap "partly" | 2 majors, both gap attribution; weakness and gap "partly" | 3,733 |
| Opus 5.5, first draft | $1.96 | 1 major (a segment margin written as "not shown"), 1 Python false positive; weakness and gap "yes" | not run | 2,865 |
| Sonnet 5.5, first draft | $1.53 | 3 majors, all gap attribution; "partly" | not run | 2,755 |

The Python quote-date check read "the valuation is dated 2026-11-15" as a quote date when
the draft had kept the two apart; it now reads clause by clause. The shared standard now
says naming the most sensitive convention step is not an attribution of the gap. The gap
attribution findings (rule M4) recur in every Sonnet draft and in the revision, and the
revision did not resolve them. One draft per arm is a small sample.

### One change set from a full investigation (2026-11-15)

Instead of more paid tests, five agents read every saved run (8 memos, 11 reviews, the
plans and ledgers) and swept 13 companies' SEC data, with no OpenRouter calls. Of 40
material findings, 14 concerned how the memo explains the gap to price and were mostly
induced by the prompts; most of the rest were writer slips, evidence-tier labelling and
re-typed tables. An independent memo audit found what no review had flagged: plans
forecast expenses in dollars and let them fall to half their share of revenue, so
margins rose in every scenario, bear included. The valuation audit found same-evidence
reruns agreeing within 4% only because 6-17% movements in individual inputs cancelled.
No stage reused a provider cache.

The change set, all offline and tested:

- Python states which inputs alone can and cannot bring value to the price; the
  conclusion does not restate it; rule M4 is only a contradiction of it; the reviewer's
  central-weakness and gap answers are recorded, not findings.
- House conventions by owner choice: terminal return on new capital 15%; weights
  25/50/25 unless cited; costs grow at about the reported ratio to revenue (capped at
  one for one) and final margins stay within 5 points of the reported peak unless
  cited; finance-lease additions count as reinvestment.
- Python refutes B2, M3 and M6 findings it can settle and findings refuted earlier on
  the same text; the draft is fenced in the review prompt.
- Python prints the reported history and segment tables and a scale check; free checks
  catch table rows, direction words, uncited frequencies and mentions of Python.
- Monitoring rows state the direction of their linked case.
- The evidence is a cached prefix for every Claude stage, and the review and finding
  check share one prefix (estimated $3 saving on a run with one revision); identical
  plan repairs stop; a dev profile runs the flow cheaply.
- A bug in summary removal could delete a memo written with ### sections; fixed.

- Data extraction (13-company free sweep): acquisitions, D&A, SG&A, buyback prices and
  share counts filled from the 10-K's inline facts where company facts lack them;
  product tables on combined product and segment axes; every ticker's 8-K earnings
  release as an issuer primary source; stale 10-Qs skipped; split false positives
  removed; finance-lease additions and leases signed but not commenced recorded;
  long-term debt read at principal within 0.1-3% of carrying value; marketable
  securities under available-for-sale tags; class share counts summed; banks and
  insurers refused before any paid stage. Preflight now passes for 11 of 13 companies
  (Amazon, Home Depot and Meta added); JPMorgan is refused as a bank and ExxonMobil's
  successor registrant has no annual report yet.

Two Opus reviews of the change set reproduced 12 defects, among them a carried-forward
refutation that could pass a draft, a cost-path check comparing different cost totals,
evidence cached where the thinking draft could not read it, a $10 allowance too small
for a revision cycle's reservations, buyback prices on share counts rounded to
millions, and a bank gate that refused money transmitters; all are fixed. The default
allowance is now $20 (a ceiling; expected spend for a run with one revision is about
$4.50).

None of this has been run against a paid model. The suite has 613 offline tests.

### Valuation conventions from an independent review (2026-11-26)

Claude Fable 5.2, at extra-high reasoning effort, reviewed four open conventions against
Damodaran's practice and the saved Apple and Microsoft plans. By owner choice its
package is now the house rule, with Damodaran's levels shown as panel rows:

- Terminal return on new capital: 15%, lowered to the median reported return on
  invested capital over five years where that is lower, never below the terminal
  discount rate. The panel adds the terminal rate plus 4 points.
- Costs: plans give R&D and SG&A as shares of revenue and Python builds the dollars;
  a line left out holds its reported share.
- Final-year EBIT margin ceilings with no citation exception: bear at most the
  five-year average, base and bull at most the five-year peak plus 5 points (less for
  low-margin businesses). The panel adds the base margin held at the peak.
- Headline: the base case. Bear and bull are stress cases without probabilities; no
  Monte Carlo.
- Reinvestment: the check covers forecast years 1-3 and either a low total or a high
  sales-to-capital sends the plan back unless a cited basis explains it. Finance-lease
  additions stay in reinvestment; leases signed but not commenced are disclosed and not
  deducted.

On the saved plans, before they were lost, the package moved the base value from about
$204 to $196 for Apple and from $578 to $560 for Microsoft (offline estimates against
prices of about $356 and $524). On real SEC data the ceilings are 44.2% (bear) and
51.8% for Microsoft, 31.3% and 38.0% for Apple, 3.6% and 5.5% for Costco, and 25.3% and
33.7% for Coca-Cola. Microsoft's reported net reinvestment is $106 billion a year at an
incremental sales-to-capital of 0.57, so a Microsoft plan growing revenue in the low
teens must hold sales-to-capital near 0.7 over years 1-3 or cite evidence that capital
spending will slow.

An independent Opus review of both commits reproduced six defects, all fixed: the
terminal-rate floor was undone whenever a locked plan was locked again, a median return
below the risk-free rate failed validation before the floor could run, an unbounded
median could not be saved, constant-rate plans were never floored, a company with no
reported R&D could not use the default shares, and separate selling and administrative
shares were counted twice. The exhibit no longer calls the headline a weighted value.

Not run against a paid model. The suite has 632 offline tests.

### Return on invested capital to Mauboussin's method (2026-11-26)

By owner request the ROIC analysis follows Mauboussin and Callahan's October 2022
Counterpoint Global paper. Four readers went through his papers on calculating ROIC,
intangibles and ROIC, ROIC in the investment process, market-expected return on
investment, base rates and fade, and measuring the moat. Morgan Stanley's and Eaton
Vance's sites refused automated fetches, so some came from archived or mirrored copies;
the 2025 capital-allocation and 2023 stock-compensation papers were not read.

The earlier ROIC (operating income after effective tax over beginning equity plus debt
less cash) gave Apple capital below zero, so its return counted as unbounded. The
operating approach gives Apple about $59 billion of capital in fiscal 2022 and an ROIC
of 173% (paper: 162%). On Microsoft's filings as of 2022 the method reproduces the
paper's example within a point or two (see underwriting.md). Across 16 companies the
latest ROIC runs from 6% (AT&T) to 140% (Nvidia); Walmart 14%, Home Depot 22%, Coca-Cola
23%, Costco 28%, Alphabet 42%, Microsoft 33%, Apple 129%. The house terminal-return
limit now reads this ROIC. Data fixes from the sweep: commercial paper tagged inside
short-term borrowings was counted twice (Microsoft), and Microsoft's fiscal 2017
short-term investments use a concept retired in 2018.

An independent Opus review checked the code against the paper's text and found the
arithmetic, lags and vintages right, and seven tagging and labelling defects, all
fixed: Nvidia's securities (ROIC 98.8% to 139.8%), Meta's and Amazon's equity
investments, Coca-Cola's trademarks (ROIC without goodwill 36.5% to 56.5%), Home
Depot's and Coca-Cola's current debt, Amazon's unreported R&D taken as zero, an
undisclosed omission of unusual-item adjustments, a median ROIC note cited to the
wrong paper, and a history field the new tax rate overwrote.

The suite has 652 offline tests.

### Mauboussin's steady state for the terminal return (2026-11-26)

By owner choice the terminal return on new capital now equals the terminal discount
rate in every scenario, replacing the 15% limit. The 10-year forecast is the
competitive advantage period, and the continuing value is year-11 NOPAT over the
terminal rate, as in Mauboussin's worked templates. His 2014 paper cites research putting market-implied
advantage periods at about 5 years for competitive industries and about 15 for stable
ones, and about 8 years on average for 1976-2007; the house uses the plan's 10 years
for every company. On earlier offline estimates the change lowers base values by
roughly a tenth to a seventh (Apple about $196 to $168, Microsoft $560 to $499); no
plan has yet been valued under it. The implied equity risk premium behind the discount
rate assumes the market earns more than its cost of capital on new investment, so
this convention is the more conservative pairing; the convention panel shows the
earlier rule and 15% beside it.

An independent Opus review of the change found that the pin could fall back to 15% when
the rate calculation failed for a reason the lock removed afterwards, and that every
alternative that moves the discount rate (rate shifts, flat-rate counterfactuals,
calibration comparisons, the implied return) kept the old terminal return and so added
or removed an excess return. The pin now runs last and raises the plan's own error, and
scenarios carry `terminal_roic_basis: "terminal_rate"` so the engine applies the
terminal rate of whatever rate path it values; rows that set a terminal return clear it.
A correction of a supplied plan is told to keep its own terminal return.

The suite has 655 offline tests.

### Three-lens critique and change set (2026-11-26)

Claude Fable 5.2, at extra-high reasoning effort, critiqued the branch at commit f87ae33
three times, from the perspectives of Aswath Damodaran, Michael Mauboussin and Stanley
Druckenmiller, with experiments on cached SEC facts and the shipped Apple plan and no
paid model calls. The main findings:

- Value / price was read against 1.00, although the house conventions value the index
  itself at about 0.65 of its price, so every company started about a third below the
  market before anything company-specific was said.
- The equity bridge stopped at debt, cash and finance leases, and value per share used
  basic shares. Non-marketable equity at Amazon and Alphabet, Coca-Cola's equity-method
  stakes, AT&T's noncontrolling interests and postemployment obligations and Oracle's
  preferred stock were all left out.
- R&D was expensed in the margin and charged again through terminal reinvestment, and
  the continuing value grew final-year NOPAT once more before capitalizing it, so
  terminal growth still added value.
- The docs and prompts called the 10 years Mauboussin's competitive advantage period for
  every company, and the forecast had no ROIC line, no base rates and one sales-to-capital
  ratio for ten years.
- The rate regime moved Apple's value more than its whole bear case: the same cash flows
  were worth 73% more at the end-2021 rate pair. The memo showed only a one-point shift,
  and its implied-return sentence vanished when no flat rate reached the price.
- Margin ceilings refused an inflection already in reported quarters (Nvidia in 2023)
  and left Uber with no passable bear case. The reinvestment anchor skipped Apple and
  Uber and put Nvidia's reference at 9.6, against 2.2 on the change in invested capital.

Owner decisions the same day, recorded in the
[underwriting guide](underwriting.md#house-conventions-the-plan-does-not-choose): the
10-year steady state stays the house rule, with horizons of 5, 15 and 20 years and
Mauboussin's industry fade as panel rows; the continuing value capitalizes year-10 NOPAT
with no extra growth step and adds back net R&D investment (R&D only, six-year life), by
the steady-state formula once amortizing the forecast's own R&D, tried first, was
dropped after the review below; Damodaran's revenue-weighted country risk premium is a
panel row only, because the S&P 500 implied premium already reflects US companies'
foreign revenue; base rates appear as printed percentiles with no gate; and the
balanced reviewer is GPT-6.2 Sol, the newest OpenAI generation in the catalog. This
replaces two statements in the steady-state section above: the 10 years are a house
horizon, and the continuing value is year-10 NOPAT over the terminal rate.

What changed, measured offline on the code after the review fixes below (23255b1).
Apple figures use the shipped revised example (a constant 10.02% rate, terminal returns
of 30-70%) and, for the exhibits, the critique's restatement of it under the current
conventions (rate glide, terminal return equal to the terminal rate, base headline, the
74/26 bottom-up beta), with R&D shares set as the lock sets them:

- **Continuing value and R&D.** Capitalizing final-year NOPAT, with no further growth
  step, multiplies the continuing value by 1/(1+g): the shipped example's base value goes
  from $162.07 to $159.53. Adding back $8.0 billion of net R&D investment to $239.1
  billion of final-year NOPAT takes it to $162.36. With the terminal return equal to the
  rate, the base value runs from $137.96 at 0% terminal growth to $141.31 at 5%, all of
  it through the R&D line; with R&D expensed it is $137.96 at both. Sales-to-capital can
  be a path, and each scenario's forecast ROIC and incremental ROIC are printed from the
  last reported invested capital.
- **Equity bridge.** Non-operating investments, noncontrolling interests, preferred stock,
  pension deficits (gross, before tax) and the dilutive increment enter the bridge, and
  the memo prints it line by line. Across the 16 sample companies dilution runs from
  0.1% of outstanding shares (Costco) to 3.8% (Procter & Gamble), other claims reach
  $28.5 billion (AT&T) and non-operating investments $68.7 billion (Alphabet). Apple
  adds nothing outside its cash and 58.4 million dilutive shares, which lower every
  value 0.4%. Some of the critique's amounts do not reproduce at the annual
  balance-sheet date, probably because they came from later quarter ends: Amazon's
  non-marketable equity is $16.2 billion there against the critique's $143.7 billion.
- **Preflight.** Johnson & Johnson's short-term borrowings line, Procter & Gamble's
  rounding and restricted-cash tagging, and Uber's mixed principal and carrying
  observations are now read from reported amounts. The free preflight, run live against
  SEC on the bridge commit (561ed2d), passes for all 16 sample companies (AAPL, MSFT,
  GOOGL, NVDA, AMZN, META, COST, KO, WMT, CRM, HD, JNJ, PG, UBER, ORCL, T), and net debt
  is unchanged for the 13 that already passed.
- **Exhibits.** On the restatement (base $148.64 against $148.42 before, 0.43 of the
  $344.17 price), horizons of 5, 15 and 20 years give −13.4%, +8.4% and +14.9%, and the
  industry fade (Technology Hardware 0.17 and Software 0.22, 16 years in all) +9.9%. The
  Treasury rate 2 and 1 points lower and 1 and 2 points higher gives +30.9%, +13.5%,
  −10.8% and −19.5%. Over the 120 monthly rate pairs ending November 2026 the base value
  runs from $146.57 (October 2026) to $267.00 (August 2021), with a median of $182.62.
  The index benchmark prints 0.80 beside the company's 0.43. With Damodaran's own November
  inputs the same structure gives about 0.72, so the stylized benchmark runs about 0.09
  high, and the memo calls it a steady state.
- **Implied return.** Where the terminal return follows the rate, the search starts at
  0.5%. The restatement's base case now solves at 4.5% against a 9.6% flat-equivalent
  required return; before the change set its base and bear rows printed "not solved".
- **Country risk row.** Weighted premiums over the US run from 0.09 points (AT&T) to 0.95
  (Coca-Cola), with all 16 companies' revenue mapped. Apple's 0.75 points raise its
  discount rates by 0.74 points and lower the shipped example's base value 9.7%.
- **Checks.** With the latest twelve months, base ceilings rise for Microsoft, Coca-Cola,
  Alphabet, Amazon, Nvidia and Oracle (Amazon 15.6% to 18.1%, Nvidia 67.4% to 70.2%).
  Uber's bear ceiling is its five-year peak of 10.7%, because its average is not
  positive, and its base ceiling is 17.4%. Nvidia's base ceiling stayed
  at 42.3% on filings to June and September 2023 and rose to 50.9% in December, once the
  inflection was in reported quarters. In a backtest at 120, 210 and 300 days after each
  fiscal year end, later margins exceeded the base ceiling within three years in 60 of
  420 company-dates, against 66 before. The invested-capital rate sets the reinvestment
  reference for 14 of the 16 companies (Nvidia 9.6 to 2.3, AT&T 2.0 to 0.5), Apple
  and Uber are now checked, and the revised Apple example's sales-to-capital of 3.0
  would go back for repair in every scenario.
- **ROIC table.** One-line SG&A now gets the intangibles-capitalized ROIC (Nvidia 105.6%,
  Johnson & Johnson 18.5%, Procter & Gamble 14.2%), small capital changes show n/m, and a
  tax note flags eight companies (Microsoft's latest ROIC is 33.1%, or 28.6% at its
  three-year median tax rate). R&D is the larger of the inclusive concept and its part in
  the history, the ROIC table and the reported operating lines, so Johnson & Johnson's
  R&D reads 15.6% of revenue in place of 0.1%. A J&J plan that omitted its R&D share would
  otherwise have held about 15 points of extra margin.
- **Quarters and base rates.** The evidence and the memo carry the latest eight fiscal
  quarters. Apple's base case grows 5.5% a year over 10 years, the 67th percentile for
  companies with more than $50 billion of sales; the growth the price requires, 10.8
  points more a year, is at the 99th percentile on the shipped example and above the 99th
  on the restatement.

Not implemented:

- A synthetic rating from interest coverage for the debt cost, a failure-probability row
  and a loss carryforward balance (Damodaran). The debt cost stays the plan's estimate,
  with the AA index yield as the only collected proxy; losses earn no tax credit; the
  terminal rate still falls as leverage rises. These limits weigh most on young, levered
  and loss-making companies.
- Regime stress cases built from each company's history, and rate shifts in bear and
  bull (Druckenmiller). The scenarios share one rate path under the house rules; the
  rate-regime rows value the base cash flows at other rates instead.
- A Monte Carlo exhibit (Damodaran): closed by the owner's earlier decision that day that
  the base case is the headline and bear and bull are unweighted stress cases.
- The industry fade or a company-specific horizon as the house rule (Mauboussin): the
  owner kept the 10-year steady state and chose panel rows.
- Also left out: a cited basis when forecast-end ROIC exceeds a persistence-implied
  level, clipping margins in Python with a row at the plan's own margin path, ranking the
  rate rows with the convention rows, a market-implied horizon row, FRED real-yield and
  breakeven series, and next-fiscal-year consensus.

#### Review of the merged code

Three independent Opus reviews of the merged code (engine, pipeline and data) found one
blocker, about ten majors and many minors. The blocker: a company whose R&D exceeds
revenue could never get a valid plan, because R&D shares above 1 were refused. Shares up
to 100 times revenue are now accepted, and the continuing value caps the share at one
less the final EBIT margin. Among the majors:

- Amortizing the forecast's own R&D made year-10 net R&D investment permanent and
  overstated value by 2-4% where R&D growth fades, so the add-back went back to the
  steady-state formula by owner decision. The index benchmark priced value and price on
  different timings and read about 2.5% low.
- A stock-funded acquisition collapsed the invested-capital rate (Salesforce's fiscal
  2022, with Slack: 0.30, against 0.70 once goodwill counts only up to cash paid).
- Quarterly growth mixed restated and original figures, and compared quarters of
  different length (Home Depot −3.8%, where sales per day rose 3.6%).
- The bridge dropped Meta's $7.4 billion of equity-method investments beside its
  non-marketable equity and netted Johnson & Johnson's $7.3 billion of plan surpluses
  against $4.7 billion of deficits; Procter & Gamble's R&D was capitalized twice inside
  its SG&A.
- The memo could read the index benchmark as a cause of the gap, and the largest
  horizon and rate-regime rows as convention steps.

All are fixed, except the items left open under Still open below. The reviews also found
two defects older than the change set, both fixed. At a valuation date one US calendar
day before the UTC retrieval, 11 of the 16 sample companies lost net debt, because the
financing absence scan counted only when it ran on or before that date, and a run would
have stopped at the coverage check after paying for its plan; the model's date also
moved value through the stub, about 6 cents a share a day for Microsoft. The scan now
counts on either side, and Python dates a model-written plan at the UTC date of the
latest retrieval. Shares could come from a cover months after year-end net debt
(Salesforce 823 million after buybacks, against 929 million on the balance-sheet date);
they are now counted on the net-debt date or a cover within 60 days. Prices that vary by
UTC hour are reserved at their highest level, so the economy profile can start.

With these fixes (23255b1) the suite has 850 offline tests, passing on Python 3.9, 3.12
and 3.13.

### Live runs on the change set (2026-11-27)

Three balanced runs (Claude Haiku 5.5, Claude Opus 5.5, GPT-6.2 Sol), run one after
another with fixes between them, each with a $20 allowance and the default one revision.
They reported $14.76 in total. Every plan passed on its first response.

| Run | Code | Cost | First draft | After one revision | Base value / price | Value / price |
|---|---|---:|---|---|---:|---:|
| Microsoft | 8f40f8b | $5.40 | 1 blocker, 6 major, 2 minor | 3 major, 3 minor; not approved | $360.15 / $489.93 | 0.74 |
| Apple | c1158dc | $4.50 | 1 blocker, 4 major, 3 minor | 3 minor; approved | $138.86 / $355.58 | 0.39 |
| Coca-Cola | db0804a | $4.86 | 2 blocker, 5 major, 3 minor | 2 major, 3 minor; not approved | $41.45 / $97.59 | 0.42 |

The stylized S&P 500 is at 0.80 of its price under the same conventions on that date.
The Apple memo is the first live run to pass review. The finding check refuted no
finding in any run.

- The Microsoft run stopped twice before its plan, for $0.13 in all. Claude Haiku 5.5
  reasons without being asked and OpenRouter counts that inside the output limit: a web
  lane spent 4,118 of 6,000 tokens reasoning, then the evidence synthesis 11,078 of
  12,000. A probe showed `reasoning: {"enabled": false}` gives Haiku none, while Opus
  5.5 rejects it ("Reasoning is mandatory"). Haiku stages now send it, and a response
  cut off at its limit is retried once at 1.75 times the limit instead of stopping the
  run (8f40f8b).
- Python's own wording caused surviving findings. Microsoft kept a major for calling the
  103.8 billion net-reinvestment reference reported, because the computed summary said
  "against the reported". Apple kept two minors for a median ROIC called reported and a
  note saying derived quarters are not reported on their own. Computed figures now say
  "computed from reported lines" or "computed from reported values" (c1158dc, db0804a).
- The rest were the writer's: an unverified figure restated in an evidence-gap note, a
  lease paragraph that called commitments capital expenditure, broker buy ratings
  reproduced from a search excerpt (Coca-Cola's first draft, removed in revision), a
  variant view that read a one-input test as exclusive, and a misattributed timing
  effect. The writing standard now covers evidence-gap notes, leases and outside
  ratings, and the summary states the base case's step from the last forecast year to
  the continuing value (free cash flow falls about half as reinvestment becomes terminal
  growth over the return on new capital), which two reviews asked for.

The runs' folders are kept outside the repository. No run has used the last fixes yet.

### Stabilization (2026-11-27)

The three live runs showed four problems with the process:

- Paid runs were serving as the test suite: a defect surfaced only when a run paid for
  the stage that exposed it.
- About 45% of a run's cost bought nothing. The evidence cache was written again after
  targeted research, and a forecast response was paid to answer "unchanged".
- Full rewrites in revision introduced new errors.
- On the same evidence the value moved 9-12% between forecasts. Four plan samples at
  temperature 0 valued Apple at $138 to $151 a share (an 8.7% spread) and Microsoft at
  $354 to $398 (12.0%), for $4.55 with `tools/replay.py --plan-samples`.

The changes, described in the
[underwriting guide](underwriting.md#how-the-first-draft-is-produced):

- **Three forecasts, averaged.** The balanced profile writes the plan three times from
  the same evidence (`--plan-samples`, 1 to 5) and values the mean of their inputs, with
  median industry weights (`consensus.py`). Across the 3-sample subsets of the four saved
  samples the base value then spread 1.0% for Apple and 2.9% for Microsoft. The subsets
  share samples, so independent runs will differ more. Extra samples cost about $0.30
  each because the evidence is cached. The first page states the range of the samples'
  values, and rationales no longer restate input figures.
- **Review loop.** The evidence block is frozen at the plan stage and cached for the whole
  run. Findings are answered by exact edits (`prose_edits_N`) that Python applies and
  checks. The forecast is reopened only for a finding that names a forecast input, and
  the memo is rewritten only when the forecast inputs changed or a required edit failed.
  Up to two rounds by default; both rules changed later that day (see below). Findings
  on text Python writes are listed separately and
  saved to `computed-text-findings.json`. Python owns its plan text, and model-facing
  JSON is rounded to six significant figures.
- **Memo layout and writing standard.** A computed first page, then the eight prose
  sections, valuation detail, reported history, method notes, sources and review status.
  Numbers read $139 and $34.3B, with units in table headers. The writing standard
  (`quality.WRITING_STANDARD`, rule N2) covers the prose only, and free checks enforce its
  style rules. The reviewer reads the delivered text, and `tools/rerender.py` rebuilds a
  saved memo for free.
- **Tools.** `tools/replay.py --plan-samples N`, `--consensus-only` and `--from review`,
  and `tools/consensus_check.py`, which recombines saved samples with no request.
- **Smaller fixes.** The rate block takes the plan's currency and unit (two of eight live
  samples had paid a repair for it). Non-operating investment lines keep a stable order,
  so samples send identical prompts. An audit of every note Python renders in four runs
  corrected the ones that misdescribed what the engine does.

Live results:

- **Smoke runs, dev profile.** A Coca-Cola run stopped at the plan stage for $0.53:
  Claude Haiku 5.5 wrote no valid plan in three samples of four attempts each. A replay
  from the draft cost $0.64 and showed the frozen cache and the edit rounds working live.
- **Microsoft, full run on 594276b: $7.34, unresolved.** A method note Python writes
  ("the rate alternatives keep this rule") read as wrong beside a diagnostic. The edit
  call asked for a forecast change, the forecast response rewrote the assumptions label,
  and the loop paid a full rewrite and a reviewer cache write in both rounds. d0bdbce
  keeps Python's text out of the forecast response and counts a response as a plan
  change only when a forecast input changes; bea453f corrects the note and the others the
  audit found.
- **Microsoft, review-only replay on edde0a4: $1.73, approved** with two minor findings
  after one edit round. The second review read the cache: $0.08, against $0.47 for the
  first.
- **Alphabet, fresh run on edde0a4: $4.77, approved** after two rounds with three minor
  findings. The base value is $221 against a price of $273.10 (0.81). The three forecast
  samples valued it at $206, $225 and $223.
- **Coca-Cola, fresh run on edde0a4: $5.47, unresolved.** Four of its six remaining
  blockers and majors were on computed notes and tables.

After these runs four independent auditors each read the computed text of one saved run
(Coca-Cola, Alphabet, Microsoft, Apple), with no paid run, and found 75 problems, about
20 of them factual. Two causes accounted for most: fixed notes that printed whether or
not they applied to the run, and tables that set unlike periods or bases side by side. Notes now print only when they apply, comparison rows match period
and basis, and guard tests check both (`test_stab_truth.py`). Two re-audits after the
fixes found 16 of 20 and 14 of 18 items fixed, plus a shorter list of smaller items,
which were fixed too. The same audits led to data fixes: pension liabilities read by
plan type, excluded cash categories listed with their amounts, Apple's own region
definitions, filing labels for segment members and the bases of history-table cells.
The audit reports are kept outside the repository.

The loop changed as well. Every unapplied required edit in the Alphabet and Coca-Cola
runs was an M5 correction that the figure guard rejected although the figure traced to
the filings, and each first round then paid a rewrite that drew new findings. Rules M4
and M5 now allow figure changes, an edit that does not apply gets one retry told the
reason, one still unapplied is carried to the next review, and the default is three
rounds (83f3b08).

- **Coca-Cola, review-only replays.** On 366aa6a: $2.23 for three edit rounds, with the
  prose clean. One blocker remained, on a new computed note that called the difference
  between the segment sum and consolidated operating income unallocated costs. With
  that note changed to state no sum and no cause (d22951b): $0.41, approved in one read
  with three minor findings.
- **Walmart, fresh run on d22951b: $4.26 including a fourth round, unresolved.** It had
  no stop, rewrite, forecast reopening or computed-text major. Blockers and majors went
  9, 3, 2, 1, then 3 across the five reviews, and 10 of those 18 were rule M1: company
  facts resting only on unverified excerpts. Walmart's November 19 earnings release had
  not reached the primary evidence, because SEC served its filing index with no document
  table. The release is now found through three index routes and keeps its statements,
  and free collection for the 16 sample companies gets each latest release with them,
  reported inputs unchanged (9bc302b). A free check, `unverified-company-fact`, now
  flags such sentences before review, with its rule in the shared standard (8b92aa9,
  d5dd853). Run offline on four first drafts, it would have caught 7 of the 9 findings
  of this kind.
- **Walmart, final fresh run on abd9600:** $4.03, three edit rounds, no rewrite and no
  forecast reopening. The first review had one finding of the unverified-excerpt kind
  against six in the earlier run, and every finding on the prose was resolved by the
  third round. One major remained, on computed text: the first-page row said revenue
  growth "cannot reach the price alone", although the engine's constant-growth reverse
  DCF reaches it at 34.8% a year. A bounded search that stops short now says what it
  tested, the first page gives the constant-growth answer, and a free check flags prose
  that calls a computed figure "reported" (b9fcbea).
- **Walmart, review-only replay on b9fcbea:** $0.42, approved in one read with 3 minors.

Approved memos on the rebuilt pipeline: Alphabet (fresh run), and Microsoft, Coca-Cola
and Walmart (review-only replays after fixes to computed text).

The reviewer audits computed text as strictly as it audits prose. Free audits of the
computed text by independent readers, before paying for a review, found far more
problems per dollar than paid runs did.

Spending on 2026-11-26 and 2026-11-27 is $51.12, matching the saved runs' cost
summaries: $14.75 for the first three runs, $4.55 for the plan samples, $1.17 for the
smoke runs, $7.34 for the Microsoft full run, $1.73 for the Microsoft replay, $5.47 for
Coca-Cola, $4.77 for Alphabet, $2.23 and $0.41 for the Coca-Cola replays, $4.26 and
$4.03 for the two Walmart runs and $0.42 for the Walmart replay. The suite has 1,047
offline tests, passing on Python 3.9, 3.12 and 3.13.

### Usability, robustness and the memo rebuild (2026-11-27 to 2026-11-28)

Four independent reviews were run on the launched code, each told to be adversarial:

- **New user.** Followed the README on a fresh clone. Overall C: first run C, ongoing use
  D+, error messages C-, documentation C, finding the output D+. The worst item was a
  run with no SEC email that ended after 30 seconds blaming share classes.
- **Command line.** 307 cases, 88 broke, from 34 defects (1 blocker, 15 major, 18 minor),
  mostly in saved state, input checking and the two helper tools. The valuation
  arithmetic held: about 110 of 135 bad edits to the model were refused with clear
  messages and no NaN or infinity reached a saved file.
- **Browser form.** 136 cases, 18 broke, none a blocker. No secret leaked and the Host,
  token, cross-origin and path checks all held. The worst was a run that could stay
  "running" until restart.
- **Memo.** Simplicity D, readability C, sharpness C, depth B, structure D.

The fixes are version 0.3.0 (see the changelog). Two parts need recording here.

**Memo text written by code.** The rebuilt layout was checked with a paid review of a
Walmart redraft: four rounds, eight major findings falling to five, four of the last five
in sentences the new layout's code writes, a different set each round. Paid review finds
these one or two at a time. Four independent readers then checked every code-written line
of four memos (about 1,500 lines) against the computed data, twice. The first pass found
20 major and 82 minor defects, the second 18 and 49. Among them: source web addresses
rewritten by a number formatter; a note saying the forecast-sample record was unavailable
when the saved run held all three samples; pensions the run never measured listed as
"nothing to deduct"; a forecast percentile beside a historical figure; banker's rounding
that showed 7.2% where the prose said 7.3%; and a benchmark described as the S&P 500 at
0.80 of "its price" when it is a stylized index against a constructed price. All but
seven are fixed in the generating code. A second Walmart review then ran four rounds
($2.87): five major findings, then three, then one blocker and one major twice. The last
two rounds found nothing in code-written text.

**The figure check.** The check that traces a prose figure to a source accepted "$351"
if any number in any filing matched it at any scale, so it matched counts and amounts
such as $351.1B, and a reviewer's valid finding on Microsoft was set aside on that basis.
A dollar figure with no unit now traces as dollars only, and a whole-dollar amount must
match a computed value or a source value that carries cents. On six saved memos this
flags the three unsupported Microsoft figures and nothing else.

Paid spend on 2026-11-28: $5.99 (two Walmart replays). No fresh run was made.

### Still open after 2026-11-14

- Under the six-section outline and the stricter review (2026-11-28), no memo has passed.
  The Walmart redraft ended three rounds with one blocker, one major and one minor
  finding, all in prose: a source citation attached to a computed value, and
  noncontrolling interests attributed to named businesses the evidence does not tie to
  the figure. Prose findings of this kind have not converged in three rounds.
- The usability and robustness fixes of 0.3.0 are covered by tests and by a repeat of the
  new-user steps; they have not been through a second independent review, and none has
  been tried on Windows.
- Code-written text still open after the audits: preferred stock or borrowings issued
  after the balance-sheet date are shown only when the run's reported facts hold them;
  the segment table is titled "Revenue" where the filing's lines are net sales; return
  on capital history adds back amortization of acquired intangibles only in the years the
  run collected it (Coca-Cola: fiscal 2021 to 2023), so later years are on a narrower
  basis, and depreciation history can change basis the same way (Microsoft).
- Three of the four memos audited carry prose written under the eight-section outline;
  only Walmart has been redrafted under the new one.
- Run folders are still named by a hash inside the clone; `--list` finds them.
- Five memos have passed review: Apple's first full run after one revision, and on the
  rebuilt pipeline Alphabet's fresh run after two rounds and the review-only replays of
  Microsoft, Coca-Cola and Walmart. No first draft has passed without a round.
- One fresh run on a company not used before has passed within three rounds unaided
  (Alphabet). Walmart's fresh run resolved every prose finding in three rounds and was
  held by one computed-text finding, fixed in code before its replay passed. Each new
  company so far has exposed at least one computed note or table that was untrue for
  it; `computed-text-findings.json` records them for fixing.
- The plan-prompt evidence-tier rule and the rubric clarification have not been run live.
- No paid run has yet shown a first draft with no surviving major finding; replay 2 does
  so only when the later fact-check is applied offline.
- Single forecasts on the same evidence spread 9-12% in value. Averaging three cut the
  spread across subsets of four saved samples to 1-3%, but the subsets share samples:
  repeatability across independent runs is measured only that way. One data point:
  Microsoft's fresh run valued the base case at $364, against $371 from the four saved
  samples.
- Saved runs show the data-side note changes (pensions by plan type, excluded cash,
  region definitions, history bases) only once they are recomputed.
- Apple tags no operating-lease discount rate, so its return on capital adds no lease
  interest to EBITA.
- The terminal return on new capital was the plan author's judgment (25% for both Apple
  and Microsoft) and the largest single sensitivity in both memos; since 2026-11-26 it
  is a house convention.
- The reinvestment check has run live once, before its reference became the lower of
  two rates; the value it produced for Microsoft rests on judgments the review accepted.
- Gap-attribution findings (M4) recur in every Sonnet draft and did not converge in a
  revision.
- Defaults moved to the newest generation in every slot (2026-11-15, and the balanced
  reviewer again on 2026-11-26): balanced uses Claude Haiku 5.5, Claude Opus 5.5 and
  GPT-6.2 Sol; economy uses DeepSeek V4.1 Flash, DeepSeek V4 Pro and Kimi K3.1 Pro. The
  balanced profile has run live (2026-11-27); the economy profile has not.
- The dev profile cannot write a plan: Claude Haiku 5.5 failed all three samples on
  Coca-Cola.
- The writer still occasionally does arithmetic the computed tables do not supply (a
  net share reduction stated a thousand times too small, then corrected to a wrong
  figure). The reported-history table carries no net share change.
- One review verdict carries noise: the same draft drew different majors in replays.
- The 16 sample companies pass the free preflight. JPMorgan is refused as a bank, which
  this model does not suit, and ExxonMobil's successor registrant had no annual report at
  the 2026-11-15 sweep and has not been tried since.
- Whether Apple's value / price is credible (0.67 in the 2026-11-14 runs, 0.43 for the
  offline restatement under the current conventions) rests on the discount rate and
  terminal returns, which the memo's convention panel and beta cross-checks show one
  change at a time, beside the stylized index's 0.80. No value is tuned to the price.
- Equity bridge: Nvidia's $12.9 billion of marketable equity is added in the bridge but
  stays in ROIC's invested capital. Lines left out because they may overlap the selected
  cash or another line are disclosed in the bridge (largest: Meta's $6.0 billion of
  marketable equity). Alphabet's $3.4 billion noncontrolling interest and Oracle's $24.1
  billion `Investments` are not tagged as balance-sheet lines and are not used.
  Unvested awards beyond the diluted count are not valued.
- The year-to-date fallback for the margin ceilings has run only on synthetic data, and
  Johnson & Johnson, with no operating income line, has no ceilings or year-1 margin
  check.
- Country risk labels are matched by name, and GDP weights the countries inside a region.
- The terminal-growth price requirement has no base-rate percentile.
- Under the glide a plan shorter than 10 years keeps a small effect from terminal
  growth beyond the R&D line, because its steady-state years are discounted at gliding
  rates that differ from the return on new capital; those years keep R&D expensed.
- The index benchmark is a steady state that runs about 0.09 above the same structure on
  Damodaran's own inputs.
