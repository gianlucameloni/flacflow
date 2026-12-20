"""Other lossless and DSD sources as workspace sources (DESIGN 17.2).

ALAC (``.m4a``), WAV, AIFF and DSD (``.dsf``, ``.dff``) files are converted into FLAC files in the
staging area when a workspace is loaded; the originals are never touched. PCM sources go through
``ffmpeg`` (decode) piped into ``flac -8`` (encode); the MD5 of the decoded source PCM must equal the
MD5 of the new FLAC (same byte layout as DESIGN 16.1). DSD is turned into 24-bit PCM by ``ffmpeg``
(a transform: only a successful decode and the duration are checked). Tags (MP4 atoms, ID3, RIFF
INFO) and embedded covers are written into the new FLAC, so the rest of the app sees a normal file.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mutagen.flac import FLAC, Picture

from ..i18n import LocalizedError, Msg
from . import tags as T
from .export.flac_writer import decoded_pcm_md5, source_md5
from .export.lossy_encoder import atoms_to_tags
from .export.mp3_encoder import ProcessRegistry
from .media_input import LOCAL_AUDIO

DSD_AUTO, DSD_882, DSD_1764 = "auto", "88.2", "176.4"
DSD_RATES = (DSD_AUTO, DSD_882, DSD_1764)
DURATION_TOLERANCE = 0.1  # seconds, source vs converted
FLAC_LEVEL = 8
SPACE_FACTOR = 0.9  # estimated FLAC size / raw PCM size (a safe upper bound for music)


class ConvertError(LocalizedError, RuntimeError):
    """A source file cannot be converted (the message says why; the track is not loaded)."""


class ConvertCancelled(Exception):
    pass


FORMAT_BY_EXT = {".wav": "WAV", ".aiff": "AIFF", ".aif": "AIFF", ".m4a": "ALAC"}
PCM_CODEC_PREFIX = "pcm_"


@dataclass
class Probe:
    path: Path
    fmt: str  # ALAC | WAV | AIFF | DSD64 | DSD128...
    kind: str  # pcm | dsd
    duration: float
    sample_rate: int  # of the converted FLAC
    channels: int
    bits: int  # of the converted FLAC (16 or 24)
    src_bits: int = 0
    src_rate: int = 0
    note: str | None = None  # "bit24": 32-bit integer / float source reduced to 24 bit
    dsd_multiple: int = 0
    tags: dict[str, Any] | None = None  # ffprobe container tags (RIFF INFO fallback)

    original_sha256: str | None = None

    def details(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "original_sha256": self.original_sha256,
            "kind": self.kind, "src_bits": self.src_bits, "src_rate": self.src_rate,
            "out_rate": self.sample_rate, "out_bits": self.bits, "note": self.note,
        }
        if self.kind == "dsd":
            d["dsd_multiple"] = self.dsd_multiple
        return d


# ------------------------------------------------------------------ probing


def _tool(name: str) -> str:
    exe = shutil.which(name)
    if exe is None:
        raise ConvertError(Msg("encode.tool_missing", tool=name))
    return exe


def dsd_target_rate(multiple: int, setting: str) -> int:
    if setting == DSD_882:
        return 88200
    if setting == DSD_1764:
        return 176400
    return 88200 if multiple <= 64 else 176400


def probe(path: Path, dsd_setting: str = DSD_AUTO) -> Probe:
    """Describe what converting ``path`` would give. Raises ``ConvertError`` for files that cannot
    be converted (AAC in an ``.m4a``, compressed codecs in WAV/AIFF, unreadable files)."""
    ext = path.suffix.lower()
    exe = _tool("ffprobe")
    try:
        r = subprocess.run(
            [exe, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", *LOCAL_AUDIO, "--", str(path)],
            capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30,
        )
    except subprocess.TimeoutExpired as exc:
        raise ConvertError(Msg("convert.unreadable", name=path.name, error="ffprobe timeout")) from exc
    try:
        doc = json.loads(r.stdout or "{}")
    except ValueError:
        doc = {}
    stream = next((s for s in doc.get("streams", []) if s.get("codec_type") == "audio"), None)
    if r.returncode != 0 or stream is None:
        raise ConvertError(Msg("convert.unreadable", name=path.name, error=(r.stderr.strip() or "no-audio")[-200:]))
    codec = str(stream.get("codec_name", ""))
    fmt_doc = doc.get("format", {})
    try:
        duration = float(stream.get("duration") or fmt_doc.get("duration") or 0)
    except ValueError:
        duration = 0.0
    channels = int(stream.get("channels") or 0)
    rate = int(stream.get("sample_rate") or 0)
    if duration <= 0 or channels <= 0 or rate <= 0:
        raise ConvertError(Msg("convert.unreadable", name=path.name, error="invalid-stream"))
    ctags = fmt_doc.get("tags") or {}
    if ext in (".dsf", ".dff"):
        multiple = max(1, round(rate * 8 / 44100 / 64) * 64)
        out_rate = dsd_target_rate(multiple, dsd_setting)
        return Probe(path, f"DSD{multiple}", "dsd", duration, out_rate, channels, 24,
                     src_bits=1, src_rate=rate * 8, dsd_multiple=multiple, tags=ctags)
    if ext == ".m4a" and codec != "alac":
        raise ConvertError(Msg("convert.lossy_m4a", name=path.name, codec=codec or "?"))
    if ext in (".wav", ".aiff", ".aif") and not codec.startswith(PCM_CODEC_PREFIX):
        raise ConvertError(Msg("convert.unsupported_codec", name=path.name, codec=codec or "?"))
    sfmt = str(stream.get("sample_fmt", ""))
    is_float = sfmt.startswith(("flt", "dbl"))
    raw = int(stream.get("bits_per_raw_sample") or 0) or int(stream.get("bits_per_sample") or 0)
    if not raw:
        raw = {"u8": 8, "s16": 16, "s32": 32}.get(sfmt.rstrip("p"), 16)
    if is_float or raw > 24:
        bits, note = 24, "bit24"
    elif raw > 16:
        bits, note = 24, None
    else:
        bits, note = 16, None
    return Probe(path, FORMAT_BY_EXT[ext], "pcm", duration, rate, channels, bits,
                 src_bits=32 if is_float else raw, src_rate=rate, note=note, tags=ctags)


def estimate_bytes(p: Probe) -> int:
    return int(p.duration * p.sample_rate * p.channels * (p.bits // 8) * SPACE_FACTOR)


# ------------------------------------------------------------------ tags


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

_ID3_TEXT = {
    "TPE4": "REMIXER", "TMED": "MEDIA",
    "TIT2": "TITLE", "TPE1": "ARTIST", "TALB": "ALBUM", "TPE2": "ALBUMARTIST", "TCON": "GENRE",
    "TCOM": "COMPOSER", "TPE3": "CONDUCTOR", "TPUB": "LABEL", "TSRC": "ISRC", "TBPM": "BPM",
    "GRP1": "GROUPING", "MVNM": "MOVEMENT", "MVIN": "MOVEMENTNUMBER",
    "TIT1": "GROUPING", "TIT3": "SUBTITLE", "TEXT": "LYRICIST", "TCOP": "COPYRIGHT",
    "TENC": "ENCODEDBY", "TSOP": "ARTISTSORT", "TSOA": "ALBUMSORT", "TSO2": "ALBUMARTISTSORT",
    "TSOT": "TITLESORT", "TSOC": "COMPOSERSORT", "TMOO": "MOOD", "TLAN": "LANGUAGE",
    "TKEY": "INITIALKEY", "TCMP": "COMPILATION",
}
_INFO_KEYS = {
    "title": "TITLE", "artist": "ARTIST", "album": "ALBUM", "album_artist": "ALBUMARTIST",
    "date": "DATE", "creation_time": "", "genre": "GENRE", "track": "TRACKNUMBER",
    "disc": "DISCNUMBER", "comment": "COMMENT", "composer": "COMPOSER", "copyright": "COPYRIGHT",
    "encoded_by": "ENCODEDBY", "isrc": "ISRC", "publisher": "LABEL", "performer": "PERFORMER",
    "language": "LANGUAGE", "encoder": "",
}


def _split_pair(tags: T.Tags, num: str, total: str) -> None:
    k = T.find_key(tags, num)
    if k is None or T.find_key(tags, total) is not None:
        return
    first = tags[k][0] if tags[k] else ""
    if "/" in first:
        n, t = (x.strip() for x in first.split("/", 1))
        if n and t.isdigit():
            tags[k] = [n]
            tags[total] = [t]


def _valid_key(key: str) -> bool:
    """A Vorbis comment name is printable ASCII without ``=`` (atoms such as ``©too`` are not)."""
    return bool(key) and all(0x20 <= ord(c) <= 0x7D and c != "=" for c in key)


def _finish(tags: T.Tags) -> T.Tags:
    out = {k: [v for v in vals if v != ""] for k, vals in tags.items() if _valid_key(k)}
    out = {k: v for k, v in out.items() if v}
    _split_pair(out, "TRACKNUMBER", "TRACKTOTAL")
    _split_pair(out, "DISCNUMBER", "DISCTOTAL")
    return out


def _id3_to_tags(id3: Any) -> tuple[T.Tags, list[Picture]]:
    tags: T.Tags = {}
    pics: list[Picture] = []

    def add(key: str, vals: list[str]) -> None:
        tags.setdefault(key, []).extend(str(v) for v in vals)

    for frame in id3.values():
        fid = frame.FrameID
        if fid == "TIT1" and "GRP1" in id3:
            add("WORK", [str(t) for t in frame.text])
        elif fid in _ID3_TEXT:
            add(_ID3_TEXT[fid], [str(t) for t in frame.text])
        elif fid == "TRCK":
            add("TRACKNUMBER", [str(t) for t in frame.text])
        elif fid == "TPOS":
            add("DISCNUMBER", [str(t) for t in frame.text])
        elif fid == "TDRC":
            add("DATE", [str(t) for t in frame.text])
        elif fid == "TXXX":
            desc = str(frame.desc)
            add(_MB_TXXX.get(desc.casefold(), desc.upper() or "TXXX"), [str(t) for t in frame.text])
        elif fid == "UFID" and getattr(frame, "owner", "") == "http://musicbrainz.org":
            add("MUSICBRAINZ_TRACKID", [bytes(frame.data).decode("ascii", "replace")])
        elif fid in ("TORY", "TDOR") and "ORIGINALDATE" not in tags:
            add("ORIGINALDATE", [str(t) for t in frame.text])
        elif fid == "COMM":
            if not frame.desc:
                add("COMMENT", [str(t) for t in frame.text])
        elif fid == "USLT":
            add("LYRICS", [str(frame.text)])
        elif fid == "APIC":
            pic = Picture()
            pic.type = int(frame.type)
            pic.mime = frame.mime or "image/jpeg"
            pic.desc = frame.desc or ""
            pic.data = bytes(frame.data)
            pics.append(pic)
    if "TXXX:DATE" in id3:
        tags["DATE"] = [str(t) for t in id3["TXXX:DATE"].text]
    if "DATE" not in tags and "TYER" in id3:
        year = str(id3["TYER"])
        day_month = str(id3.get("TDAT", ""))
        if day_month.isdigit() and len(day_month) == 4:
            from datetime import date

            with contextlib.suppress(ValueError):
                year = date(int(year), int(day_month[2:]), int(day_month[:2])).isoformat()
        add("DATE", [year])
    return tags, pics


def _mp4_covers(mp4: Any) -> list[Picture]:
    from mutagen.mp4 import MP4Cover

    out: list[Picture] = []
    for c in (mp4.tags or {}).get("covr", []):
        pic = Picture()
        pic.type = 3
        pic.mime = "image/png" if getattr(c, "imageformat", None) == MP4Cover.FORMAT_PNG else "image/jpeg"
        pic.data = bytes(c)
        out.append(pic)
    return out


def _info_tags(ctags: dict[str, Any]) -> T.Tags:
    """RIFF INFO / container tags as ffprobe shows them (title, artist, ...)."""
    tags: T.Tags = {}
    for k, v in ctags.items():
        name = _INFO_KEYS.get(str(k).lower())
        if name is None:
            name = str(k).upper()
        if name and str(v).strip():
            tags.setdefault(name, []).append(str(v))
    return tags


def read_source_tags(p: Probe) -> tuple[T.Tags, list[Picture]]:
    """Vorbis-style tags and embedded pictures of the source file (nothing is written)."""
    path, ext = p.path, p.path.suffix.lower()
    tags: T.Tags = {}
    pics: list[Picture] = []
    try:
        if ext == ".m4a":
            from mutagen.mp4 import MP4

            mp4 = MP4(path)
            tags = atoms_to_tags(mp4.tags or {})
            pics = _mp4_covers(mp4)
        else:
            f: Any = None
            if ext == ".wav":
                from mutagen.wave import WAVE

                f = WAVE(path)
            elif ext in (".aiff", ".aif"):
                from mutagen.aiff import AIFF

                f = AIFF(path)
            elif ext == ".dsf":
                from mutagen.dsf import DSF

                f = DSF(path)
            if f is not None and f.tags:
                tags, pics = _id3_to_tags(f.tags)
    except Exception:  # noqa: BLE001 - damaged tag block: the audio is still convertible
        tags, pics = {}, []
    if ext == ".wav" and tags:
        # ffprobe also reports ID3 frames under its own aliases. Only fill known
        # container fields, keeping the complete ID3 value list on conflicts.
        info = _info_tags({k: v for k, v in (p.tags or {}).items() if k.lower() in _INFO_KEYS})
        for key, values in info.items():
            if not any(tags.get(key, [])):
                tags[key] = values
    elif not tags:
        tags = _info_tags(p.tags or {})  # RIFF INFO fallback (WAV), container tags (DFF)
    return _finish(tags), pics


def write_flac_tags(path: Path, tags: T.Tags, pics: list[Picture]) -> None:
    f = FLAC(path)
    if f.tags is None:
        f.add_tags()
    assert f.tags is not None
    del f.tags[:]
    for k, vals in tags.items():
        for v in vals:
            f.tags.append((k, v))
    f.clear_pictures()
    for pic in pics:
        pic.width = pic.height = pic.depth = 0
        f.add_picture(pic)
    f.save()


# ------------------------------------------------------------------ conversion


def _ffmpeg_cmd(ffmpeg: str, p: Probe) -> list[str]:
    cmd = [ffmpeg, "-v", "error", "-nostdin", *LOCAL_AUDIO, "-i", str(p.path), "-map", "0:a:0", "-vn", "-sn"]
    if p.kind == "dsd":
        cmd += ["-ar", str(p.sample_rate)]
    return [*cmd, "-acodec", f"pcm_s{p.bits}le", "-f", f"s{p.bits}le", "-"]


def _flac_cmd(flac: str, p: Probe, out: Path) -> list[str]:
    return [
        flac, f"-{FLAC_LEVEL}", "--silent", "--force", "--force-raw-format", "--endian=little",
        "--sign=signed", f"--channels={p.channels}", f"--bps={p.bits}",
        f"--sample-rate={p.sample_rate}", "--no-preserve-modtime", "-o", str(out), "-",
    ]


def _transcode(
    p: Probe, tmp: Path, cancelled: Callable[[], bool], registry: ProcessRegistry | None
) -> tuple[str, int]:
    """ffmpeg decode piped into ``flac``; returns ``(md5 of the PCM that was encoded, bytes)``."""
    ffmpeg, flac = _tool("ffmpeg"), _tool("flac")
    md5 = hashlib.md5()  # noqa: S324 - the FLAC format defines its audio checksum as MD5
    total = 0
    with tempfile.TemporaryFile() as err_ff, tempfile.TemporaryFile() as err_fl:
        ff = subprocess.Popen(_ffmpeg_cmd(ffmpeg, p), stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=err_ff)
        fl = subprocess.Popen(_flac_cmd(flac, p, tmp), stdin=subprocess.PIPE,
                              stdout=subprocess.DEVNULL, stderr=err_fl)
        procs = (ff, fl)
        if registry:
            for pr in procs:
                registry.add(pr)
        try:
            assert ff.stdout is not None and fl.stdin is not None
            try:
                while chunk := ff.stdout.read(1 << 20):
                    if cancelled():
                        raise ConvertCancelled
                    md5.update(chunk)
                    total += len(chunk)
                    fl.stdin.write(chunk)
                fl.stdin.close()
            except BrokenPipeError:
                pass  # flac died: its return code below tells why
            except ConvertCancelled:
                for pr in procs:
                    with contextlib.suppress(OSError):
                        pr.kill()
                raise
            rc_ff, rc_fl = ff.wait(), fl.wait()
        finally:
            if registry:
                for pr in procs:
                    registry.remove(pr)
            for pr in procs:
                if pr.poll() is None:
                    with contextlib.suppress(OSError):
                        pr.kill()
                    pr.wait()
        if cancelled():
            raise ConvertCancelled
        err_ff.seek(0)
        err_fl.seek(0)
        text_ff = err_ff.read().decode(errors="replace").strip()
        text_fl = err_fl.read().decode(errors="replace").strip()
    if rc_ff != 0 or text_ff:
        raise ConvertError(Msg("convert.decode_failed", name=p.path.name, error=(text_ff or f"rc={rc_ff}")[-300:]))
    if rc_fl != 0:
        raise ConvertError(Msg("convert.encode_failed", name=p.path.name, error=(text_fl or f"rc={rc_fl}")[-300:]))
    return md5.hexdigest(), total


def convert_file(
    p: Probe,
    dest: Path,
    cancelled: Callable[[], bool],
    registry: ProcessRegistry | None = None,
) -> None:
    """Convert ``p.path`` into the FLAC ``dest`` (tags and covers included) and verify it.

    Raises ``ConvertError`` (``dest`` is removed) or ``ConvertCancelled``."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    try:
        want_md5, nbytes = _transcode(p, tmp, cancelled, registry)
        frames = nbytes // (p.channels * (p.bits // 8))
        if abs(frames / p.sample_rate - p.duration) > DURATION_TOLERANCE:
            raise ConvertError(Msg("convert.duration_mismatch", name=p.path.name,
                                   src=f"{p.duration:.2f}", out=f"{frames / p.sample_rate:.2f}"))
        have = source_md5(tmp)
        decoded = decoded_pcm_md5(tmp, registry, lambda: _check(cancelled))
        if p.kind == "pcm":
            # lossless: what flac stored must be exactly the PCM that ffmpeg decoded from the source
            if not have or have != int(want_md5, 16) or decoded != int(want_md5, 16):
                raise ConvertError(Msg("convert.md5_mismatch", name=p.path.name))
        elif not have or decoded != have:  # DSD: a transform, so only an intact decode counts
            raise ConvertError(Msg("convert.decode_failed", name=p.path.name, error="md5"))
        tags, pics = read_source_tags(p)
        write_flac_tags(tmp, tags, pics)
        tmp.replace(dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _check(cancelled: Callable[[], bool]) -> None:
    if cancelled():
        raise ConvertCancelled


def staged_name(rel: str) -> str:
    """File name of the converted copy of ``rel`` inside the staging area: the original name plus
    ``.flac``, so two sources that differ only by extension never collide."""
    return rel + ".flac"


def free_space(path: Path) -> int:
    path.mkdir(parents=True, exist_ok=True)
    return shutil.disk_usage(path).free


def fmt_gb(n: float) -> str:
    return f"{n / 1024**3:.1f} GB" if n >= 1024**3 / 10 else f"{math.ceil(n / 1024**2)} MB"
