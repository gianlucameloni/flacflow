"""Shared listening data for explicitly enabled Library playback."""

from __future__ import annotations

import hashlib
import logging
import os
import time
from collections import defaultdict
from datetime import UTC, datetime, tzinfo
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import Engine, delete, func
from sqlmodel import Session, col, select

from ..db.models import (
    LibraryAlbum,
    LibraryListen,
    LibraryListeningOptions,
    LibraryTrack,
    LibraryTrackValue,
)
from ..db.session import begin_write
from . import (
    lastfm,
    library,
    library_discovery,
    library_formats,
    library_playlist,
    library_shared,
    listening_profiles,
    subsonic_catalog,
)
from .versions import normalized

log = logging.getLogger(__name__)

# Browser reports use UUIDs. Subsonic submissions have always had this prefix.
SUBSONIC_PREFIX = "client-"
DAY_MS = 86_400_000
COMPLETE = 0.9
PAGE_SIZE = 25
DISCOVERY_SIZE = 8


def now_ms() -> int:
    return time.time_ns() // 1_000_000


def options(session: Session, profile_id: int = 1) -> LibraryListeningOptions:
    listening_profiles.require(session, profile_id)
    return session.get(LibraryListeningOptions, profile_id) or LibraryListeningOptions(id=profile_id)


def _cutoff(config: LibraryListeningOptions, now: int) -> int:
    return now - config.retention_days * DAY_MS if config.retention_days else 0


def _prune(session: Session, config: LibraryListeningOptions, now: int) -> None:
    if config.retention_days:
        session.exec(delete(LibraryListen).where(LibraryListen.profile_id == config.id, col(LibraryListen.played_at) < _cutoff(config, now)))


def prune(engine: Engine) -> None:
    with Session(engine) as session:
        begin_write(session)
        now = now_ms()
        for config in session.exec(select(LibraryListeningOptions)):
            _prune(session, config, now)
        session.commit()


def configure(session: Session, enabled: bool, retention_days: int, profile_id: int = 1) -> LibraryListeningOptions:
    begin_write(session)
    config = options(session, profile_id)
    now = now_ms()
    if config.enabled != enabled:
        config.generation += 1
        config.accept_since = now
    if enabled and config.started_at is None:
        config.started_at = now
    config.enabled, config.retention_days = enabled, retention_days
    _prune(session, config, now)
    session.add(config)
    session.commit()
    session.refresh(config)
    return config


def exclude(session: Session, username: str, excluded: bool, profile_id: int = 1) -> LibraryListeningOptions:
    begin_write(session)
    config = options(session, profile_id)
    other_devices = [device for device in config.excluded_devices if device != username]
    config.excluded_devices = [*other_devices, username] if excluded else other_devices
    session.add(config)
    session.commit()
    session.refresh(config)
    return config


def purge(session: Session, event_id: str | None = None, profile_id: int = 1) -> None:
    begin_write(session)
    config = options(session, profile_id)
    # In-flight reports for existing visits must not bring deleted rows back.
    config.generation += 1
    config.accept_since = now_ms()
    rows = delete(LibraryListen).where(LibraryListen.profile_id == profile_id)
    if profile_id == 1:
        lastfm.forget(session, event_id)
    if event_id is None:
        config.started_at = config.accept_since if config.enabled else None
    else:
        rows = rows.where(col(LibraryListen.id) == event_id)
    session.exec(rows)
    session.add(config)
    session.commit()


def _indexed_song(
    session: Session, access: library.Access, track_id: int, *, exports_only: bool,
) -> tuple[LibraryTrack, LibraryAlbum]:
    row = session.exec(
        library_playlist.indexed_tracks().where(col(LibraryTrack.id) == track_id)
    ).first()
    if row is not None:
        track, album, folder = row
        root = subsonic_catalog.export_root(access, folder, track_only=True) if exports_only else access.track_root(folder)
        if access.file(root, track.path, track.signature) is not None:
            return track, album
    raise FileNotFoundError(track_id)


def _entry(event_id: str, played_at: int, track: LibraryTrack, album: LibraryAlbum, profile_id: int = 1) -> LibraryListen:
    return LibraryListen(
        id=event_id, profile_id=profile_id, played_at=played_at, track_id=track.id, album_id=album.id, title=track.title,
        artist=track.artist or album.artist, album=album.title, album_artist=album.artist,
        disc=track.disc, track=track.track, duration=track.duration, source_format=track.format.partition(" ")[0] or None,
    )


def browser_report(
    session: Session, access: library.Access, event_id: str, track_id: int, generation: int, started_at: int,
    seconds: float, coverage: float, profile_id: int = 1,
) -> bool:
    """Save a report in the shared history and queue it for Last.fm, each only if enabled. ``True``: play queued."""
    begin_write(session)
    config = options(session, profile_id)
    now = now_ms()
    if config.generation != generation or started_at > now + 30_000:
        return False
    history = config.enabled and started_at >= _cutoff(config, now)
    scrobbling = profile_id == 1 and lastfm.accepts(session, started_at, now)
    if not history and not scrobbling:
        return False
    track, album = _indexed_song(session, access, track_id, exports_only=False)
    event = session.get(LibraryListen, event_id)
    if event is not None and (event.profile_id != profile_id or event.track_id != track_id or event.seconds is None):
        raise ValueError(event_id)
    event = event or _entry(event_id, min(started_at, now), track, album, profile_id)
    # Reports accumulate over a visit and can arrive twice or out of order.
    event.seconds = max(event.seconds or 0, seconds)
    event.coverage = max(event.coverage or 0, coverage)
    queued = scrobbling and lastfm.queue(session, lastfm.play_of(event, track, album), event.seconds)
    if history:
        session.add(event)
    session.commit()
    return queued


def now_playing(session: Session, access: library.Access, track_id: int, generation: int, profile_id: int = 1) -> dict[str, str] | None:
    """Details of the track to announce on Last.fm, or ``None`` when scrobbling is off. Nothing is stored."""
    if profile_id != 1 or not lastfm.active(session) or options(session).generation != generation:
        return None
    track, album = _indexed_song(session, access, track_id, exports_only=False)
    return lastfm.details(lastfm.play_of(_entry("", now_ms(), track, album), track, album))


def scrobble(
    session: Session, access: library.Access, username: str, reports: list[tuple[int, int | None]], profile_id: int = 1,
) -> None:
    begin_write(session)
    config = options(session, profile_id)
    # Report reasons only. Device names, track IDs, paths and play times stay private.
    if not config.enabled:
        log.info("Subsonic scrobble ignored: listening history disabled")
        return
    if username in config.excluded_devices:
        log.info("Subsonic scrobble ignored: device excluded")
        return
    now = now_ms()
    for track_id, played_at in reports:
        when = now if played_at is None else played_at
        if when < max(config.accept_since, _cutoff(config, now)):
            log.warning("Subsonic scrobble ignored: timestamp before listening window")
            continue
        if when > now + 30_000:
            log.warning("Subsonic scrobble ignored: timestamp in the future")
            continue
        try:
            track, album = _indexed_song(session, access, track_id, exports_only=True)
        except FileNotFoundError:
            log.warning("Subsonic scrobble rejected: track unavailable or outside device access (70)")
            raise
        event_id = SUBSONIC_PREFIX + (
            uuid4().hex if played_at is None else hashlib.sha256(f"{username}:{track_id}:{when}".encode()).hexdigest()
        )
        if session.get(LibraryListen, event_id) is None:
            session.add(_entry(event_id, min(when, now), track, album, profile_id))
        else:
            log.info("Subsonic scrobble ignored: duplicate submission")
    session.commit()


def _event_view(event: LibraryListen, available: bool) -> dict:
    return {
        "source_format": event.source_format,
        "source": "subsonic" if event.id.startswith(SUBSONIC_PREFIX) else "flacflow",
        "id": event.id, "played_at": event.played_at, "seconds": event.seconds, "coverage": event.coverage,
        "track_id": event.track_id, "album_id": event.album_id, "title": event.title, "artist": event.artist,
        "album": event.album, "duration": event.duration, "available": available,
    }


def _track_view(track: LibraryTrack, album: LibraryAlbum) -> dict:
    return {"track_id": track.id, "album_id": album.id, "title": track.title,
            "artist": track.artist or album.artist, "album": album.title, "duration": track.duration}


def _track_key(
    representatives: dict[int, int], track_id: int, album_id: int, disc: int | None, track: int | None,
    title: str, artist: str,
) -> tuple:
    # Grouping has already verified the full tracklist, including positions, artists and durations.
    if album_id in representatives and track:
        return representatives[album_id], disc or 1, track, normalized(title), normalized(artist)
    return (track_id,)


def _add_summary(rows: dict, key, title: str, seconds: float | None, subtitle: str = "") -> None:
    if key not in rows:
        rows[key] = {"title": title, "subtitle": subtitle, "plays": 0, "seconds": 0.0, "unknown": 0}
    row = rows[key]
    row["plays"] += 1
    row["seconds"] += seconds or 0
    row["unknown"] += seconds is None


def _top(rows: dict) -> list:
    return sorted(rows.values(), key=lambda row: (-row["plays"], -row["seconds"], row["title"]))[:10]


def _pick_matching(
    session: Session, access: library.Access, candidates, limit: int = DISCOVERY_SIZE,
) -> list[dict]:
    selected = []
    for track, album, folder in candidates:
        root = access.track_root(folder)
        if access.file(root, track.path, track.signature) is not None:
            selected.append(_track_view(track, album))
            if len(selected) == limit:
                break
    return selected


def _listening_zone() -> tzinfo | None:
    # None asks astimezone to use the OS rules at each play, including past DST changes.
    name = os.getenv("TZ")
    if name is None:
        return None
    try:
        return ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError):
        return UTC


def dashboard(session: Session, access: library.Access, days: int, page: int, profile_id: int = 1) -> dict:
    config = options(session, profile_id)
    now = now_ms()
    zone = _listening_zone()

    def local(ms: int) -> datetime:
        return datetime.fromtimestamp(ms / 1000, UTC).astimezone(zone)

    today = local(now)
    cutoff = _cutoff(config, now)
    calendar_cutoff = max(cutoff, now - 365 * DAY_MS)
    first = max(config.started_at or now, calendar_cutoff)
    period_start = max(cutoff, now - days * DAY_MS)
    retained = select(LibraryListen).where(LibraryListen.profile_id == profile_id, LibraryListen.played_at >= cutoff)
    date_order = (col(LibraryListen.played_at).desc(), col(LibraryListen.id).desc())
    recent = session.exec(retained.order_by(*date_order).offset(page * PAGE_SIZE).limit(PAGE_SIZE + 1)).all()
    entries = library_playlist.resolve(session, access, [event.track_id for event in recent[:PAGE_SIZE]])
    result = {
        "timezone": str(zone) if zone else today.tzname() or str(today.tzinfo),
        "today": today.date().isoformat(), "calendar_start": local(first).date().isoformat(), "calendar": [],
        "history": [_event_view(event, entries[event.track_id].status == "available") for event in recent[:PAGE_SIZE]],
        "explored": 0, "indexed": 0, "genres": [], "resume": [], "forgotten": [], "unplayed": [],
        "more": len(recent) > PAGE_SIZE, "plays": 0, "seconds": 0.0, "unknown": 0, "completed": 0, "trend": [],
        "hours": [], "weekdays": [], "artists": [], "albums": [], "tracks": [],
        "unfinished": [], "unfinished_albums": [], "rediscover": [], "old_favorites": [], "unheard": [],
    }
    if config.started_at is None:
        return result

    # Apply the same conservative equivalent-format check as Library browsing.
    groups = library_formats.grouped(session, [], library_formats.PREFERENCE[0])
    representatives = {variant.id: key for key, variants in groups.items() for variant in variants}
    artists, albums, tracks, trend, hours, weekdays = {}, {}, {}, {}, {}, {}
    calendar = {}
    latest: dict[tuple, tuple[int, float | None]] = {}
    finished: dict[int, set[tuple]] = defaultdict(set)
    last_album: dict[int, int] = {}
    browser_albums: set[int] = set()
    # Discovery uses all retained plays, including those outside the chart window.
    # Stream plain columns to avoid building an ORM object for each visit.
    visits = select(
        LibraryListen.played_at, LibraryListen.album_id, LibraryListen.track_id, LibraryListen.disc,
        LibraryListen.track, LibraryListen.title, LibraryListen.artist, LibraryListen.album,
        LibraryListen.album_artist, LibraryListen.coverage, LibraryListen.seconds,
    ).where(LibraryListen.profile_id == profile_id, LibraryListen.played_at >= cutoff).order_by(*date_order)
    for event in session.exec(visits).yield_per(256):
        album_id = representatives.get(event.album_id, event.album_id)
        key = _track_key(
            representatives, event.track_id, event.album_id, event.disc, event.track, event.title, event.artist,
        )
        latest.setdefault(key, (event.played_at, event.coverage))
        last_album.setdefault(album_id, event.played_at)
        if event.coverage is not None:
            browser_albums.add(album_id)
            if event.coverage >= COMPLETE:
                finished[album_id].add(key)
        if event.played_at < calendar_cutoff:
            continue
        when = local(event.played_at)
        day = when.date().isoformat()
        _add_summary(calendar, day, day, event.seconds)
        first = min(first, event.played_at)
        if event.played_at < period_start:
            continue
        result["plays"] += 1
        result["seconds"] += event.seconds or 0
        result["unknown"] += event.seconds is None
        result["completed"] += event.coverage is not None and event.coverage >= COMPLETE
        _add_summary(tracks, key, event.title, event.seconds, event.artist)
        _add_summary(albums, album_id, event.album, event.seconds, event.album_artist)
        _add_summary(artists, normalized(event.artist), event.artist, event.seconds)
        _add_summary(trend, day, day, event.seconds)
        _add_summary(hours, when.hour, str(when.hour), event.seconds)
        _add_summary(weekdays, when.weekday(), str(when.weekday()), event.seconds)
    result.update(
        tracks=_top(tracks), albums=_top(albums), artists=_top(artists),
        calendar_start=local(first).date().isoformat(),
        calendar=[calendar[key] for key in sorted(calendar)],
        trend=[trend[key] for key in sorted(trend)],
        hours=[hours[key] for key in sorted(hours)], weekdays=[weekdays[key] for key in sorted(weekdays)],
    )

    ids = {representatives.get(i, i) for i in session.exec(select(col(LibraryAlbum.id)))}
    result["indexed"] = len(ids)
    result["explored"] = len(ids.intersection(albums))
    # Count tagged plays in each half of the period, including multi-genre credits.
    midpoint = now - days * DAY_MS // 2
    genre = LibraryTrackValue
    plays = func.count()
    later = func.count().filter(col(LibraryListen.played_at) >= midpoint)
    rows = session.exec(select(func.min(genre.value), plays, later).select_from(LibraryListen).join(
        genre, col(genre.track_id) == col(LibraryListen.track_id)
    ).where(LibraryListen.profile_id == profile_id, genre.field == "genre", LibraryListen.played_at >= period_start)
        .group_by(genre.key).order_by(plays.desc(), genre.key).limit(6))
    result["genres"] = [{"name": name, "before": total - after, "after": after} for name, total, after in rows]
    if config.enabled:
        old_ids = [i for i in reversed(last_album) if i in ids and last_album[i] <= now - 30 * DAY_MS]
        result["forgotten"] = library_discovery.cards(session, access, old_ids[:DISCOVERY_SIZE])
        result["unplayed"] = library_discovery.cards(session, access, sorted(ids.difference(last_album))[:DISCOVERY_SIZE])

    groups_for_tracks = library_playlist.indexed_tracks()
    hidden = [album_id for album_id, preferred in representatives.items() if album_id != preferred]
    if hidden:
        groups_for_tracks = groups_for_tracks.where(col(LibraryTrack.album_id).not_in(library_playlist.selected(hidden)))

    def key_for(track: LibraryTrack, album: LibraryAlbum) -> tuple:
        return _track_key(
            representatives, track.id, track.album_id, track.disc, track.track, track.title, track.artist or album.artist,
        )

    ordered = groups_for_tracks.order_by(col(LibraryTrack.id).desc())
    result["unheard"] = _pick_matching(session, access, (
        row for row in session.exec(ordered).yield_per(128) if key_for(row[0], row[1]) not in latest
    ))
    old = {key for key, (played_at, _) in latest.items() if played_at <= now - 30 * DAY_MS}
    if old:
        result["rediscover"] = _pick_matching(session, access, (
            row for row in session.exec(ordered).yield_per(128) if key_for(row[0], row[1]) in old
        ))
    favorites = {row.track_id: row for scope in (0, profile_id) for row in library_shared.favorites(session, scope)}
    old_favorites = [row for row in favorites.values() if row.created_at <= now - 30 * DAY_MS]
    available_favorites = library_shared.exports(session, access, (row.track_id for row in old_favorites))
    for favorite in old_favorites:
        entry = available_favorites.get(favorite.track_id)
        if entry and (key_for(entry.track, entry.album) not in latest or key_for(entry.track, entry.album) in old):
            result["old_favorites"].append(_track_view(entry.track, entry.album))
            if len(result["old_favorites"]) == DISCOVERY_SIZE:
                break
    incomplete = {key for key, (_, coverage) in latest.items() if coverage is not None and coverage < COMPLETE}
    if incomplete:
        result["unfinished"] = _pick_matching(session, access, (
            row for row in session.exec(ordered).yield_per(128) if key_for(row[0], row[1]) in incomplete
        ))
    if browser_albums:
        rows = groups_for_tracks.where(col(LibraryTrack.album_id).in_(library_playlist.selected(browser_albums)))
        rows = rows.order_by(col(LibraryAlbum.id).desc(), func.coalesce(LibraryTrack.disc, 1),
                             func.coalesce(LibraryTrack.track, 10**9), col(LibraryTrack.id))
        offered = set()
        for track, album, folder in session.exec(rows).yield_per(128):
            completed = finished[album.id]
            if (album.id in offered or len(completed) >= album.track_count
                    or key_for(track, album) in completed):
                continue
            if access.file(access.track_root(folder), track.path, track.signature) is not None:
                result["unfinished_albums"].append({
                    **_track_view(track, album), "completed": len(completed), "total": album.track_count,
                })
                offered.add(album.id)
                if len(offered) >= DISCOVERY_SIZE:
                    break
    if config.enabled:
        result["resume"] = library_discovery.cards(session, access, [a["album_id"] for a in result["unfinished_albums"]])
    return result
