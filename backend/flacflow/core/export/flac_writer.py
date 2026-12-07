"""FLAC export: copy the source, rewrite metadata/pictures from the overlay, atomic rename.

Audio frames are never touched: only metadata blocks are rewritten (mutagen).
"""

from __future__ import annotations

import os
import shutil
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from mutagen.flac import FLAC, Picture

from .. import tags as T
from .images import CoverOptions, PreparedImage, prepare

TMP_MARK = ".fftmp-"  # temp files: ".fftmp-<32 hex><ext>" (fixed, short: long names must still fit)
LEGACY_TMP_MARK = ".flacflow-tmp-"  # older pattern ".<name>.flacflow-tmp-<12 hex>": still purged


class Cancelled(Exception):
    pass


@dataclass
class PictureSpec:
    data: bytes
    mime: str
    pic_type: int
    description: str
    cache_key: str | None = None


def tmp_path_for(dest: Path) -> Path:
    """Temp file next to ``dest`` (same filesystem -> atomic rename) with a fixed-length name, so
    a destination name close to the 255-byte limit still works."""
    ext = dest.suffix if len(dest.suffix.encode()) <= 8 else ""
    return dest.with_name(f"{TMP_MARK}{uuid.uuid4().hex}{ext}")


def prepare_pictures(
    pictures: list[PictureSpec], cover: CoverOptions
) -> list[tuple[PictureSpec, PreparedImage]]:
    """The pictures as they are embedded (only the front cover goes through the cover options)."""
    return [
        (
            spec,
            prepare(
                spec.data,
                spec.mime,
                cover if spec.pic_type == T.FRONT_COVER else CoverOptions("source"),
                spec.cache_key,
            ),
        )
        for spec in pictures
    ]


def _padding(info) -> int:  # noqa: ANN001
    return 4096


def rewrite_metadata(
    path: Path, tags: T.Tags, pictures: list[PictureSpec], cover: CoverOptions
) -> None:
    """Replace the Vorbis comments and pictures of a FLAC file in place (audio frames untouched);
    source ID3v2/ID3v1 are dropped."""
    f = FLAC(path)
    f.clear_pictures()
    if f.tags is None:
        f.add_tags()
    del f.tags[:]
    for key, values in tags.items():
        for v in values:
            f.tags.append((key, v))
    for spec, prepared in prepare_pictures(pictures, cover):
        pic = Picture()
        pic.type = spec.pic_type
        pic.mime = prepared.mime
        pic.desc = spec.description
        pic.data = prepared.data
        pic.width, pic.height, pic.depth = prepared.width, prepared.height, prepared.depth
        f.add_picture(pic)
    f.save(padding=_padding, deleteid3=True)  # also drops source ID3v2/ID3v1


def write_flac(
    src: Path,
    dest: Path,
    tags: T.Tags,
    pictures: list[PictureSpec],
    cover: CoverOptions,
    *,
    register_tmp: Callable[[Path], None] | None = None,
    unregister_tmp: Callable[[Path], None] | None = None,
    check_cancel: Callable[[], None] | None = None,
) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = tmp_path_for(dest)
    if register_tmp:
        register_tmp(tmp)
    try:
        shutil.copyfile(src, tmp)
        if check_cancel:
            check_cancel()
        rewrite_metadata(tmp, tags, pictures, cover)
        if check_cancel:
            check_cancel()
        os.replace(tmp, dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    finally:
        if unregister_tmp:
            unregister_tmp(tmp)
