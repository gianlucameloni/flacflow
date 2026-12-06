"""Persistent export history (DESIGN 12.5).

Every file FlacFlow wrote (and, when verification is on, verified) is recorded with its size,
mtime and sha256. The history outlives workspaces and cleanup; it feeds the "already exported"
badges, the detection of previous exports in other paths and the Settings -> Storico export page.
Forgetting history only deletes DB rows: it never touches a file.
"""

from __future__ import annotations

import hashlib
import os
import posixpath
import unicodedata
from bisect import bisect_left
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from sqlalchemy import Engine, case, func
from sqlmodel import Session, col, select

from ..db.models import ArchiveMove, Change, Changeset, HistoryFile, HistoryRun, Track, utcnow
from .export.profiles import DESTINATIONS, dest_label
from .paths import UnsafePathError, resolve_inside, split_zip_rel

CHUNK = 400
PRUNE_REASON_OVERWRITTEN = "sovrascritto da un export successivo"


def norm_key(path: str) -> str:
    """Case-insensitive, unicode-normalized path key (same logic as the export planner)."""
    return unicodedata.normalize("NFC", path).casefold()


def resolved_key(path: str | Path) -> str:
    """Comparison key of a file path: parent directory resolved (symlinks, ``..``), name kept,
    case-insensitive and NFC. Two spellings of the same file (e.g. through a symlinked legacy
    root, migration 0011 stores roots normalized but not resolved) get the same key."""
    p = Path(path)
    try:
        parent = Path(os.path.realpath(p.parent))
    except OSError:
        parent = p.parent
    return norm_key(str(parent / p.name))


def _identity(path: str | Path) -> tuple[int, int] | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_dev, st.st_ino


class TargetSet:
    """Every file the current export plans to write (all destinations, shared and skipped ones
    included), as resolved paths and, where the file exists, ``(st_dev, st_ino)`` identities.
    A previous export that is one of these is never deletable."""

    def __init__(self, paths: Iterable[str | Path]) -> None:
        self.paths = [str(p) for p in paths if p]
        self.keys = {resolved_key(p) for p in self.paths}
        self.ids: set[tuple[int, int]] = set()
        self.refresh()

    def refresh(self) -> None:
        """Re-read the identities (call after the files were written)."""
        self.ids = {i for p in self.paths if (i := _identity(p)) is not None}

    def hit(self, path: str | Path) -> bool:
        if resolved_key(path) in self.keys:
            return True
        ident = _identity(path)
        return ident is not None and ident in self.ids


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.isoformat()


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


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


def _chunks(items: Sequence[Any], n: int = CHUNK) -> Iterable[Sequence[Any]]:
    for i in range(0, len(items), n):
        yield items[i : i + n]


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
            old.removed_reason = PRUNE_REASON_OVERWRITTEN
            s.add(old)
        row = HistoryFile(run_id=run_id, **fields)
        s.add(row)
        s.commit()
        return row.id  # type: ignore[return-value]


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


def mark_removed(engine: Engine, ids: Iterable[int], reason: str) -> None:
    ids = list(ids)
    if not ids:
        return
    with Session(engine) as s:
        now = utcnow()
        for chunk in _chunks(ids):
            for row in s.exec(select(HistoryFile).where(col(HistoryFile.id).in_(list(chunk)))).all():
                if row.removed_at is None:
                    row.removed_at = now
                    row.removed_reason = reason
                    s.add(row)
        s.commit()


# ------------------------------------------------------------------ "already exported" marks


class ArchiveMap:
    """Where the originals went (DESIGN 12.7): turns a source path of a *later* workspace (the
    archive opened or mounted as a source) back into the path the export history knows.

    ``lookup`` finds the recorded moves whose archive-relative path is the given source path (or
    an ancestor of it). ``strict`` is True when the path starts with that archive-relative path
    (the archive folder is the source root); otherwise the archive-relative path only matches the
    tail of the source path (the archive is mounted at a parent of the archive folder), which
    callers must confirm by another identity (the audio MD5)."""

    def __init__(self, session: Session) -> None:
        self.moves = [
            m for m in session.exec(select(ArchiveMove).order_by(col(ArchiveMove.id).desc())).all()
            if m.archive_rel
        ]

    def __bool__(self) -> bool:
        return bool(self.moves)

    @staticmethod
    def is_zip(m: ArchiveMove) -> bool:
        """An archived ZIP (DESIGN 13.2): its members are ``<zip>!<inner>``."""
        return not m.is_dir and m.src_rel.lower().endswith(".zip")

    @staticmethod
    def _rest(rel: str, ar: str, is_dir: bool, strict: bool, sep: str = "/") -> str | None:
        if strict:
            if rel == ar:
                return ""
            return rel[len(ar):] if is_dir and rel.startswith(ar + sep) else None
        hay = "/" + rel
        needle = "/" + ar
        if hay.endswith(needle):
            return ""
        i = hay.find(needle + sep) if is_dir else -1
        return hay[i + len(needle):] if i >= 0 else None

    def lookup(self, rel: str, strict_only: bool = False) -> list[tuple[str, bool]]:
        out: list[tuple[str, bool]] = []
        for m in self.moves:
            for strict in (True, False):
                if not strict and strict_only:
                    continue
                z = self.is_zip(m)
                rest = self._rest(rel, m.archive_rel, m.is_dir or z, strict, "!" if z else "/")
                if rest is not None:
                    hit = (m.src_rel + rest, strict)
                    if hit not in out:
                        out.append(hit)
                    break
        return out

    def folder_aliases(self, folders: dict[str, datetime]) -> dict[str, datetime]:
        """The history folders (source-relative) that were archived, under their archive paths."""
        out: dict[str, datetime] = {}
        for m in self.moves:
            if m.is_dir:
                for f, d in folders.items():
                    if f == m.src_rel or f.startswith(m.src_rel + "/"):
                        key = m.archive_rel + f[len(m.src_rel):]
                        if key not in out or d > out[key]:
                            out[key] = d
            elif self.is_zip(m):
                for f, d in folders.items():
                    if f.startswith(m.src_rel + "!"):
                        key = m.archive_rel + f[len(m.src_rel):]
                        if key not in out or d > out[key]:
                            out[key] = d
            else:
                parent = posixpath.dirname(m.src_rel)
                if parent in folders:
                    key = posixpath.dirname(m.archive_rel)
                    if key not in out or folders[parent] > out[key]:
                        out[key] = folders[parent]
        return out


def _run_date():  # noqa: ANN202
    return func.coalesce(HistoryRun.finished_at, HistoryRun.started_at)


def exported_folders(session: Session) -> dict[str, datetime]:
    """Album folder (relative to the source) -> latest export date, over every recorded track."""
    rows = session.exec(
        select(HistoryFile.album_folder_rel, func.max(_run_date()))
        .join(HistoryRun, col(HistoryRun.id) == col(HistoryFile.run_id))
        .where(HistoryFile.kind == "track")
        .group_by(HistoryFile.album_folder_rel)
    ).all()
    out: dict[str, datetime] = {}
    for folder, dt in rows:
        if dt is not None:
            out[folder] = datetime.fromisoformat(dt) if isinstance(dt, str) else dt
    for key, d in ArchiveMap(session).folder_aliases(out).items():
        if key not in out or d > out[key]:
            out[key] = d
    return out


class FolderMatcher:
    """Answers "which of these exported album folders cover this source album directory"."""

    def __init__(self, exported: dict[str, datetime]) -> None:
        self.exported = exported
        self._sorted = sorted(exported)

    def match(self, album_dir: str) -> datetime | None:
        best: datetime | None = None
        # an exported folder that is the directory or one of its ancestors
        parts = album_dir.split("/") if album_dir else []
        for i in range(len(parts) + 1):
            f = "/".join(parts[:i])
            if f in self.exported and (f or not album_dir):  # '' only matches the root itself
                d = self.exported[f]
                best = d if best is None or d > best else best
        # an exported folder below the directory (the album folder is a disc-less parent)
        prefix = album_dir + "/" if album_dir else ""
        i = bisect_left(self._sorted, prefix)
        while i < len(self._sorted) and self._sorted[i].startswith(prefix) and prefix:
            d = self.exported[self._sorted[i]]
            best = d if best is None or d > best else best
            i += 1
        return best


def folder_badge(album_dirs: set[str], matcher: FolderMatcher) -> dict[str, Any] | None:
    """``{last_at, exported, total}`` for a folder given the album directories found under it."""
    if not album_dirs:
        return None
    dates = [d for d in (matcher.match(a) for a in album_dirs) if d is not None]
    if not dates:
        return None
    return {"last_at": iso(max(dates)), "exported": len(dates), "total": len(album_dirs)}


def album_exports(session: Session, src_rels_by_album: dict[int, list[str]]) -> dict[int, dict[str, Any]]:
    """Per workspace album: latest export date and how many of its tracks are in the history."""
    amap = ArchiveMap(session)
    alias = {  # rel in this workspace -> where the history knows it from (archived originals)
        r: hit[0][0]
        for rels in src_rels_by_album.values() for r in rels
        if amap and (hit := amap.lookup(r, strict_only=True))
    }
    all_rels = sorted({r for rels in src_rels_by_album.values() for r in rels} | set(alias.values()))
    seen: dict[str, datetime] = {}
    for chunk in _chunks(all_rels):
        for rel, dt in session.exec(
            select(HistoryFile.src_rel, func.max(_run_date()))
            .join(HistoryRun, col(HistoryRun.id) == col(HistoryFile.run_id))
            .where(HistoryFile.kind == "track", col(HistoryFile.src_rel).in_(list(chunk)))
            .group_by(HistoryFile.src_rel)
        ).all():
            if dt is not None:
                seen[rel] = datetime.fromisoformat(dt) if isinstance(dt, str) else dt
    for new, old in alias.items():
        if new not in seen and old in seen:
            seen[new] = seen[old]
    out: dict[int, dict[str, Any]] = {}
    for aid, rels in src_rels_by_album.items():
        hit = [seen[r] for r in rels if r in seen]
        if hit:
            out[aid] = {"at": iso(max(hit)), "tracks": len(hit)}
    return out


def modified_since_export(
    session: Session,
    workspace_id: int,
    undo_cursor: int,
    by_album: dict[int, list[Track]],
    exported: dict[int, dict[str, Any]],
) -> dict[int, int]:
    """Per exported album: how many tracks have an applied (not undone) overlay change newer than the
    album's latest export. An album edited only before its export is not listed."""
    out: dict[int, int] = {}
    if not exported:
        return out
    owner = {t.id: aid for aid, tracks in by_album.items() if aid in exported for t in tracks}
    latest: dict[int, datetime] = {}  # track id -> newest applied change
    ids = list(owner)
    for i in range(0, len(ids), CHUNK):
        for tid, when in session.exec(
            select(Change.track_id, func.max(Changeset.created_at))
            .join(Changeset, col(Changeset.id) == col(Change.changeset_id))
            .where(
                Changeset.workspace_id == workspace_id,
                Changeset.seq <= undo_cursor,
                col(Change.track_id).in_(ids[i : i + CHUNK]),
            )
            .group_by(Change.track_id)
        ).all():
            if when is not None:
                latest[tid] = datetime.fromisoformat(when) if isinstance(when, str) else when
                if latest[tid].tzinfo is None:
                    latest[tid] = latest[tid].replace(tzinfo=UTC)
    for tid, when in latest.items():
        aid = owner[tid]
        if when > datetime.fromisoformat(exported[aid]["at"]):
            out[aid] = out.get(aid, 0) + 1
    return out


# ------------------------------------------------------------------ previous exports


@dataclass
class PreviousExport:
    base_path: str
    history_id: int
    destination: str
    kind: str  # track | cover | extra | manifest | playlist
    album_id: int
    album_name: str
    track_id: int | None
    src_rel: str
    title: str
    old_path: str
    new_path: str
    state: str  # unchanged | modified | missing | target | outside
    exported_at: str | None
    size: int
    sha256: str
    match: str = "path"  # path (same source path) | md5 (probable: source folder moved/renamed)

    def view(self) -> dict[str, Any]:
        return {
            "id": self.history_id,
            "destination": self.destination,
            "base_path": self.base_path,
            "kind": self.kind,
            "album_id": self.album_id,
            "album_name": self.album_name,
            "track_id": self.track_id,
            "src_rel": self.src_rel,
            "title": self.title,
            "old_path": self.old_path,
            "new_path": self.new_path,
            "state": self.state,
            "exported_at": self.exported_at,
            "size": self.size,
            "match": self.match,
        }


def old_location(
    base_path: str, dest_path: str, roots: Sequence[Path] | None
) -> tuple[Path, Path] | None:
    """``(base, resolved file path)`` of a recorded file, or None when it is not safe to touch:
    the base must be inside an allowed root, the file inside the base (symlinks resolved)."""
    if not base_path or not dest_path.startswith("/"):
        return None
    try:
        base = Path(base_path).resolve()
        rel = PurePosixPath(dest_path).relative_to(PurePosixPath(base_path))
        if roots is not None and not any(
            base == r.resolve() or base.is_relative_to(r.resolve()) for r in roots
        ):
            return None
        return base, resolve_inside(base, rel.as_posix())
    except (OSError, UnsafePathError, ValueError):
        return None


def old_file_state(h: HistoryFile, roots: Sequence[Path] | None = None) -> str:
    """unchanged (size + sha256 as recorded) / modified / missing / outside (not under an allowed
    root: never touched), for a recorded file."""
    loc = old_location(h.base_path, h.dest_path, roots)
    if loc is None:
        return "outside"
    p = loc[1]
    try:
        if not os.path.lexists(h.dest_path):
            return "missing"
        if Path(h.dest_path).is_symlink() or not p.is_file():
            return "modified"
        st = p.stat()
    except OSError:
        return "modified"
    if st.st_size != h.size:
        return "modified"
    if st.st_mtime_ns == h.mtime_ns:
        return "unchanged"
    try:
        return "unchanged" if file_sha256(p) == h.sha256 else "modified"
    except OSError:
        return "modified"


def _latest_per_path(rows: Iterable[tuple[HistoryFile, datetime | None]]) -> dict[str, tuple[HistoryFile, datetime | None]]:
    best: dict[str, tuple[HistoryFile, datetime | None]] = {}
    for h, when in rows:
        k = resolved_key(h.dest_path)
        if k not in best or (h.id or 0) > (best[k][0].id or 0):
            best[k] = (h, when)
    return best


def find_previous(
    session: Session,
    destinations: Sequence[str],
    roots: Sequence[Path] | None,
    tracks: list[dict[str, Any]],
    covers: list[dict[str, Any]],
    *,
    source: Path | None = None,
    workspace_rels: Iterable[str] | None = None,
    all_targets: Iterable[str | Path] | None = None,
    aux: list[dict[str, Any]] | None = None,
) -> list[PreviousExport]:
    """Previous exports of the same source tracks (and album covers) in a path other than the
    planned one.

    ``tracks``: dicts ``{track_id, album_id, album_name, src_rel, src_path, title, planned:
    {dest: absolute path}}``; ``covers``: ``{album_id, album_name, folder_rel, planned: {dest:
    absolute path}}``; ``roots``: the allowed export roots; ``all_targets``: every file this
    export plans to write, over all destinations (default: the planned paths of tracks/covers).

    The match is by source path first. When the audio MD5 identifies the track unambiguously and
    the old source path no longer exists under ``source`` nor in the workspace (``workspace_rels``)
    the folder was moved or renamed: those rows carry ``match="md5"`` (probable) and are never
    deleted without explicit opt-in. A cover is attributed to an album only when it sits in the
    folder of one of THIS album's previous track exports.

    ``aux``: dicts ``{album_id, album_name, folder_rel, planned: {dest: [absolute paths]}}`` for
    the extra files and the manifest (DESIGN 13.7, 13.8). Their old copies are attributed to the
    album only when they sit inside the folder tree of THIS album's previous track exports (the
    folder itself or below it, e.g. a ``CD1`` subfolder), never above it.
    """
    dests = sorted(destinations)
    if all_targets is None:
        all_targets = [p for t in tracks for p in t["planned"].values()] + [
            p for c in covers for p in c["planned"].values()
        ]
    targets = TargetSet(all_targets)
    ws_rels = set(workspace_rels) if workspace_rels is not None else {t["src_rel"] for t in tracks}

    live = (col(HistoryFile.removed_at).is_(None), col(HistoryFile.destination).in_(dests))
    when = _run_date()

    def query(extra: Any) -> list[tuple[HistoryFile, datetime | None]]:
        return [
            (h, datetime.fromisoformat(w) if isinstance(w, str) else w)
            for h, w in session.exec(
                select(HistoryFile, when)
                .join(HistoryRun, col(HistoryRun.id) == col(HistoryFile.run_id))
                .where(*live, extra)
            ).all()
        ]

    def source_exists(rel: str) -> bool:
        if source is None:
            return False
        z = split_zip_rel(rel)  # a track inside a ZIP: the ZIP file is what must still exist
        try:
            return os.path.lexists(resolve_inside(source, z[0] if z else rel))
        except (OSError, UnsafePathError):
            return True  # cannot tell: be conservative

    by_src: dict[str, list[tuple[HistoryFile, datetime | None]]] = {}
    rels = sorted({t["src_rel"] for t in tracks})
    for chunk in _chunks(rels):
        for h, w in query((HistoryFile.kind == "track") & col(HistoryFile.src_rel).in_(list(chunk))):
            by_src.setdefault(h.src_rel, []).append((h, w))

    # archived originals (DESIGN 12.7): the track is the one the history knows under its old path,
    # because FlacFlow itself moved it. Exact (``match="path"``); when only the tail of the path
    # matches (archive mounted above the archive folder) the audio MD5 must agree as well.
    amap = ArchiveMap(session)
    if amap:
        for t in tracks:
            if t["src_rel"] in by_src:
                continue
            for old_rel, strict in amap.lookup(t["src_rel"]):
                group = query((HistoryFile.kind == "track") & (HistoryFile.src_rel == old_rel))
                if not group:
                    continue
                if not strict:
                    mine = streaminfo_md5(t["src_path"]) if t["src_path"] is not None else None
                    theirs = {h.src_md5 for h, _ in group if h.src_md5}
                    if not mine or theirs != {mine}:
                        continue
                by_src[t["src_rel"]] = group
                break

    # MD5 fallback: only for tracks without a path match, only when unambiguous, and only when the
    # old source path is gone (not under /source, not in the workspace)
    md5_matched: set[str] = set()
    md5_of: dict[int, str] = {}
    pending = [t for t in tracks if t["src_rel"] not in by_src]
    if pending:
        has_md5 = session.exec(
            select(func.count()).select_from(HistoryFile).where(
                *live, HistoryFile.kind == "track", col(HistoryFile.src_md5).is_not(None)
            )
        ).one()
        if has_md5:
            counts: dict[str, int] = {}
            for t in tracks:
                md5 = streaminfo_md5(t["src_path"]) if t["src_path"] is not None else None
                if md5:
                    md5_of[t["track_id"]] = md5
                    counts[md5] = counts.get(md5, 0) + 1
            wanted = sorted({md5_of[t["track_id"]] for t in pending if t["track_id"] in md5_of
                             and counts[md5_of[t["track_id"]]] == 1})
            by_md5: dict[str, list[tuple[HistoryFile, datetime | None]]] = {}
            for chunk in _chunks(wanted):
                for h, w in query((HistoryFile.kind == "track") & col(HistoryFile.src_md5).in_(list(chunk))):
                    by_md5.setdefault(h.src_md5 or "", []).append((h, w))
            for t in pending:
                md5 = md5_of.get(t["track_id"])
                group = by_md5.get(md5 or "")
                if not (group and counts.get(md5 or "") == 1):
                    continue
                old_rels = {h.src_rel for h, _ in group}
                if len(old_rels) != 1:
                    continue
                old_rel = next(iter(old_rels))
                if old_rel in ws_rels or source_exists(old_rel):
                    continue  # that source album still exists: not "moved"
                by_src[t["src_rel"]] = group  # attributed to this track by audio identity
                md5_matched.add(t["src_rel"])

    out: list[PreviousExport] = []
    state_cache: dict[str, str] = {}

    def state_of(h: HistoryFile) -> str:
        if targets.hit(h.dest_path):
            return "target"
        k = resolved_key(h.dest_path)
        if k not in state_cache:
            state_cache[k] = old_file_state(h, roots)
        return state_cache[k]

    # (album, destination) -> directory (resolved key) -> True when every supporting row is md5
    album_dirs: dict[tuple[int, str], dict[str, bool]] = {}
    for t in tracks:
        group = by_src.get(t["src_rel"], [])
        is_md5 = t["src_rel"] in md5_matched
        for d in dests:
            new = t["planned"].get(d, "")
            if not new:
                continue
            new_key = resolved_key(new)
            latest = _latest_per_path((h, w) for h, w in group if h.destination == d)
            for key, (h, w) in sorted(latest.items()):
                dirs = album_dirs.setdefault((t["album_id"], d), {})
                dk = resolved_key(posixpath.dirname(h.dest_path) + "/x")
                dirs[dk] = dirs.get(dk, True) and is_md5
                if key == new_key:
                    continue
                out.append(PreviousExport(
                    h.base_path, h.id, d, "track", t["album_id"], t["album_name"],  # type: ignore[arg-type]
                    t["track_id"], t["src_rel"], t["title"], h.dest_path, new,
                    state_of(h), iso(w), h.size, h.sha256, "md5" if is_md5 else "path",
                ))

    # archived album folders: the covers were recorded under the old folder
    folder_of: dict[str, str] = {}
    if amap:
        for c in covers:
            hit = amap.lookup(c["folder_rel"], strict_only=True)
            if hit:
                folder_of[c["folder_rel"]] = hit[0][0]
    folders = sorted({folder_of.get(c["folder_rel"], c["folder_rel"]) for c in covers})
    by_folder: dict[str, list[tuple[HistoryFile, datetime | None]]] = {}
    for chunk in _chunks(folders):
        for h, w in query((HistoryFile.kind == "cover") & col(HistoryFile.album_folder_rel).in_(list(chunk))):
            by_folder.setdefault(h.album_folder_rel, []).append((h, w))
    by_aux_folder: dict[str, list[tuple[HistoryFile, datetime | None]]] = {}
    if aux:
        for a in aux:
            if amap and a["folder_rel"] not in folder_of:
                hit = amap.lookup(a["folder_rel"], strict_only=True)
                if hit:
                    folder_of[a["folder_rel"]] = hit[0][0]
        afolders = sorted({folder_of.get(a["folder_rel"], a["folder_rel"]) for a in aux})
        for chunk in _chunks(afolders):
            for h, w in query(
                col(HistoryFile.kind).in_(("extra", "manifest", "playlist"))
                & col(HistoryFile.album_folder_rel).in_(list(chunk))
            ):
                by_aux_folder.setdefault(h.album_folder_rel, []).append((h, w))
    for c in covers:
        qfolder = folder_of.get(c["folder_rel"], c["folder_rel"])
        for d in dests:
            new = c["planned"].get(d, "")
            if not new:
                continue
            new_key = resolved_key(new)
            dirs = album_dirs.get((c["album_id"], d), {})
            rows = [
                (h, w) for h, w in by_folder.get(qfolder, [])
                if h.destination == d
                and resolved_key(posixpath.dirname(h.dest_path) + "/x") in dirs
            ]
            for key, (h, w) in sorted(_latest_per_path(rows).items()):
                if key == new_key:
                    continue
                is_md5 = dirs[resolved_key(posixpath.dirname(h.dest_path) + "/x")]
                out.append(PreviousExport(
                    h.base_path, h.id, d, "cover", c["album_id"], c["album_name"],  # type: ignore[arg-type]
                    None, "", "cover.jpg", h.dest_path, new, state_of(h), iso(w),
                    h.size, h.sha256, "md5" if is_md5 else "path",
                ))
    for a in aux or []:
        qfolder = folder_of.get(a["folder_rel"], a["folder_rel"])
        if qfolder not in by_aux_folder:
            continue
        for d in dests:
            planned = a["planned"].get(d)
            dirs = album_dirs.get((a["album_id"], d))
            if not planned or not dirs:
                continue
            new_keys = {resolved_key(p) for p in planned}
            dkeys = {k[:-2] for k in dirs}  # the "/x" marker added above
            root = posixpath.commonpath(sorted(dkeys)) if len(dkeys) > 1 else next(iter(dkeys))
            exact = len(dkeys) > 1 and (root in ("", "/") or any(
                root == resolved_key(h.base_path + "/x")[:-2] for h, _ in by_aux_folder[qfolder]
            ))
            rows = []
            for h, w in by_aux_folder[qfolder]:
                if h.destination != d:
                    continue
                hd = resolved_key(posixpath.dirname(h.dest_path) + "/x")[:-2]
                if hd in dkeys or (not exact and (hd == root or hd.startswith(root + "/"))):
                    rows.append((h, w))
            for key, (h, w) in sorted(_latest_per_path(rows).items()):
                if key in new_keys:
                    continue
                is_md5 = all(dirs.values())
                out.append(PreviousExport(
                    h.base_path, h.id, d, h.kind, a["album_id"], a["album_name"],  # type: ignore[arg-type]
                    None, "", posixpath.basename(h.dest_path), h.dest_path,
                    sorted(planned)[0], state_of(h), iso(w), h.size, h.sha256,
                    "md5" if is_md5 else "path",
                ))
    return out


def prune_empty_dirs(start: Path, root: Path) -> list[str]:
    """Remove now-empty directories from ``start`` upwards, never ``root`` itself or above."""
    removed: list[str] = []
    root = root.resolve()
    cur = start.resolve() if start.exists() else start
    while cur != root and cur.is_relative_to(root):
        try:
            cur.rmdir()  # only succeeds when empty
        except OSError:
            break
        removed.append(str(cur.relative_to(root)))
        cur = cur.parent
    return removed


def delete_previous_file(
    h: PreviousExport,
    roots: Sequence[Path] | None = None,
    forbid: Callable[[Path], str | None] | None = None,
    targets: TargetSet | None = None,
) -> tuple[str, str | None]:
    """``(outcome, reason)``; outcome is deleted / gone / kept / failed. The sha256 is checked
    again right before the unlink; empty folders are pruned up to (never including) the base path
    the file was written under."""
    loc = old_location(h.base_path, h.old_path, roots)
    if loc is None:
        return "kept", "Fuori dalle radici di export consentite"
    base, p = loc
    if forbid is not None and (why := forbid(p.parent)) is not None:
        return "kept", why
    if targets is not None and (targets.hit(h.old_path) or targets.hit(p)):
        return "kept", "È il percorso di un file di questo export"
    try:
        if not os.path.lexists(h.old_path):
            return "gone", "Già rimosso"
        if Path(h.old_path).is_symlink() or not p.is_file():
            return "kept", "Non è un file regolare"
        if p.stat().st_size != h.size or file_sha256(p) != h.sha256:
            return "kept", "Modificato dopo l'export"
        p.unlink()
    except OSError as exc:
        return "failed", f"{type(exc).__name__}: {exc}"
    prune_empty_dirs(p.parent, base)
    return "deleted", None


# ------------------------------------------------------------------ browsing / forgetting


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
    audits: dict[int, dict[str, int]] = {}
    for rid, state, n in session.exec(
        select(HistoryFile.run_id, HistoryFile.audit_state, func.count())
        .where(col(HistoryFile.audit_state).is_not(None), col(HistoryFile.removed_at).is_(None))
        .group_by(HistoryFile.run_id, HistoryFile.audit_state)
    ).all():
        audits.setdefault(rid, {})[state] = int(n)
    out = []
    for r in runs:
        counts = {}
        for d in DESTINATIONS:
            tot, rem = stats.get((r.id, d), [0, 0])  # type: ignore[arg-type]
            if tot:
                counts[d] = {"files": tot, "removed": rem, "present": tot - rem}
                if d == "opus":
                    counts[d]["label"] = labels.get(r.id) or "Opus/AAC"
        out.append({
            "id": r.id,
            "finished_at": iso(r.finished_at or r.started_at),
            "workspace_rel": r.workspace_rel,
            "profile_name": r.profile_name,
            "destinations": r.destinations,
            "counts": counts,
            "archived": archived.get(r.id, 0),
            "audit": audits.get(r.id, {}),
        })
    return out


def file_view(h: HistoryFile) -> dict[str, Any]:
    return {
        "id": h.id,
        "kind": h.kind,
        "destination": h.destination,
        "label": dest_label(h.destination, None, h.dest_path),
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
        "audit_state": h.audit_state,
        "audit_at": iso(h.audit_at),
        "audit_detail": h.audit_detail,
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


