"""Verified additions and protected replacements from an open purchase."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import unicodedata
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from ..db.models import Album, LibraryAlbum, LibraryFolder, LibraryTrack, Picture, Track, Workspace
from ..i18n import fail
from ..settings import Settings
from . import activity, purchase_compare, sources
from .export import destinations as dst
from .export import flac_writer, verify
from .export.images import CoverOptions, prepare
from .export.lossy_copy import write_lossy_copy
from .export.publication import publish, recovery_write
from .history import file_sha256
from .library import Access
from .library_media import file_signature


@dataclass
class Addition:
    source: Path
    dest: Path
    track: Track | None
    status: str
    signature: str


def _key(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def plan(session: Session, cfg: Settings, ws: Workspace, album: Album, other_id: int,
         pairs: dict[int, int | None], comparison: str) -> tuple[dict[str, Any], list[Addition]]:
    data = purchase_compare.compare(session, cfg, album, other_id)
    other = session.get(LibraryAlbum, other_id)
    folder = session.get(LibraryFolder, other.folder_id) if other else None
    if (not other or not folder or folder.kind != "export" or not data["available"]
            or data["token"] != comparison or data["identity"] == "different"):
        raise fail(409, "purchase.stale")
    access = Access(cfg)
    root = access.indexed_root(folder)
    target = Path(other.folder)
    if (not root or not access.directory(root, target) or access.kind(target) != "export"
            or target.resolve() != target or dst.Guard(cfg).dir_problem(target)
            or sources.zip_problem(cfg, ws) or sources.mount_problems(cfg, ws)):
        raise fail(409, "purchase.stale")
    rows = list(session.exec(select(Track).where(Track.album_id == album.id)))
    local = list(session.exec(select(LibraryTrack).where(LibraryTrack.album_id == other_id)))
    chosen = [v for v in pairs.values() if v is not None]
    if (set(pairs) != {t.id for t in rows} or len(set(chosen)) != len(chosen)
            or not set(chosen) <= {t.id for t in local} or not chosen):
        raise fail(409, "purchase.stale")
    occupied = {_key(p.name) for p in target.iterdir()}
    additions: list[Addition] = []

    def add(src: Path, track: Track | None, status: str) -> None:
        name = Path(track.rel_path).with_suffix(".flac").name if track and track.staged_path else src.name
        key = _key(name)
        if key in occupied and status == "new":
            status = "conflict"
        if src.is_symlink() or not src.is_file() or src.name.startswith("."):
            raise fail(409, "purchase.stale")
        occupied.add(key)
        additions.append(Addition(src, target / name, track, status, file_signature(src.stat())))

    dirs = set()
    for tr in rows:
        path = sources.resolve_source(cfg, tr.rel_path)
        dirs.add(path.parent)
        state = "paired" if pairs[tr.id] is not None else "new"
        ext = path.suffix.lower()
        if tr.staged_path and (tr.conversion or {}).get("original_sha256") != file_sha256(
                sources.resolve_original(cfg, tr.rel_path)):
            raise fail(409, "purchase.stale")
        if state == "new" and (ext not in {".flac", ".mp3", ".m4a", ".opus", ".ogg"}
                               or any(Path(t.path).suffix.lower() != ext for t in local)):
            state = "unsupported"
        add(path, tr, state)
    for directory in sorted(dirs):
        for name in purchase_compare._extras({directory}):
            add(directory / name, None, "new")
    files = [dict(index=i, name=a.dest.name, status=a.status, audio=a.track is not None,
                  size=a.source.stat().st_size) for i, a in enumerate(additions)]
    token = hashlib.sha256(json.dumps([comparison, pairs, str(target), files,
                                       [a.signature for a in additions]], sort_keys=True).encode()).hexdigest()
    return dict(token=token, target=str(target), files=files), additions


def pictures(session: Session, cfg: Settings, track: Track) -> list[flac_writer.PictureSpec]:
    result = []
    for item in track.current_pictures:
        pic = session.get(Picture, item["hash"])
        if not pic:
            raise fail(409, "purchase.stale")
        raw = (cfg.pictures_dir / f"{pic.hash}.{pic.ext}").read_bytes()
        if hashlib.sha256(raw).hexdigest() != pic.hash:
            raise fail(409, "purchase.stale")
        result.append(flac_writer.PictureSpec(raw, pic.mime, item["type"], item.get("description", "")))
    return result


def write(session: Session, cfg: Settings, item: Addition, batch: str) -> None:
    src, dest = item.source, item.dest
    if (item.status != "new" or os.path.lexists(dest) or not activity._path(cfg, dest)
            or file_signature(src.lstat()) != item.signature):
        raise fail(409, "purchase.stale")
    tmp = flac_writer.tmp_path_for(dest)
    try:
        if item.track:
            pics = pictures(session, cfg, item.track)
            tags = item.track.current_tags
            opts = CoverOptions("source")
            if item.track.lossy:
                codec = item.track.codec or ""
                front = next((p for p in pics if p.pic_type == 3), pics[0] if pics else None)
                cover = prepare(front.data, front.mime, opts) if front else None
                write_lossy_copy(src, tmp, tags, cover, codec)
                ok = verify.verify_lossy_copy(src, tmp, tags, cover, codec)[0]
            else:
                flac_writer.write_flac(src, tmp, tags, pics, opts)
                ok = verify.verify_flac(src, tmp, tags, pics, opts)[0]
            if not ok:
                raise fail(409, "purchase.verify")
        else:
            activity._copy(src, tmp, file_sha256(src))
        if file_signature(src.lstat()) != item.signature:
            raise fail(409, "purchase.stale")
        engine = session.get_bind()
        with activity.record(engine, cfg, batch, "addition", None, dest, file_sha256(tmp)):
            guard = recovery_write.set(True)
            try:
                publish(tmp, dest)
            finally:
                recovery_write.reset(guard)
    finally:
        tmp.unlink(missing_ok=True)


def apply(session: Session, cfg: Settings, items: list[Addition], selected: list[int]) -> str:
    if (not selected or len(selected) != len(set(selected)) or any(
            i < 0 or i >= len(items) or items[i].status != "new" for i in selected)):
        raise fail(409, "purchase.stale")
    if shutil.disk_usage(items[0].dest.parent).free < sum(items[i].source.stat().st_size for i in selected):
        raise fail(409, "purchase.verify")
    batch = "add-" + uuid.uuid4().hex
    for i in selected:
        write(session, cfg, items[i], batch)
    return batch


def replacement_plan(session: Session, cfg: Settings, ws: Workspace, album: Album, other_id: int,
                     pairs: dict[int, int | None], comparison: str, audio: bool, tags: bool, cover: bool,
                     keep_tags: frozenset[str] = frozenset(),
                     ) -> tuple[dict[str, Any], list[tuple[Addition, Path, Path]]]:
    from . import tags as metadata

    base, items = plan(session, cfg, ws, album, other_id, pairs, comparison)
    local = {t.id: t for t in session.exec(select(LibraryTrack).where(LibraryTrack.album_id == other_id))}
    changes = []
    files = []
    seen = set()
    for item in items:
        tr = item.track
        changed_keys: list[str] = []
        if tr:
            match = local.get(pairs.get(tr.id))
            if not match or tr.lossy or item.source.suffix.lower() != ".flac":
                continue
            old = Path(match.path)
            if old.suffix.lower() not in {".flac", ".mp3"} or (old.suffix.lower() == ".mp3" and not audio):
                continue
            if not (audio or tags or cover):
                continue
            dest = old if old.suffix.lower() == ".flac" else old.with_suffix(".flac")
            if dest != old and any(_key(p.name) == _key(dest.name) for p in dest.parent.iterdir()):
                continue
            current, _ = _current(old)
            if tags:
                changed_keys = sorted(k for k, v in metadata.writable(tr.current_tags).items()
                                      if current.get(k) != v and k not in keep_tags)
        elif item.status == "conflict" and item.dest.is_file():
            old = dest = item.dest
        else:
            continue
        if not activity._path(cfg, old) or not activity._path(cfg, dest) or dest in seen:
            continue
        seen.add(dest)
        files.append(dict(index=len(changes), name=str(old), target=str(dest), size=old.stat().st_size,
                          source=item.source.name, audio=bool(tr), keys=changed_keys, signature=file_signature(old.stat())))
        changes.append((item, old, dest))
    days = activity.retention(session)
    token = hashlib.sha256(json.dumps([base["token"], files, audio, tags, cover, days, sorted(keep_tags)], sort_keys=True).encode()).hexdigest()
    return dict(token=token, files=files, days=days, free=shutil.disk_usage(cfg.config).free), changes


def _current(path: Path):
    from . import lossy
    from . import tags as metadata

    if path.suffix.lower() == ".mp3":
        _, tags, pics = lossy.read_lossy(path)
    else:
        info = metadata.read_flac(path)
        tags, pics = info.tags, info.pictures
    return tags, [flac_writer.PictureSpec(p.data, p.mime, p.pic_type, p.description) for p in pics]


def replace_selected(session: Session, cfg: Settings, preview: dict, changes: list[tuple[Addition, Path, Path]],
                     selected: list[int], audio: bool, tags: bool, cover: bool,
                     keep_tags: frozenset[str] = frozenset()) -> str:
    if (not selected or len(selected) != len(set(selected)) or any(i < 0 or i >= len(changes) for i in selected)
            or sum(preview["files"][i]["size"] for i in selected) > preview["free"]):
        raise fail(409, "purchase.verify")
    batch = "replace-" + uuid.uuid4().hex
    for i in selected:
        item, old, dest = changes[i]
        signature = preview["files"][i]["signature"]
        if file_signature(old.lstat()) != signature or (old != dest and os.path.lexists(dest)):
            raise fail(409, "purchase.stale")
        tmp = flac_writer.tmp_path_for(dest)
        try:
            if item.track:
                current, images = _current(old)
                src = item.source if audio else old
                values = current.copy()
                if tags:
                    values.update({k: v for k, v in item.track.current_tags.items() if k not in keep_tags})
                if cover:
                    images = pictures(session, cfg, item.track)
                opts = CoverOptions("source")
                flac_writer.write_flac(src, tmp, values, images, opts)
                if not verify.verify_flac(src, tmp, values, images, opts)[0]:
                    raise fail(409, "purchase.verify")
            else:
                activity._copy(item.source, tmp, file_sha256(item.source))
            if file_signature(item.source.lstat()) != item.signature:
                raise fail(409, "purchase.stale")
            with activity.record(session.get_bind(), cfg, batch, "replace", old, dest, file_sha256(tmp)):
                if file_signature(old.lstat()) != signature:
                    raise fail(409, "purchase.stale")
                if old == dest:
                    os.replace(tmp, dest)
                else:
                    guard = recovery_write.set(True)
                    try:
                        publish(tmp, dest)
                    finally:
                        recovery_write.reset(guard)
                    if file_signature(old.lstat()) != signature:
                        raise fail(409, "purchase.stale")
                    old.unlink()
        finally:
            tmp.unlink(missing_ok=True)
    return batch
