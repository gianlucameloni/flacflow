"""Unified album findings, Keep as is, dismissals scoped to the workspace (DESIGN 18.9)."""

from __future__ import annotations

from urllib.parse import quote

from alembic import command
from sqlalchemy import inspect
from sqlmodel import Session, select
from test_disctotal_dates import album, hdtracks, open_ws  # noqa: F401
from test_pipeline_api import albums_by_name, store  # noqa: F401

from flacflow.core import findings as F
from flacflow.core import tiers
from flacflow.core.rules import AlbumContext, TrackState, get_rule_type
from flacflow.db.models import FindingDismissal, Track
from flacflow.db.session import alembic_config, make_engine, run_migrations

URL = "/api/albums/{}/findings/{}/{}"


def dismiss(client, album_id, key, what="dismiss"):
    return client.post(URL.format(album_id, quote(key, safe=""), what))


def by_key(a):
    return {f["key"]: f for f in a["findings"]}


def test_every_finding_has_the_same_shape(client, store):  # noqa: F811
    open_ws(client)
    for a in client.get("/api/albums").json():
        keys = [f["key"] for f in a["findings"]]
        assert len(keys) == len(set(keys))
        for f in a["findings"]:
            assert {"key", "tier", "message", "scope", "count", "dismissible", "dismissed"} <= set(f)
            assert f["scope"] in ("album", "tracks") and f["tier"] in ("block", "decision", "note")
            assert f["dismissible"] == (f["tier"] != "block") and f["dismissed"] is False
            act = f.get("action")
            if act:
                assert act["type"] in ("apply", "review", "focus") and act["label"]
                assert {"apply": "endpoint", "review": "review_kind", "focus": "tag"}[act["type"]] in act
        assert a["tiers"] == tiers.count_tiers(a["findings"])


def test_summary_producer_and_focus_action(client, store):  # noqa: F811
    open_ws(client)
    f = by_key(albums_by_name(client)["Night Signals"])
    assert f["tag_missing:TRACKNUMBER"]["action"] == {
        "type": "focus", "label": "Compila TRACKNUMBER →", "tag": "TRACKNUMBER",
        "hint": "Apre il campo TRACKNUMBER nel pannello Modifica e ci porta il cursore",
    }


def test_disc_total_is_an_apply_action(client, hdtracks):  # noqa: F811
    open_ws(client)
    a = album(client)
    f = by_key(a)["disc_total"]
    assert f["tier"] == "decision" and f["scope"] == "album" and f["dismissible"]
    act = f["action"]
    assert (act["type"], act["endpoint"], act["params"]) == ("apply", f"/api/albums/{a['id']}/set-disc-total", {"total": 1})
    # the action is exactly one POST to an existing endpoint
    assert client.post(act["endpoint"], json=act["params"]).status_code == 200
    assert "disc_total" not in by_key(album(client))


def test_keep_as_is_and_restore(client, hdtracks):  # noqa: F811
    open_ws(client)
    a = album(client)
    assert a["tiers"]["decision"] >= 1
    before = a["tiers"]["decision"]
    assert dismiss(client, a["id"], "disc_total").json() == {"ok": True}
    assert dismiss(client, a["id"], "disc_total").status_code == 200  # idempotent
    a = album(client)
    f = by_key(a)["disc_total"]
    assert f["dismissed"] is True and f["action"]  # still listed, with its action
    assert a["tiers"]["decision"] == before - 1  # counted nowhere
    assert client.get(f"/api/albums/{a['id']}").json()["findings"] == a["findings"]
    assert dismiss(client, a["id"], "disc_total", "restore").json() == {"ok": True}
    a = album(client)
    assert by_key(a)["disc_total"]["dismissed"] is False and a["tiers"]["decision"] == before


def test_blocks_and_unknown_findings_cannot_be_kept(client, store):  # noqa: F811
    open_ws(client)
    night = albums_by_name(client)["Night Signals"]
    r = dismiss(client, night["id"], "tag_missing:TRACKNUMBER")
    assert r.status_code == 400
    assert dismiss(client, night["id"], "nope").status_code == 404
    assert dismiss(client, 9999, "x").status_code == 404
    assert dismiss(client, 9999, "x", "restore").status_code == 404
    assert not by_key(albums_by_name(client)["Night Signals"])["tag_missing:TRACKNUMBER"]["dismissed"]


def test_dismissal_is_per_album_and_survives_edits(client, hdtracks):  # noqa: F811
    open_ws(client)
    a = album(client)
    dismiss(client, a["id"], "disc_total")
    tid = client.get(f"/api/albums/{a['id']}/tracks").json()["tracks"][0]["id"]
    client.post("/api/tracks/edit", json={"items": [{"track_id": tid, "ops": [{"op": "set", "key": "COMMENT", "values": ["x"]}]}]})
    assert by_key(album(client))["disc_total"]["dismissed"] is True


def test_dismissals_go_with_the_workspace(client, hdtracks, settings):  # noqa: F811
    open_ws(client)
    a = album(client)
    dismiss(client, a["id"], "disc_total")
    engine = client.app.state.engine
    with Session(engine) as s:
        assert len(s.exec(select(FindingDismissal)).all()) == 1
    assert client.delete("/api/workspace").status_code == 204
    with Session(engine) as s:
        assert s.exec(select(FindingDismissal)).all() == []
    open_ws(client)  # a new workspace starts clean: nothing survives
    assert by_key(album(client))["disc_total"]["dismissed"] is False


def test_dismissals_of_albums_gone_after_a_cleanup_go_the_others_stay(client, hdtracks):  # noqa: F811
    """A partial cleanup keeps the workspace: an album still in it keeps its "Keep as is"; an album that is gone loses it."""
    from flacflow.core import cleanup

    open_ws(client)
    a = album(client)
    dismiss(client, a["id"], "disc_total")
    engine = client.app.state.engine
    with Session(engine) as s:
        ws = s.exec(select(cleanup.Workspace)).one()
        tracks = s.exec(select(Track)).all()
        cleanup._forget(s, ws, [tracks[0].id])  # the album still has tracks
        assert len(s.exec(select(FindingDismissal)).all()) == 1
        cleanup._forget(s, ws, [t.id for t in tracks[1:]])  # now the album is gone
        assert s.exec(select(FindingDismissal)).all() == []


def test_quality_findings_keys_and_actions():
    import types

    from flacflow.core import quality

    t = types.SimpleNamespace(id=3, analysis_status="done", analysis_data={"levels": {"true_peak_db": 1.5, "clipped_runs": 50}})
    got = {f["key"]: f for f in quality.level_warnings([t])}  # type: ignore[list-item]
    assert set(got) == {"true_peak", "clipping"}
    assert all(f["tier"] == "note" and f["track_ids"] == [3] and f["scope"] == "tracks" for f in got.values())
    assert F.cover_review_action()["review_kind"] == "cover"
    crop = F.crop_action([1, 2], "abc")
    assert crop["endpoint"] == "/api/tracks/pictures/crop" and crop["params"] == {"track_ids": [1, 2], "hash": "abc"}


def test_unify_offers_the_alternative_when_counts_are_near():
    def tr(i, genre):
        return TrackState(id=i, filename=f"{i}.flac", rel_path=f"A/{i}.flac", folder_name="A", disc_folder=None,
                          suggested_disc=None, tags={"GENRE": [genre]}, pictures=[])

    rt = get_rule_type("check_consistency")
    ctx = AlbumContext(1, "A", "A", None, [tr(1, "Rock"), tr(2, "Rock"), tr(3, "Rock"), tr(4, "Jazz"), tr(5, "Jazz"), tr(6, "Jazz")])
    w = rt.run(ctx, rt.params_model()).warnings[0]
    assert w.data["fix"]["values"] == ["Rock"]
    assert w.data["alternatives"] == [{"values": ["Jazz"], "count": 3}]
    fl = F.check_findings(
        type("A", (), {"id": 5})(),  # type: ignore[arg-type]
        [{"rule": "check_consistency", "message": w.message, "severity": "warning", "count": 1, "tier": "decision", "data": w.data}],
    )
    act = fl[0]["action"]
    assert fl[0]["key"] == "consistency:GENRE"
    assert act["params"] == {"tag": "GENRE", "values": ["Rock"]} and act["label"]["code"] == "finding.act.unify"
    assert [a["params"] for a in act["alternatives"]] == [{"tag": "GENRE", "values": ["Jazz"]}]
    # a clear majority offers no alternative
    ctx = AlbumContext(1, "A", "A", None, [tr(1, "Rock"), tr(2, "Rock"), tr(3, "Rock"), tr(4, "Rock"), tr(5, "Jazz")])
    assert "alternatives" not in rt.run(ctx, rt.params_model()).warnings[0].data


def test_finalize_keeps_keys_unique_and_blocks_undismissible():
    items = [F.make("a", "decision", "x"), F.make("a", "note", "y"), F.make("b", "block", "z")]
    out = F.finalize(items, {"a", "b"})
    assert [i["key"] for i in out] == ["a", "a:2", "b"]
    assert [(i["dismissible"], i["dismissed"]) for i in out] == [(True, True), (True, False), (False, False)]


def test_migration_0026_up_and_down(tmp_path):
    engine = make_engine(tmp_path / "m.db")
    run_migrations(engine)
    assert "findingdismissal" in inspect(engine).get_table_names()
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0025")
    assert "findingdismissal" not in inspect(engine).get_table_names()
    run_migrations(engine)
    assert "findingdismissal" in inspect(engine).get_table_names()
