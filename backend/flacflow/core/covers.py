"""Covers: image ingestion (upload / folder import) and the ``pictures`` facet edits.

Blobs live in ``<config>/pictures/<sha256>.<ext>`` (content-addressed, shared with the pictures
embedded in the source files); the ``Picture`` table holds their metadata. Source images found
next to the audio files are only ever *read*.
"""

from __future__ import annotations

import copy
import hashlib
import io
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from PIL import Image, ImageOps, UnidentifiedImageError
from sqlmodel import Session, col, select

from ..db.models import Album, Changeset, Picture, Track, Workspace
from ..i18n import LocalizedValueError, Msg
from . import overlay
from . import tags as T
from .paths import UnsafePathError, parent_rel
from .scan import natural_key
from .sources import resolve_in, source_rel_in

MAX_IMAGE_BYTES = 25 * 1024 * 1024
IMAGE_EXTS = {".jpg", ".jpeg", ".png"}
_FORMATS = {"JPEG": ("image/jpeg", "jpg"), "PNG": ("image/png", "png")}
_PREFERRED_STEMS = ["cover", "folder", "front", "album", "artwork", "albumart"]

PictureAction = Literal["set_front", "add", "remove", "remove_front", "remove_all"]


class CoverError(LocalizedValueError):
    pass


@dataclass
class ImageInfo:
    mime: str
    ext: str
    width: int
    height: int


def inspect_image(data: bytes, *, max_pixels: int | None = None) -> ImageInfo:
    """Validate with Pillow; only JPEG and PNG are accepted."""
    if not data:
        raise CoverError(Msg("cover.empty_file"))
    if len(data) > MAX_IMAGE_BYTES:
        raise CoverError(Msg("cover.too_large"))
    try:
        with Image.open(io.BytesIO(data)) as im:
            fmt = im.format or ""
            if fmt not in _FORMATS:
                raise CoverError(Msg("cover.format"))
            if max_pixels and (im.width * im.height > max_pixels or getattr(im, "is_animated", False)):
                raise CoverError(Msg("cover_search.pixel_limit"))
            if max_pixels and fmt == "PNG":
                with Image.open(io.BytesIO(data)) as check:
                    check.verify()
            im.load()  # decode fully: catches truncated files
            width, height = im.size
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise CoverError(Msg("cover.invalid")) from exc
    mime, ext = _FORMATS[fmt]
    return ImageInfo(mime, ext, width, height)


def ingest_image(session: Session, pictures_dir: Path, data: bytes, *, commit: bool = True) -> Picture:
    """Store the blob (idempotent, by sha256) and make sure a ``Picture`` row exists."""
    info = inspect_image(data)
    digest = hashlib.sha256(data).hexdigest()
    pictures_dir.mkdir(parents=True, exist_ok=True)
    dest = pictures_dir / f"{digest}.{info.ext}"
    if not dest.exists():
        tmp = dest.with_name(f"{dest.name}.tmp")
        tmp.write_bytes(data)
        tmp.replace(dest)
    pic = session.get(Picture, digest)
    if pic is None:
        pic = Picture(
            hash=digest,
            mime=info.mime,
            ext=info.ext,
            width=info.width,
            height=info.height,
            size=len(data),
        )
        session.add(pic)
        if commit:
            session.commit()
            session.refresh(pic)
        else:
            session.flush()
    return pic


# ------------------------------------------------------------------ source folder images


def workspace_root(source: Path, ws: Workspace) -> Path:
    """Folder the workspace's images must live in (the staging copy for a ZIP workspace)."""
    return resolve_in(source, ws.root_rel) if ws.source_kind != "zip" else Path(ws.staging_dir or "/nonexistent").resolve()


def safe_source_image(source: Path, ws: Workspace, rel: str) -> Path:
    """Resolve an image path of the source tree, which must be inside the workspace folder(s)."""
    try:
        path = resolve_in(source, rel)
    except UnsafePathError as exc:
        raise CoverError(exc.msg) from exc
    if ws.source_kind == "zip" or not ws.source_roots:
        roots = [workspace_root(source, ws)]
    else:
        roots = [resolve_in(source, r) for r in ws.source_roots]
    if not any(path == r or path.is_relative_to(r) for r in roots):
        raise CoverError(Msg("cover.outside"))
    if path.suffix.lower() not in IMAGE_EXTS or not path.is_file():
        raise CoverError(Msg("cover.not_image"))
    if path.name.startswith("."):
        raise CoverError(Msg("cover.not_image"))
    return path


def album_folders(session: Session, album: Album) -> list[str]:
    """The album folder plus the folders of its tracks (CD1/CD2...), relative to the source."""
    folders = [album.folder_rel]
    for rel in session.exec(select(Track.rel_path).where(Track.album_id == album.id)).all():
        parent = parent_rel(rel)
        if parent not in folders:
            folders.append(parent)
    return folders


def list_folder_images(
    session: Session, source: Path, ws: Workspace, album: Album
) -> list[dict[str, Any]]:
    root = workspace_root(source, ws)
    out: list[dict[str, Any]] = []
    for folder in album_folders(session, album):
        try:
            d = resolve_in(source, folder)
        except UnsafePathError:
            continue
        if not d.is_dir() or not (d == root or d.is_relative_to(root)):
            continue
        for e in os.scandir(d):
            p = Path(e.path)
            if e.name.startswith(".") or p.suffix.lower() not in IMAGE_EXTS:
                continue
            if not e.is_file() or not p.resolve().is_relative_to(root):
                continue
            width = height = 0
            try:
                with Image.open(p) as im:
                    width, height = im.size
            except Exception:  # noqa: BLE001 - unreadable images are listed without size
                pass
            stem = p.stem.casefold()
            rank = _PREFERRED_STEMS.index(stem) if stem in _PREFERRED_STEMS else len(_PREFERRED_STEMS)
            out.append(
                {
                    "path": source_rel_in(source, p),
                    "name": p.name,
                    "folder": folder,
                    "size": e.stat().st_size,
                    "width": width,
                    "height": height,
                    "_rank": rank,
                }
            )
    out.sort(key=lambda x: (x["_rank"], natural_key(x["path"])))
    for x in out:
        x["preferred"] = x.pop("_rank") < len(_PREFERRED_STEMS)
    return out


# ------------------------------------------------------------------ pictures facet


def _ref(pic_hash: str, pic_type: int, description: str) -> dict[str, Any]:
    return {"hash": pic_hash, "type": pic_type, "description": description}


def _picture_change(
    track: Track,
    action: PictureAction,
    pic_hash: str | None,
    pic_type: int,
    description: str,
) -> overlay.TrackChange | None:
    cur = copy.deepcopy(track.current_pictures)
    if action == "set_front":
        others = [r for r in cur if r.get("type") != T.FRONT_COVER]
        new = [_ref(pic_hash, T.FRONT_COVER, description), *others]  # type: ignore[arg-type]
    elif action == "add":
        exists = any(r["hash"] == pic_hash and r.get("type") == pic_type for r in cur)
        new = cur if exists else [*cur, _ref(pic_hash, pic_type, description)]  # type: ignore[arg-type]
    elif action == "remove":
        new = [r for r in cur if r["hash"] != pic_hash]
    elif action == "remove_front":
        new = [r for r in cur if r.get("type") != T.FRONT_COVER]
    else:
        new = []
    if new == cur:
        return None
    return overlay.TrackChange(track.id, {"pictures": cur}, {"pictures": new})  # type: ignore[arg-type]


def _check_picture_action(session: Session, action: str, pic_hash: str | None) -> None:
    if action in ("set_front", "add") and (not pic_hash or session.get(Picture, pic_hash) is None):
        raise CoverError(Msg("cover.unknown_picture"))
    if action == "remove" and not pic_hash:
        raise CoverError(Msg("cover.hash_required"))


_NAMES = {
    "set_front": "label.pic_set_front",
    "add": "label.pic_add",
    "remove": "label.pic_remove",
    "remove_front": "label.pic_remove_front",
    "remove_all": "label.pic_remove_all",
}


@dataclass
class PictureOp:
    action: PictureAction
    hash: str | None = None
    pic_type: int = T.FRONT_COVER
    description: str = ""


@overlay.locked
def edit_pictures(
    session: Session,
    ws: Workspace,
    track_ids: list[int],
    action: PictureAction,
    pic_hash: str | None = None,
    pic_type: int = T.FRONT_COVER,
    description: str = "",
    label: str | None = None,
) -> Changeset | None:
    """Apply a picture action to the tracks as ONE changeset (``pictures`` facet)."""
    _check_picture_action(session, action, pic_hash)
    changes = [
        c
        for track in overlay.load_tracks(session, ws, track_ids)
        if (c := _picture_change(track, action, pic_hash, pic_type, description))
    ]
    return overlay.record_changeset(session, ws, label or Msg(_NAMES[action]), changes, kind="pictures")


@overlay.locked
def edit_combined(
    session: Session,
    ws: Workspace,
    tag_items: list[tuple[int, list[overlay.TagOp]]],
    picture_items: list[tuple[int, PictureOp]],
    label: str | None = None,
) -> Changeset | None:
    """Per-track tag ops AND per-track picture ops as ONE changeset (one undo step)."""
    if not tag_items and not picture_items:
        raise overlay.OverlayError(Msg("overlay.no_ops"))
    for _, pop in picture_items:
        _check_picture_action(session, pop.action, pop.hash)
    merged: dict[int, overlay.TrackChange] = {}
    for c in overlay.tag_changes(session, ws, tag_items):
        merged[c.track_id] = c
    pic_by_track: dict[int, PictureOp] = {}
    for tid, pop in picture_items:
        pic_by_track[tid] = pop  # last wins
    for track in overlay.load_tracks(session, ws, list(pic_by_track)):
        pop = pic_by_track[track.id]  # type: ignore[index]
        c = _picture_change(track, pop.action, pop.hash, pop.pic_type, pop.description)
        if c is None:
            continue
        prev = merged.get(c.track_id)
        if prev is None:
            merged[c.track_id] = c
        else:
            prev.before.update(c.before)
            prev.after.update(c.after)
    kind = "pictures" if not tag_items else "edit"
    return overlay.record_changeset(
        session, ws, label or Msg("label.edit_cells"), list(merged.values()), kind=kind
    )


def expand_to_albums(session: Session, ws: Workspace, track_ids: list[int]) -> list[int]:
    """All track ids of the albums the given tracks belong to (album order, then position)."""
    album_ids = {t.album_id for t in overlay.load_tracks(session, ws, track_ids)}
    if not album_ids:
        return []
    rows = session.exec(
        select(Track.id)
        .where(Track.workspace_id == ws.id, col(Track.album_id).in_(album_ids))
        .order_by(col(Track.album_id), col(Track.position))
    ).all()
    return [i for i in rows if i is not None]


# ------------------------------------------------------------------ crop to square (DESIGN 17.7)

MIN_CROP = 16
JPEG_QUALITY = 95


@dataclass
class CropBox:
    x: int
    y: int
    size: int


def crop_square(data: bytes, box: CropBox | None, resize: int | None = None) -> bytes:
    """Crop a JPEG/PNG to a square and optionally scale that square down to ``resize`` px per side.

    ``box`` None = the largest centred square. The result keeps the format of the input (JPEG at
    quality 95, PNG lossless). The input is never modified: this returns new bytes."""
    try:
        with Image.open(io.BytesIO(data)) as im0:
            fmt = im0.format or ""
            im = ImageOps.exif_transpose(im0)
            im.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise CoverError(Msg("cover.invalid")) from exc
    if fmt not in _FORMATS:
        raise CoverError(Msg("cover.format"))
    w, h = im.size
    if box is None:
        side = min(w, h)
        box = CropBox((w - side) // 2, (h - side) // 2, side)
    if box.size < MIN_CROP or box.x < 0 or box.y < 0 or box.x + box.size > w or box.y + box.size > h:
        raise CoverError(Msg("cover.crop_invalid"))
    if resize is not None and not MIN_CROP <= resize <= box.size:
        raise CoverError(Msg("cover.crop_invalid"))
    out = im.crop((box.x, box.y, box.x + box.size, box.y + box.size))
    if resize is not None and resize != box.size:
        out = out.resize((resize, resize), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    if fmt == "JPEG":
        out.convert("RGB").save(buf, "JPEG", quality=JPEG_QUALITY, optimize=True)
    else:
        out.save(buf, "PNG", optimize=True)
    return buf.getvalue()


@overlay.locked
def crop_pictures(
    session: Session,
    ws: Workspace,
    pictures_dir: Path,
    track_ids: list[int],
    pic_hash: str | None,
    box: CropBox | None,
    resize: int | None = None,
) -> tuple[Changeset | None, Picture | None]:
    """Crop the cover of the tracks to a square, as ONE changeset (``pictures`` facet).

    The picture to crop is ``pic_hash`` or, when None, each track's front cover. The cropped image
    is a new blob (the original stays in the store and in the file); on each track every reference
    to the original picture is replaced by one to the new picture, same type and description.
    Returns the changeset and the new picture (the last one made; ``None`` when nothing changed)."""
    tracks = overlay.load_tracks(session, ws, track_ids)
    made: dict[str, Picture] = {}
    changes: list[overlay.TrackChange] = []
    last: Picture | None = None
    for track in tracks:
        target = pic_hash
        if target is None:
            for r in track.current_pictures:
                if r.get("type", T.FRONT_COVER) == T.FRONT_COVER:
                    target = r["hash"]
                    break
            else:
                target = track.current_pictures[0]["hash"] if track.current_pictures else None
        if target is None:
            continue
        cur = copy.deepcopy(track.current_pictures)
        if not any(r["hash"] == target for r in cur):
            continue
        if target not in made:
            src = session.get(Picture, target)
            blob = pictures_dir / f"{src.hash}.{src.ext}" if src else None
            if src is None or blob is None or not blob.is_file():
                raise CoverError(Msg("cover.unknown_picture"))
            made[target] = ingest_image(session, pictures_dir, crop_square(blob.read_bytes(), box, resize))
        new_pic = made[target]
        if new_pic.hash == target:
            continue
        last = new_pic
        new = [{**r, "hash": new_pic.hash} if r["hash"] == target else r for r in cur]
        changes.append(overlay.TrackChange(track.id, {"pictures": cur}, {"pictures": new}))  # type: ignore[arg-type]
    if not changes:
        raise CoverError(Msg("cover.no_front"))
    cs = overlay.record_changeset(session, ws, Msg("label.pic_crop"), changes, kind="pictures")
    return cs, last
