"""Album quality findings that are information only (DESIGN 17.6 and 17.7).

They are shown next to the pipeline check warnings but never come from a rule, so they do not stop
the automatic mode and are not part of ``album_check_warnings``. They come out already in the shape of
``core/findings.py`` (key, tier, message, scope, action).
"""

from __future__ import annotations

from typing import Any

from sqlmodel import Session

from ..db.models import Picture, Track
from ..i18n import Msg, dec
from . import findings as F
from . import tags as T
from .dynamics import CLIP_WARN_RUNS, TP_WARN_DBTP

SQUARE_MIN = 0.98
SQUARE_MAX = 1.02


def front_hash(t: Track) -> str | None:
    """The front cover of a track: the picture of type front, else the first one (like picture_policy)."""
    refs = t.current_pictures
    for r in refs:
        if r.get("type", T.FRONT_COVER) == T.FRONT_COVER:
            return r["hash"]
    return refs[0]["hash"] if refs else None


def cover_warnings(session: Session, tracks: list[Track], min_side: int) -> list[dict[str, Any]]:
    """Small front cover and not-square front cover, once per distinct cover of the album."""
    by_hash: dict[str, list[int]] = {}
    for t in tracks:
        h = front_hash(t)
        if h is not None and t.id is not None:
            by_hash.setdefault(h, []).append(t.id)
    out: list[dict[str, Any]] = []
    for h, ids in by_hash.items():
        pic = session.get(Picture, h)
        if pic is None or not pic.width or not pic.height:
            continue
        w, hgt = pic.width, pic.height
        if min_side and min(w, hgt) < min_side:
            out.append(
                F.make(
                    "cover_small", "note", Msg("cover.warn_small", w=w, h=hgt, min=min_side),
                    scope="tracks", track_ids=ids, action=F.cover_review_action(),
                )
            )
        if not SQUARE_MIN <= w / hgt <= SQUARE_MAX:
            out.append(
                F.make(
                    "cover_not_square", "note", Msg("cover.warn_not_square", w=w, h=hgt),
                    scope="tracks", track_ids=ids, action=F.crop_action(ids, h),
                )
            )
    return out


def level_warnings(tracks: list[Track]) -> list[dict[str, Any]]:
    """True peak above 0 dBTP and clipping above the threshold, from the finished analyses."""
    tp: list[float] = []
    tp_ids: list[int] = []
    clip: list[int] = []
    clip_ids: list[int] = []
    for t in tracks:
        if t.analysis_status != "done" or not t.analysis_data:
            continue
        lv = t.analysis_data.get("levels") or {}
        v = lv.get("true_peak_db")
        if v is not None and v > TP_WARN_DBTP:
            tp.append(float(v))
            tp_ids.append(t.id)  # type: ignore[arg-type]
        runs = int(lv.get("clipped_runs") or 0)
        if runs > CLIP_WARN_RUNS:
            clip.append(runs)
            clip_ids.append(t.id)  # type: ignore[arg-type]
    out: list[dict[str, Any]] = []
    if tp:
        out.append(F.make("true_peak", "note", Msg("analysis.tp_over", n=len(tp), tp=dec(max(tp), 1)), scope="tracks", track_ids=tp_ids))
    if clip:
        out.append(F.make("clipping", "note", Msg("analysis.clipping", n=len(clip), runs=max(clip)), scope="tracks", track_ids=clip_ids))
    return out


def quality_warnings(session: Session, tracks: list[Track], min_side: int) -> list[dict[str, Any]]:
    return [*cover_warnings(session, tracks, min_side), *level_warnings(tracks)]
