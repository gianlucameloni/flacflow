"""Keep as is (DESIGN 18.9): dismiss a decision or a note of an album, and restore it."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from ..core import findings as F
from ..core import overlay, review_bulk
from ..core.events import EventBus
from ..core.jobslot import JOB_SLOT
from ..core.workspace import WorkspaceManager
from ..core.pipeline_service import album_extras
from ..db.models import Track, Workspace
from ..i18n import Msg, fail
from .deps import get_bus, get_manager, get_session, require_workspace
from .routes import _get_album, _history_result

router = APIRouter(prefix="/api")


@router.post("/albums/{album_id}/findings/{key:path}/dismiss")
def dismiss_finding(
    album_id: int,
    key: str,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Keep a finding as is: it no longer counts nor shows among the things to do. A block cannot be kept."""
    with overlay.mutation(session):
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
    with overlay.mutation(session):
        _get_album(session, ws, album_id)
        F.restore(session, album_id, key)
    return {"ok": True}


class CorrectionPreviewRequest(BaseModel):
    key: str
    album_ids: list[int] = Field(min_length=1)


class CorrectionApproval(BaseModel):
    album_id: int
    token: str


class CorrectionApplyRequest(BaseModel):
    key: str
    items: list[CorrectionApproval] = Field(min_length=1)


@router.post("/findings/bulk/preview")
def preview_corrections(
    body: CorrectionPreviewRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Compute each album's existing primary correction without changing its tags."""
    with overlay.mutation(session):
        rows = review_bulk.corrections(session, ws, body.key, body.album_ids, require_all=False)
    return {"items": [
        {"album_id": row.album_id, "token": row.token, "label": row.label, "values": row.values}
        for row in rows
    ]}


@router.post("/findings/bulk/apply")
def apply_corrections(
    body: CorrectionApplyRequest,
    request: Request,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    """Revalidate every approved correction, then apply all of them as one undoable edit."""
    with JOB_SLOT, overlay.mutation(session):
        if request.app.state.exporter.is_running():
            raise fail(409, "format.export_running")
        current = manager.current(session)
        if current is None or current.id != ws.id:
            raise fail(409, "finding.bulk_stale")
        rows = review_bulk.corrections(session, ws, body.key, [item.album_id for item in body.items], require_all=True)
        if any(row.token != approval.token for row, approval in zip(rows, body.items, strict=True)):
            raise fail(409, "finding.bulk_stale")
        changes = [change for row in rows for change in row.changes]
        cs = overlay.record_changeset(session, ws, Msg("finding.bulk_label", n=len(rows)), changes)
        return _history_result(cs, session, ws, bus, manager)
