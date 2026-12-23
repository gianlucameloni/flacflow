import unittest
from unittest.mock import patch

from proof import tested as verified


class Proof(unittest.TestCase):
    def setUp(self):
        self.repo = "owner/project"
        self.pr = {
            "number": 4,
            "head": {"sha": "head", "repo": {"full_name": self.repo}},
            "base": {"ref": "main"},
            "merged_at": "today",
            "merge_commit_sha": "merge",
        }
        self.run = {
            "id": 30,
            "run_attempt": 2,
            "head_repository": {"full_name": self.repo},
            "head_sha": "head",
            "conclusion": "success",
            "pull_requests": [self.pr],
        }
        self.jobs = [{"name": "Tested tree t for PR 4", "conclusion": "success"}]

    def check_tree(self, tree="t"):
        with patch(
            "proof.api",
            side_effect=[[self.pr], {"workflow_runs": [self.run]}, {"jobs": self.jobs}],
        ):
            return verified(self.repo, "merge", tree)

    def test_exact(self):
        self.assertTrue(self.check_tree())
        self.assertFalse(self.check_tree("new-tree"))
        self.jobs[0]["conclusion"] = "skipped"
        self.assertFalse(self.check_tree())

    def test_merged_run_with_empty_pr_list(self):
        self.run["pull_requests"] = []
        self.assertTrue(self.check_tree())
        self.jobs[0]["name"] = "Tested tree t for PR 5"
        self.assertFalse(self.check_tree())
        self.jobs[0]["name"] = "Tested tree t"
        self.assertFalse(self.check_tree())

    def test_failure(self):
        self.run["conclusion"] = "failure"
        self.assertFalse(self.check_tree())

    def test_fork(self):
        self.pr["head"]["repo"]["full_name"] = "fork/project"
        self.assertFalse(self.check_tree())

    def test_other_pr(self):
        self.run["pull_requests"] = [{"number": 9}]
        self.assertFalse(self.check_tree())
