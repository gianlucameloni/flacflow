"""Local, approximate matches between recordings, including lossy encodings."""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path

import numpy as np

from ...i18n import Msg
from ..export.mp3_encoder import ProcessRegistry
from ..media_input import LOCAL_AUDIO
from .audio import AudioCompareError


def fingerprint(path: Path, registry: ProcessRegistry, cancel: threading.Event) -> np.ndarray | None:
    """Compare changes in band energy, ignoring overall gain and static EQ."""
    cmd = [
        "ffmpeg", "-nostdin", "-v", "error", *LOCAL_AUDIO, "-i", str(path), "-map", "0:a:0", "-vn",
        "-t", "30", "-ar", "8000", "-ac", "1", "-f", "f32le", "-",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    registry.add(proc, cancel)
    try:
        data, err = proc.communicate()
    finally:
        registry.remove(proc)
    if cancel.is_set():
        raise InterruptedError
    if proc.returncode or err:
        raise AudioCompareError(Msg("verify.decode_failed", name=path.name, error=err.decode(errors="replace")[-200:]))
    return signature(np.frombuffer(data, dtype="<f4"))


def signature(samples: np.ndarray) -> np.ndarray | None:
    # 128 ms Hann windows with a 32 ms hop. Ignore very short and silent excerpts.
    if samples.size < 24000 or not np.isfinite(samples).all() or np.max(np.abs(samples)) < 1e-5:
        return None
    frames = np.lib.stride_tricks.sliding_window_view(samples, 1024)[::256]
    power = np.abs(np.fft.rfft(frames * np.hanning(1024))) ** 2
    edges = np.geomspace(10, 480, 20).astype(int)
    energy = np.add.reduceat(power, edges, axis=1)[:, :-1]
    bands = np.log(energy + energy.max() * 1e-5 + 1e-16)
    bands -= bands.mean(axis=0)
    bands -= bands.mean(axis=1, keepdims=True)
    if np.mean(bands ** 2) < 0.002:
        return None
    return bands.astype(np.float32)


def similarity(a: np.ndarray, b: np.ndarray) -> float:
    # Allow for encoder padding. Neighbouring frames overlap enough for sub-hop offsets.
    best = 0.0
    for lag in range(-5, 6):
        x, y = a[max(lag, 0):], b[max(-lag, 0):]
        n = min(len(x), len(y))
        x, y = x[:n], y[:n]
        norm = float(np.sqrt(np.sum(x * x) * np.sum(y * y)))
        if norm:
            best = max(best, float(np.sum(x * y)) / norm)
    return min(best, 1.0)
