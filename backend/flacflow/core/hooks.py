"""Command after export (DESIGN 17.10): scripts the administrator placed in ``<config>/hooks``.

Security model (every rule is enforced here, not in the UI):

* The only thing that ever runs is a regular, executable file that sits *directly* in the hooks
  folder, whose name matches ``NAME_RE``; symbolic links, sub-folders and anything else are ignored.
  The API lists them and stores per-script settings (which destinations, timeout, automatic runs).
  It never accepts a command, a path or arguments: the settings model forbids unknown fields and a
  script name is only valid when it is one of the listed files.
* The process is started without a shell, with an argv of exactly one element (the script's
  absolute path), in a new session / process group, with a minimal environment, as the user the app
  runs as. When that user is root (euid 0) nothing runs and the report says so.
* It starts after a run finished with status ``done`` (same trigger point as the media servers),
  in a background thread: it never delays or fails the export. A timeout kills the whole process
  group. The last 4 KB of stdout + stderr and the exit code go to the run report; a failure is a
  warning and a ``hook_failed`` notification.

``FLACFLOW_RESULT`` is the path of a JSON file in a temporary folder under ``<config>/tmp``,
removed when the script ends:

.. code-block:: json

    {"schema": 1, "event": "export_done", "run_id": 7, "profile": "Standard", "automatic": false,
     "started_at": "...", "finished_at": "...",
     "destinations": [{"id": "flac", "label": "FLAC", "base_path": "/export/flac",
        "albums": [{"album_id": 3, "name": "Artist - Album", "folder": "Artist/Album",
                    "folder_absolute": "/export/flac/Artist/Album",
                    "files": [{"kind": "track", "path": "Artist/Album/01. T.flac",
                               "absolute": "/export/flac/Artist/Album/01. T.flac",
                               "status": "verified"}]}]}]}
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import posixpath
import re
import shutil
import signal
import stat
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Engine
from sqlmodel import Session, col, select

from ..db.models import ExportItem, ExportRun, utcnow
from ..i18n import LocalizedValueError, Msg
from ..settings import Settings
from .events import EventBus
from .export.profiles import DESTINATIONS, dest_label, get_setting, set_setting
from .notifications import Notifier

log = logging.getLogger("flacflow.hooks")

SETTING = "hooks"
DIR_NAME = "hooks"
TMP_NAME = "tmp"
EVENT = "hook_failed"
NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
DEFAULT_TIMEOUT = 300
MAX_TIMEOUT = 3600
TAIL_BYTES = 4096
KILL_GRACE = 5.0
SCHEMA_VERSION = 1


def hooks_dir(settings: Settings) -> Path:
    return settings.config / DIR_NAME


def tmp_dir(settings: Settings) -> Path:
    return settings.config / TMP_NAME


def current_euid() -> int | None:
    """The effective user id (a function so that tests can pretend to be root)."""
    return os.geteuid() if os.name == "posix" else None


# ------------------------------------------------------------------ listing


def script_usable(folder: Path, name: str) -> bool:
    """A regular, executable file directly in ``folder`` (not a link), with an allowed name."""
    if os.name != "posix" or not NAME_RE.fullmatch(name):
        return False
    p = folder / name
    try:
        folder_mode = os.lstat(folder).st_mode
        if not stat.S_ISDIR(folder_mode) or folder_mode & stat.S_IWOTH:
            return False
        st = os.lstat(p)
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and not st.st_mode & stat.S_IWOTH and os.access(p, os.X_OK)


def list_scripts(settings: Settings) -> list[str]:
    """Names of the scripts the app may run, sorted."""
    folder = hooks_dir(settings)
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    return sorted(n for n in names if script_usable(folder, n))


# ------------------------------------------------------------------ settings


class HookIn(BaseModel):
    """What can be configured per script. ``extra="forbid"``: there is no field for a command, a
    path or arguments, and a request that carries one is rejected."""

    model_config = ConfigDict(extra="forbid", strict=True)

    script: str
    enabled: bool = False
    destinations: list[str] = Field(default_factory=lambda: list(DESTINATIONS))
    timeout: int = DEFAULT_TIMEOUT
    automatic: bool = True  # also for the runs of the automatic mode (DESIGN 14.11)

    @field_validator("script")
    @classmethod
    def _script(cls, v: str) -> str:
        if not NAME_RE.fullmatch(v):
            raise LocalizedValueError(Msg("hooks.v.name"))
        return v

    @field_validator("destinations")
    @classmethod
    def _dests(cls, v: list[str]) -> list[str]:
        bad = [d for d in v if d not in DESTINATIONS]
        if bad:
            raise LocalizedValueError(Msg("media.v.unknown_dest", dest=bad[0]))
        return [d for d in DESTINATIONS if d in v]

    @field_validator("timeout")
    @classmethod
    def _timeout(cls, v: int) -> int:
        if not 1 <= v <= MAX_TIMEOUT:
            raise LocalizedValueError(Msg("hooks.v.timeout", max=MAX_TIMEOUT))
        return v


def load(session: Session) -> list[dict[str, Any]]:
    """The stored hook settings (invalid rows, which only a hand edit of the database could create,
    are dropped)."""
    raw = get_setting(session, SETTING, [])
    out: list[dict[str, Any]] = []
    for r in raw if isinstance(raw, list) else []:
        try:
            out.append(HookIn(**r).model_dump())
        except Exception:  # noqa: BLE001
            continue
    return out


def save(session: Session, hooks: list[dict[str, Any]]) -> None:
    set_setting(session, SETTING, hooks)


def validate_list(items: list[HookIn]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out = []
    for h in items:
        if h.script in seen:
            raise LocalizedValueError(Msg("hooks.v.duplicate", script=h.script))
        seen.add(h.script)
        out.append(h.model_dump())
    return out


def view(settings: Settings, session: Session) -> dict[str, Any]:
    scripts = list_scripts(settings)
    return {
        "dir": str(hooks_dir(settings)),
        "scripts": scripts,
        "hooks": [{**h, "available": h["script"] in scripts} for h in load(session)],
        "destinations": list(DESTINATIONS),
        "default_timeout": DEFAULT_TIMEOUT,
        "max_timeout": MAX_TIMEOUT,
        "refused": current_euid() == 0,  # the app runs as root: hooks will not run
    }


# ------------------------------------------------------------------ the result file


def build_result(
    session: Session, run: ExportRun, automatic: bool
) -> dict[str, Any]:
    """Describe what a run wrote: destinations -> album folders -> files (relative to the base
    path and absolute). Only files that were written (``written`` / ``verified``)."""
    items = session.exec(
        select(ExportItem).where(
            ExportItem.run_id == run.id, col(ExportItem.status).in_(("verified", "written"))
        ).order_by(col(ExportItem.id))
    ).all()
    dests: dict[str, dict[str, Any]] = {}
    for it in items:
        if not it.base_path:
            continue
        d = dests.setdefault(it.destination, {
            "id": it.destination, "label": _label(it.destination, posixpath.join(it.base_path, it.path)),
            "base_path": it.base_path, "_albums": {}})
        a = d["_albums"].setdefault(it.album_id, {
            "album_id": it.album_id, "name": it.album_name, "_dirs": [], "files": []})
        a["_dirs"].append(posixpath.dirname(it.path) if it.kind == "track" else None)
        a["files"].append({
            "kind": it.kind, "path": it.path, "absolute": posixpath.join(it.base_path, it.path),
            "status": it.status,
        })
    out_dests = []
    for d in dests.values():
        albums = []
        for a in d.pop("_albums").values():
            dirs = [x for x in a.pop("_dirs") if x is not None]
            folder = posixpath.commonpath(dirs) if dirs else ""
            a["folder"] = folder
            a["folder_absolute"] = posixpath.normpath(posixpath.join(d["base_path"], folder)) if folder else d["base_path"]
            albums.append(a)
        d["albums"] = albums
        out_dests.append(d)
    return {
        "schema": SCHEMA_VERSION,
        "event": "export_done",
        "run_id": run.id,
        "profile": str(run.profile_name),
        "automatic": automatic,
        "started_at": run.created_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "destinations": out_dests,
    }


def _label(dest: str, path: str) -> str:
    label = dest_label(dest, None, path)
    return label if isinstance(label, str) else {"flac_lite": "Reduced FLAC"}.get(dest, dest)


def child_env(result_path: Path, run: dict[str, Any]) -> dict[str, str]:
    """The whole environment of a script: PATH, HOME and LANG of the app plus the FLACFLOW_* ones."""
    return {
        "PATH": os.environ.get("PATH") or "/usr/local/bin:/usr/bin:/bin",
        "HOME": os.environ.get("HOME") or "/tmp",
        "LANG": os.environ.get("LANG") or "C.UTF-8",
        "FLACFLOW_EVENT": "export_done",
        "FLACFLOW_RUN_ID": str(run["run_id"]),
        "FLACFLOW_PROFILE": str(run["profile"]),
        "FLACFLOW_DESTINATIONS": ",".join(d["id"] for d in run["destinations"]),
        "FLACFLOW_AUTOMATIC": "1" if run["automatic"] else "0",
        "FLACFLOW_RESULT": str(result_path),
    }


# ------------------------------------------------------------------ running one script


@dataclass
class Outcome:
    script: str
    status: str  # ok | failed | timeout | refused | missing | error
    exit_code: int | None = None
    duration: float = 0.0
    output: str = ""
    truncated: bool = False
    message: Any = None

    def view(self) -> dict[str, Any]:
        return {"script": self.script, "status": self.status, "exit_code": self.exit_code,
                "duration": round(self.duration, 2), "output": self.output,
                "truncated": self.truncated, "message": self.message}


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)
    with contextlib.suppress(Exception):
        proc.kill()


def run_script(script: Path, cwd: Path, env: dict[str, str], timeout: int) -> Outcome:
    """Run ``script`` (argv = just its path, no shell) and collect the outcome."""
    name = script.name
    started = time.monotonic()
    tail = bytearray()
    total = 0
    lock = threading.Lock()
    try:
        proc = subprocess.Popen(
            [str(script)], cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, shell=False,
            start_new_session=True, close_fds=True,
        )
    except OSError as exc:
        return Outcome(name, "error", None, time.monotonic() - started,
                       message=Msg("hooks.start_failed", error=f"{type(exc).__name__}: {exc.strerror or exc}"))

    def pump() -> None:
        nonlocal total
        assert proc.stdout is not None
        try:
            while chunk := os.read(proc.stdout.fileno(), 65536):
                with lock:
                    total += len(chunk)
                    tail.extend(chunk)
                    if len(tail) > TAIL_BYTES:
                        del tail[: len(tail) - TAIL_BYTES]
        except OSError:
            pass

    reader = threading.Thread(target=pump, name="hook-output", daemon=True)
    reader.start()
    timed_out = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_group(proc)
        with contextlib.suppress(Exception):
            proc.wait(timeout=KILL_GRACE)
    reader.join(timeout=2.0)  # a daemonised grandchild may keep the pipe open: do not wait for it
    with contextlib.suppress(Exception):
        proc.stdout.close()  # type: ignore[union-attr]
    duration = time.monotonic() - started
    with lock:
        text = bytes(tail).decode("utf-8", errors="replace")
        truncated = total > TAIL_BYTES
    rc = proc.returncode
    if timed_out:
        return Outcome(name, "timeout", rc, duration, text, truncated, Msg("hooks.timeout", seconds=timeout))
    if rc == 0:
        return Outcome(name, "ok", 0, duration, text, truncated)
    return Outcome(name, "failed", rc, duration, text, truncated, Msg("hooks.exit_code", code=rc))


# ------------------------------------------------------------------ the hub


class HookRunner:
    """Starts the enabled scripts once an export run is over."""

    def __init__(
        self, settings: Settings, engine: Engine, notifier: Notifier | None = None, bus: EventBus | None = None
    ) -> None:
        self.settings = settings
        self.engine = engine
        self.notifier = notifier
        self.bus = bus
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()

    def purge_stale(self) -> int:
        """Remove result folders of a previous process (a crash between create and cleanup)."""
        n = 0
        base = tmp_dir(self.settings)
        try:
            entries = list(os.scandir(base))
        except OSError:
            return 0
        for e in entries:
            if e.name.startswith("hook-") and e.is_dir(follow_symlinks=False):
                shutil.rmtree(e.path, ignore_errors=True)
                n += 1
        return n

    def trigger(self, run_id: int, automatic: bool = False) -> None:
        """Queue the scripts; never raises, never blocks."""
        try:
            with Session(self.engine) as s:
                hooks = [h for h in load(s) if h["enabled"] and (h["automatic"] or not automatic)]
            if not hooks:
                return
        except Exception:  # noqa: BLE001
            log.exception("hook non preparati")
            return
        th = threading.Thread(target=self._run, args=(run_id, automatic, hooks), name="export-hooks", daemon=True)
        with self._lock:
            self._threads = [x for x in self._threads if x.is_alive()]
            self._threads.append(th)
        th.start()

    def wait(self, timeout: float = 30.0) -> None:
        with self._lock:
            threads = list(self._threads)
        for th in threads:
            th.join(timeout)

    # ---- internals

    def _run(self, run_id: int, automatic: bool, hooks: list[dict[str, Any]]) -> None:
        outcomes: list[Outcome] = []
        profile = ""
        try:
            with Session(self.engine) as s:
                run = s.get(ExportRun, run_id)
                if run is None:
                    return
                profile = str(run.profile_name)
                result = build_result(s, run, automatic)
            have = {d["id"]: d for d in result["destinations"]}
            for h in hooks:
                triggering = [d for d in DESTINATIONS if d in h["destinations"] and d in have]
                if not triggering:
                    continue  # none of its destinations wrote anything in this run
                outcomes.append(self._one(h, result, have[triggering[0]]["base_path"]))
        except Exception as exc:  # noqa: BLE001 - never lets a hook problem escape
            log.exception("esecuzione dei hook interrotta")
            outcomes.append(Outcome("", "error", message=Msg("error.exception", type=type(exc).__name__, error=str(exc)[:300])))
        if not outcomes:
            return
        report = {"hooks": [o.view() for o in outcomes], "at": utcnow().isoformat()}
        try:
            with Session(self.engine) as s:
                run = s.get(ExportRun, run_id)
                if run is not None:
                    run.hook_report = report
                    s.add(run)
                    s.commit()
        except Exception:  # noqa: BLE001
            log.exception("report dei hook non salvato")
        if self.bus is not None:
            self.bus.publish("export.hooks", {"run_id": run_id})
        if self.notifier is not None:
            for o in outcomes:
                if o.status != "ok":
                    self.notifier.notify(EVENT, {
                        "run_id": run_id, "profile_name": profile, "script": o.script,
                        "error": o.message, "exit_code": o.exit_code, "output": o.output,
                    })

    def _one(self, h: dict[str, Any], result: dict[str, Any], base_path: str) -> Outcome:
        name = h["script"]
        if current_euid() == 0:
            return Outcome(name, "refused", message=Msg("hooks.refused_root"))
        folder = hooks_dir(self.settings)
        if not script_usable(folder, name):
            return Outcome(name, "missing", message=Msg("hooks.script_missing_run"))
        script = folder / name
        cwd = Path(base_path)
        if not cwd.is_dir():
            cwd = folder
        tdir = tmp_dir(self.settings)
        tdir.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="hook-", dir=tdir))
        try:
            os.chmod(work, 0o700)
            rpath = work / "result.json"
            rpath.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            return run_script(script, cwd, child_env(rpath, result), int(h["timeout"]))
        except Exception as exc:  # noqa: BLE001
            return Outcome(name, "error", message=Msg("error.exception", type=type(exc).__name__, error=str(exc)[:300]))
        finally:
            shutil.rmtree(work, ignore_errors=True)
