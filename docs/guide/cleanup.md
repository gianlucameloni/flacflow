# Cleanup

The cleanup modes after an export and the archiving of original purchases.

## Choosing a mode

In the cleanup you choose between *Remove from workspace* (the source files stay), *Archive originals* (moves them, unmodified, to the archive folder) or *Delete sources and remove* (double confirmation with the number of files). The last choice other than *Delete* is preselected next time. For a clean run of a recognised provider whose automatic mode is off, the cleanup step offers to enable it ("This purchase could have run automatically"). After the cleanup you land on the Workspace, whose empty state lists the next purchases.

## Workspace cleanup

After the export, *Clean up workspace…* acts only on albums that were exported successfully and verified.
There are three modes:

| Mode | Effect |
|---|---|
| *Remove from workspace* | The source files stay where they are; exported albums are removed from the workspace |
| *Archive originals* | The source folders are moved, unmodified, to the archive (by [archive rules](#archive-rules) and the choices of the run, see [Archiving originals](#archiving-originals)); preselected if the archive is configured, or when it was the last choice |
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

## Archiving originals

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
  configured (in *Clean up workspace…* the option is disabled with a link to the settings, unless archive rules exist).
  The settings file includes it; imported on an installation where it cannot be used, it becomes empty,
  with a warning (like the base folders). It is the **default** destination: the one used by every album that no archive rule matches.
- What *Archive originals* does: for eligible albums (the same rules as *Delete*: exported and
  verified, not modified after the export) it moves the whole source folder, or only the exported files if
  other tracks remain in the folder, to `<destination>/<path of the album folder from the chosen starting point>`
  (see [Archive rules](#archive-rules)). By default the path is kept **from the source root**:
  `Qobuz/Artist/Album` in the source becomes `<archive>/Qobuz/Artist/Album`.
  It does not follow symbolic links, re-checks the overlap right before writing and never overwrites unless you choose so for the files that exist already (see [Existing files](#existing-files-and-folders)).
  On the same disk it is a single move; across different disks it copies,
  verifies (size and sha256 of the audio files) and only then deletes the source: if anything fails the
  copy is undone and the source stays where it was. A ZIP source is archived as a single file, at the same
  path (the ZIP's own path from the starting point).
- Empty folders: folders left empty in the source are removed walking up to the workspace folder, which is excluded.
  A top-level folder of the source (such as `Qobuz/`), the source root and the parent of a ZIP always stay, even when empty.
  The exception is a workspace folder that is itself the folder of an archived album (the purchase): if it ends up empty it is removed.
  A container like `Acquisti` stays.
- History: every move is recorded as information (original path → archive path, date,
  run). Nothing reads it back: an archive opened later as a source is a source like any other.
  *Forget* and the history retention delete these entries too.
- The cleanup report lists every move (from → to), the files left in the source, replaced or renamed (with the reason and counts), the albums removed from the workspace without moving, and any failures with the reason, in the
  run view and in Tools › Export history (*Archived originals*).

### Behaviour change: the path is kept from the source root

Until now the archived path was relative to the **workspace folder**: opening `Acquisti` and archiving
`Acquisti/OTOTOY/Night` gave `<archive>/OTOTOY/Night`. The default is now the path relative to the **source root**
(`<archive>/Acquisti/OTOTOY/Night`), whatever folder the workspace was opened on, so the same purchase lands in the same place
however it was opened. This also applies to the automatic mode. To get the old shape for a provider, use an archive rule that keeps the path from the rule's folder.

### Archive rules

A rule sends the originals found in one folder of the source (a provider, for example `Qobuz`) to a folder of its own.
Rules are in Settings › General › *Archive of originals* › *Archive rules*, each with:

| Field | Meaning |
|---|---|
| Source folder | A folder of the source, relative to the source root (picked with the source folder browser), e.g. `Qobuz` |
| Archive folder | A folder inside the archive roots (picked with the archive browser); the same checks as the archive folder apply |
| Keep the path from | `source_root`, `rule_folder` or `album` (below) |

*Keep the path from* decides how much of the album folder's path is kept below the destination. For
`Qobuz/Artist/Album` with a rule on `Qobuz`:

| Starting point | Result under the rule's folder |
|---|---|
| The source root (default) | `Qobuz/Artist/Album` |
| The rule's folder | `Artist/Album` |
| The album folder only | `Album` |

Matching: the path of the album folder relative to the source root is compared with the rules' source folders, by path segments and
case-sensitive like the filesystem (`Qobuz` does not match `QobuzX`). The longest matching source folder wins; an album that matches no rule goes to the archive folder, keeping the path from the source root.
Files that lie directly in the starting point, or a rule folder that is the album itself, keep the album folder's name, so an album never loses its folder.

Rules are configuration: they are part of the settings file (and of the automatic backup). On import, a rule whose destination cannot be used on the installation is dropped with a warning.

### Choices for each run

*Clean up workspace…* › *Archive originals* shows a preview before anything is moved:

- The albums are grouped by the rule that matches them (or the default). For each group: the albums, the destination (preselected from the rule, editable for this run with the archive folder browser), the starting point of the path and an example of the resulting path.
- *Do not move* (per group): those albums are only removed from the workspace and their source files are not touched.
- Files that already exist at their destination path are listed as conflicts, with one policy for the whole run (see below).

If the files or the settings change between the preview and the run (a new file in the destination, a changed rule), the run is refused and the preview is refreshed.

### Existing files and folders

A destination folder that already exists is **not** a conflict: the files are moved into it ("merge", like a logical `mv`) and what is there is left alone.
Only a file that exists at the same destination path is a conflict. The policy, chosen once for the whole run:

| Policy | Effect |
|---|---|
| *Keep both* (default) | The file moved in gets a ` (2)` suffix (` (3)`, …); nothing is replaced |
| *Skip* | The file stays in the source and so does its album folder (the folder is not removed while it holds files); the track stays in the workspace |
| *Overwrite* | Needs an explicit confirmation. The file is written under a temporary name in the destination folder and renamed over the old one, so it is never seen half written. A destination that is a folder or a symbolic link is never replaced: that file is skipped |

The automatic mode uses the rules and their destinations and always *Keep both*: it never overwrites unattended.

## See also

[Automatic mode](automation.md#automatic-mode), [Deploy](deploy.md#volumes).
