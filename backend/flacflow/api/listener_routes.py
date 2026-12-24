"""Manage local listeners without granting any permissions."""

from contextlib import contextmanager

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func
from sqlmodel import Session, select

from ..core import listening_profiles as profiles
from ..db.models import (
    LibraryListen,
    LibraryListeningOptions,
    LibrarySharedFavorite,
    LibrarySharedPlaylist,
)
from ..db.session import begin_write
from ..i18n import fail
from .deps import get_session


def private(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(prefix="/api/library/listeners", dependencies=[Depends(private)])


class Name(BaseModel):
    name: str = Field(max_length=80)


@contextmanager
def errors():
    try:
        yield
    except KeyError as exc:
        raise fail(404, "library.listener_missing") from exc
    except profiles.DuplicateName as exc:
        raise fail(409, "library.listener_duplicate") from exc
    except ValueError as exc:
        raise fail(422, "library.listener_invalid") from exc


@router.get("")
def listeners(session: Session = Depends(get_session)) -> list[dict]:
    return [row.model_dump(include={"id", "name", "is_default"}) for row in profiles.profiles(session)]


@router.post("", status_code=201)
def create(body: Name, session: Session = Depends(get_session)) -> dict:
    with errors():
        row = profiles.save(session, body.name)
        result = {"id": row.id}
        session.commit()
        return result


@router.put("/{profile_id}")
def rename(profile_id: int, body: Name, session: Session = Depends(get_session)) -> dict:
    with errors():
        profiles.save(session, body.name, profile_id)
        session.commit()
        return {}


@router.put("/{profile_id}/default")
def make_default(profile_id: int, session: Session = Depends(get_session)) -> dict:
    with errors():
        profiles.make_default(session, profile_id)
        session.commit()
        return {}


class Contents(BaseModel):
    plays: int
    favorites: int
    playlists: int
    devices: list[str]
    name: str


def contents(session: Session, store, profile_id: int) -> Contents:
    profile = profiles.require(session, profile_id)
    return Contents(
        name=profile.name,
        devices=[d.name for d in store.read().devices if d.profile_id == profile_id or
                 (d.profile_id is None and profile_id == 1)],
        plays=session.exec(select(func.count()).select_from(LibraryListen).where(LibraryListen.profile_id == profile_id)).one(),
        favorites=session.exec(select(func.count()).select_from(LibrarySharedFavorite).where(LibrarySharedFavorite.scope == profile_id)).one(),
        playlists=session.exec(select(func.count()).select_from(LibrarySharedPlaylist).where(LibrarySharedPlaylist.scope == profile_id)).one(),
    )


@router.get("/{profile_id}")
def preview(profile_id: int, request: Request, session: Session = Depends(get_session)) -> Contents:
    with errors():
        return contents(session, request.app.state.subsonic, profile_id)


@router.delete("/{profile_id}")
def remove(profile_id: int, body: Contents, request: Request, session: Session = Depends(get_session)) -> dict:
    store = request.app.state.subsonic
    with errors(), store.lock:
        begin_write(session)
        current = contents(session, store, profile_id)
        # Legacy clients and the single Last.fm authorization always refer to the first identity.
        if profile_id == 1 or current.devices or current != body or profiles.require(session, profile_id).is_default:
            raise fail(409, "library.listener_busy")
        session.exec(delete(LibraryListen).where(LibraryListen.profile_id == profile_id))
        session.exec(delete(LibraryListeningOptions).where(LibraryListeningOptions.id == profile_id))
        session.exec(delete(LibrarySharedFavorite).where(LibrarySharedFavorite.scope == profile_id))
        session.exec(delete(LibrarySharedPlaylist).where(LibrarySharedPlaylist.scope == profile_id))
        profiles.remove(session, profile_id)
        session.commit()
        return {}
