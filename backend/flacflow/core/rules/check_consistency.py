"""check_consistency: warn when album-level tags differ between the tracks of one album (warnings only).

For each configured tag the values of all tracks are compared. The most frequent non-empty value
is proposed as the fix (``data["fix"]``), which the UI turns into a one-click «Uniforma a …».
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter

from pydantic import BaseModel

from ...i18n import Msg
from .. import tags as T
from .base import AlbumContext, RuleResult, RuleType, RuleWarning, clone_tracks, param

DEFAULT_TAGS = ["ALBUM", "ALBUMARTIST", "DATE", "DISCTOTAL", "GENRE", "LABEL", "COMPILATION"]


class Params(BaseModel):
    from_schema: bool = param(
        False, "bool", "Usa lo schema dei tag",
        "I tag da confrontare sono quelli «di album» dello schema (Impostazioni › Album e tag › Tag).",
    )
    tags: list[str] = param(list(DEFAULT_TAGS), "list[string]", "Tag d'album da confrontare", "Ignorato con lo schema dei tag.")
    missing_is_difference: list[str] = param(
        ["ALBUM", "ALBUMARTIST", "DATE"],
        "list[string]",
        "Tag in cui «mancante» è una differenza",
        "Per gli altri tag le tracce senza il tag vengono ignorate nel confronto.",
    )


def _canon(values: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(
        re.sub(r"\s+", " ", unicodedata.normalize("NFKC", v)).strip().casefold() for v in values
    )


def _show(values: tuple[str, ...]) -> str:
    return " / ".join(values)


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    warnings: list[RuleWarning] = []
    if len(ctx.tracks) < 2:
        return RuleResult(clone_tracks(ctx), warnings)
    required = {t.casefold() for t in params.missing_is_difference}
    seen: set[str] = set()
    for tag in params.tags:
        up = tag.strip().upper()
        if not up or up in seen:
            continue
        seen.add(up)
        per_track = [
            tuple(v for v in (x.strip() for x in T.get_values(t.tags, up)) if v) for t in ctx.tracks
        ]
        if up.casefold() not in required:
            groups = Counter(v for v in per_track if v)
        else:
            groups = Counter(per_track)
        if len(groups) < 2:
            continue
        present = Counter({v: n for v, n in groups.items() if v})
        suggestion: tuple[str, ...] | None = None
        if present:
            top_n = max(n for n in present.values())
            suggestion = next(v for v in per_track if v and present[v] == top_n)  # first on ties
        only_form = len({_canon(v) for v in groups if v}) == 1 and all(groups)
        data = None
        top = {}
        if suggestion is not None:
            top = {"value": _show(suggestion), "count": present[suggestion], "total": len(ctx.tracks)}
            data = {"fix": {"tag": up, "values": list(suggestion)}}
            # values nearly as frequent as the top one (ties included) are offered too (DESIGN 18.9)
            near = [
                {"values": list(v), "count": n}
                for v, n in present.most_common()
                if v != suggestion and n >= max(1, -(-3 * top_n // 4))
            ][:3]
            if near:
                data["alternatives"] = near
        suffix = "_top" if suggestion is not None else ""
        if only_form:
            shown = " / ".join(f"«{_show(v)}»" for v in groups)
            msg = Msg("rule.cons_form" + suffix, tag=up, shown=shown, **top)
        else:
            msg = Msg("rule.cons_variants" + suffix, tag=up, n=len(groups), **top)
        warnings.append(RuleWarning(None, "check_consistency", msg, "warning", data))
    return RuleResult(clone_tracks(ctx), warnings)


RULE = RuleType(
    "check_consistency",
    "Controlla coerenza dell'album",
    "Solo avvisi: segnala i campi d'album (ALBUM, ALBUMARTIST, DATE…) con valori diversi tra le "
    "tracce e propone il valore più frequente, con correzione in un clic.",
    Params,
    run,
    is_check=True,
)
