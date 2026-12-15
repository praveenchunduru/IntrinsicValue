from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from tools import release_readiness as review


def connection(nodes):
    return {'nodes': nodes, 'pageInfo': {'hasNextPage': False}}


class ReleaseTests(TestCase):
    def setUp(self):
        head = 'a' * 40
        self.approval = dict(state='APPROVED', author={'login': 'reviewer'}, authorAssociation='COLLABORATOR',
                             commit={'oid': head})
        self.pr = dict(headRefOid=head, baseRefOid='b' * 40, author={'login': 'author'}, isDraft=False,
                       state='OPEN', baseRefName='main', mergeable='MERGEABLE',
                       latestReviews=connection([self.approval]), reviewThreads=connection([]))
        self.run = dict(id=1, run_attempt=2, event='pull_request', head_sha=head, path=review.WORKFLOW,
                        status='completed', conclusion='success')
        self.jobs = [dict(name=name, run_id=1, run_attempt=2, status='completed', conclusion='success')
                     for name in sorted(review.JOBS)]

    def test_green_requires_review_and_all_jobs(self):
        self.assertEqual(review.check(self.pr, self.run, self.jobs)['status'], 'REVIEWED')
        for job in self.jobs:
            self.assertEqual(review.check(self.pr, self.run, [j for j in self.jobs if j != job])['status'], 'HOLD')
        for override in (dict(run_attempt=1), dict(run_id=9), dict(conclusion='skipped'), dict(status='queued')):
            self.assertEqual(review.check(self.pr, self.run, [dict(self.jobs[0], **override)] + self.jobs[1:])['status'], 'HOLD')
        self.assertEqual(review.check(self.pr, dict(self.run, head_sha='b' * 40), self.jobs)['status'], 'HOLD')

    def test_stale_approval_outsider_self_approval_draft_and_open_thread(self):
        for change in (dict(commit={'oid': 'c' * 40}), dict(author={'login': 'author'}),
                       dict(authorAssociation='NONE'), dict(state='CHANGES_REQUESTED')):
            pr = dict(self.pr, latestReviews=connection([dict(self.approval, **change)]))
            self.assertEqual(review.check(pr, self.run, self.jobs)['status'], 'HOLD')
        for pr in (dict(self.pr, isDraft=True), dict(self.pr, reviewThreads=connection([{'isResolved': False}]))):
            self.assertEqual(review.check(pr, self.run, self.jobs)['status'], 'HOLD')

    def test_api_read_takes_latest_attempt_and_rechecks_review_state(self):
        updated = deepcopy(self.pr)
        updated['headRefOid'] = 'c' * 40
        with patch.object(review, '_pr', side_effect=[self.pr, updated]), patch.object(review, '_get', side_effect=[
                dict(total_count=1, workflow_runs=[self.run]), dict(total_count=len(self.jobs), jobs=self.jobs),
                {'behind_by': 0}]):
            self.assertEqual(review.inspect(26)['status'], 'HOLD')
