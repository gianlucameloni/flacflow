import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from release_macos import REPO, Release, desktop_runs, files, queued, wait_for_github


def job(age, **extra):
    created = datetime.now(timezone.utc) - timedelta(seconds=age)
    return dict(id=102, status="queued", created_at=created.isoformat(), **extra)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.release = Release(REPO, "1.2.3", "a" * 40, "macos")
        self.run = dict(display_title=f"Desktop macos v1.2.3 @ {self.release.sha}", id=12, status="in_progress", html_url="example", run_attempt=1, conclusion=None)
        self.success = dict(self.run, status="completed", conclusion="success")
        self.api = self.enterContext(patch("release_macos.api"))
        self.command = self.enterContext(patch("release_macos.run"))
        self.enterContext(patch("release_macos.time.sleep"))

    def test_exact_mac_run(self):
        title = f"Desktop macos v1.2.3 @ {self.release.sha}"
        match = dict(self.run, display_title=title)
        self.api.return_value = {"workflow_runs": [
            dict(self.run, display_title=title.replace("macos", "linux")),
            dict(self.run, display_title=title.replace("1.2.3", "1.2.4")),
            dict(self.run, display_title=title + "0"), match]}
        self.assertEqual(desktop_runs(self.release), [match])

    def test_threshold_uses_unassigned_job_age(self):
        self.assertFalse(queued(job(299)))
        self.assertTrue(queued(job(300, runner_id=0)))
        self.assertFalse(queued(job(900, runner_id=20)))
        self.assertFalse(queued(job(900, runner_name="runner")))

    def test_cancel_only_confirmed_queue_then_wait_for_terminal_status(self):
        waiting = {"jobs": [job(305)]}
        cancelled = dict(self.run, status="completed", conclusion="cancelled")
        self.api.side_effect = [
            {"workflow_runs": [self.run]}, waiting, self.run, waiting,
            self.run, cancelled, {"workflow_runs": [cancelled]},
        ]
        self.assertTrue(wait_for_github(self.release))
        self.command.assert_called_once_with("gh", "run", "cancel", "12", "--repo", REPO)

    def test_runner_assigned_during_recheck(self):
        self.api.side_effect = [
            {"workflow_runs": [self.run]}, {"jobs": [job(305)]}, self.run,
            {"jobs": [job(310, runner_id=44)]}, {"workflow_runs": [self.success]},
        ]
        with patch.object(self.release, "assets", return_value={p.name: "digest" for p in files("macos")}):
            self.assertFalse(wait_for_github(self.release))
        self.command.assert_not_called()

    def test_non_capacity_failure_stops(self):
        self.api.side_effect = [
            {"workflow_runs": [dict(self.success, conclusion="failure")]},
            {"jobs": [dict(job(300), status="completed", runner_id=1)]},
        ]
        with self.assertRaises(RuntimeError):
            wait_for_github(self.release)
        self.command.assert_not_called()

    def test_runner_shortage(self):
        self.api.side_effect = [
            {"workflow_runs": [dict(self.success, conclusion="cancelled")]},
            {"jobs": [dict(job(500), status="completed", runner_id=0)]},
            [{"message": "The job was not acquired by Runner of type hosted even after multiple attempts"}],
        ]
        self.assertTrue(wait_for_github(self.release))
        self.command.assert_not_called()

    def test_no_matching_run_or_concurrent_runs(self):
        for runs in [[], [self.run, self.run]]:
            self.api.return_value = {"workflow_runs": runs}
            with self.assertRaises(RuntimeError):
                wait_for_github(self.release)
        self.command.assert_not_called()
