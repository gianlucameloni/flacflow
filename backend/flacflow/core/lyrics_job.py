"""Fetch lyrics from LRCLIB for the tracks of the workspace (DESIGN 18.1).

A user-triggered background job, same shape as the analysis and the integrity check: one thread,
cancellable, SSE progress. It is NOT a pipeline rule (rules stay deterministic and offline). The
requests are sequential. Everything found is written at the end as ONE overlay changeset, so a
single Undo takes it all back.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from ..db.models import Track, Workspace
from ..i18n import LocalizedValueError, Msg
from ..settings import Settings
from . import overlay
from . import tags as T
from .events import EventBus
from .lyrics import Lyrics, fetch_lyrics
from .overlay import TagOp

Scope = Literal["all", "albums", "tracks"]


class LyricsError(LocalizedValueError):
    pass


class LyricsBusy(LyricsError):
    pass


def _empty_summary() -> dict[str, int]:
    return {"found": 0, "synced": 0, "instrumental": 0, "not_found": 0, "errors": 0, "skipped_existing": 0}


def has_lyrics(tags: T.Tags) -> bool:
    return any(v.strip() for key in ("LYRICS", "SYNCEDLYRICS") for v in T.get_values(tags, key))


@dataclass
class LyricsJob:
    settings: Settings
    engine: Engine
    bus: EventBus
    export_running: Callable[[], bool] = field(default=lambda: False)
    _thread: threading.Thread | None = None
    _cancel: threading.Event = field(default_factory=threading.Event)
    _discard: bool = False
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _total: int = 0
    _done: int = 0
    _current: str = ""
    _summary: dict[str, int] = field(default_factory=_empty_summary)
    _last: dict[str, Any] | None = None  # the finished job: summary, cancelled, changeset
    _last_emit: float = 0.0

    # -------------------------------------------------------------- queries

    def is_running(self) -> bool:
        return self._thread is not None

    def progress(self) -> dict[str, Any]:
        with self._lock:
            return {
                "running": self.is_running(), "done": self._done, "total": self._total,
                "current": self._current, "summary": dict(self._summary), "last": self._last,
            }

    # -------------------------------------------------------------- control

    def start(
        self, ws_id: int, scope: Scope, album_ids: list[int], track_ids: list[int], overwrite: bool
    ) -> int:
        """Start the job on the tracks of ``scope``; returns how many tracks it will look at."""
        with Session(self.engine) as s:
            q = select(Track).where(Track.workspace_id == ws_id)
            if scope == "albums":
                if not album_ids:
                    raise LyricsError(Msg("lyrics.none_given"))
                q = q.where(col(Track.album_id).in_(album_ids))
            elif scope == "tracks":
                if not track_ids:
                    raise LyricsError(Msg("lyrics.none_given"))
                q = q.where(col(Track.id).in_(track_ids))
            q = q.order_by(col(Track.album_id), col(Track.position))
            ids = [t.id for t in s.exec(q).all() if t.id is not None]
        if not ids:
            raise LyricsError(Msg("lyrics.none_matching"))
        with self._lock:
            if self._thread is not None:
                raise LyricsBusy(Msg("lyrics.busy"))
            self._cancel = threading.Event()
            self._discard = False
            self._total, self._done, self._current = len(ids), 0, ""
            self._summary = _empty_summary()
            self._last = None
            self._thread = threading.Thread(
                target=self._run, args=(ws_id, ids, overwrite, self._cancel), name="lyrics", daemon=True
            )
            self._thread.start()
        self.bus.publish("lyrics.started", {"total": len(ids)})
        self._emit(force=True)
        return len(ids)

    def cancel(self, wait: bool = False, discard: bool = False) -> bool:
        """Stop after the current request. What was found so far is still stored, unless the
        workspace is going away (``discard``)."""
        running = self.is_running()
        if discard:
            self._discard = True
        self._cancel.set()
        t = self._thread
        if wait and t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=15)
        return running

    shutdown = cancel

    # -------------------------------------------------------------- internals

    def _emit(self, force: bool = False) -> None:
        now = time.monotonic()
        if force or now - self._last_emit > 0.15:
            self._last_emit = now
            self.bus.publish("lyrics.progress", self.progress())

    def _run(self, ws_id: int, ids: list[int], overwrite: bool, cancel: threading.Event) -> None:
        results: dict[int, Lyrics] = {}
        summary = _empty_summary()
        changeset: int | None = None
        error: Any = None
        try:
            for tid in ids:
                if cancel.is_set():
                    break
                self._one(tid, overwrite, results, summary)
                with self._lock:
                    self._done += 1
                    self._summary = dict(summary)
                self._emit()
            if results and not self._discard:
                changeset = self._store(ws_id, results, overwrite, summary)
        except LyricsError as exc:
            error = exc.msg
        except Exception as exc:  # noqa: BLE001 - the job never dies silently
            error = Msg("error.exception", type=type(exc).__name__, error=str(exc))
        finally:
            with self._lock:
                self._summary = dict(summary)
                self._last = {
                    "summary": dict(summary), "cancelled": cancel.is_set(), "error": error,
                    "changeset": changeset,
                }
                self._current = ""
                self._thread = None
            self._emit(force=True)
            self.bus.publish("lyrics.finished", self.progress())

    def _one(self, tid: int, overwrite: bool, results: dict[int, Lyrics], summary: dict[str, int]) -> None:
        with Session(self.engine) as s:
            t = s.get(Track, tid)
            if t is None:
                return
            tags = t.current_tags
            artist = T.get_first(tags, "ARTIST") or T.get_first(tags, "ALBUMARTIST") or ""
            title = T.get_first(tags, "TITLE") or ""
            album = T.get_first(tags, "ALBUM") or ""
            duration = t.duration
            skip = has_lyrics(tags) and not overwrite
        with self._lock:
            self._current = f"{artist} - {title}".strip(" -")
        if skip:
            summary["skipped_existing"] += 1
            return
        res = fetch_lyrics(self.settings.lrclib_url, self.settings.version, artist, title, album, duration)
        if res.status == "found":
            summary["found"] += 1
            summary["synced"] += 1 if res.synced else 0
            results[tid] = res
        elif res.status == "instrumental":
            summary["instrumental"] += 1
        elif res.status == "not_found":
            summary["not_found"] += 1
        else:
            summary["errors"] += 1

    def _store(
        self, ws_id: int, results: dict[int, Lyrics], overwrite: bool, summary: dict[str, int]
    ) -> int | None:
        items: list[tuple[int, list[TagOp]]] = []
        for tid, res in results.items():
            ops = [TagOp("set", "LYRICS", [res.plain])]
            ops.append(TagOp("set", "SYNCEDLYRICS", [res.synced]) if res.synced else TagOp("remove", "SYNCEDLYRICS"))
            items.append((tid, ops))
        with overlay.MUTATION_LOCK, Session(self.engine) as s:
            ws = s.get(Workspace, ws_id)
            if ws is None or ws.status != "loaded":
                return None
            if self._discard:
                return None
            if self.export_running():
                raise LyricsError(Msg("lyrics.export_running"))
            if not overwrite:
                candidates = select(Track).where(Track.workspace_id == ws_id, col(Track.id).in_(results))
                current = {t.id for t in s.exec(candidates) if not has_lyrics(t.current_tags)}
                for tid, result in results.items():
                    if tid not in current:
                        summary["found"] -= 1
                        summary["synced"] -= int(bool(result.synced))
                        summary["skipped_existing"] += 1
                items = [(tid, ops) for tid, ops in items if tid in current]
                if not items:
                    return None
            changes = overlay.tag_changes(s, ws, items)
            cs = overlay.record_changeset(s, ws, Msg("cs.lyrics", n=len(items)), changes, kind="bulk")
            return cs.id if cs is not None else None

