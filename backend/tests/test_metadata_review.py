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


@pytest.mark.parametrize(("original", "spelling"), [
    ("pure circle", "Pure Circle"), ("tree,stone", "Tree, Stone"), ("RiverSong", "River Song"),
])
def test_explicit_title_spelling_from_guided_preview_to_file(client, draft, night_album, settings, monkeypatch, original, spelling):
    from test_export import plan, run_export
    from test_export_opus_aac_playlists import put_profile
    from test_intl_titles import STD, flac_of

    from flacflow.core import intl_titles as it

    url, _, ids = draft
    assert client.put("/api/settings/general", json={"itunes_metadata": True}).is_success
    tid = ids[0]
    edit(client, tid, [{"op": "set", "key": "TITLE", "values": [original]}])
    profile = put_profile(client, flac={"template": STD, "intl_titles": "intl_keep"})
    state = client.get(f"/api/albums/{night_album}/normalization").json(raw=True)
    ref = "itunes:12345"

    def result(*args, **kwargs):
        rows = [{"tag": "TITLE", "track_ids": [tid], "current": original, "existing": None}]
        candidate = it.Cand("TITLE", spelling, "itunes", "official", "full", it.Msg("intl.detail_bare"),
                            track_id=tid, confirmed=True, release=ref, market="US", track_ref="456")
        return {"chosen": ref, "release_candidates": [{"id": ref}], "fields": it.build_fields(rows, [candidate])}

    monkeypatch.setattr(it, "search", result)
    offers = client.get(f"/api/albums/{night_album}/intl-titles", params={"release": ref}).json(raw=True)
    field = offers["fields"][0]
    assert field["recommended"] is None and field["candidates"][0]["style_only"]
    body = {
        "revision": state["review_revision"], "matrix": True, "draft_version": state["version"],
        "release": ref, "save_identity": True,
        "intl_edits": [{"tag": "TITLE", "track_ids": [tid], "source": "itunes", "value": spelling,
                        "evidence": {"release": ref, "market": "US", "track_ref": "456", "kind": "official",
                                     "script": "Latn", "status": "commercial", "subject": "track"}}],
    }
    preview = client.post(url + "/preview", json=body)
    assert preview.is_success, preview.text
    matrix = preview.json(raw=True)
    after = next(t["after"] for t in matrix["tracks"] if t["id"] == tid)
    assert after["TITLE"] == [original] and after["TITLE_INTL"] == [spelling]
    flac = next(d for d in matrix["destinations"] if d["format"] == "flac")
    projected = next(row["tags"] for row in flac["outputs"] if tid in row["track_ids"])
    assert projected["TITLE"] == [spelling] and projected["TITLE_ORIGINAL"] == [original]
    assert "TITLE_INTL" not in tags_of(client, tid)
    assert client.post(url + "/apply", json=body).is_success
    assert tags_of(client, tid)["TITLE_INTL"] == [spelling]
    assert client.post("/api/workspace/undo").is_success
    assert "TITLE_INTL" not in tags_of(client, tid)
    assert client.post("/api/workspace/redo").is_success
    export = plan(client, ("flac",), [night_album], profile=profile)
    assert export["ok"], export
    assert any(item["path"].endswith(f"{spelling}.flac") for item in export["items"])
    assert run_export(client, export)["totals"]["error"] == 0
    file = flac_of(settings.export_flac, f"{spelling}.flac")
    assert file["TITLE"] == [spelling] and file["TITLE_ORIGINAL"] == [original]


@pytest.mark.parametrize("guided", [False, True])
def test_normalization_completion_follows_history_even_for_identity_only(client, draft, night_album, guided):
    url, body, ids = draft
    body.update(edits=[], intl_edits=[])
    if guided:
        base = client.get(f"/api/albums/{night_album}/normalization").json(raw=True)
        body["draft_version"] = base["version"]

    def completed():
        return {a["id"] for a in client.get("/api/albums").json() if a["normalization_applied"]}

    expected = {night_album} if guided else set()
    assert not completed()
    assert client.post(url + "/apply", json=body).is_success
    assert completed() == expected
    assert client.post("/api/workspace/undo").is_success
    assert not completed()
    assert client.post("/api/workspace/redo").is_success
    assert completed() == expected
    assert client.post("/api/workspace/undo").is_success
    edit(client, ids[0], [{"op": "set", "key": "GENRE", "values": ["Rock"]}])
    assert not completed()


def test_old_reviews_need_evidence_of_a_guided_confirmation(client, draft, night_album):
    url, body, _ = draft
    assert client.post(url + "/apply", json=body).is_success
    with Session(client.app.state.engine) as session:
        change = session.exec(select(Changeset).order_by(Changeset.seq.desc())).first()
        review = dict(change.review)
        review.pop("normalization")
        for extra, expected in [({}, False), ({"include_rules": True}, True), ({"local_edits": [{"tag": "DATE"}]}, True)]:
            change.review = {**review, **extra}
            session.commit()
            assert client.get(f"/api/albums/{night_album}").json()["normalization_applied"] is expected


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


def _date_rule(client, aid, provider="OTOTOY"):
    from flacflow.db.models import Album, Provider, Rule

    with Session(client.app.state.engine) as s:
        album = s.get(Album, aid)
        album.provider_id = None
        pid = s.exec(select(Provider.id).where(Provider.name == provider)).one()
        s.add(Rule(provider_id=pid, type="tag_set", params={"tag": "DATE", "value": "2021", "mode": "overwrite"}))
        s.commit()


def test_draft_status_and_rule_impact_are_scoped_and_reversible(client, draft, night_album):
    import json

    _, _, ids = draft
    _date_rule(client, night_album)
    url = f"/api/albums/{night_album}"
    context = url + "/normalization"
    base = client.get(context).json(raw=True)
    target = {"album_ids": [night_album]}
    preview = "/api/pipeline/preview"
    old = client.post(preview, json=target).json()
    assert client.get(url).json()["normalization_status"] is None
    choices = {
        f"DATE:fill:{tid}": {"value": value, "checked": i != 2, "manual": True}
        for i, (tid, value) in enumerate(zip(ids, ["2022", "2021", "2023", "2022"], strict=True))
    }
    save = {
        "version": base["version"], "revision": base["review_revision"],
        "decisions": json.dumps({"format": 1, "step": 3, "reference": "none", "credits": [],
                                 "choices": choices, "visited": []}),
    }
    assert client.put(context, json=save).is_success
    assert client.post("/api/pipeline/apply", json={**target, "token": old["token"]}).status_code == 409
    summary = next(a for a in client.get("/api/albums").json() if a["id"] == night_album)
    status = {"step": 3, "visited": [], "stale": False, "changed_tracks": []}
    assert summary["normalization_status"] == status
    for view in (summary, client.get(url + "/tracks").json()["album"], client.post(preview, json=target).json()["albums"][0]):
        assert view["rule_conflicts"] == 2 and view["rule_conflict_fields"] == ["DATE"]
        assert "choices" not in str(view) and "2022" not in str(view)
    chosen = client.post(preview, json={"track_ids": ids[:2], "trace": True}).json()["albums"][0]
    assert chosen["rule_conflicts"] == 1
    common = client.post(preview, json={**target, "providers": {str(night_album): None}}).json()["albums"][0]
    assert common["rule_conflicts"] == 0
    edit(client, ids[0], [{"op": "set", "key": "GENRE", "values": ["Rock"]}])
    assert client.get(url).json()["normalization_status"] == {**status, "stale": True, "changed_tracks": [ids[0]]}
    changed = client.get(context).json(raw=True)
    assert changed["changed_fields"] == {str(ids[0]): ["GENRE"]}
    assert "fields" not in changed["draft"]
    assert client.post("/api/workspace/undo").is_success
    assert client.get(url).json()["normalization_status"] == status
    _date_rule(client, night_album, "Qobuz")
    assert client.get(url).json()["normalization_status"] == status
    assert client.get(context).json(raw=True)["review_revision"] != base["review_revision"]


def test_suggested_pipeline_in_matrix_and_latest_confirmed_fields_follow_undo(client, draft, night_album):
    url, _, ids = draft
    _date_rule(client, night_album)
    album = f"/api/albums/{night_album}"
    base = client.get(album + "/normalization").json(raw=True)
    body = {
        "revision": base["review_revision"], "matrix": True, "draft_version": base["version"],
        "local_edits": [{"tag": "DATE", "value": "2022", "source": "manual", "track_ids": ids[:2]}],
    }
    matrix = client.post(url + "/preview", json=body).json(raw=True)
    assert matrix["rules_provider"] == {"name": "OTOTOY", "source": "suggested", "use_common": True}
    assert all(t["rules"]["DATE"] == ["2021"] for t in matrix["tracks"])
    assert client.get(album).json()["provider_id"] is None
    assert client.post(url + "/apply", json=body).is_success
    assert client.get(album).json()["rule_conflicts"] == 2
    selected = client.post("/api/pipeline/preview", json={"track_ids": [ids[0]]}).json()["albums"][0]
    assert selected["rule_conflicts"] == 1 and selected["rule_conflict_fields"] == ["DATE"]
    edit(client, ids[0], [{"op": "set", "key": "DATE", "values": ["2024"]}])
    assert client.get(album).json()["rule_conflicts"] == 1
    for op, count in (("undo", 2), ("undo", 0), ("redo", 2)):
        assert client.post("/api/workspace/" + op).is_success
        assert client.get(album).json()["rule_conflicts"] == count


def test_legacy_draft_remains_resumable_and_uses_conservative_recovery(client, draft, night_album):
    from flacflow.core import metadata_review
    from flacflow.db.models import Album

    path = f"/api/albums/{night_album}"
    url = path + "/normalization"
    _, _, ids = draft
    with Session(client.app.state.engine) as s:
        album = s.get(Album, night_album)
        tracks = list(s.exec(select(Track).where(Track.album_id == night_album)))
        config = metadata_review.review_config(s, metadata_review.decision_config(s))
        album.normalization_draft = {
            "tracks": metadata_review.track_versions(tracks),
            "revision": metadata_review.snapshot(s, album, tracks)["review_revision"],
            "decision_revision": metadata_review.review_base(album, None, config, tracks),
            "decisions": '{"format":1,"step":1,"reference":"none","credits":[],"choices":{},"visited":[]}',
        }
        s.commit()
    assert not client.get(path).json()["normalization_status"]["stale"]
    edit(client, ids[0], [{"op": "set", "key": "GENRE", "values": ["Rock"]}])
    changed = client.get(url).json(raw=True)
    assert changed["changed_tracks"] == [ids[0]] and changed["changed_fields"] == {}
    saved = client.put(url, json={
        "version": changed["version"], "revision": changed["review_revision"],
        "decisions": changed["draft"]["decisions"],
    })
    assert saved.is_success
    assert not client.get(path).json()["normalization_status"]["stale"]
    current = client.get(url).json(raw=True)
    assert current["decision_revision"] == current["draft"]["decision_revision"]


def test_guided_base_revisions_draft_and_selection_are_isolated(client, draft, night_album):
    import json

    url, _, ids = draft
    _date_rule(client, night_album)
    path = f"/api/albums/{night_album}"
    context = path + "/normalization"
    initial = client.get(context).json(raw=True)
    rules = initial["rule_preview"]
    assert "DATE" in initial["online_fillable"]
    assert rules["review_revision"] != initial["review_revision"]
    assert rules["provider"] == {"name": "OTOTOY", "source": "suggested", "use_common": True}
    assert rules["plan"]["rule_trace"] and len(rules["plan"]["tracks"]) == len(ids)
    assert all("DATE" not in tags for tags in initial["tags"].values())
    assert all(tags["DATE"] == ["2021"] for tags in rules["tags"].values())
    decision = {"include_rules": True, "revision": rules["review_revision"], "matrix": True}
    for bad in ({**decision, "include_rules": False}, {**decision, "revision": initial["review_revision"]}):
        for endpoint in ("/preview", "/apply"):
            assert client.post(url + endpoint, json=bad).status_code == 409
    decisions = json.dumps({
        "format": 1, "step": -1, "reference": "none", "local_confirmed": True,
        "credits": [], "choices": {}, "visited": [],
    })
    put = {**decision, "version": initial["version"], "decisions": decisions}
    assert client.put(context, json={**put, "include_rules": False}).status_code == 409
    saved = client.put(context, json=put)
    assert saved.is_success, saved.text
    now = client.get(context).json(raw=True)
    assert now["draft"]["include_rules"] and "simulation" not in now["draft"]
    assert now["rule_preview"]["decision_revision"] == now["draft"]["decision_revision"]
    assert now["rule_preview"]["review_revision"] == decision["revision"]
    assert client.get(path).json()["normalization_status"] == {
        "step": -1, "visited": [], "stale": False, "changed_tracks": [], "include_rules": True,
    }
    assert client.post(url + "/preview", json={**decision, "draft_version": initial["version"]}).status_code == 409
    assert "DATE" not in tags_of(client, ids[0])
    from flacflow.db.models import Rule

    with Session(client.app.state.engine) as s:
        rule = s.exec(select(Rule).where(Rule.type == "tag_set")).one()
        rule.params = {**rule.params, "value": "2023"}
        s.commit()
    assert client.post(url + "/apply", json=decision).status_code == 409
    assert client.post(url + "/preview", json=decision).status_code == 409
    assert client.get(path).json()["normalization_status"]["stale"]
    changed = client.get(context).json(raw=True)
    assert changed["rule_preview"]["changed_fields"] == {str(tid): ["DATE"] for tid in ids}
    assert changed["rule_preview"]["decision_revision"] != changed["draft"]["decision_revision"]
    assert "DATE" not in tags_of(client, ids[0])


def test_guided_rules_cover_and_overrides_are_one_reversible_change(client, draft, night_album):
    from flacflow.db.models import Rule

    url, _, ids = draft
    _date_rule(client, night_album)
    path = f"/api/albums/{night_album}"
    with Session(client.app.state.engine) as s:
        s.add(Rule(type="picture_policy", pipeline="common", position=99, params={"mode": "remove_all"}))
        s.commit()
        before = {i: (s.get(Track, i).current_tags, s.get(Track, i).current_pictures) for i in ids}
        assert all(pictures for _, pictures in before.values())
        seq = s.exec(select(Changeset.seq).order_by(Changeset.seq.desc())).first() or 0
    state = client.get(path + "/normalization").json(raw=True)
    preview = state["rule_preview"]
    assert all(row["pictures"]["after"] == [] for row in preview["plan"]["tracks"])
    body = {
        "include_rules": True, "revision": preview["review_revision"], "draft_version": state["version"],
        "matrix": True, "local_edits": [{"tag": "DATE", "value": "2022", "track_ids": ids[:2], "source": "manual"}],
    }
    matrix = client.post(url + "/preview", json=body).json(raw=True)
    assert all(t["rules"]["DATE"] == ["2021"] and "DATE" not in t["before"] for t in matrix["tracks"])
    assert "DATE" not in tags_of(client, ids[0])
    committed = client.post(url + "/apply", json=body)
    assert committed.is_success, committed.text
    assert committed.json()["changeset"]["seq"] == seq + 1
    assert client.post(url + "/apply", json=body).json()["changeset"] == committed.json()["changeset"]
    assert client.get(path).json()["provider_id"] is None
    for action in (None, "undo", "redo"):
        if action:
            assert client.post("/api/workspace/" + action).is_success
        with Session(client.app.state.engine) as s:
            for row in matrix["tracks"]:
                tid = row["id"]
                track = s.get(Track, tid)
                if action == "undo":
                    assert (track.current_tags, track.current_pictures) == before[tid]
                else:
                    assert track.current_tags["DATE"] == (["2022"] if tid in ids[:2] else ["2021"])
                    assert track.current_tags == row["after"]
                    assert track.current_pictures == []


def test_guided_rule_only_and_read_only_lookups_share_a_single_base(client, draft, night_album, monkeypatch):
    from flacflow.core import intl_titles, online_fill

    url, _, ids = draft
    _date_rule(client, night_album)
    path = f"/api/albums/{night_album}"
    state = client.get(path + "/normalization").json(raw=True)
    preview = state["rule_preview"]
    seen = []

    def result(album, tags, *args, **kwargs):
        seen.append((album.date, tags[ids[0]].get("DATE")))
        return {"chosen": MB_REF, "release_candidates": [{"id": MB_REF}], "confirmed": True, "fields": [], "differs": []}

    monkeypatch.setattr(online_fill, "lookup", result)
    monkeypatch.setattr(intl_titles, "search", result)
    for endpoint in ("/online-fill", "/intl-titles"):
        response = client.post(path + endpoint, params={"release": MB_REF, "include_rules": True})
        assert response.json(raw=True)["review_revision"] == preview["review_revision"]
        assert seen[-1] == ("2021", ["2021"])
        assert reference(client) is None
        assert client.get(path + endpoint).json(raw=True)["review_revision"] == state["review_revision"]
        assert seen[-1] == ("", None)
    assert "DATE" not in tags_of(client, ids[0])
    credits = client.get(url + "/credits?include_rules=true").json(raw=True)
    assert credits["review_revision"] == preview["review_revision"]
    body = {"include_rules": True, "revision": preview["review_revision"]}
    applied = client.post(url + "/apply", json=body)
    assert applied.is_success and applied.json()["tags_written"] > 0
    assert all(tags_of(client, i)["DATE"] == ["2021"] for i in ids)
    assert client.post("/api/workspace/undo").is_success
    assert "DATE" not in tags_of(client, ids[0])


def test_normalization_current_artwork(client, night_album, library):
    for album in (night_album, test_online_fill.album_id(client, "Blue")):
        url = f"/api/albums/{album}"
        original = client.get(url + "/cover?size=0").content
        with Image.open(BytesIO(original)) as image:
            expected = {"width": image.width, "height": image.height, "size": len(original)}
        assert client.get(url + "/normalization").json()["current_cover"] == expected

    (library / "Nested" / "Rina" / "Blue" / "cover.jpg").write_bytes(b"broken")
    assert client.get(url + "/normalization").json()["current_cover"] is None


def test_selected_names_preview_apply_export_undo(client, night_album, settings, monkeypatch):
    from test_export import plan, run_export
    from test_export_opus_aac_playlists import put_profile
    from test_intl_titles import STD, flac_of

    url = f"/api/albums/{night_album}/metadata-review"
    tid = next(iter(english(client, night_album).values()))
    edit(client, tid, [{"op": "set", "key": k, "values": v} for k, v in {
        "TITLE": ["Sing the sorrow (Album Version)"], "TRACKNUMBER": ["1"], "DISCNUMBER": ["1"],
        "ARTIST": ["yuki feat. Aya"], "ARTISTS": ["yuki", "Aya"], "ALBUMARTIST": ["yuki"],
    }.items()])
    profile = put_profile(client, flac={"template": STD, "intl_titles": "intl_keep"})
    route = mb_night()

    def catalog(path):
        data = route(path)
        if data and "release-group" in data:
            data.update(title="NIGHT", media=[{"position": 1, "tracks": [{
                "position": 1, "title": "Sing the Sorrow",
                "artist-credit": [{"name": "Yuki", "joinphrase": " feat. "}, {"name": "Aya"}],
            }]}])
        return data

    use(monkeypatch, catalog)
    base = f"/api/albums/{night_album}"
    state = client.get(base + "/normalization").json(raw=True)
    data = client.get(base + "/online-fill", params={
        "release": MB_REF, "selected_only": True, "mode": "validate",
    }).json(raw=True)
    changes = {r["tag"]: dict(r, replace=True) for r in data["differs"] if tid in r["track_ids"] and "name_class" in r}
    assert set(changes) == {"ALBUM", "TITLE", "ARTIST", "ALBUMARTIST"}, data
    assert not changes["TITLE"]["ticked"]
    assert all(changes[k]["ticked"] for k in ("ALBUM", "ALBUMARTIST"))
    body = {"revision": state["review_revision"], "matrix": True, "draft_version": state["version"],
            "release": MB_REF, "save_identity": True, "edits": list(changes.values())}
    before = tags_of(client, tid)
    preview = client.post(url + "/preview", json=body)
    assert preview.is_success, preview.text
    after = next(t["after"] for t in preview.json(raw=True)["tracks"] if t["id"] == tid)
    assert after["TITLE"] == ["Sing the Sorrow"] and after["ALBUM"] == ["NIGHT"]
    after = {k.upper(): v for k, v in after.items()}
    assert after["ARTISTS"] == ["Yuki", "Aya"] and after["ARTIST"] == ["Yuki feat. Aya"]
    assert after["ALBUMARTIST"] == ["Yuki"]
    assert tags_of(client, tid) == before
    assert client.post(url + "/apply", json=body).is_success
    assert not any(k.endswith("_INTL") for k in tags_of(client, tid))
    export = plan(client, ("flac",), [night_album], profile=profile)
    assert export["ok"], export
    assert run_export(client, export)["totals"]["error"] == 0
    file = flac_of(settings.export_flac, "Sing the Sorrow.flac")
    assert file["TITLE"] == ["Sing the Sorrow"] and "TITLE_INTL" not in file
    assert client.post("/api/workspace/undo").is_success
    assert tags_of(client, tid) == before


def test_split_missing_edition_credits_in_one_review(client, night_album, settings, monkeypatch):
    from test_export import plan, run_export
    from test_export_opus_aac_playlists import put_profile
    from test_intl_titles import STD, flac_of

    ids = list(english(client, night_album).values())
    tid = ids[0]
    edit(client, tid, [{"op": "remove", "key": "ARTIST"},
                       {"op": "set", "key": "TRACKNUMBER", "values": ["1"]},
                       {"op": "set", "key": "TITLE", "values": ["Suzume"]}])
    profile = put_profile(client, flac={"template": STD})
    route = mb_night()
    names = ["RADWIMPS", "Kazuma Jinnouchi"]

    def catalog(path):
        data = route(path)
        if data and "release-group" in data:
            credit = [{"name": names[0], "joinphrase": " & "}, {"name": names[1]}]
            data["artist-credit"] = credit
            data["media"] = [{"position": 1, "tracks": [{"position": 1, "title": "Suzume", "artist-credit": credit}]}]
        return data

    use(monkeypatch, catalog)
    base = f"/api/albums/{night_album}"
    url = base + "/metadata-review"
    state = client.get(base + "/normalization").json(raw=True)
    data = client.get(base + "/online-fill", params={
        "release": MB_REF, "selected_only": True, "mode": "validate",
    }).json(raw=True)
    fields = [f for f in data["fields"] if f["tag"] in ("ALBUMARTIST", "ARTIST")]
    assert {f["tag"] for f in fields} == {"ALBUMARTIST", "ARTIST"}, fields
    edits = []
    for field in fields:
        row, = field["credits"]
        assert row["parts"] == [names[0], " & ", names[1]]
        edits.append(dict(tag=field["tag"], track_ids=field["track_ids"], original=field["value"],
                          index=0, names=names, joins=[" & "], international=["", "陣内一真"]))
    body = {"revision": state["review_revision"], "matrix": True, "draft_version": state["version"],
            "release": MB_REF, "save_identity": True, "edits": fields, "credit_edits": edits}
    before = [tags_of(client, i) for i in ids]
    assert client.post(url + "/preview", json={**body, "edits": []}).status_code == 409
    preview = client.post(url + "/preview", json=body)
    assert preview.is_success, preview.text
    assert [tags_of(client, i) for i in ids] == before
    assert client.post(url + "/apply", json=body).is_success
    for i in ids:
        tags = {k.upper(): v for k, v in tags_of(client, i).items()}
        assert tags["ALBUMARTISTS"] == names
        assert tags["ALBUMARTIST_INTL"] == ["RADWIMPS & 陣内一真"]
        assert tags["ARTIST"] == ([" & ".join(names)] if i == tid else ["Yuki"])
    assert tags_of(client, tid)["ARTISTS"] == names
    export = plan(client, ("flac",), [night_album], profile=profile)
    assert export["ok"], export
    assert run_export(client, export)["totals"]["error"] == 0
    assert flac_of(settings.export_flac, "Suzume.flac")["ARTIST"] == ["RADWIMPS & Kazuma Jinnouchi (陣内一真)"]
    assert client.post("/api/workspace/undo").is_success
    assert [tags_of(client, i) for i in ids] == before


def test_reverse_internationalization_pairs_japanese_edition_and_latin_local_atomically(
    client, night_album, settings, monkeypatch,
):
    from test_export import plan, run_export
    from test_export_opus_aac_playlists import put_profile
    from test_intl_titles import STD, flac_of

    url = f"/api/albums/{night_album}/metadata-review"
    ids = list(english(client, night_album).values())
    tid = ids[0]
    edit(client, tid, [{"op": "set", "key": k, "values": v} for k, v in {
        "ALBUM": ["Frozen Flower"], "ALBUMARTIST": ["Rokudenashi"],
        "ARTIST": ["Rokudenashi"], "TITLE": ["End Roll"],
        "TRACKNUMBER": ["1"], "DISCNUMBER": ["1"],
    }.items()])
    profile = put_profile(client, flac={"template": STD, "intl_titles": "intl_keep"})
    route = mb_night()

    def catalog(path):
        data = route(path)
        if data and "release-group" in data:
            credit = [{"name": "ロクデナシ", "artist": {"name": "ロクデナシ", "aliases": [{"name": "Rokudenashi", "locale": "en"}]}}]
            data.update(title="六花", **{"artist-credit": credit}, media=[{"position": 1, "tracks": [{
                "position": 1, "title": "エンドロール", "artist-credit": credit,
            }]}])
        return data

    use(monkeypatch, catalog)
    base = f"/api/albums/{night_album}"
    state = client.get(base + "/normalization").json(raw=True)
    assert any(d["intl_titles"] == "intl_keep" for d in state["export_destinations"])
    data = client.get(base + "/online-fill", params={
        "release": MB_REF, "selected_only": True, "mode": "validate",
    }).json(raw=True)
    edits = [dict(r, replace=True) for r in data["differs"] if tid in r["track_ids"] and "name_class" in r]
    assert {e["tag"] for e in edits} == {"ALBUM", "ALBUMARTIST", "ARTIST", "TITLE"}
    intl_edits = [
        {"tag": "ALBUM", "track_ids": ids, "value": "Frozen Flower"},
        {"tag": "ALBUMARTIST", "track_ids": ids, "value": "Rokudenashi"},
        {"tag": "ARTIST", "track_ids": [tid], "value": "Rokudenashi"},
        {"tag": "TITLE", "track_ids": [tid], "value": "End Roll"},
    ]
    body = {
        "revision": state["review_revision"], "matrix": True, "draft_version": state["version"],
        "release": MB_REF, "save_identity": True, "edits": edits, "intl_edits": intl_edits,
    }
    before = tags_of(client, tid)
    assert client.post(url + "/apply", json=body).is_success
    after = {k.upper(): v for k, v in tags_of(client, tid).items()}
    assert after["TITLE"] == ["エンドロール"] and after["TITLE_INTL"] == ["End Roll"]
    assert after["ARTIST"] == ["ロクデナシ"] and after["ARTIST_INTL"] == ["Rokudenashi"]
    assert after["ALBUM"] == ["六花"] and after["ALBUM_INTL"] == ["Frozen Flower"]
    assert after["ALBUMARTIST"] == ["ロクデナシ"] and after["ALBUMARTIST_INTL"] == ["Rokudenashi"]
    export = plan(client, ("flac",), [night_album], profile=profile)
    assert export["ok"], export
    assert run_export(client, export)["totals"]["error"] == 0
    file = flac_of(settings.export_flac, "End Roll.flac")
    assert file["TITLE"] == ["End Roll"] and file["TITLE_ORIGINAL"] == ["エンドロール"]
    assert file["ARTIST"] == ["Rokudenashi"] and file["ARTIST_ORIGINAL"] == ["ロクデナシ"]
    assert client.post("/api/workspace/undo").is_success
    assert tags_of(client, tid) == before


def test_explicit_intl_edit_survives_simultaneous_primary_typo_fix(client, night_album):
    from flacflow.core import overlay

    before = {"TITLE": ["夏を書留める"], "TITLE_INTL": ["To Write Down the Summer"]}
    after = overlay.apply_ops(before, [
        overlay.TagOp("set", "TITLE", ["夏を書き留める"]),
        overlay.TagOp("set", "TITLE_INTL", ["To Write Down the Summer"]),
    ])
    assert after["TITLE"] == ["夏を書き留める"]
    assert after["TITLE_INTL"] == ["To Write Down the Summer"]


def test_normalization_status_exposes_visited_steps_and_maps_legacy_drafts(client, night_album):
    import json

    url = f"/api/albums/{night_album}/normalization"
    state = client.get(url).json()
    draft = {
        "format": 1, "step": 1, "reference": "none", "visited": [0],
        "choices": {}, "credits": [],
    }
    res = client.put(url, json={
        "revision": state["review_revision"], "version": state["version"],
        "decisions": json.dumps(draft),
    })
    assert res.is_success
    album = next(a for a in client.get("/api/albums").json() if a["id"] == night_album)
    assert album["normalization_status"]["step"] == 1
    assert album["normalization_status"]["visited"] == [0]

    legacy = {**draft, "step": 5, "visited": [0, 1, 2, 4]}
    res2 = client.put(url, json={
        "revision": state["review_revision"], "version": res.json()["version"],
        "decisions": json.dumps(legacy),
    })
    assert res2.is_success
    album2 = next(a for a in client.get("/api/albums").json() if a["id"] == night_album)
    assert album2["normalization_status"]["step"] == 3
    assert album2["normalization_status"]["visited"] == [0, 1, 2]




def test_edition_from_title_is_optional_and_undoable(client, draft):
    url, _, ids = draft
    context = url.replace("metadata-review", "normalization")
    title = "Spectrum (Expanded Edition)"
    response = client.patch("/api/tracks/tags", json={
        "track_ids": ids, "ops": [{"op": "set", "key": "ALBUM", "values": [title]}],
    })
    assert response.is_success
    ctx = client.get(context).json(raw=True)
    assert ctx["edition_hint"] == "Expanded Edition"
    body = {"revision": ctx["review_revision"], "matrix": True, "draft_version": ctx["version"],
            "local_edits": [{"tag": "EDITION", "value": ctx["edition_hint"], "source": "manual", "track_ids": ids}]}
    preview = client.post(url + "/preview", json=body)
    assert preview.is_success, preview.text
    assert all(t["after"]["EDITION"] == ["Expanded Edition"] for t in preview.json(raw=True)["tracks"])
    assert "EDITION" not in tags_of(client, ids[0])
    assert client.post(url + "/apply", json=body).is_success
    assert client.get(context).json(raw=True)["edition_hint"] is None
    assert tags_of(client, ids[0])["ALBUM"] == [title]
    assert client.post("/api/workspace/undo").is_success
    assert "EDITION" not in tags_of(client, ids[0])


def test_publication_alias_is_local_optional_and_rechecked(client, draft):
    url, _, ids = draft
    context = url.replace("metadata-review", "normalization")
    response = client.patch("/api/tracks/tags", json={"track_ids": ids, "ops": [
        {"op": "set", "key": key, "values": [value]} for key, value in (
            ("ALBUM", "Spectrum"), ("ALBUMVERSION", "Expanded Edition"), ("CATNO", "FF-1"),
            ("UPC", "012345678905"), ("EAN", "0012345678905"),
        )
    ]})
    assert response.is_success
    ctx = client.get(context).json(raw=True)
    hints = ctx["publication"]
    assert hints["EDITION"]["value"] == "Expanded Edition"
    assert hints["CATALOGNUMBER"]["value"] == "FF-1"
    assert hints["BARCODE"]["value"] == "012345678905"
    assert ctx["rule_preview"]["publication"]["EDITION"]["value"] == "Expanded Edition"
    edit = {"tag": "CATALOGNUMBER", "value": "wrong", "source": "alias", "track_ids": ids}
    body = {"revision": ctx["review_revision"], "matrix": True, "draft_version": ctx["version"], "local_edits": [edit]}
    assert client.post(url + "/preview", json=body).status_code == 409
    edit["value"] = "FF-1"
    assert client.post(url + "/apply", json=body).is_success
    tags = tags_of(client, ids[0])
    assert tags["CATNO"] == tags["CATALOGNUMBER"] == ["FF-1"]
    assert client.post("/api/workspace/undo").is_success
    assert "CATALOGNUMBER" not in tags_of(client, ids[0])


def test_publication_values_need_consistent_evidence():
    from flacflow.core.publication import evidence

    assert evidence([{"EDITION": ["Deluxe"], "ALBUMVERSION": ["Expanded"]}], "EDITION")["conflict"]
    assert evidence([{"ALBUMVERSION": ["Expanded"]}, {}], "EDITION")["value"] is None
    assert evidence([{"UPC": ["012345678904"]}], "BARCODE")["value"] is None
    assert evidence([{"COUNTRY": ["US"]}], "RELEASECOUNTRY")["value"] is None


def test_store_aliases_keep_track_boundaries_and_original_titles(client, draft):
    url, _, ids = draft
    context = url.replace("metadata-review", "normalization")
    first = ids[0]
    assert client.patch("/api/tracks/tags", json={"track_ids": [first], "ops": [
        {"op": "set", "key": "QOBUZ_TRACK_ISRC", "values": ["USSM12504031"]},
    ]}).is_success
    ctx = client.get(context).json(raw=True)
    hint = ctx["publication"][f"ISRC:{first}"]
    assert hint["ids"] == [first] and hint["value"] == "USSM12504031"
    edit = {"tag": "ISRC", "value": hint["value"], "source": "alias", "track_ids": ids}
    body = {"revision": ctx["review_revision"], "matrix": True, "draft_version": ctx["version"], "local_edits": [edit]}
    assert client.post(url + "/preview", json=body).status_code == 409
    edit["track_ids"] = [first]
    preview = ctx["rule_preview"]
    assert "QOBUZ_TRACK_ISRC" not in preview["tags"][str(first)]
    assert preview["publication"][f"ISRC:{first}"]["value"] == "USSM12504031"
    body.update(include_rules=True, revision=preview["review_revision"])
    assert client.post(url + "/apply", json=body).is_success
    assert tags_of(client, first)["ISRC"] == ["USSM12504031"]
    assert "ISRC" not in tags_of(client, ids[1])


def test_catalog_data_after_whitelist():
    from flacflow.api.normalization import _publication_review
    from flacflow.core.tag_schema import default_schema
    from flacflow.core.track_coverage import coverage
    from flacflow.db.models import Track

    original = {"QOBUZ_ALBUM_UPC": ["0196873722672"], "QOBUZ_ALBUM_TRACKS_COUNT": ["15"],
                "QOBUZ_TRACK_DURATION": ["243"], "QOBUZ_ALBUM_LABEL": ["Columbia"], "LABEL": ["Columbia"],
                "QOBUZ_ALBUM_RELEASE_DATE_ORIGINAL": ["2025-11-07"], "QOBUZ_ALBUM_MEDIA_COUNT": ["1"]}
    row = Track(id=42, current_tags={"TITLE": ["Night"], "TITLE_ORIGINAL": ["夜"]}, original_tags=original, duration=245)
    hints = _publication_review([row], default_schema())["publication"]
    assert hints["BARCODE"]["value"] == "0196873722672"
    assert hints["LABEL"]["value"] is None
    assert hints["ORIGINALDATE"]["value"] == "2025-11-07"
    assert hints["DISCTOTAL"]["value"] == "1"
    assert "TRACKTOTAL" not in hints and "EDITION" not in hints
    assert coverage([row])["store_count"] == 15
    assert not coverage([row])["different_duration"]


def test_retain_release_fields_in_one_draft(client, draft, night_album):
    import json

    from flacflow.db.models import Rule

    url, _, ids = draft
    path = f"/api/albums/{night_album}"
    context = path + "/normalization"
    edit(client, ids[0], [{"op": "set", "key": "BARCODE", "values": ["0196873722672"]},
                          {"op": "set", "key": "GENRE", "values": ["Pop, Rock"]}])
    with Session(client.app.state.engine) as s:
        s.add(Rule(type="tag_blacklist", pipeline="common", position=98, params={"tags": ["BARCODE"]}))
        s.add(Rule(type="split_values", pipeline="common", position=99, params={"separator": "comma"}))
        s.commit()
    state = client.get(context).json(raw=True)
    rules = state["rule_preview"]
    assert "BARCODE" in rules["risks"]["publication"]
    assert "BARCODE" not in rules["tags"][str(ids[0])]
    kept = rules["retained"]
    assert kept["tags"][str(ids[0])]["BARCODE"] == ["0196873722672"]
    body = {"include_rules": "keep", "revision": kept["review_revision"], "matrix": True}
    assert client.post(url + "/preview", json={**body, "include_rules": True}).status_code == 409
    decisions = json.dumps({"format": 1, "step": -1, "reference": "none", "local_confirmed": True,
                            "credits": [], "choices": {}, "visited": []})
    assert client.put(context, json={**body, "version": state["version"], "decisions": decisions}).is_success
    saved = client.get(context).json(raw=True)
    assert saved["draft"]["include_rules"] == "keep"
    assert not client.get(path).json()["normalization_status"]["stale"]
    assert client.get(url + "/credits?include_rules=keep").is_success
    body["draft_version"] = saved["version"]
    assert client.post(url + "/preview", json=body).is_success
    assert client.post(url + "/apply", json=body).is_success
    assert tags_of(client, ids[0])["BARCODE"] == ["0196873722672"]
    assert tags_of(client, ids[0])["GENRE"] == ["Pop", "Rock"]
    assert client.post("/api/workspace/undo").is_success
    assert tags_of(client, ids[0])["GENRE"] == ["Pop, Rock"]


@pytest.mark.parametrize(("code", "alias", "status"), [
    ("0060252785173", "0060252785173", "checksum"),
    ("0060252785173", "060252785173", "checksum"),
    ("012345678905", "0-012345678905", "verified"),
    ("012345678905", "0196873722672", "different"),
    ("0060252785173", "012345678905", "different"),
    ("ABC", "ABC", "format"),
    ("0000000000000", "0000000000000", "format"),
])
def test_barcode_review_diagnoses_without_rewriting(code, alias, status):
    from flacflow.api.normalization import _publication_review
    from flacflow.core import online_fill, publication_view, tag_schema

    tags = {"BARCODE": [code], "QOBUZ_ALBUM_UPC": [alias]}
    track = Track(id=42, current_tags=tags, original_tags=tags)
    hint = _publication_review([track], tag_schema.default_schema())["publication"]["BARCODE"]
    assert hint["barcode_status"] == status
    assert hint["conflict"] == (status == "different")
    assert hint["value"] is None and hint["ids"] == []
    assert track.current_tags["BARCODE"] == [code]
    if status in {"format", "checksum"}:
        assert online_fill.local_barcode({42: tags}) is None
        assert publication_view.identifiers([tags])["barcode_key"] is None


@pytest.mark.parametrize(("flag", "label"), [
    (" Deluxe ", "Deluxe Edition"), ("expanded", "Expanded Edition"),
    ("super-deluxe", "Super Deluxe Edition"), ("anniversary", "Anniversary Edition"),
    ("REMASTERED", "Remastered"),
])
def test_local_release_flag_survives_cleanup_as_suggestion_only(flag, label):
    from flacflow.api.normalization import _publication_review
    from flacflow.core.tag_schema import default_schema

    current = {"ALBUM": ["Neighborhoods"], "TITLE": ["Wind"], "TITLE_ORIGINAL": ["風"]}
    original = {**current, "QOBUZ_ALBUM_RELEASE_TAGS": [flag]}
    tracks = [Track(id=i, current_tags=current, original_tags=original) for i in range(1, 15)]
    hint = _publication_review(tracks, default_schema())["publication"]["EDITION"]
    assert hint["value"] == label and hint["ids"] == list(range(1, 15))
    assert hint["editable"] and not hint["conflict"]
    assert all(t.current_tags == current and "EDITION" not in t.current_tags for t in tracks)


def test_release_flags_require_consensus_and_respect_decisions():
    from flacflow.api.normalization import _publication_review
    from flacflow.core.tag_schema import default_schema

    key = "QOBUZ_ALBUM_RELEASE_TAGS"

    def review(*rows, removed=False):
        tracks = [Track(id=i, current_tags=row, original_tags={"EDITION": ["My Edition"]} if removed else row)
                  for i, row in enumerate(rows)]
        return _publication_review(tracks, default_schema())["publication"].get("EDITION")

    deluxe = {key: ["deluxe"]}
    assert review(deluxe, {}) is None
    assert review({key: ["live", "not-deluxe"]}) is None
    assert review({**deluxe, "EDITION": ["Japanese Edition"]}) is None
    assert review(deluxe, removed=True) is None
    for hint in (review(deluxe, {key: ["expanded"]}), review({key: ["deluxe", "remastered"]}),
                 review({**deluxe, "ALBUM": ["Neighborhoods (Expanded Edition)"]}),
                 review({**deluxe, "ALBUMVERSION": ["Japanese Edition"]})):
        assert hint["conflict"] and hint["value"] is None
    assert review({**deluxe, "ALBUM": ["Neighborhoods (Deluxe Edition)"]})["value"] == "Deluxe Edition"


def test_release_tag_proposal_rechecked_before_apply_and_undo(client, draft):
    url, _, ids = draft
    context = url.replace("metadata-review", "normalization")
    key = "QOBUZ_ALBUM_RELEASE_TAGS"
    assert client.patch("/api/tracks/tags", json={"track_ids": ids, "ops": [
        {"op": "set", "key": "ALBUM", "values": ["Neighborhoods"]},
        {"op": "set", "key": key, "values": ["deluxe"]},
    ]}).is_success
    ctx = client.get(context).json(raw=True)
    rules = ctx["rule_preview"]
    assert key not in rules["tags"][str(ids[0])]
    assert rules["publication"]["EDITION"]["value"] == "Deluxe Edition"
    edit = {"tag": "EDITION", "value": "Expanded Edition", "source": "alias", "track_ids": ids}
    body = {"include_rules": True, "revision": rules["review_revision"], "matrix": True,
            "draft_version": ctx["version"], "local_edits": [edit]}
    assert client.post(url + "/preview", json=body).status_code == 409
    edit["value"] = "Deluxe Edition"
    assert client.post(url + "/preview", json=body).is_success
    assert "EDITION" not in tags_of(client, ids[0])
    assert client.post(url + "/apply", json=body).is_success
    for tid in ids:
        tags = tags_of(client, tid)
        assert tags["EDITION"] == ["Deluxe Edition"] and tags["ALBUM"] == ["Neighborhoods"] and key not in tags
    assert client.post("/api/workspace/undo").is_success
    assert "EDITION" not in tags_of(client, ids[0]) and tags_of(client, ids[0])[key] == ["deluxe"]


def test_genre_sources_never_change_release_or_names(client, draft, monkeypatch):
    from flacflow.core import genre_review

    url, decision, ids = draft
    revision = decision["revision"]
    monkeypatch.setattr(genre_review, "_musicbrainz", lambda artist, album, ua: {"mbGroup": ["pop punk", "rock"]})
    response = client.post(url + "/genres", json={"revision": revision, "providers": ["musicbrainz"]})
    assert response.is_success, response.text
    result = response.json(raw=True)
    item = result["items"][0]
    assert item.pop("broad") is False
    assert item == {"value": "Pop Punk", "sources": ["mbGroup"], "library": False}
    assert reference(client) is None
    body = {**decision, "genres": {"items": [item], "mode": "add"}, "matrix": True}
    for change in ({"sources": ["discogsGenre"]}, {"value": "Metal"}):
        forged = {**body, "genres": {"items": [{**item, **change}], "mode": "add"}}
        assert client.post(url + "/preview", json=forged).status_code == 409
    preview = client.post(url + "/preview", json=body)
    assert preview.is_success, preview.text
    assert all(t["after"]["GENRE"] == ["Pop Punk"] for t in preview.json(raw=True)["tracks"])
    assert "GENRE" not in tags_of(client, ids[0])
    assert client.post(url + "/apply", json=body).is_success
    assert reference(client) == MB_REF
    assert tags_of(client, ids[0])["TITLE_INTL"] == ["A new name"]
    assert client.post("/api/workspace/undo").is_success
    assert "GENRE" not in tags_of(client, ids[0]) and reference(client) is None


def test_genres_add_replace_and_stale(client, draft):
    url, _, ids = draft
    edit(client, ids[0], [{"op": "set", "key": "GENRE", "values": ["Rock", "Pop-Punk"]}])
    ctx = client.get(url.replace("metadata-review", "normalization")).json(raw=True)
    items = [{"value": v, "sources": ["manual"]} for v in ("Pop Punk", "Punk Rock")]
    body = {"matrix": True, "revision": ctx["review_revision"], "genres": {"mode": "add", "items": items}}
    preview = client.post(url + "/preview", json=body)
    assert preview.is_success, preview.text
    rows = {r["id"]: r["after"]["GENRE"] for r in preview.json(raw=True)["tracks"]}
    assert rows[ids[0]] == ["Rock", "Pop-Punk", "Punk Rock"]
    assert rows[ids[1]] == ["Pop Punk", "Punk Rock"]
    body["genres"]["mode"] = "replace"
    rows = client.post(url + "/preview", json=body).json(raw=True)["tracks"]
    assert all(row["after"]["GENRE"] == ["Pop Punk", "Punk Rock"] for row in rows)
    edit(client, ids[0], [{"op": "set", "key": "GENRE", "values": ["Soul"]}])
    assert client.post(url + "/apply", json=body).status_code == 409


def test_genre_search_filters_ranks_and_isolates_errors(monkeypatch):
    from flacflow.core import genre_review as g

    uid = "11111111-1111-4111-8111-111111111111"
    def mb(url, ua):
        if "/release?" in url:
            return {"releases": [{"title": "Neighborhoods", "artist-credit": [{"name": "blink-182"}],
                                  "id": uid, "release-group": {"id": uid}}]}
        return {"genres": [{"name": "pop punk", "count": 5}, {"name": "rock", "count": 1}]}

    monkeypatch.setattr(g.http, "_mb_json", mb)
    monkeypatch.setattr(g.identity, "_discogs_json", lambda *a: {"results": [
        {"id": 1, "master_id": 2, "title": "blink-182 - Neighborhoods", "style": ["Pop Punk", "Punk Rock"], "genre": ["Rock"]},
        {"id": 9, "title": "Other - Neighborhoods", "style": ["Metal"]},
    ]})
    monkeypatch.setattr(g.lastfm_suggestions.Source, "album_tags", lambda *a: ["albums i own", "2011", "pop punk"])
    args = (("blink-182", "Neighborhoods"), ["musicbrainz", "lastfm", "discogs"], "dev", "token", "key")
    result = g.search(*args, [{"value": "Pop-Punk"}])
    assert [r["value"] for r in result["items"]] == ["Pop-Punk", "Punk Rock", "Rock"]
    assert result["items"][0]["sources"] == ["discogsStyle", "lastfm", "mbGroup", "mbRelease"]
    def offline(*args):
        raise TimeoutError("sensitive")
    monkeypatch.setattr(g.http, "_mb_json", offline)
    result = g.search(*args, [])
    assert result["status"]["musicbrainz"] == "error" and "sensitive" not in str(result)
    assert result["status"]["discogs"] == "ok"


def test_genres_ambiguous_albums_and_credentials(monkeypatch):
    from flacflow.core import genre_review as g

    def mb(url, ua):
        assert "/release?" in url
        return {"releases": [{"title": "Night", "artist-credit": [{"name": "Yuki"}],
                              "id": str(i), "release-group": {"id": str(i) * 36}} for i in [1, 2]]}

    monkeypatch.setattr(g.http, "_mb_json", mb)
    result = g.search(("Yuki", "Night"), ["musicbrainz", "lastfm", "discogs"], "dev", "", "", [])
    assert not result["items"]
    assert result["status"] == {"lastfm": "credentials", "discogs": "credentials", "musicbrainz": "empty"}


def test_lastfm_album_tags_only_send_album_and_artist(monkeypatch):
    from flacflow.core.lastfm_suggestions import Source

    def send(self, method, **params):
        assert method == "album.getTopTags"
        assert params == {"album": "Night", "artist": "Yuki"}
        return {"toptags": {"tag": {"name": "jazz"}}}

    monkeypatch.setattr(Source, "_call", send)
    assert Source("key", "dev").album_tags("Yuki", "Night") == ["jazz"]


def test_split_edition_atomic_review_and_undo(client, draft):
    url, _, ids = draft
    context = url.replace("metadata-review", "normalization")
    initial = {"ALBUM": "LUX (Complete Works)", "ALBUM_ORIGINAL": "光", "TITLE_ORIGINAL": "原題"}
    assert client.patch("/api/tracks/tags", json={
        "track_ids": ids, "ops": [{"op": "set", "key": k, "values": [v]} for k, v in initial.items()],
    }).is_success
    ctx = client.get(context).json(raw=True)
    split = {"album": "LUX", "edition": "Complete Works"}
    assert ctx["edition_split"] == split
    body = {"revision": ctx["review_revision"], "matrix": True, "draft_version": ctx["version"],
            "split_edition": split}
    assert client.post(url + "/preview", json={**body, "split_edition": {**split, "album": "Other"}}).status_code == 409
    for tag in ("ALBUM", "EDITION"):
        edit = {"tag": tag, "value": "Other", "source": "manual", "track_ids": ids}
        assert client.post(url + "/preview", json={**body, "local_edits": [edit]}).status_code == 409
    preview = client.post(url + "/preview", json=body)
    assert preview.is_success, preview.text
    for row in preview.json(raw=True)["tracks"]:
        assert row["after"]["ALBUM"] == ["LUX"]
        assert row["after"]["EDITION"] == ["Complete Works"]
    assert tags_of(client, ids[0])["ALBUM"] == [initial["ALBUM"]]
    result = client.post(url + "/apply", json=body)
    assert result.is_success, result.text
    for tid in ids:
        tags = tags_of(client, tid)
        assert tags["ALBUM"] == ["LUX"] and tags["EDITION"] == ["Complete Works"]
        assert tags["ALBUM_ORIGINAL"] == ["光"] and tags["TITLE_ORIGINAL"] == ["原題"]
    assert client.post("/api/workspace/undo").is_success
    assert tags_of(client, ids[0])["ALBUM"] == [initial["ALBUM"]]
    assert "EDITION" not in tags_of(client, ids[0])


def test_custom_edition_requires_consensus_and_current_settings(client, draft):
    url, _, ids = draft
    context = url.replace("metadata-review", "normalization")

    def change(target, key, value):
        assert client.patch("/api/tracks/tags", json={
            "track_ids": target, "ops": [{"op": "set", "key": key, "values": [value]}],
        }).is_success

    def review():
        return client.get(context).json(raw=True)

    change(ids, "ALBUM", "光 [夜の版]")
    assert review()["edition_split"] is None
    settings = "/api/settings/general"
    assert client.put(settings, json={"edition_suffixes": ["夜の版"]}).is_success
    ctx = review()
    assert ctx["edition_split"] == {"album": "光", "edition": "夜の版"}
    assert client.put(settings, json={"edition_suffixes": []}).is_success
    assert client.post(url + "/preview", json={"revision": ctx["review_revision"],
                       "split_edition": ctx["edition_split"]}).status_code == 409
    change(ids[:1], "ALBUM", "LUX (Complete Works)")
    assert review()["edition_split"] is None
    change(ids, "ALBUM", "LUX (Complete Works)")
    change(ids, "ALBUMVERSION", "Deluxe")
    assert review()["edition_split"] is None
    change(ids, "EDITION", "Standard Edition")
    assert review()["edition_split"] is None
