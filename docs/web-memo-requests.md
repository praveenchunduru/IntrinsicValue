# Web memo requests and the public archive

The invitation-only web worker is available in source. It needs an HTTPS host, an
operator SEC contact, and a GitHub publishing app before it can accept live requests.
The local browser form and command line save results to the local output folder.

## Requesting a memo

Open your private invitation in a browser. Enter a stock ticker and approve the
displayed OpenRouter limit and public posting. OpenRouter handles sign-in and bills
your OpenRouter account. The form asks for the ticker and your approval. The worker
uses the service's own contact address for SEC filings.

The worker uses Balanced with three forecast samples, the memo, the research report,
and its Excel model. After a successful review, it archives the memo at
`documents/memos/<ticker>/<UTC-date>-<memo-digest>/memo.md`. The confirmation links
to that GitHub file. The Git history identifies the publishing app. The archive
contains the reviewed memo text. Provider credentials, SEC contact details, the
model, the run folder, and usage records stay outside the public archive.

A run that stops or has open blocking findings stays out of the archive. The worker
checks the memo against its reviewed file hash and withholds publication if it
contains contact, credential, or local-path text. If GitHub is unavailable, the
finished memo remains on the worker for an archive retry. Identical memo bytes for
the same ticker and day use one archive path.

## Running a private pilot

Run `python3 -m tools.hosted_memo` from the repository root behind an HTTPS proxy.
Set these values in the worker's private environment.

| Setting | Purpose |
| --- | --- |
| `MEMO_ORIGIN` | The exact HTTPS origin serving the form and OpenRouter callback |
| `MEMO_INVITATION` | A random URL-safe secret of at least 32 characters. Share only `<origin>/#<invitation>` with the tester |
| `MEMO_BUDGET` | The displayed maximum in dollars per request. Defaults to $10 |
| `SEC_CONTACT_EMAIL` | The service operator's contact for the SEC |
| `MEMO_GITHUB_APP_TOKEN` | A fresh installation token for a dedicated GitHub App with Contents write access to this repository |
| `MEMO_OUTPUT` | The private directory for run files, ideally on persistent storage |
| `PORT`, `MEMO_BIND` | Listener settings. The defaults are port 3000 and loopback |

The OpenRouter key issued for the request is used in memory. Before making paid
calls, the worker verifies the key has a spending limit within the approved amount.
If Balanced needs more allowance to start, the page gives the starting amount
and the run stops without charges.
Give the worker time to finish a full review even if the requester closes the tab.
Use a proxy configuration that suppresses callback query strings and request
headers in logs. The repository's rules for `main` must permit the publishing app
to add archive files. The GitHub App token needs to stay valid until publication.

The pilot takes one paid request per invitation. To retry a GitHub publication,
call `tools.public_memos.publish_completed_memo` on the saved run with a fresh app
token. This uses the saved memo and makes zero model calls.
