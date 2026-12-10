"""DESIGN 18.8: disc total larger than the discs present (a decision with a one-click fix) and normalize_date."""

from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest
from conftest import wait_loaded
from sqlmodel import Session, select

from flacflow.core.providers import SEED_COMMON
from flacflow.core.rules import AlbumContext, TrackState, get_rule_type
from flacflow.core.rules.normalize_date import normalize_value
from flacflow.core.summary import disc_total_item
from flacflow.core.tiers import check_tier
from flacflow.db.models import Rule
from flacflow.db.session import alembic_config, make_engine, run_migrations
from flacflow.i18n import render

TPL = "{albumartist}/{album}/{multidisc?Disc {disc}/}{track} {title}"


def track(i: int, tags: dict | None = None, **kw) -> TrackState:
    return TrackState(
        id=i,
        filename=f"{i:02d} t.flac",
        rel_path=f"Acq/Album/{i:02d} t.flac",
        folder_name="Album",
        disc_folder=None,
        suggested_disc=kw.get("suggested_disc"),
        tags=copy.deepcopy(tags or {}),
        pictures=[],
    )


def trk(tags: dict, suggested_disc: int | None = None):
    return SimpleNamespace(current_tags=copy.deepcopy(tags), suggested_disc=suggested_disc)


def item(*tracks):
    return disc_total_item(list(tracks))


def numbering(*tracks: TrackState):
    ctx = AlbumContext(1, "Acq/Album", "Album", None, list(tracks))
    rt = get_rule_type("check_numbering")
    return rt.run(ctx, rt.params_model()).warnings


# ------------------------------------------------------------------ the check (rule level)


def test_hdtracks_case_is_a_decision_with_a_fix():
    tracks = [trk({"TRACKNUMBER": [str(n)], "DISCTOTAL": ["2"], "TOTALDISCS": ["2"]}) for n in range(1, 12)]
    w = item(*tracks)
    assert w is not None and w["total"] == 1
    assert w["message"]["code"] == "rule.disctotal_too_big"
    assert w["message"]["params"] == {"n": 1, "total": 2, "discs": "1"}
    assert render(w["message"], "it") == (
        "DISCTOTAL dice 2 dischi, ma nel workspace c'è solo il disco 1: le cartelle avranno «Disc N/». "
        "Correggi se l'album ha un solo disco."
    )
    assert render(w["message"], "en").startswith("DISCTOTAL says 2 discs, but the workspace only has disc 1")
    assert check_tier({"message": w["message"], "severity": "warning"}) == "decision"


@pytest.mark.parametrize("tags", [{"TOTALDISCS": ["3"]}, {"DISCNUMBER": ["1/2"]}])
def test_other_total_forms_are_detected(tags):
    assert item(trk({"TRACKNUMBER": ["1"], **tags})) is not None


def test_a_real_two_disc_album_has_no_warning():
    assert item(
        trk({"DISCNUMBER": ["1"], "DISCTOTAL": ["2"]}), trk({"DISCNUMBER": ["2"], "DISCTOTAL": ["2"]})
    ) is None
    # disc taken from the folder when the tag is missing
    assert item(trk({"DISCTOTAL": ["2"]}, 1), trk({"DISCTOTAL": ["2"]}, 2)) is None
    assert item(trk({"TRACKNUMBER": ["1"]})) is None  # no total at all


def test_partial_purchase_names_the_discs_present():
    w = item(*[trk({"DISCNUMBER": ["2"], "DISCTOTAL": ["2"]}) for _ in (1, 2)])
    assert w["message"]["params"]["discs"] == "2" and "il disco 2" in render(w["message"], "it")
    w = item(trk({"DISCNUMBER": ["1"], "DISCTOTAL": ["4"]}), trk({"DISCNUMBER": ["3"], "DISCTOTAL": ["4"]}))
    assert w["message"]["code"] == "rule.disctotal_too_big_many" and w["message"]["params"]["n"] == 2
    assert "i dischi 1, 3" in render(w["message"], "it") and "discs 1, 3" in render(w["message"], "en")


def test_check_numbering_no_longer_reports_a_total_above_the_discs():
    big = [track(n, {"TRACKNUMBER": [str(n)], "DISCTOTAL": ["2"]}) for n in (1, 2)]
    assert numbering(*big) == []
    small = [track(1, {"TRACKNUMBER": ["1"], "DISCNUMBER": ["1"], "DISCTOTAL": ["1"]}),
             track(2, {"TRACKNUMBER": ["1"], "DISCNUMBER": ["2"], "DISCTOTAL": ["1"]})]
    assert [x.message["code"] for x in numbering(*small)] == ["rule.disctotal_differs"]  # a smaller total stays a note


# ------------------------------------------------------------------ the fix (API)


@pytest.fixture
def hdtracks(settings, make_flac):
    d = settings.source / "Acquisti" / "HDtracks" / "Funeral For A Friend - Conduit"
    for n in range(1, 12):
        make_flac(
            d / f"{n:02d} - Track {n}.flac",
            [
                ("ARTIST", "Funeral For A Friend"), ("ALBUM", "Conduit"), ("TITLE", f"Track {n}"),
                ("TRACKNUMBER", str(n)), ("DISCTOTAL", "2"), ("TOTALDISCS", "2"),
                ("DATE", "2014-01-01T00:00:00.000Z"),
            ],
        )
    return d


def open_ws(client):
    assert client.post("/api/workspace/open", json={"path": "Acquisti"}).status_code == 202
    return wait_loaded(client)


def album(client):
    return next(a for a in client.get("/api/albums").json() if a["folder_name"].endswith("Conduit"))


def tracks_of(client, album_id):
    return client.get(f"/api/albums/{album_id}/tracks").json()["tracks"]


def preview(client, album_id):
    r = client.post("/api/template/preview", json={"template": TPL, "album_id": album_id}).json()
    return [i["path"] for i in r["items"]]


def disc_item(a):
    return [f for f in a["findings"] if f["key"] == "disc_total"]


def test_one_click_fix_is_one_undoable_changeset(client, hdtracks):
    open_ws(client)  # the DEFAULT seeded pipeline: no rule is added
    a = album(client)
    found = disc_item(a)
    assert len(found) == 1 and found[0]["tier"] == "decision"
    act = found[0]["action"]
    assert (act["type"], act["endpoint"], act["params"]) == ("apply", f"/api/albums/{a['id']}/set-disc-total", {"total": 1})
    assert act["label"] == "Imposta DISCTOTAL a 1"
    assert "DISCTOTAL dice 2 dischi" in found[0]["message"] and "solo il disco 1" in found[0]["message"]
    assert [f for f in a["findings"] if "DISCTOTAL dice" in str(f["message"])] == found  # never shown twice
    assert all("/Disc" in p for p in preview(client, a["id"]))

    r = client.post(f"/api/albums/{a['id']}/set-disc-total", json={"total": 1})
    assert r.status_code == 200, r.text
    assert r.json()["changeset"]["label"] == "Imposta DISCTOTAL a 1"
    for t in tracks_of(client, a["id"]):
        assert t["tags"]["DISCTOTAL"] == ["1"] and t["tags"]["TOTALDISCS"] == ["1"]
    assert not disc_item(album(client))
    assert not any("Disc" in p for p in preview(client, a["id"]))

    assert client.post("/api/workspace/undo").status_code == 200  # ONE undo restores everything
    for t in tracks_of(client, a["id"]):
        assert t["tags"]["DISCTOTAL"] == ["2"] and t["tags"]["TOTALDISCS"] == ["2"]
    assert len(disc_item(album(client))) == 1
    assert client.post("/api/albums/9999/set-disc-total", json={"total": 1}).status_code == 404
    assert client.post(f"/api/albums/{a['id']}/set-disc-total", json={"total": 0}).status_code == 422


def test_decision_survives_the_pipeline_and_the_fix_removes_it(client, hdtracks):
    open_ws(client)
    a = album(client)
    plan = client.post("/api/pipeline/preview", json={"album_ids": [a["id"]]}).json()
    r = client.post("/api/pipeline/apply", json={**plan, "album_ids": [a["id"]]})
    assert r.status_code == 200, r.text
    after = album(client)
    assert not after["pipeline_pending"] and len(disc_item(after)) == 1  # the pipeline does not touch DISCTOTAL
    assert client.post(f"/api/albums/{a['id']}/set-disc-total", json={"total": 1}).status_code == 200
    assert not disc_item(album(client))
    assert all(t["tags"]["DISCTOTAL"] == ["1"] for t in tracks_of(client, a["id"]))


def test_fix_rewrites_the_total_of_a_slash_discnumber(client, settings, make_flac):
    d = settings.source / "Acquisti" / "Shop" / "Solo - Album"
    for n in (1, 2):
        make_flac(d / f"{n:02d}.flac", [("ARTIST", "Solo"), ("ALBUM", "Album"), ("TITLE", f"T{n}"),
                                        ("TRACKNUMBER", str(n)), ("DISCNUMBER", "1/3")])
    open_ws(client)
    a = next(x for x in client.get("/api/albums").json() if x["folder_name"].endswith("Album"))
    assert client.post(f"/api/albums/{a['id']}/set-disc-total", json={"total": 1}).status_code == 200
    for t in tracks_of(client, a["id"]):
        assert t["tags"]["DISCNUMBER"] == ["1/1"] and t["tags"]["DISCTOTAL"] == ["1"]
        assert "TOTALDISCS" not in t["tags"]


# ------------------------------------------------------------------ normalize_date


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2014-03-07T12:34:56Z", "2014-03-07"),
        ("2014-03-07T12:34", "2014-03-07"),
        ("2014-03-07T12:34:56.789+02:00", "2014-03-07"),
        ("2014-03-07T12:34:56-0500", "2014-03-07"),
        ("2014-03-07T00:00:00.000Z", "2014-03-07"),  # midnight, but not January 1st
        ("2014-01-01T01:00:00Z", "2014-01-01"),  # January 1st, but not midnight
        ("2014/03/07", "2014-03-07"),
        ("2014.03.07", "2014-03-07"),
        ("20140307", "2014-03-07"),
        ("20141307", "20141307"),  # invalid month
        ("20140230", "20140230"),  # invalid day
        ("2014-02-30T00:00:00Z", "2014-02-30T00:00:00Z"),
        ("2014", "2014"),
        ("2014-03", "2014-03"),
        ("2014-03-07", "2014-03-07"),
        ("2014-01-01", "2014-01-01"),  # a plain date is never reduced
        ("2014/1/7", "2014/1/7"),
        ("March 2014", "March 2014"),
        ("", ""),
        ("2014-01-01T00:00", "2014"),
        ("2014-01-01T00:00:00", "2014"),
        ("2014-01-01T00:00:00.000Z", "2014"),
        ("2014-01-01T00:00:00+01:00", "2014"),
    ],
)
def test_normalize_date_values(value, expected):
    assert normalize_value(value) == expected


def test_placeholder_year_only_off_keeps_the_date():
    assert normalize_value("2014-01-01T00:00:00.000Z", False) == "2014-01-01"
    assert normalize_value("2014-06-01T00:00:00Z", False) == "2014-06-01"


def run_date(values, **params):
    rt = get_rule_type("normalize_date")
    ctx = AlbumContext(1, "A", "A", None, [track(1, values)])
    snapshot = copy.deepcopy(ctx.tracks[0].tags)
    res = rt.run(ctx, rt.params_model(**params))
    assert ctx.tracks[0].tags == snapshot  # never mutates its input
    assert res.warnings == []
    return res.tracks[0].tags


def test_normalize_date_rule_tags_multivalue_and_defaults():
    out = run_date({
        "date": ["2014-01-01T00:00:00Z", "2015-02-03T10:00:00Z", "unknown"],
        "ORIGINALDATE": ["20130405"],
        "YEAR": ["2014-03-07T10:00:00Z"],
        "TITLE": ["2014-03-07T10:00:00Z"],
    })
    assert out["date"] == ["2014", "2015-02-03", "unknown"]  # key spelling kept, value by value
    assert out["ORIGINALDATE"] == ["2013-04-05"]
    assert out["YEAR"] == ["2014-03-07T10:00:00Z"] and out["TITLE"] == ["2014-03-07T10:00:00Z"]  # not in `tags`
    assert run_date({"YEAR": ["2014/03/07"]}, tags=["year"])["YEAR"] == ["2014-03-07"]
    assert run_date({"DATE": ["2014-01-01T00:00:00Z"]}, placeholder_year_only=False)["DATE"] == ["2014-01-01"]
    assert run_date({"TITLE": ["x"]}) == {"TITLE": ["x"]}


def test_normalize_date_is_registered_and_seeded_before_the_whitelist():
    from flacflow.core.rules import describe_rule_types

    s = next(x for x in describe_rule_types() if x["type"] == "normalize_date")
    assert s["label"] and s["description"] and not s["is_check"]
    assert {f["name"]: (f["kind"], f["default"]) for f in s["fields"]} == {
        "tags": ("list[string]", ["DATE", "ORIGINALDATE"]),
        "placeholder_year_only": ("bool", True),
    }
    types = [r["type"] for r in SEED_COMMON]
    assert types.index("normalize_date") == types.index("tag_whitelist") - 1


def test_hdtracks_date_is_written_as_the_year(client, hdtracks):
    open_ws(client)
    a = album(client)
    plan = client.post("/api/pipeline/preview", json={"album_ids": [a["id"]]})
    assert plan.status_code == 200, plan.text
    diffs = [e for al in plan.json()["albums"] for d in al["tracks"] for e in d["tags"] if e["key"] == "DATE"]
    assert diffs and all(e["new"] == ["2014"] for e in diffs)


# ------------------------------------------------------------------ migration 0025


def rules_of(engine):
    with Session(engine) as s:
        rows = s.exec(select(Rule).where(Rule.pipeline == "common").order_by(Rule.position, Rule.id)).all()
        return [r.type for r in rows], [r.position for r in rows], rows


def seed_common(engine, types):
    import json

    with engine.begin() as conn:
        for pos, t in enumerate(types):
            conn.exec_driver_sql(
                "INSERT INTO rule (provider_id, pipeline, position, type, params, enabled) VALUES (NULL, 'common', ?, ?, ?, 1)",
                (pos, t, json.dumps({})),
            )
        conn.exec_driver_sql(  # a provider rule must never be touched
            "INSERT INTO rule (provider_id, pipeline, position, type, params, enabled) VALUES (NULL, 'provider', 0, 'tag_whitelist', '{}', 1)"
        )


def test_migration_0025_up_and_down(tmp_path):
    from alembic import command

    engine = make_engine(tmp_path / "old.db")
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0024")
    seed_common(engine, ["normalize_keys", "tag_whitelist", "check_required"])
    run_migrations(engine)
    types, positions, rows = rules_of(engine)
    assert types == ["normalize_keys", "normalize_date", "tag_whitelist", "check_required"]
    assert positions == [0, 1, 2, 3]
    row = rows[1]
    assert row.enabled and row.provider_id is None
    assert row.params == {"tags": ["DATE", "ORIGINALDATE"], "placeholder_year_only": True}
    with engine.begin() as conn:  # downgrade removes it and keeps positions contiguous
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0024")
    assert rules_of(engine)[0] == ["normalize_keys", "tag_whitelist", "check_required"]
    assert rules_of(engine)[1] == [0, 1, 2]
    run_migrations(engine)
    run_migrations(engine)
    assert rules_of(engine)[0].count("normalize_date") == 1
    with Session(engine) as s:  # the provider rule is still there
        assert len(s.exec(select(Rule).where(Rule.pipeline == "provider")).all()) == 1


def test_migration_0025_without_a_whitelist_goes_last_and_an_empty_common_gets_nothing(tmp_path):
    from alembic import command

    engine = make_engine(tmp_path / "nowl.db")
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0024")
    seed_common(engine, ["normalize_keys", "check_required"])
    run_migrations(engine)
    assert rules_of(engine)[0] == ["normalize_keys", "check_required", "normalize_date"]
    empty = make_engine(tmp_path / "empty.db")
    run_migrations(empty)
    assert rules_of(empty)[0] == []
