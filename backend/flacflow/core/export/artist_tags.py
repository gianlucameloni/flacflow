"""Project artist credits and structured artist lists for an export destination."""

from __future__ import annotations

from .. import artist_credits as credits
from .. import tags as T
from ..intl_compose import (
    COMPOSE_MODES,
    INTERNATIONAL_MODES,
    KEEP_MODES,
    IntlMode,
    _compose_value,
    export_tags,
)
from ..intl_style import same_spelling
from ..works import project_title
from .profiles import DestinationConfig, Mp3Config


def _render(original: str, alternative: str, mode: IntlMode, fmt: str) -> str:
    if mode in COMPOSE_MODES:
        return _compose_value(original, alternative, fmt)
    if mode in INTERNATIONAL_MODES and alternative.strip() and not same_spelling(original, alternative):
        return alternative.strip()
    return original


def project_artists(
    source: T.Tags, projected: T.Tags, cfg: DestinationConfig, fmt: str, id3_version: str = "2.4",
) -> T.Tags:
    out = dict(projected)
    v23 = isinstance(cfg, Mp3Config) and id3_version == "2.3"
    for base in T.INTL_ARTIST_BASES:
        plural = base + "S"
        key = plural + T.INTL_SUFFIX
        pairs = credits.list_pairs(source, base)
        stored = T.get_values(source, key)
        if stored and len(stored) == len(pairs) and T.get_values(source, plural) and all(v.strip() for v in stored):
            pairs = [(name, alt) for (name, _), alt in zip(pairs, stored, strict=True)]
            variants = stored
        else:
            variants = credits.list_variants(pairs)
        if cfg.intl_titles not in KEEP_MODES:
            variants = []
        values = [_render(name, alt, cfg.intl_titles, fmt) for name, alt in pairs]
        if cfg.artist_mode == "keep":
            if not T.get_values(source, plural):
                values = []
        elif cfg.artist_mode == "primary_list":
            names = [v for v in values if v.strip()]
            if names:
                out = T.set_values(out, base, names)
            values = []
        else:
            credit = [value for value in T.get_values(out, base) if value.strip()]
            if not credit:
                credit = [value for value in T.get_values(source, plural) if value.strip()]
            if credit:
                out = T.set_values(out, base, [T.artist_credit(credit)])
            if cfg.artist_mode != "credit_list" or (v23 and not cfg.artist_separator):
                values = []
            elif v23 and len(values) > 1:
                values = [cfg.artist_separator.join(values)]
                if variants:
                    variants = [cfg.artist_separator.join(variants)]
        out = T.set_values(out, plural, values)
        out = T.set_values(out, key, variants if values else [])
    return out


def destination_tags(tags: T.Tags, cfg: DestinationConfig, fmt: str, id3_version: str = "2.4") -> T.Tags:
    tags = T.paired_alternatives(tags)
    projected = project_artists(tags, export_tags(tags, cfg.intl_titles, fmt), cfg, fmt, id3_version)
    return project_title(projected) if cfg.compose_work_title else projected
