"""Configuration backup (DESIGN 14.12)."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from flacflow.core import backup as bk
from flacflow.core import notifications as nt
from flacflow.core.export import profiles as prof
from flacflow.db.models import NotificationTarget
from flacflow.main import create_app
from flacflow.settings import Settings

H = {"X-FlacFlow": "1"}


def add_secret_target(client: TestClient) -> None:
    with Session(client.app.state.engine) as s:  # type: ignore[attr-defined]
        s.add(NotificationTarget(name="n", kind="ntfy", enabled=True, events=["backup_failed"],
                                 config={"url": "http://x.example", "topic": "t", "token": "TOP-SECRET"}))
        s.commit()


def mgr(client: TestClient) -> bk.BackupManager:
    return client.app.state.backups  # type: ignore[attr-defined]


def stamp(m: bk.BackupManager, i: int) -> None:
    base = datetime(2026, 1, 1, 3, 30, 0, tzinfo=UTC)
    m._now = lambda: base + timedelta(days=i)


# ------------------------------------------------------------------ schedule


def test_next_run_and_disabled() -> None:
    now = datetime(2026, 3, 10, 10, 0, tzinfo=ZoneInfo("Europe/Rome"))
    assert bk.next_run(now, "03:30") == datetime(2026, 3, 11, 3, 30, tzinfo=ZoneInfo("Europe/Rome"))
    assert bk.next_run(now, "23:15") == datetime(2026, 3, 10, 23, 15, tzinfo=ZoneInfo("Europe/Rome"))
    assert bk.next_run(now, "10:00") == datetime(2026, 3, 11, 10, 0, tzinfo=ZoneInfo("Europe/Rome"))
    assert bk.next_run(now, "3:05") == datetime(2026, 3, 11, 3, 5, tzinfo=ZoneInfo("Europe/Rome"))
    assert bk.next_run(now, "03:30", enabled=False) is None
    assert bk.last_run(now, "03:30") == datetime(2026, 3, 10, 3, 30, tzinfo=ZoneInfo("Europe/Rome"))
    assert bk.last_run(now, "23:15") == datetime(2026, 3, 9, 23, 15, tzinfo=ZoneInfo("Europe/Rome"))


def test_next_run_follows_the_time_zone_across_dst() -> None:
    rome = ZoneInfo("Europe/Rome")
    now = datetime(2026, 3, 28, 12, 0, tzinfo=rome)  # DST starts on 29 March
    nxt = bk.next_run(now, "03:30")
    assert nxt is not None and (nxt.hour, nxt.minute, nxt.day) == (3, 30, 29)
    utc = datetime(2026, 3, 10, 10, 0, tzinfo=UTC)
    assert bk.next_run(utc, "03:30").utcoffset() == timedelta(0)  # type: ignore[union-attr]


@pytest.mark.parametrize("bad", ["", "24:00", "12:60", "ab", "1230", 5, None])
def test_validate_time_rejects(bad) -> None:
    with pytest.raises(ValueError):
        bk.validate_time(bad)


def test_defaults_and_view(client: TestClient) -> None:
    v = client.get("/api/backup").json()
    assert (v["backup_enabled"], v["backup_time"], v["backup_keep"], v["backup_include_secrets"]) == (
        True, "03:30", 7, False)
    assert v["backups"] == [] and v["last"] is None and v["next_run"]


def test_scheduler_fires_once_at_the_time(settings: Settings, client: TestClient) -> None:
    m = bk.BackupManager(settings, client.app.state.engine)  # type: ignore[attr-defined]
    ticks = []
    m.run = lambda trigger="manual": ticks.append(trigger)  # type: ignore[method-assign,assignment]
    t = [datetime(2026, 1, 1, 3, 29, 0, tzinfo=UTC)]
    m._now = lambda: t[0]
    for minute in (29, 30, 31):
        t[0] = t[0].replace(minute=minute)
        if minute == 29:
            anchor = t[0]
        now = t[0]
        if bk.last_run(now, "03:30") > anchor:
            m.run("scheduled")
        anchor = now
    assert ticks == ["scheduled"]


# ------------------------------------------------------------------ backup content


def test_backup_makes_valid_db_copy_and_json(client: TestClient, settings: Settings) -> None:
    add_secret_target(client)
    r = client.post("/api/backup/run", headers=H)
    assert r.status_code == 200, r.text
    items = r.json()["backups"]
    assert len(items) == 1 and set(items[0]["files"]) == {"db", "json"}
    name = items[0]["name"]
    d = settings.config / "backups"
    assert sorted(p.name for p in d.iterdir()) == [name + ".db", name + ".json"]  # no temp, no -wal
    con = sqlite3.connect(d / (name + ".db"))
    assert con.execute("select count(*) from provider").fetchone()[0] >= 1
    assert con.execute("pragma integrity_check").fetchone()[0] == "ok"
    con.close()
    doc = json.loads((d / (name + ".json")).read_text())
    assert doc["format"] == "flacflow-settings"
    assert "TOP-SECRET" not in json.dumps(doc)
    assert doc["general"]["backup_keep"] == 7
    assert r.json()["last"]["ok"] is True


def test_secrets_option(client: TestClient, settings: Settings) -> None:
    add_secret_target(client)
    assert client.put("/api/backup/settings", json={"backup_include_secrets": True}, headers=H).status_code == 200
    name = client.post("/api/backup/run", headers=H).json()["backups"][0]["name"]
    text = (settings.config / "backups" / (name + ".json")).read_text()
    assert "TOP-SECRET" in text
    # the database copy holds the secrets in any case
    assert b"TOP-SECRET" in (settings.config / "backups" / (name + ".db")).read_bytes()


def test_backup_consistent_during_a_write(client: TestClient, settings: Settings) -> None:
    engine = client.app.state.engine  # type: ignore[attr-defined]
    stop = threading.Event()

    def writer() -> None:
        i = 0
        while not stop.is_set():
            with Session(engine) as s:
                prof.set_setting(s, "load_test", i)
            i += 1

    t = threading.Thread(target=writer)
    t.start()
    try:
        m = mgr(client)
        for i in range(3):
            stamp(m, i)
            m.run()
    finally:
        stop.set()
        t.join()
    for e in bk.list_backups(settings):
        con = sqlite3.connect(settings.config / "backups" / (e["name"] + ".db"))
        assert con.execute("pragma integrity_check").fetchone()[0] == "ok"
        assert con.execute("select count(*) from appsetting").fetchone()[0] > 0
        con.close()


# ------------------------------------------------------------------ retention


def test_retention_prunes_after_backup(client: TestClient, settings: Settings) -> None:
    assert client.put("/api/backup/settings", json={"backup_keep": 2}, headers=H).status_code == 200
    m = mgr(client)
    for i in range(4):
        stamp(m, i)
        m.run()
    names = [e["name"] for e in bk.list_backups(settings)]
    assert names == ["flacflow-backup-20260104-033000", "flacflow-backup-20260103-033000"]
    assert len(list((settings.config / "backups").iterdir())) == 4


@pytest.mark.parametrize("suffix", [".json", ".db"])
def test_partial_backup_does_not_replace_complete_pair(client, settings, suffix):
    client.put("/api/backup/settings", json={"backup_keep": 2}, headers=H)
    manager = mgr(client)
    stamp(manager, 0)
    first = manager.run()["name"]
    folder = bk.backups_dir(settings)
    single = folder / ("flacflow-backup-20260102-033000" + suffix)
    single.write_bytes(b"partial")
    stamp(manager, 2)
    assert manager.run()["pruned"] == []
    assert all((folder / (first + ext)).exists() for ext in bk.KINDS.values())
    stamp(manager, 3)
    assert manager.run()["pruned"] == [first]
    assert single.read_bytes() == b"partial"


def test_cleanup_only_removes_backup_temps(client, settings):
    folder = bk.backups_dir(settings)
    folder.mkdir(exist_ok=True)
    keep = [folder / name for name in (
        ".notes.tmp", ".flacflow-backup-20260102-033000.txt.tmp", ".flacflow-backup-20260230-033000.db.tmp",
    )]
    stale = [folder / f".flacflow-backup-20260102-033000{ext}.tmp" for ext in bk.KINDS.values()]
    for path in keep + stale:
        path.write_bytes(b"test")
    mgr(client).run()
    assert all(path.read_bytes() == b"test" for path in keep)
    assert not any(path.exists() for path in stale)


def test_invalid_backup_timestamp_does_not_break_listing_or_run(client, settings):
    folder = bk.backups_dir(settings)
    folder.mkdir(exist_ok=True)
    bad = folder / "flacflow-backup-20260230-121212.json"
    bad.write_text("{}")
    assert client.get("/api/backup").json()["backups"] == []
    result = client.post("/api/backup/run", headers=H)
    assert result.status_code == 200
    assert len(result.json()["backups"]) == 1
    assert bad.read_text() == "{}"


def test_keep_min_and_validation(client: TestClient) -> None:
    for bad in ({"backup_keep": 0}, {"backup_time": "25:00"}, {"backup_keep": 100000}):
        assert client.put("/api/backup/settings", json=bad, headers=H).status_code == 400
    ok = client.put("/api/backup/settings", json={"backup_keep": 1, "backup_time": "4:05", "backup_enabled": False}, headers=H)
    assert ok.status_code == 200
    j = ok.json()
    assert (j["backup_keep"], j["backup_time"], j["backup_enabled"], j["next_run"]) == (1, "04:05", False, None)


# ------------------------------------------------------------------ manual endpoint, concurrency, failure


def test_concurrent_manual_run_gets_409(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    started, release = threading.Event(), threading.Event()
    real = bk._copy_database

    def slow(src: Path, dest: Path) -> None:
        started.set()
        release.wait(10)
        real(src, dest)

    monkeypatch.setattr(bk, "_copy_database", slow)
    res: dict = {}
    t = threading.Thread(target=lambda: res.update(r=client.post("/api/backup/run", headers=H)))
    t.start()
    assert started.wait(10)
    assert client.get("/api/backup").json()["running"] is True
    assert client.post("/api/backup/run", headers=H).status_code == 409
    release.set()
    t.join()
    assert res["r"].status_code == 200
    assert len(client.get("/api/backup").json()["backups"]) == 1


def test_failure_is_recorded_and_notified(client: TestClient, settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[tuple[str, dict]] = []
    m = mgr(client)
    m.notify = lambda e, d: events.append((e, d))
    monkeypatch.setattr(bk, "_copy_database", lambda s, d: (_ for _ in ()).throw(OSError("disco pieno")))
    r = client.post("/api/backup/run", headers=H)
    assert r.status_code == 500 and "disco pieno" in r.json()["detail"]
    assert events and events[0][0] == "backup_failed" and "disco pieno" in events[0][1]["error"]
    v = client.get("/api/backup").json()
    assert v["last"]["ok"] is False and "disco pieno" in v["last"]["error"]
    assert v["backups"] == [] and not any((settings.config / "backups").iterdir())
    msg = nt.build_message("backup_failed", events[0][1])
    assert "disco pieno" in msg.body_text and "backup_failed" in nt.EVENTS
    assert not m.is_running()


# ------------------------------------------------------------------ download / delete


def test_download_and_delete(client: TestClient, settings: Settings) -> None:
    name = client.post("/api/backup/run", headers=H).json()["backups"][0]["name"]
    j = client.get(f"/api/backup/{name}/json")
    assert j.status_code == 200 and j.json()["format"] == "flacflow-settings"
    assert "attachment" in j.headers["content-disposition"]
    db = client.get(f"/api/backup/{name}/db")
    assert db.status_code == 200 and db.content.startswith(b"SQLite format 3")
    assert db.headers["cache-control"] == j.headers["cache-control"] == "no-store"
    assert client.get("/api/settings/file?include_secrets=true").headers["cache-control"] == "no-store"
    assert client.get(f"/api/backup/{name}/zip").status_code == 404
    assert client.delete(f"/api/backup/{name}", headers=H).status_code == 204
    assert client.get("/api/backup").json()["backups"] == []
    assert client.delete(f"/api/backup/{name}", headers=H).status_code == 404


@pytest.mark.parametrize("name", ["..%2Fflacflow", "%2e%2e%2f%2e%2e%2fetc%2fpasswd", "flacflow-backup-1", "..", "x.db"])
def test_path_traversal(client: TestClient, settings: Settings, name: str) -> None:
    (settings.config / "secret.db").write_text("x")
    for kind in ("db", "json"):
        assert client.get(f"/api/backup/{name}/{kind}").status_code == 404
    assert client.delete(f"/api/backup/{name}", headers=H).status_code in (404, 405)
    assert (settings.config / "secret.db").exists() and (settings.config / "flacflow.db").exists()


def test_symlink_not_served(client: TestClient, settings: Settings) -> None:
    d = settings.config / "backups"
    d.mkdir(exist_ok=True)
    (d / "flacflow-backup-20260101-000000.db").symlink_to(settings.db_path)
    assert client.get("/api/backup/flacflow-backup-20260101-000000/db").status_code == 404


# ------------------------------------------------------------------ settings round trip


def test_settings_export_import_round_trip(client: TestClient) -> None:
    client.put("/api/backup/settings", json={"backup_keep": 3, "backup_time": "05:10", "backup_enabled": False,
                                             "backup_include_secrets": True}, headers=H)
    doc = client.get("/api/settings/file").json()
    g = doc["general"]
    assert (g["backup_keep"], g["backup_time"], g["backup_enabled"], g["backup_include_secrets"]) == (3, "05:10", False, True)
    client.put("/api/backup/settings", json={"backup_keep": 9, "backup_time": "01:00", "backup_enabled": True,
                                             "backup_include_secrets": False}, headers=H)
    pv = client.post("/api/settings/file/preview", json={"document": doc, "mode": "replace"}, headers=H).json()
    assert pv["valid"] and {c["key"] for c in pv["sections"]["general"]["changes"]} >= {"backup_keep", "backup_time"}
    r = client.post("/api/settings/file/import", json={"document": doc, "mode": "replace"}, headers=H)
    assert r.status_code == 200, r.text
    v = client.get("/api/backup").json()
    assert (v["backup_keep"], v["backup_time"], v["backup_enabled"], v["backup_include_secrets"]) == (3, "05:10", False, True)
    bad = json.loads(json.dumps(doc))
    bad["general"]["backup_keep"] = 0
    pv = client.post("/api/settings/file/preview", json={"document": bad, "mode": "replace"}, headers=H).json()
    assert pv["valid"] is False


def test_manager_started_and_stopped_with_app(settings: Settings) -> None:
    with TestClient(create_app(settings)) as c:
        assert c.app.state.backups._thread.is_alive()  # type: ignore[attr-defined]
        t = c.app.state.backups._thread  # type: ignore[attr-defined]
    assert not t.is_alive()
