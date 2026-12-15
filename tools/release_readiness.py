"""Read-only PR release review for this repository. Requires an authenticated gh CLI.

Run from the trusted checkout with python -m tools.release_readiness PR_NUMBER.
No merge, branch mutation, publication, extraction of secrets or model traffic.
"""
import argparse
import json
import re
import subprocess

REPO = 'praveenchunduru/IntrinsicValue'
WORKFLOW = '.github/workflows/public-runner.yml'
JOBS = {'test (3.10)', 'test (3.12)', 'test (3.13)', 'test-python-3-9',
        'workbook-libreoffice', 'release-replay', 'underwriting', 'readiness'}
GRAPH = """query($n:Int!) {
 repository(owner:"praveenchunduru", name:"IntrinsicValue") {
  pullRequest(number:$n) {
   state isDraft mergeable baseRefName baseRefOid headRefOid author {login}
   latestReviews(first:100) {pageInfo {hasNextPage} nodes {
    author {login} authorAssociation state commit {oid}
   }}
   reviewThreads(first:100) {pageInfo {hasNextPage} nodes {isResolved}}
  }
 }
}"""


def check(pr, run, jobs):
    issues = []
    head = pr['headRefOid']
    if (not re.fullmatch('[0-9a-f]{40}', head) or pr['state'] != 'OPEN' or pr['baseRefName'] != 'main'
            or pr['isDraft'] is not False or pr['mergeable'] != 'MERGEABLE'):
        issues.append('Pull request is not ready for merge')
    threads, reviews = pr['reviewThreads'], pr['latestReviews']
    if threads['pageInfo']['hasNextPage'] or reviews['pageInfo']['hasNextPage']:
        issues.append('Incomplete review history')
    if any(item['isResolved'] is not True for item in threads['nodes']):
        issues.append('Unresolved discussion')
    if any(r['state'] == 'CHANGES_REQUESTED' for r in reviews['nodes']):
        issues.append('Outstanding change request')
    if not any(r['state'] == 'APPROVED' and r['author']['login'] != pr['author']['login']
               and r['authorAssociation'] in ('OWNER', 'MEMBER', 'COLLABORATOR')
               and (r.get('commit') or {}).get('oid') == head for r in reviews['nodes']):
        issues.append('Independent approval missing for this commit')
    if (run.get('head_sha') != head or run.get('event') != 'pull_request' or run.get('path') != WORKFLOW
            or run.get('status') != 'completed' or run.get('conclusion') != 'success'):
        issues.append('No successful PR workflow for this commit')
    names = {j['name'] for j in jobs}
    if not JOBS.issubset(names) or len(names) != len(jobs):
        issues.append('Missing or duplicated jobs')
    if any(j.get('run_id') != run['id'] or j.get('run_attempt') != run['run_attempt']
           or j.get('status') != 'completed' or j.get('conclusion') != 'success' for j in jobs):
        issues.append('Skipped, stale, failed or unfinished job')
    return {'head': head, 'status': 'HOLD' if issues else 'REVIEWED', 'issues': issues}


def _get(*args):
    result = subprocess.run(['gh', 'api', *args], timeout=45, capture_output=True, check=True)
    return json.loads(result.stdout)


def _pr(number):
    return _get('graphql', '-f', 'query=' + GRAPH, '-F', 'n=%d' % number)['data']['repository']['pullRequest']


def inspect(number):
    pr = _pr(number)
    head = pr['headRefOid']
    if not re.fullmatch('[0-9a-f]{40}', head):
        raise ValueError('missing commit')
    root = 'repos/' + REPO
    data = _get(root + '/actions/workflows/public-runner.yml/runs?event=pull_request&head_sha=' + head + '&per_page=100')
    if data['total_count'] != len(data['workflow_runs']):
        raise ValueError('incomplete actions history')
    run = max(data['workflow_runs'], key=lambda r: r['id'])
    rows = _get(root + '/actions/runs/%d/attempts/%d/jobs?per_page=100' % (run['id'], run['run_attempt']))
    if rows['total_count'] != len(rows['jobs']):
        raise ValueError('incomplete job history')
    status = check(pr, run, rows['jobs'])
    if _get(root + '/compare/' + pr['baseRefOid'] + '...' + head)['behind_by'] != 0 or _pr(number) != pr:
        return dict(status, status='HOLD', issues=status['issues'] + ['Base or review changed, refresh and rerun'])
    return status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('number', type=int)
    args = parser.parse_args()
    try:
        result = inspect(args.number)
    except (KeyError, OSError, TypeError, ValueError, subprocess.SubprocessError):
        result = {'status': 'HOLD', 'issues': ['Unable to establish complete review and CI evidence']}
    print(json.dumps(result, indent=2))
    return 0 if result['status'] == 'REVIEWED' else 2


if __name__ == '__main__':
    raise SystemExit(main())
