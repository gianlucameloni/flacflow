# Workspace

Each new workspace opens in *By album*. If you switch to *Review* or *All tracks* and open an album, returning to the same workspace restores that view.

When a purchase resembles an indexed album, use *Only albums with library matches* to narrow the list. Open the match summary to compare track lists and source resolutions. A similar title or shared MusicBrainz release group is a hint. Only the audio badges report matching FLAC checksums. These suggestions leave your export selection unchanged. You can hide a match for the current tab and restore it from *Review*.

The source picker shows the last saved catalog while it checks the folders in the background. During the first scan, albums appear in batches. You can search and select them as they appear. Opening a workspace reads the files from the source.

While the picker is open, FlacFlow checks for folder changes every minute. It checks individual files on the first scan after startup and every 15 minutes to catch edits made in place. Use *Refresh* to check them immediately.

### Filter the source catalog

Open *Artist A–Z* and check one or more initials. For example, choosing A and G shows
both Aria Nova and Glass Harbor. FlacFlow uses the artist sort name when available,
so *The Cure* appears under C if its sort name is *Cure, The*. Accented initials
such as É appear under E. Use *0–9* for numbers, *#* for symbols and punctuation,
*Other letters* for names starting with letters outside A–Z, and *Unknown artist*
for missing names.

Combine initials with search, status, format, genre, folder, year or codec. The folder
filter uses the first folder under the source, just like *Group by → Folder / Store*.
ZIP and CUE entries have no codec in the catalog, so choosing a codec hides them.
*Select all* checks the available initials. *Clear* removes the initial filter.

### Select all matching albums

Use the checkbox next to the catalog search field to select every matching album,
including albums in collapsed groups. The count shows how many match. A partially
checked box shows how many you’ve selected out of that total.

For example, filter by A and select all, then switch to B and select all again.
The workspace selection now includes both sets. Uncheck the box while B is active
to remove just the B albums. To start over, use *Clear* in the selection bar.

A folder selected in *Filesystem* includes all its albums. Deselect the parent there
before changing individual albums. Open ZIP archives and CUE sheets separately.

Changing filters keeps selected albums, even when they disappear from the list.
Check the selection bar before opening the workspace.

## Suspend and resume

Choose *Suspend*, name the workspace and select *Save and suspend*. The home page lists suspended workspaces with the review count at suspension, time saved and temporary space used. Select *Resume* to recover edits, covers, decisions and undo history. The selected tab, export profile and formats are saved with the suspended workspace and restored in the browser that resumes it.

Only one workspace can be active on the server. A suspended purchase reserves its source folders, including their contents, against manual and automatic processing. Keep the originals and staging directory available. *Remove* on a suspended workspace discards its saved work and temporary files after confirmation. Originals and exports stay on disk.

## Add a source

Choose *Add source* in a loaded workspace. Browse to another folder or a ZIP, review the estimated album count, folder names, possible name matches and temporary space, then choose *Add to workspace*. Add one source at a time. Add folders with supported lossless or lossy sources, ZIPs containing FLAC, or CUE sheets. Converted files and split tracks use temporary storage. A large folder may show partial counts until it is opened. A failed addition leaves the previous albums and edit timeline in place.

Each archive has its own temporary directory, even when two archives use identical filenames. Cleanup checks each ZIP independently. Each eligible archive moves or is deleted as a unit. Ineligible archives stay in place while eligible folders can be handled separately. CUE sheets and their source images always stay on disk. Check the preview and the file count before confirming.

To recover disk space, suspend the workspace and choose *Free ZIP space*. FlacFlow checks the original archives before removing extracted files. On resume, review the estimated temporary space. FlacFlow verifies and extracts the archives again. If an archive has moved, use *Relink* on the suspended workspace. Browse to an identical copy under the source root and select *Verify and relink*. FlacFlow checks its SHA-256 digest before changing the source path. An archive with different contents is rejected. If rebuilding fails, the saved edits remain available for another attempt.

## Command palette

Open the command palette with the command icon in the header or press Ctrl+K (⌘K on Mac). Type part of a command name, use the arrow keys to select it, and press Enter. Press Esc to return to the previous control. Commands depend on where you are. For example, *Go to the filter* appears when a track grid is open. Type a settings section name to open it directly. In the workspace you can open the rules dialog or, with one album in scope, search for metadata and international titles when applicable.

In italiano, la *Tavolozza dei comandi* si apre dall'icona nella barra in alto o con Ctrl+K (⌘K su Mac). Digita parte del nome del comando, selezionalo con le frecce e premi Invio. Esc riporta al controllo precedente. Per esempio, *Vai al filtro* è disponibile quando è aperta la griglia delle tracce. Puoi anche cercare una sezione delle impostazioni, aprire la finestra delle regole o cercare metadati per un singolo album.

## Export hints in track grids

In an album or *All tracks*, hover over, focus or tap the information icon beside
a tag to see how saved export profiles handle it. The icon appears when at least
one compatible destination changes or omits the tag, calculates it during export
or cannot preview it. Filter by album to narrow the results. The grid stays
editable while the hints load.

Nella griglia di un album o in *Tutte le tracce*, passa il mouse sull’icona
informativa accanto a un tag, raggiungila con Tab oppure toccala. L’icona
compare quando almeno una destinazione compatibile modifica il tag, lo omette,
lo calcola durante l’esportazione o non può mostrarne l’anteprima. Filtra per
album per restringere i risultati. Puoi continuare a modificare le tracce
mentre si caricano le indicazioni.

## Column layouts

Open *Columns* and drag the six dots beside a column to change its position. The checkbox controls visibility.
With the handle focused, press Space, move with ↑ or ↓ and press Space again to drop. Esc cancels the move.
In *All tracks*, *Workspace album* shows the album name for the group. The editable `ALBUM` tag belongs to
each track and can differ from the group name.

Open *Columns › Column layouts* to name the current arrangement of columns. A layout keeps the order, visibility, widths and custom tag columns. Column changes are saved in the layout in use. Apply *Working layout* to return to the original arrangement. The album grid and *All tracks* keep their own layouts in this browser.

In *Colonne*, trascina i sei punti per cambiare posizione. La casella mostra o nasconde la colonna.
Da tastiera, porta il focus sui sei punti, premi Spazio, sposta la colonna con ↑ o ↓ e premi di nuovo Spazio.
Esc annulla lo spostamento. In *Tutte le tracce*, *Album nel workspace* mostra il nome del gruppo,
mentre `ALBUM` è il tag modificabile della singola traccia.

Apri *Colonne › Layout delle colonne* per salvare con un nome l'ordine, la visibilità, la larghezza e le colonne personalizzate. Le modifiche vengono salvate nel layout in uso. Applica *Layout di lavoro* per tornare alla disposizione iniziale. La griglia dell'album e *Tutte le tracce* hanno layout distinti, salvati nel browser.

## Edit timeline

Open *Edit timeline* beside Undo and Redo to see the workspace's recorded edits. Select an entry to review its changes, including tag values before and after the edit. The timeline marks the current state and the steps available to redo. Use the Undo or Redo button in the timeline to move to the selected state. All intervening edits are undone or redone together. Making a new edit after going back discards the steps that were available to redo.

In italiano, apri *Cronologia modifiche* accanto ad *Annulla modifica* e *Ripeti*. Seleziona una voce per vedere i dettagli, tra cui i valori dei tag prima e dopo la modifica. La cronologia indica lo stato attuale e le modifiche che puoi ripetere. Usa *Annulla* o *Ripeti* nella finestra per raggiungere lo stato selezionato. Il comando applica tutte le modifiche intermedie in un passaggio. Una nuova modifica dopo un annullamento elimina le modifiche che potevi ripetere.

## Opening purchases

The Workspace opens from the *New purchases* list or from *Browse source*, as described in [Getting started](getting-started.md#the-main-path). Purchases that arrive as ZIP files, or in a lossless format other than FLAC, are staged first; [lossy purchases](#lossy-sources-mp3-aac-opus) (MP3, AAC, Opus) are loaded as they are.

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

The staging area is `FLACFLOW_STAGING` (default `/config/staging`). For very large hi-res ZIPs, mount a dedicated volume (e.g. an SSD cache: `/mnt/cache/flacflow-staging:/staging` with
`FLACFLOW_STAGING=/staging`). It cannot overlap `/source`. Each subfolder is
`<workspace id>-<random>` with a marker file: at startup only folders of that form
that no workspace references are deleted.

In the history and in the headers the source is
`path/of/the/zip.zip!inner/path.flac` (the `!` is never resolved as a real path under
`/source`).

The extracted copies are always deleted: when the workspace is closed and, in the three modes,
as soon as no track is left in the workspace (if *Keep originals* leaves albums that have not been
exported yet, the staging folder stays as long as they are needed). *Archive originals* and *Delete sources and remove* act on the ZIP,
which is indivisible: they are possible only if all the albums inside are exported and verified (and the
ZIP is still the one that was opened); otherwise only *Keep originals* remains, with the explanation in the dialog.
*Delete* asks you to type the number of files (1 ZIP + the files inside it, shown in the summary).
*Archive originals* moves or copies the ZIP as a single file. By default, `Bandcamp/Album.zip`
goes to `<archive folder>/Bandcamp/Album.zip`. [Archive rules](cleanup.md#archive-rules) can change
the path. Check the cleanup report or export history for the final location.

A ZIP workspace survives a restart as long as its staging folder exists; if it is missing
it becomes an error *Staging missing: reopen the ZIP*. There is no automatic re-extraction: it could be
tens of GB. An extraction interrupted by a restart ends with the interrupted-load error and
the partial folder is removed.

### Other source formats

Besides FLAC, a workspace folder accepts ALAC (`.m4a` with the ALAC codec), WAV, AIFF (`.aiff`, `.aif`) and DSD
(`.dsf`, `.dff`), also mixed in one album. An `.m4a` that holds AAC is not converted: it is a [lossy source](#lossy-sources-mp3-aac-opus).
The browser, the new purchases check and the album detection treat these files like FLACs.

When the workspace is opened, each non-FLAC file is converted into a FLAC in the staging area (the same place
used for ZIP archives, with the same cleanup). It is a background job with progress in the job bar, you can stop it
(closing the workspace removes the partial copies), and the workspace becomes usable when it ends. A folder with only FLAC
files starts as before, with no conversion. Before converting, FlacFlow estimates the space from the durations and
stops with an error if the staging area does not have enough free space. The originals are never modified.

- PCM (ALAC, WAV, AIFF): `ffmpeg` decodes and `flac -8` encodes, keeping bit depth and sample rate. The MD5 of the new FLAC must
  equal the MD5 of the decoded source PCM (same rule as [Missing STREAMINFO MD5](export.md#missing-streaminfo-md5)); on a mismatch the track is reported
  as an error and not loaded. 32-bit integer and float sources are reduced to 24 bit, and the album shows a note about it.
- DSD: converted to 24-bit PCM with `ffmpeg`, at 88.2 kHz for DSD64 and 176.4 kHz for DSD128 and above (change it in
  Settings › Workspace › Reading the source, *DSD conversion rate*: Auto, 88.2 or 176.4 kHz). This is a transform, not a copy, so there is no MD5
  comparison; FlacFlow checks that the decode succeeds and that the duration matches within 0.1 s. The album gets a
  *Converted from DSD* badge.
- Tags: MP4 atoms for ALAC, ID3 for WAV, AIFF and DSF, RIFF INFO as a fallback for WAV. Embedded covers are carried over as FLAC pictures.
  Everything is stored in the converted FLAC, so rules, the grid and export see an ordinary FLAC.
- Names: a converted track keeps the path of the original (`Album/01.wav`) as its identity in the grid, in the history and in the
  cleanup. The album list shows the source format (FLAC, ALAC, WAV, AIFF, DSD64, DSD128…) as badges.
- Integrity: both the converted FLAC (`flac -t`) and the original (`ffmpeg -v error -i file -f null -`) must decode completely.
- Cleanup: *Keep originals*, *Archive originals* and *Delete sources and remove* act on the original files and
  folders, and the converted copies in staging are always deleted. A folder that still holds an audio file that was not exported
  (any of these formats) is not removed as a whole.
- Export and manifest: export, analysis and Compare work on the converted files. With the manifest option, `flacflow.json`
  adds `source.format` (the original formats of the album) and `source.conversion` (`pcm→flac`, `dsd→pcm`), and for DSD
  `source.dsd_rate_hz`.

### Lossy sources (MP3, AAC, Opus)

A purchase may be lossy: `.mp3`, `.m4a` with the AAC codec, `.opus`, and `.ogg` (Opus or Vorbis). These files are loaded **as they
are**: nothing is converted, nothing is copied to the staging area, and they are never re-encoded. A workspace may mix lossless
and lossy albums.

- **Tags and covers**: read into the same normalized tags as every other source (ID3v2 frames, MP4 atoms, Vorbis comments;
  ReplayGain and R128 tags included), so rules, the grid, the Edit panel, lyrics and international titles work unchanged. The embedded
  cover (`APIC`, `covr`, `METADATA_BLOCK_PICTURE`) is read as a picture. *Original tags* are what the file had.
- **Source column**: *Workspace › By album* has a *Source* column with a badge, *Lossless* or *Lossy* (the text, the icon and the colour
  differ; *Mixed* for an album with both), followed by the format: `FLAC 24 bit/96 kHz`, `MP3 320 kbps CBR`, `MP3 V0` (when the LAME
  header says so), `AAC 256 kbps`, `Opus 160 kbps`. The album page header shows the same. The *All tracks* view has no new column: the file
  name shows the extension.
- **Mixed albums**: lossless and lossy files in one folder stay one album (the scan groups by folder, it does not split by
  format), flagged with the decision *Mixed lossless and lossy tracks* (*Keep as is* is possible). For the export the album counts as
  lossy, the stricter rule: [see Export](export.md#lossy-sources-no-re-encoding).
- **Checks**: integrity is a complete decode without errors (`ffmpeg -v error -i file -f null -`); a lossy file has no MD5, so it
  is never *Not verifiable*. The spectral analysis is not applicable (status *Not applicable*; the album shows the note *Lossy source:
  spectral analysis not applicable*). See [Quality checks](quality.md#lossy-sources).
- **Destination check**: the *already present* warning works as for every file (it looks at the album folder); the likely-duplicate search
  needs a STREAMINFO MD5 and is not done for lossy tracks.
- **Cleanup and archive**: unchanged, they act on the source files (MP3, M4A, Opus and Ogg count as audio when deciding whether a folder
  can be removed as a whole).
- **Not supported**: lossy audio inside a ZIP (the ZIP workspace extracts FLACs only), and FLAC in an Ogg container.

If a cover is embedded in only some tracks, the album needs review. The export preview counts the affected output files. Use **Apply to entire album** on an embedded front cover to set it for all tracks. For a new picture select **Scope: whole album** before choosing the file.

### CUE sheets with one FLAC image

In *Browse source*, go to the folder containing the `.cue` sheet and its FLAC image, then choose *Open CUE sheet*. FlacFlow reads the image into separate temporary FLAC tracks. It splits at each `INDEX 01` on a 1/75-second frame boundary and preserves the PCM sample rate, bit depth and channels. Audio between `INDEX 00` and `INDEX 01` stays at the end of the preceding track. FlacFlow uses the album and track titles and performers from the sheet when available.

The sheet must name one FLAC image in the same folder and list consecutive audio tracks, each with an `INDEX 01`. The first track starts at `00:00:00` with either `INDEX 00` or `INDEX 01`. A declared leading pregap stays with track one. FlacFlow accepts UTF-8 and BOM-marked UTF-16 sheets. For legacy CP932 and Windows-1252 sheets, check the encoding warning and review the imported names. The album date, genre, barcode and track ISRC are carried over when available. Sheets that generate gaps with `PREGAP` or `POSTGAP` need to be prepared separately. Open the CUE entry to split the album. Opening the folder reads the image as one file.

Review and export the split tracks as usual. Cleanup offers *Keep originals*. The CUE and image remain in the source folder. The temporary tracks are removed when the workspace closes.

## Remove albums from the workspace

In *By album*, tick the albums you want to set aside and choose *Remove from workspace*.
Review the folders and track count before confirming. The source files and previous exports
stay on disk. Any unexported edits to those albums are lost. Reopen the purchase to load
the originals again. If every track has been exported and is unchanged, the purchase appears in [Processed](automation.md#new-purchases).

FlacFlow tells you if removing the albums will reset undo and redo. Edits to the remaining
albums stay in place. Removing every album closes the workspace.

## Compare versions

Bought the same album from two stores? Open the folder that contains both purchases.
In *By album*, tick two or more albums and choose **Compare selected versions**.
This works even when the titles or track counts differ, as with a standard
album and a deluxe edition with bonus tracks. Choose **Use selected copy**
to set aside the other albums in your selection for rules and export.
**Cancel** leaves them unchanged. If a copy is already set aside, choose
**Review this copy again** before including it in a new comparison.

If FlacFlow finds a possible match, choose **Compare versions**. The labels above
the table tell you why the albums came up together. A shared artist and title
can mean two different masters. The **Tracks** section below the tags shows
track lengths and flags matching audio MD5s in the FLAC headers. On narrow
screens, scroll the table sideways to see every edition.

If edits bring two different album titles into agreement, FlacFlow points this out
in the comparison. For example, removing *(Explicit)* from one title can reveal
a match. Choosing a copy still works the same way.

Open the comparison from *By album* or *Review*. Check the source folders,
cover dimensions, audio format, integrity results and tags side by side.
Choose **Use selected copy** to apply rules and export that purchase. Other copies
stay in the workspace. **Review this copy again** brings a copy back into the decision.

Choose **Keep as separate albums** for distinct releases. Give each a different
export path. In *By album* and *Review*, either decision opens the next pending
comparison. FlacFlow preselects the album with the largest total audio file size
in each comparison, including manual comparisons. If sizes match, it selects
the leftmost of the largest copies. File size alone cannot tell you which
recording sounds best. Check the selection before you confirm it.
The dialog closes after the last comparison.
Choose **Decide later** to close it early and leave the remaining albums pending. You can still
apply rules to other albums and export them. Decisions apply to this workspace.
The comparison runs locally and leaves your purchases untouched.

### Integrate metadata from another purchase

Select the copy whose audio you want to use, then choose **Integrate metadata**.
Pick another purchase as the metadata copy. You can use its embedded front cover
or folder cover, where available, and choose tags independently of the cover.

FlacFlow pairs tracks using their titles and durations, using disc and track
numbers to distinguish repeated titles. For a track that needs a decision,
choose its match or keep its current tags. You can change an automatic match.
Tracks found only in the metadata copy stay with that copy.

**Select missing fields** selects the proposed additions. Review conflicting
values and edition-specific tags such as barcode, catalog number, label and
date individually. Expand a track to see the proposed and final values and
where each one comes from. The name preview shows the final original,
international and combined names, including compound artist credits.

**Apply integration and use audio copy** keeps the selected tracks and their
audio for rules and export, adds the chosen metadata to the workspace, and
sets aside the other copies. Undo restores all the tags, artwork and the copy
selection together. The original purchases stay unchanged.

## Grouping albums

FlacFlow groups tracks by their source folders when you open a workspace, keeping disc subfolders
together. If a folder contains several albums, open *By album › More › Group workspace albums…*
and choose *Album tags within each original folder*. Select *Preview* to see the proposed groups and
expand a group to review its tracks. Select *Apply* when the grouping is right.

FlacFlow compares the current `ALBUM` and `ALBUMARTIST` tags. It uses `ARTIST` when the album
artist is missing and the track artists agree. Compilations stay together when their
track artists differ. Complete MusicBrainz release IDs can separate editions with identical
names. When tags are ambiguous, the preview shows which folders need review and keeps
their existing groups within each original folder.

Choose *Original folders* to restore the folder groups. Both choices apply across the
workspace and leave the source files untouched. Use *Undo* or *Redo* to switch between the
previous and applied grouping. Export the changed groups again before archiving or deleting
their source files through Cleanup.

## Review across albums

Choose *Review* alongside *By album* and *All tracks* to see what needs your attention across the workspace. The tab count combines blocks and decisions. Inside the tab, blocks come first, followed by decisions, with related findings grouped by type. Each row links to its album and offers the same actions as the album's *To review* strip. A fix updates the count and can be undone from the Workspace header. Use *Keep as is* to dismiss a decision, then *Album info › Kept as is* to restore it.

Optional cover and international-title suggestions appear in their own section below. Review reflects the current rules state for each album. If rules are pending, run *Apply rules…* to see findings from those checks.

Choose *Start guided review* to work through open findings in list order. Use *Previous finding* or *Next finding*, or press `K` or `J` while the Review tab is active. The shortcuts pause while you type or have a dialog open. A one-click fix offers *… and continue* when another finding follows. It advances after the fix succeeds. If you open an album to make a correction, returning to the Workspace resumes at the same finding or the next open one. Choose *Back to the list* to end guided review.

For disc totals, inconsistent values of the same tag, or formatting findings on the same tag, use *Preview … corrections* when several albums have that finding. The preview shows the proposed values and how many tracks each change affects. Select the albums you want to correct and confirm. One *Undo* reverses the batch. If a selected album changes after previewing, refresh the preview and make your selection again.

## The album page

### Header

In **By album**, the main action resumes a saved draft first. Select albums to narrow the queue. The menu next to that action lets you pick an album or preview rules separately. To work on one specific album, use its row action or open its title.

The album header keeps purchase details, history, **Album info** and export together. **Guided review** distinguishes fields the rules can fill from gaps that still need your attention. Suggestions expand below the summary. Use the arrow beside **Normalize album** to open a particular step or preview rules for the entire album. A separate rules run reads confirmed workspace values and has its own Undo.

**Manual editing** keeps the grid visible. Look for **Advanced tools** in the grid toolbar. To run rules on specific tracks, select them and use the selection toolbar. The guided review always covers the whole album.

### Normalize album

Select **Normalize album**. When the effective provider or shared rules would change the album, **Prepare album** shows a local simulation before identification. Inspect additions, replacements, deletions and artwork. Check disc totals carefully for partial purchases. Clear **Include rules in the draft** to work from the existing values. A suggested profile stays unassigned. Direct shortcuts to individual steps start from the workspace for new drafts. Saved drafts remember their choice.

If the rules would remove release details, recording or store IDs, or alternate names, choose **Keep these tags for this draft only**. Check the updated comparison. The choice follows the saved draft and leaves your global settings unchanged. A future standalone rules run can still remove these fields. To keep them across albums, open **Settings › Workspace › Tags › Keep tags by group**, select the fields and check any manual lists in **Rules**.

The guide checks local aliases such as `CATNO` and `UPC` before cleanup. You can review suggestions for missing fields such as `CATALOGNUMBER` and `BARCODE` even when a rule removes the source tag. Only suggestions you accept are applied.

In **Edition and release**, FlacFlow compares UPC and EAN codes after removing spaces and hyphens. A leading zero on a 12-digit UPC gives the equivalent 13-digit EAN. **Verified** means the codes agree and pass the check digit test. **Conflicting values** means the codes differ. **Invalid checksum** means the check digit fails, even if both sources agree. **Invalid format** flags malformed codes and all-zero placeholders. FlacFlow skips invalid codes for matching and leaves the digits unchanged. Check the rules preview to see which tags your settings will keep.

You move forward through the four review steps in order using **Next**. Any step you have already visited stays clickable in the sidebar—and in the dropdown next to **Normalize album** when a draft is saved—so you can jump back to adjust earlier choices without skipping unseen steps. Switching the edition in *Identification* resets later steps so you review the new edition's names and cover again. Returning to preparation and switching the starting values asks before resetting dependent edits. Closing without saving or applying leaves the workspace unchanged.

1. **Identification** compares the purchase with catalog editions. Search by metadata or paste a supported release link, adjust edition country preferences, and compare tracklists, durations, dates and identifiers. For matching disc and track numbers, the default tolerance is ±5% of the local duration (adjustable in online settings); when only duration is available, the limit stays at 2 seconds. Select *Use local metadata* or *Search online*, then choose *Next*. When an online edition has name differences, the preparation dialog lets you pick how to apply them before entering *Names*:
   - **Pair original and international** (recommended whenever local files and the chosen edition use different scripts, including Latin purchases matched against Japanese, Korean or Chinese editions).
   - **Style and missing only** (recommended for single-script albums: applies verified spelling or punctuation fixes and fills empty fields while leaving substantive differences untouched).
   - **Use edition names** or **Fill missing only**.
2. **Names** brings **Artists**, **Album** and **Tracks** into a single table with inline editing and source selectors:
   - On single-script albums, FlacFlow shows a compact four-column layout (*In file*, *Final value*, *Status / Action*) without international columns. Turn on *Graphic variants (_INTL)* in the toolbar if you want to record a separate spelling anyway.
   - When multiple scripts, non-Latin characters or stored `*_INTL` / `*_ORIGINAL` tags are present, FlacFlow opens the bilingual layout (*Original name*, swap `⇄`, *International variant*, *In exported file*, *Status / Action*). The export column mirrors your enabled export profiles live so you can see whether exported files use the international name as primary and keep the original in `*_ORIGINAL`.
   - Use the **Rule** selector in any section header (*Artists*, *Album*, *Tracks*) to keep *Same as album* or override that section alone. Open **Boundaries** on an artist credit to split collaborations or preserve band names without losing per-artist international variants.
   - If you choose an edition’s **Artist** or **Album Artist**, **Boundaries** uses the name shown in the row. Choose **File** to start from the original tag. In **Artist boundaries**, select the marks that separate people. If the separator is missing, choose **Split on a specific separator**. **Join names with** highlights the detected separator or fills **Custom** with the exact text. Mixed separators stay intact until you choose a common format. For example, keep `&` selected between two artists and choose the comma to write `RADWIMPS, Kazuma Jinnouchi`. Check **Affected tracks** before confirming. **Manual names** lets you reorder artists or change individual joins. Standard punctuation gets conventional spacing unless you select **Keep spacing exactly as typed**.
   - Check **International preview** before confirming a collaboration. It reuses unambiguous spellings from the album, including selected solo variants. Enter missing names here or choose **Use original**. If you leave one blank, the credit stays in **To check**. **Same as original** means the export uses the original spelling without a duplicate international tag.
   - Under **International names**, enter a spelling once for a solo artist and their confirmed collaborations. Check the track count to see where the spelling applies. The credit rows show each collaboration in its own order. Select a linked name to edit its spelling. If only some credits have a translation, **Use in all matching credits** fills the rest. Artists with conflicting IDs or spellings stay separate.
   - Duration or version warnings never apply automatically: choose *Use edition* or *Keep current* per row or in bulk. If an album has non-Latin names with no international variant yet, use *Search sibling editions* to look beyond the selected release on demand.
3. **Data and cover** combines release fields from your active tag schema (`DATE`, `ORIGINALDATE`, `LABEL`, `CATALOGNUMBER`, `BARCODE`, `GENRE`, disc and track totals) with the front cover selector. Only fields configured in your schema appear here. `DATE` follows your precision setting; `ORIGINALDATE` keeps its own precision. Cover search runs only on request, and an expired draft cover can be prepared again or replaced with the current artwork.
4. **Summary** opens on Workspace. Compare shared fields, inspect individual tracks and switch between destination previews. The preview shows what each export profile would write. Switching views does not edit the profile or the draft.

FlacFlow skips ambiguous track matches, conflicting recording IDs and track order conflicts. It also skips replacements that would flatten multiple tag values, break confirmed credit boundaries or discard an existing translation. Use **Boundaries** for custom artist splits; confirmed credit edits take precedence over edition suggestions until you reset the credit. Section **Undo** reverses the latest change in the current step, including mode switches, swaps and manual edits.

### Choose album genres

In **Data and cover**, use **Album genres** when `GENRE` is required or recommended in the tag schema. You can enter a genre locally or choose **Find genres**. The search sends the displayed album artist and title to the services you select. It uses the starting tags for this draft, including any rules you chose. A recognized edition suffix is omitted from the search. If tracks disagree about the album or artist, check the workspace tags first.

- MusicBrainz supplies genres from a matching release group and, when there is a single matching release, that release.
- Discogs supplies styles and broader genres. It needs a Discogs token.
- Last.fm uses the installation’s API key to fetch popular album tags. Choose it separately each time you open the step. It sends no plays. The guide filters the results against known genres, other results and preferred library spellings.

Each result names its sources. The guide favors specific styles and agreement across services. **Genre search preferences** controls the first results and whether to use the spelling most common in your library. The browser remembers those preferences. **Show all genres** reveals additional results. Search again to refresh the list after changing sources. Existing selections stay in the draft.

No genre starts selected. **Add to each track’s genres** keeps individual track values and skips equivalent spellings. **Replace all genres on every track** applies the same list to the whole album. To keep the starting genres, clear the genre choices. A saved draft retains your selections. If a catalog offer expires, clear it and repeat the search to review current results.

The edition in **Identification** remains the reference for titles and artists. International names can come from another language version. Changing the edition keeps independent genre choices. Changing the starting rules resets the draft after confirmation. **Summary** lists the genre sources, cover choice and sources by field. Check the per-track comparison before applying. One Undo reverses the combined change.

### Save and resume

**Save draft** stores the decisions for this album in the workspace. Reopen Normalize album to resume. Changing the edition clears dependent catalog choices and artwork after confirmation. A changed workspace can make a draft obsolete. Review the affected tracks and recover manual corrections and rejections on unchanged fields when the saved information allows it, or discard the draft. Changing rule definitions or export profiles refreshes the previews on reopening. Changing the assigned provider can require review. Use **Advanced tools → Open a step** to reach a specific step in the same draft.

### Separate the edition from the album title

When every track has the same album title and no edition, **Data and cover** can suggest
a trailing edition name. For *LUX (Complete Works)*, choose **Separate edition from album title**
to set `ALBUM=LUX` and `EDITION=Complete Works` together. To keep the full title and add only
the edition, use the `EDITION` field instead. Both choices start unchecked. Check the preview
before confirming. A single Undo restores the previous values.

The guide checks trailing parentheses, square brackets and a dash surrounded by spaces.
Examples include *Expanded Edition*, *Complete Works*, *Tour Edition* and *Director’s Cut*.
A title like *Complete Works* on its own stays intact. The guide skips the paired change
when the schema excludes album editing, an edition was removed, sources disagree or another
album name edit is selected. It leaves original and international title tags intact.

Under **Settings → Albums and tags → Tags**, enter additional edition names one per line.
These names affect normalization suggestions. They do not regroup existing library folders.
Once confirmed, the stored tags work in Library and in export profiles that include edition suffixes.

Open *Album info* and expand *Track coverage* to compare local counts with original and current totals per disc. Totals computed from local files alone cannot confirm a complete purchase. A partial purchase can be kept as is. The check lists up to ten missing positions and leaves ambiguous numbering for review. It does not expect bonus tracks from other editions.

If every track has the same recognized `QOBUZ_ALBUM_RELEASE_TAGS` value, **Edition and release** suggests a label. The guide reads this field before cleanup, so you can keep `EDITION` even if your rules remove the store tag.

| Release tag | Suggested `EDITION` |
| --- | --- |
| `deluxe` | Deluxe Edition |
| `expanded` | Expanded Edition |
| `super-deluxe` | Super Deluxe Edition |
| `anniversary` | Anniversary Edition |
| `remastered` | Remastered |

Check the suggestion to use it, edit it or leave it unchecked. If recognized values disagree with each other, the title or an edition alias, the guide shows the sources and leaves the proposal empty. An existing or deliberately removed `EDITION` takes precedence. Unknown flags alone produce no suggestion.

FlacFlow can read selected Qobuz fields from the original tags even after rules filter them. Check the album UPC, label, original date and disc count in the local suggestions. Each track ISRC applies to that track alone. A conflict stays visible and a removed standard tag stays removed. Album info compares the catalog track count and durations with local files. A catalog total covers the whole album and never supplies a per-disc track total.

Expand *Edition and release* to enter a label or choose *Set as Standard Edition*. An empty tag means the edition is unknown. A choice changes the workspace only after you confirm the preview.

FlacFlow can propose a local copy from an alias such as `CATNO` to `CATALOGNUMBER`. Check the source beside each value and select the proposals you want. The original alias stays in place. Conflicting or incomplete values need review. The schema must keep the destination tag. Choosing *Keep* alone does not enable online completion.

**Apply to workspace** confirms the edition and selected changes together. One Undo restores the previous state. Run **Export** separately when you are ready to create files. The individual review tools and bulk operations remain available.

After applying, **Next album** skips albums you already normalized in this workspace.
It follows the order of the list or selection you started from and wraps around once.
Albums with a saved draft stay in the list. When none remain, the button takes you back
to the workspace. You can still open any album manually. Undoing the only confirmation
puts the album back in the list. Older reviews may appear again if their history does
not say whether you used the guide.

When preparation is included, the summary compares the original workspace with the combined result. Explicit edits take precedence over the simulated rules. Confirmation applies both in a single undoable operation. When rules are excluded, you can inspect their possible effects separately and preview them after confirmation.

In a rules preview, compare before and after values. Expand grouped changes to see the affected files. Filters only change what you see. **Apply** covers the full preview, including hidden rows. Cancel and change the selection to change the scope.

### To review

Under the header a strip lists what the album asks of you, in one list: blocks (red) and decisions (amber) first, then suggestions (labelled *· suggestion*). The header *TO REVIEW (n)* counts only blocks and decisions; suggestions are never counted. At most three lines are shown, then *+N more*. *hide* collapses the strip to one summary line (*show* brings it back; the choice is remembered for you, not per album), and selecting tracks in the grid collapses it too. The green *Required tags complete* badge means the required fields are filled in. The export preview checks the file names and destinations separately. If rules are pending, the strip shows *Rules not applied*.

Dismissing: findings have *Keep as is*, suggestions have *Not needed* (the same mechanism: nothing is written to the files). The look-up of the international titles stays inline: it expands under its line.

### Album info

*ⓘ Album info* opens a popover with the facts of the album, as plain rows: integrity, analysis with a *Spectrogram* link, levels (DR, true peak), cover, source format and conversion notes, destination check, path, the notes (with their actions and *Keep as is*) and what you kept (*Kept as is (n)*, each with *Restore*). Positive states ("intact", "CD consistent", "embedded") are never badges, and one fact appears in one place.

## Status of an album

One `AlbumStatus` summarises an album in three densities (the *To review* strip of the album page, the *Status* column of the Workspace list with a
popover, the rows of the Export page). The list and the Export page show a single pill, the worst of three tiers: *Ready to export* (green), *N to decide*
(amber) or *Blocked: 1 corrupt track* (red), plus *Rules not applied* (blue) while the rules would still change the
album's tags (what it would fix is not counted yet); the album page has no pill, the strip carries the tier. Everything the album tells you is a finding with a tier; only *block* and
*decision* findings are action items; notes never count. In the album list and on
the Export page the pill is a button: it opens the same items, plus *Open the album*.

Each finding can have one action:

- a one-click fix that changes the tags in one undoable change: *Unify to “X”* (when another value is nearly as frequent, it is offered as an extra button),
  *Set DISCTOTAL to n*, *Crop to a square*;
- *Fill DATE →* (a missing tag), which focuses that field of the side panel: an album field (see [Side panel](#side-panel)) in the panel's album mode, any other tag with every track of the album selected;
- a review that opens the review panel, such as *Find a better cover…*.

A required tag that is missing is one kind of finding ("Missing tag: TRACKNUMBER", blocking for the track number, a decision for the others),
whether it comes from the album summary or from the check of the rules. A disc total above the discs present (`DISCTOTAL=2` on a one-disc album) is a decision
shown even before the rules are applied (see [Quality checks](quality.md#disc-total-larger-than-the-discs-present)).

### Keep as is

Decisions and notes have a *Keep as is* button: you have seen the finding and want it left alone. It stops counting (the pill, the
*N to decide* of the Export page) and blocks nothing; no file or tag changes. Blocks, such as a corrupt file or a missing track number, cannot be kept.
Kept findings are listed under *Album info › Kept as is (n)*, each with *Restore*. Nothing is remembered once the workspace is closed or
cleaned up: the next time you open the folder, everything is shown again.

### Review panel

Online fill, validation, international titles and cover search share a draft over the album page. Switching sections keeps your selections. Choosing an edition for comparison is provisional. Save just the identity to reuse it later or apply the identity and selected changes together. Review the export preview before applying. Undo restores the previous decision and values together. Click outside the dialog or press Esc to return to the grid. A finding in Workspace or Export can take you directly to the dialog, for example `#/album/<id>?review=cover`. The available reviews are cover search, [international titles](#international-titles) and online fill.

### Tag coverage and online fill

1. Open a workspace and choose **Tools › Tag coverage**. Each row shows how many albums have the tag on all, some or none of their tracks. **Show albums** filters the workspace.
2. Choose **Fill from online** for one tag or **Fill all missing tags from online** to search across albums. Review the proposed values, source and edition before applying any changes.
3. For one album, use the command palette to open online fill. To compare existing values too, choose **⋯ › Check against online databases**. Check the track list and edition before accepting a suggested replacement.
4. Use **Guided review** to step through findings with J and K. The workspace holds the edits until you export. You can undo them from the edit history.

In *Identification*, open the arrow next to *Search online* to change [edition preferences](settings.md) or enter an advanced search before contacting a catalog. The panel closes when a search starts. Reopen it with the same arrow to check the countries configured for each catalog, even when it finds no matching editions. iTunes skips Worldwide (XW) and Europe (XE).

Saving preferences updates the shared settings and keeps your current results. Under *Online editions*, you can compare a match with your purchase or compare two editions when several are available. *Refresh suggestions* uses your latest saved preferences and the current advanced search fields. Clear all fields and click *Refresh suggestions* to search again using the purchase metadata.

With iTunes enabled, you can search by album title alone or add the artist. When two stores return the same Apple ID with equally strong matches, the first store in your preferences wins. A stronger match can take precedence. An Apple album link requests the store in the URL. If you limit searches to configured countries, that store must be on your list.

*Show all matching editions* reveals the other candidates already returned by that lookup.

On demand, catalog searches may send album and artist names, track count, barcode, catalogue number, label, provider IDs or a recording identifier such as ISRC. Source links are parsed locally for supported identifiers. No audio is uploaded by this search. Check the match reasons, track positions and durations. A recording can appear on many releases. Edition-specific values come from the selected edition only. Check the source, year, country and catalogue number shown beside each field when available. A release artist ID belongs to `MUSICBRAINZ_ALBUMARTISTID`. It never populates the individual track artist ID.

The album list shows the artist, year, tracks, format ("from ALAC") and *N unexported changes* under the album name; the
provider evidence ("why suggested") is the tooltip of the provider select.

## Tag grid

If you edit a TITLE cell in two tabs, the first save takes effect. When the second tab tries to save a different title, FlacFlow shows the updated value and asks you to review it. Edit the cell again to replace that value.

The tag grid is a spreadsheet-style editor, per album or over *All tracks*. It has in-cell editing, multiple selection with a side panel (`‹different values›`), column menus, tools (renumber, tags from filename, upper/lower case, totals), covers, album merge and track moves. Editable columns show a small pencil in their header, and an editable cell shows a text cursor and an outline when you hover it. A cell that differs from the file has a 3 px indigo bar on its left edge, and its tooltip says *From the file: <original>*. An empty required cell is amber and shows *+ Add* on hover. A hint bar under the grid explains how to edit (double-click or Enter, several rows at once in the panel, ⌘Z); dismiss it with ✕ and bring it back from *⋯ › How to edit*.

### Covers

The side panel's cover area has *Upload*, *Choose from folder…*, *Crop* and *Find a better cover…*. The last one searches Cover Art Archive via MusicBrainz
(the server makes the requests, sending `User-Agent: FlacFlow/<version> ( https://github.com/gianlucameloni/flacflow )`) and applies the cover you pick to the whole album
as one change you can undo. See [Quality](quality.md#find-a-better-cover).

The search prepares eight full-size images at a time, with up to three downloads in parallel. Each card becomes selectable as soon as its original has been downloaded and checked. *Show more covers* and *Other results* request additional images. You can retry an individual failure or keep the current cover. Comparing and applying use the same verified file. If it expires or changes, repeat the search and confirm your choice again.

Prepared images are temporary and private to your workspace. Closing the workspace clears the cache. Only applying the selection adds a permanent picture to your workspace. The original music files stay untouched.

### Toolbar and selection bar

In **All tracks**, select tracks from a single album to open its detail page. **Review** groups the issues that need attention across albums. While rules are pending, a separate list shows the fields that preparation would leave blank. Open the guide from that list. These gaps do not count as additional decisions until rules have run.

- In **By album**, the selection limits the guided queue, the rules preview and the export shortcut. The export page lets you inspect the selection before writing files.
- Keep filtering, columns and editing close to the grid. Use **Advanced tools** for less frequent operations. In **Columns**, temporarily show all populated tags and restore your column layout afterwards.

  In *All tracks*, **Album: all ▾** limits the grid to one album and **Show: All ▾** narrows it down: *All (n)*, *Modified (n)* (tracks with at least one changed tag), *Missing required (n)* (a track without one of ALBUMARTIST, ALBUM, DATE, DISCTOTAL, TRACKTOTAL, the tags the *check required* rule checks), *Integrity problems (n)* and *Suspects (n)* (the last two turn their column on while they are active). An option with no tracks is disabled. The choice lasts for the session: it survives the switch to *By album* and back, and is reset when the workspace changes. With grouping on, each album header shows its cover, name, artist and track count, the status pill (click it for the items to fix, like in *By album*) and the suggestion badges; the ▾/▸ chevron collapses the album, and its checkbox selects the album's tracks: when the selection is exactly all the tracks of one album, the side panel switches to *album mode* and writes the album fields to that album only.
- **Advanced tools → Transform tags**: renumber, tags from file name, change case, compute totals, *Find and replace…* and *Set a value…* (these two are also in each column menu). In the album list the track actions apply to all the tracks of the picked albums, or to all the tracks of the workspace when no album is picked.
- **Advanced tools** also groups profile configuration, analysis and integrity, organization, lyrics and editor preferences. On an album, **Open a step** distinguishes guided steps from independent reviews.
- Select rows for shortcuts to transform tags, move tracks and preview rules for that selection. Check the hidden count when filtering or collapsing groups. **Visible only** drops hidden rows from the selection. In **By album** you can assign a provider to selected albums. Esc clears the selection.

### Columns

- In a new grouped *All tracks* layout, *Path* follows *TITLE* so you can see the track title sooner. Saved layouts retain their column order.
- Use the arrow keys to navigate cells. Tab and Shift+Tab move between columns and let you leave the grid at its edges. Outside a text field, `/` focuses the filter even with tracks selected. In a text field it inserts a slash.
- The selection column and the first identity column (Album / File) stay fixed when scrolling horizontally.
- The grid always has the columns of the required tags. The empty cells are highlighted, and the disc columns are hidden while the album has a single disc.
- The *Integrity* and *Spectral analysis* columns are off by default (the *Integrity problems* and *Suspects* options of *Show* in the *All tracks* view turn their column on while they are active). The *File* cell shows an icon for a track that is corrupt, whose check failed, or whose analysis is suspect. Turn the columns on from *Columns*.
- Saved layouts keep what you customised (columns hidden or turned on, order, widths). Only the new defaults apply to everything else.

### Resizing columns

Every column header has a drag handle on its right edge: drag to resize, double-click to fit the widest visible value, or focus it and use the arrow keys (Enter fits the content). New columns start as wide as their header needs. The widths are remembered separately for *By album* and *All tracks*. *Columns › Reset widths* restores the defaults.

### Side panel

Use *Edit* on the right of the toolbar to toggle the side panel. From 1280 px it opens inline by default and remembers your preference. On narrower screens it opens as a drawer when you explicitly select tracks, for example with a checkbox. *⋯ › Open the panel on selection* overrides that default. Clicking a cell lets you work in the grid, and starting an in-cell edit closes the drawer. `E` puts the cursor in the panel's first field when no grid cell is active. With an active cell, typing a letter starts editing the cell. The side panel always lists the required tags and highlights empty ones.

With **nothing selected** on the album page the panel is in *album mode* (*Album · all n tracks*): the album-level fields (by default `ALBUM, ALBUMARTIST, DATE, GENRE, DISCTOTAL, LABEL, COMPILATION`; see [Settings › Workspace › Album fields](settings.md)), written to every track of the album with the same *different values* logic as a selection of all the tracks, then the cover (for the whole album), *Add tag*, and a footer: *Select one or more tracks to edit TITLE, ARTIST, numbers…* and *Customize fields…*, which opens that setting. A required field that is empty is highlighted and a field with an open *missing tag* finding says so inline (*DATE ⚠ missing on 4 tracks*); *Fill DATE →* in the *To review* strip puts the cursor in it. With **tracks selected** the panel shows *Track fields* first (TITLE, ARTIST, TRACKNUMBER, DISCNUMBER, lyrics, other tags), then a collapsed *Album fields (shared) · n*, *Add tag*, the stream and the covers. In the *All tracks* view the panel is in album mode when the selection is all the tracks of one album (for example from the checkbox of its group header); with any other selection it shows the single list of fields.

### Genre suggestions

When a GENRE value differs in case, spaces or hyphens from a spelling in your local Library, the side panel offers the spelling used by the most indexed albums. The button shows the change, how many selected tracks it affects and how many albums use that spelling. Each indexed album counts once per spelling, regardless of its track count. Refresh Library folders after editing their files to update the counts.

Choose the suggestion to update just the matching values in the workspace. Other genres on those tracks stay intact. One *Undo* reverses the correction. A new genre raises no warning. For repeatable corrections across imports, configure [Standardise genres](rules.md#standardise-genres).

### Multi-value tags, merges and paste

- Multi-value tags are displayed and typed as `a; b` (separator `; `). A value that contains
  `; ` (or leading/trailing spaces) cannot pass through this text form: the cell then opens a
  list editor (one field per value); the same editor is in the context menu and in the side panel.
  Empty values are never saved: an empty commit removes the tag.
- Albums emptied by a merge / move are hidden, not deleted (undo brings them
  back).
- Paste: each pasted cell is a single value (it is not split on `; `). One value across several selected rows fills them all; N values run from top to bottom
  over the selected rows (or from the active row if one is selected).

## Lyrics

*Fetch lyrics…* (an entry of the *⋯* menu, in every Workspace view) looks up the lyrics of your tracks on
[LRCLIB](https://lrclib.net), a free service that needs no account. It is an action you start: it is not one of the rules, because
rules stay deterministic and never use the network. The computer running FlacFlow needs internet access; the only things sent are
artist, title, album and duration of each track, and a `User-Agent` with the program name and version.

- **Scope.** The whole workspace, the album you are in (or the selected albums in the album list), or the selected tracks. The narrowest one is preselected.
- **Replace existing lyrics.** Off by default: FlacFlow skips tracks with existing `LYRICS` or `SYNCEDLYRICS`, checking again before saving. When it is on, the lyrics found replace
  `LYRICS` and `SYNCEDLYRICS` (an old synced text is removed if the new match has none).
- **How a track is matched.** FlacFlow asks LRCLIB for the exact match (artist, title, album, duration). If there is none, it searches by title and artist and takes the
  result whose duration is within 2 seconds of the track, preferring one with synced lyrics, then the same album.
- **What is stored.** `LYRICS` holds the plain text (when LRCLIB only has synced lyrics, it is the synced text without the `[mm:ss.xx]` stamps) and `SYNCEDLYRICS` the
  timestamped text, when there is one. Instrumental tracks get no tags. Both tags are long text: the side panel edits them in a text box, and the grid truncates them in the cell.
- **Progress and result.** The requests are sent one at a time, to be polite to a free service; the job bar shows the progress and *Stop*. At the end a message
  gives the summary (found, synced, instrumental, not found, errors, skipped). What was found is written as one change, "Lyrics from LRCLIB (N tracks)", so a single
  *Undo* removes it all. If you stop the job, what it had found up to that point is still stored.
- **Export.** `LYRICS` is written to the files as before. `SYNCEDLYRICS` is never written as a tag: with the *Write .lrc files* option of each destination
  (on by default) it becomes a `<track file name>.lrc` next to the track, see [Export](export.md#lyrics-lrc-files).

The seeded `tag_whitelist` keeps `LYRICS` and `SYNCEDLYRICS` (see [Rules](rules.md)).

## Multiple artists

A comma can separate two artists or belong to one band. An amber outline marks
albums with ambiguous credits. Select *Credits to review* under the album title
to open *Normalize* for that album. The *Names* step shows the credits to check.
Preview the changes alongside the other tags before applying them.

The *Review* tab lists the affected albums. To make one decision for every matching
credit in the workspace, choose *Review credits across albums*. Check the affected
tracks before confirming. You can undo the change.

For `Kazuma Jinnouchi, RADWIMPS`, select the comma and confirm the two names.
For `Earth, Wind & Fire`, choose *Keep as one artist*. If the file already lists
the artists separately, FlacFlow can recognise them without asking.

Choose [how each destination writes the names](export.md#multiple-artists) in its export profile.

## International titles

Names in the original script (Japanese, Korean, Chinese) are hard to read in a player or a folder listing that does not show them. A note on the album, *Titles in original script*,
appears when the artist, album artist, album or a title of an album has Han, Hiragana, Katakana or Hangul characters and no international value yet. It is only a note: nothing is
changed unless you look it up (the *Look up* button of the *Suggestions* row) and choose.

- **Edition spellings.** To save an alternate spelling in a separate tag, open *International titles* from *Advanced tools*. This also works for albums written entirely in Latin script.
- **What is stored.** The originals stay where they are. The international value of `ARTIST`, `ALBUMARTIST`, `ALBUM` and `TITLE` goes in a separate tag next to it:
  `ARTIST_INTL`, `ALBUMARTIST_INTL`, `ALBUM_INTL`, `TITLE_INTL` (a multi-value `ARTIST` gets its `ARTIST_INTL` value by value, in the same order). Applying the choices is one change,
  "International titles from … (N tags)", so one *Undo* takes it all back. When you reorder or remove artists, FlacFlow keeps alternatives matched to unambiguous original names. The seeded `tag_whitelist` keeps them (an update adds them to the
  whitelists you already have). Each [export profile](export.md#international-titles) controls which tags reach your files.
- **Separate artists.** When you confirm a credit with an international spelling, *Summary* shows
  `ARTISTS_INTL` alongside `ARTISTS` and `ALBUMARTISTS_INTL` alongside `ALBUMARTISTS` wherever the corresponding list exists.
  Each list keeps its own order. For example, if the album credits list `RADWIMPS` first and `陣内一真` second,
  the international list contains `RADWIMPS` and `Kazuma Jinnouchi` as separate values.
  A track can list the same two artists in reverse order. If every name stays the same, FlacFlow skips the extra list.
- **Where the names come from.** FlacFlow looks up artist names, aliases and track lists on MusicBrainz. If you have configured a Discogs token, it also checks Discogs.
  For tracks in Japanese, Chinese or Korean, FlacFlow looks for the same recording on another edition of the album. An official release may use a Latin spelling or an English translation.
  A community tracklist can supply another spelling even when no such edition was sold. Review these suggestions before choosing one.
  FlacFlow suggests distinct names in Latin script. Numeric titles and mixed Greek and Latin stage names remain available for manual review.
- **Which one is preselected.** You can choose a release yourself. Otherwise, check the suggested names before applying them. A romanized community tracklist may be preselected when you set a preference for transliteration. Review the selected rows before applying them. Only applying a choice writes it to the workspace.
- **Privacy.** With the temporary iTunes metadata option enabled, searches also send album and artist details to Apple (`itunes.apple.com`). The standard requests go to MusicBrainz (`musicbrainz.org`) and, with a token, Discogs (`api.discogs.com`). They carry the artist, album and title text and the
  number of tracks, and a `User-Agent` with the program name and version. Nothing is sent when a workspace is opened, by the rules or by anything but opening the review; a result already asked for
  is remembered until FlacFlow restarts. MusicBrainz is asked at most once per second and Discogs at most 60 times per minute.
- **Discogs token (optional).** Create a personal access token in your Discogs account (Settings › Developers) and paste it in *Settings › Workspace › Online metadata*. The field is write-only (it
  only says *set* or *not set*) and the token is not part of the settings file. The `FLACFLOW_DISCOGS_TOKEN` environment variable does the same and wins over the field.

### Suggestions

Notes that offer something you can act on (international titles, a better cover) appear in the *To review* strip after the items to decide, labelled *· suggestion*. They are still notes: they do not count in *TO REVIEW (n)*, the status pill or *N to decide*, and *Not needed* moves them to *Album info › Kept as is*.

- **Resolve in one place.** Use **Normalize album** above the strip to work through international titles, missing fields and cover updates in the same guided flow and single undoable confirmation.
- **In the album lists.** In *Workspace › By album* and on the Export page, a small icon next to the status pill (*文A* for international titles, an image for cover) shows an open suggestion. Clicking it opens the album's normalization guide. It disappears once the suggestion is resolved or dismissed.

### The review panel for international titles

The suggestion *Titles in original script* has the inline *Look up* and the *Review…* button; it opens the review panel (`#/album/<id>?review=intl_titles`), which is wider than the cover panel. The lookup runs when the panel opens
and takes a few seconds (MusicBrainz is asked at most once per second), so the panel shows *Looking the names up…* first. From top to bottom:

- **Matched release.** The review shows the source, title, artist, year, track count and coverage of international names. When release dates differ, matching artist credits and a complete set of matching track positions and durations can still confirm the names.
  Open *Change release* to choose another edition or repeat the search with a different artist name. A source that failed is a small note; without a Discogs token the panel says *Discogs not configured (Settings › Workspace › Online metadata)* with a link.

- **Artist credits.** Choose *Individual artists* and mark the separators between people. Leave a comma inside a band name unmarked. Enter `Kazuma Jinnouchi` once for `陣内一真` to use it across this album, including solo tracks and collaborations. With the default format, `陣内一真, RADWIMPS` becomes `陣内一真 (Kazuma Jinnouchi), RADWIMPS`. Choose *Original* with *Alternative* in the destination profile to keep the original credit in `ARTIST` and write `Kazuma Jinnouchi, RADWIMPS` in `ARTIST_INTL`. Use *Whole credits* to edit a credit as one name.

- **Review names.** Each row shows the original name, the provider’s suggestion and the international name in your workspace.
  Choose *Use* to copy a suggestion, select an alternative or type a name yourself. Check the status before applying a change.
  *Preview* shows what each destination would write. Unticked rows use the saved name.
  Each profile and format has its own row for the main tag and the separate `_ORIGINAL` and `_INTL` tags, with omitted tags marked. Expand *Formats off by default* to see destinations you can select manually in Export. Latin-only fields with a spelling suggestion or saved variant remain visible.
- **What is preselected.** Only rows with a certain suggestion (full confidence, see above). A row with candidates of low confidence only is shown unticked with a note; a row that already has a stored international value
  shows it and stays unticked until you change it. *Accept all recommended* ticks the certain rows again, *Clear selection* unticks all.
- **Apply selected (n).** Saves the ticked rows as one undoable change (a toast with *Undo*). The panel closes after saving. The button is disabled while an export runs, and the server refuses the change
  then too. Esc or *Close* closes the panel.
- **Keep original titles.** Dismisses the note like *Keep as is* (it moves to *Album info › Kept as is*, nothing is written). When nothing was found the panel says *No international titles found (MusicBrainz)*, offers the same
  button, and you can still type the names by hand.

In the side panel, a small chip *International title available* appears next to TITLE, ALBUM, ARTIST and ALBUMARTIST when the album has the open note and that field has text in the original script and no international value;
it opens the review. A field that has an international value shows it below the field (*International: Your Name.*) with an *Edit* link to the review. The `*_INTL` tags are normal columns of the grid as soon as a track has one,
and can be edited like any tag. When a destination in the selected profile keeps the original
in a separate tag, a read-only column such as `TITLE_ORIGINAL ↗` previews that value. Hover over the
heading to see which destinations use it. A column without the arrow holds a tag already in the
workspace. You can hide either column from the Columns menu.

On the Export page, when the workspace has international values and a selected destination uses *Original* with *None* (MP3, for example), a line says so and points to *Edit profiles*.

## Listening in the browser

A *Play* button in each row of the tag grid (next to the file or album name), in the side panel when one track is
selected and in the spectrogram dialog plays the track in the browser (FLAC is served as is, with HTTP range requests, so seeking
is immediate; a converted WAV, AIFF, ALAC or DSD source plays its staged FLAC). A slim player bar appears at the bottom of
the page with play/pause, the position (a slider with the time), the title and album, previous / next track within the
album and *Close*. The colored part of the slider shows elapsed time in the player bar, track details and spectrum view. There is a single player: starting another track replaces the current one, a track that ends moves to the next
one of the album, and playback continues while you move between Workspace, Export, Tools and Settings. Workspace playback stops when you close or change the workspace. `Space` toggles play/pause while the player is open and the focus is not in a field or on a button.
In the spectrogram dialog a vertical cursor follows the playback; click the image to jump to that point (and keep playing).

### Signal path

Select the track title in the player bar, then choose *Signal path*. The panel shows the playable workspace or Library format and the Web Audio engine’s sample rate. For an export preview, it also shows the encoder and the format sent to the browser. The browser does not report the final hardware sample rate or processing.

The panel shows the applied ReplayGain, the current EQ mode and preamp, and playback volume. While it is open, *Sampled output peak* holds the highest sample it has read after Web Audio processing. *Estimated output peak* combines a known source peak with the current gains and flags clipping risk at full scale. Short transients and intersample peaks can exceed the estimate. *Observed headroom* is the distance from the highest sampled value to full scale. Use *Reset peak* to start observing a new passage. A change in sample rate between the playback stream and Web Audio appears as *Sample rate conversion*.

### Equalizer

In Library or Workspace, open *Equalizer* from the player bar. Choose a preset and switch on *Enable equalizer* to hear it. Use *Original* and *Equalized* to switch at the current position. This quick check leaves the levels as they are. Leaving the tab restores the usual EQ setting.

In *EQ response*, choose *Filters* to see the combined bands, *With preamp* to include the overall gain or *Overlay* to see both. The numbered handles show individual band settings. Move the pointer across the curve or use the frequency slider to read both gains in dB. The display choice leaves playback unchanged.

With Web Audio active, choose *Live spectrum* or *Curve and spectrum* under *EQ display*. The dashed line shows the EQ input and the solid line shows the processed signal, including the preamp. You can preview the filters even while listening to the original. The spectrum shows frequency levels before the volume control. It corrects for the [Web Audio FFT window](https://www.w3.org/TR/webaudio-1.0/#fft-windowing-and-smoothing-over-time) and shows the strongest bin in each display interval. Smoothing averages power across the selected fraction of an octave. Use *Freeze* to inspect a moment. Under *Analyzer settings* you can change the refresh interval, FFT size, averaging time and smoothing, or hold the peaks. The analyzer runs while its panel is visible and audio is playing.

Drag a numbered point to adjust frequency and gain. With a point focused, use Left and Right to move by a semitone or Up and Down to change gain by 0.5 dB. Open *Filter settings* for exact values, filter type and individual band resets. A higher Q narrows a peak filter. You can add up to 12 bands. *Reset changes* restores the starting curve and preamp.

If the graph suggests a lower preamp, reduce it to leave room for boosts. Adjust listening volume at the bottom of the panel. You can explore *Spectrogram* and *Signal path* without losing edits. To keep a setup, give it a name and choose *Save preset*. Saved presets appear in [Settings › Library › Equalizer](settings.md#eq-presets) on every browser connected to this installation. EQ starts off when you reload the app and applies only during playback.

After editing a saved preset, choose *Save changes* to update it. To keep both versions, enter a different name and choose *Save as new*. Built-in presets can only be copied.

Choose *Import EQ file* to [review a JSON, TXT or PEQ profile](settings.md#eq-presets).
While a track plays, choose *Listen with this preset* or use *Compare A/B* to test it against the original before saving. *Back to preview* keeps the name you typed. Closing the preview restores
your previous sound. *Load into editor with EQ off* lets you adjust the bands before
switching on the EQ. Saving a preset leaves your audio files untouched.

### Comparing by ear

Open *A/B & ABX* in the player, or choose *Compare A/B* in *Equalizer* or *Now playing*. The track keeps playing if it was playing. *Start* remembers where you opened the tab. Choose *Use current position* to move it to the point you hear now. Near the end of the track the passage shortens to fit, with a minimum of half a second.

A plays the original by default. Choose a built-in or saved preset in *Reference A* to compare two settings on the same passage. Stop the loop to change A. B previews the current bands and preamp even with EQ off. Choose *Enable EQ* only if you want to apply those settings to normal playback too. With a flat curve and zero preamp, both versions sound the same. Choose *Edit EQ* to change the curve.

Set the start, length and level matching, then choose *Start A/B loop*. The player pauses the track and repeats up to ten seconds. The highlighted button and the line below it show which version you hear. Switching versions keeps your place. *Pause loop* holds that position. *Stop loop*, changing tabs or closing the dialog restores the previous playback state.

Use *Previous passage* and *Next passage* to move by one loop. Before you start, these only adjust the selection. With the comparison focused, A and B switch versions, Space pauses or resumes the loop and the arrow keys change passages. During a blind test, X plays the sample. Escape ends the test first.

For mono and stereo, *Level matching* defaults to integrated loudness (LUFS). FlacFlow measures the passage and attenuates the louder version. Choose *RMS* to match average signal levels or *Off* to hear the original difference. Multichannel audio defaults to RMS. All modes leave headroom for sample peaks. Very quiet passages may be too quiet to match. End an ABX test before changing modes. The loop uses the player’s volume setting and skips ReplayGain. The level readout separates the correction for each side from the shared protection for sample peaks. The estimated result includes both adjustments before the player volume control. RMS matching shows RMS levels in dBFS.

Choose 10, 16 or 20 trials before you start ABX. Listen to A and B, then switch to X and identify which one it matches. FlacFlow independently chooses A or B for X in each trial and shows your score after the last answer. The percentage estimates how often independent random guesses would achieve at least that score in one session of the chosen length. Repeating the test and keeping only the best score changes those odds. The score cannot tell you which sound you prefer. Passages are between half a second and ten seconds long. High sample rates and multichannel audio can shorten the maximum to fit the memory limit.

### Following dynamics

Open *Spectrogram* and select *Dynamics*. For mono or stereo, choose the original signal or the enabled EQ. This control only selects what to measure. The measurements use the decoded audio before player volume and ReplayGain. Check the time range first. Large files use a moving window, so the integrated value and estimated true peak can change as you play.

The solid line follows momentary loudness over 400 ms. The dashed line covers three seconds. Both update in 100 ms steps. Click the plot or move the slider to seek. Short passages can lack complete windows. The histogram counts overlapping momentary windows from −70 LUFS upwards. The two outer bins include the tails.

Channel peaks cover the current 100 ms block. The true peak estimate uses fourfold interpolation over the displayed interval. The browser may have resampled the source, so this estimate can differ from the file measurements in the album report. No tags or audio files change.

### Comparing spectrograms

With EQ off, open *Spectrogram* to see the original track, even before you start playback.
Choose *Enable EQ* to open the equalizer. Turn it on and select *Spectrogram* again to see all three plots.
With EQ on, choose *Compare spectrograms* in the player bar. The browser remembers which view you choose.

- **EQ comparison** opens by default. The equalized plot uses blue for cuts and amber for boosts.
  The third plot shows the change in level at each time and frequency. Gray means no change.
  Color saturates at ±6 dB. Black marks original levels below −80 dBFS or EQ levels at or below
  the −96 dBFS floor. The curves below compare mean power over the visible columns.
  By default the graphs exclude preamp gain so you can see what the filters do. Clear
  *Exclude preamp* to include it. For example, a +4 dB boost with a −6 dB preamp gives a net −2 dB.
- **Absolute** shows the original, EQ with preamp and residual on one scale from −96 to 0 dBFS.
- **Contrast** shows the same signals over a shared 48 dB range based on the original.
  A display slope of +3 dB per octave around 1 kHz makes quiet high frequencies easier to see.

Move the pointer or press the arrow keys on a plot to inspect all signals together. The readout
shows actual levels, the net change and the contribution of the filters. Click or tap to seek.
During playback, changing *Time zoom* starts the view at the current playback position.
Near the end of the track or analysis window, the view shifts back just enough to fill the plots.
When paused, zoom centres on the point you inspected or the middle of the visible interval.
Use the adjacent slider to move all plots together. Zoom leaves playback and the FFT unchanged.

The listening buttons switch signals at the current position. *Residual* plays the equalized samples
minus the aligned original samples at a reduced level for headroom. It includes phase changes.
View settings never affect playback. Closing the comparison restores the usual EQ setting.

The browser shows the whole track when it fits in memory. For larger tracks, the three plots follow
playback together. As the cursor approaches the right edge, the player prepares the next section
and keeps the current plots visible until it’s ready. Seeking outside the displayed section loads
the new position automatically. Choose *Analyze around playhead* to center the view yourself.
Temporary export previews that exceed the memory limit are unavailable for comparison. Analyzing and
auditioning the audio leave the files on disk intact.

Open the information button next to any spectrogram to see its analysis settings. The single-track
spectrogram uses a separate FFmpeg analysis with a linear frequency axis and its own color scale.
[FFmpeg showspectrumpic documentation](https://ffmpeg.org/ffmpeg-filters.html#showspectrumpic)

### Repeating a passage

Open *A–B repeat* in the player bar. Move to the start of the passage and choose *Set A here*, then move to the end and choose *Set B here*. The points must be at least half a second apart. Select *Repeat passage* to return to A. During playback the player returns there each time it reaches B, so you can change EQ or follow the lyrics over the same passage.

Choose *Stop A–B repeat* in the player bar to keep playing past B. Seeking outside the passage also stops the repeat and keeps the markers. Playing another track or closing the player clears both markers.

### Lyrics

Open *Lyrics* from the player bar. Plain lyrics appear as text. Timed lyrics highlight the current line and scroll as the track plays. Select a line to seek to its timestamp, or turn off *Follow playback* to read ahead.

The player reads the working tags for workspace tracks. For Library tracks it uses any matching `.lrc` file or lyrics embedded in the indexed audio file.

## Providers and the common rules

A provider stands for a store and has its rules: an ordered list (possibly empty).
The *Common* rules run *after* the provider's (if *Use common rules (after these)* is on)
and for albums with no provider. *Apply rules…* runs each album with its effective provider: the assigned one, else the
suggested one, else (or when you pick *none* in the dialog) only the common rules. Rules work only on the overlay tags: the output file names are decided
by the export templates.

## Provider detection

Each provider has editable hints (Settings › Workspace › Rules › the provider › *Recognition clues*):

- typical tags: the tag name (empty = any tag) and a regex on the value, for example `COMMENT` ~ `bandcamp\.com`;
- regexes on the file names (without extension), on the album path and on the ZIP name.

Each hint contributes a score from 0 to 1, and hints combine as independent probabilities
(`1 - product of (1 - contribution)`). A tag present in all files is worth 0.8 (proportional to the share of files that have it),
file names are worth 0.5 (the provider's *Tags from path* rules, tags from path, count too), and the folder path and the ZIP name 0.4 each.
File names alone never suffice for automatic assignment, because patterns like `01 - Title` are shared by several stores.

When a workspace loads, each album gets its provider automatically if the score reaches the threshold (default 0.7)
and beats the runner-up by at least the margin (default 0.2). Two equal providers are never assigned. Threshold and margin
are changed in Settings › Workspace › *Provider recognition*. If the values are not met, the provider stays a suggestion
to confirm. The reason is shown on the album (for example “tag COMMENT: bandcamp.com”), for both assigned and suggested providers.
On the provider page, *Test on the current workspace* shows, for each open album, the score and whether with those hints
(even unsaved ones) the provider would be assigned, only suggested, or beaten by another.

The initial hints are editable: Bandcamp has `COMMENT` ~ `bandcamp\.com` and the ZIP name `Artist - Album.zip`; OTOTOY has the file names
`1_01_...` and any tag containing “ototoy”; HDtracks and Qobuz only have any tag containing the store name.
On existing installations, migration 0020 converts the old hints and fills in those of the default providers that were left empty.

## See also

[Rules](rules.md), [Quality checks](quality.md), [Export](export.md).

## Compare online editions

In an online tag review, choose *Compare with an online edition*. The left column shows your
workspace album. The right column shows the online edition you’re previewing. Check the track
order and durations, then compare the barcode, label, publisher and catalogue number. You can
preview the current match or try another edition without changing the album. *Cancel* takes you
back to the review. *Use this edition* selects the source for the review. Only *Apply selected*
writes the tags you checked.

When the search returns at least two releases, choose *Compare two online editions* to see them
side by side. For example, compare a Japanese digital release on MusicBrainz with a US vinyl
pressing on Discogs. Each list disables the release selected on the other side. Check disc and track positions and any unmatched rows, especially around bonus tracks.
Choose *Use first edition* or *Use second edition* to review tags from that release, or
*Cancel* to keep your current selection.

After choosing an edition, review the selected source's proposed fields. The preview shows missing and existing values on separate rows. Tick each change you want to apply, then select *Apply selected*. FlacFlow writes the checked changes in one undoable edit and asks you to refresh if the selected tags changed after the preview.

In the edition review, `DATE` is the release date of the edition you chose. `ORIGINALDATE` is the date of the first release and appears only when the chosen source supplies it separately. The two dates are reviewed and applied independently.
