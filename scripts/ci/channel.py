"""Version and publication checks for FlacFlow's public multi-platform images."""

import argparse
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request

PLATFORMS = {"amd64", "arm64"}
STABLE = re.compile(r"v(\d+\.\d+\.\d+)")
SHA = re.compile("[0-9a-f]{40}")


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def development_version(sha):
    base = next(
        tag
        for tag in git("tag", "--merged", sha, "--sort=-version:refname").splitlines()
        if STABLE.fullmatch(tag)
    )
    distance = git("rev-list", "--count", "--first-parent", f"{base}..{sha}")
    return f"{base[1:]}-dev.{distance}+{sha[:12]}"


def verify_platforms(index):
    images = [
        item
        for item in index["manifests"]
        if item.get("platform", {}).get("os") == "linux"
    ]
    if (
        len(images) != 2
        or {item["platform"]["architecture"] for item in images} != PLATFORMS
    ):
        raise ValueError("Expected one Linux image each for amd64 and arm64")
    return images


class Registry:
    def __init__(self, repo):
        self.url = f"https://ghcr.io/v2/{repo}/"
        with urllib.request.urlopen(
            f"https://ghcr.io/token?service=ghcr.io&scope=repository:{repo}:pull",
            timeout=20,
        ) as r:
            self.token = json.load(r)["token"]

    def read(self, path):
        req = urllib.request.Request(
            self.url + path,
            headers={
                "Authorization": "Bearer " + self.token,
                "Accept": "application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, "
                "application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.docker.distribution.manifest.v2+json",
            },
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.headers.get("Docker-Content-Digest"), json.load(r)

    def verify(self, tag, sha, version=None):
        digest, index = self.read("manifests/" + tag)
        if not digest:
            raise ValueError("Missing manifest digest")
        for image in verify_platforms(index):
            _, manifest = self.read("manifests/" + image["digest"])
            _, config = self.read("blobs/" + manifest["config"]["digest"])
            env = dict(s.split("=", 1) for s in config["config"]["Env"] if "=" in s)
            if (
                env.get("FLACFLOW_COMMIT") != sha
                or config["architecture"] != image["platform"]["architecture"]
            ):
                raise ValueError(
                    f"{tag} does not match the candidate revision or architecture"
                )
            if version and env.get("FLACFLOW_VERSION") != version:
                raise ValueError(f"Unexpected version in {tag}")
        print(f"{tag} verified for {sha}: {digest}")
        return digest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["version", "candidate", "publish"])
    parser.add_argument("--version")
    args = parser.parse_args()
    sha = os.environ["GITHUB_SHA"]
    if not SHA.fullmatch(sha) or git("rev-parse", "HEAD") != sha:
        raise SystemExit("Unexpected checkout")
    if args.command == "version":
        print(development_version(sha))
        return
    repo = os.environ["GITHUB_REPOSITORY"].lower()
    edge_tag = "edge-" + sha[:12]
    registry = Registry(repo)
    if args.command == "candidate":
        if git("ls-remote", "origin", "refs/heads/main").split()[0] != sha:
            raise SystemExit(
                "main changed. Start a new release for the tested Edge revision."
            )
        if registry.verify(edge_tag, sha) != registry.verify("edge", sha):
            raise SystemExit("Edge no longer points at the selected build")
        return
    version = args.version
    stable = STABLE.fullmatch("v" + version)
    tag = version if stable else edge_tag
    if not stable and version != development_version(sha):
        raise SystemExit("Unexpected Edge version")
    if stable:
        if git("rev-parse", f"v{version}^{{commit}}") != sha:
            raise SystemExit("Release tag mismatch")
        if (
            next(
                t
                for t in git("tag", "--sort=-version:refname").splitlines()
                if STABLE.fullmatch(t)
            )
            != "v" + version
        ):
            raise SystemExit("A newer Stable exists")
        aliases = ["latest", version.rsplit(".", 1)[0], version.split(".")[0]]
    else:
        aliases = ["edge"]
    image = "ghcr.io/" + repo
    try:
        digest = registry.verify(tag, sha, version)
    except urllib.error.HTTPError as error:
        if error.code != 404 or not error.url.endswith("/manifests/" + tag):
            raise
        subprocess.run(
            [
                "docker",
                "buildx",
                "imagetools",
                "create",
                "-t",
                f"{image}:{tag}",
                *[f"{image}@{os.environ[a]}" for a in ("AMD64", "ARM64")],
            ],
            check=True,
        )
        digest = registry.verify(tag, sha, version)
    if not stable and git("ls-remote", "origin", "refs/heads/main").split()[0] != sha:
        print("A newer commit is on main. Keeping only the revision tag.")
        return
    subprocess.run(
        [
            "docker",
            "buildx",
            "imagetools",
            "create",
            *(arg for alias in aliases for arg in ("-t", f"{image}:{alias}")),
            f"{image}@{digest}",
        ],
        check=True,
    )
    for alias in aliases:
        for attempt in range(5):
            try:
                if registry.read("manifests/" + alias)[0] == digest:
                    break
            except urllib.error.HTTPError as error:
                if error.code != 404:
                    raise
            time.sleep(2**attempt)
        else:
            raise SystemExit(f"Registry did not confirm {alias}")
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        print(
            f"Verified `{image}:{tag}` and {', '.join(aliases)} for amd64 and arm64. Digest `{digest}`.",
            file=summary,
        )


if __name__ == "__main__":
    main()
