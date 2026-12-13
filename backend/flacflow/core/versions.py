"""Possible editions in the current workspace, based only on already loaded data."""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from typing import Any

from sqlmodel import Session, col, select

from ..db.models import AlbumRelease, Picture, Track, Workspace
from . import tags as T
from .albums import track_order_key
from .quality import front_hash
from .summary import effective_disc

_MBID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_MD5 = re.compile(r"[0-9a-f]{32}")


def normalized(text: str | None) -> str:
    return " ".join(unicodedata.normalize("NFKC", text or "").casefold().split())


def _common(tracks: list[Track], tag: str) -> str:
    values = {normalized(T.get_first(t.current_tags, tag)) for t in tracks}
    return values.pop() if len(values) == 1 else ""


def _audio(t: Track) -> tuple[str, int, int, int] | None:
    md5 = (t.audio_md5 or "").lower()
    if t.lossy or not _MD5.fullmatch(md5) or md5 == "0" * 32:
        return None
    return md5, t.sample_rate, t.bit_depth, t.channels


def _matches(by_album: dict[int, list[Track]], picks: dict[int, str]) -> list[dict[str, Any]]:
    # Index independent evidence. A matches B by audio and B matches C by title
    # does not mean A and C are alternatives to one another.
    buckets: dict[tuple[Any, ...], list[int]] = defaultdict(list)
    for aid, tracks in by_album.items():
        audio = [sig for t in tracks if (sig := _audio(t))]
        if len(audio) == len(tracks):
            buckets["audio", tuple(sorted(audio))].append(aid)
        for tag, reason in (
            ("MUSICBRAINZ_ALBUMID", "release"),
            ("MUSICBRAINZ_RELEASEGROUPID", "group"),
        ):
            value = _common(tracks, tag)
            if _MBID.fullmatch(value):
                buckets[reason, value].append(aid)
        pick = picks.get(aid, "")
        if pick.startswith(("musicbrainz:", "discogs:")):
            buckets["selection", pick].append(aid)
        barcode = _common(tracks, "BARCODE").replace(" ", "").replace("-", "")
        titles = tuple(normalized(T.get_first(t.current_tags, "TITLE")) for t in tracks)
        if re.fullmatch(r"[0-9]{8,14}", barcode) and barcode.strip("0") and all(titles):
            buckets["barcode", barcode, titles].append(aid)
        artist = _common(tracks, "ALBUMARTIST") or _common(tracks, "ARTIST")
        album = _common(tracks, "ALBUM")
        if artist and album:
            buckets["metadata", artist, album].append(aid)

    evidence: dict[tuple[int, ...], list[str]] = defaultdict(list)
    for key, ids in buckets.items():
        if len(ids) > 1:
            evidence[tuple(ids)].append(key[0])
    result = []
    for ids, reasons in evidence.items():
        versions = [by_album[i] for i in ids]
        if len({len(v) for v in versions}) == 1 and all(
            min(t.duration for t in ts) > 0
            and max(t.duration for t in ts) - min(t.duration for t in ts) <= 2
            for ts in zip(*versions, strict=True)
        ):
            reasons.append("durations")
        result.append({"album_ids": list(ids), "reasons": reasons})
    return result


def _load(session: Session, ws: Workspace) -> tuple[dict[int, list[Track]], list[dict[str, Any]]]:
    albums: dict[int, list[Track]] = defaultdict(list)
    for t in session.exec(
        select(Track)
        .where(Track.workspace_id == ws.id)
        .order_by(col(Track.album_id), col(Track.position))
    ):
        albums[t.album_id].append(t)
    for tracks in albums.values():
        tracks.sort(key=track_order_key)
    picks = {
        p.album_id: p.release
        for p in session.exec(select(AlbumRelease).where(AlbumRelease.workspace_id == ws.id))
    }
    return albums, _matches(albums, picks)


def groups(session: Session, ws: Workspace) -> list[dict[str, Any]]:
    return _load(session, ws)[1]


def comparison(session: Session, ws: Workspace) -> dict[str, Any]:
    albums, matches = _load(session, ws)
    ids = {aid for m in matches for aid in m["album_ids"]}
    covers = {i: next((h for t in albums[i] if (h := front_hash(t))), None) for i in ids}
    hashes = {h for h in covers.values() if h}
    sizes = (
        {
            p.hash: [p.width, p.height]
            for p in session.exec(select(Picture).where(col(Picture.hash).in_(hashes)))
        }
        if hashes
        else {}
    )
    details = {}
    audio_ids: dict[tuple[str, int, int, int], int] = {}
    for aid in ids:
        tracks = albums[aid]
        details[aid] = {
            "bytes": sum(t.size for t in tracks),
            "cover": sizes.get(covers[aid] or ""),
            "tracks": [
                {
                    "disc": effective_disc(t) or 1,
                    "number": T.leading_int(T.get_first(t.current_tags, "TRACKNUMBER")),
                    "title": T.get_first(t.current_tags, "TITLE") or t.rel_path.rsplit("/", 1)[-1],
                    "duration": t.duration,
                    "audio": audio_ids.setdefault(sig, len(audio_ids) + 1)
                    if (sig := _audio(t))
                    else None,
                }
                for t in tracks
            ],
        }
    return {"workspace_id": ws.id, "groups": matches, "albums": details}
