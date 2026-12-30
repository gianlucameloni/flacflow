"""REST + SSE routes (all under /api)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
from collections.abc import Sequence
from datetime import UTC
from pathlib import Path
from typing import Any, Literal

from alembic.runtime.migration import MigrationContext
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel
from sqlmodel import Session, col, func, select

from ..core import (
    cleanup,
    convert,
    cueimport,
    general,
    intl_import,
    overlay,
    processed,
    purchase_compare,
    source_catalog,
    sources,
    suspended,
    version_integration,
    versions,
    zipimport,
)
from ..core import tags as T
from ..core.assisted_workspace import assisted_view
from ..core.events import EventBus
from ..core.export import destinations as dst
from ..core.jobslot import JOB_SLOT
from ..core.paths import UnsafePathError, resolve_inside, to_rel
from ..core.pictures import clamp_size, thumbnail
from ..core.pipeline_service import album_extras
from ..core.rules.pipeline import tag_diff
from ..core.scan import counts_as_source, natural_key, scan_album_dirs
from ..core.summary import album_summary, track_view
from ..core.workspace import WorkspaceBusy, WorkspaceError, WorkspaceManager
from ..db.models import Album, Change, Changeset, Picture, Suspended, Track, Workspace
from ..i18n import Msg, detail, fail, get_lang, label_of, localize  # noqa: F401
from ..settings import LocalSettings, Settings
from .deps import (
    get_bus,
    get_manager,
    get_session,
    get_settings_dep,
    require_workspace,
)
from .schemas import (
    EditTagsRequest,
    IntlImportRequest,
    ManualComparisonRequest,
    OpenWorkspaceRequest,
    RemoveAlbumsRequest,
    RestoreRequest,
    TimelineMoveRequest,
    VersionReviewRequest,
)

router = APIRouter(prefix="/api")


def _safe(root: Path, rel: str) -> Path:
    try:
        return resolve_inside(root, rel)
    except UnsafePathError as exc:
        raise HTTPException(400, detail(exc)) from exc


def _safe_src(settings: Settings, rel: str) -> Path:
    """Real path of a workspace file identity (plain or ``zip!inner``), 400 when unsafe."""
    try:
        return sources.resolve_source(settings, rel)
    except UnsafePathError as exc:
        raise HTTPException(400, detail(exc)) from exc


# ------------------------------------------------------------------ misc


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/version")
def version(
    settings: Settings = Depends(get_settings_dep), session: Session = Depends(get_session)
) -> dict[str, str | None]:
    release = re.fullmatch(r"v?(\d+\.\d+\.\d+)(?:-dev\.\d+\+([a-f0-9]{7,40}))?", settings.version)
    channel = "local"
    if release:
        channel = "edge" if release[2] else "stable"
    return {
        "version": settings.version,
        "channel": channel,
        "base_version": release[1] if release else None,
        "commit": settings.build_commit or (release[2] if release else None),
        "build_date": settings.build_date or None,
        "schema_revision": MigrationContext.configure(session.connection()).get_current_revision(),
    }


@router.get("/config")
def config(settings: Settings = Depends(get_settings_dep)) -> dict[str, Any]:
    return {
        "version": settings.version,
        "source_name": settings.source.name or "source",
        "source_exists": settings.source.is_dir(),
        "source_path": str(settings.source),
        "max_encoders": settings.max_encoders,
        "max_integrity_workers": settings.integrity_workers,
        "disc_regex": settings.disc_regex,
        "export_roots": [r.view() for r in dst.check_roots(settings)],
        "local": isinstance(settings, LocalSettings),
        "archive_roots": [r.view() for r in dst.check_roots(settings, kind="archive")],
        "reference_roots": [r.view() for r in dst.check_roots(settings, kind="reference")],
        # environment-only values, shown read-only in Settings > System > Info (DESIGN 18.14)
        "staging": str(settings.staging_dir),
        "lrclib_url": settings.lrclib_url,
        "allowed_hosts": settings.allowed_host_list,
    }


@router.get("/source/catalog")
def get_source_catalog(
    request: Request,
    refresh: bool = Query(False, description="re-check the source before building the catalog"),
    preview: bool = False,
    incremental: bool = False,
    settings: Settings = Depends(get_settings_dep),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    watcher = request.app.state.purchases
    catalog = request.app.state.source_catalog
    if not refresh:
        return source_catalog.build_catalog(session, settings, watcher, catalog, preview=preview, incremental=incremental)
    with watcher.checking() as task:
        res = watcher.scan(force=True, task=task)
        task.update(phase="catalog", done=0, total=0)
        data = source_catalog.build_catalog(session, settings, watcher, catalog, refresh=True, task=task)
        return {**data, "found": len(res.found)}


@router.get("/source/cover")
def get_source_cover(
    path: str = Query(..., description="cover image path relative to the source root"),
    settings: Settings = Depends(get_settings_dep),
) -> Response:
    try:
        data = source_catalog.cover_thumbnail(settings, path)
    except UnsafePathError as exc:
        raise HTTPException(400, detail(exc)) from exc
    except OSError as exc:
        raise HTTPException(404, detail(Msg("cover.not_image"))) from exc
    return Response(
        content=data,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=300"},
    )


@router.get("/browse")
def browse(
    path: str = Query("", description="folder relative to the source root"),
    settings: Settings = Depends(get_settings_dep),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    root = settings.source
    target = _safe(root, path)
    disc_re = re.compile(general.get_disc_regex(session, settings), re.IGNORECASE)
    if not target.is_dir():
        raise fail(404, "browse.folder_not_found")
    entries = []
    for e in sorted(os.scandir(target), key=lambda e: natural_key(e.name)):
        if e.name.startswith(".") or e.name.startswith("._"):
            continue
        if e.name.lower().endswith(".cue") and e.is_file(follow_symlinks=True):
            sheet = Path(e.path).resolve()
            if sheet.is_relative_to(root.resolve()) and sheet.suffix.lower() == ".cue":
                entries.append({"name": e.name, "path": to_rel(root, sheet), "kind": "cue", "flac_count": 0,
                                "capped": False, "has_subdirs": False})
            continue
        if e.name.lower().endswith(".zip") and e.is_file(follow_symlinks=True):
            z = _browse_zip(e, root, disc_re)
            if z is not None:
                entries.append(z)
            continue
        if not e.is_dir(follow_symlinks=True):
            continue
        p = Path(e.path)
        try:
            p_rel = to_rel(root, p)
        except ValueError:
            continue
        if not p.resolve().is_relative_to(root.resolve()):
            continue  # symlink escaping the source root
        count, capped, _album_dirs = scan_album_dirs(p, disc_re)
        has_sub = any(
            c.is_dir(follow_symlinks=False) and not c.name.startswith(".") for c in os.scandir(p)
        )
        entries.append(
            {
                "name": e.name,
                "path": p_rel,
                "kind": "folder",
                "flac_count": count,
                "capped": capped,
                "has_subdirs": has_sub,
            }
        )
    rel = to_rel(root, target)
    direct = sum(
        1
        for f in os.scandir(target)
        if counts_as_source(str(target), f.name)
    )
    return {
        "path": rel,
        "parent": None if rel == "" else (rel.rsplit("/", 1)[0] if "/" in rel else ""),
        "name": target.name if rel else (root.name or "source"),
        "direct_flac_count": direct,
        "entries": entries,
    }


def _browse_zip(e: os.DirEntry[str], root: Path, disc_re: re.Pattern[str]) -> dict[str, Any] | None:
    """A ZIP in the folder listing: FLAC count and uncompressed size from the central directory
    only (never extracts anything)."""
    p = Path(e.path)
    if not p.resolve().is_relative_to(root.resolve()):
        return None  # symlink escaping the source root
    p_rel = to_rel(root, p)
    entry: dict[str, Any] = {
        "name": e.name, "path": p_rel, "kind": "zip", "flac_count": 0, "capped": False,
        "has_subdirs": False, "size": 0, "error": None,
    }
    try:
        info = zipimport.browse_info(p, disc_re)
    except zipimport.ZipImportError as exc:
        entry["error"] = str(exc)
        return entry
    entry.update(flac_count=info["flac_count"], capped=info["capped"], size=info["size"])
    return entry


# ------------------------------------------------------------------ workspace


def _ws_view(session: Session, ws: Workspace | None, manager: WorkspaceManager) -> dict[str, Any]:
    if ws is None:
        return {"status": "empty"}
    hist = overlay.history(session, ws)
    album_count = len(set(session.exec(select(Track.album_id).where(Track.workspace_id == ws.id)).all()))
    undo_head = next((c for c in hist if c.seq == ws.undo_cursor), None)
    unexported = overlay.unexported_changes(session, ws) if ws.status == "loaded" else {}
    redo_head = next((c for c in hist if c.seq == ws.undo_cursor + 1), None)
    return {
        "status": ws.status,
        "id": ws.id,
        "root_rel": ws.root_rel,
        "source_roots": ws.source_roots,
        "source_kind": ws.source_kind,
        "intl_import_status": ws.intl_import_status,
        "assisted": assisted_view(session, ws),
        "name": ws.name,
        "error": ws.error,
        "warnings": ws.warnings,
        "album_count": album_count if ws.status == "loaded" else ws.album_count,
        "track_count": ws.track_count,
        "created_at": ws.created_at.isoformat(),
        "loaded_at": ws.loaded_at.isoformat() if ws.loaded_at else None,
        "progress": manager.progress.as_dict() if ws.status == "loading" else None,
        "can_undo": overlay.can_undo(ws),
        "can_redo": redo_head is not None,
        "undo_label": undo_head.label if undo_head else None,
        "undo_revision": overlay.revision(undo_head) if undo_head else None,
        "redo_label": redo_head.label if redo_head else None,
        "redo_revision": overlay.revision(redo_head) if redo_head else None,
        # edits no successful export carries (DESIGN 14.1): closing would discard them
        "unexported_changes": {"tracks": sum(unexported.values()), "albums": len(unexported)},
    }


@router.get("/automatic")
def automatic_state(request: Request) -> dict[str, Any]:
    """The automatic job in progress and how many purchases wait (DESIGN 14.11)."""
    return request.app.state.automatic.view()


@router.get("/automatic/simulate")
def automatic_simulation(
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    from ..core.automatic_simulation import simulate

    return simulate(session, ws, settings)


@router.get("/workspace")
def get_workspace(
    session: Session = Depends(get_session), manager: WorkspaceManager = Depends(get_manager)
) -> dict[str, Any]:
    return _ws_view(session, manager.current(session), manager)


def _intl_import_workspace(session: Session, manager: WorkspaceManager, workspace_id: int) -> Workspace:
    ws = manager.current(session)
    if ws is None or ws.id != workspace_id or ws.status != "loaded" or ws.intl_import_status == "done":
        raise fail(409, "intl_import.preview_changed")
    return ws


@router.get("/workspace/intl-import")
def preview_intl_import(
    workspace_id: int,
    offset: int = Query(0, ge=0),
    session: Session = Depends(get_session),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    with overlay.mutation(session):
        ws = _intl_import_workspace(session, manager, workspace_id)
        plan = intl_import.workspace_plan(session, ws)
        skipped = sum(1 for row in plan.rows if row.reason)
        return {
            "token": plan.token(),
            "restorable": len(plan.rows) - skipped,
            "skipped": skipped,
            "rows": plan.rows[offset:offset + 40],
            "page_size": 40,
        }


@router.post("/workspace/intl-import")
def resolve_intl_import(
    body: IntlImportRequest,
    request: Request,
    session: Session = Depends(get_session),
    manager: WorkspaceManager = Depends(get_manager),
    bus: EventBus = Depends(get_bus),
) -> dict[str, Any]:
    with JOB_SLOT, overlay.mutation(session):
        if request.app.state.exporter.is_running() or request.app.state.cleanup.is_running():
            raise fail(409, "intl_import.busy")
        ws = _intl_import_workspace(session, manager, body.workspace_id)
        if body.action == "keep":
            ws.intl_import_status = "done"
            session.add(ws)
            session.commit()
            return _history_result(None, session, ws, bus, manager)
        plan = intl_import.workspace_plan(session, ws)
        if ws.intl_import_status != "pending" or plan.token() != body.token:
            raise fail(409, "intl_import.preview_changed")
        cs = intl_import.apply(session, ws, plan)
        return _history_result(cs, session, ws, bus, manager, recheck=cs is not None)


@router.get("/suspended")
def saved_workspaces(session: Session = Depends(get_session)) -> list[dict[str, Any]]:
    rows = []
    for key, info in session.exec(select(Suspended.id, Suspended.info)):
        archives = [k for k, v in info.get("mounts", {}).items() if not v.get("cue")]
        rows.append({"id": key, "archive_paths": archives, "archives": len(archives),
                     **{k: v for k, v in info.items() if k not in {"staging", "mounts"}}})
    return sorted(rows, key=lambda row: row["saved"], reverse=True)


class WorkspacePreferences(BaseModel):
    view: Literal["albums", "tracks", "review"]
    profileId: int | None = None
    destinations: dict[Literal["flac", "mp3", "opus", "flac_lite"], bool] | None = None


@router.post("/workspace/{key}/suspend", status_code=204)
def suspend_workspace(key: int, request: Request, preferences: WorkspacePreferences | None = None,
                      name: str = Query("", max_length=160),
                      pending: int = Query(0, ge=0), manager: WorkspaceManager = Depends(get_manager),
                      session: Session = Depends(get_session)) -> None:
    with JOB_SLOT:
        state = request.app.state
        if state.exporter.is_running() or state.cleanup.is_running() or state.automatic.is_active():
            raise fail(409, "workspace.switch_busy")
        ws = manager.current(session)
        if not ws or ws.id != key or ws.status != "loaded" or manager.finishing_load():
            raise fail(409, "workspace.switch_busy")
        if manager.on_close:
            manager.on_close()
        with overlay.MUTATION_LOCK:
            session.expire_all()
            try:
                suspended.save(session, ws, manager.settings, name.strip(), pending,
                               preferences.model_dump() if preferences else None)
            except (OSError, ValueError) as exc:
                raise fail(409, "workspace.snapshot_error") from exc
            manager._clear_blobs()
            sources.unregister()
        manager.bus.publish("workspace.changed", {"status": "empty"})


@router.delete("/suspended/{key}", status_code=204)
def discard_saved(key: int, saved: str, manager: WorkspaceManager = Depends(get_manager),
                  session: Session = Depends(get_session)) -> None:
    with JOB_SLOT:
        row = session.get(Suspended, key)
        if not row or row.info["saved"] != saved:
            raise fail(409, "workspace.switch_busy")
        mounts = row.info.get("mounts", {})
        staging = row.info["staging"]
        session.delete(row)
        session.commit()
        zipimport.remove_staging(staging)
        for item in mounts.values():
            zipimport.remove_staging(item.get("stage"))
        manager.bus.publish("workspace.changed", {})


@router.post("/suspended/{key}/resume", status_code=204)
def resume_workspace(key: int, request: Request, saved: str, manager: WorkspaceManager = Depends(get_manager),
                     session: Session = Depends(get_session)) -> None:
    with JOB_SLOT, overlay.MUTATION_LOCK:
        state = request.app.state
        if manager.is_busy() or state.automatic.is_active() or state.cleanup.is_running() or state.exporter.is_running():
            raise fail(409, "workspace.switch_busy")
        row = session.get(Suspended, key)
        if not row or row.info["saved"] != saved:
            raise fail(409, "workspace.switch_busy")
        try:
            suspended.restore(session, row, manager.settings)
        except (OSError, ValueError, zipimport.ZipImportError) as exc:
            raise fail(409, "workspace.snapshot_error") from exc
        manager.recover()
        state.integrity.enqueue_workspace()
        state.dest_check.start_default()
        manager.bus.publish("workspace.changed", {"status": "loaded", "id": key})


@router.post("/suspended/{key}/relink", status_code=204)
def relink_saved(key: int, saved: str, archive: str, body: OpenWorkspaceRequest,
                 manager: WorkspaceManager = Depends(get_manager), session: Session = Depends(get_session)) -> None:
    with JOB_SLOT:
        row = session.get(Suspended, key)
        if not row or row.info["saved"] != saved or manager.is_busy():
            raise fail(409, "workspace.switch_busy")
        try:
            suspended.relink(session, row, manager.settings, archive, body.path)
        except (ValueError, OSError) as exc:
            raise fail(409, "zip.changed") from exc
        manager.bus.publish("workspace.changed", {})


@router.post("/suspended/{key}/release", status_code=204)
def release_saved(key: int, saved: str, manager: WorkspaceManager = Depends(get_manager),
                  session: Session = Depends(get_session)) -> None:
    with JOB_SLOT:
        row = session.get(Suspended, key)
        if not row or row.info["saved"] != saved or row.info.get("released"):
            raise fail(409, "workspace.switch_busy")
        try:
            suspended.release(session, row, manager.settings)
        except (OSError, ValueError) as exc:
            raise fail(409, "workspace.snapshot_error") from exc


@router.get("/workspace/{key}/append-preview")
def preview_source(key: int, path: str, manager: WorkspaceManager = Depends(get_manager),
                   session: Session = Depends(get_session)) -> dict[str, Any]:
    from ..core.paths import folder_name

    ws = manager.current(session)
    if not ws or ws.id != key or ws.status != "loaded":
        raise fail(409, "workspace.switch_busy")
    cfg = manager.settings
    target = _safe(cfg.source, path)
    rel = to_rel(cfg.source, target)
    if suspended.reserved(session, rel):
        raise fail(409, "workspace.add_overlap")
    disc = re.compile(general.get_disc_regex(session, cfg), re.IGNORECASE)
    existing = {folder_name(name).casefold() for name in session.exec(
        select(Album.folder_rel).where(Album.workspace_id == key))}
    if target.is_dir():
        from ..core import lossy
        from ..core.scan import scan_tree

        _, capped, folders = scan_album_dirs(target, disc)
        names = [Path(folder).name for folder in folders]
        size = None
        if not capped:
            albums = scan_tree(target, disc.pattern)
            names = [album.folder.name for album in albums]
            dsd = general.get_dsd_rate(session)
            try:
                size = sum(convert.estimate_bytes(convert.probe(t.path, dsd))
                           for album in albums for t in album.tracks
                           if t.path.suffix.lower() != ".flac" and not lossy.is_lossy_file(t.path))
            except convert.ConvertError as exc:
                raise HTTPException(422, detail(exc)) from exc
    elif target.is_file() and target.suffix.lower() == ".cue":
        try:
            sheet = cueimport.inspect_sheet(target)
            audio = cueimport.read_image(sheet).info
        except cueimport.CueError as exc:
            raise HTTPException(422, detail(exc)) from exc
        size = audio.total_samples * audio.channels * (audio.bits_per_sample // 8)
        return dict(count=1, names=[sheet.title or target.stem], matches=[], capped=False,
                    size=size, tracks=len(sheet.tracks))
    elif target.is_file() and target.suffix.lower() == ".zip":
        try:
            info = zipimport.browse_info(target, disc)
            size = zipimport.inspect_zip(target, cfg).total_bytes
        except zipimport.ZipImportError as exc:
            raise HTTPException(422, detail(exc)) from exc
        capped = bool(info["capped"])
        names = [Path(folder).name or target.stem for folder in info["album_dirs"]]
    else:
        raise fail(404, "browse.folder_not_found")
    matches = sorted({name for name in names if name.casefold() in existing})
    return dict(count=len(names), names=sorted(names)[:12], matches=matches[:12], capped=capped, size=size)


@router.post("/workspace/{key}/append", status_code=204)
def append_source(key: int, request: Request, body: OpenWorkspaceRequest,
                  manager: WorkspaceManager = Depends(get_manager),
                  session: Session = Depends(get_session)) -> None:
    with JOB_SLOT:
        state = request.app.state
        ws = manager.current(session)
        if (not ws or ws.id != key or ws.status != "loaded" or manager.finishing_load()
                or state.exporter.is_running() or state.cleanup.is_running() or state.automatic.is_active()):
            raise fail(409, "workspace.switch_busy")
        try:
            manager.append_source(session, ws, body.path)
        except (WorkspaceError, UnsafePathError, zipimport.ZipImportError, convert.ConvertError, cueimport.CueError) as exc:
            raise HTTPException(422, detail(exc)) from exc
        except OSError as exc:
            raise fail(409, "workspace.add_incomplete") from exc


@router.post("/workspace/open", status_code=202)
def open_workspace(
    body: OpenWorkspaceRequest,
    request: Request,
    session: Session = Depends(get_session),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    try:
        if body.paths is not None:
            for p in body.paths:
                _safe(manager.settings.source, p)
        else:
            _safe(manager.settings.source, body.path)
        with JOB_SLOT:  # the automatic job claims the workspace slot under the same lock
            if request.app.state.automatic.is_active():
                raise WorkspaceBusy(Msg("workspace.busy_automatic"))
            if request.app.state.cleanup.is_running():
                raise WorkspaceBusy(Msg("workspace.busy_cleanup"))
            watcher = request.app.state.purchases
            if body.from_queue:
                queue = watcher.queue(session)
                if not queue or queue[0] != body.path or body.path not in {i["path"] for i in watcher.items(session)}:
                    raise fail(409, "purchases.queue_changed")
            ws = manager.open(body.path, paths=body.paths)
            opened_paths = body.paths if body.paths is not None else [body.path]
            queued = watcher.queue(session)
            to_drop = [p for p in opened_paths if p in queued]
            if to_drop:
                watcher.edit_queue(session, to_drop, False)
    except WorkspaceBusy as exc:
        raise HTTPException(409, detail(exc)) from exc
    except UnsafePathError as exc:
        raise HTTPException(400, detail(exc)) from exc
    except (zipimport.ZipImportError, cueimport.CueError) as exc:
        raise HTTPException(422, detail(exc)) from exc
    except WorkspaceError as exc:
        status = 404 if exc.msg.get("code") == "workspace.folder_not_found" else 400
        raise HTTPException(status, detail(exc)) from exc
    return _ws_view(session, ws, manager)


@router.delete("/workspace", status_code=204)
def close_workspace(
    request: Request,
    discard: bool = Query(False, description="close although there are unexported changes"),
    manager: WorkspaceManager = Depends(get_manager),
    session: Session = Depends(get_session),
) -> None:
    """Close the workspace: the session (overlay, changesets, analysis, comparisons) is discarded
    (DESIGN 14.1). With unexported changes the client must confirm with ``discard=true``."""
    with JOB_SLOT:  # a job (automatic, export...) cannot start between the checks and the close
        if request.app.state.exporter.is_running():
            raise fail(409, "workspace.close_export_running")
        if request.app.state.cleanup.is_running():
            raise fail(409, "workspace.close_cleanup_running")
        if request.app.state.automatic.is_active() or (
            manager.current(session) is None and manager.automatic_active()
        ):
            raise fail(409, "workspace.close_automatic_running")
        ws = manager.current(session)
        if ws is not None and ws.status == "loaded" and not discard:
            pending = overlay.unexported_changes(session, ws)
            if pending:
                raise HTTPException(
                    409,
                    detail(Msg("unexported_changes"), tracks=sum(pending.values()), albums=len(pending)),
                )
        manager.close()


@router.post("/workspace/remove-albums")
def remove_albums(
    body: RemoveAlbumsRequest,
    request: Request,
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    """Preview first. Only the exact selection, edits and history reviewed can be discarded."""
    state = request.app.state
    selected = set(body.album_ids)

    def validate() -> tuple[Workspace, list[int], processed.Records, dict[str, Any]]:
        if (state.exporter.is_running() or state.cleanup.is_running() or state.automatic.is_active()
                or state.online_fill_job.is_running() or state.lyrics.is_running()):
            raise fail(409, "workspace.remove_busy")
        ws = manager.current(session)
        if ws is None or ws.status != "loaded" or ws.id != body.workspace_id:
            raise fail(409, "workspace.remove_changed")
        by_album = _tracks_by_album(session, ws)
        if len(selected) != len(body.album_ids) or not selected.issubset(by_album):
            raise fail(409, "workspace.remove_changed")
        tracks = [t for aid in sorted(selected) for t in by_album[aid]]
        ids = [t.id for t in tracks if t.id is not None]
        pending = overlay.unexported_track_albums(session, ws, set(ids))
        history = overlay.history(session, ws)
        close = selected == set(by_album)
        # Grouping changes may also reference albums that are currently empty.
        reset_history = bool(history) and (
            close or any(cs.kind == "album" for cs in history)
            or session.exec(select(Change.id).where(col(Change.track_id).in_(ids)).limit(1)).first() is not None
        )
        entries = cleanup.removal_records(session, manager.settings, ws, ids)
        snapshot = [ws.id, ws.undo_cursor, entries, overlay.revision(history[-1]) if history else None,
                    close, sorted(pending), [(t.id, overlay.track_digest(t)) for t in tracks]]
        token = hashlib.sha256(json.dumps(snapshot).encode()).hexdigest()
        if body.token is not None and token != body.token:
            raise fail(409, "workspace.remove_changed")

        return ws, ids, entries, {
            "token": token, "processed_sources": len(entries), "track_count": len(ids),
            "unexported": len(pending), "reset_history": reset_history, "close": close,
        }

    with JOB_SLOT:
        with overlay.mutation(session):
            ws, ids, entries, preview = validate()
            if body.token is None:
                return preview
            if not preview["close"]:
                processed.remember(session, manager.settings, entries, "workspace")
                cleanup._forget(session, ws, ids, reset_history=preview["reset_history"])
                state.dest_check.reset()
                bus.publish("workspace.changed", {"status": "loaded"})
                bus.publish("history.changed", {"album_grouping": True})
                return {"removed": len(selected), "closed": False}

        # Both workers take MUTATION_LOCK in their finalizers. Join outside it,
        # then revalidate the token in case the user edited a track meanwhile.
        state.integrity.cancel()
        state.analysis.cancel()
        with overlay.mutation(session):
            _, _, entries, _ = validate()
            manager.close(completed=entries)
        return {"removed": len(selected), "closed": True}


@router.get("/history")
def get_history(
    ws: Workspace = Depends(require_workspace), session: Session = Depends(get_session)
) -> dict[str, Any]:
    return {
        "cursor": ws.undo_cursor,
        "items": [
            {"seq": c.seq, "label": c.label, "kind": c.kind, "created_at": c.created_at.isoformat()}
            for c in overlay.history(session, ws)
        ],
    }


@router.get("/workspace/timeline")
def get_timeline(
    session: Session = Depends(get_session), manager: WorkspaceManager = Depends(get_manager)
) -> dict[str, Any]:
    with overlay.mutation(session):
        ws = require_workspace(session, manager)
        entries = overlay.history(session, ws)
        return {
            "workspace_id": ws.id,
            "cursor": ws.undo_cursor,
            "head_revision": overlay.revision(entries[-1]) if entries else None,
            "items": [
                {
                    "seq": c.seq,
                    "label": c.label,
                    "created_at": c.created_at.replace(tzinfo=UTC).isoformat(),
                    "revision": overlay.revision(c),
                }
                for c in entries
            ],
        }


@router.get("/workspace/timeline/{seq}")
def timeline_details(
    seq: int,
    revision: str,
    offset: int = Query(0, ge=0),
    session: Session = Depends(get_session),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    with overlay.mutation(session):
        ws = require_workspace(session, manager)
        cs = session.exec(
            select(Changeset).where(Changeset.workspace_id == ws.id, Changeset.seq == seq)
        ).first()
        if cs is None or overlay.revision(cs) != revision:
            raise fail(409, "history.timeline_changed")
        query = select(Change).where(Change.changeset_id == cs.id)
        total = session.exec(select(func.count()).select_from(query.subquery())).one()
        rows = session.exec(
            select(Change, Track.rel_path)
            .join(Track, col(Change.track_id) == col(Track.id))
            .where(Change.changeset_id == cs.id)
            .order_by(col(Track.rel_path), col(Change.id))
            .offset(offset)
            .limit(25)
        ).all()
        album_ids = {
            facets["album"]["album_id"]
            for row, _ in rows
            for facets in (row.before, row.after)
            if "album" in facets
        }
        albums = {
            a.id: a.folder_rel for a in session.exec(select(Album).where(col(Album.id).in_(album_ids)))
        } if album_ids else {}

        def placement(facets: dict[str, Any]) -> dict[str, Any] | None:
            album = facets.get("album")
            if album is None:
                return None
            return {**album, "name": albums.get(album["album_id"])}

        return {
            "total": total,
            "items": [
                {
                    "track_id": row.track_id,
                    "rel_path": rel_path,
                    "tags": tag_diff(T.visible(row.before.get("tags", {})), T.visible(row.after.get("tags", {}))),
                    "pictures": {"before": row.before["pictures"], "after": row.after["pictures"]}
                    if "pictures" in row.before and "pictures" in row.after else None,
                    "album": {"before": placement(row.before), "after": placement(row.after)}
                    if "album" in row.before and "album" in row.after else None,
                }
                for row, rel_path in rows
            ],
        }


@router.post("/workspace/timeline")
def move_timeline(
    body: TimelineMoveRequest,
    request: Request,
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    with JOB_SLOT, overlay.mutation(session):
        if request.app.state.exporter.is_running() or request.app.state.cleanup.is_running():
            raise fail(409, "history.timeline_busy")
        ws = manager.current(session)
        if ws is None or ws.status != "loaded" or ws.id != body.workspace_id:
            raise fail(409, "history.timeline_changed")
        try:
            cs = overlay.move_history(session, ws, body.cursor, body.head_revision, body.target)
        except overlay.OverlayError as exc:
            raise HTTPException(409, detail(exc)) from exc
        return _history_result(cs, session, ws, bus, manager, recheck=True)


def _history_result(
    cs: Any, session: Session, ws: Workspace, bus: EventBus, manager: WorkspaceManager, *, recheck: bool = False
) -> dict[str, Any]:
    session.refresh(ws)
    bus.publish("history.changed", {"album_grouping": recheck or (cs is not None and cs.kind == "album")})
    return {
        "changeset": {"seq": cs.seq, "label": cs.label, "revision": overlay.revision(cs)} if cs else None,
        "workspace": _ws_view(session, ws, manager),
    }


@router.post("/workspace/undo")
def undo(
    expected_revision: str | None = None,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    try:
        cs = overlay.undo(session, ws, expected_revision)
    except overlay.OverlayError as exc:
        raise HTTPException(409, detail(exc)) from exc
    if cs is None:
        raise fail(409, "history.nothing_undo")
    return _history_result(cs, session, ws, bus, manager)


@router.post("/workspace/redo")
def redo(
    expected_revision: str | None = None,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    try:
        cs = overlay.redo(session, ws, expected_revision)
    except overlay.OverlayError as exc:
        raise HTTPException(409, detail(exc)) from exc
    if cs is None:
        raise fail(409, "history.nothing_redo")
    return _history_result(cs, session, ws, bus, manager)


# ------------------------------------------------------------------ albums / tracks


def _tracks_by_album(session: Session, ws: Workspace) -> dict[int, list[Track]]:
    out: dict[int, list[Track]] = {}
    for t in session.exec(
        select(Track)
        .where(Track.workspace_id == ws.id)
        .order_by(col(Track.album_id), col(Track.position))
    ).all():
        out.setdefault(t.album_id, []).append(t)
    return out


def _get_album(session: Session, ws: Workspace, album_id: int) -> Album:
    album = session.get(Album, album_id)
    if album is None or album.workspace_id != ws.id:
        raise fail(404, "album.not_found")
    return album


@router.get("/workspace/versions")
def workspace_versions(
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return versions.comparison(session, ws)


@router.post("/workspace/versions/compare")
def compare_selected_versions(
    body: ManualComparisonRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    if ws.id != body.workspace_id:
        raise fail(409, "versions.changed")
    try:
        return versions.comparison(session, ws, body.album_ids)
    except versions.VersionError as exc:
        raise HTTPException(409, detail(exc)) from exc


@router.post("/workspace/versions", status_code=204)
def resolve_workspace_versions(
    body: VersionReviewRequest,
    request: Request,
    session: Session = Depends(get_session),
    manager: WorkspaceManager = Depends(get_manager),
    bus: EventBus = Depends(get_bus),
) -> None:
    with JOB_SLOT, overlay.mutation(session):
        ws = manager.current(session)
        if ws is None or ws.id != body.workspace_id or ws.status != "loaded":
            raise fail(409, "versions.changed")
        if request.app.state.exporter.is_running() or request.app.state.cleanup.is_running():
            raise fail(409, "versions.busy")
        try:
            versions.resolve(session, ws, body.action, body.token, body.album_id, body.manual_ids)
        except versions.VersionError as exc:
            raise HTTPException(409, detail(exc)) from exc
    bus.publish("workspace.changed", {"status": "loaded"})


@router.post("/workspace/versions/integration/preview")
def preview_version_integration(
    body: version_integration.Selection,
    session: Session = Depends(get_session),
    manager: WorkspaceManager = Depends(get_manager),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    with overlay.mutation(session):
        ws = require_workspace(session, manager)
        try:
            return version_integration.preview(session, settings, ws, body).view
        except versions.VersionError as exc:
            raise HTTPException(409, detail(exc)) from exc


@router.post("/workspace/versions/integration/apply")
def apply_version_integration(
    body: version_integration.ApplySelection,
    request: Request,
    session: Session = Depends(get_session),
    manager: WorkspaceManager = Depends(get_manager),
    settings: Settings = Depends(get_settings_dep),
    bus: EventBus = Depends(get_bus),
) -> dict[str, Any]:
    with JOB_SLOT, overlay.mutation(session):
        ws = require_workspace(session, manager)
        if request.app.state.exporter.is_running() or request.app.state.cleanup.is_running():
            raise fail(409, "versions.busy")
        try:
            cs = version_integration.apply(session, settings, ws, body)
        except versions.VersionError as exc:
            raise HTTPException(409, detail(exc)) from exc
        return _history_result(cs, session, ws, bus, manager)


@router.get("/albums")
def list_albums(
    request: Request,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    by_album = _tracks_by_album(session, ws)
    albums = session.exec(
        select(Album).where(Album.workspace_id == ws.id).order_by(col(Album.position))
    ).all()
    albums = [a for a in albums if by_album.get(a.id)]  # type: ignore[arg-type]  # empty = hidden
    extras = album_extras(session, list(albums), by_album, request.app.state.album_rules)
    version_review = versions.review(session, ws, by_album)
    pending = overlay.unexported_changes(session, ws, loaded=(t for group in by_album.values() for t in group))
    check = request.app.state.dest_check
    return [
        {
            **album_summary(a, by_album[a.id]),  # type: ignore[index]
            # Album actions only need identities and the list of editable fields.
            "track_ids": [t.id for t in by_album[a.id]],  # type: ignore[index]
            "tag_keys": list(dict.fromkeys(
                k for t in by_album[a.id] for k in T.visible(t.current_tags)  # type: ignore[index]
            )),
            "tags_changed": any(
                overlay.modified_keys(t.original_tags, t.current_tags) for t in by_album[a.id]  # type: ignore[index]
            ),
            **extras[a.id],  # type: ignore[index]
            "version_status": version_review.status(a.id),
            "purchase_choice": (valid := purchase_compare.valid_choice(session, request.app.state.manager.settings, a)),
            "stale_purchase": (a.purchase_choice or {}).get("token") if not valid else None,
            "unexported_changes": pending.get(a.id, 0),  # type: ignore[arg-type]
            "dest_check": check.album(a.id),  # type: ignore[arg-type]
        }
        for a in albums
    ]


@router.get("/albums/{album_id}")
def get_album(
    album_id: int,
    request: Request,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    album = _get_album(session, ws, album_id)
    tracks = session.exec(
        select(Track).where(Track.album_id == album_id).order_by(col(Track.position))
    ).all()
    return {
        **album_summary(album, list(tracks)),
        **album_extras(session, [album], {album_id: list(tracks)})[album_id],
        "dest_check": request.app.state.dest_check.album(album_id),
    }


@router.get("/albums/{album_id}/tracks")
def album_tracks(
    album_id: int,
    request: Request,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    album = _get_album(session, ws, album_id)
    tracks = list(
        session.exec(
            select(Track).where(Track.album_id == album_id).order_by(col(Track.position))
        ).all()
    )
    hashes = {r["hash"] for t in tracks for r in (*t.current_pictures, *t.original_pictures)}
    pics = (
        {
            p.hash: p
            for p in session.exec(select(Picture).where(col(Picture.hash).in_(hashes))).all()
        }
        if hashes
        else {}
    )
    return {
        "album": {
            **album_summary(album, tracks),
            **album_extras(session, [album], {album_id: tracks})[album_id],
            "dest_check": request.app.state.dest_check.album(album_id),
        },
        "tracks": [track_view(t, pics) for t in tracks],
    }


@router.get("/tracks")
def all_tracks(
    ws: Workspace = Depends(require_workspace), session: Session = Depends(get_session)
) -> dict[str, Any]:
    """Every track of the workspace (album order, then track order) for the all-tracks grid."""
    by_album = _tracks_by_album(session, ws)
    albums = session.exec(
        select(Album).where(Album.workspace_id == ws.id).order_by(col(Album.position))
    ).all()
    pics = {p.hash: p for p in session.exec(select(Picture)).all()}
    out = []
    summaries = []
    for a in albums:
        tracks = by_album.get(a.id, [])  # type: ignore[arg-type]
        if not tracks:
            continue  # albums emptied by a merge/move are hidden
        summ = album_summary(a, tracks)
        summaries.append(
            {
                "id": a.id,
                "name": summ["name"],
                "artist": summ["artist"],
                "folder_rel": a.folder_rel,
                "folder_name": summ["folder_name"],
                "provider_id": a.provider_id,
            }
        )
        for t in tracks:
            out.append(
                {
                    **track_view(t, pics),
                    "album_name": summ["name"] or summ["folder_name"],
                    "album_artist": summ["artist"],
                    "album_folder": a.folder_rel,
                }
            )
    return {"albums": summaries, "tracks": out}


def _serve_image(
    path: Path, size: int, settings: Settings, key: str | None = None, immutable: bool = True
) -> FileResponse:
    # content-addressed blobs never change; an album cover URL does (covers are editable)
    headers = {"Cache-Control": "private, max-age=3600" if immutable else "private, no-cache"}
    if size == 0:
        return FileResponse(path, headers=headers)
    return FileResponse(
        thumbnail(path, settings.thumbs_dir, clamp_size(size), key),
        media_type="image/jpeg",
        headers=headers,
    )


@router.get("/albums/{album_id}/cover")
def album_cover(
    album_id: int,
    size: int = 128,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> FileResponse:
    album = _get_album(session, ws, album_id)
    tracks = session.exec(
        select(Track).where(Track.album_id == album_id).order_by(col(Track.position))
    ).all()
    path, pic = _cover_source(session, settings, album, tracks)
    return _serve_image(path, size, settings, key=pic.hash if pic else None, immutable=False)


def _cover_source(
    session: Session, settings: Settings, album: Album, tracks: Sequence[Track],
) -> tuple[Path, Picture | None]:
    """Resolve the original behind the album thumbnail, including folder fallback."""
    refs = [r for t in tracks for r in t.current_pictures]
    ref = next((r for r in refs if r.get("type") == T.FRONT_COVER), refs[0] if refs else None)
    if ref is not None:
        pic = session.get(Picture, ref["hash"])
        path = settings.pictures_dir / f"{pic.hash}.{pic.ext}" if pic else None
        if pic is not None and path is not None and path.is_file():
            return path, pic
    if album.cover_file:
        path = _safe_src(settings, album.cover_file)
        if path.is_file():
            return path, None
    raise fail(404, "cover.none")


@router.get("/pictures/{pic_hash}")
def picture(
    pic_hash: str,
    size: int = 0,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> FileResponse:
    pic = session.get(Picture, pic_hash)
    if pic is None:
        raise fail(404, "picture.not_found")
    path = settings.pictures_dir / f"{pic.hash}.{pic.ext}"
    if not path.is_file():
        raise fail(404, "picture.not_found")
    return _serve_image(path, size, settings, key=pic.hash)


# ------------------------------------------------------------------ edits


def check_expected_tags(
    session: Session, ws: Workspace, track_id: int, expected: dict[str, list[str]],
    navigation_revision: str | None = None,
) -> None:
    """Compare inside the same mutation lock that protects the ensuing write."""
    track = session.get(Track, track_id)
    if track is None or track.workspace_id != ws.id:
        raise fail(409, "workspace.remove_changed")
    for key, values in expected.items():
        if T.get_values(track.current_tags, key) != values and not overlay.navigated_tag(
            session, ws, navigation_revision, track, key, values
        ):
            if key.upper() == "TITLE":
                raise fail(409, "edit.title_changed")
            raise fail(409, "edit.tag_changed", key=key)


@router.patch("/tracks/tags")
def edit_tags(
    body: EditTagsRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    ops = [overlay.TagOp(o.op, o.key, o.values, o.new_key) for o in body.ops]
    with overlay.mutation(session):
        if body.expected_tags is not None:
            for track_id in body.track_ids:
                check_expected_tags(session, ws, track_id, body.expected_tags)
        try:
            cs = overlay.edit_tags(session, ws, body.track_ids, ops, label_of(body.label))
        except overlay.OverlayError as exc:
            raise HTTPException(400, detail(exc)) from exc
        return _history_result(cs, session, ws, bus, manager)


@router.post("/workspace/restore")
def restore(
    body: RestoreRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    ids = list(body.track_ids or [])
    label = Msg("label.restore_original")
    if body.album_id is not None:
        _get_album(session, ws, body.album_id)
        ids += [
            t.id for t in session.exec(select(Track).where(Track.album_id == body.album_id)).all()
        ]  # type: ignore[misc]
        label = Msg("label.restore_original_album")
    if not ids:
        raise fail(400, "restore.need_ids")
    try:
        cs = overlay.restore_original(session, ws, ids, label)
    except overlay.OverlayError as exc:
        raise HTTPException(400, detail(exc)) from exc
    return _history_result(cs, session, ws, bus, manager)


# ------------------------------------------------------------------ SSE


@router.get("/events")
async def events(request: Request, bus: EventBus = Depends(get_bus)) -> StreamingResponse:
    queue = bus.subscribe()
    lang = get_lang()  # from the ``lang`` query parameter (an EventSource cannot send headers)

    async def gen():  # noqa: ANN202
        try:
            yield "retry: 2000\n\n"
            yield f"event: hello\ndata: {json.dumps({})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=15)
                    yield f"event: {ev['type']}\ndata: {json.dumps(localize(ev['data'], lang))}\n\n"
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            bus.unsubscribe(queue)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
