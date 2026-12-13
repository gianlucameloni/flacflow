"""tag_replace: regex find/replace on tag values (``*`` = every tag)."""

from __future__ import annotations

import re

from pydantic import BaseModel, field_validator

from ...i18n import Msg
from .. import tags as T
from .base import AlbumContext, RuleResult, RuleType, RuleWarning, check_regex, clone_tracks, param


class Params(BaseModel):
    tags: list[str] = param(["TITLE"], "list[string]", "Tag", "«*» = tutti i tag.")
    find: str = param("", "regex", "Cerca (regex)")
    replace: str = param("", "string", "Sostituisci con", "Si possono usare riferimenti come \\1.")
    ignore_case: bool = param(False, "bool", "Ignora maiuscole/minuscole")
    drop_empty: bool = param(False, "bool", "Rimuovi valori vuoti")

    @field_validator("find")
    @classmethod
    def _find(cls, v: str) -> str:
        return check_regex(v)


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    tracks = clone_tracks(ctx)
    warnings: list[RuleWarning] = []
    if not params.find:
        return RuleResult(tracks, warnings)
    rx = re.compile(params.find, re.IGNORECASE if params.ignore_case else 0)
    for t in tracks:
        keys = (
            [k for k in t.tags if not T.is_intl_key(k)]  # the *_INTL tags are left alone
            if any(x.strip() == "*" for x in params.tags)
            else [k for x in params.tags if (k := T.find_key(t.tags, x)) is not None]
        )
        for key in dict.fromkeys(keys):
            try:
                values = [rx.sub(params.replace, v) for v in t.tags[key]]
                if params.drop_empty:
                    values = [v for v in values if v != ""]
                t.tags = T.set_values(t.tags, key, values)
            except (re.error, IndexError) as exc:
                warnings.append(RuleWarning(t.id, "tag_replace", Msg("rule.replace_invalid", error=str(exc)), "error"))
                break
    return RuleResult(tracks, warnings)


RULE = RuleType(
    "tag_replace",
    "Cerca e sostituisci",
    "Sostituzione con regex nei valori dei tag.",
    Params,
    run,
)
