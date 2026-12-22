"""Guided fill of MISSING tags from MusicBrainz and (with a token) Discogs (DESIGN 18.19).

Nothing here runs by itself: the lookup is made when the user opens the review panel, never when a workspace is
opened and never inside a pipeline rule. Which remote release is the local album is answered by
``online.identity.find_release`` (the barcode first, when the album has one); this module turns the matched release
into *proposed fields*: tags of the tag schema, missing on at least one track, that the sources can fill.

Edition-level fields (DATE, label, catalogue number, barcode, ids...) are only offered for a CONFIRMED release (full
confidence, or the one the user picked). ORIGINALDATE belongs to the primary release's group.
GENRE can be an unchecked hint from a different source. Discovery sends allowlisted query fields only.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from sqlmodel import Session, select

from ..db.models import AlbumRelease
from ..i18n import Msg
from . import album_credits, artist_credits, tag_compare, tag_formats
from . import cover_search as cs_
from . import tags as T
from .intl_compose import same
from .intl_style import editorial_variant
from .online import discovery
from .online import identity as ident
from .online import itunes as store
from .overlay import OverlayError
from .tag_schema import Schema

# the tags a source can fill, in the order the panel lists them
ORIGINALDATE = "ORIGINALDATE"
GROUP_TAGS = (ORIGINALDATE,)  # release-group level, from the chosen release only
HINT_TAGS = ("GENRE",)  # a hint: offered, never pre-ticked
EDITION_TAGS = (
    "DATE", "ALBUMARTIST", "COMPILATION", "LABEL", "CATALOGNUMBER", "BARCODE",
    "MUSICBRAINZ_ALBUMID", "MUSICBRAINZ_RELEASEGROUPID", "MUSICBRAINZ_ALBUMARTISTID",
)
FILLABLE = (ORIGINALDATE, *EDITION_TAGS, *HINT_TAGS)
REPLACEABLE = tag_compare.COMPARED  # the tags a validate-mode row may replace (never GENRE, never a name)
VARIOUS = "Various Artists"
MB_VARIOUS_ID = "89ad4ac3-39f7-470e-963a-56509c546377"
_REF = re.compile(r"(?:discogs|musicbrainz):[\w.-]+")


def in_schema(tag: str, schema: Schema) -> bool:
    up = tag.upper()
    return up in schema["required"] or up in schema["recommended"]


def offers(tag: str, schema: Schema) -> bool:
    """Can the online fill propose ``tag``? It must be fillable and in the schema (the schema is the one switch)."""
    return tag.upper() in FILLABLE and in_schema(tag, schema)


def valid_ref(ref: str, *, itunes: bool = False) -> bool:
    return bool(_REF.fullmatch(ref) or (itunes and ref.startswith("itunes:") and store.ID.fullmatch(ref[7:])))


def level_of(tag: str) -> str:
    return "group" if tag in GROUP_TAGS else "hint" if tag in HINT_TAGS else "edition"


# ------------------------------------------------------------------ the release picked for an album


def stored_release(session: Session, album_id: int, *, itunes: bool = False) -> str | None:
    row = session.exec(select(AlbumRelease).where(AlbumRelease.album_id == album_id)).first()
    return row.release if row and valid_ref(row.release, itunes=itunes) else None


def store_release(session: Session, workspace_id: int, album_id: int, ref: str, *, itunes: bool = False) -> None:
    """Remember the release the user picked for the album (a workspace row: it goes away with the workspace)."""
    if not valid_ref(ref, itunes=itunes):
        return
    row = session.exec(select(AlbumRelease).where(AlbumRelease.album_id == album_id)).first()
    if row is None:
        session.add(AlbumRelease(workspace_id=workspace_id, album_id=album_id, release=ref))
    elif row.release != ref:
        row.release = ref
        session.add(row)
    else:
        return
    session.commit()


# ------------------------------------------------------------------ what the album misses


def blank(tags: T.Tags, tag: str) -> bool:
    return not any(v.strip() for v in T.get_values(tags, tag))


def missing_tracks(tags_by_track: dict[int, T.Tags], tag: str) -> list[int]:
    return [tid for tid, tags in tags_by_track.items() if blank(tags, tag)]


def local_barcode(tags_by_track: dict[int, T.Tags]) -> str | None:
    valid = [code for tags in tags_by_track.values() for raw in T.get_values(tags, "BARCODE")
             if (code := tag_formats.canonical("BARCODE", raw))]
    return valid[0] if len({code.zfill(13) for code in valid}) == 1 else None


# ------------------------------------------------------------------ identity


def identify(
    album: ident.AlbumIn, barcode: str | None, release: str | None, query: str | None, token: str, ua: str,
    *, itunes: bool = False,
) -> tuple[ident.IdentityResult, bool]:
    return discovery.discover(album, barcode, release, query, token, ua, enabled=itunes)


def _is_various(name: str) -> bool:
    return same(name.strip(), VARIOUS) or name.strip().casefold() == "various"


def _credit(detail: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    parts = [c for c in detail.get("artist-credit") or [] if isinstance(c, dict)]
    name = "".join(f"{c.get('name') or (c.get('artist') or {}).get('name') or ''}{c.get('joinphrase') or ''}" for c in parts)
    return ident._clean(name), parts


def facts_of(rel: ident.Release, detail: dict[str, Any] | None) -> dict[str, str]:
    """The raw values a release gives, by tag (not yet canonical); only what the source really says."""
    out: dict[str, str] = {}
    if rel.source == "musicbrainz":
        d = detail or {}
        if date := d.get("date") or rel.date:
            out["DATE"] = str(date)
        li = next((x for x in d.get("label-info") or [] if isinstance(x, dict)), {})
        if (li.get("label") or {}).get("name") or rel.info.get("label"):
            out["LABEL"] = ident._clean((li.get("label") or {}).get("name") or rel.info.get("label"))
        if li.get("catalog-number") or rel.info.get("catno"):
            out["CATALOGNUMBER"] = ident._clean(li.get("catalog-number") or rel.info.get("catno"))
        if d.get("barcode") or rel.info.get("barcode"):
            out["BARCODE"] = str(d.get("barcode") or rel.info.get("barcode"))
        out["MUSICBRAINZ_ALBUMID"] = rel.id
        if media := [m for m in d.get("media") or [] if isinstance(m, dict)]:
            out["DISCTOTAL"] = str(len(media))
        if gid := (d.get("release-group") or {}).get("id"):
            out["MUSICBRAINZ_RELEASEGROUPID"] = str(gid)
        if first := (d.get("release-group") or {}).get("first-release-date"):
            out[ORIGINALDATE] = str(first)
        name, credit = _credit(d)
        name = name or rel.artist
        various = bool(name) and _is_various(name) or any((c.get("artist") or {}).get("id") == MB_VARIOUS_ID for c in credit)
        if name:
            out["ALBUMARTIST"] = VARIOUS if various else name
        if various:
            out["COMPILATION"] = "1"
        elif len(credit) == 1 and (aid := (credit[0].get("artist") or {}).get("id")):
            out["MUSICBRAINZ_ALBUMARTISTID"] = str(aid)
        if rel.tracks:
            out["TRACKTOTAL"] = str(rel.tracks)
    elif rel.source == "itunes":
        record = rel.raw.get("rec") or {}
        if rel.date:
            out["DATE"] = str(record.get("releaseDate") or rel.date)
        if rel.artist:
            out["ALBUMARTIST"] = VARIOUS if _is_various(rel.artist) else rel.artist
            if _is_various(rel.artist):
                out["COMPILATION"] = "1"
        if rel.tracks:
            out["TRACKTOTAL"] = str(rel.tracks)
        if genre := ident._clean(record.get("primaryGenreName")):
            out["GENRE"] = genre
        if rel.info.get("barcode"):
            out["BARCODE"] = rel.info["barcode"]
    elif rel.source == "discogs":
        rec = rel.raw.get("rec") or {}
        released = str(rec.get("released") or "")
        year = str(rec.get("year") or rel.date or "")
        out["DATE"] = released if tag_formats.canonical("DATE", released, "keep") else year
        if rel.info.get("label"):
            out["LABEL"] = rel.info["label"]
        if rel.info.get("catno"):
            out["CATALOGNUMBER"] = rel.info["catno"]
        if rel.info.get("barcode"):
            out["BARCODE"] = rel.info["barcode"]
        if rel.artist:
            out["ALBUMARTIST"] = VARIOUS if _is_various(rel.artist) else rel.artist
            if _is_various(rel.artist):
                out["COMPILATION"] = "1"
        genres = [g for g in rec.get("genres") or [] if isinstance(g, str) and g.strip()]
        if genres:
            out["GENRE"] = genres[0].strip()
    return out


def confirmed(rel: ident.Release, picked: str | None) -> bool:
    """The edition is the album's: full confidence, or the release the user picked."""
    return rel.confidence == "full" or (picked is not None and rel.ref == picked)


def propose(
    tags_by_track: dict[int, T.Tags],
    releases: list[ident.Release],
    details: dict[str, dict[str, Any]],
    picked: str | None,
    schema: Schema,
    precision: str,
) -> list[dict[str, Any]]:
    """The proposed fields. ``releases``: the release shown as the match first, then the other sources' chosen
    ones; the first one that gives a usable value for a tag wins."""
    facts = {r.ref: facts_of(r, details.get(r.ref)) for r in releases}
    out: list[dict[str, Any]] = []
    for tag in FILLABLE:
        if not in_schema(tag, schema):
            continue
        ids = missing_tracks(tags_by_track, tag)
        if not ids:
            continue
        for rel in releases:
            ok = rel is releases[0] and confirmed(rel, picked)
            if (tag in GROUP_TAGS and (rel.source != "musicbrainz" or not ok)) or (tag in EDITION_TAGS and not ok):
                continue
            value = tag_formats.canonical(tag, facts[rel.ref].get(tag, ""), precision)
            if value is None:
                continue
            others = sorted({v for tags in tags_by_track.values() for v in T.get_values(tags, tag) if v.strip()})
            out.append({
                "tag": tag, "value": value, "source": rel.source, "release": rel.ref, "level": level_of(tag),
                "ticked": ok and tag not in HINT_TAGS and rel.confidence == "full"
                          and all(tag_formats.canonical(tag, v, "keep") == value for v in others),
                "track_ids": ids,
                "scope": "album" if len(ids) == len(tags_by_track) else "tracks", "current": others,
            })
            break
    return out


def _single_disc(tags_by_track: dict[int, T.Tags]) -> bool:
    """TRACKTOTAL is per disc: a release's track count only compares to it on a one-disc album."""
    for tags in tags_by_track.values():
        for tag in ("DISCNUMBER", "DISCTOTAL"):
            for v in T.get_values(tags, tag):
                if any((n := tag_compare.number_of(part)) is not None and n > 1 for part in v.split("/")):
                    return False
    return True


def differences(
    tags_by_track: dict[int, T.Tags],
    releases: list[ident.Release],
    details: dict[str, dict[str, Any]],
    picked: str | None,
    schema: Schema,
    precision: str,
) -> list[dict[str, Any]]:
    """The values that are present but probably wrong (validate mode): warnings, never pre-ticked. Only the
    CONFIRMED releases speak (full confidence, a barcode hit or the user's pick); a missing remote value is never a
    difference; see ``core/tag_compare.py`` for the per-tag rules."""
    sure = [r for r in releases if confirmed(r, picked)]
    facts = {r.ref: facts_of(r, details.get(r.ref)) for r in releases}
    original_years = {
        y for r in releases if r.source == "musicbrainz" and (y := tag_compare.year_of(facts[r.ref].get(ORIGINALDATE, ""))) is not None
    }
    for tags in tags_by_track.values():
        original_years |= {y for v in T.get_values(tags, ORIGINALDATE) if (y := tag_compare.year_of(v)) is not None}
    single = _single_disc(tags_by_track)
    out: list[dict[str, Any]] = []
    for tag in REPLACEABLE:
        if not in_schema(tag, schema) or (tag == "TRACKTOTAL" and not single):
            continue
        for rel in sure:
            if tag == ORIGINALDATE and rel.source != "musicbrainz":
                continue
            remote = tag_formats.canonical(tag, facts[rel.ref].get(tag, ""), precision)
            if remote is None:
                continue
            hits: dict[int, tag_compare.Diff] = {}
            for tid, tags in tags_by_track.items():
                if d := tag_compare.compare(tag, T.get_values(tags, tag), remote, precision, frozenset(original_years), T.get_values(tags, f"{tag}_INTL")):
                    hits[tid] = d
            if hits:
                shown = sorted({v for tid in hits for v in T.get_values(tags_by_track[tid], tag) if v.strip()})
                first = next(iter(hits.values()))
                out.append({
                    "tag": tag, "value": remote, "source": rel.source, "release": rel.ref, "level": level_of(tag),
                    "ticked": False, "track_ids": list(hits), "scope": "album" if len(hits) == len(tags_by_track) else "tracks",
                    "current": shown, "reason": first.reason,
                    "severity": "warn" if any(d.severity == "warn" for d in hits.values()) else "info",
                })
            break  # the first confirmed release that gives a usable value speaks for the tag
    return out


def edition_fields(
    tags_by_track: dict[int, T.Tags],
    release: ident.Release,
    detail: dict[str, Any] | None,
    schema: Schema,
    precision: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build opt-in rows from the explicitly chosen source, retaining exact current values."""
    facts = facts_of(release, detail)
    if release.source == "discogs":
        # The search hit can refer to a different edition. Use dates from this
        # release's own record, where the source supplied one.
        record = release.raw.get("rec") or {}
        released = str(record.get("released") or "")
        facts["DATE"] = released if tag_formats.canonical("DATE", released, "keep") else str(record.get("year") or "")
    fields: list[dict[str, Any]] = []
    differs: list[dict[str, Any]] = []
    for tag in (*EDITION_TAGS, ORIGINALDATE):
        if not offers(tag, schema) or (value := tag_formats.canonical(tag, facts.get(tag, ""), precision)) is None:
            continue
        missing: dict[int, list[str]] = {}
        existing: dict[int, list[str]] = {}
        for track_id, tags in tags_by_track.items():
            current = T.get_values(tags, tag)
            if blank(tags, tag):
                missing[track_id] = current
            elif current != [value]:
                existing[track_id] = current
        for expected, is_replacement in ((missing, False), (existing, True)):
            if not expected:
                continue
            row = {
                "tag": tag, "value": value, "source": release.source, "release": release.ref, "level": level_of(tag),
                "ticked": False, "track_ids": list(expected), "expected": expected,
                "scope": "album" if len(expected) == len(tags_by_track) else "tracks",
                "current": sorted({v for values in expected.values() for v in values if v.strip()}),
            }
            if is_replacement:
                differs.append({**row, "reason": "value_differs", "severity": "info"})
            else:
                fields.append(row)
    return fields, differs



def name_fields(
    album: ident.AlbumIn, tags_by_track: dict[int, T.Tags], release: ident.Release, schema: Schema,
) -> list[dict[str, Any]]:
    """Only the chosen pressing supplies standard names. Never infer a track artist from the album."""
    rows: dict[tuple[Any, ...], dict[str, Any]] = {}

    def add(tid: int, tag: str, value: str, match: str = "corroborated") -> None:
        value = value.strip()
        current = T.get_values(tags_by_track[tid], tag)
        if not value or not in_schema(tag, schema) or current == [value] or len(current) > 1:
            return
        before = current[0] if current else ""
        if tag in T.INTL_ARTIST_BASES:
            if album_credits.edition_ops(tags_by_track[tid], tag, value) is None:
                return
        elif T.get_values(tags_by_track[tid], tag + T.INTL_SUFFIX) and (
            artist_credits.association_key(before) != artist_credits.association_key(value)
        ):
            # Realignment would delete an existing translation for a different subject.
            return
        if match in ("duration_conflict", "version_conflict"):
            category = "warning"
        elif match != "corroborated" or tag in album.removed:
            category = "review"
        elif not before.strip():
            category = "missing"
        elif editorial_variant(before, value):
            category = "style"
        else:
            category = "review"
        shared = tag in ("ALBUM", "ALBUMARTIST")
        key = (tag, before, value, category, None if shared else tid)
        row = rows.setdefault(key, {
            "tag": tag, "value": value, "current": current if before.strip() else [], "track_ids": [],
            "source": release.source, "release": release.ref, "level": "edition",
            "scope": "album" if shared else "tracks", "name_class": category,
            "alignment": match, "ticked": category in ("missing", "style"),
        })
        row["track_ids"].append(tid)

    artist = facts_of(release, release.raw.get("detail")).get("ALBUMARTIST") or release.artist
    for tid in tags_by_track:
        add(tid, "ALBUM", release.title)
        add(tid, "ALBUMARTIST", artist)
    tracks = release.tracklist or []
    for pair in ident.align_tracks(album.tracks, tracks, album.duration_percent):
        index, reason = pair["remote_index"], pair["reason"]
        if index is None or reason in ("recording_conflict", "order_conflict"):
            continue
        track = tracks[index]
        add(pair["local_id"], "TITLE", track.title, reason)
        add(pair["local_id"], "ARTIST", track.artist, reason)
    return list(rows.values())


def lookup(
    album: ident.AlbumIn,
    tags_by_track: dict[int, T.Tags],
    version: str,
    schema: Schema,
    precision: str,
    token: str = "",
    query: str | None = None,
    release: str | None = None,
    validate: bool = False,
    edition: bool = False,
    selected_only: bool = False,
    storefront: str = "",
    itunes: bool = False,
) -> dict[str, Any]:
    """Ask the sources (one after the other; a failing source only adds an entry to ``errors``). ``release``
    (``<source>:<id>``) is the release the user picked or stored for the album."""
    ua = cs_.user_agent(version)
    barcode = local_barcode(tags_by_track) or album.identifiers.get("BARCODE")
    if selected_only:
        res = discovery.selected(album, release, token, ua, itunes, barcode, storefront=storefront)
        by_barcode = False
    else:
        res, by_barcode = identify(album, barcode, release, query, token, ua, itunes=itunes)
    errors = list(res.errors)
    chosen = res.chosen
    rels: list[ident.Release] = []
    if chosen:
        rels.append(chosen)
    for r in res.chosen_by_source.values():
        if r is not None and r not in rels:
            rels.append(r)
    picked = release if any(r.ref == release for r in rels) else None
    details = {r.ref: r.raw.get("detail", {}) for r in rels if r.source == "musicbrainz"}
    # a match that is neither confirmed nor the user's pick (low confidence) may be ANOTHER album: no field at all
    # until the user says it is theirs
    unsure = chosen is None or not confirmed(chosen, picked)
    if edition:
        fields, differs = (
            edition_fields(tags_by_track, chosen, details.get(chosen.ref), schema, precision)
            if chosen and chosen.ref == release else ([], [])
        )
    else:
        fields = [] if unsure else propose(tags_by_track, rels, details, picked, schema, precision)
        differs = differences(tags_by_track, rels[:1], details, picked, schema, precision) if validate and not unsure else []
    if selected_only and validate and chosen and chosen.ref == release:
        fields = [f for f in fields if f["tag"] != "ALBUMARTIST"]
        differs = [f for f in differs if f["tag"] != "ALBUMARTIST"]
        for row in name_fields(album, tags_by_track, chosen, schema):
            if row["current"]:
                differs.append({**row, "reason": "value_differs", "severity": "info"})
            else:
                fields.append(row)
    reasons_by_ref = {r.ref: r.info["reasons"] for r in res.releases}
    for row in fields + differs:
        tag = row["tag"]
        reasons = list(reasons_by_ref.get(row["release"], []))
        if tag in album.removed:
            reasons.append("removed")
        if row.get("current") and any(tag_formats.canonical(tag, v, "keep") != row["value"] for v in row["current"]):
            reasons.append("existing_value")
        if tag == "DATE" and not album.originals.get("DATE") and album.originals.get("YEAR"):
            reasons.append("year_only")
        if not row.get("name_class") and any(reason in reasons for reason in ("removed", "existing_value", "year_only")):
            row["ticked"] = False
        row["reasons"] = reasons
        row["expected"] = {tid: T.get_values(tags_by_track[tid], tag) for tid in row["track_ids"]}
        row["proposal_id"] = hashlib.sha256(json.dumps(
            [row["release"], tag, row["value"], row["expected"]], sort_keys=True,
        ).encode()).hexdigest()[:24]
    return {
        "release_candidates": [{**r.view(), "reasons": r.info["reasons"],
                                "aligned_tracks": r.info["aligned_tracks"], "verified_tracks": r.info["verified_tracks"]}
                               for r in res.releases],
        "unavailable_release": release if release and not chosen else None,
        "observed_tracks": len(album.tracks),
        "declared_tracks": album.declared_tracks,
        "chosen": chosen.ref if chosen else None,
        "confirmed": bool(chosen and confirmed(chosen, picked)),
        "by_barcode": by_barcode,
        "barcode": barcode,
        "fields": fields,
        "differs": differs,
        "errors": errors,
        "sources": {"discogs": "ok" if token else "not_configured"},
        "asked": [ident.SOURCE_NAMES[s] for s in res.chosen_by_source],
    }


# ------------------------------------------------------------------ apply


def check_edit(tag: str, value: str, schema: Schema, precision: str, replace: bool = False, edition: bool = False) -> tuple[str, str]:
    """``(TAG, canonical value)`` of an edit, or an ``OverlayError`` (a tag outside the schema or that the sources
    cannot fill, a value the tag format refuses). ``replace`` (a row of the validate mode) is allowed for the
    compared tags only, in the schema."""
    up = tag.strip().upper()
    allowed = up in REPLACEABLE and in_schema(up, schema) if replace and not edition else offers(up, schema)
    if not allowed:
        raise OverlayError(Msg("online_fill.tag_invalid", tag=tag))
    v = tag_formats.canonical(up, value, precision)
    if v is None:
        raise OverlayError(Msg("online_fill.value_invalid", tag=up, value=value))
    return up, v
