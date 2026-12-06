"""Integrity check routes (DESIGN 12.1)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from ..core.integrity import IntegrityManager, album_integrity
from ..db.models import Track, Workspace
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
    tracks = session.exec(select(Track).where(Track.workspace_id == ws.id)).all()
    return {**mgr.progress(), "summary": album_integrity(list(tracks))}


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
            raise HTTPException(400, "Nessuna traccia o album indicato")
        q = q.where(
            col(Track.album_id).in_(body.album_ids or [-1]) | col(Track.id).in_(body.track_ids or [-1])
        )
    ids = [i for i in session.exec(q).all() if i is not None]
    if not ids:
        raise HTTPException(404, "Nessuna traccia corrispondente")
    return {"queued": mgr.enqueue(ids, body.force), "matched": len(ids)}


@router.post("/integrity/cancel")
def integrity_cancel(
    _ws: Workspace = Depends(require_workspace), mgr: IntegrityManager = Depends(integrity_dep)
) -> dict[str, Any]:
    running = mgr.is_running()
    mgr.cancel(wait=False)
    return {"cancelling": running}
