# FlacFlow

Self-hosted ETL tool for purchased FLAC albums: open a subfolder of the source volume as a
workspace, clean tags (rules + tag editor, all kept in a DB overlay; **source files are never
modified**), then export FLAC + MP3 via path templates. See `docs/DESIGN.md` and `docs/PLAN.md`.
Status: **Phase 4** done (export + cleanup, below; on top of Phase 3 and Phase 2: all-tracks view, template engine, rules/providers/
pipelines, and Phase 1: scan/grouping, tag reading, overlay with undo/redo).
Phase 3 = the tag grid, identical in both modes (per album / "Tutte le tracce"): in-cell editing,
selection side panel (`‹valori diversi›`), column header menu (clear / rename / set value with
template / case / find & replace), tools (renumber, tags from filename, case, totals), copy/paste
of columns as TSV, sortable / hideable / reorderable columns (persisted per mode), covers (upload,
folder image, remove, apply to album, drag & drop), merge albums / move tracks, and undo/redo
(`⌘Z` / `⇧⌘Z`) over every one of these.

Phase 4 = export and cleanup. Encoder profiles (lame VBR/CBR/ABR, CRC, ID3 2.3/2.4, optional
ID3v1; seeds "V0 (default)" = `-V 0 -b 64 -B 320` and "CBR 320") and export profiles (per
destination: enabled-by-default, path template, cover `source`/`max N px`, JPEG quality, optional
`cover.jpg`; seed "Standard": FLAC cover as source, MP3 cover max 1000 px) live in the DB and are
edited in Impostazioni -> Export together with the sanitization table and the Processati folder
(default `<source>/_processati`). Export screen: profile + destinations + albums -> **Anteprima**
(source -> destination table, blocking errors for collisions (case-insensitive), empty required
tags / segments, changed or missing sources; existing files need an explicit skip/overwrite choice;
the plan carries a token and the run is refused with 409 when the state changed) -> live progress
(SSE) with cancel -> report (persisted in the DB) -> **Pulisci workspace** (keep / move to
Processati / delete with a typed file count). `core/cleanup.py` is the only code that writes to the
source tree. FLAC audio frames are copied untouched (STREAMINFO MD5 identical); MP3s are
`ffmpeg | lame` (96/192 kHz -> 48 kHz, 88.2/176.4 -> 44.1 kHz, 24 -> 16 bit with triangular dither)
tagged with mutagen. Export roots come from `FLACFLOW_EXPORT_FLAC` / `FLACFLOW_EXPORT_MP3`.

Grid notes:
- Multi-value tags are shown and typed as `a; b` (separator `; `). A value that itself contains
  `; ` (or leading/trailing spaces) cannot round-trip through that text form, so such cells open a
  list editor (one input per value); the same editor is available from the context menu and the
  side panel (`...`). Empty values are never stored; an empty commit removes the tag.
- Albums emptied by a merge/move are hidden, not deleted (undo brings them back).
- Pasting: one value onto several selected rows fills them all; N values go top to bottom over
  the selected rows (or from the active row down when only one is selected), in grid order.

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
