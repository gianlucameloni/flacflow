"""Format comparison: MP3 header/Xing/LAME tag, FLAC STREAMINFO."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mutagen.flac import FLAC
from mutagen.id3 import ID3, ID3NoHeaderError

from .mp3info import Mp3Info, derive_quality, describe_mode, parse_mp3

# row severity: "critical" differences change the audio (they feed the verdict); "info" ones do not
CRITICAL, INFO = "critical", "info"


def mp3_summary(path: Path) -> dict[str, Any]:
    info: Mp3Info = parse_mp3(path)
    q = derive_quality(info)
    lame = info.lame or {}
    try:
        id3 = ID3(path)
        id3_version = ".".join(map(str, id3.version))
    except ID3NoHeaderError:
        id3_version = None
    mode = describe_mode(info)
    declared = lame.get("bitrate_field_kbps")
    return {
        "kind": "mp3",
        "mpeg": f"MPEG-{ {1: '1', 2: '2', 25: '2.5'}.get(info.version, '?') } Layer {info.layer}",
        "sample_rate": info.sample_rate,
        "channels": info.channels,
        "channel_mode": info.channel_mode,
        "crc": info.crc_protected,
        "header_kind": info.tag_kind,
        "mode": mode,
        "encoder": lame.get("encoder"),
        "vbr_method": lame.get("vbr_method_name"),
        "v_level": q["v"],
        "q_level": q["q"],
        "preset": lame.get("preset"),
        "lowpass_hz": lame.get("lowpass_hz"),
        "min_bitrate": (declared if mode == "VBR" else None),
        "target_bitrate": (declared if mode in ("ABR", "CBR") else None),
        "min_bitrate_seen": info.min_bitrate_seen,
        "max_bitrate_seen": info.max_bitrate_seen,
        "avg_bitrate": round(info.avg_bitrate, 1),
        "duration": round(info.duration, 3),
        "frames": info.frames,
        "xing_frames": info.xing_frames,
        "bytes": path.stat().st_size,
        "encoder_delay": lame.get("encoder_delay"),
        "encoder_padding": lame.get("encoder_padding"),
        "stereo_mode_lame": lame.get("stereo_mode"),
        "tag_crc_ok": lame.get("tag_crc_ok"),
        "music_crc_ok": lame.get("music_crc_ok"),
        "id3_version": id3_version,
        "warnings": info.warnings,
        "has_lame_tag": bool(lame),
    }


def flac_summary(path: Path) -> dict[str, Any]:
    f = FLAC(path)
    md5 = f.info.md5_signature
    return {
        "kind": "flac",
        "sample_rate": int(f.info.sample_rate),
        "bits": int(f.info.bits_per_sample),
        "channels": int(f.info.channels),
        "total_samples": int(f.info.total_samples),
        "duration": round(float(f.info.length), 3),
        "md5": f"{md5:032x}" if md5 else None,
        "vendor": (f.tags.vendor if f.tags is not None else None),
        "bytes": path.stat().st_size,
    }


def _row(key: str, label: str, ref: Any, ours: Any, severity: str | None = None, unit: str = "") -> dict[str, Any]:
    status = "equal" if ref == ours else "different"
    return {"key": key, "label": label, "ref": ref, "ours": ours, "status": status,
            "severity": severity, "unit": unit}  # fmt: skip


MP3_ROWS: list[tuple[str, str, str | None, str]] = [
    ("mpeg", "Versione / layer", CRITICAL, ""),
    ("sample_rate", "Sample rate", CRITICAL, "Hz"),
    ("channels", "Canali", CRITICAL, ""),
    ("channel_mode", "Modalità stereo", INFO, ""),
    ("crc", "CRC", INFO, ""),
    ("header_kind", "Header", INFO, ""),
    ("mode", "Modalità (CBR/VBR/ABR)", CRITICAL, ""),
    ("encoder", "Encoder", INFO, ""),
    ("vbr_method", "Metodo VBR", INFO, ""),
    ("v_level", "Qualità VBR (-V)", CRITICAL, ""),
    ("q_level", "Qualità algoritmo (-q)", INFO, ""),
    ("preset", "Preset", INFO, ""),
    ("lowpass_hz", "Lowpass", INFO, "Hz"),
    ("min_bitrate", "Bitrate minimo (VBR)", CRITICAL, "kbps"),
    ("target_bitrate", "Bitrate CBR/ABR", CRITICAL, "kbps"),
    ("min_bitrate_seen", "Bitrate minimo osservato", INFO, "kbps"),
    ("max_bitrate_seen", "Bitrate massimo osservato", INFO, "kbps"),
    ("avg_bitrate", "Bitrate medio", INFO, "kbps"),
    ("duration", "Durata", INFO, "s"),
    ("frames", "Frame", INFO, ""),
    ("encoder_delay", "Encoder delay", INFO, "campioni"),
    ("encoder_padding", "Padding", INFO, "campioni"),
    ("bytes", "Dimensione", INFO, "byte"),
    ("id3_version", "Versione ID3", INFO, ""),
]
FLAC_ROWS: list[tuple[str, str, str | None, str]] = [
    ("sample_rate", "Sample rate", CRITICAL, "Hz"),
    ("bits", "Bit per campione", CRITICAL, ""),
    ("channels", "Canali", CRITICAL, ""),
    ("total_samples", "Campioni totali", INFO, ""),
    ("duration", "Durata", INFO, "s"),
    ("md5", "MD5 audio (STREAMINFO)", INFO, ""),
    ("vendor", "Vendor", INFO, ""),
    ("bytes", "Dimensione", INFO, "byte"),
]


def compare_format(ref: dict[str, Any], ours: dict[str, Any]) -> dict[str, Any]:
    spec = MP3_ROWS if ref["kind"] == "mp3" else FLAC_ROWS
    rows = []
    for key, label, sev, unit in spec:
        a, b = ref.get(key), ours.get(key)
        if a is None and b is None:
            continue
        rows.append(_row(key, label, a, b, sev, unit))
    return {"kind": ref["kind"], "rows": rows, "ref": ref, "ours": ours}


def critical_causes(fmt: dict[str, Any]) -> list[str]:
    """Italian causes for the critical format differences (feed the verdict)."""
    causes: list[str] = []
    by = {r["key"]: r for r in fmt["rows"]}

    def diff(k: str) -> bool:
        r = by.get(k)
        return bool(r) and r["status"] == "different"

    if fmt["kind"] == "mp3":
        if diff("mode"):
            causes.append(f"modalità diversa ({by['mode']['ref']} vs {by['mode']['ours']})")
        if diff("v_level"):
            causes.append("qualità VBR diversa")
        if diff("min_bitrate") or diff("target_bitrate"):
            causes.append("bitrate minimo/target diverso")
        if diff("sample_rate"):
            causes.append("sample rate diverso")
        if diff("channels"):
            causes.append("numero di canali diverso")
    else:
        for k, msg in (("sample_rate", "sample rate diverso"), ("bits", "profondità in bit diversa"),
                       ("channels", "numero di canali diverso")):  # fmt: skip
            if diff(k):
                causes.append(msg)
    return causes
