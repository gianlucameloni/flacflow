"""Pipeline orchestration: build album contexts from the DB, preview, apply (one changeset)."""

from __future__ import annotations

import hashlib
import json
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

from sqlmodel import Session, col, select

from ..db.models import Album, Track, Workspace
from ..i18n import LocalizedError, LocalizedLookupError, Msg, join
from . import normalization_state, overlay
from . import tags as T
from .findings import album_findings, dismissed_keys
from .findings import count_tiers as count_open_tiers
from .general import get_cover_min_side
from .paths import folder_name, logical_rel, split_zip_rel
from .providers import PipelineBook, detect, get_detect_params, load_book
from .quality import quality_warnings
from .rules import AlbumContext, RuleWarning, TrackState
from .rules.pipeline import RuleSpec, RuleTrace, changed_facets, diff_track, run_pipeline
from .summary import album_cover
from .tag_formats import get_date_precision
from .tag_schema import REVIEW_KEYS, get_schema
from .tiers import check_tier


class StalePreviewError(LocalizedError):
    pass


def track_state(t: Track) -> TrackState:
    rel = logical_rel(t.rel_path)  # a ZIP member is seen by the rules as inside a folder root
    parts = rel.rsplit("/", 1)
    folder = parts[0].rsplit("/", 1)[-1] if len(parts) > 1 else ""
    return TrackState(
        id=t.id,  # type: ignore[arg-type]
        filename=parts[-1],
        rel_path=rel,
        folder_name=folder,
        disc_folder=t.disc_folder,
        suggested_disc=t.suggested_disc,
        tags={k: list(v) for k, v in t.current_tags.items()},
        pictures=[dict(p) for p in t.current_pictures],
        sample_rate=t.sample_rate,
        bit_depth=t.bit_depth,
    )


def album_context(album: Album, tracks: list[Track], book: PipelineBook) -> AlbumContext:
    prov = book.providers.get(album.provider_id) if album.provider_id is not None else None
    return AlbumContext(
        album_id=album.id,  # type: ignore[arg-type]
        folder_rel=logical_rel(album.folder_rel),
        folder_name=folder_name(album.folder_rel),
        provider_name=prov.name if prov else None,
        tracks=[track_state(t) for t in tracks],
        zip_name=_zip_name(album.folder_rel),
    )


def effective_provider(
    album: Album, ctx: AlbumContext, book: PipelineBook, suggestion: int | None,
    choices: dict[int, int | None] | None = None,
) -> tuple[int | None, str]:
    """Resolve and set the profile seen by rules in every interactive preview."""
    pid, source = album.provider_id, "assigned"
    if choices and album.id in choices:
        pid, source = choices[album.id], "chosen"
    elif pid is None:
        pid, source = suggestion, "suggested"
    if pid is None or pid not in book.providers:
        ctx.provider_name = None
        return None, "none"
    ctx.provider_name = book.providers[pid].name
    return pid, source


def _zip_name(folder_rel: str) -> str | None:
    z = split_zip_rel(folder_rel)
    return z[0].rsplit("/", 1)[-1] if z else None


def tracks_by_album(session: Session, ws: Workspace, album_ids: list[int] | None = None) -> dict[int, list[Track]]:
    q = select(Track).where(Track.workspace_id == ws.id)
    if album_ids is not None:
        q = q.where(col(Track.album_id).in_(album_ids))
    out: dict[int, list[Track]] = {}
    for t in session.exec(q.order_by(col(Track.album_id), col(Track.position))).all():
        out.setdefault(t.album_id, []).append(t)
    return out


# ------------------------------------------------------------------ check-only (album badges)


def aggregate_warnings(warnings: list[RuleWarning]) -> list[dict[str, Any]]:
    """Group by (rule, message, severity) with a count (and the track-less ones count 1)."""
    agg: dict[tuple[str, str, str], int] = {}
    msgs: dict[tuple[str, str, str], Any] = {}
    extra: dict[tuple[str, str, str], dict[str, Any]] = {}
    for w in warnings:
        key = (w.rule, json.dumps(w.message, sort_keys=True, ensure_ascii=False), w.severity)
        agg[key] = agg.get(key, 0) + 1
        msgs[key] = w.message
        if w.data is not None:
            extra.setdefault(key, w.data)
    return [
        {
            "rule": k[0], "message": msgs[k], "severity": k[2], "count": c,
            "tier": check_tier({"message": msgs[k], "severity": k[2]}),
            **({"data": extra[k]} if k in extra else {}),
        }
        for k, c in agg.items()
    ]


def album_check_warnings(ctx: AlbumContext, book: PipelineBook, provider_id: int | None) -> list[dict[str, Any]]:
    res = run_pipeline(ctx, book.pipeline_for(provider_id), only_checks=True)
    return aggregate_warnings(res.warnings)


# ------------------------------------------------------------------ plan / apply


@dataclass
class AlbumPlan:
    album: Album
    provider_name: str | None
    rule_types: list[str]
    before: list[TrackState]
    after: list[TrackState]
    selected: set[int]
    warnings: list[RuleWarning]
    diffs: list[dict[str, Any]] = field(default_factory=list)
    # The pipeline uses the assigned provider, the suggestion if none is assigned, or an explicit user choice.
    provider_id: int | None = None
    provider_source: str = "none"  # assigned | suggested | chosen | none
    suggested_provider_id: int | None = None
    suggested_reason: Any = None
    rule_trace: list[RuleTrace] | None = None
    impact: dict[str, Any] = field(default_factory=dict)
    use_common: bool = True


@dataclass
class Plan:
    albums: list[AlbumPlan]
    token: str

    def track_count(self) -> int:
        return sum(len(a.diffs) for a in self.albums)


def _digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def make_plan(
    session: Session,
    ws: Workspace,
    album_ids: list[int] | None,
    track_ids: list[int] | None,
    providers: dict[int, int | None] | None = None,
    effective: bool = False,
    *,
    trace: bool = False,
    impact: bool = False,
    retain_metadata: bool = False,
) -> Plan:
    """Run each affected album's pipeline; keep only the changes of the selected tracks.

    ``effective`` (the preview / apply of the app) runs each album with its effective provider: the one the
    user picked in ``providers`` (album id -> provider id or None), else the assigned one, else the suggested
    one. Without it only the assigned provider counts (automatic mode)."""
    album_ids = album_ids or []
    track_ids = track_ids or []
    wanted_albums = set(album_ids)
    wanted_tracks = set(track_ids)
    if wanted_tracks:
        for t in session.exec(
            select(Track).where(Track.workspace_id == ws.id, col(Track.id).in_(wanted_tracks))
        ).all():
            wanted_albums.add(t.album_id)
    albums = list(
        session.exec(
            select(Album)
            .where(Album.workspace_id == ws.id, col(Album.id).in_(wanted_albums))
            .order_by(col(Album.position))
        ).all()
    )
    book = load_book(session)
    threshold, margin = get_detect_params(session)
    providers = providers or {}
    by_album = tracks_by_album(session, ws, [a.id for a in albums])  # type: ignore[misc]
    normalized = normalization_state.latest_edits(session, ws, albums) if impact else {}
    precision = get_date_precision(session) if impact else None
    plans: list[AlbumPlan] = []
    state: list[Any] = []
    for album in albums:
        tracks = by_album.get(album.id, [])  # type: ignore[arg-type]
        ctx = album_context(album, tracks, book)
        eff, source, sug, sug_reason = album.provider_id, ("assigned" if album.provider_id is not None else "none"), None, None
        if effective:
            det = detect(ctx, book, threshold, margin)
            sug, sug_reason = det.provider_id, det.reason or None
            eff, source = effective_provider(album, ctx, book, sug, providers)
        selected = {t.id for t in tracks if album.id in set(album_ids) or t.id in wanted_tracks}
        rules = book.pipeline_for(eff)
        res = run_pipeline(
            ctx, rules, trace_tracks=selected if trace else None,
            retain=REVIEW_KEYS if retain_metadata else frozenset(), protect_originals=ws.intl_import_status != "done",
        )
        warnings = [w for w in res.warnings if w.track_id is None or w.track_id in selected]
        before = {t.id: t for t in ctx.tracks}
        plan = AlbumPlan(
            album=album,
            provider_name=ctx.provider_name,
            rule_types=[r.type for r in rules if r.enabled],
            before=ctx.tracks,
            after=res.tracks,
            selected=selected,  # type: ignore[arg-type]
            warnings=warnings,
            provider_id=eff,
            use_common=book.uses_common(eff),
            provider_source=source,
            suggested_provider_id=sug,
            suggested_reason=sug_reason,
            rule_trace=res.rule_trace,
        )
        for after in res.tracks:
            if after.id in selected:
                prior = after.tags
                after.tags = overlay.align_alternatives(before[after.id].tags, prior)
                for key in T.INTL_KEYS:
                    if sum(bool(v.strip()) for v in T.get_values(prior, key)) > sum(
                        bool(v.strip()) for v in T.get_values(after.tags, key)
                    ):
                        warnings.append(RuleWarning(after.id, "intl", Msg("intl.detached", tag=key)))
                d = diff_track(before[after.id], after)
                if d is not None:
                    plan.diffs.append(d)
        if precision is not None:
            plan.impact = normalization_state.conflicts(album, plan.diffs, normalized, precision)
        plans.append(plan)
        state.append(
            [
                album.id,
                album.provider_id,
                album.normalization_draft if effective else None,
                eff,
                sorted(selected),  # type: ignore[type-var]
                [[t.id, t.tags, t.pictures] for t in ctx.tracks],
                [[r.type, r.params, r.enabled] for r in rules],
            ]
        )
    return Plan(plans, _digest([ws.intl_import_status, state]))


@overlay.locked
def apply_plan(
    session: Session, ws: Workspace, plan: Plan, label: str | None = None
) -> overlay.Changeset | None:
    changes: list[overlay.TrackChange] = []
    for ap in plan.albums:
        before = {t.id: t for t in ap.before}
        for after in ap.after:
            if after.id not in ap.selected:
                continue
            fb, fa = changed_facets(before[after.id], after)
            if fa:
                changes.append(overlay.TrackChange(after.id, fb, fa))
    if label is None:
        raw_names = sorted({ap.provider_name or "" for ap in plan.albums})  # "" = the common pipeline
        names = join([n or Msg("label.pipeline_common") for n in raw_names], sep=", ")
        label = (
            Msg("label.pipeline_albums", names=names, n=len(plan.albums))
            if len(plan.albums) > 1 else Msg("label.pipeline", names=names)
        )
    return overlay.record_changeset(session, ws, label, changes, kind="pipeline")


@overlay.locked
def apply_with_token(
    session: Session,
    ws: Workspace,
    album_ids: list[int] | None,
    track_ids: list[int] | None,
    token: str,
    providers: dict[int, int | None] | None = None,
) -> overlay.Changeset | None:
    """Apply the pipeline with the effective provider, and assign that provider to the albums that did not
    have it (the one the user saw in the dialog becomes the album's provider)."""
    plan = make_plan(session, ws, album_ids, track_ids, providers, effective=True)
    if plan.token != token:
        raise StalePreviewError(Msg("export.plan_changed"))
    cs = apply_plan(session, ws, plan)
    changed = False
    for ap in plan.albums:
        if ap.provider_id != ap.album.provider_id:
            ap.album.provider_id = ap.provider_id
            # a suggestion the user saw and applied is their choice now, not an automatic assignment
            ap.album.provider_reason = None
            session.add(ap.album)
            changed = True
    if changed:
        session.commit()
    return cs


def dry_run_rules(
    session: Session,
    ws: Workspace,
    album_id: int,
    rules: list[RuleSpec],
    provider_name: str | None = None,
) -> AlbumPlan:
    """Dry run of arbitrary rules on a whole album (nothing is stored)."""
    album = session.get(Album, album_id)
    if album is None or album.workspace_id != ws.id:
        raise LocalizedLookupError(Msg("album.not_found"))
    book = load_book(session)
    tracks = tracks_by_album(session, ws, [album_id]).get(album_id, [])
    ctx = album_context(album, tracks, book)
    if provider_name is not None:
        ctx.provider_name = provider_name
    res = run_pipeline(ctx, rules, protect_originals=ws.intl_import_status != "done")
    before = {t.id: t for t in ctx.tracks}
    plan = AlbumPlan(
        album, ctx.provider_name, [r.type for r in rules if r.enabled], ctx.tracks, res.tracks,
        {t.id for t in ctx.tracks}, res.warnings,
    )
    plan.provider_id = album.provider_id
    plan.provider_source = "assigned" if album.provider_id is not None else "none"
    for after in res.tracks:
        after.tags = overlay.align_alternatives(before[after.id].tags, after.tags)
        d = diff_track(before[after.id], after)
        if d is not None:
            plan.diffs.append(d)
    return plan


# ------------------------------------------------------------------ album extras (list/detail)


class AlbumRuleCache:
    """Bounded per-server cache of rule badges. Never reuse an edit or export plan."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: OrderedDict[bytes, tuple[bool, list[str]]] = OrderedDict()

    def get(self, key: bytes) -> tuple[bool, list[str]] | None:
        with self._lock:
            if key not in self._entries:
                return None
            self._entries.move_to_end(key)
            return self._entries[key]

    def put(self, key: bytes, pending: bool, filled: list[str]) -> None:
        with self._lock:
            self._entries[key] = pending, filled
            if len(self._entries) > 1024:
                self._entries.popitem(last=False)


def album_extras(
    session: Session, albums: list[Album], by_album: dict[int, list[Track]],
    cache: AlbumRuleCache | None = None,
) -> dict[int, dict[str, Any]]:
    """Provider assignment, suggestion and the findings (DESIGN 18.9) of each album."""
    book = load_book(session)
    threshold, margin = get_detect_params(session)
    min_side = get_cover_min_side(session)
    precision = get_date_precision(session)
    schema = get_schema(session)
    ws = session.get(Workspace, albums[0].workspace_id) if albums else None
    protect_originals = ws is not None and ws.intl_import_status != "done"
    out: dict[int, dict[str, Any]] = {}
    simulations = {}
    applied = normalization_state.applied_albums(session, ws) if ws else set()
    normalized = normalization_state.latest_edits(session, ws, albums) if ws else {}
    dismissed = dismissed_keys(session, [a.id for a in albums])  # type: ignore[misc]
    for a in albums:
        ctx = album_context(a, by_album.get(a.id, []), book)  # type: ignore[arg-type]
        det = detect(ctx, book, threshold, margin)
        sid, score = det.provider_id, det.score
        tracks = by_album.get(a.id, [])  # type: ignore[arg-type]
        findings = album_findings(
            a, tracks, album_cover(a, tracks), album_check_warnings(ctx, book, a.provider_id),
            quality_warnings(session, tracks, min_side), dismissed.get(a.id, set()),  # type: ignore[arg-type]
            precision, schema,
        )
        prov = book.providers.get(a.provider_id) if a.provider_id is not None else None
        eff, _ = effective_provider(a, ctx, book, sid)
        rules = book.pipeline_for(eff)
        missing = {f["key"].split(":")[1] for f in findings if not f["dismissed"] and f["key"].startswith("tag_missing:")}
        check_impact = a.normalization_draft or any(t.id in normalized for t in ctx.tracks)
        # Keep tag order. Rules see the entire context, including filenames and picture metadata.
        # Drafts and previous normalization edits require full diffs, not just the two badges.
        cache_key = None
        cached = None
        if cache is not None and not check_impact:
            inputs = (ctx, rules, protect_originals, sorted(missing))
            cache_key = hashlib.sha256(json.dumps(inputs, default=vars).encode()).digest()
            cached = cache.get(cache_key)
        diffs = []
        if cached is not None:
            pending, filled = cached
        else:
            full = run_pipeline(ctx, rules, protect_originals=protect_originals)
            before = {t.id: t for t in ctx.tracks}
            for t in full.tracks:
                if check_impact:
                    t.tags = overlay.align_alternatives(before[t.id].tags, t.tags)
                if (diff := diff_track(before[t.id], t)) is not None:
                    diffs.append(diff)
                    if not check_impact:
                        break
            if (a.normalization_draft or {}).get("include_rules"):
                simulated = full.tracks
                if a.normalization_draft["include_rules"] == "keep":
                    simulated = run_pipeline(ctx, rules, protect_originals=protect_originals, retain=REVIEW_KEYS).tracks
                    for t in simulated:
                        t.tags = overlay.align_alternatives(before[t.id].tags, t.tags)
                simulations[a.id] = (eff, normalization_state.project(tracks, simulated))
            pending = bool(diffs)
            filled = sorted(
                key for key in missing
                if pending and full.tracks and all(any(v.strip() for v in T.get_values(t.tags, key)) for t in full.tracks)
            )
            if cache is not None and cache_key is not None:
                cache.put(cache_key, pending, filled)
        out[a.id] = {  # type: ignore[index]
            "rules_fill": filled,
            "pipeline_pending": pending,
            "rules_use_common": book.uses_common(eff),
            **normalization_state.conflicts(a, diffs, normalized, precision),
            "provider_id": a.provider_id,
            "provider_name": prov.name if prov else None,
            "suggested_provider_id": sid,
            "suggested_provider_name": book.providers[sid].name if sid is not None else None,
            "suggestion_score": score,
            "suggestion_reason": det.reason or None,
            # DESIGN 14.10: why the provider was assigned by itself (None = chosen by the user)
            "provider_reason": a.provider_reason if a.provider_id is not None else None,
            "findings": findings,
            "tiers": count_open_tiers(findings),
        }
    statuses = normalization_state.statuses(session, albums, by_album, simulations, protect_originals)
    for aid, extra in out.items():
        extra["normalization_status"] = statuses.get(aid)
        extra["normalization_applied"] = aid in applied
    return out


def auto_assign_providers(session: Session, ws: Workspace) -> int:
    """DESIGN 14.10: give every album without a provider the one detected with certainty (score at
    the threshold and clear of the runner-up). The rest stays a suggestion. Returns how many."""
    book = load_book(session)
    threshold, margin = get_detect_params(session)
    albums = list(
        session.exec(select(Album).where(Album.workspace_id == ws.id, col(Album.provider_id).is_(None))).all()
    )
    by_album = tracks_by_album(session, ws, [a.id for a in albums])  # type: ignore[misc]
    n = 0
    for a in albums:
        tracks = by_album.get(a.id, [])  # type: ignore[arg-type]
        if not tracks:
            continue
        det = detect(album_context(a, tracks, book), book, threshold, margin)
        if det.auto and det.provider_id is not None:
            a.provider_id, a.provider_reason = det.provider_id, det.reason
            session.add(a)
            n += 1
    session.commit()
    return n
