"""tag_case: Title Case / lower / UPPER / Sentence case on tag values."""

from __future__ import annotations

import re

from pydantic import BaseModel, field_validator

from ...i18n import LocalizedValueError, Msg
from .. import tags as T
from .base import AlbumContext, RuleResult, RuleType, clone_tracks, param

SMALL_WORDS = ["a", "an", "the", "of", "in", "on", "and", "or", "for", "to", "at", "by"]


class Params(BaseModel):
    tags: list[str] = param(["TITLE"], "list[string]", "Tag")
    mode: str = param(
        "title",
        "enum",
        "Modalità",
        "",
        [
            ("title", "Title Case"),
            ("lower", "minuscolo"),
            ("upper", "MAIUSCOLO"),
            ("sentence", "Frase (prima lettera maiuscola)"),
        ],
    )
    exceptions: list[str] = param(
        list(SMALL_WORDS),
        "list[string]",
        "Eccezioni (Title Case)",
        "Parole lasciate minuscole, tranne la prima e l'ultima.",
    )

    @field_validator("mode")
    @classmethod
    def _mode(cls, v: str) -> str:
        if v not in ("title", "lower", "upper", "sentence"):
            raise LocalizedValueError(Msg("rule.mode_invalid"))
        return v


def _upper_first_letter(word: str) -> str:
    for i, ch in enumerate(word):
        if ch.isalpha():
            return word[:i] + ch.upper() + word[i + 1 :]
    return word


def _has_case(word: str) -> bool:
    return any(c.lower() != c.upper() for c in word)


def _title_word(word: str) -> str:
    # capitalise after hyphens too (well-known -> Well-Known); apostrophes are left alone
    parts = word.split("-")
    return "-".join(_upper_first_letter(p.lower()) for p in parts)


def title_case(value: str, exceptions: set[str]) -> str:
    tokens = [m for m in re.finditer(r"\S+", value)]
    cased = [m for m in tokens if _has_case(m.group(0))]
    if not cased:
        return value
    first, last = cased[0], cased[-1]
    out: list[str] = []
    pos = 0
    for m in tokens:
        out.append(value[pos : m.start()])
        word = m.group(0)
        pos = m.end()
        if not _has_case(word):
            out.append(word)
            continue
        bare = re.sub(r"^\W+|\W+$", "", word).casefold()
        if m is not first and m is not last and bare in exceptions:
            out.append(word.lower())
        else:
            out.append(_title_word(word))
    out.append(value[pos:])
    return "".join(out)


def sentence_case(value: str) -> str:
    return _upper_first_letter(value.lower())


def convert(value: str, mode: str, exceptions: set[str]) -> str:
    if mode == "lower":
        return value.lower()
    if mode == "upper":
        return value.upper()
    if mode == "sentence":
        return sentence_case(value)
    return title_case(value, exceptions)


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    tracks = clone_tracks(ctx)
    exc = {e.casefold() for e in params.exceptions}
    for t in tracks:
        for tag in params.tags:
            key = T.find_key(t.tags, tag)
            if key is not None:
                t.tags = T.set_values(
                    t.tags, key, [convert(v, params.mode, exc) for v in t.tags[key]]
                )
    return RuleResult(tracks)


RULE = RuleType(
    "tag_case",
    "Maiuscole/minuscole",
    "Title Case, minuscolo, MAIUSCOLO o frase. Il testo CJK non viene toccato.",
    Params,
    run,
)
