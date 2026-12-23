# CI scope and timings

Run `python3 scripts/ci/classify.py --base <base-sha> --head <head-sha>` with two full commit hashes. The classifier includes deleted paths and both sides of renames. A missing commit or empty diff runs every check. Unknown paths run the full Linux and Windows suite. Packaging, dependency and desktop workflow changes also request macOS. Use `--full` to include every platform regardless of the diff.

During observation the workflow records the proposed outputs with `--observe` and keeps its existing job conditions. Compare the summary with the tests that actually failed before enabling narrower checks. The `app` flag tracks inputs to the container image separately from the checks.

## Baseline on 23 December 2026

Six successful pull request runs took 296–331 seconds from workflow start to completion, with a median of 318 seconds. Their IDs were 51321046680, 51337997293, 51338215718, 51349479697, 51363648131 and 51366299900.

| Job | Samples | Median queue | Median execution | Execution range |
| --- | ---: | ---: | ---: | ---: |
| pytest shard | 18 | 2s | 186.5s | 132–224s |
| Playwright shard | 24 | 3s | 258s | 188–312s |
| Frontend | 6 | 2s | 34s | 28–39s |
| Container build | 6 | 3s | 86.5s | 79–94s |

The slowest Playwright shard finished last in [run 51366299900](https://github.com/gianlucameloni/flacflow/actions/runs/51366299900). Its runner started after three seconds and ran for 312 seconds. These samples cover routine PRs. They tell us little about waits for macOS or release jobs.

Open the **CI timings** workflow summary after a run ends. It reads the jobs API for that attempt. Queue time starts at job creation, so it excludes time waiting on upstream jobs. Execution includes setup and teardown. Compare equivalent jobs across runs and check the slowest step. A cancelled job that never acquired a runner has no execution time.

Run the unit tests with Python 3.11 or later from the repository root.

```sh
python3 -m unittest discover -s scripts/ci
```
