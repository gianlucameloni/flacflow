"""Routes for providers, rules, pipeline tests and application, and previewing pipelines and templates."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import update
from sqlmodel import Session, col, select

from ..core import overlay, tag_formats, tag_schema, versions
from ..core import tags as T
from ..core import template as tpl
from ..core.events import EventBus
from ..core.intl_compose import IntlMode, export_tags, primary_tags
from ..core.jobslot import JOB_SLOT
from ..core.paths import folder_name
from ..core.pipeline_service import (
    AlbumPlan,
    Plan,
    StalePreviewError,
    album_context,
    apply_with_token,
    dry_run_rules,
    make_plan,
    tracks_by_album,
)
from ..core.providers import (
    COMMON,
    EMPTY_AUTO,
    EMPTY_HINTS,
    add_suggested_rules,
    combine,
    common_rules,
    detect,
    dismiss_rule_suggestion,
    get_detect_params,
    load_book,
    missing_suggested_rules,
    normalize_auto,
    normalize_hints,
    provider_evidence,
    provider_rules,
    resolve_params,
)
from ..core.rules import describe_rule_types, get_rule_type
from ..core.rules.pipeline import RuleSpec, format_validation_error
from ..core.tiers import check_tier
from ..core.workspace import WorkspaceManager
from ..db.models import Album, ExportProfile, Provider, Rule, Track, Workspace
from ..i18n import Msg, detail, error_msg, fail, join, validation_msg  # noqa: F401
from .deps import get_bus, get_manager, get_session, require_workspace

router = APIRouter(prefix="/api")


# ------------------------------------------------------------------ views


def rule_view(r: Rule) -> dict[str, Any]:
    return {
        "id": r.id,
        "provider_id": r.provider_id,
        "pipeline": r.pipeline,
        "position": r.position,
        "type": r.type,
        "params": r.params,
        "enabled": r.enabled,
    }


def _safe_hints(p: Provider) -> dict[str, Any]:
    try:
        return normalize_hints(p.hints)
    except ValueError:
        return dict(EMPTY_HINTS)


def _safe_auto(p: Provider) -> dict[str, Any]:
    try:
        return normalize_auto(p.auto)
    except ValueError:
        return dict(EMPTY_AUTO)


def provider_view(p: Provider, rules: list[Rule]) -> dict[str, Any]:
    return {
        "id": p.id,
        "name": p.name,
        "use_common": p.use_common,
        "hints": _safe_hints(p),
        "auto": _safe_auto(p),
        "position": p.position,
        "rules": [rule_view(r) for r in rules],
    }


def _validated_params(rule_type: str, params: dict[str, Any]) -> dict[str, Any]:
    rt = get_rule_type(rule_type)
    if rt is None:
        raise fail(422, "rule.unknown_type_named", type=rule_type)
    try:
        return rt.params_model(**params).model_dump()
    except Exception as exc:  # pydantic ValidationError
        from pydantic import ValidationError

        if isinstance(exc, ValidationError):
            raise HTTPException(422, detail(format_validation_error(exc))) from exc
        raise


def _provider(session: Session, provider_id: int) -> Provider:
    p = session.get(Provider, provider_id)
    if p is None:
        raise fail(404, "provider.not_found")
    return p


def _check_hints(hints: dict[str, Any]) -> dict[str, Any]:
    try:
        return normalize_hints(hints)
    except ValueError as exc:
        raise HTTPException(422, detail(Msg("pipeline.hints_error", error=error_msg(exc)))) from exc


# ------------------------------------------------------------------ registry


@router.get("/rule-types")
def rule_types() -> list[dict[str, Any]]:
    return describe_rule_types()


# ------------------------------------------------------------------ providers


@router.get("/providers")
def list_providers(session: Session = Depends(get_session)) -> dict[str, Any]:
    providers = session.exec(select(Provider).order_by(col(Provider.position), col(Provider.id))).all()
    rules = session.exec(select(Rule).order_by(col(Rule.position), col(Rule.id))).all()
    return {
        "providers": [
            provider_view(p, [r for r in rules if r.provider_id == p.id]) for p in providers
        ],
        "common": [rule_view(r) for r in rules if r.pipeline == COMMON],
        # DESIGN 17.5: rule types offered once to installations that predate them
        "rule_suggestion": missing_suggested_rules(session),
    }


@router.post("/pipeline/suggestion/add")
def add_rule_suggestion(session: Session = Depends(get_session)) -> list[dict[str, Any]]:
    """Add the suggested rules (sort_tags, compilation) to the Common pipeline."""
    return [rule_view(r) for r in add_suggested_rules(session)]


@router.post("/pipeline/suggestion/dismiss", status_code=204)
def dismiss_suggestion(session: Session = Depends(get_session)) -> None:
    dismiss_rule_suggestion(session)


class ProviderIn(BaseModel):
    name: str = Field(min_length=1)
    use_common: bool = True
    hints: dict[str, Any] | None = None


class ProviderPatch(BaseModel):
    name: str | None = None
    use_common: bool | None = None
    hints: dict[str, Any] | None = None
    auto: dict[str, Any] | None = None


def _unique_name(session: Session, name: str, exclude: int | None = None) -> None:
    other = session.exec(select(Provider).where(Provider.name == name)).first()
    if other is not None and other.id != exclude:
        raise fail(409, "provider.exists", name=name)


@router.post("/providers", status_code=201)
def create_provider(body: ProviderIn, session: Session = Depends(get_session)) -> dict[str, Any]:
    name = body.name.strip()
    if not name:
        raise fail(422, "common.name_required")
    _unique_name(session, name)
    last = session.exec(select(Provider).order_by(col(Provider.position).desc())).first()
    p = Provider(
        name=name,
        use_common=body.use_common,
        hints=_check_hints(body.hints or {}),
        position=(last.position + 1) if last else 0,
    )
    session.add(p)
    session.commit()
    session.refresh(p)
    return provider_view(p, [])


@router.patch("/providers/{provider_id}")
def patch_provider(
    provider_id: int, body: ProviderPatch, session: Session = Depends(get_session)
) -> dict[str, Any]:
    p = _provider(session, provider_id)
    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise fail(422, "common.name_required")
        _unique_name(session, name, p.id)
        p.name = name
    if body.use_common is not None:
        p.use_common = body.use_common
    if body.hints is not None:
        p.hints = _check_hints(body.hints)
    if body.auto is not None:
        try:
            auto = normalize_auto(body.auto)
        except ValueError as exc:
            raise HTTPException(422, detail(exc)) from exc
        pid = auto["export_profile_id"]
        if pid is not None and session.get(ExportProfile, pid) is None:
            raise fail(422, "provider.no_profile")
        p.auto = auto
    session.add(p)
    session.commit()
    return provider_view(p, provider_rules(session, provider_id))


@router.delete("/providers/{provider_id}", status_code=204)
def delete_provider(provider_id: int, session: Session = Depends(get_session)) -> None:
    p = _provider(session, provider_id)
    session.exec(update(Album).where(Album.provider_id == provider_id).values(provider_id=None))  # type: ignore[call-overload]
    for r in provider_rules(session, provider_id):
        session.delete(r)
    session.flush()
    session.delete(p)
    session.commit()


@router.post("/providers/{provider_id}/duplicate", status_code=201)
def duplicate_provider(provider_id: int, session: Session = Depends(get_session)) -> dict[str, Any]:
    src = _provider(session, provider_id)
    base = f"{src.name} (copia)"
    name, n = base, 2
    while session.exec(select(Provider).where(Provider.name == name)).first() is not None:
        name, n = f"{base} {n}", n + 1
    last = session.exec(select(Provider).order_by(col(Provider.position).desc())).first()
    dup = Provider(
        name=name,
        use_common=src.use_common,
        hints=dict(src.hints or {}),
        auto={**_safe_auto(src), "enabled": False},  # a copy never starts working by itself
        position=(last.position + 1) if last else 0,
    )
    session.add(dup)
    session.flush()
    copies = []
    for r in provider_rules(session, provider_id):
        c = Rule(
            provider_id=dup.id,
            pipeline="provider",
            position=r.position,
            type=r.type,
            params=dict(r.params),
            enabled=r.enabled,
        )
        session.add(c)
        copies.append(c)
    session.commit()
    return provider_view(dup, copies)


# ------------------------------------------------------------------ rules


class RuleIn(BaseModel):
    provider_id: int | None = Field(default=None, description="null = Common pipeline")
    type: str
    params: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class RulePatch(BaseModel):
    params: dict[str, Any] | None = None
    enabled: bool | None = None


class RuleOrder(BaseModel):
    provider_id: int | None = None
    ids: list[int]


@router.post("/rules", status_code=201)
def create_rule(body: RuleIn, session: Session = Depends(get_session)) -> dict[str, Any]:
    params = _validated_params(body.type, body.params)
    if body.provider_id is not None:
        _provider(session, body.provider_id)
        existing = provider_rules(session, body.provider_id)
    else:
        existing = common_rules(session)
    r = Rule(
        provider_id=body.provider_id,
        pipeline="provider" if body.provider_id is not None else COMMON,
        position=(existing[-1].position + 1) if existing else 0,
        type=body.type,
        params=params,
        enabled=body.enabled,
    )
    session.add(r)
    session.commit()
    session.refresh(r)
    return rule_view(r)


@router.put("/rules/order")
def reorder_rules(body: RuleOrder, session: Session = Depends(get_session)) -> list[dict[str, Any]]:
    existing = (
        provider_rules(session, body.provider_id)
        if body.provider_id is not None
        else common_rules(session)
    )
    if sorted(r.id for r in existing if r.id is not None) != sorted(body.ids):
        raise fail(422, "rule.order_mismatch")
    by_id = {r.id: r for r in existing}
    for pos, rid in enumerate(body.ids):
        by_id[rid].position = pos
        session.add(by_id[rid])
    session.commit()
    return [rule_view(by_id[i]) for i in body.ids]


@router.patch("/rules/{rule_id}")
def patch_rule(rule_id: int, body: RulePatch, session: Session = Depends(get_session)) -> dict[str, Any]:
    r = session.get(Rule, rule_id)
    if r is None:
        raise fail(404, "rule.not_found")
    if body.params is not None:
        r.params = _validated_params(r.type, body.params)
    if body.enabled is not None:
        r.enabled = body.enabled
    session.add(r)
    session.commit()
    return rule_view(r)


@router.delete("/rules/{rule_id}", status_code=204)
def delete_rule(rule_id: int, session: Session = Depends(get_session)) -> None:
    r = session.get(Rule, rule_id)
    if r is None:
        raise fail(404, "rule.not_found")
    session.delete(r)
    session.commit()


# ------------------------------------------------------------------ pipeline: test / preview / apply


class RuleSpecIn(BaseModel):
    type: str
    params: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class PipelineTestRequest(BaseModel):
    album_id: int
    rules: list[RuleSpecIn] | None = Field(default=None, description="ad hoc rules (e.g. one rule)")
    provider_id: int | None = Field(default=None, description="saved pipeline of this provider (+ Common)")
    common_only: bool = False


class PipelineRequest(BaseModel):
    album_ids: list[int] | None = None
    track_ids: list[int] | None = None
    # album id -> provider id (or null = none): the user's choice in the dialog; the others use their
    # effective provider (assigned, else suggested)
    providers: dict[int, int | None] | None = None


class PreviewRequest(PipelineRequest):
    trace: bool = False


class ApplyRequest(PipelineRequest):
    token: str


def _require_review(session: Session, ws: Workspace, body: PipelineRequest) -> None:
    selected = set(body.album_ids or [])
    if body.track_ids:
        selected.update(session.exec(select(Track.album_id).where(
            Track.workspace_id == ws.id, col(Track.id).in_(body.track_ids),
        )))
    try:
        versions.review(session, ws).require_ready(selected)
    except versions.VersionError as exc:
        raise HTTPException(409, detail(exc)) from exc


def _label(session: Session, album: Album, before: list[Any]) -> str:
    for t in before:
        v = T.get_first(t.tags, "ALBUM")
        if v:
            return v
    return folder_name(album.folder_rel)


def plan_album_view(session: Session, ap: AlbumPlan, only_selected: bool = True) -> dict[str, Any]:
    before = {t.id: t for t in ap.before}
    tracks = []
    for d in ap.diffs:
        b = before[d["track_id"]]
        tracks.append(
            {
                **d,
                "filename": b.filename,
                "rel_path": b.rel_path,
                "title": T.get_first(b.tags, "TITLE"),
                "tracknumber": T.get_first(b.tags, "TRACKNUMBER"),
            }
        )
    return {
        "album_id": ap.album.id,
        "album_name": _label(session, ap.album, ap.before),
        "folder_rel": ap.album.folder_rel,
        "provider_id": ap.provider_id,
        "provider_name": ap.provider_name,
        "provider_source": ap.provider_source,
        **ap.impact,
        "assigned_provider_id": ap.album.provider_id,
        "suggested_provider_id": ap.suggested_provider_id,
        "suggestion_reason": ap.suggested_reason,
        "rule_types": ap.rule_types,
        **({"rule_trace": ap.rule_trace} if ap.rule_trace is not None else {}),
        "track_count": len(ap.selected),
        "track_names": {t.id: t.filename for t in ap.before if t.id in ap.selected},
        "tracks": tracks,
        "warnings": [{**w.as_dict(), "tier": check_tier(w.as_dict())} for w in ap.warnings],
    }


def plan_view(session: Session, plan: Plan) -> dict[str, Any]:
    albums = [plan_album_view(session, ap) for ap in plan.albums]
    return {
        "token": plan.token,
        "albums": albums,
        "changed_tracks": sum(len(a["tracks"]) for a in albums),
        "warning_count": sum(len(a["warnings"]) for a in albums),
        "decision_count": sum(1 for a in albums for w in a["warnings"] if w["tier"] != "note"),
    }


@router.post("/pipeline/test")
def test_pipeline(
    body: PipelineTestRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    book = load_book(session)
    if body.rules is not None:
        precision = tag_formats.get_date_precision(session)
        schema = tag_schema.get_schema(session)
        rules = [RuleSpec(r.type, resolve_params(r.type, r.params, precision, schema), r.enabled) for r in body.rules]
    elif body.common_only:
        rules = list(book.common)
    elif body.provider_id is not None:
        _provider(session, body.provider_id)
        rules = book.pipeline_for(body.provider_id)
    else:
        raise fail(422, "pipeline.need_rules")
    prov_name = book.providers[body.provider_id].name if body.provider_id in book.providers else None
    try:
        ap = dry_run_rules(session, ws, body.album_id, rules, prov_name)
    except LookupError as exc:
        raise HTTPException(404, detail(exc)) from exc
    return plan_album_view(session, ap)


@router.post("/pipeline/preview")
def preview_pipeline(
    body: PreviewRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    if not body.album_ids and not body.track_ids:
        raise fail(422, "pipeline.need_ids")
    for pid in {p for p in (body.providers or {}).values() if p is not None}:
        _provider(session, pid)
    with overlay.mutation(session):
        _require_review(session, ws, body)
        return plan_view(
            session,
            make_plan(session, ws, body.album_ids, body.track_ids, body.providers, effective=True, trace=body.trace, impact=True),
        )


@router.post("/pipeline/apply")
def apply_pipeline(
    body: ApplyRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    from .routes import _history_result

    if not body.album_ids and not body.track_ids:
        raise fail(422, "pipeline.need_ids")
    try:
        with overlay.mutation(session):
            _require_review(session, ws, body)
            cs = apply_with_token(session, ws, body.album_ids, body.track_ids, body.token, body.providers)
    except StalePreviewError as exc:
        raise HTTPException(409, detail(exc)) from exc
    except overlay.OverlayError as exc:
        raise HTTPException(400, detail(exc)) from exc
    return _history_result(cs, session, ws, bus, manager)


# ------------------------------------------------------------------ provider assignment


class AssignRequest(BaseModel):
    album_ids: list[int] | None = Field(default=None, description="null = every album")
    provider_id: int | None = None
    use_suggestions: bool = False


@router.post("/albums/assign-provider")
def assign_provider(
    body: AssignRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
) -> dict[str, Any]:
    if body.provider_id is not None:
        _provider(session, body.provider_id)
    q = select(Album).where(Album.workspace_id == ws.id)
    if body.album_ids is not None:
        q = q.where(col(Album.id).in_(body.album_ids))
    albums = list(session.exec(q).all())
    book = load_book(session)
    threshold, margin = get_detect_params(session)
    by_album = tracks_by_album(session, ws, [a.id for a in albums])  # type: ignore[misc]
    changed = 0
    for a in albums:
        if body.use_suggestions:
            det = detect(album_context(a, by_album.get(a.id, []), book), book, threshold, margin)  # type: ignore[arg-type]
            if det.provider_id is None:
                continue
            if det.provider_id == a.provider_id:
                continue  # already there (maybe assigned by itself: keep its explanation)
            # the user accepted the suggestion: it is their choice now, not an automatic assignment
            new, reason = det.provider_id, None
        else:
            new, reason = body.provider_id, None
        if a.provider_id != new or a.provider_reason != reason:
            a.provider_id = new
            a.provider_reason = reason
            session.add(a)
            changed += 1
    session.commit()
    bus.publish("history.changed", {})
    return {"changed": changed}


class HintsTestRequest(BaseModel):
    hints: dict[str, Any] | None = Field(default=None, description="unsaved hints to try; null = the stored ones")


@router.post("/providers/{provider_id}/test-hints")
def test_hints(
    provider_id: int,
    body: HintsTestRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """DESIGN 14.10: what the provider's hints (stored or still being edited) would give on each
    album of the current workspace. Nothing is stored."""
    prov = _provider(session, provider_id)
    book = load_book(session)
    if body.hints is not None:
        trial = Provider(id=prov.id, name=prov.name, use_common=prov.use_common, hints=_check_hints(body.hints))
        book.providers[provider_id] = trial
    threshold, margin = get_detect_params(session)
    albums = list(
        session.exec(select(Album).where(Album.workspace_id == ws.id).order_by(col(Album.position))).all()
    )
    by_album = tracks_by_album(session, ws, [a.id for a in albums])  # type: ignore[misc]
    out = []
    for a in albums:
        tracks = by_album.get(a.id, [])  # type: ignore[arg-type]
        if not tracks:
            continue
        ctx = album_context(a, tracks, book)
        ev = provider_evidence(ctx, book.providers[provider_id], book.rules.get(provider_id, []))
        det = detect(ctx, book, threshold, margin)
        out.append({
            "album_id": a.id,
            "name": _label(session, a, ctx.tracks),
            "score": combine(ev),
            "reason": join([e.text for e in ev[:2]], sep=", ") if ev else None,
            "winner_id": det.provider_id,
            "winner_name": book.providers[det.provider_id].name if det.provider_id is not None else None,
            "assigned": det.auto and det.provider_id == provider_id,
            "verdict": (
                "auto" if det.auto and det.provider_id == provider_id
                else "suggested" if det.provider_id == provider_id
                else "other" if det.provider_id is not None else "none"
            ),
        })
    return {"threshold": threshold, "margin": margin, "albums": out}


# ------------------------------------------------------------------ template preview


class TemplatePreviewRequest(BaseModel):
    template: str
    track_ids: list[int] | None = None
    album_id: int | None = None
    limit: int = Field(default=20, ge=1, le=500)
    ext: str = "flac"
    intl_titles: IntlMode = "off"
    replacements: dict[str, str] | None = None


@router.post("/template/preview")
def template_preview(
    body: TemplatePreviewRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    try:
        tpl.parse(body.template)
    except tpl.TemplateError as exc:
        return {"ok": False, "error": {"message": exc.message, "position": exc.position}, "items": [], "warnings": []}
    q = select(Track).where(Track.workspace_id == ws.id)
    if body.track_ids:
        q = q.where(col(Track.id).in_(body.track_ids))
    elif body.album_id is not None:
        q = q.where(Track.album_id == body.album_id)
    tracks = list(session.exec(q.order_by(col(Track.album_id), col(Track.position)).limit(body.limit)).all())
    book = load_book(session)
    albums = {a.id: a for a in session.exec(select(Album).where(Album.workspace_id == ws.id)).all()}
    all_by_album = tracks_by_album(session, ws, sorted({t.album_id for t in tracks}))
    from ..core.export.profiles import get_intl_format, sanitize_config

    cfg = sanitize_config(session)
    intl_format = get_intl_format(session)
    if body.replacements is not None:
        cfg.replacements = dict(body.replacements)
    ext = body.ext.lstrip(".")
    multidisc: dict[int, bool] = {}
    items: list[dict[str, Any]] = []
    unknown_all: set[str] | None = None
    for t in tracks:
        album = albums[t.album_id]
        if t.album_id not in multidisc:
            multidisc[t.album_id] = tpl.album_is_multidisc(
                [(x.current_tags, x.suggested_disc) for x in all_by_album[t.album_id]]
            )
        prov = book.providers.get(album.provider_id) if album.provider_id is not None else None
        ctx = tpl.TemplateContext(
            tags=primary_tags(t.current_tags, body.intl_titles, intl_format),
            orig_tags=t.current_tags,
            multidisc=multidisc[t.album_id],
            ext=ext,
            provider=prov.name if prov else "",
            samplerate=t.sample_rate or None,
            bitdepth=t.bit_depth or None,
            suggested_disc=t.suggested_disc,
        )
        res = tpl.render_path(body.template, ctx, cfg, reserve_last=len(ext) + 1)
        segments = list(res.segments)
        if segments and ext:
            segments[-1] = f"{segments[-1]}.{ext}"
        items.append(
            {
                "track_id": t.id,
                "rel_path": t.rel_path,
                "path": "/".join(segments),
                "segments": segments,
                "empty_vars": res.empty_vars,
            }
        )
        u = set(res.unknown_vars)
        unknown_all = u if unknown_all is None else unknown_all & u
    warnings = [Msg("template.unknown_var", var=v) for v in sorted(unknown_all or [])]
    return {"ok": True, "error": None, "items": items, "warnings": warnings}


class TemplateIntlExampleRequest(BaseModel):
    template: str
    ext: str = "flac"
    intl_titles: IntlMode = "compose"


@router.post("/template/intl-example")
def template_intl_example(body: TemplateIntlExampleRequest, session: Session = Depends(get_session)) -> dict[str, Any]:
    from ..core.export.planner import render_output
    from ..core.export.profiles import get_intl_format, sanitize_config

    sample = {
        "ARTIST": ["雪"], "ALBUMARTIST": ["雪"], "ALBUM": ["夜"], "TITLE": ["風"],
        "ARTIST_INTL": ["Yuki"], "ALBUMARTIST_INTL": ["Yuki"], "ALBUM_INTL": ["Night"], "TITLE_INTL": ["Wind"],
        "TRACKNUMBER": ["1"], "TRACKTOTAL": ["8"], "DISCNUMBER": ["1"], "DISCTOTAL": ["1"],
        "DATE": ["2024"],
    }
    fmt = get_intl_format(session)
    primary = primary_tags(sample, body.intl_titles, fmt)
    written = export_tags(sample, body.intl_titles, fmt)
    keys = [key for key in written if key.split("_")[0] in T.INTL_BASES]
    path = None
    if tpl.validate(body.template) is None:
        ctx = tpl.TemplateContext(tags=primary, orig_tags=sample, ext=body.ext, samplerate=44100, bitdepth=16)
        rendered, errors, _warnings = render_output(body.template, ctx, sanitize_config(session), body.ext)
        if not errors:
            path = rendered
    return {"tags": {key: written[key] for key in keys}, "path": path}


# ------------------------------------------------------------------ one-click consistency fix


class UniformRequest(BaseModel):
    tag: str = Field(min_length=1)
    values: list[str] = Field(min_length=1)


@router.post("/albums/{album_id}/uniform-tag")
def uniform_tag(
    album_id: int,
    body: UniformRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    """«Uniforma a X»: overwrite ``tag`` on every track of the album, as ONE undoable changeset."""
    from .routes import _get_album, _history_result

    album = _get_album(session, ws, album_id)
    ids = [t.id for t in tracks_by_album(session, ws, [album.id]).get(album.id, [])]  # type: ignore[arg-type]
    if not ids:
        raise fail(404, "album.no_tracks_found")
    try:
        tag = overlay.validate_key(body.tag.strip())
        cs = overlay.edit_tags(
            session, ws, ids, [overlay.TagOp("set", tag, body.values)], Msg("label.unify_tag", tag=tag.upper(), values=", ".join(body.values))
        )
    except overlay.OverlayError as exc:
        raise HTTPException(400, detail(exc)) from exc
    return _history_result(cs, session, ws, bus, manager)


class DiscTotalRequest(BaseModel):
    total: int = Field(ge=1, le=99)


@router.post("/albums/{album_id}/set-disc-total")
def set_disc_total(
    album_id: int,
    body: DiscTotalRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    """«Set DISCTOTAL to n»: DISCTOTAL on every track of the album, TOTALDISCS where present and the total of an
    ``n/total`` DISCNUMBER, as ONE undoable changeset (DESIGN 18.8)."""
    from ..core.summary import disc_total_edits
    from .routes import _get_album, _history_result

    album = _get_album(session, ws, album_id)
    tracks = tracks_by_album(session, ws, [album.id]).get(album.id, [])  # type: ignore[arg-type]
    if not tracks:
        raise fail(404, "album.no_tracks_found")
    items = [
        (t.id, [overlay.TagOp("set", k, v) for k, v in disc_total_edits(t.current_tags, body.total).items()])
        for t in tracks
    ]
    try:
        cs = overlay.edit_tracks(session, ws, items, Msg("label.set_disc_total", total=body.total))  # type: ignore[arg-type]
    except overlay.OverlayError as exc:
        raise HTTPException(400, detail(exc)) from exc
    return _history_result(cs, session, ws, bus, manager)


class NormalizeFormatRequest(BaseModel):
    tag: str


@router.post("/albums/{album_id}/normalize-format")
def normalize_format(
    album_id: int,
    body: NormalizeFormatRequest,
    request: Request,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    """«Fix the format of TAG»: rewrite the malformed values of ``tag`` (core/tag_formats.py) on every track of the
    album, as ONE undoable changeset (DESIGN 18.17)."""
    from .routes import _get_album, _history_result

    tag = body.tag.strip().upper()
    if tag not in tag_formats.FORMATS:
        raise fail(400, "format.unknown_tag", tag=body.tag)
    album = _get_album(session, ws, album_id)
    tracks = tracks_by_album(session, ws, [album.id]).get(album.id, [])  # type: ignore[arg-type]
    if not tracks:
        raise fail(404, "album.no_tracks_found")
    precision = tag_formats.get_date_precision(session)
    try:
        with JOB_SLOT:  # check-and-write is one step (see core/jobslot.py)
            if request.app.state.exporter.is_running():
                raise fail(409, "format.export_running")
            items = [
                (t.id, [overlay.TagOp("set", k, v) for k, v in tag_formats.edits_for(t.current_tags, tag, precision).items()])
                for t in tracks
            ]
            items = [(tid, ops) for tid, ops in items if ops]
            if not items:
                raise fail(409, "format.nothing_to_fix", tag=tag)
            cs = overlay.edit_tracks(session, ws, items, Msg("label.normalize_format", tag=tag))  # type: ignore[arg-type]
    except overlay.OverlayError as exc:
        raise HTTPException(400, detail(exc)) from exc
    return _history_result(cs, session, ws, bus, manager)


# ------------------------------------------------------------------ regex tester (pattern builder)


class RegexTestRequest(BaseModel):
    pattern: str
    source: str = "filename"
    album_id: int | None = Field(default=None, description="null = the whole workspace")
    limit: int = Field(300, ge=1, le=2000)


def _short(exc: Exception) -> Msg:
    from pydantic import ValidationError

    return validation_msg(exc) if isinstance(exc, ValidationError) else error_msg(exc)


@router.post("/pipeline/test-regex")
def test_regex(
    body: RegexTestRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Apply a ``tag_from_path`` regex to the tracks (same matching code as the rule): per-file groups."""
    from ..core.pipeline_service import track_state
    from ..core.rules.tag_from_path import Params as FromPath
    from ..core.rules.tag_from_path import match_track, source_text

    try:
        params = FromPath(pattern=body.pattern, source=body.source)
    except ValueError as exc:
        return {"ok": False, "error": _short(exc), "matched": 0, "total": 0, "items": []}
    if body.album_id is not None:
        album = session.get(Album, body.album_id)
        if album is None or album.workspace_id != ws.id:
            raise fail(404, "album.not_found")
    by_album = tracks_by_album(session, ws, [body.album_id] if body.album_id is not None else None)
    states = [track_state(t) for ts in by_album.values() for t in ts]
    items: list[dict[str, Any]] = []
    matched = 0
    for st in states:
        groups = match_track(params, st)
        matched += groups is not None
        if len(items) < body.limit:
            items.append({"track_id": st.id, "text": source_text(st, params.source), "groups": groups})
    return {"ok": True, "error": None, "matched": matched, "total": len(states), "items": items}
