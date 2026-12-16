from __future__ import annotations

import pytest
from conftest import hash_tree, wait_loaded
from fastapi.testclient import TestClient
from test_cue_import import SHEET

from flacflow.main import create_app


def open_import(client: TestClient) -> dict:
    response = client.post("/api/workspace/open", json={"path": "Imported"})
    assert response.status_code == 202, response.text
    ws = wait_loaded(client)
    assert ws["status"] == "loaded", ws
    return ws


def preview(client: TestClient, ws: dict) -> dict:
    response = client.get("/api/workspace/intl-import", params={"workspace_id": ws["id"]})
    assert response.status_code == 200, response.text
    return response.json()


def test_import_preview_restore_and_undo_across_reload(client, settings, make_flac):
    make_flac(settings.source / "Imported" / "01.flac", [
        ("Artist", "Hikaru"), ("Artist", "Sakura"),
        ("artist_original", "ひかる"), ("ARTIST_ORIGINAL", "さくら"),
        ("ALBUM", "春 [Spring]"), ("ALBUM_ORIGINAL", "春"), ("ALBUM_INTL", "Spring"),
        ("ALBUMARTIST", "Hikaru & Sakura"), ("ALBUMARTIST_ORIGINAL", "ひかる & さくら"),
        ("TITLE", "First Love"), ("TITLE_ORIGINAL", "初恋"), ("TITLE_INTL", "Different title"),
    ])
    files = hash_tree(settings.source)
    assert client.get("/api/settings/general").json()["intl_import_mode"] == "ask"
    assert client.put("/api/settings/general", json={"intl_format": "{original} [{international}]"}).is_success
    ws = open_import(client)
    assert ws["intl_import_status"] == "pending" and not ws["can_undo"]
    before = client.get("/api/tracks").json()["tracks"][0]["tags"]
    plan = preview(client, ws)
    assert preview(client, ws)["token"] == plan["token"]
    assert plan["restorable"] == plan["skipped"] == 2
    rows = {row["tag"]: row for row in plan["rows"]}
    assert rows["ARTIST"]["restored_intl"] == ["Hikaru", "Sakura"]
    assert rows["ALBUM"]["restored_intl"] == ["Spring"]
    assert rows["ALBUMARTIST"]["reason"] == "combined"
    assert rows["TITLE"]["reason"] == "conflict"
    decision = {"workspace_id": ws["id"], "action": "restore", "token": plan["token"]}
    response = client.post("/api/workspace/intl-import", json=decision)
    assert response.status_code == 200, response.text
    assert response.json()["changeset"]["seq"] == 1
    assert client.post("/api/workspace/intl-import", json=decision).status_code == 409
    track = client.get("/api/tracks").json()["tracks"][0]
    assert track["tags"] == {
        "Artist": ["ひかる", "さくら"], "ARTIST_INTL": ["Hikaru", "Sakura"],
        "ALBUM": ["春"], "ALBUM_INTL": ["Spring"],
        "ALBUMARTIST": ["Hikaru & Sakura"], "ALBUMARTIST_ORIGINAL": ["ひかる & さくら"],
        "TITLE": ["First Love"], "TITLE_ORIGINAL": ["初恋"], "TITLE_INTL": ["Different title"],
    }
    assert track["original_tags"] == before
    assert hash_tree(settings.source) == files

    # A fresh app reloads the same workspace and history, including the resolved decision.
    with TestClient(create_app(settings)) as restarted:
        restored = restarted.get("/api/workspace").json()
        assert restored["id"] == ws["id"] and restored["intl_import_status"] == "done" and restored["can_undo"]
        assert restarted.post("/api/workspace/undo").is_success
        assert restarted.get("/api/workspace").json()["intl_import_status"] == "done"
        assert restarted.get("/api/tracks").json()["tracks"][0]["tags"] == before
        assert restarted.post("/api/workspace/redo").is_success
        assert restarted.get("/api/tracks").json()["tracks"][0]["tags"] == track["tags"]


def test_import_restores_joined_artist_credit_with_corroborating_list(client, settings, make_flac):
    make_flac(settings.source / "Imported" / "01.flac", [
        ("ARTIST", "Hikaru, Sakura"), ("ARTISTS", "Hikaru"), ("ARTISTS", "Sakura"),
        ("ARTIST_ORIGINAL", "ひかる"), ("ARTIST_ORIGINAL", "さくら"),
    ])
    ws = open_import(client)
    plan = preview(client, ws)
    assert plan["restorable"] == 1 and plan["rows"][0]["restored_intl"] == ["Hikaru", "Sakura"]
    result = client.post("/api/workspace/intl-import", json={"workspace_id": ws["id"], "action": "restore", "token": plan["token"]})
    assert result.is_success, result.text
    assert client.get("/api/tracks").json()["tracks"][0]["tags"] == {
        "ARTIST": ["ひかる", "さくら"], "ARTISTS": ["ひかる", "さくら"], "ARTIST_INTL": ["Hikaru", "Sakura"],
    }


def test_import_rules_preserve_originals_until_choice_and_stale_preview_is_rejected(client, settings, make_flac):
    make_flac(settings.source / "Imported" / "01.flac", [
        ("ARTIST", "One"), ("ALBUM", "Two"), ("TITLE", "English"), ("title_original", "日本語"),
    ])
    response = client.post("/api/rules", json={
        "type": "tag_whitelist", "params": {"tags": ["ARTIST", "ALBUM", "TITLE"]},
    })
    assert response.status_code == 201, response.text
    ws = open_import(client)
    album = client.get("/api/albums").json()[0]
    params = {"album_ids": [album["id"]]}
    pipeline = client.post("/api/pipeline/preview", json=params).json()
    assert client.post("/api/pipeline/apply", json={**params, "token": pipeline["token"]}).is_success
    first = preview(client, ws)
    track = client.get("/api/tracks").json()["tracks"][0]
    assert track["tags"]["title_original"] == ["日本語"]
    response = client.post("/api/tracks/edit", json={
        "items": [{"track_id": track["id"], "ops": [{"op": "set", "key": "TITLE", "values": ["My edit"]}]}],
    })
    assert response.is_success, response.text
    decision = {"workspace_id": ws["id"], "action": "restore", "token": first["token"]}
    assert client.post("/api/workspace/intl-import", json=decision).status_code == 409
    assert preview(client, ws)["rows"][0]["reason"] == "edited"
    assert client.post("/api/workspace/intl-import", json={**decision, "action": "keep"}).is_success
    assert client.get("/api/workspace").json()["intl_import_status"] == "done"
    assert client.get("/api/tracks").json()["tracks"][0]["tags"]["TITLE"] == ["My edit"]


@pytest.mark.parametrize("mode", ["restore", "keep"])
def test_automatic_import_choice_and_settings_roundtrip(client, settings, make_flac, mode):
    make_flac(settings.source / "Imported" / "01.flac", [
        ("TITLE", "First Love"), ("TITLE_ORIGINAL", "初恋"),
        ("ALBUM", "春 (Spring)"), ("ALBUM_ORIGINAL", "春"),
        ("ARTIST", "One"), ("ARTIST", "Two"), ("ARTIST_ORIGINAL", "一"),
    ])
    assert client.put("/api/settings/general", json={"intl_import_mode": "other"}).status_code == 400
    assert client.put("/api/settings/general", json={"intl_import_mode": mode}).json()["intl_import_mode"] == mode
    backup_document = client.get("/api/settings/file").json()
    assert backup_document["general"]["intl_import_mode"] == mode
    assert client.put("/api/settings/general", json={"intl_import_mode": "ask"}).is_success
    result = client.post("/api/settings/file/import", json={"document": backup_document, "mode": "merge"})
    assert result.is_success, result.text
    assert client.get("/api/settings/general").json()["intl_import_mode"] == mode
    ws = open_import(client)
    track = client.get("/api/tracks").json()["tracks"][0]
    if mode == "keep":
        assert ws["intl_import_status"] == "done" and not ws["can_undo"]
        assert track["tags"] == track["original_tags"]
    else:
        assert ws["intl_import_status"] == "skipped" and ws["can_undo"]
        assert track["tags"]["TITLE"] == ["初恋"] and track["tags"]["TITLE_INTL"] == ["First Love"]
        assert "TITLE_ORIGINAL" not in track["tags"]
        skipped = preview(client, ws)
        assert skipped["restorable"] == 0 and skipped["skipped"] == 2
        assert {row["tag"]: row["reason"] for row in skipped["rows"]} == {"ARTIST": "multiple", "ALBUM": "combined"}
        assert client.post("/api/workspace/undo").is_success
        assert client.get("/api/tracks").json()["tracks"][0]["tags"] == track["original_tags"]


def test_cue_track_titles_cannot_be_paired_with_the_disc_images_original_title(client, settings, make_flac):
    make_flac(settings.source / "image.flac", [("TITLE_ORIGINAL", "原題"), ("TITLE_INTL", "First")])
    (settings.source / "disc.cue").write_text(SHEET, encoding="utf-8")
    assert client.put("/api/settings/general", json={"intl_import_mode": "restore"}).is_success
    assert client.post("/api/workspace/open", json={"path": "disc.cue"}).status_code == 202
    ws = wait_loaded(client)
    assert ws["status"] == "loaded" and ws["intl_import_status"] == "skipped" and not ws["can_undo"]
    assert [row["reason"] for row in preview(client, ws)["rows"]] == ["cue", "cue"]
    tracks = client.get("/api/tracks").json()["tracks"]
    assert [track["tags"]["TITLE"] for track in tracks] == [["First"], ["Second"]]


def test_restore_international_title_capitalization(client, settings, make_flac):
    make_flac(settings.source / "Imported" / "01.flac", [("TITLE", "Pure Circle"), ("TITLE_ORIGINAL", "pure circle")])
    ws = open_import(client)
    plan = preview(client, ws)
    assert plan["rows"][0]["restored_intl"] == ["Pure Circle"]
