"""Lyrics from LRCLIB (DESIGN 18.1): https://lrclib.net, free, no API key.

Plain ``urllib`` like the notifications. The client is deliberately polite: one request at a time
(the job is sequential), a short timeout, an honest ``User-Agent`` without any personal data and a
small in-process cache so a retry does not ask the service again.
"""

from __future__ import annotations

import json
import re
import threading
import urllib.error
import urllib.request
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlencode

from ..i18n import Msg
from ..settings import LRCLIB_URL
from .http_policy import OPENER

__all__ = ["LRCLIB_URL", "Lyrics", "fetch_lyrics", "plain_from_synced", "clear_cache"]

TIMEOUT = 10.0
DURATION_TOLERANCE = 2.0  # seconds, as LRCLIB itself accepts
CACHE_SIZE = 512

Status = Literal["found", "instrumental", "not_found", "error"]


@dataclass
class Lyrics:
    status: Status
    plain: str = ""
    synced: str = ""
    error: Msg | None = None


_TIMESTAMP = re.compile(r"\[\d{1,3}:\d{2}(?:[.:]\d{1,3})?\]")
_META_LINE = re.compile(r"^\s*\[[A-Za-z#]+:[^\]]*\]\s*$")  # [ar:..] [ti:..] [length:..]


def plain_from_synced(synced: str) -> str:
    """The synced lyrics without the ``[mm:ss.xx]`` stamps (and the ``[ar:]``-style header lines)."""
    lines: list[str] = []
    for line in synced.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if _META_LINE.match(line):
            continue
        lines.append(_TIMESTAMP.sub("", line).strip())
    return "\n".join(lines).strip("\n")


class _NotFound(Exception):
    pass


class _Failure(Exception):
    def __init__(self, msg: Msg) -> None:
        super().__init__(msg.code)
        self.msg = msg


_cache: OrderedDict[tuple[str, str, str, str, int], Lyrics] = OrderedDict()
_cache_lock = threading.Lock()


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _request(base: str, path: str, params: dict[str, Any], version: str) -> Any:
    url = f"{base.rstrip('/')}{path}?{urlencode(params)}"
    req = urllib.request.Request(  # noqa: S310 - http(s) only: the base URL is configuration
        url, headers={"User-Agent": f"FlacFlow/{version}", "Accept": "application/json"}
    )
    try:
        with OPENER.open(req, timeout=TIMEOUT) as resp:  # noqa: S310
            limit = 2 * 1024 * 1024
            body = resp.read(limit + 1)
            if len(body) > limit:
                raise _Failure(Msg("lyrics.bad_response"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise _NotFound from exc
        raise _Failure(Msg("lyrics.http_error", status=exc.code)) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise _Failure(Msg("lyrics.network_error", error=str(reason))) from exc
    try:
        return json.loads(body)
    except ValueError as exc:
        raise _Failure(Msg("lyrics.bad_response")) from exc


def _from_record(rec: Any) -> Lyrics:
    if not isinstance(rec, dict):
        return Lyrics("not_found")
    if rec.get("instrumental"):
        return Lyrics("instrumental")
    plain = str(rec.get("plainLyrics") or "").strip()
    synced = str(rec.get("syncedLyrics") or "").strip()
    if not plain and synced:
        plain = plain_from_synced(synced)
    if not plain and not synced:
        return Lyrics("not_found")
    return Lyrics("found", plain, synced)


def _pick(candidates: Any, album: str, duration: int | None) -> dict[str, Any] | None:
    """The search candidate within ±2 s of the track, the synced ones first, then the same album."""
    if not isinstance(candidates, list):
        return None
    ok = [
        c for c in candidates
        if isinstance(c, dict) and isinstance(c.get("duration"), int | float)
        and _from_record(c).status != "not_found"
        and (duration is None or abs(float(c["duration"]) - duration) <= DURATION_TOLERANCE)
    ]
    if not ok:
        return None
    want = album.casefold()
    ok.sort(key=lambda c: (
        bool(c.get("instrumental")),
        not str(c.get("syncedLyrics") or "").strip(),
        not (want and str(c.get("albumName") or "").casefold() == want),
    ))
    return ok[0]


def fetch_lyrics(
    base_url: str, version: str, artist: str, title: str, album: str, duration: float | None
) -> Lyrics:
    """Ask LRCLIB for one track: the exact ``get`` first, the ``search`` when it answers 404."""
    secs = round(duration) if duration and round(duration) > 0 else None
    key = (artist.casefold(), title.casefold(), album.casefold(), base_url, secs or 0)
    with _cache_lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    if not title.strip() or not artist.strip():
        return Lyrics("not_found")
    try:
        result = _lookup(base_url, version, artist, title, album, secs)
    except _Failure as exc:
        return Lyrics("error", error=exc.msg)  # not cached: a retry asks again
    with _cache_lock:
        _cache[key] = result
        while len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)
    return result


def _lookup(base: str, version: str, artist: str, title: str, album: str, secs: int | None) -> Lyrics:
    if album.strip() and secs is not None:
        try:
            return _from_record(_request(base, "/api/get", {
                "artist_name": artist, "track_name": title, "album_name": album, "duration": secs,
            }, version))
        except _NotFound:
            pass
    try:
        found = _request(base, "/api/search", {"track_name": title, "artist_name": artist}, version)
    except _NotFound:
        return Lyrics("not_found")
    pick = _pick(found, album, secs)
    return _from_record(pick) if pick is not None else Lyrics("not_found")
