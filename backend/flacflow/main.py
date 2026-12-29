"""FastAPI application factory."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session
from starlette.types import ASGIApp, Receive, Scope, Send

from .api.accuraterip_routes import router as accuraterip_router
from .api.analysis_routes import _SPECTROGRAM_PROCS
from .api.analysis_routes import router as analysis_router
from .api.artist_credit_routes import router as artist_credit_router
from .api.backup_routes import router as backup_router
from .api.check_routes import router as check_router
from .api.compare_routes import router as compare_router
from .api.cover_search_routes import router as cover_search_router
from .api.coverage_routes import router as coverage_router
from .api.edit_routes import router as edit_router
from .api.export_routes import router as export_router
from .api.findings_routes import router as findings_router
from .api.history_routes import router as history_router
from .api.hook_routes import router as hook_router
from .api.integrity_routes import router as integrity_router
from .api.intl_routes import router as intl_router
from .api.lastfm_routes import router as lastfm_router
from .api.library_listening_routes import router as library_listening_router
from .api.library_routes import router as library_router
from .api.library_shared_routes import router as library_shared_router
from .api.listener_routes import router as listener_router
from .api.lyrics_routes import router as lyrics_router
from .api.media_routes import router as media_router
from .api.metadata_review_routes import router as metadata_review_router
from .api.normalization import router as normalization_router
from .api.notify_routes import router as notify_router
from .api.online_fill_job_routes import router as online_fill_job_router
from .api.online_fill_routes import router as online_fill_router
from .api.pipeline_routes import router as pipeline_router
from .api.player_copy_routes import router as player_copy_router
from .api.restructure_routes import router as restructure_router
from .api.review_routes import router as review_router
from .api.routes import router
from .api.settings_routes import router as settings_router
from .api.subsonic_routes import access_filter
from .api.subsonic_routes import router as subsonic_router
from .core import general
from .core.accuraterip import DECODERS as ACCURATERIP_DECODERS
from .core.activity import reconcile
from .core.analysis_job import AnalysisManager
from .core.artwork import Artwork
from .core.audit_schedule import AuditSchedule
from .core.automatic import AutoManager
from .core.backup import BackupManager
from .core.cleanup_job import CleanupManager
from .core.cleanup_preview import PreviewManager
from .core.compare.session import MAX_UPLOAD_BYTES, CompareManager
from .core.covers import MAX_IMAGE_BYTES
from .core.dest_check import DestinationCheckManager
from .core.events import EventBus
from .core.export import destinations as dst
from .core.export.profiles import seed_export
from .core.export.runner import ExportManager
from .core.folder_check import FolderCheckManager
from .core.history import RetentionPruner
from .core.hooks import HookRunner
from .core.integrity import IntegrityManager
from .core.lastfm import LastfmScrobbler
from .core.library import LibraryIndex
from .core.library_stats import SummaryCache
from .core.lyrics_job import LyricsJob
from .core.media_servers import MediaServerHub, Trigger
from .core.metadata_review import Offers
from .core.notifications import Notifier
from .core.online_fill_job import OnlineFillJob
from .core.pipeline_service import AlbumRuleCache, auto_assign_providers
from .core.player_copy import PlayerCopyManager
from .core.preview_results import PreviewResults
from .core.procgate import ProcessGate
from .core.providers import seed_providers
from .core.purchases import PurchaseWatcher
from .core.restructure import RestructureManager
from .core.review_store import ReviewStore
from .core.reviews import Reviews
from .core.source_catalog import SourceCatalog
from .core.subsonic_devices import Devices
from .core.workspace import WorkspaceManager
from .db.session import make_engine, run_migrations
from .i18n import Msg, detail, localize, reset_lang, resolve_lang, set_lang
from .settings import REPO_ROOT, Settings, get_settings

CSRF_HEADER = b"x-flacflow"
STATE_CHANGING = {"POST", "PUT", "PATCH", "DELETE"}


class SlowWorkspaceRequests:
    """Report slow workspace requests without logging paths, query strings or tags."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start = time.monotonic()
        try:
            await self.app(scope, receive, send)
        finally:
            elapsed = time.monotonic() - start
            route = getattr(scope.get("route"), "path", "")
            if elapsed >= 3 and (
                route in {"/api/health", "/api/albums", "/api/tracks", "/api/source/catalog", "/api/workspace",
                          "/api/workspace/checks"}
                or route.startswith(("/api/integrity", "/api/albums/{album_id}/tracks"))
            ):
                logging.getLogger(__name__).warning("Slow %s %s (%.2f s)", scope["method"], route, elapsed)


class LangMiddleware:
    """Pure ASGI. Sets the request language (DESIGN 15.3): ``X-FlacFlow-Lang``, else the ``lang`` query
    parameter (an EventSource cannot send headers), else ``Accept-Language``, else the default."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
        query = parse_qs(scope.get("query_string", b"").decode("latin-1")).get("lang", [None])[0]
        token = set_lang(resolve_lang(headers.get("x-flacflow-lang"), query, headers.get("accept-language")))
        try:
            await self.app(scope, receive, send)
        finally:
            reset_lang(token)


class LocalizedJSONResponse(JSONResponse):
    """JSON whose stored messages (``{"code", "params"}``) get a ``message`` in the request language."""

    def render(self, content: Any) -> bytes:
        return super().render(localize(content))


class CustomHeaderMiddleware:
    """Pure ASGI. Every state-changing API request must carry ``X-FlacFlow: 1``. A cross-site page
    cannot add a custom header without a CORS preflight (which this app never grants), so this
    blocks cross-site form posts and simple fetches against the API."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope["method"] in STATE_CHANGING
            and "/api/" in scope["path"] + "/"
            and dict(scope["headers"]).get(CSRF_HEADER) != b"1"
        ):
            resp = JSONResponse({"detail": detail(Msg("http.csrf"))}, status_code=403)
            await resp(scope, receive, send)
            return
        await self.app(scope, receive, send)


class UploadCapMiddleware:
    """Pure ASGI (SSE-safe): rejects an oversized picture upload from its declared
    Content-Length, before the multipart body is spooled to disk."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        cap, msg = MAX_IMAGE_BYTES, Msg("http.image_too_big")
        if scope["type"] == "http" and scope["path"].endswith("/compare/session/references/upload"):
            cap, msg = MAX_UPLOAD_BYTES, Msg("cmp.upload_too_big")  # route-specific: audio files
        elif not (scope["type"] == "http" and scope["path"].endswith("/pictures/upload")):
            cap = -1
        if cap >= 0 and scope["method"] == "POST":
            length = None
            for k, v in scope["headers"]:
                if k == b"content-length":
                    try:
                        length = int(v)
                    except ValueError:
                        length = None
            if length is None or length < 0:
                # a chunked body has no declared size: require a bounded upload before spooling
                resp = JSONResponse({"detail": detail(Msg("cmp.length_required"))}, status_code=411)
                await resp(scope, receive, send)
                return
            if length > cap + 64 * 1024:
                resp = JSONResponse({"detail": detail(msg)}, status_code=413)
                await resp(scope, receive, send)
                return
        await self.app(scope, receive, send)


def _static_dir(settings: Settings) -> Path | None:
    for cand in (settings.static_dir, Path("/app/static"), REPO_ROOT / "frontend" / "dist"):
        if cand is not None and (cand / "index.html").is_file():
            return cand
    return None


LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def create_app(settings: Settings | None = None) -> FastAPI:
    startup_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        settings = startup_settings
        settings.ensure_dirs()
        engine = make_engine(settings.db_path)
        run_migrations(
            engine,
            {d: str(settings.default_base(d)) for d in ("flac", "mp3")},
        )
        if "max_encoders" not in settings.model_fields_set:
            with Session(engine) as session:
                workers = general.saved_encoders(session)
            if workers != settings.max_encoders:
                settings = settings.model_copy(update={"max_encoders": workers})
                # Only a launch override should lock the control in Settings.
                settings.model_fields_set.discard("max_encoders")
        seed_providers(engine)
        seed_export(engine, settings)
        dst.startup_check(settings)
        bus = EventBus()
        manager = WorkspaceManager(settings=settings, engine=engine, bus=bus)
        manager.recover()
        app.state.artwork = Artwork(settings.config / "cache" / "artwork", settings.version)
        gate = ProcessGate(settings.max_encoders)  # one limit for exports and integrity checks
        integrity = IntegrityManager(settings=settings, engine=engine, bus=bus, gate=gate)
        analysis = AnalysisManager(settings=settings, engine=engine, bus=bus, gate=gate)

        lyrics = LyricsJob(settings=settings, engine=engine, bus=bus)
        online_fill_job = OnlineFillJob(settings=settings, engine=engine, bus=bus)
        dest_check = DestinationCheckManager(settings=settings, engine=engine, bus=bus)

        def after_load() -> None:
            with Session(engine) as s:  # DESIGN 14.10: the provider assigned by itself when certain
                ws = manager.current_any(s)
                if ws is not None:
                    auto_assign_providers(s, ws)
            if manager.automatic_active():  # an automatic job (DESIGN 14.11) runs its own steps
                return  # (integrity only once the purchase is recognised as automatic)
            integrity.enqueue_workspace()
            analysis.enqueue_if_auto()
            dest_check.start_default()  # DESIGN 14.3: what is already at the destination

        # what is at the destination changes with an export or a restructure: check again
        def recheck_destinations(_data: dict[str, Any]) -> None:
            threading.Thread(target=lambda: dest_check.start_default(force=True), daemon=True).start()

        bus.listen("export.finished", recheck_destinations)
        bus.listen("player-copy.finished", recheck_destinations)
        bus.listen("restructure.finished", lambda d: None if d.get("phase") == "scan" else recheck_destinations(d))
        bus.listen("history.changed", lambda d: recheck_destinations(d) if d.get("album_grouping") else None)

        def before_close() -> None:
            # the workspace is a session (DESIGN 14.1): its background work and comparisons go too
            app.state.reviews.shutdown(workspace_only=True)
            integrity.cancel()
            analysis.cancel()
            lyrics.cancel(wait=True, discard=True)
            online_fill_job.cancel(wait=True, discard=True)
            dest_check.reset()
            compare.discard()
            app.state.artwork.clear()

        manager.on_loaded = after_load
        manager.on_close = before_close
        notifier = Notifier(engine, settings.version)

        def user_notify(event: str, data: dict[str, Any]) -> None:
            # an automatic job sends its own single notification (DESIGN 14.11)
            if not auto.is_active():
                notifier.notify(event, data)

        integrity.on_event = user_notify
        folder_check = FolderCheckManager(settings=settings, engine=engine, bus=bus, gate=gate)
        folder_check.on_event = notifier.notify
        player_copy = PlayerCopyManager(settings, bus, engine)
        restructure = RestructureManager(settings=settings, engine=engine, bus=bus)
        exporter = ExportManager(settings=settings, engine=engine, bus=bus, gate=gate)
        cleanup_job = CleanupManager(settings=settings, engine=engine, bus=bus)
        lyrics.export_running = exporter.is_running
        exporter.on_event = user_notify
        media_servers = MediaServerHub(engine, notifier, bus)  # DESIGN 14.9
        library_index = LibraryIndex(settings, engine, bus)

        def refresh_moves(data: dict[str, Any]) -> None:
            if data.get("phase") != "scan" and (report := restructure.report()) and report.get("folder"):
                library_index.after_export({"move": [report["folder"]]})

        bus.listen("restructure.finished", refresh_moves)

        def after_export(run_id: int, profile: str, folders: dict[str, list[str]]) -> None:
            try:
                media_servers.trigger(Trigger(run_id, profile, folders))
            finally:
                library_index.after_export(folders)

        exporter.on_done = after_export
        hook_runner = HookRunner(settings, engine, notifier, bus)  # DESIGN 17.10
        hook_runner.purge_stale()
        exporter.on_hooks = hook_runner.trigger
        auto = AutoManager(
            settings=settings, engine=engine, bus=bus, manager=manager, integrity=integrity, exporter=exporter,
        )
        exporter.recover()
        if recovered := reconcile(engine, settings):
            library_index.after_export({"recovered": recovered})
        # synchronous, before the first request: no export can be running yet, so the purge can
        # never race with (or delete the temp files of) a new run
        exporter.purge_stale_temps()
        compare = CompareManager(settings=settings, engine=engine, bus=bus, gate=gate)
        compare.purge_stale(all_=True)  # sessions are in memory: leftovers are orphans
        app.state.compare = compare
        app.state.settings = settings
        app.state.subsonic = Devices(settings.config)
        logging.getLogger("uvicorn.access").addFilter(access_filter)
        app.state.engine = engine
        app.state.bus = bus
        app.state.manager = manager
        app.state.exporter = exporter
        app.state.integrity = integrity
        app.state.analysis = analysis
        app.state.lyrics = lyrics
        app.state.online_fill_job = online_fill_job
        app.state.folder_check = folder_check
        app.state.player_copy = player_copy
        app.state.restructure = restructure
        app.state.cleanup = cleanup_job
        app.state.cleanup_previews = PreviewManager()
        with Session(engine) as session:
            store = ReviewStore(settings.config / "recent-checks.db", general.review_minutes(session))
        app.state.review_store = store
        app.state.reviews = Reviews(store, lambda: bus.publish("reviews.changed"))
        app.state.preview_results = PreviewResults(store, lambda: bus.publish("reviews.changed"))
        app.state.dest_check = dest_check
        app.state.library = library_index
        app.state.library_stats = SummaryCache()
        app.state.gate = gate
        app.state.notifier = notifier
        app.state.media_servers = media_servers
        app.state.hooks = hook_runner
        purchases = PurchaseWatcher(settings=settings, engine=engine, bus=bus, notify=notifier.notify)
        auto.notify = notifier.notify
        auto.others_running = lambda: (
            folder_check.is_running() or restructure.is_running() or cleanup_job.is_running()
            or player_copy.is_running()
        )
        purchases.on_new = auto.submit
        purchases.auto_state = auto.outcome
        auto.on_attention = purchases.mark_attention
        app.state.source_catalog = SourceCatalog()
        app.state.album_rules = AlbumRuleCache()
        app.state.purchases = purchases
        app.state.automatic = auto
        auto.start()
        purchases.start()
        pruner = RetentionPruner(engine, settings=settings)  # DESIGN 14.5: retention at startup and daily
        pruner.start()
        app.state.lastfm = LastfmScrobbler(engine, settings.version)
        app.state.lastfm.start()
        backups = BackupManager(settings, engine, notifier.notify)  # DESIGN 14.12
        app.state.backups = backups
        backups.start()
        app.state.audits = AuditSchedule(app.state)
        app.state.audits.thread.start()
        stop_pruning = threading.Event()
        pruning = threading.Thread(target=store.maintain, args=(stop_pruning,), daemon=True)
        pruning.start()
        try:
            yield
        finally:
            stop_pruning.set()
            pruning.join()
        app.state.reviews.shutdown()
        app.state.artwork.shutdown()
        app.state.audits.stop()
        backups.stop()
        app.state.lastfm.stop()
        purchases.stop()
        auto.stop()
        _SPECTROGRAM_PROCS.kill_all()
        ACCURATERIP_DECODERS.kill_all()
        integrity.cancel()
        analysis.cancel()
        lyrics.cancel(wait=True, discard=True)
        online_fill_job.cancel(wait=True, discard=True)
        folder_check.cancel(wait=True)
        player_copy.cancel(wait=True)
        restructure.cancel(wait=True)
        cleanup_job.join()  # (never cut a move in half)
        dest_check.shutdown()
        pruner.stop()
        compare.shutdown()
        exporter.shutdown()
        library_index.cancel(wait=True)
        manager._cancel.set()
        engine.dispose()

    app = FastAPI(
        title="FlacFlow", version=startup_settings.version, root_path=startup_settings.root_path, lifespan=lifespan,
        default_response_class=LocalizedJSONResponse,
    )
    app.add_middleware(SlowWorkspaceRequests)
    app.add_middleware(UploadCapMiddleware)
    app.add_middleware(CustomHeaderMiddleware)
    app.add_middleware(LangMiddleware)
    hosts = startup_settings.allowed_host_list
    if hosts == ["*"]:
        logging.getLogger("flacflow").warning(
            "Host validation is disabled. Set FLACFLOW_ALLOWED_HOSTS to your server names and addresses."
        )
    else:  # added last = outermost: the Host check runs first
        # loopback names are always accepted: the container healthcheck calls 127.0.0.1, and a DNS
        # rebinding page sends its own host name, never a loopback one
        hosts = [*hosts, *(h for h in LOOPBACK_HOSTS if h not in hosts)]
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)

    app.include_router(subsonic_router)
    app.include_router(router)
    app.include_router(pipeline_router)
    app.include_router(edit_router)
    app.include_router(cover_search_router)
    app.include_router(findings_router)
    app.include_router(review_router)
    app.include_router(export_router)
    app.include_router(integrity_router)
    app.include_router(notify_router)
    app.include_router(media_router)
    app.include_router(hook_router)
    app.include_router(accuraterip_router)
    app.include_router(analysis_router)
    app.include_router(lyrics_router)
    app.include_router(library_router)
    app.include_router(lastfm_router)
    app.include_router(library_listening_router)
    app.include_router(library_shared_router)
    app.include_router(listener_router)
    app.include_router(intl_router)
    app.include_router(artist_credit_router)
    app.state.review_offers = Offers()
    app.include_router(metadata_review_router)
    app.include_router(normalization_router)
    app.include_router(online_fill_router)
    app.include_router(online_fill_job_router)
    app.include_router(settings_router)
    app.include_router(history_router)
    app.include_router(compare_router)
    app.include_router(check_router)
    app.include_router(player_copy_router)
    app.include_router(coverage_router)
    app.include_router(restructure_router)
    app.include_router(backup_router)

    static = _static_dir(startup_settings)
    if static is not None:
        if (static / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str, request: Request) -> Response:
            if full_path.startswith("api/") or full_path == "api":
                raise HTTPException(404)
            if full_path not in ("", "index.html"):
                candidate = (static / full_path).resolve()
                if candidate.is_file() and candidate.is_relative_to(static.resolve()):
                    return FileResponse(candidate)
                # Stay relative to the application root behind a path-prefixed proxy.
                base = "../" * full_path.count("/") or "./"
                query = f"?{request.url.query}" if request.url.query else ""
                return RedirectResponse(f"{base}#/{full_path}{query}")
            # The page names the script files of one build, so browsers must check for a newer one.
            return FileResponse(static / "index.html", headers={"Cache-Control": "no-cache"})

    return app


def app_factory() -> FastAPI:  # for `uvicorn flacflow.main:app`
    return create_app()


def __getattr__(name: str) -> FastAPI:
    # The ASGI entry point reads container settings only when that entry point is requested.
    if name == "app":
        app = app_factory()
        globals()[name] = app
        return app
    raise AttributeError(name)
