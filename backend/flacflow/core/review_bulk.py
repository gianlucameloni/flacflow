"""Preview and validate corrections for open findings of the same kind."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace
from typing import Any

from sqlmodel import Session, col, select

from ..db.models import Album, Track, Workspace
from ..i18n import fail
from . import overlay, tag_formats
from .pipeline_service import album_extras, track_state, tracks_by_album
from .rules.pipeline import diff_track
from .summary import disc_total_edits


@dataclass
class Correction:
    album_id: int
    token: str
    label: Any
    changes: list[overlay.TrackChange]
    values: list[dict[str, Any]]


def _edits(track: Track, key: str, params: dict[str, Any], precision: str) -> dict[str, list[str]]:
    if key == "disc_total":
        return disc_total_edits(track.current_tags, params["total"])
    if key.startswith("format:"):
        return tag_formats.edits_for(track.current_tags, params["tag"], precision)
    return {params["tag"]: params["values"]}


def corrections(
    session: Session, ws: Workspace, key: str, album_ids: list[int], *, require_all: bool
) -> list[Correction]:
    if key != "disc_total" and not key.startswith(("consistency:", "format:")):
        raise fail(400, "finding.bulk_unsupported")
    if len(set(album_ids)) != len(album_ids):
        raise fail(400, "finding.bulk_duplicate")
    by_id = {
        a.id: a
        for a in session.exec(select(Album).where(Album.workspace_id == ws.id, col(Album.id).in_(album_ids)))
    }
    if require_all and len(by_id) != len(album_ids):
        raise fail(409, "finding.bulk_stale")
    tracks = tracks_by_album(session, ws, album_ids)
    extras = album_extras(session, list(by_id.values()), tracks)
    precision = tag_formats.get_date_precision(session)
    result: list[Correction] = []
    for album_id in album_ids:
        extra = extras.get(album_id)
        finding = next(
            (f for f in extra["findings"] if f["key"] == key and f["tier"] == "decision" and not f["dismissed"]),
            None,
        ) if extra and (not extra["pipeline_pending"] or key == "disc_total") else None
        action = finding.get("action") if finding else None
        if not action or action["type"] != "apply":
            if require_all:
                raise fail(409, "finding.bulk_stale")
            continue

        changes: list[overlay.TrackChange] = []
        values: list[dict[str, Any]] = []
        album_tracks = tracks.get(album_id, [])
        for track in album_tracks:
            edits = _edits(track, key, action["params"], precision)
            if not edits:
                continue
            before = track_state(track)
            ops = [overlay.TagOp("set", tag, vals) for tag, vals in edits.items()]
            after = replace(before, tags=overlay.apply_ops(before.tags, ops))
            diff = diff_track(before, after)
            if diff:
                changes.append(overlay.TrackChange(before.id, {"tags": before.tags}, {"tags": after.tags}))
                values.append({"track_id": before.id, "tags": diff["tags"]})
        if not changes:
            if require_all:
                raise fail(409, "finding.bulk_stale")
            continue

        snapshot = [(t.id, t.current_tags) for t in album_tracks]
        payload = [ws.id, album_id, key, action["params"], snapshot, values]
        token = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        result.append(Correction(album_id, token, action["label"], changes, values))
    return result
