"""Apply structure and tags (DESIGN 18.3): the tag half.

The processed FLACs are the single source of truth. For every derived file (MP3, Opus / AAC / ALAC,
Reduced FLAC) that is paired with its FLAC, this module builds the tags and the cover the export would
write for that destination, compares them with what the file has, and, when they differ, rewrites
only the metadata: the file is copied next to itself, the tags are written on the copy with the same
writers the export uses, the copy is verified with the export's verify function and then renamed over
the original. Audio data is never re-encoded; on any failure the original is left untouched.

ReplayGain is never measured here: the ReplayGain tags of the FLAC are copied as they are (the mode of
the destination only decides which ones), and the Opus ``R128_*`` tags are derived from them.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mutagen.flac import FLAC
from mutagen.id3 import ID3, ID3NoHeaderError
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus

from ..i18n import LocalizedError, Msg
from . import replaygain as rgm
from . import tags as T
from .export import verify as V
from .export.artist_tags import project_artists
from .export.flac_lite import decide as lite_decide
from .export.flac_writer import PictureSpec, prepare_pictures, rewrite_metadata, tmp_path_for
from .export.id3 import build_id3, write_id3
from .export.images import CoverOptions, PreparedImage, prepare
from .export.lossy_encoder import (
    alac_decision,
    build_mp4_atoms,
    normalize_atoms,
    picture_block,
    write_mp4_tags,
    write_opus_tags,
)
from .export.profiles import DestinationConfig, FlacLiteConfig, OpusConfig
from .intl_compose import (
    DEFAULT_FORMAT,
    LEGACY_MODES,
    IntlMode,
    export_tags,
    primary_tags,
    source_names,
    writable_titles,
)
from .works import project_title

MAX_CHANGES = 20  # differences listed per file in the preview (the count is the real one)
SHOWN = 80  # characters of a value in a difference


class TagWriteError(LocalizedError):
    pass


@dataclass
class DestSpec:
    """One derived destination of the profile: its config, and for MP3 the ID3 options."""

    name: str  # mp3 | opus | flac_lite
    cfg: DestinationConfig
    id3_version: str = "2.4"
    id3v1: bool = False
    source_intl_titles: IntlMode = "off"
    intl_format: str = DEFAULT_FORMAT

    @property
    def exts(self) -> frozenset[str]:
        if self.name == "mp3":
            return frozenset({".mp3"})
        if self.name == "flac_lite":
            return frozenset({".flac"})
        assert isinstance(self.cfg, OpusConfig)
        return frozenset({"." + self.cfg.ext})

    @property
    def cover(self) -> CoverOptions:
        return self.cfg.embedded_options()


@dataclass
class FlacSource:
    """The facts about one processed FLAC that the derived files take from it."""

    path: Path
    tags: T.Tags
    pictures: list[PictureSpec]
    duration: float
    channels: int
    sample_rate: int
    bit_depth: int


def read_flac_source(path: Path) -> FlacSource:
    f = FLAC(path)
    tags = T.merge_duplicate_keys([(str(k), str(v)) for k, v in (f.tags or [])])
    pics = [
        PictureSpec(bytes(p.data), p.mime, int(p.type), p.desc or "", hashlib.sha1(bytes(p.data)).hexdigest())
        for p in f.pictures
    ]
    i = f.info
    return FlacSource(
        path, tags, pics, float(i.length), int(i.channels), int(i.sample_rate), int(i.bits_per_sample)
    )


# ------------------------------------------------------------------ what the file should have


def _gain(value: str | None) -> float | None:
    try:
        return float((value or "").split()[0])
    except (ValueError, IndexError):
        return None


def path_tags(flac_tags: T.Tags, spec: DestSpec) -> tuple[T.Tags, T.Tags]:
    """Primary and original names for the derived file's template."""
    original = source_names(flac_tags, spec.source_intl_titles, spec.intl_format)
    if original is flac_tags and spec.cfg.intl_titles in LEGACY_MODES:
        return flac_tags, original
    return primary_tags(original, spec.cfg.intl_titles, spec.intl_format), original


def wanted_tags(
    flac_tags: T.Tags, cfg: DestinationConfig, source_mode: IntlMode = "off", fmt: str = DEFAULT_FORMAT, id3_version: str = "2.4",
) -> T.Tags:
    """Use the processed FLAC's names and gain values according to the destination profile."""
    original = source_names(flac_tags, source_mode, fmt)
    if original is flac_tags and cfg.intl_titles in LEGACY_MODES:
        out = writable_titles(T.writable(flac_tags), cfg.intl_titles)
    else:
        out = export_tags(T.writable(original), cfg.intl_titles, fmt)
    out = project_artists(original, out, cfg, fmt, id3_version)
    if cfg.compose_work_title:
        out = project_title(out)
    out = rgm.strip_replaygain(out)
    out = {k: v for k, v in out.items() if k.casefold() not in {r.casefold() for r in rgm.R128_KEYS}}
    mode = cfg.replaygain
    if mode == "off":
        return out
    tg = T.get_first(flac_tags, "REPLAYGAIN_TRACK_GAIN")
    if _gain(tg) is None:
        return out  # the FLAC has no ReplayGain: nothing to copy (a loudness scan is the export's job)
    if isinstance(cfg, OpusConfig) and cfg.codec == "opus":
        out["R128_TRACK_GAIN"] = [rgm.format_r128(_gain(tg))]  # type: ignore[arg-type]
        ag = _gain(T.get_first(flac_tags, "REPLAYGAIN_ALBUM_GAIN"))
        if mode == "album" and ag is not None:
            out["R128_ALBUM_GAIN"] = [rgm.format_r128(ag)]
        return out
    keys = ["REPLAYGAIN_TRACK_GAIN", "REPLAYGAIN_TRACK_PEAK"]
    if mode == "album":
        keys += ["REPLAYGAIN_ALBUM_GAIN", "REPLAYGAIN_ALBUM_PEAK"]
    for k in keys:
        v = T.get_values(flac_tags, k)
        if v:
            out[k] = list(v)
    return out


def wanted_cover(src: FlacSource, spec: DestSpec) -> PreparedImage | None:
    """The FLAC's front picture as the export prepares it for this destination (MP3, Opus, AAC)."""
    if not src.pictures:
        return None
    front = next((s for s in src.pictures if s.pic_type == T.FRONT_COVER), src.pictures[0])
    return prepare(front.data, front.mime, spec.cover, front.cache_key)


# ------------------------------------------------------------------ comparison


def _short(vals: Any) -> str:
    text = " | ".join(str(v) for v in vals) if isinstance(vals, list | tuple) else str(vals)
    return text if len(text) <= SHOWN else text[: SHOWN - 1] + "…"


@dataclass
class TagDiff:
    changes: list[dict[str, Any]] = field(default_factory=list)  # {op: add|remove|change, key, from, to}
    cover_changed: bool = False

    @property
    def n(self) -> int:
        return len(self.changes)

    def __bool__(self) -> bool:
        return bool(self.changes) or self.cover_changed

    def view(self) -> dict[str, Any]:
        return {
            "changes": self.changes[:MAX_CHANGES], "more": max(0, self.n - MAX_CHANGES),
            "total": self.n, "cover_changed": self.cover_changed,
        }


def _diff_maps(want: dict[str, Any], got: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for k in sorted(want.keys() | got.keys()):
        if k not in got:
            out.append({"op": "add", "key": k, "from": None, "to": _short(want[k])})
        elif k not in want:
            out.append({"op": "remove", "key": k, "from": _short(got[k]), "to": None})
        elif want[k] != got[k]:
            out.append({"op": "change", "key": k, "from": _short(got[k]), "to": _short(want[k])})
    return out


def _vorbis_map(pairs: list[tuple[str, str]]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for k, v in pairs:
        out.setdefault(k.upper(), []).append(v)
    return {k: sorted(v) for k, v in out.items()}


def _diff_mp3(path: Path, spec: DestSpec, tags: T.Tags, cover: PreparedImage | None) -> TagDiff:
    version = spec.id3_version
    want = build_id3(tags, cover, version)
    try:
        got: ID3 | None = ID3(path, translate=version != "2.3")
    except ID3NoHeaderError:
        got = None
    d = TagDiff()
    want_frames = {k: V._frame_value(f) for k, f in want.items() if not k.startswith("APIC")}
    got_frames = {k: V._frame_value(f) for k, f in (got or {}).items() if not k.startswith("APIC")}
    d.changes = _diff_maps(want_frames, got_frames)
    if got is not None:
        want_ver = (2, 3, 0) if version == "2.3" else (2, 4, 0)
        if tuple(got.version) != want_ver:
            d.changes.insert(0, {"op": "change", "key": "ID3 version", "from": ".".join(map(str, got.version)),
                                 "to": version})
    has_v1 = False
    if path.stat().st_size >= 128:
        with open(path, "rb") as fh:
            fh.seek(-128, 2)
            has_v1 = fh.read(3) == b"TAG"
    if has_v1 != spec.id3v1:
        d.changes.append({"op": "add" if spec.id3v1 else "remove", "key": "ID3v1", "from": None, "to": None})
    want_apic = next((f for k, f in want.items() if k.startswith("APIC")), None)
    got_apic = next((f for k, f in (got or {}).items() if k.startswith("APIC")), None)
    d.cover_changed = (want_apic is None) != (got_apic is None) or (
        want_apic is not None and got_apic is not None
        and (want_apic.data != got_apic.data or want_apic.mime != got_apic.mime)
    )
    return d


def _diff_opus(path: Path, tags: T.Tags, cover: PreparedImage | None) -> TagDiff:
    audio = OggOpus(path)
    pairs = [(str(k), str(v)) for k, v in (audio.tags or [])]
    got_pic = [v for k, v in pairs if k.upper() == "METADATA_BLOCK_PICTURE"]
    got = T.merge_duplicate_keys([(k, v) for k, v in pairs if k.upper() != "METADATA_BLOCK_PICTURE"])
    want_map = _vorbis_map(V._tag_pairs(tags))
    got_map = _vorbis_map(V._tag_pairs(got))
    return TagDiff(_diff_maps(want_map, got_map), got_pic != ([picture_block(cover)] if cover else []))


def _diff_mp4(path: Path, tags: T.Tags, cover: PreparedImage | None) -> TagDiff:
    audio = MP4(path)
    want = normalize_atoms(build_mp4_atoms(tags))
    got = normalize_atoms(audio.tags or {})
    covr = (audio.tags or {}).get("covr") or []
    changed = (cover is None) != (not covr) or (cover is not None and (len(covr) != 1 or bytes(covr[0]) != cover.data))
    return TagDiff(_diff_maps(want, got), changed)


def _diff_flac(path: Path, spec: DestSpec, tags: T.Tags, pictures: list[PictureSpec]) -> TagDiff:
    f = FLAC(path)
    got = T.merge_duplicate_keys([(str(k), str(v)) for k, v in (f.tags or [])])
    d = TagDiff(_diff_maps(_vorbis_map(V._tag_pairs(tags)), _vorbis_map(V._tag_pairs(got))))
    expected = prepare_pictures(pictures, spec.cover)
    now = [(int(p.type), p.desc or "", bytes(p.data)) for p in f.pictures]
    want = [(s.pic_type, s.description, pr.data) for s, pr in expected]
    d.cover_changed = now != want
    return d


def compare(spec: DestSpec, src: FlacSource, path: Path) -> TagDiff:
    """What differs between ``path`` and what the export would write for it (empty: up to date)."""
    tags = wanted_tags(src.tags, spec.cfg, spec.source_intl_titles, spec.intl_format, spec.id3_version)
    if spec.name == "flac_lite":
        return _diff_flac(path, spec, tags, src.pictures)
    cover = wanted_cover(src, spec)
    if spec.name == "mp3":
        return _diff_mp3(path, spec, tags, cover)
    assert isinstance(spec.cfg, OpusConfig)
    return _diff_opus(path, tags, cover) if spec.cfg.codec == "opus" else _diff_mp4(path, tags, cover)


# ------------------------------------------------------------------ writing


def _verify(spec: DestSpec, src: FlacSource, tmp: Path, tags: T.Tags, cover: PreparedImage | None,
            cancel: threading.Event) -> None:
    if spec.name == "mp3":
        ok, msg = V.verify_mp3(src.duration, tmp, tags, cover, spec.id3_version, spec.id3v1, cancel=cancel)
    elif spec.name == "flac_lite":
        assert isinstance(spec.cfg, FlacLiteConfig)
        ok, msg = V.verify_flac_lite(
            src.path, tmp, tags, src.pictures, spec.cover, lite_decide(spec.cfg, src.sample_rate, src.bit_depth),
            src.duration, src.channels, cancel=cancel,
        )
    else:
        assert isinstance(spec.cfg, OpusConfig)
        if spec.cfg.codec == "alac":
            ok, msg = V.verify_alac(
                src.path, tmp, tags, cover, alac_decision(spec.cfg, src.sample_rate, src.bit_depth),
                src.duration, src.channels, cancel=cancel,
            )
        else:
            ok, msg = V.verify_lossy(src.duration, tmp, tags, cover, spec.cfg.codec, cancel=cancel)
    if not ok:
        raise TagWriteError(Msg("structure.verify_failed", reason=msg))


def write_tags(spec: DestSpec, src: FlacSource, path: Path, cancel: threading.Event) -> None:
    """Rewrite the tags and cover of ``path`` (never the audio): write a copy, verify it, rename it over
    the original. Raises on any failure, with the original untouched and no temporary file left."""
    tags = wanted_tags(src.tags, spec.cfg, spec.source_intl_titles, spec.intl_format, spec.id3_version)
    cover = None if spec.name == "flac_lite" else wanted_cover(src, spec)
    tmp = tmp_path_for(path)
    try:
        shutil.copy2(path, tmp)
        if spec.name == "mp3":
            write_id3(tmp, build_id3(tags, cover, spec.id3_version), spec.id3_version, spec.id3v1)
        elif spec.name == "flac_lite":
            rewrite_metadata(tmp, tags, src.pictures, spec.cover)
        else:
            assert isinstance(spec.cfg, OpusConfig)
            if spec.cfg.codec == "opus":
                write_opus_tags(tmp, tags, cover)
            else:
                write_mp4_tags(tmp, tags, cover)
        if cancel.is_set():
            raise TagWriteError(Msg("structure.cancelled"))
        _verify(spec, src, tmp, tags, cover, cancel)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise
