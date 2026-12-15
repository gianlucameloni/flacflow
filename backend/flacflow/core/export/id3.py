"""Overlay tags -> ID3 frames (mutagen). DESIGN 6.3 mapping; unknown keys become TXXX."""

from __future__ import annotations

import re
from pathlib import Path

from mutagen.id3 import (
    APIC,
    COMM,
    ID3,
    MVIN,
    MVNM,
    TALB,
    TBPM,
    TCMP,
    TCOM,
    TCON,
    TCOP,
    TDAT,
    TDOR,
    TDRC,
    TENC,
    TEXT,
    TIT1,
    TIT2,
    TIT3,
    TLAN,
    TMED,
    TORY,
    TPE1,
    TPE2,
    TPE3,
    TPE4,
    TPOS,
    TPUB,
    TRCK,
    TSO2,
    TSOA,
    TSOC,
    TSOP,
    TSOT,
    TSRC,
    TXXX,
    TYER,
    UFID,
    USLT,
)

from .. import tags as T
from .images import PreparedImage

_TIMESTAMP = re.compile(r"^\d{4}(-\d{2}(-\d{2}(T\d{2}(:\d{2}(:\d{2})?)?)?)?)?$")

# keys consumed by dedicated frames (case-insensitive)
SIMPLE_FRAMES = {
    "TITLE": TIT2,
    "ARTIST": TPE1,
    "ALBUM": TALB,
    "ALBUMARTIST": TPE2,
    "GENRE": TCON,
    "COMPOSER": TCOM,
    "ISRC": TSRC,
    "COPYRIGHT": TCOP,
    # dedicated frames that players without a TXXX fallback (Apple Music, foobar2000, Windows) read;
    # names as MusicBrainz Picard maps them. TSOP/TSOA/TSOT are v2.4 frames that iTunes and Picard
    # also write in v2.3, so they are kept in both versions.
    "ARTISTSORT": TSOP,
    "ALBUMARTISTSORT": TSO2,
    "ALBUMSORT": TSOA,
    "TITLESORT": TSOT,
    "COMPOSERSORT": TSOC,
    "BPM": TBPM,
    "SUBTITLE": TIT3,
    # WORK stays in TXXX:WORK so TITLE grouping and work remain independent.
    "GROUPING": TIT1,
    "MOVEMENT": MVNM,
    "MOVEMENTNUMBER": MVIN,
    "CONDUCTOR": TPE3,
    "REMIXER": TPE4,
    "LYRICIST": TEXT,
    "MEDIA": TMED,
    "LANGUAGE": TLAN,
    "ENCODEDBY": TENC,
    "COMPILATION": TCMP,
}
# MusicBrainz identifiers: Picard's TXXX descriptions (what Navidrome, Jellyfin and beets look for)
MB_TXXX = {
    "MUSICBRAINZ_ALBUMID": "MusicBrainz Album Id",
    "MUSICBRAINZ_ARTISTID": "MusicBrainz Artist Id",
    "MUSICBRAINZ_ALBUMARTISTID": "MusicBrainz Album Artist Id",
    "MUSICBRAINZ_RELEASEGROUPID": "MusicBrainz Release Group Id",
    "MUSICBRAINZ_RELEASETRACKID": "MusicBrainz Release Track Id",
    "MUSICBRAINZ_WORKID": "MusicBrainz Work Id",
    "RELEASETYPE": "MusicBrainz Album Type",
    "RELEASESTATUS": "MusicBrainz Album Status",
    "RELEASECOUNTRY": "MusicBrainz Album Release Country",
}
MB_TRACKID = "MUSICBRAINZ_TRACKID"  # the recording id: an UFID frame, as Picard writes it
MB_OWNER = "http://musicbrainz.org"
_CONSUMED = {
    *SIMPLE_FRAMES,
    *MB_TXXX,
    MB_TRACKID,
    "ORIGINALDATE",
    "ORIGINALYEAR",
    "DATE",
    "TRACKNUMBER",
    "TRACKTOTAL",
    "TOTALTRACKS",
    "DISCNUMBER",
    "DISCTOTAL",
    "TOTALDISCS",
    "COMMENT",
    "LYRICS",
    *T.INTL_CREDIT_KEYS,
    "SYNCEDLYRICS",  # never a tag: written as a .lrc file (DESIGN 18.1)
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
    for key, frame in SIMPLE_FRAMES.items():
        vals = T.get_values(tags, key)
        if any(vals):
            id3.add(frame(encoding=enc, text=text(vals)))

    date = T.get_first(tags, "DATE")
    if date and date.strip():
        d = date.strip()
        if _TIMESTAMP.match(d):
            if v23:
                # v2.3 has no TDRC: the year in TYER, day and month in TDAT (DDMM)
                id3.add(TYER(encoding=enc, text=[d[:4]]))
                if len(d) >= 10:
                    id3.add(TDAT(encoding=enc, text=[d[8:10] + d[5:7]]))
            else:
                id3.add(TDRC(encoding=enc, text=[d]))
        else:
            m = re.search(r"\d{4}", d)
            if m:
                id3.add((TYER if v23 else TDRC)(encoding=enc, text=[m.group(0)]))
            id3.add(TXXX(encoding=enc, desc="DATE", text=[d]))

    orig = (T.get_first(tags, "ORIGINALDATE") or "").strip() or (T.get_first(tags, "ORIGINALYEAR") or "").strip()
    if orig:
        if _TIMESTAMP.match(orig):
            id3.add(TORY(encoding=enc, text=[orig[:4]]) if v23 else TDOR(encoding=enc, text=[orig]))
        for key in ("ORIGINALDATE", "ORIGINALYEAR"):  # anything that is not a date stays readable
            v = (T.get_first(tags, key) or "").strip()
            if v and not _TIMESTAMP.match(v):
                id3.add(TXXX(encoding=enc, desc=T.find_key(tags, key) or key, text=[v]))

    for key, desc in MB_TXXX.items():
        vals = [v for v in T.get_values(tags, key) if v]
        if vals:
            id3.add(TXXX(encoding=enc, desc=desc, text=text(vals)))
    mbid = (T.get_first(tags, MB_TRACKID) or "").strip()
    if mbid:
        id3.add(UFID(owner=MB_OWNER, data=mbid.encode("ascii", "replace")))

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
