"""Derived, read-only views: album summaries, effective disc numbers, warnings."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from ..db.models import Album, Track
from ..i18n import Msg
from . import tags as T
from .analysis_job import album_analysis
from .analysis_job import view as analysis_view
from .integrity import album_integrity
from .integrity import view as integrity_view
from .overlay import modified_keys
from .paths import folder_name, logical_rel


def effective_disc(track: Track) -> int | None:
    """DISCNUMBER from current tags, else the folder-derived suggestion."""
    d = T.leading_int(T.get_first(track.current_tags, "DISCNUMBER"))
    return d if d is not None else track.suggested_disc


def format_label(tracks: list[Track]) -> Any:
    fmts = {(t.sample_rate, t.bit_depth) for t in tracks}
    if len(fmts) != 1:
        return Msg("summary.mixed_flac")
    sr, bd = next(iter(fmts))
    khz = sr / 1000
    khz_s = f"{khz:g}"
    return f"FLAC {khz_s}kHz/{bd}bit"


def _most_common(values: list[str]) -> str | None:
    values = [v for v in values if v and v.strip()]
    if not values:
        return None
    return Counter(values).most_common(1)[0][0]


def album_warnings(tracks: list[Track], has_cover: bool) -> list[str]:
    w: list[str] = []
    if not has_cover:
        w.append("no_cover")
    if len({(t.sample_rate, t.bit_depth) for t in tracks}) > 1:
        w.append("mixed_format")
    if any(not T.get_first(t.current_tags, "TITLE") for t in tracks):
        w.append("missing_title")
    if any(T.leading_int(T.get_first(t.current_tags, "TRACKNUMBER")) is None for t in tracks):
        w.append("missing_tracknumber")
    if any(
        T.get_first(t.current_tags, "DISCNUMBER") is None and t.suggested_disc is not None
        for t in tracks
    ):
        w.append("disc_from_folder")
    if len({T.get_first(t.current_tags, "ALBUM") or "" for t in tracks}) > 1:
        w.append("mixed_album_tag")
    return w


def album_summary(album: Album, tracks: list[Track]) -> dict[str, Any]:
    cur = [t.current_tags for t in tracks]
    name = _most_common([T.get_first(c, "ALBUM") or "" for c in cur])
    artist = _most_common([T.get_first(c, "ALBUMARTIST") or "" for c in cur]) or _most_common(
        [T.get_first(c, "ARTIST") or "" for c in cur]
    )
    year_raw = _most_common([T.get_first(c, "DATE") or T.get_first(c, "YEAR") or "" for c in cur])
    m = re.match(r"\s*(\d{4})", year_raw or "")
    discs = {effective_disc(t) or 1 for t in tracks}
    has_embedded = any(t.current_pictures for t in tracks)
    cover = "embedded" if has_embedded else ("file" if album.cover_file else None)
    return {
        "id": album.id,
        "folder_rel": album.folder_rel,
        "folder_name": folder_name(album.folder_rel) or album.folder_rel,
        "name": name,
        "artist": artist,
        "year": m.group(1) if m else None,
        "track_count": len(tracks),
        "disc_count": len(discs),
        "format": format_label(tracks) if tracks else "",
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

    mk = modified_keys(track.original_tags, track.current_tags)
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
        "tags": track.current_tags,
        "original_tags": track.original_tags,
        "modified": bool(mk) or track.current_pictures != track.original_pictures,
        "modified_keys": mk,
        "pictures": pics(track.current_pictures),
        "original_pictures": pics(track.original_pictures),
        "pictures_modified": track.current_pictures != track.original_pictures,
        "integrity": integrity_view(track),
        "analysis": analysis_view(track),
    }
