"""Grid edit endpoints (per-track ops, bulk actions), covers, album grouping."""

from __future__ import annotations

import io

import pytest
from conftest import hash_tree, jpeg_bytes, wait_loaded
from PIL import Image
from sqlmodel import Session, select

from flacflow.core import overlay
from flacflow.core.providers import SEED_COMMON, seed_providers
from flacflow.db.models import Rule
from flacflow.db.session import alembic_config, make_engine, run_migrations


def open_ws(client):
    assert client.post("/api/workspace/open", json={"path": "Acquisti"}).status_code == 202
    return wait_loaded(client)


def albums(client):
    return {a["folder_name"]: a for a in client.get("/api/albums").json()}


def tracks(client, album_id):
    return client.get(f"/api/albums/{album_id}/tracks").json()["tracks"]


def tags_by_id(client):
    return {t["id"]: t["tags"] for t in client.get("/api/tracks").json()["tracks"]}


def edit(client, items, label=None):
    return client.post("/api/tracks/edit", json={"items": items, "label": label})


def bulk(client, action, ids, params=None, preview=False):
    return client.post(
        "/api/tracks/bulk",
        json={"action": action, "track_ids": ids, "params": params or {}, "preview": preview},
    )


def history(client):
    return client.get("/api/history").json()


@pytest.fixture
def ws(client, library):
    open_ws(client)
    return client


def night(client):
    return tracks(client, albums(client)["Night"]["id"])


# ------------------------------------------------------------------ per-track ops


def test_edit_tracks_one_changeset_with_different_values(ws):
    ts = night(ws)
    items = [
        {"track_id": t["id"], "ops": [{"op": "set", "key": "TITLE", "values": [f"New {i}"]}]}
        for i, t in enumerate(ts)
    ]
    before = tags_by_id(ws)
    r = edit(ws, items, "Incolla")
    assert r.status_code == 200, r.text
    assert len(history(ws)["items"]) == 1 and history(ws)["items"][0]["label"] == "Incolla"
    now = tags_by_id(ws)
    assert [now[t["id"]]["TITLE"][0] for t in ts] == [f"New {i}" for i in range(len(ts))]
    assert ws.post("/api/workspace/undo").status_code == 200
    assert tags_by_id(ws) == before
    assert ws.post("/api/workspace/redo").status_code == 200
    assert tags_by_id(ws) == now


def test_edit_noop_records_nothing(ws):
    t = night(ws)[0]
    r = edit(ws, [{"track_id": t["id"], "ops": [{"op": "set", "key": "TITLE", "values": t["tags"]["TITLE"]}]}])
    assert r.status_code == 200 and r.json()["changeset"] is None
    assert history(ws)["items"] == []


@pytest.mark.parametrize("key", ["A=B", "café", "a~b", "", "tab\tkey", "x\x7f"])
def test_key_validation_rejects(ws, key):
    t = night(ws)[0]
    r = edit(ws, [{"track_id": t["id"], "ops": [{"op": "set", "key": key, "values": ["x"]}]}])
    assert r.status_code == 400
    r = edit(ws, [{"track_id": t["id"], "ops": [{"op": "rename", "key": "TITLE", "new_key": key}]}])
    assert r.status_code == 400
    assert history(ws)["items"] == []


def test_key_validation_accepts_printable(ws):
    t = night(ws)[0]
    r = edit(ws, [{"track_id": t["id"], "ops": [{"op": "set", "key": "MY KEY (1)", "values": ["x"]}]}])
    assert r.status_code == 200
    assert tags_by_id(ws)[t["id"]]["MY KEY (1)"] == ["x"]


def test_multivalue_roundtrip_and_semicolons(ws):
    t = night(ws)[0]
    values = ["Rock; Pop", "Jazz", "a;b"]  # a value containing "; " must survive untouched
    edit(ws, [{"track_id": t["id"], "ops": [{"op": "set", "key": "GENRE", "values": values}]}])
    assert tags_by_id(ws)[t["id"]]["GENRE"] == values
    # empty values are dropped; no values left removes the tag
    edit(ws, [{"track_id": t["id"], "ops": [{"op": "set", "key": "genre", "values": ["", "Solo"]}]}])
    assert tags_by_id(ws)[t["id"]]["GENRE"] == ["Solo"]
    edit(ws, [{"track_id": t["id"], "ops": [{"op": "set", "key": "GENRE", "values": [""]}]}])
    assert "GENRE" not in tags_by_id(ws)[t["id"]]


def test_remove_and_rename_ops(ws):
    t = night(ws)[0]
    edit(ws, [{"track_id": t["id"], "ops": [{"op": "rename", "key": "title", "new_key": "NAME"}]}])
    assert "NAME" in tags_by_id(ws)[t["id"]] and "TITLE" not in tags_by_id(ws)[t["id"]]
    edit(ws, [{"track_id": t["id"], "ops": [{"op": "remove", "key": "name"}]}])
    assert "NAME" not in tags_by_id(ws)[t["id"]]


# ------------------------------------------------------------------ bulk actions


def test_find_replace_literal_regex_preview(ws):
    ids = [t["id"] for t in night(ws)]
    r = bulk(ws, "find_replace", ids, {"tag": "TITLE", "find": "t", "replace": "X"}, preview=True)
    p = r.json()["preview"]
    assert p["matches"] == 4 and p["changed_tracks"] == 4  # case-insensitive by default: T11...
    assert history(ws)["items"] == []  # preview never records
    r = bulk(ws, "find_replace", ids, {"tag": "TITLE", "find": "t", "replace": "X", "case_sensitive": True})
    assert r.json()["changed_tracks"] == 0  # titles are "T11": uppercase T only
    r = bulk(ws, "find_replace", ids, {"tag": "TITLE", "find": r"^T(\d)(\d)$", "replace": r"$2-$1", "regex": True})
    assert r.status_code == 200 and r.json()["changed_tracks"] == 4
    assert sorted(tags_by_id(ws)[i]["TITLE"][0] for i in ids) == [
        "1-1", "1-2", "2-1", "2-2",
    ]
    # literal mode: a backslash in the replacement is not an escape
    bulk(ws, "find_replace", ids, {"tag": "ALBUM", "find": "Night", "replace": r"N\1"})
    assert {tags_by_id(ws)[i]["ALBUM"][0] for i in ids} == {r"N\1"}
    assert ws.post("/api/workspace/undo").status_code == 200
    bad = bulk(ws, "find_replace", ids, {"tag": "TITLE", "find": "(", "regex": True})
    assert bad.status_code == 400
    bad = bulk(ws, "find_replace", ids, {"tag": "TITLE", "find": "a", "replace": r"\5", "regex": True})
    assert bad.status_code == 400 or bad.json()["changed_tracks"] == 0


def test_find_replace_all_tags(ws):
    ids = [t["id"] for t in night(ws)]
    r = bulk(ws, "find_replace", ids, {"tag": "*", "find": "Yuki", "replace": "Yūki"})
    assert r.json()["changed_tracks"] == 4
    assert all(v["Artist"] == ["Yūki"] for k, v in tags_by_id(ws).items() if k in ids)


@pytest.mark.parametrize(
    ("find", "replacement", "regex"),
    [("t11", r"New\1", False), (r"^T(\d)(\d)$", "$2-$1", True), ("T11", "", False)],
)
def test_find_replace_preview_saves_an_equivalent_provider_rule(ws, find, replacement, regex):
    album_id = albums(ws)["Night"]["id"]
    ids = [t["id"] for t in night(ws)]
    params = {"tag": "TITLE", "find": find, "replace": replacement, "regex": regex}
    result = bulk(ws, "find_replace", ids, params, preview=True).json()["preview"]
    assert result["changed_tracks"] > 0
    candidate = result["provider_rule"]
    assert candidate["type"] == "tag_replace"

    provider = ws.post("/api/providers", json={"name": "Reusable", "use_common": False}).json()
    response = ws.post("/api/rules", json={**candidate, "provider_id": provider["id"]})
    assert response.status_code == 201, response.text
    preview = ws.post("/api/pipeline/test", json={"album_id": album_id, "provider_id": provider["id"]}).json()
    actual = {
        row["track_id"]: [{k: change[k] for k in ("key", "old", "new")} for change in row["tags"]]
        for row in preview["tracks"]
    }
    assert actual == {row["track_id"]: row["changes"] for row in result["items"]}
    assert history(ws)["items"] == []
    assert "provider_rule" not in bulk(ws, "find_replace", ids, {**params, "tag": "*"}, preview=True).json()["preview"]


def test_set_value_with_template_per_track(ws):
    ts = night(ws)
    ids = [t["id"] for t in ts]
    r = bulk(ws, "set_value", ids, {"tag": "COMMENT", "value": "{artist} / {title} #{track:02}"})
    assert r.status_code == 200 and r.json()["changed_tracks"] == 4
    got = tags_by_id(ws)
    assert got[ids[0]]["COMMENT"] == ["Yuki / T11 #01"]
    assert got[ids[3]]["COMMENT"] == ["Yuki / T22 #02"]
    assert len(history(ws)["items"]) == 1
    # only_if_empty skips tracks that have it; an empty template removes the tag
    r = bulk(ws, "set_value", ids, {"tag": "COMMENT", "value": "zzz", "mode": "only_if_empty"})
    assert r.json()["changed_tracks"] == 0
    assert bulk(ws, "set_value", ids, {"tag": "COMMENT", "value": ""}).json()["changed_tracks"] == 4
    assert all("COMMENT" not in tags_by_id(ws)[i] for i in ids)
    # bad template / bad key -> 400
    assert bulk(ws, "set_value", ids, {"tag": "X", "value": "{unclosed"}).status_code == 400
    assert bulk(ws, "set_value", ids, {"tag": "A=B", "value": "x"}).status_code == 400
    # a template rendering empty is skipped with a warning (never silently clears)
    p = bulk(ws, "set_value", ids, {"tag": "TITLE", "value": "{nonexistent}"}, preview=True).json()["preview"]
    assert p["changed_tracks"] == 0 and p["warnings"]


def test_case_and_rename_tag(ws):
    ids = [t["id"] for t in night(ws)]
    edit(ws, [{"track_id": i, "ops": [{"op": "set", "key": "TITLE", "values": ["the HAUNTED of mind"]}]} for i in ids])
    r = bulk(ws, "case", ids, {"tags": ["title"], "mode": "title"})
    assert r.json()["changed_tracks"] == 4
    assert tags_by_id(ws)[ids[0]]["TITLE"] == ["The Haunted of Mind"]
    r = bulk(ws, "rename_tag", ids, {"key": "TITLE", "new_key": "NAME"})
    assert r.json()["changed_tracks"] == 4 and "NAME" in tags_by_id(ws)[ids[0]]
    assert bulk(ws, "rename_tag", ids, {"key": "NAME", "new_key": "a=b"}).status_code == 400


def test_renumber_per_disc_and_per_album(ws):
    night_ids = [t["id"] for t in night(ws)]  # disc 1: 2 tracks, disc 2: 2 tracks
    live = tracks(ws, albums(ws)["Live"]["id"])
    live_ids = [t["id"] for t in live]
    # grid order: reversed Night, then Live reversed; start 10, padded, with totals
    order = [*reversed(night_ids), *reversed(live_ids)]
    r = bulk(ws, "renumber", order, {"start": 10, "pad": 3, "set_total": True})
    assert r.status_code == 200, r.text
    assert len(history(ws)["items"]) == 1
    got = tags_by_id(ws)
    # Night disc 2 (ids[3], ids[2] in grid order) -> 010, 011 ; disc 1 (ids[1], ids[0]) -> 010, 011
    assert got[night_ids[3]]["TRACKNUMBER"] == ["010"] and got[night_ids[2]]["TRACKNUMBER"] == ["011"]
    assert got[night_ids[1]]["TRACKNUMBER"] == ["010"] and got[night_ids[0]]["TRACKNUMBER"] == ["011"]
    assert got[night_ids[0]]["TRACKTOTAL"] == ["011"]
    # Live: CD1/CD2 from folder (suggested disc) are separate numbering runs
    nums = sorted(got[i]["TRACKNUMBER"][0] for i in live_ids)
    assert nums == ["010", "010", "011", "011", "012", "012"]
    # not per disc: one run per album
    bulk(ws, "renumber", night_ids, {"start": 1, "per_disc": False})
    assert [tags_by_id(ws)[i]["TRACKNUMBER"] for i in night_ids] == [["1"], ["2"], ["3"], ["4"]]
    assert ws.post("/api/workspace/undo").status_code == 200
    assert tags_by_id(ws)[night_ids[3]]["TRACKNUMBER"] == ["010"]


def test_from_filename_and_totals(ws):
    live = tracks(ws, albums(ws)["Live"]["id"])
    ids = [t["id"] for t in live]
    pat = r"^(?P<track>\d+) (?P<title>.+)$"
    p = bulk(ws, "from_filename", ids, {"pattern": pat, "mode": "overwrite"}, preview=True).json()["preview"]
    assert p["changed_tracks"] == 6
    r = bulk(ws, "from_filename", ids, {"pattern": pat, "mode": "overwrite"})
    assert r.json()["changed_tracks"] == 6
    assert {tags_by_id(ws)[i]["TITLE"][0] for i in ids} == {"x"}
    assert bulk(ws, "from_filename", ids, {"pattern": "("}).status_code == 400
    # totals: the whole album is counted even when only some tracks are selected
    r = bulk(ws, "totals", ids[:2])
    assert r.json()["changed_tracks"] == 2
    t0 = tags_by_id(ws)[ids[0]]
    assert t0["TRACKTOTAL"] == ["3"] and t0["DISCTOTAL"] == ["2"]
    assert "TRACKTOTAL" not in tags_by_id(ws)[ids[-1]]
    # existing totals are only replaced on request
    edit(ws, [{"track_id": ids[0], "ops": [{"op": "set", "key": "TRACKTOTAL", "values": ["9"]}]}])
    assert bulk(ws, "totals", ids[:1]).json()["changed_tracks"] == 0
    assert bulk(ws, "totals", ids[:1], {"overwrite": True}).json()["changed_tracks"] == 1
    assert tags_by_id(ws)[ids[0]]["TRACKTOTAL"] == ["3"]


def test_bulk_unknown_action_and_tracks(ws):
    assert ws.post("/api/tracks/bulk", json={"action": "nope", "track_ids": [1]}).status_code == 422
    assert bulk(ws, "totals", [999999]).status_code == 400


# ------------------------------------------------------------------ covers


def png_bytes():
    buf = io.BytesIO()
    Image.new("RGB", (30, 20), (0, 0, 200)).save(buf, "PNG")
    return buf.getvalue()


def upload(client, data, name="c.jpg", ctype="image/jpeg"):
    return client.post("/api/pictures/upload", files={"file": (name, data, ctype)})


def pics(client, track_id):
    for t in client.get("/api/tracks").json()["tracks"]:
        if t["id"] == track_id:
            return [(p["hash"], p["type"]) for p in t["pictures"]]
    raise AssertionError


def test_upload_validation(ws):
    r = upload(ws, jpeg_bytes((1, 2, 3), (40, 30)))
    assert r.status_code == 201 and (r.json()["width"], r.json()["height"]) == (40, 30)
    assert r.json()["mime"] == "image/jpeg"
    assert upload(ws, png_bytes(), "c.png", "image/png").json()["mime"] == "image/png"
    gif = io.BytesIO()
    Image.new("RGB", (4, 4)).save(gif, "GIF")
    assert upload(ws, gif.getvalue(), "c.gif", "image/gif").status_code == 422
    assert upload(ws, b"not an image").status_code == 422
    assert upload(ws, jpeg_bytes()[:50]).status_code == 422  # truncated
    assert upload(ws, b"").status_code == 422


def test_set_front_whole_album_remove_and_undo(ws, settings):
    ts = night(ws)
    ids = [t["id"] for t in ts]
    orig = [t["pictures"][0]["hash"] for t in ts]
    h = upload(ws, png_bytes(), "n.png", "image/png").json()["hash"]
    assert (settings.pictures_dir / f"{h}.png").is_file()
    # selection of one track, applied to the whole album: replaces the front cover
    r = ws.post("/api/tracks/pictures", json={"track_ids": ids[:1], "action": "set_front", "hash": h, "whole_album": True})
    assert r.status_code == 200 and len(history(ws)["items"]) == 1
    assert all(pics(ws, i) == [(h, 3)] for i in ids)
    # only this album changed
    live = tracks(ws, albums(ws)["Live"]["id"])
    assert all(pics(ws, t["id"]) == [] for t in live)
    # remove by hash, then remove_all, then add (type 3 back)
    ws.post("/api/tracks/pictures", json={"track_ids": ids[:2], "action": "remove", "hash": h})
    assert pics(ws, ids[0]) == [] and pics(ws, ids[2]) == [(h, 3)]
    ws.post("/api/tracks/pictures", json={"track_ids": ids, "action": "remove_all"})
    assert all(pics(ws, i) == [] for i in ids)
    ws.post("/api/tracks/pictures", json={"track_ids": ids, "action": "add", "hash": h, "pic_type": 4})
    assert pics(ws, ids[0]) == [(h, 4)]
    for _ in range(3):
        assert ws.post("/api/workspace/undo").status_code == 200
    assert pics(ws, ids[0]) == [(h, 3)]
    assert ws.post("/api/workspace/undo").status_code == 200
    assert pics(ws, ids[0]) == [(orig[0], 3)]
    assert ws.post("/api/workspace/redo").status_code == 200
    assert pics(ws, ids[0]) == [(h, 3)]
    # unknown picture
    bad = ws.post("/api/tracks/pictures", json={"track_ids": ids, "action": "set_front", "hash": "0" * 64})
    assert bad.status_code == 400


def test_import_from_folder_and_path_safety(ws, library):
    blue = albums(ws)["Blue"]
    imgs = ws.get(f"/api/albums/{blue['id']}/images").json()
    assert [i["name"] for i in imgs] == ["cover.jpg"] and imgs[0]["preferred"]
    assert ws.get("/api/source-image", params={"path": imgs[0]["path"], "size": 64}).status_code == 200
    r = ws.post("/api/pictures/import", json={"path": imgs[0]["path"]})
    assert r.status_code == 201
    t = tracks(ws, blue["id"])[0]
    assert t["pictures"] == []
    ws.post("/api/tracks/pictures", json={"track_ids": [t["id"]], "action": "set_front", "hash": r.json()["hash"]})
    assert pics(ws, t["id"]) == [(r.json()["hash"], 3)]
    # path safety: traversal, absolute, non-image, outside the workspace, hidden
    (library / "secret.jpg").write_bytes(jpeg_bytes())
    for bad in ["../secret.jpg", "/etc/passwd", "Acquisti/Nested/Rina/Blue/notes.pdf", "Acquisti/nope.jpg", ""]:
        assert ws.post("/api/pictures/import", json={"path": bad}).status_code == 422, bad
        assert ws.get("/api/source-image", params={"path": bad}).status_code == 404, bad


def test_import_limited_to_workspace_folder(client, library):
    assert client.post("/api/workspace/open", json={"path": "Acquisti/Nested"}).status_code == 202
    wait_loaded(client)
    r = client.post("/api/pictures/import", json={"path": "Acquisti/Nested/Rina/Blue/cover.jpg"})
    assert r.status_code == 201
    (library / "OTOTOY" / "Night" / "outside.jpg").write_bytes(jpeg_bytes())
    r = client.post("/api/pictures/import", json={"path": "Acquisti/OTOTOY/Night/outside.jpg"})
    assert r.status_code == 422  # a sibling folder outside the opened workspace


# ------------------------------------------------------------------ album grouping


def ordered_ids(client, album_id):
    return [t["id"] for t in tracks(client, album_id)]


def test_merge_albums_undo_redo_and_hidden(ws):
    a = albums(ws)
    night_id, live_id = a["Night"]["id"], a["Live"]["id"]
    before = {name: ordered_ids(ws, x["id"]) for name, x in a.items()}
    r = ws.post("/api/albums/merge", json={"album_ids": [night_id, live_id], "target_id": live_id})
    assert r.status_code == 200 and r.json()["album_id"] == live_id
    now = albums(ws)
    assert set(now) == {"Live", "Blue"}  # Night is hidden, not deleted
    assert now["Live"]["track_count"] == 10
    assert ws.get("/api/workspace").json()["album_count"] == 2
    assert {t["album_id"] for t in ws.get("/api/tracks").json()["tracks"]} == {live_id, now["Blue"]["id"]}
    assert ws.get(f"/api/albums/{night_id}/tracks").json()["tracks"] == []
    merged = tracks(ws, live_id)
    assert [t["position"] for t in merged] == list(range(10))
    assert history(ws)["items"][-1]["kind"] == "album"
    assert ws.post("/api/workspace/undo").status_code == 200
    back = albums(ws)
    assert set(back) == {"Night", "Live", "Blue"}
    assert {name: ordered_ids(ws, x["id"]) for name, x in back.items()} == before
    assert ws.post("/api/workspace/redo").status_code == 200
    assert set(albums(ws)) == {"Live", "Blue"}
    assert ws.post("/api/albums/merge", json={"album_ids": [live_id], "target_id": live_id}).status_code == 400
    assert ws.post("/api/albums/merge", json={"album_ids": [999], "target_id": live_id}).status_code == 400


def test_merge_keeps_target_provider(ws):
    a = albums(ws)
    prov = {p["name"]: p["id"] for p in ws.get("/api/providers").json()["providers"]}
    ws.post("/api/albums/assign-provider", json={"album_ids": [a["Night"]["id"]], "provider_id": prov["OTOTOY"]})
    ws.post("/api/albums/assign-provider", json={"album_ids": [a["Live"]["id"]], "provider_id": prov["Qobuz"]})
    ws.post("/api/albums/merge", json={"album_ids": [a["Night"]["id"]], "target_id": a["Live"]["id"]})
    assert albums(ws)["Live"]["provider_id"] == prov["Qobuz"]  # the target's provider wins


def test_move_tracks_to_existing_and_new_album(ws):
    a = albums(ws)
    night_ids = ordered_ids(ws, a["Night"]["id"])
    blue_id = a["Blue"]["id"]
    r = ws.post("/api/tracks/move", json={"track_ids": night_ids[:2], "target_album_id": blue_id})
    assert r.status_code == 200 and r.json()["album_id"] == blue_id
    assert albums(ws)["Blue"]["track_count"] == 3 and albums(ws)["Night"]["track_count"] == 2
    ws.post("/api/workspace/undo")
    assert albums(ws)["Blue"]["track_count"] == 1 and ordered_ids(ws, a["Night"]["id"]) == night_ids
    # new album: copies provider/cover_file of the source; undo hides it again
    r = ws.post("/api/tracks/move", json={"track_ids": night_ids[2:], "target_album_id": None})
    new_id = r.json()["album_id"]
    assert new_id not in {a["Night"]["id"], blue_id, a["Live"]["id"]}
    assert albums(ws)["Night"]["track_count"] == 2
    assert ws.get("/api/workspace").json()["album_count"] == 4
    assert [t["id"] for t in tracks(ws, new_id)] == night_ids[2:]
    ws.post("/api/workspace/undo")
    assert ws.get("/api/workspace").json()["album_count"] == 3
    ws.post("/api/workspace/redo")
    assert [t["id"] for t in tracks(ws, new_id)] == night_ids[2:]
    # moving into the album it is already in is a no-op
    again = ws.post("/api/tracks/move", json={"track_ids": night_ids[2:], "target_album_id": new_id})
    assert again.status_code == 200 and again.json()["changeset"] is None


# ------------------------------------------------------------------ sources untouched


def test_sources_never_modified_by_phase3_operations(client, library, settings):
    before = hash_tree(settings.source)
    open_ws(client)
    a = albums(client)
    all_ids = [t["id"] for x in a.values() for t in tracks(client, x["id"])]
    edit(client, [{"track_id": i, "ops": [{"op": "set", "key": "GENRE", "values": ["a; b", "c"]}]} for i in all_ids])
    for action, params in [
        ("set_value", {"tag": "COMMENT", "value": "{title}"}),
        ("find_replace", {"tag": "*", "find": "a", "replace": "b"}),
        ("case", {"tags": ["TITLE"], "mode": "upper"}),
        ("rename_tag", {"key": "GENRE", "new_key": "STYLE"}),
        ("renumber", {"start": 1, "set_total": True}),
        ("from_filename", {"pattern": r"^(?P<track>\d+) (?P<title>.+)$", "mode": "overwrite"}),
        ("totals", {"overwrite": True}),
    ]:
        assert bulk(client, action, all_ids, params).status_code == 200, action
        assert bulk(client, action, all_ids, params, preview=True).status_code == 200
    h = upload(client, png_bytes(), "x.png", "image/png").json()["hash"]
    imgs = client.get(f"/api/albums/{a['Blue']['id']}/images").json()
    h2 = client.post("/api/pictures/import", json={"path": imgs[0]["path"]}).json()["hash"]
    client.get("/api/source-image", params={"path": imgs[0]["path"]})
    for body in (
        {"track_ids": all_ids, "action": "set_front", "hash": h},
        {"track_ids": all_ids[:1], "action": "add", "hash": h2, "whole_album": True},
        {"track_ids": all_ids, "action": "remove", "hash": h},
        {"track_ids": all_ids, "action": "remove_all"},
    ):
        assert client.post("/api/tracks/pictures", json=body).status_code == 200
    client.post("/api/albums/merge", json={"album_ids": [x["id"] for x in a.values()], "target_id": a["Live"]["id"]})
    client.post("/api/tracks/move", json={"track_ids": all_ids[:2], "target_album_id": None})
    while client.post("/api/workspace/undo").status_code == 200:
        pass
    while client.post("/api/workspace/redo").status_code == 200:
        pass
    client.post("/api/workspace/restore", json={"track_ids": all_ids})
    assert client.delete("/api/workspace").status_code == 204
    assert hash_tree(settings.source) == before


# ------------------------------------------------------------------ migration 0003


def _common(engine):
    with Session(engine) as s:
        rules = s.exec(select(Rule).where(Rule.pipeline == "common").order_by(Rule.position, Rule.id)).all()
        return [r.type for r in rules], [r.position for r in rules]


def _seed_old(engine, common):  # noqa: ANN001, ANN202
    """Seed a database at an old revision with raw SQL: the ORM models describe the latest schema."""
    import json

    with engine.begin() as conn:
        conn.exec_driver_sql("INSERT INTO provider (name, use_common, hints, position) VALUES ('P', 1, '{}', 0)")
        for pos, r in enumerate(common):
            conn.exec_driver_sql(
                "INSERT INTO rule (provider_id, pipeline, position, type, params, enabled) "
                "VALUES (NULL, 'common', ?, ?, ?, 1)", (pos, r["type"], json.dumps(r["params"])),
            )


def test_migration_0003_on_already_seeded_db(tmp_path, monkeypatch):
    from alembic import command

    from flacflow.core import providers

    engine = make_engine(tmp_path / "old.db")
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0002")
    # Seed the older Common pipeline without compute_totals.
    old_common = [r for r in SEED_COMMON if r["type"] not in ("compute_totals", "normalize_unicode", "check_consistency", "compilation", "sort_tags", "normalize_date")]
    monkeypatch.setattr(providers, "SEED_COMMON", old_common)
    _seed_old(engine, old_common)
    assert _common(engine)[0] == ["normalize_keys", "split_total", "strip_patterns", "tag_whitelist", "check_required"]
    run_migrations(engine)  # 0003 compute_totals, 0014 normalize_unicode + check_consistency
    types, positions = _common(engine)
    assert types == [
        "normalize_unicode", "normalize_keys", "split_total", "strip_patterns", "normalize_date",
        "tag_whitelist", "compute_totals", "check_consistency", "check_required",
    ]
    assert positions == list(range(9))
    with Session(engine) as s:
        row = s.exec(select(Rule).where(Rule.type == "compute_totals")).one()
        assert row.enabled and row.params == {} and row.provider_id is None
    # idempotent: running again (or with the rule already present) changes nothing
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0002")
        command.upgrade(cfg, "head")
    assert _common(engine)[0].count("compute_totals") == 1


def test_migration_0003_fresh_db_gets_seeded_rule_once(tmp_path):
    engine = make_engine(tmp_path / "new.db")
    run_migrations(engine)  # empty Common: the migration inserts nothing
    assert _common(engine)[0] == []
    seed_providers(engine)
    assert _common(engine)[0].count("compute_totals") == 1
    assert _common(engine)[0][-4:] == ["compute_totals", "sort_tags", "check_consistency", "check_required"]


def test_migration_0014_inserts_into_existing_common_and_is_idempotent(tmp_path, monkeypatch):
    from alembic import command

    from flacflow.core import providers

    engine = make_engine(tmp_path / "old.db")
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0013")
    old = [r for r in SEED_COMMON if r["type"] not in ("normalize_unicode", "check_consistency", "compilation", "sort_tags", "normalize_date")]
    monkeypatch.setattr(providers, "SEED_COMMON", old)
    _seed_old(engine, old)
    with Session(engine) as s:  # a user-disabled rule keeps its flag; extra user rule stays in place
        r = s.exec(select(Rule).where(Rule.type == "strip_patterns")).one()
        r.enabled = False
        s.add(r)
        s.commit()
    run_migrations(engine)
    types, positions = _common(engine)
    assert types == [
        "normalize_unicode", "normalize_keys", "split_total", "strip_patterns", "normalize_date",
        "tag_whitelist", "compute_totals", "check_consistency", "check_required",
    ]
    assert positions == list(range(9))
    with Session(engine) as s:
        assert not s.exec(select(Rule).where(Rule.type == "strip_patterns")).one().enabled
        row = s.exec(select(Rule).where(Rule.type == "normalize_unicode")).one()
        assert row.enabled and row.params["spaces"] is True and row.provider_id is None
    with engine.begin() as conn:  # idempotent
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0013")
        command.upgrade(cfg, "head")
        command.upgrade(cfg, "head")
    t2, _ = _common(engine)
    assert t2.count("normalize_unicode") == 1 and t2.count("check_consistency") == 1


def test_apply_ops_validation_unit():
    assert overlay.validate_key("A B") == "A B"
    with pytest.raises(overlay.OverlayError):
        overlay.validate_key("a=b")


# ------------------------------------------------------------------ combined tag + picture changeset


def test_edit_combined_tags_and_pictures_one_changeset_and_undo(ws):
    ts = night(ws)
    ids = [t["id"] for t in ts]
    before_tags = tags_by_id(ws)
    before_pics = {i: pics(ws, i) for i in ids}
    h = upload(ws, png_bytes(), "n.png", "image/png").json()["hash"]
    n0 = len(history(ws)["items"])
    items = [
        {"track_id": ids[0], "ops": [{"op": "set", "key": "TITLE", "values": ["Zed"]}],
         "pictures": {"action": "set_front", "hash": h}},
        {"track_id": ids[1], "ops": [], "pictures": {"action": "set_front", "hash": h}},
        {"track_id": ids[2], "ops": [{"op": "set", "key": "TITLE", "values": ["Zed"]}]},
    ]
    r = edit(ws, items, "Incolla")
    assert r.status_code == 200
    assert len(history(ws)["items"]) == n0 + 1  # ONE changeset
    after = tags_by_id(ws)
    assert after[ids[0]]["TITLE"] == ["Zed"] and after[ids[2]]["TITLE"] == ["Zed"]
    assert after[ids[1]] == before_tags[ids[1]]
    assert pics(ws, ids[0]) == [(h, 3)] and pics(ws, ids[1]) == [(h, 3)]
    assert pics(ws, ids[2]) == before_pics[ids[2]]
    assert ws.post("/api/workspace/undo").status_code == 200
    assert tags_by_id(ws) == before_tags
    assert {i: pics(ws, i) for i in ids} == before_pics
    assert ws.post("/api/workspace/redo").status_code == 200
    assert pics(ws, ids[1]) == [(h, 3)] and tags_by_id(ws)[ids[0]]["TITLE"] == ["Zed"]


def test_edit_combined_remove_front_keeps_other_types_and_validates(ws):
    ids = [t["id"] for t in night(ws)]
    h = upload(ws, png_bytes(), "n.png", "image/png").json()["hash"]
    ws.post("/api/tracks/pictures", json={"track_ids": ids[:1], "action": "add", "hash": h, "pic_type": 4})
    r = edit(ws, [{"track_id": ids[0], "pictures": {"action": "remove_front"}}])
    assert r.status_code == 200
    assert pics(ws, ids[0]) == [(h, 4)]
    assert edit(ws, [{"track_id": ids[0], "ops": []}]).status_code == 422
    assert edit(ws, [{"track_id": ids[0], "pictures": {"action": "set_front", "hash": "0" * 64}}]).status_code == 400


# ------------------------------------------------------------------ migration 0006


def _mp3_cover(engine):
    from flacflow.db.models import ExportProfile

    with Session(engine) as s:
        return s.exec(select(ExportProfile).where(ExportProfile.name == "Standard")).one().mp3


@pytest.mark.parametrize("modified", [False, True])
def test_migration_0006_mp3_cover_source(tmp_path, modified):
    from alembic import command

    from flacflow.db.models import ExportProfile

    engine = make_engine(tmp_path / "old.db")
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0005")
    mp3 = {"enabled": True, "cover_mode": "max", "cover_max_px": 800 if modified else 1000, "jpeg_quality": 90}
    import json

    from sqlalchemy import text

    with engine.begin() as conn:  # raw SQL: the model has columns this old schema lacks
        for name, blob in (("Standard", mp3), ("Other", dict(mp3, cover_max_px=1000))):
            conn.execute(
                text('INSERT INTO exportprofile (name, position, flac, mp3) VALUES (:n, 0, :f, :m)'),
                {"n": name, "f": "{}", "m": json.dumps(blob)},
            )
    run_migrations(engine)
    got = _mp3_cover(engine)
    assert got["cover_mode"] == ("max" if modified else "source")
    assert got["cover_max_px"] == mp3["cover_max_px"]
    with Session(engine) as s:  # only "Standard" is considered
        assert s.exec(select(ExportProfile).where(ExportProfile.name == "Other")).one().mp3["cover_mode"] == "max"


def test_timeline_move_checks_revision_and_preserves_linear_history(ws):
    track = night(ws)[0]
    track_id = track["id"]

    def set_title(title):
        return edit(ws, [{"track_id": track_id, "ops": [
            {"op": "set", "key": "TITLE", "values": [title]},
        ]}])

    def snapshot():
        return ws.get("/api/workspace/timeline").json()

    def move(state, target):
        return ws.post("/api/workspace/timeline", json={
            "workspace_id": state["workspace_id"], "cursor": state["cursor"],
            "head_revision": state["head_revision"], "target": target,
        })

    assert snapshot()["items"] == []
    assert set_title("First").status_code == 200
    assert set_title("Second").status_code == 200
    first_branch = snapshot()
    entry = first_branch["items"][1]
    result = ws.get("/api/workspace/timeline/2", params={"revision": entry["revision"]})
    assert result.status_code == 200
    assert result.json()["items"][0]["tags"] == [
        {"kind": "changed", "key": "TITLE", "old_key": "TITLE", "old": ["First"], "new": ["Second"]},
    ]

    assert move(first_branch, 3).status_code == 409
    assert tags_by_id(ws)[track_id]["TITLE"] == ["Second"]
    assert move(first_branch, 0).status_code == 200
    assert tags_by_id(ws)[track_id]["TITLE"] == track["tags"]["TITLE"]
    assert move(first_branch, 1).status_code == 409
    assert move(snapshot(), 2).status_code == 200
    assert tags_by_id(ws)[track_id]["TITLE"] == ["Second"]

    assert ws.post("/api/workspace/undo").status_code == 200
    assert set_title("Replacement").status_code == 200
    # The new branch has the same cursor but a different revision.
    assert snapshot()["cursor"] == first_branch["cursor"]
    assert move(first_branch, 0).status_code == 409
    assert tags_by_id(ws)[track_id]["TITLE"] == ["Replacement"]
    assert ws.get("/api/workspace/timeline/2", params={"revision": entry["revision"]}).status_code == 409


def test_title_conflict_rejects_entire_edit(ws):
    first, second = night(ws)[:2]
    items = [{"track_id": t["id"], "expected_title": t["tags"]["TITLE"],
              "ops": [{"op": "set", "key": "TITLE", "values": ["Second tab"]}]} for t in (first, second)]
    assert edit(ws, [{"track_id": second["id"], "ops": [
        {"op": "set", "key": "TITLE", "values": ["First tab"]}]}]).is_success
    before = tags_by_id(ws)
    assert edit(ws, items).status_code == 409
    assert tags_by_id(ws) == before
    assert len(history(ws)["items"]) == 1


def test_album_list_reuses_only_unchanged_rule_results(ws, monkeypatch):
    from flacflow.core import pipeline_service

    run = pipeline_service.run_pipeline
    calls = []

    def count(ctx, *args, **kwargs):
        if not kwargs.get("only_checks"):
            calls.append(ctx.album_id)
        return run(ctx, *args, **kwargs)

    monkeypatch.setattr(pipeline_service, "run_pipeline", count)
    first = albums(ws)
    assert calls
    calls.clear()
    second = albums(ws)
    for name in first:
        for badge in ("pipeline_pending", "rules_fill"):
            assert second[name][badge] == first[name][badge]
    assert not calls
    aid = first["Night"]["id"]
    tid = tracks(ws, aid)[0]["id"]
    calls.clear()
    assert edit(ws, [{"track_id": tid, "ops": [{"op": "set", "key": "TITLE", "values": ["Changed"]}]}]).is_success
    albums(ws)
    assert calls == [aid]
    assert ws.post("/api/workspace/undo").is_success
    assert albums(ws)["Night"]["pipeline_pending"] == first["Night"]["pipeline_pending"]


def test_navigation_revision_cannot_hide_a_later_title_edit(ws):
    track = night(ws)[0]

    def title(value):
        return {"track_id": track["id"], "ops": [{"op": "set", "key": "TITLE", "values": [value]}]}

    assert edit(ws, [title("First")]).is_success
    assert ws.post("/api/workspace/undo").is_success
    revision = ws.post("/api/workspace/redo").json()["changeset"]["revision"]
    request = {"navigation_revision": revision,
               "items": [{**title("Queued"), "expected_title": track["tags"]["TITLE"]}]}
    assert edit(ws, [title("Another tab")]).is_success
    assert ws.post("/api/tracks/edit", json=request).status_code == 409
    assert tags_by_id(ws)[track["id"]]["TITLE"] == ["Another tab"]


def test_stale_field_blocks_whole_batch_but_allows_independent_edits(ws):
    first, second = night(ws)[:2]
    items = [{"track_id": t["id"], "expected_tags": {"comment": []},
              "ops": [{"op": "set", "key": "COMMENT", "values": ["Other tab"]}]}
             for t in (first, second)]
    assert edit(ws, [items[1]]).is_success
    before = tags_by_id(ws)
    assert edit(ws, items).status_code == 409
    patch = {"track_ids": [first["id"], second["id"]], "expected_tags": {"COMMENT": []},
             "ops": [{"op": "remove", "key": "COMMENT"}]}
    assert ws.patch("/api/tracks/tags", json=patch).status_code == 409
    assert tags_by_id(ws) == before
    assert len(history(ws)["items"]) == 1
    assert edit(ws, [{"track_id": second["id"], "expected_tags": {"X-OTHER": []},
                      "ops": [{"op": "set", "key": "X-OTHER", "values": ["New"]}]}]).is_success
    assert tags_by_id(ws)[second["id"]]["COMMENT"] == ["Other tab"]


def test_redo_checks_the_offered_revision_even_when_the_sequence_is_reused(ws):
    track_id = night(ws)[0]["id"]

    def offer(key, value):
        op = {"op": "set", "key": key, "values": [value]}
        assert edit(ws, [{"track_id": track_id, "ops": [op]}]).status_code == 200
        assert ws.post("/api/workspace/undo").status_code == 200
        return ws.get("/api/workspace").json()["redo_revision"]

    stale = offer("TITLE", "Title A")
    current = offer("DATE", "1998")
    before = tags_by_id(ws)
    assert ws.post("/api/workspace/redo", params={"expected_revision": stale}).status_code == 409
    assert tags_by_id(ws) == before
    assert ws.post("/api/workspace/redo", params={"expected_revision": current}).status_code == 200
    assert tags_by_id(ws)[track_id]["DATE"] == ["1998"]
    assert ws.get("/api/workspace").json()["redo_revision"] is None
