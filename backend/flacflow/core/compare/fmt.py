"""Format comparison: MP3 header/Xing/LAME tag, FLAC STREAMINFO, Ogg Opus header, AAC in MP4."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mutagen.flac import FLAC
from mutagen.id3 import ID3, ID3NoHeaderError
from mutagen.mp4 import MP4, Atoms
from mutagen.oggopus import OggOpus

from ...i18n import Msg
from .mp3info import Mp3Info, derive_quality, describe_mode, parse_mp3

# row severity: "critical" differences change the audio (they feed the verdict); "info" ones do not
CRITICAL, INFO = "critical", "info"
# Opus / AAC: the average audio bitrate stands in for the (unknowable) mode and quality setting;
# two files within this relative distance count as "same bitrate" (DESIGN 12.4-B)
BITRATE_TOLERANCE_PCT = 15.0
LOSSY_KINDS = ("opus", "aac")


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


def _opus_header(path: Path) -> dict[str, Any]:
    """Pre-skip, original input rate and output gain (Q7.8 dB) from the OpusHead packet."""
    import struct

    with open(path, "rb") as fh:
        head = fh.read(512)
    i = head.find(b"OpusHead")
    if i < 0 or len(head) < i + 19:
        return {}
    _v, _ch, pre_skip, rate, gain, _map = struct.unpack("<BBHIhB", head[i + 8 : i + 19])
    return {"pre_skip": pre_skip, "input_rate": rate, "output_gain_db": round(gain / 256, 2)}


def opus_summary(path: Path) -> dict[str, Any]:
    f = OggOpus(path)
    hdr = _opus_header(path)
    return {
        "kind": "opus",
        "codec": "Opus",
        "sample_rate": 48000,  # Opus always decodes at 48 kHz
        "input_rate": hdr.get("input_rate"),
        "channels": int(f.info.channels),
        "avg_bitrate": round(f.info.bitrate / 1000, 1),  # audio pages only: tags and cover excluded
        "duration": round(float(f.info.length), 3),
        "pre_skip": hdr.get("pre_skip"),
        "output_gain_db": hdr.get("output_gain_db"),
        "vendor": getattr(f.tags, "vendor", None),
        "bytes": path.stat().st_size,
    }


def aac_summary(path: Path) -> dict[str, Any]:
    f = MP4(path)
    info = f.info
    duration = float(info.length)
    audio_bytes = 0
    with open(path, "rb") as fh:
        for atom in Atoms(fh).atoms:
            if atom.name == b"mdat":
                audio_bytes = atom.datalength
    kbps = audio_bytes * 8 / duration / 1000 if audio_bytes and duration else info.bitrate / 1000
    return {
        "kind": "aac",
        "codec": info.codec_description or info.codec,
        "sample_rate": int(info.sample_rate),
        "channels": int(info.channels),
        "avg_bitrate": round(kbps, 1),  # mdat only: tags and cover excluded
        "duration": round(duration, 3),
        "bytes": path.stat().st_size,
    }


def alac_summary(path: Path) -> dict[str, Any]:
    f = MP4(path)
    info = f.info
    return {
        "kind": "alac",
        "codec": "ALAC",
        "sample_rate": int(info.sample_rate),
        "bits": int(info.bits_per_sample),
        "channels": int(info.channels),
        "duration": round(float(info.length), 3),
        "bytes": path.stat().st_size,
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


def _row(key: str, label: Any, ref: Any, ours: Any, severity: str | None = None, unit: Any = "") -> dict[str, Any]:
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


OPUS_ROWS: list[tuple[str, str, str | None, str]] = [
    ("codec", "Codec", INFO, ""),
    ("sample_rate", "Sample rate di decodifica", INFO, "Hz"),
    ("input_rate", "Sample rate originale (header)", INFO, "Hz"),
    ("channels", "Canali", CRITICAL, ""),
    ("avg_bitrate", "Bitrate medio dell'audio", CRITICAL, "kbps"),
    ("duration", "Durata", INFO, "s"),
    ("pre_skip", "Pre-skip", INFO, "campioni"),
    ("output_gain_db", "Guadagno nell'header", INFO, "dB"),
    ("vendor", "Encoder", INFO, ""),
    ("bytes", "Dimensione", INFO, "byte"),
]
AAC_ROWS: list[tuple[str, str, str | None, str]] = [
    ("codec", "Codec / profilo", CRITICAL, ""),
    ("sample_rate", "Sample rate", CRITICAL, "Hz"),
    ("channels", "Canali", CRITICAL, ""),
    ("avg_bitrate", "Bitrate medio dell'audio", CRITICAL, "kbps"),
    ("duration", "Durata", INFO, "s"),
    ("bytes", "Dimensione", INFO, "byte"),
]
ALAC_ROWS: list[tuple[str, str, str | None, str]] = [
    ("sample_rate", "Sample rate", CRITICAL, "Hz"),
    ("bits", "Bit per campione", CRITICAL, ""),
    ("channels", "Canali", CRITICAL, ""),
    ("duration", "Durata", INFO, "s"),
    ("bytes", "Dimensione", INFO, "byte"),
]
_SPECS = {"mp3": MP3_ROWS, "flac": FLAC_ROWS, "opus": OPUS_ROWS, "aac": AAC_ROWS, "alac": ALAC_ROWS}


def bitrates_close(a: float, b: float) -> bool:
    return abs(a - b) <= BITRATE_TOLERANCE_PCT / 100 * max(a, b)


def compare_format(ref: dict[str, Any], ours: dict[str, Any]) -> dict[str, Any]:
    spec = _SPECS[ref["kind"]]
    rows = []
    for key, _label, sev, unit in spec:
        a, b = ref.get(key), ours.get(key)
        if a is None and b is None:
            continue
        unit = Msg("cmp.unit_samples") if unit == "campioni" else Msg("cmp.unit_bytes") if unit == "byte" else unit
        row = _row(key, Msg(f"cmp.row.{ref['kind']}.{key}"), a, b, sev, unit)
        if key == "avg_bitrate" and ref["kind"] in LOSSY_KINDS and a and b and bitrates_close(a, b):
            row["status"] = "equal"  # within the bitrate tolerance
        rows.append(row)
    return {"kind": ref["kind"], "rows": rows, "ref": ref, "ours": ours}


def critical_causes(fmt: dict[str, Any]) -> list[Any]:
    """Causes for the critical format differences (feed the verdict)."""
    causes: list[Any] = []
    by = {r["key"]: r for r in fmt["rows"]}

    def diff(k: str) -> bool:
        r = by.get(k)
        return bool(r) and r["status"] == "different"

    if fmt["kind"] == "mp3":
        if diff("mode"):
            causes.append(Msg("cmp.cause_mode", ref=by["mode"]["ref"], ours=by["mode"]["ours"]))
        if diff("v_level"):
            causes.append(Msg("cmp.cause_vbr_quality"))
        if diff("min_bitrate") or diff("target_bitrate"):
            causes.append(Msg("cmp.cause_bitrate_min"))
        if diff("sample_rate"):
            causes.append(Msg("cmp.cause_sample_rate"))
        if diff("channels"):
            causes.append(Msg("cmp.cause_channels"))
    elif fmt["kind"] in LOSSY_KINDS:
        if fmt["kind"] == "aac" and diff("codec"):
            causes.append(Msg("cmp.cause_aac_profile", ref=by["codec"]["ref"], ours=by["codec"]["ours"]))
        if diff("sample_rate") and fmt["kind"] == "aac":
            causes.append(Msg("cmp.cause_sample_rate"))
        if diff("channels"):
            causes.append(Msg("cmp.cause_channels"))
        if diff("avg_bitrate"):
            r = by["avg_bitrate"]
            causes.append(Msg("cmp.cause_avg_bitrate", ref=f"{r['ref']:g}", ours=f"{r['ours']:g}", tol=f"{BITRATE_TOLERANCE_PCT:g}"))
    else:
        for k, code in (("sample_rate", "cmp.cause_sample_rate"), ("bits", "cmp.cause_bits"),
                        ("channels", "cmp.cause_channels")):  # fmt: skip
            if diff(k):
                causes.append(Msg(code))
    return causes
