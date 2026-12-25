"""Management-only progress and paged results. No endpoint authorizes a file change."""

from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlmodel import Session

from ..core.reviews import Busy, Review, Reviews
from ..i18n import fail
from .deps import get_session

router = APIRouter(prefix="/api/reviews")


def launch(manager: Reviews, job: Review, work) -> Review:
    try:
        return manager.start(job, work)
    except Busy as exc:
        raise fail(409, "reviews.busy") from exc


def workspace_id(request: Request, session: Session = Depends(get_session)) -> int | None:
    ws = request.app.state.manager.current(session)
    return ws.id if ws and ws.status == "loaded" else None


@router.get("")
def recent(request: Request, details: bool = False, workspace: int | None = Depends(workspace_id)) -> list[dict]:
    state = request.app.state
    jobs = state.reviews.list(workspace)
    if workspace is not None:
        jobs.extend(state.preview_results.recent(workspace, state.cleanup_previews, details))
    return sorted(jobs, key=lambda row: row["started"], reverse=True)


def find(request: Request, key: str, workspace: int | None = Depends(workspace_id)) -> Review:
    job = request.app.state.reviews.find(key, workspace)
    if not job:
        raise fail(404, "reviews.expired")
    return job


@router.get("/{key}")
def result(offset: int = Query(0, ge=0), job: Review = Depends(find)) -> dict[str, Any]:
    summary = job.summary()
    size = len(job.rows)
    end = min(offset + 500, size)
    return {**summary, "context": job.context if not offset else None, "rows": job.rows[offset:end],
            "more": end < size}


@router.post("/{key}/stop")
def stop(request: Request, key: str, workspace: int | None = Depends(workspace_id)) -> dict:
    if request.app.state.preview_results.cancel(workspace, key):
        return {"id": key}
    job = find(request, key, workspace)
    if job.status == "running":
        job.cancel()
    return job.summary()
