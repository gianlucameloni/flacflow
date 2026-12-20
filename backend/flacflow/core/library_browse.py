"""Queries across the persistent library, with filters matched against the same track."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated, Any, Literal, get_args

import mutagen
from pydantic import BaseModel, Field, StringConstraints, field_validator
from sqlalchemy import func, or_
from sqlmodel import Session, col, select

from ..db.models import LibraryAlbum, LibraryFolder, LibraryTrack, LibraryTrackValue
from ..i18n import LocalizedValueError, Msg
from . import library_media, library_stats, tag_schema
from .library import Access, album_view, track_view
from .library_credits import ROLE_FIELDS
from .library_formats import Variant, grouped, selected_ids
from .scan import natural_key
from .versions import normalized

FACETS = ("artist", "genre", "year", "label", "format", "resolution", "source", "missing")
TagField = Literal["genre", "albumartist", "year", "composer", "work", "performer", "conductor", "grouping", "label"]
ArtistRole = Literal["main_artist", "guest_artist", "credit"]
_DRILL_FIELDS = frozenset((*ROLE_FIELDS, *get_args(TagField), *get_args(ArtistRole)))
Value = Annotated[str, StringConstraints(max_length=1000)]


class Browse(BaseModel):
    metric: Value = ""
    preferred_format: Literal["", "FLAC", "ALAC", "MP3", "Opus", "AAC", "Vorbis"] = ""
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
    offset: int = Field(0, ge=0)
    limit: int = Field(50, ge=1, le=100)


class GroupPage(Page):
    value_search: str = Field("", max_length=300)


class Queue(Browse):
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
        **track_view(track, available),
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
    groups = grouped(session, conditions, query.preferred_format)
    hidden = [variant.id for variants in groups.values() for variant in variants[1:]]
    if hidden:
        conditions.append(col(LibraryAlbum.id).not_in(selected_ids(hidden)))
    return groups


def albums(session: Session, access: Access, query: Page) -> dict[str, Any]:
    conditions = _conditions(session, query)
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
    roots: dict[int | None, Path | None] = {}
    available = set()
    for track, album, folder in session.exec(_track_rows().where(*conditions, col(LibraryAlbum.id).in_(ids))):
        if album.id not in available and _available(access, roots, folder, track):
            available.add(album.id)
    return {"items": [
        {**album_view(album, folder, album.id in available), "matched_tracks": count, "year": album_year,
         "variants": [{"id": v.id, "codec": v.codec} for v in groups.get(album.id, [])]}
        for album, folder, count, _, album_year in rows
    ], "total": total}


def tracks(session: Session, access: Access, query: Page) -> dict[str, Any]:
    conditions = _conditions(session, query)
    _format_groups(session, conditions, query)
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
    roots: dict[int | None, Path | None] = {}
    return {"items": [
        _track_item(track, album, folder, _available(access, roots, folder, track)) for track, album, folder in rows
    ], "total": total}


def facet_choices(session: Session) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = {field: [] for field in FACETS}
    rows = session.exec(
        select(LibraryTrackValue.field, LibraryTrackValue.key, func.min(LibraryTrackValue.value), func.count())
        .where(col(LibraryTrackValue.field).in_(FACETS))
        .group_by(col(LibraryTrackValue.field), col(LibraryTrackValue.key))
        .order_by(col(LibraryTrackValue.key))
    )
    for field, key, value, count in rows:
        groups[field].append({"key": key, "value": value, "tracks": count})
    legacy = session.exec(select(func.count()).select_from(LibraryTrack).where(col(LibraryTrack.browse_tags).is_(None))).one()
    return {"facets": groups, "legacy_tracks": legacy}


def browse_values(session: Session, field: TagField | ArtistRole, query: GroupPage) -> dict[str, Any]:
    groups = (
        select(
            col(LibraryTrackValue.key).label("key"),
            func.min(LibraryTrackValue.value).label("value"),
            func.count().label("tracks"),
            func.count(func.distinct(LibraryTrack.album_id)).label("albums"),
        ).select_from(LibraryTrackValue).join(LibraryTrack).join(LibraryAlbum)
        .where(
            LibraryTrackValue.field == field,
            col(LibraryTrackValue.key).contains(normalized(query.value_search), autoescape=True),
            *_conditions(session, query),
        ).group_by(col(LibraryTrackValue.key)).subquery()
    )
    total = session.exec(select(func.count()).select_from(groups)).one()
    rows = session.exec(
        select(groups.c.key, groups.c.value, groups.c.tracks, groups.c.albums)
        .order_by(groups.c.key).offset(query.offset).limit(query.limit),
    )
    rows = rows.all()
    roles: dict[str, dict[str, int]] = {}
    if field == "credit" and rows:
        counts = session.exec(select(
            LibraryTrackValue.key, LibraryTrackValue.field, func.count(),
        ).select_from(LibraryTrackValue).join(LibraryTrack).join(LibraryAlbum).where(
            col(LibraryTrackValue.key).in_([r[0] for r in rows]),
            col(LibraryTrackValue.field).in_(ROLE_FIELDS), *_conditions(session, query),
        ).group_by(LibraryTrackValue.key, LibraryTrackValue.field))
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
    if album.metadata_key and folder.kind == "export":
        groups = grouped(session, [*conditions, LibraryAlbum.metadata_key == album.metadata_key],
                         query.preferred_format or "FLAC")
        variants = [{"id": v.id, "codec": v.codec} for group in groups.values()
                    if any(item.id == album.id for item in group) for v in group]
    values = [
        {**track_view(track, access.file(root, track.path, track.signature) is not None), "matched": track.id in matches,
         "tags": {**track.album_tags, **(track.browse_tags or {})}, "bitrate": track.bitrate,
         "bitrate_mode": track.bitrate_mode, "embedded_cover": track.embedded_cover}
        for track in rows
    ]
    return {
        "album": {**album_view(album, folder, any(v["available"] for v in values)), "matched_tracks": len(matches),
                  "variants": variants},
        "tracks": values,
    }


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
    return {"tags": tracks, "extras": extras, "album_fields": tag_schema.get_album_fields(session)}


def queue(session: Session, access: Access, query: Queue) -> dict[str, Any]:
    conditions = _conditions(session, query)
    _format_groups(session, conditions, query)
    if query.album_ids is not None:
        conditions.append(col(LibraryAlbum.id).in_(selected_ids(query.album_ids)))
    if query.track_ids is not None:
        conditions.append(col(LibraryTrack.id).in_(selected_ids(query.track_ids)))
    if query.scope == "albums":
        conditions = [col(LibraryAlbum.id).in_(
            select(LibraryTrack.album_id).join(LibraryAlbum).where(*conditions),
        )]
    roots: dict[int | None, Path | None] = {}
    rows = session.exec(_track_rows().where(*conditions).order_by(*_TRACK_ORDER)).yield_per(256)
    items = []
    skipped = 0
    for track, album, folder in rows:
        if _available(access, roots, folder, track):
            items.append(_track_item(track, album, folder, True))
        else:
            skipped += 1
    return {"items": items, "unavailable": skipped}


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
