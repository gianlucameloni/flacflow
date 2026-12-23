# CI scope and timings

Run `python3 scripts/ci/classify.py --base <base-sha> --head <head-sha>` with two full commit hashes. The classifier includes deleted paths and both sides of renames. A missing commit or empty diff runs every check. Unknown paths run the full Linux and Windows suite. Packaging, dependency and desktop workflow changes also request macOS. Use `--full` to include every platform regardless of the diff.

The pull request summary lists the selected jobs and groups. Add the `full-ci` label to run everything again, including macOS. Changes to checkout, packaging and shared code default to broad coverage. A focused test run includes the smoke specs and the union of affected groups. See [shard balancing](balancing.md) for the selection rules.

**Docker Edge** compares the current tree with the last verified image. A documentation merge cannot hide an earlier application change whose build was interrupted. When the application is unchanged, the channel stays on the previous build. Dispatch Docker Edge on main to build the exact commit before requesting Stable.

Edge can reuse a successful same-repository PR run only when the merged commit points to that PR and its Git tree matches the successful final job. A fork, changed tree, missing proof or API error triggers full checks. Each image still builds from main and passes its own native smoke test. No files from the PR are promoted.

**Nightly CI** runs the full application checks after code changes. A failed nightly blocks Stable until a successful rerun on main. Dispatch it manually to check a fix. Neither nightly nor PR checks publish images or packages. Stable runs full checks even when the same tree passed on a PR.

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
