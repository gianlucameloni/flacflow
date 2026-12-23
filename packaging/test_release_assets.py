import unittest
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from release_assets import DMG, ZIP, Release, checksum, digest, files


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(TemporaryDirectory())))
        self.release = Release("owner/repo", "1.2.3", "a" * 40, "macos")
        ZIP.parent.mkdir()
        with ZipFile(ZIP, "w") as archive:
            archive.writestr("FlacFlow/VERSION", "1.2.3\n")
        DMG.write_bytes(b"checked image")
        self.run = self.enterContext(patch("release_assets.subprocess.run"))

    def test_strict_inputs(self):
        for version, sha in [("v1.2.3", "a"*40), ("1.2.3", "main"), ("1.2.3-rc", "a"*40)]:
            with self.assertRaises(ValueError):
                Release("owner/repo", version, sha, "macos")

    def test_moved_tag_and_prerelease(self):
        info = {"tag_name": "v1.2.3", "draft": False, "prerelease": False}
        with patch("release_assets.api", side_effect=[info, {"sha": "b"*40}]):
            with self.assertRaisesRegex(ValueError, "commit"):
                self.release.checkout()
        with patch("release_assets.api", return_value={**info, "prerelease": True}):
            with self.assertRaisesRegex(ValueError, "stable"):
                self.release.publish()
        self.run.assert_not_called()

    def test_repair_missing_assets_only(self):
        assets = {ZIP.name: "sha256:" + digest(ZIP)}

        def upload(args, check):
            self.assertEqual(args[:4], ["gh", "release", "upload", "v1.2.3"])
            path = Path(args[4])
            self.assertNotIn(path.name, assets)
            assets[path.name] = "sha256:" + digest(path)

        self.run.side_effect = upload
        with patch.object(self.release, "assets", return_value=assets):
            self.release.publish(dry_run=True)
            self.run.assert_not_called()
            self.release.publish()
            self.release.publish()
        self.assertEqual(self.run.call_count, 3)
        self.assertEqual(set(assets), {p.name for p in files("macos")})
        self.assertEqual(checksum(ZIP).read_bytes(), f"{digest(ZIP)}  {ZIP.name}\n".encode())

    def test_bad_checksum_or_version_stops_before_upload(self):
        with patch.object(self.release, "assets", return_value={checksum(DMG).name: "wrong"}):
            with self.assertRaisesRegex(ValueError, "Digest"):
                self.release.publish()
            with self.assertRaisesRegex(ValueError, "Orphan"):
                self.release.prepare()
        self.release.version = "1.2.4"
        with self.assertRaisesRegex(ValueError, "Wrong version"):
            self.release.publish()
        self.run.assert_not_called()

    def test_download_digest_checked_before_use(self):
        with patch.object(self.release, "assets", return_value={ZIP.name: None}):
            with self.assertRaisesRegex(ValueError, "Digest"):
                self.release.prepare()

    def test_missing_after_upload(self):
        with patch.object(self.release, "assets", return_value={}):
            with self.assertRaisesRegex(ValueError, "lacks"):
                self.release.publish()
