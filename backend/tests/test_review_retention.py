import time

from conftest import hash_tree
from fastapi.testclient import TestClient
from test_cleanup import export
from test_export import account_for_versions, open_ws, std_profile
from test_integrity import wait_integrity
from test_shared_reviews import finished

from flacflow.core.review_store import ReviewStore
from flacflow.main import create_app

GENERAL = "/api/settings/general"
MINUTES = "review_retention_minutes"


def test_reopen_after_restart_and_reduce_retention(settings, library):
    headers = {"X-Preview-Id": "overnight"}
    with TestClient(create_app(settings)) as client:
        assert client.get(GENERAL).json()[MINUTES] == 1440
        for bad in (14, 10081, 60.5, True, "15"):
            assert client.put(GENERAL, json={MINUTES: bad}).status_code == 422
        open_ws(client)
        account_for_versions(client)
        wait_integrity(client)
        body = {"profile_id": std_profile(client)["id"], "destinations": ["flac"]}
        preview = client.post("/api/export/plan", json=body, headers=headers).json()
        job = client.post("/api/export/plan/audit?background=true",
                          json={**body, "token": preview["token"]}).json()
        report = finished(client, job["id"])
        assert report["status"] == "done"
        assert client.put(GENERAL, json={MINUTES: 10080}).json()[MINUTES] == 10080
        with client.app.state.review_store.connect() as db:
            db.execute("UPDATE results SET finished=finished-172800")
    with TestClient(create_app(settings)) as client:
        assert client.get(GENERAL).json()[MINUTES] == 10080
        assert {j["kind"] for j in client.get("/api/reviews").json()} == {"export", "audit"}
        assert finished(client, job["id"]) == report
        response = client.post("/api/export/plan", json=body, headers=headers)
        assert response.headers["X-Preview-Reused"] == "1"
        assert response.json() == preview
        source = next((settings.source / "Acquisti").rglob("*.flac"))
        source.write_bytes(b"changed")
        updated = client.post("/api/export/plan", json=body, headers=headers)
        assert updated.headers["X-Preview-Reused"] == "0"
        assert updated.json() != preview
        assert client.put(GENERAL, json={MINUTES: 15}).json()[MINUTES] == 15
        remaining, = client.get("/api/reviews").json()
        assert remaining["kind"] == "export"
        assert client.get("/api/reviews/" + job["id"]).status_code == 404
        assert client.put(GENERAL, json={MINUTES: 10080}).is_success
        assert client.get("/api/reviews").json() == [remaining]
        with client.app.state.review_store.connect() as db:
            assert db.execute("SELECT COUNT(*) FROM pages").fetchone()[0] == 0


def test_reopened_cleanup_rechecks_changed_output(settings, library):
    headers = {"X-Preview-Id": "cleanup"}
    with TestClient(create_app(settings)) as client:
        open_ws(client)
        run = export(client, ["Blue"])
        wait_integrity(client)
        url = f"/api/export/runs/{run['id']}/cleanup"
        first = client.get(url, headers=headers)
        assert first.is_success
    before = hash_tree(settings.source)
    with TestClient(create_app(settings)) as client:
        response = client.get(url, headers=headers)
        assert response.headers["X-Preview-Reused"] == "1"
        assert response.json() == first.json()
        next(settings.export_flac.rglob("*.flac")).write_bytes(b"damaged")
        changed = client.get(url, headers=headers)
        assert changed.headers["X-Preview-Reused"] == "0"
        assert changed.json() != first.json()
        assert hash_tree(settings.source) == before


def test_separate_limits_and_expiry(tmp_path, monkeypatch):
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now)
    store = ReviewStore(tmp_path / "reviews.db", 1440)
    for n in range(21):
        store.save({"id": f"r{n}", "kind": "library", "workspace": None}, {}, rows=[{"n": n}])
        store.save({"id": f"p{n}", "kind": "export", "workspace": 1}, {}, identity=str(n), payload={})
    now += 86399
    assert len(store.recent(1, True)) == 40
    assert store.report("r0", None, 0) is None and store.preview("0") is None
    assert store.report("r1", None, 0)["rows"] == [{"n": 1}]
    assert store.preview("1")
    now += 1
    assert store.recent(1, True) == []
    assert store.report("r1", None, 0) is None and store.preview("1") is None
    store.set_minutes(10080)
    assert store.recent(1, True) == []
    store.prune()
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM results").fetchone()[0] == 0
