# Inspect forecast repairs offline

Keep `state.json` private. It contains the run's existing stage cache and research material.
The runner adds numerical changes under `forecast_repair_history` in that file only.
Reading the history requires no credentials and makes no requests.

From the run directory, print the changes in order.

```sh
python3 - <<'PY'
import json
from pathlib import Path

state = json.loads(Path("state.json").read_text(encoding="utf-8"))
for row in state.get("forecast_repair_history", []):
    print(row["stage"], row["outcome"], "sample", row["sample"], "ledger entry", row.get("ledger_entry"))
    for kind in ("changes", "effective_changes"):
        for field, pair in (row.get(kind) or {}).items():
            print(" ", kind, field, pair["before"], "->", pair["after"])
PY
```

## How to read a row

- A planner repair compares the preceding rejected proposal with that sample's next attempt.
  An `accepted` sample passed validation. The consensus can still use a combination of samples.
  An initial plan that passes on the first try has no repair row.
- A review has `sample` set to `null`. The first response compares with the forecast shown
  to the reviewer. Each repair compares with the previous response. A formatting retry
  compares with the forecast shown to the reviewer when the first response could not be read.
- `changes` shows the proposal. For instance, sales-to-capital moving from 0 to 2 can
  fix a rejected response even if the prior valuation already used 2.
  Only an accepted review correction has `effective_changes`. This compares the prior
  valuation with the one actually adopted, including derived growth and EBIT margins,
  the applied terminal return and the value per share. Check this field to see what stuck.
- `rejected` means the proposal failed. A later attempt may pass. Review outcomes
  `unchanged` and `text_only` retain the forecast. `unavailable` indicates a response
  that supplies no valuation.
- When present, `ledger_entry` counts from 1 in the run's spending ledger. Cached replays
  reuse that entry. A fresh attempt after discarded stages has a new entry. Older runs
  may lack history. A missing history gives no evidence about earlier attempts.

Rates use decimals. Arrays start at forecast year one. The log retains numeric paths
and target specifications only for fields that changed. An empty object means no
tracked number changed. A null comparison means there were no comparable scenario
objects. A null value means that side had no usable number for the field or year.

The history excludes response text, error messages, source passages and credentials.
Model-supplied component, sector and custom expense names appear as the first 12 hex
digits of the SHA-256 digest of their UTF-8 name. Standard R&D and SG&A field names
remain readable. The history is excluded from prompts and reader deliverables.
