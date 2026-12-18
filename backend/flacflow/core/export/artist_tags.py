"""Project artist credits and structured artist lists for an export destination."""

from __future__ import annotations

from .. import artist_credits as credits
from .. import tags as T
from ..intl_compose import (
    COMPOSE_MODES,
    INTERNATIONAL_MODES,
    IntlMode,
    _compose_value,
    export_tags,
    same,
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


def _name_pairs(tags: T.Tags, base: str) -> list[tuple[str, str]]:
    originals = T.get_values(tags, base)
    alternatives = T.get_values(tags, base + T.INTL_SUFFIX)
    layouts = credits.layouts(tags, base)
    out: list[tuple[str, str]] = []
    for i, original in enumerate(originals):
        if not original.strip():
            continue
        alternative = alternatives[i] if i < len(alternatives) else ""
        layout = credits.occurrence(layouts, original, i)
        if not layout or len(layout.parts) == 1:
            out.append((original, alternative))
            continue
        names = layout.parts[::2]
        translations = layout.international if layout.matches(alternative) else [""] * len(names)
        out.extend((name.strip(), value) for name, value in zip(names, translations, strict=True))
    return out


def _list_values(tags: T.Tags, base: str, mode: IntlMode, fmt: str) -> list[str]:
    pairs = _name_pairs(tags, base)
    existing = T.get_values(tags, base + "S")
    if not existing:
        return [_render(original, alt, mode, fmt) for original, alt in pairs] if len(pairs) > 1 else []

    # A stored list supplies its own order and membership. Only corroborated name pairs may change its values.
    out: list[str] = []
    for name in existing:
        matches = {_render(name, alt, mode, fmt) for original, alt in pairs if same(original, name)}
        out.append(next(iter(matches)) if len(matches) == 1 else name)
    return out


def project_artists(
    source: T.Tags, projected: T.Tags, cfg: DestinationConfig, fmt: str, id3_version: str = "2.4",
) -> T.Tags:
    out = dict(projected)
    v23 = isinstance(cfg, Mp3Config) and id3_version == "2.3"
    for base in T.INTL_ARTIST_BASES:
        plural = base + "S"
        if cfg.artist_mode == "keep":
            # Keep list membership and order. The language still follows this destination.
            if T.get_values(source, plural):
                out = T.set_values(out, plural, _list_values(source, base, cfg.intl_titles, fmt))
            continue
        if cfg.artist_mode == "primary_list":
            names = [v for v in _list_values(source, base, cfg.intl_titles, fmt) if v.strip()]
            if names:
                out = T.set_values(out, base, names)
            out = T.set_values(out, plural, [])
            continue
        credit = [value for value in T.get_values(out, base) if value.strip()]
        if not credit:
            credit = [value for value in T.get_values(source, plural) if value.strip()]
        if credit:
            out = T.set_values(out, base, [T.artist_credit(credit)])
        values: list[str] = []
        if cfg.artist_mode == "credit_list" and (not v23 or cfg.artist_separator):
            values = _list_values(source, base, cfg.intl_titles, fmt)
            if v23 and len(values) > 1:
                values = [cfg.artist_separator.join(values)]
        out = T.set_values(out, plural, values)
    return out


def destination_tags(tags: T.Tags, cfg: DestinationConfig, fmt: str, id3_version: str = "2.4") -> T.Tags:
    tags = T.paired_alternatives(tags)
    projected = project_artists(tags, export_tags(tags, cfg.intl_titles, fmt), cfg, fmt, id3_version)
    return project_title(projected) if cfg.compose_work_title else projected
