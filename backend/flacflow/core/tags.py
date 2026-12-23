"""Tag model and FLAC reading.

Tags are an ordered mapping ``key -> list[str]`` (Vorbis comments are multi-valued).
Keys are case-insensitive for lookups/merges, but the stored spelling is preserved.
"""

from __future__ import annotations

import copy
import hashlib
import io
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from mutagen.flac import FLAC
from PIL import Image

Tags = dict[str, list[str]]

# International titles (DESIGN 18.10): the originals stay in the base tags, the international value of each
# lives in a sibling ``<BASE>_INTL`` overlay tag. Pipeline rules never touch these (``is_intl_key``).
INTL_BASES = ("ARTIST", "ALBUMARTIST", "ALBUM", "TITLE")
INTL_SUFFIX = "_INTL"
INTL_KEYS = tuple(f"{b}{INTL_SUFFIX}" for b in INTL_BASES)
ORIGINAL_SUFFIX = "_ORIGINAL"
ORIGINAL_KEYS = tuple(f"{b}{ORIGINAL_SUFFIX}" for b in INTL_BASES)
INTL_ARTIST_BASES = ("ARTIST", "ALBUMARTIST")
INTL_LIST_KEYS = tuple(base + "S" + INTL_SUFFIX for base in INTL_ARTIST_BASES)
INTL_CREDIT_KEYS = {f"FLACFLOW_{base}_CREDIT_LAYOUT": base + INTL_SUFFIX for base in INTL_ARTIST_BASES}


def is_intl_key(key: str) -> bool:
    return key.upper() in INTL_KEYS or key.upper() in INTL_LIST_KEYS or key.upper() in INTL_CREDIT_KEYS


def is_original_key(key: str) -> bool:
    return key.upper() in ORIGINAL_KEYS


def visible(tags: Tags) -> Tags:
    """The editable tags, excluding the private artist credit layouts."""
    return {k: v for k, v in tags.items() if k.upper() not in INTL_CREDIT_KEYS}


# Synced lyrics go to a .lrc file (DESIGN 18.1). Export profiles control the separate *_INTL tags.
UNWRITTEN_KEYS = frozenset({"SYNCEDLYRICS", *INTL_CREDIT_KEYS})


def writable(tags: Tags) -> Tags:
    """The tags a file gets: everything but the ``UNWRITTEN_KEYS``."""
    return {k: v for k, v in tags.items() if k.upper() not in UNWRITTEN_KEYS}


MIME_EXT = {
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/png": "png",
    "image/gif": "gif",
    "image/webp": "webp",
    "image/bmp": "bmp",
    "image/tiff": "tif",
}

# ID3-style picture type 3 = front cover
FRONT_COVER = 3


# ---------------------------------------------------------------- tag helpers (case-insensitive)


def find_key(tags: Tags, key: str) -> str | None:
    folded = key.casefold()
    for k in tags:
        if k.casefold() == folded:
            return k
    return None


def get_values(tags: Tags, key: str) -> list[str]:
    k = find_key(tags, key)
    return list(tags[k]) if k is not None else []


def get_first(tags: Tags, key: str) -> str | None:
    values = get_values(tags, key)
    return values[0] if values else None


def normalized(tags: Tags) -> dict[str, list[str]]:
    """Case-folded view, for comparisons and lookups."""
    out: dict[str, list[str]] = {}
    for k, v in tags.items():
        out.setdefault(k.casefold(), []).extend(v)
    return out


def merge_duplicate_keys(pairs: list[tuple[str, str]]) -> Tags:
    """Group raw (key, value) pairs case-insensitively. The first spelling seen wins."""
    out: Tags = {}
    spelling: dict[str, str] = {}
    for key, value in pairs:
        folded = key.casefold()
        k = spelling.setdefault(folded, key)
        out.setdefault(k, []).append(value)
    return out


def set_values(tags: Tags, key: str, values: list[str]) -> Tags:
    """Return a copy with ``key`` set. Existing spelling is kept; empty ``values`` removes it."""
    out = copy.deepcopy(tags)
    existing = find_key(out, key)
    if not values:
        if existing is not None:
            del out[existing]
        return out
    out[existing if existing is not None else key] = list(values)
    return out


def remove_key(tags: Tags, key: str) -> Tags:
    return set_values(tags, key, [])


def rename_key(tags: Tags, old: str, new: str) -> Tags:
    """Rename ``old`` to ``new`` keeping position; merges into an existing different key."""
    out: Tags = {}
    old_key = find_key(tags, old)
    if old_key is None:
        return copy.deepcopy(tags)
    new_existing = find_key(tags, new)
    merge_into_existing = new_existing is not None and new_existing != old_key
    moved = list(tags[old_key])
    for k, v in tags.items():
        if k == old_key:
            if merge_into_existing:
                continue
            out[new] = list(v)
        elif merge_into_existing and k == new_existing:
            out[k] = [*v, *moved]
        else:
            out[k] = list(v)
    return out


def leading_int(value: str | None) -> int | None:
    """``'3/12'`` -> 3, ``' 02'`` -> 2, otherwise None."""
    if value is None:
        return None
    m = re.match(r"\s*(\d+)", value)
    return int(m.group(1)) if m else None


# Guests are ignored when deciding who the main artist is. Conservative on purpose: only an explicit
# "feat." / "ft." / "featuring" marker (case-insensitive), bare or inside () / [], and everything after it.
# "A & B", "A, B", "A x B", "A with B" are NOT split: they are treated as an artist of their own.
_GUEST_BRACKET = re.compile(r"\s*[(\[]\s*(?:feat\.?|ft\.?|featuring)\s+[^)\]]*[)\]]", re.IGNORECASE)
_GUEST_TAIL = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+.*$", re.IGNORECASE)


def main_artist(value: str | None) -> str:
    """The artist without its guests: ``'A (feat. B)'`` / ``'A feat. B'`` / ``'A ft. B'`` -> ``'A'``."""
    out = _GUEST_BRACKET.sub("", value or "")
    out = _GUEST_TAIL.sub("", out)
    return re.sub(r"\s+", " ", out).strip()


def artist_credit(names: list[str]) -> str:
    """The readable credit for separately stored names, preserving each name as written."""
    return ", ".join(name for name in names if name.strip())


# ---------------------------------------------------------------- FLAC reading


@dataclass
class PictureData:
    hash: str
    mime: str
    ext: str
    width: int
    height: int
    size: int
    pic_type: int
    description: str
    data: bytes = field(repr=False, default=b"")


@dataclass
class FlacInfo:
    tags: Tags
    pictures: list[PictureData]
    sample_rate: int
    bit_depth: int
    channels: int
    duration: float
    audio_md5: str = ""  # STREAMINFO MD5 (hex), "" when absent (all zero)


def make_picture(
    data: bytes, mime: str | None, pic_type: int, description: str = "", width: int = 0, height: int = 0
) -> PictureData:
    """A ``PictureData`` of embedded image bytes (the size is read from the image when not given)."""
    if not width or not height:
        try:
            with Image.open(io.BytesIO(data)) as im:
                width, height = im.size
        except Exception:  # noqa: BLE001 - unreadable image data is not fatal
            width = height = 0
    mime = mime or "application/octet-stream"
    return PictureData(
        hash=hashlib.sha256(data).hexdigest(),
        mime=mime,
        ext=MIME_EXT.get(mime.lower(), "bin"),
        width=width,
        height=height,
        size=len(data),
        pic_type=pic_type,
        description=description,
        data=data,
    )


def read_flac(path: Path) -> FlacInfo:
    audio = FLAC(path)
    pairs: list[tuple[str, str]] = []
    if audio.tags is not None:
        pairs = [(str(k), str(v)) for k, v in audio.tags]
    pictures = [
        make_picture(bytes(pic.data), pic.mime, int(pic.type), pic.desc or "", pic.width, pic.height)
        for pic in audio.pictures
    ]
    return FlacInfo(
        tags=merge_duplicate_keys(pairs),
        pictures=pictures,
        sample_rate=int(audio.info.sample_rate),
        bit_depth=int(audio.info.bits_per_sample),
        channels=int(audio.info.channels),
        duration=float(audio.info.length),
        audio_md5=f"{int(audio.info.md5_signature or 0):032x}" if audio.info.md5_signature else "",
    )


def store_picture(pictures_dir: Path, pic: PictureData) -> Path:
    """Write the picture blob to ``<sha256>.<ext>`` (deduplicated by hash)."""
    dest = pictures_dir / f"{pic.hash}.{pic.ext}"
    if not dest.exists():
        tmp = dest.with_name(f"{dest.name}.{uuid.uuid4().hex}.tmp")  # unique: threads race here
        tmp.write_bytes(pic.data)
        tmp.replace(dest)  # atomic; identical content if another thread won
    return dest


def paired_alternatives(tags: Tags) -> Tags:
    """Replace legacy empty slots before codecs collapse them. Never invent a primary.

    The output is a projection. The overlay retains its empty slots for review.
    """
    for base in INTL_BASES:
        key = base + INTL_SUFFIX
        variants = get_values(tags, key)
        if not variants:
            continue
        originals = get_values(tags, base)
        if len(variants) > len(originals) or not all(v.strip() for v in originals):
            tags = remove_key(tags, key)
        elif len(variants) != len(originals) or not all(v.strip() for v in variants):
            tags = set_values(tags, key, [
                variants[i] if i < len(variants) and variants[i].strip() else original
                for i, original in enumerate(originals)
            ])
    return tags
