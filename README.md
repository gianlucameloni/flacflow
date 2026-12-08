# FlacFlow

FlacFlow is a self-hosted web application for tidying purchased FLAC albums
(OTOTOY, Bandcamp, HDtracks, Qobuz…) before they go into your library. It is an ETL tool, not a
library manager.

```
 EXTRACT                     TRANSFORM                          LOAD
 pick a subfolder         →  provider rules + manual edits   →  FLAC export  (template)
 of /source = workspace      in the tag grid                    MP3 export   (template + encoder)
                                                                 Opus or AAC export for the phone (optional)
                                                                 reduced FLAC, 16 bit and 44.1/48 kHz (optional)
                                                                 → workspace cleanup, start over
```

Principles:

- Source files are never modified. Edited tags and covers live in an *overlay* in the database;
  new files are written only at export. The only code that touches the source folder is the final
  cleanup (move / delete), always after confirmation.
- Rules and exports always show a preview of what will change before applying it.
- Nothing is overwritten without confirmation: path conflicts and files that already exist must be confirmed.
- Changes in the workspace can be undone: *Undo* (`⌘Z`) and *Redo* (`⇧⌘Z`, or `Ctrl`), active only in the
  Workspace and on the album pages (each undo shows a toast and invalidates the export preview in progress).
  The `?` key (or the *Keyboard shortcuts* button) opens the list of all shortcuts.

Project documents: `docs/DESIGN.md` (specification), `docs/PLAN.md` (development phases).

The interface is available in Italian and English. Pick the language under *Settings › General* (*Interface language*:
*Automatic (browser)*, Italiano or English); it applies at once, only to that browser. The language of the
notifications sent to ntfy, Gotify and webhooks is chosen separately under *Settings › Notifications*
(*Notification language*). This document quotes the English labels.

## How to use it

1. The empty Workspace lists the *New purchases* found in the source, each with an *Open* button (the bell in the
   header is only a counter that links there), above a *Browse source* disclosure for picking any subfolder
   (e.g. `Acquisti/2026-12 OTOTOY`): every `.flac` inside it is read and grouped into albums. There is one workspace at a time, and it is a
   work session. If the container restarts while it is open, your work is still there as you left it; when you close it
   (or after the cleanup that follows an export) edits, history, analyses and comparisons are discarded,
   and reloading the same folder starts again from the original files.
2. Each album shows one *Status* pill (see "Status of an album") and its provider. An album without a provider
   shows the suggested one as "OTOTOY (suggested)": that is the provider the pipeline uses. The primary button
   of the Workspace follows the workflow: *Run pipeline…* while some album has not been processed, then
   *Go to export (N ready)* (or *Export N ready* with a one-line alert naming the blocked albums). In the
   *Run pipeline…* dialog every album has a provider select (change it per album); *Apply* writes the tags and
   assigns that provider to the album. *Assign provider…* sets one provider on the selected albums: the selection zone (count, *Deselect*, *Merge*, *Assign provider…*) appears only while something is selected. *Close workspace* is a neutral ghost button; *Undo* / *Redo* are icon-only while there is nothing to undo or redo.
   A per-track diff appears (tags added / changed / removed, and the findings that need a decision).
3. The tag grid is a spreadsheet-style editor, per album or over *All tracks*. It has in-cell editing,
   multiple selection with a side panel (`‹different values›`), column menus, tools
   (renumber, tags from filename, upper/lower case, totals), covers, album merge and track
   moves. Edited cells are highlighted and the tooltip shows the original value. The selection
   column and the first identity column (Album / File) stay fixed when scrolling horizontally; the
   side panel closes with the button on the right of the toolbar (the state is remembered) and below 1440 px
   it opens as an overlaid drawer, by default as soon as you select something (the *Side panel* option of the *View*
   menu overrides it). The side panel always lists the required tags, an empty one as a highlighted field,
   and the grid always has their columns (the empty cells are highlighted; the disc columns are hidden while the album
   has a single disc). The *Integrity* and *Analysis* columns are off by default: the *File* cell shows an icon for a
   track that is corrupt, whose check failed, or whose analysis is suspect; turn the columns on from *Columns*.
   Layouts saved before this change keep what the user customised (columns hidden or turned on, order, widths); only the
   new defaults apply to everything else. The toolbar has three zones: filters and *View*, selection, then *Actions*,
   *Columns*, *Controls* (checks: integrity verification, analysis) and the primary *Run pipeline…*.
   Every column header has a drag handle on its right edge: drag to resize, double-click to fit the widest visible
   value, or focus it and use the arrow keys (Enter fits the content). New columns start as wide as their header
   needs. The widths are remembered separately for *By album* and *All tracks*; *Columns › Reset widths* restores the defaults.
4. The Export page is divided into numbered steps: 1 *Profile and albums* (one status pill per album and a summary:
   blocked / to decide), 2 *Preview and start* (the preview computes itself, debounced, when the page opens and whenever the
   albums, destinations or profile change; *Recalculate* is a secondary link; *Start export* sits next to the summary and is
   enabled when nothing blocks; the plan is sorted by consequence: the blocked albums, counted as "1 blocked album"
   (one sentence per problem, the technical detail in a disclosure; *Exclude album* on every blocked album, plus *Open album* and
   *Run pipeline…* for missing tags and *Force…* for a corrupt file; *Export without blocked albums* leaves them out of the selection), then everything that *needs a decision* — split albums with *Set ALBUMARTIST on
   the whole album*, files already at the destination with *Skip existing files* preselected, other decisions — and a
   collapsed *Notes* list; the header says "No errors" and "N to decide"; the file detail) and 3 *Cleanup*, with the
   live progress of the run in step 2 (*Stop export…* asks for
   confirmation and leaves the files already written on disk). When the export finishes, the run card lists what happened
   after the files were written, one row each with the same layout (MD5 filled, ReplayGain, media servers, scripts); the title
   becomes "Completed with N warnings" when any of them failed. *Clean up workspace…* is the primary button of step 3 and
   *New export* sits above the run. The main menu is
   Workspace · Export · Tools ▾ · Settings. *Workspace* shows the number of albums, *Export* shows how many albums are
   left to export (for example "6 to export") or "Cleanup pending" once a finished run waits for cleanup; the tooltip
   of each item has the detail. On every page, a status bar below
   the header lists the running jobs (integrity, analysis, destination check, export, folder check, apply structure, comparison) with *Stop*.
   The *History* view of the Export page lists the recorded runs. The *Tools* menu opens a dropdown with *Compare*,
   *Folder check* and *Apply structure*, each with a one-line description, and *All tools* (an index page with the same
   three as cards). Each tool has its own page: `#/tools/compare`, `#/tools/folder-check` and `#/tools/apply-structure`
   (the old `#/compare` and `#/export?view=verify` addresses redirect there).
5. In the cleanup you choose between *Remove from workspace* (the source files stay), *Archive originals* (moves them,
   unmodified, to the archive folder) or *Delete sources and remove* (double
   confirmation with the number of files); the last choice other than *Delete* is preselected next time. For a clean run
   of a recognised provider whose automatic mode is off, the cleanup step offers to enable it ("This purchase could have run
   automatically"). After the cleanup you land on the Workspace, whose empty state lists the next purchases. FlacFlow does not remember what has already been
   exported: whatever remains in the source still has to be processed, and what is already at the destination shows up in the destination
   check (see "Destination check").

## Concepts

### Providers and the Common pipeline

A provider stands for a store and has a pipeline: an ordered list of rules (possibly empty).
The *Common* pipeline runs *after* the provider's one (if *Use Common pipeline (after this one)* is on)
and for albums with no provider. *Run pipeline…* runs each album with its effective provider: the assigned one, else the
suggested one, else (or when you pick *none* in the dialog) only the Common pipeline. Rules work only on the overlay tags: the output file names are decided
by the export templates.

### Provider detection

Each provider has editable hints (Settings › Providers › *Provider recognition*):

- typical tags: the tag name (empty = any tag) and a regex on the value, for example `COMMENT` ~ `bandcamp\.com`;
- regexes on the file names (without extension), on the album path and on the ZIP name.

Each hint contributes a score from 0 to 1, and hints combine as independent probabilities
(`1 - product of (1 - contribution)`). A tag present in all files is worth 0.8 (proportional to the share of files that have it),
file names are worth 0.5 (the provider's *Tags from path* rules, tags from path, count too), and the folder path and the ZIP name 0.4 each.
File names alone never suffice for automatic assignment, because patterns like `01 - Title` are shared by several stores.

When a workspace loads, each album gets its provider automatically if the score reaches the threshold (default 0.7)
and beats the runner-up by at least the margin (default 0.2). Two equal providers are never assigned. Threshold and margin
are changed in Settings › General › *Provider recognition*. If the values are not met, the provider stays a suggestion
to confirm. The reason is shown on the album (for example “tag COMMENT: bandcamp.com”), for both assigned and suggested providers.
On the provider page, *Test on the current workspace* shows, for each open album, the score and whether with those hints
(even unsaved ones) the provider would be assigned, only suggested, or beaten by another.

Initial hints are cautious and editable: Bandcamp has `COMMENT` ~ `bandcamp\.com` and the ZIP name `Artist - Album.zip`; OTOTOY has the file names
`1_01_...` and any tag containing “ototoy”; HDtracks and Qobuz only have any tag containing the store name.
On existing installations, migration 0020 converts the old hints and fills in those of the default providers that were left empty.

Initial providers: OTOTOY, Bandcamp, HDtracks (`tag_from_path` regex on the file name), Qobuz (empty).
The initial Common pipeline normalizes Unicode (NFC) and spaces, normalizes tag names, splits `3/12`, strips suffixes like `(Album Version)`,
keeps only the essential tags, computes totals and checks album consistency and required tags.
On existing installations a migration adds `normalize_unicode` (first) and
`check_consistency` (before `check_required`) to the Common pipeline if they are missing.

New installations get `compilation` (before the whitelist) and `sort_tags` (after it) enabled in the Common
pipeline, and the whitelist also keeps `COMPILATION`, `ARTISTSORT` and `ALBUMARTISTSORT`. Existing installations are not
changed: *Settings › Providers › Common pipeline* shows once a card, "New rules available: Compilation, Sort tags", with
*Add to the Common pipeline* (inserts them, enabled, right after your `tag_whitelist`) and *Dismiss*. The choice is
remembered.

### Rule types

| Type | What it does |
|---|---|
| `tag_from_path` | Derives tags from a file or folder name with a named-group regex (`disc`, `track`, `title`…); *Only if empty* or *Overwrite* |
| `normalize_unicode` | NFC form on values (composed accents, as macOS and SMB expect), cleanup of double spaces and of leading or trailing spaces, target tags of your choice (default all). Option *Full-width → ASCII*: converts only Latin letters, digits and punctuation in full width (`Ａ１！` → `A1!`) and the ideographic space; it is not NFKC, so CJK, `㈱`, `½` and superscripts are left intact. Option to normalize tag names too |
| `normalize_keys` | Tag names in upper case (`Artist` → `ARTIST`), merging of duplicates |
| `split_total` | `3/12` → `3` + `TRACKTOTAL=12` (same for the disc); if the total exists and differs: warning |
| `strip_patterns` | Removes suffixes/text (literal or regex) from the chosen tags, e.g. `(192kHz24bit)` |
| `tag_whitelist` | Keeps only the listed tags (covers are not tags) |
| `tag_blacklist` | Removes the listed tags |
| `tag_replace` | Regex search and replace in values (specific tags or `*`) |
| `tag_case` | Title Case / lower case / UPPER CASE / sentence case, with exceptions; CJK text is left untouched |
| `tag_set` | Sets a tag to a value that can be a template, e.g. `{artist}`; *Only if empty* or *Overwrite* |
| `compute_totals` | when missing: `TRACKTOTAL` per disc, `DISCTOTAL`, `DISCNUMBER` (single disc or disc folder) and `ALBUMARTIST` (the main artist all tracks share; `feat.` / `ft.` / `featuring` guests, bare or in `()` / `[]`, are ignored, `A & B` is not split; the `compilation` rule runs first and wins when artists differ) |
| `pad_numbers` | Adds or removes leading zeros in `TRACKNUMBER` / `DISCNUMBER` |
| `picture_policy` | Keep only the front cover / remove all / keep all |
| `split_feat` | Detects guests in `ARTIST` (`A feat. B`, `A (ft. B)`, `A [featuring B]`; configurable markers, whole words, case-insensitive; optional `with`, `&`, `x`, `vs.`; also `ALBUMARTIST`). Modes: title (`ARTIST` = main artist, `TITLE` + ` (feat. B)` if not already there), ARTISTS (multi-value tag `[main, B…]`, guests separated by `,`, `&`, `and`, `e`, `、`) or warning only. It is not in the seeds: you enable it from the pipeline you want (with `tag_whitelist` in the Comune, put it before or add `ARTISTS` to the kept tags) |
| `sort_tags` | Fills `ARTISTSORT` and `ALBUMARTISTSORT` when missing, moving a leading article to the end (`The Beatles` → `Beatles, The`, `Il Volo` → `Volo, Il`, `L'Amour` → `Amour, L'`). The article list is a parameter (default: The, A, An, Il, Lo, La, Gli, Le, L'; `I` is left out because of names such as `I Am Kloot`, add it if you need it). Case-insensitive, the original spelling is kept; a word article needs a space after it. Multi-value tags are handled value by value, existing sort tags are never overwritten, and a sort tag is written only when an article was actually moved. Option *Also COMPOSERSORT* |
| `compilation` | Album level. When the tracks have different `ARTIST` values (a `feat.` guest does not count) and no track has an `ALBUMARTIST` (and none says `COMPILATION=0`), sets `ALBUMARTIST` to a value of your choice (default `Various Artists`) and `COMPILATION=1` on every track. When some track already has `COMPILATION=1`, makes sure `ALBUMARTIST` is set (the value other tracks have, else the configured one) and adds `COMPILATION=1` where it is missing. Single-artist albums are left alone |
| `check_consistency` | Warnings only: album tags (ALBUM, ALBUMARTIST, DATE, DISCTOTAL, GENRE, LABEL, COMPILATION) with different values across tracks, or differing only in case, spaces or Unicode form; suggests the most frequent value with the *Unify to “X”* button (unify to "X"; in the album warnings: sets the tag on all tracks in a single undoable changeset). *Missing* counts as a difference only for the chosen tags (default ALBUM, ALBUMARTIST, DATE) |
| `check_required` | Warnings only: tracks that lack the listed tags (a missing `TRACKNUMBER` blocks the export, the others are decisions) |
| `check_numbering` | Warnings only: missing or duplicate tracks per disc, inconsistent totals |

Each rule has its own form and a live test on an album in the workspace.

Export paths are always normalized to NFC (even if the tags are NFD), and name collisions
are checked on case-insensitive NFC keys.

The pattern builder opens from the `tag_from_path` form with *Build from the file name*.
In the dialog you pick an example from the open workspace (file name, folder or path, according to *Apply to*, apply to), select
a part (by dragging, by double-clicking a block of digits or letters, or with the arrow keys
and Shift+arrows) and assign it to Disc, Track, Title, Artist, Album, Year or another tag; the
rest stays literal. The app generates the regex with named groups (`\d+` for disc and track, `\d{4}` for
the year, `.+?` for text and `.+` for the last text group, with `^…$`) and shows the preview on all
files of the album or workspace: the extracted values and the files that do not match, highlighted.
*Generalise the separators* makes spaces, hyphens and `_` interchangeable. *Use this regex* fills in the
rule field (it is then saved with *Save*).

### Export templates

The template describes the path of each file (without the extension, which is added).

| Element | Example | Meaning |
|---|---|---|
| Variable | `{album}` | Tag value (case-insensitive) or derived variable |
| Number format | `{track:02}` | Zero-padding |
| Fallback | `{albumartist\|artist}` | First non-empty value |
| Conditional | `{multidisc?Disc {disc}/}` | Text included only if the condition is true / non-empty; may contain variables |
| Negation | `{!multidisc?…}` | The opposite |
| Literals | `[`, `]`, `(`, `-` | Plain text; `{{` and `}}` for literal braces |

Derived variables: `year` (first 4 digits of `DATE`), `disc`, `disctotal`, `track`, `tracktotal`,
`multidisc` (true if the album has more than one disc), `compilation` (true when the tags have `COMPILATION=1`, also `true`
or `yes`; use `{compilation?Compilations/}` to put compilations in their own folder), `ext`, `provider`, `samplerate`, `bitdepth`.

Default template and result:

```
{albumartist|artist}/{year?[{year}] }{album}/{multidisc?Disc {disc}/}{track:02}. {title}
→ Ryuichi Sakamoto/[1983] Coda/01. Coda.flac
→ Pink Floyd/[1979] The Wall/Disc 2/01. Hey You.mp3
```

- `{year?[{year}] }` adds `[1983] ` only if the year is present.
- `{multidisc?Disc {disc}/}` creates the `Disc N` subfolder only for albums with more than one disc.

#### Functions

A variable can be followed by functions after a pipe, chained left to right (`{artist|initial|upper}`).
They run before the path is sanitized, so the sanitization still applies to the final value of each segment.

| Function | Example | Result |
|---|---|---|
| `upper`, `lower`, `title` | `{artist\|upper}` | `THE BEATLES`; `title` gives Title Case |
| `left:N`, `right:N` | `{artist\|left:1}`, `{album\|right:4}` | First or last N characters (N from 1 to 255) |
| `replace:old:new` | `{title\|replace: (Remastered):}` | Replaces every occurrence of `old` (not empty); `new` may be empty |
| `regex:pattern:replacement` | `{title\|regex:\s*\(.*\)$:}` | Python regular expression; `\1` in the replacement is group 1 |
| `pad:N` | `{track\|pad:3}` | Zero-pads a number to N digits (up to 20); other text is unchanged |
| `initial` | `{artist\|initial}` | First letter for A-Z folders, skipping a leading article (`The`, `A`, `An`, `Il`, `Lo`, `La`, `I`, `Gli`, `Le`, `L'`, `Un`, `Una`, `Uno`); digits give `0-9`; accents are dropped on Latin letters; other alphabets are kept as is |
| `first` | `{genre\|first}` | First value of a multi-value tag (use it first in the chain) |
| `default:Text` | `{artist\|default:Unknown}` | `Text` when the value is empty |

- Fallbacks and functions mix: in `{albumartist|artist|initial}` the fallback chooses the value (`albumartist`, otherwise
  `artist`) and `initial` transforms it. A variable after a function is used when the value so far is empty.
- A pipe segment that is a function name (after the first segment) is a function; anything else is a fallback variable.
  To read a tag that is named like a function (a tag called `FIRST`, say) write `{tag:first}`.
- Arguments are separated by `:`. To use `:`, `|`, `}`, `{`, `?` or `\` inside an argument put a backslash before it
  (`{title|replace:a\:b:c}`); a backslash before any other character is kept as it is (`\d` in a regular expression).
- Multi-value tags are joined with `, ` before a function runs (except `first`).
- Mistakes (wrong number of arguments, a number that is not valid, a regular expression that does not compile) are
  shown as errors with their position in the live preview, in Settings › Export and in *Apply structure*; the list of functions is under the template field.

Each path segment is sanitized (SMB/Windows compatible): `/ \ : * ? " < > |` are
replaced according to a configurable table, with no trailing dots or spaces, at most 255 bytes; empty
segments are dropped. A segment that starts with `.` (hidden folders/files) has its leading dots
replaced by `_`. If the value of a non-empty variable becomes empty after sanitization (for
example `...`), the track gets a blocking error in the preview instead of silently losing the segment. The live previews under the template fields (Settings › Export, *Apply structure*) show real tracks.

### Export profiles and encoder profiles

- The export profile stores, for each destination (FLAC, MP3 and, optionally, Opus or AAC and reduced FLAC): whether it is active by default, the
  base folder (see "Export roots and base folders"), the template, the cover (*Same as source* or a maximum size in pixels), the JPEG quality and whether to write `cover.jpg`
  in the album folder, whether to verify each file after writing (*Verify each file after writing*, on by default),
  and whether to write one playlist per album (see "Third destination and playlists");
  for FLAC also the extra files, the manifest (see "Extra files and provenance manifest"), *Fill in a missing MD5 (lossless re-encode)* (see "Missing STREAMINFO MD5") and *Checksum files* (see "Checksum files");
  for MP3 also the encoder profile. Default: *Standard*
  (FLAC and MP3 with the original cover).
- The MP3 encoder profile sets `lame` to VBR (`-V`, min/max bitrate), CBR or ABR, CRC, ID3v2.3 / 2.4,
  optional ID3v1. Defaults: *V0 (default)* = `-V 0 -b 64 -B 320` and *CBR 320*.

How the files are written: FLAC = copy with the Vorbis comments and images rewritten (the audio
frames stay identical, STREAMINFO MD5 unchanged, except for sources without an MD5: see "Missing STREAMINFO MD5"); MP3 = `ffmpeg | lame` (96/192 kHz → 48 kHz,
88.2/176.4 kHz → 44.1 kHz, 24 → 16 bit with dither), ID3 tags with mutagen. Each file is written to a
temporary file (`.fftmp-<uuid>.<ext>`, a short fixed name, so final names close to 255 bytes also work;
old leftover `.<name>.flacflow-tmp-*` files are still cleaned up at startup) and renamed atomically: an interrupted export leaves no half-written files.
Any ID3v2/ID3v1 tags present in the source FLACs are not copied into the exported FLACs.
`cover.jpg` is always a real JPEG (a PNG found in the folder is converted).

The *JPEG quality* field only matters when a cover is re-encoded: when the cover is resized (*Maximum size*), and when *Also write
`cover.jpg`* is on and the source cover is not already a JPEG (it is converted). With *Same as source* and no `cover.jpg`, covers
are embedded byte for byte and the field is disabled. The Export settings show a help line under the cover row with this rule.

### Missing STREAMINFO MD5

FLAC files downloaded from some stores (Qobuz is the usual case) have an all-zero MD5 in STREAMINFO, so the audio cannot be
compared with anything. The integrity check reports them as *Not verifiable*; this is a fact about the source and does not change.

The FLAC destination option *Fill in a missing MD5 (lossless re-encode)* (`fill_md5`, on by default, also for existing profiles; the
Reduced FLAC destination has the same option for the files it passes through) deals with it at export time:

1. For a track whose source MD5 is all zero, `flac -8 --verify` re-encodes the audio losslessly (same bit depth, sample rate and
   channels) into the usual temporary file; the new file gets a real MD5.
2. Before the file is published, the decoded PCM of the source (signed little-endian samples, interleaved, `ceil(bits/8)` bytes per
   sample: the way FLAC defines its MD5) is hashed and compared with the MD5 of the new file, and the new file's decoded PCM is hashed
   again. They must be bit-identical. On a mismatch the item fails with a clear message and nothing is published.
3. Tags and pictures are then written as for any other file, and the rename is atomic.
4. Post-export verification checks the MD5 normally: `flac -t` on the output plus equality with the computed MD5.

Sources that already have an MD5 are never re-encoded: the frames are copied as before. A forced (corrupt) track is never re-encoded.
With the option off, the file is copied as it is and keeps its zero MD5.

In the export preview the missing MD5 is an information note, not a warning: *N tracks without STREAMINFO MD5: it will be computed in
the FLAC export (lossless re-encode)*, or *…: cannot be verified* when the option is off. The run report says how many tracks got their
MD5. The duplicate search of the destination check needs the source MD5: for an album without it the export preview shows a note *Duplicate search not possible: MD5 missing* (or *partial* when only some tracks lack it); there is no badge on the album list.

### Third destination and playlists

The third destination, meant for the phone, is Opus, AAC or ALAC (lossless). It is called *Phone* everywhere, with the codec as a suffix
(*Phone (Opus)*, *Phone (ALAC)*). In the export profile it has its own block, off by default: existing profiles get it disabled through the migration. Its default
base folder is a `phone` folder next to the others (a sibling inside an export root, like *Reduced FLAC*, never inside the FLAC or MP3 folder); when the roots leave no such place
(for example the stock `/export/flac` and `/export/mp3`) you choose the folder yourself. Existing profiles are not moved: if the phone folder equals the MP3 one, Settings › Export shows a one-time notice suggesting a separate folder. On the
Export page it appears as a third checkbox next to FLAC and MP3. In the code and the APIs
the destination is called `opus` and covers all three codecs, which you choose with the *Codec* setting.

- Encoder settings: they live in the destination rather than in a shared encoder profile, because there is only one codec at a time
  and few options. Opus: libopus in VBR (`-vbr on`, `-compression_level 10`), 160 kbps by default, always at 48 kHz (even from 44.1 or
  96 kHz sources). AAC: ffmpeg's native `aac` encoder in an `.m4a` file, CBR 256 kbps by default or VBR with
  quality `-q:a` (0.1 to 2). More than two channels are mixed down to two. This destination also writes to a temporary file
  and renames atomically.
- Base folder and template: its own, inside the export roots (same checks as the other destinations). The
  default base folder is the MP3 one and may coincide with the FLAC and MP3 ones: the files have a different extension
  (`.opus` or `.m4a`), so there is no conflict. The default template is the same as for MP3, with the codec's extension.
- Cover: the front cover (as source or resized, as for MP3) is embedded in
  `METADATA_BLOCK_PICTURE` for Opus and in the `covr` atom for AAC. `cover.jpg` can be written here too.
- Tags: Opus uses Vorbis comments like FLAC. AAC uses MP4 atoms: `©nam`, `©ART`, `©alb`, `aART`, `©gen`, `©wrt`,
  `cprt`, `©cmt`, `©lyr`, `©day`, the `trkn` and `disk` pairs (number and total), and for every other tag
  (ISRC, LABEL, multiple values…) an atom `----:com.apple.iTunes:<NAME>`.
- ReplayGain (same option as the other destinations): for Opus, `R128_TRACK_GAIN` is written and, in album
  mode, `R128_ALBUM_GAIN`, as integers in Q7.8 dB relative to −23 LUFS (RFC 7845), that is the track's ReplayGain 2.0
  gain minus 5 dB. No `REPLAYGAIN_*` tags are written, nor the peak (Opus has none), and the Opus header
  keeps a gain of 0: players apply the tag. For AAC the four tags are written as
  `----:com.apple.iTunes:replaygain_track_gain` and the like, in lower case as Picard and foobar2000 do.
- Verification: full decode with ffmpeg without errors; decoded duration within 0.15 s of the source; tags and cover read back
  identical to the expected ones.
- Conflicts and history: same as the other destinations (in the history the file has destination `opus`; the Opus
  or AAC label comes from the extension). Extra files and the manifest are not written for this destination.
- Comparison: the Compare screen accepts MP3, FLAC, Opus (`.opus`), AAC (`.m4a`) and ALAC (`.m4a` with the ALAC codec) references.
- Requirements: ffmpeg with `libopus` (Opus) or with the `aac` encoder (AAC, always present). If it is missing, the preview reports an error.
  The container image (static ffmpeg) includes both.

**ALAC.** Choosing *ALAC (.m4a, lossless)* as the codec writes Apple Lossless files, for Apple devices and players that do not read FLAC.
The mode and bitrate fields disappear and the same two limits as *Reduced FLAC* appear, both off: by default the bit depth and the sample rate are those of the source.

- Encoder: ffmpeg's `alac` into an `.m4a` file. 16-bit sources stay 16 bit, deeper ones are written as 24 bit; the number of channels is kept.
  With *Maximum frequency* on, 88.2 and 176.4 kHz become 44.1 kHz and 96 and 192 kHz become 48 kHz; with *Maximum depth* on, deeper than 16 bit
  becomes 16 bit with triangular dither (the same decision code as Reduced FLAC; the preview reports how many tracks are resampled or reduced).
- Tags, cover and ReplayGain: as for AAC (MP4 atoms, `covr`, `----:com.apple.iTunes:replaygain_*`).
- Verification: the written file must be ALAC and, when no limit applies, its decoded audio (32-bit samples) must be identical to the source's. When
  a limit applies, frequency, depth, channels and duration (0.1 s) are checked, then tags and cover.
- Comparison: an ALAC reference is compared with the exact decoded audio. If it is identical the verdict is *Equivalent* (or *Metadata differences* if only tags or cover differ);
  if not, *Audio differences* with the usual fidelity metrics.
- History and reports call the destination *ALAC* (read from the file's codec).

Playlists (an option of each destination, off by default). It writes `<album name>.m3u8` in the album folder:
UTF-8, `#EXTM3U`, for each track `#EXTINF:<seconds>,<artist> - <title>` and the relative path with a forward slash, in disc
and track order. It is written after all the tracks in the folder have been verified: if one failed or was not written, the playlist
is skipped with the reason, while a track that was already present (skipped) does not block it. An album written to several folders
gets one playlist per folder, with only the tracks of that folder. If two destinations write to the same folder,
the first (in the order FLAC, MP3, Phone) is called `<album>.m3u8` and the others `<album> (MP3).m3u8`, `<album> (Opus).m3u8` or `<album> (AAC).m3u8`. In the history it is a file
of type `playlist`.

### Source integrity check

After every load, `flac -t` starts in the background on each FLAC (full decode and comparison
with the STREAMINFO MD5; read-only, no file is modified). The result is cached per
track, tied to the source's size and mtime: if the file changes it is checked again.

| Status | Meaning |
|---|---|
| ok | decode succeeded and MD5 matches |
| *Corrupt* | decode error or MD5 mismatch (the `flac` message is in the tooltip) |
| *Not verifiable* | decode succeeded but the STREAMINFO MD5 is absent (all zeros); the FLAC export can fill it in, see "Missing STREAMINFO MD5" |
| *Check failed* | the check did not start (e.g. `flac` missing, unreadable file) |
| *Check in progress* / *Not verified yet* | check queued or running |

The UI shows a badge in the album list (*N corrupt*, *not verifiable*, *checking n/m*, *intact*),
the *Integrity* column in the grid (hidden by default: enable it from *Columns*; a corrupt track gets an icon in the *File* cell anyway), the
*Problems only* filter in the *All tracks* view and the *Start integrity check* button (all albums, the
checked albums, the track selection) with a progress indicator and *Stop*. The job uses at
most `MAX_ENCODERS` processes, shared with the export and the post-export verification.

In the export: a corrupt track is a blocking error, unless *Force* is switched on for that row in the
preview (with confirmation: the copy will have the same defects). Forced tracks are
recorded in the run (`forced`) and listed in the report. A non-verifiable track produces only an information note in the
preview (not a warning); if the check has not finished, the preview warns “No conflicts found in the destinations (or check not run yet)”.

### Status of an album

One `AlbumStatus` summarises an album in three densities (album page card, the *Status* column of the Workspace list with a
popover, the rows of the Export page). It shows a single pill, the worst of three tiers: *Ready to export* (green), *N to decide*
(amber) or *Blocked: 1 corrupt track* (red), plus *Pipeline not run* (blue) while the pipeline would still change the
album's tags (what it would fix is not counted yet). Only items of the *block* and *decision* tiers are action items (at most three,
then "+N", each with its one-click fix: *Unify to “X”*, *Crop to a square*, or *Go to the field*, which selects every track
of the album and focuses that field of the side panel); notes never count. A required tag that is missing is one
kind of finding ("Missing tag: TRACKNUMBER", blocking for the track number, a decision for the others), whether it
comes from the album summary or from the pipeline check. *Details* (closed, remembered) lists, as plain
rows: integrity, analysis with a *Spectrogram* link, levels (DR, true peak), cover, source format and conversion notes, destination
check, path and the notes. Positive states ("intact", "CD consistent", "embedded") are never badges, and one fact appears in one
place. The album list shows the artist, year, tracks, format ("from ALAC") and *N unexported changes* under the album name; the
provider evidence ("why suggested") is the tooltip of the provider select.

### Spectral analysis and hi-res authenticity

On request (the *Start analysis* button, on all albums, the checked albums or the selected tracks;
or automatically after loading if you switch on *Analyse automatically after loading* in *Settings › General*,
off by default because it is heavier than the integrity check), FlacFlow reads, read-only, 5 windows of about 4 s spread over the track (the first and last
5% are skipped; for short tracks the windows get shorter) and computes:

- cutoff frequency: average power spectrum (Welch, Hann window, 8192 FFT) in 100 Hz
  bands. The noise floor is the median of the highest 8% of the band; the cutoff is the end of the
  contiguous region (at least 300 Hz) more than 10 dB above the floor (and at most 80 dB below the mid
  frequencies, to ignore the weak images left by resamplers). If the floor cannot be told apart from the
  mids (less than 30 dB difference) the content reaches Nyquist. The cutoff is sharp
  (“brick-wall”) if two 300 Hz stretches around the cutoff differ by at least 20 dB;
- effective bits (files above 16 bit): share of non-zero samples with the low bits at zero; if the 8
  least significant bits are zero in 99.9% of the samples the file is a 16 bit padded to 24;
- verdict with high/medium/low confidence and an explanation, one or more of: *Authentic Hi-Res*
  (content above about 26 kHz in a file of 88.2 kHz or more), *Upsampled?* (sharp cutoff
  between 15.5 and 27.5 kHz in a file of 88.2 kHz or more), *Possibly lossy* (sharp cutoff between
  15.5 and 20 kHz), *Fake 24-bit?*, *Consistent CD quality* (content up to 20 kHz or more),
  *Inconclusive*. A very weak signal (RMS below -50 dBFS) or one almost without mid frequencies
  (a low sine wave, silence) always gives *Inconclusive*, so a file with no evidence is not flagged as suspect.

The result (JSON) is cached per track, tied to the source's size and mtime. In the UI: a badge in the
album list (*Authentic Hi-Res*, *Upsampled?*, *Possibly lossy*, *Fake 24-bit?*, *Inconclusive*, with tooltip; same color and icon everywhere), an *Analysis* column
(hidden by default) with icon and cutoff frequency, a *Suspects only* filter in *All tracks*, and
a progress bar with *Stop*. The spectrogram (`ffmpeg showspectrumpic`, log scale,
0 Hz to Nyquist, cached in `/config/cache/spectrograms`, capped at 500 MB: the least
used files are deleted first) opens from a row's context menu
(*Spectrogram…*) or from the side panel with a single track selected. It also shows reference lines
at 16, 19.5, 20, 22.05 and 24 kHz, the detected cutoff and the verdict.

#### Dynamic range, true peak and clipping

The analysis also reads each track in full once (about 2 seconds for a 5-minute 24/96 file) and stores, per track:

- DR, by the DR Meter method: 3 second blocks, per channel the RMS of each block (with the meter's `sqrt(2)` factor,
  so a full-scale sine reads 0 dBFS) and its peak; the loudest 20% of the blocks by RMS give `RMS_top`, and
  `DR = 20 log10(second-highest block peak / RMS_top)`; the track DR is the rounded mean over the channels. A pure sine
  therefore has DR 0, steady noise about 11, dynamic music 12 to 20, loud masters 5 to 8. The album DR is the rounded mean of the track DRs;
- true peak in dBTP (ffmpeg `ebur128=peak=true`, 4x oversampling, one decimal, so a few tenths of a dB of tolerance as in
  any BS.1770 meter); the album shows the worst one;
- clipped runs: stretches of at least 3 consecutive samples at full scale for the file's bit depth.

The *Analysis* column shows `DR n` next to the cutoff (a warning icon when the true peak is above 0 dBTP or there is clipping, details in the tooltip),
the album card shows the album DR and the worst true peak. In the album warnings: "true peak above 0 dBTP" and "clipping" (more than 10 clipped runs in a track). They are information only.
Results from earlier versions have no DR and show `DR —` until the next *Start analysis*, which recomputes those tracks once (up to date results are not redone).

Limits: it is a heuristic and never blocks the export. A digital master filtered at 20 kHz can
look lossy (low confidence between 19 and 20 kHz); a real hi-res file with very weak ultrasonics (more
than 80 dB below the mids) can come out inconclusive; dithering with noise shaping or a file
with only strong resampling images can pass for hi-res; a 24 bit file with its volume lowered
after padding is not recognized as fake. Quiet material or material poor in high frequencies is
inconclusive by construction.

### Listening in the browser

A *Play* button in each row of the tag grid (next to the file or album name), in the side panel when one track is
selected and in the spectrogram dialog plays the track in the browser (FLAC is served as is, with HTTP range requests, so seeking
is immediate; a converted WAV, AIFF, ALAC or DSD source plays its staged FLAC). A slim player bar appears at the bottom of
the page with play/pause, the position (a slider with the time), the title and album, previous / next track within the
album and *Close*. There is a single player: starting another track replaces the current one, a track that ends moves to the next
one of the album, and playback continues while you move between Workspace, Export, Tools and Settings. It stops when the workspace is
closed or changed. `Space` toggles play/pause while the player is open and the focus is not in a field or on a button.
In the spectrogram dialog a vertical cursor follows the playback; click the image to jump to that point (and keep playing).
Nothing is written anywhere: the player only reads the same files the app already reads.

### Reduced FLAC

The fourth destination, `flac_lite`, is off by default: a FLAC with a cap on frequency and depth, for devices that cannot
handle high resolution. In the export profile it has its own block (*Reduced FLAC*) with base folder, template, cover,
`cover.jpg`, ReplayGain and playlist like the other destinations. Existing profiles get it disabled through migration 0019.
On the Export page it appears as the fourth checkbox, and in badges and in the history it is called *Reduced FLAC*.

- Limits, each of which can be enabled on its own: maximum frequency (88.2 and 176.4 kHz become 44.1 kHz, 96 and 192 kHz become 48 kHz, the same
  rule as for MP3) and maximum depth of 16 bit with triangular dither. To keep the frequency and reduce only the depth, switch off
  the frequency limit, and vice versa. Frequencies up to 48 kHz never change.
- A file already within the limits is written as in the FLAC destination: copy with rewritten metadata and identical audio frames (same
  STREAMINFO MD5). The others go through `ffmpeg` (resampling with soxr if the binary includes it, reduction to 16 bit with dither)
  to ffmpeg's FLAC encoder; tags and covers are then written with mutagen, as for FLAC.
- Compression level from 0 to 8 (default 8). It applies only to re-encoded files: a file that passes through as is keeps the source's frames.
- Verification: `flac -t` on each written file. For a re-encoded file, the STREAMINFO frequency, depth and channels are checked too,
  along with the presence of the MD5, the duration (tolerance 0.1 s), tags and images. For a file that passes through as is, the FLAC checks apply
  (MD5 equal to the source).
- The preview reports how many tracks will be resampled or reduced. ReplayGain is computed on the source.
- The default base folder is `flac_lite` inside an export root, but only if it neither contains nor sits inside the default folders of
  FLAC and MP3 (with a single `/export` root it is `/export/flac_lite`). With the default roots (`/export/flac`, `/export/mp3`) there is
  no default: to enable reduced FLAC you choose a base folder, and until one is set the profile cannot be saved as active and the preview
  asks you to choose a base folder for *Reduced FLAC*. In no case can the base folder of an active destination sit inside that of
  another (or contain it), for all destinations: the profile is rejected and the preview reports the error. Identical folders remain the
  usual shared destination, and two destinations that write the same file in the same folder are a conflict reported by the preview.
- The destination check and *Folder check* recognize it (`flac -t` on its files), *Apply structure* offers its template, and
  the settings import carries it along with the profile. Duplicate detection by MD5 remains only for the FLAC destination.
- Requirements: `ffmpeg` and `flac` in the PATH, as for the other destinations.

### Checksum files

The FLAC and Reduced FLAC destinations have the option *Checksum files*: *None* (default), *.ffp*, *.md5* or *both*. For each album folder written by the
run, after its audio files have been verified, FlacFlow writes next to them:

- `<album folder name>.ffp`: one line per FLAC, `filename.flac:<STREAMINFO MD5, 32 hex digits>`, the format archivists use. For a file with no MD5 in the header
  (a forced track) the MD5 of its decoded audio is written instead.
- `<album folder name>.md5`: one line per audio file, `<MD5 of the whole file>` + two spaces + the relative name (the `md5sum` format: `md5sum -c Album.md5` works).

File names are relative to the folder of the checksum file, with forward slashes, discs included (`Disc 1/01. Title.flac`); a multi-disc album has one file in the album
folder. Only the audio files are listed. The files are written atomically, are not written if a track of the folder failed, follow the usual conflict choice (skip or overwrite),
appear in the export preview and in the history (as *checksum*), and are not listed in `flacflow.json`, like playlists. If two destinations share a folder, the second
file is called `<name> (<destination>).ffp`. *Folder check* verifies them and *Apply structure* moves them with the album and rewrites the names inside.

### Post-export verification

With *Verify each file after writing* on (per destination), each written file is read back before it is considered done;
the item goes from *written* to verified, or to verification failed (with the detail):

- FLAC: `flac -t` on the exported file; STREAMINFO MD5 equal to the source's (if it is
  all zeros and was filled in by the export, equal to the MD5 computed for it; if it is all zeros and was not filled in, the hash of the
  decoded PCM of source and output is compared); Vorbis comments and images
  read back identical to the expected ones (overlay tags, cover after resizing).
- MP3: full decode with `ffmpeg -v error` without errors; decoded duration within
  0.1 s + 2 MP3 frames (2 × 1152 samples) of the source (encoder delay/padding); ID3 tags read back:
  version as per the profile, ID3v1 present only if requested, same frames and values as the mapping,
  cover (APIC) present only if expected.
- Reduced FLAC: see "Reduced FLAC".
- `cover.jpg`: read back and compared byte for byte.
- For a *forced* track, the `flac -t` on the output is replaced by a comparison of the decoded audio
  (skipping over errors) with the source.

In the report: counts of *verified* / *verification failed*, a list of the failures with the reason, a list
of the forced tracks; during the export the file in progress shows the phase *verification*. With *Verify each file after writing*
off, the items stay *written*.

### ReplayGain

An option per destination in the export profile (*Settings › Export*): *Off* (default),
*Track*, *Track + album*. Only tags are written; the audio is never modified (no
`--scale`, no mp3gain).

- Calculation: ReplayGain 2.0 (EBU R128, reference −18 LUFS) with `ffmpeg ebur128` on the FLAC source.
  Track gain = −18 − integrated loudness, rounded to 2 decimals (`-3.21 dB`); peak = linear true
  peak with 6 decimals (`0.987654`). The album gain comes from the integrated loudness of all the
  tracks put in sequence (`concat`), not from the average of the gains; the album peak is the maximum
  of the track peaks. If the tracks of an album have different sample rates or channels, before the concat
  they are converted to the album's most frequent format (the highest one in a tie).
- What counts as the album: the album as grouped in the workspace (overlay), with all its
  tracks, including those not selected for export. For this reason the album gain does not change if only
  part of the album is exported.
- Tags: FLAC `REPLAYGAIN_TRACK_GAIN`, `REPLAYGAIN_TRACK_PEAK` and, in album mode,
  `REPLAYGAIN_ALBUM_GAIN`, `REPLAYGAIN_ALBUM_PEAK`; MP3 the same names as `TXXX` frames (ID3v2.4 and
  2.3). When the option is on, every ReplayGain tag in the overlay (in any case, plus
  `REPLAYGAIN_REFERENCE_LOUDNESS`) is replaced by the computed ones; in *Track* mode the album
  ones are removed too, to avoid leaving inconsistent values. With the option off, the overlay
  tags stay as they are. The post-export verification expects these tags.
- Silent tracks (loudness below the absolute threshold of −70 LUFS) or ones that cannot be measured: no
  ReplayGain tag for that track and a warning in the report; the export does not fail.
- Cache: measurements are saved in the database, per track (path, size, mtime) and per
  album (the set of tracks with size/mtime and the concat format); if a file changes, it is
  measured again. Each track and each album is measured only once even if both destinations need it.
  The calculation happens at the start of the export (phase *ReplayGain*, with progress),
  occupies the same `MAX_ENCODERS` slots as the encoders and stops with *Stop export…*.
- Report: per album, minimum and maximum track gain, album gain and peak, warnings.

### Export roots and base folders

- Allowed roots (`FLACFLOW_EXPORT_ROOTS`, comma-separated container paths): the
  only folders FlacFlow may write to. If the variable is not set, the two legacy variables
  `FLACFLOW_EXPORT_FLAC` / `FLACFLOW_EXPORT_MP3` apply (defaults `/export/flac`, `/export/mp3`).
  The roots are created (if missing) and checked at startup; the list with any problems is
  in `/api/config` and in Settings › Export.
- Base folder of each destination in the export profile: an absolute container path
  inside a root (resolved paths, symlinks included). You choose it with *Browse…* (a browser limited
  to the roots, with *New folder…*); the template preview shows the full path. The
  folder is created at export if missing. Existing profiles receive the legacy roots as their base
  (FLAC → `/export/flac`, MP3 → `/export/mp3`).
- Overlap check: a base folder (and each root, at startup) cannot be
  equal to, inside, or contain the source (`/source`), the configuration (`/config`) or the
  workspace folder. The comparison uses normalized paths and also the identity on disk (device +
  inode, walking up the folders): it catches the same disk mounted twice under different names
  (`/mnt/user/Music` on `/export` and `/mnt/user/Music/Acquisti` on `/source`). For each folder it
  is about to write to, the preview re-checks all ancestor folders. Limit: if the source is
  mounted *under* the base folder more than two levels down and no output path crosses it,
  it cannot be detected; in any case FlacFlow never writes inside the source.
- Shared destinations: FLAC and MP3 can have the same base folder (or nested folders);
  the templates stay separate. The same full path for the two destinations is a blocking
  error (in practice it does not happen, since the extensions differ); if both want `cover.jpg`
  in the same folder it is written only once (the second row is *shared*).
- History and temporary file cleanup: the history stores the absolute path and the base folder of each
  file, as information only. Changing the base folder or the template of a profile does not touch the files
  already exported, which stay where they are. At startup, leftover temporary files from interrupted exports are cleaned up in
  all roots (visit limited in depth, without entering the source).
- Settings import: the base folders are exported in the file. When importing on another
  installation, a base folder that is not valid there (outside the roots or overlapping) is
  replaced by the destination's default, with a warning in the preview, so the files stay
  portable.

Examples:

- *Same folder for FLAC and MP3*: root `/export`, base `/export/Musica` for both (different
  templates if needed: `…/{title}` + extension).
- *Separate folders*: two volumes `/export/flac` and `/export/mp3` (default), or one root and the bases
  `/export/FLAC` and `/export/MP3`.
- *Single volume*: `/mnt/user/Music/Esportati:/export` and `FLACFLOW_EXPORT_ROOTS=/export`.

### Export preview warnings and errors

- Blocking errors: two tracks going to the same file (compared case-insensitively,
  as on SMB), required tags or path segments that are empty, a source file that changed or disappeared after
  loading, export roots that are not writable or that overlap the source.
- Invalid tag names (non-ASCII characters or `=`) are blocking errors for that track; the
  `tag_set` / `tag_from_path` rules skip them with an error warning.
- Everything in the preview has one of three tiers, by consequence: *blocks* (red: corrupt files, missing `TRACKNUMBER`), *needs a
  decision* (amber, always open, with a one-click fix when there is one: split album, inconsistent values, required tag missing,
  files already at the destination, cover only in the folder) and *notes* (neutral, collapsed, never counted: DR, true peak,
  clipping, upsampling or lossy suspicion, small or non-square cover, missing MD5, likely duplicate, no provider). The mapping lives in
  `backend/flacflow/core/tiers.py`; the API carries a `tier` field.
- Files that already exist at the destination (the only source of conflicts: the history does not count; compared case-insensitively, also on
  folders: the preview shows the real path on disk and new files go into the folders that already exist,
  without creating twins that differ in case): you choose *Skip existing files* or *Overwrite* (with confirmation).
- Album written to several folders (a decision, highlighted): this happens, for example, when a
  track has an `ARTIST` with several values and `ALBUMARTIST` is missing, and `{albumartist|artist}` produces a
  different folder. The warning lists the folders and the tracks responsible. The fix is to set
  `ALBUMARTIST` on the album; when the first template segment uses only `albumartist`/`artist` there is the
  *Set ALBUMARTIST on the whole album* button (uses the most frequent value; undoable with `⌘Z`).

### Comparison with the previous workflow

Tools › *Compare* validates FlacFlow against what you did before (MP3s produced by other programs, FLACs cleaned up with scripts). It requires an open workspace. It never writes anything to the export folders or the sources.

1. References: you drag in one or more `.mp3`/`.flac` files (uploaded as a stream to `/config/tmp/compare/<session>/`, max 300 MB per file; the 25 MB limit on images is unchanged), or you pick files or whole folders in the read-only browser of the `FLACFLOW_EXPORT_ROOTS` roots. If `FLACFLOW_REFERENCE_ROOTS` is configured, a third source *References* appears next to the export folders, with the same browser and the same automatic matching; without reference roots the source is not shown. The format is checked from the content, not from the extension.
2. Matching with the workspace tracks: by tag (album + disc + track), then similar title (similarity ≥ 0.85 after removing case, punctuation and suffixes like “(Album Version)”), finally duration (±1.5 s). Each row shows the confidence and the reason; you can correct it with the searchable dropdown or exclude it. Pairs with confidence under 50% start out excluded.
3. Comparison: you choose an export profile (for MP3 references the profile's MP3 settings apply, for FLAC the FLAC ones, for Opus, AAC and ALAC those of the Phone destination, cover and ReplayGain included). For Opus and AAC the verdict uses wider fidelity thresholds (ΔSNR 2.0 dB for Opus and 1.5 dB for AAC against 1.0 dB for MP3) and an average bitrate within 15%. FlacFlow produces each track's output with the same code as the export, within the `MAX_ENCODERS` limit, and compares it. The job runs in the background with progress and *Stop comparison*.
4. Results: a summary per album and one row per track with the verdict; expanding it shows the *Format*, *Tags*, *Cover* and *Audio* tabs (format, tags, cover, audio; the last with the chart of the average spectrum of reference, FlacFlow and source). *Download JSON report* saves everything; *Discard session* deletes the temporary files (sessions expire after 24 hours anyway, and leftovers are deleted at startup).

What is compared:

- *Format* for MP3: version/layer, sample rate, channels and stereo mode, CRC, Xing (VBR/ABR) or Info (CBR), frames, minimum/maximum/average bitrate and, from the LAME tag, encoder version, VBR method, `-V` level (from the preset field, falling back to the quality field), `-q`, lowpass, minimum bitrate or ABR, encoder delay and padding, tag and music CRC. For FLAC: sample rate, bits, channels, samples, STREAMINFO MD5, vendor.
- *Tags*: ID3 version, text encoding, each frame (TXXX by description) or Vorbis field: same / equivalent / different / only in the reference / only in FlacFlow. *Equivalent* flags differences of form only (date `2020` versus `2020-01-01`, trailing spaces, `3` versus `3/12`, multiple values joined by `/`); nothing is normalized behind the scenes. ID3v1 and APEv2 as well.
- *Cover*: presence, format, dimensions, size, type, identical sha256 or perceptual hash distance (aHash/dHash).
- *Audio*: for FLAC, equal MD5. For MP3, the reference, the FlacFlow output and the source are decoded to float32 at the same frequency (same rule as the encoder: 96/192 kHz → 48, 88.2/176.4 → 44.1). ffmpeg honors the encoder delay/padding of the LAME tag, then a fine alignment by cross-correlation (FFT, ±4096 samples, on a 10 s segment of the track) absorbs the residual differences, for example a reference without gapless info. The measurements are integrated loudness (LUFS) and true peak, the residual of the *null test* (reference − FlacFlow, in dBFS and relative to the signal), fidelity to the source (SNR of each MP3's residual against the FLAC), the cutoff frequency and the average spectrum.

Verdict per track: equivalent (same mode/VBR quality/minimum bitrate or target, sample rate, channels, ID3 version; |ΔSNR| ≤ 1 dB; |ΔLUFS| ≤ 0.2 LU; tags and cover without real differences), metadata differences (equivalent audio but different tags, cover or ID3 version), audio differences (with the causes, for example «qualità VBR diversa», different VBR quality). The thresholds are constants in `backend/flacflow/core/compare/verdict.py`. Two MP3s from the same source are never byte-for-byte identical (dither, lame version): that is why fidelity to the source is used instead of file equality.

### Destination check

When the workspace is loaded, a background job starts (job bar, with *Stop*) that looks at what is already where
the export would write. It repeats when the profile, its template or the destinations chosen on the Export page change. With the
default profile (the first one) it uses its active destinations. These are non-blocking warnings: they appear on the album (the
*Destinations* column, the album card) and again in the export preview. Nothing is saved: the results live as long as the workspace.

- *Already in FLAC* (or MP3, Phone, Reduced FLAC): the album folder computed from the template already contains files. The badge lists
  the folder and the first files. The real conflict (same file) is then decided in the preview: skip or overwrite, with confirmation.
- *Likely duplicate* (FLAC destination only): in the first-level folder of the template (usually the artist) it looks for
  FLACs with the same STREAMINFO audio MD5 as a track of the album, for example an album bought again under a different title. Only
  the file header is read and the search is limited to 2000 FLACs per searched folder: if the limit is hit the badge says so
  (“Partial search”). Files in the album's own folder are already covered by *Already in …*. Tracks whose source has no MD5 cannot be
  searched: the export preview lists a note *Duplicate search not possible: MD5 missing* (or the partial variant) for that album. There is no badge on the album list.

### Export history

FlacFlow records every file it wrote and verified (destination, absolute path, size, mtime, sha256 computed on the final bytes,
source track, album folder, workspace, profile) and the archive moves. Only *verified* files are recorded
(or *written*, if verification is off in the profile); skipped files and files that failed verification do not enter the history.

The history is informational only: no function reads it to decide anything (conflicts, cleanup, purchases, warnings).

- Export › History (with a link from Settings): list of runs (date, workspace folder, profile,
  files written / removed per destination), expandable down to single files. *Forget this run* and *Clear history*
  delete only the database entries (with confirmation): exported files are never touched.
- Retention: in Export › History you set how many days to keep entries (default 90, `0` = no limit). Older
  entries are deleted at startup and once a day (and right after saving a shorter value). The setting is in the settings
  file (`general.history_retention_days`).
- If a new export overwrites a file with the same path, the old entry stays but is marked *overwritten*.

### Folder check

Tools › *Folder check* checks a folder inside the export roots (you choose it with the same folder picker as the
exports, limited to the roots; folders inside `FLACFLOW_REFERENCE_ROOTS` are accepted too). It does not use the history and changes nothing. For each audio file (`.flac`, `.mp3`, `.opus`, `.m4a`):

- decoding: `flac -t` for FLACs (which also compares the STREAMINFO MD5; without an MD5 it is a warning), full decode with ffmpeg
  for MP3, Opus and M4A, with all the errors ffmpeg reports;
- required tags: those of the active *Check required tags* rule in the Common pipeline (if there are several, the union
  of their tags; if the rule is missing or off, the rule's default list: `TITLE`, `ARTIST`, `ALBUM`). For MP3s the tag is looked up
  in the matching ID3 frame (`TITLE` → `TIT2`, and so on, otherwise `TXXX`);
- cover: embedded in the file, or an image file with one of the cover names (Settings › General) in the folder;
- manifest: if an album folder contains a `flacflow.json`, the size and sha256 of each listed file must match; missing
  files and differences are in the report;
- checksum files: every `.ffp` (STREAMINFO MD5 of each FLAC) and `.md5` (MD5 of each whole file) found is verified line by line; mismatches, missing files and
  unreadable files are listed per checksum file and count as problems.

The report stays in memory (it is not saved) and downloads as JSON; the view shows the files with problems first. The job uses the same
`MAX_ENCODERS` slots as the others, stops with *Stop*, shows progress in the job bar and does not start during an export.
If it finds errors it sends the `audit_problems` notification (*Folder check: problems found*, folder check: problems found).

### Apply structure

Tools › *Apply structure* reorganizes a folder that was already exported (or created by hand) with a template, without going through the workspace. It does not
use the history: it looks only at the files that are there.

1. You choose a folder inside the export roots (reference roots are read-only and are rejected, like the source,
   the configuration folder, the staging area and the archive roots; a folder that *contains* one of them is rejected too, for example
   `/source` mounted inside the chosen folder, and protected folders under the chosen folder are neither read nor touched) and a template: that of a destination of a profile, or one
   written there (with the same live validation as the export settings); it starts as the FLAC template of the first profile. The path is relative to the chosen folder.
   The page says that the preview comes from the files in the chosen folder, not from the open workspace.
2. *Analyse folder* starts a background job (job bar, with the files read, *Stop*) that reads the tags of every `.flac`, `.mp3`, `.opus` and `.m4a` file (subfolders included; symbolic links are skipped)
   and computes the new path with the same template engine and the same sanitization as the export. Each file keeps its
   extension. `multidisc` and the disc number come from the tags (`DISCNUMBER`, `DISCTOTAL`) or, failing that, from the distinct discs
   found for the same album and the same album artist in the analyzed set (also from a folder name such as `CD2`).
3. The preview shows old → new grouped by album, with a checkbox per file and per album. Left out, in separate lists: files
   already in place, those with missing template variables, conflicts (with a file that exists and does not move, or between two files
   being moved, case-insensitively) and unreadable files.
4. When an album's folder (or the folders of its discs) ends up in a single new folder, the related files follow it: images
   `.jpg` and `.png`, extras `.pdf`, `.cue`, `.log` and `.txt`, `flacflow.json`, the `.m3u8` playlists and the `.ffp` / `.md5` checksum files. Playlists, the manifest and the checksum files are rewritten with
   the new relative paths. If the album does not move as a whole (deselected files, conflicts) the related files stay where they are; a related
   file whose new place is already taken does not move and the report says so.
5. *Apply* starts a background job (job bar, *Stop*). On the same filesystem it is a rename; across different filesystems
   the file is copied, verified (size and sha256) and only then is the original deleted. Nothing is ever overwritten: if the destination
   exists the file does not move. At the end, folders left empty are deleted up to the chosen folder, which is excluded.

If the folder changes between the preview and the start (files added, removed or modified) the start answers with an error and the preview must be regenerated. The start does not re-read tags: it uses the plan from the analysis job and only re-checks the list of files.
The final report is on the page and downloads as JSON; the run also appears in the history, as information only. Analysis and moving do not start during
an export or a folder check (and vice versa).

### Workspace cleanup

After the export, *Clean up workspace…* acts only on albums that were exported successfully and verified.
There are three modes:

| Mode | Effect |
|---|---|
| *Remove from workspace* | The source files stay where they are; exported albums are removed from the workspace |
| *Archive originals* | The source folders are moved, unmodified, to the archive folder (see below); preselected if the archive is configured, or when it was the last choice |
| *Delete sources and remove* | Permanent deletion, with a second confirmation by typing the number of files |

(The *Processed* folder and the *Move* mode no longer exist. An imported settings file
that still contains `processed_dir` is accepted, but the entry is ignored with a warning
in the preview.)

Safety rules:

- Albums with forced tracks (a corrupt source exported on request) can be left or archived
  (moving destroys nothing), but not deleted: *Delete sources and remove* does not apply to them,
  and the dialog explains why.
- A file counts as exported only if it was written and verified by that export (*written* is enough
  only if verification was off for that destination in that run; *verification failed* never
  counts, and blocks the album even for *Remove from workspace*). Files *skipped* because they were already
  present at the destination count only for FLAC, and only if the existing FLAC has the same audio MD5
  (STREAMINFO, non-null) as the source; skipped MP3 files cannot be verified.
  Albums with unverified skipped files appear as an information line (“X” was skipped (already at the destination): it stays in the workspace) and are
  admitted only to *Remove from workspace*, unless you tick *Include these albums anyway in “Archive originals” and “Delete sources and remove” (I accept the risk)* (an explicit opt-in).
- If tags, covers, album grouping or the source file were modified after the export,
  the album is blocked for *Delete sources and remove* (“modified after the export: export again”); *Remove from workspace*
  is always possible.
- If the export had no FLAC destination (MP3 only), *Delete sources and remove* requires an extra
  explicit confirmation: the source FLACs would be the only ones.
- A folder is deleted whole only if every audio file inside it has been
  exported; the list of non-FLAC files that are deleted with the folder (images, PDFs, cue…) is
  shown by name (up to 200). Otherwise only the exported tracks are touched.
- Only tracks whose files were actually deleted are forgotten by the workspace:
  if an operation fails, those tracks stay.

### Archiving originals

Archiving keeps purchases as they arrived, separate from the processed FLACs/MP3s.

- Archive roots: `FLACFLOW_ARCHIVE_ROOTS` (comma-separated container paths, none by
  default), e.g. a dedicated volume `/mnt/user/Music/Originali:/archive` with `FLACFLOW_ARCHIVE_ROOTS=/archive`.
  At startup they are created if missing and checked (writable, no overlaps): `/api/config` and
  Settings › General show their status. An archive root cannot overlap `/source`,
  `/config` or the export roots (and vice versa).
- Archive folder: Settings › General › *Archive of originals*, with the same folder browser as the
  exports (*New folder…* included); with a single archive root the picker opens on it, and *Remove* clears the folder. It must be inside a root and outside the source,
  configuration, workspace and export base folders, and cannot contain them: the check compares paths
  and also device/inode (the same folder mounted twice under different names). With exactly one archive root and nothing ever chosen, that root is the archive folder; *Clear* (an
  explicit empty value) turns archiving off. Empty = archiving not
  configured (in *Clean up workspace…* the option is disabled with a link to the settings).
  The settings file includes it; imported on an installation where it cannot be used, it becomes empty,
  with a warning (like the base folders).
- What *Archive originals* does: for eligible albums (the same rules as *Delete*: exported and
  verified, not modified after the export) it moves the whole source folder, or only the exported files if
  other tracks remain in the folder, to `<archive folder>/<path relative to the workspace folder>`,
  for example `Acquisti/2026-12 OTOTOY/Night Signals` → `<archive>/2026-12 OTOTOY/Night Signals`.
  It never overwrites (if the name exists it appends ` (2)`), does not follow symbolic links, and re-checks
  the overlap right before writing. On the same disk it is a single move; across different disks it copies,
  verifies (size and sha256 of the audio files) and only then deletes the source: if anything fails the
  copy is undone and the source stays where it was. Folders left empty are removed up to the
  workspace folder, which is excluded. The exception is a workspace folder that is itself the folder of an archived album (the purchase): if it ends up empty it is removed. A container like `Acquisti` always stays, as do the source root and the parent of a ZIP. If the workspace folder is itself the album, the files end up
  directly in the archive folder.
- History: every move is recorded as information (original path → archive path, date,
  run). Nothing reads it back: an archive opened later as a source is a source like any other.
  *Forget* and the history retention delete these entries too.
- The cleanup report lists every move (from → to) and any failures with the reason, in the
  run view and in Export › History (*Archived originals*).

### ZIP archives as source

Purchases often arrive as `.zip` (Bandcamp, Qobuz…). The `/source` browser shows `.zip` files
next to the folders, with an icon, the number of FLACs inside and the decompressed size
(read only from the ZIP's central directory: nothing is extracted to browse).
*Open as workspace* on a ZIP:

1. Checks the ZIP: valid file, no encrypted members (rejected with a message), protection against
   *zip-slip* (absolute names, `..`, drive letters, backslashes → ZIP rejected), symbolic links
   ignored with a warning, limits on the number of entries (`FLACFLOW_ZIP_MAX_ENTRIES`, 20000), total
   decompressed size (`FLACFLOW_ZIP_MAX_BYTES`, 50 GB) and suspicious compression ratio
   (`FLACFLOW_ZIP_MAX_RATIO`, 200), free space in the staging area (extracted size +
   `FLACFLOW_ZIP_FREE_MARGIN`, 512 MiB).
2. Extracts in the background, with progress (in the Workspace and in the job bar) and cancellable (closing
   the workspace removes the partial folder), only FLACs, images (jpg/jpeg/png) and useful
   files as extra files (pdf, cue, log, txt); the rest is skipped. Reading from the ZIP checks the CRC of
   each member.
3. It then works on the extracted copies (tags, integrity, analysis, ReplayGain, comparison, export). The ZIP
   is never modified; if it changes after opening (size or date) the export reports it as
   “source changed”.

The staging area is `FLACFLOW_STAGING` (default `/config/staging`). For very large hi-res ZIPs it is worth
mounting a dedicated volume (e.g. an SSD cache: `/mnt/cache/flacflow-staging:/staging` with
`FLACFLOW_STAGING=/staging`). It cannot overlap `/source`. Each subfolder is
`<workspace id>-<random>` with a marker file: at startup only folders of that form
that no workspace references are deleted.

In the history and in the headers the source is
`path/of/the/zip.zip!inner/path.flac` (the `!` is never resolved as a real path under
`/source`).

The extracted copies are always deleted: when the workspace is closed and, in the three modes,
as soon as no track is left in the workspace (if *Remove from workspace* leaves albums that have not been
exported yet, the staging folder stays as long as they are needed). *Archive originals* and *Delete sources and remove* act on the ZIP,
which is indivisible: they are possible only if all the albums inside are exported and verified (and the
ZIP is still the one that was opened); otherwise only *Remove from workspace* remains, with the explanation in the dialog.
*Delete* asks you to type the number of files (1 ZIP + the files inside it, shown in the summary).
*Archive originals* moves the ZIP to `<archive folder>/<name>.zip`, regardless of the subfolder of
`/source` it came from (the workspace root is the folder that contains the ZIP, as for
folders); if the name exists “(2)” is appended. The move is in the report and, as information, in the history.

A ZIP workspace survives a restart as long as its staging folder exists; if it is missing
it becomes an error *Staging missing: reopen the ZIP*. There is no automatic re-extraction: it could be
tens of GB. An extraction interrupted by a restart ends with the interrupted-load error and
the partial folder is removed.

### Other source formats

Besides FLAC, a workspace folder accepts ALAC (`.m4a` with the ALAC codec), WAV, AIFF (`.aiff`, `.aif`) and DSD
(`.dsf`, `.dff`), also mixed in one album. An `.m4a` that holds AAC is refused with a message (the file is not
loaded, the rest of the album is). The browser, the new purchases check and the album detection treat these files like FLACs.

When the workspace is opened, each non-FLAC file is converted into a FLAC in the staging area (the same place
used for ZIP archives, with the same cleanup). It is a background job with progress in the job bar, you can stop it
(closing the workspace removes the partial copies), and the workspace becomes usable when it ends. A folder with only FLAC
files starts as before, with no conversion. Before converting, FlacFlow estimates the space from the durations and
stops with a clear message if the staging area does not have enough free space. The originals are never modified.

- PCM (ALAC, WAV, AIFF): `ffmpeg` decodes and `flac -8` encodes, keeping bit depth and sample rate. The MD5 of the new FLAC must
  equal the MD5 of the decoded source PCM (same rule as "Missing STREAMINFO MD5"); on a mismatch the track is reported
  as an error and not loaded. 32-bit integer and float sources are reduced to 24 bit, and the album shows a note about it.
- DSD: converted to 24-bit PCM with `ffmpeg`, at 88.2 kHz for DSD64 and 176.4 kHz for DSD128 and above (change it in
  Settings › General, *DSD conversion rate*: Auto, 88.2 or 176.4 kHz). This is a transform, not a copy, so there is no MD5
  comparison; FlacFlow checks that the decode succeeds and that the duration matches within 0.1 s. The album gets a
  *Converted from DSD* badge.
- Tags: MP4 atoms for ALAC, ID3 for WAV, AIFF and DSF, RIFF INFO as a fallback for WAV. Embedded covers are carried over as FLAC pictures.
  Everything is stored in the converted FLAC, so rules, the grid and export see an ordinary FLAC.
- Names: a converted track keeps the path of the original (`Album/01.wav`) as its identity in the grid, in the history and in the
  cleanup. The album list shows the source format (FLAC, ALAC, WAV, AIFF, DSD64, DSD128…) as badges.
- Integrity: both the converted FLAC (`flac -t`) and the original (`ffmpeg -v error -i file -f null -`) must decode completely.
- Cleanup: *Remove from workspace*, *Archive originals* and *Delete sources and remove* act on the original files and
  folders, and the converted copies in staging are always deleted. A folder that still holds an audio file that was not exported
  (any of these formats) is not removed as a whole.
- Export and manifest: export, analysis and Compare work on the converted files. With the manifest option, `flacflow.json`
  adds `source.format` (the original formats of the album) and `source.conversion` (`pcm→flac`, `dsd→pcm`), and for DSD
  `source.dsd_rate_hz`.

### Cover checks and cropping

The album warnings flag a front cover (embedded; the front cover, else the first picture) that is smaller than a minimum side
(default 500 px, *Settings › General › Minimum cover side*, 0 turns the check off) or not square (width/height outside 0.98-1.02).
Next to the not-square warning there is a *Crop to square* button that crops the largest centred square in one click.
In the side panel each cover has a *Crop* button: a dialog with a draggable square over the image (centred and as large as possible at the start;
the arrow keys move it, Shift for bigger steps, `+` and `-` change the size, a slider does too) and an optional final size
in pixels (reduces the cropped square, never enlarges). *Crop* creates a new picture in the overlay, replacing the old one on those tracks
(or on the whole album with *Scope: whole album*), as one change you can undo; the original picture and the file are not touched.
JPEG stays JPEG (quality 95) and PNG stays PNG.

### Extra files and provenance manifest

Two export profile options, for the FLAC destination only.

- Extra files (off by default: no extension selected, you enable them per profile by choosing the extensions). Copies next to the album the files with the chosen extensions
  (`pdf`, `cue`, `log`, `txt`, `jpg`, `png`; `jpg` also covers `.jpeg`). It looks for them in the album's source
  folder and in the disc subfolders of its tracks (for a ZIP, in the extracted copies) and writes them
  to the destination album folder (the same as `cover.jpg`), keeping the relative path
  (`CD1/booklet.pdf` stays `CD1/booklet.pdf`). An album written to several folders gets the files in each
  group, like `cover.jpg`. Hidden files and symbolic links are ignored (maximum 300 files per album).
- Files are not renamed: only the name is sanitized with the same table as the templates (and normalized
  to NFC). If two names produce the same file, or if the name coincides case-insensitively with a track, with
  `cover.jpg`, with another extra or with a file of another album, the preview reports a blocking error.
  A file that already exists follows the skip / overwrite choice as for tracks.
- If `cover.jpg` is active and `jpg` is among the extensions, the image chosen as the folder's cover
  (the first one matching the names in Settings › General) is not also copied as an extra, to avoid
  two copies of the same cover. Other images (`back.jpg`, scans) are copied. With `cover.jpg` off, the image
  is copied like any other file.
- The copy goes through a temporary file with atomic rename; verification reads the file back and compares size and sha256
  with the source. The history records the file as `extra`. If the source changes
  after the preview, the export asks you to regenerate it.
- A failed extra makes the album “not exported successfully”: the cleanup does not touch it.

Provenance manifest (off by default). It writes `flacflow.json` in every destination album folder, UTF-8, indented and with
a fixed key order:

```json
{
  "format": "flacflow-manifest",
  "version": 1,
  "flacflow_version": "0.3.0",
  "exported_at": "2026-12-06T21:00:00Z",
  "provider": "OTOTOY",
  "source": {"kind": "folder", "path": "Acquisti/OTOTOY/Night"},
  "profile": "Standard",
  "album": {"artist": "Yuki", "album": "Night", "date": "2020", "discs": 2, "tracks": 4},
  "files": [
    {"path": "Disc 1/01. Opening.flac", "kind": "track", "size": 123, "sha256": "…", "audio_md5": "…"},
    {"path": "cover.jpg", "kind": "cover", "size": 45, "sha256": "…"}
  ],
  "rules_applied": [{"type": "pipeline", "label": "Pipeline OTOTOY"}]
}
```

For an archive, `source` is `{"kind": "zip", "path": "<inner path>", "zip": "<ZIP path>"}`.
The `path` of the files is relative to the album folder, sorted; `audio_md5` is the STREAMINFO MD5 of tracks only.
`rules_applied` lists the pipelines and the bulk edits applied (and not undone) to the album's tracks, and is
omitted if there are none. The manifest is written last, after all the album's files have been written and
verified in that export, with a temporary file and atomic rename, then read back and recorded in the history as `manifest`.
If even a single file of the album failed or was skipped (already present) the manifest is not written and the export
shows it as skipped with the reason. A manifest that already exists follows the skip / overwrite choice.

### New purchases

A periodic check looks at the first two levels of `/source` (only the file listing and dates: no extraction and no
writing) and reports folders and ZIPs with FLACs still to process that are not the open workspace. It does not look at the history:
whatever is in `/source` has to be processed, and the cleanup (*Archive originals* or *Delete sources and remove*) takes it off the list. With
*Remove from workspace* the files stay in `/source` and so show up again.

- The tray icon in the header is a counter of the new purchases and links to the Workspace, whose empty state lists
  them (name, type, size, FLACs, when found) with *Open*, *Ignore*, *Ignore all* and *Check now* (an immediate check even if the
  automatic one is off). With a workspace open the Workspace says how many are waiting.
- Interval in Settings › General (default 5 minutes, `0` = off). Purchases already announced (and those ignored) are
  remembered only in memory: after a container restart the list is rebuilt from `/source` and a single summary notification
  is sent, “N purchases to process” (if there is at least one purchase and the *New purchases found* notification is on for a destination),
  instead of one per folder. *Ignore* lasts until the next restart.
- A top-level container (`Acquisti`, `Bandcamp`) with no FLACs of its own is not a purchase: its folders and its
  ZIPs are. A folder touched less than 30 seconds ago is considered to be copying and is reported on the next check. A folder
  without FLACs is looked at again only if its date changes (or with *Check now*). Items that disappeared from the source are forgotten.

### Automatic mode

An option per provider (Settings › Providers › *Automatic mode*), off by default, with: a switch, *Export even with warnings*,
an export profile (the first if none is chosen) and cleanup (*Leave the originals where they are* or *Archive originals*; deleting originals does not exist in automatic mode).
If the chosen profile is deleted, the automatic mode of that provider switches off and FlacFlow reports it; a chosen profile that no longer
exists still stops the purchase with a reason, without falling back to another. The integrity check starts only after the purchase has been
recognized as automatic.

When a new purchase arrives (after startup: those already in `/source` at restart do not start on their own) and a provider has the mode
on, a job processes it in an internal workspace, which your workspace does not see and cannot touch:

1. opening and loading, integrity check, provider detection. If the purchase is not recognized with certainty as a provider
   with the mode on, the job leaves it to you without saying anything;
2. provider and Common rules, then validation (the pipeline's checks) and export preview with the path check;
3. if there are no errors (and no warnings, unless the provider allows them; information notes such as missing MD5s never stop the job), export with the provider's profile, file verification, the chosen cleanup;
4. notification *Automatic mode: purchase processed* and the internal workspace is discarded.

It never overwrites: an occupied path, a corrupt file, an error, a warning that is not allowed, a failed export or a failed cleanup
stops the job. In that case the source is not touched (nothing was written before the export), the
notification *Needs attention* arrives with the reason, and the purchase stays in the bell with that reason (in memory, until restart).
The outcome also shows in the bell (queued, processing, processed, needs attention) and in the history (informational only).
While the job is working, the job bar shows *Automatic mode* with the phase.

The app has a single workspace at a time, so the job uses that same space, marked as internal: if a workspace of yours is open the jobs stay
queued until you close it, and while a job is working you cannot open a workspace (a clear message is shown), nor start *Folder check* or
*Apply structure*. Starting any of these jobs and the automatic job taking the slot all go through a single lock, so they cannot overtake each other. A job starts only if no export, folder check or apply structure is running. The export
and cleanup notifications of the internal workspace are not sent: only one arrives. Media servers are notified as for any export.

### Notifications

Settings › Notifications. You can add several destinations, each with its own switch and the events it cares about:
export finished (with counts and errors), export failed or interrupted, cleanup completed, new purchases found, integrity problems found, problems found by the folder check, media server scan failed, command after export failed, purchase processed automatically, purchase needing attention, backup failed.

- ntfy: server URL, topic, optional token (`Authorization: Bearer`), priority 1-5.
- Gotify: URL, application token, priority 0-10.
- Generic webhook: URL, POST method, JSON body with the placeholders `{event}`, `{title}`, `{message}`, `{app}`, `{version}` (inserted already
  escaped so they sit inside the quotes of a JSON string) and optional headers.
- Only `http://` and `https://` addresses are allowed. Sending happens in a separate thread with a 5 second timeout and a single retry
  (not for 4xx errors): it never slows down or blocks an export. The outcome of the last send is shown on each destination and errors
  go to the log. *Send test notification* sends a message immediately.
- Tokens and header values are stored in the database, are never returned by the API (you can only replace or remove them) and are not
  in the settings file, except with the *Include secrets* checkbox (off by default) in Import / export. When importing a file without secrets,
  an existing notification with the same name keeps its own.

### Media servers

Settings › After export › Media server. After a successful export FlacFlow asks the configured servers to update the library. You can
add several servers, each with its own switch. If you change the scheme, host or port of the URL, the stored secret is not
reused: it must be entered again (with an import the server stays off until you do). FlacFlow does not follow redirects from
servers: a redirect is an error, so the keys do not end up at another address.

- Navidrome: Subsonic API `startScan` with username and password (token and salt authentication, the password never travels in
  clear text). Navidrome has no partial scans: a full library scan starts.
- Jellyfin: API key (`X-Emby-Token` header). Partial scan with `POST /Library/Media/Updated` and the paths of the albums
  written, or the full library with `POST /Library/Refresh`.
- Plex: token (`X-Plex-Token`) and one or more section ids. Partial scan with `/library/sections/{id}/refresh?path=…` for each folder
  and section, or the whole section without `path`.
- For each server: the destinations that trigger the scan (for example only FLAC), path mapping and maximum time per request
  (default 10 seconds, a single retry on network errors and 5xx). The mapping replaces the prefix in the container with the one
  the server sees (`/export/flac` with `/music/flac`; the longest prefix wins, even with a Windows path as the target).
  Without mappings, paths go to the server as they are. A folder that the mappings do not cover, or more than 50 folders, triggers a full refresh.
- The folders sent are those of the albums written in the export (the common folder of the tracks, discs included) for the
  chosen destinations. If the export wrote nothing for those destinations (everything skipped), nothing starts. A scan starts
  even if some files in the export failed, as long as the export has finished and something was written.
- *Test* checks the address and credentials without starting a scan (`ping` for Navidrome, `/System/Info` for Jellyfin, the list of
  sections for Plex, which reports nonexistent ids).
- Requests go out in a separate thread after the export ends, one thread per server: a slow or offline server neither delays nor blocks
  the export, which counts as finished at once. The outcome appears as a row of the export report (updated as soon as it finishes) and on the
  server (last request).
- An error is never an export error: it is a warning in the report and a notification with the event *Media server: scan failed* (to be enabled in the notifications).
- Passwords, keys and tokens are stored in the database, are never returned by the API (you can only replace or remove them) and are not in the
  settings file, except with the *Include secrets* checkbox (off by default) in Import / export. When importing a file without secrets, an
  existing server with the same name keeps its own, and a new server stays off until you enter them.

### Command after export

Settings › After export › *Command after export*. After a successful export FlacFlow can run a script of yours: refresh a Beets library, sync with `rsync`,
call a webhook, and so on. It is built so that the web interface can never run arbitrary commands:

- **Where the scripts live.** In the `hooks` folder of the configuration volume (`/config/hooks` in the container). You put them there **on the host**
  (for the Unraid stack, `/mnt/user/appdata/flacflow/hooks`) with `chmod +x`. FlacFlow creates the folder at startup if it is missing.
  The interface cannot upload, create, edit or delete a script, and has no field for a command, a path or arguments.
- **What counts as a script.** Only regular, executable files directly in that folder, with a name made of letters, digits, `.`, `-` and `_`. Symbolic links,
  sub-folders and any other file are ignored and never listed. Only what is in the folder can run.
- **What the interface does.** It lists those files and, for each, lets you switch it on, choose the destinations that trigger it (a script runs when the run wrote
  files to one of them), the maximum time (default 300 seconds, up to 3600) and whether it also runs for *automatic mode* runs (default yes). These options are stored in the
  database, travel in the settings file (script names and options only, no secrets) and, when importing, an entry whose script is not in this installation's folder is kept switched off with a warning.
- **How it runs.** After a run that ended successfully (same moment as the media servers), in the background: the export never waits for it and never fails because of it. The script is started
  **without a shell and without arguments**, with the destination's base folder as working directory (the first destination that triggered it), in its own process group, as the user FlacFlow runs as
  (`PUID`/`PGID`). **FlacFlow never runs scripts as root**: if the process is root nothing starts and the report says so. Scripts run one after the other, in the order of the list.
  On timeout the whole process group is killed, children included.
- **Environment.** Only `PATH`, `HOME` and `LANG` of FlacFlow plus:

  | Variable | Value |
  |---|---|
  | `FLACFLOW_EVENT` | `export_done` |
  | `FLACFLOW_RUN_ID` | id of the run |
  | `FLACFLOW_PROFILE` | name of the export profile |
  | `FLACFLOW_DESTINATIONS` | destinations that wrote files, comma separated (`flac,mp3,opus,flac_lite`) |
  | `FLACFLOW_AUTOMATIC` | `1` for an automatic mode run, otherwise `0` |
  | `FLACFLOW_RESULT` | path of a JSON file describing what was written; it lives in a temporary folder under `/config/tmp` and is deleted when the script ends |

- **The JSON file** (`schema` 1; paths are relative to the destination's `base_path` unless called `absolute`; only files written in this run):

  ```json
  {
    "schema": 1,
    "event": "export_done",
    "run_id": 7,
    "profile": "Standard",
    "automatic": false,
    "started_at": "2026-12-08T10:00:00",
    "finished_at": "2026-12-08T10:02:31",
    "destinations": [
      {
        "id": "flac",
        "label": "FLAC",
        "base_path": "/export/flac",
        "albums": [
          {
            "album_id": 3,
            "name": "Rina — Blue",
            "folder": "Rina/Blue",
            "folder_absolute": "/export/flac/Rina/Blue",
            "files": [
              { "kind": "track", "path": "Rina/Blue/01. One.flac", "absolute": "/export/flac/Rina/Blue/01. One.flac", "status": "verified" },
              { "kind": "cover", "path": "Rina/Blue/cover.jpg", "absolute": "/export/flac/Rina/Blue/cover.jpg", "status": "verified" }
            ]
          }
        ]
      }
    ]
  }
  ```

  `kind` is `track`, `cover`, `extra`, `manifest`, `playlist` or `checksum`; `status` is `verified` or `written` (verification off).
- **Report.** The run report has a row for each script (under "After the export") with the outcome (succeeded, failed, timed out, not run, script missing), the exit code, the duration and the
  last 4 KB of its output (stdout and stderr together). A failure, a timeout or a refusal is a warning in the report and a notification with the event *Command after export: failed*
  (to be enabled in the notifications); the export stays successful.

Sample script `/config/hooks/beets-import.sh`: it imports every album folder written to the FLAC destination into Beets (without touching the files) and, if you like, copies the
new folders to another machine. It only needs `python` (always in the image: it is the Python of FlacFlow itself) to read the JSON file:

```sh
#!/bin/sh
# runs in the destination's base folder, with no arguments
set -eu
python - "$FLACFLOW_RESULT" <<'PY' | while IFS= read -r folder; do
import json, sys
doc = json.load(open(sys.argv[1]))
for dest in doc["destinations"]:
    if dest["id"] == "flac":
        for album in dest["albums"]:
            print(album["folder_absolute"])
PY
  beet import -q -A "$folder"            # or: rsync -a "$folder" backup:/music/
done
echo "run $FLACFLOW_RUN_ID ($FLACFLOW_PROFILE): done"
```

Notes: the container image includes neither `beet` nor `rsync` nor `ssh`, and a script can only use what exists in the image or is mounted into it (a static binary in the
`hooks` folder works). The usual way is a small script that talks to another service over the network, for example Beets' web plugin or a webhook. Scripts and the folder are yours: FlacFlow only runs what you placed
there, so keep the folder writable only by you. Do not set `PUID=0`: with root FlacFlow refuses to run scripts.

### Settings

Settings has six tabs: *Providers*, *Export*, *General*, *Notifications*, *After export* and *Backup and transfer*. Old links
(`/settings?tab=file`, `tab=template`, ...) still open the right tab.

One save model: every form (providers' name, clues and automatic mode, pipeline rules, export and encoder profiles, sanitization, general, notifications, media servers, command after export, backup schedule) is saved with the
*Unsaved changes · Revert changes · Save* bar at the bottom of the page; changing tab or page with pending changes shows a warning. Only simple toggles save by themselves (*Use Common pipeline (after this one)*, the notification language), with a temporary *Saved*.

- Providers: providers, pipelines and the Common pipeline.
- Export: export profiles, encoder profiles, the filename sanitization table. A destination that is off is a single line; the others show
  base folder, path template and cover options, and keep ReplayGain, verification, playlist, extra files, MD5 fill, manifest, checksums and the ALAC limits under *Advanced*.
  The template variables and functions are explained once at the top.
- General: disc folder regex (with a live test on sample names; it must contain a
  `(?P<disc>…)` group), names of images treated as covers when files have no embedded
  one (default `cover, folder, front, albumart, album`), minimum cover side for the cover warning, automatic analysis, the DSD conversion rate (see "Other source formats"), interval of the new purchases check, how long to keep the export history (days; Export › History keeps *Clear history*) and the archive folder. Saved in the
  database: the `FLACFLOW_DISC_REGEX` variable provides only the initial value. Changes apply
  from the next workspace load.
- After export: Media server (Navidrome, Jellyfin and Plex, see "Media servers") and Command after export (see "Command after export").
- Notifications: ntfy, Gotify and webhook destinations (see "Notifications").
- Backup and transfer: two sections. *Backup*: scheduled and manual configuration backup (see "Configuration backup"). *Import / export*: a single JSON file (`{"format": "flacflow-settings", "version": 1, …}`) with
  providers and rules (Common included), encoder and export profiles, sanitization, notifications, media servers, command-after-export settings (script names and options) and general
  settings (notification and media server secrets only if requested). The import validates everything (rules, parameters, templates, regexes), shows a preview
  of what will be added / replaced / removed and then applies it in a single transaction (or nothing).
  - *Merge*: entries with the same name are replaced, new ones are added, the rest stays; the
    Common pipeline is replaced only if the file contains one (non-empty); the sanitization table
    is merged.
  - *Replace all*: providers and profiles not present in the file are deleted; albums of the
    open workspace assigned to a deleted provider are left without a provider.

## Deploying on Unraid with Portainer

Container volumes:

| Path in the container | Contents | Unraid example |
|---|---|---|
| `/source` | Purchased albums (read; modified only by the cleanup: delete or archive) | `/mnt/user/Music/Acquisti` |
| `/export/flac` | FLAC destination (default root and base folder) | `/mnt/user/Music/FLAC` |
| `/export/mp3` | MP3 destination (default root and base folder) | `/mnt/user/Music/MP3` |
| `/config` | SQLite database, covers, thumbnails | `/mnt/user/appdata/flacflow` |
| `/reference` (optional) | Reference folders, read-only, for *Compare* and *Folder check* | `/mnt/user/Music/Vecchio` (mounted with `:ro`) |

Alternatively, a single volume (e.g. `/mnt/user/Music/Esportati:/export`) with
`FLACFLOW_EXPORT_ROOTS=/export`: the base folders are then chosen in the export profiles.

Optional, for *Archive originals*: a dedicated volume separate from the exports and the source, for
example `/mnt/user/Music/Originali:/archive` with `FLACFLOW_ARCHIVE_ROOTS=/archive` (in `compose.yaml` the
two lines are already there, commented out); the archive folder is then chosen in Settings › General.

Optional, to compare with files produced outside FlacFlow: a read-only volume, for example
`/mnt/user/Music/Vecchio:/reference:ro` with `FLACFLOW_REFERENCE_ROOTS=/reference`. FlacFlow never writes
to these roots: no export, archive or cleanup path accepts them. At startup a root that
coincides or overlaps with `/source`, `/config`, the ZIP staging area, the export roots or the archive
roots is ignored, with a warning in the log.

Environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `PUID` / `PGID` | `99` / `100` | User and group the app runs as (Unraid: `nobody:users`); `/config` is assigned to them |
| `UMASK` | `002` | Permissions of created files (`002` → files 664, folders 775) |
| `MAX_ENCODERS` | `2` | Parallel external processes (MP3 encoders, integrity checks, verifications), shared |
| `TZ` | — | Time zone, e.g. `Europe/Rome` |
| `ROOT_PATH` | empty | Only if the app is served under a subpath by the proxy |
| `FLACFLOW_EXPORT_ROOTS` | `/export/flac,/export/mp3` | Allowed export roots (container paths, comma-separated); see "Export roots and base folders" |
| `FLACFLOW_ARCHIVE_ROOTS` | empty | Allowed archive roots for *Archive originals*; see "Archiving originals" |
| `FLACFLOW_REFERENCE_ROOTS` | empty | Read-only reference roots for *Compare* and *Folder check* (container paths, separated by colons or commas); see the volumes table above. A root ignored because it overlaps another can no longer be read, but FlacFlow does not write to it anyway |
| `FLACFLOW_STAGING` | `/config/staging` | Area where ZIPs opened as a workspace are extracted; see "ZIP archives as source" |
| `FLACFLOW_ZIP_MAX_ENTRIES` / `_MAX_BYTES` / `_MAX_RATIO` / `_FREE_MARGIN` | `20000` / 50 GB / `200` / 512 MiB | Safety limits when opening a ZIP (bytes for `_MAX_BYTES` and `_FREE_MARGIN`) |
| `FLACFLOW_DISC_REGEX` | regex `CD1`/`Disc 2`/… | Initial value of the disc regex (then changed in Settings › General) |
| `FLACFLOW_ALLOWED_HOSTS` | `*` | Comma-separated list of accepted `Host` headers: protection against DNS rebinding. **Always set it**, e.g. `flacflow.home.lan,192.168.1.10` (the name on the Caddy proxy + the LAN IP/name you open the UI with); `*` = no check. `127.0.0.1`, `localhost` and `::1` are always accepted, so the container healthcheck works |

### Image and versions

The official images are published to GHCR by GitHub Actions on every release:

```
ghcr.io/gianlucameloni/flacflow:<versione>     # e.g. 0.4.2, use this in deployments (exact version)
ghcr.io/gianlucameloni/flacflow:0.4            # latest patch of the 0.4 series
ghcr.io/gianlucameloni/flacflow:0              # latest 0.x
ghcr.io/gianlucameloni/flacflow:latest
```

The images are multi-architecture (`linux/amd64` for Unraid, `linux/arm64`). In deployments, pin
the exact version and update it after reading the release notes.
The running version is shown next to the logo and at `/api/version`.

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

The final image weighs about 360 MB: Python 3.12, `lame`, `flac`, static `ffmpeg`, no
compiler and no `uv`.

### Portainer stack

1. In Portainer: *Stacks → Add stack*, paste the contents of `compose.yaml` and set the version to use in `image:`
   (e.g. `ghcr.io/gianlucameloni/flacflow:0.4.2`).
2. Adapt the four volumes to your paths and, if needed, `PUID` / `PGID` (Unraid: `99` / `100`).
3. *Deploy the stack*; the interface is at `http://<unraid-ip>:8080`.

The container has a healthcheck (`/api/health`) already defined in the compose file.

### Reverse proxy (Caddy)

**FlacFlow has no authentication**: anyone who can reach the port can read and delete the mounted
files. Keep it on the LAN only (or behind a VPN) and, if you want a name and internal HTTPS, use a proxy:

```caddyfile
flacflow.example.lan {
    reverse_proxy <ip-unraid>:8080
}
```

Also set `FLACFLOW_ALLOWED_HOSTS` with the proxy name and the LAN IP (see above): without it, a hostile
web page could reach the app through DNS rebinding. Cover uploads over 25 MB
are rejected early based on `Content-Length`.

If Caddy serves the app under a subpath, set `ROOT_PATH`. Event streaming
(progress) uses Server-Sent Events: Caddy's `reverse_proxy` handles them without special options.

### Configuration backup

Settings › Backup and transfer. Every day, and on demand with *Back up now*, FlacFlow saves a copy of the configuration in `/config/backups`.
Each backup is a pair of files with the same date:

- `flacflow-backup-AAAAMMGG-HHMMSS.db`: a consistent copy of the SQLite database, made with SQLite's backup API, so it is correct even while the app is running;
- `flacflow-backup-AAAAMMGG-HHMMSS.json`: the settings in the same format as Import / export.

Files are written under a temporary name and renamed at the end: a listed backup is always complete.

- Schedule: on by default, every day at 03:30 in the container's time zone (the `TZ` variable). Time, activation and number of copies are changed in the tab.
  The backup does not use the job slot and does not slow down exports or analyses; two backups cannot run together (a second manual request gets `409`).
- Retention: the last N copies (default 7, minimum 1). After each backup the extra ones are deleted.
- Secrets: the JSON contains no secrets, except with the *Include secrets in the backup* checkbox (off by default). Notification tokens and media server secrets
  are stored in the database, so the database copy always contains them: protect the `backups` folder as you protect the database.
- Errors: a failed backup is written to the log, shown in the tab (last result) and notified with the event *Backup failed*.
- The tab lists the backups with date and size and lets you download the JSON and the database and delete a copy (with confirmation).

Restoring settings: download the backup's JSON and import it from Settings › Backup and transfer › Import / export.

Restoring the database (manual procedure):

1. Stop the container.
2. Copy the chosen `.db` file from `/config/backups` to `/config/flacflow.db`, replacing the existing one.
3. Delete `/config/flacflow.db-wal` and `/config/flacflow.db-shm`, if present.
4. Start the container. At startup the migrations bring the database to the schema of the version in use.

### Data backup

- Copy `/config` (in the example `/mnt/user/appdata/flacflow`): it contains the database (settings,
  providers, history, the current workspace with its edits), covers and thumbnails.
- In addition, Settings › Backup and transfer › *Download settings (JSON)* produces a portable JSON file
  with the configuration only (providers, rules, profiles, sanitization, general settings): useful for
  versioning it or restoring it on a new installation. The current workspace is not included.

## Development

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

Environment variables (defaults point to `./dev/...`): `FLACFLOW_SOURCE`, `FLACFLOW_EXPORT_FLAC`,
`FLACFLOW_EXPORT_MP3`, `FLACFLOW_EXPORT_ROOTS`, `FLACFLOW_ARCHIVE_ROOTS`, `FLACFLOW_REFERENCE_ROOTS`, `FLACFLOW_STAGING`, `FLACFLOW_CONFIG`, `MAX_ENCODERS`, `ROOT_PATH`, `FLACFLOW_DISC_REGEX`,
`FLACFLOW_ALLOWED_HOSTS` (in `compose.dev.yaml`: `localhost,127.0.0.1`),
`FLACFLOW_STATIC` (the built frontend; detected automatically in `frontend/dist`).
Interactive API documentation: `/docs`.

### Container (podman)

```sh
podman build -f Containerfile -t flacflow:dev .
podman compose -f compose.dev.yaml up -d --build   # UI + API on http://localhost:8080
podman compose -f compose.dev.yaml down
```

`compose.dev.yaml` mounts `./dev/source`, `./dev/export/*` and `./dev/config` and runs as root (`PUID=0`).
Note that the *Delete sources and remove* cleanup really does modify `dev/source`.
The container starts as root only to apply `PUID`/`PGID`/`UMASK` and drops
privileges right afterwards (`setpriv`): `/config` is reassigned to `PUID:PGID` (recursively, only if the ownership
of the database or the folder differs); root's supplementary groups are discarded and, if
`PUID` matches a known user in the image, that user's groups are initialized, otherwise only
the `PGID` group remains. Base images are pinned by digest (`@sha256`, see `Containerfile`).
On shutdown uvicorn waits at most 5 s (`--timeout-graceful-shutdown 5`).

### Tag grid notes

- Multi-value tags are displayed and typed as `a; b` (separator `; `). A value that contains
  `; ` (or leading/trailing spaces) cannot pass through this text form: the cell then opens a
  list editor (one field per value); the same editor is in the context menu and in the side panel.
  Empty values are never saved: an empty commit removes the tag.
- Albums emptied by a merge / move are hidden, not deleted (undo brings them
  back).
- Paste: each pasted cell is a single value (it is not split on `; `). One value across several selected rows fills them all; N values run from top to bottom
  over the selected rows (or from the active row if one is selected).
