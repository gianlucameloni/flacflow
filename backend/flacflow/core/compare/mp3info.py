"""Small MP3 parser: first frame header, Xing/Info header, LAME tag, frame statistics.

LAME tag layout (after the 'Xing'/'Info' block: id 4, flags 4, then the optional frames 4, bytes 4,
TOC 100, quality 4)::

    9  encoder version string ("LAME3.100")
    1  info tag revision (high nibble) | VBR method (low nibble)
    1  lowpass / 100 Hz
    4  peak signal amplitude (float32, 0 = not set)
    2  radio replay gain      2  audiophile replay gain
    1  encoding flags (high nibble) | ATH type (low nibble)
    1  ABR bitrate (ABR/CBR) or minimum bitrate (VBR); 255 = 255 kbps or more
    3  encoder delay (12 bit) | padding (12 bit)
    1  misc: noise shaping (bits 0-1), stereo mode (2-4), unwise settings (5), source rate (6-7)
    1  MP3 gain (signed, 1.5 dB steps)
    2  surround (bits 11-13) | preset (bits 0-10)
    4  music length (bytes, from the info frame to the end of the audio, tags excluded)
    2  music CRC16     2  tag CRC16 (of the first 190 bytes of the info frame)

The preset field of LAME >= 3.9x stores ``-V n`` as ``500 - 10 n`` (410..500); the Xing "quality"
field is ``100 - 10 V - q`` (q = algorithm quality, ``-q``).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

BITRATES = {
    (1, 1): [0, 32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448],
    (1, 2): [0, 32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384],
    (1, 3): [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320],
    (2, 1): [0, 32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256],
    (2, 2): [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160],
    (2, 3): [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160],
}
SAMPLE_RATES = {1: [44100, 48000, 32000], 2: [22050, 24000, 16000], 25: [11025, 12000, 8000]}
CHANNEL_MODES = ["stereo", "joint stereo", "dual channel", "mono"]
VBR_METHODS = {
    0: "sconosciuto", 1: "CBR", 2: "ABR", 3: "VBR (vecchio, rh)", 4: "VBR (nuovo, mtrh)",
    5: "VBR (mt)", 6: "VBR (mtrh, 4)", 8: "CBR (2 passate)", 9: "ABR (2 passate)",
}  # fmt: skip
LAME_STEREO_MODES = ["mono", "stereo", "dual", "joint", "force", "auto", "intensity", "undefined"]
SOURCE_RATES = ["≤ 32 kHz", "44,1 kHz", "48 kHz", "> 48 kHz"]
PRESETS = {
    1000: "r3mix", 1001: "standard", 1002: "extreme", 1003: "insane",
    1004: "standard (fast)", 1005: "extreme (fast)", 1006: "medium", 1007: "medium (fast)",
}  # fmt: skip


def crc16(data: bytes, crc: int = 0) -> int:
    """CRC-16 as LAME computes it (poly 0x8005, reflected, init 0)."""
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


@dataclass
class FrameHeader:
    version: int  # 1, 2, 25 (MPEG 1, 2, 2.5)
    layer: int
    crc_protected: bool
    bitrate: int  # kbps
    sample_rate: int
    padding: int
    channel_mode: int  # index of CHANNEL_MODES
    length: int  # bytes
    samples: int  # per frame

    @property
    def channels(self) -> int:
        return 1 if self.channel_mode == 3 else 2


def parse_header(b: bytes) -> FrameHeader | None:
    if len(b) < 4:
        return None
    h = struct.unpack(">I", b[:4])[0]
    if (h >> 21) != 0x7FF:
        return None
    vbits, lbits = (h >> 19) & 3, (h >> 17) & 3
    if vbits == 1 or lbits == 0:
        return None
    version = {3: 1, 2: 2, 0: 25}[vbits]
    layer = 4 - lbits
    bi, si = (h >> 12) & 15, (h >> 10) & 3
    if bi in (0, 15) or si == 3:
        return None
    key = (1 if version == 1 else 2, layer)
    br = BITRATES[key][bi]
    sr = SAMPLE_RATES[version][si]
    pad = (h >> 9) & 1
    if layer == 1:
        length, samples = (12 * br * 1000 // sr + pad) * 4, 384
    elif layer == 2:
        length, samples = 144 * br * 1000 // sr + pad, 1152
    else:
        samples = 1152 if version == 1 else 576
        length = (samples // 8) * br * 1000 // sr + pad
    return FrameHeader(version, layer, not (h >> 16) & 1, br, sr, pad, (h >> 6) & 3, length, samples)


def _skip_id3v2(data: bytes) -> int:
    if data[:3] == b"ID3" and len(data) >= 10:
        size = (data[6] << 21) | (data[7] << 14) | (data[8] << 7) | data[9]
        return 10 + size + (10 if data[5] & 0x10 else 0)
    return 0


def _find_first_frame(data: bytes, start: int) -> int | None:
    """First offset with two consecutive valid frame headers (or one, at the end)."""
    limit = min(len(data) - 4, start + 64 * 1024)
    pos = start
    while pos <= limit:
        i = data.find(b"\xff", pos, limit + 1)
        if i < 0:
            return None
        h = parse_header(data[i : i + 4])
        if h is not None and h.layer == 3:
            nxt = i + h.length
            h2 = parse_header(data[nxt : nxt + 4])
            if (h2 is not None and h2.layer == 3 and h2.sample_rate == h.sample_rate) or nxt >= len(data) - 200:
                return i
        pos = i + 1
    return None


@dataclass
class Mp3Info:
    version: int = 0
    layer: int = 0
    sample_rate: int = 0
    channels: int = 0
    channel_mode: str = ""
    crc_protected: bool = False
    tag_kind: str | None = None  # "Xing" | "Info" | None
    is_vbr: bool = False  # by the header kind (Xing = VBR/ABR, Info = CBR) or by the bitrates seen
    xing_frames: int | None = None
    xing_bytes: int | None = None
    xing_quality: int | None = None
    lame: dict[str, Any] | None = None
    frames: int = 0  # audio frames found by scanning (the info frame excluded)
    audio_bytes: int = 0
    first_frame_offset: int = 0
    min_bitrate_seen: int = 0
    max_bitrate_seen: int = 0
    avg_bitrate: float = 0.0  # kbps, from bytes and frame count
    duration: float = 0.0  # seconds (frames x samples / rate)
    id3v2_size: int = 0
    warnings: list[str] = field(default_factory=list)


def _lame_block(b: bytes, frame: bytes) -> dict[str, Any] | None:
    # ``frame``: bytes from the frame start up to (not including) the tag CRC field
    if len(b) < 36 or not (b[:4] in (b"LAME", b"Lavf", b"Lavc", b"GOGO") or b[:1].isalpha()):
        return None
    enc = b[:9].decode("latin-1").rstrip("\x00 ")
    rev, method = b[9] >> 4, b[9] & 15
    lowpass = b[10] * 100
    peak = struct.unpack(">f", b[11:15])[0]

    def rg(v: int) -> dict[str, Any] | None:
        name, orig = (v >> 13) & 7, (v >> 10) & 7
        if name == 0:
            return None
        val = (v & 0x1FF) / 10 * (-1 if v & 0x200 else 1)
        return {"name": {1: "radio", 2: "audiophile"}.get(name, str(name)), "originator": orig, "db": val}

    flags, ath = b[19] >> 4, b[19] & 15
    br_byte = b[20]
    delay = (b[21] << 4) | (b[22] >> 4)
    padding = ((b[22] & 15) << 8) | b[23]
    misc = b[24]
    mp3gain = b[25] - 256 if b[25] > 127 else b[25]
    sp = struct.unpack(">H", b[26:28])[0]
    preset_id, surround = sp & 0x7FF, (sp >> 11) & 7
    music_len = struct.unpack(">I", b[28:32])[0]
    music_crc = struct.unpack(">H", b[32:34])[0]
    tag_crc = struct.unpack(">H", b[34:36])[0]
    out: dict[str, Any] = {
        "encoder": enc,
        "info_tag_revision": rev,
        "vbr_method": method,
        "vbr_method_name": VBR_METHODS.get(method, f"metodo {method}"),
        "lowpass_hz": lowpass,
        "peak_amplitude": round(peak, 6) if peak == peak else None,
        "radio_gain": rg(struct.unpack(">H", b[15:17])[0]),
        "audiophile_gain": rg(struct.unpack(">H", b[17:19])[0]),
        "encoding_flags": flags,
        "ath_type": ath,
        "bitrate_byte": br_byte,
        "bitrate_field_kbps": br_byte,  # ABR: target; CBR: bitrate; VBR: minimum (255 = >= 255)
        "encoder_delay": delay,
        "encoder_padding": padding,
        "noise_shaping": misc & 3,
        "stereo_mode": LAME_STEREO_MODES[(misc >> 2) & 7],
        "unwise_settings": bool(misc & 0x20),
        "source_rate": SOURCE_RATES[(misc >> 6) & 3],
        "mp3_gain": mp3gain,
        "surround": surround,
        "preset_id": preset_id,
        "music_length": music_len,
        "music_crc": music_crc,
        "tag_crc": tag_crc,
        "tag_crc_ok": crc16(frame) == tag_crc if len(frame) >= 34 else None,
    }
    out["preset"] = _preset_name(preset_id, method)
    return out


def _preset_name(pid: int, method: int) -> str | None:
    """Label by the VBR method: ``CBR 320`` / ``ABR 192`` / ``V2`` or a named VBR preset."""
    if method in (1, 8):
        return f"CBR {pid}" if 8 <= pid <= 320 else None
    if method in (2, 9):
        return f"ABR {pid}" if 8 <= pid <= 320 else None
    if 410 <= pid <= 500 and pid % 10 == 0:
        return f"V{(500 - pid) // 10}"
    if pid in PRESETS:
        return PRESETS[pid]
    return None


def derive_quality(info: Mp3Info) -> dict[str, Any]:
    """``-V`` level and algorithm quality ``-q`` when the tags allow to tell."""
    out: dict[str, Any] = {"v": None, "q": None, "source": None}
    lame = info.lame
    if lame and lame["vbr_method"] in (3, 4, 5, 6):
        pid = lame["preset_id"]
        if 410 <= pid <= 500 and pid % 10 == 0:
            out.update(v=(500 - pid) // 10, source="preset")
    if info.xing_quality is not None and lame and lame["vbr_method"] in (3, 4, 5, 6):
        diff = 100 - info.xing_quality
        if 0 <= diff <= 99:
            out["q"] = diff % 10
            if out["v"] is None:
                out.update(v=diff // 10, source="quality")
    return out


def parse_mp3(path: Path) -> Mp3Info:
    data = path.read_bytes()
    info = Mp3Info(id3v2_size=_skip_id3v2(data))
    end = len(data)
    if end >= 128 and data[end - 128 : end - 125] == b"TAG":
        end -= 128
    if data[end - 32 : end - 24] == b"APETAGEX":  # APEv2 footer (without ID3v1 before it)
        size = struct.unpack("<I", data[end - 20 : end - 16])[0]
        end = max(0, end - size)
    start = _find_first_frame(data[:end], info.id3v2_size)
    if start is None:
        info.warnings.append("nessun frame MP3 trovato")
        return info
    h = parse_header(data[start : start + 4])
    assert h is not None
    info.first_frame_offset = start
    info.version, info.layer = h.version, h.layer
    info.sample_rate, info.channel_mode, info.channels = h.sample_rate, CHANNEL_MODES[h.channel_mode], h.channels
    # Xing / Info header
    side = (17 if h.channels == 1 else 32) if h.version == 1 else (9 if h.channels == 1 else 17)
    xp = start + 4 + side
    if h.crc_protected and data[xp : xp + 4] not in (b"Xing", b"Info"):
        xp += 2  # LAME itself writes the header at the unshifted position
    music_start = start
    if data[xp : xp + 4] in (b"Xing", b"Info"):
        info.tag_kind = data[xp : xp + 4].decode()
        flags = struct.unpack(">I", data[xp + 4 : xp + 8])[0]
        pos = xp + 8
        if flags & 1:
            info.xing_frames = struct.unpack(">I", data[pos : pos + 4])[0]
            pos += 4
        if flags & 2:
            info.xing_bytes = struct.unpack(">I", data[pos : pos + 4])[0]
            pos += 4
        if flags & 4:
            pos += 100
        if flags & 8:
            info.xing_quality = struct.unpack(">I", data[pos : pos + 4])[0]
            pos += 4
        info.lame = _lame_block(data[pos : pos + 36], data[start : pos + 34])
        music_start = start + h.length
    # frame scan
    pos, n, total, rates = music_start, 0, 0, []
    first_audio: FrameHeader | None = None
    last_end = music_start
    while pos + 4 <= end:
        fh = parse_header(data[pos : pos + 4])
        if fh is None or fh.layer != 3 or fh.sample_rate != h.sample_rate:
            break
        if pos + fh.length > end:
            info.warnings.append("ultimo frame troncato")
            break
        if first_audio is None:
            first_audio = fh
        n += 1
        total += fh.length
        rates.append(fh.bitrate)
        pos += fh.length
        last_end = pos
    if pos < end and n:
        info.warnings.append(f"{end - pos} byte non riconosciuti dopo l'ultimo frame")
    info.frames, info.audio_bytes = n, total
    info.crc_protected = first_audio.crc_protected if first_audio else h.crc_protected
    if rates:
        info.min_bitrate_seen, info.max_bitrate_seen = min(rates), max(rates)
        info.duration = n * h.samples / h.sample_rate
        info.avg_bitrate = total * 8 / info.duration / 1000 if info.duration else 0.0
    info.is_vbr = info.tag_kind == "Xing" or len(set(rates)) > 1
    if info.lame is not None:
        info.lame["music_length_ok"] = info.lame["music_length"] == last_end - start
        info.lame["music_crc_ok"] = crc16(data[music_start:last_end]) == info.lame["music_crc"]
    return info


def describe_mode(info: Mp3Info) -> str:
    """CBR / VBR / ABR (from the LAME tag when present, else Xing/Info and the frame bitrates)."""
    if info.lame:
        m = info.lame["vbr_method"]
        if m in (1, 8):
            return "CBR"
        if m in (2, 9):
            return "ABR"
        if m in (3, 4, 5, 6):
            return "VBR"
    if info.tag_kind == "Xing":
        return "VBR"
    return "CBR" if info.min_bitrate_seen == info.max_bitrate_seen else "VBR"
