import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from test_export import account_for_versions, open_ws, std_profile
from test_integrity import wait_integrity

from flacflow.core import preview_results
from flacflow.core.export import planner
from flacflow.core.review_store import ReviewStore


def test_reopen_export_during_planning(client, library, monkeypatch):
    open_ws(client)
    account_for_versions(client)
    # A new integrity result changes the warnings, so it must invalidate the plan.
    wait_integrity(client)
    body = {"profile_id": std_profile(client)["id"], "destinations": ["flac"]}
    headers = {"X-Preview-Id": "phone"}
    entered, release = threading.Event(), threading.Event()
    calls = []
    original = planner.make_plan

    def delayed(*args, **kwargs):
        calls.append(1)
        entered.set()
        assert release.wait(10)
        return original(*args, **kwargs)

    monkeypatch.setattr(planner, "make_plan", delayed)

    def request():
        return client.post("/api/export/plan", json=body, headers=headers)

    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(request)
        assert entered.wait(10)
        cache = client.app.state.preview_results
        pending = next(iter(cache._entries.values())).result
        joined = threading.Event()
        result = pending.result

        def wait_for_plan():
            joined.set()
            return result()

        monkeypatch.setattr(pending, "result", wait_for_plan)
        second = pool.submit(request)
        try:
            assert joined.wait(5)
        finally:
            release.set()
        assert first.result().status_code == 200
        assert second.result().headers["X-Preview-Reused"] == "1"
        assert second.result().json() == first.result().json()
        assert len(calls) == 1
    body["destinations"] = ["mp3"]
    assert request().headers["X-Preview-Reused"] == "0"
    headers["X-Preview-Id"] = "recalculate"
    assert request().headers["X-Preview-Reused"] == "0"
    assert len(calls) == 3
    assert request().headers["X-Preview-Reused"] == "1"
    assert client.post("/api/integrity/check", json={"all": True}).json()["queued"] > 0
    wait_integrity(client)
    assert request().headers["X-Preview-Reused"] == "0"


def test_failed_expired_and_evicted_previews_are_recomputed(monkeypatch, tmp_path):
    cache = preview_results.PreviewResults(ReviewStore(tmp_path / "checks.db", 15))
    now = 0
    monkeypatch.setattr(preview_results.time, "time", lambda: now)
    with pytest.raises(ValueError):
        cache.get((1,), lambda: int("failed"))
    assert cache.get((1,), dict) == ({}, False)
    now = 899
    assert cache.get((1,), dict) == ({}, True)
    now = 900
    assert cache.get((1,), dict) == ({}, False)
    for i in range(2, 22):
        cache.get((i,), dict)
    assert cache.get((1,), dict) == ({}, False)
