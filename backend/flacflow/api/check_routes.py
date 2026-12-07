"""Verifica cartella (DESIGN 14.4) and the destination check (DESIGN 14.3)."""

from __future__ import annotations

import json
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlmodel import Session

from ..core.dest_check import DestinationCheckManager
from ..core.folder_check import FolderCheckBusy, FolderCheckError, FolderCheckManager
from ..core.jobslot import JOB_SLOT
from ..db.models import ExportProfile
from .deps import get_session

router = APIRouter(prefix="/api")


def folder_dep(request: Request) -> FolderCheckManager:
    return request.app.state.folder_check


def dest_dep(request: Request) -> DestinationCheckManager:
    return request.app.state.dest_check


# ------------------------------------------------------------------ verifica cartella


class FolderCheckRequest(BaseModel):
    path: str


@router.get("/folder-check")
def folder_check_state(mgr: FolderCheckManager = Depends(folder_dep)) -> dict[str, Any]:
    return mgr.progress()


@router.post("/folder-check", status_code=202)
def folder_check_start(
    body: FolderCheckRequest, request: Request, mgr: FolderCheckManager = Depends(folder_dep)
) -> dict[str, Any]:
    """Check a folder inside the export roots (read-only on the files)."""
    with JOB_SLOT:
        if request.app.state.exporter.is_running():
            raise HTTPException(409, "Export in corso: attendi la fine prima di verificare")
        if request.app.state.restructure.is_running():
            raise HTTPException(409, "Applica struttura in corso: attendi la fine prima di verificare")
        if request.app.state.automatic.is_active():
            raise HTTPException(409, "Elaborazione automatica in corso: attendi la fine prima di verificare")
        try:
            n = mgr.start(body.path)
        except FolderCheckBusy as exc:
            raise HTTPException(409, str(exc)) from exc
        except FolderCheckError as exc:
            raise HTTPException(400, str(exc)) from exc
    if n == 0:
        raise HTTPException(404, "Nessun file audio (FLAC, MP3, Opus, M4A) in questa cartella")
    return {"started": True, "total": n}


@router.post("/folder-check/cancel")
def folder_check_cancel(mgr: FolderCheckManager = Depends(folder_dep)) -> dict[str, Any]:
    return {"cancelling": mgr.cancel()}


@router.get("/folder-check/report")
def folder_check_report(download: bool = False, mgr: FolderCheckManager = Depends(folder_dep)) -> Response:
    rep = mgr.report()
    if rep is None:
        raise HTTPException(404, "Nessun report: avvia una verifica")
    headers = {}
    if download:
        name = f"flacflow-verifica-{date.today().isoformat()}.json"
        headers["Content-Disposition"] = f'attachment; filename="{name}"'
    return Response(
        json.dumps(rep, indent=2, ensure_ascii=False) + "\n", media_type="application/json", headers=headers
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
        raise HTTPException(404, "Profilo di export non trovato")
    started = mgr.ensure(body.profile_id, list(body.destinations), body.force)
    return {"started": started, **mgr.view()}



@router.post("/destination-check/cancel")
def dest_check_cancel(mgr: DestinationCheckManager = Depends(dest_dep)) -> dict[str, Any]:
    running = mgr.is_running()
    mgr.cancel()
    return {"cancelling": running}
