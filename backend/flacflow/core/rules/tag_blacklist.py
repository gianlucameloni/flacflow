"""tag_blacklist: remove the listed tags (case-insensitive)."""

from __future__ import annotations

from pydantic import BaseModel

from .base import AlbumContext, RuleResult, RuleType, clone_tracks, param


class Params(BaseModel):
    tags: list[str] = param([], "list[string]", "Tag da rimuovere")


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    drop = {k.casefold() for k in params.tags}
    tracks = clone_tracks(ctx)
    for t in tracks:
        t.tags = {k: v for k, v in t.tags.items() if k.casefold() not in drop}
    return RuleResult(tracks)


RULE = RuleType(
    "tag_blacklist",
    "Rimuovi questi tag",
    "Rimuove i tag elencati.",
    Params,
    run,
)
