"""Statistics over the export index, with the same stable filters for browsing and queues."""

from collections import defaultdict
from threading import Lock

from sqlalchemy import func
from sqlmodel import Session, col, select

from ..db.models import LibraryAlbum, LibraryFolder, LibraryTrack, LibraryTrackValue
from .library_formats import grouped, selected_ids

MUSIC = {"decade", "original_decade", "genre"}
FILES = {"format", "bitrate", "quality", "root", "copies"}
UNKNOWN = "?"


def metrics(track: dict, tags: dict) -> dict[str, list[str]]:
    codec, _, resolution = track["format"].partition(" ")
    result = {}
    for key, name in (("DATE", "decade"), ("ORIGINALDATE", "original_decade")):
        year = next((v[:4] for v in tags.get(key, []) if len(v) >= 4 and v[:4].isdecimal()), "")
        result[name] = [str(int(year) // 10 * 10) if year else UNKNOWN]
    if codec in {"MP3", "AAC", "Opus", "Vorbis"}:
        rate = track.get("bitrate")
        bucket = next((v for v in (96, 128, 160, 192, 256, 320) if rate and rate < v), None)
        label = {96: "<96", 128: "96–127", 160: "128–159", 192: "160–191",
                 256: "192–255", 320: "256–319"}.get(bucket, "320+" if rate else UNKNOWN)
        result["bitrate"] = [f"{label} kb/s {track.get('bitrate_mode') or ''}".strip() if rate else UNKNOWN]
    elif codec in {"FLAC", "ALAC", "AIFF", "WAVE", "WAV"}:
        result["quality"] = [resolution or UNKNOWN]
    return result


def _exports():
    return col(LibraryAlbum.folder_id).in_(select(LibraryFolder.id).where(LibraryFolder.kind == "export"))


def _versions(session: Session):
    groups = grouped(session, [_exports()], "FLAC")
    hidden = [a.id for variants in groups.values() for a in variants[1:]]
    mp3 = [a.id for variants in groups.values() if variants[0].codec == "FLAC"
           for a in variants if a.codec == "MP3"]
    return hidden, mp3


def condition(session: Session, metric: str):
    field, _, value = metric.partition(":")
    if field not in MUSIC | FILES:
        return False
    expr = _exports()
    if field == "root":
        return expr & (LibraryAlbum.folder_id == value)
    if field in MUSIC or field == "copies":
        hidden, mp3 = _versions(session)
        if field == "copies":
            return expr & col(LibraryAlbum.id).in_(selected_ids(mp3))
        expr &= col(LibraryAlbum.id).not_in(selected_ids(hidden))
    return expr & col(LibraryTrack.id).in_(select(LibraryTrackValue.track_id).where(
        LibraryTrackValue.field == field, LibraryTrackValue.key == value,
    ))


class SummaryCache:
    """Keep one summary per index. Scans commit the folder timestamp with their track changes."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._revision: tuple | None = None
        self._data: dict = {}

    def get(self, session: Session) -> dict:
        with self._lock:
            folders = select(
                LibraryFolder.id, LibraryFolder.scanned_at, LibraryFolder.track_count, LibraryFolder.album_count,
            ).where(LibraryFolder.kind == "export").order_by(LibraryFolder.id)
            revision = tuple(session.exec(folders))
            if revision != self._revision:
                self._data = summary(session)
                self._revision = revision
            return self._data


def summary(session: Session) -> dict:
    hidden, mp3 = _versions(session)
    files = _exports()
    music = files & col(LibraryAlbum.id).not_in(selected_ids(hidden))
    albums, tracks, duration = session.exec(select(
        func.count(func.distinct(LibraryTrack.album_id)), func.count(), func.sum(LibraryTrack.duration),
    ).select_from(LibraryTrack).join(LibraryAlbum).where(music)).one()
    artists = session.exec(select(func.count(func.distinct(LibraryTrackValue.key))).select_from(
        LibraryTrackValue).join(LibraryTrack).join(LibraryAlbum).where(music, LibraryTrackValue.field == "main_artist")).one()
    items, size, legacy = session.exec(select(
        func.count(), func.sum(LibraryTrack.size), func.count() - func.count(LibraryTrack.bitrate),
    ).select_from(LibraryTrack).join(LibraryAlbum).where(files)).one()
    groups = defaultdict(list)

    def add(field, key, label, count, total):
        groups[field].append(dict(metric=f"{field}:{key}", label=label.strip(), count=count, bytes=total))

    v = LibraryTrackValue
    for fields, scope in ((MUSIC, music), (FILES - {"root", "copies"}, files)):
        rows = session.exec(select(
            v.field, v.key, func.min(v.value), func.count(), func.sum(LibraryTrack.size),
        ).select_from(v).join(LibraryTrack).join(LibraryAlbum).where(
            scope, col(v.field).in_(fields),
        ).group_by(v.field, v.key).order_by(func.count().desc(), v.key))
        for row in rows:
            add(*row)
    for folder_id, path, count, total in session.exec(select(
        LibraryFolder.id, LibraryFolder.path, func.count(), func.sum(LibraryTrack.size),
    ).select_from(LibraryTrack).join(LibraryAlbum).join(LibraryFolder).where(
        LibraryFolder.kind == "export",
    ).group_by(LibraryFolder.id).order_by(LibraryFolder.path)):
        add("root", folder_id, path, count, total)
    if mp3:
        count, total = session.exec(select(func.count(), func.sum(LibraryTrack.size)).where(
            col(LibraryTrack.album_id).in_(selected_ids(mp3)))).one()
        add("copies", "mp3", "MP3", count, total)
    return dict(albums=albums, tracks=tracks, artists=artists, seconds=round(duration or 0),
                files=items, bytes=size or 0, legacy=legacy, groups=groups)
