"""Workspace cleanup (DESIGN 3.1): the ONLY module allowed to modify the source tree.

After an export, albums whose every export item counts as exported can be forgotten (``keep``),
moved to the Processati folder (``move``) or deleted (``delete``). ``skipped`` items (destination
already present) count only when the existing FLAC destination provably carries the same audio
(STREAMINFO MD5); otherwise the album is *unverified* and, like an album whose tags/pictures/source
changed after the run, is only eligible for ``keep`` (unverified ones also with an explicit opt-in).

Conservative by design:

* an album folder is moved/deleted as a whole only when *every* audio file below it belongs to a
  successfully exported track (anything else - images, PDFs, cue sheets - travels with it);
* otherwise only the exported track files are moved/deleted and the rest is reported as left;
* nothing outside the workspace root is ever touched (checked on resolved paths before each
  operation); the workspace root itself is never removed.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlmodel import Session, col, select

from ..db.models import Album, Change, Changeset, ExportItem, ExportRun, Track, Workspace
from ..settings import Settings
from . import overlay
from .paths import is_inside, resolve_inside, to_rel

MODES = ("keep", "move", "delete")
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
    file_count: int  # every file that move/delete will touch (what delete confirms)
    track_count: int
    processed_rel: str
    errors: list[str] = field(default_factory=list)
    track_ids: list[int] = field(default_factory=list)
    unverified: list[dict[str, Any]] = field(default_factory=list)  # skipped, not provably exported
    keep_album_ids: list[int] = field(default_factory=list)  # what "keep" forgets
    keep_track_ids: list[int] = field(default_factory=list)
    processed_error: str | None = None  # only matters for "move"
    has_flac: bool = True  # the run wrote/targets a FLAC destination
    extra_files: list[str] = field(default_factory=list)  # non-FLAC files in whole folders
    extra_files_more: int = 0
    # track ids covered by each fs target (rel path -> ids), for _forget
    target_tracks: dict[str, list[int]] = field(default_factory=dict)

    def view(self) -> dict[str, Any]:
        return {
            "album_ids": self.album_ids,
            "unverified": self.unverified,
            "keep_album_count": len(self.keep_album_ids),
            "processed_error": self.processed_error,
            "has_flac": self.has_flac,
            "extra_files": self.extra_files,
            "extra_files_more": self.extra_files_more,
            "blocked": self.blocked,
            "whole_folders": self.whole_folders,
            "files": self.files,
            "left": self.left,
            "file_count": self.file_count,
            "track_count": self.track_count,
            "processed_dir": self.processed_rel,
            "errors": self.errors,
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
    from .export.planner import dest_root

    try:
        dest = resolve_inside(dest_root(settings, "flac"), item.path)
        src = resolve_inside(settings.source, track.rel_path)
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
        st = resolve_inside(settings.source, track.rel_path).stat()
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
    return resolve_inside(settings.source, ws.root_rel) if ws.root_rel else settings.source.resolve()


def processed_root(settings: Settings, processed_rel: str) -> Path:
    return resolve_inside(settings.source, processed_rel)


def plan_cleanup(
    session: Session,
    settings: Settings,
    ws: Workspace,
    run: ExportRun,
    processed_rel: str,
    include_unverified: bool = False,
) -> CleanupPlan:
    ok, unverified, modified, failed = classify_albums(session, settings, ws, run)
    root = _ws_root(settings, ws)
    fs_albums = [*ok, *([u["album_id"] for u in unverified] if include_unverified else [])]
    plan = CleanupPlan(
        fs_albums, track_ids=[], blocked=[*failed, *modified], whole_folders=[], files=[], left=[],
        file_count=0, track_count=0, processed_rel=processed_rel, unverified=unverified,
        has_flac="flac" in (run.destinations or []),
    )
    plan.keep_album_ids = [*ok, *(u["album_id"] for u in unverified), *(m["album_id"] for m in modified)]
    keep_set = set(plan.keep_album_ids)
    plan.keep_track_ids = [
        i.track_id
        for i in session.exec(select(ExportItem).where(ExportItem.run_id == run.id)).all()
        if i.kind == "track" and i.album_id in keep_set and i.track_id is not None
    ]
    proc: Path | None = None
    try:
        proc = processed_root(settings, processed_rel)
    except Exception as exc:  # noqa: BLE001
        plan.processed_error = f"Cartella Processati non valida: {exc}"
    if proc is not None:
        if is_inside(proc, root):
            plan.processed_error = "Il workspace si trova dentro la cartella Processati."
        elif is_inside(root, proc):
            plan.processed_error = (
                "La cartella Processati si trova dentro il workspace: scegli una sottocartella "
                "della sorgente esterna al workspace o cambia l'impostazione Processati."
            )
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
    if proc is not None:
        # a whole-folder target that contains (or is) the Processati folder cannot be moved there
        for w in whole:
            if proc == w or proc.is_relative_to(w):
                plan.processed_error = (
                    "La cartella Processati si trova dentro una cartella da pulire: "
                    "scegli un'altra cartella Processati."
                )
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


# ------------------------------------------------------------------ filesystem operations


def _unique(path: Path) -> Path:
    if not path.exists() and not path.is_symlink():
        return path
    stem, suffix = (path.name, "") if path.is_dir() else (path.stem, path.suffix)
    n = 2
    while True:
        cand = path.with_name(f"{stem} ({n}){suffix}")
        if not cand.exists() and not cand.is_symlink():
            return cand
        n += 1


def _copy_verified(src: Path, dst: Path) -> None:
    """Copy file/tree then verify sizes; the caller removes the source afterwards."""
    if src.is_dir():
        shutil.copytree(src, dst, symlinks=True)
        for a in src.rglob("*"):
            if a.is_file() and not a.is_symlink():
                b = dst / a.relative_to(src)
                if not b.is_file() or b.stat().st_size != a.stat().st_size:
                    raise CleanupError(f"Verifica della copia fallita: {a}")
    else:
        shutil.copy2(src, dst)
        if dst.stat().st_size != src.stat().st_size:
            raise CleanupError(f"Verifica della copia fallita: {src}")


def _move(src: Path, dst: Path) -> Path:
    """Move without overwriting (numeric suffix on clash); copy+verify+delete across devices."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst = _unique(dst)
    try:
        os.rename(src, dst)
    except OSError:
        try:
            _copy_verified(src, dst)
        except BaseException:
            if dst.is_dir():
                shutil.rmtree(dst, ignore_errors=True)
            else:
                dst.unlink(missing_ok=True)
            raise
        if src.is_dir():
            shutil.rmtree(src)
        else:
            src.unlink()
    return dst


def _prune_empty(start: Path, root: Path) -> None:
    """Remove now-empty directories from ``start`` upwards, never ``root`` itself."""
    cur = start
    while cur != root and is_inside(root, cur) and cur.is_dir():
        try:
            cur.rmdir()  # only succeeds when empty
        except OSError:
            return
        cur = cur.parent


@overlay.locked
def execute_cleanup(
    session: Session,
    settings: Settings,
    ws: Workspace,
    run: ExportRun,
    mode: str,
    processed_rel: str,
    confirm_count: int | None = None,
    include_unverified: bool = False,
    allow_delete_without_flac: bool = False,
) -> dict[str, Any]:
    """Apply ``mode`` and forget the handled tracks in the workspace. Returns a report."""
    if mode not in MODES:
        raise CleanupError(f"Modalità non valida: {mode}")
    plan = plan_cleanup(session, settings, ws, run, processed_rel, include_unverified)
    if plan.errors:
        raise CleanupError(" ".join(plan.errors))
    root = _ws_root(settings, ws)
    report: dict[str, Any] = {
        "mode": mode, "moved": [], "deleted": [], "left": plan.left, "errors": [],
        "albums": 0, "tracks": 0,
    }
    if mode == "keep":
        if not plan.keep_track_ids:
            raise CleanupError("Nessun album esportato da lasciare.")
        _forget(session, ws, plan.keep_track_ids)
        report["albums"] = len(plan.keep_album_ids)
        report["tracks"] = len(plan.keep_track_ids)
        run.cleanup = {**report, "processed_dir": processed_rel}
        session.add(run)
        session.commit()
        return report
    if mode == "move" and plan.processed_error:
        raise CleanupError(plan.processed_error)
    if not plan.album_ids:
        raise CleanupError(
            "Nessun album esportato con successo e verificato da spostare/eliminare."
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
    proc = processed_root(settings, processed_rel)
    report["albums"] = len(plan.album_ids)
    handled: set[int] = set()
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
            if mode == "move":
                dst = proc / path.resolve().relative_to(root.resolve())
                final = _move(path, dst)
                report["moved"].append({"from": rel, "to": to_rel(settings.source, final)})
            else:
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
    run.cleanup = {**report, "processed_dir": processed_rel}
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
    ws.undo_cursor = 0
    ws.track_count = len(session.exec(select(Track).where(Track.workspace_id == ws.id)).all())
    ws.album_count = len(used)
    session.add(ws)
    session.commit()
