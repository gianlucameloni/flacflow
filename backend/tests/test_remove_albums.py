from conftest import hash_tree
from test_export import open_ws

URL = "/api/workspace/remove-albums"


def test_remove_albums_is_scoped_and_leaves_the_purchase_untouched(client, library):
    original = hash_tree(library)
    open_ws(client)
    ws = client.get("/api/workspace").json()
    albums = client.get("/api/albums").json()
    a, b = [album["id"] for album in albums[:2]]
    body = {"workspace_id": ws["id"], "album_ids": [a]}
    preview = client.post(URL, json=body).json()
    assert preview["unexported"] == 0 and not preview["close"]
    assert client.post(URL, json={**body, "album_ids": [a, -1]}).status_code == 409
    assert client.post(URL, json={**body, "album_ids": []}).status_code == 422
    assert client.post(URL, json={**body, "workspace_id": ws["id"] + 1}).status_code == 409
    assert client.post(URL, json={**body, "album_ids": [b], "token": preview["token"]}).status_code == 409
    ids = [client.get(f"/api/albums/{aid}/tracks").json()["tracks"][0]["id"] for aid in (a, b)]
    assert client.patch("/api/tracks/tags", json={"track_ids": ids, "ops": [
        {"op": "set", "key": "TITLE", "values": ["edited"]},
    ]}).status_code == 200
    assert client.post(URL, json={**body, "token": preview["token"]}).status_code == 409
    preview = client.post(URL, json=body).json()
    assert preview["unexported"] == 1 and preview["reset_history"]
    assert client.post(URL, json={**body, "token": preview["token"]}).json() == {"removed": 1, "closed": False}
    assert client.post(URL, json={**body, "token": preview["token"]}).status_code == 409
    remaining = client.get("/api/albums").json()
    assert {row["id"] for row in remaining} == {row["id"] for row in albums} - {a}
    assert client.get(f"/api/albums/{b}/tracks").json()["tracks"][0]["tags"]["TITLE"] == ["edited"]
    assert client.get("/api/history").json()["items"] == []
    assert hash_tree(library) == original
    body["album_ids"] = [row["id"] for row in remaining]
    preview = client.post(URL, json=body).json()
    assert preview["close"] and preview["unexported"] == 1
    assert client.post(URL, json={**body, "token": preview["token"]}).json()["closed"]
    assert client.get("/api/workspace").json()["status"] == "empty"
    assert hash_tree(library) == original
    open_ws(client)
    assert len(client.get("/api/albums").json()) == len(albums)


def test_removal_rechecks_busy_state(client, library, monkeypatch):
    open_ws(client)
    body = {"workspace_id": client.get("/api/workspace").json()["id"],
            "album_ids": [client.get("/api/albums").json()[0]["id"]]}
    preview = client.post(URL, json=body).json()
    monkeypatch.setattr(client.app.state.exporter, "is_running", lambda: True)
    assert client.post(URL, json={**body, "token": preview["token"]}).status_code == 409
    assert client.get("/api/albums").json()[0]["id"] == body["album_ids"][0]


def test_unrelated_album_keeps_its_undo_history(client, library):
    open_ws(client)
    ws = client.get("/api/workspace").json()
    a, b = [album["id"] for album in client.get("/api/albums").json()[:2]]
    tid = client.get(f"/api/albums/{b}/tracks").json()["tracks"][0]["id"]
    client.patch("/api/tracks/tags", json={"track_ids": [tid], "ops": [
        {"op": "set", "key": "TITLE", "values": ["edited"]},
    ]})
    body = {"workspace_id": ws["id"], "album_ids": [a]}
    preview = client.post(URL, json=body).json()
    assert not preview["reset_history"]
    assert client.post(URL, json={**body, "token": preview["token"]}).status_code == 200
    assert client.post("/api/workspace/undo").status_code == 200
    assert client.get(f"/api/albums/{b}/tracks").json()["tracks"][0]["tags"]["TITLE"] != ["edited"]


def test_last_album_worker_can_finish_before_close(client, library, monkeypatch):
    import threading

    from flacflow.core import overlay

    open_ws(client)
    ws = client.get("/api/workspace").json()
    body = {"workspace_id": ws["id"], "album_ids": [a["id"] for a in client.get("/api/albums").json()]}
    preview = client.post(URL, json=body).json()
    integrity = client.app.state.integrity
    cancel = integrity.cancel
    finished = threading.Event()

    def finalizer():
        with overlay.MUTATION_LOCK:
            finished.set()

    def stop():
        if not finished.is_set():
            worker = threading.Thread(target=finalizer, daemon=True)
            worker.start()
            assert finished.wait(2)
            worker.join()
        cancel()

    monkeypatch.setattr(integrity, "cancel", stop)
    assert client.post(URL, json={**body, "token": preview["token"]}).json()["closed"]
    assert finished.is_set()
