"""compute_totals: the numbers and the album artist the other rules cannot guess, only when missing.

* TRACKTOTAL (per disc) and DISCTOTAL.
* DISCNUMBER: 1 for a single-disc album, or the disc taken from the disc folder («CD1», «Disc 2»).
* ALBUMARTIST: the ARTIST of the tracks when all of them share the same main artist. Guests are ignored
  (``A (feat. B)``, ``A [ft. B]``, ``A feat. B``, ``A ft. B``, ``A featuring B``, case-insensitive);
  nothing else is split, so «A & B» is an artist of its own. Not touched when any track already has an
  ALBUMARTIST, and not set when the artists genuinely differ: that is the ``compilation`` rule's job, which
  runs before this one in the seeded pipeline and wins.
"""

from __future__ import annotations

from collections import Counter

from pydantic import BaseModel

from ...i18n import Msg
from .. import tags as T
from .base import AlbumContext, RuleResult, RuleType, RuleWarning, TrackState, clone_tracks


class Params(BaseModel):
    pass


def disc_of(t: TrackState) -> int:
    d = T.leading_int(T.get_first(t.tags, "DISCNUMBER"))
    if d is None:
        d = t.suggested_disc
    return d if d is not None else 1


def _shared_main_artist(tracks: list[TrackState]) -> str | None:
    """The main artist all tracks share (spelling of the first track), or None."""
    firsts = []
    for t in tracks:
        vals = [v for v in T.get_values(t.tags, "ARTIST") if v.strip()]
        name = T.main_artist(vals[0]) if vals else ""
        if not name:
            return None
        firsts.append(name)
    if not firsts or len({n.casefold() for n in firsts}) != 1:
        return None
    return firsts[0]


def run(ctx: AlbumContext, params: Params, *, album_tags: bool = True) -> RuleResult:
    tracks = clone_tracks(ctx)
    warnings: list[RuleWarning] = []
    per_disc = Counter(disc_of(t) for t in tracks)
    disc_total = len(per_disc)
    if album_tags:
        for t in tracks:
            if not (T.get_first(t.tags, "DISCNUMBER") or "").strip() and (disc_total == 1 or t.suggested_disc is not None):
                t.tags = T.set_values(t.tags, "DISCNUMBER", [str(disc_of(t))])
        has_albumartist = any(v.strip() for t in tracks for v in T.get_values(t.tags, "ALBUMARTIST"))
        shared = None if has_albumartist else _shared_main_artist(tracks)
        if shared:
            for t in tracks:
                t.tags = T.set_values(t.tags, "ALBUMARTIST", [shared])
    for t in tracks:
        for key, value in (("TRACKTOTAL", per_disc[disc_of(t)]), ("DISCTOTAL", disc_total)):
            existing = (T.get_first(t.tags, key) or "").strip()
            if not existing:
                t.tags = T.set_values(t.tags, key, [str(value)])
            elif T.leading_int(existing) != value:
                warnings.append(
                    RuleWarning(
                        t.id, "compute_totals", Msg("rule.totals_differ", key=key, existing=existing, value=value)
                    )
                )
    return RuleResult(tracks, warnings)


RULE = RuleType(
    "compute_totals",
    "Calcola totali",
    "Imposta se mancanti: TRACKTOTAL (per disco), DISCTOTAL, DISCNUMBER (disco unico o cartella del disco) e ALBUMARTIST (artista principale comune, ignorando i feat.).",
    Params,
    run,
)
