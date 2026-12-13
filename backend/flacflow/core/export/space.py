"""Estimate output bytes without opening audio or creating destination folders."""
from __future__ import annotations

import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from ...db.models import EncoderProfile, Track
from .flac_lite import decide
from .lossy_encoder import alac_decision
from .lrc import lrc_bytes
from .profiles import DestinationConfig, FlacLiteConfig, OpusConfig

if TYPE_CHECKING:
    from .planner import ExportPlan


@dataclass
class Amount:
    exact_bytes: int = 0
    estimated_bytes: int = 0
    estimated_files: int = 0
    unknown_files: int = 0


def _free(base: Path | None) -> int | None:
    if base is None:
        return None
    try:
        for directory in (base, *base.parents):
            if directory.is_dir():
                return shutil.disk_usage(directory).free
    except OSError:
        pass
    return None


def _audio(track: Track, dest: str, cfg: DestinationConfig, enc: EncoderProfile | None) -> int | None:
    if track.lossy or dest == "flac":
        return track.size
    if isinstance(cfg, FlacLiteConfig) or isinstance(cfg, OpusConfig) and cfg.codec == "alac":
        if not track.sample_rate or not track.bit_depth:
            return None
        fmt = (decide(cfg, track.sample_rate, track.bit_depth) if isinstance(cfg, FlacLiteConfig)
               else alac_decision(cfg, track.sample_rate, track.bit_depth))
        return round(track.size * fmt.rate * fmt.depth / (track.sample_rate * track.bit_depth))
    bitrate = None
    if dest == "mp3" and enc:
        bitrate = (enc.min_bitrate + enc.max_bitrate) / 2 if enc.mode == "vbr" else enc.bitrate
    elif isinstance(cfg, OpusConfig) and (cfg.codec == "opus" or cfg.mode == "cbr"):
        bitrate = cfg.bitrate
    if bitrate and track.duration:
        return round(track.duration * bitrate * 125)
    return None


def estimate(plan: ExportPlan, tracks: list[Track], cfgs, encoder) -> dict:
    by_id = {t.id: t for t in tracks}
    totals = {d: {"skip": Amount(), "overwrite": Amount()} for d in plan.destinations}

    def add(item, size, exact=False):
        for policy, amount in totals[item.destination].items():
            if item.exists and policy == "skip":
                continue
            if size is None:
                amount.unknown_files += 1
            elif exact:
                amount.exact_bytes += size
            else:
                amount.estimated_bytes += size
                amount.estimated_files += 1

    for item in plan.items:
        add(item, _audio(by_id[item.track_id], item.destination, cfgs[item.destination], encoder))
    for extra in plan.extras:
        add(extra, extra.size, exact=True)
    for lyric in plan.lrcs:
        add(lyric, len(lrc_bytes(by_id[lyric.track_id].current_tags)), exact=True)
    for sidecar in (*plan.covers, *plan.manifests, *plan.playlists, *plan.checksums):
        if not getattr(sidecar, "shared", False):
            add(sidecar, None)
    return {d: {"free_bytes": _free(plan.bases.get(d)), **{p: asdict(a) for p, a in policies.items()}}
            for d, policies in totals.items()}
