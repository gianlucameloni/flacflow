"""Validate mode of the online fill (DESIGN 18.19): the DIFFERS rows, the confirmation rule, apply with ``replace``."""

from __future__ import annotations

from typing import Any

import pytest
from test_cleanup import album_id, open_ws
from test_intl_titles import _quiet_network, tags_of, tids, use  # noqa: F401 - autouse fixture
from test_online_fill import (  # noqa: F401
    BARCODE,
    EXTENDED,
    MB_ID,
    edit,
    english,
    itunes_night,
    lookup,
    mb_night,
    set_schema,
)


@pytest.fixture
def night(client, library):
    open_ws(client)
    return album_id(client, "Night")


def put(client, ids, **tags: list[str]) -> None:
    for tid in ids.values():
        edit(client, tid, [{"op": "set", "key": k, "values": v} for k, v in tags.items()])


def diffs(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {r["tag"]: r for r in body["differs"]}


def test_a_confirmed_release_lists_what_looks_different_and_never_ticks_it(client, night, monkeypatch):
    ids = english(client, night, date="2015", barcode=BARCODE)  # a barcode hit is the same edition: confirmed
    put(client, ids, LABEL=["Other Label"], ALBUMARTIST=["Yuki"])
    use(monkeypatch, itunes_night(), mb_night())
    body = lookup(client, night, mode="validate")
    assert body["confirmed"] is True
    r = diffs(body)
    assert set(r) == {"DATE", "LABEL"}  # ALBUMARTIST is equal; nothing else is present
    assert (r["DATE"]["value"], r["DATE"]["severity"], r["DATE"]["reason"]) == ("2020", "warn", "year_differs")
    assert (r["LABEL"]["value"], r["LABEL"]["severity"], r["LABEL"]["current"]) == ("Moon Records", "info", ["Other Label"])
    assert all(x["ticked"] is False and x["track_ids"] == sorted(ids.values()) for x in body["differs"])
    assert "ORIGINALDATE" in {f["tag"] for f in body["fields"]}  # the missing-field proposals are still there
    assert lookup(client, night)["differs"] == []  # the plain fill never validates


def test_a_reissue_is_not_flagged_and_genre_is_never_compared(client, night, monkeypatch):
    ids = english(client, night, date="2019", barcode=BARCODE)  # 2019 = the original year at MusicBrainz
    put(client, ids, GENRE=["Rock"])
    use(monkeypatch, itunes_night(), mb_night())
    assert lookup(client, night, mode="validate")["differs"] == []
    put(client, ids, DATE=["2012"], ORIGINALDATE=["2012"])  # the album's own original year: a reissue is fine
    r = diffs(lookup(client, night, mode="validate"))
    assert set(r) == {"ORIGINALDATE"} and r["ORIGINALDATE"]["value"] == "2019-12-24"


def test_a_missing_remote_value_is_never_a_difference(client, night, monkeypatch):
    ids = english(client, night, date="2020", barcode=BARCODE)
    put(client, ids, LABEL=["Other Label"])
    mb = mb_night()

    def no_label(url: str) -> Any:
        out = mb(url)
        if isinstance(out, dict):
            out = {**out, "releases": [{k: v for k, v in x.items() if k != "label-info"} for x in out["releases"]]} if "releases" in out else {k: v for k, v in out.items() if k != "label-info"}
        return out

    use(monkeypatch, itunes_night(), no_label)
    assert "LABEL" not in diffs(lookup(client, night, mode="validate"))


def test_an_unconfirmed_low_confidence_match_shows_no_field_rows_at_all(client, night, monkeypatch):
    english(client, night, date="1999")  # the stores say 2020: only the track count agrees (low), no barcode
    use(monkeypatch, itunes_night(), mb_night())
    body = lookup(client, night, mode="validate")
    assert body["chosen"] == "itunes:77" and body["confirmed"] is False
    assert body["fields"] == [] and body["differs"] == []
    # the user says it is theirs: the rows appear
    body = lookup(client, night, mode="validate", release="itunes:77")
    assert body["confirmed"] is True and "DATE" in diffs(body)


def test_apply_replaces_a_present_value_only_when_asked(client, night, monkeypatch):
    ids = english(client, night, date="2015")
    url = f"/api/albums/{night}/online-fill/apply"
    allids = sorted(ids.values())
    plain = client.post(url, json={"edits": [{"tag": "DATE", "value": "2020-05-01", "track_ids": allids}]})
    assert plain.status_code == 200 and plain.json(raw=True)["skipped"] == len(allids)
    assert tags_of(client, ids["T11"])["DATE"] == ["2015"]  # never overwritten without replace
    before = client.get("/api/workspace").json()
    r = client.post(url, json={"edits": [{"tag": "DATE", "value": "2020-05-01", "track_ids": allids, "replace": True}]})
    assert r.status_code == 200, r.text
    assert tags_of(client, ids["T11"])["DATE"] == ["2020"]  # through tag_formats (year precision)
    assert r.json(raw=True)["tags_written"] == len(allids)
    assert client.post("/api/workspace/undo").status_code == 200  # one undo
    assert tags_of(client, ids["T11"])["DATE"] == ["2015"]
    assert client.get("/api/workspace").json()["undo_label"] == before["undo_label"]


def test_replace_needs_a_compared_tag_in_the_schema(client, night, monkeypatch):
    ids = english(client, night, date="2015")
    url = f"/api/albums/{night}/online-fill/apply"
    one = [ids["T11"]]

    def post(tag: str, value: str):
        return client.post(url, json={"edits": [{"tag": tag, "value": value, "track_ids": one, "replace": True}]})

    assert post("GENRE", "Pop").status_code == 400  # never compared: not replaceable
    assert post("TITLE", "x").status_code == 400
    assert post("DATE", "soon").status_code == 400
    set_schema(client, ["TITLE"], ["GENRE"])  # DATE is out of the schema now
    assert post("DATE", "2020").status_code == 400
    assert tags_of(client, ids["T11"])["DATE"] == ["2015"]


def test_replace_is_refused_during_an_export(client, night, monkeypatch):
    ids = english(client, night, date="2015")
    monkeypatch.setattr(client.app.state.exporter, "is_running", lambda: True)
    r = client.post(f"/api/albums/{night}/online-fill/apply", json={"edits": [{"tag": "DATE", "value": "2020", "track_ids": [ids["T11"]], "replace": True}]})
    assert r.status_code == 409 and r.json(raw=True)["detail"]["code"] == "online_fill.export_running"
    assert tags_of(client, ids["T11"])["DATE"] == ["2015"]
