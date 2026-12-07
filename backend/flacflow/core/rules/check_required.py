"""check_required: warn about missing/empty required tags."""

from __future__ import annotations

from pydantic import BaseModel

from ...i18n import Msg
from .. import tags as T
from .base import AlbumContext, RuleResult, RuleType, RuleWarning, clone_tracks, param


class Params(BaseModel):
    tags: list[str] = param(["TITLE", "ARTIST", "ALBUM"], "list[string]", "Tag obbligatori")


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    warnings = []
    for t in ctx.tracks:
        for tag in params.tags:
            if not any(v.strip() for v in T.get_values(t.tags, tag)):
                warnings.append(RuleWarning(t.id, "check_required", Msg("rule.tag_missing", tag=tag.upper())))
    return RuleResult(clone_tracks(ctx), warnings)


RULE = RuleType(
    "check_required",
    "Controlla tag obbligatori",
    "Solo avvisi: segnala le tracce a cui mancano i tag indicati.",
    Params,
    run,
    is_check=True,
)
