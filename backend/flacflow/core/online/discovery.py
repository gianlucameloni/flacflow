"""Resolve commercial identifiers, then rank observations for the editorial review."""
from __future__ import annotations

from collections.abc import Callable
from urllib.parse import urlsplit

from .. import album_context, cover_search, markets, tag_formats
from . import edition, http, itunes
from . import identity as ident


def direct(
    album: ident.AlbumIn, ref: str, token: str, ua: str, enabled: bool, *, preview_language: bool = False,
    storefront: str = "",
) -> list[ident.Release]:
    source, _, rid = ref.partition(":")
    if source == "musicbrainz" and edition._MB_ID.fullmatch(rid):
        rec = edition.mb_detail(rid, ua)
        if rec.get("id") != rid:
            return []
        tracks = edition.mb_tracks(rec)
        record = {"track-count": len(tracks) or None, **rec}
        rel = ident._mb_release(album, record, None) or ident._mb_release(album, record, "low")
        if rel:
            rel.raw["detail"] = rec
            rel.tracklist = tracks
            return [rel]
    if source == "discogs" and token and edition._NUMERIC_ID.fullmatch(rid):
        return ident.discogs_editions(album, [{"id": rid}], token, ua, direct=True)
    if source == "itunes" and enabled and itunes.ID.fullmatch(rid):
        if storefront and not itunes.allows_store(album, storefront):
            return []
        for country in [storefront] if storefront else itunes.stores(album):
            if preview_language:
                # Match the language used by the edition tracklist preview.
                record, songs = itunes._collection(rid, ua, country, itunes.STORES.get(country))
            else:
                record, songs = itunes.regional_tracks(rid, ua, country)
            if record and (rel := itunes._release(album, record, country, direct=True)):
                rel.tracklist = songs
                return [rel]
    return []


def selected(
    album: ident.AlbumIn, ref: str | None, token: str, ua: str, enabled: bool, barcode: str | None = None,
    *, storefront: str = "",
) -> ident.IdentityResult:
    """Resolve just the chosen ID, including on failure or when the provider is disabled."""
    if not ref:
        return ident.IdentityResult(None, [], {}, [])
    source = ref.partition(":")[0]
    try:
        records = direct(album, ref, token, ua, enabled, preview_language=True, storefront=storefront)
        found = [r for r in records if r.ref == ref]
        for r in found:
            r.date_checked = ident.has_date(album)
            r.date_matches = ident.date_matches(album.date, r.date)
            if source == "discogs":
                r.tracklist = ident._discogs_tracks(r.raw["rec"])
            assess(album, r, barcode)
        chosen = next(iter(found), None)
        return ident.IdentityResult(chosen, found, {source: chosen}, [])
    except Exception as exc:
        error = {"source": source, "error": cover_search.provider_error(exc)}
        return ident.IdentityResult(None, [], {source: None}, [error])


def targeted(album: ident.AlbumIn, ua: str) -> list[ident.Release]:
    """Bound the discovery cost to one label/catalogue or group query and one recording."""
    found = []
    ids = album.identifiers
    if "CATALOGNUMBER" in ids and "LABEL" in ids:
        term = f'catno:"{ident._lucene(ids["CATALOGNUMBER"])}" AND label:"{ident._lucene(ids["LABEL"])}"'
    elif "MUSICBRAINZ_RELEASEGROUPID" in ids:
        term = "rgid:" + ids["MUSICBRAINZ_RELEASEGROUPID"]
    else:
        term = ""
    codes = markets.order(album.markets, "musicbrainz")

    def shortlist(hits: list[dict]) -> list[dict]:
        valid = [hit for hit in hits if isinstance(hit, dict) and markets.allowed(album.markets, "musicbrainz", hit.get("country"))]
        return sorted(valid, key=lambda hit: markets.rank(codes, hit.get("country")))[:5]

    if term:
        if markets.strict(album.markets, "musicbrainz"):
            term = markets.query(term, codes)
        query = http._q(query=term, limit=25 if codes else 5, fmt="json")
        result = http._mb_json(f"{http.MUSICBRAINZ_URL}/release?{query}", ua)
        for hit in shortlist(result.get("releases", [])):
            if r := ident._mb_release(album, hit, None) or ident._mb_release(album, hit, "low"):
                found.append(r)
    anchor = next((t for t in album.tracks if t.isrc or t.recording_id), None)
    if not anchor:
        return found
    term = f"rid:{anchor.recording_id}" if anchor.recording_id else f"isrc:{anchor.isrc}"
    query = http._q(query=term, fmt="json", limit=3)
    result = http._mb_json(f"{http.MUSICBRAINZ_URL}/recording?{query}", ua)
    for recording in result.get("recordings", []):
        if not isinstance(recording, dict) or (
            recording.get("id") != anchor.recording_id if anchor.recording_id
            else anchor.isrc not in (recording.get("isrcs") or [])
        ):
            continue
        for hit in shortlist(recording.get("releases") or []):
            if r := ident._mb_release(album, hit, "low"):
                r.info["recording_match"] = anchor.id
                found.append(r)
    return found


def discover(
    album: ident.AlbumIn, barcode: str | None, release: str | None, query: str | None,
    token: str, ua: str, *, enabled: bool,
) -> tuple[ident.IdentityResult, bool]:
    candidates: dict[str, ident.Release] = {}
    errors = []
    barcode_hits = set()
    asked: dict[str, ident.Release | None] = {}

    def add(source: str, fn: Callable[[], list[ident.Release]], *, code: bool = False) -> None:
        asked[source] = None
        try:
            for r in fn():
                previous = candidates.setdefault(r.ref, r)
                if code:
                    barcode_hits.add(r.ref)
                if "recording_match" in r.info:
                    previous.info["recording_match"] = r.info["recording_match"]
        except Exception as exc:
            errors.append({"source": source, "error": cover_search.provider_error(exc)})

    manual = ident.filters(query)
    identifier = manual.get("id", "")
    if edition._MB_ID.fullmatch(identifier):
        identifier = "musicbrainz:" + identifier.lower()
    product = album_context.product_ref(identifier)
    store = manual.get("store", "").upper()
    if product and product.startswith("itunes:"):
        region = urlsplit(identifier).path.split("/")[1]
        if len(region) == 2:
            store = region.upper()
    refs = [release, product or identifier]
    if not query:
        refs.append(album.identifiers.get("product"))
        if mid := album.identifiers.get("MUSICBRAINZ_ALBUMID"):
            refs.append("musicbrainz:" + mid)
    for ref in dict.fromkeys(refs):
        if ref and ref.startswith(("musicbrainz:", "discogs:", "itunes:")):
            source = ref.partition(":")[0]
            if (source == "discogs" and not token) or (source == "itunes" and not enabled):
                continue
            region = store if source == "itunes" and ref == refs[1] else ""
            add(source, lambda ref=ref, region=region: direct(album, ref, token, ua, enabled, storefront=region))

    if barcode and not query:
        add("musicbrainz", lambda: ident.mb_barcode_releases(album, barcode, ua), code=True)
        if enabled:
            add("itunes", lambda: itunes.barcode_releases(album, barcode, ua), code=True)

    if not query and (album.identifiers or any(t.isrc or t.recording_id for t in album.tracks)):
        add("musicbrainz", lambda: targeted(album, ua))
    sources = tuple(s for s in ident.SOURCES if s != "discogs" or token)
    result = ident.find_release(
        album, sources, release, query, token=token, ua=ua,
        itunes=enabled and (not manual or bool(manual.get("artist") or manual.get("album"))),
        extra_artist_names=album.aliases,
    )
    asked.update(result.chosen_by_source)
    for r in result.releases:
        if store and r.source == "itunes" and r.ref == refs[1] and r.info.get("store") != store:
            continue
        existing = candidates.setdefault(r.ref, r)
        if existing.info.get("recording_match") and existing is not r:
            r.info["recording_match"] = existing.info["recording_match"]
            candidates[r.ref] = r
    found = [r for r in candidates.values()
             if markets.allowed(album.markets, r.source, r.info.get("store") or r.info.get("country"))]
    if album.markets:
        def priority(r: ident.Release) -> int:
            codes = markets.order(album.markets, r.source)
            return markets.rank(codes, r.info.get("store") or r.info.get("country"))

        # Preferences apply within each source. Preserve the relative provider order.
        for source in ident.SOURCE_NAMES:
            if not markets.order(album.markets, source):
                continue
            positions = [i for i, r in enumerate(found) if r.source == source]
            ordered = sorted((found[i] for i in positions), key=lambda r: (
                r.ref not in refs and r.ref not in barcode_hits, priority(r),
            ))
            for i, r in zip(positions, ordered, strict=True):
                found[i] = r
    result.errors.extend(e for e in errors if not any(prev["source"] == e["source"] for prev in result.errors))
    for r in found:
        r.date_checked = ident.has_date(album)
        r.date_matches = ident.date_matches(album.date, r.date)
        if r.source == "discogs":
            r.tracklist = ident._discogs_tracks(r.raw["rec"])
        r.info["barcode_hit"] = r.ref in barcode_hits
    # The detail used to propose tags also supplies durations. Bound comparisons per source.
    for source in ("musicbrainz", "itunes"):
        group = [r for r in found if r.source == source]
        group.sort(key=lambda r: (r.ref != release, r.tracks != len(album.tracks), r.confidence != "full"))
        for r in group[:3]:
            try:
                if source == "musicbrainz":
                    if not r.raw.get("detail") and edition._MB_ID.fullmatch(r.id):
                        detail = edition.mb_detail(r.id, ua)
                        r.raw["detail"] = detail
                        r.tracklist = edition.mb_tracks(detail)
                elif r.tracklist is None:
                    r.tracklist = itunes.album_tracks(album, r.id, ua, r.info.get("store", ""))
            except Exception as exc:
                if not any(e["source"] == source for e in result.errors):
                    result.errors.append({"source": source, "error": cover_search.provider_error(exc)})
    for r in found:
        assess(album, r, barcode)
    full = [r for r in found if r.confidence == "full"]
    if len(full) > 1:
        for r in full:
            r.info["reasons"].append("ambiguous_edition")
            r.confidence = "low"
    found.sort(key=lambda r: (r.ref != release, r.confidence != "full", r.tracks != len(album.tracks),
                              -r.info["verified_tracks"], not r.info["barcode_hit"], not r.date_matches))
    asked = {src: next((r for r in found if r.source == src), None)
             for src in ident.SOURCE_NAMES if src in asked}
    chosen = next((r for r in found if r.ref == release), None) if release else next(iter(found), None)
    return ident.IdentityResult(chosen, found, asked, result.errors), bool(chosen and chosen.ref in barcode_hits)


def assess(album: ident.AlbumIn, rel: ident.Release, barcode: str | None) -> None:
    rows = ident.align_tracks(album.tracks, rel.tracklist or [], album.duration_percent)
    reasons = []
    verified = sum(row["verified"] for row in rows)
    aligned = sum(row["reason"] in ("position", "unique_duration", "corroborated") for row in rows)
    if rel.info.get("recording_match"):
        reasons.append("recording_match")
    detail = rel.raw.get("detail", {})
    if detail.get("date") and rel.date and not ident.date_matches(rel.date, detail["date"]):
        reasons.append("date_conflict")
    if barcode and (detail.get("barcode") or rel.info.get("barcode")):
        code = tag_formats.canonical("BARCODE", detail.get("barcode") or rel.info["barcode"])
        if code:
            reasons.append("barcode_match" if code.zfill(13) == barcode.zfill(13) else "barcode_conflict")
    if rel.date_checked and rel.date:
        reasons.append("date_match" if rel.date_matches else "date_conflict")
    if album.declared_tracks and album.declared_tracks != len(album.tracks):
        reasons.append("partial_album")
    if album.declared_discs and album.declared_discs != len({t.disc for t in album.tracks}):
        reasons.append("partial_album")
    if rel.tracks and rel.tracks != len(album.tracks):
        reasons.append("count_conflict")
    if album.conflicts:
        reasons.append("local_conflict")
    if rel.tracklist:
        reasons.extend(row["reason"] for row in rows if row["reason"].endswith("_conflict"))
        if aligned != len(album.tracks) or len(rel.tracklist) != len(album.tracks):
            reasons.append("partial_alignment")
        elif verified == len(album.tracks):
            reasons.append("verified_tracklist")
    if rel.source == "musicbrainz" and album.identifiers.get("MUSICBRAINZ_ALBUMID", rel.id) != rel.id:
        reasons.append("identifier_conflict")
    if album.identifiers.get("product", rel.ref) != rel.ref:
        reasons.append("identifier_conflict")
    if album.identifiers.get("MUSICBRAINZ_ALBUMID") and rel.source != "musicbrainz":
        reasons.append("identifier_conflict")
    if rel.info.get("barcode_hit") and "barcode_match" not in reasons:
        reasons.append("barcode_unverified")
    for key, info in (("CATALOGNUMBER", "catno"), ("LABEL", "label")):
        if key in album.identifiers and rel.info.get(info) and ident._loose(album.identifiers[key]) != ident._loose(rel.info[info]):
            reasons.append("editorial_conflict")
    title = ident.identity_matches(album, rel.title, "", False)
    if title:
        reasons.append("title_match")
    if any(ident._loose(rel.artist) == ident._loose(n) for n in [*album.artist_names(), *album.aliases]):
        reasons.append("artist_match")
    elif album.artist_names() and ident._loose(rel.artist) not in {"", "various", "variousartists"}:
        reasons.append("artist_conflict")
    if not title and "verified_tracklist" not in reasons:
        reasons.append("title_unverified")
    if any(x.endswith("_conflict") or x in {"partial_album", "partial_alignment"} for x in reasons) or not title:
        rel.confidence = "low"
    if rel.info.get("barcode_hit") and ("barcode_match" not in reasons or not title):
        rel.confidence = "low"
    rel.info.update(reasons=list(dict.fromkeys(reasons)), verified_tracks=verified, aligned_tracks=aligned)
