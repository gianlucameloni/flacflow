"""Refresh a suite's millisecond weights from trusted local reports."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

from shards import HISTORY, discover


def measure(suite, reports):
    costs = Counter()
    for report in reports:
        if suite == "backend":
            for case in ElementTree.parse(report).iter("testcase"):
                if case.find("failure") is not None or case.find("error") is not None:
                    raise ValueError("Use a successful pytest run")
                module = case.attrib["classname"].split(".")
                for i, part in enumerate(module):
                    if part.startswith("test_") or part.endswith("_test"):
                        path = "/".join(module[: i + 1]) + ".py"
                        costs[path] += round(float(case.attrib["time"]) * 1000)
                        break
        else:
            for line in report.read_text().splitlines():
                match = re.search(
                    r"✓.*?› (e2e/\S+\.spec\.ts):\d+:\d+ .* \(([\d.]+)(ms|s|m)\)\s*$",
                    line,
                )
                if match:
                    path, value, unit = match.groups()
                    costs[path] += round(
                        float(value) * {"ms": 1, "s": 1000, "m": 60000}[unit]
                    )
    return costs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=["backend", "e2e"])
    parser.add_argument("reports", type=Path, nargs="+")
    args = parser.parse_args()
    results = measure(args.suite, args.reports)
    missing = set(discover(args.suite)) - results.keys()
    if missing:
        parser.error(f"Missing timings for {sorted(missing)}")
    history = json.loads(HISTORY.read_text()) if HISTORY.exists() else {}
    history[args.suite] = {p: results[p] for p in discover(args.suite)}
    HISTORY.write_text(json.dumps(history, indent=2, sort_keys=True) + "\n")
