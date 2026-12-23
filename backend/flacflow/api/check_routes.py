"""Verifica cartella (DESIGN 14.4) and the destination check (DESIGN 14.3)."""

from __future__ import annotations

import json
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlmodel import Session

from ..core import consistency
from ..core.audit_schedule import blocked
from ..core.dest_check import DestinationCheckManager
from ..core.folder_check import FolderCheckBusy, FolderCheckError, FolderCheckManager
from ..core.jobslot import JOB_SLOT
from ..db.models import ExportProfile
from ..i18n import detail, fail, localize  # noqa: F401
from .deps import get_session

router = APIRouter(prefix="/api")


def folder_dep(request: Request) -> FolderCheckManager:
    return request.app.state.folder_check


def dest_dep(request: Request) -> DestinationCheckManager:
    return request.app.state.dest_check


# ------------------------------------------------------------------ verifica cartella


@router.post("/folder-check/policy")
def preview_policy(body: consistency.Options, request: Request, session: Session = Depends(get_session)) -> dict[str, Any]:
    comparison = consistency.policy(session, request.app.state.settings, body)
    if not comparison:
        raise fail(404, "export.profile_not_found")
    return {"token": comparison.token, "policy": comparison.snapshot}


class FolderCheckRequest(BaseModel):
    path: str
    duplicates: bool = False
    consistency_options: consistency.Options | None = None
    token: str = ""


@router.get("/folder-check")
def folder_check_state(mgr: FolderCheckManager = Depends(folder_dep)) -> dict[str, Any]:
    return mgr.progress()


@router.post("/folder-check", status_code=202)
def folder_check_start(
    body: FolderCheckRequest, request: Request, mgr: FolderCheckManager = Depends(folder_dep)
) -> dict[str, Any]:
    """Check a folder inside the export roots (read-only on the files)."""
    with JOB_SLOT:
        if reason := blocked(request.app.state):
            raise fail(409, reason)
        try:
            comparison = None
            if body.consistency_options:
                with Session(mgr.engine) as session:
                    comparison = consistency.policy(session, mgr.settings, body.consistency_options)
                if not comparison or comparison.token != body.token:
                    raise fail(409, "export.plan_changed")
            mgr.start(body.path, duplicates=body.duplicates, comparison=comparison)
        except FolderCheckBusy as exc:
            raise HTTPException(409, detail(exc)) from exc
        except FolderCheckError as exc:
            raise HTTPException(400, detail(exc)) from exc
    return {"started": True, "total": 0}


class ScheduleRequest(BaseModel):
    path: str = ""
    days: Literal[0, 1, 7]
    duplicates: bool = False


@router.get("/folder-check/schedule")
def audit_schedule(request: Request) -> dict[str, Any]:
    return request.app.state.audits.view()


@router.put("/folder-check/schedule")
def set_audit_schedule(body: ScheduleRequest, request: Request) -> dict[str, Any]:
    try:
        return request.app.state.audits.configure(body.path, body.days, body.duplicates)
    except FolderCheckError as exc:
        raise HTTPException(400, detail(exc)) from exc


@router.post("/folder-check/cancel")
def folder_check_cancel(mgr: FolderCheckManager = Depends(folder_dep)) -> dict[str, Any]:
    return {"cancelling": mgr.cancel()}


@router.get("/folder-check/report")
def folder_check_report(download: bool = False, csv: bool = False, report_id: str | None = None, mgr: FolderCheckManager = Depends(folder_dep)) -> Response:
    rep = mgr.report()
    if rep is None or (report_id and rep.get("started_at") != report_id):
        raise fail(404, "check.no_report")
    headers = {"Cache-Control": "no-store"}
    if csv and rep.get("consistency"):
        headers["Content-Disposition"] = 'attachment; filename="flacflow-consistency.csv"'
        return StreamingResponse(consistency.csv_rows(rep), media_type="text/csv", headers=headers)
    if download:
        name = f"flacflow-folder-check-{date.today().isoformat()}.json"
        headers["Content-Disposition"] = f'attachment; filename="{name}"'
    return Response(
        json.dumps(localize(rep), indent=2 if download else None, ensure_ascii=False) + "\n", media_type="application/json", headers=headers
    )


# ------------------------------------------------------------------ controllo destinazioni


class DestCheckRequest(BaseModel):
    profile_id: int
    destinations: list[Literal["flac", "mp3", "opus", "flac_lite"]] = Field(min_length=1)
    force: bool = False


@router.get("/destination-check")
def dest_check_state(mgr: DestinationCheckManager = Depends(dest_dep)) -> dict[str, Any]:
    return mgr.view()


@router.post("/destination-check", status_code=202)
def dest_check_start(
    body: DestCheckRequest,
    session: Session = Depends(get_session),
    mgr: DestinationCheckManager = Depends(dest_dep),
) -> dict[str, Any]:
    """Make sure the check ran for this profile and destinations (idempotent: it starts again
    only when the profile, its template or the destinations changed)."""
    if session.get(ExportProfile, body.profile_id) is None:
        raise fail(404, "export.profile_not_found")
    started = mgr.ensure(body.profile_id, list(body.destinations), body.force)
    return {"started": started, **mgr.view()}



@router.post("/destination-check/cancel")
def dest_check_cancel(mgr: DestinationCheckManager = Depends(dest_dep)) -> dict[str, Any]:
    running = mgr.is_running()
    mgr.cancel()
    return {"cancelling": running}
