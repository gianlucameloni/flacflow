"""FLAC export: copy the source, rewrite metadata/pictures from the overlay, atomic rename.

Audio frames are never touched: only metadata blocks are rewritten (mutagen).
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from mutagen.flac import FLAC, Picture

from ...i18n import LocalizedError, Msg
from .. import tags as T
from . import diagnostics
from .images import CoverOptions, PreparedImage, prepare
from .publication import publish

if TYPE_CHECKING:
    from .mp3_encoder import ProcessRegistry

TMP_MARK = ".fftmp-"  # temp files: ".fftmp-<32 hex><ext>" (fixed, short: long names must still fit)
LEGACY_TMP_MARK = ".flacflow-tmp-"  # older pattern ".<name>.flacflow-tmp-<12 hex>": still purged


class Cancelled(Exception):
    pass


class Md5FillError(LocalizedError, RuntimeError):
    """The lossless re-encode that fills a missing STREAMINFO MD5 failed or changed the audio."""


FILL_COMPRESSION = 8  # ``flac -8`` for the re-encode that computes the MD5


def source_md5(path: Path) -> int:
    """The STREAMINFO MD5 of a FLAC file as an int; 0 when absent (all zero) or unreadable."""
    try:
        return int(FLAC(path).info.md5_signature or 0)
    except Exception:  # noqa: BLE001
        return 0


@dataclass
class PictureSpec:
    data: bytes
    mime: str
    pic_type: int
    description: str
    cache_key: str | None = None


def is_temp_name(name: str) -> bool:
    """Recognize only the names produced by current and legacy export writers."""
    if name.startswith(TMP_MARK):
        token, dot, ext = name[len(TMP_MARK):].partition(".")
        return (re.fullmatch("[0-9a-f]{32}", token) is not None
                and (not dot or (bool(ext) and "." not in ext and len(os.fsencode(ext)) <= 7)))
    stem, marker, token = name.rpartition(LEGACY_TMP_MARK)
    return bool(marker and stem.startswith(".") and len(stem) > 1 and re.fullmatch("[0-9a-f]{12}", token))


def tmp_path_for(dest: Path) -> Path:
    """Temp file next to ``dest`` (same filesystem -> atomic rename) with a fixed-length name, so
    a destination name close to the 255-byte limit still works."""
    ext = dest.suffix if len(dest.suffix.encode()) <= 8 else ""
    return dest.with_name(f"{TMP_MARK}{uuid.uuid4().hex}{ext}")


def prepare_pictures(
    pictures: list[PictureSpec], cover: CoverOptions
) -> list[tuple[PictureSpec, PreparedImage]]:
    """The pictures as they are embedded (USB applies a separate byte limit to every image)."""
    return [
        (
            spec,
            prepare(
                spec.data,
                spec.mime,
                cover if spec.pic_type == T.FRONT_COVER or cover.mode == "usb" else CoverOptions("source"),
                spec.cache_key,
            ),
        )
        for spec in pictures
    ]


def _padding(info) -> int:  # noqa: ANN001
    return 4096


def rewrite_metadata(
    path: Path, tags: T.Tags, pictures: list[PictureSpec], cover: CoverOptions
) -> None:
    """Replace the Vorbis comments and pictures of a FLAC file in place (audio frames untouched);
    source ID3v2/ID3v1 are dropped."""
    f = FLAC(path)
    f.clear_pictures()
    if f.tags is None:
        f.add_tags()
    del f.tags[:]
    for key, values in T.writable(tags).items():
        for v in values:
            f.tags.append((key, v))
    for spec, prepared in prepare_pictures(pictures, cover):
        pic = Picture()
        pic.type = spec.pic_type
        pic.mime = prepared.mime
        pic.desc = spec.description
        pic.data = prepared.data
        pic.width, pic.height, pic.depth = prepared.width, prepared.height, prepared.depth
        f.add_picture(pic)
    f.save(padding=_padding, deleteid3=True)  # also drops source ID3v2/ID3v1


def _run_flac(
    cmd: list[str],
    registry: ProcessRegistry | None,
    check_cancel: Callable[[], None] | None,
    *,
    hash_stdout: bool = False,
) -> str:
    """Run ``flac``; returns the MD5 hex of its stdout (when asked). Raises ``Md5FillError``."""
    if shutil.which("flac") is None:
        raise Md5FillError(Msg("encode.tool_missing", tool="flac"))
    h = hashlib.md5()  # noqa: S324 - the FLAC format defines its audio checksum as MD5
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE if hash_stdout else subprocess.DEVNULL, stderr=err,
        )
        if registry:
            registry.add(proc, check=check_cancel)
        try:
            if hash_stdout:
                assert proc.stdout is not None
                while chunk := proc.stdout.read(1 << 20):
                    h.update(chunk)
            rc = proc.wait()
        finally:
            if registry:
                registry.remove(proc)
        if check_cancel:
            check_cancel()
        if rc != 0:
            err.seek(0)
            raise Md5FillError(Msg("export.md5_fill_failed", rc=rc, output=err.read().decode(errors="replace").strip()[-300:]))
    return h.hexdigest()


def decoded_pcm_md5(
    path: Path, registry: ProcessRegistry | None = None, check_cancel: Callable[[], None] | None = None
) -> int:
    """MD5 of the decoded PCM, defined like the one in STREAMINFO: signed little-endian samples,
    interleaved, ``ceil(bits / 8)`` bytes per sample (what ``flac -d`` writes with these options)."""
    cmd = ["flac", "--decode", "--stdout", "--silent", "--force-raw-format",
           "--endian=little", "--sign=signed", "--", str(path)]
    return int(_run_flac(cmd, registry, check_cancel, hash_stdout=True), 16)


def reencode_fill_md5(
    src: Path,
    out: Path,
    registry: ProcessRegistry | None = None,
    check_cancel: Callable[[], None] | None = None,
) -> int:
    """Losslessly re-encode ``src`` into ``out`` (``flac -8 --verify``) so STREAMINFO gets its MD5,
    and check that the decoded PCM of the result is bit-identical to the source's. Returns the MD5;
    raises ``Md5FillError`` (and the caller must not publish ``out``) on any mismatch."""
    want = decoded_pcm_md5(src, registry, check_cancel)
    _run_flac(
        ["flac", f"-{FILL_COMPRESSION}", "--verify", "--silent", "--force", "--no-preserve-modtime",
         "-o", str(out), "--", str(src)],
        registry, check_cancel,
    )
    got = source_md5(out)
    if not got or got != want:
        raise Md5FillError(Msg("export.md5_fill_mismatch"))
    # the output's own samples must hash to the same value too (not just what the header claims)
    if decoded_pcm_md5(out, registry, check_cancel) != want:
        raise Md5FillError(Msg("export.md5_fill_mismatch"))
    return got


def write_flac(
    src: Path,
    dest: Path,
    tags: T.Tags,
    pictures: list[PictureSpec],
    cover: CoverOptions,
    *,
    register_tmp: Callable[[Path], None] | None = None,
    unregister_tmp: Callable[[Path], None] | None = None,
    check_cancel: Callable[[], None] | None = None,
    fill_md5: bool = False,
    registry: ProcessRegistry | None = None,
    on_filled: Callable[[int], None] | None = None,
) -> None:
    """Write ``dest``. With ``fill_md5`` and a source whose STREAMINFO MD5 is all zero the audio is
    re-encoded losslessly (``flac -8``) so the file gets a real MD5, after a bit-identical PCM
    check; ``on_filled`` receives that MD5. Otherwise the frames are copied untouched."""
    diagnostics.phase("mkdir")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = tmp_path_for(dest)
    if register_tmp:
        register_tmp(tmp)
    try:
        if fill_md5 and not source_md5(src):
            diagnostics.phase("encode")
            md5 = reencode_fill_md5(src, tmp, registry, check_cancel)
            if on_filled:
                on_filled(md5)
        else:
            diagnostics.phase("copy")
            shutil.copyfile(src, tmp)
        if check_cancel:
            check_cancel()
        diagnostics.phase("metadata")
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
