"""One manual, capped validation. Keep credentials and research out of workflow logs."""
from __future__ import annotations

import base64
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile

from investmentideas import acceptance, core, pipeline, preflight
from .release_readiness import JOBS, REPO, WORKFLOW


def verified_push(head, branch, runs, jobs):
    if not re.fullmatch('[a-f0-9]{40}', head) or branch != head:
        return False
    if len(runs['workflow_runs']) != runs['total_count'] or not runs['workflow_runs']:
        return False
    run = max(runs['workflow_runs'], key=lambda r: r['id'])
    entries = jobs['jobs']
    names = {j['name'] for j in entries}
    return (run['head_sha'] == head and run['head_branch'] == 'main' and run['event'] == 'push'
            and run['path'] == WORKFLOW and run['status'] == 'completed' and run['conclusion'] == 'success'
            and jobs['total_count'] == len(entries) == len(names) and JOBS.issubset(names)
            and all(j['run_id'] == run['id'] and j['run_attempt'] == run['run_attempt']
                    and j['status'] == 'completed' and j['conclusion'] == 'success' for j in entries))


def current_main():
    from .release_readiness import _get
    sha = os.environ['GITHUB_SHA']
    prefix = 'repos/' + REPO
    if not re.fullmatch('[a-f0-9]{40}', sha):
        raise ValueError('invalid commit')
    runs = _get(prefix + '/actions/workflows/public-runner.yml/runs?event=push&branch=main&head_sha=' + sha)
    run = max(runs['workflow_runs'], key=lambda r: r['id'])
    jobs = _get(prefix + '/actions/runs/%d/attempts/%d/jobs?per_page=100' % (run['id'], run['run_attempt']))
    branch = _get(prefix + '/git/ref/heads/main')['object']['sha']
    return verified_push(sha, branch, runs, jobs)


def allowance(data, now):
    """Require an unused dedicated key. Never infer available credit from an absent limit."""
    limit, remaining, used = (data[k] for k in ('limit', 'limit_remaining', 'usage'))
    if not all(type(v) in (float, int) and math.isfinite(v) for v in (limit, remaining, used)):
        raise ValueError('incomplete credit evidence')
    if (data['limit_reset'] is not None or used != 0 or data.get('byok_usage', 0) != 0
            or data['is_management_key'] is not False or not 0 < remaining <= limit <= 20):
        raise ValueError('not a fresh capped key')
    expiry = datetime.fromisoformat(data['expires_at'].replace('Z', '+00:00'))
    if not 0 < (expiry - now).total_seconds() <= 86400:
        raise ValueError('key expiry outside one day')
    return float(remaining)


def seal(folder, cert_der, destination):
    """Only a public certificate reaches the runner. Encrypt and authenticate the full checkpoint."""
    if not 300 <= len(cert_der) <= 8192:
        raise ValueError('certificate size')
    with tempfile.TemporaryDirectory() as work:
        path = Path(work)
        (path / 'public.der').write_bytes(cert_der)
        public, source = path / 'public.pem', path / 'archive.tar.gz'
        subprocess.run(['openssl', 'x509', '-inform', 'DER', '-in', str(path / 'public.der'), '-out', str(public)],
                       check=True, capture_output=True, timeout=20)
        with tarfile.open(source, 'w:gz', dereference=False) as tar:
            for entry in sorted(folder.rglob('*')):
                if entry.is_symlink() or not entry.resolve().is_relative_to(folder.resolve()):
                    raise ValueError('unsupported checkpoint path')
                if entry.is_file():
                    tar.add(entry, arcname=str(entry.relative_to(folder)), recursive=False)
        encrypted = path / 'bundle.cms'
        subprocess.run(['openssl', 'cms', '-encrypt', '-binary', '-aes-256-gcm', '-in', str(source),
                        '-outform', 'DER', '-out', str(encrypted), str(public)], check=True,
                       capture_output=True, timeout=120)
        destination.write_bytes(encrypted.read_bytes())


def dry_run(root, ticker, cert):
    """Test encryption before making any request and keep paid credentials out of this step."""
    if root.exists() or os.getenv('OPENROUTER_API_KEY'):
        raise ValueError('unclean preflight')
    root.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory() as work:
        seal(root, cert, Path(work) / 'probe.cms')
    subprocess.run([sys.executable, '-m', 'intrinsicvalue', ticker, '--memo', '--dry-run', '--budget', '20',
                    '--profile', 'balanced', '--plan-samples', '3', '--output', str(root)],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1800, check=True)
    return zero_spend_folder(root, ticker)


def zero_spend_folder(root, ticker):
    folder, = (root / ticker).glob('full-*')
    state = acceptance._read(folder / 'state.json')
    if (state['ticker'] != ticker or state['ledger'] != [] or state.get('complete')
            or state.get('evidence_collected') is not True or acceptance._read(folder / 'usage.json') != []
            or not (folder / 'reported-inputs.json').is_file()):
        raise ValueError('invalid preflight')
    return folder


def paid(root, ticker):
    folder = zero_spend_folder(root, ticker)
    preflight.check_contact()
    key = preflight.check_key_format(os.environ.pop('OPENROUTER_API_KEY', ''))
    budget = allowance(core.request_json(preflight.KEY_URL, key=key)['data'], datetime.now(timezone.utc))
    returned = pipeline.run(ticker, key, profile='balanced', directory=root, memo=True, report=True,
                            plan_samples=3, budget=budget, max_revisions=3, resume=folder.name)
    if Path(returned).resolve() != folder.resolve():
        raise ValueError('changed run')
    result = acceptance.evaluate(folder, budget)
    core.save(root / 'decision.json', result)
    return result['status'] == 'REVIEW_REQUIRED'


def main():
    if (os.environ.get('GITHUB_REPOSITORY') != REPO or os.environ.get('GITHUB_EVENT_NAME') != 'workflow_dispatch'
            or os.environ.get('GITHUB_REF') != 'refs/heads/main' or os.environ.get('GITHUB_RUN_ATTEMPT') != '1'
            or os.environ.get('GITHUB_ACTOR') != REPO.split('/')[0]):
        return 2
    root = Path(os.environ['RUNNER_TEMP']) / 'private-research'
    action, = sys.argv[1:]
    if action == 'ci':
        return 0 if current_main() else 2
    if action == 'seal':
        seal(root, base64.b64decode(os.environ['PUBLIC_CERTIFICATE'], validate=True), root.parent / 'checkpoint.cms')
        return 0
    ticker = preflight.check_ticker(os.environ['VALIDATION_TICKER'])
    if action == 'dry':
        dry_run(root, ticker, base64.b64decode(os.environ['PUBLIC_CERTIFICATE'], validate=True))
        return 0
    if action == 'paid' and os.environ.get('APPROVED_MODE') == 'one-capped-run':
        return 0 if paid(root, ticker) else 2
    return 2


if __name__ == '__main__':
    try:
        code = main()
    except Exception:
        # Workflow logs are public. Never include exception strings, provider responses, prompts or account details.
        code = 2
    sys.exit(code)
