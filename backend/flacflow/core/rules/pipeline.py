"""Pipeline execution (pure) and diffs between track states."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from ...i18n import LocalizedError, Msg, error_msg, join, raw
from .. import tags as T
from .base import AlbumContext, RuleWarning, TrackState


@dataclass
class RuleSpec:
    type: str
    params: dict[str, Any] = field(default_factory=dict)
    enabled: bool = True
    id: int | None = None


@dataclass
class PipelineResult:
    tracks: list[TrackState]
    warnings: list[RuleWarning]


def format_validation_error(exc: ValidationError) -> Msg:
    parts: list[Msg] = []
    for e in exc.errors():
        loc = ".".join(str(x) for x in e["loc"])
        err = (e.get("ctx") or {}).get("error")
        inner = error_msg(err) if isinstance(err, LocalizedError) else raw(str(e["msg"]).removeprefix("Value error, "))
        parts.append(Msg("rule.val_at", loc=loc, message=inner) if loc else inner)
    return join(parts)


def run_pipeline(
    ctx: AlbumContext, rules: list[RuleSpec], *, only_checks: bool = False
) -> PipelineResult:
    """Apply the rules sequentially; each sees the previous output.

    Invalid rules (unknown type, bad params) are skipped and reported as error warnings.
    """
    from . import get_rule_type  # local import: the registry imports this package

    current = ctx
    warnings: list[RuleWarning] = []
    for spec in rules:
        if not spec.enabled:
            continue
        rt = get_rule_type(spec.type)
        if rt is None:
            warnings.append(RuleWarning(None, spec.type, Msg("rule.unknown_type"), "error"))
            continue
        if only_checks and not rt.is_check:
            continue
        try:
            params = rt.params_model(**spec.params)
        except ValidationError as exc:
            warnings.append(
                RuleWarning(None, spec.type, Msg("rule.params_invalid", error=format_validation_error(exc)), "error")
            )
            continue
        res = rt.run(current, params)
        warnings.extend(res.warnings)
        if not rt.is_check:
            current = AlbumContext(
                current.album_id, current.folder_rel, current.folder_name, current.provider_name, res.tracks
            )
    return PipelineResult(current.tracks, warnings)


# ------------------------------------------------------------------ diff


def _picture_sig(pics: list[dict[str, Any]]) -> list[tuple[str, int]]:
    return [(p["hash"], p.get("type", 3)) for p in pics]


def diff_track(before: TrackState, after: TrackState) -> dict[str, Any] | None:
    """Per-track diff, or None if nothing changed. Keys are compared case-insensitively;
    a pure respelling (``Artist`` → ``ARTIST``) is reported as ``changed`` with ``old_key``."""
    entries: list[dict[str, Any]] = []
    b = {k.casefold(): (k, v) for k, v in before.tags.items()}
    a = {k.casefold(): (k, v) for k, v in after.tags.items()}
    for fold, (k, v) in a.items():
        if fold not in b:
            entries.append({"kind": "added", "key": k, "old_key": None, "old": [], "new": list(v)})
        else:
            ok, ov = b[fold]
            if ok != k or list(ov) != list(v):
                entries.append(
                    {"kind": "changed", "key": k, "old_key": ok, "old": list(ov), "new": list(v)}
                )
    for fold, (k, v) in b.items():
        if fold not in a:
            entries.append({"kind": "removed", "key": k, "old_key": k, "old": list(v), "new": []})
    pictures = None
    if _picture_sig(before.pictures) != _picture_sig(after.pictures):
        pictures = {"before": before.pictures, "after": after.pictures}
    if not entries and pictures is None:
        return None
    return {"track_id": after.id, "tags": entries, "pictures": pictures}


def tags_changed(before: TrackState, after: TrackState) -> bool:
    return not _same_tags(before.tags, after.tags)


def _same_tags(a: T.Tags, b: T.Tags) -> bool:
    return {k: list(v) for k, v in a.items()} == {k: list(v) for k, v in b.items()}


def changed_facets(before: TrackState, after: TrackState) -> tuple[dict[str, Any], dict[str, Any]]:
    """(before, after) facet dicts for the overlay ``TrackChange`` (only what differs)."""
    fb: dict[str, Any] = {}
    fa: dict[str, Any] = {}
    if not _same_tags(before.tags, after.tags):
        fb["tags"], fa["tags"] = before.tags, after.tags
    if before.pictures != after.pictures:
        fb["pictures"], fa["pictures"] = before.pictures, after.pictures
    return fb, fa
