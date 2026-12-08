"""Applica struttura (DESIGN 14.7): preview, run as a background job, report."""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlmodel import Session

from ..core import general, restructure, sources
from ..core import template as tpl
from ..core.export import destinations as dst
from ..core.export.profiles import sanitize_config
from ..core.jobslot import JOB_SLOT
from ..core.restructure import RestructureBusy, RestructureError, RestructureManager, StalePlan
from ..core.workspace import WorkspaceManager
from ..i18n import detail, fail, localize  # noqa: F401
from ..settings import Settings
from .deps import get_manager, get_session, get_settings_dep

router = APIRouter(prefix="/api/restructure")


def mgr_dep(request: Request) -> RestructureManager:
    return request.app.state.restructure


class PreviewRequest(BaseModel):
    path: str
    template: str = Field(min_length=1, max_length=2000)


class RunRequest(PreviewRequest):
    token: str
    files: list[str]


class TemplateCheck(BaseModel):
    template: str = Field(max_length=2000)


def _prepare(
    body: PreviewRequest, session: Session, settings: Settings, manager: WorkspaceManager
) -> tuple[Path, dst.Guard, tpl.SanitizeConfig]:
    guard = restructure.restructure_guard(settings, sources.guard_dir(settings, manager.current(session)))
    folder = restructure.safe_folder(settings, guard, body.path)
    return folder, guard, sanitize_config(session)


@router.get("")
def state(mgr: RestructureManager = Depends(mgr_dep)) -> dict[str, Any]:
    return mgr.progress()


@router.post("/template-check")
def template_check(body: TemplateCheck) -> dict[str, Any]:
    """Live validation of a typed template (the same parser as the export settings)."""
    err = tpl.validate(body.template) if body.template.strip() else None
    return {
        "ok": err is None and bool(body.template.strip()),
        "error": {"message": err.message, "position": err.position} if err else None,
    }


@router.post("/preview", status_code=202)
def preview(
    body: PreviewRequest,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
    manager: WorkspaceManager = Depends(get_manager),
    mgr: RestructureManager = Depends(mgr_dep),
) -> dict[str, Any]:
    """Start the scan job that builds the plan; fetch it with GET /preview when it is done."""
    try:
        with JOB_SLOT:  # check-and-start is one step (see core/jobslot.py)
            if request.app.state.automatic.is_active():
                raise fail(409, "restructure.automatic_running")
            folder, _guard, cfg = _prepare(body, session, settings, manager)
            disc_re = re.compile(general.get_disc_regex(session, settings), re.IGNORECASE)
            mgr.start_preview(folder, body.template, cfg, disc_re, _guard)
    except RestructureBusy as exc:
        raise HTTPException(409, detail(exc)) from exc
    except RestructureError as exc:
        raise HTTPException(400, detail(exc)) from exc
    return {"started": True}


@router.get("/preview")
def preview_result(mgr: RestructureManager = Depends(mgr_dep)) -> dict[str, Any]:
    st = mgr.progress()
    if st["running"] and st["phase"] == "scan":
        raise fail(409, "restructure.analysis_running")
    if st["preview_error"]:
        raise HTTPException(400, detail(st["preview_error"]))
    view = mgr.preview_view()
    if view is None:
        raise fail(404, "restructure.no_preview")
    return view


@router.post("", status_code=202)
def start(
    body: RunRequest,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
    manager: WorkspaceManager = Depends(get_manager),
    mgr: RestructureManager = Depends(mgr_dep),
) -> dict[str, Any]:
    try:
        with JOB_SLOT:  # check-and-start is one step (see core/jobslot.py)
            if mgr.is_running():
                raise fail(409, "restructure.busy")
            if request.app.state.automatic.is_active():
                raise fail(409, "restructure.automatic_running")
            if request.app.state.exporter.is_running():
                raise fail(409, "restructure.export_running")
            if request.app.state.folder_check.is_running():
                raise fail(409, "restructure.check_running")
            folder, guard, cfg = _prepare(body, session, settings, manager)
            n = mgr.start(folder, body.template, cfg, body.token, body.files, guard)
    except (StalePlan, RestructureBusy) as exc:
        raise HTTPException(409, detail(exc)) from exc
    except RestructureError as exc:
        raise HTTPException(400, detail(exc)) from exc
    return {"started": True, "total": n}


@router.post("/cancel")
def cancel(mgr: RestructureManager = Depends(mgr_dep)) -> dict[str, Any]:
    return {"cancelling": mgr.cancel()}


@router.get("/report")
def report(download: bool = False, mgr: RestructureManager = Depends(mgr_dep)) -> Response:
    rep = mgr.report()
    if rep is None:
        raise fail(404, "restructure.no_report")
    headers = {}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="flacflow-restructure-{date.today().isoformat()}.json"'
    return Response(
        json.dumps(localize(rep), indent=2, ensure_ascii=False) + "\n", media_type="application/json", headers=headers
    )
