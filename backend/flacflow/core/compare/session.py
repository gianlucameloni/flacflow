"""Comparison session: references, matching, the background comparison job, the report."""

from __future__ import annotations

import contextlib
import os
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from sqlalchemy import Engine
from sqlmodel import Session, select

from ...db.models import Album, EncoderProfile, ExportProfile, Picture, Track, Workspace
from ...i18n import LocalizedError, LocalizedValueError, Msg, error_msg
from ...settings import Settings
from .. import replaygain as rgm
from .. import sources
from .. import tags as T
from ..events import EventBus
from ..export import destinations as dst
from ..export.artist_tags import destination_tags
from ..export.flac_writer import Cancelled, PictureSpec, write_flac
from ..export.images import prepare
from ..export.lossy_encoder import write_lossy
from ..export.mp3_encoder import ProcessRegistry, write_mp3
from ..export.profiles import DestinationConfig, Mp3Config, OpusConfig, get_intl_format
from ..export.verify import VerifyCancelled, _decoded_pcm_hash
from ..intl_compose import OriginalTagConflict
from ..paths import UnsafePathError
from ..procgate import ProcessGate
from ..summary import album_summary
from . import acoustic, covercmp, fmt, matching, tagscmp, verdict
from . import audio as audio_mod

SESSION_TTL = 24 * 3600
MAX_UPLOAD_BYTES = 300 * 1024 * 1024  # per file (the comparison upload route only)
MAX_SESSION_UPLOAD_BYTES = 2 * 1024**3  # all uploaded references of the session together
MAX_REFS = 500  # references per session (uploads and export files)
MAX_FOLDER_FILES = 1000
EXTS = (".mp3", ".flac", ".opus", ".m4a")
EXT_OF = {"mp3": "mp3", "flac": "flac", "opus": "opus", "aac": "m4a", "alac": "m4a"}  # temp output extension per format
PROFILE_KEY = {"mp3": "mp3", "flac": "flac", "opus": "opus", "aac": "opus", "alac": "opus"}  # destination block per format


class CompareError(LocalizedError):
    pass


class CompareBusy(CompareError):
    pass


def detect_format(path: Path) -> str:
    """"mp3" / "flac" / "opus" / "aac" (AAC in MP4) / "alac" (ALAC in MP4) by content (mutagen), whatever the extension says."""
    with open(path, "rb") as fh:
        head = fh.read(12)
    if head[:4] == b"fLaC":
        FLAC(path)
        return "flac"
    if head[:4] == b"OggS":
        OggOpus(path)  # raises for Vorbis, FLAC-in-Ogg...
        return "opus"
    if head[4:8] == b"ftyp":
        info = MP4(path).info
        if (info.codec or "").lower().startswith("alac"):
            return "alac"
        if not (info.codec or "").startswith("mp4a"):
            raise LocalizedValueError(Msg("cmp.mp4_codec", codec=info.codec or Msg("cmp.codec_unknown")))
        return "aac"
    if head[:3] == b"ID3" or head[:2] in (b"\xff\xfb", b"\xff\xfa", b"\xff\xf3", b"\xff\xf2", b"\xff\xe3"):
        MP3(path)
        return "mp3"
    MP3(path)  # an MP3 whose first frame is not at the start: let mutagen search
    return "mp3"


@dataclass
class Ref:
    id: str
    kind: str  # upload | export
    path: Path
    name: str
    display: str
    format: str
    size: int
    duration: float
    key: matching.Key
    info: dict[str, Any]
    track_id: int | None = None
    confidence: float = 0.0
    reason: str = ""
    candidates: list[int] = field(default_factory=list)
    included: bool = False
    manual: bool = False

    def view(self) -> dict[str, Any]:
        return {
            "id": self.id, "kind": self.kind, "name": self.name, "display": self.display,
            "format": self.format, "size": self.size, "duration": round(self.duration, 2),
            "info": self.info, "track_id": self.track_id, "confidence": self.confidence,
            "reason": self.reason, "candidates": self.candidates, "included": self.included,
            "manual": self.manual,
        }  # fmt: skip


@dataclass
class CompareSession:
    id: str
    dir: Path
    created: float = field(default_factory=time.time)
    touched: float = field(default_factory=time.time)
    refs: dict[str, Ref] = field(default_factory=dict)
    status: str = "idle"  # idle | running | done | cancelled | error
    message: str | None = None
    profile_id: int | None = None
    profile_name: str = ""
    progress: dict[str, Any] = field(default_factory=lambda: {"done": 0, "total": 0, "current": None, "stage": None})
    results: dict[str, dict[str, Any]] = field(default_factory=dict)
    finished_at: str | None = None


def _ref_info(path: Path, fmt_name: str) -> tuple[matching.Key, float, dict[str, Any]]:
    t = tagscmp.read_tags(path, fmt_name)["frames"]
    if fmt_name == "mp3":
        dur = float(MP3(path).info.length)
        pick = {"album": "TALB", "discnumber": "TPOS", "tracknumber": "TRCK", "title": "TIT2"}
        tags = {k: t[v]["values"] for k, v in pick.items() if v in t}
        extra = {"artist": (t.get("TPE1") or {}).get("values", [""])[0]}
    else:  # flac / opus / aac: tags already normalized to Vorbis-style names
        dur = float({"flac": FLAC, "opus": OggOpus, "aac": MP4, "alac": MP4}[fmt_name](path).info.length)
        tags = {k: v["values"] for k, v in t.items()}
        extra = {"artist": (t.get("ARTIST") or {}).get("values", [""])[0]}
    key = matching.key_from_tags(tags, dur)
    raw = {k: (v[0] if v else "") for k, v in tags.items()}
    info = {
        "title": raw.get("title") or raw.get("TITLE", ""), "album": raw.get("album") or raw.get("ALBUM", ""),
        "track": raw.get("tracknumber") or raw.get("TRACKNUMBER", ""),
        "disc": raw.get("discnumber") or raw.get("DISCNUMBER", ""), **extra,
    }  # fmt: skip
    return key, dur, info


class CompareManager:
    def __init__(self, settings: Settings, engine: Engine, bus: EventBus, gate: ProcessGate) -> None:
        self.settings, self.engine, self.bus, self.gate = settings, engine, bus, gate
        self.session: CompareSession | None = None
        self.registry = ProcessRegistry()
        self._lock = threading.RLock()
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------ lifecycle
    @property
    def root(self) -> Path:
        return self.settings.config / "tmp" / "compare"

    def purge_stale(self, all_: bool = False) -> int:
        """Delete session directories older than the TTL (``all_``: every one, at startup when no
        in-memory session can own them)."""
        n = 0
        if not self.root.is_dir():
            return 0
        keep = self.session.dir.name if self.session else None
        for d in self.root.iterdir():
            if d.name == keep:
                continue
            try:
                old = time.time() - d.stat().st_mtime > SESSION_TTL
            except OSError:
                continue
            if all_ or old:
                shutil.rmtree(d, ignore_errors=True)
                n += 1
        return n

    def current(self) -> CompareSession | None:
        with self._lock:
            s = self.session
            if s is not None and time.time() - s.touched > SESSION_TTL and not self.is_running():
                self.discard()
                return None
            return s

    def ensure(self) -> CompareSession:
        with self._lock:
            s = self.current()
            if s is None:
                self.purge_stale()
                sid = uuid.uuid4().hex[:16]
                d = self.root / sid
                (d / "refs").mkdir(parents=True, exist_ok=True)
                s = self.session = CompareSession(sid, d)
            s.touched = time.time()
            return s

    def is_running(self) -> bool:
        t = self._thread
        return t is not None and t.is_alive()

    def cancel(self) -> bool:
        running = self.is_running()
        if running:
            self._cancel.set()
            self.registry.kill_all()
        return running

    def discard(self) -> None:
        with self._lock:
            if self.is_running():
                self.cancel()
                t = self._thread
                if t is not None:
                    t.join(timeout=30)
            s, self.session = self.session, None
            if s is not None:
                shutil.rmtree(s.dir, ignore_errors=True)
            self.bus.publish("compare.changed", {})

    def shutdown(self) -> None:
        self.cancel()
        t = self._thread
        if t is not None:
            t.join(timeout=10)
        with contextlib.suppress(Exception):
            self.discard()

    # ------------------------------------------------------------ browsing / references
    def _roots(self) -> list[Path]:
        return [r.resolve() for r in dst.readable_roots(self.settings)]

    def _scope_roots(self, scope: str) -> list[Path]:
        if scope == "reference":
            return [r.resolve() for r in dst.effective_reference_roots(self.settings)]
        return [r.resolve() for r in self.settings.allowed_roots]

    def safe_export_path(self, raw: str, roots: list[Path] | None = None) -> Path:
        """An absolute container path inside an export or reference root (symlinks resolved)."""
        if not dst.is_absolute_path(raw) or ".." in Path(raw).parts:
            raise CompareError(Msg("path.invalid"))
        p = Path(os.path.normpath(raw)).resolve()
        if not any(dst.inside(r, p) for r in (roots if roots is not None else self._roots())):
            raise CompareError(Msg("fcheck.outside_roots"))
        return p

    def browse(self, path: str, scope: str = "export") -> dict[str, Any]:
        """Read-only listing; ``scope`` ``export`` (export roots) or ``reference`` (valid
        reference roots, DESIGN 14.13)."""
        roots = self._scope_roots(scope)
        if not path.strip():
            return {"path": "", "parent": None, "is_root": False,
                    "entries": [{"name": str(r), "path": str(r), "dir": True, "size": 0} for r in roots]}  # fmt: skip
        p = self.safe_export_path(path, roots)
        if not p.is_dir():
            raise FileNotFoundError(str(p))
        entries = []
        for e in sorted(os.scandir(p), key=lambda e: (not e.is_dir(), e.name.casefold())):
            if e.name.startswith("."):
                continue
            child = Path(e.path).resolve()
            if not any(dst.inside(r, child) for r in roots):
                continue
            if e.is_dir():
                entries.append({"name": e.name, "path": str(p / e.name), "dir": True, "size": 0})
            elif e.name.lower().endswith(EXTS):
                entries.append({"name": e.name, "path": str(p / e.name), "dir": False, "size": e.stat().st_size})
        is_root = p in roots
        return {"path": str(p), "parent": None if is_root else str(p.parent), "is_root": is_root, "entries": entries}

    def add_export(self, paths: list[str]) -> dict[str, Any]:
        s = self.ensure()
        self._not_running()
        files: list[Path] = []
        for raw in paths:
            p = self.safe_export_path(raw)
            if p.is_dir():
                for q in sorted(p.rglob("*")):
                    if q.name.startswith(".") or not q.is_file() or not q.name.lower().endswith(EXTS):
                        continue
                    if any(part.startswith(".") for part in q.relative_to(p).parts):
                        continue
                    if not any(dst.inside(r, q.resolve()) for r in self._roots()):
                        continue
                    files.append(q.resolve())
            elif p.is_file() and p.name.lower().endswith(EXTS):
                files.append(p)
            else:
                raise CompareError(Msg("cmp.only_audio_files", name=p.name))
        if len(files) > MAX_FOLDER_FILES:
            raise CompareError(Msg("cmp.too_many_files", n=len(files), max=MAX_FOLDER_FILES))
        added, skipped = 0, []
        have = {r.path for r in s.refs.values() if r.kind == "export"}
        if len(s.refs) + len([f for f in files if f not in have]) > MAX_REFS:
            raise CompareError(Msg("cmp.too_many_refs", max=MAX_REFS))
        for f in files:
            if f in have:
                continue
            try:
                self._register(s, "export", f, f.name, self._display(f))
                added += 1
            except Exception as exc:  # noqa: BLE001
                skipped.append({"name": f.name, "error": error_msg(exc)})
        return {"added": added, "skipped": skipped}

    def _display(self, f: Path) -> str:
        for r in self._roots():
            if dst.inside(r, f):
                return str(f.relative_to(r.parent)) if r.parent != r else str(f)
        return f.name

    def upload_target(self, name: str) -> tuple[str, Path]:
        s = self.ensure()
        self._not_running()
        ext = Path(name).suffix.lower()
        if ext not in EXTS:
            raise CompareError(Msg("cmp.only_audio_ext"))
        if len(s.refs) >= MAX_REFS:
            raise CompareError(Msg("cmp.too_many_refs", max=MAX_REFS))
        if self.uploaded_bytes() >= MAX_SESSION_UPLOAD_BYTES:
            raise CompareError(Msg("cmp.upload_full"))
        rid = uuid.uuid4().hex[:12]
        return rid, s.dir / "refs" / f"{rid}{ext}"

    def uploaded_bytes(self) -> int:
        """Bytes of the uploaded references held by the session."""
        s = self.current()
        return sum(r.size for r in s.refs.values() if r.kind == "upload") if s else 0

    def finish_upload(self, rid: str, path: Path, name: str) -> Ref:
        s = self.ensure()
        try:
            return self._register(s, "upload", path, Path(name).name, Path(name).name, rid)
        except Exception as exc:
            path.unlink(missing_ok=True)
            raise CompareError(Msg("cmp.invalid_audio", name=Path(name).name, error=error_msg(exc))) from exc

    def _register(self, s: CompareSession, kind: str, path: Path, name: str, display: str, rid: str | None = None) -> Ref:
        f = detect_format(path)
        key, dur, info = _ref_info(path, f)
        ref = Ref(rid or uuid.uuid4().hex[:12], kind, path, name, display, f, path.stat().st_size, dur, key, info)
        s.refs[ref.id] = ref
        s.status = "idle" if s.status in ("done", "cancelled", "error") else s.status
        s.results.clear()
        return ref

    def remove(self, rid: str) -> None:
        s = self.ensure()
        self._not_running()
        ref = s.refs.pop(rid, None)
        if ref is None:
            raise CompareError(Msg("cmp.ref_not_found"))
        if ref.kind == "upload":
            ref.path.unlink(missing_ok=True)  # only our own copy; export files are never touched
        s.results.pop(rid, None)

    def _not_running(self) -> None:
        if self.is_running():
            raise CompareBusy(Msg("cmp.busy"))

    # ------------------------------------------------------------ matching
    def workspace_keys(self, session: Session, ws: Workspace) -> list[tuple[int, matching.Key]]:
        rows = session.exec(select(Track).where(Track.workspace_id == ws.id)).all()
        return [(t.id, matching.key_from_tags(t.current_tags, t.duration)) for t in rows if t.id is not None]

    def auto_match(self, session: Session, ws: Workspace, only_unmanual: bool = True) -> None:
        s = self.ensure()
        tracks = self.workspace_keys(session, ws)
        pend = [(r.id, r.key) for r in s.refs.values() if not (only_unmanual and r.manual)]
        taken = {r.track_id for r in s.refs.values() if r.manual and r.track_id is not None}
        res = matching.match_all(pend, [t for t in tracks if t[0] not in taken])
        for rid, m in res.items():
            r = s.refs[rid]
            r.track_id, r.confidence, r.reason, r.candidates = m["track_id"], m["confidence"], m["reason"], m["candidates"]
            r.included = r.track_id is not None and r.confidence >= matching.MIN_AUTO_CONFIDENCE

    def match_audio(self, ws_id: int) -> CompareSession:
        with self._lock:
            s = self.ensure()
            self._not_running()
            refs = [r for r in s.refs.values() if not r.manual]
            if not refs:
                raise CompareError(Msg("cmp.no_pairs"))
            s.status, s.message, s.finished_at = "running", None, None
            s.progress = {"done": 0, "total": len(refs), "current": None, "stage": Msg("cmp.audio_search")}
            self._cancel.clear()
            self._thread = threading.Thread(target=self._match_audio, args=(s, refs, ws_id), daemon=True)
            self._thread.start()
            self.bus.publish("compare.started", {})
            return s

    def _match_audio(self, s: CompareSession, refs: list[Ref], ws_id: int) -> None:
        def read(path: Path):
            self._check_cancel()
            s.progress["current"] = path.name
            self._emit(s)
            with self.gate.slot(self._cancel) as got:
                if not got:
                    raise Cancelled
                result = acoustic.fingerprint(path, self.registry, self._cancel)
            s.progress["done"] += 1
            return result

        try:
            taken = {r.track_id for r in s.refs.values() if r.manual}
            with Session(self.engine) as db:
                tracks = [(t.id, t.rel_path, t.duration) for t in db.exec(
                    select(Track).where(Track.workspace_id == ws_id)
                ) if t.id not in taken and any(abs(r.duration - t.duration) <= 1.5 for r in refs)]
            s.progress["total"] += len(tracks)
            signatures = {r.id: read(r.path) for r in refs}
            scores: dict[str, list[tuple[float, int]]] = {r.id: [] for r in refs}
            for tid, rel_path, duration in tracks:
                sample = read(sources.resolve_source(self.settings, rel_path))
                if sample is None or tid is None:
                    continue
                for r in refs:
                    self._check_cancel()
                    ref = signatures[r.id]
                    if ref is not None and abs(duration - r.duration) <= 1.5:
                        score = acoustic.similarity(sample, ref)
                        if score >= 0.85:
                            scores[r.id].append((score, tid))
            # Apply only complete results. Never assign one workspace track to two references.
            picks = {}
            for rid, choices in scores.items():
                choices.sort(reverse=True)
                if choices and choices[0][0] >= 0.95 and (len(choices) == 1 or choices[0][0] - choices[1][0] >= 0.04):
                    picks[rid] = choices[0][1]
            self._check_cancel()
            s.results.clear()
            for r in refs:
                tid = picks.get(r.id)
                r.track_id = tid if tid is not None and list(picks.values()).count(tid) == 1 else None
                r.included = False
                r.candidates = [i for _, i in scores[r.id][:5]]
                r.confidence = scores[r.id][0][0] if r.track_id is not None else 0.0
                r.reason = Msg("cmp.audio_suggestion") if r.track_id is not None else Msg("cmp.audio_uncertain")
            s.status = "idle"
        except (Cancelled, InterruptedError):
            s.status, s.message = "cancelled", Msg("export.item_cancelled")
        except Exception as exc:  # noqa: BLE001
            s.status, s.message = "error", error_msg(exc)
        finally:
            s.progress.update(current=None, stage=None)
            self.bus.publish("compare.finished", {"status": s.status})

    def override(self, rid: str, track_id: int | None, included: bool | None) -> Ref:
        s = self.ensure()
        self._not_running()
        r = s.refs.get(rid)
        if r is None:
            raise CompareError(Msg("cmp.ref_not_found"))
        if track_id is not None:
            r.track_id, r.manual, r.confidence, r.reason = track_id, True, 1.0, Msg("cmp.match_manual")
            r.included = True
            for o in s.refs.values():  # a track belongs to one reference
                if o is not r and o.track_id == track_id:
                    o.track_id, o.included, o.confidence, o.reason = None, False, 0.0, Msg("cmp.match_reassigned")
        elif track_id is None and included is None:
            r.track_id, r.manual, r.included, r.confidence, r.reason = None, True, False, 0.0, Msg("cmp.match_manual_none")
        if included is not None:
            r.included = bool(included) and r.track_id is not None
        s.results.clear()
        return r

    # ------------------------------------------------------------ run
    def start(self, profile_id: int | None, ws_id: int) -> CompareSession:
        with self._lock:
            s = self.ensure()
            self._not_running()
            pairs = [r for r in s.refs.values() if r.included and r.track_id is not None]
            if not pairs:
                raise CompareError(Msg("cmp.no_pairs"))
            with Session(self.engine) as db:
                prof = db.get(ExportProfile, profile_id) if profile_id else db.exec(select(ExportProfile).order_by("id")).first()  # type: ignore[arg-type]
                if prof is None:
                    raise CompareError(Msg("cmp.no_profile"))
                flac, mp3 = DestinationConfig(**prof.flac), Mp3Config(**prof.mp3)
                opus_raw = dict(prof.opus or {})
                # the third destination serves one codec at a time: a reference of the other codec
                # is compared against that codec with the destination's cover / ReplayGain options
                cfgs: dict[str, DestinationConfig] = {"flac": flac, "mp3": mp3}
                for codec in ("opus", "aac", "alac"):
                    raw = opus_raw if opus_raw.get("codec", "opus") == codec else {
                        **{k: v for k, v in opus_raw.items() if k not in ("mode", "bitrate", "aac_quality")},
                        "codec": codec}
                    cfgs[codec] = OpusConfig(**raw)
                enc = None
                if any(r.format == "mp3" for r in pairs):
                    enc = db.get(EncoderProfile, mp3.encoder_profile_id) if mp3.encoder_profile_id else None
                    if enc is None:
                        raise CompareError(Msg("cmp.no_encoder"))
                    if not mp3.supports_artist_mode(enc.id3_version):
                        raise CompareError(Msg("profile.artist_requires_v24"))
                    enc = EncoderProfile(
                        name=enc.name, mode=enc.mode, vbr_quality=enc.vbr_quality, min_bitrate=enc.min_bitrate,
                        max_bitrate=enc.max_bitrate, bitrate=enc.bitrate, crc=enc.crc,
                        id3_version=enc.id3_version, id3v1=enc.id3v1,
                    )  # fmt: skip
                s.profile_id, s.profile_name = prof.id, prof.name
            shutil.rmtree(s.dir / "out", ignore_errors=True)
            shutil.rmtree(s.dir / "work", ignore_errors=True)
            (s.dir / "out").mkdir(parents=True, exist_ok=True)
            s.results.clear()
            s.status, s.message, s.finished_at = "running", None, None
            s.progress = {"done": 0, "total": len(pairs), "current": None, "stage": Msg("cmp.stage_prepare")}
            self._cancel.clear()
            self._thread = threading.Thread(
                target=self._run, args=(s, pairs, cfgs, enc, ws_id), name="compare-run", daemon=True
            )
            self._thread.start()
            self.bus.publish("compare.started", {})
            return s

    def _emit(self, s: CompareSession) -> None:
        self.bus.publish("compare.progress", {"status": s.status, **s.progress})

    def _check_cancel(self) -> None:
        if self._cancel.is_set():
            raise Cancelled

    def _run(self, s: CompareSession, pairs: list[Ref], cfgs: dict[str, DestinationConfig],
             enc: EncoderProfile | None, ws_id: int) -> None:  # fmt: skip
        try:
            with Session(self.engine) as db:
                tracks = {t.id: t for t in db.exec(select(Track).where(Track.workspace_id == ws_id)).all()}
                pics = {p.hash: p for p in db.exec(select(Picture)).all()}
                intl_format = get_intl_format(db)
                albums = {a.id: a for a in db.exec(select(Album).where(Album.workspace_id == ws_id)).all()}
                by_album: dict[int, list[Track]] = {}
                for t in tracks.values():
                    by_album.setdefault(t.album_id, []).append(t)
                names = {}
                for aid, a in albums.items():
                    sm = album_summary(a, by_album.get(aid, []))
                    names[aid] = f"{sm['artist'] or '?'} — {sm['name'] or sm['folder_name']}"
                for t in tracks.values():  # detach from the session
                    db.expunge(t)
            # the workspace may have changed since the matches were made: re-validate them now
            stale = [r for r in pairs if r.track_id not in tracks]
            for r in stale:
                r.included = False  # excluded for the next runs too
            rgres = self._replaygain(s, [r for r in pairs if r not in stale], tracks, by_album, names, cfgs)
            for i, ref in enumerate(pairs):
                self._check_cancel()
                s.progress.update(done=i, current=ref.name, stage=Msg("cmp.stage_compare"))
                self._emit(s)
                if ref in stale:
                    s.results[ref.id] = {
                        "error": Msg("cmp.stale_track"),
                        "verdict": {"verdict": "error", "label": Msg("cmp.verdict.excluded"), "audio_causes": [], "metadata_causes": []},
                    }
                    s.progress["done"] = i + 1
                    self._emit(s)
                    continue
                t = tracks[ref.track_id]
                try:
                    s.results[ref.id] = self._compare_one(s, ref, t, cfgs[ref.format], enc, pics, rgres, intl_format)
                except (Cancelled, InterruptedError, VerifyCancelled):
                    raise Cancelled from None
                except Exception as exc:  # noqa: BLE001
                    if isinstance(exc, (audio_mod.AudioCompareError, OriginalTagConflict)):
                        msg = error_msg(exc)
                    else:
                        msg = Msg("error.exception", type=type(exc).__name__, error=str(exc)[:400])
                    s.results[ref.id] = {"error": msg,
                                         "verdict": {"verdict": "error", "label": Msg("cmp.verdict.error"), "audio_causes": [], "metadata_causes": []}}  # fmt: skip
                s.progress["done"] = i + 1
                self._emit(s)
            s.status = "done"
        except (Cancelled, InterruptedError):
            s.status, s.message = "cancelled", Msg("export.item_cancelled")
        except Exception as exc:  # noqa: BLE001
            s.status, s.message = "error", Msg("error.exception", type=type(exc).__name__, error=str(exc)[:400])
        finally:
            s.finished_at = datetime.now(UTC).isoformat(timespec="seconds")
            s.progress.update(current=None, stage=None)
            shutil.rmtree(s.dir / "work", ignore_errors=True)
            self.bus.publish("compare.finished", {"status": s.status})

    def _replaygain(self, s, pairs, tracks, by_album, names, cfgs):  # noqa: ANN001, ANN202
        wanted: dict[int, set[int]] = {}
        album_mode: set[int] = set()
        for r in pairs:
            mode = cfgs[r.format].replaygain
            if mode == "off":
                continue
            t = tracks[r.track_id]
            wanted.setdefault(t.album_id, set()).add(t.id)
            if mode == "album":
                album_mode.add(t.album_id)
        if not wanted:
            return {}
        s.progress["stage"] = "ReplayGain"
        self._emit(s)
        reqs = []
        for aid, ids in wanted.items():
            srcs = [
                rgm.RGSource(t.id, t.rel_path, sources.resolve_source(self.settings, t.rel_path), t.sample_rate, t.channels)
                for t in sorted(by_album[aid], key=lambda t: t.position)
            ]
            reqs.append(rgm.AlbumRequest(aid, names.get(aid, ""), srcs, ids, aid in album_mode))
        calc = rgm.ReplayGainCalculator(self.engine, self.gate, self.registry, self._cancel, None, max(1, self.settings.max_encoders))
        return {r.album_id: r for r in calc.run(reqs)}

    def _compare_one(self, s, ref: Ref, t: Track, dcfg: DestinationConfig, enc, pics, rgres, intl_format: str) -> dict[str, Any]:  # noqa: ANN001
        src = sources.resolve_source(self.settings, t.rel_path)
        tags = destination_tags(t.current_tags, dcfg, intl_format, enc.id3_version if enc else "2.4")
        if dcfg.replaygain != "off":
            res = rgres.get(t.album_id)
            if res is None:
                tags = rgm.strip_replaygain(tags)
            elif ref.format == "opus":  # RFC 7845: R128_* gains instead of REPLAYGAIN_*
                tags = rgm.apply_r128(tags, dcfg.replaygain, res.tracks.get(t.id), res.album)
            else:
                tags = rgm.apply_replaygain(tags, dcfg.replaygain, res.tracks.get(t.id), res.album)
        opts = dcfg.embedded_options()
        specs = []
        for r in t.current_pictures:
            p = pics.get(r["hash"])
            if p is not None:
                data = (self.settings.pictures_dir / f"{p.hash}.{p.ext}").read_bytes()
                specs.append(PictureSpec(data, p.mime, int(r.get("type", 3)), r.get("description", ""), p.hash))
        ours = s.dir / "out" / f"{ref.id}.{EXT_OF[ref.format]}"
        s.progress["stage"] = Msg("cmp.stage_export")
        with self.gate.slot(self._cancel) as got:
            if not got:
                raise Cancelled
            if ref.format == "flac":
                write_flac(src, ours, tags, specs, opts, check_cancel=self._check_cancel)
            else:
                front = next((x for x in specs if x.pic_type == T.FRONT_COVER), specs[0] if specs else None)
                prepared = prepare(front.data, front.mime, opts, front.cache_key) if front else None
                if ref.format in ("opus", "aac", "alac"):
                    assert isinstance(dcfg, OpusConfig)
                    write_lossy(src, ours, tags, prepared, dcfg, t.sample_rate, t.channels,
                                registry=self.registry, check_cancel=self._check_cancel,
                                bit_depth=t.bit_depth)  # fmt: skip
                else:
                    write_mp3(src, ours, tags, prepared, enc, t.sample_rate, t.channels,
                              registry=self.registry, check_cancel=self._check_cancel)  # fmt: skip
            s.progress["stage"] = Msg("cmp.stage_format")
            self._emit(s)
            summary = {"mp3": fmt.mp3_summary, "flac": fmt.flac_summary, "opus": fmt.opus_summary,
                       "aac": fmt.aac_summary, "alac": fmt.alac_summary}[ref.format]  # fmt: skip
            f = fmt.compare_format(summary(ref.path), summary(ours))
            tg = tagscmp.compare_tags(tagscmp.read_tags(ref.path, ref.format), tagscmp.read_tags(ours, ref.format))
            cv = covercmp.compare_covers(covercmp.extract_cover(ref.path, ref.format), covercmp.extract_cover(ours, ref.format))
            s.progress["stage"] = Msg("cmp.stage_audio")
            self._emit(s)
            au: dict[str, Any] = {}
            if ref.format == "flac":
                a, b = f["ref"].get("md5"), f["ours"].get("md5")
                au["md5_equal"] = bool(a and b and a == b)
            if ref.format == "alac":
                # lossless reference: the exact test is the decoded PCM (any depth, 32-bit samples)
                a, _ = _decoded_pcm_hash(ref.path, self.registry, self._cancel)
                b, _ = _decoded_pcm_hash(ours, self.registry, self._cancel)
                au["pcm_equal"] = a == b
            if ref.format == "alac" and au.get("pcm_equal"):
                pass  # identical PCM: no fidelity metrics needed
            elif ref.format != "flac" or not au.get("md5_equal"):
                au.update(audio_mod.analyse_pcm(
                    src, ref.path, ours, s.dir / "work" / ref.id, t.sample_rate, t.channels, self.registry, self._cancel,
                    # a FLAC reference with a different audio MD5 is judged on fidelity metrics
                    # only (SNR, null residual, spectra): no need for the native hi-res rate,
                    # so the encoder's rule (<= 48 kHz) keeps the temp files small
                    seconds=t.duration,
                ))  # fmt: skip
        v = verdict.decide(ref.format, f, tg, cv, au)
        return {"format": f, "tags": tg, "cover": cv, "audio": au, "verdict": v}

    # ------------------------------------------------------------ report / covers
    def cover_bytes(self, rid: str, side: str) -> tuple[bytes, str]:
        s = self.current()
        if s is None or rid not in s.refs:
            raise CompareError(Msg("cmp.ref_not_found"))
        ref = s.refs[rid]
        path = ref.path if side == "ref" else s.dir / "out" / f"{rid}.{EXT_OF[ref.format]}"
        if not path.is_file():
            raise CompareError(Msg("cmp.file_unavailable"))
        c = covercmp.extract_cover(path, ref.format)
        if c is None:
            raise CompareError(Msg("cover.none"))
        return c["data"], c["mime"] or "image/jpeg"

    def track_label(self, session: Session, ids: list[int]) -> dict[int, dict[str, Any]]:
        out = {}
        for t in session.exec(select(Track).where(Track.id.in_(ids))).all():  # type: ignore[union-attr]
            g = lambda k, t=t: (T.get_first(t.current_tags, k) or "")  # noqa: E731
            out[t.id] = {"id": t.id, "title": g("TITLE"), "album": g("ALBUM"), "artist": g("ARTIST"),
                         "disc": g("DISCNUMBER"), "track": g("TRACKNUMBER"), "rel_path": t.rel_path}  # fmt: skip
        return out

    def state(self, session: Session | None) -> dict[str, Any]:
        s = self.current()
        if s is None:
            return {"exists": False, "refs": [], "status": "idle"}
        labels = self.track_label(session, [r.track_id for r in s.refs.values() if r.track_id]) if session else {}
        refs = []
        for r in s.refs.values():
            v = r.view()
            v["track"] = labels.get(r.track_id) if r.track_id else None
            res = s.results.get(r.id)
            v["verdict"] = res["verdict"]["verdict"] if res else None
            refs.append(v)
        return {
            "exists": True, "id": s.id, "status": s.status, "message": s.message, "refs": refs,
            "profile_id": s.profile_id, "profile_name": s.profile_name, "progress": s.progress,
            "created": datetime.fromtimestamp(s.created, UTC).isoformat(timespec="seconds"),
            "expires_hours": round(max(0.0, SESSION_TTL - (time.time() - s.touched)) / 3600, 1),
            "has_results": bool(s.results) and s.status != "running",
        }  # fmt: skip

    def report(self, session: Session | None) -> dict[str, Any]:
        s = self.current()
        if s is None:
            raise CompareError(Msg("cmp.no_session"))
        labels = self.track_label(session, [r.track_id for r in s.refs.values() if r.track_id]) if session else {}
        items = []
        for r in s.refs.values():
            res = s.results.get(r.id)
            if res is None:
                continue
            v = dict(res["verdict"])
            v["audio"], v["metadata"] = verdict.axes(v)
            items.append({
                "ref_id": r.id, "name": r.name, "display": r.display, "kind": r.format, "size": r.size,
                "match": {"track": labels.get(r.track_id), "confidence": r.confidence, "reason": r.reason, "manual": r.manual},
                **res, "verdict": v,
            })  # fmt: skip
        return {
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "profile": {"id": s.profile_id, "name": s.profile_name},
            "status": s.status,
            "thresholds": {
                "snr_tolerance_db": verdict.SNR_TOLERANCE_DB, "lufs_tolerance": verdict.LUFS_TOLERANCE,
                "snr_tolerance_aac_db": verdict.CODEC_TOLERANCES["aac"][0],
                "lufs_tolerance_aac": verdict.CODEC_TOLERANCES["aac"][1],
                "snr_tolerance_opus_db": verdict.CODEC_TOLERANCES["opus"][0],
                "lufs_tolerance_opus": verdict.CODEC_TOLERANCES["opus"][1],
                "bitrate_tolerance_pct": fmt.BITRATE_TOLERANCE_PCT,
                "title_ratio": matching.TITLE_RATIO, "duration_tolerance_s": matching.DURATION_TOLERANCE,
                "alignment_max_lag_samples": audio_mod.MAX_LAG, "cover_similar_distance": covercmp.SIMILAR_DISTANCE,
            },  # fmt: skip
            "summary": verdict.album_summary(items),
            "items": items,
        }


__all__ = ["CompareBusy", "CompareError", "CompareManager", "UnsafePathError"]
