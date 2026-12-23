"""Verifica cartella (DESIGN 14.4): a read-only check of a folder under the export roots.

It replaces the history based export audit: nothing is compared with what the app remembers. For
every audio file under the chosen folder the job checks

* the audio decodes: ``flac -t`` for FLAC (which also compares the STREAMINFO MD5), a full ffmpeg
  decode for MP3, Opus and M4A, reporting every error ffmpeg prints;
* the required tags are there. The list comes from the ``check_required`` rules that are enabled in
  the Common pipeline (union of their ``tags``); with no such rule the default of the rule
  applies (``TITLE``, ``ARTIST``, ``ALBUM``);
* a cover exists: embedded in the file, or an image file next to it (the configured cover names);
* when the folder holds a ``flacflow.json``, the size and sha256 of every file it lists match
  (the manifest travels with the files, it is not memory of the app);
* when the folder holds ``.ffp`` / ``.md5`` checksum files (DESIGN 17.9), every line is checked: the
  STREAMINFO MD5 of each FLAC (``.ffp``) or the MD5 of each whole file (``.md5``); mismatches and
  missing files are reported.

The result is a report kept in memory (shown in the UI, downloadable as JSON). Files are only read.
Same shape as the integrity job: one background thread, the shared process gate bounds the
decoders, cancellable, SSE progress, a notification at the end when something is wrong.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import threading
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mutagen.flac import FLAC
from mutagen.id3 import ID3, ID3NoHeaderError
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from sqlalchemy import Engine
from sqlmodel import Session, select

from ..db.models import Rule
from ..i18n import LocalizedError, Msg, error_msg, os_msg, raw
from ..settings import Settings
from . import consistency, general
from .compare.tagscmp import read_tags
from .events import EventBus
from .export import checksums as cks
from .export import destinations as dst
from .export.mp3_encoder import ProcessRegistry
from .export.profiles import MANIFEST_NAME
from .export.verify import VerifyCancelled, VerifyError, _decoded_pcm_hash
from .export.verify import _run as run_cmd
from .history import streaminfo_md5
from .integrity import run_flac_test
from .media_input import LOCAL_AUDIO
from .procgate import ProcessGate

AUDIO_EXTS = {".flac": "flac", ".mp3": "mp3", ".opus": "opus", ".m4a": "aac"}
DEFAULT_REQUIRED = ["TITLE", "ARTIST", "ALBUM"]
IMAGE_EXTS = (".jpg", ".jpeg", ".png")
# ID3 frame that carries each tag name (anything else is looked up as a TXXX frame)
ID3_FRAMES = {
    "TITLE": "TIT2", "ARTIST": "TPE1", "ALBUM": "TALB", "ALBUMARTIST": "TPE2", "GENRE": "TCON",
    "COMPOSER": "TCOM", "DATE": "TDRC", "YEAR": "TDRC", "TRACKNUMBER": "TRCK", "DISCNUMBER": "TPOS",
    "COMMENT": "COMM", "LYRICS": "USLT", "ISRC": "TSRC", "COPYRIGHT": "TCOP", "LABEL": "TPUB",
}
MAX_ISSUES_FILES = 5000  # files kept in the report (problems first); the totals count them all


class FolderCheckBusy(LocalizedError):
    pass


class FolderCheckError(LocalizedError):
    pass


def required_tags(session: Session) -> tuple[list[str], str]:
    """``(tags, source)``: the union of the enabled ``check_required`` rules of the Common
    pipeline (``source`` = ``common``; a rule that follows the tag schema contributes the schema's required
    tags), or the rule's default list (``default``)."""
    from .tag_schema import get_schema, resolve_params

    schema = get_schema(session)
    out: list[str] = []
    found = False
    for r in session.exec(
        select(Rule).where(Rule.pipeline == "common", Rule.type == "check_required", Rule.enabled)  # type: ignore[arg-type]
    ).all():
        found = True
        for t in resolve_params(r.type, dict(r.params or {}), schema).get("tags", []):
            t = str(t).strip().upper()
            if t and t not in out:
                out.append(t)
    if found and out:
        return out, "common"
    return list(DEFAULT_REQUIRED), "default"


def safe_folder(settings: Settings, raw: str) -> Path:
    """An absolute container path of an existing folder inside an export root or a valid reference root
    (symlinks resolved)."""
    if not dst.is_absolute_path(raw) or ".." in Path(raw).parts:
        raise FolderCheckError(Msg("path.invalid"))
    p = Path(os.path.normpath(raw)).resolve()
    if not any(dst.inside(r.resolve(), p) for r in dst.readable_roots(settings)):
        raise FolderCheckError(Msg("fcheck.outside_roots"))
    if not p.is_dir():
        raise FolderCheckError(Msg("browse.folder_not_found"))
    return p


# ------------------------------------------------------------------ single file checks


def _sha256(path: Path, cancel: threading.Event) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            if cancel.is_set():
                raise InterruptedError
            h.update(chunk)
    return h.hexdigest()


def decode_check(
    path: Path, kind: str, registry: ProcessRegistry, cancel: threading.Event
) -> tuple[str, Any]:
    """``(status, message)``: ``ok`` / ``error`` (corrupt or undecodable) / ``warning``
    (a FLAC that decodes but has no MD5 to compare). Raises InterruptedError when cancelled."""
    if kind == "flac":
        res = run_flac_test(path, registry, cancel)
        if res.status == "ok":
            return "ok", None
        if res.status == "unverifiable":
            return "warning", res.message
        return "error", res.message
    try:
        rc, err, _, _ = run_cmd(
            ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", *LOCAL_AUDIO, "-i", str(path), "-vn", "-f", "null", "-"],
            registry, cancel,
        )
    except VerifyCancelled as exc:
        raise InterruptedError from exc
    except VerifyError as exc:
        return "error", error_msg(exc)
    if rc != 0 or err:
        return "error", (raw(err[-300:]) if err[-300:] else Msg("rg.ffmpeg_returned", rc=rc))
    return "ok", None


def missing_tags(path: Path, kind: str, required: list[str]) -> list[str]:
    """The required tags that are absent or empty."""
    frames = read_tags(path, kind)["frames"]
    missing: list[str] = []
    for tag in required:
        t = tag.upper()
        if kind == "mp3":
            pair = {"TRACKTOTAL": "TRCK", "DISCTOTAL": "TPOS"}.get(t)
            if pair and any(str(v).partition("/")[2].strip() for v in frames.get(pair, {}).get("values", [])):
                continue
            fid = ID3_FRAMES.get(t)
            vals = [
                v for k, e in frames.items()
                if (fid is not None and (k == fid or k.startswith(fid + ":"))) or k.upper() == f"TXXX:{t}"
                for v in e["values"]
            ]
        else:
            vals = list(frames.get(t, {}).get("values", []))
        if not any(str(v).strip() for v in vals):
            missing.append(t)
    return missing


def has_embedded_cover(path: Path, kind: str) -> bool:
    try:
        if kind == "flac":
            return bool(FLAC(path).pictures)
        if kind == "mp3":
            return bool(ID3(path).getall("APIC"))
        if kind == "opus":
            return any(str(k).upper() == "METADATA_BLOCK_PICTURE" for k, _ in (OggOpus(path).tags or []))
        return bool((MP4(path).tags or {}).get("covr"))
    except (ID3NoHeaderError, Exception):  # noqa: BLE001 - unreadable = no cover found
        return False


def folder_cover(folder: Path, names: list[str]) -> str | None:
    with contextlib.suppress(OSError):
        wanted = {n.casefold() for n in names}
        for e in sorted(os.scandir(folder), key=lambda e: e.name.casefold()):
            stem, ext = os.path.splitext(e.name)
            if e.is_file() and ext.lower() in IMAGE_EXTS and stem.casefold() in wanted:
                return e.name
    return None


def check_manifest(folder: Path, cancel: threading.Event) -> dict[str, Any]:
    """Compare the files a ``flacflow.json`` lists with what is on disk."""
    res: dict[str, Any] = {"present": True, "checked": 0, "ok": 0, "mismatched": [], "missing": [], "error": None}
    try:
        root = folder.resolve()
        manifest = folder / MANIFEST_NAME
        if not dst.inside(root, manifest.resolve()):
            raise ValueError
        doc = json.loads(manifest.read_text(encoding="utf-8"))
        files = doc["files"]
        if not isinstance(files, list) or not all(isinstance(item, dict) for item in files):
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        res["error"] = Msg("fcheck.manifest_unreadable", type=type(exc).__name__)
        return res
    for f in files:
        if cancel.is_set():
            raise InterruptedError
        rel = str(f.get("path", ""))
        p = (folder / rel)
        try:
            inside = dst.inside(root, p.resolve())
        except (RuntimeError, OSError, ValueError):
            inside = False
        if not inside or not rel or ".." in Path(rel).parts or Path(rel).is_absolute():
            res["mismatched"].append({"path": rel, "reason": Msg("fcheck.manifest_bad_path")})
            continue
        res["checked"] += 1
        if not p.is_file():
            res["missing"].append(rel)
            continue
        try:
            size = p.stat().st_size
            if size != f.get("size"):
                res["mismatched"].append({"path": rel, "reason": Msg("fcheck.manifest_size", got=size, want=f.get("size"))})
            elif _sha256(p, cancel) != f.get("sha256"):
                res["mismatched"].append({"path": rel, "reason": Msg("fcheck.manifest_sha")})
            else:
                res["ok"] += 1
        except OSError as exc:
            res["mismatched"].append({"path": rel, "reason": Msg("fcheck.unreadable_file", error=os_msg(exc))})
    return res


def check_checksum_file(path: Path, kind: str, cancel: threading.Event) -> dict[str, Any]:
    """Verify one ``.ffp`` / ``.md5`` file against the files it names (relative to its folder)."""
    folder = path.parent
    res: dict[str, Any] = {"kind": kind, "checked": 0, "ok": 0, "mismatched": [], "missing": [],
                           "ignored": 0, "error": None}
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        res["error"] = Msg("fcheck.checksum_unreadable", type=type(exc).__name__)
        return res
    entries, res["ignored"] = cks.parse(kind, text)
    if not entries:
        res["error"] = Msg("fcheck.checksum_empty")
        return res
    root = folder.resolve()
    for name, want in entries:
        if cancel.is_set():
            raise InterruptedError
        rel = name.replace("\\", "/")
        if not rel or rel.startswith("/") or ".." in Path(rel).parts:
            res["mismatched"].append({"path": name, "reason": Msg("fcheck.manifest_bad_path")})
            continue
        p = folder / rel
        res["checked"] += 1
        if not p.is_file() or not dst.inside(root, p.resolve()):
            res["missing"].append(rel)
            continue
        try:
            if kind == "ffp":
                got = streaminfo_md5(p)
                if got is None:
                    res["mismatched"].append({"path": rel, "reason": Msg("fcheck.checksum_no_md5")})
                    continue
            else:
                got = cks.file_md5(p, lambda: _raise_if(cancel))
            if got == want:
                res["ok"] += 1
            else:
                res["mismatched"].append({"path": rel, "reason": Msg("fcheck.checksum_differs")})
        except InterruptedError:
            raise
        except OSError as exc:
            res["mismatched"].append({"path": rel, "reason": Msg("fcheck.unreadable_file", error=os_msg(exc))})
    return res


def _raise_if(cancel: threading.Event) -> None:
    if cancel.is_set():
        raise InterruptedError


# ------------------------------------------------------------------ the job


@dataclass
class FolderCheckManager:
    settings: Settings
    engine: Engine
    bus: EventBus
    gate: ProcessGate | None = None
    registry: ProcessRegistry = field(default_factory=ProcessRegistry)
    on_event: Callable[[str, dict[str, Any]], None] | None = None
    _thread: threading.Thread | None = None
    _cancel: threading.Event = field(default_factory=threading.Event)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _start_lock: threading.Lock = field(default_factory=threading.Lock)
    _total: int = 0
    _done: int = 0
    _counts: Counter = field(default_factory=Counter)
    _folder: str = ""
    _active: bool = False
    _report: dict[str, Any] | None = None
    _consistency: bool = False
    _last_emit: float = 0.0

    def __post_init__(self) -> None:
        if self.gate is None:
            self.gate = ProcessGate(self.settings.max_encoders)

    # -------------------------------------------------------------- queries

    def is_running(self) -> bool:
        return self._active

    def progress(self) -> dict[str, Any]:
        with self._lock:
            return {
                "consistency": self._consistency, "running": self._active, "done": self._done, "total": self._total,
                "counts": dict(self._counts), "folder": self._folder,
                "has_report": self._report is not None,
                "report_id": self._report.get("started_at") if self._report else None,
            }

    def report(self) -> dict[str, Any] | None:
        with self._lock:
            return self._report

    # -------------------------------------------------------------- control

    def start(
        self, raw_path: str, *, duplicates: bool = False, comparison: consistency.Policy | None = None,
        on_finish: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        """Start a cancellable inventory. Its total is known only after traversal."""
        folder = safe_folder(self.settings, raw_path)
        with self._start_lock:
            if self.is_running():
                raise FolderCheckBusy(Msg("fcheck.busy"))
            with Session(self.engine) as s:
                required, source = required_tags(s)
                cover_names = general.get_cover_names(s)
            self._cancel = threading.Event()
            with self._lock:
                self._consistency = comparison is not None
                self._total, self._done, self._counts = 0, 0, Counter()
                self._folder, self._active, self._report = str(folder), True, None
            self._thread = threading.Thread(
                target=self._compare if comparison else self._run,
                args=(folder, comparison, self._cancel) if comparison else (folder, required, source, cover_names, self._cancel, duplicates, on_finish),
                name="folder-check", daemon=True,
            )
            self.bus.publish("foldercheck.started", {"total": 0})
            self._thread.start()

    def cancel(self, wait: bool = False) -> bool:
        running = self.is_running()
        self._cancel.set()
        self.registry.kill_all()
        t = self._thread
        if wait and t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=15)
        return running

    shutdown = cancel

    # -------------------------------------------------------------- internals

    def _collect(self, folder: Path, cancel: threading.Event) -> tuple[list[Path], list[Path], list[Path]]:
        files: list[Path] = []
        manifests: list[Path] = []
        sums: list[Path] = []
        def failed(exc: OSError) -> None:
            raise exc

        for dirpath, dirnames, filenames in os.walk(folder, followlinks=False, onerror=failed):
            _raise_if(cancel)
            dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
            for name in sorted(filenames):
                _raise_if(cancel)
                if name.startswith("."):
                    continue
                if name == MANIFEST_NAME:
                    manifests.append(Path(dirpath))
                elif os.path.splitext(name)[1].lower() in AUDIO_EXTS:
                    files.append(Path(dirpath) / name)
                    with self._lock:
                        self._counts["found"] += 1
                    self._emit()
                elif os.path.splitext(name)[1].lower().lstrip(".") in cks.KINDS:
                    sums.append(Path(dirpath) / name)
        return files, manifests, sums

    def _emit(self, force: bool = False) -> None:
        now = time.monotonic()
        if force or now - self._last_emit > 0.15:
            self._last_emit = now
            self.bus.publish("foldercheck.progress", self.progress())

    def _one(
        self, root: Path, path: Path, required: list[str], cover_names: list[str],
        folder_covers: dict[Path, str | None], cancel: threading.Event, duplicates: bool,
    ) -> dict[str, Any] | None:
        assert self.gate is not None
        kind = AUDIO_EXTS[path.suffix.lower()]
        rel = path.relative_to(root).as_posix()
        entry: dict[str, Any] = {"path": rel, "format": kind, "status": "ok", "issues": []}
        issues: list[dict[str, str]] = entry["issues"]
        with self.gate.slot(cancel) as got:
            if not got or cancel.is_set():
                return None
            try:
                # For non-FLAC files hashing already performs the full decode. Keep
                # flac -t as an independent check against the embedded STREAMINFO MD5.
                status, msg = ("ok", None) if duplicates and kind != "flac" else decode_check(path, kind, self.registry, cancel)
                if duplicates and status != "error":
                    digest, size = _decoded_pcm_hash(path, self.registry, cancel)
                    if size:
                        info = {"flac": FLAC, "mp3": MP3, "aac": MP4, "opus": OggOpus}[kind](path).info
                        rate = 48000 if kind == "opus" else info.sample_rate
                        entry["audio"] = {"rate": rate, "channels": info.channels, "pcm_sha256": digest}
            except (InterruptedError, VerifyCancelled):
                return None
            except Exception as exc:  # noqa: BLE001 - one odd file must not stop the check
                status, msg = "error", Msg("fcheck.check_failed", type=type(exc).__name__, error=str(exc))
        if status != "ok":
            issues.append({"kind": "decode" if status == "error" else "md5", "level": status,
                           "message": msg or Msg("fcheck.decode_failed")})
        try:
            miss = missing_tags(path, kind, required)
        except Exception as exc:  # noqa: BLE001
            issues.append({"kind": "tags", "level": "error", "message": Msg("restructure.tags_unreadable", type=type(exc).__name__)})
            miss = []
        if miss:
            issues.append({"kind": "tags", "level": "warning", "message": Msg("fcheck.tags_missing", tags=", ".join(miss))})
        if not has_embedded_cover(path, kind) and folder_covers.get(path.parent) is None:
            issues.append({"kind": "cover", "level": "error", "message": Msg("verify.cover_missing")})
        if any(i["level"] == "error" for i in issues):
            entry["status"] = "error"
        elif issues:
            entry["status"] = "warning"
        return entry

    def _compare(self, root: Path, policy: consistency.Policy, cancel: threading.Event) -> None:
        started = datetime.now(UTC)
        report = dict(consistency=True, folder=str(root), started_at=started.isoformat(),
                      policy=policy.snapshot, files=[], error=None)

        def progress(done: int) -> None:
            with self._lock:
                self._done = done
            self._emit()

        try:
            files, _, _ = self._collect(root, cancel)
            with self._lock:
                self._total = len(files)
            if not files:
                report["error"] = Msg("check.no_audio")
            report["files"] = consistency.scan(root, files, policy, cancel, progress)
        except InterruptedError:
            pass
        except Exception as exc:
            report["error"] = Msg("error.exception", type=type(exc).__name__, error=str(exc))
        report.update(cancelled=cancel.is_set(), finished_at=datetime.now(UTC).isoformat(), total=self._total)
        if cancel.is_set():
            report["files"] = []  # never mark partially checked copies as compliant
        with self._lock:
            self._report = report
            self._active = False
        self._emit(force=True)
        self.bus.publish("foldercheck.finished", {"cancelled": cancel.is_set()})

    def _run(
        self, root: Path,
        required: list[str], source: str, cover_names: list[str], cancel: threading.Event, duplicates: bool,
        on_finish: Callable[[dict[str, Any]], None] | None,
    ) -> None:
        started = datetime.now(UTC)
        results: list[dict[str, Any]] = []
        albums: list[dict[str, Any]] = []
        checksums: list[dict[str, Any]] = []
        error: Any = None
        files: list[Path] = []
        try:
            files, manifests, sums = self._collect(root, cancel)
            _raise_if(cancel)
            with self._lock:
                self._total = len(files)
            self._emit(force=True)
            if not files:
                error = Msg("check.no_audio")
            folder_covers = {}
            for d in {f.parent for f in files}:
                _raise_if(cancel)
                folder_covers[d] = folder_cover(d, cover_names)
            n = self.settings.integrity_workers
            with ThreadPoolExecutor(max_workers=n) as pool:
                for res in pool.map(
                    lambda p: self._one(root, p, required, cover_names, folder_covers, cancel, duplicates), files
                ):
                    if res is None:
                        continue
                    results.append(res)
                    with self._lock:
                        self._counts[res["status"]] += 1
                        self._done += 1
                    self._emit()
            for m in manifests:
                if cancel.is_set():
                    break
                info = check_manifest(m, cancel)
                albums.append({"folder": m.relative_to(root).as_posix() or ".", "manifest": info})
                bad = len(info["mismatched"]) + len(info["missing"]) + (1 if info["error"] else 0)
                with self._lock:
                    if bad:
                        self._counts["manifest_problems"] += bad
            for c in sums:
                if cancel.is_set():
                    break
                info = check_checksum_file(c, c.suffix.lower().lstrip("."), cancel)
                rel_dir = c.parent.relative_to(root).as_posix()
                checksums.append({"folder": rel_dir or ".", "file": c.name, **info})
                bad = len(info["mismatched"]) + len(info["missing"]) + (1 if info["error"] else 0)
                with self._lock:
                    if bad:
                        self._counts["checksum_problems"] += bad
        except InterruptedError:
            pass
        except Exception as exc:  # noqa: BLE001
            error = Msg("error.exception", type=type(exc).__name__, error=str(exc))
        cancelled = cancel.is_set()
        with self._lock:
            counts = dict(self._counts)
        results.sort(key=lambda r: ({"error": 0, "warning": 1, "ok": 2}[r["status"]], r["path"]))
        shown = [r for r in results if r["status"] != "ok"] + [r for r in results if r["status"] == "ok"]
        groups: dict[tuple[int, int, str], list[str]] = {}
        for item in results:
            if audio := item.get("audio"):
                key = (audio["rate"], audio["channels"], audio["pcm_sha256"])
                groups.setdefault(key, []).append(item["path"])
        report = {
            "duplicates": sorted(sorted(g) for g in groups.values() if len(g) > 1) if duplicates else None,
            "folder": str(root),
            "started_at": started.isoformat(),
            "finished_at": datetime.now(UTC).isoformat(),
            "cancelled": cancelled,
            "error": error,
            "required_tags": required,
            "required_tags_source": source,
            "totals": {
                "files": len(results),
                "ok": counts.get("ok", 0),
                "warnings": counts.get("warning", 0),
                "errors": counts.get("error", 0),
                "manifest_problems": counts.get("manifest_problems", 0),
                "checksum_problems": counts.get("checksum_problems", 0),
                "of": len(files),
            },
            "files": shown[:MAX_ISSUES_FILES],
            "truncated": max(0, len(shown) - MAX_ISSUES_FILES),
            "manifests": albums,
            "checksums": checksums,
        }
        if on_finish is not None:
            try:
                on_finish(report)
            except Exception:
                logging.getLogger(__name__).exception("recording folder check summary")
        with self._lock:
            self._report = report
            self._active = False
        self._emit(force=True)
        self.bus.publish("foldercheck.finished", {"cancelled": cancelled})
        problems = counts.get("error", 0) + counts.get("manifest_problems", 0) + counts.get("checksum_problems", 0)
        if problems and not cancelled and self.on_event is not None:
            with contextlib.suppress(Exception):  # a notification never disturbs the check
                self.on_event("audit_problems", {
                    "errors": counts.get("error", 0), "manifest": counts.get("manifest_problems", 0),
                    "checksum": counts.get("checksum_problems", 0),
                    "warnings": counts.get("warning", 0), "checked": len(results), "folder": str(root),
                })
