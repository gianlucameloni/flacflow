"""pad_numbers: normalise the digits of TRACKNUMBER/DISCNUMBER values (0 = strip zeros, 2 = pad)."""

from __future__ import annotations

import re

from pydantic import BaseModel, field_validator

from ...i18n import LocalizedValueError, Msg
from .. import tags as T
from .base import AlbumContext, RuleResult, RuleType, clone_tracks, param


class Params(BaseModel):
    digits: str = param(
        "0",
        "enum",
        "Cifre",
        "Applicato al valore dei tag TRACKNUMBER e DISCNUMBER.",
        [("0", "Nessuno zero iniziale (3)"), ("2", "Due cifre (03)")],
    )

    @field_validator("digits")
    @classmethod
    def _d(cls, v: str) -> str:
        if v not in ("0", "2"):
            raise LocalizedValueError(Msg("rule.digits"))
        return v


def pad_value(value: str, digits: int) -> str:
    m = re.match(r"^(\s*)(\d+)(.*)$", value, re.S)
    if not m:
        return value
    n = str(int(m.group(2)))
    return f"{m.group(1)}{n.zfill(digits) if digits else n}{m.group(3)}"


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    tracks = clone_tracks(ctx)
    digits = int(params.digits)
    for t in tracks:
        for tag in ("TRACKNUMBER", "DISCNUMBER"):
            key = T.find_key(t.tags, tag)
            if key is not None:
                t.tags = T.set_values(t.tags, key, [pad_value(v, digits) for v in t.tags[key]])
    return RuleResult(tracks)


RULE = RuleType(
    "pad_numbers",
    "Zeri iniziali numeri",
    "Toglie o aggiunge gli zeri iniziali in TRACKNUMBER/DISCNUMBER.",
    Params,
    run,
)
