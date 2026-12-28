"""Shared and personal playlists and favorites for verified exports in the Library index."""

from __future__ import annotations

import os
import time
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlmodel import Session, col, select

from ..db.models import LibraryAlbum, LibrarySharedFavorite, LibrarySharedPlaylist, LibraryTrack
from . import library_playlist, subsonic_catalog
from .library import Access
from .library_media import AUDIO_MIME
from .versions import normalized

TRACK_LIMIT = 5000
NAME_LIMIT = 120
COMMENT_LIMIT = 1000


class DuplicateName(ValueError):
    pass


class ConcurrentEdit(ValueError):
    pass


@dataclass(frozen=True)
class Export:
    track: LibraryTrack
    album: LibraryAlbum


def _now() -> int:
    return time.time_ns() // 1_000_000


def formatted_time(value: int) -> str:
    return datetime.fromtimestamp(value / 1000, UTC).isoformat()


def exports(session: Session, access: Access, ids: Iterable[int]) -> dict[int, Export]:
    """Resolve current exports without returning paths or private catalog metadata to clients."""
    ids = set(ids)
    if not ids:
        return {}
    roots: dict[int | None, Path | None] = {}
    rows = library_playlist.indexed_tracks().where(col(LibraryTrack.id).in_(library_playlist.selected(ids)))
    result = {}
    for track, album, folder in session.exec(rows).yield_per(256):
        if folder.id not in roots:
            roots[folder.id] = subsonic_catalog.export_root(access, folder, track_only=True)
        path = access.file(roots[folder.id], track.path, track.signature)
        if path is not None and path.suffix.lower() in AUDIO_MIME and os.access(path, os.R_OK):
            result[track.id] = Export(track, album)
    return result


def require_exports(session: Session, access: Access, ids: Iterable[int]) -> None:
    ids = set(ids)
    if len(exports(session, access, ids)) != len(ids):
        raise FileNotFoundError


def playlists(session: Session, scope: int = 0) -> list[LibrarySharedPlaylist]:
    return list(session.exec(select(LibrarySharedPlaylist).where(LibrarySharedPlaylist.scope == scope).order_by(col(LibrarySharedPlaylist.name_key))))


def playlist(session: Session, playlist_id: int, scope: int = 0) -> LibrarySharedPlaylist:
    row = session.get(LibrarySharedPlaylist, playlist_id)
    if row is None or row.scope != scope:
        raise KeyError(playlist_id)
    return row


def save(
    session: Session, access: Access, *, name: str, ids: list[int], row: LibrarySharedPlaylist | None = None,
    expected_revision: int | None = None, comment: str | None = None, scope: int = 0,
) -> LibrarySharedPlaylist:
    """Stage an edit in a write transaction. Previously stored, now unavailable entries may remain."""
    if row is not None and row.scope != scope:
        raise KeyError(row.id)
    if row is not None and expected_revision is not None and row.revision != expected_revision:
        raise ConcurrentEdit
    name = name.strip()
    key = normalized(name)
    if not key or len(name) > NAME_LIMIT or not name.isprintable():
        raise ValueError("name")
    if len(ids) > TRACK_LIMIT:
        raise ValueError("tracks")
    if comment is not None and len(comment) > COMMENT_LIMIT:
        raise ValueError("comment")
    query = select(LibrarySharedPlaylist.id).where(LibrarySharedPlaylist.name_key == key, LibrarySharedPlaylist.scope == scope)
    if row is not None:
        query = query.where(LibrarySharedPlaylist.id != row.id)
    if session.exec(query).first() is not None:
        raise DuplicateName
    added = Counter(ids) - Counter(row.track_ids if row is not None else ())
    require_exports(session, access, added)
    now = _now()
    if row is None:
        row = LibrarySharedPlaylist(scope=scope, name=name, name_key=key, track_ids=ids, created_at=now, updated_at=now)
    else:
        row.name, row.name_key, row.track_ids, row.updated_at = name, key, ids, now
        row.revision += 1
    if comment is not None:
        row.comment = comment
    session.add(row)
    session.flush()
    return row


def favorites(session: Session, scope: int = 0) -> list[LibrarySharedFavorite]:
    return list(session.exec(
        select(LibrarySharedFavorite).where(LibrarySharedFavorite.scope == scope).order_by(col(LibrarySharedFavorite.created_at).desc(),
                                                col(LibrarySharedFavorite.track_id).desc()),
    ))


def set_favorites(session: Session, access: Access, ids: Iterable[int], starred: bool, *, verify_removal: bool, scope: int = 0) -> None:
    ids = set(ids)
    if starred or verify_removal:
        require_exports(session, access, ids)
    now = _now()
    for track_id in ids:
        row = session.get(LibrarySharedFavorite, (track_id, scope))
        if starred and row is None:
            session.add(LibrarySharedFavorite(track_id=track_id, scope=scope, created_at=now))
        elif not starred and row is not None:
            session.delete(row)


def export_info(entry: Export) -> dict:
    track, album = entry.track, entry.album
    return {
        "track_id": track.id, "album_id": album.id, "title": track.title, "artist": track.artist or album.artist,
        "album": album.title, "duration": track.duration, "disc": track.disc, "track": track.track,
        "cover": bool(album.cover_path or album.cover_audio), "sample_rate": track.sample_rate,
        "channels": track.channels, "size": track.size,
    }


def playlist_summary(row: LibrarySharedPlaylist) -> dict:
    return {
        "id": row.id, "name": row.name, "revision": row.revision, "count": len(row.track_ids),
        "comment": row.comment, "updated_at": row.updated_at,
    }


def playlist_info(session: Session, access: Access, row: LibrarySharedPlaylist) -> dict:
    found = exports(session, access, row.track_ids)
    return {
        **playlist_summary(row), "items": [
            {"track_id": track_id, "item": export_info(found[track_id]) if track_id in found else None}
            for track_id in row.track_ids
        ],
    }
