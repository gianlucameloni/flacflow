"""Local album evidence shared by interactive and background reviews.

Only allowlisted identifiers enter remote filters. Original values remain separate
from the current overlay, including when a rule or the user removed a field.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from ..db.models import Track
from . import tag_formats
from . import tags as T
from .markets import Config as MarketConfig
from .online import DEFAULT_DURATION_PERCENT
from .online.identity import AlbumIn, TrackIn

_KEYS = (
    "ALBUM", "ALBUMARTIST", "ARTIST", "DATE", "YEAR", "LABEL", "BARCODE", "CATALOGNUMBER",
    "MUSICBRAINZ_ALBUMID", "MUSICBRAINZ_RELEASEGROUPID", "ISRC", "MUSICBRAINZ_TRACKID",
    "TITLE", "TRACKNUMBER", "DISCNUMBER", "TRACKTOTAL", "DISCTOTAL", "TOTALTRACKS", "TOTALDISCS", "ORIGINALDATE",
    "ARTIST_INTL", "ALBUMARTIST_INTL", "ALBUM_INTL", "GENRE", "COMPILATION",
)


# A product link in a free-form comment is local evidence only. Never copy or
# transmit the comment, query parameters, or a guessed territory.
_OTOTOY = re.compile(
    r"(?<![\w/])https?://ototoy\.jp/_/default/p/([1-9][0-9]{0,19})(?=/?(?:[?#\s)\]>]|$))", re.I
)


def product_ref(value: str) -> str | None:
    try:
        url = urlsplit(value)
        if url.scheme != "https" or url.username or url.port not in (443, None):
            return None
        if url.hostname in ("music.apple.com", "itunes.apple.com") and (
            m := re.fullmatch(r"/(?:[a-z]{2}/)?album/(?:[^/]+/)?(?:id)?([1-9][0-9]{0,19})/?", url.path)
        ):
            return "itunes:" + m[1]
        if url.hostname in ("www.discogs.com", "discogs.com") and (
            m := re.fullmatch(r"/release/([0-9]{1,20})(?:-[^/]+)?/?", url.path)
        ):
            return "discogs:" + m[1]
        if url.hostname == "musicbrainz.org" and url.path.startswith("/release/") and (
            mid := tag_formats.canonical("MUSICBRAINZ_ALBUMID", url.path.removeprefix("/release/").strip("/"))
        ):
            return "musicbrainz:" + mid
    except ValueError:
        pass
    return None


def album_in(tracks: list[Track], *, markets: MarketConfig | None = None,
             duration_percent: float = DEFAULT_DURATION_PERCENT) -> AlbumIn:
    def values(t: Track, key: str, original: bool = False) -> list[str]:
        tags = t.original_tags if original else t.current_tags
        return [v.strip() for v in T.get_values(tags, key) if v.strip()]

    def collect(original: bool) -> dict[str, list[str]]:
        return {k: list(dict.fromkeys(v for t in tracks for v in values(t, k, original))) for k in _KEYS}

    current, original = collect(False), collect(True)

    def first(key: str) -> str:
        return next(iter(current[key]), "")

    def identifier(t: Track, key: str) -> str:
        vals = values(t, key) or values(t, key, True)
        return (tag_formats.canonical(key, vals[0]) or "") if len(vals) == 1 else ""

    album = AlbumIn(
        markets=markets or {},
        duration_percent=duration_percent,
        artist=first("ARTIST") or first("ALBUMARTIST"),
        albumartist=first("ALBUMARTIST") or first("ARTIST"),
        album=first("ALBUM"), date=first("DATE") or first("YEAR"), tracks=[],
        originals={k: v for k, v in original.items() if v},
        removed={k for k in _KEYS if any(values(t, k, True) and not values(t, k) for t in tracks)},
        aliases=current["ALBUMARTIST_INTL"] or current["ARTIST_INTL"],
    )
    totals: dict[int, set[int]] = {}
    discs = set()
    products = set()
    ototoy = set()
    for t in tracks:
        def local(key: str, track: Track = t) -> str:
            return T.get_first(track.current_tags, key) or T.get_first(track.original_tags, key) or ""

        disc = T.leading_int(local("DISCNUMBER")) or t.suggested_disc or 1
        for key, target in (("DISC", discs), ("TRACK", totals.setdefault(disc, set()))):
            for raw in (local(key + "TOTAL"), local("TOTAL" + key + "S"), local(key + "NUMBER").partition("/")[2]):
                if raw.isdecimal() and len(raw) <= 4 and int(raw):
                    target.add(int(raw))
        album.tracks.append(TrackIn(
            t.id, disc, T.leading_int(local("TRACKNUMBER")), t.duration or None, local("TITLE"),
            T.get_first(t.original_tags, "TITLE") or "", identifier(t, "ISRC"), identifier(t, "MUSICBRAINZ_TRACKID"),
        ))
        for key in ("COMMENT", "URL", "WEBSITE", "SOURCE", "SOURCEURL", "WWWAUDIOSOURCE"):
            for value in [*values(t, key), *values(t, key, True)]:
                ototoy.update(_OTOTOY.findall(value))
                if key != "COMMENT" and (ref := product_ref(value)):
                    products.add(ref)
    if len(ototoy) + len(products) > 1:
        album.conflicts.add("product")
    elif ototoy:
        album.store, album.product_id = "OTOTOY", next(iter(ototoy))
    elif products:
        ref = next(iter(products))
        album.identifiers["product"] = ref
        album.store, album.product_id = ref.split(":", 1)
    for key in ("BARCODE", "MUSICBRAINZ_ALBUMID", "MUSICBRAINZ_RELEASEGROUPID", "CATALOGNUMBER", "LABEL"):
        found = {c for v in current[key] or original[key] if (c := tag_formats.canonical(key, v))}
        if key == "BARCODE" and len({c.zfill(13) for c in found}) == 1:
            found = {min(found, key=len)}
        if len(found) == 1:
            album.identifiers[key] = next(iter(found))
        elif found:
            album.conflicts.add(key)
    product = album.identifiers.get("product", "")
    if product.startswith("musicbrainz:") and (mid := album.identifiers.get("MUSICBRAINZ_ALBUMID")) and product != "musicbrainz:" + mid:
        album.conflicts.add("product")
    album.conflicts.update(k for k in ("ALBUM", "ALBUMARTIST", "DATE", "YEAR") if len(current[k]) > 1)
    if len(discs) == 1:
        album.declared_discs = next(iter(discs))
    if len(discs) > 1 or any(len(v) > 1 for v in totals.values()):
        album.conflicts.add("totals")
    elif totals and len(totals) == (album.declared_discs or max(totals)) and all(totals.values()):
        album.declared_tracks = sum(next(iter(v)) for v in totals.values())
    return album
