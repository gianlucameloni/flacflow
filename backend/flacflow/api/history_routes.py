"""Export history (DESIGN 12.5, 14.5): list, inspect and forget. Information only; never touches
a file on disk."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlmodel import Session, col, func, select

from ..core import activity, history
from ..core.jobslot import JOB_SLOT
from ..db.models import HistoryFile, HistoryRun
from ..i18n import fail
from .deps import get_session

router = APIRouter(prefix="/api/export-history")


@router.get("/activity/retention")
def read_retention(session: Session = Depends(get_session)) -> int:
    return activity.retention(session)


@router.put("/activity/retention")
def save_retention(days: int = Query(ge=1, le=365), session: Session = Depends(get_session)) -> int:
    from ..core.export.profiles import set_setting

    set_setting(session, "activity_retention_days", days)
    return days


@router.get("/activity/list")
def activities(session: Session = Depends(get_session)) -> list[dict[str, Any]]:
    return activity.recent(session)


@router.get("/activity/{batch}")
def activity_plan(batch: str, request: Request, session: Session = Depends(get_session)) -> dict[str, Any]:
    return activity.preview(session, request.app.state.settings, batch)[1]


@router.post("/activity/{batch}/undo")
def reverse_activity(batch: str, token: str, request: Request,
                     session: Session = Depends(get_session)) -> dict[str, int]:
    state = request.app.state
    with JOB_SLOT:
        if (state.exporter.is_running() or state.cleanup.is_running() or state.restructure.is_running()
                or state.player_copy.is_running() or state.automatic.is_active()
                or state.library.state()["status"] == "running"):
            raise fail(409, "workspace.switch_busy")
        try:
            touched = activity.undo(session, state.settings, batch, token)
        except (ValueError, OSError) as exc:
            raise fail(409, "activity.conflict") from exc
        state.library.after_export({"undo": touched})
        state.bus.publish("library.changed", {})
        state.dest_check.start_default(force=True)
    return {"paths": len(touched)}


@router.get("")
def list_history(session: Session = Depends(get_session)) -> dict[str, Any]:
    return {"runs": history.run_views(session), "archive": history.archive_views(session)}


@router.get("/files")
def search_files(
    album: str | None = None,
    q: str | None = Query(None, description="part of the file path"),
    live: bool = True,
    limit: int = Query(200, ge=1, le=2000),
    offset: int = Query(0, ge=0),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Files of the whole history, filtered by source album or path text (information only)."""
    query = select(HistoryFile)
    if live:
        query = query.where(col(HistoryFile.removed_at).is_(None))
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
    limit: int = Query(200, ge=1, le=2000),
    offset: int = Query(0, ge=0),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    if session.get(HistoryRun, run_id) is None:
        raise fail(404, "history.run_not_found")
    q = select(HistoryFile).where(HistoryFile.run_id == run_id)
    total = session.exec(select(func.count()).select_from(q.subquery())).one()
    rows = session.exec(q.order_by(col(HistoryFile.id)).offset(offset).limit(limit)).all()
    return {"total": total, "files": [history.file_view(r) for r in rows]}


def _no_export_running(request: Request) -> None:
    # the running export appends to the history: forgetting it meanwhile would orphan its rows
    if request.app.state.exporter.is_running():
        raise fail(409, "history.export_running")


@router.delete("/{run_id}")
def forget_run(
    run_id: int, request: Request, session: Session = Depends(get_session)
) -> dict[str, Any]:
    """Forget one run: only the database rows go away, files are never deleted."""
    _no_export_running(request)
    if not history.forget_run(session, run_id):
        raise fail(404, "history.run_not_found")
    return {"forgotten": run_id}


@router.delete("")
def forget_all(request: Request, session: Session = Depends(get_session)) -> dict[str, Any]:
    """Forget the whole history (database rows only)."""
    _no_export_running(request)
    return {"forgotten_files": history.forget_all(session)}
