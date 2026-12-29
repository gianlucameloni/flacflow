"""Format grouping only affects views. Never collapse uncertain editions or reference folders."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import func, literal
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
    release_group: str | None
    edition_tag: str | None
    tracks: dict[tuple[int, int], int] = field(default_factory=dict, compare=False, repr=False)


def _compatible(group: list[Variant]) -> bool:
    if len(group) < 2 or len({a.codec for a in group}) != len(group):
        return False
    if len({normalized(a.edition_tag) for a in group}) != 1:
        return False
    return all(len({normalized(value) for value in field if value}) <= 1 for field in (
        [a.edition for a in group], [a.release for a in group], [a.source for a in group],
        [a.provider for a in group], [a.release_group for a in group],
    ))


def grouped(session: Session, conditions: list, preferred: str, *, partial: bool = True) -> dict[int, list[Variant]]:
    """The first copy covers every position. Subsonic requires interchangeable whole albums."""
    if not preferred:
        return {}
    album_ids = select(LibraryTrack.album_id).join(LibraryAlbum).where(*conditions)
    rows = session.exec(select(
        LibraryAlbum.id, LibraryAlbum.metadata_key, LibraryAlbum.formats, LibraryAlbum.track_count,
        LibraryAlbum.edition, LibraryAlbum.release_id, LibraryAlbum.source, LibraryAlbum.provider, LibraryAlbum.release_group_id, LibraryAlbum.edition_tag,
    ).join(LibraryFolder).where(
        LibraryFolder.kind == "export", col(LibraryAlbum.metadata_key).is_not(None),
        col(LibraryAlbum.id).in_(album_ids) if conditions else True,
    ))
    candidates: dict[tuple[str, int], list[Variant]] = defaultdict(list)
    for aid, key, formats, count, edition, release, source, provider, release_group, edition_tag in rows:
        codecs = {f.split(" ")[0] for f in formats}
        if len(codecs) == 1 and codecs.issubset(PREFERENCE):
            variant = Variant(aid, codecs.pop(), count, edition, release, source, provider, release_group, edition_tag)
            candidates[key, 0 if partial else count].append(variant)
    groups = [g for g in candidates.values() if _compatible(g)]
    if not groups:
        return {}
    ids = json.dumps([v.id for group in groups for v in group])
    matched = (col(LibraryTrack.id).in_(select(LibraryTrack.id).join(LibraryAlbum).where(*conditions))
               if conditions else literal(True))
    tracks = session.exec(select(
        LibraryTrack.id, LibraryTrack.album_id, LibraryTrack.disc, LibraryTrack.track, LibraryTrack.title,
        LibraryTrack.artist, LibraryTrack.duration, matched,
    ).where(col(LibraryTrack.album_id).in_(select(func.json_each(ids).table_valued("value").c.value)))).yield_per(1024)
    lists: dict[int, dict[tuple[int, int], tuple[str, str, bool, float, int]]] = defaultdict(dict)
    for tid, aid, disc, number, title, artist, duration, hit in tracks:
        if number and title and duration > 0:
            lists[aid][disc or 1, number] = normalized(title), normalized(artist), hit, duration, tid
    result = {}
    for group in groups:
        ranked = sorted(group, key=lambda a: (-a.track_count, a.codec != preferred, PREFERENCE.index(a.codec)))
        first = lists[ranked[0].id]
        if any(len(lists[v.id]) != v.track_count for v in group):
            continue
        # A partial export must be a strict subset, never a competing tracklist.
        if any(pos not in first or first[pos][:3] != item[:3] or abs(first[pos][3] - item[3]) > 1
               for v in ranked[1:] for pos, item in lists[v.id].items()):
            continue
        for variant in ranked:
            variant.tracks.update((pos, item[4]) for pos, item in lists[variant.id].items())
        result[ranked[0].id] = ranked
    return result


def track_choices(groups: dict[int, list[Variant]], preferred: str) -> dict[int, list[dict]]:
    """Key by the representative track so paging and queue order follow one complete album."""
    result = {}
    for variants in groups.values():
        order = sorted(variants, key=lambda v: (v.codec != preferred, PREFERENCE.index(v.codec)))
        for position, tid in variants[0].tracks.items():
            result[tid] = [{"id": v.tracks[position], "codec": v.codec, "album_id": v.id}
                           for v in order if position in v.tracks]
    return result


def selected_ids(ids: list[int]):
    # A single SQL parameter supports selections spanning any number of pages.
    return select(func.json_each(json.dumps(ids)).table_valued("value").c.value)
