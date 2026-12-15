"""Audio comparison: decode, align, residual / SNR vs the source, loudness, spectra.

Method
    1. ``reference``, FlacFlow's output and the source FLAC are decoded by ffmpeg to float32 raw files
       at one common sample rate (the output's: the encoder rule 96/192 -> 48, 88.2/176.4 -> 44.1 for
       the source) and channel count (min(source channels, 2)); the MP3 (and Opus/AAC) decoder honours the LAME
       gapless delay/padding, so the signals are normally already aligned;
    2. each MP3 is fine-aligned to the source by FFT cross-correlation (integer lag within
       +-``MAX_LAG`` samples) on a loud mid-track segment: this also absorbs an offset when the
       reference has no gapless info;
    3. over the common aligned region (edges trimmed) everything is computed in chunks from
       memory-mapped files, so memory stays bounded for long tracks.
"""

from __future__ import annotations

import math
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any

import numpy as np

from ...i18n import LocalizedError, Msg, raw
from .. import replaygain as rgm
from ..analysis import find_cutoff, plan_windows, power_spectrum
from ..export.mp3_encoder import ProcessRegistry, has_soxr, target_sample_rate
from ..media_input import LOCAL_AUDIO

MAX_LAG = 4096  # samples, half-width of the fine alignment search
SEGMENT_SECONDS = 10.0
EDGE_TRIM = 2048  # samples ignored at both ends of the common region
CHUNK = 1 << 19
DISPLAY_BANDS = 120
DISPLAY_FMIN = 40.0


class AudioCompareError(LocalizedError, RuntimeError):
    pass


def decode_f32(
    path: Path, out: Path, rate: int, channels: int,
    registry: ProcessRegistry | None, cancel: threading.Event | None,
) -> int:
    """Decode ``path`` to raw f32le at ``rate``/``channels``; returns the number of frames."""
    opts = [f"osr={rate}"]
    if has_soxr():
        opts.append("resampler=soxr")
    cmd = [
        "ffmpeg", "-nostdin", "-hide_banner", "-v", "error", *LOCAL_AUDIO, "-i", str(path), "-map", "0:a:0",
        "-vn", "-sn", "-dn", "-af", "aresample=" + ":".join(opts), "-ac", str(channels),
        "-f", "f32le", "-y", str(out),
    ]  # fmt: skip
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if registry is not None:
        registry.add(p, cancel)
    try:
        _, err = p.communicate()
    finally:
        if registry is not None:
            registry.remove(p)
    if cancel is not None and cancel.is_set():
        raise InterruptedError
    if p.returncode != 0:
        tail = err.decode(errors="replace").strip()[-300:]
        raise AudioCompareError(raw(tail) if tail else Msg("analysis.ffmpeg_failed"))
    return out.stat().st_size // (4 * channels)


def _mm(path: Path, channels: int) -> np.ndarray:
    n = path.stat().st_size // (4 * channels)
    if n == 0:
        return np.zeros((0, channels), dtype=np.float32)
    return np.memmap(path, dtype="<f4", mode="r", shape=(n, channels))


def best_lag(src: np.ndarray, other: np.ndarray, rate: int, max_lag: int = MAX_LAG) -> tuple[int, float]:
    """Lag ``k`` such that ``other[i + k]`` best matches ``src[i]``, and a 0..1 confidence."""
    n = min(len(src), len(other))
    if n < 64:
        return 0, 0.0
    w = min(max_lag, n // 8)
    seg = int(min(SEGMENT_SECONDS * rate, max(32, n - 2 * w - 2)))
    best: tuple[float, int] | None = None
    cands = []
    for frac in (0.5, 0.3, 0.7):
        p = int(frac * n - seg / 2)
        p = max(w, min(p, len(src) - seg, len(other) - seg - w))
        if p < w or p + seg > len(src):
            continue
        a = np.asarray(src[p : p + seg], dtype=np.float64).mean(axis=1)
        cands.append((float(np.sum(a * a)), p, a))
    if not cands:
        return 0, 0.0
    energy, p, a = max(cands, key=lambda c: c[0])
    if energy < 1e-9:
        return 0, 0.0
    b = np.asarray(other[p - w : p + seg + w], dtype=np.float64).mean(axis=1)
    size = 1 << int(math.ceil(math.log2(len(a) + len(b))))
    c = np.fft.irfft(np.fft.rfft(b, size) * np.conj(np.fft.rfft(a, size)), size)[: 2 * w + 1]
    k = int(np.argmax(c))
    eb = float(np.sum(b[k : k + len(a)] ** 2))
    conf = float(c[k] / math.sqrt(energy * eb)) if eb > 0 else 0.0
    best = (conf, k - w)
    return best[1], max(0.0, min(1.0, conf))


def _db(x: float) -> float | None:
    return round(10 * math.log10(x), 2) if x > 0 else None


def log_bands(rate: int) -> np.ndarray:
    return np.geomspace(DISPLAY_FMIN, rate / 2 * 0.999, DISPLAY_BANDS + 1)


def display_spectrum(windows: list[np.ndarray], rate: int) -> list[float | None] | None:
    """Mean power spectrum (dB, white-noise-equivalent) in ``DISPLAY_BANDS`` log-spaced bands."""
    shortest = min((len(w) for w in windows), default=0)
    nperseg = 8192
    while nperseg > 256 and nperseg > shortest:
        nperseg //= 2
    if shortest < nperseg:
        return None
    win = np.hanning(nperseg + 1)[:-1]
    wn = float(np.sum(win**2))
    acc = np.zeros(nperseg // 2 + 1)
    cnt = 0
    for w in windows:
        for ch in range(min(w.shape[1], 2)):
            x = w[:, ch].astype(np.float64)
            seg = np.lib.stride_tricks.sliding_window_view(x, nperseg)[:: nperseg // 2]
            p = np.abs(np.fft.rfft(seg * win, axis=1)) ** 2 / wn
            acc += p.sum(axis=0)
            cnt += len(seg)
    if cnt == 0:
        return None
    acc /= cnt
    f = np.fft.rfftfreq(nperseg, 1 / rate)
    edges = log_bands(rate)
    out: list[float | None] = []
    for lo, hi in zip(edges[:-1], edges[1:], strict=True):
        m = (f >= lo) & (f < hi)
        if not m.any():
            i = int(np.argmin(np.abs(f - (lo * hi) ** 0.5)))
            v = acc[i]
        else:
            v = acc[m].mean()
        out.append(round(10 * math.log10(max(v, 1e-30)), 1))
    return out


def band_centres(rate: int) -> list[float]:
    e = log_bands(rate)
    return [round(float((a * b) ** 0.5), 1) for a, b in zip(e[:-1], e[1:], strict=True)]


def _loudness(path: Path, registry: ProcessRegistry | None, cancel: threading.Event | None) -> dict[str, Any]:
    try:
        m = rgm.measure_track(path, registry, cancel)
    except rgm.MeasureError:
        return {"lufs": None, "true_peak_db": None}
    peak = m["peak"]
    return {
        "lufs": round(m["i"], 2) if m["i"] is not None else None,
        "true_peak_db": round(20 * math.log10(peak), 2) if peak and peak > 0 else None,
    }


def _slice_windows(arrs: dict[str, np.ndarray], lo: int, hi: int, rate: int) -> dict[str, list[np.ndarray]]:
    out: dict[str, list[np.ndarray]] = {k: [] for k in arrs}
    for start, length in plan_windows((hi - lo) / rate):
        a = lo + int(start * rate)
        b = min(hi, a + int(length * rate))
        for k, arr in arrs.items():
            out[k].append(np.asarray(arr[a:b], dtype=np.float32))
    return out


def _cutoff(windows: list[np.ndarray], rate: int) -> dict[str, Any] | None:
    ints = [np.clip(w * 2147483647.0, -2147483648, 2147483647).astype(np.int32) for w in windows]
    sp = power_spectrum(ints, rate)
    if sp is None:
        return None
    c = find_cutoff(sp, rate)
    return {"cutoff_hz": c.get("cutoff_hz"), "brick_wall": c.get("brick_wall"), "floor_db": c.get("floor_db")}


def estimate_decode_bytes(seconds: float, rate: int, channels: int) -> int:
    """Disk needed by the three float32 decodes (src, ref, ours) of a track."""
    return int(seconds * rate) * channels * 4 * 3


def analyse_pcm(
    src: Path, ref: Path, ours: Path, work: Path, src_rate: int, src_channels: int,
    registry: ProcessRegistry | None = None, cancel: threading.Event | None = None,
    rate: int | None = None, seconds: float | None = None,
) -> dict[str, Any]:
    """Full metric set for ``ref`` vs ``ours`` against ``src`` (any format ffmpeg reads).

    The signals are decoded to float32 temp files (3 of them) at ``rate`` (default: the encoder's
    rule, <= 48 kHz); when ``seconds`` is given the free space of the temp dir is checked first."""
    rate = rate or target_sample_rate(src_rate)
    ch = max(1, min(src_channels, 2))
    work.mkdir(parents=True, exist_ok=True)
    if seconds:
        need = estimate_decode_bytes(seconds, rate, ch)
        free = shutil.disk_usage(work).free
        if need > free:
            raise AudioCompareError(Msg("cmp.audio_no_space", need=need // 2**20, free=free // 2**20))
    files = {"src": work / "src.f32", "ref": work / "ref.f32", "ours": work / "ours.f32"}
    try:
        for name, p in (("src", src), ("ref", ref), ("ours", ours)):
            decode_f32(p, files[name], rate, ch, registry, cancel)
        s, r, o = (_mm(files[k], ch) for k in ("src", "ref", "ours"))
        lag_r, conf_r = best_lag(s, r, rate)
        lag_o, conf_o = best_lag(s, o, rate)
        lo = max(0, -lag_r, -lag_o) + EDGE_TRIM
        hi = min(len(s), len(r) - lag_r, len(o) - lag_o) - EDGE_TRIM
        out: dict[str, Any] = {
            "rate": rate, "channels": ch,
            "samples": {"src": len(s), "ref": len(r), "ours": len(o)},
            "alignment": {"ref_lag": lag_r, "ours_lag": lag_o, "ref_confidence": round(conf_r, 3),
                          "ours_confidence": round(conf_o, 3), "max_lag": MAX_LAG},
        }  # fmt: skip
        if hi - lo < 1024:
            raise AudioCompareError(Msg("cmp.audio_too_short"))
        sums = dict.fromkeys(("s", "r", "o", "re", "oe", "ro"), 0.0)
        maxdiff = 0.0
        for a in range(lo, hi, CHUNK):
            b = min(hi, a + CHUNK)
            cs = np.asarray(s[a:b], dtype=np.float64)
            cr = np.asarray(r[a + lag_r : b + lag_r], dtype=np.float64)
            co = np.asarray(o[a + lag_o : b + lag_o], dtype=np.float64)
            sums["s"] += float(np.sum(cs * cs))
            sums["r"] += float(np.sum(cr * cr))
            sums["o"] += float(np.sum(co * co))
            sums["re"] += float(np.sum((cr - cs) ** 2))
            sums["oe"] += float(np.sum((co - cs) ** 2))
            d = cr - co
            sums["ro"] += float(np.sum(d * d))
            maxdiff = max(maxdiff, float(np.max(np.abs(d))))
        n = (hi - lo) * ch
        snr = lambda e: _db(sums["s"] / e) if e > 0 else None  # noqa: E731
        out["metrics"] = {
            "region_seconds": round((hi - lo) / rate, 2),
            "signal_rms_db": _db(sums["s"] / n),
            "snr_ref_db": snr(sums["re"]),
            "snr_ours_db": snr(sums["oe"]),
            "null_residual_dbfs": _db(sums["ro"] / n),
            "null_residual_rel_db": _db(sums["ro"] / sums["s"]) if sums["s"] > 0 else None,
            "null_max_abs": round(maxdiff, 6),
            "identical_pcm": sums["ro"] == 0.0,
        }
        out["loudness"] = {k: _loudness(p, registry, cancel) for k, p in (("src", src), ("ref", ref), ("ours", ours))}
        # spectra on the aligned region (same positions for the three signals)
        shifted = {
            "src": s,
            "ref": _Shift(r, lag_r),
            "ours": _Shift(o, lag_o),
        }
        wins = _slice_windows(shifted, lo, hi, rate)  # type: ignore[arg-type]
        out["spectrum"] = {
            "freqs": band_centres(rate),
            "ref": display_spectrum(wins["ref"], rate),
            "ours": display_spectrum(wins["ours"], rate),
            "src": display_spectrum(wins["src"], rate),
        }
        out["cutoff"] = {k: _cutoff(wins[k], rate) for k in ("ref", "ours", "src")}
        return out
    finally:
        for p in files.values():
            p.unlink(missing_ok=True)


class _Shift:
    """View of ``arr`` read at ``i + lag``."""

    def __init__(self, arr: np.ndarray, lag: int) -> None:
        self.arr, self.lag = arr, lag

    def __getitem__(self, sl: slice) -> np.ndarray:
        return self.arr[sl.start + self.lag : sl.stop + self.lag]
