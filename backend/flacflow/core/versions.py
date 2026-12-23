"""Possible editions in the current workspace, based only on already loaded data."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations
from typing import Any

from sqlmodel import Session, col, select

from ..db.models import Album, AlbumRelease, Picture, Track, Workspace
from ..i18n import LocalizedError, Msg
from . import tags as T
from .albums import track_order_key
from .quality import front_hash
from .summary import effective_disc

_MBID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_MD5 = re.compile(r"[0-9a-f]{32}")
_TAGS = (
    "ALBUM", "ALBUMARTIST", "ARTIST", "DATE", "ORIGINALDATE", "GENRE", "LABEL", "CATALOGNUMBER",
    "BARCODE", "COUNTRY", "EDITION", "MEDIA", "MUSICBRAINZ_ALBUMID", "MUSICBRAINZ_RELEASEGROUPID",
)


class VersionError(LocalizedError):
    pass


def normalized(text: str | None) -> str:
    return " ".join(unicodedata.normalize("NFKC", text or "").casefold().split())


def _common(tracks: list[Track], tag: str, original: bool = False) -> str:
    values = {normalized(T.get_first(t.original_tags if original else t.current_tags, tag)) for t in tracks}
    return values.pop() if len(values) == 1 else ""


def _audio(t: Track) -> tuple[str, int, int, int] | None:
    md5 = (t.audio_md5 or "").lower()
    if t.lossy or not _MD5.fullmatch(md5) or md5 == "0" * 32:
        return None
    return md5, t.sample_rate, t.bit_depth, t.channels


def _matches(
    by_album: dict[int, list[Track]], picks: dict[int, str], *, original: bool = False,
) -> list[dict[str, Any]]:
    # Index independent evidence. A matches B by audio and B matches C by title
    # does not mean A and C are alternatives to one another.
    buckets: dict[tuple[Any, ...], list[int]] = defaultdict(list)
    for aid, tracks in by_album.items():
        audio = [sig for t in tracks if (sig := _audio(t))]
        if len(audio) == len(tracks):
            buckets["audio", tuple(sorted(audio))].append(aid)
        for tag, reason in (
            ("MUSICBRAINZ_ALBUMID", "release"),
            ("MUSICBRAINZ_RELEASEGROUPID", "group"),
        ):
            value = _common(tracks, tag, original)
            if _MBID.fullmatch(value):
                buckets[reason, value].append(aid)
        pick = picks.get(aid, "")
        if pick.startswith(("musicbrainz:", "discogs:", "itunes:")):
            buckets["selection", pick].append(aid)
        barcode = _common(tracks, "BARCODE", original).replace(" ", "").replace("-", "")
        titles = tuple(normalized(T.get_first(t.original_tags if original else t.current_tags, "TITLE")) for t in tracks)
        if re.fullmatch(r"[0-9]{8,14}", barcode) and barcode.strip("0") and all(titles):
            buckets["barcode", barcode, titles].append(aid)
        artist = _common(tracks, "ALBUMARTIST", original) or _common(tracks, "ARTIST", original)
        album = _common(tracks, "ALBUM", original)
        if artist and album:
            buckets["metadata", artist, album].append(aid)

    evidence: dict[tuple[int, ...], list[str]] = defaultdict(list)
    for key, ids in buckets.items():
        if len(ids) > 1:
            evidence[tuple(ids)].append(key[0])
    result = []
    for ids, reasons in evidence.items():
        versions = [by_album[i] for i in ids]
        if len({len(v) for v in versions}) == 1 and all(
            min(t.duration for t in ts) > 0
            and max(t.duration for t in ts) - min(t.duration for t in ts) <= 2
            for ts in zip(*versions, strict=True)
        ):
            reasons.append("durations")
        result.append({"album_ids": list(ids), "reasons": reasons})
    return result


def tracks_by_album(session: Session, ws: Workspace) -> dict[int, list[Track]]:
    albums: dict[int, list[Track]] = defaultdict(list)
    for t in session.exec(
        select(Track)
        .where(Track.workspace_id == ws.id)
        .order_by(col(Track.album_id), col(Track.position))
    ):
        albums[t.album_id].append(t)
    for tracks in albums.values():
        tracks.sort(key=track_order_key)
    return albums


def _picks(session: Session, ws: Workspace) -> dict[int, str]:
    return {
        p.album_id: p.release
        for p in session.exec(select(AlbumRelease).where(AlbumRelease.workspace_id == ws.id))
    }


def groups(session: Session, ws: Workspace) -> list[dict[str, Any]]:
    return _matches(tracks_by_album(session, ws), _picks(session, ws))


def _token(members: list[str]) -> str:
    return hashlib.sha256(json.dumps(sorted(members)).encode()).hexdigest()


@dataclass
class Review:
    matches: list[dict[str, Any]]
    members: dict[int, str]
    excluded: set[int]
    distinct: set[tuple[str, str]]

    pending: set[int]

    def manual_group(self, ids: list[int]) -> dict[str, Any]:
        selected = set(ids)
        if len(ids) < 2 or len(selected) != len(ids) or not selected <= self.members.keys() - self.excluded:
            raise VersionError(Msg("versions.changed"))
        token = _token(["manual", *(self.members[aid] for aid in ids)])
        return {"album_ids": ids, "reasons": [], "manual": True, "token": token}

    def checked_group(self, token: str | None, manual_ids: list[int] | None) -> dict[str, Any]:
        groups = self.matches if manual_ids is None else [self.manual_group(manual_ids)]
        for group in groups:
            if group["token"] == token:
                return group
        raise VersionError(Msg("versions.changed"))

    def status(self, aid: int) -> str | None:
        return "excluded" if aid in self.excluded else "pending" if aid in self.pending else None

    def keep_separate(self, first: int, second: int) -> bool:
        pair = tuple(sorted((self.members[first], self.members[second])))
        return pair in self.distinct

    def require_ready(self, album_ids: set[int]) -> None:
        if album_ids & self.excluded:
            raise VersionError(Msg("versions.excluded"))
        if album_ids & self.pending:
            raise VersionError(Msg("versions.pending"))


def review(
    session: Session, ws: Workspace, tracks: dict[int, list[Track]] | None = None,
) -> Review:
    tracks = tracks_by_album(session, ws) if tracks is None else tracks
    members = {
        aid: _token([str(aid), *(t.rel_path for t in items)])
        for aid, items in tracks.items() if items
    }
    state = ws.version_review
    excluded_members = set(state.get("excluded", []))
    excluded = {aid for aid, member in members.items() if member in excluded_members}
    distinct = {pair for saved in state.get("distinct", []) for pair in combinations(sorted(saved), 2)}
    decision = Review([], members, excluded, distinct, set())
    if len(members) - len(excluded) < 2:
        return decision

    folders = {
        aid: folder
        for aid, folder in session.exec(select(Album.id, Album.folder_rel).where(Album.workspace_id == ws.id))
    }
    included = {aid: sorted(items, key=track_order_key) for aid, items in tracks.items() if items and aid not in excluded}
    picks = _picks(session, ws)
    matches = [*_matches(included, picks), *_matches(included, {}, original=True)]
    # Identical samples can appear in different albums (for example a single and a compilation).
    # Audio alone opens a review when the album tags do not establish different titles.
    names = {
        aid: (_common(items, "ALBUM", original=True) or _common(items, "ALBUM")).rstrip(" .!?")
        for aid, items in included.items()
    }
    actionable: dict[tuple[int, ...], set[str]] = defaultdict(set)
    for match in matches:
        ids = tuple(sorted(match["album_ids"]))
        evidence = set(match["reasons"])
        audio_only = evidence <= {"audio", "durations"}
        pairs = list(combinations(ids, 2))
        pending = [pair for pair in pairs
                   if folders[pair[0]] != folders[pair[1]]
                   and not decision.keep_separate(*pair)
                   and (not audio_only or len({names[aid] for aid in pair} - {""}) <= 1)]
        for group in [ids] if pending == pairs else pending:
            actionable[group].update(evidence)
    reasons = ["audio", "release", "group", "selection", "barcode", "metadata", "durations"]
    for ids, evidence in actionable.items():
        decision.matches.append({
            "album_ids": list(ids), "reasons": [reason for reason in reasons if reason in evidence],
            "token": _token([members[aid] for aid in ids]),
        })
        decision.pending.update(ids)
    return decision


def resolve(
    session: Session, ws: Workspace, action: str, token: str | None, album_id: int | None,
    manual_ids: list[int] | None = None,
) -> None:
    if manual_ids is not None and action != "choose":
        raise VersionError(Msg("versions.changed"))
    current = review(session, ws)
    state = ws.version_review
    if action == "restore":
        if album_id not in current.excluded:
            raise VersionError(Msg("versions.changed"))
        excluded = set(state.get("excluded", [])) - {current.members[album_id]}
        ws.version_review = {**state, "excluded": sorted(excluded)}
    else:
        match = current.checked_group(token, manual_ids)
        if action == "choose" and album_id not in match["album_ids"]:
            raise VersionError(Msg("versions.changed"))
        members = [current.members[aid] for aid in match["album_ids"]]
        if action == "choose":
            excluded = set(state.get("excluded", [])) | (set(members) - {current.members[album_id]})
            ws.version_review = {**state, "excluded": sorted(excluded)}
        else:
            ws.version_review = {**state, "distinct": [*state.get("distinct", []), members]}
    session.add(ws)
    session.commit()


def comparison(session: Session, ws: Workspace, manual_ids: list[int] | None = None) -> dict[str, Any]:
    albums = tracks_by_album(session, ws)
    current_review = review(session, ws, albums)
    matches = current_review.matches if manual_ids is None else [current_review.manual_group(manual_ids)]
    for match in matches:
        copies = [albums[aid] for aid in match["album_ids"]]
        original = {_common(items, "ALBUM", original=True) for items in copies}
        current = {_common(items, "ALBUM") for items in copies}
        match["titles_now_match"] = len(original) > 1 and "" not in original and len(current) == 1 and "" not in current
    ids = {aid for m in matches for aid in m["album_ids"]}
    covers = {i: next((h for t in albums[i] if (h := front_hash(t))), None) for i in ids}
    hashes = {h for h in covers.values() if h}
    sizes = (
        {
            p.hash: [p.width, p.height]
            for p in session.exec(select(Picture).where(col(Picture.hash).in_(hashes)))
        }
        if hashes
        else {}
    )
    details = {}
    audio_ids: dict[tuple[str, int, int, int], int] = {}
    for aid in ids:
        tracks = albums[aid]
        details[aid] = {
            "bytes": sum(t.size for t in tracks),
            "cover": sizes.get(covers[aid] or ""),
            "tags": {
                key: list(dict.fromkeys(v for t in tracks for v in T.get_values(t.current_tags, key)))
                for key in _TAGS
            },
            "tracks": [
                {
                    "disc": effective_disc(t) or 1,
                    "number": T.leading_int(T.get_first(t.current_tags, "TRACKNUMBER")),
                    "title": T.get_first(t.current_tags, "TITLE") or t.rel_path.rsplit("/", 1)[-1],
                    "duration": t.duration,
                    "audio": audio_ids.setdefault(sig, len(audio_ids) + 1)
                    if (sig := _audio(t))
                    else None,
                }
                for t in tracks
            ],
        }
    return {"workspace_id": ws.id, "groups": matches, "albums": details}
