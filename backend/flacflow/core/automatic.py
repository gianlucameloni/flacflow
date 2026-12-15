"""Automatic mode (DESIGN 14.11): a new purchase recognised with certainty as the purchase of a
provider that has the mode on is processed with no one at the keyboard.

Routes, job managers and the overlay lock expect at most one workspace. The automatic job
uses the same workspace slot. The workspace it opens carries ``automatic =
True``: ``WorkspaceManager.current`` (what every route sees) never returns it, so the user's API
sees an empty workspace and cannot touch it, and opening a folder is refused with a clear message
until the job is over. A job starts only when no workspace exists and no export, folder check or
Applica struttura is running, and those start routes refuse while a job is active (jobs queue, see
``AutoManager``). The workspace is discarded at the end, whatever the outcome.

The job never overwrites and never deletes: a validation error, a warning (unless the provider
allows them), a corrupt source, an occupied destination path, a failed export or a failed cleanup
stop it with a reason; sources are only ever touched by the cleanup the provider chose (Lascia or
Archivia). The outcomes live in memory like the purchases themselves.
"""

from __future__ import annotations

import contextlib
import json
import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from ..db.models import (
    Album,
    EncoderProfile,
    ExportItem,
    ExportProfile,
    ExportRun,
    Provider,
    Track,
    Workspace,
)
from ..i18n import LocalizedError, Msg, code_of, error_msg, join
from ..settings import Settings
from . import cleanup as cleanup_mod
from . import history, integrity, overlay, versions
from .assisted_workspace import handoff
from .events import EventBus
from .export import planner
from .export import profiles as prof
from .export.profiles import get_setting
from .export.runner import ExportBusy, ExportManager
from .jobslot import JOB_SLOT
from .pipeline_service import (
    album_check_warnings,
    album_context,
    apply_plan,
    auto_assign_providers,
    make_plan,
    tracks_by_album,
)
from .providers import AUTO_CLEANUPS, auto_of, load_book
from .purchases import INBOX, QUEUE
from .workspace import WorkspaceBusy, WorkspaceManager

log = logging.getLogger("flacflow.automatic")

QUEUED, RUNNING, DONE, ATTENTION, PREPARED = "queued", "running", "done", "needs_attention", "prepared"
POLL_SECONDS = 2.0


class Stop(LocalizedError):
    """The job cannot go on: nothing more is touched; the text is the reason shown to the user."""


class Interrupted(Exception):
    """The application is shutting down: the job is dropped without an outcome."""


class NotAutomatic(Exception):
    """The purchase is not an automatic one (not recognised with certainty, or the provider has
    the mode off): it is left to the user, with no message."""


@dataclass
class AutoManager:
    settings: Settings
    engine: Engine
    bus: EventBus
    manager: WorkspaceManager
    integrity: integrity.IntegrityManager
    exporter: ExportManager
    # other jobs that must not run together with an automatic one
    others_running: Callable[[], bool] = lambda: False
    notify: Callable[[str, dict[str, Any]], None] | None = None
    on_attention: Callable[[str, Any], None] | None = None
    poll: float = POLL_SECONDS
    _queue: deque[str] = field(default_factory=deque)
    _outcomes: dict[str, dict[str, Any]] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _wake: threading.Event = field(default_factory=threading.Event)
    _stop: threading.Event = field(default_factory=threading.Event)
    _thread: threading.Thread | None = None
    _active: str | None = None
    _stage: str = ""

    # -------------------------------------------------------------- lifecycle

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="automatic", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        t = self._thread
        if t is not None:
            t.join(timeout=10)
        self._thread = None

    # -------------------------------------------------------------- queries

    def is_active(self) -> bool:
        """A job holds (or is about to open) the internal workspace."""
        with self._lock:
            return self._active is not None

    def view(self) -> dict[str, Any]:
        with self._lock:
            return {
                "active": (
                    {"path": self._active, "name": _name(self._active), "stage": self._stage}
                    if self._active else None
                ),
                "queued": len(self._queue),
            }

    def outcome(self, path: str) -> dict[str, Any] | None:
        with self._lock:
            o = self._outcomes.get(path)
            return dict(o) if o else None

    # -------------------------------------------------------------- input

    def submit(self, paths: list[str]) -> int:
        """New purchases announced by the watcher. They queue only when some provider has the
        mode on (otherwise there is nothing to look for). Returns how many were queued."""
        with Session(self.engine) as s:
            if not any(auto_of(p)["enabled"] for p in s.exec(select(Provider)).all()):
                return 0
        n = 0
        with self._lock:
            for p in paths:
                if p in self._queue or p == self._active:
                    continue
                self._queue.append(p)
                self._outcomes[p] = {"status": QUEUED, "reason": None, "provider": None, "at": _now()}
                n += 1
        if n:
            self.bus.publish("automatic.changed", {})
            self._wake.set()
        return n

    # -------------------------------------------------------------- loop

    def _loop(self) -> None:
        while not self._stop.is_set():
            path = self._take()
            if path is None:
                self._wake.clear()
                self._wake.wait(self.poll)
                continue
            try:
                self._run(path)
            except Exception:  # noqa: BLE001 - the loop must survive anything
                log.exception("elaborazione automatica non riuscita")
            finally:
                with self._lock:
                    self._active, self._stage = None, ""
                self.bus.publish("automatic.changed", {})

    def _take(self) -> str | None:
        """Next queued purchase, if the app is free: no workspace and no job that moves files."""
        with self._lock:
            if not self._queue or self._active is not None:
                return None
            path = self._queue[0]
        # check-and-claim under the process-wide job slot: a starter of another job (export,
        # Verifica cartella, Applica struttura, opening a workspace) cannot interleave with it
        with JOB_SLOT:
            free = not self.manager.is_busy() and not self.exporter.is_running() and not self.others_running()
            with Session(self.engine) as session:
                state = get_setting(session, INBOX, {}).get(path, {}).get("state")
                held = state in ("ignored", "deferred") or path in get_setting(session, QUEUE, [])
            with self._lock:
                if held:
                    self._queue.popleft()
                    self._outcomes.pop(path, None)
                    return None
                if not free or self._stop.is_set():
                    return None
                self._queue.popleft()
                self._active, self._stage = path, "opening"
        return path

    # -------------------------------------------------------------- one job

    def _set(self, path: str, **fields: Any) -> None:
        with self._lock:
            o = self._outcomes.setdefault(path, {"provider": None, "reason": None, "at": _now()})
            o.update(fields, at=_now())
        self.bus.publish("automatic.changed", {})

    def _stage_to(self, stage: str) -> None:
        with self._lock:
            self._stage = stage
        self.bus.publish("automatic.changed", {})

    def _run(self, path: str) -> None:
        self._set(path, status=RUNNING)
        info: dict[str, Any] = {"provider": None}
        opened = False
        try:
            if not (self.settings.source / path).exists():
                with self._lock:
                    self._outcomes.pop(path, None)
                return
            self._stage_to("opening")
            try:
                self.manager.open(path, automatic=True)
                opened = True
            except WorkspaceBusy:
                with self._lock:  # the user won the slot: try again later
                    self._queue.appendleft(path)
                self._set(path, status=QUEUED)
                return
            except Exception as exc:  # noqa: BLE001 - unreadable ZIP, vanished folder...
                raise Stop(Msg("auto.open_failed", error=error_msg(exc))) from exc
            self._process(path, info)
        except (NotAutomatic, Interrupted):
            with self._lock:
                self._outcomes.pop(path, None)
        except Stop as stop:
            self._finish_attention(path, info, stop.msg)
        except Exception as exc:  # noqa: BLE001
            log.exception("elaborazione automatica di %s", path)
            self._finish_attention(path, info, Msg("auto.unexpected", type=type(exc).__name__, error=error_msg(exc)))
        finally:
            # A shutdown may interrupt _wait while the encoder still uses SQLite and
            # staging. Leave that workspace for startup recovery until the worker stops.
            if opened and self.manager.automatic_active() and not self.exporter.is_running():
                self._stage_to("closing")
                try:
                    self.manager.close()  # the automatic workspace is always discarded
                except Exception:  # noqa: BLE001
                    log.exception("chiusura del workspace automatico")

    def _finish_attention(self, path: str, info: dict[str, Any], reason: Any) -> None:
        if self.on_attention is not None:
            with contextlib.suppress(Exception):
                self.on_attention(path, reason)
        self._set(path, status=ATTENTION, reason=reason, provider=info.get("provider"))
        with contextlib.suppress(Exception):
            history.record_automatic(
                self.engine, path, info.get("profile") or "", Msg("auto.needs_attention", reason=reason)
            )
        if self.notify is not None:
            with contextlib.suppress(Exception):
                self.notify("auto_attention", {
                    "name": _name(path), "provider": info.get("provider"), "reason": reason,
                })

    def _wait(self, cond: Callable[[], bool]) -> None:
        while not cond():
            if self._stop.is_set():
                raise Interrupted
            time.sleep(0.1)

    # -------------------------------------------------------------- the pipeline of the job

    def _process(self, path: str, info: dict[str, Any]) -> None:  # noqa: C901 - one linear script
        settings = self.settings
        with Session(self.engine) as s:
            ws = self.manager.current_any(s)
            assert ws is not None
            ws_id = ws.id
        self._stage_to("loading")

        def ws_state() -> str:
            with Session(self.engine) as s2:
                w = s2.get(Workspace, ws_id)
                return w.status if w is not None else "gone"

        self._wait(lambda: ws_state() != "loading")
        with Session(self.engine) as s:
            ws = s.get(Workspace, ws_id)
            if ws is None or ws.status != "loaded":
                raise Stop(ws.error if ws is not None and ws.error else Msg("auto.load_failed"))
            if ws.track_count == 0:
                raise NotAutomatic

        with Session(self.engine) as s:
            ws = s.get(Workspace, ws_id)
            assert ws is not None
            # ---- provider (DESIGN 14.10): certain, one, and with the mode on
            self._stage_to("recognition")
            auto_assign_providers(s, ws)
            albums = list(s.exec(select(Album).where(Album.workspace_id == ws_id).order_by(col(Album.position))).all())
            by_album = tracks_by_album(s, ws)
            albums = [a for a in albums if by_album.get(a.id)]  # type: ignore[arg-type]
            providers = {p.id: p for p in s.exec(select(Provider)).all()}
            ids = {a.provider_id for a in albums}
            on = {pid for pid in ids if pid is not None and auto_of(providers[pid])["enabled"]}
            if not on:
                raise NotAutomatic
            if None in ids:
                names = [a.folder_rel.rsplit("/", 1)[-1] for a in albums if a.provider_id is None]
                raise Stop(Msg("auto.provider_unknown", names=", ".join(names[:3])))
            if len(ids) > 1:
                raise Stop(Msg("auto.mixed_providers"))
            prov_id = next(iter(ids))
            prov = providers[prov_id]  # type: ignore[index]
            info["provider"] = prov.name
            assisted = bool(auto_of(prov).get("assisted"))
            reasons = {json.dumps(a.provider_reason, sort_keys=True): a.provider_reason for a in albums if a.provider_reason}
            info["reason"] = join([reasons[k] for k in sorted(reasons)], sep=", ") if reasons else ""
            self._set(path, provider=prov.name)

        # ---- integrity (DESIGN 12.1)
        self._stage_to("integrity")
        self.integrity.enqueue_workspace()

        def integrity_done() -> bool:
            if self.integrity.is_running():
                return False
            with Session(self.engine) as s2:
                st = [integrity.effective_status(t) for t in s2.exec(select(Track).where(Track.workspace_id == ws_id)).all()]
            if any(x in ("pending", "running") for x in st):
                self.integrity.enqueue_workspace()
                time.sleep(0.2)
                return False
            return True

        self._wait(integrity_done)

        with Session(self.engine) as s:
            ws = s.get(Workspace, ws_id)
            assert ws is not None
            albums = list(s.exec(select(Album).where(Album.workspace_id == ws_id).order_by(col(Album.position))).all())
            by_album = tracks_by_album(s, ws)
            albums = [a for a in albums if by_album.get(a.id)]  # type: ignore[arg-type]
            providers = {p.id: p for p in s.exec(select(Provider)).all()}
            prov = providers[prov_id]
            conf = auto_of(prov)
            if assisted or conf.get("assisted") or ws.intl_import_status != "done" or versions.review(s, ws).pending:
                from .automatic_simulation import simulate

                self._stage_to("preview")
                with JOB_SLOT, overlay.mutation(s):
                    preparation = simulate(s, ws, settings)
                    handoff(s, ws, prov.name, preparation)
                self._set(path, status=PREPARED, provider=prov.name)
                self.bus.publish("workspace.changed", {"status": "loaded"})
                return
            if not conf["enabled"]:
                raise NotAutomatic

            # ---- integrity verdict
            tracks = list(s.exec(select(Track).where(Track.workspace_id == ws_id)).all())
            st = [integrity.effective_status(t) for t in tracks]
            bad = st.count("corrupt") + st.count("error")
            if bad:
                raise Stop(Msg("auto.integrity_bad", n=bad))
            # (a source without STREAMINFO MD5 is not a warning: the FLAC export computes it)
            warnings: list[Any] = []

            # ---- provider pipeline + Common (DESIGN 4)
            self._stage_to("rules")
            plan = make_plan(s, ws, [a.id for a in albums], None)  # type: ignore[misc]
            errs = [w for ap in plan.albums for w in ap.warnings if w.severity == "error"]
            if errs:
                raise Stop(Msg("auto.rules_error", message=errs[0].message))
            apply_plan(s, ws, plan, label=Msg("auto.pipeline_label", name=prov.name))
            s.expire_all()

            # ---- validation (DESIGN 12.4): what the checks of the pipeline say about the result
            book = load_book(s)
            by_album = tracks_by_album(s, ws)
            for a in albums:
                ctx = album_context(a, by_album.get(a.id, []), book)  # type: ignore[arg-type]
                for w in album_check_warnings(ctx, book, a.provider_id):
                    if w["severity"] == "error":
                        raise Stop(Msg("auto.validation", message=w["message"]))
                    if w["severity"] == "warning":
                        warnings.append(w["message"])

            # ---- export plan, destination check (DESIGN 14.3)
            self._stage_to("preview")
            profile = _profile_of(s, conf["export_profile_id"])
            info["profile"] = profile.name
            cfgs = prof.load_configs(profile)
            dests = [d for d in prof.DESTINATIONS if cfgs[d].enabled]
            if not dests:
                raise Stop(Msg("auto.no_dests", name=profile.name))
            try:
                eplan = planner.make_plan(s, ws, settings, profile, dests, None, [])
            except planner.PlanError as exc:
                raise Stop(Msg("auto.plan_invalid", error=error_msg(exc))) from exc
            warnings.extend(w for w in eplan.warnings if w not in warnings)
            if blocker := _export_blocker(eplan, warnings, conf["allow_warnings"]):
                raise Stop(blocker)

            # ---- export + verification (DESIGN 12.4-A)
            self._stage_to("export")
            enc = None
            if "mp3" in eplan.destinations:
                enc = s.get(EncoderProfile, profile.mp3.get("encoder_profile_id"))
            run = None
            while run is None:
                with JOB_SLOT:  # no other job may start between the check and the start
                    if self._stop.is_set():
                        raise Interrupted
                    if not self.others_running():
                        try:
                            run = self.exporter.start(s, ws, eplan, profile, "skip", enc)
                        except ExportBusy as exc:
                            raise Stop(error_msg(exc)) from exc
                if run is None:
                    self._wait(lambda: not self.others_running())
            run_id = run.id
            self._wait(lambda: not self.exporter.is_running())
            s.expire_all()
            run = s.get(ExportRun, run_id)
            assert run is not None
            if run.status != "done":
                raise Stop(Msg("auto.export_status", status=run.status, error=run.error or Msg("auto.not_completed")))
            problems = _item_problems(s, run_id)
            if problems:
                raise Stop(Msg("auto.export_problems", problems=problems))

            # ---- cleanup chosen for the provider: Lascia or Archivia, never Elimina (DESIGN 12.7)
            if self._stop.is_set():
                raise Interrupted
            self._stage_to("cleanup")
            mode = conf["cleanup"] if conf["cleanup"] in AUTO_CLEANUPS else "keep"
            try:
                report = cleanup_mod.execute_cleanup(s, settings, ws, run, mode)
            except cleanup_mod.CleanupError as exc:
                raise Stop(Msg("auto.cleanup_failed", error=error_msg(exc))) from exc
            if report.get("errors"):
                raise Stop(Msg("auto.cleanup_errors", errors=join(report["errors"][:2])))
            hist_id = run.hist_run_id
            summary = {
                "albums": report.get("albums", len(albums)), "tracks": report.get("tracks", len(tracks)),
                "mode": mode, "profile": profile.name, "provider": prov.name,
            }
        if hist_id is not None:
            history.mark_automatic(self.engine, hist_id, Msg("auto.done_label", name=prov.name))
        self._set(path, status=DONE, reason=None, provider=prov.name)
        if self.notify is not None:
            with contextlib.suppress(Exception):
                self.notify("auto_done", {"name": _name(path), **summary})


# ------------------------------------------------------------------ helpers


def _export_blocker(eplan: planner.ExportPlan, warnings: list[Any], allow_warnings: bool) -> Msg | None:
    if not eplan.items:
        return Msg("export.no_audio")
    if eplan.error_count:
        errors = eplan.errors or [
            error
            for item in (*eplan.items, *eplan.covers, *eplan.extras, *eplan.manifests,
                         *eplan.playlists, *eplan.checksums, *eplan.lrcs)
            for error in item.errors
        ]
        return Msg("auto.plan_errors", n=eplan.error_count, first=errors[0]) if errors else Msg(
            "auto.plan_errors_plain", n=eplan.error_count
        )
    if occupied := next((w for w in eplan.warnings if code_of(w) == "plan.unplanned_folder_audio"), None):
        return Msg("auto.review_album_folder", warning=occupied)
    if eplan.existing_count:
        where = next((
            str(eplan.bases[item.destination] / item.path)
            for item in (*eplan.items, *eplan.covers, *eplan.extras, *eplan.manifests,
                         *eplan.playlists, *eplan.checksums, *eplan.lrcs)
            if item.exists and not getattr(item, "shared", False)
        ), "")
        return Msg("auto.path_taken", n=eplan.existing_count, where=where)
    if warnings and not allow_warnings:
        return Msg("auto.warning_stop_more", first=warnings[0], more=len(warnings) - 1) if len(warnings) > 1 else Msg(
            "auto.warning_stop", first=warnings[0]
        )
    return None


def _profile_of(session: Session, profile_id: int | None) -> ExportProfile:
    """The export profile of the provider's automatic mode. Without a configured id the first
    profile is used; a configured id that no longer exists stops the job (never a silent fallback)."""
    if profile_id is not None:
        p = session.get(ExportProfile, profile_id)
        if p is None:
            raise Stop(Msg("auto.profile_missing"))
        return p
    p = session.exec(select(ExportProfile).order_by(col(ExportProfile.id))).first()
    if p is None:
        raise Stop(Msg("auto.no_profile"))
    return p


def _item_problems(session: Session, run_id: int | None) -> Any:
    items = session.exec(
        select(ExportItem).where(
            ExportItem.run_id == run_id,
            col(ExportItem.status).in_(("error", "verify_failed", "skipped", "cancelled")),
        ).limit(3)
    ).all()
    if not items:
        return ""
    first = items[0]
    return Msg("auto.item_problem_more" if len(items) > 1 else "auto.item_problem", path=first.path, what=first.message or first.status)


def _name(path: str | None) -> str:
    return (path or "").rstrip("/").rsplit("/", 1)[-1]


def _now() -> str:
    return datetime.now(UTC).isoformat()
