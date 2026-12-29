# FlacFlow architecture

## 1. Goal

FlacFlow prepares purchased albums for a music library. The Library also lets collectors browse and play existing copies. A workspace reads a folder of originals, holds proposed changes to tags and covers, and exports copies under the user's naming and encoding rules. Cleanup is a separate operation. For a first purchase, follow [Getting started](guide/getting-started.md).

See [product principles](PRODUCT.md) for the decisions this architecture supports.

| To understand | Start here |
| --- | --- |
| How edits become files | [Workspace](#3-workspace), [rules](#4-providers-and-rules), [export](#6-export) |
| Where code runs and state lives | [Runtime](#8-runtime-architecture), [state ownership](#11-state-ownership), [jobs](#14-workspace-services-and-jobs) |
| How outputs are checked | [Quality checks](#12-quality-checks-and-storage-boundaries), [export artifacts](#13-import-enrichment-and-export-artifacts), [audio processing](#17-audio-processing-and-export-integrations) |
| How album data is maintained | [Metadata editing](#18-metadata-editing-and-album-operations), [tag schema](#1816-tag-schema), [online fill](#1819-online-fill-and-edition-comparison) |

## 2. Storage roots

| Root | Use |
| --- | --- |
| Source | Purchases, ZIP archives and FLAC images with CUE sheets. Scanning, editing and exporting read the originals. Cleanup can move or remove originals when the workspace and export qualify. |
| Export | Folders where profiles may publish tracks, covers and sidecar files. Each destination has a base folder within an allowed root. |
| Config | SQLite database, pictures indexed by content hash, thumbnails, spectrograms, staging, backups and administrator-installed hooks. |
| Archive | Optional storage for the original purchases. Each archive rule chooses a destination within an allowed archive root. |
| Reference | Optional read-only music folders available to Compare and Folder check. |

In a container these are paths inside the container. A bind mount can expose a host folder under a different name. The local launcher takes native source, export and config paths and checks that they are separate. See [Deployment](guide/deploy.md#volumes) and [Run FlacFlow from source](guide/local.md).

## 3. Workspace

The workspace compares albums locally after loading. It indexes complete audio
checksum sets with their formats, release identifiers, selected editions,
barcodes with ordered titles, and artist/title pairs independently. A match
on one criterion never extends a group formed by another. Duration agreement
adds context to an existing match. The user chooses which copies to preview.
The export planner checks destination paths independently of these hints.

### 3.1 Lifecycle

One workspace owns the current purchase. Opening it starts a background load that scans tracks, stages files requiring extraction or conversion, reads their tags and audio properties, and saves the results. After loading, the server evaluates provider hints and queues integrity and destination checks. An interrupted load is reported on restart. A successfully loaded manual workspace can be reopened in its saved state.

Closing a workspace with unexported edits requires confirmation. Closing discards the session's edits and releases its staging files. Partial cleanup removes eligible tracks and leaves the remaining albums open. Loading the folder in a new session reads the originals again.

### 3.2 Grouping into albums

A folder containing audio files normally becomes an album. Disc folders such as `CD1` and `Disc 2` can form one album under their parent. A configurable regular expression recognizes the folder names and supplies a suggested disc number when the tag is missing. Tracks can be moved between albums, and albums merged, within the workspace. These changes affect grouping in the database.

### 3.3 Overlay and history

For each track, the database holds its source identity, original tags and picture references, and the values used for export. The overlay records a changeset with before and after values for an edit. A bulk edit is one undo step. The timeline has a cursor, so making a new edit after Undo replaces the available redo steps. Reverting a track restores its original metadata. Export and source cleanup have their own run records and filesystem effects.

### Guided album normalization

The browser compiles choices into the same metadata review request for preview and apply. The optional JSON draft belongs to the album. Saving or discarding it checks its version under the overlay mutation lock and leaves history untouched. The decision digest covers track state, edition, schema, precision, rules and providers. The full review digest adds export and encoder profiles. Reopening after a profile change keeps the decisions and computes a fresh projection. Catalog evidence is verified against the full digest on the server. A saved draft cannot authorize an expired offer.

The matrix projects the current and proposed workspace through the export planner, with a separate view of rule effects. Applying checks the history head, album revision, draft version, artwork digest and catalog offers, then records one changeset and clears the draft in the same transaction. Source files are read-only throughout the review.

## 4. Providers and rules

### 4.1 Model

A provider represents a store or another source with a recognizable naming or tagging convention. Its ordered rules run first. A per-provider setting controls whether the Common rules run afterward. Assignment belongs to the album. An operator can assign the provider directly or use the recognition result in §14.10.

### 4.2 Rule types

| Task | Examples |
| --- | --- |
| Read tags from names | `tag_from_path` maps named regex groups to tags. The OTOTOY rule can obtain disc, track and title from `2_01_Return`. |
| Normalize tags | `normalize_keys`, `normalize_unicode`, `normalize_date`, `split_total` and `compute_totals` handle spelling, text, dates and numbering. Splitting `3/12` retains the total and reports a conflict with a different existing total. |
| Transform values | `strip_patterns`, `tag_replace`, `tag_case`, `tag_set` and `pad_numbers` work on selected fields. `split_feat`, `sort_tags` and `compilation` use artist or album context. |
| Select metadata | Whitelists and blacklists filter tag keys. Picture policy controls embedded pictures separately. |
| Check the result | Required-field, consistency and numbering checks report issues on projected tags. Schema-driven rules use the current lists described in §18.16. |

The [rule reference](guide/rules.md) lists the available parameters and seeded pipelines.

### 4.3 Execution

Rules evaluate album and track values in memory. Preview shows the additions, removals and changes alongside the checks. Applying the preview records the changes in the overlay. Online metadata searches run as separate workspace actions so a rule preview can be reproduced without contacting an external service.

### 4.4 Provider suggestion

A suggestion combines filename matches with evidence from tags, folders and the ZIP name. The interface exposes the reason so the user can distinguish a characteristic store tag from a generic track-number pattern. Automatic assignment also requires separation from the runner-up (§14.10).

## 5. Tag grid

The album page and *All tracks* edit the same track records. Each row has an identity independent of its position in the view. A bulk edit uses the selected track IDs. Album- and disc-level operations group that selection before calculating values such as track totals. A mixed-value field can therefore apply one new value to several tracks without changing other fields.

Copy and paste inside the grid preserve multiple values and pictures. TSV text supports interchange with spreadsheets. A paste produces one changeset. Original values remain available for comparison. See [Workspace](guide/workspace.md#tag-grid).

## 6. Export

A profile can use four destinations. FLAC preserves the source PCM, MP3 encodes with LAME, Phone produces Opus, AAC or ALAC, and Reduced FLAC can limit rate and depth. Compatible lossy sources follow the copy rules in §18.15. Each destination has a path template, base folder and cover settings.

### 6.1 Template

A template renders the path below a destination base from effective tags and derived fields such as `year`, `multidisc`, `provider` and `ext`. For example, `{albumartist|artist}/{album}/{multidisc?Disc {disc}/}{track:02}. {title}` takes the first available album artist or artist, adds a disc folder for a multidisc album and pads track numbers. The destination supplies the file extension. Functions are described in §17.4.

Rendering normalizes Unicode and sanitizes each segment for the target filesystem. A slash in a tag value goes through the replacement table. Only literal template separators create directories. The planner checks the final paths for collisions. See [Templates](guide/templates.md).

### 6.2 Export plan

The planner evaluates the selected albums, profile and destinations against the current filesystem. It lists proposed tracks and sidecars, flags missing variables and duplicate output paths, and reports files already present. The operator chooses how to handle existing files before starting. The server validates the preview token when the run starts. Changing an input that affects the plan requires another preview.

### 6.3 MP3 encoder

FFmpeg decodes audio to PCM and pipes it to LAME. The default profile uses VBR `-V 0` with bitrate bounds of 64 and 320 kbps. Rates above 48 kHz are reduced, with 88.2/176.4 kHz sources going to 44.1 kHz and 96/192 kHz sources going to 48 kHz. Reducing the bit depth uses dither. The ID3 writer maps track and disc numbers and totals to `TRCK` and `TPOS`, album artist to `TPE2` and custom text fields to `TXXX`. ID3 version and encoder options belong to the profile.

### 6.4 Execution and recovery

The runner writes each output to a temporary file in its destination folder before publishing it. A process gate bounds concurrent encoding and integrity work. The server emits progress through Server-Sent Events (SSE) and records each item's outcome. Cancellation can leave completed outputs on disk.

Recovery rebuilds the interrupted run's plan and checks existing outputs against the SHA-256 values recorded for that run. It keeps matching files and can publish missing ones using hard links, which require support from the destination filesystem. A changed input or an existing file without a matching recorded hash requires a fresh export preview. See [Export](guide/export.md).

### 6.5 Export profiles

An export profile stores per-destination templates, folders, codec and cover options, verification and optional sidecars. The MP3 destination references a separate encoder profile. Choosing a subset of destinations or albums for a run leaves the saved profile available for the next purchase.

## 7. Screens

The purchase queue feeds the workspace one purchase at a time. Version integration and multi-artist review record changes in the workspace overlay. Export audit compares planned and existing copies and can narrow a new preview to a single destination. Listening to copies and applying player EQ do not modify audio files.

The [Library](guide/tools.md) indexes copies separately from the active workspace. It supplies search, playlists and optional Subsonic playback. Refresh reuses unchanged track metadata and search facets when the album context stays the same. A refresh caches a SHA-256 digest of each complete file. File signatures include device and inode numbers, but comparisons with the index ignore them because FUSE mounts reassign them. Playback requires an allowed root and a matching path, size and mtime. A cached digest also requires the same ctime. A new track, or one without a digest, can take it from a verified export with the same path, size and mtime. Otherwise the scan reads the whole file. When size, mtime or ctime changes, only matching bytes at the same path preserve a track ID. If the root identity changes, refresh must recognize at least one previous track before publishing. It keeps absent tracks, along with the old root identity, until someone removes them or the files return. A change to the derivation of indexed fields requires a header revision bump or a migration to rebuild them.

*Workspace* owns the purchase browser, album and track views, and the cross-album review. *Export* and *Cleanup* are steps in that workspace. *Tools* opens operations such as Compare, Folder check, Apply structure and tags, and Export history. *Settings* holds configuration that survives the session. A shared jobs bar exposes progress while the user navigates. See [Tools](guide/tools.md) and [Settings](guide/settings.md).

## 8. Runtime architecture

| Component | Responsibility |
| --- | --- |
| `backend/flacflow/main.py`, `api/` | FastAPI application, HTTP routes, SSE, static frontend delivery, and startup and shutdown of job managers. |
| `core/workspace.py`, `core/overlay.py`, `core/rules/` | Load and group purchases, track edits, preview and apply provider and Common rules. |
| `core/template.py`, `core/export/` | Render filenames, plan writes, encode or copy audio, publish outputs and verify them. |
| `core/jobslot.py`, `core/procgate.py`, `core/events.py` | Coordinate incompatible jobs, limit parallel subprocesses and report state changes. |
| `db/` | SQLModel records in SQLite, WAL journaling and Alembic migrations at startup. |
| `frontend/` | React and TypeScript interface built with Vite. TanStack Query fetches server state. TanStack Table supports track editing. |

A long-running job belongs to the server process. The browser issues requests, follows events and fetches the latest job state after a reload. The workspace and export records have longer lifetimes than in-memory progress notifications.

## 9. Development and local operation

For development, Vite can serve the frontend and proxy API requests to the Python server. For local use, `python -m flacflow` serves the built frontend and API on loopback. The standalone packages include the runtime, interface and audio tools. The desktop helper can open the same local interface in a system webview and stop the server when the window closes. `--demo` generates sample purchases and uses temporary configuration and export folders. The container entrypoint applies the configured user, group and umask before starting Uvicorn. See [Development](guide/development.md) and [Standalone downloads](standalone.md).

## 10. Deployment boundary

The server works with the filesystem permissions of its process. For container deployments, mount only the source and destination trees needed by the installation. Operators control access through the network or an authenticating reverse proxy. State-changing API calls require the `X-FlacFlow: 1` header. The allowed-host setting controls which Host headers the server accepts. See [Deployment](guide/deploy.md).

## 11. State ownership

| Lifetime | Examples |
| --- | --- |
| Installation | Providers, rules, export and encoder profiles, tag schema, backup schedule |
| Purchase inbox | Processed, ignored, deferred and needs-attention entries tied to the purchase on disk |
| Open workspace | Original and effective tags, changesets, integrity and analysis results, finding dismissals, selected release |
| Export run | Requested destinations, per-file outcomes and recovery data |
| Browser | Interface language, column layouts and view preferences |

A fresh workspace derives the album from its source files. A separate export history records activity for inspection. Current destination contents determine conflicts.

## 12. Quality checks and storage boundaries

### 12.1 Integrity check

`flac -t` decodes the whole FLAC and checks the STREAMINFO audio MD5 when present. A decoding error or MD5 mismatch marks a track corrupt. Successful decoding with a missing MD5 leaves the source *unverifiable*. For a converted source, verification also checks that the original decodes. Lossy sources receive a full FFmpeg decode. Results are cached against size and mtime. A manual recheck can bypass the cache. Forcing a corrupt track through export requires an explicit choice and affects cleanup eligibility.

### 12.2 Spectral analysis

Analysis samples windows of PCM to estimate the spectral cutoff and inspect the low bits of high-bit-depth sources. A sharp cutoff or eight consistently zero low bits can flag a suspected upsample or padded 16-bit recording. These signal characteristics leave the source and mastering history uncertain. The spectrogram and levels measurements (§17.6) provide additional evidence. See [Quality](guide/quality.md).

### 12.3 ReplayGain

A destination can write track gain or track and album gain. FFmpeg measures EBU R128 integrated loudness and true peak. Album gain uses the tracks in sequence. FLAC uses Vorbis comments, MP3 uses `TXXX`, and AAC and ALAC use MP4 freeform atoms. Opus `R128_*` gain uses Q7.8 values referenced to −23 LUFS. The measurement supplies playback metadata and leaves the audio level unchanged.

### 12.4 Verification and comparison

For verified audio replacements, the worker verifies the temporary file before publication. Output verification reads audio and metadata using checks appropriate to the codec. For example, a lossless FLAC checks the audio MD5 or decoded PCM, tags and pictures. MP3 verification checks decoding, duration within encoder tolerance, ID3 settings and the expected frames. A failed verification appears on the item and restricts cleanup.

Compare matches a reference to a workspace track using tags and duration, with manual correction available. *Match by sound* compares short decoded introductions across frequency bands within a 1.5-second duration window. The user confirms those suggested pairs. Compare produces a temporary export under the chosen profile. Besides tags, artwork and codec settings, it compares lossless PCM or aligns decoded lossy audio and measures fidelity against the source. The SNR and loudness tolerances depend on the codec. MP3 uses 1 dB and 0.2 LU, AAC 1.5 dB and 0.2 LU, and Opus 2 dB and 0.3 LU. This permits small differences between encoders and dithered runs. See [Tools](guide/tools.md).

### 12.5 Run records and cleanup eligibility

Export history records source identities, paths, run dates and file details. Cleanup uses the items from the selected workspace run and checks the current state of the sources and overlay. It can therefore distinguish an album that still matches its export from one that has since been edited. Before permanent deletion, the preview and the cleanup job check the requested output hashes and require a verified full-quality copy for each source. A skipped FLAC requires an audio comparison. Converted originals and ZIP purchases have a separate SHA-256 captured at import. A forced track is ineligible for deletion. A whole-folder operation inventories hidden entries too. Unexported audio or an uncertain entry restricts cleanup to individual eligible tracks. ZIP deletion requires qualifying exports for all its audio members. CUE cleanup can remove tracks from the workspace and leaves the original sheet and FLAC image in place. See the [cleanup guide](guide/cleanup.md) for mode-specific conditions and confirmations.

### 12.6 Configurable export folders

`FLACFLOW_EXPORT_ROOTS` declares the allowed container folders. A destination base must resolve inside an allowed root and clear of protected source, configuration and workspace directories. The guard checks resolved paths and filesystem identity, including device and inode, to detect overlapping mounts. Destinations may share one base. Distinct active bases cannot nest inside one another. Plans detect collisions across destinations sharing a folder.

### 12.7 Archiving the originals

Archive roots are separate from export roots. The archive operation preserves original purchase files, including ZIPs. On one filesystem it can move an eligible album directory as a unit. Across filesystems it copies and verifies before removing the source. Partial albums require per-file eligibility. See §18.6 for routing and conflict policy.

### 12.8 Roots by convention

When the corresponding container variable is empty, the server recognizes a volume mounted exactly at `/export`, `/archive` or `/reference`. On Linux it reads `/proc/self/mountinfo` to detect bind mounts. Elsewhere it falls back to `os.path.ismount`. An ordinary image directory does not enable an optional root. Explicit configuration takes precedence.

### 12.9 Album quality report

The report reads the workspace's saved integrity and analysis results and shows which measurements are available. The browser can download the report as self-contained HTML. The edition view compares the measurements for two albums in the same workspace. It pairs unique title and disc/track matches first, then unique titles, then unique positions. It shows the basis for each suggested pair and keeps unmatched tracks visible. See [Quality checks](guide/quality.md#album-quality-report).

## 13. Import, enrichment and export artifacts

### 13.1 Archive destinations

An archive path must fall inside an archive root and pass overlap checks with source, export and configuration folders. See §12.7 and §18.6.

### 13.2 ZIP import

The source browser can open a ZIP containing FLAC audio. Extraction validates member paths and types, checks available space and enforces limits on entry count, expanded bytes and compression ratio. FLACs, supported images and extras are extracted into a workspace-specific directory under staging. The source identity `purchase.zip!Album/01.flac` refers to an archive member. Readers resolve it through staging. Cleanup handles the original ZIP as a unit.

### 13.3 Normalization and consistency

Unicode normalization and whitespace cleanup give tags consistent representations. Album-level consistency checks compare the effective values across tracks. They can propose the most common value and offer alternatives when counts are close. A preview preserves the original values until applied.

### 13.4 Featured artists

`split_feat` can recognize `feat.`, `ft.` and `featuring` in artist fields. The rule can move guests into the title or a multivalue artist tag, or only report them. Additional separators such as `&` are configurable because they can also occur in a band's name.

### 13.5 Pattern builder

The rule editor can build a `tag_from_path` expression by labeling parts of a sample filename. Its preview applies the same named groups to other tracks so a user can see which names match and what would be captured.

### 13.6 Purchases and notifications

The watcher inspects source folder listings and ZIPs and waits for a new purchase to settle. Notifications can be sent through ntfy, Gotify or a webhook. The inbox and unattended processing are described in §§14.6 and 14.11.

### 13.7 Extra files

The FLAC destination can copy selected extensions, including booklets, cue sheets and images, beside an album. The profile controls which extras to copy. Their filenames undergo sanitization and their paths participate in collision checks.

### 13.8 Provenance manifest

A FLAC profile can write `flacflow.json` with source and provider details, export information and file hashes. The manifest travels with the album. Folder check can use it later on another installation.

### 13.9 Checking existing exports

Library consistency shares the Folder check job slot and cancellation path. It reads a frozen selection of settings, compares metadata and paths without the workspace or export history, and keeps one temporary server report. Only integrity checks support schedules and notifications.

Folder check reads the selected folder and verifies the files and any accompanying manifest or checksum files (§14.4). This also works for files imported from a different library.

### 13.10 Duplicate audio

The destination check looks for matching FLAC audio identifiers on disk (§14.3). A match can identify the same recording under a different filename. The user decides what to do with it.

### 13.11 Phone destination and playlists

The Phone destination uses the profile key `opus` and supports Opus, AAC and ALAC. It has its own base, template, cover and encoder settings. A destination can write an `.m3u8` playlist using relative paths, including disc subdirectories. Playlists are included in preview and conflict handling.

### 13.12 Single-image FLAC with a CUE sheet

An explicitly opened CUE sheet can name one FLAC image in the same folder. The importer validates the sheet and streams decoded PCM into staging, splitting at integer sample offsets derived from each `INDEX 01` at 75 frames per second. Rate, bit depth and channel count are preserved. The first track starts at zero. A declared first-track pregap beginning at INDEX 00 stays with the first track. Tracks and their checks resolve to the staged FLACs. Cleanup removes workspace tracks and leaves the sheet and image in the source folder.

The experimental AccurateRip check is off by default. Enabling it in Settings applies to everyone on the same server. For an eligible complete CD-format import, FlacFlow derives the disc ID from the CD-sector-aligned tracks. It tests v1 and v2 checksums at zero offset against the supplied dBAR file. A disc match requires every track to agree with one record under the same algorithm. See [CUE import](guide/workspace.md#cue-sheets-with-one-flac-image) and [AccurateRip checks](guide/quality.md#check-a-cd-rip-against-an-accuraterip-reference).

## 14. Workspace services and jobs

### 14.1 The workspace is a session

An active manual workspace survives a service restart. Compare sessions and job progress have in-memory state. On close, the workspace manager drops session data and staging files. To decide whether to prompt about unexported edits, it compares effective values with the last successful export in the session, or with the original values for a track that has never been exported. Undo can return a track to its exported state.

### 14.2 How exports use the current destination

A normal export tests the proposed paths against the files present now. Its choices apply to this run. Reorganizing a previously exported library is a separate previewable operation (§14.7). Recovery uses the affected run's records (§6.4).

### 14.3 Destination check at load time

The checker uses the export planner to predict album folders for the active profile. It reports occupied paths and, for full FLAC, searches the first-level template folder for matching nonzero STREAMINFO MD5s outside the intended album folder. This is a bounded header scan, with up to 2,000 FLACs per search folder. A missing MD5 limits coverage. Results are tied to the profile, templates, roots and destinations used for that check.

### 14.4 Folder check

This read-only job can inspect an export or reference folder. It decodes supported audio, checks required tags and cover presence, compares manifest sizes and hashes, and verifies `.ffp` and `.md5` files when present. The downloadable report identifies the affected files and distinguishes missing files from mismatches. The optional identical-audio pass groups files by decoded PCM hash, sample rate and channel count. A daily or weekly schedule runs when the server is available. The most recent scheduled summary persists, while the detailed report is replaced by the next check.

### 14.5 History for information only

*Tools › Export history* lists runs and files. Retention defaults to 90 days. Zero disables age-based pruning. Clearing a history entry removes its record and leaves the music files on disk. A Library scan can reuse the checksum of a verified export after matching its path, size and mtime. This saves a full read and has no effect on exports or cleanup.

### 14.6 Purchase inbox

The watcher recognizes purchase folders and ZIPs under the source, including individual purchases inside a top-level store folder. It bases discovery on what exists on disk. Processed, ignored, deferred and needs-attention states survive restarts. Keep and album removal record source identities in the installation database. The watcher requires a complete inventory and compares paths, sizes and modification times. Manual and historical confirmations cover a whole purchase signature. The picker restores recorded purchases independently of the notification timer. A local preview cache never authorizes processing. A timestamp change can retain a decision after a complete SHA-256 match. The on-demand review checks verified output hashes. Expiring history leaves Inbox decisions intact. Changed purchase contents can return to the inbox after settling. The startup scan sends a summary. Unattended jobs consider subsequent arrivals. See [Automation](guide/automation.md#new-purchases).

### 14.7 Apply structure

The single-folder mode reads tags from existing audio in an export root and renders proposed paths using the same template engine as export. Preview records the inventory, identifies missing values and conflicts, and lets the user select moves. Starting the job checks the preview token. The runner rechecks the source and destination and skips links. Cross-device moves verify the copy before deleting the original.

Related artwork, extras, manifests and playlists can follow an album when its destination is unambiguous. Playlists, manifests and checksums can be updated with relative paths. A track's `.lrc` follows its own stem. Profile-based updates across related libraries are described in §18.3.

### 14.8 Reduced FLAC

The `flac_lite` destination can limit rate, depth or both. Tracks already within the limits retain their PCM. Other tracks are re-encoded as FLAC, with triangular dither when reducing depth and soxr resampling when available. Rate-limited high-rate sources use the corresponding 44.1 or 48 kHz family. Verification checks decodability, output properties, duration and metadata.

### 14.9 Media server notification

After a successful run the server can request a rescan from Navidrome, Jellyfin or Plex. Per-server settings select the triggering destinations. The longest matching path prefix translates an output folder into the media server's filesystem. Notifications run asynchronously, and failures appear in the run report. A connection test performs a read-only request.

### 14.10 Provider recognition

A tag hint contributes up to 0.8, a filename hint up to 0.5, and a folder or ZIP hint up to 0.4. A per-track hint's contribution is scaled by the fraction matching. The combined score is `1 − ∏(1 − contribution)`. Automatic assignment defaults to a threshold of 0.7 with a margin of 0.2 over the next provider. A tag on every track can meet that threshold alone. A generic filename pattern cannot. Both settings are configurable.

### 14.11 Automatic and assisted modes

Automatic mode queues eligible purchases for the single workspace slot. The internal workspace runs recognition, integrity checks, provider and Common rules, validation and export with the provider's profile. An occupied target or disallowed warning requires attention. Unattended cleanup can keep or archive originals. Archive conflicts keep both files. A failure after publication leaves completed files available in the report.

Assisted mode prepares a recognized purchase and hands the workspace to the operator for approval. Simulation uses projected edits and destination paths to show what automatic mode would do. See [Automation](guide/automation.md#automatic-mode).

### 14.12 Configuration backup

`BackupManager` uses SQLite's backup API to produce a consistent database copy and writes a companion settings JSON. It runs manually or on a daily schedule in the service time zone. The default retention is seven pairs. A database copy includes stored credentials. The separate JSON can omit secrets. Cover blobs and other files beside the database need their own filesystem backup. See [Deployment](guide/deploy.md#data-backup).

### 14.13 Reference folders

A reference root makes a separate collection available to Compare and Folder check. It must be readable and clear of the source, configuration, staging, export and archive roots. It never becomes a write destination. A read-only container mount also enforces that boundary at the filesystem level.

### 14.14 Copies for mounted players

The transfer preview inventories audio in approved roots and can take album or playlist selections. A normal copy verifies the new file and publishes it without replacing an existing entry. An update is eligible only when the device folder and previous verified bytes match a stored transfer receipt. On macOS exFAT, new copies may use an exclusive create followed by a second verification. The file may be visible during the write. Updating existing files on that filesystem requires an exclusive rename and is unavailable. See [Copy to player](guide/tools.md#copy-to-player).

## 15. Interface languages

### 15.1 Choosing the language

The browser can select Italian or English automatically or use an explicit choice stored locally. Interface language controls text, number and date formatting. Notification language is a separate installation setting for messages sent without a browser session.

### 15.2 Frontend catalogs

Both catalogs ship with the frontend. Typed keys, named interpolation values and plural forms let a component render the same event in either language. Switching languages updates the interface without reopening the workspace.

### 15.3 Backend messages

`Msg(code, **params)` supplies a stable identifier and structured parameters. Responses add a rendered `message`. Language precedence is `X-FlacFlow-Lang`, the `lang` query parameter used by SSE, then `Accept-Language`, with Italian as the server fallback. The frontend can render stored codes in the current language and display plain text from older records. Code that decides how to handle an error can inspect the code independently of its wording.

### 15.4 Built-in data

Provider and profile names that users can edit are stored data. Translating the interface preserves those names. Tag keys, template variables and API identifiers also keep their spelling across languages.

### 15.5 Catalog checks

The frontend build checks catalog keys and placeholders. Backend tests verify code coverage, message parity between languages and synchronization of backend codes with the frontend catalogs.

### 15.6 Documentation

The public guides use the English interface labels. [Settings](guide/settings.md) describes where to select the interface and notification languages.

## 16. Audio and artwork preservation

### 16.1 Missing STREAMINFO MD5

A FLAC can decode successfully while carrying an all-zero STREAMINFO MD5. With `fill_md5` enabled, an eligible full-resolution output is re-encoded losslessly. The writer compares the source's decoded PCM hash, the output STREAMINFO MD5 and the decoded output hash before publishing it. PCM is hashed as signed little-endian interleaved samples. The source stays marked unverifiable because it still lacks its own stored checksum. A reduced output that already needs re-encoding receives an MD5 from its encoder.

### 16.2 JPEG quality

JPEG quality affects a cover when the writer encodes a JPEG, for example after resizing it or converting another image for `cover.jpg`. Keeping the source artwork bytes preserves their existing compression.

## 17. Audio processing and export integrations

### 17.1 Workspace actions

Tag tools run against a selection or page scope. Library-wide utilities such as Folder check and Compare are accessible from *Tools*. The workspace toolbar and workflow steps are described in §§18.4–18.5.

### 17.2 Other lossless and DSD sources

ALAC in M4A, supported PCM WAV/AIFF and DSF/DFF files are converted to FLAC in staging during load. The track keeps its original source identity. Readers resolve the staged audio, while cleanup resolves the purchased file. Appending `.flac` to the full relative filename keeps `01.wav` and `01.aiff` distinct.

FFprobe identifies the stream. FFmpeg decodes it and the FLAC encoder receives PCM over a pipe. The converter checks space before starting and verifies the PCM sent to the encoder against the encoded result. High-depth integer and floating-point PCM can require conversion to 24 bits. DSD is converted to 24-bit PCM at a configured rate, normally 88.2 kHz for DSD64 and 176.4 kHz for higher rates. Conversion details are carried into the album and manifest. MP4 atoms, ID3 chunks and RIFF information are mapped to workspace tags where available. ZIP audio extraction has its own format support (§13.2).

### 17.3 Listening in the browser

`GET /api/tracks/{id}/audio` serves the resolved track with HTTP byte-range support for seeking. Converted tracks play from the staged FLAC. Lossy tracks use their own media type. A shared audio element retains the queue and playback position as the user navigates. The spectrogram cursor follows its clock. Closing the workspace stops playback.

### 17.4 Functions in templates

Pipe segments apply transformations or supply a fallback. `{albumartist|artist}` reads the alternate tag when needed. `{artist|initial}` produces a directory initial, and `{genre|first}` selects the first of several values. Known function names take precedence in pipe segments. `{tag:name}` explicitly addresses a tag. Limits on arguments and regex syntax are checked when the template is parsed. Function results pass through the same segment sanitization as tag values. The [template reference](guide/templates.md) includes syntax and examples.

### 17.5 Sort tags and compilations

`sort_tags` can supply missing artist sort fields by moving a configured leading article, as in `Beatles, The`. Existing sort values are preserved. `compilation` uses the album's artist credits and compilation flags to fill a missing album artist. An explicit `COMPILATION=0` prevents an automatic compilation assignment. The `{compilation}` condition uses the effective tag value.

### 17.6 Dynamic range and true peak

Analysis measures peaks and RMS in three-second blocks. For each channel, the DR calculation compares the second-highest block peak with the RMS of the loudest fifth of the blocks. The track value combines non-silent channels. FFmpeg's `ebur128` filter measures true peak. The meter also counts clipped runs of at least three consecutive full-scale samples. Album findings report true peak above 0 dBTP or more than ten clipped runs on a track. These measurements help the listener inspect a recording without changing it.

### 17.7 Cover checks and cropping

Quality checks inspect front-cover dimensions, using a default minimum side of 500 pixels and a square aspect-ratio tolerance of 0.98–1.02. Cropping honors EXIF orientation, can downscale the selected square, saves the result under its content hash and updates the selected overlay references in one changeset. Original picture references remain available for Undo.

### 17.8 ALAC destination

Selecting ALAC for the Phone destination produces `.m4a` files with MP4 atoms and `covr` artwork. The profile can use the rate and depth limits from Reduced FLAC. With no reduction, verification compares decoded PCM with the source. When a limit applies, verification checks the expected rate, depth, channels, duration and metadata.

### 17.9 Checksum files

FLAC and Reduced FLAC profiles can write `.ffp`, `.md5` or both. An FFP entry identifies a track by its audio MD5. An MD5 entry covers the complete file, including metadata. Paths are relative to the album folder, so one checksum file can cover several disc directories. Folder check verifies entries against disk. Apply structure can rewrite the relative paths of accompanying checksum files after moves.

### 17.10 Command after export

An administrator can place executable scripts directly in `<config>/hooks` on POSIX systems. The server lists eligible regular files and rechecks them before execution. Enabled hooks run sequentially after a successful export for their chosen destinations. They receive the script path as the executable, a restricted environment, and `FLACFLOW_RESULT` pointing to a temporary JSON report of the written albums and files. The process runs in the first triggering destination's base folder. Hooks are refused when the process runs as root.

A timeout terminates the script's process group. The report retains the exit status and the last 4 KiB of combined output. A failed hook produces its own report and notification after the export. See [Automation](guide/automation.md#command-after-export).

### 17.11 Progress and feedback

Long operations publish progress and outcomes on the event bus. The jobs bar links to work in progress, while per-item reports retain details that would be difficult to act on in a transient notification. An export item, a notification and a post-export script each have a separate outcome.

## 18. Metadata editing and album operations

### 18.1 Lyrics

A user-triggered job queries LRCLIB with artist, title, album and duration. It tries a direct lookup first, then a search using duration to disambiguate results. Accepted lyrics form one overlay changeset. Plain lyrics map to Vorbis `LYRICS`, ID3 `USLT` or MP4 `©lyr`. Timed lyrics can produce a UTF-8 `.lrc` sidecar named after the exported track. Apply structure can move that file with its track.

### 18.2 Online cover search

The cover picker uses one MusicBrainz search to find matching editions and their release groups. It shows edition covers from Cover Art Archive first, then representative group covers. If a personal fanart.tv key is configured, a parallel lookup uses the same group IDs. Only the server sends the key, in a header to the fanart.tv API. It ranks candidates by artist, title and track count. Header probes can measure the real image dimensions before a full download. Applying a cover checks the provider host, redirects, file size and image format, then stores the chosen picture as the album's front cover in one undoable edit. If one image lookup fails, the other results remain available.

### 18.3 Apply structure and tags

A processed FLAC collection can supply tags and target names for derived MP3, Phone and Reduced FLAC collections. Pairing first tries the rendered destination path, then album artist, album, disc and track. Ambiguous pairs remain unmatched. Preview lists metadata differences and proposed moves for each library.

Applying the plan rechecks the inventories. For selected metadata updates the job copies the derived file to a temporary neighbor, writes its tags and cover with the destination's normal writer, verifies the result and replaces the file. Audio is preserved. Selected moves follow, with per-file outcomes and the path protections in §14.7.

### 18.4 Workspace navigation

*Albums and tags*, *Export* and *Cleanup* belong to the same session. Export is available with a loaded workspace. Cleanup becomes available after a successful run. Returning to an album from export preserves the selection and destination choices, and returning to export refreshes the preview to reflect edits.

### 18.5 Scope of workspace actions

Workspace actions use the current selection, or the page scope when nothing is selected. On an album page that scope is the album. In *All tracks*, it can span several albums. Renumbering and computing totals still respect album and disc boundaries. The primary workflow action reflects whether albums need rules or are ready for export.

### 18.6 Archive rules

Rules match source-relative path segments. The longest matching source folder selects the archive destination. An anchor determines how much of the original path to retain, from the source root, the matched rule folder or the album. For example, `Qobuz/Artist/Album` can become `<archive>/Artist/Album` when `Qobuz` is the matched rule folder and anchor.

The preview groups targets by rule, shows destinations and conflicts, and includes the per-run choices in a token. Existing folders can be merged. File conflicts can keep both, skip or explicitly overwrite. The default keeps both by adding a suffix such as ` (2)`. A group can also be removed from the workspace without moving its files. The report distinguishes successful moves from files left in place.

### 18.7 Cleanup page and job

The preview lists eligible albums for each mode and explains exclusions. Starting cleanup rechecks the run, source state, archive preview and required confirmations. A background worker reports current albums, file counts and final outcomes. Cleanup holds the shared job slot against incompatible operations. The user can cancel background verification before deletion. Once moving or deleting starts, cleanup runs to completion. A partially successful cleanup leaves the remaining tracks in the workspace.

### 18.8 Disc totals and date normalization

A declared disc total can exceed the number of discs present in a partial purchase. The album finding compares `DISCTOTAL`, `TOTALDISCS` and totals in `DISCNUMBER=n/total` with the effective disc numbers. The user can keep the declaration or update it in one changeset. The `multidisc` template condition respects the declaration.

`normalize_date` recognizes real calendar dates, including compact dates, alternate separators and ISO timestamps. It preserves the calendar day when discarding a time zone. Midnight on January 1 can represent a year-only placeholder. The date precision setting in §18.17 determines how `DATE` is written.

### 18.9 Findings, actions and Keep as is

A finding has a stable key, severity tier, localizable message, scope and optional action. Producers include summary checks, rules and quality analysis. Actions can focus an editable field, apply a defined fix or open a review such as cover selection. The server persists a dismissal by workspace, album and finding key. A dismissed decision leaves the open count and remains available to restore. Blocking findings require resolution.

### 18.10 International titles

Han, Kana or Hangul text in artist, album or title fields can prompt a lookup for corresponding international names. Users can choose among MusicBrainz and, when configured, Discogs results. An accepted value is stored beside the original in an overlay `*_INTL` field. The selected release identity is shared with online fill.

Each destination selects the original, international or composed form for tags and filenames and can include separate `*_ORIGINAL` and `*_INTL` tags. The default composition format is `{original} ({international})`. Templates also expose separate original and international variables. The review’s export preview projects selected edits through the saved profile settings.

#### Album artist credits

The local artist editor reads `GET /api/albums/{id}/metadata-review/credits` without contacting catalogs. Each occurrence identifies the tag, original value, value index and affected tracks. Confirmed boundaries preserve the order and literal join phrases of each credit. A name can therefore appear first in one track and last on its album. Repeated names and conflicting aliases or artist IDs require separate choices. An existing plural list keeps its membership and order unless the user explicitly replaces it.

The review sends `credit_edits` through the same preview and apply endpoints as other album changes. A revision check prevents applying a draft to changed tracks. Provider suggestions carry a server-issued reference scoped to the name and occurrence. History records the verified evidence alongside the changes. The overlay reads legacy layouts and stores manually confirmed segments in version 2 of the existing private layout field. This needs no database migration. Public tags and lists use the destination’s selected language, and private layout fields are excluded from files.

### 18.11 Editing and selection

Editable cells expose their original values, and a marker identifies fields changed in the overlay. Selecting rows changes the toolbar scope. The edit panel can assign one field to all selected tracks, show differing values or remove a tag. *Apply rules* remains a previewable operation on that selection.

### 18.12 Album details

Guided review owns a single draft per album. By album and album detail show its saved step or the need to compare it again. The main workspace action prioritizes saved drafts and respects album selection. The album guide menu operates on the whole album, independently of grid selection. All tracks keeps selection and filtering as the main interaction. Advanced tools expose explicit operation scopes. Guided preparation always targets the entire album. Selection shortcuts target the selected tracks, including any hidden ones.

Optional preparation simulates the effective provider pipeline before identification. All guided lookups, offers, draft checks and previews use that same starting state. Commit checks the revision again and records the net changes as one undoable operation. Running rules independently from the guide menu or selection toolbar still has its own preview and undo step. Preview filters never narrow the write scope. The draft participates in preview freshness checks. For drafts with field fingerprints, recovery after tag edits can keep independent manual decisions. Artwork and track structure changes require conservative recovery.

With no tracks selected, the album edit panel displays the ordered album-wide tags from the schema. An edit applies to the album's tracks. The review strip shows actionable findings and suggestions. *Album info* provides stream details, notes and dismissed findings, including the option to restore a decision.

### 18.13 All tracks and grouping

The track view can filter modified tracks, missing required values, integrity problems or suspected audio-quality issues. Album grouping keeps track identity and selection independent of the visible rows. Selecting an entire album can expose the same album-field editor used by the album page.

### 18.14 Settings by workflow

Settings groups follow Workspace, Export, Cleanup, Library, Automation and System. Profile settings describe a particular output. General settings such as the schema and date precision apply across profiles. *System › Information* reports effective storage roots and environment-controlled settings for the running installation.

### 18.15 Lossy sources

MP3, AAC in M4A, Ogg Opus and Ogg Vorbis are read directly. The workspace records codec, bitrate and available mode information. A mixed lossless/lossy album remains one album. A destination is eligible only when it can accept every lossy track in that album.

MP3 can be copied to the MP3 destination. AAC and Opus can be copied to the matching Phone codec. Vorbis has no matching export destination. For a compatible file the writer copies it and rewrites tags and pictures. Verification compares MPEG frames for MP3, MP4 `mdat` contents for AAC, and decoded PCM for Opus, where rewriting comments can change Ogg page boundaries. Integrity checks decode lossy sources. FlacFlow measures spectral characteristics and levels for lossless sources.

### 18.16 Tag schema

The schema classifies tags as required, recommended or kept when present. A separate ordered list identifies album-wide fields. Required and recommended tags drive checks and coverage. Keep-only fields survive whitelisting without a missing-field finding. Managed fields include lyrics, sort keys, compilation and international-title data. Common rules can reference the schema directly, while a provider rule can specify its own list. Adding an album-wide field also preserves it during filtering.

### 18.17 Tag formats

`core/tag_formats.py` defines validation and canonical values for structured fields, including dates, track and disc numbers, ISRC, barcodes and MusicBrainz identifiers. An automatic correction requires an unambiguous canonical form. `DATE` precision can be year, full date or keep existing precision. `ORIGINALDATE` accepts year, year-month or day precision. Correcting a field across an album records one changeset.

### 18.18 Tag coverage

Coverage reads the workspace's effective tags and groups them by album. For each required or recommended tag it counts albums that have a nonblank value on every track, some tracks or no tracks. The workspace can filter to the partial and missing albums or start a bulk lookup for supported fields.

### 18.19 Online fill and edition comparison

An on-demand lookup uses release identity to propose missing schema fields. Discovery uses source IDs, barcode, catalogue and recording evidence alongside name and track count searches. The alignment evaluates position and duration. A low-confidence release needs user confirmation before it contributes values. The selected edition belongs to the album in this workspace. The proposal identifies the field, source, target tracks and value. The apply step validates the field against the schema and format registry. A normal fill skips existing values.

A separate validation or edition comparison can show existing values that differ, including dates and label. Replacing them requires an explicit selection. The edition preview checks for stale edits on apply. The review API binds offers to a workspace snapshot in a bounded process-local cache. Expired offers require a new lookup. The server projects the draft through export settings before commit on request. The changeset stores the previous and next album reference with the accepted evidence. Identity alone or identity, tags, language variants and cover together form one undo step. See [Compare online editions](guide/workspace.md#compare-online-editions).

### 18.20 Bulk online fill

A background job runs the same lookup over selected albums with missing fields. Sequential requests share the provider throttles. The results distinguish confirmed proposals from albums that need attention and keep the reason for an inconclusive lookup. Cancelling leaves completed proposals available for review. The job gathers candidates. Only applying selected proposals writes tags, in one changeset across the batch. The server validates album membership, skips fields that already have a value and refuses the write during export.
