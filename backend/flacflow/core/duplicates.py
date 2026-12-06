"""Duplicate purchase detection (DESIGN 13.10).

A track whose audio MD5 (STREAMINFO, never the all-zero one) is already in the export history
under a DIFFERENT source path was probably bought twice (or the album was re-downloaded). This is
information only: it never blocks anything. Same path (a re-export) and originals that FlacFlow
itself moved to the archive (DESIGN 12.7) are not duplicates.

The source side reads ``Track.audio_md5`` (stored at load time; older workspaces fill it in lazily),
the history side uses the index on ``HistoryFile.src_md5``.
"""

from __future__ import annotations

import os
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlmodel import Session, col, select

from ..db.models import HistoryFile, HistoryRun, Track
from ..settings import Settings
from . import history as hist
from . import sources
from .export.profiles import dest_label
from .paths import UnsafePathError

MAX_FILES = 12  # files listed per match (the count says how many there are)


def ensure_md5(session: Session, settings: Settings, tracks: Iterable[Track]) -> dict[int, str]:
    """``{track id: md5 hex}`` for the tracks that have an audio MD5; fills ``Track.audio_md5``
    for the ones that were loaded before the column existed."""
    out: dict[int, str] = {}
    dirty = False
    for t in tracks:
        if t.audio_md5 is None:
            try:
                path: Path | None = sources.resolve_source(settings, t.rel_path)
            except (UnsafePathError, OSError):
                path = None
            if path is None or not path.exists():
                continue  # unknown right now: try again next time
            t.audio_md5 = hist.streaminfo_md5(path) or ""
            session.add(t)
            dirty = True
        if t.audio_md5:
            out[t.id] = t.audio_md5  # type: ignore[index]
    if dirty:
        session.commit()
    return out


def _matches(
    session: Session, tracks: list[Track], md5s: dict[int, str]
) -> dict[int, list[tuple[HistoryFile, datetime | None]]]:
    """Per track id: the history rows with the same audio MD5 under another source path."""
    if not md5s:
        return {}
    amap = hist.ArchiveMap(session)
    by_md5: dict[str, list[tuple[HistoryFile, datetime | None]]] = defaultdict(list)
    when = hist._run_date()  # noqa: SLF001
    for chunk in hist._chunks(sorted(set(md5s.values()))):  # noqa: SLF001
        for h, w in session.exec(
            select(HistoryFile, when)
            .join(HistoryRun, col(HistoryRun.id) == col(HistoryFile.run_id))
            .where(HistoryFile.kind == "track", col(HistoryFile.src_md5).in_(list(chunk)))
        ).all():
            by_md5[h.src_md5 or ""].append((h, datetime.fromisoformat(w) if isinstance(w, str) else w))
    out: dict[int, list[tuple[HistoryFile, datetime | None]]] = {}
    for t in tracks:
        m = md5s.get(t.id)  # type: ignore[arg-type]
        if not m or m not in by_md5:
            continue
        same = {t.rel_path}
        if amap:  # an original FlacFlow archived: the history knows it under its old path
            same.update(old for old, _ in amap.lookup(t.rel_path, strict_only=True))
        rows = [(h, w) for h, w in by_md5[m] if h.src_rel not in same]
        if rows:
            out[t.id] = rows  # type: ignore[index]
    return out


def _group(
    album_tracks: list[Track], per_track: dict[int, list[tuple[HistoryFile, datetime | None]]]
) -> dict[str, dict[str, Any]]:
    """Matches of one album grouped by the source folder they were exported from."""
    groups: dict[str, dict[str, Any]] = {}
    for t in album_tracks:
        seen_folders: set[str] = set()
        for h, w in per_track.get(t.id, []):  # type: ignore[arg-type]
            g = groups.setdefault(h.album_folder_rel, {
                "folder": h.album_folder_rel, "album_title": h.album_title,
                "album_artist": h.album_artist, "at": None, "track_ids": set(), "rows": [],
            })
            if h.album_folder_rel not in seen_folders:
                g["track_ids"].add(t.id)
                seen_folders.add(h.album_folder_rel)
            g["rows"].append(h)
            if w is not None and (g["at"] is None or w > g["at"]):
                g["at"] = w
    return groups


def duplicate_albums(
    session: Session, settings: Settings, by_album: dict[int, list[Track]]
) -> dict[int, dict[str, Any]]:
    """Cheap per-album summary for the workspace list: ``{album_id: {tracks, from: [...]}}``."""
    tracks = [t for ts in by_album.values() for t in ts]
    md5s = ensure_md5(session, settings, tracks)
    per_track = _matches(session, tracks, md5s)
    out: dict[int, dict[str, Any]] = {}
    for aid, ts in by_album.items():
        groups = _group(ts, per_track)
        if not groups:
            continue
        ids = set().union(*(g["track_ids"] for g in groups.values()))
        out[aid] = {
            "tracks": len(ids),
            "from": [
                {"folder": g["folder"], "album": " — ".join(x for x in (g["album_artist"], g["album_title"]) if x),
                 "at": hist.iso(g["at"])}
                for g in sorted(groups.values(), key=lambda g: g["at"] or datetime.min, reverse=True)[:3]
            ],
        }
    return out


def duplicate_purchases(
    session: Session, settings: Settings, by_album: dict[int, list[Track]]
) -> dict[int, list[dict[str, Any]]]:
    """Detailed matches for the plan: per workspace album one entry per previous source album,
    with the files it produced and whether they are still there."""
    tracks = [t for ts in by_album.values() for t in ts]
    md5s = ensure_md5(session, settings, tracks)
    per_track = _matches(session, tracks, md5s)
    out: dict[int, list[dict[str, Any]]] = {}
    for aid, ts in by_album.items():
        for g in sorted(_group(ts, per_track).values(), key=lambda g: g["at"] or datetime.min, reverse=True):
            files: dict[str, dict[str, Any]] = {}
            for h in g["rows"]:
                files.setdefault(h.dest_path, {
                    "destination": h.destination, "label": dest_label(h.destination, None, h.dest_path),
                    "path": h.dest_path, "removed": h.removed_at is not None,
                })
            listed = list(files.values())[:MAX_FILES]
            for f in listed:
                f["status"] = (
                    "rimosso" if f["removed"]
                    else "presente" if os.path.exists(f["path"]) else "mancante"
                )
                del f["removed"]
            out.setdefault(aid, []).append({
                "folder": g["folder"], "album_title": g["album_title"], "album_artist": g["album_artist"],
                "at": hist.iso(g["at"]), "tracks": len(g["track_ids"]), "total": len(ts),
                "files": listed, "files_total": len(files),
            })
    return out
