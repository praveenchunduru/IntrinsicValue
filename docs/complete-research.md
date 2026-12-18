# From a saved operating valuation to a complete initiation

A reader should be able to describe the company, explain what the next sale costs, name the disagreement with the market and state the return at today's price. Read the decision without the exhibits first. Then try to disprove it.

## What runs automatically

A native operating run writes `research-studies.md` beside the last reproducible valuation when the inputs support a calculation. An approved research thesis also brings dated evidence leads and model comparisons into the author's context. The notebook is private working material. It cannot confer a review result on the memo.

The [full workflow](../MEMO_STANDARD.md) adds the argument, exhibits and integrated studies to a new directory. Run these commands with an existing private operating-company research directory, using the same hurdle and discount for the two steps. The rates here are examples.

```sh
python3 -m investmentideas.initiation RUN --hurdle .09 --buffer .15 --dry-run
python3 -m investmentideas.initiation RUN --hurdle .09 --buffer .15 --record analyst.json
```

Both commands are offline. The first lists computed studies, evidence leads, missing evidence, strategy cases and an input digest. The second reads analyst judgments. An offline record can also use the documented `--studies`, `--asset-review`, `--competition-sources` and `--strategy-revision` inputs. Keep them attached to the correct parent. A saved edition can be reopened without a new provider request. A separate paid writer remains opt-in. Financial institutions and other specialist businesses still require an appropriate valuation route.

When dated company facts are available, the initiation also reconstructs annual and quarterly sales, operating cash, investment and shares. Read the gaps next to the figures. The history separates weighted average shares from period-end shares. A cumulative filing can support a quarterly difference only on a consistent reporting basis. Conflicts and missing quarters break affected trailing totals.

The [decision page](initiation-checks.md) leads with the operating thesis, the return at the quote and the sale needed for the hurdle. It keeps the full financing, sensitivity and cash-flow records in evidence. The comparison of a strategy test with the base uses the actual repriced dispute and the same holding period. An opening alone cannot clear a review.

## What the analyst supplies

- Start with the [initiation record](../investmentideas/initiation.py) and [owner paths](../investmentideas/owner_evidence.py). Use one forecast and holding period to govern the decision. Explain the strongest contrary case and the cost of being wrong. Describe how an observed operating change reaches cash per share.
- Answer the ten questions in [fieldwork](../investmentideas/fieldwork.py). A finding requires a measured observation, a counterargument from another dated disclosure, an economic mechanism, an actual repriced case and a measurable public test. A gap needs its consequence. Customer choice, incremental economics, recurring cash, management, bargaining power and funding must be substantiated before clearance. Explain limits on cohorts, ownership, outside estimates and obligations explicitly. A reviewer must still judge material omissions and verify that each cited passage supports the conclusion.
- For analyst-written supporting studies instead, map the six core topic IDs (`customer`, `economics`, `accounts`, `management`, `power`, `funding`) to distinct supplied study IDs in `study_topics`. Include the other four where relevant. Automatic chapters do not count as independent analyst findings.
- Use [operating_checks](../investmentideas/operating_checks.py) for new versus existing capacity, displaced sales, staged expansion, outside earnings gaps and joint funding stress. Use full currency units. For a commitment, give the consecutive remaining balances for the same obligation and the payment already in cash flows. Verify the latest amendment separately. Silence in the next filing cannot establish settlement.
- Use [activity](../investmentideas/owner_activity.py) for dated disclosures of insider transactions, fund positions, matched fund flows and incentive targets. The share count, scope, transaction code and filing type matter. A smaller position alone cannot identify a change of conviction. [Competition research](competition-scout.md) distinguishes announcements from shipped products and covers adjacent layers, substitution and channel control.
- A later operating judgment can have its own `decision_path`. Supply `study` (the exact study ID), `dividends` (ten annual per-share amounts), `exit_price` and `exit_pe` (each keyed by `"5"` and `"10"`). Display both prices and multiples in that study. The decision uses those receipts and the original quote, hurdle and safety discount. The initial scenarios and original return table move to Evidence for comparison. Confirm the EPS, distributions, dilution, exit multiple and reasons to depart from the initial forecast by hand. Recomputing the receipts cannot establish that a future buyer will pay the stated multiple.

## Two separate readings

```sh
python3 -m investmentideas.report_eval EDITION --family operating --jev-prose --jev-preview > local-preview.json
```

The local preview shows the actual excerpts in two requests. Four questions cover only the opening, including its tables. Can the reader recover the chosen return and exit, identify the price for action or why it is withheld, explain the economics of one additional sale and state the strongest reason the market could be right? Seven questions cover the investment argument for clarity, voice, pace, specificity, causality, decision and disproof. Check flagged passages against the facts. Warnings and classifier results never certify prose. The preview transmits nothing. Never send private text to a public-example reviewer. Live Jev requires separate approval, an exact public digest and a separate spending cap.

For linked owner returns, [collect and seal each calculation](blind-review.md) before sharing the manuscript or preview. Otherwise generate a form with `python3 -m investmentideas.report_eval EDITION --family operating --sheet`. Give each independent reader their own form. Preserve the frozen directory, with the same snapshot and separate author and reviewer identities. The 81 anchored questions apply to the entire manuscript including the studies. Check calculations and cite actual passages. A different edition needs a new review.

## Reopen inherited findings on an unchanged operating model

```sh
python3 -m investmentideas.finding_review NATIVE EDITION > docket.json
python3 -m investmentideas.finding_review NATIVE EDITION left.json right.json > decision.json
```

This route is limited to the same issuer, run, underlying assumptions, scenarios and original source prefix. It supports additional tests. It checks the last reviewed valuation against the current one and refuses invalidated or unrelated holds. Never edit the parent to fit this route.

Each reader adds the docket digest in `docket` and a `resolutions` array to their completed grade sheet. For every item supply its exact `id`, `status` (`open` or `resolved`), a visible `anchor` and an individual `note`. Independently rebuild each case and changed scenario. Enter `value` per share, `change` at full precision and first forecast `cash` in model currency units. For a case compare with the current base. For a changed scenario compare with its own prior value. Inspect all forecast periods and the terminal bridge as well.

Disagreement, missing grades, stale evidence or another hold keeps the edition open. The most favorable result is eligibility for editorial review of the successor. The native hold stays in the historical record. This command neither publishes a report nor guarantees accuracy.

## Optional checked PDF

For the full initiation with studies, run `node tools/edition/print.cjs EDITION NEW.pdf`. This optional workstation tool uses Playwright with Chromium, Poppler, and a Python interpreter with pypdf and markdown-it-py. Set `CHROME` or `PYTHON_READER` for nondefault locations. The Python runner still uses only the standard library. The printer blocks network requests and checks text, destinations, page layouts and bookmarks before copying to a new path. Inspect the pages visually as well.
