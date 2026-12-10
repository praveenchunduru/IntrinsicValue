# Web memo requests and the public archive

The invitation-only web worker is available in source. A live pilot needs an HTTPS
host and service configuration. The local browser form and command line save
results to the local output folder.

## Requesting a memo

Open your private invitation in a browser. Enter a stock ticker and approve the
displayed OpenRouter limit and public posting. OpenRouter handles sign-in and bills
your OpenRouter account. The form asks for the ticker and your approval. The worker
uses the service's own contact address for SEC filings.

An external agent can open the same invitation with a ticker prefilled. Use
`<origin>/?ticker=MSFT#<invitation>` and approve the request in your browser. The
archive records the company and date. The request accepts no agent or requester
attribution. Research run independently of the invitation has its own output.

The worker uses Balanced and three forecast samples. After a successful review,
the memo, report (Markdown, HTML, and PDF when available) and Excel model go
together into `documents/memos/<ticker>/<UTC-date>-<digest>/`. The confirmation
links to that folder. Request details, credentials, working files, and usage
records stay private. The invitation also shows request counts and reported
charges by stage, with retained estimates shown separately.

A run with open blocking findings stays out of the archive. The worker checks the
files against their reviewed hashes and withholds publication if it finds contact,
credential, or local-path text. If GitHub is unavailable, the finished files remain
on the worker for an archive retry. Identical packages for the same ticker and day
use one archive path.

## Running a private pilot

Run `python3 -m tools.hosted_memo` from the repository root behind an HTTPS proxy.
Set these values in the worker's private environment.

| Setting | Purpose |
| --- | --- |
| `MEMO_ORIGIN` | The exact HTTPS origin serving the form and OpenRouter callback |
| `MEMO_INVITATION` | A random URL-safe secret of at least 32 characters. Share only `<origin>/#<invitation>` with the tester |
| `MEMO_BUDGET` | The displayed maximum in dollars per request. Defaults to $10 |
| `SEC_CONTACT_EMAIL` | The service operator's contact for the SEC |
| `MEMO_ARCHIVE_TOKEN` | A fresh installation credential scoped to Contents write access to this repository |
| `MEMO_OUTPUT` | The private directory for run files, ideally on persistent storage |
| `PORT`, `MEMO_BIND` | Listener settings. The defaults are port 3000 and loopback |

The OpenRouter key issued for the request is used in memory. Before making paid
calls, the worker verifies the key has a spending limit within the approved amount.
If Balanced needs more allowance to start, the page gives the starting amount
and the run stops without charges.
Give the worker time to finish a full review even if the requester closes the tab.
Use a proxy configuration that suppresses callback query strings and request
headers in logs. The repository's rules for `main` must permit archive commits.
The archive credential needs to stay valid until publication.

The pilot takes one paid request per invitation. To retry a GitHub publication,
call `tools.public_memos.publish_completed_memo` on the saved run with a fresh
archive credential. This uses the saved package and makes zero model calls.
