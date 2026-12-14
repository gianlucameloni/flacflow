"""Audit audio outputs against the selected export profile without writing files."""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from mutagen.flac import FLAC
from mutagen.id3 import ID3, ID3NoHeaderError
from mutagen.mp3 import MP3
from sqlalchemy import Engine
from sqlmodel import Session, col, select

from ...db.models import (
    EncoderProfile,
    ExportItem,
    ExportRun,
    HistoryFile,
    HistoryRun,
    Picture,
    Track,
)
from ...i18n import Msg, error_msg
from ...settings import Settings
from .. import history, overlay, replaygain, sources
from .. import tags as T
from ..lossy import payload_digest
from ..paths import UnsafePathError, resolve_inside
from ..procgate import ProcessGate
from . import verify
from .flac_writer import PictureSpec, prepare_pictures
from .id3 import build_id3
from .images import CoverOptions, prepare
from .mp3_encoder import ProcessRegistry
from .planner import ExportPlan, PlanItem
from .profiles import DestinationConfig, FlacConfig
from .runner import lossy_tags

DESTINATIONS = {"flac", "mp3"}


def known_outputs(session: Session, workspace_id: int, plan: ExportPlan) -> dict[int, set[str]]:
    """MP3 transcodes can be confirmed when their bytes match a verified run of the same plan."""
    signatures: dict[int, set[str]] = {}
    if "mp3" not in plan.destinations:
        return signatures
    rows = session.exec(
        select(ExportItem, ExportRun)
        .join(ExportRun, col(ExportRun.id) == col(ExportItem.run_id))
        .where(
            ExportRun.workspace_id == workspace_id,
            ExportItem.status == "verified",
            ExportItem.kind == "track",
            ExportItem.destination == "mp3",
            col(ExportItem.output_sha256).is_not(None),
        )
    )
    for item, run in rows:
        if (run.recovery_inputs or {}).get("signature") == plan.recovery_signature:
            signatures.setdefault(item.track_id, set()).add(item.output_sha256)
    return signatures


def _recorded_path(
    session: Session,
    plan: ExportPlan,
    item: PlanItem,
    track: Track,
    base: Path,
    dest: Path,
    *,
    different_path: bool,
) -> str | None:
    records = session.exec(
        select(HistoryFile, HistoryRun)
        .join(HistoryRun, col(HistoryRun.id) == col(HistoryFile.run_id))
        .where(
            HistoryFile.src_rel == track.rel_path,
            HistoryFile.kind == "track",
            HistoryFile.destination == item.destination,
            HistoryFile.base_path == str(base),
            col(HistoryFile.removed_at).is_(None),
        )
        .order_by(col(HistoryFile.id).desc())
    )
    for old, run in records:
        same_path = old.dest_path == str(dest)
        if run.profile_name != plan.profile_name or not old.sha256 or same_path == different_path:
            continue
        if different_path and (
            old.src_md5 != track.audio_md5 if old.src_md5 else old.src_size != track.size
        ):
            continue
        try:
            path = resolve_inside(base, Path(old.dest_path).relative_to(base).as_posix())
            if (
                path.is_file()
                and path.stat().st_size == old.size
                and history.file_sha256(path) == old.sha256
            ):
                return path.relative_to(base).as_posix()
        except (OSError, ValueError, UnsafePathError, RuntimeError):
            continue
    return None


def _differences(expected: T.Tags, actual: T.Tags, ignore: set[str]) -> list[dict[str, Any]]:
    return [
        {"key": key, "expected": expected.get(key, []), "actual": actual.get(key, [])}
        for key in sorted(expected.keys() | actual.keys())
        if key.upper() not in ignore and expected.get(key, []) != actual.get(key, [])
    ]


def _picture_specs(session: Session, settings: Settings, track: Track) -> list[PictureSpec]:
    pictures = []
    for ref in track.current_pictures:
        pic = session.get(Picture, ref["hash"])
        if pic is None:
            raise verify.VerifyError(Msg("export_audit.source_artwork_unavailable"))
        try:
            data = (settings.pictures_dir / f"{pic.hash}.{pic.ext}").read_bytes()
        except OSError as exc:
            raise verify.VerifyError(Msg("export_audit.source_artwork_unavailable")) from exc
        pictures.append(
            PictureSpec(
                data,
                pic.mime,
                int(ref.get("type", T.FRONT_COVER)),
                ref.get("description", ""),
                pic.hash,
            )
        )
    return pictures


def _flac_metadata(
    audio: FLAC,
    values: T.Tags,
    pictures: list[PictureSpec],
    cover: CoverOptions,
    ignore: set[str],
) -> tuple[list[dict[str, Any]], Msg | None]:
    expected = T.normalized(T.writable(values))
    actual = T.normalized(T.merge_duplicate_keys(list(audio.tags or [])))
    diffs = _differences(
        {key.upper(): sorted(vals) for key, vals in expected.items() if vals},
        {key.upper(): sorted(vals) for key, vals in actual.items() if vals},
        ignore,
    )
    prepared = prepare_pictures(pictures, cover)
    if len(audio.pictures) != len(prepared):
        return diffs, Msg(
            "verify.pictures_count", expected=len(prepared), found=len(audio.pictures)
        )
    for i, (actual_picture, (spec, image)) in enumerate(
        zip(audio.pictures, prepared, strict=True), 1
    ):
        if (
            actual_picture.data,
            actual_picture.mime,
            int(actual_picture.type),
            actual_picture.desc or "",
        ) != (
            image.data,
            image.mime,
            spec.pic_type,
            spec.description,
        ):
            return diffs, Msg("verify.picture_differs", i=i)
    return diffs, None


def _mp3_metadata(
    path: Path,
    values: T.Tags,
    pictures: list[PictureSpec],
    cover: CoverOptions,
    ignore: set[str],
    enc: EncoderProfile,
) -> tuple[list[dict[str, Any]], Msg | None, list[Msg]]:
    front = next(
        (p for p in pictures if p.pic_type == T.FRONT_COVER), pictures[0] if pictures else None
    )
    prepared = prepare(front.data, front.mime, cover, front.cache_key) if front else None
    expected = build_id3(values, prepared, enc.id3_version)
    issues = []
    try:
        actual = ID3(path, translate=False, load_v1=False)
    except ID3NoHeaderError:
        actual = ID3()
        issues.append(Msg("verify.id3_missing"))
    else:
        if actual.version[:2] != (2, 3 if enc.id3_version == "2.3" else 4):
            issues.append(
                Msg(
                    "verify.id3_version",
                    got=".".join(map(str, actual.version)),
                    want=enc.id3_version,
                )
            )
    with path.open("rb") as file:
        if path.stat().st_size >= 128:
            file.seek(-128, 2)
        has_v1 = file.read(3) == b"TAG"
    if has_v1 != enc.id3v1:
        issues.append(Msg("verify.id3v1_unwanted" if has_v1 else "verify.id3v1_missing"))

    want_frames = {
        key: verify._frame_value(frame)
        for key, frame in expected.items()
        if not key.startswith("APIC:")
    }
    got_frames = {
        key: verify._frame_value(frame)
        for key, frame in actual.items()
        if not key.startswith("APIC:")
    }
    diffs = _differences(want_frames, got_frames, {f"TXXX:{key}" for key in ignore})
    want_pictures = [(f.data, f.mime, f.type, f.desc) for f in expected.getall("APIC")]
    got_pictures = [(f.data, f.mime, f.type, f.desc) for f in actual.getall("APIC")]
    return diffs, Msg("verify.id3_cover_differs") if want_pictures != got_pictures else None, issues


def _audio(
    path: Path,
    src: Path,
    track: Track,
    info: Any,
    item: PlanItem,
    known: set[str],
    registry: ProcessRegistry,
    cancel: threading.Event,
) -> tuple[str, Msg | None]:
    if item.destination == "flac":
        if (info.sample_rate, info.bits_per_sample, info.channels) != (
            track.sample_rate,
            track.bit_depth,
            track.channels,
        ):
            return "different", Msg("verify.audio_differs")
        rc, error, _, _ = verify._run(
            ["flac", "--test", "--silent", "--", str(path)], registry, cancel
        )
        if rc:
            return "different", Msg("verify.flac_t", error=error[-250:] or rc)
        same = (
            f"{info.md5_signature:032x}" == track.audio_md5
            if info.md5_signature and track.audio_md5
            else verify._decoded_pcm_hash(src, registry, cancel)
            == verify._decoded_pcm_hash(path, registry, cancel)
        )
        return ("match", None) if same else ("different", Msg("verify.audio_differs"))
    if item.lossy:
        same = payload_digest(src, "mp3") == payload_digest(path, "mp3")
        return ("match", None) if same else ("different", Msg("verify.audio_differs"))
    if known and history.file_sha256(path) in known:
        return "match", None
    result, error, _, nbytes = verify._run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-v",
            "error",
            "-i",
            str(path),
            "-vn",
            "-f",
            "s16le",
            "-acodec",
            "pcm_s16le",
            "-",
        ],
        registry,
        cancel,
    )
    if result or error:
        return "different", Msg("verify.mp3_decode_errors", error=error[-250:] or result)
    decoded = nbytes / (2 * info.channels * info.sample_rate)
    tol = (
        verify.DURATION_TOLERANCE_S
        + verify.DURATION_TOLERANCE_FRAMES * verify.FRAME_SAMPLES / info.sample_rate
    )
    if abs(decoded - track.duration) > tol:
        return "different", Msg(
            "verify.duration_tol",
            got=f"{decoded:.2f}",
            src=f"{track.duration:.2f}",
            tol=f"{tol:.2f}",
        )
    return "unverified", None


def _audit_one(
    session: Session,
    settings: Settings,
    plan: ExportPlan,
    item: PlanItem,
    cfg: DestinationConfig,
    intl_format: str,
    enc: EncoderProfile | None,
    digest: str,
    known: set[str],
    registry: ProcessRegistry,
    cancel: threading.Event,
) -> dict[str, Any]:
    track = session.get(Track, item.track_id)
    base = plan.bases.get(item.destination)
    if item.errors or item.forced or base is None or item.destination == "mp3" and enc is None:
        return {"state": "unknown", "reasons": item.errors or [Msg("export_audit.plan_error")]}
    if track is None or overlay.track_digest(track) != digest:
        return {"state": "unknown", "reasons": [Msg("export.plan_changed")]}
    src = sources.resolve_source(settings, track.rel_path)
    source_stat = src.stat()
    if (source_stat.st_size, source_stat.st_mtime_ns) != (track.size, track.mtime_ns):
        return {"state": "unknown", "reasons": [Msg("plan.source_changed")]}
    path = resolve_inside(base, item.path)
    if not path.exists():
        previous = _recorded_path(session, plan, item, track, base, path, different_path=True)
        if path.exists():
            return {"state": "unknown", "reasons": [Msg("export_audit.file_changed")]}
        return {
            "state": "stale" if previous else "missing",
            "previous_path": previous,
            "safe_preview": previous is None,
        }
    if not path.is_file():
        return {"state": "unknown", "reasons": [Msg("plan.dir_at_dest")]}
    before = path.stat()
    values = lossy_tags(track, cfg, intl_format)
    ignore: set[str] = set()
    if not track.lossy and cfg.replaygain != "off":
        # The writer replaces these tags after measuring the audio. It can omit them on
        # silent tracks. Compare the rest, including keys the chosen ReplayGain mode drops.
        values = replaygain.strip_replaygain(values)
        ignore = set(replaygain.RG_KEYS[: 4 if cfg.replaygain == "album" else 2])
    pictures = _picture_specs(session, settings, track)
    cover = CoverOptions(cfg.cover_mode, cfg.cover_max_px, cfg.jpeg_quality)
    reasons = []
    if item.destination == "flac":
        file = FLAC(path)
        differences, artwork = _flac_metadata(file, values, pictures, cover, ignore)
        if isinstance(cfg, FlacConfig) and cfg.fill_md5 and not file.info.md5_signature:
            reasons.append(Msg("export_audit.flac_missing_md5"))
    else:
        assert enc is not None
        file = MP3(path)
        differences, artwork, reasons = _mp3_metadata(path, values, pictures, cover, ignore, enc)
    audio, audio_reason = _audio(path, src, track, file.info, item, known, registry, cancel)
    owned = (
        audio == "match"
        or _recorded_path(session, plan, item, track, base, path, different_path=False) is not None
    )
    after = path.stat()
    source_after = src.stat()
    if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
        after.st_dev,
        after.st_ino,
        after.st_size,
        after.st_mtime_ns,
        after.st_ctime_ns,
    ) or (source_stat.st_size, source_stat.st_mtime_ns) != (
        source_after.st_size,
        source_after.st_mtime_ns,
    ):
        return {"state": "unknown", "reasons": [Msg("export_audit.file_changed")]}
    has_tags = bool(differences or reasons)
    state = (
        "stale"
        if audio == "different"
        else "tags"
        if has_tags
        else "artwork"
        if artwork
        else "unknown"
        if audio == "unverified" or ignore
        else "match"
    )
    return {
        "state": state,
        "audio": audio,
        "audio_reason": audio_reason,
        "reasons": reasons,
        "artwork": artwork,
        "differences": differences,
        "gain_unverified": bool(ignore),
        "owned": owned,
        "safe_preview": owned and state in ("tags", "artwork", "stale"),
    }


async def results(
    engine: Engine,
    settings: Settings,
    plan: ExportPlan,
    cfgs: dict[str, DestinationConfig],
    intl_format: str,
    enc: EncoderProfile | None,
    digests: dict[int, str],
    known: dict[int, set[str]],
    gate: ProcessGate,
) -> AsyncIterator[str]:
    cancel = threading.Event()
    registry = ProcessRegistry()

    def audit(item: PlanItem) -> dict[str, Any]:
        try:
            with gate.slot(cancel) as acquired, Session(engine) as session:
                if not acquired:
                    raise verify.VerifyCancelled
                return _audit_one(
                    session,
                    settings,
                    plan,
                    item,
                    cfgs[item.destination],
                    intl_format,
                    enc,
                    digests[item.track_id],
                    known.get(item.track_id, set()),
                    registry,
                    cancel,
                )
        except verify.VerifyCancelled:
            raise
        except verify.VerifyError as exc:
            return {"state": "unknown", "reasons": [error_msg(exc)]}
        except Exception as exc:
            return {
                "state": "unknown",
                "reasons": [Msg("export_audit.cannot_read", error=str(exc))],
            }

    try:
        for item in plan.items:
            if item.destination not in DESTINATIONS:
                continue
            row = await asyncio.to_thread(audit, item)
            yield (
                json.dumps(
                    {
                        "track_id": item.track_id,
                        "album_id": item.album_id,
                        "destination": item.destination,
                        "path": item.path,
                        **row,
                    }
                )
                + "\n"
            )
    except verify.VerifyCancelled:
        pass
    finally:
        cancel.set()
        registry.kill_all()
