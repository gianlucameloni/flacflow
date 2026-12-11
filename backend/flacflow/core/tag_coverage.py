"""Library-level tag coverage (DESIGN 18.17): for each tag of the schema, how many albums carry it on every
track, on some tracks only, or on none. Read-only, computed on the current (overlay-aware) tags."""

from __future__ import annotations

from typing import Any

from sqlmodel import Session, col, select

from ..db.models import Track, Workspace
from . import online_fill, tag_schema
from . import tags as T


def has_value(tags: T.Tags, tag: str) -> bool:
    """A tag is present when it has at least one non-blank value (the test of the ``check_required`` rule)."""
    return any(v.strip() for v in T.get_values(tags, tag))


def coverage(session: Session, ws: Workspace) -> dict[str, Any]:
    schema = tag_schema.get_schema(session)
    levels = [(t, "required") for t in schema["required"]] + [(t, "recommended") for t in schema["recommended"]]
    # one pass over the tracks: per album, the number of tracks and, per tag, the number of tracks that have it
    totals: dict[int, int] = {}
    have: dict[int, dict[str, int]] = {}
    for album_id, current in session.exec(
        select(Track.album_id, Track.current_tags).where(Track.workspace_id == ws.id).order_by(col(Track.album_id))
    ).all():
        totals[album_id] = totals.get(album_id, 0) + 1
        counts = have.setdefault(album_id, {})
        for tag, _level in levels:
            if has_value(current, tag):
                counts[tag] = counts.get(tag, 0) + 1
    out = []
    for tag, level in levels:
        complete = 0
        partial: list[int] = []
        missing: list[int] = []
        for album_id, n in totals.items():
            k = have[album_id].get(tag, 0)
            if k == n:
                complete += 1
            elif k == 0:
                missing.append(album_id)
            else:
                partial.append(album_id)
        out.append(
            {
                "tag": tag,
                "level": level,
                "fillable": tag in online_fill.FILLABLE,  # the bulk online fill (DESIGN 18.20) can look it up
                "complete": complete,
                "partial": len(partial),
                "missing": len(missing),
                "album_ids_partial": sorted(partial),
                "album_ids_missing": sorted(missing),
            }
        )
    return {"albums_total": len(totals), "tags": out}
