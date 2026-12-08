"""Album grouping corrections (DESIGN 3.2): merge albums, move tracks between albums.

Both are undoable: they are recorded as changesets carrying an ``album`` facet
(``{"album_id", "position"}`` before/after) on each moved track, so ``record_changeset`` stays
generic. Albums are never deleted: one left without tracks is simply hidden from every listing
(``visible_albums``), and reappears when the changeset is undone. The target album keeps its own
provider assignment, folder and cover file ("the target wins"); tags are not touched.
"""

from __future__ import annotations

from typing import Any

from sqlmodel import Session, col, select

from ..db.models import Album, Changeset, Track, Workspace
from ..i18n import LocalizedValueError, Msg
from . import overlay
from . import tags as T
from .scan import natural_key


class AlbumError(LocalizedValueError):
    pass


def track_order_key(t: Track) -> tuple[Any, ...]:
    """Disc, track number (current tags), then natural file order."""
    disc = T.leading_int(T.get_first(t.current_tags, "DISCNUMBER")) or t.suggested_disc or 1
    num = T.leading_int(T.get_first(t.current_tags, "TRACKNUMBER"))
    return (disc, num if num is not None else 10**9, natural_key(t.rel_path))


def get_album(session: Session, ws: Workspace, album_id: int) -> Album:
    album = session.get(Album, album_id)
    if album is None or album.workspace_id != ws.id:
        raise AlbumError(Msg("album.unknown", id=album_id))
    return album


def visible_album_ids(session: Session, ws: Workspace) -> set[int]:
    return set(session.exec(select(Track.album_id).where(Track.workspace_id == ws.id)).all())


def _resort_changes(
    tracks: list[Track], target_id: int, moving: set[int]
) -> list[overlay.TrackChange]:
    """Re-number the positions of ``tracks`` (all of them end up in ``target_id``)."""
    out: list[overlay.TrackChange] = []
    for pos, t in enumerate(sorted(tracks, key=track_order_key)):
        if t.album_id == target_id and t.position == pos and t.id not in moving:
            continue
        out.append(
            overlay.TrackChange(
                t.id,  # type: ignore[arg-type]
                {"album": {"album_id": t.album_id, "position": t.position}},
                {"album": {"album_id": target_id, "position": pos}},
            )
        )
    return out


@overlay.locked
def move_tracks(
    session: Session,
    ws: Workspace,
    track_ids: list[int],
    target_album_id: int | None,
    label: str | None = None,
) -> tuple[Changeset | None, int]:
    """Move tracks to an existing album, or to a new one (``target_album_id`` None).

    Returns ``(changeset or None when nothing moved, target album id)``.
    """
    moving = overlay.load_tracks(session, ws, track_ids)
    if not moving:
        raise AlbumError(Msg("album.no_tracks"))
    if target_album_id is None:
        src = get_album(session, ws, moving[0].album_id)
        last = session.exec(
            select(Album.position)
            .where(Album.workspace_id == ws.id)
            .order_by(col(Album.position).desc())
        ).first()
        target = Album(
            workspace_id=ws.id,  # type: ignore[arg-type]
            folder_rel=src.folder_rel,
            position=(last or 0) + 1,
            cover_file=src.cover_file,
            provider_id=src.provider_id,
        )
        session.add(target)
        session.commit()
        session.refresh(target)
        new_album = True
    else:
        target = get_album(session, ws, target_album_id)
        new_album = False
    assert target.id is not None
    to_move = [t for t in moving if t.album_id != target.id]
    if not to_move:
        return None, target.id
    existing = list(session.exec(select(Track).where(Track.album_id == target.id)).all())
    changes = _resort_changes(existing + to_move, target.id, {t.id for t in to_move})  # type: ignore[misc]
    cs = overlay.record_changeset(
        session,
        ws,
        label or Msg("label.move_tracks_new" if new_album else "label.move_tracks"),
        changes,
        kind="album",
    )
    return cs, target.id


@overlay.locked
def merge_albums(
    session: Session,
    ws: Workspace,
    album_ids: list[int],
    target_id: int,
    label: str | None = None,
) -> Changeset | None:
    """Merge ``album_ids`` into ``target_id`` (which may or may not be in the list)."""
    target = get_album(session, ws, target_id)
    sources = [get_album(session, ws, a) for a in dict.fromkeys(album_ids) if a != target_id]
    if not sources:
        raise AlbumError(Msg("album.merge_min"))
    src_ids = [a.id for a in sources]
    moving = list(
        session.exec(select(Track).where(col(Track.album_id).in_(src_ids))).all()
    )
    existing = list(session.exec(select(Track).where(Track.album_id == target.id)).all())
    changes = _resort_changes(existing + moving, target_id, {t.id for t in moving})  # type: ignore[misc]
    return overlay.record_changeset(
        session, ws, label or Msg("label.merge_albums", n=len(sources) + 1), changes, kind="album"
    )

