"""Local diagnostics for failed exports. Never log the exception text or media paths."""

from __future__ import annotations

import errno
import logging
import os
import threading
import traceback
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path

from ...settings import _unescape_mountinfo


def _filesystem(path: Path) -> str:
    try:
        lines = Path("/proc/self/mountinfo").read_text(errors="replace").splitlines()
    except OSError:
        return "unknown"
    best = 0
    result = "unknown"
    for line in lines:
        left, _, right = line.partition(" - ")
        fields = left.split()
        if len(fields) < 5 or not right.split():
            continue
        mount = Path(_unescape_mountinfo(fields[4]))
        if len(mount.parts) >= best and path.is_relative_to(mount):
            best = len(mount.parts)
            result = right.split()[0]
    return result


def _pid1_age() -> str:
    # Docker's PID 1 starts with the container. /proc/uptime alone measures host uptime.
    try:
        uptime = float(Path("/proc/uptime").read_text().split()[0])
        # Field 22, after the parenthesized process name (which can contain spaces).
        ticks = int(Path("/proc/1/stat").read_bytes().rsplit(b")", 1)[1].split()[19])
        return f"{max(0.0, uptime - ticks / os.sysconf('SC_CLK_TCK')):.1f}"
    except (OSError, ValueError, IndexError, AttributeError):
        return "unknown"


@dataclass
class Writers:
    lock: threading.Lock = field(default_factory=threading.Lock)
    active: set[int] = field(default_factory=set)


@dataclass
class Operation:
    run_id: int
    item_id: int
    destination: str
    path: Path
    writers: Writers
    phase: str = "source"
    write_count: int | None = None

    @contextmanager
    def writing(self, name: str) -> Iterator[None]:
        self.phase = name
        with self.writers.lock:
            self.writers.active.add(self.item_id)
        try:
            yield
        finally:
            # Snapshot before unwinding the encoder slot, which may admit another writer.
            with self.writers.lock:
                self.write_count = len(self.writers.active)
                self.writers.active.discard(self.item_id)
        self.write_count = None


current: ContextVar[Operation | None] = ContextVar("export_operation", default=None)


def phase(name: str) -> None:
    if op := current.get():
        op.phase = name


def mkdir_recovered(op: Operation, retries: int) -> None:
    with suppress(Exception):  # A log handler failure must not stop a recovered export.
        logging.getLogger("flacflow").warning(
            "Export EINVAL errno=22 run=%d item=%d destination=%s phase=mkdir outcome=recovered retries=%d",
            op.run_id, op.item_id, op.destination, retries,
        )


def report(exc: Exception, *, retrying: bool = False) -> None:
    op = current.get()
    if op is None:
        return
    try:
        # A codec or tag library can wrap the original OS error.
        error: BaseException | None = exc
        seen: set[int] = set()
        while error is not None and id(error) not in seen:
            if isinstance(error, OSError) and error.errno == errno.EINVAL:
                break
            seen.add(id(error))
            error = error.__cause__ or error.__context__
        else:
            return
        count = op.write_count
        if count is None:
            with op.writers.lock:
                count = len(op.writers.active)
        # Stack locations only. OSError.filename and exception messages can contain private paths.
        frames = " -> ".join(
            f"{Path(frame.f_code.co_filename).name}:{line}:{frame.f_code.co_name}"
            for frame, line in traceback.walk_tb(error.__traceback__)
        )
        logging.getLogger("flacflow").warning(
            "Export EINVAL errno=22 run=%d item=%d destination=%s phase=%s filesystem=%s "
            "active_writes=%d pid1_age_s=%s outcome=%s traceback=%s",
            op.run_id, op.item_id, op.destination, op.phase, _filesystem(op.path), count, _pid1_age(),
            "retrying" if retrying else "failed", frames,
        )
    except Exception:  # noqa: BLE001 - diagnostics must never replace the original failure
        return
