from __future__ import annotations

import pytest
from conftest import hash_tree, jpeg_bytes
from test_cleanup import do_cleanup, open_ws
from test_export import plan, run_export


def preview(client, mode="tags"):
    r = client.post("/api/workspace/grouping/preview", json={"mode": mode})
    assert r.status_code == 200, r.text
    return r.json(raw=True)


def apply(client, result):
    return client.post("/api/workspace/grouping", json={"mode": result["mode"], "token": result["token"]})


def albums(client):
    return client.get("/api/albums").json()


def placement(client):
    return {t["id"]: (t["album_id"], t["position"], t["tags"]) for t in client.get("/api/tracks").json()["tracks"]}


def write(make_flac, path, title, *, artist="Band", album_artist="Band", **more):
    tags = {"ALBUM": title, "TITLE": path.stem, "ARTIST": artist, "ALBUMARTIST": album_artist, "TRACKNUMBER": "1", **more}
    return make_flac(path, [(k, v) for k, v in tags.items() if v is not None])


@pytest.fixture
def bundle(client, settings, make_flac):
    root = settings.source / "Acquisti"
    write(make_flac, root / "Bundle/CD1/01.flac", "Écho", artist="Guest", DISCNUMBER="1")
    write(make_flac, root / "Bundle/CD2/02.flac", "e\u0301CHO", album_artist=None, DISCNUMBER="2")
    write(make_flac, root / "Bundle/CD2/03.flac", "Reissue", DISCNUMBER="2", TRACKNUMBER="2")
    write(make_flac, root / "Other/01.flac", "Écho")
    (root / "Bundle/cover.jpg").write_bytes(jpeg_bytes())
    open_ws(client)
    return root


def test_preview_apply_undo_redo_and_restore_folder(client, bundle):
    start = placement(client)
    [batch, other] = albums(client)
    provider = client.get("/api/providers").json()["providers"][0]["id"]
    r = client.post("/api/albums/assign-provider", json={"album_ids": [batch["id"]], "provider_id": provider})
    assert r.status_code == 200, r.text
    before_disk = hash_tree(bundle)
    by_folder = preview(client, "folder")
    assert not by_folder["changed"] and by_folder["before"] == by_folder["after"] == 2
    assert apply(client, by_folder).json()["changeset"] is None

    by_tags = preview(client)
    assert by_tags["changed"] and by_tags["before"] == 2 and by_tags["after"] == 3
    assert by_tags["warnings"] == []
    assert by_tags["folders"][0]["path"] == "Acquisti/Bundle"
    assert sorted(len(g["tracks"]) for g in by_tags["folders"][0]["groups"]) == [1, 2]
    assert placement(client) == start
    assert apply(client, by_tags).status_code == 200
    split = placement(client)
    new_groups = [a for a in albums(client) if a["folder_rel"] == "Acquisti/Bundle"]
    assert sorted(a["track_count"] for a in new_groups) == [1, 2]
    assert all(a["cover"] == "file" and a["provider_id"] == provider for a in new_groups)
    assert len({a["id"] for a in [*new_groups, other]}) == 3
    assert {tid: row[2] for tid, row in split.items()} == {tid: row[2] for tid, row in start.items()}

    repeat = preview(client)
    assert not repeat["changed"] and apply(client, repeat).json()["changeset"] is None
    assert client.post("/api/workspace/undo").status_code == 200
    assert placement(client) == start
    assert client.post("/api/workspace/redo").status_code == 200
    assert placement(client) == split
    reset = preview(client, "folder")
    assert reset["changed"] and reset["after"] == 2
    assert apply(client, reset).status_code == 200
    [restored] = [a for a in albums(client) if a["folder_rel"] == "Acquisti/Bundle"]
    assert restored["disc_count"] == 2 and restored["track_count"] == 3
    assert not preview(client, "folder")["changed"]
    assert hash_tree(bundle) == before_disk


@pytest.mark.parametrize("missing_id", [False, True])
def test_release_tags_split_complete_ids_but_leave_unclear_editions_together(client, settings, make_flac, missing_id):
    root = settings.source / "Acquisti/Box"
    for i, rid in enumerate(("e9a1f92a-4666-4f2c-9a18-7539a7f64d40", "fdd06f88-b853-43c6-b2f4-4a8196e821c8", None)):
        if rid or missing_id:
            write(make_flac, root / f"{i}.flac", "Same", MUSICBRAINZ_ALBUMID=rid)
    open_ws(client)
    draft = preview(client)
    if missing_id:
        assert not draft["changed"]
        assert draft["warnings"][0]["message"]["code"] == "album_grouping.release_unclear"
    else:
        assert draft["changed"] and draft["after"] == 2


def test_compilations_stay_together_with_different_track_artists(client, settings, make_flac):
    root = settings.source / "Acquisti/Compilation"
    for i, artist in enumerate(("A", "B")):
        write(make_flac, root / f"{i}.flac", "Collection", artist=artist, album_artist=None, COMPILATION="1")
    write(make_flac, root / "2.flac", "Different title")
    open_ws(client)
    draft = preview(client)
    assert draft["changed"] and not draft["warnings"]
    assert sorted(len(g["tracks"]) for g in draft["folders"][0]["groups"]) == [1, 2]


def test_stale_preview_refuses_apply_and_ambiguous_folder_keeps_its_groups(client, bundle):
    old = preview(client)
    tid = next(iter(placement(client)))
    r = client.patch("/api/tracks/tags", json={"track_ids": [tid], "ops": [{"op": "remove", "key": "ALBUM"}]})
    assert r.status_code == 200
    assert apply(client, old).json(raw=True)["detail"]["code"] == "album_grouping.stale"
    draft = preview(client)
    assert not draft["changed"] and draft["after"] == 2
    assert draft["warnings"][0]["message"]["code"] == "album_grouping.album_unclear"


def test_tag_grouping_unwinds_cross_folder_merge_even_with_incomplete_tags(client, bundle):
    [batch, other] = albums(client)
    tid = client.get(f"/api/albums/{batch['id']}/tracks").json()["tracks"][0]["id"]
    assert client.patch("/api/tracks/tags", json={"track_ids": [tid], "ops": [{"op": "remove", "key": "ALBUM"}]}).status_code == 200
    assert client.post("/api/albums/merge", json={"album_ids": [batch["id"]], "target_id": other["id"]}).status_code == 200
    merged = placement(client)
    draft = preview(client)
    assert draft["changed"] and draft["before"] == 1 and draft["after"] == 2
    assert draft["warnings"][0]["path"] == "Acquisti/Bundle"
    assert apply(client, draft).status_code == 200
    restored = placement(client)
    assert sorted(a["track_count"] for a in albums(client)) == [1, 3]
    assert client.post("/api/workspace/undo").status_code == 200 and placement(client) == merged
    assert client.post("/api/workspace/redo").status_code == 200 and placement(client) == restored


def test_old_export_cannot_archive_regrouped_sources(client, bundle):
    [batch, _] = albums(client)
    run = run_export(client, plan(client, ("flac",), [batch["id"]]))
    assert run["status"] == "done" and run["totals"]["error"] == 0
    before = hash_tree(bundle)
    assert apply(client, preview(client)).status_code == 200
    review = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert review["archive"]["album_ids"] == []
    assert any(reason["kind"] == "modified" for reason in review["blocked"])
    assert hash_tree(bundle) == before


def test_original_folders_and_cover_recovered_after_partial_cleanup(client, bundle, make_flac):
    assert client.delete("/api/workspace").status_code == 204
    write(make_flac, bundle / "Finished/01.flac", "Finished")
    open_ws(client)
    [batch, finished, other] = albums(client)
    assert client.post("/api/albums/merge", json={"album_ids": [batch["id"]], "target_id": other["id"]}).status_code == 200
    run = run_export(client, plan(client, ("flac",), [finished["id"]]))
    assert do_cleanup(client, run, "keep").status_code == 200
    assert not client.get("/api/workspace").json()["can_undo"]
    draft = preview(client, "folder")
    assert draft["changed"] and draft["before"] == 1 and draft["after"] == 2
    assert apply(client, draft).status_code == 200
    [restored] = [a for a in albums(client) if a["folder_rel"] == "Acquisti/Bundle"]
    assert restored["track_count"] == 3 and restored["disc_count"] == 2 and restored["cover"] == "file"
