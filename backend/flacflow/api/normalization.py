"""Workspace-only normalization. Saved decisions have no authority as catalog offers."""
from __future__ import annotations

import json
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlmodel import Session

from ..core import metadata_review, online_fill, overlay, tag_formats, tag_schema
from ..core import tags as T
from ..db.models import Album, Track, Workspace
from ..i18n import Msg, fail
from . import intl_routes
from .deps import get_session, require_workspace
from .routes import _get_album

router = APIRouter(prefix="/api/albums/{album_id}/normalization")


class LocalEdit(BaseModel):
    tag: str
    value: str = Field(max_length=8192)
    track_ids: list[int] = Field(min_length=1)
    source: Literal["manual", "consensus"]


class Draft(BaseModel):
    revision: str
    version: str
    # The browser serializes only decisions. No provider payloads or image data.
    decisions: str | None = Field(default=None, max_length=2_000_000)


def version(album: Album) -> str:
    return metadata_review.digest(album.normalization_draft)


def guard(album: Album, expected: str) -> None:
    if expected != version(album):
        raise fail(409, "edition.preview_changed")


@router.get("")
def context(
    album_id: int, ws: Workspace = Depends(require_workspace), session: Session = Depends(get_session),
) -> dict[str, Any]:
    album = _get_album(session, ws, album_id)
    tracks = intl_routes._tracks(session, album_id)
    return {
        **metadata_review.snapshot(session, album, tracks),
        "version": version(album), "draft": album.normalization_draft,
        "schema": tag_schema.get_schema(session), "precision": tag_formats.get_date_precision(session),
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
            if metadata_review.snapshot(session, album, tracks)["review_revision"] != body.revision:
                raise fail(409, "edition.preview_changed")
            try:
                payload = json.loads(body.decisions)
                if not isinstance(payload, dict) or payload.get("format") != 1:
                    raise ValueError
            except (ValueError, RecursionError) as exc:
                raise fail(422, "edition.preview_changed") from exc
            album.normalization_draft = {"revision": body.revision, "decisions": body.decisions}
        else:
            album.normalization_draft = None
        session.add(album)
        session.commit()
        return {"version": version(album)}


def append_local(
    edits: list[LocalEdit], mine: dict[int, Track], schema: tag_schema.Schema, precision: str,
    ops: dict[int, list[overlay.TagOp]], seen: set[tuple[int, str]],
) -> None:
    for edit in edits:
        tag = edit.tag.upper()
        if not online_fill.in_schema(tag, schema) or tag in T.UNWRITTEN_KEYS or tag.endswith(("_INTL", "_ORIGINAL")):
            raise overlay.OverlayError(Msg("online_fill.tag_invalid", tag=tag))
        value = tag_formats.canonical(tag, edit.value, precision)
        if not value:
            raise overlay.OverlayError(Msg("online_fill.value_invalid", tag=tag, value=edit.value))
        if edit.source == "consensus":
            values = {v.strip() for tr in mine.values() for v in T.get_values(tr.current_tags, tag) if v.strip()}
            if values != {value}:
                raise fail(409, "edition.preview_changed")
        edit.value = value
        for tid in edit.track_ids:
            if tid not in mine or (tid, tag) in seen:
                raise fail(409, "edition.preview_changed")
            tags = mine[tid].current_tags
            if edit.source == "consensus" and not online_fill.blank(tags, tag):
                raise fail(409, "edition.preview_changed")
            seen.add((tid, tag))
            ops.setdefault(tid, []).append(overlay.TagOp("set", T.find_key(tags, tag) or tag, [value]))
