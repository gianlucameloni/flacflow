"""Read-only projection of the artwork and relative paths a portable target receives."""
from __future__ import annotations

import hashlib
import io
import re
from collections import Counter
from pathlib import Path
from typing import Any

from PIL import Image
from sqlmodel import Session

from ...db.models import Album, Picture, Track
from ...i18n import LocalizedValueError, Msg
from ...settings import Settings
from .. import sources, tags
from ..covers import MAX_IMAGE_BYTES
from .images import CoverOptions, prepare, prepare_cover_jpg
from .profiles import DestinationConfig, UsbTarget

_RESERVED = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", re.IGNORECASE)
IMAGE_ERRORS = (OSError, ValueError, SyntaxError, Image.DecompressionBombError)


def read_image(path: Path, expected_hash: str | None = None) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise LocalizedValueError(Msg("cover.too_large"))
    if expected_hash is not None and hashlib.sha256(data).hexdigest() != expected_hash:
        raise LocalizedValueError(Msg("plan.usb_invalid"))
    return data


def path_issues(path: str, target: UsbTarget) -> list[Msg]:
    issues = []
    parts = path.split("/")
    length = len(path.encode("utf-8"))
    if length > target.path_bytes:
        issues.append(Msg("plan.usb_path", length=length, limit=target.path_bytes))
    if len(parts) - 1 > target.depth:
        issues.append(Msg("plan.usb_depth", depth=len(parts) - 1, limit=target.depth))
    if any(_RESERVED.fullmatch(p) or p.endswith((" ", ".")) for p in parts):
        issues.append(Msg("plan.usb_name"))
    return issues


class TargetPreview:
    """Reuse the actual encoders, retaining only dimensions and digests for repeated artwork."""

    def __init__(self, session: Session, settings: Settings):
        self.session = session
        self.settings = settings
        self.cache: dict[tuple[str, CoverOptions, bool], dict[str, Any]] = {}
        self.counts: Counter[tuple[str, str]] = Counter()
        self.examples: dict[tuple[str, str], tuple[str, Msg]] = {}

    def record(self, destination: str, path: str, issues: list[Msg]) -> None:
        for issue in issues:
            key = (destination, issue.code)
            self.counts[key] += 1
            self.examples.setdefault(key, (path, issue))

    def warnings(self, labels: dict[str, str]) -> list[Msg]:
        result = []
        for key, n in self.counts.items():
            path, issue = self.examples[key]
            result.append(Msg("plan.usb_summary", label=labels[key[0]], n=n, path=path, issue=issue))
        return result

    def _project(self, key: str, opts: CoverOptions, *, sidecar: bool, fallback: bool = False) -> dict[str, Any]:
        cache_key = (("file:" if fallback else "") + key, opts, sidecar)
        if cache_key in self.cache:
            return self.cache[cache_key]
        if fallback:
            path = sources.resolve_source(self.settings, key)
            data = read_image(path)
            mime = "image/jpeg"
        else:
            pic = self.session.get(Picture, key)
            if pic is None:
                raise LocalizedValueError(Msg("plan.usb_invalid"))
            data = read_image(self.settings.pictures_dir / f"{pic.hash}.{pic.ext}", key)
            mime = pic.mime
        if sidecar:
            output = prepare_cover_jpg(data, mime, opts)
        else:
            output = prepare(data, mime, opts, key).data
        with Image.open(io.BytesIO(output)) as image:
            image.load()
            info = {"width": image.width, "height": image.height, "bytes": len(output),
                    "sha256": hashlib.sha256(output).hexdigest()}
            if not sidecar and (image.format != "JPEG" or image.mode != "RGB" or image.info.get("progressive")
                                or max(image.size) > opts.max_px or len(output) > opts.max_kib * 1024):
                raise LocalizedValueError(Msg("plan.usb_invalid"))
        self.cache[cache_key] = info
        return info

    def embedded(self, track: Track, destination: str, cfg: DestinationConfig) -> tuple[dict[str, Any], list[Msg]]:
        refs = track.current_pictures
        # The FLAC writers retain all images. The other writers pick the front or the first.
        front = next((p for p in refs if p.get("type", 3) == tags.FRONT_COVER), refs[0] if refs else None)
        chosen = refs if destination in ("flac", "flac_lite") else [front] if front else []
        images = [self._project(r["hash"], cfg.embedded_options(), sidecar=False) for r in chosen]
        issues = []
        if not images:
            issues.append(Msg("plan.usb_missing"))
        elif len(images) > 1:
            issues.append(Msg("plan.usb_multiple", count=len(images), size=sum(i["bytes"] for i in images)))
        elif max(images[0]["width"], images[0]["height"]) < 100:
            issues.append(Msg("plan.usb_small"))
        return {"images": images, "verify": cfg.verify}, issues

    def folder(self, album: Album, tracks: list[Track], cfg: DestinationConfig) -> dict[str, Any] | None:
        opts = cfg.folder_options()
        for track in sorted(tracks, key=lambda t: t.position):
            refs = track.current_pictures
            if refs:
                front = next((p for p in refs if p.get("type", 3) == tags.FRONT_COVER), refs[0])
                return self._project(front["hash"], opts, sidecar=True)
        if album.cover_file:
            return self._project(album.cover_file, opts, sidecar=True, fallback=True)
        return None
