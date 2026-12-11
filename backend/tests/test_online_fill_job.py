"""Bulk online fill (DESIGN 18.20): the job over many albums collects proposals and writes nothing; one batch apply.

No real network: the helpers of ``test_online_fill`` / ``test_intl_titles`` replace the HTTP layer.
"""

from __future__ import annotations

import threading
import urllib.error
from typing import Any

import pytest
from conftest import wait_until
from fastapi.testclient import TestClient
from test_cleanup import album_id, open_ws
from test_intl_titles import _quiet_network, tids, use  # noqa: F401 - _quiet_network is an autouse fixture
from test_online_fill import (  # noqa: F401
    EXTENDED,
    MB_ID,
    english,
    itunes_night,
    mb_night,
    no_itunes,
    set_schema,
    tags_of,
)

from flacflow.core import online_fill as of
from flacflow.core import tags as T

URL = "/api/online-fill/job"


@pytest.fixture
def lib(client, library):
    open_ws(client)
    return client


def only_night(route):
    """The answers of ``route`` for the albums of 'Yuki', an empty answer for every other artist."""

    def r(url: str) -> Any:
        if "Yuki" in url or "Night" in url or MB_ID in url:
            return route(url)
        return {"results": []} if "itunes.apple.com" in url else {"releases": [], "artists": []}

    return r


def start(client: TestClient, **body: Any):
    return client.post(URL, json=body)


def wait_job(client: TestClient) -> dict[str, Any]:
    wait_until(lambda: not client.get(URL).json(raw=True)["running"], what="the online fill job")
    return client.get(URL).json(raw=True)


def items_by_name(job: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {i["album"]: i for i in job["items"]}


def snapshot(client: TestClient) -> list[tuple[int, dict[str, list[str]]]]:
    return [(t["id"], t["tags"]) for t in client.get("/api/tracks").json()["tracks"]]


def test_job_collects_confirmed_matches_lists_the_rest_and_writes_nothing(lib, monkeypatch):
    client = lib
    night = album_id(client, "Night")
    english(client, night)
    before = snapshot(client)
    history = client.get("/api/workspace").json()["undo_label"]
    use(monkeypatch, itunes_night(), mb_night())
    r = start(client, tags=None, album_ids=None)
    assert r.status_code == 202 and r.json()["total"] == 3  # every album lacks something of the schema
    job = wait_job(client)
    assert job["state"] == "done" and (job["done"], job["total"]) == (3, 3)
    by = items_by_name(job)
    assert by["Night"]["status"] == "matched" and by["Night"]["release"]["id"] == "itunes:77"
    tags = {f["tag"]: f for f in by["Night"]["fields"]}
    assert set(tags) == {"ORIGINALDATE", "DATE", "ALBUMARTIST", "LABEL", "GENRE"}
    assert tags["GENRE"]["ticked"] is False and tags["LABEL"]["ticked"] is True and tags["DATE"]["value"] == "2020"
    assert by["Live"]["status"] == "needs_look" and by["Live"]["reason"] == "no_match"
    assert by["Blue"]["status"] == "needs_look" and by["Blue"]["fields"] == []
    assert job["summary"] == {"matched": 1, "needs_look": 2, "proposals": 5}
    assert snapshot(client) == before and client.get("/api/workspace").json()["undo_label"] == history  # nothing written


def test_job_filters_by_tag_and_album(lib, monkeypatch):
    client = lib
    night = album_id(client, "Night")
    english(client, night)
    use(monkeypatch, itunes_night(), mb_night())
    assert start(client, tags=["genre"], album_ids=[night]).json()["total"] == 1
    job = wait_job(client)
    assert [f["tag"] for f in job["items"][0]["fields"]] == ["GENRE"] and job["tags"] == ["GENRE"]
    # an album that has the tag everywhere is not looked at
    for tid in tids(client, night).values():
        client.post("/api/tracks/edit", json={"items": [{"track_id": tid, "ops": [{"op": "set", "key": "GENRE", "values": ["Pop"]}]}]})
    r = start(client, tags=["GENRE"], album_ids=[night])
    assert r.status_code == 404 and r.json(raw=True)["detail"]["code"] == "online_fill.job_none_matching"
    assert start(client, tags=["TITLE"]).status_code == 400  # not fillable
    assert start(client, tags=["BARCODE"]).status_code == 400  # fillable, not in the schema


def test_unconfirmed_match_needs_a_look(lib, monkeypatch):
    client = lib
    night = album_id(client, "Night")
    english(client, night, date="1999-01-01")  # the stores date it 2020: low confidence
    use(monkeypatch, itunes_night(), mb_night())
    start(client, tags=["LABEL"], album_ids=[night])
    item = wait_job(client)["items"][0]
    assert item["status"] == "needs_look" and item["reason"] == "low_confidence" and item["fields"] == []
    assert item["release"]["id"] == "itunes:77"


def test_a_barcode_hit_is_confirmed(lib, monkeypatch):
    client = lib
    night = album_id(client, "Night")
    from test_online_fill import BARCODE

    english(client, night, date="1999-01-01", barcode=BARCODE)
    use(monkeypatch, itunes_night(), mb_night())
    start(client, tags=["LABEL"], album_ids=[night])
    item = wait_job(client)["items"][0]
    assert item["status"] == "matched" and item["by_barcode"] is True


def test_source_errors_do_not_stop_the_job(lib, monkeypatch):
    client = lib
    english(client, album_id(client, "Night"))
    net = use(monkeypatch, itunes_night(), mb_night())
    net.fail["itunes.apple.com"] = urllib.error.URLError("down")
    net.fail["musicbrainz.org"] = urllib.error.URLError("down")
    start(client, tags=None)
    job = wait_job(client)
    assert job["state"] == "done" and job["done"] == 3 and len(job["items"]) == 3
    assert {i["reason"] for i in job["items"]} == {"source_error"}
    assert all(i["errors"] for i in job["items"])


def test_an_exception_in_one_album_is_that_albums_error(lib, monkeypatch):
    client = lib
    use(monkeypatch)
    real = of.lookup
    calls = []

    def boom(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("bad")
        return real(*a, **k)

    monkeypatch.setattr(of, "lookup", boom)
    start(client, tags=["GENRE"])
    job = wait_job(client)
    assert job["state"] == "done" and len(job["items"]) == 3
    assert job["items"][0]["reason"] == "source_error"


def test_progress_cancel_and_busy(lib, monkeypatch):
    client = lib
    gate = threading.Event()
    entered = threading.Event()
    real = of.lookup

    def slow(*a, **k):
        entered.set()
        gate.wait(10)
        return real(*a, **k)

    use(monkeypatch)
    monkeypatch.setattr(of, "lookup", slow)
    assert start(client, tags=["GENRE"]).status_code == 202
    assert entered.wait(10)
    st = client.get(URL).json(raw=True)
    assert st["running"] is True and st["state"] == "running" and st["total"] == 3 and st["current"]
    r = start(client, tags=["GENRE"])
    assert r.status_code == 409 and r.json(raw=True)["detail"]["code"] == "online_fill.job_busy"
    assert client.post(URL + "/cancel").json()["cancelling"] is True
    gate.set()
    job = wait_job(client)
    assert job["state"] == "cancelled" and job["done"] == 1 and len(job["items"]) == 1
    assert client.post(URL + "/cancel").json()["cancelling"] is False


def test_refused_while_an_export_or_cleanup_runs(lib, monkeypatch):
    client = lib
    monkeypatch.setattr(client.app.state.exporter, "is_running", lambda: True)
    r = start(client, tags=["GENRE"])
    assert r.status_code == 409 and r.json(raw=True)["detail"]["code"] == "online_fill.job_other_running"
    monkeypatch.undo()
    monkeypatch.setattr(client.app.state.cleanup, "is_running", lambda: True)
    assert start(client, tags=["GENRE"]).status_code == 409


def test_results_are_cleared_when_the_workspace_closes(lib, monkeypatch):
    client = lib
    english(client, album_id(client, "Night"))
    use(monkeypatch, itunes_night(), mb_night())
    start(client, tags=["GENRE"])
    assert wait_job(client)["items"]
    assert client.delete("/api/workspace", params={"discard": "true"}).status_code == 204
    open_ws(client)
    job = client.get(URL).json(raw=True)
    assert job["state"] == "idle" and job["items"] == [] and job["total"] == 0


def edits_of(client: TestClient, album: int, tag: str, value: str, ids: list[int] | None = None, source: str = "itunes"):
    ids = ids if ids is not None else sorted(tids(client, album).values())
    return {"album_id": album, "tag": tag, "value": value, "track_ids": ids, "source": source}


def test_batch_apply_is_one_changeset_undoable_and_never_overwrites(lib, monkeypatch):
    client = lib
    night, live = album_id(client, "Night"), album_id(client, "Live")
    ids = english(client, night)
    keep = ids["T11"]
    client.post("/api/tracks/edit", json={"items": [{"track_id": keep, "ops": [{"op": "set", "key": "LABEL", "values": ["Mine"]}]}]})
    before = client.get("/api/workspace").json()
    r = client.post(URL + "/apply", json={"edits": [
        edits_of(client, night, "LABEL", "Moon Records", source="musicbrainz"),
        edits_of(client, night, "GENRE", "Pop"),
        edits_of(client, live, "GENRE", "Jazz"),
    ]})
    assert r.status_code == 200, r.text
    raw = r.json(raw=True)
    assert raw["changeset"]["label"]["code"] == "cs.online_fill"
    assert raw["tags_written"] == 3 + 4 + 6 and raw["skipped"] == 1
    assert tags_of(client, keep)["LABEL"] == ["Mine"]
    assert tags_of(client, ids["T12"])["LABEL"] == ["Moon Records"] and tags_of(client, ids["T12"])["GENRE"] == ["Pop"]
    live_ids = tids(client, live)
    assert all(tags_of(client, t)["GENRE"] == ["Jazz"] for t in live_ids.values())
    assert client.post("/api/workspace/undo").status_code == 200  # ONE undo for the whole batch
    assert client.get("/api/workspace").json()["undo_label"] == before["undo_label"]
    assert T.find_key(tags_of(client, ids["T12"]), "GENRE") is None
    assert all(T.find_key(tags_of(client, t), "GENRE") is None for t in live_ids.values())
    assert tags_of(client, keep)["LABEL"] == ["Mine"]


def test_batch_apply_guards(lib, monkeypatch):
    client = lib
    night, live = album_id(client, "Night"), album_id(client, "Live")
    ids = english(client, night)
    one = [ids["T11"]]

    def post(tag: str, value: str, album: int = night, tracks: list[int] = one):
        return client.post(URL + "/apply", json={"edits": [{"album_id": album, "tag": tag, "value": value, "track_ids": tracks}]})

    assert post("BARCODE", "4006381333931").json(raw=True)["detail"]["code"] == "online_fill.tag_invalid"  # not in the schema
    assert post("TITLE", "x").status_code == 400
    assert post("DATE", "soon").status_code == 400 and post("GENRE", " ").status_code == 400
    assert post("GENRE", "Pop", album=live).status_code == 400  # the track is not in that album
    assert post("GENRE", "Pop", tracks=[999999]).status_code == 400
    assert client.post(URL + "/apply", json={"edits": []}).status_code == 422
    # one bad edit refuses the whole batch: nothing is written
    r = client.post(URL + "/apply", json={"edits": [
        {"album_id": night, "tag": "GENRE", "value": "Pop", "track_ids": one},
        {"album_id": night, "tag": "DATE", "value": "soon", "track_ids": one},
    ]})
    assert r.status_code == 400 and T.find_key(tags_of(client, ids["T11"]), "GENRE") is None
    set_schema(client, ["TITLE"], [*EXTENDED])
    assert post("DATE", "2020").status_code == 400  # no longer in the schema
    assert post("BARCODE", "4006 3813 33931").status_code == 200
    assert tags_of(client, ids["T11"])["BARCODE"] == ["4006381333931"]  # written canonical
    monkeypatch.setattr(client.app.state.exporter, "is_running", lambda: True)
    r = post("GENRE", "Pop")
    assert r.status_code == 409 and r.json(raw=True)["detail"]["code"] == "online_fill.export_running"


def test_applied_proposals_leave_the_results(lib, monkeypatch):
    client = lib
    night = album_id(client, "Night")
    english(client, night)
    use(monkeypatch, itunes_night(), mb_night())
    start(client, tags=["GENRE", "LABEL"], album_ids=[night])
    item = wait_job(client)["items"][0]
    label = next(f for f in item["fields"] if f["tag"] == "LABEL")
    r = client.post(URL + "/apply", json={"edits": [{"album_id": night, "tag": "LABEL", "value": label["value"], "track_ids": label["track_ids"], "source": "musicbrainz"}]})
    assert r.status_code == 200
    left = client.get(URL).json(raw=True)["items"][0]["fields"]
    assert [f["tag"] for f in left] == ["GENRE"]
