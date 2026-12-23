from __future__ import annotations

from conftest import hash_tree, wait_loaded


def open_ws(client, path="Acquisti"):
    r = client.post("/api/workspace/open", json={"path": path})
    assert r.status_code == 202, r.text
    return wait_loaded(client)


def test_browse(client, library):
    r = client.get("/api/browse").json()
    assert [e["name"] for e in r["entries"]] == ["Acquisti"]
    assert r["entries"][0]["flac_count"] == 11  # '._' files are not counted
    r = client.get("/api/browse", params={"path": "Acquisti"}).json()
    assert {e["name"]: e["flac_count"] for e in r["entries"]} == {
        "Nested": 1,
        "OTOTOY": 4,
        "Qobuz": 6,
    }
    assert r["parent"] == ""


def test_browse_and_open_path_safety(client, library, tmp_path):
    for bad in ("..", "../x", "/etc", "Acquisti/../.."):
        assert client.get("/api/browse", params={"path": bad}).status_code == 400
        assert client.post("/api/workspace/open", json={"path": bad}).status_code == 400
    (library / "Nested" / "escape").symlink_to(tmp_path)
    assert client.get("/api/browse", params={"path": "Acquisti/Nested/escape"}).status_code == 400
    assert client.get("/api/browse", params={"path": "nope"}).status_code == 404


def test_workspace_lifecycle_and_albums(client, library):
    assert client.get("/api/workspace").json() == {"status": "empty"}
    assert client.get("/api/albums").status_code == 404
    ws = open_ws(client)
    assert not ws["warnings"], ws["warnings"]
    assert ws["status"] == "loaded" and ws["album_count"] == 3 and ws["track_count"] == 11
    assert client.post("/api/workspace/open", json={"path": "Acquisti"}).status_code == 409

    albums = {a["folder_rel"].rsplit("/", 1)[-1]: a for a in client.get("/api/albums").json()}
    night, live, blue = albums["Night"], albums["Live"], albums["Blue"]
    assert night["track_count"] == 4 and night["disc_count"] == 2
    assert live["track_count"] == 6 and live["disc_count"] == 2
    assert night["name"] == "Night" and night["artist"] == "Yuki"
    assert night["format"] == "FLAC 44.1kHz/16bit"
    assert night["cover"] == "embedded" and blue["cover"] == "file" and live["cover"] is None
    assert "no_cover" in live["warnings"] and "disc_from_folder" in live["warnings"]

    data = client.get(f"/api/albums/{live['id']}/tracks").json()
    tracks = data["tracks"]
    assert [t["disc"] for t in tracks] == [1, 1, 1, 2, 2, 2]
    assert tracks[0]["suggested_disc"] == 1 and tracks[0]["disc_folder"] == "CD1"
    assert "DISCNUMBER" not in tracks[0]["tags"]  # suggestion only, tags untouched
    blue_t = client.get(f"/api/albums/{blue['id']}/tracks").json()["tracks"][0]
    assert blue_t["tags"]["title"] == ["E=mc2"] and "artist" in blue_t["tags"]

    # covers: embedded (deduplicated) + folder file
    assert (
        client.get(f"/api/albums/{night['id']}/cover", params={"size": 64}).headers["content-type"]
        == "image/jpeg"
    )
    assert client.get(f"/api/albums/{blue['id']}/cover").status_code == 200
    assert client.get(f"/api/albums/{live['id']}/cover").status_code == 404
    pics = list((library.parent.parent / "config" / "pictures").glob("*.jpg"))
    assert len(pics) == 1  # same cover on 4 tracks stored once
    h = client.get(f"/api/albums/{night['id']}/tracks").json()["tracks"][0]["pictures"][0]
    assert h["width"] == 64 and h["mime"] == "image/jpeg"
    assert client.get(f"/api/pictures/{h['hash']}").status_code == 200
    assert client.get("/api/pictures/deadbeef").status_code == 404

    assert client.delete("/api/workspace").status_code == 204
    assert client.get("/api/workspace").json() == {"status": "empty"}
    assert not list((library.parent.parent / "config" / "pictures").glob("*"))


def test_edit_undo_redo_restore_via_api(client, library):
    open_ws(client)
    live = next(a for a in client.get("/api/albums").json() if a["name"] == "Live")
    tr = client.get(f"/api/albums/{live['id']}/tracks").json()["tracks"]
    ids = [t["id"] for t in tr[:2]]

    r = client.patch(
        "/api/tracks/tags",
        json={
            "track_ids": ids,
            "ops": [
                {"op": "set", "key": "artist", "values": ["New", "Second"]},
                {"op": "set", "key": "COMMENT", "values": ["a=b=c"]},
            ],
        },
    )
    assert r.status_code == 200 and r.json()["workspace"]["can_undo"]
    got = client.get(f"/api/albums/{live['id']}/tracks").json()["tracks"]
    assert got[0]["tags"]["ARTIST"] == ["New", "Second"] and got[0]["modified"]
    assert set(got[0]["modified_keys"]) == {"ARTIST", "COMMENT"}
    assert got[0]["original_tags"]["ARTIST"] == ["Quartet"]
    assert not got[2]["modified"]
    assert (
        next(a for a in client.get("/api/albums").json() if a["name"] == "Live")["modified_tracks"]
        == 2
    )

    assert client.post("/api/workspace/undo").status_code == 200
    got = client.get(f"/api/albums/{live['id']}/tracks").json()["tracks"]
    assert got[0]["tags"]["ARTIST"] == ["Quartet"] and not got[0]["modified"]
    assert client.post("/api/workspace/undo").status_code == 409
    w = client.post("/api/workspace/redo").json()["workspace"]
    assert w["can_undo"] and not w["can_redo"]
    assert client.post("/api/workspace/redo").status_code == 409

    r = client.post("/api/workspace/restore", json={"album_id": live["id"]})
    assert r.status_code == 200 and r.json()["changeset"]["label"].startswith("Torna all")
    assert not any(
        t["modified"] for t in client.get(f"/api/albums/{live['id']}/tracks").json()["tracks"]
    )
    client.post("/api/workspace/undo")
    assert client.get(f"/api/albums/{live['id']}/tracks").json()["tracks"][0]["modified"]
    hist = client.get("/api/history").json()
    assert [i["seq"] for i in hist["items"]] == [1, 2] and hist["cursor"] == 1

    # validation
    assert (
        client.patch(
            "/api/tracks/tags", json={"track_ids": [999999], "ops": [{"op": "remove", "key": "X"}]}
        ).status_code
        == 400
    )
    assert client.patch("/api/tracks/tags", json={"track_ids": [], "ops": []}).status_code == 422


def test_workspace_persists_across_restart(settings, library):
    from fastapi.testclient import TestClient

    from flacflow.main import create_app

    with TestClient(create_app(settings)) as c:
        open_ws(c)
        ids = [
            t["id"]
            for a in c.get("/api/albums").json()
            for t in c.get(f"/api/albums/{a['id']}/tracks").json()["tracks"]
        ]
        c.patch(
            "/api/tracks/tags",
            json={"track_ids": ids[:1], "ops": [{"op": "set", "key": "X", "values": ["1"]}]},
        )
    with TestClient(create_app(settings)) as c:
        ws = c.get("/api/workspace").json()
        assert ws["status"] == "loaded" and ws["can_undo"]
        assert c.post("/api/workspace/undo").status_code == 200


def test_sources_never_modified(client, library, settings):
    before = hash_tree(settings.source)
    open_ws(client)
    albums = client.get("/api/albums").json()
    ids = []
    for a in albums:
        client.get(f"/api/albums/{a['id']}/cover")
        ids += [t["id"] for t in client.get(f"/api/albums/{a['id']}/tracks").json()["tracks"]]
    client.patch(
        "/api/tracks/tags",
        json={
            "track_ids": ids,
            "ops": [
                {"op": "set", "key": "ARTIST", "values": ["Z"]},
                {"op": "rename", "key": "title", "new_key": "NAME"},
                {"op": "remove", "key": "album"},
            ],
        },
    )
    client.post("/api/workspace/undo")
    client.post("/api/workspace/redo")
    client.post("/api/workspace/restore", json={"track_ids": ids})
    # pipelines: assign, preview, apply (a real change), template preview, undo/redo
    assert client.post("/api/albums/assign-provider", json={"use_suggestions": True}).status_code == 200
    prev = client.post("/api/pipeline/preview", json={"album_ids": [a["id"] for a in albums]}).json()
    assert prev["changed_tracks"] > 0
    applied = client.post(
        "/api/pipeline/apply", json={"album_ids": [a["id"] for a in albums], "token": prev["token"]}
    )
    assert applied.status_code == 200
    assert client.post("/api/template/preview", json={"template": "{artist}/{title}"}).status_code == 200
    client.post("/api/workspace/undo")
    client.post("/api/workspace/redo")
    client.get("/api/browse", params={"path": "Acquisti"})
    assert client.delete("/api/workspace").status_code == 409  # unexported changes: confirm first
    assert client.delete("/api/workspace", params={"discard": "true"}).status_code == 204
    assert hash_tree(settings.source) == before


def test_sse_stream_endpoint_registered(client):
    schema = client.get("/openapi.json").json()
    assert "/api/events" in schema["paths"]


def test_version_endpoint(client):
    r = client.get("/api/version")
    assert r.status_code == 200 and r.json()["version"]
    assert client.get("/api/config").json()["version"] == r.json()["version"]


def test_build_metadata(client, settings, monkeypatch):
    from flacflow.settings import Settings

    sha = "abcdef123456" + "0" * 28
    date = "2026-12-23T12:00:00Z"
    edge = f"0.221.0-dev.3+{sha[:12]}"
    monkeypatch.setenv("FLACFLOW_VERSION", edge)
    monkeypatch.setenv("FLACFLOW_COMMIT", sha)
    monkeypatch.setenv("FLACFLOW_BUILD_DATE", date)
    build = Settings()
    settings.version = build.version
    settings.build_commit = build.build_commit
    settings.build_date = build.build_date
    data = client.get("/api/version").json()
    assert data.pop("schema_revision")
    assert data == {
        "version": edge,
        "channel": "edge",
        "base_version": "0.221.0",
        "commit": sha,
        "build_date": date,
    }
    settings.version = "0.221.0"
    assert client.get("/api/version").json()["channel"] == "stable"
    settings.version = "0.0.0-dev"
    assert client.get("/api/version").json()["channel"] == "local"


def test_config_exposes_env_only_values(client):
    cfg = client.get("/api/config").json()
    assert cfg["staging"].endswith("staging")
    assert cfg["lrclib_url"].startswith("http")
    assert isinstance(cfg["allowed_hosts"], list) and cfg["allowed_hosts"]
