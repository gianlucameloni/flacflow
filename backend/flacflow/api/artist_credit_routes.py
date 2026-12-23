"""Workspace review of ambiguous primary artist credits."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, StrictInt
from sqlmodel import Session, col, select

from ..core import artist_credits, overlay
from ..core import tags as T
from ..core.events import EventBus
from ..core.jobslot import JOB_SLOT
from ..core.workspace import WorkspaceManager
from ..db.models import Track, Workspace
from ..i18n import Msg, fail
from .deps import get_bus, get_manager, get_session, require_workspace
from .routes import _history_result

router = APIRouter(prefix="/api/workspace/artist-credits")


def _review(session: Session, ws: Workspace) -> tuple[set[int], dict[str, list[tuple[Track, str]]]]:
    multiple: set[int] = set()
    pending: dict[str, list[tuple[Track, str]]] = defaultdict(list)
    tracks = session.exec(select(Track).where(Track.workspace_id == ws.id).order_by(col(Track.id)))
    for track in tracks:
        for base in T.INTL_ARTIST_BASES:
            is_multiple, original = artist_credits.workspace_credit(track.current_tags, base)
            if is_multiple:
                multiple.add(track.album_id)
            if original is not None:
                pending[original].append((track, base))
    return multiple, pending


def _token(workspace_id: int | None, original: str, affected: list[tuple[Track, str]]) -> str:
    snapshot = [
        [track.id, track.album_id, base, *(
            T.get_values(track.current_tags, key)
            for key in (base, base + "S", base + T.INTL_SUFFIX, base + "S" + T.INTL_SUFFIX, artist_credits.layout_key(base))
        )]
        for track, base in affected
    ]
    return hashlib.sha256(json.dumps([workspace_id, original, snapshot]).encode()).hexdigest()


@router.get("")
def review(
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    multiple, pending = _review(session, ws)
    rows = []
    for original, affected in pending.items():
        tracks = {track.id: track for track, _base in affected}
        existing_lists = dict.fromkeys(
            (base + "S", tuple(values))
            for track, base in affected
            if (values := T.get_values(track.current_tags, base + "S"))
        )
        rows.append({
            "original": original,
            "parts": artist_credits.choices(original),
            "fields": sorted({base for _track, base in affected}),
            "tracks": [
                {"id": tid, "album_id": track.album_id,
                 "title": T.get_first(track.current_tags, "TITLE") or track.rel_path}
                for tid, track in tracks.items()
            ],
            "existing_lists": [{"field": field, "names": names} for field, names in existing_lists],
            "token": _token(ws.id, original, affected),
        })
    return {"workspace_id": ws.id, "multiple_album_ids": sorted(multiple), "pending": rows}


class CreditDecision(BaseModel):
    workspace_id: int
    original: str
    token: str
    separators: list[StrictInt]


@router.post("")
def confirm(
    body: CreditDecision,
    request: Request,
    session: Session = Depends(get_session),
    bus: EventBus = Depends(get_bus),
    manager: WorkspaceManager = Depends(get_manager),
) -> dict[str, Any]:
    with JOB_SLOT, overlay.mutation(session):
        state = request.app.state
        if state.exporter.is_running() or state.cleanup.is_running():
            raise fail(409, "artist_credit.busy")
        ws = manager.current(session)
        if ws is None or ws.status != "loaded" or ws.id != body.workspace_id:
            raise fail(409, "artist_credit.changed")
        _multiple, pending = _review(session, ws)
        affected = pending.get(body.original)
        if not affected or body.token != _token(ws.id, body.original, affected):
            raise fail(409, "artist_credit.changed")
        if not artist_credits.valid_separators(artist_credits.choices(body.original), body.separators):
            raise fail(422, "intl.credit_invalid")

        ops: dict[int, list[overlay.TagOp]] = defaultdict(list)
        for track, base in affected:
            assert track.id is not None
            tags = track.current_tags
            index = T.get_values(tags, base).index(body.original)
            values = T.get_values(tags, base + T.INTL_SUFFIX)
            international = values[index] if index < len(values) else ""
            credit = artist_credits.confirmed_credit(body.original, body.separators, international)
            key = artist_credits.layout_key(base)
            ops[track.id].append(overlay.TagOp("set", key, [*T.get_values(tags, key), credit.serialized()]))
        changes = overlay.tag_changes(session, ws, list(ops.items()))
        label = Msg("cs.artist_credit", name=body.original, n=len(changes))
        cs = overlay.record_changeset(session, ws, label, changes, kind="bulk")
    return {**_history_result(cs, session, ws, bus, manager), "tracks_changed": len(changes)}
