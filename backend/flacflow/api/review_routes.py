"""Management-only progress and paged results. No endpoint authorizes a file change."""

from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlmodel import Session

from ..core.review_store import PAGE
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
    saved = {row["id"]: row for row in state.review_store.recent(workspace, details)}
    saved.update((job["id"], job) for job in jobs)
    return sorted(saved.values(), key=lambda row: row["started"], reverse=True)


def find(request: Request, key: str, workspace: int | None = Depends(workspace_id)) -> Review:
    job = request.app.state.reviews.find(key, workspace)
    if not job:
        raise fail(404, "reviews.expired")
    return job


@router.get("/{key}")
def result(request: Request, key: str, offset: int = Query(0, ge=0, le=2**53),
           workspace: int | None = Depends(workspace_id)) -> dict[str, Any]:
    job = request.app.state.reviews.find(key, workspace)
    if not job:
        saved = request.app.state.review_store.report(key, workspace, offset)
        if saved is None:
            raise fail(404, "reviews.expired")
        return saved
    summary = job.summary()
    size = len(job.rows)
    end = min(offset + PAGE, size)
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
