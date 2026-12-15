"""Findings are grouped into three tiers by consequence.

* ``block``    stops the export (corrupt file, no TRACKNUMBER): red, always shown, counted.
* ``decision`` the user has to decide something (album split, inconsistent values, required tag missing,
               files already at the destination, cover only in the folder): amber, one-click fix, counted.
* ``note``     information (DR, true peak, clipping, upsampling, small cover, missing MD5, likely duplicate,
               no provider): neutral, collapsed, never counted.

This module is the single place where backend findings are given a tier; the API sends it as a ``tier``
field (check warnings, album ``warning_items``, plan ``warning_tiers`` and ``tiers``) and the frontend only
maps a tier to a colour (``frontend/src/lib.ts``). What only the frontend knows (integrity, analysis,
destination check of an album) is mapped in ``frontend/src/components/statusModel.ts`` with the same rules.
"""

from __future__ import annotations

from typing import Any, Literal

Tier = Literal["block", "decision", "note"]
BLOCK: Tier = "block"
DECISION: Tier = "decision"
NOTE: Tier = "note"

# album summary warning codes (core/summary.py)
ALBUM_WARNING_TIERS: dict[str, Tier] = {
    "mixed_album_tag": DECISION,
    "cover_folder_only": DECISION,
    "partial_cover": DECISION,
    "no_cover": NOTE,
    "mixed_format": NOTE,
    "mixed_lossy": DECISION,
    "lossy_no_analysis": NOTE,
    "disc_from_folder": NOTE,
}

# rule message codes that are information only; anything else a rule warns about needs a decision
_NOTE_RULE_CODES = {
    "rule.num_gaps",
    "rule.num_gaps_more",
    "rule.tracktotal_differs",
    "rule.disctotal_differs",
    "rule.totals_differ",
    "rule.total_differs",
    "rule.disc_prefix",
    "rule.feat_aa_not_moved",
    "rule.feat_no_title",
    "rule.feat_title_has",
    "rule.feat_to_split",
    "rule.path_group_ignored",
    "rule.path_no_match",
}
_BLOCK_TAGS = {"TRACKNUMBER"}


def missing_tag_tier(tag: str) -> Tier:
    """A missing TRACKNUMBER blocks the export; any other required tag needs a decision (the same rule for the album summary and ``rule.tag_missing``)."""
    return BLOCK if tag.upper() in _BLOCK_TAGS else DECISION


def check_tier(w: dict[str, Any]) -> Tier:
    """Tier of one aggregated pipeline check warning (``{"rule", "message", "severity", ...}``)."""
    msg = w.get("message")
    code = msg.get("code", "") if isinstance(msg, dict) else ""
    params = msg.get("params", {}) if isinstance(msg, dict) else {}
    if code == "rule.num_missing":
        return BLOCK
    if code == "rule.tag_missing" and missing_tag_tier(str(params.get("tag", ""))) == BLOCK:
        return BLOCK
    if code in _NOTE_RULE_CODES or w.get("severity") == "info":
        return NOTE
    return DECISION


# plan (export preview) warnings
_PLAN_DECISION = {"destcheck.already_present", "plan.integrity_error_n"}
_PLAN_NOTE = {
    "destcheck.duplicate",
    "plan.integrity_pending_n",
    "plan.forced_n",
    "plan.lite_reduced",
    "plan.replaygain_track",
    "plan.replaygain_album",
    "plan.album_prefix",
    "plan.empty_values",
}


def plan_tier(msg: Any) -> Tier:
    code = msg.get("code", "") if isinstance(msg, dict) else ""
    if code in _PLAN_DECISION:
        return DECISION
    if code in _PLAN_NOTE:
        return NOTE
    return DECISION  # an unknown warning is not silently hidden


def plan_tiers(*, error_count: int, split_albums: int, existing: bool, warnings: list[Any]) -> dict[str, int]:
    """Counts of the plan header. Files already at the destination (the ``exists`` rows or what the destination
    check found there) are ONE decision, the conflicts block; each split album is one decision; every other
    decision-tier warning is one each."""
    tiers = [plan_tier(w) for w in warnings]
    present = any(isinstance(w, dict) and w.get("code") == "destcheck.already_present" for w in warnings)
    others = sum(
        1 for w, t in zip(warnings, tiers, strict=True)
        if t == DECISION and not (isinstance(w, dict) and w.get("code") == "destcheck.already_present")
    )
    return {
        "block": error_count,
        "decision": split_albums + (1 if existing or present else 0) + others,
        "note": sum(1 for t in tiers if t == NOTE),
    }


def count_tiers(items: list[dict[str, Any]]) -> dict[str, int]:
    """``{"block": n, "decision": n, "note": n}`` of items that carry a ``tier`` (count counts occurrences)."""
    out = {BLOCK: 0, DECISION: 0, NOTE: 0}
    for it in items:
        out[it.get("tier", NOTE)] += int(it.get("count", 1))
    return out
