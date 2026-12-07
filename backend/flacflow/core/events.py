"""Tiny in-process pub/sub used for SSE. Safe to publish from any thread."""

from __future__ import annotations

import asyncio
import contextlib
import threading
from collections.abc import Callable
from typing import Any


class EventBus:
    def __init__(self) -> None:
        self._subs: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]] = []
        self._lock = threading.Lock()
        self._listeners: dict[str, list[Callable[[dict[str, Any]], None]]] = {}

    def listen(self, type_: str, fn: Callable[[dict[str, Any]], None]) -> None:
        """Run ``fn(data)`` synchronously (on the publishing thread) for every event of this type."""
        with self._lock:
            self._listeners.setdefault(type_, []).append(fn)

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        """Must be called from the event loop thread."""
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=1000)
        with self._lock:
            self._subs.append((asyncio.get_running_loop(), q))
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subs = [(lp, s) for lp, s in self._subs if s is not q]

    def publish(self, type_: str, data: dict[str, Any] | None = None) -> None:
        event = {"type": type_, "data": data or {}}
        with self._lock:
            subs = list(self._subs)
            listeners = list(self._listeners.get(type_, ()))
        for fn in listeners:
            with contextlib.suppress(Exception):  # a listener never breaks the publisher
                fn(event["data"])
        for loop, q in subs:
            try:
                loop.call_soon_threadsafe(_put, q, event)
            except RuntimeError:  # loop closed
                continue


def _put(q: asyncio.Queue[dict[str, Any]], event: dict[str, Any]) -> None:
    with contextlib.suppress(asyncio.QueueFull):
        q.put_nowait(event)
