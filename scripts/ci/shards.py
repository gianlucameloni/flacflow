"""List one disjoint shard of pytest files or Playwright path expressions."""

import argparse
import json
import re
from pathlib import Path
from statistics import median

HISTORY = Path(__file__).with_name("timings.json")
ROOT = HISTORY.parents[2]
# Shared user journeys exercise the workspace, keyboard and small-screen layout.
SMOKE = (
    "main-path",
    "ui-",
    "mobile-",
    "responsive-",
    "stabilization",
    "language",
    "command-menu",
)
E2E = {
    "library": (
        "library",
        "subsonic",
        "player-",
        "lastfm",
        "purchases-",
        "catalog-",
        "eq-",
        "activity",
        "versions",
    ),
    "player": (
        "player-",
        "library",
        "subsonic",
        "eq-",
        "lastfm",
        "settings-",
        "export-listen",
        "lyrics",
    ),
    "grid": (
        "grid-",
        "original-columns",
        "ux-",
        "edit",
        "workspace-",
        "album-",
        "intl-",
        "genres",
        "tag-",
        "review-",
        "steps",
        "dialog-",
        "bulk-",
        "action-",
        "export-",
        "player-selection",
    ),
    "normalization": (
        "normalization",
        "album-",
        "online-",
        "bulk-",
        "cleanup-",
        "intl-",
        "one-voice",
        "sanitize",
        "rule-",
        "starter-",
        "review-",
        "pipeline-",
        "save-tag-",
        "tag-",
        "workspace-",
    ),
}
BACKEND = {
    "library": ("test_library", "test_subsonic", "test_lastfm"),
    "language": ("test_i18n",),
}
# Mixed diffs can also include changes that only need the other suite.
KNOWN = set(E2E) | set(BACKEND) | {"unit", "pytest", "ui"}


def discover(suite):
    if suite == "backend":
        base = ROOT / "backend"
        patterns = ("tests/**/test_*.py", "tests/**/*_test.py")
    else:
        base = ROOT / "frontend"
        patterns = ("e2e/**/*.spec.ts",)
    paths = sorted(
        {
            p.relative_to(base).as_posix()
            for pattern in patterns
            for p in base.glob(pattern)
            if p.is_file()
        }
    )
    if not paths or any(not re.fullmatch(r"[a-zA-Z0-9_./-]+", path) for path in paths):
        raise ValueError(f"No {suite} tests found or unsupported test path")
    return paths


def select(paths, suite, groups):
    if not groups or groups - KNOWN:
        return paths
    if suite == "backend":
        if "pytest" in groups:
            return paths
        mapping, common = BACKEND, ()
    else:
        if groups & {"language", "ui"}:
            return paths
        mapping, common = E2E, SMOKE
    selected = set()
    for group in groups & mapping.keys():
        matches = {p for p in paths if Path(p).name.startswith(mapping[group])}
        if not matches:
            return paths
        selected.update(matches)
    return (
        [p for p in paths if p in selected or Path(p).name.startswith(common)]
        if selected
        else paths
    )


def distribute(paths, weights, count):
    """Place the longest remaining file on the lightest shard. Weights are milliseconds."""
    default = int(median(weights.values())) if weights else 1
    costs = {path: max(1, weights.get(path, default)) for path in paths}
    shards = [[] for _ in range(count)]
    loads = [0] * count
    for path in sorted(costs, key=lambda p: (-costs[p], p)):
        index = min(range(count), key=lambda i: (loads[i], len(shards[i]), i))
        shards[index].append(path)
        loads[index] += costs[path]
    return [sorted(files) for files in shards]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=["backend", "e2e"])
    parser.add_argument("--count", type=int, required=True)
    parser.add_argument("--index", type=int, required=True)
    parser.add_argument("--groups", default="all")
    args = parser.parse_args()
    if not 1 <= args.index <= args.count:
        parser.error("index must be between 1 and count")
    paths = select(discover(args.suite), args.suite, set(args.groups.split(",")))
    weights = json.loads(HISTORY.read_text())[args.suite]
    for path in distribute(paths, weights, args.count)[args.index - 1]:
        # Playwright arguments are regular expressions against absolute paths.
        print(re.escape(path) + "$" if args.suite == "e2e" else path)


if __name__ == "__main__":
    main()
