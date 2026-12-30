"""One immutable input for a guided review, its lookups and its eventual commit."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from sqlmodel import Session

from ..db.models import Album, Track, Workspace
from ..i18n import fail
from . import metadata_review, normalization_state, overlay, pipeline_service, versions

RuleMode = bool | Literal["keep"]


@dataclass
class Base:
    actual: list[Track]
    tracks: list[Track]
    snapshot: dict[str, Any]
    plan: pipeline_service.AlbumPlan | None = None

    @property
    def provider(self) -> dict[str, Any]:
        assert self.plan
        return {
            "name": self.plan.provider_name, "source": self.plan.provider_source, "use_common": self.plan.use_common,
        }


def review(
    session: Session, ws: Workspace, album: Album, tracks: list[Track], include_rules: RuleMode,
    *, draft: bool = False, trace: bool = False, snapshot: dict[str, Any] | None = None,
) -> Base:
    """Always bind offers to the real overlay, plus the selected mode and simulated output.

    Never use the normal pipeline apply path here. Its assignment of a suggested
    provider would outlive Undo, and the draft must not alter the overlay at all.
    """
    state = dict(snapshot) if snapshot is not None else metadata_review.snapshot(session, album, tracks, draft=draft)
    if not include_rules:
        return Base(tracks, tracks, state)
    assert album.id is not None
    try:
        versions.review(session, ws).require_ready({album.id})
    except versions.VersionError as exc:
        raise fail(409, "edition.preview_changed") from exc
    plans = pipeline_service.make_plan(
        session, ws, [album.id], None, effective=True, retain_metadata=include_rules == "keep", trace=trace, impact=trace,
    ).albums
    if len(plans) != 1 or {t.id for t in tracks} != plans[0].selected:
        raise fail(409, "edition.preview_changed")
    plan = plans[0]
    projected = normalization_state.project(tracks, plan.after)
    signature = normalization_state.rule_signature(plan.provider_id, ws.intl_import_status != "done", projected)
    state["review_revision"] = metadata_review.digest([state["review_revision"], signature])
    if draft:
        state["decision_revision"] = metadata_review.digest([state["decision_revision"], signature])
    return Base(tracks, projected, state, plan)


def changes(base: Base, edits: dict[int, list[overlay.TagOp]]) -> list[overlay.TrackChange]:
    """Build the net change. The before image must always be the real workspace."""
    changes = []
    for before, track in zip(base.actual, base.tracks, strict=True):
        assert track.id is not None
        original, final = {}, {}
        tags = track.current_tags
        if track.id in edits:
            tags = overlay.apply_ops(tags, edits[track.id])
        if not overlay.tags_equal(before.current_tags, tags):
            original["tags"], final["tags"] = before.current_tags, tags
        if before.current_pictures != track.current_pictures:
            original["pictures"], final["pictures"] = before.current_pictures, track.current_pictures
        if final:
            changes.append(overlay.TrackChange(track.id, original, final))
    return changes
