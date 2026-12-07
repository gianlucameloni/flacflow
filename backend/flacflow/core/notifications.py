"""Notifications (DESIGN 13.6): ntfy, Gotify and generic webhook targets.

Sending never blocks or breaks the caller: ``Notifier.notify`` hands the work to a daemon thread,
every request has a short timeout and one retry, and the outcome (success or the error) is kept on
the target as "ultimo invio". Secrets (tokens, header values) live in the database and are never
returned by the API.
"""

from __future__ import annotations

import base64
import json
import logging
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from ..db.models import NotificationTarget, utcnow

log = logging.getLogger("flacflow.notifications")

KINDS = ("ntfy", "gotify", "webhook")
EVENTS: dict[str, str] = {
    "export_finished": "Export terminato",
    "export_failed": "Export fallito o interrotto",
    "cleanup_done": "Pulizia completata",
    "purchases_new": "Nuovi acquisti trovati",
    "integrity_problems": "Problemi di integrità trovati",
    "audit_problems": "Verifica cartella: problemi trovati",
    "media_server_failed": "Media server: scansione non riuscita",
    "auto_done": "Modalità automatica: acquisto elaborato",
    "auto_attention": "Richiede intervento",
    "backup_failed": "Backup non riuscito",
}
TIMEOUT = 5.0
RETRIES = 1
DEFAULT_TEMPLATE = (
    '{"event": "{event}", "title": "{title}", "message": "{message}", "app": "FlacFlow"}'
)
PLACEHOLDERS = ("event", "title", "message", "app", "version")
MASK = "********"


class NotificationError(Exception):
    pass


@dataclass
class Message:
    event: str
    title: str
    body: str
    data: dict[str, Any]


# ------------------------------------------------------------------ validation


def validate_url(raw: Any, what: str = "URL") -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{what} mancante")
    raw = raw.strip()
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"{what} non valido: usa un indirizzo http:// o https://")
    return raw


def render_template(template: str, values: dict[str, str]) -> str:
    """Substitute ``{placeholder}`` with the JSON-escaped value (so the result stays valid JSON
    when the placeholders sit inside string literals)."""
    out = template
    for k in PLACEHOLDERS:
        out = out.replace("{" + k + "}", json.dumps(values.get(k, ""), ensure_ascii=False)[1:-1])
    return out


def validate_template(template: Any) -> str:
    if not isinstance(template, str) or not template.strip():
        raise ValueError("modello del corpo mancante")
    sample = render_template(template, {k: "x" for k in PLACEHOLDERS})
    try:
        json.loads(sample)
    except ValueError as exc:
        raise ValueError(f"il modello del corpo non è un JSON valido ({exc})") from exc
    return template


def _header_name_ok(name: str) -> bool:
    return bool(name) and all(c.isalnum() or c in "-_" for c in name)


def clean_config(
    kind: str, cfg: dict[str, Any], old: dict[str, Any] | None = None, require_secret: bool = True
) -> dict[str, Any]:
    """Validate and normalize the provider settings. ``token`` / ``headers`` given as ``None``
    (or absent) keep the stored value from ``old``; a string / dict replaces it. A missing Gotify
    token is an error unless ``require_secret`` is off (settings import)."""
    old = old or {}
    if kind not in KINDS:
        raise ValueError("tipo di notifica sconosciuto")
    out: dict[str, Any] = {"url": validate_url(cfg.get("url"), "URL del server")}
    token = cfg.get("token")
    out["token"] = old.get("token", "") if token is None else str(token).strip()
    if kind == "ntfy":
        topic = str(cfg.get("topic") or "").strip()
        if not topic or any(c in topic for c in "/\\ \x00"):
            raise ValueError("argomento (topic) mancante o non valido")
        out["topic"] = topic
        try:
            prio = int(cfg.get("priority", 3))
        except (TypeError, ValueError) as exc:
            raise ValueError("priorità non valida (1-5)") from exc
        if not 1 <= prio <= 5:
            raise ValueError("priorità non valida (1-5)")
        out["priority"] = prio
    elif kind == "gotify":
        if not out["token"] and require_secret:
            raise ValueError("token dell'applicazione mancante")
        try:
            prio = int(cfg.get("priority", 5))
        except (TypeError, ValueError) as exc:
            raise ValueError("priorità non valida (0-10)") from exc
        if not 0 <= prio <= 10:
            raise ValueError("priorità non valida (0-10)")
        out["priority"] = prio
    else:
        out["method"] = "POST"
        out["template"] = validate_template(cfg.get("template") or DEFAULT_TEMPLATE)
        headers = cfg.get("headers")
        if headers is None:
            out["headers"] = dict(old.get("headers") or {})
        else:
            if not isinstance(headers, dict):
                raise ValueError("le intestazioni devono essere un elenco nome/valore")
            clean: dict[str, str] = {}
            for k, v in headers.items():
                k = str(k).strip()
                if not _header_name_ok(k):
                    raise ValueError(f"nome di intestazione non valido: «{k}»")
                v = str(v)
                if any(c in v for c in "\r\n\x00"):
                    raise ValueError(f"valore non valido per l'intestazione «{k}»")
                clean[k] = v
            out["headers"] = clean
        out.pop("token", None)
    return out


def clean_events(events: Any) -> list[str]:
    if not isinstance(events, list):
        raise ValueError("gli eventi devono essere una lista")
    bad = [e for e in events if e not in EVENTS]
    if bad:
        raise ValueError(f"evento sconosciuto: {bad[0]}")
    return [e for e in EVENTS if e in events]


def target_view(t: NotificationTarget) -> dict[str, Any]:
    """The target as the API shows it: secrets never leave the server."""
    cfg = t.config or {}
    view: dict[str, Any] = {
        "id": t.id,
        "name": t.name,
        "kind": t.kind,
        "enabled": t.enabled,
        "events": list(t.events or []),
        "url": cfg.get("url", ""),
        "has_token": bool(cfg.get("token")),
        "last": {
            "at": (t.last_at if t.last_at.tzinfo else t.last_at.replace(tzinfo=UTC)).isoformat() if t.last_at else None,
            "ok": t.last_ok,
            "message": t.last_message,
        },
    }
    if t.kind in ("ntfy", "gotify"):
        view["priority"] = cfg.get("priority")
    if t.kind == "ntfy":
        view["topic"] = cfg.get("topic", "")
    if t.kind == "webhook":
        view["method"] = "POST"
        view["template"] = cfg.get("template", DEFAULT_TEMPLATE)
        view["header_names"] = sorted((cfg.get("headers") or {}).keys())
    return view


# ------------------------------------------------------------------ messages


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def build_message(event: str, data: dict[str, Any]) -> Message:
    title = EVENTS.get(event, event)
    if event == "export_finished":
        t = data.get("totals", {})
        ok = int(t.get("verified", 0)) + int(t.get("written", 0))
        parts = [f"{_plural(ok, 'file scritto', 'file scritti')}"]
        for key, one, many in (
            ("skipped", "saltato", "saltati"),
            ("error", "errore", "errori"),
            ("verify_failed", "verifica fallita", "verifiche fallite"),
        ):
            if t.get(key):
                parts.append(_plural(int(t[key]), one, many))
        body = f"Profilo «{data.get('profile_name', '')}»: " + ", ".join(parts) + "."
        if data.get("errors"):
            body += " Primo errore: " + str(data["errors"][0])[:200]
    elif event == "export_failed":
        reason = {
            "error": "Export fallito",
            "cancelled": "Export annullato",
            "interrupted": "Export interrotto",
        }.get(str(data.get("status")), "Export non completato")
        body = f"{reason} (profilo «{data.get('profile_name', '')}»)."
        if data.get("error"):
            body += " " + str(data["error"])[:300]
    elif event == "cleanup_done":
        mode = {"keep": "Tieni", "archive": "Archivia", "delete": "Elimina"}.get(
            str(data.get("mode")), str(data.get("mode", ""))
        )
        body = f"{mode}: {_plural(int(data.get('albums', 0)), 'album', 'album')}, " \
               f"{_plural(int(data.get('tracks', 0)), 'traccia', 'tracce')}."
        if data.get("errors"):
            body += f" {_plural(int(data['errors']), 'errore', 'errori')}."
    elif event == "purchases_new":
        names = list(data.get("names", []))
        n = int(data.get("count", len(names)))
        if data.get("summary"):  # after a restart (DESIGN 14.6): the app keeps no memory of what it announced
            title = "Acquisti da processare"
            body = f"{n} acquisti da processare" if n != 1 else "1 acquisto da processare"
            body += (": " + ", ".join(names[:5]) + (f" e altri {n - 5}" if n > 5 else "")) if names else ""
            body += "."
        else:
            title = "Nuovo acquisto trovato" if n == 1 else "Nuovi acquisti trovati"
            body = ", ".join(names[:5]) + (f" e altri {n - 5}" if n > 5 else "") + "."
    elif event == "integrity_problems":
        body = (
            f"{_plural(int(data.get('corrupt', 0)), 'file corrotto', 'file corrotti')}"
            + (f", {_plural(int(data['error']), 'controllo non riuscito', 'controlli non riusciti')}"
               if data.get("error") else "")
            + f" nel workspace «{data.get('workspace', '')}»."
        )
    elif event == "audit_problems":
        bits = [
            _plural(int(data[k]), one, many)
            for k, one, many in (
                ("errors", "file con errori", "file con errori"),
                ("manifest", "differenza dal manifest", "differenze dal manifest"),
                ("warnings", "avviso", "avvisi"),
            )
            if data.get(k)
        ]
        body = ", ".join(bits) + f" su {_plural(int(data.get('checked', 0)), 'file controllato', 'file controllati')}."
    elif event == "media_server_failed":
        body = (
            f"{data.get('server', '')} ({str(data.get('kind', '')).capitalize()}): "
            f"{str(data.get('error') or 'scansione non riuscita')[:250]}"
            + (f" Export «{data['profile_name']}»." if data.get("profile_name") else "")
        )
    elif event == "auto_done":
        mode = {"keep": "lasciato in /source", "archive": "archiviato"}.get(str(data.get("mode")), "")
        body = (
            f"{data.get('name', '')}: {_plural(int(data.get('albums', 0)), 'album', 'album')}, "
            f"{_plural(int(data.get('tracks', 0)), 'traccia', 'tracce')} "
            f"({data.get('provider', '')}, profilo «{data.get('profile', '')}»)"
            + (f"; originale {mode}." if mode else ".")
        )
    elif event == "auto_attention":
        title = "Richiede intervento"
        prov = f" ({data['provider']})" if data.get("provider") else ""
        body = f"{data.get('name', '')}{prov}: {str(data.get('reason') or 'motivo non indicato')[:300]}"
    elif event == "backup_failed":
        body = "Backup della configurazione non riuscito: " + str(data.get("error") or "errore sconosciuto")[:300]
    elif event == "test":
        title = "Notifica di prova"
        body = "FlacFlow riesce a raggiungere questo servizio."
    else:
        body = ""
    return Message(event, title, body, data)


# ------------------------------------------------------------------ sending


def _post(url: str, data: bytes, headers: dict[str, str]) -> None:
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")  # noqa: S310
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:  # noqa: S310
        if resp.status >= 400:
            raise NotificationError(f"HTTP {resp.status}")
        resp.read(4096)


def _header_text(s: str) -> str:
    """HTTP header values are latin-1 at best: non-ASCII text goes out RFC 2047 encoded (ntfy
    understands it)."""
    if s.isascii():
        return s
    return "=?UTF-8?B?" + base64.b64encode(s.encode()).decode() + "?="


def build_request(
    kind: str, cfg: dict[str, Any], msg: Message, version: str = ""
) -> tuple[str, bytes, dict[str, str]]:
    """``(url, body, headers)`` of the HTTP POST for one message."""
    base = cfg["url"].rstrip("/")
    if kind == "ntfy":
        headers = {
            "Title": _header_text(msg.title),
            "Priority": str(cfg.get("priority", 3)),
            "Tags": "musical_note",
            "Content-Type": "text/plain; charset=utf-8",
        }
        if cfg.get("token"):
            headers["Authorization"] = "Bearer " + cfg["token"]
        return f"{base}/{cfg['topic']}", msg.body.encode(), headers
    if kind == "gotify":
        payload = {"title": msg.title, "message": msg.body or msg.title,
                   "priority": int(cfg.get("priority", 5))}
        return (
            f"{base}/message",
            json.dumps(payload).encode(),
            {"Content-Type": "application/json", "X-Gotify-Key": cfg["token"]},
        )
    body = render_template(
        cfg.get("template") or DEFAULT_TEMPLATE,
        {"event": msg.event, "title": msg.title, "message": msg.body, "app": "FlacFlow",
         "version": version},
    )
    headers = {"Content-Type": "application/json", **(cfg.get("headers") or {})}
    return cfg["url"], body.encode(), headers


def send_once(kind: str, cfg: dict[str, Any], msg: Message, version: str = "") -> None:
    """Send with one retry; raises ``NotificationError`` with a short Italian message."""
    url, body, headers = build_request(kind, cfg, msg, version)
    last = "errore sconosciuto"
    for _attempt in range(1 + RETRIES):
        try:
            _post(url, body, headers)
            return
        except urllib.error.HTTPError as exc:
            last = f"HTTP {exc.code}"
            if 400 <= exc.code < 500 and exc.code != 429:
                break  # a client error will not fix itself
        except urllib.error.URLError as exc:
            last = f"connessione non riuscita ({exc.reason})"
        except TimeoutError:
            last = "tempo scaduto"
        except (OSError, NotificationError, ValueError) as exc:
            last = f"{type(exc).__name__}: {exc}"
    raise NotificationError(last)


class Notifier:
    """Dispatches events to every enabled target that subscribed to them."""

    def __init__(self, engine: Engine, version: str = "") -> None:
        self.engine = engine
        self.version = version
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()
        # tests may swap the transport
        self.sender: Callable[[str, dict[str, Any], Message, str], None] = send_once

    def notify(self, event: str, data: dict[str, Any] | None = None) -> None:
        """Queue the event; never raises, never blocks."""
        try:
            msg = build_message(event, data or {})
            with Session(self.engine) as s:
                targets = [
                    (t.id, t.kind, dict(t.config))
                    for t in s.exec(
                        select(NotificationTarget)
                        .where(col(NotificationTarget.enabled).is_(True))
                        .order_by(col(NotificationTarget.position), col(NotificationTarget.id))
                    ).all()
                    if event in (t.events or [])
                ]
        except Exception:  # noqa: BLE001
            log.exception("notifica non preparata")
            return
        for tid, kind, cfg in targets:
            th = threading.Thread(
                target=self._deliver, args=(tid, kind, cfg, msg), name="notify", daemon=True
            )
            with self._lock:
                self._threads = [t for t in self._threads if t.is_alive()]
                self._threads.append(th)
            th.start()

    def send_test(self, target_id: int) -> tuple[bool, str]:
        """Synchronous test send (the user is waiting for the answer)."""
        with Session(self.engine) as s:
            t = s.get(NotificationTarget, target_id)
            if t is None:
                raise KeyError(target_id)
            kind, cfg = t.kind, dict(t.config)
        return self._deliver(target_id, kind, cfg, build_message("test", {}))

    def wait(self, timeout: float = 10.0) -> None:
        """Join the pending deliveries (tests, shutdown)."""
        with self._lock:
            threads = list(self._threads)
        for t in threads:
            t.join(timeout)

    def _deliver(self, tid: int | None, kind: str, cfg: dict[str, Any], msg: Message) -> tuple[bool, str]:
        ok, text = True, "Inviata"
        try:
            self.sender(kind, cfg, msg, self.version)
        except Exception as exc:  # noqa: BLE001 - a notification never breaks anything
            ok, text = False, str(exc)[:300]
            log.warning("notifica «%s» non inviata (target %s): %s", msg.event, tid, text)
        try:
            with Session(self.engine) as s:
                t = s.get(NotificationTarget, tid)
                if t is not None:
                    t.last_at = utcnow()
                    t.last_ok = ok
                    t.last_message = text
                    s.add(t)
                    s.commit()
        except Exception:  # noqa: BLE001
            log.exception("stato dell'ultimo invio non salvato")
        return ok, text
