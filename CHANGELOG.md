# Changelog

User-visible changes, newest first. Update with `git pull`; `python3 -m intrinsicvalue --version` shows the version you have.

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
