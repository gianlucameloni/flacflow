"""Track lists and identifying metadata from a specific release."""

from __future__ import annotations

import re
from dataclasses import asdict
from typing import Any

from ...i18n import fail
from .. import cover_search
from . import identity as ident
from . import itunes as store

_MB_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)
_NUMERIC_ID = re.compile(r"[0-9]{1,20}")


def evidence(ref: str, version: str, token: str, *, itunes: bool = False, storefront: str = "", album: ident.AlbumIn | None = None) -> dict[str, Any]:
    source, _, release_id = ref.partition(":")
    if not (
        source == "musicbrainz" and _MB_ID.fullmatch(release_id)
        or source == "discogs" and _NUMERIC_ID.fullmatch(release_id)
        or source == "itunes" and store.ID.fullmatch(release_id)
    ):
        raise fail(422, "edition.invalid_release")
    if source == "discogs" and not token:
        raise fail(422, "edition.discogs_unavailable")
    if source == "itunes" and not itunes:
        raise fail(422, "edition.itunes_unavailable")

    ua = cover_search.user_agent(version)
    try:
        if source == "musicbrainz":
            facts, tracks = _musicbrainz(release_id, ua)
        elif source == "discogs":
            facts, tracks = _discogs(release_id, token, ua)
        else:
            facts = {}
            if storefront and album:
                tracks = (store._collection(release_id, ua, storefront, store.STORES.get(storefront))[1]
                          if store.allows_store(album, storefront) else [])
            else:
                tracks = store.album_tracks(album, release_id, ua, "") if album else store.tracks(release_id, ua, storefront)
    except Exception as exc:  # noqa: BLE001 - failures are returned for the individual candidate
        return {"release": ref, "facts": {}, "tracks": [], "error": cover_search.provider_error(exc)}
    return {"release": ref, "facts": facts, "tracks": [asdict(track) for track in tracks], "error": None,
            "alignment": ident.align_tracks(album.tracks, tracks, album.duration_percent) if album else []}


def mb_detail(release_id: str, ua: str) -> dict[str, Any]:
    params = ident._q(inc="recordings+artist-credits+labels+release-groups", fmt="json")
    result = ident._mb_json(f"{ident.MUSICBRAINZ_URL}/release/{release_id}?{params}", ua)
    if not isinstance(result, dict) or result.get("id", release_id) != release_id:
        raise ValueError("invalid_release")
    return result


def _musicbrainz(release_id: str, ua: str) -> tuple[dict[str, str], list[ident.RemoteTrack]]:
    release = mb_detail(release_id, ua)
    label = next((item for item in release.get("label-info") or [] if isinstance(item, dict)), {})
    facts = {
        "LABEL": ident._clean((label.get("label") or {}).get("name")),
        "CATALOGNUMBER": ident._clean(label.get("catalog-number")),
        "BARCODE": ident._clean(release.get("barcode")),
    }
    return facts, mb_tracks(release)


def mb_tracks(release: dict[str, Any]) -> list[ident.RemoteTrack]:
    tracks = []
    for medium in release.get("media") or []:
        if not isinstance(medium, dict):
            continue
        disc = medium.get("position")
        for track in medium.get("tracks") or []:
            if not isinstance(track, dict):
                continue
            recording = track.get("recording") or {}
            millis = track.get("length") or recording.get("length")
            credit = track.get("artist-credit") or recording.get("artist-credit") or []
            artist = "".join(
                str(c.get("name") or (c.get("artist") or {}).get("name") or "") + str(c.get("joinphrase") or "")
                for c in credit if isinstance(c, dict)
            )
            tracks.append(ident.RemoteTrack(
                disc, track.get("position"),
                millis / 1000 if isinstance(millis, int | float) else None,
                ident._clean(track.get("title") or recording.get("title")), artist=artist.strip(),
                recording_id=ident._clean(recording.get("id")),
            ))
    return tracks


def _discogs(release_id: str, token: str, ua: str) -> tuple[dict[str, str], list[ident.RemoteTrack]]:
    release = ident._discogs_json(f"/releases/{release_id}", token, ua)
    if not isinstance(release, dict):
        return {}, []
    label = next((item for item in release.get("labels") or [] if isinstance(item, dict)), {})
    barcode = next((
        item.get("value") for item in release.get("identifiers") or []
        if isinstance(item, dict) and str(item.get("type")).lower() == "barcode" and item.get("value")
    ), "")
    publishers = dict.fromkeys(
        ident._clean(item["name"]) for item in release.get("companies") or []
        if isinstance(item, dict) and item.get("entity_type_name") == "Published By" and item.get("name")
    )
    facts = {
        "LABEL": ident._clean(label.get("name")),
        "CATALOGNUMBER": ident._clean(label.get("catno")),
        "BARCODE": ident._clean(barcode),
        "PUBLISHER": " / ".join(publishers),
    }
    return facts, ident._discogs_tracks(release)
