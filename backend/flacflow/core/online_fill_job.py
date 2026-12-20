"""Bulk online fill (DESIGN 18.20): the guided fill of missing tags (``core.online_fill``) run over many albums.

A user-triggered background job of the same shape as the lyrics job: one thread, sequential (the sources are
throttled), cancellable, progress on the event bus. It WRITES NOTHING: it only collects, in memory, the proposals of
the albums whose match is confirmed (full confidence or a barcode hit); the others are listed as "needs a look" with
the reason. The results live as long as the workspace. Writing the ticked proposals is ``apply_edits`` (one
changeset for the whole batch, called by the route).
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from ..db.models import Album, Track
from ..i18n import LocalizedValueError, Msg
from ..settings import Settings
from . import general, metadata_review, overlay, tag_formats, tag_schema
from . import online_fill as of
from . import tags as T
from .album_context import album_in as _album_in
from .events import EventBus
from .online.identity import SOURCE_NAMES
from .tag_schema import Schema

# why an album needs a look instead of contributing proposals
NO_MATCH, LOW_CONFIDENCE, SOURCE_ERROR, NO_FIELDS = "no_match", "low_confidence", "source_error", "no_fields"


class OnlineFillJobError(LocalizedValueError):
    pass


class OnlineFillJobBusy(OnlineFillJobError):
    pass


def fillable_tags(schema: Schema, tags: list[str] | None) -> list[str]:
    """The tags the job looks for: the ones asked for (each must be fillable and in the schema) or all of them."""
    if tags is None:
        return [t for t in of.FILLABLE if of.offers(t, schema)]
    out: list[str] = []
    for raw in tags:
        up = raw.strip().upper()
        if not of.offers(up, schema):
            raise OnlineFillJobError(Msg("online_fill.tag_invalid", tag=raw))
        if up not in out:
            out.append(up)
    return out


def album_title(tracks: list[Track]) -> tuple[str, str]:
    def first(key: str) -> str:
        for t in tracks:
            v = T.get_first(t.current_tags, key)
            if v and v.strip():
                return v.strip()
        return ""

    return first("ALBUM"), first("ALBUMARTIST") or first("ARTIST")


@dataclass
class OnlineFillJob:
    settings: Settings
    engine: Engine
    bus: EventBus
    _thread: threading.Thread | None = None
    _cancel: threading.Event = field(default_factory=threading.Event)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _total: int = 0
    _done: int = 0
    _current: str = ""
    _tags: list[str] = field(default_factory=list)
    _items: list[dict[str, Any]] = field(default_factory=list)  # one per album looked at, in order
    _state: str = "idle"  # idle | running | done | cancelled | error
    _error: Any = None
    _last_emit: float = 0.0
    _generation: int = 0

    # -------------------------------------------------------------- queries

    def is_running(self) -> bool:
        return self._thread is not None

    def progress(self) -> dict[str, Any]:
        with self._lock:
            items = [dict(i) for i in self._items]
            return {
                "generation": self._generation, "state": self._state, "running": self.is_running(), "done": self._done, "total": self._total,
                "current": self._current, "tags": list(self._tags), "error": self._error,
                "summary": {
                    "matched": sum(1 for i in items if i["status"] == "matched"),
                    "needs_look": sum(1 for i in items if i["status"] == "needs_look"),
                    "proposals": sum(len(i["fields"]) for i in items),
                },
                "items": items,
            }

    # -------------------------------------------------------------- control

    def albums_to_look_at(self, ws_id: int, tags: list[str], album_ids: list[int] | None) -> list[int]:
        """The albums with at least one track lacking one of ``tags`` (blank counts), in list order."""
        with Session(self.engine) as s:
            q = select(Track.album_id, Track.current_tags).where(Track.workspace_id == ws_id)
            wanted = set(album_ids) if album_ids is not None else None
            todo: set[int] = set()
            for aid, current in s.exec(q).all():
                if (wanted is None or aid in wanted) and any(of.blank(current, t) for t in tags):
                    todo.add(aid)
            order = {a.id: a.position for a in s.exec(select(Album).where(Album.workspace_id == ws_id)).all()}
        return sorted(todo, key=lambda a: (order.get(a, 0), a))

    def start(self, ws_id: int, tags: list[str] | None, album_ids: list[int] | None) -> int:
        with Session(self.engine) as s:
            wanted = fillable_tags(tag_schema.get_schema(s), tags)
        ids = self.albums_to_look_at(ws_id, wanted, album_ids) if wanted else []
        if not ids:
            raise OnlineFillJobError(Msg("online_fill.job_none_matching"))
        with self._lock:
            if self._thread is not None:
                raise OnlineFillJobBusy(Msg("online_fill.job_busy"))
            self._generation = time.time_ns() // 1000
            self._cancel = threading.Event()
            self._total, self._done, self._current = len(ids), 0, ""
            self._tags, self._items, self._error, self._state = wanted, [], None, "running"
            self._thread = threading.Thread(
                target=self._run, args=(ids, wanted, self._cancel), name="online-fill", daemon=True
            )
            self._thread.start()
        self._emit(force=True)
        return len(ids)

    def cancel(self, wait: bool = False, discard: bool = False) -> bool:
        """Stop after the current album (what was collected stays, it is only proposals). ``discard`` (the
        workspace is going away) also forgets the results."""
        running = self.is_running()
        self._cancel.set()
        t = self._thread
        if wait and t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=30)
        if discard:
            self.reset()
        return running

    shutdown = cancel

    def reset(self) -> None:
        with self._lock:
            if self._thread is None:
                self._total = self._done = 0
                self._current, self._tags, self._items, self._error, self._state = "", [], [], None, "idle"

    def forget_applied(self, written: set[tuple[int, str]], revisions: dict[int, str]) -> None:
        """Drop the proposals that were written (``(album_id, TAG)``), so a second review does not offer them again."""
        with self._lock:
            for item in self._items:
                if item["album_id"] in revisions:
                    item["review_revision"] = revisions[item["album_id"]]
                item["fields"] = [f for f in item["fields"] if (item["album_id"], f["tag"]) not in written]

    # -------------------------------------------------------------- internals

    def _emit(self, force: bool = False) -> None:
        now = time.monotonic()
        if force or now - self._last_emit > 0.15:
            self._last_emit = now
            self.bus.publish("onlinefill.progress", self.progress())

    def _run(self, ids: list[int], tags: list[str], cancel: threading.Event) -> None:
        error: Any = None
        try:
            for aid in ids:
                if cancel.is_set():
                    break
                item = self._one(aid, tags)
                with self._lock:
                    if item is not None:
                        self._items.append(item)
                    self._done += 1
                self._emit()
        except Exception as exc:  # noqa: BLE001 - the job never dies silently
            error = Msg("error.exception", type=type(exc).__name__, error=str(exc))
        finally:
            with self._lock:
                self._error = error
                self._state = "error" if error else "cancelled" if cancel.is_set() else "done"
                self._current = ""
                self._thread = None
            self._emit(force=True)
            self.bus.publish("onlinefill.finished", self.progress())

    def _one(self, album_id: int, tags: list[str]) -> dict[str, Any] | None:
        with Session(self.engine) as s:
            tracks = list(s.exec(select(Track).where(Track.album_id == album_id).order_by(col(Track.position))).all())
            if not tracks:
                return None
            name, artist = album_title(tracks)
            album = s.get(Album, album_id)
            if album is None:
                return None
            snapshot = metadata_review.snapshot(s, album, tracks)
            album_in = _album_in(tracks, markets=general.edition_markets(s), duration_percent=general.duration_percent(s))
            tags_by_track = {t.id: t.current_tags for t in tracks}  # type: ignore[misc]
            schema = tag_schema.get_schema(s)
            precision = tag_formats.get_date_precision(s)
            token, _origin = general.discogs_token(s)
            itunes = general.itunes_metadata(s)
            picked = of.stored_release(s, album_id, itunes=itunes)
        with self._lock:
            self._current = f"{artist} - {name}".strip(" -")
        item: dict[str, Any] = {
            "album_id": album_id, "album": name, "artist": artist, "status": "needs_look", "reason": NO_MATCH,
            **snapshot, "release": None, "by_barcode": False, "fields": [], "errors": [],
        }
        try:
            res = of.lookup(
                album_in, tags_by_track, self.settings.version, schema, precision,
                token=token, release=picked, itunes=itunes,
            )
        except Exception as exc:  # noqa: BLE001 - one album never stops the job
            err = Msg("error.exception", type=type(exc).__name__, error=str(exc))
            item.update(reason=SOURCE_ERROR, errors=[{"source": "", "error": err}])
            return item
        item["errors"] = res["errors"]
        item["by_barcode"] = res["by_barcode"]
        cands = {r["id"]: r for r in res["release_candidates"]}
        chosen = cands.get(res["chosen"]) if res["chosen"] else None
        item["release"] = chosen
        if chosen is None:
            item["reason"] = SOURCE_ERROR if res["errors"] else NO_MATCH
        elif not res["confirmed"]:
            item["reason"] = LOW_CONFIDENCE
        else:
            fields = [f for f in res["fields"] if f["tag"] in tags]
            if fields:
                item.update(status="matched", reason=None, fields=fields)
            else:
                item["reason"] = NO_FIELDS
        return item


# ------------------------------------------------------------------ apply


def apply_edits(
    session: Session, ws_id: int, edits: list[dict[str, Any]]
) -> tuple[list[tuple[int, list[overlay.TagOp]]], list[str], int, set[tuple[int, str]]]:
    """Check the edits of a whole batch (the guards of the single-album apply) and turn them into overlay items:
    ``(items, source names, skipped, {(album_id, TAG)} written)``. Must run inside ``overlay.mutation``. A track that
    already has a value for the tag is skipped: the fill only fills what is missing."""
    schema = tag_schema.get_schema(session)
    precision = tag_formats.get_date_precision(session)
    ids = {tid for e in edits for tid in e["track_ids"]}
    tracks = (
        {t.id: t for t in session.exec(select(Track).where(Track.workspace_id == ws_id, col(Track.id).in_(ids))).all()}
        if ids
        else {}
    )
    items: list[tuple[int, list[overlay.TagOp]]] = []
    sources: list[str] = []
    written: set[tuple[int, str]] = set()
    skipped = 0
    for e in edits:
        tag, value = of.check_edit(e["tag"], e["value"], schema, precision)
        for tid in dict.fromkeys(e["track_ids"]):
            track = tracks.get(tid)
            if track is None or track.album_id != e["album_id"]:
                raise overlay.OverlayError(Msg("online_fill.track_not_in_album", id=tid))
            if not of.blank(track.current_tags, tag):
                skipped += 1
                continue
            key = T.find_key(track.current_tags, tag) or tag
            items.append((tid, [overlay.TagOp("set", key, [value])]))
            written.add((track.album_id, tag))
            name = SOURCE_NAMES.get(e.get("source") or "", "")
            if name and name not in sources:
                sources.append(name)
    return items, sources, skipped, written
