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
    # required wins, no duplicates; no album list: the default album tags the schema keeps (COMPILATION is managed)
    assert n == {"required": ["TITLE", "ARTIST"], "recommended": ["GENRE", "LABEL"], "album": ["GENRE", "LABEL", "COMPILATION"], "keep": []}
    assert d["album"] == ["ALBUM", "ALBUMARTIST", "DATE", "GENRE", "ORIGINALDATE", "DISCTOTAL", "LABEL", "COMPILATION"]


def test_album_tags_are_ordered_deduplicated_and_never_stripped():
    n = tag_schema.normalize(["TITLE"], ["GENRE"], ["mood", "genre", "MOOD", "TITLE", "COMPILATION", ""])
    assert n["album"] == ["MOOD", "GENRE", "TITLE", "COMPILATION"]
    assert n["recommended"] == ["GENRE", "MOOD"]  # MOOD joins recommended; TITLE is required, COMPILATION managed
    assert tag_schema.validate_schema({"required": [], "recommended": [], "album": ["x"]})["recommended"] == ["X"]
    assert tag_schema.validate_schema({"required": [], "recommended": [], "album": []})["album"] == []


def test_validate_schema_rejects_bad_input():
    import pytest

    from flacflow.i18n import LocalizedValueError

    for bad in ("x", {"required": "TITLE"}, {"required": [1]}, {"required": ["BAD=TAG"]}):
        with pytest.raises(LocalizedValueError):
            tag_schema.validate_schema(bad)
    assert tag_schema.validate_schema({"required": ["title"]}) == {
        "required": ["TITLE"], "recommended": [], "album": ["COMPILATION"], "keep": [],
    }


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
    cc = tag_schema.resolve_params("check_consistency", {"tags": ["X"], "from_schema": True, "missing_is_difference": ["A"]}, {**schema, "album": ["GENRE", "MOOD"]})
    assert cc["tags"] == ["GENRE", "MOOD"] and cc["missing_is_difference"] == ["A"]
    own_cc = {"tags": ["X"], "from_schema": False}
    assert tag_schema.resolve_params("check_consistency", own_cc, {**schema, "album": ["GENRE"]}) is own_cc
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
    # no album list in the body (an older client): the album fields it still keeps stay
    expected = {"required": ["TITLE"], "recommended": ["GENRE", "ISRC"], "album": ["GENRE", "COMPILATION"],
                "keep": [k for k in g["tag_schema"]["keep"] if k != "ISRC"]}
    assert client.get("/api/settings/general").json()["tag_schema"] == expected
    assert client.put("/api/settings/general", json={"tag_schema": {"required": ["BAD=NAME"]}}).status_code == 400
    # exported and imported again
    doc = client.get("/api/settings/file").json()
    assert doc["general"]["tag_schema"] == expected and doc["general"]["album_fields"] == expected["album"]
    client.put("/api/settings/general", json={"tag_schema": {"required": ["ALBUM"], "recommended": []}})
    assert client.post("/api/settings/file/import", json={"document": doc, "mode": "replace"}).status_code == 200
    assert client.get("/api/settings/general").json()["tag_schema"]["required"] == ["TITLE"]


def test_album_fields_are_a_view_of_the_schema_album_list(client):
    put = client.put("/api/settings/general", json={"album_fields": ["mood", "DATE"]})
    g = put.json()
    assert g["album_fields"] == ["MOOD", "DATE"] == g["tag_schema"]["album"]
    assert "MOOD" in g["tag_schema"]["recommended"]  # never stripped by the whitelist
    assert g["default_tag_schema"]["album"] == g["default_album_fields"]
    # the new way: the schema's own list
    schema = {**g["tag_schema"], "album": ["LABEL", "ALBUM"]}
    g = client.put("/api/settings/general", json={"tag_schema": schema}).json()
    assert g["album_fields"] == ["LABEL", "ALBUM"]
    # an older settings document: album_fields without the schema's album list
    doc = client.get("/api/settings/file").json()
    del doc["general"]["tag_schema"]["album"]
    doc["general"]["album_fields"] = ["GENRE", "ISRC"]
    assert client.post("/api/settings/file/import", json={"document": doc, "mode": "replace"}).status_code == 200
    g = client.get("/api/settings/general").json()
    assert g["album_fields"] == ["GENRE", "ISRC"] and "ISRC" in g["tag_schema"]["recommended"]


def test_the_common_consistency_rule_follows_the_schema(client):
    client.put("/api/settings/general", json={"album_fields": ["MOOD", "GENRE"]})
    with Session(client.app.state.engine) as s:
        book = providers.load_book(s)
        schema = tag_schema.get_schema(s)
    rule = next(r for r in book.common if r.type == "check_consistency")
    assert rule.params["from_schema"] is True
    assert providers.resolve_params("check_consistency", rule.params, "full", schema)["tags"] == ["MOOD", "GENRE"]
    assert "ORIGINALDATE" in tag_schema.default_schema()["album"]


def test_migration_0031_builds_the_album_list_from_the_album_fields(tmp_path):
    engine = make_engine(tmp_path / "old.db")
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0030")
        conn.execute(sa.text("DELETE FROM appsetting WHERE key IN ('tag_schema', 'album_fields')"))
        conn.execute(sa.text("INSERT INTO appsetting (key, value) VALUES ('tag_schema', :v)"), {"v": json.dumps({"required": ["TITLE"], "recommended": ["GENRE"]})})
        conn.execute(sa.text("INSERT INTO appsetting (key, value) VALUES ('album_fields', :v)"), {"v": json.dumps(["mood", "GENRE", "COMPILATION"])})
        conn.execute(sa.text("INSERT INTO provider (name, use_common, hints, auto, position) VALUES ('P', 1, '{}', '{}', 99)"))
        pid = conn.execute(sa.text("SELECT id FROM provider WHERE name = 'P'")).scalar()
        for pipeline, prov in (("common", None), ("provider", pid)):
            conn.execute(
                sa.text("INSERT INTO rule (provider_id, pipeline, position, type, enabled, params) VALUES (:pv, :pl, 0, 'check_consistency', 1, :p)"),
                {"pv": prov, "pl": pipeline, "p": json.dumps({"tags": ["ALBUM"]})},
            )
    run_migrations(engine)
    with Session(engine) as s:
        schema = s.get(AppSetting, "tag_schema").value  # type: ignore[union-attr]
        rules = {r.pipeline: r.params for r in s.exec(select(Rule).where(Rule.type == "check_consistency")).all()}
    assert schema == {"required": ["TITLE"], "recommended": ["GENRE", "MOOD"], "album": ["MOOD", "GENRE", "COMPILATION"]}
    assert rules["common"]["from_schema"] is True and "from_schema" not in rules["provider"]
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0030")
    with Session(engine) as s:
        assert all("from_schema" not in r.params for r in s.exec(select(Rule).where(Rule.type == "check_consistency")).all())


def test_recommended_missing_is_a_note_finding_with_a_focus_action(client, library):
    open_ws(client)
    (a, *_) = client.get("/api/albums").json()
    notes = [f for f in a["findings"] if f["key"].startswith("tag_recommended:")]
    assert {f["key"] for f in notes} >= {"tag_recommended:GENRE", "tag_recommended:LABEL"}
    assert all(f["tier"] == "note" and f["action"]["type"] == "focus" for f in notes)


# ------------------------------------------------------------------ the "keep" level


def test_keep_tags_survive_the_whitelist_but_are_never_reported_missing():
    schema = tag_schema.normalize(["TITLE"], ["GENRE"], None, ["musicbrainz_albumid", "ISRC", "genre", "TITLE"])
    assert schema["keep"] == ["MUSICBRAINZ_ALBUMID", "ISRC"]  # the higher level wins: GENRE and TITLE are not listed
    wl = tag_schema.whitelist_tags(schema)
    assert "ISRC" in wl and "MUSICBRAINZ_ALBUMID" in wl and "GENRE" in wl and wl.count("ISRC") == 1
    params = tag_schema.resolve_params("tag_whitelist", {"from_schema": True}, schema)
    res = run("tag_whitelist", params, {"TITLE": ["t"], "ISRC": ["X"], "COMMENT": ["c"]})
    assert set(res.tracks[0].tags) == {"TITLE", "ISRC"}
    cr = tag_schema.resolve_params("check_required", {"from_schema": True}, schema)
    assert "ISRC" not in cr["tags"] and "ISRC" not in cr["recommended"]  # no note when it is missing
    res = run("check_required", cr, {"TITLE": ["t"], "GENRE": ["g"]})
    assert res.warnings == []


def test_keep_round_trip_validation_and_older_clients(client):
    body = {"required": ["TITLE"], "recommended": ["GENRE"], "keep": ["isrc", "comment"]}
    assert client.put("/api/settings/general", json={"tag_schema": body}).status_code == 200
    got = client.get("/api/settings/general").json()["tag_schema"]
    assert got["keep"] == ["ISRC", "COMMENT"]
    # an older client that sends no keep list does not wipe it
    assert client.put("/api/settings/general", json={"tag_schema": {"required": ["TITLE"], "recommended": ["GENRE"]}}).status_code == 200
    assert client.get("/api/settings/general").json()["tag_schema"]["keep"] == ["ISRC", "COMMENT"]
    # an explicit empty list does
    assert client.put("/api/settings/general", json={"tag_schema": {"required": ["TITLE"], "recommended": ["GENRE"], "keep": []}}).status_code == 200
    assert client.get("/api/settings/general").json()["tag_schema"]["keep"] == []
    assert client.put("/api/settings/general", json={"tag_schema": {"keep": ["BAD=NAME"]}}).status_code == 400
    assert client.put("/api/settings/general", json={"tag_schema": {"keep": "ISRC"}}).status_code == 400


def test_keep_does_not_change_coverage_or_findings(client, library):
    client.put("/api/settings/general", json={"tag_schema": {"required": ["TITLE"], "recommended": [], "keep": ["GENRE"]}})
    open_ws(client)
    (a, *_) = client.get("/api/albums").json()
    assert not any("GENRE" in f["key"] and f["key"].startswith("tag_") for f in a["findings"])
    cov = client.get("/api/tag-coverage").json()
    assert [r["tag"] for r in cov["tags"]] == ["TITLE"]  # keep tags are not part of the coverage


def test_publication_defaults_only_on_empty_database(tmp_path):
    engine = make_engine(tmp_path / "new.db")
    run_migrations(engine)
    with Session(engine) as session:
        schema = tag_schema.get_schema(session)
        assert {"CATNO", "BARCODE", "ISRC", "MUSICBRAINZ_ALBUMID", "QOBUZ_ALBUM_ID", "QOBUZ_TRACK_ID"} <= set(schema["keep"])
        assert not {"DESCRIPTION", "MASTERINGENGINEER", "QOBUZ_TRACK_LYRICS"} & set(schema["keep"])
        assert not set(schema["keep"]) & set(schema["recommended"] + schema["required"])
        schema["keep"] = []
        session.merge(AppSetting(key="tag_schema", value=schema))
        session.commit()
    run_migrations(engine)
    with Session(engine) as session:
        assert tag_schema.get_schema(session)["keep"] == []


def test_import_without_keep_respects_existing_publication_choices(client):
    doc = client.get("/api/settings/file").json()
    before = doc["general"]["tag_schema"].pop("keep")
    assert client.post("/api/settings/file/import", json={"document": doc, "mode": "replace"}).is_success
    assert client.get("/api/settings/general").json()["tag_schema"]["keep"] == before
