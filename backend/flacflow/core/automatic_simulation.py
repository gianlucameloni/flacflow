"""Read-only preflight of automatic processing on the current purchase."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from sqlmodel import Session, col, select

from ..db.models import Album, Track, Workspace
from ..i18n import Msg, error_msg
from ..settings import Settings
from . import integrity, versions
from .automatic import Stop, _export_blocker, _profile_of
from .export import planner, profiles
from .pipeline_service import album_check_warnings, album_context, make_plan, tracks_by_album
from .providers import auto_of, detect, get_detect_params, load_book
from .summary import album_summary


def simulate(session: Session, ws: Workspace, settings: Settings) -> dict[str, Any]:
    by_album = tracks_by_album(session, ws)
    review = versions.review(session, ws, by_album)
    by_album = {aid: tracks for aid, tracks in by_album.items() if aid not in review.excluded}
    albums = [a for a in session.exec(
        select(Album).where(Album.workspace_id == ws.id).order_by(col(Album.position))
    ) if a.id in by_album]
    book = load_book(session)
    threshold, margin = get_detect_params(session)
    rows: dict[int, dict[str, Any]] = {}
    assigned: dict[int, int] = {}
    for album in albums:
        assert album.id is not None
        tracks = by_album[album.id]
        detection = detect(album_context(album, tracks, book), book, threshold, margin)
        provider_id = album.provider_id if album.provider_id is not None else detection.provider_id if detection.auto else None
        provider = book.providers.get(provider_id)
        if provider and provider_id is not None:
            assigned[album.id] = provider_id
        summary = album_summary(album, tracks)
        rows[album.id] = {
            "album_id": album.id,
            "album": summary["name"] or summary["folder_name"],
            "provider": provider.name if provider else None,
            "items": 0,
            "outputs": [],
            "rule_changes": 0,
            "reasons": [],
        }

    result: dict[str, Any] = {
        "status": "blocked", "reason": None, "profile": None, "profile_id": None, "cleanup": None,
        "allow_warnings": None, "destinations": [], "albums": list(rows.values()),
    }
    if not albums:
        return {**result, "reason": Msg("plan.no_albums")}
    if review.pending:
        reason = Msg("versions.pending")
        for aid in review.pending:
            rows[aid]["reasons"].append(reason)
        return {**result, "reason": reason}
    unknown = [row["album"] for row in rows.values() if row["provider"] is None]
    if unknown:
        return {**result, "reason": Msg("auto.provider_unknown", names=", ".join(unknown[:3]))}
    if len(set(assigned.values())) != 1:
        return {**result, "reason": Msg("auto.mixed_providers")}
    provider = book.providers[next(iter(assigned.values()))]
    conf = auto_of(provider)
    result.update(cleanup=conf["cleanup"], allow_warnings=conf["allow_warnings"], assisted=bool(conf.get("assisted")))
    if not conf["enabled"]:
        return {**result, "status": "manual", "reason": Msg("auto.simulation_disabled", name=provider.name)}

    warnings: list[Any] = []
    blockers: list[Any] = []
    pending = 0

    def add_reason(album_id: int, code: str, *, blocking: bool = True, **params: Any) -> None:
        reason = Msg(code, **params)
        rows[album_id]["reasons"].append(reason)
        if blocking:
            blockers.append(reason)

    for album_id, tracks in by_album.items():
        statuses = [integrity.effective_status(track) for track in tracks]
        bad = statuses.count("corrupt") + statuses.count("error")
        waiting = statuses.count("pending") + statuses.count("running")
        if bad:
            add_reason(album_id, "auto.integrity_bad", n=bad)
        if waiting:
            add_reason(album_id, "auto.simulation_pending", blocking=False, n=waiting)
            pending += waiting

    rules = make_plan(session, ws, list(assigned), None, assigned, effective=True)
    projected: dict[int, Track] = {}
    for plan in rules.albums:
        album_id = plan.album.id
        assert album_id is not None
        rows[album_id]["rule_changes"] = len(plan.diffs)
        for warning in plan.warnings:
            if warning.severity == "error":
                add_reason(album_id, "auto.rules_error", message=warning.message)
        after = {track.id: track for track in plan.after}
        for track in by_album[album_id]:
            assert track.id is not None
            state = after[track.id]
            projected[track.id] = Track.model_validate(
                track, update={"current_tags": state.tags, "current_pictures": state.pictures}
            )
        ctx = replace(album_context(plan.album, by_album[album_id], book), tracks=plan.after, provider_name=provider.name)
        for warning in album_check_warnings(ctx, book, provider.id):
            if warning["severity"] == "error":
                add_reason(album_id, "auto.validation", message=warning["message"])
            elif warning["severity"] == "warning":
                warnings.append(warning["message"])
                rows[album_id]["reasons"].append(warning["message"])

    try:
        profile = _profile_of(session, conf["export_profile_id"])
        result.update(profile=profile.name, profile_id=profile.id)
        configs = profiles.load_configs(profile)
        dests = [d for d in profiles.DESTINATIONS if configs[d].enabled]
        if not dests:
            raise Stop(Msg("auto.no_dests", name=profile.name))
        preview = planner.make_plan(
            session, ws, settings, profile, dests, list(rows),
            projected_tracks=projected, projected_providers=assigned,
        )
        result["destinations"] = [preview.labels[d] for d in preview.destinations]
        result["warnings"] = preview.warnings
        for item in preview.items:
            row = rows[item.album_id]
            row["items"] += 1
            if item.path:
                row["outputs"].append({
                    "path": item.path, "destination": preview.labels[item.destination], "exists": item.exists,
                })
        for item in (*preview.items, *preview.covers, *preview.extras, *preview.manifests,
                     *preview.playlists, *preview.checksums, *preview.lrcs):
            reasons = rows[item.album_id]["reasons"]
            reasons.extend(error for error in item.errors if error not in reasons)
        warnings.extend(w for w in preview.warnings if w not in warnings)
        if blocker := _export_blocker(preview, warnings, conf["allow_warnings"]):
            blockers.append(blocker)
    except Stop as stop:
        blockers.append(stop.msg)
    except planner.PlanError as exc:
        blockers.append(Msg("auto.plan_invalid", error=error_msg(exc)))

    if blockers:
        return {**result, "reason": blockers[0]}
    if pending:
        return {**result, "status": "needs_check", "reason": Msg("auto.simulation_pending", n=pending)}
    return {**result, "status": "ready"}
