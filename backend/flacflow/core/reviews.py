"""Short-lived reports shared by the management clients of this installation."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections import deque
from collections.abc import AsyncIterator, Callable, Iterable
from contextvars import copy_context
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from .export.mp3_encoder import ProcessRegistry
from .review_store import LIMIT, ReviewStore

log = logging.getLogger(__name__)


async def parallel_rows(items: Iterable, check: Callable, limit: int, stop: threading.Event) -> AsyncIterator:
    """Bound queued work as well as running checks. Preserve the plan's order."""
    pending = deque()
    try:
        for item in items:
            if stop.is_set():
                break
            pending.append((item, asyncio.create_task(asyncio.to_thread(check, item))))
            if len(pending) >= limit:
                current, task = pending.popleft()
                result = await task
                if not stop.is_set():
                    yield current, result
        while pending:
            current, task = pending.popleft()
            result = await task
            if not stop.is_set():
                yield current, result
    finally:
        for _, task in pending:
            task.cancel()
        await asyncio.gather(*(task for _, task in pending), return_exceptions=True)


@dataclass
class Review:
    kind: str
    workspace: int | None
    context: dict[str, Any]
    total: int = 0
    id: str = field(default_factory=lambda: uuid4().hex)
    started: float = field(default_factory=time.time)
    expires: float = float("inf")
    status: str = "running"
    done: int = 0
    rows: list[dict] = field(default_factory=list)
    cancelled: bool = False
    stop: threading.Event = field(default_factory=threading.Event)
    processes: ProcessRegistry = field(default_factory=ProcessRegistry)
    thread: threading.Thread | None = None

    def summary(self) -> dict:
        return dict(id=self.id, kind=self.kind, started=self.started, status=self.status,
                    done=self.done, total=self.total, workspace=self.workspace)

    async def consume(self, rows: AsyncIterator[dict]) -> None:
        async for row in rows:
            self.rows.append(row)
            self.done += 1
        if not self.cancelled and self.done != self.total:
            raise RuntimeError("Incomplete export review")

    def cancel(self) -> None:
        self.cancelled = True
        self.stop.set()
        self.processes.kill_all()


class Reviews:
    def __init__(self, store: ReviewStore, changed: Callable = lambda: None) -> None:
        self.store = store
        self.changed = changed
        self.lock = threading.Lock()
        self.jobs: dict[str, Review] = {}

    def _prune(self) -> None:
        now = time.monotonic()
        finished = [j for j in self.jobs.values() if j.status != "running"]
        for index, job in enumerate(finished):
            if job.expires <= now or index < len(finished) - LIMIT:
                del self.jobs[job.id]

    def list(self, workspace: int | None) -> list[dict]:
        with self.lock:
            self._prune()
            return [j.summary() for j in self.jobs.values() if j.workspace in (None, workspace)]

    def find(self, key: str, workspace: int | None) -> Review | None:
        with self.lock:
            self._prune()
            job = self.jobs.get(key)
            return job if job and job.workspace in (None, workspace) else None

    def start(self, job: Review, work: Callable[[], None]) -> Review:
        def run() -> None:
            status = "done"
            try:
                work()
            except Exception:
                status = "error"
                if not job.cancelled:
                    log.exception("Failed %s review", job.kind)
            finally:
                saved = False
                if status == "done" and not job.cancelled:
                    try:
                        self.store.save({**job.summary(), "status": "done"}, job.context, rows=job.rows)
                        saved = True
                    except Exception:
                        log.exception("Could not save %s report", job.kind)
                with self.lock:
                    job.status = "stopped" if job.cancelled else status
                    if saved:
                        del self.jobs[job.id]
                    else:
                        job.expires = time.monotonic() + 60 * self.store.minutes
                        self._prune()
                if saved and job.cancelled:
                    self.store.discard(job.id)
                self.changed()

        with self.lock:
            for active in self.jobs.values():
                if active.kind == job.kind and active.status == "running":
                    if active.workspace == job.workspace and active.context == job.context and not active.stop.is_set():
                        return active
                    raise Busy
            self.jobs[job.id] = job
            job.thread = threading.Thread(target=copy_context().run, args=(run,), daemon=True)
            job.thread.start()
        self.changed()
        return job

    def shutdown(self, *, workspace_only: bool = False) -> None:
        with self.lock:
            active = [j for j in self.jobs.values() if j.status == "running" and (not workspace_only or j.workspace is not None)]
        for job in active:
            job.cancel()
        for job in active:
            if job.thread:
                job.thread.join()


class Busy(Exception):
    pass
