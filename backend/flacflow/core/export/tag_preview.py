"""Preview the logical tags a destination will store, without encoding or writing a file."""

from __future__ import annotations

from io import BytesIO

from mutagen.id3 import ID3

from ...db.models import Track
from .. import artist_credits, replaygain, tags
from ..convert import _finish
from ..intl_compose import COMPOSE_MODES, primary_tags, same
from ..lossy import _id3_tags
from .artist_tags import project_artists
from .id3 import build_id3
from .lossy_encoder import atoms_to_tags, build_mp4_atoms
from .profiles import DestinationConfig, Mp3Config, OpusConfig
from .runner import lossy_tags

SCROBBLE_KEYS = ("ARTIST", "TITLE")


def planned_tags(
    track: Track, destination: str, cfg: DestinationConfig, intl_format: str, id3_version: str
) -> tuple[tags.Tags, bool, dict[str, list[str]]]:
    values = lossy_tags(track, cfg, intl_format, id3_version)
    codec = cfg.codec if isinstance(cfg, OpusConfig) else destination
    pending = not track.lossy and cfg.replaygain != "off"
    if pending:
        # The export stage measures audio later. Never present old gain values as its result.
        if codec == "opus":
            values = replaygain.apply_r128(values, cfg.replaygain, None, None)
        else:
            values = replaygain.strip_replaygain(values)
    projected = _project(values, codec, id3_version)
    missing = [key for key in SCROBBLE_KEYS if not any(v.strip() for v in tags.get_values(projected, key))]
    composed: list[str] = []
    if cfg.intl_titles in COMPOSE_MODES:
        # Compare in the destination's representation so merged ID3v2.3 text and ordinary punctuation
        # in source tags don't look like names composed by the export.
        keys = (*SCROBBLE_KEYS, "ARTISTS", artist_credits.layout_key("ARTIST"))
        source = {k: v for k, v in track.current_tags.items() if k.upper() in keys}
        original = _project(project_artists(source, source, cfg, intl_format, id3_version), codec, id3_version)
        for key in SCROBBLE_KEYS:
            if key in missing:
                continue
            before, after = tags.get_values(original, key), tags.get_values(projected, key)
            # A chosen capitalization renders a single title even in compose mode.
            if key == "TITLE" and len(before) == len(after) and all(
                same(a, b) for a, b in zip(before, after, strict=True)
            ):
                continue
            if before != after:
                composed.append(key)
    elif cfg.compose_work_title and "TITLE" not in missing:
        without_work = cfg.model_copy(update={"compose_work_title": False})
        original = _project(lossy_tags(track, without_work, intl_format, id3_version), codec, id3_version)
        if tags.get_values(projected, "TITLE") != tags.get_values(original, "TITLE"):
            composed = ["TITLE"]
    notes = {"missing": missing, "composed": composed}
    losses = projection_losses(track.current_tags, cfg, intl_format, id3_version, values)
    if losses:
        notes["loss_codes"] = losses
    return projected, pending, notes


def projection_losses(
    source: tags.Tags, cfg: DestinationConfig, fmt: str, id3_version: str, values: tags.Tags,
) -> list[str]:
    codes: dict[str, None] = {}
    primary = primary_tags(source, cfg.intl_titles, fmt)
    if cfg.compose_work_title and tags.get_values(primary, "TITLE") != tags.get_values(values, "TITLE"):
        codes["work_title"] = None
    for base in tags.INTL_BASES:
        original = tags.get_values(source, base)
        variants = tags.get_values(source, base + tags.INTL_SUFFIX)
        if not variants:
            continue
        if len(variants) > len(original) or not all(v.strip() for v in original):
            codes["ambiguous_credit"] = None
        elif cfg.intl_titles != "off" and (len(variants) < len(original) or any(
            not v.strip() or v == original[i] for i, v in enumerate(variants)
        )):
            codes["fallback_original"] = None
        if isinstance(cfg, Mp3Config) and id3_version == "2.3" and (
            len(original) > 1 or len(tags.get_values(source, base + "S")) > 1
        ):
            codes["merged_id3"] = None
    return list(codes)


def _project(values: tags.Tags, codec: str, id3_version: str) -> tags.Tags:
    if codec == "mp3":
        # Round-trip just the frames, including ID3v2.3's merged text values.
        buf = BytesIO()
        build_id3(values, None, id3_version).save(buf, v2_version=3 if id3_version == "2.3" else 4)
        buf.seek(0)
        decoded, _ = _id3_tags(ID3(buf))
        return _finish(decoded)
    if codec in ("aac", "alac"):
        return _finish(atoms_to_tags(build_mp4_atoms(values)))
    return tags.writable(values)


def tag_effects(source: tags.Tags, written: tags.Tags, cfg: DestinationConfig, fmt: str, pending: bool) -> dict[str, str]:
    """Explain differences from the workspace using the actual destination projection."""
    out = {k.upper(): v for k, v in written.items()}
    effects = {}
    primary = primary_tags(source, cfg.intl_titles, fmt)
    measured: set[str] = set()
    if pending:
        # Ask the writer which keys could be measured, without inventing a final value.
        apply = replaygain.apply_r128 if isinstance(cfg, OpusConfig) and cfg.codec == "opus" else replaygain.apply_replaygain
        measured.update(apply({}, cfg.replaygain, (0, 0), (0, 0)))
    for field, values in tags.writable(source).items():
        key = field.upper()
        if out.get(key) == values:
            continue
        if key in measured:
            effects[key] = "pending"
        elif key in out:
            effects[key] = "changed"
        elif key in ("ARTISTS", "ALBUMARTISTS") and key[:-1] in out and (
            cfg.artist_mode == "primary_list" or not tags.get_values(primary, key[:-1])
        ):
            effects[key] = key[:-1]
        elif key in tags.INTL_KEYS and (base := key.removesuffix(tags.INTL_SUFFIX)) in out and (
            tags.get_values(primary, base) != tags.get_values(source, base)
        ):
            effects[key] = base
        else:
            effects[key] = "excluded"
    return effects
