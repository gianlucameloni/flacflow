"""Per-request progress for Inbox history matches and their confirmation."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field


class ReviewStopped(Exception):
    pass


@dataclass
class Review:
    stopped: threading.Event = field(default_factory=threading.Event)
    progress: dict[str, int | str] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _finished: bool = False

    def check(self) -> None:
        if self.stopped.is_set():
            raise ReviewStopped

    def update(self, **values: int | str) -> None:
        self.check()
        self.progress = {**self.progress, **values}

    def cancel(self) -> bool:
        with self._lock:
            if self._finished:
                return False
            self.stopped.set()
            return True

    def finish(self) -> None:
        # Either Stop wins and the entire change is discarded, or the write
        # proceeds and the client cannot be told it was cancelled.
        with self._lock:
            self.check()
            self._finished = True


class Reviews:
    def __init__(self) -> None:
        self._active: dict[str, Review] = {}
        self._lock = threading.Lock()

    @contextmanager
    def track(self, key: str) -> Iterator[Review]:
        review = Review()
        with self._lock:
            if key in self._active:
                raise ReviewStopped
            if key:
                self._active[key] = review
        try:
            yield review
            review.finish()
        finally:
            with self._lock:
                self._active.pop(key, None)

    def status(self, key: str) -> dict[str, int | str] | None:
        with self._lock:
            review = self._active.get(key)
            return review.progress if review else None

    def cancel(self, key: str) -> bool:
        with self._lock:
            review = self._active.get(key)
            return review.cancel() if review else False
