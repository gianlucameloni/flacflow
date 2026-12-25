import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import hash_tree, wait_until
from test_export import account_for_versions, open_ws, run_export, std_profile
from test_export_audit import make_plan
from test_integrity import wait_integrity
from test_library import add, tagged

from flacflow.core import player_copy
from flacflow.core.export import audit, planner
from flacflow.core.procgate import ProcessGate
from flacflow.core.review_store import ReviewStore
from flacflow.core.reviews import Review, Reviews


def finished(client, key):
    def done():
        data = client.get("/api/reviews/" + key).json()
        return data if data["status"] != "running" else None
    return wait_until(done, 15)


def test_reports_expire_and_do_not_cross_workspaces(tmp_path, monkeypatch):
    store = ReviewStore(tmp_path / "checks.db", 1440)
    jobs = Reviews(store)
    job = jobs.start(Review("audit", 4, {}), lambda: None)
    job.thread.join()
    assert store.report(job.id, 4, 0) and not store.report(job.id, 5, 0)
    assert store.recent(None, True) == []
    tomorrow = time.time() + 86401
    monkeypatch.setattr(time, "time", lambda: tomorrow)
    assert store.report(job.id, 4, 0) is None


def test_library_scan_and_large_playlist(client, settings, make_flac):
    root = settings.export_flac / "Music"
    original = tagged(make_flac, root / "One.flac")
    copy = root / "Two.flac"
    copy.write_bytes(original.read_bytes())
    add(client, root)
    copy.unlink()
    job = client.post("/api/library/inspection").json()
    report = finished(client, job["id"])
    assert report["status"] == "done" and report["done"] == report["total"] == 2
    assert {row["available"] for row in report["rows"]} == {True, False}
    assert all(row["duplicate"] for row in report["rows"])
    key = next(row["id"] for row in report["rows"] if row["available"])
    ids = [key] * 5001 + [key + 9999]
    response = client.post("/api/library/playlists/build", json={"track_ids": ids}).json()
    assert response["skipped"] == 1
    assert response["contents"].count("#EXTM3U") == 1
    assert response["contents"].count(str(original)) == 5001
    assert client.get("/api/reviews/" + job["id"] + "?offset=1").json()["rows"] == report["rows"][1:]


@pytest.mark.parametrize("limit", [1, 2])
def test_export_workers_share_process_limit_and_cancel(client, library, monkeypatch, limit):
    open_ws(client)
    account_for_versions(client)
    wait_integrity(client)
    _, body = make_plan(client, std_profile(client), ["flac"])
    gate = ProcessGate(limit)
    monkeypatch.setattr(client.app.state, "gate", gate)
    release = threading.Event()

    def hold(*args):
        assert release.wait(10)
        return {"state": "match"}

    monkeypatch.setattr(audit, "_audit_one", hold)
    url = "/api/export/plan/audit?background=true"
    first = client.post(url, json=body).json()
    try:
        wait_until(lambda: gate.active == limit, 5)
        assert client.post(url, json=body).json()["id"] == first["id"]
        assert gate.peak == limit
        assert client.post("/api/reviews/" + first["id"] + "/stop").status_code == 200
    finally:
        release.set()
    assert finished(client, first["id"])["status"] == "stopped"
    assert gate.active == 0
    retry = client.post(url, json=body).json()
    assert retry["id"] != first["id"]
    result = finished(client, retry["id"])
    assert result["status"] == "done"
    assert len(result["rows"]) == result["total"] > 1
    assert client.delete("/api/workspace?discard=true").is_success
    assert client.get("/api/reviews/" + retry["id"]).status_code == 404


def test_conflicts_in_background_leave_files_intact(client, library, settings):
    open_ws(client)
    account_for_versions(client)
    wait_integrity(client)
    profile = std_profile(client)
    plan, _ = make_plan(client, profile, ["flac"])
    assert run_export(client, plan)["status"] == "done"
    _, body = make_plan(client, profile, ["flac"])
    before = hash_tree(settings.export_flac)
    job = client.post("/api/export/plan/conflicts?background=true", json=body).json()
    report = finished(client, job["id"])
    assert report["status"] == "done" and report["done"] == report["total"] > 0
    assert hash_tree(settings.export_flac) == before
    stale = client.post("/api/export/plan/conflicts?background=true", json={**body, "token": "expired"})
    assert stale.status_code == 409


@pytest.mark.skipif(not player_copy.SUPPORTED, reason="unsupported platform")
def test_shared_player_preview_rechecks_arrivals(client, settings, make_flac):
    folders = {"source": str(settings.export_flac), "target": str(settings.export_mp3)}
    tagged(make_flac, settings.export_flac / "One.flac")
    plan = client.post("/api/player-copy/preview", json=folders, headers={"X-Shared-Preview": "1"}).json()
    recent = client.get("/api/reviews").json()
    job = next(item for item in recent if item["kind"] == "player")
    assert finished(client, job["id"])["rows"] == [plan]
    arrival = settings.export_mp3 / "One.flac"
    arrival.write_bytes(b"keep")
    client.post("/api/player-copy", json={**folders, "token": plan["token"]})
    wait_until(lambda: client.get("/api/player-copy").json()["phase"] == "error", 5)
    assert arrival.read_bytes() == b"keep"


def test_cancel_pending_export_plan_from_recent_checks(client, library, monkeypatch):
    open_ws(client)
    account_for_versions(client)
    wait_integrity(client)
    body = {"profile_id": std_profile(client)["id"], "destinations": ["flac"]}
    entered, release = threading.Event(), threading.Event()
    original = planner.make_plan

    def delayed(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return original(*args, **kwargs)

    monkeypatch.setattr(planner, "make_plan", delayed)
    headers = {"X-Preview-Id": "phone"}
    with ThreadPoolExecutor(1) as pool:
        preview = pool.submit(client.post, "/api/export/plan", json=body, headers=headers)
        try:
            assert entered.wait(10)
            job, = client.get("/api/reviews").json()
            assert job["kind"] == "export" and "inputs" not in job
            assert client.post("/api/reviews/" + job["id"] + "/stop").is_success
        finally:
            release.set()
        assert preview.result().status_code == 409
    assert client.get("/api/reviews").json() == []
    retry = client.post("/api/export/plan", json=body, headers=headers)
    assert retry.is_success and retry.headers["X-Preview-Reused"] == "0"


def test_report_pages(client):
    job = Review("library", None, {"source": "test"}, total=501)
    job.rows = [{"index": n} for n in range(501)]
    job.done = len(job.rows)
    client.app.state.reviews.start(job, lambda: None).thread.join()
    first = finished(client, job.id)
    assert first["more"] and len(first["rows"]) == 500 and first["context"] == job.context
    last = client.get("/api/reviews/" + job.id + "?offset=500").json()
    assert not last["more"] and last["context"] is None
    assert first["rows"] + last["rows"] == job.rows
