import os
import unittest
from io import BytesIO
from unittest.mock import patch

from toolchain import FALLBACK, images, tags


class ToolchainTests(unittest.TestCase):
    def test_tags(self):
        refs = tags("Owner/Repo")
        self.assertRegex(
            refs["backend"], r"^ghcr.io/owner/repo-ci:backend-[0-9a-f]{64}$"
        )
        self.assertRegex(refs["e2e"], r"^ghcr.io/owner/repo-ci:e2e-[0-9a-f]{64}$")
        self.assertRegex(refs["playwright"], r"^\d+\.\d+\.\d+$")

    @patch("toolchain.urlopen")
    def test_no_network_for_forks(self, request):
        self.assertEqual(set(images("owner/repo", True).values()), {FALLBACK})
        request.assert_not_called()

    @patch("toolchain.urlopen", side_effect=TimeoutError)
    def test_no_registry(self, request):
        self.assertEqual(set(images("owner/repo", False).values()), {FALLBACK})

    @patch.dict(os.environ, {"GITHUB_ACTOR": "owner", "GH_TOKEN": "limited"})
    @patch("toolchain.urlopen")
    def test_independent_images(self, request):
        digest = "sha256:" + "f" * 64
        response = BytesIO()
        response.headers = {"Docker-Content-Digest": digest}
        invalid = BytesIO()
        invalid.headers = {"Docker-Content-Digest": "unknown"}
        request.side_effect = [BytesIO(b'{"token": "bearer"}'), response, invalid]
        result = images("owner/repo", False)
        self.assertTrue(
            request.call_args_list[0]
            .args[0]
            .get_header("Authorization")
            .startswith("Basic ")
        )
        self.assertEqual(
            request.call_args_list[1].args[0].get_header("Authorization"),
            "Bearer bearer",
        )
        self.assertEqual(result["backend_image"], f"ghcr.io/owner/repo-ci@{digest}")
        self.assertEqual(result["e2e_image"], FALLBACK)
