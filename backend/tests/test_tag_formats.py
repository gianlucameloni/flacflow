"""DESIGN 18.17: the global tag formats registry, the normalize_date wrapper, the format findings and their fix."""

from __future__ import annotations

import copy

import pytest
from conftest import wait_loaded
from sqlmodel import Session, select

from flacflow.core import tag_formats as F
from flacflow.core.providers import load_book
from flacflow.core.rules import AlbumContext, TrackState, get_rule_type
from flacflow.core.rules.normalize_date import normalize_value
from flacflow.db.models import Rule

# ------------------------------------------------------------------ the registry


@pytest.mark.parametrize(
    ("tag", "precision", "value", "valid", "canonical"),
    [
        ("DATE", "year", "2014", True, "2014"),
        ("DATE", "year", "2014-03-07", False, "2014"),
        ("DATE", "year", "2014-03", False, "2014"),
        ("DATE", "year", "2014-01-01T00:00:00Z", False, "2014"),
        ("DATE", "year", "2014/03/07", False, "2014"),
        ("DATE", "year", "20140307", False, "2014"),
        ("DATE", "full", "2014", True, "2014"),
        ("DATE", "full", "2014-03-07", True, "2014-03-07"),
        ("DATE", "full", "2014-03", False, None),  # the day is unknown: nothing to invent
        ("DATE", "full", "2014-03-07T12:34:56Z", False, "2014-03-07"),
        ("DATE", "full", "2014-01-01T00:00:00Z", False, "2014"),  # a store's «year only»
        ("DATE", "full", "2014/03/07", False, "2014-03-07"),
        ("DATE", "full", "20140307", False, "2014-03-07"),
        ("DATE", "keep", "2014", True, "2014"),
        ("DATE", "keep", "2014-03", True, "2014-03"),
        ("DATE", "keep", "2014-03-07", True, "2014-03-07"),
        ("DATE", "keep", "2014-03-07T00:00:00Z", False, "2014-03-07"),
        ("DATE", "keep", "2014-01-01T00:00:00.000Z", False, "2014"),
        ("DATE", "keep", "2014.03.07", False, "2014-03-07"),
        ("DATE", "keep", "20141301", True, None),  # not a real date: not judged
        ("DATE", "keep", "unknown", True, None),
        ("DATE", "bogus", "2014-03-07", False, "2014"),  # an unknown precision is the default
        ("ORIGINALDATE", "year", "2013-04-05", True, "2013-04-05"),  # never cut to the year
        ("ORIGINALDATE", "year", "2013-04", True, "2013-04"),
        ("ORIGINALDATE", "year", "20130405", False, "2013-04-05"),
        ("ORIGINALDATE", "year", "2013-04-05T10:00:00Z", False, "2013-04-05"),
        ("ORIGINALDATE", "full", "2013-01-01T00:00:00Z", False, "2013"),
        ("TRACKNUMBER", "year", "3", True, "3"),
        ("TRACKNUMBER", "year", "03", True, "03"),  # a style choice, not an error
        ("TRACKNUMBER", "year", "3/12", False, "3"),
        ("TRACKNUMBER", "year", "03 / 12", False, "03"),
        ("TRACKNUMBER", "year", "A1", False, None),
        ("DISCNUMBER", "year", "1/2", False, "1"),
        ("DISCNUMBER", "year", "2", True, "2"),
        ("TRACKTOTAL", "year", "12", True, "12"),
        ("TRACKTOTAL", "year", "12/12", False, None),
        ("DISCTOTAL", "year", "two", False, None),
        ("COMPILATION", "year", "1", True, "1"),
        ("COMPILATION", "year", "0", True, "0"),
        ("COMPILATION", "year", "true", False, "1"),
        ("COMPILATION", "year", "Yes", False, "1"),
        ("COMPILATION", "year", "false", False, "0"),
        ("COMPILATION", "year", "no", False, "0"),
        ("COMPILATION", "year", "maybe", False, None),
        ("ISRC", "year", "GBAYE0601498", True, "GBAYE0601498"),
        ("ISRC", "year", "gbaye0601498", False, "GBAYE0601498"),
        ("ISRC", "year", "GB-AYE-06-01498", False, "GBAYE0601498"),
        ("ISRC", "year", "GBAYE06014", False, None),
        ("BARCODE", "year", "4006381333931", True, "4006381333931"),  # EAN-13
        ("BARCODE", "year", "036000291452", True, "036000291452"),  # UPC-A
        ("BARCODE", "year", "4006381333932", False, None),  # wrong check digit
        ("BARCODE", "year", "4006 3813 3393 1", False, "4006381333931"),
        ("BARCODE", "year", "12345", False, None),
        ("MUSICBRAINZ_ALBUMID", "year", "b84ee12a-09ef-421b-82de-0441a926375b", True, "b84ee12a-09ef-421b-82de-0441a926375b"),
        ("MUSICBRAINZ_TRACKID", "year", "B84EE12A-09EF-421B-82DE-0441A926375B", False, "b84ee12a-09ef-421b-82de-0441a926375b"),
        ("MUSICBRAINZ_ARTISTID", "year", "b84ee12a09ef421b82de0441a926375b", False, "b84ee12a-09ef-421b-82de-0441a926375b"),
        ("MUSICBRAINZ_RELEASEGROUPID", "year", "not-a-uuid", False, None),
    ],
)
def test_registry_table(tag, precision, value, valid, canonical):
    fmt = F.FORMATS[tag]
    assert fmt.is_valid(value, precision) is valid
    got = fmt.canonical(value, precision)
    assert got == canonical


def test_no_rule_for_style_free_tags():
    for tag in ("GENRE", "TITLE", "ARTIST", "ALBUM", "MUSICBRAINZ_ALBUMTYPE"):
        assert tag not in F.FORMATS


def test_edits_split_the_total_without_overwriting_one():
    assert F.edits_for({"TRACKNUMBER": ["3/12"]}, "tracknumber") == {"TRACKNUMBER": ["3"], "TRACKTOTAL": ["12"]}
    assert F.edits_for({"tracknumber": ["3/12"], "tracktotal": ["10"]}, "TRACKNUMBER") == {"tracknumber": ["3"]}
    assert F.edits_for({"DISCNUMBER": ["1/2"], "DISCTOTAL": [""]}, "DISCNUMBER") == {"DISCNUMBER": ["1"], "DISCTOTAL": ["2"]}
    assert F.edits_for({"TRACKNUMBER": ["3"]}, "TRACKNUMBER") == {}
    assert F.edits_for({"TRACKNUMBER": ["x/y"]}, "TRACKNUMBER") == {}  # malformed but not repairable: left alone
    assert F.edits_for({"DATE": ["2014-03-07", "2015"]}, "DATE", "year") == {"DATE": ["2014", "2015"]}


def test_precision_setting_validation():
    assert F.validate_precision("keep") == "keep"
    for bad in ("", "Year", None, 4, "month"):
        with pytest.raises(ValueError):
            F.validate_precision(bad)


# ------------------------------------------------------------------ the normalize_date wrapper


def test_wrapper_values_honour_precision_for_date_only():
    assert normalize_value("2014-03-07T12:00:00Z", True, "DATE", "year") == "2014"
    assert normalize_value("2014-03-07T12:00:00Z", True, "ORIGINALDATE", "year") == "2014-03-07"
    assert normalize_value("2014-03-07", True, "DATE", "year") == "2014"
    assert normalize_value("2014", True, "DATE", "year") == "2014"
    assert normalize_value("2014-03-07", True, "DATE", "keep") == "2014-03-07"
    assert normalize_value("2014/03/07", True, "DATE", "full") == "2014-03-07"
    assert normalize_value("2014-01-01T00:00:00Z", False, "DATE", "keep") == "2014-01-01"
    assert normalize_value("2014-01-01T00:00:00Z", True, "DATE", "keep") == "2014"


def run_date(precision, values):
    rt = get_rule_type("normalize_date")
    t = TrackState(1, "01.flac", "A/01.flac", "A", None, None, copy.deepcopy(values), [])
    return rt.run(AlbumContext(1, "A", "A", None, [t]), rt.params_model(date_precision=precision)).tracks[0].tags


def test_rule_precision_is_injected_from_the_setting_and_hidden(client):
    with Session(client.app.state.engine) as s:
        pre = {r.type: r for r in s.exec(select(Rule)).all()}["normalize_date"]
        common = {x.type: x for x in load_book(s).common}
    assert common["normalize_date"].params["date_precision"] == "year"  # the default
    assert "date_precision" not in pre.params  # the setting is global, not stored with the rule
    assert "date_precision" not in [f["name"] for f in get_rule_type("normalize_date").schema()["fields"]]
    assert client.put("/api/settings/general", json={"date_precision": "full"}).status_code == 200
    with Session(client.app.state.engine) as s:
        assert {x.type: x for x in load_book(s).common}["normalize_date"].params["date_precision"] == "full"


def test_rule_run_by_precision():
    vals = {"DATE": ["2014-03-07T10:00:00Z"], "ORIGINALDATE": ["2013-04-05T10:00:00Z"]}
    assert run_date("year", vals) == {"DATE": ["2014"], "ORIGINALDATE": ["2013-04-05"]}
    assert run_date("full", vals) == {"DATE": ["2014-03-07"], "ORIGINALDATE": ["2013-04-05"]}
    assert run_date("keep", {"DATE": ["2014-03"]}) == {"DATE": ["2014-03"]}


# ------------------------------------------------------------------ findings and the fix endpoint


@pytest.fixture
def album_dir(settings, make_flac):
    d = settings.source / "Acquisti" / "Shop" / "Solo - Album"
    for n in (1, 2, 3):
        tags = [
            ("ARTIST", "Solo"), ("ALBUM", "Album"), ("TITLE", f"T{n}"),
            ("TRACKNUMBER", f"{n}/3"), ("DATE", "2014-03-07T00:00:00Z"), ("COMPILATION", "true"),
        ]
        make_flac(d / f"{n:02d}.flac", tags)
    return d


def open_ws(client):
    assert client.post("/api/workspace/open", json={"path": "Acquisti"}).status_code == 202
    return wait_loaded(client)


def album(client):
    return next(a for a in client.get("/api/albums").json() if a["folder_name"].endswith("Album"))


def formats(a):
    return {f["key"]: f for f in a["findings"] if f["key"].startswith("format:")}


def tracks_of(client, album_id):
    return client.get(f"/api/albums/{album_id}/tracks").json()["tracks"]


def test_findings_tiers_actions_and_the_fix_is_one_undoable_changeset(client, album_dir):
    open_ws(client)  # the seeded pipeline, with or without normalize_date: the finding reads the current tags
    a = album(client)
    f = formats(a)
    assert set(f) == {"format:DATE", "format:TRACKNUMBER", "format:COMPILATION"}
    assert f["format:DATE"]["tier"] == "decision"
    assert f["format:TRACKNUMBER"]["tier"] == f["format:COMPILATION"]["tier"] == "note"
    act = f["format:DATE"]["action"]
    assert (act["type"], act["endpoint"], act["params"]) == ("apply", f"/api/albums/{a['id']}/normalize-format", {"tag": "DATE"})
    assert "2014-03-07T00:00:00Z" in f["format:DATE"]["message"] and "2014»" in f["format:DATE"]["message"]

    for tag in ("DATE", "TRACKNUMBER", "COMPILATION"):
        r = client.post(f"/api/albums/{a['id']}/normalize-format", json={"tag": tag.lower()})
        assert r.status_code == 200, r.text
    tr = tracks_of(client, a["id"])
    assert all(t["tags"]["DATE"] == ["2014"] and t["tags"]["COMPILATION"] == ["1"] for t in tr)
    assert [t["tags"]["TRACKNUMBER"] for t in tr] == [["1"], ["2"], ["3"]]
    assert all(t["tags"]["TRACKTOTAL"] == ["3"] for t in tr)
    assert not formats(album(client))

    assert client.post("/api/workspace/undo").status_code == 200  # COMPILATION only: one changeset per fix
    assert set(formats(album(client))) == {"format:COMPILATION"}
    assert client.post("/api/workspace/undo").status_code == 200
    assert client.post("/api/workspace/undo").status_code == 200
    assert set(formats(album(client))) == {"format:DATE", "format:TRACKNUMBER", "format:COMPILATION"}
    assert all(t["tags"]["DATE"] == ["2014-03-07T00:00:00Z"] for t in tracks_of(client, a["id"]))


def test_precision_changes_what_is_malformed(client, album_dir, make_flac):
    for n in (1, 2):
        make_flac(album_dir / f"{n:02d}.flac", [("ARTIST", "Solo"), ("ALBUM", "Album"), ("TITLE", f"T{n}"),
                                                ("TRACKNUMBER", str(n)), ("DATE", "2014-03-07"), ("ORIGINALDATE", "2010-05-06")])
    (album_dir / "03.flac").unlink()
    open_ws(client)
    a = album(client)
    assert set(formats(a)) == {"format:DATE"}  # year only is the default: a full date is a DECISION, ORIGINALDATE is fine
    assert client.put("/api/settings/general", json={"date_precision": "keep"}).status_code == 200
    assert not formats(album(client))
    assert client.put("/api/settings/general", json={"date_precision": "year"}).status_code == 200
    assert client.post(f"/api/albums/{a['id']}/normalize-format", json={"tag": "DATE"}).status_code == 200
    tr = tracks_of(client, a["id"])
    assert all(t["tags"]["DATE"] == ["2014"] and t["tags"]["ORIGINALDATE"] == ["2010-05-06"] for t in tr)


def test_fix_endpoint_errors(client, album_dir, monkeypatch):
    open_ws(client)
    a = album(client)
    url = f"/api/albums/{a['id']}/normalize-format"
    assert client.post("/api/albums/9999/normalize-format", json={"tag": "DATE"}).status_code == 404
    r = client.post(url, json={"tag": "GENRE"})
    assert r.status_code == 400 and r.json(raw=True)["detail"]["code"] == "format.unknown_tag"
    r = client.post(url, json={"tag": "ISRC"})  # nothing malformed there
    assert r.status_code == 409 and r.json(raw=True)["detail"]["code"] == "format.nothing_to_fix"
    assert client.post(url, json={}).status_code == 422
    monkeypatch.setattr(client.app.state.exporter, "is_running", lambda: True)
    r = client.post(url, json={"tag": "DATE"})
    assert r.status_code == 409 and r.json(raw=True)["detail"]["code"] == "format.export_running"
    assert all(t["tags"]["DATE"] == ["2014-03-07T00:00:00Z"] for t in tracks_of(client, a["id"]))


def test_works_without_the_normalize_date_rule(client, album_dir):
    open_ws(client)
    with Session(client.app.state.engine) as s:
        for r in s.exec(select(Rule).where(Rule.type == "normalize_date")).all():
            s.delete(r)
        s.commit()
    a = album(client)
    assert "format:DATE" in formats(a)
    assert client.post(f"/api/albums/{a['id']}/normalize-format", json={"tag": "DATE"}).status_code == 200
    assert "format:DATE" not in formats(album(client))


def test_settings_round_trip_and_validation(client):
    g = client.get("/api/settings/general").json()
    assert g["date_precision"] == g["default_date_precision"] == "year"
    for bad in ("Year", "", "month", 3):
        assert client.put("/api/settings/general", json={"date_precision": bad}).status_code in (400, 422), bad
    assert client.get("/api/settings/general").json()["date_precision"] == "year"
    r = client.put("/api/settings/general", json={"date_precision": "full"})
    assert r.status_code == 200 and r.json()["date_precision"] == "full"
    doc = client.get("/api/settings/file").json()
    assert doc["general"]["date_precision"] == "full"
    doc["general"]["date_precision"] = "keep"
    assert client.post("/api/settings/file/import", json={"document": doc, "mode": "merge"}).status_code == 200
    assert client.get("/api/settings/general").json()["date_precision"] == "keep"
    doc["general"]["date_precision"] = "bogus"
    assert client.post("/api/settings/file/preview", json={"document": doc, "mode": "merge"}).json()["valid"] is False
