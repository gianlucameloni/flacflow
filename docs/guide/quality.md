# Quality checks

Integrity, spectral analysis, dynamic range, cover checks and the destination check.

## Source integrity check

If a file changes or disappears after you open the workspace, the album quality report explains why a check no longer applies. Check the source folder before reloading. Save any workspace edits you want to keep before closing it.

After every load, `flac -t` starts in the background on each FLAC (full decode and comparison
with the STREAMINFO MD5; read-only, no file is modified). The result is cached per
track, tied to the source's size and mtime: if the file changes it is checked again.

| Status | Meaning |
|---|---|
| ok | decode succeeded and MD5 matches |
| *Corrupt* | decode error or MD5 mismatch (the `flac` message is in the tooltip) |
| *Not verifiable* | decode succeeded but the STREAMINFO MD5 is absent (all zeros); the FLAC export can fill it in, see [Missing STREAMINFO MD5](export.md#missing-streaminfo-md5) |
| *Check failed* | the check did not start (e.g. `flac` missing, unreadable file) |
| *Check in progress* / *Not verified yet* | check queued or running |

The UI shows a badge in the album list (*N corrupt*, *not verifiable*, *checking n/m*, *intact*),
the *Integrity* column in the grid (hidden by default: enable it from *Columns*; a corrupt track gets an icon in the *File* cell anyway), the
*Integrity problems only* filter in the *All tracks* view (it counts corrupt tracks and failed checks, not the tracks without an MD5, which the export fixes with *Fill in a missing MD5*; turning it on shows the *Integrity* column with the reason for each track) and the *Start integrity check* button (all albums, the
checked albums, the track selection) with a progress indicator and *Stop*. The job uses at
most `MAX_INTEGRITY_WORKERS` processes per check (default 2). Workspace checks and reference folder
checks share the overall `MAX_ENCODERS` limit with exports and post-export verification.
With `MAX_ENCODERS=8` and `MAX_INTEGRITY_WORKERS=2`, a workspace check uses at most two of the eight slots.

In the export: a corrupt track is a blocking error, unless *Force* is switched on for that row in the
preview (with confirmation: the copy will have the same defects). Forced tracks are
recorded in the run (`forced`) and listed in the report. A non-verifiable track produces only an information note in the
preview. Pending integrity checks remain visible in the Workspace.

## Lossy sources

For a lossy source ([MP3, AAC, Opus](workspace.md#lossy-sources-mp3-aac-opus)) the integrity check is a complete decode with `ffmpeg -v error`:
any decoder complaint marks the track *Corrupt*, otherwise it is *ok*. There is no MD5 to compare, so *Not verifiable* never applies and the missing-MD5
logic is skipped. Lossy files show *Not applicable* for spectral analysis. The associated dynamic range, true peak and clipping measurements are unavailable for those tracks.

<a id="spectral-analysis-and-hi-res-authenticity"></a>

## Spectral analysis

On request (the *Start spectral analysis* button, on all albums, the checked albums or the selected tracks;
or automatically after loading if you switch on *Analyse automatically after loading* in *Settings › Workspace › Checks and analysis*,
off by default because it is heavier than the integrity check), FlacFlow reads, read-only, 5 windows of about 4 s spread over the track (the first and last
5% are skipped; for short tracks the windows get shorter) and computes:

- cutoff frequency: average power spectrum (Welch, Hann window, 8192 FFT) in 100 Hz
  bands. The noise floor is the median of the highest 8% of the band; the cutoff is the end of the
  contiguous region (at least 300 Hz) more than 10 dB above the floor (and at most 80 dB below the mid
  frequencies, to ignore the weak images left by resamplers). If the floor cannot be told apart from the
  mids (less than 30 dB difference) the content reaches Nyquist. The cutoff is sharp
  (“brick-wall”) if two 300 Hz stretches around the cutoff differ by at least 20 dB;
- estimated effective bit depth for files above 16 bits. FlacFlow checks how
  often the lowest bits are zero in nonzero samples. For example, if the
  lowest eight bits in a 24-bit file are zero in at least 99.9% of those
  samples, the result is *≤ 16 effective bits*.

Each result includes a confidence level and an explanation. On files sampled
at 88.2 kHz or higher, *Extended spectrum* means the measured spectrum reaches
at least 26 kHz. A sharp cutoff between 15.5 and 27.5 kHz can suggest
*Possible upsampling*. A sharp cutoff between 15.5 and 20 kHz can also
suggest a lossy source (*Possibly lossy*). These measurements alone cannot
establish how the recording was made. You may see several findings for
the same track in the album quality report.

Other results include *Consistent CD quality* and *Inconclusive*. Very quiet
audio or little energy in the midrange can prevent a reliable estimate.

FlacFlow caches each track’s result using the source file size and modification
time. The album list shows a badge with a tooltip. Look for a *Spectral analysis* column
(hidden by default) with icon and cutoff frequency, a *Suspects only* filter in *All tracks*, and
a progress bar with *Stop*. The spectrogram (`ffmpeg showspectrumpic`, log scale,
0 Hz to Nyquist, cached in `/config/cache/spectrograms`, capped at 500 MB: the least
used files are deleted first) opens from a row's context menu
(*Spectrogram…*) or from the side panel with a single track selected. It also shows reference lines
at 16, 19.5, 20, 22.05 and 24 kHz, the detected cutoff and the verdict.

### Dynamic range, true peak and clipping

The analysis also reads each track in full once (about 2 seconds for a 5-minute 24/96 file) and stores, per track:

- DR, by the DR Meter method: 3 second blocks, per channel the RMS of each block (with the meter's `sqrt(2)` factor,
  so a full-scale sine reads 0 dBFS) and its peak; the loudest 20% of the blocks by RMS give `RMS_top`, and
  `DR = 20 log10(second-highest block peak / RMS_top)`; the track DR is the rounded mean over the channels. A pure sine
  therefore has DR 0, steady noise about 11, dynamic music 12 to 20, loud masters 5 to 8. The album DR is the rounded mean of the track DRs;
- true peak in dBTP (ffmpeg `ebur128=peak=true`, 4x oversampling, one decimal, so a few tenths of a dB of tolerance as in
  any BS.1770 meter); the album shows the worst one;
- clipped runs: stretches of at least 3 consecutive samples at full scale for the file's bit depth.

The *Spectral analysis* column shows `DR n` next to the cutoff (a warning icon when the true peak is above 0 dBTP or there is clipping, details in the tooltip),
the album card shows the album DR and the worst true peak. In the album warnings: "true peak above 0 dBTP" and "clipping" (more than 10 clipped runs in a track). They are information only.
Results from earlier versions have no DR and show `DR —` until the next *Start spectral analysis*, which recomputes those tracks once (up to date results are not redone).

Spectral findings never block export. A master filtered at 20 kHz can
resemble a lossy source. Noise shaping and resampling can add high-frequency
content. Changing the volume after padding can obscure the pattern of zero
bits. Check the measurements before deciding which edition to keep.

## Album quality report

Open an album and choose *Album quality report* next to *Album info*. The *Summary* tab groups tracks by the checks that need attention. A track with both a spectral clue and a peak warning counts once in *Tracks to review*. Incomplete checks and missing measurements have separate counts. A missing audio MD5 can prevent verification even when the file decodes correctly.

In *Charts*, choose DR, true peak, cutoff or clipped runs. Each disc uses the same scale. The vertical line marks zero for true peak and half the track’s sample rate for cutoff. Clipped runs are counts, so check the duration next to each value. A dash means the current measurement is unavailable. Select a track to see its row in the full table. *Back to charts* returns to that track and measure.

Select a count to open the corresponding rows in *Details*. Choose *All tracks* to clear the filter. Each track has a row with its integrity status, resolution, spectral finding, DR, true peak and clipped runs. Resolution describes the audio FlacFlow reads, including any conversion at import. Spectral findings are clues about the signal and leave its mastering history uncertain.

The report uses the checks already available for that album. Pending checks, errors and lossy sources have their own status. *Not measured* means a value is missing, for instance when an older spectral result has no DR. To fill in the available measurements, use the usual *Start spectral analysis* action and reopen the report after it finishes.

*Download HTML* saves the current results for every track, even when the table is filtered or closed, with the album name in the filename. Open the file in any browser to read it offline, print it, or save it as a PDF through the browser’s print dialog.

### Compare two editions

Open a workspace folder that contains both editions as separate albums. In one album’s quality report, expand *Compare editions* and choose the other album. The comparison shows album DR and the highest true peak with measurement counts, followed by track-by-track resolution, sample peak, true peak, DR and spectral results. Run the usual spectral analysis beforehand if you want to compare measurements for every applicable track.

FlacFlow first pairs unique tracks that share a title and disc and track numbers. It then tries a unique title, then a unique position. The table shows which information each pair shares and leaves tracks without a unique pairing unpaired. Check the titles and listen before drawing conclusions about a recording or its mastering, especially for tracks paired by position alone.

### Read rip logs and pre-emphasis flags

When you open *Album quality report*, *Rip file declarations* lists recognised extraction logs and CUE pre-emphasis flags. The HTML download includes the same notes. FlacFlow reads the album and track folders locally, including extracted ZIP contents. Opening a CUE directly checks that sheet and neighbouring logs. Only filenames relative to the album and recognised claims appear in the report.

- A `.log` needs a recognisable EAC, XLD, whipper or dBpoweramp header and a second format marker. Support covers selected English messages. For example, a log can report a clean extraction while also saying some tracks could not be confirmed. *No recognised result* means FlacFlow identified the format but could not read a supported outcome.
- `FLAGS PRE` marks pre-emphasis in the CUE. The numbers refer to indexed audio tracks in that sheet. For a neighbouring sheet the referenced filename must match a track in the same folder. FlacFlow does not apply de-emphasis or change the audio.

A nearby log may concern a different disc. FlacFlow does not authenticate these files, compare their claims to the audio, or contact a service. They have no effect on integrity results or permission to delete originals. The separate AccurateRip check below requires a reference file.

The scan covers up to 16 folders, 4,096 directory entries and eight candidate files of up to 1 MiB each. A partial result indicates a scan limit or an unreadable or unsafe file or folder. Unrecognised logs and sheets without a supported PRE flag are omitted.

### Check a CD rip against an AccurateRip reference

This experimental check is off by default. If you have a local AccurateRip reference file, open **Settings › System › Experimental features**, enable **AccurateRip** and save. This applies to everyone using the same server. FlacFlow does not contact the AccurateRip database. You can import and split FLAC images with CUE sheets while the check is off.

For a complete single-image CUE import of a 16-bit stereo audio CD at 44.1 kHz, the album quality report shows the expected `dBAR-….bin` filename. Look for that file in your saved AccurateRip references or in the cache of the application that ripped the disc, if it keeps the original dBAR files. Select it and choose *Check against reference*. FlacFlow runs the check locally using the reference you supply. The database operator sets conditions for third-party access. [AccurateRip access policy](https://www.accuraterip.com/3rdparty-access.htm)

A match means that every track checksum agrees with one record in the supplied file at zero offset. AccurateRip excludes the first 2,939 stereo sample frames and the last 2,940 of the disc. Use a reference you trust. A different pressing, offset or incomplete rip can give no match. [AccurateRip calculation reference](https://forum.dbpoweramp.com/forum/other-topics/developers-corner/20117-accuraterip-crc-calculation)

## Cover checks and cropping

The album warnings flag a front cover (embedded; the front cover, else the first picture) that is smaller than a minimum side
(default 500 px, *Settings › Workspace › Checks and analysis › Minimum cover side*, 0 turns the check off) or not square (width/height outside 0.98-1.02).
Next to the not-square warning there is a *Crop to square* button that crops the largest centred square in one click.
In the side panel each cover has a *Crop* button: a dialog with a draggable square over the image (centred and as large as possible at the start;
the arrow keys move it, Shift for bigger steps, `+` and `-` change the size, a slider does too) and an optional final size
in pixels (reduces the cropped square, never enlarges). *Crop* creates a new picture in the overlay, replacing the old one on those tracks
(or on the whole album with *Scope: whole album*), as one change you can undo; the original picture and the file are not touched.
JPEG stays JPEG (quality 95) and PNG stays PNG.

### Find a better cover

Choose *Find a better cover…* in the side panel or next to a small-cover warning. The current cover stays visible above the results. Edit the search if the artist or album name needs correcting.

FlacFlow looks up editions on MusicBrainz and checks Cover Art Archive for their front covers. An **edition** cover belongs to a specific release. The **album** cover represents the release group and may come from a different edition. Check the artwork before replacing a rare pressing or a special edition.

The cards show the source, title, artist and available dimensions. A warning flags a different track count. Expand *Other results* to see less likely matches. FlacFlow skips repeated image links and measures the images without changing the order of the cards. *Largest* marks the largest measured image.

Choose *Compare covers* to zoom in on both images together. If the full image fails to load, the comparison uses the thumbnail when available. *Use this cover* changes the front cover of every track in the album. You can undo that change. Your source files stay untouched.

If you enable iTunes cover searches in *Settings › System › Experimental features*, FlacFlow can also find covers when MusicBrainz is busy. The iTunes link next to each result opens the album in Apple’s store. Only save artwork you have permission to use.

With a [personal fanart.tv key](settings.md), the server also requests alternative covers using MusicBrainz release group IDs. The key goes only to fanart.tv. If the key is missing, rejected or the service is down, you can still choose an archive cover. The fanart.tv badge identifies these extra images.

The server sends the search to MusicBrainz and requests artwork from Cover Art Archive. Neither service needs a key. The browser loads previews and comparison images directly. The server checks image dimensions and downloads your selection (JPEG or PNG, up to 25 MB). Artwork remains the property of its rights holders.

## Disc total larger than the discs present

Some stores write `DISCTOTAL=2` (and `TOTALDISCS=2`) on a one-disc album. FlacFlow treats an album as multi-disc as soon as a track says there is
more than one disc, so the template's `{multidisc?Disc {disc}/}` would add a `Disc 1/` folder. That rule does not change: a partial purchase of a
two-disc set is legitimate. Instead, every loaded album shows a decision (amber) in its status, whatever its rules and also before the rules have been applied:
"DISCTOTAL says 2 discs, but the workspace only has disc 1: the folders will get “Disc N/”. Fix it if the album has a single disc."

The check compares the largest of `DISCTOTAL`, `TOTALDISCS` and the total of `DISCNUMBER=n/total` with the number of different discs present
(`DISCNUMBER`, or the disc folder when the tag is missing; nothing at all counts as one disc). The message lists the discs that are present, so for
a partial purchase (only disc 2 of 2) it says *disc 2*: there the button is the wrong answer and you leave the warning as it is.

*Set DISCTOTAL to n* (n = the number of discs present) writes `DISCTOTAL` on every track of the album, `TOTALDISCS` where the track has it, and the
total of an `n/total` `DISCNUMBER`, as one change you can undo. Once fixed the warning goes away and the template preview loses `Disc N/`.
The check runs independently of the provider rules.

## Destination check

When the workspace is loaded, a background job starts (job bar, with *Stop*) that looks at what is already where
the export would write. It repeats when the profile, its template or the destinations chosen on the Export page change. With the
default profile (the first one) it uses its active destinations. These are non-blocking warnings: they appear on the album (the
*Destinations* column, the album card) and again in the export preview. Nothing is saved: the results live as long as the workspace.

- "Already present in FLAC" (or MP3, Phone, Reduced FLAC): the album folder computed from the template already contains files. The badge lists
  the folder and the first files. The real conflict (same file) is then decided in the preview: skip or overwrite, with confirmation.
- *Likely duplicate* (FLAC destination only): in the first-level folder of the template (usually the artist) it looks for
  FLACs with the same STREAMINFO audio MD5 as a track of the album, for example an album bought again under a different title. Only
  the file header is read and the search is limited to 2000 FLACs per searched folder: if the limit is hit the badge says so
  (“Partial search”). Files in the album's own folder are already covered by the "already present" warning. Tracks whose source has no MD5 cannot be
  searched: the export preview lists a note *Duplicate search not possible: MD5 missing* (or the partial variant) for that album. There is no badge on the album list. Lossy tracks have no MD5 and are left out of this search (they get only the *already present* check, by folder).

## See also

[Rules](rules.md), [Workspace](workspace.md#status-of-an-album), [Export](export.md#missing-streaminfo-md5), [Folder check](tools.md#folder-check).
