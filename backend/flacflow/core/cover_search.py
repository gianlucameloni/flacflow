"""Online cover search through MusicBrainz, Cover Art Archive and optional fanart.tv.

Nothing is automatic and nothing is stored but the picture the user picks. The browser loads the
thumbnails straight from the providers' CDNs; the chosen image is downloaded here, by the server,
only from the hosts each provider is known to serve covers from (SSRF guard, every redirect checked).
"""

from __future__ import annotations

import io
import json
import re
import socket
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from PIL import Image

from ..i18n import LocalizedValueError, Msg
from . import fanart, markets

MUSICBRAINZ_URL = "https://musicbrainz.org/ws/2/release/"
CAA_URL = "https://coverartarchive.org/release/"
CAA_GROUP_URL = "https://coverartarchive.org/release-group/"

TIMEOUT = 10.0
MAX_REDIRECTS = 5
MAX_JSON_BYTES = 2 * 1024 * 1024
MB_MIN_INTERVAL = 1.0  # MusicBrainz: at most one request per second
MAX_RELEASES = 5
MAX_FRONTS_PER_SUBJECT = 3
CAA_CONCURRENCY = 3
PROVIDER_NAMES = {"itunes": "iTunes", "caa": "Cover Art Archive", "fanart": "fanart.tv"}
_PROJECT_URL = "https://github.com/gianlucameloni/flacflow"

# domains (and their subdomains) each provider may serve images from
_HOSTS: dict[str, tuple[str, ...]] = {
    "itunes": ("mzstatic.com",),
    "fanart": ("assets.fanart.tv",),
    "caa": ("coverartarchive.org", "archive.org"),
}


class CoverSearchError(LocalizedValueError):
    """``status`` is the HTTP status the API answers with."""

    def __init__(self, msg: Msg, status: int = 422) -> None:
        super().__init__(msg)
        self.status = status


def user_agent(version: str) -> str:
    return f"FlacFlow/{version} ( {_PROJECT_URL} )"


def host_allowed(provider: str, url: str) -> bool:
    """HTTPS only, no credentials or odd port, host = a provider domain or one of its subdomains."""
    if provider == "fanart":
        return fanart.image_allowed(url)
    suffixes = _HOSTS.get(provider)
    if not suffixes:
        return False
    try:
        parts = urllib.parse.urlsplit(url)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        return False
    if parts.scheme != "https" or parts.username or parts.password or port not in (None, 443):
        return False
    return any(host == s or host.endswith("." + s) for s in suffixes)


# ------------------------------------------------------------------ HTTP layer (monkeypatched by tests)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:  # noqa: ARG002
        return None


def _http_open(url: str, ua: str, limit: int) -> tuple[int, str | None, bytes]:
    """One GET without following redirects: ``(status, Location, body)``; the body is cut at ``limit``+1."""
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "*/*"})  # noqa: S310
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=TIMEOUT) as resp:  # noqa: S310
            return resp.status, None, resp.read(limit + 1)
    except urllib.error.HTTPError as exc:
        if exc.code in (301, 302, 303, 307, 308):
            return exc.code, exc.headers.get("Location"), b""
        raise


def _http_range(url: str, ua: str, limit: int) -> tuple[int, str | None, bytes, int | None]:
    """One ranged GET (first ``limit`` bytes) without following redirects: ``(status, Location, body, total size)``.

    A server that ignores ``Range`` answers 200 with the whole file: at most ``limit`` bytes are read and the rest is dropped.
    """
    req = urllib.request.Request(  # noqa: S310
        url, headers={"User-Agent": ua, "Accept": "*/*", "Range": f"bytes=0-{limit - 1}"}
    )
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=TIMEOUT) as resp:  # noqa: S310
            total: int | None = None
            m = re.match(r"\s*bytes\s+\d+-\d+/(\d+)", resp.headers.get("Content-Range") or "")
            if m:
                total = int(m.group(1))
            elif resp.status == 200 and (cl := resp.headers.get("Content-Length") or "").isdigit():
                total = int(cl)
            return resp.status, None, resp.read(limit), total
    except urllib.error.HTTPError as exc:
        if exc.code in (301, 302, 303, 307, 308):
            return exc.code, exc.headers.get("Location"), b"", None
        raise


def _follow(url: str, allow: Callable[[str], bool] | None, open_: Callable[[str], tuple[Any, ...]]) -> tuple[Any, ...]:
    """Run ``open_`` (``(status, Location, ...)``) with at most ``MAX_REDIRECTS`` redirects; ``allow`` is checked on every hop."""
    for _ in range(MAX_REDIRECTS + 1):
        if allow is not None and not allow(url):
            raise CoverSearchError(Msg("cover_search.host_not_allowed"))
        answer = open_(url)
        status, location = answer[0], answer[1]
        if status in (301, 302, 303, 307, 308):
            if not location:
                raise CoverSearchError(Msg("cover_search.download_failed"), 502)
            url = urllib.parse.urljoin(url, location)
            continue
        return answer
    raise CoverSearchError(Msg("cover_search.too_many_redirects"), 502)


def fetch(
    url: str, ua: str, limit: int, allow: Callable[[str], bool] | None = None
) -> bytes:
    """GET with at most ``MAX_REDIRECTS`` redirects; ``allow`` is checked on the URL and on every hop."""
    body: bytes = _follow(url, allow, lambda u: _http_open(u, ua, limit))[2]
    if len(body) > limit:
        raise CoverSearchError(Msg("cover.too_large"))
    return body


_mb_lock = threading.Lock()
_mb_last = 0.0


def _throttle_musicbrainz() -> None:
    global _mb_last
    with _mb_lock:
        wait = _mb_last + MB_MIN_INTERVAL - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _mb_last = time.monotonic()


def _get_json(url: str, ua: str, allow: Callable[[str], bool]) -> Any:
    return json.loads(fetch(url, ua, MAX_JSON_BYTES, allow))


# ------------------------------------------------------------------ query and candidates


@dataclass
class Query:
    artist: str
    album: str
    text: str | None = None  # free-text override from the UI
    reference: str | None = None

    @property
    def plain(self) -> str:
        return (self.text or f"{self.artist} {self.album}").strip()


@dataclass(frozen=True)
class CoverSubject:
    mbid: str
    scope: str
    title: str
    artist: str
    year: str | None
    tracks: int | None


_MBID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", re.IGNORECASE)


def _mbid(value: Any) -> str | None:
    return value.lower() if isinstance(value, str) and _MBID.fullmatch(value) else None


def _https(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return "https://" + value[len("http://") :] if value.startswith("http://") else value


def _year(value: Any) -> str | None:
    s = str(value or "")[:4]
    return s if s.isdigit() else None


def _artist(record: dict[str, Any]) -> str:
    parts: list[str] = []
    for credit in record.get("artist-credit") or []:
        if isinstance(credit, dict):
            artist = credit.get("artist")
            name = credit.get("name") or (artist.get("name") if isinstance(artist, dict) else None)
            if name:
                parts.append(str(name) + str(credit.get("joinphrase") or ""))
    return "".join(parts)


def _lucene(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def _allow_musicbrainz(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    return parts.scheme == "https" and parts.netloc == "musicbrainz.org"


def _cover_subjects(q: Query, track_count: int, ua: str, codes: list[str] | None = None, *, strict: bool = False) -> tuple[list[CoverSubject], list[CoverSubject]]:
    """One throttled search finds both edition MBIDs and their associated release-group MBIDs."""
    term = q.text or " AND ".join(
        f'{field}:"{_lucene(value)}"' for field, value in (("release", q.album), ("artist", q.artist)) if value
    )
    if codes:
        term = markets.query(term, codes)
    params = urllib.parse.urlencode({"query": term, "fmt": "json", "limit": 25 if codes else MAX_RELEASES})
    _throttle_musicbrainz()
    records = _get_json(MUSICBRAINZ_URL + "?" + params, ua, _allow_musicbrainz)["releases"]
    if not isinstance(records, list):
        raise CoverSearchError(Msg("cover_search.bad_response"))
    matches: dict[str, tuple[CoverSubject, dict[str, Any]]] = {}
    if codes:
        records = [r for r in records if isinstance(r, dict)]
        if strict:
            records = [r for r in records if markets.rank(codes, r.get("country")) < len(codes)]
        records.sort(key=lambda r: (r.get("track-count") != track_count, markets.rank(codes, r.get("country"))))
    for rel in records[:MAX_RELEASES]:
        if not isinstance(rel, dict) or not (mbid := _mbid(rel.get("id"))) or mbid in matches:
            continue
        tracks = rel.get("track-count")
        release = CoverSubject(
            mbid, "release", str(rel.get("title") or ""), _artist(rel), _year(rel.get("date")),
            tracks if isinstance(tracks, int) and tracks > 0 else None,
        )
        matches[mbid] = (release, rel.get("release-group") or {})

    releases = sorted((release for release, _ in matches.values()), key=lambda c: _rank(c, q, track_count))
    if codes and not strict and not any(not any(_rank(r, q, track_count)[:2]) for r in releases):
        return _cover_subjects(q, track_count, ua)
    groups: dict[str, CoverSubject] = {}
    for release in releases:
        group = matches[release.mbid][1]
        if not isinstance(group, dict) or not (mbid := _mbid(group.get("id"))) or mbid in groups:
            continue
        groups[mbid] = CoverSubject(
            mbid, "release-group", str(group.get("title") or release.title), _artist(group) or release.artist,
            _year(group.get("first-release-date")), None,
        )
    return releases, list(groups.values())


def _allow_caa(url: str) -> bool:
    return host_allowed("caa", url)


def _caa_fronts(subject: CoverSubject, ua: str) -> list[tuple[str | None, dict[str, Any]]]:
    base = CAA_URL if subject.scope == "release" else CAA_GROUP_URL
    try:
        art = _get_json(base + subject.mbid, ua, _allow_caa)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return []
        raise
    images = art["images"]
    if not isinstance(images, list):
        raise CoverSearchError(Msg("cover_search.bad_response"))
    out = []
    for image in images:
        if not isinstance(image, dict) or image.get("front") is not True:
            continue
        full = _https(image.get("image"))
        if not _allow_caa(full):
            continue
        thumbs = image.get("thumbnails")
        thumb = full
        if isinstance(thumbs, dict):
            thumb = next(
                (url for key in ("500", "small", "250") if _allow_caa(url := _https(thumbs.get(key)))),
                full,
            )
        raw_id = str(image.get("id"))
        image_id = raw_id if raw_id.isascii() and raw_id.isdecimal() else None
        out.append((image_id, {
            "id": f"caa:{subject.scope}:{subject.mbid}:{image_id or full}",
            "provider": "caa",
            "scope": subject.scope,
            "title": subject.title,
            "artist": subject.artist,
            "year": subject.year,
            "tracks": subject.tracks,
            "thumb_url": thumb,
            "full_url": full,
            "width": None,
            "height": None,
            "exact": False,
        }))
        if len(out) == MAX_FRONTS_PER_SUBJECT:
            break
    return out


def provider_error(exc: BaseException) -> Msg:
    if isinstance(exc, urllib.error.HTTPError):
        return Msg("cover_search.http", code=exc.code)
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return Msg("cover_search.timeout")
    if isinstance(exc, urllib.error.URLError):
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            return Msg("cover_search.timeout")
        return Msg("cover_search.conn_failed", reason=str(exc.reason))
    if isinstance(exc, (ValueError, AttributeError, TypeError, KeyError)):
        return Msg("cover_search.bad_response")
    return Msg("error.exception", type=type(exc).__name__, error=str(exc))


_VARIOUS = {"various artists", "various", "va", "artisti vari", "varios artistas", "divers"}


def _norm(s: str) -> str:
    """NFKC, casefold, punctuation to spaces, a leading "the" dropped."""
    t = re.sub(r"[\W_]+", " ", unicodedata.normalize("NFKC", s).casefold()).strip()
    return t[4:] if t.startswith("the ") else t


def _contains(a: str, b: str) -> bool:
    """Equal, or one contains the other (on whole words); empty never matches."""
    return bool(a and b) and (f" {a} " in f" {b} " or f" {b} " in f" {a} ")


def _related(artist: str, title: str, q: Query) -> bool:
    """The candidate's artist matches the album's (or the typed text); compilations match by title instead."""
    ref_artist = _norm(q.text) if q.text else _norm(q.artist)
    if not ref_artist:
        return True
    artist = _norm(artist)
    if _contains(artist, ref_artist):
        return True
    if artist in _VARIOUS or ref_artist in _VARIOUS:
        return _contains(_norm(title), _norm(q.text) if q.text else _norm(q.album))
    return False


def _tracks_mismatch(tracks: int | None, track_count: int) -> bool:
    return bool(tracks and track_count and tracks != track_count)


def _rank(c: CoverSubject, q: Query, track_count: int) -> tuple[bool, bool, int]:
    same_title = c.title.casefold() == q.album.casefold()
    same_artist = c.artist.casefold() == q.artist.casefold()
    return (
        not _related(c.artist, c.title, q), _tracks_mismatch(c.tracks, track_count),
        0 if same_title and same_artist else 1 if same_title or same_artist else 2,
    )


def _fanart_covers(
    groups: list[CoverSubject], ua: str, key: str
) -> tuple[list[dict[str, Any]], Msg | None]:
    """Reuse the matched groups. Stop on a rejected key or a service error."""
    covers: list[dict[str, Any]] = []
    seen: set[str] = set()
    for group in groups:
        status, urls = fanart.lookup(group.mbid, ua, key)
        if status == "invalid":
            return [], Msg("fanart.invalid")
        if status == "unavailable":
            return covers, Msg("fanart.unavailable")
        for url in urls[:20]:
            if url in seen:
                continue
            seen.add(url)
            covers.append({
                "id": f"fanart:{group.mbid}:{len(covers)}",
                "provider": "fanart", "scope": group.scope, "title": group.title,
                "artist": group.artist, "year": group.year, "tracks": None,
                "thumb_url": url.replace("/fanart/music/", "/preview/music/", 1),
                "full_url": url, "width": None, "height": None, "exact": False,
                "tracks_mismatch": False,
            })
            if len(covers) >= 20:
                return covers, None
    return covers, None


def _itunes_covers(q: Query, track_count: int, ua: str, store: str = "US") -> list[dict[str, Any]]:
    from .online.http import itunes_json

    results = itunes_json(ua, term=q.plain, entity="album", limit=10, country=store.lower())
    covers: list[dict[str, Any]] = []
    seen: set[int] = set()
    for r in results.get("results", [])[:10]:
        if not isinstance(r, dict):
            continue
        cid, art = r.get("collectionId"), _https(r.get("artworkUrl100"))
        if type(cid) is not int or cid <= 0 or cid in seen or not host_allowed("itunes", art):
            continue
        seen.add(cid)
        artist, title = str(r.get("artistName") or ""), str(r.get("collectionName") or "")
        tracks = r.get("trackCount") if type(r.get("trackCount")) is int else None
        covers.append({
            "id": f"itunes:{cid}", "provider": "itunes", "scope": "release", "title": title,
            "artist": artist, "year": _year(r.get("releaseDate")), "tracks": tracks,
            "thumb_url": art, "full_url": art.replace("100x100bb", "3000x3000bb"),
            "width": None, "height": None, "exact": False,
            "tracks_mismatch": _tracks_mismatch(tracks, track_count), "unrelated": not _related(artist, title, q),
            "store_url": f"https://music.apple.com/{store.lower()}/album/{cid}?app=itunes",
        })
    return covers


def search(
    q: Query, track_count: int, version: str, *, fanart_key: str = "", itunes: bool = False,
    preferences: markets.Config | None = None,
) -> dict[str, Any]:
    """Look up editions before groups. Independent archive failures leave the other covers available."""
    ua = user_agent(version)
    errors = []
    try:
        releases, groups = _cover_subjects(q, track_count, ua, markets.order(preferences or {}, "musicbrainz"),
                                           strict=markets.strict(preferences or {}, "musicbrainz"))
    except Exception as exc:  # noqa: BLE001 - return a localized lookup error to the review
        msg = exc.msg if isinstance(exc, CoverSearchError) else provider_error(exc)
        errors.append({"provider": "musicbrainz", "error": msg})
        releases, groups = [], []

    if q.reference and not q.text and q.reference.startswith("musicbrainz:") and (
        mbid := _mbid(q.reference.split(":", 1)[1])
    ):
        if not any(r.mbid == mbid for r in releases):
            releases.insert(0, CoverSubject(mbid, "release", q.album, q.artist, None, None))
        releases.sort(key=lambda r: r.mbid != mbid)
    found: list[dict[str, Any]] = []
    error = None
    seen_urls: set[str] = set()
    seen_images: set[str] = set()
    with ThreadPoolExecutor(max_workers=CAA_CONCURRENCY + bool(fanart_key)) as pool:
        extra = pool.submit(_fanart_covers, groups, ua, fanart_key) if fanart_key and groups else None
        for subjects in (releases, groups):
            requests = [pool.submit(_caa_fronts, subject, ua) for subject in subjects]
            for request in requests:
                try:
                    fronts = request.result()
                except Exception as exc:  # noqa: BLE001 - one archive failure never discards other results
                    if error is None:
                        error = exc.msg if isinstance(exc, CoverSearchError) else provider_error(exc)
                    continue
                for image_id, candidate in fronts:
                    url = candidate["full_url"]
                    duplicate = url in seen_urls or (image_id is not None and image_id in seen_images)
                    seen_urls.add(url)
                    if image_id is not None:
                        seen_images.add(image_id)
                    if duplicate:
                        continue
                    candidate["tracks_mismatch"] = _tracks_mismatch(candidate["tracks"], track_count)
                    candidate["unrelated"] = not _related(candidate["artist"], candidate["title"], q)
                    found.append(candidate)
    if error is not None:
        errors.append({"provider": "caa", "error": error})
    if extra:
        alternatives, issue = extra.result()
        if issue:
            errors.append({"provider": "fanart", "error": issue})
        for candidate in alternatives:
            candidate["unrelated"] = not _related(candidate["artist"], candidate["title"], q)
            found.append(candidate)
    if itunes:
        try:
            seen = set()
            for code in markets.stores(preferences or {}, "US"):
                batch = _itunes_covers(q, track_count, ua, code)
                found.extend(c for c in batch if c["id"] not in seen)
                seen.update(c["id"] for c in batch)
                if any(not c["unrelated"] and not c["tracks_mismatch"] for c in batch):
                    break
        except Exception as exc:  # noqa: BLE001 - unrelated providers remain available
            errors.append({"provider": "itunes", "error": provider_error(exc)})
    if q.reference:
        for c in found:
            c["reference_match"] = c["id"] == q.reference or (
                q.reference.startswith("musicbrainz:") and c["id"].startswith("caa:release:" + q.reference.removeprefix("musicbrainz:") + ":")
            )
    found.sort(key=lambda c: (not c.get("reference_match"), c["unrelated"]))
    return {"candidates": found, "errors": errors}


def download(provider: str, url: str, version: str, limit: int) -> bytes:
    """Fetch the chosen image server-side: allow-listed hosts only, redirects included."""
    if provider not in _HOSTS:
        raise CoverSearchError(Msg("cover_search.unknown_provider"))
    try:
        return fetch(url, user_agent(version), limit, lambda u: host_allowed(provider, u))
    except CoverSearchError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise CoverSearchError(Msg("cover_search.download_failed"), 502) from exc


# ------------------------------------------------------------------ probe: real size of a candidate

PROBE_FIRST = 64 * 1024
PROBE_RETRY = 256 * 1024
PROBE_CACHE_SIZE = 512
PROBE_CONCURRENCY = 3
_probe_cache: OrderedDict[str, dict[str, Any]] = OrderedDict()
_probe_lock = threading.Lock()


def _dimensions(data: bytes) -> tuple[int, int, str]:
    with Image.open(io.BytesIO(data)) as im:  # headers only: works on a truncated file
        w, h = im.size
        return w, h, (im.format or "").lower()


def probe(provider: str, url: str, version: str) -> dict[str, Any]:
    """Real ``{width, height, bytes | None, format}`` of a candidate from the start of the file only.

    Same host allow-list and checked redirects as the apply download. Errors come back as ``{error: Msg}``
    (never cached); results are kept in a small in-process LRU by URL.
    """
    if provider not in _HOSTS:
        return {"error": Msg("cover_search.unknown_provider")}
    if not host_allowed(provider, url):  # before the cache and before any request
        return {"error": Msg("cover_search.host_not_allowed")}
    with _probe_lock:
        hit = _probe_cache.get(url)
        if hit is not None:
            _probe_cache.move_to_end(url)
            return dict(hit)
    ua = user_agent(version)
    allow = lambda u: host_allowed(provider, u)  # noqa: E731
    try:
        result: dict[str, Any] | None = None
        for limit in (PROBE_FIRST, PROBE_RETRY):
            answer = _follow(url, allow, lambda u, lim=limit: _http_range(u, ua, lim))
            body, total = answer[2], answer[3]
            try:
                w, h, fmt = _dimensions(body)
            except Exception:  # noqa: BLE001 - truncated header or not an image
                if len(body) >= limit and limit < PROBE_RETRY:
                    continue  # the header may need more than the first bytes (large EXIF)
                raise
            result = {"width": w, "height": h, "bytes": total, "format": fmt}
            break
        if result is None:  # pragma: no cover - the loop either breaks with a result or raises
            return {"error": Msg("cover_search.probe_failed")}
    except CoverSearchError as exc:
        return {"error": exc.msg}
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, (urllib.error.URLError, TimeoutError, socket.timeout)):
            return {"error": provider_error(exc)}
        return {"error": Msg("cover_search.probe_failed")}
    with _probe_lock:
        _probe_cache[url] = result
        while len(_probe_cache) > PROBE_CACHE_SIZE:
            _probe_cache.popitem(last=False)
    return dict(result)


def probe_many(items: list[tuple[str, str]], version: str) -> list[dict[str, Any]]:
    """Probe ``(provider, url)`` pairs with ``PROBE_CONCURRENCY`` workers (so at most 3 requests per host)."""
    def one(item: tuple[str, str]) -> dict[str, Any]:
        try:
            return probe(item[0], item[1], version)
        except Exception as exc:  # noqa: BLE001
            return {"error": provider_error(exc)}

    with ThreadPoolExecutor(max_workers=PROBE_CONCURRENCY) as pool:
        return list(pool.map(one, items))
