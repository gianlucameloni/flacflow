"""Export history (DESIGN 12.5, 14.5): informational only.

Every file FlacFlow wrote (and, when verification is on, verified) is recorded with its size,
mtime and sha256, together with the cleanup's archive moves. Previews and the Inbox can show earlier matches for
review. The Library reuses checksums from verified exports to avoid reading those files again.
History alone never changes a purchase or authorises a write. Entries
older than the retention setting are deleted at startup and once a day. Forgetting history only
deletes database rows: it never touches a file.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import threading
from collections import defaultdict
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, case, func
from sqlmodel import Session, col, select

from ..db.models import ArchiveMove, HistoryFile, HistoryRun, utcnow
from ..i18n import LocalizedValueError, Msg
from ..settings import Settings
from . import library_listening
from .export import profiles as prof
from .export.destinations import inside_allowed_root
from .export.profiles import DESTINATIONS, dest_label
from .paths import resolve_inside

PRUNE_REASON_OVERWRITTEN = "history.pruned_overwritten"
SETTING_RETENTION = "history_retention_days"
DEFAULT_RETENTION_DAYS = 90
MAX_RETENTION_DAYS = 36500
PRUNE_INTERVAL_S = 24 * 3600


def get_retention_days(session: Session) -> int:
    v = prof.get_setting(session, SETTING_RETENTION, DEFAULT_RETENTION_DAYS)
    ok = isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= MAX_RETENTION_DAYS
    return v if ok else DEFAULT_RETENTION_DAYS


def validate_retention_days(v: Any) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= MAX_RETENTION_DAYS:
        raise LocalizedValueError(Msg("history.retention_invalid", max=MAX_RETENTION_DAYS))
    return v


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.isoformat()


def file_sha256(path: Path, *, check: Callable[[], None] | None = None) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            if check:
                check()
            h.update(chunk)
    return h.hexdigest()


def verified_digests(session: Session, root: Path) -> dict[str, tuple[int, int, str]]:
    """``path: (size, mtime_ns, sha256)`` for exports under ``root``. Callers compare size and mtime first."""
    rows = session.exec(
        select(HistoryFile.dest_path, HistoryFile.size, HistoryFile.mtime_ns, HistoryFile.sha256)
        .where(HistoryFile.kind == "track", HistoryFile.status == "verified", col(HistoryFile.removed_at).is_(None),
               func.length(HistoryFile.sha256) == 64,
               col(HistoryFile.dest_path).startswith(f"{root}{os.sep}", autoescape=True))
        .order_by(col(HistoryFile.id))
    )
    return {path: (size, mtime, sha) for path, size, mtime, sha in rows}


def fingerprint(path: Path) -> tuple[int, int, str]:
    """``(size, mtime_ns, sha256)`` of the file as it is now."""
    sha = file_sha256(path)
    st = path.stat()
    return st.st_size, st.st_mtime_ns, sha


def streaminfo_md5(path: Path) -> str | None:
    """Hex STREAMINFO audio MD5 of a FLAC file; None when absent (all zero) or unreadable."""
    from mutagen.flac import FLAC

    try:
        v = int(FLAC(path).info.md5_signature or 0)
    except Exception:  # noqa: BLE001 - not a FLAC / unreadable
        return None
    return f"{v:032x}" if v else None


# ------------------------------------------------------------------ recording


def start_run(session: Session, workspace_rel: str, profile_name: str, destinations: list[str]) -> int:
    run = HistoryRun(
        workspace_rel=workspace_rel, profile_name=profile_name, destinations=list(destinations)
    )
    session.add(run)
    session.flush()
    return run.id  # type: ignore[return-value]


def record_file(engine: Engine, run_id: int, **fields: Any) -> int:
    """Insert one history file; older live rows for the very same destination path are marked
    as overwritten (the file on disk is the new one now)."""
    with Session(engine) as s:
        now = utcnow()
        for old in s.exec(
            select(HistoryFile).where(
                HistoryFile.destination == fields["destination"],
                HistoryFile.dest_path == fields["dest_path"],
                col(HistoryFile.removed_at).is_(None),
            )
        ).all():
            old.removed_at = now
            old.removed_reason = Msg(PRUNE_REASON_OVERWRITTEN)
            s.add(old)
        row = HistoryFile(run_id=run_id, **fields)
        s.add(row)
        s.commit()
        return row.id  # type: ignore[return-value]


RESTRUCTURE = "restructure"  # destination / kind of the informational entry of Applica struttura


def record_restructure(
    engine: Engine, folder: str, template: str, moves: list[dict[str, Any]], started_at: datetime
) -> int | None:
    """Informational entry for an *Applica struttura* run (DESIGN 14.7): one run whose files are
    the paths FlacFlow moved (``dest_path`` = new absolute path, ``src_rel`` = old absolute path).
    No schema change: it reuses the run and file tables with ``destination = "restructure"``.
    Nothing reads it back. Returns the run id (None when nothing was moved)."""
    if not moves:
        return None
    with Session(engine) as s:
        run = HistoryRun(
            workspace_rel=folder, profile_name=Msg("history.restructure", template=template),
            destinations=[RESTRUCTURE], started_at=started_at, finished_at=utcnow(),
        )
        s.add(run)
        s.flush()
        for m in moves:
            s.add(HistoryFile(
                run_id=run.id, kind=m.get("kind", "track"), destination=RESTRUCTURE,
                dest_path=m["to"], base_path=folder, size=int(m.get("size", 0)), src_rel=m["from"],
                album_title=m.get("album", ""), album_artist=m.get("artist", ""), status="written",
            ))
        s.commit()
        return run.id


def record_automatic(engine: Engine, workspace_rel: str, profile_name: str, outcome: Any) -> int:
    """Informational entry of an automatic run that stopped (DESIGN 14.11): nothing was written, so
    it has no files; ``auto_outcome`` says why. Nothing reads it back."""
    with Session(engine) as s:
        run = HistoryRun(
            workspace_rel=workspace_rel, profile_name=profile_name, destinations=[],
            finished_at=utcnow(), automatic=True, auto_outcome=outcome,
        )
        s.add(run)
        s.commit()
        return run.id  # type: ignore[return-value]


def mark_automatic(engine: Engine, run_id: int, outcome: Any) -> None:
    """Flag an export run as produced by the automatic mode (information only)."""
    with Session(engine) as s:
        run = s.get(HistoryRun, run_id)
        if run is not None:
            run.automatic, run.auto_outcome = True, outcome
            s.add(run)
            s.commit()


def finish_run(engine: Engine, run_id: int) -> None:
    """Stamp the end time; a run that recorded nothing leaves no trace."""
    with Session(engine) as s:
        run = s.get(HistoryRun, run_id)
        if run is None:
            return
        n = s.exec(select(func.count()).select_from(HistoryFile).where(HistoryFile.run_id == run_id)).one()
        if not n:
            s.delete(run)
        else:
            run.finished_at = utcnow()
            s.add(run)
        s.commit()


def close_orphan_runs(engine: Engine) -> None:
    """After a restart: runs left open are stamped (or dropped when empty)."""
    with Session(engine) as s:
        ids = [r.id for r in s.exec(select(HistoryRun).where(col(HistoryRun.finished_at).is_(None))).all()]
    for rid in ids:
        finish_run(engine, rid)  # type: ignore[arg-type]




def run_views(session: Session) -> list[dict[str, Any]]:
    runs = session.exec(select(HistoryRun).order_by(col(HistoryRun.id).desc())).all()
    stats: dict[tuple[int, str], list[int]] = {}
    for rid, dest, total, removed in session.exec(
        select(
            HistoryFile.run_id,
            HistoryFile.destination,
            func.count(),
            func.sum(case((col(HistoryFile.removed_at).is_not(None), 1), else_=0)),
        ).group_by(HistoryFile.run_id, HistoryFile.destination)
    ).all():
        stats[(rid, dest)] = [int(total), int(removed or 0)]
    archived: dict[int, int] = {}
    for hid, n in session.exec(
        select(ArchiveMove.history_run_id, func.count())
        .where(col(ArchiveMove.history_run_id).is_not(None))
        .group_by(ArchiveMove.history_run_id)
    ).all():
        archived[hid] = int(n)
    labels: dict[int, str] = {}
    for rid, path in session.exec(
        select(HistoryFile.run_id, func.min(HistoryFile.dest_path)).where(
            HistoryFile.destination == "opus", HistoryFile.kind == "track"
        ).group_by(HistoryFile.run_id)
    ).all():
        labels[rid] = dest_label("opus", None, path)
    out = []
    for r in runs:
        counts = {}
        for d in DESTINATIONS:
            tot, rem = stats.get((r.id, d), [0, 0])  # type: ignore[arg-type]
            if tot:
                counts[d] = {"files": tot, "removed": rem, "present": tot - rem}
                if d == "opus":
                    counts[d]["label"] = labels.get(r.id) or dest_label("opus")
                elif d == "flac_lite":
                    counts[d]["label"] = dest_label(d)
        is_restructure = list(r.destinations) == [RESTRUCTURE]
        out.append({
            "id": r.id,
            "kind": "restructure" if is_restructure else "export",
            "restructured": stats.get((r.id, RESTRUCTURE), [0, 0])[0],
            "finished_at": iso(r.finished_at or r.started_at),
            "workspace_rel": r.workspace_rel,
            "profile_name": r.profile_name,
            "destinations": r.destinations,
            "counts": counts,
            "archived": archived.get(r.id, 0),
            "automatic": r.automatic,
            "auto_outcome": r.auto_outcome,
        })
    return out


def file_view(h: HistoryFile) -> dict[str, Any]:
    return {
        "id": h.id,
        "kind": h.kind,
        "destination": h.destination,
        "label": Msg("history.moved") if h.destination == RESTRUCTURE else dest_label(h.destination, None, h.dest_path),
        "dest_path": h.dest_path,
        "base_path": h.base_path,
        "size": h.size,
        "sha256": h.sha256,
        "src_rel": h.src_rel,
        "album_title": h.album_title,
        "album_artist": h.album_artist,
        "album_folder_rel": h.album_folder_rel,
        "status": h.status,
        "removed_at": iso(h.removed_at),
        "removed_reason": h.removed_reason,
    }


def archive_views(session: Session, limit: int = 500) -> list[dict[str, Any]]:
    rows = session.exec(
        select(ArchiveMove).order_by(col(ArchiveMove.id).desc()).limit(limit)
    ).all()
    return [
        {
            "id": m.id,
            "moved_at": iso(m.moved_at),
            "export_run_id": m.export_run_id,
            "history_run_id": m.history_run_id,
            "from": m.src_rel,
            "to": m.archived_path,
            "kind": "folder" if m.is_dir else "file",
            "files": m.files,
            **({"archive_only": True} if m.archive_only else {}),
            **({"copy_only": True} if m.copy_only else {}),
        }
        for m in rows
    ]


def forget_run(session: Session, run_id: int) -> bool:
    run = session.get(HistoryRun, run_id)
    if run is None:
        return False
    for m in session.exec(select(ArchiveMove).where(ArchiveMove.history_run_id == run_id)).all():
        session.delete(m)
    for f in session.exec(select(HistoryFile).where(HistoryFile.run_id == run_id)).all():
        session.delete(f)
    session.delete(run)
    session.commit()
    return True


def forget_all(session: Session) -> int:
    n = 0
    for f in session.exec(select(HistoryFile)).all():
        session.delete(f)
        n += 1
    for r in session.exec(select(HistoryRun)).all():
        session.delete(r)
    for m in session.exec(select(ArchiveMove)).all():
        session.delete(m)
    session.commit()
    return n



# ------------------------------------------------------------------ retention (14.5)


def prune_old(engine: Engine, now: datetime | None = None) -> int:
    """Delete the runs (with their files and archive moves) older than the retention setting;
    returns how many runs went. 0 days = keep everything."""
    with Session(engine) as s:
        days = get_retention_days(s)
        if days == 0:
            return 0
        cutoff = (now or utcnow()) - timedelta(days=days)
        cutoff = cutoff.replace(tzinfo=None) if cutoff.tzinfo else cutoff
        n = 0
        for r in s.exec(select(HistoryRun)).all():
            when = r.finished_at or r.started_at
            when = when.replace(tzinfo=None) if when.tzinfo else when
            if when < cutoff:
                for m in s.exec(select(ArchiveMove).where(ArchiveMove.history_run_id == r.id)).all():
                    s.delete(m)
                for f in s.exec(select(HistoryFile).where(HistoryFile.run_id == r.id)).all():
                    s.delete(f)
                s.delete(r)
                n += 1
        for m in s.exec(select(ArchiveMove).where(col(ArchiveMove.history_run_id).is_(None))).all():
            when = m.moved_at.replace(tzinfo=None) if m.moved_at.tzinfo else m.moved_at
            if when < cutoff:
                s.delete(m)
        s.commit()
        return n


class RetentionPruner:
    """Prunes at startup and then once a day, on a daemon thread."""

    def __init__(self, engine: Engine, interval: float = PRUNE_INTERVAL_S, *, settings=None) -> None:
        self.settings = settings
        self.engine = engine
        self.interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="history-prune", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        t = self._thread
        if t is not None:
            t.join(timeout=5)
        self._thread = None

    def _loop(self) -> None:
        while not self._stop.is_set():
            with contextlib.suppress(Exception):
                prune_old(self.engine)
            with contextlib.suppress(Exception):
                library_listening.prune(self.engine)
            if self.settings is not None:
                from . import activity

                with contextlib.suppress(Exception):
                    activity.prune(self.engine, self.settings)
            self._stop.wait(self.interval)


def previous_exports(session: Session, sources: list[str]) -> Iterator[HistoryFile]:
    """Read prior track paths for informational notices only."""
    for start in range(0, len(sources), 500):
        rows = session.exec(select(HistoryFile).where(
            col(HistoryFile.src_rel).in_(sources[start:start + 500]),
            col(HistoryFile.removed_at).is_(None), HistoryFile.kind == "track",
        ).order_by(col(HistoryFile.id).desc()))
        yield from rows


def matching_output_path(
    session: Session, *, source: str, destination: str, profile: str, base: Path, dest: Path,
    md5: str | None, size: int, different_path: bool,
) -> str | None:
    """Historical context for the read-only report. Verify the current file before displaying it."""
    from .paths import UnsafePathError, resolve_inside

    records = session.exec(
        select(HistoryFile, HistoryRun)
        .join(HistoryRun, col(HistoryRun.id) == col(HistoryFile.run_id))
        .where(
            HistoryFile.src_rel == source,
            HistoryFile.kind == "track",
            HistoryFile.destination == destination,
            HistoryFile.base_path == str(base),
            col(HistoryFile.removed_at).is_(None),
        )
        .order_by(col(HistoryFile.id).desc())
    )
    for old, run in records:
        same_path = old.dest_path == str(dest)
        if run.profile_name != profile or not old.sha256 or same_path == different_path:
            continue
        if different_path and (
            old.src_md5 != md5 if old.src_md5 else old.src_size != size
        ):
            continue
        try:
            path = resolve_inside(base, Path(old.dest_path).relative_to(base).as_posix())
            if (
                path.is_file()
                and path.stat().st_size == old.size
                and file_sha256(path) == old.sha256
            ):
                return path.relative_to(base).as_posix()
        except (OSError, ValueError, UnsafePathError, RuntimeError):
            continue
    return None


def matching_previous_sources(
    session: Session, settings: Settings, files: dict[str, tuple[int, int]],
    check: Callable[[], None], on_file: Callable[[int, str], None], *, issues: dict[str, list[str]] | None = None,
) -> set[str]:
    """Count each source once, even with multiple historical destinations or none."""
    found: set[str] = set()
    paths = list(files)
    for start in range(0, len(paths), 500):
        check()
        batch = paths[start:start + 500]
        outputs: dict[str, list[HistoryFile]] = defaultdict(list)
        for old in previous_exports(session, batch):
            outputs[old.src_rel].append(old)
        for index, rel in enumerate(batch, start):
            on_file(index, rel)
            issue = _previous_source_issue(settings, rel, files[rel], outputs[rel], check)
            if issue is None:
                found.add(rel)
            elif issues is not None:
                # The review covers the entire Inbox. Bound the examples returned per purchase.
                examples = issues.setdefault(issue, [])
                if len(examples) < 5:
                    examples.append(rel)
    return found


def _previous_source_issue(
    settings: Settings, rel: str, stamp: tuple[int, int], outputs: list[HistoryFile],
    check: Callable[[], None],
) -> str | None:
    """Report one failed check only if no verified destination still matches."""
    issue = "unmatched"
    for old in outputs:
        check()
        if old.status != "verified" or not old.sha256 or not old.src_md5:
            continue
        if not rel.lower().endswith(".flac") or old.src_size != stamp[0]:
            continue
        try:
            src = resolve_inside(settings.source, rel)
            base = Path(old.base_path)
            dest = resolve_inside(base, Path(old.dest_path).relative_to(base).as_posix())
            if not inside_allowed_root(settings, dest) or dest.is_relative_to(settings.source.resolve()) or not src.is_file():
                continue
            stat = src.stat()
            if (stat.st_size, stat.st_mtime_ns) != stamp or stat.st_mtime_ns > old.mtime_ns:
                continue
            if streaminfo_md5(src) != old.src_md5:
                continue
            if not dest.is_file():
                issue = "unavailableOutput"
                continue
            if dest.stat().st_size == old.size and file_sha256(dest, check=check) == old.sha256:
                return None
            issue = "changedOutput"
        except (OSError, ValueError, RuntimeError):
            continue
    return issue
