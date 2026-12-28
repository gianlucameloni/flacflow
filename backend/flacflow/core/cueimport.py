"""Import a single FLAC image from a CUE sheet. Times are integer CD frames."""

from __future__ import annotations

import contextlib
import re
import shutil
import subprocess
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from mutagen import MutagenError
from mutagen.flac import FLAC

from ..i18n import LocalizedError, Msg
from .export.mp3_encoder import ProcessRegistry
from .zipimport import ZipCancelled

MAX_SHEET_BYTES = 1024 * 1024
_FILE = re.compile(r'^"([^"\r\n]+)"\s+(WAVE|FLAC)$|^([^\s"]+)\s+(WAVE|FLAC)$', re.I)
_FRAME = re.compile(r"([0-9]{2,6}):([0-5][0-9]):([0-7][0-9])")


class CueError(LocalizedError):
    pass


@dataclass
class CueTrack:
    number: int
    indexes: dict[int, int] = field(default_factory=dict)
    title: str | None = None
    performer: str | None = None
    isrc: str | None = None


@dataclass
class CueSheet:
    image: Path
    tracks: list[CueTrack]
    title: str | None = None
    performer: str | None = None
    metadata: dict[str, str] = field(default_factory=dict)
    encoding_guess: str | None = None


def decode_sheet(raw: bytes) -> tuple[str, str | None]:
    encoding_guess = None
    utf16 = raw.startswith((b"\xff\xfe", b"\xfe\xff"))
    try:
        data = raw.decode("utf-16" if utf16 else "utf-8-sig")
    except UnicodeDecodeError as exc:
        if utf16:
            raise CueError(Msg("cue.invalid")) from exc
        for encoding in ("cp932", "cp1252"):
            try:
                data = raw.decode(encoding)
            except UnicodeDecodeError:
                continue
            if encoding == "cp932" and not re.search("[ぁ-ヿ一-龯]", data):
                continue
            encoding_guess = encoding
            break
        else:
            raise CueError(Msg("cue.invalid")) from exc
    if "\x00" in data:
        raise CueError(Msg("cue.invalid"))
    return data, encoding_guess


def is_track_sidecar(path: Path, audio_names: set[str]) -> bool:
    """Identify sheets accompanying separate tracks. Keep ambiguous sheets in the inventory."""
    if len(audio_names) < 2:
        return False
    try:
        if not path.is_file() or path.is_symlink():
            return False
        with path.open("rb") as f:
            raw = f.read(MAX_SHEET_BYTES + 1)
        if len(raw) > MAX_SHEET_BYTES:
            return False
        data, _ = decode_sheet(raw)
    except (OSError, CueError):
        return False
    names = set()
    comments_only = True
    for line in data.splitlines():
        parts = line.split(maxsplit=1)
        if not parts or parts[0].upper() == "REM":
            continue
        comments_only = False
        if parts[0].upper() == "FILE":
            match = _FILE.fullmatch(parts[1].strip()) if len(parts) == 2 else None
            if not match:
                return False
            names.add(match[1] or match[3])
    return comments_only or (len(names) > 1 and names <= audio_names)


def inspect_sheet(path: Path) -> CueSheet:
    """Read a bounded sheet and validate every meaningful boundary."""
    try:
        with path.open("rb") as f:
            raw = f.read(MAX_SHEET_BYTES + 1)
    except OSError as exc:
        raise CueError(Msg("cue.invalid")) from exc
    if len(raw) > MAX_SHEET_BYTES:
        raise CueError(Msg("cue.invalid"))
    data, encoding_guess = decode_sheet(raw)
    metadata = {}
    album_title = performer = None
    sheet: CueSheet | None = None
    track: CueTrack | None = None
    for line_no, line in enumerate(data.splitlines(), 1):
        parts = line.strip().split(maxsplit=1)
        if not parts:
            continue
        key = parts[0].upper()
        value = parts[1] if len(parts) == 2 else ""
        invalid = CueError(Msg("cue.invalid_line", line=line_no))
        if key == "FILE":
            if sheet is not None:
                raise CueError(Msg("cue.single_image"))
            match = _FILE.fullmatch(value)
            if not match:
                raise invalid
            name = match[1] or match[3]
            if any(c in name for c in "/\\:") or Path(name).suffix.lower() != ".flac":
                raise CueError(Msg("cue.single_image"))
            image = (path.parent / name).resolve()
            if image.parent != path.parent.resolve() or not image.is_file():
                raise CueError(Msg("cue.image_missing"))
            sheet = CueSheet(image, [], album_title, performer)
        elif key == "TRACK":
            if sheet is None:
                raise invalid
            match = re.fullmatch(r"([0-9]{2})\s+AUDIO", value, re.I)
            if not match or int(match[1]) != len(sheet.tracks) + 1:
                raise invalid
            track = CueTrack(int(match[1]))
            sheet.tracks.append(track)
        elif key == "INDEX":
            index_parts = value.split()
            if track is None or len(index_parts) != 2 or not re.fullmatch(r"[0-9]{2}", index_parts[0]):
                raise invalid
            index = int(index_parts[0])
            time = _FRAME.fullmatch(index_parts[1])
            if not time or int(time[3]) >= 75 or (track.indexes and index <= max(track.indexes)):
                raise invalid
            offset = int(time[1]) * 4500 + int(time[2]) * 75 + int(time[3])
            if track.indexes and offset <= max(track.indexes.values()):
                raise invalid
            track.indexes[index] = offset
        elif key == "REM" and track is None:
            rem = value.split(maxsplit=1)
            if len(rem) == 2 and rem[0].upper() in {"DATE", "GENRE"}:
                metadata[rem[0].upper()] = rem[1].strip('"')
        elif key == "CATALOG" and value.isdigit():
            metadata["BARCODE"] = value
        elif key == "ISRC" and track is not None:
            track.isrc = value.strip('"')
        elif key in {"PREGAP", "POSTGAP"}:
            raise CueError(Msg("cue.generated_gap"))
        elif key in {"TITLE", "PERFORMER"}:
            value = value.removeprefix('"').removesuffix('"')
            if track is None:
                if key == "TITLE":
                    album_title = value
                else:
                    performer = value
            elif key == "TITLE":
                track.title = value
            else:
                track.performer = value
    if not sheet or not sheet.tracks:
        raise CueError(Msg("cue.invalid"))
    sheet.title, sheet.performer = album_title, performer
    sheet.metadata, sheet.encoding_guess = metadata, encoding_guess
    previous = -1
    for track in sheet.tracks:
        if 1 not in track.indexes or min(track.indexes.values()) <= previous:
            raise CueError(Msg("cue.bad_indexes"))
        previous = max(track.indexes.values())
    if sheet.tracks[0].indexes[1] != 0 and sheet.tracks[0].indexes.get(0) != 0:
        raise CueError(Msg("cue.leading_audio"))
    return sheet


def read_image(sheet: CueSheet) -> FLAC:
    try:
        source = FLAC(sheet.image)
    except (OSError, MutagenError) as exc:
        raise CueError(Msg("cue.unreadable_image")) from exc
    info = source.info
    if info.sample_rate == 0 or info.sample_rate % 75 or info.bits_per_sample not in (8, 16, 24, 32):
        raise CueError(Msg("cue.resolution"))
    if max(sheet.tracks[-1].indexes.values()) * (info.sample_rate // 75) >= info.total_samples:
        raise CueError(Msg("cue.bad_indexes"))
    return source


@contextlib.contextmanager
def _process(cmd: list[str], registry: ProcessRegistry, cancel: threading.Event, **io) -> Iterator[subprocess.Popen]:
    process = subprocess.Popen(cmd, stderr=subprocess.DEVNULL, **io)
    registry.add(process, cancel)
    try:
        yield process
        if process.wait() or cancel.is_set():
            raise CueError(Msg("cue.split_failed"))
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        registry.remove(process)
        for stream in (process.stdin, process.stdout):
            if stream is not None:
                stream.close()


def split(sheet: CueSheet, source: FLAC, staging: Path, registry: ProcessRegistry, cancel: threading.Event, progress: Callable[[int], None]) -> None:
    flac = shutil.which("flac")
    if not flac:
        raise CueError(Msg("cue.flac_missing"))
    info = source.info
    frame_bytes = info.channels * (info.bits_per_sample // 8)
    boundaries = [t.indexes[1] * (info.sample_rate // 75) for t in sheet.tracks] + [info.total_samples]
    boundaries[0] = 0  # keep a declared INDEX 00 pregap with the first track
    original = sheet.image.stat()
    raw = ["--force-raw-format", "--endian=little", "--sign=signed"]
    decode = [flac, "--silent", "--decode", "--stdout", *raw, "--", str(sheet.image)]
    try:
        with _process(decode, registry, cancel, stdout=subprocess.PIPE) as decoder:
            assert decoder.stdout is not None
            for track, (start, end) in zip(sheet.tracks, zip(boundaries[:-1], boundaries[1:], strict=True), strict=True):
                if cancel.is_set():
                    raise ZipCancelled
                size = (end - start) * frame_bytes
                output = staging / f"{track.number:02d}.flac"
                encode = [flac, "--silent", *raw, f"--channels={info.channels}", f"--bps={info.bits_per_sample}",
                          f"--sample-rate={info.sample_rate}", f"--input-size={size}", "--output-name", str(output), "-"]
                with _process(encode, registry, cancel, stdin=subprocess.PIPE) as encoder:
                    assert encoder.stdin is not None
                    while size:
                        if cancel.is_set():
                            raise ZipCancelled
                        block = decoder.stdout.read(min(size, 1024 * 1024))
                        if not block:
                            raise CueError(Msg("cue.split_failed"))
                        encoder.stdin.write(block)
                        size -= len(block)
                    encoder.stdin.close()
                new = FLAC(output)
                if new.info.total_samples != end - start:
                    raise CueError(Msg("cue.split_failed"))
                for name, value in (source.tags or {}).items():
                    if not name.upper().startswith("REPLAYGAIN_") and name.upper() not in {"TITLE", "TRACKNUMBER", "TRACKTOTAL", "TOTALTRACKS", "CUESHEET", "ISRC"}:
                        new[name] = value
                for name, value in {
                    **sheet.metadata, "ISRC": track.isrc,
                    "ALBUM": sheet.title, "ALBUMARTIST": sheet.performer,
                    "ARTIST": track.performer or sheet.performer,
                    "TITLE": track.title, "TRACKNUMBER": str(track.number), "TRACKTOTAL": str(len(sheet.tracks)),
                }.items():
                    if value:
                        new[name] = value
                for picture in source.pictures:
                    new.add_picture(picture)
                new.save()
                progress(track.number)
            if decoder.stdout.read(1):
                raise CueError(Msg("cue.split_failed"))
    except (OSError, MutagenError) as exc:
        if cancel.is_set():
            raise ZipCancelled from exc
        raise CueError(Msg("cue.split_failed")) from exc
    finally:
        if cancel.is_set():
            raise ZipCancelled
    final = sheet.image.stat()
    if (original.st_ino, original.st_size, original.st_mtime_ns) != (final.st_ino, final.st_size, final.st_mtime_ns):
        raise CueError(Msg("cue.changed"))
