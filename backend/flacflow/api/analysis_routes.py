"""Spectral analysis and spectrogram routes (DESIGN 12.2)."""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import load_only
from sqlmodel import Session, col, select

from ..core import rip_notes, sources, spectrogram
from ..core.analysis_job import AnalysisManager, album_analysis
from ..core.audio_window import WINDOW_SECONDS, read_audio_window
from ..core.export.mp3_encoder import ProcessRegistry
from ..core.paths import UnsafePathError
from ..db.models import Album, Track, Workspace
from ..i18n import detail, error_msg, fail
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


@router.get("/albums/{album_id}/rip-notes")
def album_rip_notes(
    album_id: int,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> rip_notes.Report:
    album = session.exec(select(Album).where(Album.id == album_id, Album.workspace_id == ws.id)).first()
    if album is None:
        raise fail(404, "album.not_found")
    paths = session.exec(
        select(Track.rel_path).where(Track.workspace_id == ws.id, Track.album_id == album_id)
    ).all()
    return rip_notes.collect(settings, ws, album.folder_rel, paths)


@router.get("/analysis")
def analysis_state(
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    mgr: AnalysisManager = Depends(analysis_dep),
) -> dict[str, Any]:
    tracks = session.exec(select(Track).options(load_only(
        Track.lossy, Track.analysis_status, Track.analysis_size, Track.analysis_mtime_ns,
        Track.size, Track.mtime_ns, Track.analysis_data,
    )).where(Track.workspace_id == ws.id)).all()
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
            raise fail(400, "integrity.none_given")
        q = q.where(
            col(Track.album_id).in_(body.album_ids or [-1]) | col(Track.id).in_(body.track_ids or [-1])
        )
    ids = [i for i in session.exec(q).all() if i is not None]
    if not ids:
        raise fail(404, "integrity.none_matching")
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
        raise fail(404, "track.not_found")
    try:
        src = sources.resolve_source(settings, t.rel_path)
        st = src.stat()
    except (OSError, UnsafePathError) as exc:
        raise fail(404, "track.source_unavailable") from exc
    w, h = spectrogram.clamp_size(w, h)
    key = spectrogram.cache_key(t.rel_path, st.st_size, st.st_mtime_ns)
    try:
        path = spectrogram.generate(
            src, settings.spectrograms_dir, key, w, h, request.app.state.gate, _SPECTROGRAM_PROCS
        )
    except spectrogram.Busy as exc:
        raise HTTPException(503, detail(exc), headers={"Retry-After": "5"}) from exc
    except RuntimeError as exc:
        raise fail(500, "spectrogram.failed", error=error_msg(exc)) from exc
    x, y, pw, ph = spectrogram.plot_box(t.sample_rate, w, h)
    return FileResponse(
        path,
        media_type="image/png",
        headers={
            "Cache-Control": "private, max-age=3600",
            "X-Plot-Box": f"{x},{y},{pw},{ph}",
            "X-Nyquist": str(t.sample_rate // 2),
            # showspectrumpic uses twice the plot height at vertical orientation and native range.
            "X-FFT-Size": str(2 * h),
            "X-Spectrum-Floor": str(-spectrogram.DYNAMIC_RANGE_DB),
        },
    )


_AUDIO_MIME = {"mp3": "audio/mpeg", "aac": "audio/mp4", "opus": "audio/ogg", "vorbis": "audio/ogg"}
_RANGE = re.compile(r"bytes=\s*(\d*)\s*-\s*(\d*)(?:\s*,\s*\d*\s*-\s*\d*)*\s*$")


def _range_ok(header: str, size: int) -> bool:
    """False for a Range header that is malformed or cannot be satisfied (answered with 416)."""
    m = _RANGE.match(header)
    if m is None:
        return False
    a, b = m.group(1), m.group(2)
    if not a and not b:
        return False
    if a and b and int(a) > int(b):
        return False
    if a and int(a) >= size:
        return False
    return not (not a and int(b) == 0)


@router.get("/tracks/{track_id}/audio")
def track_audio(
    track_id: int,
    request: Request,
    window_start: float | None = Query(None, ge=0, le=172800),
    window_rate: int = Query(48000, ge=8000, le=192000),
    window_length: float = Query(WINDOW_SECONDS, ge=0.1, le=WINDOW_SECONDS),
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> Response:
    """Browser playback (DESIGN 17.3): the playable FLAC (the staged copy for converted sources
    and ZIP members; a lossy source plays as it is), read only, with HTTP range support (Starlette's ``FileResponse``)."""
    t = session.get(Track, track_id)
    if t is None or t.workspace_id != ws.id:
        raise fail(404, "track.not_found")
    try:
        src = sources.resolve_source(settings, t.rel_path)
        if not src.is_file():
            raise OSError
    except (OSError, UnsafePathError) as exc:
        raise fail(404, "track.source_unavailable") from exc
    if window_start is not None:
        return read_audio_window(
            src, window_start, window_rate, channels=t.channels, gate=request.app.state.gate, length=window_length,
        )
    size = src.stat().st_size
    if (rng := request.headers.get("range")) and not _range_ok(rng, size):
        return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
    return FileResponse(
        src,
        media_type=_AUDIO_MIME.get(t.codec or "", "audio/flac") if t.lossy else "audio/flac",
        headers={"Cache-Control": "private, max-age=600"},
    )
