"""Album-wide optimistic concurrency for catalog lookups and review commits."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import OrderedDict
from typing import Any

from sqlmodel import Session, select

from ..db.models import Album, AlbumRelease, EncoderProfile, ExportProfile, Provider, Rule, Track
from ..i18n import fail
from . import general, overlay, tag_formats, tag_schema


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, default=str, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def track_versions(tracks: list[Track]) -> dict[str, str]:
    return {str(t.id): digest([t.duration, t.suggested_disc, overlay.track_digest(t)]) for t in tracks}


def decision_config(session: Session) -> list[Any]:
    config = [
        tag_schema.get_schema(session), tag_formats.get_date_precision(session),
        general.get_intl_preference(session), general.get_intl_format(session),
        general.itunes_metadata(session), general.itunes_covers(session),
        general.discogs_token(session)[1], general.fanart_key(session)[1],
    ]
    # Preserve the revision of existing drafts until the user changes the tolerance.
    percent = general.duration_percent(session)
    if percent != general.DEFAULT_DURATION_PERCENT:
        config.append({general.SETTING_DURATION_PERCENT: percent})
    if suffixes := general.edition_suffixes(session):
        config.append({general.SETTING_EDITION_SUFFIXES: suffixes})
    return config


def decision_revision(album: Album, saved: str | None, config: list[Any], versions: dict[str, str]) -> str:
    # Providers' rules run separately. Refresh the simulation on edits to them,
    # preserving decisions while still requiring new server-side catalog offers.
    return digest([album.workspace_id, album.id, album.provider_id, saved, config, versions])


def review_config(session: Session, config: list[Any]) -> list[Any]:
    return [*config, *[
        [row.model_dump() for row in session.exec(select(model).order_by(model.id))]
        for model in (Rule, Provider)
    ]]


def review_base(album: Album, saved: str | None, config: list[Any], tracks: list[Track]) -> str:
    return digest([
        album.workspace_id, album.id, album.provider_id, saved, config,
        [(t.id, t.duration, t.suggested_disc, overlay.track_digest(t)) for t in sorted(tracks, key=lambda row: row.id or 0)],
    ])


def snapshot(session: Session, album: Album, tracks: list[Track], *, draft: bool = False) -> dict[str, Any]:
    """Capture all decision inputs before leaving for the network, including adjacent tracks."""
    saved = session.exec(select(AlbumRelease.release).where(AlbumRelease.album_id == album.id)).first()
    config = decision_config(session)
    base = review_base(album, saved, review_config(session, config), tracks)
    profiles = [
        [row.model_dump() for row in session.exec(select(model).order_by(model.id))]
        for model in (ExportProfile, EncoderProfile)
    ]
    snapshot_data = {"review_revision": digest([base, profiles]), "saved_release": saved}
    if draft:
        snapshot_data["decision_revision"] = decision_revision(album, saved, config, track_versions(tracks))
        if album.normalization_draft and "fields" not in album.normalization_draft:
            snapshot_data["legacy_decision_revision"] = base
    return snapshot_data


def identities(album_id: int, before: str | None, after: str | None) -> dict[str, Any]:
    return {} if before == after else {str(album_id): {"before": before, "after": after}}


def offer_key(field: dict[str, Any], replace: bool) -> str:
    return digest([field["tag"], field["value"], sorted(field["track_ids"]), field.get("source"), replace])


def edition_offer_key(field: dict[str, Any], replace: bool) -> str:
    # Two editions may offer the same label for exactly the same tracks.
    return digest([offer_key(field, replace), field.get("release")])


class Offers:
    """Short-lived server-side facts. Never accept a catalog claim supplied only by the browser."""

    _EVIDENCE = (
        "market", "language", "script", "status", "track_ref", "track_date", "collection_date",
        "subject", "kind", "release",
    )

    @staticmethod
    def _intl_key(edit: dict[str, Any], anchor: str | None) -> str:
        # A track translation may come from a sibling release. Bind it to the
        # reviewed anchor as well as to its actual linguistic source.
        return digest([
            "intl", anchor, edit["tag"], sorted(edit["track_ids"]), edit.get("original"),
            edit["value"], edit.get("source"), edit.get("evidence"), edit.get("credit_separators"),
        ])

    def verify_intl(self, revision: str, edit: dict[str, Any], anchor: str | None) -> None:
        if edit.get("source") or edit.get("evidence"):
            self.verify(revision, self._intl_key(edit, anchor))

    @staticmethod
    def _variant_key(proposal: str, tag: str, tid: int, original: str, name: str, variant: str) -> str:
        return digest(["credit", proposal, tag, tid, original, name.strip(), variant.strip()])

    def verify_variant(
        self, revision: str, proposal: str, tag: str, tid: int, original: str, name: str, variant: str, anchor: str | None,
    ) -> dict[str, str]:
        encoded = self.verify(revision, self._variant_key(proposal, tag, tid, original, name, variant))
        if not encoded:
            raise fail(409, "edition.preview_changed")
        evidence = json.loads(encoded)
        if anchor and evidence["anchor"] != anchor:
            raise fail(409, "edition.preview_changed")
        return evidence

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: OrderedDict[tuple[str, str], tuple[float, str | None]] = OrderedDict()

    def remember(self, revision: str, result: dict[str, Any]) -> None:
        keys = {r["id"]: r["id"] for r in result["release_candidates"]}
        for credit in result.get("artist_credits", []):
            if credit.get("ambiguous"):
                continue
            for name, candidates in credit.get("suggestions", {}).items():
                for candidate in candidates:
                    evidence = {k: candidate[k] for k in (*self._EVIDENCE, "source", "confidence", "artist_ref")
                                if k in candidate}
                    evidence["anchor"] = result.get("chosen")
                    # Stable across export settings. The offers cache still verifies the full revision.
                    proposal = digest([name, candidate["value"], evidence])
                    candidate["proposal_id"] = proposal
                    for tid in credit["track_ids"]:
                        k = self._variant_key(proposal, credit["tag"], tid, credit["original"], name, candidate["value"])
                        keys[k] = json.dumps(evidence)
        for kind in ("fields", "differs"):
            for f in result.get(kind, []):
                if "value" in f and "track_ids" in f:
                    keys[edition_offer_key(f, kind == "differs")] = f.get("release")
                if "intl_tag" not in f or f.get("ambiguous"):
                    continue
                for candidate in f["candidates"]:
                    edit = {
                        "tag": f["tag"], "track_ids": f["track_ids"],
                        "original": f["current"] if f["tag"] in ("ARTIST", "ALBUMARTIST") else None,
                        "value": candidate["value"].strip(), "source": candidate["source"],
                        "evidence": {k: candidate[k] for k in self._EVIDENCE if k in candidate},
                    }
                    # A standalone language review can have no committed edition.
                    for anchor in {None, result.get("chosen")}:
                        keys[self._intl_key(edit, anchor)] = candidate.get("release")
        self._store(revision, keys)

    def remember_genres(self, revision: str, keys: list[str]) -> None:
        self._store(revision, dict.fromkeys(keys))

    def _store(self, revision: str, keys: dict[str, str | None]) -> None:
        with self._lock:
            for key, ref in keys.items():
                self._items[revision, key] = (time.monotonic(), ref)
                self._items.move_to_end((revision, key))
            while len(self._items) > 8192:
                self._items.popitem(last=False)

    def verify(self, revision: str, key: str) -> str | None:
        with self._lock:
            entry = self._items.get((revision, key))
        if entry is None or time.monotonic() - entry[0] > 3600:
            raise fail(409, "edition.preview_changed")
        return entry[1]
