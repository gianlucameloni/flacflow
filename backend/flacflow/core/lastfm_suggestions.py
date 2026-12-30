"""Optional Last.fm results that are merged into the suggestions.

Requests carry the installation's API key and artist names. They are independent of scrobbling and need no
connected account. Last.fm answers these methods only for keys whose owner has Pro.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Literal

from sqlmodel import Session

from ..db.session import begin_write
from . import cover_search, general, http_policy
from .export import profiles as prof
from .lastfm import API_URL, CREDENTIALS, MERGED_SEARCH, SETTING_SUGGESTIONS
from .library_media import musicbrainz_id
from .online import http

PRO_REQUIRED = 33
TIMEOUT = 10.0
MAX_BYTES = 2 * 1024 * 1024
_GATE = http._Window(4, 1.0)
Problem = Literal["pro_required", "suggestion_key", "unavailable", "timeout", "rate_limit", "invalid"]


class LastfmProblem(Exception):
    def __init__(self, problem: Problem) -> None:
        super().__init__(problem)
        self.problem: Problem = problem


def enabled(session: Session) -> bool:
    return prof.get_setting(session, SETTING_SUGGESTIONS) == MERGED_SEARCH


def enable(session: Session, value: bool) -> None:
    begin_write(session)
    prof.store_setting(session, SETTING_SUGGESTIONS, MERGED_SEARCH if value else False)
    session.commit()


def source(session: Session, version: str) -> Source | None:
    """The Last.fm source when someone turned it on and a key is available."""
    (key, _), _ = general.lastfm_credentials(session)
    return Source(key, version) if key and enabled(session) else None


def _get(url: str, headers: dict[str, str]) -> bytes:
    """One GET (tests replace it). An API error arrives as JSON with an HTTP error status."""
    req = urllib.request.Request(url, headers=headers)  # noqa: S310 - constant host
    try:
        with http_policy.OPENER.open(req, timeout=TIMEOUT) as resp:
            return resp.read(MAX_BYTES)
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.read(MAX_BYTES)


def _rows(answer: dict[str, Any], group: str, name: str) -> list[dict[str, Any]]:
    """Last.fm returns a single result as an object instead of a list."""
    found = answer.get(group)
    rows = found.get(name) if isinstance(found, dict) else None
    return [row for row in (rows if isinstance(rows, list) else [rows]) if isinstance(row, dict)]


def _name(row: dict[str, Any]) -> str:
    value = row.get("name")
    name = value.strip()[:500] if isinstance(value, str) else ""
    return "" if name == "(null)" else name


class Source:
    def __init__(self, key: str, version: str) -> None:
        self._key, self._version = key, version

    def _call(self, method: str, **params: str) -> dict[str, Any]:
        query = urllib.parse.urlencode({"method": method, **params, "api_key": self._key, "format": "json"})
        headers = {"User-Agent": cover_search.user_agent(self._version), "Accept": "application/json"}
        _GATE.wait()
        try:
            answer = json.loads(_get(f"{API_URL}?{query}", headers))
        except OSError as exc:
            # The URL holds the key. Keep it out of any traceback.
            reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
            raise LastfmProblem("timeout" if isinstance(reason, TimeoutError) else "unavailable") from None
        except ValueError:
            raise LastfmProblem("invalid") from None
        if not isinstance(answer, dict):
            raise LastfmProblem("invalid")
        code = answer.get("error")
        if code == 6:  # unknown artist
            return {}
        if code == 29:
            raise LastfmProblem("rate_limit")
        if code is not None:
            raise LastfmProblem("pro_required" if code == PRO_REQUIRED else
                                "suggestion_key" if code in CREDENTIALS else "unavailable")
        return answer

    def album_tags(self, artist: str, album: str) -> list[str]:
        rows = _rows(self._call("album.getTopTags", artist=artist, album=album), "toptags", "tag")
        return [name for row in rows if (name := _name(row))]

    def similar_artists(self, artist: str) -> list[tuple[str, str | None]]:
        """Names, most similar first, with the MusicBrainz ID Last.fm has on record. It can belong to a namesake."""
        rows = _rows(self._call("artist.getSimilar", artist=artist, limit="30"), "similarartists", "artist")
        return [(name, musicbrainz_id(str(row.get("mbid") or ""))) for row in rows if (name := _name(row))]

    def top_albums(self, artist: str) -> list[str]:
        rows = _rows(self._call("artist.getTopAlbums", artist=artist, limit="3"), "topalbums", "album")
        return [name for row in rows if (name := _name(row))]
