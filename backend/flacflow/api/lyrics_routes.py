"""Lyrics from LRCLIB (DESIGN 18.1)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..core.jobslot import JOB_SLOT
from ..core.lyrics_job import LyricsBusy, LyricsError, LyricsJob
from ..db.models import Workspace
from ..i18n import detail, fail
from .deps import require_workspace

router = APIRouter(prefix="/api/lyrics")


def lyrics_dep(request: Request) -> LyricsJob:
    return request.app.state.lyrics


class FetchRequest(BaseModel):
    scope: Literal["all", "albums", "tracks"]
    album_ids: list[int] = Field(default_factory=list)
    track_ids: list[int] = Field(default_factory=list)
    overwrite: bool = False


@router.get("/status")
def status(_ws: Workspace = Depends(require_workspace), job: LyricsJob = Depends(lyrics_dep)) -> dict[str, Any]:
    return job.progress()


@router.post("/fetch", status_code=202)
def fetch(
    body: FetchRequest,
    request: Request,
    ws: Workspace = Depends(require_workspace),
    job: LyricsJob = Depends(lyrics_dep),
) -> dict[str, Any]:
    try:
        with JOB_SLOT:  # check-and-start is one step (see core/jobslot.py)
            if request.app.state.exporter.is_running():
                raise fail(409, "lyrics.export_running")
            n = job.start(ws.id, body.scope, body.album_ids, body.track_ids, body.overwrite)  # type: ignore[arg-type]
    except LyricsBusy as exc:
        raise HTTPException(409, detail(exc)) from exc
    except LyricsError as exc:
        raise HTTPException(404 if exc.msg.code == "lyrics.none_matching" else 400, detail(exc)) from exc
    return {"started": True, "total": n}


@router.post("/cancel")
def cancel(_ws: Workspace = Depends(require_workspace), job: LyricsJob = Depends(lyrics_dep)) -> dict[str, Any]:
    return {"cancelling": job.cancel()}
