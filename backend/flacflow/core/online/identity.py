"""Which remote release (MusicBrainz, Discogs) is this local album? (DESIGN 18.10)

``find_release`` is the shared service; the per-source searches, the confidence of a match and the release order
are its parts. A heuristic match requires title or artist evidence, the same track count and a matching date
when one is available. The order of search hits cannot supply identity evidence.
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
from .. import markets
from ..scripts import has_cjk, is_latin_script
from . import DEFAULT_DURATION_PERCENT
from .http import (
    DISCOGS_URL,
    MUSICBRAINZ_URL,
    _discogs_window,
    _json,
    _mb_json,
    _q,
)

DURATION_TOLERANCE = 2.0  # seconds
DATE_TOLERANCE_DAYS = 1
MAX_RELEASES = 10  # release candidates listed per source
MAX_EDITIONS = 5  # Discogs editions whose tracklist is fetched

SOURCES = ("musicbrainz", "discogs")
SOURCE_NAMES = {"musicbrainz": "MusicBrainz", "discogs": "Discogs", "itunes": "iTunes"}


# ------------------------------------------------------------------ input model


@dataclass
class TrackIn:
    id: int
    disc: int
    number: int | None
    duration: float | None
    title: str
    original_title: str = ""
    isrc: str = ""
    recording_id: str = ""


@dataclass
class AlbumIn:
    artist: str  # ARTIST of the first track (original script)
    albumartist: str
    album: str
    date: str  # DATE / YEAR as tagged ("2016-08-24", "2016", "")
    tracks: list[TrackIn]
    store: str = ""
    product_id: str = ""
    declared_tracks: int | None = None
    declared_discs: int | None = None
    identifiers: dict[str, str] = field(default_factory=dict)
    originals: dict[str, list[str]] = field(default_factory=dict)
    removed: set[str] = field(default_factory=set)
    conflicts: set[str] = field(default_factory=set)
    aliases: list[str] = field(default_factory=list)
    duration_percent: float = DEFAULT_DURATION_PERCENT
    markets: markets.Config = field(default_factory=dict)

    def artist_names(self) -> list[str]:
        name = self.albumartist.strip() or self.artist.strip()
        return [name] if name else []


@dataclass
class RemoteTrack:
    disc: int | None
    number: int | None
    duration: float | None
    title: str
    artist: str = ""
    aliases: list[str] = field(default_factory=list)
    store_track_id: str = ""
    store_date: str = ""
    recording_id: str = ""
    isrc: str = ""


@dataclass
class Release:
    """A release found at one source (internal; ``view()`` is what the API shows).

    ``info`` holds what tells two editions of the same title apart: ``country``, ``formats`` (``[(name, qty)]``),
    ``label``, ``catno``, ``barcode`` and ``discogs_id``. ``provides`` says what the release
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
    date_matches: bool = False
    tracklist: list[RemoteTrack] | None = None
    tracklist_matches: bool | None = None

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
            "barcode": i.get("barcode") or None,
            "discogs_id": i.get("discogs_id") or None,
            **({"store": i["store"]} if self.source == "itunes" and i.get("store") else {}),
            "provides": self.provides, "date_checked": self.date_checked, "date_matches": self.date_matches,
            **({"tracklist_matches": self.tracklist_matches} if self.tracklist_matches is not None else {}),
        }


_DATE = re.compile(r"(\d{4})(?:[-./](\d{1,2}))?(?:[-./](\d{1,2}))?")


def _parse_date(text: Any) -> tuple[int, int | None, int | None] | None:
    m = _DATE.search(str(text or ""))
    if not m:
        return None
    year, month, day = (int(v) if v else None for v in m.groups())
    try:
        date(year, month if month is not None else 1, day if day is not None else 1)
    except ValueError:
        return None
    return year, month, day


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
    """Match the work on a title or a named artist. Provider ranking is never proof."""
    if title and _loose(title) == _loose(album.album):
        return True
    if title and (sp := split_combined(title, album.album)) is not None and _loose(sp[0]) == _loose(album.album):
        return True
    name = _loose(artist)
    return name not in {"", "various", "variousartists"} and any(name == _loose(n) for n in album.artist_names())


def confidence(
    album: AlbumIn, rel_date: Any, rel_tracks: int | None, title: str = "", artist: str = "", best_hit: bool = False
) -> str | None:
    """``full``: date, identity and track count agree; ``low``: only one of them; ``None``: neither.

    An album without a DATE has nothing to check the date against: it is "not checked", not "not matching". Then
    ``full`` needs the track count AND the same title or artist (see ``identity_matches``); the track count alone is ``low``.
    """
    tracks_ok = bool(rel_tracks) and rel_tracks == len(album.tracks)
    if not has_date(album):
        if not tracks_ok:
            return None
        return "full" if identity_matches(album, title, "", best_hit) else "low"
    ok = int(date_matches(album.date, rel_date)) + int(tracks_ok)
    return "full" if ok == 2 and identity_matches(album, title, artist, best_hit) else "low" if ok else None


_VARIANT = re.compile(r"\b(live|demo|instrumental|remix|karaoke|acoustic|radio edit|remaster(?:ed)?)\b", re.I)


def duration_matches(local: float, remote: float, percent: float) -> bool:
    """Inclusive bounds relative to the local length, only for matching disc and track positions."""
    return abs(local - remote) <= local * percent / 100 + 1e-9


def align_tracks(
    local: list[TrackIn], remote: list[RemoteTrack], percent: float = DEFAULT_DURATION_PERCENT,
) -> list[dict[str, Any]]:
    """One row per local occurrence. A conflict at a known position cannot transfer a title.

    A unique duration is a fallback only for missing positions. Equal-duration songs never
    consume one another's matches. Keep remote indices for the UI, including rejected pairs.
    """
    loc = Counter((t.disc, t.number) for t in local if t.number)
    positions: dict[tuple[int, int], list[int]] = {}
    for n, r in enumerate(remote):
        if r.number:
            positions.setdefault((r.disc or 1, r.number), []).append(n)
    titles = {_loose(r.title) for r in remote if r.title}
    rows = []
    for t in local:
        pos = (t.disc, t.number)
        hits = positions.get(pos, [])
        idx = None
        reason = "unmatched"
        verified = False
        if loc[pos] > 1 or len(hits) > 1:
            reason = "ambiguous_position"
        elif hits:
            idx = hits[0]
            r = remote[idx]
            title = t.original_title or t.title
            variants = {x.casefold() for x in _VARIANT.findall(title)}
            other = {x.casefold() for x in _VARIANT.findall(r.title)}
            if (t.recording_id and r.recording_id and t.recording_id != r.recording_id) or (
                t.isrc and r.isrc and t.isrc != r.isrc
            ):
                reason = "recording_conflict"
            elif t.duration and r.duration and not duration_matches(t.duration, r.duration, percent):
                reason = "duration_conflict"
            elif variants != other and (variants or other) and title and r.title:
                reason = "version_conflict"
            elif t.title and _loose(t.title) != _loose(r.title) and _loose(t.title) in titles:
                reason = "order_conflict"
            else:
                verified = bool((t.duration and r.duration) or (t.recording_id and r.recording_id)
                                or (t.isrc and r.isrc) or (t.title and _loose(t.title) == _loose(r.title)))
                reason = "corroborated" if verified else "position"
        elif t.duration:
            near = [n for n, r in enumerate(remote)
                    if (r.disc or 1) == t.disc and not loc[(r.disc or 1, r.number)]
                    and r.duration and abs(r.duration - t.duration) <= DURATION_TOLERANCE]
            if len(near) == 1 and sum(
                1 for track in local if track.disc == t.disc and track.duration
                and abs(track.duration - remote[near[0]].duration) <= DURATION_TOLERANCE
            ) == 1:
                idx = near[0]
                other_track = remote[idx]
                if (t.recording_id and other_track.recording_id and t.recording_id != other_track.recording_id) or (
                    t.isrc and other_track.isrc and t.isrc != other_track.isrc
                ):
                    reason = "recording_conflict"
                elif t.title and other_track.title and (
                    _VARIANT.findall((t.original_title or t.title).casefold()) != _VARIANT.findall(other_track.title.casefold())
                ):
                    reason = "version_conflict"
                else:
                    reason = "unique_duration"
            elif near:
                reason = "ambiguous_duration"
        rows.append({"local_id": t.id, "remote_index": idx, "reason": reason, "verified": verified})
    return rows


def match_tracks(
    local: list[TrackIn], remote: list[RemoteTrack], percent: float = DEFAULT_DURATION_PERCENT,
) -> dict[int, RemoteTrack]:
    return {row["local_id"]: remote[row["remote_index"]] for row in align_tracks(local, remote, percent)
            if row["reason"] in ("corroborated", "position", "unique_duration")}


def positioned_durations(tracks: Sequence[TrackIn | RemoteTrack]) -> dict[tuple[int, int], float]:
    """Durations by disc and track number, requiring a unique position and duration for every track."""
    positions = {
        (t.disc or 1, t.number): t.duration
        for t in tracks
        if type(t.number) is int and t.number > 0 and t.duration is not None and t.duration > 0
        and (t.disc is None or type(t.disc) is int and t.disc > 0)
    }
    return positions if len(positions) == len(tracks) and len(positions) >= 2 else {}


def track_durations_match(
    local: dict[tuple[int, int], float], remote: Sequence[RemoteTrack], percent: float = DEFAULT_DURATION_PERCENT,
) -> bool | None:
    lengths = positioned_durations(remote)
    if not local or lengths.keys() != local.keys():
        return None
    return all(duration_matches(duration, lengths[position], percent) for position, duration in local.items())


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


def _discogs_credit(rec: dict[str, Any]) -> str:
    return " ".join(
        part for a in rec.get("artists") or [] if isinstance(a, dict)
        for part in (_DISCOGS_SUFFIX.sub("", _clean(a.get("anv") or a.get("name"))), _clean(a.get("join")))
        if part
    )


def _discogs_tracks(rec: dict[str, Any]) -> list[RemoteTrack]:
    out = []
    for t in rec.get("tracklist", []):
        if not isinstance(t, dict) or t.get("type_", "track") != "track":
            continue
        pos = t.get("position")
        disc, number = _discogs_position(pos)
        if re.fullmatch(r"[A-Z]\d+", str(pos), re.I):
            disc, number = 1, len(out) + 1
        out.append(RemoteTrack(disc, number, _duration(t.get("duration")), _clean(t.get("title")), _discogs_credit(t)))
    return out


def _discogs_releases(album: AlbumIn, query: str | None, token: str, ua: str) -> list[Release]:
    names = album.artist_names()
    attempts: list[str] = []
    if names and not query:  # the exact search first, the free text when it finds nothing
        attempts.append(_q(type="release", artist=names[0], release_title=album.album, per_page=10))
    if manual := filters(query):
        query = " ".join(manual.get(k, "") for k in ("artist", "album")).strip()
        if not query:
            return []
    free = query or " ".join(x for x in (names[0] if names else "", album.album) if x)
    attempts.append(_q(type="release", q=free, per_page=10))
    hits: list[dict[str, Any]] = []
    for att in attempts:
        hits = [h for h in _discogs_json(f"/database/search?{att}", token, ua).get("results", []) if isinstance(h, dict)]
        if hits:
            break
    if not hits:
        return []
    codes = markets.order(album.markets, "discogs")
    hits.sort(key=lambda h: markets.rank(codes, h.get("country")))
    hit = next((h for h in hits if h.get("master_id")), hits[0])
    master_id = hit.get("master_id")
    editions: list[dict[str, Any]]
    if master_id:
        versions = _discogs_json(f"/masters/{master_id}/versions?per_page=100", token, ua).get("versions", [])
        editions = [v for v in versions if isinstance(v, dict) and v.get("id")]
        editions = [hit, *(v for v in editions if v["id"] != hit["id"])] if hit.get("id") else editions
        editions.sort(key=lambda v: not date_matches(album.date, v.get("released") or v.get("year")))
    else:
        editions = hits if codes else [hit]
    if codes:
        # Try different markets before spending the five-detail budget on extra pressings.
        buckets: dict[int, list[dict[str, Any]]] = {}
        for v in editions:
            buckets.setdefault(markets.rank(codes, v.get("country")), []).append(v)
        groups = [buckets[k] for k in sorted(buckets)]
        editions = [group[0] for group in groups] + [v for group in groups for v in group[1:]]
    return discogs_editions(album, editions, token, ua)


def discogs_editions(
    album: AlbumIn, editions: list[dict[str, Any]], token: str, ua: str, *, direct: bool = False,
) -> list[Release]:
    out: list[Release] = []
    failures = []
    codes = markets.order(album.markets, "discogs")
    if not direct and markets.strict(album.markets, "discogs"):
        editions = [v for v in editions if not v.get("country") or markets.allowed(album.markets, "discogs", v["country"])]
    for v in editions[:MAX_EDITIONS]:
        try:
            rec = _discogs_json(f"/releases/{v['id']}", token, ua)
        except Exception as exc:  # noqa: BLE001 - other editions may still be available
            failures.append(exc)
            continue
        if not isinstance(rec, dict) or not rec.get("title") or str(rec.get("id", v["id"])) != str(v["id"]):
            continue
        tracks = len(_discogs_tracks(rec))
        year = rec.get("released") or rec.get("year") or v.get("released") or v.get("year")
        name = _discogs_credit(rec)
        title = _clean(rec.get("title"))
        conf = confidence(album, year, tracks, title, name) or ("low" if direct or album.declared_tracks else None)
        if conf is None:
            continue
        country = _clean(v.get("country") or rec.get("country"))
        if not direct and not markets.allowed(album.markets, "discogs", country):
            continue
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
    if not out and failures:
        raise failures[0]
    out.sort(key=lambda r: (r.confidence != "full", markets.rank(codes, r.info["country"]), _release_order(r)))
    return out


def filters(query: str | None) -> dict[str, str]:
    if not query or not query.startswith(("artist:", "album:", "tracks:", "id:")):
        return {}
    return {key: value.strip() for part in query.split("|")
            for key, _, value in [part.partition(":")] if key in {"artist", "album", "tracks", "id", "store"}}


def _lucene(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def _mb_release(album: AlbumIn, r: dict[str, Any], conf: str | None, best_hit: bool = False) -> Release | None:
    """One MusicBrainz search hit as a release; ``conf`` forces the confidence (barcode match checked separately)."""
    tracks = r.get("track-count") if isinstance(r.get("track-count"), int) else None
    artist = _clean("".join(
        str(c.get("name") or (c.get("artist") or {}).get("name") or "") + str(c.get("joinphrase") or "")
        for c in r.get("artist-credit") or [] if isinstance(c, dict)
    ))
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
            "formats": _formats([(m.get("format"), 1) for m in r.get("media") or [] if isinstance(m, dict) and m.get("format")]),
            "label": _clean((info_label.get("label") or {}).get("name")),
            "catno": _clean(info_label.get("catalog-number")),
        },
    )


def mb_barcode_releases(album: AlbumIn, barcode: str, ua: str) -> list[Release]:
    """UPC-A and zero-prefixed EAN-13 represent the same barcode."""
    out = []
    variants = [barcode]
    if len(barcode) == 12:
        variants.append("0" + barcode)
    elif len(barcode) == 13 and barcode.startswith("0"):
        variants.append(barcode[1:])
    for value in variants:
        term = f"barcode:{value}"
        if markets.strict(album.markets, "musicbrainz"):
            term = markets.query(term, markets.order(album.markets, "musicbrainz"))
        data = _mb_json(f"{MUSICBRAINZ_URL}/release?{_q(query=term, fmt='json', limit=5)}", ua)
        out = [_mb_release(album, r, "full" if r.get("track-count") == len(album.tracks) else "low")
               for r in data.get("releases", []) if isinstance(r, dict) and r.get("barcode") in variants
               and markets.allowed(album.markets, "musicbrainz", r.get("country"))]
        if out:
            break
    return sorted((r for r in out if r is not None), key=_release_order)


def _mb_releases(album: AlbumIn, query: str | None, ua: str) -> list[Release]:
    names = album.artist_names()
    manual = filters(query)
    title = manual.get("album", "") if manual else album.album
    parts = [f'release:"{_lucene(title)}"'] if title.strip() else []
    if artist := (manual.get("artist") if manual else query or (names[0] if names else "")):
        parts.append(f'artist:"{_lucene(artist)}"')
    if not manual:
        parts.append(f"tracks:{album.declared_tracks or len(album.tracks)}")
    elif manual.get("tracks", "").isdecimal():
        parts.append("tracks:" + manual["tracks"])
    if not parts:
        return []
    term = " AND ".join(parts)
    codes = markets.order(album.markets, "musicbrainz")
    if codes:
        preferred = _mb_hits(album, markets.query(term, codes), manual, ua, 25)
        if markets.strict(album.markets, "musicbrainz") or any(r.confidence == "full" and identity_matches(album, r.title, "", False) for r in preferred):
            return preferred
        more = _mb_hits(album, term, manual, ua, 5)
        combined = {r.ref: r for r in preferred + more}
        return sorted(combined.values(), key=lambda r: r.confidence != "full")[:MAX_RELEASES]
    return _mb_hits(album, term, manual, ua, 5)


def _mb_hits(album: AlbumIn, term: str, manual: dict[str, str], ua: str, limit: int) -> list[Release]:
    codes = markets.order(album.markets, "musicbrainz")
    data = _mb_json(f"{MUSICBRAINZ_URL}/release?{_q(query=term, fmt='json', limit=limit)}", ua)
    out: list[Release] = []
    for n, r in enumerate(x for x in data.get("releases", []) if isinstance(x, dict) and x.get("id")):
        if not markets.allowed(album.markets, "musicbrainz", r.get("country")):
            continue
        rel = _mb_release(album, r, None, best_hit=n == 0)  # the search's first hit
        if not rel and (manual or album.declared_tracks):
            rel = _mb_release(album, r, "low")
        if rel is not None:
            out.append(rel)
    out.sort(key=lambda r: (r.confidence != "full", markets.rank(codes, r.info["country"]), _release_order(r)))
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
    itunes: bool = False,
    extra_artist_names: Sequence[str] = (),
    verify_itunes_tracks: bool = False,
    storefront: str = "",
    on_source: Callable[[str, list[Release], Release | None], None] | None = None,
) -> IdentityResult:
    """The shared "which release is this album" service: ask the sources (one after the other) which of their
    releases is the local album and rank what they answer.

    ``sources`` is the subset of ``SOURCES`` to ask (Discogs also needs ``token``). ``query`` is the free text of the
    Discogs search and overrides the artist at MusicBrainz. ``release`` (``<source>:<id>``) is the release the
    user picked: for its source it is the chosen one, and it is "the" match of the result.

    Without ``release`` the chosen release of a source is its best one (full confidence first, then Western
    editions, then the earliest date) and "the" match is the first full-confidence chosen release in source
    order, else the first chosen release. A failing source only adds an entry to ``errors``.

    ``verify_itunes_tracks`` lets international-title lookups use matching tracklists to confirm the same work.

    ``on_source(source, found, chosen)`` is called for each source that found something, right after its
    search, and may read more from the source (a failure is recorded as that source's error): it lets a feature
    enrich the releases (the international titles read the tracklist of the chosen one).
    """
    ua = ua if ua is not None else cs_.user_agent("")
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
        pinned = source == "itunes" and storefront and release and release.startswith("itunes:")
        if pinned:
            found = [r for r in found if r.ref != release]
        if on_source and release and release.startswith(source + ":") and not any(r.ref == release for r in found):
            from .discovery import direct

            raw = attempt(source, lambda: direct(album, release, token, ua, itunes,
                                                 preview_language=bool(pinned), storefront=storefront))
            if raw:
                found = [*raw, *found]
        unique: dict[str, Release] = {}
        for r in found:  # the same release twice (same source, same id) is listed once
            if markets.allowed(album.markets, source, r.info.get("store") or r.info.get("country")):
                unique.setdefault(r.ref, r)
        found = list(unique.values())
        codes = markets.order(album.markets, source)
        if codes:
            found.sort(key=lambda r: (r.confidence != "full", markets.rank(codes, r.info.get("store") or r.info.get("country"))))
        releases.extend(found)
        want = next((r for r in found if r.ref == release), None)
        chosen = want or (found[0] if found else None)
        chosen_by_source[source] = chosen
        if found and on_source is not None:
            attempt(source, lambda: on_source(source, found, chosen))

    if "musicbrainz" in sources:
        pick("musicbrainz", attempt("musicbrainz", lambda: _mb_releases(album, query, ua)) or [])
    if "discogs" in sources and token:
        pick("discogs", attempt("discogs", lambda: _discogs_releases(album, query, token, ua)) or [])
    if itunes:
        from . import itunes as store

        known_names = [*album.artist_names(), *extra_artist_names]
        manual = filters(query)
        names = [manual.get("artist", "")] if manual else [query.strip()] if query and query.strip() else known_names
        names = [n for n in names if n]
        failures = []
        found = attempt("itunes", lambda: store.releases(
            album, names, ua, failures=failures, title=manual.get("album", ""), tracks=manual.get("tracks", ""),
        )) or []
        if failures:
            errors.append({"source": "itunes", "error": cs_.provider_error(failures[0])})
        if verify_itunes_tracks:
            def read_tracks(r: Release) -> list[RemoteTrack] | None:
                return attempt("itunes", lambda: store.album_tracks(album, r.id, ua, r.info["store"]))

            store.verify_tracklists(album, found, known_names, read_tracks, release)
        pick("itunes", found)

    checked = has_date(album)
    for r in releases:
        r.date_checked = checked
        r.date_matches = date_matches(album.date, r.date)

    ordered = [r for s in SOURCE_NAMES for r in releases if r.source == s]
    main = next((r for r in ordered if r.ref == release), None) or next(
        (c for s in SOURCE_NAMES if (c := chosen_by_source.get(s)) is not None and c.confidence == "full"), None
    ) or next((c for s in SOURCE_NAMES if (c := chosen_by_source.get(s)) is not None), None)
    if release and main and main.ref != release:
        main = None
    return IdentityResult(main, ordered, chosen_by_source, errors)
