"""HTTP layer shared by the online lookups (DESIGN 18.10): one GET function the tests replace (``_open``), a JSON
helper with an in-process cache (errors are never cached) and the politeness limits: MusicBrainz at most one
request per second (the gate lives in ``cover_search`` and is shared with the cover search), Discogs at most 60
per minute."""

from __future__ import annotations

import hashlib
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict, deque
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from .. import cover_search as cs_
from .. import http_policy

DISCOGS_URL = "https://api.discogs.com"
MUSICBRAINZ_URL = "https://musicbrainz.org/ws/2"

TIMEOUT = 10.0
MAX_BYTES = 4 * 1024 * 1024
CACHE_SIZE = 512
DISCOGS_PER_MINUTE = 60
MB_RETRIES = 3


class ResponseTooLarge(ValueError):
    """Truncating a large JSON response could turn it into a different valid document."""


def _open(url: str, headers: dict[str, str], data: bytes | None = None) -> bytes:
    """One GET, or a POST with ``data``; raises ``urllib.error.HTTPError`` / ``URLError`` / ``TimeoutError`` on failure."""
    req = urllib.request.Request(url, data=data, headers=headers)  # noqa: S310 - https URLs built from constants
    opener = http_policy.OPENER.open if req.has_header("Authorization") else urllib.request.urlopen
    with opener(req, timeout=TIMEOUT) as resp:
        data = resp.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ResponseTooLarge("Online metadata exceeds size limit")
        return data


_sleep: Callable[[float], None] = time.sleep
_monotonic: Callable[[], float] = time.monotonic

_Key = tuple[str, bytes]
_cache: OrderedDict[_Key, tuple[float, Any]] = OrderedDict()
_pending: dict[_Key, Future[Any]] = {}
POSITIVE_TTL = 3600
NEGATIVE_TTL = 90
_cache_lock = threading.Lock()


# An explicit refresh rereads each resource once. Other reviews and background
# jobs can still use their cached responses while the lookup is in progress.
_refreshed: ContextVar[dict[_Key, Any] | None] = ContextVar("refreshed", default=None)


@contextmanager
def refresh_catalogs() -> Iterator[None]:
    token = _refreshed.set({})
    try:
        yield
    finally:
        _refreshed.reset(token)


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


def _json(url: str, ua: str, headers: dict[str, str] | None = None, gate: Callable[[], None] | None = None,
          body: Any = None) -> Any:
    """GET + JSON with the per-query cache. ``body`` turns it into a POST for read-only batch queries. ``gate`` is the politeness limiter, called only for a real request."""
    # URL already includes the endpoint, market and language. Never retain credentials.
    key = (url, hashlib.sha256(json.dumps([headers or {}, body], sort_keys=True).encode()).digest())
    sent = {"User-Agent": ua, "Accept": "application/json", **(headers or {})}
    payload = () if body is None else (json.dumps(body).encode(),)
    if payload:
        sent["Content-Type"] = "application/json"
    fresh = _refreshed.get()
    if fresh is not None and key in fresh:
        return fresh[key]
    with _cache_lock:
        if fresh is None and key in _cache:
            expires, cached = _cache[key]
            if expires > _monotonic():
                _cache.move_to_end(key)
                return cached
            del _cache[key]
        leader = key not in _pending
        future = _pending.setdefault(key, Future())
    if not leader:
        data = future.result()
        if fresh is not None:
            fresh[key] = data
        return data
    try:
        for attempt in range(MB_RETRIES):
            if gate is not None:
                gate()
            try:
                data = json.loads(_open(url, sent, *payload))
                break
            except urllib.error.HTTPError as exc:
                if exc.code not in (429, 503) or attempt == MB_RETRIES - 1:
                    raise
                delay = (exc.headers or {}).get("Retry-After")
                if delay and (not delay.isdecimal() or int(delay) > 10):
                    raise  # do not retry before the server allows it, or block the worker indefinitely
                _sleep(float(delay) if delay else 1.0 + attempt)
        empty = not data or (isinstance(data, dict) and any(
            data.get(k) == [] for k in ("results", "releases", "artists", "recordings", "versions")
        ))
        with _cache_lock:
            _cache[key] = (_monotonic() + (NEGATIVE_TTL if empty else POSITIVE_TTL), data)
            while len(_cache) > CACHE_SIZE:
                _cache.popitem(last=False)
        if fresh is not None:
            fresh[key] = data
        future.set_result(data)
        return data
    except BaseException as exc:
        future.set_exception(exc)
        raise
    finally:
        with _cache_lock:
            _pending.pop(key, None)


def _mb_json(url: str, ua: str) -> Any:
    return _json(url, ua, gate=cs_._throttle_musicbrainz)


def _q(**params: Any) -> str:
    return urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})



_itunes_window = _Window(20, 60.0)


def itunes_json(ua: str, *, lookup: bool = False, **params: Any) -> Any:
    """Share the iTunes request budget across artwork and metadata lookups."""
    endpoint = "lookup" if lookup else "search"
    return _json(f"https://itunes.apple.com/{endpoint}?{_q(**params)}", ua, gate=_itunes_window.wait)
