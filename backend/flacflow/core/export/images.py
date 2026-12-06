"""Cover preparation for export (Pillow): resize to a maximum side, never upscale."""

from __future__ import annotations

import io
import threading
from dataclasses import dataclass

from PIL import Image, ImageOps

from ..tags import MIME_EXT


@dataclass(frozen=True)
class CoverOptions:
    mode: str = "source"  # source | max
    max_px: int = 1000
    jpeg_quality: int = 90

    def key(self) -> tuple[str, int, int]:
        return (self.mode, self.max_px, self.jpeg_quality)


@dataclass(frozen=True)
class PreparedImage:
    data: bytes
    mime: str
    width: int
    height: int
    depth: int = 24


_cache: dict[tuple[str, tuple[str, int, int]], PreparedImage] = {}
_cache_lock = threading.Lock()


def _depth(im: Image.Image) -> int:
    return {"1": 1, "L": 8, "P": 8, "RGB": 24, "RGBA": 32, "CMYK": 32}.get(im.mode, 24)


def _to_jpeg(im: Image.Image, quality: int) -> bytes:
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[-1])
        im = bg
    elif im.mode != "RGB":
        im = im.convert("RGB")
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality, optimize=True)
    return buf.getvalue()


def prepare(data: bytes, mime: str, opts: CoverOptions, cache_key: str | None = None) -> PreparedImage:
    """Return the image to embed. ``source`` keeps the bytes; ``max`` shrinks (never enlarges)
    pictures whose longest side exceeds ``max_px`` and re-encodes them as JPEG."""
    ck = (cache_key, opts.key()) if cache_key else None
    if ck is not None:
        with _cache_lock:
            hit = _cache.get(ck)
        if hit is not None:
            return hit
    with Image.open(io.BytesIO(data)) as im:
        im.load()
        w, h = im.size
        if opts.mode == "max" and max(w, h) > opts.max_px:
            im = ImageOps.exif_transpose(im)
            im.thumbnail((opts.max_px, opts.max_px), Image.Resampling.LANCZOS)
            out = PreparedImage(_to_jpeg(im, opts.jpeg_quality), "image/jpeg", *im.size, depth=24)
        else:
            out = PreparedImage(data, mime or "image/jpeg", w, h, _depth(im))
    if ck is not None:
        with _cache_lock:
            if len(_cache) > 64:
                _cache.clear()
            _cache[ck] = out
    return out


def prepare_cover_jpg(data: bytes, mime: str, opts: CoverOptions) -> bytes:
    """Bytes for a ``cover.jpg`` file: always a JPEG (re-encoded when the source is not one)."""
    img = prepare(data, mime, opts)
    if img.mime in ("image/jpeg", "image/jpg"):
        return img.data
    with Image.open(io.BytesIO(img.data)) as im:
        im.load()
        return _to_jpeg(im, opts.jpeg_quality)


def ext_for(mime: str) -> str:
    return MIME_EXT.get(mime.lower(), "bin")
