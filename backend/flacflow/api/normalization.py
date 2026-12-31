"""Workspace-only normalization. Saved decisions have no authority as catalog offers."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from PIL import Image
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from ..core import (
    album_credits,
    general,
    genre_review,
    guided,
    metadata_review,
    normalization_state,
    online_fill,
    overlay,
    publication,
    tag_formats,
    tag_schema,
)
from ..core import tags as T
from ..core.editions import EXTRA_LABELS, split_title
from ..core.export import profiles as export_profiles
from ..db.models import Album, ExportProfile, Track, Workspace
from ..i18n import Msg, fail
from ..settings import Settings
from . import intl_routes
from .deps import get_session, get_settings_dep, require_workspace
from .routes import _cover_source, _get_album

router = APIRouter(prefix="/api/albums/{album_id}/normalization")


class LocalEdit(BaseModel):
    tag: str
    value: str = Field(max_length=8192)
    track_ids: list[int] = Field(min_length=1)
    source: Literal["manual", "consensus", "alias"]


class Choice(BaseModel, extra="forbid"):
    value: str
    checked: bool
    manual: bool = False
    sourceId: str | None = None
    candidate: int | None = Field(default=None, ge=0)


class CoverChoice(BaseModel, extra="forbid"):
    candidate_id: str
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    provider: str


NameMode = Literal["pair", "style", "adopt", "fill"]


class EditionSplit(BaseModel, extra="forbid"):
    album: str
    edition: str


class Decisions(BaseModel, extra="forbid"):
    split_edition: EditionSplit | None = None
    genres: genre_review.Selection | None = None
    format: Literal[1]
    step: int = Field(ge=-1, le=5)
    local_confirmed: bool = False
    reference: str
    store: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    visited: list[int]
    choices: dict[str, Choice]
    credits: list[album_credits.CreditEdit]
    cover: CoverChoice | None = None
    reviewNames: bool = False
    mode: NameMode | None = None
    scope: dict[Literal["artist", "album", "title"], NameMode] = Field(default_factory=dict)
    swap_all: bool = False
    force_intl: bool = False
    sibling_lookup: bool = False
    decisions: dict[str, Literal["use", "keep"]] = Field(default_factory=dict)
    stale_confirmed: list[str] = Field(default_factory=list)


class Draft(BaseModel):
    include_rules: guided.RuleMode = False
    revision: str
    version: str
    # The browser serializes only decisions. No provider payloads or image data.
    decisions: str | None = Field(default=None, max_length=2_000_000)


def version(album: Album) -> str:
    return metadata_review.digest(album.normalization_draft)


def guard(album: Album, expected: str) -> None:
    if expected != version(album):
        raise fail(409, "edition.preview_changed")


def removed(track: Track) -> list[str]:
    return sorted({key.upper() for key in track.original_tags
                   if not online_fill.blank(track.original_tags, key) and online_fill.blank(track.current_tags, key)})


def _edition_hint(tracks: list[Track], custom: tuple[str, ...] = ()) -> str | None:
    titles = set()
    for track in tracks:
        values = T.get_values(track.current_tags, "ALBUM")
        if (len(values) != 1 or not online_fill.blank(track.current_tags, "EDITION")
                or "EDITION" in removed(track)):
            return None
        titles.add(values[0].strip())
    if len(titles) != 1:
        return None
    return split_title(titles.pop(), custom)[1] or None


def _publication_review(
    tracks: list[Track], schema: tag_schema.Schema, before: list[Track] | None = None, *, retain: bool = False,
    custom: tuple[str, ...] = (),
) -> dict:
    from ..core import store_hints

    hints = {}
    # Consult aliases from the active workspace before cleanup. Never restore
    # a canonical field or persist any of these copies as part of the rule plan.
    if before is not None:
        prior = {t.id: t.current_tags for t in before}
        keys = {key for group in (publication.ALIASES, publication.STORE_ALIASES)
                for aliases in group.values() for key in aliases}
        keys.add(store_hints.RELEASE_TAGS)
        evidence = []
        for track in tracks:
            row = dict(track.current_tags)
            for key in keys:
                if T.find_key(row, key) is None and (values := T.get_values(prior[track.id], key)):
                    row[key] = values
            evidence.append(track.model_copy(update={"current_tags": row}))
        tracks = evidence
    tags = [store_hints.local_tags(t) for t in tracks]
    title = _edition_hint(tracks, custom)
    allowed = set(tag_schema.whitelist_tags(schema))
    if retain:
        allowed.update(tag_schema.REVIEW_KEYS)
    hints.update(store_hints.recording_hints(tracks, allowed))
    for key in dict.fromkeys([*publication.ALIASES, *publication.STORE_ALIASES]):
        if key == "ISRC":
            continue
        aliases = (*publication.ALIASES.get(key, ()), *publication.STORE_ALIASES.get(key, ()))
        info = publication.evidence(tags, key, store=True)
        if key == "EDITION" and tracks and all(
            online_fill.blank(t.current_tags, key) and online_fill.blank(t.original_tags, key)
            for t in tracks
        ) and not any(not online_fill.blank(t.current_tags, key) for t in before or []):
            suggestion = store_hints.edition_hint(tags, info, title, custom)
            if suggestion:
                hints[key] = {**suggestion, "ids": [t.id for t in tracks], "editable": True}
                continue
        sources = info["sources"]
        has_alias = any(k in sources for k in aliases)
        if key == "BARCODE" and sources:
            status = tag_formats.barcode_status(sources)
            if status != "verified" or (has_alias and info["value"] and all(
                    not online_fill.blank(t.current_tags, key) for t in tracks)):
                hints[key] = {**info, "value": None, "ids": [], "barcode_status": status,
                              "conflict": status == "different"}
                continue
        if not has_alias:
            continue
        if key == "EDITION" and title and info["value"] and title.casefold() != info["value"].casefold():
            info["conflict"] = True
            sources["ALBUM"] = [title]
        missing = [t.id for t in tracks if online_fill.blank(t.current_tags, key)]
        if not missing and not info["conflict"]:
            continue
        if (key not in allowed or any(key in removed(t) for t in tracks)
                or info["conflict"] or not info["value"]):
            info["value"] = None
        hints[key] = {**info, "ids": missing}
    split = None
    # The coordinated edit is optional even when the ordinary edition hint is available.
    if (title and online_fill.in_schema("ALBUM", schema)
            and hints.get("EDITION", {}).get("value", title) == title
            and not any(not online_fill.blank(t.current_tags, "EDITION") for t in before or [])):
        raw = T.get_first(tracks[0].current_tags, "ALBUM") or ""
        base, _ = split_title(raw.strip(), custom)
        if not split_title(base, custom)[1]:
            split = {"album": base, "edition": title}
    return {"publication": hints, "edition_hint": None if "EDITION" in hints else title, "edition_split": split}


def _current_cover(
    session: Session, settings: Settings, album: Album, tracks: list[Track],
) -> dict[str, int] | None:
    try:
        path, pic = _cover_source(session, settings, album, tracks)
        if pic and pic.width and pic.height and pic.size:
            return {"width": pic.width, "height": pic.height, "size": pic.size}
        with Image.open(path) as image:
            return {"width": image.width, "height": image.height, "size": path.stat().st_size}
    except (HTTPException, OSError, Image.DecompressionBombError):
        # Missing or unreadable artwork must not block metadata review.
        return None


@router.get("")
def context(
    album_id: int, ws: Workspace = Depends(require_workspace), session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    album = _get_album(session, ws, album_id)
    tracks = intl_routes._tracks(session, album_id)
    snapshot = metadata_review.snapshot(session, album, tracks, draft=True)
    from .pipeline_routes import plan_album_view

    schema = tag_schema.get_schema(session)
    custom = general.edition_suffixes(session)

    def preview(base: guided.Base, *, retain: bool = False) -> dict[str, Any]:
        assert base.plan is not None
        return {
            "review_revision": base.snapshot["review_revision"],
            "decision_revision": base.snapshot["decision_revision"],
            "genre_subject": genre_review.subject(base.tracks),
            "plan": plan_album_view(session, base.plan), "provider": base.provider,
            **_publication_review(base.tracks, schema, base.actual, retain=retain, custom=custom),
            "tags": {t.id: T.writable(t.current_tags) for t in base.tracks},
            "removed": {t.id: removed(t) for t in base.tracks},
            **normalization_state.recovery(album, base.tracks, simulated=True),
        }

    rule_preview = None
    try:
        base = guided.review(session, ws, album, tracks, True, draft=True, trace=True, snapshot=snapshot)
    except HTTPException as exc:
        # A pending workspace edition decision prevents running rules, but must
        # not make the conventional review or an existing draft inaccessible.
        if exc.status_code != 409:
            raise
    else:
        assert base.plan is not None
        rule_preview = preview(base)
        lost = {entry["key"].upper() for diff in base.plan.diffs for entry in diff["tags"]
                if entry["kind"] == "removed"}
        risks = {name: sorted(lost.intersection(keys)) for name, keys in tag_schema.REVIEW_GROUPS.items()}
        if any(risks.values()) or (album.normalization_draft or {}).get("include_rules") == "keep":
            kept = guided.review(session, ws, album, tracks, "keep", draft=True, trace=True, snapshot=snapshot)
            rule_preview["risks"] = {k: v for k, v in risks.items() if v}
            rule_preview["retained"] = preview(kept, retain=True)
    if "legacy_decision_revision" in snapshot:
        snapshot["decision_revision"] = snapshot.pop("legacy_decision_revision")
    draft = album.normalization_draft
    destinations = [
        {
            "profile": profile.name,
            "format": dest,
            "label": export_profiles.dest_label(dest, cfg),
            "intl_titles": cfg.intl_titles,
            "artist_mode": cfg.artist_mode,
        }
        for profile in session.exec(select(ExportProfile).order_by(col(ExportProfile.id)))
        for dest, cfg in export_profiles.load_configs(profile).items()
        if cfg.enabled
    ]
    return {
        **_publication_review(tracks, schema, custom=custom),
        "edition_labels": [*EXTRA_LABELS, *custom],
        "current_cover": _current_cover(session, settings, album, tracks),
        "genre_subject": genre_review.subject(tracks),
        "rule_preview": rule_preview,
        "online_fillable": list(online_fill.FILLABLE),
        "intl_format": export_profiles.get_intl_format(session),
        "export_destinations": destinations,
        **normalization_state.recovery(album, tracks),
        **snapshot,
        "removed": {t.id: removed(t) for t in tracks},
        "version": version(album), "draft": {k: v for k, v in draft.items() if k not in {"fields", "simulation"}} if draft else None,
        "schema": schema, "precision": tag_formats.get_date_precision(session),
        "tags": {t.id: T.writable(t.current_tags) for t in tracks},
    }


@router.put("")
def save(
    album_id: int, body: Draft, ws: Workspace = Depends(require_workspace), session: Session = Depends(get_session),
) -> dict[str, str]:
    with overlay.mutation(session):
        album = _get_album(session, ws, album_id)
        guard(album, body.version)
        if body.decisions is not None:
            tracks = intl_routes._tracks(session, album_id)
            base = guided.review(session, ws, album, tracks, body.include_rules, draft=True)
            snapshot = base.snapshot
            if snapshot["review_revision"] != body.revision:
                raise fail(409, "edition.preview_changed")
            try:
                payload = Decisions.model_validate_json(body.decisions, strict=True)
                if payload.reference != "none" and not online_fill.valid_ref(payload.reference, itunes=True):
                    raise ValueError
            except (ValueError, RecursionError) as exc:
                raise fail(422, "edition.preview_changed") from exc
            album.normalization_draft = {
                "include_rules": body.include_rules,
                **({"simulation": {
                    "tracks": metadata_review.track_versions(base.tracks),
                    "fields": {str(t.id): normalization_state.field_versions(t) for t in base.tracks},
                }} if body.include_rules else {}),
                "tracks": metadata_review.track_versions(tracks),
                "fields": {str(t.id): normalization_state.field_versions(t) for t in tracks},
                "revision": body.revision, "decisions": body.decisions, "decision_revision": snapshot["decision_revision"],
            }
        else:
            album.normalization_draft = None
        session.add(album)
        session.commit()
        return {"version": version(album)}


def append_local(
    edits: list[LocalEdit], mine: dict[int, Track], schema: tag_schema.Schema, precision: str,
    ops: dict[int, list[overlay.TagOp]], seen: set[tuple[int, str]], *, before: list[Track] | None, retain: bool,
    custom: tuple[str, ...] = (),
) -> None:
    hints = (_publication_review(list(mine.values()), schema, before, retain=retain, custom=custom)["publication"]
             if any(edit.source == "alias" for edit in edits) else {})
    for edit in edits:
        tag = edit.tag.upper()
        alias = edit.source == "alias"
        if alias:
            key = f"ISRC:{edit.track_ids[0]}" if tag == "ISRC" and len(edit.track_ids) == 1 else tag
            hint = hints.get(key)
            if hint and hint.get("tag", tag) != tag:
                raise fail(409, "edition.preview_changed")
            if (not hint or edit.value != hint["value"] or sorted(edit.track_ids) != sorted(hint["ids"])):
                raise fail(409, "edition.preview_changed")
        if (not alias and tag != "EDITION" and not online_fill.in_schema(tag, schema)) or tag in T.UNWRITTEN_KEYS or tag.endswith(("_INTL", "_ORIGINAL")):
            raise overlay.OverlayError(Msg("online_fill.tag_invalid", tag=tag))
        value = tag_formats.canonical(tag, edit.value, precision)
        if not value:
            raise overlay.OverlayError(Msg("online_fill.value_invalid", tag=tag, value=edit.value))
        if edit.source == "consensus":
            groups = [[v.strip() for v in T.get_values(tr.current_tags, tag) if v.strip()] for tr in mine.values()]
            values = {v for group in groups for v in group}
            if (tag not in {"ALBUM", "ALBUMARTIST", "DATE", "LABEL", "BARCODE", "DISCTOTAL"}
                    or any(len(group) > 1 for group in groups) or len(values) != 1
                    or tag_formats.canonical(tag, next(iter(values)), precision) != value):
                raise fail(409, "edition.preview_changed")
        edit.value = value
        for tid in edit.track_ids:
            if tid not in mine or (tid, tag) in seen:
                raise fail(409, "edition.preview_changed")
            tags = mine[tid].current_tags
            if edit.source == "consensus" and (not online_fill.blank(tags, tag) or tag in removed(mine[tid])):
                raise fail(409, "edition.preview_changed")
            seen.add((tid, tag))
            ops.setdefault(tid, []).append(overlay.TagOp("set", T.find_key(tags, tag) or tag, [value]))
