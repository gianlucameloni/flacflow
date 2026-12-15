"""One shared limit for external-process work (export encoders, integrity checks, verification).

``MAX_ENCODERS`` bounds the total number of heavy jobs, whichever manager started them.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager


class ProcessGate:
    def __init__(self, limit: int) -> None:
        self.limit = max(1, limit)
        self._sem = threading.BoundedSemaphore(self.limit)
        self._lock = threading.Lock()
        self.active = 0
        self.peak = 0  # highest concurrency seen (diagnostics / tests)

    @contextmanager
    def slot(
        self, cancel: threading.Event | None = None, timeout: float | None = None
    ) -> Iterator[bool]:
        """Hold one slot. Yields False (without a slot held) when ``cancel`` fired or ``timeout``
        seconds elapsed while waiting."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while not self._sem.acquire(timeout=0.1):
            if (cancel is not None and cancel.is_set()) or (
                deadline is not None and time.monotonic() >= deadline
            ):
                yield False
                return
        if cancel is not None and cancel.is_set():
            self._sem.release()
            yield False
            return
        with self._lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            yield True
        finally:
            with self._lock:
                self.active -= 1
            self._sem.release()
