"""Last.fm account and scrobbling switch. Secrets are write-only."""

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, StrictBool
from sqlmodel import Session

from ..core import lastfm, lastfm_suggestions
from ..core.library_listening import now_ms
from ..i18n import LocalizedValueError, error_msg, fail
from .deps import get_session

router = APIRouter(prefix="/api/lastfm")


class Credentials(BaseModel):
    api_key: str | None = None  # write-only; "" clears it
    secret: str | None = None


class Switch(BaseModel):
    enabled: StrictBool


@router.get("")
def get_state(session: Session = Depends(get_session)) -> dict[str, Any]:
    return lastfm.view(session)


@router.put("/credentials")
def credentials(request: Request, body: Credentials, session: Session = Depends(get_session)) -> dict[str, Any]:
    try:
        lastfm.save_credentials(session, body.api_key, body.secret)
    except LocalizedValueError as exc:
        raise fail(400, error_msg(exc)) from exc
    request.app.state.lastfm.poke()
    return lastfm.view(session)


@router.post("/connect")
def connect(request: Request) -> dict[str, str]:
    try:
        return {"url": request.app.state.lastfm.begin()}
    except lastfm.LastfmError as exc:
        raise fail(502 if exc.transient else 400, error_msg(exc)) from exc


@router.post("/complete")
def complete(request: Request, session: Session = Depends(get_session)) -> dict[str, Any]:
    try:
        request.app.state.lastfm.complete()
    except lastfm.LastfmError as exc:
        raise fail(502 if exc.transient else 400, error_msg(exc)) from exc
    return lastfm.view(session)


@router.put("/enabled")
def enabled(body: Switch, session: Session = Depends(get_session)) -> dict[str, Any]:
    try:
        lastfm.enable(session, body.enabled, now_ms())
    except lastfm.LastfmError as exc:
        raise fail(409, error_msg(exc)) from exc
    return lastfm.view(session)


@router.put("/suggestions")
def suggestions(body: Switch, session: Session = Depends(get_session)) -> dict[str, Any]:
    lastfm_suggestions.enable(session, body.enabled)
    return lastfm.view(session)


@router.delete("")
def disconnect(session: Session = Depends(get_session)) -> dict[str, Any]:
    lastfm.unlink(session)
    return lastfm.view(session)
