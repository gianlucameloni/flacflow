"""GET /api/tag-coverage: per schema tag, albums complete / partial / missing (DESIGN 18.17)."""

from __future__ import annotations

from conftest import wait_loaded


def open_ws(client):
    assert client.post("/api/workspace/open", json={"path": "Acquisti"}).status_code == 202
    return wait_loaded(client)


def set_schema(client, required, recommended=()):
    r = client.put("/api/settings/general", json={"tag_schema": {"required": list(required), "recommended": list(recommended)}})
    assert r.status_code == 200, r.text


def by_tag(client):
    body = client.get("/api/tag-coverage").json()
    return body, {t["tag"]: t for t in body["tags"]}


def album_ids(client):
    return {a["folder_name"]: a["id"] for a in client.get("/api/albums").json()}


def track_ids(client, album_id):
    return [t["id"] for t in client.get(f"/api/albums/{album_id}/tracks").json()["tracks"]]


def edit(client, track_id, op):
    r = client.post("/api/tracks/edit", json={"items": [{"track_id": track_id, "ops": [op]}], "label": "t"})
    assert r.status_code == 200, r.text


def test_counts_and_order(client, library):
    open_ws(client)
    set_schema(client, ["TITLE", "DISCNUMBER"], ["GENRE", "ALBUM"])
    ids = album_ids(client)
    body, tags = by_tag(client)
    assert body["albums_total"] == 3
    assert [(t["tag"], t["level"]) for t in body["tags"]] == [
        ("TITLE", "required"),
        ("DISCNUMBER", "required"),
        ("GENRE", "recommended"),
        ("ALBUM", "recommended"),
    ]
    assert tags["TITLE"]["complete"] == 3 and tags["TITLE"]["partial"] == 0 and tags["TITLE"]["missing"] == 0
    # only Night carries DISCNUMBER
    assert tags["DISCNUMBER"]["complete"] == 1
    assert tags["DISCNUMBER"]["missing"] == 2
    assert sorted(tags["DISCNUMBER"]["album_ids_missing"]) == sorted(i for n, i in ids.items() if n != "Night")
    assert tags["GENRE"]["missing"] == 3 and tags["GENRE"]["album_ids_partial"] == []


def test_partial_blank_and_overlay(client, library):
    open_ws(client)
    set_schema(client, ["GENRE"])
    night = album_ids(client)["Night"]
    ts = track_ids(client, night)
    edit(client, ts[0], {"op": "set", "key": "GENRE", "values": ["Jazz"]})
    _, tags = by_tag(client)
    assert tags["GENRE"]["partial"] == 1 and tags["GENRE"]["album_ids_partial"] == [night]
    assert night not in tags["GENRE"]["album_ids_missing"] and tags["GENRE"]["missing"] == 2
    # a blank value does not count
    edit(client, ts[1], {"op": "set", "key": "GENRE", "values": ["  "]})
    _, tags = by_tag(client)
    assert tags["GENRE"]["partial"] == 1
    for t in ts[1:]:
        edit(client, t, {"op": "set", "key": "GENRE", "values": ["Jazz"]})
    _, tags = by_tag(client)
    assert tags["GENRE"]["complete"] == 1 and tags["GENRE"]["partial"] == 0 and tags["GENRE"]["missing"] == 2


def test_empty_schema(client, library):
    open_ws(client)
    set_schema(client, [], [])
    body, _ = by_tag(client)
    assert body == {"albums_total": 3, "tags": []}


def test_no_workspace(client):
    r = client.get("/api/tag-coverage")
    assert r.status_code == 404 and r.json(raw=True)["detail"]["code"] == "workspace.none"
