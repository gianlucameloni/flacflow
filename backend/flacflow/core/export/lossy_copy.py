"""Export of a lossy source without re-encoding (DESIGN 18.15).

The source file is copied byte for byte into a temporary file next to the destination; then only its tags
and cover are rewritten with the writer of the destination: ``write_id3`` (the ID3 version and ID3v1 option
of the MP3 encoder profile), ``write_mp4_tags`` (AAC) or ``write_opus_tags`` (Opus). Those writers replace
the tag block and leave the audio frames (MP3), the ``mdat`` (MP4) and the audio packets (Ogg) as they were,
which the verification checks afterwards. The file then replaces the destination atomically, like every
other export.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from .. import replaygain as rgm
from .. import tags as T
from .flac_writer import tmp_path_for
from .id3 import build_id3, write_id3
from .images import PreparedImage
from .lossy_encoder import write_mp4_tags, write_opus_tags
from .publication import ensure_export_parent, publish

CHUNK = 1 << 20


def strip_gain_tags(tags: T.Tags) -> T.Tags:
    """The tags without any ReplayGain / R128 gain key: what a lossy copy gets when the destination's
    ReplayGain option is off (when it is on, the source's own gain tags are kept: nothing is measured)."""
    drop = {k.casefold() for k in (*rgm.RG_KEYS, *rgm.R128_KEYS)}
    return {k: list(v) for k, v in tags.items() if k.casefold() not in drop}


def copy_bytes(src: Path, dest: Path, check_cancel: Callable[[], None] | None = None) -> None:
    with open(src, "rb") as fin, open(dest, "wb") as fout:
        while chunk := fin.read(CHUNK):
            fout.write(chunk)
            if check_cancel:
                check_cancel()


def write_lossy_copy(
    src: Path,
    dest: Path,
    tags: T.Tags,
    cover: PreparedImage | None,
    codec: str,
    *,
    id3_version: str = "2.4",
    id3v1: bool = False,
    register_tmp: Callable[[Path], None] | None = None,
    unregister_tmp: Callable[[Path], None] | None = None,
    check_cancel: Callable[[], None] | None = None,
) -> None:
    """Copy ``src`` to ``dest`` (through a temp file) with ``tags`` and ``cover`` written by the writer of ``codec``."""
    ensure_export_parent(dest, check_cancel)
    tmp = tmp_path_for(dest)
    if register_tmp:
        register_tmp(tmp)
    try:
        copy_bytes(src, tmp, check_cancel)
        if codec == "mp3":
            write_id3(tmp, build_id3(tags, cover, id3_version), id3_version, id3v1)
        elif codec == "aac":
            write_mp4_tags(tmp, tags, cover)
        elif codec == "opus":
            write_opus_tags(tmp, tags, cover)
        else:  # Vorbis has no destination: the planner never gets here
            raise ValueError(f"no_writer:{codec}")
        if check_cancel:
            check_cancel()
        publish(tmp, dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    finally:
        if unregister_tmp:
            unregister_tmp(tmp)
