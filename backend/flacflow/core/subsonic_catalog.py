"""Read the public export catalog from FlacFlow's persistent library index."""

from __future__ import annotations

import base64
import json
import unicodedata
from collections import defaultdict
from datetime import datetime
from functools import cached_property
from itertools import islice
from pathlib import Path

from sqlalchemy import Integer, cast, func, or_
from sqlmodel import Session, col, select

from ..db.models import LibraryAlbum, LibraryFolder, LibraryTrack, LibraryTrackValue
from ..settings import Settings
from .library import Access
from .library_formats import PREFERENCE, grouped
from .library_media import AUDIO_MIME
from .versions import normalized

_ARTIST_PREFIX = "artist-"
_EPOCH = "1970-01-01T00:00:00Z"
_ALBUM_ORDER = (col(LibraryAlbum.artist_key), col(LibraryAlbum.title_key), col(LibraryAlbum.id))
_SONG_ORDER = (
    *_ALBUM_ORDER, func.coalesce(LibraryTrack.disc, 1),
    func.coalesce(LibraryTrack.track, 10**9), col(LibraryTrack.id),
)


def export_root(access: Access, folder: LibraryFolder, *, track_only: bool = False) -> Path | None:
    if folder.kind != "export":
        return None
    root = access.track_root(folder) if track_only else access.indexed_root(folder)
    if root is not None and any(root.is_relative_to(path) for path in access.exports):
        return root
    return None


def _selected(ids):
    return select(func.json_each(json.dumps(list(ids))).table_valued("value").c.value)


def _integer(params: dict[str, str], key: str, default: int | None = None, *, minimum: int = 0) -> int:
    raw = params.get(key, default)
    if raw is None:
        raise ValueError(key)
    value = int(raw)
    if not minimum <= value <= 2**63 - 1:
        raise ValueError(key)
    return value


def _count(params: dict[str, str], key: str, default: int, *, limit: int = 500) -> int:
    return min(_integer(params, key, default), limit)


def _required(params: dict[str, str], key: str) -> str:
    if key not in params:
        raise ValueError(key)
    return params[key]


def _artist_id(key: str) -> str:
    return _ARTIST_PREFIX + base64.urlsafe_b64encode(key.encode()).decode().rstrip("=")


def _artist_key(artist_id: str) -> str:
    if not artist_id.startswith(_ARTIST_PREFIX):
        raise KeyError(artist_id)
    token = artist_id[len(_ARTIST_PREFIX):]
    try:
        key = base64.b64decode(token + "=" * (-len(token) % 4), altchars=b"-_", validate=True).decode()
    except ValueError as exc:
        raise KeyError(artist_id) from exc
    if _artist_id(key) != artist_id:
        raise KeyError(artist_id)
    return key


def _artist_item(key: str, name: str, count: int) -> dict:
    return {"id": _artist_id(key), "name": name or "Unknown Artist", "albumCount": count}


def _album_item(album: LibraryAlbum, duration: float, year: str | None, genre: str | None, created: str | None) -> dict:
    item = {
        "id": str(album.id), "name": album.title, "artist": album.artist or "Unknown Artist",
        "artistId": _artist_id(album.artist_key), "songCount": album.track_count,
        "duration": round(duration or 0), "created": created or _EPOCH,
    }
    if year:
        item["year"] = int(year)
    if genre:
        item["genre"] = genre
    if album.cover_path or album.cover_audio:
        item["coverArt"] = str(album.id)
    return item


def _album_child(album: dict) -> dict:
    return {**album, "isDir": True, "parent": album["artistId"], "title": album["name"], "album": album["name"]}


def _song_item(track: LibraryTrack, album: LibraryAlbum) -> dict:
    suffix = Path(track.path).suffix.lower()
    tags = track.browse_tags if track.browse_tags is not None else track.album_tags
    item = {
        "id": str(track.id), "parent": str(album.id), "albumId": str(album.id), "title": track.title,
        "album": album.title, "artist": track.artist or album.artist or "Unknown Artist", "isDir": False,
        "isVideo": False, "type": "music", "duration": round(track.duration), "size": track.size,
        "suffix": suffix[1:], "contentType": AUDIO_MIME.get(suffix, "application/octet-stream"),
    }
    if not track.artist or normalized(track.artist) == album.artist_key:
        item["artistId"] = _artist_id(album.artist_key)
    if album.cover_path or album.cover_audio:
        item["coverArt"] = str(album.id)
    if track.duration > 0:
        item["bitRate"] = round(track.size * 8 / track.duration / 1000)
    for key, value in (("track", track.track), ("discNumber", track.disc)):
        if value is not None:
            item[key] = value
    if genres := tags.get("GENRE"):
        item["genre"] = genres[0]
    if dates := tags.get("DATE"):
        year = dates[0][:4]
        if len(year) == 4 and year.isascii() and year.isdecimal() and not dates[0][4:5].isdecimal():
            item["year"] = int(year)
    return item


def _album_tag(field: str):
    return (
        select(func.min(LibraryTrackValue.value)).join(LibraryTrack)
        .where(LibraryTrack.album_id == col(LibraryAlbum.id), LibraryTrackValue.field == field)
        .correlate(LibraryAlbum).scalar_subquery()
    )


def _album_rows():
    duration = (
        select(func.sum(LibraryTrack.duration)).where(LibraryTrack.album_id == col(LibraryAlbum.id))
        .correlate(LibraryAlbum).scalar_subquery()
    )
    return select(LibraryAlbum, duration, _album_tag("year"), _album_tag("genre"), LibraryFolder.scanned_at).join(LibraryFolder)


def _song_rows():
    return select(LibraryTrack, LibraryAlbum).join(LibraryAlbum)


def _matching_tracks(field: str, *predicates):
    return select(LibraryTrackValue.track_id).where(LibraryTrackValue.field == field, *predicates)


def _genre_tracks(genre: str):
    return _matching_tracks("genre", LibraryTrackValue.key == normalized(genre))


class _Catalog:
    def __init__(self, session: Session, settings: Settings, preferred: str, folder_id: int | None = None,
                 *, access: Access | None = None):
        self.session = session
        self.access = access or Access(settings)
        self.preferred = preferred or PREFERENCE[0]
        folders = select(LibraryFolder).where(LibraryFolder.kind == "export").order_by(col(LibraryFolder.id))
        if folder_id is not None:
            folders = folders.where(LibraryFolder.id == folder_id)
        self.folders: dict[int, tuple[LibraryFolder, Path]] = {
            folder.id: (folder, root) for folder in session.exec(folders)
            # Keep indexed metadata visible during refresh. Media reads verify each file separately.
            if (root := export_root(self.access, folder, track_only=True)) is not None
        }
        self.in_exports = col(LibraryAlbum.folder_id).in_(_selected(self.folders))

    @cached_property
    def visible(self):
        groups = grouped(self.session, [self.in_exports], self.preferred, partial=False)
        hidden = [variant.id for group in groups.values() for variant in group[1:]]
        return self.in_exports & col(LibraryAlbum.id).not_in(_selected(hidden)) if hidden else self.in_exports

    def music_folders(self) -> dict:
        return {"musicFolder": [{"id": fid, "name": root.name or "Music"} for fid, (_, root) in self.folders.items()]}

    def artist_rows(self):
        return (
            select(LibraryAlbum.artist_key, func.min(LibraryAlbum.artist), func.count()).where(self.visible)
            .group_by(col(LibraryAlbum.artist_key)).order_by(col(LibraryAlbum.artist_key))
        )

    def artist_index(self, *, legacy: bool = False) -> dict:
        index = defaultdict(list)
        for key, name, count in self.session.exec(self.artist_rows()):
            letter = unicodedata.normalize("NFKD", key[:1] or "U")[0].upper()
            index[letter if letter.isalpha() else "#"].append(_artist_item(key, name, count))
        result = {"ignoredArticles": "", "index": [{"name": name, "artist": index[name]} for name in sorted(index)]}
        if legacy:
            result["lastModified"] = max((
                int(datetime.fromisoformat(folder.scanned_at).timestamp() * 1000)
                for folder, _ in self.folders.values() if folder.scanned_at
            ), default=0)
        return result

    def artist(self, artist_id: str) -> dict:
        key = _artist_key(artist_id)
        rows = self.session.exec(_album_rows().where(self.visible, LibraryAlbum.artist_key == key).order_by(*_ALBUM_ORDER))
        albums = [_album_item(*row) for row in rows.yield_per(256)]
        if not albums:
            raise KeyError(artist_id)
        return {**_artist_item(key, min(album["artist"] for album in albums), len(albums)), "album": albums}

    def album(self, album_id: int) -> dict:
        row = self.session.exec(_album_rows().where(self.in_exports, LibraryAlbum.id == album_id)).one_or_none()
        if row is None:
            raise KeyError(album_id)
        tracks = self.session.exec(select(LibraryTrack).where(LibraryTrack.album_id == album_id).order_by(
            func.coalesce(LibraryTrack.disc, 1), func.coalesce(LibraryTrack.track, 10**9), col(LibraryTrack.id),
        ))
        return {**_album_item(*row), "song": [_song_item(track, row[0]) for track in tracks.yield_per(256)]}

    def song(self, song_id: int) -> tuple[LibraryTrack, LibraryAlbum]:
        row = self.session.exec(_song_rows().where(self.in_exports, LibraryTrack.id == song_id)).one_or_none()
        if row is None:
            raise KeyError(song_id)
        return row

    def directory(self, params: dict[str, str]) -> dict:
        directory_id = _required(params, "id")
        if directory_id.startswith(_ARTIST_PREFIX):
            artist = self.artist(directory_id)
            return {"id": directory_id, "name": artist["name"], "child": [_album_child(a) for a in artist["album"]]}
        album = self.album(_integer(params, "id", minimum=1))
        return {"id": album["id"], "name": album["name"], "parent": album["artistId"], "child": album["song"]}

    def album_list(self, params: dict[str, str], *, legacy: bool = False) -> dict:
        kind = _required(params, "type")
        size = _count(params, "size", 10)
        offset = _integer(params, "offset", 0)
        rows = _album_rows().where(self.visible)
        match kind:
            case "newest":
                order = (col(LibraryAlbum.id).desc(),)
            case "alphabeticalByArtist":
                order = _ALBUM_ORDER
            case "alphabeticalByName":
                order = (col(LibraryAlbum.title_key), col(LibraryAlbum.artist_key), col(LibraryAlbum.id))
            case "random":
                order = (func.random(),)
            case "byYear":
                start = _integer(params, "fromYear")
                end = _integer(params, "toYear")
                year = cast(_album_tag("year"), Integer)
                rows = rows.where(year.between(min(start, end), max(start, end)))
                order = (year.desc() if start > end else year, *_ALBUM_ORDER)
            case "byGenre":
                tracks = _genre_tracks(_required(params, "genre"))
                rows = rows.where(col(LibraryAlbum.id).in_(
                    select(LibraryTrack.album_id).where(col(LibraryTrack.id).in_(tracks)),
                ))
                order = _ALBUM_ORDER
            case "frequent" | "recent" | "starred":
                return {"album": []}
            case _:
                raise ValueError("type")
        albums = [_album_item(*row) for row in self.session.exec(rows.order_by(*order).offset(offset).limit(size))]
        return {"album": [_album_child(album) for album in albums] if legacy else albums}

    def search(self, params: dict[str, str], *, legacy: bool = False) -> dict:
        query = _required(params, "query").strip()
        if query == '""':
            query = ""
        if len(query) > 500:
            raise ValueError("query")
        terms = list(dict.fromkeys(normalized(query).split()))
        # Symfonium requests 1,000 entries at a time for a full search3 sync.
        limit = 1000 if not legacy and not query else 500
        pages = {
            item: (_integer(params, f"{item}Offset", 0), _count(params, f"{item}Count", 20, limit=limit))
            for item in ("artist", "album", "song")
        }
        artists = self.artist_rows().where(*(
            col(LibraryAlbum.artist_key).contains(term, autoescape=True) for term in terms
        ))
        albums = _album_rows().where(self.visible, *(or_(
            col(LibraryAlbum.artist_key).contains(term, autoescape=True),
            col(LibraryAlbum.title_key).contains(term, autoescape=True),
        ) for term in terms)).order_by(*_ALBUM_ORDER)
        artist_offset, artist_count = pages["artist"]
        album_offset, album_count = pages["album"]
        song_offset, song_count = pages["song"]
        artist_results = [_artist_item(*row) for row in self.session.exec(artists.offset(artist_offset).limit(artist_count))]
        album_results = [_album_item(*row) for row in self.session.exec(albums.offset(album_offset).limit(album_count))]
        songs = self.search_songs(terms, song_offset, song_count)
        return {
            "artist": artist_results,
            "album": [_album_child(album) for album in album_results] if legacy else album_results,
            "song": songs,
        }

    def search_songs(self, terms: list[str], offset: int, count: int) -> list[dict]:
        rows = _song_rows().where(self.visible).order_by(*_SONG_ORDER)
        if not count:
            return []
        if not terms:
            return [_song_item(*row) for row in self.session.exec(rows.offset(offset).limit(count))]
        search_text = col(LibraryTrack.search_text)
        rows = rows.where(*(or_(
            search_text.contains(term, autoescape=True), search_text == "",
            col(LibraryAlbum.title_key).contains(term, autoescape=True),
            col(LibraryAlbum.artist_key).contains(term, autoescape=True),
        ) for term in terms))

        # The normalized index also includes paths. Keep only matches in public metadata.
        def matching_rows():
            for track, album in self.session.exec(rows).yield_per(256):
                text = " ".join((normalized(track.title), normalized(track.artist), album.title_key, album.artist_key))
                if all(term in text for term in terms):
                    yield track, album

        return [_song_item(*row) for row in islice(matching_rows(), offset, min(offset + count, 2**63 - 1))]

    def genres(self) -> dict:
        genre = col(LibraryTrackValue.key)
        rows = (
            select(func.min(LibraryTrackValue.value), func.count(), func.count(func.distinct(LibraryTrack.album_id)))
            .select_from(LibraryTrackValue).join(LibraryTrack).join(LibraryAlbum)
            .where(self.visible, LibraryTrackValue.field == "genre").group_by(genre).order_by(genre)
        )
        return {"genre": [{"value": name, "songCount": songs, "albumCount": albums}
                          for name, songs, albums in self.session.exec(rows)]}

    def songs_by_genre(self, params: dict[str, str]) -> dict:
        genre = _required(params, "genre")
        rows = _song_rows().where(self.visible, col(LibraryTrack.id).in_(_genre_tracks(genre)))
        rows = rows.order_by(*_SONG_ORDER).offset(_integer(params, "offset", 0)).limit(_count(params, "count", 10))
        return {"song": [_song_item(*row) for row in self.session.exec(rows)]}

    def random_songs(self, params: dict[str, str]) -> dict:
        rows = _song_rows().where(self.visible)
        if "genre" in params:
            rows = rows.where(col(LibraryTrack.id).in_(_genre_tracks(params["genre"])))
        year = cast(LibraryTrackValue.key, Integer)
        years = []
        if "fromYear" in params:
            years.append(year >= _integer(params, "fromYear"))
        if "toYear" in params:
            years.append(year <= _integer(params, "toYear"))
        if years:
            rows = rows.where(col(LibraryTrack.id).in_(_matching_tracks("year", *years)))
        rows = rows.order_by(func.random()).limit(_count(params, "size", 10))
        return {"song": [_song_item(*row) for row in self.session.exec(rows)]}

    def available(self, track: LibraryTrack, album: LibraryAlbum) -> bool:
        _, root = self.folders[album.folder_id]
        return self.access.file(root, track.path, track.signature) is not None


def catalog(session: Session, settings: Settings, method: str, params: dict[str, str], preferred: str,
            *, access: Access | None = None) -> dict[str, object]:
    folder_id = None
    if method in {"getArtists", "getIndexes", "getAlbumList", "getAlbumList2", "getRandomSongs", "getSongsByGenre",
                  "search2", "search3"} and "musicFolderId" in params:
        folder_id = _integer(params, "musicFolderId", minimum=1)
    index = _Catalog(session, settings, preferred, folder_id, access=access)
    match method:
        case "getMusicFolders":
            return {"musicFolders": index.music_folders()}
        case "getArtists":
            return {"artists": index.artist_index()}
        case "getIndexes":
            return {"indexes": index.artist_index(legacy=True)}
        case "getArtist":
            return {"artist": index.artist(_required(params, "id"))}
        case "getAlbum":
            return {"album": index.album(_integer(params, "id", minimum=1))}
        case "getSong":
            return {"song": _song_item(*index.song(_integer(params, "id", minimum=1)))}
        case "getMusicDirectory":
            return {"directory": index.directory(params)}
        case "getAlbumList":
            return {"albumList": index.album_list(params, legacy=True)}
        case "getAlbumList2":
            return {"albumList2": index.album_list(params)}
        case "search2":
            return {"searchResult2": index.search(params, legacy=True)}
        case "search3":
            return {"searchResult3": index.search(params)}
        case "getGenres":
            return {"genres": index.genres()}
        case "getSongsByGenre":
            return {"songsByGenre": index.songs_by_genre(params)}
        case "getRandomSongs":
            return {"randomSongs": index.random_songs(params)}
        case _:
            raise NotImplementedError(method)


def variants(session: Session, settings: Settings, song_id: int, preferred: str,
             *, access: Access | None = None) -> list[int]:
    index = _Catalog(session, settings, preferred, access=access)
    try:
        track, album = index.song(song_id)
    except KeyError:
        return []
    if not index.available(track, album):
        return []
    if not album.metadata_key or not track.track or track.duration <= 0:
        return [song_id]
    groups = grouped(session, [
        index.in_exports, LibraryAlbum.metadata_key == album.metadata_key, LibraryAlbum.track_count == album.track_count,
    ], index.preferred, partial=False)
    group = next((group for group in groups.values() if any(item.id == album.id for item in group)), None)
    if group is None:
        return [song_id]
    rows = _song_rows().where(
        col(LibraryTrack.album_id).in_([variant.id for variant in group]),
        LibraryTrack.track == track.track, func.coalesce(LibraryTrack.disc, 1) == (track.disc or 1),
    )
    key = normalized(track.title), normalized(track.artist)
    ids = {album.id: song_id}
    for candidate, source in session.exec(rows):
        if (source.id not in ids and (normalized(candidate.title), normalized(candidate.artist)) == key
                and index.available(candidate, source)):
            ids[source.id] = candidate.id
    return [ids[variant.id] for variant in group if variant.id in ids]
