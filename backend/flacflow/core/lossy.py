"""Lossy sources (MP3, AAC, Opus, Vorbis) as workspace sources (DESIGN 18.15).

A lossy file is loaded AS IT IS: no conversion, no staging copy, never re-encoded. Its tags are read into
the same normalized Vorbis-style keys as every other source (so rules, grid, Edit panel and covers work
unchanged), its covers (``APIC`` / ``covr`` / ``METADATA_BLOCK_PICTURE``) become pictures, and what is known
about the stream (codec, bitrate, CBR/VBR/V-preset) is kept on the track for the album view.

At export such a track is only copied: its audio bytes are untouched, its tags and cover are rewritten with
the destination's writer. This module also holds the pure checks that decide where a lossy track may go
(``destination_ok``) and the digest of the *audio payload* of a file (``payload_digest``), which is what the
post-export verification compares: the bytes of the MPEG frames of an MP3 (ID3v2/ID3v1/APE stripped), the
``mdat`` of an MP4, and for Ogg (Opus / Vorbis) the ffmpeg decode of the stream hashed as PCM.
"""

from __future__ import annotations

import base64
import hashlib
import re
import shutil
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mutagen.flac import Picture

from . import tags as T
from .convert import _finish, _id3_to_tags, _mp4_covers
from .export.lossy_encoder import atoms_to_tags
from .scan import LOSSY_EXTS  # ``.m4a`` is lossy only when it holds AAC (not ALAC)

CODECS = ("mp3", "aac", "opus", "vorbis")
CODEC_LABEL = {"mp3": "MP3", "aac": "AAC", "opus": "Opus", "vorbis": "Vorbis"}

# MusicBrainz identifiers as ``build_id3`` writes them (Picard's TXXX descriptions) -> the normalized key
_MB_TXXX = {
    "musicbrainz album id": "MUSICBRAINZ_ALBUMID",
    "musicbrainz artist id": "MUSICBRAINZ_ARTISTID",
    "musicbrainz album artist id": "MUSICBRAINZ_ALBUMARTISTID",
    "musicbrainz release group id": "MUSICBRAINZ_RELEASEGROUPID",
    "musicbrainz release track id": "MUSICBRAINZ_RELEASETRACKID",
    "musicbrainz work id": "MUSICBRAINZ_WORKID",
    "musicbrainz album type": "RELEASETYPE",
    "musicbrainz album status": "RELEASESTATUS",
    "musicbrainz album release country": "RELEASECOUNTRY",
}
_ID3_EXTRA_TEXT = {"TPE4": "REMIXER", "TMED": "MEDIA", "TORY": "ORIGINALDATE", "TDOR": "ORIGINALDATE"}


class LossyError(Exception):
    """The file is not a readable lossy source (the message is for the log; the load reports the file)."""


@dataclass
class LossyProbe:
    codec: str  # mp3 | aac | opus | vorbis
    bitrate: int | None  # kbps, average
    mode: str | None  # cbr | vbr | abr | None when unknown
    vbr_quality: int | None  # LAME -V preset (0-9) read from the LAME header, when there is one
    sample_rate: int
    channels: int
    duration: float

    @property
    def label(self) -> str:
        return format_label(self.codec, self.bitrate, self.mode, self.vbr_quality)


def format_label(codec: str | None, bitrate: int | None, mode: str | None = None, vbr_quality: int | None = None) -> str:
    """``MP3 320 kbps CBR``, ``MP3 V0``, ``AAC 256 kbps``, ``Opus 160 kbps`` (codec names are not translated)."""
    name = CODEC_LABEL.get(codec or "", (codec or "?").upper())
    if codec == "mp3" and mode == "vbr" and vbr_quality is not None:
        return f"{name} V{vbr_quality}"
    if not bitrate:
        return name
    base = f"{name} {bitrate} kbps"
    if codec == "mp3":
        if mode == "cbr":
            return f"{base} CBR"
        if mode == "vbr":
            return f"{name} VBR ~{bitrate} kbps"
        if mode == "abr":
            return f"{base} ABR"
    return base


# ------------------------------------------------------------------ what is a lossy source


def _is_m4a_aac(path: Path) -> bool:
    try:
        from mutagen.mp4 import MP4

        codec = str(MP4(path).info.codec).lower()
    except Exception:  # noqa: BLE001 - unreadable: not a source we can count
        return False
    return codec.startswith(("mp4a", "aac"))


def is_lossy_file(path: Path) -> bool:
    """True for an MP3 / Opus / Ogg file and for an ``.m4a`` holding AAC (the audio is only opened for the ``.m4a``)."""
    ext = path.suffix.lower()
    if ext in LOSSY_EXTS:
        return True
    return ext == ".m4a" and _is_m4a_aac(path)


# ------------------------------------------------------------------ probing


def _mp3_probe(path: Path) -> LossyProbe:
    from mutagen.mp3 import MP3, BitrateMode

    info = MP3(path).info
    mode = {BitrateMode.CBR: "cbr", BitrateMode.VBR: "vbr", BitrateMode.ABR: "abr"}.get(info.bitrate_mode)
    quality = None
    if mode == "vbr":
        m = re.search(r"-V\s*(\d)\b", str(info.encoder_settings or ""))
        quality = int(m.group(1)) if m else None
    return LossyProbe("mp3", round(info.bitrate / 1000) or None, mode, quality,
                      int(info.sample_rate), int(info.channels), float(info.length))


def _ogg_audio_bytes(path: Path) -> int:
    """Bytes of the audio pages of an Ogg file (granule position above zero: the header pages are left out)."""
    from mutagen.ogg import OggPage

    total = 0
    with open(path, "rb") as fh:
        while True:
            try:
                page = OggPage(fh)
            except Exception:  # noqa: BLE001 - end of the stream
                break
            if page.position > 0:
                total += len(page.write())
    return total


def _ogg_probe(path: Path, audio: Any) -> LossyProbe:
    from mutagen.oggopus import OggOpus
    from mutagen.oggvorbis import OggVorbis

    duration = float(audio.info.length)
    if isinstance(audio, OggOpus):
        kbps = round(_ogg_audio_bytes(path) * 8 / duration / 1000) if duration > 0 else None
        return LossyProbe("opus", kbps or None, "vbr", None, 48000, int(audio.info.channels), duration)
    assert isinstance(audio, OggVorbis)
    return LossyProbe("vorbis", round(audio.info.bitrate / 1000) or None, None, None,
                      int(audio.info.sample_rate), int(audio.info.channels), duration)


def read_lossy(path: Path) -> tuple[LossyProbe, T.Tags, list[T.PictureData]]:
    """Probe and read a lossy file: ``(stream facts, normalized tags, pictures)``. Raises ``LossyError``."""
    ext = path.suffix.lower()
    try:
        if ext == ".mp3":
            return _read_mp3(path)
        if ext == ".m4a":
            return _read_m4a(path)
        return _read_ogg(path)
    except LossyError:
        raise
    except Exception as exc:  # noqa: BLE001 - mutagen errors of many kinds
        raise LossyError(f"{type(exc).__name__}: {exc}") from exc


def _pics(pics: list[Picture]) -> list[T.PictureData]:
    return [T.make_picture(bytes(p.data), p.mime, int(p.type), p.desc or "", p.width, p.height) for p in pics]


def _id3_tags(id3: Any) -> tuple[T.Tags, list[Picture]]:
    """The convert module's ID3 reader plus the frames ``build_id3`` writes that it leaves as raw names."""
    tags, pics = _id3_to_tags(id3)
    for frame in id3.values():
        fid = frame.FrameID
        if fid == "TXXX":
            desc = str(frame.desc)
            canon = _MB_TXXX.get(desc.casefold())
            if canon is not None:
                tags.pop(desc.upper(), None)
                tags.setdefault(canon, []).extend(str(t) for t in frame.text)
            elif desc.upper() == "DATE":  # the full date a non-ISO year/month/day cannot be written as TDRC
                tags["DATE"] = [str(t) for t in frame.text]
        elif fid == "UFID" and getattr(frame, "owner", "") == "http://musicbrainz.org":
            tags.setdefault("MUSICBRAINZ_TRACKID", []).append(bytes(frame.data).decode("ascii", "replace"))
        elif fid in _ID3_EXTRA_TEXT:
            key = _ID3_EXTRA_TEXT[fid]
            if fid in ("TORY", "TDOR") and key in tags:
                continue
            tags.setdefault(key, []).extend(str(t) for t in frame.text)
    return tags, pics


def _read_mp3(path: Path) -> tuple[LossyProbe, T.Tags, list[T.PictureData]]:
    from mutagen.id3 import ID3, ID3NoHeaderError

    probe = _mp3_probe(path)
    try:
        id3 = ID3(path)
        tags, pics = _id3_tags(id3)
    except ID3NoHeaderError:
        tags, pics = {}, []
    return probe, _finish(tags), _pics(pics)


def _read_m4a(path: Path) -> tuple[LossyProbe, T.Tags, list[T.PictureData]]:
    from mutagen.mp4 import MP4

    mp4 = MP4(path)
    codec = str(mp4.info.codec).lower()
    if not codec.startswith(("mp4a", "aac")):
        raise LossyError(f"not_aac:{mp4.info.codec}")
    probe = LossyProbe("aac", round(mp4.info.bitrate / 1000) or None, None, None,
                       int(mp4.info.sample_rate), int(mp4.info.channels), float(mp4.info.length))
    return probe, _finish(atoms_to_tags(mp4.tags or {})), _pics(_mp4_covers(mp4))


def _read_ogg(path: Path) -> tuple[LossyProbe, T.Tags, list[T.PictureData]]:
    from mutagen.oggopus import OggOpus
    from mutagen.oggvorbis import OggVorbis

    audio: Any
    try:
        audio = OggOpus(path)
    except Exception:  # noqa: BLE001 - not Opus: Vorbis (or something that is not accepted)
        audio = OggVorbis(path)
    probe = _ogg_probe(path, audio)
    pairs: list[tuple[str, str]] = []
    pics: list[Picture] = []
    for k, v in audio.tags or []:
        if str(k).upper() == "METADATA_BLOCK_PICTURE":
            try:
                pics.append(Picture(base64.b64decode(v)))
            except Exception:  # noqa: BLE001 - a damaged picture block is skipped
                continue
        else:
            pairs.append((str(k), str(v)))
    return probe, T.merge_duplicate_keys(pairs), _pics(pics)


# ------------------------------------------------------------------ where a lossy track may go


def destination_ok(codec: str | None, destination: str, dest_codec: str | None = None) -> bool:
    """A lossy track is only exported to a destination of the same format (no re-encoding): MP3 -> the MP3
    destination; AAC -> the phone destination when its codec is AAC; Opus -> the phone destination when
    its codec is Opus. Vorbis, FLAC, Reduced FLAC and every other pair: no."""
    if destination == "mp3":
        return codec == "mp3"
    if destination == "opus":
        return codec in ("aac", "opus") and codec == dest_codec
    return False


# ------------------------------------------------------------------ audio payload digests


def _id3v2_len(head: bytes) -> int:
    """Length of the ID3v2 tag at the start of ``head`` (header included), 0 when there is none."""
    if len(head) < 10 or head[:3] != b"ID3":
        return 0
    size = (head[6] << 21) | (head[7] << 14) | (head[8] << 7) | head[9]
    return 10 + size + (10 if head[5] & 0x10 else 0)


def mp3_payload_bounds(path: Path) -> tuple[int, int]:
    """``(start, end)`` of the MPEG frames of an MP3: ID3v2 tags at the start and ID3v1 / APEv2 at the end excluded."""
    size = path.stat().st_size
    with open(path, "rb") as fh:
        start = 0
        while True:  # some files carry more than one ID3v2 tag
            fh.seek(start)
            n = _id3v2_len(fh.read(10))
            if not n or start + n > size:
                break
            start += n
        end = size
        if end - start >= 128:
            fh.seek(end - 128)
            if fh.read(3) == b"TAG":
                end -= 128
        if end - start >= 32:
            fh.seek(end - 32)
            foot = fh.read(32)
            if foot[:8] == b"APETAGEX":
                tag_size, flags = struct.unpack("<II", foot[12:20])
                end -= tag_size + (32 if flags & (1 << 31) else 0)
    return start, max(start, end)


def _hash_range(path: Path, start: int, end: int) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        fh.seek(start)
        left = end - start
        while left > 0:
            chunk = fh.read(min(1 << 20, left))
            if not chunk:
                break
            h.update(chunk)
            left -= len(chunk)
    return h.hexdigest()


def mp4_mdat_digest(path: Path) -> str:
    """sha256 of the payload of every top-level ``mdat`` box (the coded audio of an M4A)."""
    h = hashlib.sha256()
    size = path.stat().st_size
    with open(path, "rb") as fh:
        pos = 0
        while pos + 8 <= size:
            fh.seek(pos)
            head = fh.read(16)
            length, kind = struct.unpack(">I4s", head[:8])
            hdr = 8
            if length == 1:
                length = struct.unpack(">Q", head[8:16])[0]
                hdr = 16
            elif length == 0:
                length = size - pos
            if length < hdr:
                raise LossyError("damaged_mp4_box")
            if kind == b"mdat":
                fh.seek(pos + hdr)
                left = length - hdr
                while left > 0:
                    chunk = fh.read(min(1 << 20, left))
                    if not chunk:
                        break
                    h.update(chunk)
                    left -= len(chunk)
            pos += length
    return h.hexdigest()


def decoded_md5(path: Path) -> str:
    """MD5 of the PCM ffmpeg decodes from the first audio stream (the audio of an Ogg file, whatever its tags)."""
    exe = shutil.which("ffmpeg")
    if exe is None:
        raise LossyError("ffmpeg_missing")
    r = subprocess.run(
        [exe, "-v", "error", "-nostdin", "-i", str(path), "-map", "0:a:0", "-f", "md5", "-"],
        capture_output=True, text=True, stdin=subprocess.DEVNULL,
    )
    out = r.stdout.strip()
    if r.returncode != 0 or r.stderr.strip() or not out.startswith("MD5="):
        raise LossyError((r.stderr.strip() or out or f"rc={r.returncode}")[-200:])
    return out[4:]


def payload_digest(path: Path, codec: str) -> str:
    """A digest of the audio of ``path`` that does not change when only its tags and cover do."""
    if codec == "mp3":
        return _hash_range(path, *mp3_payload_bounds(path))
    if codec == "aac":
        return mp4_mdat_digest(path)
    return decoded_md5(path)


__all__ = [
    "CODECS", "LossyError", "LossyProbe", "destination_ok", "format_label", "is_lossy_file",
    "payload_digest", "read_lossy",
]
