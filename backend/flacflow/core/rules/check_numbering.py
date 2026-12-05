"""check_numbering: missing/duplicate track numbers per disc, inconsistent totals."""

from __future__ import annotations

from collections import defaultdict

from pydantic import BaseModel

from .. import tags as T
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
            w.append(RuleWarning(t.id, "check_numbering", "Numero di traccia mancante"))
    multi = len(by_disc) > 1
    for disc, items in sorted(by_disc.items()):
        prefix = f"Disco {disc}: " if multi else ""
        nums = [n for n, _ in items if n is not None]
        seen: set[int] = set()
        for n, t in items:
            if n is not None and n in seen:
                w.append(
                    RuleWarning(t.id, "check_numbering", f"{prefix}numero di traccia duplicato ({n})")
                )
            if n is not None:
                seen.add(n)
        if nums:
            missing = [i for i in range(1, max(nums) + 1) if i not in seen]
            if missing:
                w.append(
                    RuleWarning(
                        None,
                        "check_numbering",
                        f"{prefix}tracce mancanti: {', '.join(map(str, missing[:10]))}"
                        + ("…" if len(missing) > 10 else ""),
                    )
                )
        totals = {
            tt
            for _, t in items
            if (tt := T.leading_int(T.get_first(t.tags, "TRACKTOTAL"))) is not None
        }
        if len(totals) > 1:
            w.append(RuleWarning(None, "check_numbering", f"{prefix}TRACKTOTAL non coerente tra le tracce"))
        elif totals and next(iter(totals)) != len(items):
            w.append(
                RuleWarning(
                    None,
                    "check_numbering",
                    f"{prefix}TRACKTOTAL ({next(iter(totals))}) diverso dal numero di tracce ({len(items)})",
                )
            )
    disc_totals = {
        dt for t in ctx.tracks if (dt := T.leading_int(T.get_first(t.tags, "DISCTOTAL"))) is not None
    }
    if len(disc_totals) > 1:
        w.append(RuleWarning(None, "check_numbering", "DISCTOTAL non coerente tra le tracce"))
    elif disc_totals and next(iter(disc_totals)) != len(by_disc):
        w.append(
            RuleWarning(
                None,
                "check_numbering",
                f"DISCTOTAL ({next(iter(disc_totals))}) diverso dal numero di dischi ({len(by_disc)})",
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
