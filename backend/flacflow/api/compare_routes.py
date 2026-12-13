"""Validation screen routes (DESIGN 12.4-B): references, matching, comparison job, report."""

from __future__ import annotations

import json
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field
from python_multipart.multipart import MultipartParser, parse_options_header
from sqlmodel import Session, select

from ..core.compare.session import (
    MAX_SESSION_UPLOAD_BYTES,
    MAX_UPLOAD_BYTES,
    CompareBusy,
    CompareError,
    CompareManager,
)
from ..core.tags import get_first
from ..core.workspace import WorkspaceManager
from ..db.models import ExportProfile, Track, Workspace
from ..i18n import Msg, detail, error_msg, fail, localize  # noqa: F401
from .deps import get_manager, get_session, require_workspace

router = APIRouter(prefix="/api/compare")


def compare_dep(request: Request) -> CompareManager:
    return request.app.state.compare


def _err(exc: CompareError) -> HTTPException:
    return HTTPException(409 if isinstance(exc, CompareBusy) else 400, detail(exc))


def _ws(session: Session, manager: WorkspaceManager) -> Workspace | None:
    ws = manager.current(session)
    return ws if ws is not None and ws.status == "loaded" else None


@router.get("/browse")
def browse(
    path: str = Query(""),
    scope: Literal["export", "reference"] = Query("export"),
    cmp: CompareManager = Depends(compare_dep),
) -> dict[str, Any]:
    try:
        return cmp.browse(path, scope)
    except FileNotFoundError as exc:
        raise fail(404, "browse.folder_not_found") from exc
    except CompareError as exc:
        raise _err(exc) from exc


@router.get("/tracks")
def workspace_tracks(
    ws: Workspace = Depends(require_workspace), session: Session = Depends(get_session)
) -> list[dict[str, Any]]:
    """Light list of the workspace tracks for the manual-match dropdown."""
    out = []
    for t in session.exec(select(Track).where(Track.workspace_id == ws.id)).all():
        g = lambda k, t=t: get_first(t.current_tags, k) or ""  # noqa: E731
        out.append({"id": t.id, "title": g("TITLE"), "album": g("ALBUM"), "artist": g("ARTIST"),
                    "disc": g("DISCNUMBER"), "track": g("TRACKNUMBER"), "duration": round(t.duration, 1)})  # fmt: skip
    out.sort(key=lambda x: (x["album"].casefold(), x["disc"], x["track"].zfill(4), x["title"].casefold()))
    return out


@router.get("/session")
def get_state(
    cmp: CompareManager = Depends(compare_dep),
    session: Session = Depends(get_session),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    ws = _ws(session, manager)
    st = cmp.state(session)
    st["workspace_open"] = ws is not None
    profiles = session.exec(select(ExportProfile).order_by("id")).all()  # type: ignore[arg-type]
    st["profiles"] = [{"id": p.id, "name": p.name} for p in profiles]
    return st


class AddExport(BaseModel):
    paths: list[str] = Field(min_length=1)


@router.post("/session/references")
def add_references(
    body: AddExport,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    cmp: CompareManager = Depends(compare_dep),
) -> dict[str, Any]:
    try:
        res = cmp.add_export(body.paths)
        cmp.auto_match(session, ws)
    except CompareError as exc:
        raise _err(exc) from exc
    return res


@router.post("/session/references/upload")
async def upload_references(
    request: Request,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    cmp: CompareManager = Depends(compare_dep),
) -> dict[str, Any]:
    """Multipart upload, parsed incrementally and streamed to disk (never held in memory)."""
    ctype, params = parse_options_header(request.headers.get("content-type", ""))
    boundary = params.get(b"boundary")
    if ctype != b"multipart/form-data" or not boundary:
        raise fail(400, "cmp.multipart_expected")
    added: list[str] = []
    errors: list[dict[str, str]] = []
    st: dict[str, Any] = {"field": b"", "value": b"", "headers": {}, "fh": None, "rid": None,
                           "path": None, "name": None, "size": 0, "too_big": False,
                           "why": Msg("cmp.upload_too_big")}  # fmt: skip

    def close_part() -> None:
        fh = st["fh"]
        if fh is None:
            return
        fh.close()
        st["fh"] = None
        if st["too_big"]:
            st["path"].unlink(missing_ok=True)
            errors.append({"name": st["name"], "error": st["why"]})
        else:
            try:
                added.append(cmp.finish_upload(st["rid"], st["path"], st["name"]).id)
            except CompareError as exc:
                errors.append({"name": st["name"], "error": error_msg(exc)})

    def on_part_begin() -> None:
        st.update(headers={}, field=b"", value=b"")

    def on_header_field(data: bytes, s: int, e: int) -> None:
        st["field"] += data[s:e]

    def on_header_value(data: bytes, s: int, e: int) -> None:
        st["value"] += data[s:e]

    def on_header_end() -> None:
        st["headers"][st["field"].lower()] = st["value"]
        st["field"], st["value"] = b"", b""

    def on_headers_finished() -> None:
        _, opts = parse_options_header(st["headers"].get(b"content-disposition", b""))
        fn = opts.get(b"filename")
        if not fn:
            return
        name = fn.decode("utf-8", "replace")
        try:
            rid, path = cmp.upload_target(name)
        except CompareError as exc:
            errors.append({"name": name, "error": error_msg(exc)})
            return
        st.update(fh=open(path, "wb"), rid=rid, path=path, name=name, size=0, too_big=False,  # noqa: SIM115
                  why=Msg("cmp.upload_too_big"), base=cmp.uploaded_bytes())

    def on_part_data(data: bytes, s: int, e: int) -> None:
        if st["fh"] is None or st["too_big"]:
            return
        st["size"] += e - s
        if st["size"] > MAX_UPLOAD_BYTES:
            st["too_big"] = True
            return
        if st["base"] + st["size"] > MAX_SESSION_UPLOAD_BYTES:  # enforced while streaming
            st["too_big"], st["why"] = True, Msg("cmp.upload_session_full")
            return
        st["fh"].write(data[s:e])

    parser = MultipartParser(
        boundary,
        {
            "on_part_begin": on_part_begin, "on_header_field": on_header_field,
            "on_header_value": on_header_value, "on_header_end": on_header_end,
            "on_headers_finished": on_headers_finished, "on_part_data": on_part_data,
            "on_part_end": close_part,
        },
    )  # fmt: skip
    try:
        # parsing, disk writes and tag reading are blocking work: keep them off the event loop
        async for chunk in request.stream():
            await run_in_threadpool(parser.write, chunk)
        await run_in_threadpool(parser.finalize)
    except CompareError as exc:
        raise _err(exc) from exc
    except Exception as exc:  # noqa: BLE001
        if st["fh"] is not None:
            st["fh"].close()
            st["path"].unlink(missing_ok=True)
        raise fail(400, "cmp.upload_invalid", error=str(exc)) from exc
    if added:
        await run_in_threadpool(cmp.auto_match, session, ws)
    return {"added": len(added), "errors": errors}


@router.delete("/session/references/{rid}", status_code=204)
def remove_reference(rid: str, cmp: CompareManager = Depends(compare_dep)) -> None:
    try:
        cmp.remove(rid)
    except CompareError as exc:
        raise _err(exc) from exc


class MatchIn(BaseModel):
    track_id: int | None = None
    included: bool | None = None
    clear: bool = False  # explicit "no match"


@router.put("/session/references/{rid}/match")
def set_match(
    rid: str, body: MatchIn,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    cmp: CompareManager = Depends(compare_dep),
) -> dict[str, Any]:
    if body.track_id is not None:
        t = session.get(Track, body.track_id)
        if t is None or t.workspace_id != ws.id:
            raise fail(404, "track.not_found")
    try:
        return cmp.override(rid, None if body.clear else body.track_id, body.included).view()
    except CompareError as exc:
        raise _err(exc) from exc


@router.post("/session/rematch")
def rematch(
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    cmp: CompareManager = Depends(compare_dep),
) -> dict[str, bool]:
    if cmp.is_running():
        raise fail(409, "cmp.busy")
    cmp.auto_match(session, ws, only_unmanual=False)
    return {"ok": True}


@router.post("/session/match-audio", status_code=202)
def match_audio(
    ws: Workspace = Depends(require_workspace),
    cmp: CompareManager = Depends(compare_dep),
) -> dict[str, bool]:
    try:
        cmp.match_audio(ws.id)  # type: ignore[arg-type]
    except CompareError as exc:
        raise _err(exc) from exc
    return {"ok": True}


class RunIn(BaseModel):
    profile_id: int | None = None


@router.post("/session/run", status_code=202)
def run(
    body: RunIn,
    ws: Workspace = Depends(require_workspace),
    cmp: CompareManager = Depends(compare_dep),
) -> dict[str, Any]:
    try:
        s = cmp.start(body.profile_id, ws.id)  # type: ignore[arg-type]
    except CompareError as exc:
        raise _err(exc) from exc
    return {"status": s.status, "total": s.progress["total"]}


@router.post("/session/cancel")
def cancel(cmp: CompareManager = Depends(compare_dep)) -> dict[str, bool]:
    return {"cancelling": cmp.cancel()}


@router.delete("/session", status_code=204)
def discard(cmp: CompareManager = Depends(compare_dep)) -> None:
    cmp.discard()


@router.get("/session/report")
def report(
    download: bool = False,
    cmp: CompareManager = Depends(compare_dep),
    session: Session = Depends(get_session),
) -> Response:
    try:
        data = cmp.report(session)
    except CompareError as exc:
        raise HTTPException(404, detail(exc)) from exc
    body = json.dumps(localize(data), ensure_ascii=False, indent=2 if download else None)
    headers = {"Content-Disposition": 'attachment; filename="flacflow-compare.json"'} if download else {}
    return Response(body, media_type="application/json", headers=headers)


@router.get("/session/references/{rid}/cover")
def cover(rid: str, side: str = Query("ref", pattern="^(ref|ours)$"), cmp: CompareManager = Depends(compare_dep)) -> Response:
    try:
        data, mime = cmp.cover_bytes(rid, side)
    except CompareError as exc:
        raise HTTPException(404, detail(exc)) from exc
    return Response(data, media_type=mime, headers={"Cache-Control": "private, max-age=60"})
