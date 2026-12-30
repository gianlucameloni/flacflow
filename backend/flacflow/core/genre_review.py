"""Album genre suggestions. These offers cannot select a release or supply names."""
from __future__ import annotations

import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, Field

from ..i18n import fail
from . import cover_search, lastfm_suggestions, metadata_review, online_fill, overlay, tags
from .editions import split_title
from .online import http, identity

Provider = Literal["musicbrainz", "discogs", "lastfm"]
Source = Literal["mbRelease", "mbGroup", "discogsStyle", "discogsGenre", "lastfm", "manual"]
BROAD = {"pop/rock", "rock", "pop", "punk", "electronic", "hiphop", "jazz", "folk", "classical", "metal", "soul",
         "blues", "reggae", "country", "latin", "funk", "world", "r&b", "dance"}
# Last.fm tags include years, opinions and personal lists. Accept only known styles or corroborated names.
STYLES = {"poppunk", "punkrock", "alternativerock", "indierock", "indiepop", "postpunk", "hardrock",
          "progressiverock", "heavymetal", "synthpop", "dreampop", "shoegaze", "grunge", "emo", "house",
          "techno", "ambient", "disco", "triphop", "rap", "poprock", "electropop", "artpop", "skatepunk"}


class Search(BaseModel, extra="forbid"):
    revision: str
    providers: list[Provider] = Field(min_length=1, max_length=3)
    prefer_library: bool = True


class Item(BaseModel, extra="forbid"):
    value: str = Field(min_length=1, max_length=100)
    sources: list[Source] = Field(min_length=1, max_length=5)
    library: bool = False

    def key(self) -> str:
        return metadata_review.digest(["genre", self.model_dump()])


class Selection(BaseModel, extra="forbid"):
    mode: Literal["add", "replace"]
    items: list[Item] = Field(min_length=1, max_length=20)


def spelling(value: str) -> str:
    return re.sub(r"[\s‐‑‒–—-]+", "", unicodedata.normalize("NFKC", value).casefold())


def subject(tracks) -> tuple[str, str]:
    def shared(key):
        values = {tuple(v.strip() for v in tags.get_values(t.current_tags, key)) for t in tracks}
        row = next(iter(values)) if len(values) == 1 else ()
        return row[0] if len(row) == 1 else ""

    artist = shared("ALBUMARTIST") if any(tags.get_values(t.current_tags, "ALBUMARTIST") for t in tracks) else shared("ARTIST")
    return artist, split_title(shared("ALBUM"))[0]


def _same(a: str, b: str) -> bool:
    def norm(value):
        return " ".join(unicodedata.normalize("NFKC", value).casefold().replace("‐", "-").split())
    return bool(a and b and norm(a) == norm(b))


def _musicbrainz(artist, album, ua):
    term = f'release:"{identity._lucene(album)}" AND artist:"{identity._lucene(artist)}"'
    result = http._mb_json(f"{http.MUSICBRAINZ_URL}/release?{http._q(query=term, fmt='json', limit=12)}", ua)
    groups = {}
    for hit in result.get("releases", []):
        name = "".join(c.get("name", "") + c.get("joinphrase", "") for c in hit.get("artist-credit", []))
        if not _same(artist, name) or not _same(album, split_title(hit.get("title", ""))[0]):
            continue
        group = (hit.get("release-group") or {}).get("id", "")
        if re.fullmatch(r"[a-fA-F0-9-]{36}", group):
            groups.setdefault(group, set()).add(hit.get("id", ""))
    if len(groups) != 1:
        return {}
    group, releases = next(iter(groups.items()))
    found = {}
    for kind, uid, source in [("release-group", group, "mbGroup"), ("release", next(iter(releases)), "mbRelease")]:
        if kind == "release" and (len(releases) != 1 or not re.fullmatch(r"[a-fA-F0-9-]{36}", uid)):
            continue
        data = http._mb_json(f"{http.MUSICBRAINZ_URL}/{kind}/{uid}?inc=genres&fmt=json", ua)
        found[source] = [g["name"] for g in data.get("genres", []) if g.get("count", 0) > 0]
    return found


def _discogs(artist, album, token, ua):
    term = http._q(type="release", artist=artist, release_title=album, per_page=20)
    rows = identity._discogs_json(f"/database/search?{term}", token, ua).get("results", [])
    matches = []
    for row in rows:
        name, _, title = row.get("title", "").partition(" - ")
        if row.get("id") and _same(artist, re.sub(r" \(\d+\)$", "", name)) and _same(album, split_title(title)[0]):
            matches.append(row)
    if len({r.get("master_id") or r.get("id") for r in matches}) != 1:
        return {}
    return {source: [v for r in matches if isinstance(r.get(field), list) for v in r[field]]
            for source, field in (("discogsStyle", "style"), ("discogsGenre", "genre"))}


def search(subject_pair, providers, version, token, key, spellings):
    artist, album = subject_pair
    ua = cover_search.user_agent(version)
    names, sources, status = {}, {}, {}
    preferred = {}
    for row in spellings:
        preferred.setdefault(spelling(row["value"]), row["value"])
    for provider in ("musicbrainz", "discogs", "lastfm"):
        if provider not in providers:
            continue
        if (provider == "discogs" and not token) or (provider == "lastfm" and not key):
            status[provider] = "credentials"
            continue
        try:
            if provider == "musicbrainz":
                results = _musicbrainz(artist, album, ua)
            elif provider == "discogs":
                results = _discogs(artist, album, token, ua)
            else:
                results = {"lastfm": lastfm_suggestions.Source(key, version).album_tags(artist, album)}
            status[provider] = "empty"
            for source, values in results.items():
                for raw in values[:100]:
                    if not isinstance(raw, str) or not raw.strip() or len(raw) > 100 or not raw.isprintable():
                        continue
                    k = spelling(raw)
                    if not k or (provider == "lastfm" and k not in names and k not in preferred
                                 and k not in BROAD and k not in STYLES):
                        continue
                    label = raw.strip().title() if raw.islower() else raw.strip()
                    if len(label) > 100:
                        continue
                    names.setdefault(k, label)
                    sources.setdefault(k, set()).add(source)
                    status[provider] = "ok"
        except (OSError, ValueError, TypeError, KeyError, AttributeError, lastfm_suggestions.LastfmProblem):
            status[provider] = "error"

    def rank(k):
        count = len({"mb" if s.startswith("mb") else "discogs" if s.startswith("discogs") else s for s in sources[k]})
        return (k in BROAD, -count, "discogsStyle" not in sources[k], k)

    items = []
    for k in sorted(names, key=rank)[:60]:
        local = preferred.get(k, "")
        use = bool(local and len(local) <= 100 and local.isprintable())
        item = Item(value=local if use else names[k], sources=sorted(sources[k]), library=use)
        items.append({**item.model_dump(), "broad": k in BROAD})
    return {"items": items, "status": status}


def append(selection: Selection, revision, offers, schema, tracks, ops, seen):
    if not online_fill.in_schema("GENRE", schema):
        raise fail(409, "edition.preview_changed")
    for item in selection.items:
        if item.sources != ["manual"] or item.library:
            offers.verify(revision, item.key())
        if not item.value.isprintable() or not spelling(item.value) or item.value != item.value.strip():
            raise fail(422, "edition.preview_changed")
    for tid, track in tracks.items():
        if (tid, "GENRE") in seen:
            raise fail(409, "edition.preview_changed")
        seen.add((tid, "GENRE"))
        current = tags.get_values(track.current_tags, "GENRE")
        values = list(current) if selection.mode == "add" else []
        known = {spelling(v) for v in values}
        for item in selection.items:
            if spelling(item.value) not in known:
                known.add(spelling(item.value))
                values.append(item.value)
        if current != values:
            ops.setdefault(tid, []).append(overlay.TagOp("set", tags.find_key(track.current_tags, "GENRE") or "GENRE", values))
