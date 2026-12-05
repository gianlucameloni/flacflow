# FlacFlow

Self-hosted ETL tool for purchased FLAC albums: open a subfolder of the source volume as a
workspace, clean tags (rules + tag editor, all kept in a DB overlay; **source files are never
modified**), then export FLAC + MP3 via path templates. See `docs/DESIGN.md` and `docs/PLAN.md`.
Status: **Phase 2** done (on top of Phase 1: scan/grouping, tag reading, overlay with undo/redo):
all-tracks view with a shared virtualized grid, template engine (`core/template.py`), rules engine
(`core/rules/`, 14 rule types), providers + Common pipeline (seeded on first start), provider
suggestion, pipeline preview/apply (one undoable changeset), Settings -> Provider editor.

## Development

Requirements: `uv`, `ffmpeg`, Node 22 (`mise install` reads `mise.toml`).

```sh
# sample library -> dev/source/Acquisti (idempotent; --force to regenerate)
uv run --project backend python scripts/make_samples.py

# backend (http://127.0.0.1:8000, state in ./dev/config)
cd backend
uv sync
uv run uvicorn flacflow.main:app --reload

# frontend (http://localhost:5173, proxies /api to the backend)
cd frontend
mise exec -- npm install
mise exec -- npm run dev

# tests / lint / type-check / production build
cd backend && uv run pytest && uv run ruff check
cd frontend && mise exec -- npm run build     # tsc -b && vite build
```

Environment (defaults point to `./dev/...` for local development): `FLACFLOW_SOURCE`,
`FLACFLOW_EXPORT_FLAC`, `FLACFLOW_EXPORT_MP3`, `FLACFLOW_CONFIG`, `MAX_ENCODERS`, `ROOT_PATH`,
`FLACFLOW_DISC_REGEX`, `FLACFLOW_STATIC` (built frontend; auto-detected at `frontend/dist`).
Interactive API docs: `/docs`.

## Container (podman)

```sh
podman build -f Containerfile -t flacflow:dev .
podman compose -f compose.dev.yaml up -d      # UI + API on http://localhost:8080
podman compose -f compose.dev.yaml down
```

`compose.yaml` is the Unraid/Portainer deployment (volumes `/source`, `/export/flac`,
`/export/mp3`, `/config`; `PUID`/`PGID`/`UMASK` default to 99/100/002). There is no built-in
authentication: run it behind a reverse proxy (e.g. Caddy `reverse_proxy unraid:8080`).
