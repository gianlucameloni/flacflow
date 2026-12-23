import unittest
from unittest.mock import patch

from classify import changed_paths, classify


class ClassifierTests(unittest.TestCase):
    def test_docs(self):
        plan = classify(["README.md", "docs/guide/example.md", "compose.yaml"])
        self.assertEqual(plan.pop("groups"), "none")
        self.assertFalse(any(plan.values()))

    def test_full_override(self):
        plan = classify(["README.md"], full=True)
        self.assertEqual(plan.pop("groups"), "all")
        self.assertFalse(plan.pop("app"))
        self.assertTrue(all(plan.values()))

    def test_critical_or_unknown(self):
        for path in [
            "docs/site/build.py",
            "future/package",
            "backend/flacflow/core/export.py",
            "frontend/src/api/index.ts",
            "scripts/ci/classify.py",
            ".github/workflows/metrics.yml",
        ]:
            with self.subTest(path=path):
                plan = classify([path, "frontend/src/components/TrackGrid.tsx"])
                self.assertEqual(plan["groups"], "all")
                self.assertTrue(plan["standalone"])
                self.assertFalse(plan["macos"])

    def test_desktop(self):
        for path in [
            "packaging/main.py",
            ".github/workflows/desktop.yml",
            "frontend/package-lock.json",
        ]:
            self.assertTrue(classify([path])["macos"])

    def test_app(self):
        for path in [
            "backend/flacflow/core/audio.py",
            "frontend/index.html",
            "container/entrypoint.sh",
            "Containerfile",
        ]:
            self.assertTrue(classify([path])["app"])
        self.assertFalse(
            classify(["frontend/e2e/a.spec.ts", "backend/tests/test_a.py"])["app"]
        )

    def test_scoped_union(self):
        plan = classify(
            [
                "frontend/src/components/TrackGrid.tsx",
                "frontend/src/pages/LibraryPage.tsx",
            ]
        )
        self.assertEqual(plan["groups"], "grid,library")
        self.assertTrue(plan["frontend"] and plan["e2e"])
        self.assertFalse(plan["container"] or plan["backend"])
        self.assertTrue(classify(["backend/flacflow/core/library_stats.py"])["backend"])
        self.assertTrue(classify(["frontend/src/i18n/it.ts"])["backend"])

    def test_tests_only(self):
        self.assertFalse(classify(["backend/tests/test_one.py"])["e2e"])
        self.assertFalse(classify(["frontend/tests/one.ts"])["backend"])
        self.assertTrue(classify(["frontend/e2e/one.spec.ts"])["e2e"])

    def test_diff(self):
        self.assertTrue(classify(changed_paths("", "HEAD"))["full"])
        self.assertTrue(classify([])["macos"])
        with patch(
            "classify.subprocess.check_output", return_value=b"old\nfile\0docs/new.md\0"
        ) as git:
            self.assertEqual(
                changed_paths("a" * 40, "b" * 40), ["old\nfile", "docs/new.md"]
            )
            self.assertIn("--no-renames", git.call_args.args[0])
