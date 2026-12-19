"""Template engine (DESIGN section 6.1): parser, renderer and path sanitization.

Syntax::

    {var}                    variable (tag or derived), case-insensitive
    {track:02}               zero-padded when the value is numeric (otherwise as is)
    {albumartist|artist}     fallback chain: first non-empty value
    {artist|upper}           functions after a pipe (DESIGN 17.4), chainable: {artist|initial|upper}
    {tag:name}               the tag called "name" even when it is also a function name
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
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache

from ..i18n import LocalizedValueError, Msg
from . import tags as T

SEP = "\x00"  # internal marker for "/" coming from the template text (never from values)
MAX_SEGMENT_BYTES = 255
MAX_PAD = 20

DEFAULT_REPLACEMENTS: dict[str, str] = {
    "/": "／",
    "\\": "＼",
    ":": "：",
    "*": "＊",
    "?": "？",
    '"': "＂",
    "<": "＜",
    ">": "＞",
    "|": "｜",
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
class VarRef:
    """A variable inside an expression: the value when the current one is still empty."""

    name: str


@dataclass(frozen=True)
class Fn:
    """A pipe function with its (already validated) arguments."""

    name: str
    args: tuple[str, ...]
    apply: Callable[[list[str]], list[str]]


Step = VarRef | Fn


@dataclass(frozen=True)
class Var:
    names: tuple[str, ...]  # variable names only (fallback chain), for the callers that inspect them
    width: int | None
    pos: int
    steps: tuple[Step, ...] = ()


@dataclass(frozen=True)
class Cond:
    names: tuple[str, ...]
    negate: bool
    body: tuple[Node, ...]
    pos: int
    steps: tuple[Step, ...] = ()


Node = Text | Var | Cond


# ------------------------------------------------------------------ functions (DESIGN 17.4)

# leading articles stripped by ``initial`` (matched case-insensitively, followed by a space; "L'" directly)
INITIAL_ARTICLES = ("The", "A", "An", "Il", "Lo", "La", "I", "Gli", "Le", "L'", "Un", "Una", "Uno")
MAX_CUT = 255
MAX_REGEX = 200


def _joined(values: list[str]) -> str:
    return ", ".join(v for v in values if v)


def _title(s: str) -> str:
    return re.sub(
        r"(?<![\w'\u2019])\w[\w'\u2019]*",
        lambda m: m.group()[0].upper() + m.group()[1:].lower(),
        s,
    )


def _strip_article(s: str) -> str:
    t = s.lstrip()
    low = t.casefold()
    for art in INITIAL_ARTICLES:
        a = art.casefold()
        if a.endswith("'"):
            n = len(a)
            hit = low[:n] in (a, a[:-1] + "\u2019")
        else:
            n = len(a)
            hit = low.startswith(a) and len(t) > n and t[n].isspace()
        if hit and t[n:].strip():
            return t[n:].lstrip()
    return t


def initial_of(s: str) -> str:
    """First letter for A-Z folders: articles skipped, digits -> "0-9", accents dropped on Latin."""
    t = _strip_article(s)
    for ch in t:
        if not ch.isalnum():
            continue
        if ch.isdigit():
            return "0-9"
        if unicodedata.name(ch, "").startswith("LATIN"):
            return unicodedata.normalize("NFKD", ch)[0].upper()[:1]
        return ch
    return ""


def _int_arg(fn: str, raw: str, lo: int, hi: int, pos: int) -> int:
    t = raw.strip()
    if not re.fullmatch(r"\d{1,4}", t) or not lo <= int(t) <= hi:
        raise TemplateError(Msg("template.fn_arg_int", name=fn, arg=raw, lo=lo, hi=hi), pos)
    return int(t)


def _per_text(f: Callable[[str], str]) -> Callable[[list[str]], list[str]]:
    return lambda vals: [f(_joined(vals))]


def _mk_upper(a: tuple[str, ...], pos: int):
    return _per_text(str.upper)


def _mk_lower(a: tuple[str, ...], pos: int):
    return _per_text(str.lower)


def _mk_title(a: tuple[str, ...], pos: int):
    return _per_text(_title)


def _mk_initial(a: tuple[str, ...], pos: int):
    return _per_text(initial_of)


def _mk_first(a: tuple[str, ...], pos: int):
    return lambda vals: [next((v for v in vals if v), "")]


def _mk_left(a: tuple[str, ...], pos: int):
    n = _int_arg("left", a[0], 1, MAX_CUT, pos)
    return _per_text(lambda s: s[:n])


def _mk_right(a: tuple[str, ...], pos: int):
    n = _int_arg("right", a[0], 1, MAX_CUT, pos)
    return _per_text(lambda s: s[-n:])


def _mk_pad(a: tuple[str, ...], pos: int):
    n = _int_arg("pad", a[0], 1, MAX_PAD, pos)
    return _per_text(lambda s: s.strip().zfill(n) if s.strip().isascii() and s.strip().isdigit() else s)


def _mk_replace(a: tuple[str, ...], pos: int):
    old, new = a
    if not old:
        raise TemplateError(Msg("template.fn_empty_arg", name="replace"), pos)
    return _per_text(lambda s: s.replace(old, new))


def _mk_regex(a: tuple[str, ...], pos: int):
    pattern, repl = a
    if not pattern:
        raise TemplateError(Msg("template.fn_empty_arg", name="regex"), pos)
    if len(pattern) > MAX_REGEX:
        raise TemplateError(Msg("template.regex_too_long", max=MAX_REGEX), pos)
    try:
        rx = re.compile(pattern)
    except re.error as exc:
        raise TemplateError(Msg("template.regex_invalid", error=str(exc)), pos) from None
    for ref in re.findall(r"(?<!\\)\\(\d+)", repl):
        if int(ref) > rx.groups:
            raise TemplateError(Msg("template.regex_group", ref=ref), pos)
    try:
        rx.sub(repl, "")
    except (re.error, IndexError) as exc:
        raise TemplateError(Msg("template.regex_invalid", error=str(exc)), pos) from None
    return _per_text(lambda s: rx.sub(repl, s))


def _mk_default(a: tuple[str, ...], pos: int):
    text = a[0]
    return lambda vals: vals if _joined(vals).strip() else [text]


# name -> (number of arguments, builder)
FUNCTIONS: dict[str, tuple[int, Callable]] = {
    "upper": (0, _mk_upper),
    "lower": (0, _mk_lower),
    "title": (0, _mk_title),
    "left": (1, _mk_left),
    "right": (1, _mk_right),
    "replace": (2, _mk_replace),
    "regex": (2, _mk_regex),
    "pad": (1, _mk_pad),
    "initial": (0, _mk_initial),
    "first": (0, _mk_first),
    "default": (1, _mk_default),
}


# ------------------------------------------------------------------ parser


ESCAPABLE = ("\\", ":", "|", "}", "{", "?")


def _split_unescaped(raw: str, sep: str) -> list[str]:
    parts: list[str] = []
    cur: list[str] = []
    i = 0
    while i < len(raw):
        c = raw[i]
        if c == "\\" and raw[i + 1 : i + 2] in ESCAPABLE:
            cur.append(raw[i : i + 2])
            i += 2
            continue
        if c == sep:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    parts.append("".join(cur))
    return parts


def _unescape(raw: str) -> str:
    return re.sub(r"\\([\\:|}{?])", r"\1", raw)


def _parse_header(header: str, pos: int) -> tuple[tuple[str, ...], int | None, tuple[Step, ...]]:
    """``a|b|upper|left:1`` (or ``track:02``) -> variable names, numeric width, steps.

    A segment after the first that is a function name (with the right number of arguments) is a
    function; anything else is a fallback variable. ``tag:name`` always names a variable.
    """
    segments = _split_unescaped(header, "|")
    names: list[str] = []
    steps: list[Step] = []
    width: int | None = None
    last = len(segments) - 1
    for i, seg in enumerate(segments):
        name_raw, *args_raw = _split_unescaped(seg, ":")
        name = _unescape(name_raw).strip()
        if not name:
            raise TemplateError(Msg("template.var_empty"), pos)
        spec = FUNCTIONS.get(name.casefold()) if i > 0 else None
        if spec is not None:
            n_args, build = spec
            if len(args_raw) != n_args:
                raise TemplateError(
                    Msg("template.fn_args", name=name.casefold(), expected=n_args, found=len(args_raw)), pos
                )
            args = tuple(_unescape(a) for a in args_raw)
            steps.append(Fn(name.casefold(), args, build(args, pos)))
            continue
        if args_raw:
            fmt = ":".join(_unescape(a) for a in args_raw)
            if name.casefold() == "tag" and len(args_raw) == 1 and not re.fullmatch(r"\s*\d{1,2}\s*", fmt):
                var = fmt.strip()
                if not var:
                    raise TemplateError(Msg("template.var_empty"), pos)
                names.append(var)
                steps.append(VarRef(var))
                continue
            f = fmt.strip()
            if i != last or not re.fullmatch(r"\d{1,2}", f) or int(f) > MAX_PAD:
                raise TemplateError(Msg("template.format_invalid", fmt=fmt), pos)
            width = int(f)
        names.append(name)
        steps.append(VarRef(name))
    return tuple(names), width, tuple(steps)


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
            self.i += 2 if s[self.i] == "\\" and s[self.i + 1 : self.i + 2] in ESCAPABLE else 1
        if self.i >= len(s):
            raise TemplateError(Msg("template.brace_unclosed"), start)
        if s[self.i] == "{":
            raise TemplateError(Msg("template.brace_unexpected"), self.i)
        header = s[h_start : self.i]
        names, width, steps = _parse_header(header, h_start)
        if s[self.i] == "}":
            self.i += 1
            if negate:
                raise TemplateError(Msg("template.negation"), start)
            return Var(names, width, start, steps)
        # '?'
        if width is not None:
            raise TemplateError(Msg("template.format_cond"), h_start)
        self.i += 1
        self.open_conds.append(start)
        body = self.body(depth + 1)
        self.open_conds.pop()
        self.i += 1
        return Cond(names, negate, tuple(body), start, steps)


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
    # the tags before the international titles were composed in (DESIGN 18.10); None = ``tags`` is the original
    orig_tags: T.Tags | None = None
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
                # DESIGN 17.5: true when the effective tags say COMPILATION=1 (also true / yes)
                "compilation": "1"
                if (T.get_first(tags, "COMPILATION") or "").strip().casefold() in ("1", "true", "yes", "y")
                else "",
                "ext": self.ext.lstrip("."),
                "provider": self.provider,
                "samplerate": s(self.samplerate),
                "bitdepth": s(self.bitdepth),
            }
            orig = self.orig_tags if self.orig_tags is not None else tags
            for base in ("title", "album", "artist", "albumartist"):
                self._derived[f"{base}_intl"] = ", ".join(v for v in T.get_values(tags, f"{base}_intl") if v)
                self._derived[f"{base}_orig"] = ", ".join(v for v in T.get_values(orig, base) if v)
        return self._derived

    def get_values(self, name: str) -> list[str] | None:
        """Values of a variable; ``None`` if it is neither derived nor present as a tag."""
        n = name.strip().casefold()
        d = self.derived()
        if n in d:
            return [d[n]]
        k = T.find_key(self.tags, n)
        if k is None:
            return None
        return [v for v in self.tags[k] if v]

    def get(self, name: str) -> str | None:
        """Value of a variable (multi-value tags joined with ", "); ``None`` if unknown."""
        vals = self.get_values(name)
        return None if vals is None else ", ".join(vals)


DERIVED_VARS = (
    "year",
    "disc",
    "disctotal",
    "track",
    "tracktotal",
    "multidisc",
    "compilation",
    "ext",
    "provider",
    "samplerate",
    "bitdepth",
    "title_intl",
    "album_intl",
    "artist_intl",
    "albumartist_intl",
    "title_orig",
    "album_orig",
    "artist_orig",
    "albumartist_orig",
)


# ------------------------------------------------------------------ sanitization


@dataclass
class SanitizeConfig:
    replacements: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_REPLACEMENTS))
    max_bytes: int = MAX_SEGMENT_BYTES
    strip_trailing_dots: bool = True
    collapse_spaces: bool = True
    dots_only: str = "．"

    def signature(self) -> dict[str, str]:
        # Preserve existing recovery signatures with the portable defaults. Replacement keys
        # are single characters, so these option names cannot collide with them.
        data = dict(self.replacements)
        if not self.strip_trailing_dots:
            data["strip_trailing_dots"] = "off"
        if not self.collapse_spaces:
            data["collapse_spaces"] = "off"
        if self.dots_only != "．":
            data["dots_only"] = self.dots_only
        return data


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


def _clean(value: str, cfg: SanitizeConfig) -> str:
    value = value.strip()
    if cfg.collapse_spaces:
        value = re.sub(r"\s+", " ", value)
    # Check again after truncation. Dot-only segments must never become relative paths.
    if cfg.strip_trailing_dots or not value.strip(" ."):
        return value.rstrip(" .")
    return value


def sanitize_segment(value: str, config: SanitizeConfig | None = None) -> str:
    """Sanitize one already-assembled path segment (may return "")."""
    cfg = config or SanitizeConfig()
    seg = _clean(_apply_table(value, cfg.replacements), cfg)
    return _clean(truncate_bytes(seg, cfg.max_bytes), cfg)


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
        self.vanished: dict[str, str] = {}
        self.segment_vars: list[set[str]] = [set()]

    def chain(self, steps: tuple[Step, ...]) -> tuple[str, str | None]:
        """Evaluate an expression: variables fill in while the value is empty, functions transform it."""
        cur: list[str] = []
        unknown: list[str] = []
        source = None
        for st in steps:
            if isinstance(st, VarRef):
                if _joined(cur).strip():
                    continue
                vals = self.ctx.get_values(st.name)
                if vals is None:
                    unknown.append(st.name)
                else:
                    cur = vals
                    source = st.name.casefold() if _joined(cur).strip() else None
            else:
                cur = st.apply(cur)
        text = _joined(cur)
        if not text.strip():
            for n in unknown:
                if n.casefold() not in self.unknown:
                    self.unknown.append(n.casefold())
            return "", None
        return text, source

    def render(self, nodes: list[Node] | tuple[Node, ...]) -> str:
        out: list[str] = []
        for node in nodes:
            if isinstance(node, Text):
                chunk = node.text.replace("/", SEP) if self.cfg else node.text
                self.segment_vars.extend(set() for _ in range(chunk.count(SEP)))
                out.append(chunk)
            elif isinstance(node, Var):
                v, source = self.chain(node.steps)
                if not v.strip():
                    label = "|".join(node.names)
                    if label not in self.empty:
                        self.empty.append(label)
                    continue
                if node.width is not None and v.strip().isascii() and v.strip().isdigit():
                    v = v.strip().zfill(node.width)
                if self.cfg:
                    original = v
                    # Only variable values qualify. A user-defined global rule takes precedence.
                    if self.cfg.dots_only and "." not in self.cfg.replacements and re.fullmatch(r"\.+", v.strip()):
                        v = _apply_table(self.cfg.dots_only, self.cfg.replacements) * len(v.strip())
                    else:
                        v = _apply_table(v, self.cfg.replacements)
                    if v and source is not None:
                        self.segment_vars[-1].add(source)
                    if not _clean(v, self.cfg):
                        label = "|".join(node.names)
                        if label not in self.sanitized_empty:
                            self.sanitized_empty.append(label)
                            self.vanished[label] = original
                out.append(v)
            else:
                truth = _truthy(self.chain(node.steps)[0])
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
    segment_vars: list[set[str]] = field(default_factory=list)  # rendered variables in each surviving segment
    vanished: dict[str, str] = field(default_factory=dict)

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
    segment_vars: list[set[str]] = []
    dropped = 0
    for part, variables in zip(raw.split(SEP), r.segment_vars, strict=True):
        seg = _clean(_apply_table(part, cfg.replacements), cfg)
        if seg:
            segments.append(seg)
            segment_vars.append(variables)
        else:
            dropped += 1
    segments = [_clean(truncate_bytes(s, cfg.max_bytes), cfg) for s in segments]
    if segments and reserve_last:
        segments[-1] = _clean(truncate_bytes(segments[-1], cfg.max_bytes - reserve_last), cfg)
    # a leading dot would create a hidden file/folder: each leading dot becomes "_"
    surviving = [(s, variables) for s, variables in zip(segments, segment_vars, strict=True) if s]
    segments = [_HIDDEN.sub(lambda m: "_" * len(m.group()), s) for s, _ in surviving]
    return PathResult(segments, r.empty, r.unknown, dropped, r.sanitized_empty, [v for _, v in surviving], r.vanished)
