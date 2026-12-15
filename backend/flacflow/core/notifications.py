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
from ..i18n import LANGS, LocalizedError, LocalizedValueError, Msg, error_msg, is_msg, join, render
from .http_policy import OPENER, same_origin

log = logging.getLogger("flacflow.notifications")

KINDS = ("ntfy", "gotify", "webhook")
EVENTS: dict[str, str] = {
    e: f"notify.event.{e}"
    for e in (
        "export_finished", "export_failed", "cleanup_done", "purchases_new", "integrity_problems",
        "audit_problems", "media_server_failed", "hook_failed", "auto_done", "auto_attention", "backup_failed",
    )
}
TIMEOUT = 5.0
RETRIES = 1
DEFAULT_TEMPLATE = (
    '{"event": "{event}", "title": "{title}", "message": "{message}", "app": "FlacFlow"}'
)
PLACEHOLDERS = ("event", "title", "message", "app", "version")
MASK = "********"


SETTING_LANGUAGE = "notification_language"
DEFAULT_LANGUAGE = "it"


class NotificationError(LocalizedError):
    pass


@dataclass
class Message:
    """A notification: ``title`` and ``body`` are messages (code + params), rendered in the notification
    language when sent; ``lang`` is that language."""

    event: str
    title: Any
    body: Any
    data: dict[str, Any]
    lang: str = DEFAULT_LANGUAGE

    @property
    def title_text(self) -> str:
        return render(self.title, self.lang)

    @property
    def body_text(self) -> str:
        return render(self.body, self.lang)


def get_language(session: Session) -> str:
    from .export import profiles as prof

    v = prof.get_setting(session, SETTING_LANGUAGE, DEFAULT_LANGUAGE)
    return v if v in LANGS else DEFAULT_LANGUAGE


def validate_language(v: Any) -> str:
    if v not in LANGS:
        raise LocalizedValueError(Msg("notify.v.language"))
    return str(v)


# ------------------------------------------------------------------ validation


def validate_url(raw: Any, what: Any = "URL") -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise LocalizedValueError(Msg("notify.v.missing", what=what))
    raw = raw.strip()
    try:
        parts = urlsplit(raw)
        valid = parts.scheme in ("http", "https") and parts.hostname and parts.port != 0
    except ValueError:
        valid = False
    if not valid:
        raise LocalizedValueError(Msg("notify.v.url_invalid", what=what))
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
        raise LocalizedValueError(Msg("notify.v.template_missing"))
    sample = render_template(template, {k: "x" for k in PLACEHOLDERS})
    try:
        json.loads(sample)
    except ValueError as exc:
        raise LocalizedValueError(Msg("notify.v.template_json", error=str(exc))) from exc
    return template


def _header_name_ok(name: str) -> bool:
    return bool(name) and all(c.isalnum() or c in "-_" for c in name)


def clean_config(
    kind: str, cfg: dict[str, Any], old: dict[str, Any] | None = None, require_secret: bool = True
) -> dict[str, Any]:
    """Validate and normalize the provider settings. ``token`` / ``headers`` given as ``None``
    (or absent) keep the stored value only at the same origin; a string / dict replaces it. A missing Gotify
    token is an error unless ``require_secret`` is off (settings import)."""
    old = old or {}
    if kind not in KINDS:
        raise LocalizedValueError(Msg("notify.v.unknown_kind"))
    out: dict[str, Any] = {"url": validate_url(cfg.get("url"), Msg("notify.v.what_server_url"))}
    if not same_origin(old.get("url"), out["url"]):
        old = {}
    token = cfg.get("token")
    out["token"] = old.get("token", "") if token is None else str(token).strip()
    if kind == "ntfy":
        topic = str(cfg.get("topic") or "").strip()
        if not topic or any(c in topic for c in "/\\ \x00"):
            raise LocalizedValueError(Msg("notify.v.topic"))
        out["topic"] = topic
        try:
            prio = int(cfg.get("priority", 3))
        except (TypeError, ValueError) as exc:
            raise LocalizedValueError(Msg("notify.v.priority_5")) from exc
        if not 1 <= prio <= 5:
            raise LocalizedValueError(Msg("notify.v.priority_5"))
        out["priority"] = prio
    elif kind == "gotify":
        if not out["token"] and require_secret:
            raise LocalizedValueError(Msg("notify.v.token_missing"))
        try:
            prio = int(cfg.get("priority", 5))
        except (TypeError, ValueError) as exc:
            raise LocalizedValueError(Msg("notify.v.priority_10")) from exc
        if not 0 <= prio <= 10:
            raise LocalizedValueError(Msg("notify.v.priority_10"))
        out["priority"] = prio
    else:
        out["method"] = "POST"
        out["template"] = validate_template(cfg.get("template") or DEFAULT_TEMPLATE)
        headers = cfg.get("headers")
        if headers is None:
            out["headers"] = dict(old.get("headers") or {})
        else:
            if not isinstance(headers, dict):
                raise LocalizedValueError(Msg("notify.v.headers_dict"))
            clean: dict[str, str] = {}
            for k, v in headers.items():
                k = str(k).strip()
                if not _header_name_ok(k):
                    raise LocalizedValueError(Msg("notify.v.header_name", name=k))
                v = str(v)
                if any(c in v for c in "\r\n\x00"):
                    raise LocalizedValueError(Msg("notify.v.header_value", name=k))
                clean[k] = v
            out["headers"] = clean
        out.pop("token", None)
    return out


def clean_events(events: Any) -> list[str]:
    if not isinstance(events, list):
        raise LocalizedValueError(Msg("notify.v.events_list"))
    bad = [e for e in events if e not in EVENTS]
    if bad:
        raise LocalizedValueError(Msg("notify.v.unknown_event", event=bad[0]))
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


def _short(v: Any, n: int) -> Any:
    """Plain texts are cut to ``n`` characters; a message stays whole."""
    return v if isinstance(v, dict) else str(v)[:n]


def _names_text(names: list[str], n: int) -> Any:
    shown = ", ".join(names[:5])
    return Msg("notify.names_more", names=shown, more=n - 5) if n > 5 else shown


def build_message(event: str, data: dict[str, Any], lang: str = DEFAULT_LANGUAGE) -> Message:
    """The message of an event (language neutral: codes and parameters; ``lang`` is for the sender)."""
    title: Any = Msg(EVENTS[event]) if event in EVENTS else event
    if event == "export_finished":
        t = data.get("totals", {})
        ok = int(t.get("verified", 0)) + int(t.get("written", 0))
        parts = [Msg("notify.n_files_written", n=ok)]
        for key, code in (("skipped", "notify.n_skipped"), ("error", "notify.n_errors"),
                          ("verify_failed", "notify.n_verify_failed")):
            if t.get(key):
                parts.append(Msg(code, n=int(t[key])))
        profile, plist = data.get("profile_name", ""), join(parts, sep=", ")
        if data.get("errors"):
            body = Msg("notify.body.export_finished_err", profile=profile, parts=plist,
                       error=_short(data["errors"][0], 200))
        else:
            body = Msg("notify.body.export_finished", profile=profile, parts=plist)
    elif event == "export_failed":
        status = str(data.get("status"))
        reason = Msg(f"notify.export_failed.{status}" if status in ("error", "cancelled", "interrupted")
                     else "notify.export_failed.default")
        profile = data.get("profile_name", "")
        body = (Msg("notify.body.export_failed_err", reason=reason, profile=profile, error=_short(data["error"], 300))
                if data.get("error") else Msg("notify.body.export_failed", reason=reason, profile=profile))
    elif event == "cleanup_done":
        m = str(data.get("mode"))
        if m == "archive" and data.get("copy_only"):
            m = "archive_copy"
        mode: Any = Msg(f"notify.mode.{m}") if m in ("keep", "archive", "archive_copy", "delete") else str(data.get("mode", ""))
        albums, tracks = Msg("notify.n_albums", n=int(data.get("albums", 0))), Msg("notify.n_tracks", n=int(data.get("tracks", 0)))
        body = (Msg("notify.body.cleanup_err", mode=mode, albums=albums, tracks=tracks,
                    errors=Msg("notify.n_errors", n=int(data["errors"])))
                if data.get("errors") else Msg("notify.body.cleanup", mode=mode, albums=albums, tracks=tracks))
    elif event == "purchases_new":
        names = list(data.get("names", []))
        n = int(data.get("count", len(names)))
        if data.get("summary"):  # after a restart (DESIGN 14.6): the app keeps no memory of what it announced
            title = Msg("notify.title.purchases_summary")
            body = (Msg("notify.body.purchases_summary_names", n=n, names=_names_text(names, n))
                    if names else Msg("notify.body.purchases_summary", n=n))
        else:
            title = Msg("notify.title.purchase_one") if n == 1 else Msg("notify.event.purchases_new")
            body = Msg("notify.body.purchases_new", names=_names_text(names, n))
    elif event == "integrity_problems":
        corrupt = Msg("notify.n_corrupt", n=int(data.get("corrupt", 0)))
        ws = data.get("workspace", "")
        body = (Msg("notify.body.integrity_err", corrupt=corrupt, failed=Msg("notify.n_check_failed", n=int(data["error"])), workspace=ws)
                if data.get("error") else Msg("notify.body.integrity", corrupt=corrupt, workspace=ws))
    elif event == "audit_problems":
        bits = [
            Msg(code, n=int(data[k]))
            for k, code in (("errors", "notify.n_files_errors"), ("manifest", "notify.n_manifest"),
                            ("checksum", "notify.n_checksum"), ("warnings", "notify.n_warnings"))
            if data.get(k)
        ]
        body = Msg("notify.body.audit", bits=join(bits, sep=", "), checked=Msg("notify.n_checked", n=int(data.get("checked", 0))))
    elif event == "media_server_failed":
        err = _short(data["error"], 250) if data.get("error") else Msg("notify.scan_failed")
        kw = {"server": data.get("server", ""), "kind": str(data.get("kind", "")).capitalize(), "error": err}
        body = (Msg("notify.body.media_failed_profile", profile=data["profile_name"], **kw)
                if data.get("profile_name") else Msg("notify.body.media_failed", **kw))
    elif event == "hook_failed":
        err = _short(data["error"], 200) if data.get("error") else Msg("notify.hook_failed")
        kw = {"script": data.get("script", ""), "error": err}
        body = (Msg("notify.body.hook_failed_profile", profile=data["profile_name"], **kw)
                if data.get("profile_name") else Msg("notify.body.hook_failed", **kw))
    elif event == "auto_done":
        m = str(data.get("mode"))
        kw = {"name": data.get("name", ""), "albums": Msg("notify.n_albums", n=int(data.get("albums", 0))),
              "tracks": Msg("notify.n_tracks", n=int(data.get("tracks", 0))),
              "provider": data.get("provider", ""), "profile": data.get("profile", "")}
        body = (Msg("notify.body.auto_done_mode", mode=Msg(f"notify.auto_mode.{m}"), **kw)
                if m in ("keep", "archive") else Msg("notify.body.auto_done", **kw))
    elif event == "auto_attention":
        title = Msg("notify.event.auto_attention")
        prov = f" ({data['provider']})" if data.get("provider") else ""
        body = Msg("notify.body.auto_attention", name=data.get("name", ""), provider=prov,
                   reason=_short(data["reason"], 300) if data.get("reason") else Msg("notify.no_reason"))
    elif event == "backup_failed":
        body = Msg("notify.body.backup_failed", error=_short(data["error"], 300) if data.get("error") else Msg("notify.unknown_error"))
    elif event == "test":
        title = Msg("notify.title.test")
        body = Msg("notify.body.test")
    else:
        body = ""
    return Message(event, title, body, data, lang)


# ------------------------------------------------------------------ sending


def _post(url: str, data: bytes, headers: dict[str, str]) -> None:
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")  # noqa: S310
    with OPENER.open(req, timeout=TIMEOUT) as resp:  # noqa: S310
        if resp.status >= 400:
            raise NotificationError(Msg("notify.http", code=resp.status))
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
            "Title": _header_text(msg.title_text),
            "Priority": str(cfg.get("priority", 3)),
            "Tags": "musical_note",
            "Content-Type": "text/plain; charset=utf-8",
        }
        if cfg.get("token"):
            headers["Authorization"] = "Bearer " + cfg["token"]
        return f"{base}/{cfg['topic']}", msg.body_text.encode(), headers
    if kind == "gotify":
        payload = {"title": msg.title_text, "message": msg.body_text or msg.title_text,
                   "priority": int(cfg.get("priority", 5))}
        return (
            f"{base}/message",
            json.dumps(payload).encode(),
            {"Content-Type": "application/json", "X-Gotify-Key": cfg["token"]},
        )
    body = render_template(
        cfg.get("template") or DEFAULT_TEMPLATE,
        {"event": msg.event, "title": msg.title_text, "message": msg.body_text, "app": "FlacFlow",
         "version": version},
    )
    headers = {"Content-Type": "application/json", **(cfg.get("headers") or {})}
    return cfg["url"], _with_code(body, msg).encode(), headers


def _with_code(body: str, msg: Message) -> str:
    """The webhook payload also carries the stable ``code`` and ``params`` of the body (DESIGN 15.3),
    whatever the user's template says."""
    try:
        doc = json.loads(body)
    except ValueError:
        return body
    if not isinstance(doc, dict):
        return body
    m = msg.body if is_msg(msg.body) else None
    doc.setdefault("code", m["code"] if m else "")
    doc.setdefault("params", m["params"] if m else {})
    return json.dumps(doc, ensure_ascii=False)


def send_once(kind: str, cfg: dict[str, Any], msg: Message, version: str = "") -> None:
    """Send with one retry; raises ``NotificationError`` with a short message."""
    url, body, headers = build_request(kind, cfg, msg, version)
    last: Any = Msg("notify.unknown_error")
    for _attempt in range(1 + RETRIES):
        try:
            _post(url, body, headers)
            return
        except urllib.error.HTTPError as exc:
            last = Msg("notify.http", code=exc.code)
            if 300 <= exc.code < 500 and exc.code != 429:
                break  # a client error will not fix itself
        except urllib.error.URLError as exc:
            last = Msg("notify.conn_failed", reason=str(exc.reason))
        except TimeoutError:
            last = Msg("notify.timeout")
        except (OSError, NotificationError, ValueError) as exc:
            last = Msg("error.exception", type=type(exc).__name__, error=str(exc))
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
            with Session(self.engine) as s:
                msg = build_message(event, data or {}, get_language(s))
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
                th.start()
                self._threads.append(th)

    def send_test(self, target_id: int) -> tuple[bool, Any]:
        """Synchronous test send (the user is waiting for the answer)."""
        with Session(self.engine) as s:
            t = s.get(NotificationTarget, target_id)
            if t is None:
                raise KeyError(target_id)
            kind, cfg = t.kind, dict(t.config)
            lang = get_language(s)
        return self._deliver(target_id, kind, cfg, build_message("test", {}, lang))

    def wait(self, timeout: float = 10.0) -> None:
        """Join the pending deliveries (tests, shutdown)."""
        with self._lock:
            threads = list(self._threads)
        for t in threads:
            t.join(timeout)

    def _deliver(self, tid: int | None, kind: str, cfg: dict[str, Any], msg: Message) -> tuple[bool, Any]:
        ok, text = True, Msg("notify.sent")
        try:
            self.sender(kind, cfg, msg, self.version)
        except Exception as exc:  # noqa: BLE001 - a notification never breaks anything
            ok, text = False, error_msg(exc)
            log.warning("notifica «%s» non inviata (target %s): %s", msg.event, tid, render(text, "it"))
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
