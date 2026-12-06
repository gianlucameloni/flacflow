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
from .images import CoverOptions, prepare

TMP_MARK = ".flacflow-tmp-"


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
    return dest.with_name(f".{dest.name}{TMP_MARK}{uuid.uuid4().hex[:12]}")


def _padding(info) -> int:  # noqa: ANN001
    return 4096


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
        f = FLAC(tmp)
        f.clear_pictures()
        if f.tags is None:
            f.add_tags()
        del f.tags[:]
        for key, values in tags.items():
            for v in values:
                f.tags.append((key, v))
        for spec in pictures:
            is_front = spec.pic_type == T.FRONT_COVER
            prepared = prepare(
                spec.data,
                spec.mime,
                cover if is_front else CoverOptions("source"),
                spec.cache_key,
            )
            pic = Picture()
            pic.type = spec.pic_type
            pic.mime = prepared.mime
            pic.desc = spec.description
            pic.data = prepared.data
            pic.width, pic.height, pic.depth = prepared.width, prepared.height, prepared.depth
            f.add_picture(pic)
        f.save(padding=_padding)
        if check_cancel:
            check_cancel()
        os.replace(tmp, dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    finally:
        if unregister_tmp:
            unregister_tmp(tmp)
