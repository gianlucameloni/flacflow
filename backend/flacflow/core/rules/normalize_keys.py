"""normalize_keys: uppercase tag names and merge keys that differ only by case."""

from __future__ import annotations

from pydantic import BaseModel

from .. import tags as T
from ..overlay import OverlayError, validate_key
from .base import AlbumContext, RuleResult, RuleType, clone_tracks


class Params(BaseModel):
    pass


def normalize(tags: T.Tags) -> T.Tags:
    out: T.Tags = {}
    for k, values in tags.items():
        up = k.upper()
        try:
            validate_key(up)
        except OverlayError:  # e.g. a non-ASCII name: upper-casing would make an invalid key
            up = k
        bucket = out.setdefault(up, [])
        for v in values:
            if v not in bucket:  # identical duplicates from merged keys are collapsed
                bucket.append(v)
    return out


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    tracks = clone_tracks(ctx)
    for t in tracks:
        t.tags = normalize(t.tags)
    return RuleResult(tracks)


RULE = RuleType(
    "normalize_keys",
    "Normalizza nomi tag",
    "Nomi dei tag in maiuscolo (Artist → ARTIST); i duplicati vengono fusi.",
    Params,
    run,
)
