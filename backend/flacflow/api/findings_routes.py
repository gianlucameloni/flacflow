"""Keep as is (DESIGN 18.9): dismiss a decision or a note of an album, and restore it."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlmodel import Session, col, select

from ..core import findings as F
from ..core.pipeline_service import album_extras
from ..db.models import Track, Workspace
from ..i18n import fail
from .deps import get_session, require_workspace
from .routes import _get_album

router = APIRouter(prefix="/api")


@router.post("/albums/{album_id}/findings/{key:path}/dismiss")
def dismiss_finding(
    album_id: int,
    key: str,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Keep a finding as is: it no longer counts nor shows among the things to do. A block cannot be kept."""
    album = _get_album(session, ws, album_id)
    tracks = list(session.exec(select(Track).where(Track.album_id == album_id).order_by(col(Track.position))).all())
    found = next((f for f in album_extras(session, [album], {album_id: tracks})[album_id]["findings"] if f["key"] == key), None)
    if found is None:
        raise fail(404, "finding.not_found")
    if not found["dismissible"]:
        raise fail(400, "finding.not_dismissible")
    F.dismiss(session, ws.id, album_id, key)  # type: ignore[arg-type]
    return {"ok": True}


@router.post("/albums/{album_id}/findings/{key:path}/restore")
def restore_finding(
    album_id: int,
    key: str,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _get_album(session, ws, album_id)
    F.restore(session, album_id, key)
    return {"ok": True}
