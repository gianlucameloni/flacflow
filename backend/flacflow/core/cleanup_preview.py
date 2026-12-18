"""Per-request progress and short-lived file digests for read-only cleanup previews."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path

from .export.mp3_encoder import ProcessRegistry

log = logging.getLogger("uvicorn.error.cleanup_preview")
Digests = dict[Path, tuple[tuple[int, ...], str]]


class PreviewStopped(Exception):
    pass


@dataclass
class Preview:
    run_id: int
    digests: Digests = field(default_factory=dict)
    stop: threading.Event = field(default_factory=threading.Event)
    processes: ProcessRegistry = field(default_factory=ProcessRegistry)
    progress: tuple[str, int, int] = ("sources", 0, 0)
    started: float = field(default_factory=time.monotonic)
    phase_start: float = field(default_factory=time.monotonic)
    reads: int = 0
    hits: int = 0

    def check(self) -> None:
        if self.stop.is_set():
            raise PreviewStopped

    def update(self, phase: str, done: int, total: int) -> None:
        self.check()
        if self.progress[0] != phase:
            self.log_phase()
        self.progress = phase, done, total

    def log_phase(self) -> None:
        now = time.monotonic()
        log.info("Cleanup preview run=%s phase=%s seconds=%.3f", self.run_id, self.progress[0], now - self.phase_start)
        self.phase_start = now


current: ContextVar[Preview | None] = ContextVar("cleanup_preview", default=None)


def advance(phase: str, done: int = 0, total: int = 0) -> None:
    if preview := current.get():
        preview.update(phase, done, total)


def check() -> None:
    if preview := current.get():
        preview.check()


class PreviewManager:
    """One per application. No database sessions, plans or decisions survive a request."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active: dict[tuple[int, str], Preview] = {}
        self._saved: dict[tuple[int, str], tuple[float, Digests]] = {}

    @contextmanager
    def track(self, run_id: int, key: str, base: str = "") -> Iterator[None]:
        task = Preview(run_id)
        with self._lock:
            if key and (run_id, key) in self._active:
                raise PreviewStopped
            if key:
                self._active[run_id, key] = task
            self._saved = {k: v for k, v in self._saved.items() if task.started - v[0] < 900}
            if base and (saved := self._saved.get((run_id, base))):
                task.digests = saved[1].copy()
        token = current.set(task)
        try:
            yield
            task.check()
            if key and not base:
                with self._lock:
                    self._saved[run_id, key] = time.monotonic(), task.digests
                    while len(self._saved) > 4:
                        del self._saved[next(iter(self._saved))]
        finally:
            current.reset(token)
            with self._lock:
                self._active.pop((run_id, key), None)
            task.log_phase()
            log.info("Cleanup preview run=%s seconds=%.3f reads=%d reused=%d stopped=%s",
                     run_id, time.monotonic() - task.started, task.reads, task.hits, task.stop.is_set())

    def status(self, run_id: int, key: str) -> dict[str, int | str] | None:
        with self._lock:
            task = self._active.get((run_id, key))
            if not task:
                return None
            phase, done, total = task.progress
            return {"phase": phase, "done": done, "total": total}

    def cancel(self, run_id: int, key: str) -> bool:
        with self._lock:
            task = self._active.get((run_id, key))
        if not task:
            return False
        task.stop.set()
        task.processes.kill_all()
        return True
