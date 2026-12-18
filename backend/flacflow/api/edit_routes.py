"""Routes for grid edits, bulk actions, cover operations and album grouping."""

from __future__ import annotations

import hashlib
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, model_validator
from sqlmodel import Session

from ..core import album_grouping, bulk, covers, overlay
from ..core import albums as album_ops
from ..core import tags as T
from ..core.events import EventBus
from ..core.jobslot import JOB_SLOT
from ..core.pictures import clamp_size, thumbnail
from ..core.workspace import WorkspaceManager
from ..db.models import Track, Workspace
from ..i18n import LocalizedValueError, Msg, detail, fail, label_of  # noqa: F401
from ..settings import Settings
from .deps import get_bus, get_manager, get_session, get_settings_dep, require_workspace
from .routes import _get_album, _history_result
from .schemas import TagOpModel

router = APIRouter(prefix="/api")


def _bad_request(exc: Exception) -> HTTPException:
    return HTTPException(400, detail(exc))


# ------------------------------------------------------------------ per-track ops


class PictureOpModel(BaseModel):
    action: covers.PictureAction
    hash: str | None = None
    pic_type: int = Field(3, ge=0, le=20)
    description: str = ""


class TrackOps(BaseModel):
    track_id: int
    expected_title: list[str] | None = None
    ops: list[TagOpModel] = Field(default_factory=list)
    pictures: PictureOpModel | None = None

    @model_validator(mode="after")
    def _not_empty(self) -> TrackOps:
        if not self.ops and self.pictures is None:
            raise LocalizedValueError(Msg("edit.ops_required"))
        return self


class EditTracksRequest(BaseModel):
    navigation_revision: str | None = None
    workspace_id: int | None = None
    items: list[TrackOps] = Field(min_length=1)
    label: Any = None  # a message {code, params} (or a plain text)


@router.post("/tracks/edit")
def edit_tracks(
    body: EditTracksRequest,
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    """Per-track tag ops and/or picture ops (``[{track_id, ops, pictures?}]``) as ONE changeset."""
    items = [
        (it.track_id, [overlay.TagOp(o.op, o.key, o.values, o.new_key) for o in it.ops])
        for it in body.items
        if it.ops
    ]
    pics = [
        (it.track_id, covers.PictureOp(it.pictures.action, it.pictures.hash, it.pictures.pic_type, it.pictures.description))
        for it in body.items
        if it.pictures is not None
    ]
    with overlay.mutation(session):
        ws = require_workspace(session, manager)
        if body.workspace_id is not None and ws.id != body.workspace_id:
            raise fail(409, "workspace.remove_changed")
        for item in body.items:
            if item.expected_title is not None:
                track = session.get(Track, item.track_id)
                if track is None or track.workspace_id != ws.id:
                    raise fail(409, "edit.title_changed")
                if (T.get_values(track.current_tags, "TITLE") != item.expected_title
                        and not overlay.navigated_title(session, ws, body.navigation_revision, track, item.expected_title)):
                    raise fail(409, "edit.title_changed")
        try:
            if pics:
                cs = covers.edit_combined(session, ws, items, pics, label_of(body.label))
            else:
                cs = overlay.edit_tracks(session, ws, items, label_of(body.label))
        except (covers.CoverError, overlay.OverlayError) as exc:
            raise _bad_request(exc) from exc
        return _history_result(cs, session, ws, bus, manager)


# ------------------------------------------------------------------ bulk actions


class BulkRequest(BaseModel):
    action: bulk.Action
    track_ids: list[int] = Field(min_length=1, description="in grid order")
    params: dict[str, Any] = Field(default_factory=dict)
    preview: bool = False


@router.post("/tracks/bulk")
def bulk_action(
    body: BulkRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    """Set value / find-replace / case / rename tag / renumber / tags from filename / totals.

    ``preview: true`` only computes the diff; otherwise it is applied as ONE changeset.
    """
    try:
        with overlay.mutation(session if not body.preview else None):
            plan = bulk.make_plan(session, ws, body.action, body.track_ids, body.params)
            if body.preview:
                return {"preview": plan.preview()}
            cs = bulk.apply_plan(session, ws, plan)
    except (bulk.BulkError, overlay.OverlayError) as exc:
        raise _bad_request(exc) from exc
    return {**_history_result(cs, session, ws, bus, manager), "changed_tracks": len(plan.after)}


# ------------------------------------------------------------------ covers


@router.post("/pictures/upload", status_code=201)
def upload_picture(
    file: UploadFile,
    ws: Workspace = Depends(require_workspace),  # noqa: ARG001 - a workspace must be open
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    """Validate (Pillow; JPEG/PNG only) and store an image. Applying it is a separate call."""
    data = file.file.read(covers.MAX_IMAGE_BYTES + 1)
    try:
        pic = covers.ingest_image(session, settings.pictures_dir, data)
    except covers.CoverError as exc:
        raise HTTPException(422, detail(exc)) from exc
    return _picture_view(pic)


def _picture_view(pic: Any) -> dict[str, Any]:
    return {
        "hash": pic.hash,
        "mime": pic.mime,
        "width": pic.width,
        "height": pic.height,
        "size": pic.size,
    }


class ImportRequest(BaseModel):
    path: str
    sha256: str | None = None


@router.post("/pictures/import", status_code=201)
def import_picture(
    body: ImportRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    """Import an image found in the album's source folder (read-only access to the source)."""
    try:
        path = covers.safe_source_image(settings.source, ws, body.path)
        with path.open("rb") as stream:
            data = stream.read(covers.MAX_IMAGE_BYTES + 1)
        if body.sha256 and hashlib.sha256(data).hexdigest() != body.sha256:
            raise fail(409, "cover_search.expired")
        pic = covers.ingest_image(session, settings.pictures_dir, data)
    except covers.CoverError as exc:
        raise HTTPException(422, detail(exc)) from exc
    return _picture_view(pic)


@router.get("/albums/{album_id}/images")
def album_images(
    album_id: int,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> list[dict[str, Any]]:
    album = _get_album(session, ws, album_id)
    return covers.list_folder_images(session, settings.source, ws, album)


@router.get("/source-image")
def source_image(
    path: str,
    size: int = 128,
    verified: bool = False,
    ws: Workspace = Depends(require_workspace),
    settings: Settings = Depends(get_settings_dep),
) -> Response:
    try:
        p = covers.safe_source_image(settings.source, ws, path)
        if verified:
            with p.open("rb") as stream:
                data = stream.read(covers.MAX_IMAGE_BYTES + 1)
            info = covers.inspect_image(data, max_pixels=32_000_000)
            return Response(data, media_type=info.mime, headers={
                "Cache-Control": "no-store", "X-Image-SHA256": hashlib.sha256(data).hexdigest(),
            })
    except covers.CoverError as exc:
        raise HTTPException(404, detail(exc)) from exc
    headers = {"Cache-Control": "private, max-age=60"}
    if size == 0:
        return FileResponse(p, headers=headers)
    return FileResponse(
        thumbnail(p, settings.thumbs_dir, clamp_size(size)), media_type="image/jpeg", headers=headers
    )


class PicturesRequest(BaseModel):
    track_ids: list[int] = Field(min_length=1)
    action: covers.PictureAction
    hash: str | None = None
    pic_type: int = Field(3, ge=0, le=20)
    description: str = ""
    whole_album: bool = Field(False, description="expand to every track of the tracks' albums")


@router.post("/tracks/pictures")
def edit_pictures(
    body: PicturesRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    try:
        with overlay.mutation(session):
            ids = (
                covers.expand_to_albums(session, ws, body.track_ids)
                if body.whole_album
                else body.track_ids
            )
            cs = covers.edit_pictures(
                session, ws, ids, body.action, body.hash, body.pic_type, body.description
            )
    except (covers.CoverError, overlay.OverlayError) as exc:
        raise _bad_request(exc) from exc
    return _history_result(cs, session, ws, bus, manager)


class CropRequest(BaseModel):
    track_ids: list[int] = Field(min_length=1)
    hash: str | None = Field(None, description="the picture to crop; null = each track's front cover")
    x: int | None = None
    y: int | None = None
    size: int | None = Field(None, description="side of the square selection; x, y and size go together")
    resize: int | None = Field(None, description="scale the square down to this side")
    whole_album: bool = False

    @model_validator(mode="after")
    def _box(self) -> CropRequest:
        if len({v is None for v in (self.x, self.y, self.size)}) != 1:
            raise ValueError("x, y and size go together")
        return self


@router.post("/tracks/pictures/crop")
def crop_pictures(
    body: CropRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    """Crop a cover to a square (centred and largest by default) into a NEW picture on the overlay."""
    box = None if body.size is None else covers.CropBox(int(body.x or 0), int(body.y or 0), body.size)
    try:
        with overlay.mutation(session):
            ids = covers.expand_to_albums(session, ws, body.track_ids) if body.whole_album else body.track_ids
            cs, pic = covers.crop_pictures(session, ws, settings.pictures_dir, ids, body.hash, box, body.resize)
    except (covers.CoverError, overlay.OverlayError) as exc:
        raise _bad_request(exc) from exc
    return {**_history_result(cs, session, ws, bus, manager), "picture": _picture_view(pic) if pic else None}


# ------------------------------------------------------------------ album grouping


class MergeRequest(BaseModel):
    album_ids: list[int] = Field(min_length=1)
    target_id: int


@router.post("/albums/merge")
def merge_albums(
    body: MergeRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    try:
        cs = album_ops.merge_albums(session, ws, body.album_ids, body.target_id)
    except (album_ops.AlbumError, overlay.OverlayError) as exc:
        raise _bad_request(exc) from exc
    return {**_history_result(cs, session, ws, bus, manager), "album_id": body.target_id}


class MoveRequest(BaseModel):
    track_ids: list[int] = Field(min_length=1)
    target_album_id: int | None = Field(None, description="null creates a new album")


@router.post("/tracks/move")
def move_tracks(
    body: MoveRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    try:
        cs, album_id = album_ops.move_tracks(session, ws, body.track_ids, body.target_album_id)
    except (album_ops.AlbumError, overlay.OverlayError) as exc:
        raise _bad_request(exc) from exc
    return {**_history_result(cs, session, ws, bus, manager), "album_id": album_id}


class AlbumGroupingRequest(BaseModel):
    mode: Literal["folder", "tags"]


class ApplyAlbumGroupingRequest(AlbumGroupingRequest):
    token: str


@router.post("/workspace/grouping/preview")
def preview_album_grouping(
    body: AlbumGroupingRequest,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    with overlay.mutation(session):
        ws = require_workspace(session, manager)
        return album_grouping.preview(session, settings, ws, body.mode).view()


@router.post("/workspace/grouping")
def apply_album_grouping(
    body: ApplyAlbumGroupingRequest,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
    manager: WorkspaceManager = Depends(get_manager),
    bus: EventBus = Depends(get_bus),
) -> dict[str, Any]:
    with JOB_SLOT, overlay.mutation(session):
        if request.app.state.exporter.is_running() or request.app.state.cleanup.is_running():
            raise fail(409, "album_grouping.busy")
        ws = require_workspace(session, manager)
        plan = album_grouping.preview(session, settings, ws, body.mode)
        if plan.token != body.token:
            raise fail(409, "album_grouping.stale")
        cs = album_grouping.apply(session, ws, plan)
        return _history_result(cs, session, ws, bus, manager)

