"""Derived, read-only views: album summaries, effective disc numbers, warnings."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from ..db.models import Album, Track
from ..i18n import Msg
from . import lossy as L
from . import tags as T
from . import tiers
from .analysis_job import album_analysis
from .analysis_job import view as analysis_view
from .integrity import album_integrity
from .integrity import view as integrity_view
from .overlay import modified_keys
from .paths import folder_name, logical_rel
from .tiers import ALBUM_WARNING_TIERS
from .track_coverage import coverage


def effective_disc(track: Track) -> int | None:
    """DISCNUMBER from current tags, else the folder-derived suggestion."""
    d = T.leading_int(T.get_first(track.current_tags, "DISCNUMBER"))
    return d if d is not None else track.suggested_disc


def source_kind(tracks: list[Track]) -> str:
    """``lossless`` | ``lossy`` | ``mixed``: what the files of the album are (DESIGN 18.15). A mixed album is
    treated as lossy at export (the stricter rule)."""
    n = sum(1 for t in tracks if getattr(t, "lossy", False))
    if not n:
        return "lossless"
    return "lossy" if n == len(tracks) else "mixed"


def track_format(t: Track) -> str:
    """``MP3 320 kbps CBR`` / ``MP3 V0`` / ``AAC 256 kbps`` / ``Opus 160 kbps`` of a lossy track (empty for lossless)."""
    return L.format_label(t.codec, t.bitrate, t.bitrate_mode, t.vbr_quality) if t.lossy else ""


def _lossy_summary(tracks: list[Track]) -> str:
    labels = Counter(track_format(t) for t in tracks)
    if len(labels) == 1:
        return next(iter(labels))
    codecs = Counter(t.codec or "?" for t in tracks)
    if len(codecs) == 1:
        codec = next(iter(codecs))
        kbps = [t.bitrate for t in tracks if t.bitrate]
        name = L.CODEC_LABEL.get(codec, codec.upper())
        if kbps and min(kbps) != max(kbps):
            return f"{name} {min(kbps)}-{max(kbps)} kbps"
        return name
    return " + ".join(L.CODEC_LABEL.get(c, c.upper()) for c, _n in codecs.most_common())


def _lossless_summary(tracks: list[Track], with_detail: bool = True) -> Any:
    fmts = {(t.sample_rate, t.bit_depth) for t in tracks}
    name = source_formats(tracks)[0] if len(source_formats(tracks)) == 1 else "FLAC"
    if len(fmts) != 1:
        return Msg("summary.mixed_flac") if with_detail else name
    sr, bd = next(iter(fmts))
    return f"{name} {bd} bit/{sr / 1000:g} kHz"


def source_summary(tracks: list[Track]) -> Any:
    """The source format in one line: ``FLAC 24 bit/96 kHz``, ``MP3 320 kbps CBR``, ``MP3 V0``, ``AAC 256 kbps``,
    ``Opus 160 kbps``; a mixed album joins the two parts (``FLAC + MP3 320 kbps CBR``)."""
    kind = source_kind(tracks)
    if kind == "lossless":
        return _lossless_summary(tracks)
    lossy_part = _lossy_summary([t for t in tracks if t.lossy])
    if kind == "lossy":
        return lossy_part
    return f"{_lossless_summary([t for t in tracks if not t.lossy], False)} + {lossy_part}"


def format_label(tracks: list[Track]) -> Any:
    if any(t.lossy for t in tracks):
        return source_summary(tracks)
    fmts = {(t.sample_rate, t.bit_depth) for t in tracks}
    if len(fmts) != 1:
        return Msg("summary.mixed_flac")
    sr, bd = next(iter(fmts))
    khz = sr / 1000
    khz_s = f"{khz:g}"
    return f"FLAC {khz_s}kHz/{bd}bit"


def source_formats(tracks: list[Track]) -> list[str]:
    """Formats of the original files, most frequent first (``FLAC`` for plain ones; DESIGN 17.2)."""
    c = Counter(t.src_format or (L.CODEC_LABEL.get(t.codec or "", "MP3") if t.lossy else "FLAC") for t in tracks)
    return [f for f, _n in sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))]


def conversion_notes(tracks: list[Track]) -> list[Any]:
    """Visible notes on the conversion of the album's sources (32-bit reduced to 24, DSD rate)."""
    notes: list[Any] = []
    conv = [t.conversion or {} for t in tracks if t.src_format]
    n24 = sum(1 for c in conv if c.get("note") == "bit24")
    if n24:
        notes.append(Msg("summary.note_bit24", n=n24))
    rates = sorted({c["out_rate"] for c in conv if c.get("kind") == "dsd" and c.get("out_rate")})
    for r in rates:
        notes.append(Msg("summary.note_dsd", rate=f"{r / 1000:g}"))
    return notes


def _most_common(values: list[str]) -> str | None:
    values = [v for v in values if v and v.strip()]
    if not values:
        return None
    return Counter(values).most_common(1)[0][0]


def album_missing_tags(tracks: list[Track]) -> list[str]:
    """Tags every album needs that at least one track lacks (one ``tag_missing`` finding each, like the pipeline check)."""
    out: list[str] = []
    if any(T.leading_int(T.get_first(t.current_tags, "TRACKNUMBER")) is None for t in tracks):
        out.append("TRACKNUMBER")
    if any(not T.get_first(t.current_tags, "TITLE") for t in tracks):
        out.append("TITLE")
    return out


def declared_disc_total(tags: T.Tags) -> int | None:
    """The largest disc total a track declares: DISCTOTAL, TOTALDISCS or the ``total`` of ``DISCNUMBER=n/total``."""
    found = [n for key in ("DISCTOTAL", "TOTALDISCS") if (n := T.leading_int(T.get_first(tags, key))) is not None]
    if m := re.match(r"\s*\d+\s*/\s*(\d+)", T.get_first(tags, "DISCNUMBER") or ""):
        found.append(int(m.group(1)))
    return max(found) if found else None


def disc_total_edits(tags: T.Tags, total: int) -> dict[str, list[str]]:
    """The tags the one-click «Set DISCTOTAL to n» fix writes on one track: DISCTOTAL always, TOTALDISCS when
    present, and the total of an ``n/total`` DISCNUMBER."""
    out = {"DISCTOTAL": [str(total)]}
    if T.find_key(tags, "TOTALDISCS") is not None:
        out["TOTALDISCS"] = [str(total)]
    if m := re.match(r"(\s*\d+\s*)/\s*\d+", T.get_first(tags, "DISCNUMBER") or ""):
        out["DISCNUMBER"] = [f"{m.group(1).strip()}/{total}"]
    return out


def disc_total_item(tracks: list[Track]) -> dict[str, Any] | None:
    """The decision «the disc total says more discs than are present» (DESIGN 18.8) as ``{message, total}``
    (``total`` = the discs present, what the fix writes), or None. Independent of the pipeline: it reads the
    current tags, so it shows before and after the pipeline ran."""
    declared = max((declared_disc_total(t.current_tags) or 0 for t in tracks), default=0)
    discs = sorted({effective_disc(t) or 1 for t in tracks})
    if declared <= len(discs):
        return None
    msg = Msg(
        "rule.disctotal_too_big" if len(discs) == 1 else "rule.disctotal_too_big_many",
        n=len(discs),
        total=declared,
        discs=", ".join(str(d) for d in discs),
    )
    return {"message": msg, "total": len(discs)}


def format_items(tracks: list[Track], precision: str) -> list[dict[str, Any]]:
    """The tags with a clearly malformed, repairable value (DESIGN 18.17), from the current tags: ``{tag, count,
    value, fixed}``. Independent of the pipeline, like the disc total."""
    from .tag_formats import format_items as items

    return items([t.current_tags for t in tracks], precision)


def album_warnings(tracks: list[Track], has_cover: bool) -> list[str]:
    w: list[str] = []
    if not has_cover:
        w.append("no_cover")
    elif 0 < sum(bool(getattr(t, "current_pictures", ())) for t in tracks) < len(tracks):
        w.append("partial_cover")
    kind = source_kind(tracks)
    if kind == "mixed":  # lossless and lossy files together: one decision, instead of "mixed formats"
        w.append("mixed_lossy")
    elif len({(t.sample_rate, t.bit_depth) for t in tracks}) > 1:
        w.append("mixed_format")
    if kind != "lossless":  # a spectrum of a lossy file says nothing about the master
        w.append("lossy_no_analysis")
    if album_missing_tags(tracks):
        w.append("tag_missing")
    if any(
        T.get_first(t.current_tags, "DISCNUMBER") is None and t.suggested_disc is not None
        for t in tracks
    ):
        w.append("disc_from_folder")
    if len({T.get_first(t.current_tags, "ALBUM") or "" for t in tracks}) > 1:
        w.append("mixed_album_tag")
    return w


def album_warning_items(codes: list[str], cover: str | None, missing: list[str] | None = None) -> list[dict[str, str]]:
    """Each album warning with its tier (core/tiers.py); ``tag_missing`` is one item per tag, a cover that only sits in the folder is a decision."""
    items: list[dict[str, str]] = []
    for c in [*codes, *(["cover_folder_only"] if cover == "file" else [])]:
        if c == "tag_missing":
            items.extend({"code": c, "tag": tag, "tier": tiers.missing_tag_tier(tag)} for tag in missing or [])
        else:
            items.append({"code": c, "tier": ALBUM_WARNING_TIERS.get(c, "note")})
    return items


def album_cover(album: Album, tracks: list[Track]) -> str | None:
    """Where the album's cover is: ``embedded`` in a track, ``file`` in the folder, or None."""
    if any(t.current_pictures for t in tracks):
        return "embedded"
    return "file" if album.cover_file else None


def album_summary(album: Album, tracks: list[Track]) -> dict[str, Any]:
    cur = [t.current_tags for t in tracks]
    name = _most_common([T.get_first(c, "ALBUM") or "" for c in cur])
    artist = _most_common([T.get_first(c, "ALBUMARTIST") or "" for c in cur]) or _most_common(
        [T.get_first(c, "ARTIST") or "" for c in cur]
    )
    year_raw = _most_common([T.get_first(c, "DATE") or T.get_first(c, "YEAR") or "" for c in cur])
    m = re.match(r"\s*(\d{4})", year_raw or "")
    discs = {effective_disc(t) or 1 for t in tracks}
    cover = album_cover(album, tracks)
    return {
        "id": album.id,
        "folder_rel": album.folder_rel,
        "has_liner_notes": bool(album.liner_notes),
        "folder_name": folder_name(album.folder_rel) or album.folder_rel,
        "name": name,
        "artist": artist,
        "year": m.group(1) if m else None,
        "track_count": len(tracks),
        "coverage": coverage(tracks),
        "disc_count": len(discs),
        "format": format_label(tracks) if tracks else "",
        "source_formats": source_formats(tracks),
        "source_kind": source_kind(tracks) if tracks else "lossless",
        "source_summary": source_summary(tracks) if tracks else "",
        "converted_from_dsd": any((t.conversion or {}).get("kind") == "dsd" for t in tracks),
        "notes": conversion_notes(tracks),
        "duration": sum(t.duration for t in tracks),
        "cover": cover,
        "modified_tracks": sum(
            1
            for t in tracks
            if modified_keys(t.original_tags, t.current_tags)
            or t.current_pictures != t.original_pictures
        ),
        "warnings": album_warnings(tracks, cover is not None),
        "integrity": album_integrity(tracks),
        "analysis": album_analysis(tracks),
    }


def track_view(track: Track, pictures: dict[str, Any]) -> dict[str, Any]:
    def pics(refs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for r in refs:
            p = pictures.get(r["hash"])
            out.append(
                {
                    "hash": r["hash"],
                    "type": r.get("type", 3),
                    "description": r.get("description", ""),
                    "mime": p.mime if p else None,
                    "width": p.width if p else 0,
                    "height": p.height if p else 0,
                    "size": p.size if p else 0,
                }
            )
        return out

    changed = (T.INTL_CREDIT_KEYS.get(k.upper(), k) for k in modified_keys(track.original_tags, track.current_tags))
    mk = list({k.upper(): k for k in changed}.values())
    return {
        "id": track.id,
        "album_id": track.album_id,
        "position": track.position,
        "rel_path": track.rel_path,
        "filename": logical_rel(track.rel_path).rsplit("/", 1)[-1],
        "disc_folder": track.disc_folder,
        "suggested_disc": track.suggested_disc
        if T.get_first(track.current_tags, "DISCNUMBER") is None
        else None,
        "disc": effective_disc(track),
        "sample_rate": track.sample_rate,
        "bit_depth": track.bit_depth,
        "channels": track.channels,
        "duration": track.duration,
        "size": track.size,
        "src_format": track.src_format,
        "lossy": track.lossy,
        "codec": track.codec,
        "bitrate": track.bitrate,
        "bitrate_mode": track.bitrate_mode,
        "vbr_quality": track.vbr_quality,
        "format_label": track_format(track),
        "tags": T.visible(track.current_tags),
        "original_tags": T.visible(track.original_tags),
        "modified": bool(mk) or track.current_pictures != track.original_pictures,
        "modified_keys": mk,
        "pictures": pics(track.current_pictures),
        "original_pictures": pics(track.original_pictures),
        "pictures_modified": track.current_pictures != track.original_pictures,
        "integrity": integrity_view(track),
        "analysis": analysis_view(track),
    }
