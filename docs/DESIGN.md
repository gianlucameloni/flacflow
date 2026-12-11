# FlacFlow: design

> Status: v1.1. v1.0 is implemented; §12 adds quality checks and validation (see `docs/PLAN.md`, phases 6-9).

## 1. Goal

FlacFlow is an ETL tool for purchased FLAC albums. It is not a library manager:

```
 EXTRACT                     TRANSFORM                          LOAD
 pick a subfolder        →   provider rules + manual edits  →  FLAC export  (template)
 of /source = workspace      in the tag grid                   MP3 export   (template + encoder)
                                                                → workspace cleanup, start over
```

It replaces the current workflow:

| Today | FlacFlow |
|---|---|
| `rename_FLACs.sh --from <STORE>` | Export templates (file names derive from the tags) + **Provider** parsing rules when tags are missing |
| Tag Editor 2 | **Tag grid** (spreadsheet-style editor) |
| `sanitize_FLACs.sh` | **Provider** cleanup rules / **Common** pipeline |
| To MP3 Converter 2 | **MP3 export** with an encoder profile |

Principles:

1. The originals are never modified. All transformations live in an *overlay* (DB). New files are written only at export time, in the destinations.
2. Always preview. Rules and exports compute a plan (diff / list of files to write) that is shown before it is applied.
3. No silent overwrites. Path conflicts (between files of the same export, or with files already present at the destination) are shown and require an explicit choice.
4. Everything in the workspace can be undone (undo/redo).
5. No tag lost by mistake: tag names are case-insensitive; a split `X/Y` stores `Y` in `*TOTAL`.

## 2. Volumes

```
/source      (rw)  e.g. "Acquisti" (purchases). Read to load a workspace; written ONLY by cleanup
                   (delete), always after confirmation.
/export/flac (rw)  FLAC export root
/export/mp3  (rw)  MP3 export root
/config      (rw)  SQLite, settings, overlay covers, temporary files
```

## 3. Workspace

### 3.1 Lifecycle

```
 [empty] ──Open──► LOADED ──► (rules / edits, undo/redo) ──Export──► EXPORTED ──Clean up──► [empty]
```

- *Open*: a folder browser on `/source`; the user picks a subfolder (e.g. `Acquisti/2026-12 OTOTOY`). The other folders are neither touched nor read.
- Loading: a recursive scan of all `.flac` files under the chosen folder. For each track the DB stores the path, size/mtime, stream info (sample rate, bit depth, channels, duration), the original tags and the original covers (blobs by hash in `/config/pictures/`). The current state starts equal to the original.
- Only one workspace is active at a time, and it is persistent: if the container restarts, the work is found as it was.
- *Clean up workspace…*: after the export a dialog offers two choices: "leave the source files" (the album only leaves the workspace) or "delete" (second confirmation showing the number of files). The *Processed* folder has been removed (v1.1, §12.5): to see what has already been done, the folder browser shows an "already exported" mark. In every case the cleaned albums leave the workspace.

### 3.2 Grouping into albums

The subfolder can contain artists, albums or loose files at any depth. Rules:

- An album is a folder that directly contains `.flac` files, or a folder whose audio subfolders have disc-style names (`CD1`, `Disc 2`, `Disk 02`…, configurable regex). In that case the subfolders are the discs of the same album and, if `DISCNUMBER` is missing, it is proposed from the folder name.
- In the GUI two albums can be merged, or tracks moved between albums (manual correction of the grouping).

### 3.3 Overlay and history

- Every change (applied rule, manual edit, cover) is a changeset with before/after values per track, which gives unlimited undo/redo within the workspace.
- A *Revert to original* button per track/album.
- At export time the app checks that the source files have not changed (size/mtime) since loading.

## 4. Providers and rules

### 4.1 Model

- A **Provider** (OTOTOY, Bandcamp, HDtracks, Qobuz, …) is created and edited in the GUI. It has a **pipeline**, an ordered list of rules that may be empty.
- The **Common** pipeline runs after the provider's one. Each provider has a *Use Common pipeline (after this one)* switch (default on).
- The provider is assigned per album, with an automatic suggestion (§4.4). "Apply to all albums in the workspace" covers the common case of a purchases folder from a single store.

### 4.2 Rule types (v1)

Rules work only on the overlay tags: the output file names are decided by the export templates (§6).

| Type | Parameters | Notes |
|---|---|---|
| `tag_from_path` | regex with named groups applied to the file name and/or folder name; mode *only if empty* / *overwrite* | Groups are tag names (`disc`→DISCNUMBER, `track`→TRACKNUMBER, `title`, …). Replaces the logic of `rename_FLACs.sh` when tags are missing or wrong. |
| `normalize_keys` | — | Upper-case keys (`Artist`→`ARTIST`), merge duplicates. |
| `split_total` | TRACK, DISC | `3/12` → `3` + `TRACKTOTAL=12`. If `*TOTAL` exists and differs: warning, no overwrite. |
| `strip_patterns` | list of patterns (literal or regex), tags to act on (default TITLE) | Replaces the former suffix list `(192kHz24bit)`, `(Album Version)`… |
| `tag_whitelist` | list of tags to keep | Case-insensitive. Covers are not tags: separate rule. |
| `tag_blacklist` | list of tags to remove | |
| `tag_replace` | tag (or `*`), find regex, replace | |
| `tag_case` | tag, mode (Title Case, lower, UPPER, Sentence), exceptions | |
| `tag_set` | tag, value (§6.1 template allowed), *only if empty* / *overwrite* | E.g. `ALBUMARTIST={artist}` if missing. |
| `compute_totals` | — | Computes TRACKTOTAL per disc and DISCTOTAL from the album if missing. |
| `pad_numbers` | 0 / 2 digits | Applies to the value of the TRACKNUMBER/DISCNUMBER tags (not to file names). |
| `picture_policy` | keep only front cover / remove all / keep all | |
| `check_required` | list of required tags | Warnings only. |
| `check_numbering` | — | Missing/duplicate tracks per disc, inconsistent totals. Warnings only. (A disc total above the discs present is an always-on album decision, §18.8.) |
| `normalize_date` | tags (`DATE`, `ORIGINALDATE`), *placeholder year only* (on) | Dates as `YYYY-MM-DD` (§18.8). |

Initial seed:
- Provider OTOTOY: `tag_from_path` on the file name `^(?P<disc>\d+)_(?P<track>\d+)_(?P<title>.+)$` (only if empty).
- Provider Bandcamp: `tag_from_path` `^.+? - .+? - (?P<track>\d+) (?P<title>.+)$` (only if empty).
- Provider HDtracks: `tag_from_path` `^(?P<track>\d+) - (?P<title>.+)$` (only if empty).
- Provider Qobuz: empty pipeline.
- Common (= the corrected `sanitize`): `normalize_keys`, `split_total`, `strip_patterns` with the current list, `tag_whitelist` (ALBUM, ALBUMARTIST, ARTIST, DATE, DISCNUMBER, DISCTOTAL, TITLE, TRACKNUMBER, TRACKTOTAL), `check_required` (same list).

### 4.3 Execution

*Run pipeline…*, on selected albums or the whole workspace, shows a per-track diff preview (tags added/changed/removed + warnings). *Apply* creates a changeset. Rules are pure functions `(album) → changes`: no I/O, easy to test.

### 4.4 Provider suggestion

For each provider, the app computes the percentage of the album's files that match its `tag_from_path` regexes, plus optional hints (a regex on the path, the value of a tag, e.g. `COMMENT ~ bandcamp`). The highest score is proposed; the user confirms.

## 5. Tag grid (replaces Tag Editor 2)

The main view. It has two modes, switchable at any time from the Workspace screen:

- By album: a list of albums → the track grid of the chosen album.
- All tracks: a single grid with all the audio files of the workspace. It includes album/path columns, optional grouping by album (album header rows can be shown or hidden; when hidden, tracks stay sorted by album without dividers), and text and album filters. Selection, bulk edit, column menu, tools and pipeline execution work on any selection, including selections that span several albums. "Per disc/per album" operations (renumber, compute totals) run separately for each album involved.

The grid features are identical in both modes:

- Rows are tracks, grouped by album/disc. Columns are the original file name (read-only), the union of the tags present, and the cover. Fixed columns: disc, track, title, artist. Columns can be shown/hidden and reordered.
- Multiple selection (click, shift, cmd/ctrl, select all).
- Side panel for the selection: one field per tag; "‹different values›" if they differ; typing sets the value on all selected rows; a trash can removes the tag from the selected rows.
- Column header menu: *Remove tag*, *Rename tag…*, *Set value…*, *Change case*, *Find and replace…*.
- In-cell editing (double click/Enter, Tab/arrows).
- Spreadsheet-style cell copy/paste, for any editable column including the cover. ⌘C on a cell (or on several rows) copies the values. ⌘V pastes into the column of the active cell on all selected rows: a single value fills all rows, N values on N rows are distributed in order, and multiple columns are pasted starting from the active column. Pasting into a column other than the source one is allowed (e.g. ARTIST → ALBUMARTIST). Inside the app, copy/paste keeps the exact values (multi-value, images); to and from other apps it uses TSV text. One paste is one changeset.
- *Add column…* for custom tags, with autocomplete (GENRE, COMPOSER, LABEL, ISRC, …).
- Tools: renumber tracks (per disc, in grid order), tags from file name (pattern), case change on several fields, compute totals.
- Cover: a thumbnail per track; a panel with size/weight/format/type; add (upload, or `cover.jpg`/`folder.jpg` found in the source folder), replace, remove, apply to all tracks of the album.
- Highlighting: cells that differ from the original are colored; a tooltip shows the original value.
- Every edit immediately becomes a changeset (undo/redo `⌘Z`/`⇧⌘Z`). There is no "Save" because the originals are never touched.

## 6. Export

There are two destinations, which can be enabled independently on each export:

| | FLAC | MP3 |
|---|---|---|
| Base folder | configurable in the profile (default `/export/flac`) | configurable in the profile (default `/export/mp3`) |
| Path template | configurable | configurable |
| Cover | as source / max N px | as source / max N px |
| Audio | stream copied byte for byte (only metadata rewritten) | encoder with a profile (§6.3) |

Presets for the maximum cover size: 500, 600, 800, 1000, 1200, 1400, 1600, 3000 px (longer side, aspect ratio kept, never enlarged), JPEG quality 90 (configurable). Per-destination option: also write `cover.jpg` in the album folder (default off).

### 6.1 Template

Syntax:

| Element | Example | Meaning |
|---|---|---|
| Variable | `{album}` | Value of the tag (case-insensitive) or of a derived variable |
| Numeric format | `{track:02}` | Zero-padding |
| Fallback | `{albumartist\|artist}` | First non-empty value |
| Conditional | `{multidisc?Disc {disc}/}` | Text included only if the condition is true/non-empty; it can contain variables |
| Negation | `{!multidisc?…}` | |
| Literals | `[`, `]`, `(`, `-`… | Plain text; `{{` and `}}` for literal braces |

Derived variables: `year` (first 4 digits of DATE), `disc`, `disctotal`, `track`, `tracktotal` (numbers, even if the tag was `3/12`), `multidisc` (true if the album has more than one disc: DISCTOTAL > 1 or more than one distinct DISCNUMBER value), `ext`, `provider`, `samplerate`, `bitdepth`.

Examples:

```
{albumartist|artist}/{year?[{year}] }{album}/{multidisc?Disc {disc}/}{track:02}. {title}
→ Ryuichi Sakamoto/[1983] Coda/01. Coda.mp3
→ Pink Floyd/[1979] The Wall/Disc 2/01. Hey You.mp3
```

The extension is added automatically. Sanitization is per segment (SMB/Windows compatible): the characters `/ \ : * ? " < > |` are replaced according to a configurable table (default `:`→` -`, `/`→`-`, others removed), with no trailing dots/spaces and a maximum of 255 bytes. Empty segments are dropped.

In the GUI the template editor shows a live preview on real tracks of the workspace.

### 6.2 Export plan

The export preview lists the files to write (source → FLAC / MP3 destination). Blocking errors:
- two tracks going to the same path;
- tags required by the template are missing (e.g. empty `{title}`), reported per track.

Files already present at the destination are reported, with an explicit choice for the run: *Skip existing files* / *Overwrite* / cancel (do not start the export).

### 6.3 MP3 encoder

Default profile (= the current settings of To MP3 Converter 2):

| Parameter | Value |
|---|---|
| Pipeline | `ffmpeg` (decode) → `lame` (encode), piped |
| Mode | VBR `-V 0`, min 64 kbps (`-b 64`), max 320 kbps (`-B 320`) |
| CRC | off |
| Channels | as source |
| Sample rate | as source up to 48 kHz; 88.2/176.4 kHz → 44.1 kHz, 96/192 kHz → 48 kHz |
| Bit depth | 24 → 16 bit with dither |
| Tags | ID3v2.4 UTF-8, no ID3v1 |

Other profiles can be created (e.g. CBR 320). Tag mapping: `TRACKNUMBER`+`TRACKTOTAL` → `TRCK` `3/12`, `DISCNUMBER`+`DISCTOTAL` → `TPOS`, `DATE` → `TDRC`, `ALBUMARTIST` → `TPE2`, and so on. Non-standard tags go in `TXXX`.

### 6.4 Execution

- A background job runs `MAX_ENCODERS` encoders in parallel, with real-time progress (SSE) per file, per album and in total. It can be cancelled.
- Each file is written to a temporary file in the same destination folder and then renamed atomically. An interrupted export leaves no half-written files.
- FLAC: copy → full rewrite of the Vorbis comments and images according to the overlay (mutagen) → rename.
- Final report: files written / skipped / failed. Workspace cleanup is then offered (§3.1).

### 6.5 Export profiles

A profile stores the template, cover options and encoder for both destinations (e.g. "Standard", "Auto"). At export time the user picks the profile and which destinations to enable.

## 7. Screens

1. Workspace: empty → `/source` folder browser → *Open*. When loaded: a **By album / All tracks** switch. *By album* shows the album list (cover, artist, album, year, number of tracks/discs, format, provider, warnings). *All tracks* shows the single grid (§5). The choice is remembered.
2. Album / tag grid (§5), with a bar: provider, *Run pipeline…*, undo/redo, warnings.
3. Export: choose profile and destinations → preview → execution with progress → report → cleanup.
4. Settings (*Settings*):
   - Providers and pipelines (rule editor with tests on workspace tracks);
   - Export profiles (template editor with preview);
   - Encoder profiles;
   - General: disc regex, cover image names, character sanitization table.
   - Settings import/export as JSON (backup, versioning).

## 8. Architecture

```
backend/   Python 3.12, FastAPI, uv
  flacflow/
    api/            REST router + SSE
    core/
      scan.py       scan + album/disc grouping
      tags.py       mutagen wrapper: FLAC/Vorbis read and write, MP3/ID3 write
      overlay.py    current state, changesets, undo/redo
      rules/        one module per rule type, pure functions
      template.py   template parser/renderer + sanitization
      export/       planner, FLAC writer, MP3 encoder, covers (Pillow)
      jobs.py       job queue, ProcessPoolExecutor, events
    db/             SQLModel + SQLite (WAL), Alembic migrations
  tests/            pytest; synthetic FLACs generated with ffmpeg in fixtures
frontend/  React 19, Vite, TypeScript, TanStack Table + Query, Tailwind
Containerfile   multi-stage: node:22 build → python:3.12-slim + ffmpeg + lame
compose.yaml    deploy (Portainer/Unraid); compose.dev.yaml for development with podman
```

- `core/` does not depend on FastAPI.
- Container entrypoint: applies `PUID`/`PGID`/`UMASK` (default 99/100/002) and then launches uvicorn as that user.
- Behind Caddy: no authentication; the app uses relative URLs and works at the root of a (sub)domain (`flacflow.lan { reverse_proxy unraid:8080 }`). SSE works with Caddy's reverse proxy without extra configuration. An optional `ROOT_PATH` variable serves the app under a path.

## 9. Local development (Mac + Podman)

- Backend: `uv run uvicorn flacflow.main:app --reload` with environment variables pointing to local folders (`./dev/source`, `./dev/export/...`, `./dev/config`).
- Frontend: `npm run dev` (Vite with a proxy to the backend).
- Integration: `podman build -f Containerfile` + `podman compose -f compose.dev.yaml up`.
- `scripts/make_samples.py` generates a fake "Acquisti" with test albums: multi-disc OTOTOY with `1_01_…` names, Bandcamp, HDtracks hi-res 96/24, a mixed structure, and dirty tags such as `Artist=`, `3/12`, `(Album Version)` suffixes.

## 10. Out of scope (v1)

Library/collection management, MusicBrainz/AcoustID, downloads from stores, authentication, source formats other than FLAC, export formats other than FLAC/MP3.

## 11. Assumptions (confirmed)

1. Only one workspace is active at a time (persistent across restarts).
2. The user exports the whole workspace or a subset of selected albums; cleanup concerns only the exported albums.
3. Non-FLAC files in the source folder (`.jpg`, `.pdf` booklets, `.cue`, `.log`) are ignored, except images proposed as covers. Copying "extra files" in the export is deferred to a future version.
4. The FLAC export never re-encodes the audio (no 24→16 bit or sample-rate conversion).
5. The interface is in Italian; code, comments, API names and commit messages are in English.

## 12. v1.1 extensions: quality and validation

Decided on 2026-12-06. Common principle: the analyses only read. They work on sources opened read-only or on temporary files in `/config/tmp`, which are deleted at the end. Results stay cached in the DB, indexed per track and by the source's size/mtime.

### 12.1 Integrity check

- After the workspace is loaded, a background job verifies every FLAC with `flac -t`. The command decodes the whole file and compares the audio with the MD5 stored in the STREAMINFO. At most `MAX_ENCODERS` processes run in parallel. The job can be restarted by hand on albums or tracks.
- Each track has one of these states: ok / corrupt (decoding error or MD5 mismatch; the message is shown) / not verifiable (MD5 missing from the STREAMINFO, but decoding succeeded) / *in progress*.
- In the UI the state appears as a badge in the album list and as a column (hidden by default) in the grid. There is also a "problems only" filter.
- Export: a corrupt track is a blocking error in the plan. The user can force the export of a single track, and the forcing is recorded in the report. A not verifiable track only produces a warning. If the check has not finished yet, the plan flags it with a warning.

### 12.2 Spectral analysis and hi-res authenticity

- The spectrogram is generated on demand for one track, as a PNG produced with `ffmpeg showspectrumpic` (log scale, legend) and cached. It opens from the context menu or the side panel.
- An automatic analysis, started on demand for a track, an album or the whole workspace, computes three things (numpy, windows at several points of the track):
  - cutoff frequency: the highest frequency with significant energy above the noise floor;
  - effective bits: for 24-bit files, whether the 8 least significant bits are always zero (that is, a padded 16-bit file);
  - verdict with a confidence level, among these:
    - *Authentic Hi-Res* (content beyond 22-24 kHz);
    - *Upsampled?* (a sharp cutoff at about 22/24 kHz in a file at 88.2 kHz or more);
    - *Possibly lossy* (cutoff at about 16/19/20 kHz);
    - *Fake 24-bit?*.
- The verdict is an indication, not a certainty, and the UI says so plainly. Results appear as badges per album and track. They never block anything.

### 12.3 ReplayGain

- It is an option of each destination in the export profile: off (default) / track / track + album.
- The calculation follows ReplayGain 2.0 (EBU R128, reference −18 LUFS) with `ffmpeg ebur128` on the FLAC source:
  - the track gain comes from the track's integrated loudness, the peak from the true peak;
  - the album gain comes from the integrated loudness of all the album's tracks played in sequence (concat), not from the average of the individual track values.
- Calculated values are cached.
- Tags written:
  - MP3: `TXXX:REPLAYGAIN_TRACK_GAIN`, `TXXX:REPLAYGAIN_TRACK_PEAK`, and `…ALBUM_GAIN/PEAK` if album gain is enabled;
  - FLAC: the equivalent Vorbis comments.
- ReplayGain tags are added at export time and therefore do not go through the pipeline whitelist. If the overlay already contains ReplayGain tags and the option is on, they are replaced; if the option is *off*, the overlay's tags stay.
- The audio is never modified: no `--scale` and no mp3gain.

### 12.4 Validation

A. Automatic check after export. It is on by default and can be turned off in the profile. After writing a file, the app reads it back and checks:
- FLAC: `flac -t` succeeds, the audio MD5 equals the source's, and the tags and images read back are identical to the overlay (plus any ReplayGain);
- MP3: it decodes completely without errors, the duration matches the source within the tolerance due to encoder delay and padding, the ID3 frames read back match the expected mapping, and the ID3 version and the absence of ID3v1 are those of the profile;
- outcome: each report item has the state *verified* / *verification failed*. A file whose verification failed does not count as exported for cleanup purposes.

B. *Compare* screen. It checks how the tool behaves against the previous workflow.
- Reference: one or more MP3, FLAC, Ogg Opus (`.opus`) or AAC in MP4 (`.m4a`) files, uploaded from the browser or picked read-only in the destination folders (`/export/mp3`, `/export/flac`, the third Opus/AAC destination). Raw ADTS AAC (`.aac`) is not accepted: it has no tags or cover and FlacFlow does not produce it. A whole folder, that is an album, can also be chosen.
- Matching with the workspace tracks: by tags (album + disc + track, then title with fuzzy comparison), with duration as a fallback criterion. The user can correct it by hand.
- In-memory export: for each pair FlacFlow exports the track with the chosen profile into a temporary file, deleted after the comparison.
- What is compared, side by side with differences highlighted:
  - Format: for MP3, version/layer, sample rate, channels, stereo mode, CBR/VBR/ABR, average bitrate, duration, frame count, CRC and the LAME tag data (encoder version, `-V` quality, lowpass, minimum bitrate, encoder delay/padding). For FLAC, sample rate, bits, channels, duration and audio MD5. For Opus, codec, channels, original sample rate from the header, pre-skip, output gain, average audio bitrate and encoder. For AAC, profile, sample rate, channels and average audio bitrate (without tags and cover). The LAME tag applies only to MP3.
  - Tags: ID3 version, Vorbis comments (FLAC and Opus) or MP4 atoms (AAC), every frame or field (same / different / only in one of the two), text encoding, presence of ID3v1 or APEv2.
  - Cover: presence, format, size, weight, type, and whether it is identical (hash) or only similar (perceptual hash).
  - Audio:
    - for FLAC, MD5 equal or different;
    - for MP3, both files decoded and aligned (gapless from the LAME tag, then cross-correlation), with loudness (LUFS) and peak difference, residual level of the null test between the two, the fidelity of each to the FLAC source (residual SNR), cutoff frequency and a chart of the average spectrum of the two files and of the source;
    - for Opus and AAC, the same procedure as MP3: each file is decoded by ffmpeg and resampled to the common rate (the export's, ≤ 48 kHz) before the SNR, so a 48 kHz Opus file and a 44.1 kHz source are comparable. The Opus pre-skip and the AAC priming (1024-2112 samples) are absorbed by the decoder when the header is correct and, otherwise, by the cross-correlation (±4096 sample window).
  - Opus and AAC tags: mapped to the same normalized fields as FLAC with the inverse of the export mapping (`atoms_to_tags`: `trkn`/`disk` as "n/total", `----:com.apple.iTunes:*` atoms with the bare name, ReplayGain in upper case). The cover is `METADATA_BLOCK_PICTURE` (Opus) or `covr` (AAC, without type: the first one counts as front).
  - Verdict per track: *Equivalent* (matching settings and fidelity to the source within a threshold) / *Metadata differences* / *Audio differences*, with the main causes.
- Summary per album, exportable as JSON.

Verdict thresholds, per codec (`verdict.CODEC_TOLERANCES`, and for bitrate `fmt.BITRATE_TOLERANCE_PCT`):

| Codec | ΔSNR tolerance | Loudness tolerance | Critical settings |
|---|---|---|---|
| MP3 | 1.0 dB | 0.2 LU | mode, `-V` quality, bitrate, sample rate, channels |
| AAC | 1.5 dB | 0.2 LU | profile, sample rate, channels, average bitrate within 15% |
| Opus | 2.0 dB | 0.3 LU | channels, average bitrate within 15% |

For Opus and AAC the mode (VBR/CBR) and the quality cannot be read from the file, so the average audio bitrate serves as the indicator. The thresholds are wider because these codecs do not preserve the waveform: the SNR against the source depends on the encoder and the signal more than for MP3 (for Opus it can stay near 0 dB even with a correct file), and the decoded level varies slightly between encoders. For an Opus or AAC reference, the settings of the profile's Opus/AAC destination apply. If its codec is the other one, the app uses the default values of the reference's codec (Opus VBR 160 kbps, AAC CBR 256 kbps) with the destination's cover and ReplayGain options.

Two MP3s encoded from the same source will never be bit-identical, because dither and possible differences in lame versions make them diverge. For this reason the audio comparison is based on fidelity to the original and not on byte equality.

### 12.5 Export history and simplified cleanup

Decided on 2026-12-06.

Persistent history. The history survives closing the workspace. For each file written by FlacFlow it records:
- destination (FLAC or MP3) and relative path;
- size, mtime and sha256, computed during the write;
- date and run id;
- identity of the source track: relative path in `/source`, audio MD5 from the STREAMINFO, size;
- workspace folder it was exported from.

The history is viewed and pruned from Export › *History* (with a link from Settings). A single run or everything can be forgotten.

"Already exported" mark. For each folder, the `/source` folder browser shows a badge with the date of the last export, for example "exported on 06/12". If the mark is partial it says so, for example "3/5 albums". The workspace album list also shows whether, and when, the album was already exported.

Re-exporting to different paths. When an album is re-exported, the planner looks in the history for earlier exports of the same source track: first by path, then by audio MD5 if the folder was moved or renamed. For each destination, previous files at a path different from the new one become *previous exports at other paths*.
- By default they stay where they are.
- In the preview, a dedicated section lists them by destination. There are two switches, "delete old FLACs at different paths" and "delete old MP3s at different paths", both off by default, and the choice can also be made file by file.
- An old file is deleted only if it is still identical to the one FlacFlow wrote, that is with the same size and the same sha256. Otherwise it is marked "modified after the export: export again" and cannot be deleted.
- Deletion happens only after the new file has been written and verified. Folders left empty are removed up to the destination root, excluded. The old `cover.jpg` follows the same rule.
- The same information goes in the run report.

If the new path coincides with the old one, the existing behavior applies: the file is reported as present, and the user chooses whether to skip it or overwrite it with confirmation.

Cleanup. Two modes remain, leave the source files and delete them. The "move to Processed" mode and its setting are removed. A settings import that still contains `processed_dir` ignores it with a warning. Albums that have forced tracks (§12.1) can only be left: deleting is disabled.

### 12.6 Configurable export folders

Decided on 2026-12-06. Replaces the fixed `/export/flac` and `/export/mp3` roots.

- Allowed roots. The volumes the app may write to are declared with `FLACFLOW_EXPORT_ROOTS`: container paths separated by commas. The default is `/export/flac,/export/mp3`, for compatibility with existing installations. A single volume can also be mounted (e.g. `/mnt/user/Music:/export`) and declared with `FLACFLOW_EXPORT_ROOTS=/export`.
- Base folder per destination in the export profile. FLAC and MP3 each have their own base folder, which must be inside one of the allowed roots. It is chosen with a folder browser limited to the roots, and the folder is created if it does not exist.
  - The two base folders can coincide, for example `/export/Musica` for both. They can also be nested inside each other.
  - Templates stay separate per destination, so file names and structure are defined separately.
  - Defaults of existing profiles: FLAC → `/export/flac`, MP3 → `/export/mp3`.
- Shared destinations. If FLAC and MP3 produce the same path apart from the extension, there is no conflict. If they produce exactly the same path, which can only happen with templates that force the extension, it is a blocking error. If both destinations must write `cover.jpg` in the same folder, it is written only once.
- Safety. Every base folder must be outside `/source`, `/config` and the workspace folder. The check does not only compare paths: it also uses device and inode (`samefile`, walking up the folders). This also catches the case where the same Unraid disk is mounted twice under different names, for example `/mnt/user/Music` on `/export` and `/mnt/user/Music/Acquisti` on `/source`.
- History, previous exports, cleanup of temporary files and removal of empty folders use the effective base folder of each file. For this reason the history stores the absolute path inside the container. A modified profile does not "orphan" files already exported: their removal stays limited to the base folder where they were written.

### 12.7 Archiving the originals

Decided on 2026-12-06. It keeps purchases "as they arrived", separate from the processed FLAC and MP3 files.

- Archive roots. `FLACFLOW_ARCHIVE_ROOTS` is a comma-separated list of dedicated volumes, for example `/mnt/user/Music/Originali → /archive`. No root is configured by default. In the general settings the user picks the archive folder inside a root, with the same folder browser used for exports. The same overlap checks as §12.6 apply, including identity (st_dev/st_ino): the folder cannot be inside `/source`, `/config`, the workspace or an export base folder, nor contain them.
- Cleanup. There are three modes: *Remove from workspace* / *Archive originals* / *Delete sources and remove*.
  - If an archive folder is configured, *Archive originals* is preselected.
  - It moves the album's source folder without modifying it. The structure stays relative to the workspace folder: `Acquisti/2026-12 OTOTOY/Night Signals` → `<archive>/2026-12 OTOTOY/Night Signals`.
  - If the name already exists, it appends a suffix ` (2)`. With roots on different disks it copies, verifies and only then deletes. It then removes the folders left empty up to the workspace folder, which is not touched.
  - The same eligibility rules as cleanup apply: albums exported and verified, not modified after the export.
  - Albums with forced tracks can be archived, because moving them destroys nothing.
- History. It records the new location of the originals, so badges and previous exports recognize the album with certainty, without falling back on the "probable" MD5 match. The cleanup report lists the origin and destination of every move.


### 12.8 Roots by convention

The export, archive and reference roots (12.6, 12.7, 14.13) have conventional container mount points: `/export` (one export volume), `/archive`, `/reference`. `Settings.allowed_roots`, `archive_root_paths` and `reference_root_paths` use one of them when the matching variable is empty or unset (a `${VAR}` left blank in a compose stack arrives as an empty string and counts as unset) **and a volume is mounted exactly there**. `settings.is_mounted` reads `/proc/self/mountinfo` (it also sees a bind mount of a folder of the same filesystem, which `os.path.ismount` misses) and falls back to `os.path.ismount` where that file does not exist. A folder that is not a mount point (the image's own `/export`, or nothing) is never used, so the optional features stay off until a volume is there; an explicit variable always wins. All the overlap checks of 12.6/12.7/14.13 apply unchanged to the resulting paths. The messages for a missing archive or reference volume now name the conventional path and show the compose line to add. Tests: `backend/tests/test_convention_roots.py`.

## 13. v1.2 roadmap

Decided on 2026-12-06, in priority order. The principles of §1 always apply: ETL and not a library, always preview, originals untouchable except for explicit cleanup.

1. Archiving the originals (§12.7).
2. Import of ZIP archives.
   - The `/source` browser also shows `.zip` files. *Open as workspace* verifies the ZIP (CRC, zip-slip protection, no symlinks) and extracts it into a configurable staging area (`FLACFLOW_STAGING`, default `/config/staging`), with a prior check of the free space.
   - The workspace works on the extracted files and the ZIP stays intact.
   - After cleanup, the extracted files are always deleted. *Delete sources and remove* and *Archive originals* act on the ZIP.
   - In the history the source is recorded as `zip path!inner path`.
3. Normalization and consistency rules.
   - `normalize_unicode`: NFC always; NFKC optional, only for Latin characters and full-width numbers; cleanup of double spaces and of spaces at the start or end of a value.
   - `check_consistency`: reports values that differ between the tracks of the same album for album-level fields (ALBUM, ALBUMARTIST, DATE, DISCTOTAL, GENRE…) and proposes the most frequent value as the fix.
   - The planner also normalizes export paths to NFC.
4. `split_feat` rule. It recognizes guest artists in ARTIST: `feat.`, `ft.`, `featuring`; also `with` and `&` if enabled. Modes:
   - move them into the title as "(feat. X)";
   - move them into a multi-value ARTISTS tag, leaving only the main artist in ARTIST;
   - warning only.

   It has a preview like every rule.
5. Visual pattern builder. In the `tag_from_path` editor the user starts from a sample file name of the workspace and selects its parts, assigning each to a tag. The app generates the regex with named groups and immediately shows the preview on the other files of the album.
6. New purchases and notifications.
   - A periodic check of `/source` reports new folders and ZIPs: a badge in the header and opening as a workspace with one click.
   - Notifications on export end, on error and on new purchases through ntfy, Gotify or a generic webhook, configurable.
7. Extra files in the FLAC export. A profile option says which extensions to copy next to the album (default: none, so extras are off and are enabled per profile; `pdf`, `cue`, `log`, `txt`, `jpg`, `png` can be selected; migration 0017 empties the list of existing profiles). Files are not renamed, apart from file name sanitization. The same conflict and history rules as the other files apply.
8. Provenance manifest. A FLAC profile option writes `flacflow.json` in the album folder with: provider, source folder, date, FlacFlow version, audio MD5 and sha256 of each file, and a summary of the applied rules. It is included in verification and in the history.
9. Export verification. A job re-checks files already exported by comparing them with the size and sha256 in the history, over the whole history or one run. The possible states are intact / modified / missing. It is a read-only check of the files FlacFlow wrote, not a library feature.
10. Duplicate purchase. The planner reports, as a non-blocking warning, tracks whose audio (MD5) has already been exported from another source, for example a repurchased album.
11. Other formats. An optional third destination, Opus or AAC, meant for the phone, with its own encoder profile, base folder and template. In addition, an `.m3u8` playlist per album, optional for each destination.

Excluded: MusicBrainz integration and automatic metadata enrichment, both deferred.

### 13.9-13.11 Implementation decisions

- Export verification: columns `audit_state`, `audit_at`, `audit_detail` on `HistoryFile` (latest result per file) and a summary of the last check in the `audit_last` setting. States `intact | modified | missing | outside`; modes `quick` (size + mtime, sha256 only if the mtime differs) and `full` (always sha256). `AuditManager` job with the same `ProcessGate`, SSE `audit.*`, notification event `audit_problems`. It does not start during an export, and vice versa.
- Duplicate purchase: `Track.audio_md5` (STREAMINFO, `""` if all zeros, `NULL` for earlier workspaces, filled at first use) against `HistoryFile.src_md5` (indexed), excluding the same source path and the originals archived by FlacFlow (`core/duplicates.py`). The plan exposes `duplicates` and adds the sentences to `warnings`; the album list exposes `duplicate`.
- Third destination: id `opus`, with `codec` `opus | aac`. The encoder settings live in the JSON block `ExportProfile.opus` (migration 0016, disabled by default) and not in an encoder profile, because there is only one codec at a time. Default base folder = the MP3 one. ReplayGain: `R128_TRACK_GAIN`/`R128_ALBUM_GAIN` (Q7.8, −23 LUFS) for Opus, `----:com.apple.iTunes:replaygain_*` for AAC. No extra files and no manifest on this destination. Compare also accepts Opus and AAC references (12.4-B).
- Playlist: `playlist` option on each destination, a `kind=playlist` element of the plan, the export and the history, treated like the manifest for previous exports.


## 14. Stateless review and v1.3 roadmap

Decided on 2026-12-07. FlacFlow loads, edits and exports: no feature depends on what was done in the past. The state that remains between one purchase and the next is only configuration (providers, rules, profiles, settings, notifications) plus the history, which is informational. Where this section contradicts §3.3, §12.5, §12.7, §13.6, §13.9 and §13.10, this section prevails.

### 14.1 The workspace is a session

- Overlay, changesets, analyses (integrity, spectrum, ReplayGain in cache) and Compare sessions stay in the database while the user works, so they survive a container restart.
- They are discarded when the workspace is closed or after the cleanup that follows the export. Closing a workspace with unexported changes asks for confirmation (*Discard changes*).
- The next time the same folder is loaded, work restarts from the original files.

### 14.2 Export without history

- Conflicts are decided by looking only at the destination: if the file exists, the user chooses between skip and overwrite (with confirmation), as today.
- The *previous exports at other paths* (§12.5) are removed: the preview section, the switches, the deletion, the "probable" MD5 match. To reorganize exports already made there is *Apply structure* (§14.7).
- The "already exported" badges of the `/source` browser and of the album list are removed.
- Cleanup (*Remove from workspace* / *Archive originals* / *Delete sources and remove*) does not read the history. Archive moves go in the report and, as information, in the history.

### 14.3 Destination check at load time

Replaces the history-based duplicate purchase warning (§13.10). It starts when the workspace is loaded, as a background job (job bar), and repeats when the profile or the templates change.
- Path already occupied. For each album and active destination, the path computed from the template already contains files: a badge *Already in FLAC* (or MP3, …) on the album, with the list.
- Same audio elsewhere (FLAC only). In the first-level folder of the template (usually the artist), the app looks for FLACs with the same audio MD5 from the STREAMINFO. Only the header is read, with a limit on files per album. Badge *Likely duplicate* with the path found.
- Non-blocking warnings, recomputed and shown again in the export preview. Nothing is saved beyond the life of the workspace.

### 14.4 Folder check

Replaces the "export verification" based on history hashes (§13.9).
- The user picks a folder inside the export roots. The job checks every audio file: `flac -t` for FLACs, a full ffmpeg decode for MP3, Opus and AAC, reporting errors.
- It also checks the required tags (`check_required` configuration) and the presence of the cover.
- If the album folder contains a `flacflow.json`, it compares the files' size and sha256 with the manifest. This information travels with the files and is not app memory.
- The result is a downloadable report (JSON). The `audit_*` columns of `HistoryFile` are dropped.

### 14.5 History for information only

- A browsable list of runs and files written, in the Export page. No feature reads it to decide anything.
- *Clear history* (with confirmation) and deleting a single run remain.
- New setting: maximum retention in days (default 90; 0 = no limit). Older entries are deleted at startup and once a day.

### 14.6 New purchases without memory

- A purchase is a folder or a ZIP with FLACs present in `/source` (same levels as §13.6), stable for a few seconds. The history is not consulted: whatever is in `/source` is to be processed, and cleanup or archiving removes it.
- Purchases already announced are remembered only in memory (the `SeenPurchase` table is dropped). After a restart a single summary notification is sent: "N purchases to process".

#### Implementation decisions (phase 15)

- Unexported changes (§14.1): a track counts if its overlay (tags, covers, grouping) differs from that of the track's last successful export in the workspace (comparison of the digest stored in `ExportItem`, only verified items, or written ones if verification was off), or, if it was never exported, if its tags or covers differ from the originals. Dates are not compared: an undo that returns to the exported state resets the count. `GET /api/workspace` and the album list expose `unexported_changes`; `DELETE /api/workspace` answers 409 (`code: unexported_changes`) until the client passes `discard=true` (the *Discard changes* dialog). On closing, the ReplayGain cache, the destination check and the Compare session are also dropped; after the export cleanup (even partial) the ReplayGain cache, Compare and the destination check are discarded, and the check restarts for the remaining albums.
- Export without history (§14.2): `make_plan` and the runner no longer import the history; `previous_exports`, `delete_previous`, `ExportRun.previous_report` and the badges disappear. `HistoryFile` entries that were overwritten stay marked (`removed_at`) for information only.
- Destination check (§14.3): `core/dest_check.py`, one job at a time with in-memory state. It uses `make_plan` for the paths (same template, sanitization and real letter case). Album folder = common path of the tracks (or each one if there is none); the "already in" badge lists up to 12 files and the total (visit limited to 5000 entries). Duplicates: FLAC only, MD5 index → paths in the template's first-level folder, at most 2000 FLACs per folder searched (`MAX_FLAC_SCAN`), with `truncated` set when the limit is hit; files inside the album folder are excluded. It starts at load with the first profile and its active destinations; `POST /api/destination-check` is idempotent per signature (profile, template, base, destinations, sanitization) and the preview shows the result only if the signature matches (otherwise `stale`). The warnings also enter the preview's `warnings`, without changing the token.
- Folder check (§14.4): `core/folder_check.py`, endpoint `/api/folder-check`. Extensions `.flac .mp3 .opus .m4a`. The required tags are the union of the `tags` of the enabled `check_required` rules of the Common pipeline, otherwise `TITLE, ARTIST, ALBUM`. The cover is present if embedded or if the folder has an image with a cover name. The report is in memory (no table) and downloadable; the notification event stays `audit_problems`, with new text. Migration 0018 drops `audit_*` from `HistoryFile` and the settings `audit_last` and `purchases_baseline_done`.
- History (§14.5): `core/history.py` contains only recording, listing, deletion and retention (`history_retention_days`, default 90, in `general` of the settings export; pruning at startup, every 24 hours and on save). A static test forbids other modules from reading `HistoryFile`/`HistoryRun`.
- Purchases (§14.6): in-memory state (`PurchaseWatcher`), no baseline. The first pass after startup sends a `purchases_new` notification with `summary` ("N purchases to process"); later passes notify new purchases as before. *Ignore* lasts until the restart. Migration 0018 drops `SeenPurchase`.

### 14.7 Apply structure

A new item, *Tools › Apply structure*.
- The user picks a folder inside the export roots and a template: either that of a profile's destination, or one written on the spot.
- For each audio file (FLAC, MP3, Opus, M4A) the tags are read and the new path is computed with the same template engine, sanitization included. `multidisc` and the totals derive from the tags (`DISCTOTAL`) or from the number of discs found per album (same album and album artist in the same folder).
- Old → new preview with selection per file and per album. Excluded are files already in place, those with missing variables (listed separately) and conflicts (even case-only ones).
- Linked files follow the album when its folder maps to a single new folder: covers, extras, `flacflow.json`. `.m3u8` playlists are rewritten with the new paths.
- The move is a rename on the same filesystem. Across different filesystems the app copies, verifies and then deletes. Folders left empty are removed up to the chosen folder, excluded.
- A job with a report; in the history for information only.

#### Implementation decisions (phase 16)

- Code: `core/restructure.py` (scan, plan, linked files, job), `api/restructure_routes.py` (`/api/restructure`: `preview`, start, `cancel`, `report`, `template-check`), page *Tools › Apply structure* (`/tools/apply-structure`) with `RestructurePanel`. Only one job at a time, in-memory state; it does not start during an export or a folder check (and vice versa).
- Guard: the folder must be inside an export root. Reference roots are rejected with a dedicated message (read-only, §14.13); source, configuration, workspace, archive roots and staging go through the `Guard` (`dir_problem`). During execution every destination folder is resolved with `realpath` (a link that leaves the chosen folder blocks the file) and checked again. Symbolic links are neither followed nor moved.
- Tags: the same readers as Compare (`read_tags`), with ID3 frames mapped to Vorbis names (`TIT2`→`TITLE`, `TXXX:x`→`X`, `TRCK`, `TPOS`, ...). `multidisc` and the disc use `album_is_multidisc` on the set of files with the same album artist (or artist) and album across the whole chosen folder, not only in the same folder: an album on `CD1`/`CD2` stays one album. A file without an `ALBUM` tag forms a group with its folder. Provider, rate and depth: provider empty, the rest from the file.
- Exclusions: all `render_output` errors (required tags `title` and `track`, empty segments, values that vanish after sanitization) end up in the "missing variables" list. Conflict = NFC + `casefold` key already occupied by a file that does not move, by a folder, or requested by another moved file (both excluded). A file whose new path is the old path of another moving file is not a conflict: the run proceeds in passes and defers the file until the spot is free; a cyclic swap fails without overwriting. Folders that differ only by letter case are a warning.
- Preview as a job: `POST /api/restructure/preview` starts the scan in the background (cancellable, shown in the job bar with files read) and answers 202; the plan is read with `GET /api/restructure/preview` when the job is done (409 while it runs, 400 with the error, 404 if cancelled or already used). Tags are read with a pool of `MAX_ENCODERS` threads (deterministic result order). Start uses the stored plan and redoes only the file listing for the token check; the plan is used once. Analysis, move, export and folder check exclude each other (409).
- Token: sha256 of root, template, sanitization table and the inventory (path, size, mtime of each file, folders, links). Start recomputes the plan and answers 409 if the token does not match; the chosen files must be among the movable ones.
- Linked files: a folder with audio carries them along if all its audio files move to a single new folder. A folder without audio of its own (the album above `CD1`/`CD2`) carries them if all the audio under it belongs to the same album and moves, into the common parent of the new folders (not the chosen root). A linked file that would find its spot occupied stays where it is. `.m3u8` playlists (UTF-8) and `flacflow.json` are rewritten with updated relative paths, also for linked files moved together; if they cannot be read they are moved as they are. A playlist that stays in its folder is not touched.
- Execution: `os.rename`; on `EXDEV` it copies to a temporary file in the destination folder, verifies the copy's size and sha256, publishes it with `os.replace` and only then deletes the original (unverified copy: the copy is deleted, the original stays). Before each move the app checks that the destination does not exist (unless it is the same file with different letter case) and that the source file is still the one from the preview. Empty folders are removed only walking up from the folders emptied by the job, up to the chosen folder, excluded.
- History: no migration. A `HistoryRun` with `destinations = ["restructure"]` and `workspace_rel` = the folder; a `HistoryFile` per moved file (`destination = "restructure"`, `dest_path` = new absolute path, `src_rel` = old). The list exposes `kind` and `restructured`. It is written only from `core/history.py`: no feature reads it.

### 14.8 Reduced FLAC

A fourth destination, `flac_lite`, off by default, with its own base folder, template, cover, ReplayGain and playlist like the others.
- Maximum rate 44.1 or 48 kHz depending on the family (88.2/176.4 → 44.1; 96/192 → 48, as for MP3), maximum depth 16 bit with dither, resampling with soxr. The limits can be chosen (for example 16 bit only).
- Files already within the limits are treated as in the FLAC destination (metadata rewritten, identical audio). Configurable compression level (default 8).
- Verification after writing with `flac -t`.

### 14.9 Media server notification

After a successful export, FlacFlow asks the configured servers for a scan.
- Navidrome (Subsonic API `startScan`), Jellyfin (`/Library/Media/Updated` with the paths, or a full refresh), Plex (`/library/sections/{id}/refresh?path=`).
- For each server: which destinations trigger it and the path mapping (container prefix → server prefix) for partial scans.
- Credentials are write-only and kept out of the settings export, as for notifications. A *Test* button. An error is a warning in the report and a notification, never an export error.

#### Implementation decisions (phase 17)

- Migration 0019, a single one for the whole phase: JSON column `exportprofile.flac_lite` (`{}` = all defaults, destination off, so existing profiles do not change), column `exportrun.media_report` (JSON, nullable) and table `mediaserver`.
- Reduced FLAC (§14.8): id `flac_lite` in `DESTINATIONS` (order flac, mp3, opus, flac_lite), `FlacLiteConfig` with `limit_rate`, `limit_depth` and `compression` (0-8, default 8). Extension `.flac`, label *Reduced FLAC*. Default base folder `flac_lite` inside a root, only if it neither contains nor lies inside the FLAC and MP3 defaults (`Settings.lite_default_base`); otherwise no default: an active profile without a folder is rejected and the preview answers "Choose a base folder for Reduced FLAC". General rule `nested_problems`: the base folder of an active destination neither lies inside another's nor contains it (equal = shared destination, allowed); it applies when saving the profile and in the plan, for all destinations (the rule did not exist before). `core/export/flac_lite.py`: `decide` (rate: up to 48 kHz unchanged, multiples of 44.1 kHz above → 44.1, the rest → 48; depth > 16 → 16 with triangular dither). Within the limits `write_flac` is used (copy with rewritten metadata, identical frames); otherwise ffmpeg encodes FLAC (soxr if present, `-compression_level`), with 16 or 24 bit output, and the metadata is written with `rewrite_metadata` (extracted from `write_flac`). A file that only needs a rate change with unlimited depth comes out at 24 bit (ffmpeg's FLAC encoder writes 16 or 24).
- Verification: `verify_flac_lite`. Within the limits it equals `verify_flac`. For re-encoded files: `flac -t` (always, even for a forced track, because the output has just been produced), rate, depth and channels from the STREAMINFO, MD5 present, duration within 0.1 s, then tags and images (same code as FLAC, `_verify_flac_meta`).
- The rest of the system uses `DESTINATIONS`: plan, destination check (§14.3: *Already in Reduced FLAC*; MD5 duplicates stay `flac` only), history (destination `flac_lite`), settings import and export (`flac_lite` block in the profile, absent = default), template choice in *Apply structure*, collisions and playlists shared between destinations with the same base folder. Cleanup with *Delete sources and remove* still requires the `flac` destination (a reduced copy is not a faithful copy). The preview adds a warning with the number of resampled or reduced tracks.
- Media servers (§14.9): `core/media_servers.py`, table `MediaServer` (name, type, active, JSON `config` with address, credential in `secret`, `username`, `scan`, `sections`; `destinations`, `path_map`, `timeout`, last outcome), API `/api/media-servers` (CRUD and `POST …/{id}/test`). The credential is write-only (`null` keeps it, `""` removes it) and appears in the settings file only with `include_secrets=true`, as for notifications; importing without secrets keeps the existing ones and a new server starts off.
- Requests: Navidrome `GET /rest/startScan.view` with `u`, `t = md5(password + salt)`, `s`, `v`, `c`, `f=json` (an HTTP 200 response with `status: failed` is an error). Jellyfin: `X-Emby-Token`, `POST /Library/Media/Updated` with `{"Updates": [{"Path", "UpdateType": "Modified"}]}` or `POST /Library/Refresh`. Plex: `X-Plex-Token`, `GET /library/sections/{id}/refresh[?path=]` per section and folder. Mapping: longest prefix on a segment boundary; if there are mappings and a folder is not covered, or there are more than 50 folders, it falls back to a full refresh with a note in the message. One extra attempt only for network errors and 5xx.
- When: `ExportManager.on_done` fires after `export.finished` and the notification, only for a `done` run (not cancelled or failed), with the album folders of the `verified`/`written` tracks per destination (common folder of the tracks, `album_folders`). `MediaServerHub.trigger` starts a coordinator thread with one thread per server and returns immediately: the export does not wait. The thread saves the outcome in `ExportRun.media_report`, publishes `export.media` and, for each failure, the notification `media_server_failed` (new event). The timeout is per request (socket), not total.
- *Test*: a read-only request (`ping.view`, `/System/Info`, `/library/sections`) that does not start a scan; for Plex it reports nonexistent section ids.
- Interface: "Media server" tab in Settings, "Media server" tab in the export report, *Reduced FLAC* block in the profile and a fourth checkbox on the Export page.

### 14.10 Provider recognition

Extends §4.4.
- Each provider has editable hints: typical tags (for example Bandcamp's `COMMENT` with the store URL, the OTOTOY or Qobuz tags), file and folder name patterns, ZIP name. The default providers come with hints already filled in.
- At load time the provider is assigned automatically if the score exceeds a threshold and leads the runner-up by a margin. Otherwise it stays a suggestion. The reason is shown on the album ("tag COMMENT: bandcamp.com").

### 14.11 Automatic mode

An option per provider, off by default.
- When a new purchase (§14.6) is recognized with certainty (§14.10) as an automatic provider, a job processes it in a workspace of its own, separate from the user's: integrity, provider and Common pipelines, validation.
- If there are no errors (and no warnings, unless the provider allows warnings), it exports with the provider's default profile, verifies, runs the cleanup chosen for the provider (leave the originals where they are, or *Archive originals*; never delete) and sends a notification.
- It never overwrites: an occupied path (§14.3) stops the processing.
- If it stops, it touches nothing and notifies *Needs attention* with the reason. The purchase stays in the bell with that reason.
- The automatic workspace is discarded at the end. If the architecture allows only one workspace, automatic jobs stay queued until the user's one is closed.

#### Implementation decisions (phase 18)

- Migration 0020: `workspace.automatic`, `album.provider_reason`, `provider.auto` (JSON), `historyrun.automatic` and `auto_outcome`. These are simple column additions (no table rebuild). The hints stay in the JSON column `provider.hints`, now `{tags: [{key, regex}], file_regex, folder_regex, zip_regex}`; the old `path_regex`, `tag_key`, `tag_regex` are converted (at migration, on read and on import).
- Scoring (`core/providers.py`): each hint gives `weight × fraction` (tag 0.8 × share of tracks with the tag, file names and `tag_from_path` rules 0.5 × share, folder 0.4, ZIP 0.4) and the contributions combine as independent probabilities, `1 - Π(1 - c)`. Threshold 0.7 and margin 0.2 (settings `detect_threshold` and `detect_margin`, also in the settings export): a typical tag on all tracks passes alone, file names alone (0.5) do not, because patterns like `01 - Title` are common; 0.2 avoids assigning when two providers have nearly equal hints, and two identical scores never assign. `suggest` stays (best provider without a tie); `detect` adds the reason and the automatic assignment. The assignment reason is saved in `Album.provider_reason` and cleared when the user picks the provider. Assignment starts at the end of loading (`on_loaded` hook) only for albums without a provider; an unrecognized album stays a suggestion. `POST /api/providers/{id}/test-hints` tries the saved hints, or those still being edited, on the open workspace.
- Initial hints: Bandcamp `COMMENT` ~ `bandcamp\.com` and ZIP `^.+ - .+\.zip$`; OTOTOY names `^\d+_\d+_` and any tag with "ototoy"; HDtracks and Qobuz only any tag with the store name. Tags that are not known for certain are not invented.
- Workspace of the automatic mode: choice (b) with an addition. The app assumes a single `Workspace` everywhere (the routes, the job managers, `MUTATION_LOCK`, the overlay tables without a workspace filter, the ReplayGain cache): a second row would be fragile. The job therefore uses the same slot, with `Workspace.automatic = True`. `WorkspaceManager.current` (used by all routes) never returns it, so the user sees "no workspace open" and can neither read nor edit it; `current_any` is for code that must see any workspace (open, close, restore). On restart a leftover automatic workspace is discarded. While the job works, `open` answers 409 with a dedicated message and `DELETE /api/workspace` refuses. Queued jobs start only with no workspace and no export, folder check or Applica struttura running; while one is active (`AutoManager.is_active`) folder check and Applica struttura answer 409. A job that finds the slot busy (the user opened a workspace first) goes back to the head of the queue. Check and start are atomic: `core/jobslot.py` has a process lock (`JOB_SLOT`, reentrant) that is taken, only for the check plus the start, by opening a workspace, starting the export, folder check, *Apply structure* and the automatic job taking the slot (also before its export).
- *Archive originals* (§12.7): after the move, folders left empty are removed walking up to the workspace root, and also the root, but only if it is itself the folder of an archived album (the purchase opened as a workspace) and was left empty. A container such as `Acquisti` stays, like the source root, what lies above it and the folder that contains a ZIP. This applies to manual and automatic cleanup.
- Job (`core/automatic.py`, one thread with a queue): open, wait for loading, integrity (`corrupt`/`error` stop, `unverifiable` is a warning), provider assignment (all albums with the same provider, with the mode on; otherwise, if no album belongs to an automatic provider, the purchase is not automatic and is left without a message; if only some do or the providers differ, it stops), provider and Common pipeline applied with one changeset, validation (the pipeline checks after applying: errors stop, warnings stop unless permitted), export plan with all active destinations of the profile (blocking errors and already present paths, §14.3, stop; plan warnings count as warnings), export with the "skip" policy and verification, item check (errors, failed verification, skipped), cleanup `keep` or `archive` (`delete` cannot be saved: 422, and read from the DB it counts as "off"), notification, close. The job restores nothing if it stops after the export (written files stay; the source is not touched until cleanup has succeeded). The outcome is in memory (`AutoManager.outcome`), shown in the bell (`auto` of each purchase) and, as information, in `HistoryRun.automatic` / `auto_outcome` (also for stopped jobs, without files). Only purchases that are new after startup start a job: the pass that follows a restart sends the summary notification and nothing else, otherwise every purchase left with "Lascia" would be reprocessed and stopped by the occupied path.
- Notifications: events `auto_done` and `auto_attention` (*Needs attention*). During a job the export, cleanup and integrity notifications of the internal workspace are suspended (only one arrives). Job bar: an entry *Automatic mode* with the phase (`GET /api/automatic`, event `automatic.changed`).

### 14.12 Configuration backup

- Scheduled backup (daily, configurable time) and manual backup in `/config/backups`: a consistent copy of the SQLite database (backup API) plus the JSON export of the settings.
- Retention: the last N copies (default 7).
- Restoring the JSON goes through the settings import; restoring the database is a manual procedure documented in the README.

Implementation decisions (phase 19):

- A backup is a pair of files in `<config>/backups`: `flacflow-backup-AAAAMMGG-HHMMSS.db` (sqlite3 backup API, `journal_mode=DELETE` on the copy, `quick_check` verification) and `.json` (settings export). Written under a temporary name and `os.replace`; orphaned temporary files are deleted at the next backup. The listing considers only well-formed names; download and deletion accept only those names (no free paths, no symbolic links).
- Settings in the database (`app_setting`, no migration): `backup_enabled` (default true), `backup_time` (`03:30`), `backup_keep` (7, minimum 1), `backup_include_secrets` (false), plus the last outcome `backup_last`. They are part of the `general` section of the export/import, so they appear in the import preview.
- Scheduling: daemon thread `BackupManager` that every 30 s compares the last scheduled time with the last check; it fires once and follows time changes immediately. Container time zone (`TZ`). A backup missed because the container was off is not made up.
- Concurrency: a non-blocking `threading.Lock`; the backup does not use the job slot. A concurrent manual request answers 409.
- Errors: log, last outcome in the tab, and `backup_failed` notification.
- Notification and media server secrets are in the database (`config` JSON), so the database copy always contains them; the option concerns only the JSON, and the UI says so.
- API: `GET /api/backup`, `PUT /api/backup/settings`, `POST /api/backup/run`, `GET /api/backup/{name}/{db|json}`, `DELETE /api/backup/{name}`. UI: Settings › Backup tab.

Existing features not mentioned here stay as they are.

### 14.13 Reference folders

Decided on 2026-12-07. They allow comparing exports with files produced outside FlacFlow (previous workflow, other libraries) without mounting them in a folder where FlacFlow writes.
- Variable `FLACFLOW_REFERENCE_ROOTS` (comma-separated list like `FLACFLOW_EXPORT_ROOTS`; `:` is also accepted), empty by default; in the compose file the `/reference:ro` volume is commented out.
- FlacFlow never writes to the reference roots: no write feature accepts them as a destination. At startup a root that coincides or overlaps with `/source`, `/config`, the ZIP staging, the export roots or the archive roots is rejected (warning, root ignored), with the same path and inode check as §12.6.
- Compare: a third source, *References*, next to upload and export, with the same read-only browser and the same automatic matching. Formats as in §12.4-B (FLAC, MP3, Opus, M4A).
- Folder check (§14.4): it can also pick a folder in the reference roots.

## 15. Interface languages (v1.4)

Decided on 2026-12-07. The interface is available in Italian and English; the documentation is English only and quotes the English UI labels.

### 15.1 Choosing the language

- Default: the browser language (`navigator.languages`): Italian if the first supported match is `it`, English otherwise.
- Settings › General gets a *Language* selector (*Interface language*): *Automatic (browser)*, Italiano, English. The choice is stored in the browser (`localStorage`), so each device can differ; it is not part of the settings export.
- The `<html lang>` attribute, number and date formatting (`Intl`) follow the active language.

### 15.2 Frontend

- Every user-visible string moves to message catalogs (`frontend/src/i18n/it.ts`, `en.ts`) with typed keys: a missing key in either catalog is a TypeScript error. Plurals and interpolation are supported (`Intl.PluralRules`). A small in-house helper is enough (no runtime fetching of catalogs; both are bundled).
- The Italian catalog keeps today's wording and the glossary in docs/UX_REVIEW.md. The English catalog follows an English glossary added next to it (same concepts: Undo / Redo / Stop / Remove / Delete / Forget / Discard / Revert to original / Defaults…).
- Strings the backend sends are rendered through the catalogs (§15.3); free text the backend cannot classify is shown as is.

### 15.3 Backend messages

- Every message produced for the user (HTTP errors, validation and plan errors and warnings, rule results and check reasons, destination and folder check results, job progress labels, reports, history labels, notification titles and bodies) gets a stable code and parameters: `{"code": "export.path_exists", "params": {"path": "…"}, "message": "<text in the request language>"}`.
- The request language comes from an `X-FlacFlow-Lang` header the frontend always sends (`it` or `en`), else `Accept-Language`, else the default language setting. `message` is rendered on the server with the backend catalogs (`backend/flacflow/i18n/it.py`, `en.py`), so clients that ignore `code` still get a readable text.
- Persisted results (export runs, cleanup and restructure reports, folder check reports, history, purchases, automatic mode outcomes) store codes and parameters, never rendered text, so they display in the viewer's language. Rows written by earlier versions keep their Italian text and are shown as is.
- Notifications (ntfy, Gotify, webhook) have no browser: they use a "Notification language" setting (default Italian, stored in the database and included in the settings export). Webhook payloads also carry `code` and `params`.
- Downloaded file names (reports, backups) stay language neutral (`flacflow-folder-check-YYYY-MM-DD.json`).
- Tag names, template variables, rule identifiers, log messages and API field names are not translated.

### 15.4 Built-in data

- Seeded names that users can edit (built-in providers, the Common pipeline, the default export and encoder profiles) keep their current names; they are data, not UI. Only their descriptions shown in the UI come from the catalogs.

### 15.5 Quality checks

- A test fails when the two catalogs (frontend or backend) do not have the same keys, or when a placeholder used in one is missing in the other.
- A static check fails on Italian or English literal strings left in JSX text and in `HTTPException` details outside the catalogs (with an allow-list for code-like values).
- The end-to-end browser pass runs in both languages at 1024 and 1440 px; English strings are usually longer, so layout must hold.

### 15.6 Documentation

- README and docs quote the English UI labels; the Italian labels are no longer mentioned, except in docs/UX_REVIEW.md, which keeps the Italian glossary next to the English one.

### Implementation decisions (phase 20)

- 20a, frontend catalogs. `frontend/src/i18n/it.ts` is the source of truth (it keeps today's Italian wording and types the keys), `en.ts` must have the same keys and placeholders. Keys are flat, `area.name`, with `{placeholder}` interpolation and plural objects (`one` / `other`). Components read them through `useT()` (and `tNow()` outside React); backend enum values go through `t.dyn(prefix, value)`. The language lives in a small store (`localStorage` key `flacflow.lang`, choice `auto` / `it` / `en`), and switching it re-renders everything without a reload.
- 20b, backend messages. Every user-facing backend text is a code plus parameters, built with `Msg(code, **params)` and rendered with `backend/flacflow/i18n/it.py` or `en.py`. Responses carry `{code, params, message}`; the request language comes from the `X-FlacFlow-Lang` header. The browser's `EventSource` cannot send headers, so the SSE stream takes the same value as a `lang` query parameter (`/api/events?lang=en`). `join` and `raw` are two built-in codes (a list of messages with a separator, and untranslatable text such as tool output).
- MsgText storage. Persisted results (export runs and items, cleanup and restructure reports, folder check reports, history labels, changeset labels, purchases and automatic outcomes) store `{code, params}` as JSON, never the rendered text. The frontend renders a message from its own catalog (keys `be.<code>`, mirrored from the backend catalogs) so a stored row follows the viewer's language, and falls back to the server's `message`, then to the code. Rows written before phase 20 hold plain Italian text and are shown unchanged (`MsgText` is `Msg | string`). Behaviour is decided on codes, never on wording.
- Notification language. A single setting (`notification_language`, default Italian, edited in Settings › Notifications, included in the settings export) decides the title and body of ntfy, Gotify and webhook messages; webhook payloads also carry `code` and `params`. It is independent of the interface language.
- 20c, checks and end-to-end pass. Parity of the catalogs (keys and placeholders), unused keys and literal strings left in JSX run in `npm run check:i18n` (also the `prebuild` step); the backend has the equivalent tests (`test_i18n_message_codes.py`) and a scan for literal `HTTPException` details. The browser pass ran in both languages at 1024 and 1440 px against real flows (provider reasons, plan errors, reports, folder check, compare, apply structure, cleanup, history, automatic mode, notifications to a local webhook, media server test, backup, settings import) and scanned the English DOM for Italian words. It found message objects passed where text was expected (test results of media servers and notifications, the template check of Apply structure, skip reasons, the compare session message) and the rule type label taken from the backend in the pipeline test; the API types now declare these fields as `MsgText` so the compiler flags the same mistake.

## 16. Post-v1.4 adjustments

### 16.1 Missing STREAMINFO MD5

- Problem. FLACs from Qobuz often carry an all-zero STREAMINFO MD5. The integrity check calls them unverifiable, the export plan raised the warning `plan.unverifiable_n`, automatic mode stopped on any plan warning, and the FLAC writer copied the frames, so the exports kept the zero MD5.
- Option. `fill_md5` in the `flac` profile config (and in `flac_lite`), default true. It lives in the JSON blob of the profile, so existing profiles read as true without a migration. The only schema change is `exportrun.md5_filled` (migration 0021), a counter for the run report.
- Writer. `write_flac(..., fill_md5=True)` checks the source MD5. If it is zero, `flac -8 --verify` re-encodes the source into the temp file (bit depth, rate and channels unchanged). Then `decoded_pcm_md5` hashes the decoded source (`flac -d -c --force-raw-format --endian=little --sign=signed`, which is the definition of the FLAC MD5: signed little-endian, interleaved, `ceil(bps/8)` bytes per sample) and the result must equal the MD5 the new file carries and the hash of its own decoded PCM. A mismatch raises `Md5FillError`: the item fails, the temp file is removed and nothing is published. Tags and pictures are written afterwards by `rewrite_metadata`, then the atomic rename. Sources with an MD5 and forced tracks are copied as before.
- Reduced FLAC. Files that pass through `write_flac` get the same treatment. Re-encoded ones already get an MD5 from the encoder.
- Verification. `verify_flac` receives the computed MD5 and compares it with the output's MD5 (and `flac -t` checks the audio against it). Without a fill, a zero source MD5 still falls back to comparing decoded PCM.
- Plan and automatic mode. The plan has a new `notes` list (informational lines). The missing MD5 becomes a note (`plan.md5_fill_n` when it will be computed, `plan.md5_missing_n` when not). Plan warnings keep their meaning, so automatic mode still stops on real warnings only. The warning `auto.no_md5` is gone.
- Source status. The integrity status stays `unverifiable`: it describes the source.
- Duplicates. The destination check cannot search by MD5 for tracks without it. The album entry carries `md5_missing` and `md5_total`; the export preview adds a note saying the search is not possible (all tracks) or partial. There is deliberately no album badge: it would appear on every album of an all-Qobuz library. `album()` and the album list ignore entries that only have this information.
- Run report. `md5_filled` counts the tracks whose MD5 was computed; each such item has the message `export.md5_filled`.

### 16.2 JPEG quality field

- The quality is used only when a cover is re-encoded: `cover_mode` is `max` (resized covers), or `cover_jpg` is on and the source cover is not a JPEG.
- The field is disabled when `cover_mode` is `source` and `cover_jpg` is off. A help line under the cover row states the rule in both languages. The three-column row keeps its layout; the help line sits outside the grid.

## 17. v1.5 roadmap

Decided on 2026-12-08, in priority order. All of it follows §1 (originals never modified, preview before applying, nothing overwritten without confirmation) and §14 (no memory between purchases). The guiding UX rule for this round: one obvious path through Workspace, Export and Cleanup; new options default to the behaviour most users want and stay out of the way otherwise.

### 17.1 Grid "Tools" button renamed

The tag grid toolbar button "Tools" becomes "Actions" (Italian "Azioni"), so it no longer clashes with the Tools menu.

### 17.2 Other lossless and DSD sources

- A workspace accepts ALAC (`.m4a` with the ALAC codec), WAV, AIFF/AIF, and DSD (`.dsf`, `.dff`) next to FLAC. On load each one is converted into a FLAC in the staging area (the same place used for ZIPs, §13.2); the originals are never touched and cleanup (keep, archive, delete) acts on them as for FLAC.
- Tags are mapped to Vorbis comments: MP4 atoms (reverse of the export mapping), ID3 chunks in WAV/AIFF/DSF, RIFF INFO when there is nothing else. Embedded covers come along.
- PCM sources are converted losslessly (`flac -8`, bit depth and rate kept, 32-bit integer and float sources reduced to 24-bit with a visible note). The converted FLAC is checked against the decoded source PCM (same MD5 rule as §16.1).
- DSD is converted to PCM with ffmpeg at 24 bit and a selectable rate (default 88.2 kHz for DSD64, 176.4 kHz for DSD128 and above; low-pass as ffmpeg applies). This is a transform, not lossless: the album shows a "converted from DSD" badge and the export manifest records it.
- The album list shows the source format ("ALAC", "WAV", "DSD64"). Rules, integrity (checks the converted FLAC and the decode of the original), analysis and export work unchanged on the converted files.
- The conversion is a background job with progress, cancellable; the workspace opens when it is done.

#### Implementation decisions (phase 21a)

- Identity and mapping: `Track.rel_path` stays the original file (`Album/01.wav`). The converted FLAC lives in staging at `<staging>/<workspace>-<random>/<rel path>.flac` (the extension is appended, so `01.wav` and `01.aiff` never collide). Migration 0022 adds `track.src_format` (`NULL` for a FLAC; ALAC, WAV, AIFF, DSD64...), `track.staged_path` and `track.conversion` (JSON: kind, rates, bit depth, note). `core/sources` keeps an in-memory map original identity to staged FLAC (rebuilt at startup from the tracks), so every reader (`resolve_source`) gets the FLAC, while `resolve_original` and the cleanup paths use the file the user owns. `Track.size` and `mtime_ns` are those of the staged FLAC, so the integrity cache and the export checks work unchanged. A folder workspace with conversions stores `workspace.staging_dir` like a ZIP one (removal on close, on cleanup when no track is left, orphans purged at startup).
- Conversion (`core/convert.py`): runs inside the load job, after the scan and before the tag read (stage `converting`). Files are probed with `ffprobe` (AAC in `.m4a`, compressed codecs in WAV/AIFF and unreadable files give a warning and the track is not loaded), the free space is checked on the estimated size plus `FLACFLOW_ZIP_FREE_MARGIN`, then `max_encoders` files at a time go through `ffmpeg` (raw PCM on stdout) piped into `flac -8`. The MD5 of the PCM that was fed to `flac` must equal the STREAMINFO MD5 and the MD5 of the decoded FLAC (the byte layout of 16.1). Bit depth is 16 up to 16 bit, otherwise 24; 32-bit integer and float sources become 24 bit with `note: bit24`. DSD gets `-ar 88200` or `176400` (setting `dsd_rate`: `auto`, `88.2`, `176.4`) and 24 bit; the check is the decode plus the duration within 0.1 s (this check applies to PCM too).
- Tags: `atoms_to_tags` for MP4, mutagen ID3 frames for WAV, AIFF and DSF, ffprobe container tags (RIFF INFO, DFF) when there are no ID3 tags. `TRACKNUMBER=n/t` and `DISCNUMBER=n/t` are split into number and `TRACKTOTAL` / `DISCTOTAL`; keys that are not valid Vorbis names (such as `©too`) are dropped. Covers become FLAC pictures.
- Integrity: after `flac -t` of the staged FLAC, `ffmpeg -v error -i original -f null -` must be silent, otherwise the track is `corrupt` ("the original does not decode"). A forced re-run is needed to see a change of the original, because the cache key is the staged file.
- Cleanup: the plan already worked on `Track.rel_path`, so it targets the originals; the "whole folder" test now counts every source format (`.flac .wav .aiff .aif .dsf .dff .m4a`). Forgetting a track deletes its staged FLAC; the staging directory goes when no track is left. `cleanup.py` is still the only module that writes to `/source`.
- Album view: `source_formats`, `converted_from_dsd` and `notes` in the album summary; `src_format` in the track view. Manifest: `source.format`, `source.conversion` and `source.dsd_rate_hz` appear only when some track was converted. Purchases and the folder browser count these formats (an `.m4a` only if it is ALAC).
- Out of scope here: formats inside ZIP archives (the ZIP import still extracts FLACs only), DSD formats other than `.dsf` / `.dff`, `.aifc`, and ALAC as an export destination (17.8).

### 17.3 Listening in the browser

- A play button on each track row (and in the selection panel) streams the source through `GET /api/tracks/{id}/audio` with HTTP range support. FLAC is served as is (browsers play it); for sources browsers cannot play (DSD before conversion is never served, so in practice none) the server transcodes to FLAC on the fly.
- One small player bar at the bottom of the page: play/pause, seek, current track, next/previous within the album. It survives navigation between workspace pages and stops when the workspace closes.
- The spectrogram dialog gets a play button synchronised with a cursor on the image.

#### Implementation decisions (phase 21b)

- Endpoint: `GET /api/tracks/{id}/audio` (in `analysis_routes.py`, next to the spectrogram) resolves the track with `sources.resolve_source` (the staged FLAC for converted sources and ZIP members, same path safety as the other readers; an unsafe or missing file is a 404 `track.source_unavailable`) and returns Starlette's `FileResponse` with `audio/flac`, `Accept-Ranges`, `ETag`/`Last-Modified` and `Cache-Control: private, max-age=600` (the originals never change; staged copies are per workspace). Ranges: `bytes=a-b`, `a-` and `-n` give 206 with `Content-Range`; a range that is malformed, reversed (`20-10`) or starts at or after the end answers 416 with `Content-Range: bytes */size` (Starlette would answer 400 for the reversed case, a small guard makes it 416). Read only, no write anywhere. It is a GET, so the CSRF header (`X-FlacFlow`) is not needed and `<audio src>` works; the Host check applies as for every request. Only FLAC reaches it (every other format is converted on load), so the on-the-fly transcoding mentioned above is not needed.
- One player, `components/Player.tsx`: a provider above the router outlet (in `Layout`) owns a single `Audio` element, so playback survives navigation. Two contexts: the state (current track, playing, queue position, actions), which rows and buttons use, and the clock (time, duration, updated by `timeupdate`), which only the bar and the spectrogram dialog read, so rows do not re-render every 250 ms. The queue is the tracks of the album of the track played, in the order of the loaded tracks; the end of a track moves to the next, *Previous* restarts the track after 3 s. It closes when the workspace query is no longer `loaded` or its id changes, and on a read error (an error toast only when the workspace is still the same).
- Bar: fixed at the bottom, 48 px, `--player-h` on the root while visible; the page, the toasts, the save bar and the side drawer use it to stay clear. `Space` toggles playback when the focus is not in a field, a button, a link or a menu; added to the shortcut sheet.
- Play buttons: a small icon button before the file name (album name in the all-tracks view) in the identity cell, which keeps the row height, in the side panel next to *Spectrogram* with one track selected, and in the spectrogram dialog. The cursor is an SVG line updated by `requestAnimationFrame` from the audio clock (no re-render per frame); clicking the image maps the x position into the plot box to a time, seeks (and plays) that track.

### 17.4 Functions in templates

- Pipe functions after a variable, chainable: `{artist|upper}`, `{artist|lower}`, `{artist|title}`, `{artist|left:1}` (first N characters, for A-Z folders), `{album|right:4}`, `{title|replace:old:new}`, `{title|regex:pattern:replacement}`, `{track|pad:3}`, `{artist|initial}` (first letter after stripping leading articles "The", "A", "Il", "La"…, digits become "0-9"), `{genre|first}` (first value of a multi-value tag), `{artist|default:Unknown}`.
- The existing fallback `{albumartist|artist}` keeps working: a pipe segment that is a known function name is a function, anything else is a fallback variable. Function names win; a tag that happens to share a function name can be reached with `{tag:name}`.
- Live preview, validation errors and the template help list every function with an example.

#### Implementation decisions (phase 21b)

- Header grammar: a variable header is split on unescaped `|` into segments, each on unescaped `:` into a name and arguments. The first segment is always a variable (`{track:02}` keeps its numeric width; `{tag:name}` is the variable `name`). Later segments: a known function name (case-insensitive) is a function and must have exactly its number of arguments, anything else is a fallback variable (a trailing `:NN` on the last one is still the old numeric width, so `{a|b:02}` is unchanged; any other `:` form is the existing "invalid format" error). A typo such as `{a|lefft:1}` is therefore read as the old form (variable `lefft` plus width 1), as before; the live preview shows the result.
- Evaluation is a pipeline over the list of values: a variable segment supplies its values only while the value so far is empty (the old fallback), a function transforms the value. Every function except `first` works on the values joined with `, `; `first` takes the first value (so it should come first in the chain). `default` fills an empty value; unknown variables are reported only if the final value is empty. Functions also work in conditions (`{artist|left:1?x}`) and in `tag_set` templates. They run before the path sanitization, which still applies to each final segment (a function cannot create path segments: a `/` it produces becomes `-`).
- Escapes: a backslash before `\ : | } { ? ` is removed, so arguments can contain them (and `?` and `{` `}` for regular expressions); a backslash before any other character is kept (`\d`). The scan for the end of the header skips escaped characters.
- Arguments are validated at parse time (and so by every validation endpoint and the live preview): argument count, integers (`left`/`right` 1-255, `pad` 1-20), non-empty search text for `replace` and `regex`, regular expression that compiles (at most 200 characters, replacement group references within the groups of the pattern). Codes `template.fn_args`, `template.fn_arg_int`, `template.fn_empty_arg`, `template.regex_invalid`, `template.regex_too_long`, in Italian and English.
- `initial`: strips one leading article (`The`, `A`, `An`, `Il`, `Lo`, `La`, `I`, `Gli`, `Le`, `L'`, `Un`, `Una`, `Uno`, list `INITIAL_ARTICLES` in `core/template.py`; a word article needs a space after it, and it is kept when nothing would remain), skips leading punctuation, returns `0-9` for a digit, the unaccented capital for a Latin letter and the character itself for any other script. `title` capitalizes each word and lowercases the rest, keeping apostrophes inside a word.
- UI: a collapsed "Functions" list with an example for each, under the template field in Settings › Export, Apply structure and Test template.

### 17.5 Sort tags and compilations

- New rule `sort_tags`: fills `ARTISTSORT` and `ALBUMARTISTSORT` when missing ("The Beatles" → "Beatles, The"; configurable article list, default English and Italian articles), never overwrites existing values, optional for `COMPOSERSORT`.
- New rule `compilation`: when the tracks of an album have different artists and no album artist, set `ALBUMARTIST` to a configurable value (default "Various Artists") and `COMPILATION=1`; when `COMPILATION=1` exists, make sure `ALBUMARTIST` is set.
- Both are added, enabled, to the Comune pipeline of new installations; for existing ones they are offered once as a suggestion in Settings › Providers (not forced).
- Templates get `{compilation}` (true/false) for paths like `{compilation?Compilations/}`.

#### Implementation decisions (phase 21c)

- Rules (`core/rules/sort_tags.py`, `compilation.py`): pure, `compilation` is album level like `compute_totals` (it sees every `TrackState`). `sort_tags`: the default articles are `The, A, An, Il, Lo, La, Gli, Le, L'`; `I` is left out on purpose (`I Am Kloot`). A word article must be followed by whitespace and something must remain; an article ending in an apostrophe (`'`, typographic `’`) is glued (`L'Amour` becomes `Amour, L'`). The article keeps the typed case. A sort tag is written only if at least one value changed (no copy of `ARTIST` into `ARTISTSORT` for `Radiohead`), existing non-empty sort tags are never touched, multi-value tags go value by value, `COMPOSERSORT` is a parameter. `compilation`: artist identity is the first `ARTIST` value without a `feat.`/`ft.`/`featuring` tail, case and spaces folded; the "no ALBUMARTIST" test needs every track to lack it, and an explicit `COMPILATION=0` on any track stops the rule. With `COMPILATION=1` present the other tracks get the most frequent existing `ALBUMARTIST` (else the parameter) and `COMPILATION=1` if the tag was empty.
- Seeding: new installations get `compilation` before `tag_whitelist` (so it still sees `COMPILATION`) and `sort_tags` after it; the seeded whitelist is `REQUIRED_TAGS` plus `ALBUMARTISTSORT, ARTISTSORT, COMPILATION` (`check_required` keeps the old list). `seed_providers` also marks the suggestion as handled. No migration: the flag is the app setting `suggest_sort_compilation_dismissed`. `GET /api/providers` returns `rule_suggestion` (the missing types among `sort_tags`, `compilation`, empty once dismissed); `POST /api/pipeline/suggestion/add` inserts the missing ones, enabled and with default parameters, right after the last `tag_whitelist` (else before the first `check_*`, else at the end) and renumbers the positions; `POST /api/pipeline/suggestion/dismiss` only sets the flag. Both mark the suggestion as handled. The UI card is shown at the top of the Common pipeline.
- `{compilation}`: a derived variable, `1` when the effective `COMPILATION` first value is `1`, `true` or `yes` (any case), empty otherwise; it does not look at what the rule would do.

### 17.6 Dynamic range and true peak

- The spectral analysis job also computes, per track and per album: DR value (DR Meter method: RMS of the loudest 20% of 3-second blocks against the second-highest peak), true peak (dBTP, 4x oversampling via ffmpeg `ebur128=peak=true`), and the number of clipped samples (consecutive full-scale samples).
- The Analysis column shows DR next to the verdict; the album card shows album DR and the worst true peak. Warnings: true peak above 0 dBTP, clipping above a small threshold. They are information, not blocking.

#### Implementation decisions (phase 21c)

- `core/dynamics.py`. One full decode per track (`ffmpeg ... -f s32le`, native rate, no dither) read in chunks into `LevelMeter`, which keeps per 3 s block and channel only the mean square and the peak (memory does not depend on the length). DR follows the stated method: `rms = sqrt(2 * mean(x^2))`, top `max(1, floor(0.2 * blocks))` blocks by RMS, `RMS_top = sqrt(mean(rms_top^2))`, `P2` the second highest block peak (the highest when there is a single block), per channel `20 log10(P2 / RMS_top)`, track DR = mean over the non-silent channels rounded half up. A shorter tail does not count for DR unless it is the only block; peaks and clipping always cover the whole track. Note: with the `sqrt(2)` factor a sine has DR 0 at any level (peak equals meter RMS); the "about 3 dB" of the brief would hold for the plain RMS, so the tests derive their expectations from the method as written (sine 0, steady Gaussian noise 9 to 12, dynamic signal above compressed above brickwalled).
- True peak: the same ffmpeg process has a second branch `asplit`, `ebur128=peak=true:framelog=quiet`, and the summary on stderr gives the dBTP (one decimal, BS.1770 tolerance of about 0.5 dB; for a fs/4 sine it reads 0.6 dB above the theoretical value). It is taken instead of a numpy estimate because heavily clipped material has thousands of equal candidate samples and an estimate evaluated only around the largest ones misses overshoots (about 1 dB on a hard-clipped noise test). `LevelMeter` keeps its own estimate (4x windowed sinc around the 256 largest samples per block) for in-memory use and as the fallback when ffmpeg prints no summary. The stored value is never below the exact sample peak.
- Clipping: a run is at least 3 consecutive samples with `|x| >= (2^(bits-1) - 1)` of the nominal bit depth in the s32 domain, counted once per run and channel (the run state is carried across chunks).
- Timing on a 5-minute 24/96 stereo FLAC (75 MB), Apple M-series: the full pass with `ebur128` 1.9 s (0.85 s for the numpy part alone), the five-window spectral analysis 0.2 s, so about 2.1 s per such track instead of 0.2 s. Memory stays at a few blocks (about 20 MB). The levels pass runs inside the same job, process gate slot and cancel handling as the windows. In-memory injection of a window decoder (tests) skips the levels pass unless asked.
- Storage: `analysis_data.levels = {dr, dr_channels, blocks, peak_db, true_peak_db, clipped_runs}`, `version` 2. Old entries (version 1) have no `levels`: the UI shows `DR —` and the album aggregates ignore them; the cache key is unchanged, but an entry whose `version` is below 2 no longer counts as a valid cache, so the next plain run (or a forced one) recomputes it once. Album: `analysis.levels = {dr, dr_tracks, worst_tp_db, tp_over_tracks, clip_tracks, worst_clip_runs}`.
- Warnings (`core/quality.py`) come out as album findings (keys `true_peak`, `clipping`, `cover_small`, `cover_not_square`, tier note; DESIGN 18.9) but are added in `album_extras`, not by a rule, so the automatic mode (which counts only pipeline checks) is not affected. True peak above 0 dBTP: one line with the number of tracks and the highest value; clipping: more than 10 runs in a track.
- UI: `DR n` after the cutoff in the Analysis cell, a warning icon and the details (DR, true peak, runs, what DR means) in the cell and column tooltips; album card: neutral `DR n` badge and a true peak badge (warning tone above 0).

### 17.7 Cover checks and cropping

- Validation warning when the front cover is smaller than a minimum side (default 500 px) or not square (ratio outside 0.98-1.02), configurable in Settings › General.
- In the cover editor: crop to square (centre, with a draggable square selection) and the existing resize; the result becomes a new cover in the overlay (undoable), the original picture is untouched.

#### Implementation decisions (phase 21c)

- Setting `cover_min_side` (Settings › General, default 500, 0 = off, 0 to 10000; part of the settings file). The check looks at each track's front cover (type 3, else the first picture), once per distinct picture of the album, using the width and height of the `Picture` row. Warnings `cover.warn_small` and `cover.warn_not_square` (ratio outside 0.98-1.02) are the findings `cover_small` (action: review `cover`) and `cover_not_square` (action: apply `POST /api/tracks/pictures/crop {track_ids, hash}`). Covers that are only a file in the folder are not checked.
- `POST /api/tracks/pictures/crop` `{track_ids, hash?, x?, y?, size?, resize?, whole_album?}` (x, y and size go together; none = largest centred square; `hash` none = each track's front cover). `covers.crop_pictures` reads the blob, applies EXIF orientation, crops, optionally scales down with Lanczos (`resize` between 16 px and the square, never up), keeps the format (JPEG quality 95, PNG optimized), stores the result as a new blob through `ingest_image` and replaces every reference to the old picture on the tracks, keeping type and description: one `pictures` changeset labelled "Crop cover" (so the normal undo and redo apply). The original blob, the `Picture` row and the source file are untouched; an unchanged result (already square, same bytes) is not recorded and the request answers 400 `cover.no_front`.
- UI: `CropDialog` (selection with pointer capture, clamped inside the image; arrow keys 1% of the short side, Shift 10%, `+`/`-` resize around the centre; a range input for the side; an optional output size). Opened from the *Crop* button of each cover in the side panel; the *Crop to square* chip next to the warning works without the dialog.

### 17.8 ALAC destination

- The third destination (§13.11) gets a third codec, ALAC (`.m4a`, lossless, bit depth and rate kept by default, optional limits like Reduced FLAC). Tags, cover, ReplayGain and verification as for AAC; verification compares decoded PCM with the source.

#### Implementation decisions (phase 21d)

- Codec `alac` in `OpusConfig` (`opus.codec`), plus `limit_rate` and `limit_depth` (both off: depth and rate are kept). No migration: the JSON blob of the profile is read with defaults, so existing profiles do not change (migration 0023 only adds `exportrun.hook_report`, see 17.10). For ALAC `mode` and `bitrate` are ignored and not validated. Extension `.m4a`, label *ALAC*; where only a path is known (history, run report) the label is read from the MP4 codec of the file (`profiles._is_alac`), otherwise *AAC*.
- Encoder: `ffmpeg -c:a alac` through `lossy_encoder.alac_ffmpeg_args`. Within the limits there is no filter: 16 bit goes in as `s16p`, deeper sources as `s32p` with `-bits_per_raw_sample 24`. With a limit the decision is `flac_lite.decide` itself (88.2/176.4 → 44.1, 96/192 → 48, more than 16 bit → 16 with triangular dither, a resampled file of at most 16 bit stays 16, deeper becomes 24), applied with `aresample` (soxr when built in). Channels are kept (no downmix). The preview adds the same *resampled or reduced* warning as Reduced FLAC.
- Tags, `covr` and ReplayGain are exactly those of AAC (`build_mp4_atoms`, `----:com.apple.iTunes:replaygain_*`).
- Verification `verify.verify_alac`: the output must be ALAC; without a limit that applies, the PCM that ffmpeg decodes as 32-bit little-endian samples (the same bytes for FLAC and ALAC whatever the depth: samples are left-aligned) must hash like the source's; with a limit, rate, depth, channels and duration (0.1 s) as for Reduced FLAC. A forced (corrupt) source is decoded leniently. Then the MP4 atoms and the cover, with the code of `verify_lossy` (`_verify_mp4_meta`).
- Compare (12.4-B): new format `alac` (an `.m4a` whose codec is ALAC; `detect_format`). The reference is compared with FlacFlow's ALAC written with the destination's cover and ReplayGain options (the limits only when the profile's codec is ALAC). The exact test is the decoded 32-bit PCM of both files (`audio.pcm_equal`): when it is identical the verdict has no audio cause and is `equivalent` (or `metadata_differences`); otherwise `audio_differences` with the cause *decoded PCM differs* and the usual fidelity metrics. Rows: rate, depth, channels (critical), duration, size.
- UI: the codec selector has *ALAC (.m4a, lossless)*; with it the mode and bitrate fields disappear and the two limit checkboxes of Reduced FLAC appear.

### 17.9 Checksum files

- FLAC destination option (off by default): write a checksum file per album folder, choosing `.ffp` (FLAC fingerprint: the STREAMINFO MD5 per file, the format used by archivists) and/or `.md5` (MD5 of each whole file). Also available for Reduced FLAC. Folder check (§14.4) verifies these files when present.

#### Implementation decisions (phase 21d)

- Option `checksums` (`none` | `ffp` | `md5` | `both`, default `none`) in the JSON blobs of `flac` and `flac_lite` (`core/export/checksums.py`). The file is named after the album folder, `<album folder name>.ffp` / `.md5`, in that folder (the common folder of the tracks, so a multi-disc album gets one file and names such as `Disc 1/01. T.flac`); with no common folder the plan reports an error like for playlists. Two destinations that write into the same folder: the first keeps the plain name, the others `<name> (<label>).ffp`.
- Content: `.ffp` = `relative/name.flac:<32 hex>` (STREAMINFO MD5 read from the file as it is on disk; when the file has none, a forced or unfilled source, the MD5 of its decoded PCM is computed, which is what STREAMINFO defines); `.md5` = `<32 hex>␣␣relative/name` (md5sum format). Only the audio files of the folder, sorted by natural order, UTF-8, LF, final newline. Covers, extras and the manifest are not listed.
- It is a plan element (`plan.checksums`, in the token and the errors/existing counts), an `ExportItem` of kind `checksum` and a history file of kind `checksum`. As for playlists it is written after the manifests, only when every track of the folder is verified (or was already there), atomically, and re-read when verification is on; conflict policy is that of the other album files. Like the playlist, it is not listed inside `flacflow.json`.
- Folder check (14.4): every `.ffp` / `.md5` found is verified line by line (names relative to the file's folder, no absolute paths or `..`): `.ffp` against the STREAMINFO MD5, `.md5` against the whole file. Missing files, mismatches, an unreadable or empty file are listed per checksum file (`report.checksums`, `totals.checksum_problems`), count as problems and in the `audit_problems` notification.
- Apply structure (14.7): `.ffp` / `.md5` are linked files (kind `checksum`): they follow the album and are rewritten with the new relative names (`rewrite_checksum`: comments and unparsable lines kept, BOM kept). The file's own name is kept.

### 17.10 Command after export

- Scripts live in `/config/hooks/` and must be executable; they are put there on the host by the administrator. The UI never accepts a command line: it only lists the scripts found there and lets the user enable one, choose which destinations trigger it and set a timeout (default 300 s).
- The script runs after a successful export, without a shell, with the working directory set to the destination root, and receives environment variables: `FLACFLOW_EVENT=export_done`, `FLACFLOW_RUN_ID`, `FLACFLOW_PROFILE`, `FLACFLOW_DESTINATIONS`, and a JSON file path `FLACFLOW_RESULT` describing every album folder and file written. Output (last 4 KB) and exit code go into the run report; a failure is a warning and a notification, never a failed export.
- Same mechanism, same scripts directory, for automatic mode (§14.11) runs.

#### Implementation decisions (phase 21d)

- Settings: AppSetting `hooks`, a list of `{script, enabled, destinations, timeout, automatic}` (`core/hooks.py`; the model forbids extra fields and is strict, so `command`, `path`, `args`, `env` or `"enabled": "yes"` are rejected with 422). API `GET/PUT /api/hooks`: it lists the scripts and saves that list; a script can only be *enabled* when it is currently in the folder. The settings file carries the same list (`hooks`, no secrets); on import an enabled entry whose script is not in this installation's folder is kept **disabled** with a warning. UI: Settings tab *After export* (it: *Dopo l'export*), which holds the Media server cards and the Command after export section (the tab keeps its id `media`).
- Folder: `<config>/hooks`, created by `Settings.ensure_dirs` and by the entrypoint (owned by PUID:PGID; `<config>/tmp` too). Usable = a regular file (`lstat`, so never a link or a folder), executable, directly in the folder, name matching `^[A-Za-z0-9._-]+$`. It is checked again right before running.
- Trigger: `ExportManager._scripts_hook(run_id)` right after the media hook, only for a run that ended `done`, with the run's `automatic` flag (the workspace's `automatic`, set by the automatic mode). `HookRunner.trigger` starts one background thread that runs the hooks one after the other in the listed order, so a slow script never delays or fails the export. A hook runs when the run wrote at least one file for one of its destinations (and, for an automatic run, when `automatic` is on).
- Execution: `subprocess.Popen([script_path])` (no shell, no arguments), `cwd` = base path of the first triggering destination, `start_new_session=True` (own process group), stdout and stderr merged into a pipe of which only the last 4096 bytes are kept, environment limited to `PATH`, `HOME`, `LANG` of the app plus `FLACFLOW_EVENT=export_done`, `FLACFLOW_RUN_ID`, `FLACFLOW_PROFILE`, `FLACFLOW_DESTINATIONS` (written destinations, comma separated), `FLACFLOW_AUTOMATIC` (`0`/`1`), `FLACFLOW_RESULT`. On timeout (default 300 s, 1-3600) the whole process group gets `SIGKILL`. A script that daemonizes keeps running after it exits; we do not wait for its pipe more than 2 s. The app never runs hooks as root: with `euid == 0` (`hooks.current_euid`) nothing starts and the outcome is `refused`; the settings view shows a warning (`refused`).
- `FLACFLOW_RESULT` is `<config>/tmp/hook-XXXX/result.json` (folder mode 0700, removed when the script ends, leftovers purged at startup). Schema 1: `{schema, event, run_id, profile, automatic, started_at, finished_at, destinations: [{id, label, base_path, albums: [{album_id, name, folder, folder_absolute, files: [{kind, path, absolute, status}]}]}]}`; only files written in this run (`written`/`verified`), `path` relative to `base_path`.
- Report: migration 0023 adds `exportrun.hook_report` (`{hooks: [{script, status, exit_code, duration, output, truncated, message}], at}`; status `ok | failed | timeout | refused | missing | error`). SSE `export.hooks`, a card next to the media server one in the run report. Anything but `ok` is a warning in the report and a `hook_failed` notification (new event, in the notifications list); the run keeps its `done` status.

### 17.11 UX review

After the features above, an Opus UX review of the whole flow (open, edit, export, cleanup, tools, settings) in both languages, with the fixes it finds that keep the path short.

## 18. Post-v1.5

### 18.1 Lyrics

Lyrics from LRCLIB (https://lrclib.net, free, no API key), fetched on demand and exported as `.lrc` files.

- **Not a pipeline rule.** Rules stay deterministic (the plan digest and the apply step never depend on the network). Fetching is a workspace action with its own background job.
- **Client** (`core/lyrics.py`, `urllib`, no new dependency): `GET /api/get` with artist, title, album and duration; on 404 `GET /api/search` and the candidate whose duration is within ±2 s of the track, preferring `syncedLyrics`, then the same album (casefold). `User-Agent: FlacFlow/<version>` only. Timeout 10 s. Base URL from `FLACFLOW_LRCLIB_URL` (setting `lrclib_url`, default `https://lrclib.net`) so the tests use a local stub. Results: `found | instrumental | not_found | error`; a small in-process LRU cache keyed by (artist, title, album, duration); errors are not cached. A duration under half a second is treated as unknown (no `get`, the search takes any duration).
- **Job** (`core/lyrics_job.py`): one thread, sequential requests, cancellable, SSE `lyrics.progress` / `lyrics.finished` (total, done, current name, summary `{found, synced, instrumental, not_found, errors, skipped_existing}`). Routes `POST /api/lyrics/fetch` (`scope` all | albums | tracks, `album_ids`, `track_ids`, `overwrite`), `POST /api/lyrics/cancel`, `GET /api/lyrics/status`. The start holds `JOB_SLOT` and refuses while an export runs. Tracks with a non-empty `LYRICS` are skipped unless `overwrite`.
- **Storage.** One changeset (`kind` bulk, label `cs.lyrics`, "Lyrics from LRCLIB (N tracks)") written at the end with `overlay.tag_changes` + `record_changeset`: a single Undo takes it back. `LYRICS` = `plainLyrics` (or the synced text without `[mm:ss.xx]` stamps and `[ar:]`-style header lines); `SYNCEDLYRICS` = `syncedLyrics`, removed on overwrite when the new match has none. Instrumental: nothing written. A cancel keeps what was found; closing the workspace discards it.
- **Whitelist.** `LYRICS_TAGS = [LYRICS, SYNCEDLYRICS]` in the seeded Common `tag_whitelist`; migration 0024 appends them (case-insensitively) to every existing `tag_whitelist` rule, the downgrade removes them.
- **Export.** `SYNCEDLYRICS` is never a tag (`tags.UNWRITTEN_KEYS`, dropped by the FLAC and Opus writers and by the verification, consumed by the ID3 and MP4 builders). `LYRICS` keeps its mapping (Vorbis `LYRICS`, ID3 `USLT`, MP4 `©lyr`). The profile option `lrc: bool` (default on, in the JSON of each destination like `playlist`, so no schema migration) plans an `LrcItem` per written track with synced lyrics: `<track stem>.lrc` in the track's folder (`export/lrc.py` builds the text: UTF-8, `\n`, trailing newline). It is an `ExportItem` / history file of kind `lrc`, in the plan digest and the error / existing counts, written after the tracks (atomic temp file + rename) only if its track was written and verified (or already present), and verified by comparing the content hash.
- **Apply structure.** After a track moves, a same-stem `.lrc` beside the old file moves to the new file's stem (it is not a folder-level "related" file: the name changes with the track). If the target exists it stays and the report says so.
- **UI.** *Fetch lyrics…* as a button in the album list and in the *Actions* menu of the track grid (it changes tags, so not under the read-only *Controls*) (dialog: scope, replace existing, network note); progress in the job bar; a toast with the summary. The side panel edits `LYRICS`, `SYNCEDLYRICS` and `COMMENT` in a textarea (one value, not split on `; `). *Write .lrc files* in each destination of the export settings; `.lrc` rows in the export preview and history.

### 18.2 Online cover search

- From an album the user searches cover candidates online without API keys, sees them with provider and resolution, and picks one. It becomes the front cover of every track of the album through the picture overlay (`covers.edit_pictures`, `set_front`): one `pictures` changeset labelled `cs.cover_online` ("Cover from {provider}"), undoable like an upload. Nothing is automatic and nothing is stored besides the chosen picture.
- `core/cover_search.py` (urllib, no new dependency). Providers are queried one after the other, 10 s timeout each: iTunes Search API (`artworkUrl100` with `100x100bb` replaced by `3000x3000bb`, real size known only after the download), Deezer (`cover_xl`, 1000×1000) and the Cover Art Archive through a MusicBrainz release search (up to 5 releases, the `front` image as original, `thumbnails.500` as preview; MusicBrainz calls are spaced by at least 1 s). Every request carries `User-Agent: FlacFlow/<version> ( https://github.com/gianlucameloni/flacflow )`. A provider failure never fails the search: it adds `{provider, error: Msg}` to `errors`.
- The query is `ALBUMARTIST` (else the first `ARTIST`) and `ALBUM` of the album's tags, or the free text of the UI. Candidates `{id, provider, title, artist, year, tracks, thumb_url, full_url, width, height, exact, tracks_mismatch}`; a candidate whose track count differs from the album's is listed after the others (`tracks_mismatch`); otherwise the order is title and artist equal (casefold), then one of them equal, then the rest, then resolution descending. Candidates whose URLs are not on the provider's hosts are dropped.
- `GET /api/albums/{id}/cover-search?q=` returns `{candidates, errors, query, current, album_tracks}` (`current` is the album's present front cover, for the comparison). `POST /api/albums/{id}/cover-search/apply` `{full_url, provider}` downloads on the server and only from the provider's hosts (iTunes `*.mzstatic.com`, Deezer `*.dzcdn.net`, CAA `coverartarchive.org` and `*.archive.org`), HTTPS only, no credentials, no custom port, at most 5 redirects with every hop checked (SSRF guard), at most 25 MB; then `inspect_image` and `ingest_image` as for an upload. A refused host or an unusable image answers 422, a failed download 502. The apply runs under the overlay mutation lock like every other edit.
- **Relevance.** `search` adds `unrelated` to every candidate: the candidate's artist and the album's (the free text when the user typed one) are normalised (NFKC, casefold, punctuation to spaces, a leading "the" dropped) and are related when equal or one contains the other on whole words; with a compilation artist ("Various Artists" and variants) on either side the title must match instead. Unrelated candidates are kept (flag, sorted last), never dropped; the UI shows them under a collapsed *Other results (n)*. Same rule for the three providers.
- **Probe (real size).** `cover_search.probe(provider, url)` measures a candidate from the start of the file: same `host_allowed` check (before the cache and before any request) and same checked redirects as the apply (`_follow`, shared with `fetch`), HTTPS only. One ranged GET (`Range: bytes=0-65535`; a server that ignores it sends 200 and only 64 KiB are read), dimensions via `Image.open` on the partial bytes (the header only), one retry with 256 KiB when the header does not fit; bytes from `Content-Range` total, else `Content-Length`. Result `{width, height, bytes | null, format}` or `{error: Msg}`; successes are kept in an in-process LRU (512 URLs), errors never. `POST /api/cover-search/probe` `{items: [{provider, full_url}]}` (max 30, else 422) → `{results: [{full_url, ...}]}` in the same order, 3 worker threads (so at most 3 requests per host; each request has the 10 s socket timeout, MusicBrainz is not involved). The apply is unchanged and still downloads and validates the whole image.
- **Probe in the UI.** `CoverReview` probes every candidate in one request as soon as they arrive; cards say *measuring…*, then the real "w×h · size" (`fmtSize`), a *not square* mark when w≠h, and *Largest* on the biggest measured main result (area, then bytes; only with at least two measured). On a probe error the provider's label stays. The order never changes after measuring; candidates of one provider that are the same image (same `full_url`, or same real size with the same thumbnail, or the same size and byte count) collapse into one card with "×n". The current cover is shown the same way.
- Thumbnails are loaded by the browser from the providers' CDNs (no proxy). The app sets no Content-Security-Policy, so there is nothing to allow; a reverse proxy that adds one must allow those hosts in `img-src`.
- UI: *Find a better cover…* in the side panel's cover area and next to the small-cover finding (`action.review_kind = "cover"`). Since 18.9 it is the `cover` body of the review panel, not a dialog: search field prefilled with the query, the current cover and its size, a grid of candidates (provider badge, size or "up to", title, artist, year, track-count chip), per-provider error notes, *Use this cover*.

### 18.3 Apply structure and tags

*Apply structure* (§14.7) becomes *Apply structure and tags* and takes the processed FLACs as the single source of truth for tags and paths, so an existing library (FLAC, MP3, Phone, Reduced FLAC) can follow an improved tag mapping or a changed template without the original purchases. Stateless like §14.7: nothing is remembered, the Guard, "never overwrite" and "symlinks skipped" rules are the same, and the job shares `JOB_SLOT` and the mutual exclusion with export, automatic mode, analysis and folder check.

- **Request.** `/api/restructure` keeps its prefix. Preview body: `{profile_id, flac_path, derived: [{destination: mp3|opus|flac_lite, path}], update_tags, apply_structure}` (at least one flag; `update_tags` needs a derived folder) or, unchanged, `{path, template}` (the advanced single-folder mode: any audio kind, tags read from the files, template typed by the user). Run body: the same plus `token` and `items` (the ids of the selected tag writes and moves) or, in the legacy mode, `files`. The profile gives the templates and the writing options of every destination. Folders go through `safe_folder` (export roots, Guard); they must not overlap each other.
- **Phases** (SSE `restructure.progress`, `phase`): `scan` (read the FLAC folder and each derived folder), `pair`, `plan` (tag differences, moves), then at run time `tags` and `move`. The first three are the preview job.
- **Pairing** (`restructure.pair_files`). For each derived file: (1) path: the destination template rendered with the FLAC tags, the derived extension and the FLAC album's multidisc flag (`planner.render_output`) equals the file's path relative to the destination base path (the profile's, via `validate_base`; the derived folder itself when it lies outside the base); (2) tags: the key (album artist or artist, album, disc, track) casefolded; several FLACs with the key make it ambiguous; (3) unmatched. A FLAC claimed by two derived files leaves both unmatched. The derived extensions are those the destination produces (`.mp3`; `.opus` or `.m4a` by the Phone codec; `.flac`).
- **Tag update** (`core/structure_tags.py`). Wanted tags = the Vorbis comments of the FLAC without `UNWRITTEN_KEYS`; ReplayGain from the destination's mode and the FLAC's `REPLAYGAIN_*` tags as they are (never measured here; the reference loudness is dropped as in the export), `R128_*` for Opus derived from them with `replaygain.format_r128`. Wanted cover = the FLAC's front picture through `images.prepare` with the destination's cover options (all pictures for Reduced FLAC, through the FLAC writer's `prepare_pictures`). The comparison builds the same container as the export (`build_id3` with the profile's ID3 version and ID3v1, `build_mp4_atoms`, Vorbis pairs, FLAC metadata) and compares frames and values (as `verify._verify_id3`), normalized atoms, key/value pairs and the picture bytes. Equal files are not written. A difference lists added, removed and changed keys (at most 20 per file in the preview, the count is exact) and whether the cover changes. Writing copies the file to `.fftmp-<uuid>.<ext>` next to it, writes with the export's writers (`write_id3`, `write_mp4_tags`, `write_opus_tags`, `rewrite_metadata`), verifies the copy with the export's verify function for that kind against the FLAC (duration, tags, cover; ALAC and Reduced FLAC also compare the audio) and renames it over the original (`os.replace`). The audio is never re-encoded; on a failure the temporary file is removed and the original stays.
- **Structure.** `build_plan` is split into `scan_audio` and `plan_from`; `plan_from` takes an optional per-file context (`PlanCtx`: the FLAC's tags, multidisc flag, suggested disc, rate and depth) and the `prefix` of the scanned folder inside the destination base. With a prefix the scan is rebased (`_rebase`): the plan's `root` is the base and every path carries the prefix, so templates (relative to the base) can send a file anywhere below it, and the existing run code (never overwrite, Guard per folder, `dest_escapes` against the base, related files, empty-folder cleanup up to the base, excluded) works unchanged in base coordinates. Targets outside the scanned folder are checked against the disk at plan time (`_disk_conflict`: existing file or folder, a file in the way, case-insensitive), the same for the destination of related files; claims among moved files are as before. `restructure.outside_folder` remains only as a safety net for a path that would leave the base. Each root has its own plan: the FLAC root from the FLAC tags, each derived root from the paired FLAC's tags (unmatched derived files count as present but are not moved), with the same related files, `.lrc` sidecars, conflicts, case twins and in-place checks per root. The single-folder mode (no prefix) is unchanged.
- **Run.** The token covers the options, the profile's relevant settings and every root's inventory (path, size, mtime); any change since the preview refuses the run (409). Tag writes first (derived files only: a FLAC is never rewritten; the inventory entry is refreshed after a write so the later move sees the new size and mtime), then the moves: FLAC root, then each derived root (`_execute` per root). A failure on one file never stops the others. The report has `totals` (`tags_written`, `tags_failed`, `moved`, `failed`...), the file entries with their `root` and `kind` (`tags` or the move kinds), and an informational history entry for the moves.
- **UI.** The page keeps its route (`#/tools/apply-structure`). Steps: *Folders* (profile, processed FLAC folder, one row per enabled derived destination, prefilled when the folder exists), *What to do* (two checkboxes and the *Advanced* disclosure with the single-folder mode), *Preview* (differences only by default, a toggle shows everything; per-item and per-album checkboxes) and *Apply* with progress and report.
- **Not done.** `.lrc` sidecars of derived folders are moved with their track but never rewritten; R128 is not derived when the FLAC has no ReplayGain tags (a loudness scan is the export's job).

### 18.4 Navigation: one Workspace item with in-page steps

The top navigation is `Workspace · Tools ▾ · Settings` (plus the bell). The separate Export item is gone: workspace, album and export are one work session, and the user kept getting lost between two items that both showed a badge.

- **One item, one badge.** *Workspace* is active on `/`, `/album/$albumId` and `/export` (computed from the path: TanStack's fuzzy match does not cover `/album/*`). Its badge, from `useFlowStatus`, shows the phase: "N album" while a workspace is loaded and nothing finished; "N da esportare" when the latest run is done, not cleaned, and some albums still need an export; an amber "Pulizia da fare" when everything is exported and the cleanup is pending. No workspace, no badge.
- **In-page steps** (`components/FlowSteps.tsx`), under the `PageHeader` of the Workspace page (albums and all-tracks views), the Album page and the Export page, only while a workspace is loaded: (1) *Albums and tags* → `/`, (2) *Export* → `/export`, (3) *Cleanup* → `/export?step=cleanup`. They are non-linear links (`aria-current="step"` on the current one, wrapping on narrow screens). States: current, complete (check), unavailable (grey, not a link, tooltip with the reason) and attention (amber dot). Step 2 is available whenever a workspace is loaded and shows attention ("Export to redo: tags changed after the last export") when an album of the latest finished run has `unexported_changes > 0` (`FlowStatus.stale`; no new backend field). Step 3 is unavailable until an export run of the workspace finished successfully (`FlowStatus.toClean`, the signal of the nav badge). Cleanup stays a dialog, opened by *Clean up workspace…* in the run report; `?step=cleanup` shows the report of the last run and scrolls to that section.
- **Export page.** Its sections lose the numbers 1/2/3 so they do not clash with the steps. When the report of the last run would show and there are unexported changes, the setup is shown instead, with a *Show the last report* link. Without a workspace `/export` redirects to `/`; with one it keeps working (deep links). Profiles stay in Settings › Export, with the *Edit profiles* link in the profile select.
- **Export history** moves to Tools (`#/tools/history`, entry in `components/toolsList.ts`, the existing `HistoryPanel` unchanged); `/export?view=history` redirects there, and the Settings link points there.
- **After the cleanup** the user lands on `/` in both cases. When the workspace closed, a toast says "Workspace cleaned up. Open the next purchase." and the empty state lists the new purchases; after a partial cleanup the remaining albums show the steps back at step 1 (nothing exported yet for them, so step 3 is unavailable).


### 18.5 One action bar for the Workspace views

The album list, the all-tracks grid and the album page used to have three different toolbars. They now share one component, `components/WorkspaceActionBar.tsx`, in the same place (first row, above the content): `[selection count, Deselect] [Actions ▾] [Checks ▾] ……… [Run pipeline…] [Go to export →]` (superseded by 18.11: one toolbar with a contextual selection bar, the flow buttons at page level). Controls that only make sense for a grid (filters, album filter, *Integrity problems only* / *Suspects only*, *View ▾*, *Columns ▾*, the side-panel toggle) stay in a second row (`grid-toolbar`) of `TrackWorkbench`, shown by the all-tracks view and the album page only.

- **Scope.** Everywhere the scope is the current selection (the picked albums in the album list, the selected tracks in the grid), else the whole page scope (the whole workspace; on the album page, that album). The same rule applies to Actions, Checks and the pipeline. The pipeline no longer defaults to "pending albums only": selection, else everything. The number of albums that never ran the pipeline stays visible as a *N pending* badge on the button, with a tooltip.
- **Workflow.** The bar reads the album list itself (`["albums"]`) and computes the stage as the album list did: *Run pipeline…* is primary while some album has `pipeline_pending`, else *Go to export* is primary. The export label (*Go to export*, *Go to export (N ready)*, *Export N ready* with the `exclude` list of blocked albums) is the same in every view.
- **Actions** (all views): renumber, tags from file name, change case, compute totals, *Move tracks…*, *Merge albums…*, *Fetch lyrics…*. In the album list the selection is albums: track actions apply to all tracks of the picked albums (or to every track of the workspace when none is picked, through the same dialogs as the grid), and *Merge albums…* starts with the picked albums. *Move tracks…* needs a selection. The separate *Fetch lyrics…* button of the album list is gone. *Assign provider…* stays next to the selection count of the album list, as it only applies to albums.
- **Pipeline dialog.** Unchanged: provider rules, then Common, as the backend does.
- The album list loads `["all-tracks"]` to resolve the tracks of the picked albums.

### 18.6 Archive rules

Decided on 2026-12-10. §12.7 archived every album below one archive folder, with the path relative to the workspace folder. A source that holds several providers (`/source/Qobuz`, `/source/HDtracks`, `/source/Ototoy`, each with its own inner layout) needs the destination to depend on where the album came from, to be chosen per run, and to merge into folders that already exist. Where this section contradicts §12.7 and the cleanup note of §14.11, this section prevails.

- **Anchors.** The archived path is `<destination>/<path of the target relative to the anchor>` (`core/archive_rules.archived_rel`), with the anchor one of `source_root` (default: `Qobuz/Artist/Album`), `rule_folder` (the folder the rule matches: `Artist/Album`) or `album` (the album folder name). The target is the album folder, a loose file of a partial album (its album folder is the album's own folder when the file lies inside it, otherwise the file's folder) or a ZIP (its album folder is the ZIP itself, so its path is kept like a folder's). A file that would land loose in the destination, and a rule folder that is the album itself, keep the album folder's name (the source's name when the album is the source root). This replaces "relative to the workspace folder", also in automatic mode; the other rules of §12.7 are unchanged (only the exported files if tracks remain, no symlinks, overlap re-check before writing, cross-device copy then size and sha256 then delete, rollback on failure).
- **Rules** are the setting `archive_rules`, a list of `{source, destination, keep_from}`: `source` a folder relative to the source root (normalized, no `..`, unique), `destination` a folder inside the archive roots checked as the archive folder (`dst.validate_archive_dir`: roots, source/config/workspace/export bases, device/inode), `keep_from` an anchor. The default is the archive folder (`archive_dir`) with `source_root`. Matching (`archive_rules.match`) compares the target's album folder with the sources by path segments, case-sensitive: the longest wins, else the default. Stateless-compatible: configuration only, in the settings file and the backup; on import a rule whose destination does not validate is dropped with a warning (`imp.warn_archive_rule`), like base folders. `GET/PUT /api/settings/general` carry `archive_rules` (a stored rule that stopped validating comes back with an `error`).
- **Preview and token.** `cleanup.build_archive_plan` groups the plan's targets by matched rule (`default` or `rule:<source>`), resolves each group's destination and anchor (per-run overrides `{destination, keep_from, do_not_move}` by group id), computes each target's destination and the conflicts, and hashes all of it into a token. `GET /export/runs/{id}/cleanup` includes the default preview in `archive`; `POST /export/runs/{id}/cleanup/archive-preview` `{include_unverified, groups}` returns it for the user's overrides: `{groups: [{id, rule, destination, keep_from, do_not_move, error, albums, moves, example, conflict_count}], conflicts, conflict_count, token, ...}` plus the previous fields (`moves` stays a flat `{from, to, kind}` list).
- **Run.** `POST /export/runs/{id}/cleanup` takes an optional `archive: {groups, policy, confirm_overwrite, token}`. The plan is rebuilt from the same overrides; a different token (a file appeared at a destination, a rule or the archive folder changed) is refused with `cleanup.archive_stale` and nothing is touched. A group that moves needs a usable destination, otherwise the run is refused before anything moves. Without `archive` (automatic mode, old clients) the defaults apply with the `keep_both` policy.
- **Existing destinations.** An existing destination folder is merged, not a conflict (`_merge_dir`): files move one by one (rename on one device, else verified copy then delete), missing folders are created, nothing else in the destination is touched, symlinks in the source stop the merge before it starts and nothing is written through a symlink at the destination. A destination that exists is a conflict only when it is a file (or a folder/file mismatch, which is never replaced and is skipped under every policy). Policies, one per run: `keep_both` (default, `_unique` ` (2)` suffix), `skip` (the file and so its folder stay in the source; the track stays in the workspace, since only tracks whose file is gone are forgotten) and `overwrite` (needs `confirm_overwrite`; `_replace_file` writes or renames to a hidden temporary name in the destination folder and `os.replace`s it over, putting the source back or removing the temporary file on failure; a destination that is not a regular file is skipped). A failure in the middle of a merge keeps what was moved, leaves the rest in the source and reports `cleanup.merge_partial`.
- **Do not move.** A group marked `do_not_move` has its tracks forgotten by the workspace without touching a file (report `not_moved`).
- **Report and history.** `moved` keeps `{from, to, kind, files, renamed}` and adds `renamed_files`, `overwritten`, `skipped`; the report adds `skipped`/`overwritten` (up to 200 entries each, with reasons), `skipped_count`, `overwritten_count`, `renamed_count`, `not_moved`, `policy` and `archive_dirs`. `ArchiveMove` rows are unchanged (one per target with files moved; `archive_dir` is the group's destination, `archive_rel` the path below it).
- **Empty folders.** `_prune_empty` takes the source root and stops at it and at its top-level folders (a provider folder such as `Qobuz/`), besides the workspace root; it is also used by *Delete sources*. The rule for the workspace folder itself (removed only when it is an archived album's folder) is as in §14.11.
- **UI.** Settings › General › *Archive of originals* has the rules list (`ArchiveRulesEditor`: source folder picked with `SourceFolderPicker` over `/api/browse`, destination with the archive picker, anchor select). The cleanup dialog's *Archive originals* shows one card per group (albums, destination with *Browse…*, anchor, example, *Do not move*), the conflicts with the policy radios and the overwrite confirmation; the confirm button waits for the preview that matches the choices.
- **Not done.** The default's anchor is fixed to `source_root` (no setting); a rule's destination is not created until a run uses it; the preview does not predict the `(2)` names, only the existing paths.

### 18.7 Cleanup page

Step 3 has its own page, `#/cleanup` (`pages/CleanupPage.tsx`), like step 2; the modal `CleanupDialog` and the cleanup section of the Export page are gone (the Export report ends with *Continue to cleanup*). `#/export?step=cleanup` redirects to `/cleanup`. Availability is the old rule (a finished run that awaits cleanup); no workspace redirects to `/`, a workspace with nothing to clean shows an explanation with a link to Export. The Workspace nav item is active on it.

Layout: the three mode cards; an *Albums* table (album, source folder relative to the source root, files, status; filter box above 10 albums; albums the mode cannot take in a collapsed *Not eligible* list with the reason); for archive, one collapsible card per group (header: name, album and file count, destination with the picker, *Keep the path from*, *Do not move*) holding a table *Album | From | To | Files | Conflicts*, collapsed by default when there are several groups or more than 10 albums; the conflicts list and the single policy; a sticky footer with a summary, the mode's button (danger for delete) and *Back to export*. The final confirmations of destructive choices stay small dialogs (delete: the typed number of files and the no-FLAC acknowledgement; overwrite: an explicit confirmation). Nothing of the old safety checks changed: the backend re-checks everything at start.

Backend additions. The cleanup preview returns `albums` (name, folder, files per album); each group of the archive preview carries per-target `albums`, `files`, `conflicts`, the group `file_count` and a `warning`. *Duplicate segment*: when the destination's last folder equals (casefold) the first folder kept below it, the group has `warning: {kind: "duplicate_segment", destination_segment, kept_segment}`; the page shows an amber note with *Use the rule folder* (a per-run `keep_from`), the rules editor shows the same hint per rule and new rules default to `keep_from=rule_folder`. Stored rules are never rewritten. *Keep the path from* is presented in both places by one component (`KeepFromSelect`): each option reads as the path it gives (real rule source and destination), with a help line and a live example.

The cleanup is a background job (`core/cleanup_job.py`). `POST /export/runs/{id}/cleanup` runs every check that can refuse it (`execute_cleanup(check_only=True)`: mode, eligibility, confirmations, the archive plan's token, policy and groups) under the job slot and answers 202; the job calls `execute_cleanup` with a progress callback and emits `cleanup.progress` (phase, current albums, albums and files done/total, status per album) and `cleanup.finished` on the event bus. The state, with the final report (the shape the endpoint used to return, plus `workspace_closed`) or the error, is read from `GET /export/cleanup-job` and `GET /export/runs/{id}/cleanup/status`, so a reload recovers it. While it runs, closing or opening the workspace, exporting, the folder check, *Apply structure* and automatic jobs are refused, and a second cleanup is refused (409). There is no cancel: stopping would have to leave a folder half moved. The jobs bar lists it.

### 18.8 Disc total check and date normalization

Decided on 2026-12-10, from a real HDtracks purchase (Funeral For A Friend, *Conduit*: 11 tracks, one disc) that ships `DISCTOTAL=2` and `TOTALDISCS=2` on every track, no `DISCNUMBER`, and `DATE=2014-01-01T00:00:00.000Z`. `compute_totals` fills `DISCNUMBER=1` (correct), but `template.album_is_multidisc` is true as soon as any track has a total above 1, so `{multidisc?Disc {disc}/}` adds a `Disc 1/` folder.

- **The multidisc rule does not change.** A partial purchase of a two-disc set is legitimate. The user is told and can fix the tag in one click.
- **Check (always on).** `core/summary.disc_total_item` compares, per album, the largest of `DISCTOTAL`, `TOTALDISCS` and the total of `DISCNUMBER=n/total` (`declared_disc_total`) with the number of distinct effective discs (`DISCNUMBER`, else the folder suggestion, none anywhere = one disc), reading the current tags. It does not depend on the pipeline, so it is present for every loaded album, before and after the pipeline ran. When the total is larger it yields the finding `disc_total` (tier decision, DESIGN 18.9; the fix is its `apply` action `POST /api/albums/{id}/set-disc-total {total: n}`), with `message` `rule.disctotal_too_big` (one disc present) or `rule.disctotal_too_big_many`; the params carry `total` and the list of present discs, so a partial purchase reads *only disc 2*. `check_numbering` no longer reports a total above the discs (the note `rule.disctotal_differs` remains for a total *smaller* than the discs present), so the fact is never shown twice. `statusModel.ts` keeps the finding `disc_total` while the album is `pipeline_pending` (the other decisions are cleared then); `AlbumStatus` lists decisions in that state too.
- **Fix.** `POST /api/albums/{id}/set-disc-total` `{total}` (1 to 99) builds per-track ops with `summary.disc_total_edits` (`DISCTOTAL` always; `TOTALDISCS` when the track has it; the total of an `n/total` `DISCNUMBER`) and records them with `overlay.edit_tracks` as one changeset labelled `label.set_disc_total`, undoable like *Unify to X* (`/uniform-tag`). The frontend shows it as the action of the finding (`FindingAction.tsx`). The value is the number of discs present: for a partial purchase it is the owner's call not to press it, and 18.9 adds *Keep as is* for that case (until then decisions had no dismiss mechanism).
- **`normalize_date`** (`core/rules/normalize_date.py`, params `tags` = `["DATE", "ORIGINALDATE"]`, `placeholder_year_only` = true). Per value, deterministic and pure: `YYYY-MM-DDThh:mm[:ss[.fff]][Z|±hh[:mm]]` becomes `YYYY-MM-DD` (time and zone are dropped, the zone does not shift the date); `YYYY/MM/DD` and `YYYY.MM.DD` become `YYYY-MM-DD`; `YYYYMMDD` becomes `YYYY-MM-DD`. Only real calendar dates are converted (so `20141307` and `2014-02-30T00:00Z` stay as they are). `YYYY`, `YYYY-MM`, `YYYY-MM-DD` and anything unrecognised are untouched, with no warning. With `placeholder_year_only`, a timestamp at 00:00[:00[.000]] on January 1st becomes `YYYY` (any zone); a plain `YYYY-01-01` has no time part and is never reduced. The ID3 writer (`export/id3.py`, `_TIMESTAMP`) is unchanged.
- **Seed and migration.** `SEED_COMMON` has `normalize_date` right before `tag_whitelist`. Alembic `0025_normalize_date` inserts it, enabled with the default params, right before the Common `tag_whitelist` (at the end when there is none), only when the Common pipeline is not empty and has no `normalize_date`; positions are renumbered. The downgrade deletes the Common `normalize_date` rules.

### 18.9 Findings, actions and Keep as is

Decided on 2026-12-10. Everything an album tells the user used to come from four producers with ad-hoc fix data (`data.fix`, `data.crop`, `data.cover_search`, `data.disc_total_fix`) that the frontend rebuilt through a closed `StatusFix` union, with one button component per kind. There is now one model, one action shape and one way to say "I know".

- **Model** (`core/findings.py`). The album list and detail (`album_extras`) carry `findings[]`: `{key, tier, message, scope: "album"|"tracks", track_ids?, count, action?, dismissible, dismissed}` and `tiers` (counts of the findings still open, `count` summed). Producers: the album summary (`summary_findings`: `no_cover`, `mixed_format`, `disc_from_folder`, `mixed_album_tag:ALBUM`, `cover_folder_only`, `tag_missing:TAG`, `disc_total`), the pipeline check warnings (`check_findings`: `consistency:TAG` for `check_consistency`, `tag_missing:TAG`, anything else `<rule>:<hash of the message>`) and the quality warnings (`core/quality.py`: `cover_small`, `cover_not_square`, `true_peak`, `clipping`). The same missing tag reported by the summary and by `check_required` is one finding (the pipeline's). A key clash gets a numeric suffix (`cover_small:2`). The old album fields `warning_items`, `check_warnings`, `check_count` and `warnings` are gone. Same findings, same tiers (`core/tiers.py`) as before.
- **Action.** `action = {type, label: Msg, hint?: Msg, ...}`. `apply`: `endpoint` + `params` is one POST to an existing endpoint, one changeset, undoable (`/api/albums/{id}/uniform-tag {tag, values}`, `/api/albums/{id}/set-disc-total {total}`, `/api/tracks/pictures/crop {track_ids, hash}`); `done` is the toast text. When another value of a tag is nearly as frequent as the top one (count at least 75% of it, ties included, at most three) `check_consistency` adds `data.alternatives` and the action carries `alternatives: [{label, params, done}]`, one more button each. `review`: `review_kind` (`cover`) opens the review panel. `focus`: `tag`, selects the album's tracks and focuses the field. Labels are `finding.act.*` messages.
- **Keep as is.** Decisions and notes are `dismissible`, blocks never. `POST /api/albums/{id}/findings/{key}/dismiss` (404 unknown key, 400 for a block; idempotent) and `/restore`. Storage: table `findingdismissal` (`workspace_id`, `album_id`, `key`; Alembic `0026`), plain ints without foreign keys like `ExportRun`. Stateless: `WorkspaceManager.close` deletes the rows with the rest of the workspace and a cleanup removes them through `discard_session_cache` (called by `_forget`); nothing survives the workspace. A dismissal is tied to the key, so it survives edits to the album, and a fixed finding that comes back (same key) is still kept as is. A dismissed finding stays in `findings` with `dismissed: true`: it is in no tier count, never makes the pill *N to decide*, and the album page lists it under *Album info › Kept as is (n)* with *Restore* (18.12). Nothing is written to the files. Client-only items (integrity, destination check, provider) are never dismissible.
- **Export page.** The export plan's own counters (`plan.tiers`) cover plan items (split albums, files at the destination, plan warnings); album findings never entered them, so there is nothing to subtract. What the Export page showed from album findings (the *N to decide* of the selection summary and the pills) is computed by `statusModel.albumStatus`, which skips dismissed findings.
- **Frontend.** `statusModel.ts` reads `findings` generically (`StatusItem` = finding shape; client-only items use the same shape through `local()`). One `FindingAction` renders any action (`apply` runs `api.applyFinding`, `review` navigates, `focus` calls the page's focus handler); `ItemLine` adds *Keep as is*. All three densities of `AlbumStatus` (row tooltip, cell popover, full card) and the Export page popover use these pieces; the duplicated note rendering is gone.
- **Review panel** (`ReviewPanel.tsx`). A large modal (`ui/Dialog`, size per kind; the panel on the right of the page is only for the tags of the selected tracks, tools that go beyond that open here) opened by `?review=<kind>` on `#/album/<id>`; closing clears the parameter. From any other page the `review` action navigates there. The kinds are the `REVIEWS` map: `review_kind` -> `{title key, Body component, size}`; a body receives `{albumId, onClose, release?}`. P2 ships `cover` (`CoverReview.tsx`, the former search dialog). A new kind is one entry plus its body.
- **Suggestions** (`Suggestions.tsx`, `statusModel.ts`). A note whose action is of type `review` (`intl_titles`, `cover_small`) is a *suggestion*: `albumStatus` puts it in `suggestions`, not in `notes`, so it is never counted (pill, *N to decide*) and is not repeated under the notes of *Album info*. The album page strip (`AlbumStatus`, density `strip` since 18.12; it was the `card` density) lists them after the action items, same line style, with the review icon (Languages for `intl_titles`, ImageUp for `cover`); *Keep as is* sends one to *Kept as is* as before. The compact popover (density `cell`) keeps them in its Notes list. In the album list and the Export rows (`cell`), `SuggestionBadges` adds one icon-only button per open suggestion next to the pill (accessible name = tooltip) that navigates to `#/album/<id>?review=<kind>`; none when dismissed.

### 18.10 International titles

Decided on 2026-12-10. Artists, albums and titles in Han, Kana or Hangul are hard to read or search in a player that does not show them; the owner wants their international (English or Latin) form next to the original, chosen by hand with a good suggestion, and optionally exported as `Original (International)`.

- **Detection** (`core/scripts.py`, offline and deterministic). `has_cjk(text)` (Han and extension blocks, Hiragana, Katakana incl. halfwidth, Hangul) and `intl_finding(album_tracks)` return the NOTE-tier finding `{key: "intl_titles", tier: "note", message: Msg("intl.finding"), action: {type: "review", review_kind: "intl_titles", label: Msg("intl.review_label")}}` when a track has CJK text in `ARTIST`, `ALBUMARTIST`, `ALBUM` or `TITLE` and no `<TAG>_INTL` for that field; `None` otherwise. It is a pure function: the findings list (`core/findings.py`) calls it. `is_latin_script` decides which candidates are usable.
- **Storage (option B).** Originals stay in `ARTIST`, `ALBUMARTIST`, `ALBUM`, `TITLE`; the international values are the overlay tags `ARTIST_INTL`, `ALBUMARTIST_INTL`, `ALBUM_INTL`, `TITLE_INTL` (`tags.INTL_KEYS`), a multi-value tag value by value in the same order. They are in `tags.UNWRITTEN_KEYS` (never written as tags: `writable()`, the ID3 and MP4 consumed sets, FLAC and Opus writers, verification). Pipeline rules never modify them: `tag_whitelist` always keeps them, `tag_replace` with `*` and `normalize_unicode` on all tags skip them (an explicit tag list still reaches them); the seeded Common whitelist lists them and Alembic `0026_intl_whitelist` appends them to every stored `tag_whitelist` (the downgrade removes them), like `0024` did for the lyrics.
- **Lookup** (`core/intl_titles.py`, `api/intl_routes.py`). On request only (the review panel opening): never on workspace open, never in a pipeline rule. urllib, 10 s timeout, `User-Agent: FlacFlow/<version> ( https://github.com/gianlucameloni/flacflow )`; one in-process cache per URL for the process lifetime (errors are never cached); MusicBrainz at most one request per second (the throttle of `cover_search`, shared) with retries on 503; Discogs at most 60 per minute. A source that fails only adds `{source, error}` to `errors`. Layout: `core/online/http.py` holds the HTTP layer (`_open`, `_json`, the cache, the Discogs window, the MusicBrainz retry with the shared throttle) and `core/online/identity.py` answers "which remote release is this album" (`AlbumIn`, `Release`, `confidence`, the per-source release searches and `find_release`, the shared service that returns the chosen release, the ranked releases and the per-source errors). `core/intl_titles.py` keeps only the candidate logic (`Cand`, composing the fields, recommendation) and calls `find_release`.
  1. *iTunes* (no key): artist search (`entity=musicArtist`) by the original names and the MusicBrainz English aliases, then `lookup?id=<artist>&entity=album&limit=200` for `country=us` and `country=jp&lang=en_us`; albums whose release date and track count agree are *full*, one criterion *low*; then `lookup?id=<album>&entity=song` (us, falling back to jp: the US store can list an album without its tracks).
  2. *Discogs* (only with a token, `Authorization: Discogs token=...`): search by artist and title, then free text; take the `master_id`, list `/masters/{id}/versions`, keep the Western editions (US, UK, Europe, Worldwide), read up to five tracklists and keep the first with the same track count. Titles with qualifiers such as "(English Version)", "(Instrumental)" are stripped and flagged `confidence: low`, `note: Msg("intl.note_version")`.
  3. *MusicBrainz*: artist search (aliases with locale `en` exactly, the primary first; the sort name when it is not "Last, First" is a transliteration), release search (title, artist, track count), then one release lookup `inc=recordings+release-groups+aliases` for the release-group aliases (album) and the recording aliases (titles), locale `en` only.
  Tracks are matched by disc and number, then duration within 2 s. Dates may differ by one day (store time zones). A candidate is `{value, source, kind, confidence, detail, note?}` and is kept only if it differs from the original (casefold, NFC) and is Latin-script.
- **Recommendation.** Per field, the first *full* candidate in the order iTunes official, Discogs translation, MusicBrainz alias, MusicBrainz transliteration (`intl_titles.recommend`); a transliteration is not recommended when any other candidate exists, and nothing is recommended without full confidence.
- **API.** `GET /api/albums/{id}/intl-titles?q=&release=` returns `{release_candidates, chosen, fields: [{tag, intl_tag, track_ids, current, existing, candidates, recommended}], errors, sources: {discogs: "ok"|"not_configured"}}` (rows: `ARTIST` and `ALBUMARTIST` per distinct value, `ALBUM` per distinct value, `TITLE` per track; `q` replaces the artist searched; `release=<source:id>` switches the matched release of its source). `POST /api/albums/{id}/intl-titles/apply` with `{edits: [{tag, track_ids, value, original?, source?}]}` writes `<TAG>_INTL` (an empty value removes it; `original` sets only the value of a multi-value tag equal to it) as ONE changeset `cs.intl_titles` ("International titles from {source} (n tags)"), refused (409) while an export runs.
- **UI** (`IntlTitlesReview.tsx`, review kind `intl_titles`; DESIGN 18.9 `REVIEWS` entry with `size: "full"`). `findings.album_findings` appends `scripts.intl_finding(tracks)` after the quality findings (key `intl_titles`, note, so *Keep as is* is the dismissal; the finding is gone once every CJK field has its `*_INTL`). The body fetches `GET /intl-titles` when it opens (query key `["intl-titles", album, q, release]`, `gcTime 0`, no retry, no refetch on focus; the server cache makes a second ask cheap) and keeps the table while the same lookup is asked again. Rows: the ones of the API whose `current` has CJK text or that have an `existing` value (Latin-only rows are not listed, a note counts them). State per row `{checked, value}`: initial = `existing` unchecked, else the recommended candidate checked, else empty unchecked; typing a value ticks the row, picking from *Other names* fills and ticks it. The `release_candidates` select re-fetches with `release=`, the search field with `q=`. The date and track checks of the matched release are derived: tracks agree when `release.tracks` equals the album's track count, the date when `confidence` is `full` or the tracks do not agree. *Apply selected* posts `{tag, track_ids, value, original?, source?}` for the rows ticked whose value differs from the stored one (`original` = the current value for ARTIST and ALBUMARTIST, `source` = the candidate's source when the value is one of them, else manual; an empty value with a stored one removes it), invalidates every query but the lookup, toasts with *Undo* and closes the dialog. *Apply* is disabled while an export run is `running` (checked when the dialog opens); the backend refuses anyway (409) and the error is toasted. *Keep original titles* calls the dismiss endpoint of `intl_titles` and closes the panel.
- **Inline lookup** (`Suggestions.tsx` `IntlLookup`, shared pieces in `intlShared.tsx`: source chips, `ReleaseSummary`, `initial`/`rowKey`, `recommendedRows`, `toEdit`). In the Suggestions row the button is *Look up*; only on click it asks `GET /intl-titles` (same query key as the panel) and expands in place: matched release with its two checks, a *Source* select (`release_candidates` grouped in iTunes / Discogs / MusicBrainz optgroups, Discogs shows *not configured* without a token; changing it asks again with `release=`), *n fields with a recommended value* (and how many are transliterations), a preview of the album row (`君の名は。 → 君の名は。 (Your Name.)`), and three buttons: *Apply recommended (n)* (POSTs exactly `recommendedRows`: the rows the panel preselects, recommended full-confidence values only, never one with a stored value; disabled while an export runs), *Review…* (`?review=intl_titles&release=<chosen>`: the router keeps `release`, `ReviewPanel` passes it to the body, which starts from it) and *Keep original titles* (dismiss). No match or an error shows one line with the sources asked plus *Keep original titles*. The cover suggestion has a single *Review…* button.
- **Side panel and grid.** `SelectionPanel` shows, beside TITLE, ALBUM, ARTIST and ALBUMARTIST, the chip *International title available* when an album of the selection has the open `intl_titles` finding and the selected tracks of it have CJK text in that field and no `*_INTL` value (`grid/intl.ts`, the same ranges as `scripts.has_cjk`); and, under a field with stored international values, *International: value* with *Edit*. Both go to `?review=intl_titles` (`useReview`). The `*_INTL` columns are ordinary tag columns (`unionKeys`), visible by default as soon as a track has the tag. The Export page shows the line `export.intlOffHint` when the workspace has `*_INTL` values and a selected destination has `intl_titles: off`; the plan rows already carry the composed paths.
- **Release shared with the online fill (18.19).** The release the user picks (the `release` parameter of `GET /intl-titles`) is stored per album in the workspace table `albumrelease`; without a `release` the lookup starts from the stored one, and picking an edition in either review stores it for both.
- **Export composition.** `DestinationConfig.intl_titles` (`off` | `compose`, default `compose`; no migration: it lives in the profile JSON). The global setting `intl_format` (default `{original} ({international})`, validated to contain both placeholders; in the settings file) formats each of the four fields that has a different `*_INTL` value (`core/intl_compose.py`), for the written tags (`runner` job tags, compare expectations) and for `{title}`, `{album}`, `{artist}`, `{albumartist}` in the path template (`planner._track_context`). Always available: `{title_intl}`..., `{title_orig}`... (`TemplateContext.orig_tags`). The plan digest covers the profile (option) and the format. The Discogs token (`FLACFLOW_DISCOGS_TOKEN` or the write-only setting `discogs_token`, the environment wins) is never in the settings file.

### 18.11 Editing screens redesign, block A

Decided on 2026-12-11 (blocks B, album header and Info popover, and C, All tracks *Show*/*Group*, follow). Four decisions.

- **UI wording.** "Pipeline" is "Regole / Rules" wherever the user reads it (buttons *Applica regole…* / *Apply rules…*, *Regole da applicare* / *Rules not applied*, *regole comuni* / *common rules*, the provider select is labelled *Regole*, settings, toasts, docs). Code identifiers, API paths, test ids (`run-pipeline`, `pipeline-pending`) and the history above stay as they were. The backend history labels follow (`label.pipeline` is "Rules {names}").
- **Discoverability.** Editable (tag) column headers show a pencil (`edit-mark`); an editable cell shows a text cursor and an outline on hover. *Modified* is no longer a filled chip: the cell gets a 3 px indigo inset bar (`data-cell-modified`, and `data-modified` stays on the text span) with the tooltip *From the file: <original>*. An empty required cell keeps the amber dash and shows *+ Add* on hover. The legend *● n changed* counts tracks with at least one changed tag (`modified_keys`) over the page scope. A dismissible hint bar (`flacflow.hint.editing`) sits under the grid and comes back from *⋯ › How to edit*. The side panel button has a text label (*Edit*); the panel is inline and open by default from 1280 px (it was 1440 px), stored under the new key `flacflow.panelOpen.v2` so that earlier defaults are not mistaken for a choice. `/` focuses the filter (`data-filter-input`); `E` the first panel field, unless the grid handled the key (type-to-edit on an active cell wins).
- **One toolbar** (`WorkspaceActionBar` + `TrackWorkbench`): `[filter] n tracks · ● n changed ……… [Tag tools ▾] [⋯] [Columns ▾] [Edit]`. The flow buttons moved out to `WorkflowButtons` at page level (Workspace page: a portal into a slot next to the view switcher, because the views own the selection that is the scope; album page: in the album card). The stage rule is unchanged (rules primary while some album has `pipeline_pending`, else the export). *Tag tools* is the old Actions menu plus *Find and replace…* and *Set a value…*; ⋯ holds the old Checks and the album actions (merge, move, lyrics, international titles), *Open the panel on selection* (the old View option), *How to edit* and *Shortcuts* (an event Layout listens to). *View ▾* is gone from the album page; in All tracks it is *Group ▾*.
- **Contextual selection bar.** With at least one row selected the left part of the same row (min height fixed, so nothing reflows) becomes `[✕] n selected | Edit in the panel → | Tag tools ▾ | Move to another album… | Apply rules to n | ⋯` on an indigo tint; the album list uses `n albums selected` and *Assign provider…* instead of the panel button. Esc (window-level, outside the grid, which handles it itself) or ✕ deselects. `selection-count` and `deselect` exist only while something is selected.

### 18.12 Editing screens redesign, block B

Decided on 2026-12-11 (block C, the All tracks *Show*/*Group* views, follows). Four pieces.

- **Compact album header** (`AlbumHeader.tsx`, replaces `PageHeader` + the status card of `AlbumPage`): breadcrumb + `UndoRedo`, `FlowSteps`, then the 64 px cover, the h1, one meta line (artist · year · tracks · discs when more than one · format · duration · `workspace.toExportN` when `unexported_changes` > 0) with *ⓘ Album info*, and on the right *Rules* (`ProviderPicker`) and `WorkflowButtons` (test ids unchanged). The status pill is gone from the album page.
- **«To review» strip** (`AlbumStatus` density `strip`, formerly `card`). One list: block and decision findings (`ItemLine`: `FindingAction` + *Keep as is*), then suggestions (`SuggestionLine`: review icon, `· suggestion`, the inline international titles look-up or *Review…*, *Not needed* = the same dismiss mutation). Header `status.toReview` counts blocks + decisions only (red if any block, amber for decisions, neutral when only suggestions, titled *Suggestions*); at most three lines then *+N more* (`status-more`). *hide/show* (`strip-toggle`) collapses it to the summary line (`strip-summary`, the texts of all lines), stored per user under `flacflow.reviewStrip.hidden`; while tracks are selected it renders collapsed whatever the stored choice (a local *show* peeks until the selection changes). With nothing to review: one green line *Ready to export* or the blue *Rules not applied* + hint (`review-ok`). The backend focus action label is now `Fill {tag} →` (`finding.act.focus`, hint "Opens the {tag} field in the Edit panel…"). `SuggestionsList` was removed.
- **Album info dialog** (`AlbumInfo` in `AlbumStatus.tsx`): the old *Details* rows in the shared `Dialog` (size `lg`) opened by the `details-toggle` button; content `album-details`, Esc closes; a finding action (focus a field, open a review) closes it first because it is modal. Two tables, no bullets: a definition table (label column fixed, value wrapping, the path in monospace with `break-all`) and the *Notes (n)* / *Kept as is (n)* tables, one row per note (`status-item` / `status-kept-item`) with the message and a muted `×N` on the left and the actions (`finding-action`, `finding-keep` / `finding-restore`) right-aligned in the last column. The stored `flacflow.albumDetails` choice is no longer read.
- **Edit panel album mode** (`SelectionPanel`, prop `albumView`, set by `TrackWorkbench` when `mode === "album"`). Nothing selected: fields = the setting `album_fields` over *all* the album's tracks (`buildAlbumFields`: the configured order, spelling taken from the tracks, an absent tag is an empty field), edited with the same `FieldRow` (so *different values*, list editor and removal work as for a selection of all tracks), the cover panel with every track, *Add tag* and a footer with *Customize fields…* (`/settings?tab=general`). A `FieldRow` with `finding` (an open, not dismissed `tag_missing:<TAG>` finding of the album) and tracks missing the tag shows `field-finding` (*missing on n tracks*, n counted on the tracks in scope) and an amber border. Selection: *Track fields* (all tags except the album fields), then a `<details data-testid="shared-fields">` *Album fields (shared) · n* closed by default (a focus request for one of its tags opens it), then *Add tag*, *Stream*, *Covers*. `AlbumPage.askFocus(tag)`: if `tag` is one of the album fields the selection is cleared (album mode) and the field gets the focus; any other tag selects every track as before. *All tracks* and *By album* views are unchanged (no `albumView`).
- **Album fields = the album-wide tags of the tag schema** (18.16). The album fields are the schema's ordered `album` list (default `ALBUM, ALBUMARTIST, DATE, GENRE, ORIGINALDATE, DISCTOTAL, LABEL, COMPILATION`), edited in Settings › Albums and tags › Tags (an *Album-wide* toggle on every tag row, plus an ordered list with up/down/remove and an add field); there is no separate section any more (`?section=fields` is an alias of `tags`). `album_fields` stays a backward-compatible view: `GET /api/settings/general` returns it (`album_fields`, `default_album_fields` = the schema's `album` list and its default), `PUT` with `album_fields` writes the schema's `album` list (`tag_schema.set_album`), the settings file keeps writing it, and an older document with `album_fields` but no schema `album` list maps to it. An empty list is a choice (no album fields). `DEFAULT_ALBUM_FIELDS` in `SelectionPanel.tsx` is only the value used until the settings load.

### 18.13 Editing screens redesign, block C

Decided on 2026-12-11. All tracks and By album, five pieces.

- **Show ▾** (`AllTracksView`) replaces the two checkboxes *Integrity problems only* / *Suspects only*: one select `show-filter` with *All (n)*, *Modified (n)* (`modified_keys` not empty), *Missing required (n)* (`isMissingRequired` in `lib.ts`: a track with no non-blank value for one of `REQUIRED_TAGS` of `grid/tags.ts`, the frontend copy of `core/providers.py` `REQUIRED_TAGS`, which the default `check_required` rule uses), *Integrity problems (n)* (`only-problems`) and *Suspects (n)* (`only-suspects`), the old test ids now on the options. Counts are over every track of the workspace; an option at 0 is disabled, and a choice whose count falls to 0 goes back to *All*. Integrity / Suspects keep forcing their column visible (`forceColumns`). The choice is a module variable keyed by the workspace root (`root_rel`): it survives the unmount when the user switches to *By album*, not a workspace change; nothing is stored in the browser. The album filter is a compact *Album: all ▾*.
- **Group ▾** is the block A menu (group by album, show album headers).
- **Group headers** (`TrackGrid`): chevron (`group-toggle`, `aria-expanded`, collapsed set local to the grid), cover, name, album artist, track count, then `AlbumStatus` density `cell` (the pill with its popover and the suggestion badges, as in *By album*) from the `["albums"]` query. The checkbox (`group-check`) selects the group's tracks. `TrackWorkbench` computes `fullAlbum`: with the *All tracks* mode, when the selection is exactly all the tracks of one album (over the unfiltered data, so a filter that hides some of its tracks gives the plain panel), `SelectionPanel` gets that album's tracks, an empty selection and `albumView`: block B's album mode, the album fields written to that album's tracks only.
- **By album idle row**: `n albums · ● n changed` (`ChangedLegend`, shared with the grid toolbar; the albums with at least one changed track), then *Tag tools ▾* and *⋯* as before.
- **Flow buttons before the tracks load**: `AllTracksView` renders `WorkflowButtons` (fed by the albums query) above the loading state of the tracks query; the *By album* list needs the same query to render anything.

### 18.14 Settings by workflow phase

Decided on 2026-12-11. The six tabs of 14.12 / 17 / 18 (Providers, Export, General, Notifications, After export, Backup and transfer) are replaced by sections grouped by the phase of the flow.

- **Navigation** (`pages/SettingsPage.tsx`, `pages/settingsSections.ts`): a left list of groups with their sections; below `md` a `<select>` with `<optgroup>`s at the top. Groups and sections: *1 · Album e tag* (`albums`: `rules`, `recognition`, `source`, `fields`, `checks`, `online`), *2 · Export* (`export`: `profiles`, `encoders`, `names`, `history`), *3 · Pulizia* (`cleanup`: `archive`), *Automazione* (`automation`: `purchases`, `auto`, `notifications`, `media`, `hooks`), *Sistema* (`system`: `language`, `backup`, `transfer`, `info`). Only the active section is mounted. The choice is stored in `flacflow.settingsTab` as `group#section`.
- **Deep links**: `/settings?tab=<group>&section=<id>` (the router accepts `tab`, `section` and `provider`; a provider id selects it in *Rules*). The page reads the search once, moves to the section and clears the URL. `resolveTarget()` also maps every old `?tab=` value and an old stored tab: providers / provider → `albums#rules`; export / template → `export#profiles`; general → `albums#source`; notifications → `automation#notifications`; media / media-servers / after-export → `automation#media`; hooks → `automation#hooks`; backup / file / import / import-export → `system#backup`. A group without a section opens its first section. Links inside Settings go through `useSettingsNav().go()` (`SettingsLink`), which runs the leave guard.
- **Sections**: each is a `SectionShell` (title, one-sentence intro, one line of «where it takes effect» with a link). The former *General* form is split into forms per section (`GeneralSections.tsx`), each with its own `useFormGuard` and a PARTIAL `PUT /api/settings/general` carrying only its keys (`useGeneralForm`). The sticky save bar and the leave dialog are the same as before; the dialog now also closes by itself when the last dirty form is saved while it is open. Autosave stays only for *Use common rules*, the notification language and the interface language.
- **Content moves**: disc regex, cover names and DSD rate → *Reading the source* (the «changes apply from the next load» note lives only there); cover minimum side and automatic analysis → *Checks and analysis*; Discogs token → *Online services* (its *Remove* only marks the token; the save bar removes it) with read-only status lines (LRCLIB address from `/api/config`, cover search and international titles sources); threshold and margin → *Recognition*; the international titles format → *File names* (beside the sanitisation table); history retention → *History* (with the link to Tools › Export history, which replaces the page-header link); the archive folder, roots and rules → *Originals archive*; the purchases interval → *New purchases*; the album fields → the album-wide tags of *Tags* (18.16).
- **Automatic mode** (`AutoModeTable.tsx`): a table with one row per provider (state, export profile NAME, cleanup, export even with warnings, a badge and link when *Archive* is chosen and no archive folder is set). Each row expands to the existing `AutoModeEditor`; its form (`auto:<id>`) patches only `auto`. The editors stay mounted while collapsed, so an edit in progress keeps its guard. The provider editor in *Rules* shows one line, *Modalità automatica: attiva / disattiva · modifica*.
- **System › Info** reads `/api/config`, which now also returns `staging`, `lrclib_url` and `allowed_hosts` (all environment-only, read-only in the UI), with the export, archive and reference roots and their status.
- **Cross-links from the app**: `ProviderPicker` (⚙ icon, `?provider=`), `PipelineDialog` («Modifica regole…»), the Export page (empty state and «Modifica profili» → `export#profiles`), *Titles format…* under the per-destination international titles option → `export#names`, the Cleanup page (archive option → `cleanup#archive`, with «Regole d'archivio»; the localStorage trick is gone, and the short «no archive root» instruction is repeated there), `AutoModeSuggestion` («Opzioni…» → `automation#auto`), `IntlTitlesReview` → `albums#online`, `HistoryPanel` → `export#history`, `PurchaseList` («Ogni N min» → `automation#purchases`), the Edit panel's «Personalizza campi…» → `albums#fields`.
- **Small fixes**: *Preselected in the Export step* replaces «Abilitata per default»; `settings.scan` is split (`settings.mediaScan` for the media server field); every numeric field has *Ripristina predefinito* (cover side, purchases interval, history retention, threshold, margin, backups to keep); empty states for Notifications, Media servers and Command after export; the *Replace all* confirmation names what is deleted, from the import preview; the i18n keys named after «pipeline» are renamed to `*Rules` (`useCommonRules`, `commonRules`, `rulesOf`, `workspace.runRules*`, `status.rulesPending*`, …; the backend `be.*` keys are generated and untouched).

### 18.15 Lossy sources

Decided on 2026-12-11. MP3, AAC, Opus and Vorbis files are workspace sources that are tagged and exported **without re-encoding**.

- **Accepted** (`core/scan.py`): `.mp3`, `.opus`, `.ogg` (Opus or Vorbis), and an `.m4a` whose codec is AAC (`is_m4a_source`; ALAC keeps being converted, 17.2). They are loaded as they are: no conversion, no staging copy (`core/lossy.py`, `workspace._load`: lossy files skip `_convert_sources` and are read with `lossy.read_lossy`). The scan groups by folder as before: an album with lossless and lossy files is **not split**, it is one album flagged *Mixed lossless and lossy tracks* (`mixed_lossy`, a decision; `lossy_no_analysis`, a note, for every album that has a lossy file) and counts as lossy at export (the stricter rule). The folder browser, the purchases poller and the cleanup (`SOURCE_AUDIO`) know the new extensions. Not done: lossy audio inside a ZIP (the ZIP workspace extracts FLACs only; an Ogg that holds FLAC is not a lossy source and is reported as unreadable).
- **Model** (migration 0028, `Track`): `lossy`, `codec` (`mp3`, `aac`, `opus`, `vorbis`), `bitrate` (kbps, average; for Opus the bytes of the audio pages over the duration), `bitrate_mode` (`cbr`, `vbr`, `abr`, None when unknown) and `vbr_quality` (the LAME `-V` preset when the LAME header carries it). `bit_depth` is 0 and `audio_md5` empty. `summary.py` gives each album `source_kind` (`lossless` | `lossy` | `mixed`) and `source_summary` (`FLAC 24 bit/96 kHz`, `MP3 320 kbps CBR`, `MP3 V0`, `AAC 256 kbps`, `Opus 160 kbps`; a mixed album joins both parts), and each track `lossy`, `codec`, `bitrate`, `format_label`. The album `format` shows the summary for lossy and mixed albums, unchanged for lossless ones.
- **Tags** (`lossy.read_lossy`): the existing readers, `convert._id3_to_tags` / `_mp4_covers` / `_finish` and `lossy_encoder.atoms_to_tags`, plus the inverse of the frames `build_id3` writes that they left as raw names (the MusicBrainz `TXXX` descriptions, the `UFID` recording id, `TDOR`/`TORY`, `TPE4`, `TMED`, a non-ISO `TXXX:DATE`) and Vorbis comments for `.opus` / `.ogg` (`METADATA_BLOCK_PICTURE` becomes a picture). `original_tags` is what the file had.
- **Export, no re-encoding** (`core/export/lossy_copy.py`, `planner.py`, `runner.py`): `lossy.destination_ok` allows MP3 -> the MP3 destination, AAC -> Phone with codec AAC, Opus -> Phone with codec Opus; Vorbis, FLAC, Reduced FLAC, MP3 for a non-MP3 source and Phone with another codec (ALAC included) are skipped for the album with the plan note `plan.lossy_no_reencode` (the notes list, never a warning; `plan.lossy_copied` says what is copied). The album is skipped on a destination when ANY of its lossy tracks cannot go there; its lossless tracks (mixed album) follow the destination as usual. Covers, extra files, manifest, playlists, `.lrc`, checksums and the split check only run for the destinations the album really goes to. The plan view adds `lossy_albums` (`kind`, `summary`, `exported`, `skipped` per album) and `PlanItem.lossy`. The file is copied (temp file, atomic rename, cancellable) and its tags and cover are rewritten by `write_id3` (version and ID3v1 from the encoder profile), `write_mp4_tags` or `write_opus_tags`; the cover options of the destination apply. ReplayGain: nothing is measured (`_rg_requests` and the stage skip lossy jobs); the source's `REPLAYGAIN_*` / `R128_*` tags are kept, and removed (`strip_gain_tags`) when the destination's ReplayGain is Off.
- **Verification** (`verify.verify_lossy_copy`): the audio payload of the output equals the source's. MP3: the sha256 of the MPEG frames between the ID3v2 tags (header size, several tags, footer) and the trailing ID3v1 / APEv2 (`lossy.mp3_payload_bounds`). AAC: the sha256 of the top-level `mdat` boxes. Opus and Vorbis: the sha256 of the PCM `ffmpeg` decodes (`_decoded_pcm_hash`), chosen over comparing Ogg packets because rewriting the comment header re-paginates the pages while the decode of unchanged packets is deterministic. Then the tags and the cover read back are compared with the intended ones through the existing helpers (`_verify_id3`, `_verify_mp4_meta`, and `_verify_opus_meta`, extracted from `verify_lossy`). `verify.payload_differs` is the failure.
- **Checks**: integrity (`IntegrityManager._check_one`) runs `run_original_test`, a complete `ffmpeg -v error` decode, and stores `ok` or `corrupt` (no MD5 concept, so never `unverifiable`); analysis is never queued for a lossy track and its status is `na` (`analysis_job.effective_status`; the album analysis counts `na`; the track `message` is `analysis.lossy_na`); the destination check skips lossy tracks in the MD5 index (the folder check, "already present", still applies, by path; no duplicate search). Cleanup and archive are unchanged. `GET /api/tracks/{id}/audio` serves a lossy track with its own MIME type.
- **UI**: *Workspace > By album* has a *Source* column (`SourceBadge`: *Lossless* / *Lossy* / *Mixed*, with icon and colour, then the summary); the album header meta line and the *Album info* popover show the same (the analysis row says *Not applicable (lossy source)*); the Export page shows the badge on each album row and, once the plan is computed, a block `plan-lossy` with where each lossy album is written and which destinations are skipped, beside the plan notes. All new strings are in both catalogs (`source.*`, `export.lossy*`, `status.analysisNa`, `analysisStatus.na`, and the `be.*` mirror of the backend messages).
- **Samples and tests**: `scripts/make_samples.py` adds one MP3 purchase (`Acquisti/Amazon/Lena Moss - Paper Boats`, 3 tracks, 320 kbps CBR, ID3v2.3, cover); the existing samples are unchanged. `backend/tests/test_lossy.py`, `frontend/e2e/lossy-source.spec.ts`. An AAC `.m4a` used to be refused at conversion (`convert.lossy_m4a` is now unreachable); the tests of 17.2 that expected it were updated.

### 18.16 Tag schema

- **Model.** One setting, `tag_schema` (`core/tag_schema.py`): `required` and `recommended` tag lists, edited in Settings › Albums and tags › Tags. Required tags raise a decision when missing (a missing `TRACKNUMBER` still blocks the export); recommended tags are kept and reported as a note (`rule.tag_recommended_missing`, finding key `tag_recommended:TAG`, a `focus` action, never counted). Every other tag is removed by the `tag_whitelist` rule. The tags FlacFlow's own tools write (`*_INTL`, lyrics, sort keys, `COMPILATION`) are *managed*: the whitelist keeps them whatever the schema says.
- **Rules.** `tag_whitelist` and `check_required` have a `from_schema` parameter; when on, `providers.load_book` replaces their tag lists with the schema's (`tag_schema.resolve_params`: whitelist = required + recommended + managed; required check = required, plus the recommended list for the note). The recommended warnings carry the rule name `check_recommended` (severity `info`, tier note) so nothing that looks for `check_required` sees them. `folder_check.required_tags` resolves the schema the same way. Provider pipelines may keep their own lists (`from_schema` off).
- **Defaults and migration.** Required = the former `REQUIRED_TAGS`; recommended = `GENRE`, `ORIGINALDATE`, `LABEL`. Migration 0029 builds the schema from the Common rules of the install (required = its enabled `check_required` tags; recommended = the defaults plus what its whitelists kept beyond that, except the managed tags) and sets `from_schema` on the Common `tag_whitelist` / `check_required` rules; the downgrade switches it off. The seeded whitelist used to strip `GENRE` and `LABEL`, which also made the `check_consistency` of those tags dead; with the schema they survive.
- **Scope: album-wide tags.** Every tag of the schema has a scope, track or album. The schema carries a third, ordered list, `album` (`{required, recommended, album}`): the album-wide tags, which are (a) the album fields of the Edit panel, in the owner's order (18.12), and (b) the tags the `check_consistency` rule compares across tracks (its `from_schema` parameter, resolved by `tag_schema.resolve_params` to the `album` list; its `missing_is_difference` list stays its own). `normalize` / `validate_schema` de-duplicate it and add any album tag that is neither required, recommended nor managed to `recommended`, so the whitelist can never strip what the panel shows (MOOD as an album field is kept). A schema without `album` (an older client or document) keeps the default album tags it still has, or the legacy `album_fields` setting when one is stored. Migration 0031 builds `album` from the install's `album_fields` setting (or the default, which now includes `ORIGINALDATE`), adds the missing tags to `recommended` (never a managed one) and sets `from_schema` on the Common `check_consistency` rule only; the downgrade switches it off. Nothing the install keeps is removed; an install gains `ORIGINALDATE` as an album field only if it never customised the list.
- **Settings file / backup.** `tag_schema` (with `album`) travels in the general section of the settings file; `album_fields` is still written for older readers.
- **Rule form.** With `from_schema` on, the rule editor (`RuleForm`, `SchemaRuleView.tsx`) hides the manual `tags` (and `recommended` for `check_required`) fields and shows the effective list read-only, taken from `GET /api/settings/general` (`tag_schema`, `managed_tags`): chips *Required*, *Recommended* (*Recommended (note only)* for the check) and, for the whitelist, *Always kept*, with a link *Edit the schema*; the rule card shows a line «Follows the tag schema · N required, M recommended». Off, the manual list shows as before.
- **Keep level.** A third list, `keep`: tags the whitelist preserves when present, with no note when they are missing and no part in the coverage view or the online fill (e.g. `ISRC`, MusicBrainz ids that the owner does not fill in). `whitelist_tags` = required + recommended + keep + managed; a tag that is also required or recommended is not listed under `keep` (the higher level wins), and an album-wide tag is never `keep` (album-wide implies recommended). The Tags form has a third list and an «only keep» button on non-album-wide rows; an older client that sends no `keep` does not wipe the stored one, an explicit empty list does. The whitelist rule's read-only view shows the group «Kept when present».

### 18.17 Tag formats

Decided on 2026-12-11. A **global and permissive** registry of tag formats (`core/tag_formats.py`) decides which values are *clearly malformed*; style choices are never flagged (`03` and `3` are both fine, GENRE and the free-text tags have no rule).

- **Registry**: `FORMATS[tag]` is a pair `(is_valid(value, precision), canonical(value, precision) -> str | None)`; `canonical` is None when the value cannot be repaired without guessing (it is then left alone and not reported). `DATE`: depends on the `date_precision` setting (below); `ORIGINALDATE`: always `YYYY`, `YYYY-MM` or `YYYY-MM-DD` (full dates are kept); ISO timestamps (`2014-01-01T00:00:00Z`), `YYYY/MM/DD`, `YYYY.MM.DD` and `YYYYMMDD` are malformed and canonicalised (a timestamp at midnight of January 1st is a store's «year only» and gives `YYYY`, the `placeholder_year_only` option of the rule). `TRACKNUMBER`, `DISCNUMBER`, `TRACKTOTAL`, `DISCTOTAL`: integers; `3/12` is malformed and splits like the `split_total` rule (the regex is reused; the total goes to `TRACKTOTAL`/`DISCTOTAL` only when the track has none). `COMPILATION`: `0` or `1` (`true/yes/y` and `false/no/n`, the sets of the `compilation` rule, are malformed). `ISRC`: 12 alphanumerics, upper case, no hyphens. `BARCODE`: 12 or 13 digits with a valid check digit (a wrong one is flagged but cannot be repaired). `MUSICBRAINZ_*ID`: lower-case UUID with hyphens (`ALBUMTYPE`/`ALBUMSTATUS` are not ids and have no rule).
- **Date precision**: the global setting `date_precision` (`GET/PUT /api/settings/general`, with `default_date_precision`; exported and imported with the settings file; 400 on another value): `year` (default, recommended) writes DATE as `YYYY`; `full` as `YYYY-MM-DD`, or `YYYY` when the day is unknown (a bare `YYYY-MM` is flagged but not repaired); `keep` accepts `YYYY`, `YYYY-MM` and `YYYY-MM-DD` and only fixes timestamps and other separators. It applies to DATE only. UI: *Settings > Albums and tags > Formats* (`FormatsForm`).
- **Rule**: `normalize_date` is a thin wrapper over the registry (`normalize_value`): a value is rewritten only when it is malformed, to its canonical form. The precision is not a rule parameter stored in the DB: `providers.spec_of` / `resolve_params` inject `date_precision` into the params when the book is loaded (and for the ad hoc rules of the rule tester); run alone, the rule keeps its older behaviour (`keep`).
- **Findings**: an always-on check, independent of the pipeline and of the rule being in the rule set (like `disc_total`): one `format:TAG` finding per tag with a malformed and repairable value on the current tags (`summary.format_items`), tier decision for DATE and note for the others, with the `apply` action `POST /api/albums/{id}/normalize-format {tag}`. The endpoint rewrites the tag on every track of the album as ONE undoable changeset (`label.normalize_format`), 400 for a tag with no format, 409 `format.nothing_to_fix` when nothing is malformed and 409 `format.export_running` during an export. Under the default `year` precision a DATE like `2014-03-07` is therefore a decision with a one-click fix; choose *Keep as is* to accept it.
- Tests: `backend/tests/test_tag_formats.py`.

### 18.18 Tag coverage

- **Why.** The schema (18.16) says which tags a track should have; the coverage shows whether the library really is uniform, so it does not end up with `GENRE` on part of the albums only.
- **Backend.** `GET /api/tag-coverage` (`api/coverage_routes.py`, `core/tag_coverage.py`; needs a loaded workspace, like the other routes) reads the current, overlay-aware tags of the workspace in one pass over the tracks, grouped by album, and returns `{albums_total, tags: [{tag, level, complete, partial, missing, album_ids_partial, album_ids_missing, fillable}]}` in schema order (required first). A tag is present on a track when it has at least one non-blank value (the test of `check_required`). An album is *complete* for a tag when every track has it, *missing* when none does, *partial* otherwise.
- **UI.** Tools › *Tag coverage* opens `TagCoverageDialog` over the Workspace (route `/` with `?coverage=1`, so the tool is a dialog, not a page): one row per tag with the level badge, a stacked bar (complete / partial / missing, with a text alternative such as "18 of 26 albums complete") and the counts. A row closes the dialog and sets `?missing=TAG`: the *By album* list then shows only the albums that miss the tag or have it on some tracks, under a dismissible banner "Showing the N albums missing TAG · Clear" (Clear removes the param; the filter is linkable and survives a reload). The filter applies to *By album* only: *All tracks* has its own filters and is not affected (choosing a tag switches to *By album*). The dialog links to Settings › Albums and tags › Tags.
- **Tests.** `backend/tests/test_tag_coverage.py`, `frontend/e2e/tag-coverage.spec.ts`.

### 18.19 Online fill

- **Why.** The tag schema (18.16) says which tags an album should have; most missing ones (original date, label, genre, MusicBrainz ids) exist at MusicBrainz and iTunes. The fill proposes them for the user to tick: guided, never automatic, and not a Picard-like tagger: the album match stays simple. Checking values that are already there is the on-request validate mode below.
- **Tables.** The fill tables (single fill, «Looks different», bulk fill) share `components/reviewTable.ts` (`RT`): fixed layout with a `colgroup`, a neutral header rule, cells `px-3 py-2`; the row of the finding's own field (`data-first="1"`) has a light blue background and an inset left accent instead of an outline.
- **Backend** (`core/online_fill.py`, `api/online_fill_routes.py`). `GET /api/albums/{id}/online-fill?release=&q=` runs on demand (never in the pipeline, never when a workspace opens) and returns `{release_candidates, chosen, confirmed, by_barcode, barcode, fields, errors, sources, asked}`: the matched release and the ranked candidates (the `Release.view()` shape of 18.10), the per-source errors and the proposed fields. Only artist, album, track count and barcode are sent, never a path or file name.
- **Identity.** Barcode first: when a track has a valid `BARCODE` tag, MusicBrainz (`release?query=barcode:`) and iTunes (`lookup?upc=`) are asked for it and a hit is full confidence (`by_barcode`). No hit, or a `release` the barcode did not find: `find_release` (18.10), whose iTunes search also falls back to the plain `search?entity=album&term=artist album` when the artist search finds no usable album. The release the user picks (`release=`) is stored in `albumrelease` (`db.models.AlbumRelease`, migration 0030: one row per album, plain ints like `FindingDismissal`, deleted when the workspace closes and, after a partial cleanup, for the albums that are gone); without `release=` the stored one is used, and the international titles review starts from it too. Storing is the only side effect of the GET (a workspace row, no tag is touched).
- **Proposed fields.** A tag is offered only when it is (a) in the tag schema, required or recommended (the schema is the single switch: ids, `BARCODE`, `CATALOGNUMBER`, `COMPILATION` appear only if the owner added them), (b) fillable (`ORIGINALDATE`, `DATE`, `ALBUMARTIST`, `COMPILATION`, `LABEL`, `CATALOGNUMBER`, `BARCODE`, `MUSICBRAINZ_ALBUMID`, `MUSICBRAINZ_RELEASEGROUPID`, `MUSICBRAINZ_ARTISTID`, `GENRE`) and (c) blank on at least one track. A field is `{tag, value, source, release, level, ticked, track_ids (the tracks that lack it), scope: album|tracks, current}`. `level` `group` (`ORIGINALDATE`: the MusicBrainz release group's first-release-date, offered for any matched MusicBrainz release) and `hint` (`GENRE`: iTunes `primaryGenreName` or Discogs genre) need no confirmed edition; every `edition` field (the rest: date, artist credit, label, catalogue number, barcode, ids) needs a CONFIRMED release, i.e. full confidence or the one the user picked. The first release that gives a usable value wins (the match first, then the other sources' chosen releases). Values go through `tag_formats.canonical(tag, value, precision)` (new: the value as it should be written, or None); an unusable value (a month-only date under `full`, a non-EAN barcode...) is dropped. `ticked` is true only for a confirmed release and never for `GENRE`.
- **Apply.** `POST /api/albums/{id}/online-fill/apply` with `{edits: [{tag, value, track_ids, source?}]}` writes ONE changeset `cs.online_fill` ("Tags filled from {source} (n tags)"), refused (409 `online_fill.export_running`) while an export runs. A tag must be fillable and in the schema and the value valid for its format (400 otherwise); a track that already has a value is skipped and counted in `skipped` (never overwritten); `tags_written` counts the tags set.
- **Findings and UI.** An action may carry `secondary` (a list of actions of the same shapes, `core/findings.py`). The `tag_missing:TAG` and `tag_recommended:TAG` findings get `secondary: [{type: "review", review_kind: "online_fill", tag, label: "Suggest from online"}]` when `online_fill.offers(TAG, schema)`. `FindingAction.tsx` renders the secondary buttons after the first (`finding-action-secondary`) and opens `?review=online_fill&field=TAG` (`useReview(kind, release?, field?)`). `OnlineFillReview.tsx` (`REVIEWS.online_fill`, size full): the matched release (`ReleaseSummary`), when it is not confirmed «Is this your album? Use it» plus a select to pick another release (picking asks again with `release=`), when nothing matched one line naming the sources asked and a search box (`q=`); then one row per field `field | current | proposed | source | checkbox`, the field of the finding first and outlined, then *Apply selected (n)* (disabled while an export runs) and *Close*. The lookup is cached by the server like the intl one.
- **Reliability.** Full confidence needs the release date and track count to agree (18.10); a barcode hit is exact. An unconfirmed match offers nothing until the user presses *Use it*. Ids come from the matched MusicBrainz release, so they are exact only once the edition is right.
- **Low confidence shows nothing.** A match that is neither confirmed nor the user's pick may be another album, so it offers NO field rows at all (not even the release-group `ORIGINALDATE` or the genre hint): only the release summary, «Is this your album? Use it», the select to pick another release and the search box. (The first version still offered those two unticked.)
- **Validate mode** (on request only; never a finding, never a strip line). `GET /api/albums/{id}/online-fill?mode=validate` (same lookup, caching and identity as the fill) also returns `differs`: the values that are already there and probably wrong, `{tag, value (remote, canonical), current, source, release, severity: info|warn, reason: year_differs|value_differs|count_differs, track_ids, scope, ticked: false}`. Entry point: the album page's ⋯ menu, «Check against online databases» (`?review=online_fill&mode=validate`). Warnings, not corrections: nothing changes unless the user ticks *Replace* on a row (group «Looks different from the online data» under the missing-field rows).
  - **Which tags** (`core/tag_compare.py`): `DATE` (compared at the coarser precision, flagged only when the year differs AND is not an original year of the album, local or MusicBrainz `ORIGINALDATE`: a reissue is legitimate), `ORIGINALDATE` (year, exact), `TRACKTOTAL` (the release's track count, one-disc albums only) and `DISCTOTAL` (numeric), `ALBUMARTIST` and `LABEL` (folded text). `GENRE` is never compared (taste); `TITLE`/`ARTIST`/`ALBUM` are not compared (the international titles review covers names). Only tags in the schema; a missing remote value or a missing local one is never a difference.
  - **Normaliser.** Both values go through `tag_formats.canonical`, then a folded form: NFKC, casefold, diacritics removed, punctuation and whitespace collapsed, `&` = `and`, a leading «The» dropped, `feat./ft./featuring` and what follows removed (`rules/split_feat.py` patterns), trailing edition qualifiers removed (Remastered, Deluxe Edition, years in brackets, plus `intl_titles._QUALIFIER`); a label also ignores company words (Records, Music, Ltd...). A multi-valued tag matches when any value or the joined values equal the remote one, or the track's `<TAG>_INTL` value. A text tag whose script differs from the remote one (CJK or other non-Latin local, Latin remote, `core/scripts.py`) is never reported. `severity`: dates `warn` unless one year off; totals `warn`; `ALBUMARTIST` and `LABEL` always `info`.
  - **Confirmation.** Only CONFIRMED releases speak (full confidence, a barcode hit or the user's pick); an unconfirmed match gives no `differs` (and no fields). Since a wrong local `DATE` itself lowers the confidence of a store match, such an album is checked reliably only through its barcode or after the user picks the release.
  - **Replace.** The apply edit takes `replace: true`: it overwrites the present value of that tag on the listed tracks, only for the compared tags that are in the schema (400 `online_fill.tag_invalid` otherwise), values through `tag_formats`, one undoable changeset, 409 while an export runs. Without `replace` the apply still never overwrites. Differs rows are never ticked by default.
- **Tests.** `backend/tests/test_online_fill.py` (mocked network), `backend/tests/test_tag_compare.py` (comparator tables), `backend/tests/test_online_validate.py` (validate endpoint, replace), `frontend/e2e/online-fill.spec.ts`.

### 18.20 Bulk online fill

- **Why.** The single-album fill (18.19) is right for one album; to avoid a library with `GENRE` on half of the albums the owner needs one tag filled across many albums, safely. The bulk fill is the same lookup run over many albums in the background, with a review before anything is written.
- **Job** (`core/online_fill_job.py`, `api/online_fill_job_routes.py`; `OnlineFillJob`, `app.state.online_fill_job`). `POST /api/online-fill/job {tags: [...]|null, album_ids: [...]|null}` starts a user-triggered background job (same shape as the lyrics job: one thread, cancellable, `onlinefill.progress` / `onlinefill.finished` on the event bus). `tags` are the tags to look up (each must be fillable and in the schema, 400 otherwise; null = every fillable tag of the schema); the albums are those with at least one track lacking one of them (`album_ids` narrows them; 404 `online_fill.job_none_matching` when there are none). One job at a time (409 `online_fill.job_busy`); refused while an export or a cleanup runs (409 `online_fill.job_other_running`), checked under `JOB_SLOT`. The albums are looked up one after the other with `online_fill.lookup` (not duplicated: the same identity, barcode-first, throttling and confidence as 18.19; a release the user stored for the album is used), because MusicBrainz allows 1 request per second.
- **What it collects.** Nothing is written by the job. For each album: a CONFIRMED match (full confidence, a barcode hit or a stored pick) with at least one proposed field among the requested tags becomes `status: matched` with its `fields` (the shape of 18.19: `tag, value, source, level, ticked, track_ids, current`; `ticked` as in the single fill, `GENRE` never). Every other album is `status: needs_look` with a `reason`: `no_match`, `low_confidence` (a release was found but is not certain), `source_error` (no match and a source failed, or the lookup raised: one album never stops the job) or `no_fields` (confirmed, nothing for the tags). `GET /api/online-fill/job` returns `{state: idle|running|done|cancelled|error, running, done, total, current, tags, error, summary: {matched, needs_look, proposals}, items}`; the items grow while the job runs. `POST /api/online-fill/job/cancel` stops after the current album (what was collected stays). The results live in memory and go with the workspace (`before_close` cancels the job and clears them); applied proposals are dropped from them.
- **Apply.** `POST /api/online-fill/job/apply {edits: [{album_id, tag, value, track_ids, source?}]}` writes the ticked proposals of the whole batch as ONE changeset `cs.online_fill`, so one Undo takes it all back. The guards are those of the single apply (`core/online_fill_job.apply_edits` uses `online_fill.check_edit`): tag fillable and in the schema, value through `tag_formats`, a track already holding a value is skipped (never overwritten, counted in `skipped`), a track not in its album is a 400 (the whole batch is refused, nothing is written), 409 `online_fill.export_running` while an export runs.
- **UI.** `TagCoverageDialog` rows with fillable tags and albums to do get *Fill from online* (the row stays a button that filters the list) and the footer has *Fill all missing tags from online*; both start the job and close the dialog. `GET /api/tag-coverage` rows now carry `fillable`. The JobsBar shows *Online fill* with progress, a *Review results* link and Stop (`useRunningJobs`); when the job ends a toast offers *Review results*. `BulkFillReview.tsx` (a full-size dialog, `?bulkfill=1` on the Workspace route, so it is linkable and reachable from the toast and the JobsBar): a table grouped by album `album | tag | current | proposed | source | checkbox`, *Select all recommended* / *Clear selection*, *Apply selected (N)* (disabled while an export runs), and a *Needs a look* section listing each album with the reason and a link to `?review=online_fill` for it.
- **Time.** About 2 to 4 requests per album (barcode or search on MusicBrainz and iTunes, the MusicBrainz release detail), with MusicBrainz at 1 request per second: roughly 5 to 10 seconds per album, so about 2 to 4 minutes for 26 albums.
- **Tests.** `backend/tests/test_online_fill_job.py` (mocked network), `frontend/e2e/bulk-online-fill.spec.ts`.
