import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from measure import measure
from shards import HISTORY, discover, distribute, select


class ShardTests(unittest.TestCase):
    def test_longest_first(self):
        weights = {"a": 70, "b": 60, "c": 20, "d": 10}
        expected = [["a", "d"], ["b", "c"]]
        self.assertEqual(distribute(list(weights), weights, 2), expected)
        self.assertEqual(distribute(reversed(weights), weights, 2), expected)

    def test_new_and_deleted_files(self):
        shards = distribute(["b", "a"], {"deleted": 100}, 3)
        self.assertEqual(shards, [["a"], ["b"], []])

    def test_exact_coverage(self):
        for suite, count in (("backend", 3), ("e2e", 4)):
            paths = discover(suite)
            weights = json.loads(HISTORY.read_text())[suite]
            for group in (
                "all",
                "future",
                "grid",
                "language",
                "library",
                "normalization",
                "player",
                "ui",
                "pytest",
            ):
                subset = select(paths, suite, {group})
                if group in {"all", "future"}:
                    self.assertEqual(subset, paths)
                shards = distribute(subset, weights, count)
                self.assertEqual(sorted(p for files in shards for p in files), subset)
                self.assertTrue(subset)

    def test_mixed_groups(self):
        paths = discover("backend")
        subset = select(paths, "backend", {"library", "language"})
        self.assertIn("tests/test_i18n_message_codes.py", subset)
        self.assertIn("tests/test_library_stats.py", subset)
        paths = discover("e2e")
        subset = select(paths, "e2e", {"library", "grid"})
        for name in ("library", "grid-layouts", "main-path"):
            self.assertIn(f"e2e/{name}.spec.ts", subset)
        self.assertLess(len(subset), len(paths))
        self.assertEqual(select(paths, "e2e", {"library", "unknown"}), paths)

    def test_parsers(self):
        with TemporaryDirectory() as tmp:
            report = Path(tmp) / "report"
            report.write_text(
                '<testsuite><testcase classname="tests.test_audio.Example" time="1.23"/></testsuite>'
            )
            self.assertEqual(
                measure("backend", [report]), {"tests/test_audio.py": 1230}
            )
            report.write_text(
                "✓ 1 › e2e/example.spec.ts:1:2 › one (1.2s)\n✓ 2 › e2e/example.spec.ts:3:4 › two (55ms)\n"
            )
            self.assertEqual(measure("e2e", [report]), {"e2e/example.spec.ts": 1255})
