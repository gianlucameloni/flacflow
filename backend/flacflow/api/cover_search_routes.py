"""Online cover search (DESIGN 18.2): find candidates, apply one as the album's front cover."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from ..core import cover_search as cs_
from ..core import covers, fanart, general, guided, overlay
from ..core import tags as T
from ..core.artwork import Artwork, Ticket
from ..core.events import EventBus
from ..core.quality import front_hash
from ..core.workspace import WorkspaceManager
from ..db.models import Picture, Track, Workspace
from ..i18n import Msg, detail, fail
from ..settings import Settings
from .deps import get_bus, get_manager, get_session, get_settings_dep, require_workspace
from .edit_routes import _bad_request, _picture_view
from .routes import _get_album, _history_result

router = APIRouter(prefix="/api")


def _album_tracks(session: Session, album_id: int) -> list[Track]:
    return list(
        session.exec(select(Track).where(Track.album_id == album_id).order_by(col(Track.position))).all()
    )


def _default_query(tracks: list[Track]) -> cs_.Query:
    artist = album = ""
    for t in tracks:
        artist = artist or T.get_first(t.current_tags, "ALBUMARTIST") or T.get_first(t.current_tags, "ARTIST") or ""
        album = album or T.get_first(t.current_tags, "ALBUM") or ""
    return cs_.Query(artist.strip(), album.strip())


@router.get("/albums/{album_id}/cover-search")
def cover_search(
    album_id: int,
    request: Request,
    q: str = "",
    release: str = "",
    include_rules: guided.RuleMode = False,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    """Cover Art Archive candidates found through MusicBrainz (the server asks, nothing is stored)."""
    album = _get_album(session, ws, album_id)
    tracks = _album_tracks(session, album.id)  # type: ignore[arg-type]
    base = guided.review(session, ws, album, tracks, include_rules)
    tracks, snapshot = base.tracks, base.snapshot
    query = _default_query(tracks)
    query.reference = (release or snapshot["saved_release"]) if release != "none" else None
    if q.strip():
        query.text = q.strip()
    current = None
    for t in tracks:
        h = front_hash(t)
        pic = session.get(Picture, h) if h else None
        if pic is not None:
            current = _picture_view(pic)
            break
    query_text = query.plain
    if not query_text:
        return {**snapshot, "candidates": [], "errors": [], "query": "", "current": current, "album_tracks": len(tracks)}
    result = cs_.search(
        query, len(tracks), settings.version, fanart_key=general.fanart_key(session)[0],
        itunes=general.itunes_covers(session), preferences=general.edition_markets(session),
    )
    for candidate in result["candidates"]:
        candidate["candidate_id"] = request.app.state.artwork.issue(
            ws.id, album_id, candidate["provider"], candidate["full_url"],
        )
    return {**result, **snapshot, "query": query_text, "current": current, "album_tracks": len(tracks)}


class ProbeItem(BaseModel):
    provider: str
    full_url: str


class ProbeRequest(BaseModel):
    items: list[ProbeItem] = Field(max_length=30)


@router.post("/cover-search/probe")
def cover_search_probe(
    body: ProbeRequest,
    settings: Settings = Depends(get_settings_dep),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Real size of each candidate, read from the first bytes of the image (same host guard as the apply)."""
    allowed = not any(i.provider == "fanart" for i in body.items) or fanart.authorized(
        general.fanart_key(session)[0], cs_.user_agent(settings.version)
    )
    blocked = set() if allowed else {"fanart"}
    if not general.itunes_covers(session):
        blocked.add("itunes")
    items = [(i.provider if i.provider not in blocked else "", i.full_url) for i in body.items]
    answers = cs_.probe_many(items, settings.version)
    return {"results": [{"full_url": i.full_url, **a} for i, a in zip(body.items, answers, strict=True)]}


def _authorize(provider: str, session: Session, settings: Settings) -> None:
    if provider == "itunes" and not general.itunes_covers(session):
        raise fail(422, "cover_search.unknown_provider")
    if provider == "fanart" and not fanart.authorized(
        general.fanart_key(session)[0], cs_.user_agent(settings.version)
    ):
        raise fail(403, "fanart.unavailable")


def _ticket(
    request: Request, album_id: int, candidate_id: str,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> Ticket:
    _get_album(session, ws, album_id)
    ticket = request.app.state.artwork.ticket(ws.id, album_id, candidate_id)
    _authorize(ticket.key[1], session, settings)
    return ticket


_RESOURCE = "/albums/{album_id}/cover-search/candidates/{candidate_id}"


@router.post(_RESOURCE + "/prepare")
async def prepare(request: Request, ticket: Ticket = Depends(_ticket)) -> dict[str, Any]:
    cache: Artwork = request.app.state.artwork
    task = cache.start(ticket)
    try:
        while not task.future.done():
            if await request.is_disconnected():
                raise fail(499, "cover_search.download_failed")
            await asyncio.sleep(0.08)
        return task.future.result().view()
    except (covers.CoverError, cs_.CoverSearchError) as exc:
        raise HTTPException(422, detail(exc)) from exc
    except (TimeoutError, OSError, ValueError) as exc:
        raise HTTPException(502, detail(cs_.provider_error(exc))) from exc
    except Exception as exc:
        raise fail(502, "cover_search.download_failed") from exc
    finally:
        cache.leave(ticket, task)


@router.get(_RESOURCE + "/image")
def image(request: Request, sha256: str, preview: bool = False, ticket: Ticket = Depends(_ticket)) -> Response:
    data, mime = request.app.state.artwork.read(ticket, sha256, preview=preview)
    return Response(data, media_type=mime, headers={"Cache-Control": "private, max-age=300"})


@router.post(_RESOURCE + "/pin")
def pin(request: Request, sha256: str = "", ticket: Ticket = Depends(_ticket)) -> dict[str, bool]:
    request.app.state.artwork.pin(ticket, sha256)
    return {"ok": True}


class ApplyRequest(BaseModel):
    full_url: str | None = None  # legacy clients only
    provider: str
    candidate_id: str | None = None
    sha256: str | None = None


def selected_bytes(
    art: ApplyRequest, request: Request, workspace: int, album: int, session: Session, settings: Settings,
) -> bytes:
    _authorize(art.provider, session, settings)
    if art.candidate_id is not None or art.sha256 is not None:
        cache: Artwork = request.app.state.artwork
        ticket = cache.ticket(workspace, album, art.candidate_id or "")
        if ticket.key[1] != art.provider or not art.sha256 or art.full_url is not None:
            raise fail(409, "cover_search.expired")
        return cache.read(ticket, art.sha256)[0]
    if not art.full_url:
        raise fail(422, "cover_search.download_failed")
    data = cs_.download(art.provider, art.full_url, settings.version, covers.MAX_IMAGE_BYTES)
    covers.inspect_image(data)
    return data


@router.post("/albums/{album_id}/cover-search/apply")
def cover_search_apply(
    album_id: int,
    body: ApplyRequest,
    request: Request,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    """Download the picked cover and make it the front cover of every track of the album (one changeset)."""
    album = _get_album(session, ws, album_id)
    try:
        data = selected_bytes(body, request, ws.id, album_id, session, settings)
        with overlay.mutation(session):
            pic = covers.ingest_image(session, settings.pictures_dir, data)
            ids = [t.id for t in _album_tracks(session, album.id) if t.id is not None]  # type: ignore[arg-type]
            cs = covers.edit_pictures(
                session,
                ws,
                ids,
                "set_front",
                pic.hash,
                label=Msg("cs.cover_online", provider=cs_.PROVIDER_NAMES.get(body.provider, body.provider)),
            )
    except cs_.CoverSearchError as exc:
        raise HTTPException(exc.status, detail(exc)) from exc
    except covers.CoverError as exc:  # not a usable image: 422, like an upload
        raise HTTPException(422, detail(exc)) from exc
    except overlay.OverlayError as exc:
        raise _bad_request(exc) from exc
    return {**_history_result(cs, session, ws, bus, manager), "picture": _picture_view(pic)}
