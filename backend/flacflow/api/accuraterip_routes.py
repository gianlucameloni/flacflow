"""Offline AccurateRip verification for complete CUE workspaces."""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlmodel import Session, select
from starlette.concurrency import run_in_threadpool

from ..core import accuraterip, general, sources
from ..db.models import Track, Workspace
from ..i18n import detail, fail
from ..settings import Settings
from .deps import get_session, get_settings_dep, require_workspace


def require_accuraterip(session: Session = Depends(get_session)) -> None:
    if not general.accuraterip_enabled(session):
        raise fail(403, "accuraterip.disabled")


router = APIRouter(prefix="/api", dependencies=[Depends(require_accuraterip)])


def _disc(settings: Settings, session: Session, ws: Workspace, album_id: int) -> tuple[list[Path], list[int], accuraterip.Disc]:
    if ws.source_kind != "cue":
        raise fail(422, "accuraterip.ineligible")
    rows = session.exec(select(Track).where(Track.workspace_id == ws.id, Track.album_id == album_id)).all()
    root = sources.ws_root(settings, ws)
    tracks = sorted(sources.resolve_source(settings, track.rel_path) for track in rows)
    if tracks != sorted(root.glob("[0-9][0-9].flac")) or not tracks:
        raise fail(422, "accuraterip.ineligible")
    lengths = accuraterip.flac_lengths(tracks)
    return tracks, lengths, accuraterip.disc_id(lengths)


@router.get("/albums/{album_id}/accuraterip")
def accurate_rip_disc(
    album_id: int, ws: Workspace = Depends(require_workspace), session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
):
    try:
        return {"filename": _disc(settings, session, ws, album_id)[2].filename}
    except accuraterip.AccurateRipError as exc:
        raise HTTPException(422, detail(exc)) from exc


@router.post("/albums/{album_id}/accuraterip")
async def accurate_rip_check(
    album_id: int, request: Request, ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
):
    blob = bytearray()
    async for chunk in request.stream():
        if len(blob) + len(chunk) > accuraterip.MAX_DBAR_SIZE:
            raise fail(413, "accuraterip.invalid")
        blob.extend(chunk)

    def verify() -> dict:
        tracks, lengths, disc = _disc(settings, session, ws, album_id)
        records = accuraterip.read_dbar(blob, disc)
        with request.app.state.gate.slot(timeout=0) as acquired:
            if not acquired:
                raise fail(503, "accuraterip.busy")
            checks = [accuraterip.flac_checksums(p, n, i == 0, i == len(tracks) - 1)
                      for i, (p, n) in enumerate(zip(tracks, lengths, strict=True))]
        version, confidence = accuraterip.match(checks, records)
        return {"version": version, "confidence": confidence}

    try:
        return await run_in_threadpool(verify)
    except accuraterip.AccurateRipError as exc:
        raise HTTPException(422, detail(exc)) from exc
