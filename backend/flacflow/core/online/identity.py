"""Which remote release (iTunes, Discogs, MusicBrainz) is this local album? (DESIGN 18.10)

``find_release`` is the shared service; the per-source searches, the confidence of a match and the release order
are its parts. A release is *full* only when it matches the album on its release date and its track count (an
album without DATE: its track count and its title or artist); one criterion alone is *low*.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ...i18n import Msg
from .. import cover_search as cs_
from ..intl_compose import same
from ..scripts import has_cjk, is_latin_script
from .http import (
    DISCOGS_URL,
    ITUNES_LOOKUP_URL,
    ITUNES_SEARCH_URL,
    MUSICBRAINZ_URL,
    _discogs_window,
    _json,
    _mb_json,
    _q,
)

DURATION_TOLERANCE = 2.0  # seconds
DATE_TOLERANCE_DAYS = 1  # stores publish the release at midnight of their own time zone
MAX_ARTISTS = 3  # iTunes artists whose catalogue is read
MAX_RELEASES = 10  # release candidates listed per source
MAX_EDITIONS = 5  # Discogs editions whose tracklist is fetched

SOURCES = ("itunes", "discogs", "musicbrainz")
SOURCE_NAMES = {"itunes": "iTunes", "discogs": "Discogs", "musicbrainz": "MusicBrainz"}


# ------------------------------------------------------------------ input model


@dataclass
class TrackIn:
    id: int
    disc: int
    number: int | None
    duration: float | None
    title: str


@dataclass
class AlbumIn:
    artist: str  # ARTIST of the first track (original script)
    albumartist: str
    album: str
    date: str  # DATE / YEAR as tagged ("2016-08-24", "2016", "")
    tracks: list[TrackIn]

    def artist_names(self) -> list[str]:
        out: list[str] = []
        for n in (self.albumartist, self.artist):
            if n.strip() and not any(same(n, o) for o in out):
                out.append(n.strip())
        return out


@dataclass
class RemoteTrack:
    disc: int | None
    number: int | None
    duration: float | None
    title: str
    artist: str = ""
    aliases: list[str] = field(default_factory=list)


@dataclass
class Release:
    """A release found at one source (internal; ``view()`` is what the API shows).

    ``info`` holds what tells two editions of the same title apart: ``country``, ``formats`` (``[(name, qty)]``),
    ``label``, ``catno``, ``barcode``, ``store`` (iTunes) and ``discogs_id``. ``provides`` says what the release
    gives for this album (``album``, ``artist``, ``tracks`` with a Latin title, ``tracks_total``); ``tracks`` is
    ``None`` while the source's tracklist has not been read.
    """

    source: str
    id: str
    title: str
    artist: str
    date: str
    tracks: int | None
    confidence: str  # "full" | "low"
    detail: Msg
    raw: dict[str, Any] = field(default_factory=dict)
    info: dict[str, Any] = field(default_factory=dict)
    provides: dict[str, Any] | None = None
    date_checked: bool = True

    @property
    def ref(self) -> str:
        return f"{self.source}:{self.id}"

    def view(self) -> dict[str, Any]:
        i = self.info
        return {
            "source": self.source, "id": self.ref, "title": self.title, "artist": self.artist,
            "date": self.date, "tracks": self.tracks, "confidence": self.confidence, "detail": self.detail,
            "country": i.get("country") or None,
            "formats": [{"name": n, "qty": q} for n, q in i.get("formats", [])],
            "label": i.get("label") or None, "catno": i.get("catno") or None,
            "barcode": i.get("barcode") or None, "store": i.get("store") or None,
            "discogs_id": i.get("discogs_id") or None,
            "provides": self.provides, "date_checked": self.date_checked,
        }


_DATE = re.compile(r"(\d{4})(?:[-./](\d{1,2}))?(?:[-./](\d{1,2}))?")


def _parse_date(text: Any) -> tuple[int, int | None, int | None] | None:
    m = _DATE.search(str(text or ""))
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)) if m.group(2) else None, int(m.group(3)) if m.group(3) else None


def date_matches(album_date: str, other: Any) -> bool:
    """Same day (a day apart is accepted: time zones) when both have a day, the same year otherwise."""
    a, b = _parse_date(album_date), _parse_date(other)
    if a is None or b is None:
        return False
    if a[1] and a[2] and b[1] and b[2]:
        try:
            return abs((date(*a) - date(*b)).days) <= DATE_TOLERANCE_DAYS  # type: ignore[arg-type]
        except ValueError:
            return False
    return a[0] == b[0]


def has_date(album: AlbumIn) -> bool:
    return _parse_date(album.date) is not None


def _loose(text: str) -> str:
    """Casefold + NFC without spaces and punctuation: "君の名は。" and "君の名は" are the same title."""
    t = unicodedata.normalize("NFC", text).casefold()
    return "".join(c for c in t if unicodedata.category(c)[0] not in "PZC")


_BRACKETED = re.compile(r"^(?P<o>.+?)\s*[(\[（［]\s*(?P<l>[^()\[\]（）［］]+?)\s*[)\]）］]\s*$")
_SEPARATED = re.compile(r"^(?P<o>.+?)\s+(?:=|/)\s+(?P<l>.+)$")
# a version marker is another recording or edition, not the title in another language: "Song (Remix)"
_VERSION_WORD = re.compile(
    r"\b(?:remix|mix|live|ver|version|edit|instrumental|inst|karaoke|acoustic|demo|remaster(?:ed)?|reprise|cover"
    r"|off\s+vocal|tv\s+size|size|bonus|session|take|reissue|deluxe)\b",
    re.IGNORECASE,
)


def split_combined(value: str, local: str) -> tuple[str, str] | None:
    """``<original> (<latin>)`` (also ``[..]``, `` = ``, `` / ``): ``(original, latin)`` when the original is the local
    value (spacing and punctuation aside) or CJK text and the rest is Latin script, never a version marker.
    A local value already in Latin script has nothing to translate: ``None``."""
    if not local.strip() or is_latin_script(local):
        return None
    v = _clean(value)
    for rx in (_BRACKETED, _SEPARATED):
        m = rx.match(v)
        if not m:
            continue
        o, latin = m.group("o").strip(), m.group("l").strip()
        if not latin or has_cjk(latin) or not is_latin_script(latin) or _VERSION_WORD.search(latin):
            continue
        if _loose(o) == _loose(local) or has_cjk(o):
            return o, latin
    return None


def identity_matches(album: AlbumIn, title: str, artist: str, best_hit: bool) -> bool:
    """The release is the same work: its title or its artist is the local one, or (CJK local text, which a
    Latin title can never equal) it is the source's best hit for the artist + title search."""
    if title and _loose(title) == _loose(album.album):
        return True
    if title and (sp := split_combined(title, album.album)) is not None and _loose(sp[0]) == _loose(album.album):
        return True
    if artist and any(_loose(artist) == _loose(n) for n in album.artist_names()):
        return True
    return best_hit and any(has_cjk(x) for x in (album.album, *album.artist_names()))


def confidence(
    album: AlbumIn, rel_date: Any, rel_tracks: int | None, title: str = "", artist: str = "", best_hit: bool = False
) -> str | None:
    """``full``: date and track count agree; ``low``: only one of them; ``None``: neither.

    An album without a DATE has nothing to check the date against: it is "not checked", not "not matching". Then
    ``full`` needs the track count AND the same title or artist (see ``identity_matches``); the track count alone is ``low``.
    """
    tracks_ok = bool(rel_tracks) and rel_tracks == len(album.tracks)
    if not has_date(album):
        if not tracks_ok:
            return None
        return "full" if identity_matches(album, title, artist, best_hit) else "low"
    ok = int(date_matches(album.date, rel_date)) + int(tracks_ok)
    return "full" if ok == 2 else "low" if ok == 1 else None


def match_tracks(local: list[TrackIn], remote: list[RemoteTrack]) -> dict[int, RemoteTrack]:
    """Local track id -> remote track: by disc + track number, then by duration within 2 seconds."""
    by_pos = {(r.disc or 1, r.number): r for r in remote if r.number is not None}
    used: set[int] = set()
    out: dict[int, RemoteTrack] = {}
    leftover: list[TrackIn] = []
    for t in local:
        r = by_pos.get((t.disc, t.number)) if t.number is not None else None
        if r is not None and id(r) not in used:
            out[t.id] = r
            used.add(id(r))
        else:
            leftover.append(t)
    for t in leftover:
        if t.duration is None:
            continue
        near = [
            r for r in remote
            if id(r) not in used and r.duration is not None and abs(r.duration - t.duration) <= DURATION_TOLERANCE
        ]
        if len(near) == 1:
            out[t.id] = near[0]
            used.add(id(near[0]))
    return out


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _year(value: Any) -> str:
    d = _parse_date(value)
    return str(d[0]) if d else ""


def _detail(where: str, rel_date: Any, tracks: int | None) -> Msg:
    year = _year(rel_date)
    if year and tracks:
        return Msg("intl.detail", where=where, year=year, n=tracks)
    if tracks:
        return Msg("intl.detail_no_year", where=where, n=tracks)
    return Msg("intl.detail_bare", where=where)


_FORMATS = (("sacd", "sacd"), ("blu", "bluray"), ("dvd", "dvd"), ("vinyl", "vinyl"), ("cassette", "cassette"),
            ("digital", "digital"), ("file", "digital"), ("cd", "cd"))


def _format_name(raw: Any) -> str:
    """The canonical key of a medium (``cd``, ``vinyl``, ``digital``, ``cassette``...) or the source's own word."""
    text = _clean(raw)
    low = text.lower()
    return next((key for part, key in _FORMATS if part in low), text)


def _formats(items: list[tuple[Any, Any]]) -> list[tuple[str, int]]:
    """``[(name, qty)]`` of a release's media, one entry per kind of medium."""
    count: Counter[str] = Counter()
    for raw, qty in items:
        name = _format_name(raw)
        if name:
            count[name] += int(qty) if str(qty or "").isdigit() and int(qty) > 0 else 1
    return list(count.items())


def _release_order(r: Release) -> tuple[bool, bool, bool, str]:
    """Within a source: full confidence first, then Western editions, then the earliest date (no date last)."""
    return (r.confidence != "full", not r.info.get("western"), not r.date, r.date)


def _itunes_artists(album: AlbumIn, names: list[str], ua: str) -> list[str]:
    """Up to ``MAX_ARTISTS`` iTunes artist ids for the names (the exact name first, then the first hit)."""
    found: list[str] = []
    for name in names:
        data = _json(f"{ITUNES_SEARCH_URL}?{_q(term=name, entity='musicArtist', limit=5, country='us')}", ua)
        hits = [r for r in data.get("results", []) if isinstance(r, dict) and r.get("artistId")]
        exact = [r for r in hits if same(str(r.get("artistName") or ""), name)]
        for r in (exact or hits[:1]):
            aid = str(r["artistId"])
            if aid not in found:
                found.append(aid)
    return found[:MAX_ARTISTS]


def _itunes_catalogue(artist_id: str, ua: str) -> dict[str, dict[str, Any]]:
    """collectionId -> the album record, the US store's first (its names are the English ones)."""
    out: dict[str, dict[str, Any]] = {}
    for country, lang in (("us", None), ("jp", "en_us")):
        url = f"{ITUNES_LOOKUP_URL}?{_q(id=artist_id, entity='album', limit=200, country=country, lang=lang)}"
        for r in _json(url, ua).get("results", []):
            if isinstance(r, dict) and r.get("collectionId") and r.get("wrapperType") in (None, "collection"):
                rec = dict(r)
                rec["_store"] = country.upper()
                out.setdefault(str(r["collectionId"]), rec)
    return out


def _itunes_release(album: AlbumIn, r: dict[str, Any], store: str, conf: str | None = None) -> Release | None:
    """One iTunes collection record as a release; ``conf`` forces the confidence (a barcode hit is ``full``)."""
    tracks = r.get("trackCount") if isinstance(r.get("trackCount"), int) else None
    title, artist = _clean(r.get("collectionName")), _clean(r.get("artistName"))
    conf = conf or confidence(album, r.get("releaseDate"), tracks, title, artist)
    if conf is None or not r.get("collectionId"):
        return None
    return Release(
        "itunes", str(r["collectionId"]), title, artist, str(r.get("releaseDate") or "")[:10], tracks, conf,
        _detail(f"iTunes {store}", r.get("releaseDate"), tracks), {"store": store, "rec": r},
        {"store": store, "formats": [("digital", 1)]},
    )


def _itunes_releases(album: AlbumIn, names: list[str], ua: str) -> list[Release]:
    out: list[Release] = []
    seen: set[str] = set()
    for aid in _itunes_artists(album, names, ua):
        for cid, r in _itunes_catalogue(aid, ua).items():
            if cid in seen:
                continue
            rel = _itunes_release(album, r, r["_store"])
            if rel is None:
                continue
            seen.add(cid)
            out.append(rel)
        if any(x.confidence == "full" for x in out):
            break
    if not out:  # the artist search found nothing usable: the plain "artist album" search of the store
        out = _itunes_plain(album, names, ua, seen)
    out.sort(key=_release_order)
    return out[:MAX_RELEASES]


def _itunes_plain(album: AlbumIn, names: list[str], ua: str, seen: set[str]) -> list[Release]:
    if not album.album.strip() or not names:
        return []
    term = f"{names[0]} {album.album}"
    data = _json(f"{ITUNES_SEARCH_URL}?{_q(term=term, entity='album', limit=10, country='us')}", ua)
    out: list[Release] = []
    for r in data.get("results", []):
        if isinstance(r, dict) and r.get("collectionId") and str(r["collectionId"]) not in seen:
            rel = _itunes_release(album, r, "US")
            if rel is not None:
                seen.add(rel.id)
                out.append(rel)
    return out


def itunes_barcode_releases(album: AlbumIn, barcode: str, ua: str) -> list[Release]:
    """The iTunes albums with this UPC: a barcode hit is the same edition, so full confidence."""
    data = _json(f"{ITUNES_LOOKUP_URL}?{_q(upc=barcode, entity='album', country='us')}", ua)
    out = [_itunes_release(album, r, "US", "full") for r in data.get("results", []) if isinstance(r, dict)]
    return [r for r in out if r is not None][:MAX_RELEASES]


def itunes_tracks(release_id: str, ua: str) -> list[RemoteTrack]:
    for country, lang in (("us", None), ("jp", "en_us")):
        url = f"{ITUNES_LOOKUP_URL}?{_q(id=release_id, entity='song', limit=200, country=country, lang=lang)}"
        tracks = [
            RemoteTrack(
                r.get("discNumber"), r.get("trackNumber"),
                (r["trackTimeMillis"] / 1000.0) if isinstance(r.get("trackTimeMillis"), int | float) else None,
                _clean(r.get("trackName")), _clean(r.get("artistName")),
            )
            for r in _json(url, ua).get("results", [])
            if isinstance(r, dict) and r.get("wrapperType") == "track"
        ]
        if tracks:
            return tracks
    return []  # the US store may list an album without its tracks


_WESTERN = {"us", "usa", "uk", "europe", "worldwide"}


_DISCOGS_SUFFIX = re.compile(r"\s*\(\d+\)$")


def _western(country: Any) -> bool:
    return any(tok.strip() in _WESTERN for tok in re.split(r"[,&/]", str(country or "").lower()))


def _discogs_json(path: str, token: str, ua: str) -> Any:
    return _json(f"{DISCOGS_URL}{path}", ua, {"Authorization": f"Discogs token={token}"}, _discogs_window.wait)


def _duration(text: Any) -> float | None:
    parts = str(text or "").strip().split(":")
    if not parts or not all(p.isdigit() for p in parts) or len(parts) > 3:
        return None
    secs = 0
    for p in parts:
        secs = secs * 60 + int(p)
    return float(secs) if secs else None


def _discogs_position(pos: Any) -> tuple[int | None, int | None]:
    m = re.match(r"^\s*(?:[A-Za-z]*(\d+)\s*[-.])?\s*(\d+)\s*$", str(pos or ""))
    if not m:
        return None, None
    return (int(m.group(1)) if m.group(1) else None), int(m.group(2))


def _discogs_tracks(rec: dict[str, Any]) -> list[RemoteTrack]:
    return [
        RemoteTrack(*_discogs_position(t.get("position")), _duration(t.get("duration")), _clean(t.get("title")))
        for t in rec.get("tracklist", [])
        if isinstance(t, dict) and t.get("type_", "track") == "track"
    ]


def _discogs_releases(album: AlbumIn, query: str | None, token: str, ua: str) -> list[Release]:
    names = album.artist_names()
    attempts: list[str] = []
    if names and not query:  # the exact search first, the free text when it finds nothing
        attempts.append(_q(type="release", artist=names[0], release_title=album.album, per_page=10))
    free = query or " ".join(x for x in (names[0] if names else "", album.album) if x)
    attempts.append(_q(type="release", q=free, per_page=10))
    hits: list[dict[str, Any]] = []
    for att in attempts:
        hits = [h for h in _discogs_json(f"/database/search?{att}", token, ua).get("results", []) if isinstance(h, dict)]
        if hits:
            break
    if not hits:
        return []
    hit = next((h for h in hits if h.get("master_id")), hits[0])
    master_id = hit.get("master_id")
    editions: list[dict[str, Any]]
    if master_id:
        versions = _discogs_json(f"/masters/{master_id}/versions?per_page=100", token, ua).get("versions", [])
        editions = [v for v in versions if isinstance(v, dict) and v.get("id")]
        editions.sort(key=lambda v: not _western(v.get("country")))
        editions = [v for v in editions if _western(v.get("country"))] or [hit]
    else:
        editions = [hit]
    out: list[Release] = []
    for v in editions[:MAX_EDITIONS]:
        rec = _discogs_json(f"/releases/{v['id']}", token, ua)
        if not isinstance(rec, dict):
            continue
        tracks = len(_discogs_tracks(rec))
        year = rec.get("year") or hit.get("year")
        artists = [a for a in rec.get("artists", []) if isinstance(a, dict)]
        name = _DISCOGS_SUFFIX.sub("", _clean((artists[0].get("anv") or artists[0].get("name")) if len(artists) == 1 else ""))
        title = _clean(rec.get("title"))
        # the edition's own year is the Western one: the date criterion is the year of the release the search found
        conf = confidence(album, hit.get("year") or year, tracks, title, name, best_hit=True)
        if conf is None:
            continue
        country = _clean(v.get("country") or rec.get("country"))
        labels = [x for x in rec.get("labels", []) if isinstance(x, dict)]
        barcode = next(
            (_clean(x.get("value")) for x in rec.get("identifiers", [])
             if isinstance(x, dict) and str(x.get("type", "")).lower() == "barcode" and x.get("value")), "",
        )
        out.append(Release(
            "discogs", str(v["id"]), title, name, str(year or ""), tracks, conf,
            _detail(f"Discogs {country}".strip(), year, tracks), {"rec": rec},
            {
                "country": country, "western": _western(country), "discogs_id": str(v["id"]), "barcode": barcode,
                "formats": _formats([(f.get("name"), f.get("qty")) for f in rec.get("formats", []) if isinstance(f, dict)]),
                "label": _clean(labels[0].get("name")) if labels else "",
                "catno": _clean(labels[0].get("catno")) if labels else "",
            },
        ))
        if conf == "full":
            break
    out.sort(key=_release_order)
    return out


def _lucene(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def _mb_release(album: AlbumIn, r: dict[str, Any], conf: str | None, best_hit: bool = False) -> Release | None:
    """One MusicBrainz search hit as a release; ``conf`` forces the confidence (a barcode hit is ``full``)."""
    tracks = r.get("track-count") if isinstance(r.get("track-count"), int) else None
    credit = (r.get("artist-credit") or [{}])[0]
    artist = _clean(credit.get("name") or (credit.get("artist") or {}).get("name") or "")
    title = _clean(r.get("title"))
    conf = conf or confidence(album, r.get("date"), tracks, title, artist, best_hit=best_hit)
    if conf is None or not r.get("id"):
        return None
    info_label = next((x for x in r.get("label-info") or [] if isinstance(x, dict)), {})
    return Release(
        "musicbrainz", str(r["id"]), title, artist, str(r.get("date") or ""),
        tracks, conf, _detail("MusicBrainz", r.get("date"), tracks), {},
        {
            "country": _clean(r.get("country")), "barcode": _clean(r.get("barcode")),
            "formats": _formats([(m.get("format"), m.get("disc-count")) for m in r.get("media") or [] if isinstance(m, dict) and m.get("format")]),
            "label": _clean((info_label.get("label") or {}).get("name")),
            "catno": _clean(info_label.get("catalog-number")),
        },
    )


def mb_barcode_releases(album: AlbumIn, barcode: str, ua: str) -> list[Release]:
    """The MusicBrainz releases with this barcode: the same edition, so full confidence."""
    data = _mb_json(f"{MUSICBRAINZ_URL}/release?{_q(query=f'barcode:{barcode}', fmt='json', limit=5)}", ua)
    out = [_mb_release(album, r, "full") for r in data.get("releases", []) if isinstance(r, dict)]
    return sorted((r for r in out if r is not None), key=_release_order)


def _mb_releases(album: AlbumIn, query: str | None, ua: str) -> list[Release]:
    names = album.artist_names()
    parts = [f'release:"{_lucene(album.album)}"']
    if names and not query:
        parts.append(f'artist:"{_lucene(names[0])}"')
    parts.append(f"tracks:{len(album.tracks)}")
    term = " AND ".join(parts)
    data = _mb_json(f"{MUSICBRAINZ_URL}/release?{_q(query=term, fmt='json', limit=5)}", ua)
    out: list[Release] = []
    for n, r in enumerate(x for x in data.get("releases", []) if isinstance(x, dict) and x.get("id")):
        rel = _mb_release(album, r, None, best_hit=n == 0)  # the search's first hit
        if rel is not None:
            out.append(rel)
    out.sort(key=_release_order)
    return out[:MAX_RELEASES]


# ------------------------------------------------------------------ find_release


@dataclass
class IdentityResult:
    """The answer of ``find_release``.

    ``releases``: every release found, grouped by source in the order of ``SOURCES`` (each one carries its
    ``confidence``, ``full`` or ``low``, and ``date_checked``). ``chosen``: the release shown as "the" match.
    ``chosen_by_source``: the release picked at each source that was asked (``None``: nothing found there).
    ``errors``: ``[{"source", "error"}]``, at most one per source: a failing source never fails the lookup.
    """

    chosen: Release | None
    releases: list[Release]
    chosen_by_source: dict[str, Release | None]
    errors: list[dict[str, Any]]


def find_release(
    album: AlbumIn,
    sources: Sequence[str] = SOURCES,
    release: str | None = None,
    query: str | None = None,
    *,
    token: str = "",
    ua: str | None = None,
    extra_names: Sequence[str] = (),
    on_source: Callable[[str, list[Release], Release | None], None] | None = None,
) -> IdentityResult:
    """The shared "which release is this album" service: ask the sources (one after the other) which of their
    releases is the local album and rank what they answer.

    ``sources`` is the subset of ``SOURCES`` to ask (Discogs also needs ``token``). ``query`` replaces the artist
    name used for the searches (and is the free text of the Discogs search); ``extra_names`` are more artist names
    for the iTunes search (e.g. MusicBrainz English aliases). ``release`` (``<source>:<id>``) is the release the
    user picked: for its source it is the chosen one, and it is "the" match of the result.

    Without ``release`` the chosen release of a source is its best one (full confidence first, then Western
    editions, then the earliest date) and "the" match is the first full-confidence chosen release in source
    order, else the first chosen release. A failing source only adds an entry to ``errors``.

    ``on_source(source, found, chosen)`` is called for each source that found something, right after its
    search, and may read more from the source (a failure is recorded as that source's error): it lets a feature
    enrich the releases (the international titles read the tracklist of the chosen one).
    """
    ua = ua if ua is not None else cs_.user_agent("")
    names = [query.strip()] if query and query.strip() else album.artist_names()
    errors: list[dict[str, Any]] = []
    releases: list[Release] = []
    chosen_by_source: dict[str, Release | None] = {}

    def attempt(source: str, fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - one source never fails the whole lookup
            if not any(e["source"] == source for e in errors):
                errors.append({"source": source, "error": cs_.provider_error(exc)})
            return None

    def pick(source: str, found: list[Release]) -> None:
        unique: dict[str, Release] = {}
        for r in found:  # the same release twice (same source, same id) is listed once
            unique.setdefault(r.ref, r)
        found = list(unique.values())
        releases.extend(found)
        want = next((r for r in found if r.ref == release), None)
        chosen = want or (found[0] if found else None)
        chosen_by_source[source] = chosen
        if found and on_source is not None:
            attempt(source, lambda: on_source(source, found, chosen))

    if "itunes" in sources:
        pick("itunes", attempt("itunes", lambda: _itunes_releases(album, [*names, *extra_names], ua)) or [])
    if "discogs" in sources and token:
        pick("discogs", attempt("discogs", lambda: _discogs_releases(album, query, token, ua)) or [])
    if "musicbrainz" in sources:
        pick("musicbrainz", attempt("musicbrainz", lambda: _mb_releases(album, query, ua)) or [])

    checked = has_date(album)
    for r in releases:
        r.date_checked = checked

    ordered = [r for s in SOURCES for r in releases if r.source == s]
    main = next((r for r in ordered if r.ref == release), None) or next(
        (c for s in SOURCES if (c := chosen_by_source.get(s)) is not None and c.confidence == "full"), None
    ) or next((c for s in SOURCES if (c := chosen_by_source.get(s)) is not None), None)
    return IdentityResult(main, ordered, chosen_by_source, errors)
