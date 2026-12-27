"""FLAC ridotto (DESIGN 14.8): FLAC with a sample rate and bit depth ceiling.

Per track, ``decide`` compares the source with the destination's limits:

* within the limits: the file is written exactly like the FLAC destination (``write_flac``: the
  source is copied and only the metadata blocks are rewritten, the audio frames stay identical);
* over a limit: ``ffmpeg`` decodes, resamples (soxr when built in; 88.2/176.4 -> 44.1 kHz,
  96/192 -> 48 kHz, the same families as the MP3 destination), reduces to 16 bit with triangular
  dither and encodes FLAC at the configured compression level. Tags and pictures are then written
  with mutagen.

The compression level only matters for re-encoded files: a passthrough keeps the frames of the
source as they are.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ...i18n import Msg
from .. import tags as T
from ..media_input import LOCAL_AUDIO
from .flac_writer import PictureSpec, rewrite_metadata, tmp_path_for, write_flac
from .images import CoverOptions
from .mp3_encoder import EncodeError, ProcessRegistry, has_soxr
from .profiles import FlacLiteConfig, OpusConfig
from .publication import ensure_export_parent, publish

RATE_CAP = 48000
DEPTH_CAP = 16


@dataclass(frozen=True)
class LiteDecision:
    """What happens to one track: the output format and whether the audio is re-encoded."""

    rate: int
    depth: int
    resample: bool
    reduce_depth: bool

    @property
    def convert(self) -> bool:
        return self.resample or self.reduce_depth

    def describe(self, src_rate: int, src_depth: int) -> str:
        bits = []
        if self.resample:
            bits.append(f"{src_rate / 1000:g} → {self.rate / 1000:g} kHz")
        if self.reduce_depth:
            bits.append(f"{src_depth} → {self.depth} bit")
        return ", ".join(bits)


def target_rate(sample_rate: int) -> int:
    """Rates up to 48 kHz are kept; 88.2/176.4 -> 44.1, 96/192 -> 48 (like the MP3 destination)."""
    if sample_rate <= RATE_CAP:
        return sample_rate
    return 44100 if sample_rate % 44100 == 0 else 48000


def decide(cfg: FlacLiteConfig | OpusConfig, sample_rate: int, bit_depth: int) -> LiteDecision:
    rate = target_rate(sample_rate) if cfg.limit_rate and sample_rate > 0 else sample_rate
    reduce = cfg.limit_depth and bit_depth > DEPTH_CAP
    resample = rate != sample_rate
    if reduce:
        depth = DEPTH_CAP
    elif resample:  # re-encoded anyway: ffmpeg's FLAC encoder writes 16 or 24 bit
        depth = DEPTH_CAP if 0 < bit_depth <= DEPTH_CAP else 24
    else:
        depth = bit_depth
    return LiteDecision(rate, depth, resample, reduce)


def lite_problem() -> Msg | None:
    """A plan error when a tool this destination needs is missing (None when all there)."""
    for tool in ("ffmpeg", "flac"):
        if shutil.which(tool) is None:
            return Msg("encode.lite_tool_missing", tool=tool)
    return None


def ffmpeg_args(src: Path, out: Path, cfg: FlacLiteConfig, d: LiteDecision) -> list[str]:
    opts = []
    if d.resample:
        opts.append(f"osr={d.rate}")
        if has_soxr():
            opts.append("resampler=soxr")
    if d.depth == DEPTH_CAP:
        opts += ["out_sample_fmt=s16", "dither_method=triangular"]
    else:
        opts.append("out_sample_fmt=s32")
    args = [
        "ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y", *LOCAL_AUDIO, "-i", str(src),
        "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1", "-map_chapters", "-1",
        "-fflags", "+bitexact", "-flags:a", "+bitexact",
        "-af", "aresample=" + ":".join(opts),
        "-c:a", "flac", "-compression_level", str(cfg.compression),
    ]
    args += ["-sample_fmt", "s16"] if d.depth == DEPTH_CAP else ["-sample_fmt", "s32", "-bits_per_raw_sample", "24"]
    return [*args, "-f", "flac", str(out)]


def encode(
    src: Path,
    out: Path,
    cfg: FlacLiteConfig,
    d: LiteDecision,
    registry: ProcessRegistry | None = None,
    check_cancel: Callable[[], None] | None = None,
) -> None:
    if shutil.which("ffmpeg") is None:
        raise EncodeError(Msg("encode.ffmpeg_missing"))
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(
            ffmpeg_args(src, out, cfg, d), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err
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
            raise EncodeError(Msg("encode.failed_lite", rc=rc, output=msg[-300:]))


def write_flac_lite(
    src: Path,
    dest: Path,
    tags: T.Tags,
    pictures: list[PictureSpec],
    cover: CoverOptions,
    cfg: FlacLiteConfig,
    sample_rate: int,
    bit_depth: int,
    *,
    registry: ProcessRegistry | None = None,
    register_tmp: Callable[[Path], None] | None = None,
    unregister_tmp: Callable[[Path], None] | None = None,
    check_cancel: Callable[[], None] | None = None,
    on_filled: Callable[[int], None] | None = None,
) -> LiteDecision:
    d = decide(cfg, sample_rate, bit_depth)
    if not d.convert:  # within the limits: the FLAC destination's way
        write_flac(src, dest, tags, pictures, cover, register_tmp=register_tmp,
                   unregister_tmp=unregister_tmp, check_cancel=check_cancel,
                   fill_md5=cfg.fill_md5, registry=registry, on_filled=on_filled)
        return d
    ensure_export_parent(dest, check_cancel)
    tmp = tmp_path_for(dest)
    if register_tmp:
        register_tmp(tmp)
    try:
        encode(src, tmp, cfg, d, registry, check_cancel)
        rewrite_metadata(tmp, tags, pictures, cover)
        if check_cancel:
            check_cancel()
        publish(tmp, dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    finally:
        if unregister_tmp:
            unregister_tmp(tmp)
    return d
