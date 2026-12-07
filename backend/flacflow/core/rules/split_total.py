"""split_total: ``3/12`` in TRACKNUMBER/DISCNUMBER becomes ``3`` + TRACKTOTAL/DISCTOTAL ``12``."""

from __future__ import annotations

import re

from pydantic import BaseModel

from ...i18n import Msg
from .. import tags as T
from .base import AlbumContext, RuleResult, RuleType, RuleWarning, clone_tracks, param

_SPLIT = re.compile(r"^\s*(\d+)\s*/\s*(\d+)\s*$")


class Params(BaseModel):
    track: bool = param(True, "bool", "Numero traccia", "TRACKNUMBER → TRACKTOTAL")
    disc: bool = param(True, "bool", "Numero disco", "DISCNUMBER → DISCTOTAL")


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    tracks = clone_tracks(ctx)
    warnings: list[RuleWarning] = []
    pairs = []
    if params.track:
        pairs.append(("TRACKNUMBER", "TRACKTOTAL"))
    if params.disc:
        pairs.append(("DISCNUMBER", "DISCTOTAL"))
    for t in tracks:
        for num_key, total_key in pairs:
            raw = T.get_first(t.tags, num_key)
            if raw is None:
                continue
            m = _SPLIT.match(raw)
            if not m:
                continue
            number, total = m.group(1), m.group(2)
            t.tags = T.set_values(t.tags, num_key, [number, *T.get_values(t.tags, num_key)[1:]])
            existing = (T.get_first(t.tags, total_key) or "").strip()
            if not existing:
                t.tags = T.set_values(t.tags, total_key, [total])
            elif existing != total:
                warnings.append(
                    RuleWarning(
                        t.id,
                        "split_total",
                        Msg("rule.total_differs", key=total_key, existing=existing, total=total),
                    )
                )
    return RuleResult(tracks, warnings)


RULE = RuleType(
    "split_total",
    "Separa totali",
    "Divide 3/12 in numero e totale (TRACKTOTAL / DISCTOTAL).",
    Params,
    run,
)
