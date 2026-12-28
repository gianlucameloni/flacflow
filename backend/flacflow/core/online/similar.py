"""On-demand album and artist suggestions. Only MusicBrainz IDs or album and artist names leave the server.

ListenBrainz ranks similar artists directly. It has no similar albums, so those come from the tracks people play
in the same sessions as the tracks of the album, added up per release group. Last.fm can be merged in. Its scores mean something else, so the two
lists are combined by position.
"""

from __future__ import annotations

import json
import re
import urllib.error
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Literal
from urllib.parse import urlsplit

from ..lastfm_suggestions import LastfmProblem, Source
from ..library_media import musicbrainz_id
from ..versions import normalized
from . import http
from . import identity as ident

Kind = Literal["artist", "album"]
LIMIT = 10
MAX_SEEDS = 40
MAX_RECORDINGS = 200
METADATA_BATCH = 50
RELEASE_PAGE = 100
MAX_RELEASES = 300
CHECK_PAUSE = 5.0
_QOBUZ_ID = {"artist": re.compile(r"[0-9]+"), "album": re.compile(r"[A-Za-z0-9]+")}
MAX_LASTFM_ARTISTS = 15
POOL = 30  # results of each service considered for a merged list
RANK_OFFSET = 10  # reciprocal rank fusion: a small value favors the first places of either list
HALF = 0.5  # weight of a similar artist as evidence for an album
VARIOUS = "89ad4ac3-39f7-470e-963a-56509c546377"
LABS = "https://labs.api.listenbrainz.org"
API = "https://api.listenbrainz.org/1"
_GATE = http._Window(1, 1.0)
_ARTISTS = "session_based_days_7500_session_300_contribution_5_threshold_10_limit_100_filter_True_skip_30"
_RECORDINGS = "session_based_days_7500_session_300_contribution_5_threshold_15_limit_50_skip_30"
_PATHS = {
    "qobuz": ("qobuz.com", {"artist": ("/interpreter/", "/artist/"), "album": ("/album/",)}),
    "itunes": ("apple.com", {"artist": ("/artist/",), "album": ("/album/",)}),
    "spotify": ("open.spotify.com", {"artist": ("/artist/",), "album": ("/album/",)}),
    "tidal": ("tidal.com", {"artist": ("/artist/",), "album": ("/album/",)}),
}


_check: ContextVar[Callable[[], None]] = ContextVar("check_search", default=lambda: None)


@contextmanager
def while_connected(check: Callable[[], None]) -> Iterator[None]:
    """Stop between provider calls when the browser cancels this search."""
    token = _check.set(check)
    try:
        yield
    finally:
        _check.reset(token)


def _text(value: object) -> str:
    return value.strip()[:500] if isinstance(value, str) else ""


def _dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _dicts(value: object) -> list[dict[str, Any]]:
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _id(value: object) -> str | None:
    return musicbrainz_id(_text(value))


def _list(response: object) -> list[dict[str, Any]]:
    if not isinstance(response, list):
        raise ValueError("ListenBrainz response")
    return _dicts(response)


def _lb(url: str, ua: str, body: Any = None) -> Any:
    """ListenBrainz sometimes answers with a browser check instead of JSON. Wait and ask once more, then give up."""
    _check.get()()
    try:
        return http._json(url, ua, gate=_GATE.wait, body=body)
    except json.JSONDecodeError:
        http._sleep(CHECK_PAUSE)
        _check.get()()
        return http._json(url, ua, gate=_GATE.wait, body=body)


def _mb(path: str, ua: str, **params: Any) -> dict[str, Any]:
    _check.get()()
    return _dict(http._mb_json(f"{http.MUSICBRAINZ_URL}/{path}?{http._q(**params, fmt='json')}", ua))


def _credits(group: dict[str, Any]) -> list[tuple[str, set[str]]]:
    """Each credited artist ID with the names it can match."""
    found = []
    for credit in _dicts(group.get("artist-credit")):
        artist = _dict(credit.get("artist"))
        if mbid := _id(artist.get("id")):
            found.append((mbid, {normalized(_text(credit.get("name"))), normalized(_text(artist.get("name")))}))
    return found


def _match(title: str, artist: str, group: str | None, ua: str) -> tuple[str | None, str | None]:
    """The release group and the ID of ``artist`` on it. Homonyms are told apart by the album they made."""
    name = normalized(artist)
    if group:
        rows = [_mb(f"release-group/{group}", ua, inc="artist-credits")]
    elif name and normalized(title):
        query = f'releasegroup:"{ident._lucene(title)}" AND artist:"{ident._lucene(artist)}"'
        rows = [row for row in _dicts(_mb("release-group", ua, query=query, limit=10).get("release-groups"))
                if normalized(_text(row.get("title"))) == normalized(title)
                and any(name in names for _, names in _credits(row))]
        rows.sort(key=lambda row: row.get("primary-type") != "Album")
    else:
        return None, None
    ids = {mbid for row in rows for mbid, names in _credits(row) if name in names}
    if not group and len(ids) != 1:
        return None, None
    return group or _id(rows[0].get("id")), next(iter(ids)) if len(ids) == 1 else None


def _similar_artists(seed: str, ua: str, limit: int = LIMIT) -> list[dict[str, Any]]:
    url = f"{LABS}/similar-artists/json?{http._q(artist_mbids=seed, algorithm=_ARTISTS)}"
    items = []
    seen = {seed, VARIOUS}
    for row in _list(_lb(url, ua)):
        mbid, name = _id(row.get("artist_mbid")), _text(row.get("name"))
        if not mbid or not name or mbid in seen or row.get("reference_mbid") != seed:
            continue
        seen.add(mbid)
        items.append({"id": mbid, "artist": name, "album": "", "detail": _text(row.get("comment")), "basis": "artist",
                      "sources": ["listenbrainz"]})
        if len(items) == limit:
            break
    return items


def _score(position: int, weight: float = 1.0) -> float:
    return weight / (RANK_OFFSET + position)


def _merge_artists(items: list[dict[str, Any]], others: list[tuple[str, str | None]], name: str) -> list[dict[str, Any]]:
    """Keep distinct identities, even when Last.fm returns an empty list."""
    by_name: dict[str, list[int]] = {}
    scores = [_score(i) for i in range(1, len(items) + 1)]
    for index, item in enumerate(items):
        by_name.setdefault(normalized(item["artist"]), []).append(index)
    seen = {normalized(name)}
    known = {item["id"] for item in items}
    for i, (other, mbid) in enumerate(others, 1):
        key = normalized(other)
        if key in seen:
            continue
        seen.add(key)
        candidates = by_name.get(key, [])
        if candidates:
            # Last.fm IDs can point to namesakes. Never transfer their vote on a conflict.
            matches = [j for j in candidates if not mbid or items[j]["id"] == mbid]
            if len(matches) == 1:
                j = matches[0]
                scores[j] += _score(i)
                items[j]["sources"].append("lastfm")
        elif not mbid or mbid not in known:
            items.append({"id": mbid, "artist": other, "album": "", "detail": "", "basis": "artist", "sources": ["lastfm"]})
            scores.append(_score(i))
            known.add(mbid)
    return [items[j] for j in sorted(range(len(items)), key=lambda j: -scores[j])]


def _problem(exc: Exception) -> str:
    """Only return public failure categories. URLs can contain search terms."""
    if isinstance(exc, urllib.error.HTTPError):
        return "rate_limit" if exc.code == 429 else "unavailable"
    if isinstance(exc, urllib.error.URLError):
        exc = exc.reason
    if isinstance(exc, TimeoutError):
        return "timeout"
    return "invalid" if isinstance(exc, ValueError) else "unavailable"


def _result(items: list[dict[str, Any]], failures: list[Exception], musicbrainz: str | None) -> dict[str, Any]:
    lastfm = next((exc.problem for exc in failures if isinstance(exc, LastfmProblem)), None)
    listenbrainz = next((_problem(exc) for exc in failures if not isinstance(exc, LastfmProblem)), None)
    return {"matched": True, "items": items, "partial": bool(musicbrainz or listenbrainz),
            "musicbrainz": musicbrainz, "listenbrainz": listenbrainz, "lastfm": lastfm}


def _unmatched() -> dict[str, Any]:
    return {"matched": False, "items": [], "partial": False, "lastfm": None}


def artists(
    name: str, artist_id: str | None, albums: Iterable[tuple[str, str | None]], ua: str, lastfm: Source | None = None,
) -> dict[str, Any]:
    musicbrainz = None
    if not artist_id:
        for title, group in albums:
            try:
                _, artist_id = _match(title, name, group, ua)
            except (OSError, ValueError) as exc:
                musicbrainz = _problem(exc)
                break
            if artist_id:
                break
    if (not artist_id and not musicbrainz) or artist_id == VARIOUS or normalized(name) in ("", "various artists"):
        return _unmatched()
    failures: list[Exception] = []
    items: list[dict[str, Any]] = []
    if artist_id:
        try:
            items = _similar_artists(artist_id, ua, POOL if lastfm else LIMIT)
        except (OSError, ValueError) as exc:
            failures.append(exc)
    if lastfm:
        try:
            _check.get()()
            items = _merge_artists(items, lastfm.similar_artists(name), name)
        except LastfmProblem as exc:
            failures.append(exc)
    return _result(items[:LIMIT], failures, musicbrainz)


def _recordings(group: str, ua: str) -> list[str]:
    releases = _dicts(_mb("release", ua, **{"release-group": group, "inc": "recordings", "limit": 5}).get("releases"))
    return [mbid for release in releases for medium in _dicts(release.get("media"))
            for track in _dicts(medium.get("tracks")) if (mbid := _id(_dict(track.get("recording")).get("id")))]


def _from_tracks(
    seeds: list[str], group: str | None, artist: str, artist_id: str | None, ua: str, failures: list[Exception],
    limit: int = LIMIT,
) -> list[dict[str, Any]]:
    scores: Counter[str] = Counter()
    for row in _list(_lb(f"{LABS}/similar-recordings/json", ua, [{"recording_mbids": seeds, "algorithm": _RECORDINGS}])):
        mbid, score = _id(row.get("recording_mbid")), row.get("score")
        if mbid and mbid not in seeds and type(score) in (int, float) and row.get("reference_mbid") in seeds:
            scores[mbid] += score
    ranked = [mbid for mbid, _ in scores.most_common(MAX_RECORDINGS)]
    totals: Counter[str] = Counter()
    found: dict[str, dict[str, Any]] = {}
    for start in range(0, len(ranked), METADATA_BATCH):
        batch = ranked[start:start + METADATA_BATCH]
        url = f"{API}/metadata/recording/?{http._q(inc='artist release', recording_mbids=','.join(batch))}"
        try:
            data = _dict(_lb(url, ua))
        except (OSError, ValueError) as exc:
            failures.append(exc)
            break
        for mbid in batch:
            entry = _dict(data.get(mbid))
            release = _dict(entry.get("release"))
            other, title = _id(release.get("release_group_mbid")), _text(release.get("name"))
            name = _text(release.get("album_artist_name"))
            played_by = {_id(a.get("artist_mbid")) for a in _dicts(_dict(entry.get("artist")).get("artists"))}
            if (not other or not title or not name or other == group or normalized(name) in (artist, "various artists")
                    or (artist_id and artist_id in played_by)):
                continue
            totals[other] += scores[mbid]
            found.setdefault(other, {"id": other, "artist": name, "album": title, "detail": "", "basis": "tracks",
                                     "sources": ["listenbrainz"]})
    return [found[mbid] for mbid, _ in totals.most_common(limit)]


def _top_album(artist: dict[str, Any], ua: str) -> dict[str, Any] | None:
    url = f"{API}/popularity/top-release-groups-for-artist/{artist['id']}"
    for row in _list(_lb(url, ua)):
        group = _dict(row.get("release_group"))
        mbid, title = _id(row.get("release_group_mbid")), _text(group.get("name"))
        if mbid and title and group.get("type") == "Album":
            return {"id": mbid, "artist": artist["artist"], "album": title, "detail": "", "basis": "popular",
                    "sources": ["listenbrainz"]}
    return None


def albums(title: str, artist: str, group: str | None, recordings: list[str], artist_id: str | None, ua: str,
           lastfm: Source | None = None) -> dict[str, Any]:
    """Albums played with this one, then the best known albums of similar artists if there are fewer than ten."""
    # Keep any IDs already on the files. Last.fm only needs the artist name.
    musicbrainz = None
    try:
        if not (group and artist_id):
            group, found = _match(title, artist, group, ua)
            artist_id = artist_id or found
        if not recordings and group:
            recordings = _recordings(group, ua)
    except (OSError, ValueError) as exc:
        musicbrainz = _problem(exc)
    seeds = list(dict.fromkeys(recordings))[:MAX_SEEDS]
    if not seeds and not artist_id and not musicbrainz:
        return _unmatched()
    failures: list[Exception] = []
    limit = POOL if lastfm else LIMIT
    items: list[dict[str, Any]] = []
    if seeds:
        try:
            items = _from_tracks(seeds, group, normalized(artist), artist_id, ua, failures, limit)
        except (OSError, ValueError) as exc:
            failures.append(exc)
    if len(items) < LIMIT and artist_id and artist_id != VARIOUS:
        _add_popular(items, artist_id, ua, failures)
    if lastfm and artist_id != VARIOUS and normalized(artist) not in ("", "various artists"):
        try:
            _check.get()()
            others = lastfm.similar_artists(artist)
        except LastfmProblem as exc:
            failures.append(exc)
        else:
            items = _merge_albums(items, title, artist, others, lastfm, failures)
    return _result(items[:LIMIT], failures, musicbrainz)


def _merge_albums(
    items: list[dict[str, Any]], title: str, artist: str, others: list[tuple[str, str | None]], lastfm: Source,
    failures: list[Exception],
) -> list[dict[str, Any]]:
    """Last.fm only knows similar artists. An album rises when its artist is one of them. If ListenBrainz found
    fewer than ten albums from the tracks, popular albums of those artists join with half the weight."""
    ranks: dict[str, int] = {}
    for i, (other, _) in enumerate(others, 1):
        if normalized(other) != normalized(artist):
            ranks.setdefault(normalized(other), i)
    scored: list[tuple[float, dict[str, Any]]] = []
    positions: Counter[str] = Counter()
    for item in items:
        positions[item["basis"]] += 1
        score = _score(positions[item["basis"]], HALF if item["basis"] == "popular" else 1.0)
        if rank := ranks.get(normalized(item["artist"])):
            score += _score(rank, HALF)
            item["sources"].append("lastfm")
        scored.append((score, item))
    # Last.fm has no release group IDs, so names tell the albums apart.
    seen = {(normalized(item["artist"]), normalized(item["album"])) for item in items} | {(normalized(artist), normalized(title))}
    missing = LIMIT - positions["tracks"]
    try:
        for other, _ in others[:MAX_LASTFM_ARTISTS]:
            if missing <= 0:
                break
            key = normalized(other)
            if key not in ranks:
                continue
            _check.get()()
            album = next((name for name in lastfm.top_albums(other) if (key, normalized(name)) not in seen), None)
            if album:
                missing -= 1
                seen.add((key, normalized(album)))
                scored.append((_score(ranks[key], HALF), {
                    "id": None, "artist": other, "album": album, "detail": "", "basis": "popular", "sources": ["lastfm"]}))
    except LastfmProblem as exc:
        failures.append(exc)
    return [item for _, item in sorted(scored, key=lambda entry: -entry[0])]


def _add_popular(items: list[dict[str, Any]], artist_id: str, ua: str, failures: list[Exception]) -> None:
    seen = {item["id"] for item in items}
    missed = 0
    try:
        others = _similar_artists(artist_id, ua)
    except (OSError, ValueError) as exc:
        failures.append(exc)
        return
    for other in others:
        if len(items) == LIMIT or missed == 2:
            return
        try:
            extra = _top_album(other, ua)
        except (OSError, ValueError) as exc:
            failures.append(exc)
            missed += 1
            continue
        missed = 0
        if extra and extra["id"] not in seen:
            seen.add(extra["id"])
            items.append(extra)


def _qobuz_player(kind: Kind, path: str) -> str | None:
    """Store, share and player pages end with the same ID. Some old artist pages have none."""
    page_id = path.rstrip("/").rsplit("/", 1)[-1]
    return f"https://play.qobuz.com/{kind}/{page_id}" if _QOBUZ_ID[kind].fullmatch(page_id) else None


def _count_links(kind: Kind, rows: list[dict[str, Any]], found: dict[str, Counter[str]]) -> None:
    for row in rows:
        for relation in _dicts(row.get("relations")):
            url = _text(_dict(relation.get("url")).get("resource"))
            try:
                parts = urlsplit(url)
            except ValueError:
                continue
            host = parts.hostname or ""
            if parts.scheme != "https" or relation.get("ended") is True:
                continue
            for provider, (domain, paths) in _PATHS.items():
                if (host == domain or host.endswith("." + domain)) and any(p in parts.path for p in paths[kind]):
                    link = _qobuz_player(kind, parts.path) if provider == "qobuz" else url
                    if link:
                        found[provider][link] += 1


def _local(url: str, country: str) -> bool:
    """Apple paths start with the store, such as /it/."""
    return urlsplit(url).path.split("/")[1] == country


def links(kind: Kind, mbid: str, country: str, ua: str) -> dict[str, str]:
    """Provider pages recorded in MusicBrainz. Several releases can link to different ones: prefer the store of
    ``country``, then the most common page."""
    found: dict[str, Counter[str]] = {provider: Counter() for provider in _PATHS}
    if kind == "artist":
        _count_links(kind, [_mb(f"artist/{mbid}", ua, inc="url-rels")], found)
    else:
        # Digital editions of an old album can come after a hundred physical ones.
        for offset in range(0, MAX_RELEASES, RELEASE_PAGE):
            page = _mb("release", ua, **{"release-group": mbid, "inc": "url-rels", "limit": RELEASE_PAGE, "offset": offset})
            _count_links(kind, _dicts(page.get("releases")), found)
            total = page.get("release-count")
            if all(found.values()) or type(total) is not int or offset + RELEASE_PAGE >= total:
                break
    return {provider: max(urls, key=lambda url: (_local(url, country), urls[url]))
            for provider, urls in found.items() if urls}


def named_links(kind: Kind, mbid: str | None, artist: str, album: str, country: str, ua: str) -> dict[str, str]:
    """Links for a Last.fm result, once MusicBrainz confirms which artist or album its name stands for."""
    if kind == "album":
        mbid, _ = _match(album, artist, None, ua)
    elif mbid and normalized(_text(_mb(f"artist/{mbid}", ua, inc="url-rels").get("name"))) != normalized(artist):
        mbid = None
    return links(kind, mbid, country, ua) if mbid else {}
