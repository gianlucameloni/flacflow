"""Backend messages (DESIGN 15.3): every text shown to the user is a ``Msg`` (stable code + parameters).

A ``Msg`` is a plain ``dict`` ``{"code", "params"}``, so it is JSON-serialisable and is what gets stored in
the database; it is rendered into a language only when it leaves the server (API response, SSE, notification).
Catalogs: ``it.py`` (source of truth, today's wording) and ``en.py``; same keys and placeholders.
"""

from __future__ import annotations

import contextvars
import re
from collections.abc import Mapping
from typing import Any

from .en import EN
from .it import IT

LANGS = ("it", "en")
DEFAULT_LANG = "it"
CATALOGS: dict[str, dict[str, Any]] = {"it": IT, "en": EN}

_lang: contextvars.ContextVar[str] = contextvars.ContextVar("flacflow_lang", default=DEFAULT_LANG)


class Msg(dict):  # type: ignore[type-arg]
    """``Msg("export.path_exists", path="/x")`` -> ``{"code": "export.path_exists", "params": {"path": "/x"}}``."""

    def __init__(self, code: str, /, **params: Any) -> None:
        super().__init__(code=code, params={k: _plain(v) for k, v in params.items()})

    @property
    def code(self) -> str:
        return self["code"]

    @property
    def params(self) -> dict[str, Any]:
        return self["params"]


def _plain(v: Any) -> Any:
    """Parameters stay JSON-friendly: nested messages are kept as plain dicts, paths become text."""
    if isinstance(v, Msg):
        return dict(v)
    if isinstance(v, (str, int, float, bool, dict)) or v is None:
        return v
    if isinstance(v, (list, tuple, set)):
        return [_plain(x) for x in v]
    return str(v)


def msg(code: str, /, **params: Any) -> Msg:
    return Msg(code, **params)


def dec(value: float, digits: int = 1) -> dict[str, str]:
    """A decimal parameter (``21.5``): shown as ``21,5`` in Italian and ``21.5`` in English."""
    return {"$num": f"{value:.{digits}f}"}


def join(items: list[Any], sep: str = "; ") -> Msg:
    """Several messages (or plain texts) shown one after the other."""
    return Msg("join", items=list(items), sep=sep)


def raw(text: str) -> Msg:
    """A text that is not translatable (a tool's own output, a name): shown as is."""
    return Msg("raw", text=text)


def is_msg(v: Any) -> bool:
    return (
        isinstance(v, dict)
        and isinstance(v.get("code"), str)
        and isinstance(v.get("params"), dict)
        and set(v) <= {"code", "params", "message"}
    )


def as_msg(v: Any) -> Msg:
    """A stored message (dict, or a legacy plain text kept as is) as a ``Msg``."""
    if isinstance(v, Msg):
        return v
    if is_msg(v):
        return Msg(v["code"], **v["params"])
    return raw(str(v))


def get_lang() -> str:
    return _lang.get()


def set_lang(lang: str) -> contextvars.Token[str]:
    return _lang.set(lang if lang in LANGS else DEFAULT_LANG)


def reset_lang(token: contextvars.Token[str]) -> None:
    _lang.reset(token)


def pick_lang(value: str | None) -> str | None:
    if not value:
        return None
    v = value.strip().lower().split("-")[0].split("_")[0]
    return v if v in LANGS else None


def parse_accept_language(header: str | None) -> str | None:
    """First supported language of an ``Accept-Language`` header, by quality."""
    if not header:
        return None
    items: list[tuple[float, int, str]] = []
    for i, part in enumerate(header.split(",")):
        tag, _, q = part.strip().partition(";q=")
        try:
            w = float(q) if q else 1.0
        except ValueError:
            w = 0.0
        items.append((-w, i, tag))
    for _, _, tag in sorted(items):
        got = pick_lang(tag)
        if got:
            return got
    return None


def resolve_lang(header: str | None = None, query: str | None = None, accept: str | None = None) -> str:
    """``X-FlacFlow-Lang``, else the ``lang`` query parameter (SSE), else ``Accept-Language``, else the default."""
    return pick_lang(header) or pick_lang(query) or parse_accept_language(accept) or DEFAULT_LANG


_PLACEHOLDER = re.compile(r"\{(\w+)\}")


def _select(template: Any, params: Mapping[str, Any]) -> str:
    if isinstance(template, str):
        return template
    n = params.get("n", 0)
    try:
        n = int(n)
    except (TypeError, ValueError):
        n = 0
    if n == 0 and "zero" in template:
        return str(template["zero"])
    return str(template["one"] if n == 1 else template["other"])


def render(m: Any, lang: str | None = None) -> str:
    """Text of a message in ``lang`` (default: the request language). Plain strings (rows written before
    codes existed) come back unchanged."""
    if not is_msg(m):
        return m if isinstance(m, str) else str(m)
    lang = lang if lang in LANGS else get_lang()
    code = m["code"]
    if code == "join":  # a list of messages joined with a separator
        sep = str(m["params"].get("sep", "; "))
        return sep.join(render(x, lang) for x in m["params"].get("items", []))
    template = CATALOGS[lang].get(code)
    if template is None:
        template = IT.get(code)
    if template is None:
        return code
    params = m["params"]
    text = _select(template, params)

    def sub(match: re.Match[str]) -> str:
        k = match.group(1)
        if k not in params:
            return match.group(0)
        v = params[k]
        if is_msg(v):
            return render(v, lang)
        if isinstance(v, dict) and "$num" in v:  # a decimal number: the separator follows the language
            return str(v["$num"]).replace(".", ",") if lang == "it" else str(v["$num"])
        return str(v)

    return _PLACEHOLDER.sub(sub, text)


def view(m: Any, lang: str | None = None) -> Any:
    """API shape of a message: ``{"code", "params", "message"}``; legacy text stays a string."""
    if not is_msg(m):
        return m
    return {"code": m["code"], "params": {k: view(v, lang) for k, v in m["params"].items()}, "message": render(m, lang)}


def localize(obj: Any, lang: str | None = None) -> Any:
    """Walks a JSON-like structure and adds ``message`` to every stored message found in it."""
    if is_msg(obj):
        return view(obj, lang)
    if isinstance(obj, dict):
        return {k: localize(v, lang) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [localize(v, lang) for v in obj]
    return obj


class LocalizedError(Exception):
    """An error whose text is a message. ``str(exc)`` is the Italian rendering (logs, tests)."""

    def __init__(self, message: Any = None, /) -> None:
        self.msg: Msg = as_msg(message if message is not None else "")
        super().__init__(render(self.msg, "it"))

    def __str__(self) -> str:
        return render(self.msg, "it")


def error_msg(exc: BaseException) -> Msg:
    """Message of any exception: its own, or its text as is."""
    m = getattr(exc, "msg", None)
    if isinstance(m, dict) and is_msg(m):
        return m if isinstance(m, Msg) else Msg(m["code"], **m["params"])
    return raw(str(exc))


def detail(m: Msg | BaseException, lang: str | None = None, **extra: Any) -> dict[str, Any]:
    """``HTTPException`` detail: ``{"code", "params", "message"}`` (+ extra keys such as ``errors``)."""
    if isinstance(m, BaseException):
        m = error_msg(m)
    out = view(m, lang)
    out.update(extra)
    return out  # type: ignore[no-any-return]


def fail(status: int, code: str | Msg, /, **params: Any) -> Any:
    """``raise fail(404, "workspace.none")``: an ``HTTPException`` whose detail is a message."""
    from fastapi import HTTPException

    m = code if isinstance(code, Msg) else Msg(code, **params)
    return HTTPException(status, detail(m))


class LocalizedValueError(LocalizedError, ValueError):
    """A ``ValueError`` (so validators and ``except ValueError`` keep working) carrying a message."""


def validation_msg(exc: Any) -> Msg:
    """Message of a pydantic ``ValidationError``: the first error's own message when a validator raised one."""
    errs = exc.errors()
    first = errs[0] if errs else {}
    err = (first.get("ctx") or {}).get("error")
    if isinstance(err, LocalizedError):
        return err.msg
    loc = ".".join(str(x) for x in first.get("loc", ()))
    return raw((f"{loc}: " if loc else "") + str(first.get("msg", exc)))


def code_of(v: Any) -> str | None:
    """Code of a stored message (None for a legacy plain text)."""
    return v["code"] if is_msg(v) else None


class LocalizedOSError(LocalizedError, OSError):
    """An ``OSError`` carrying a message (so ``except OSError`` keeps working)."""


def os_msg(exc: BaseException) -> Msg:
    """Message of a failed file operation: its own, else the system's text (``strerror``) as is."""
    if isinstance(exc, LocalizedError):
        return exc.msg
    return raw(getattr(exc, "strerror", None) or str(exc))


def label_of(v: Any) -> Any:
    """A changeset label sent by a client: a ``{"code", "params"}`` message stays one, a plain text stays text."""
    if is_msg(v):
        return Msg(v["code"], **v["params"])
    if isinstance(v, str):
        return v or None
    return None


class LocalizedLookupError(LocalizedError, LookupError):
    """A ``LookupError`` carrying a message."""
