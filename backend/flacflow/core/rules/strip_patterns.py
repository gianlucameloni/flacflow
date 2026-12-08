"""strip_patterns: remove literal (case-insensitive) or regex patterns from tag values.

Each pattern is literal unless it starts with ``regex:`` (the rest is a regular expression).
Patterns are applied in list order, so list longer/nested ones first.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, field_validator

from ...i18n import Msg
from .. import tags as T
from .base import AlbumContext, RuleResult, RuleType, RuleWarning, check_regex, clone_tracks, param

REGEX_PREFIX = "regex:"


class Params(BaseModel):
    patterns: list[str] = param(
        [],
        "list[string]",
        "Pattern",
        "Testo letterale (senza distinguere maiuscole) oppure regex con prefisso «regex:».",
    )
    tags: list[str] = param(["TITLE"], "list[string]", "Tag", "Tag su cui agire.")

    @field_validator("patterns")
    @classmethod
    def _patterns(cls, v: list[str]) -> list[str]:
        for p in v:
            if p.startswith(REGEX_PREFIX):
                check_regex(p[len(REGEX_PREFIX) :])
        return v


def compile_pattern(p: str) -> re.Pattern[str]:
    if p.startswith(REGEX_PREFIX):
        return re.compile(p[len(REGEX_PREFIX) :])
    return re.compile(re.escape(p), re.IGNORECASE)


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    tracks = clone_tracks(ctx)
    warnings: list[RuleWarning] = []
    compiled = [compile_pattern(p) for p in params.patterns if p]
    for t in tracks:
        for tag in params.tags:
            key = T.find_key(t.tags, tag)
            if key is None:
                continue
            new_values = []
            for v in t.tags[key]:
                nv = v
                for rx in compiled:
                    nv = rx.sub("", nv)
                nv = nv.strip()
                if not nv and v.strip():
                    warnings.append(
                        RuleWarning(
                            t.id, "strip_patterns", Msg("rule.strip_empty", key=key)
                        )
                    )
                    nv = v
                new_values.append(nv)
            t.tags = T.set_values(t.tags, key, new_values)
    return RuleResult(tracks, warnings)


RULE = RuleType(
    "strip_patterns",
    "Rimuovi pattern",
    "Rimuove suffissi/testi (es. «(Album Version)») dai valori dei tag.",
    Params,
    run,
)
