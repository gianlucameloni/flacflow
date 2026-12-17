from test_cleanup import open_ws
from test_history import set_date


def test_suspended(client, library):
    open_ws(client, "Acquisti/Nested/Rina/Blue")
    set_date(client, "Blue", "2005")
    ws = client.get("/api/workspace").json()
    key = ws["id"]
    result = client.post(f"/api/workspace/{key}/suspend", params={"name": "First"})
    assert result.status_code == 204, result.text
    saved = client.get("/api/suspended").json()[0]
    assert saved["name"] == "First"
    assert client.post("/api/workspace/open", json={"path": "Acquisti"}).status_code == 409
    assert client.get("/api/workspace").json()["status"] == "empty"
    open_ws(client, "Acquisti/OTOTOY")
    assert client.delete("/api/workspace", headers={"X-FlacFlow-Workspace": str(key)}).status_code == 409
    assert client.post(f"/api/suspended/{key}/resume", params={"saved": saved["saved"]}).status_code == 409
    assert client.delete("/api/workspace").status_code == 204
    client.app.state.manager.recover()
    result = client.post(f"/api/suspended/{key}/resume", params={"saved": saved["saved"]})
    assert result.status_code == 204, result.text
    restored = client.get("/api/workspace").json()
    assert restored["id"] == key and restored["can_undo"]
    assert client.get("/api/suspended").json() == []


def test_suspended_discard_requires_current_snapshot(client, library):
    open_ws(client, "Acquisti/OTOTOY")
    key = client.get("/api/workspace").json()["id"]
    assert client.post(f"/api/workspace/{key}/suspend").status_code == 204
    saved = client.get("/api/suspended").json()[0]
    assert client.delete(f"/api/suspended/{key}", params={"saved": "old"}).status_code == 409
    assert client.delete(f"/api/suspended/{key}", params={"saved": saved["saved"]}).status_code == 204
    open_ws(client, "Acquisti/OTOTOY")
