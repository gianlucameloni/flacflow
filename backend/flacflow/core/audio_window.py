"""Read a bounded piece of a playable file as a complete float PCM WAV."""

from __future__ import annotations

import struct
import subprocess
from pathlib import Path

from fastapi.responses import Response

from ..i18n import fail
from .media_input import LOCAL_AUDIO
from .procgate import ProcessGate

WINDOW_SECONDS = 24
MAX_PCM_BYTES = 32 * 1024 * 1024


def read_audio_window(
    path: Path, start: float, rate: int, *, channels: int = 2, gate: ProcessGate, length: float = WINDOW_SECONDS,
) -> Response:
    """Decode from the requested media time. Playback-only routes resolve and authorize the file."""
    channels = max(1, min(8, channels or 2))
    stride = channels * 4
    seconds = min(length, MAX_PCM_BYTES // (rate * stride))
    # Seeking directly into a short FLAC without a seek table can yield an
    # empty stream on FFmpeg 7. Decode the first seconds normally. For later
    # windows keep the fast demuxer seek and trim the final second after decode.
    coarse = max(0.0, start - 1.0)
    seek = ["-ss", f"{coarse:.6f}"] if coarse else []
    cmd = [
        "ffmpeg", "-nostdin", "-v", "error", *seek, *LOCAL_AUDIO, "-i", str(path), "-ss", f"{start - coarse:.6f}",
        "-map", "0:a:0", "-vn", "-sn", "-dn", "-t", f"{seconds:.6f}", "-ar", str(rate),
        "-ac", str(channels), "-f", "f32le", "-c:a", "pcm_f32le", "-",
    ]
    with gate.slot(timeout=0.1) as available:
        if not available:
            raise fail(503, "player_spectrum.busy")
        try:
            decoded = subprocess.run(cmd, capture_output=True, timeout=15, check=True).stdout
        except (OSError, subprocess.SubprocessError) as exc:
            raise fail(422, "player_spectrum.window_failed") from exc
    return pcm_window(decoded, start, rate, channels)


def pcm_window(decoded: bytes, start: float, rate: int, channels: int) -> Response:
    stride = channels * 4
    if not decoded or len(decoded) > MAX_PCM_BYTES or len(decoded) % stride:
        raise fail(422, "player_spectrum.window_failed")

    # FFmpeg cannot fill RIFF sizes on a pipe. Wrap the bounded PCM in a seekable WAV here.
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sII4sI",
        b"RIFF", len(decoded) + 48, b"WAVE",
        b"fmt ", 16, 3, channels, rate, rate * stride, stride, 32,
        b"fact", 4, len(decoded) // stride,
        b"data", len(decoded),
    )
    return Response(
        header + decoded, media_type="audio/wav",
        headers={"Cache-Control": "private, no-store", "X-Audio-Window-Start": f"{start:.6f}"},
    )
