"""Integrity check routes (DESIGN 12.1)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import load_only
from sqlmodel import Session, col, select

from ..core import analysis_job
from ..core.integrity import IntegrityManager, album_integrity, view
from ..db.models import Track, Workspace
from ..i18n import fail
from .deps import get_session, require_workspace

router = APIRouter(prefix="/api")


def integrity_dep(request: Request) -> IntegrityManager:
    return request.app.state.integrity


class CheckRequest(BaseModel):
    all: bool = False
    album_ids: list[int] = Field(default_factory=list)
    track_ids: list[int] = Field(default_factory=list)
    force: bool = True  # on demand: recheck even when a valid cached result exists


@router.get("/integrity")
def integrity_state(
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    mgr: IntegrityManager = Depends(integrity_dep),
) -> dict[str, Any]:
    tracks = session.exec(select(Track).options(load_only(
        Track.integrity_status, Track.integrity_size, Track.integrity_mtime_ns, Track.size, Track.mtime_ns,
    )).where(Track.workspace_id == ws.id)).all()
    return {**mgr.progress(), "summary": album_integrity(list(tracks))}


@router.post("/workspace/checks")
def check_updates(
    ids: list[int],
    kind: Literal["integrity", "analysis"],
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Only verdicts and counts for the albums touched by a batch of events."""
    affected = select(Track.album_id).where(Track.workspace_id == ws.id, col(Track.id).in_(ids))
    fields = (
        (Track.integrity_status, Track.integrity_size, Track.integrity_mtime_ns,
         Track.integrity_message, Track.integrity_checked_at)
        if kind == "integrity" else
        (Track.lossy, Track.analysis_status, Track.analysis_size, Track.analysis_mtime_ns,
         Track.analysis_data, Track.analysis_message, Track.analysis_checked_at)
    )
    summarize, verdict = (album_integrity, view) if kind == "integrity" else (
        analysis_job.album_analysis, analysis_job.view,
    )
    tracks = session.exec(select(Track).options(load_only(
        Track.album_id, Track.size, Track.mtime_ns, *fields,
    )).where(Track.workspace_id == ws.id, col(Track.album_id).in_(affected))).all()
    albums: dict[int, list[Track]] = {}
    changed = set(ids)
    for track in tracks:
        albums.setdefault(track.album_id, []).append(track)
    return {
        "albums": {i: {kind: summarize(rows)} for i, rows in albums.items()},
        "tracks": {t.id: {kind: verdict(t)} for t in tracks if t.id in changed},
    }


@router.post("/integrity/check", status_code=202)
def integrity_check(
    body: CheckRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    mgr: IntegrityManager = Depends(integrity_dep),
) -> dict[str, Any]:
    q = select(Track.id).where(Track.workspace_id == ws.id)
    if not body.all:
        if not body.album_ids and not body.track_ids:
            raise fail(400, "integrity.none_given")
        q = q.where(
            col(Track.album_id).in_(body.album_ids or [-1]) | col(Track.id).in_(body.track_ids or [-1])
        )
    ids = [i for i in session.exec(q).all() if i is not None]
    if not ids:
        raise fail(404, "integrity.none_matching")
    return {"queued": mgr.enqueue(ids, body.force), "matched": len(ids)}


@router.post("/integrity/cancel")
def integrity_cancel(
    _ws: Workspace = Depends(require_workspace), mgr: IntegrityManager = Depends(integrity_dep)
) -> dict[str, Any]:
    running = mgr.is_running()
    mgr.cancel(wait=False)
    return {"cancelling": running}
