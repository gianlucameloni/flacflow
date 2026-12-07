"""Media server scan after a successful export (DESIGN 14.9): Navidrome, Jellyfin and Plex.

The scan never touches the export: ``MediaServerHub.trigger`` is called when the run is already
finished and only starts a coordinator thread (one worker thread per server, every request has the
server's timeout), so a slow or hanging server delays nothing. A failure becomes a warning in the
run's report (``ExportRun.media_report``) and a ``media_server_failed`` notification. Credentials
live in the database and are never returned by the API (same rule as the notification targets).
"""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
import socket
import ssl
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from ..db.models import ExportRun, MediaServer, utcnow
from .events import EventBus
from .export.profiles import DESTINATIONS
from .notifications import Notifier, validate_url

log = logging.getLogger("flacflow.media_servers")

KINDS = ("navidrome", "jellyfin", "plex")
KIND_LABELS = {"navidrome": "Navidrome", "jellyfin": "Jellyfin", "plex": "Plex"}
DEFAULT_TIMEOUT = 10
MAX_TIMEOUT = 120
MAX_PATHS = 50  # more album folders than this: a full refresh is cheaper than a flood of requests
MAX_MAPPINGS = 20
SUBSONIC_VERSION = "1.16.1"
CLIENT_NAME = "FlacFlow"
RETRIES = 1
EVENT = "media_server_failed"


class MediaServerError(Exception):
    pass


# ------------------------------------------------------------------ validation


def clean_timeout(raw: Any) -> int:
    try:
        v = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"tempo massimo non valido (1-{MAX_TIMEOUT} secondi)") from exc
    if not 1 <= v <= MAX_TIMEOUT:
        raise ValueError(f"tempo massimo non valido (1-{MAX_TIMEOUT} secondi)")
    return v


def clean_destinations(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        raise ValueError("le destinazioni devono essere una lista")
    bad = [d for d in raw if d not in DESTINATIONS]
    if bad:
        raise ValueError(f"destinazione sconosciuta: {bad[0]}")
    return [d for d in DESTINATIONS if d in raw]


def _norm_prefix(p: str) -> str:
    return p if p == "/" else p.rstrip("/")


def clean_path_map(raw: Any) -> list[dict[str, str]]:
    """Container prefix -> server prefix, both absolute POSIX paths (or a Windows drive path on the
    server side, where a Windows media server may live)."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("la mappatura dei percorsi deve essere una lista")
    if len(raw) > MAX_MAPPINGS:
        raise ValueError(f"troppe mappature (massimo {MAX_MAPPINGS})")
    out: list[dict[str, str]] = []
    for m in raw:
        if not isinstance(m, dict):
            raise ValueError("mappatura non valida")
        src = str(m.get("from", "")).strip()
        dst = str(m.get("to", "")).strip()
        if not src.startswith("/") or "\x00" in src or ".." in src.split("/"):
            raise ValueError(f"prefisso nel container non valido: «{src}» (percorso assoluto)")
        if not dst or "\x00" in dst:
            raise ValueError("prefisso sul server mancante")
        out.append({"from": _norm_prefix(src), "to": dst if dst in ("/", "\\") else dst.rstrip("/\\")})
    return out


def origin(url: Any) -> tuple[str, str, int | None]:
    """``(scheme, host, port)`` of a URL (default ports filled in), for the "same server?" check."""
    parts = urlsplit(str(url or "").strip())
    scheme = parts.scheme.lower()
    try:
        port = parts.port or {"http": 80, "https": 443}.get(scheme)
    except ValueError:
        port = None
    return scheme, (parts.hostname or "").lower(), port


def same_origin(a: Any, b: Any) -> bool:
    return origin(a) == origin(b)


def clean_config(
    kind: str, cfg: dict[str, Any], old: dict[str, Any] | None = None, require_secret: bool = True
) -> dict[str, Any]:
    """Validate and normalize the connection settings. ``secret`` given as ``None`` (or absent)
    keeps the stored one from ``old``, a string replaces it (``""`` clears it). A missing secret is
    an error unless ``require_secret`` is off (settings import)."""
    old = old or {}
    if kind not in KINDS:
        raise ValueError("tipo di media server sconosciuto")
    out: dict[str, Any] = {"url": validate_url(cfg.get("url"), "URL del server")}
    secret = cfg.get("secret")
    # the stored secret is only kept for the same server: another scheme / host / port would
    # receive it (the credentials are never sent to an address the user did not enter them for)
    moved = bool(old.get("url")) and not same_origin(old.get("url"), out["url"])
    out["secret"] = (
        ("" if moved else old.get("secret", "")) if secret is None else str(secret).strip()
    )
    if not out["secret"] and require_secret:
        if moved and secret is None:
            raise ValueError("l'indirizzo del server è cambiato: inserisci di nuovo la password o la chiave")
        raise ValueError(
            {"navidrome": "password mancante", "jellyfin": "chiave API mancante", "plex": "token mancante"}[kind]
        )
    if kind == "navidrome":
        user = str(cfg.get("username") or "").strip()
        if not user:
            raise ValueError("nome utente mancante")
        out["username"] = user
    else:
        scan = cfg.get("scan") or "partial"
        if scan not in ("partial", "full"):
            raise ValueError("modalità di scansione non valida")
        out["scan"] = scan
    if kind == "plex":
        secs = cfg.get("sections")
        if isinstance(secs, str):
            secs = [x for x in secs.replace(";", ",").split(",")]
        if not isinstance(secs, list):
            raise ValueError("le sezioni devono essere una lista di numeri")
        clean: list[str] = []
        for x in secs:
            x = str(x).strip()
            if not x:
                continue
            if not x.isdigit():
                raise ValueError(f"id di sezione non valido: «{x}» (un numero)")
            if x not in clean:
                clean.append(x)
        if not clean:
            raise ValueError("indica almeno una sezione Plex (id)")
        out["sections"] = clean
    return out


def server_view(s: MediaServer) -> dict[str, Any]:
    """The server as the API shows it: secrets never leave the backend."""
    cfg = s.config or {}
    view: dict[str, Any] = {
        "id": s.id,
        "name": s.name,
        "kind": s.kind,
        "enabled": s.enabled,
        "url": cfg.get("url", ""),
        "has_secret": bool(cfg.get("secret")),
        "destinations": list(s.destinations or []),
        "path_map": list(s.path_map or []),
        "timeout": s.timeout,
        "last": {
            "at": (s.last_at if s.last_at.tzinfo else s.last_at.replace(tzinfo=UTC)).isoformat() if s.last_at else None,
            "ok": s.last_ok,
            "message": s.last_message,
        },
    }
    if s.kind == "navidrome":
        view["username"] = cfg.get("username", "")
    else:
        view["scan"] = cfg.get("scan", "partial")
    if s.kind == "plex":
        view["sections"] = list(cfg.get("sections") or [])
    return view


# ------------------------------------------------------------------ paths


def map_path(path: str, path_map: list[dict[str, str]]) -> str | None:
    """Translate a container path with the longest matching prefix. With no mapping at all the path
    is used as it is; with a mapping and no match the result is ``None``."""
    if not path_map:
        return path
    best: dict[str, str] | None = None
    for m in path_map:
        pre = m["from"]
        if (path == pre or path.startswith(pre.rstrip("/") + "/") or pre == "/") and (
            best is None or len(pre) > len(best["from"])
        ):
            best = m
    if best is None:
        return None
    rest = path[len(best["from"]):] if best["from"] != "/" else path
    to = best["to"]
    sep = "\\" if ("\\" in to and "/" not in to) else "/"
    if sep == "\\":
        rest = rest.replace("/", "\\")
    return (to.rstrip("/\\") + rest) if rest else (to or "/")


# ------------------------------------------------------------------ requests


@dataclass
class Req:
    method: str
    url: str
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes | None = None
    what: str = ""  # short label for messages


@dataclass
class Plan:
    requests: list[Req]
    scanned: int  # folders asked for (0 = full scan)
    notes: list[str] = field(default_factory=list)


def subsonic_params(cfg: dict[str, Any], salt: str | None = None) -> dict[str, str]:
    salt = salt or secrets.token_hex(8)
    token = hashlib.md5((cfg["secret"] + salt).encode()).hexdigest()  # noqa: S324 - Subsonic API
    return {"u": cfg["username"], "t": token, "s": salt, "v": SUBSONIC_VERSION, "c": CLIENT_NAME, "f": "json"}


def build_scan(
    kind: str, cfg: dict[str, Any], paths: list[str], path_map: list[dict[str, str]],
    salt: str | None = None,
) -> Plan:
    """The HTTP requests that ask ``kind`` to rescan the album folders ``paths`` (container
    paths). Navidrome has no partial scan; for the others the paths are mapped to the server's
    view and anything that cannot be mapped (or too many folders) turns into a full refresh."""
    base = cfg["url"].rstrip("/")
    if kind == "navidrome":
        q = urlencode(subsonic_params(cfg, salt))
        return Plan([Req("GET", f"{base}/rest/startScan.view?{q}", {}, None, "startScan")], 0)
    notes: list[str] = []
    mapped: list[str] = []
    if cfg.get("scan", "partial") == "partial" and paths:
        for p in paths:
            m = map_path(p, path_map)
            if m is None:
                notes.append(f"percorso non mappato: «{p}»")
                mapped = []
                break
            if m not in mapped:
                mapped.append(m)
        if len(mapped) > MAX_PATHS:
            notes.append(f"più di {MAX_PATHS} cartelle")
            mapped = []
    full = not mapped
    if notes:
        notes = [", ".join(notes) + ": scansione completa"]
    if kind == "jellyfin":
        headers = {"X-Emby-Token": cfg["secret"], "Accept": "application/json"}
        if full:
            return Plan([Req("POST", f"{base}/Library/Refresh", headers, None, "refresh")], 0, notes)
        body = json.dumps({"Updates": [{"Path": p, "UpdateType": "Modified"} for p in mapped]}).encode()
        return Plan(
            [Req("POST", f"{base}/Library/Media/Updated", {**headers, "Content-Type": "application/json"}, body,
                 "Media/Updated")],
            len(mapped), notes,
        )
    headers = {"X-Plex-Token": cfg["secret"], "Accept": "application/json"}
    reqs: list[Req] = []
    for sec in cfg["sections"]:
        if full:
            reqs.append(Req("GET", f"{base}/library/sections/{quote(sec)}/refresh", headers, None, f"sezione {sec}"))
        else:
            reqs.extend(
                Req("GET", f"{base}/library/sections/{quote(sec)}/refresh?" + urlencode({"path": p}, quote_via=quote),
                    headers, None, f"sezione {sec}")
                for p in mapped
            )
    return Plan(reqs, len(mapped), notes)


def build_test(kind: str, cfg: dict[str, Any], salt: str | None = None) -> list[Req]:
    """Read-only requests that check address and credentials (no scan is started)."""
    base = cfg["url"].rstrip("/")
    if kind == "navidrome":
        return [Req("GET", f"{base}/rest/ping.view?" + urlencode(subsonic_params(cfg, salt)), {}, None, "ping")]
    if kind == "jellyfin":
        return [Req("GET", f"{base}/System/Info", {"X-Emby-Token": cfg["secret"], "Accept": "application/json"},
                    None, "System/Info")]
    return [Req("GET", f"{base}/library/sections", {"X-Plex-Token": cfg["secret"], "Accept": "application/json"},
                None, "sezioni")]


# ------------------------------------------------------------------ transport


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: the tokens are in the request headers / query and must not be
    forwarded to another address."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]  # noqa: ANN001, ANN201
        return None


OPENER = urllib.request.build_opener(_NoRedirect)


def http_send(req: Req, timeout: float) -> tuple[int, bytes]:
    r = urllib.request.Request(req.url, data=req.body, headers=req.headers, method=req.method)  # noqa: S310
    try:
        with OPENER.open(r, timeout=timeout) as resp:
            return resp.status, resp.read(1 << 20)
    except urllib.error.HTTPError as exc:
        if exc.code in (301, 302, 303, 307, 308):
            raise MediaServerError(
                f"il server risponde con un reindirizzamento (HTTP {exc.code}): "
                "controlla l'URL (http/https, porta, percorso); FlacFlow non lo segue"
            ) from exc
        return exc.code, exc.read(4096) if exc.fp else b""


Transport = Callable[[Req, float], tuple[int, bytes]]


def describe_error(exc: BaseException) -> str:
    """A short Italian message for a network problem; the raw Python detail is only logged."""
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    log.info("media server: %s: %s", type(exc).__name__, exc)
    if isinstance(reason, ssl.SSLError):
        return "certificato o connessione sicura (TLS) non validi: controlla http/https e il certificato del server"
    if isinstance(reason, TimeoutError):
        return "tempo scaduto: il server non risponde"
    if isinstance(reason, socket.gaierror):
        return "indirizzo non trovato: controlla il nome del server nell'URL"
    if isinstance(reason, ConnectionRefusedError):
        return "connessione rifiutata: il server non è raggiungibile (controlla indirizzo e porta)"
    if isinstance(reason, OSError):
        return "connessione non riuscita: il server non è raggiungibile"
    return "errore di comunicazione con il server"


def _public_message(exc: BaseException) -> tuple[bool, str]:
    """(False, message) for the UI: a MediaServerError already is Italian text, anything else is mapped."""
    if isinstance(exc, MediaServerError):
        return False, str(exc)[:300] or "errore"
    return False, describe_error(exc)


def http_status_message(status: int) -> str:
    if status in (401, 403):
        return f"credenziali rifiutate (HTTP {status})"
    if status == 404:
        return "indirizzo non trovato (HTTP 404): controlla l'URL e il percorso"
    return f"HTTP {status}"


def _check_response(kind: str, req: Req, status: int, body: bytes) -> None:
    if status == 404 and kind == "plex" and "/sections/" in req.url:
        raise MediaServerError(f"sezione Plex non trovata ({req.what})")
    if status >= 400:
        raise MediaServerError(http_status_message(status))
    if kind == "navidrome":
        try:
            resp = json.loads(body.decode("utf-8", "replace"))["subsonic-response"]
        except (ValueError, KeyError, TypeError) as exc:
            raise MediaServerError("risposta non valida (non è un server Subsonic?)") from exc
        if resp.get("status") != "ok":
            err = resp.get("error") or {}
            raise MediaServerError(f"Navidrome: {str(err.get('message') or 'errore')[:150]} (codice {err.get('code', '?')})")


def execute(kind: str, reqs: list[Req], timeout: float, transport: Transport) -> bytes:
    """Run the requests in order; one retry on a connection problem or a 5xx. Returns the body of
    the last response. Raises :class:`MediaServerError` with a short Italian message."""
    body = b""
    for req in reqs:
        last = "errore sconosciuto"
        for _attempt in range(1 + RETRIES):
            try:
                status, body = transport(req, timeout)
                if status >= 500:
                    last = f"HTTP {status}"
                    continue
                _check_response(kind, req, status, body)
                break
            except MediaServerError:
                raise
            except (OSError, ValueError) as exc:  # URLError, timeouts, DNS, TLS, ...
                last = describe_error(exc)
        else:
            raise MediaServerError(last)
    return body


def _plex_section_ids(body: bytes) -> list[str]:
    try:
        dirs = json.loads(body.decode("utf-8", "replace"))["MediaContainer"].get("Directory", [])
        return [str(d.get("key")) for d in dirs]
    except (ValueError, KeyError, TypeError, AttributeError):
        return []


# ------------------------------------------------------------------ hub


@dataclass
class Trigger:
    run_id: int
    profile_name: str
    folders: dict[str, list[str]]  # destination -> absolute album folders written (container paths)


class MediaServerHub:
    """Starts the scans of the configured servers once an export is over."""

    def __init__(
        self, engine: Engine, notifier: Notifier | None = None, bus: EventBus | None = None
    ) -> None:
        self.engine = engine
        self.notifier = notifier
        self.bus = bus
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()
        self.transport: Transport = http_send  # tests may swap the transport

    # ---- export hook

    def trigger(self, t: Trigger) -> None:
        """Queue the scans; never raises, never blocks."""
        try:
            with Session(self.engine) as s:
                servers = [
                    (x.id, x.name, x.kind, dict(x.config), list(x.destinations or []),
                     list(x.path_map or []), x.timeout)
                    for x in s.exec(
                        select(MediaServer).where(col(MediaServer.enabled).is_(True))
                        .order_by(col(MediaServer.position), col(MediaServer.id))
                    ).all()
                ]
            jobs = []
            for sid, name, kind, cfg, dests, pmap, timeout in servers:
                paths = sorted({p for d in dests for p in t.folders.get(d, [])})
                if paths:
                    jobs.append((sid, name, kind, cfg, pmap, timeout, paths))
            if not jobs:
                return
        except Exception:  # noqa: BLE001
            log.exception("scansione dei media server non preparata")
            return
        th = threading.Thread(target=self._run, args=(t, jobs), name="media-scan", daemon=True)
        with self._lock:
            self._threads = [x for x in self._threads if x.is_alive()]
            self._threads.append(th)
        th.start()

    def wait(self, timeout: float = 10.0) -> None:
        with self._lock:
            threads = list(self._threads)
        for th in threads:
            th.join(timeout)

    def _run(self, t: Trigger, jobs: list[tuple[Any, ...]]) -> None:
        results: list[dict[str, Any]] = []
        try:
            with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
                results = list(pool.map(lambda j: self._scan_one(*j), jobs))
        except Exception:  # noqa: BLE001
            log.exception("scansione dei media server interrotta")
        report = {"servers": results, "at": utcnow().isoformat()}
        try:
            with Session(self.engine) as s:
                run = s.get(ExportRun, t.run_id)
                if run is not None:
                    run.media_report = report
                    s.add(run)
                    s.commit()
        except Exception:  # noqa: BLE001
            log.exception("report dei media server non salvato")
        if self.bus is not None:
            self.bus.publish("export.media", {"run_id": t.run_id})
        if self.notifier is not None:
            for r in results:
                if not r["ok"]:
                    self.notifier.notify(EVENT, {
                        "run_id": t.run_id, "profile_name": t.profile_name,
                        "server": r["name"], "kind": r["kind"], "error": r["message"],
                    })

    def _scan_one(
        self, sid: int, name: str, kind: str, cfg: dict[str, Any], pmap: list[dict[str, str]],
        timeout: int, paths: list[str],
    ) -> dict[str, Any]:
        ok, message, scanned = True, "Scansione richiesta", 0
        try:
            plan = build_scan(kind, cfg, paths, pmap)
            execute(kind, plan.requests, timeout, self.transport)
            scanned = plan.scanned
            if plan.notes:
                message = "Scansione richiesta (" + "; ".join(plan.notes) + ")"
        except Exception as exc:  # noqa: BLE001 - a scan never breaks anything
            ok, message = _public_message(exc)
            log.warning("scansione di «%s» non riuscita: %s: %s", name, type(exc).__name__, exc)
        self._record(sid, ok, message)
        return {"id": sid, "name": name, "kind": kind, "ok": ok, "message": message, "folders": scanned}

    def _record(self, sid: int | None, ok: bool, message: str) -> None:
        try:
            with Session(self.engine) as s:
                x = s.get(MediaServer, sid)
                if x is not None:
                    x.last_at, x.last_ok, x.last_message = utcnow(), ok, message
                    s.add(x)
                    s.commit()
        except Exception:  # noqa: BLE001
            log.exception("stato dell'ultima scansione non salvato")

    # ---- Prova

    def test(self, server_id: int) -> tuple[bool, str]:
        """Synchronous check of address and credentials (the user is waiting); no scan starts."""
        with Session(self.engine) as s:
            x = s.get(MediaServer, server_id)
            if x is None:
                raise KeyError(server_id)
            kind, cfg, timeout = x.kind, dict(x.config), x.timeout
        ok, text = True, "Connessione riuscita"
        try:
            reqs = build_test(kind, cfg)
            body = execute(kind, reqs, timeout, self.transport)
            if kind == "plex":
                have = _plex_section_ids(body)
                missing = [x for x in cfg.get("sections", []) if have and x not in have]
                if missing:
                    ok, text = False, "Sezioni Plex inesistenti: " + ", ".join(missing)
        except Exception as exc:  # noqa: BLE001
            ok, text = _public_message(exc)
        self._record(server_id, ok, text)
        return ok, text
