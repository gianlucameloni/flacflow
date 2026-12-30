"""One model for everything an album tells the user (DESIGN 18.9).

Four server-side producers feed it: the album summary (``core/summary.py``), the pipeline check warnings
(``core/pipeline_service.album_check_warnings``), the quality warnings (``core/quality.py``) and, in the
frontend only, what the client alone knows (integrity, destination check, provider). Each finding is::

    {key, tier, message, scope: "album"|"tracks", track_ids?, count, action?, dismissible, dismissed}

``key`` is stable for the same fact (``disc_total``, ``tag_missing:GENRE``, ``cover_small``...), so a
«Keep as is» survives re-computation. ``action`` is the one way to deal with it:

* ``apply``  one POST to an existing endpoint (one undoable changeset): ``endpoint`` + ``params``, and
             ``alternatives`` (same shape, own ``label``/``params``) when a second answer is nearly as good;
* ``review`` opens the review panel of the album page, ``review_kind`` says which body (``cover``...);
* ``focus``  selects the album's tracks and puts the cursor in the field ``tag``.

Any action may carry ``secondary``: a list of further actions (same shapes) shown after the main one, e.g. «Suggest
from online» next to «Go to field» for a missing tag the online fill can propose (DESIGN 18.19).

Blocks are never dismissible; decisions and notes are (the dismissal is a workspace row, see
``db.models.FindingDismissal``): a dismissed finding is still listed, with ``dismissed`` set, and the frontend
neither counts nor shows it among the things to do.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from sqlmodel import Session, col, select

from ..db.models import Album, FindingDismissal, Track
from ..i18n import Msg
from . import online_fill, scripts, tag_formats, tiers
from .summary import (
    album_missing_tags,
    album_warning_items,
    album_warnings,
    disc_total_item,
    format_items,
)
from .tag_schema import Schema

Scope = Literal["album", "tracks"]


def make(
    key: str,
    tier: tiers.Tier,
    message: Any,
    *,
    scope: Scope = "album",
    track_ids: list[int] | None = None,
    count: int = 1,
    action: dict[str, Any] | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {"key": key, "tier": tier, "message": message, "scope": scope, "count": count}
    if track_ids is not None:
        out["track_ids"] = track_ids
    if action is not None:
        out["action"] = action
    return out


def apply_action(
    label: Any,
    endpoint: str,
    params: dict[str, Any],
    *,
    hint: Any = None,
    done: Any = None,
    alternatives: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {"type": "apply", "label": label, "endpoint": endpoint, "params": params}
    if hint is not None:
        out["hint"] = hint
    if done is not None:
        out["done"] = done
    if alternatives:
        out["alternatives"] = alternatives
    return out


def review_action(label: Any, review_kind: str, *, hint: Any = None) -> dict[str, Any]:
    out: dict[str, Any] = {"type": "review", "label": label, "review_kind": review_kind}
    if hint is not None:
        out["hint"] = hint
    return out


def focus_action(tag: str) -> dict[str, Any]:
    return {"type": "focus", "label": Msg("finding.act.focus", tag=tag), "hint": Msg("finding.act.focus_hint", tag=tag), "tag": tag}


def online_fill_action(tag: str) -> dict[str, Any]:
    """«Suggest from online»: opens the online fill review, the field of ``tag`` first."""
    return {**review_action(Msg("finding.act.online_fill"), "online_fill", hint=Msg("finding.act.online_fill_hint", tag=tag)), "tag": tag}


def missing_tag_action(tag: str, schema: Schema | None) -> dict[str, Any]:
    """«Go to the field», plus «Suggest from online» when the online fill can fill ``tag`` and the schema has it."""
    act = focus_action(tag)
    if schema is not None and online_fill.offers(tag, schema):
        act["secondary"] = [online_fill_action(tag.upper())]
    return act


def unify_action(album_id: int, tag: str, values: list[str], alternatives: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    def one(vals: list[str]) -> dict[str, Any]:
        return {
            "label": Msg("finding.act.unify", values=" / ".join(vals)),
            "params": {"tag": tag, "values": vals},
            "done": Msg("finding.act.unified", tag=tag, values=" / ".join(vals)),
        }

    first = one(values)
    return apply_action(
        first["label"],
        f"/api/albums/{album_id}/uniform-tag",
        first["params"],
        hint=Msg("finding.act.unify_hint", tag=tag),
        done=first["done"],
        alternatives=[one(a["values"]) for a in alternatives or []],
    )


def disc_total_action(album_id: int, total: int) -> dict[str, Any]:
    return apply_action(
        Msg("finding.act.disc_total", total=total),
        f"/api/albums/{album_id}/set-disc-total",
        {"total": total},
        hint=Msg("finding.act.disc_total_hint"),
        done=Msg("finding.act.disc_total_done", total=total),
    )


def format_action(album_id: int, tag: str) -> dict[str, Any]:
    return apply_action(
        Msg("finding.act.format", tag=tag),
        f"/api/albums/{album_id}/normalize-format",
        {"tag": tag},
        hint=Msg("finding.act.format_hint", tag=tag),
        done=Msg("finding.act.format_done", tag=tag),
    )


def crop_action(track_ids: list[int], pic_hash: str) -> dict[str, Any]:
    return apply_action(
        Msg("finding.act.crop"),
        "/api/tracks/pictures/crop",
        {"track_ids": track_ids, "hash": pic_hash},
        hint=Msg("finding.act.crop_hint"),
        done=Msg("finding.act.crop_done"),
    )


def cover_review_action() -> dict[str, Any]:
    return review_action(Msg("finding.act.cover"), "cover", hint=Msg("finding.act.cover_hint"))


# ------------------------------------------------------------------ producers


def summary_findings(
    album: Album,
    tracks: list[Track],
    cover: str | None,
    date_precision: str = tag_formats.DEFAULT_PRECISION,
    schema: Schema | None = None,
) -> list[dict[str, Any]]:
    """The album summary's findings: cover, formats, missing tags, disc total (DESIGN 18.8)."""
    out: list[dict[str, Any]] = []
    for it in album_warning_items(album_warnings(tracks, cover is not None), cover, album_missing_tags(tracks)):
        code, tier = it["code"], it["tier"]
        if code == "tag_missing":
            tag = it["tag"]
            out.append(make(f"tag_missing:{tag.upper()}", tier, Msg("finding.tag_missing", tag=tag), action=missing_tag_action(tag, schema)))
        elif code == "mixed_album_tag":
            out.append(make("mixed_album_tag:ALBUM", tier, Msg("finding.mixed_album_tag")))
        else:
            out.append(make(code, tier, Msg(f"finding.{code}")))
    if (d := disc_total_item(tracks)) is not None:
        out.append(make("disc_total", tiers.DECISION, d["message"], action=disc_total_action(album.id, d["total"])))  # type: ignore[arg-type]
    from .track_coverage import coverage

    report = coverage(tracks)
    if ((report["store_count"] or 0) > len(tracks)
            or any(row["state"] == "partial" and row["missing"] for row in report["rows"])):
        out.append(make("partial:" + _digest(report), tiers.NOTE, Msg("finding.partial")))
    for f in format_items(tracks, date_precision):  # always on, like the disc total: it needs no rule (DESIGN 18.17)
        tag = f["tag"]
        tier = tiers.DECISION if tag in tag_formats.DECISION_TAGS else tiers.NOTE
        msg = Msg("finding.format", tag=tag, n=f["count"], value=f["value"], fixed=f["fixed"])
        out.append(make(f"format:{tag}", tier, msg, action=format_action(album.id, tag)))
    return out


def _digest(message: Any) -> str:
    return hashlib.sha1(json.dumps(message, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:8]


def check_findings(album: Album, checks: list[dict[str, Any]], schema: Schema | None = None) -> list[dict[str, Any]]:
    """Aggregated pipeline check warnings (``pipeline_service.aggregate_warnings``) as findings."""
    out: list[dict[str, Any]] = []
    for c in checks:
        msg = c["message"]
        code = msg.get("code", "") if isinstance(msg, dict) else ""
        data = c.get("data") or {}
        action: dict[str, Any] | None = None
        key = f"{c['rule']}:{_digest(msg)}"
        if fix := data.get("fix"):
            key = f"consistency:{str(fix['tag']).upper()}"
            action = unify_action(album.id, fix["tag"], fix["values"], data.get("alternatives"))  # type: ignore[arg-type]
        elif code == "rule.tag_missing":
            tag = str((msg.get("params") or {}).get("tag", ""))
            key = f"tag_missing:{tag.upper()}"
            action = missing_tag_action(tag, schema)
        elif code == "rule.tag_recommended_missing":  # the schema's recommended tags: a note, never counted
            tag = str((msg.get("params") or {}).get("tag", ""))
            key = f"tag_recommended:{tag.upper()}"
            action = missing_tag_action(tag, schema)
        out.append(make(key, c["tier"], msg, count=c.get("count", 1), action=action))
    return out


def album_findings(
    album: Album,
    tracks: list[Track],
    cover: str | None,
    checks: list[dict[str, Any]],
    quality: list[dict[str, Any]],
    dismissed: set[str],
    date_precision: str = tag_formats.DEFAULT_PRECISION,
    schema: Schema | None = None,
) -> list[dict[str, Any]]:
    """Every finding of one album, in display order: summary, pipeline checks, quality, international titles. The same missing tag
    reported by the summary and by ``check_required`` is one finding (the pipeline's)."""
    from_checks = check_findings(album, checks, schema)
    taken = {f["key"] for f in from_checks}
    items = [f for f in summary_findings(album, tracks, cover, date_precision, schema) if f["key"] not in taken]
    intl = scripts.intl_finding(tracks)
    return finalize([*items, *from_checks, *quality, *([intl] if intl else [])], dismissed)


def finalize(items: list[dict[str, Any]], dismissed: set[str]) -> list[dict[str, Any]]:
    """Unique keys (a clash gets a numeric suffix), then ``dismissible`` and ``dismissed``."""
    seen: dict[str, int] = {}
    out = []
    for it in items:
        n = seen.get(it["key"], 0)
        seen[it["key"]] = n + 1
        key = it["key"] if not n else f"{it['key']}:{n + 1}"
        can = it["tier"] != tiers.BLOCK
        out.append({**it, "key": key, "dismissible": can, "dismissed": can and key in dismissed})
    return out


def count_tiers(findings: list[dict[str, Any]]) -> dict[str, int]:
    """Tier counts of the findings still open (a dismissed one counts nowhere)."""
    return tiers.count_tiers([f for f in findings if not f["dismissed"]])


# ------------------------------------------------------------------ dismissals


def dismissed_keys(session: Session, album_ids: list[int]) -> dict[int, set[str]]:
    out: dict[int, set[str]] = {}
    if not album_ids:
        return out
    for d in session.exec(select(FindingDismissal).where(col(FindingDismissal.album_id).in_(album_ids))).all():
        out.setdefault(d.album_id, set()).add(d.key)
    return out


def dismiss(session: Session, workspace_id: int, album_id: int, key: str) -> None:
    exists = session.exec(
        select(FindingDismissal).where(FindingDismissal.album_id == album_id, FindingDismissal.key == key)
    ).first()
    if exists is None:
        session.add(FindingDismissal(workspace_id=workspace_id, album_id=album_id, key=key))
        session.commit()


def restore(session: Session, album_id: int, key: str) -> None:
    for d in session.exec(
        select(FindingDismissal).where(FindingDismissal.album_id == album_id, FindingDismissal.key == key)
    ).all():
        session.delete(d)
    session.commit()
