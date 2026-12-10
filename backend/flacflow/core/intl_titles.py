"""International titles lookup (DESIGN 18.10): iTunes, Discogs (optional) and MusicBrainz.

Nothing here runs by itself: the lookup is made when the user opens the review panel, never when a workspace is
opened and never inside a pipeline rule. The HTTP layer is one function (``_open``) so tests replace it; every
request goes through ``_json`` which keeps an in-process cache (errors are never cached) and applies the
politeness limits: MusicBrainz at most one request per second (shared with the cover search), Discogs at most 60
per minute, honest ``User-Agent`` without personal data.

The result is a list of *candidates* per field (ARTIST, ALBUMARTIST, ALBUM, TITLE); the first full-confidence one
in the order iTunes official, Discogs translation, MusicBrainz alias, MusicBrainz transliteration is the
recommendation. A candidate is *full* only when the release it comes from matches the album on its release date
and its track count; one criterion alone is *low* and is never recommended.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ..i18n import Msg
from . import cover_search as cs_
from . import tags as T
from .intl_compose import same
from .scripts import is_latin_script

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
    """A release found at one source (internal; ``view()`` is what the API shows)."""

    source: str
    id: str
    title: str
    artist: str
    date: str
    tracks: int | None
    confidence: str  # "full" | "low"
    detail: Msg
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def ref(self) -> str:
        return f"{self.source}:{self.id}"

    def view(self) -> dict[str, Any]:
        return {
            "source": self.source, "id": self.ref, "title": self.title, "artist": self.artist,
            "date": self.date, "tracks": self.tracks, "confidence": self.confidence, "detail": self.detail,
        }


@dataclass
class Cand:
    """One proposed international value. ``scope``: ALBUM (all rows), ARTIST (rows whose value is one of
    ``names``) or TITLE (one track)."""

    scope: str
    value: str
    source: str
    kind: str  # official | translation | alias | transliteration
    confidence: str
    detail: Msg
    note: Msg | None = None
    track_id: int | None = None
    names: tuple[str, ...] = ()

    def view(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "value": self.value, "source": self.source, "kind": self.kind,
            "confidence": self.confidence, "detail": self.detail,
        }
        if self.note is not None:
            out["note"] = self.note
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


def confidence(album: AlbumIn, rel_date: Any, rel_tracks: int | None) -> str | None:
    """``full``: date and track count agree; ``low``: only one of them; ``None``: neither."""
    ok = int(date_matches(album.date, rel_date)) + int(bool(rel_tracks) and rel_tracks == len(album.tracks))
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
    for aid in _itunes_artists(album, names, ua):
        for cid, r in _itunes_catalogue(aid, ua).items():
            tracks = r.get("trackCount") if isinstance(r.get("trackCount"), int) else None
            conf = confidence(album, r.get("releaseDate"), tracks)
            if conf is None:
                continue
            out.append(Release(
                "itunes", cid, _clean(r.get("collectionName")), _clean(r.get("artistName")),
                str(r.get("releaseDate") or "")[:10], tracks, conf,
                _detail(f"iTunes {r['_store']}", r.get("releaseDate"), tracks), {"store": r["_store"]},
            ))
        if any(x.confidence == "full" for x in out):
            break
    out.sort(key=lambda x: x.confidence != "full")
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
    cands = [Cand("ALBUM", rel.title, "itunes", "official", rel.confidence, rel.detail)]
    if rel.artist:
        cands.append(Cand("ARTIST", rel.artist, "itunes", "official", rel.confidence, rel.detail,
                          names=tuple(album.artist_names())))
    for tid, r in match_tracks(album.tracks, _itunes_tracks(rel, ua)).items():
        cands.append(Cand("TITLE", r.title, "itunes", "official", rel.confidence, rel.detail, track_id=tid))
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
        # the edition's own year is the Western one: the date criterion is the year of the release the search found
        ok = int(tracks == len(album.tracks)) + int(date_matches(album.date, hit.get("year") or year))
        if not ok:
            continue
        conf = "full" if ok == 2 else "low"
        artists = [a for a in rec.get("artists", []) if isinstance(a, dict)]
        name = _clean((artists[0].get("anv") or artists[0].get("name")) if len(artists) == 1 else "")
        out.append(Release(
            "discogs", str(v["id"]), _clean(rec.get("title")), _DISCOGS_SUFFIX.sub("", name), str(year or ""),
            tracks, conf, _detail(f"Discogs {v.get('country') or rec.get('country') or ''}".strip(), year, tracks),
            {"rec": rec},
        ))
        if conf == "full":
            break
    out.sort(key=lambda x: x.confidence != "full")
    return out


def _discogs_cands(album: AlbumIn, rel: Release) -> list[Cand]:
    cands = [Cand("ALBUM", rel.title, "discogs", "translation", rel.confidence, rel.detail)]
    if rel.artist:
        cands.append(Cand("ARTIST", rel.artist, "discogs", "translation", rel.confidence, rel.detail,
                          names=tuple(album.artist_names())))
    local = {t.id: t for t in album.tracks}
    for tid, r in match_tracks(album.tracks, _discogs_tracks(rel.raw["rec"])).items():
        title, conf, note = r.title, rel.confidence, None
        if _QUALIFIER.search(title) and not _QUALIFIER.search(local[tid].title):
            # "(English Version)", "(Instrumental)"...: another recording, not the same title in another language
            title, conf, note = _QUALIFIER.sub("", title).strip(), "low", Msg("intl.note_version")
        cands.append(Cand("TITLE", title, "discogs", "translation", conf, rel.detail, note, tid))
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
    for r in data.get("releases", []):
        if not isinstance(r, dict) or not r.get("id"):
            continue
        tracks = r.get("track-count") if isinstance(r.get("track-count"), int) else None
        conf = confidence(album, r.get("date"), tracks)
        if conf is None:
            continue
        credit = (r.get("artist-credit") or [{}])[0]
        artist = credit.get("name") or (credit.get("artist") or {}).get("name") or ""
        out.append(Release(
            "musicbrainz", str(r["id"]), _clean(r.get("title")), _clean(artist), str(r.get("date") or ""),
            tracks, conf, _detail("MusicBrainz", r.get("date"), tracks),
        ))
    out.sort(key=lambda x: x.confidence != "full")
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


def recommend(cands: list[Cand]) -> int | None:
    """Index of the first full-confidence candidate (the list is in recommendation order); a transliteration
    is never preferred to a translation, official name or alias, even a weaker one."""
    for i, c in enumerate(cands):
        if c.confidence != "full":
            continue
        if c.kind == "transliteration" and any(x.kind != "transliteration" for x in cands):
            return None
        return i
    return None


def order(cands: list[Cand]) -> list[Cand]:
    """Recommendation order; identical values of the same source and kind are listed once."""
    out: list[Cand] = []
    seen: set[tuple[str, str, str]] = set()
    for c in sorted(cands, key=_rank):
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


def build_fields(rows: list[dict[str, Any]], cands: list[Cand]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        mine = order([c for c in cands if _applies(c, row) and usable(c.value, row["current"])])
        out.append({
            **row, "intl_tag": row["tag"] + T.INTL_SUFFIX,
            "candidates": [c.view() for c in mine], "recommended": recommend(mine),
        })
    return out


# ------------------------------------------------------------------ orchestration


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
    ``release`` (``<source>:<id>``) switches the release used for its source.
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
        releases.extend(found)
        want = next((r for r in found if r.ref == release), None)
        chosen = want or (found[0] if found else None)
        chosen_by_source[source] = chosen
        return chosen

    # MusicBrainz artist names first: their English aliases also feed the iTunes artist search
    mb_artist = attempt("musicbrainz", lambda: _mb_artist_cands(album, names, ua)) or []
    cands.extend(mb_artist)
    aliases = [c.value for c in mb_artist if c.kind == "alias"]

    found = attempt("itunes", lambda: _itunes_releases(album, [*names, *aliases], ua)) or []
    if (rel := pick("itunes", found)) is not None:
        cands.extend(attempt("itunes", lambda: _itunes_cands(album, rel, ua)) or [])

    sources = {"discogs": "ok" if token else "not_configured"}
    if token:
        found = attempt("discogs", lambda: _discogs_releases(album, query, token, ua)) or []
        if (rel := pick("discogs", found)) is not None:
            cands.extend(attempt("discogs", lambda: _discogs_cands(album, rel)) or [])

    found = attempt("musicbrainz", lambda: _mb_releases(album, query, ua)) or []
    if (rel := pick("musicbrainz", found)) is not None:
        cands.extend(attempt("musicbrainz", lambda: _mb_release_cands(album, rel, ua)) or [])

    # the release shown as "the" match: the requested one, else the first full-confidence in source order
    ordered = [r for s in SOURCES for r in releases if r.source == s]
    main = next((r for r in ordered if r.ref == release), None) or next(
        (c for s in SOURCES if (c := chosen_by_source.get(s)) is not None and c.confidence == "full"), None
    ) or next((c for s in SOURCES if (c := chosen_by_source.get(s)) is not None), None)
    return {
        "release_candidates": [r.view() for r in ordered],
        "chosen": main.ref if main else None,
        "fields": build_fields(rows_of(album, tags_by_track), cands),
        "errors": errors,
        "sources": sources,
    }
