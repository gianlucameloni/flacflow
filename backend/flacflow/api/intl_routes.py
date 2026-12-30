"""International titles (DESIGN 18.10): look the English / Latin names up and store them as ``*_INTL`` tags."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import load_only
from sqlmodel import Session, col, select

from ..core import artist_credits as credits
from ..core import general, guided, lossy, overlay
from ..core import intl_titles as it
from ..core import metadata_review as review
from ..core import online_fill as of
from ..core import tags as T
from ..core.album_context import album_in as _album_in
from ..core.events import EventBus
from ..core.export import profiles, tag_preview
from ..core.intl_compose import OriginalTagConflict, same
from ..core.intl_style import same_spelling
from ..core.jobslot import JOB_SLOT
from ..core.workspace import WorkspaceManager
from ..db.models import EncoderProfile, ExportProfile, Track, Workspace
from ..i18n import Msg, error_msg, fail
from ..settings import Settings
from .deps import get_bus, get_manager, get_session, get_settings_dep, require_workspace
from .edit_routes import _bad_request
from .routes import _get_album, _history_result

router = APIRouter(prefix="/api")


def _tracks(session: Session, album_id: int) -> list[Track]:
    return list(session.exec(select(Track).where(Track.album_id == album_id).order_by(col(Track.position))).all())


@router.get("/albums/{album_id}/intl-titles")
@router.post("/albums/{album_id}/intl-titles")
def lookup(
    request: Request,
    album_id: int,
    q: str = "",
    release: str = "",
    include_rules: guided.RuleMode = False,
    selected_only: bool = False,
    store: str = "",
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    """Look up international titles on MusicBrainz and, with a configured token, Discogs.

    ``q`` replaces the artist searched. ``release`` (``source:id``) previews a release. POST also remembers a valid selection.
    """
    album = _get_album(session, ws, album_id)
    tracks = _tracks(session, album.id)  # type: ignore[arg-type]
    base = guided.review(session, ws, album, tracks, include_rules)
    tracks, snapshot = base.tracks, base.snapshot
    itunes = general.itunes_metadata(session)
    picked = release.strip()
    picked = picked if of.valid_ref(picked, itunes=itunes) else ""
    ref = picked or of.stored_release(session, album.id, itunes=itunes) or ""  # type: ignore[arg-type]
    if release == "none" or (selected_only and not picked):
        ref = None
    if not tracks:
        return {
            **snapshot,
            "release_candidates": [], "chosen": None, "fields": [], "artist_credits": [],
            "errors": [], "sources": {"discogs": "ok"},
        }
    token, _origin = general.discogs_token(session)
    tags_by_track = {t.id: t.current_tags for t in tracks if t.id is not None}
    result = it.search(
        _album_in(tracks, markets=general.edition_markets(session), duration_percent=general.duration_percent(session)),
        tags_by_track,
        settings.version,
        token=token,
        query=q.strip() or None,
        release=ref or None,
        preference=general.get_intl_preference(session),
        selected_only=selected_only,
        storefront=store,
        itunes=itunes,
    )
    if request.method == "POST" and not include_rules and picked and result["chosen"] == picked:
        # Legacy explicit POST. Current clients preview with GET and commit via metadata-review.
        with JOB_SLOT, overlay.mutation(session):
            if request.app.state.exporter.is_running() or snapshot != review.snapshot(session, album, _tracks(session, album_id)):
                raise fail(409, "edition.preview_changed")
            delta = review.identities(album_id, snapshot["saved_release"], picked)
            overlay.record_changeset(session, ws, Msg("cs.metadata_review", album=album.folder_rel), [], kind="bulk",
                                     review={"identities": delta})
            snapshot = review.snapshot(session, album, _tracks(session, album_id))
    request.app.state.review_offers.remember(snapshot["review_revision"], result)
    return {**result, **snapshot, "artist_credits": result.get("artist_credits", [])}


class Edit(BaseModel):
    tag: str = Field(description="ARTIST, ALBUMARTIST, ALBUM or TITLE (or the matching *_INTL name)")
    track_ids: list[int] = Field(min_length=1)
    value: str | list[str] = Field("", description="the international value(s); empty removes it")
    original: str | None = Field(None, description="ARTIST / ALBUMARTIST: only the value equal to this is set")
    credit_separators: list[int] | None = Field(None, description="Confirmed artist boundaries in the original credit")
    source: str | None = None
    evidence: dict[str, str | None] | None = None


class ApplyRequest(BaseModel):
    edits: list[Edit] = Field(min_length=1)


def _base_tag(tag: str) -> str:
    up = tag.strip().upper()
    base = up[: -len(T.INTL_SUFFIX)] if up.endswith(T.INTL_SUFFIX) else up
    if base not in T.INTL_BASES:
        raise overlay.OverlayError(Msg("intl.tag_invalid", tag=tag))
    return base


def new_intl_values(
    orig: list[str], current: list[str], value: str | list[str], original: str | None, *,
    exact: bool = False,
) -> list[str]:
    """The ``*_INTL`` values of a track after an edit: value by value, in the order of the base tag.

    With ``original`` only the positions holding that value change (the others keep their international value,
    or the original as a placeholder); an empty value puts the original back. No international value left
    (everything equals the original, or nothing given) means the tag is removed: ``[]``.
    """
    want = [value] if isinstance(value, str) else list(value)
    want = [v.strip() for v in want]
    if original is None:
        if not any(want):
            return []
        if orig and len(want) > len(orig):
            raise overlay.OverlayError(Msg("intl.credit_invalid"))
        return [v or (orig[i] if i < len(orig) else "") for i, v in enumerate(want)]
    if sum(o == original or (not exact and same(o, original)) for o in orig) > 1:
        raise overlay.OverlayError(Msg("intl.credit_invalid"))
    out = [current[i] if i < len(current) and current[i].strip() else o for i, o in enumerate(orig)]
    new = want[0] if want else ""
    for i, o in enumerate(orig):
        if o == original or (not exact and same(o, original)):
            out[i] = new or o
    return [] if all(same_spelling(v, o) for v, o in zip(out, orig, strict=True)) else out


def _update_credit(
    edit: Edit, orig: list[str], current: list[str], layouts: dict[str, credits.Credit],
) -> list[str]:
    if edit.credit_separators is None:
        translated = new_intl_values(orig, current, edit.value, edit.original)
        for i, original in enumerate(orig):
            layout = layouts.get(original)
            if layout is None or (edit.original is not None and not same(edit.original, original)):
                continue
            value = translated[i] if i < len(translated) else ""
            if not layout.matches(value):
                if layout.segments and len(layout.international) != len(layout.separators) + 1:
                    # An older whole-credit editor cannot infer an arbitrary join phrase.
                    layouts[original] = credits.manual(layout.parts, [""] * len(layout.international))
                else:
                    layouts[original] = credits.confirmed_credit(original, layout.separators, value)
        return translated

    original = edit.original
    separators = edit.credit_separators
    values = edit.value if isinstance(edit.value, list) else [edit.value]
    if original is None or original not in orig:
        raise overlay.OverlayError(Msg("intl.credit_invalid"))
    parts = credits.choices(original)
    if not credits.valid_separators(parts, separators) or len(values) != len(separators) + 1:
        raise overlay.OverlayError(Msg("intl.credit_invalid"))

    if not separators:
        if len(parts) > 1 or original in layouts:
            layouts[original] = credits.confirmed_credit(original, [], values[0])
        return new_intl_values(orig, current, values[0], original, exact=True)
    names = credits.divide(parts, separators)[::2]
    international = ["" if same_spelling(name, value) else value.strip() for name, value in zip(names, values, strict=True)]
    credit = credits.Credit(original, separators, international)
    layouts[original] = credit
    return new_intl_values(orig, current, credit.alternate, original, exact=True)


def _edit_ops(tracks: dict[int, Track], edits: list[Edit]) -> dict[int, list[overlay.TagOp]]:
    working: dict[tuple[int, str], list[str]] = {}  # edits of one request build on each other
    for edit in edits:
        base = _base_tag(edit.tag)
        key = base + T.INTL_SUFFIX
        artist = base in T.INTL_ARTIST_BASES
        if not artist and edit.credit_separators is not None:
            raise overlay.OverlayError(Msg("intl.credit_invalid"))
        for tid in dict.fromkeys(edit.track_ids):
            track = tracks.get(tid)
            if track is None:
                raise overlay.OverlayError(Msg("intl.track_not_in_album", id=tid))
            orig = T.get_values(track.current_tags, base)
            current = working.get((tid, key), T.get_values(track.current_tags, key))
            if artist:
                layout_key = credits.layout_key(base)
                layouts = credits.decode_layouts(
                    working.get((tid, layout_key), T.get_values(track.current_tags, layout_key))
                )
                working[(tid, key)] = _update_credit(edit, orig, current, layouts)
                working[(tid, layout_key)] = [c.serialized() for c in layouts.values()]
            else:
                working[(tid, key)] = new_intl_values(orig, current, edit.value, edit.original)
    ops: dict[int, list[overlay.TagOp]] = {}
    for (tid, key), values in working.items():
        ops.setdefault(tid, []).append(overlay.TagOp("set", key, values) if values else overlay.TagOp("remove", key))
    return ops


class ExportPreviewRequest(BaseModel):
    tag: Literal["ARTIST", "ALBUMARTIST", "ALBUM", "TITLE"]
    track_ids: list[int] = Field(min_length=1)
    edits: list[Edit] = Field(default_factory=list)


def _project_tags(
    tracks: list[Track], keys: tuple[str, ...] | None, dest: str, cfg: profiles.DestinationConfig, fmt: str,
    encoder: EncoderProfile | None,
) -> list[dict[str, Any]]:
    outputs: list[dict[str, Any]] = []
    for track in tracks:
        tags: T.Tags = {}
        error = None
        losses: list[str] = []
        if dest == "mp3" and encoder is None:
            error = Msg("plan.no_mp3_encoder")
        else:
            try:
                projected, pending, report = tag_preview.planned_tags(track, dest, cfg, fmt, encoder.id3_version if encoder else "2.4")
                losses = report.get("loss_codes", [])
                tags = T.writable(projected) if keys is None else {
                    key: values for key in keys if (values := T.get_values(projected, key))
                }
            except OriginalTagConflict as exc:
                error = error_msg(exc)
        group = None if keys is None else next((out for out in outputs if out["tags"] == tags and out["error"] == error
                      and out.get("loss_codes", []) == losses), None)
        if group is None:
            group = {"tags": tags, "error": error, "track_ids": []}
            if keys is None and not error:
                group["effects"] = tag_preview.tag_effects(track.current_tags, tags, cfg, fmt, pending)
            if losses:
                group["loss_codes"] = losses
            outputs.append(group)
        group["track_ids"].append(track.id)
    return outputs


@router.post("/albums/{album_id}/intl-titles/export-preview")
def export_preview(
    album_id: int,
    body: ExportPreviewRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Project one field through the saved profile destinations, including pending workspace edits."""
    _get_album(session, ws, album_id)
    tracks = {t.id: t for t in _tracks(session, album_id) if t.id is not None}
    try:
        for tid in body.track_ids:
            if tid not in tracks:
                raise overlay.OverlayError(Msg("intl.track_not_in_album", id=tid))
        ops = _edit_ops(tracks, body.edits)
    except overlay.OverlayError as exc:
        raise _bad_request(exc) from exc
    projected = [
        tracks[tid].model_copy(update={"current_tags": overlay.apply_ops(tracks[tid].current_tags, ops[tid])})
        if tid in ops else tracks[tid]
        for tid in dict.fromkeys(body.track_ids)
    ]
    lossy_tracks = [track for track in tracks.values() if track.lossy]
    keys = (body.tag, body.tag + T.ORIGINAL_SUFFIX, body.tag + T.INTL_SUFFIX)
    if body.tag in T.INTL_ARTIST_BASES:
        keys += (body.tag + "S", body.tag + "S" + T.INTL_SUFFIX)
    return _destinations(session, projected, keys, lossy_tracks)


class GridHintRequest(BaseModel):
    track_ids: list[int] = Field(min_length=1, max_length=128)


@router.post("/tracks/export-hints")
def grid_export_hints(
    body: GridHintRequest,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Project a bounded batch of workspace rows without returning titles, lyrics or other tag values."""
    tracks = list(session.exec(
        select(Track).where(Track.workspace_id == ws.id, col(Track.id).in_(body.track_ids))
        .options(load_only(col(Track.id), col(Track.current_tags), col(Track.lossy), col(Track.codec)))
    ))
    return _destinations(session, tracks, None, [t for t in tracks if t.lossy], hints_only=True)


def _destinations(
    session: Session, projected: list[Track], keys: tuple[str, ...] | None, lossy_tracks: list[Track],
    *, hints_only: bool = False,
) -> dict[str, Any]:
    fmt = profiles.get_intl_format(session)
    destinations: list[dict[str, Any]] = []
    for profile in session.exec(select(ExportProfile).order_by(col(ExportProfile.id))):
        for dest, cfg in profiles.load_configs(profile).items():
            if keys is None and not cfg.enabled:
                continue
            codec = cfg.codec if isinstance(cfg, profiles.OpusConfig) else None
            incompatible = {t.id for t in lossy_tracks if not lossy.destination_ok(t.codec, dest, codec)}
            # A grid can mix purchases of different formats. Keep the existing whole-album
            # compatibility rule for normalization previews.
            rows = projected
            if incompatible:
                rows = [t for t in projected if t.id not in incompatible] if hints_only else []
            encoder_id = cfg.encoder_profile_id if isinstance(cfg, profiles.Mp3Config) else None
            encoder = session.get(EncoderProfile, encoder_id) if encoder_id is not None else None
            outputs = _project_tags(rows, keys, dest, cfg, fmt, encoder)
            if hints_only:
                outputs = [{"track_ids": row["track_ids"], "effects": row.get("effects", {}), "error": row["error"]}
                           for row in outputs]
            destinations.append({
                "profile_id": profile.id,
                "profile": profile.name,
                "format": dest,
                "label": profiles.dest_label(dest, cfg),
                "enabled": cfg.enabled,
                "outputs": outputs,
            })
    return {"destinations": destinations}


@router.post("/albums/{album_id}/intl-titles/apply")
def apply(
    album_id: int,
    body: ApplyRequest,
    request: Request,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    """Write the chosen values as ``<TAG>_INTL`` tags: ONE undoable changeset (an empty value removes the tag)."""
    album = _get_album(session, ws, album_id)
    try:
        with JOB_SLOT:  # check-and-write is one step (see core/jobslot.py)
            if request.app.state.exporter.is_running():
                raise fail(409, "intl.export_running")
            with overlay.mutation(session):
                mine = {t.id: t for t in _tracks(session, album.id)}  # type: ignore[arg-type]
                changes = overlay.tag_changes(session, ws, list(_edit_ops(mine, body.edits).items()))
                sources = dict.fromkeys(
                    name for e in body.edits if e.source and e.value
                    and (name := it.SOURCE_NAMES.get(e.source))
                )
                n = 0
                for change in changes:
                    keys = overlay.modified_keys(change.before["tags"], change.after["tags"])
                    n += len({T.INTL_CREDIT_KEYS.get(k.upper(), k.upper()) for k in keys})
                source: Any = ", ".join(sources) if sources else Msg("intl.source_manual")
                cs = overlay.record_changeset(
                    session, ws, Msg("cs.intl_titles", source=source, n=n), changes, kind="bulk"
                )
    except HTTPException:
        raise
    except overlay.OverlayError as exc:
        raise _bad_request(exc) from exc
    return {**_history_result(cs, session, ws, bus, manager), "tags_written": n}
