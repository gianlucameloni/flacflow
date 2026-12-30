"""Rule registry: one module per rule type (DESIGN 4.2). Rules are pure functions."""

from __future__ import annotations

from typing import Any

from . import (
    canonicalize_genres,
    check_consistency,
    check_numbering,
    check_required,
    compilation,
    compute_totals,
    normalize_date,
    normalize_keys,
    normalize_unicode,
    pad_numbers,
    parse_work_movement,
    picture_policy,
    sort_tags,
    split_feat,
    split_total,
    split_values,
    strip_patterns,
    tag_blacklist,
    tag_case,
    tag_from_path,
    tag_replace,
    tag_set,
    tag_whitelist,
)
from .base import AlbumContext, RuleResult, RuleType, RuleWarning, TrackState

_MODULES = [
    tag_from_path,
    normalize_keys,
    normalize_unicode,
    normalize_date,
    canonicalize_genres,
    split_total,
    split_values,
    strip_patterns,
    tag_whitelist,
    tag_blacklist,
    tag_replace,
    tag_case,
    tag_set,
    compute_totals,
    pad_numbers,
    parse_work_movement,
    picture_policy,
    check_consistency,
    check_required,
    check_numbering,
    split_feat,
    compilation,
    sort_tags,
]

REGISTRY: dict[str, RuleType] = {m.RULE.type: m.RULE for m in _MODULES}


def get_rule_type(name: str) -> RuleType | None:
    return REGISTRY.get(name)


def describe_rule_types() -> list[dict[str, Any]]:
    return [rt.schema() for rt in REGISTRY.values()]


__all__ = [
    "REGISTRY",
    "AlbumContext",
    "RuleResult",
    "RuleType",
    "RuleWarning",
    "TrackState",
    "describe_rule_types",
    "get_rule_type",
]
