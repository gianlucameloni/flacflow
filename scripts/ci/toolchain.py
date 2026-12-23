"""Resolve CI images by content tag, falling back to the existing Debian setup."""

import argparse
import base64
import hashlib
import json
import os
import re
from http.client import HTTPException
from pathlib import Path
from urllib.request import Request, urlopen

FALLBACK = "mirror.gcr.io/library/python:3.12-trixie"
ROOT = Path(__file__).resolve().parents[2]


def tags(repository):
    image = f"ghcr.io/{repository.lower()}-ci"
    recipe = (ROOT / "scripts/ci/toolchain/Containerfile").read_bytes()
    packages = json.loads((ROOT / "frontend/package-lock.json").read_text())["packages"]
    versions = {
        packages["node_modules/" + package]["version"]
        for package in ("playwright", "playwright-core", "@playwright/test")
    }
    if len(versions) != 1 or not re.fullmatch(r"\d+\.\d+\.\d+", next(iter(versions))):
        raise ValueError("Incompatible Playwright versions")
    version = versions.pop()
    return {
        "backend": f"{image}:backend-{hashlib.sha256(recipe).hexdigest()}",
        "e2e": f"{image}:e2e-{hashlib.sha256(recipe + version.encode()).hexdigest()}",
        "playwright": version,
    }


def resolve(image, token):
    package, tag = image.removeprefix("ghcr.io/").split(":")
    request = Request(
        f"https://ghcr.io/v2/{package}/manifests/{tag}",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json",
        },
        method="HEAD",
    )
    with urlopen(request, timeout=3) as response:
        digest = response.headers.get("Docker-Content-Digest", "")
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
        raise ValueError("No compatible digest")
    return f"ghcr.io/{package}@{digest}"


def images(repository, skip):
    result = {"backend_image": FALLBACK, "e2e_image": FALLBACK}
    if skip:
        return result
    try:
        refs = tags(repository)
        package = repository.lower() + "-ci"
        request = Request(
            f"https://ghcr.io/token?service=ghcr.io&scope=repository:{package}:pull"
        )
        if os.getenv("GH_TOKEN"):
            auth = base64.b64encode(
                f"{os.environ['GITHUB_ACTOR']}:{os.environ['GH_TOKEN']}".encode()
            ).decode()
            request.add_header("Authorization", "Basic " + auth)
        with urlopen(request, timeout=3) as response:
            token = json.load(response)["token"]
    except (HTTPException, OSError, KeyError, ValueError):
        return result
    for target in ("backend", "e2e"):
        try:
            result[f"{target}_image"] = resolve(refs[target], token)
        except (HTTPException, OSError, ValueError):
            continue
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tags", action="store_true")
    args = parser.parse_args()
    repo = os.environ["GITHUB_REPOSITORY"]
    outputs = (
        tags(repo) if args.tags else images(repo, os.getenv("SKIP_TOOLCHAIN") == "true")
    )
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        for key, value in outputs.items():
            print(f"{key}={value}", file=out)
            print(f"{key}={value}")
