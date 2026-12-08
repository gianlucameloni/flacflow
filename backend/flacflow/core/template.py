"""Template engine (DESIGN section 6.1): parser, renderer and path sanitization.

Syntax::

    {var}                    variable (tag or derived), case-insensitive
    {track:02}               zero-padded when the value is numeric (otherwise as is)
    {albumartist|artist}     fallback chain: first non-empty value
    {cond?text}              text included when cond is truthy (non-empty and not "0")
    {!cond?text}             negation; ``text`` may contain any template construct
    {{  }}                   literal braces

``/`` in the *template text* separates path segments; values never create segments.
Inside a conditional text a ``}}`` is read as a literal brace when the rest of the template
still parses that way, otherwise as "close this condition" followed by the outer ``}``.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache

from ..i18n import LocalizedValueError, Msg
from . import tags as T

SEP = "\x00"  # internal marker for "/" coming from the template text (never from values)
MAX_SEGMENT_BYTES = 255
MAX_PAD = 20

DEFAULT_REPLACEMENTS: dict[str, str] = {
    ":": " -",
    "/": "-",
    "\\": "-",
    "*": "",
    "?": "",
    '"': "",
    "<": "",
    ">": "",
    "|": "",
}


class TemplateError(LocalizedValueError):
    def __init__(self, message: Msg, position: int) -> None:
        super().__init__(Msg("template.error_at", message=message, position=position))
        self.message = message
        self.position = position


# ------------------------------------------------------------------ AST


@dataclass(frozen=True)
class Text:
    text: str


@dataclass(frozen=True)
class Var:
    names: tuple[str, ...]
    width: int | None
    pos: int


@dataclass(frozen=True)
class Cond:
    names: tuple[str, ...]
    negate: bool
    body: tuple[Node, ...]
    pos: int


Node = Text | Var | Cond


# ------------------------------------------------------------------ parser


class _Parser:
    def __init__(self, source: str) -> None:
        self.s = source
        self.i = 0
        self.open_conds: list[int] = []

    def parse(self) -> list[Node]:
        nodes = self.body(0)
        return nodes

    def body(self, depth: int) -> list[Node]:
        s = self.s
        out: list[Node] = []
        buf: list[str] = []

        def flush() -> None:
            if buf:
                out.append(Text("".join(buf)))
                buf.clear()

        while self.i < len(s):
            c = s[self.i]
            if c == "{":
                if s.startswith("{{", self.i):
                    buf.append("{")
                    self.i += 2
                    continue
                flush()
                out.append(self.expr(depth))
                continue
            if c == "}":
                if depth == 0:
                    if s.startswith("}}", self.i):
                        buf.append("}")
                        self.i += 2
                        continue
                    raise TemplateError(Msg("template.unbalanced_close"), self.i)
                if s.startswith("}}", self.i):
                    saved, n_open = self.i, len(self.open_conds)
                    self.i += 2
                    try:
                        rest = self.body(depth)
                    except TemplateError:
                        self.i = saved
                        del self.open_conds[n_open:]
                    else:
                        buf.append("}")
                        flush()
                        return [*out, *rest]
                flush()
                return out  # caller consumes the closing brace
            buf.append(c)
            self.i += 1
        if depth > 0:
            raise TemplateError(Msg("template.cond_unclosed"), self.open_conds[-1])
        flush()
        return out

    def expr(self, depth: int) -> Node:
        s = self.s
        start = self.i
        self.i += 1
        negate = False
        if self.i < len(s) and s[self.i] == "!":
            negate = True
            self.i += 1
        h_start = self.i
        while self.i < len(s) and s[self.i] not in "?}{":
            self.i += 1
        if self.i >= len(s):
            raise TemplateError(Msg("template.brace_unclosed"), start)
        if s[self.i] == "{":
            raise TemplateError(Msg("template.brace_unexpected"), self.i)
        header = s[h_start : self.i]
        names_part, colon, fmt = header.partition(":")
        names = tuple(n.strip() for n in names_part.split("|"))
        if any(not n for n in names):
            raise TemplateError(Msg("template.var_empty"), h_start)
        width: int | None = None
        if colon:
            f = fmt.strip()
            if not re.fullmatch(r"\d{1,2}", f) or int(f) > MAX_PAD:
                raise TemplateError(Msg("template.format_invalid", fmt=fmt), h_start)
            width = int(f)
        if s[self.i] == "}":
            self.i += 1
            if negate:
                raise TemplateError(Msg("template.negation"), start)
            return Var(names, width, start)
        # '?'
        if width is not None:
            raise TemplateError(Msg("template.format_cond"), h_start)
        self.i += 1
        self.open_conds.append(start)
        body = self.body(depth + 1)
        self.open_conds.pop()
        self.i += 1
        return Cond(names, negate, tuple(body), start)


@lru_cache(maxsize=512)
def _parse_cached(source: str) -> tuple[Node, ...]:
    return tuple(_Parser(source).parse())


def parse(source: str) -> list[Node]:
    """Parse ``source``; raises :class:`TemplateError` with the position of the problem."""
    return list(_parse_cached(source))


def validate(source: str) -> TemplateError | None:
    try:
        parse(source)
    except TemplateError as exc:
        return exc
    return None


# ------------------------------------------------------------------ context


def _first_int(tags: T.Tags, *keys: str) -> int | None:
    for k in keys:
        v = T.leading_int(T.get_first(tags, k))
        if v is not None:
            return v
    return None


def _slash_total(tags: T.Tags, key: str) -> int | None:
    raw = T.get_first(tags, key)
    if raw is None:
        return None
    m = re.match(r"\s*\d+\s*/\s*(\d+)", raw)
    return int(m.group(1)) if m else None


def album_is_multidisc(items: list[tuple[T.Tags, int | None]]) -> bool:
    """True if DISCTOTAL > 1 on any track or more than one distinct disc number exists.

    ``items`` = (tags, suggested_disc) per track; a folder-derived suggestion counts when the
    DISCNUMBER tag is missing.
    """
    discs: set[int] = set()
    for tags, suggested in items:
        total = _first_int(tags, "DISCTOTAL", "TOTALDISCS") or _slash_total(tags, "DISCNUMBER")
        if total is not None and total > 1:
            return True
        d = _first_int(tags, "DISCNUMBER")
        if d is None:
            d = suggested
        if d is not None:
            discs.add(d)
    return len(discs) > 1


@dataclass
class TemplateContext:
    tags: T.Tags
    multidisc: bool = False
    ext: str = ""
    provider: str = ""
    samplerate: int | None = None
    bitdepth: int | None = None
    suggested_disc: int | None = None
    _derived: dict[str, str] | None = field(default=None, repr=False, compare=False)

    def derived(self) -> dict[str, str]:
        if self._derived is None:
            tags = self.tags
            date = T.get_first(tags, "DATE") or T.get_first(tags, "YEAR") or ""
            m = re.search(r"\d{4}", date)
            disc = _first_int(tags, "DISCNUMBER")
            if disc is None:
                disc = self.suggested_disc
            track = _first_int(tags, "TRACKNUMBER")
            tracktotal = _first_int(tags, "TRACKTOTAL", "TOTALTRACKS")
            if tracktotal is None:
                tracktotal = _slash_total(tags, "TRACKNUMBER")
            disctotal = _first_int(tags, "DISCTOTAL", "TOTALDISCS")
            if disctotal is None:
                disctotal = _slash_total(tags, "DISCNUMBER")

            def s(v: int | None) -> str:
                return "" if v is None else str(v)

            self._derived = {
                "year": m.group(0) if m else "",
                "disc": s(disc),
                "disctotal": s(disctotal),
                "track": s(track),
                "tracktotal": s(tracktotal),
                "multidisc": "1" if self.multidisc else "",
                "ext": self.ext.lstrip("."),
                "provider": self.provider,
                "samplerate": s(self.samplerate),
                "bitdepth": s(self.bitdepth),
            }
        return self._derived

    def get(self, name: str) -> str | None:
        """Value of a variable; ``None`` if it is neither derived nor present as a tag."""
        n = name.strip().casefold()
        d = self.derived()
        if n in d:
            return d[n]
        k = T.find_key(self.tags, n)
        if k is None:
            return None
        return ", ".join(v for v in self.tags[k] if v)


DERIVED_VARS = (
    "year",
    "disc",
    "disctotal",
    "track",
    "tracktotal",
    "multidisc",
    "ext",
    "provider",
    "samplerate",
    "bitdepth",
)


# ------------------------------------------------------------------ sanitization


@dataclass
class SanitizeConfig:
    replacements: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_REPLACEMENTS))
    max_bytes: int = MAX_SEGMENT_BYTES


def _apply_table(value: str, table: dict[str, str]) -> str:
    out = []
    for ch in value:
        if ch == SEP:
            continue
        if ord(ch) < 0x20 or ord(ch) == 0x7F:
            continue
        out.append(table.get(ch, ch))
    return "".join(out)


def truncate_bytes(value: str, max_bytes: int) -> str:
    raw = value.encode("utf-8")
    if len(raw) <= max_bytes:
        return value
    return raw[:max_bytes].decode("utf-8", errors="ignore")


_HIDDEN = re.compile(r"^\.+")


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().rstrip(" .")


def sanitize_segment(value: str, config: SanitizeConfig | None = None) -> str:
    """Sanitize one already-assembled path segment (may return "")."""
    cfg = config or SanitizeConfig()
    seg = _clean(_apply_table(value, cfg.replacements))
    return _clean(truncate_bytes(seg, cfg.max_bytes))


# ------------------------------------------------------------------ rendering


@dataclass
class RenderResult:
    text: str
    empty_vars: list[str] = field(default_factory=list)
    unknown_vars: list[str] = field(default_factory=list)


def _truthy(value: str) -> bool:
    return value.strip() not in ("", "0")


class _Renderer:
    def __init__(self, ctx: TemplateContext, cfg: SanitizeConfig | None) -> None:
        self.ctx = ctx
        self.cfg = cfg  # None = plain text mode (no sanitizing, "/" is ordinary)
        self.empty: list[str] = []
        self.unknown: list[str] = []
        self.sanitized_empty: list[str] = []  # non-empty values that vanish when sanitized

    def chain(self, names: tuple[str, ...]) -> str:
        unknown: list[str] = []
        for n in names:
            v = self.ctx.get(n)
            if v is None:
                unknown.append(n)
            elif v.strip():
                return v
        for n in unknown:
            if n.casefold() not in self.unknown:
                self.unknown.append(n.casefold())
        return ""

    def render(self, nodes: list[Node] | tuple[Node, ...]) -> str:
        out: list[str] = []
        for node in nodes:
            if isinstance(node, Text):
                out.append(node.text.replace("/", SEP) if self.cfg else node.text)
            elif isinstance(node, Var):
                v = self.chain(node.names)
                if not v.strip():
                    label = "|".join(node.names)
                    if label not in self.empty:
                        self.empty.append(label)
                    continue
                if node.width is not None and v.strip().isascii() and v.strip().isdigit():
                    v = v.strip().zfill(node.width)
                if self.cfg:
                    v = _apply_table(v, self.cfg.replacements)
                    if not _clean(v):
                        label = "|".join(node.names)
                        if label not in self.sanitized_empty:
                            self.sanitized_empty.append(label)
                out.append(v)
            else:
                truth = _truthy(self.chain(node.names))
                if truth != node.negate:
                    out.append(self.render(node.body))
        return "".join(out)


def render_text(template: str, ctx: TemplateContext) -> RenderResult:
    """Render without path semantics or sanitizing (used by the ``tag_set`` rule)."""
    r = _Renderer(ctx, None)
    text = r.render(parse(template))
    return RenderResult(text, r.empty, r.unknown)


@dataclass
class PathResult:
    segments: list[str]
    empty_vars: list[str]
    unknown_vars: list[str]
    dropped: int = 0  # path segments that rendered empty and were removed
    sanitized_empty: list[str] = field(default_factory=list)  # {vars} whose value sanitized to ""

    @property
    def path(self) -> str:
        return "/".join(self.segments)


def render_path(
    template: str,
    ctx: TemplateContext,
    config: SanitizeConfig | None = None,
    *,
    reserve_last: int = 0,
) -> PathResult:
    """Render a path template into sanitized segments.

    ``reserve_last`` bytes are kept free on the last segment (for the file extension, which is
    appended by the caller).
    """
    cfg = config or SanitizeConfig()
    r = _Renderer(ctx, cfg)
    # NFC: macOS/SMB shares normalize file names, so NFD tags must not produce NFD paths (and the
    # 255-byte limit is measured on the composed form)
    raw = unicodedata.normalize("NFC", r.render(parse(template)))
    segments: list[str] = []
    dropped = 0
    for part in raw.split(SEP):
        seg = _clean(_apply_table(part, cfg.replacements))
        if seg:
            segments.append(seg)
        else:
            dropped += 1
    segments = [_clean(truncate_bytes(s, cfg.max_bytes)) for s in segments]
    if segments and reserve_last:
        segments[-1] = _clean(truncate_bytes(segments[-1], cfg.max_bytes - reserve_last))
    # a leading dot would create a hidden file/folder: each leading dot becomes "_"
    segments = [_HIDDEN.sub(lambda m: "_" * len(m.group()), s) for s in segments if s]
    return PathResult(segments, r.empty, r.unknown, dropped, r.sanitized_empty)
