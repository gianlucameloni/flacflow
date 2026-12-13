"""Preview and run incremental audio transfers between approved export folders."""

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..core.jobslot import JOB_SLOT
from ..core.player_copy import CopyError, PlayerCopyManager
from ..i18n import detail, fail

router = APIRouter(prefix="/api/player-copy")


class FoldersRequest(BaseModel):
    source: str = Field(min_length=1, max_length=4096)
    target: str = Field(min_length=1, max_length=4096)


class CopyRequest(FoldersRequest):
    token: str = Field(pattern=r"^[a-f0-9]{64}$")


@router.get("")
def state(request: Request) -> dict[str, Any]:
    manager: PlayerCopyManager = request.app.state.player_copy
    return manager.view()


@router.post("/preview")
def preview(body: FoldersRequest, request: Request) -> dict[str, Any]:
    manager: PlayerCopyManager = request.app.state.player_copy
    try:
        return manager.preview(body.source, body.target)
    except CopyError as exc:
        raise HTTPException(400, detail(exc)) from exc
    except OSError as exc:
        raise fail(400, "player_copy.io") from exc


@router.post("", status_code=202)
def start(body: CopyRequest, request: Request) -> dict[str, Any]:
    state = request.app.state
    manager: PlayerCopyManager = state.player_copy
    with JOB_SLOT:
        if (
            manager.is_running() or state.exporter.is_running() or state.cleanup.is_running()
            or state.folder_check.is_running() or state.restructure.is_running() or state.automatic.is_active()
        ):
            raise fail(409, "player_copy.busy")
        try:
            return manager.start(body.source, body.target, body.token)
        except CopyError as exc:
            raise HTTPException(400, detail(exc)) from exc
        except OSError as exc:
            raise fail(400, "player_copy.io") from exc


@router.post("/cancel")
def cancel(request: Request) -> dict[str, bool]:
    manager: PlayerCopyManager = request.app.state.player_copy
    return {"cancelling": manager.cancel()}
