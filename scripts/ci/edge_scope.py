"""Compare with the last published Edge, including pushes superseded while building."""

import os
from http.client import HTTPException

from channel import SHA, Registry, verify_platforms
from classify import app_input, changed_paths


def baseline(repo):
    registry = Registry(repo)
    _, index = registry.read("manifests/edge")
    image = verify_platforms(index)[0]
    _, manifest = registry.read("manifests/" + image["digest"])
    _, config = registry.read("blobs/" + manifest["config"]["digest"])
    env = dict(s.split("=", 1) for s in config["config"]["Env"] if "=" in s)
    sha = env["FLACFLOW_COMMIT"]
    if not SHA.fullmatch(sha):
        raise ValueError("Invalid Edge revision")
    registry.verify("edge", sha)
    return sha


def required(repo, head):
    try:
        base = baseline(repo)
    except (HTTPException, KeyError, TypeError, ValueError, OSError):
        print("No verified Edge baseline. Building the current revision.")
        return True
    paths = changed_paths(base, head)
    return not paths or any(map(app_input, paths))


if __name__ == "__main__":
    build = os.environ["GITHUB_EVENT_NAME"] != "push" or required(
        os.environ["GITHUB_REPOSITORY"].lower(), os.environ["GITHUB_SHA"]
    )
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print(f"app={str(build).lower()}", file=out)
    if not build:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
            print(
                "No container inputs changed since the verified Edge image.",
                file=summary,
            )
