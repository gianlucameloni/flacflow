"""check_numbering: missing/duplicate track numbers per disc, inconsistent totals."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from pydantic import BaseModel

from ...i18n import Msg
from .. import tags as T
from ..track_coverage import continuous_numbers
from .base import AlbumContext, RuleResult, RuleType, RuleWarning, TrackState, clone_tracks
from .compute_totals import disc_of


class Params(BaseModel):
    pass


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    w: list[RuleWarning] = []
    by_disc: dict[int, list[tuple[int | None, TrackState]]] = defaultdict(list)
    for t in ctx.tracks:
        n = T.leading_int(T.get_first(t.tags, "TRACKNUMBER"))
        by_disc[disc_of(t)].append((n, t))
        if n is None:
            w.append(RuleWarning(t.id, "check_numbering", Msg("rule.num_missing")))
    multi = len(by_disc) > 1
    continuous = continuous_numbers({d: [n for n, _ in items] for d, items in by_disc.items()})
    for disc, items in sorted(by_disc.items()):
        prefix: Any = Msg("rule.disc_prefix", disc=disc) if multi else ""
        nums = [n for n, _ in items if n is not None]
        seen: set[int] = set()
        for n, t in items:
            if n is not None and n in seen:
                w.append(
                    RuleWarning(t.id, "check_numbering", Msg("rule.num_duplicate", prefix=prefix, n=n))
                )
            if n is not None:
                seen.add(n)
        if nums and not continuous:
            missing = [i for i in range(1, max(nums) + 1) if i not in seen]
            if missing:
                w.append(
                    RuleWarning(
                        None,
                        "check_numbering",
                        Msg("rule.num_gaps_more" if len(missing) > 10 else "rule.num_gaps",
                            prefix=prefix, list=", ".join(map(str, missing[:10]))),
                    )
                )
        totals = {
            tt
            for _, t in items
            if (tt := T.leading_int(T.get_first(t.tags, "TRACKTOTAL"))) is not None
        }
        if len(totals) > 1:
            w.append(RuleWarning(None, "check_numbering", Msg("rule.tracktotal_inconsistent", prefix=prefix)))
        elif totals and next(iter(totals)) != len(items) and not (continuous and totals == {len(ctx.tracks)}):
            w.append(
                RuleWarning(
                    None,
                    "check_numbering",
                    Msg("rule.tracktotal_differs", prefix=prefix, total=next(iter(totals)), count=len(items)),
                )
            )
    disc_totals = {
        dt for t in ctx.tracks if (dt := T.leading_int(T.get_first(t.tags, "DISCTOTAL"))) is not None
    }
    if len(disc_totals) > 1:
        w.append(RuleWarning(None, "check_numbering", Msg("rule.disctotal_inconsistent")))
    elif disc_totals and next(iter(disc_totals)) < len(by_disc):  # a total above the discs is the always-on decision (summary.py)
        w.append(
            RuleWarning(
                None,
                "check_numbering",
                Msg("rule.disctotal_differs", total=next(iter(disc_totals)), count=len(by_disc)),
            )
        )
    return RuleResult(clone_tracks(ctx), w)


RULE = RuleType(
    "check_numbering",
    "Controlla numerazione",
    "Solo avvisi: tracce mancanti o duplicate per disco, totali incoerenti.",
    Params,
    run,
    is_check=True,
)
