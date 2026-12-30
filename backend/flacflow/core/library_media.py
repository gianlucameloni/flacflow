"""Read library file headers and artwork without exporting or decoding audio."""

from __future__ import annotations

import base64
import contextlib
import io
import math
import os
import re
from pathlib import Path
from typing import Any

import mutagen
from mutagen.flac import FLAC, Picture
from mutagen.mp3 import BitrateMode
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from PIL import Image, ImageOps

from . import tags as T
from .convert import _mp4_covers
from .export.lossy_encoder import atoms_to_tags
from .external_ids import CATALOG_FIELDS, REGISTRY
from .library_metadata import read_tags
from .lossy import _id3_tags
from .publication import KEEP
from .replaygain import R128_KEYS, RG_KEYS
from .versions import normalized

HEADER_REVISION = 5
AUDIO_MIME = {
    ".flac": "audio/flac", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac",
    ".opus": "audio/ogg", ".ogg": "audio/ogg", ".oga": "audio/ogg", ".wav": "audio/wav",
    ".aiff": "audio/aiff", ".aif": "audio/aiff", ".dsf": "audio/dsf",
}
_MAX_IMAGE_BYTES = 16 * 1024**2
_MUSICBRAINZ = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_AUDIO_MD5 = re.compile(r"[0-9a-f]{32}")
_ALBUM_TAGS = {
    *REGISTRY, *CATALOG_FIELDS, *KEEP, "ORIGINALDATE",
    "ALBUM", "ALBUMARTIST", "DATE", "LABEL", "CATALOGNUMBER", "MEDIA", "EDITION", "RELEASECOUNTRY", "COMPILATION",
    "MUSICBRAINZ_ALBUMID", "MUSICBRAINZ_RELEASEGROUPID", "PROVIDER", "SOURCE", "DISCNUMBER",
}


def musicbrainz_id(value: str | None) -> str | None:
    key = normalized(value)
    return key if _MUSICBRAINZ.fullmatch(key) and key != "00000000-0000-0000-0000-000000000000" else None


def audio_key(md5: str | None, rate: int, depth: int, channels: int) -> str | None:
    key = (md5 or "").lower()
    if _AUDIO_MD5.fullmatch(key) and key != "0" * 32 and rate > 0 and depth > 0 and channels > 0:
        return f"{key}/{rate}/{depth}/{channels}"
    return None


def file_signature(info: os.stat_result) -> str:
    return f"{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}:{info.st_ctime_ns}"


# Saved signatures outlive mounts. FUSE shares such as Unraid's assign new device and inode
# numbers after a restart, and moving a file between disks also changes its ctime.
def same_version(saved: str, info: os.stat_result) -> bool:
    """Whether the file still has the saved size and modification time."""
    return saved.split(":")[2:4] == [str(info.st_size), str(info.st_mtime_ns)]


def same_content(saved: str, current: str) -> bool:
    """Whether a saved checksum still applies. Any write changes ctime, even if mtime is restored."""
    return saved.split(":")[2:] == current.split(":")[2:]


def _embedded_ogg(tags: Any) -> list[Picture]:
    out: list[Picture] = []
    for key, value in tags or []:
        if str(key).casefold() == "metadata_block_picture" and len(value) <= _MAX_IMAGE_BYTES * 2:
            try:
                out.append(Picture(base64.b64decode(value, validate=True)))
            except (ValueError, mutagen.MutagenError):
                continue
    return out


def _metadata(audio: Any, *, pictures: bool = False) -> tuple[T.Tags, str, bool, list[Picture]]:
    if isinstance(audio, MP4):
        tags = audio.tags or {}
        codec = "ALAC" if str(audio.info.codec).startswith("alac") else "AAC"
        return atoms_to_tags(tags), codec, bool(tags.get("covr")), _mp4_covers(audio) if pictures else []
    if isinstance(audio, (FLAC, OggOpus, OggVorbis)):
        pairs = [(str(k), str(v)) for k, v in (audio.tags or []) if str(k).casefold() != "metadata_block_picture"]
        if isinstance(audio, FLAC):
            return T.merge_duplicate_keys(pairs), "FLAC", bool(audio.pictures), audio.pictures if pictures else []
        embedded = any(str(k).casefold() == "metadata_block_picture" for k, _ in (audio.tags or []))
        return T.merge_duplicate_keys(pairs), "Opus" if isinstance(audio, OggOpus) else "Vorbis", embedded, (
            _embedded_ogg(audio.tags) if pictures else []
        )
    tags, images = _id3_tags(audio.tags) if audio.tags is not None else ({}, [])
    return tags, type(audio).__name__.upper(), bool(images), images if pictures else []


def read_track(path: Path, signature: str) -> dict[str, Any]:
    # Mutagen inspects headers. Do not decode audio or read an entire stream to estimate bitrate.
    audio = mutagen.File(path)
    if audio is None or audio.info is None:
        raise ValueError("unrecognized audio")
    tags, codec, cover, _ = _metadata(audio)
    info = audio.info
    rate = int(getattr(info, "sample_rate", 0) or (48000 if codec == "Opus" else 0))
    channels = int(getattr(info, "channels", 0) or 0)
    depth = int(getattr(info, "bits_per_sample", 0) or 0)
    detail = f" {rate / 1000:g} kHz/{depth} bit" if rate > 0 and depth > 0 else ""
    duration = float(getattr(info, "length", 0) or 0)
    md5 = f"{int(info.md5_signature or 0):032x}" if isinstance(audio, FLAC) else None
    browse_tags = read_tags(tags)
    album_tags = {k: [v.strip()[:500] for v in T.get_values(tags, k)[:8] if v.strip()] for k in _ALBUM_TAGS}
    return {
        "path": str(path), "signature": signature,
        "title": (T.get_first(tags, "TITLE") or path.stem)[:500],
        "artist": " · ".join(browse_tags.get("ARTIST", [])),
        "disc": tag_number(T.get_first(tags, "DISCNUMBER")), "track": tag_number(T.get_first(tags, "TRACKNUMBER")),
        "format": f"{codec}{detail}", "duration": duration if math.isfinite(duration) and duration > 0 else 0,
        "header_revision": HEADER_REVISION, "bit_depth": depth or None,
        "bitrate": round((getattr(info, "bitrate", 0) or 0) / 1000),
        "bitrate_mode": {BitrateMode.CBR: "CBR", BitrateMode.VBR: "VBR", BitrateMode.ABR: "ABR"}.get(
            getattr(info, "bitrate_mode", None)),
        "sample_rate": rate or None, "channels": channels or None,
        "audio_key": audio_key(md5, rate, depth, channels), "embedded_cover": cover,
        "album_tags": {k: v for k, v in album_tags.items() if v}, "browse_tags": browse_tags,
    }


def tag_number(value: str | None) -> int | None:
    # Protect the index from unbounded numbers in malformed tags.
    m = re.match(r"\s*0*(\d{1,6})(?!\d)", value or "")
    return int(m[1]) or None if m else None


def _encoded_cover(data: bytes, size: int) -> bytes:
    if len(data) > _MAX_IMAGE_BYTES:
        raise ValueError("image too large")
    with Image.open(io.BytesIO(data)) as original:
        if original.width * original.height > 32_000_000:
            raise ValueError("image too large")
        im = ImageOps.exif_transpose(original).convert("RGB")
        im.thumbnail((size, size), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        im.save(out, format="JPEG", quality=87)
        return out.getvalue()


def folder_cover(path: Path, size: int) -> bytes:
    with path.open("rb") as file:
        return _encoded_cover(file.read(_MAX_IMAGE_BYTES + 1), size)


def embedded_cover(path: Path, size: int) -> bytes | None:
    audio = mutagen.File(path)
    if audio is None:
        return None
    _, _, _, images = _metadata(audio, pictures=True)
    for picture in sorted(images, key=lambda p: p.type != 3):
        try:
            return _encoded_cover(bytes(picture.data), size)
        except (OSError, ValueError, Image.DecompressionBombError):
            continue
    return None


def _embedded_lyrics(path: Path) -> tuple[str | None, str | None]:
    audio = mutagen.File(path)
    if audio is None:
        return None, None
    tags, _, _, _ = _metadata(audio)
    lyrics = T.get_first(tags, "LYRICS") or T.get_first(tags, "UNSYNCEDLYRICS")
    synced = T.get_first(tags, "SYNCEDLYRICS")
    if not synced and audio.tags is not None and hasattr(audio.tags, "getall"):
        for frame in audio.tags.getall("SYLT"):
            if frame.format != 2 or not frame.text:  # format 2 timestamps are milliseconds
                continue
            lines = []
            for text, ms in frame.text:
                secs, fraction = divmod(ms, 1000)
                minutes, seconds = divmod(secs, 60)
                lines.append(f"[{minutes:02d}:{seconds:02d}.{fraction:03d}]{text}")
            synced = "\n".join(lines)
            break
    return lyrics, synced


def read_replaygain(path: Path) -> T.Tags:
    with contextlib.suppress(OSError, ValueError, mutagen.MutagenError):
        audio = mutagen.File(path)
        if audio is not None:
            tags, _, _, _ = _metadata(audio)
            return {key: [value[:80]] for key in (*RG_KEYS, *R128_KEYS) if (value := T.get_first(tags, key))}
    return {}


def read_lyrics(path: Path, sidecar: Path | None) -> dict[str, str | None]:
    limit = 1024**2
    plain = synced = None
    with contextlib.suppress(OSError, ValueError, mutagen.MutagenError):
        plain, synced = _embedded_lyrics(path)
    if sidecar is not None:
        try:
            with sidecar.open("rb") as file:
                data = file.read(limit + 1)
            if len(data) <= limit:
                synced = data.decode("utf-8-sig").strip() or synced
        except (OSError, UnicodeError):
            pass
    return {"lyrics": plain[:limit] if plain else None, "synced_lyrics": synced[:limit] if synced else None}


def file_tags(path: Path) -> T.Tags:
    """Read the same format mappings as the index without limiting keys or value lengths."""
    audio = mutagen.File(path)
    if audio is None:
        raise ValueError("unrecognized audio")
    return _metadata(audio)[0]


def recommendation_tags(path: Path) -> T.Tags:
    tags = file_tags(path)
    return {key: T.get_values(tags, key) for key in ("TITLE", "ARTIST", "MUSICBRAINZ_ARTISTID", "MUSICBRAINZ_TRACKID")}
