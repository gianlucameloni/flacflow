"""check_required: warn about missing/empty required tags."""

from __future__ import annotations

from pydantic import BaseModel

from ...i18n import Msg
from .. import tags as T
from .base import AlbumContext, RuleResult, RuleType, RuleWarning, clone_tracks, param


class Params(BaseModel):
    from_schema: bool = param(
        False, "bool", "Usa lo schema dei tag",
        "I tag obbligatori e consigliati sono quelli dello schema (Impostazioni › Album e tag › Tag).",
    )
    tags: list[str] = param(["TITLE", "ARTIST", "ALBUM"], "list[string]", "Tag obbligatori", "Ignorato con lo schema dei tag.")
    recommended: list[str] = param([], "list[string]", "Tag consigliati", "Solo una nota se mancano. Ignorato con lo schema dei tag.")


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    warnings = []
    for t in ctx.tracks:
        for tag in params.tags:
            if not any(v.strip() for v in T.get_values(t.tags, tag)):
                warnings.append(RuleWarning(t.id, "check_required", Msg("rule.tag_missing", tag=tag.upper())))
        for tag in params.recommended:
            if not any(v.strip() for v in T.get_values(t.tags, tag)):
                warnings.append(
                    RuleWarning(t.id, "check_recommended", Msg("rule.tag_recommended_missing", tag=tag.upper()), severity="info")
                )
    return RuleResult(clone_tracks(ctx), warnings)


RULE = RuleType(
    "check_required",
    "Controlla tag obbligatori",
    "Solo avvisi: segnala le tracce a cui mancano i tag indicati.",
    Params,
    run,
    is_check=True,
)
