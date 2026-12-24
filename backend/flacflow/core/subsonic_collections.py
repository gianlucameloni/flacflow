"""Subsonic views and edits of the installation's shared export collections."""

from __future__ import annotations

from collections.abc import Iterable

from sqlmodel import Session, col, select
from starlette.datastructures import MultiDict

from ..db.models import LibrarySharedFavorite, LibrarySharedPlaylist
from ..db.session import begin_write
from . import library_shared as shared
from .library import Access
from .library_playlist import selected
from .subsonic_catalog import _integer, _song_item

METHODS = frozenset({"getPlaylists", "getPlaylist", "createPlaylist", "updatePlaylist", "deletePlaylist",
                     "star", "unstar", "getStarred", "getStarred2"})
MUTATIONS = frozenset({"createPlaylist", "updatePlaylist", "deletePlaylist", "star", "unstar"})


def _ids(values: MultiDict[str, str], key: str, *, minimum: int = 1) -> list[int]:
    return [_integer({key: value}, key, minimum=minimum) for value in values.getlist(key)]


def _playlist(row: LibrarySharedPlaylist, owner: str, tracks: dict[int, shared.Export], *, details: bool) -> dict:
    entries = [tracks[track_id] for track_id in row.track_ids if track_id in tracks]
    info = {
        "id": str(row.id), "name": row.name, "owner": owner, "public": row.scope == 0, "comment": row.comment,
        "created": shared.formatted_time(row.created_at), "changed": shared.formatted_time(row.updated_at),
        "songCount": len(entries), "duration": round(sum(entry.track.duration for entry in entries)),
    }
    if details:
        info["entry"] = [_song_item(entry.track, entry.album) for entry in entries]
    return info


def _songs(payload: dict) -> Iterable[dict]:
    if payload.get("type") == "music" and payload.get("id") is not None:
        yield payload
    for value in payload.values():
        if isinstance(value, dict):
            yield from _songs(value)
        elif isinstance(value, list):
            for entry in value:
                if isinstance(entry, dict):
                    yield from _songs(entry)


def decorate_favorites(session: Session, access: Access, payload: dict, scope: int = 0) -> dict:
    songs = list(_songs(payload))
    ids = {int(song["id"]) for song in songs}
    if ids:
        dates = dict(session.exec(select(
            LibrarySharedFavorite.track_id, LibrarySharedFavorite.created_at,
        ).where(LibrarySharedFavorite.scope == scope, col(LibrarySharedFavorite.track_id).in_(selected(ids)))).all())
        verified = shared.exports(session, access, dates)
        for song in songs:
            track_id = int(song["id"])
            if track_id in verified and (when := dates.get(track_id)) is not None:
                song["starred"] = shared.formatted_time(when)
    return payload


def dispatch(
    session: Session, access: Access, method: str, owner: str, values: MultiDict[str, str], scope: int = 0,
) -> dict:
    params = dict(values)
    if method in MUTATIONS:
        begin_write(session)
    # Replacing or deleting a filtered playlist would discard invisible entries.
    if access.folder_ids is not None and (method == "deletePlaylist" or
                                          (method == "createPlaylist" and "playlistId" in params)):
        key = "id" if method == "deletePlaylist" else "playlistId"
        existing = shared.playlist(session, _integer(params, key, minimum=1), scope)
        if set(existing.track_ids) - shared.exports(session, access, existing.track_ids).keys():
            raise PermissionError("playlist")
    match method:
        case "getStarred" | "getStarred2":
            favorites = shared.favorites(session, scope)
            tracks = shared.exports(session, access, (row.track_id for row in favorites))
            songs = [
                {**_song_item(tracks[row.track_id].track, tracks[row.track_id].album),
                 "starred": shared.formatted_time(row.created_at)}
                for row in favorites if row.track_id in tracks
            ]
            return {"starred2" if method == "getStarred2" else "starred": {"song": songs}}
        case "star" | "unstar":
            ids = _ids(values, "id")
            if not ids or "albumId" in params or "artistId" in params:
                raise ValueError("id")
            shared.set_favorites(session, access, ids, method == "star", verify_removal=True, scope=scope)
            session.commit()
            return {}
        case "getPlaylists":
            if params.get("username", owner) != owner:
                raise PermissionError("username")
            rows = shared.playlists(session, scope)
            tracks = shared.exports(session, access, (track_id for row in rows for track_id in row.track_ids))
            return {"playlists": {"playlist": [_playlist(row, owner, tracks, details=False) for row in rows]}}
        case "getPlaylist":
            row = shared.playlist(session, _integer(params, "id", minimum=1), scope)
            return {"playlist": _playlist(row, owner, shared.exports(session, access, row.track_ids), details=True)}
        case "createPlaylist":
            if not scope and params.get("public", "true").lower() != "true":
                raise ValueError("public")
            row = shared.playlist(session, _integer(params, "playlistId", minimum=1), scope) if "playlistId" in params else None
            ids = _ids(values, "songId")
            shared.require_exports(session, access, ids)
            saved = shared.save(session, access, scope=scope, name=row.name if row else params.get("name", ""), ids=ids, row=row)
            result = _playlist(saved, owner, shared.exports(session, access, ids), details=True)
            session.commit()
            return {"playlist": result}
        case "updatePlaylist":
            if not scope and params.get("public", "true").lower() != "true":
                raise ValueError("public")
            row = shared.playlist(session, _integer(params, "playlistId", minimum=1), scope)
            indices = set(_ids(values, "songIndexToRemove", minimum=0))
            added = _ids(values, "songIdToAdd")
            shared.require_exports(session, access, added)
            ids = list(row.track_ids)
            if indices:
                available = shared.exports(session, access, ids)
                exposed_positions = [index for index, track_id in enumerate(ids) if track_id in available]
                if max(indices) >= len(exposed_positions):
                    raise ValueError("songIndexToRemove")
                removed_positions = {exposed_positions[index] for index in indices}
                ids = [track_id for index, track_id in enumerate(ids) if index not in removed_positions]
            shared.save(
                session, access, scope=scope, name=params.get("name", row.name), ids=[*ids, *added], row=row, comment=params.get("comment"),
            )
            session.commit()
            return {}
        case "deletePlaylist":
            session.delete(shared.playlist(session, _integer(params, "id", minimum=1), scope))
            session.commit()
            return {}
        case _:
            raise NotImplementedError(method)
