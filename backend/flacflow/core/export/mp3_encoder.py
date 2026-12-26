"""MP3 export: ``ffmpeg`` (decode/resample/dither) piped into ``lame``, then ID3 via mutagen."""

from __future__ import annotations

import contextlib
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from ...db.models import EncoderProfile
from ...i18n import LocalizedError, Msg
from .. import tags as T
from ..media_input import LOCAL_AUDIO
from . import diagnostics
from .flac_writer import Cancelled, tmp_path_for
from .id3 import build_id3, write_id3
from .images import PreparedImage
from .profiles import lame_args
from .publication import publish

LAME_RATES = (8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000)


class EncodeError(LocalizedError, RuntimeError):
    pass


def target_sample_rate(sr: int) -> int:
    """Rates up to 48 kHz are kept (when lame supports them); 88.2/176.4 -> 44.1, 96/192 -> 48."""
    if sr in LAME_RATES:
        return sr
    if sr > 48000:
        return 44100 if sr % 44100 == 0 else 48000
    return next((r for r in LAME_RATES if r >= sr), 48000)


@lru_cache(maxsize=1)
def has_soxr() -> bool:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False
    r = subprocess.run(
        [ffmpeg, "-hide_banner", "-v", "error", "-f", "lavfi", "-i", "anullsrc=d=0.01",
         "-af", "aresample=resampler=soxr", "-f", "null", "-"],
        capture_output=True, timeout=20,
    )
    return r.returncode == 0


def ffmpeg_args(src: Path, sample_rate: int, channels: int) -> list[str]:
    target = target_sample_rate(sample_rate)
    # aresample does the rate conversion (soxr when built in) and the 24 -> 16 bit reduction
    # with triangular dither in a single step.
    opts = ["out_sample_fmt=s16", "dither_method=triangular"]
    if target != sample_rate:
        opts.append(f"osr={target}")
        if has_soxr():
            opts.append("resampler=soxr")
    args = [
        "ffmpeg", "-nostdin", "-hide_banner", "-v", "error", *LOCAL_AUDIO, "-i", str(src),
        "-map", "0:a:0", "-vn", "-sn", "-dn",
        "-af", "aresample=" + ":".join(opts),
    ]
    if channels > 2:
        args += ["-ac", "2"]
    return [*args, "-c:a", "pcm_s16le", "-f", "wav", "pipe:1"]


class ProcessRegistry:
    """Tracks running subprocesses so a cancel can kill them."""

    def __init__(self) -> None:
        self._procs: set[subprocess.Popen] = set()
        self._timeouts: dict[subprocess.Popen, threading.Timer] = {}
        self._lock = threading.Lock()

    def add(
        self,
        p: subprocess.Popen,
        cancel: threading.Event | None = None,
        check: Callable[[], None] | None = None,
    ) -> None:
        """Register ``p``, honouring a cancel that already happened.

        A cancel is ``cancel.set()`` (or whatever makes ``check`` raise) and then ``kill_all()``; one
        that ran between ``Popen`` and this call never saw ``p``. Checking after registering closes
        that window: either ``kill_all`` sees ``p`` or the cancel is already visible here.
        With ``cancel`` the process is killed and the caller notices as usual once it has ended; with
        ``check`` (a callable that raises when cancelled) the process is killed, unregistered and the
        exception propagates, since the callers register before their ``try``/``finally``.
        """
        with self._lock:
            self._procs.add(p)
            # A stalled reader may be blocked on a pipe rather than in wait().
            watchdog = threading.Timer(3600, self._expire, args=(p,))
            watchdog.daemon = True
            self._timeouts[p] = watchdog
            watchdog.start()
        try:
            if cancel is not None and cancel.is_set():
                with contextlib.suppress(OSError):
                    p.kill()
            elif check is not None:
                check()
        except BaseException:
            with contextlib.suppress(OSError):
                p.kill()
                p.wait()  # reap it: the caller never gets to
            self.remove(p)
            raise

    def _expire(self, p: subprocess.Popen) -> None:
        with self._lock, contextlib.suppress(OSError):
            if p in self._procs:
                p.kill()

    def remove(self, p: subprocess.Popen) -> None:
        with self._lock:
            self._procs.discard(p)
            if watchdog := self._timeouts.pop(p, None):
                watchdog.cancel()

    def kill_all(self) -> None:
        with self._lock:
            procs = list(self._procs)
        for p in procs:
            with contextlib.suppress(OSError):
                p.kill()


def encode_mp3(
    src: Path,
    out: Path,
    profile: EncoderProfile,
    sample_rate: int,
    channels: int,
    registry: ProcessRegistry | None = None,
    check_cancel: Callable[[], None] | None = None,
) -> None:
    """Write ``out`` (no tags). Raises :class:`EncodeError` / :class:`Cancelled`."""
    for tool in ("ffmpeg", "lame"):
        if shutil.which(tool) is None:
            raise EncodeError(Msg("encode.tool_missing", tool=tool))
    ff_cmd = ffmpeg_args(src, sample_rate, channels)
    lame_cmd = ["lame", "--quiet", "--nohist", *lame_args(profile), "-", str(out)]
    with tempfile.TemporaryFile() as ff_err, tempfile.TemporaryFile() as lame_err:
        ff = subprocess.Popen(ff_cmd, stdout=subprocess.PIPE, stderr=ff_err)
        try:
            if registry:
                registry.add(ff, check=check_cancel)
            lame = subprocess.Popen(lame_cmd, stdin=ff.stdout, stdout=subprocess.DEVNULL, stderr=lame_err)
            if registry:
                registry.add(lame, check=check_cancel)
        except BaseException:
            ff.kill()
            ff.wait()
            if registry:
                registry.remove(ff)
            raise
        assert ff.stdout is not None
        ff.stdout.close()
        try:
            lame_rc = lame.wait()
            ff_rc = ff.wait()
        finally:
            if registry:
                registry.remove(ff)
                registry.remove(lame)
        if check_cancel:
            check_cancel()
        if ff_rc != 0 or lame_rc != 0:
            ff_err.seek(0)
            lame_err.seek(0)
            msg = (ff_err.read().decode(errors="replace").strip() or lame_err.read().decode(errors="replace").strip())
            raise EncodeError(Msg("encode.failed_mp3", ffmpeg=ff_rc, lame=lame_rc, output=msg[-300:]))


def write_mp3(
    src: Path,
    dest: Path,
    tags: T.Tags,
    cover: PreparedImage | None,
    profile: EncoderProfile,
    sample_rate: int,
    channels: int,
    *,
    registry: ProcessRegistry | None = None,
    register_tmp: Callable[[Path], None] | None = None,
    unregister_tmp: Callable[[Path], None] | None = None,
    check_cancel: Callable[[], None] | None = None,
) -> None:
    diagnostics.phase("mkdir")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = tmp_path_for(dest)
    if register_tmp:
        register_tmp(tmp)
    try:
        diagnostics.phase("encode")
        encode_mp3(src, tmp, profile, sample_rate, channels, registry, check_cancel)
        diagnostics.phase("metadata")
        write_id3(tmp, build_id3(tags, cover, profile.id3_version), profile.id3_version, profile.id3v1)
        if check_cancel:
            check_cancel()
        publish(tmp, dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    finally:
        if unregister_tmp:
            unregister_tmp(tmp)


__all__ = ["Cancelled", "EncodeError", "ProcessRegistry", "encode_mp3", "target_sample_rate", "write_mp3"]
