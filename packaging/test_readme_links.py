"""Check the documentation links in both kinds of ZIP."""

import re
import unittest
from pathlib import Path

from standalone.readme_links import render_readme

DOCS = Path(__file__).resolve().parents[1] / "docs"


class ReadmeLinks(unittest.TestCase):
    def test_links_follow_the_build(self):
        for name in ("portable.md", "standalone.md"):
            with self.subTest(name=name):
                readme = render_readme(DOCS / name, "abc123")
                links = re.findall(r"\]\(([^)]+)\)", readme)
                self.assertTrue(all(link.startswith("https://") for link in links))
                self.assertIn(
                    "https://github.com/gianlucameloni/flacflow/blob/abc123/docs/"
                    "guide/settings.md#before-upgrading-or-going-back-to-an-older-version",
                    links,
                )
                self.assertIn("https://github.com/gianlucameloni/flacflow/releases", links)


if __name__ == "__main__":
    unittest.main()
