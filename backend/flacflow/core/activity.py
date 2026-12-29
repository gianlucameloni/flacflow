"""Write-ahead records for library changes. Only verified operations can be reversed."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from ..db.models import Activity, LibraryTrack, utcnow
from ..i18n import Msg, fail
from ..settings import Settings
from .export import destinations as dst
from .export.profiles import get_setting
from .history import file_sha256
from .library_media import file_signature, same_version

publication: ContextVar[tuple[Engine, Settings, str, Path, str | None] | None] = ContextVar("publication", default=None)


def retention(session: Session) -> int:
    days = get_setting(session, "activity_retention_days", 30)
    return days if type(days) is int and 1 <= days <= 365 else 30


def prune(engine: Engine, cfg: Settings) -> None:
    from .jobslot import JOB_SLOT

    with JOB_SLOT, Session(engine) as session:
        rows = session.exec(select(Activity).where(col(Activity.expires) <= utcnow().isoformat(),
                            col(Activity.status).in_(["done", "undone", "failed"])))
        for row in rows:
            if len(row.backup) != 32 or not row.backup.isalnum():
                continue
            with contextlib.suppress(OSError):
                saved = recovery(cfg, row.backup)
                if _matches(saved, row.before):
                    saved.unlink()
                if not os.path.lexists(saved):
                    if row.status == "done":
                        row.status = "expired"
                    row.expires = None
                    session.add(row)
        session.commit()


def _path(cfg: Settings, p: Path) -> bool:
    return (p.is_absolute() and p.resolve() == p and dst.inside_allowed_root(cfg, p)
            and not dst.Guard(cfg).dir_problem(p.parent))


def recovery(cfg: Settings, name: str) -> Path:
    root = cfg.config.resolve() / "library-recovery"
    if root.is_symlink() or Path(name).name != name or name in {"", ".", ".."}:
        raise ValueError(Msg("activity.conflict"))
    root.mkdir(mode=0o700, exist_ok=True)
    return root / name


def _copy(src: Path, dest: Path, expected: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("xb") as out:
        with src.open("rb") as inp:
            shutil.copyfileobj(inp, out, length=1024 * 1024)
        out.flush()
        os.fsync(out.fileno())
    if file_sha256(dest) != expected:
        raise OSError(Msg("activity.conflict"))


def _index(session: Session, src: str, dest: Path) -> None:
    track = session.exec(select(LibraryTrack).where(LibraryTrack.path == src)).first()
    if not track or (src != str(dest) and session.exec(
            select(LibraryTrack.id).where(LibraryTrack.path == str(dest))).first()):
        return
    track.path = str(dest)
    track.signature = file_signature(dest.stat())
    track.header_revision = 0
    session.add(track)


@contextmanager
def record(engine: Engine | None, cfg: Settings, batch: str, kind: str, src: Path | None, dest: Path,
           expected: str = "") -> Iterator[None]:
    if not _path(cfg, dest) or (src and (not _path(cfg, src) or not src.is_file())):
        raise OSError(Msg("activity.conflict"))
    if engine is None:  # standalone filesystem callers have no persistent history
        yield
        return
    row = Activity(batch=batch, created=utcnow().isoformat(), kind=kind,
                   src=str(src) if src else "", dest=str(dest), after=expected)
    if src:
        row.before = file_sha256(src)
        if kind == "move":
            row.after = row.before
        else:
            row.backup = uuid.uuid4().hex
            with Session(engine) as read:
                row.expires = (utcnow() + timedelta(days=retention(read))).isoformat()
            backup = recovery(cfg, row.backup)
            if shutil.disk_usage(backup.parent).free < src.stat().st_size:
                raise OSError(Msg("purchase.verify"))
            try:
                _copy(src, backup, row.before)
                if not _matches(src, row.before):
                    raise OSError(Msg("activity.conflict"))
            except Exception:
                backup.unlink(missing_ok=True)
                raise
    with Session(engine, expire_on_commit=False) as session:
        session.add(row)
        session.commit()
        try:
            yield
        except BaseException:
            row.status = "failed"
            session.add(row)
            session.commit()
            raise
        actual = file_sha256(dest)
        if row.after and row.after != actual:
            raise OSError(Msg("activity.conflict"))
        row.after = actual
        row.signature = file_signature(dest.stat())
        row.status = "done"
        if src:
            _index(session, str(src), dest)
        session.add(row)
        session.commit()


@contextmanager
def publishing(tmp: Path, dest: Path) -> Iterator[None]:
    current = publication.get()
    if not current or current[3] != dest:
        yield
        return
    engine, settings, batch, _, approved = current
    from .export.publication import recovery_write

    exists = os.path.lexists(dest)
    if exists and recovery_write.get():
        raise FileExistsError(str(dest))
    if approved is not None and (not exists or file_signature(dest.lstat()) != approved):
        raise OSError(Msg("export.plan_changed"))
    mode = "replace" if exists else "export"
    with record(engine, settings, batch, mode, dest if exists else None, dest, file_sha256(tmp)):
        # Making the history backup can take time. Recheck before replacing anything.
        if exists and file_signature(dest.lstat()) != approved:
            raise OSError(Msg("export.plan_changed"))
        guard = recovery_write.set(not exists)
        try:
            yield
        finally:
            recovery_write.reset(guard)


def recent(session: Session) -> list[dict[str, Any]]:
    from sqlalchemy import func

    result = session.exec(select(Activity.batch, func.max(Activity.created), func.count(Activity.id),
                                 func.min(Activity.status), func.max(Activity.status), func.min(Activity.dest))
                          .group_by(Activity.batch).order_by(func.max(Activity.id).desc()).limit(100))
    return [dict(batch=batch, created=created, count=n, status=lo if lo == hi else "partial",
                 folder=str(Path(sample).parent)) for batch, created, n, lo, hi, sample in result]


def _matches(path: Path, digest: str) -> bool:
    return bool(digest and not path.is_symlink() and path.is_file() and file_sha256(path) == digest)


def _check(cfg: Settings, row: Activity) -> str:
    dest = Path(row.dest)
    src = Path(row.src) if row.src else None
    if row.status == "expired" or (row.status == "done" and row.expires and row.expires <= utcnow().isoformat()):
        return "expired"
    if row.status in {"undone", "failed"}:
        return row.status
    if not _path(cfg, dest) or (src and not _path(cfg, src)):
        return "blocked"
    if row.status == "reversing":
        old = src or recovery(cfg, f"removed-{row.id}-{dest.name}")
        if _matches(old, row.before or row.after) and (src == dest or not os.path.lexists(dest)):
            return "restored"
    if row.status == "pending" and row.kind != "move":
        return "blocked"
    if src and src != dest and os.path.lexists(src):
        return "blocked"
    if row.signature and (not dest.is_file() or not same_version(row.signature, dest.lstat())):
        return "blocked"
    if not _matches(dest, row.after):
        return "blocked"
    if row.backup and not _matches(recovery(cfg, row.backup), row.before):
        return "blocked"
    return "ready"


def _references(cfg: Settings, rows: list[Activity]) -> list[str]:
    """Report nearby unmanaged playlists that may refer to a changing filename."""
    managed = {row.dest for row in rows}
    folders: dict[Path, set[str]] = {}
    for row in rows:
        if row.src == row.dest or row.status in {"undone", "failed"}:
            continue
        for path in (Path(raw) for raw in (row.dest, row.src) if raw):
            if path.suffix.casefold() in {".flac", ".mp3", ".opus", ".ogg", ".m4a"}:
                folders.setdefault(path.parent, set()).add(path.name.casefold())
    found = set()
    for folder, names in folders.items():
        if not _path(cfg, folder / "playlist.m3u8"):
            continue
        with contextlib.suppress(OSError):
            for file in folder.iterdir():
                if str(file) in managed or file.suffix.casefold() not in {".m3u", ".m3u8", ".pls", ".cue"}:
                    continue
                if file.is_symlink() or not file.is_file():
                    continue
                with file.open("rb") as stream:
                    data = stream.read(1024 * 1024 + 1)
                text = data.decode("utf-8", "replace").casefold()
                if len(data) > 1024 * 1024 or any(n in text for n in names):
                    found.add(str(file))
    return sorted(found)


def preview(session: Session, cfg: Settings, batch: str) -> tuple[list[Activity], dict[str, Any]]:
    rows = list(session.exec(select(Activity).where(Activity.batch == batch).order_by(col(Activity.id).desc())))
    if not rows:
        raise fail(404, "activity.conflict")
    files = []
    for row in rows:
        try:
            state = _check(cfg, row)
        except (OSError, ValueError):
            state = "blocked"
        files.append(dict(id=row.id, kind=row.kind, path=row.dest, previous=row.src, state=state, expires=row.expires))
    references = _references(cfg, rows)
    token = hashlib.sha256(json.dumps([files, references], sort_keys=True).encode()).hexdigest()
    states = {f["state"] for f in files}
    return rows, dict(files=files, token=token, references=references, ready=not states.intersection({"blocked", "expired"}) and bool(states & {"ready", "restored"}))


def undo(session: Session, cfg: Settings, batch: str, token: str) -> list[str]:
    from .restructure import move_file

    rows, plan = preview(session, cfg, batch)
    if not plan["ready"] or token != plan["token"]:
        raise fail(409, "activity.conflict")
    touched = []
    for row in rows:
        state = _check(cfg, row)
        if state in {"failed", "undone"}:
            continue
        if state in {"blocked", "expired"}:
            raise fail(409, "activity.conflict")
        dest = Path(row.dest)
        old = Path(row.src) if row.src else recovery(cfg, f"removed-{row.id}-{dest.name}")
        if state == "ready":
            row.status = "reversing"
            session.add(row)
            session.commit()
            if row.backup:
                data = recovery(cfg, row.backup)
                tmp = old.with_name(f".fftmp-{uuid.uuid4().hex}")
                try:
                    _copy(data, tmp, row.before)
                    if not _matches(dest, row.after):
                        raise fail(409, "activity.conflict")
                    if old == dest:
                        os.replace(tmp, dest)
                    else:
                        move_file(tmp, old, threading.Event())
                        if not _matches(dest, row.after):
                            raise fail(409, "activity.conflict")
                        dest.unlink()
                finally:
                    tmp.unlink(missing_ok=True)
            else:
                move_file(dest, old, threading.Event())
        if not _matches(old, row.before or row.after):
            raise fail(409, "activity.conflict")
        _finish_reverse(session, row, old)
        session.commit()
        touched.extend([row.dest, row.src] if row.src else [row.dest])
    return touched


def _finish_reverse(session: Session, row: Activity, old: Path) -> None:
    if row.src:
        _index(session, row.dest, old)
    # A previous operation may now be reversible again. Only advance its
    # fingerprint when the recovered bytes match its verified post-image.
    if row.src:
        previous = session.exec(select(Activity).where(
            Activity.dest == row.src, col(Activity.id) < row.id, Activity.status == "done"
        ).order_by(col(Activity.id).desc())).first()
        if previous and previous.after == row.before:
            previous.signature = file_signature(old.stat())
            session.add(previous)
    row.status = "undone"
    session.add(row)


def reconcile(engine: Engine, cfg: Settings) -> list[str]:
    """Resolve interrupted state transitions without writing to the collection at startup."""
    touched = []
    with Session(engine) as session:
        rows = session.exec(select(Activity).where(col(Activity.status).in_(["pending", "reversing"]))
                            .order_by(col(Activity.id).desc())).all()
        for row in rows:
            dest = Path(row.dest)
            src = Path(row.src) if row.src else None
            try:
                if not _path(cfg, dest) or (src and not _path(cfg, src)):
                    continue
                if row.status == "reversing":
                    if _check(cfg, row) != "restored":
                        continue
                    old = src or recovery(cfg, f"removed-{row.id}-{dest.name}")
                    _finish_reverse(session, row, old)
                elif (src is None or _matches(src, row.before)) and (
                        not os.path.lexists(dest) or (src == dest and row.before != row.after)):
                    # Original is intact, publication never happened.
                    row.status = "failed"
                elif (src and row.after and _matches(dest, row.after)
                      and (src == dest or not os.path.lexists(src))
                      and (not row.backup or _matches(recovery(cfg, row.backup), row.before))):
                    # An interrupted exclusive create has no prior identity. Never
                    # assume a matching file was ours when there is no source.
                    row.signature = file_signature(dest.stat())
                    _index(session, row.src, dest)
                    row.status = "done"
                else:
                    continue
                session.add(row)
                touched.extend([row.dest, row.src] if row.src else [row.dest])
            except (OSError, ValueError):
                continue
        session.commit()
    return touched
