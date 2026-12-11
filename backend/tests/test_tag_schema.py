"""The tag schema (DESIGN 18.16): required / recommended tags drive the Common whitelist and required check."""

from __future__ import annotations

import json

import sqlalchemy as sa
from alembic import command
from sqlmodel import Session, select
from test_cleanup import open_ws

from flacflow.core import providers, tag_schema
from flacflow.core.rules import get_rule_type
from flacflow.core.rules.base import AlbumContext, TrackState
from flacflow.db.models import AppSetting, Rule
from flacflow.db.session import alembic_config, make_engine, run_migrations


def ctx(tags: dict[str, list[str]]) -> AlbumContext:
    t = TrackState(1, "01.flac", "A/01.flac", "A", None, None, tags, [])
    return AlbumContext(1, "A", "A", None, [t])


def run(rule_type: str, params: dict, tags: dict[str, list[str]]):
    rt = get_rule_type(rule_type)
    assert rt is not None
    return rt.run(ctx(tags), rt.params_model(**params))


# ------------------------------------------------------------------ the schema itself


def test_default_schema_and_normalisation():
    d = tag_schema.default_schema()
    assert "TITLE" in d["required"] and d["recommended"] == ["GENRE", "ORIGINALDATE", "LABEL"]
    n = tag_schema.normalize(["title", "ARTIST", "title"], ["genre", "Title", "label"])
    assert n == {"required": ["TITLE", "ARTIST"], "recommended": ["GENRE", "LABEL"]}  # required wins, no duplicates


def test_validate_schema_rejects_bad_input():
    import pytest

    from flacflow.i18n import LocalizedValueError

    for bad in ("x", {"required": "TITLE"}, {"required": [1]}, {"required": ["BAD=TAG"]}):
        with pytest.raises(LocalizedValueError):
            tag_schema.validate_schema(bad)
    assert tag_schema.validate_schema({"required": ["title"]}) == {"required": ["TITLE"], "recommended": []}


def test_whitelist_tags_add_the_managed_ones_once():
    wl = tag_schema.whitelist_tags({"required": ["TITLE"], "recommended": ["GENRE", "LYRICS"]})
    assert wl[:3] == ["TITLE", "GENRE", "LYRICS"]
    assert wl.count("LYRICS") == 1 and "TITLE_INTL" in wl and "COMPILATION" in wl


# ------------------------------------------------------------------ the rules follow it


def test_resolve_params_only_for_rules_that_follow_the_schema():
    schema = {"required": ["TITLE"], "recommended": ["GENRE"]}
    own = {"tags": ["X"], "from_schema": False}
    assert tag_schema.resolve_params("tag_whitelist", own, schema) is own
    wl = tag_schema.resolve_params("tag_whitelist", {"tags": ["X"], "from_schema": True}, schema)
    assert "X" not in wl["tags"] and "GENRE" in wl["tags"] and "TITLE" in wl["tags"]
    cr = tag_schema.resolve_params("check_required", {"tags": [], "from_schema": True}, schema)
    assert cr["tags"] == ["TITLE"] and cr["recommended"] == ["GENRE"]


def test_whitelist_keeps_recommended_and_managed_and_drops_the_rest():
    schema = {"required": ["TITLE"], "recommended": ["GENRE"]}
    params = tag_schema.resolve_params("tag_whitelist", {"from_schema": True}, schema)
    res = run("tag_whitelist", params, {"TITLE": ["t"], "GENRE": ["Pop"], "COMMENT": ["c"], "TITLE_INTL": ["T"], "LABEL": ["L"]})
    assert set(res.tracks[0].tags) == {"TITLE", "GENRE", "TITLE_INTL"}  # LABEL is not in this schema: removed


def test_check_required_reports_required_as_a_warning_and_recommended_as_a_note():
    schema = {"required": ["TITLE", "ARTIST"], "recommended": ["GENRE"]}
    params = tag_schema.resolve_params("check_required", {"from_schema": True}, schema)
    res = run("check_required", params, {"TITLE": ["t"]})
    by_code = {(w.rule, w.message["code"], w.severity) for w in res.warnings}
    assert ("check_required", "rule.tag_missing", "warning") in by_code
    assert ("check_recommended", "rule.tag_recommended_missing", "info") in by_code
    assert len(res.warnings) == 2


# ------------------------------------------------------------------ the migration and the settings


def test_migration_0029_builds_the_schema_from_the_common_rules(tmp_path):
    engine = make_engine(tmp_path / "old.db")
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0028")
        for typ, params in (
            ("check_required", {"tags": ["TITLE", "artist"]}),
            ("tag_whitelist", {"tags": ["TITLE", "ARTIST", "GENRE", "ISRC", "LYRICS"]}),
        ):
            conn.execute(
                sa.text("INSERT INTO rule (provider_id, pipeline, position, type, enabled, params) VALUES (NULL, 'common', 0, :t, 1, :p)"),
                {"t": typ, "p": json.dumps(params)},
            )
    run_migrations(engine)
    with Session(engine) as s:
        schema = s.get(AppSetting, "tag_schema").value  # type: ignore[union-attr]
        rules = {r.type: r.params for r in s.exec(select(Rule)).all()}
    assert schema["required"] == ["TITLE", "ARTIST"]
    assert schema["recommended"][:3] == ["GENRE", "ORIGINALDATE", "LABEL"] and "ISRC" in schema["recommended"]
    assert "LYRICS" not in schema["recommended"]  # managed: protected anyway
    assert rules["tag_whitelist"]["from_schema"] is True and rules["check_required"]["from_schema"] is True
    # the downgrade switches the rules back to their own lists
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0028")
    with Session(engine) as s:
        assert all("from_schema" not in r.params for r in s.exec(select(Rule)).all())


def test_seeded_common_rules_follow_the_schema(client):
    with Session(client.app.state.engine) as s:
        book = providers.load_book(s)
    by_type = {r.type: r.params for r in book.common}
    assert by_type["tag_whitelist"]["from_schema"] is True and "GENRE" in by_type["tag_whitelist"]["tags"]
    assert by_type["check_required"]["tags"][:1] == ["ALBUM"] and "GENRE" in by_type["check_required"]["recommended"]


def test_general_settings_api_round_trip_and_validation(client):
    g = client.get("/api/settings/general").json()
    assert g["tag_schema"] == g["default_tag_schema"] and "TITLE_INTL" in g["managed_tags"]
    ok = client.put("/api/settings/general", json={"tag_schema": {"required": ["title"], "recommended": ["genre", "isrc"]}})
    assert ok.status_code == 200
    assert client.get("/api/settings/general").json()["tag_schema"] == {"required": ["TITLE"], "recommended": ["GENRE", "ISRC"]}
    assert client.put("/api/settings/general", json={"tag_schema": {"required": ["BAD=NAME"]}}).status_code == 400
    # exported and imported again
    doc = client.get("/api/settings/file").json()
    assert doc["general"]["tag_schema"] == {"required": ["TITLE"], "recommended": ["GENRE", "ISRC"]}
    client.put("/api/settings/general", json={"tag_schema": {"required": ["ALBUM"], "recommended": []}})
    assert client.post("/api/settings/file/import", json={"document": doc, "mode": "replace"}).status_code == 200
    assert client.get("/api/settings/general").json()["tag_schema"]["required"] == ["TITLE"]


def test_recommended_missing_is_a_note_finding_with_a_focus_action(client, library):
    open_ws(client)
    (a, *_) = client.get("/api/albums").json()
    notes = [f for f in a["findings"] if f["key"].startswith("tag_recommended:")]
    assert {f["key"] for f in notes} >= {"tag_recommended:GENRE", "tag_recommended:LABEL"}
    assert all(f["tier"] == "note" and f["action"]["type"] == "focus" for f in notes)
