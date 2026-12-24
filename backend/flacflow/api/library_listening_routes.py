"""Private API for listening controls, browser reports and rediscovery."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlmodel import Session

from ..core import lastfm, library, listening_profiles
from ..core import library_listening as listening
from ..db.models import LibraryListeningOptions
from ..db.session import begin_write
from ..i18n import fail
from ..settings import Settings
from .deps import get_session, get_settings_dep

router = APIRouter(prefix="/api/library/listening")


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


def listener(request: Request, profile_id: int = Query(1, ge=1, le=2**53 - 1), session: Session = Depends(get_session)) -> int:
    if request.method not in {"GET", "HEAD"} and "/devices/" not in request.url.path:
        begin_write(session)
    try:
        listening_profiles.require(session, profile_id)
    except KeyError as exc:
        raise fail(404, "library.listener_missing") from exc
    return profile_id


class ListeningOptions(BaseModel):
    enabled: bool
    retention_days: int = Field(strict=True, ge=0, le=365)


class Exclusion(BaseModel):
    excluded: bool


class NowPlaying(BaseModel):
    track_id: int = Field(strict=True, ge=1, le=2**53 - 1)
    generation: int = Field(strict=True, ge=0, le=2**53 - 1)


class Report(BaseModel):
    id: UUID
    track_id: int = Field(strict=True, ge=1, le=2**53 - 1)
    generation: int = Field(strict=True, ge=0, le=2**53 - 1)
    started_at: int = Field(strict=True, ge=1, le=2**53 - 1)
    seconds: float = Field(ge=0.25, le=86_400, allow_inf_nan=False)
    coverage: float = Field(ge=0, le=1, allow_inf_nan=False)


def _options(session: Session, options: LibraryListeningOptions) -> dict:
    return {**options.model_dump(exclude={"id", "accept_since"}), "profile_id": options.id, "scrobbling": options.id == 1 and lastfm.active(session)}


@router.get("/options", dependencies=[Depends(_private)])
def options(profile_id: int = Depends(listener), session: Session = Depends(get_session)) -> dict:
    return _options(session, listening.options(session, profile_id))


@router.put("/options", dependencies=[Depends(_private)])
def configure(body: ListeningOptions, profile_id: int = Depends(listener), session: Session = Depends(get_session)) -> dict:
    return _options(session, listening.configure(session, body.enabled, body.retention_days, profile_id))


@router.put("/devices/{username}", dependencies=[Depends(_private)])
def exclude_device(
    request: Request, username: str, body: Exclusion, profile_id: int = Depends(listener), session: Session = Depends(get_session),
) -> dict:
    devices = request.app.state.subsonic
    with devices.lock:
        device = devices.read().find(username)
        if device is None or (device.profile_id or 1) != profile_id:
            raise fail(404, "subsonic.device_missing")
        return _options(session, listening.exclude(session, username, body.excluded, profile_id))


@router.post("/report", status_code=204)
def report(
    request: Request, body: Report, profile_id: int = Depends(listener), session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
) -> Response:
    try:
        queued = listening.browser_report(
            session, library.Access(settings), str(body.id), body.track_id, body.generation,
            body.started_at, body.seconds, body.coverage, profile_id,
        )
    except FileNotFoundError as exc:
        raise fail(404, "library.track_unavailable") from exc
    except ValueError as exc:
        raise fail(409, "library.listening_conflict") from exc
    if queued:
        request.app.state.lastfm.poke()
    return Response(status_code=204, headers={"Cache-Control": "private, no-store"})


@router.post("/now-playing", status_code=204)
def now_playing(
    request: Request, body: NowPlaying, profile_id: int = Depends(listener), session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> Response:
    try:
        track = listening.now_playing(session, library.Access(settings), body.track_id, body.generation, profile_id)
    except FileNotFoundError as exc:
        raise fail(404, "library.track_unavailable") from exc
    if track is not None:
        request.app.state.lastfm.now_playing(track)
    return Response(status_code=204, headers={"Cache-Control": "private, no-store"})


@router.get("", dependencies=[Depends(_private)])
def dashboard(
    days: int = Query(30, ge=1, le=365), page: int = Query(0, ge=0, le=10_000_000),
    profile_id: int = Depends(listener), session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
) -> dict:
    return listening.dashboard(session, library.Access(settings), days, page, profile_id)


@router.delete("", status_code=204)
def clear(profile_id: int = Depends(listener), session: Session = Depends(get_session)) -> Response:
    listening.purge(session, profile_id=profile_id)
    return Response(status_code=204, headers={"Cache-Control": "private, no-store"})


@router.delete("/{event_id}", status_code=204)
def remove(event_id: str, profile_id: int = Depends(listener), session: Session = Depends(get_session)) -> Response:
    listening.purge(session, event_id, profile_id)
    return Response(status_code=204, headers={"Cache-Control": "private, no-store"})
