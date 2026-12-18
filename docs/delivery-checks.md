# What the historical delivery verifies

The delivered KO and AAPL examples remain unreviewed. A successful build confirms that the installed wheel reproduces the historical calculations, reading copies and expected open findings. It does not authorize a current investment decision.

Each company folder includes `sources.json`. The register lists the public citations, dates, available issuer and quote metadata and source digests. Source digests refer to the original evidence. The manifest authenticates the bytes of each delivered register. The release omits raw documents, contact details, source excerpts and local archive paths.

| Example | Expected findings before an offline preview |
| --- | --- |
| KO | No primary-linked strategy choice, measurable strategy test or independent grades |
| AAPL | The three KO gaps, the quote date relative to the valuation date and an undated investor FAQ at S20 |

The delivery job compares every finding’s area, identifier and reason, including duplicates, with the pinned list in `tools/deliver_memos.py`. It writes that list to `manifest.json`. The separate Jev preview adds one explicit finding for the unanswered request. A new, changed or absent finding fails delivery. Review the underlying evidence and model before updating a baseline. If a register changes, inspect the public fields and run the privacy checks before changing its SHA-256 pin.

The same job compiles temporary KO and AAPL initiations using historical inputs and synthetic analyst records. It covers positive net interest expense and net interest income, and verifies that every operating dispute reaches the owner calculation. The synthetic AAPL case must retain its date warning and withhold the affected studies. Its legacy assumption of a 50% perpetual return on incremental capital also triggers review. Reducing that return to its cost cuts the historical example’s model value from $159.53 to $137.96 per share. It checks the reported quote, operating cases, price hurdle, duration, shareholder receipts, study replay, HTML charts and expected unresolved checks. The initiation reference locks every unresolved reason, both sale prices, both annual returns, the unchanged-multiple alternatives, both hurdle prices, both buffered prices and their repriced returns. The job checks that the reader sees the hold status, the returns and the word “Withheld” in place of the purchase thresholds. Reviewers can still reproduce those thresholds from the machine records. It discards both synthetic editions. No paid review, provider request or new issuer research runs in this job.

**Edition PDF output is unsupported.** The checkout-only PDF tool is outside the wheel and delivery tests. Other CI jobs test browser printing and workbook recalculation separately.

For a local run with an installed wheel, use a new output directory and supply the wheel file that matches the environment.

```sh
python -I tools/deliver_memos.py --check --out dist/examples --wheel dist/investmentideas_research-*.whl
python -m unittest tests.public_runner.test_decision_memo.DeliveryTests -v
```
