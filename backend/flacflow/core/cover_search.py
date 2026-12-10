"""Online cover search (DESIGN 18.2): iTunes, Deezer and the Cover Art Archive, no API keys.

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
from dataclasses import dataclass
from typing import Any

from PIL import Image

from ..i18n import LocalizedValueError, Msg

ITUNES_URL = "https://itunes.apple.com/search"
DEEZER_URL = "https://api.deezer.com/search/album"
MUSICBRAINZ_URL = "https://musicbrainz.org/ws/2/release/"
CAA_URL = "https://coverartarchive.org/release/"

TIMEOUT = 10.0
MAX_REDIRECTS = 5
MAX_JSON_BYTES = 2 * 1024 * 1024
MB_MIN_INTERVAL = 1.0  # MusicBrainz: at most one request per second
PROVIDERS = ("itunes", "deezer", "caa")
PROVIDER_NAMES = {"itunes": "iTunes", "deezer": "Deezer", "caa": "Cover Art Archive"}
_PROJECT_URL = "https://github.com/gianlucameloni/flacflow"

# domains (and their subdomains) each provider may serve images from
_HOSTS: dict[str, tuple[str, ...]] = {
    "itunes": ("mzstatic.com",),
    "deezer": ("dzcdn.net",),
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


def _get_json(url: str, ua: str) -> Any:
    return json.loads(fetch(url, ua, MAX_JSON_BYTES))


# ------------------------------------------------------------------ query and candidates


@dataclass
class Query:
    artist: str
    album: str
    text: str | None = None  # free-text override from the UI

    @property
    def plain(self) -> str:
        return (self.text or f"{self.artist} {self.album}").strip()


def _https(url: str | None) -> str | None:
    if url and url.startswith("http://"):
        return "https://" + url[len("http://") :]
    return url


def _year(value: Any) -> str | None:
    s = str(value or "")[:4]
    return s if s.isdigit() else None


def _cand(provider: str, key: Any, title: Any, artist: Any, year: Any, tracks: Any, thumb: str | None,
          full: str | None, width: int | None, exact: bool) -> dict[str, Any] | None:
    thumb, full = _https(thumb), _https(full)
    if not thumb or not full or not host_allowed(provider, thumb) or not host_allowed(provider, full):
        return None
    return {
        "id": f"{provider}:{key}",
        "provider": provider,
        "title": str(title or ""),
        "artist": str(artist or ""),
        "year": _year(year),
        "tracks": tracks if isinstance(tracks, int) and tracks > 0 else None,
        "thumb_url": thumb,
        "full_url": full,
        "width": width,
        "height": width,
        "exact": exact,
    }


def search_itunes(q: Query, ua: str) -> list[dict[str, Any]]:
    url = ITUNES_URL + "?" + urllib.parse.urlencode({"term": q.plain, "entity": "album", "limit": 10})
    out = []
    for r in _get_json(url, ua).get("results", []):
        art = r.get("artworkUrl100") or ""
        if "100x100bb" not in art:
            continue
        c = _cand(
            "itunes", r.get("collectionId"), r.get("collectionName"), r.get("artistName"),
            r.get("releaseDate"), r.get("trackCount"), art.replace("100x100bb", "300x300bb"),
            art.replace("100x100bb", "3000x3000bb"), 3000, False,
        )
        if c:
            out.append(c)
    return out


def search_deezer(q: Query, ua: str) -> list[dict[str, Any]]:
    term = q.text or f'artist:"{q.artist}" album:"{q.album}"'
    url = DEEZER_URL + "?" + urllib.parse.urlencode({"q": term, "limit": 10})
    out = []
    for r in _get_json(url, ua).get("data", []):
        c = _cand(
            "deezer", r.get("id"), r.get("title"), (r.get("artist") or {}).get("name"), None,
            r.get("nb_tracks"), r.get("cover_medium") or r.get("cover_big") or r.get("cover_xl"),
            r.get("cover_xl"), 1000, True,
        )
        if c:
            out.append(c)
    return out


def _lucene(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def search_caa(q: Query, ua: str) -> list[dict[str, Any]]:
    term = q.text or f'release:"{_lucene(q.album)}" AND artist:"{_lucene(q.artist)}"'
    _throttle_musicbrainz()
    url = MUSICBRAINZ_URL + "?" + urllib.parse.urlencode({"query": term, "fmt": "json", "limit": 5})
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for rel in _get_json(url, ua).get("releases", [])[:5]:
        mbid = rel.get("id")
        if not mbid:
            continue
        try:
            art = _get_json(CAA_URL + urllib.parse.quote(str(mbid)), ua)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:  # a release without cover art
                continue
            raise
        front = next((i for i in art.get("images", []) if i.get("front")), None)
        if not front or front.get("image") in seen:
            continue
        thumbs = front.get("thumbnails") or {}
        credit = (rel.get("artist-credit") or [{}])[0]
        c = _cand(
            "caa", mbid, rel.get("title"), credit.get("name") or (credit.get("artist") or {}).get("name"),
            rel.get("date"), rel.get("track-count"),
            thumbs.get("500") or thumbs.get("small") or front.get("image"), front.get("image"), None, False,
        )
        if c:
            seen.add(front["image"])
            out.append(c)
    return out


_SEARCHERS: dict[str, Callable[[Query, str], list[dict[str, Any]]]] = {
    "itunes": search_itunes,
    "deezer": search_deezer,
    "caa": search_caa,
}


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


def _related(c: dict[str, Any], q: Query) -> bool:
    """The candidate's artist matches the album's (or the typed text); compilations match by title instead."""
    ref_artist = _norm(q.text) if q.text else _norm(q.artist)
    if not ref_artist:
        return True
    artist = _norm(c["artist"])
    if _contains(artist, ref_artist):
        return True
    if artist in _VARIOUS or ref_artist in _VARIOUS:
        return _contains(_norm(c["title"]), _norm(q.text) if q.text else _norm(q.album))
    return False


def _rank(c: dict[str, Any], q: Query) -> int:
    same_title = c["title"].casefold() == q.album.casefold()
    same_artist = c["artist"].casefold() == q.artist.casefold()
    return 0 if same_title and same_artist else 1 if same_title or same_artist else 2


def search(q: Query, track_count: int, version: str) -> dict[str, Any]:
    """Query the providers one after the other; a failing provider only adds an entry to ``errors``."""
    ua = user_agent(version)
    found: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for provider in PROVIDERS:
        try:
            found.extend(_SEARCHERS[provider](q, ua))
        except Exception as exc:  # noqa: BLE001 - one provider never fails the whole search
            errors.append({"provider": provider, "error": provider_error(exc)})
    for c in found:
        c["tracks_mismatch"] = bool(c["tracks"] and track_count and c["tracks"] != track_count)
        c["unrelated"] = not _related(c, q)
    order = {p: i for i, p in enumerate(PROVIDERS)}
    found.sort(
        key=lambda c: (c["unrelated"], c["tracks_mismatch"], _rank(c, q), -(c["width"] or 0), order[c["provider"]])
    )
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
    from concurrent.futures import ThreadPoolExecutor

    def one(item: tuple[str, str]) -> dict[str, Any]:
        try:
            return probe(item[0], item[1], version)
        except Exception as exc:  # noqa: BLE001
            return {"error": provider_error(exc)}

    with ThreadPoolExecutor(max_workers=PROBE_CONCURRENCY) as pool:
        return list(pool.map(one, items))
