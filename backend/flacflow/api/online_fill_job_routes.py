"""Bulk online fill (DESIGN 18.20): a background job that looks the missing tags of many albums up and COLLECTS the
proposals (nothing is written by it), and one apply for the ticked ones (ONE undoable changeset)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlmodel import Session

from ..core import metadata_review, overlay
from ..core import online_fill_job as job_
from ..core.events import EventBus
from ..core.jobslot import JOB_SLOT
from ..core.online_fill_job import OnlineFillJob
from ..core.workspace import WorkspaceManager
from ..db.models import Workspace
from ..i18n import Msg, detail, fail
from .deps import get_bus, get_manager, get_session, require_workspace
from .edit_routes import _bad_request
from .intl_routes import _tracks
from .routes import _get_album, _history_result

router = APIRouter(prefix="/api/online-fill")


def job_dep(request: Request) -> OnlineFillJob:
    return request.app.state.online_fill_job


class StartRequest(BaseModel):
    tags: list[str] | None = None
    album_ids: list[int] | None = None


class BatchEdit(BaseModel):
    album_id: int
    review_revision: str | None = None
    tag: str
    value: str
    track_ids: list[int] = Field(min_length=1)
    source: str | None = None


class BatchApplyRequest(BaseModel):
    edits: list[BatchEdit] = Field(min_length=1)


@router.get("/job")
def status(_ws: Workspace = Depends(require_workspace), job: OnlineFillJob = Depends(job_dep)) -> dict[str, Any]:
    return job.progress()


@router.post("/job", status_code=202)
def start(
    body: StartRequest,
    request: Request,
    ws: Workspace = Depends(require_workspace),
    job: OnlineFillJob = Depends(job_dep),
) -> dict[str, Any]:
    try:
        with JOB_SLOT:  # check-and-start is one step (see core/jobslot.py)
            if request.app.state.exporter.is_running() or request.app.state.cleanup.is_running():
                raise fail(409, "online_fill.job_other_running")
            n = job.start(ws.id, body.tags, body.album_ids)  # type: ignore[arg-type]
    except job_.OnlineFillJobBusy as exc:
        raise HTTPException(409, detail(exc)) from exc
    except job_.OnlineFillJobError as exc:
        raise HTTPException(404 if exc.msg.code == "online_fill.job_none_matching" else 400, detail(exc)) from exc
    return {"started": True, "total": n}


@router.post("/job/cancel")
def cancel(_ws: Workspace = Depends(require_workspace), job: OnlineFillJob = Depends(job_dep)) -> dict[str, Any]:
    return {"cancelling": job.cancel()}


@router.post("/job/apply")
def apply(
    body: BatchApplyRequest,
    request: Request,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
    job: OnlineFillJob = Depends(job_dep),
) -> dict[str, Any]:
    """Write the ticked proposals of the whole batch: ONE undoable changeset. Values that appeared in the meantime
    are skipped (never overwritten)."""
    try:
        with JOB_SLOT:  # check-and-write is one step (see core/jobslot.py)
            if request.app.state.exporter.is_running():
                raise fail(409, "online_fill.export_running")
            with overlay.mutation(session):
                proposals = {i["album_id"]: i for i in job.progress()["items"]}
                for aid, revision in {(e.album_id, e.review_revision) for e in body.edits if e.review_revision}:
                    album = _get_album(session, ws, aid)
                    if metadata_review.snapshot(session, album, _tracks(session, aid))["review_revision"] != revision:
                        raise fail(409, "edition.preview_changed")
                for e in body.edits:
                    if e.review_revision is None:
                        continue  # previous clients only filled blank values
                    item = proposals.get(e.album_id)
                    if not item or item.get("review_revision") != e.review_revision or not any(
                        metadata_review.offer_key(f, False) == metadata_review.offer_key(e.model_dump(), False)
                        for f in item["fields"]
                    ):
                        raise fail(409, "edition.preview_changed")
                items, sources, skipped, written = job_.apply_edits(
                    session, ws.id, [e.model_dump() for e in body.edits]  # type: ignore[arg-type]
                )
                changes = overlay.tag_changes(session, ws, items)
                n = sum(len(overlay.modified_keys(c.before["tags"], c.after["tags"])) for c in changes)
                source: Any = ", ".join(sources) if sources else Msg("online_fill.source_unknown")
                cs = overlay.record_changeset(
                    session, ws, Msg("cs.online_fill", source=source, n=n), changes, kind="bulk",
                    review={"bulk": [
                        {"album_id": e.album_id, "tag": e.tag, "source": e.source,
                         "release": (proposals.get(e.album_id, {}).get("release") or {}).get("id")}
                        for e in body.edits if (e.album_id, e.tag) in written
                    ]},
                )
                revisions = {
                    aid: metadata_review.snapshot(session, _get_album(session, ws, aid), _tracks(session, aid))["review_revision"]
                    for aid in {album_id for album_id, _ in written}
                }
                job.forget_applied(written, revisions)
    except HTTPException:
        raise
    except overlay.OverlayError as exc:
        raise _bad_request(exc) from exc
    return {**_history_result(cs, session, ws, bus, manager), "tags_written": n, "skipped": skipped}
