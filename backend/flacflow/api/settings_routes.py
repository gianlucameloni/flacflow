"""Phase 5 routes: general settings and settings import/export (JSON)."""

from __future__ import annotations

import json
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlmodel import Session

from ..core import general, settings_io
from ..core.export import profiles as prof
from ..settings import Settings
from .deps import get_session, get_settings_dep

router = APIRouter(prefix="/api/settings")


class GeneralIn(BaseModel):
    disc_regex: str | None = None
    cover_names: list[str] | None = None
    processed_dir: str | None = None
    auto_analyze: bool | None = None


@router.get("/general")
def get_general(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep)
) -> dict[str, Any]:
    return general.view(session, settings)


@router.put("/general")
def put_general(
    body: GeneralIn,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    try:
        new_regex = None if body.disc_regex is None else general.validate_disc_regex(body.disc_regex)
        new_names = None if body.cover_names is None else general.validate_cover_names(body.cover_names)
        new_proc = (
            None
            if body.processed_dir is None
            else general.validate_processed_dir(settings, body.processed_dir)
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if new_regex is not None:
        prof.set_setting(session, general.SETTING_DISC_REGEX, new_regex)
    if new_names is not None:
        prof.set_setting(session, general.SETTING_COVER_NAMES, new_names)
    if new_proc is not None:
        prof.set_setting(session, prof.SETTING_PROCESSED, new_proc)
    if body.auto_analyze is not None:
        prof.set_setting(session, "auto_analyze", bool(body.auto_analyze))
    return general.view(session, settings)


class RegexTest(BaseModel):
    disc_regex: str
    names: list[str]


@router.post("/general/test-regex")
def test_regex(body: RegexTest) -> dict[str, Any]:
    try:
        return {"ok": True, "results": general.test_disc_regex(body.disc_regex, body.names[:200])}
    except ValueError as exc:
        return {"ok": False, "error": str(exc), "results": []}


# ------------------------------------------------------------------ settings file


@router.get("/file")
def download_settings(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep)
) -> Response:
    doc = settings_io.export_document(session, settings)
    name = f"flacflow-settings-{date.today().isoformat()}.json"
    return Response(
        json.dumps(doc, indent=2, ensure_ascii=False) + "\n",
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


class ImportRequest(BaseModel):
    document: Any
    mode: Literal["replace", "merge"] = "replace"


@router.post("/file/preview")
def preview_import(
    body: ImportRequest,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    p = settings_io.parse_document(body.document, settings)
    if not p.errors:
        settings_io.validate_against(session, p, body.mode)
    if p.errors:
        return {"valid": False, "errors": p.errors}
    return {"valid": True, "errors": [], **settings_io.preview(session, p, body.mode, settings)}


@router.post("/file/import")
def import_settings(
    body: ImportRequest,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    try:
        pv = settings_io.import_document(session, body.document, body.mode, settings)
    except settings_io.ImportInvalid as exc:
        raise HTTPException(422, {"message": "Documento non valido", "errors": exc.errors}) from exc
    return {"valid": True, "errors": [], **pv}
