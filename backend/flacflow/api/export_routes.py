"""Phase 4 routes: encoder/export profiles, export settings, plan, runs, cleanup."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, func, select

from ..core import cleanup as cleanup_mod
from ..core.events import EventBus
from ..core.export import planner
from ..core.export import profiles as prof
from ..core.export.runner import ExportBusy, ExportManager, summarize
from ..core.template import DEFAULT_REPLACEMENTS
from ..core.workspace import WorkspaceManager
from ..db.models import EncoderProfile, ExportItem, ExportProfile, ExportRun, Track, Workspace
from ..settings import Settings
from .deps import get_bus, get_manager, get_session, get_settings_dep, require_workspace

router = APIRouter(prefix="/api")


def exporter_dep(request: Request) -> ExportManager:
    return request.app.state.exporter


def _commit_unique(session: Session, name: str) -> None:
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(409, f"Esiste già un profilo chiamato «{name}»") from exc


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
        raise HTTPException(404, "Profilo encoder non trovato")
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
        raise HTTPException(404, "Profilo encoder non trovato")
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
        raise HTTPException(404, "Profilo encoder non trovato")
    if session.exec(select(func.count()).select_from(EncoderProfile)).one() <= 1:
        raise HTTPException(409, "Deve esistere almeno un profilo encoder")
    users = [
        ep.name for ep in session.exec(select(ExportProfile)).all()
        if ep.mp3.get("encoder_profile_id") == profile_id
    ]
    if users:
        raise HTTPException(409, "Profilo usato da: " + ", ".join(users))
    session.delete(p)
    session.commit()


# ------------------------------------------------------------------ export profiles


def _apply_profile(p: ExportProfile, body: prof.ExportProfileIn, session: Session) -> None:
    enc_id = body.mp3.encoder_profile_id
    if enc_id is not None and session.get(EncoderProfile, enc_id) is None:
        raise HTTPException(400, "Profilo encoder inesistente")
    p.name = body.name
    p.flac = body.flac.model_dump()
    p.mp3 = body.mp3.model_dump()


@router.get("/export-profiles")
def list_export_profiles(session: Session = Depends(get_session)) -> list[dict[str, Any]]:
    return [
        prof.export_profile_view(p)
        for p in session.exec(select(ExportProfile).order_by(col(ExportProfile.id))).all()
    ]


@router.post("/export-profiles", status_code=201)
def create_export_profile(
    body: prof.ExportProfileIn, session: Session = Depends(get_session)
) -> dict[str, Any]:
    p = ExportProfile()
    _apply_profile(p, body, session)
    session.add(p)
    _commit_unique(session, body.name)
    session.refresh(p)
    return prof.export_profile_view(p)


@router.put("/export-profiles/{profile_id}")
def update_export_profile(
    profile_id: int, body: prof.ExportProfileIn, session: Session = Depends(get_session)
) -> dict[str, Any]:
    p = session.get(ExportProfile, profile_id)
    if p is None:
        raise HTTPException(404, "Profilo di export non trovato")
    _apply_profile(p, body, session)
    session.add(p)
    _commit_unique(session, body.name)
    session.refresh(p)
    return prof.export_profile_view(p)


@router.post("/export-profiles/{profile_id}/duplicate", status_code=201)
def duplicate_export_profile(profile_id: int, session: Session = Depends(get_session)) -> dict[str, Any]:
    p = session.get(ExportProfile, profile_id)
    if p is None:
        raise HTTPException(404, "Profilo di export non trovato")
    names = {x.name for x in session.exec(select(ExportProfile)).all()}
    name, n = f"{p.name} (copia)", 2
    while name in names:
        name, n = f"{p.name} (copia {n})", n + 1
    q = ExportProfile(name=name, flac=dict(p.flac), mp3=dict(p.mp3))
    session.add(q)
    session.commit()
    session.refresh(q)
    return prof.export_profile_view(q)


@router.delete("/export-profiles/{profile_id}", status_code=204)
def delete_export_profile(profile_id: int, session: Session = Depends(get_session)) -> None:
    p = session.get(ExportProfile, profile_id)
    if p is None:
        raise HTTPException(404, "Profilo di export non trovato")
    if session.exec(select(func.count()).select_from(ExportProfile)).one() <= 1:
        raise HTTPException(409, "Deve esistere almeno un profilo di export")
    session.delete(p)
    session.commit()


# ------------------------------------------------------------------ settings


class ExportSettingsIn(BaseModel):
    replacements: dict[str, str] | None = None
    processed_dir: str | None = None


def _settings_view(session: Session, settings: Settings) -> dict[str, Any]:
    return {
        "replacements": prof.get_replacements(session),
        "default_replacements": DEFAULT_REPLACEMENTS,
        "processed_dir": prof.get_processed_dir(session),
        "source_name": settings.source.name or "source",
        "roots": {"flac": str(settings.export_flac), "mp3": str(settings.export_mp3)},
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
    if body.replacements is not None:
        try:
            table = prof.validate_replacements(body.replacements)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        prof.set_setting(session, prof.SETTING_REPLACEMENTS, table)
    if body.processed_dir is not None:
        rel = body.processed_dir.strip().strip("/")
        if not rel:
            raise HTTPException(400, "Cartella Processati vuota")
        try:
            from ..core.paths import resolve_inside

            resolve_inside(settings.source, rel)
        except ValueError as exc:
            raise HTTPException(400, f"Cartella Processati non valida: {exc}") from exc
        prof.set_setting(session, prof.SETTING_PROCESSED, rel)
    return _settings_view(session, settings)


# ------------------------------------------------------------------ plan / runs


class PlanRequest(BaseModel):
    profile_id: int
    destinations: list[Literal["flac", "mp3"]] = Field(min_length=1)
    album_ids: list[int] | None = None
    # tracks whose failed integrity check is accepted (their export is "forced")
    force_tracks: list[int] = Field(default_factory=list)


class RunRequest(PlanRequest):
    token: str
    conflict: Literal["skip", "overwrite"] | None = None


def _plan(
    session: Session, ws: Workspace, settings: Settings, body: PlanRequest
) -> tuple[planner.ExportPlan, ExportProfile]:
    profile = session.get(ExportProfile, body.profile_id)
    if profile is None:
        raise HTTPException(404, "Profilo di export non trovato")
    try:
        plan = planner.make_plan(
            session, ws, settings, profile, list(body.destinations), body.album_ids,
            body.force_tracks,
        )
        return plan, profile
    except planner.PlanError as exc:
        raise HTTPException(400, str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(400, f"Profilo non valido: {exc.errors()[0]['msg']}") from exc


@router.post("/export/plan")
def export_plan(
    body: PlanRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    plan, _ = _plan(session, ws, settings, body)
    return plan.view()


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
    out: dict[str, Any] = {
        "id": run.id,
        "status": run.status,
        "error": run.error,
        "profile_name": run.profile_name,
        "destinations": run.destinations,
        "policy": run.policy,
        "created_at": run.created_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "cleanup": run.cleanup,
        **snap,
    }
    if with_errors:
        errs = session.exec(
            select(ExportItem)
            .where(ExportItem.run_id == run.id, col(ExportItem.status).in_(("error", "verify_failed")))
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
    body: RunRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
    exporter: ExportManager = Depends(exporter_dep),
) -> dict[str, Any]:
    if exporter.is_running():
        raise HTTPException(409, "Un export è già in corso")
    plan, profile = _plan(session, ws, settings, body)
    if plan.token != body.token:
        raise HTTPException(409, "Lo stato è cambiato dopo l'anteprima: rigenera l'anteprima.")
    if plan.error_count:
        raise HTTPException(400, f"Il piano ha {plan.error_count} errori bloccanti")
    if plan.existing_count and body.conflict is None:
        raise HTTPException(
            400, f"{plan.existing_count} file esistono già a destinazione: scegli salta o sovrascrivi"
        )
    enc = None
    if "mp3" in plan.destinations:
        enc = session.get(EncoderProfile, profile.mp3.get("encoder_profile_id"))
    try:
        run = exporter.start(session, ws, plan, profile, body.conflict or "skip", enc)
    except ExportBusy as exc:
        raise HTTPException(409, str(exc)) from exc
    return run_view(session, run, exporter)


@router.get("/export/runs")
def list_runs(
    session: Session = Depends(get_session), exporter: ExportManager = Depends(exporter_dep)
) -> list[dict[str, Any]]:
    runs = session.exec(select(ExportRun).order_by(col(ExportRun.id).desc()).limit(20)).all()
    return [run_view(session, r, exporter, with_errors=False) for r in runs]


def _run(session: Session, run_id: int) -> ExportRun:
    run = session.get(ExportRun, run_id)
    if run is None:
        raise HTTPException(404, "Export non trovato")
    return run


@router.get("/export/runs/{run_id}")
def get_run(
    run_id: int,
    session: Session = Depends(get_session),
    exporter: ExportManager = Depends(exporter_dep),
) -> dict[str, Any]:
    return run_view(session, _run(session, run_id), exporter)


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


class CleanupRequest(BaseModel):
    mode: Literal["keep", "move", "delete"]
    confirm_count: int | None = None
    # albums with "skipped" (already present, unverifiable) files take part in move/delete
    include_unverified: bool = False
    # delete although the run wrote no FLAC destination (the FLAC sources would be the only copy)
    allow_delete_without_flac: bool = False


@router.get("/export/runs/{run_id}/cleanup")
def cleanup_preview(
    run_id: int,
    include_unverified: bool = False,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    run = _run(session, run_id)
    return cleanup_mod.plan_cleanup(
        session, settings, ws, run, prof.get_processed_dir(session), include_unverified
    ).view()


@router.post("/export/runs/{run_id}/cleanup")
def cleanup_run(
    run_id: int,
    body: CleanupRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
    exporter: ExportManager = Depends(exporter_dep),
    manager: WorkspaceManager = Depends(get_manager),
    bus: EventBus = Depends(get_bus),
) -> dict[str, Any]:
    if exporter.is_running():
        raise HTTPException(409, "Export in corso")
    run = _run(session, run_id)
    if run.status == "running":
        raise HTTPException(409, "Export in corso")
    try:
        report = cleanup_mod.execute_cleanup(
            session, settings, ws, run, body.mode, prof.get_processed_dir(session),
            body.confirm_count, body.include_unverified, body.allow_delete_without_flac,
        )
    except cleanup_mod.ConfirmationError as exc:
        raise HTTPException(400, str(exc)) from exc
    except cleanup_mod.CleanupError as exc:
        raise HTTPException(400, str(exc)) from exc
    remaining = ws.track_count
    if remaining == 0:
        manager.close()
        report["workspace_closed"] = True
    else:
        report["workspace_closed"] = False
        bus.publish("workspace.changed", {"status": "loaded"})
    return report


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
            raise HTTPException(400, "Nessun valore ARTIST/ALBUMARTIST da cui partire")
        cs = overlay.edit_tags(
            session, ws, [t.id for t in tracks if t.id is not None],
            [overlay.TagOp("set", "ALBUMARTIST", values)], "Imposta ALBUMARTIST sull'album",
        )
    return _history_result(cs, session, ws, bus, manager)
