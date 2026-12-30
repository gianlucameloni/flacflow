"""tag_whitelist: keep only the listed tags (case-insensitive)."""

from __future__ import annotations

from pydantic import BaseModel

from .. import tags as T
from .base import AlbumContext, RuleResult, RuleType, clone_tracks, param


class Params(BaseModel):
    from_schema: bool = param(
        False, "bool", "Usa lo schema dei tag",
        "La regola conserva i tag obbligatori, consigliati e da tenere di Impostazioni › Album e tag › Tag, "
        "insieme a quelli gestiti dagli strumenti di FlacFlow.",
    )
    tags: list[str] = param([], "list[string]", "Tag da tenere", "La regola conserva anche i nomi riconosciuti in *_ORIGINAL e *_INTL.")


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    keep = {k.casefold() for k in params.tags}
    tracks = clone_tracks(ctx)
    for t in tracks:
        t.tags = {k: v for k, v in t.tags.items() if k.casefold() in keep or T.is_intl_key(k) or T.is_original_key(k)}
    return RuleResult(tracks)


RULE = RuleType(
    "tag_whitelist",
    "Tieni solo questi tag",
    "Conserva i tag elencati e i nomi originali e internazionali. Le copertine sono separate.",
    Params,
    run,
)
