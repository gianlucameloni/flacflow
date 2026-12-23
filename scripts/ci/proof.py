"""Decide whether an Edge push has already passed PR checks on this exact tree."""

import json
import os
import subprocess


def api(endpoint):
    return json.loads(
        subprocess.check_output(
            ["gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/{endpoint}"],
            text=True,
        )
    )


def tested(repo, sha, tree):
    prs = [
        p
        for p in api(f"commits/{sha}/pulls")
        if p["merged_at"]
        and p["merge_commit_sha"] == sha
        and p["base"]["ref"] == "main"
        and p["head"]["repo"]["full_name"] == repo
    ]
    if len(prs) != 1:
        return False
    pr = prs[0]
    head = pr["head"]["sha"]
    runs = api(
        f"actions/workflows/ci.yml/runs?event=pull_request&head_sha={head}&per_page=1"
    )["workflow_runs"]
    if not runs:
        return False
    run = runs[0]
    if (
        run["conclusion"] != "success"
        or run["head_sha"] != head
        or run["head_repository"]["full_name"] != repo
        or (
            run["pull_requests"]
            and not any(p["number"] == pr["number"] for p in run["pull_requests"])
        )
    ):
        return False
    jobs = api(
        f"actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs?per_page=100"
    )["jobs"]
    # The runs endpoint can lose its PR list after the head branch is deleted.
    expected = f"Tested tree {tree} for PR {pr['number']}"
    return any(j["name"] == expected and j["conclusion"] == "success" for j in jobs)


def main():
    reuse = False
    if os.environ["GITHUB_EVENT_NAME"] == "push":
        tree = subprocess.check_output(
            ["git", "rev-parse", "HEAD^{tree}"], text=True
        ).strip()
        try:
            reuse = tested(
                os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_SHA"], tree
            )
        except (
            KeyError,
            ValueError,
            TypeError,
            OSError,
            subprocess.SubprocessError,
        ) as error:
            print(
                f"Could not verify PR checks ({type(error).__name__}). Running full CI."
            )
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print(f"reuse={str(reuse).lower()}", file=out)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
        print(
            "PR checks passed for the exact merged tree."
            if reuse
            else "Running full checks before Edge.",
            file=out,
        )


if __name__ == "__main__":
    main()
