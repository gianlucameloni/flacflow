"""Plan additions from an open purchase, with exclusively created outputs."""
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
from .export.images import CoverOptions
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
        key = _key(src.name)
        if key in occupied and status == "new":
            status = "conflict"
        if src.is_symlink() or not src.is_file() or src.name.startswith("."):
            raise fail(409, "purchase.stale")
        occupied.add(key)
        additions.append(Addition(src, target / src.name, track, status, file_signature(src.stat())))

    dirs = set()
    for tr in rows:
        path = sources.resolve_source(cfg, tr.rel_path)
        dirs.add(path.parent)
        state = "paired" if pairs[tr.id] is not None else "new"
        if state == "new" and (path.suffix.lower() != ".flac" or tr.staged_path or tr.lossy
                               or any(Path(t.path).suffix.lower() != ".flac" for t in local)):
            state = "unsupported"
        add(path, tr, state)
    for directory in sorted(dirs):
        for name in purchase_compare._extras({directory}):
            add(directory / name, None, "new")
    files = [dict(index=i, name=a.source.name, status=a.status, audio=a.track is not None,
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
            flac_writer.write_flac(src, tmp, tags, pics, opts)
            if not verify.verify_flac(src, tmp, tags, pics, opts)[0]:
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
