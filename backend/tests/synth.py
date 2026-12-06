"""Synthetic audio for the analysis tests (numpy -> raw PCM -> ffmpeg -> FLAC)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np


def white(sr: int, seconds: float, seed: int = 1, ch: int = 2) -> np.ndarray:
    return np.random.default_rng(seed).standard_normal((int(sr * seconds), ch))


def shaped(x: np.ndarray, sr: int, power: float = 1.0) -> np.ndarray:
    """Colour white noise so the PSD falls like 1/f**power (1 = pink)."""
    n = len(x)
    spec = np.fft.rfft(x, axis=0)
    f = np.fft.rfftfreq(n, 1 / sr)
    f[0] = f[1]
    return np.fft.irfft(spec / (f[:, None] ** (power / 2)), n=n, axis=0)


def lowpass(x: np.ndarray, sr: int, fc: float, width: float = 60.0) -> np.ndarray:
    """Near brick-wall low-pass in the frequency domain (``width`` Hz raised-cosine edge)."""
    n = len(x)
    spec = np.fft.rfft(x, axis=0)
    f = np.fft.rfftfreq(n, 1 / sr)
    gain = np.clip((fc - f) / width + 0.5, 0, 1)
    gain = 0.5 - 0.5 * np.cos(np.pi * gain)
    return np.fft.irfft(spec * gain[:, None], n=n, axis=0)


def music_like(sr: int, seconds: float, seed: int = 3, cutoff: float | None = None) -> np.ndarray:
    """Pink-ish noise with a slow amplitude envelope, bursts and silence gaps."""
    x = shaped(white(sr, seconds, seed), sr, 1.6)
    t = np.arange(len(x)) / sr
    env = 0.55 + 0.45 * np.sin(2 * np.pi * 0.7 * t) ** 2
    env *= np.where((t % 3.0) > 2.6, 0.02, 1.0)  # quiet gaps
    x = x * env[:, None]
    if cutoff:
        x = lowpass(x, sr, cutoff)
    return x


def normalize(x: np.ndarray, peak_db: float = -3.0) -> np.ndarray:
    return x / np.max(np.abs(x)) * 10 ** (peak_db / 20)


def write_flac(path: Path, x: np.ndarray, sr: int, bits: int = 24, pad_to_24_from: int | None = None) -> Path:
    """Quantise ``x`` (float, +-1) to ``bits`` and write a FLAC; ``pad_to_24_from=16`` quantises to
    16 bit first and stores the result as 24 bit (zeroed low byte)."""
    q = pad_to_24_from or bits
    scale = 2 ** (q - 1)
    ints = np.clip(np.round(x * (scale - 1)), -scale, scale - 1).astype(np.int64)
    if q != bits:
        ints = ints << (bits - q)
    if bits == 16:
        raw, fmt, extra = ints.astype("<i2").tobytes(), "s16le", ["-sample_fmt", "s16"]
    else:
        raw = (ints << 8).astype("<i4").tobytes()  # 24-bit left-justified in 32
        fmt, extra = "s32le", ["-sample_fmt", "s32", "-bits_per_raw_sample", "24"]
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", fmt, "-ar", str(sr), "-ac",
         str(x.shape[1]), "-i", "-", "-c:a", "flac", *extra, str(path)],
        input=raw, check=True,
    )  # fmt: skip
    return path
