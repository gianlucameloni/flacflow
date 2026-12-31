"""Queries across the persistent library, with filters matched against the same track."""

from __future__ import annotations

import json
import os
from collections.abc import Iterable
from pathlib import Path
from typing import Annotated, Any, Literal, get_args

import mutagen
from pydantic import BaseModel, Field, StringConstraints, field_validator
from sqlalchemy import Integer, cast, func, or_
from sqlmodel import Session, col, select

from ..db.models import EditionCopy, LibraryAlbum, LibraryFolder, LibraryTrack, LibraryTrackValue
from ..i18n import LocalizedValueError, Msg
from . import library_editions, library_media, library_stats, publication_view, tag_schema
from .library import Access, album_view, confirmed_missing, track_view
from .library_credits import ROLE_FIELDS
from .library_formats import Variant, grouped, linked_families, selected_ids, track_choices
from .scan import natural_key
from .versions import normalized

FACETS = ("artist", "genre", "year", "label", "format", "resolution", "source", "missing")
TagField = Literal["genre", "albumartist", "year", "composer", "work", "performer", "conductor", "grouping", "label"]
ArtistRole = Literal["main_artist", "guest_artist", "credit"]
_DRILL_FIELDS = frozenset((*ROLE_FIELDS, *get_args(TagField), *get_args(ArtistRole)))
Value = Annotated[str, StringConstraints(max_length=1000)]


PlaybackFormat = Literal["", "FLAC", "ALAC", "MP3", "Opus", "AAC", "Vorbis"]


class Browse(BaseModel):
    metric: Value = ""
    preferred_format: PlaybackFormat = "FLAC"
    q: str = Field("", max_length=300)
    folder_id: int | None = Field(None, ge=1)
    artist: list[Value] = Field(default_factory=list, max_length=100)
    genre: list[Value] = Field(default_factory=list, max_length=100)
    year: list[Value] = Field(default_factory=list, max_length=100)
    label: list[Value] = Field(default_factory=list, max_length=100)
    format: list[Value] = Field(default_factory=list, max_length=100)
    resolution: list[Value] = Field(default_factory=list, max_length=100)
    source: list[Value] = Field(default_factory=list, max_length=100)
    missing: list[Value] = Field(default_factory=list, max_length=100)
    drill: list[Value] = Field(default_factory=list, max_length=6)
    directory: str | None = Field(None, max_length=4096)

    @field_validator("drill")
    @classmethod
    def validate_drill(cls, values: list[str]) -> list[str]:
        for entry in values:
            field, _, value = entry.partition(":")
            if field not in _DRILL_FIELDS or not normalized(value):
                raise LocalizedValueError(Msg("library.invalid_filter"))
        return values


class Page(Browse):
    edition_profile: int | None = Field(None, ge=1, le=2**53 - 1)
    offset: int = Field(0, ge=0)
    limit: int = Field(50, ge=1, le=100)


class GroupPage(Page):
    value_search: str = Field("", max_length=300)


class Queue(Browse):
    edition_profile: int | None = Field(None, ge=1, le=2**53 - 1)
    album_ids: list[int] | None = None
    track_ids: list[int] | None = None
    scope: Literal["matches", "albums"] = "matches"


def genre_spellings(session: Session) -> list[dict[str, Any]]:
    """Count indexed albums per spelling, keeping case variants separate unlike the browse facets."""
    value = LibraryTrackValue
    count = func.count(col(LibraryTrack.album_id).distinct())
    query = (
        select(value.value, count)
        .join(LibraryTrack, col(LibraryTrack.id) == col(value.track_id))
        .where(value.field == "genre")
        .group_by(col(value.value))
        .order_by(count.desc(), col(value.value))
    )
    return [{"value": name, "albums": albums} for name, albums in session.exec(query)]


def _conditions(session: Session, query: Browse) -> list:
    conditions = [
        or_(func.instr(LibraryAlbum.search_text, term) > 0, func.instr(LibraryTrack.search_text, term) > 0)
        for term in dict.fromkeys(normalized(query.q).split())
    ]
    if query.metric:
        conditions.append(library_stats.condition(session, query.metric))
    if query.folder_id is not None:
        conditions.append(LibraryAlbum.folder_id == query.folder_id)
    if query.directory:
        prefix = query.directory.rstrip(os.sep) + os.sep
        conditions.append(col(LibraryTrack.path).startswith(prefix, autoescape=True))
    for facet in FACETS:
        values = {normalized(v) for v in getattr(query, facet)} - {""}
        if values:
            conditions.append(_facet_condition(facet, sorted(values)))
    for crumb in query.drill:
        facet, _, value = crumb.partition(":")
        conditions.append(_facet_condition(facet, [normalized(value)]))
    return conditions


def _facet_condition(facet: str, values: list[str]):
    return col(LibraryTrack.id).in_(
        select(LibraryTrackValue.track_id).where(
            LibraryTrackValue.field == facet,
            col(LibraryTrackValue.key).in_(values),
        ),
    )



def _track_rows():
    return (select(LibraryTrack, LibraryAlbum, LibraryFolder)
            .join(LibraryAlbum, col(LibraryAlbum.id) == col(LibraryTrack.album_id))
            .join(LibraryFolder, col(LibraryFolder.id) == col(LibraryAlbum.folder_id)))


_ALBUM_ORDER = (col(LibraryAlbum.artist_key), col(LibraryAlbum.title_key), col(LibraryAlbum.id))
_TRACK_ORDER = (
    *_ALBUM_ORDER, func.coalesce(LibraryTrack.disc, 1),
    func.coalesce(LibraryTrack.track, 10**9), col(LibraryTrack.path), col(LibraryTrack.id),
)


def _track_item(track: LibraryTrack, album: LibraryAlbum, folder: LibraryFolder, available: bool) -> dict[str, Any]:
    tags = track.browse_tags if track.browse_tags is not None else track.album_tags
    return {
        **track_view(track, available), "bitrate": track.bitrate, "bitrate_mode": track.bitrate_mode,
        "album": album_view(album, folder, available),
        "tags": tags,
    }


def _available(
    access: Access, roots: dict[int | None, Path | None], folder: LibraryFolder, track: LibraryTrack,
) -> bool:
    if folder.id not in roots:
        roots[folder.id] = access.indexed_root(folder)
    return access.file(roots[folder.id], track.path, track.signature) is not None


def _format_groups(session: Session, conditions: list, query: Browse) -> dict[int, list[Variant]]:
    if query.metric.partition(":")[0] in library_stats.FILES:
        return {}
    # Do not let implicit codec matching hide an explicitly selected edition.
    format_conditions = conditions
    if getattr(query, "edition_profile", None):
        linked = select(EditionCopy.album_id).where(
            col(EditionCopy.album_id).is_not(None), col(EditionCopy.family).in_(linked_families()),
        )
        format_conditions = [*conditions, col(LibraryAlbum.id).not_in(linked)]
    groups = grouped(session, format_conditions, query.preferred_format)
    hidden = [variant.id for variants in groups.values() for variant in variants[1:]]
    if hidden:
        conditions.append(col(LibraryAlbum.id).not_in(selected_ids(hidden)))
    return groups


def albums(session: Session, access: Access, query: Page) -> dict[str, Any]:
    conditions = _conditions(session, query)
    cards, displayed = {}, {}
    if query.edition_profile and not query.metric:
        cards, hidden, displayed = library_editions.representatives(
            session, conditions, query.edition_profile, query.preferred_format,
        )
        if hidden:
            conditions.append(col(LibraryAlbum.id).not_in(selected_ids(hidden)))
    groups = _format_groups(session, conditions, query)
    matches = (
        select(LibraryTrack.album_id, func.count().label("matched_tracks")).join(LibraryAlbum).where(*conditions)
        .group_by(col(LibraryTrack.album_id)).cte("matched_albums")
    )
    count_query = select(func.count()).select_from(matches)
    # Resolve years from the full album, even when the search matches just one track.
    year = (select(func.min(LibraryTrackValue.key)).select_from(LibraryTrack)
            .join(LibraryTrackValue).where(LibraryTrack.album_id == LibraryAlbum.id, LibraryTrackValue.field == "year")
            .correlate(LibraryAlbum).scalar_subquery().label("album_year"))
    discography = any(d.partition(":")[0] in get_args(ArtistRole) or d.partition(":")[0] in ROLE_FIELDS
                      for d in query.drill)
    order = (year.asc().nulls_last(), *_ALBUM_ORDER) if discography else _ALBUM_ORDER
    rows = session.exec(
        select(LibraryAlbum, LibraryFolder, matches.c.matched_tracks, count_query.scalar_subquery(), year).join(LibraryFolder)
        .join(matches, matches.c.album_id == col(LibraryAlbum.id))
        .order_by(*order).offset(query.offset).limit(query.limit)
    ).all()
    total = rows[0][3] if rows else (session.exec(count_query).one() if query.offset else 0)
    ids = [row[0].id for row in rows]
    groups.update(displayed)
    roots: dict[int | None, Path | None] = {}
    available = set()
    for track, album, folder in session.exec(_track_rows().where(*conditions, col(LibraryAlbum.id).in_(ids))):
        if album.id not in available and _available(access, roots, folder, track):
            available.add(album.id)
    return {"items": [
        {**cards.get(album.id, {}), **album_view(album, folder, album.id in available), "matched_tracks": count, "year": album_year,
         "variants": [{"id": v.id, "codec": v.codec, "format": v.display, "tracks": v.track_count} for v in groups.get(album.id, [])]}
        for album, folder, count, _, album_year in rows
    ], "total": total}


def tracks(session: Session, access: Access, query: Page) -> dict[str, Any]:
    conditions = _conditions(session, query)
    groups = _format_groups(session, conditions, query)
    # Reuse the text matches for the page and its total without materializing full track rows.
    if query.q.strip():
        matches = (select(LibraryTrack.id, func.count().over().label("total"))
                   .join(LibraryAlbum).where(*conditions).subquery())
        count_query = select(func.count()).select_from(matches)
        page = _track_rows().join(matches, matches.c.id == col(LibraryTrack.id))
        result = session.exec(page.add_columns(matches.c.total).order_by(
            *_TRACK_ORDER).offset(query.offset).limit(query.limit)).all()
        total = result[0][3] if result else (session.exec(count_query).one() if query.offset else 0)
        rows = [row[:3] for row in result]
    else:
        total = session.exec(select(func.count()).select_from(LibraryTrack).join(LibraryAlbum).where(*conditions)).one()
        rows = session.exec(_track_rows().where(*conditions).order_by(*_TRACK_ORDER).offset(query.offset).limit(query.limit))
    rows = list(rows)
    choices = track_choices({a.id: groups[a.id] for _, a, _ in rows if a.id in groups}, query.preferred_format)
    roots: dict[int | None, Path | None] = {}
    items = []
    for track, album, folder, copies in _playback_rows(session, rows, choices):
        item = _track_item(track, album, folder, _available(access, roots, folder, track))
        if copies:
            item["variants"] = copies
        items.append(item)
    return {"items": items, "total": total}


def _playback_rows(session: Session, rows, choices: dict[int, list[dict]]):
    """Substitute preferred files from shorter copies without changing album order."""
    replacements = [copies[0]["id"] for tid, copies in choices.items() if copies[0]["id"] != tid]
    others = {}
    if replacements:
        others = {row[0].id: row for row in session.exec(
            _track_rows().where(col(LibraryTrack.id).in_(selected_ids(replacements))))}
    for track, album, folder in rows:
        copies = choices.get(track.id, [])
        if copies and copies[0]["id"] in others:
            track, album, folder = others[copies[0]["id"]]
        yield track, album, folder, copies


def _tag_rows(groups: dict[int, list[Variant]], fields, conditions: list):
    """Count a credit on either copy once, even if the preferred file lacks that tag."""
    value = LibraryTrackValue
    track = LibraryTrack
    constraints = [col(value.field).in_(fields), *conditions]
    direct = select(value.field, value.key, value.value, value.track_id, track.album_id).select_from(
        value).join(track).join(LibraryAlbum).where(*constraints)
    if not groups:
        return direct.subquery()
    # Resolve duplicate IDs in bulk. Technical filters always describe physical files.
    mapping = [(tid, group[0].tracks[pos], aid) for aid, group in groups.items()
               for v in group[1:] for pos, tid in v.tracks.items()]
    rows = func.json_each(json.dumps(mapping)).table_valued("value")
    # Materialize once so SQLite can index the join instead of scanning JSON for each tag.
    copies = select(*[
        cast(func.json_extract(rows.c.value, f"$[{i}]"), Integer).label(name)
        for i, name in enumerate(("id", "track", "album"))
    ]).cte().prefix_with("MATERIALIZED")
    return select(
        value.field, value.key, value.value,
        func.coalesce(copies.c.track, value.track_id).label("track_id"),
        func.coalesce(copies.c.album, track.album_id).label("album_id"),
    ).select_from(value).join(track).join(LibraryAlbum).outerjoin(copies, (
        (copies.c.id == track.id) & col(value.field).not_in(("format", "resolution", "source", "missing"))
    )).where(*constraints).subquery()


def facet_choices(session: Session, preferred: str = "FLAC") -> dict[str, Any]:
    values = _tag_rows(grouped(session, [], preferred), FACETS, []).c
    groups: dict[str, list[dict[str, Any]]] = {field: [] for field in FACETS}
    rows = session.exec(
        select(values.field, values.key, func.min(values.value), func.count(func.distinct(values.track_id)))
        .group_by(values.field, values.key).order_by(values.key)
    )
    for field, key, value, count in rows:
        groups[field].append({"key": key, "value": value, "tracks": count})
    legacy = session.exec(select(func.count()).select_from(LibraryTrack).where(col(LibraryTrack.browse_tags).is_(None))).one()
    return {"facets": groups, "legacy_tracks": legacy}


def browse_values(session: Session, field: TagField | ArtistRole, query: GroupPage) -> dict[str, Any]:
    conditions = _conditions(session, query)
    variants = _format_groups(session, conditions.copy(), query)
    values = _tag_rows(variants, [field], conditions).c
    groups = select(
        values.key, func.min(values.value).label("value"),
        func.count(func.distinct(values.track_id)).label("tracks"),
        func.count(func.distinct(values.album_id)).label("albums"),
    ).where(values.key.contains(normalized(query.value_search), autoescape=True)).group_by(values.key).subquery()
    total = session.exec(select(func.count()).select_from(groups)).one()
    rows = session.exec(
        select(groups.c.key, groups.c.value, groups.c.tracks, groups.c.albums)
        .order_by(groups.c.key).offset(query.offset).limit(query.limit),
    ).all()
    roles: dict[str, dict[str, int]] = {}
    if field == "credit" and rows:
        credits = _tag_rows(variants, ROLE_FIELDS, conditions).c
        counts = session.exec(select(
            credits.key, credits.field, func.count(func.distinct(credits.track_id)),
        ).where(credits.key.in_([r[0] for r in rows])).group_by(credits.key, credits.field))
        for key, role, count in counts:
            roles.setdefault(key, {})[role] = count
    return {"items": [{"key": key, "value": value, "tracks": tracks, "albums": albums,
                       **({"roles": roles.get(key, {})} if field == "credit" else {})}
                      for key, value, tracks, albums in rows], "total": total}


def browse_folders(session: Session, query: Browse) -> dict[str, Any]:
    conditions = _conditions(session, query)
    if query.folder_id is None:
        roots = session.exec(
            select(LibraryFolder.id, LibraryFolder.path, func.count(), func.count(func.distinct(LibraryTrack.album_id)))
            .select_from(LibraryTrack).join(LibraryAlbum).join(LibraryFolder).where(*conditions)
            .group_by(col(LibraryFolder.id), col(LibraryFolder.path)).order_by(col(LibraryFolder.path))
        )
        return {"items": [{"folder_id": folder_id, "path": path, "name": path, "tracks": tracks, "albums": albums}
                          for folder_id, path, tracks, albums in roots]}
    root = session.get(LibraryFolder, query.folder_id)
    if root is None:
        return {"items": []}
    directory = Path(query.directory or root.path)
    if not directory.is_relative_to(Path(root.path)) or ".." in directory.parts:
        return {"items": []}
    prefix = str(directory).rstrip(os.sep) + os.sep
    relative = func.substr(LibraryTrack.path, len(prefix) + 1)
    delimiter = func.instr(relative, os.sep)
    name = func.substr(relative, 1, delimiter - 1).label("name")
    dirs = session.exec(
        select(name, func.count(), func.count(func.distinct(LibraryTrack.album_id)))
        .select_from(LibraryTrack).join(LibraryAlbum)
        .where(*conditions, col(LibraryTrack.path).startswith(prefix, autoescape=True), delimiter > 0)
        .group_by(name).order_by(func.lower(name), name)
    )
    return {"items": [{"folder_id": root.id, "path": str(directory / name), "name": name, "tracks": tracks, "albums": albums}
                      for name, tracks, albums in dirs]}


def _album_quality(session: Session, album_ids: list[int]) -> dict[int, dict]:
    """Report each property only when every track of that copy shares it."""
    tracks = session.exec(select(
        LibraryTrack.album_id, LibraryTrack.format, LibraryTrack.sample_rate, LibraryTrack.bitrate, LibraryTrack.bitrate_mode,
    ).where(col(LibraryTrack.album_id).in_(album_ids)))
    result = {}
    for aid, fmt, rate, bitrate, mode in tracks:
        codec, _, resolution = fmt.partition(" ")
        depth = resolution.partition("/")[2] or None
        values = {"codec": codec, "sample_rate": rate, "depth": depth,
                  "bitrate": bitrate or None, "bitrate_mode": mode}
        common = result.setdefault(aid, values)
        for key, value in values.items():
            if value != common[key]:
                common[key] = None
    return result


def detail(session: Session, access: Access, album: LibraryAlbum, folder: LibraryFolder, query: Browse) -> dict[str, Any]:
    conditions = _conditions(session, query)
    rows = sorted(
        session.exec(select(LibraryTrack).where(LibraryTrack.album_id == album.id)),
        key=lambda tr: (tr.disc or 1, tr.track or 10**9, natural_key(tr.path)),
    )
    matches = set(session.exec(
        select(LibraryTrack.id).join(LibraryAlbum).where(LibraryTrack.album_id == album.id, *conditions),
    ))
    root = access.indexed_root(folder)
    variants = []
    choices = {}
    if album.metadata_key and folder.kind == "export":
        groups = grouped(session, [*conditions, LibraryAlbum.metadata_key == album.metadata_key],
                         query.preferred_format or "FLAC")
        if album.id in groups and query.preferred_format:
            choices = track_choices({album.id: groups[album.id]}, query.preferred_format)
        variants = [{"id": v.id, "codec": v.codec, "format": v.display, "tracks": v.track_count} for group in groups.values()
                    if any(item.id == album.id for item in group) for v in group]

    def issue(track: LibraryTrack) -> str | None:
        if access.file(root, track.path, track.signature) is not None:
            return None
        if root is None:
            return "offline"
        if not access.recognized(session, folder):
            return "rootChanged"
        if access.file(root, track.path) is not None:
            return "changed"
        return "missing" if confirmed_missing(access, folder, track.path) else "unreadable"

    values = []
    for track in rows:
        reason = issue(track)
        values.append({
            **track_view(track, reason is None), "issue": reason, "matched": track.id in matches,
            "tags": {**track.album_tags, **(track.browse_tags or {})}, "bitrate": track.bitrate,
            "bitrate_mode": track.bitrate_mode, "embedded_cover": track.embedded_cover,
        })
    # Keep file inspection tied to the opened copy even when playback can use a partial export.
    if choices:
        roots = {}
        by_id = {v["id"]: v for v in values}
        for track, source, parent, copies in _playback_rows(session, [(tr, album, folder) for tr in rows], choices):
            if source.id != album.id and _available(access, roots, parent, track):
                original = next(c["id"] for c in copies if c["album_id"] == album.id)
                by_id[original]["playback"] = _track_item(track, source, parent, True)
    return {
        "album": {**album_view(album, folder, any(v["available"] for v in values)), "matched_tracks": len(matches),
                  "variants": variants, "publication": publication_view.summary([t.album_tags for t in rows])},
        "quality": _album_quality(session, [v["id"] for v in variants] or [album.id]),
        "tracks": values,
    }


def _track_artist_id(tags: dict[str, list[str]] | None, name: str) -> str | None:
    if tags:
        artists, values = tags.get("ARTIST", []), tags.get("MUSICBRAINZ_ARTISTID", [])
        if len(artists) == len(values) == 1 and normalized(artists[0]) == name:
            return library_media.musicbrainz_id(values[0])
    return None


def _credited_id(tracks: Iterable[LibraryTrack], name: str) -> str | None:
    """The MusicBrainz ID that tracks credited to this artist alone agree on."""
    ids = {mbid for track in tracks if (mbid := _track_artist_id(track.browse_tags, name))}
    return ids.pop() if len(ids) == 1 else None


def album_seed(session: Session, album: LibraryAlbum) -> dict[str, Any]:
    tracks = session.exec(select(LibraryTrack).where(LibraryTrack.album_id == album.id).order_by(col(LibraryTrack.id))).all()
    recordings = [mbid for track in tracks for value in (track.browse_tags or {}).get("MUSICBRAINZ_TRACKID", [])
                  if (mbid := library_media.musicbrainz_id(value))]
    artist = album.artist.split(" · ")[0]  # joint albums start from the first credited artist
    return {"title": album.title, "artist": artist, "group": album.release_group_id,
            "recordings": recordings, "artist_id": _credited_id(tracks, normalized(artist))}


def artist_seed(session: Session, artist: str) -> dict[str, Any] | None:
    """The indexed name of a main artist, with a few of their albums to tell namesakes apart."""
    key = normalized(artist)
    rows = session.exec(
        select(LibraryTrack, LibraryAlbum, LibraryTrackValue.value).join(LibraryAlbum)
        .join(LibraryTrackValue, col(LibraryTrackValue.track_id) == col(LibraryTrack.id))
        .where(LibraryTrackValue.field == "main_artist", LibraryTrackValue.key == key)
        .order_by(col(LibraryAlbum.id), col(LibraryTrack.id)).limit(500)
    ).all()
    if not rows:
        return None
    albums = dict.fromkeys((album.title, album.release_group_id) for _, album, _ in rows)
    # Albums with an ID need no title search, so try them first.
    return {"name": rows[0][2], "artist_id": _credited_id((track for track, _, _ in rows), key),
            "albums": sorted(albums, key=lambda entry: entry[1] is None)[:3]}


def album_metadata(session: Session, access: Access, album: LibraryAlbum, folder: LibraryFolder) -> dict[str, Any]:
    """Only indexed, unchanged audio files may supply live tags. Missing reads are explicit."""
    root = access.indexed_root(folder)
    directories = {Path(album.folder)}
    tracks = {}
    for track in session.exec(select(LibraryTrack).where(LibraryTrack.album_id == album.id)):
        tracks[track.id] = None
        path = access.file(root, track.path, track.signature)
        if path is None:
            continue
        directories.add(path.parent)
        try:
            tags = library_media.file_tags(path)
            if access.file(root, track.path, track.signature) is not None:
                tracks[track.id] = tags
        except (OSError, ValueError, mutagen.MutagenError):
            continue
    extras = []
    for directory in sorted(directories):
        if not access.directory(root, directory):
            continue
        try:
            for file in sorted(directory.iterdir()):
                if file.name.startswith(".") or file.suffix.lower() not in {
                    ".cue", ".pdf", ".log", ".txt", ".lrc", ".jpg", ".jpeg", ".png", ".webp", ".m3u", ".m3u8",
                }:
                    continue
                if access.file(root, str(file)) is not None:
                    extras.append({"path": str(file), "size": file.lstat().st_size})
        except OSError:
            continue
    schema = tag_schema.get_schema(session)
    return {"tags": tracks, "extras": extras, "album_fields": schema["album"],
            "policy": tag_schema.metadata_policy(schema)}


def queue(session: Session, access: Access, query: Queue) -> dict[str, Any]:
    conditions = _conditions(session, query)
    blocked = []
    if query.edition_profile and not query.metric and query.track_ids is None:
        cards, hidden, _ = library_editions.representatives(
            session, conditions, query.edition_profile, query.preferred_format,
        )
        blocked = [aid for aid, info in cards.items() if info["favorite_missing"]
                   and (query.album_ids is None or aid in query.album_ids)]
        if hidden or blocked:
            conditions.append(col(LibraryAlbum.id).not_in(selected_ids(hidden + blocked)))
    groups = _format_groups(session, conditions, query)
    if query.album_ids is not None:
        representatives = {v.id: aid for aid, group in groups.items() for v in group}
        albums = {representatives.get(i, i) for i in query.album_ids}
        conditions.append(col(LibraryAlbum.id).in_(selected_ids(list(albums))))
        groups = {aid: groups[aid] for aid in albums if aid in groups}
    # A resume request can refer to a different copy of the same track.
    single_album = query.album_ids is not None and len(query.album_ids) == 1
    needed = {aid: group for aid, group in groups.items() if single_album or group[-1].track_count < group[0].track_count}
    choices = track_choices(needed, query.preferred_format)
    if query.track_ids is not None:
        original = {tid: group[0].tracks[pos] for group in groups.values() for v in group[1:] for pos, tid in v.tracks.items()}
        conditions.append(col(LibraryTrack.id).in_(selected_ids([original.get(i, i) for i in query.track_ids])))
    if query.scope == "albums":
        conditions = [col(LibraryAlbum.id).in_(
            select(LibraryTrack.album_id).join(LibraryAlbum).where(*conditions),
        )]
    roots: dict[int | None, Path | None] = {}
    rows = session.exec(_track_rows().where(*conditions).order_by(*_TRACK_ORDER)).yield_per(256)
    items = []
    skipped = len(blocked)
    for track, album, folder, copies in _playback_rows(session, rows, choices):
        if _available(access, roots, folder, track):
            item = _track_item(track, album, folder, True)
            if single_album and copies:
                item["variants"] = copies
            items.append(item)
        else:
            skipped += 1
    return {"items": items, "unavailable": skipped}


def inspect_all(engine, access: Access, job) -> None:
    """One duplicate lookup for the scan. Release the database between filesystem batches."""
    with Session(engine) as session:
        job.total = session.exec(select(func.count()).select_from(LibraryTrack)).one()
        repeated = set(session.exec(
            select(LibraryTrack.audio_key).where(col(LibraryTrack.audio_key).is_not(None))
            .group_by(col(LibraryTrack.audio_key)).having(func.count() > 1)
        ))
    cursor = 0
    roots = {}
    while not job.stop.is_set():
        with Session(engine) as session:
            rows = session.exec(
                select(LibraryTrack.id, LibraryTrack.path, LibraryTrack.signature, LibraryTrack.audio_key, LibraryFolder)
                .join(LibraryAlbum, col(LibraryAlbum.id) == col(LibraryTrack.album_id))
                .join(LibraryFolder, col(LibraryFolder.id) == col(LibraryAlbum.folder_id))
                .where(LibraryTrack.id > cursor).order_by(col(LibraryTrack.id)).limit(500)
            ).all()
        if not rows:
            break
        for cursor, path, signature, key, folder in rows:
            if job.stop.is_set():
                return
            if folder.id not in roots:
                roots[folder.id] = access.indexed_root(folder)
            available = access.file(roots[folder.id], path, signature) is not None
            duplicate = key if key and key in repeated else None
            if not available or duplicate:
                job.rows.append(dict(id=cursor, path=path, available=available, duplicate=duplicate))
            job.done += 1


def inspect_index(session: Session, access: Access, cursor: int) -> dict[str, Any]:
    """Bound each batch of filesystem checks. Use only indexed FLAC signatures for duplicate hints."""
    batch = 200
    rows = session.exec(_track_rows().where(LibraryTrack.id > cursor).order_by(col(LibraryTrack.id)).limit(batch + 1)).all()
    page = rows[:batch]
    keys = {track.audio_key for track, _, _ in page if track.audio_key}
    repeated = set(session.exec(
        select(LibraryTrack.audio_key).where(col(LibraryTrack.audio_key).in_(keys))
        .group_by(col(LibraryTrack.audio_key)).having(func.count() > 1)
    )) if keys else set()
    roots: dict[int | None, Path | None] = {}
    findings = []
    for track, _, folder in page:
        available = _available(access, roots, folder, track)
        duplicate = track.audio_key if track.audio_key in repeated else None
        if not available or duplicate:
            findings.append({"id": track.id, "path": track.path, "available": available, "duplicate": duplicate})
    return {"cursor": page[-1][0].id if len(rows) > batch else None, "checked": len(page), "items": findings}


def attach_local_albums(session: Session, items: list[dict[str, Any]]) -> None:
    """Match the ranked list against indexed main credits and release groups, without opening files."""
    if not items:
        return
    names = {normalized(item["artist"]) for item in items}
    groups = {item["id"] for item in items if item["album"] and item["id"]}
    by_group: dict[str, list[LibraryAlbum]] = {}
    if groups:
        for album in session.exec(select(LibraryAlbum).where(col(LibraryAlbum.release_group_id).in_(groups))):
            by_group.setdefault(album.release_group_id, []).append(album)
    rows = session.exec(
        select(LibraryTrackValue.key, LibraryAlbum, LibraryTrack.browse_tags)
        .select_from(LibraryTrackValue).join(LibraryTrack, col(LibraryTrack.id) == LibraryTrackValue.track_id)
        .join(LibraryAlbum, col(LibraryAlbum.id) == LibraryTrack.album_id)
        .where(LibraryTrackValue.field == "main_artist", col(LibraryTrackValue.key).in_(names))
    )
    albums: dict[str, dict[int, LibraryAlbum]] = {}
    credits: dict[tuple[str, int], set[str]] = {}
    for key, album, tags in rows:
        albums.setdefault(key, {})[album.id] = album
        ids = credits.setdefault((key, album.id), set())
        if artist_id := _track_artist_id(tags, key):
            ids.add(artist_id)
    for item in items:
        key, title, mbid = normalized(item["artist"]), normalized(item["album"]), item["id"]
        candidates = list(albums.get(key, {}).values())
        if title:
            same = [a for a in candidates if a.title_key == title]
            known = {a.release_group_id for a in same if a.release_group_id}
            matches = by_group.get(mbid, [])
            artist_ids = {value for a in same for value in credits[key, a.id]}
            suggestions = {i["id"] for i in items if normalized(i["artist"]) == key and normalized(i["album"]) == title}
            if not matches and len(suggestions) == 1 and len(artist_ids) <= 1 and len(known) <= 1 and (not mbid or not known):
                matches = same
        else:
            identities = {value for a in candidates for value in credits[key, a.id]}
            ambiguous = len(identities) > 1 or sum(normalized(i["artist"]) == key for i in items) > 1
            matches = [a for a in candidates if
                       (mbid and credits[key, a.id] == {mbid}) or
                       (not ambiguous and (not mbid or not identities or identities == {mbid}))]
        item["local"] = [
            {"id": a.id, "title": a.title, "edition": a.edition, "formats": a.formats,
             "cover": bool(a.cover_path or a.cover_audio)}
            for a in sorted(matches, key=lambda a: (a.title_key, a.id))
        ]
