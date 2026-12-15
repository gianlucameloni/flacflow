"""Optional format grouping only affects views. Never collapse uncertain editions or reference folders."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import func
from sqlmodel import Session, col, select

from ..db.models import LibraryAlbum, LibraryFolder, LibraryTrack
from .versions import normalized

PREFERENCE = ("FLAC", "ALAC", "Vorbis", "Opus", "AAC", "MP3")


@dataclass(frozen=True)
class Variant:
    id: int
    codec: str
    track_count: int
    edition: str | None
    release: str | None
    source: str | None
    provider: str | None


def _compatible(group: list[Variant]) -> bool:
    if len(group) < 2 or len({a.codec for a in group}) != len(group):
        return False
    return all(len({normalized(value) for value in field if value}) <= 1 for field in (
        [a.edition for a in group], [a.release for a in group], [a.source for a in group],
        [a.provider for a in group],
    ))


def grouped(session: Session, conditions: list, preferred: str) -> dict[int, list[Variant]]:
    """Only group matching exports with a complete common tracklist and identical matched positions."""
    if not preferred:
        return {}
    album_ids = select(LibraryTrack.album_id).join(LibraryAlbum).where(*conditions)
    rows = session.exec(select(
        LibraryAlbum.id, LibraryAlbum.metadata_key, LibraryAlbum.formats, LibraryAlbum.track_count,
        LibraryAlbum.edition, LibraryAlbum.release_id, LibraryAlbum.source, LibraryAlbum.provider,
    ).join(LibraryFolder).where(
        LibraryFolder.kind == "export", col(LibraryAlbum.metadata_key).is_not(None),
        col(LibraryAlbum.id).in_(album_ids),
    ))
    candidates: dict[tuple[str, int], list[Variant]] = defaultdict(list)
    for aid, key, formats, count, edition, release, source, provider in rows:
        codecs = {f.split(" ")[0] for f in formats}
        if len(codecs) == 1 and codecs.issubset(PREFERENCE):
            candidates[key, count].append(Variant(aid, codecs.pop(), count, edition, release, source, provider))
    groups = [g for g in candidates.values() if _compatible(g)]
    if not groups:
        return {}
    ids = json.dumps([v.id for group in groups for v in group])
    matched = col(LibraryTrack.id).in_(select(LibraryTrack.id).join(LibraryAlbum).where(*conditions))
    tracks = session.exec(select(
        LibraryTrack.album_id, LibraryTrack.disc, LibraryTrack.track, LibraryTrack.title,
        LibraryTrack.artist, LibraryTrack.duration, matched,
    ).where(col(LibraryTrack.album_id).in_(select(func.json_each(ids).table_valued("value").c.value))))
    lists: dict[int, dict[tuple, float]] = defaultdict(dict)
    for aid, disc, number, title, artist, duration, hit in tracks:
        if number and title and duration > 0:
            lists[aid][disc or 1, number, normalized(title), normalized(artist), hit] = duration
    result = {}
    for group in groups:
        first = lists[group[0].id]
        if len(first) != group[0].track_count or not all(
            first.keys() == lists[v.id].keys() and all(abs(duration - lists[v.id][k]) <= 1 for k, duration in first.items())
            for v in group[1:]
        ):
            continue
        ranked = sorted(group, key=lambda a: (a.codec != preferred, PREFERENCE.index(a.codec)))
        result[ranked[0].id] = ranked
    return result


def selected_ids(ids: list[int]):
    # A single SQL parameter supports selections spanning any number of pages.
    return select(func.json_each(json.dumps(ids)).table_valued("value").c.value)
