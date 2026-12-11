"""Background spectral analysis of the source tracks (DESIGN 12.2).

Same shape as the integrity job: on demand (or after a load when the setting is on), cancellable,
SSE progress, ffmpeg work inside the shared process gate, results cached on the track row keyed by
the source size/mtime. Sources are only read.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from ..db.models import Track, utcnow
from ..i18n import Msg
from ..settings import Settings
from . import overlay, sources
from .analysis import ANALYSIS_VERSION, AnalysisError, album_summary, analyze_file
from .events import EventBus
from .export.mp3_encoder import ProcessRegistry
from .paths import UnsafePathError
from .procgate import ProcessGate

SETTING_AUTO = "auto_analyze"
FINAL = ("done", "error")


def effective_status(t: Track) -> str:
    """The cached status, unless it was computed for a different size/mtime than the loaded one. A lossy source is
    never analysed (a spectrum of a lossy file says nothing about the master): ``na``, not applicable (DESIGN 18.15)."""
    if t.lossy:
        return "na"
    if t.analysis_status in FINAL and (
        t.analysis_size != t.size or t.analysis_mtime_ns != t.mtime_ns
    ):
        return "pending"
    return t.analysis_status


def view(t: Track) -> dict[str, Any]:
    st = effective_status(t)
    return {
        "status": st,
        "message": t.analysis_message if st == "error" else (Msg("analysis.lossy_na") if st == "na" else None),
        "data": t.analysis_data if st == "done" else None,
        "checked_at": t.analysis_checked_at.isoformat() if t.analysis_checked_at else None,
    }


def album_analysis(tracks: list[Track]) -> dict[str, Any]:
    return album_summary(
        [(effective_status(t), t.analysis_data if effective_status(t) == "done" else None)
         for t in tracks]
    )


@dataclass
class AnalysisManager:
    settings: Settings
    engine: Engine
    bus: EventBus
    gate: ProcessGate | None = None
    registry: ProcessRegistry = field(default_factory=ProcessRegistry)
    _thread: threading.Thread | None = None
    _cancel: threading.Event = field(default_factory=threading.Event)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _queue: deque[int] = field(default_factory=deque)
    _queued: set[int] = field(default_factory=set)
    _total: int = 0
    _done: int = 0
    _last_emit: float = 0.0

    def __post_init__(self) -> None:
        if self.gate is None:
            self.gate = ProcessGate(self.settings.max_encoders)

    def is_running(self) -> bool:
        return self._thread is not None

    def progress(self) -> dict[str, Any]:
        with self._lock:
            return {"running": self.is_running(), "done": self._done, "total": self._total}

    # -------------------------------------------------------------- control

    def enqueue(self, track_ids: list[int], force: bool = False) -> int:
        todo: list[int] = []
        with Session(self.engine) as s:
            for t in s.exec(select(Track).where(col(Track.id).in_(track_ids or [-1]))).all():
                if t.lossy or (not force and self._cached_valid(t)):
                    continue
                todo.append(t.id)  # type: ignore[arg-type]
        if not todo:
            return 0
        with self._lock:
            new = [i for i in todo if i not in self._queued]
            if not new:
                return 0
            self._queue.extend(new)
            self._queued.update(new)
            self._total += len(new)
            # a cancelled job is still winding down: start a fresh one for the new entries
            if self._thread is None or self._cancel.is_set():
                self._cancel = threading.Event()
                self._total, self._done = len(new), 0
                self._thread = threading.Thread(
                    target=self._run, args=(self._cancel,), name="analysis", daemon=True
                )
                self._thread.start()
        self.bus.publish("analysis.changed", {"ids": new})
        self._emit(force=True)
        return len(new)

    def enqueue_workspace(self, force: bool = False) -> int:
        with Session(self.engine) as s:
            ids = [i for i in s.exec(select(Track.id)).all() if i is not None]
        return self.enqueue(ids, force)

    def enqueue_if_auto(self) -> None:
        """Hook after a workspace load: only when the user turned the setting on."""
        from .export import profiles as prof

        with Session(self.engine) as s:
            auto = bool(prof.get_setting(s, SETTING_AUTO, False))
        if auto:
            self.enqueue_workspace()

    def cancel(self, wait: bool = True) -> None:
        self._cancel.set()
        self.registry.kill_all()
        t = self._thread
        if wait and t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=15)

    shutdown = cancel

    # -------------------------------------------------------------- internals

    def _stat(self, rel: str) -> tuple[Path, int, int] | None:
        try:
            p = sources.resolve_source(self.settings, rel)
            st = p.stat()
        except (OSError, UnsafePathError):
            return None
        return p, st.st_size, st.st_mtime_ns

    def _cached_valid(self, t: Track) -> bool:
        if t.analysis_status not in FINAL:
            return False
        if t.analysis_status == "done" and (t.analysis_data or {}).get("version", 1) < ANALYSIS_VERSION:
            return False  # made before the levels pass (DESIGN 17.6): the next run computes it once
        st = self._stat(t.rel_path)
        return st is not None and st[1] == t.analysis_size and st[2] == t.analysis_mtime_ns

    def _set_running(self, tid: int) -> None:
        with overlay.MUTATION_LOCK, Session(self.engine) as s:
            t = s.get(Track, tid)
            if t is not None and effective_status(t) not in FINAL:
                t.analysis_status = "running"
                s.add(t)
                s.commit()

    def _emit(self, force: bool = False) -> None:
        now = time.monotonic()
        if force or now - self._last_emit > 0.15:
            self._last_emit = now
            self.bus.publish("analysis.progress", self.progress())

    def _pop(self) -> int | None:
        with self._lock:
            if not self._queue:
                return None
            tid = self._queue.popleft()
            self._queued.discard(tid)
            return tid

    def _run(self, cancel: threading.Event) -> None:
        n = max(1, self.settings.max_encoders)
        try:
            while True:
                with ThreadPoolExecutor(max_workers=n) as pool:
                    for f in [pool.submit(self._worker, cancel) for _ in range(n)]:
                        f.result()
                with self._lock:
                    if not self._queue or cancel.is_set():
                        # one critical section with the emptiness check: an enqueue can no
                        # longer see a thread that is about to leave and skip starting a new one
                        if not cancel.is_set():  # (a cancel is wrapped up in ``finally``)
                            self._thread = None
                        break
        finally:
            with self._lock:
                # (unless a newer job already took over the queue)
                if cancel.is_set() and self._thread is threading.current_thread():
                    self._queue.clear()
                    self._queued.clear()
            if cancel.is_set():
                self._reset_unfinished()
            self._emit(force=True)
            self.bus.publish("analysis.finished", {"cancelled": cancel.is_set()})
            # only now the job counts as finished: is_running() must not turn false while killed
            # tracks are still marked "running" (seen as a race on slow CI runners)
            with self._lock:
                if self._thread is threading.current_thread():
                    self._thread = None

    def _reset_unfinished(self) -> None:
        with overlay.MUTATION_LOCK, Session(self.engine) as s:
            for t in s.exec(select(Track).where(Track.analysis_status == "running")).all():
                t.analysis_status = "pending"
                s.add(t)
            s.commit()

    def _worker(self, cancel: threading.Event) -> None:
        while not cancel.is_set():
            tid = self._pop()
            if tid is None:
                return
            try:
                self._analyze_one(tid, cancel)
            except InterruptedError:
                return
            except Exception as exc:  # noqa: BLE001 - never kill the pool over one track
                self._store(tid, "error", None, f"{type(exc).__name__}: {exc}", None)
            with self._lock:
                self._done += 1
            self._emit()

    def _analyze_one(self, tid: int, cancel: threading.Event) -> None:
        with Session(self.engine) as s:
            t = s.get(Track, tid)
            if t is None:
                return
            rel, sr, bd, ch, dur = t.rel_path, t.sample_rate, t.bit_depth, t.channels, t.duration
            known = (t.size, t.mtime_ns)
        st = self._stat(rel)
        if st is None:
            self._store(tid, "error", None, Msg("plan.source_missing"), known)
            return
        path, size, mtime = st
        self._set_running(tid)
        self.bus.publish("analysis.changed", {"ids": [tid]})
        assert self.gate is not None
        with self.gate.slot(cancel) as got:
            if not got:
                raise InterruptedError
            try:
                data = analyze_file(path, sr, bd, ch, dur, self.registry, cancel)
            except AnalysisError as exc:
                self._store(tid, "error", None, str(exc), (size, mtime))
                return
        self._store(tid, "done", data, None, (size, mtime))

    def _store(
        self, tid: int, status: str, data: dict[str, Any] | None, msg: str | None,
        stat: tuple[int, int] | None,
    ) -> None:
        with overlay.MUTATION_LOCK, Session(self.engine) as s:
            t = s.get(Track, tid)
            if t is None:
                return
            t.analysis_status = status
            t.analysis_data = data
            t.analysis_message = msg
            t.analysis_size, t.analysis_mtime_ns = stat if stat else (None, None)
            t.analysis_checked_at = utcnow()
            s.add(t)
            s.commit()
        self.bus.publish("analysis.changed", {"ids": [tid]})
