"""iTunes release metadata for lookups explicitly enabled by the user."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from .. import markets
from ..intl_compose import same
from . import http
from . import identity as ident

ID = re.compile(r"[1-9][0-9]{0,19}")
STORES = {"US": None, "JP": "en_us"}
MAX_ARTISTS = 3
MAX_TRACKLIST_CHECKS = 4


def _records(ua: str, **params: Any) -> list[dict[str, Any]]:
    data = http.itunes_json(ua, **params)
    if not isinstance(data, dict):
        return []
    return [record for record in data.get("results") or [] if isinstance(record, dict)]


def _positive_id(value: Any) -> str:
    value = str(value or "")
    return value if ID.fullmatch(value) else ""


def _release(
    album: ident.AlbumIn, record: dict[str, Any], store: str, *, artist_match: bool = False, barcode: str = "", direct: bool = False,
) -> ident.Release | None:
    release_id = _positive_id(record.get("collectionId"))
    if not release_id or record.get("wrapperType") not in (None, "collection"):
        return None
    title = ident._clean(record.get("collectionName"))
    artist = ident._clean(record.get("collectionArtistName") or record.get("artistName"))
    tracks = record.get("trackCount")
    tracks = tracks if type(tracks) is int and tracks > 0 else None
    date = str(record.get("releaseDate") or "")[:10]
    conf = ident.confidence(album, date, tracks, title, artist)
    if (barcode or direct) and conf is None:
        conf = "low"
    if artist_match and tracks == len(album.tracks) and ident.date_matches(album.date, date):
        conf = "full"
    # An unrelated album with the same date and count must not end the store fallback.
    if conf == "full" and markets.order(album.markets, "itunes") and not ident.identity_matches(album, title, "", False):
        conf = "low"
    if not title or conf is None:
        return None
    if not barcode and not artist_match and not any(same(artist, name) for name in album.artist_names()):
        conf = "low"
    return ident.Release(
        "itunes", release_id, title, artist, date, tracks, conf, ident._detail(f"iTunes {store}", date, tracks),
        {"rec": record}, {"store": store, "formats": [("digital", 1)], "barcode_query": barcode},
    )


def stores(album: ident.AlbumIn) -> list[str]:
    return markets.stores(album.markets, *STORES)


def allows_store(album: ident.AlbumIn, code: str) -> bool:
    return code in markets.COUNTRIES and code not in ("XE", "XW") and markets.allowed(album.markets, "itunes", code)


def releases(
    album: ident.AlbumIn, names: list[str], ua: str, *, failures: list[Exception] | None = None,
    title: str = "", tracks: str = "",
) -> list[ident.Release]:
    """Look up editions in the artist's catalog and fall back to an album search."""
    if markets.strict(album.markets, "itunes") or markets.order(album.markets, "itunes"):
        combined: dict[str, ident.Release] = {}
        for code in stores(album):
            batch = _search(album, names, ua, {code: STORES.get(code)}, failures, title, tracks)
            for item in batch:
                # A later store can improve the match, but ties follow the configured order.
                if item.id not in combined or (item.confidence == "full" and combined[item.id].confidence != "full"):
                    combined[item.id] = item
            if any(r.confidence == "full" for r in batch):
                break
        return sorted(combined.values(), key=lambda r: r.confidence != "full")[:ident.MAX_RELEASES]
    return _search(album, names, ua, STORES, failures, title, tracks)


def _search(album: ident.AlbumIn, names: list[str], ua: str, regions: dict[str, str | None],
            failures: list[Exception] | None, title: str, tracks: str) -> list[ident.Release]:
    found: dict[str, ident.Release] = {}
    seen_artists: set[str] = set()

    def records(**kwargs: Any) -> list[dict[str, Any]]:
        try:
            return _records(ua, **kwargs)
        except Exception as exc:
            if failures is None:
                raise
            failures.append(exc)
            return []

    def add(release: ident.Release) -> None:
        if tracks.isdecimal() and str(release.tracks) != tracks:
            return
        store = release.info["store"]
        variants = found.setdefault(release.id, release).info.setdefault("representations", [])
        variant = {"store": store, "lang": regions[store] or "en_us", "title": release.title,
                   "artist": release.artist, "date": release.date}
        if variant not in variants:
            variants.append(variant)

    # For an explicit title, search the submitted terms directly. Score each
    # hit against the purchase so a manual query cannot confirm its own result.
    if title:
        term = " ".join([*names[:1], title])
        for store, lang in regions.items():
            for record in records(term=term, entity="album", limit=10, country=store.lower(), lang=lang):
                if release := _release(album, record, store):
                    add(release)
        return sorted(found.values(), key=ident._release_order)[:ident.MAX_RELEASES]

    for name in list(dict.fromkeys(names))[:MAX_ARTISTS]:
        hits = records(term=name, entity="musicArtist", limit=5, country=next(iter(regions)).lower())
        for hit in hits:
            artist_id = _positive_id(hit.get("artistId"))
            if not artist_id or artist_id in seen_artists or not same(ident._clean(hit.get("artistName")), name):
                continue
            seen_artists.add(artist_id)
            for store, lang in regions.items():
                for record in records(lookup=True, id=artist_id, entity="album", limit=200, country=store.lower(), lang=lang):
                    if release := _release(album, record, store, artist_match=True):
                        add(release)
            if len(seen_artists) >= MAX_ARTISTS or any(r.confidence == "full" for r in found.values()):
                break
        if len(seen_artists) >= MAX_ARTISTS or any(r.confidence == "full" for r in found.values()):
            break
    if names and album.album.strip() and not any(r.confidence == "full" for r in found.values()):
        for store, lang in regions.items():
            hits = records(term=f"{names[0]} {album.album}", entity="album", limit=10, country=store.lower(), lang=lang)
            for record in hits:
                artist = ident._clean(record.get("collectionArtistName") or record.get("artistName"))
                if release := _release(album, record, store, artist_match=any(same(artist, name) for name in names)):
                    add(release)
    return sorted(found.values(), key=ident._release_order)[:ident.MAX_RELEASES]


def verify_tracklists(
    album: ident.AlbumIn,
    releases: list[ident.Release],
    names: list[str],
    read_tracks: Callable[[ident.Release], list[ident.RemoteTrack] | None],
    picked: str | None,
) -> None:
    """For international names, the same work can have a different release date in another store or edition."""
    local = ident.positioned_durations(album.tracks)
    if not local:
        return
    candidates = [
        r for r in releases
        if (not picked or r.ref == picked) and r.tracks == len(local)
        and (r.confidence == "full" or any(same(r.artist, name) for name in names))
    ]
    year = int(ident._year(album.date) or 0)
    if year:
        candidates.sort(key=lambda r: (r.confidence != "full", abs(int(ident._year(r.date) or 0) - year)))

    verified = False
    for r in candidates[:MAX_TRACKLIST_CHECKS]:
        if verified and r.confidence == "low":
            break
        r.tracklist = read_tracks(r)
        r.tracklist_matches = ident.track_durations_match(local, r.tracklist or [], album.duration_percent)
        if r.tracklist_matches is not None:
            verified |= r.tracklist_matches
            r.confidence = "full" if r.tracklist_matches else "low"
    releases.sort(key=lambda r: (r.tracklist_matches is not True, *ident._release_order(r)))


def barcode_releases(album: ident.AlbumIn, barcode: str, ua: str) -> list[ident.Release]:
    for code in markets.stores(album.markets, "US"):
        hits = _records(ua, lookup=True, upc=barcode, entity="album", country=code.lower())
        found = [release for r in hits if (release := _release(album, r, code, barcode=barcode))]
        if found:
            return found[:ident.MAX_RELEASES]
    return []


def _collection(
    release_id: str, ua: str, country: str, lang: str | None,
) -> tuple[dict[str, Any], list[ident.RemoteTrack]]:
    if not ID.fullmatch(release_id) or country not in markets.COUNTRIES or country in ("XE", "XW"):
        return {}, []
    hits = _records(ua, lookup=True, id=release_id, entity="song", limit=200, country=country.lower(), lang=lang)
    album = {}
    found = []
    for record in hits:
        if record.get("collectionId") is not None and _positive_id(record["collectionId"]) != release_id:
            continue
        if record.get("wrapperType") == "collection" and _positive_id(record.get("collectionId")) == release_id:
            album = record
        if record.get("wrapperType") != "track" or record.get("kind") not in (None, "song"):
            continue
        millis = record.get("trackTimeMillis")
        found.append(ident.RemoteTrack(
            record.get("discNumber"), record.get("trackNumber"),
            millis / 1000 if type(millis) in (int, float) else None,
            ident._clean(record.get("trackName")), ident._clean(record.get("artistName")),
            store_track_id=_positive_id(record.get("trackId")), store_date=str(record.get("releaseDate") or "")[:10],
        ))
    return album, found


def regional_tracks(release_id: str, ua: str, country: str) -> tuple[dict[str, Any], list[ident.RemoteTrack]]:
    return _collection(release_id, ua, country.upper(), "ja_jp" if country.upper() == "JP" else None)


def album_tracks(album: ident.AlbumIn, release_id: str, ua: str, store: str) -> list[ident.RemoteTrack]:
    if not markets.strict(album.markets, "itunes"):
        return tracks(release_id, ua, store)
    codes = stores(album)
    for country in sorted(codes, key=lambda code: code != store):
        _, found = _collection(release_id, ua, country, STORES.get(country))
        if found:
            return found
    return []


def tracks(release_id: str, ua: str, store: str = "") -> list[ident.RemoteTrack]:
    for country in dict.fromkeys([store, *STORES]):
        if not country:
            continue
        _, found = _collection(release_id, ua, country, STORES.get(country))
        if found:
            return found
    return []
