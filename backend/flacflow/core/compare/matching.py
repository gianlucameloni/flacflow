"""Match reference files to workspace tracks: tags (album + disc + track), fuzzy title, duration."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

TITLE_RATIO = 0.85
DURATION_TOLERANCE = 1.5  # seconds
MIN_AUTO_CONFIDENCE = 0.5  # below this a match is proposed but not included by default
DURATION_ONLY_CONFIDENCE = 0.45  # just under the threshold: a suggestion, excluded by default

_SUFFIX = re.compile(
    r"\s*[\(\[][^\)\]]*(album version|remaster(ed)?|mono|stereo|explicit|clean|bonus|version|edit)[^\)\]]*[\)\]]\s*$",
    re.I,
)
_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)


def norm_text(s: str | None, strip_suffix: bool = True) -> str:
    s = unicodedata.normalize("NFKC", s or "").casefold()
    if strip_suffix:
        for _ in range(3):
            new = _SUFFIX.sub("", s)
            if new == s:
                break
            s = new
    s = _PUNCT.sub(" ", s)
    return " ".join(s.split())


def to_int(v: str | None) -> int | None:
    m = re.match(r"\s*0*(\d+)", v or "")
    return int(m.group(1)) if m else None


@dataclass
class Key:
    """Normalized identity of a reference or of a workspace track."""

    album: str
    disc: int
    track: int | None
    title: str
    duration: float


def key_from_tags(tags: dict[str, list[str]], duration: float) -> Key:
    def first(name: str) -> str | None:
        for k, v in tags.items():
            if k.casefold() == name and v:
                return v[0]
        return None

    return Key(
        norm_text(first("album"), False),
        to_int(first("discnumber")) or 1,
        to_int(first("tracknumber")),
        norm_text(first("title")),
        float(duration or 0),
    )


def title_ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio() if a and b else 0.0


def match_one(ref: Key, tracks: list[tuple[int, Key]]) -> dict[str, Any]:
    """Best candidate for ``ref``: ``{track_id, confidence, reason, candidates}``."""
    dur_ok = lambda k: ref.duration > 0 and k.duration > 0 and abs(k.duration - ref.duration) <= DURATION_TOLERANCE  # noqa: E731
    # 1. album + disc + track number
    exact = [
        (tid, k) for tid, k in tracks
        if ref.track is not None and k.track == ref.track and k.disc == ref.disc
        and ref.album and k.album == ref.album
    ]  # fmt: skip
    if len(exact) == 1:
        tid, k = exact[0]
        r = title_ratio(ref.title, k.title)
        if r >= TITLE_RATIO or not ref.title or not k.title:
            return _res(tid, 0.97 if dur_ok(k) else 0.92, "album + disco + traccia" + (" + titolo" if r >= TITLE_RATIO else ""))
        if dur_ok(k):
            return _res(tid, 0.8, "album + disco + traccia + durata (titolo diverso)")
        return _res(tid, 0.45, "album + disco + traccia, ma titolo e durata diversi")
    # 2. fuzzy title
    fuzzy = sorted(
        ((title_ratio(ref.title, k.title), tid, k) for tid, k in tracks if ref.title and k.title),
        key=lambda x: -x[0],
    )
    good = [x for x in fuzzy if x[0] >= TITLE_RATIO]
    if good:
        same_album = [x for x in good if ref.album and x[2].album == ref.album]
        pool = same_album or good
        by_dur = [x for x in pool if dur_ok(x[2])]
        if len(by_dur) == 1:
            return _res(by_dur[0][1], 0.85, f"titolo simile ({by_dur[0][0]:.2f}) + durata")
        if len(pool) == 1:
            conf = 0.75 if same_album else 0.6
            return _res(pool[0][1], conf, f"titolo simile ({pool[0][0]:.2f})" + (" nello stesso album" if same_album else ""))
        best = pool[0]
        return _res(best[1], 0.35, f"ambiguo: {len(pool)} tracce con titolo simile", [x[1] for x in pool[:5]])
    # 3. duration fallback
    cand = sorted((abs(k.duration - ref.duration), tid) for tid, k in tracks if dur_ok(k))
    if len(cand) == 1:
        # the duration alone is a weak hint: proposed as a suggestion, never included by default
        return _res(cand[0][1], DURATION_ONLY_CONFIDENCE, "solo la durata coincide (da confermare)")
    if cand:
        return _res(cand[0][1], 0.25, f"ambiguo: {len(cand)} tracce con durata simile", [t for _, t in cand[:5]])
    return _res(None, 0.0, "nessuna corrispondenza")


def _res(tid: int | None, conf: float, reason: str, cands: list[int] | None = None) -> dict[str, Any]:
    return {"track_id": tid, "confidence": round(conf, 2), "reason": reason, "candidates": cands or []}


def match_all(refs: list[tuple[str, Key]], tracks: list[tuple[int, Key]]) -> dict[str, dict[str, Any]]:
    """Match every reference; a track is given to one reference only (the more confident one)."""
    res = {rid: match_one(k, tracks) for rid, k in refs}
    taken: dict[int, str] = {}
    for rid in sorted(res, key=lambda r: -res[r]["confidence"]):
        tid = res[rid]["track_id"]
        if tid is None:
            continue
        if tid in taken:
            res[rid] = _res(None, 0.0, "traccia già abbinata a un altro file")
        else:
            taken[tid] = rid
    return res
