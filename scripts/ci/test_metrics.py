import unittest
from contextlib import redirect_stdout
from io import StringIO

from metrics import report


class MetricsTests(unittest.TestCase):
    def test_queue_and_execution(self):
        start = "2026-12-23T00:00:00Z"
        runner = "2026-12-23T00:00:03Z"
        end = "2026-12-23T00:00:18Z"
        run = {
            "run_started_at": start,
            "updated_at": end,
            "id": 1,
            "html_url": "https://github.com/",
            "run_attempt": 2,
        }
        job = {
            "created_at": start,
            "started_at": runner,
            "completed_at": end,
            "runner_id": 1,
            "name": "build",
            "conclusion": "success",
        }
        jobs = [
            job,
            dict(job, name="mac|os", runner_id=None, conclusion="cancelled"),
            dict(job, conclusion="skipped"),
        ]
        with redirect_stdout(StringIO()) as out:
            report(run, jobs)
        self.assertIn("attempt 2 · 18s", out.getvalue())
        self.assertIn("success | 3s | 15s", out.getvalue())
        self.assertIn("mac os | cancelled | 18s | —", out.getvalue())
        self.assertNotIn("skipped", out.getvalue())
