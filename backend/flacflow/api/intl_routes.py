"""International titles (DESIGN 18.10): look the English / Latin names up and store them as ``*_INTL`` tags."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from ..core import artist_credits as credits
from ..core import general, overlay
from ..core import intl_titles as it
from ..core import online_fill as of
from ..core import tags as T
from ..core.events import EventBus
from ..core.intl_compose import same
from ..core.jobslot import JOB_SLOT
from ..core.workspace import WorkspaceManager
from ..db.models import Track, Workspace
from ..i18n import Msg, fail
from ..settings import Settings
from .deps import get_bus, get_manager, get_session, get_settings_dep, require_workspace
from .edit_routes import _bad_request
from .routes import _get_album, _history_result

router = APIRouter(prefix="/api")


def _tracks(session: Session, album_id: int) -> list[Track]:
    return list(session.exec(select(Track).where(Track.album_id == album_id).order_by(col(Track.position))).all())


def _album_in(tracks: list[Track]) -> it.AlbumIn:
    def first(key: str) -> str:
        for t in tracks:
            v = T.get_first(t.current_tags, key)
            if v and v.strip():
                return v.strip()
        return ""

    artist = first("ARTIST")
    return it.AlbumIn(
        artist=artist or first("ALBUMARTIST"),
        albumartist=first("ALBUMARTIST") or artist,
        album=first("ALBUM"),
        date=first("DATE") or first("YEAR"),
        tracks=[
            it.TrackIn(
                t.id,  # type: ignore[arg-type]
                T.leading_int(T.get_first(t.current_tags, "DISCNUMBER")) or t.suggested_disc or 1,
                T.leading_int(T.get_first(t.current_tags, "TRACKNUMBER")),
                t.duration or None,
                T.get_first(t.current_tags, "TITLE") or "",
            )
            for t in tracks
        ],
    )


@router.get("/albums/{album_id}/intl-titles")
def lookup(
    album_id: int,
    q: str = "",
    release: str = "",
    ws: Workspace = Depends(require_workspace),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    """Look up international titles on MusicBrainz and, with a configured token, Discogs.

    ``q`` replaces the artist searched. ``release`` (``source:id``) switches and remembers the matched release.
    """
    album = _get_album(session, ws, album_id)
    tracks = _tracks(session, album.id)  # type: ignore[arg-type]
    itunes = general.itunes_metadata(session)
    picked = release.strip()
    picked = picked if of.valid_ref(picked, itunes=itunes) else ""
    ref = picked or of.stored_release(session, album.id, itunes=itunes) or ""  # type: ignore[arg-type]
    if not tracks:
        return {
            "release_candidates": [], "chosen": None, "fields": [], "artist_credits": [],
            "errors": [], "sources": {"discogs": "ok"},
        }
    token, _origin = general.discogs_token(session)
    tags_by_track = {t.id: t.current_tags for t in tracks if t.id is not None}
    result = it.search(
        _album_in(tracks),
        tags_by_track,
        settings.version,
        token=token,
        query=q.strip() or None,
        release=ref or None,
        preference=general.get_intl_preference(session),
        itunes=itunes,
    )
    if picked and result["chosen"] == picked:
        of.store_release(session, ws.id, album.id, picked, itunes=itunes)  # type: ignore[arg-type]
    return {**result, "artist_credits": credits.review_rows(tags_by_track)}


class Edit(BaseModel):
    tag: str = Field(description="ARTIST, ALBUMARTIST, ALBUM or TITLE (or the matching *_INTL name)")
    track_ids: list[int] = Field(min_length=1)
    value: str | list[str] = Field("", description="the international value(s); empty removes it")
    original: str | None = Field(None, description="ARTIST / ALBUMARTIST: only the value equal to this is set")
    credit_separators: list[int] | None = Field(None, description="Confirmed artist boundaries in the original credit")
    source: str | None = None


class ApplyRequest(BaseModel):
    edits: list[Edit] = Field(min_length=1)


def _base_tag(tag: str) -> str:
    up = tag.strip().upper()
    base = up[: -len(T.INTL_SUFFIX)] if up.endswith(T.INTL_SUFFIX) else up
    if base not in T.INTL_BASES:
        raise overlay.OverlayError(Msg("intl.tag_invalid", tag=tag))
    return base


def new_intl_values(
    orig: list[str], current: list[str], value: str | list[str], original: str | None, *, exact: bool = False,
) -> list[str]:
    """The ``*_INTL`` values of a track after an edit: value by value, in the order of the base tag.

    With ``original`` only the positions holding that value change (the others keep their international value,
    or the original as a placeholder); an empty value puts the original back. No international value left
    (everything equals the original, or nothing given) means the tag is removed: ``[]``.
    """
    want = [value] if isinstance(value, str) else list(value)
    want = [v.strip() for v in want]
    if original is None:
        return [v for v in want if v]
    out = [current[i] if i < len(current) and current[i].strip() else o for i, o in enumerate(orig)]
    new = want[0] if want else ""
    for i, o in enumerate(orig):
        if o == original or (not exact and same(o, original)):
            out[i] = new or o
    return [] if all(same(v, o) for v, o in zip(out, orig, strict=True)) else out


def _update_credit(
    edit: Edit, orig: list[str], layouts: dict[str, credits.Credit],
) -> str | list[str]:
    if edit.credit_separators is None:
        for original in list(layouts):
            if edit.original is None or same(edit.original, original):
                del layouts[original]
        return edit.value

    original = edit.original
    separators = edit.credit_separators
    values = edit.value if isinstance(edit.value, list) else [edit.value]
    if original is None or original not in orig:
        raise overlay.OverlayError(Msg("intl.credit_invalid"))
    parts = credits.choices(original)
    if not credits.valid_separators(parts, separators) or len(values) != len(separators) + 1:
        raise overlay.OverlayError(Msg("intl.credit_invalid"))

    if not separators:
        layouts.pop(original, None)
        return values[0]
    names = credits.divide(parts, separators)[::2]
    international = ["" if same(name, value) else value.strip() for name, value in zip(names, values, strict=True)]
    credit = credits.Credit(original, separators, international)
    layouts[original] = credit
    return credit.alternate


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
                working: dict[tuple[int, str], list[str]] = {}  # edits of one request build on each other
                sources: list[str] = []
                for e in body.edits:
                    base = _base_tag(e.tag)
                    key = base + T.INTL_SUFFIX
                    artist = base in T.INTL_ARTIST_BASES
                    if not artist and e.credit_separators is not None:
                        raise overlay.OverlayError(Msg("intl.credit_invalid"))
                    for tid in dict.fromkeys(e.track_ids):
                        track = mine.get(tid)
                        if track is None:
                            raise overlay.OverlayError(Msg("intl.track_not_in_album", id=tid))
                        orig = T.get_values(track.current_tags, base)
                        value = e.value
                        if artist:
                            layout_key = credits.layout_key(base)
                            layouts = credits.decode_layouts(
                                working.get((tid, layout_key), T.get_values(track.current_tags, layout_key))
                            )
                            value = _update_credit(e, orig, layouts)
                            working[(tid, layout_key)] = [c.serialized() for c in layouts.values()]
                        working[(tid, key)] = new_intl_values(
                            orig,
                            working.get((tid, key), T.get_values(track.current_tags, key)),
                            value, e.original, exact=e.credit_separators is not None,
                        )
                    if e.source and e.value:
                        name = it.SOURCE_NAMES.get(e.source, "")
                        if name and name not in sources:
                            sources.append(name)
                changes = overlay.tag_changes(session, ws, [
                    (tid, [overlay.TagOp("set", key, values) if values else overlay.TagOp("remove", key)])
                    for (tid, key), values in working.items()
                ])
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
