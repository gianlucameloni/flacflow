"""Spectral analysis and spectrogram routes (DESIGN 12.2)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from ..core import spectrogram
from ..core.analysis_job import AnalysisManager, album_analysis
from ..core.export.mp3_encoder import ProcessRegistry
from ..core.paths import UnsafePathError, resolve_inside
from ..db.models import Track, Workspace
from ..settings import Settings
from .deps import get_session, get_settings_dep, require_workspace

router = APIRouter(prefix="/api")
# the spectrogram ffmpeg has its own registry: cancelling the analysis must not kill it
_SPECTROGRAM_PROCS = ProcessRegistry()


def analysis_dep(request: Request) -> AnalysisManager:
    return request.app.state.analysis


class RunRequest(BaseModel):
    all: bool = False
    album_ids: list[int] = Field(default_factory=list)
    track_ids: list[int] = Field(default_factory=list)
    force: bool = True


@router.get("/analysis")
def analysis_state(
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    mgr: AnalysisManager = Depends(analysis_dep),
) -> dict[str, Any]:
    tracks = session.exec(select(Track).where(Track.workspace_id == ws.id)).all()
    return {**mgr.progress(), "summary": album_analysis(list(tracks))}


@router.post("/analysis/run", status_code=202)
def analysis_run(
    body: RunRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    mgr: AnalysisManager = Depends(analysis_dep),
) -> dict[str, Any]:
    q = select(Track.id).where(Track.workspace_id == ws.id)
    if not body.all:
        if not body.album_ids and not body.track_ids:
            raise HTTPException(400, "Nessuna traccia o album indicato")
        q = q.where(
            col(Track.album_id).in_(body.album_ids or [-1]) | col(Track.id).in_(body.track_ids or [-1])
        )
    ids = [i for i in session.exec(q).all() if i is not None]
    if not ids:
        raise HTTPException(404, "Nessuna traccia corrispondente")
    return {"queued": mgr.enqueue(ids, body.force), "matched": len(ids)}


@router.post("/analysis/cancel")
def analysis_cancel(
    _ws: Workspace = Depends(require_workspace), mgr: AnalysisManager = Depends(analysis_dep)
) -> dict[str, Any]:
    running = mgr.is_running()
    mgr.cancel(wait=False)
    return {"cancelling": running}


@router.get("/tracks/{track_id}/spectrogram")
def track_spectrogram(
    track_id: int,
    request: Request,
    w: int | None = Query(None),
    h: int | None = Query(None),
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> FileResponse:
    t = session.get(Track, track_id)
    if t is None or t.workspace_id != ws.id:
        raise HTTPException(404, "Traccia non trovata")
    try:
        src = resolve_inside(settings.source, t.rel_path)
        st = src.stat()
    except (OSError, UnsafePathError) as exc:
        raise HTTPException(404, "File sorgente non disponibile") from exc
    w, h = spectrogram.clamp_size(w, h)
    key = spectrogram.cache_key(t.rel_path, st.st_size, st.st_mtime_ns)
    try:
        path = spectrogram.generate(
            src, settings.spectrograms_dir, key, w, h, request.app.state.gate, _SPECTROGRAM_PROCS
        )
    except spectrogram.Busy as exc:
        raise HTTPException(503, str(exc), headers={"Retry-After": "5"}) from exc
    except RuntimeError as exc:
        raise HTTPException(500, f"Spettrogramma non generato: {exc}") from exc
    x, y, pw, ph = spectrogram.plot_box(t.sample_rate, w, h)
    return FileResponse(
        path,
        media_type="image/png",
        headers={
            "Cache-Control": "private, max-age=3600",
            "X-Plot-Box": f"{x},{y},{pw},{ph}",
            "X-Nyquist": str(t.sample_rate // 2),
        },
    )
