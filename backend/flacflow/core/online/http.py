"""HTTP layer shared by the online lookups (DESIGN 18.10): one GET function the tests replace (``_open``), a JSON
helper with an in-process cache (errors are never cached) and the politeness limits: MusicBrainz at most one
request per second (the gate lives in ``cover_search`` and is shared with the cover search), Discogs at most 60
per minute."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict, deque
from collections.abc import Callable
from typing import Any

from .. import cover_search as cs_

DISCOGS_URL = "https://api.discogs.com"
MUSICBRAINZ_URL = "https://musicbrainz.org/ws/2"

TIMEOUT = 10.0
MAX_BYTES = 4 * 1024 * 1024
CACHE_SIZE = 512
DISCOGS_PER_MINUTE = 60
MB_RETRIES = 3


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



_itunes_window = _Window(20, 60.0)


def itunes_json(ua: str, *, lookup: bool = False, **params: Any) -> Any:
    """Share the iTunes request budget across artwork and metadata lookups."""
    endpoint = "lookup" if lookup else "search"
    return _json(f"https://itunes.apple.com/{endpoint}?{_q(**params)}", ua, gate=_itunes_window.wait)
