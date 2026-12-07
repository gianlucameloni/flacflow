"""Workspace cleanup (DESIGN 3.1, 12.5, 12.7): the ONLY module allowed to modify the source tree.

After an export, albums whose every export item counts as exported can be forgotten (``keep``),
moved to the archive folder unchanged (``archive``, DESIGN 12.7) or deleted (``delete``). Albums
with forced tracks (corrupt sources exported on request) can be kept or archived - moving
destroys nothing - but never deleted. ``skipped`` items (destination
already present) count only when the existing FLAC destination provably carries the same audio
(STREAMINFO MD5); otherwise the album is *unverified* and, like an album whose tags/pictures/source
changed after the run, is only eligible for ``keep`` (unverified ones also with an explicit opt-in).

Conservative by design:

* an album folder is deleted as a whole only when *every* audio file below it belongs to a
  successfully exported track (anything else - images, PDFs, cue sheets - travels with it);
* otherwise only the exported track files are deleted and the rest is reported as left;
* nothing outside the workspace root is ever touched (checked on resolved paths before each
  operation); the workspace root itself is never removed;
* ``archive`` never overwrites (`` (2)`` suffix), never follows symlinks, copies + verifies (size
  and sha256 of audio) + deletes across devices and rolls the copy back on any failure, keeping
  the source. The destination directories are checked with the overlap guard right before writing.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import os
import posixpath
import shutil
from dataclasses import dataclass, field
from pathlib import Path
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
from ..settings import Settings
from . import general, overlay, sources, zipimport
from .export import destinations as dst
from .paths import is_inside, resolve_inside, to_rel
from .workspace import discard_session_cache

MODES = ("keep", "archive", "delete")
AUDIO_EXT = (".flac", ".mp3", ".m4a", ".ogg", ".opus", ".wav", ".aiff", ".aif", ".ape", ".wv")
EXTRA_CAP = 200


class CleanupError(Exception):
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
    keep_track_ids: list[int] = field(default_factory=list)
    forced_albums: list[dict[str, Any]] = field(default_factory=list)  # keep-only (DESIGN 12.5)
    has_flac: bool = True  # the run wrote/targets a FLAC destination
    extra_files: list[str] = field(default_factory=list)  # non-FLAC files in whole folders
    extra_files_more: int = 0
    # track ids covered by each fs target (rel path -> ids), for _forget
    target_tracks: dict[str, list[int]] = field(default_factory=dict)
    # ZIP workspace (DESIGN 13.2): the ZIP is the single, indivisible target
    zip: dict[str, Any] | None = None

    def view(self) -> dict[str, Any]:
        return {
            "album_ids": self.album_ids,
            "unverified": self.unverified,
            "keep_album_count": len(self.keep_album_ids),
            "forced_albums": self.forced_albums,
            "delete_allowed": bool(self.album_ids),
            "has_flac": self.has_flac,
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


def _audio_files(folder: Path) -> list[Path]:
    out: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        out += [Path(dirpath) / f for f in filenames if f.lower().endswith(".flac") and not f.startswith(".")]
    return out


def _all_files(folder: Path) -> int:
    return sum(len(f) for _, _, f in os.walk(folder))


def _flac_md5(path: Path) -> int:
    """Non-zero STREAMINFO audio MD5 of a FLAC file, 0 when unknown/not a FLAC."""
    from mutagen.flac import FLAC

    try:
        return int(FLAC(path).info.md5_signature or 0)
    except Exception:  # noqa: BLE001 - not a FLAC / unreadable -> unverified
        return 0


def _skipped_verified(settings: Settings, item: ExportItem, track: Track | None) -> bool:
    """A skipped item counts as exported only if the existing FLAC destination has the same audio."""
    if item.destination != "flac" or track is None:
        return False  # MP3 (re-encoded) files cannot be verified
    try:
        base = Path(item.base_path) if item.base_path else settings.default_base("flac")
        dest = resolve_inside(base, item.path)
        src = sources.resolve_source(settings, track.rel_path)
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


MODIFIED_REASON = "modificato dopo l'export: riesporta"


def classify_albums(
    session: Session, settings: Settings, ws: Workspace, run: ExportRun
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
    for aid, rows in per_album.items():
        name = rows[0].album_name
        bad = [r for r in rows if r.status != "skipped" and not counts_as_exported(r)]
        if bad:
            vf = sum(1 for r in bad if r.status == "verify_failed")
            reason = f"{len(bad)} file non esportati con successo"
            if vf:
                reason += f" ({vf} con verifica fallita)"
            failed.append({"album_id": aid, "name": name, "kind": "failed", "reason": reason})
            continue
        track_rows = [r for r in rows if r.kind == "track"]
        if any(not _unchanged(settings, r, tracks.get(r.track_id)) for r in track_rows):  # type: ignore[arg-type]
            modified.append({"album_id": aid, "name": name, "kind": "modified", "reason": MODIFIED_REASON})
            continue
        skipped = [
            r for r in track_rows
            if r.status == "skipped" and not _skipped_verified(settings, r, tracks.get(r.track_id))  # type: ignore[arg-type]
        ]
        if skipped:
            unverified.append(
                {"album_id": aid, "name": name,
                 "reason": f"{len(skipped)} file già presenti a destinazione e non verificabili",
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
    if sources.is_zip(ws):
        parent = ws.root_rel.rsplit("/", 1)[0] if "/" in ws.root_rel else ""
        return resolve_inside(settings.source, parent) if parent else settings.source.resolve()
    return resolve_inside(settings.source, ws.root_rel) if ws.root_rel else settings.source.resolve()


def plan_cleanup(
    session: Session,
    settings: Settings,
    ws: Workspace,
    run: ExportRun,
    include_unverified: bool = False,
    allow_forced: bool = False,
) -> CleanupPlan:
    """``allow_forced``: albums with forced tracks take part in the filesystem plan (archive)."""
    ok, unverified, modified, failed = classify_albums(session, settings, ws, run)
    root = _ws_root(settings, ws)
    forced_rows = session.exec(
        select(ExportItem).where(ExportItem.run_id == run.id, col(ExportItem.forced).is_(True))
    ).all()
    forced_ids = {r.album_id for r in forced_rows if r.album_id is not None}
    fs_albums = [
        a
        for a in [*ok, *([u["album_id"] for u in unverified] if include_unverified else [])]
        if allow_forced or a not in forced_ids
    ]
    plan = CleanupPlan(
        fs_albums, track_ids=[], blocked=[*failed, *modified], whole_folders=[], files=[], left=[],
        file_count=0, track_count=0, unverified=unverified,
        has_flac="flac" in (run.destinations or []),
    )
    names = {r.album_id: r.album_name for r in forced_rows}
    plan.forced_albums = [
        {"album_id": a, "name": names.get(a, ""),
         "reason": "contiene tracce forzate (sorgente corrotta): i file sorgente si possono solo lasciare o archiviare"}
        for a in sorted(forced_ids, key=lambda x: x or 0)
        if a in {*ok, *(u["album_id"] for u in unverified)}
    ]
    plan.keep_album_ids = [*ok, *(u["album_id"] for u in unverified), *(m["album_id"] for m in modified)]
    keep_set = set(plan.keep_album_ids)
    plan.keep_track_ids = [
        i.track_id
        for i in session.exec(select(ExportItem).where(ExportItem.run_id == run.id)).all()
        if i.kind == "track" and i.album_id in keep_set and i.track_id is not None
    ]
    if sources.is_zip(ws):
        return _plan_zip(session, settings, ws, plan, set(fs_albums))
    fs_set = set(fs_albums)
    exported_ids = {
        i.track_id
        for i in session.exec(select(ExportItem).where(ExportItem.run_id == run.id)).all()
        if i.kind == "track" and i.album_id in fs_set and i.track_id is not None
    }
    tracks = session.exec(
        select(Track).where(Track.workspace_id == ws.id, col(Track.id).in_(exported_ids or {-1}))
    ).all()
    plan.track_ids = [t.id for t in tracks]  # type: ignore[misc]
    plan.track_count = len(tracks)
    exported = {resolve_inside(settings.source, t.rel_path) for t in tracks}
    albums = session.exec(
        select(Album).where(col(Album.id).in_({t.album_id for t in tracks} or {-1}))
    ).all()
    folders: set[Path] = set()
    for a in albums:
        f = resolve_inside(settings.source, a.folder_rel)
        if f != root and is_inside(root, f) and f.is_dir():
            folders.add(f)
    whole: list[Path] = []
    for f in sorted(folders, key=lambda p: len(p.parts)):
        if any(f.is_relative_to(w) for w in whole):
            continue
        audio = _audio_files(f)
        if audio and all(p.resolve() in exported for p in audio) and not any(
            p.is_symlink() for p in f.rglob("*")
        ):
            whole.append(f)
    covered = lambda p: any(p.is_relative_to(w) for w in whole)  # noqa: E731
    loose = sorted(p for p in exported if not covered(p))
    count = sum(_all_files(w) for w in whole) + sum(1 for p in loose if p.is_file())
    left: set[str] = set()
    for p in loose:
        for sibling in _audio_files(p.parent):
            if sibling.resolve() not in exported:
                left.add(to_rel(settings.source, sibling))
    extras: list[str] = []
    for w in whole:
        for dirpath, _dn, filenames in os.walk(w):
            for fn in filenames:
                fp = Path(dirpath) / fn
                if fp.resolve() not in exported:
                    extras.append(to_rel(settings.source, fp))
    extras.sort()
    plan.extra_files = extras[:EXTRA_CAP]
    plan.extra_files_more = max(0, len(extras) - EXTRA_CAP)
    by_path = {resolve_inside(settings.source, t.rel_path): t.id for t in tracks}
    for w in whole:
        plan.target_tracks[to_rel(settings.source, w)] = [
            tid for p, tid in by_path.items() if p.is_relative_to(w)  # type: ignore[misc]
        ]
    for p in loose:
        if p.is_file() and p in by_path:
            plan.target_tracks[to_rel(settings.source, p)] = [by_path[p]]  # type: ignore[list-item]
    plan.whole_folders = [to_rel(settings.source, w) for w in whole]
    plan.files = [to_rel(settings.source, p) for p in loose if p.is_file()]
    plan.left = sorted(left)
    plan.file_count = count
    return plan


def _plan_zip(
    session: Session, settings: Settings, ws: Workspace, plan: CleanupPlan, fs_albums: set[int]
) -> CleanupPlan:
    """A ZIP is indivisible: archive/delete act on the ZIP file and only when *every* album in it
    is exported and verified (and the ZIP is still the one that was opened); otherwise only
    ``keep`` is possible. The extracted copies are never a target: they always go away."""
    tracks = session.exec(select(Track).where(Track.workspace_id == ws.id)).all()
    albums = {t.album_id for t in tracks}
    inner = 0
    size = 0
    try:
        zp = sources.zip_path(settings, ws)
        size = zp.stat().st_size
        inner = zipimport.count_members(zp)
    except (OSError, ValueError):
        pass
    reason = sources.zip_problem(settings, ws)
    if reason is None and (not tracks or not albums <= fs_albums):
        reason = (
            f"Lo ZIP è indivisibile: Archivia ed Elimina richiedono che tutti i {len(albums)} album "
            f"al suo interno siano esportati e verificati ({len(albums & fs_albums)} idonei). "
            "Si può solo lasciare lo ZIP dov'è."
        )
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
    """The extracted copies are removed as soon as the workspace has no track left to work on."""
    if not sources.is_zip(ws) or ws.track_count > 0 or not ws.staging_dir:
        return
    zipimport.remove_staging(ws.staging_dir)
    ws.staging_dir = None
    sources.unregister()
    session.add(ws)
    session.commit()
    report["staging_removed"] = True


# ------------------------------------------------------------------ filesystem operations


def _prune_empty(start: Path, root: Path) -> None:
    """Remove now-empty directories from ``start`` upwards, never ``root`` itself."""
    cur = start
    while cur != root and is_inside(root, cur) and cur.is_dir():
        try:
            cur.rmdir()  # only succeeds when empty
        except OSError:
            return
        cur = cur.parent


# ------------------------------------------------------------------ archive (DESIGN 12.7)


def archive_preview(
    session: Session,
    settings: Settings,
    ws: Workspace,
    run: ExportRun,
    include_unverified: bool = False,
) -> dict[str, Any]:
    """What ``archive`` would do: eligibility as for delete but forced albums are allowed."""
    root = _ws_root(settings, ws)
    plan = plan_cleanup(session, settings, ws, run, include_unverified, allow_forced=True)
    raw = general.get_archive_dir(session)
    archive_dir, err = general.validate_archive_dir(session, settings, raw, root) if raw else (None, None)
    moves: list[dict[str, Any]] = []
    if archive_dir is not None:
        for key in (*plan.whole_folders, *plan.files):
            path = resolve_inside(settings.source, key)
            if not is_inside(root, path) or path == root:
                continue
            moves.append({
                "from": key,
                "to": str(_unique(archive_dir / _archive_rel(path, root, sources.is_zip(ws)))),
                "kind": "zip" if sources.is_zip(ws) else "folder" if key in plan.whole_folders else "file",
            })
    return {
        "roots_configured": bool(settings.archive_root_paths),
        "configured": archive_dir is not None,
        "archive_dir": str(archive_dir) if archive_dir is not None else raw,
        "error": err,
        "allowed": archive_dir is not None and bool(plan.album_ids),
        "album_ids": plan.album_ids,
        "track_count": plan.track_count,
        "file_count": plan.file_count,
        "moves": moves,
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


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _copy_file_verified(src: Path, dest: Path) -> None:
    if src.is_symlink():
        raise CleanupError(f"collegamento simbolico non seguito: {src.name}")
    shutil.copy2(src, dest)
    if dest.stat().st_size != src.stat().st_size:
        raise CleanupError(f"verifica della copia fallita (dimensione): {src.name}")
    if src.name.lower().endswith(AUDIO_EXT) and _sha256(src) != _sha256(dest):
        raise CleanupError(f"verifica della copia fallita (sha256): {src.name}")


def _copy_verified(src: Path, dest: Path) -> int:
    """Copy a file or a tree (never following symlinks) to the not yet existing ``dest`` and
    verify it. Returns the number of files; raises ``CleanupError`` / ``OSError`` on any problem
    (the caller rolls ``dest`` back)."""
    if not src.is_dir() or src.is_symlink():
        _copy_file_verified(src, dest)
        return 1
    n = 0
    dest.mkdir()
    for dirpath, dirnames, filenames in os.walk(src, followlinks=False):
        here = Path(dirpath)
        target = dest / here.relative_to(src)
        for d in dirnames:
            if (here / d).is_symlink():
                raise CleanupError(f"collegamento simbolico non seguito: {d}")
            (target / d).mkdir()
        for f in filenames:
            _copy_file_verified(here / f, target / f)
            n += 1
    seen = sum(len(fs) for _, _, fs in os.walk(src))
    if seen != n or sum(len(fs) for _, _, fs in os.walk(dest)) != n:
        raise CleanupError("verifica della copia fallita (numero di file)")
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


def _rollback(dest: Path, created: list[Path]) -> None:
    try:
        if dest.is_dir() and not dest.is_symlink():
            shutil.rmtree(dest, ignore_errors=True)
        else:
            dest.unlink(missing_ok=True)
    finally:
        for d in created:  # deepest first; only those this move created
            with contextlib.suppress(OSError):
                d.rmdir()


def _move_into_archive(src: Path, dest: Path, stop: Path) -> tuple[int, bool]:
    """Move ``src`` to ``dest`` (not existing, parent inside ``stop`` possibly missing).

    Same device: one atomic rename. Another device (``EXDEV``): copy + verify + delete the
    source; any failure before the source is removed rolls the copy back and keeps the source.
    Returns ``(files, copied)``. A failure *while deleting the source after a verified copy*
    raises ``PartialMove`` (the archived copy is complete and is kept)."""
    if os.path.lexists(dest):  # lost a race with another writer: never overwrite
        raise FileExistsError(errno.EEXIST, "la destinazione esiste già", str(dest))
    created = _mkdirs(dest.parent, stop)
    try:
        files = sum(len(fs) for _, _, fs in os.walk(src)) if src.is_dir() else 1
        try:
            os.rename(src, dest)
            return files, False
        except OSError as exc:
            if exc.errno != errno.EXDEV:
                raise
        files = _copy_verified(src, dest)
    except BaseException:
        _rollback(dest, created)
        raise
    try:
        if src.is_dir() and not src.is_symlink():
            shutil.rmtree(src)
        else:
            src.unlink()
    except OSError as exc:
        raise PartialMove(str(exc)) from exc
    return files, True


class PartialMove(CleanupError):
    """The copy in the archive is complete and verified, the source could not be removed fully."""


def _archive_rel(path: Path, root: Path, zip_file: bool = False) -> Path:
    """Destination of ``path`` inside the archive, relative to the archive folder.

    The structure relative to the workspace root is kept. Files lying directly in the workspace
    root (the workspace *is* the album folder) keep the album folder's name, so they never land
    loose in the archive folder.
    """
    rel = path.relative_to(root)
    if zip_file:  # an archived ZIP lands as <archive>/<name>.zip, whatever folder it came from
        return Path(path.name)
    if len(rel.parts) == 1 and not path.is_dir():
        return Path(root.name) / rel
    return rel


def _archive_targets(
    session: Session,
    settings: Settings,
    ws: Workspace,
    run: ExportRun,
    plan: CleanupPlan,
    root: Path,
    report: dict[str, Any],
) -> set[int]:
    """Move every plan target into the archive folder; returns the ids of the handled tracks."""
    raw = general.get_archive_dir(session)
    if not raw:
        raise CleanupError("Cartella d'archivio non configurata: sceglila in Impostazioni → Generali.")
    archive_dir, err = general.validate_archive_dir(session, settings, raw, root)
    if archive_dir is None:
        raise CleanupError(err or "Cartella d'archivio non valida.")
    guard = dst.archive_guard(settings, session, root)
    if (problem := guard.dir_problem(archive_dir)) is not None:
        raise CleanupError(problem)
    try:
        archive_dir.mkdir(parents=True, exist_ok=True)  # only below the (existing) archive root
    except OSError as exc:
        raise CleanupError(
            f"Impossibile creare la cartella d'archivio: {exc.strerror or exc}"
        ) from exc
    report["archive_dir"] = str(archive_dir)
    report["moved"] = []
    report["failed"] = []
    handled: set[int] = set()
    for key in (*plan.whole_folders, *plan.files):
        path = resolve_inside(settings.source, key)
        rel = to_rel(settings.source, path)

        def fail(reason: str, rel: str = rel) -> None:
            report["failed"].append({"from": rel, "reason": reason})
            report["errors"].append(f"{rel}: {reason}")

        if not is_inside(root, path) or path == root:
            fail("fuori dal workspace: ignorato")
            continue
        if path.is_symlink():
            fail("è un collegamento simbolico: non viene seguito")
            continue
        if not path.exists():
            fail("assente: ignorato")
            handled.update(plan.target_tracks.get(key, []))  # nothing left to preserve
            continue
        dest = _unique(archive_dir / _archive_rel(path, root, sources.is_zip(ws)))
        # identity re-check right before writing (the mounts may have changed since validation)
        problem = guard.dir_problem(dest.parent)
        if problem:
            fail(problem)
            continue
        try:
            files, _copied = _move_into_archive(path, dest, archive_dir)
        except PartialMove as exc:
            fail(
                f"copiato e verificato in «{dest}», ma la sorgente non è stata rimossa del tutto: {exc}"
            )
            continue
        except (OSError, CleanupError, shutil.Error) as exc:
            fail(f"non spostato, la sorgente è rimasta dov'era ({getattr(exc, 'strerror', None) or exc})")
            continue
        session.add(
            ArchiveMove(
                export_run_id=run.id,
                history_run_id=run.hist_run_id,
                workspace_rel=ws.root_rel,
                src_rel=rel,
                is_dir=dest.is_dir(),
                archived_path=str(dest),
                archive_dir=str(archive_dir),
                archive_rel=posixpath.relpath(str(dest), str(archive_dir)),
                files=files,
            )
        )
        session.commit()  # the move happened: record it even if a later one fails
        report["moved"].append(
            {"from": rel, "to": str(dest),
             "kind": "zip" if sources.is_zip(ws) else "folder" if dest.is_dir() else "file",
             "files": files, "renamed": dest.name != path.name}
        )
        handled.update(plan.target_tracks.get(key, []))
        _prune_empty(path.parent, root)
    # the workspace root goes only when it IS an archived album's folder (the purchase itself):
    # a container such as "Acquisti" is the inbox and stays, even when emptied. Never the source
    # root, nor anything above the workspace root.
    if report["moved"] and not sources.is_zip(ws) and root != settings.source.resolve():
        folders = session.exec(select(Album.folder_rel).where(col(Album.id).in_(plan.album_ids or [-1]))).all()
        if any(resolve_inside(settings.source, f) == root for f in folders):
            with contextlib.suppress(OSError):
                root.rmdir()  # only succeeds when empty
    return handled


@overlay.locked
def execute_cleanup(
    session: Session,
    settings: Settings,
    ws: Workspace,
    run: ExportRun,
    mode: str,
    confirm_count: int | None = None,
    include_unverified: bool = False,
    allow_delete_without_flac: bool = False,
) -> dict[str, Any]:
    """Apply ``mode`` and forget the handled tracks in the workspace. Returns a report."""
    if mode not in MODES:
        raise CleanupError(f"Modalità non valida: {mode}")
    plan = plan_cleanup(session, settings, ws, run, include_unverified, allow_forced=mode == "archive")
    if plan.errors:
        raise CleanupError(" ".join(plan.errors))
    root = _ws_root(settings, ws)
    report: dict[str, Any] = {
        "mode": mode, "deleted": [], "left": plan.left, "errors": [],
        "albums": 0, "tracks": 0,
    }
    if mode == "keep":
        if not plan.keep_track_ids:
            raise CleanupError("Nessun album esportato da lasciare.")
        _forget(session, ws, plan.keep_track_ids)
        report["albums"] = len(plan.keep_album_ids)
        report["tracks"] = len(plan.keep_track_ids)
        _drop_staging_if_empty(session, ws, report)
        run.cleanup = dict(report)
        session.add(run)
        session.commit()
        return report
    if not plan.album_ids:
        raise CleanupError(
            "Nessun album idoneo: devono essere esportati con successo, verificati e non modificati dopo l'export."
        )
    if mode == "delete" and not plan.has_flac and not allow_delete_without_flac:
        raise ConfirmationError(
            "L'export non contiene una destinazione FLAC: eliminare i sorgenti FLAC senza una "
            "copia FLAC esportata richiede una conferma esplicita."
        )
    if mode == "delete" and confirm_count != plan.file_count:
        raise ConfirmationError(
            f"Conferma errata: l'eliminazione riguarda {plan.file_count} file "
            f"(ricevuto {confirm_count})."
        )
    report["albums"] = len(plan.album_ids)
    handled: set[int] = set()
    if mode == "archive":
        handled = _archive_targets(session, settings, ws, run, plan, root, report)
    else:
        targets = [(resolve_inside(settings.source, r), r) for r in (*plan.whole_folders, *plan.files)]
        for path, key in targets:
            if not is_inside(root, path) or path == root:
                report["errors"].append(f"Ignorato (fuori dal workspace): {path.name}")
                continue
            if not (path.exists() or path.is_symlink()):
                report["errors"].append(f"Ignorato (assente): {path.name}")
                handled.update(plan.target_tracks.get(key, []))  # nothing left to preserve
                continue
            rel = to_rel(settings.source, path)
            try:
                if path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink()
                report["deleted"].append(rel)
                handled.update(plan.target_tracks.get(key, []))
                _prune_empty(path.parent, root)
            except (OSError, CleanupError, shutil.Error) as exc:
                report["errors"].append(f"{rel}: {exc}")
    report["tracks"] = len(handled)
    _forget(session, ws, sorted(handled))
    _drop_staging_if_empty(session, ws, report)
    run.cleanup = dict(report)
    session.add(run)
    session.commit()
    return report


def _forget(session: Session, ws: Workspace, track_ids: list[int]) -> None:
    """Drop the exported tracks (and albums left empty) from the workspace; the history is reset
    because it may reference removed tracks."""
    if not track_ids:
        return
    for model in (Change, Changeset):
        for row in session.exec(select(model)).all():
            session.delete(row)
    session.flush()
    for t in session.exec(select(Track).where(col(Track.id).in_(track_ids or [-1]))).all():
        session.delete(t)
    session.flush()
    used = set(session.exec(select(Track.album_id).where(Track.workspace_id == ws.id)).all())
    for a in session.exec(select(Album).where(Album.workspace_id == ws.id)).all():
        if a.id not in used:
            session.delete(a)
    session.flush()
    discard_session_cache(session)  # DESIGN 14.1: the session's caches go after the cleanup
    ws.undo_cursor = 0
    ws.track_count = len(session.exec(select(Track).where(Track.workspace_id == ws.id)).all())
    ws.album_count = len(used)
    session.add(ws)
    session.commit()
