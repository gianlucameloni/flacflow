"""Pipeline execution (pure) and diffs between track states."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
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
class RuleTrace:
    position: int
    rule_id: int | None
    rule_type: str
    tracks: list[dict[str, Any]]


@dataclass
class PipelineResult:
    tracks: list[TrackState]
    warnings: list[RuleWarning]
    rule_trace: list[RuleTrace] | None = None


def format_validation_error(exc: ValidationError) -> Msg:
    parts: list[Msg] = []
    for e in exc.errors():
        loc = ".".join(str(x) for x in e["loc"])
        err = (e.get("ctx") or {}).get("error")
        inner = error_msg(err) if isinstance(err, LocalizedError) else raw(str(e["msg"]).removeprefix("Value error, "))
        parts.append(Msg("rule.val_at", loc=loc, message=inner) if loc else inner)
    return join(parts)


def run_pipeline(
    ctx: AlbumContext, rules: list[RuleSpec], *, only_checks: bool = False,
    trace_tracks: set[int] | None = None, protect_originals: bool = False,
    retain: frozenset[str] = frozenset(),
) -> PipelineResult:
    """Apply the rules sequentially; each sees the previous output.

    Invalid rules (unknown type, bad params) are skipped and reported as error warnings.
    """
    from . import get_rule_type  # local import: the registry imports this package

    current = ctx
    warnings: list[RuleWarning] = []
    trace: list[RuleTrace] | None = [] if trace_tracks is not None else None
    for position, spec in enumerate(rules, start=1):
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
        protected = {
            track.id: {key: values for key, values in track.tags.items() if T.is_original_key(key)}
            for track in current.tracks
        } if protect_originals and not rt.is_check else {}
        rule_input = current
        if any(protected.values()):
            rule_input = replace(current, tracks=[
                replace(track, tags={key: values for key, values in track.tags.items() if key not in protected[track.id]})
                for track in current.tracks
            ])
        res = rt.run(rule_input, params)
        if rule_input is not current:
            for track in res.tracks:
                if originals := protected[track.id]:
                    keys = {key.lower() for key in originals}
                    track.tags = {key: values for key, values in track.tags.items() if key.lower() not in keys}
                    track.tags.update(originals)
        if retain and not rt.is_check:
            previous = {t.id: t.tags for t in current.tracks}
            for track in res.tracks:
                for key, values in previous[track.id].items():
                    if key.upper() in retain and T.find_key(track.tags, key) is None:
                        track.tags[key] = list(values)
        warnings.extend(res.warnings)
        if not rt.is_check:
            if trace is not None and trace_tracks:
                before = {t.id: t.tags for t in current.tracks if t.id in trace_tracks}
                changes = []
                for t in res.tracks:
                    if t.id in before and (entries := tag_diff(before[t.id], t.tags)):
                        changes.append({"track_id": t.id, "tags": entries})
                if changes:
                    trace.append(RuleTrace(position, spec.id, spec.type, changes))
            current = AlbumContext(
                current.album_id, current.folder_rel, current.folder_name, current.provider_name, res.tracks
            )
    return PipelineResult(current.tracks, warnings, trace)


# ------------------------------------------------------------------ diff


def _picture_sig(pics: list[dict[str, Any]]) -> list[tuple[str, int]]:
    return [(p["hash"], p.get("type", 3)) for p in pics]


def tag_diff(before: T.Tags, after: T.Tags) -> list[dict[str, Any]]:
    """Compare tag keys case-insensitively, reporting respellings as changes."""
    entries: list[dict[str, Any]] = []
    b = {k.casefold(): (k, v) for k, v in before.items()}
    a = {k.casefold(): (k, v) for k, v in after.items()}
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
    return entries


def diff_track(before: TrackState, after: TrackState) -> dict[str, Any] | None:
    """Per-track diff of tags and pictures, or None if nothing changed."""
    entries = tag_diff(before.tags, after.tags)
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
