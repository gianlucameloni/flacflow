# Balancing test files

Each job discovers test files in the checkout, limits the list to the requested groups, then assigns the longest file left to the shard with the least work. Ties use the path and shard number. New files get the median weight. Deleted files disappear from the plan. Unrecognized groups run the entire suite.

`timings.json` holds summed test durations in milliseconds per file. The initial weights come from 377 Playwright tests in [run 51366299900](https://github.com/gianlucameloni/flacflow/actions/runs/51366299900) and a local macOS run of pytest with four workers at efa0ec8 (2,240 passed, one skipped). For that sample the three pytest shards each get about 228 seconds of test work, and the four Playwright shards get 177–178 seconds each. Those sums exclude setup and do not predict elapsed job time. pytest runs four tests concurrently and Linux performance may differ.

From the project root, inspect shard one and run the unit tests.

```sh
python3 scripts/ci/shards.py backend --index 1 --count 3
python3 scripts/ci/shards.py e2e --index 1 --count 4 --groups library,grid
python3 -m unittest discover -s scripts/ci
```

Pass the output to pytest from `backend` or to Playwright from `frontend`. Playwright expects regular expressions, so keep the backslashes intact. Check the command status and skip an empty shard before invoking either test runner. Without arguments both runners start the full suite.

## Refreshing weights

Use one successful full run per suite. Save all shards of the same run in separate files. The importer accepts pytest JUnit XML and Playwright's plain list reporter output with colors disabled. Use reports from a trusted checkout. It rejects missing files, so leave the existing weights in place until the reports cover new tests.

```sh
(cd backend && uv run pytest -n 4 --junitxml=/tmp/pytest-full.xml)
python3 scripts/ci/measure.py backend /tmp/pytest-full.xml
python3 scripts/ci/measure.py e2e /tmp/playwright-shard-*.log
git diff scripts/ci/timings.json
```
