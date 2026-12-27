"""Opus / AAC export (DESIGN 13.11): ``ffmpeg`` encodes straight to the output file, mutagen writes
the tags and the cover afterwards.

* Opus: ``libopus``, VBR (or CBR) at the requested bitrate, ``-compression_level 10``, always at
  48 kHz (the only rate the codec really runs at). Tags are Vorbis comments, exactly like FLAC;
  the cover goes into ``METADATA_BLOCK_PICTURE``. ReplayGain is written as ``R128_TRACK_GAIN`` /
  ``R128_ALBUM_GAIN`` (RFC 7845, Q7.8 dB relative to -23 LUFS); the Opus header gain stays 0.
* ALAC (DESIGN 17.8): the ffmpeg ``alac`` encoder in the same ``.m4a`` container, lossless: bit depth
  and rate are kept unless ``limit_rate`` / ``limit_depth`` apply the Reduced FLAC ceilings (same
  decision code, ``flac_lite.decide``). Tags, cover and ReplayGain are written exactly as for AAC.
* AAC: the native ffmpeg ``aac`` encoder in an ``.m4a`` (MP4) container, CBR at the requested rate
  or VBR (``-q:a``). Tags are MP4 atoms (``trkn``/``disk`` tuples, ``aART``, ``©day``...; whatever
  has no atom becomes ``----:com.apple.iTunes:<NAME>``); the cover is ``covr``. ReplayGain goes to
  ``----:com.apple.iTunes:replaygain_*`` like Picard and foobar2000 do.
"""

from __future__ import annotations

import base64
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any

from mutagen.flac import Picture
from mutagen.mp4 import MP4, MP4Cover, MP4FreeForm
from mutagen.oggopus import OggOpus

from ...i18n import LocalizedError, Msg
from .. import tags as T
from ..media_input import LOCAL_AUDIO
from .flac_lite import DEPTH_CAP, LiteDecision
from .flac_lite import decide as lite_decide
from .flac_writer import Cancelled, tmp_path_for
from .images import PreparedImage, mp4_cover
from .mp3_encoder import ProcessRegistry, has_soxr, target_sample_rate
from .profiles import OPUS_SAMPLE_RATE, OpusConfig
from .publication import ensure_export_parent, publish

ITUNES = "com.apple.iTunes"


class EncodeError(LocalizedError, RuntimeError):
    pass


@lru_cache(maxsize=1)
def _encoder_names() -> frozenset[str]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return frozenset()
    r = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=20)
    return frozenset(
        parts[1] for line in r.stdout.splitlines()
        if len(parts := line.split()) > 1 and parts[0].startswith(("A", "V", "S")) and len(parts[0]) == 6
    )


def encoder_missing(codec: str) -> Msg | None:
    """A plan error when the local ffmpeg lacks the encoder of ``codec`` (None when it is there)."""
    if shutil.which("ffmpeg") is None:
        return Msg("encode.ffmpeg_missing_dot")
    want = {"opus": "libopus", "aac": "aac", "alac": "alac"}[codec]
    if want not in _encoder_names():
        return Msg("encode.ffmpeg_no_encoder", encoder=want, dest={"opus": "Opus", "aac": "AAC", "alac": "ALAC"}[codec])
    return None


def output_rate(cfg: OpusConfig, sample_rate: int) -> int:
    """Opus: always 48 kHz. AAC: the source rate up to 48 kHz; 88.2/176.4 -> 44.1, 96/192 -> 48."""
    return OPUS_SAMPLE_RATE if cfg.codec == "opus" else target_sample_rate(sample_rate)


def alac_decision(cfg: OpusConfig, sample_rate: int, bit_depth: int) -> LiteDecision:
    """ALAC: what happens to one track. Nothing (rate and depth kept, bit-identical PCM) unless a
    limit applies; then the Reduced FLAC rule (``flac_lite.decide``)."""
    return lite_decide(cfg, sample_rate, bit_depth)


def alac_ffmpeg_args(src: Path, out: Path, d: LiteDecision, bit_depth: int) -> list[str]:
    args = [
        "ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y", *LOCAL_AUDIO, "-i", str(src),
        "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1", "-map_chapters", "-1",
        "-fflags", "+bitexact", "-flags:a", "+bitexact",
    ]
    wide = d.depth > DEPTH_CAP  # 24 bit in a 32 bit container; 16 bit stays 16
    if d.convert:
        opts = []
        if d.resample:
            opts.append(f"osr={d.rate}")
            if has_soxr():
                opts.append("resampler=soxr")
        opts += ["out_sample_fmt=s32p"] if wide else ["out_sample_fmt=s16p", "dither_method=triangular"]
        args += ["-af", "aresample=" + ":".join(opts)]
    args += ["-c:a", "alac", "-sample_fmt", "s32p" if wide else "s16p"]
    if wide:
        args += ["-bits_per_raw_sample", "24"]
    return [*args, "-f", "ipod", str(out)]


def ffmpeg_args(src: Path, out: Path, cfg: OpusConfig, sample_rate: int, channels: int,
                bit_depth: int = 0) -> list[str]:
    if cfg.codec == "alac":
        return alac_ffmpeg_args(src, out, alac_decision(cfg, sample_rate, bit_depth), bit_depth)
    rate = output_rate(cfg, sample_rate)
    af = [f"osr={rate}"] if rate != sample_rate else []
    if af and has_soxr():
        af.append("resampler=soxr")
    args = [
        "ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y", *LOCAL_AUDIO, "-i", str(src),
        "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1", "-map_chapters", "-1",
        "-fflags", "+bitexact", "-flags:a", "+bitexact",
    ]
    if af:
        args += ["-af", "aresample=" + ":".join(af)]
    if channels > 2:
        args += ["-ac", "2"]
    if cfg.codec == "opus":
        args += ["-c:a", "libopus", "-b:a", f"{cfg.bitrate}k",
                 "-vbr", "on" if cfg.mode == "vbr" else "off", "-compression_level", "10",
                 "-ar", str(OPUS_SAMPLE_RATE), "-f", "opus"]
    else:
        args += ["-c:a", "aac"]
        args += ["-q:a", f"{cfg.aac_quality:g}"] if cfg.mode == "vbr" else ["-b:a", f"{cfg.bitrate}k"]
        args += ["-f", "ipod"]
    return [*args, str(out)]


def encode(
    src: Path,
    out: Path,
    cfg: OpusConfig,
    sample_rate: int,
    channels: int,
    registry: ProcessRegistry | None = None,
    check_cancel: Callable[[], None] | None = None,
    bit_depth: int = 0,
) -> None:
    if shutil.which("ffmpeg") is None:
        raise EncodeError(Msg("encode.ffmpeg_missing"))
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(
            ffmpeg_args(src, out, cfg, sample_rate, channels, bit_depth),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err,
        )
        if registry:
            registry.add(proc, check=check_cancel)
        try:
            rc = proc.wait()
        finally:
            if registry:
                registry.remove(proc)
        if check_cancel:
            check_cancel()
        if rc != 0:
            err.seek(0)
            msg = err.read().decode(errors="replace").strip()
            raise EncodeError(Msg("encode.failed_lossy", label=cfg.label, rc=rc, output=msg[-300:]))


# ------------------------------------------------------------------ Opus tags


def picture_block(cover: PreparedImage) -> str:
    """``METADATA_BLOCK_PICTURE`` value: base64 of a FLAC picture block (front cover)."""
    pic = Picture()
    pic.type, pic.mime, pic.desc, pic.data = T.FRONT_COVER, cover.mime, "", cover.data
    pic.width, pic.height, pic.depth = cover.width, cover.height, cover.depth
    return base64.b64encode(pic.write()).decode("ascii")


def write_opus_tags(path: Path, tags: T.Tags, cover: PreparedImage | None) -> None:
    f = OggOpus(path)
    f.tags.clear()
    for key, values in T.writable(tags).items():
        for v in values:
            f.tags.append((key, v))
    if cover is not None:
        f.tags.append(("METADATA_BLOCK_PICTURE", picture_block(cover)))
    f.save()


# ------------------------------------------------------------------ AAC (MP4) tags

_MP4_TEXT = {
    "TITLE": "\xa9nam", "ARTIST": "\xa9ART", "ALBUM": "\xa9alb", "ALBUMARTIST": "aART",
    "GENRE": "\xa9gen", "COMPOSER": "\xa9wrt", "COPYRIGHT": "cprt", "COMMENT": "\xa9cmt",
    "LYRICS": "\xa9lyr", "DATE": "\xa9day",
    # sort and grouping atoms, as iTunes and Picard write them
    "ARTISTSORT": "soar", "ALBUMARTISTSORT": "soaa", "ALBUMSORT": "soal", "TITLESORT": "sonm",
    "WORK": "©wrk", "MOVEMENT": "©mvn",
    "COMPOSERSORT": "soco", "GROUPING": "\xa9grp",
}
# MusicBrainz identifiers: Picard's freeform names in the iTunes namespace
_MP4_FREEFORM_NAMES = {
    "MUSICBRAINZ_TRACKID": "MusicBrainz Track Id",
    "MUSICBRAINZ_ALBUMID": "MusicBrainz Album Id",
    "MUSICBRAINZ_ARTISTID": "MusicBrainz Artist Id",
    "MUSICBRAINZ_ALBUMARTISTID": "MusicBrainz Album Artist Id",
    "MUSICBRAINZ_RELEASEGROUPID": "MusicBrainz Release Group Id",
    "MUSICBRAINZ_RELEASETRACKID": "MusicBrainz Release Track Id",
    "MUSICBRAINZ_WORKID": "MusicBrainz Work Id",
    "RELEASETYPE": "MusicBrainz Album Type",
    "RELEASESTATUS": "MusicBrainz Album Status",
    "RELEASECOUNTRY": "MusicBrainz Album Release Country",
}
_MOVEMENT_ATOMS = {"MOVEMENTNUMBER": "©mvi", "MOVEMENTTOTAL": "©mvc"}
_MP4_CONSUMED = {
    *_MOVEMENT_ATOMS,
    *T.INTL_CREDIT_KEYS,
    *_MP4_TEXT, "TRACKNUMBER", "TRACKTOTAL", "TOTALTRACKS", "DISCNUMBER", "DISCTOTAL", "TOTALDISCS",
    "BPM", "COMPILATION", "SYNCEDLYRICS",
}
_RG_LOWER = {"REPLAYGAIN_TRACK_GAIN", "REPLAYGAIN_TRACK_PEAK", "REPLAYGAIN_ALBUM_GAIN",
             "REPLAYGAIN_ALBUM_PEAK", "REPLAYGAIN_REFERENCE_LOUDNESS"}


def _pair(tags: T.Tags, num_key: str, total_keys: tuple[str, ...]) -> tuple[int, int] | str | None:
    raw = T.get_first(tags, num_key)
    if raw is None or not raw.strip():
        return None
    m = re.match(r"\s*(\d+)\s*(?:/\s*(\d+))?\s*$", raw)
    if not m:
        return raw.strip()
    total = int(m.group(2) or 0)
    for k in total_keys:
        v = T.leading_int(T.get_first(tags, k))
        if v is not None:
            total = v
            break
    return int(m.group(1)), total


def build_mp4_atoms(tags: T.Tags) -> dict[str, list[Any]]:
    """The MP4 atoms to write for the overlay tags: ``{atom: [values]}`` (see module docstring)."""
    out: dict[str, list[Any]] = {}
    for key, atom in _MP4_TEXT.items():
        vals = [v for v in T.get_values(tags, key) if v]
        if vals:
            out[atom] = list(vals)
    extra: dict[str, list[str]] = {}
    for atom, num, totals in (("trkn", "TRACKNUMBER", ("TRACKTOTAL", "TOTALTRACKS")),
                              ("disk", "DISCNUMBER", ("DISCTOTAL", "TOTALDISCS"))):
        p = _pair(tags, num, totals)
        if isinstance(p, tuple):
            out[atom] = [p]
        elif isinstance(p, str):  # not a number: keep the text
            extra[num] = [p]
    for key, atom in _MOVEMENT_ATOMS.items():
        values = [v for v in T.get_values(tags, key) if v]
        # Preserve Roman numerals and padded or otherwise noncanonical values verbatim.
        if len(values) == 1 and re.fullmatch(r"[1-9][0-9]{0,4}", values[0]):
            out[atom] = [int(values[0])]
        elif values:
            extra[key] = values
    bpm = (T.get_first(tags, "BPM") or "").strip()
    if bpm:
        if re.fullmatch(r"\d{1,5}", bpm) and int(bpm) < 65536:  # tmpo is a 16-bit integer
            out["tmpo"] = [int(bpm)]
        else:
            extra["BPM"] = [bpm]
    comp = (T.get_first(tags, "COMPILATION") or "").strip()
    if comp:
        if comp in ("0", "1"):
            out["cpil"] = [comp == "1"]
        else:
            extra["COMPILATION"] = [comp]
    for key, vals in tags.items():
        if key.upper() in _MP4_CONSUMED:
            continue
        vals = [v for v in vals if v != ""]
        if vals:
            extra[key] = vals
    for key, vals in extra.items():
        name = key.lower() if key.upper() in _RG_LOWER else _MP4_FREEFORM_NAMES.get(key.upper(), key)
        out[f"----:{ITUNES}:{name}"] = [MP4FreeForm(v.encode("utf-8")) for v in vals]
    return out


def normalize_atoms(atoms: Any) -> dict[str, list[Any]]:
    """Comparable form of atoms (a dict of ``build_mp4_atoms`` or a mutagen ``MP4Tags``): freeform
    values as text, ``covr`` left out; freeform names compared case-insensitively."""
    out: dict[str, list[Any]] = {}
    for k, vals in atoms.items():
        if k == "covr":
            continue
        if not isinstance(vals, list):  # cpil is a bare bool when read back
            vals = [vals]
        key = k if not k.startswith("----:") else k.casefold()
        out[key] = [bytes(v).decode("utf-8", "replace") if isinstance(v, MP4FreeForm | bytes) else v
                    for v in vals]
    return out


def atoms_to_tags(atoms: Any) -> T.Tags:
    """Inverse of ``build_mp4_atoms``: MP4 atoms back to the normalized (Vorbis-style) fields.

    ``trkn`` / ``disk`` tuples become ``"n/total"`` (``"n"`` when the total is 0), freeform atoms of
    the iTunes namespace give their bare name (the ReplayGain ones upper-cased), foreign freeform
    atoms keep their full ``----:mean:name`` key and unknown atoms their four-character name.
    ``covr`` is left out (the cover has its own section)."""
    text_by_atom = {atom: key for key, atom in _MP4_TEXT.items()}
    text_by_atom.update({atom: key for key, atom in _MOVEMENT_ATOMS.items()})
    rg_upper = {k.lower(): k for k in _RG_LOWER}
    mb_keys = {v.casefold(): k for k, v in _MP4_FREEFORM_NAMES.items()}
    out: T.Tags = {}

    def add(key: str, vals: list[str]) -> None:
        out.setdefault(key, []).extend(vals)

    for atom, vals in atoms.items():
        if atom == "covr":
            continue
        if not isinstance(vals, list):  # mutagen gives cpil as a bare bool
            vals = [vals]
        if atom in text_by_atom:
            add(text_by_atom[atom], [str(v) for v in vals])
        elif atom == "tmpo":
            add("BPM", [str(v) for v in vals])
        elif atom == "cpil":
            add("COMPILATION", ["1" if v else "0" for v in vals])
        elif atom in ("trkn", "disk"):
            key = "TRACKNUMBER" if atom == "trkn" else "DISCNUMBER"
            for v in vals:
                if isinstance(v, tuple) and v and v[0]:
                    add(key, [f"{v[0]}/{v[1]}" if len(v) > 1 and v[1] else str(v[0])])
        elif atom.startswith("----:"):
            _, mean, name = atom.split(":", 2) if atom.count(":") >= 2 else ("", "", atom[5:])
            texts = [bytes(v).decode("utf-8", "replace") if isinstance(v, bytes) else str(v) for v in vals]
            if mean == ITUNES:
                add(rg_upper.get(name.lower()) or mb_keys.get(name.casefold(), name), texts)
            else:
                add(atom, texts)
        else:
            add(atom, [str(v) for v in vals])
    return out


def write_mp4_tags(path: Path, tags: T.Tags, cover: PreparedImage | None) -> None:
    f = MP4(path)
    if f.tags is None:
        f.add_tags()
    assert f.tags is not None
    f.tags.clear()
    for atom, vals in build_mp4_atoms(tags).items():
        f.tags[atom] = vals[0] if atom == "cpil" else vals
    if cover is not None:
        cover = mp4_cover(cover)
        fmt = MP4Cover.FORMAT_PNG if cover.mime.lower() == "image/png" else MP4Cover.FORMAT_JPEG
        f.tags["covr"] = [MP4Cover(cover.data, imageformat=fmt)]
    f.save()


# ------------------------------------------------------------------ write


def write_lossy(
    src: Path,
    dest: Path,
    tags: T.Tags,
    cover: PreparedImage | None,
    cfg: OpusConfig,
    sample_rate: int,
    channels: int,
    *,
    registry: ProcessRegistry | None = None,
    register_tmp: Callable[[Path], None] | None = None,
    unregister_tmp: Callable[[Path], None] | None = None,
    check_cancel: Callable[[], None] | None = None,
    bit_depth: int = 0,
) -> None:
    ensure_export_parent(dest, check_cancel)
    tmp = tmp_path_for(dest)
    if register_tmp:
        register_tmp(tmp)
    try:
        encode(src, tmp, cfg, sample_rate, channels, registry, check_cancel, bit_depth)
        if cfg.codec == "opus":
            write_opus_tags(tmp, tags, cover)
        else:
            write_mp4_tags(tmp, tags, cover)
        if check_cancel:
            check_cancel()
        publish(tmp, dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    finally:
        if unregister_tmp:
            unregister_tmp(tmp)


__all__ = ["Cancelled", "EncodeError", "write_lossy"]
