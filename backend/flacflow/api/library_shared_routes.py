"""Private web API for explicitly shared Library collections."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from pydantic import BaseModel, Field
from sqlmodel import Session

from ..core import library_shared as shared
from ..core import listening_profiles
from ..core.library import Access
from ..db.models import LibrarySharedFavorite
from ..db.session import begin_write
from ..i18n import fail
from ..settings import Settings
from .deps import get_session, get_settings_dep

router = APIRouter(prefix="/api/library/shared")
TrackID = Annotated[int, Field(strict=True, ge=1, le=2**53 - 1)]
RouteID = Annotated[int, Path(ge=1, le=2**53 - 1)]
PRIVATE = {"Cache-Control": "private, no-store"}


def _private(response: Response) -> None:
    response.headers.update(PRIVATE)


def collection_scope(request: Request, profile_id: int | None = Query(None, ge=1, le=2**53 - 1), session: Session = Depends(get_session)) -> int:
    if request.method not in {'GET', 'HEAD'}:
        begin_write(session)
    if profile_id is None:
        return 0
    try:
        listening_profiles.require(session, profile_id)
    except KeyError as exc:
        raise fail(404, "library.listener_missing") from exc
    return profile_id


class CreatePlaylist(BaseModel):
    name: str = Field(max_length=shared.NAME_LIMIT)
    track_ids: list[TrackID] = Field(max_length=shared.TRACK_LIMIT)


class UpdatePlaylist(BaseModel):
    name: str = Field(max_length=shared.NAME_LIMIT)
    revision: int = Field(strict=True, ge=1, le=2**53 - 1)
    track_ids: list[TrackID] | None = Field(default=None, max_length=shared.TRACK_LIMIT)


class Favorite(BaseModel):
    starred: bool


@contextmanager
def _issues() -> Iterator[None]:
    try:
        yield
    except KeyError as exc:
        raise fail(404, "library.shared_missing") from exc
    except shared.ConcurrentEdit as exc:
        raise fail(409, "library.shared_changed") from exc
    except shared.DuplicateName as exc:
        raise fail(409, "library.shared_duplicate") from exc
    except FileNotFoundError as exc:
        raise fail(422, "library.shared_exports_only") from exc
    except ValueError as exc:
        raise fail(422, "library.shared_invalid") from exc


@router.get("", dependencies=[Depends(_private)])
def collections(scope: int = Depends(collection_scope), session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep)) -> dict:
    favorites = shared.favorites(session, scope)
    tracks = shared.exports(session, Access(settings), (row.track_id for row in favorites))
    return {
        "playlists": [shared.playlist_summary(row) for row in shared.playlists(session, scope)],
        "favorites": [
            {"track_id": row.track_id, "item": shared.export_info(tracks[row.track_id]) if row.track_id in tracks else None}
            for row in favorites
        ],
    }


@router.post("/playlists", status_code=201, dependencies=[Depends(_private)])
def create_playlist(
    body: CreatePlaylist, scope: int = Depends(collection_scope), session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
) -> dict:
    with _issues():
        begin_write(session)
        access = Access(settings)
        row = shared.save(session, access, name=body.name, ids=body.track_ids, scope=scope)
        result = shared.playlist_summary(row)
        session.commit()
        return result


@router.get("/playlists/{playlist_id}", dependencies=[Depends(_private)])
def playlist(
    playlist_id: RouteID, scope: int = Depends(collection_scope), session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
) -> dict:
    with _issues():
        return shared.playlist_info(session, Access(settings), shared.playlist(session, playlist_id, scope))


@router.put("/playlists/{playlist_id}", dependencies=[Depends(_private)])
def update_playlist(
    playlist_id: RouteID, body: UpdatePlaylist, scope: int = Depends(collection_scope), session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict:
    with _issues():
        begin_write(session)
        row = shared.playlist(session, playlist_id, scope)
        shared.save(
            session, Access(settings), row=row, scope=scope, expected_revision=body.revision, name=body.name,
            ids=row.track_ids if body.track_ids is None else body.track_ids,
        )
        result = shared.playlist_summary(row)
        session.commit()
        return result


@router.delete("/playlists/{playlist_id}", status_code=204)
def delete_playlist(
    playlist_id: RouteID, revision: int = Query(ge=1, le=2**53 - 1),
    scope: int = Depends(collection_scope), session: Session = Depends(get_session),
) -> Response:
    with _issues():
        begin_write(session)
        row = shared.playlist(session, playlist_id, scope)
        if row.revision != revision:
            raise shared.ConcurrentEdit
        session.delete(row)
        session.commit()
    return Response(status_code=204, headers=PRIVATE)


@router.get("/favorites/{track_id}", dependencies=[Depends(_private)])
def favorite(
    track_id: RouteID, scope: int = Depends(collection_scope), session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
) -> dict:
    return {"starred": session.get(LibrarySharedFavorite, (track_id, scope)) is not None,
            "available": track_id in shared.exports(session, Access(settings), [track_id])}


@router.put("/favorites/{track_id}", status_code=204)
def set_favorite(
    track_id: RouteID, body: Favorite, scope: int = Depends(collection_scope), session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> Response:
    with _issues():
        begin_write(session)
        shared.set_favorites(session, Access(settings), [track_id], body.starred, verify_removal=False, scope=scope)
        session.commit()
    return Response(status_code=204, headers=PRIVATE)
