"""Format grouping only affects views. Never collapse uncertain editions or reference folders."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import func, literal
from sqlmodel import Session, col, select

from ..db.models import EditionCopy, EditionRejection, LibraryAlbum, LibraryFolder, LibraryTrack
from . import mastering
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
    barcode: str | None
    discogs: str | None
    display: str
    tracks: dict[tuple[int, int], int] = field(default_factory=dict, compare=False, repr=False)


def _compatible(group: list[Variant]) -> bool:
    if len(group) < 2 or len({a.codec for a in group}) != len(group):
        return False
    return all(len({normalized(value) for value in field if value}) <= 1 for field in (
        [a.edition for a in group], [a.release for a in group], [a.source for a in group],
        [a.provider for a in group], [a.release_group for a in group],
        [a.barcode for a in group], [a.discogs for a in group],
    ))


def linked_families():
    return select(EditionCopy.family).group_by(EditionCopy.family).having(func.count() > 1)


def _respect_decisions(session: Session, groups: list[list[Variant]]) -> list[list[Variant]]:
    # Dismissing a suggestion creates two singletons. Only a confirmed relationship
    # or a rejection between these specific formats overrides implicit grouping.
    ids = selected_ids([v.id for group in groups for v in group])
    linked = {aid: (family, edition) for aid, family, edition in session.exec(
        select(EditionCopy.album_id, EditionCopy.family, EditionCopy.edition)
        .where(col(EditionCopy.album_id).in_(ids), col(EditionCopy.family).in_(linked_families()))
    )}
    rejected = set(session.exec(select(EditionRejection.left_id, EditionRejection.right_id)
        .join(EditionCopy, col(EditionCopy.id) == col(EditionRejection.left_id))
        .where(col(EditionCopy.album_id).in_(ids))))
    copies = dict(session.exec(select(EditionCopy.album_id, EditionCopy.id)
                              .where(col(EditionCopy.album_id).in_(ids))).all()) if rejected else {}
    result = []
    for group in groups:
        if len({linked.get(v.id) for v in group}) > 1:
            continue
        if rejected and any((copies.get(a.id), copies.get(b.id)) in rejected for a in group for b in group):
            continue
        result.append(group)
    return result


def grouped(session: Session, conditions: list, preferred: str, *, partial: bool = True) -> dict[int, list[Variant]]:
    """The first copy covers every position. Subsonic requires interchangeable whole albums."""
    if not preferred:
        return {}
    album_ids = select(LibraryTrack.album_id).join(LibraryAlbum).where(*conditions)
    rows = session.exec(select(
        LibraryAlbum.id, LibraryAlbum.metadata_key, LibraryAlbum.formats, LibraryAlbum.track_count,
        LibraryAlbum.edition, LibraryAlbum.release_id, LibraryAlbum.source, LibraryAlbum.provider, LibraryAlbum.release_group_id,
        LibraryAlbum.edition_tag, LibraryAlbum.barcode_key, LibraryAlbum.discogs_id,
    ).join(LibraryFolder).where(
        LibraryFolder.kind == "export", col(LibraryAlbum.metadata_key).is_not(None),
        col(LibraryAlbum.id).in_(album_ids) if conditions else True,
    ))
    candidates: dict[tuple[str, str, int], list[Variant]] = defaultdict(list)
    for aid, key, formats, count, edition, release, source, provider, release_group, edition_tag, barcode, discogs in rows:
        codecs = {f.split(" ")[0] for f in formats}
        if len(codecs) == 1 and codecs.issubset(PREFERENCE):
            codec = codecs.pop()
            variant = Variant(aid, codec, count, edition, release, source, provider, release_group, barcode, discogs,
                              formats[0] if len(formats) == 1 else codec)
            candidates[key, normalized(edition_tag), 0 if partial else count].append(variant)
    groups = [g for g in candidates.values() if _compatible(g)]
    if not groups:
        return {}
    groups = _respect_decisions(session, groups)
    ids = json.dumps([v.id for group in groups for v in group])
    matched = (col(LibraryTrack.id).in_(select(LibraryTrack.id).join(LibraryAlbum).where(*conditions))
               if conditions else literal(True))
    tracks = session.exec(select(
        LibraryTrack.id, LibraryTrack.album_id, LibraryTrack.disc, LibraryTrack.track, LibraryTrack.title,
        LibraryTrack.artist, LibraryTrack.duration, matched, LibraryTrack.album_tags,
    ).where(col(LibraryTrack.album_id).in_(select(func.json_each(ids).table_valued("value").c.value)))).yield_per(1024)
    lists: dict[int, dict[tuple[int, int], tuple[str, str, bool, float, int]]] = defaultdict(dict)
    masters: dict[int, set[str]] = defaultdict(set)
    for tid, aid, disc, number, title, artist, duration, hit, tags in tracks:
        masters[aid].add(normalized(mastering.label(tags)))
        if number and title and duration > 0:
            lists[aid][disc or 1, number] = normalized(title), normalized(artist), hit, duration, tid
    result = {}
    for group in groups:
        if len(set().union(*(masters[v.id] for v in group))) != 1:
            continue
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
