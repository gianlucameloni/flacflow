"""Dynamic range, true peak and clipping of a whole track (DESIGN 17.6).

Read-only, like the rest of the analysis. The track is decoded once, in full, to native-rate ``s32le``
(ffmpeg, no resampling, no dither) and fed in chunks to :class:`LevelMeter`, which keeps only a few
numbers per 3-second block, so memory stays small whatever the length or the sample rate.

* **DR** follows the DR Meter method. Per channel the track is cut into 3 s blocks (a shorter tail does not
  count for DR, unless it is all there is; peaks and clipping always cover the whole track). Each block has an RMS, computed with the meter's ``sqrt(2) *``
  convention (``rms = sqrt(2 * mean(x^2))``, so a full-scale sine reads 0 dBFS), and a peak. The loudest
  20 % of the blocks by RMS (at least one) give ``RMS_top = sqrt(mean(rms^2))``; ``P2`` is the second
  highest block peak of the channel. ``DR = 20 log10(P2 / RMS_top)``. The track DR is the rounded mean
  over the channels that are not silent. By this convention a pure sine has a DR of 0 (its peak equals
  its meter RMS), white noise about 11, typical dynamic music 12 to 20 and brickwalled masters 5 to 8.
* **True peak** in dBTP: ffmpeg's ``ebur128=peak=true`` (ITU-R BS.1770 true peak, 4x oversampling,
  one decimal) on the same decode, see :func:`measure_file`. :class:`LevelMeter` also has its own
  estimate (windowed-sinc 4x interpolation around the largest samples of each block); it is what
  in-memory measurements use and the fallback when ffmpeg prints no summary. It is exact for ordinary
  material but can miss overshoots of heavily clipped audio, which has thousands of equal candidates.
* **Clipping**: runs of at least 3 consecutive samples at full scale (``|x|`` at or above
  ``2^(bits-1) - 1`` of the nominal bit depth), counted per run and over all channels. A run is counted
  once even if it crosses a chunk boundary.

Timing on a 5-minute 24/96 stereo file is in DESIGN 17.6.
"""

from __future__ import annotations

import math
import re
import subprocess
import threading
from pathlib import Path
from typing import Any

import numpy as np

from ..i18n import Msg, raw
from .analysis import AnalysisError
from .export.mp3_encoder import ProcessRegistry
from .media_input import LOCAL_AUDIO

BLOCK_SECONDS = 3.0
TOP_FRACTION = 0.2
CLIP_RUN = 3  # consecutive full-scale samples that make a clipped run
OVERSAMPLE = 4
TP_HALF_TAPS = 32  # samples on each side used by the interpolation
TP_CANDIDATES = 256  # largest samples per block and channel that are interpolated
FULL_SCALE = 2147483648.0  # s32 full scale
SILENCE_DB = -120.0

# thresholds used for the album warnings (DESIGN 17.6)
TP_WARN_DBTP = 0.0
CLIP_WARN_RUNS = 10


def _tp_kernel() -> np.ndarray:
    """(OVERSAMPLE - 1, 2 * TP_HALF_TAPS) Kaiser-windowed sinc filters for the in-between positions."""
    n = np.arange(-TP_HALF_TAPS + 1, TP_HALF_TAPS + 1, dtype=np.float64)  # sample offsets
    beta = 8.0
    rows = []
    for k in range(1, OVERSAMPLE):
        x = n - k / OVERSAMPLE  # position of each tap relative to the interpolation point
        w = np.i0(beta * np.sqrt(np.clip(1 - (x / TP_HALF_TAPS) ** 2, 0, None))) / np.i0(beta)
        h = np.sinc(x) * w
        rows.append(h / h.sum())
    return np.stack(rows)


_KERNEL = _tp_kernel()


def true_peak_linear(x: np.ndarray) -> float:
    """4x oversampled peak (linear, full scale 1.0) of a 1-D float signal, evaluated around its
    ``TP_CANDIDATES`` largest samples. Never lower than the sample peak."""
    n = x.size
    a = np.abs(x)
    peak = float(a.max()) if n else 0.0
    if n < 2 * TP_HALF_TAPS or peak == 0.0:
        return peak
    k = min(TP_CANDIDATES, n)
    idx = np.argpartition(a, n - k)[n - k :]
    best = peak
    # a window starting at i - H + 1 interpolates between i and i + 1; shifted by one, between i - 1 and i
    for shift in (0, -1):
        start = idx + shift - TP_HALF_TAPS + 1
        start = start[(start >= 0) & (start + 2 * TP_HALF_TAPS <= n)]
        if start.size == 0:
            continue
        win = x[start[:, None] + np.arange(2 * TP_HALF_TAPS)[None, :]]
        best = max(best, float(np.abs(win @ _KERNEL.T).max()))
    return best


def to_db(v: float) -> float | None:
    return None if v <= 0 else 20 * math.log10(v)


class LevelMeter:
    """Streaming DR / peak / true peak / clipping meter. ``feed`` takes int32 ``(frames, channels)``."""

    def __init__(self, sample_rate: int, channels: int, bit_depth: int) -> None:
        self.channels = max(1, channels)
        self.block = max(1, round(BLOCK_SECONDS * sample_rate))
        # a sample is "full scale" from 2^(bits-1) - 1 at the nominal depth, in the s32 domain
        bits = bit_depth if 1 < bit_depth <= 32 else 32
        self.clip_level = ((1 << (bits - 1)) - 1) << (32 - bits)
        self._pending: list[np.ndarray] = []
        self._pending_frames = 0
        self.rms2: list[list[float]] = [[] for _ in range(self.channels)]  # per block: mean(x^2)
        self.peaks: list[list[float]] = [[] for _ in range(self.channels)]
        self.sample_peak = 0.0
        self.true_peak = 0.0
        self.clipped_runs = 0
        self._run = [0] * self.channels  # length of the run in progress at the end of a chunk
        self._run_counted = [False] * self.channels
        self.frames = 0

    # ----------------------------------------------------------------- input

    def feed(self, arr: np.ndarray) -> None:
        if arr.size == 0:
            return
        self._pending.append(arr)
        self._pending_frames += len(arr)
        if self._pending_frames < self.block:
            return
        data = np.concatenate(self._pending) if len(self._pending) > 1 else self._pending[0]
        full = (len(data) // self.block) * self.block
        for i in range(0, full, self.block):
            self._block(data[i : i + self.block])
        rest = data[full:]
        self._pending = [rest] if len(rest) else []
        self._pending_frames = len(rest)

    def _block(self, blk: np.ndarray, dr: bool = True) -> None:
        self.frames += len(blk)
        for c in range(self.channels):
            col = blk[:, c]
            self._clip(c, col)
            v = col.astype(np.float64) / FULL_SCALE
            pk = float(np.abs(v).max())
            if dr:
                self.rms2[c].append(float(np.dot(v, v)) / len(v))
                self.peaks[c].append(pk)
            self.sample_peak = max(self.sample_peak, pk)
            self.true_peak = max(self.true_peak, true_peak_linear(v))

    def _clip(self, c: int, col: np.ndarray) -> None:
        m = np.abs(col.astype(np.int64)) >= self.clip_level
        carry = self._run[c]
        counted = self._run_counted[c]
        if carry:
            m = np.concatenate([np.ones(carry, dtype=bool), m])
        if m.any():
            d = np.diff(np.concatenate([[0], m.view(np.int8), [0]]))
            starts = np.flatnonzero(d == 1)
            ends = np.flatnonzero(d == -1)
            lengths = ends - starts
            for s, ln in zip(starts, lengths, strict=True):
                if ln >= CLIP_RUN and not (s == 0 and carry and counted):
                    self.clipped_runs += 1
            trailing = int(lengths[-1]) if ends[-1] == len(m) else 0
        else:
            trailing = 0
        self._run[c] = min(trailing, CLIP_RUN)
        self._run_counted[c] = trailing >= CLIP_RUN

    # ----------------------------------------------------------------- result

    def finish(self) -> dict[str, Any]:
        """Close the stream: the unfinished tail becomes a block only when no full block exists."""
        if self._pending_frames:
            data = np.concatenate(self._pending)
            # (peaks and clipping always cover the tail; the DR blocks only when there is no full one)
            self._block(data, dr=not self.rms2[0] and len(data) >= 2)
        self._pending, self._pending_frames = [], 0
        per_channel: list[float | None] = []
        for c in range(self.channels):
            per_channel.append(_channel_dr(self.rms2[c], self.peaks[c]))
        live = [d for d in per_channel if d is not None]
        dr = _round_half_up(float(np.mean(live))) if live else None
        return {
            "dr": dr,
            "dr_channels": [None if d is None else round(d, 2) for d in per_channel],
            "blocks": len(self.rms2[0]),
            "peak_db": _r(to_db(self.sample_peak)),
            "true_peak_db": _r(to_db(max(self.true_peak, self.sample_peak))),
            "clipped_runs": self.clipped_runs,
        }


def _round_half_up(v: float) -> int:
    return int(math.floor(v + 0.5))


def _r(v: float | None) -> float | None:
    return None if v is None else round(v, 2)


def _channel_dr(rms2: list[float], peaks: list[float]) -> float | None:
    """DR of one channel from the per-block mean squares and peaks (see the module docstring)."""
    if not rms2:
        return None
    rms = np.sqrt(2.0 * np.asarray(rms2))  # the DR meter's RMS, +3 dB over the plain one
    n_top = max(1, int(len(rms) * TOP_FRACTION))
    top = np.sort(rms)[::-1][:n_top]
    rms_top = float(np.sqrt(np.mean(top**2)))
    pk = sorted(peaks, reverse=True)
    p2 = pk[1] if len(pk) > 1 else pk[0]
    if rms_top <= 0 or p2 <= 0:
        return None
    return 20 * math.log10(p2 / rms_top)


# ---------------------------------------------------------------------------- decoding


def measure_samples(arr: np.ndarray, sample_rate: int, bit_depth: int, chunk_frames: int | None = None) -> dict[str, Any]:
    """The whole measurement of an in-memory int32 ``(frames, channels)`` array (tests, small files)."""
    m = LevelMeter(sample_rate, arr.shape[1], bit_depth)
    step = chunk_frames or len(arr) or 1
    for i in range(0, len(arr), step):
        m.feed(arr[i : i + step])
    return m.finish()


_TP_RE = re.compile(r"True peak:\s*\n\s*Peak:\s*(-?inf|-?[\d.]+)\s*dBFS")
# one decode feeds both the PCM pipe (DR, peaks, clipping) and ffmpeg's ebur128 filter (true peak)
_GRAPH = "[0:a:0]asplit[a][b];[b]ebur128=peak=true:framelog=quiet[tp]"


def parse_true_peak(stderr: str) -> float | None:
    """The ``True peak`` of ebur128's summary in dBTP (1 decimal); ``None`` when absent or silent."""
    m = _TP_RE.search(stderr)
    if m is None or "inf" in m.group(1):
        return None
    return float(m.group(1))


def measure_file(
    path: Path,
    sample_rate: int,
    bit_depth: int,
    channels: int,
    registry: ProcessRegistry | None = None,
    cancel: threading.Event | None = None,
) -> dict[str, Any]:
    """Decode the whole track once with ffmpeg and measure it. The PCM goes to :class:`LevelMeter`; the
    same decode runs through ``ebur128=peak=true``, whose 4x oversampled true peak replaces the meter's
    own estimate (it is evaluated on every sample, which matters for clipped material)."""
    ch = max(1, channels or 2)
    cmd = [
        "ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-v", "info", *LOCAL_AUDIO, "-i", str(path), "-vn",
        "-filter_complex", _GRAPH,
        "-map", "[a]", "-f", "s32le", "-c:a", "pcm_s32le", "pipe:1",
        "-map", "[tp]", "-f", "null", "-",
    ]  # fmt: skip
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as exc:
        raise AnalysisError(Msg("analysis.start_failed", error=str(exc))) from exc
    if registry is not None:
        registry.add(proc, cancel)
    meter = LevelMeter(sample_rate, ch, bit_depth)
    frame_bytes = 4 * ch
    want = frame_bytes * max(1, meter.block // 2)
    err: list[bytes] = []
    assert proc.stdout is not None and proc.stderr is not None
    drain = threading.Thread(target=lambda: err.append(proc.stderr.read()), daemon=True)  # type: ignore[union-attr]
    drain.start()
    try:
        leftover = b""
        while True:
            if cancel is not None and cancel.is_set():
                proc.kill()
                raise InterruptedError
            buf = proc.stdout.read(want)
            if not buf:
                break
            buf = leftover + buf
            usable = len(buf) // frame_bytes * frame_bytes
            leftover = buf[usable:]
            if usable:
                meter.feed(np.frombuffer(buf[:usable], dtype="<i4").reshape(-1, ch))
        proc.wait()
        drain.join(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
        if registry is not None:
            registry.remove(proc)
    if cancel is not None and cancel.is_set():
        raise InterruptedError
    text = (err[0] if err else b"").decode(errors="replace")
    if proc.returncode != 0:
        if proc.returncode < 0:
            raise AnalysisError(Msg("analysis.signal", sig=-proc.returncode))
        tail = text.strip()[-300:]
        raise AnalysisError(raw(tail) if tail else Msg("analysis.ffmpeg_failed"))
    out = meter.finish()
    tp = parse_true_peak(text)
    if tp is not None:
        # never below the exact sample peak (ebur128 prints one decimal)
        out["true_peak_db"] = round(max(tp, out["peak_db"] if out["peak_db"] is not None else tp), 2)
    return out


# ---------------------------------------------------------------------------- aggregation


def album_levels(datas: list[dict[str, Any] | None]) -> dict[str, Any]:
    """Album DR (rounded mean of the track DRs), worst true peak and the clipping tally, from the
    analysis JSON of each finished track. Tracks without levels (old analyses) are ignored."""
    drs: list[int] = []
    tps: list[float] = []
    over = 0
    clip_tracks = 0
    worst_clip = 0
    for d in datas:
        lv = (d or {}).get("levels")
        if not lv:
            continue
        if lv.get("dr") is not None:
            drs.append(int(lv["dr"]))
        tp = lv.get("true_peak_db")
        if tp is not None:
            tps.append(float(tp))
            if tp > TP_WARN_DBTP:
                over += 1
        runs = int(lv.get("clipped_runs") or 0)
        if runs > CLIP_WARN_RUNS:
            clip_tracks += 1
        worst_clip = max(worst_clip, runs)
    return {
        "dr": _round_half_up(sum(drs) / len(drs)) if drs else None,
        "dr_tracks": len(drs),
        "worst_tp_db": max(tps) if tps else None,
        "tp_over_tracks": over,
        "clip_tracks": clip_tracks,
        "worst_clip_runs": worst_clip,
    }
