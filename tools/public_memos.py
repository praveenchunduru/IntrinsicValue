"""Archive the reviewed deliverables from a hosted run as one Git commit."""

import base64
from datetime import datetime, timezone
import hashlib
from html import unescape
from io import BytesIO
import json
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile


REPOSITORY = 'praveenchunduru/IntrinsicValue'
BRANCH = 'main'
REQUIRED = ('memo.md', 'report.md', 'report.html', 'model.xlsx')
OPTIONAL = ('report.pdf',)
OPENROUTER_KEY_PATTERN = re.compile(r'sk-or-v1-[0-9a-f]{64}', re.I)
SENSITIVE_TEXT = re.compile(
    r'(?i)\b[\w.+%-]+@[\w.-]+\.[a-z]{2,}\b|\b(?:sk-or-|gh[pousr]_|github_pat_)[\w-]+'
    rf'|{OPENROUTER_KEY_PATTERN.pattern}|file:/|[a-z]:\\Users\\'
)
LOCAL_PATH = re.compile(r'/(?:Users|home|workspace|tmp)/', re.I)
HTTP_LINK = re.compile(r"https?://[^\s<>\"'()[\]{}\\]+", re.I)


class ArchiveError(ValueError):
    """The research package could not be safely published."""


class ArchiveUnavailable(ArchiveError):
    """GitHub did not confirm publication and the same files can be retried."""


def _read_artifact(folder, name, limit):
    path = folder / name
    if path.is_symlink() or not path.is_file():
        raise ArchiveError(f'A required run artifact is missing: {name}.')
    with path.open('rb') as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ArchiveError(f'A run artifact exceeds its allowed size: {name}.')
    return data


def _without_public_path(match):
    url = match.group()
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    host = parts.hostname or ''
    if (not re.fullmatch(r'[a-z0-9.-]+\.[a-z]{2,}', host, re.I)
            or host.endswith(('.local', '.localhost')) or parts.username is not None):
        return url
    # A path segment in a public citation is fine. Its query and fragment can
    # still carry text copied from the local machine.
    return f' {parts.query} {parts.fragment} '


def _check_text(text, private_values):
    decoded = unquote(unescape(text))
    folded = decoded.casefold()
    if (SENSITIVE_TEXT.search(decoded) or any(value in folded for value in private_values)
            or LOCAL_PATH.search(HTTP_LINK.sub(_without_public_path, decoded))):
        raise ArchiveError('The research package contains contact, credential or local-path text '
                           'and needs a privacy review.')


def _check_artifact(name, content, private_values):
    try:
        if name == 'model.xlsx':
            # The project generates plain OOXML workbooks with a fixed project creator.
            # Check the contents rather than scanning the compressed ZIP file.
            with ZipFile(BytesIO(content)) as book:
                parts = book.infolist()
                if (len(parts) > 200 or sum(part.file_size for part in parts) > 32_000_000
                        or any(not part.filename.endswith(('.xml', '.rels')) for part in parts)):
                    raise ArchiveError('The workbook contains unsupported attachments.')
                properties = book.read('docProps/core.xml').decode('utf-8')
                creator = re.findall(r'<dc:creator>([^<]*)</dc:creator>', properties)
                modified = re.findall(r'<cp:lastModifiedBy>([^<]*)</cp:lastModifiedBy>', properties)
                if creator != ['IntrinsicValue'] or any(value != 'IntrinsicValue' for value in modified):
                    raise ArchiveError('The workbook contains unexpected author metadata.')
                for part in parts:
                    _check_text(book.read(part).decode('utf-8'), private_values)
        elif name == 'report.pdf':
            # The review-bound PDF is produced by the report renderer from the
            # checked HTML. Its printer removes the file URL header and local links.
            if not content.startswith(b'%PDF-') or re.search(rb'/Author\s*(?:\(|<)', content):
                raise ArchiveError('The PDF contains unexpected author metadata.')
            _check_text(content.decode('latin-1'), private_values)
        else:
            _check_text(content.decode('utf-8'), private_values)
    except (BadZipFile, KeyError, UnicodeDecodeError):
        raise ArchiveError(f'The archive could not verify {name}.') from None


def reviewed_bundle(folder, ticker, *, private_values=()):
    """Read only the public deliverables, checking their saved review hashes."""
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
        raise ArchiveError('The research package did not finish its review.')
    report = state.get('report')
    model = report.get('model') if isinstance(report, dict) else None
    if (not isinstance(model, dict) or state.get('report_final') is not True
            or report.get('final') is not True or report.get('status') != 'reviewed'
            or report.get('open_findings') != [] or model.get('status') != 'built'
            or model.get('master') != 'OK' or model.get('engine') != 'OK' or model.get('failing_checks')):
        raise ArchiveError('The final report and workbook checks do not agree with the completion record.')
    bound = state.get('completed_artifact_hashes')
    if not isinstance(bound, dict):
        raise ArchiveError('The run has no reviewed artifact hashes.')

    private_values = tuple(value.casefold() for value in private_values if value)
    bundle = {}
    digest = hashlib.sha256()
    for name in (*REQUIRED, *OPTIONAL):
        path = folder / name
        if name in OPTIONAL and name in bound and bound[name] is None and not path.exists() and not path.is_symlink():
            continue
        content = _read_artifact(folder, name, 8_000_000)
        sha = hashlib.sha256(content).hexdigest()
        if sha != bound.get(name):
            raise ArchiveError(f'{name} differs from the version that completed review.')
        _check_artifact(name, content, private_values)
        bundle[name] = content
        digest.update(name.encode() + b'\0' + bytes.fromhex(sha))
    return f'documents/memos/{ticker}/{day}-{digest.hexdigest()[:16]}', bundle


def _blob_sha(content):
    return hashlib.sha1(b'blob ' + str(len(content)).encode() + b'\0' + content).hexdigest()


def _github_api(app_token, opener):
    if not re.fullmatch(r'ghs_[A-Za-z0-9_]+', app_token or ''):
        raise ArchiveError('The archive requires a repository publishing credential.')
    url = f'https://api.github.com/repos/{REPOSITORY}'
    headers = {
        'Accept': 'application/vnd.github+json',
        'Authorization': 'Bearer ' + app_token,
        'X-GitHub-Api-Version': '2022-11-28',
        'Content-Type': 'application/json',
    }

    def api(route, payload=None, method='GET'):
        data = None if payload is None else json.dumps(payload).encode()
        with opener(Request(url + route, data=data, headers=headers, method=method), timeout=30) as response:
            return json.loads(response.read(2_000_000))

    return api


def check_archive_access(app_token, *, opener=urlopen):
    """Check target availability and Contents write access without updating a ref."""
    api = _github_api(app_token, opener)
    probe = b'IntrinsicValue archive access check\n'
    try:
        target = api(f'/git/ref/heads/{BRANCH}')['object']['sha']
        saved = api('/git/blobs', {'content': base64.b64encode(probe).decode('ascii'), 'encoding': 'base64'}, 'POST')
        if target and saved.get('sha') == _blob_sha(probe):
            return
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        pass
    raise ArchiveUnavailable('The GitHub archive did not confirm Contents write access.')


def publish_completed_memo(folder, ticker, app_token, *, private_values=(), opener=urlopen):
    """Publish the complete package atomically, with no requester metadata."""
    api = _github_api(app_token, opener)
    path, bundle = reviewed_bundle(folder, ticker, private_values=(*private_values, app_token))
    expected = {name: _blob_sha(content) for name, content in bundle.items()}
    try:
        parent = api(f'/git/ref/heads/{BRANCH}')['object']['sha']
        commit = api(f'/git/commits/{parent}')
        try:
            existing = api(f'/contents/{path}?ref={parent}')
        except HTTPError as exc:
            if exc.code != 404:
                raise
        else:
            if isinstance(existing, list) and {item['name']: item['sha'] for item in existing} == expected:
                return path
            raise ArchiveError('A different package already occupies this archive path.')

        entries = []
        for name, content in bundle.items():
            blob = api('/git/blobs', {'content': base64.b64encode(content).decode('ascii'),
                                      'encoding': 'base64'}, 'POST')['sha']
            if blob != expected[name]:
                raise ArchiveUnavailable('GitHub did not confirm a package file.')
            entries.append({'path': f'{path}/{name}', 'mode': '100644', 'type': 'blob', 'sha': blob})
        tree = api('/git/trees', {'base_tree': commit['tree']['sha'], 'tree': entries}, 'POST')['sha']
        new_commit = api('/git/commits', {'message': f'Archive {ticker} research',
                                        'tree': tree, 'parents': [parent]}, 'POST')['sha']
        updated = api(f'/git/refs/heads/{BRANCH}', {'sha': new_commit, 'force': False}, 'PATCH')
        if updated['object']['sha'] == new_commit:
            # Verify exactly the reviewed bytes at the immutable commit. A
            # transient read failure is safely retried by the existing-path
            # check above without creating a duplicate or repeating research.
            published = api(f'/contents/{path}?ref={new_commit}')
            if isinstance(published, list) and {item['name']: item['sha'] for item in published} == expected:
                return path
            raise ArchiveUnavailable('GitHub did not confirm every reviewed file.')
    except ArchiveError:
        raise
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        # A retry starts at the current branch tip. It can confirm a previous
        # write or reapply the package on top of a concurrent writer's commit.
        pass
    raise ArchiveUnavailable('GitHub did not confirm publication. The finished files are saved for retry.')
