"""Fixtures for the other lossless / DSD sources (DESIGN 17.2): files made with ffmpeg at test time
and a minimal DSF writer (ffmpeg has no DSD muxer)."""

from __future__ import annotations

import struct
import subprocess
from pathlib import Path


def ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *args], check=True, stdin=subprocess.DEVNULL)


def _meta(tags: dict[str, str]) -> list[str]:
    out: list[str] = []
    for k, v in tags.items():
        out += ["-metadata", f"{k}={v}"]
    return out


def sine(rate: int, seconds: float, freq: int = 440) -> list[str]:
    return ["-f", "lavfi", "-i", f"sine=frequency={freq}:duration={seconds}:sample_rate={rate}"]


def make_wav(path: Path, rate=44100, codec="pcm_s16le", seconds=0.4, tags=None, id3=True, freq=440) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg(*sine(rate, seconds, freq), "-ac", "2", "-c:a", codec, *_meta(tags or {}),
           "-write_id3v2", "1" if id3 else "0", str(path))
    return path


def make_aiff(path: Path, rate=44100, codec="pcm_s16be", seconds=0.4, tags=None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg(*sine(rate, seconds), "-ac", "2", "-c:a", codec, *_meta(tags or {}), "-write_id3v2", "1", str(path))
    return path


def make_m4a(path: Path, codec="alac", rate=44100, seconds=0.4, tags=None, cover: bytes | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    extra: list[str] = []
    cover_in: list[str] = []
    if cover:
        jpg = path.with_suffix(".cover.jpg")
        jpg.write_bytes(cover)
        cover_in = ["-i", str(jpg)]
        extra = ["-map", "0:a", "-map", "1:v", "-c:v", "copy", "-disposition:v:0", "attached_pic"]
    ffmpeg(*sine(rate, seconds), *cover_in, *extra, "-ac", "2", "-c:a", codec, *_meta(tags or {}), str(path))
    if cover:
        path.with_suffix(".cover.jpg").unlink()
    return path


def make_dsf(path: Path, rate: int = 2822400, seconds: float = 0.5, channels: int = 2, id3: bool = False,
             title: str = "Silence", track: str = "1/1") -> Path:
    """A valid DSF holding DSD silence (0x69 pattern), ``rate`` being the DSD bit rate."""
    block = 4096
    bits = int(rate * seconds)
    per_ch = (bits // 8 // block + 1) * block
    body = bytearray()
    for _ in range(per_ch // block):
        for _c in range(channels):
            body += bytes([0x69]) * block
    fmt = struct.pack("<4sQIIIIIIQII", b"fmt ", 52, 1, 0, 2 if channels == 2 else 1, channels, rate, 1, bits, block, 0)
    data = struct.pack("<4sQ", b"data", 12 + len(body)) + bytes(body)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(struct.pack("<4sQQQ", b"DSD ", 28, 28 + len(fmt) + len(data), 0) + fmt + data)
    if id3:
        from mutagen.dsf import DSF
        from mutagen.id3 import TALB, TIT2, TPE1, TRCK

        f = DSF(path)
        f.add_tags()
        f.tags.add(TIT2(encoding=3, text=title))
        f.tags.add(TPE1(encoding=3, text="DSD Artist"))
        f.tags.add(TALB(encoding=3, text="DSD Album"))
        f.tags.add(TRCK(encoding=3, text=track))
        f.save()
    return path


# ---- lossy sources (DESIGN 18.15)


def make_mp3(path: Path, tags: dict[str, str] | None = None, cover: bytes | None = None, mode: str = "cbr320",
             v1: bool = False, seconds: float = 0.6, freq: int = 440, id3_version: int = 3) -> Path:
    """An MP3 made by ``lame`` (``cbr320`` | ``v0`` | ``abr``), with ID3 tags (v2.3 by default, as many shops write
    them) and an optional front cover."""
    from mutagen.id3 import APIC, ID3, TALB, TDRC, TIT2, TPE1, TPOS, TRCK, TXXX, TYER

    path.parent.mkdir(parents=True, exist_ok=True)
    wav = path.with_suffix(".tmp.wav")
    ffmpeg(*sine(44100, seconds, freq), "-ac", "2", "-c:a", "pcm_s16le", str(wav))
    args = {"cbr320": ["--cbr", "-b", "320"], "v0": ["-V0"], "abr": ["--abr", "192"]}[mode]
    subprocess.run(["lame", "--quiet", *args, str(wav), str(path)], check=True, stdin=subprocess.DEVNULL)
    wav.unlink()
    id3 = ID3()
    t = tags or {}
    frames = {"title": TIT2, "artist": TPE1, "album": TALB, "track": TRCK, "disc": TPOS}
    for k, f in frames.items():
        if k in t:
            id3.add(f(encoding=1, text=[t[k]]))
    if "date" in t:
        id3.add((TYER if id3_version == 3 else TDRC)(encoding=1, text=[t["date"]]))
    for k, v in t.items():
        if k.startswith("txxx:"):
            id3.add(TXXX(encoding=1, desc=k[5:], text=[v]))
    if cover:
        id3.add(APIC(encoding=1, mime="image/jpeg", type=3, desc="", data=cover))
    id3.save(path, v2_version=id3_version, v1=2 if v1 else 0)
    return path


def make_opus(path: Path, tags: dict[str, str] | None = None, cover: bytes | None = None, seconds: float = 0.6,
              freq: int = 440) -> Path:
    """An Opus file (libopus 96 kbps); a ``.ogg`` name makes an Ogg Opus with the generic extension."""
    from mutagen.oggopus import OggOpus

    from flacflow.core.export.images import PreparedImage
    from flacflow.core.export.lossy_encoder import picture_block

    path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg(*sine(48000, seconds, freq), "-ac", "2", "-c:a", "libopus", "-b:a", "96k", "-map_metadata", "-1",
           "-f", "opus", str(path))
    f = OggOpus(path)
    f.tags.clear()
    for k, v in (tags or {}).items():
        f.tags.append((k, v))
    if cover:
        f.tags.append(("METADATA_BLOCK_PICTURE", picture_block(PreparedImage(cover, "image/jpeg", 64, 64, 24))))
    f.save()
    return path


def make_vorbis(path: Path, tags: dict[str, str] | None = None, seconds: float = 0.6) -> Path:
    """An Ogg Vorbis file (the experimental ffmpeg encoder: libvorbis is not always built in)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg(*sine(44100, seconds), "-ac", "2", "-c:a", "vorbis", "-strict", "-2", "-q:a", "4", *_meta(tags or {}),
           "-f", "ogg", str(path))
    return path
