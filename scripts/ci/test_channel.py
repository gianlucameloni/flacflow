import os
import unittest
from unittest.mock import patch

import channel


class Channels(unittest.TestCase):
    def test_version(self):
        with patch.object(channel, "git", side_effect=["v2.0.0-beta\nv1.0.0", "7"]):
            self.assertEqual(
                channel.development_version("a" * 40), "1.0.0-dev.7+aaaaaaaaaaaa"
            )

    def test_platforms(self):
        def index(*arches):
            return {
                "manifests": [
                    {"platform": {"os": "linux", "architecture": arch}}
                    for arch in arches
                ]
            }

        self.assertEqual(len(channel.verify_platforms(index("amd64", "arm64"))), 2)
        for arches in [("amd64",), ("amd64", "amd64")]:
            with self.assertRaises(ValueError):
                channel.verify_platforms(index(*arches))

    @patch.dict(os.environ, GITHUB_SHA="a" * 40, GITHUB_REPOSITORY="owner/app")
    @patch.object(channel, "Registry")
    @patch.object(channel, "git")
    @patch.object(channel.subprocess, "run")
    def test_stale_edge(self, run, git, registry):
        git.side_effect = ["a" * 40, "v1.0.0", "7", "b" * 40]
        with patch(
            "sys.argv", ["channel", "publish", "--version", "1.0.0-dev.7+aaaaaaaaaaaa"]
        ):
            channel.main()
        run.assert_not_called()

    @patch.dict(os.environ, GITHUB_SHA="a" * 40, GITHUB_REPOSITORY="owner/app")
    @patch.object(channel, "Registry")
    @patch.object(channel, "git")
    def test_wrong_tag(self, git, registry):
        git.side_effect = ["a" * 40, "b" * 40]
        with (
            patch("sys.argv", ["channel", "publish", "--version", "1.0.0"]),
            self.assertRaisesRegex(SystemExit, "tag mismatch"),
        ):
            channel.main()
        registry.return_value.verify.assert_not_called()
