"""The cleanup run as a background job (DESIGN 18.7).

Moving or deleting the sources of a big workspace (and copying across devices) takes a while, so the request that
starts it only validates and returns; this job does the work and reports where it is (phase, albums, files, the
status of every album) through the event bus and ``state()``. Everything that can refuse the cleanup is checked
before the job starts (``execute_cleanup(check_only=True)``). The final report has the shape the synchronous
endpoint used to return and stays available through ``state()`` until the next cleanup starts, so a page reload
during (or after) the run recovers it. Delete can be stopped during verification, before the first filesystem change.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session

from ..db.models import ExportRun, Workspace
from ..i18n import Msg, error_msg
from ..settings import Settings
from .cleanup import ArchiveChoice, CleanupError, execute_cleanup, verification_progress
from .events import EventBus

PUBLIC = ("running", "run_id", "mode", "copy_only", "phase", "current", "albums_total", "albums_done", "files_total", "files_done", "album_status")


def _idle() -> dict[str, Any]:
    return {
        "running": False, "run_id": None, "mode": None, "copy_only": False, "phase": "idle", "current": "",
        "albums_total": 0, "albums_done": 0, "files_total": 0, "files_done": 0,
        "album_status": {}, "report": None, "error": None,
    }


@dataclass
class CleanupManager:
    settings: Settings
    engine: Engine
    bus: EventBus
    _thread: threading.Thread | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _state: dict[str, Any] = field(default_factory=_idle)
    _last_emit: float = 0.0
    _stop: threading.Event = field(default_factory=threading.Event)

    def cancel_verification(self, run_id: int) -> bool:
        with self._lock:
            if self._state["run_id"] != run_id or self._state["phase"] != "verifying":
                return False
            self._stop.set()
            return True

    def _check_stop(self) -> None:
        if self._stop.is_set():
            raise CleanupError(Msg("cleanup.stopped"))

    def _tick(self, path: Path) -> None:
        self._check_stop()
        if time.monotonic() - self._last_emit > 0.1:
            self.say(current=path.name)

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def state(self) -> dict[str, Any]:
        with self._lock:
            return {**self._state, "album_status": dict(self._state["album_status"]), "running": self.is_running()}

    def join(self, timeout: float = 30.0) -> None:
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout)

    def start(
        self,
        ws_id: int,
        run_id: int,
        mode: str,
        confirm_count: int | None,
        include_unverified: bool,
        allow_delete_without_flac: bool,
        archive: ArchiveChoice | None,
        finish: Callable[[Session, Workspace, dict[str, Any]], None],
        discard_album_ids: list[int] | None = None, delete_token: str | None = None,
    ) -> None:
        """Start the job (the caller holds the job slot and has validated the request)."""
        if self.is_running():
            raise CleanupError(Msg("cleanup.job_running"))
        with self._lock:
            self._stop.clear()
            self._state = {
                **_idle(), "run_id": run_id, "mode": mode, "copy_only": bool(archive and archive.copy_only),
                "phase": "preparing", "running": True,
            }
        self._thread = threading.Thread(
            target=self._run,
            args=(ws_id, run_id, mode, confirm_count, include_unverified, allow_delete_without_flac, archive, finish,
                  discard_album_ids, delete_token),
            name="cleanup",
            daemon=True,
        )
        self._thread.start()
        self._emit(force=True)

    def say(self, **fields: Any) -> None:
        """Progress callback of ``execute_cleanup``: ``album_status`` is merged, everything else replaces."""
        with self._lock:
            if self._state["phase"] == "verifying":
                self._check_stop()
            status = fields.pop("album_status", None)
            self._state.update(fields)
            if status:
                self._state["album_status"].update({str(k): v for k, v in status.items()})
        self._emit(force="phase" in fields)

    def _emit(self, force: bool = False) -> None:
        now = time.monotonic()
        if force or now - self._last_emit > 0.1:
            self._last_emit = now
            st = self.state()
            self.bus.publish("cleanup.progress", {k: st[k] for k in PUBLIC})

    def _run(
        self, ws_id: int, run_id: int, mode: str, confirm_count: int | None, include_unverified: bool,
        allow_no_flac: bool, archive: ArchiveChoice | None, finish: Callable[[Session, Workspace, dict[str, Any]], None],
        discard_album_ids: list[int] | None, delete_token: str | None,
    ) -> None:
        report: dict[str, Any] | None = None
        error: Any = None
        try:
            with Session(self.engine) as s:
                ws = s.get(Workspace, ws_id)
                run = s.get(ExportRun, run_id)
                assert ws is not None and run is not None
                if mode == "delete":
                    self.say(phase="verifying")
                token = verification_progress.set(self._tick if mode == "delete" else None)
                try:
                    report = execute_cleanup(
                        s, self.settings, ws, run, mode, confirm_count, include_unverified, allow_no_flac, archive,
                        progress=self.say, discard_album_ids=discard_album_ids, delete_token=delete_token,
                    )
                finally:
                    verification_progress.reset(token)
                finish(s, ws, report)
        except Exception as exc:  # noqa: BLE001 - a job never dies silently: the page shows what happened
            error = error_msg(exc)
        with self._lock:
            if report is not None:
                # (an album that was not reported as failed or skipped is done)
                self._state["album_status"] = {
                    k: "done" if v == "running" else v for k, v in self._state["album_status"].items()
                }
                self._state["albums_done"] = self._state["albums_total"]
            self._state.update(phase="done" if error is None else "error", current="", report=report, error=error, running=False)
        self.bus.publish("cleanup.progress", {k: self.state()[k] for k in PUBLIC})
        self.bus.publish("cleanup.finished", {"run_id": run_id, "mode": mode, "ok": error is None,
                                              "workspace_closed": bool((report or {}).get("workspace_closed"))})
