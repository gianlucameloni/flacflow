"""Workspace cleanup (DESIGN 3.1, 12.5, 12.7): the ONLY module allowed to modify the source tree.

After an export, albums whose every export item counts as exported can be forgotten (``keep``),
moved or copied to the archive folder unchanged (``archive``, DESIGN 12.7) or deleted (``delete``). Albums
with forced tracks (corrupt sources exported on request) can be kept or archived - moving
destroys nothing - but never deleted. ``skipped`` items (destination
already present) require an output digest bound to the planned metadata and matching audio.
Other skipped outputs require an explicit opt-in for archive and block deletion. A changed
source or overlay leaves only ``keep`` available. Forgetting unexported edits requires confirmation.

Conservative by design:

* delete reopens every requested audio copy during preview, validation and execution;
* an album folder is deleted as a whole only when *every* audio file below it belongs to a
  successfully exported track (anything else - images, PDFs, cue sheets - travels with it);
* otherwise only the exported track files are deleted and the rest is reported as left;
* nothing outside the workspace root is ever touched (checked on resolved paths before each
  operation); the workspace root itself is never removed;
* ``archive`` (DESIGN 18.6) sends each album to the destination of the archive rule it matches, keeping the
  part of its path the rule says. It never overwrites unless the user chose the *overwrite* policy for the
  run (``skip`` and ``keep_both`` with `` (2)`` are the others), merges into folders that already exist
  without touching what is there, never follows symlinks, copies + verifies (size and SHA-256 of every file) +
  deletes across devices and rolls the copy back on any failure, keeping the source. The destination
  directories are checked with the overlap guard right before writing.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import secrets
import shutil
import unicodedata
from collections import Counter
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from sqlmodel import Session, col, select

from ..db.models import (
    Album,
    ArchiveMove,
    Change,
    Changeset,
    ExportItem,
    ExportRun,
    Track,
    Workspace,
)
from ..i18n import LocalizedError, Msg, code_of, error_msg, join
from ..settings import Settings
from . import archive_rules, general, overlay, preview_results, processed, sources, zipimport
from . import cleanup_preview as preview
from .export import destinations as dst
from .export.publication import rename_exclusive
from .paths import is_inside, logical_rel, resolve_inside, split_staged_rel, to_rel
from .scan import SOURCE_EXTS
from .summary import album_summary
from .workspace import discard_session_cache

MODES = ("keep", "archive", "delete")
AUDIO_EXT = (*SOURCE_EXTS, ".aac", ".ape", ".wv", ".wma", ".alac", ".aifc", ".m4b", ".caf", ".mka", ".au", ".oga")
EXTRA_CAP = 200


class CleanupError(LocalizedError):
    pass


class ConfirmationError(CleanupError):
    pass


@dataclass
class CleanupPlan:
    album_ids: list[int]  # albums eligible (every item written/skipped)
    blocked: list[dict[str, Any]]  # albums not eligible (+ why)
    whole_folders: list[str]  # rel to source: folders handled as a unit
    files: list[str]  # rel to source: loose exported track files (partial albums)
    left: list[str]  # rel to source: audio files in touched folders that stay
    file_count: int  # every file that delete will touch (what delete confirms)
    track_count: int
    errors: list[str] = field(default_factory=list)
    track_ids: list[int] = field(default_factory=list)
    unverified: list[dict[str, Any]] = field(default_factory=list)  # skipped, not provably exported
    keep_album_ids: list[int] = field(default_factory=list)  # what "keep" forgets
    unexported_album_ids: list[int] = field(default_factory=list)  # keep would discard edits
    keep_track_ids: list[int] = field(default_factory=list)
    forced_albums: list[dict[str, Any]] = field(default_factory=list)  # keep-only (DESIGN 12.5)
    has_flac: bool = True  # the run wrote/targets a FLAC destination
    extra_files: list[str] = field(default_factory=list)  # non-FLAC files in whole folders
    extra_files_more: int = 0
    uncopied_extras: list[str] = field(default_factory=list)
    # track ids covered by each fs target (rel path -> ids), for _forget
    target_tracks: dict[str, list[int]] = field(default_factory=dict)
    # Runtime-only inventory. Recheck immediately before a whole-folder deletion.
    inventory: dict[Path, _Inventory] = field(default_factory=dict)
    # ZIP workspace (DESIGN 13.2): the ZIP is the single, indivisible target
    zip: dict[str, Any] | None = None
    archive_only_candidates: list[dict[str, Any]] = field(default_factory=list)
    archive_only_targets: dict[str, _ArchiveOnly] = field(default_factory=dict)

    def source_token(self, settings: Settings, run: ExportRun) -> str:
        # Bind the confirmation to all entries, including extras beyond the UI display cap.
        digest = hashlib.sha256()
        digest.update(json.dumps([run.id, sorted(self.album_ids), self.uncopied_extras]).encode())
        for key in sorted([*self.whole_folders, *self.files]):
            path = resolve_inside(settings.source, key)
            inv = self.inventory.get(path)
            entries = sorted(inv.identities.items()) if inv else [(path, _entry_identity(path))]
            for entry, stamp in entries:
                preview.check()
                digest.update(json.dumps([key, str(entry), stamp]).encode())
        return digest.hexdigest()

    def view(self) -> dict[str, Any]:
        return {
            "album_ids": self.album_ids,
            "unverified": self.unverified,
            "keep_album_ids": self.keep_album_ids,
            "unexported_album_ids": self.unexported_album_ids,
            "keep_album_count": len(self.keep_album_ids),
            "forced_albums": self.forced_albums,
            "delete_allowed": bool(self.album_ids),
            "has_flac": self.has_flac,
            "uncopied_extras": self.uncopied_extras[:EXTRA_CAP],
            "uncopied_count": len(self.uncopied_extras),
            "extra_files": self.extra_files,
            "extra_files_more": self.extra_files_more,
            "blocked": self.blocked,
            "whole_folders": self.whole_folders,
            "files": self.files,
            "left": self.left,
            "file_count": self.file_count,
            "track_count": self.track_count,
            "errors": self.errors,
            "zip": self.zip,
        }


@dataclass
class _Inventory:
    audio: set[Path] = field(default_factory=set)
    extras: list[Path] = field(default_factory=list)
    uncertain: set[Path] = field(default_factory=set)
    directories: list[Path] = field(default_factory=list)
    identities: dict[Path, tuple[int, ...]] = field(default_factory=dict)


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _inventory(folder: Path) -> _Inventory:
    """Inspect hidden entries too. Links, special files and unreadable entries rule out a whole-folder move/delete."""
    inventory = _Inventory()
    pending = [folder]
    while pending:
        directory = pending.pop()
        inventory.directories.append(directory)
        preview_results.watch(directory)
        stamp = _entry_identity(directory)
        if stamp is None:
            inventory.uncertain.add(directory)
            continue
        inventory.identities[directory] = stamp
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    preview.check()
                    path = Path(entry.path)
                    try:
                        if path.is_junction():
                            inventory.uncertain.add(path)
                        elif entry.is_dir(follow_symlinks=False):
                            pending.append(path)
                        elif not entry.is_file(follow_symlinks=False):
                            inventory.uncertain.add(path)
                        else:
                            st = entry.stat(follow_symlinks=False)
                            inventory.identities[path] = _stat_identity(st)
                            if entry.name.lower().endswith(AUDIO_EXT):
                                inventory.audio.add(path)
                            else:
                                inventory.extras.append(path)
                    except OSError:
                        inventory.uncertain.add(path)
        except OSError:
            inventory.uncertain.add(directory)
    inventory.directories.sort()
    inventory.extras.sort()
    return inventory


def _all_files(folder: Path) -> int:
    return sum(len(f) for _, _, f in os.walk(folder))


def _flac_md5(path: Path) -> int:
    """Non-zero STREAMINFO audio MD5 of a FLAC file, 0 when unknown/not a FLAC."""
    from mutagen.flac import FLAC

    try:
        return int(FLAC(path).info.md5_signature or 0)
    except Exception:  # noqa: BLE001 - not a FLAC / unreadable -> unverified
        return 0


def _verified_export(item: ExportItem) -> bool:
    return item.status == "verified" or (
        item.status == "skipped" and bool(item.output_sha256) and code_of(item.message) == "export.previously_verified"
    )


def _reused_export(item: ExportItem) -> bool:
    """Identify a prior success. The caller must also check the output against its digest."""
    if item.status != "skipped" or not item.output_sha256:
        return False
    return _verified_export(item) or (not item.verify_enabled and code_of(item.message) == "export.previously_written")


def _skipped_verified(settings: Settings, item: ExportItem, src_rel: str) -> bool:
    """A skipped item counts as exported only if the existing FLAC destination has the same audio."""
    if item.destination != "flac" or not src_rel or not item.output_sha256:
        return False  # MP3 (re-encoded) files cannot be verified
    try:
        base = Path(item.base_path) if item.base_path else settings.default_base("flac")
        dest = resolve_inside(base, item.path)
        preview_results.watch(dest)
        src = sources.resolve_source(settings, src_rel)
        if not dest.is_file() or not src.is_file():
            return False
        want = _flac_md5(src)
        return want != 0 and _flac_md5(dest) == want
    except (OSError, ValueError):
        return False


def _unchanged(settings: Settings, item: ExportItem, track: Track | None) -> bool:
    """The track's overlay and source file are the same as when the run started."""
    if track is None or item.track_digest is None or item.src_mtime_ns is None:
        return False
    if overlay.track_digest(track) != item.track_digest:
        return False
    try:
        if track.staged_path:
            original = sources.resolve_original(settings, track.rel_path)
            if (track.conversion or {}).get("original_sha256") != _checked_digest(original):
                return False
        st = sources.resolve_source(settings, track.rel_path).stat()
    except (OSError, ValueError):
        return False
    return st.st_size == item.src_size and st.st_mtime_ns == item.src_mtime_ns


def counts_as_exported(item: ExportItem) -> bool:
    """``verified`` items count; ``written`` only when verification was disabled for that
    destination in that run; ``verify_failed`` never does."""
    if item.status == "verified":
        return True
    return item.status == "written" and not item.verify_enabled


def _missing_original_metadata(src: Path, dest: Path, edited: Track | None = None) -> dict[str, dict[str, int]]:
    """A matching profile can still omit a source field or an embedded picture."""
    from mutagen.flac import FLAC

    original, copy = FLAC(src), FLAC(dest)
    fields = Counter(key.upper() for key, _ in original.tags or [])
    if edited is not None:
        # A whole field removed in the applied workspace edits is absent by design.
        # Keep checking partial losses, embedded pictures and profile omissions.
        removed = {key.upper() for key in edited.original_tags} - {key.upper() for key in edited.current_tags}
        for key in removed:
            fields.pop(key, None)
    fields.subtract(key.upper() for key, _ in copy.tags or [])
    pictures = Counter((pic.type, pic.desc, pic.data) for pic in original.pictures)
    pictures.subtract((pic.type, pic.desc, pic.data) for pic in copy.pictures)
    missing_pictures: Counter[str] = Counter()
    for (kind, _, _), count in (+pictures).items():
        missing_pictures[str(kind)] += count
    if not +fields and not missing_pictures:
        return {}
    return {"tags": dict(+fields), "pictures": dict(missing_pictures)}


def _output_issue(settings: Settings, item: ExportItem, *, deleting: bool = True, track: Track | None = None) -> Msg | None:
    """Check the current bytes at the original destination and explain any deletion block."""
    from mutagen import MutagenError

    path = Path(item.base_path) / item.path
    try:
        base = Path(item.base_path) if item.base_path else settings.default_base(item.destination)
        path = base / item.path
        dest = resolve_inside(base, item.path)
        preview_results.watch(dest)
        if dest.is_relative_to(settings.source.resolve()):
            return Msg("cleanup.output_unavailable", path=str(path))
        if not dest.is_file():
            return Msg("cleanup.output_missing", path=str(path))
        if item.output_sha256:
            if not dest.stat().st_size or _checked_digest(dest) != item.output_sha256:
                return Msg("cleanup.output_changed", path=str(path))
            if deleting and item.destination == "flac" and not (track and track.lossy):
                origin = code_of(item.message)
                verified = _verified_export(item)
                edited = track if verified and track and overlay.track_digest(track) == item.track_digest else None
                loss = _missing_original_metadata(sources.resolve_source(settings, item.src_rel), dest, edited)
                if loss:
                    reason = "cleanup.source_metadata"
                    if verified:
                        reason = "cleanup.verified_metadata"
                    elif origin in ("export.retry_untouched", "export.recovery_kept"):
                        reason = "cleanup.reused_metadata"
                    return Msg(reason, path=item.src_rel, loss=loss)
            return None
        if item.status == "skipped" and item.destination == "flac":
            return Msg("cleanup.skipped_metadata", path=str(path))
        return Msg("cleanup.output_no_digest", path=str(path))
    except (OSError, ValueError, RuntimeError, MutagenError):
        return Msg("cleanup.output_unavailable", path=str(path))


def _full_quality(settings: Settings, item: ExportItem, track: Track) -> bool:
    """Only verified, unreduced audio can justify deleting a physical original."""
    details = track.conversion or {}
    if details.get("kind") == "dsd" or details.get("note") == "bit24":
        return False
    if item.status == "verified" and (track.lossy or item.destination == "flac"):
        return True
    if item.status not in ("verified", "skipped") or track.lossy:
        return False
    return _same_pcm(settings, item)


def _same_pcm(settings: Settings, item: ExportItem) -> bool:
    from mutagen import MutagenError

    from .export.verify import VerifyCancelled, VerifyError, _decoded_pcm_hash

    if item.destination not in ("flac", "flac_lite", "opus"):
        return False
    try:
        base = Path(item.base_path) if item.base_path else settings.default_base(item.destination)
        dest = resolve_inside(base, item.path)
        preview_results.watch(dest)
        from mutagen.flac import FLAC
        from mutagen.mp4 import MP4

        src = sources.resolve_source(settings, item.src_rel)
        source = FLAC(src).info
        target = MP4(dest).info if item.destination == "opus" else FLAC(dest).info
        if item.destination == "opus" and not str(target.codec).lower().startswith("alac"):
            return False
        if (target.sample_rate != source.sample_rate or target.channels != source.channels
                or target.bits_per_sample < source.bits_per_sample):
            return False
        task = preview.current.get()
        registry, stop = (task.processes, task.stop) if task else (None, None)
        digest, size = _decoded_pcm_hash(src, registry, stop)
        return size > 0 and (digest, size) == _decoded_pcm_hash(dest, registry, stop)
    except VerifyCancelled as exc:
        raise preview.PreviewStopped from exc
    except (OSError, ValueError, VerifyError, MutagenError):
        return False


def _quality_blocks(session: Session, settings: Settings, ws: Workspace, items: list[ExportItem],
                    candidates: set[int]) -> list[dict[str, Any]]:
    by_track: dict[int, list[ExportItem]] = {}
    for item in items:
        if item.kind == "track" and item.track_id is not None and item.album_id in candidates:
            by_track.setdefault(item.track_id, []).append(item)
    blocked: dict[int, list[str]] = {}
    changed: dict[int, dict[str, Any]] = {}
    names: dict[int, str] = {}
    done = 0
    for track in session.exec(select(Track).where(Track.workspace_id == ws.id)):
        if track.id is None or track.id not in by_track:
            continue
        preview.advance("quality", done, len(by_track))
        done += 1
        rows = by_track[track.id]
        # Check once per source, even when multiple destinations were written.
        try:
            digest = _checked_digest(sources.resolve_source(settings, track.rel_path))
        except (OSError, ValueError):
            digest = ""
        if not digest or any(row.source_sha256 != digest for row in rows):
            reason = Msg("cleanup.source_unverified") if any(not row.source_sha256 for row in rows) else MODIFIED_REASON
            changed[track.album_id] = {"album_id": track.album_id, "name": rows[0].album_name,
                                       "kind": "modified", "reason": reason}
            continue
        if not any(_full_quality(settings, row, track) for row in rows):
            blocked.setdefault(track.album_id, []).append(track.rel_path)
            names[track.album_id] = rows[0].album_name
    return list(changed.values()) + [{"album_id": aid, "name": names[aid], "kind": "output_unavailable",
             "reason": Msg("cleanup.quality", path=paths[0]), "files": paths}
            for aid, paths in blocked.items() if aid not in changed]


def _unavailable_outputs(session: Session, settings: Settings, items: list[ExportItem], album_ids: set[int]) -> list[dict[str, Any]]:
    missing: dict[int, list[str]] = {}
    reasons: dict[int, Msg] = {}
    names: dict[int, str] = {}
    outputs = [i for i in items if i.kind == "track" and i.album_id is not None and i.album_id in album_ids]
    losses: dict[int, list[dict[str, Any]]] = {}
    unverified: set[int] = set()
    tracks = {t.id: t for t in session.exec(select(Track).where(col(Track.album_id).in_(album_ids)))}
    for index, item in enumerate(outputs):
        preview.advance("outputs", index, len(outputs))
        if not _verified_export(item):
            unverified.add(item.album_id)
        issue = _output_issue(settings, item, track=tracks.get(item.track_id))
        if issue is not None:
            if loss := issue.params.pop("loss", None):
                details = losses.setdefault(item.album_id, [])
                if len(details) < 20:
                    details.append({"path": issue.params["path"], **loss})
            else:
                unverified.add(item.album_id)
            reasons.setdefault(item.album_id, issue)
            missing.setdefault(item.album_id, []).append(issue.params["path"])
            names[item.album_id] = item.album_name
    return [
        {"album_id": aid, "name": names[aid], "kind": "output_unavailable",
         "reason": reasons[aid], "files": paths[:20],
         "export_verified": aid not in unverified, "metadata_losses": losses.get(aid, [])}
        for aid, paths in missing.items()
    ]


MODIFIED_REASON = Msg("cleanup.modified")


def classify_albums(
    session: Session, settings: Settings, ws: Workspace, run: ExportRun, *, archive: bool = False,
) -> tuple[list[int], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """``(ok, unverified, modified, failed)``: albums fully exported / skipped-unverified /
    changed since the run / with failed items."""
    items = session.exec(select(ExportItem).where(ExportItem.run_id == run.id)).all()
    tracks = {
        t.id: t for t in session.exec(select(Track).where(Track.workspace_id == ws.id)).all()
    }
    per_album: dict[int, list[ExportItem]] = {}
    for it in items:
        if it.album_id is not None:
            per_album.setdefault(it.album_id, []).append(it)
    ok: list[int] = []
    unverified: list[dict[str, Any]] = []
    modified: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    for index, (aid, rows) in enumerate(per_album.items()):
        preview.advance("sources", index, len(per_album))
        track_rows = [r for r in rows if r.kind == "track"]
        if not any(r.track_id in tracks for r in track_rows):
            continue  # an earlier partial cleanup already forgot this album
        name = rows[0].album_name
        bad = [r for r in rows if r.status != "skipped" and not counts_as_exported(r)]
        if bad:
            vf = sum(1 for r in bad if r.status == "verify_failed")
            reason = Msg("cleanup.not_exported_vf", n=len(bad), vf=vf) if vf else Msg("cleanup.not_exported", n=len(bad))
            failed.append({"album_id": aid, "name": name, "kind": "failed", "reason": reason})
            continue
        if any(not _unchanged(settings, r, tracks.get(r.track_id)) for r in track_rows):  # type: ignore[arg-type]
            modified.append({"album_id": aid, "name": name, "kind": "modified", "reason": MODIFIED_REASON})
            continue
        skipped = [
            r for r in track_rows
            if r.status == "skipped" and not (
                _output_issue(settings, r, deleting=False) is None
                if (archive and r.output_sha256) or _reused_export(r)
                else _skipped_verified(settings, r, r.src_rel)
            )
        ]
        if skipped:
            unverified.append(
                {"album_id": aid, "name": name,
                 "reason": Msg("cleanup.unverifiable", n=len(skipped)),
                 "files": [r.path for r in skipped][:20]}
            )
            continue
        ok.append(aid)
    return ok, unverified, modified, failed


def eligible_albums(
    session: Session, settings: Settings, ws: Workspace, run: ExportRun
) -> tuple[list[int], list[dict[str, Any]]]:
    ok, _unv, modified, failed = classify_albums(session, settings, ws, run)
    return ok, [*failed, *modified]


def _ws_root(settings: Settings, ws: Workspace) -> Path:
    """The folder the cleanup works in: the workspace folder or, for a ZIP workspace, the folder
    that holds the ZIP (the ZIP is the target, never the staging copy)."""
    if sources.has_staged_tree(ws):
        parent = ws.root_rel.rsplit("/", 1)[0] if "/" in ws.root_rel else ""
        return resolve_inside(settings.source, parent) if parent else settings.source.resolve()
    return resolve_inside(settings.source, ws.root_rel) if ws.root_rel else settings.source.resolve()


@dataclass
class _ArchiveOnly:
    album: Album
    tracks: list[Track]
    name: str
    group_id: str
    inventory: _Inventory
    snapshot: list[tuple[str, int, int, int, int, int]]

    def view(self) -> dict[str, Any]:
        return {
            "album_id": self.album.id, "folder": self.album.folder_rel, "name": self.name,
            "files": len(self.inventory.audio) + len(self.inventory.extras), "group_id": self.group_id,
        }


def _archive_only_inventory(
    source: Path, folder: Path, tracks: list[Track],
) -> tuple[_Inventory, list[tuple[str, int, int, int, int, int]]] | None:
    """Collect and fingerprint a complete, unshared purchase as it will be reviewed."""
    try:
        if folder.resolve() != folder or _is_link(folder):
            return None
        inv = _inventory(folder)
        if inv.uncertain or not inv.audio or inv.audio != {source / t.rel_path for t in tracks}:
            return None
        snapshot = []
        for path in sorted([*inv.directories, *inv.audio, *inv.extras]):
            st = path.lstat()
            snapshot.append((
                path.relative_to(source).as_posix(), st.st_dev, st.st_ino,
                st.st_mode, st.st_size, st.st_mtime_ns,
            ))
        return inv, snapshot
    except (OSError, ValueError, RuntimeError):
        return None


def _archive_only_candidates(
    session: Session, settings: Settings, ws: Workspace, run: ExportRun,
    ok: list[int], items: list[ExportItem], root: Path,
) -> dict[int, _ArchiveOnly]:
    """Find excluded purchase folders with a fully exported version in the same comparison group."""
    if ws.source_kind != "folder" or run.workspace_id != ws.id or run.status != "done" or not ok:
        return {}
    from .versions import groups, review

    by_album: dict[int, list[Track]] = {}
    for t in session.exec(select(Track).where(Track.workspace_id == ws.id).order_by(col(Track.position))):
        by_album.setdefault(t.album_id, []).append(t)
    exported_by_album: dict[int, set[tuple[int, str]]] = {}
    for item in items:
        if item.kind == "track" and item.album_id is not None and item.track_id is not None:
            exported_by_album.setdefault(item.album_id, set()).add((item.track_id, item.destination))
    confirmed = set(ok) - {it.album_id for it in items if it.forced and it.album_id is not None}
    confirmed = {
        aid for aid in confirmed
        if run.destinations and by_album.get(aid) and all(
            (t.id, dest) in exported_by_album.get(aid, set())
            for t in by_album[aid] for dest in run.destinations
        )
    }
    if not confirmed:
        return {}
    selected = set((run.recovery_inputs or {}).get("album_ids") or ())
    selected.update(it.album_id for it in items if it.album_id is not None)
    if selected.issuperset(by_album):
        return {}
    preview.advance("versions")
    version_review = review(session, ws, by_album)
    # Only an exported counterpart of a pending archive-only candidate needs proof.
    counterparts: dict[int, set[int]] = {}
    for group in groups(session, ws):
        preview.check()
        ids = set(group["album_ids"])
        for aid in ids - selected:
            for exported in ids & confirmed:
                if not version_review.keep_separate(aid, exported):
                    counterparts.setdefault(aid, set()).add(exported)
    if not counterparts:
        return {}
    needed = {aid for matches in counterparts.values() for aid in matches}
    unavailable = {b["album_id"] for b in _unavailable_outputs(session, settings, items, needed)}
    excluded = {aid for aid, matches in counterparts.items() if matches - unavailable}
    if not excluded:
        return {}

    rules = archive_rules.get_rules(session)
    source = settings.source.resolve()
    albums = session.exec(select(Album).where(Album.workspace_id == ws.id)).all()
    folders = {a.id: source / a.folder_rel for a in albums if a.id is not None and a.id in by_album}
    result: dict[int, _ArchiveOnly] = {}
    for a in sorted(albums, key=lambda a: (a.folder_rel, a.id or 0)):
        if a.id is None or a.id not in excluded or a.id not in folders:
            continue
        folder = folders[a.id]
        if not folder.is_relative_to(root) or (folder == root and not _root_movable(settings, root)):
            continue
        if any(other.is_relative_to(folder) or folder.is_relative_to(other)
               for aid, other in folders.items() if aid != a.id):
            continue
        tracks = by_album[a.id]
        state = _archive_only_inventory(source, folder, tracks)
        if state is None:
            continue
        inv, snapshot = state
        summ = album_summary(a, tracks)
        name = " — ".join(v for v in (summ["artist"], summ["name"]) if v)
        rule = archive_rules.match(rules, a.folder_rel)
        group_id = f"rule:{rule['source']}" if rule else GROUP_DEFAULT
        result[a.id] = _ArchiveOnly(a, tracks, name, group_id, inv, snapshot)
    return result


def _uncopied_extras(
    settings: Settings, items: list[ExportItem], extras: list[str], covers: dict[int, str],
) -> list[str]:
    """Only an identical file still present outside the source counts as a copy."""
    remaining = set(extras)
    for item in items:
        if item.kind == "cover" and item.album_id is not None:
            source = covers.get(item.album_id, "")
        elif item.kind == "extra":
            source = item.src_rel
        else:
            continue
        if source not in remaining or not item.output_sha256:
            continue
        if _output_issue(settings, item, deleting=False) is not None:
            continue
        try:
            if _checked_digest(resolve_inside(settings.source, source)) == item.output_sha256:
                remaining.remove(source)
        except (OSError, ValueError):
            continue
    return sorted(remaining)


def plan_cleanup(
    session: Session,
    settings: Settings,
    ws: Workspace,
    run: ExportRun,
    include_unverified: bool = False,
    mode: str = "delete",
    archive_only_album_ids: list[int] | None = None,
    review_archive_only: bool = False,
) -> CleanupPlan:
    """Plan filesystem targets for the requested mode. The primary preview shows delete targets."""
    ok, unverified, modified, failed = classify_albums(session, settings, ws, run, archive=mode == "archive")
    root = _ws_root(settings, ws)
    items = list(session.exec(select(ExportItem).where(ExportItem.run_id == run.id)).all())
    forced_rows = [item for item in items if item.forced]
    forced_ids = {r.album_id for r in forced_rows if r.album_id is not None}
    candidates = {*ok, *(u["album_id"] for u in unverified)}
    unavailable = _unavailable_outputs(session, settings, items, candidates - forced_ids) if mode == "delete" else []
    if mode == "delete":
        unavailable.extend(_quality_blocks(session, settings, ws, items,
                                           candidates - forced_ids - {row["album_id"] for row in unavailable}))
    unavailable_ids = {row["album_id"] for row in unavailable}
    fs_albums = [
        a
        for a in [*ok, *([u["album_id"] for u in unverified] if mode == "archive" and include_unverified else [])]
        if a not in unavailable_ids and (mode == "archive" or a not in forced_ids)
    ]
    plan = CleanupPlan(
        fs_albums, track_ids=[], blocked=[*failed, *modified, *unavailable], whole_folders=[], files=[], left=[],
        file_count=0, track_count=0, unverified=unverified,
        has_flac=any(i.destination == "flac" and _verified_export(i) for i in items),
    )
    archive_only_ids = set(archive_only_album_ids or ())
    if (archive_only_ids or review_archive_only) and mode == "archive":
        choices = _archive_only_candidates(session, settings, ws, run, ok, items, root)
        plan.archive_only_candidates = [a.view() for a in choices.values()]
        if not archive_only_ids <= choices.keys():
            raise CleanupError(Msg("cleanup.archive_only_unavailable"))
        plan.archive_only_targets = {
            a.album.folder_rel: a for aid, a in choices.items() if aid in archive_only_ids
        }
    names = {r.album_id: r.album_name for r in forced_rows}
    plan.forced_albums = [
        {"album_id": a, "name": names.get(a, ""),
         "reason": Msg("cleanup.forced")}
        for a in sorted(forced_ids, key=lambda x: x or 0)
        if a in candidates
    ]
    plan.keep_album_ids = [*ok, *(u["album_id"] for u in unverified), *(m["album_id"] for m in modified)]
    keep_set = set(plan.keep_album_ids)
    keep_tracks = dict(session.exec(
        select(ExportItem.track_id, ExportItem.album_id)
        .join(Track, col(Track.id) == col(ExportItem.track_id))
        .where(Track.workspace_id == ws.id, ExportItem.run_id == run.id,
               ExportItem.kind == "track", col(ExportItem.album_id).in_(keep_set))
    ).all())
    plan.keep_track_ids = list(keep_tracks)
    if mode != "archive":
        dirty_tracks = overlay.unexported_track_albums(session, ws, set(plan.keep_track_ids))
        plan.unexported_album_ids = sorted({keep_tracks[tid] for tid in dirty_tracks})
    if mode == "keep":
        return plan
    if ws.source_kind == "cue":
        plan.album_ids = []
        return plan
    if sources.is_zip(ws):
        return _plan_zip(session, settings, ws, plan, set(fs_albums), mode)
    archives = _mixed_archives(session, settings, ws, plan, mode) if ws.mounts else []
    fs_set = set(plan.album_ids)
    exported_ids = {
        i.track_id
        for i in items
        if i.kind == "track" and i.album_id in fs_set and i.track_id is not None
    }
    tracks = session.exec(
        select(Track).where(Track.workspace_id == ws.id, col(Track.id).in_(exported_ids or {-1}))
    ).all()
    plan.track_ids = [t.id for t in tracks]  # type: ignore[misc]
    plan.track_count = len(tracks)
    by_path = {}
    for track in tracks:
        preview.check()
        by_path[resolve_inside(settings.source, track.rel_path)] = track.id
    exported = set(by_path)
    albums = session.exec(
        select(Album).where(col(Album.id).in_({t.album_id for t in tracks} or {-1}))
    ).all()
    folders: set[Path] = set()
    for a in albums:
        f = resolve_inside(settings.source, a.folder_rel)
        if (f != root or _root_movable(settings, root)) and is_inside(root, f) and f.is_dir():
            folders.add(f)
    whole: list[Path] = []
    whole_file_count = 0
    left: set[Path] = set()
    extras: list[str] = []
    source = settings.source.resolve()
    # Also inspect loose tracks' parents when the workspace root itself cannot be moved.
    inspected: list[Path] = []
    ordered = sorted(folders | {p.parent for p in exported}, key=lambda p: (len(p.parts), p))
    for index, folder in enumerate(ordered):
        preview.advance("inventory", index, len(ordered))
        if any(folder.is_relative_to(w) for w in whole):
            continue
        if folder not in folders and any(folder.is_relative_to(parent) for parent in inspected):
            continue
        inventory = _inventory(folder)
        inspected.append(folder)
        unknown_audio = inventory.audio - exported
        left.update(unknown_audio | inventory.uncertain)
        if folder in folders and inventory.audio and not unknown_audio and not inventory.uncertain:
            whole.append(folder)
            plan.inventory[folder] = inventory
            whole_file_count += len(inventory.audio) + len(inventory.extras)
            extras.extend(p.relative_to(source).as_posix() for p in inventory.extras)
    loose = sorted(p for p in exported if not any(p.is_relative_to(w) for w in whole))
    extras.sort()
    if mode == "delete":
        covers = {a.id: a.cover_file for a in albums if a.id is not None and a.cover_file}
        plan.uncopied_extras = _uncopied_extras(settings, items, extras, covers)
    plan.extra_files = extras[:EXTRA_CAP]
    plan.extra_files_more = max(0, len(extras) - EXTRA_CAP)
    for w in whole:
        plan.target_tracks[to_rel(settings.source, w)] = [
            tid for p, tid in by_path.items() if p.is_relative_to(w)  # type: ignore[misc]
        ]
    for p in loose:
        if p.is_file() and p in by_path:
            plan.target_tracks[to_rel(settings.source, p)] = [by_path[p]]  # type: ignore[list-item]
    plan.whole_folders = [to_rel(settings.source, w) for w in whole]
    plan.files = [to_rel(settings.source, p) for p in loose if p.is_file()]
    plan.left = sorted(p.relative_to(source).as_posix() for p in left)
    plan.file_count = len(plan.files) + whole_file_count
    for folder_rel, candidate in plan.archive_only_targets.items():
        ids = [t.id for t in candidate.tracks if t.id is not None]
        assert candidate.album.id is not None
        plan.whole_folders.append(folder_rel)
        plan.album_ids.append(candidate.album.id)
        plan.track_ids.extend(ids)
        plan.track_count += len(ids)
        plan.target_tracks[folder_rel] = ids
        plan.file_count += len(candidate.inventory.audio) + len(candidate.inventory.extras)
        extras.extend(p.relative_to(source).as_posix() for p in candidate.inventory.extras)
    if plan.archive_only_targets:
        extras.sort()
        plan.extra_files = extras[:EXTRA_CAP]
        plan.extra_files_more = max(0, len(extras) - EXTRA_CAP)
    for part in archives:
        plan.album_ids.extend(part.album_ids)
        plan.track_ids.extend(part.track_ids)
        plan.track_count += part.track_count
        plan.whole_folders.extend(part.whole_folders)
        plan.target_tracks.update(part.target_tracks)
        plan.file_count += part.file_count
    return plan


def _mixed_archives(session: Session, settings: Settings, ws: Workspace, plan: CleanupPlan,
                    mode: str) -> list[CleanupPlan]:
    """Partition before walking directories. Virtual members must never become loose filesystem targets."""
    from dataclasses import replace

    grouped: dict[str, list[Track]] = {}
    ordinary = set()
    for track in session.exec(select(Track).where(Track.workspace_id == ws.id)):
        staged = split_staged_rel(track.rel_path)
        if staged:
            grouped.setdefault(staged[0], []).append(track)
        else:
            ordinary.add(track.album_id)
    candidates = set(plan.album_ids)
    staged_ids = {t.album_id for tracks in grouped.values() for t in tracks}
    plan.album_ids = sorted(candidates - staged_ids)
    parts = []
    for rel, tracks in grouped.items():
        ids = {track.album_id for track in tracks}
        selected = ids & candidates
        if not selected:
            continue
        item = ws.mounts.get(rel)
        if not item or item.get("cue") or ids & ordinary:
            reason = Msg("cue.keep_only")
        else:
            single = ws.model_copy(update=dict(source_kind="zip", root_rel=rel, name=Path(rel).name,
                                               zip_size=item["size"], zip_mtime_ns=item["mtime"],
                                               zip_sha256=item["sha"]))
            part = replace(plan, target_tracks={}, blocked=[b for b in plan.blocked if b["album_id"] in ids])
            _plan_zip(session, settings, single, part, selected, mode, tracks)
            assert part.zip is not None
            reason = part.zip["reason"]
            if reason is None:
                parts.append(part)
                continue
        for aid in sorted(selected):
            plan.blocked.append(dict(album_id=aid, name=rel, kind="modified", reason=reason))
    return parts


def _previous_zip_outputs(
    session: Session, settings: Settings, ws: Workspace, remaining: set[str], plan: CleanupPlan,
) -> Msg | None:
    """Members forgotten by an earlier Keep still travel with the ZIP. Recheck that run's outputs too."""
    kept_runs = [
        run.id for run in session.exec(select(ExportRun).where(ExportRun.workspace_id == ws.id)).all()
        if (run.cleanup or {}).get("mode") == "keep"
    ]
    rows = session.exec(select(ExportItem).where(
        col(ExportItem.run_id).in_(kept_runs), ExportItem.kind == "track",
    ).order_by(col(ExportItem.run_id).desc())).all()
    by_member: dict[str, list[ExportItem]] = {}
    for item in rows:
        if not item.src_rel.startswith(ws.root_rel + "!"):
            continue
        member = logical_rel(item.src_rel)
        if member in remaining:
            latest = by_member.setdefault(member, [])
            if not latest or latest[0].run_id == item.run_id:
                latest.append(item)
    for member in sorted(remaining):
        outputs = by_member.get(member, [])
        if not outputs:
            return Msg("cleanup.zip_unexported_audio", path=member)
        for item in outputs:
            issue = _output_issue(settings, item)
            if issue is not None:
                return issue
            verified_skip = item.status == "skipped" and (
                _reused_export(item) or _skipped_verified(settings, item, item.src_rel)
            )
            if item.forced or not (counts_as_exported(item) or verified_skip):
                return Msg("cleanup.zip_unexported_audio", path=member)
        if not any(item.destination == "flac" and (
            item.status == "verified" or (item.status == "skipped" and _same_pcm(settings, item))
        ) for item in outputs):
            return Msg("cleanup.quality", path=member)
    return None


def _plan_zip(
    session: Session, settings: Settings, ws: Workspace, plan: CleanupPlan, fs_albums: set[int], mode: str,
    tracks: list[Track] | None = None,
) -> CleanupPlan:
    """A ZIP is indivisible: archive/delete act on the ZIP file and only when *every* album in it
    is exported and verified (and the ZIP is still the one that was opened); otherwise only
    ``keep`` is possible. The extracted copies are never a target: they always go away."""
    if tracks is None:
        tracks = list(session.exec(select(Track).where(Track.workspace_id == ws.id)))
    albums = {t.album_id for t in tracks}
    members: list[str] = []
    size = 0
    reason = sources.zip_problem(settings, ws)
    try:
        zp = sources.zip_path(settings, ws)
        size = zp.stat().st_size
        if (settings.source.resolve() / ws.root_rel != zp or not zp.is_file()
                or not ws.zip_sha256 or _checked_digest(zp) != ws.zip_sha256):
            reason = reason or Msg("zip.changed")
        members = zipimport.member_paths(zp)
    except (OSError, ValueError, zipimport.ZipImportError):
        reason = reason or Msg("zip.invalid")
    inner = len(members)
    if reason is None and mode == "delete":
        reason = next((b["reason"] for b in plan.blocked if b["kind"] == "output_unavailable"), None)
    if reason is None and (not tracks or not albums <= fs_albums):
        reason = Msg("cleanup.zip_indivisible", n=len(albums), eligible=len(albums & fs_albums))
    if reason is None and mode == "delete":
        exported_ids = set(plan.keep_track_ids)
        exported_members = {logical_rel(t.rel_path) for t in tracks if t.id in exported_ids}
        remaining = {m for m in members if m.lower().endswith(AUDIO_EXT)} - exported_members
        if remaining:
            reason = _previous_zip_outputs(session, settings, ws, remaining, plan)
    plan.zip = {
        "rel": ws.root_rel, "name": ws.name, "size": size, "inner_files": inner,
        "albums": len(albums), "eligible": len(albums & fs_albums), "reason": reason,
    }
    if reason is not None:
        plan.album_ids = []
        return plan
    plan.album_ids = sorted(albums)
    plan.track_ids = [t.id for t in tracks]  # type: ignore[misc]
    plan.track_count = len(tracks)
    plan.whole_folders = [ws.root_rel]
    plan.target_tracks[ws.root_rel] = list(plan.track_ids)
    plan.file_count = 1 + inner  # the ZIP + what it holds (what delete confirms)
    return plan


def _drop_staging_if_empty(session: Session, ws: Workspace, report: dict[str, Any]) -> None:
    """The extracted ZIP copies and the converted FLACs are removed as soon as the workspace has no
    track left to work on."""
    if ws.track_count and ws.mounts:
        live = {pair[0] for rel in session.exec(select(Track.rel_path).where(Track.workspace_id == ws.id))
                if (pair := split_staged_rel(rel))}
        retired = {k: v for k, v in ws.mounts.items() if k not in live}
        if retired:
            ws.mounts = {k: v for k, v in ws.mounts.items() if k in live}
            ws.source_roots = [r for r in ws.source_roots if r not in retired]
            session.add(ws)
            session.commit()
            for key, item in retired.items():
                sources.attach(key, None)
                zipimport.remove_staging(item.get("stage"))
    if not ws.track_count and ws.mounts:
        for item in ws.mounts.values():
            zipimport.remove_staging(item.get("stage"))
        ws.mounts = {}
        sources.unregister()
        report["staging_removed"] = True
    if ws.track_count > 0 or not ws.staging_dir:
        return
    zipimport.remove_staging(ws.staging_dir)
    ws.staging_dir = None
    sources.unregister()
    session.add(ws)
    session.commit()
    report["staging_removed"] = True


# ------------------------------------------------------------------ filesystem operations


def _remove_empty_dir(path: Path) -> bool:
    # On macOS rmdir can also discard a directory containing only AppleDouble-looking files.
    try:
        with os.scandir(path) as entries:
            if next(entries, None) is not None:
                return False
        path.rmdir()
        return True
    except OSError:
        return False


def _prune_empty(start: Path, root: Path, source: Path | None = None) -> None:
    """Remove now-empty directories from ``start`` upwards, never ``root`` itself. With ``source`` (the
    source root) it also stops at the source root and at its top-level folders (``Qobuz/``): those are the
    inbox's own structure, not part of any album."""
    top = source.resolve() if source is not None else None
    cur = start
    while cur != root and is_inside(root, cur) and cur.is_dir():
        if top is not None and (cur == top or cur.parent == top):
            return
        if not _remove_empty_dir(cur):
            return
        cur = cur.parent


def _root_movable(settings: Settings, root: Path) -> bool:
    """The workspace root can be archived / deleted as an album folder: never the source root nor one of its
    top-level folders (``Qobuz/``, ``Acquisti/``), which are the inbox's own structure."""
    src = settings.source.resolve()
    return root != src and root.parent != src


def _prune_workspace_root(session: Session, settings: Settings, ws: Workspace, plan: CleanupPlan, root: Path) -> None:
    """After a cleanup the workspace root goes when it is empty (or already moved away as an album folder), and so
    do the folders above it that were left empty (``HDtracks/Artist`` after ``HDtracks/Artist/Album``), up to the
    source's top-level folder (``HDtracks/``), which stays like the source root. Only empty folders are removed."""
    if sources.is_zip(ws) or not _root_movable(settings, root):
        return
    if root.exists() and not _remove_empty_dir(root):
        return
    _prune_empty(root.parent, settings.source.resolve(), settings.source)


# ------------------------------------------------------------------ archive (DESIGN 12.7)


POLICIES = ("skip", "overwrite", "keep_both")
GROUP_DEFAULT = "default"
LIST_CAP = 200


@dataclass
class ArchiveChoice:
    """What the user decided in the cleanup dialog for this run (DESIGN 18.6)."""

    groups: dict[str, dict[str, Any]] = field(default_factory=dict)  # group id -> destination/keep_from/do_not_move
    policy: str = "keep_both"
    confirm_overwrite: bool = False
    token: str | None = None
    archive_only_album_ids: list[int] = field(default_factory=list)
    copy_only: bool = False


@dataclass
class _Target:
    key: str  # rel to source: a folder, a file or the ZIP
    path: Path
    album_rel: str  # the album folder (the ZIP itself for a ZIP) it belongs to
    is_dir: bool
    is_zip: bool
    albums: list[str]
    inside: bool  # inside the workspace folder (and not the folder itself)
    files: int = 0  # files in this archive target, including accompanying files
    archive_only: bool = False
    rel_dest: PurePosixPath | None = None
    to: Path | None = None


def _stat_identity(st: os.stat_result) -> tuple[int, ...]:
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _entry_identity(path: Path) -> tuple[int, ...] | None:
    try:
        return _stat_identity(path.lstat())
    except OSError:
        return None


_Approved = dict[tuple[str, str], tuple[int, ...] | None]


@dataclass
class _Group:
    id: str
    rule: dict[str, str] | None
    default_destination: str
    default_keep_from: str
    destination: Path | None = None
    keep_from: str = archive_rules.DEFAULT_KEEP_FROM
    do_not_move: bool = False
    error: Any = None
    targets: list[_Target] = field(default_factory=list)
    conflicts: list[dict[str, Any]] = field(default_factory=list)
    approved: _Approved = field(default_factory=dict)

    @property
    def moves(self) -> bool:
        return not self.do_not_move and self.destination is not None and self.error is None


@dataclass
class ArchivePlan:
    groups: list[_Group]
    token: str

    @property
    def conflicts(self) -> list[dict[str, Any]]:
        return [c for g in self.groups for c in g.conflicts]


def _album_folder(ws: Workspace, key: str, path: Path, is_zip: bool, folder_of: dict[str, str]) -> str:
    """The album folder (relative to the source) a target belongs to: the folder itself, the ZIP itself, or
    for a loose file its album's folder when the file lies inside it, otherwise the file's own folder."""
    if is_zip:
        return key
    if path.is_dir():
        return key
    parent = key.rsplit("/", 1)[0] if "/" in key else ""
    album = folder_of.get(key)
    if album is not None and (album == "" or key.startswith(album + "/")):
        return album
    return parent


def _find_conflicts(t: _Target, group: str) -> list[dict[str, Any]]:
    """Files (or a folder/file mismatch) of ``t`` that already exist below its destination. An existing
    destination *folder* is not a conflict: the files are merged into it."""
    out: list[dict[str, Any]] = []
    to = t.to
    if to is None or _is_link(t.path) or not os.path.lexists(to):
        return out
    if not t.is_dir:
        return [{"group": group, "from": t.key, "to": str(to), "kind": "file"}]
    if _is_link(to) or not to.is_dir():
        return [{"group": group, "from": t.key, "to": str(to), "kind": "type"}]
    for dirpath, dirnames, filenames in os.walk(t.path, followlinks=False):
        preview.check()
        here = Path(dirpath)
        parts = here.relative_to(t.path).parts
        tdir = to.joinpath(*parts)
        preview_results.watch(tdir)
        keep = []
        for d in sorted(dirnames):
            td = tdir / d
            if os.path.lexists(td) and (_is_link(td) or not td.is_dir()):
                out.append({"group": group, "from": "/".join([t.key, *parts, d]), "to": str(td), "kind": "type"})
            else:
                keep.append(d)
        dirnames[:] = keep
        for f in sorted(filenames):
            preview.check()
            tf = tdir / f
            if os.path.lexists(tf):
                out.append({"group": group, "from": "/".join([t.key, *parts, f]), "to": str(tf), "kind": "file"})
    return out


def build_archive_plan(
    session: Session,
    settings: Settings,
    ws: Workspace,
    run: ExportRun,
    plan: CleanupPlan,
    root: Path,
    overrides: dict[str, dict[str, Any]] | None = None,
    *,
    copy_only: bool = False,
) -> ArchivePlan:
    """Group the plan's targets by the archive rule they match (or the default), resolve each group's
    destination and the archived path of every target, and list the files that already exist at their
    destination. ``overrides`` are the per-run choices (destination, keep_from, do_not_move) by group id.
    The ``token`` identifies everything the run is going to do: a run that finds the files or the settings
    changed since the preview refuses to go on."""
    overrides = dict(overrides or {})
    default_raw = general.get_archive_dir(session, settings)
    rules = archive_rules.get_rules(session)
    guard = dst.archive_guard(settings, session, root)
    tracks = {
        t.id: t for t in session.exec(select(Track).where(col(Track.id).in_(plan.track_ids or [-1]))).all()
    }
    album_rows = {
        a.id: a for a in session.exec(select(Album).where(col(Album.id).in_({t.album_id for t in tracks.values()} or {-1}))).all()
    }
    names = {
        r.album_id: r.album_name
        for r in session.exec(select(ExportItem).where(ExportItem.run_id == run.id)).all()
        if r.album_id is not None
    }
    names.update({a.album.id: a.name for a in plan.archive_only_targets.values() if a.album.id is not None})
    folder_of: dict[str, str] = {}
    for key, ids in plan.target_tracks.items():
        for tid in ids[:1]:
            alb = album_rows.get(tracks[tid].album_id) if tid in tracks else None
            if alb is not None:
                folder_of[key] = alb.folder_rel

    groups: dict[str, _Group] = {}
    targets = [*plan.whole_folders, *plan.files]
    for index, key in enumerate(targets):
        preview.advance("destinations", index, len(targets))
        path = resolve_inside(settings.source, key)
        inside = is_inside(root, path) and (path != root or _root_movable(settings, root))
        is_dir = path.is_dir() and not _is_link(path)
        zip_ws = sources.is_zip(ws) or key in ws.mounts
        album_rel = _album_folder(ws, key, path, zip_ws, folder_of)
        rule = archive_rules.match(rules, album_rel)
        gid = f"rule:{rule['source']}" if rule else GROUP_DEFAULT
        if gid not in groups:
            groups[gid] = _Group(
                gid, rule,
                default_destination=rule["destination"] if rule else default_raw,
                default_keep_from=rule["keep_from"] if rule else archive_rules.DEFAULT_KEEP_FROM,
            )
        album_names = sorted({
            names.get(tracks[tid].album_id, "") for tid in plan.target_tracks.get(key, []) if tid in tracks
        } - {""})
        candidate = plan.archive_only_targets.get(key)
        inventory = candidate.inventory if candidate else plan.inventory.get(path)
        files = len(inventory.audio) + len(inventory.extras) if inventory else len(plan.target_tracks.get(key, []))
        groups[gid].targets.append(
            _Target(key, path, album_rel, is_dir, zip_ws, album_names, inside, files, archive_only=candidate is not None)
        )
    unknown = set(overrides) - set(groups)
    if unknown:  # (also a group with nothing to move any more: the albums changed since the preview)
        raise CleanupError(Msg("cleanup.group_unknown", group=sorted(unknown)[0]))

    ordered = sorted(groups.values(), key=lambda g: (g.id != GROUP_DEFAULT, g.rule["source"] if g.rule else ""))
    checked = 0
    for g in ordered:
        ov = overrides.get(g.id, {})
        g.keep_from = ov.get("keep_from") or g.default_keep_from
        if g.keep_from not in archive_rules.KEEP_FROM:
            raise CleanupError(Msg("cleanup.keep_from_invalid", value=str(g.keep_from)))
        g.do_not_move = bool(ov.get("do_not_move"))
        raw = ov["destination"] if ov.get("destination") is not None else g.default_destination
        raw = (raw or "").strip() if isinstance(raw, str) else ""
        if raw:
            resolved, err = dst.validate_archive_dir(settings, guard, raw)
            if err is None and resolved is not None:
                err = guard.dir_problem(resolved)
            g.destination = resolved
            g.error = err
        elif not g.do_not_move:
            g.error = Msg("cleanup.no_archive_dir") if not rules and not default_raw else Msg(
                "cleanup.group_no_destination", group=g.rule["source"] if g.rule else Msg("cleanup.group_default")
            )
        for t in g.targets:
            preview.advance("conflicts", checked, len(targets))
            checked += 1
            if not t.inside or g.destination is None or g.do_not_move:
                continue
            t.rel_dest = archive_rules.archived_rel(
                t.key, t.album_rel, g.rule["source"] if g.rule else None, g.keep_from,
                is_dir=t.is_dir, is_zip=t.is_zip, source_name=settings.source.name,
            )
            t.to = g.destination / t.rel_dest.as_posix()
            preview_results.watch(t.to)
            if g.error is None:
                g.conflicts += _find_conflicts(t, g.id)

    # Reserve entire album trees, including across rules and case-insensitive volumes.
    reserved: dict[tuple[str, ...], _Group] = {}
    parents: dict[tuple[str, ...], _Group] = {}
    for group in ordered:
        if group.do_not_move or group.error is not None:
            continue
        for target in group.targets:
            if target.to is None or not target.inside:
                continue
            key = tuple(unicodedata.normalize("NFC", p).casefold() for p in target.to.parts)
            error = Msg("cleanup.archive_collision", path=str(target.to))
            if target.to.parent.resolve() != target.to.parent:
                group.error = error
            if key in parents:
                group.error = parents[key].error = error
            for i in range(1, len(key) + 1):
                prefix = key[:i]
                if prefix in reserved:
                    group.error = reserved[prefix].error = error
                if prefix != key:
                    parents[prefix] = group
            reserved[key] = group
        for conflict in group.conflicts:
            pair = (conflict["from"], conflict["to"])
            group.approved[pair] = _entry_identity(Path(conflict["to"]))

    digest = hashlib.sha256()
    digest.update(json.dumps({
        "run": run.id, "default": default_raw, "rules": rules,
        "sources": plan.source_token(settings, run),
        "copy_only": copy_only,
        "archive_only": [
            [key, a.album.id, a.snapshot] for key, a in plan.archive_only_targets.items()
        ],
        "groups": [
            {"id": g.id, "dest": str(g.destination), "keep_from": g.keep_from, "no_move": g.do_not_move,
             "error": g.error is not None,
             "targets": [[t.key, str(t.to), t.inside] for t in g.targets],
             "conflicts": [[c["from"], c["to"], c["kind"], g.approved.get((c["from"], c["to"]))] for c in g.conflicts]}
            for g in ordered
        ],
    }, sort_keys=True).encode())
    return ArchivePlan(ordered, digest.hexdigest())


def _dup_segment(g: _Group) -> dict[str, str] | None:
    """The destination's last folder equals (casefold) the first folder kept below it: ``/archive/Qobuz`` with the
    whole path from the source root gives ``/archive/Qobuz/Qobuz/...`` (DESIGN 18.7)."""
    if g.destination is None or g.do_not_move or g.error is not None:
        return None
    last = g.destination.name
    for t in g.targets:
        if t.rel_dest is not None and t.rel_dest.parts and last and t.rel_dest.parts[0].casefold() == last.casefold():
            return {"kind": "duplicate_segment", "destination_segment": last, "kept_segment": t.rel_dest.parts[0]}
    return None


def _group_view(g: _Group) -> dict[str, Any]:
    def n_conflicts(t: _Target) -> int:
        return sum(1 for c in g.conflicts if c["from"] == t.key or c["from"].startswith(t.key + "/"))

    moves = [
        {"from": t.key, "to": str(t.to) if t.to is not None else None,
         "kind": "zip" if t.is_zip else "folder" if t.is_dir else "file",
         "albums": t.albums, "files": t.files, "conflicts": n_conflicts(t),
         **({"archive_only": True} if t.archive_only else {})}
        for t in g.targets if t.inside
    ]
    example = next((m for m in moves if m["to"]), None)
    return {
        "id": g.id,
        "rule": g.rule,
        "destination": str(g.destination) if g.destination is not None else (g.default_destination or ""),
        "default_destination": g.default_destination,
        "keep_from": g.keep_from,
        "default_keep_from": g.default_keep_from,
        "do_not_move": g.do_not_move,
        "error": g.error,
        "albums": sorted({n for t in g.targets for n in t.albums}),
        "moves": moves,
        "example": example,
        "conflict_count": len(g.conflicts),
        "file_count": sum(m["files"] for m in moves),
        "warning": _dup_segment(g),
    }


def album_rows(session: Session, ws: Workspace, run: ExportRun, plan: CleanupPlan) -> list[dict[str, Any]]:
    """The albums a cleanup can take (everything ``keep`` forgets): name, source folder (relative to the source
    root) and number of files, for the albums table of the cleanup page."""
    ids = set(plan.keep_album_ids) | set(plan.album_ids)
    if not ids:
        return []
    albums = session.exec(select(Album).where(col(Album.id).in_(ids))).all()
    names: dict[int, str] = {}
    counts: dict[int, set[int]] = {}
    kept = set(plan.keep_track_ids)
    for row in session.exec(select(ExportItem).where(ExportItem.run_id == run.id)).all():
        if row.kind == "track" and row.album_id is not None and row.track_id in kept:
            names[row.album_id] = row.album_name
            counts.setdefault(row.album_id, set()).add(row.track_id)
    return sorted(
        ({"album_id": a.id, "name": names.get(a.id, ""),  # type: ignore[arg-type]
          "folder": a.folder_rel, "files": len(counts.get(a.id, set()))}  # type: ignore[arg-type]
         for a in albums),
        key=lambda r: (r["folder"], r["album_id"]),
    )


def archive_preview(
    session: Session,
    settings: Settings,
    ws: Workspace,
    run: ExportRun,
    include_unverified: bool = False,
    overrides: dict[str, dict[str, Any]] | None = None,
    archive_only_album_ids: list[int] | None = None,
    *,
    copy_only: bool = False,
) -> dict[str, Any]:
    """What ``archive`` would do: eligibility as for delete but forced albums are allowed. ``groups`` are
    the albums by the rule that matches them, with the destination and the archived path; ``conflicts`` the
    files that already exist at their destination; ``token`` identifies this exact plan."""
    root = _ws_root(settings, ws)
    plan = plan_cleanup(session, settings, ws, run, include_unverified, mode="archive",
                        archive_only_album_ids=archive_only_album_ids, review_archive_only=True)
    raw = general.get_archive_dir(session, settings)
    archive_dir, err = general.validate_archive_dir(session, settings, raw, root) if raw else (None, None)
    has_rules = bool(archive_rules.get_rules(session))
    groups: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    token = ""
    if plan.album_ids and (archive_dir is not None or has_rules or overrides):
        ap = build_archive_plan(session, settings, ws, run, plan, root, overrides, copy_only=copy_only)
        groups = [_group_view(g) for g in ap.groups]
        conflicts = ap.conflicts
        token = ap.token
    moves = [{"from": m["from"], "to": m["to"], "kind": m["kind"]} for g in groups for m in g["moves"] if m["to"]]
    configured = archive_dir is not None or has_rules
    return {
        "roots_configured": bool(settings.archive_root_paths),
        "configured": configured,
        "archive_dir": str(archive_dir) if archive_dir is not None else raw,
        "error": err,
        "allowed": configured and bool(plan.album_ids),
        "copy_only": copy_only,
        "archive_only_candidates": plan.archive_only_candidates,
        "unverified": plan.unverified,
        "album_ids": plan.album_ids,
        "track_count": plan.track_count,
        "file_count": plan.file_count,
        "moves": moves,
        "groups": groups,
        "conflicts": conflicts,
        "conflict_count": len(conflicts),
        "token": token,
        "left": plan.left,
        "extra_files": plan.extra_files,
        "extra_files_more": plan.extra_files_more,
        "zip": plan.zip,
    }


def _unique(path: Path) -> Path:
    """``path`` or, when something is there already (a symlink counts), ``name (2)``, ``(3)``..."""
    if not os.path.lexists(path):
        return path
    stem, suffix = (path.name, "") if path.is_dir() else (path.stem, path.suffix)
    n = 2
    while True:
        cand = path.with_name(f"{stem} ({n}){suffix}")
        if not os.path.lexists(cand):
            return cand
        n += 1


# Set only during the background preflight. Moving and deleting are not interruptible.
verification_progress: ContextVar[Callable[[Path], None] | None] = ContextVar("verification_progress", default=None)


def _checked_digest(path: Path) -> str:
    """Reuse stable files only while preparing previews. Execution always reads fresh bytes."""
    task = preview.current.get()
    if task is None:
        return _sha256(path)
    task.check()
    preview_results.watch(path)
    before = _entry_identity(path)
    cached = task.digests.get(path)
    if cached and cached[0] == before:
        task.hits += 1
        return cached[1]
    task.reads += 1
    digest = _sha256(path)
    if before is not None and before == _entry_identity(path):
        task.digests[path] = before, digest
    return digest


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    tick = verification_progress.get()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            preview.check()
            if tick:
                tick(path)
            h.update(chunk)
    return h.hexdigest()


# Report the actual transfer, including a rename that falls back to a verified copy.
_transfer_phase: ContextVar[Callable[[str], None]] = ContextVar("transfer_phase", default=lambda _: None)


def _copy_file_verified(src: Path, dest: Path) -> None:
    if _is_link(src):
        raise CleanupError(Msg("cleanup.symlink_skipped", name=src.name))
    _transfer_phase.get()("copying")
    created = False
    try:
        with src.open("rb") as source, dest.open("xb") as target:
            created = True
            shutil.copyfileobj(source, target, 1 << 20)
        shutil.copystat(src, dest)
        if dest.stat().st_size != src.stat().st_size:
            raise CleanupError(Msg("cleanup.copy_size", name=src.name))
        if _sha256(src) != _sha256(dest):
            raise CleanupError(Msg("cleanup.copy_sha", name=src.name))
    except BaseException:
        if created:
            dest.unlink(missing_ok=True)
        raise


def _copy_verified(src: Path, dest: Path) -> int:
    """Copy a file or a tree (never following symlinks) to the not yet existing ``dest`` and
    verify it. Returns the number of files; raises ``CleanupError`` / ``OSError`` on any problem
    and remove only a destination created by this operation."""
    if not src.is_dir() or _is_link(src):
        _copy_file_verified(src, dest)
        return 1
    dest.mkdir()
    try:
        return _copy_tree_verified(src, dest)
    except BaseException:
        shutil.rmtree(dest, ignore_errors=True)
        raise


def _walk_error(exc: OSError) -> None:
    raise exc


def _copy_tree_verified(src: Path, dest: Path) -> int:
    n = 0
    for dirpath, dirnames, filenames in os.walk(src, onerror=_walk_error, followlinks=False):
        here = Path(dirpath)
        target = dest / here.relative_to(src)
        for d in dirnames:
            if _is_link(here / d):
                raise CleanupError(Msg("cleanup.symlink_skipped", name=d))
            (target / d).mkdir()
        for f in filenames:
            _copy_file_verified(here / f, target / f)
            n += 1
    seen = sum(len(fs) for _, _, fs in os.walk(src, onerror=_walk_error))
    if seen != n or sum(len(fs) for _, _, fs in os.walk(dest, onerror=_walk_error)) != n:
        raise CleanupError(Msg("cleanup.copy_count"))
    return n


def _mkdirs(path: Path, stop: Path) -> list[Path]:
    """``mkdir -p`` for ``path`` (inside ``stop``); returns the directories it created."""
    missing: list[Path] = []
    cur = path
    while not cur.exists() and cur != stop and is_inside(stop, cur):
        missing.append(cur)
        cur = cur.parent
    for d in reversed(missing):
        d.mkdir()
    return missing


def _remove_created_dirs(created: list[Path]) -> None:
    for d in created:  # deepest first; only those this operation created
        with contextlib.suppress(OSError):
            d.rmdir()


def _copy_into_archive(src: Path, dest: Path, stop: Path) -> int:
    created = _mkdirs(dest.parent, stop)
    try:
        return _copy_verified(src, dest)
    except BaseException:
        _remove_created_dirs(created)
        raise


def _move_into_archive(src: Path, dest: Path, stop: Path) -> int:
    """Move ``src`` to ``dest`` (not existing, parent inside ``stop`` possibly missing).

    Same device: one atomic rename. Another device (``EXDEV``): copy + verify + delete the
    source; any failure before the source is removed rolls the copy back and keeps the source.
    Returns the file count. A failure *while deleting the source after a verified copy*
    raises ``PartialMove`` (the archived copy is complete and is kept)."""
    if os.path.lexists(dest):  # lost a race with another writer: never overwrite
        raise FileExistsError(errno.EEXIST, "destination exists", str(dest))
    created = _mkdirs(dest.parent, stop)
    try:
        files = sum(len(fs) for _, _, fs in os.walk(src)) if src.is_dir() else 1
        try:
            rename_exclusive(src, dest)
        except OSError as exc:
            if exc.errno not in (errno.EXDEV, errno.ENOTSUP):
                raise
        else:
            _transfer_phase.get()("moving")
            return files
        files = _copy_verified(src, dest)
    except BaseException:
        _remove_created_dirs(created)
        raise
    try:
        if src.is_dir() and not _is_link(src):
            shutil.rmtree(src)
        else:
            src.unlink()
    except OSError as exc:
        raise PartialMove(Msg("raw", text=str(exc))) from exc
    return files


class PartialMove(CleanupError):
    """The copy in the archive is complete and verified, the source could not be removed fully."""


@dataclass
class _Done:
    """What archiving one target did (files archived, skipped, replaced, renamed)."""

    approved: _Approved = field(default_factory=dict)
    files: int = 0
    whole: bool = False  # every file of the target is archived
    archived: set[Path] = field(default_factory=set)  # source paths of the files archived (merge only)
    skipped: list[tuple[str, str, Any]] = field(default_factory=list)  # (source file, destination, reason)
    overwritten: list[tuple[str, str]] = field(default_factory=list)
    renamed: int = 0
    error: Any = None  # a failure during a merge
    dest: Path | None = None  # where the target ended up (another name when kept both)


def _move_file(src: Path, dest: Path) -> None:
    """Move one file to the not yet existing ``dest`` (parent exists): rename, or across devices copy +
    verify + delete. A failed copy leaves nothing behind; a source that cannot be removed after a
    verified copy raises ``PartialMove``."""
    if os.path.lexists(dest):
        raise FileExistsError(errno.EEXIST, "destination exists", str(dest))
    try:
        rename_exclusive(src, dest)
    except OSError as exc:
        if exc.errno not in (errno.EXDEV, errno.ENOTSUP):
            raise
    else:
        _transfer_phase.get()("moving")
        return
    _copy_file_verified(src, dest)
    try:
        src.unlink()
    except OSError as exc:
        raise PartialMove(Msg("raw", text=str(exc))) from exc


def _replace_file(src: Path, dest: Path, *, copy_only: bool = False) -> None:
    """Overwrite the regular file ``dest`` with ``src`` atomically: the content is written to a temporary name
    in the destination folder and renamed over it, so ``dest`` is never seen half written. If anything fails
    before the rename the source and the old ``dest`` are as they were."""
    tmp = dest.with_name(f".{dest.name}.flacflow-{secrets.token_hex(4)}.tmp")
    if copy_only:
        _copy_file_verified(src, tmp)
        try:
            os.replace(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)
        return
    renamed = False
    try:
        try:
            rename_exclusive(src, tmp)
            renamed = True
        except OSError as exc:
            if exc.errno not in (errno.EXDEV, errno.ENOTSUP):
                raise
            _copy_file_verified(src, tmp)
        else:
            _transfer_phase.get()("moving")
        os.replace(tmp, dest)
    except BaseException:
        if renamed:
            with contextlib.suppress(OSError):
                rename_exclusive(tmp, src)  # put the source back
        else:
            tmp.unlink(missing_ok=True)
        raise
    if not renamed:
        try:
            src.unlink()
        except OSError as exc:
            raise PartialMove(Msg("raw", text=str(exc))) from exc


def _place_file(src: Path, dest: Path, policy: str, done: _Done, src_rel: str, *, copy_only: bool) -> Path | None:
    """Archive one file at ``dest`` (parent exists) honouring the conflict policy; returns where it went
    (None: left in the source)."""
    renamed = False
    if os.path.lexists(dest):
        if policy == "skip":
            done.skipped.append((src_rel, str(dest), Msg("cleanup.skipped_exists")))
            return None
        if policy == "overwrite":
            expected = done.approved.get((src_rel, str(dest)))
            if not expected or _entry_identity(dest) != expected or _is_link(dest) or not dest.is_file():
                done.skipped.append((src_rel, str(dest), Msg("cleanup.not_overwritable")))
                return None
            _replace_file(src, dest, copy_only=copy_only)
            done.overwritten.append((src_rel, str(dest)))
            done.files += 1
            done.archived.add(src)
            return dest
        dest = _unique(dest)  # keep_both
        renamed = True
    if copy_only:
        _copy_file_verified(src, dest)
    else:
        _move_file(src, dest)
    done.files += 1
    done.archived.add(src)
    done.renamed += int(renamed)
    return dest


def _archive_one(
    src: Path, dest: Path, stop: Path, policy: str, src_rel: str, *,
    copy_only: bool, guard: dst.Guard, approved: _Approved,
) -> _Done:
    """Archive one target (folder, loose file or ZIP) at ``dest``.

    A destination that does not exist yet receives the whole target (verified copy in copy-only mode).
    An existing destination *folder* is merged: the files go into it one by one, those already there are
    handled by ``policy`` and nothing else in it is touched. Never follows symlinks, never replaces a
    folder by a file or the reverse."""
    if dest.parent.resolve() != dest.parent:
        raise CleanupError(Msg("cleanup.archive_collision", path=str(dest)))
    done = _Done(dest=dest, approved=approved)
    place_target = _copy_into_archive if copy_only else _move_into_archive
    is_dir = src.is_dir() and not _is_link(src)
    if not os.path.lexists(dest):
        done.files = place_target(src, dest, stop)
        done.whole = True
        return done
    if not is_dir:  # a file or a ZIP that is there already
        done.dest = _place_file(src, dest, policy, done, src_rel, copy_only=copy_only)
        done.whole = done.dest is not None
        return done
    if _is_link(dest) or not dest.is_dir():  # a file where a folder should go
        if policy == "keep_both":
            done.dest = _unique(dest)
            done.files = place_target(src, done.dest, stop)
            done.whole = True
            done.renamed = 1
        else:
            done.skipped.append((src_rel, str(dest), Msg("cleanup.merge_conflict_type")))
        return done
    return _merge_dir(src, dest, stop, policy, src_rel, done, copy_only=copy_only, guard=guard)


def _merge_dir(
    src: Path, dest: Path, stop: Path, policy: str, src_rel: str, done: _Done, *,
    copy_only: bool, guard: dst.Guard,
) -> _Done:
    for dirpath, dirnames, filenames in os.walk(src, onerror=_walk_error, followlinks=False):
        for n in (*dirnames, *filenames):
            if _is_link(Path(dirpath) / n):
                raise CleanupError(Msg("cleanup.symlink_skipped", name=n))
    try:
        for dirpath, dirnames, filenames in os.walk(src, onerror=_walk_error, followlinks=False):
            here = Path(dirpath)
            parts = here.relative_to(src).parts
            tdir = dest.joinpath(*parts)
            if tdir.resolve() != tdir or _is_link(tdir):
                raise CleanupError(Msg("cleanup.symlink_skipped", name=tdir.name))
            if (problem := guard.dir_problem(tdir)) is not None:
                raise CleanupError(problem)
            if not tdir.is_dir():
                _mkdirs(tdir, stop)
            keep = []
            for d in sorted(dirnames):
                td = tdir / d
                if os.path.lexists(td) and (_is_link(td) or not td.is_dir()):
                    done.skipped.append(("/".join([src_rel, *parts, d]), str(td), Msg("cleanup.merge_conflict_type")))
                else:
                    keep.append(d)
            dirnames[:] = keep
            for f in sorted(filenames):
                rel = "/".join([src_rel, *parts, f])
                from_file, to_file = here / f, tdir / f
                _place_file(from_file, to_file, policy, done, rel, copy_only=copy_only)
    except PartialMove as exc:
        done.error = Msg("cleanup.partial", dest=str(to_file), error=error_msg(exc))
        done.archived.add(from_file)  # the copy is complete
        done.files += 1
        return done
    except (OSError, CleanupError, shutil.Error) as exc:
        reason = getattr(exc, "strerror", None) or error_msg(exc)
        if done.files:
            done.error = Msg("cleanup.copy_merge_partial" if copy_only else "cleanup.merge_partial",
                             n=done.files, error=reason)
        else:
            done.error = Msg("cleanup.not_copied" if copy_only else "cleanup.not_moved", error=reason)
        return done
    if not copy_only:
        for dirpath, _dn, _fn in os.walk(src, topdown=False):
            _remove_empty_dir(Path(dirpath))
    done.whole = not done.skipped
    return done


Progress = Callable[..., None]


def _target_albums(session: Session, plan: CleanupPlan) -> dict[str, list[int]]:
    """Plan target (relative path) -> ids of the albums whose tracks it carries."""
    album_of = {
        t.id: t.album_id
        for t in session.exec(select(Track).where(col(Track.id).in_(plan.track_ids or [-1]))).all()
    }
    return {
        k: sorted({album_of[i] for i in ids if i in album_of})
        for k, ids in plan.target_tracks.items()
    }


def _archive_targets(
    session: Session,
    settings: Settings,
    ws: Workspace,
    run: ExportRun,
    plan: CleanupPlan,
    root: Path,
    report: dict[str, Any],
    choice: ArchiveChoice | None = None,
    progress: Progress | None = None,
    check_only: bool = False,
) -> set[int]:
    """Archive every plan target according to its group; returns the ids of the handled tracks."""
    choice = choice or ArchiveChoice()
    if choice.policy not in POLICIES:
        raise CleanupError(Msg("cleanup.policy_invalid", value=str(choice.policy)))
    copy_only = choice.copy_only
    ap = build_archive_plan(session, settings, ws, run, plan, root, choice.groups, copy_only=copy_only)
    if choice.token is not None and choice.token != ap.token:
        raise CleanupError(Msg("cleanup.archive_stale"))
    policy = choice.policy
    if policy == "overwrite" and choice.confirm_overwrite and not choice.token:
        raise CleanupError(Msg("cleanup.archive_stale"))
    if policy == "overwrite" and not choice.confirm_overwrite:
        if ap.conflicts or plan.archive_only_targets:
            raise CleanupError(Msg("cleanup.overwrite_unconfirmed"))
        policy = "skip"  # a conflict that appears while the job runs is still unconfirmed
    for g in ap.groups:  # nothing is touched unless every group that moves has a usable destination
        if g.do_not_move and any(t.archive_only for t in g.targets):
            raise CleanupError(Msg("cleanup.archive_only_no_move"))
        if not g.do_not_move and g.error is not None:
            if isinstance(g.error, dict) and g.error.get("code") in ("cleanup.no_archive_dir", "cleanup.group_no_destination"):
                raise CleanupError(g.error)
            raise CleanupError(Msg("cleanup.group_invalid", group=g.rule["source"] if g.rule else Msg("cleanup.group_default"), error=g.error))
    if check_only:  # everything that can be refused has been checked: nothing is touched
        return set()
    guard = dst.archive_guard(settings, session, root)
    for g in ap.groups:
        if g.moves:
            assert g.destination is not None
            if problem := guard.dir_problem(g.destination):
                raise CleanupError(problem)
            try:
                g.destination.mkdir(parents=True, exist_ok=True)  # only below the (existing) archive root
            except OSError as exc:
                raise CleanupError(Msg("cleanup.archive_mkdir", error=exc.strerror or str(exc))) from exc
    dests = [str(g.destination) for g in ap.groups if g.moves and g.destination is not None]
    report["archive_dir"] = dests[0] if dests else ""
    report["archive_dirs"] = sorted(set(dests))
    report["policy"] = choice.policy
    report["copy_only"] = copy_only
    report["moved"] = []
    report["copied"] = []
    archived = report["copied" if copy_only else "moved"]
    report["failed"] = []
    report["not_moved"] = []
    report["skipped"] = []
    report["overwritten"] = []
    report["skipped_count"] = report["overwritten_count"] = report["renamed_count"] = 0
    if plan.archive_only_targets:
        report["archive_only_album_ids"] = sorted(set(choice.archive_only_album_ids))
    tracks = {
        t.id: resolve_inside(settings.source, t.rel_path) if not split_staged_rel(t.rel_path) else None
        for t in session.exec(select(Track).where(col(Track.id).in_(plan.track_ids or [-1]))).all()
    }
    handled: set[int] = set()
    say = progress or (lambda **_: None)
    t_albums = _target_albums(session, plan)
    total_albums = len(plan.album_ids)
    seen_albums: set[int] = set()
    files_done = 0

    # A merged folder can contain thousands of files. Emit only phase changes.
    def transfer(phase: str) -> None:
        nonlocal last_phase
        if phase != last_phase:
            say(phase=phase)
            last_phase = phase

    say(albums_total=total_albums, albums_done=0,
        files_total=plan.file_count, files_done=0)
    for g in ap.groups:
        for t in g.targets:
            ids = t_albums.get(t.key, [])
            nfail = len(report["failed"])
            archived_files = 0
            skipped_any = g.do_not_move
            last_phase = "processing"
            say(phase=last_phase, current=", ".join(t.albums) or t.key,
                album_status={i: "running" for i in ids})
            token = _transfer_phase.set(transfer)
            try:
                path, key = t.path, t.key
                rel = to_rel(settings.source, path)

                def fail(reason: Any, rel: str = rel) -> None:
                    report["failed"].append({"from": rel, "reason": reason})
                    report["errors"].append(Msg("cleanup.error_line", path=rel, reason=reason))

                if not t.inside:
                    fail(Msg("cleanup.outside_ws"))
                    continue
                if _is_link(path):
                    fail(Msg("cleanup.is_symlink"))
                    continue
                if not path.exists():
                    fail(Msg("cleanup.absent"))
                    if not t.archive_only and not copy_only:
                        handled.update(plan.target_tracks.get(key, []))  # nothing left to preserve
                    continue
                if t.is_zip and path != settings.source.resolve() / key:
                    fail(Msg("zip.changed"))
                    continue
                if t.is_zip:
                    identity = ws.mounts.get(key, {}).get("sha") or ws.zip_sha256
                    try:
                        if not identity or _sha256(path) != identity:
                            fail(Msg("zip.changed"))
                            continue
                    except OSError:
                        fail(Msg("zip.missing"))
                        continue
                if path in plan.inventory and plan.inventory[path] != _inventory(path):
                    fail(Msg("cleanup.archive_stale"))
                    continue
                if t.archive_only:
                    candidate = plan.archive_only_targets[key]
                    source = settings.source.resolve()
                    state = _archive_only_inventory(source, source / key, candidate.tracks)
                    if state is None or state[1] != candidate.snapshot:
                        fail(Msg("cleanup.archive_stale"))
                        continue
                if g.do_not_move:  # only removed from the workspace: the source files are not touched
                    report["not_moved"].append(rel)
                    handled.update(plan.target_tracks.get(key, []))
                    continue
                assert g.destination is not None and t.to is not None
                # identity re-check right before writing (the mounts may have changed since validation)
                problem = guard.dir_problem(t.to.parent)
                if problem:
                    fail(problem)
                    continue
                try:
                    done = _archive_one(path, t.to, g.destination, policy, rel,
                                        copy_only=copy_only, guard=guard,
                                        approved=g.approved)
                except PartialMove as exc:
                    fail(Msg("cleanup.partial", dest=str(t.to), error=error_msg(exc)))
                    continue
                except (OSError, CleanupError, shutil.Error) as exc:
                    fail(Msg("cleanup.not_copied" if copy_only else "cleanup.not_moved",
                             error=getattr(exc, "strerror", None) or error_msg(exc)))
                    continue
                for s_from, s_to, reason in done.skipped:
                    report["skipped_count"] += 1
                    if len(report["skipped"]) < LIST_CAP:
                        report["skipped"].append({"from": s_from, "to": s_to, "reason": reason})
                for o_from, o_to in done.overwritten:
                    report["overwritten_count"] += 1
                    if len(report["overwritten"]) < LIST_CAP:
                        report["overwritten"].append({"from": o_from, "to": o_to})
                report["renamed_count"] += done.renamed
                archived_files = done.files
                skipped_any = skipped_any or bool(done.skipped)
                if done.error is not None:
                    fail(done.error)
                if done.files and done.dest is not None:
                    session.add(
                        ArchiveMove(
                            export_run_id=run.id,
                            history_run_id=run.hist_run_id,
                            workspace_rel=ws.root_rel,
                            src_rel=rel,
                            is_dir=done.dest.is_dir(),
                            archived_path=str(done.dest),
                            archive_dir=str(g.destination),
                            archive_rel=done.dest.relative_to(g.destination).as_posix(),
                            files=done.files,
                            archive_only=t.archive_only,
                            copy_only=copy_only,
                        )
                    )
                    session.commit()  # record the archived files even if a later target fails
                    archived.append(
                        {"from": rel, "to": str(done.dest),
                         "kind": "zip" if t.is_zip else "folder" if t.is_dir else "file",
                         "files": done.files, "renamed": done.dest.name != path.name, "renamed_files": done.renamed,
                         "overwritten": len(done.overwritten), "skipped": len(done.skipped),
                         **({"archive_only": True} if t.archive_only else {})}
                    )
                if done.whole:
                    handled.update(plan.target_tracks.get(key, []))
                else:
                    for tid in plan.target_tracks.get(key, []):
                        track_path = tracks.get(tid)
                        if track_path in done.archived or (
                            not copy_only and (track_path is None or not track_path.exists())
                        ):
                            handled.add(tid)
                if not copy_only:
                    say(phase="pruning")
                    _prune_empty(path.parent, root, settings.source)
            finally:
                _transfer_phase.reset(token)
                seen_albums.update(ids)
                files_done += archived_files
                failed_now = len(report["failed"]) > nfail
                say(albums_done=min(len(seen_albums), total_albums), files_done=files_done,
                    album_status={i: "failed" if failed_now else "skipped" if skipped_any else "done" for i in ids})
    # the workspace root goes only when it IS an archived album's folder (the purchase itself):
    # a container such as "Acquisti" is the inbox and stays, even when emptied. Never the source
    # root, nor anything above the workspace root.
    if not copy_only and archived:
        say(phase="pruning", current="")
        _prune_workspace_root(session, settings, ws, plan, root)
    return handled


def _deletion_inputs(session: Session, settings: Settings, ws: Workspace, run: ExportRun
                     ) -> dict[int, dict[Path, tuple[int, ...] | None]]:
    """Capture filesystem identities before slow checks, indexed by affected track."""
    stamps: dict[int, dict[Path, tuple[int, ...] | None]] = {}
    for item in session.exec(select(ExportItem).where(ExportItem.run_id == run.id, ExportItem.kind == "track")):
        if item.track_id is None:
            continue
        paths = stamps.setdefault(item.track_id, {})
        base = Path(item.base_path) if item.base_path else settings.default_base(item.destination)
        staged = split_staged_rel(item.src_rel)
        physical = staged[0] if staged else item.src_rel
        for path in (settings.source / physical, base / item.path):
            paths[path] = _entry_identity(path)
    return stamps


def _delete_target(
    path: Path, key: str, root: Path, settings: Settings, plan: CleanupPlan, report: dict[str, Any], handled: set[int]
) -> None:
    if not is_inside(root, path) or (path == root and not _root_movable(settings, root)):
        report["errors"].append(Msg("cleanup.ignored_outside", name=path.name))
        return
    if not (path.exists() or _is_link(path)):
        report["errors"].append(Msg("cleanup.ignored_absent", name=path.name))
        handled.update(plan.target_tracks.get(key, []))  # nothing left to preserve
        return
    rel = to_rel(settings.source, path)
    try:
        if path.is_dir():
            reviewed = plan.inventory.get(path)
            if reviewed is None or reviewed != _inventory(path):
                raise CleanupError(Msg("cleanup.modified"))
            # Never sweep a late arrival into a recursive delete.
            for entry in [*reviewed.extras, *sorted(reviewed.audio)]:
                if entry.resolve() != entry or _entry_identity(entry) != reviewed.identities[entry]:
                    raise CleanupError(Msg("cleanup.modified"))
                entry.unlink()
            for directory in reversed(reviewed.directories):
                directory.rmdir()
        else:
            path.unlink()
        report["deleted"].append(rel)
        handled.update(plan.target_tracks.get(key, []))
        _prune_empty(path.parent, root, settings.source)
    except (OSError, CleanupError, shutil.Error) as exc:
        report["errors"].append(Msg("cleanup.error_line", path=rel, reason=error_msg(exc)))


@overlay.locked
def removal_records(session: Session, settings: Settings, ws: Workspace, ids: list[int],
                    plan: CleanupPlan | None = None, run: ExportRun | None = None) -> processed.Records:
    """Only credit complete, unchanged albums from their most recent export attempt."""
    tracks = list(session.exec(select(Track).where(Track.workspace_id == ws.id, col(Track.id).in_(ids))))
    remaining = {t.album_id for t in tracks}
    runs = [run] if run else session.exec(select(ExportRun).where(
        ExportRun.workspace_id == ws.id).order_by(col(ExportRun.id).desc())).all()
    eligible: dict[int, int | None] = {}
    digests: dict[int, str] = {}
    for attempt in runs:
        if not remaining:
            break
        touched = set(session.exec(select(ExportItem.album_id).where(
            ExportItem.run_id == attempt.id, col(ExportItem.album_id).in_(remaining))))
        if not touched:
            continue
        remaining.difference_update(touched)
        if attempt.status != "done":
            continue
        review = plan or plan_cleanup(session, settings, ws, attempt, mode="keep")
        complete = touched.intersection(review.album_ids).difference(review.unexported_album_ids)
        outputs = session.exec(select(ExportItem).where(
            ExportItem.run_id == attempt.id, ExportItem.kind == "track", col(ExportItem.album_id).in_(complete)))
        for output in outputs:
            if output.track_id is not None and output.source_sha256:
                digests[output.track_id] = output.source_sha256
            if output.album_id in complete and _output_issue(settings, output, deleting=False):
                complete.discard(output.album_id)
        covered = set(review.keep_track_ids)
        for t in tracks:
            if t.album_id in complete and t.id in covered and t.id is not None:
                eligible[t.id] = attempt.hist_run_id
    return processed.exported_sources(settings, ws, tracks, eligible, digests)


def execute_cleanup(
    session: Session,
    settings: Settings,
    ws: Workspace,
    run: ExportRun,
    mode: str,
    confirm_count: int | None = None,
    include_unverified: bool = False,
    allow_delete_without_flac: bool = False,
    archive: ArchiveChoice | None = None,
    progress: Progress | None = None,
    check_only: bool = False,
    discard_album_ids: list[int] | None = None,
    delete_token: str | None = None,
) -> dict[str, Any]:
    """Apply ``mode`` and forget the handled tracks in the workspace. Returns a report.

    ``check_only`` runs every check that can refuse the cleanup (mode, eligibility, confirmations, the archive
    plan's token/policy/groups) and returns before touching anything. ``progress(**fields)`` is told where the
    work is: ``phase``, ``current``, ``albums_done/total``, ``files_done/total``, ``album_status``."""
    say = progress or (lambda **_: None)
    if mode not in MODES:
        raise CleanupError(Msg("cleanup.invalid_mode", mode=mode))
    if ws.source_kind == "cue" and mode != "keep":
        raise CleanupError(Msg("cue.keep_only"))
    archive_only_ids = archive.archive_only_album_ids if archive is not None else []
    if archive_only_ids and (mode != "archive" or not archive or not archive.token):
        raise ConfirmationError(Msg("cleanup.archive_only_review"))
    if archive and archive.copy_only and (mode != "archive" or not archive.token):
        raise ConfirmationError(Msg("cleanup.archive_stale"))
    stamps = _deletion_inputs(session, settings, ws, run) if mode == "delete" and not check_only else {}
    plan = plan_cleanup(session, settings, ws, run, include_unverified, mode=mode,
                        archive_only_album_ids=archive_only_ids)
    if plan.errors:
        raise CleanupError(join(plan.errors, sep=" "))
    root = _ws_root(settings, ws)
    report: dict[str, Any] = {
        "mode": mode, "deleted": [], "left": plan.left, "errors": [],
        "albums": 0, "tracks": 0,
    }
    if mode == "keep":
        if set(discard_album_ids or []) != set(plan.unexported_album_ids):
            raise ConfirmationError(Msg("cleanup.confirm_discard_edits"))
        if not plan.keep_track_ids:
            raise CleanupError(Msg("cleanup.nothing_to_keep"))
        if check_only:
            return report
        say(phase="processing", albums_total=len(plan.keep_album_ids), albums_done=0, files_total=len(plan.keep_track_ids), files_done=0)
        records = removal_records(session, settings, ws, plan.keep_track_ids, plan, run)
        processed.remember(session, settings, records, "automatic" if ws.automatic else "cleanup")
        say(phase="finalizing")
        _forget(session, ws, plan.keep_track_ids)
        report["albums"] = len(plan.keep_album_ids)
        report["tracks"] = len(plan.keep_track_ids)
        _drop_staging_if_empty(session, ws, report)
        run.cleanup = dict(report)
        session.add(run)
        session.commit()
        return report
    if not plan.album_ids:
        unavailable = [b["reason"] for b in plan.blocked if b["kind"] == "output_unavailable"]
        if unavailable:
            raise CleanupError(join(unavailable, sep=" "))
        if plan.zip and plan.zip["reason"]:
            raise CleanupError(plan.zip["reason"])
        raise CleanupError(Msg("cleanup.no_eligible"))
    if mode == "delete" and confirm_count != plan.file_count:
        raise ConfirmationError(Msg("cleanup.wrong_confirm", n=plan.file_count, received=confirm_count))
    if mode == "delete" and delete_token != plan.source_token(settings, run):
        raise ConfirmationError(Msg("cleanup.delete_stale"))
    report["albums"] = len(plan.album_ids)
    handled: set[int] = set()
    if mode == "archive":
        handled = _archive_targets(session, settings, ws, run, plan, root, report, archive, progress, check_only)
        if check_only:
            return report
    else:
        if check_only:
            return report
        targets = [(resolve_inside(settings.source, r), r) for r in (*plan.whole_folders, *plan.files)]
        t_albums = _target_albums(session, plan)
        seen: set[int] = set()
        files_done = 0
        say(phase="deleting", albums_total=len(plan.album_ids), albums_done=0, files_total=plan.file_count, files_done=0)
        for path, key in targets:
            ids = t_albums.get(key, [])
            say(current=path.name, album_status={i: "running" for i in ids})
            nerr = len(report["errors"])
            n_files = _all_files(path) if path.is_dir() else 1
            try:
                changed = next((
                    entry for tid in plan.target_tracks.get(key, [])
                    for entry, stamp in stamps.get(tid, {}).items()
                    if stamp is None or _entry_identity(entry) != stamp
                ), None)
                if key in ws.mounts and path != settings.source.resolve() / key:
                    changed = path
                if changed is not None:
                    report["errors"].append(Msg("cleanup.error_line", path=str(changed), reason=MODIFIED_REASON))
                else:
                    _delete_target(path, key, root, settings, plan, report, handled)
            finally:
                seen.update(ids)
                ok = len(report["errors"]) == nerr
                files_done += n_files if ok else 0
                say(albums_done=min(len(seen), len(plan.album_ids)), files_done=files_done,
                    album_status={i: "done" if ok else "failed" for i in ids})
    report["tracks"] = len(handled)
    if mode == "delete" and handled:
        say(phase="pruning", current="")
        _prune_workspace_root(session, settings, ws, plan, root)
    say(phase="finalizing", current="")
    _forget(session, ws, sorted(handled))
    _drop_staging_if_empty(session, ws, report)
    run.cleanup = dict(report)
    session.add(run)
    session.commit()
    return report


def _forget(session: Session, ws: Workspace, track_ids: list[int], *, reset_history: bool = True) -> None:
    """Forget tracks and empty albums. Keep history only if it cannot reference either."""
    if not track_ids:
        return
    if reset_history:
        for model in (Change, Changeset):
            for row in session.exec(select(model)).all():
                session.delete(row)
        ws.undo_cursor = 0
        session.flush()
    for t in session.exec(select(Track).where(col(Track.id).in_(track_ids or [-1]))).all():
        if t.staged_path:  # the converted copy goes with the track; the original was handled above
            Path(t.staged_path).unlink(missing_ok=True)
        session.delete(t)
    session.flush()
    used = set(session.exec(select(Track.album_id).where(Track.workspace_id == ws.id)).all())
    for a in session.exec(select(Album).where(Album.workspace_id == ws.id)).all():
        if a.id not in used:
            session.delete(a)
    session.flush()
    discard_session_cache(session, keep_album_ids=used)  # DESIGN 14.1: the session's caches go after the cleanup
    ws.track_count = len(session.exec(select(Track).where(Track.workspace_id == ws.id)).all())
    ws.album_count = len(used)
    session.add(ws)
    session.commit()
