"""On-demand spectrogram PNG (DESIGN 12.2): ``ffmpeg showspectrumpic``, cached on disk.

The cache key is the hash of (source path, size, mtime) plus the image size, so an edited source
never serves a stale image. Concurrent requests for the same image are serialised by a per-key
lock (the second one finds the file ready); the PNG is written to a unique temp name and moved
into place with ``os.replace``, so a reader never sees a partial file.
"""

from __future__ import annotations

import contextlib
import hashlib
import math
import os
import subprocess
import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

from ..i18n import LocalizedError, Msg, raw
from .export.mp3_encoder import ProcessRegistry
from .media_input import LOCAL_AUDIO
from .procgate import ProcessGate

MIN_W, MAX_W, DEFAULT_W = 400, 2400, 1000
MIN_H, MAX_H, DEFAULT_H = 200, 1200, 500
TOP_MARGIN = 64  # fixed by ffmpeg's legend layout
DYNAMIC_RANGE_DB = 120
MAX_CACHE_BYTES = 500 * 1024 * 1024  # the on-disk PNG cache is pruned (oldest first) above this

_locks: dict[str, tuple[threading.Lock, int]] = {}
_locks_guard = threading.Lock()


def clamp_size(w: int | None, h: int | None) -> tuple[int, int]:
    return (
        min(MAX_W, max(MIN_W, w or DEFAULT_W)),
        min(MAX_H, max(MIN_H, h or DEFAULT_H)),
    )


def cache_key(rel_path: str, size: int, mtime_ns: int) -> str:
    return hashlib.sha1(f"{rel_path}\0{size}\0{mtime_ns}".encode()).hexdigest()[:24]


def plot_box(sample_rate: int, w: int, h: int) -> tuple[int, int, int, int]:
    """(x, y, width, height) of the spectrogram inside the PNG: ffmpeg's legend adds a left margin
    that grows with the rate, a 64 px top margin and room for the colour scale on the right."""
    left = int((math.log10(max(sample_rate, 1)) + 1) * 25)
    return left, TOP_MARGIN, w, h


@contextlib.contextmanager
def lock_for(key: str) -> Iterator[threading.Lock]:
    with _locks_guard:
        lock, n = _locks.get(key, (threading.Lock(), 0))
        _locks[key] = (lock, n + 1)
    try:
        yield lock
    finally:
        with _locks_guard:
            lock, n = _locks[key]
            if n <= 1:
                del _locks[key]
            else:
                _locks[key] = (lock, n - 1)



def prune_cache(cache_dir: Path, max_bytes: int | None = None, keep: Path | None = None) -> int:
    """Delete the least recently used PNGs until the cache fits ``max_bytes``; returns how many
    files went. Hits bump the file's atime explicitly (see :func:`generate`, so noatime mounts do not matter).
    ``keep`` (the image just produced) is never deleted."""
    limit = MAX_CACHE_BYTES if max_bytes is None else max_bytes
    files: list[tuple[float, int, Path]] = []
    total = 0
    try:
        with os.scandir(cache_dir) as it:
            for e in it:
                if e.name.startswith(".") or not e.name.endswith(".png"):
                    continue
                try:
                    st = e.stat()
                except OSError:
                    continue
                files.append((max(st.st_atime, st.st_mtime), st.st_size, Path(e.path)))
                total += st.st_size
    except OSError:
        return 0
    removed = 0
    for _mtime, size, path in sorted(files):
        if total <= limit:
            break
        if keep is not None and path == keep:
            continue
        try:
            path.unlink()
        except OSError:
            continue
        total -= size
        removed += 1
    return removed


WAIT_TIMEOUT_S = 15.0  # how long a request waits for a free process slot


class SpectrogramError(LocalizedError, RuntimeError):
    pass


class Busy(LocalizedError, RuntimeError):
    """No process slot became free in time (the caller answers 503 "retry")."""


def generate(
    src: Path,
    cache_dir: Path,
    key: str,
    w: int,
    h: int,
    gate: ProcessGate | None = None,
    registry: ProcessRegistry | None = None,
    wait_timeout: float | None = None,
) -> Path:
    """The cached PNG, generating it if needed. Raises ``RuntimeError`` on ffmpeg failure and
    ``Busy`` when no process slot frees up within ``wait_timeout`` seconds (default
    ``WAIT_TIMEOUT_S``)."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    dest = cache_dir / f"{key}-{w}x{h}.png"
    if dest.is_file():
        with contextlib.suppress(OSError):
            os.utime(dest, ns=(time.time_ns(), dest.stat().st_mtime_ns))  # LRU: a hit bumps atime
        return dest
    with lock_for(f"{key}-{w}x{h}") as lock, lock:
        if dest.is_file():  # produced by the request that held the lock before us
            return dest
        tmp = cache_dir / f".{key}-{w}x{h}.{uuid.uuid4().hex}.png"
        flt = (
            "aformat=channel_layouts=mono,"
            f"showspectrumpic=s={w}x{h}:legend=1:mode=combined:scale=log:fscale=lin:"
            f"color=intensity:drange={DYNAMIC_RANGE_DB}:limit=0:"
            "win_func=hann:orientation=vertical:gain=1:start=0:stop=0"
        )
        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", *LOCAL_AUDIO, "-i", str(src), "-vn", "-lavfi", flt,
               "-frames:v", "1", "-f", "image2", str(tmp)]  # fmt: skip

        def run() -> None:
            try:
                proc = subprocess.Popen(
                    cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )
            except OSError as exc:
                raise SpectrogramError(Msg("analysis.start_failed", error=str(exc))) from exc
            if registry is not None:
                registry.add(proc)
            try:
                err = proc.communicate()[1].decode(errors="replace")
            finally:
                if registry is not None:
                    registry.remove(proc)
            if proc.returncode != 0 or not tmp.is_file():
                raise SpectrogramError(raw(err.strip()[-300:]) if err.strip() else Msg("analysis.ffmpeg_failed"))

        try:
            if gate is not None:
                with gate.slot(timeout=WAIT_TIMEOUT_S if wait_timeout is None else wait_timeout) as got:
                    if not got:
                        raise Busy(Msg("spectrogram.busy"))
                    run()
            else:
                run()
            os.replace(tmp, dest)
        finally:
            with contextlib.suppress(OSError):
                tmp.unlink()
        with contextlib.suppress(Exception):
            prune_cache(cache_dir, keep=dest)
    return dest
