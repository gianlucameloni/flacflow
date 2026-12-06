"""Workspace cleanup (DESIGN 3.1): the ONLY module allowed to modify the source tree.

After an export, albums whose every export item is ``written``/``skipped`` can be forgotten
(``keep``), moved to the Processati folder (``move``) or deleted (``delete``).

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
from .paths import is_inside, resolve_inside, to_rel

MODES = ("keep", "move", "delete")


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

    def view(self) -> dict[str, Any]:
        return {
            "album_ids": self.album_ids,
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


def eligible_albums(session: Session, run: ExportRun) -> tuple[list[int], list[dict[str, Any]]]:
    items = session.exec(select(ExportItem).where(ExportItem.run_id == run.id)).all()
    per_album: dict[int, list[ExportItem]] = {}
    for it in items:
        if it.album_id is not None:
            per_album.setdefault(it.album_id, []).append(it)
    ok: list[int] = []
    blocked: list[dict[str, Any]] = []
    for aid, rows in per_album.items():
        bad = [r for r in rows if r.status not in ("written", "skipped")]
        if bad:
            blocked.append(
                {"album_id": aid, "name": rows[0].album_name,
                 "reason": f"{len(bad)} file non esportati con successo"}
            )
        else:
            ok.append(aid)
    return ok, blocked


def _ws_root(settings: Settings, ws: Workspace) -> Path:
    return resolve_inside(settings.source, ws.root_rel) if ws.root_rel else settings.source.resolve()


def processed_root(settings: Settings, processed_rel: str) -> Path:
    return resolve_inside(settings.source, processed_rel)


def plan_cleanup(
    session: Session, settings: Settings, ws: Workspace, run: ExportRun, processed_rel: str
) -> CleanupPlan:
    ok, blocked = eligible_albums(session, run)
    root = _ws_root(settings, ws)
    plan = CleanupPlan(ok, track_ids=[], blocked=blocked, whole_folders=[], files=[], left=[],
                       file_count=0, track_count=0, processed_rel=processed_rel)
    try:
        proc = processed_root(settings, processed_rel)
    except Exception as exc:  # noqa: BLE001
        plan.errors.append(f"Cartella Processati non valida: {exc}")
        return plan
    if is_inside(proc, root):
        plan.errors.append("Il workspace si trova dentro la cartella Processati.")
        return plan
    exported_ids = {
        i.track_id
        for i in session.exec(select(ExportItem).where(ExportItem.run_id == run.id)).all()
        if i.kind == "track" and i.album_id in ok and i.track_id is not None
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


def execute_cleanup(
    session: Session,
    settings: Settings,
    ws: Workspace,
    run: ExportRun,
    mode: str,
    processed_rel: str,
    confirm_count: int | None = None,
) -> dict[str, Any]:
    """Apply ``mode`` and forget the exported albums in the workspace. Returns a report."""
    if mode not in MODES:
        raise CleanupError(f"Modalità non valida: {mode}")
    plan = plan_cleanup(session, settings, ws, run, processed_rel)
    if plan.errors:
        raise CleanupError(" ".join(plan.errors))
    if not plan.album_ids:
        raise CleanupError("Nessun album esportato con successo da pulire.")
    if mode == "delete" and confirm_count != plan.file_count:
        raise ConfirmationError(
            f"Conferma errata: l'eliminazione riguarda {plan.file_count} file "
            f"(ricevuto {confirm_count})."
        )
    root = _ws_root(settings, ws)
    proc = processed_root(settings, processed_rel)
    report: dict[str, Any] = {
        "mode": mode, "moved": [], "deleted": [], "left": plan.left, "errors": [],
        "albums": len(plan.album_ids), "tracks": plan.track_count,
    }
    if mode != "keep":
        targets = [(resolve_inside(settings.source, r), True) for r in plan.whole_folders]
        targets += [(resolve_inside(settings.source, r), False) for r in plan.files]
        for path, _is_dir in targets:
            if not is_inside(root, path) or path == root or not (path.exists() or path.is_symlink()):
                report["errors"].append(f"Ignorato (fuori dal workspace o assente): {path.name}")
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
                _prune_empty(path.parent, root)
            except (OSError, CleanupError, shutil.Error) as exc:
                report["errors"].append(f"{rel}: {exc}")
    _forget(session, ws, plan.track_ids)
    run.cleanup = {**report, "processed_dir": processed_rel}
    session.add(run)
    session.commit()
    return report


def _forget(session: Session, ws: Workspace, track_ids: list[int]) -> None:
    """Drop the exported tracks (and albums left empty) from the workspace; the history is reset
    because it may reference removed tracks."""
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
