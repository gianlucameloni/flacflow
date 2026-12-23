"""Publish verified files for exactly one platform on an existing stable release."""

import hashlib
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

OUT = Path("standalone-artifacts")
ZIP = OUT / "flacflow-macos-arm64.zip"
DMG = OUT / "FlacFlow-macos-arm64.dmg"
PACKAGES = {
    "portable": [Path("flacflow.zip")],
    "macos": [ZIP, DMG],
    "windows": [OUT / "flacflow-windows-x64.zip", Path("flacflow.json")],
    "linux": [OUT / "flacflow-linux-x64.zip", Path("flacflow-x86_64.AppImage")],
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checksum(path):
    return path.with_name(path.name + ".sha256")


def files(platform):
    for path in PACKAGES[platform]:
        yield path
        if path.suffix != ".json":
            yield checksum(path)


def api(repo, endpoint):
    return json.loads(subprocess.check_output(["gh", "api", f"repos/{repo}/{endpoint}"]))


def tag(version):
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Expected X.Y.Z")
    return "v" + version


class Release:
    def __init__(self, repo, version, sha, platform):
        self.repo = repo
        self.version = version
        self.tag = tag(version)
        if not re.fullmatch("[0-9a-f]{40}", sha) or platform not in PACKAGES:
            raise ValueError("Invalid commit or platform")
        self.sha = sha
        self.platform = platform

    def assets(self):
        release = api(self.repo, "releases/tags/" + self.tag)
        if release["draft"] or release["prerelease"] or release["tag_name"] != self.tag:
            raise ValueError("Expected a published stable release")
        if api(self.repo, "commits/" + self.tag)["sha"] != self.sha:
            raise ValueError("Release tag does not match the requested commit")
        return {asset["name"]: asset["digest"] for asset in release["assets"]}

    def checkout(self):
        self.assets()
        ref = f"refs/tags/{self.tag}^{{commit}}"
        if subprocess.check_output(["git", "rev-parse", ref], text=True).strip() != self.sha:
            raise ValueError("Checkout tag does not match the requested commit")
        subprocess.run(["git", "merge-base", "--is-ancestor", self.sha, "origin/main"], check=True)
        subprocess.run(["git", "checkout", "--detach", self.sha], check=True)

    def prepare(self):
        # Reuse the published ZIP on a retry so dependent files describe the same bytes.
        assets = self.assets()
        for path in PACKAGES[self.platform]:
            if path.name in assets and path.suffix != ".json":
                path.parent.mkdir(parents=True, exist_ok=True)
                subprocess.run(["gh", "release", "download", self.tag, "--repo", self.repo,
                                "--pattern", path.name, "--dir", str(path.parent)], check=True)
                self.verify_existing(path, assets)
                self.seal(path)
                self.verify_existing(checksum(path), assets)
            elif checksum(path).name in assets:
                raise ValueError(f"Orphan checksum for {path.name}")

    def seal(self, path):
        if path.suffix == ".zip":
            with zipfile.ZipFile(path) as archive:
                if archive.read("FlacFlow/VERSION").decode().strip() != self.version:
                    raise ValueError(f"Wrong version in {path.name}")
        if path.suffix != ".json":
            checksum(path).write_bytes(f"{digest(path)}  {path.name}\n".encode())

    @staticmethod
    def verify_existing(path, assets):
        if path.name in assets and assets[path.name] != "sha256:" + digest(path):
            raise ValueError(f"Digest mismatch for {path.name}. Refusing to replace release files.")

    def publish(self, dry_run=False):
        for path in PACKAGES[self.platform]:
            self.seal(path)
        assets = self.assets()
        for path in files(self.platform):
            if not path.is_file():
                raise FileNotFoundError(path)
            self.verify_existing(path, assets)
        for path in files(self.platform):
            if path.name not in assets:
                print(f"Missing on {self.tag}: {path}", flush=True)
                if not dry_run:
                    subprocess.run(["gh", "release", "upload", self.tag, str(path),
                                    "--repo", self.repo], check=True)
        if not dry_run:
            assets = self.assets()
            for path in files(self.platform):
                if path.name not in assets:
                    raise ValueError(f"Release lacks {path.name}")
                self.verify_existing(path, assets)


if __name__ == "__main__":
    release = Release(os.environ["GITHUB_REPOSITORY"], os.environ["VERSION"],
                      os.environ["REVISION"], os.environ["PLATFORM"])
    if sys.argv[1:] == ["prepare"]:
        release.checkout()
        release.prepare()
    elif sys.argv[1:] == ["publish"]:
        release.publish()
    else:
        sys.exit("Expected prepare or publish")
