"""Plan an overlay edit using metadata from an alternate purchase."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field
from sqlmodel import Session

from ..db.models import Album, Changeset, Picture, Track, Workspace
from ..i18n import Msg
from ..settings import Settings
from . import artist_credits, covers, intl_compose, overlay, sources, versions
from . import tags as T
from .export.profiles import get_intl_format
from .paths import UnsafePathError
from .summary import effective_disc

_AUDIO_TAGS = {
    "TRACKNUMBER",
    "DISCNUMBER",
    "TRACKTOTAL",
    "DISCTOTAL",
    "TOTALTRACKS",
    "TOTALDISCS",
    "TRACK",
    "DISC",
    "COMPILATION",
    "ENCODER",
    "ENCODEDBY",
    "ENCODER_SETTINGS",
}
_EDITION_TAGS = {
    "BARCODE",
    "UPC",
    "EAN",
    "CATALOG",
    "CATALOGNUMBER",
    "CATALOGNO",
    "LABEL",
    "PUBLISHER",
    "RECORDLABEL",
    "DATE",
    "YEAR",
    "ALBUMDATE",
    "RELEASEDATE",
    "ORIGINALDATE",
    "ORIGINALYEAR",
    "COUNTRY",
    "RELEASECOUNTRY",
    "EDITION",
    "MEDIA",
    "RELEASETYPE",
    "RELEASESTATUS",
    "MUSICBRAINZ_ALBUMID",
    "MUSICBRAINZ_TRACKID",
    "MUSICBRAINZ_RELEASETRACKID",
    "DISCOGS_RELEASE_ID",
    "ASIN",
    "ISRC",
}
_DURATION_TOLERANCE = 2.0


class Selection(BaseModel):
    workspace_id: int
    group: str
    audio_album_id: int
    donor_album_id: int
    # A null explicitly keeps an unmatched track's metadata.
    mapping: dict[int, int | None] = Field(default_factory=dict)
    fields: dict[int, list[str]] = Field(default_factory=dict)
    take_cover: bool = False


class ApplySelection(Selection):
    token: str


@dataclass
class Integration:
    view: dict[str, Any]
    changes: list[overlay.TrackChange]
    cover_data: bytes | None


def _track_view(track: Track) -> dict[str, Any]:
    return {
        "id": track.id,
        "title": T.get_first(track.current_tags, "TITLE") or track.rel_path.rsplit("/", 1)[-1],
        "disc": effective_disc(track) or 1,
        "number": T.leading_int(T.get_first(track.current_tags, "TRACKNUMBER")),
        "duration": track.duration,
    }


def _automatic_pairs(
    targets: list[Track], donors: list[Track], manual: dict[int, int | None]
) -> dict[int, int]:
    def title_keys(track: Track) -> set[str]:
        return {
            key
            for tag in ("TITLE", "TITLE_INTL", "TITLE_ORIGINAL")
            for value in T.get_values(track.current_tags, tag)
            if (key := versions.normalized(value))
        }

    def position(track: Track) -> tuple[int, int | None]:
        return effective_disc(track) or 1, T.leading_int(
            T.get_first(track.current_tags, "TRACKNUMBER")
        )

    available = {
        t.id: (t, title_keys(t), position(t)) for t in donors if t.id not in manual.values()
    }
    ranked: dict[int, dict[int, int]] = {}
    for track in targets:
        if track.id in manual or track.duration <= 0:
            continue
        titles, pos = title_keys(track), position(track)
        ranked[track.id] = {
            tid: 2 if pos[1] is not None and pos == donor_pos else 1
            for tid, (donor, donor_titles, donor_pos) in available.items()
            if titles & donor_titles
            and donor.duration > 0
            and abs(track.duration - donor.duration) <= _DURATION_TOLERANCE
        }

    def unique_best(scores: dict[int, int]) -> int | None:
        maximum = max(scores.values(), default=0)
        best = [tid for tid, score in scores.items() if score == maximum]
        return best[0] if len(best) == 1 else None

    reverse: dict[int, dict[int, int]] = {}
    for target, scores in ranked.items():
        for donor, score in scores.items():
            reverse.setdefault(donor, {})[target] = score
    return {
        target: donor
        for target, scores in ranked.items()
        if (donor := unique_best(scores)) is not None and unique_best(reverse[donor]) == target
    }


def _values(tags: T.Tags, key: str) -> list[str]:
    values = T.get_values(tags, key)
    # Empty entries can carry position within an international multi-value name.
    return values if any(value.strip() for value in values) else []


def _options(current: T.Tags, donor: T.Tags) -> dict[str, dict[str, Any]]:
    def option(key: str, values: T.Tags) -> None:
        changes = {k: v for k, v in values.items() if v != _values(current, k)}
        if not changes:
            return
        before = {k: _values(current, k) for k in changes}
        category = (
            "edition" if key in _EDITION_TAGS else "conflict" if any(before.values()) else "missing"
        )
        out[key] = {"key": key, "category": category, "before": before, "after": changes}

    out: dict[str, dict[str, Any]] = {}
    for base in T.INTL_BASES:
        primary = _values(donor, base)
        if not primary:
            continue
        international = base + T.INTL_SUFFIX
        original = base + T.ORIGINAL_SUFFIX
        layout = artist_credits.layout_key(base)
        family = (
            (base, international, original, layout)
            if base in T.INTL_ARTIST_BASES
            else (base, international, original)
        )
        values = {k: _values(donor, k) for k in family}
        if primary == _values(current, base):
            # With unchanged original values, fill only absent donor fields. A new translation
            # replaces its layout as a unit so old boundaries cannot leak into the new credit.
            values = {k: v for k, v in values.items() if v}
            if (
                base in T.INTL_ARTIST_BASES
                and international in values
                and values[international] != _values(current, international)
            ):
                values[layout] = _values(donor, layout)
        option(base, values)

    for key in sorted({k.upper() for k in donor}):
        if (
            key in T.INTL_BASES
            or T.is_intl_key(key)
            or T.is_original_key(key)
            or key in _AUDIO_TAGS
            or key.startswith(("FLACFLOW_", "REPLAYGAIN_", "R128_"))
        ):
            continue
        if values := _values(donor, key):
            option(key, {key: values})
    return out


def _donor_cover(
    session: Session,
    settings: Settings,
    ws: Workspace,
    album_id: int,
    tracks: list[Track],
) -> tuple[dict[str, Any] | None, bytes | None]:
    for track in tracks:
        for ref in track.current_pictures:
            if ref.get("type") == T.FRONT_COVER:
                pic = session.get(Picture, ref["hash"])
                if pic and (settings.pictures_dir / f"{pic.hash}.{pic.ext}").is_file():
                    return {
                        "hash": pic.hash,
                        "width": pic.width,
                        "height": pic.height,
                        "description": ref.get("description", ""),
                        "track_id": track.id,
                    }, None
    album = session.get(Album, album_id)
    if album and album.cover_file:
        try:
            path = sources.resolve_source(settings, album.cover_file)
            if path.is_file() and path.is_relative_to(sources.ws_root(settings, ws)):
                with path.open("rb") as file:
                    data = file.read(covers.MAX_IMAGE_BYTES + 1)
                info = covers.inspect_image(data)
                return {
                    "hash": hashlib.sha256(data).hexdigest(),
                    "width": info.width,
                    "height": info.height,
                    "description": "",
                    "file": album.cover_file,
                }, data
        except (OSError, UnsafePathError, covers.CoverError):
            pass
    return None, None


def preview(session: Session, settings: Settings, ws: Workspace, sel: Selection) -> Integration:
    albums = versions.tracks_by_album(session, ws)
    review = versions.review(session, ws, albums)
    match = next((g for g in review.matches if g["token"] == sel.group), None)
    if (
        sel.workspace_id != ws.id
        or match is None
        or sel.audio_album_id == sel.donor_album_id
        or not {sel.audio_album_id, sel.donor_album_id}.issubset(match["album_ids"])
    ):
        raise versions.VersionError(Msg("versions.changed"))

    targets = albums[sel.audio_album_id]
    donors = {t.id: t for t in albums[sel.donor_album_id]}
    target_ids = {t.id for t in targets}
    manual_donors = [tid for tid in sel.mapping.values() if tid is not None]
    if (
        not (sel.mapping.keys() | sel.fields.keys()) <= target_ids
        or not set(manual_donors) <= donors.keys()
        or len(set(manual_donors)) != len(manual_donors)
    ):
        raise versions.VersionError(Msg("version_integration.invalid_mapping"))

    auto = _automatic_pairs(targets, list(donors.values()), sel.mapping)
    cover, cover_data = _donor_cover(
        session, settings, ws, sel.donor_album_id, list(donors.values())
    )
    if sel.take_cover and cover is None:
        raise versions.VersionError(Msg("version_integration.cover_unavailable"))

    used_donors = set(auto.values()) | set(manual_donors)
    excluded = [aid for aid in match["album_ids"] if aid != sel.audio_album_id]
    intl_format = get_intl_format(session)
    rows, changes = [], []
    for track in targets:
        donor_id = sel.mapping.get(track.id, auto.get(track.id))
        donor = donors.get(donor_id)
        options = _options(track.current_tags, donor.current_tags) if donor else {}
        chosen = set(sel.fields.get(track.id, []))
        if not chosen <= options.keys():
            raise versions.VersionError(Msg("version_integration.invalid_fields"))
        tags = track.current_tags
        for key in sorted(chosen):
            for field, values in options[key]["after"].items():
                tags = T.set_values(tags, field, values)

        before, after = {}, {}
        if tags != track.current_tags:
            before["tags"], after["tags"] = track.current_tags, tags
        if sel.take_cover and cover is not None:
            pic = covers._picture_change(
                track, "set_front", cover["hash"], T.FRONT_COVER, cover["description"]
            )
            if pic:
                before.update(pic.before)
                after.update(pic.after)
        if before:
            changes.append(overlay.TrackChange(track.id, before, after))

        original = intl_compose.primary_tags(tags, "off", intl_format)
        intl = intl_compose.primary_tags(tags, "intl", intl_format)
        combined = intl_compose.primary_tags(tags, "compose", intl_format)
        fields = []
        for key, option in options.items():
            selected = key in chosen
            fields.append(
                {
                    **option,
                    "selected": selected,
                    "final": option["after"] if selected else option["before"],
                    "source": "donor" if selected else "audio",
                }
            )
        rows.append(
            {
                **_track_view(track),
                "donor_id": donor_id,
                "match": ("manual" if donor else "keep")
                if track.id in sel.mapping
                else "auto"
                if donor
                else "unresolved",
                "fields": fields,
                "cover_changed": "pictures" in after,
                "names": {
                    key: {
                        "original": T.get_values(original, key),
                        "international": T.get_values(intl, key),
                        "combined": T.get_values(combined, key),
                    }
                    for key in T.INTL_BASES
                },
            }
        )

    token = hashlib.sha256(
        json.dumps(
            [
                sel.model_dump(exclude={"token"}),
                [(t.id, overlay.track_digest(t)) for t in (*targets, *donors.values())],
                cover,
                excluded,
                intl_format,
            ],
            sort_keys=True,
        ).encode()
    ).hexdigest()
    ready = bool(changes) and all(row["match"] != "unresolved" for row in rows)
    if ready:
        members = [review.members[aid] for aid in excluded]
        changes[0].before["edition_exclusions"] = dict.fromkeys(members, False)
        changes[0].after["edition_exclusions"] = dict.fromkeys(members, True)
    return Integration(
        {
            "token": token,
            "ready": ready,
            "tracks": rows,
            "donors": [_track_view(t) for t in donors.values()],
            "unmatched_donor_ids": sorted(donors.keys() - used_donors),
            "cover": cover,
            "excluded_album_ids": excluded,
        },
        changes,
        cover_data,
    )


def apply(
    session: Session, settings: Settings, ws: Workspace, sel: ApplySelection
) -> Changeset | None:
    result = preview(session, settings, ws, sel)
    if result.view["token"] != sel.token or not result.view["ready"]:
        raise versions.VersionError(Msg("versions.changed"))
    if sel.take_cover and result.cover_data is not None:
        covers.ingest_image(session, settings.pictures_dir, result.cover_data)
    return overlay.record_changeset(session, ws, Msg("version_integration.label"), result.changes)
