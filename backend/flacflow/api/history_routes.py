"""Export history (DESIGN 12.5): list, inspect and forget. Never touches a file on disk."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlmodel import Session, col, func, select

from ..core import history
from ..core.export_audit import STATES, AuditBusy, AuditManager
from ..db.models import HistoryFile, HistoryRun
from .deps import get_session

router = APIRouter(prefix="/api/export-history")


@router.get("")
def list_history(session: Session = Depends(get_session)) -> dict[str, Any]:
    return {"runs": history.run_views(session), "archive": history.archive_views(session)}


def audit_dep(request: Request) -> AuditManager:
    return request.app.state.audit


class AuditRequest(BaseModel):
    mode: str = "quick"  # quick (size + mtime) | full (sha256)
    run_id: int | None = None
    album_folder_rel: str | None = None


@router.get("/audit")
def audit_state(mgr: AuditManager = Depends(audit_dep)) -> dict[str, Any]:
    return mgr.progress()


@router.post("/audit", status_code=202)
def audit_start(
    body: AuditRequest, request: Request, session: Session = Depends(get_session),
    mgr: AuditManager = Depends(audit_dep),
) -> dict[str, Any]:
    """Recheck the exported files against the history (read-only on the files)."""
    if body.mode not in ("quick", "full"):
        raise HTTPException(400, "Modalità non valida (rapida o completa)")
    if request.app.state.exporter.is_running():
        raise HTTPException(409, "Export in corso: attendi la fine prima di verificare")
    if body.run_id is not None and session.get(HistoryRun, body.run_id) is None:
        raise HTTPException(404, "Esecuzione non trovata nello storico")
    try:
        n = mgr.start(body.mode, body.run_id, body.album_folder_rel)
    except AuditBusy as exc:
        raise HTTPException(409, str(exc)) from exc
    if n == 0:
        raise HTTPException(404, "Nessun file da verificare nello storico")
    return {"started": True, "total": n}


@router.post("/audit/cancel")
def audit_cancel(mgr: AuditManager = Depends(audit_dep)) -> dict[str, Any]:
    return {"cancelling": mgr.cancel()}


@router.get("/files")
def search_files(
    state: str | None = Query(None, description="intact | modified | missing | outside | none"),
    album: str | None = None,
    q: str | None = Query(None, description="part of the file path"),
    live: bool = True,
    limit: int = Query(200, ge=1, le=2000),
    offset: int = Query(0, ge=0),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Files of the whole history, filtered by last audit state, source album or path text."""
    if state not in (None, "none", *STATES):
        raise HTTPException(400, "Stato non valido")
    query = select(HistoryFile)
    if live:
        query = query.where(col(HistoryFile.removed_at).is_(None))
    if state == "none":
        query = query.where(col(HistoryFile.audit_state).is_(None))
    elif state:
        query = query.where(HistoryFile.audit_state == state)
    if album:
        query = query.where(HistoryFile.album_folder_rel == album)
    if q:
        query = query.where(col(HistoryFile.dest_path).contains(q, autoescape=True))
    total = session.exec(select(func.count()).select_from(query.subquery())).one()
    rows = session.exec(query.order_by(col(HistoryFile.id).desc()).offset(offset).limit(limit)).all()
    return {"total": total, "files": [history.file_view(r) for r in rows]}


@router.get("/{run_id}/files")
def history_files(
    run_id: int,
    state: str | None = Query(None, description="filter by last audit state"),
    limit: int = Query(200, ge=1, le=2000),
    offset: int = Query(0, ge=0),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    if session.get(HistoryRun, run_id) is None:
        raise HTTPException(404, "Esecuzione non trovata nello storico")
    q = select(HistoryFile).where(HistoryFile.run_id == run_id)
    if state == "none":
        q = q.where(col(HistoryFile.audit_state).is_(None))
    elif state:
        q = q.where(HistoryFile.audit_state == state)
    total = session.exec(select(func.count()).select_from(q.subquery())).one()
    rows = session.exec(q.order_by(col(HistoryFile.id)).offset(offset).limit(limit)).all()
    return {"total": total, "files": [history.file_view(r) for r in rows]}


def _no_export_running(request: Request) -> None:
    # the running export appends to the history and reads it for its previous-export report
    if request.app.state.exporter.is_running():
        raise HTTPException(409, "Export in corso: attendi la fine prima di dimenticare lo storico")


@router.delete("/{run_id}")
def forget_run(
    run_id: int, request: Request, session: Session = Depends(get_session)
) -> dict[str, Any]:
    """Forget one run: only the database rows go away, files are never deleted."""
    _no_export_running(request)
    if not history.forget_run(session, run_id):
        raise HTTPException(404, "Esecuzione non trovata nello storico")
    return {"forgotten": run_id}


@router.delete("")
def forget_all(request: Request, session: Session = Depends(get_session)) -> dict[str, Any]:
    """Forget the whole history (database rows only)."""
    _no_export_running(request)
    return {"forgotten_files": history.forget_all(session)}
