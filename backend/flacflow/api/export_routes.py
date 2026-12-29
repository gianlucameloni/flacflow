"""Routes for encoder and export profiles, export settings, plans, runs and cleanup."""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, StrictBool, ValidationError
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, func, select
from starlette.concurrency import run_in_threadpool

from ..core import cleanup as cleanup_mod
from ..core import dest_check, general, overlay, sources, tiers, versions
from ..core.audio_window import WINDOW_SECONDS, pcm_window
from ..core.cleanup_job import CleanupManager
from ..core.cleanup_preview import PreviewManager, PreviewStopped
from ..core.events import EventBus
from ..core.export import audit, audition, conflicts, planner, recovery, tag_preview
from ..core.export import destinations as dst
from ..core.export import profiles as prof
from ..core.export.runner import ExportBusy, ExportManager, summarize
from ..core.intl_compose import OriginalTagConflict
from ..core.jobslot import JOB_SLOT
from ..core.online import bandcamp
from ..core.preview_results import Stopped
from ..core.providers import auto_of
from ..core.reviews import Review
from ..core.template import DEFAULT_REPLACEMENTS
from ..core.workspace import WorkspaceManager
from ..db.models import (
    Album,
    AppSetting,
    Changeset,
    EncoderProfile,
    ExportItem,
    ExportProfile,
    ExportRun,
    Provider,
    Track,
    Workspace,
)
from ..i18n import Msg, detail, error_msg, fail, get_lang, validation_msg  # noqa: F401
from ..settings import Settings
from .deps import get_bus, get_manager, get_session, get_settings_dep, require_workspace
from .review_routes import launch

router = APIRouter(prefix="/api")


def exporter_dep(request: Request) -> ExportManager:
    return request.app.state.exporter


def _commit_unique(session: Session, name: str) -> None:
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise fail(409, "export.profile_exists", name=name) from exc


# ------------------------------------------------------------------ encoder profiles


@router.get("/encoder-profiles")
def list_encoder_profiles(session: Session = Depends(get_session)) -> list[dict[str, Any]]:
    return [
        prof.encoder_view(p)
        for p in session.exec(select(EncoderProfile).order_by(col(EncoderProfile.id))).all()
    ]


@router.post("/encoder-profiles", status_code=201)
def create_encoder_profile(
    body: prof.EncoderProfileIn, session: Session = Depends(get_session)
) -> dict[str, Any]:
    p = EncoderProfile(**body.model_dump())
    session.add(p)
    _commit_unique(session, body.name)
    session.refresh(p)
    return prof.encoder_view(p)


@router.put("/encoder-profiles/{profile_id}")
def update_encoder_profile(
    profile_id: int, body: prof.EncoderProfileIn, session: Session = Depends(get_session)
) -> dict[str, Any]:
    p = session.get(EncoderProfile, profile_id)
    if p is None:
        raise fail(404, "encoder.not_found")
    for k, v in body.model_dump().items():
        setattr(p, k, v)
    session.add(p)
    _commit_unique(session, body.name)
    session.refresh(p)
    return prof.encoder_view(p)


@router.post("/encoder-profiles/{profile_id}/duplicate", status_code=201)
def duplicate_encoder_profile(profile_id: int, session: Session = Depends(get_session)) -> dict[str, Any]:
    p = session.get(EncoderProfile, profile_id)
    if p is None:
        raise fail(404, "encoder.not_found")
    names = {x.name for x in session.exec(select(EncoderProfile)).all()}
    name, n = f"{p.name} (copia)", 2
    while name in names:
        name, n = f"{p.name} (copia {n})", n + 1
    data = prof.encoder_view(p)
    data.pop("id")
    data["name"] = name
    q = EncoderProfile(**data)
    session.add(q)
    session.commit()
    session.refresh(q)
    return prof.encoder_view(q)


@router.delete("/encoder-profiles/{profile_id}", status_code=204)
def delete_encoder_profile(profile_id: int, session: Session = Depends(get_session)) -> None:
    p = session.get(EncoderProfile, profile_id)
    if p is None:
        raise fail(404, "encoder.not_found")
    if session.exec(select(func.count()).select_from(EncoderProfile)).one() <= 1:
        raise fail(409, "encoder.last")
    users = [
        ep.name for ep in session.exec(select(ExportProfile)).all()
        if ep.mp3.get("encoder_profile_id") == profile_id
    ]
    if users:
        raise fail(409, "encoder.in_use", names=", ".join(users))
    session.delete(p)
    session.commit()


# ------------------------------------------------------------------ export profiles


def _apply_profile(
    p: ExportProfile, body: prof.ExportProfileIn, session: Session, settings: Settings
) -> None:
    enc_id = body.mp3.encoder_profile_id
    if enc_id is not None:
        encoder = session.get(EncoderProfile, enc_id)
        if encoder is None:
            raise fail(400, "encoder.missing")
        if not body.mp3.supports_artist_mode(encoder.id3_version):
            raise fail(400, "profile.artist_requires_v24")
    guard = dst.Guard(settings)
    cfgs = {
        "flac": body.flac.model_dump(), "mp3": body.mp3.model_dump(), "opus": body.opus.model_dump(),
        "flac_lite": body.flac_lite.model_dump(),
    }
    bases: dict[str, Path] = {}
    for d, cfg in cfgs.items():
        if d in ("opus", "flac_lite") and not cfg["enabled"] and not cfg["base_path"]:
            continue  # off and without a folder (no default exists): nothing to check yet
        base, err = dst.validate_base(settings, guard, cfg["base_path"], d)
        if base is None:
            raise HTTPException(400, detail(err))
        cfg["base_path"] = str(base)
        if cfg["enabled"]:
            bases[d] = base
    nested = dst.nested_problems(bases, {d: prof.dest_label(d) for d in bases})
    if nested:
        raise HTTPException(400, detail(nested[0]))
    p.name = body.name
    p.flac = cfgs["flac"]
    p.mp3 = cfgs["mp3"]
    p.opus = cfgs["opus"]
    p.flac_lite = cfgs["flac_lite"]


@router.get("/export-profiles")
def list_export_profiles(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep)
) -> list[dict[str, Any]]:
    return [
        prof.export_profile_view(p, settings)
        for p in session.exec(select(ExportProfile).order_by(col(ExportProfile.id))).all()
    ]


@router.post("/export-profiles", status_code=201)
def create_export_profile(
    body: prof.ExportProfileIn,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    p = ExportProfile()
    _apply_profile(p, body, session, settings)
    session.add(p)
    _commit_unique(session, body.name)
    session.refresh(p)
    return prof.export_profile_view(p, settings)


@router.put("/export-profiles/{profile_id}")
def update_export_profile(
    profile_id: int,
    body: prof.ExportProfileIn,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    p = session.get(ExportProfile, profile_id)
    if p is None:
        raise fail(404, "export.profile_not_found")
    _apply_profile(p, body, session, settings)
    session.add(p)
    _commit_unique(session, body.name)
    session.refresh(p)
    return prof.export_profile_view(p, settings)


@router.post("/export-profiles/{profile_id}/duplicate", status_code=201)
def duplicate_export_profile(
    profile_id: int,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    p = session.get(ExportProfile, profile_id)
    if p is None:
        raise fail(404, "export.profile_not_found")
    names = {x.name for x in session.exec(select(ExportProfile)).all()}
    name, n = f"{p.name} (copia)", 2
    while name in names:
        name, n = f"{p.name} (copia {n})", n + 1
    q = ExportProfile(name=name, flac=dict(p.flac), mp3=dict(p.mp3), opus=dict(p.opus or {}),
                      flac_lite=dict(p.flac_lite or {}))
    session.add(q)
    session.commit()
    session.refresh(q)
    return prof.export_profile_view(q, settings)


@router.delete("/export-profiles/{profile_id}")
def delete_export_profile(profile_id: int, session: Session = Depends(get_session)) -> dict[str, Any]:
    """Delete a profile. The providers whose automatic mode used it lose the profile and the mode
    is switched off (never a silent fallback to another profile); their names are returned."""
    p = session.get(ExportProfile, profile_id)
    if p is None:
        raise fail(404, "export.profile_not_found")
    if session.exec(select(func.count()).select_from(ExportProfile)).one() <= 1:
        raise fail(409, "export.profile_last")
    disabled: list[str] = []
    for prov in session.exec(select(Provider).order_by(col(Provider.id))).all():
        auto = auto_of(prov)
        if auto["export_profile_id"] == profile_id:
            prov.auto = {**auto, "export_profile_id": None, "enabled": False}
            session.add(prov)
            disabled.append(prov.name)
    session.delete(p)
    session.commit()
    return {"auto_disabled": disabled}


# ------------------------------------------------------------------ settings


class ExportSettingsIn(BaseModel):
    dots_only: str | None = None
    strip_trailing_dots: StrictBool | None = None
    collapse_spaces: StrictBool | None = None
    replacements: dict[str, str] | None = None


def _settings_view(session: Session, settings: Settings) -> dict[str, Any]:
    return {
        **prof.path_options(session),
        "dots_only": prof.dots_only(session),
        "replacements": prof.get_replacements(session),
        "default_replacements": DEFAULT_REPLACEMENTS,
        "source_name": settings.source.name or "source",
        "roots": [r.view() for r in dst.check_roots(settings)],
        "default_bases": {d: str(settings.default_base_opt(d) or "") for d in prof.DESTINATIONS},
        "cover_presets": list(prof.COVER_PRESETS),
        "lame_bitrates": list(prof.LAME_BITRATES),
    }


@router.get("/settings/export")
def get_export_settings(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep)
) -> dict[str, Any]:
    return _settings_view(session, settings)


@router.put("/settings/export")
def put_export_settings(
    body: ExportSettingsIn,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    if body.dots_only is not None:
        try:
            prof.validate_replacements({".": body.dots_only})
        except ValueError as exc:
            raise HTTPException(400, detail(exc)) from exc
        prof.store_setting(session, "dots_only", body.dots_only)
    if body.replacements is not None:
        try:
            table = prof.validate_replacements(body.replacements)
        except ValueError as exc:
            raise HTTPException(400, detail(exc)) from exc
        prof.store_setting(session, prof.SETTING_REPLACEMENTS, table)
    for key in prof.PATH_OPTIONS:
        if (option := getattr(body, key)) is not None:
            prof.store_setting(session, key, option)
    session.commit()
    return _settings_view(session, settings)


# ------------------------------------------------------------------ export folders


@router.get("/export/folders")
def export_folders(
    path: str = Query("", description="absolute container path inside a root; empty = roots"),
    kind: Literal["export", "archive", "reference", "check", "player"] = Query("export"),
    settings: Settings = Depends(get_settings_dep),
    manager: WorkspaceManager = Depends(get_manager),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Subfolders of a root / base path, for the folder picker (never outside the roots)."""
    guard = _guard(settings, session, manager, kind)
    try:
        return dst.list_subfolders(settings, guard, path, kind)
    except FileNotFoundError as exc:
        raise fail(404, "browse.folder_not_found") from exc
    except ValueError as exc:
        raise HTTPException(400, detail(exc)) from exc


class CreateFolder(BaseModel):
    parent: str
    kind: Literal["export", "archive"] = "export"
    name: str = Field(min_length=1, max_length=255)


@router.post("/export/folders", status_code=201)
def create_export_folder(
    body: CreateFolder,
    settings: Settings = Depends(get_settings_dep),
    manager: WorkspaceManager = Depends(get_manager),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Create one folder inside an allowed root (never over the source / config folders)."""
    name = body.name.strip()
    if not name or name in (".", "..") or any(c in name for c in '/\\\x00'):
        raise fail(400, "folder.name_invalid")
    guard = _guard(settings, session, manager, body.kind)
    if body.kind == "archive":
        parent, err = dst.validate_archive_dir(settings, guard, body.parent)
        if parent is None and err is None:
            err = Msg("folder.invalid")
    else:
        parent, err = dst.validate_base(settings, guard, body.parent, "flac")
    if parent is None:
        if err is not None and err["code"] in ("dest.base_not_absolute", "dest.base_dotdot", "dest.base_outside_roots", "dest.base_problem"):
            err = Msg(err["code"].replace("dest.base_", "dest.folder_"), **{k: v for k, v in err["params"].items() if k != "label"})
        raise HTTPException(400, detail(err))
    if not parent.is_dir():
        raise fail(404, "browse.folder_not_found")
    target = parent / name
    if (why := guard.dir_problem(target)) is not None:
        raise HTTPException(400, detail(why))
    try:
        target.mkdir(exist_ok=False)
    except FileExistsError as exc:
        raise fail(409, "folder.exists") from exc
    except OSError as exc:
        raise fail(400, "folder.create_failed", error=exc.strerror or str(exc)) from exc
    return {"path": str(target), "name": name}


def _guard(
    settings: Settings, session: Session, manager: WorkspaceManager, kind: str = "export"
) -> dst.Guard:
    ws = manager.current(session)
    ws_dir = sources.guard_dir(settings, ws)
    if kind == "archive":
        return dst.archive_guard(settings, session, ws_dir)
    if kind in ("reference", "check"):  # read-only pickers: reference roots are not "blocked"
        return dst.Guard(settings, ws_dir, with_reference=False)
    return dst.Guard(settings, ws_dir)


# ------------------------------------------------------------------ plan / runs


class BandcampPage(BaseModel):
    url: str = Field(max_length=500)


@router.post("/albums/{album_id}/liner-notes/bandcamp")
def preview_bandcamp(
    album_id: int, body: BandcampPage, ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> dict[str, str]:
    _album(session, ws, album_id)
    session.rollback()  # No SQLite transaction during the request.
    try:
        return bandcamp.preview(body.url.strip())
    except TimeoutError as exc:
        raise fail(429, "notes.wait") from exc
    except ValueError as exc:
        raise fail(422, "notes.unavailable") from exc


class LinerNotes(BaseModel):
    text: str = Field(max_length=64000, pattern=r"^[^\x00]*$")
    source: str = Field(max_length=500, pattern=r"^[^\x00\r\n]*$")
    revision: str | None = None


def _album(session: Session, ws: Workspace, album_id: int) -> Album:
    album = session.get(Album, album_id)
    if album is None or album.workspace_id != ws.id:
        raise fail(409, "export.plan_changed")
    return album


@router.get("/albums/{album_id}/liner-notes")
def get_liner_notes(
    album_id: int, ws: Workspace = Depends(require_workspace), session: Session = Depends(get_session),
) -> dict[str, str | None]:
    return _album(session, ws, album_id).liner_notes or {"text": "", "source": "", "revision": None}


@router.put("/albums/{album_id}/liner-notes")
def save_liner_notes(
    request: Request, album_id: int, body: LinerNotes, session: Session = Depends(get_session),
    manager: WorkspaceManager = Depends(get_manager), exporter: ExportManager = Depends(exporter_dep),
) -> dict[str, bool]:
    with JOB_SLOT, overlay.mutation(session):
        _check_export_slot(request, exporter)
        album = _album(session, require_workspace(session, manager), album_id)
        if (album.liner_notes or {}).get("revision") != body.revision:
            raise fail(409, "export.plan_changed")
        text = body.text.replace("\r\n", "\n").replace("\r", "\n")
        album.liner_notes = {
            "text": text.rstrip("\n") + "\n", "source": body.source.strip(),
            "revision": datetime.now(UTC).isoformat(),
        } if text.strip() else None
        session.commit()
        return {"saved": bool(text.strip())}


class PlanRequest(BaseModel):
    workspace_id: int | None = None  # album IDs can be reused after a workspace is closed
    profile_id: int
    destinations: list[Literal["flac", "mp3", "opus", "flac_lite"]] = Field(min_length=1)
    album_ids: list[int] | None = None
    # tracks whose failed integrity check is accepted (their export is "forced")
    force_tracks: list[int] = Field(default_factory=list)
    album_folder_suffixes: dict[int, Annotated[str, Field(max_length=500)]] = Field(default_factory=dict)


class RunRequest(PlanRequest):
    recovery_run_id: int | None = None
    token: str
    conflict: Literal["skip", "overwrite"] | None = None


def _plan(
    session: Session, ws: Workspace, settings: Settings, body: PlanRequest, *,
    include_space: bool = False, recovering: bool = False,
) -> tuple[planner.ExportPlan, ExportProfile]:
    if body.workspace_id is not None and body.workspace_id != ws.id:
        raise fail(409, "export.plan_changed")
    profile = session.get(ExportProfile, body.profile_id)
    if profile is None:
        raise fail(404, "export.profile_not_found")
    review = versions.review(session, ws)
    album_ids = body.album_ids
    if album_ids is None and review.excluded:
        album_ids = sorted(review.members.keys() - review.excluded)
    try:
        review.require_ready(set(review.members) if album_ids is None else set(album_ids))
        plan = planner.make_plan(
            session, ws, settings, profile, list(body.destinations), album_ids,
            body.force_tracks, album_folder_suffixes=body.album_folder_suffixes, include_space=include_space,
            recovering=recovering,
        )
        return plan, profile
    except versions.VersionError as exc:
        raise HTTPException(409, detail(exc)) from exc
    except planner.PlanError as exc:
        raise HTTPException(400, detail(exc)) from exc
    except ValidationError as exc:
        raise fail(400, "export.profile_invalid", error=validation_msg(exc)) from exc


def _preview(
    request: Request, response: Response, ws: Workspace, session: Session,
    inputs: object, compute: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    key = request.headers.get("X-Preview-Id")
    if not key or len(key) > 128:
        return compute()
    latest = session.exec(select(Changeset.created_at).where(
        Changeset.workspace_id == ws.id, Changeset.seq == ws.undo_cursor,
    )).first()
    # Do not keep ORM objects or settings (which may contain secrets) in the registry.
    config = hashlib.sha256()
    for model in (AppSetting, ExportProfile, EncoderProfile):
        for row in session.exec(select(model)):
            if isinstance(row, AppSetting) and row.key == general.SETTING_REVIEW_MINUTES:
                continue
            config.update(row.model_dump_json().encode())
    integrity = session.exec(select(func.max(Track.integrity_checked_at)).where(
        Track.workspace_id == ws.id,
    )).one()
    last_run = session.exec(select(ExportRun).where(
        ExportRun.workspace_id == ws.id,
    ).order_by(col(ExportRun.id).desc()).limit(1)).first()
    if last_run:
        config.update(last_run.model_dump_json().encode())
    settings = request.app.state.settings
    identity = (
        settings.version, settings.source, settings.export_flac, settings.export_mp3, tuple(settings.allowed_roots),
        ws.id, ws.loaded_at, ws.track_count, ws.undo_cursor, latest, repr(ws.version_review),
        integrity, get_lang(),
        request.url.path, key, inputs, config.digest(),
    )
    info = {"workspace": ws.id, "key": key}
    if isinstance(inputs, str):
        info.update(kind="export", inputs=json.loads(inputs))
    elif len(inputs) == 2:
        info.update(kind="cleanup", run=inputs[0], include_unverified=inputs[1])
    else:
        info.update(kind="archive")
    try:
        view, reused = request.app.state.preview_results.get(identity, compute, info)
    except Stopped as exc:
        raise fail(409, "reviews.stopped") from exc
    response.headers["X-Preview-Reused"] = "1" if reused else "0"
    response.headers["Cache-Control"] = "no-store"
    return view


@router.post("/export/plan")
def export_plan(
    response: Response,
    request: Request,
    body: PlanRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    def compute() -> dict[str, Any]:
        plan, _ = _plan(session, ws, settings, body, include_space=True)
        view = plan.view()
        from ..core import activity

        view["recovery_days"] = activity.retention(session)
        view["recovery_bytes"] = plan.recovery_bytes
        # DESIGN 14.3: what the destination check found, shown again in the preview (never blocking)
        profile = session.get(ExportProfile, body.profile_id)
        check = request.app.state.dest_check.for_plan(
            dest_check.signature_for(session, profile, plan.destinations, ws.id),  # type: ignore[arg-type]
            plan.album_ids,
            renamed_albums=plan.album_folder_suffixes.keys(),
        )
        view["destination_check"] = check
        view["warnings"] = [*view["warnings"], *check["warnings"]]
        view["warning_tiers"] = [tiers.plan_tier(w) for w in view["warnings"]]
        view["tiers"] = tiers.plan_tiers(
            error_count=view["error_count"],
            split_albums=len({s["album_id"] for s in view["splits"]}),
            existing=view["existing_count"] > 0,
            warnings=view["warnings"],
        )
        view["notes"] = [*view["notes"], *check.get("notes", [])]
        return view

    return _preview(request, response, ws, session, body.model_dump_json(), compute)


class ConflictRequest(PlanRequest):
    token: str


class PlanTrackRequest(ConflictRequest):
    track_id: int
    destination: Literal["flac", "mp3", "opus", "flac_lite"]


class AuditionWindow(BaseModel):
    start: float = Field(ge=0, le=172800)
    length: float = Field(ge=0.1, le=WINDOW_SECONDS)
    rate: int = Field(ge=8000, le=192000)


class AuditionRequest(PlanTrackRequest):
    window: AuditionWindow | None = None


def _plan_track(
    session: Session, ws: Workspace, settings: Settings, body: PlanTrackRequest,
) -> tuple[Track, ExportProfile, planner.PlanItem]:
    plan, profile = _plan(session, ws, settings, body)
    if plan.token != body.token:
        raise fail(409, "export.plan_changed")
    row = next((r for r in plan.items if r.track_id == body.track_id and r.destination == body.destination), None)
    track = session.get(Track, body.track_id)
    if not row or not track or track.workspace_id != ws.id:
        raise fail(409, "export.plan_changed")
    return track, profile, row


@router.post("/export/plan/tags")
def preview_tags(
    body: PlanTrackRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    track, profile, item = _plan_track(session, ws, settings, body)
    cfg = prof.load_configs(profile)[body.destination]
    enc_id = profile.mp3.get("encoder_profile_id")
    enc = session.get(EncoderProfile, enc_id) if enc_id and body.destination == "mp3" else None
    id3_version = enc.id3_version if enc else "2.4"
    try:
        values, pending, scrobble = tag_preview.planned_tags(
            track, body.destination, cfg, prof.get_intl_format(session), id3_version,
        )
    except OriginalTagConflict as exc:
        raise fail(409, error_msg(exc)) from exc
    return {
        "tags": values, "gain_pending": pending, "scrobble": scrobble,
        **({"usb": item.usb} if item.usb is not None else {}),
        "artist_mode": cfg.artist_mode, "artist_separator": cfg.artist_separator,
        "id3_version": id3_version if body.destination == "mp3" else None,
    }


@router.post("/export/plan/audio")
async def audition_track(
    body: AuditionRequest,
    request: Request,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> Response:
    cancel = threading.Event()

    def prepare() -> Response:
        track, profile, row = _plan_track(session, ws, settings, body)
        if row.errors:
            raise fail(409, "audition.unavailable")
        try:
            src = sources.resolve_source(settings, track.rel_path)
            st = src.stat()
        except (OSError, ValueError) as exc:
            raise fail(404, "track.source_unavailable") from exc
        if st.st_size != track.size or st.st_mtime_ns != track.mtime_ns:
            raise fail(409, "export.plan_changed")
        cfgs = prof.load_configs(profile)
        enc_id = profile.mp3.get("encoder_profile_id")
        enc = session.get(EncoderProfile, enc_id) if enc_id and body.destination == "mp3" else None
        channels = track.channels
        if not track.lossy and (body.destination == "mp3" or
                                (body.destination == "opus" and cfgs["opus"].codec != "alac")):
            channels = min(channels, 2)
        headers = {"Cache-Control": "no-store", "X-Audio-Duration": str(track.duration),
                   "X-Audio-Channels": str(channels), "X-Audio-Source-Codec": audition.source_codec(track),
                   "X-Audio-Source-Rate": str(track.sample_rate),
                   "X-Audio-Source-Depth": str(track.bit_depth if not track.lossy else 0)}
        with request.app.state.gate.slot(cancel, timeout=1) as available:
            if not available:
                raise fail(503, "audition.busy")
            preview = audition.pipeline(src, track, body.destination, cfgs, enc)
            headers["X-Audio-Transport"] = preview.transport
            if not preview.commands:
                # The audio is unchanged. Let the browser use the existing range endpoint.
                return Response(status_code=204, headers=headers)
            headers["X-Audio-Codec"] = preview.codec
            if window := body.window:
                if window.start >= track.duration:
                    raise fail(422, "audition.window_range")
                channels = max(1, min(8, channels or 2))
                data = audition.render_window(preview, window.start, window.length, window.rate, channels, cancel)
                response = pcm_window(data, window.start, window.rate, channels)
                response.headers["X-Audio-Codec"] = preview.codec
                return response
            data = audition.render(preview.playback_commands, cancel)
            if rate := preview.sample_rate(data):
                headers["X-Audio-Sample-Rate"] = str(rate)
            return Response(data, media_type=preview.mime, headers=headers)

    future = asyncio.create_task(run_in_threadpool(prepare))
    try:
        while not future.done():
            await asyncio.wait([future], timeout=0.25)
            if not future.done() and await request.is_disconnected():
                cancel.set()
        return future.result()
    finally:
        cancel.set()


def _inspection_response(request: Request, job: Review, rows, background: bool) -> Response:
    if background:
        active = launch(request.app.state.reviews, job, lambda: asyncio.run(job.consume(rows)))
        return JSONResponse(active.summary(), status_code=202)

    async def stream():
        async for row in rows:
            yield json.dumps(row) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson",
                             headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"})


@router.post("/export/plan/conflicts")
def analyze_conflicts(
    request: Request,
    body: ConflictRequest,
    background: bool = False,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> Response:
    plan, profile = _plan(session, ws, settings, body)
    if not plan.matches_inspection(body.token):
        raise fail(409, "export.plan_changed")
    job = Review("conflicts", ws.id, {"token": body.token}, sum(i.exists for i in plan.items))
    rows = conflicts.results(session.get_bind(), settings, plan, prof.load_configs(profile),
                             prof.get_intl_format(session), profile.mp3.get("encoder_profile_id"), request.app.state.gate, job)
    return _inspection_response(request, job, rows, background)


@router.post("/export/plan/audit")
def audit_export_plan(
    body: ConflictRequest,
    request: Request,
    background: bool = False,
    manager: WorkspaceManager = Depends(get_manager),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> Response:
    with overlay.mutation(session):
        ws = require_workspace(session, manager)
        plan, profile = _plan(session, ws, settings, body)
        if not plan.matches_inspection(body.token):
            raise fail(409, "export.plan_changed")
        tracks = session.exec(select(Track).where(Track.workspace_id == ws.id))
        included = {item.track_id for item in plan.items if item.destination in audit.DESTINATIONS}
        digests = {track.id: overlay.track_digest(track) for track in tracks if track.id in included}
        matches = audit.known_outputs(session, ws.id, plan)
        enc_id = profile.mp3.get("encoder_profile_id")
        encoder = session.get(EncoderProfile, enc_id) if enc_id else None
        job = Review("audit", ws.id, {"token": body.token, "profile_name": plan.profile_name,
                                       "albums": plan.albums},
                     sum(i.destination in audit.DESTINATIONS for i in plan.items))
        rows = audit.results(session.get_bind(), settings, plan, prof.load_configs(profile),
                             prof.get_intl_format(session), encoder, digests, matches, request.app.state.gate, job)
    return _inspection_response(request, job, rows, background)


def run_view(session: Session, run: ExportRun, exporter: ExportManager, with_errors: bool = True) -> dict[str, Any]:
    active = exporter.active_run_id == run.id
    if active:
        snap = exporter.snapshot()
    else:
        rows = session.exec(
            select(ExportItem.album_id, ExportItem.album_name, ExportItem.destination,
                   ExportItem.kind, ExportItem.status).where(ExportItem.run_id == run.id)
        ).all()
        snap = summarize([tuple(r) for r in rows])  # type: ignore[misc]
        snap["current"] = []
        snap["eta_seconds"] = None
    labels = {d: prof.dest_label(d, None, _sample_path(session, run.id, d)) for d in run.destinations}
    out: dict[str, Any] = {
        "labels": labels,
        "id": run.id,
        "status": run.status,
        "error": run.error,
        "profile_name": run.profile_name,
        "destinations": run.destinations,
        "policy": run.policy,
        "created_at": run.created_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "cleanup": run.cleanup,
        "can_retry_failed": recovery.can_retry(run) and any(snap["totals"][s] for s in recovery.FAILED),
        "replaygain": run.replaygain_report,
        "media_servers": run.media_report,
        "hooks": run.hook_report,
        "md5_filled": run.md5_filled,
        **snap,
    }
    if with_errors:
        errs = session.exec(
            select(ExportItem)
            .where(ExportItem.run_id == run.id, col(ExportItem.status).in_(recovery.FAILED))
            .order_by(col(ExportItem.id))
            .limit(200)
        ).all()
        out["errors"] = [_item_view(i) for i in errs]
        forced = session.exec(
            select(ExportItem)
            .where(ExportItem.run_id == run.id, col(ExportItem.forced).is_(True))
            .order_by(col(ExportItem.id))
            .limit(200)
        ).all()
        out["forced"] = [_item_view(i) for i in forced]
    return out


def _sample_path(session: Session, run_id: int | None, destination: str) -> str | None:
    """A file path of the destination in the run: its extension tells Opus from AAC."""
    if destination != "opus" or run_id is None:
        return None
    row = session.exec(
        select(ExportItem.base_path, ExportItem.path).where(
            ExportItem.run_id == run_id, ExportItem.destination == "opus", ExportItem.kind == "track"
        ).limit(1)
    ).first()
    if row is None:
        return None
    base, path = row
    return str(Path(base) / path) if base else path  # absolute when known: ALAC is told from AAC by its codec


def _item_view(i: ExportItem) -> dict[str, Any]:
    return {
        "id": i.id,
        "album_id": i.album_id,
        "album_name": i.album_name,
        "track_id": i.track_id,
        "kind": i.kind,
        "destination": i.destination,
        "src_rel": i.src_rel,
        "path": i.path,
        "status": i.status,
        "message": i.message,
        "forced": i.forced,
        "verify_enabled": i.verify_enabled,
    }


@router.post("/export/runs", status_code=202)
def start_run(
    request: Request,
    body: RunRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
    exporter: ExportManager = Depends(exporter_dep),
) -> dict[str, Any]:
    with JOB_SLOT, overlay.mutation(session):  # check-and-start is one step (see core/jobslot.py)
        _check_export_slot(request, exporter)
        plan, profile = _plan(session, ws, settings, body, recovering=body.recovery_run_id is not None)
        if plan.token != body.token:
            raise fail(409, "export.plan_changed")
        if plan.error_count:
            raise fail(400, "export.plan_errors", n=plan.error_count)
        if not plan.items:
            raise fail(400, "export.no_audio")
        if plan.existing_count and body.conflict is None:
            raise fail(400, "export.existing_files", n=plan.existing_count)
        review = None
        if body.recovery_run_id is not None:
            previous = _run(session, body.recovery_run_id)
            if previous.workspace_id != ws.id or body.conflict != "skip":
                raise fail(409, "export.recovery_unavailable")
            review = recovery.inspect(session, previous, plan)
            if review.conflicts or not review.missing:
                raise fail(409, "export.recovery_review")
        run = _launch_export(session, exporter, ws, plan, profile, body.conflict or "skip", review)
    return run_view(session, run, exporter)


def _check_export_slot(request: Request, exporter: ExportManager) -> None:
    if request.app.state.player_copy.is_running():
        raise fail(409, "player_copy.busy")
    if exporter.is_running():
        raise fail(409, "export.running")
    check = getattr(request.app.state, "folder_check", None)
    if check is not None and check.is_running():
        raise fail(409, "export.folder_check_running")
    moving = getattr(request.app.state, "restructure", None)
    if moving is not None and moving.is_running():
        raise fail(409, "export.restructure_running")
    if request.app.state.cleanup.is_running():
        raise fail(409, "export.cleanup_running")


def _launch_export(
    session: Session, exporter: ExportManager, ws: Workspace, plan: planner.ExportPlan,
    profile: ExportProfile, policy: str, review: recovery.Recovery | None,
) -> ExportRun:
    encoder = None
    if "mp3" in plan.destinations:
        encoder = session.get(EncoderProfile, profile.mp3.get("encoder_profile_id"))
    try:
        return exporter.start(session, ws, plan, profile, policy, encoder, review)
    except ExportBusy as exc:
        raise HTTPException(409, detail(exc)) from exc


@router.get("/export/runs")
def list_runs(
    session: Session = Depends(get_session), exporter: ExportManager = Depends(exporter_dep)
) -> list[dict[str, Any]]:
    runs = session.exec(select(ExportRun).order_by(col(ExportRun.id).desc()).limit(20)).all()
    return [run_view(session, r, exporter, with_errors=False) for r in runs]


def _run(session: Session, run_id: int) -> ExportRun:
    run = session.get(ExportRun, run_id)
    if run is None:
        raise fail(404, "export.not_found")
    return run


@router.get("/export/runs/{run_id}")
def get_run(
    run_id: int,
    session: Session = Depends(get_session),
    exporter: ExportManager = Depends(exporter_dep),
) -> dict[str, Any]:
    return run_view(session, _run(session, run_id), exporter)


@router.post("/export/runs/{run_id}/recovery")
def preview_recovery(
    run_id: int,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    run = _run(session, run_id)
    if run.workspace_id != ws.id or not run.recovery_inputs:
        raise fail(409, "export.recovery_unavailable")
    inputs = PlanRequest(**run.recovery_inputs, destinations=run.destinations)
    plan, _ = _plan(session, ws, settings, inputs, recovering=True)
    review = recovery.inspect(session, run, plan)
    return {
        "confirmed": len(review.confirmed), "missing": dict(review.missing),
        "conflicts": review.conflicts,
        "request": {**inputs.model_dump(), "token": plan.token, "conflict": "skip", "recovery_run_id": run_id},
    }


@router.post("/export/runs/{run_id}/retry", status_code=202)
def retry_failed(
    request: Request,
    run_id: int,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
    exporter: ExportManager = Depends(exporter_dep),
) -> dict[str, Any]:
    with JOB_SLOT, overlay.mutation(session):
        _check_export_slot(request, exporter)
        previous = _run(session, run_id)
        if previous.workspace_id != ws.id or not recovery.can_retry(previous):
            raise fail(409, "export.recovery_unavailable")
        inputs = PlanRequest(**previous.recovery_inputs, destinations=previous.destinations)
        plan, profile = _plan(session, ws, settings, inputs, recovering=True)
        review = recovery.inspect(session, previous, plan, failed_only=True)
        run = _launch_export(session, exporter, ws, plan, profile, "skip", review)
    return run_view(session, run, exporter)


@router.get("/export/runs/{run_id}/items")
def run_items(
    run_id: int,
    status: str | None = None,
    forced: bool | None = None,
    destination: str | None = None,
    limit: int = Query(200, ge=1, le=2000),
    offset: int = Query(0, ge=0),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _run(session, run_id)
    q = select(ExportItem).where(ExportItem.run_id == run_id)
    if status:
        q = q.where(ExportItem.status == status)
    if destination:
        q = q.where(ExportItem.destination == destination)
    if forced is not None:
        q = q.where(ExportItem.forced == forced)
    total = session.exec(select(func.count()).select_from(q.subquery())).one()
    rows = session.exec(q.order_by(col(ExportItem.id)).offset(offset).limit(limit)).all()
    return {"total": total, "items": [_item_view(i) for i in rows]}


@router.post("/export/runs/{run_id}/cancel")
def cancel_run(
    run_id: int,
    session: Session = Depends(get_session),
    exporter: ExportManager = Depends(exporter_dep),
) -> dict[str, Any]:
    _run(session, run_id)
    if exporter.active_run_id == run_id:
        exporter.cancel()
    return {"cancelling": exporter.active_run_id == run_id}


# ------------------------------------------------------------------ cleanup


class ArchiveGroupIn(BaseModel):
    """One group of the archive preview as the user left it for this run."""

    id: str
    destination: str | None = None  # None = the rule's (or the default) destination
    keep_from: str | None = None
    do_not_move: bool = False


class ArchiveChoiceIn(BaseModel):
    groups: list[ArchiveGroupIn] = []
    policy: str = "keep_both"
    confirm_overwrite: bool = False
    token: str  # of the preview the choices were made on: a run on changed files is refused
    archive_only_album_ids: list[int] = []
    copy_only: bool = False


class ArchivePreviewIn(BaseModel):
    include_unverified: bool = False
    groups: list[ArchiveGroupIn] = []
    archive_only_album_ids: list[int] = []
    copy_only: bool = False


def _overrides(groups: list[ArchiveGroupIn]) -> dict[str, dict[str, Any]]:
    return {
        g.id: {"destination": g.destination, "keep_from": g.keep_from, "do_not_move": g.do_not_move}
        for g in groups
    }


class CleanupRequest(BaseModel):
    mode: Literal["keep", "archive", "delete"]
    discard_album_ids: list[int] = []  # unexported edits explicitly acknowledged for keep
    confirm_count: int | None = None
    delete_token: str | None = None
    # albums with "skipped" (already present, unverifiable) files take part in delete
    include_unverified: bool = False
    # Accepted for old clients only. Cannot bypass per-source quality checks.
    allow_delete_without_flac: bool = False
    # archive mode: the choices made in the preview; without them the rules' defaults apply and a name
    # that exists is kept as "(2)" (what the automatic mode does)
    archive: ArchiveChoiceIn | None = None


@router.get("/export/runs/{run_id}/cleanup/preview/{key}")
async def preview_status(run_id: int, key: str, request: Request) -> dict[str, int | str] | None:
    manager: PreviewManager = request.app.state.cleanup_previews
    return manager.status(run_id, key)


@router.post("/export/runs/{run_id}/cleanup/preview/{key}/stop")
async def stop_preview(run_id: int, key: str, request: Request) -> dict[str, bool]:
    manager: PreviewManager = request.app.state.cleanup_previews
    return {"cancelled": manager.cancel(run_id, key)}


@router.get("/export/runs/{run_id}/cleanup")
def cleanup_preview(
    run_id: int,
    response: Response,
    request: Request,
    include_unverified: bool = False,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    def compute() -> dict[str, Any]:
        manager: PreviewManager = request.app.state.cleanup_previews
        key = request.headers.get("X-Preview-Id", "")
        try:
            with manager.track(run_id, key):
                run = _run(session, run_id)
                plan = cleanup_mod.plan_cleanup(session, settings, ws, run, include_unverified)
                return {
                    **plan.view(),
                    "delete_token": plan.source_token(settings, run),
                    "albums": cleanup_mod.album_rows(session, ws, run, plan),
                    "cue": ws.source_kind == "cue",
                    "mixed": bool(ws.mounts),
                    "archive": cleanup_mod.archive_preview(session, settings, ws, run, include_unverified),
                }
        except PreviewStopped as exc:
            raise fail(409, "cleanup.stopped") from exc
        except cleanup_mod.CleanupError as exc:
            raise HTTPException(400, detail(exc)) from exc

    return _preview(request, response, ws, session, (run_id, include_unverified), compute)


@router.post("/export/runs/{run_id}/cleanup/archive-preview")
def archive_preview(
    run_id: int,
    response: Response,
    request: Request,
    body: ArchivePreviewIn,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    """The archive preview with the destinations / anchors the user changed for this run."""
    def compute() -> dict[str, Any]:
        manager: PreviewManager = request.app.state.cleanup_previews
        key = request.headers.get("X-Preview-Id", "")
        try:
            with manager.track(run_id, key, request.headers.get("X-Preview-Base", "")):
                run = _run(session, run_id)
                return cleanup_mod.archive_preview(
                    session, settings, ws, run, body.include_unverified, _overrides(body.groups),
                    body.archive_only_album_ids, copy_only=body.copy_only,
                )
        except PreviewStopped as exc:
            raise fail(409, "cleanup.stopped") from exc
        except cleanup_mod.CleanupError as exc:
            raise HTTPException(400, detail(exc)) from exc

    return _preview(request, response, ws, session, (run_id, body.model_dump_json(), request.headers.get("X-Preview-Base")), compute)


@router.post("/export/runs/{run_id}/cleanup", status_code=202)
def cleanup_run(
    run_id: int,
    request: Request,
    body: CleanupRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
    exporter: ExportManager = Depends(exporter_dep),
    manager: WorkspaceManager = Depends(get_manager),
    bus: EventBus = Depends(get_bus),
) -> dict[str, Any]:
    """Start the cleanup as a background job (DESIGN 18.7). Everything that can refuse it (mode, eligibility,
    confirmations, the archive plan's token) is checked here, before the job starts; progress comes through the
    ``cleanup.progress`` events and ``GET .../cleanup/status``, which also holds the final report."""
    app = request.app
    job: CleanupManager = app.state.cleanup
    with JOB_SLOT:  # check-and-start is one step (see core/jobslot.py)
        if request.app.state.player_copy.is_running():
            raise fail(409, "player_copy.busy")
        if job.is_running():
            raise fail(409, "cleanup.job_running")
        if exporter.is_running():
            raise fail(409, "export.running_short")
        run = _run(session, run_id)
        if run.status == "running":
            raise fail(409, "export.running_short")
        choice = None
        if body.archive is not None:
            choice = cleanup_mod.ArchiveChoice(
                groups=_overrides(body.archive.groups), policy=body.archive.policy,
                confirm_overwrite=body.archive.confirm_overwrite, token=body.archive.token,
                archive_only_album_ids=body.archive.archive_only_album_ids, copy_only=body.archive.copy_only,
            )
        try:
            cleanup_mod.execute_cleanup(
                session, settings, ws, run, body.mode, body.confirm_count, body.include_unverified,
                body.allow_delete_without_flac, choice, check_only=True, discard_album_ids=body.discard_album_ids,
                delete_token=body.delete_token,
            )
        except cleanup_mod.CleanupError as exc:  # (ConfirmationError is one)
            raise HTTPException(400, detail(exc)) from exc

        def finish(s: Session, ws_: Workspace, report: dict[str, Any]) -> None:
            notifier = getattr(app.state, "notifier", None)
            if notifier is not None:
                notifier.notify("cleanup_done", {
                    "mode": body.mode, "albums": report.get("albums", 0), "tracks": report.get("tracks", 0),
                    "copy_only": report.get("copy_only", False),
                    "errors": len(report.get("errors") or []),
                })
            remaining = ws_.track_count
            if remaining == 0:
                manager.close()
                report["workspace_closed"] = True
            else:
                report["workspace_closed"] = False
                # DESIGN 14.1: after the cleanup the session's comparisons and checks are discarded
                app.state.compare.discard()
                app.state.dest_check.reset()
                app.state.dest_check.start_default()  # for the albums that are left
                bus.publish("workspace.changed", {"status": "loaded"})

        job.start(ws.id, run.id, body.mode, body.confirm_count, body.include_unverified,  # type: ignore[arg-type]
                  body.allow_delete_without_flac, choice, finish, body.discard_album_ids, body.delete_token)
    return job.state()


@router.post("/export/runs/{run_id}/cleanup/cancel")
def cancel_cleanup_verification(run_id: int, request: Request) -> dict[str, bool]:
    return {"cancelled": request.app.state.cleanup.cancel_verification(run_id)}


@router.get("/export/cleanup-job")
def cleanup_job_state(request: Request) -> dict[str, Any]:
    """The state of the (last) cleanup job whatever its run: what the jobs bar and a reloaded page read."""
    return request.app.state.cleanup.state()  # type: ignore[no-any-return]


@router.get("/export/runs/{run_id}/cleanup/status")
def cleanup_status(run_id: int, request: Request) -> dict[str, Any]:
    """The cleanup job of this run: progress while it runs, the report (or the error) after it. Idle shape when
    no cleanup ran for this run since the server started."""
    st = request.app.state.cleanup.state()
    if st["run_id"] != run_id:
        return {
            **st, "running": False, "run_id": None, "copy_only": False,
            "phase": "idle", "report": None, "error": None, "album_status": {},
        }
    return st


# ------------------------------------------------------------------ plan fixes


class FixAlbumArtist(BaseModel):
    album_id: int


@router.post("/export/fix-albumartist")
def fix_albumartist(
    body: FixAlbumArtist,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    """One-click fix for an album split across folders: set ALBUMARTIST on every track of the
    album to the most common ``ALBUMARTIST or ARTIST`` value (one undoable changeset)."""
    from ..core import overlay
    from .routes import _get_album, _history_result

    with overlay.mutation(session):
        album = _get_album(session, ws, body.album_id)
        tracks = list(session.exec(select(Track).where(Track.album_id == album.id)).all())
        values = planner.majority_albumartist(tracks)
        if not tracks or not values:
            raise fail(400, "export.no_artist")
        cs = overlay.edit_tags(
            session, ws, [t.id for t in tracks if t.id is not None],
            [overlay.TagOp("set", "ALBUMARTIST", values)], Msg("label.set_albumartist"),
        )
    return _history_result(cs, session, ws, bus, manager)
