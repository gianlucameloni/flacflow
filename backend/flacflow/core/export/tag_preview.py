"""Preview the logical tags a destination will store, without encoding or writing a file."""

from __future__ import annotations

from io import BytesIO

from mutagen.id3 import ID3

from ...db.models import Track
from .. import replaygain, tags
from ..convert import _finish
from ..lossy import _id3_tags
from .id3 import build_id3
from .lossy_encoder import atoms_to_tags, build_mp4_atoms
from .profiles import DestinationConfig, OpusConfig
from .runner import lossy_tags


def planned_tags(
    track: Track, destination: str, cfg: DestinationConfig, intl_format: str, id3_version: str
) -> tuple[tags.Tags, bool]:
    values = lossy_tags(track, cfg, intl_format)
    codec = cfg.codec if isinstance(cfg, OpusConfig) else destination
    pending = not track.lossy and cfg.replaygain != "off"
    if pending:
        # The export stage measures audio later. Never present old gain values as its result.
        if codec == "opus":
            values = replaygain.apply_r128(values, cfg.replaygain, None, None)
        else:
            values = replaygain.strip_replaygain(values)
    if codec == "mp3":
        # Round-trip just the frames, including ID3v2.3's merged text values.
        buf = BytesIO()
        build_id3(values, None, id3_version).save(buf, v2_version=3 if id3_version == "2.3" else 4)
        buf.seek(0)
        decoded, _ = _id3_tags(ID3(buf))
        return _finish(decoded), pending
    if codec in ("aac", "alac"):
        return _finish(atoms_to_tags(build_mp4_atoms(values))), pending
    return tags.writable(values), pending
