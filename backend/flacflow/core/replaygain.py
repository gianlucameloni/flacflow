"""ReplayGain 2.0 (EBU R128) measurement and tag values (DESIGN 12.3).

* Track: integrated loudness ``I`` (LUFS) and true peak of the source file, measured with
  ``ffmpeg``'s ``ebur128`` filter. ``gain = -18 - I`` (rounded to 2 decimals), ``peak`` is linear.
  The values come from the filter's frame metadata (3 decimals) and not from the printed summary
  (1 decimal). The true peak is read from a second branch boosted by 40 dB, because the metadata
  carries only 3 decimals of the *linear* value, which would be too coarse for quiet tracks.
* Album: integrated loudness of **all** the tracks of the album as grouped in the workspace, played
  in sequence (``concat``) -- not the mean of the track values -- and the album peak is the maximum
  of the track peaks. Tracks with another rate/channel count than the album's most common one are
  converted to it before the concat.
* Results are cached in ``ReplayGainCache``; the key carries path/size/mtime of every file involved.
* The audio is never modified: only tag values are produced.
"""

from __future__ import annotations

import contextlib
import hashlib
import math
import shutil
import subprocess
import tempfile
import threading
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session

from ..db.models import ReplayGainCache
from . import tags as T
from .export.flac_writer import Cancelled
from .export.mp3_encoder import ProcessRegistry
from .procgate import ProcessGate

REFERENCE_LUFS = -18.0
SILENCE_LUFS = -69.9  # ebur128 reports -70 when no block passes the absolute gate
CACHE_VERSION = "v1"
PEAK_BOOST_DB = 40.0

RG_KEYS = (
    "REPLAYGAIN_TRACK_GAIN",
    "REPLAYGAIN_TRACK_PEAK",
    "REPLAYGAIN_ALBUM_GAIN",
    "REPLAYGAIN_ALBUM_PEAK",
    "REPLAYGAIN_REFERENCE_LOUDNESS",
)
_RG_FOLDED = {k.casefold() for k in RG_KEYS}
R128_KEYS = ("R128_TRACK_GAIN", "R128_ALBUM_GAIN")
R128_OFFSET_DB = -23.0 - REFERENCE_LUFS  # RG 2.0 gain (-18 LUFS) -> RFC 7845 gain (-23 LUFS): -5 dB

LAYOUTS = {1: "mono", 2: "stereo", 3: "3.0", 4: "quad", 5: "5.0", 6: "5.1", 7: "6.1", 8: "7.1"}


class MeasureError(RuntimeError):
    pass


# ------------------------------------------------------------------ values and tags


def gain_db(integrated: float) -> float:
    return round(REFERENCE_LUFS - integrated, 2)


def format_gain(g: float) -> str:
    return f"{g:.2f} dB"


def format_peak(p: float) -> str:
    return f"{p:.6f}"


def is_silent(integrated: float | None, peak: float | None) -> bool:
    return integrated is None or not math.isfinite(integrated) or integrated <= SILENCE_LUFS or not peak


def strip_replaygain(tags: T.Tags) -> T.Tags:
    """Copy of ``tags`` without any ReplayGain key (case-insensitive)."""
    return {k: list(v) for k, v in tags.items() if k.casefold() not in _RG_FOLDED}


def apply_replaygain(
    tags: T.Tags,
    mode: str,
    track: tuple[float, float] | None,
    album: tuple[float, float] | None,
) -> T.Tags:
    """The tags to write when ReplayGain is on: stale values removed, fresh ones added.

    ``track`` / ``album`` are ``(gain_db, linear_peak)`` or None (silent / not measurable: the
    keys are then simply absent). In ``track`` mode the album keys are dropped as well.
    """
    out = strip_replaygain(tags)
    if track is not None:
        out["REPLAYGAIN_TRACK_GAIN"] = [format_gain(track[0])]
        out["REPLAYGAIN_TRACK_PEAK"] = [format_peak(track[1])]
        if mode == "album" and album is not None:
            out["REPLAYGAIN_ALBUM_GAIN"] = [format_gain(album[0])]
            out["REPLAYGAIN_ALBUM_PEAK"] = [format_peak(album[1])]
    return out


def format_r128(gain: float) -> str:
    """RFC 7845 value: signed integer, Q7.8 dB relative to -23 LUFS (``-23 - I``)."""
    return str(round((gain + R128_OFFSET_DB) * 256))


def apply_r128(
    tags: T.Tags,
    mode: str,
    track: tuple[float, float] | None,
    album: tuple[float, float] | None,
) -> T.Tags:
    """Opus: ``R128_TRACK_GAIN`` (and ``R128_ALBUM_GAIN`` in album mode) instead of ``REPLAYGAIN_*``.

    Opus has no peak tag, and the header output gain is left at 0: players apply these tags
    themselves. Stale ReplayGain and R128 keys of the overlay are dropped.
    """
    out = {k: v for k, v in strip_replaygain(tags).items() if k.casefold() not in {r.casefold() for r in R128_KEYS}}
    if track is not None:
        out["R128_TRACK_GAIN"] = [format_r128(track[0])]
        if mode == "album" and album is not None:
            out["R128_ALBUM_GAIN"] = [format_r128(album[0])]
    return out


# ------------------------------------------------------------------ ffmpeg


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe is None:
        raise MeasureError("ffmpeg non trovato nel PATH")
    return exe


def run_ffmpeg(
    cmd: list[str], registry: ProcessRegistry | None, cancel: threading.Event | None
) -> dict[str, float]:
    """Run ``cmd`` and return the last value printed for each ``lavfi.r128.*`` key.

    The single place that spawns ffmpeg for measurements (tests count calls through it).
    """
    last: dict[str, float] = {}
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err)
        if registry is not None:
            registry.add(proc)
        try:
            assert proc.stdout is not None
            for raw in proc.stdout:
                line = raw.decode(errors="replace").strip()
                if line.startswith("lavfi.r128.") and "=" in line:
                    k, _, v = line.partition("=")
                    with contextlib.suppress(ValueError):
                        last[k] = float(v)
            rc = proc.wait()
        finally:
            if registry is not None:
                registry.remove(proc)
        if cancel is not None and cancel.is_set():
            raise Cancelled
        if rc != 0:
            err.seek(0)
            msg = err.read().decode(errors="replace").strip()
            raise MeasureError(msg[-300:] or f"ffmpeg ha restituito {rc}")
    return last


def _base() -> list[str]:
    return [_ffmpeg(), "-nostdin", "-hide_banner", "-nostats", "-v", "error"]


def track_cmd(path: Path) -> list[str]:
    graph = (
        "[0:a:0]asplit[a][b];"
        "[a]ebur128=metadata=1:framelog=quiet,ametadata=mode=print:key=lavfi.r128.I:file=-[o1];"
        f"[b]volume={PEAK_BOOST_DB:g}dB:precision=double,ebur128=peak=true:metadata=1:framelog=quiet,"
        "ametadata=mode=print:key=lavfi.r128.true_peak:file=-[o2]"
    )
    return [*_base(), "-i", str(path), "-filter_complex", graph,
            "-map", "[o1]", "-f", "null", "-", "-map", "[o2]", "-f", "null", "-"]


def album_cmd(paths: list[Path], rate: int, channels: int) -> list[str]:
    layout = LAYOUTS.get(channels, "stereo")
    parts = [
        f"[{i}:a:0]aformat=sample_fmts=dblp:sample_rates={rate}:channel_layouts={layout}[c{i}]"
        for i in range(len(paths))
    ]
    ins = "".join(f"[c{i}]" for i in range(len(paths)))
    parts.append(
        f"{ins}concat=n={len(paths)}:v=0:a=1,ebur128=metadata=1:framelog=quiet,"
        "ametadata=mode=print:key=lavfi.r128.I:file=-[o]"
    )
    cmd = _base()
    for p in paths:
        cmd += ["-i", str(p)]
    return [*cmd, "-filter_complex", ";".join(parts), "-map", "[o]", "-f", "null", "-"]


def measure_track(
    path: Path, registry: ProcessRegistry | None = None, cancel: threading.Event | None = None
) -> dict[str, Any]:
    """``{"i": LUFS | None, "peak": linear}``; ``i`` is None for digital silence."""
    vals = run_ffmpeg(track_cmd(path), registry, cancel)
    if "lavfi.r128.I" not in vals or "lavfi.r128.true_peak" not in vals:
        raise MeasureError("nessuna misura di loudness (file vuoto o senza audio?)")
    i = vals["lavfi.r128.I"]
    peak = vals["lavfi.r128.true_peak"] / (10 ** (PEAK_BOOST_DB / 20))
    return {"i": i if math.isfinite(i) and i > SILENCE_LUFS else None, "peak": round(peak, 6)}


def measure_album(
    paths: list[Path], rate: int, channels: int,
    registry: ProcessRegistry | None = None, cancel: threading.Event | None = None,
) -> dict[str, Any]:
    vals = run_ffmpeg(album_cmd(paths, rate, channels), registry, cancel)
    if "lavfi.r128.I" not in vals:
        raise MeasureError("nessuna misura di loudness per l'album")
    i = vals["lavfi.r128.I"]
    return {"i": i if math.isfinite(i) and i > SILENCE_LUFS else None}


# ------------------------------------------------------------------ cache keys


def track_key(rel: str, size: int, mtime_ns: int) -> str:
    return f"{CACHE_VERSION}|t|{rel}|{size}|{mtime_ns}"


def album_key(files: list[tuple[str, int, int]], rate: int, channels: int) -> str:
    h = hashlib.sha256()
    for rel, size, mtime in sorted(files):
        h.update(f"{rel}\0{size}\0{mtime}\n".encode())
    return f"{CACHE_VERSION}|a|{rate}|{channels}|{h.hexdigest()}"


# ------------------------------------------------------------------ orchestration


@dataclass
class RGSource:
    track_id: int
    rel: str
    path: Path
    sample_rate: int
    channels: int


@dataclass
class AlbumRequest:
    album_id: int
    name: str
    sources: list[RGSource]  # every track of the album (workspace grouping)
    wanted: set[int]  # track ids that are exported (they get their own values)
    want_album: bool


@dataclass
class AlbumResult:
    album_id: int
    name: str
    mode: str
    tracks: dict[int, tuple[float, float]] = field(default_factory=dict)  # id -> (gain, peak)
    album: tuple[float, float] | None = None
    warnings: list[str] = field(default_factory=list)

    def view(self) -> dict[str, Any]:
        gains = [g for g, _ in self.tracks.values()]
        return {
            "album_id": self.album_id,
            "name": self.name,
            "mode": self.mode,
            "tracks": len(self.tracks),
            "track_gain_min": min(gains) if gains else None,
            "track_gain_max": max(gains) if gains else None,
            "album_gain": self.album[0] if self.album else None,
            "album_peak": self.album[1] if self.album else None,
            "warnings": self.warnings,
        }


def _common(values: list[int]) -> int:
    """Most common value, the higher one on a tie."""
    c = Counter(values)
    top = max(c.values())
    return max(v for v, n in c.items() if n == top)


class ReplayGainCalculator:
    def __init__(
        self,
        engine: Engine,
        gate: ProcessGate,
        registry: ProcessRegistry,
        cancel: threading.Event,
        on_progress: Callable[[int, int], None] | None = None,
        workers: int = 1,
    ) -> None:
        self.engine, self.gate, self.registry, self.cancel = engine, gate, registry, cancel
        self.on_progress = on_progress
        self.workers = max(1, workers)
        self._lock = threading.Lock()
        self._done = 0
        self._total = 0

    # -- cache
    def _get(self, key: str) -> dict[str, Any] | None:
        with Session(self.engine) as s:
            row = s.get(ReplayGainCache, key)
            return dict(row.data) if row is not None else None

    def _put(self, key: str, kind: str, data: dict[str, Any]) -> None:
        with Session(self.engine) as s:
            s.merge(ReplayGainCache(key=key, kind=kind, data=data))
            s.commit()

    def _tick(self) -> None:
        with self._lock:
            self._done += 1
            done, total = self._done, self._total
        if self.on_progress:
            self.on_progress(done, total)

    # -- units of work
    def _stat(self, src: RGSource) -> tuple[str, int, int]:
        st = src.path.stat()
        return src.rel, st.st_size, st.st_mtime_ns

    def _track_unit(self, src: RGSource, key: str) -> dict[str, Any] | str:
        """Measurement of one track (cached); a string is an error message."""
        try:
            with self.gate.slot(self.cancel) as got:
                if not got:
                    raise Cancelled
                data = measure_track(src.path, self.registry, self.cancel)
            self._put(key, "track", data)
            return data
        except MeasureError as exc:
            return str(exc)
        finally:
            self._tick()

    def _album_unit(self, key: str, paths: list[Path], rate: int, ch: int) -> dict[str, Any] | str:
        try:
            with self.gate.slot(self.cancel) as got:
                if not got:
                    raise Cancelled
                data = measure_album(paths, rate, ch, self.registry, self.cancel)
            self._put(key, "album", data)
            return data
        except MeasureError as exc:
            return str(exc)
        finally:
            self._tick()

    def count_work(self, reqs: list[AlbumRequest]) -> int:
        """Measurements that are not cached (what the progress counts)."""
        keys: set[str] = set()
        for r in reqs:
            for src in self._needed(r):
                try:
                    k = track_key(*self._stat(src))
                except OSError:
                    continue
                if self._get(k) is None:
                    keys.add(k)
            if r.want_album:
                ak = self._album_cache_key(r)
                if ak is not None and self._get(ak) is None:
                    keys.add(ak)
        return len(keys)

    @staticmethod
    def _needed(r: AlbumRequest) -> list[RGSource]:
        return r.sources if r.want_album else [s for s in r.sources if s.track_id in r.wanted]

    def _album_format(self, r: AlbumRequest) -> tuple[int, int]:
        return (
            _common([s.sample_rate for s in r.sources if s.sample_rate > 0] or [44100]),
            _common([s.channels for s in r.sources if s.channels > 0] or [2]),
        )

    def _album_cache_key(self, r: AlbumRequest) -> str | None:
        try:
            files = [self._stat(s) for s in r.sources]
        except OSError:
            return None
        rate, ch = self._album_format(r)
        return album_key(files, rate, ch)

    def run(self, reqs: list[AlbumRequest]) -> list[AlbumResult]:
        """Measure what is missing from the cache (each file/album once) and build the results."""
        self._done = 0
        self._total = self.count_work(reqs)
        if self.on_progress and self._total:
            self.on_progress(0, self._total)

        # 1. tracks (a track shared by several requests is measured once)
        track_data: dict[str, dict[str, Any] | str] = {}
        todo: dict[str, RGSource] = {}
        stats: dict[tuple[int, str], str] = {}  # (album_id, rel) -> key
        errors: dict[tuple[int, str], str] = {}
        for r in reqs:
            for src in self._needed(r):
                try:
                    k = track_key(*self._stat(src))
                except OSError as exc:
                    errors[(r.album_id, src.rel)] = f"file non leggibile ({exc.strerror or exc})"
                    continue
                stats[(r.album_id, src.rel)] = k
                cached = self._get(k)
                if cached is not None:
                    track_data[k] = cached
                else:
                    todo.setdefault(k, src)
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            for k, res in zip(todo, pool.map(lambda kv: self._track_unit(kv[1], kv[0]), todo.items()), strict=True):
                track_data[k] = res
        if self.cancel.is_set():
            raise Cancelled

        # 2. albums
        album_jobs: dict[str, tuple[list[Path], int, int]] = {}
        album_keys: dict[int, str] = {}
        album_data: dict[str, dict[str, Any] | str] = {}
        for r in reqs:
            if not r.want_album:
                continue
            ak = self._album_cache_key(r)
            if ak is None:
                continue
            album_keys[r.album_id] = ak
            cached = self._get(ak)
            if cached is not None:
                album_data[ak] = cached
            elif ak not in album_jobs:
                rate, ch = self._album_format(r)
                album_jobs[ak] = ([s.path for s in r.sources], rate, ch)
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            for k, res in zip(
                album_jobs,
                pool.map(lambda kv: self._album_unit(kv[0], *kv[1]), album_jobs.items()),
                strict=True,
            ):
                album_data[k] = res
        if self.cancel.is_set():
            raise Cancelled

        # 3. results
        out: list[AlbumResult] = []
        for r in reqs:
            res = AlbumResult(r.album_id, r.name, "album" if r.want_album else "track")
            peaks: list[float] = []
            album_ok = r.want_album
            for src in self._needed(r):
                exported = src.track_id in r.wanted
                err = errors.get((r.album_id, src.rel))
                data = None
                if err is None:
                    data = track_data.get(stats[(r.album_id, src.rel)])
                    if isinstance(data, str):
                        err, data = data, None
                if err is not None or data is None:
                    if exported:
                        res.warnings.append(f"{src.rel}: calcolo ReplayGain non riuscito ({err})")
                    album_ok = False
                    continue
                silent = is_silent(data["i"], data["peak"])
                if silent:
                    if exported:
                        res.warnings.append(f"{src.rel}: traccia silenziosa, ReplayGain non scritto")
                    continue
                peaks.append(float(data["peak"]))
                if exported:
                    res.tracks[src.track_id] = (gain_db(data["i"]), float(data["peak"]))
            if r.want_album:
                ad = album_data.get(album_keys.get(r.album_id, ""))
                if not album_ok:
                    res.warnings.append(
                        "ReplayGain d'album non scritto: una o più tracce dell'album non sono state misurate"
                    )
                elif isinstance(ad, str) or ad is None:
                    res.warnings.append(f"ReplayGain d'album non calcolato ({ad or 'file non leggibile'})")
                elif ad["i"] is None or not peaks:
                    res.warnings.append("Album silenzioso: ReplayGain d'album non scritto")
                else:
                    res.album = (gain_db(ad["i"]), max(peaks))
            out.append(res)
        return out
