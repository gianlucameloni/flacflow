"""Overlay: current track state on top of immutable originals, with changesets + undo/redo.

A changeset is a list of per-track changes with before/after. The history is linear:
``Workspace.undo_cursor`` is the ``seq`` of the last applied changeset; creating a new
changeset after undo discards the redo tail. Nothing here touches the source files.
"""

from __future__ import annotations

import copy
import functools
import hashlib
import json
import re
import threading
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Literal

from sqlmodel import Session, col, delete, select

from ..db.models import AlbumRelease, Change, Changeset, ExportItem, ExportRun, Track, Workspace
from ..i18n import LocalizedValueError, Msg, join
from . import tags as T
from .artist_credits import realign as align_alternatives


class OverlayError(LocalizedValueError):
    pass


# ------------------------------------------------------------------ mutation lock
#
# Every operation that changes the overlay (tags, pictures, album grouping, history pointer,
# workspace close/cleanup) runs entirely under this ONE process-wide re-entrant lock:
# read state -> compute -> write -> commit. Without it two parallel edits read the same
# ``undo_cursor`` and produce duplicate ``seq`` values / a corrupt linear history.
MUTATION_LOCK = threading.RLock()
_local = threading.local()


@contextmanager
def mutation(session: Session | None = None) -> Iterator[None]:
    """Hold ``MUTATION_LOCK``. At the outermost level the session is expired so the workspace
    row (``undo_cursor``) and the tracks are re-read from the database inside the lock."""
    with MUTATION_LOCK:
        depth = getattr(_local, "depth", 0)
        if depth == 0 and session is not None:
            session.expire_all()
        _local.depth = depth + 1
        try:
            yield
        finally:
            _local.depth = depth


def locked(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Decorator for functions whose first argument is the ``Session``."""

    @functools.wraps(fn)
    def wrapper(session: Session, *args: Any, **kwargs: Any) -> Any:
        with mutation(session):
            return fn(session, *args, **kwargs)

    return wrapper


@dataclass
class TrackChange:
    track_id: int
    # facets: "tags" ({key: [values]}), "pictures" ([refs]) and/or "album"
    # ({"album_id": int, "position": int}: grouping corrections, DESIGN 3.2).
    # One row may also carry changed workspace edition exclusions ({member token: bool}).
    before: dict[str, Any]
    after: dict[str, Any]


@dataclass
class TagOp:
    op: Literal["set", "remove", "rename"]
    key: str
    values: list[str] | None = None
    new_key: str | None = None


# ------------------------------------------------------------------ pure helpers

_KEY_RE = re.compile(r"^[\x20-\x3c\x3e-\x7d]+$")


def validate_key(key: str) -> str:
    """Vorbis comment field names: printable ASCII 0x20-0x7D excluding '='. Returns the key."""
    if not key or not _KEY_RE.match(key):
        raise OverlayError(Msg("overlay.invalid_tag", key=repr(key)))
    return key


def track_digest(track: Track) -> str:
    """Digest of everything an export reads from a track's overlay: tags, pictures, grouping."""
    blob = json.dumps(
        [track.current_tags, track.current_pictures, track.album_id, track.position],
        sort_keys=True, default=str, ensure_ascii=False,
    )
    return hashlib.sha256(blob.encode()).hexdigest()


def apply_ops(tags: T.Tags, ops: list[TagOp]) -> T.Tags:
    out = copy.deepcopy(tags)
    explicit_intl: dict[str, list[str]] = {}
    for op in ops:
        if not op.key.strip():
            raise OverlayError(Msg("overlay.empty_key"))
        if op.op == "set":
            key = validate_key(op.key.strip())
            values = [v for v in (op.values or []) if v != ""]  # empty values never persist
            out = T.set_values(out, key, values)
            if key.upper().endswith(T.INTL_SUFFIX):
                explicit_intl[key.upper()] = values
        elif op.op == "remove":
            out = T.remove_key(out, op.key)
            explicit_intl.pop(op.key.strip().upper(), None)
        elif op.op == "rename":
            if not op.new_key or not op.new_key.strip():
                raise OverlayError(Msg("overlay.rename_needs_key"))
            out = T.rename_key(out, op.key, validate_key(op.new_key.strip()))
        else:  # pragma: no cover
            raise OverlayError(Msg("overlay.unknown_op", op=op.op))
    # Reconfirming an older credit can add the list even when the names are unchanged.
    confirmed = frozenset(op.key.upper() for op in ops if op.op == "set" and op.key.upper() in T.INTL_CREDIT_KEYS)
    aligned = align_alternatives(tags, out, confirmed=confirmed)
    # Keep explicitly submitted *_INTL values even when the base tag changes in the same operation.
    for key, values in explicit_intl.items():
        if values and T.get_values(aligned, key) != values:
            aligned = T.set_values(aligned, T.find_key(aligned, key) or key, values)
    return aligned


def tags_equal(a: T.Tags, b: T.Tags) -> bool:
    """Equal if same keys (exact spelling) with the same values; key order is ignored."""
    return {k: list(v) for k, v in a.items()} == {k: list(v) for k, v in b.items()}


def modified_keys(original: T.Tags, current: T.Tags) -> list[str]:
    """Keys (current spelling, or original when removed) whose value/spelling differs."""
    out: list[str] = []
    orig_by_fold = {k.casefold(): (k, v) for k, v in original.items()}
    cur_by_fold = {k.casefold(): (k, v) for k, v in current.items()}
    for fold, (k, v) in cur_by_fold.items():
        o = orig_by_fold.get(fold)
        if o is None or o[0] != k or list(o[1]) != list(v):
            out.append(k)
    for fold, (k, _) in orig_by_fold.items():
        if fold not in cur_by_fold:
            out.append(k)
    return out


# ------------------------------------------------------------------ history operations


def load_tracks(session: Session, ws: Workspace, track_ids: list[int]) -> list[Track]:
    ids = list(dict.fromkeys(track_ids))
    if not ids:
        return []
    rows = session.exec(
        select(Track).where(Track.workspace_id == ws.id, col(Track.id).in_(ids))
    ).all()
    by_id = {t.id: t for t in rows}
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise OverlayError(Msg("overlay.unknown_tracks", ids=str(missing)))
    return [by_id[i] for i in ids]


def _set_facets(track: Track, facets: dict[str, Any]) -> None:
    if "tags" in facets:
        track.current_tags = copy.deepcopy(facets["tags"])
    if "pictures" in facets:
        track.current_pictures = copy.deepcopy(facets["pictures"])
    if "album" in facets:
        track.album_id = int(facets["album"]["album_id"])
        track.position = int(facets["album"]["position"])


def _set_edition_exclusions(ws: Workspace, facets: dict[str, Any]) -> None:
    if "edition_exclusions" in facets:
        excluded = set(ws.version_review.get("excluded", []))
        for member, is_excluded in facets["edition_exclusions"].items():
            if is_excluded:
                excluded.add(member)
            else:
                excluded.discard(member)
        ws.version_review = {**ws.version_review, "excluded": sorted(excluded)}


def _restore_refs(session: Session, ws: Workspace, review: dict[str, Any] | None, side: str) -> None:
    for aid, pair in (review or {}).get("identities", {}).items():
        album_id = int(aid)
        row = session.exec(select(AlbumRelease).where(
            AlbumRelease.workspace_id == ws.id, AlbumRelease.album_id == album_id,
        )).first()
        ref = pair[side]
        if ref is None:
            if row is not None:
                session.delete(row)
        elif row is None:
            session.add(AlbumRelease(workspace_id=ws.id, album_id=album_id, release=ref))
        else:
            row.release = ref
            session.add(row)
    if (review or {}).get("identities"):
        session.flush()


def _grouping_changes(session: Session, ws: Workspace, changes: list[TrackChange]) -> dict[str, Any]:
    # The old mapping no longer describes the new membership or running order.
    touched = {f["album"]["album_id"] for c in changes for f in (c.before, c.after) if "album" in f}
    if not touched:
        return {}
    rows = session.exec(select(AlbumRelease).where(
        AlbumRelease.workspace_id == ws.id, col(AlbumRelease.album_id).in_(touched),
    ))
    return {str(r.album_id): {"before": r.release, "after": None} for r in rows}


@locked
def record_changeset(
    session: Session, ws: Workspace, label: Any, changes: list[TrackChange], kind: str = "edit",
    *, review: dict[str, Any] | None = None,
) -> Changeset | None:
    """Apply ``changes`` to the tracks and push them as a new changeset (discarding redo tail)."""
    if moved := _grouping_changes(session, ws, changes):
        review = {**(review or {}), "identities": moved}
    if not changes and not (review or {}).get("identities"):
        return None
    tracks = {t.id: t for t in load_tracks(session, ws, [c.track_id for c in changes])}
    # discard redo tail
    stale = session.exec(
        select(Changeset).where(Changeset.workspace_id == ws.id, Changeset.seq > ws.undo_cursor)
    ).all()
    if stale:
        stale_ids = [c.id for c in stale]
        session.exec(delete(Change).where(col(Change.changeset_id).in_(stale_ids)))  # type: ignore[call-overload]
        session.exec(delete(Changeset).where(col(Changeset.id).in_(stale_ids)))  # type: ignore[call-overload]
    cs = Changeset(workspace_id=ws.id, seq=ws.undo_cursor + 1, label=label, kind=kind, review=review)
    _restore_refs(session, ws, review, "after")
    session.add(cs)
    session.flush()
    for c in changes:
        if kind not in {"intl_import", "restore"} and "tags" in c.after and "tags" in c.before:
            c.after["tags"] = align_alternatives(c.before["tags"], c.after["tags"])
        session.add(Change(changeset_id=cs.id, track_id=c.track_id, before=c.before, after=c.after))
        _set_facets(tracks[c.track_id], c.after)
        _set_edition_exclusions(ws, c.after)
        session.add(tracks[c.track_id])
    ws.undo_cursor = cs.seq
    session.add(ws)
    session.commit()
    session.refresh(cs)
    return cs


def tag_changes(
    session: Session, ws: Workspace, items: list[tuple[int, list[TagOp]]]
) -> list[TrackChange]:
    """Per-track tag ops -> ``TrackChange`` list (only tracks whose tags actually change)."""
    per_track: dict[int, list[TagOp]] = {}
    for tid, ops in items:
        per_track.setdefault(tid, []).extend(ops)
    changes: list[TrackChange] = []
    for track in load_tracks(session, ws, list(per_track)):
        new = apply_ops(track.current_tags, per_track[track.id])  # type: ignore[index]
        if not tags_equal(new, track.current_tags):
            changes.append(
                TrackChange(
                    track.id,  # type: ignore[arg-type]
                    {"tags": copy.deepcopy(track.current_tags)},
                    {"tags": new},
                )
            )
    return changes


@locked
def edit_tracks(
    session: Session,
    ws: Workspace,
    items: list[tuple[int, list[TagOp]]],
    label: str | None = None,
) -> Changeset | None:
    """Apply per-track tag ops (``[(track_id, ops)]``) as ONE changeset.

    Returns None if nothing changed. A track listed twice has its ops applied in order.
    """
    if not items:
        raise OverlayError(Msg("overlay.no_ops"))
    all_ops = [op for _, ops in items for op in ops]
    if not all_ops:
        raise OverlayError(Msg("overlay.no_ops"))
    return record_changeset(session, ws, label or _label_for(all_ops), tag_changes(session, ws, items))


@locked
def edit_tags(
    session: Session,
    ws: Workspace,
    track_ids: list[int],
    ops: list[TagOp],
    label: str | None = None,
) -> Changeset | None:
    """Apply the same tag ops to several tracks as ONE changeset."""
    if not ops:
        raise OverlayError(Msg("overlay.no_ops"))
    return edit_tracks(session, ws, [(tid, ops) for tid in dict.fromkeys(track_ids)], label)


def _label_for(ops: list[TagOp]) -> Msg:
    parts: list[Msg] = []
    for op in ops:
        text = Msg(f"label.op_{op.op}", key=op.key)
        if text not in parts:
            parts.append(text)
    items = join(parts[:3])
    return Msg("label.ops_more", items=items) if len(parts) > 3 else items


@locked
def restore_original(
    session: Session, ws: Workspace, track_ids: list[int], label: str | None = None
) -> Changeset | None:
    """Restore tracks to their original tags+pictures, as an (undoable) changeset."""
    changes: list[TrackChange] = []
    for track in load_tracks(session, ws, track_ids):
        before: dict[str, Any] = {}
        after: dict[str, Any] = {}
        if not tags_equal(track.current_tags, track.original_tags):
            before["tags"] = copy.deepcopy(track.current_tags)
            after["tags"] = copy.deepcopy(track.original_tags)
        if track.current_pictures != track.original_pictures:
            before["pictures"] = copy.deepcopy(track.current_pictures)
            after["pictures"] = copy.deepcopy(track.original_pictures)
        if after:
            changes.append(TrackChange(track.id, before, after))  # type: ignore[arg-type]
    return record_changeset(session, ws, label or Msg("label.restore_original"), changes, kind="restore")


def _changeset_at(session: Session, ws: Workspace, seq: int) -> Changeset | None:
    return session.exec(
        select(Changeset).where(Changeset.workspace_id == ws.id, Changeset.seq == seq)
    ).first()


def can_undo(ws: Workspace) -> bool:
    return ws.undo_cursor > 0


def can_redo(session: Session, ws: Workspace) -> bool:
    return _changeset_at(session, ws, ws.undo_cursor + 1) is not None


def revision(cs: Changeset) -> str:
    """The sequence and SQLite rowid can both be reused after a branch or partial cleanup."""
    return f"{cs.workspace_id}:{cs.id}:{cs.created_at.isoformat(timespec='microseconds')}"


def navigated_tag(
    session: Session, ws: Workspace, revision_id: str | None, track: Track, key: str, expected: list[str]
) -> bool:
    """Accept only the exact tag transition of the Undo or Redo just queued by this tab."""
    if not revision_id:
        return False
    for seq in (ws.undo_cursor, ws.undo_cursor + 1):
        cs = _changeset_at(session, ws, seq)
        if cs is None or revision(cs) != revision_id:
            continue
        change = session.exec(select(Change).where(Change.changeset_id == cs.id, Change.track_id == track.id)).first()
        if change is None or "tags" not in change.before or "tags" not in change.after:
            return False
        start, end = (change.before, change.after) if seq == ws.undo_cursor else (change.after, change.before)
        return (T.get_values(start["tags"], key) == expected
                and T.get_values(end["tags"], key) == T.get_values(track.current_tags, key))
    return False


@locked
def undo(session: Session, ws: Workspace, expected_revision: str | None = None) -> Changeset | None:
    cs = _changeset_at(session, ws, ws.undo_cursor) if ws.undo_cursor > 0 else None
    if expected_revision is not None and (cs is None or revision(cs) != expected_revision):
        raise OverlayError(Msg("history.changed"))
    if cs is None:
        return None
    _apply(session, ws, cs, "before")
    ws.undo_cursor = cs.seq - 1
    session.add(ws)
    session.commit()
    return cs


@locked
def redo(session: Session, ws: Workspace, expected_revision: str | None = None) -> Changeset | None:
    cs = _changeset_at(session, ws, ws.undo_cursor + 1)
    if expected_revision is not None and (cs is None or revision(cs) != expected_revision):
        raise OverlayError(Msg("history.redo_changed"))
    if cs is None:
        return None
    _apply(session, ws, cs, "after")
    ws.undo_cursor = cs.seq
    session.add(ws)
    session.commit()
    return cs


@locked
def move_history(
    session: Session, ws: Workspace, cursor: int, head_revision: str, target: int
) -> Changeset:
    """Apply the consecutive steps to a historical cursor and commit them together."""
    entries = history(session, ws)
    if ws.undo_cursor != cursor or not entries or revision(entries[-1]) != head_revision:
        raise OverlayError(Msg("history.timeline_changed"))
    steps = [c for c in entries if min(target, cursor) < c.seq <= max(target, cursor)]
    if not steps or len(steps) != abs(target - cursor):
        raise OverlayError(Msg("history.timeline_changed"))
    backwards = target < cursor
    for cs in reversed(steps) if backwards else steps:
        _apply(session, ws, cs, "before" if backwards else "after")
    ws.undo_cursor = target
    session.add(ws)
    session.commit()
    return steps[0] if backwards else steps[-1]


def _apply(session: Session, ws: Workspace, cs: Changeset, side: Literal["before", "after"]) -> None:
    _restore_refs(session, ws, cs.review, side)
    changes = session.exec(select(Change).where(Change.changeset_id == cs.id)).all()
    tracks = {
        t.id: t
        for t in session.exec(
            select(Track).where(col(Track.id).in_([c.track_id for c in changes]))
        ).all()
    }
    for c in changes:
        t = tracks.get(c.track_id)
        if t is not None:
            facets = c.before if side == "before" else c.after
            _set_facets(t, facets)
            _set_edition_exclusions(ws, facets)
            session.add(t)


def history(session: Session, ws: Workspace) -> list[Changeset]:
    return list(
        session.exec(
            select(Changeset).where(Changeset.workspace_id == ws.id).order_by(col(Changeset.seq))
        ).all()
    )


def unexported_changes(session: Session, ws: Workspace, *, loaded: Iterable[Track] | None = None) -> dict[int, int]:
    """``{album id: tracks}`` with edits that no successful export carries (DESIGN 14.1).

    A track counts when its overlay (tags, pictures, grouping) differs from the state last
    exported with success (the newest ``verified`` item of the workspace's runs, or ``written``
    when verification was off), or, when it was never exported, when its tags or pictures differ
    from the originals. Undone changes do not count (the overlay already went back), and edits
    that were exported afterwards do not either: no timestamps are compared."""
    counts: dict[int, int] = {}
    for aid in unexported_track_albums(session, ws, loaded=loaded).values():
        counts[aid] = counts.get(aid, 0) + 1
    return counts


def unexported_track_albums(
    session: Session, ws: Workspace, track_ids: set[int] | None = None, *, loaded: Iterable[Track] | None = None,
) -> dict[int, int]:
    """Current album of each edited track, optionally limited to the tracks about to be forgotten."""
    tracks = select(Track).where(Track.workspace_id == ws.id)
    items = select(ExportItem).join(ExportRun).where(
        ExportRun.workspace_id == ws.id, ExportItem.kind == "track", col(ExportItem.track_digest).is_not(None),
    )
    if track_ids is not None:
        if not track_ids:
            return {}
        tracks = tracks.where(col(Track.id).in_(track_ids))
        items = items.where(col(ExportItem.track_id).in_(track_ids))
    exported: dict[int, str] = {}  # track id -> digest of the newest successful export
    for it in session.exec(items.order_by(col(ExportItem.id))).all():
        ok = it.status == "verified" or (it.status == "written" and not it.verify_enabled)
        if ok and it.track_id is not None:
            exported[it.track_id] = it.track_digest  # type: ignore[assignment]
    out: dict[int, int] = {}
    for t in loaded if loaded is not None else session.exec(tracks).all():
        if t.workspace_id != ws.id or (track_ids is not None and t.id not in track_ids):
            continue
        if t.id in exported:
            dirty = track_digest(t) != exported[t.id]
        else:
            dirty = t.current_tags != t.original_tags or t.current_pictures != t.original_pictures
        if dirty and t.id is not None:
            out[t.id] = t.album_id
    return out
