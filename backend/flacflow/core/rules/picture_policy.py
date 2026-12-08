"""picture_policy: keep only the front cover / remove all / keep all."""

from __future__ import annotations

from pydantic import BaseModel, field_validator

from ...i18n import LocalizedValueError, Msg
from .. import tags as T
from .base import AlbumContext, RuleResult, RuleType, clone_tracks, param


class Params(BaseModel):
    mode: str = param(
        "front_only",
        "enum",
        "Copertine",
        "Con «solo front cover», se nessuna è di tipo front si tiene la prima.",
        [
            ("front_only", "Tieni solo la front cover"),
            ("remove_all", "Rimuovi tutte"),
            ("keep_all", "Tieni tutte"),
        ],
    )

    @field_validator("mode")
    @classmethod
    def _m(cls, v: str) -> str:
        if v not in ("front_only", "remove_all", "keep_all"):
            raise LocalizedValueError(Msg("rule.mode_invalid"))
        return v


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    tracks = clone_tracks(ctx)
    for t in tracks:
        if params.mode == "remove_all":
            t.pictures = []
        elif params.mode == "front_only" and t.pictures:
            front = next((p for p in t.pictures if p.get("type") == T.FRONT_COVER), t.pictures[0])
            t.pictures = [front]
    return RuleResult(tracks)


RULE = RuleType(
    "picture_policy",
    "Politica copertine",
    "Tieni solo la front cover, rimuovi tutte o tieni tutte.",
    Params,
    run,
)
