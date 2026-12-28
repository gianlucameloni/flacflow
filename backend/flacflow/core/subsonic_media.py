"""Serve published library files and transcode streams without writing to the library."""

from __future__ import annotations

import contextlib
import logging
import math
import re
import shutil
import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache, partial
from pathlib import Path

import anyio
import mutagen
from PIL import Image
from sqlmodel import Session, col, select
from starlette.responses import FileResponse, Response
from starlette.types import Receive, Scope, Send

from ..db.models import LibraryAlbum, LibraryFolder, LibraryTrack
from ..settings import Settings
from . import library, library_media, subsonic_catalog
from .export.lossy_encoder import _encoder_names
from .media_input import LOCAL_AUDIO
from .procgate import ProcessGate

log = logging.getLogger(__name__)

METHODS = frozenset({"stream", "download", "getCoverArt"})
_CACHE_HEADERS = {"Cache-Control": "private, no-cache"}
_ENCODERS = {
    "mp3": ("libmp3lame", "mp3"), "opus": ("libopus", "opus"), "flac": ("flac", "flac"),
    "aac": ("aac", "adts"), "ogg": ("libvorbis", "ogg"),
}
_FORMAT_PREFERENCE = {"mp3": "MP3", "flac": "FLAC", "opus": "Opus", "aac": "AAC", "ogg": "Vorbis"}
_LOSSLESS_CODECS = {"flac", "alac", "aiff", "wav", "wave"}
_MP3_RATES = (8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)
_WAIT_FOR_SLOT = 3
_WAIT_FOR_OUTPUT = 15
_WAIT_FOR_CLIENT = 30
_CHUNK = 64 * 1024


@lru_cache(maxsize=8)
def _fallback_gate(limit: int) -> ProcessGate:
    return ProcessGate(limit)


def _integer(params: dict[str, str], name: str, *, minimum: int, default: int | None = None) -> int:
    raw = params.get(name)
    if raw is None and default is not None:
        return default
    if raw is None or re.fullmatch(r"[0-9]{1,19}", raw) is None:
        raise ValueError(name)
    value = int(raw)
    if not minimum <= value <= 2**63 - 1:
        raise ValueError(name)
    return value


@dataclass(frozen=True)
class _Candidate:
    track: LibraryTrack
    path: Path
    root: Path

    @property
    def codec(self) -> str:
        return self.track.format.partition(" ")[0].lower()


def _candidate(session: Session, access: library.Access, track_id: int) -> _Candidate | None:
    row = session.exec(
        select(LibraryTrack, LibraryFolder)
        .join(LibraryAlbum, col(LibraryAlbum.id) == col(LibraryTrack.album_id))
        .join(LibraryFolder, col(LibraryFolder.id) == col(LibraryAlbum.folder_id))
        .where(LibraryTrack.id == track_id)
    ).first()
    if row is None:
        return None
    track, folder = row
    root = subsonic_catalog.export_root(access, folder, track_only=True)
    if (root is not None and (path := access.file(root, track.path, track.signature)) is not None
            and path.suffix.lower() in library_media.AUDIO_MIME):
        return _Candidate(track, path, root)
    return None


def _file(candidate: _Candidate, *, download: bool = False) -> Response:
    path = candidate.path
    return FileResponse(
        path, media_type=library_media.AUDIO_MIME[path.suffix.lower()], headers=_CACHE_HEADERS,
        filename=path.name if download else None,
    )


def _cover(session: Session, access: library.Access, album_id: int, size: int) -> Response:
    row = session.exec(
        select(LibraryAlbum, LibraryFolder).join(LibraryFolder).where(LibraryAlbum.id == album_id)
    ).first()
    if row is None:
        raise KeyError(album_id)
    album, folder = row
    root = subsonic_catalog.export_root(access, folder)
    if root is None:
        raise KeyError(album_id)
    data = None
    if album.cover_path and (path := access.file(root, album.cover_path)) is not None:
        sample = access.file(root, album.sample_path, album.sample_signature)
        if sample is None:
            tracks = session.exec(
                select(LibraryTrack.path, LibraryTrack.signature).where(LibraryTrack.album_id == album_id)
            )
            sample = next((p for raw, signature in tracks if (p := access.file(root, raw, signature))), None)
        if sample is not None:
            with contextlib.suppress(OSError, ValueError, Image.DecompressionBombError):
                data = library_media.folder_cover(path, size)
    if data is None and album.cover_audio:
        track = session.exec(
            select(LibraryTrack).where(LibraryTrack.album_id == album_id, LibraryTrack.path == album.cover_audio)
        ).first()
        if track is not None and (path := access.file(root, track.path, track.signature)) is not None:
            with contextlib.suppress(OSError, ValueError, mutagen.MutagenError, Image.DecompressionBombError):
                data = library_media.embedded_cover(path, size)
    if data is None:
        raise KeyError(album_id)
    return Response(data, media_type="image/jpeg", headers=_CACHE_HEADERS)


def _within_bitrate(candidate: _Candidate, bitrate: int) -> bool:
    if not bitrate:
        return True
    with contextlib.suppress(OSError, ValueError, mutagen.MutagenError):
        audio = mutagen.File(candidate.path)
        if audio is not None and (bits_per_second := getattr(audio.info, "bitrate", 0)) > 0:
            return bits_per_second <= bitrate * 1000
    duration = candidate.track.duration
    return duration > 0 and math.ceil(candidate.track.size * 8 / duration) <= bitrate * 1000


def _can_encode_flac(candidate: _Candidate) -> bool:
    if candidate.codec not in _LOSSLESS_CODECS:
        return False
    depth = re.search(r"/(\d+) bit$", candidate.track.format)
    return depth is None or int(depth[1]) <= 24


def _matches(candidate: _Candidate, target: str) -> bool:
    if target == "aac":
        return candidate.codec == "aac" and candidate.path.suffix.lower() == ".aac"
    return not target or candidate.codec == ("vorbis" if target == "ogg" else target)


def _command(source: _Candidate, target: str, bitrate: int, *, copy: bool = False) -> list[str]:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise ValueError("ffmpeg_unavailable")
    encoder, muxer = _ENCODERS[target]
    encoding = []
    if copy:
        encoder = "copy"
    elif target == "mp3":
        rate = max((value for value in _MP3_RATES if value <= (bitrate or 192)), default=0)
        if rate == 0:
            raise ValueError("maxBitRate")
        encoding = ["-b:a", f"{rate}k"]
        if rate < 32:
            encoding += ["-ar", "22050"]
        if (source.track.channels or 0) > 2:
            encoding += ["-ac", "2"]
    elif target == "opus":
        rate = min(bitrate or 128, 510)
        if rate < 6:
            raise ValueError("maxBitRate")
        encoding = ["-b:a", f"{rate}k", "-vbr", "off"]
        if (source.track.channels or 0) > 2:
            encoding += ["-ac", "2"]
    elif target == "aac":
        rate = min(bitrate or 160, 320)
        if rate < 8:
            raise ValueError("maxBitRate")
        encoding = ["-b:a", f"{rate}k"]
    elif target == "ogg":
        if encoder in _encoder_names():
            rate = min(bitrate or 128, 320)
            if rate < 32:
                raise ValueError("maxBitRate")
            encoding = ["-b:a", f"{rate}k"]
            if bitrate:
                encoding += ["-maxrate", f"{rate}k"]
            if rate < 64:
                encoding += ["-ar", "22050"]
        elif bitrate:
            raise ValueError("libvorbis_required")
        else:
            encoder = "vorbis"
            encoding = ["-strict", "experimental", "-ac", "2"]
    return [
        ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-filter_threads", "1",
        *LOCAL_AUDIO,
        "-threads", "1", "-i", str(source.path), "-map", "0:a:0", "-map_metadata", "-1",
        "-c:a", encoder, "-threads", "1", *encoding, "-f", muxer, "pipe:1",
    ]


class _TranscodeError(Exception):
    BUSY = "The transcoder is busy"
    MISSING = "Media not found"
    FAILED = "Audio transcoding failed"

    def __init__(self, message: str, code: int = 0) -> None:
        super().__init__(message)
        self.code = code


class _TranscodeResponse(Response):
    """Wait for output before sending headers and reap ffmpeg on completion or disconnect."""

    def __init__(
        self, command: list[str], target: str, source: Callable[[], Path | None],
        gate: ProcessGate, error: Callable[[int, str], Response] | None,
    ) -> None:
        self.command = command
        self.source = source
        self.gate = gate
        self.error = error
        super().__init__(media_type=library_media.AUDIO_MIME[f".{target}"], headers=_CACHE_HEADERS)
        del self.headers["content-length"]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["method"] == "HEAD":
            await super().__call__(scope, receive, send)
            return
        cancelled = threading.Event()
        async with anyio.create_task_group() as tasks:
            async def disconnect() -> None:
                while (await receive())["type"] != "http.disconnect":
                    pass
                cancelled.set()
                tasks.cancel_scope.cancel()

            tasks.start_soon(disconnect)
            try:
                await self._send(scope, receive, send, cancelled)
            finally:
                tasks.cancel_scope.cancel()
        if self.background is not None:
            await self.background()

    @contextlib.asynccontextmanager
    async def _process(self, cancelled: threading.Event):
        slot = self.gate.slot(cancelled, timeout=_WAIT_FOR_SLOT)
        acquired = await anyio.to_thread.run_sync(slot.__enter__)
        try:
            if not acquired or cancelled.is_set():
                raise _TranscodeError(_TranscodeError.BUSY)
            if await anyio.to_thread.run_sync(self.source) is None:
                raise _TranscodeError(_TranscodeError.MISSING, 70)
            # Cancellation can arrive while a subprocess is being created. Obtain its handle
            # before unwinding so we can kill and reap it.
            with anyio.CancelScope(shield=True):
                process = await anyio.open_process(
                    self.command, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            try:
                yield process
            finally:
                with anyio.CancelScope(shield=True):
                    if process.returncode is None:
                        with contextlib.suppress(ProcessLookupError):
                            process.kill()
                    await process.aclose()
        finally:
            slot.__exit__(None, None, None)

    async def _send(self, scope: Scope, receive: Receive, send: Send, cancelled: threading.Event) -> None:
        started = False
        try:
            async with self._process(cancelled) as process:
                assert process.stdout is not None
                while True:
                    with anyio.fail_after(_WAIT_FOR_OUTPUT):
                        try:
                            content = await process.stdout.receive(_CHUNK)
                        except anyio.EndOfStream:
                            if await process.wait() or not started:
                                raise _TranscodeError(_TranscodeError.FAILED) from None
                            break
                    try:
                        with anyio.fail_after(_WAIT_FOR_CLIENT):
                            if not started:
                                await send({"type": "http.response.start", "status": 200, "headers": self.raw_headers})
                                started = True
                            await send({"type": "http.response.body", "body": content, "more_body": True})
                    except (OSError, TimeoutError):
                        return
        except (OSError, TimeoutError, _TranscodeError) as exc:
            code = exc.code if isinstance(exc, _TranscodeError) else 0
            message = str(exc) if isinstance(exc, _TranscodeError) else _TranscodeError.FAILED
            if not started:
                response = self.error(code, message) if self.error else Response(
                    message, 404 if code == 70 else 503, headers=_CACHE_HEADERS,
                )
                await response(scope, receive, send)
                return
            log.warning("Subsonic transcode ended early for format %s", self.media_type)
        await send({"type": "http.response.body", "body": b"", "more_body": False})


def media(
    session: Session, settings: Settings, method: str, params: dict[str, str], preferred: str, *,
    access: library.Access | None = None,
    gate: ProcessGate | None = None, error: Callable[[int, str], Response] | None = None,
) -> Response:
    """Resolve physical IDs against the current export roots and honor explicit stream options."""
    if method not in METHODS:
        raise NotImplementedError(method)
    item_id = _integer(params, "id", minimum=1)
    access = access or library.Access(settings)
    if method == "getCoverArt":
        return _cover(session, access, item_id, min(_integer(params, "size", minimum=1, default=320), 1024))

    requested = _candidate(session, access, item_id)
    if requested is None:
        raise KeyError(item_id)
    if method == "download":
        return _file(requested, download=True)
    explicit = params.get("format", "").strip().lower()
    bitrate = _integer(params, "maxBitRate", minimum=0, default=0)
    if explicit == "raw":
        return _file(requested)
    if explicit and explicit not in _ENCODERS:
        raise ValueError("format")
    target = explicit or (preferred.lower() if not bitrate else "")
    if not target and not bitrate:
        return _file(requested)

    ids = subsonic_catalog.variants(session, settings, item_id, _FORMAT_PREFERENCE[target or "mp3"], access=access)
    if not ids:
        raise KeyError(item_id)
    candidates = [requested]
    for candidate_id in ids:
        if candidate_id != item_id and (candidate := _candidate(session, access, candidate_id)) is not None:
            candidates.append(candidate)
    for candidate in candidates:
        if _matches(candidate, target) and _within_bitrate(candidate, bitrate):
            return _file(candidate)

    lossless = next((c for c in candidates if c.codec in _LOSSLESS_CODECS), None)
    if target == "flac":
        if bitrate:
            raise ValueError("maxBitRate")
        lossless = next((c for c in candidates if _can_encode_flac(c)), None)
        if lossless is None:
            if explicit:
                raise ValueError("lossless_source_required")
            return _file(requested)
    aac = next((c for c in candidates if c.codec == "aac" and _within_bitrate(c, bitrate)), None) if target == "aac" else None
    source = aac or lossless or requested
    target = target or "mp3"
    return _TranscodeResponse(
        _command(source, target, bitrate, copy=aac is not None), target,
        partial(access.file, source.root, str(source.path), source.track.signature),
        gate if gate is not None else _fallback_gate(settings.max_encoders), error,
    )
