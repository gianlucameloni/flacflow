"""Post-export verification (DESIGN 12.4-A): re-read the file just written and check it.

FLAC
    * ``flac -t`` on the output (skipped for a *forced* track: its source is known to be corrupt);
    * audio identity: STREAMINFO MD5 equal to the source's (or, for a source whose zero MD5 the export
      filled in, equal to the MD5 it computed); when the source MD5 is all zero and was not filled
      (or the track is forced) the PCM decoded from source and output must hash the same;
    * Vorbis comments and pictures re-read from the file equal what was meant to be written.

ALAC (DESIGN 17.8)
    * without limits the decoded PCM (32 bit little endian, any depth) of the output must hash like
      the decoded PCM of the source; with a limit that applies: a clean decode, rate / depth /
      channels as decided and the duration within ``DURATION_TOLERANCE_S``; tags and cover as AAC;

FLAC ridotto (DESIGN 14.8)
    * within the limits: as FLAC; re-encoded: ``flac -t``, STREAMINFO rate / depth / channels,
      duration within ``DURATION_TOLERANCE_S``, tags and pictures;

MP3
    * a full decode with ffmpeg (``-v error``) must produce no error output;
    * decoded duration within ``DURATION_TOLERANCE_S`` + ``DURATION_TOLERANCE_FRAMES`` MP3 frames
      of the source duration (encoder delay/padding, resampling rounding);
    * ID3 version equals the profile's, an ID3v1 tag is present iff the profile asks for it, the
      set of frames and their values equal ``build_id3`` of the overlay tags, and an APIC frame is
      present iff a cover was expected.

Every check raises nothing: the result is ``(ok, message)``.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any

from mutagen.flac import FLAC
from mutagen.id3 import ID3, ID3NoHeaderError
from mutagen.mp3 import MP3

from ...i18n import LocalizedError, Msg, error_msg, join
from .. import tags as T
from ..media_input import LOCAL_AUDIO
from . import diagnostics
from .flac_lite import LiteDecision
from .flac_writer import PictureSpec, prepare_pictures
from .id3 import build_id3
from .images import CoverOptions, PreparedImage, mp4_cover
from .mp3_encoder import ProcessRegistry

DURATION_TOLERANCE_S = 0.1
DURATION_TOLERANCE_FRAMES = 2  # MPEG-1 layer III frame = 1152 samples
FRAME_SAMPLES = 1152


class VerifyCancelled(Exception):
    pass


class VerifyError(LocalizedError):
    """Raised internally with a user-facing message."""


def _run(
    cmd: list[str],
    registry: ProcessRegistry | None,
    cancel: threading.Event | None,
    *,
    hash_stdout: bool = False,
) -> tuple[int, str, str, int]:
    """``(returncode, stderr, sha256 hex of stdout, stdout bytes)``; stdout is streamed."""
    if shutil.which(cmd[0]) is None:
        raise VerifyError(Msg("encode.tool_missing", tool=cmd[0]))
    proc = subprocess.Popen(
        cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    # Direct checks (for example during cleanup) also need a watchdog.
    registry = registry or ProcessRegistry()
    registry.add(proc, cancel)
    h = hashlib.sha256()
    n = 0
    err_chunks: list[bytes] = []
    # drain stderr in a thread: a full pipe would otherwise stall the process
    t = threading.Thread(target=lambda: err_chunks.append(proc.stderr.read()), daemon=True)  # type: ignore[union-attr]
    t.start()
    try:
        assert proc.stdout is not None
        while chunk := proc.stdout.read(1 << 20):
            if hash_stdout:
                h.update(chunk)
            n += len(chunk)
        proc.wait()
        t.join()
    finally:
        registry.remove(proc)
    if cancel is not None and cancel.is_set():
        raise VerifyCancelled
    return proc.returncode, b"".join(err_chunks).decode(errors="replace").strip(), h.hexdigest(), n


def _pcm_hash(
    path: Path, registry: ProcessRegistry | None, cancel: threading.Event | None, through: bool
) -> str:
    cmd = ["flac", "--decode", "--stdout", "--silent"]
    if through:
        cmd.append("--decode-through-errors")
    rc, err, digest, _ = _run([*cmd, "--", str(path)], registry, cancel, hash_stdout=True)
    if rc != 0 and not through:
        raise VerifyError(Msg("verify.decode_failed", name=path.name, error=err[-200:]))
    return digest


def _md5(path: Path) -> int:
    return int(FLAC(path).info.md5_signature or 0)


def _tag_pairs(tags: T.Tags) -> list[tuple[str, str]]:
    return sorted((k.upper(), v) for k, vs in T.writable(tags).items() for v in vs)


def verify_flac(
    src: Path,
    dest: Path,
    tags: T.Tags,
    pictures: list[PictureSpec],
    cover: CoverOptions,
    *,
    forced: bool = False,
    registry: ProcessRegistry | None = None,
    cancel: threading.Event | None = None,
    filled_md5: int = 0,
) -> tuple[bool, str | None]:
    """``filled_md5``: the MD5 computed by the export for a source that had none (checked here as if
    the source had carried it: ``flac -t`` also decodes the output against its own MD5)."""
    try:
        if not forced:
            rc, err, _, _ = _run(["flac", "--test", "--silent", "--", str(dest)], registry, cancel)
            if rc != 0:
                return False, Msg("verify.flac_t", error=err[-250:] or rc)
        src_md5, dst_md5 = _md5(src), _md5(dest)
        if filled_md5 and not forced:
            if not dst_md5 or dst_md5 != filled_md5:
                return False, Msg("verify.md5_differs")
        elif src_md5 and not forced:
            if dst_md5 != src_md5:
                return False, Msg("verify.md5_differs")
        else:
            if _pcm_hash(src, registry, cancel, forced) != _pcm_hash(dest, registry, cancel, forced):
                return False, Msg("verify.audio_differs")
        return _verify_flac_meta(dest, tags, pictures, cover)
    except VerifyCancelled:
        raise
    except VerifyError as exc:
        return False, error_msg(exc)
    except Exception as exc:  # noqa: BLE001
        diagnostics.report(exc)
        return False, Msg("verify.failed", type=type(exc).__name__, error=str(exc))


def _verify_flac_meta(
    dest: Path, tags: T.Tags, pictures: list[PictureSpec], cover: CoverOptions
) -> tuple[bool, str | None]:
    """Vorbis comments and pictures re-read from ``dest`` equal what was meant to be written."""
    f = FLAC(dest)
    got = _tag_pairs(
        T.merge_duplicate_keys([(str(k), str(v)) for k, v in (f.tags or [])])
    )
    want = _tag_pairs(tags)
    if got != want:
        return False, _tag_diff(want, got)
    expected = prepare_pictures(pictures, cover)
    if len(f.pictures) != len(expected):
        return False, Msg("verify.pictures_count", expected=len(expected), found=len(f.pictures))
    for i, (pic, (spec, prep)) in enumerate(zip(f.pictures, expected, strict=True), 1):
        if (
            bytes(pic.data) != prep.data
            or int(pic.type) != spec.pic_type
            or (pic.desc or "") != spec.description
        ):
            return False, Msg("verify.picture_differs", i=i)
    return True, None


def verify_flac_lite(
    src: Path,
    dest: Path,
    tags: T.Tags,
    pictures: list[PictureSpec],
    cover: CoverOptions,
    decision: LiteDecision,
    src_duration: float,
    src_channels: int,
    *,
    forced: bool = False,
    registry: ProcessRegistry | None = None,
    cancel: threading.Event | None = None,
    filled_md5: int = 0,
) -> tuple[bool, str | None]:
    """FLAC ridotto (DESIGN 14.8). A file within the limits is a plain FLAC copy: the FLAC checks
    apply (``flac -t``, audio MD5 equal to the source). A re-encoded one gets ``flac -t`` (always:
    the output was just produced), the format of STREAMINFO (rate, depth, channels, MD5 present),
    a duration within tolerance of the source, then tags and pictures."""
    if not decision.convert:
        return verify_flac(src, dest, tags, pictures, cover, forced=forced, registry=registry, cancel=cancel,
                           filled_md5=filled_md5)
    try:
        rc, err, _, _ = _run(["flac", "--test", "--silent", "--", str(dest)], registry, cancel)
        if rc != 0:
            return False, Msg("verify.flac_t", error=err[-250:] or rc)
        info = FLAC(dest).info
        if int(info.sample_rate) != decision.rate:
            return False, Msg("verify.rate", got=info.sample_rate, want=decision.rate)
        if int(info.bits_per_sample) != decision.depth:
            return False, Msg("verify.depth", got=info.bits_per_sample, want=decision.depth)
        if src_channels and int(info.channels) != src_channels:
            return False, Msg("verify.channels", got=info.channels, want=src_channels)
        if not int(info.md5_signature or 0):
            return False, Msg("verify.md5_missing")
        if abs(float(info.length) - src_duration) > DURATION_TOLERANCE_S:
            return False, Msg("verify.duration", got=f"{info.length:.2f}", src=f"{src_duration:.2f}")
        return _verify_flac_meta(dest, tags, pictures, cover)
    except VerifyCancelled:
        raise
    except VerifyError as exc:
        return False, error_msg(exc)
    except Exception as exc:  # noqa: BLE001
        diagnostics.report(exc)
        return False, Msg("verify.failed", type=type(exc).__name__, error=str(exc))


def _tag_diff(want: list[tuple[str, str]], got: list[tuple[str, str]]) -> Msg:
    missing = [k for k in want if k not in got]
    extra = [k for k in got if k not in want]
    parts = []
    if missing:
        parts.append(Msg("verify.missing", items=", ".join(k for k, _ in missing[:5])))
    if extra:
        parts.append(Msg("verify.extra", items=", ".join(k for k, _ in extra[:5])))
    return Msg("verify.tags_differ", details=join(parts or [Msg("verify.different_values")]))


# ------------------------------------------------------------------ MP3


def _frame_value(frame) -> list[str]:  # noqa: ANN001
    text = getattr(frame, "text", None)
    if text is None:
        return [repr(getattr(frame, "data", b""))]
    if isinstance(text, str):
        return [text]
    return [str(x) for x in text]


def verify_mp3(
    src_duration: float,
    dest: Path,
    tags: T.Tags,
    cover: PreparedImage | None,
    id3_version: str,
    id3v1: bool,
    *,
    registry: ProcessRegistry | None = None,
    cancel: threading.Event | None = None,
) -> tuple[bool, str | None]:
    try:
        info = MP3(dest).info
        sr, ch = int(info.sample_rate), int(info.channels)
        # full decode: any decoder complaint is a failure; the decoded length gives the duration
        rc, err, _, nbytes = _run(
            ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", *LOCAL_AUDIO, "-i", str(dest),
             "-vn", "-f", "s16le", "-acodec", "pcm_s16le", "-"],
            registry, cancel,
        )
        if rc != 0 or err:
            return False, Msg("verify.mp3_decode_errors", error=err[-250:] or rc)
        decoded = nbytes / (2 * max(1, ch) * sr)
        tol = DURATION_TOLERANCE_S + DURATION_TOLERANCE_FRAMES * FRAME_SAMPLES / sr
        if abs(decoded - src_duration) > tol:
            return False, Msg("verify.duration_tol", got=f"{decoded:.2f}", src=f"{src_duration:.2f}", tol=f"{tol:.2f}")
        return _verify_id3(dest, tags, cover, id3_version, id3v1)
    except VerifyCancelled:
        raise
    except VerifyError as exc:
        return False, error_msg(exc)
    except Exception as exc:  # noqa: BLE001
        diagnostics.report(exc)
        return False, Msg("verify.failed", type=type(exc).__name__, error=str(exc))


def _verify_id3(
    dest: Path, tags: T.Tags, cover: PreparedImage | None, version: str, v1: bool
) -> tuple[bool, str | None]:
    try:
        # v2.3 read as written (TYER/TDAT, TORY): mutagen would otherwise translate them to v2.4
        got = ID3(dest, translate=version != "2.3")
    except ID3NoHeaderError:
        return False, Msg("verify.id3_missing")
    want_ver = (2, 3, 0) if version == "2.3" else (2, 4, 0)
    if tuple(got.version) != want_ver:
        return False, Msg("verify.id3_version", got=".".join(map(str, got.version)), want=version)
    with open(dest, "rb") as fh:
        fh.seek(-128, 2)
        has_v1 = fh.read(3) == b"TAG"
    if has_v1 != v1:
        return False, Msg("verify.id3v1_unwanted" if has_v1 else "verify.id3v1_missing")
    expected = build_id3(tags, cover, version)
    missing = [k for k in expected if k not in got]
    extra = [k for k in got if k not in expected]
    if missing or extra:
        bits = []
        if missing:
            bits.append(Msg("verify.missing", items=", ".join(missing[:6])))
        if extra:
            bits.append(Msg("verify.unexpected", items=", ".join(extra[:6])))
        return False, Msg("verify.id3_frames", details=join(bits))
    for key, frame in expected.items():
        if key.startswith("APIC"):
            a = got[key]
            if a.data != frame.data or a.mime != frame.mime:
                return False, Msg("verify.id3_cover_differs")
        elif _frame_value(frame) != _frame_value(got[key]):
            return False, Msg("verify.id3_frame_value", key=key)
    if (cover is None) != (not any(k.startswith("APIC") for k in got)):
        return False, Msg("verify.id3_cover_unexpected")
    return True, None


# ------------------------------------------------------------------ Opus / AAC (DESIGN 13.11)

LOSSY_TOLERANCE_S = 0.15  # encoder delay/padding, pre-skip and frame rounding
_DECODE_RATE = 48000


def verify_lossy(
    src_duration: float,
    dest: Path,
    tags: T.Tags,
    cover: PreparedImage | None,
    codec: str,
    *,
    registry: ProcessRegistry | None = None,
    cancel: threading.Event | None = None,
) -> tuple[bool, str | None]:
    """Opus / AAC: a full decode without complaints, the decoded duration within tolerance of the
    source, the tags and the cover read back equal to what was meant to be written."""
    from mutagen.mp4 import MP4
    from mutagen.oggopus import OggOpus

    try:
        audio = OggOpus(dest) if codec == "opus" else MP4(dest)
        ch = max(1, int(audio.info.channels))
        rc, err, _, nbytes = _run(
            ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", *LOCAL_AUDIO, "-i", str(dest),
             "-vn", "-ar", str(_DECODE_RATE), "-ac", str(ch), "-f", "s16le", "-acodec", "pcm_s16le", "-"],
            registry, cancel,
        )
        label = "Opus" if codec == "opus" else "AAC"
        if rc != 0 or err:
            return False, Msg("verify.lossy_decode_errors", label=label, error=err[-250:] or rc)
        decoded = nbytes / (2 * ch * _DECODE_RATE)
        if abs(decoded - src_duration) > LOSSY_TOLERANCE_S:
            return False, Msg("verify.duration_tol", got=f"{decoded:.2f}", src=f"{src_duration:.2f}", tol=f"{LOSSY_TOLERANCE_S:.2f}")
        if codec == "opus":
            return _verify_opus_meta(audio, tags, cover)
        return _verify_mp4_meta(audio, tags, cover)
    except VerifyCancelled:
        raise
    except VerifyError as exc:
        return False, error_msg(exc)
    except Exception as exc:  # noqa: BLE001
        diagnostics.report(exc)
        return False, Msg("verify.failed", type=type(exc).__name__, error=str(exc))


def _verify_opus_meta(audio: Any, tags: T.Tags, cover: PreparedImage | None) -> tuple[bool, str | None]:
    """Vorbis comments and ``METADATA_BLOCK_PICTURE`` re-read from an Opus file equal what was meant to be written."""
    from .lossy_encoder import picture_block

    pairs = [(str(k), str(v)) for k, v in (audio.tags or [])]
    want_pic = [picture_block(cover)] if cover is not None else []
    got_pic = [v for k, v in pairs if k.upper() == "METADATA_BLOCK_PICTURE"]
    got = _tag_pairs(T.merge_duplicate_keys([(k, v) for k, v in pairs if k.upper() != "METADATA_BLOCK_PICTURE"]))
    want = _tag_pairs(tags)
    if got != want:
        return False, _tag_diff(want, got)
    if got_pic != want_pic:
        return False, Msg("verify.cover_differs" if got_pic else "verify.cover_missing")
    return True, None


def _verify_mp4_meta(audio: Any, tags: T.Tags, cover: PreparedImage | None) -> tuple[bool, str | None]:
    """MP4 atoms and ``covr`` re-read from the file equal what was meant to be written (AAC, ALAC)."""
    from .lossy_encoder import build_mp4_atoms, normalize_atoms

    atoms = normalize_atoms(audio.tags or {})
    expected = normalize_atoms(build_mp4_atoms(tags))
    if atoms != expected:
        missing = sorted(k for k in expected if k not in atoms)
        extra = sorted(k for k in atoms if k not in expected)
        diff = sorted(k for k in expected if k in atoms and atoms[k] != expected[k])
        bits = []
        if missing:
            bits.append(Msg("verify.missing", items=", ".join(missing[:6])))
        if extra:
            bits.append(Msg("verify.unexpected", items=", ".join(extra[:6])))
        if diff:
            bits.append(Msg("verify.values_differ", items=", ".join(diff[:6])))
        return False, Msg("verify.mp4_tags", details=join(bits))
    covr = (audio.tags or {}).get("covr") or []
    if cover is None and covr:
        return False, Msg("verify.cover_unexpected")
    if cover is not None and (len(covr) != 1 or bytes(covr[0]) != mp4_cover(cover).data):
        return False, Msg("verify.cover_differs" if covr else "verify.cover_missing")
    return True, None


# ------------------------------------------------------------------ ALAC (DESIGN 17.8)

_PCM_DECODE = ["-vn", "-sn", "-dn", "-map", "0:a:0", "-f", "s32le", "-acodec", "pcm_s32le", "-"]


def _decoded_pcm_hash(
    path: Path, registry: ProcessRegistry | None, cancel: threading.Event | None, lenient: bool = False
) -> tuple[str, int]:
    """sha256 and size of the PCM ffmpeg decodes from ``path`` as 32-bit samples: the same bytes for
    FLAC and ALAC of the same audio, whatever the depth (samples are left-aligned). ``lenient`` (a
    source known to be corrupt) accepts decoder complaints."""
    rc, err, digest, n = _run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", *LOCAL_AUDIO, "-i", str(path), *_PCM_DECODE],
        registry, cancel, hash_stdout=True,
    )
    if (rc != 0 or err) and not lenient:
        raise VerifyError(Msg("verify.decode_failed", name=path.name, error=err[-200:] or rc))
    return digest, n


def verify_alac(
    src: Path,
    dest: Path,
    tags: T.Tags,
    cover: PreparedImage | None,
    decision: LiteDecision,
    src_duration: float,
    src_channels: int,
    *,
    forced: bool = False,
    registry: ProcessRegistry | None = None,
    cancel: threading.Event | None = None,
) -> tuple[bool, str | None]:
    """ALAC (DESIGN 17.8). Within the limits (the normal case) the decoded PCM of the output must
    equal the decoded PCM of the source; a track that a limit reduced gets the format checks
    (rate, depth, channels, duration) instead. Then the MP4 tags and the cover."""
    from mutagen.mp4 import MP4

    try:
        audio = MP4(dest)
        info = audio.info
        if not str(info.codec or "").lower().startswith("alac"):
            return False, Msg("verify.not_alac", codec=info.codec or "?")
        if decision.convert:
            got, _ = _decoded_pcm_hash(dest, registry, cancel)
            if int(info.sample_rate) != decision.rate:
                return False, Msg("verify.rate", got=info.sample_rate, want=decision.rate)
            if int(info.bits_per_sample) != decision.depth:
                return False, Msg("verify.depth", got=info.bits_per_sample, want=decision.depth)
            if src_channels and int(info.channels) != src_channels:
                return False, Msg("verify.channels", got=info.channels, want=src_channels)
            if abs(float(info.length) - src_duration) > DURATION_TOLERANCE_S:
                return False, Msg("verify.duration", got=f"{info.length:.2f}", src=f"{src_duration:.2f}")
        else:
            want, _ = _decoded_pcm_hash(src, registry, cancel, lenient=forced)
            got, _ = _decoded_pcm_hash(dest, registry, cancel)
            if got != want:
                return False, Msg("verify.audio_differs")
        return _verify_mp4_meta(audio, tags, cover)
    except VerifyCancelled:
        raise
    except VerifyError as exc:
        return False, error_msg(exc)
    except Exception as exc:  # noqa: BLE001
        diagnostics.report(exc)
        return False, Msg("verify.failed", type=type(exc).__name__, error=str(exc))


# ------------------------------------------------------------------ lossy source copied as it is (DESIGN 18.15)


def verify_lossy_copy(
    src: Path,
    dest: Path,
    tags: T.Tags,
    cover: PreparedImage | None,
    codec: str,
    *,
    id3_version: str = "2.4",
    id3v1: bool = False,
    registry: ProcessRegistry | None = None,
    cancel: threading.Event | None = None,
) -> tuple[bool, str | None]:
    """A lossy source exported without re-encoding: the audio payload of the output equals the source's (MP3:
    the MPEG frames, ID3v2 / ID3v1 / APE stripped; AAC: the ``mdat``; Opus / Vorbis: the PCM ffmpeg decodes,
    hashed, which cannot change unless an audio packet did) and the tags and the cover read back equal
    what was meant to be written."""
    from mutagen.mp4 import MP4
    from mutagen.oggopus import OggOpus

    from ..lossy import LossyError, payload_digest

    try:
        if codec in ("mp3", "aac"):
            same = payload_digest(src, codec) == payload_digest(dest, codec)
        else:
            same = _decoded_pcm_hash(src, registry, cancel)[0] == _decoded_pcm_hash(dest, registry, cancel)[0]
        if not same:
            return False, Msg("verify.payload_differs")
        if codec == "mp3":
            return _verify_id3(dest, tags, cover, id3_version, id3v1)
        if codec == "aac":
            return _verify_mp4_meta(MP4(dest), tags, cover)
        return _verify_opus_meta(OggOpus(dest), tags, cover)
    except VerifyCancelled:
        raise
    except VerifyError as exc:
        return False, error_msg(exc)
    except LossyError as exc:
        return False, Msg("verify.failed", type="LossyError", error=str(exc))
    except Exception as exc:  # noqa: BLE001
        diagnostics.report(exc)
        return False, Msg("verify.failed", type=type(exc).__name__, error=str(exc))
