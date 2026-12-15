"""Configuration backup (DESIGN 14.12): settings, list, manual run, download, delete."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlmodel import Session

from ..core import backup
from ..core.backup import BackupBusy, BackupManager
from ..core.export import profiles as prof
from ..i18n import detail, fail  # noqa: F401
from ..settings import Settings
from .deps import get_session, get_settings_dep

router = APIRouter(prefix="/api/backup")


def manager_dep(request: Request) -> BackupManager:
    return request.app.state.backups


class BackupSettingsIn(BaseModel):
    backup_enabled: bool | None = None
    backup_time: str | None = None
    backup_keep: int | None = None
    backup_include_secrets: bool | None = None


@router.get("")
def get_backup(
    session: Session = Depends(get_session), mgr: BackupManager = Depends(manager_dep)
) -> dict[str, Any]:
    return mgr.view(session)


@router.put("/settings")
def put_settings(
    body: BackupSettingsIn,
    session: Session = Depends(get_session),
    mgr: BackupManager = Depends(manager_dep),
) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    try:
        for key, val in body.model_dump(exclude_none=True).items():
            clean[key] = backup.VALIDATORS[key](val)
    except ValueError as exc:
        raise HTTPException(400, detail(exc)) from exc
    for key, val in clean.items():
        prof.set_setting(session, backup.KEYS[key], val)
    return mgr.view(session)


@router.post("/run")
def run_backup(
    session: Session = Depends(get_session), mgr: BackupManager = Depends(manager_dep)
) -> dict[str, Any]:
    try:
        mgr.run("manual")
    except BackupBusy:
        raise fail(409, "backup.busy") from None
    except Exception as exc:  # noqa: BLE001 - recorded, logged and notified by the manager
        raise fail(500, "backup.failed", error=str(exc)) from exc
    return mgr.view(session)


@router.get("/{name}/{kind}")
def download(
    name: str, kind: str, settings: Settings = Depends(get_settings_dep)
) -> FileResponse:
    path = backup.resolve_file(settings, name, kind)
    if path is None:
        raise fail(404, "backup.not_found")
    media = "application/json" if kind == "json" else "application/vnd.sqlite3"
    return FileResponse(path, media_type=media, filename=path.name, headers={"Cache-Control": "no-store"})


@router.delete("/{name}", status_code=204)
def delete(name: str, settings: Settings = Depends(get_settings_dep)) -> None:
    if not backup.delete_backup(settings, name):
        raise fail(404, "backup.not_found")
