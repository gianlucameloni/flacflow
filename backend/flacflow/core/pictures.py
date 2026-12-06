"""Thumbnail generation (cached under <config>/thumbs)."""

from __future__ import annotations

import hashlib
import os
import uuid
from pathlib import Path

from PIL import Image, ImageOps

ALLOWED_SIZES = (64, 128, 256, 512)


def clamp_size(size: int) -> int:
    return min(ALLOWED_SIZES, key=lambda s: abs(s - size)) if size else 128


def thumbnail(src: Path, thumbs_dir: Path, size: int, key: str | None = None) -> Path:
    thumbs_dir.mkdir(parents=True, exist_ok=True)
    key = key or hashlib.sha256(f"{src}:{src.stat().st_mtime_ns}".encode()).hexdigest()
    dest = thumbs_dir / f"{key}_{size}.jpg"
    if dest.exists():
        return dest
    # unique temp name + atomic replace: concurrent requests for the same thumbnail never
    # write to (or read) the same half-written file
    tmp = thumbs_dir / f".{key}_{size}.{uuid.uuid4().hex}.tmp"
    try:
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im)
            im.thumbnail((size, size))
            im.convert("RGB").save(tmp, "JPEG", quality=85)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return dest
