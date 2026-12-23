import io
import unittest
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from retention import ENDPOINT, report, versions

NOW = datetime(2026, 12, 23, tzinfo=UTC)


def image(days, *tags):
    return {
        "created_at": (NOW - timedelta(days=days)).isoformat(),
        "metadata": {"container": {"tags": list(tags)}},
    }


def inventory():
    return [image(i, f"edge-{i:012x}") for i in range(30)]


class Retention(unittest.TestCase):
    def output(self, rows):
        with redirect_stdout(io.StringIO()) as out:
            report(rows, NOW)
        return out.getvalue()

    def test_newest_thirty_including_ties(self):
        rows = [
            image(31, "edge-aaaaaaaaaaaa"),
            image(29, "edge-bbbbbbbbbbbb"),
            *inventory(),
        ]
        result = self.output(rows)
        self.assertIn("edge-aaaaaaaaaaaa", result)
        self.assertEqual(result.count("edge-"), 1)
        self.assertNotIn("edge-", self.output(inventory()[1:]))

    def test_recent_builds_even_with_more_than_thirty(self):
        rows = [image(1, f"edge-{i:012x}") for i in range(50)]
        rows += [image(14, "edge-aaaaaaaaaaaa"), image(15, "edge-bbbbbbbbbbbb")]
        self.assertNotIn("edge-aaaaaaaaaaaa", self.output(rows))
        self.assertIn("edge-bbbbbbbbbbbb", self.output(rows))

    def test_aliases_and_architecture_manifests(self):
        rows = inventory() + [
            image(80),
            image(81, "edge-abcdef123456-amd64"),
            image(82, "0.213.0"),
        ]
        for i, alias in enumerate(["latest", "0", "0.22", "0.22.1", "edge", "other"]):
            rows.append(image(60, f"edge-{100 + i:012x}", alias))
        self.assertNotIn("edge-", self.output(rows))

    def test_duplicate_page_is_not_a_valid_inventory(self):
        with self.assertRaises(ValueError):
            self.output(inventory() * 2)

    @patch("retention.subprocess.check_output", return_value="[[1, 2], [3]]")
    def test_read_only_pagination(self, run):
        self.assertEqual(versions(), [1, 2, 3])
        run.assert_called_once_with(
            ["gh", "api", "--method", "GET", "--paginate", "--slurp", ENDPOINT],
            text=True,
        )
