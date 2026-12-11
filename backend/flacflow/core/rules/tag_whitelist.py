"""tag_whitelist: keep only the listed tags (case-insensitive)."""

from __future__ import annotations

from pydantic import BaseModel

from .. import tags as T
from .base import AlbumContext, RuleResult, RuleType, clone_tracks, param


class Params(BaseModel):
    from_schema: bool = param(
        False, "bool", "Usa lo schema dei tag",
        "I tag da tenere sono quelli dello schema (Impostazioni › Album e tag › Tag): obbligatori e consigliati.",
    )
    tags: list[str] = param([], "list[string]", "Tag da tenere", "Tutti gli altri vengono rimossi. Ignorato con lo schema dei tag.")


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    keep = {k.casefold() for k in params.tags}
    tracks = clone_tracks(ctx)
    for t in tracks:
        t.tags = {k: v for k, v in t.tags.items() if k.casefold() in keep or T.is_intl_key(k)}  # *_INTL: never removed
    return RuleResult(tracks)


RULE = RuleType(
    "tag_whitelist",
    "Tieni solo questi tag",
    "Rimuove tutti i tag tranne quelli elencati. Le copertine non sono tag.",
    Params,
    run,
)
