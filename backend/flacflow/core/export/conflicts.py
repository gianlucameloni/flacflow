"""Read-only comparison of a preview's existing audio outputs."""
from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

from mutagen.flac import FLAC
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from sqlmodel import Session

from ...db.models import EncoderProfile, Picture, Track
from ...i18n import Msg
from .. import sources, tags
from ..paths import resolve_inside
from ..reviews import Review, parallel_rows
from . import verify
from .flac_lite import decide
from .flac_writer import PictureSpec
from .images import prepare
from .lossy_encoder import alac_decision
from .planner import PlanItem
from .profiles import FlacLiteConfig, OpusConfig
from .runner import lossy_tags


def compare(session, settings, base: Path, item: PlanItem, cfg, intl, encoder_id, registry, cancel):
    if item.errors or item.forced:
        return "unknown", None
    track = session.get(Track, item.track_id)
    if track is None:
        return "unknown", None
    dest = resolve_inside(base, item.path)
    src = sources.resolve_source(settings, track.rel_path)
    if not dest.is_file() or (src.stat().st_size, src.stat().st_mtime_ns) != (track.size, track.mtime_ns):
        return "unknown", None
    opts = cfg.embedded_options()
    specs = []
    for ref in track.current_pictures:
        pic = session.get(Picture, ref["hash"])
        if pic is None:
            return "unknown", None
        data = (settings.pictures_dir / f"{pic.hash}.{pic.ext}").read_bytes()
        specs.append(PictureSpec(data, pic.mime, int(ref.get("type", 3)), ref.get("description", ""), pic.hash))
    codec = track.codec if item.lossy else cfg.codec if isinstance(cfg, OpusConfig) else item.destination
    enc = session.get(EncoderProfile, encoder_id) if codec == "mp3" and encoder_id else None
    version = enc.id3_version if enc else "2.4"
    expected = lossy_tags(track, cfg, intl, version)
    identical_audio = item.lossy or codec in ("flac", "flac_lite", "alac")
    if codec in ("flac", "flac_lite"):
        info = FLAC(dest).info
        rate, depth = track.sample_rate, track.bit_depth
        if isinstance(cfg, FlacLiteConfig):
            decision = decide(cfg, rate, depth)
            identical_audio = not decision.convert
            rate, depth = decision.rate, decision.depth
        if (info.sample_rate, info.bits_per_sample, info.channels) != (rate, depth, track.channels):
            return "different", Msg("verify.audio_differs")
        ok, reason = verify._verify_flac_meta(dest, expected, specs, opts)
    else:
        front = next((p for p in specs if p.pic_type == tags.FRONT_COVER), specs[0] if specs else None)
        cover = prepare(front.data, front.mime, opts, front.cache_key) if front else None
        if codec == "mp3":
            ok, reason = verify._verify_id3(dest, expected, cover, version, enc.id3v1 if enc else False)
        elif codec == "opus":
            ok, reason = verify._verify_opus_meta(OggOpus(dest), expected, cover)
        elif codec in ("alac", "aac"):
            file = MP4(dest)
            if codec == "alac":
                if not str(file.info.codec).startswith("alac"):
                    return "different", Msg("verify.not_alac", codec=file.info.codec)
                decision = alac_decision(cfg, track.sample_rate, track.bit_depth)
                identical_audio = not decision.convert
                if (file.info.sample_rate, file.info.bits_per_sample, file.info.channels) != (decision.rate, decision.depth, track.channels):
                    return "different", Msg("verify.audio_differs")
            ok, reason = verify._verify_mp4_meta(file, expected, cover)
        else:
            return "unknown", None
    dynamic_tags = not item.lossy and cfg.replaygain != "off"
    if not ok and not dynamic_tags:
        return "different", reason
    if not identical_audio:
        return "unknown", None
    if item.lossy:
        # A decoded match alone cannot establish that the copied payload is identical.
        if codec not in ("mp3", "aac"):
            return "unknown", None
        from ..lossy import payload_digest
        same = payload_digest(src, codec) == payload_digest(dest, codec)
    else:
        same = verify._decoded_pcm_hash(src, registry, cancel) == verify._decoded_pcm_hash(dest, registry, cancel)
    if not same:
        return "different", Msg("verify.audio_differs")
    return ("unknown" if dynamic_tags else "same"), None


async def results(engine, settings, plan, cfgs, intl, encoder_id, gate, job: Review) -> AsyncIterator[dict]:
    cancel = job.stop
    registry = job.processes

    def one(item):
        try:
            with gate.slot(cancel) as acquired, Session(engine) as session:
                if not acquired:
                    raise verify.VerifyCancelled
                state, reason = compare(session, settings, plan.bases[item.destination], item,
                                        cfgs[item.destination], intl, encoder_id, registry, cancel)
        except Exception as exc:
            state, reason = "unknown", Msg("verify.failed", type=type(exc).__name__, error=str(exc))
        return dict(destination=item.destination, path=item.path, state=state, reason=reason)

    try:
        items = (item for item in plan.items if item.exists)
        async for _, row in parallel_rows(items, one, min(8, gate.limit), cancel):
            yield row
    finally:
        cancel.set()
        registry.kill_all()
