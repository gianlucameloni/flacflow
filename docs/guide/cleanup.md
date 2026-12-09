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
| *Archive originals* | The source folders are moved, unmodified, to the archive folder (see [Archiving originals](#archiving-originals)); preselected if the archive is configured, or when it was the last choice |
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
  run view and in Tools › Export history (*Archived originals*).

## See also

[Automatic mode](automation.md#automatic-mode), [Deploy](deploy.md#volumes).
