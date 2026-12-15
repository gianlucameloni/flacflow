"""Extra files next to a FLAC album (DESIGN 13.7) and the provenance manifest (DESIGN 13.8).

``collect`` finds the files to copy in the album's source folder (and the disc subfolders its
tracks live in); ``dest_name`` sanitizes a file name like the template does for the tracks.
``build_manifest`` renders ``flacflow.json``.
"""

from __future__ import annotations

import json
import os
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from ...db.models import Album, Track
from ...i18n import Msg
from ...settings import Settings
from .. import sources
from ..paths import UnsafePathError
from ..scan import natural_key
from ..template import SanitizeConfig, sanitize_segment

MAX_EXTRAS_PER_ALBUM = 300
MANIFEST_FORMAT = "flacflow-manifest"
MANIFEST_VERSION = 1


@dataclass
class SourceExtra:
    sub: str  # POSIX path relative to the album folder ("booklet.pdf", "CD1/cover.png")
    src: Path | None
    src_rel: str  # identity (plain relative path, or ``zip!inner``)
    size: int
    mtime_ns: int
    notes: dict[str, str] | None = None


def album_dirs(settings: Settings, album: Album, tracks: Iterable[Track]) -> tuple[Path | None, list[Path]]:
    """``(album folder, folders to look into)``: the album folder itself plus every folder below
    it that holds one of the album's tracks (disc subfolders)."""
    try:
        base = sources.resolve_source(settings, album.folder_rel).resolve()
    except (UnsafePathError, OSError):
        return None, []
    dirs = {base}
    for t in tracks:
        try:
            # a converted source lives in staging: its extras sit next to the original file
            where = sources.resolve_original if t.src_format else sources.resolve_source
            parent = where(settings, t.rel_path).parent
        except (UnsafePathError, OSError):
            continue
        if parent != base and parent.is_relative_to(base):
            dirs.add(parent)
    return base, sorted(dirs, key=lambda p: natural_key(str(p)))


def collect(
    settings: Settings,
    album: Album,
    tracks: Iterable[Track],
    exts: set[str],
    skip: Iterable[Path] = (),
) -> tuple[list[SourceExtra], list[str]]:
    """The files of the wanted types in the album's source folders, in a stable order.

    Hidden files, links and the files in ``skip`` (the image already used as the folder cover)
    are left out. At most ``MAX_EXTRAS_PER_ALBUM`` files; more is reported as a warning."""
    if not exts:
        return [], []
    base, dirs = album_dirs(settings, album, tracks)
    if base is None:
        return [], []
    skipped = {p.resolve() for p in skip}
    out: list[SourceExtra] = []
    warnings: list[str] = []
    for d in dirs:
        try:
            entries = sorted(os.scandir(d), key=lambda e: natural_key(e.name))
        except OSError:
            continue
        for e in entries:
            if e.name.startswith("."):
                continue
            try:
                if not e.is_file(follow_symlinks=False):
                    continue
                if os.path.splitext(e.name)[1].lower() not in exts:
                    continue
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            p = Path(e.path)
            if p.resolve() in skipped:
                continue
            if len(out) >= MAX_EXTRAS_PER_ALBUM:
                warnings.append(Msg("extras.too_many", max=MAX_EXTRAS_PER_ALBUM))
                return out, warnings
            sub = p.relative_to(base).as_posix()
            out.append(SourceExtra(sub, p, sources.source_rel(settings, p), st.st_size, st.st_mtime_ns))
    out.sort(key=lambda x: natural_key(x.sub))
    return out, warnings


def dest_name(sub: str, cfg: SanitizeConfig) -> tuple[str, str | None]:
    """``(sanitized relative destination path, error)``. Every component goes through the same
    sanitization as the template segments, in NFC; the extension survives truncation."""
    parts = [unicodedata.normalize("NFC", p) for p in sub.split("/")]
    out: list[str] = []
    for i, part in enumerate(parts):
        if i < len(parts) - 1:
            seg = sanitize_segment(part, cfg)
        else:
            stem, ext = os.path.splitext(part)
            ext = sanitize_segment(ext, cfg) if ext else ""
            room = replace(cfg, max_bytes=max(1, cfg.max_bytes - len(ext.encode())))
            seg = sanitize_segment(stem, room) + ext
        if not seg or seg in (".", ".."):
            return "", Msg("extras.bad_name", name=sub)
        out.append(seg)
    return "/".join(out), None


# ------------------------------------------------------------------ manifest


def build_manifest(
    *,
    flacflow_version: str,
    exported_at: str,
    provider: str | None,
    source: dict[str, Any],
    profile: str,
    album: dict[str, Any],
    files: list[dict[str, Any]],
    rules: list[dict[str, str]],
) -> bytes:
    """``flacflow.json`` as bytes: fixed key order, files sorted by path, UTF-8, indented."""
    doc: dict[str, Any] = {
        "format": MANIFEST_FORMAT,
        "version": MANIFEST_VERSION,
        "flacflow_version": flacflow_version,
        "exported_at": exported_at,
        "provider": provider,
        "source": source,
        "profile": profile,
        "album": album,
        "files": [
            {k: f[k] for k in ("path", "kind", "size", "sha256", "audio_md5", "liner_notes") if k in f}
            for f in sorted(files, key=lambda f: (f["path"].casefold(), f["path"]))
        ],
    }
    if rules:
        doc["rules_applied"] = rules
    return (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
