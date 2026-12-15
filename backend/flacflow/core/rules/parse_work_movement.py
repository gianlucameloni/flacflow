"""Fill missing structured work details from a numbered title, with no external lookups."""

from __future__ import annotations

from pydantic import BaseModel

from ..works import split_title
from .base import AlbumContext, RuleResult, RuleType, clone_tracks


class Params(BaseModel):
    pass


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    tracks = clone_tracks(ctx)
    for track in tracks:
        track.tags = split_title(track.tags)
    return RuleResult(tracks)


RULE = RuleType(
    "parse_work_movement",
    "Estrai opera e movimento",
    "Da un titolo come «Suite: II. Adagio» ricava WORK, MOVEMENTNUMBER e MOVEMENT solo se tutti e tre mancano. "
    "Lascia invariati TITLE e GROUPING.",
    Params,
    run,
)
