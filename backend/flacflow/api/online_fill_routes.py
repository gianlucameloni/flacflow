"""Online fill of missing tags (DESIGN 18.19): look the missing tags up (MusicBrainz and Discogs with a token)
and write the ticked values as ONE undoable changeset. Never overwrites a value; never runs by itself."""

from __future__ import annotations

from contextlib import nullcontext
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlmodel import Session

from ..core import album_credits, general, guided, overlay, tag_formats, tag_schema
from ..core import metadata_review as review
from ..core import online_fill as of
from ..core import tags as T
from ..core.album_context import album_in as _album_in
from ..core.events import EventBus
from ..core.jobslot import JOB_SLOT
from ..core.online import edition, http
from ..core.online.identity import SOURCE_NAMES
from ..core.workspace import WorkspaceManager
from ..db.models import Workspace
from ..i18n import Msg, fail
from ..settings import Settings
from .deps import get_bus, get_manager, get_session, get_settings_dep, require_workspace
from .edit_routes import _bad_request
from .intl_routes import _tracks
from .routes import _get_album, _history_result

router = APIRouter(prefix="/api")


@router.get("/albums/{album_id}/online-fill")
@router.post("/albums/{album_id}/online-fill")
def lookup(
    request: Request,
    album_id: int,
    q: str = "",
    release: str = "",
    include_rules: guided.RuleMode = False,
    selected_only: bool = False,
    store: str = "",
    mode: str = "fill",
    refresh: bool = False,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    """The matched release, the release candidates and the proposed fields (the server asks MusicBrainz and,
    with a token, Discogs). ``release`` (``source:id``) is the release the user picked: POST remembers it for the
    album (a workspace row, nothing is written to the files); without it the remembered one is used. ``mode=validate``
    also returns ``differs``: the present values that probably disagree with the confirmed release (warnings)."""
    album = _get_album(session, ws, album_id)
    tracks = _tracks(session, album.id)  # type: ignore[arg-type]
    base = guided.review(session, ws, album, tracks, include_rules)
    tracks, snapshot = base.tracks, base.snapshot
    itunes = general.itunes_metadata(session)
    picked = release.strip()
    picked = picked if of.valid_ref(picked, itunes=itunes) else ""
    ref = picked or (of.stored_release(session, album.id, itunes=itunes) if mode != "edition" else None) or None  # type: ignore[arg-type]
    if release == "none" or (selected_only and not picked):
        ref = None
    preferences = general.edition_markets(session)
    if not tracks:
        return {
            **snapshot, "edition_markets": preferences,
            "release_candidates": [], "chosen": None, "confirmed": False, "by_barcode": False, "barcode": None,
            "fields": [], "differs": [], "errors": [], "sources": {"discogs": "ok"}, "asked": [],
        }
    token, _origin = general.discogs_token(session)
    with http.refresh_catalogs() if refresh else nullcontext():
        result = of.lookup(
            _album_in(tracks, markets=preferences, duration_percent=general.duration_percent(session)),
            {t.id: t.current_tags for t in tracks},  # type: ignore[misc]
            settings.version,
            tag_schema.get_schema(session),
            tag_formats.get_date_precision(session),
            token=token,
            query=q.strip() or None,
            release=ref,
            validate=mode == "validate",
            edition=mode == "edition",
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
    if selected_only and mode == "validate":
        # Use the same boundary hints as reopening the wizard after a fill.
        by_id = {t.id: t for t in tracks}
        for field in result["fields"]:
            tag = field["tag"]
            if tag not in T.INTL_ARTIST_BASES or not field.get("name_class"):
                continue
            projected = []
            for tid in field["track_ids"]:
                track = by_id[tid]
                ops = album_credits.edition_ops(track.current_tags, tag, field["value"])
                if ops and of.blank(track.current_tags, tag):
                    projected.append(track.model_copy(update={"current_tags": overlay.apply_ops(track.current_tags, ops)}))
            field["credits"] = [c for c in album_credits.review(album_id, projected) if c["tag"] == tag]
    return {**result, **snapshot, "edition_markets": preferences}


@router.get("/albums/{album_id}/edition-evidence")
def edition_evidence(
    album_id: int,
    release: str,
    store: str = "",
    include_rules: guided.RuleMode = False,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    """Inspect one candidate without choosing or storing it."""
    album = _get_album(session, ws, album_id)
    tracks = _tracks(session, album_id)
    if include_rules:
        tracks = guided.review(session, ws, album, tracks, include_rules).tracks
    token, _origin = general.discogs_token(session)
    return edition.evidence(release, settings.version, token, itunes=general.itunes_metadata(session), storefront=store,
                            album=_album_in(tracks, markets=general.edition_markets(session),
                                            duration_percent=general.duration_percent(session)))


class Edit(BaseModel):
    tag: str
    value: str
    track_ids: list[int] = Field(min_length=1)
    source: str | None = None
    release: str | None = None
    proposal_id: str | None = None
    replace: bool = False  # a «looks different» row the user ticked: the present value is replaced
    expected: dict[int, list[str]] | None = None


class ApplyRequest(BaseModel):
    edits: list[Edit] = Field(min_length=1)
    release: str | None = None


@router.post("/albums/{album_id}/online-fill/apply")
def apply(
    album_id: int,
    body: ApplyRequest,
    request: Request,
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    """Write the ticked values: ONE undoable changeset. A track that already has a value for the tag is skipped
    (the online fill only fills what is missing) unless the edit says ``replace: true`` (a validate-mode row the
    user ticked): then the present value is replaced."""
    album = _get_album(session, ws, album_id)
    try:
        with JOB_SLOT:  # check-and-write is one step (see core/jobslot.py)
            if request.app.state.exporter.is_running():
                raise fail(409, "online_fill.export_running")
            with overlay.mutation(session):
                mine = {t.id: t for t in _tracks(session, album.id)}  # type: ignore[arg-type]
                if body.release is not None and body.release != of.stored_release(
                    session, album_id, itunes=general.itunes_metadata(session),
                ):
                    raise fail(409, "edition.preview_changed")
                schema = tag_schema.get_schema(session)
                precision = tag_formats.get_date_precision(session)
                items: list[tuple[int, list[overlay.TagOp]]] = []
                sources: list[str] = []
                skipped = 0
                for e in body.edits:
                    tag, value = of.check_edit(e.tag, e.value, schema, precision, e.replace, edition=body.release is not None)
                    wrote = False
                    for tid in dict.fromkeys(e.track_ids):
                        track = mine.get(tid)
                        if track is None:
                            raise overlay.OverlayError(Msg("online_fill.track_not_in_album", id=tid))
                        if body.release is not None and (e.expected or {}).get(tid) != T.get_values(track.current_tags, tag):
                            raise fail(409, "edition.preview_changed")
                        if not of.blank(track.current_tags, tag) and (not e.replace or T.get_values(track.current_tags, tag) == [value]):
                            skipped += 1
                            continue
                        key = T.find_key(track.current_tags, tag) or tag
                        items.append((tid, [overlay.TagOp("set", key, [value])]))
                        wrote = True
                    name = SOURCE_NAMES.get(e.source or "", "")
                    if wrote and name and name not in sources:
                        sources.append(name)
                changes = overlay.tag_changes(session, ws, items)
                n = sum(len(overlay.modified_keys(c.before["tags"], c.after["tags"])) for c in changes)
                source: Any = ", ".join(sources) if sources else Msg("online_fill.source_unknown")
                cs = overlay.record_changeset(
                    session, ws, Msg("cs.online_fill", source=source, n=n), changes, kind="bulk"
                )
    except HTTPException:
        raise
    except overlay.OverlayError as exc:
        raise _bad_request(exc) from exc
    return {**_history_result(cs, session, ws, bus, manager), "tags_written": n, "skipped": skipped}
