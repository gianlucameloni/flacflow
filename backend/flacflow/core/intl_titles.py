"""International titles lookup (DESIGN 18.10): MusicBrainz and optional Discogs.

Nothing here runs by itself: the lookup is made when the user opens the review panel, never when a workspace is
opened and never inside a pipeline rule. Which remote release is the local album is answered by
``online.identity.find_release`` (HTTP layer, caches and politeness limits in ``online.http``); this module builds
the *candidates* from the matched release.

The result is a list of *candidates* per field (ARTIST, ALBUMARTIST, ALBUM, TITLE). Automatic recommendations
prefer official MusicBrainz titles, Discogs translations, English aliases and then transliterations when full
confidence. Community tracklists are available for review. Titles from different MusicBrainz editions are
linked by recording ID. The preference can prioritize titles on an official or romanized edition.
An explicit release choice takes precedence over automatic recommendations.
"""

from __future__ import annotations

import re
import unicodedata
import urllib.parse
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any, cast

from ..i18n import Msg
from . import artist_credits, markets
from . import cover_search as cs_
from . import tags as T
from .general import IntlPreference
from .intl_compose import same
from .intl_style import editorial_variant, same_spelling
from .online import discovery
from .online import identity as ident
from .online import itunes as store
from .online.http import (  # noqa: F401 - re-exported: the callers and the tests use these names from here
    CACHE_SIZE,
    DISCOGS_PER_MINUTE,
    DISCOGS_URL,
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
    MAX_EDITIONS,
    MAX_RELEASES,
    SOURCE_NAMES,
    AlbumIn,
    IdentityResult,
    Release,
    RemoteTrack,
    TrackIn,
    _clean,
    _discogs_releases,
    _discogs_tracks,
    _lucene,
    _mb_releases,
    confidence,
    date_matches,
    find_release,
    has_date,
    identity_matches,
    match_tracks,
    split_combined,
)
from .scripts import is_latin_script

FIELDS = T.INTL_BASES  # ARTIST, ALBUMARTIST, ALBUM, TITLE
MB_BROWSE_LIMIT = 100
MB_TRACKLIST_LIMIT_PER_STATUS = 2
_MB_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)


@dataclass
class Cand:
    """One proposed international value. ``scope``: ALBUM (all rows), ARTIST (rows whose value is one of
    ``names``) or TITLE (one track). ``confirmed``: it comes from the release the user picked."""

    scope: str
    value: str
    source: str
    kind: str  # official | translation | alias | pseudo_release | sort_name
    confidence: str
    detail: Msg
    note: Msg | None = None
    track_id: int | None = None
    names: tuple[str, ...] = ()
    confirmed: bool = False
    release: str | None = None
    romanized: bool = False  # Latin-script edition in the same language as the original edition

    market: str = ""
    language: str = ""
    track_ref: str = ""
    track_date: str = ""
    collection_date: str = ""
    style_only: bool = False
    edition_style: bool = False
    artist_ref: str = ""

    def view(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "value": self.value, "source": self.source, "kind": self.kind,
            "confidence": self.confidence, "detail": self.detail,
        }
        out["subject"] = {"ARTIST": "artist", "ALBUM": "release", "TITLE": "track"}[self.scope]
        out["status"] = "commercial" if self.source == "itunes" else self.kind
        if is_latin_script(self.value):
            out["script"] = "Latn"
        for key in ("market", "language", "track_ref", "track_date", "collection_date", "style_only", "edition_style"):
            if value := getattr(self, key):
                out[key] = value
        if self.artist_ref:
            out["artist_ref"] = self.artist_ref
        if self.note is not None:
            out["note"] = self.note
        if self.confirmed:
            out["chosen"] = True
        if self.release is not None:
            out["release"] = self.release
        if self.romanized:
            out["romanized"] = True
        return out


# ------------------------------------------------------------------ matching helpers


def _val(value: str, locals_: list[str] | tuple[str, ...], kind: str) -> tuple[str, str]:
    """The value to propose for a local value: the Latin part of a combined title (kind ``translation``) or as is."""
    for local in locals_:
        sp = split_combined(value, local)
        if sp:
            return sp[1], "translation"
    return value, kind


_QUALIFIER = re.compile(
    r"\s*[(\[]\s*(?:english\s+ver(?:sion|\.)?|eng\.?\s+ver(?:sion|\.)?|instrumental(?:\s+ver(?:sion|\.)?)?"
    r"|karaoke(?:\s+ver(?:sion|\.)?)?|off\s+vocal(?:\s+ver(?:sion|\.)?)?|tv\s+size(?:\s+ver(?:sion|\.)?)?)\s*[)\]]\s*$",
    re.IGNORECASE,
)


def _title_pairs(album: AlbumIn, tracks: list[RemoteTrack]) -> dict[int, RemoteTrack]:
    """A variant with an explicit version marker can only appear as an unselected warning."""
    return {
        row["local_id"]: tracks[row["remote_index"]]
        for row in ident.align_tracks(album.tracks, tracks, album.duration_percent)
        if row["reason"] in ("corroborated", "position", "unique_duration")
        or (row["reason"] == "version_conflict" and _QUALIFIER.search(tracks[row["remote_index"]].title))
    }


def _itunes_cands(
    album: AlbumIn, rel: Release, ua: str, on_error: Callable[[Exception], None] | None = None,
    *, selected_only: bool = False,
) -> list[Cand]:
    market = rel.info.get("store", "US")
    tracks = rel.tracklist if rel.tracklist is not None else store.album_tracks(album, rel.id, ua, market)
    paired = _title_pairs(album, tracks)
    local = {t.id: t.title for t in album.tracks}
    names = [album.albumartist or album.artist]
    out: list[Cand] = []

    def add(country: str, title: str, artist: str, date: str, matches: dict[int, RemoteTrack], certainty: str) -> None:
        value, kind = _val(title, [album.album], "official")
        out.append(Cand("ALBUM", value, "itunes", kind, certainty, rel.detail, release=rel.ref,
                        market=country, collection_date=date))
        if artist and artist.casefold() not in ("various", "various artists"):
            name, kind = _val(artist, names, "official")
            out.append(Cand("ARTIST", name, "itunes", kind, certainty, rel.detail, names=tuple(names),
                            release=rel.ref, market=country, collection_date=date))
        for tid, remote in matches.items():
            value, kind = _val(remote.title, [local[tid]], "official")
            conf, note = certainty, None
            if _QUALIFIER.search(value) and not _QUALIFIER.search(local[tid]):
                value, conf, note = _QUALIFIER.sub("", value).strip(), "low", Msg("intl.note_version")
            out.append(Cand("TITLE", value, "itunes", kind, conf, rel.detail, note, tid, release=rel.ref,
                            market=country, collection_date=date, track_ref=remote.store_track_id,
                            track_date=remote.store_date))

    add(market, rel.title, rel.artist, rel.date, paired, rel.confidence)
    # The market alone is not a language. Require matching store track IDs, positions and
    # durations before attaching another storefront's commercial titles to local tracks.
    if selected_only or not any(t.store_track_id for t in paired.values()):
        return out
    other = "JP" if market == "US" else "US"
    if not markets.allowed(album.markets, "itunes", other):
        return out
    try:
        record, remote = store.regional_tracks(rel.id, ua, other)
    except Exception as exc:  # noqa: BLE001 - a regional failure preserves the first market
        if on_error:
            on_error(exc)
        return out
    if str(record.get("collectionId")) != rel.id:
        return out
    linked: dict[int, RemoteTrack] = {}
    for tid, track in paired.items():
        matches = [r for r in remote if r.store_track_id and r.store_track_id == track.store_track_id]
        if len(matches) != 1 or sum(t.store_track_id == track.store_track_id for t in tracks) != 1:
            continue
        alternate = matches[0]
        if (track.number and (track.disc or 1, track.number) == (alternate.disc or 1, alternate.number)
                and track.duration and alternate.duration
                and abs(track.duration - alternate.duration) <= ident.DURATION_TOLERANCE):
            linked[tid] = alternate
    # For a partial purchase, an exact native title, duration, artist and the
    # shared storefront track ID can verify a song without upgrading the album.
    native = {t.id: t for t in album.tracks}
    for c in out:
        if c.track_id is None or c.track_id not in linked or c.note:
            continue
        track = native[c.track_id]
        other_track = linked[c.track_id]
        if (same(other_track.title, track.title) and same(rel.artist, names[0]) and track.duration
                and other_track.duration and ident.duration_matches(track.duration, other_track.duration, album.duration_percent)):
            c.confidence = "full"
    if linked:
        complete = len(linked) == len(album.tracks) == len(tracks) == len(remote)
        add(other, _clean(record.get("collectionName")), _clean(record.get("collectionArtistName") or record.get("artistName")),
            str(record.get("releaseDate") or "")[:10], linked, rel.confidence if complete else "low")
    return out


def _confirm_tracklist(album: AlbumIn, rel: Release, remote: Sequence[RemoteTrack], names: list[str]) -> None:
    if rel.confidence == "full" or rel.tracks != len(album.tracks) or not any(same(rel.artist, name) for name in names):
        return
    if ident.track_durations_match(ident.positioned_durations(album.tracks), remote, album.duration_percent):
        rel.tracklist_matches = True
        rel.confidence = "full"


def _discogs_cands(album: AlbumIn, rel: Release, remote: list[RemoteTrack]) -> list[Cand]:
    title, kind = _val(rel.title, [album.album], "translation")
    cands = [Cand("ALBUM", title, "discogs", kind, rel.confidence, rel.detail)]
    if rel.artist and rel.artist.casefold() not in ("various", "various artists"):
        name, kind = _val(rel.artist, album.artist_names(), "translation")
        cands.append(Cand("ARTIST", name, "discogs", kind, rel.confidence, rel.detail, names=(album.albumartist or album.artist,)))
    local = {t.id: t for t in album.tracks}
    for tid, r in _title_pairs(album, remote).items():
        value, conf, note = r.title, rel.confidence, None
        combined = split_combined(value, local[tid].title)
        if combined:  # "回想増えた (New Reminiscences)": the Latin part is the translation
            value = combined[1]
        elif _QUALIFIER.search(value) and not _QUALIFIER.search(local[tid].title):
            # "(English Version)", "(Instrumental)"...: another recording, not the same title in another language
            value, conf, note = _QUALIFIER.sub("", value).strip(), "low", Msg("intl.note_version")
        cands.append(Cand("TITLE", value, "discogs", "translation", conf, rel.detail, note, tid))
    for c in cands:
        c.release = rel.ref
    return cands


def _en_aliases(rec: dict[str, Any]) -> list[str]:
    """English aliases, including region-specific ones, primary first."""
    al = [a for a in rec.get("aliases") or [] if isinstance(a, dict) and re.fullmatch(r"en(?:[_-][a-z]+)?", str(a.get("locale")), re.I) and a.get("name")]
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
                out.append(Cand("ARTIST", v, "musicbrainz", "alias", "full", detail_alias, names=(name,), language="en"))
            sort = _clean(a.get("sort-name"))
            if sort and not same(sort, _clean(a.get("name"))):
                confidence = "low" if "," in sort else "full"
                out.append(Cand("ARTIST", sort, "musicbrainz", "sort_name", confidence, detail_sort, names=(name,)))
            break
    return out


@dataclass
class _MBTrack(RemoteTrack):
    recording_id: str = ""
    artist_aliases: tuple[tuple[str, str, str], ...] = ()


def _track_aliases(track: dict[str, Any], recording: dict[str, Any]) -> tuple[tuple[str, str, str], ...]:
    """Only pair a credited name with aliases of the very same artist."""
    out = []
    for credit in track.get("artist-credit") or recording.get("artist-credit") or []:
        if not isinstance(credit, dict):
            continue
        artist = credit.get("artist") or {}
        for original in (_clean(credit.get("name")), _clean(artist.get("name"))):
            if original and original.casefold() not in ("various", "various artists"):
                out.extend((original, name, _mb_id(artist.get("id"))) for name in _en_aliases(artist))
    return tuple(out)


def _mb_id(value: Any) -> str:
    return value.lower() if isinstance(value, str) and _MB_ID.fullmatch(value) else ""


def _mb_tracks(rec: dict[str, Any]) -> list[_MBTrack]:
    out: list[_MBTrack] = []
    for medium in rec.get("media") or []:
        for t in medium.get("tracks") or []:
            recording = t.get("recording") or {}
            number = t.get("number") if str(t.get("number") or "").isdigit() else t.get("position")
            length = t.get("length") or recording.get("length")
            out.append(_MBTrack(
                medium.get("position"), int(number) if str(number or "").isdigit() else None,
                length / 1000.0 if isinstance(length, int | float) else None,
                _clean(t.get("title")), aliases=_en_aliases(recording), recording_id=_mb_id(recording.get("id")),
                artist_aliases=_track_aliases(t, recording),
            ))
    return out


def _mb_lookup(release_id: str, ua: str, *, anchor: bool = False) -> dict[str, Any]:
    include = "recordings+release-groups+aliases+artist-credits" if anchor else "recordings"
    path = urllib.parse.quote(release_id, safe="")
    return _mb_json(f"{MUSICBRAINZ_URL}/release/{path}?{_q(inc=include, fmt='json')}", ua)


_MB_TRACKLIST_KINDS = {"Official": "official", "Pseudo-Release": "pseudo_release"}
_NATIVE_SCRIPTS = {
    "jpn": {"Jpan", "Hani", "Hira", "Kana", "Hrkt"},
    "kor": {"Kore", "Hang", "Hani", "Jamo"},
    "zho": {"Hani", "Hans", "Hant"},
}


def _mb_tracklist_kind(rec: dict[str, Any]) -> str | None:
    if (rec.get("text-representation") or {}).get("script") == "Latn":
        return _MB_TRACKLIST_KINDS.get(rec.get("status"))
    return None


def _native_language(rec: dict[str, Any]) -> str:
    representation = rec.get("text-representation") or {}
    language, script = representation.get("language"), representation.get("script")
    return language if script in _NATIVE_SCRIPTS.get(language, ()) else ""


def _mb_tracklist_cands(
    album: AlbumIn,
    rel: Release,
    rec: dict[str, Any],
    release_id: str,
    kind: str,
    matched: dict[int, _MBTrack],
    tracklist: list[_MBTrack],
    native_language: str,
) -> list[Cand]:
    """Transfer titles by recording ID, including across reordered tracklists and new media layouts."""
    titles: dict[str, set[str]] = {}
    for t in tracklist:
        if t.recording_id and t.title:
            titles.setdefault(t.recording_id, set()).add(t.title)
    detail = Msg("intl.detail_mb_official" if kind == "official" else "intl.detail_mb_pseudo_release")
    ref = f"musicbrainz:{release_id}"
    representation = rec.get("text-representation") or {}
    romanized = bool(native_language and representation.get("language") == native_language
                      and representation.get("script") == "Latn")
    cands: list[Cand] = []
    local = {t.id: t.title for t in album.tracks}
    for tid, t in matched.items():
        names = titles.get(t.recording_id, set())
        if len(names) == 1:
            title = _val(next(iter(names)), [local[tid]], kind)[0]
            cands.append(Cand("TITLE", title, "musicbrainz", kind, rel.confidence, detail,
                              track_id=tid, release=ref, romanized=romanized, track_ref=t.recording_id,
                              language=_clean(representation.get("language"))))
    if release_id == rel.id or any(t.recording_id in titles for t in matched.values()):
        title = _val(_clean(rec.get("title")), [album.album], kind)[0]
        if title:
            # Shared recordings attest to songs, not the commercial name of a sibling release.
            confidence = rel.confidence if release_id == rel.id else "low"
            cands.append(Cand("ALBUM", title, "musicbrainz", kind, confidence, detail,
                              release=ref, romanized=romanized, language=_clean(representation.get("language"))))
    return cands


def _mb_release_cands(
    album: AlbumIn, rel: Release, ua: str, names: list[str], on_error: Callable[[Exception], None],
    *, selected_only: bool = False,
) -> tuple[list[Cand], list[Cand]]:
    """Keep the matched edition's names separate from names found on other editions in its release group."""
    rec = _mb_lookup(rel.id, ua, anchor=True)
    remote = _mb_tracks(rec)
    _confirm_tracklist(album, rel, remote, names)
    native_language = _native_language(rec)
    group = rec.get("release-group") or {}
    detail = Msg("intl.detail_mb_alias")
    cands = [Cand("ALBUM", v, "musicbrainz", "alias", rel.confidence, detail, release=rel.ref, language="en") for v in _en_aliases(group)]
    for original, value, artist_id in _track_aliases(rec, {}):
        cands.append(Cand("ARTIST", value, "musicbrainz", "alias", rel.confidence, detail,
                          names=(original,), release=rel.ref, language="en",
                          artist_ref=f"musicbrainz:{artist_id}" if artist_id else ""))
    matched = {tid: cast(_MBTrack, t) for tid, t in match_tracks(album.tracks, remote, album.duration_percent).items()}
    for tid, r in matched.items():
        cands.extend(Cand("TITLE", v, "musicbrainz", "alias", rel.confidence, detail, track_id=tid, release=rel.ref, language="en") for v in r.aliases)
        for original, value, artist_id in r.artist_aliases:
            cands.append(Cand("ARTIST", value, "musicbrainz", "alias", rel.confidence, detail,
                              track_id=tid, names=(original,), release=rel.ref, language="en",
                              artist_ref=f"musicbrainz:{artist_id}" if artist_id else ""))

    # Same title and position but a different duration can explain an alias. It
    # must not validate the recording or transfer titles through sibling editions.
    for row, local_track in zip(ident.align_tracks(album.tracks, list(remote), album.duration_percent), album.tracks, strict=True):
        if row["reason"] != "duration_conflict":
            continue
        candidate = remote[row["remote_index"]]
        if same(candidate.title, local_track.title):
            cands.extend(Cand("TITLE", v, "musicbrainz", "alias", "low", detail, track_id=local_track.id,
                              release=rel.ref, language="en") for v in candidate.aliases)
    group_id = _mb_id(group.get("id"))
    alternatives: list[Cand] = []
    anchor_kind = _mb_tracklist_kind(rec)
    if not selected_only and group_id and any(t.recording_id for t in matched.values()):
        query = _q(**{"release-group": group_id}, fmt="json", limit=MB_BROWSE_LIMIT)
        try:
            data = _mb_json(f"{MUSICBRAINZ_URL}/release?{query}", ua)
            releases = (data.get("releases") or [])[:MB_BROWSE_LIMIT]
        except Exception as exc:  # noqa: BLE001 - optional browse preserves already fetched names
            on_error(exc)
            releases = []
        seen = set()
        counts = dict.fromkeys(_MB_TRACKLIST_KINDS.values(), 0)
        preferred = {"eng", native_language}
        releases = [r for r in releases if isinstance(r, dict)]
        codes = markets.order(album.markets, "musicbrainz")
        releases = [r for r in releases if markets.allowed(album.markets, "musicbrainz", r.get("country"))]
        releases.sort(key=lambda r: (
            (r.get("text-representation") or {}).get("language") not in preferred,
            markets.rank(codes, r.get("country")),
        ))
        for candidate in releases:
            candidate_id, kind = _mb_id(candidate.get("id")), _mb_tracklist_kind(candidate)
            if not candidate_id or kind is None or candidate_id in seen:
                continue
            if candidate_id == rel.id:
                anchor_kind = anchor_kind or kind
                continue
            if counts[kind] >= MB_TRACKLIST_LIMIT_PER_STATUS:
                continue
            seen.add(candidate_id)
            counts[kind] += 1
            try:
                edition = _mb_lookup(candidate_id, ua)
                alternatives.extend(_mb_tracklist_cands(
                    album, rel, edition, candidate_id, kind, matched, _mb_tracks(edition), native_language,
                ))
            except Exception as exc:  # noqa: BLE001 - continue after a failing sibling release
                on_error(exc)
    if anchor_kind:
        cands.extend(_mb_tracklist_cands(album, rel, rec, rel.id, anchor_kind, matched, remote, native_language))
    return cands, alternatives


# ------------------------------------------------------------------ assembling


_RANK = {("musicbrainz", "official"): 0, ("itunes", "official"): 1, ("itunes", "translation"): 1,
         ("discogs", "translation"): 2, ("musicbrainz", "alias"): 3,
         ("musicbrainz", "pseudo_release"): 4, ("musicbrainz", "transliteration"): 5,
         ("musicbrainz", "sort_name"): 5}
_FALLBACK_NAMES = ("transliteration", "sort_name", "pseudo_release")


def _rank(c: Cand, preference: IntlPreference) -> tuple[bool, int]:
    secondary = (
        (preference == "prefer_official" and (c.kind != "official" or c.romanized))
        or (preference == "prefer_transliteration" and not c.romanized and c.kind != "transliteration")
    )
    return secondary, _RANK.get((c.source, c.kind), len(_RANK))


def usable(value: str, original: str) -> bool:
    """A candidate is kept only when it differs from the original and is written in the Latin script."""
    if not value.strip() or same(value, original):
        return False
    # Numeric titles and mixed Greek/Latin stage names can be considered manually.
    return value.isdecimal() or is_latin_script("".join(c for c in value if not unicodedata.name(c, "").startswith("GREEK ")))


def recommend(cands: list[Cand], explicit: bool = False, preference: IntlPreference = "automatic") -> int | None:
    """Index of the first eligible full-confidence candidate, in recommendation order.

    Confirmed release choices take precedence. An identified romanized community tracklist is eligible if the
    user selects a preference. The legacy sort-name fallback avoids competing with a weak edition title or alias.
    """
    for i, c in enumerate(cands):
        if c.style_only or not is_latin_script(c.value) or c.confidence != "full" or (explicit and not c.confirmed):
            continue
        if not explicit and c.kind == "pseudo_release" and (preference == "automatic" or not c.romanized):
            continue
        if (
            not explicit and c.kind in ("transliteration", "sort_name")
            and (preference != "prefer_transliteration" or c.kind == "sort_name")
            and any(x.kind not in _FALLBACK_NAMES for x in cands)
        ):
            continue
        return i
    return None


def order(cands: list[Cand], preference: IntlPreference = "automatic") -> list[Cand]:
    """Recommendation order (the picked release's candidates first); identical values of the same source and
    kind are listed once."""
    out: list[Cand] = []
    seen: set[tuple[str, str, str, str, str]] = set()
    for c in sorted(cands, key=lambda c: (not c.confirmed, _rank(c, preference))):
        key = (c.source, c.kind, c.value.casefold(), c.market, c.release or "")
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out


def rows_of(album: AlbumIn, tags_by_track: dict[int, T.Tags]) -> list[dict[str, Any]]:
    """The editable rows: ARTIST / ALBUMARTIST / ALBUM grouped by distinct value, TITLE one per track."""
    rows: list[dict[str, Any]] = []
    for base in ("ARTIST", "ALBUMARTIST", "ALBUM"):
        groups: dict[tuple[str, str | None, bool], dict[str, Any]] = {}
        for t in album.tracks:
            tags = tags_by_track[t.id]
            intl = T.get_values(tags, base + T.INTL_SUFFIX)
            values = T.get_values(tags, base)
            keys = [artist_credits.association_key(v) for v in values]
            for i, v in enumerate(values):
                if not v.strip():
                    continue
                existing = intl[i] if i < len(intl) and intl[i].strip() and not same_spelling(v, intl[i]) else None
                ambiguous = keys.count(keys[i]) > 1 or (base == "ALBUM" and len(values) > 1)
                g = groups.setdefault((v, existing, ambiguous), {
                    "tag": base, "track_ids": [], "current": v, "existing": existing,
                })
                if ambiguous:
                    g["ambiguous"] = True
                if t.id not in g["track_ids"]:
                    g["track_ids"].append(t.id)
        rows.extend(groups.values())
    for t in album.tracks:
        tags = tags_by_track[t.id]
        title = T.get_first(tags, "TITLE") or ""
        intl_title = T.get_first(tags, "TITLE_INTL")
        row: dict[str, Any] = {"tag": "TITLE", "track_ids": [t.id], "current": title, "existing": intl_title or None}
        if len(T.get_values(tags, "TITLE")) > 1:
            row["ambiguous"] = True
        rows.append(row)
    return rows


def _applies(c: Cand, row: dict[str, Any]) -> bool:
    if c.scope == "ALBUM":
        return row["tag"] == "ALBUM"
    if c.scope == "ARTIST":
        if c.track_id is not None and (row["tag"] != "ARTIST" or row["track_ids"] != [c.track_id]):
            return False
        return row["tag"] in ("ARTIST", "ALBUMARTIST") and any(same(row["current"], n) for n in c.names)
    return row["tag"] == "TITLE" and c.track_id in row["track_ids"]


def _style_key(value: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFC", value).casefold() if ch.isalnum())


def _edition_style(c: Cand, original: str) -> bool:
    # _style_key also strips significant punctuation. That blocks automatic translations,
    # but is too permissive for applying an edition's spelling in bulk.
    # Discogs labels even the selected release's own track names as translations.
    # A different pressing can reduce album confidence without changing the spelling.
    official = c.kind == "official" and c.confidence == "full" and not c.note
    discogs = (c.source == "discogs" and c.kind == "translation" and c.confirmed
               and (not c.note or c.note.code == "intl.note_duration"))
    return bool(c.release and (official or discogs) and is_latin_script(c.value)
                and editorial_variant(original, c.value))


def build_fields(
    rows: list[dict[str, Any]], cands: list[Cand], explicit: bool = False, preference: IntlPreference = "automatic",
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        original = row["current"]
        candidates = []
        for c in cands:
            if not _applies(c, row):
                continue
            spelling = _edition_style(c, original)
            if not spelling and not usable(c.value, original):
                continue
            if spelling or _style_key(c.value) == _style_key(original):
                c = replace(c, style_only=True, edition_style=spelling)
            candidates.append(c)
        mine = order(candidates, preference)
        out.append({
            **row, "intl_tag": row["tag"] + T.INTL_SUFFIX,
            "candidates": [c.view() for c in mine],
            "recommended": None if row.get("ambiguous") else recommend(mine, explicit, preference),
        })
    return out


# ------------------------------------------------------------------ orchestration


def provides_of(album: AlbumIn, rel: Release, cands: list[Cand] | None) -> dict[str, Any]:
    """What the release gives for this album: a usable (Latin, different) album title, artist and track titles.
    ``tracks`` is ``None`` while the source's tracklist is unknown. A Discogs release carries its tracklist."""
    names = album.artist_names()
    meta: list[Cand] = [
        Cand("ALBUM", _val(rel.title, [album.album], "x")[0], rel.source, "x", rel.confidence, rel.detail),
        *([Cand("ARTIST", _val(rel.artist, names, "x")[0], rel.source, "x", rel.confidence, rel.detail)] if rel.artist else []),
    ]
    mine = [*meta, *(cands or [])]
    local = {t.id: t.title for t in album.tracks}
    has_album = any(c.scope == "ALBUM" and (usable(c.value, album.album) or _edition_style(c, album.album)) for c in mine)
    has_artist = any(c.scope == "ARTIST" and any(usable(c.value, n) or _edition_style(c, n) for n in names) for c in mine)
    tracks: int | None = None
    if cands is not None:
        tracks = len({c.track_id for c in cands if c.scope == "TITLE" and c.track_id in local
                      and (usable(c.value, local[c.track_id]) or _edition_style(c, local[c.track_id]))})
    return {"album": has_album, "artist": has_artist, "tracks": tracks, "tracks_total": len(album.tracks)}


def _duration_options(album: AlbumIn, rel: Release) -> list[Cand]:
    """Offer position-only titles for a complete edition. Keep all other alignment safeguards."""
    remote = rel.tracklist or []
    local = ident.positioned_durations(album.tracks)
    lengths = ident.positioned_durations(remote)
    if (not local or local.keys() != lengths.keys() or (rel.tracks and rel.tracks != len(local))
            or (album.declared_tracks and album.declared_tracks != len(local))
            or (album.declared_discs and album.declared_discs != len({t.disc for t in album.tracks}))):
        return []
    positions = [replace(t, duration=None) for t in album.tracks]
    rows = ident.align_tracks(positions, remote)
    if any(row["reason"] not in ("position", "corroborated") for row in rows):
        return []
    options = []
    for track, row in zip(album.tracks, rows, strict=True):
        song = remote[row["remote_index"]]
        if not track.duration or not song.duration or ident.duration_matches(track.duration, song.duration, album.duration_percent):
            continue
        if _QUALIFIER.search(song.title) and not _QUALIFIER.search(track.title):
            continue
        kind = "translation" if rel.source == "discogs" else "official"
        value, kind = _val(song.title, [track.title], kind)
        note = Msg("intl.note_duration", local=round(track.duration, 3), remote=round(song.duration, 3))
        options.append(Cand("TITLE", value, rel.source, kind, "low", rel.detail, note, track.id,
                            release=rel.ref, market=rel.info.get("store", ""), track_ref=song.store_track_id))
    return options


def search(
    album: AlbumIn,
    tags_by_track: dict[int, T.Tags],
    version: str,
    token: str = "",
    query: str | None = None,
    release: str | None = None,
    preference: IntlPreference = "automatic",
    itunes: bool = False,
    selected_only: bool = False,
    storefront: str = "",
) -> dict[str, Any]:
    """Ask the sources (one after the other; a failing source only adds an entry to ``errors``).

    ``query`` replaces the artist name used for the searches (and is the free text of the Discogs search);
    ``release`` (``<source>:<id>``) switches the release used for its source: its candidates come first, are
    treated as confirmed by the user and are the only ones recommended.
    """
    ua = cs_.user_agent(version)
    names = [query.strip()] if query and query.strip() else list(dict.fromkeys(
        v for tags in tags_by_track.values() for base in ("ALBUMARTIST", "ARTIST")
        for v in T.get_values(tags, base) if v.strip()
    ))
    cands: list[Cand] = []
    errors: list[dict[str, Any]] = []

    def mb_error(exc: Exception) -> None:
        if not any(e["source"] == "musicbrainz" for e in errors):
            errors.append({"source": "musicbrainz", "error": cs_.provider_error(exc)})

    def add(rel: Release, new: list[Cand]) -> None:
        if selected_only:
            new.extend(_duration_options(album, rel))
        if rel.ref == release:  # the user picked this edition: its names are confirmed
            for c in new:
                c.confirmed = True
        rel.provides = provides_of(album, rel, new)
        cands.extend(new)

    def enrich(source: str, found: list[Release], chosen: Release | None) -> None:
        """Discogs carries its tracklists. MusicBrainz enrichment starts with the selected release."""
        assert chosen is not None
        # A known alias adds identity evidence for international names only.
        if (chosen.tracks == len(album.tracks) and ident.date_matches(album.date, chosen.date)
                and any(same(chosen.artist, name) for name in aliases)):
            chosen.confidence = "full"
        if source == "discogs":
            for r in found:
                remote = _discogs_tracks(r.raw["rec"])
                if r is chosen:
                    _confirm_tracklist(album, r, remote, known_names)
                    add(r, _discogs_cands(album, r, remote))
                else:
                    r.provides = provides_of(album, r, _discogs_cands(album, r, remote))
        elif source == "itunes":
            if selected_only:
                _confirm_tracklist(album, chosen, chosen.tracklist or [], known_names)
            add(chosen, _itunes_cands(album, chosen, ua, lambda exc: errors.append({
                "source": "itunes", "error": cs_.provider_error(exc),
            }), selected_only=selected_only))
        else:
            direct, alternatives = _mb_release_cands(album, chosen, ua, known_names, mb_error, selected_only=selected_only)
            add(chosen, direct)
            cands.extend(alternatives)

    try:
        if not selected_only:
            cands.extend(_mb_artist_cands(album, names, ua))
    except Exception as exc:  # noqa: BLE001 - one source never fails the whole lookup
        mb_error(exc)

    asked = ("musicbrainz", "discogs") if token else ("musicbrainz",)
    local_names = album.artist_names()
    aliases = [
        c.value for c in cands if c.scope == "ARTIST" and c.kind == "alias"
        and any(same(original, name) for original in local_names for name in c.names)
    ]
    known_names = [*local_names, *aliases]
    if selected_only:
        result = discovery.selected(album, release, token, ua, itunes, storefront=storefront)
        if result.chosen:
            try:
                enrich(result.chosen.source, result.releases, result.chosen)
            except Exception as exc:
                result.errors.append({"source": result.chosen.source, "error": cs_.provider_error(exc)})
    else:
        result = find_release(
            album, asked, release, query, token=token, ua=ua, itunes=itunes, extra_artist_names=aliases,
            verify_itunes_tracks=True, on_source=enrich, storefront=storefront,
        )
    # an error of the artist search comes first, and a source reports only its first error
    errors += [e for e in result.errors if not any(x["source"] == e["source"] for x in errors)]

    for r in result.releases:
        if r.provides is None:
            r.provides = provides_of(album, r, None)

    unavailable = release if release and not any(r.ref == release for r in result.releases) else None
    if unavailable:
        cands.clear()
    credits = artist_credits.review_rows(tags_by_track)
    for credit in credits:
        suggestions = {}
        tids = set(credit["track_ids"])
        for name in credit["parts"][::2]:
            person_aliases: list[Cand] = []
            if credit["tag"] == "ARTIST":
                by_key: dict[tuple[str, str], tuple[set[int], Cand]] = {}
                for c in cands:
                    if (c.scope == "ARTIST" and c.kind == "alias" and c.track_id in tids
                            and any(same(name, n) for n in c.names) and usable(c.value, name)):
                        key = (c.value.casefold(), c.artist_ref)
                        covered, sample = by_key.setdefault(key, (set(), c))
                        covered.add(c.track_id)
                for covered, sample in by_key.values():
                    if covered == tids:
                        person_aliases.append(sample)
            if credit["tag"] == "ALBUMARTIST" or (credit["tag"] == "ARTIST" and not person_aliases):
                person_aliases.extend(
                    c for c in cands
                    if c.scope == "ARTIST" and c.kind == "alias" and c.track_id is None
                    and (not selected_only or c.release == release)
                    and any(same(name, n) for n in c.names) and usable(c.value, name)
                )
            # An edition artist is a whole credit. Never assign it to one member of a split.
            if release and len(credit["parts"]) == 1:
                person_aliases.extend(
                    replace(c, style_only=True, edition_style=True) for c in cands
                    if c.scope == "ARTIST" and c.release == release and c.track_id is None
                    and any(same(name, n) for n in c.names) and _edition_style(c, name)
                )
            if person_aliases and not credit.get("ambiguous"):
                suggestions[name.strip()] = [c.view() for c in order(person_aliases, preference)]
        if suggestions:
            credit["suggestions"] = suggestions
    return {
        "artist_credits": credits,
        "release_candidates": [r.view() for r in result.releases],
        "chosen": result.chosen.ref if result.chosen and not unavailable else None,
        "unavailable_release": unavailable,
        "fields": build_fields(
            rows_of(album, tags_by_track), cands, explicit=bool(release),
            preference=preference,
        ),
        "errors": errors,
        "sources": {"discogs": "ok" if token else "not_configured", **({"itunes": "ok"} if itunes else {})},
    }
