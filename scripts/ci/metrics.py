"""Report queue and execution times for one workflow attempt."""

import json
import re
import sys
from datetime import datetime


def seconds(start, end):
    if not start or not end:
        return None
    return max(
        0,
        int(
            (
                datetime.fromisoformat(end) - datetime.fromisoformat(start)
            ).total_seconds()
        ),
    )


def label(name):
    # Restrict Markdown to the table structure we generate.
    return re.sub(r"[^a-zA-Z0-9 .,/()+_-]", " ", name)[:100]


def duration(value):
    return "—" if value is None else f"{value}s"


def report(run, jobs):
    elapsed = seconds(run["run_started_at"], run["updated_at"])
    print(
        f"## [Run {int(run['id'])}]({run['html_url']}) · attempt {int(run['run_attempt'])} · {duration(elapsed)}"
    )
    print(
        "\nQueue starts when GitHub creates the job. Jobs without a runner show elapsed wait only. Parallel times overlap.\n"
    )
    print("| Job | Result | Queue | Execution | Longest step |")
    print("| --- | --- | ---: | ---: | --- |")
    for job in jobs:
        if job["conclusion"] == "skipped":
            continue
        start = job["started_at"] if job.get("runner_id") else None
        queue = seconds(
            job["created_at"], start or job["completed_at"] or run["updated_at"]
        )
        execution = seconds(start, job["completed_at"])
        steps = [
            (seconds(s["started_at"], s["completed_at"]) or 0, label(s["name"]))
            for s in job.get("steps", [])
            if s["conclusion"] != "skipped"
        ]
        cost, name = max(steps, default=(0, ""))
        slowest = f"{name} ({cost}s)" if name else "—"
        print(
            f"| {label(job['name'])} | {label(job['conclusion'] or 'unknown')} | {duration(queue)} | {duration(execution)} | {slowest} |"
        )


if __name__ == "__main__":
    with open(sys.argv[1]) as event:
        run = json.load(event)["workflow_run"]
    report(run, [job for page in json.load(sys.stdin) for job in page["jobs"]])
