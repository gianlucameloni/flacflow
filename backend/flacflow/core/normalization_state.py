"""Read-only draft impact and recovery. No draft value authorizes a catalog edit."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func
from sqlmodel import Session, col, select

from ..db.models import Album, AlbumRelease, Change, Changeset, Track, Workspace
from . import metadata_review, overlay, tag_formats
from . import tags as T
from .rules import TrackState


def project(tracks: list[Track], result: list[TrackState]) -> list[Track]:
    after = {t.id: t for t in result}
    return [t.model_copy(update={
        "current_tags": after[t.id].tags, "current_pictures": after[t.id].pictures,
    }) for t in tracks]


def rule_signature(provider_id: int | None, protect_originals: bool, tracks: list[Track]) -> str:
    return metadata_review.digest(["rules", provider_id, protect_originals, metadata_review.track_versions(tracks)])


def field_versions(track: Track) -> dict[str, Any]:
    # Only allow narrower recovery across pure tag edits. Moves, audio and artwork
    # changes retain the old all-or-nothing protection for this track.
    return {
        "context": metadata_review.digest([
            track.album_id, track.position, track.duration, track.suggested_disc, track.current_pictures,
        ]),
        "tags": {k.upper(): metadata_review.digest([k, v]) for k, v in track.current_tags.items()},
    }


def changed_tracks(draft: dict[str, Any], current: dict[str, str]) -> list[int]:
    previous = draft["tracks"]
    return sorted(int(k) for k in current.keys() | previous.keys() if previous.get(k) != current.get(k))


def recovery(album: Album, tracks: list[Track], *, simulated: bool = False) -> dict[str, Any]:
    draft = album.normalization_draft
    if draft and simulated:
        draft = draft.get("simulation", draft)
    changed = changed_tracks(draft, metadata_review.track_versions(tracks)) if draft else []
    changes: dict[int, list[str]] = {}
    if draft and changed:
        by_id = {t.id: t for t in tracks}
        for tid in changed:
            old = draft.get("fields", {}).get(str(tid))
            if old and tid in by_id:
                actual = field_versions(by_id[tid])
                if old["context"] == actual["context"]:
                    before, after = old["tags"], actual["tags"]
                    changes[tid] = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
    return {"changed_tracks": changed, "changed_fields": changes}


def _normalize_step(step: int, *, legacy: bool) -> int:
    if step < 0:
        return -1
    if not legacy:
        return min(step, 3)
    return {0: 0, 1: 1, 2: 2, 3: 1, 4: 2, 5: 3}.get(step, 0)


def statuses(
    session: Session, albums: list[Album], by_album: dict[int, list[Track]],
    simulations: dict[int, tuple[int | None, list[Track]]], protect_originals: bool,
) -> dict[int, dict[str, Any]]:
    """One shared settings read and one release query, only for albums with a draft."""
    drafts = {a.id: a for a in albums if a.normalization_draft and a.id is not None}
    if not drafts:
        return {}
    saved = dict(session.exec(select(AlbumRelease.album_id, AlbumRelease.release).where(
        col(AlbumRelease.album_id).in_(drafts),
    )).all())
    config = metadata_review.decision_config(session)
    legacy = None
    out = {}
    for aid, album in drafts.items():
        draft = album.normalization_draft
        assert draft
        versions = metadata_review.track_versions(by_album.get(aid, []))
        changed = changed_tracks(draft, versions)
        if "fields" in draft:
            revision = metadata_review.decision_revision(album, saved.get(aid), config, versions)
        else:
            legacy = legacy or metadata_review.review_config(session, config)
            revision = metadata_review.review_base(album, saved.get(aid), legacy, by_album.get(aid, []))
        if draft.get("include_rules"):
            pid, simulated = simulations[aid]
            signature = rule_signature(pid, protect_originals, simulated)
            revision = metadata_review.digest([revision, signature])
            changed = sorted(set(changed) | set(changed_tracks(draft["simulation"], metadata_review.track_versions(simulated))))
        decisions = json.loads(draft["decisions"])
        raw_step = int(decisions["step"])
        raw_visited = [int(v) for v in decisions.get("visited", []) if isinstance(v, int)]
        is_legacy_steps = decisions.get("mode") is None and (raw_step > 3 or any(v > 3 for v in raw_visited))
        step = _normalize_step(raw_step, legacy=is_legacy_steps)
        visited = sorted({_normalize_step(v, legacy=is_legacy_steps) for v in raw_visited if v >= 0})
        out[aid] = {
            **({"include_rules": True} if draft.get("include_rules") else {}),
            "step": step,
            "visited": visited,
            "stale": draft.get("decision_revision") != revision,
            "changed_tracks": changed,
        }
    return out


def applied_albums(session: Session, ws: Workspace) -> set[int]:
    """Only confirmations still on the applied side of the workspace history count."""
    if not ws.undo_cursor:
        return set()
    review = col(Changeset.review)
    aid = review["album_id"].as_integer()
    # Before the explicit flag, only the guide could include rules or local field edits.
    guided = func.coalesce(
        review["normalization"].as_boolean(),
        review["include_rules"].as_boolean().is_(True) | (func.json_array_length(review, "$.local_edits") > 0),
    )
    return set(session.exec(select(aid).distinct().where(
        Changeset.workspace_id == ws.id, Changeset.seq <= ws.undo_cursor, aid.is_not(None), guided,
    )))


def latest_edits(session: Session, ws: Workspace, albums: list[Album]) -> dict[int, dict[str, list[str]]]:
    """Last applied metadata review per album, ignoring the redo tail and cover-only changes."""
    if not albums or not ws.undo_cursor:
        return {}
    aid = col(Changeset.review)["album_id"].as_integer()
    latest = select(func.max(Changeset.seq)).where(
        Changeset.workspace_id == ws.id, Changeset.seq <= ws.undo_cursor,
        aid.in_([a.id for a in albums]), col(Changeset.review)["tags_written"].as_integer() > 0,
    ).group_by(aid)
    rows = session.exec(select(Change.track_id, Change.before, Change.after).join(
        Changeset, Changeset.id == Change.changeset_id,
    ).join(Track, Track.id == Change.track_id).where(
        Changeset.workspace_id == ws.id, col(Changeset.seq).in_(latest), Track.album_id == aid,
    ))
    out = {}
    for tid, before, after in rows:
        if "tags" in after:
            out[tid] = {
                k.upper(): T.get_values(after["tags"], k)
                for k in overlay.modified_keys(before["tags"], after["tags"]) if k.upper() not in T.UNWRITTEN_KEYS
            }
    return out


def conflicts(
    album: Album, diffs: list[dict[str, Any]], normalized: dict[int, dict[str, list[str]]], precision: str,
) -> dict[str, Any]:
    """Count distinct changed (track, field) pairs, excluding convergence and superseded choices."""
    hits: set[tuple[int, str]] = set()
    if diffs and (album.normalization_draft or normalized):
        changes = {
            (d["track_id"], e["key"].upper()): e for d in diffs for e in d["tags"] if e["old"] != e["new"]
        }
        for (tid, tag), delta in changes.items():
            if normalized.get(tid, {}).get(tag) == delta["old"]:
                hits.add((tid, tag))
        if album.normalization_draft:
            decisions = json.loads(album.normalization_draft["decisions"])
            for key, choice in decisions["choices"].items():
                parts = key.split(":")
                if not choice["checked"] or len(parts) < 3 or parts[1] not in {"fill", "replace"}:
                    continue
                tag = parts[0].upper()
                desired = tag_formats.canonical(tag, choice["value"], precision)
                if not desired:
                    continue
                for raw in parts[2:]:
                    if not raw.isdecimal() or len(raw) > 19:
                        continue
                    pair = (int(raw), tag)
                    if pair in changes and changes[pair]["new"] != [desired]:
                        hits.add(pair)
            for credit in decisions["credits"]:
                base = credit["tag"]
                for tid in credit["track_ids"]:
                    for tag in (base, base + "S", base + T.INTL_SUFFIX, base + "S" + T.INTL_SUFFIX):
                        if (tid, tag) in changes:
                            hits.add((tid, tag))
    return {"rule_conflicts": len(hits), "rule_conflict_fields": sorted({tag for _, tag in hits})}
