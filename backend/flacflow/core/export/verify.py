"""Post-export verification (DESIGN 12.4-A): re-read the file just written and check it.

FLAC
    * ``flac -t`` on the output (skipped for a *forced* track: its source is known to be corrupt);
    * audio identity: STREAMINFO MD5 equal to the source's; when the source MD5 is all zero (or the
      track is forced) the PCM decoded from source and output must hash the same;
    * Vorbis comments and pictures re-read from the file equal what was meant to be written.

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

from mutagen.flac import FLAC
from mutagen.id3 import ID3, ID3NoHeaderError
from mutagen.mp3 import MP3

from .. import tags as T
from .flac_lite import LiteDecision
from .flac_writer import PictureSpec, prepare_pictures
from .id3 import build_id3
from .images import CoverOptions, PreparedImage
from .mp3_encoder import ProcessRegistry

DURATION_TOLERANCE_S = 0.1
DURATION_TOLERANCE_FRAMES = 2  # MPEG-1 layer III frame = 1152 samples
FRAME_SAMPLES = 1152


class VerifyCancelled(Exception):
    pass


class VerifyError(Exception):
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
        raise VerifyError(f"{cmd[0]} non trovato nel PATH")
    proc = subprocess.Popen(
        cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    if registry is not None:
        registry.add(proc)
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
        if registry is not None:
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
        raise VerifyError(f"decodifica fallita ({path.name}): {err[-200:]}")
    return digest


def _md5(path: Path) -> int:
    return int(FLAC(path).info.md5_signature or 0)


def _tag_pairs(tags: T.Tags) -> list[tuple[str, str]]:
    return sorted((k.upper(), v) for k, vs in tags.items() for v in vs)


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
) -> tuple[bool, str | None]:
    try:
        if not forced:
            rc, err, _, _ = _run(["flac", "--test", "--silent", "--", str(dest)], registry, cancel)
            if rc != 0:
                return False, f"flac -t sul file esportato: {err[-250:] or rc}"
        src_md5, dst_md5 = _md5(src), _md5(dest)
        if src_md5 and not forced:
            if dst_md5 != src_md5:
                return False, "MD5 dell'audio diverso dalla sorgente"
        else:
            if _pcm_hash(src, registry, cancel, forced) != _pcm_hash(dest, registry, cancel, forced):
                return False, "L'audio decodificato è diverso dalla sorgente"
        return _verify_flac_meta(dest, tags, pictures, cover)
    except VerifyCancelled:
        raise
    except VerifyError as exc:
        return False, str(exc)
    except Exception as exc:  # noqa: BLE001
        return False, f"Verifica non riuscita: {type(exc).__name__}: {exc}"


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
        return False, f"Immagini: attese {len(expected)}, trovate {len(f.pictures)}"
    for i, (pic, (spec, prep)) in enumerate(zip(f.pictures, expected, strict=True), 1):
        if (
            bytes(pic.data) != prep.data
            or int(pic.type) != spec.pic_type
            or (pic.desc or "") != spec.description
        ):
            return False, f"Immagine {i} diversa da quella attesa"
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
) -> tuple[bool, str | None]:
    """FLAC ridotto (DESIGN 14.8). A file within the limits is a plain FLAC copy: the FLAC checks
    apply (``flac -t``, audio MD5 equal to the source). A re-encoded one gets ``flac -t`` (always:
    the output was just produced), the format of STREAMINFO (rate, depth, channels, MD5 present),
    a duration within tolerance of the source, then tags and pictures."""
    if not decision.convert:
        return verify_flac(src, dest, tags, pictures, cover, forced=forced, registry=registry, cancel=cancel)
    try:
        rc, err, _, _ = _run(["flac", "--test", "--silent", "--", str(dest)], registry, cancel)
        if rc != 0:
            return False, f"flac -t sul file esportato: {err[-250:] or rc}"
        info = FLAC(dest).info
        if int(info.sample_rate) != decision.rate:
            return False, f"Frequenza {info.sample_rate} Hz invece di {decision.rate} Hz"
        if int(info.bits_per_sample) != decision.depth:
            return False, f"Profondità {info.bits_per_sample} bit invece di {decision.depth} bit"
        if src_channels and int(info.channels) != src_channels:
            return False, f"Canali {info.channels} invece di {src_channels}"
        if not int(info.md5_signature or 0):
            return False, "MD5 dell'audio assente nel file esportato"
        if abs(float(info.length) - src_duration) > DURATION_TOLERANCE_S:
            return False, f"Durata {info.length:.2f}s diversa dalla sorgente ({src_duration:.2f}s)"
        return _verify_flac_meta(dest, tags, pictures, cover)
    except VerifyCancelled:
        raise
    except VerifyError as exc:
        return False, str(exc)
    except Exception as exc:  # noqa: BLE001
        return False, f"Verifica non riuscita: {type(exc).__name__}: {exc}"


def _tag_diff(want: list[tuple[str, str]], got: list[tuple[str, str]]) -> str:
    missing = [k for k in want if k not in got]
    extra = [k for k in got if k not in want]
    parts = []
    if missing:
        parts.append("mancanti: " + ", ".join(k for k, _ in missing[:5]))
    if extra:
        parts.append("in più: " + ", ".join(k for k, _ in extra[:5]))
    return "Tag riletti diversi dall'atteso (" + "; ".join(parts or ["valori diversi"]) + ")"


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
            ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-i", str(dest),
             "-vn", "-f", "s16le", "-acodec", "pcm_s16le", "-"],
            registry, cancel,
        )
        if rc != 0 or err:
            return False, f"Decodifica MP3 con errori: {err[-250:] or rc}"
        decoded = nbytes / (2 * max(1, ch) * sr)
        tol = DURATION_TOLERANCE_S + DURATION_TOLERANCE_FRAMES * FRAME_SAMPLES / sr
        if abs(decoded - src_duration) > tol:
            return False, (
                f"Durata {decoded:.2f}s diversa dalla sorgente ({src_duration:.2f}s, "
                f"tolleranza {tol:.2f}s)"
            )
        return _verify_id3(dest, tags, cover, id3_version, id3v1)
    except VerifyCancelled:
        raise
    except VerifyError as exc:
        return False, str(exc)
    except Exception as exc:  # noqa: BLE001
        return False, f"Verifica non riuscita: {type(exc).__name__}: {exc}"


def _verify_id3(
    dest: Path, tags: T.Tags, cover: PreparedImage | None, version: str, v1: bool
) -> tuple[bool, str | None]:
    try:
        got = ID3(dest)
    except ID3NoHeaderError:
        return False, "Nessun tag ID3 nel file esportato"
    want_ver = (2, 3, 0) if version == "2.3" else (2, 4, 0)
    if tuple(got.version) != want_ver:
        return False, f"Versione ID3 {'.'.join(map(str, got.version))} invece di {version}"
    with open(dest, "rb") as fh:
        fh.seek(-128, 2)
        has_v1 = fh.read(3) == b"TAG"
    if has_v1 != v1:
        return False, "ID3v1 presente ma non richiesto" if has_v1 else "ID3v1 richiesto ma assente"
    expected = build_id3(tags, cover, version)
    if version == "2.3":
        # v2.3 stores the date as TYER/TDAT/TIME: only the day resolution round-trips
        for tid in (expected, got):
            fr = tid.get("TDRC")
            if fr is not None and fr.text:
                fr.text = [type(fr.text[0])(str(fr.text[0])[:10])]
    missing = [k for k in expected if k not in got]
    extra = [k for k in got if k not in expected]
    if missing or extra:
        bits = []
        if missing:
            bits.append("mancanti: " + ", ".join(missing[:6]))
        if extra:
            bits.append("inattesi: " + ", ".join(extra[:6]))
        return False, "Frame ID3 diversi dall'atteso (" + "; ".join(bits) + ")"
    for key, frame in expected.items():
        if key.startswith("APIC"):
            a = got[key]
            if a.data != frame.data or a.mime != frame.mime:
                return False, "Copertina ID3 diversa da quella attesa"
        elif _frame_value(frame) != _frame_value(got[key]):
            return False, f"Valore del frame {key} diverso dall'atteso"
    if (cover is None) != (not any(k.startswith("APIC") for k in got)):
        return False, "Copertina ID3 presente/assente in modo inatteso"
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

    from .lossy_encoder import build_mp4_atoms, normalize_atoms, picture_block

    try:
        audio = OggOpus(dest) if codec == "opus" else MP4(dest)
        ch = max(1, int(audio.info.channels))
        rc, err, _, nbytes = _run(
            ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-i", str(dest),
             "-vn", "-ar", str(_DECODE_RATE), "-ac", str(ch), "-f", "s16le", "-acodec", "pcm_s16le", "-"],
            registry, cancel,
        )
        label = "Opus" if codec == "opus" else "AAC"
        if rc != 0 or err:
            return False, f"Decodifica {label} con errori: {err[-250:] or rc}"
        decoded = nbytes / (2 * ch * _DECODE_RATE)
        if abs(decoded - src_duration) > LOSSY_TOLERANCE_S:
            return False, (
                f"Durata {decoded:.2f}s diversa dalla sorgente ({src_duration:.2f}s, "
                f"tolleranza {LOSSY_TOLERANCE_S:.2f}s)"
            )
        if codec == "opus":
            pairs = [(str(k), str(v)) for k, v in (audio.tags or [])]
            want_pic = [picture_block(cover)] if cover is not None else []
            got_pic = [v for k, v in pairs if k.upper() == "METADATA_BLOCK_PICTURE"]
            got = _tag_pairs(T.merge_duplicate_keys(
                [(k, v) for k, v in pairs if k.upper() != "METADATA_BLOCK_PICTURE"]
            ))
            want = _tag_pairs(tags)
            if got != want:
                return False, _tag_diff(want, got)
            if got_pic != want_pic:
                return False, "Copertina riletta diversa dall'attesa" if got_pic else "Copertina assente"
            return True, None
        atoms = normalize_atoms(audio.tags or {})
        expected = normalize_atoms(build_mp4_atoms(tags))
        if atoms != expected:
            missing = sorted(k for k in expected if k not in atoms)
            extra = sorted(k for k in atoms if k not in expected)
            diff = sorted(k for k in expected if k in atoms and atoms[k] != expected[k])
            bits = []
            if missing:
                bits.append("mancanti: " + ", ".join(missing[:6]))
            if extra:
                bits.append("inattesi: " + ", ".join(extra[:6]))
            if diff:
                bits.append("valori diversi: " + ", ".join(diff[:6]))
            return False, "Tag MP4 diversi dall'atteso (" + "; ".join(bits) + ")"
        covr = (audio.tags or {}).get("covr") or []
        if cover is None and covr:
            return False, "Copertina presente ma non attesa"
        if cover is not None and (len(covr) != 1 or bytes(covr[0]) != cover.data):
            return False, "Copertina riletta diversa dall'attesa" if covr else "Copertina assente"
        return True, None
    except VerifyCancelled:
        raise
    except VerifyError as exc:
        return False, str(exc)
    except Exception as exc:  # noqa: BLE001
        return False, f"Verifica non riuscita: {type(exc).__name__}: {exc}"
