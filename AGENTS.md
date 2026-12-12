# Portable runner

Owner-authorized OpenRouter API integration. Python standard library only at
runtime. Keep the local interface on loopback; preserve host checks and CSRF token.
Never save API keys or echo provider response bodies on errors. Persist spending
reservations before requests and preserve them if billing is uncertain. Mock model
calls in CI; live paid calls require an explicitly supplied OpenRouter key.

## Fresh research requests

When someone requests a **fresh** research run, handle the version check yourself.
Use the current `main` of `praveenchunduru/IntrinsicValue` unless they specify a
revision. Start in a new, private project directory. Leave earlier runs, local
edits and their spending records intact. A clean clone keeps a same-day ticker
from silently resuming an earlier job.

Set `SEC_CONTACT_EMAIL` privately for SEC access. From the new directory, use
the requested ticker in place of AVGO.

```sh
set -e
git clone --single-branch --branch main https://github.com/praveenchunduru/IntrinsicValue.git research
cd research
git rev-parse --short HEAD
python3 - <<'CHECK'
from pathlib import Path
from investmentideas import pipeline
if Path(pipeline.__file__).resolve().parent != Path.cwd() / "investmentideas":
    raise SystemExit("Python loaded the runner from a different checkout.")
CHECK
python3 -m intrinsicvalue AVGO --memo --dry-run
```

Verify that the module is inside this checkout. If the update or free input
check fails, stop and explain why. Use the agent's secure environment for
credentials. Never ask for a key in chat or copy a credentials file into the clone.

With the user’s approval for this new run and `OPENROUTER_API_KEY` available
privately, continue in the same checkout with the same options. Replace
`--dry-run` with `--require-final` and pass the approved amount as `--budget`. Use Balanced with three
forecasts and independent review by default. Keep the output directory available
for the user and any retry. Exit code 2 can indicate open review findings.
Check the effective DCF date against the quote date before describing a value as current. Report the revision, review outcome, files produced,
and actual charges and holds.

A retry or a request to finish an existing job uses its original directory and
ledger. Use `--list` and [named resume](docs/reference.md#editable-auditable-output)
to identify it. Never restart a paid job with a fresh budget on your own.
Local output stays local. Only claim public archiving after verifying the files
in [the archive](documents/memos/README.md).
