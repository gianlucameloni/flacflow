# Development and contributing

FlacFlow uses Python 3.12 with FastAPI, SQLModel, SQLite and Alembic in `backend/`, and React, TypeScript, Vite and Tailwind in `frontend/`. The [architecture reference](../DESIGN.md) describes how the pieces fit together.

## Run FlacFlow from source

Install `uv`, Node.js 22, `ffmpeg`, `flac` and `lame`, and make sure they are on your `PATH`. If you use `mise`, `mise install` installs the Node version from `mise.toml`. Run the following from the repository root to install the locked dependencies and generate sample music in `dev/source/Acquisti`.

```sh
uv sync --frozen --project backend
uv run --project backend python scripts/make_samples.py
npm --prefix frontend ci
```

The sample generator can be run again. It skips an existing sample library unless you pass `--force`.

Start the API in one terminal and the frontend in another, both from the repository root.

```sh
uv run --project backend uvicorn flacflow.main:app --reload
```

```sh
npm --prefix frontend run dev
```

Open `http://localhost:5173`. Vite proxies `/api` to `http://127.0.0.1:8000`, where the interactive API docs are available at `/docs`. Set `FLACFLOW_BACKEND` when starting Vite if your backend uses a different address.

The backend uses `dev/source`, `dev/export/flac`, `dev/export/mp3` and `dev/config` by default. `FLACFLOW_STATIC` can point it at a frontend build. It also picks up `frontend/dist` automatically when present. See [Deploy](deploy.md#environment-variables) for the other environment variables.

## Check your changes

```sh
uv run --project backend ruff check backend
uv run --project backend pytest backend/tests
npm --prefix frontend run build
```

Add `-n 4` to spread the backend tests over four processes. CI also splits the test files across three jobs, balanced by past duration. The frontend build checks the translation catalogs, runs TypeScript and builds the Vite assets.

### Run the browser tests

```sh
npm --prefix frontend run e2e:install
npm --prefix frontend run build
npm --prefix frontend run e2e
```

The Playwright suite runs in Chromium against the built frontend and a real backend, with `ffmpeg`, `flac` and `lame`. It creates a temporary sample library, a small MP3 reference set and a fresh database. A local stub serves lyrics and the browser can only reach the test app. Your `dev/` folder stays untouched. Set `FLACFLOW_E2E_KEEP=1` to keep the temporary files after the run. The tests run serially because the app has one workspace and shared job slots. CI splits the spec files across six jobs, each with its own backend. To run one part locally, add `-- --shard=1/6`.

After a failure, look in `frontend/test-results/`. To open a trace, run `npx playwright show-trace path/to/trace.zip` from `frontend/`, substituting the path to the saved trace.

### Build and preview the guides

```sh
uv run --script docs/site/build.py _site
```

This builds the static site in `_site` and checks its internal links and anchors.

## Working on FlacFlow

- Use the generated sample library for changes that write files. Edits to tags and covers go into the workspace overlay. Keep source writes in cleanup and validate filesystem paths against the configured roots.
- Reuse shared controls in `frontend/src/components/ui`, including `Dialog`, `Button`, `Field` and `Badge`. Test keyboard focus on new controls. Give icon-only buttons accessible names and use text to explain blocking states.
- Open a pull request against `main`. Describe what changes for the user and how you checked it. Include a regression test when changing behavior that existing tests do not cover. CI runs backend checks, the frontend build, browser tests and the container build for relevant changes. The macOS bundle builds on a pull request only when it touches `packaging/`, the dependency files or the CI workflows. Add the `full-ci` label to build it anyway.

### UI copy and translations

Add user-facing frontend strings to both catalogs in `frontend/src/i18n/`. Backend message codes go in `backend/flacflow/i18n/`. Use the existing plural forms and locale-aware formatting for counts, numbers and dates. Quote the English interface labels in the guides.

| Action | English | Italian |
|---|---|---|
| Undo or redo an edit | Undo / Redo | Annulla modifica / Ripeti |
| Leave a dialog | Cancel / Close | Annulla / Chiudi |
| Stop a running job | Stop | Interrompi |
| Remove a tag, a value or a cover | Remove | Rimuovi |
| Delete a file or setting | Delete | Elimina |
| Change export history | Clear history / Forget run | Svuota storico / Dimentica esecuzione |
| Close a workspace with pending edits | Discard changes | Scarta le modifiche |
| Restore original tags | Revert to original | Torna all'originale |
| Reset settings | Defaults | Valori predefiniti |
| Run the rules preview | Apply rules… | Applica regole… |

Use *Cancel* when a dialog asks the user to make a choice and *Close* when it shows information. Keep *Workspace* in both languages and name the codec after *Phone* or *Telefono*, as in *Phone (AAC)* and *Telefono (AAC)*. Use sentence case. An ellipsis indicates that a dialog or preview opens before the action runs.

## Run the development container

Install Podman and a Compose provider. From the repository root, build and start the development container, then open `http://localhost:8080`.

```sh
podman compose -f compose.dev.yaml up -d --build
podman compose -f compose.dev.yaml down
```

The container mounts the same local `dev/` folders and runs as root inside the container (`PUID=0`). Use it with sample music. *Delete sources and remove* deletes files from `dev/source`.

To build just the image, run `podman build -f Containerfile -t flacflow:dev --build-arg FLACFLOW_VERSION=0.0.0-dev .`. Add `--platform linux/amd64` if you are building for an x86 server from an ARM machine.

## Releases

### Test a merge on Edge

A push to `main` starts **Docker Edge** (`edge.yml`). If no image inputs have changed since the last verified build, the workflow leaves Edge in place. Otherwise it reuses successful pull request checks for the exact merged tree or runs the full application checks. It builds and verifies the Linux images for amd64 and arm64. Look for `edge-<first 12 commit characters>` and the digest in the run summary. A newer push can supersede an earlier run. The moving `edge` tag follows the verified tip of `main`.

A version like `0.221.0-dev.3+abcdef123456` identifies the last Stable version, the number of first-parent commits since that tag and the short commit ID. The image build passes `FLACFLOW_VERSION`, `FLACFLOW_COMMIT` and `FLACFLOW_BUILD_DATE` to the app. [Try Edge with a separate configuration](deploy.md#try-edge-and-return-to-stable) before promoting a change.

### Publish Stable

If Edge does not yet point to the current commit, dispatch **Docker Edge** on `main` and wait for verification. A failed nightly check must pass on a new **Nightly CI** run before publication.

Open **Publish stable release** (`release.yml`) in Actions on `main`. Use the full verified Edge commit in the optional `expected_sha` field. Keep `dry_run` checked for a preview. The workflow verifies the Edge tag and both architectures, runs checks and asks [semantic-release](https://semantic-release.gitbook.io/) to select a version from [Conventional Commits](https://www.conventionalcommits.org/) since the previous release.

| Commit | Release |
|---|---|
| `fix: …` | Patch |
| `feat: …` | Minor |
| `BREAKING CHANGE:` in the commit body | Major |
| `docs:`, `chore:`, `refactor:`, `test:`, `ci:` without `BREAKING CHANGE:` | No release by default |


When ready to publish, run the workflow again with the same commit and clear `dry_run`. If `main` has moved, verify the new Edge build and repeat the preview. If no commit calls for a release, publication stops.

For a new version, verify the `vX.Y.Z` tag and GitHub release, then check the versioned image and Stable aliases. With `desktop` checked (the default), **Desktop release** (`desktop.yml`) runs independently for the portable ZIP, Linux, Windows and macOS. Check each run and the uploaded checksums. If a package is missing, retry that platform on the same tag. The recovery commands are in `docs/desktop-release.md`.

### Review old Edge images

Run **GHCR Edge retention report** manually on `main` or run `python3 scripts/ci/retention.py` with Python 3.11+ and GitHub CLI access to read packages. The summary lists only single-tag Edge revisions outside both retention windows. It keeps the newest 30 builds, all builds from the last 14 days and any ties at the cutoff.

The report excludes shared tags, Stable versions, aliases and untagged manifests. A multi-architecture image can still depend on an untagged manifest. The report never deletes tags or packages.

## Build the Apple silicon app

On an Apple silicon Mac with the Command Line Tools, start with the standalone ZIP in `standalone-artifacts/flacflow-macos-arm64.zip`. Run from the repository root.

```sh
bash packaging/macos/build.sh 0.0.0
bash packaging/macos/check.sh 0.0.0
python3 packaging/macos/cask.py 0.0.0 > flacflow-desktop.rb
```

The version goes into both the app and its runtime before signing. Test a copy from the disk image with **Try demo**, then use disposable folders to verify persistent settings, exports, close protection, and reopening after an upgrade. Test Gatekeeper separately on a browser download.

The release job publishes the versioned contents as `FlacFlow-macos-arm64.dmg` with its checksum. After both uploads succeed, review the generated `homebrew-cask-<version>` workflow artifact and commit its `flacflow-desktop.rb` under `Casks/` when updating the stable tap. Verify the digest against the published DMG. Keep the previous pin if publication failed.
