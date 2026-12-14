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
from . import flac_lite, lossy_encoder, mp3_encoder, profiles

MAX_BYTES = 96 * 1024 * 1024
TIMEOUT = 150


@dataclass(frozen=True)
class Preview:
    commands: list[list[str]]
    codec: str
    transport: str
    mime: str = ""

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


def pipeline(
    src: Path, track: Track, destination: str, cfgs: dict, encoder: EncoderProfile | None
) -> Preview:
    rate, depth, channels = track.sample_rate, track.bit_depth, track.channels
    if destination == "flac" or track.lossy:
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
        if not decision.convert:
            return Preview([], "", "FLAC")
        return Preview([flac_lite.ffmpeg_args(src, Path("-"), cfg, decision)], "FLAC", "FLAC", "audio/flac")

    phone = cfgs["opus"]
    args = lossy_encoder.ffmpeg_args(src, Path("-"), phone, rate, channels, depth)
    if phone.codec == "opus":
        return Preview([args], "Opus", "Opus", "audio/ogg")
    # A non-seekable MP4 needs fragments. Decode the actual encoded packets and
    # transport them losslessly so playback does not require browser ALAC/AAC.
    args[-3:] = ["-movflags", "+empty_moov+frag_keyframe", "-f", "mp4", "-"]
    decode = ["ffmpeg", "-nostdin", "-v", "error", "-i", "-", "-map", "0:a:0",
              "-c:a", "flac", "-sample_fmt", "s32", "-f", "flac", "-"]
    return Preview([args, decode], phone.codec.upper(), "FLAC", "audio/flac")


def render(commands: list[list[str]], cancel: threading.Event) -> bytes:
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
        data = output.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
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
