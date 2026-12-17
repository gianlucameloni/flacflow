"""Recover the separate title variants from imported tags in the workspace overlay."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from typing import Literal

from sqlmodel import Session, col, select

from ..db.models import Changeset, Track, Workspace
from ..i18n import LocalizedValueError, Msg
from . import artist_credits, intl_compose, overlay
from . import tags as T
from .export import profiles
from .intl_style import same_spelling

ImportMode = Literal["ask", "restore", "keep"]
SETTING = "intl_import_mode"
_ARTIST_SEPARATOR = re.compile(r"[/\\、，；;&＆+＋×]|\s+x\s+", re.IGNORECASE)


def validate_mode(mode: object) -> ImportMode:
    if mode == "ask" or mode == "restore" or mode == "keep":
        return mode
    raise LocalizedValueError(Msg("intl_import.mode_invalid"))


def get_mode(session: Session) -> ImportMode:
    try:
        return validate_mode(profiles.get_setting(session, SETTING, "ask"))
    except LocalizedValueError:
        return "ask"


@dataclass
class FieldPreview:
    track_id: int
    rel_path: str
    tag: str
    primary: list[str]
    original: list[str]
    international: list[str]
    restored_intl: list[str]
    reason: str | None = None


@dataclass
class Plan:
    rows: list[FieldPreview]
    changes: list[overlay.TrackChange]

    def token(self) -> str:
        data = json.dumps([asdict(row) for row in self.rows], ensure_ascii=False)
        return hashlib.sha256(data.encode()).hexdigest()


def _combined_artist(value: str) -> bool:
    return len(artist_credits.choices(value)) > 1 or bool(_ARTIST_SEPARATOR.search(value))


def _contains_name(value: str, original: str) -> bool:
    return bool(re.search(rf"(?<!\w){re.escape(original.strip())}(?!\w)", value, re.IGNORECASE))


def _aligned(originals: list[str], variants: list[str]) -> bool:
    # A value reused in another position may be an unmarked duplicate or a reordered pair.
    return all(
        not any(intl_compose.same(value, other) for other in originals[:i] + originals[i + 1:])
        for i, value in enumerate(variants)
    )


def _propose(row: FieldPreview, primary: list[str], fmt: str) -> str | None:
    original, international = row.original, row.international
    if not primary or not original or not all(v.strip() for v in primary + original):
        return "missing"
    if (
        len(primary) != len(original)
        or (international and len(international) != len(original))
        or not all(_aligned(values, values) for values in (primary, original, international))
        or not _aligned(original, primary)
        or not _aligned(original, international)
    ):
        return "multiple"
    if row.tag in T.INTL_ARTIST_BASES and any(_combined_artist(v) for v in original + international):
        return "combined"

    result: list[str] = []
    for i, (value, native) in enumerate(zip(primary, original, strict=True)):
        alternate = international[i] if international else ""
        if intl_compose.same(value, native):
            result.append(alternate if international else value)
            continue
        if alternate.strip() and not intl_compose.same(alternate, native):
            composed = fmt.replace("{original}", native).replace("{international}", alternate.strip())
            if value == composed:
                result.append(alternate)
                continue
        if (row.tag in T.INTL_ARTIST_BASES and _combined_artist(value)) or _contains_name(value, native):
            return "combined"
        if international and not intl_compose.same(value, alternate):
            return "conflict"
        result.append(alternate if international else value)

    row.restored_intl = result if international or any(
        not same_spelling(value, native) for value, native in zip(primary, original, strict=True)
    ) else []
    return None


def make_plan(tracks: list[Track], fmt: str, *, cue: bool = False, skipped_only: bool = False) -> Plan:
    rows: list[FieldPreview] = []
    changes: list[overlay.TrackChange] = []
    for track in tracks:
        assert track.id is not None
        source = T.normalized(track.original_tags)
        current = T.normalized(track.current_tags)
        after = track.current_tags
        for base, original_key, intl_key in zip(T.INTL_BASES, T.ORIGINAL_KEYS, T.INTL_KEYS, strict=True):
            primary_key, orig_key, alternate_key = base.lower(), original_key.lower(), intl_key.lower()
            if orig_key not in source or (skipped_only and orig_key not in current):
                continue
            row = FieldPreview(
                track.id, track.rel_path, base, current.get(primary_key, []),
                source[orig_key], current.get(alternate_key, []), [],
            )
            members = current.get(primary_key + "s", []) if base in T.INTL_ARTIST_BASES else []
            list_credit = len(members) == len(row.original) > 1 and row.primary == [T.artist_credit(members)]
            if (
                source.get(primary_key) != current.get(primary_key)
                or source[orig_key] != current.get(orig_key)
                or (alternate_key in source and source[alternate_key] != current.get(alternate_key))
                or (list_credit and members != source.get(primary_key + "s"))
                or (
                    base in T.INTL_ARTIST_BASES
                    and T.find_key(track.current_tags, artist_credits.layout_key(base)) is not None
                )
            ):
                row.reason = "edited"
            elif any(sum(key.lower() == target for key in track.current_tags) > 1
                     for target in (primary_key, orig_key, alternate_key)):
                row.reason = "multiple"
            elif cue and (base == "TITLE" or not row.international):
                # The image's track title is not a title for each CUE track. Album and artist
                # values taken from the sheet need an explicit alternate to corroborate them.
                row.reason = "cue"
            else:
                row.reason = _propose(row, members if list_credit else row.primary, fmt)
            if row.reason or not skipped_only:
                rows.append(row)
            if not row.reason and not skipped_only:
                after = T.set_values(after, base, row.original)
                if list_credit:
                    after = T.set_values(after, base + "S", row.original)
                after = T.set_values(after, intl_key, row.restored_intl)
                after = T.remove_key(after, original_key)
        if not overlay.tags_equal(after, track.current_tags):
            changes.append(overlay.TrackChange(track.id, {"tags": track.current_tags}, {"tags": after}))
    return Plan(rows, changes)


def workspace_plan(session: Session, ws: Workspace) -> Plan:
    tracks = session.exec(
        select(Track).where(Track.workspace_id == ws.id).order_by(col(Track.rel_path), col(Track.id))
    ).all()
    return make_plan(
        list(tracks), profiles.get_intl_format(session), cue=ws.source_kind == "cue",
        skipped_only=ws.intl_import_status == "skipped",
    )


def apply(session: Session, ws: Workspace, plan: Plan, *, show_skipped: bool = False) -> Changeset | None:
    """The caller holds the overlay mutation lock across preview validation and commit."""
    ws.intl_import_status = "skipped" if show_skipped and any(row.reason for row in plan.rows) else "done"
    session.add(ws)
    cs = overlay.record_changeset(session, ws, Msg("cs.intl_import"), plan.changes, kind="intl_import")
    if cs is None:
        session.commit()
    return cs
