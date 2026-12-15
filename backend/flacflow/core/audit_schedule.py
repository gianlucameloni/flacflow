"""One optional, server-wide schedule for read-only library checks."""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlmodel import Session

from .export.profiles import get_setting, set_setting
from .folder_check import FolderCheckError, FolderCheckManager, safe_folder
from .jobslot import JOB_SLOT

_KEY = "folder_check_schedule"


def blocked(state: Any) -> str | None:
    if state.player_copy.is_running():
        return "player_copy.busy"
    if state.exporter.is_running():
        return "check.export_running"
    if state.restructure.is_running():
        return "check.restructure_running"
    if state.cleanup.is_running():
        return "check.cleanup_running"
    if state.automatic.is_active():
        return "check.automatic_running"
    return None


class AuditSchedule:
    def __init__(self, state: Any):
        self.state = state
        self.manager: FolderCheckManager = state.folder_check
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._loop, name="library-audit", daemon=True)

    def view(self) -> dict[str, Any]:
        with Session(self.manager.engine) as db:
            return get_setting(db, _KEY, {"days": 0})

    def _save(self, plan: dict[str, Any]) -> None:
        with Session(self.manager.engine) as db:
            set_setting(db, _KEY, plan)

    def configure(self, path: str, days: int, duplicates: bool) -> dict[str, Any]:
        with JOB_SLOT:
            plan: dict[str, Any] = {"days": days}
            if days:
                folder = safe_folder(self.manager.settings, path)
                plan.update(path=str(folder), duplicates=duplicates,
                            due=(datetime.now(UTC) + timedelta(days=days)).isoformat())
            self._save(plan)
            return plan

    def tick(self, now: datetime) -> None:
        with JOB_SLOT:
            plan = self.view()
            if not plan["days"] or now < datetime.fromisoformat(plan["due"]):
                return
            if self.stop_event.is_set() or self.manager.is_running() or blocked(self.state):
                return
            # One catch-up run after downtime, never replay a backlog.
            due = (now + timedelta(days=plan["days"])).isoformat()

            def finish(report: dict[str, Any]) -> None:
                with JOB_SLOT:
                    current = self.view()
                    if current.get("due") != due:
                        return  # the user disabled or replaced the schedule
                    counts = report["totals"]
                    status = "cancelled" if report["cancelled"] else "failed" if report["error"] else "done"
                    if not report["cancelled"] and (report["error"] or {}).get("code") == "check.no_audio":
                        status = "empty"
                    current["last"] = {
                        "time": report["finished_at"], "status": status, "files": counts["files"],
                        "errors": counts["errors"] + counts["checksum_problems"] + counts["manifest_problems"],
                        "warnings": counts["warnings"],
                    }
                    self._save(current)

            try:
                self.manager.start(plan["path"], duplicates=plan["duplicates"], on_finish=finish)
                result = "started"
            except (FolderCheckError, OSError):
                result = "unavailable"
            plan.update(due=due, last={"time": now.isoformat(), "status": result})
            self._save(plan)

    def _loop(self) -> None:
        while not self.stop_event.wait(60):
            try:
                self.tick(datetime.now(UTC))
            except Exception:
                logging.getLogger(__name__).exception("scheduled library check")

    def stop(self) -> None:
        self.stop_event.set()
        self.thread.join(timeout=5)
