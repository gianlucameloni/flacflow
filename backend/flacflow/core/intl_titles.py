"""International titles lookup (DESIGN 18.10): iTunes, Discogs (optional) and MusicBrainz.

Nothing here runs by itself: the lookup is made when the user opens the review panel, never when a workspace is
opened and never inside a pipeline rule. The HTTP layer is one function (``_open``) so tests replace it; every
request goes through ``_json`` which keeps an in-process cache (errors are never cached) and applies the
politeness limits: MusicBrainz at most one request per second (shared with the cover search), Discogs at most 60
per minute, honest ``User-Agent`` without personal data.

The result is a list of *candidates* per field (ARTIST, ALBUMARTIST, ALBUM, TITLE); the first full-confidence one
in the order iTunes official, Discogs translation, MusicBrainz alias, MusicBrainz transliteration is the
recommendation. A candidate is *full* only when the release it comes from matches the album on its release date
and its track count (an album without DATE: its track count and its title or artist); one criterion alone is
*low* and is never recommended. When the user picks a release, its candidates come first and are the
recommended ones whatever the automatic confidence (the user chose that edition).
"""

from __future__ import annotations

import json
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ..i18n import Msg
from . import cover_search as cs_
from . import tags as T
from .intl_compose import same
from .scripts import has_cjk, is_latin_script

ITUNES_SEARCH_URL = "https://itunes.apple.com/search"
ITUNES_LOOKUP_URL = "https://itunes.apple.com/lookup"
DISCOGS_URL = "https://api.discogs.com"
MUSICBRAINZ_URL = "https://musicbrainz.org/ws/2"

TIMEOUT = 10.0
MAX_BYTES = 4 * 1024 * 1024
CACHE_SIZE = 512
DURATION_TOLERANCE = 2.0  # seconds
DATE_TOLERANCE_DAYS = 1  # stores publish the release at midnight of their own time zone
DISCOGS_PER_MINUTE = 60
MB_RETRIES = 3
MAX_ARTISTS = 3  # iTunes artists whose catalogue is read
MAX_RELEASES = 10  # release candidates listed per source
MAX_EDITIONS = 5  # Discogs editions whose tracklist is fetched

SOURCES = ("itunes", "discogs", "musicbrainz")
SOURCE_NAMES = {"itunes": "iTunes", "discogs": "Discogs", "musicbrainz": "MusicBrainz"}
FIELDS = T.INTL_BASES  # ARTIST, ALBUMARTIST, ALBUM, TITLE


# ------------------------------------------------------------------ HTTP layer (replaced by the tests)


def _open(url: str, headers: dict[str, str]) -> bytes:
    """One GET; raises ``urllib.error.HTTPError`` / ``URLError`` / ``TimeoutError`` on failure."""
    req = urllib.request.Request(url, headers=headers)  # noqa: S310 - https URLs built from constants
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:  # noqa: S310
        return resp.read(MAX_BYTES + 1)[:MAX_BYTES]


_sleep: Callable[[float], None] = time.sleep
_monotonic: Callable[[], float] = time.monotonic

_cache: OrderedDict[str, Any] = OrderedDict()
_cache_lock = threading.Lock()


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


class _Window:
    """At most ``n`` calls in any ``per`` seconds (blocks the caller until a slot is free)."""

    def __init__(self, n: int, per: float) -> None:
        self.n, self.per = n, per
        self.stamps: deque[float] = deque()
        self.lock = threading.Lock()

    def wait(self) -> None:
        with self.lock:
            now = _monotonic()
            while self.stamps and now - self.stamps[0] >= self.per:
                self.stamps.popleft()
            if len(self.stamps) >= self.n:
                delay = self.per - (now - self.stamps[0])
                if delay > 0:
                    _sleep(delay)
                self.stamps.popleft()
            self.stamps.append(_monotonic())


_discogs_window = _Window(DISCOGS_PER_MINUTE, 60.0)


def _json(url: str, ua: str, headers: dict[str, str] | None = None, gate: Callable[[], None] | None = None) -> Any:
    """GET + JSON with the per-query cache. ``gate`` is the politeness limiter, called only for a real request."""
    with _cache_lock:
        if url in _cache:
            _cache.move_to_end(url)
            return _cache[url]
    if gate is not None:
        gate()
    data = json.loads(_open(url, {"User-Agent": ua, "Accept": "application/json", **(headers or {})}))
    with _cache_lock:  # reached only on success: an error is never cached
        _cache[url] = data
        while len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)
    return data


def _mb_json(url: str, ua: str) -> Any:
    """MusicBrainz: one request per second (shared with the cover search), a few retries when it is busy (503)."""
    for attempt in range(MB_RETRIES):
        try:
            return _json(url, ua, gate=cs_._throttle_musicbrainz)
        except urllib.error.HTTPError as exc:
            if exc.code != 503 or attempt == MB_RETRIES - 1:
                raise
            _sleep(1.0 + attempt)
    raise AssertionError("unreachable")  # pragma: no cover


def _q(**params: Any) -> str:
    return urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})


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


@dataclass
class Cand:
    """One proposed international value. ``scope``: ALBUM (all rows), ARTIST (rows whose value is one of
    ``names``) or TITLE (one track). ``confirmed``: it comes from the release the user picked."""

    scope: str
    value: str
    source: str
    kind: str  # official | translation | alias | transliteration
    confidence: str
    detail: Msg
    note: Msg | None = None
    track_id: int | None = None
    names: tuple[str, ...] = ()
    confirmed: bool = False

    def view(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "value": self.value, "source": self.source, "kind": self.kind,
            "confidence": self.confidence, "detail": self.detail,
        }
        if self.note is not None:
            out["note"] = self.note
        if self.confirmed:
            out["chosen"] = True
        return out


# ------------------------------------------------------------------ matching helpers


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


def _val(value: str, locals_: list[str] | tuple[str, ...], kind: str) -> tuple[str, str]:
    """The value to propose for a local value: the Latin part of a combined title (kind ``translation``) or as is."""
    for local in locals_:
        sp = split_combined(value, local)
        if sp:
            return sp[1], "translation"
    return value, kind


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


# ------------------------------------------------------------------ iTunes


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


def _itunes_releases(album: AlbumIn, names: list[str], ua: str) -> list[Release]:
    out: list[Release] = []
    seen: set[str] = set()
    for aid in _itunes_artists(album, names, ua):
        for cid, r in _itunes_catalogue(aid, ua).items():
            if cid in seen:
                continue
            tracks = r.get("trackCount") if isinstance(r.get("trackCount"), int) else None
            title, artist = _clean(r.get("collectionName")), _clean(r.get("artistName"))
            conf = confidence(album, r.get("releaseDate"), tracks, title, artist)
            if conf is None:
                continue
            seen.add(cid)
            out.append(Release(
                "itunes", cid, title, artist, str(r.get("releaseDate") or "")[:10], tracks, conf,
                _detail(f"iTunes {r['_store']}", r.get("releaseDate"), tracks), {"store": r["_store"]},
                {"store": r["_store"], "formats": [("digital", 1)]},
            ))
        if any(x.confidence == "full" for x in out):
            break
    out.sort(key=_release_order)
    return out[:MAX_RELEASES]


def _itunes_tracks(rel: Release, ua: str) -> list[RemoteTrack]:
    for country, lang in (("us", None), ("jp", "en_us")):
        url = f"{ITUNES_LOOKUP_URL}?{_q(id=rel.id, entity='song', limit=200, country=country, lang=lang)}"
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


def _itunes_cands(album: AlbumIn, rel: Release, ua: str) -> list[Cand]:
    return _itunes_cands_from(album, rel, _itunes_tracks(rel, ua))


def _itunes_cands_from(album: AlbumIn, rel: Release, remote: list[RemoteTrack]) -> list[Cand]:
    title, kind = _val(rel.title, [album.album], "official")
    cands = [Cand("ALBUM", title, "itunes", kind, rel.confidence, rel.detail)]
    if rel.artist:
        name, kind = _val(rel.artist, album.artist_names(), "official")
        cands.append(Cand("ARTIST", name, "itunes", kind, rel.confidence, rel.detail, names=tuple(album.artist_names())))
    local = {t.id: t for t in album.tracks}
    for tid, r in match_tracks(album.tracks, remote).items():
        value, kind = _val(r.title, [local[tid].title], "official")
        cands.append(Cand("TITLE", value, "itunes", kind, rel.confidence, rel.detail, track_id=tid))
    return cands


# ------------------------------------------------------------------ Discogs


_WESTERN = {"us", "usa", "uk", "europe", "worldwide"}
_QUALIFIER = re.compile(
    r"\s*[(\[]\s*(?:english\s+ver(?:sion|\.)?|eng\.?\s+ver(?:sion|\.)?|instrumental(?:\s+ver(?:sion|\.)?)?"
    r"|karaoke(?:\s+ver(?:sion|\.)?)?|off\s+vocal(?:\s+ver(?:sion|\.)?)?|tv\s+size(?:\s+ver(?:sion|\.)?)?)\s*[)\]]\s*$",
    re.IGNORECASE,
)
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


def _discogs_cands(album: AlbumIn, rel: Release) -> list[Cand]:
    title, kind = _val(rel.title, [album.album], "translation")
    cands = [Cand("ALBUM", title, "discogs", kind, rel.confidence, rel.detail)]
    if rel.artist:
        name, kind = _val(rel.artist, album.artist_names(), "translation")
        cands.append(Cand("ARTIST", name, "discogs", kind, rel.confidence, rel.detail, names=tuple(album.artist_names())))
    local = {t.id: t for t in album.tracks}
    for tid, r in match_tracks(album.tracks, _discogs_tracks(rel.raw["rec"])).items():
        value, conf, note = r.title, rel.confidence, None
        combined = split_combined(value, local[tid].title)
        if combined:  # "回想増えた (New Reminiscences)": the Latin part is the translation
            value = combined[1]
        elif _QUALIFIER.search(value) and not _QUALIFIER.search(local[tid].title):
            # "(English Version)", "(Instrumental)"...: another recording, not the same title in another language
            value, conf, note = _QUALIFIER.sub("", value).strip(), "low", Msg("intl.note_version")
        cands.append(Cand("TITLE", value, "discogs", "translation", conf, rel.detail, note, tid))
    return cands


# ------------------------------------------------------------------ MusicBrainz


def _lucene(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def _en_aliases(rec: dict[str, Any]) -> list[str]:
    """The aliases with locale ``en`` exactly, the primary one first; any other locale is ignored."""
    al = [a for a in rec.get("aliases") or [] if isinstance(a, dict) and a.get("locale") == "en" and a.get("name")]
    al.sort(key=lambda a: not a.get("primary"))
    return [_clean(a["name"]) for a in al]


def _mb_artist_cands(album: AlbumIn, names: list[str], ua: str) -> list[Cand]:
    out: list[Cand] = []
    for name in names:
        term = 'artist:"' + _lucene(name) + '"'
        data = _mb_json(f"{MUSICBRAINZ_URL}/artist?{_q(query=term, fmt='json', limit=5)}", ua)
        for a in data.get("artists", []):
            if not isinstance(a, dict):
                continue
            known = [_clean(a.get("name")), _clean(a.get("sort-name")), *(_clean(x.get("name")) for x in a.get("aliases") or [] if isinstance(x, dict))]
            if not any(same(k, name) for k in known if k):
                continue
            detail_alias, detail_sort = Msg("intl.detail_mb_alias"), Msg("intl.detail_mb_sort")
            for v in _en_aliases(a):
                out.append(Cand("ARTIST", v, "musicbrainz", "alias", "full", detail_alias, names=(name,)))
            sort = _clean(a.get("sort-name"))
            if sort and "," not in sort and not same(sort, _clean(a.get("name"))):
                out.append(Cand("ARTIST", sort, "musicbrainz", "transliteration", "full", detail_sort, names=(name,)))
            break
    return out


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
        tracks = r.get("track-count") if isinstance(r.get("track-count"), int) else None
        credit = (r.get("artist-credit") or [{}])[0]
        artist = _clean(credit.get("name") or (credit.get("artist") or {}).get("name") or "")
        title = _clean(r.get("title"))
        conf = confidence(album, r.get("date"), tracks, title, artist, best_hit=n == 0)  # the search's first hit
        if conf is None:
            continue
        info_label = next((x for x in r.get("label-info") or [] if isinstance(x, dict)), {})
        out.append(Release(
            "musicbrainz", str(r["id"]), title, artist, str(r.get("date") or ""),
            tracks, conf, _detail("MusicBrainz", r.get("date"), tracks), {},
            {
                "country": _clean(r.get("country")), "barcode": _clean(r.get("barcode")),
                "formats": _formats([(m.get("format"), m.get("disc-count")) for m in r.get("media") or [] if isinstance(m, dict) and m.get("format")]),
                "label": _clean((info_label.get("label") or {}).get("name")),
                "catno": _clean(info_label.get("catalog-number")),
            },
        ))
    out.sort(key=_release_order)
    return out[:MAX_RELEASES]


def _mb_release_cands(album: AlbumIn, rel: Release, ua: str) -> list[Cand]:
    """Release-group aliases (album title) and recording aliases (track titles), locale ``en`` only."""
    rec = _mb_json(
        f"{MUSICBRAINZ_URL}/release/{urllib.parse.quote(rel.id)}?{_q(inc='recordings+release-groups+aliases', fmt='json')}", ua
    )
    detail = Msg("intl.detail_mb_alias")
    cands = [
        Cand("ALBUM", v, "musicbrainz", "alias", rel.confidence, detail)
        for v in _en_aliases(rec.get("release-group") or {})
    ]
    remote: list[RemoteTrack] = []
    for medium in rec.get("media", []):
        for t in medium.get("tracks", []):
            recording = t.get("recording") or {}
            number = t.get("number") if str(t.get("number") or "").isdigit() else t.get("position")
            remote.append(RemoteTrack(
                medium.get("position"), int(number) if str(number or "").isdigit() else None,
                (t["length"] / 1000.0) if isinstance(t.get("length"), int | float) else None,
                _clean(t.get("title")), "", _en_aliases(recording),
            ))
    for tid, r in match_tracks(album.tracks, remote).items():
        cands.extend(Cand("TITLE", v, "musicbrainz", "alias", rel.confidence, detail, track_id=tid) for v in r.aliases)
    return cands


# ------------------------------------------------------------------ assembling


_RANK = {("itunes", "official"): 0, ("discogs", "translation"): 1, ("musicbrainz", "alias"): 2,
         ("musicbrainz", "transliteration"): 3}


def _rank(c: Cand) -> int:
    return _RANK.get((c.source, c.kind), 4)


def usable(value: str, original: str) -> bool:
    """A candidate is kept only when it differs from the original and is written in the Latin script."""
    return bool(value.strip()) and not same(value, original) and is_latin_script(value)


def recommend(cands: list[Cand], explicit: bool = False) -> int | None:
    """Index of the first full-confidence candidate (the list is in recommendation order); a transliteration
    is never preferred to a translation, official name or alias, even a weaker one.

    ``explicit``: the user picked a release; only its (confirmed) candidates are recommended, the others of
    the list stay available as other names."""
    for i, c in enumerate(cands):
        if c.confidence != "full" or (explicit and not c.confirmed):
            continue
        if not explicit and c.kind == "transliteration" and any(x.kind != "transliteration" for x in cands):
            return None
        return i
    return None


def order(cands: list[Cand]) -> list[Cand]:
    """Recommendation order (the picked release's candidates first); identical values of the same source and
    kind are listed once."""
    out: list[Cand] = []
    seen: set[tuple[str, str, str]] = set()
    for c in sorted(cands, key=lambda c: (not c.confirmed, _rank(c))):
        key = (c.source, c.kind, c.value.casefold())
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out


def rows_of(album: AlbumIn, tags_by_track: dict[int, T.Tags]) -> list[dict[str, Any]]:
    """The editable rows: ARTIST / ALBUMARTIST / ALBUM grouped by distinct value, TITLE one per track."""
    rows: list[dict[str, Any]] = []
    for base in ("ARTIST", "ALBUMARTIST", "ALBUM"):
        groups: dict[str, dict[str, Any]] = {}
        for t in album.tracks:
            tags = tags_by_track[t.id]
            intl = T.get_values(tags, base + T.INTL_SUFFIX)
            for i, v in enumerate(T.get_values(tags, base)):
                if not v.strip():
                    continue
                g = groups.setdefault(v, {"tag": base, "track_ids": [], "current": v, "existing": None})
                g["track_ids"].append(t.id)
                if g["existing"] is None and i < len(intl) and intl[i].strip():
                    g["existing"] = intl[i]
        rows.extend(groups.values())
    for t in album.tracks:
        tags = tags_by_track[t.id]
        title = T.get_first(tags, "TITLE") or ""
        intl_title = T.get_first(tags, "TITLE_INTL")
        rows.append({"tag": "TITLE", "track_ids": [t.id], "current": title, "existing": intl_title or None})
    return rows


def _applies(c: Cand, row: dict[str, Any]) -> bool:
    if c.scope == "ALBUM":
        return row["tag"] == "ALBUM"
    if c.scope == "ARTIST":
        return row["tag"] in ("ARTIST", "ALBUMARTIST") and any(same(row["current"], n) for n in c.names)
    return row["tag"] == "TITLE" and c.track_id in row["track_ids"]


def build_fields(rows: list[dict[str, Any]], cands: list[Cand], explicit: bool = False) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        mine = order([c for c in cands if _applies(c, row) and usable(c.value, row["current"])])
        out.append({
            **row, "intl_tag": row["tag"] + T.INTL_SUFFIX,
            "candidates": [c.view() for c in mine], "recommended": recommend(mine, explicit),
        })
    return out


# ------------------------------------------------------------------ orchestration


def provides_of(album: AlbumIn, rel: Release, cands: list[Cand] | None) -> dict[str, Any]:
    """What the release gives for this album: a usable (Latin, different) album title, artist and track titles.
    ``tracks`` is ``None`` while the source's tracklist is unknown (only the picked release of iTunes and
    MusicBrainz is read; a Discogs release carries its tracklist)."""
    names = album.artist_names()
    meta: list[Cand] = [
        Cand("ALBUM", _val(rel.title, [album.album], "x")[0], rel.source, "x", rel.confidence, rel.detail),
        *([Cand("ARTIST", _val(rel.artist, names, "x")[0], rel.source, "x", rel.confidence, rel.detail)] if rel.artist else []),
    ]
    mine = [*meta, *(cands or [])]
    local = {t.id: t.title for t in album.tracks}
    has_album = any(c.scope == "ALBUM" and usable(c.value, album.album) for c in mine)
    has_artist = any(c.scope == "ARTIST" and any(usable(c.value, n) for n in names) for c in mine)
    tracks: int | None = None
    if cands is not None:
        tracks = len({c.track_id for c in cands if c.scope == "TITLE" and c.track_id in local and usable(c.value, local[c.track_id])})
    return {"album": has_album, "artist": has_artist, "tracks": tracks, "tracks_total": len(album.tracks)}


def search(
    album: AlbumIn,
    tags_by_track: dict[int, T.Tags],
    version: str,
    token: str = "",
    query: str | None = None,
    release: str | None = None,
) -> dict[str, Any]:
    """Ask the sources (one after the other; a failing source only adds an entry to ``errors``).

    ``query`` replaces the artist name used for the searches (and is the free text of the Discogs search);
    ``release`` (``<source>:<id>``) switches the release used for its source: its candidates come first, are
    treated as confirmed by the user and are the only ones recommended.
    """
    ua = cs_.user_agent(version)
    names = [query.strip()] if query and query.strip() else album.artist_names()
    errors: list[dict[str, Any]] = []
    cands: list[Cand] = []
    releases: list[Release] = []
    chosen_by_source: dict[str, Release | None] = {}

    def attempt(source: str, fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - one source never fails the whole lookup
            if not any(e["source"] == source for e in errors):
                errors.append({"source": source, "error": cs_.provider_error(exc)})
            return None

    def pick(source: str, found: list[Release]) -> Release | None:
        unique: dict[str, Release] = {}
        for r in found:  # the same release twice (same source, same id) is listed once
            unique.setdefault(r.ref, r)
        found = list(unique.values())
        releases.extend(found)
        want = next((r for r in found if r.ref == release), None)
        chosen = want or (found[0] if found else None)
        chosen_by_source[source] = chosen
        return chosen

    def add(rel: Release, new: list[Cand] | None) -> None:
        """``new`` is ``None`` when the source failed: nothing is known about what the release provides."""
        if new is None:
            return
        if rel.ref == release:  # the user picked this edition: its names are confirmed
            for c in new:
                c.confirmed = True
                if c.confidence == "low" and c.note is None:
                    c.confidence = "full"
        rel.provides = provides_of(album, rel, new)
        cands.extend(new)

    # MusicBrainz artist names first: their English aliases also feed the iTunes artist search
    mb_artist = attempt("musicbrainz", lambda: _mb_artist_cands(album, names, ua)) or []
    cands.extend(mb_artist)
    aliases = [c.value for c in mb_artist if c.kind == "alias"]

    found = attempt("itunes", lambda: _itunes_releases(album, [*names, *aliases], ua)) or []
    if (rel := pick("itunes", found)) is not None:
        add(rel, attempt("itunes", lambda: _itunes_cands(album, rel, ua)))

    sources = {"discogs": "ok" if token else "not_configured"}
    if token:
        found = attempt("discogs", lambda: _discogs_releases(album, query, token, ua)) or []
        for r in found:  # the tracklist of every Discogs edition is already in hand
            r.provides = provides_of(album, r, _discogs_cands(album, r))
        if (rel := pick("discogs", found)) is not None:
            add(rel, attempt("discogs", lambda: _discogs_cands(album, rel)))

    found = attempt("musicbrainz", lambda: _mb_releases(album, query, ua)) or []
    if (rel := pick("musicbrainz", found)) is not None:
        add(rel, attempt("musicbrainz", lambda: _mb_release_cands(album, rel, ua)))

    checked = has_date(album)
    for r in releases:
        r.date_checked = checked
        if r.provides is None:  # an unpicked iTunes / MusicBrainz release: only its own title and artist are known
            r.provides = provides_of(album, r, None)

    # the release shown as "the" match: the requested one, else the first full-confidence in source order
    ordered = [r for s in SOURCES for r in releases if r.source == s]
    main = next((r for r in ordered if r.ref == release), None) or next(
        (c for s in SOURCES if (c := chosen_by_source.get(s)) is not None and c.confidence == "full"), None
    ) or next((c for s in SOURCES if (c := chosen_by_source.get(s)) is not None), None)
    return {
        "release_candidates": [r.view() for r in ordered],
        "chosen": main.ref if main else None,
        "fields": build_fields(rows_of(album, tags_by_track), cands, explicit=any(r.ref == release for r in releases)),
        "errors": errors,
        "sources": sources,
    }
