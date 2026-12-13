"""Optional fanart.tv v3.2 album covers. Personal keys stay on the server."""

from __future__ import annotations

import hashlib
import http.client
import json
import re
import time
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

ENV = "FLACFLOW_FANART_API_KEY"
# Public release group used for a connection check (OK Computer).
_CHECK_GROUP = "b1392450-e666-3926-a536-22c65f834433"
_MAX_BYTES = 2 * 1024 * 1024
Status = Literal["absent", "invalid", "configured", "valid", "unavailable"]


# Retain a short-lived proof of a successful lookup for the following size checks
# and download. A changed or removed key cannot use the previous result.
_verified: tuple[bytes, float] | None = None


def authorized(key: str, ua: str) -> bool:
    hit = _verified
    if hit and hit[0] == hashlib.sha256(key.encode()).digest() and time.monotonic() < hit[1]:
        return True
    return check(ua, key) == "valid"


def configuration(key: str) -> Status:
    if not key:
        return "absent"
    return "configured" if re.fullmatch(r"[a-zA-Z0-9]{32}", key) else "invalid"


def _request(group: str, ua: str, key: str) -> tuple[int, bytes]:
    # One fixed HTTPS origin. Do not follow redirects with the credential.
    conn = http.client.HTTPSConnection("webservice.fanart.tv", timeout=6)
    try:
        conn.request(
            "GET",
            f"/v3.2/music/albums/{UUID(group)}",
            headers={
                "client-key": key,
                "User-Agent": ua,
            },
        )
        response = conn.getresponse()
        return response.status, response.read(_MAX_BYTES + 1)
    finally:
        conn.close()


def image_allowed(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return (
            parts.scheme == "https"
            and parts.netloc.lower() == "assets.fanart.tv"
            and not parts.query
            and not parts.fragment
            and parts.path.startswith(("/fanart/music/", "/preview/music/", "/bigpreview/music/"))
        )
    except ValueError:
        return False


def lookup(group: str, ua: str, key: str) -> tuple[Status, list[str]]:
    """A missing album says nothing about credentials. Never forward a provider error body."""
    global _verified
    status = configuration(key)
    if status != "configured":
        return status, []
    try:
        code, raw = _request(group, ua, key)
        if code in (401, 403):
            _verified = None
            return "invalid", []
        if code == 404:
            return "configured", []
        if code != 200 or len(raw) > _MAX_BYTES:
            return "unavailable", []
        data = json.loads(raw)
        albums = data.get("albums") if isinstance(data, dict) else None
        if not isinstance(albums, list):
            return "unavailable", []
        for album in albums:
            if not isinstance(album, dict) or album.get("release_group_id") != group:
                continue
            urls: list[str] = []
            for item in album.get("albumcover") or []:
                url = item.get("url") if isinstance(item, dict) else None
                if isinstance(url, str) and image_allowed(url) and url not in urls:
                    urls.append(url)
            _verified = (hashlib.sha256(key.encode()).digest(), time.monotonic() + 300)
            return "valid", urls
    except (OSError, http.client.HTTPException, ValueError, TypeError, RecursionError):
        pass
    return "unavailable", []


def check(ua: str, key: str) -> Status:
    status, _ = lookup(_CHECK_GROUP, ua, key)
    return "unavailable" if status == "configured" else status
