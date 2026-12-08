# FlacFlow: implementation plan

Functional reference: `docs/DESIGN.md` (v1.0). Each phase is implemented by an agent (Sonnet), reviewed and then merged into `main` (Conventional Commits) before the next one. Since v0.1.0 the project uses GitHub Flow: each phase lives on a short branch (`feat/…`, `fix/…`) with a pull request; CI must be green, and the merge into `main` produces the release (semantic-release, 0.x series, image on GHCR). Every phase must end with green tests, clean `ruff`, `tsc` + frontend build without errors, and a runnable app.

## Conventions

- Backend: Python 3.12 (`uv`, `pyproject.toml`), FastAPI, SQLModel + SQLite (WAL), Alembic, mutagen, Pillow, pytest, ruff. Package `flacflow` in `backend/flacflow/`.
- Frontend: React 19 + Vite + TypeScript strict, TanStack Query/Table/Router, Tailwind v4. In `frontend/`. Node 22 via `mise` (`mise.toml` in the root).
- Configuration via env: `FLACFLOW_SOURCE` (`/source`), `FLACFLOW_EXPORT_FLAC` (`/export/flac`), `FLACFLOW_EXPORT_MP3` (`/export/mp3`), `FLACFLOW_CONFIG` (`/config`), `MAX_ENCODERS`, `ROOT_PATH`, `PUID`/`PGID`/`UMASK`.
- Path safety: every path received by the API is resolved and checked to be contained in its root (no `..`, no symlinks pointing outside).
- Untouchable originals: no code outside `core/cleanup.py` may write, rename or delete under `FLACFLOW_SOURCE`. A test checks this (hash of the source files before/after all operations).
- API: REST JSON under `/api`, SSE events under `/api/events`. Pydantic schemas; TS client typed by hand or generated from OpenAPI.
- UI in Italian, code in English.
- Dev: `dev/` (gitignored) with `source/`, `export/flac`, `export/mp3`, `config/`.

## Phase 1: Foundations, scan, overlay

Backend
- Project structure, `pyproject.toml`, settings (pydantic-settings), a FastAPI app that also serves the frontend's static files (SPA fallback).
- DB: models `Workspace`, `Album`, `Disc` (or a disc field on the track), `Track` (path, size, mtime, stream info, original tags JSON, current tags JSON), `Picture` (hash, mime, size, type; blob in `/config/pictures/<hash>`), `TrackPicture` (original/current), `Changeset` + `Change` (before/after per track) with an undo/redo pointer.
- `core/tags.py`: FLAC reading → multi-value dict with keys normalized for case-insensitive lookup but keeping the original key; cover extraction.
- `core/scan.py`: recursive scan + album/disc grouping (§3.2 of the design), configurable disc regex.
- `core/overlay.py`: apply a set of changes as a changeset, undo, redo, restore original (track/album).
- API: browse `/source` (folders only, with flac count), open workspace (loading job with progress), workspace state, album list, tracks of an album (current + original tags + "modified" flag), covers (thumbnails), multi-track tag edit (set/remove/rename key), undo/redo, close workspace (no file cleanup for now).
- `scripts/make_samples.py`: generates `dev/source/Acquisti/...` with test albums (DESIGN §9) using ffmpeg + mutagen.
- Tests: scan/grouping, case-insensitive tags, overlay undo/redo, path safety, untouched originals.

Frontend
- Scaffold, layout with navigation (Workspace, Export, Settings), API client, Query.
- Workspace screen: folder browser → *Open* (with progress) → album list (cover, artist, album, year, tracks/discs, format, warnings) → a click opens a provisional album view (read-only table of the tags; the real tag grid is phase 3).

Container
- Multi-stage `Containerfile`, `compose.yaml` (deploy), `compose.dev.yaml`, entrypoint with PUID/PGID/UMASK (gosu or `setpriv`), `.containerignore`.

## Phase 2: "All tracks" view, templates, providers and rules

- *All tracks* view (DESIGN §5/§7): an endpoint for the tracks of the whole workspace, a *By album / All tracks* switch on the Workspace screen (choice remembered), a read-only grid with album/path columns, grouping by album, and a filter. The grid is virtualized and shared with the album view, so that phase 3 can make it editable in both modes.

- `core/template.py`: parser + renderer (DESIGN §6.1), path sanitization, errors with position; exhaustive tests.
- `core/rules/`: all the §4.2 rule types as pure functions, with a type registry carrying the parameter schema (to generate the UI forms).
- Provider + Common pipeline in the DB, initial seed, provider suggestion (§4.4), assignment per album / all.
- API: CRUD for providers/rules, rule test on workspace tracks, pipeline preview (diff + warnings), apply (→ changeset).
- UI: Settings › Provider (list, pipeline editor with drag & drop, a form per rule type, live test); in the album view: provider selector, *Run pipeline…* with a diff dialog, warnings panel.

## Phase 3: Tag grid

- All of DESIGN §5: virtualized TanStack Table grid, multiple selection, side panel with "‹different values›", column menu (delete/rename/set/case/find-replace), keyboard in-cell editing, + column with autocomplete, tools (renumber, tags from file name, case, totals), covers (upload, from a file in the folder, remove, apply to the whole album), highlighting of changes with an original-value tooltip, keyboard undo/redo, album merge / track move.

## Phase 4: Export and cleanup

- Encoder profiles and export profiles in the DB (seed "Standard" = DESIGN §6.3, sample template from §6.1).
- Export planner: paths, internal conflicts, existing files, missing tags.
- FLAC writer (copy + metadata and image rewrite), MP3 encoder (`ffmpeg | lame`, resample by family, 16-bit dither, ID3v2.4 with mutagen), resized covers (Pillow), optional `cover.jpg`, temp write + atomic rename.
- Job runner with `ProcessPoolExecutor(MAX_ENCODERS)`, SSE events, cancellation, report.
- `core/cleanup.py`: leave / move to Processed / delete, exported albums only.
- UI: Export screen (profile, destinations, album selection, preview with conflicts and a skip/overwrite choice, progress, report, cleanup dialog); Settings › Export (export profiles with a template editor and live preview) and encoders.

## Phase 5: Polish

- JSON settings import/export, general settings (disc regex, Processed folder, sanitization table).
- Check for changed source files before export.
- End-to-end tests on the container with podman and sample folders; README with Unraid/Portainer and Caddy deployment.

## Phase 6: Integrity and post-export verification (DESIGN §12.1, §12.4-A)

- `flac` CLI in the image. Integrity job after loading (parallel, cancellable, restartable), per-track state in the DB, badge and column in the grid, "problems only" filter.
- Planner: corrupt tracks are a blocking error, with the option to force a single track (recorded in the report).
- Post-export verification for FLAC and MP3, a profile option (default on), `verified` / `verify_failed` state on the items. Cleanup counts only verified items as exported, or written ones if verification is off.

## Phase 7: Spectral analysis and hi-res authenticity (DESIGN §12.2)

- PNG spectrogram on demand (cache). Analysis of the frequency cutoff and effective bits with numpy, verdict with confidence, job on a track, album or workspace, badge.
- Tests with synthetic signals: real hi-res, upsampling from 44.1, 16 kHz low-pass filter, 16-bit padded to 24.

## Phase 7b: Export history and simplified cleanup (DESIGN §12.5)

- Persistent history tables (independent of the workspace) with sha256 computed on write. "Already exported" badge in the folder browser and the album list.
- The planner detects previous exports at other paths. The deletion switches per destination and per file (default off) act after writing and verification, only on unmodified files, and remove the folders left empty.
- Cleanup reduced to leave/delete, removal of Processed (migration and settings import). For albums with forced tracks only leaving is possible.
- Export › *History* (with a link from Settings).

## Phase 8: ReplayGain (DESIGN §12.3)

- EBU R128 calculation with ffmpeg (track and album via concat), cache, per-destination option in the profile, tag writing in MP3 and FLAC.
- Tests on expected values with signals of known loudness.

## Phase 8b: Configurable export folders (DESIGN §12.6)

- `FLACFLOW_EXPORT_ROOTS` with compatibility for the old variables, a per-destination base folder in the profile (migration), a folder browser limited to the roots, overlap check with `samefile`/inode, shared destinations, history and cleanup based on the effective folder, compose and README update.

## Phase 9: *Compare* screen (DESIGN §12.4-B)

- References from upload or from the read-only browser of `/export/*`, automatic and manual matching, in-memory export, comparison of format, tags, cover and audio (alignment, null test, SNR against the source, spectrum), verdict, JSON summary.

## Phase UX-A: Design system foundations (docs/UX_REVIEW.md §1, §2, V*, T*, D*, A*)

- Shared components and classes: Button, Badge, Dialog, input, Field, Segmented/Tabs, PageHeader, Section, Alert, EmptyState, Spinner, link, focus.
- lucide-react icons, the glossary applied everywhere, migration of all dialogs and badges, confirmations and danger variants, accessibility.

## Phase UX-B: Flow, grid and feedback (docs/UX_REVIEW.md F*, G*, S*)

- Phase indicator, Export with numbered sections, actionable errors and a summary, history in the Export page.
- Grid with sticky columns, collapsible panel, three-zone toolbar.
- Progress unified in a global status bar.
- Saving in Settings, error handling, shortcuts.

## Phase 10: Archiving the originals (DESIGN §12.7, §13.1)
## Phase 11: ZIP archive import (§13.2)
## Phase 12: Normalization and consistency rules, split_feat and pattern builder (§13.3-13.5)
## Phase 13: New purchases, notifications, extra files, manifest (§13.6-13.8)
## Phase 14: Export verification, duplicate purchase, third Opus/AAC destination and playlists (§13.9-13.11)

## Phase 15: Stateless review (DESIGN §14.1-14.6)

- Workspace as a session, export without history, destination check at load time, folder check, informational history with retention, new purchases without memory. Migrations for the dropped tables and columns.

## Phase 15b: Reference folders (§14.13)

## Phase 16: Apply structure (§14.7)
## Phase 17: Reduced FLAC and media server notification (§14.8-14.9)
## Phase 18: Provider recognition and automatic mode (§14.10-14.11)
## Phase 19: Configuration backup (§14.12)

## Phase 20: Interface languages (§15)

- 20a: i18n infrastructure in frontend and backend, language selection, catalogs and checks; frontend strings moved to catalogs.
- 20b: backend message codes, persisted results with codes, notification language.
- 20c: English catalogs and glossary, end-to-end pass in both languages, documentation switched to English UI labels.

## Phase 21: v1.5 (§17)

- 21a: Actions rename, other lossless and DSD sources (§17.1-17.2).
- 21b: browser playback, template functions (§17.3-17.4).
- 21c: sort tags and compilations, DR and true peak, cover checks and crop (§17.5-17.7).
- 21d: ALAC destination, checksum files, command after export (§17.8-17.10).
- 21e: Opus UX review and fixes (§17.11).

## Phase 22: UX review 2 (docs/UX_REVIEW_2.md)

- 22a: P1 and proposals A, B, C, E, F (tiers, album status, album list, grid defaults, pipeline provider, next step, auto preview).
- 22b: P2.
- 22c: P3.
