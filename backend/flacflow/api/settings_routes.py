"""Routes for general settings and JSON settings import and export."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field, StrictBool, StrictFloat, ValidationError
from sqlmodel import Session

from ..core import (
    archive_rules,
    cover_search,
    eq_presets,
    fanart,
    general,
    history,
    intl_compose,
    intl_import,
    markets,
    providers,
    purchases,
    settings_io,
    settings_reset,
    sources,
    tag_formats,
    tag_schema,
)
from ..core.export import profiles as prof
from ..core.jobslot import JOB_SLOT
from ..core.subsonic_devices import State
from ..core.workspace import WorkspaceManager
from ..i18n import LocalizedValueError, Msg, detail, error_msg, fail, validation_msg  # noqa: F401
from ..settings import Settings
from .deps import get_manager, get_session, get_settings_dep

router = APIRouter(prefix="/api/settings")


class GeneralIn(BaseModel):
    disc_regex: str | None = None
    cover_names: list[str] | None = None
    itunes_metadata: StrictBool | None = None
    itunes_covers: StrictBool | None = None
    accuraterip_enabled: StrictBool | None = None
    auto_analyze: bool | None = None
    dsd_rate: str | None = None
    review_retention_minutes: int | None = Field(default=None, strict=True, ge=15, le=10080)
    max_encoders: int | None = Field(default=None, strict=True, ge=1, le=general.MAX_AUDIO_WORKERS)
    cover_min_side: int | None = None
    archive_dir: str | None = None
    archive_rules: list[dict[str, Any]] | None = None
    purchases_interval_min: int | None = None
    history_retention_days: int | None = None
    detect_threshold: float | None = None
    detect_margin: float | None = None
    intl_format: str | None = None
    intl_import_mode: str | None = None
    edition_markets: dict[str, list[str] | StrictBool] | None = None
    edition_suffixes: list[str] | None = None
    edition_duration_percent: StrictFloat | None = None
    intl_preference: str | None = None
    album_fields: list[str] | None = None
    date_precision: str | None = None
    tag_schema: dict[str, Any] | None = None
    fanart_api_key: str | None = None  # write-only; "" clears it
    discogs_token: str | None = None  # write-only; "" clears it


def _ws_dir(settings: Settings, session: Session, manager: WorkspaceManager) -> Path | None:
    ws = manager.current(session)
    return sources.guard_dir(settings, ws)


class FanartCheck(BaseModel):
    key: str | None = None


@router.post("/general/test-fanart")
def test_fanart(
    body: FanartCheck,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, str]:
    key, origin = general.fanart_key(session)
    if origin != "env" and body.key is not None:
        key = body.key.strip()
    return {"status": fanart.check(cover_search.user_agent(settings.version), key)}


@router.get("/general")
def get_general(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    return general.view(session, settings, _ws_dir(settings, session, manager))


@router.put("/general")
def put_general(
    request: Request,
    body: GeneralIn,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    ws_dir = _ws_dir(settings, session, manager)
    new_archive: str | None = None
    if body.archive_dir is not None:
        resolved, err = general.validate_archive_dir(session, settings, body.archive_dir, ws_dir)
        if err:
            raise HTTPException(400, detail(err))
        new_archive = str(resolved) if resolved is not None else ""
    new_rules: list[dict[str, str]] | None = None
    if body.archive_rules is not None:
        try:
            new_rules = archive_rules.validate_rules(session, settings, body.archive_rules, ws_dir)
        except ValueError as exc:
            raise HTTPException(400, detail(exc)) from exc
    new_interval: int | None = None
    new_retention: int | None = None
    try:
        if body.history_retention_days is not None:
            new_retention = history.validate_retention_days(body.history_retention_days)
        if body.purchases_interval_min is not None:
            new_interval = purchases.validate_interval(body.purchases_interval_min)
        new_thr = None if body.detect_threshold is None else providers.validate_fraction(
            body.detect_threshold, Msg("prov.what_threshold"))
        new_margin = None if body.detect_margin is None else providers.validate_fraction(
            body.detect_margin, Msg("prov.what_margin"))
        new_regex = None if body.disc_regex is None else general.validate_disc_regex(body.disc_regex)
        new_names = None if body.cover_names is None else general.validate_cover_names(body.cover_names)
        new_dsd = None if body.dsd_rate is None else general.validate_dsd_rate(body.dsd_rate)
        new_intl = None if body.intl_format is None else intl_compose.validate_format(body.intl_format)
        new_intl_import = None if body.intl_import_mode is None else intl_import.validate_mode(body.intl_import_mode)
        if body.edition_markets is not None:
            markets.validate(body.edition_markets)
        suffixes = None if body.edition_suffixes is None else general.validate_suffixes(body.edition_suffixes)
        percent = body.edition_duration_percent
        if percent is not None:
            general.validate_duration_percent(percent)
        new_preference = None if body.intl_preference is None else general.validate_intl_preference(body.intl_preference)
        new_album_fields = None if body.album_fields is None else general.validate_album_fields(body.album_fields)
        new_precision = None if body.date_precision is None else tag_formats.validate_precision(body.date_precision)
        new_tag_schema = None if body.tag_schema is None else tag_schema.validate_schema(body.tag_schema)
        if new_tag_schema is not None and "album" not in body.tag_schema:  # an older client: keep the album list
            new_tag_schema = tag_schema.keep_album(new_tag_schema, tag_schema.get_album_fields(session))
        if new_tag_schema is not None and "keep" not in body.tag_schema:  # an older client: keep the keep list
            new_tag_schema = tag_schema.keep_keep(new_tag_schema, tag_schema.get_schema(session)["keep"])
        new_fanart = None if body.fanart_api_key is None else body.fanart_api_key.strip()
        if new_fanart and fanart.configuration(new_fanart) == "invalid":
            raise LocalizedValueError(Msg("fanart.invalid"))
        new_token = None if body.discogs_token is None else general.validate_discogs_token(body.discogs_token)
        new_cover_min = None if body.cover_min_side is None else general.validate_cover_min_side(body.cover_min_side)
    except ValueError as exc:
        raise HTTPException(400, detail(exc)) from exc
    if new_thr is not None:
        prof.set_setting(session, providers.SETTING_THRESHOLD, new_thr)
    if new_margin is not None:
        prof.set_setting(session, providers.SETTING_MARGIN, new_margin)
    if new_regex is not None:
        prof.set_setting(session, general.SETTING_DISC_REGEX, new_regex)
    if new_names is not None:
        prof.set_setting(session, general.SETTING_COVER_NAMES, new_names)
    if new_dsd is not None:
        prof.set_setting(session, general.SETTING_DSD_RATE, new_dsd)
    if body.review_retention_minutes is not None:
        prof.set_setting(session, general.SETTING_REVIEW_MINUTES, body.review_retention_minutes)
        request.app.state.review_store.set_minutes(body.review_retention_minutes)
        request.app.state.bus.publish("reviews.changed")
    if body.max_encoders is not None and "max_encoders" not in settings.model_fields_set:
        prof.set_setting(session, general.SETTING_MAX_ENCODERS, body.max_encoders)
    if new_cover_min is not None:
        general.remember_disabled(session, general.SETTING_COVER_MIN_SIDE, new_cover_min)
        prof.set_setting(session, general.SETTING_COVER_MIN_SIDE, new_cover_min)
    if new_intl is not None:
        prof.set_setting(session, intl_compose.SETTING_FORMAT, new_intl)
    if new_intl_import is not None:
        prof.set_setting(session, intl_import.SETTING, new_intl_import)
    if new_preference is not None:
        prof.set_setting(session, general.SETTING_INTL_PREFERENCE, new_preference)
    if suffixes is not None:
        prof.set_setting(session, general.SETTING_EDITION_SUFFIXES, suffixes)
    if new_precision is not None:
        prof.set_setting(session, tag_formats.SETTING_DATE_PRECISION, new_precision)
    if new_tag_schema is not None:
        prof.set_setting(session, tag_schema.SETTING_TAG_SCHEMA, new_tag_schema)
    if new_album_fields is not None:  # the old way to set the album fields: the schema's album list
        tag_schema.set_album(session, new_album_fields)
    if new_fanart is not None and general.fanart_key(session)[1] != "env":
        prof.set_setting(session, general.SETTING_FANART_KEY, new_fanart)
    if new_token is not None:
        prof.set_setting(session, general.SETTING_DISCOGS_TOKEN, new_token)
    if body.edition_markets is not None:
        prof.set_setting(session, markets.KEY, body.edition_markets)
    if percent is not None:
        prof.set_setting(session, general.SETTING_DURATION_PERCENT, percent)
    if body.itunes_metadata is not None:
        prof.set_setting(session, "itunes_metadata", body.itunes_metadata)
    if body.itunes_covers is not None:
        prof.set_setting(session, "itunes_covers", body.itunes_covers)
    if body.accuraterip_enabled is not None:
        prof.set_setting(session, general.SETTING_ACCURATERIP_ENABLED, body.accuraterip_enabled)
    if body.auto_analyze is not None:
        prof.set_setting(session, "auto_analyze", bool(body.auto_analyze))
    if new_archive is not None:
        prof.set_setting(session, general.SETTING_ARCHIVE_DIR, new_archive)
    if new_rules is not None:
        prof.set_setting(session, archive_rules.SETTING_ARCHIVE_RULES, new_rules)
    if new_retention is not None:
        prof.set_setting(session, history.SETTING_RETENTION, new_retention)
        history.prune_old(session.get_bind())  # type: ignore[arg-type]
    if new_interval is not None:
        general.remember_disabled(session, purchases.SETTING_INTERVAL, new_interval)
        prof.set_setting(session, purchases.SETTING_INTERVAL, new_interval)
        request.app.state.purchases.poke()
    return general.view(session, settings, ws_dir)


class RegexTest(BaseModel):
    disc_regex: str
    names: list[str]


@router.post("/general/test-regex")
def test_regex(body: RegexTest) -> dict[str, Any]:
    try:
        return {"ok": True, "results": general.test_disc_regex(body.disc_regex, body.names[:200])}
    except ValueError as exc:
        return {"ok": False, "error": error_msg(exc), "results": []}


# ------------------------------------------------------------------ settings file


@router.get("/eq-presets")
def get_eq_presets(session: Session = Depends(get_session)) -> eq_presets.PresetState:
    return eq_presets.get(session)


@router.put("/eq-presets")
def save_eq_presets(body: Any = Body(), session: Session = Depends(get_session)) -> eq_presets.PresetState:
    try:
        incoming = eq_presets.PresetState.model_validate(body)
    except ValidationError as exc:
        raise fail(422, "eq_presets.invalid", error=validation_msg(exc)) from exc
    try:
        return eq_presets.replace(session, incoming)
    except eq_presets.Changed as exc:
        raise fail(409, exc.msg) from exc


@router.get("/file")
def download_settings(
    include_secrets: bool = Query(False),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> Response:
    doc = settings_io.export_document(session, settings, include_secrets)
    name = f"flacflow-settings-{date.today().isoformat()}.json"
    return Response(
        json.dumps(doc, indent=2, ensure_ascii=False) + "\n",
        media_type="application/json",
        headers={"Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="{name}"'},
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
        settings_io.validate_against(session, p, body.mode, settings)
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
        raise HTTPException(422, detail(Msg("settings.invalid_document"), errors=exc.errors)) from exc
    return {"valid": True, "errors": [], **pv}


@router.get("/busy")
def busy(request: Request) -> dict[str, bool]:
    return {"busy": settings_reset.busy(request.app.state)}


class ResetRequest(BaseModel):
    token: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirm: Literal[True]


@router.post("/reset/preview")
def preview_reset(request: Request, session: Session = Depends(get_session)) -> dict[str, Any]:
    state = request.app.state
    with state.subsonic.lock:
        return settings_reset.plan(session, state.settings, state.subsonic)[1]


@router.post("/reset")
def reset(body: ResetRequest, request: Request, session: Session = Depends(get_session)) -> dict[str, str]:
    state = request.app.state
    devices = state.subsonic
    with JOB_SLOT, devices.lock:
        if settings_reset.busy(state):
            raise fail(409, "workspace.switch_busy")
        eq_presets.begin_write(session)
        parsed, preview = settings_reset.plan(session, state.settings, devices)
        if body.token != preview["token"]:
            raise fail(409, "settings.reset_changed")
        previous = devices.read()
        try:
            target = settings_reset.snapshot(state.settings, devices)
        except Exception as exc:
            raise fail(500, "backup.failed", error=str(exc)) from exc
        settings_reset.apply(session, parsed)
        if previous.enabled or previous.devices:
            devices.save(State())
        try:
            session.commit()
        except Exception:
            if previous.enabled or previous.devices:
                devices.save(previous)
            raise
        state.review_store.set_minutes(general.review_minutes(session))
        state.bus.publish("reviews.changed")
        return {"backup": target.name}
