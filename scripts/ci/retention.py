"""Report old Edge tags for review. Never propose package versions for deletion."""

import json
import re
import subprocess
from datetime import UTC, datetime, timedelta

EDGE = re.compile(r"edge-[0-9a-f]{12}")
ENDPOINT = "/users/gianlucameloni/packages/container/flacflow/versions?per_page=100"


def versions():
    data = subprocess.check_output(
        ["gh", "api", "--method", "GET", "--paginate", "--slurp", ENDPOINT], text=True
    )
    return [version for page in json.loads(data) for version in page]


def report(records, now):
    seen = set()
    edges = []
    for record in records:
        # A moving tag or duplicate page during publication can skew the cutoff.
        tags = record["metadata"]["container"]["tags"]
        if seen.intersection(tags):
            raise ValueError(
                "Duplicate tag in GHCR inventory. Retry after publication."
            )
        seen.update(tags)
        if any(EDGE.fullmatch(tag) for tag in tags):
            created = datetime.fromisoformat(record["created_at"])
            edges.append((created, tags))

    edges.sort(key=lambda item: item[0], reverse=True)
    cutoff = now - timedelta(days=14)
    if len(edges) >= 30:
        cutoff = min(cutoff, edges[29][0])

    # Exclude every shared tag set, even ones with unknown aliases. Never list
    # untagged manifests, which can be architectures of a retained index.
    review = [
        (created, tags[0])
        for created, tags in edges[30:]
        if created < cutoff and len(tags) == 1
    ]
    print("## GHCR Edge tags")
    print(
        f"Reviewed {len(records)} versions. {len(review)} Edge tags merit review. No changes made."
    )
    print(
        "Protected the newest 30 Edge builds, the last 14 days, shared tags and untagged manifests."
    )
    if review:
        print("\n| Tag | Created (UTC) |\n| --- | --- |")
        for created, tag in review:
            print(f"| `{tag}` | {created.astimezone(UTC).isoformat()} |")


if __name__ == "__main__":
    report(versions(), datetime.now(UTC))
