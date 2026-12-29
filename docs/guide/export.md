# Export

The Export page, export profiles, verification, ReplayGain, checksums, extra files and the export history.

## Export page

The Export page is reached from the *Export* step (or *Go to export*) and shows the in-page steps under its title; its own sections are not numbered, so they do not clash with those steps. Without a workspace the page redirects to the Workspace. When you come back after editing tags and the report of the last run would be showing, the page opens on a new export instead, with a *Show the last report* link.

- *Profile and albums*: one status pill per album and a summary (blocked / to decide).
- *Preview and start*. The server keeps calculating the preview if you close the tab or lock your phone. Reopen Export in the same browser with the same selection to reconnect. On another device, open [Recent checks](tools.md#recent-checks) and choose the preview. Review the selection and confirm any exceptions for corrupt tracks again. The server keeps up to 20 Export and Cleanup previews across restarts. The default period is 24 hours from completion. Changing albums, destinations or profiles requests a new plan. Use *Recalculate* to refresh it manually. If it fails, the error stays visible and *Retry* recalculates the preview. The previous preview is labelled as such while *Start export* waits for a successful, unblocked preview. The plan is sorted by consequence.
   - the blocked albums, counted as "1 blocked album" (one sentence per problem, the technical detail in a disclosure). Track errors show the source path and any available disc and track numbers. Expand the track count to see all affected files. *Open track* selects that row in the album editor. If a replacement removes a whole value, the preview shows the value that caused the error. Every blocked album has *Exclude album*, plus *Open album* and *Apply rules…* for missing tags and *Force…* for a corrupt file. *Export without blocked albums* leaves them out of the selection;
   - everything that needs a decision: split albums with *Set ALBUMARTIST on the whole album*, files already at the destination with *Skip existing files* preselected, other decisions;
   - a collapsed *Notes* list.

   The header shows how many audio files are planned, how many the selected policy will write or skip, and any errors or decisions. Conflicts for accessory files appear in the conflicts section. The run switches to live progress (*Stop export…* asks for confirmation and leaves the files already written on disk). Each album counts audio and accessory files, including one `cover.jpg` per destination when enabled. Its bar turns green as soon as all its files finish without errors or cancellations. Skipped files count toward completion. The report shows *No files written* when every file was skipped. It also lists outcomes for MD5, ReplayGain, media servers and scripts. The title becomes *Completed with N warnings* when any of them fail.
- Under the run report, *Continue to cleanup* (the primary button) goes to the Cleanup page, step 3, which has its own page (`#/cleanup`; the old `#/export?step=cleanup` redirects there); *New export* sits above the run. When the run has been cleaned up, its report is shown here. See [Cleanup](cleanup.md).

Under each destination, the preview separates new audio files from files to skip or replace. Changing the existing-file policy applies to all destinations. A shared cover has a single writer. Accessory files depend on the result of the export. For example, a missing `flacflow.json` stays absent if you skip a track it would describe. Expand *Destination space* for the estimated write size and any files whose size is unknown. A blocked plan shows the issues to resolve before estimating writes.

When translated names change the export path, the preview groups possible duplicates by album and destination. Expand the warning to compare each old path with the proposed one. Export leaves the earlier copies in place.

When you open an album from the preview or an album status, use *Back to export* or your browser’s Back button to resume the same selection, profile, destinations and scroll position in the current workspace. FlacFlow calculates a fresh preview so edits made on the album are reflected before you start the export.

The recorded runs are in Tools › *Export history* (see [Export history](#export-history)).

### Keeping editions in separate folders

In the export profile, choose *Edition and source resolution* under *Album folder* for each destination that needs separate folders. The default is *Template only*. For example, two purchases can land in `Spectrum [16bit-44.1kHz]` and `Spectrum [24bit-96kHz]` even when you export them months apart. You can also include the provider. The label describes the source, including for MP3 exports. Mixed resolutions use `[Mixed]`. Existing folders stay where they are.

You can include the mastering, catalog number and release country independently for each destination. For example, `Music [2024 Remaster] [CAT-1] [US] [16bit-44.1kHz]` uses the source tags. Missing fields are omitted. If only some tracks have a value or the tracks disagree, review them or supply a manual suffix. *Omit the Standard Edition suffix* affects only the automatic label. It leaves the album title, template and tags intact.

A manual suffix replaces the profile label. When you choose *Keep both*, pick a folder without any existing audio.

Open *Folder name* next to a selected album to add a suffix for this export. Choose *Provider* to use the assigned provider, for example `[Qobuz]`, or *Source resolution* for one such as `[24 bit 96000 Hz]`. You can edit either preset or enter your own text, such as `[2011 remaster]`. Suffixes can use [export template variables](templates.md) and must produce the same label for every track on a destination. For a release with mixed resolutions, use a custom suffix.

After applying the suffix, check *Album folders with suffixes* in the preview for the full paths and review any remaining collisions. The suffix applies to the album folder, including its disc subfolders and accessory files. If the profile has no album folder, FlacFlow adds one above the original layout. This changes where the selected album is exported. Its tags and the profile template stay as they were. Your choices are remembered in the current tab while the workspace is open. To clear a suffix, choose *Profile default*.

### Review files by album

*File details* opens with every album expanded. Each card shows the cover, the destination folder and one
row per track, with the planned action for each format side by side. A dash means that the format
gets no copy, for example when a lossy source is left out of the FLAC destination. If folder or
file names differ between formats, the card shows both. Accessory files are listed under *Other files*,
and albums with errors come first.

Use the format selector to see all destinations or just one. When files have different planned actions, select a counter to filter by action.
Search by file or album name. You can collapse matching albums without changing which albums
are open when you clear the search. These controls only change what you see. The export
still includes the whole plan. Choose *Folders* for the folder tree of each destination.
FlacFlow shows 300 rows at a time. *Show more files* adds the next ones.

### Check source and destination tags

In the normalization review, *Workspace* shows your working tags. Hover over,
focus or tap the information icon beside a field to see how each compatible
destination handles it. For example, MP3 can use the names in `ARTISTS` to
write separate `ARTIST` values. Choose the destination to inspect its output.
New ReplayGain values depend on measurements made during export.

Under *File details*, click a track to see all the tags planned for its first visible format.
To open a particular format, click its status, such as *New* or *Skip*. You can change format or move to the next track
without closing the panel. With a filter active, the arrows follow matching files, switching
formats when needed. Open *Destination and source file* to see both paths. This section opens
automatically for existing files and file errors. FlacFlow shows the tag names it uses in the workspace, even for ID3 and MP4 files.

The panel marks tags that were added or changed since FlacFlow scanned the source file, and shows the
previous value. Choose *Differences only* to hide the rest. Source tags that the export leaves out are
counted separately and listed at the end. *Archive originals* moves or copies the original files with their tags intact.

For example, your FLAC profile might combine a Japanese title with its English name
while the MP3 profile keeps just the Japanese title. If the profile calls for a new
ReplayGain or R128 measurement, the values will be available after export. When a file
will be skipped, the panel says that the existing copy keeps its own tags.

The *Scrobbling check* in the destination details flags missing artist or title values and names combined by the profile. It reads the planned tags locally. A service such as Last.fm may use a different spelling even when both fields are present.

### Audit FLAC and MP3 exports

Choose **Audit FLAC and MP3 exports** in the export preview.
You can close the dialog and follow the audit in [Recent checks](tools.md#recent-checks).
The audit reads
the audio files expected for the selected albums, destinations and profile.
It reports missing files, outdated audio or paths, and differences in tags
or embedded artwork. Expand a result to see the expected and actual tag
values. Each destination uses its own settings, including international names,
ID3 versions and cover resizing.

An earlier filename appears when export history still records a matching copy
at that path in the current destination base. For an encoded MP3, the audit
checks decoding and duration. It confirms the audio when the file matches the
recorded checksum of a verified export for the same plan. Generated ReplayGain
values are left unchecked. The audit reads audio tracks and their embedded
artwork. The export preview lists sidecars and accessory files.

For a missing or reliably identified outdated output, use **Preview missing
files for this album and format** or **Preview re-export for this album and
format**. This narrows the ordinary export preview to one album and
destination, with *Skip existing files* selected. To replace a file, choose
*Overwrite* and confirm the export. Running the audit alone changes no files.

### Listen before exporting

In the workspace, click the play button on an album cover to hear the source tracks.
In the export preview, click play beside a format to hear the track as that destination
will get it. Click again while it loads to cancel. The player shows the destination and proposed filename.

FlacFlow uses the selected encoder and keeps the preview in memory. When the
audio stays the same, it streams the source. For AAC and ALAC, it decodes
the encoded audio and sends it to the browser as FLAC. The preview skips
artwork, tag writing and player-specific ReplayGain adjustments. Encoder
padding can differ at the ends. Previews stop at 96 MiB or 150 seconds
of encoding time. They leave the output folders and history untouched.
Player EQ affects what you hear during playback and stays out of the export.

For a row that uses an encoder, choose *Compare original and encoded audio* next to the play button.
Set the start and length and prepare the passage. A is the source and B is the audio decoded from the
planned export encoder. Both loop on the same clock, with their RMS levels matched. The comparison
uses the playback volume and leaves EQ and ReplayGain out of both references.
Choose *Start ABX* to identify a hidden reference over ten trials and see your score.
FlacFlow runs the encoder from the start to preserve its processing through the selected passage,
keeps only the comparison window in memory, and writes no output files.

## Export selected albums

In the workspace’s *By album* view, tick the albums you want and choose *Export selected*.
The export page lists only those albums. Check the selection and any warnings before you
start. To choose from the whole workspace again, return to the workspace and open the
regular *Export* step.

## Export profiles and encoder profiles

- The export profile stores, for each destination (FLAC, MP3 and, optionally, Opus or AAC and reduced FLAC): whether it is active by default, the
  base folder (see [Export roots and base folders](#export-roots-and-base-folders)), the template, the cover (*Same as source* or a maximum size in pixels), the JPEG quality and whether to write `cover.jpg`
  in the album folder, whether to verify each file after writing (*Verify each file after writing*, on by default),
  and whether to write one playlist per album (see [Phone destination and playlists](destinations.md#phone-destination-and-playlists));
  for FLAC also the extra files, the manifest (see [Extra files and provenance manifest](#extra-files-and-provenance-manifest)), *Fill in a missing MD5 (lossless re-encode)* (see [Missing STREAMINFO MD5](#missing-streaminfo-md5)) and *Checksum files* (see [Checksum files](#checksum-files));
  for MP3 also the encoder profile. Default: *Standard*
  (FLAC and MP3 with the original cover).
- The MP3 encoder profile sets `lame` to VBR (`-V`, min/max bitrate), CBR or ABR, CRC, ID3v2.3 / 2.4,
  optional ID3v1. Defaults: *V0 (default)* = `-V 0 -b 64 -B 320` and *CBR 320*.

How the files are written: FLAC = copy with the Vorbis comments and images rewritten (the audio
frames stay identical, STREAMINFO MD5 unchanged, except for sources without an MD5: see [Missing STREAMINFO MD5](#missing-streaminfo-md5)); MP3 = `ffmpeg | lame` (96/192 kHz → 48 kHz,
88.2/176.4 kHz → 44.1 kHz, 24 → 16 bit with dither), ID3 tags with mutagen. Each file is written to a
temporary file (`.fftmp-<uuid>.<ext>`, a short fixed name, so final names close to 255 bytes also work;
old leftover `.<name>.flacflow-tmp-*` files are still cleaned up at startup) and renamed atomically: an interrupted export leaves no half-written files.
Any ID3v2/ID3v1 tags present in the source FLACs are not copied into the exported FLACs.
`cover.jpg` is always a real JPEG (a PNG found in the folder is converted).

### Starter profiles

In *Settings › Export › Export profiles*, use *Create from a starter profile* to create a profile with one destination enabled. *Home server (FLAC)* keeps the original cover size. *Portable AAC* uses AAC at 256 kbps in `.m4a` files with covers up to 600 px. *MP3 for car* uses the MP3 encoder profile you choose and limits covers to 500 px. Check which formats and tag versions your player supports.

The preview shows the settings and an example filename for the selected base folder. Give the profile its own name and choose *Create export profile*. You can edit it afterwards and select it on the Export page when you’re ready to review your tracks.

### MP3 tags (ID3)

Each tag goes into its standard frame when ID3 has one, with the names MusicBrainz Picard uses:

| Tags | ID3 frame |
|---|---|
| `TITLE`, `ARTIST`, `ALBUM`, `ALBUMARTIST`, `GENRE`, `COMPOSER` | `TIT2`, `TPE1`, `TALB`, `TPE2`, `TCON`, `TCOM` |
| `TRACKNUMBER` + `TRACKTOTAL`, `DISCNUMBER` + `DISCTOTAL` | `TRCK`, `TPOS` (`1/13`) |
| `DATE` | ID3v2.4: `TDRC` with the full date. ID3v2.3: `TYER` (year) and `TDAT` (day and month), because v2.3 has no `TDRC` |
| `ORIGINALDATE` (or `ORIGINALYEAR`) | v2.4: `TDOR`; v2.3: `TORY` (year) |
| `ARTISTSORT`, `ALBUMARTISTSORT`, `ALBUMSORT`, `TITLESORT`, `COMPOSERSORT` | `TSOP`, `TSO2`, `TSOA`, `TSOT`, `TSOC` (also in v2.3, as iTunes and Picard do) |
| `COMPILATION` | `TCMP` |
| `BPM`, `SUBTITLE`, `GROUPING`, `CONDUCTOR`, `REMIXER`, `LYRICIST`, `MEDIA`, `LANGUAGE`, `ENCODEDBY` | `TBPM`, `TIT3`, `TIT1`, `TPE3`, `TPE4`, `TEXT`, `TMED`, `TLAN`, `TENC` |
| `ISRC`, `COPYRIGHT`, `LABEL`, `COMMENT`, `LYRICS` | `TSRC`, `TCOP`, `TPUB`, `COMM`, `USLT` |
| `MUSICBRAINZ_TRACKID` | `UFID` (owner `http://musicbrainz.org`) |
| `MUSICBRAINZ_ALBUMID`, `…_ARTISTID`, `…_ALBUMARTISTID`, `…_RELEASEGROUPID`, `…_RELEASETRACKID`, `…_WORKID`, `RELEASETYPE`, `RELEASESTATUS`, `RELEASECOUNTRY` | `TXXX` with Picard's description (`MusicBrainz Album Id`, …) |
| anything else | `TXXX` with the tag name as description |

Nothing is written twice: a tag with its own frame never gets a `TXXX` copy as well. Which tags reach the
export depends on the rules; with the seeded common rules, the `tag_whitelist` follows the [tag schema](rules.md) and preserves managed fields such as `EDITION`.

### USB and portable audio players

In *Settings › Export › Export profiles*, enable *USB / DAP compatibility* on each destination that needs it. Existing profiles keep their original settings until you opt in. Choose the codec, sample rate, tag format and artwork limits from the player's documentation. The checks describe the files FlacFlow will write. They cannot predict how a particular player will display them.

- **Embedded images** become baseline RGB JPEGs. Defaults are 800 px on the longest side and 250 KiB (256,000 bytes) per image. FlacFlow respects orientation, flattens transparency on white and never enlarges artwork. It reduces JPEG quality first, then dimensions if needed. FLAC retains all images, each with its own limit. MP3, Opus, AAC and ALAC use the front cover or the first available image.
- **Folder artwork** remains optional. With USB mode on, *Also write cover.jpg* preserves the full-size JPEG or converts other formats to JPEG at full resolution. Use *Separate cover.jpg settings* to choose a different maximum size or conversion quality, even with USB mode off. For instance, keep a 2000 px folder image while limiting embedded artwork to 500 px and 100 KiB. If destinations share a folder, use matching folder artwork settings.
- **Paths** include all folders, separators and the filename with extension relative to the destination base. The defaults warn beyond 240 UTF-8 bytes or eight folder levels. The check also flags reserved device names such as `CON` and names ending in spaces or dots. Warnings leave filenames unchanged. Shorten the template or adjust the limits before export if needed.

Click a track’s format in the export preview to see the projected tags, image sizes in pixels and bytes, and whether verification is enabled. The `cover.jpg` row shows its own measurements. These values come from the encoded images. Warnings call out missing, tiny or multiple embedded pictures. An unreadable image blocks that output. Keep verification enabled to check the files after writing. Choosing *Skip* preserves existing files, which may have different artwork.

### Standard artwork settings

With *Same as source*, JPEG quality has no effect on embedded artwork. If you enable *Also write `cover.jpg`*, the quality field appears under that option. FlacFlow uses it to convert other image formats to JPEG and copies existing JPEGs without recompressing them.

With *Maximum size*, the quality field sits beside the size limit. Both settings also apply to `cover.jpg` unless you enable *Separate cover.jpg settings*. Switching between cover modes keeps your saved quality.

## Export preview warnings and errors

- Blocking errors: two tracks going to the same file (compared case-insensitively,
  as on SMB), required tags or path segments that are empty, a source file that changed or disappeared after
  loading, export roots that are not writable or that overlap the source.
- Invalid tag names (non-ASCII characters or `=`) are blocking errors for that track; the
  `tag_set` / `tag_from_path` rules skip them with an error warning.
- Two workspace albums cannot use the same album folder, even when their track names differ or a
  template puts their discs in subfolders. The preview shows the folder and the source paths.
  Edit the album tags or the export profile to give each edition its own folder. Flat layouts and
  shared folders without an album variable in the directory path still support multiple albums
  with distinct filenames.
- Everything in the preview has one of three tiers, by consequence: blocks (red: corrupt files, missing `TRACKNUMBER`), needs a decision (amber, always open, with a one-click fix when there is one: split album, inconsistent values, required tag missing,
  files already at the destination, cover only in the folder) and notes (neutral, collapsed, never counted: DR, true peak,
  clipping, upsampling or lossy suspicion, small or non-square cover, missing MD5, likely duplicate, no provider). The mapping lives in
  `backend/flacflow/core/tiers.py`; the API carries a `tier` field.
- Files that already exist at the destination (the only source of conflicts: the history does not count; compared case-insensitively, also on
  folders: the preview shows the real path on disk and new files go into the folders that already exist,
  without creating twins that differ in case): you choose *Skip existing files* or *Overwrite* (with confirmation).
- If an album folder contains audio files outside the current plan, the preview shows an example
  so you can check which edition is already there. Automatic mode stops at this decision and
  leaves it for a manual export.
- Album written to several folders (a decision, highlighted): this happens, for example, when a
  track has an `ARTIST` with several values and `ALBUMARTIST` is missing, and `{albumartist|artist}` produces a
  different folder. The warning lists the folders and the tracks responsible. The fix is to set
  `ALBUMARTIST` on the album; when the first template segment uses only `albumartist`/`artist` there is the
  *Set ALBUMARTIST on the whole album* button (uses the most frequent value; undoable with `⌘Z`).

## Export roots and base folders

- Allowed roots (`FLACFLOW_EXPORT_ROOTS`, comma-separated container paths): the
  only folders FlacFlow may write to. If the variable is not set and a volume is mounted on `/export`, that
  is the single root; otherwise the two legacy variables
  `FLACFLOW_EXPORT_FLAC` / `FLACFLOW_EXPORT_MP3` apply (defaults `/export/flac`, `/export/mp3`).
  The roots are created (if missing) and checked at startup; the list with any problems is
  in `/api/config` and in Settings › System › Information.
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
  in the same folder it is written only once (the second row is *shared*). When USB or separate folder settings are in use, conflicting folder artwork settings block the export.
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

## Post-export verification

When verification is enabled, *Overwrite* checks each replacement audio file in a temporary
location before publishing it. A failed check leaves the previous file in place. *Skip* preserves
files that appear while an encoder is running. An empty plan with no compatible audio tracks
cannot start. If the planned files already exist, review the conflicts and choose the policy
to apply.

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
- Reduced FLAC: see [Reduced FLAC](destinations.md#reduced-flac).
- `cover.jpg`: read back and compared byte for byte.
- For a *forced* track, the `flac -t` on the output is replaced by a comparison of the decoded audio
  (skipping over errors) with the source.

In the report: counts of *verified* / *verification failed*, a list of the failures with the reason, a list
of the forced tracks; during the export the file in progress shows the phase *verification*. With *Verify each file after writing*
off, the items stay *written*.

## Lossy sources: no re-encoding

A lossy album (MP3, AAC, Opus; see [Lossy sources](workspace.md#lossy-sources-mp3-aac-opus)) is never re-encoded. It is exported
**only to the destination of the same format**:

| Source | Destination it goes to | Skipped |
|---|---|---|
| MP3 | MP3 | FLAC, Reduced FLAC, Phone |
| AAC (`.m4a`) | Phone, only when its codec is AAC | FLAC, Reduced FLAC, MP3, Phone with Opus or ALAC |
| Opus (`.opus`, `.ogg`) | Phone, only when its codec is Opus | FLAC, Reduced FLAC, MP3, Phone with AAC or ALAC |
| Vorbis (`.ogg`) | none | everything |

Every other destination is skipped **for that album** with the plan note *Lossy source: no re-encoding* (a note, not an error;
the preview lists the written and the skipped destinations of each lossy album). A mixed album (lossless and lossy tracks) counts as
lossy, the stricter rule: it is skipped on a destination if any of its lossy tracks cannot go there; where it goes, its lossless tracks are
encoded as usual and its lossy ones copied.

What is written:

- The file is **copied byte for byte** and only its tags and cover are rewritten with the writer of the destination: ID3 for MP3
  (with the version, 2.3 or 2.4, and the ID3v1 option of the encoder profile), MP4 atoms for AAC, Vorbis comments for Opus. The path comes
  from that destination's template. The cover options of the destination (size, quality) apply to the embedded picture; *cover.jpg*, playlists and
  `.lrc` files work as usual.
- **ReplayGain**: nothing is measured. The gain tags the source already has (`REPLAYGAIN_*`, `R128_*`) are kept, unless the ReplayGain option of the
  destination is *Off*, in which case they are not written.
- The extra files and the manifest belong to the FLAC destination, which a lossy album never reaches.

**Verification** (when *Verify each file after writing* is on): the audio payload of the output must be identical to the source's. MP3: the
MPEG frames, with ID3v2, ID3v1 and APE tags stripped, are hashed and compared. AAC: the `mdat` payload of the MP4. Opus and Vorbis: the PCM that
`ffmpeg` decodes from the audio is hashed (the Ogg audio packets cannot be compared without rebuilding the pages, and a decoded hash changes if a
single packet does). Then the tags and the cover read back are compared with the expected ones, as for any destination. A mismatch is *verification failed*.

## Missing STREAMINFO MD5

FLAC files downloaded from some stores (Qobuz is the usual case) have an all-zero MD5 in STREAMINFO, so the audio cannot be
compared with anything. The integrity check reports them as *Not verifiable*; this is a fact about the source and does not change.

The FLAC destination option *Fill in a missing MD5 (lossless re-encode)* (`fill_md5`, on by default, also for existing profiles; the
Reduced FLAC destination has the same option for the files it passes through) deals with it at export time:

1. For a track whose source MD5 is all zero, `flac -8 --verify` re-encodes the audio losslessly (same bit depth, sample rate and
   channels) into the usual temporary file; the new file gets a real MD5.
2. Before the file is published, the decoded PCM of the source (signed little-endian samples, interleaved, `ceil(bits/8)` bytes per
   sample: the way FLAC defines its MD5) is hashed and compared with the MD5 of the new file, and the new file's decoded PCM is hashed
   again. They must be bit-identical. On a mismatch the item fails with an error message and nothing is published.
3. Tags and pictures are then written as for any other file, and the rename is atomic.
4. Post-export verification checks the MD5 normally: `flac -t` on the output plus equality with the computed MD5.

Sources that already have an MD5 are never re-encoded: the frames are copied as before. A forced (corrupt) track is never re-encoded.
With the option off, the file is copied as it is and keeps its zero MD5.

In the export preview the missing MD5 is an information note, not a warning: *N tracks without STREAMINFO MD5: it will be computed in
the FLAC export (lossless re-encode)*, or *…: cannot be verified* when the option is off. The run report says how many tracks got their
MD5. The duplicate search of the destination check needs the source MD5: for an album without it the export preview shows a note *Duplicate search not possible: MD5 missing* (or *partial* when only some tracks lack it); there is no badge on the album list.

## ReplayGain

An option per destination in the export profile (*Settings › Export › Export profiles*): *Off* (default),
*Track*, *Track + album*. Only tags are written; the audio is never modified (no
`--scale`, no mp3gain).

- Calculation: ReplayGain 2.0 (EBU R128, reference −18 LUFS) with `ffmpeg ebur128` on the FLAC source.
  Track gain = −18 − integrated loudness, rounded to 2 decimals (`-3.21 dB`); peak = linear true
  peak with 6 decimals (`0.987654`). The album gain comes from the integrated loudness of all the
  tracks put in sequence (`concat`), not from the average of the gains; the album peak is the maximum
  of the track peaks. If the tracks of an album have different sample rates or channels, before the concat
  they are converted to the album's most frequent format (the highest one in a tie).
- What counts as the album: the album as grouped in the workspace (overlay), with all its
  tracks, including those not selected for export. So the album gain does not change if only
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

## Checksum files

The FLAC and Reduced FLAC destinations have the option *Checksum files*: *None* (default), *.ffp*, *.md5* or *both*. For each album folder written by the
run, after its audio files have been verified, FlacFlow writes next to them:

- `<album folder name>.ffp`: one line per FLAC, `filename.flac:<STREAMINFO MD5, 32 hex digits>`, the format archivists use. For a file with no MD5 in the header
  (a forced track) the MD5 of its decoded audio is written instead.
- `<album folder name>.md5`: one line per audio file, `<MD5 of the whole file>` + two spaces + the relative name (the `md5sum` format: `md5sum -c Album.md5` works).

File names are relative to the folder of the checksum file, with forward slashes, discs included (`Disc 1/01. Title.flac`); a multi-disc album has one file in the album
folder. Only the audio files are listed. The files are written atomically, are not written if a track of the folder failed, follow the usual conflict choice (skip or overwrite),
appear in the export preview and in the history (as *checksum*), and are not listed in `flacflow.json`, like playlists. If two destinations share a folder, the second
file is called `<name> (<destination>).ffp`. *Folder check* verifies them and *Apply structure* moves them with the album and rewrites the names inside.

## Lyrics (.lrc files)

If a track has the `SYNCEDLYRICS` tag (see [Lyrics](workspace.md#lyrics)), the export writes its text as `<track file name>.lrc` in the same folder as the track, for each destination
that has *Write .lrc files (synced lyrics)* on. The option is on by default and does nothing for tracks without synced lyrics; Navidrome and Jellyfin show these files while the track plays.
The content is UTF-8 with `\n` line endings and a final newline. Like the playlists, the file is written only after its track has been written and verified (or was already there),
atomically, follows the usual conflict choice (skip or overwrite), appears in the export preview and in the history (as *lyrics*), and is re-read and compared when verification is on.
`SYNCEDLYRICS` is never written as a tag in the audio files of any destination; `LYRICS` still goes to the `LYRICS` Vorbis comment, the ID3 `USLT` frame or the MP4 `©lyr` atom.
*Apply structure* moves a `.lrc` that has the same name as a track along with it, renaming it with the track.

## Multiple artists

In *Settings › Export › Export profiles*, open *Advanced* for each destination.
Under *Multiple artists*, choose how players should see a collaboration.

- **Full credit and separate names where supported** keeps a readable credit in
  `ARTIST` and `ALBUMARTIST`. A player might show “Kazuma Jinnouchi, RADWIMPS”
  while indexing the two names separately from `ARTISTS`. Album credits use
  `ALBUMARTISTS`. A guest on one song stays on that song.
- **Full credit only** omits the two list tags.
- **Separate artists in the main tags** writes one value per name in `ARTIST`
  and `ALBUMARTIST` and omits `ARTISTS` and `ALBUMARTISTS`. FlacFlow uses the
  existing list in order, or the individual values and splits you confirmed
  in the workspace. It keeps an unsplit credit intact. For example, a confirmed
  split of “Jay-Z feat. Alicia Keys” gives two values, “Jay-Z” and “Alicia Keys”.
  The tag loses “feat.” and some players show only the first name.
  FLAC, FLAC Lite and Opus repeat the main fields. MP3 requires ID3v2.4
  and stores the names in `TPE1` and `TPE2`. AAC and ALAC use multiple values
  in the M4A fields `©ART` and `aART`.
- **Keep workspace grouping** preserves the current arrangement of artist tags.
  Your international name settings and the file format still apply.

With **Full credit and separate names where supported**, FLAC, FLAC Lite and Opus repeat the list field for each name. MP3 with ID3v2.4
stores multiple values in a user-defined text frame. M4A uses custom fields.
Some players ignore these lists.

For MP3 with ID3v2.3 the default is the full credit alone. If your player can
split text, set its separator in the MP3 destination. Entering a semicolon
followed by a space writes a single list value like `AC/DC; RADWIMPS`.
A slash would split the name of the band. ID3v2.3 also joins other multi-value text frames with `/`. Use ID3v2.4 to preserve separate values where supported.

To keep the international lists in separate tags, choose **Full credit and separate names where supported**
or **Keep workspace grouping** with existing lists. Under *International titles in exported files*, choose
*Both*, or *Alternative* if the primary names are original or combined. `ARTISTS_INTL` and `ALBUMARTISTS_INTL` follow the same order and
MP3 separator settings as their main lists. The preview shows which tags each destination will write.

Before exporting, click a destination filename to see the tags for that file.
Click the source filename to compare them with the original tags.

## International titles

In *Settings › Export › Export profiles*, open a destination’s advanced options. Under
*International titles in exported files*, choose the primary names, then the separate tags to keep.
The example shows the tags and path for that combination using your template.

For example, the workspace has `TITLE=風` and `TITLE_INTL=Wind`. With the default combined format:

| Primary names | Preserve in separate tags | TITLE | TITLE_ORIGINAL | TITLE_INTL |
| --- | --- | --- | --- | --- |
| Original | None | 風 | — | — |
| Original | Alternative | 風 | — | Wind |
| Original | Both | 風 | 風 | Wind |
| International | None | Wind | — | — |
| International | Alternative | Wind | 風 | — |
| International | Both | Wind | 風 | Wind |
| Combined | None (default) | 風 (Wind) | — | — |
| Combined | Alternative | 風 (Wind) | — | Wind |
| Combined | Both | 風 (Wind) | 風 | Wind |

The same choices apply to `ARTIST`, `ALBUMARTIST` and `ALBUM`. If a translation is missing,
the original fills its place. FlacFlow only generates an original backup when a name changes
between the two variants. A different value already present in the backup field blocks that
output until you review the conflict.

For a player that reads only standard tags, try *International* with *Alternative*. A credit
such as `陣内一真, RADWIMPS` becomes `Kazuma Jinnouchi, RADWIMPS` in `ARTIST`. You can still
read the Japanese credit in `ARTIST_ORIGINAL`. Click a destination filename to check the actual
tags before exporting.

The [path template](templates.md) uses the primary names for `{title}`, `{album}`, `{artist}`
and `{albumartist}`. Use `{title_orig}` to keep original filenames even when `TITLE` is in English.
Change the combined format in *Settings › Export › File names*. Existing profiles keep their previous
output. If an earlier export still exists under a different name, the preview can warn you using
the saved export history. Check both paths before writing another copy.

## Liner notes for an album

With FLAC selected, choose **Notes** beside the album. Paste plain text, add an optional source and save. This keeps the notes in the current workspace until you remove them or close the workspace. Clear the text and save to leave notes out of future exports. Existing exported files stay in place.

For a public Bandcamp album or track, open **Bandcamp** in the notes dialog. FlacFlow suggests an unambiguous link found in the original tags. **Preview notes** requests only the public page from the artist’s Bandcamp subdomain. It sends no audio or tags. Private links, custom domains, redirects and tracking parameters are unsupported. Compare the title and credits with your purchase before replacing your draft. If the page has no readable credits or description, paste the text manually.

Check the extra files in the preview. Each FLAC album folder receives a verified UTF-8 `liner-notes.txt`. A source extra with the same destination causes a plan conflict. When the provenance manifest is enabled, the entry includes the user-supplied source, save time and SHA-256. Avoid putting private links in the source field.

## Extra files and provenance manifest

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
  (the first one matching the names in Settings › Workspace › Reading the source) is not also copied as an extra, to avoid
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
  "rules_applied": [{"type": "pipeline", "label": "Rules OTOTOY"}]
}
```

For an archive, `source` is `{"kind": "zip", "path": "<inner path>", "zip": "<ZIP path>"}`.
The `path` of the files is relative to the album folder, sorted; `audio_md5` is the STREAMINFO MD5 of tracks only.
`rules_applied` lists the rule runs and the bulk edits applied (and not undone) to the album's tracks, and is
omitted if there are none. The manifest is written last, after all the album's files have been written and
verified in that export, with a temporary file and atomic rename, then read back and recorded in the history as `manifest`.
If even a single file of the album failed or was skipped (already present) the manifest is not written and the export
shows it as skipped with the reason. A manifest that already exists follows the skip / overwrite choice.

## Export history

FlacFlow records every file it wrote and verified (destination, absolute path, size, mtime, sha256 computed on the final bytes,
source track, album folder, workspace, profile) and the original files moved or copied to the archive. Only *verified* files are recorded
(or *written*, if verification is off in the profile); skipped files and files that failed verification do not enter the history.

The export preview and audit can use history to find earlier copies. Export
conflict decisions stay under your control.

- Tools › *Export history* (`#/tools/history`, with a link from Settings; the old `#/export?view=history` redirects there): list of runs (date, workspace folder, profile,
  files written / removed per destination), expandable down to single files. *Forget this run* and *Clear history*
  delete only the database entries (with confirmation): exported files are never touched.
- In Settings › Export › Export history, choose *Forever* or set a number of days (90 by default).
  Confirm before saving a shorter duration. FlacFlow immediately removes older records and leaves exported files in place.
  It also checks for expired entries at startup and daily. In the settings file, `general.history_retention_days` stores
  the number of days or `0` for *Forever*.
- If a new export overwrites a file with the same path, the old entry stays but is marked *overwritten*.

## See also

[Destinations](destinations.md), [Export templates](templates.md), [Quality checks](quality.md), [Cleanup](cleanup.md).

### Comparing existing audio files

In the preview, choose *Compare existing audio files* to inspect each conflicting track. Results arrive file by file. A match confirms audio, export tags and embedded artwork. A difference includes the first discrepancy found. Lossy transcodes, reduced-resolution conversions and tags that depend on a new ReplayGain measurement can remain unverified. You can leave the page and reopen the report from [Recent checks](tools.md#recent-checks). Stop the comparison at any time. The comparison only reads files and leaves skip/overwrite under your control.

Nell’anteprima scegli *Confronta i file audio esistenti* per controllare le tracce già presenti. Un risultato positivo conferma audio, tag di esportazione e copertina incorporata. Per i file diversi viene indicata la prima differenza. Le conversioni lossy, la riduzione di risoluzione e i tag ReplayGain da calcolare possono rimanere non verificati. Puoi interrompere il confronto in qualsiasi momento. La scelta tra saltare e sovrascrivere resta manuale.

### Recovering a partial export

Choose *Review recovery* on a cancelled, interrupted or failed report. FlacFlow rebuilds the original plan and checks existing outputs against the SHA-256 recorded when each file was written. Review the missing count for each destination, then choose *Recover missing files*. The new run keeps confirmed outputs and writes missing files. If the settings, source state or paths have changed, a new preview is required. Existing files without a matching recorded hash require a decision in a new export. Older runs without recovery data also require a new export. Recovery publishes files with hard links on the destination filesystem. A filesystem that cannot create hard links reports a write error. The usual cleanup checks still apply to the individual run.

On a finished report with file errors, *Retry failed files* starts a run for the failed outputs and any dependent sidecars that can now be completed. If a failed output still occupies its destination, such as a file that failed verification, review it before retrying. The retry leaves all existing files in place.

If creating an export folder returns `[Errno 22] Invalid argument`, FlacFlow retries that
step up to three times, waiting 100, 250 and 500 ms. This applies to tracks and extra files.
The encoder and file copy start only after the folder is ready. If the error persists,
the export report lists the affected file.

To check what happened in Docker, search the container log for
`Export EINVAL`. On Unraid, open the container menu and choose **Logs**. Match lines by
`run` and `item`. The first error shows `outcome=retrying` when a retry is scheduled.
`outcome=recovered` confirms the folder is ready and `retries` gives the number of retries.
`outcome=failed` means the operation ended with the error.

The error line identifies the run, item, destination and operation. It includes a traceback
with code locations and
the number of export tasks writing at the time, including the failed task if it was writing.
`filesystem` is the destination mount type visible inside the container. A FUSE mount can
hide the underlying storage. `pid1_age_s` is the age in seconds of the container’s first
process. Unavailable values appear as `unknown`. You can share just this line.
It omits media paths, tags and the original error text.

Select a destination count to open the corresponding audio or accessory rows. This clears earlier search terms. Filter by action or file type and choose *Show all* to clear the filters. Filters only change what you see. Starting an export or confirming replacements still applies to the whole plan.

Under *File details*, switch from *List* to *Folder tree* to browse the planned paths below each destination base. Folder counts reflect the active filters. Expand a folder to see the action for each file. Rows without a path appear under *No path* in the destination. Select a filename to see its full output path, album, existing-file status and any warnings. A track also offers a read-only preview of its destination tags. The destination, issue and search filters apply to both layouts.

*Destination space* shows bytes to write under the current skip/overwrite choice and the filesystem’s available space at preview time. Copied extras and lyric sidecars have known sizes. Audio estimates use source size, the resolution change or the encoder bitrate. MP3 VBR uses the midpoint of the configured bitrate range. Cover art, container overhead and compression can affect the final size. Generated files without an estimate are counted separately. Destinations on the same filesystem share the displayed free space. Bytes to write include replacements and describe output volume, not peak temporary space.
