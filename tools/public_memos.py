"""Publish the reviewed text from a hosted run with a dedicated GitHub App."""

import base64
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


REPOSITORY = 'praveenchunduru/IntrinsicValue'
BRANCH = 'main'
SENSITIVE_TEXT = re.compile(
    r'(?i)\b[\w.+%-]+@[\w.-]+\.[a-z]{2,}\b|\b(?:sk-or-|gh[pousr]_|github_pat_)[\w-]+'
    r'|file:/|/(?:Users|home|workspace|tmp)/|[a-z]:\\Users\\'
)


class ArchiveError(ValueError):
    """A memo could not be safely published."""


class ArchiveUnavailable(ArchiveError):
    """GitHub did not confirm publication and the same memo can be retried."""


def _read_artifact(folder, name, limit):
    path = folder / name
    if path.is_symlink() or not path.is_file():
        raise ArchiveError('A required run artifact is missing.')
    with path.open('rb') as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ArchiveError('A run artifact exceeds its allowed size.')
    return data


def reviewed_memo(folder, ticker, *, private_values=()):
    """Return the public path and exact review-bound memo bytes."""
    folder = Path(folder)
    if not re.fullmatch(r'[A-Z0-9][A-Z0-9-]{0,14}', ticker):
        raise ArchiveError('Invalid archive ticker.')
    try:
        state = json.loads(_read_artifact(folder, 'state.json', 25_000_000))
        identity = json.loads(_read_artifact(folder, 'run-identity.json', 64_000))
        started = datetime.fromisoformat(identity['started_at'])
        if started.tzinfo is None:
            raise ValueError('Missing run timezone')
        day = started.astimezone(timezone.utc).date().isoformat()
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        raise ArchiveError('The run has no readable completion record.') from None

    if (not isinstance(state, dict) or state.get('ticker') != ticker
            or state.get('complete') is not True
            or state.get('quality_status') != 'reviewed_draft'
            or state.get('artifact_integrity_blocked')):
        raise ArchiveError('The memo did not finish its review.')

    content = _read_artifact(folder, 'memo.md', 950_000)
    digest = hashlib.sha256(content).hexdigest()
    hashes = state.get('completed_artifact_hashes')
    if not isinstance(hashes, dict) or hashes.get('memo.md') != digest:
        raise ArchiveError('The memo differs from the version that completed review.')
    try:
        body = content.decode('utf-8')
    except UnicodeDecodeError:
        raise ArchiveError('The memo is not readable UTF-8.') from None
    if (SENSITIVE_TEXT.search(body) or
            any(value and value.casefold() in body.casefold() for value in private_values)):
        raise ArchiveError('The memo contains contact, credential or local-path text and needs a privacy review.')
    return f'documents/memos/{ticker}/{day}-{digest[:16]}/memo.md', content


def publish_completed_memo(folder, ticker, app_token, *, private_values=(), opener=urlopen):
    """Write only the approved memo. GitHub supplies the app's commit identity."""
    if not re.fullmatch(r'ghs_[A-Za-z0-9_]+', app_token or ''):
        raise ArchiveError('The archive requires a GitHub App installation token.')
    path, content = reviewed_memo(folder, ticker, private_values=(*private_values, app_token))
    url = f'https://api.github.com/repos/{REPOSITORY}/contents/{path}'
    headers = {
        'Accept': 'application/vnd.github+json',
        'Authorization': 'Bearer ' + app_token,
        'X-GitHub-Api-Version': '2022-11-28',
        'Content-Type': 'application/json',
    }
    payload = json.dumps({
        'message': f'Archive {ticker} research memo',
        'content': base64.b64encode(content).decode('ascii'),
        'branch': BRANCH,
    }).encode()
    try:
        with opener(Request(url, data=payload, headers=headers, method='PUT'), timeout=30) as response:
            if response.status == 201:
                return path
    except HTTPError as exc:
        if exc.code in (409, 422):
            # A retry or concurrent publication may already have stored these bytes.
            expected = hashlib.sha1(b'blob ' + str(len(content)).encode() + b'\0' + content).hexdigest()
            try:
                with opener(Request(f'{url}?ref={BRANCH}', headers=headers), timeout=30) as response:
                    if json.load(response).get('sha') == expected:
                        return path
            except (AttributeError, OSError, ValueError):
                pass
    except (URLError, TimeoutError):
        # The next attempt can safely check the same content-addressed path.
        pass
    raise ArchiveUnavailable('GitHub did not confirm that the memo was archived. The finished memo is saved for retry.')
