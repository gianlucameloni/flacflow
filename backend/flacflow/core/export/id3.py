"""Overlay tags -> ID3 frames (mutagen). DESIGN 6.3 mapping; unknown keys become TXXX."""

from __future__ import annotations

import re
from pathlib import Path

from mutagen.id3 import (
    APIC,
    COMM,
    ID3,
    TALB,
    TCOM,
    TCON,
    TCOP,
    TDRC,
    TIT2,
    TPE1,
    TPE2,
    TPOS,
    TPUB,
    TRCK,
    TSRC,
    TXXX,
    USLT,
)

from .. import tags as T
from .images import PreparedImage

_TIMESTAMP = re.compile(r"^\d{4}(-\d{2}(-\d{2}(T\d{2}(:\d{2}(:\d{2})?)?)?)?)?$")

# keys consumed by dedicated frames (case-insensitive)
_SIMPLE = {
    "TITLE": TIT2,
    "ARTIST": TPE1,
    "ALBUM": TALB,
    "ALBUMARTIST": TPE2,
    "GENRE": TCON,
    "COMPOSER": TCOM,
    "ISRC": TSRC,
    "COPYRIGHT": TCOP,
}
_CONSUMED = {
    *_SIMPLE,
    "DATE",
    "TRACKNUMBER",
    "TRACKTOTAL",
    "TOTALTRACKS",
    "DISCNUMBER",
    "DISCTOTAL",
    "TOTALDISCS",
    "COMMENT",
    "LYRICS",
    "LABEL",
    "ORGANIZATION",
}


def _number_pair(tags: T.Tags, num_key: str, total_keys: tuple[str, ...]) -> str | None:
    raw = T.get_first(tags, num_key)
    if raw is None or not raw.strip():
        return None
    m = re.match(r"\s*(\d+)\s*(?:/\s*(\d+))?", raw)
    if not m:
        return raw.strip()
    num, total = m.group(1), m.group(2)
    for k in total_keys:
        v = T.leading_int(T.get_first(tags, k))
        if v is not None:
            total = str(v)
            break
    return f"{int(num)}/{int(total)}" if total else str(int(num))


def build_id3(
    tags: T.Tags, cover: PreparedImage | None, version: str = "2.4"
) -> ID3:
    v23 = version == "2.3"
    enc = 1 if v23 else 3  # v2.3 has no UTF-8: UTF-16 (with BOM)

    def text(values: list[str]) -> list[str]:
        values = [v for v in values if v != ""]
        return ["/".join(values)] if v23 and len(values) > 1 else values

    id3 = ID3()
    for key, frame in _SIMPLE.items():
        vals = T.get_values(tags, key)
        if any(vals):
            id3.add(frame(encoding=enc, text=text(vals)))

    date = T.get_first(tags, "DATE")
    if date and date.strip():
        d = date.strip()
        if _TIMESTAMP.match(d):
            id3.add(TDRC(encoding=enc, text=[d]))
        else:
            m = re.search(r"\d{4}", d)
            if m:
                id3.add(TDRC(encoding=enc, text=[m.group(0)]))
            id3.add(TXXX(encoding=enc, desc="DATE", text=[d]))

    trck = _number_pair(tags, "TRACKNUMBER", ("TRACKTOTAL", "TOTALTRACKS"))
    if trck:
        id3.add(TRCK(encoding=enc, text=[trck]))
    tpos = _number_pair(tags, "DISCNUMBER", ("DISCTOTAL", "TOTALDISCS"))
    if tpos:
        id3.add(TPOS(encoding=enc, text=[tpos]))

    comments = [v for v in T.get_values(tags, "COMMENT") if v]
    if comments:
        id3.add(COMM(encoding=enc, lang="eng", desc="", text=text(comments)))
    lyrics = [v for v in T.get_values(tags, "LYRICS") if v]
    if lyrics:
        id3.add(USLT(encoding=enc, lang="eng", desc="", text="\n".join(lyrics)))

    extra_pub: list[str] = []
    pub_done = False
    for key in ("LABEL", "ORGANIZATION"):
        vals = [v for v in T.get_values(tags, key) if v]
        if not vals:
            continue
        if not pub_done:
            id3.add(TPUB(encoding=enc, text=text(vals)))
            pub_done = True
        else:
            extra_pub.append(key)
    for key in extra_pub:
        id3.add(TXXX(encoding=enc, desc=T.find_key(tags, key) or key, text=text(T.get_values(tags, key))))

    for key, vals in tags.items():
        if key.upper() in _CONSUMED:
            continue
        vals = [v for v in vals if v != ""]
        if vals:
            id3.add(TXXX(encoding=enc, desc=key, text=text(vals)))

    if cover is not None:
        id3.add(APIC(encoding=enc, mime=cover.mime, type=3, desc="", data=cover.data))
    return id3


def write_id3(path: Path, id3: ID3, version: str = "2.4", v1: bool = False) -> None:
    id3.save(path, v2_version=3 if version == "2.3" else 4, v1=2 if v1 else 0)
