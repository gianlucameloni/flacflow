"""One album decision, including optional artwork and name variants, in one history step."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from ..core import (
    album_credits,
    cover_search,
    covers,
    general,
    genre_review,
    guided,
    library_browse,
    metadata_review,
    online_fill,
    overlay,
    tag_formats,
    tag_schema,
)
from ..core import tags as T
from ..core.events import EventBus
from ..core.jobslot import JOB_SLOT
from ..core.workspace import WorkspaceManager
from ..db.models import Changeset, Workspace
from ..i18n import Msg, detail, fail
from ..settings import Settings
from . import intl_routes, normalization
from .cover_search_routes import ApplyRequest as Artwork
from .cover_search_routes import selected_bytes
from .deps import get_bus, get_manager, get_session, get_settings_dep, require_workspace
from .edit_routes import _bad_request
from .online_fill_routes import Edit
from .routes import _get_album, _history_result

router = APIRouter(prefix="/api/albums/{album_id}/metadata-review")


class GenreSearch(genre_review.Search):
    include_rules: guided.RuleMode = False


@router.post("/genres")
def genres(
    album_id: int, body: GenreSearch, request: Request,
    ws: Workspace = Depends(require_workspace), session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    album = _get_album(session, ws, album_id)
    base = guided.review(session, ws, album, intl_routes._tracks(session, album_id), body.include_rules)
    subject = genre_review.subject(base.tracks)
    if (body.revision != base.snapshot["review_revision"] or not all(subject)
            or not online_fill.in_schema("GENRE", tag_schema.get_schema(session))):
        raise fail(409, "edition.preview_changed")
    token = general.discogs_token(session)[0] if "discogs" in body.providers else ""
    key = general.lastfm_credentials(session)[0][0] if "lastfm" in body.providers else ""
    spellings = library_browse.genre_spellings(session) if body.prefer_library else []
    result = genre_review.search(subject, body.providers, settings.version, token, key, spellings)
    request.app.state.review_offers.remember_genres(body.revision, [
        genre_review.Item(**{k: v for k, v in item.items() if k != "broad"}).key() for item in result["items"]
    ])
    return result


class Review(BaseModel):
    split_edition: normalization.EditionSplit | None = None
    genres: genre_review.Selection | None = None
    include_rules: guided.RuleMode = False
    revision: str
    draft_version: str | None = None
    local_edits: list[normalization.LocalEdit] = Field(default_factory=list)
    matrix: bool = False
    release: str | None = None
    save_identity: bool = False
    edits: list[Edit] = Field(default_factory=list)
    intl_edits: list[intl_routes.Edit] = Field(default_factory=list)
    credit_edits: list[album_credits.CreditEdit] = Field(default_factory=list)
    cover: Artwork | None = None


@router.get("/credits")
def credits(
    album_id: int,
    include_rules: guided.RuleMode = False,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Read the local album. No provider lookup or implicit confirmation."""
    album = _get_album(session, ws, album_id)
    tracks = intl_routes._tracks(session, album_id)
    base = guided.review(session, ws, album, tracks, include_rules)
    return {
        **base.snapshot,
        "credits": album_credits.review(album_id, base.tracks),
    }


def _changes(
    session: Session, input_base: guided.Base, body: Review, offers: metadata_review.Offers,
) -> list[overlay.TrackChange]:
    schema = tag_schema.get_schema(session)
    precision = tag_formats.get_date_precision(session)
    mine = {t.id: t for t in input_base.tracks if t.id is not None}
    ops: dict[int, list[overlay.TagOp]] = {}
    seen: set[tuple[int, str]] = set()
    filled_credits: set[tuple[int, str]] = set()
    for e in body.edits:
        if e.tag in ("ALBUM", "TITLE", "ARTIST") and online_fill.in_schema(e.tag, schema):
            tag, value = e.tag, e.value
        else:
            tag, value = online_fill.check_edit(
                e.tag, e.value, schema, precision, e.replace, edition=e.tag.upper() not in online_fill.REPLACEABLE,
            )
        ref = offers.verify(body.revision, metadata_review.edition_offer_key(e.model_dump(), e.replace))
        if tag not in online_fill.HINT_TAGS and ref != body.release:
            raise fail(409, "edition.preview_changed")
        e.release = ref
        for tid in dict.fromkeys(e.track_ids):
            t = mine.get(tid)
            if t is None or (tid, tag) in seen:
                raise fail(409, "edition.preview_changed")
            seen.add((tid, tag))
            if e.expected is not None and e.expected.get(tid) != T.get_values(t.current_tags, tag):
                raise fail(409, "edition.preview_changed")
            if not e.replace and not online_fill.blank(t.current_tags, tag):
                raise fail(409, "edition.preview_changed")
            if tag in T.INTL_ARTIST_BASES:
                if not e.replace:
                    filled_credits.add((tid, tag))
                artist_ops = album_credits.edition_ops(t.current_tags, tag, value)
                if artist_ops is None or len(T.get_values(t.current_tags, tag)) > 1:
                    raise fail(409, "artist_credit.changed")
                ops.setdefault(tid, []).extend(artist_ops)
            else:
                ops.setdefault(tid, []).append(overlay.TagOp("set", T.find_key(t.current_tags, tag) or tag, [value]))
    custom = general.edition_suffixes(session)
    if split := body.split_edition:
        hint = normalization._publication_review(
            list(mine.values()), schema, input_base.actual if body.include_rules else None,
            retain=body.include_rules == "keep", custom=custom,
        )["edition_split"]
        if hint != split.model_dump() or any(intl_routes._base_tag(e.tag) == "ALBUM" for e in body.intl_edits):
            raise fail(409, "edition.preview_changed")
        for tid, track in mine.items():
            for tag, value in (("ALBUM", split.album), ("EDITION", split.edition)):
                if (tid, tag) in seen:
                    raise fail(409, "edition.preview_changed")
                seen.add((tid, tag))
                ops.setdefault(tid, []).append(overlay.TagOp("set", T.find_key(track.current_tags, tag) or tag, [value]))
    normalization.append_local(
        body.local_edits, mine, schema, precision, ops, seen,
        before=input_base.actual if body.include_rules else None, retain=body.include_rules == "keep", custom=custom,
    )
    if body.genres:
        genre_review.append(body.genres, body.revision, offers, schema, mine, ops, seen)
    # An edited credit must still point at an actual person on the proposed base.
    projected = {
        tid: t.model_copy(update={"current_tags": overlay.apply_ops(t.current_tags, ops[tid])}) if tid in ops else t
        for tid, t in mine.items()
    }
    for edit in body.intl_edits:
        offers.verify_intl(body.revision, edit.model_dump(), body.release)
        base = intl_routes._base_tag(edit.tag)
        for tid in edit.track_ids:
            seen.add((tid, base))
            if tid not in projected:
                raise fail(409, "edition.preview_changed")
            if edit.original and edit.original not in T.get_values(projected[tid].current_tags, base):
                raise fail(409, "edition.preview_changed")
    for tid, edits in intl_routes._edit_ops(projected, body.intl_edits).items():
        ops.setdefault(tid, []).extend(edits)
    for credit in body.credit_edits:
        for index, proposal in enumerate(credit.variant_sources or []):
            if proposal:
                for tid in credit.track_ids:
                    credit._evidence[index] = offers.verify_variant(
                        body.revision, proposal, credit.tag, tid, credit.original, credit.names[index],
                        credit.international[index], body.release,
                    )
    # A verified fill supplies the missing original. edit_ops still checks its exact
    # value and index on the projected track. Replacements remain exclusive.
    for tid, edits in album_credits.edit_ops(projected, body.credit_edits, seen - filled_credits).items():
        ops.setdefault(tid, []).extend(edits)
    return guided.changes(input_base, ops)


def _merge_cover(changes: list[overlay.TrackChange], base: guided.Base, image_hash: str) -> None:
    by_track = {change.track_id: change for change in changes}
    for actual, track in zip(base.actual, base.tracks, strict=True):
        delta = covers._picture_change(track, "set_front", image_hash, T.FRONT_COVER, "")
        if delta is None:
            continue
        change = by_track.get(track.id)
        if change is None:
            change = overlay.TrackChange(track.id, {}, {})
            changes.append(change)
        if actual.current_pictures == delta.after["pictures"]:
            change.before.pop("pictures", None)
            change.after.pop("pictures", None)
        else:
            change.before["pictures"] = actual.current_pictures
            change.after["pictures"] = delta.after["pictures"]
    changes[:] = [c for c in changes if c.after]


@router.post("/apply")
def apply(
    album_id: int,
    body: Review,
    request: Request,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    album = _get_album(session, ws, album_id)
    offers = request.app.state.review_offers
    operation = metadata_review.digest([album_id, body.model_dump(mode="json")])
    try:
        # Only the current history head may be replayed.
        head = session.exec(select(Changeset).where(
            Changeset.workspace_id == ws.id, Changeset.seq == ws.undo_cursor,
        )).first()
        if head and head.review and head.review.get("operation") == operation:
            return {**_history_result(head, session, ws, bus, manager), "tags_written": head.review["tags_written"]}
        if body.release:
            offers.verify(body.revision, body.release)
        if body.cover:
            check = guided.review(session, ws, album, intl_routes._tracks(session, album_id), body.include_rules)
            if check.snapshot["review_revision"] != body.revision:
                raise fail(409, "edition.preview_changed")
        # No network access inside the mutation lock.
        data = selected_bytes(body.cover, request, ws.id, album_id, session, settings) if body.cover else None
        with JOB_SLOT, overlay.mutation(session):
            if request.app.state.exporter.is_running() or request.app.state.cleanup.is_running():
                raise fail(409, "online_fill.export_running")
            album = _get_album(session, ws, album_id)
            tracks = intl_routes._tracks(session, album_id)
            base = guided.review(session, ws, album, tracks, body.include_rules)
            state = base.snapshot
            if not tracks or body.revision != state["review_revision"]:
                raise fail(409, "edition.preview_changed")
            if body.draft_version is not None:
                normalization.guard(album, body.draft_version)
                album.normalization_draft = None
                session.add(album)
            saved = state["saved_release"]
            if body.release and not online_fill.valid_ref(body.release, itunes=general.itunes_metadata(session)):
                raise fail(422, "edition.invalid_release")
            if body.release and saved and saved != body.release and not body.save_identity:
                raise fail(409, "edition.preview_changed")
            changes = _changes(session, base, body, offers)
            count = sum(len(overlay.modified_keys(c.before["tags"], c.after["tags"])) for c in changes if "tags" in c.after)
            if data is not None:
                pic = covers.ingest_image(session, settings.pictures_dir, data, commit=False)
                _merge_cover(changes, base, pic.hash)
            decision = {
                "normalization": body.draft_version is not None,
                **({"include_rules": True, "rules_provider": base.provider, "rule_types": base.plan.rule_types}
                   if base.plan else {}),
                **({"split_edition": body.split_edition.model_dump()} if body.split_edition else {}),
                **({"genres": body.genres.model_dump()} if body.genres else {}),
                "local_edits": [e.model_dump() for e in body.local_edits],
                "album_id": album_id, "operation": operation, "tags_written": count,
                "identities": metadata_review.identities(album_id, saved, body.release) if body.save_identity else {},
                "reference": body.release, "cover_provider": body.cover.provider if body.cover else None,
                "edits": [e.model_dump(exclude_none=True, exclude={"expected"}) for e in body.edits],
                "intl_edits": [e.model_dump(exclude_none=True) for e in body.intl_edits],
                "credit_edits": [e.history() for e in body.credit_edits],
            }
            cs = overlay.record_changeset(
                session, ws, Msg("cs.metadata_review", album=album.folder_rel), changes, kind="bulk", review=decision,
            )
            if cs is None and body.draft_version is not None:
                # A choice can exactly undo a simulated effect. No empty undo step.
                session.commit()
    except cover_search.CoverSearchError as exc:
        raise HTTPException(exc.status, detail(exc)) from exc
    except covers.CoverError as exc:
        raise HTTPException(422, detail(exc)) from exc
    except overlay.OverlayError as exc:
        raise _bad_request(exc) from exc
    return {**_history_result(cs, session, ws, bus, manager), "tags_written": count}


@router.post("/preview")
def preview(
    album_id: int,
    body: Review,
    request: Request,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Project the draft, and show separately what running the effective rules would change."""
    from ..core.pipeline_service import album_context, effective_provider
    from ..core.providers import detect, get_detect_params, load_book
    from ..core.rules.pipeline import run_pipeline

    album = _get_album(session, ws, album_id)
    tracks = intl_routes._tracks(session, album_id)
    input_base = guided.review(session, ws, album, tracks, body.include_rules)
    if body.revision != input_base.snapshot["review_revision"]:
        raise fail(409, "edition.preview_changed")
    if body.draft_version is not None:
        normalization.guard(album, body.draft_version)
    try:
        changes = _changes(session, input_base, body, request.app.state.review_offers)
    except overlay.OverlayError as exc:
        raise _bad_request(exc) from exc
    edits = {c.track_id: overlay.align_alternatives(c.before["tags"], c.after["tags"]) for c in changes if "tags" in c.after}
    proposed = [t.model_copy(update={"current_tags": edits.get(t.id, t.current_tags)}) for t in tracks]
    if input_base.plan:
        # The rules column represents the intermediate stage. Never run rules over
        # manual overrides or over an explicitly accepted catalog offer.
        provider = input_base.provider
        by_id = {t.id: t.current_tags for t in input_base.tracks}
    else:
        book = load_book(session)
        ctx = album_context(album, proposed, book)
        suggestion = detect(ctx, book, *get_detect_params(session))
        pid, source = effective_provider(album, ctx, book, suggestion.provider_id)
        result = run_pipeline(
            ctx, book.pipeline_for(pid),
            protect_originals=ws.intl_import_status != "done",
        )
        provider = {"name": ctx.provider_name, "source": source, "use_common": book.uses_common(pid)}
        by_id = {t.id: overlay.align_alternatives(p.current_tags, t.tags)
                 for p, t in zip(proposed, result.tracks, strict=True)}
    if body.matrix:
        # Project the selected image hash only. Content verification and ingest happen at apply time.
        if body.cover and body.cover.sha256:
            _merge_cover(changes, input_base, body.cover.sha256)
        lossy = [t for t in tracks if t.lossy]
        return {
            "rules_provider": provider,
            "changed_tracks": len(changes),
            "picture_changes": sum("pictures" in c.after for c in changes),
            "tracks": [{
                "id": t.id,
                "before": T.writable(t.current_tags),
                "after": T.writable(p.current_tags),
                "rules": T.writable(by_id[t.id]),
            } for t, p in zip(tracks, proposed, strict=True)],
            "before": intl_routes._destinations(session, tracks, None, lossy)["destinations"],
            **intl_routes._destinations(session, proposed, None, lossy),
        }
    names = {e.tag.upper() for e in body.edits}
    if body.split_edition:
        names.update(("ALBUM", "EDITION"))
    if body.genres:
        names.add("GENRE")
    for e in body.intl_edits:
        base = intl_routes._base_tag(e.tag)
        names.update((base, base + T.INTL_SUFFIX, base + T.ORIGINAL_SUFFIX))
        if base in T.INTL_ARTIST_BASES:
            names.add(base + "S")
    for credit in body.credit_edits:
        base = credit.tag
        names.update((base, base + "S", base + T.INTL_SUFFIX, base + T.ORIGINAL_SUFFIX))
    rows = []
    for track, draft in zip(tracks, proposed, strict=True):
        if track.id not in edits:
            continue
        after = by_id[track.id]
        changed = overlay.modified_keys(track.current_tags, draft.current_tags)
        # A boundary confirmation is an effective change even if the primary text is identical.
        for base in T.INTL_ARTIST_BASES:
            if f"FLACFLOW_{base}_CREDIT_LAYOUT" in changed and base not in {k.upper() for k in changed}:
                changed.append(base)
        for key in changed:
            if key.upper() in T.UNWRITTEN_KEYS:
                continue
            names.add(key)
            rows.append({
                "track_id": track.id, "position": track.position, "tag": key,
                "before": T.get_values(track.current_tags, key), "draft": T.get_values(draft.current_tags, key),
                "rules": T.get_values(after, key),
            })
    projected = [t for t in proposed if t.id in edits]
    return {
        "rows": rows,
        "fronts": len({p["hash"] for t in tracks for p in t.current_pictures if p.get("type") == T.FRONT_COVER}),
        **intl_routes._destinations(session, projected, tuple(sorted(names)), [t for t in tracks if t.lossy]),
    }
