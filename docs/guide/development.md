# Development

Local development, tests and the container build.

Requirements: `uv`, `ffmpeg`, `lame`, `flac`, Node 22 (`mise install` reads `mise.toml`), `podman` for
the container.

```sh
# sample library -> dev/source/Acquisti (idempotent; --force to regenerate it)
uv run --project backend python scripts/make_samples.py

# backend (http://127.0.0.1:8000, state in ./dev/config)
cd backend
uv sync
uv run uvicorn flacflow.main:app --reload

# frontend (http://localhost:5173, /api proxied to the backend)
cd frontend
mise exec -- npm install
mise exec -- npm run dev

# test / lint / type-check / production build
cd backend && uv run pytest && uv run ruff check
cd frontend && mise exec -- npm run build     # tsc -b && vite build
```

## End-to-end tests (Playwright)

`frontend/e2e/` holds a small Playwright suite that drives the real app in Chromium: the built frontend served by the
real backend, with real ffmpeg, flac and lame. It needs `uv`, `ffmpeg`, `lame`, `flac` and Node 22 on the `PATH`.

```sh
cd frontend
mise exec -- npm run e2e:install   # once: Chromium (+ system libraries)
mise exec -- npm run build         # the suite serves frontend/dist
mise exec -- npm run e2e
```

The global setup creates a temporary folder (`os.tmpdir()`), generates the sample library into it, builds a small
MP3 reference set for Compare and starts the backend on a free port with that folder as its source, export roots and
config; a local stub stands in for LRCLIB and the browser is not allowed to reach the internet (the cover search
is mocked at the API level). Everything is removed at the end (set `FLACFLOW_E2E_KEEP=1` to keep the folder), and
`dev/` is never touched. The tests run serially (one workspace, process-wide job slots). After a failure, the trace is
in `frontend/test-results/` (`npx playwright show-trace <trace.zip>`). CI runs the suite in the `e2e` job.

Environment variables (defaults point to `./dev/...`): `FLACFLOW_SOURCE`, `FLACFLOW_EXPORT_FLAC`,
`FLACFLOW_EXPORT_MP3`, `FLACFLOW_EXPORT_ROOTS`, `FLACFLOW_ARCHIVE_ROOTS`, `FLACFLOW_REFERENCE_ROOTS`, `FLACFLOW_STAGING`, `FLACFLOW_CONFIG`, `MAX_ENCODERS`, `ROOT_PATH`, `FLACFLOW_DISC_REGEX`,
`FLACFLOW_ALLOWED_HOSTS` (in `compose.dev.yaml`: `localhost,127.0.0.1`),
`FLACFLOW_STATIC` (the built frontend; detected automatically in `frontend/dist`).
Interactive API documentation: `/docs`.

## Container (podman)

```sh
podman build -f Containerfile -t flacflow:dev .
podman compose -f compose.dev.yaml up -d --build   # UI + API on http://localhost:8080
podman compose -f compose.dev.yaml down
```

`compose.dev.yaml` mounts `./dev/source`, `./dev/export/*` and `./dev/config` and runs as root (`PUID=0`).
The *Delete sources and remove* cleanup really does modify `dev/source`.

On shutdown uvicorn waits at most 5 s (`--timeout-graceful-shutdown 5`).

## Releases and building the image

The project follows GitHub Flow: `main` is always releasable and every
change arrives through a pull request (CI runs ruff + pytest, the frontend build and the
container build). On every merge to `main`, [semantic-release](https://semantic-release.gitbook.io/) reads the
commit messages ([Conventional Commits](https://www.conventionalcommits.org/)) and decides the version:

| Commit | Effect |
|---|---|
| `fix: …` | patch (0.4.1 → 0.4.2) |
| `feat: …` | minor (0.4.2 → 0.5.0) |
| `BREAKING CHANGE:` in the body or `feat!:` | major (→ 1.0.0) |
| `docs:`, `chore:`, `refactor:`, `test:`, `ci:` | no release |

semantic-release then creates the `vX.Y.Z` tag and the GitHub Release with generated notes, and publishes the image. Until 1.0
the project stays on the 0.x series (the base is `v0.1.0`).

To build the image locally (development or a private registry):

```sh
podman build -f Containerfile -t flacflow:dev --build-arg FLACFLOW_VERSION=0.0.0-dev .
# for another architecture (Mac ARM → Unraid x86): --platform linux/amd64
```

## Design documents

The working documents behind the code live in `docs/`: [DESIGN.md](../DESIGN.md) is the specification, [PLAN.md](../PLAN.md) lists the development phases, and [UX_REVIEW.md](../UX_REVIEW.md) and [UX_REVIEW_2.md](../UX_REVIEW_2.md) are the two UX reviews.

## See also

[Deploy](deploy.md).
