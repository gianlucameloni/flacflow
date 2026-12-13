"""International titles lookup (DESIGN 18.10): iTunes, Discogs (optional) and MusicBrainz.

Nothing here runs by itself: the lookup is made when the user opens the review panel, never when a workspace is
opened and never inside a pipeline rule. Which remote release is the local album is answered by
``online.identity.find_release`` (HTTP layer, caches and politeness limits in ``online.http``); this module builds
the *candidates* from the matched release.

The result is a list of *candidates* per field (ARTIST, ALBUMARTIST, ALBUM, TITLE); the first full-confidence one
in the order iTunes official, Discogs translation, MusicBrainz alias, MusicBrainz transliteration is the
recommendation. A candidate is *full* only when the release it comes from matches the album on its release date
and its track count (an album without DATE: its track count and its title or artist); one criterion alone is
*low* and is never recommended. When the user picks a release, its candidates come first and are the
recommended ones whatever the automatic confidence (the user chose that edition).
"""

from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass
from typing import Any

from ..i18n import Msg
from . import cover_search as cs_
from . import tags as T
from .intl_compose import same
from .online.http import (  # noqa: F401 - re-exported: the callers and the tests use these names from here
    CACHE_SIZE,
    DISCOGS_PER_MINUTE,
    DISCOGS_URL,
    ITUNES_LOOKUP_URL,
    ITUNES_SEARCH_URL,
    MAX_BYTES,
    MB_RETRIES,
    MUSICBRAINZ_URL,
    TIMEOUT,
    _cache,
    _discogs_window,
    _json,
    _mb_json,
    _open,
    _q,
    _Window,
    clear_cache,
)
from .online.identity import (  # noqa: F401 - re-exported, see above
    DATE_TOLERANCE_DAYS,
    DURATION_TOLERANCE,
    MAX_ARTISTS,
    MAX_EDITIONS,
    MAX_RELEASES,
    SOURCE_NAMES,
    SOURCES,
    AlbumIn,
    IdentityResult,
    Release,
    RemoteTrack,
    TrackIn,
    _clean,
    _discogs_releases,
    _discogs_tracks,
    _itunes_releases,
    _lucene,
    _mb_releases,
    confidence,
    date_matches,
    find_release,
    has_date,
    identity_matches,
    itunes_tracks,
    match_tracks,
    split_combined,
)
from .scripts import is_latin_script

FIELDS = T.INTL_BASES  # ARTIST, ALBUMARTIST, ALBUM, TITLE


@dataclass
class Cand:
    """One proposed international value. ``scope``: ALBUM (all rows), ARTIST (rows whose value is one of
    ``names``) or TITLE (one track). ``confirmed``: it comes from the release the user picked."""

    scope: str
    value: str
    source: str
    kind: str  # official | translation | alias | transliteration
    confidence: str
    detail: Msg
    note: Msg | None = None
    track_id: int | None = None
    names: tuple[str, ...] = ()
    confirmed: bool = False

    def view(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "value": self.value, "source": self.source, "kind": self.kind,
            "confidence": self.confidence, "detail": self.detail,
        }
        if self.note is not None:
            out["note"] = self.note
        if self.confirmed:
            out["chosen"] = True
        return out


# ------------------------------------------------------------------ matching helpers


def _val(value: str, locals_: list[str] | tuple[str, ...], kind: str) -> tuple[str, str]:
    """The value to propose for a local value: the Latin part of a combined title (kind ``translation``) or as is."""
    for local in locals_:
        sp = split_combined(value, local)
        if sp:
            return sp[1], "translation"
    return value, kind


def _itunes_cands(album: AlbumIn, rel: Release, ua: str) -> list[Cand]:
    return _itunes_cands_from(album, rel, itunes_tracks(rel.id, ua))


def _itunes_cands_from(album: AlbumIn, rel: Release, remote: list[RemoteTrack]) -> list[Cand]:
    title, kind = _val(rel.title, [album.album], "official")
    cands = [Cand("ALBUM", title, "itunes", kind, rel.confidence, rel.detail)]
    if rel.artist:
        name, kind = _val(rel.artist, album.artist_names(), "official")
        cands.append(Cand("ARTIST", name, "itunes", kind, rel.confidence, rel.detail, names=tuple(album.artist_names())))
    local = {t.id: t for t in album.tracks}
    for tid, r in match_tracks(album.tracks, remote).items():
        value, kind = _val(r.title, [local[tid].title], "official")
        cands.append(Cand("TITLE", value, "itunes", kind, rel.confidence, rel.detail, track_id=tid))
    return cands


_QUALIFIER = re.compile(
    r"\s*[(\[]\s*(?:english\s+ver(?:sion|\.)?|eng\.?\s+ver(?:sion|\.)?|instrumental(?:\s+ver(?:sion|\.)?)?"
    r"|karaoke(?:\s+ver(?:sion|\.)?)?|off\s+vocal(?:\s+ver(?:sion|\.)?)?|tv\s+size(?:\s+ver(?:sion|\.)?)?)\s*[)\]]\s*$",
    re.IGNORECASE,
)


def _discogs_cands(album: AlbumIn, rel: Release) -> list[Cand]:
    title, kind = _val(rel.title, [album.album], "translation")
    cands = [Cand("ALBUM", title, "discogs", kind, rel.confidence, rel.detail)]
    if rel.artist:
        name, kind = _val(rel.artist, album.artist_names(), "translation")
        cands.append(Cand("ARTIST", name, "discogs", kind, rel.confidence, rel.detail, names=tuple(album.artist_names())))
    local = {t.id: t for t in album.tracks}
    for tid, r in match_tracks(album.tracks, _discogs_tracks(rel.raw["rec"])).items():
        value, conf, note = r.title, rel.confidence, None
        combined = split_combined(value, local[tid].title)
        if combined:  # "回想増えた (New Reminiscences)": the Latin part is the translation
            value = combined[1]
        elif _QUALIFIER.search(value) and not _QUALIFIER.search(local[tid].title):
            # "(English Version)", "(Instrumental)"...: another recording, not the same title in another language
            value, conf, note = _QUALIFIER.sub("", value).strip(), "low", Msg("intl.note_version")
        cands.append(Cand("TITLE", value, "discogs", "translation", conf, rel.detail, note, tid))
    return cands


def _en_aliases(rec: dict[str, Any]) -> list[str]:
    """The aliases with locale ``en`` exactly, the primary one first; any other locale is ignored."""
    al = [a for a in rec.get("aliases") or [] if isinstance(a, dict) and a.get("locale") == "en" and a.get("name")]
    al.sort(key=lambda a: not a.get("primary"))
    return [_clean(a["name"]) for a in al]


def _mb_artist_cands(album: AlbumIn, names: list[str], ua: str) -> list[Cand]:
    out: list[Cand] = []
    for name in names:
        term = 'artist:"' + _lucene(name) + '"'
        data = _mb_json(f"{MUSICBRAINZ_URL}/artist?{_q(query=term, fmt='json', limit=5)}", ua)
        for a in data.get("artists", []):
            if not isinstance(a, dict):
                continue
            known = [_clean(a.get("name")), _clean(a.get("sort-name")), *(_clean(x.get("name")) for x in a.get("aliases") or [] if isinstance(x, dict))]
            if not any(same(k, name) for k in known if k):
                continue
            detail_alias, detail_sort = Msg("intl.detail_mb_alias"), Msg("intl.detail_mb_sort")
            for v in _en_aliases(a):
                out.append(Cand("ARTIST", v, "musicbrainz", "alias", "full", detail_alias, names=(name,)))
            sort = _clean(a.get("sort-name"))
            if sort and "," not in sort and not same(sort, _clean(a.get("name"))):
                out.append(Cand("ARTIST", sort, "musicbrainz", "transliteration", "full", detail_sort, names=(name,)))
            break
    return out


def _mb_release_cands(album: AlbumIn, rel: Release, ua: str) -> list[Cand]:
    """Release-group aliases (album title) and recording aliases (track titles), locale ``en`` only."""
    rec = _mb_json(
        f"{MUSICBRAINZ_URL}/release/{urllib.parse.quote(rel.id)}?{_q(inc='recordings+release-groups+aliases', fmt='json')}", ua
    )
    detail = Msg("intl.detail_mb_alias")
    cands = [
        Cand("ALBUM", v, "musicbrainz", "alias", rel.confidence, detail)
        for v in _en_aliases(rec.get("release-group") or {})
    ]
    remote: list[RemoteTrack] = []
    for medium in rec.get("media", []):
        for t in medium.get("tracks", []):
            recording = t.get("recording") or {}
            number = t.get("number") if str(t.get("number") or "").isdigit() else t.get("position")
            remote.append(RemoteTrack(
                medium.get("position"), int(number) if str(number or "").isdigit() else None,
                (t["length"] / 1000.0) if isinstance(t.get("length"), int | float) else None,
                _clean(t.get("title")), "", _en_aliases(recording),
            ))
    for tid, r in match_tracks(album.tracks, remote).items():
        cands.extend(Cand("TITLE", v, "musicbrainz", "alias", rel.confidence, detail, track_id=tid) for v in r.aliases)
    return cands


# ------------------------------------------------------------------ assembling


_RANK = {("itunes", "official"): 0, ("discogs", "translation"): 1, ("musicbrainz", "alias"): 2,
         ("musicbrainz", "transliteration"): 3}


def _rank(c: Cand) -> int:
    return _RANK.get((c.source, c.kind), 4)


def usable(value: str, original: str) -> bool:
    """A candidate is kept only when it differs from the original and is written in the Latin script."""
    return bool(value.strip()) and not same(value, original) and is_latin_script(value)


def recommend(cands: list[Cand], explicit: bool = False) -> int | None:
    """Index of the first full-confidence candidate (the list is in recommendation order); a transliteration
    is never preferred to a translation, official name or alias, even a weaker one.

    ``explicit``: the user picked a release; only its (confirmed) candidates are recommended, the others of
    the list stay available as other names."""
    for i, c in enumerate(cands):
        if c.confidence != "full" or (explicit and not c.confirmed):
            continue
        if not explicit and c.kind == "transliteration" and any(x.kind != "transliteration" for x in cands):
            return None
        return i
    return None


def order(cands: list[Cand]) -> list[Cand]:
    """Recommendation order (the picked release's candidates first); identical values of the same source and
    kind are listed once."""
    out: list[Cand] = []
    seen: set[tuple[str, str, str]] = set()
    for c in sorted(cands, key=lambda c: (not c.confirmed, _rank(c))):
        key = (c.source, c.kind, c.value.casefold())
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out


def rows_of(album: AlbumIn, tags_by_track: dict[int, T.Tags]) -> list[dict[str, Any]]:
    """The editable rows: ARTIST / ALBUMARTIST / ALBUM grouped by distinct value, TITLE one per track."""
    rows: list[dict[str, Any]] = []
    for base in ("ARTIST", "ALBUMARTIST", "ALBUM"):
        groups: dict[str, dict[str, Any]] = {}
        for t in album.tracks:
            tags = tags_by_track[t.id]
            intl = T.get_values(tags, base + T.INTL_SUFFIX)
            for i, v in enumerate(T.get_values(tags, base)):
                if not v.strip():
                    continue
                g = groups.setdefault(v, {"tag": base, "track_ids": [], "current": v, "existing": None})
                g["track_ids"].append(t.id)
                if g["existing"] is None and i < len(intl) and intl[i].strip():
                    g["existing"] = intl[i]
        rows.extend(groups.values())
    for t in album.tracks:
        tags = tags_by_track[t.id]
        title = T.get_first(tags, "TITLE") or ""
        intl_title = T.get_first(tags, "TITLE_INTL")
        rows.append({"tag": "TITLE", "track_ids": [t.id], "current": title, "existing": intl_title or None})
    return rows


def _applies(c: Cand, row: dict[str, Any]) -> bool:
    if c.scope == "ALBUM":
        return row["tag"] == "ALBUM"
    if c.scope == "ARTIST":
        return row["tag"] in ("ARTIST", "ALBUMARTIST") and any(same(row["current"], n) for n in c.names)
    return row["tag"] == "TITLE" and c.track_id in row["track_ids"]


def build_fields(rows: list[dict[str, Any]], cands: list[Cand], explicit: bool = False) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        mine = order([c for c in cands if _applies(c, row) and usable(c.value, row["current"])])
        out.append({
            **row, "intl_tag": row["tag"] + T.INTL_SUFFIX,
            "candidates": [c.view() for c in mine], "recommended": recommend(mine, explicit),
        })
    return out


# ------------------------------------------------------------------ orchestration


def provides_of(album: AlbumIn, rel: Release, cands: list[Cand] | None) -> dict[str, Any]:
    """What the release gives for this album: a usable (Latin, different) album title, artist and track titles.
    ``tracks`` is ``None`` while the source's tracklist is unknown (only the picked release of iTunes and
    MusicBrainz is read; a Discogs release carries its tracklist)."""
    names = album.artist_names()
    meta: list[Cand] = [
        Cand("ALBUM", _val(rel.title, [album.album], "x")[0], rel.source, "x", rel.confidence, rel.detail),
        *([Cand("ARTIST", _val(rel.artist, names, "x")[0], rel.source, "x", rel.confidence, rel.detail)] if rel.artist else []),
    ]
    mine = [*meta, *(cands or [])]
    local = {t.id: t.title for t in album.tracks}
    has_album = any(c.scope == "ALBUM" and usable(c.value, album.album) for c in mine)
    has_artist = any(c.scope == "ARTIST" and any(usable(c.value, n) for n in names) for c in mine)
    tracks: int | None = None
    if cands is not None:
        tracks = len({c.track_id for c in cands if c.scope == "TITLE" and c.track_id in local and usable(c.value, local[c.track_id])})
    return {"album": has_album, "artist": has_artist, "tracks": tracks, "tracks_total": len(album.tracks)}


def search(
    album: AlbumIn,
    tags_by_track: dict[int, T.Tags],
    version: str,
    token: str = "",
    query: str | None = None,
    release: str | None = None,
) -> dict[str, Any]:
    """Ask the sources (one after the other; a failing source only adds an entry to ``errors``).

    ``query`` replaces the artist name used for the searches (and is the free text of the Discogs search);
    ``release`` (``<source>:<id>``) switches the release used for its source: its candidates come first, are
    treated as confirmed by the user and are the only ones recommended.
    """
    ua = cs_.user_agent(version)
    names = [query.strip()] if query and query.strip() else album.artist_names()
    cands: list[Cand] = []

    def add(rel: Release, new: list[Cand]) -> None:
        if rel.ref == release:  # the user picked this edition: its names are confirmed
            for c in new:
                c.confirmed = True
                if c.confidence == "low" and c.note is None:
                    c.confidence = "full"
        rel.provides = provides_of(album, rel, new)
        cands.extend(new)

    def enrich(source: str, found: list[Release], chosen: Release | None) -> None:
        """What each source's answer gives: iTunes reads the tracklist of the chosen release, Discogs already
        has the tracklist of every edition, MusicBrainz reads the aliases of the chosen release."""
        assert chosen is not None
        if source == "itunes":
            add(chosen, _itunes_cands(album, chosen, ua))
        elif source == "discogs":
            for r in found:
                r.provides = provides_of(album, r, _discogs_cands(album, r))
            add(chosen, _discogs_cands(album, chosen))
        else:
            add(chosen, _mb_release_cands(album, chosen, ua))

    errors: list[dict[str, Any]] = []

    # MusicBrainz artist names first: their English aliases also feed the iTunes artist search
    try:
        mb_artist = _mb_artist_cands(album, names, ua)
    except Exception as exc:  # noqa: BLE001 - one source never fails the whole lookup
        errors.append({"source": "musicbrainz", "error": cs_.provider_error(exc)})
        mb_artist = []
    cands.extend(mb_artist)
    aliases = [c.value for c in mb_artist if c.kind == "alias"]

    asked = tuple(s for s in SOURCES if s != "discogs" or token)
    result = find_release(
        album, asked, release, query, token=token, ua=ua, extra_names=aliases, on_source=enrich
    )
    # an error of the artist search comes first, and a source reports only its first error
    errors += [e for e in result.errors if not any(x["source"] == e["source"] for x in errors)]

    for r in result.releases:
        if r.provides is None:  # an unpicked iTunes / MusicBrainz release: only its own title and artist are known
            r.provides = provides_of(album, r, None)

    return {
        "release_candidates": [r.view() for r in result.releases],
        "chosen": result.chosen.ref if result.chosen else None,
        "fields": build_fields(
            rows_of(album, tags_by_track), cands, explicit=any(r.ref == release for r in result.releases)
        ),
        "errors": errors,
        "sources": {"discogs": "ok" if token else "not_configured"},
    }
