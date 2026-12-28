# Cleanup

The cleanup modes after an export and the archiving of original purchases.

## The Cleanup page

When the badge says *Cleanup pending*, choose *Workspace* in the navigation
bar or command menu to return to Cleanup. To correct a tag, choose
*Edit albums and tags*. If you changed an album after export or still have
albums to export, *Workspace* opens *Albums and tags*.

While the tab stays open, you can leave Cleanup and return to the same export
without repeating completed checks. FlacFlow remembers your choices and
asks for fresh confirmation before deletion or overwriting. After an external
file change, choose *Run checks again*. A new export, a workspace change
or a change to the archive settings requires a fresh preview. FlacFlow checks
the files again before acting on the originals.


Cleanup is step 3 and has its own page (`#/cleanup`), reached from the *Cleanup* step or from *Continue to cleanup* in the export report. It is available once an export of the workspace has finished successfully; with a workspace but nothing to clean it explains why and links to Export, with no workspace it goes back to the Workspace. The old address `#/export?step=cleanup` redirects here. From top to bottom:

1. *What happens to the sources*: the three modes as cards.
2. *Albums*: a table with one row per album (name, source folder relative to the source root, number of files, status). With more than 10 albums a filter box appears. The source cards show any missing or changed copies and loss of audio quality that block deletion. The *Not eligible* section lists other exclusions.
3. *Archive* (only for *Archive originals*): one card per group of albums (an archive rule, or the default). The header of a card shows the group name, the number of albums and files, the destination (with *Browse…*) and *Keep the path from*. Below it, a table with one row per album: *Album*, *From* (the path in the source), *To* (the full destination path), *Files* and *Conflicts* (in red when not zero). With several groups, or more than 10 albums, the groups start collapsed. A conflict list (expandable) and the policy for existing files follow.
4. A footer that stays on screen: a summary ("N albums, M files → K destinations; X conflicts, policy …"), the button for the chosen mode and *Back to export*.

Deleting asks for a final confirmation in a small dialog (type the number of files after reviewing the eligible albums). *Overwrite* as the policy for existing files asks for a separate confirmation.

### Missing metadata after a retry

Before you delete originals, Cleanup checks both newly written FLACs and
copies reused after a retry. If you removed an entire tag in the workspace
before export, a verified copy can omit it. Archive the originals if you
want to keep that tag. A missing field that was still in the workspace,
fewer values for a retained field or a missing original picture will block
deletion even if the export passed verification.

Open *Details* in the album row to see which file triggered the warning. In
*Archive originals*, expand *Affected albums* in the warning instead. Older
retries may only record that a copy was reused. Choose *Run checks again* to
check the files on disk without repeating the export. If the warning remains,
keep or archive the originals to preserve their metadata.

### Progress

You can close the tab or lock your phone during the checks. Reopen Cleanup in
the same browser to see progress or retrieve the result. On another device,
choose Cleanup in [Recent checks](tools.md#recent-checks). Review the archive
choices again before moving files. The server keeps up to 20
Export and Cleanup previews across restarts. The default period is 24 hours
from completion. Use *Run checks again* for a fresh
review. FlacFlow checks the files again before changing them.

While FlacFlow prepares the preview, the progress bar shows the current check and
its count when available. Choose *Stop* to cancel the preview without moving any
files. *Retry* starts a new preview. The final file count includes any excluded
versions you select and the extra files in those folders.

Changing an archive destination or selecting another version updates the plan.
For up to 15 minutes, FlacFlow can reuse checksums from the initial preview for
files whose identity, size and timestamps still match. The checks before moving,
copying or deleting files run independently of this cache.

The cleanup runs as a background job: pressing the button checks everything that can refuse it (confirmations, the preview token, the eligibility) and, if all is well, starts it at once. In place of the footer you see a progress bar (albums), the phase (preparing, moving, copying and verifying across disks, deleting, removing empty folders), the album being processed and the file counts; each row of the albums table gets a status (waiting, in progress, done, not moved, failed). The jobs bar shows it on every page, and reloading the page during or after the run brings the progress or the report back. During the background verification that precedes deletion, you can select *Stop*. Once files start moving or deletion starts, the job runs to completion. While it runs the workspace cannot be closed and no export, folder check or *Apply structure* can start. When it ends the page shows the report and *Continue* lands on the Workspace.

## Choosing a mode

On the page you choose between *Keep originals* (the source files stay), *Archive originals* (moves or copies them, unmodified, to the archive folder) or *Delete sources and remove* (double confirmation with the number of files). The last choice other than *Delete* is preselected next time. For a clean run of a recognised provider whose automatic mode is off, the page offers to enable it ("This purchase could have run automatically"). After the cleanup you see the report and, with *Continue*, land on the Workspace, whose empty state lists the next purchases.

## What the confirmation covers

Before deleting an album, FlacFlow compares the source audio files with the SHA-256 fingerprints recorded during export. Changing a file and restoring its timestamp still blocks deletion. If an older export has no source fingerprints, export again before deleting. You can always leave the originals on disk.

The confirmation covers the files in the preview, including booklets and artwork in folders handled as a whole. If another program replaces a PDF while the confirmation is open, review the updated list and confirm again. Pause programs that write to the same folders while Cleanup runs.

API clients must send the preview’s `delete_token` alongside `confirm_count` for deletion. For archiving, send the token from the archive preview with the chosen destinations.

## Workspace cleanup

Cleanup acts on albums that qualify after export. In *Archive originals*, you can also choose
to [archive an excluded version](#archive-only-for-excluded-versions).
There are three modes:

| Mode | Effect |
|---|---|
| *Keep originals* | The originals stay in place. Fully exported, unchanged purchases appear in [Processed](automation.md#new-purchases). |
| *Archive originals* | Move or copy the originals to the [archive](#archiving-originals). Both options remove successfully archived albums from the workspace. |
| *Delete sources and remove* | Permanent deletion, with a second confirmation by typing the number of files |

(The *Processed* folder and the *Move* mode no longer exist. An imported settings file
that still contains `processed_dir` is accepted, but the entry is ignored with a warning
in the preview.)

Safety rules:

- Albums with forced tracks (a corrupt source exported on request) can be left or archived
  (moving destroys nothing), but not deleted: *Delete sources and remove* does not apply to them,
  and the page explains why.
- A file counts as exported only if it was written and verified by that export (*written* is enough
  only if verification was off for that destination in that run; *verification failed* never
  counts, and blocks the album even for *Keep originals*). Files *skipped* because they were already
  present at the destination count only for FLAC, and only if the existing FLAC has the same audio MD5
  (STREAMINFO, non-null) as the source.
  After a retry, Cleanup checks reused copies against their recorded SHA-256 fingerprints. This applies across multiple retries.
  An unchanged copy keeps its earlier result, even if the source FLAC has no audio MD5.
  If you turned verification off for a destination, its copies still count as written. A lossless original still needs a full-quality copy.
  If a copy is missing, has changed or lacks a fingerprint, check the destination. You can select *Archive originals* and explicitly include albums with unverified skipped files, even when this applies to every album.
  They can also be removed from the workspace. They cannot be deleted.
- If tags, covers, album grouping or the source file were modified after the export,
  the album is blocked for *Delete sources and remove* (“modified after the export: export again”); *Keep originals*
  remains available. When it would discard unexported edits to tags, covers or album grouping, the preview lists the affected albums. Export the edits first, or confirm that those albums’ edits may be discarded. Cleanup checks the list again before it forgets the tracks.
- Before permanent deletion, FlacFlow checks every requested audio copy against its recorded SHA-256.
  A skipped FLAC must match the original audio, including a decoded PCM comparison.
  Restore missing or changed files, or export again with verification enabled.
  Select *Stop* during the background verification to leave the originals untouched.
  The deletion itself cannot be stopped once it starts.
- Each lossless source needs a verified copy that preserves the full audio. When a mixed album
  leaves only an MP3 copy of a FLAC, deletion is blocked for that album. There is no override.
  A verified ALAC or reduced-profile FLAC qualifies if the sample rate and channels are unchanged,
  bit depth is preserved or increased and the decoded samples match. A verified copy of a lossy
  source without re-encoding qualifies for that source only.
  For DSD converted to PCM and sources reduced to 24 bits, archive the original or keep it in place.
- Converted originals and ZIP purchases are checked against the hash captured during import.
  Reopen and re-export older purchases that lack this information.
- A whole-folder delete or archive requires a complete inventory, including hidden files and directories.
  Unexported audio such as `.take.flac` or `.draft/take.flac`, an unreadable directory, or a symbolic link
  limits cleanup to individual exported tracks. The remaining files stay in the source.
  Ordinary extras in an eligible whole folder (images, PDFs, cue sheets) appear by name in the preview (up to 200).
  Before deletion, FlacFlow highlights files without a byte-for-byte copy in this export. The confirmation shows
  their total, including files beyond the preview limit. Archive the folder or keep it in place to preserve them.
- A ZIP can only be deleted as a unit. Cleanup checks audio members ignored during import and rechecks the
  exported copies of members removed from the workspace by an earlier *Keep originals* in this session.
  If an audio member lacks a qualifying export, keep the ZIP or archive it intact.
- Only tracks whose files were actually deleted are forgotten by the workspace:
  if an operation fails, those tracks stay.

## Archiving originals

Archiving keeps purchases as they arrived, separate from the processed FLACs/MP3s.

- Archive roots: a dedicated volume mounted on `/archive` (e.g. `/mnt/user/Music/Originali:/archive`) is used by
  itself; `FLACFLOW_ARCHIVE_ROOTS` (comma-separated container paths) overrides it for other paths or several roots.
  None by default.
  At startup they are created if missing and checked (writable, no overlaps): `/api/config` and
  Settings › Cleanup › Originals archive show their status. An archive root cannot overlap `/source`,
  `/config` or the export roots (and vice versa).
- Archive folder: Settings › Cleanup › *Originals archive*, with the same folder browser as the
  exports (*New folder…* included); with a single archive root the picker opens on it, and *Remove* clears the folder. It must be inside a root and outside the source,
  configuration, workspace and export base folders, and cannot contain them: the check compares paths
  and also device/inode (the same folder mounted twice under different names). With exactly one archive root and nothing ever chosen, that root is the archive folder; *Clear* (an
  explicit empty value) turns archiving off. Empty = archiving not
  configured (on the Cleanup page the option is disabled with a link to the settings, unless archive rules exist).
  The settings file includes it; imported on an installation where it cannot be used, it becomes empty,
  with a warning (like the base folders). It is the **default** destination: the one used by every album that no archive rule matches.
- What *Archive originals* does: for eligible albums (exported and verified, without later edits,
  including eligible forced tracks) it moves or copies the whole source folder, or only the exported files if
  other tracks remain in the folder, to `<destination>/<path of the album folder from the chosen starting point>`
  (see [Archive rules](#archive-rules)). By default the path is kept **from the source root**:
  `Qobuz/Artist/Album` in the source becomes `<archive>/Qobuz/Artist/Album`.
  It does not follow symbolic links, re-checks the overlap right before writing and never overwrites unless you choose so for the files that exist already (see [Existing files](#existing-files-and-folders)).
  When moving between folders on the same disk, FlacFlow can rename the folder. To move across disks, it copies,
  verifies (size and SHA-256 of every file) and only then deletes the source: if anything fails the
  copy is undone and the source stays where it was. A ZIP source is archived as a single file, at the same
  path (the ZIP's own path from the starting point).
- Empty folders: after the moves (or the deletion), the folders left empty in the source are removed walking up
  to the top-level folder of the source, which is excluded. The workspace folder goes too when it ends up empty, and so
  do the folders above it: opening `HDtracks/Funeral For a Friend` (or the album folder below it) and archiving it leaves
  `HDtracks/` and nothing else. A top-level folder of the source (`Qobuz/`, `HDtracks/`, `Acquisti/`), the source root
  and the parent of a ZIP always stay, even when empty. Only empty folders are removed: anything still inside keeps the
  folder. When the workspace folder is itself an album folder whose tracks were all exported, it is archived (or
  deleted) as a whole, cover and extra files included, like any other album folder.
- History: each move or copy is recorded as information (original path → archive path, date,
  run). Nothing reads it back: an archive opened later as a source is a source like any other.
  *Forget* and the history retention delete these entries too.
- The cleanup report lists each move or copy (from → to), the files left in the source, replaced or renamed (with the reason and counts), the albums removed from the workspace without moving, and any failures with the reason, in the
  run view and in Tools › Export history (*Archived originals*).

### Archive only for excluded versions

After exporting a version, open Cleanup and choose *Archive originals*. Under *Excluded versions*,
select *Archive only* for each purchase you want to archive. Review its original folder and destination
in the archive preview before starting the cleanup. The report and *Archived originals* in Export
history mark those purchases as *Archive only*.

The option requires an excluded version with its own complete source folder and a matching
version that was fully exported in the current run. FlacFlow checks that the exported audio is still
readable. Shared folders, ZIP and CUE workspaces, and folders with links or untracked audio stay
under their existing cleanup rules.

The same archive rules apply. FlacFlow moves or copies each selected folder as it is on disk, including
artwork and other files. Excluded versions stay in the source unless you select them here. The
choice is manual and applies only to archiving. If you choose *Overwrite*, confirm it before starting.

### Behaviour change: the path is kept from the source root

Until now the archived path was relative to the **workspace folder**: opening `Acquisti` and archiving
`Acquisti/OTOTOY/Night` gave `<archive>/OTOTOY/Night`. The default is now the path relative to the **source root**
(`<archive>/Acquisti/OTOTOY/Night`), whatever folder the workspace was opened on, so the same purchase lands in the same place
however it was opened. This also applies to the automatic mode. To get the old shape for a provider, use an archive rule that keeps the path from the rule's folder.

If two albums would use the same archive folder, choose distinct destinations or keep more of
the source path. Cleanup blocks the collision even with *Overwrite*. A path through a symbolic
link is also refused.

### Archive rules

A rule sends the originals found in one folder of the source (a provider, for example `Qobuz`) to a folder of its own.
Rules are in Settings › Cleanup › *Originals archive* › *Archive rules*, each with:

| Field | Meaning |
|---|---|
| Source folder | A folder of the source, relative to the source root (picked with the source folder browser), e.g. `Qobuz` |
| Archive folder | A folder inside the archive roots (picked with the archive browser); the same checks as the archive folder apply |
| Keep the path from | Which part of the original path is recreated in the destination (below) |

*Keep the path from* decides how much of the album folder's path is kept below the destination. The options are written as the result they give, with the real source and destination of the rule: for a rule on `Qobuz` with destination `/archive/Qobuz` and an album `Qobuz/Artist/Album`:

| Option | Result | Example |
|---|---|---|
| *Whole path from the source root* | the destination, then the whole path | `/archive/Qobuz/Qobuz/Artist/Album` |
| *Path inside the rule folder* (the default for new rules) | the destination, then what is below the rule's folder | `/archive/Qobuz/Artist/Album` |
| *From the artist folder* | the album and the folder directly above it | `/archive/Qobuz/Artist/Album` |
| *Album folder only* | the destination, then the album's own folder | `/archive/Qobuz/Album` |

*From the artist folder* uses folder names without reading artist tags. For example, `Downloads/Qobuz/Artist/Album/CD1/01.flac` becomes `Artist/Album/CD1/01.flac` under the destination. For `Qobuz/Album`, it keeps `Qobuz`. An album at the source root keeps just its own folder. The same rule applies to ZIP files, so `Downloads/Artist/Album.zip` becomes `Artist/Album.zip`.

Under the choice a line explains it and an example updates as you change the source, the destination or the option (in Settings with the placeholder `Artist/Album`, on the Cleanup page with a real album of the run).

A destination that ends with the same folder name as the first folder kept (`/archive/Qobuz` with the whole path from the source root gives `/archive/Qobuz/Qobuz/...`) is flagged: the rule editor and the Cleanup page show an amber note, and on the page *Use the rule folder* fixes it for this run with one click. Rules that already exist are never changed automatically.

Matching: the path of the album folder relative to the source root is compared with the rules' source folders, by path segments and
case-sensitive like the filesystem (`Qobuz` does not match `QobuzX`). The longest matching source folder wins; an album that matches no rule goes to the archive folder, keeping the path from the source root.
Files that lie directly in the starting point, or a rule folder that is the album itself, keep the album folder's name, so an album never loses its folder.

Rules are configuration: they are part of the settings file (and of the automatic backup). On import, a rule whose destination cannot be used on the installation is dropped with a warning.

### Choices for each run

In *Cleanup › Archive originals*, choose how to archive the files for this run. The same choice applies to every group you archive. Your browser remembers it for the next manual cleanup.

- **Move** (selected on first use) transfers the originals to the archive and removes them from the source.
- **Copy** keeps the originals in the source and writes a separate copy to the archive. FlacFlow checks the size and SHA-256 hash of each copy. The next scan can find the same purchase again. For a ZIP purchase, you keep the original ZIP and get a second ZIP in the archive.

Both options remove successfully archived tracks from the workspace. If you only want to clear the workspace, choose *Keep originals* instead.

Check the preview before you start.

- The albums are grouped by the rule that matches them (or the default). For each group: the albums table (where each album comes from and its full destination), the destination (preselected from the rule, editable for this run with the archive folder browser) and the starting point of the path, with its example.
- With several groups, you can leave a group out of the archive and just remove its albums from the workspace. With one group, use *Keep originals* for the same result.
- Files that already exist at their destination path are listed as conflicts, with one policy for the whole run (see below).

If the files or the settings change between the preview and the run (a new file in the destination, a changed rule), the run is refused and the preview is refreshed.

### Existing files and folders

FlacFlow can move or copy files into an existing folder without replacing its other contents.
Only a file that exists at the same destination path is a conflict. The policy, chosen once for the whole run:

| Policy | Effect |
|---|---|
| *Keep both* (default) | The incoming file gets a ` (2)` suffix (` (3)`, …); nothing is replaced |
| *Skip* | The file stays in the source and so does its album folder (the folder is not removed while it holds files); the track stays in the workspace |
| *Overwrite* | Needs an explicit confirmation. The file is written under a temporary name in the destination folder and renamed over the old one, so it is never seen half written. A destination that is a folder or a symbolic link is never replaced: that file is skipped |

Automatic archiving moves the originals. It uses the rules and their destinations and always *Keep both*: it never overwrites unattended.

## See also

[Automatic mode](automation.md#automatic-mode), [Deploy](deploy.md#volumes).
