# Tools

Compare, Folder check and Apply structure, and the reference folders they can read.

The *Tools* menu opens a dropdown with *Compare*, *Folder check* and *Apply structure*, each with a one-line description, and *All tools* (an index page with the same three as cards). Each tool has its own page: `#/tools/compare`, `#/tools/folder-check` and `#/tools/apply-structure` (the old `#/compare` and `#/export?view=verify` addresses redirect there).

## Compare

Tools › *Compare* validates FlacFlow against what you did before (MP3s produced by other programs, FLACs cleaned up with scripts). It requires an open workspace. It never writes anything to the export folders or the sources.

1. Files to compare: three cards ask where the files are. *Reference folders* comes first and is the default when `FLACFLOW_REFERENCE_ROOTS` is configured; the card shows the mounted paths, and without reference roots it stays visible but disabled, with a hint on how to mount one. *Export folders* browses the `FLACFLOW_EXPORT_ROOTS` roots. Both are read-only browsers where you pick files or whole folders. *Upload from this computer* takes `.mp3`, `.flac`, `.opus` or `.m4a` files by drag and drop or file picker; they are streamed to `/config/tmp/compare/<session>/`, max 300 MB per file (the 25 MB limit on images is unchanged). The format is checked from the content, not from the extension.
2. Matching with the workspace tracks: by tag (album + disc + track), then similar title (similarity ≥ 0.85 after removing case, punctuation and suffixes like “(Album Version)”), finally duration (±1.5 s). Each row shows the confidence and the reason; you can correct it with the searchable dropdown or exclude it. Pairs with confidence under 50% start out excluded.
3. Comparison: you choose an export profile (for MP3 references the profile's MP3 settings apply, for FLAC the FLAC ones, for Opus, AAC and ALAC those of the Phone destination, cover and ReplayGain included). For Opus and AAC the verdict uses wider fidelity thresholds (ΔSNR 2.0 dB for Opus and 1.5 dB for AAC against 1.0 dB for MP3) and an average bitrate within 15%. FlacFlow produces each track's output with the same code as the export, within the `MAX_ENCODERS` limit, and compares it. The job runs in the background with progress and *Stop comparison*.
4. Results: a summary per album and one row per track with an *Audio* and a *Metadata* column; expanding it shows the *Format*, *Tags*, *Cover* and *Audio* tabs (format, tags, cover, audio; the last with the chart of the average spectrum of reference, FlacFlow and source). *Download JSON report* saves everything; *Discard session* deletes the temporary files (sessions expire after 24 hours anyway, and leftovers are deleted at startup).

What is compared:

- *Format* for MP3: version/layer, sample rate, channels and stereo mode, CRC, Xing (VBR/ABR) or Info (CBR), frames, minimum/maximum/average bitrate and, from the LAME tag, encoder version, VBR method, `-V` level (from the preset field, falling back to the quality field), `-q`, lowpass, minimum bitrate or ABR, encoder delay and padding, tag and music CRC. For FLAC: sample rate, bits, channels, samples, STREAMINFO MD5, vendor.
- *Tags*: ID3 version, text encoding, each frame (TXXX by description) or Vorbis field: same / equivalent / different / only in the reference / only in FlacFlow. *Equivalent* flags differences of form only (date `2020` versus `2020-01-01`, trailing spaces, `3` versus `3/12`, multiple values joined by `/`); nothing is normalized behind the scenes. ID3v1 and APEv2 as well.
- *Cover*: presence, format, dimensions, size, type, identical sha256 or perceptual hash distance (aHash/dHash).
- *Audio*: for FLAC, equal MD5. For MP3, the reference, the FlacFlow output and the source are decoded to float32 at the same frequency (same rule as the encoder: 96/192 kHz → 48, 88.2/176.4 → 44.1). ffmpeg honors the encoder delay/padding of the LAME tag, then a fine alignment by cross-correlation (FFT, ±4096 samples, on a 10 s segment of the track) absorbs the residual differences, for example a reference without gapless info. The measurements are integrated loudness (LUFS) and true peak, the residual of the *null test* (reference − FlacFlow, in dBFS and relative to the signal), fidelity to the source (SNR of each MP3's residual against the FLAC), the cutoff frequency and the average spectrum.

Each track gets two separate judgments, so a tag difference never hides how the audio compares. *Audio* is *Better* when the only audio difference is FlacFlow's fidelity to the source beating the reference by more than the tolerance (ΔSNR > 1 dB for MP3); *Same* when the settings that matter are equal (mode, VBR quality, minimum bitrate or target, sample rate, channels) and |ΔSNR| ≤ 1 dB and |ΔLUFS| ≤ 0.2 LU; *Different* otherwise, with the causes listed (for example *different VBR quality*). *Metadata* is *Same* or *Different* (tags, cover or ID3 version; differences of form only, such as `2020` versus `2020-01-01`, count as the same). A track at +0.8 dB is *Same*, not worse: per-track ΔSNR varies with the material, so read the album's average fidelity card for the overall picture. The JSON report keeps the combined verdict too (`equivalent`, `metadata_differences`, `audio_differences`, `audio_better`) next to `audio` and `metadata`. The thresholds are constants in `backend/flacflow/core/compare/verdict.py`. Two MP3s from the same source are never byte-for-byte identical (dither, lame version): that is why fidelity to the source is used instead of file equality.

## Folder check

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

## Apply structure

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
   `.jpg` and `.png`, extras `.pdf`, `.cue`, `.log` and `.txt`, `flacflow.json`, the `.m3u8` playlists and the `.ffp` / `.md5` checksum files. A `.lrc` lyrics file with the same name as an audio file moves with that file and takes its new name. Playlists, the manifest and the checksum files are rewritten with
   the new relative paths. If the album does not move as a whole (deselected files, conflicts) the related files stay where they are; a related
   file whose new place is already taken does not move and the report says so.
5. *Apply* starts a background job (job bar, *Stop*). On the same filesystem it is a rename; across different filesystems
   the file is copied, verified (size and sha256) and only then is the original deleted. Nothing is ever overwritten: if the destination
   exists the file does not move. At the end, folders left empty are deleted up to the chosen folder, which is excluded.

If the folder changes between the preview and the start (files added, removed or modified) the start answers with an error and the preview must be regenerated. The start does not re-read tags: it uses the plan from the analysis job and only re-checks the list of files.
The final report is on the page and downloads as JSON; the run also appears in the history, as information only. Analysis and moving do not start during
an export or a folder check (and vice versa).

## Reference folders

Optional, to compare with files produced outside FlacFlow: a read-only volume, for example
`/mnt/user/Music/Vecchio:/reference:ro` with `FLACFLOW_REFERENCE_ROOTS=/reference`. FlacFlow never writes
to these roots: no export, archive or cleanup path accepts them. At startup a root that
coincides or overlaps with `/source`, `/config`, the ZIP staging area, the export roots or the archive
roots is ignored, with a warning in the log.

## See also

[Export](export.md), [Deploy](deploy.md#environment-variables).
