"""On-demand listening-session recommendations. Only MusicBrainz IDs or explicit tag values leave the server."""

from __future__ import annotations

from typing import Any, Literal

from .. import tags as T
from ..library_media import musicbrainz_id
from ..versions import normalized
from . import http

Kind = Literal["artist", "recording"]
_GATE = http._Window(1, 1.0)
_ALGORITHMS = {
    "artist": "session_based_days_7500_session_300_contribution_5_threshold_10_limit_100_filter_True_skip_30",
    "recording": "session_based_days_7500_session_300_contribution_5_threshold_15_limit_50_skip_30",
}


def _rows(endpoint: str, ua: str, **params: str) -> list[dict[str, Any]]:
    url = f"https://labs.api.listenbrainz.org/{endpoint}/json?{http._q(**params)}"
    response = http._json(url, ua, gate=_GATE.wait)
    if not isinstance(response, list):
        raise ValueError("ListenBrainz response")
    return [row for row in response if isinstance(row, dict)]


def _text(value: object) -> str:
    return value.strip()[:500] if isinstance(value, str) else ""


def _seed(tags: T.Tags, kind: Kind, ua: str) -> str | None:
    key = "MUSICBRAINZ_ARTISTID" if kind == "artist" else "MUSICBRAINZ_TRACKID"
    ids = T.get_values(tags, key)
    if len(ids) == 1 and (mbid := musicbrainz_id(ids[0])):
        return mbid
    artists, titles = T.get_values(tags, "ARTIST"), T.get_values(tags, "TITLE")
    if len(artists) != 1 or len(titles) != 1 or not artists[0].strip() or not titles[0].strip():
        return None
    artist, title = artists[0][:500], titles[0][:500]
    matches = set()
    for row in _rows("acr-lookup", ua, artist_credit_name=artist, recording_name=title):
        if (normalized(_text(row.get("artist_credit_name"))) != normalized(artist)
                or normalized(_text(row.get("recording_name"))) != normalized(title)):
            continue
        if kind == "artist":
            names = row.get("artist_mbids")
            if not isinstance(names, list) or len(names) != 1:
                return None
            value = names[0]
        else:
            value = row.get("recording_mbid")
        if mbid := musicbrainz_id(_text(value)):
            matches.add(mbid)
    return next(iter(matches)) if len(matches) == 1 else None


def suggest(tags: T.Tags, kind: Kind, ua: str) -> dict[str, Any]:
    seed = _seed(tags, kind, ua)
    if not seed:
        return {"matched": False, "items": []}
    params = {f"{kind}_mbids": seed, "algorithm": _ALGORITHMS[kind]}
    seen = {seed}
    items = []
    for row in _rows(f"similar-{kind}s", ua, **params):
        mbid = musicbrainz_id(_text(row.get(f"{kind}_mbid")))
        name = _text(row.get("name" if kind == "artist" else "recording_name"))
        if not mbid or not name or mbid in seen or row.get("reference_mbid") != seed:
            continue
        seen.add(mbid)
        detail = _text(row.get("comment" if kind == "artist" else "artist_credit_name"))
        items.append({"id": mbid, "name": name, "detail": detail})
        if len(items) == 12:
            break
    return {"matched": True, "items": items}
