"""Preview and run incremental audio transfers between approved export folders."""

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..core.jobslot import JOB_SLOT
from ..core.player_copy import CopyError, PlayerCopyManager, Selection
from ..core.reviews import Review
from ..i18n import detail, fail
from .review_routes import launch

router = APIRouter(prefix="/api/player-copy")


class FoldersRequest(BaseModel):
    source: str = Field(min_length=1, max_length=4096)
    target: str = Field(min_length=1, max_length=4096)


Relative = Annotated[str, Field(max_length=4096)]


class SelectionRequest(BaseModel):
    albums: list[Relative] = Field(default_factory=list, max_length=10000)
    playlists: list[Relative] = Field(default_factory=list, max_length=10000)

    def value(self) -> Selection:
        return Selection(tuple(sorted(set(self.albums))), tuple(sorted(set(self.playlists))))


class TransferRequest(FoldersRequest):
    selection: SelectionRequest | None = None
    update: bool = False

    def scope(self) -> Selection | None:
        return self.selection.value() if self.selection is not None else None


class CopyRequest(TransferRequest):
    token: str = Field(pattern=r"^[a-f0-9]{64}$")


@router.get("")
def state(request: Request) -> dict[str, Any]:
    manager: PlayerCopyManager = request.app.state.player_copy
    return manager.view()


@router.post("/catalog")
def catalog(body: FoldersRequest, request: Request) -> dict[str, Any]:
    manager: PlayerCopyManager = request.app.state.player_copy
    try:
        return manager.catalog(body.source, body.target)
    except CopyError as exc:
        raise HTTPException(400, detail(exc)) from exc
    except OSError as exc:
        raise fail(400, "player_copy.io") from exc


@router.post("/preview")
def preview(body: TransferRequest, request: Request) -> dict[str, Any]:
    manager: PlayerCopyManager = request.app.state.player_copy
    if request.headers.get("X-Shared-Preview") == "1":
        job = Review("player", None, body.model_dump())

        def prepare() -> None:
            try:
                view = manager.preview(body.source, body.target, body.scope(), body.update, job)
                job.rows.append(view)
            except CopyError as exc:
                job.context["error"] = detail(exc)
                raise

        active = launch(request.app.state.reviews, job, prepare)
        # Keep the original response shape for the transfer form and existing API clients.
        active.thread.join()
        if active.status != "done":
            if "error" in active.context:
                raise HTTPException(400, active.context["error"])
            raise fail(409 if active.cancelled else 400, "reviews.stopped" if active.cancelled else "player_copy.io")
        return active.rows[0]
    try:
        return manager.preview(body.source, body.target, body.scope(), body.update)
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
            return manager.start(body.source, body.target, body.token, body.scope(), body.update)
        except CopyError as exc:
            raise HTTPException(400, detail(exc)) from exc
        except OSError as exc:
            raise fail(400, "player_copy.io") from exc


@router.post("/cancel")
def cancel(request: Request) -> dict[str, bool]:
    manager: PlayerCopyManager = request.app.state.player_copy
    return {"cancelling": manager.cancel()}
