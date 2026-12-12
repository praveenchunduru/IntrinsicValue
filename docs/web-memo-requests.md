# Web memo requests and the public archive

The invitation-only web worker is available in source. A live pilot needs an HTTPS
host and service configuration. The local browser form and command line save
results to the local output folder.

## Requesting a memo

Open your private invitation in a browser. Enter a stock ticker and approve the
displayed OpenRouter limit and public posting. OpenRouter handles sign-in and bills
your OpenRouter account. Keep the one-day key expiry shown on OpenRouter. The worker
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
on the worker. Open the invitation and use **Retry GitHub archive** to publish
them. This rechecks the saved package and makes zero model calls. Identical
packages for the same ticker and day use one archive path.

## Running a private pilot

Run `python3 -m tools.hosted_memo` from the repository root behind an HTTPS proxy.
Set these values in the worker's private environment.

| Setting | Purpose |
| --- | --- |
| `MEMO_ORIGIN` | The exact HTTPS origin serving the form and OpenRouter callback |
| `MEMO_INVITATION` | A random URL-safe secret of at least 32 characters. Share only `<origin>/#<invitation>` with the tester |
| `MEMO_BUDGET` | The displayed maximum in dollars per request. Defaults to $10 |
| `SEC_CONTACT_EMAIL` | The service operator's contact for the SEC |
| `MEMO_ARCHIVE_TOKEN_FILE` | Private file containing the current GitHub installation token with Contents write access. The worker rereads it when checking or publishing to the archive |
| `MEMO_ARCHIVE_TOKEN` | An installation token supplied directly for a short pilot. The file setting takes precedence |
| `MEMO_OUTPUT` | The private directory for run files and invitation receipts. Use persistent storage and keep the same directory across restarts |
| `PORT`, `MEMO_BIND` | Listener settings. The defaults are port 3000 and loopback |

The OpenRouter key issued for the request is used in memory. Before making paid
calls, the worker verifies that OpenRouter reports a spending limit within the
approved amount and a key expiry within one day. [OpenRouter authorization settings](https://openrouter.ai/docs/guides/overview/auth/oauth#authorization-url-parameters)
If Balanced needs more allowance to start, the page gives the starting amount
and the run stops without charges.
Give the worker time to finish a full review even if the requester closes the tab.
Use a proxy configuration that suppresses callback query strings and request
headers in logs. The worker checks the archive branch and Contents write access
before accepting a request. The repository's rules for `main` must permit the
final archive commit. Keep the installation token current until publication.

The pilot takes one paid request per invitation. The worker saves the invitation
receipt before model work starts. After a restart, the invitation still shows
the completed archive, a package awaiting publication, or an interrupted run
with its saved charges and reservations. If review finished before publication
started, the worker can offer an archive retry after verifying the saved
package.

## Recovery under one spending limit

The invitation server holds the temporary OpenRouter key in memory. Each research
attempt runs in a separate Python process. The server sends the key through a
private input pipe. Only the server can publish the reviewed research.

If the research process exits unexpectedly after billed work, the server retries
once when all recorded calls completed with known costs. It rechecks the provider
limit and expiry and resumes the same named run. Outstanding holds, ambiguous
charges and repeated crashes stop automatic recovery. A handled research error
also pauses the job so the cause can be fixed.

For an eligible paused run, **Continue saved research** reuses the connection for
up to one hour or until the key expires, whichever comes first. It accepts no
changes to the ticker or allowance. After installing a tested worker fix, leave
the invitation server running. The next attempt loads the new worker code.
Changed research inputs or prompts can invalidate cached work and require review.
The original cap still applies. An exhausted budget cannot be topped up by retrying.

Restarting the invitation server itself loses the in-memory connection.
When the worker can verify the saved run and its spending record, reopen the
invitation, check the ticker and remaining amount, and choose **Reconnect OpenRouter**.
OpenRouter will ask you to authorize a new temporary key. Its limit is the
unused part of the original allowance, rounded down to cents. Previous charges
and unresolved reservations still count. A new start on that invitation is
refused. If the completed files only need publishing, use **Retry GitHub
archive** instead. That needs no new model authorization.

During research, the invitation reads reported charges and pending holds from
the latest checkpoint. If the worker stops, a restart preserves those records.
Keep the private output directory and original spending limit across restarts.


The offline release check runs `python -m unittest tests.public_runner.test_worker_recovery -v`.
It kills a real child after a simulated paid stage, checks that stage is reused
under a single exchange, and exercises expiry, duplicate requests, uncertain
billing and server shutdown. No OpenRouter or publishing secrets are needed in CI.
