"""Providers + pipelines in the DB: seeding, loading, suggestion (DESIGN 4.1/4.4)."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from ..db.models import Provider, Rule
from . import tags as T
from .rules import AlbumContext, get_rule_type
from .rules.pipeline import RuleSpec
from .rules.tag_from_path import Params as FromPathParams
from .rules.tag_from_path import match_track

COMMON = "common"

TITLE_SUFFIXES = [
    " (192kHz24bit)",
    " (Live1999)",
    " (Album Version (With Interlude))",
    " (Album Version (Explicit))",
    " (Explicit Album Version)",
    " (Clean Album Version)",
    " (Album Version)",
]
REQUIRED_TAGS = [
    "ALBUM",
    "ALBUMARTIST",
    "ARTIST",
    "DATE",
    "DISCNUMBER",
    "DISCTOTAL",
    "TITLE",
    "TRACKNUMBER",
    "TRACKTOTAL",
]

EMPTY_HINTS: dict[str, str] = {"path_regex": "", "tag_key": "", "tag_regex": ""}


def _from_path(pattern: str) -> dict[str, Any]:
    return {"type": "tag_from_path", "params": {"pattern": pattern, "source": "filename", "mode": "only_if_empty"}}


SEED_PROVIDERS: list[dict[str, Any]] = [
    {"name": "OTOTOY", "rules": [_from_path(r"^(?P<disc>\d+)_(?P<track>\d+)_(?P<title>.+)$")]},
    {
        "name": "Bandcamp",
        "hints": {"path_regex": "", "tag_key": "COMMENT", "tag_regex": "bandcamp"},
        "rules": [_from_path(r"^.+? - .+? - (?P<track>\d+) (?P<title>.+)$")],
    },
    {"name": "HDtracks", "rules": [_from_path(r"^(?P<track>\d+) - (?P<title>.+)$")]},
    {"name": "Qobuz", "rules": []},
]
SEED_COMMON: list[dict[str, Any]] = [
    {"type": "normalize_unicode", "params": {"tags": [], "fullwidth": False, "spaces": True, "keys": False}},
    {"type": "normalize_keys", "params": {}},
    {"type": "split_total", "params": {"track": True, "disc": True}},
    {"type": "strip_patterns", "params": {"patterns": TITLE_SUFFIXES, "tags": ["TITLE"]}},
    {"type": "tag_whitelist", "params": {"tags": REQUIRED_TAGS}},
    {"type": "compute_totals", "params": {}},
    {
        "type": "check_consistency",
        "params": {
            "tags": ["ALBUM", "ALBUMARTIST", "DATE", "DISCTOTAL", "GENRE", "LABEL", "COMPILATION"],
            "missing_is_difference": ["ALBUM", "ALBUMARTIST", "DATE"],
        },
    },
    {"type": "check_required", "params": {"tags": REQUIRED_TAGS}},
]


def seed_providers(engine: Engine) -> bool:
    """Create the initial providers and Common pipeline when none exist. Returns True if seeded."""
    with Session(engine) as s:
        if s.exec(select(Provider)).first() is not None or s.exec(select(Rule)).first() is not None:
            return False
        for pos, p in enumerate(SEED_PROVIDERS):
            prov = Provider(
                name=p["name"], use_common=True, hints={**EMPTY_HINTS, **p.get("hints", {})}, position=pos
            )
            s.add(prov)
            s.flush()
            for rpos, r in enumerate(p["rules"]):
                s.add(Rule(provider_id=prov.id, pipeline="provider", position=rpos, type=r["type"], params=r["params"]))
        for rpos, r in enumerate(SEED_COMMON):
            s.add(Rule(provider_id=None, pipeline=COMMON, position=rpos, type=r["type"], params=r["params"]))
        s.commit()
    return True


# ------------------------------------------------------------------ loading


def spec_of(rule: Rule) -> RuleSpec:
    return RuleSpec(rule.type, dict(rule.params), rule.enabled, rule.id)


def common_rules(session: Session) -> list[Rule]:
    return list(
        session.exec(
            select(Rule).where(Rule.pipeline == COMMON).order_by(col(Rule.position), col(Rule.id))
        ).all()
    )


def provider_rules(session: Session, provider_id: int) -> list[Rule]:
    return list(
        session.exec(
            select(Rule)
            .where(Rule.provider_id == provider_id)
            .order_by(col(Rule.position), col(Rule.id))
        ).all()
    )


@dataclass
class PipelineBook:
    """All providers + rules loaded once (cheap enough for per-request use)."""

    providers: dict[int, Provider]
    rules: dict[int, list[RuleSpec]]
    common: list[RuleSpec]

    def pipeline_for(self, provider_id: int | None) -> list[RuleSpec]:
        prov = self.providers.get(provider_id) if provider_id is not None else None
        out = list(self.rules.get(prov.id, [])) if prov and prov.id is not None else []
        if prov is None or prov.use_common:
            out += self.common
        return out


def load_book(session: Session) -> PipelineBook:
    providers = {
        p.id: p
        for p in session.exec(select(Provider).order_by(col(Provider.position), col(Provider.id))).all()
        if p.id is not None
    }
    by_provider: dict[int, list[RuleSpec]] = defaultdict(list)
    common: list[RuleSpec] = []
    for r in session.exec(select(Rule).order_by(col(Rule.position), col(Rule.id))).all():
        if r.pipeline == COMMON:
            common.append(spec_of(r))
        elif r.provider_id is not None:
            by_provider[r.provider_id].append(spec_of(r))
    return PipelineBook(providers, dict(by_provider), common)


# ------------------------------------------------------------------ suggestion (DESIGN 4.4)

HINT_WEIGHT = 0.25


def _matches(rx: str, text: str) -> bool:
    try:
        return re.search(rx, text, re.IGNORECASE) is not None
    except re.error:
        return False


def provider_score(ctx: AlbumContext, provider: Provider, rules: list[RuleSpec]) -> float:
    """Best fraction of album files matching one of the provider's tag_from_path rules, plus
    ``HINT_WEIGHT`` for each hint that matches (folder path / a tag value)."""
    best = 0.0
    n = len(ctx.tracks)
    for spec in rules:
        if spec.type != "tag_from_path" or not spec.enabled or n == 0:
            continue
        rt = get_rule_type("tag_from_path")
        assert rt is not None
        try:
            params = FromPathParams(**spec.params)
        except Exception:  # noqa: BLE001 - invalid rule simply scores 0
            continue
        hits = sum(1 for t in ctx.tracks if match_track(params, t) is not None)
        best = max(best, hits / n)
    hints = provider.hints or {}
    score = best
    if hints.get("path_regex") and _matches(hints["path_regex"], ctx.folder_rel):
        score += HINT_WEIGHT
    if hints.get("tag_regex"):
        key = hints.get("tag_key") or ""
        for t in ctx.tracks:
            values = (
                T.get_values(t.tags, key) if key else [v for vs in t.tags.values() for v in vs]
            )
            if any(_matches(hints["tag_regex"], v) for v in values):
                score += HINT_WEIGHT
                break
    return round(score, 4)


def suggest(ctx: AlbumContext, book: PipelineBook) -> tuple[int | None, float]:
    """(provider_id, score) of the best provider if score > 0 and there is no tie, else (None, 0)."""
    scored = [(provider_score(ctx, p, book.rules.get(pid, [])), pid) for pid, p in book.providers.items()]
    scored = [x for x in scored if x[0] > 0]
    if not scored:
        return None, 0.0
    scored.sort(reverse=True)
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        return None, 0.0
    return scored[0][1], scored[0][0]
