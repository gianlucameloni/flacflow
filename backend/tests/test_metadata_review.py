"""Cross-layer review regressions using real overlay, migrations, adapters and offline fixtures."""
from io import BytesIO

import pytest
import test_online_fill
from PIL import Image
from sqlmodel import Session, select
from test_intl_titles import _quiet_network, tags_of, use  # noqa: F401
from test_online_fill import MB_REF, by_tag, edit, english, mb_night

from flacflow.core import cover_search
from flacflow.db.models import AlbumRelease, Changeset, Track


@pytest.fixture
def night_album(client, library):
    test_online_fill.open_ws(client)
    return test_online_fill.album_id(client, "Night")


@pytest.fixture
def draft(client, night_album, monkeypatch):
    night = night_album
    ids = list(english(client, night).values())
    use(monkeypatch, mb_night())
    url = f"/api/albums/{night}"
    lookup = client.get(url + "/online-fill", params={"release": MB_REF}).json(raw=True)
    assert lookup["saved_release"] is None
    return url + "/metadata-review", {
        "revision": lookup["review_revision"], "save_identity": True, "release": MB_REF,
        "edits": [by_tag(lookup)["LABEL"]],
        "intl_edits": [{"tag": "TITLE", "track_ids": [ids[0]], "value": "A new name"}],
    }, ids


def reference(client):
    with Session(client.app.state.engine) as s:
        return s.exec(select(AlbumRelease.release)).first()


def test_identity_without_track_edits_replays_and_branches(client, draft):
    url, body, ids = draft
    body.update(edits=[], intl_edits=[])
    response = client.post(url + "/apply", json=body)
    assert response.status_code == 200, response.text
    assert reference(client) == MB_REF
    assert client.post(url + "/apply", json=body).json()["changeset"] == response.json()["changeset"]
    assert client.post("/api/workspace/undo").is_success and reference(client) is None
    assert client.post("/api/workspace/redo").is_success and reference(client) == MB_REF
    client.post("/api/workspace/undo")
    edit(client, ids[0], [{"op": "set", "key": "GENRE", "values": ["Rock"]}])
    assert client.post(url + "/apply", json=body).status_code == 409
    assert reference(client) is None


def test_atomic_artwork_names_and_tags(client, draft, monkeypatch):
    url, body, ids = draft
    buf = BytesIO()
    Image.new("RGB", (240, 240), "blue").save(buf, "PNG")
    calls = []

    def download(*args):
        calls.append(True)
        return buf.getvalue()

    body["cover"] = {"provider": "caa", "full_url": "https://coverartarchive.org/unused"}
    monkeypatch.setattr(cover_search, "download", download)
    preview = client.post(url + "/preview", json=body)
    assert preview.status_code == 200, preview.text
    assert {r["tag"] for r in preview.json()["rows"]} >= {"LABEL", "TITLE_INTL"}
    assert reference(client) is None and not calls
    with Session(client.app.state.engine) as s:
        before = s.get(Track, ids[0]).current_pictures
    applied = client.post(url + "/apply", json=body)
    assert applied.status_code == 200, applied.text
    assert reference(client) == MB_REF
    assert tags_of(client, ids[0])["TITLE_INTL"] == ["A new name"]
    assert all(tags_of(client, i)["LABEL"] == ["Moon Records"] for i in ids)
    with Session(client.app.state.engine) as s:
        assert s.get(Track, ids[0]).current_pictures != before
        assert s.exec(select(Changeset).order_by(Changeset.seq.desc())).first().review["edits"][0]["release"] == MB_REF
    assert client.post("/api/workspace/undo").is_success
    assert reference(client) is None and "LABEL" not in tags_of(client, ids[-1])
    with Session(client.app.state.engine) as s:
        assert s.get(Track, ids[0]).current_pictures == before
    assert client.post("/api/workspace/redo").is_success
    assert reference(client) == MB_REF and len(calls) == 1


def test_tampering_and_concurrent_edit_fail_closed(client, draft):
    url, body, ids = draft
    forged = dict(body, edits=[dict(body["edits"][0], value="From another edition")])
    assert client.post(url + "/apply", json=forged).status_code == 409
    edit(client, ids[-1], [{"op": "set", "key": "GENRE", "values": ["New"]}])
    assert client.post(url + "/apply", json=body).status_code == 409
    assert "LABEL" not in tags_of(client, ids[0]) and reference(client) is None


def test_merge_suspends_and_undo_restores_reference(client, draft, night_album):
    night = night_album
    url, body, _ = draft
    assert client.post(url + "/apply", json=body).is_success
    other = next(a["id"] for a in client.get("/api/albums").json() if a["id"] != night)
    assert client.post("/api/albums/merge", json={"album_ids": [other], "target_id": night}).is_success
    assert reference(client) is None
    assert client.post("/api/workspace/undo").is_success
    assert reference(client) == MB_REF


def test_same_value_keeps_both_editions_distinct(client, draft):
    url, body, _ = draft
    field = body["edits"][0]
    other = {**field, "release": "discogs:42"}
    client.app.state.review_offers.remember(body["revision"], {"release_candidates": [], "fields": [other]})
    assert client.post(url + "/preview", json={**body, "edits": [other]}).status_code == 409
    assert client.post(url + "/preview", json=body).is_success
    assert client.post(url + "/apply", json=body).is_success


def test_saved_draft_is_versioned_and_matrix_never_changes_history(client, draft):
    url, body, ids = draft
    context = url.replace("metadata-review", "normalization")
    base = client.get(context).json(raw=True)
    save = {
        "version": base["version"], "revision": base["review_revision"],
        "decisions": '{"format":1,"step":2,"reference":"none","credits":[],"choices":{},"visited":[]}',
    }
    assert client.put(context, json={**save, "decisions": '{"format":1,"step":9}'}).status_code == 422
    result = client.put(context, json=save)
    assert result.is_success, result.text
    version = result.json()["version"]
    assert client.put(context, json=save).status_code == 409
    assert client.get(context).json(raw=True)["draft"]["decisions"] == save["decisions"]
    body.update(draft_version=version, matrix=True, local_edits=[
        {"tag": "TITLE", "value": "Manual name", "source": "manual", "track_ids": [ids[-1]]},
    ])
    view = client.post(url + "/preview", json=body)
    assert view.is_success, view.text
    preview = view.json(raw=True)
    assert len(preview["tracks"]) == len(ids)
    assert preview["tracks"][-1]["after"]["TITLE"] == ["Manual name"]
    assert preview["before"] and len(preview["before"]) == len(preview["destinations"])
    assert "LABEL" not in tags_of(client, ids[0])
    assert reference(client) is None
    assert client.post(url + "/apply", json={**body, "draft_version": save["version"]}).status_code == 409
    assert client.post(url + "/apply", json=body).is_success
    assert client.get(context).json(raw=True)["draft"] is None
    assert tags_of(client, ids[-1])["TITLE"] == ["Manual name"]
    assert client.post("/api/workspace/undo").is_success
    assert tags_of(client, ids[-1])["TITLE"] == base["tags"][str(ids[-1])]["TITLE"]
    assert reference(client) is None


def test_manual_edits_are_constrained_by_album_and_schema(client, draft):
    url, body, ids = draft
    for tag, tid, source in [("FAKE", ids[0], "manual"), ("TITLE", -1, "manual"), ("TITLE", ids[0], "consensus")]:
        body["local_edits"] = [{"tag": tag, "value": "Override", "source": source, "track_ids": [tid]}]
        assert client.post(url + "/apply", json=body).status_code == (400 if tag == "FAKE" else 409)
        assert reference(client) is None


def test_profile_change_preserves_draft_but_requires_fresh_projection(client, draft):
    from flacflow.db.models import ExportProfile

    url, body, _ = draft
    context = url.replace("metadata-review", "normalization")
    base = client.get(context).json(raw=True)
    save = {
        "version": base["version"], "revision": base["review_revision"],
        "decisions": '{"format":1,"step":2,"reference":"none","credits":[],"choices":{},"visited":[]}',
    }
    assert client.put(context, json=save).is_success
    with Session(client.app.state.engine) as s:
        profile = s.exec(select(ExportProfile)).first()
        profile.name = "Renamed"
        s.add(profile)
        s.commit()
    after = client.get(context).json(raw=True)
    assert after["draft"]["decision_revision"] == after["decision_revision"] == base["decision_revision"]
    assert after["review_revision"] != base["review_revision"]
    assert client.post(url + "/preview", json=body).status_code == 409


def test_draft_migration_round_trip_on_populated_copy(tmp_path, client, night_album):
    import sqlite3

    from alembic import command
    from sqlalchemy import inspect, text

    from flacflow.db.session import alembic_config, make_engine

    path = tmp_path / "normalization.db"
    with client.app.state.engine.connect() as src, sqlite3.connect(path) as dst:
        src.connection.driver_connection.backup(dst)
    engine = make_engine(path)
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        query = text("SELECT album_id, current_tags FROM track ORDER BY id")
        before = conn.execute(query).all()
        assert before
        command.downgrade(cfg, "0046")
        assert "normalization_draft" not in {col["name"] for col in inspect(conn).get_columns("album")}
        command.upgrade(cfg, "head")
        assert conn.execute(query).all() == before
        assert conn.execute(text("SELECT normalization_draft FROM album WHERE id = :id"), {"id": night_album}).one() == (None,)


def test_draft_recovery_detects_changed_tracks_and_undo(client, draft):
    url, _, ids = draft
    context = url.replace("metadata-review", "normalization")
    base = client.get(context).json(raw=True)
    save = {
        "version": base["version"], "revision": base["review_revision"],
        "decisions": '{"format":1,"step":2,"reference":"none","credits":[],"choices":{},"visited":[]}',
    }
    assert client.put(context, json=save).is_success
    edit(client, ids[-1], [{"op": "set", "key": "GENRE", "values": ["New"]}])
    changed = client.get(context).json(raw=True)
    assert changed["changed_tracks"] == [ids[-1]]
    assert changed["decision_revision"] != changed["draft"]["decision_revision"]
    assert client.post("/api/workspace/undo").is_success
    restored = client.get(context).json(raw=True)
    assert restored["changed_tracks"] == []
    assert restored["decision_revision"] == restored["draft"]["decision_revision"]
