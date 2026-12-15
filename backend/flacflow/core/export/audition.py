"""Render one plan row through the export encoders using pipes only."""

from __future__ import annotations

import contextlib
import io
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path

import mutagen

from ...db.models import EncoderProfile, Track
from ...i18n import fail
from ..audio_window import MAX_PCM_BYTES, WINDOW_SECONDS
from ..media_input import LOCAL_AUDIO
from . import flac_lite, lossy_encoder, mp3_encoder, profiles

MAX_BYTES = 96 * 1024 * 1024
TIMEOUT = 150


@dataclass(frozen=True)
class Preview:
    commands: list[list[str]]
    codec: str
    transport: str
    mime: str = ""
    transport_decoder: list[str] | None = None

    @property
    def playback_commands(self) -> list[list[str]]:
        return [*self.commands, self.transport_decoder] if self.transport_decoder else self.commands

    def sample_rate(self, data: bytes) -> int | None:
        # LAME can choose a different rate from its input at low bitrates.
        with contextlib.suppress(mutagen.MutagenError):
            audio = mutagen.File(io.BytesIO(data))
            if audio is not None:
                return getattr(audio.info, "sample_rate", None) or (48000 if self.transport == "Opus" else None)
        return None


def source_codec(track: Track) -> str:
    if not track.lossy:
        return "FLAC"
    return {"mp3": "MP3", "aac": "AAC", "opus": "Opus", "vorbis": "Vorbis"}.get(track.codec or "", "")


def uses_encoder(track: Track, destination: str, cfgs: dict) -> bool:
    if destination == "flac" or track.lossy:
        return False
    return destination != "flac_lite" or flac_lite.decide(
        cfgs[destination], track.sample_rate, track.bit_depth,
    ).convert


def pipeline(
    src: Path, track: Track, destination: str, cfgs: dict, encoder: EncoderProfile | None
) -> Preview:
    rate, depth, channels = track.sample_rate, track.bit_depth, track.channels
    if not uses_encoder(track, destination, cfgs):
        return Preview([], "", source_codec(track))
    if destination == "mp3":
        if encoder is None:
            raise fail(409, "plan.no_mp3_encoder")
        return Preview([
            mp3_encoder.ffmpeg_args(src, rate, channels),
            ["lame", "--quiet", "--nohist", *profiles.lame_args(encoder), "-", "-"],
        ], "MP3", "MP3", "audio/mpeg")
    if destination == "flac_lite":
        cfg = cfgs[destination]
        decision = flac_lite.decide(cfg, rate, depth)
        return Preview([flac_lite.ffmpeg_args(src, Path("-"), cfg, decision)], "FLAC", "FLAC", "audio/flac")

    phone = cfgs["opus"]
    args = lossy_encoder.ffmpeg_args(src, Path("-"), phone, rate, channels, depth)
    if phone.codec == "opus":
        return Preview([args], "Opus", "Opus", "audio/ogg")
    # A non-seekable MP4 needs fragments. Decode the actual encoded packets and
    # transport them losslessly so playback does not require browser ALAC/AAC.
    args[-3:] = ["-movflags", "+empty_moov+frag_keyframe", "-f", "mp4", "-"]
    decode = ["ffmpeg", "-nostdin", "-v", "error", *LOCAL_AUDIO, "-i", "pipe:0", "-map", "0:a:0",
              "-c:a", "flac", "-sample_fmt", "s32", "-f", "flac", "-"]
    return Preview([args], phone.codec.upper(), "FLAC", "audio/flac", decode)


def render_window(
    preview: Preview, start: float, length: float, rate: int, channels: int, cancel: threading.Event,
) -> bytes:
    """Run the same encoder from the start, buffering only the requested decoded passage."""
    first, *rest = preview.commands
    after_input = first.index("-i") + 2
    # Keep two seconds of encoder look-ahead after the requested audio so the end
    # of the comparison does not encounter the end of the preview input.
    first = [*first[:after_input], "-t", f"{start + length + 2:.6f}", *first[after_input:]]
    # The streaming LAME output has no Xing/LAME gapless header. The fragmented
    # MP4 used for AAC has no edit list. Remove their priming at the decoded rate
    # before resampling. FFmpeg already honors Opus pre-skip.
    priming = {"MP3": 1105, "AAC": 1024}.get(preview.codec, 0)
    frame = round(start * rate)
    frames = round(length * rate)
    if length > WINDOW_SECONDS or frames * channels * 4 > MAX_PCM_BYTES:
        raise fail(413, "audition.window_large")
    trim = (f"atrim=start_sample={priming},asetpts=N/SR/TB,aresample={rate},"
            f"atrim=start_sample={frame}:end_sample={frame + frames}")
    pcm = [
        "ffmpeg", "-nostdin", "-v", "error", *LOCAL_AUDIO, "-i", "pipe:0", "-map", "0:a:0", "-af", trim,
        "-ac", str(channels), "-f", "f32le", "-c:a", "pcm_f32le", "-",
        # Drain the rest of the bounded input after the final output frame.
        # Otherwise FFmpeg can close its input early and break the encoder pipe.
        "-map", "0:a:0", "-c:a", "copy", "-f", "null", "-",
    ]
    return render([first, *rest, pcm], cancel, limit=MAX_PCM_BYTES)


def render(commands: list[list[str]], cancel: threading.Event, *, limit: int | None = None) -> bytes:
    max_bytes = MAX_BYTES if limit is None else limit
    procs: list[subprocess.Popen] = []
    expired = threading.Event()

    def stop() -> None:
        for proc in procs:
            with contextlib.suppress(OSError):
                proc.kill()

    def watch() -> None:
        for _ in range(TIMEOUT * 5):
            if cancel.is_set():
                break
            if done.wait(0.2):
                return
        expired.set()
        stop()

    done = threading.Event()
    watcher = threading.Thread(target=watch, daemon=True)
    try:
        for command in commands:
            previous = procs[-1].stdout if procs else None
            proc = subprocess.Popen(command, stdin=previous or subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            procs.append(proc)
            if previous:
                previous.close()
        watcher.start()
        output = procs[-1].stdout
        assert output is not None
        data = output.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise fail(413, "audition.large")
        if any(p.wait() != 0 for p in reversed(procs)) or expired.is_set() or not data:
            raise fail(422, "audition.failed")
        return data
    except (OSError, subprocess.SubprocessError) as exc:
        raise fail(422, "audition.failed") from exc
    finally:
        done.set()
        if watcher.ident is not None:
            watcher.join()
        stop()
        for proc in procs:
            if proc.stdout:
                proc.stdout.close()
            proc.wait()
