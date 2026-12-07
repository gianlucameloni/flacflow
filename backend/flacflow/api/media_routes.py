"""Media server scans after an export (DESIGN 14.9)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, func, select

from ..core import media_servers as ms
from ..core.export.profiles import DESTINATIONS
from ..db.models import MediaServer
from .deps import get_session

router = APIRouter(prefix="/api")


def hub_dep(request: Request) -> ms.MediaServerHub:
    return request.app.state.media_servers


class ServerIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["navidrome", "jellyfin", "plex"]
    enabled: bool = True
    url: str = ""
    username: str = ""  # Navidrome
    # write-only (Navidrome password, Jellyfin API key, Plex token): None keeps the stored value,
    # "" clears it
    secret: str | None = None
    scan: Literal["partial", "full"] = "partial"  # Jellyfin, Plex
    sections: list[str] = Field(default_factory=list)  # Plex section ids
    destinations: list[str] = Field(default_factory=lambda: list(DESTINATIONS))
    path_map: list[dict[str, str]] = Field(default_factory=list)
    timeout: int = ms.DEFAULT_TIMEOUT


def _apply(s: MediaServer, body: ServerIn) -> None:
    cfg_in: dict[str, Any] = {
        "url": body.url, "username": body.username, "secret": body.secret,
        "scan": body.scan, "sections": body.sections,
    }
    try:
        cfg = ms.clean_config(body.kind, cfg_in, s.config if s.kind == body.kind else None)
        dests = ms.clean_destinations(body.destinations)
        pmap = ms.clean_path_map(body.path_map)
        timeout = ms.clean_timeout(body.timeout)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    s.name = body.name.strip()
    if not s.name:
        raise HTTPException(400, "Nome vuoto")
    s.kind, s.enabled, s.config = body.kind, body.enabled, cfg
    s.destinations, s.path_map, s.timeout = dests, pmap, timeout


def _commit(session: Session) -> None:
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(409, "Esiste già un media server con questo nome") from exc


@router.get("/media-servers")
def list_servers(session: Session = Depends(get_session)) -> dict[str, Any]:
    rows = session.exec(
        select(MediaServer).order_by(col(MediaServer.position), col(MediaServer.id))
    ).all()
    return {"servers": [ms.server_view(s) for s in rows], "destinations": list(DESTINATIONS),
            "kinds": ms.KIND_LABELS, "default_timeout": ms.DEFAULT_TIMEOUT}


@router.post("/media-servers", status_code=201)
def create_server(body: ServerIn, session: Session = Depends(get_session)) -> dict[str, Any]:
    s = MediaServer(
        name=body.name, position=session.exec(select(func.count()).select_from(MediaServer)).one()
    )
    _apply(s, body)
    session.add(s)
    _commit(session)
    session.refresh(s)
    return ms.server_view(s)


@router.put("/media-servers/{server_id}")
def update_server(
    server_id: int, body: ServerIn, session: Session = Depends(get_session)
) -> dict[str, Any]:
    s = session.get(MediaServer, server_id)
    if s is None:
        raise HTTPException(404, "Media server non trovato")
    _apply(s, body)
    session.add(s)
    _commit(session)
    session.refresh(s)
    return ms.server_view(s)


@router.delete("/media-servers/{server_id}", status_code=204)
def delete_server(server_id: int, session: Session = Depends(get_session)) -> None:
    s = session.get(MediaServer, server_id)
    if s is None:
        raise HTTPException(404, "Media server non trovato")
    session.delete(s)
    session.commit()


@router.post("/media-servers/{server_id}/test")
def test_server(
    server_id: int,
    session: Session = Depends(get_session),
    hub: ms.MediaServerHub = Depends(hub_dep),
) -> dict[str, Any]:
    """Prova: checks address and credentials without starting a scan."""
    if session.get(MediaServer, server_id) is None:
        raise HTTPException(404, "Media server non trovato")
    ok, message = hub.test(server_id)
    session.expire_all()
    s = session.get(MediaServer, server_id)
    return {"ok": ok, "message": message, "server": ms.server_view(s) if s else None}
