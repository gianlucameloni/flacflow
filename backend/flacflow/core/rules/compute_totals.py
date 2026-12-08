"""compute_totals: TRACKTOTAL per disc and DISCTOTAL, only when missing."""

from __future__ import annotations

from collections import Counter

from pydantic import BaseModel

from ...i18n import Msg
from .. import tags as T
from .base import AlbumContext, RuleResult, RuleType, RuleWarning, TrackState, clone_tracks


class Params(BaseModel):
    pass


def disc_of(t: TrackState) -> int:
    d = T.leading_int(T.get_first(t.tags, "DISCNUMBER"))
    if d is None:
        d = t.suggested_disc
    return d if d is not None else 1


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    tracks = clone_tracks(ctx)
    warnings: list[RuleWarning] = []
    per_disc = Counter(disc_of(t) for t in tracks)
    disc_total = len(per_disc)
    for t in tracks:
        for key, value in (("TRACKTOTAL", per_disc[disc_of(t)]), ("DISCTOTAL", disc_total)):
            existing = (T.get_first(t.tags, key) or "").strip()
            if not existing:
                t.tags = T.set_values(t.tags, key, [str(value)])
            elif T.leading_int(existing) != value:
                warnings.append(
                    RuleWarning(
                        t.id, "compute_totals", Msg("rule.totals_differ", key=key, existing=existing, value=value)
                    )
                )
    return RuleResult(tracks, warnings)


RULE = RuleType(
    "compute_totals",
    "Calcola totali",
    "Imposta TRACKTOTAL (per disco) e DISCTOTAL se mancanti.",
    Params,
    run,
)
