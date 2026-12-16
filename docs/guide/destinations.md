# Destinations

The Phone destination (Opus, AAC or ALAC), playlists and Reduced FLAC. FLAC and MP3 are described with the profiles in [Export](export.md#export-profiles-and-encoder-profiles).

## Phone destination and playlists

The third destination is for the phone and uses Opus, AAC or ALAC (lossless). It is called *Phone* everywhere, with the codec as a suffix
(*Phone (Opus)*, *Phone (ALAC)*). In the export profile it has its own block, off by default: existing profiles get it disabled through the migration. Its default
base folder is a `phone` folder next to the others (a sibling inside an export root, like *Reduced FLAC*, never inside the FLAC or MP3 folder); when the roots leave no such place
(for example the stock `/export/flac` and `/export/mp3`) you choose the folder yourself. Existing profiles are not moved: if the phone folder equals the MP3 one, Settings › Export › Export profiles shows a one-time notice suggesting a separate folder. On the
Export page it appears as a third checkbox next to FLAC and MP3. In the code and the APIs
the destination is called `opus` and covers all three codecs, which you choose with the *Codec* setting.

- Encoder settings: they live in the destination rather than in a shared encoder profile, because there is only one codec at a time
  and few options. Opus: libopus in VBR (`-vbr on`, `-compression_level 10`), 160 kbps by default, always at 48 kHz (even from 44.1 or
  96 kHz sources). AAC: ffmpeg's native `aac` encoder in an `.m4a` file, CBR 256 kbps by default or VBR with
  quality `-q:a` (0.1 to 2). More than two channels are mixed down to two. This destination also writes to a temporary file
  and renames atomically.
- Base folder and template: its own, inside the export roots (same checks as the other destinations). Use the suggested `phone` sibling folder when available or choose your own. The default template is the same as for MP3, with the codec's extension.
- Cover: the front cover (as source or resized, as for MP3) is embedded in
  `METADATA_BLOCK_PICTURE` for Opus and in the `covr` atom for AAC. `cover.jpg` can be written here too.
- Tags: Opus uses Vorbis comments like FLAC. AAC uses MP4 atoms: `©nam`, `©ART`, `©alb`, `aART`, `©gen`, `©wrt`,
  `cprt`, `©cmt`, `©lyr`, `©day`, the sort atoms `soar`, `soaa`, `soal`, `sonm`, `soco`, `©grp` for `GROUPING`,
  `tmpo` for a numeric `BPM`, `cpil` for `COMPILATION` (`0`/`1`), the `trkn` and `disk` pairs (number and total),
  and for every other tag (ISRC, LABEL, multiple values…) an atom `----:com.apple.iTunes:<NAME>`; the MusicBrainz
  identifiers use Picard's names (`MusicBrainz Track Id`, `MusicBrainz Album Id`, …).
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

### ALAC

Choosing *ALAC (.m4a, lossless)* as the codec writes Apple Lossless files, for Apple devices and players that do not read FLAC.
The mode and bitrate fields disappear and the same two limits as *Reduced FLAC* appear, both off: by default the bit depth and the sample rate are those of the source.

- Encoder: ffmpeg's `alac` into an `.m4a` file. 16-bit sources stay 16 bit, deeper ones are written as 24 bit; the number of channels is kept.
  With *Maximum frequency* on, 88.2 and 176.4 kHz become 44.1 kHz and 96 and 192 kHz become 48 kHz; with *Maximum depth* on, deeper than 16 bit
  becomes 16 bit with triangular dither (the same decision code as Reduced FLAC; the preview reports how many tracks are resampled or reduced).
- Tags, cover and ReplayGain: as for AAC (MP4 atoms, `covr`, `----:com.apple.iTunes:replaygain_*`).
- Verification: the written file must be ALAC and, when no limit applies, its decoded audio (32-bit samples) must be identical to the source's. When
  a limit applies, frequency, depth, channels and duration (0.1 s) are checked, then tags and cover.
- Comparison: an ALAC reference is compared with the exact decoded audio. If it is identical, *Audio* is *Same* (and *Metadata* tells whether tags or cover differ);
  if not, *Audio differences* with the usual fidelity metrics.
- History and reports call the destination *ALAC* (read from the file's codec).

### Playlists

Playlists are an option of each destination, off by default. They write `<album name>.m3u8` in the album folder:
UTF-8, `#EXTM3U`, for each track `#EXTINF:<seconds>,<artist> - <title>` and the relative path with a forward slash, in disc
and track order. It is written after all the tracks in the folder have been verified: if one failed or was not written, the playlist
is skipped with the reason, while a track that was already present (skipped) does not block it. An album written to several folders
gets one playlist per folder, with only the tracks of that folder. If two destinations write to the same folder,
the first (in the order FLAC, MP3, Phone) is called `<album>.m3u8` and the others `<album> (MP3).m3u8`, `<album> (Opus).m3u8` or `<album> (AAC).m3u8`. In the history it is a file
of type `playlist`.

### Lyrics files

Each destination (FLAC, MP3, Phone, Reduced FLAC) has the option *Write .lrc files (synced lyrics)*, on by default: next to each track with synced lyrics it writes
`<track file name>.lrc`. See [Export](export.md#lyrics-lrc-files).

## Works, movements and score cues

In the destination’s *Advanced* settings, enable *Compose TITLE from work and movement* for a portable player that displays only the track title. Leave it off on the master destination. The option is off by default for every format.

For example, a track with `TITLE=Adagio`, `WORK=Suite`, `MOVEMENTNUMBER=II`, `MOVEMENT=Adagio` and `GROUPING=Score` keeps its title on the master. The player gets `TITLE=Suite: II. Adagio`. Both files retain the separate fields. With no movement number, the player gets `Suite: Adagio`. No total is inferred. If the work or movement is missing or ambiguous, the ordinary title is used. A movement already numbered as `II. Adagio` keeps its prefix.

The composed title takes precedence over international title formatting for that destination. The filename still follows the path template. Select a destination file in the export plan to check its tags before writing. The workspace and source files stay unchanged.

**Before applying rules**, add `WORK`, `MOVEMENT`, `MOVEMENTNUMBER`, `MOVEMENTTOTAL` and `GROUPING` to *Settings › Albums and tags › Tags › Keep* if you use the default whitelist. Add any other fields you want to retain, such as `COMPOSER` or `CONDUCTOR`. The [optional extraction rule](rules.md#extract-work-and-movement) can fill missing fields.

FLAC keeps separate Vorbis comments. MP3 stores grouping in `TIT1`, work in `TXXX:WORK` and movement details in `MVNM` and `MVIN`. When reading a file with both `GRP1` and `TIT1`, FlacFlow reads them as grouping and work respectively. AAC and ALAC use `©grp`, `©wrk`, `©mvn`, `©mvi` and an explicitly supplied `©mvc`. Roman and zero-padded movement numbers use freeform MP4 fields to preserve their spelling.

## Reduced FLAC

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

## See also

[Export](export.md), [Compare](tools.md#compare).
